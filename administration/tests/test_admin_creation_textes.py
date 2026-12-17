"""Page « Créer un compte » : les textes ne citent que les modes de connexion activés (relecture C×D).

Avec la connexion Microsoft seule (annuaire désactivé), l'introduction et l'aide de l'adresse e-mail parlaient encore de
l'annuaire et du « mot de passe de sa session », contre la règle « rien de l'annuaire quand la fonction est désactivée »
(docs/cadrage/05-connexion-annuaire.md, point 7 ; 06-connexion-oidc.md, point 4). Avec les deux fonctions, le compte
Microsoft n'était pas cité. Avec l'annuaire seul, les textes restent identiques au caractère près.
"""

import html
import re

from django.test import override_settings

from accounts.tests.ldap_helpers import ldap_settings
from administration.tests.admin_helpers import AdminTestCase
from administration.tests.test_admin_oidc import SETTINGS as OIDC_SETTINGS
from administration.tests.test_admin_oidc import url

NBSP = " "
DIRECTORY_INTRO = (
    f"La personne recevra un e-mail{NBSP}: une invitation pour choisir son mot de passe (compte local), ou "
    "un lien d'activation qui lui demandera le mot de passe de sa session (compte de l'annuaire). Elle "
    "activera ensuite la double authentification."
)
DIRECTORY_HELP = (
    "C'est l'identifiant de connexion. L'invitation (compte local) ou l'e-mail d'activation (compte de "
    "l'annuaire) est envoyé à cette adresse."
)


class CreatePageTextsTests(AdminTestCase):
    def page_text(self):
        response = self.client.get(url("user_create"))
        self.assertEqual(response.status_code, 200)
        return html.unescape(re.sub(r"<[^>]+>", " ", response.content.decode())), response

    @override_settings(RESCO_LDAP_URI="", **OIDC_SETTINGS)
    def test_microsoft_seul_aucun_texte_de_l_annuaire(self):
        text, response = self.page_text()
        self.assertNotIn("annuaire", text.lower())
        self.assertNotIn("mot de passe de sa session", text)
        self.assertIn("où elle se connectera avec son compte Microsoft de la collectivité", text)
        self.assertEqual(
            response.context["form"].fields["email"].help_text,
            "C'est l'identifiant de connexion d'un compte local. L'invitation (compte local) ou l'e-mail "
            "d'activation (compte Microsoft) est envoyé à cette adresse.",
        )

    def test_annuaire_seul_textes_inchanges(self):
        with ldap_settings(), override_settings(RESCO_OIDC_ISSUER=""):
            text, response = self.page_text()
        self.assertIn(DIRECTORY_INTRO, html.unescape(response.content.decode()))
        self.assertEqual(response.context["form"].fields["email"].help_text, DIRECTORY_HELP)
        self.assertNotIn("Microsoft", text)

    def test_les_deux_fonctions_les_deux_modes_cites(self):
        with ldap_settings(), override_settings(**OIDC_SETTINGS):
            text, response = self.page_text()
        self.assertIn("mot de passe de sa session (compte de l'annuaire), ou un lien d'activation où elle se connectera "
                      "avec son compte Microsoft de la collectivité. Elle activera ensuite", text)
        self.assertIn("compte de l'annuaire ou Microsoft", response.context["form"].fields["email"].help_text)

    @override_settings(RESCO_LDAP_URI="", RESCO_OIDC_ISSUER="")
    def test_aucune_fonction_texte_d_origine(self):
        text, _response = self.page_text()
        self.assertIn(
            "La personne recevra un e-mail d'invitation pour choisir son mot de passe puis activer la double "
            "authentification.",
            text,
        )
        self.assertNotIn("annuaire", text.lower())
        self.assertNotIn("Microsoft", text)


class TeacherCreatePageTextsTests(AdminTestCase):
    """Version 1.0.0 : « Ajouter un professeur » demande aussi le mode de connexion, avec la même règle de textes."""

    def page_text(self):
        response = self.client.get(url("teacher_create"))
        self.assertEqual(response.status_code, 200)
        return html.unescape(re.sub(r"<[^>]+>", " ", response.content.decode())), response

    @override_settings(RESCO_LDAP_URI="", **OIDC_SETTINGS)
    def test_microsoft_seul_aucun_texte_de_l_annuaire(self):
        text, response = self.page_text()
        self.assertNotIn("annuaire", text.lower())
        self.assertIn("Compte Microsoft de la collectivité", text)
        self.assertIn("(compte Microsoft) y est envoyé", response.context["form"].fields["account_email"].help_text)

    def test_annuaire_seul_aucun_texte_de_microsoft(self):
        with ldap_settings(), override_settings(RESCO_OIDC_ISSUER=""):
            text, response = self.page_text()
        self.assertNotIn("Microsoft", text)
        self.assertIn("Annuaire de la collectivité", text)
        self.assertIn("(compte de l'annuaire) y est envoyé", response.context["form"].fields["account_email"].help_text)

    def test_les_deux_fonctions_les_deux_modes_cites(self):
        with ldap_settings(), override_settings(**OIDC_SETTINGS):
            text, response = self.page_text()
        self.assertIn("compte de secours si l'annuaire ou Microsoft ne répond plus", text)
        self.assertIn(
            "(compte de l'annuaire ou Microsoft) y est envoyé", response.context["form"].fields["account_email"].help_text
        )

    @override_settings(RESCO_LDAP_URI="", RESCO_OIDC_ISSUER="")
    def test_aucune_fonction_pas_de_mode_de_connexion(self):
        text, response = self.page_text()
        self.assertNotIn("auth_mode", response.context["form"].fields)
        self.assertNotIn("annuaire", text.lower())
        self.assertNotIn("Microsoft", text)
