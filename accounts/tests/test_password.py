"""Changement de mot de passe par un agent connecté (ENF-04)."""

from unittest import mock

from django.test import Client
from django.urls import reverse

from accounts import views
from accounts.tests.helpers import NEW_PASSWORD, PASSWORD, AccountsTestCase, hidden_value, messages_of
from core.models import OutboundEmail


class PasswordChangeTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.force_agent_session(self.client)
        self.url = reverse("accounts:password_change")

    def change(self, old=PASSWORD, new=NEW_PASSWORD, confirm=None, client=None):
        return (client or self.client).post(
            self.url, {"old_password": old, "new_password1": new, "new_password2": new if confirm is None else confirm}
        )

    def test_page(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<h1"), 1)
        for name, autocomplete in (
            ("old_password", "current-password"),
            ("new_password1", "new-password"),
            ("new_password2", "new-password"),
        ):
            self.assertRegex(html, r'<input type="password" name="%s" autocomplete="%s"' % (name, autocomplete))
        self.assertIn("Au moins 12", html)  # texte d'aide sur les règles
        self.assertIn("trois types", html)
        self.assertIn(self.user.email, html)

    def test_changement_reussi(self):
        old_changed_at = self.user.password_changed_at
        response = self.change()
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertFalse(self.user.check_password(PASSWORD))
        self.assertNotEqual(self.user.password_changed_at, old_changed_at)
        self.assertEqual(self.events("password_changed").count(), 1)
        self.assertIn(
            "Votre mot de passe a été modifié. Un e-mail de confirmation vous a été envoyé.", messages_of(response)
        )
        # L'agent est informé par e-mail (un changement qu'il n'aurait pas fait ne passe pas inaperçu).
        notice = OutboundEmail.objects.get(to_address=self.user.email, kind="staff_password_changed")
        self.assertIn("a été modifié le", notice.body_text)
        self.assertNotIn("/gestion/reinitialisation/", notice.body_text)
        # La session en cours est conservée : pas de nouvelle connexion à faire.
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertTrue(self.is_mfa_verified())

    def test_message_de_reussite_affiche(self):
        response = self.client.post(
            self.url,
            {"old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
            follow=True,
        )
        self.assertContains(response, "Votre mot de passe a été modifié.")

    def test_la_double_authentification_est_conservee(self):
        secret = self.user.totp_secret
        self.change()
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_mfa)
        self.assertEqual(self.user.totp_secret, secret)

    def test_les_autres_sessions_sont_fermees(self):
        other = Client()
        self.force_agent_session(other)
        self.assertEqual(other.get(self.url).status_code, 200)
        self.change()
        self.assertEqual(other.get(self.url).status_code, 302)  # l'autre appareil doit se reconnecter
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_ancien_mot_de_passe_incorrect(self):
        response = self.change(old="faux-mot-de-passe-1")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Votre mot de passe actuel est incorrect.")
        self.assertContains(response, 'aria-describedby="erreur-old_password"')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        self.assertEqual(self.events("password_changed").count(), 0)

    def test_confirmation_differente(self):
        response = self.change(confirm="Autre-mot-de-passe-9")
        self.assertContains(response, "Les deux mots de passe ne sont pas identiques.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_regles_de_mot_de_passe(self):
        cases = {
            "trop court": ("Ab1!", "au minimum 12 caractères"),
            "un seul type": ("abcdefghijklmnop", "trois types"),
            "deux types": ("abcdefghij1234", "trois types"),
            "tout en chiffres": ("123456789012", "chiffres"),
            "courant": ("password1234", "trop courant"),
        }
        for label, (password, expected) in cases.items():
            with self.subTest(case=label):
                response = self.change(new=password)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, expected)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password(PASSWORD))

    def test_mot_de_passe_proche_de_l_adresse_refuse(self):
        local_part = self.user.email.split("@")[0]
        response = self.change(new=f"{local_part.capitalize()}@example.invalid1")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "trop semblable")

    def test_nouveau_mot_de_passe_identique_a_l_ancien(self):
        response = self.change(new=PASSWORD)
        self.assertContains(response, "doit être différent de l")
        self.user.refresh_from_db()
        self.assertEqual(self.events("password_changed").count(), 0)

    def test_champs_obligatoires(self):
        response = self.client.post(self.url, {})
        self.assertContains(response, "Saisissez votre mot de passe actuel.")
        self.assertContains(response, "Choisissez un mot de passe.")
        self.assertContains(response, 'id="error-summary"')

    def test_mots_de_passe_jamais_reaffiches(self):
        response = self.change(old="faux-mot-de-passe-1", new="Valeur-secrete-12")
        self.assertNotContains(response, "faux-mot-de-passe-1")
        self.assertNotContains(response, "Valeur-secrete-12")

    def test_limitation_des_essais_sur_l_ancien_mot_de_passe(self):
        with mock.patch.object(views, "PASSWORD_CHANGE_LIMIT", 3):
            statuses = [self.change(old="faux-mot-de-passe-1").status_code for _ in range(3)]
            response = self.change()  # le bon mot de passe est refusé une fois la limite atteinte
        self.assertEqual(statuses, [200, 200, 200])
        self.assertEqual(response.status_code, 429)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        self.force_agent_session(client)
        response = self.change(client=client)
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_csrf_accepte_avec_jeton(self):
        client = Client(enforce_csrf_checks=True)
        self.force_agent_session(client)
        page = client.get(self.url)
        response = client.post(
            self.url,
            {
                "old_password": PASSWORD,
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
                "csrfmiddlewaretoken": hidden_value(page, "csrfmiddlewaretoken"),
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_anonyme_refuse(self):
        client = Client()
        self.assertEqual(client.get(self.url).status_code, 302)
        response = self.change(client=client)
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_apres_changement_connexion_avec_le_nouveau_mot_de_passe(self):
        self.change()
        other = Client()
        self.assertEqual(self.post_password(password=PASSWORD, client=other).status_code, 200)  # refusé
        self.assertEqual(self.post_password(password=NEW_PASSWORD, client=other).status_code, 302)
