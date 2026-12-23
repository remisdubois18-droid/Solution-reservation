"""Lien personnel : corrections de l'audit (deux liens ouverts, réservation en attente, délai dépassé, calendrier).

- complement-securite#1 : deux liens personnels ouverts dans le même navigateur ; la page d'un enfant annulait,
  déplaçait ou confirmait le rendez-vous de l'autre.
- ux-familles#7 : délai de confirmation dépassé, « Réserver de nouveau ce créneau » en un clic, sans ressaisie.
- ux-familles#8 : une réservation en attente s'annule sans la confirmer d'abord.
- ux-familles#9 : « Confirmer ma réservation » visible dès l'ouverture du lien (avant le récapitulatif).
- ux-familles#12 : même calendrier que la réservation (« – » et aucun lien pour un jour sans créneau).
"""

import datetime as dt
import logging
from unittest import mock

from django.urls import reverse

from core import timeutils
from core.models import BlockedEmail, Booking, BookingEvent, OutboundEmail, PersonalLink, SecurityEvent, SiteSettings
from core.services import availability, confirmation, tokens
from core.services.booking import Actor, cancel_booking, update_booking
from core.tests.factories import make_booking, make_user, next_weekday
from personal.tests.helpers import PersonalTestCase, hidden_value, messages_of


class TwoLinksTests(PersonalTestCase):
    """Le parent ouvre le lien de Léa (onglet 1), puis celui de Hugo (onglet 2), puis revient à l'onglet 1."""

    def setUp(self):
        super().setUp()
        self.other = make_booking(
            self.teacher,
            next_weekday(1, hour=16, weeks_ahead=2),
            student_first_name="Hugo",
            student_last_name="Martin",
            email="lea.martin@example.fr",
        )
        self.other_token = tokens.issue_link(self.other)
        self.login_as_family()  # onglet 1 : Léa

    def open_second_link(self):
        self.client.get(reverse("personal:open", kwargs={"token": self.other_token}))  # onglet 2 : Hugo

    def assertUntouched(self, *bookings):
        for booking in bookings:
            before = (booking.status, booking.starts_at, booking.version)
            booking.refresh_from_db()
            self.assertEqual((booking.status, booking.starts_at, booking.version), before)

    def test_annulation_depuis_l_onglet_du_premier_enfant(self):
        page = self.client.get(reverse("personal:cancel"))  # page « Annuler » de Léa
        self.assertEqual(hidden_value(page, "reference"), self.booking.reference)
        self.open_second_link()
        response = self.client.post(
            reverse("personal:cancel"),
            {"motif": "empechement", "version": hidden_value(page, "version"), "reference": hidden_value(page, "reference")},
        )
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "Un autre rendez-vous est ouvert", status_code=409)
        self.assertContains(response, "Rien n'a été modifié", status_code=409)
        self.assertContains(response, self.booking.reference, status_code=409)
        self.assertUntouched(self.booking, self.other)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_cancelled").exists())

    def test_annulation_meme_si_l_autre_est_deja_annule(self):
        """Le contrôle passe AVANT ceux de l'état : l'onglet 1 n'affiche jamais la page « annulé » de l'autre."""
        page = self.client.get(reverse("personal:cancel"))
        Booking.objects.filter(pk=self.other.pk).update(status=Booking.Status.CANCELLED)
        self.open_second_link()
        response = self.client.post(
            reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": hidden_value(page, "reference")}
        )
        self.assertEqual(response.status_code, 409)

    def test_deplacement_depuis_l_onglet_du_premier_enfant(self):
        slot = timeutils.aware(timeutils.to_local(self.start).date(), dt.time(15, 0)).isoformat()
        page = self.client.get(reverse("personal:move_confirm"), {"creneau": slot})
        self.open_second_link()
        response = self.client.post(
            reverse("personal:move_confirm"),
            {"creneau": slot, "version": hidden_value(page, "version"), "reference": hidden_value(page, "reference")},
        )
        self.assertEqual(response.status_code, 409)
        self.assertUntouched(self.booking, self.other)

    def test_liens_de_l_onglet_du_premier_enfant(self):
        """Un onglet resté sur « Mon rendez-vous » ou sur la liste des créneaux ne mène pas à l'autre enfant."""
        home = self.client.get(reverse("personal:home"))
        move_href = f'{reverse("personal:move")}?ref={self.booking.reference}'
        self.assertContains(home, f'href="{move_href}"')
        slot = timeutils.aware(timeutils.to_local(self.start).date(), dt.time(15, 0)).isoformat()
        self.open_second_link()
        for url, params in (
            (reverse("personal:move"), {"ref": self.booking.reference}),
            (reverse("personal:cancel"), {"ref": self.booking.reference}),
            (reverse("personal:move_confirm"), {"creneau": slot, "ref": self.booking.reference}),
        ):
            with self.subTest(url=url):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, 409)
                # Aucune page d'action de l'autre enfant : seulement l'explication et le lien vers son rendez-vous.
                self.assertContains(response, self.booking.reference, status_code=409)
                self.assertNotContains(response, 'name="reference"', status_code=409)
                self.assertNotContains(response, "Oui, annuler", status_code=409)
                self.assertNotContains(response, "Confirmer le déplacement", status_code=409)

    def test_confirmation_depuis_l_onglet_du_premier_enfant(self):
        deadline = timeutils.now() + dt.timedelta(minutes=30)
        Booking.objects.filter(pk__in=[self.booking.pk, self.other.pk]).update(
            status=Booking.Status.PENDING, confirm_by=deadline, source="public"
        )
        page = self.client.get(reverse("personal:home"))
        self.assertEqual(hidden_value(page, "reference"), self.booking.reference)
        self.open_second_link()
        response = self.client.post(reverse("personal:confirm"), {"reference": hidden_value(page, "reference")})
        self.assertEqual(response.status_code, 409)
        self.booking.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual((self.booking.status, self.other.status), (Booking.Status.PENDING, Booking.Status.PENDING))

    def test_la_page_du_lien_ouvert_en_dernier_fonctionne(self):
        self.open_second_link()
        page = self.client.get(reverse("personal:cancel"))
        self.assertEqual(hidden_value(page, "reference"), self.other.reference)
        response = self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.other.reference})
        self.assertRedirects(response, reverse("personal:cancelled"))
        self.other.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual((self.other.status, self.booking.status), (Booking.Status.CANCELLED, Booking.Status.CONFIRMED))

    def test_formulaire_sans_reference_refuse(self):
        response = self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1})
        self.assertContains(response, "Cette page n'est plus à jour", status_code=409)
        self.assertUntouched(self.booking)


class PendingBookingTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(minutes=30), source="public"
        )
        self.booking.refresh_from_db()
        self.login_as_family()

    def test_le_bouton_confirmer_vient_avant_le_recapitulatif(self):
        html = self.client.get(reverse("personal:home")).content.decode()
        self.assertLess(html.index("Confirmer ma réservation</button>"), html.index('<dl class="summary-list">'))

    def test_annuler_une_reservation_en_attente(self):
        page = self.client.get(reverse("personal:home"))
        self.assertContains(page, "Annuler cette réservation")
        cancel_page = self.client.get(reverse("personal:cancel"), {"ref": self.booking.reference})
        self.assertContains(cancel_page, "Oui, annuler la réservation")
        response = self.client.post(
            reverse("personal:cancel"), {"motif": "empechement", "version": self.booking.version, "reference": self.booking.reference},
            follow=True,
        )
        self.assertRedirects(response, reverse("personal:cancelled"))
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        # Le créneau est libre tout de suite, et personne n'est prévenu (adresse jamais vérifiée).
        self.assertIsNotNone(availability.find_slot(self.teacher, self.start))
        self.assertFalse(OutboundEmail.objects.filter(kind__in=["family_cancelled", "teacher_event"]).exists())

    def test_message_quand_la_modification_est_refusee(self):
        response = self.client.get(reverse("personal:move"), follow=True)
        self.assertIn("confirmez-la ou annulez-la depuis cette page", " ".join(messages_of(response)))


class RebookTests(PersonalTestCase):
    """Délai de confirmation dépassé : « Réserver de nouveau ce créneau » recrée la réservation, confirmée."""

    def setUp(self):
        super().setUp()
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        deadline = timeutils.now() - dt.timedelta(minutes=1)
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.PENDING, confirm_by=deadline, source="public"
        )
        confirmation.expire_overdue()
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.login_as_family()

    def rebook(self):
        return self.client.post(reverse("personal:rebook"), {"reference": self.booking.reference}, follow=True)

    def test_un_clic_sans_ressaisie(self):
        page = self.client.get(reverse("personal:home"))
        self.assertContains(page, "Réserver de nouveau ce créneau")
        self.assertContains(page, "sans rien ressaisir")
        response = self.rebook()
        self.assertRedirects(response, reverse("personal:home"))
        new = Booking.objects.exclude(pk=self.booking.pk).get()
        self.assertEqual(new.status, Booking.Status.CONFIRMED)
        self.assertEqual(
            (new.student_last_name, new.student_first_name, new.email, new.phone, new.instrument),
            ("Martin", "Léa", "lea.martin@example.fr", "0612345678", "Violon"),
        )
        self.assertEqual(new.class_name, "")  # la classe n'est plus demandée : elle n'est pas recopiée
        self.assertEqual(new.starts_at, self.start)
        self.assertIsNone(new.confirm_by)
        # La page montre maintenant la nouvelle réservation, confirmée ; l'e-mail porte son nouveau lien.
        self.assertContains(response, "Votre rendez-vous est réservé et confirmé")
        self.assertContains(response, new.reference)
        self.assertContains(response, "Confirmé")
        link = PersonalLink.objects.get(booking=new, revoked_at__isnull=True)
        self.assertEqual(self.client.session["personal_link_id"], link.pk)
        email = OutboundEmail.objects.get(kind="family_confirmation", booking=new)
        self.assertIn(tokens.link_url(tokens.current_token(new)), email.body_text)

    def test_journal_du_systeme_sans_numero_de_rendez_vous(self):
        """Ni le nouveau rendez-vous ni l'ancien ne sont recopiés avec l'adresse IP dans le journal du système ; le
        journal de sécurité en base garde les deux (extrait remis à la famille)."""
        with self.assertLogs("resco.security", logging.INFO) as logs:
            self.rebook()
        new = Booking.objects.exclude(pk=self.booking.pk).get()
        lines = [line for line in logs.output if "personal_rebook" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("user=None ip=", lines[0])
        self.assertNotIn("'booking'", lines[0])
        self.assertNotIn("'previous'", lines[0])
        event = SecurityEvent.objects.get(kind="personal_rebook")
        self.assertEqual(event.detail, {"booking": new.pk, "previous": self.booking.pk})

    def test_double_clic(self):
        self.rebook()
        self.client.get(reverse("personal:open", kwargs={"token": self.token}))  # retour à l'onglet de l'ancien lien
        self.rebook()
        self.assertEqual(Booking.objects.exclude(pk=self.booking.pk).count(), 1)

    def test_creneau_repris_entre_temps(self):
        make_booking(self.teacher, self.start, email="autre@example.fr")
        response = self.rebook()
        self.assertIn("Ce créneau n'est plus disponible", " ".join(messages_of(response)))
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 1)

    def test_adresse_bloquee_message_neutre(self):
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.DOMAIN, value="example.fr")
        response = self.rebook()
        text = " ".join(messages_of(response))
        self.assertIn("Contactez le conservatoire", text)
        self.assertNotIn("bloqu", text)
        self.assertFalse(Booking.objects.exclude(pk=self.booking.pk).exists())

    def test_reservation_qui_n_a_pas_expire_refusee(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CONFIRMED)
        BookingEvent.objects.filter(booking=self.booking).delete()
        self.rebook()
        self.assertEqual(Booking.objects.count(), 1)

    def test_get_ne_reserve_rien(self):
        self.assertEqual(self.client.get(reverse("personal:rebook")).status_code, 405)
        self.assertEqual(Booking.objects.count(), 1)

    def test_ancien_lien_annonce_la_reservation_refaite(self):
        """Relecture : l'ancien e-mail rouvert disait « Ce créneau n'est plus disponible » (la famille l'occupait)."""
        self.rebook()
        new = Booking.objects.exclude(pk=self.booking.pk).get()
        page = self.open_link()
        self.assertContains(page, "Vous avez déjà réservé de nouveau")
        self.assertContains(page, new.reference)
        self.assertNotContains(page, "Ce créneau n'est plus disponible")
        self.assertNotContains(page, "Réserver de nouveau ce créneau")
        self.assertNotContains(page, "Choisir un autre créneau")
        self.assertContains(page, "Voir ce rendez-vous")
        response = self.rebook()  # bouton « Voir ce rendez-vous »
        shown = " ".join(messages_of(response))
        self.assertIn(f"Vous avez déjà réservé de nouveau (référence {new.reference})", shown)
        self.assertNotIn("réservé et confirmé", shown)
        self.assertContains(response, new.reference)
        self.assertEqual(Booking.objects.exclude(pk=self.booking.pk).count(), 1)

    def test_reservation_refaite_puis_annulee(self):
        """Relecture : le second clic annonçait « réservé et confirmé » en renvoyant la réservation annulée."""
        self.rebook()
        new = Booking.objects.exclude(pk=self.booking.pk).get()
        cancel_booking(booking_id=new.pk, expected_version=new.version, actor=Actor.family())
        page = self.open_link()
        self.assertContains(page, "puis cette réservation a été annulée")
        self.assertContains(page, "Réserver de nouveau ce créneau")
        response = self.rebook()
        third = Booking.objects.exclude(pk__in=[self.booking.pk, new.pk]).get()
        self.assertEqual((third.status, third.starts_at), (Booking.Status.CONFIRMED, self.start))
        self.assertIn("Votre rendez-vous est réservé et confirmé", " ".join(messages_of(response)))
        self.assertContains(response, third.reference)
        self.assertTrue(OutboundEmail.objects.filter(kind="family_confirmation", booking=third).exists())
        self.assertEqual(
            Booking.objects.filter(starts_at=self.start, status__in=Booking.UPCOMING_STATUSES).count(), 1
        )
        # Un double clic ne crée rien de plus.
        self.rebook()
        self.assertEqual(Booking.objects.count(), 3)

    def test_adresse_changee_par_le_conservatoire(self):
        """L'ancien lien ne mène pas à la réservation refaite si le conservatoire en a changé l'adresse."""
        self.rebook()
        new = Booking.objects.exclude(pk=self.booking.pk).get()
        update_booking(
            booking_id=new.pk, expected_version=new.version, actor=Actor.staff(make_user("manager")),
            changes={"email": "autre.parent@example.fr"}, allow_contacts=True,
        )
        page = self.open_link()
        self.assertContains(page, "Vous avez déjà réservé de nouveau")
        self.assertNotContains(page, "Voir ce rendez-vous")
        old_link = self.client.session["personal_link_id"]
        response = self.rebook()
        self.assertIn("utilisez le lien reçu dans son e-mail de confirmation", " ".join(messages_of(response)))
        self.assertEqual(self.client.session["personal_link_id"], old_link)
        self.assertNotContains(response, "autre.parent")


class MoveCalendarTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()

    def test_jour_sans_creneau_ni_lien_ni_zero(self):
        response = self.client.get(reverse("personal:move"))
        days = {day["date"]: day for day in response.context["days"]}
        thursday = timeutils.to_local(self.start).date() + dt.timedelta(days=2)
        self.assertEqual(days[thursday]["count"], 0)
        self.assertEqual(days[thursday]["url"], "")
        html = response.content.decode()
        self.assertNotIn('<span class="day-count" aria-hidden="true">0</span>', html)
        self.assertIn('<span class="day-count" aria-hidden="true">&ndash;</span>', html)
        self.assertIn("<span>Semaine précédente</span>", html)
        self.assertIn("Cette semaine", html)

    def test_statut_confirme_pour_la_famille(self):
        with mock.patch.object(timeutils, "now", return_value=timeutils.now()):
            response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "Confirmé")
        self.assertNotContains(response, "À venir")
