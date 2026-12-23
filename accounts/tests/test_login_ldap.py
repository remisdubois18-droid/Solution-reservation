"""Connexion d'un compte de l'annuaire sur la page de connexion COMMUNE (version 0.7.0-rc10), et pages de mot de passe
d'un compte de l'annuaire.

Une seule page de connexion pour tous les agents. Depuis l'audit du 21/12/2026 (AUT-01), un compte de l'annuaire se
connecte EN UN SEUL ENVOI sur la page « Connexion » : adresse, mot de passe de sa session et code (code de
l'application d'authentification ou code de secours). Le code est vérifié (sans être consommé) AVANT tout échange avec
l'annuaire : code absent ou faux, refus avec le message unique et AUCUN appel à l'annuaire (un code faux compte comme
un échec de code, verrouillage progressif). Puis le mot de passe est vérifié par l'annuaire (budget d'échecs du
compte, section 8.3), le code est consommé et l'agent est connecté, sans passer par la page du code. Les anciennes
adresses « connexion-annuaire » et « connexion-annuaire/secours » renvoient vers la page commune.

L'annuaire est remplacé par un faux `accounts.directory.authenticate` (réponse imposée, appels comptés). Les essais de
bout en bout passent par le vrai accounts.directory : avec le faux annuaire de ldap_helpers.py, puis avec le banc
OpenLDAP réel (ignorés si le banc ne tourne pas, sauf avec RESCO_BANC_REQUIS=1).

Réglages par défaut (ldap_settings) : seuil d'AD S = 5 et fenêtre W = 30 minutes, donc N = 3 mots de passe refusés
avant une suspension de 35 minutes.

- RefusalsBeforeDirectoryTests : compte inconnu, désactivé, verrouillé, pas encore activé : AUCUN appel à
  l'annuaire, message unique, empreinte factice ; réponses identiques ;
- OneStepLoginTests : mot de passe de session et code dans le même envoi, adresse de retour, code absent ou faux
  (aucun appel à l'annuaire), code de secours ;
- DirectoryOutcomeTests, PasswordBudgetTests : issues de l'annuaire, messages, journal, suspension, exceptions ;
- OldAddressesTests, LoginPageTests, DisabledFeatureTests, RateLimitTests : anciennes adresses, page commune,
  fonction désactivée, compteurs ;
- LocalPasswordGuardsTests : changement de mot de passe, « mot de passe oublié », liens d'un compte de l'annuaire ;
- FakeDirectoryEndToEndTests et BancEndToEndTests : de bout en bout, jusqu'à l'annuaire (faux, puis réel).
"""

import datetime as dt
import re
from unittest import mock

from django.contrib.auth import login as django_login
from django.contrib.auth.hashers import check_password
from django.contrib.auth.tokens import default_token_generator
from django.db import DatabaseError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts import directory, recovery, totp, views
from accounts.directory import DirectoryResult
from accounts.forms import (
    LDAP_OUT_OF_SERVICE_MESSAGE,
    LDAP_UNAVAILABLE_MESSAGE,
    LOGIN_FAILED_MESSAGE,
    TOO_MANY_ATTEMPTS_MESSAGE,
)
from accounts.tests.helpers import (
    FIXED_TIME,
    NEW_PASSWORD,
    PASSWORD,
    clock_at,
    code_for,
    hidden_value,
    make_agent,
    messages_of,
)
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    SENTINEL_PASSWORD,
    FakeDirectory,
    LdapTestCase,
    fake_ldap,
    fresh_code,
    ldap_settings,
    make_ldap_agent,
)
from accounts.tests.test_directory_banc import (
    MAILS,
    PASSWORDS,
    BancMixin,
    admin_connection,
    agent_dn,
    entry_attributes,
)
from accounts.tests.test_pages import inline_code_problems
from accounts.tokens import reset_token_generator
from core import timeutils
from core.models import OutboundEmail, RateLimitBucket, SecurityEvent, StaffUser

LOGIN_URL = "/gestion/connexion"
OLD_LDAP_URL = "/gestion/connexion-annuaire"
OLD_RECOVERY_URL = "/gestion/connexion-annuaire/secours"
CODE_URL = "/gestion/connexion/code"

ACCEPTED = DirectoryResult(directory.OK)
REFUSED = DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="password")


def normalized(response, *saisies):
    """Page sans ce qui dépend légitimement de la saisie (jeton CSRF, valeurs recopiées) : pour comparer des refus."""
    html = response.content.decode()
    html = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', "", html)
    for value in saisies:
        html = html.replace(value, "SAISIE")
    return response.status_code, html


class LdapLoginTestCase(LdapTestCase):
    """Réglages LDAP valides, un agent de l'annuaire avec double authentification (self.agent), codes calculés à un
    instant fixe, et un faux `directory.authenticate` (self.authenticate) qui accepte le mot de passe par défaut."""

    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.authenticate = self.enterContext(mock.patch.object(directory, "authenticate", return_value=ACCEPTED))
        self.enterContext(clock_at())

    def post(self, user=None, password=AGENT_PASSWORD, email=None, client=None, code=None, **extra):
        """L'envoi unique de la page commune : adresse, mot de passe de session et code (par défaut le code juste du
        compte à l'instant fixe ; "" pour ne pas en donner)."""
        user = user or self.agent
        if code is None:
            code = fresh_code(user) if user.totp_secret else ""
        data = {"email": user.email if email is None else email, "password": password, "code": code, **extra}
        return (client or self.client).post(reverse("accounts:login"), data)

    def login(self, client=None, **options):
        """Connexion réussie en un seul envoi (audit du 21/12/2026, AUT-01) ; renvoie la réponse."""
        return self.post(client=client, **options)

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)

    def last_failure(self):
        return self.events("login_failed").order_by("pk").last()

    def fresh(self, user=None):
        return StaffUser.objects.get(pk=(user or self.agent).pk)

    def wrong_code(self, user=None):
        """Un code à 6 chiffres qui n'est valable à aucun pas de la fenêtre de tolérance."""
        valid = {code_for(user or self.agent, FIXED_TIME + delta) for delta in (-30, 0, 30)}
        return next(code for code in ("123456", "654321", "111111") if code not in valid)

    def assertLoggedIn(self, client=None):
        session = (client or self.client).session
        self.assertEqual(session.get("_auth_user_id"), str(self.agent.pk))
        self.assertIs(session.get("mfa_verified"), True)

    def assertNotLoggedIn(self, client=None):
        session = (client or self.client).session
        self.assertNotIn("_auth_user_id", session)
        self.assertNotIn("mfa_verified", session)

    def assertRefused(self, response, reason, calls=0):
        """Refus sur la page commune : statut 200, message unique, aucune étape intermédiaire."""
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, calls)
        self.assertEqual(self.last_failure().detail["reason"], reason)
        self.assertNotLoggedIn()
        self.assertNotIn("pre_mfa_user_id", self.client.session)


# ---------------------------------------------------------------------------
# Refus avant tout échange avec l'annuaire
# ---------------------------------------------------------------------------


class RefusalsBeforeDirectoryTests(LdapLoginTestCase):
    def test_compte_inconnu(self):
        response = self.post(email="personne@example.invalid")
        self.assertRefused(response, "unknown_account")
        self.assertIsNone(self.last_failure().user)

    def test_compte_inactif(self):
        user = make_ldap_agent(is_active=False)
        self.assertRefused(self.post(user), "inactive_account")
        self.assertEqual(self.last_failure().detail["source"], "ldap")

    def test_compte_verrouille_par_des_codes_faux(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(
            failed_logins=5, locked_until=timeutils.now() + dt.timedelta(minutes=1)
        )
        self.assertRefused(self.post(), "locked_account")

    def test_double_authentification_non_activee(self):
        """Première connexion : seulement par le lien d'activation reçu par e-mail."""
        user = make_ldap_agent(with_mfa=False)
        self.assertRefused(self.post(user), "ldap_not_activated")

    def test_empreinte_factice_dans_chaque_refus(self):
        cases = {
            "inactif": {"user": make_ldap_agent(is_active=False)},
            "sans double authentification": {"user": make_ldap_agent(with_mfa=False)},
        }
        for name, options in cases.items():
            with self.subTest(cas=name):
                with mock.patch("accounts.views.check_password", wraps=check_password) as spy:
                    self.post(**options)
                self.assertEqual(spy.call_count, 1)
        self.assertEqual(self.authenticate.call_count, 0)

    def test_reponse_identique_quel_que_soit_le_motif(self):
        """Même statut, même page : rien ne dit si le compte existe, s'il est local ou de l'annuaire, désactivé, pas
        encore activé, si le code est absent ou faux, ou si seul le mot de passe est faux (le code, lui, étant juste)."""
        self.authenticate.return_value = REFUSED
        local = make_agent()
        good = code_for(self.agent)  # juste pour self.agent : son mot de passe part bien à l'annuaire (cas 1)
        cases = (
            (self.agent, "Saisie-refusee-1", good),  # mot de passe refusé par l'annuaire
            (None, "Saisie-refusee-2", good),
            (make_ldap_agent(is_active=False), "Saisie-refusee-3", good),
            (make_ldap_agent(with_mfa=False), "Saisie-refusee-4", good),
            (local, "Saisie-refusee-5", good),
            (self.agent, "Saisie-refusee-6", self.wrong_code()),  # code faux : refusé avant l'annuaire
            (self.agent, "Saisie-refusee-7", "Saisie-sans-code"),  # code absent (texte qui n'est pas un code)
        )
        pages = []
        for user, password, code in cases:
            email = user.email if user else "personne@example.invalid"
            response = self.post(user=user or self.agent, email=email, password=password, code=code, client=Client())
            pages.append(normalized(response, email, password, code))
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertEqual(pages[0][0], 200)
        for page in pages[1:]:
            self.assertEqual(page, pages[0])
        self.assertIn(escape(LOGIN_FAILED_MESSAGE), pages[0][1])


# ---------------------------------------------------------------------------
# Mot de passe de session ET code, en un seul envoi sur la page commune (audit du 21/12/2026, AUT-01)
# ---------------------------------------------------------------------------


class OneStepLoginTests(LdapLoginTestCase):
    def test_connexion_reussie(self):
        session = self.client.session
        session["visiteur"] = "avant"
        session.save()
        key_before = self.client.session.session_key
        with mock.patch("accounts.authentication.login", wraps=django_login) as login_spy:
            response = self.post(password=SENTINEL_PASSWORD)
        # Connecté directement : pas de détour par la page du code.
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.authenticate.assert_called_once_with(self.agent.external_id, SENTINEL_PASSWORD)
        self.assertLoggedIn()
        self.assertEqual(login_spy.call_count, 1)
        self.assertEqual(self.events("login_password_ok").get().detail, {"source": "ldap"})
        session = self.client.session
        self.assertNotEqual(session.session_key, key_before)  # anti-fixation
        self.assertNotIn("visiteur", session)
        self.assertNotIn("pre_mfa_user_id", session)
        user = self.fresh()
        self.assertEqual(user.totp_last_step, totp.time_step())  # code consommé (anti-rejeu)
        self.assertEqual((user.failed_logins, user.ldap_failures, user.ldap_locked_until), (0, 0, None))
        self.assertEqual(self.events("login_success").count(), 1)
        self.assertEqual(self.events("login_failed").count(), 0)
        self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 200)
        self.assertEqual(self.authenticate.call_count, 1)

    def test_meme_code_rejoue_refuse_sans_appel(self):
        """Le code consommé par une connexion ne vaut plus : refusé avant l'annuaire."""
        code = fresh_code(self.agent)
        self.assertEqual(self.post(code=code).status_code, 302)
        self.client.logout()
        self.assertRefused(self.post(code=code), "ldap_bad_code", calls=1)

    def test_code_absent_refuse_sans_appel_a_l_annuaire(self):
        """Le mot de passe ne part vers l'annuaire qu'avec un code valable (inverse de l'ancien parcours, où il
        partait avant la demande du code)."""
        response = self.post(code="", password=SENTINEL_PASSWORD)
        self.assertRefused(response, "ldap_code_missing")
        self.assertNotContains(response, SENTINEL_PASSWORD)
        user = self.fresh()
        self.assertEqual((user.failed_logins, user.ldap_failures), (0, 0))
        self.assertFalse(self.events("mfa_failed").exists())

    def test_code_faux_avec_le_mot_de_passe(self):
        with mock.patch("accounts.views.check_password", wraps=check_password) as spy:
            response = self.post(code=self.wrong_code())
        self.assertRefused(response, "ldap_bad_code")  # aucun appel à l'annuaire
        self.assertEqual(spy.call_count, 1)  # empreinte factice
        user = self.fresh()
        self.assertEqual(user.failed_logins, 1)  # compté comme un code faux (politique locale)
        self.assertEqual(user.ldap_failures, 0)  # le mot de passe n'a pas été essayé
        self.assertEqual(self.events("mfa_failed").count(), 1)
        self.assertEqual(self.events("mfa_failed").get().detail["source"], "ldap")

    def test_cinq_codes_faux_verrouillent_le_compte_sans_aucun_appel(self):
        for _ in range(5):
            self.assertRefused(self.post(code=self.wrong_code(), client=Client()), "ldap_bad_code")
        user = self.fresh()
        self.assertEqual(user.failed_logins, 5)
        self.assertIsNotNone(user.locked_until)
        self.assertEqual(self.events("account_locked").count(), 1)
        self.assertRefused(self.post(client=Client()), "locked_account", calls=0)

    def test_code_de_secours(self):
        codes = recovery.generate(self.agent)
        response = self.post(code=codes[0])
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertLoggedIn()
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertEqual(recovery.remaining(self.fresh()), len(codes) - 1)
        self.assertEqual(self.events("recovery_code_used").count(), 1)

    def test_adresse_de_retour_conservee(self):
        page = self.client.get(LOGIN_URL + "?suite=/gestion/agenda")
        self.assertContains(page, '<input type="hidden" name="suite" value="/gestion/agenda">', html=True)
        response = self.login(suite="/gestion/agenda")
        self.assertRedirects(response, "/gestion/agenda", fetch_redirect_response=False)

    def test_adresse_de_retour_exterieure_refusee(self):
        response = self.login(suite="https://pirate.example/")
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_adresse_insensible_a_la_casse_et_aux_espaces(self):
        response = self.post(email=f"  {self.agent.email.upper()} ")
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertLoggedIn()

    def test_compte_desactive_apres_la_verification_du_code(self):
        """Compte désactivé entre la vérification du code et l'échange avec l'annuaire : refus, aucun appel, personne
        n'est connecté. Le code, lui, est consommé (un code, un seul envoi : relecture de AUT-01)."""
        real = views._consume_login_code

        def consumed_then_disabled(request, user, method, code):
            result = real(request, user, method, code)
            StaffUser.objects.filter(pk=self.agent.pk).update(is_active=False)
            return result

        with mock.patch.object(views, "_consume_login_code", side_effect=consumed_then_disabled):
            response = self.post()
        self.assertRefused(response, "inactive_account")
        self.assertEqual(self.fresh().totp_last_step, totp.time_step())

    def test_compte_de_l_annuaire_fonction_desactivee(self):
        """Fonction désactivée : le compte de l'annuaire n'a pas de mot de passe local, refus (message unique)."""
        with ldap_settings(RESCO_LDAP_URI=""):
            response = self.post()
        self.assertRefused(response, "no_password_yet")

    def test_compte_local_inchange(self):
        local = make_agent()
        response = self.client.post(reverse("accounts:login"), {"email": local.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.events("login_password_ok").get().detail, {})

    def test_aucun_mot_de_passe_conserve(self):
        self.authenticate.return_value = REFUSED
        response = self.post(password=SENTINEL_PASSWORD)
        self.assertNotContains(response, SENTINEL_PASSWORD)
        self.authenticate.return_value = ACCEPTED
        response = self.login(password=SENTINEL_PASSWORD)
        self.assertEqual(response.status_code, 302)
        for value in SecurityEvent.objects.values_list("detail", flat=True):
            self.assertNotIn(SENTINEL_PASSWORD, str(value))
            self.assertNotIn(self.agent.email, str(value))  # ni l'adresse saisie (empreinte seulement)
        self.assertNotIn(SENTINEL_PASSWORD, str(dict(self.client.session)))
        self.assertNotIn(SENTINEL_PASSWORD, str(list(RateLimitBucket.objects.values_list("key", flat=True))))


# ---------------------------------------------------------------------------
# Issues de l'annuaire, messages et journal
# ---------------------------------------------------------------------------


class DirectoryOutcomeTests(LdapLoginTestCase):
    """Mot de passe refusé, entrée plus reconnue : message unique. Panne ou réglage fautif : un message qui conduit à
    prévenir l'administrateur. Le journal garde chaque fois le motif exact."""

    CASES = (
        # (réponse de l'annuaire, raison, (événement d'alerte, détail) ou None, message affiché, échecs comptés)
        (REFUSED, "ldap_bad_password", None, LOGIN_FAILED_MESSAGE, 1),
        (
            DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="ad_expired"),
            "ldap_bad_password",
            None,
            LOGIN_FAILED_MESSAGE,
            1,
        ),
        (
            DirectoryResult(directory.UNAVAILABLE, detail="timeout"),
            "ldap_unavailable",
            ("ldap_unavailable", {"cause": "timeout"}),
            LDAP_UNAVAILABLE_MESSAGE,
            0,
        ),
        (
            DirectoryResult(directory.UNAVAILABLE, counts_as_failure=True, detail="agent_bind_51"),
            "ldap_unavailable",
            ("ldap_unavailable", {"cause": "agent_bind_51"}),
            LDAP_UNAVAILABLE_MESSAGE,
            1,
        ),
        (
            DirectoryResult(directory.SERVICE_REJECTED, detail="bind_49"),
            "ldap_service_rejected",
            ("ldap_service_rejected", {"step": "bind"}),
            LDAP_OUT_OF_SERVICE_MESSAGE,
            0,
        ),
        (
            DirectoryResult(directory.MISCONFIGURED, detail="config"),
            "ldap_misconfigured",
            ("ldap_config_error", {"problem": "config"}),
            LDAP_OUT_OF_SERVICE_MESSAGE,
            0,
        ),
        (DirectoryResult(directory.NOT_FOUND), "ldap_not_found", None, LOGIN_FAILED_MESSAGE, 0),
        (
            DirectoryResult(directory.IDENTITY_MISMATCH),
            "ldap_identity_mismatch",
            ("ldap_identity_mismatch", {}),
            LOGIN_FAILED_MESSAGE,
            0,
        ),
    )

    def test_chaque_issue(self):
        for result, reason, alert, message, failures in self.CASES:
            with self.subTest(statut=result.status, detail=result.detail):
                StaffUser.objects.filter(pk=self.agent.pk).update(ldap_failures=0, ldap_locked_until=None)
                SecurityEvent.objects.all().delete()
                RateLimitBucket.objects.all().delete()  # compteurs par adresse et plafond des alertes
                self.authenticate.return_value = result
                response = self.post(client=Client())
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, escape(message))
                failure = self.last_failure()
                self.assertEqual(failure.detail["reason"], reason)
                self.assertEqual(failure.detail["source"], "ldap")
                self.assertEqual(failure.detail.get("detail", ""), result.detail)
                self.assertEqual(failure.user, self.agent)
                alerts = SecurityEvent.objects.filter(kind__startswith="ldap_")
                if alert is None:
                    self.assertFalse(alerts.exists())
                else:
                    self.assertEqual([(event.kind, event.detail) for event in alerts], [alert])
                self.assertEqual(self.fresh().ldap_failures, failures)
                self.assertIsNone(self.fresh().ldap_locked_until)  # bail levé
                summary = re.search(r'<ul class="errorlist[^"]*">(.*?)</ul>', response.content.decode(), re.S).group(1)
                self.assertEqual(len(re.findall(r"<li>", summary)), 1)  # un seul message
                if result.detail:
                    self.assertNotIn(result.detail, re.sub(r'href="[^"]*"', "", summary))
        self.assertNotLoggedIn()

    def test_mot_de_passe_fait_d_espaces(self):
        response = self.post(password="   ")
        self.assertRefused(response, "ldap_bad_password")
        self.assertEqual(self.fresh().ldap_failures, 0)

    def test_exception_de_l_annuaire_jamais_d_erreur_500(self):
        self.authenticate.side_effect = RuntimeError("CN=Secret,OU=Agents,DC=ville,DC=local")
        response = self.post(password=SENTINEL_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(self.last_failure().detail["reason"], "ldap_misconfigured")
        event = self.events("ldap_config_error").get()
        self.assertEqual(event.detail, {"problem": "exception", "error": "RuntimeError"})
        everything = str(list(SecurityEvent.objects.values_list("detail", flat=True))) + response.content.decode()
        self.assertNotIn("Secret", everything)
        self.assertNotIn(SENTINEL_PASSWORD, everything)
        # Comptage pessimiste : l'échec compté d'avance reste, le bail court encore. Un nouvel essai immédiat est
        # refusé sans appel à l'annuaire.
        self.assertEqual(self.fresh().ldap_failures, 1)
        self.assertRefused(self.post(client=Client()), "ldap_locked", calls=1)

    def test_exception_hors_de_l_annuaire(self):
        with mock.patch.object(views, "check_ldap_password", side_effect=DatabaseError("base indisponible")):
            response = self.post()
        self.assertContains(response, escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(self.events("ldap_config_error").get().detail["error"], "DatabaseError")
        self.assertNotLoggedIn()

    def test_evenements_d_alerte_plafonnes(self):
        self.authenticate.return_value = DirectoryResult(directory.UNAVAILABLE, detail="network")
        for _ in range(5):
            self.post(client=Client())
        self.assertEqual(self.events("login_failed").count(), 5)  # chaque refus reste journalisé
        self.assertEqual(self.events("ldap_unavailable").count(), views.LDAP_ALERT_LIMIT)


class PasswordBudgetTests(LdapLoginTestCase):
    """Budget d'échecs de l'annuaire (section 8.3) vu depuis la page commune : N = 3, suspension de 35 minutes. Les
    essais s'arrêtent avant le seuil de verrouillage de l'annuaire : la session Windows de l'agent n'est pas bloquée."""

    def test_suspension_au_troisieme_refus(self):
        self.authenticate.return_value = REFUSED
        for number in (1, 2):
            self.assertRefused(self.post(), "ldap_bad_password", calls=number)
            self.assertEqual(self.fresh().ldap_failures, number)
        self.assertFalse(self.events("account_locked").exists())
        self.assertRefused(self.post(), "ldap_bad_password", calls=3)
        user = self.fresh()
        self.assertEqual(user.ldap_failures, 3)
        remaining = (user.ldap_locked_until - timeutils.now()).total_seconds() / 60
        self.assertAlmostEqual(remaining, 35, delta=0.5)
        self.assertEqual(self.events("account_locked").get().detail, {"minutes": 35, "failures": 3, "source": "ldap"})
        # Quatrième essai, même avec le bon mot de passe : refusé, sans appel à l'annuaire.
        self.authenticate.return_value = ACCEPTED
        self.assertRefused(self.post(), "ldap_locked", calls=3)
        self.assertEqual(self.fresh().failed_logins, 0)

    def test_succes_remet_le_budget_a_zero(self):
        self.authenticate.return_value = REFUSED
        self.post()
        self.post()
        self.authenticate.return_value = ACCEPTED
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.fresh().ldap_failures, 0)


# ---------------------------------------------------------------------------
# Anciennes adresses, page commune, fonction désactivée, compteurs
# ---------------------------------------------------------------------------


class OldAddressesTests(LdapLoginTestCase):
    def test_anciennes_adresses_renvoient_vers_la_page_commune(self):
        for url in (OLD_LDAP_URL, OLD_RECOVERY_URL):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), LOGIN_URL, fetch_redirect_response=False)
                self.assertRedirects(
                    self.client.get(url + "?suite=/gestion/agenda"),
                    LOGIN_URL + "?suite=/gestion/agenda",
                    fetch_redirect_response=False,
                )
                self.assertRedirects(
                    self.client.get(url + "?suite=https://pirate.example/"), LOGIN_URL, fetch_redirect_response=False
                )
                self.assertEqual(self.client.post(url, {"email": self.agent.email}).status_code, 405)
        self.assertEqual(self.authenticate.call_count, 0)


class LoginPageTests(LdapLoginTestCase):
    def test_une_seule_page_sans_lien_vers_une_autre(self):
        html = self.client.get(LOGIN_URL + "?suite=/gestion/agenda").content.decode()
        self.assertNotIn("Connexion avec l'annuaire", html)
        self.assertNotIn(OLD_LDAP_URL, html)
        self.assertIn("Saisissez le mot de passe de votre session", html)
        self.assertEqual(inline_code_problems(html), [])
        reset = self.client.get(reverse("accounts:password_reset_request")).content.decode()
        self.assertIn("il se change auprès de la DSI&nbsp;: cette page ne le modifie pas.", reset)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        response = self.post(client=client)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.authenticate.call_count, 0)
        page = client.get(LOGIN_URL)
        response = self.post(client=client, csrfmiddlewaretoken=hidden_value(page, "csrfmiddlewaretoken"))
        self.assertEqual(response.status_code, 302)


class DisabledFeatureTests(LdapLoginTestCase):
    """Fonction désactivée (RESCO_LDAP_URI vide, section D2) : adresses absentes, aucune trace sur les pages locales."""

    def test_adresses_absentes(self):
        user = make_ldap_agent(with_mfa=False)
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        activation = reverse("accounts:ldap_activation", args=[uid, default_token_generator.make_token(user)])
        with ldap_settings(RESCO_LDAP_URI=""):
            unknown = self.client.get("/gestion/connexion-inexistante")  # préfixe public : vraie 404
            for url in (OLD_LDAP_URL, OLD_RECOVERY_URL, activation):
                for method in ("get", "post", "put", "head"):
                    with self.subTest(url=url, method=method):
                        response = getattr(self.client, method)(url)
                        self.assertEqual(response.status_code, 404)
                        if method == "get":
                            self.assertEqual(response.content, unknown.content)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertFalse(SecurityEvent.objects.exists())

    def test_aucune_mention_de_l_annuaire_sur_les_pages_locales(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            pages = [
                self.client.get(reverse("accounts:login")),
                self.client.post(reverse("accounts:login"), {"email": "x@example.invalid", "password": "x"}),
                self.client.get(reverse("accounts:password_reset_request")),
            ]
        for response in pages:
            html = response.content.decode()
            self.assertNotRegex(html, r"(?i)annuaire|ldap|active directory|mot de passe de votre session")


class RateLimitTests(LdapLoginTestCase):
    def test_compteur_par_adresse_email(self):
        for _ in range(views.LOGIN_EMAIL_LIMIT):
            self.post(password="x", client=Client())
        response = self.post()  # bon mot de passe
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, escape(TOO_MANY_ATTEMPTS_MESSAGE), status_code=429)
        self.assertIn("Retry-After", response)
        self.assertNotLoggedIn()

    def test_meme_seuil_pour_un_compte_inconnu(self):
        self.authenticate.return_value = REFUSED
        known = [self.post(password="x").status_code for _ in range(views.LOGIN_EMAIL_LIMIT + 1)]
        unknown = [self.post(email="personne@example.invalid").status_code for _ in range(views.LOGIN_EMAIL_LIMIT + 1)]
        self.assertEqual(known, unknown)
        self.assertEqual(known[-1], 429)

    def test_compteur_par_adresse_ip(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 3):
            statuses = [self.post(email=f"b{n}@example.invalid").status_code for n in range(3)]
            response = self.post()
        self.assertEqual(statuses, [200, 200, 200])
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.authenticate.call_count, 0)


# ---------------------------------------------------------------------------
# Un compte de l'annuaire n'a pas de mot de passe local (section 11.2)
# ---------------------------------------------------------------------------


class LocalPasswordGuardsTests(LdapLoginTestCase):
    def agent_session(self, user):
        client = Client()
        client.force_login(user)
        session = client.session
        session["mfa_verified"] = True
        session.save()
        return client

    def test_changement_de_mot_de_passe_redirige(self):
        client = self.agent_session(self.agent)
        before = self.fresh().password
        for response in (
            client.get(reverse("accounts:password_change")),
            client.post(
                reverse("accounts:password_change"),
                {"old_password": "x", "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
            ),
        ):
            self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
            self.assertIn(
                "Votre mot de passe est géré par l'annuaire de la collectivité : adressez-vous à la DSI.",
                messages_of(response),
            )
        self.assertEqual(self.fresh().password, before)
        self.assertFalse(self.events("password_changed").exists())
        # Redirection AVANT toute lecture du formulaire : le compteur d'essais n'est pas touché.
        self.assertFalse(RateLimitBucket.objects.filter(key__startswith="password-change:").exists())
        # Un compte local garde sa page.
        local = make_agent()
        self.assertEqual(self.agent_session(local).get(reverse("accounts:password_change")).status_code, 200)

    def test_icone_de_changement_de_mot_de_passe_reservee_aux_comptes_locaux(self):
        reader = make_ldap_agent(role=StaffUser.Role.READER)
        local = make_agent(role=StaffUser.Role.READER)
        link = f'href="{reverse("accounts:password_change")}"'
        html = self.agent_session(reader).get(reverse("staff:agenda")).content.decode()
        self.assertNotIn(link, html)
        self.assertNotIn("Modifier mon mot de passe", html)
        self.assertIn('action="/gestion/deconnexion"', html)  # le reste de l'en-tête est inchangé
        html = self.agent_session(local).get(reverse("staff:agenda")).content.decode()
        self.assertIn(link, html)

    def test_mot_de_passe_oublie_meme_reponse_qu_une_adresse_inconnue(self):
        results = []
        for email in (self.agent.email, "personne@example.invalid"):
            SecurityEvent.objects.all().delete()
            client = Client()
            response = client.post(reverse("accounts:password_reset_request"), {"email": email})
            page = client.get(response["Location"])
            events = [(event.kind, sorted(event.detail)) for event in SecurityEvent.objects.order_by("pk")]
            results.append((response.status_code, response["Location"], page.status_code, page.content, events))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][4], [("password_reset_requested", ["email_fp"])])
        self.assertFalse(OutboundEmail.objects.exists())

    def test_liens_de_mot_de_passe_forges_pour_un_compte_de_l_annuaire(self):
        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        token = default_token_generator.make_token(self.agent)
        for route in ("password_reset_confirm", "invitation"):
            url = reverse(f"accounts:{route}", args=[uid, token])
            with self.subTest(route=route):
                for response in (
                    Client().get(url),
                    Client().post(url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}),
                ):
                    self.assertEqual(response.status_code, 200)
                    self.assertTemplateUsed(response, "accounts/link_invalid.html")
        self.assertEqual(self.events("link_invalid").count(), 4)
        user = self.fresh()
        self.assertFalse(user.has_usable_password())
        self.assertEqual(user.auth_source, StaffUser.AuthSource.LDAP)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        # Un compte local garde ses liens.
        local = make_agent()
        url = reverse(
            "accounts:password_reset_confirm",
            args=[urlsafe_base64_encode(force_bytes(local.pk)), reset_token_generator.make_token(local)],
        )
        self.assertContains(Client().get(url), 'name="new_password1"')


# ---------------------------------------------------------------------------
# De bout en bout, jusqu'à l'annuaire
# ---------------------------------------------------------------------------


class FakeDirectoryEndToEndTests(LdapTestCase):
    """Le vrai accounts.directory et le vrai budget, avec le faux annuaire « façon Active Directory »."""

    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.enterContext(clock_at())
        self.entry = self.fake.add_entry("Camille Durand")
        self.agent = make_ldap_agent(external_id=self.entry.external_id())

    def post(self, password, client=None):
        """L'envoi unique : adresse, mot de passe de session et code juste."""
        data = {"email": self.agent.email, "password": password, "code": fresh_code(self.agent)}
        return (client or self.client).post(LOGIN_URL, data)

    def test_connexion_puis_refus(self):
        response = self.post("Mauvais-mot-de-passe-1")
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 1)
        failure = SecurityEvent.objects.filter(kind="login_failed").get()
        self.assertEqual(failure.detail["detail"], "password")  # sous-code 52e d'AD : catégorie du journal
        self.assertNotContains(response, "52e")
        response = self.post(AGENT_PASSWORD)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 0)
        # Liaison de l'agent avec le DN renvoyé par la recherche et le mot de passe en octets.
        self.assertEqual(self.fake.agent_binds()[-1], (self.entry.dn, AGENT_PASSWORD.encode("utf-8")))

    def test_compte_de_service_refuse(self):
        self.fake.codes["service_bind"] = 49
        response = self.post(AGENT_PASSWORD)
        self.assertContains(response, escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(SecurityEvent.objects.get(kind="ldap_service_rejected").detail, {"step": "bind"})
        self.assertEqual(self.fake.agent_binds(), [])


class BancEndToEndTests(BancMixin, TestCase):
    """De bout en bout contre le banc OpenLDAP RÉEL : compte rattaché par entryUUID, mot de passe avec « ² » et une
    espace insécable saisi dans le formulaire (piège P1 jusqu'à l'annuaire). Ignorés si le banc ne tourne pas, sauf
    avec RESCO_BANC_REQUIS=1. Aucun compte du banc n'est laissé en échec : un refus est suivi d'un succès."""

    def setUp(self):
        super().setUp()
        self.enterContext(clock_at())
        with admin_connection(self.banc) as admin:
            raw = entry_attributes(admin, agent_dn("pspecial"), ["entryUUID"])
        self.external_id = f"entryUUID:{raw['entryUUID'][0].decode('ascii').lower()}"
        self.agent = make_ldap_agent(email=MAILS["pspecial"], external_id=self.external_id)

    def post(self, password):
        """L'envoi unique : adresse, mot de passe de session et code juste."""
        return self.client.post(
            LOGIN_URL, {"email": self.agent.email, "password": password, "code": fresh_code(self.agent)}
        )

    def test_connexion_avec_le_banc(self):
        # Forme qu'aurait produite SASLprep (« ² » devenu « 2 », espace ordinaire) : refusée par le banc.
        response = self.post("Mot22passe Test-2026")
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 1)
        # Le vrai mot de passe, transmis en octets UTF-8 tels que saisis, avec le code dans le même envoi : connecté.
        response = self.post(PASSWORDS["pspecial"])
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        session = self.client.session
        self.assertEqual(session["_auth_user_id"], str(self.agent.pk))
        self.assertIs(session["mfa_verified"], True)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 0)
        self.assertEqual(SecurityEvent.objects.get(kind="login_password_ok").detail, {"source": "ldap"})

    def test_entree_inconnue_du_banc(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(external_id="entryUUID:00000000-0000-4000-8000-000000000000")
        response = self.post(PASSWORDS["pspecial"])
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(SecurityEvent.objects.get(kind="login_failed").detail["reason"], "ldap_not_found")
