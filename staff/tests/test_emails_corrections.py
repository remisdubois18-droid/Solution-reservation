"""E-mails à la famille : corrections de l'audit (espace agents et services).

- bugs-fonctionnels#6 : un lien personnel révoqué sans nouveau lien était recréé, et envoyé, au déplacement suivant
  par un agent ; la fiche affichait pourtant « Aucun lien personnel n'est actif ».
- bugs-fonctionnels#8 : une réservation confirmée par e-mail après le moment du rappel recevait aussitôt le rappel.
- bugs-fonctionnels#9 : annuler un rendez-vous déjà passé envoyait par défaut « choisissez un autre créneau » ; la page
  propose maintenant « Absent » et la case « Prévenir la famille » est décochée (l'annulation reste possible).
"""

import datetime as dt

from core import timeutils
from core.models import Booking, OutboundEmail, PersonalLink, SiteSettings
from core.services import booking as svc
from core.services import confirmation, tokens
from core.tests.factories import next_weekday
from notifications import services as notif
from staff.tests.helpers import ActionTestCase


def active_links(booking):
    return PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).count()


class RevokedLinkTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        site = SiteSettings.load()
        site.contact_phone = "04 70 00 00 00"
        site.save()
        self.b, _ = svc.create_booking(
            teacher_id=self.alice.pk,
            starts_at=next_weekday(1, 14, weeks_ahead=2),
            student=svc.StudentInput("Martin", "Léa", "famille@example.invalid", "Violon"),
            actor=svc.Actor.staff(self.manager),
        )
        svc.revoke_link(booking_id=self.b.pk, actor=svc.Actor.staff(self.manager), send_new=False)
        self.b.refresh_from_db()

    def move(self):
        return svc.move_booking(
            booking_id=self.b.pk,
            new_starts_at=self.b.starts_at + dt.timedelta(minutes=30),
            expected_version=None,
            actor=svc.Actor.staff(self.manager),
        )

    def test_le_deplacement_par_un_agent_ne_recree_pas_le_lien(self):
        self.move()
        self.assertEqual(active_links(self.b), 0)
        moved = OutboundEmail.objects.get(kind="family_moved")
        self.assertNotIn("/rendez-vous/", moved.body_text)
        self.assertIn("contactez le conservatoire au 04 70 00 00 00", moved.body_text)

    def test_l_annulation_ne_recree_pas_le_lien(self):
        svc.cancel_booking(booking_id=self.b.pk, expected_version=None, actor=svc.Actor.staff(self.manager))
        self.assertEqual(active_links(self.b), 0)

    def test_message_de_l_agent_apres_le_deplacement(self):
        self.login(self.manager)
        page = self.client.get(self.url("staff:booking_move", self.b.pk))
        self.assertEqual(page.status_code, 200)
        new_start = self.b.starts_at + dt.timedelta(minutes=30)
        response = self.post(
            "staff:booking_move", self.b, prof=self.alice.pk, creneau=timeutils.to_local(new_start).isoformat()
        )
        self.assertEqual(response.status_code, 302)
        text = " ".join(self.messages_of(response))
        self.assertIn("sans lien personnel", text)
        self.assertIn("Envoyer un nouveau lien", text)

    def test_envoyer_un_nouveau_lien_reste_possible(self):
        svc.revoke_link(booking_id=self.b.pk, actor=svc.Actor.staff(self.manager), send_new=True)
        self.assertEqual(active_links(self.b), 1)
        email = OutboundEmail.objects.get(kind="family_new_link")
        self.assertIn(tokens.active_token(self.b), email.body_text)

    def test_jamais_eu_de_lien_un_lien_est_cree(self):
        PersonalLink.objects.filter(booking=self.b).delete()
        self.move()
        self.assertEqual(active_links(self.b), 1)

    def test_reservation_en_attente_pas_de_demande_sans_lien(self):
        Booking.objects.filter(pk=self.b.pk).update(
            status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(hours=1)
        )
        OutboundEmail.objects.all().delete()
        self.move()
        self.assertEqual(active_links(self.b), 0)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_confirm_request").exists())
        self.assertFalse(confirmation.resend_request(booking_id=self.b.pk))
        self.assertEqual(active_links(self.b), 0)


class ReminderAfterLateConfirmationTests(ActionTestCase):
    def test_confirmee_apres_le_moment_du_rappel_pas_de_rappel(self):
        site = SiteSettings.load()
        site.reminder_hours = 24
        site.require_email_confirmation = True
        site.confirmation_minutes = 1440
        site.save()
        start = timeutils.now() + dt.timedelta(hours=25)
        booking = self.booking(starts_at=start)
        Booking.objects.filter(pk=booking.pk).update(
            status=Booking.Status.PENDING,
            confirm_by=start,
            created_at=timeutils.now() - dt.timedelta(minutes=5),
        )
        confirmation.confirm(booking_id=booking.pk, now=timeutils.now() + dt.timedelta(hours=2))
        report = notif.queue_reminders(now=timeutils.now() + dt.timedelta(hours=2, minutes=1))
        self.assertEqual(report.queued, 0)
        self.assertEqual(report.too_late, 1)

    def test_confirmee_bien_avant_le_moment_du_rappel_rappel_envoye(self):
        site = SiteSettings.load()
        site.reminder_hours = 24
        site.save()
        start = timeutils.now() + dt.timedelta(hours=30)
        booking = self.booking(starts_at=start)
        Booking.objects.filter(pk=booking.pk).update(
            status=Booking.Status.PENDING,
            confirm_by=start,
            created_at=timeutils.now() - dt.timedelta(hours=1),
        )
        confirmation.confirm(booking_id=booking.pk, now=timeutils.now())
        report = notif.queue_reminders(now=timeutils.now() + dt.timedelta(hours=7))
        self.assertEqual(report.queued, 1)


class PastCancelTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.manager)
        self.past = self.past_booking()

    def test_case_prevenir_decochee_et_absent_propose(self):
        response = self.client.get(self.url("staff:booking_cancel", self.past.pk))
        html = self.html(response)
        self.assertNotRegex(html, r'name="prevenir"[^>]*\bchecked\b')
        self.assertIn("indiquez plutôt «&nbsp;Absent&nbsp;»", html)
        self.assertIn(self.url("staff:booking_attendance", self.past.pk), html)
        self.assertEqual(html.count('id="id_version"'), 1)

    def test_bouton_absent(self):
        response = self.post("staff:booking_attendance", self.past, statut="absent")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.past).status, Booking.Status.ABSENT)

    def test_annulation_sans_prevenir_par_defaut(self):
        response = self.post("staff:booking_cancel", self.past, motif="Professeur absent")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.past).status, Booking.Status.CANCELLED)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_cancelled").exists())

    def test_l_agent_peut_encore_choisir_de_prevenir(self):
        self.post("staff:booking_cancel", self.past, motif="Professeur absent", prevenir="on")
        self.assertTrue(OutboundEmail.objects.filter(kind="family_cancelled").exists())

    def test_rendez_vous_a_venir_case_toujours_cochee(self):
        future = self.future_booking()
        html = self.html(self.client.get(self.url("staff:booking_cancel", future.pk)))
        self.assertRegex(html, r'name="prevenir"[^>]*\bchecked\b')
        self.assertNotIn("indiquez plutôt", html)
