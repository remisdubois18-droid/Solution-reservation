"""Page « Connexion avec l'annuaire » (accounts.views.ldap_login_view) et pages de mot de passe d'un compte de l'annuaire.

Référence : docs/cadrage/05-connexion-annuaire.md, sections 4.1 (règle d'or), 4.2 (étapes A à L), 4.4 (messages),
4.5 (chemins d'erreur), 11.2 (mots de passe d'un compte de l'annuaire), 13.1 (journal) et 15.1.

L'annuaire est remplacé par un faux `accounts.directory.authenticate` (réponse imposée, appels comptés) : la
« règle d'or » (aucun mot de passe vers l'annuaire sans code valable) se vérifie en comptant ses appels.
Les essais de bout en bout passent par le vrai accounts.directory : avec le faux annuaire de ldap_helpers.py,
puis avec le banc OpenLDAP réel (ignorés si le banc ne tourne pas, sauf avec RESCO_BANC_REQUIS=1).

Réglages par défaut (ldap_settings) : seuil d'AD S = 5 et fenêtre W = 30 minutes, donc N = 3 mots de passe refusés
avant une suspension de 35 minutes.

- GoldenRuleTests : chaque refus avant le code (compte inconnu, inactif, verrouillé, local, sans double
  authentification, code faux, absent, périmé ou rejoué, compte désactivé entre-temps) : AUCUN appel à l'annuaire,
  message unique, empreinte factice ; un code valable : UN appel ;
- LdapLoginSuccessTests, PreciseMessagesTests, PasswordBudgetTests : parcours après un code valable, issues,
  raisons et événements du journal, suspension, exceptions (jamais d'erreur 500), rejeu du code ;
- LdapLoginPageTests, DisabledFeatureTests, RateLimitTests : page, lien depuis la page locale, 404 si la fonction est
  désactivée, compteurs partagés avec la page locale ;
- LocalPasswordGuardsTests : changement de mot de passe, « mot de passe oublié », liens de mot de passe d'un compte
  de l'annuaire ; icône « Modifier mon mot de passe » ;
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

from accounts import directory, totp, views
from accounts.directory import DirectoryResult
from accounts.forms import (
    LDAP_LOGIN_FAILED_MESSAGE,
    LDAP_NOT_RECOGNIZED_MESSAGE,
    LDAP_OUT_OF_SERVICE_MESSAGE,
    LDAP_PASSWORD_REFUSED_MESSAGE,
    LDAP_UNAVAILABLE_MESSAGE,
    LOGIN_FAILED_MESSAGE,
    TOO_MANY_ATTEMPTS_MESSAGE,
    ldap_suspended_message,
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
from accounts.tests.test_pages import form_controls, inline_code_problems
from core import timeutils
from core.models import OutboundEmail, RateLimitBucket, SecurityEvent, StaffUser

LOGIN_URL = "/gestion/connexion-annuaire"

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

    def post(self, user=None, password=AGENT_PASSWORD, code=None, email=None, client=None, url=LOGIN_URL, **extra):
        user = user or self.agent
        data = {
            "email": user.email if email is None else email,
            "password": password,
            "code": code_for(user) if code is None else code,
        }
        data.update(extra)
        return (client or self.client).post(url, data)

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
        self.assertNotIn("pre_mfa_user_id", session)

    def assertUniqueRefusal(self, response, reason):
        """Refus avant le code : statut 200, message unique, aucun appel à l'annuaire."""
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.last_failure().detail["reason"], reason)
        self.assertEqual(self.last_failure().detail["source"], "ldap")
        self.assertNotLoggedIn()


# ---------------------------------------------------------------------------
# Règle d'or : jamais d'appel à l'annuaire sans code valable (sections 4.1 et 15.1)
# ---------------------------------------------------------------------------


class GoldenRuleTests(LdapLoginTestCase):
    def test_compte_inconnu(self):
        response = self.post(email="personne@example.invalid")
        self.assertUniqueRefusal(response, "unknown_account")
        self.assertIsNone(self.last_failure().user)

    def test_compte_inactif(self):
        user = make_ldap_agent(is_active=False)
        self.assertUniqueRefusal(self.post(user), "inactive_account")

    def test_compte_verrouille_par_des_codes_faux(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(
            failed_logins=5, locked_until=timeutils.now() + dt.timedelta(minutes=1)
        )
        self.assertUniqueRefusal(self.post(), "locked_account")

    def test_compte_local_sur_la_page_de_l_annuaire(self):
        local = make_agent()
        for password in (PASSWORD, AGENT_PASSWORD):  # même avec son vrai mot de passe local
            with self.subTest(password=password):
                self.assertUniqueRefusal(self.post(local, password=password), "not_ldap_account")

    def test_double_authentification_non_activee(self):
        user = make_ldap_agent(with_mfa=False)
        self.assertUniqueRefusal(self.post(user, code="123456"), "ldap_not_activated")

    def test_code_faux(self):
        response = self.post(code=self.wrong_code())
        self.assertUniqueRefusal(response, "ldap_bad_code")
        self.assertEqual(self.fresh().failed_logins, 1)  # compté comme un code faux (politique locale)
        self.assertEqual(self.fresh().ldap_failures, 0)  # rien dans le budget de l'annuaire

    def test_code_perime(self):
        response = self.post(code=code_for(self.agent, FIXED_TIME - 120))
        self.assertUniqueRefusal(response, "ldap_bad_code")

    def test_code_absent_ou_mal_forme(self):
        for code in ("", "12", "abcdef"):
            with self.subTest(code=code):
                response = self.post(code=code)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="erreur-code"')
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.events("login_failed").count(), 0)  # une saisie incomplète n'est pas un échec

    def test_code_rejoue(self):
        step = totp.time_step()
        StaffUser.objects.filter(pk=self.agent.pk).update(totp_last_step=step)
        response = self.post()  # code juste, mais déjà utilisé
        self.assertUniqueRefusal(response, "ldap_replay")
        self.assertEqual(self.fresh().failed_logins, 1)

    def test_compte_desactive_entre_le_code_et_la_liaison(self):
        real_find_user = views.find_user

        def find_then_deactivate(email):
            user = real_find_user(email)
            StaffUser.objects.filter(pk=user.pk).update(is_active=False)
            return user

        with mock.patch.object(views, "find_user", find_then_deactivate):
            response = self.post()
        self.assertUniqueRefusal(response, "inactive_account")

    def test_compte_repasse_en_local_entre_le_code_et_la_liaison(self):
        real_find_user = views.find_user

        def find_then_switch(email):
            user = real_find_user(email)
            StaffUser.objects.filter(pk=user.pk).update(auth_source="local", external_id="")
            return user

        with mock.patch.object(views, "find_user", find_then_switch):
            response = self.post()
        self.assertUniqueRefusal(response, "not_ldap_account")

    def test_compte_de_l_annuaire_sur_la_page_locale(self):
        response = self.client.post(reverse("accounts:login"), {"email": self.agent.email, "password": AGENT_PASSWORD})
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.last_failure().detail["reason"], "no_password_yet")
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_un_code_valable_un_seul_appel(self):
        self.post(password=SENTINEL_PASSWORD)
        self.authenticate.assert_called_once_with(self.agent.external_id, SENTINEL_PASSWORD)

    def test_empreinte_factice_dans_chaque_refus_avant_le_code(self):
        inactive = make_ldap_agent(is_active=False)
        local = make_agent()
        without_mfa = make_ldap_agent(with_mfa=False)
        cases = {
            "inconnu": {"email": "personne@example.invalid"},
            "inactif": {"user": inactive},
            "local": {"user": local},
            "sans double authentification": {"user": without_mfa, "code": "123456"},
            "code faux": {"code": self.wrong_code()},
        }
        for name, options in cases.items():
            with self.subTest(cas=name):
                with mock.patch("accounts.views.check_password", wraps=check_password) as spy:
                    self.post(**options)
                self.assertEqual(spy.call_count, 1)
        # Après un code valable, plus d'empreinte factice : le second facteur est prouvé.
        self.authenticate.return_value = REFUSED
        with mock.patch("accounts.views.check_password", wraps=check_password) as spy:
            self.post()
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(self.authenticate.call_count, 1)

    def test_reponse_identique_quel_que_soit_le_motif(self):
        """Même statut, même page : rien ne dit si le compte existe, s'il est local, sans double authentification, ou si
        seul le code est faux."""
        inactive = make_ldap_agent(is_active=False)
        local = make_agent()
        without_mfa = make_ldap_agent(with_mfa=False)
        code = self.wrong_code()
        pages = []
        for user, email in (
            (self.agent, self.agent.email),
            (None, "personne@example.invalid"),
            (inactive, inactive.email),
            (local, local.email),
            (without_mfa, without_mfa.email),
        ):
            response = self.post(user=user or self.agent, email=email, code=code, client=Client())
            pages.append(normalized(response, email))
        self.assertEqual(pages[0][0], 200)
        for page in pages[1:]:
            self.assertEqual(page, pages[0])
        self.assertIn(escape(LDAP_LOGIN_FAILED_MESSAGE), pages[0][1])
        self.assertEqual(self.authenticate.call_count, 0)

    def test_cinq_codes_faux_verrouillent_le_compte(self):
        for _ in range(5):
            self.post(code=self.wrong_code())
        user = self.fresh()
        self.assertEqual(user.failed_logins, 5)
        self.assertIsNotNone(user.locked_until)
        event = self.events("account_locked").get()
        self.assertEqual(event.detail, {"minutes": 1, "failures": 5})  # politique locale, inchangée
        response = self.post()  # code juste : le compte reste verrouillé, toujours sans appel à l'annuaire
        self.assertUniqueRefusal(response, "locked_account")


# ---------------------------------------------------------------------------
# Parcours après un code valable (sections 4.2, 4.4 et 4.5)
# ---------------------------------------------------------------------------


class LdapLoginSuccessTests(LdapLoginTestCase):
    def test_connexion_reussie(self):
        session = self.client.session
        session["visiteur"] = "avant"
        session.save()
        key_before = self.client.session.session_key
        with mock.patch("accounts.authentication.login", wraps=django_login) as login_spy:
            response = self.post()
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertLoggedIn()
        self.assertEqual(login_spy.call_count, 1)  # un seul appel à login(), celui de complete_login
        session = self.client.session
        self.assertNotEqual(session.session_key, key_before)  # anti-fixation
        self.assertNotIn("visiteur", session)
        self.assertNotIn("pre_mfa_user_id", session)
        # Le code est consommé (anti-rejeu) et les compteurs remis à zéro.
        user = self.fresh()
        self.assertEqual(user.totp_last_step, totp.time_step())
        self.assertEqual((user.failed_logins, user.ldap_failures, user.ldap_locked_until), (0, 0, None))
        self.assertEqual(self.events("login_password_ok").get().detail, {"source": "ldap"})
        self.assertEqual(self.events("login_success").count(), 1)
        self.assertEqual(self.events("login_failed").count(), 0)
        # Les pages de gestion s'ouvrent.
        self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 200)

    def test_code_rejoue_apres_la_connexion(self):
        self.post()
        response = self.post(client=Client())  # même code, autre navigateur
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.last_failure().detail["reason"], "ldap_replay")
        self.assertEqual(self.authenticate.call_count, 1)

    def test_adresse_de_retour_conservee(self):
        page = self.client.get(LOGIN_URL + "?suite=/gestion/agenda")
        self.assertContains(page, '<input type="hidden" name="suite" value="/gestion/agenda">', html=True)
        response = self.post(suite="/gestion/agenda")
        self.assertRedirects(response, "/gestion/agenda", fetch_redirect_response=False)

    def test_adresse_de_retour_exterieure_refusee(self):
        page = self.client.get(LOGIN_URL + "?suite=https://pirate.example/")
        self.assertNotContains(page, "pirate")
        response = self.post(suite="https://pirate.example/")
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_agent_deja_connecte_redirige(self):
        self.post()
        self.assertRedirects(self.client.get(LOGIN_URL), reverse("staff:home"), fetch_redirect_response=False)

    def test_adresse_insensible_a_la_casse_et_aux_espaces(self):
        response = self.post(email=f"  {self.agent.email.upper()} ")
        self.assertEqual(response.status_code, 302)

    def test_code_consomme_par_une_autre_requete_pendant_l_echange(self):
        """Étape K : le code n'est consommé qu'après la liaison ; s'il a servi entre-temps, refus (message unique)."""

        def used_meanwhile(external_id, password):
            StaffUser.objects.filter(pk=self.agent.pk).update(totp_last_step=totp.time_step())
            return ACCEPTED

        self.authenticate.side_effect = used_meanwhile
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.last_failure().detail["reason"], "ldap_replay")
        self.assertNotLoggedIn()
        self.assertEqual(self.fresh().ldap_failures, 0)  # le mot de passe, lui, était bon
        self.assertEqual(self.fresh().failed_logins, 0)

    def test_compte_desactive_pendant_l_echange(self):
        def deactivated_meanwhile(external_id, password):
            StaffUser.objects.filter(pk=self.agent.pk).update(is_active=False)
            return ACCEPTED

        self.authenticate.side_effect = deactivated_meanwhile
        response = self.post()
        self.assertContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.last_failure().detail["reason"], "inactive_account")
        self.assertNotLoggedIn()

    def test_double_authentification_reinitialisee_pendant_l_echange(self):
        def reset_meanwhile(external_id, password):
            StaffUser.objects.filter(pk=self.agent.pk).update(totp_secret=totp.generate_secret())
            return ACCEPTED

        self.authenticate.side_effect = reset_meanwhile
        response = self.post()
        self.assertContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.last_failure().detail["reason"], "not_ldap_account")
        self.assertNotLoggedIn()

    def test_aucun_mot_de_passe_conserve(self):
        self.authenticate.return_value = REFUSED
        response = self.post(password=SENTINEL_PASSWORD)
        self.assertNotContains(response, SENTINEL_PASSWORD)
        self.authenticate.return_value = ACCEPTED
        response = self.post(password=SENTINEL_PASSWORD)
        self.assertEqual(response.status_code, 302)
        for value in SecurityEvent.objects.values_list("detail", flat=True):
            self.assertNotIn(SENTINEL_PASSWORD, str(value))
            self.assertNotIn(self.agent.email, str(value))  # ni l'adresse saisie (empreinte seulement)
        self.assertNotIn(SENTINEL_PASSWORD, str(dict(self.client.session)))
        self.assertNotIn(SENTINEL_PASSWORD, str(list(RateLimitBucket.objects.values_list("key", flat=True))))
        self.assertNotIn(SENTINEL_PASSWORD, str(response.cookies))


class PreciseMessagesTests(LdapLoginTestCase):
    """Après un code valable : un message précis par issue, la raison et l'événement d'alerte du journal (4.4, 4.5)."""

    CASES = (
        # (réponse de l'annuaire, raison, (événement d'alerte, détail) ou None, message affiché, échecs comptés)
        (REFUSED, "ldap_bad_password", None, LDAP_PASSWORD_REFUSED_MESSAGE, 1),
        (
            DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="ad_expired"),
            "ldap_bad_password",
            None,
            LDAP_PASSWORD_REFUSED_MESSAGE,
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
            DirectoryResult(directory.UNAVAILABLE, detail="reread_50"),
            "ldap_unavailable",
            ("ldap_unavailable", {"cause": "reread_50"}),
            LDAP_UNAVAILABLE_MESSAGE,
            0,
        ),
        (
            DirectoryResult(directory.SERVICE_REJECTED, detail="bind_49"),
            "ldap_service_rejected",
            ("ldap_service_rejected", {"step": "bind"}),
            LDAP_OUT_OF_SERVICE_MESSAGE,
            0,
        ),
        (
            DirectoryResult(directory.SERVICE_REJECTED, detail="search_50"),
            "ldap_service_rejected",
            ("ldap_service_rejected", {"step": "search"}),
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
        (DirectoryResult(directory.NOT_FOUND), "ldap_not_found", None, LDAP_NOT_RECOGNIZED_MESSAGE, 0),
        (
            DirectoryResult(directory.IDENTITY_MISMATCH),
            "ldap_identity_mismatch",
            ("ldap_identity_mismatch", {}),
            LDAP_NOT_RECOGNIZED_MESSAGE,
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
                self.assertNotContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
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
                # Le code n'est pas consommé : l'agent peut corriger son mot de passe avec le même code.
                self.assertEqual(self.fresh().totp_last_step, 0)
                # Rien de la réponse de l'annuaire (sous-code, catégorie) n'est affiché.
                summary = re.search(r'<ul class="errorlist">(.*?)</ul>', response.content.decode(), re.S).group(1)
                self.assertEqual(re.findall(r"<li>", summary), ["<li>"])  # un seul message
                if result.detail:
                    # (sans les liens du résumé : « #id_password » est l'identifiant du champ, pas la catégorie)
                    self.assertNotIn(result.detail, re.sub(r'href="[^"]*"', "", summary))
        self.assertNotLoggedIn()

    def test_mot_de_passe_vide_ou_fait_d_espaces(self):
        for password in (" ", "   ", "  "):
            with self.subTest(password=repr(password)):
                response = self.post(password=password)
                self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
                self.assertEqual(self.last_failure().detail["reason"], "ldap_bad_password")
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.fresh().ldap_failures, 0)
        response = self.post(password="")  # champ vide : simple erreur de saisie
        self.assertContains(response, "Indiquez le mot de passe de votre session.")
        self.assertEqual(self.authenticate.call_count, 0)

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
        # suspendu « pour quelques secondes », sans appel à l'annuaire.
        self.assertEqual(self.fresh().ldap_failures, 1)
        response = self.post(client=Client())
        self.assertContains(response, "bloquée pour quelques secondes")
        self.assertEqual(self.last_failure().detail["reason"], "ldap_locked")
        self.assertEqual(self.authenticate.call_count, 1)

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
    """Budget d'échecs de l'annuaire (section 8.3) vu depuis la page : N = 3, suspension de 35 minutes."""

    def test_suspension_au_troisieme_refus(self):
        self.authenticate.return_value = REFUSED
        for number in (1, 2):
            response = self.post()
            self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
            self.assertEqual(self.fresh().ldap_failures, number)
        self.assertFalse(self.events("account_locked").exists())
        response = self.post()
        user = self.fresh()
        self.assertEqual(user.ldap_failures, 3)
        remaining = (user.ldap_locked_until - timeutils.now()).total_seconds() / 60
        self.assertAlmostEqual(remaining, 35, delta=0.5)
        self.assertEqual(self.events("account_locked").get().detail, {"minutes": 35, "failures": 3, "source": "ldap"})
        # Le refus ET la suspension qu'il vient de déclencher, avec l'heure de fin (heure de Paris).
        self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        self.assertContains(response, escape(ldap_suspended_message(user.ldap_locked_until)))
        self.assertContains(response, f"jusqu&#x27;à {timeutils.format_time(user.ldap_locked_until)}")
        # Quatrième essai, même avec le bon mot de passe : suspendu, sans appel à l'annuaire.
        self.authenticate.return_value = ACCEPTED
        response = self.post()
        self.assertContains(response, "Votre connexion par l&#x27;annuaire est bloquée")
        self.assertEqual(self.last_failure().detail["reason"], "ldap_locked")
        self.assertEqual(self.authenticate.call_count, 3)
        self.assertNotLoggedIn()
        self.assertEqual(self.fresh().failed_logins, 0)  # les codes, eux, étaient justes

    def test_succes_remet_le_budget_a_zero(self):
        self.authenticate.return_value = REFUSED
        self.post()
        self.post()
        self.authenticate.return_value = ACCEPTED
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.fresh().ldap_failures, 0)


# ---------------------------------------------------------------------------
# La page, le lien depuis la page locale, la fonction désactivée, les compteurs
# ---------------------------------------------------------------------------


class LdapLoginPageTests(LdapLoginTestCase):
    def test_page(self):
        response = self.client.get(LOGIN_URL)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(len(re.findall(r"<h1\b", html)), 1)
        self.assertIn("<title>Connexion avec l'annuaire", html)
        self.assertIn('<meta name="robots" content="noindex, nofollow">', html)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertEqual(inline_code_problems(html), [])
        for identifier, kind in form_controls(html):
            self.assertRegex(html, r'<label for="%s">[^<]+</label>' % re.escape(identifier))
        self.assertEqual(
            [kind for _identifier, kind in form_controls(html)], ["email", "password", "text"]
        )  # adresse, mot de passe de session, code
        self.assertIn('<label for="id_password">Mot de passe de votre session</label>', html)
        password = re.search(r'<input[^>]*name="password"[^>]*>', html).group(0)
        self.assertIn('autocomplete="current-password"', password)
        code = re.search(r'<input[^>]*name="code"[^>]*>', html).group(0)
        self.assertIn('autocomplete="one-time-code"', code)
        self.assertIn('inputmode="numeric"', code)
        # Aide statique (section 4.4) et lien vers la page locale.
        self.assertIn("n'est jamais enregistré par cette application", html)
        self.assertIn("Première connexion&nbsp;: utilisez le lien reçu par e-mail.", html)
        self.assertIn(f'href="{reverse("accounts:login")}"', html)

    def test_page_avec_erreurs(self):
        response = self.client.post(LOGIN_URL, {"email": "", "password": "", "code": ""})
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="error-summary"', html)
        for name in ("email", "password", "code"):
            self.assertIn(f'href="#id_{name}"', html)
            self.assertIn(f'id="erreur-{name}"', html)
        title = re.search(r"<title>(.*?)</title>", html).group(1)
        self.assertTrue(title.startswith("Erreur&nbsp;:"), title)
        self.assertEqual(inline_code_problems(html), [])

    def test_get_ne_modifie_rien(self):
        before = SecurityEvent.objects.count()
        self.client.get(LOGIN_URL)
        self.client.head(LOGIN_URL)
        self.assertEqual(SecurityEvent.objects.count(), before)
        self.assertEqual(self.authenticate.call_count, 0)

    def test_methode_non_autorisee(self):
        self.assertEqual(self.client.put(LOGIN_URL).status_code, 405)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        response = self.post(client=client)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.authenticate.call_count, 0)
        page = client.get(LOGIN_URL)
        response = self.post(client=client, csrfmiddlewaretoken=hidden_value(page, "csrfmiddlewaretoken"))
        self.assertEqual(response.status_code, 302)

    def test_lien_et_aides_sur_les_pages_locales(self):
        login = self.client.get(reverse("accounts:login") + "?suite=/gestion/agenda").content.decode()
        self.assertIn("Vous avez un compte de l'annuaire de la collectivité&nbsp;? Utilisez la page", login)
        self.assertIn(f'href="{LOGIN_URL}?suite=/gestion/agenda">Connexion avec l\'annuaire</a>', login)
        self.assertEqual(inline_code_problems(login), [])
        reset = self.client.get(reverse("accounts:password_reset_request")).content.decode()
        self.assertIn("il se change auprès de la DSI&nbsp;: cette page ne le modifie pas.", reset)


class DisabledFeatureTests(LdapLoginTestCase):
    """Fonction désactivée (RESCO_LDAP_URI vide, section D2) : pages absentes, aucune trace sur les pages locales."""

    def test_pages_absentes(self):
        user = make_ldap_agent(with_mfa=False)
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        activation = reverse("accounts:ldap_activation", args=[uid, default_token_generator.make_token(user)])
        with ldap_settings(RESCO_LDAP_URI=""):
            unknown = self.client.get("/gestion/connexion-inexistante")  # préfixe public : vraie 404
            for url in (LOGIN_URL, LOGIN_URL + "/", activation):
                for method in ("get", "post", "put", "head"):
                    with self.subTest(url=url, method=method):
                        response = getattr(self.client, method)(url)
                        self.assertEqual(response.status_code, 404)
                        if method == "get":
                            self.assertEqual(response.content, unknown.content)
            response = self.post()
        self.assertEqual(response.status_code, 404)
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
            self.assertNotRegex(html, r"(?i)annuaire|ldap|active directory")
            self.assertNotIn(LOGIN_URL, html)


class RateLimitTests(LdapLoginTestCase):
    def test_compteur_par_adresse_email_partage_avec_la_page_locale(self):
        for _ in range(views.LOGIN_EMAIL_LIMIT):
            self.client.post(reverse("accounts:login"), {"email": self.agent.email, "password": "x"})
        response = self.post()  # bon mot de passe et bon code
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, escape(TOO_MANY_ATTEMPTS_MESSAGE), status_code=429)
        self.assertIn("Retry-After", response)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertNotLoggedIn()
        # Et dans l'autre sens : les essais sur la page de l'annuaire comptent pour la page locale.
        local = make_agent()
        for _ in range(views.LOGIN_EMAIL_LIMIT):
            self.post(email=local.email, code="123456")
        response = self.client.post(reverse("accounts:login"), {"email": local.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 429)

    def test_meme_seuil_pour_un_compte_inconnu(self):
        known = [self.post(code=self.wrong_code()).status_code for _ in range(views.LOGIN_EMAIL_LIMIT + 1)]
        unknown = [self.post(email="personne@example.invalid").status_code for _ in range(views.LOGIN_EMAIL_LIMIT + 1)]
        self.assertEqual(known, unknown)
        self.assertEqual(known[-1], 429)

    def test_compteur_par_adresse_ip_partage_avec_la_page_locale(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 3):
            self.client.post(reverse("accounts:login"), {"email": "a@example.invalid", "password": "x"})
            statuses = [self.post(email=f"b{n}@example.invalid").status_code for n in range(3)]
            response = self.post()
        self.assertEqual(statuses, [200, 200, 429])
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.events("rate_limited").count(), 1)  # une seule trace par fenêtre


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
            args=[urlsafe_base64_encode(force_bytes(local.pk)), default_token_generator.make_token(local)],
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
        data = {"email": self.agent.email, "password": password, "code": code_for(self.agent)}
        return (client or self.client).post(LOGIN_URL, data)

    def test_connexion_puis_refus(self):
        response = self.post("Mauvais-mot-de-passe-1")
        self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 1)
        failure = SecurityEvent.objects.filter(kind="login_failed").get()
        self.assertEqual(failure.detail["detail"], "password")  # sous-code 52e d'AD : catégorie du journal
        self.assertNotContains(response, "52e")
        response = self.post(AGENT_PASSWORD)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 0)
        # Liaison de l'agent avec le DN renvoyé par la recherche et le mot de passe en octets.
        self.assertEqual(self.fake.agent_binds()[-1], (self.entry.dn, AGENT_PASSWORD.encode("utf-8")))

    def test_code_faux_aucune_connexion_au_faux_annuaire(self):
        response = self.client.post(
            LOGIN_URL, {"email": self.agent.email, "password": AGENT_PASSWORD, "code": "000000"}
        )
        self.assertContains(response, escape(LDAP_LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.fake.connection_calls, [])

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
        data = {"email": self.agent.email, "password": password, "code": code_for(self.agent)}
        return self.client.post(LOGIN_URL, data)

    def test_connexion_avec_le_banc(self):
        # Forme qu'aurait produite SASLprep (« ² » devenu « 2 », espace ordinaire) : refusée par le banc.
        response = self.post("Mot22passe Test-2026")
        self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 1)
        # Le vrai mot de passe, transmis en octets UTF-8 tels que saisis : accepté, l'agent est connecté.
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
        self.assertContains(response, escape(LDAP_NOT_RECOGNIZED_MESSAGE))
        self.assertEqual(SecurityEvent.objects.get(kind="login_failed").detail["reason"], "ldap_not_found")
