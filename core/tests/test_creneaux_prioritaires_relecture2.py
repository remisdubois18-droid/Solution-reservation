"""Créneaux prioritaires : corrections après la deuxième relecture (services).

- Un agent qui déplace une réservation EN ATTENTE de confirmation vers un créneau « Déjà réservé » ne retire jamais
  sa place à la famille « Non » (la réservation déplacée peut encore expirer, et un remplacement est définitif) :
  PendingCannotReplace, rien n'est modifié.
- Dates limites : celles qui s'appliquent vraiment (ouverture prioritaire qui contient le rendez-vous, ouvertures qui
  se chevauchent comprises), avant et après l'ajout, la modification ou la suppression d'une ouverture.
- L'e-mail « réponse passée à « Non » » encore en file, remplacé par un e-mail de nouvelle date limite : celui-ci le
  dit aussi.
- Une demande prioritaire annulée (expirée, ou annulée par la famille ou un agent) le garde dans son historique :
  priority.was_claim.
"""

import datetime as dt

from django.test import TestCase

from core.models import AvailabilityException, Booking, BookingEvent, OutboundEmail, SiteSettings
from core.services import confirmation, priority
from core.services.booking import (
    Actor,
    PendingCannotReplace,
    ReplacementRefused,
    cancel_booking,
    current_deadlines,
    move_booking,
    notify_postponed_deadlines,
    update_booking,
)
from core.tests.factories import make_user
from core.tests.test_creneaux_prioritaires import NON, OUI, PriorityBase, make_opening
from notifications.services import send_pending_emails, skip_reason


def require_confirmation(on=True):
    site = SiteSettings.load()
    site.require_email_confirmation = on
    site.save()


class PendingMoveTests(PriorityBase, TestCase):
    """Déplacement par un agent d'une réservation en attente de confirmation (point 6d)."""

    def setUp(self):
        super().setUp()
        self.agent = Actor.staff(make_user("manager"))
        # Rendez-vous « Non » confirmé sur le premier créneau prioritaire.
        self.no = self.book(NON, "no")
        # Réservation en ligne en attente de confirmation, sur un autre créneau de l'ouverture.
        require_confirmation()
        self.pending = self.book(OUI, "yes", starts_at=self.start + dt.timedelta(minutes=60))
        self.assertEqual(self.pending.status, Booking.Status.PENDING)

    def move(self, booking, starts_at, answer="yes", actor=None):
        booking.refresh_from_db()
        return move_booking(
            booking_id=booking.pk,
            new_starts_at=starts_at,
            expected_version=booking.version,
            actor=actor or self.agent,
            now=self.now,
            priority_answer=answer,
        )

    def test_reservation_en_attente_ne_remplace_personne(self):
        emails_before = OutboundEmail.objects.count()
        with self.assertRaises(PendingCannotReplace) as caught:
            self.move(self.pending, self.start)
        self.assertIn("pas encore confirmée par la famille", caught.exception.message)
        self.assertIn("Attendez sa confirmation ou choisissez un créneau libre", caught.exception.message)
        # Sous-classe de ReplacementRefused (et donc de SlotUnavailable) : un appelant qui ne la distingue pas
        # propose d'autres créneaux.
        self.assertIsInstance(caught.exception, ReplacementRefused)
        self.no.refresh_from_db()
        self.pending.refresh_from_db()
        self.assertEqual(self.no.status, Booking.Status.CONFIRMED)
        self.assertIsNone(self.no.replaced_by_id)
        self.assertEqual(self.pending.starts_at, self.start + dt.timedelta(minutes=60))
        self.assertEqual(self.pending.status, Booking.Status.PENDING)
        self.assertEqual(OutboundEmail.objects.count(), emails_before)
        self.assertFalse(OutboundEmail.objects.filter(booking=self.no, kind="family_replaced").exists())

    def test_reservation_confirmee_remplace_toujours(self):
        confirmation.confirm(booking_id=self.pending.pk, now=self.now)
        moved = self.move(self.pending, self.start)
        self.no.refresh_from_db()
        self.assertEqual(moved.starts_at, self.start)
        self.assertEqual(self.no.status, Booking.Status.CANCELLED)
        self.assertEqual(self.no.replaced_by_id, moved.pk)

    def test_reservation_en_attente_vers_un_creneau_libre(self):
        moved = self.move(self.pending, self.start + dt.timedelta(minutes=30))
        self.assertEqual(moved.starts_at, self.start + dt.timedelta(minutes=30))
        self.assertEqual(moved.status, Booking.Status.PENDING)

    def test_creneau_libere_entre_temps(self):
        # La famille « Non » a annulé entre-temps : le créneau est simplement libre, le déplacement passe.
        self.no.refresh_from_db()
        cancel_booking(booking_id=self.no.pk, expected_version=self.no.version, actor=Actor.family(), now=self.now)
        moved = self.move(self.pending, self.start)
        self.assertEqual(moved.starts_at, self.start)
        self.assertEqual(moved.status, Booking.Status.PENDING)

    def test_non_toujours_refuse_avec_le_message_habituel(self):
        with self.assertRaises(ReplacementRefused) as caught:
            self.move(self.pending, self.start, answer="no")
        self.assertNotIsInstance(caught.exception, PendingCannotReplace)


class CurrentDeadlinesTests(PriorityBase, TestCase):
    """Date limite qui s'applique vraiment : celle de l'ouverture qui contient le rendez-vous (opening_at)."""

    def test_ouverture_seule(self):
        booking = self.book(NON, "no")
        deadlines = current_deadlines(self.teacher.pk, [(self.opening.starts_at, self.opening.ends_at)], self.now)
        self.assertEqual(deadlines, {booking.pk: self.start - dt.timedelta(hours=48)})

    def test_oui_ordinaire_et_hors_plage_ignores(self):
        self.book(OUI, "yes")
        later = self.book(NON, "no", starts_at=self.start + dt.timedelta(minutes=30))
        deadlines = current_deadlines(self.teacher.pk, [(self.start, self.start + dt.timedelta(minutes=30))], self.now)
        self.assertEqual(deadlines, {})
        both = current_deadlines(
            self.teacher.pk,
            [(self.start, self.start + dt.timedelta(minutes=30)), (later.starts_at, later.ends_at)],
            self.now,
        )
        self.assertEqual(list(both), [later.pk])
        self.assertEqual(current_deadlines(self.teacher.pk, [], self.now), {})

    def test_ouvertures_qui_se_chevauchent(self):
        booking = self.book(NON, "no", starts_at=self.start + dt.timedelta(minutes=60))
        # Une deuxième ouverture prioritaire commence plus tard : la première (début le plus tôt) s'applique.
        other = make_opening(self.teacher, self.start + dt.timedelta(minutes=30), self.start + dt.timedelta(hours=3),
                             hours=12)
        ranges = [(other.starts_at, other.ends_at)]
        self.assertEqual(current_deadlines(self.teacher.pk, ranges, self.now)[booking.pk],
                         booking.starts_at - dt.timedelta(hours=48))
        self.assertEqual(priority.priority_of(booking, self.now).deadline, booking.starts_at - dt.timedelta(hours=48))
        # La première supprimée : c'est la règle de la deuxième.
        self.opening.delete()
        self.assertEqual(current_deadlines(self.teacher.pk, ranges, self.now)[booking.pk],
                         booking.starts_at - dt.timedelta(hours=12))

    def test_date_limite_passee_ou_pas_de_remplacement(self):
        booking = self.book(NON, "no")
        ranges = [(self.opening.starts_at, self.opening.ends_at)]
        later = self.start - dt.timedelta(hours=47)
        self.assertEqual(current_deadlines(self.teacher.pk, ranges, later), {})
        self.opening.replace_hours = None
        self.opening.save()
        self.assertEqual(current_deadlines(self.teacher.pk, ranges, self.now), {})
        self.assertTrue(booking.pk)


class AnswerChangedCarriedTests(PriorityBase, TestCase):
    """Réponse passée à « Non » par un agent, puis date limite repoussée avant le passage de l'envoi."""

    def setUp(self):
        super().setUp()
        self.booking = self.book(OUI, "yes")
        self.ranges = [(self.opening.starts_at, self.opening.ends_at)]

    def set_answer(self, answer):
        self.booking.refresh_from_db()
        update_booking(
            booking_id=self.booking.pk,
            expected_version=self.booking.version,
            actor=Actor.staff(make_user("manager")),
            changes={"priority_answer": answer},
            allow_contacts=False,
        )

    def postpone(self, hours):
        before = current_deadlines(self.teacher.pk, self.ranges, self.now)
        self.opening.replace_hours = hours
        self.opening.save()
        return notify_postponed_deadlines(before, current_deadlines(self.teacher.pk, self.ranges, self.now))

    def deadline_emails(self):
        return OutboundEmail.objects.filter(booking=self.booking, kind="family_priority_deadline").order_by("pk")

    def test_nouvel_email_reprend_la_reponse_changee(self):
        self.set_answer("no")
        answer_email = self.deadline_emails().get()
        self.assertEqual(self.postpone(24), 1)
        answer_email.refresh_from_db()
        newest = self.deadline_emails().last()
        self.assertNotEqual(newest.pk, answer_email.pk)
        # L'e-mail de la réponse est retenu (remplacé) ; le nouveau dit les deux choses.
        self.assertEqual(answer_email.status, OutboundEmail.Status.CANCELLED)
        self.assertIn("un élève prioritaire peut prendre cette place", newest.subject)
        self.assertIn("la réponse à la question posée est maintenant « Non »", newest.body_text)
        self.assertIn(
            "Si cette réponse est inexacte, pour la faire corriger, adressez-vous directement au conservatoire.",
            newest.body_text,
        )
        deadline = priority.deadline_text(self.start - dt.timedelta(hours=24))
        self.assertIn(f"jusqu'au {deadline}", newest.body_text)
        self.assertNotIn("La date limite a changé", newest.body_text)
        self.assertTrue(newest.dedupe_key.startswith(f"family_priority_deadline:{self.booking.pk}:answer:"))
        # À l'envoi, c'est bien lui qui part.
        self.assertIsNone(skip_reason(newest, self.now))
        send_pending_emails()
        newest.refresh_from_db()
        self.assertEqual(newest.status, OutboundEmail.Status.SENT)

    def test_deux_reports_successifs_le_disent_toujours(self):
        self.set_answer("no")
        self.postpone(36)
        self.postpone(24)
        newest = self.deadline_emails().last()
        self.assertIn("maintenant « Non »", newest.body_text)
        self.assertEqual(self.deadline_emails().exclude(status=OutboundEmail.Status.CANCELLED).count(), 1)

    def test_reponse_deja_annoncee_email_ordinaire(self):
        self.set_answer("no")
        send_pending_emails()
        self.assertEqual(self.deadline_emails().get().status, OutboundEmail.Status.SENT)
        self.postpone(24)
        newest = self.deadline_emails().last()
        self.assertIn("nouvelle date limite", newest.subject)
        self.assertIn("La date limite a changé", newest.body_text)
        self.assertNotIn("maintenant « Non »", newest.body_text)

    def test_reponse_non_des_la_reservation_email_ordinaire(self):
        booking = self.book(NON, "no", starts_at=self.start + dt.timedelta(minutes=30))
        self.postpone(24)
        email = OutboundEmail.objects.get(booking=booking, kind="family_priority_deadline")
        self.assertIn("La date limite a changé", email.body_text)


class ClaimHistoryTests(PriorityBase, TestCase):
    """Une demande prioritaire annulée garde la trace qu'elle n'a jamais occupé le créneau."""

    def setUp(self):
        super().setUp()
        self.no = self.book(NON, "no")
        require_confirmation()
        self.claim = self.book(OUI, "yes")
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)

    def test_demande_en_attente(self):
        self.assertTrue(priority.was_claim(self.claim))

    def test_demande_expiree(self):
        confirmation.expire_overdue(now=self.claim.confirm_by)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CANCELLED)
        event = self.claim.events.get(action=BookingEvent.Action.EXPIRED)
        self.assertIs(event.changes[priority.CLAIM_KEY], True)
        self.assertTrue(priority.was_claim(self.claim))
        self.assertEqual(confirmation.outcome_of(self.claim), confirmation.EXPIRED)

    def test_demande_annulee_par_la_famille(self):
        cancel_booking(
            booking_id=self.claim.pk, expected_version=self.claim.version, actor=Actor.family(), now=self.now
        )
        self.claim.refresh_from_db()
        self.assertIs(self.claim.events.get(action="cancelled").changes[priority.CLAIM_KEY], True)
        self.assertTrue(priority.was_claim(self.claim))

    def test_reservation_ordinaire_en_attente(self):
        pending = self.book(OUI, "yes", starts_at=self.start + dt.timedelta(minutes=30))
        self.assertEqual(pending.status, Booking.Status.PENDING)
        self.assertFalse(priority.was_claim(pending))
        confirmation.expire_overdue(now=pending.confirm_by)
        pending.refresh_from_db()
        self.assertNotIn(priority.CLAIM_KEY, pending.events.get(action="expired").changes)
        self.assertFalse(priority.was_claim(pending))

    def test_rendez_vous_confirme_annule(self):
        cancel_booking(booking_id=self.no.pk, expected_version=self.no.version, actor=Actor.family(), now=self.now)
        self.no.refresh_from_db()
        self.assertNotIn(priority.CLAIM_KEY, self.no.events.get(action="cancelled").changes)
        self.assertFalse(priority.was_claim(self.no))


class OpeningModelSanityTests(PriorityBase, TestCase):
    def test_ouverture_ordinaire_ne_compte_pas(self):
        booking = self.book(NON, "no")
        AvailabilityException.objects.filter(pk=self.opening.pk).update(priority=False)
        self.assertEqual(current_deadlines(self.teacher.pk, [(self.start, self.start + dt.timedelta(hours=2))],
                                           self.now), {})
        self.assertTrue(booking.pk)
