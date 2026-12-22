"""Mot de passe oublié, réinitialisation et invitation (EF-10, ENF-04)."""

import datetime as dt
import re
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import services, tokens, views
from accounts.tests.helpers import (
    NEW_PASSWORD,
    PASSWORD,
    AccountsTestCase,
    clock_at,
    code_for,
    hidden_value,
    last_email_link,
    make_agent,
    make_invited_user,
    messages_of,
)
from core.models import OutboundEmail, StaffUser


class PasswordResetRequestTests(AccountsTestCase):
    url = "/gestion/mot-de-passe-oublie"

    def ask(self, email, client=None):
        return (client or self.client).post(reverse("accounts:password_reset_request"), {"email": email})

    def test_page(self):
        response = self.client.get(reverse("accounts:password_reset_request"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn('<label for="id_email">Adresse e-mail professionnelle</label>', html)

    def test_compte_existant_recoit_un_lien(self):
        response = self.ask(self.user.email)
        self.assertRedirects(response, reverse("accounts:password_reset_sent"), fetch_redirect_response=False)
        email = OutboundEmail.objects.get(to_address=self.user.email)
        self.assertEqual(email.kind, "staff_password_reset")
        self.assertIn("Réinitialisation de votre mot de passe", email.subject)
        self.assertRegex(email.body_text, r"http://localhost:8000/gestion/reinitialisation/[\w-]+/[\w-]+/")
        self.assertEqual(self.events("password_reset_sent").count(), 1)

    def test_meme_reponse_que_le_compte_existe_ou_non(self):
        """La réponse (statut, adresse de redirection, page affichée) ne dépend pas de l'existence du compte."""
        inactive = make_agent(is_active=False)
        results = []
        for email in (self.user.email, "personne@example.invalid", inactive.email, self.user.email.upper()):
            client = Client()
            response = self.ask(email, client)
            page = client.get(response["Location"])
            results.append((response.status_code, response["Location"], page.status_code, page.content))
        # Le contenu de la page de confirmation est identique (hors jeton CSRF, absent de cette page).
        self.assertEqual(len({(r[0], r[1], r[2]) for r in results}), 1)
        self.assertEqual(len({r[3] for r in results}), 1)
        # Seul le compte actif reçoit un e-mail.
        self.assertEqual(
            list(OutboundEmail.objects.values_list("to_address", flat=True)), [self.user.email, self.user.email]
        )

    def test_meme_duree_de_reponse_que_l_adresse_existe_ou_non(self):
        """Constat d'audit : préparer l'e-mail rallongeait la réponse d'une dizaine de millisecondes pour l'adresse
        d'un agent. Toute réponse attend désormais la même durée minimale (horloge simulée : avancée de 10 ms par le
        travail fait pour un agent, rien pour une adresse inconnue)."""
        clock = {"now": 100.0}
        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            clock["now"] += seconds

        real_send = services.send_password_reset

        def slow_send(*args, **kwargs):
            clock["now"] += 0.010  # le travail en plus pour une adresse connue
            return real_send(*args, **kwargs)

        durations = {}
        with (
            mock.patch.object(views, "RESET_RESPONSE_SECONDS", 0.5),
            mock.patch.object(views.time, "monotonic", side_effect=lambda: clock["now"]),
            mock.patch.object(views.time, "sleep", side_effect=fake_sleep),
            mock.patch.object(services, "send_password_reset", side_effect=slow_send),
        ):
            for email in (self.user.email, "personne@example.invalid"):
                before = clock["now"]
                self.ask(email, Client())
                durations[email] = round(clock["now"] - before, 6)
        self.assertEqual(durations[self.user.email], 0.5)
        self.assertEqual(durations["personne@example.invalid"], 0.5)
        self.assertEqual(len(sleeps), 2)
        self.assertTrue(OutboundEmail.objects.filter(to_address=self.user.email).exists())

    def test_compte_inconnu_aucun_email_aucune_fuite(self):
        response = self.ask("personne@example.invalid")
        self.assertRedirects(response, reverse("accounts:password_reset_sent"), fetch_redirect_response=False)
        self.assertEqual(OutboundEmail.objects.count(), 0)
        self.assertEqual(self.events("password_reset_sent").count(), 0)
        self.assertEqual(self.events("password_reset_requested").count(), 1)
        self.assertNotIn(
            "personne@example.invalid", str(list(self.events("password_reset_requested").values("detail")))
        )

    def test_compte_inactif_aucun_email(self):
        inactive = make_agent(is_active=False)
        self.ask(inactive.email)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_page_de_confirmation_ne_confirme_rien(self):
        html = self.client.get(reverse("accounts:password_reset_sent")).content.decode()
        self.assertIn("Si cette adresse correspond à un compte actif", html)

    def test_adresse_mal_formee(self):
        response = self.ask("pas-une-adresse")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Saisissez une adresse e-mail valide")
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_limite_par_adresse_email_sans_changer_la_reponse(self):
        locations = []
        for _ in range(views.RESET_EMAIL_LIMIT + 3):
            response = self.ask(self.user.email)
            locations.append((response.status_code, response["Location"]))
        self.assertEqual(len(set(locations)), 1)  # toujours la même réponse
        self.assertEqual(OutboundEmail.objects.filter(to_address=self.user.email).count(), views.RESET_EMAIL_LIMIT)
        self.assertEqual(self.events("password_reset_throttled").count(), 3)

    def test_limite_par_adresse_ip(self):
        with mock.patch.object(views, "RESET_IP_LIMIT", 2):
            statuses = [self.ask(f"personne{n}@example.invalid").status_code for n in range(4)]
        self.assertEqual(statuses, [302, 302, 429, 429])
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(reverse("accounts:password_reset_request"), {"email": self.user.email})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_demande_ne_modifie_pas_le_compte(self):
        self.ask(self.user.email)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        self.assertTrue(self.user.has_mfa)


class PasswordResetConfirmTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        services.send_password_reset(self.user)
        self.link = last_email_link(self.user.email)

    def test_lien_valide_affiche_le_formulaire_sans_rien_modifier(self):
        response = self.client.get(self.link)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn("Choisissez un nouveau mot de passe", html)
        self.assertRegex(html, r'<input type="password" name="new_password1" autocomplete="new-password"')
        self.assertRegex(html, r'<input type="password" name="new_password2" autocomplete="new-password"')
        self.assertIn("Au moins 12", html)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        # Le lien reste utilisable après une simple consultation (analyse automatique par la messagerie).
        self.assertEqual(self.client.get(self.link).status_code, 200)
        self.assertFalse(self.is_authenticated())

    def test_nouveau_mot_de_passe(self):
        response = self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertFalse(self.user.check_password(PASSWORD))
        self.assertEqual(self.events("password_reset_done").count(), 1)
        self.assertTrue(any("modifié" in m for m in messages_of(response)))
        # La réinitialisation ne connecte pas : il faut encore passer par la connexion complète.
        self.assertFalse(self.is_authenticated())
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_ne_desactive_pas_la_double_authentification(self):
        secret = self.user.totp_secret
        self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_mfa)
        self.assertEqual(self.user.totp_secret, secret)
        # Et la connexion suivante demande bien le code.
        other = Client()
        response = self.post_password(password=NEW_PASSWORD, client=other)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertFalse(self.is_mfa_verified(other))

    def test_invalide_les_sessions_ouvertes(self):
        # Les connexions ont lieu AVANT l'envoi du lien (une connexion rend les liens précédents inutilisables).
        other = Client()
        self.force_agent_session(other)
        self.force_agent_session(self.client)
        self.assertEqual(other.get(reverse("accounts:password_change")).status_code, 200)
        services.send_password_reset(self.user)
        link = last_email_link(self.user.email)
        response = self.client.post(link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertEqual(response.status_code, 302)
        # Ni l'autre appareil, ni ce navigateur ne restent connectés.
        self.assertEqual(other.get(reverse("accounts:password_change")).status_code, 302)
        self.assertFalse(self.is_authenticated())
        self.assertEqual(self.client.get(reverse("accounts:password_change")).status_code, 302)

    def test_leve_le_verrouillage(self):
        StaffUser.objects.filter(pk=self.user.pk).update(failed_logins=10)
        self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 0)
        self.assertIsNone(self.user.locked_until)

    def test_lien_deja_utilise(self):
        data = {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
        self.client.post(self.link, data)
        for method in (
            self.client.get,
            lambda url: self.client.post(
                url, {"new_password1": "Autre-mdp-valide-3", "new_password2": "Autre-mdp-valide-3"}
            ),
        ):
            response = method(self.link)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Ce lien n'est plus valable")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))

    def test_lien_expire(self):
        late = dt.datetime.now() + dt.timedelta(days=3, minutes=1)
        with mock.patch.object(default_token_generator, "_now", return_value=late):
            response = self.client.get(self.link)
            self.assertContains(response, "Ce lien n'est plus valable")
            response = self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
            self.assertContains(response, "Ce lien n'est plus valable")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_lien_encore_valable_pendant_une_heure(self):
        # Constat d'audit AUT-09 : 1 heure pour la réinitialisation (3 jours auparavant ; test_durees_des_liens.py).
        soon = dt.datetime.now() + dt.timedelta(minutes=59)
        with mock.patch.object(default_token_generator, "_now", return_value=soon):
            self.assertContains(self.client.get(self.link), "Choisissez un nouveau mot de passe")

    def test_lien_invalide_apres_une_connexion(self):
        """Le jeton dépend de la dernière connexion : se connecter entre-temps le rend inutilisable."""
        self.full_login()
        other = Client()
        self.assertContains(other.get(self.link), "Ce lien n'est plus valable")

    def test_liens_falsifies(self):
        uid, token = re.search(r"/reinitialisation/([^/]+)/([^/]+)/", self.link).groups()
        other = make_agent()
        other_uid = urlsafe_base64_encode(force_bytes(other.pk))
        bad_links = [
            f"/gestion/reinitialisation/{uid}/{token[:-1]}x/",  # jeton modifié
            f"/gestion/reinitialisation/{other_uid}/{token}/",  # jeton d'un autre compte
            f"/gestion/reinitialisation/{uid}/abc-123/",
            "/gestion/reinitialisation/!!!/jeton/",
            "/gestion/reinitialisation/abc/jeton/",
            f"/gestion/reinitialisation/{urlsafe_base64_encode(force_bytes(10**30))}/{token}/",
            f"/gestion/reinitialisation/{urlsafe_base64_encode(force_bytes(-5))}/{token}/",
            f"/gestion/reinitialisation/{urlsafe_base64_encode(b'\xff\xfe')}/{token}/",
        ]
        for link in bad_links:
            with self.subTest(link=link):
                response = self.client.get(link)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Ce lien n'est plus valable")
                self.assertNotContains(response, "new_password1")

    def test_message_identique_pour_tous_les_liens_invalides(self):
        uid, token = re.search(r"/reinitialisation/([^/]+)/([^/]+)/", self.link).groups()
        pages = {
            self.client.get(f"/gestion/reinitialisation/{uid}/{token[:-1]}x/").content,
            self.client.get("/gestion/reinitialisation/AAAA/inconnu/").content,
        }
        self.assertEqual(len(pages), 1)

    def test_compte_desactive_depuis_l_envoi(self):
        StaffUser.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertContains(self.client.get(self.link), "Ce lien n'est plus valable")
        response = self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertContains(response, "Ce lien n'est plus valable")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_regles_de_mot_de_passe(self):
        for password in ("court", "abcdefghijklmnop", "password1234"):
            with self.subTest(password=password):
                response = self.client.post(self.link, {"new_password1": password, "new_password2": password})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="error-summary"')
                self.assertNotContains(response, f'value="{password}"')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_confirmation_differente(self):
        response = self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD + "x"})
        self.assertContains(response, "Les deux mots de passe ne sont pas identiques.")

    def test_limitation_des_liens_invalides(self):
        with mock.patch.object(views, "INVALID_LINK_LIMIT", 2):
            statuses = [self.client.get("/gestion/reinitialisation/AAAA/inconnu/").status_code for _ in range(4)]
            valid = self.client.get(self.link)  # un lien valable reste utilisable
        self.assertEqual(statuses, [200, 200, 429, 429])
        self.assertEqual(valid.status_code, 200)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_csrf_accepte_avec_jeton(self):
        client = Client(enforce_csrf_checks=True)
        page = client.get(self.link)
        response = client.post(
            self.link,
            {
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
                "csrfmiddlewaretoken": hidden_value(page, "csrfmiddlewaretoken"),
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_le_mot_de_passe_oublie_pour_un_compte_sans_mot_de_passe(self):
        """Un agent invité qui n'a jamais utilisé son invitation peut passer par « Mot de passe oublié » : textes
        d'accueil (pas « votre double authentification reste active »), puis activation du téléphone enchaînée,
        comme après une invitation (le lien prouve la boîte e-mail)."""
        user = make_invited_user()
        self.client.post(reverse("accounts:password_reset_request"), {"email": user.email})
        email = OutboundEmail.objects.filter(to_address=user.email).latest("pk")
        self.assertIn("Choisissez votre mot de passe", email.subject)
        self.assertIn("Vous activerez ensuite la double authentification", email.body_text)
        self.assertNotIn("Votre mot de passe actuel reste valable", email.body_text)
        link = last_email_link(user.email)
        page = self.client.get(link)
        self.assertContains(page, "Choisissez votre mot de passe")
        self.assertNotContains(page, "reste active")
        response = self.client.post(link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertTrue(user.check_password(NEW_PASSWORD))
        self.assertContains(self.client.get(reverse("accounts:mfa_setup")), "Activer la double authentification")
        # Premier mot de passe : pas d'e-mail « votre mot de passe a été modifié ».
        self.assertFalse(OutboundEmail.objects.filter(to_address=user.email, kind="staff_password_changed").exists())

    def test_reinitialisation_informe_l_agent_par_e_mail(self):
        """Constat d'audit : aucun e-mail « votre mot de passe a été modifié » n'était envoyé."""
        self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        notice = OutboundEmail.objects.get(to_address=self.user.email, kind="staff_password_changed")
        self.assertIn("Votre mot de passe a été modifié", notice.subject)
        self.assertIn("Si ce n'est pas vous, prévenez tout de suite l'administrateur", notice.body_text)
        self.assertIn(reverse("accounts:password_reset_request"), notice.body_text)

    def test_page_du_lien_dit_la_verite_sur_la_double_authentification(self):
        self.assertContains(self.client.get(self.link), "Votre double authentification reste active")
        without = make_agent(with_mfa=False)
        services.send_password_reset(without)
        page = self.client.get(last_email_link(without.email))
        self.assertNotContains(page, "reste active")
        self.assertContains(page, "vous activerez la double authentification")


class InvitationTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.invited = make_invited_user()
        services.send_invitation(self.invited)
        self.link = last_email_link(self.invited.email)

    def test_le_compte_invite_n_a_pas_de_mot_de_passe(self):
        self.assertFalse(self.invited.has_usable_password())
        self.assertEqual(self.post_password(email=self.invited.email, password="n-importe-quoi-1").status_code, 200)

    def test_page_d_invitation(self):
        response = self.client.get(self.link)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choisissez votre mot de passe")
        self.assertContains(response, "double authentification")
        self.assertContains(response, self.invited.full_name)

    def test_parcours_complet_invitation_mot_de_passe_double_authentification(self):
        # 1. Choix du mot de passe : on enchaîne sur l'activation, sans être encore connecté.
        response = self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.invited.refresh_from_db()
        self.assertTrue(self.invited.check_password(NEW_PASSWORD))
        session = self.client.session
        self.assertEqual(session["pre_mfa_user_id"], self.invited.pk)
        self.assertNotIn("_auth_user_id", session)
        self.assertNotIn("mfa_verified", session)
        self.assertEqual(self.events("invitation_accepted").count(), 1)
        self.assertEqual(self.client.get("/gestion/agenda").status_code, 302)
        # 2. Activation de la double authentification.
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertContains(page, "Activer la double authentification")
        secret = self.client.session["pre_mfa_secret"]
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.assertTrue(self.is_mfa_verified())
        self.invited.refresh_from_db()
        self.assertTrue(self.invited.has_mfa)

    def test_invitation_a_usage_unique(self):
        self.client.post(self.link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        other = Client()
        self.assertContains(other.get(self.link), "Ce lien n'est plus valable")
        response = other.post(
            self.link, {"new_password1": "Pirate-mdp-valide-5", "new_password2": "Pirate-mdp-valide-5"}
        )
        self.assertContains(response, "Ce lien n'est plus valable")
        self.invited.refresh_from_db()
        self.assertTrue(self.invited.check_password(NEW_PASSWORD))

    def test_invitation_expiree(self):
        late = dt.datetime.now() + dt.timedelta(days=4)
        with mock.patch.object(default_token_generator, "_now", return_value=late):
            response = self.client.get(self.link)
        self.assertContains(response, "Ce lien n'est plus valable")
        # Deux issues claires, sans affirmer la raison (le lien a peut-être déjà servi) : se connecter si le mot de
        # passe est déjà choisi, sinon demander l'invitation à l'administrateur ou recevoir un nouveau lien.
        self.assertContains(response, "Vous avez déjà choisi votre mot de passe")
        self.assertContains(response, "demandez à votre administrateur de vous renvoyer l'invitation")
        self.assertContains(response, reverse("accounts:password_reset_request"))
        self.assertContains(response, f'href="{reverse("accounts:login")}"')
        self.invited.refresh_from_db()
        self.assertFalse(self.invited.has_usable_password())

    def test_invitation_d_un_compte_desactive(self):
        StaffUser.objects.filter(pk=self.invited.pk).update(is_active=False)
        self.assertContains(self.client.get(self.link), "Ce lien n'est plus valable")

    def test_invitation_d_un_compte_qui_a_deja_la_double_authentification(self):
        """Le code reste exigé : l'invitation ne permet pas de contourner la double authentification."""
        user = make_agent()
        services.send_invitation(user)
        link = last_email_link(user.email)
        response = self.client.post(link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertFalse(self.is_authenticated())
        self.assertFalse(self.is_mfa_verified())

    def test_regles_de_mot_de_passe(self):
        response = self.client.post(self.link, {"new_password1": "court", "new_password2": "court"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="error-summary"')
        self.invited.refresh_from_db()
        self.assertFalse(self.invited.has_usable_password())

    def test_le_lien_de_reinitialisation_n_est_pas_un_lien_d_invitation_mais_meme_mecanique(self):
        """Les deux jetons sont de même nature : ils ne sont pas interchangeables entre comptes."""
        other = make_agent()
        uid = urlsafe_base64_encode(force_bytes(other.pk))
        token = default_token_generator.make_token(self.invited)
        response = self.client.get(reverse("accounts:invitation", kwargs={"uidb64": uid, "token": token}))
        self.assertContains(response, "Ce lien n'est plus valable")


class PasswordResetCancelTests(AccountsTestCase):
    """« Je ne suis pas à l'origine de cette demande » : le second lien de l'e-mail annule le lien de réinitialisation."""

    def setUp(self):
        super().setUp()
        # Compte créé (mot de passe choisi) bien avant la demande, comme dans la réalité.
        StaffUser.objects.filter(pk=self.user.pk).update(password_changed_at=timezone.now() - dt.timedelta(days=30))
        self.user.refresh_from_db()

    def request_reset(self):
        # E-mail envoyé « il y a une minute » : les jetons comptent en secondes, et la page compare l'heure d'envoi à
        # celle d'un changement de mot de passe ou d'une annulation (faits ici dans la même seconde).
        # L'heure du jeton est l'heure de Paris sans fuseau (générateur de Django) : elle se calcule depuis l'instant
        # réel d'il y a une minute. Retirer une minute à l'heure sans fuseau donnait, de 3 h à 3 h 01 le jour du
        # passage à l'heure d'été, une heure qui n'existe pas (2 h 59) : la page croyait l'e-mail envoyé une heure
        # plus tard, après le changement de mot de passe, et quatre tests échouaient.
        sent = timezone.localtime(timezone.now() - dt.timedelta(minutes=1)).replace(tzinfo=None)
        with mock.patch.object(default_token_generator, "_now", return_value=sent):
            self.client.post(reverse("accounts:password_reset_request"), {"email": self.user.email})
        body = OutboundEmail.objects.filter(to_address=self.user.email).order_by("-pk").first().body_text
        links = re.findall(r"https?://[^/\s]+(/gestion/\S+)", body)
        self.assertEqual(len(links), 2, body)
        return links  # [lien de réinitialisation, lien d'annulation]

    def test_l_e_mail_contient_le_lien_d_annulation(self):
        reset, cancel = self.request_reset()
        uid = reset.split("/")[3]
        self.assertTrue(cancel.startswith(f"/gestion/reinitialisation/{uid}/") and cancel.endswith("/annuler/"))
        body = OutboundEmail.objects.get(to_address=self.user.email).body_text
        self.assertIn("Vous n'êtes pas à l'origine de cette demande ? Annulez ce lien", body)
        # Signaler la demande ne doit pas faire circuler le lien personnel.
        self.assertIn("sans lui transférer ce message", body)

    def test_le_lien_d_annulation_ne_permet_pas_de_choisir_un_mot_de_passe(self):
        """Constat d'audit : retirer « annuler/ » du lien d'annulation donnait le lien de réinitialisation. Il a
        désormais son propre jeton : l'agent peut le recopier pour signaler la demande sans donner la main."""
        reset, cancel = self.request_reset()
        self.assertNotEqual(cancel, reset + "annuler/")
        stripped = cancel.removesuffix("annuler/")
        response = Client().get(stripped)
        self.assertNotContains(response, "new_password1", status_code=response.status_code)
        self.assertContains(response, "Ce lien n'est plus valable", status_code=response.status_code)
        response = Client().post(stripped, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        # Le vrai lien de réinitialisation, lui, fonctionne toujours.
        self.assertContains(Client().get(reset), "new_password1")

    def test_apres_utilisation_du_lien_la_page_dit_que_le_mot_de_passe_a_change(self):
        """Constat d'audit : après l'utilisation du lien par un tiers, la page affirmait à tort « Votre mot de passe
        n'a pas été modifié par ce lien ». Elle dit maintenant la vérité, avec la date."""
        reset, cancel = self.request_reset()
        Client().post(reset, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        for response in (self.client.get(cancel), self.client.post(cancel)):
            self.assertContains(response, "Le mot de passe de ce compte a été modifié")
            self.assertContains(response, "après l'envoi de cet e-mail")
            self.assertNotContains(response, "n'a pas été modifié")
            self.assertNotContains(response, 'method="post"')
            self.assertContains(response, reverse("accounts:password_reset_request"))
        self.assertFalse(self.events("password_reset_cancelled").exists())

    def test_page_et_e_mail_ne_parlent_de_double_authentification_que_si_elle_existe(self):
        reset, cancel = self.request_reset()
        Client().post(reset, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertContains(self.client.get(cancel), "Votre double authentification n'a pas changé")
        notice = OutboundEmail.objects.get(to_address=self.user.email, kind="staff_password_changed")
        self.assertIn("Votre double authentification n'a pas changé", notice.body_text)
        StaffUser.objects.filter(pk=self.user.pk).update(totp_secret="", totp_confirmed_at=None)
        self.assertNotContains(self.client.get(cancel), "double authentification n'a pas changé")
        self.user.refresh_from_db()
        services.notify_password_changed(self.user)
        last = OutboundEmail.objects.filter(kind="staff_password_changed").latest("pk")
        self.assertNotIn("double authentification", last.body_text)

    def test_lien_annule_puis_rouvert(self):
        _, cancel = self.request_reset()
        self.client.post(cancel)
        response = Client().get(cancel)
        self.assertContains(response, "Ce lien ne fonctionne déjà plus")
        self.assertContains(response, "Votre mot de passe n'a pas été modifié depuis l'envoi de cet e-mail")
        self.assertNotContains(response, 'method="post"')

    def test_ancien_lien_d_annulation_encore_accepte(self):
        """E-mails envoyés avant la mise à jour : le lien d'annulation portait le jeton de réinitialisation."""
        reset, _ = self.request_reset()
        legacy = reset + "annuler/"
        self.assertContains(self.client.get(legacy), "Annuler le lien")
        self.assertContains(self.client.post(legacy), "Le lien de réinitialisation est annulé")
        self.assertNotContains(Client().get(reset), "new_password1")

    def test_ouvrir_le_lien_n_annule_rien(self):
        """Les logiciels de sécurité de la messagerie ouvrent les liens : seul le bouton annule."""
        reset, cancel = self.request_reset()
        response = self.client.get(cancel)
        self.assertContains(response, "Annuler le lien")
        self.assertContains(response, 'method="post"')
        self.assertContains(self.client.get(reset), "new_password1")
        self.assertFalse(self.events("password_reset_cancelled").exists())

    def test_le_bouton_annule_le_lien_et_garde_le_mot_de_passe(self):
        reset, cancel = self.request_reset()
        response = self.client.post(cancel)
        self.assertContains(response, "Le lien de réinitialisation est annulé")
        self.assertEqual(self.events("password_reset_cancelled").get().user, self.user)
        # Le lien de réinitialisation ne fonctionne plus, même dans un autre navigateur.
        page = Client().get(reset)
        self.assertNotContains(page, "new_password1")
        self.assertContains(page, "plus valable", status_code=page.status_code)
        # Le mot de passe actuel reste valable.
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        # Une seconde annulation (ou un clic tardif) dit simplement que le lien ne fonctionne plus.
        self.assertContains(Client().get(cancel), "Ce lien ne fonctionne déjà plus")

    def test_une_nouvelle_demande_apres_l_annulation_fonctionne(self):
        _, cancel = self.request_reset()
        self.client.post(cancel)
        reset, _ = self.request_reset()
        self.assertContains(Client().get(reset), "new_password1")

    def test_l_annulation_ne_touche_que_ce_compte(self):
        other = make_agent()
        token = tokens.link_token_generator.make_token(other)
        _, cancel = self.request_reset()
        self.client.post(cancel)
        other.refresh_from_db()
        self.assertTrue(tokens.link_token_generator.check_token(other, token))
        self.assertIsNone(other.links_revoked_at)

    def test_les_liens_envoyes_avant_la_mise_a_jour_restent_valables(self):
        """Sans annulation, le jeton est celui de Django : les e-mails déjà envoyés fonctionnent toujours."""
        token = default_token_generator.make_token(self.user)
        self.assertTrue(tokens.link_token_generator.check_token(self.user, token))
        self.assertEqual(tokens.link_token_generator.make_token(self.user), token)

    def test_lien_d_annulation_invalide(self):
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        response = self.client.get(f"/gestion/reinitialisation/{uid}/faux-jeton-abc/annuler/")
        self.assertContains(response, "Ce lien ne fonctionne déjà plus")
        self.assertNotContains(response, 'method="post"')
        # La page ne sait rien du compte : elle n'affirme rien sur le mot de passe, et dit quoi faire.
        self.assertNotContains(response, "n'a pas été modifié")
        self.assertContains(response, "prévenez tout de suite l'administrateur")
        self.assertContains(response, reverse("accounts:password_reset_request"))
        self.assertEqual(self.events("link_invalid").get().detail["purpose"], "reset_cancel")
        self.assertEqual(self.client.post(f"/gestion/reinitialisation/{uid}/faux-jeton-abc/annuler/").status_code, 200)
        self.assertFalse(self.events("password_reset_cancelled").exists())
