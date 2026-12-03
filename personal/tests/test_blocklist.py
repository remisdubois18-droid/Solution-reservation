"""Liste de blocage (EF-24) et lien personnel : le déplacement est refusé, l'annulation reste possible."""

from django.urls import reverse

from core.models import BlockedEmail, BookingEvent, SecurityEvent

from .helpers import PersonalTestCase, messages_of

Kind = BlockedEmail.Kind
MESSAGE = "Modification impossible en ligne. Contactez le conservatoire."


class MoveBlockedTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()

    def block(self):
        return BlockedEmail.objects.create(kind=Kind.ADDRESS, value="lea.martin@example.fr")

    def test_choix_du_creneau_refuse(self):
        rule = self.block()
        response = self.client.get(reverse("personal:move"), follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertIn(MESSAGE, messages_of(response))
        event = SecurityEvent.objects.get(kind="personal_move_blocked")
        self.assertEqual(event.detail, {"booking": self.booking.pk, "rule": rule.pk, "rule_kind": "address"})

    def test_recapitulatif_refuse(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="example.fr")
        response = self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)}, follow=True)
        self.assertIn(MESSAGE, messages_of(response))

    def test_deplacement_refuse_si_bloque_apres_l_affichage(self):
        confirm = self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)})
        self.assertEqual(confirm.status_code, 200)
        self.block()
        response = self.client.post(
            reverse("personal:move_confirm"), {"creneau": self.slot_iso(15), "version": 1, "reference": self.booking.reference}, follow=True
        )
        self.assertIn(MESSAGE, messages_of(response))
        booking = self.booking_now()
        self.assertEqual((booking.starts_at, booking.version), (self.start, 1))
        self.assertFalse(BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.MOVED).exists())
        self.assertNotIn("bloqu", " ".join(messages_of(response)))

    def test_l_annulation_reste_possible(self):
        self.block()
        response = self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.booking_now().status, "cancelled")

    def test_sans_blocage_le_deplacement_fonctionne(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="autre.fr")
        response = self.client.get(reverse("personal:move"))
        self.assertEqual(response.status_code, 200)
