"""La classe n'est plus demandée : les e-mails (familles et professeurs) ne la citent plus, même pour un ancien
rendez-vous qui en a une, et un e-mail déjà en file avant la mise à jour (texte déjà écrit) part normalement."""

from django.core import mail as outbox

from core.models import OutboundEmail
from core.services import mail
from core.services.booking_common import queue_family_email
from notifications import services
from notifications.tests.helpers import NotificationTestCase, make_email


class EmailsSansClasseTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.teacher.notify_each_event = True
        self.teacher.save()
        self.booking = self.booking_in(72)  # ancien rendez-vous : classe « Cycle 1 » enregistrée

    def bodies(self):
        return {email.kind: email.body_text for email in OutboundEmail.objects.filter(booking=self.booking)}

    def test_e_mails_des_familles_sans_la_classe(self):
        for kind in ("family_confirmation", "family_reminder", "family_cancelled", "family_new_link"):
            with self.subTest(kind=kind):
                email = queue_family_email(kind, self.booking, f"essai-{kind}")
                self.assertIn("Instrument : Violon", email.body_text)
                self.assertNotIn("Classe", email.body_text)
                self.assertNotIn("Cycle 1", email.body_text)

    def test_e_mail_du_professeur_sans_la_classe(self):
        mail.notify_teacher(self.booking, "created")
        body = self.bodies()["teacher_event"]
        self.assertIn("Instrument : Violon", body)
        self.assertNotIn("Classe", body)
        self.assertNotIn("Cycle 1", body)

    def test_un_e_mail_deja_en_file_avec_la_classe_part_normalement(self):
        queued = make_email(
            kind="family_confirmation",
            booking=self.booking,
            to_address=self.booking.email,
            dedupe_key=f"family_confirmation:{self.booking.pk}:v1",
            body_text="Instrument : Violon\nClasse : Cycle 1\nRéférence : X\n",
        )
        report = services.send_pending_emails()
        self.assertEqual((report.sent, report.failed), (1, 0))
        queued.refresh_from_db()
        self.assertEqual(queued.status, OutboundEmail.Status.SENT)
        self.assertEqual(outbox.outbox[0].body, "Instrument : Violon\nClasse : Cycle 1\nRéférence : X\n")
