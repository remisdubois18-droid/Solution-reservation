"""/sante et les e-mails en échec : une adresse isolée refusée par le serveur de messagerie n'est pas une panne."""

from django.test import TestCase

from core import views
from core.models import OutboundEmail


class SanteCourrielsTests(TestCase):
    def failed(self, number, attempts):
        OutboundEmail.objects.create(
            kind="booking_confirmation",
            dedupe_key=f"{attempts}-{number}",
            to_address=f"adresse{number}@example.invalid",
            subject="x",
            body_text="x",
            status=OutboundEmail.Status.FAILED,
            attempts=attempts,
        )

    def health(self):
        data = self.client.get("/sante").json()
        return data["status"], data["checks"]["mail_failed_24h"], data["checks"]["mail_refused_24h"]

    def test_une_adresse_refusee_est_une_information(self):
        self.failed(1, attempts=1)
        self.assertEqual(self.health(), ("ok", 0, 1))

    def test_beaucoup_d_adresses_refusees(self):
        for number in range(views.MANY_REFUSED_ADDRESSES):
            self.failed(number, attempts=1)
        self.assertEqual(self.health(), ("degraded", 0, views.MANY_REFUSED_ADDRESSES))

    def test_un_message_abandonne_apres_tous_les_essais(self):
        self.failed(1, attempts=OutboundEmail.MAX_ATTEMPTS)
        self.assertEqual(self.health(), ("degraded", 1, 0))
