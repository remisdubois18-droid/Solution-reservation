"""Contrôle d'accès à l'espace agents et déconnexion (EF-10, ENF-04).

Aucune page de /gestion/ ne doit s'ouvrir sans mot de passe ET double authentification.
C'est core.middleware.StaffAreaMiddleware qui l'impose ; ces tests le vérifient de bout en bout.
"""

from django.contrib.sessions.backends.db import SessionStore
from django.contrib.auth.models import AnonymousUser
from django.test import Client, RequestFactory
from django.urls import reverse

from accounts import views
from accounts.tests.helpers import AccountsTestCase, make_agent
from core.models import StaffUser

PROTECTED_PATHS = (
    "/gestion/",
    "/gestion/agenda",
    "/gestion/reservations",
    "/gestion/mot-de-passe",  # changement de mot de passe : route « accounts » non publique
    "/gestion/administration/",
    "/gestion/rapports/",
    "/gestion/une-page-qui-n-existe-pas",
)


class ProtectedAreaTests(AccountsTestCase):
    def assert_redirected_to_login(self, response, path):
        self.assertEqual(response.status_code, 302, path)
        self.assertTrue(response["Location"].startswith(reverse("accounts:login")), path)

    def test_visiteur_anonyme(self):
        for path in PROTECTED_PATHS:
            with self.subTest(path=path):
                self.assert_redirected_to_login(self.client.get(path), path)

    def test_apres_le_mot_de_passe_seul(self):
        """Mot de passe correct mais code pas encore saisi : toujours rien d'ouvert."""
        self.post_password()
        for path in PROTECTED_PATHS:
            with self.subTest(path=path):
                self.assert_redirected_to_login(self.client.get(path), path)

    def test_apres_le_mot_de_passe_seul_pour_un_compte_a_activer(self):
        user = make_agent(with_mfa=False)
        self.post_password(email=user.email)
        for path in PROTECTED_PATHS:
            with self.subTest(path=path):
                self.assert_redirected_to_login(self.client.get(path), path)

    def test_connexion_django_sans_mfa_verified_refusee(self):
        """Une session « connectée » mais sans mfa_verified (ex. : drapeau perdu) est refusée et fermée."""
        self.client.force_login(self.user)
        self.assertTrue(self.is_authenticated())
        for path in PROTECTED_PATHS:
            with self.subTest(path=path):
                self.client.force_login(self.user)
                self.assert_redirected_to_login(self.client.get(path), path)
                self.assertFalse(self.is_authenticated())  # la session est fermée par le middleware

    def test_mfa_verified_sans_connexion_refuse(self):
        session = self.client.session
        session["mfa_verified"] = True
        session.save()
        for path in PROTECTED_PATHS:
            with self.subTest(path=path):
                self.assert_redirected_to_login(self.client.get(path), path)

    def test_mfa_verified_different_de_true_refuse(self):
        self.client.force_login(self.user)
        for value in ("true", 1, "1", None, False):
            with self.subTest(value=value):
                session = self.client.session
                session["mfa_verified"] = value
                session.save()
                self.assert_redirected_to_login(self.client.get("/gestion/mot-de-passe"), "mot-de-passe")
                self.client.force_login(self.user)

    def test_compte_desactive_apres_connexion(self):
        self.full_login()
        self.assertEqual(self.client.get(reverse("accounts:password_change")).status_code, 200)
        StaffUser.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assert_redirected_to_login(self.client.get(reverse("accounts:password_change")), "inactif")

    def test_agent_connecte_voit_les_pages_de_gestion(self):
        self.full_login()
        self.assertEqual(self.client.get(reverse("accounts:password_change")).status_code, 200)

    def test_pages_de_gestion_jamais_mises_en_cache(self):
        self.full_login()
        response = self.client.get(reverse("accounts:password_change"))
        self.assertIn("no-store", response["Cache-Control"])

    def test_la_vue_se_protege_aussi_seule(self):
        """Seconde barrière : même sans le middleware, la vue refuse un agent sans double authentification."""
        request = RequestFactory().get("/gestion/mot-de-passe")
        request.session = SessionStore()
        request.user = self.user  # connecté au sens de Django...
        self.assertTrue(request.user.is_authenticated)
        response = views.password_change(request)  # ...mais sans mfa_verified
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("accounts:login"))
        request.user = AnonymousUser()
        self.assertEqual(views.password_change(request).status_code, 302)


class LogoutTests(AccountsTestCase):
    def test_deconnexion_en_get_refusee(self):
        self.full_login()
        response = self.client.get(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.is_authenticated())
        self.assertTrue(self.is_mfa_verified())

    def test_deconnexion_en_post_vide_la_session(self):
        self.full_login()
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        session = self.client.session
        self.assertNotIn("_auth_user_id", session)
        self.assertNotIn("mfa_verified", session)
        self.assertEqual(self.events("logout").count(), 1)
        # Les pages de gestion se referment aussitôt.
        self.assertEqual(self.client.get(reverse("accounts:password_change")).status_code, 302)

    def test_message_de_deconnexion(self):
        self.full_login()
        response = self.client.post(reverse("accounts:logout"), follow=True)
        self.assertContains(response, "Vous avez bien été déconnecté(e).")

    def test_l_ancienne_session_ne_fonctionne_plus(self):
        """Rejouer le cookie de session d'avant la déconnexion ne redonne aucun accès."""
        self.full_login()
        old_cookie = self.client.cookies["resco_session"].value
        self.client.post(reverse("accounts:logout"))
        replay = Client()
        replay.cookies["resco_session"] = old_cookie
        self.assertEqual(replay.get(reverse("accounts:password_change")).status_code, 302)

    def test_deconnexion_pendant_l_etape_du_code(self):
        self.post_password()
        self.client.post(reverse("accounts:logout"))
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        self.force_agent_session(client)
        response = client.post(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.is_authenticated(client))

    def test_bouton_de_deconnexion_est_un_formulaire_post_avec_jeton(self):
        self.force_agent_session(self.client)
        html = self.client.get(reverse("accounts:password_change")).content.decode()
        self.assertRegex(
            html,
            r'<form method="post" action="/gestion/deconnexion"[^>]*>\s*'
            r'<input type="hidden" name="csrfmiddlewaretoken"',
        )

    def test_deconnexion_sans_etre_connecte(self):
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)


class LoginRedirectsTests(AccountsTestCase):
    def test_get_sur_une_route_publique_ne_modifie_aucune_donnee(self):
        """Un simple GET ne modifie aucune donnée (les antivirus de messagerie suivent les liens reçus)."""
        before = StaffUser.objects.get(pk=self.user.pk)
        for name in ("login", "mfa_verify", "mfa_setup", "password_reset_request", "password_reset_sent"):
            self.client.get(reverse(f"accounts:{name}"))
        after = StaffUser.objects.get(pk=self.user.pk)
        for field in ("password", "totp_secret", "totp_last_step", "failed_logins", "locked_until", "last_login"):
            self.assertEqual(getattr(before, field), getattr(after, field), field)
