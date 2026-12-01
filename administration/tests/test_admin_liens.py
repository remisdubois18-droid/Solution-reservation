"""Liens envoyés aux agents : un nouvel envoi remplace l'ancien, et l'administrateur peut les annuler (constat d'audit).

Avant : « Renvoyer l'invitation » laissait l'ancien lien valable 3 jours ; si le premier e-mail était arrivé dans une
boîte partagée ou avait été transféré, la première personne à l'ouvrir choisissait le mot de passe.
"""

import datetime as dt
import re
from unittest import mock

from django.test import Client
from django.utils import timezone

from accounts.tests.helpers import NEW_PASSWORD, last_email_link
from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from core.models import OutboundEmail, SecurityEvent, StaffUser

Role = StaffUser.Role


class InvitationLinkTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        # Chaque envoi ou annulation a lieu 2 secondes après le précédent (comme à la main) : la date d'annulation entre
        # dans le jeton à la seconde près.
        start = timezone.now()
        ticks = iter(start + dt.timedelta(seconds=2 * n) for n in range(1, 100))
        self.enterContext(mock.patch("accounts.services.timezone.now", side_effect=lambda: next(ticks)))
        self.invited = StaffUser.objects.create_user(
            email="lea.girard@example.fr", full_name="Léa Girard-N'Diaye", role=Role.PROFESSOR
        )
        self.client.post(url("user_invite", pk=self.invited.pk))
        self.first = last_email_link(self.invited.email)

    def test_renvoyer_l_invitation_annule_l_ancien_lien(self):
        self.client.post(url("user_invite", pk=self.invited.pk))
        second = last_email_link(self.invited.email)
        self.assertNotEqual(self.first, second)
        self.assertContains(Client().get(self.first), "Ce lien n'est plus valable")
        self.assertContains(Client().get(second), "Choisissez votre mot de passe")

    def test_annuler_l_invitation(self):
        page = self.client.get(url("user_edit", pk=self.invited.pk))
        self.assertContains(page, "Annuler l'invitation")
        response = self.client.post(url("user_links_cancel", pk=self.invited.pk))
        self.assertRedirects(response, url("user_edit", pk=self.invited.pk), fetch_redirect_response=False)
        self.assertIn("est annulée\u00a0: le lien envoyé ne fonctionne plus", messages_of(response)[-1])
        self.assertContains(Client().get(self.first), "Ce lien n'est plus valable")
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_links_cancelled", user=self.invited).exists())
        # Une nouvelle invitation fonctionne aussitôt.
        self.client.post(url("user_invite", pk=self.invited.pk))
        link = last_email_link(self.invited.email)
        response = Client().post(link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertEqual(response.status_code, 302)

    def test_rien_a_annuler_pour_un_compte_actif(self):
        response = self.client.post(url("user_links_cancel", pk=self.agent.pk))
        self.assertIn("Aucune invitation", messages_of(response)[-1])
        self.assertNotContains(self.client.get(url("user_edit", pk=self.agent.pk)), "Annuler l'invitation")


class PhoneActivationLinkTests(AdminTestCase):
    """Compte local qui a choisi son mot de passe sans enregistrer de téléphone : l'administrateur peut lui envoyer le
    lien d'activation (sinon, il n'avait aucun bouton pour l'aider)."""

    def setUp(self):
        super().setUp()
        StaffUser.objects.filter(pk=self.agent.pk).update(totp_secret="", totp_confirmed_at=None)
        self.agent.refresh_from_db()

    def test_bouton_et_envoi(self):
        page = self.client.get(url("user_edit", pk=self.agent.pk))
        self.assertContains(page, "Envoyer le lien d'activation du téléphone")
        self.assertContains(page, "Annuler le lien d'activation")
        response = self.client.post(url("user_phone_activation", pk=self.agent.pk))
        self.assertIn("lien d'activation du téléphone", messages_of(response)[0])
        email = OutboundEmail.objects.get(to_address=self.agent.email)
        self.assertEqual(email.kind, "staff_mfa_activation")
        self.assertTrue(re.search(r"/gestion/invitation/[^/]+/[^/]+/telephone/", email.body_text))
        # Envoyé par l'administrateur : le texte le dit, et n'avertit pas d'un mot de passe peut-être connu.
        self.assertIn("vous envoie ce lien pour enregistrer votre téléphone", email.body_text)
        self.assertNotIn("Quelqu'un connaît peut-être votre mot de passe", email.body_text)

    def test_chaque_bouton_a_un_nom_distinct(self):
        # Lecteur d'écran qui parcourt les boutons : deux « Envoyer le lien » ne disaient pas lequel était lequel.
        html = self.client.get(url("user_edit", pk=self.agent.pk)).content.decode()
        actions = html[html.index('id="actions-title"') :]
        labels = re.findall(r'<button class="button[^"]*" type="submit">([^<]+)</button>', actions)
        self.assertEqual(len(labels), len(set(labels)), labels)
        self.assertIn("Envoyer le lien d'activation du téléphone", labels)
        self.assertIn("Réinitialiser le mot de passe", labels)
        self.assertIn("Annuler le lien d'activation du téléphone", labels)

    def test_refuse_pour_un_compte_qui_a_deja_un_telephone(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(totp_secret="JBSWY3DPEHPK3PXP", totp_confirmed_at="2026-01-01")
        response = self.client.post(url("user_phone_activation", pk=self.agent.pk))
        self.assertIn("déjà un téléphone", messages_of(response)[0])
        self.assertFalse(OutboundEmail.objects.exists())
