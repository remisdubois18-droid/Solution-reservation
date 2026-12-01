"""Paramètre « Exiger la confirmation par e-mail des réservations en ligne » : désactivé par défaut, délai borné,
journalisé ; libellés du journal de sécurité et de la file d'e-mails."""

from administration import views_admin
from administration.tests.admin_helpers import AdminTestCase
from administration.tests.test_admin_settings import settings_data, subject_url
from core.models import SecurityEvent, SiteSettings


class ConfirmationSettingTests(AdminTestCase):
    def test_desactive_par_defaut_et_affiche(self):
        site = SiteSettings.load()
        self.assertFalse(site.require_email_confirmation)
        self.assertEqual(site.confirmation_minutes, 30)
        response = self.client.get(subject_url("confirmation_minutes"))
        self.assertContains(response, "Exiger la confirmation par e-mail des réservations en ligne")
        self.assertContains(response, 'name="confirmation_minutes"')
        self.assertContains(response, 'aria-describedby="aide-confirmation_minutes')

    def test_activation_journalisee(self):
        response = self.client.post(
            subject_url("confirmation_minutes"), settings_data(require_email_confirmation="on", confirmation_minutes="45")
        )
        self.assertRedirects(response, subject_url("confirmation_minutes"))
        site = SiteSettings.load()
        self.assertEqual((site.require_email_confirmation, site.confirmation_minutes), (True, 45))
        changes = SecurityEvent.objects.get(kind="admin_settings_updated").detail["changes"]
        self.assertEqual(changes["require_email_confirmation"], {"old": False, "new": True})
        self.assertEqual(changes["confirmation_minutes"], {"old": 30, "new": 45})

    def test_delai_borne(self):
        for value in ("9", "1441", "-5", "abc"):
            with self.subTest(value=value):
                response = self.client.post(subject_url("confirmation_minutes"), settings_data(confirmation_minutes=value))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].has_error("confirmation_minutes"))
        for value, expected in (("10", 10), ("1440", 1440), ("", 30)):
            with self.subTest(value=value):
                self.client.post(subject_url("confirmation_minutes"), settings_data(confirmation_minutes=value))
                self.assertEqual(SiteSettings.load().confirmation_minutes, expected)

    def test_libelles_en_francais(self):
        for kind in (
            "personal_confirm",
            "public_confirmation_resent",
            "booking_confirmation_expired",
            "booking_confirmation_extended",  # nouvelle échéance après une restauration (revue E×F×G)
        ):
            self.assertIn(kind, views_admin.EVENT_LABELS)
        self.assertIn("family_confirm_request", views_admin.MAIL_KIND_LABELS)
        self.assertIn("require_email_confirmation", views_admin.FIELD_LABELS)
