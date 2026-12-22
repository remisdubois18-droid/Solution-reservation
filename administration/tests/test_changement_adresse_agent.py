"""Adresse e-mail d'un compte d'agent changée par un tiers (constat d'audit DRO-02).

Avant la correction, un gestionnaire pouvait remplacer l'adresse d'un collègue par une boîte qu'il contrôle, puis y
faire partir un lien de mot de passe ou réinitialiser sa double authentification, sans que l'ancienne adresse soit
prévenue ni qu'aucun administrateur le sache.
"""

from django.test import Client, override_settings

from accounts import services
from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from administration.tests.test_admin_users import account_data
from core.models import OutboundEmail, Profile, StaffUser
from core.tests.factories import make_user

NEW_ADDRESS = "boite.du.gestionnaire@example.fr"


class EmailChangeTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        profile = Profile.objects.create(
            code="gestion-comptes",
            name="Gestion des comptes",
            bookings=Profile.Level.WRITE,
            availability=Profile.Level.WRITE,
            teachers_admin=Profile.Level.READ,
            accounts_admin=Profile.Level.WRITE,
        )
        self.manager = make_user(role=StaffUser.Role.MANAGER, all_teachers=True)
        self.manager.full_name = "Gestionnaire Indélicat"
        self.manager.profile = profile
        self.manager.save()
        self.assertEqual(self.manager.profile.accounts_admin, Profile.Level.WRITE)
        self.old_address = self.agent.email
        self.as_manager = login(Client(), self.manager)

    def change_address(self, client=None, address=NEW_ADDRESS):
        values = {"email": address, "full_name": self.agent.full_name, "role": self.agent.role}
        response = (client or self.as_manager).post(url("user_edit", pk=self.agent.pk), account_data(**values))
        self.agent.refresh_from_db()
        return response

    def test_avis_a_l_ancienne_adresse(self):
        self.change_address()
        self.assertEqual(self.agent.email, NEW_ADDRESS)
        notice = OutboundEmail.objects.get(kind="staff_email_changed")
        self.assertEqual(notice.to_address, self.old_address)
        self.assertIn("b***@example.fr", notice.body_text)  # nouvelle adresse masquée
        self.assertNotIn(NEW_ADDRESS, notice.body_text)
        self.assertIn("par Gestionnaire Indélicat", notice.body_text)
        self.assertNotIn("/gestion/reinitialisation/", notice.body_text)  # aucun lien secret
        self.assertNotIn("/gestion/invitation/", notice.body_text)

    def test_simple_changement_de_majuscules_sans_avis(self):
        self.change_address(address=self.agent.email.upper())
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_email_changed").exists())

    def test_changement_puis_lien_de_mot_de_passe_alerte_les_administrateurs(self):
        self.change_address()
        self.as_manager.post(url("user_password_link", pk=self.agent.pk))
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_password_reset", to_address=NEW_ADDRESS).exists())
        alert = OutboundEmail.objects.get(kind=services.EMAIL_CHANGE_ALERT_KIND)
        self.assertEqual(alert.to_address, self.admin.email)
        self.assertIn(self.agent.full_name, alert.body_text)
        self.assertIn("Gestionnaire Indélicat", alert.body_text)
        self.assertIn("lien pour choisir un nouveau mot de passe", alert.body_text)
        event = self.events(services.EMAIL_CHANGE_ALERT_EVENT).get()
        self.assertEqual(event.user, self.agent)
        self.assertEqual(event.detail["email_changed_by"], self.manager.pk)

    def test_changement_puis_reinitialisation_de_la_double_authentification(self):
        self.change_address()
        self.as_manager.post(url("user_reset_mfa", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.has_mfa)
        # Une seule alerte, même si la réinitialisation envoie aussi un lien d'activation.
        self.assertEqual(OutboundEmail.objects.filter(kind=services.EMAIL_CHANGE_ALERT_KIND).count(), 1)
        self.assertEqual(self.events(services.EMAIL_CHANGE_ALERT_EVENT).get().detail["action"], "mfa_reset")

    def test_mot_de_passe_oublie_apres_le_changement_alerte_aussi(self):
        self.change_address()
        Client().post("/gestion/mot-de-passe-oublie", {"email": NEW_ADDRESS})
        self.assertTrue(OutboundEmail.objects.filter(kind=services.EMAIL_CHANGE_ALERT_KIND).exists())

    def test_sans_changement_d_adresse_pas_d_alerte(self):
        self.as_manager.post(url("user_password_link", pk=self.agent.pk))
        self.assertFalse(OutboundEmail.objects.filter(kind=services.EMAIL_CHANGE_ALERT_KIND).exists())

    def test_changement_par_le_titulaire_lui_meme_pas_d_alerte(self):
        own = login(Client(), self.admin)
        values = {"email": "admin.nouvelle@example.fr", "full_name": self.admin.full_name, "role": "admin"}
        own.post(url("user_edit", pk=self.admin.pk), account_data(**values, contacts_scope="all"))
        self.assertIsNone(services.third_party_email_change(StaffUser.objects.get(pk=self.admin.pk), 24))

    @override_settings(RESCO_EMAIL_CHANGE_ALERT_HOURS=0)
    def test_alerte_desactivable(self):
        self.change_address()
        self.as_manager.post(url("user_password_link", pk=self.agent.pk))
        self.assertFalse(OutboundEmail.objects.filter(kind=services.EMAIL_CHANGE_ALERT_KIND).exists())


class LinksBlockedAfterEmailChangeTests(EmailChangeTests):
    """Option RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS (désactivée par défaut)."""

    def test_par_defaut_aucun_blocage(self):
        self.change_address()
        response = self.as_manager.post(url("user_password_link", pk=self.agent.pk))
        self.assertFalse(any("seul un administrateur" in text for text in messages_of(response)))

    @override_settings(RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS=4)
    def test_gestionnaire_bloque_administrateur_non(self):
        self.change_address()
        response = self.as_manager.post(url("user_password_link", pk=self.agent.pk))
        self.assertTrue(any("seul un administrateur" in text for text in messages_of(response)))
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_password_reset").exists())
        self.assertTrue(self.events("links_blocked_after_email_change").exists())
        self.as_manager.post(url("user_reset_mfa", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.has_mfa)
        # « Mot de passe oublié » n'envoie rien non plus, sans le dire.
        response = Client().post("/gestion/mot-de-passe-oublie", {"email": NEW_ADDRESS})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_password_reset").exists())
        # Un administrateur peut agir.
        self.client.post(url("user_password_link", pk=self.agent.pk))
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_password_reset", to_address=NEW_ADDRESS).exists())
