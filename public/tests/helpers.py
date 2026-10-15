"""Outils communs aux tests du parcours public."""

import re
from html import unescape
from html.parser import HTMLParser
from unittest import mock
from urllib.parse import parse_qs, quote, urlsplit

from django.test import TestCase

from core import antirobot, timeutils
from core.models import Instrument, SchoolClass, SiteSettings
from core.tests.factories import make_teacher, next_weekday
from public import protection

# Les nombres d'essais du défi anti-robot sont réduits pour que les tests restent rapides.
FAST_CHALLENGE = 200


def valid_proof():
    """Preuve anti-robot valide et jamais utilisée."""
    return antirobot.solve(antirobot.create_challenge(max_number=FAST_CHALLENGE))


def student_data(**overrides):
    data = {
        "student_last_name": "Dupont",
        "student_first_name": "Camille",
        "email": "Famille.Dupont@Example.invalid",
        "instrument": "Piano",
        "class_name": "",
        "phone": "",
    }
    data.update(overrides)
    return data


def booking_post(slot_start, **overrides):
    """Données d'un envoi de formulaire complet et valide (jeton frais, preuve anti-robot fraîche)."""
    data = student_data()
    data.update(
        {
            "jeton": protection.new_form_token(),
            "debut": slot_start.isoformat(),
            "antirobot": valid_proof(),
            "site_web": "",
        }
    )
    data.update(overrides)
    return data


def form_url(base, teacher, slot_start):
    """Adresse du formulaire pour un créneau (« base » vaut '' ou '/integre')."""
    return f"{base}/professeur/{teacher.pk}/reserver/?debut={quote(slot_start.isoformat(), safe='')}"


class PublicTestCase(TestCase):
    """Base des tests : un professeur ouvert le mardi de 14 h à 17 h (créneaux de 30 min)."""

    base = ""  # préfixe de l'espace de noms : "" (page autonome) ou "/integre" (version intégrable)

    def setUp(self):
        # Les limites de débit sont relevées pour que les tests puissent envoyer le formulaire plusieurs fois ;
        # les tests de limitation les abaissent eux-mêmes.
        for name in ("BOOKING_LIMIT", "CONSULT_LIMIT"):
            patcher = mock.patch.object(protection, name, 10_000)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.site = SiteSettings.load()
        self.teacher = make_teacher("Alice Martin", duration=30, windows=((1, "14:00", "17:00"),), discipline="Piano")
        self.tuesday = next_weekday(1, 14, 0, weeks_ahead=1)  # un mardi à 14:00, dans 1 à 2 semaines

    def slot(self, hour=14, minute=0, day=None):
        base = day or self.tuesday
        return base.replace(hour=hour, minute=minute)

    def url(self, path):
        return f"{self.base}{path}"

    def assertShows(self, response, text, status_code=200):
        """Comme assertContains, mais sur le texte lu par l'utilisateur (apostrophes et &nbsp; décodés)."""
        self.assertEqual(response.status_code, status_code)
        self.assertIn(text, unescape(response.content.decode("utf-8")))

    def assertNotShows(self, response, text):
        self.assertNotIn(text, unescape(response.content.decode("utf-8")))

    def booking_url(self, slot_start, teacher=None):
        return form_url(self.base, teacher or self.teacher, slot_start)

    def post_booking(self, slot_start=None, client=None, **overrides):
        slot_start = slot_start or self.slot()
        client = client or self.client
        return client.post(
            self.url(f"/professeur/{overrides.pop('teacher_id', self.teacher.pk)}/reserver/"),
            booking_post(slot_start, **overrides),
        )

    def use_lists(self, instruments=("Piano", "Violon"), classes=("Cycle 1", "Cycle 2")):
        for position, name in enumerate(instruments):
            Instrument.objects.create(name=name, position=position)
        for position, name in enumerate(classes):
            SchoolClass.objects.create(name=name, position=position)


class PageParser(HTMLParser):
    """Lit une page HTML et en retient les éléments utiles aux vérifications."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []  # (href, attrs)
        self.inputs = []  # attrs de input, select, textarea
        self.labels_for = []
        self.headings = []  # (niveau, texte)
        self.scripts = []  # (src, a_du_contenu)
        self.style_tags = 0
        self.inline_handlers = []
        self.attrs_by_id = {}
        self.aria_current = []
        self.buttons = []
        self._stack = []
        self._text = []
        self._skip = 0
        self._current_heading = None
        self._script_has_content = False
        self._script_src = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for name in attrs:
            if name.startswith("on"):
                self.inline_handlers.append((tag, name))
        if "id" in attrs:
            self.attrs_by_id[attrs["id"]] = (tag, attrs)
        if "aria-current" in attrs:
            self.aria_current.append((tag, attrs))
        if tag == "a" and "href" in attrs:
            self.links.append((attrs["href"], attrs))
        elif tag in ("input", "select", "textarea"):
            self.inputs.append((tag, attrs))
        elif tag == "label" and "for" in attrs:
            self.labels_for.append(attrs["for"])
        elif tag == "button":
            self.buttons.append(attrs)
        elif tag == "style":
            self.style_tags += 1
            self._skip += 1
        elif tag == "script":
            self._script_src = attrs.get("src")
            self._script_has_content = False
            self._skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self._current_heading = [int(tag[1]), ""]
        if tag in ("br", "p", "div", "li", "h1", "h2", "h3", "h4", "dt", "dd", "section", "ul"):
            self._text.append(" ")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            if tag == "script":
                self.scripts.append((self._script_src, self._script_has_content))
            self._skip -= 1
        elif re.fullmatch(r"h[1-6]", tag) and self._current_heading:
            self.headings.append((self._current_heading[0], " ".join(self._current_heading[1].split())))
            self._current_heading = None

    def handle_data(self, data):
        if self._skip:
            if data.strip():
                self._script_has_content = True
            return
        self._text.append(data)
        if self._current_heading is not None:
            self._current_heading[1] += data

    @property
    def text(self):
        return " ".join("".join(self._text).split())


def parse(response_or_html):
    html = response_or_html if isinstance(response_or_html, str) else response_or_html.content.decode("utf-8")
    parser = PageParser()
    parser.feed(html)
    return parser


def hrefs(response):
    return [href for href, _ in parse(response).links]


def day_of(slot_start):
    return timeutils.to_local(slot_start).date()


def monday_iso(slot_start):
    return timeutils.monday_of(day_of(slot_start)).isoformat()


def plain(html):
    return unescape(re.sub(r"<[^>]+>", " ", html))


# ---------------------------------------------------------------------------
# Lecture d'une page de formulaire, comme le ferait un navigateur
# ---------------------------------------------------------------------------


def hidden_fields(response):
    """Champs cachés de la page (jeton, début du créneau…) sous la forme {nom: valeur}."""
    return {
        attrs["name"]: attrs.get("value", "")
        for tag, attrs in parse(response).inputs
        if attrs.get("type") == "hidden" and "name" in attrs
    }


def field_values(response):
    """Valeurs préremplies des champs de saisie visibles (texte, e-mail, téléphone) : {nom: valeur}."""
    return {
        attrs["name"]: attrs.get("value", "")
        for tag, attrs in parse(response).inputs
        if tag == "input" and attrs.get("type", "text") in ("text", "email", "tel") and "name" in attrs
    }


def slot_hrefs(response):
    """Adresses des liens de créneau (celles qui ouvrent le formulaire de réservation)."""
    return [href for href, _ in parse(response).links if "/reserver/?debut=" in href]


def slot_starts(response):
    """Débuts (texte ISO 8601) des créneaux proposés par les liens de la page."""
    return [parse_qs(urlsplit(href).query)["debut"][0] for href in slot_hrefs(response)]


def alternative_starts(response):
    """Débuts des créneaux de remplacement (boutons radio) proposés après un conflit."""
    return re.findall(r'name="autre_creneau" value="([^"]+)"', response.content.decode("utf-8"))
