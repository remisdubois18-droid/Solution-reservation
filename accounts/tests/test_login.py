"""Connexion par e-mail et mot de passe : succès, échecs, verrouillage, limitation de débit (EF-10, ENF-04)."""

import datetime as dt
import re
from unittest import mock

from django.contrib.auth.hashers import check_password
from django.test import Client, RequestFactory
from django.urls import reverse

from accounts import views
from accounts.authentication import safe_next_url
from accounts.forms import LOGIN_FAILED_MESSAGE, TOO_MANY_ATTEMPTS_MESSAGE
from accounts.tests.helpers import (
    PASSWORD,
    AccountsTestCase,
    clock_at,
    code_for,
    hidden_value,
    make_agent,
)
from core import timeutils
from core.models import SecurityEvent, StaffUser


class LoginPageTests(AccountsTestCase):
    def test_page_de_connexion(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Connexion au conservatoire", html)
        self.assertEqual(html.count("<h1"), 1)
        # Champs : libellés, types et saisie assistée corrects.
        self.assertRegex(
            html,
            r'<input[^>]*type="email"[^>]*autocomplete="username"|<input[^>]*autocomplete="username"[^>]*type="email"',
        )
        self.assertRegex(
            html,
            r'<input[^>]*type="password"[^>]*autocomplete="current-password"'
            r'|<input[^>]*autocomplete="current-password"[^>]*type="password"',
        )
        self.assertIn('<label for="id_email">Adresse e-mail professionnelle</label>', html)
        self.assertIn('<label for="id_password">Mot de passe</label>', html)
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertIn(reverse("accounts:password_reset_request"), html)

    def test_page_non_indexee_et_non_mise_en_cache(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertIn("noindex", response.content.decode())
        self.assertIn("no-store", response["Cache-Control"])  # pages de /gestion/ : jamais mises en cache

    def test_get_ne_modifie_rien(self):
        before = SecurityEvent.objects.count()
        self.client.get(reverse("accounts:login"))
        self.client.get(reverse("accounts:login") + "?suite=/gestion/agenda")
        self.assertEqual(SecurityEvent.objects.count(), before)
        self.assertFalse(self.is_authenticated())

    def test_methode_non_autorisee(self):
        self.assertEqual(self.client.put(reverse("accounts:login")).status_code, 405)

    def test_agent_deja_connecte_est_redirige(self):
        self.force_agent_session(self.client)
        response = self.client.get(reverse("accounts:login"))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(reverse("accounts:login"), {"email": self.user.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("pre_mfa_user_id", client.session)

    def test_csrf_accepte_avec_jeton(self):
        client = Client(enforce_csrf_checks=True)
        page = client.get(reverse("accounts:login"))
        response = client.post(
            reverse("accounts:login"),
            {
                "email": self.user.email,
                "password": PASSWORD,
                "csrfmiddlewaretoken": hidden_value(page, "csrfmiddlewaretoken"),
            },
        )
        self.assertEqual(response.status_code, 302)


class LoginSuccessTests(AccountsTestCase):
    def test_connexion_complete_mot_de_passe_puis_code(self):
        response = self.post_password()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        # Après le mot de passe seul : étape intermédiaire, PAS connecté, pas de mfa_verified.
        session = self.client.session
        self.assertEqual(session["pre_mfa_user_id"], self.user.pk)
        self.assertIn("pre_mfa_at", session)
        self.assertNotIn("_auth_user_id", session)
        self.assertNotIn("mfa_verified", session)
        self.assertRedirects(
            self.client.get("/gestion/"), reverse("accounts:login") + "?suite=/gestion/", fetch_redirect_response=False
        )

        key_before = self.client.session.session_key
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        session = self.client.session
        self.assertEqual(session["_auth_user_id"], str(self.user.pk))
        self.assertIs(session["mfa_verified"], True)
        self.assertNotIn("pre_mfa_user_id", session)
        self.assertNotIn("pre_mfa_secret", session)
        # La clé de session est renouvelée à la connexion (protection contre la fixation de session).
        self.assertNotEqual(session.session_key, key_before)
        self.assertEqual(self.events("login_success").count(), 1)
        self.assertEqual(self.events("login_password_ok").count(), 1)

    def test_cle_de_session_renouvelee_des_le_mot_de_passe(self):
        session = self.client.session
        session["visiteur"] = "avant"
        session.save()
        key_before = self.client.session.session_key
        self.post_password()
        self.assertNotEqual(self.client.session.session_key, key_before)
        self.assertNotIn("visiteur", self.client.session)

    def test_les_pages_de_gestion_s_ouvrent_apres_la_double_authentification(self):
        self.full_login()
        self.assertEqual(self.client.get(reverse("accounts:password_change")).status_code, 200)

    def test_adresse_insensible_a_la_casse(self):
        response = self.post_password(email=self.user.email.upper())
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_espaces_autour_de_l_adresse_ignores(self):
        response = self.post_password(email=f"  {self.user.email}  ")
        self.assertEqual(response.status_code, 302)

    def test_echecs_precedents_remis_a_zero_seulement_apres_le_code(self):
        StaffUser.objects.filter(pk=self.user.pk).update(failed_logins=3)
        self.post_password()
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 3)  # le mot de passe seul ne suffit pas
        with clock_at():
            self.post_code(code_for(self.user))
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 0)

    def test_agent_sans_double_authentification_est_dirige_vers_l_activation(self):
        user = make_agent(with_mfa=False)
        response = self.post_password(email=user.email)
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)


class LoginFailureTests(AccountsTestCase):
    def test_mauvais_mot_de_passe(self):
        response = self.post_password(password="mauvais")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, LOGIN_FAILED_MESSAGE)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertFalse(self.is_authenticated())
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 1)
        event = self.events("login_failed").get()
        self.assertEqual(event.detail["reason"], "bad_password")

    def test_message_unique_pour_les_trois_cas(self):
        """Mauvais mot de passe, compte inconnu, compte inactif : même statut, même page, même durée de calcul."""
        inactive = make_agent(is_active=False)

        def attempt(email, password):
            client = Client()
            response = client.post(reverse("accounts:login"), {"email": email, "password": password})
            html = response.content.decode()
            # On neutralise ce qui dépend légitimement de la saisie : jeton CSRF et adresse recopiée.
            html = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', "", html)
            html = html.replace(email, "ADRESSE")
            return response.status_code, html

        known = attempt(self.user.email, "mauvais-mot-de-passe")
        unknown = attempt("personne@example.invalid", "mauvais-mot-de-passe")
        disabled = attempt(inactive.email, PASSWORD)  # même avec le BON mot de passe
        self.assertEqual(known[0], 200)
        self.assertEqual(known, unknown)
        self.assertEqual(known, disabled)
        self.assertIn(LOGIN_FAILED_MESSAGE, known[1])

    def test_compte_inconnu_calcule_quand_meme_une_empreinte(self):
        """Pour que la réponse prenne le même temps, un compte inconnu déclenche une vérification factice."""
        with mock.patch("accounts.authentication.check_password", wraps=check_password) as spy:
            self.post_password(email="personne@example.invalid", password="x" * 12)
        self.assertEqual(spy.call_count, 1)
        with mock.patch("accounts.authentication.check_password", wraps=check_password) as spy:
            inactive = make_agent(is_active=False)
            self.post_password(email=inactive.email)
        self.assertEqual(spy.call_count, 1)

    def test_compte_inconnu_journalise_sans_l_adresse(self):
        self.post_password(email="personne@example.invalid", password="secret-saisi-par-erreur")
        event = self.events("login_failed").get()
        self.assertIsNone(event.user)
        self.assertEqual(event.detail["reason"], "unknown_account")
        dumped = str(SecurityEvent.objects.values_list("detail", flat=True).all())
        self.assertNotIn("personne@example.invalid", dumped)
        self.assertNotIn("secret-saisi-par-erreur", dumped)

    def test_compte_inactif_refuse_sans_le_dire(self):
        user = make_agent(is_active=False)
        response = self.post_password(email=user.email)
        self.assertContains(response, LOGIN_FAILED_MESSAGE)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(self.events("login_failed").get().detail["reason"], "inactive_account")
        self.assertNotContains(response, "inactif")
        self.assertNotContains(response, "désactivé")

    def test_compte_sans_mot_de_passe_refuse(self):
        user = StaffUser.objects.create_user(email="invite@example.invalid", full_name="Invité")
        response = self.post_password(email=user.email, password="")
        self.assertEqual(response.status_code, 200)
        response = self.post_password(email=user.email, password="n'importe-quoi-123")
        self.assertContains(response, LOGIN_FAILED_MESSAGE)
        self.assertEqual(self.events("login_failed").last().detail["reason"], "no_password_yet")

    def test_formulaire_incomplet(self):
        response = self.client.post(reverse("accounts:login"), {"email": "", "password": ""})
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn('href="#id_email"', html)
        self.assertIn('href="#id_password"', html)
        self.assertIn('aria-describedby="erreur-email"', html)
        self.assertIn('aria-invalid="true"', html)
        self.assertIn('id="erreur-email"', html)
        self.assertEqual(self.events("login_failed").count(), 0)  # une saisie incomplète n'est pas un échec

    def test_adresse_mal_formee(self):
        response = self.client.post(reverse("accounts:login"), {"email": "pas-une-adresse", "password": "x"})
        self.assertContains(response, "Saisissez une adresse e-mail valide")

    def test_mot_de_passe_jamais_reaffiche(self):
        response = self.post_password(password="Mot-de-passe-secret-77")
        self.assertNotContains(response, "Mot-de-passe-secret-77")

    def test_methode_get_avec_identifiants_ne_connecte_pas(self):
        response = self.client.get(reverse("accounts:login"), {"email": self.user.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("pre_mfa_user_id", self.client.session)


class LockoutTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        # Ces tests enchaînent beaucoup d'essais : on neutralise la limitation de débit.
        for name in ("LOGIN_EMAIL_LIMIT", "LOGIN_IP_LIMIT"):
            patcher = mock.patch.object(views, name, 10_000)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fail(self, times):
        for _ in range(times):
            response = self.post_password(password="mauvais")
            self.assertEqual(response.status_code, 200)

    def expire_lock(self):
        StaffUser.objects.filter(pk=self.user.pk).update(locked_until=timeutils.now() - dt.timedelta(seconds=1))

    def test_pas_de_verrou_avant_5_echecs(self):
        self.fail(4)
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 4)
        self.assertIsNone(self.user.locked_until)

    def test_verrouillage_progressif_1_5_15_60_minutes(self):
        for round_number, minutes in enumerate((1, 5, 15, 60, 60), start=1):
            self.fail(5)
            self.user.refresh_from_db()
            self.assertEqual(self.user.failed_logins, 5 * round_number)
            remaining = (self.user.locked_until - timeutils.now()).total_seconds() / 60
            self.assertAlmostEqual(remaining, minutes, delta=0.5, msg=f"série {round_number}")
            self.expire_lock()
        self.assertEqual(self.events("account_locked").count(), 5)
        self.assertEqual(self.events("account_locked").order_by("pk").first().detail["minutes"], 1)

    def test_compte_verrouille_refuse_le_bon_mot_de_passe_sans_le_dire(self):
        self.fail(5)
        response = self.post_password()  # BON mot de passe
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, LOGIN_FAILED_MESSAGE)
        self.assertNotContains(response, "verrouill")
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(self.events("login_failed").order_by("pk").last().detail["reason"], "locked_account")

    def test_les_essais_pendant_le_verrou_ne_le_prolongent_pas(self):
        self.fail(5)
        self.user.refresh_from_db()
        locked_until, failures = self.user.locked_until, self.user.failed_logins
        self.fail(3)
        self.user.refresh_from_db()
        self.assertEqual((self.user.locked_until, self.user.failed_logins), (locked_until, failures))

    def test_connexion_possible_apres_le_verrou(self):
        self.fail(5)
        self.expire_lock()
        response = self.post_password()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_verrou_levé_par_la_connexion_complete(self):
        self.fail(5)
        self.expire_lock()
        self.full_login()
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 0)
        self.assertIsNone(self.user.locked_until)

    def test_le_verrou_d_un_compte_n_affecte_pas_les_autres(self):
        other = make_agent()
        self.fail(5)
        response = self.post_password(email=other.email)
        self.assertEqual(response.status_code, 302)


class RateLimitTests(AccountsTestCase):
    def test_limite_par_adresse_email(self):
        statuses = [self.post_password(password="mauvais").status_code for _ in range(views.LOGIN_EMAIL_LIMIT + 2)]
        self.assertEqual(statuses[: views.LOGIN_EMAIL_LIMIT], [200] * views.LOGIN_EMAIL_LIMIT)
        self.assertEqual(statuses[views.LOGIN_EMAIL_LIMIT :], [429, 429])
        response = self.post_password()  # même le bon mot de passe est refusé
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, TOO_MANY_ATTEMPTS_MESSAGE, status_code=429)
        self.assertIn("Retry-After", response)
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_meme_reponse_pour_un_compte_inconnu(self):
        """Le seuil est atteint aux mêmes essais, que l'adresse existe ou non."""
        unknown = [
            self.post_password(email="personne@example.invalid", password="mauvais").status_code
            for _ in range(views.LOGIN_EMAIL_LIMIT + 1)
        ]
        known = [self.post_password(password="mauvais").status_code for _ in range(views.LOGIN_EMAIL_LIMIT + 1)]
        self.assertEqual(unknown, known)
        self.assertEqual(unknown[-1], 429)

    def test_limite_par_adresse_ip(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 3):
            statuses = [
                self.post_password(email=f"personne{n}@example.invalid", password="x").status_code for n in range(5)
            ]
        self.assertEqual(statuses, [200, 200, 200, 429, 429])

    def test_une_seule_trace_de_blocage_par_fenetre(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 1):
            for _ in range(4):
                self.post_password(password="x")
        self.assertEqual(self.events("rate_limited").count(), 1)

    def test_reponse_429_avec_formulaire_accessible(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 0):
            response = self.post_password()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'id="error-summary"', status_code=429)


class NextUrlTests(AccountsTestCase):
    def test_suite_interne_conservee_jusqu_a_la_connexion(self):
        page = self.client.get(reverse("accounts:login") + "?suite=/gestion/agenda")
        self.assertContains(page, '<input type="hidden" name="suite" value="/gestion/agenda">', html=True)
        self.post_password(suite="/gestion/agenda")
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertRedirects(response, "/gestion/agenda", fetch_redirect_response=False)

    def test_suite_donnee_par_l_url_au_moment_du_post(self):
        self.client.post(
            reverse("accounts:login") + "?suite=/gestion/reservations", {"email": self.user.email, "password": PASSWORD}
        )
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertRedirects(response, "/gestion/reservations", fetch_redirect_response=False)

    def test_suite_externe_refusee(self):
        for bad in (
            "https://pirate.example/",
            "//pirate.example/gestion/",
            "/\\pirate.example",
            "\\\\pirate.example",
            "javascript:alert(1)",
            "http:pirate.example",
            "https://testserver.pirate.example/gestion/",
            "/gestion/\r\nLocation: https://pirate.example",
            "/",
            "/sante",
            "gestion/agenda",
            "",
        ):
            with self.subTest(suite=bad):
                user = make_agent()  # un compte par essai : la limite de débit s'applique par adresse e-mail
                client = Client()
                page = client.get(reverse("accounts:login"), {"suite": bad})
                self.assertNotContains(page, "pirate")
                self.assertNotContains(page, 'name="suite"')
                client.post(reverse("accounts:login"), {"email": user.email, "password": PASSWORD, "suite": bad})
                with clock_at():
                    response = client.post(reverse("accounts:mfa_verify"), {"code": code_for(user)})
                self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_suite_trop_longue_refusee(self):
        request = RequestFactory().get("/gestion/connexion")
        self.assertIsNone(safe_next_url(request, "/gestion/" + "a" * 600))
        self.assertEqual(safe_next_url(request, "/gestion/agenda"), "/gestion/agenda")
        self.assertIsNone(safe_next_url(request, None))
        self.assertIsNone(safe_next_url(request, ["/gestion/"]))

    def test_suite_revalidee_a_la_fin_de_la_connexion(self):
        """Même si la session était altérée, l'adresse de retour est contrôlée une seconde fois."""
        self.post_password()
        session = self.client.session
        session["pre_mfa_next"] = "https://pirate.example/"
        session.save()
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_redirection_du_middleware_pour_une_page_protegee(self):
        response = self.client.get("/gestion/agenda")
        self.assertRedirects(
            response, reverse("accounts:login") + "?suite=/gestion/agenda", fetch_redirect_response=False
        )

    def test_agent_connecte_avec_suite_externe(self):
        self.force_agent_session(self.client)
        response = self.client.get(reverse("accounts:login") + "?suite=https://pirate.example/")
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
