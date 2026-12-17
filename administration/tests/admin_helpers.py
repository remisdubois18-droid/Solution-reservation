"""Outils communs aux tests de la partie « administration »."""

import datetime as dt
from html.parser import HTMLParser

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from core import timeutils
from core.models import OutboundEmail, SecurityEvent, StaffUser, Teacher
from core.tests.factories import make_user

Role = StaffUser.Role

# Toutes les adresses de la partie administration : (nom, arguments, accepte GET, accepte POST).
# Les arguments « pk » sont remplacés par les identifiants réels dans AdminTestCase.routes().
PAGE_ROUTES = [
    ("home", {}),
    ("tasks", {}),  # « Que voulez-vous faire ? » (version 0.7.0-rc2)
    ("users", {}),
    ("user_create", {}),
    ("user_edit", {"pk": "user"}),
    # Profils de droits (version 1.2.0).
    ("roles", {}),
    ("profile_create", {}),
    ("profile_edit", {"code": "reader"}),
    ("teachers", {}),
    ("teacher_create", {}),
    ("teacher_order", {}),  # « Changer l'ordre » des professeurs (version 0.7.0-rc2)
    ("teacher_edit", {"pk": "teacher"}),
    ("lists", {}),
    ("list_order", {"kind": "instruments"}),  # « Changer l'ordre »
    ("list_item_edit", {"kind": "instruments", "pk": "instrument"}),
    ("settings", {}),
    # Une page par sujet des réglages (version 0.7.0-rc2), et « Données et sécurité ».
    ("settings_subject", {"subject": "reservation"}),
    ("settings_subject", {"subject": "etablissement"}),
    ("settings_subject", {"subject": "accessibilite"}),
    ("embed", {}),
    ("data_security", {}),
    ("data_settings", {"subject": "conservation"}),
    ("data_settings", {"subject": "informations"}),
    ("data_settings", {"subject": "connexions"}),
    # Textes du site (version 0.7.0-rc6) : l'administrateur des tests a le droit « Modifier les textes du site ».
    ("site_texts", {}),
    ("site_text_edit", {"key": "accueil.titre"}),
    ("site_text_edit", {"key": "annulation.motifs"}),
    ("mail", {}),
    ("mail_detail", {"pk": "mail"}),
    ("security", {}),
    ("blocklist", {}),
    ("blocklist_from_operation", {"pk": "operation"}),
]
# Pages de confirmation (GET sans effet, POST = action).
CONFIRM_ROUTES = [
    ("user_deactivate", {"pk": "user"}),
    ("user_reset_mfa", {"pk": "user"}),
    ("user_delete", {"pk": "user"}),  # compte actif : page d'explication sans formulaire (suppression, version 0.4.1)
    ("teacher_delete", {"pk": "teacher"}),
    ("list_item_delete", {"kind": "instruments", "pk": "instrument"}),
    ("user_ldap_link", {"pk": "user"}), ("user_ldap_unlink", {"pk": "user"}),  # annuaire (05-connexion-annuaire.md)
    ("blocklist_delete", {"pk": "blocked"}),
    ("mail_retry_all", {}),
    ("mail_cancel", {"pk": "mail"}),  # confirmation avant d'annuler un e-mail (audit ux-agents#4)
]
# Anciennes adresses du lien avec Outlook (retiré en version 0.7.0-rc2) : en GET comme en POST, l'administrateur revient
# à la liste des réglages ou à la fiche du professeur, sans rien enregistrer ; les autres rôles sont refusés comme
# ailleurs (administration/tests/test_retrait_outlook.py).
RETIRED_ROUTES = [
    ("settings_subject", {"subject": "outlook"}),
    ("teacher_outlook", {"pk": "teacher"}),
    ("teacher_outlook_renew", {"pk": "teacher"}),
    ("teacher_outlook_revoke", {"pk": "teacher"}),
]
# Actions qui n'acceptent que POST.
ACTION_ROUTES = [
    ("user_reactivate", {"pk": "user"}),
    ("user_invite", {"pk": "user"}),
    ("user_links_cancel", {"pk": "user"}),
    ("user_phone_activation", {"pk": "user"}),
    ("user_password_link", {"pk": "user"}),
    ("user_unlock", {"pk": "user"}),
    ("teacher_toggle", {"pk": "teacher"}),
    ("teacher_move", {"pk": "teacher"}),
    ("list_item_toggle", {"kind": "instruments", "pk": "instrument"}),
    ("list_item_move", {"kind": "instruments", "pk": "instrument"}),
    ("mail_retry", {"pk": "mail"}),
    ("blocklist_import", {}),
    ("blocklist_import_held", {}),  # décision sur les domaines mis de côté par un import (audit ux-agents#14)
    ("site_text_reset", {"key": "accueil.titre"}),  # « Remettre le texte d'origine »
    ("profile_delete", {"code": "admin"}),  # profil qui a des comptes (self.admin) : refusé, rien n'est supprimé
]


def login(client, user):
    """Session d'agent connecté avec double authentification validée (comme après la vraie connexion)."""
    client.force_login(user)
    session = client.session
    session["mfa_verified"] = True
    # Heure de la connexion, posée par accounts.authentication.complete_login : c'est aussi la preuve d'une double
    # authentification récente (accounts/recent_proof.py), exigée par certaines opérations dans les 5 minutes.
    session["staff_login_at"] = int(timeutils.now().timestamp())
    session.save()
    return client


def url(name, **kwargs):
    return reverse(f"administration:{name}", kwargs=kwargs or None)


def messages_of(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def make_mail(status=OutboundEmail.Status.PENDING, kind="family_confirmation", to="famille@example.invalid", **extra):
    values = dict(
        kind=kind,
        dedupe_key=f"test:{kind}:{OutboundEmail.objects.count()}:{to}",
        to_address=to,
        subject="Rendez-vous confirmé",
        body_text="Texte secret avec un lien https://exemple.invalid/rendez-vous/jeton-secret/",
        status=status,
    )
    values.update(extra)
    return OutboundEmail.objects.create(**values)


class PageInspector(HTMLParser):
    """Relève ce qui compte pour l'accessibilité et la politique de sécurité du contenu."""

    def __init__(self):
        super().__init__()
        self.h1 = 0
        self.ids = []
        self.label_for = []
        self.fields = []  # (id, type, aria-label)
        self.inline_scripts = 0
        self.script_sources = []
        self.style_tags = 0
        self.event_attributes = []
        self.captions = 0
        self.tables = 0
        self.forms = []  # (method, a un jeton CSRF)
        self._current_form = None
        self._in_script = False
        self._script_has_code = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        for name in attributes:
            if name.startswith("on"):
                self.event_attributes.append(name)
        if "id" in attributes:
            self.ids.append(attributes["id"])
        if tag == "h1":
            self.h1 += 1
        elif tag == "label" and "for" in attributes:
            self.label_for.append(attributes["for"])
        elif tag in ("input", "select", "textarea"):
            if attributes.get("type") != "hidden":
                self.fields.append((attributes.get("id"), attributes.get("type"), attributes.get("aria-label")))
            if tag == "input" and attributes.get("name") == "csrfmiddlewaretoken" and self._current_form is not None:
                self._current_form["csrf"] = True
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


class AdminTestCase(TestCase):
    """Un administrateur connecté (self.admin), un professeur, un instrument et un compte à manipuler."""

    def setUp(self):
        from core.models import Instrument

        # Droit « Modifier les textes du site » : les pages « Textes du site » sont essayées avec les autres pages.
        # Sans lui : administration/tests/test_admin_textes.py.
        self.admin = make_user(role=Role.ADMIN, contacts="all", can_edit_texts=True)
        login(self.client, self.admin)
        self.teacher = Teacher.objects.create(display_name="Alice Martin", discipline="Violon", position=1)
        self.other_teacher = Teacher.objects.create(display_name="Bruno Petit", discipline="Piano", position=2)
        self.instrument = Instrument.objects.create(name="Violon", position=1)
        self.agent = make_user(role=Role.READER)
        self.agent.full_name = "Agent à gérer"
        # Le compte à gérer a déjà un mot de passe et une double authentification (cas le plus courant).
        self.agent.totp_secret = "JBSWY3DPEHPK3PXP"
        self.agent.totp_confirmed_at = timeutils.now()
        self.agent.save(update_fields=["full_name", "totp_secret", "totp_confirmed_at"])

    # --- Aides --------------------------------------------------------------------------

    def routes(self):
        """Résout les identifiants symboliques (« user », « teacher »…) des tables de routes ci-dessus."""
        from core.models import BlockedEmail, BulkCancellation

        mail = make_mail()
        blocked, _ = BlockedEmail.objects.get_or_create(kind=BlockedEmail.Kind.DOMAIN, value="spam.example")
        operation, _ = BulkCancellation.objects.get_or_create(
            key="0" * 32, defaults={"created_by": self.admin, "reason": "Réservation frauduleuse"}
        )
        values = {
            "user": self.agent.pk,
            "teacher": self.teacher.pk,
            "instrument": self.instrument.pk,
            "mail": mail.pk,
            "blocked": blocked.pk,
            "operation": operation.pk,
        }

        def resolve(table):
            return [(name, {key: values.get(value, value) for key, value in kwargs.items()}) for name, kwargs in table]

        return resolve(PAGE_ROUTES), resolve(CONFIRM_ROUTES), resolve(ACTION_ROUTES)

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)

    def make_agent(self, role=Role.READER, **extra):
        return make_user(role=role, **extra)

    def locked_until(self, minutes=10):
        return timeutils.now() + dt.timedelta(minutes=minutes)
