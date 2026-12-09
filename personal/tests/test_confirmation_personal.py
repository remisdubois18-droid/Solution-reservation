"""Confirmation par e-mail, côté lien personnel : « Confirmer ma réservation », délai dépassé, annulation.

Le lien reçu dans la demande de confirmation est le lien personnel habituel : l'ouvrir (GET) ne confirme rien,
seul le bouton (POST protégé par le jeton CSRF) confirme, une seule fois et avant l'échéance.
"""

import datetime as dt
from unittest import mock

from django.test import Client
from django.urls import reverse

from core import timeutils
from core.models import Booking, OutboundEmail, SecurityEvent
from core.services import confirmation, tokens
from core.services.booking import Actor, cancel_booking
from core.tests.factories import make_booking, make_user
from personal import views as personal_views
from personal.tests.helpers import PersonalTestCase, messages_of


class UnconfirmedTestCase(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.now = timeutils.now()
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.PENDING, confirm_by=self.now + dt.timedelta(minutes=30), source="public"
        )
        self.booking.refresh_from_db()

    def at(self, moment):
        return mock.patch.object(timeutils, "now", return_value=moment)


class PendingPageTests(UnconfirmedTestCase):
    def test_ouvrir_le_lien_ne_confirme_rien(self):
        response = self.open_link()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Confirmer ma réservation")
        self.assertContains(response, f'action="{reverse("personal:confirm")}"')
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertEqual(self.booking_now().status, Booking.Status.PENDING)
        # Pas de déplacement tant que la réservation n'est pas confirmée ; l'annulation est possible (audit
        # ux-familles#8), en deux temps comme pour un rendez-vous confirmé.
        self.assertNotContains(response, reverse("personal:move"))
        self.assertContains(response, f'href="{reverse("personal:cancel")}?ref={self.booking.reference}"')
        self.assertContains(response, "Annuler cette réservation")

    def test_pas_de_style_ni_de_script_en_ligne(self):
        html = self.open_link().content.decode()
        self.assertNotIn(' style="', html)
        self.assertNotIn("<script>", html)
        self.assertIn("<h1>Confirmer ma réservation</h1>", html)

    def test_confirmation(self):
        self.login_as_family()
        response = self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        booking = self.booking_now()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertIn("Votre réservation est confirmée", " ".join(messages_of(response)))
        # Page « Mon rendez-vous » habituelle, avec ses actions, et le même lien.
        self.assertContains(response, reverse("personal:move"))
        self.assertEqual(tokens.active_token(booking), self.token)
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_confirm").exists())

    def test_double_clic(self):
        self.login_as_family()
        self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference})
        response = self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}, follow=True)
        self.assertIn("Votre réservation est déjà confirmée.", messages_of(response))
        self.assertEqual(OutboundEmail.objects.filter(kind="family_confirmation").count(), 1)

    def test_get_ne_confirme_pas(self):
        self.login_as_family()
        self.assertEqual(self.client.get(reverse("personal:confirm")).status_code, 405)
        self.assertEqual(self.booking_now().status, Booking.Status.PENDING)

    def test_controle_csrf(self):
        strict = Client(enforce_csrf_checks=True)
        self.login_as_family(strict)
        self.assertEqual(strict.post(reverse("personal:confirm"), {"reference": self.booking.reference}).status_code, 403)
        self.assertEqual(self.booking_now().status, Booking.Status.PENDING)

    def test_sans_session(self):
        self.assertEqual(self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}).status_code, 403)
        self.assertEqual(self.booking_now().status, Booking.Status.PENDING)

    def test_lien_revoque_par_un_agent(self):
        self.login_as_family()
        tokens.revoke_links(self.booking)
        self.assertEqual(self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}).status_code, 404)
        self.assertEqual(self.booking_now().status, Booking.Status.PENDING)

    def test_limitation_de_debit(self):
        self.login_as_family()
        with mock.patch.object(personal_views, "CHANGE_LIMIT", 0):
            with mock.patch("personal.views_confirmation.CHANGE_LIMIT", 0):
                response = self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.booking_now().status, Booking.Status.PENDING)

    def test_deplacer_renvoie_a_la_confirmation_annuler_est_possible(self):
        self.login_as_family()
        response = self.client.get(reverse("personal:move"), follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertContains(response, "Confirmer ma réservation")
        page = self.client.get(reverse("personal:cancel"))
        self.assertContains(page, "<h1>Annuler ma réservation</h1>", html=True)
        response = self.client.post(
            reverse("personal:cancel"), {"motif": "empechement", "version": self.booking.version, "reference": self.booking.reference},
            follow=True,
        )
        self.assertRedirects(response, reverse("personal:cancelled"))
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)
        self.assertContains(response, "Votre rendez-vous est annulé")
        # Aucun e-mail : l'adresse n'a jamais été vérifiée et le professeur n'a jamais été prévenu.
        self.assertNotContains(response, "Une confirmation est envoyée")
        # Rouvrir le lien mène à la même page (et non à « annulée par le conservatoire »).
        self.assertRedirects(self.client.get(reverse("personal:home")), reverse("personal:cancelled"))


class ExpiredPageTests(UnconfirmedTestCase):
    def test_confirmation_apres_l_echeance(self):
        self.login_as_family()
        with self.at(self.booking.confirm_by):
            response = self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}, follow=True)
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)
        self.assertContains(response, "Le délai pour confirmer cette réservation est dépassé")
        self.assertNotContains(response, f'action="{reverse("personal:confirm")}"')

    def test_ouverture_apres_l_echeance_libere_le_creneau_et_propose_de_reserver(self):
        with self.at(self.booking.confirm_by + dt.timedelta(minutes=1)):
            response = self.open_link()
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)
        self.assertContains(response, "Réservation non confirmée")
        self.assertContains(response, "Réserver de nouveau ce créneau")
        # Un clic suffit (formulaire POST), sans rien ressaisir (audit ux-familles#7).
        self.assertContains(response, f'action="{reverse("personal:rebook")}"')

    def test_creneau_repris_par_une_autre_famille(self):
        confirmation.expire_overdue(now=self.booking.confirm_by)
        make_booking(self.teacher, self.start, email="autre@example.invalid")
        response = self.open_link()
        self.assertContains(response, "Ce créneau n'est plus disponible")
        self.assertNotContains(response, "Réserver de nouveau ce créneau")
        self.assertContains(response, "Choisir un créneau")

    def test_la_page_annule_ne_concerne_pas_une_reservation_expiree(self):
        confirmation.expire_overdue(now=self.booking.confirm_by)
        self.login_as_family()
        response = self.client.get(reverse("personal:cancelled"))
        self.assertRedirects(response, reverse("personal:home"), fetch_redirect_response=False)

    def test_annulee_par_le_conservatoire_avant_confirmation(self):
        cancel_booking(booking_id=self.booking.pk, expected_version=None, actor=Actor.staff(make_user("manager")))
        response = self.open_link()
        self.assertContains(response, "annulée par le conservatoire avant d'avoir été confirmée")
        self.assertNotContains(response, "Confirmer ma réservation</button>")

    def test_confirmee_puis_annulee_le_second_onglet_ne_dit_pas_deja_confirmee(self):
        # Revue E×F×G : la famille confirme, le conservatoire annule, puis la famille renvoie le formulaire resté
        # ouvert dans un second onglet. Elle lisait « Votre réservation est déjà confirmée. » au-dessus d'une page
        # qui annonce l'annulation.
        self.login_as_family()
        self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}, follow=True)  # message de réussite affiché (et consommé)
        cancel_booking(booking_id=self.booking.pk, expected_version=None, actor=Actor.staff(make_user("manager")))
        response = self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertEqual(messages_of(response), [])
        self.assertContains(response, "Ce rendez-vous est annulé.")
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)
        self.assertEqual(confirmation.outcome_of(self.booking_now()), confirmation.CANCELLED)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_confirmation").count(), 1)
