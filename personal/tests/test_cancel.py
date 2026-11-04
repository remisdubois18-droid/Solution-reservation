"""Annulation du rendez-vous par la famille (EF-06)."""

import datetime as dt

from django.urls import reverse

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, SecurityEvent
from core.services import availability
from core.services.booking import Actor, update_booking
from core.tests.factories import make_booking
from personal.tests.helpers import PersonalTestCase, hidden_value, messages_of


class CancelPageTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.url = reverse("personal:cancel")

    def test_page_de_confirmation(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Annuler mon rendez-vous</h1>", html=True)
        self.assertContains(response, "Léa Martin")
        self.assertContains(response, "Oui, annuler le rendez-vous")
        self.assertContains(response, "Conserver le rendez-vous")
        self.assertContains(response, "Cette action est définitive")
        self.assertContains(response, f'href="{reverse("personal:move")}?ref={self.booking.reference}"')
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertEqual(hidden_value(response, "reference"), self.booking.reference)
        self.assertEqual(hidden_value(response, "version"), "1")

    def test_pas_de_coordonnees_en_clair(self):
        html = self.client.get(self.url).content.decode()
        for secret in ("lea.martin", "example.fr", "0612345678"):
            self.assertNotIn(secret, html)
        self.assertIn("l***@ex***.fr", html)

    def test_le_get_n_annule_rien(self):
        before = Booking.objects.values().get(pk=self.booking.pk)
        self.client.get(self.url)
        self.client.get(self.url, {"version": 1, "confirmer": "1"})
        self.assertEqual(Booking.objects.values().get(pk=self.booking.pk), before)
        self.assertFalse(BookingEvent.objects.filter(booking=self.booking, action="cancelled").exists())

    def test_sans_session(self):
        self.assertEqual(self.client_class().get(self.url).status_code, 403)

    def test_delai_depasse(self):
        self.settings_with(family_cutoff_hours=720)
        response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("délai" in text for text in messages_of(response)))

    def test_rendez_vous_deja_annule_renvoie_vers_la_page_d_etat(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        self.assertRedirects(self.client.get(self.url), reverse("personal:cancelled"))

    def test_rendez_vous_passe(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            starts_at=timeutils.now() - dt.timedelta(hours=2),
            ends_at=timeutils.now() - dt.timedelta(hours=1, minutes=30),
        )
        response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("passé" in text for text in messages_of(response)))


class CancelSubmitTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.url = reverse("personal:cancel")

    def test_annulation_reussie(self):
        response = self.client.post(self.url, {"version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:cancelled"))
        booking = self.booking_now()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(booking.cancelled_at)
        self.assertEqual(booking.version, 2)
        self.assertContains(response, "Votre rendez-vous est annulé")
        self.assertContains(response, 'href="%s"' % reverse("public:home"))
        self.assertContains(response, "Reprendre un rendez-vous")
        self.assertContains(response, "Léa Martin")
        self.assertEqual(response.content.decode().count("<h1"), 1)

    def test_historique_courriel_et_journal_de_securite(self):
        self.client.post(self.url, {"version": 1, "reference": self.booking.reference})
        event = BookingEvent.objects.get(booking=self.booking, action=BookingEvent.Action.CANCELLED)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.FAMILY)
        self.assertTrue(OutboundEmail.objects.filter(booking=self.booking, kind="family_cancelled").exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_cancel").exists())
        self.assertEqual(self.booking_now().cancellation_reason, "Annulé par la famille")

    def test_le_creneau_est_libere(self):
        self.client.post(self.url, {"version": 1, "reference": self.booking.reference})
        slots = availability.free_slots(self.teacher, timeutils.to_local(self.start).date())
        self.assertIn("14:00", [slot.start_label for slot in slots])

    def test_double_annulation(self):
        """Le second envoi (double clic, deuxième onglet) ne provoque pas d'erreur et n'annule rien de plus."""
        self.client.post(self.url, {"version": 1, "reference": self.booking.reference})
        second = self.client.post(self.url, {"version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(second, reverse("personal:cancelled"))
        self.assertContains(second, "Votre rendez-vous est annulé")
        self.assertEqual(BookingEvent.objects.filter(booking=self.booking, action="cancelled").count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(booking=self.booking, kind="family_cancelled").count(), 1)
        self.assertEqual(self.booking_now().version, 2)

    def test_version_perimee(self):
        update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=Actor.system(),
            changes={"instrument": "Alto"},
            allow_contacts=False,
        )
        response = self.client.post(self.url, {"version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("modifié entre-temps" in text for text in messages_of(response)))
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_delai_depasse(self):
        self.settings_with(family_cutoff_hours=720)
        response = self.client.post(self.url, {"version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)
        self.assertTrue(any("délai" in text for text in messages_of(response)))

    def test_delai_depasse_entre_l_affichage_et_la_confirmation(self):
        page = self.client.get(self.url)
        version = hidden_value(page, "version")
        self.settings_with(family_cutoff_hours=720)
        response = self.client.post(self.url, {"version": version, "reference": self.booking.reference}, follow=True)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)
        self.assertRedirects(response, reverse("personal:home"))

    def test_donnees_invalides(self):
        for data in ({"reference": self.booking.reference}, {"version": "abc", "reference": self.booking.reference}, {"version": "0", "reference": self.booking.reference},
                     {"version": "-1", "reference": self.booking.reference}):
            response = self.client.post(self.url, data, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED, data)
            self.assertTrue(messages_of(response))

    def test_ne_peut_annuler_que_son_propre_rendez_vous(self):
        other = make_booking(
            self.teacher, self.start.replace(hour=16), email="autre@example.fr", student_last_name="Autre"
        )
        self.client.post(self.url, {"version": 1, "reference": self.booking.reference, "booking_id": other.pk, "booking": other.pk, "id": other.pk})
        other.refresh_from_db()
        self.assertEqual(other.status, Booking.Status.CONFIRMED)
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)

    def test_sans_session(self):
        response = self.client_class().post(self.url, {"version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_limitation_du_nombre_de_modifications(self):
        from personal.views import CHANGE_LIMIT

        for _ in range(CHANGE_LIMIT):
            self.client.post(self.url, {"version": "abc", "reference": self.booking.reference})
        response = self.client.post(self.url, {"version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)


class CancelledPageTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()

    def test_page_vide_tant_que_rien_n_est_annule(self):
        self.assertRedirects(self.client.get(reverse("personal:cancelled")), reverse("personal:home"))

    def test_page_stable_apres_rechargement(self):
        self.client.post(reverse("personal:cancel"), {"version": 1, "reference": self.booking.reference})
        for _ in range(2):
            response = self.client.get(reverse("personal:cancelled"))
            self.assertContains(response, "Votre rendez-vous est annulé")
            self.assertContains(response, "l***@ex***.fr")
            self.assertNotContains(response, "lea.martin")

    def test_sans_session(self):
        self.assertEqual(self.client_class().get(reverse("personal:cancelled")).status_code, 403)

    def test_page_d_accueil_apres_annulation(self):
        self.client.post(reverse("personal:cancel"), {"version": 1, "reference": self.booking.reference})
        response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "Ce rendez-vous est annulé")
        self.assertContains(response, 'class="status-badge cancelled"')
        self.assertNotContains(response, reverse("personal:cancel"))
