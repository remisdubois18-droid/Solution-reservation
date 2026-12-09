"""Liste de blocage (EF-24) dans le parcours public : page autonome et version intégrable."""

from core.models import BlockedEmail, Booking, OutboundEmail, SecurityEvent
from public import protection

from .helpers import PublicTestCase, field_values

Kind = BlockedEmail.Kind


class BlocklistChecks:
    def test_adresse_bloquee_message_neutre(self):
        BlockedEmail.objects.create(kind=Kind.ADDRESS, value="famille.dupont@example.invalid")
        response = self.post_booking(email="Famille.Dupont+X@Example.invalid")
        self.assertEqual(response.status_code, 200)
        self.assertShows(response, "Réservation impossible en ligne pour le moment")
        self.assertShows(response, "Pour organiser votre rendez-vous, adressez-vous directement au conservatoire.")
        # Rien ne dit que l'adresse est bloquée, et la saisie est conservée.
        self.assertNotShows(response, "bloqu")
        self.assertNotShows(response, "liste")
        self.assertEqual(field_values(response)["student_last_name"], "Dupont")
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_domaine_bloque_et_trace_au_journal(self):
        rule = BlockedEmail.objects.create(kind=Kind.DOMAIN, value="example.invalid")
        self.post_booking()
        self.assertEqual(Booking.objects.count(), 0)
        event = SecurityEvent.objects.get(kind="public_booking_blocked")
        self.assertEqual(event.detail, {"teacher": self.teacher.pk, "rule": rule.pk, "rule_kind": "domain"})
        self.assertNotIn("dupont", str(event.detail).lower())

    def test_meme_message_que_la_limite_par_adresse(self):
        from public import views

        self.assertIs(views.NOTICE_BLOCKED, views.NOTICE_LIMIT_REACHED)

    def test_journal_plafonne(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="example.invalid")
        for _ in range(protection.LOG_LIMIT + 3):
            self.post_booking()
        self.assertEqual(SecurityEvent.objects.filter(kind="public_booking_blocked").count(), protection.LOG_LIMIT)

    def test_autres_adresses_non_concernees(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="spam.example")
        response = self.post_booking()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)


class StandaloneBlocklistTests(BlocklistChecks, PublicTestCase):
    base = ""


class EmbedBlocklistTests(BlocklistChecks, PublicTestCase):
    base = "/integre"
