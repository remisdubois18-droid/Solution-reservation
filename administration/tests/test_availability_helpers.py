"""Outils communs aux tests de la gestion des disponibilités (ne contient aucun test)."""

import datetime as dt
import re
from html import unescape
from html.parser import HTMLParser

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException, SecurityEvent, StaffUser, Teacher
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

Role = StaffUser.Role
Kind = AvailabilityException.Kind


def login(client, user):
    """Session d'agent connecté avec double authentification validée (comme après la vraie connexion)."""
    client.force_login(user)
    session = client.session
    session["mfa_verified"] = True
    session.save()
    return client


def url(name, *args):
    """Adresse de la gestion des disponibilités : url("weekly_add", 3) → …/disponibilites/3/horaires/nouveau."""
    return reverse(f"administration:availability_{name}", args=args or None)


def main_url(teacher=None):
    base = reverse("administration:availability")
    return f"{base}?prof={teacher.pk}" if teacher else base


def plain(text):
    """Texte comparable : espaces insécables (typographie française) remplacés par des espaces ordinaires."""
    return " ".join(str(text).replace("\u00a0", " ").replace("\u202f", " ").split())


def page_text(response):
    """Texte visible d'une page : sans balises, entités décodées (« l&#x27;horaire » → « l'horaire »)."""
    return plain(unescape(re.sub(r"<[^>]+>", " ", response.content.decode())))


def messages_of(response):
    """Messages « flash » affichés à l'utilisateur après la redirection (espaces insécables normalisés)."""
    return [plain(message) for message in get_messages(response.wsgi_request)]


def messages_with_level(response, level):
    """Messages d'un niveau donné (« success », « warning », « error »)."""
    return [plain(m) for m in get_messages(response.wsgi_request) if m.level_tag == level]


def flash_text(response):
    return " ".join(messages_of(response))


def shown_messages(response):
    """Messages visibles dans la page suivie (après `follow=True`)."""
    return [plain(message) for message in response.context["messages"]]


def paris(day, hour, minute=0):
    return timeutils.aware(day, dt.time(hour, minute))


def future_day(weekday, weeks_ahead=2):
    """Date d'un prochain `weekday` (0 = lundi), au moins `weeks_ahead` semaines plus tard."""
    return next_weekday(weekday, weeks_ahead=weeks_ahead).date()


def last_sunday(year, month):
    day = dt.date(year, month, 31 if month in (3, 10) else 30)
    while day.weekday() != 6:
        day -= dt.timedelta(days=1)
    return day


def next_dst_sunday(month):
    """Prochain « dernier dimanche » du mois (3 = mars, 10 = octobre), au moins deux jours dans le futur."""
    today = timeutils.local_today()
    year = today.year
    while True:
        day = last_sunday(year, month)
        if day > today + dt.timedelta(days=2):
            return day
        year += 1


class PageInspector(HTMLParser):
    """Relève ce qui compte pour l'accessibilité et la politique de sécurité du contenu."""

    def __init__(self):
        super().__init__()
        self.h1 = 0
        self.ids = []
        self.label_for = []
        self.fields = []  # (id, type)
        self.inline_scripts = 0
        self.script_sources = []
        self.style_tags = 0
        self.event_attributes = []
        self.forms = []  # {"method": …, "csrf": bool}
        self.hidden = []  # (nom, valeur) des champs cachés
        self.captions = 0
        self.tables = 0
        self.aria_describedby = []
        self._current_form = None
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        for name in attributes:
            if name.startswith("on"):
                self.event_attributes.append(name)
        if "id" in attributes:
            self.ids.append(attributes["id"])
        if "aria-describedby" in attributes:
            self.aria_describedby.append(attributes["aria-describedby"])
        if tag == "h1":
            self.h1 += 1
        elif tag == "label" and "for" in attributes:
            self.label_for.append(attributes["for"])
        elif tag in ("input", "select", "textarea"):
            if attributes.get("type") == "hidden":
                self.hidden.append((attributes.get("name"), attributes.get("value")))
                if attributes.get("name") == "csrfmiddlewaretoken" and self._current_form is not None:
                    self._current_form["csrf"] = True
            else:
                self.fields.append((attributes.get("id"), attributes.get("type")))
        elif tag == "script":
            self._in_script = True
            if "src" in attributes:
                self.script_sources.append(attributes["src"])
        elif tag == "style":
            self.style_tags += 1
        elif tag == "table":
            self.tables += 1
        elif tag == "caption":
            self.captions += 1
        elif tag == "form":
            self._current_form = {"method": attributes.get("method", "get").lower(), "csrf": False}
            self.forms.append(self._current_form)

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False
        elif tag == "form":
            self._current_form = None

    def handle_data(self, data):
        if self._in_script and data.strip():
            self.inline_scripts += 1


def inspect(response):
    parser = PageInspector()
    parser.feed(response.content.decode())
    return parser


class AvailabilityTestCase(TestCase):
    """Un administrateur connecté (self.admin) et deux professeurs.

    - self.teacher : durée 30 minutes, ouvert le mardi de 14 h à 17 h ;
    - self.other : un collègue, ouvert le mercredi de 10 h à 12 h.
    """

    def setUp(self):
        self.teacher = make_teacher("Alice Martin", duration=30, windows=((1, "14:00", "17:00"),))
        self.other = make_teacher("Bruno Petit", duration=30, windows=((2, "10:00", "12:00"),))
        self.admin = make_user(role=Role.ADMIN, contacts="all")
        login(self.client, self.admin)

    # --- Aides ---------------------------------------------------------------------

    def assertText(self, response, text):
        """La page contient ce texte visible (insensible aux espaces insécables et aux entités HTML)."""
        self.assertIn(plain(text), page_text(response))

    def assertNoText(self, response, text):
        self.assertNotIn(plain(text), page_text(response))

    def client_for(self, user):
        from django.test import Client

        return login(Client(), user)

    def professor(self, teacher=None, **extra):
        return make_user(role=Role.PROFESSOR, teacher=teacher or self.teacher, **extra)

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)

    def make_closure(self, teacher=None, starts_at=None, ends_at=None, reason=""):
        teacher = teacher or self.teacher
        day = future_day(1)
        return AvailabilityException.objects.create(
            teacher=teacher,
            kind=Kind.CLOSED,
            starts_at=starts_at or paris(day, 0),
            ends_at=ends_at or paris(day + dt.timedelta(days=1), 0),
            reason=reason,
        )

    def make_opening(self, teacher=None, day=None, start=(10, 0), end=(12, 0), reason=""):
        day = day or future_day(3)
        return AvailabilityException.objects.create(
            teacher=teacher or self.teacher,
            kind=Kind.OPEN,
            starts_at=paris(day, *start),
            ends_at=paris(day, *end),
            reason=reason,
        )


__all__ = [
    "AvailabilityTestCase",
    "Kind",
    "Role",
    "Teacher",
    "flash_text",
    "future_day",
    "inspect",
    "login",
    "main_url",
    "make_booking",
    "make_teacher",
    "make_user",
    "messages_of",
    "messages_with_level",
    "next_dst_sunday",
    "next_weekday",
    "page_text",
    "paris",
    "plain",
    "shown_messages",
    "url",
]
