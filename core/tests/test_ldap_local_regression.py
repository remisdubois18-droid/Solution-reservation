"""Connexion par l'annuaire ACTIVÉE : les comptes locaux se comportent exactement comme avant.

Référence : docs/cadrage/05-connexion-annuaire.md, objectif O2, décision D11, sections 9.8, 12.1 et 15.1 (ligne
« Régression locale avec LDAP activé »).

Chaque classe « …WithLdapTests » hérite d'une classe de tests EXISTANTE et la rejoue telle quelle : page de
connexion, connexion réussie et refusée, verrouillage, limitation de débit, mot de passe oublié et
réinitialisation, invitation, changement de mot de passe, double authentification, déblocage, sécurité et
accessibilité des pages. Seules différences :
- des réglages LDAP complets et valides (ldap_settings de accounts/tests/ldap_helpers.py) : la fonction est
  active, la page de connexion affiche l'aide sur le mot de passe de session ;
- tout ce qui parle à l'annuaire (accounts.directory : lookup, find_entry, authenticate, diagnose et le
  chargement de la bibliothèque ; accounts.authentication.check_ldap_password) est remplacé par une erreur.
  Un compte local ne doit JAMAIS s'en servir : l'appel échoue, et il est aussi noté, pour qu'un
  `except Exception` qui avalerait l'erreur soit quand même vu à la fin du test.

Les classes existantes sont désignées par leur module (`login_tests.LoginPageTests`), jamais importées par leur
nom : sinon le lanceur de tests les exécuterait une seconde fois depuis ce fichier, sans l'annuaire.

LocalPagesWithLdapTests vérifie en plus que la page locale est strictement inchangée, au lien d'aide près (D11),
et les classes « …WithLdapPagesTests » appliquent les contrôles de sécurité et d'accessibilité des pages de
connexion à la page d'activation de l'annuaire.
"""

import html as html_lib
import re
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.test import Client
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import authentication, directory, views
from accounts.tests import test_login as login_tests
from accounts.tests import test_mfa as mfa_tests
from accounts.tests import test_pages as pages_tests
from accounts.tests import test_password as password_tests
from accounts.tests import test_reset as reset_tests
from accounts.tests import test_services as services_tests
from accounts.tests.helpers import AccountsTestCase
from accounts.tests.ldap_helpers import LdapTestMixin, ldap_settings, make_ldap_agent

# Fonctions qui parlent à l'annuaire (ou chargent sa bibliothèque) : interdites pour un compte local.
DIRECTORY_FUNCTIONS = ("lookup", "find_entry", "authenticate", "diagnose", "_ldap3")

LDAP_LOGIN_URL = "/gestion/connexion-annuaire"  # ancienne adresse : renvoie vers la page de connexion commune
# Les deux seuls ajouts aux pages locales quand la fonction est activée (section 4.4). Une seule page de connexion
# pour tous les agents (version 0.7.0-rc10) : l'aide dit quel mot de passe saisir pour un compte de l'annuaire.
# Partie propre à l'annuaire de la page de connexion : l'aide, puis le champ du code (audit du 21/12/2026, AUT-01 : un
# compte de l'annuaire donne son code dans le même envoi que son mot de passe), jusqu'à la fin du bloc de ce champ
# (aide du champ « code », puis fermeture du bloc ; le champ n'est jamais en erreur : il est facultatif).
LOGIN_HELP = re.compile(
    r'<p class="form-note">Votre compte est relié à l\'annuaire de la collectivité.*?id="aide-code".*?</div>\s*</div>',
    re.S,
)
RESET_HELP = re.compile(r"<p>Si vous vous connectez avec le mot de passe de votre session.*?</p>", re.S)


def mock_refusing(case, module, name):
    """Remplace `module.name` par une fonction qui note l'appel dans case.directory_calls puis lève AssertionError."""
    label = f"{module.__name__}.{name}"

    def refuse(*args, **kwargs):
        case.directory_calls.append(label)
        raise AssertionError(f"appel interdit pour un compte local : {label}")

    return mock.patch.object(module, name, side_effect=refuse)


class DirectoryForbiddenMixin(LdapTestMixin):
    """Fonction annuaire activée (réglages valides), mais tout appel à l'annuaire échoue et est noté."""

    def setUp(self):
        self.directory_calls = []
        targets = [(directory, name) for name in DIRECTORY_FUNCTIONS]
        # check_ldap_password est aussi importée par son nom dans accounts.views.
        targets += [(authentication, "check_ldap_password"), (views, "check_ldap_password")]
        for module, name in targets:
            self.enterContext(mock_refusing(self, module, name))
        super().setUp()  # LdapTestMixin : réglages LDAP valides, disjoncteurs remis à zéro

    def tearDown(self):
        super().tearDown()
        self.assertEqual(self.directory_calls, [], "l'annuaire a été sollicité pour un compte local")


# ---------------------------------------------------------------------------
# Les classes existantes, rejouées avec la fonction activée
# ---------------------------------------------------------------------------


class LoginPageWithLdapTests(DirectoryForbiddenMixin, login_tests.LoginPageTests):
    """accounts/tests/test_login.py : page de connexion locale."""


class LoginSuccessWithLdapTests(DirectoryForbiddenMixin, login_tests.LoginSuccessTests):
    """accounts/tests/test_login.py : connexion réussie (mot de passe puis code)."""


class LoginFailureWithLdapTests(DirectoryForbiddenMixin, login_tests.LoginFailureTests):
    """accounts/tests/test_login.py : refus, message unique, empreinte factice."""


class LockoutWithLdapTests(DirectoryForbiddenMixin, login_tests.LockoutTests):
    """accounts/tests/test_login.py : verrouillage progressif (politique locale inchangée, D13)."""


class RateLimitWithLdapTests(DirectoryForbiddenMixin, login_tests.RateLimitTests):
    """accounts/tests/test_login.py : limitation de débit (compteurs partagés avec la page de l'annuaire)."""


class NextUrlWithLdapTests(DirectoryForbiddenMixin, login_tests.NextUrlTests):
    """accounts/tests/test_login.py : adresse de retour après la connexion."""


class PasswordResetRequestWithLdapTests(DirectoryForbiddenMixin, reset_tests.PasswordResetRequestTests):
    """accounts/tests/test_reset.py : « mot de passe oublié » (garde ajoutée pour les comptes de l'annuaire)."""


class PasswordResetConfirmWithLdapTests(DirectoryForbiddenMixin, reset_tests.PasswordResetConfirmTests):
    """accounts/tests/test_reset.py : lien de réinitialisation (réservé désormais aux comptes locaux)."""


class InvitationWithLdapTests(DirectoryForbiddenMixin, reset_tests.InvitationTests):
    """accounts/tests/test_reset.py : invitation d'un compte local."""


class PasswordChangeWithLdapTests(DirectoryForbiddenMixin, password_tests.PasswordChangeTests):
    """accounts/tests/test_password.py : changement de mot de passe (garde ajoutée pour les comptes de l'annuaire)."""


class VerifyCodeWithLdapTests(DirectoryForbiddenMixin, mfa_tests.VerifyCodeTests):
    """accounts/tests/test_mfa.py : saisie du code après le mot de passe local."""


class SetupWithLdapTests(DirectoryForbiddenMixin, mfa_tests.SetupTests):
    """accounts/tests/test_mfa.py : activation de la double authentification d'un compte local."""


class InvitationAndResetMailWithLdapTests(DirectoryForbiddenMixin, services_tests.InvitationAndResetMailTests):
    """accounts/tests/test_services.py : e-mails d'invitation et de réinitialisation d'un compte local."""


class ResetMfaWithLdapTests(DirectoryForbiddenMixin, services_tests.ResetMfaTests):
    """accounts/tests/test_services.py : réinitialisation de la double authentification d'un compte local."""


class UnlockWithLdapTests(DirectoryForbiddenMixin, services_tests.UnlockTests):
    """accounts/tests/test_services.py : déblocage d'un compte local."""


class ContentSecurityWithLdapTests(DirectoryForbiddenMixin, pages_tests.ContentSecurityTests):
    """accounts/tests/test_pages.py : aucun script ni style en ligne, en-têtes de sécurité."""


class AccessibilityWithLdapTests(DirectoryForbiddenMixin, pages_tests.AccessibilityTests):
    """accounts/tests/test_pages.py : titres, libellés, erreurs reliées aux champs, ponctuation."""


class TitleWithLdapTests(DirectoryForbiddenMixin, pages_tests.TitleTests):
    """accounts/tests/test_pages.py : titres de page distincts et signalant les erreurs."""


# ---------------------------------------------------------------------------
# Page locale inchangée au lien d'aide près (D11)
# ---------------------------------------------------------------------------


def normalized(response):
    """Page sans ce qui change d'une réponse à l'autre (jeton CSRF) ni les blancs entre les balises."""
    text = response.content.decode()
    text = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', "", text)
    return re.sub(r">\s+<", "><", text).strip()


def visible_text(fragment):
    return html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))


class LocalPagesWithLdapTests(DirectoryForbiddenMixin, AccountsTestCase):
    def pages(self, path, data=None):
        """La même demande (GET, ou POST si `data`), fonction activée puis désactivée, chaque fois depuis un
        nouveau navigateur."""

        def ask():
            return Client().post(path, data) if data is not None else Client().get(path)

        enabled = ask()
        with ldap_settings(RESCO_LDAP_URI=""):
            disabled = ask()
        return enabled, disabled

    def assertSameExceptHelp(self, path, help_paragraph, data=None):
        enabled, disabled = self.pages(path, data)
        self.assertEqual(enabled.status_code, disabled.status_code)
        self.assertIs(enabled.context["ldap_enabled"], True)
        self.assertIs(disabled.context["ldap_enabled"], False)
        page = normalized(enabled)
        self.assertEqual(len(help_paragraph.findall(page)), 1, "l'aide doit figurer une fois")
        self.assertEqual(help_paragraph.sub("", page), normalized(disabled))
        return help_paragraph.search(page).group(0)

    def test_page_de_connexion_identique_au_lien_d_aide_pres(self):
        login = reverse("accounts:login")
        help_text = self.assertSameExceptHelp(login, LOGIN_HELP)
        self.assertIn("Saisissez le mot de passe de votre session", help_text)
        self.assertNotIn("href=", help_text)  # plus de lien vers une autre page de connexion
        self.assertSameExceptHelp(login + "?suite=/gestion/agenda", LOGIN_HELP)

    def test_refus_identiques_au_lien_d_aide_pres(self):
        login = reverse("accounts:login")
        for data in (
            {"email": "", "password": ""},
            {"email": self.user.email, "password": "mauvais"},
            {"email": "personne@example.invalid", "password": "mauvais"},
        ):
            with self.subTest(saisie=data):
                self.assertSameExceptHelp(login, LOGIN_HELP, data)

    def test_mot_de_passe_oublie_identique_a_l_aide_pres(self):
        reset = reverse("accounts:password_reset_request")
        help_text = self.assertSameExceptHelp(reset, RESET_HELP)
        self.assertIn("se change auprès de la DSI", help_text)
        self.assertSameExceptHelp(reset, RESET_HELP, {"email": "pas-une-adresse"})

    def test_typographie_des_aides(self):
        """Espaces insécables avant « ? » et « : » (règle des gabarits du projet)."""
        for path, help_paragraph in (
            (reverse("accounts:login"), LOGIN_HELP),
            (reverse("accounts:password_reset_request"), RESET_HELP),
        ):
            with self.subTest(page=path):
                text = visible_text(help_paragraph.search(self.client.get(path).content.decode()).group(0))
                self.assertNotRegex(text, r" [?!;:]")
                self.assertRegex(text, "\u00a0[?:]")

    def test_la_fonction_est_bien_activee_et_l_annuaire_bien_surveille(self):
        """Contrôle des classes ci-dessus : la fonction est active (l'ancienne adresse de l'annuaire renvoie vers la
        page commune au lieu de répondre 404), et un appel à l'annuaire est bien vu."""
        self.assertRedirects(self.client.get(LDAP_LOGIN_URL), reverse("accounts:login"), fetch_redirect_response=False)
        with self.assertRaises(AssertionError):
            directory.authenticate("entryUUID:4a99bca2-5d87-1041-9680-1318d26c2045", "x")
        with self.assertRaises(AssertionError):
            views.check_ldap_password(self.user, "x")
        self.assertEqual(
            self.directory_calls, ["accounts.directory.authenticate", "accounts.views.check_ldap_password"]
        )
        self.directory_calls.clear()  # ces deux appels sont ceux du contrôle, pas une régression

    def test_compte_local_connecte_pendant_une_panne_de_l_annuaire(self):
        """Section 12.1 : l'annuaire injoignable (ici : toute fonction de l'annuaire lève une erreur), un compte local
        se connecte normalement, de bout en bout."""
        self.full_login()
        self.assertTrue(self.is_mfa_verified())
        self.assertEqual(self.client.get(reverse("accounts:password_change")).status_code, 200)


# ---------------------------------------------------------------------------
# Contrôles des pages de connexion appliqués aux pages de l'annuaire
# ---------------------------------------------------------------------------


class LdapPagesMixin(DirectoryForbiddenMixin):
    """Ajoute aux pages contrôlées par accounts/tests/test_pages.py la page d'activation d'un compte de l'annuaire
    (formulaire vide, avec erreurs) : aucune ne sollicite l'annuaire."""

    def _load_pages(self):
        pages = super()._load_pages()
        agent = make_ldap_agent(with_mfa=False)
        uid = urlsafe_base64_encode(force_bytes(agent.pk))
        link = reverse("accounts:ldap_activation", args=[uid, default_token_generator.make_token(agent)])
        pages["activation par l'annuaire"] = Client().get(link)
        pages["activation par l'annuaire (erreurs)"] = Client().post(link, {"password": ""})
        return pages


class ContentSecurityWithLdapPagesTests(LdapPagesMixin, pages_tests.ContentSecurityTests):
    pass


class AccessibilityWithLdapPagesTests(LdapPagesMixin, pages_tests.AccessibilityTests):
    pass


class TitleWithLdapPagesTests(LdapPagesMixin, pages_tests.TitleTests):
    pass
