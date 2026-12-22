"""Créneaux prioritaires (core/services/priority.py, availability.py, booking.py).

Demande du propriétaire : une ouverture ponctuelle peut être prioritaire (élèves qui préparent un examen) ; ses
créneaux restent réservables par tous ; la famille répond « Oui » ou « Non » ; un rendez-vous « Non » peut être
remplacé par un élève « Oui » jusqu'à une date limite réglée pour chaque ouverture (N heures avant le rendez-vous,
ou pas de remplacement) ; avec la confirmation par e-mail, la place n'est retirée qu'à la confirmation de la famille
prioritaire ; un « Oui » n'est jamais remplacé ; un rendez-vous remplacé ne revient pas tout seul.
"""

import datetime as dt
import threading

from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase

from core import timeutils
from core.models import AvailabilityException, Booking, BookingEvent, OutboundEmail, SiteSettings
from core.services import availability, confirmation, priority
from core.services.booking import (
    CLAIM_FAILED,
    Actor,
    InvalidStatus,
    PriorityAnswerRequired,
    ReplacementRefused,
    SlotUnavailable,
    StudentInput,
    can_rebook_elsewhere,
    cancel_booking,
    confirm_claim,
    confirm_reservation,
    create_booking,
    move_booking,
    notify_postponed_deadlines,
    rebook_elsewhere,
    replaceable_deadlines,
    update_booking,
)
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

NON = StudentInput("Martin", "Léa", "non@example.invalid", "Violon")
OUI = StudentInput("Durand", "Hugo", "oui@example.invalid", "Piano")
AUTRE_OUI = StudentInput("Petit", "Inès", "ines@example.invalid", "Alto")


def make_opening(teacher, starts_at, ends_at, *, priority_on=True, hours=48, reason=""):
    return AvailabilityException.objects.create(
        teacher=teacher,
        kind=AvailabilityException.Kind.OPEN,
        starts_at=starts_at,
        ends_at=ends_at,
        priority=priority_on,
        priority_reason=reason,
        replace_hours=hours,
    )


class PriorityBase:
    def setUp(self):
        # Professeur sans horaire hebdomadaire : seule l'ouverture prioritaire propose des créneaux.
        self.teacher = make_teacher(windows=())
        self.start = next_weekday(2, hour=14, weeks_ahead=2)
        self.opening = make_opening(self.teacher, self.start, self.start + dt.timedelta(hours=2))
        self.now = timeutils.now()

    def book(self, student, answer, starts_at=None, **kwargs):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=starts_at or self.start,
            student=student,
            priority_answer=answer,
            now=kwargs.pop("now", self.now),
            **kwargs,
        )
        return booking

    def kinds(self, booking):
        return sorted(OutboundEmail.objects.filter(booking=booking).values_list("kind", flat=True))


class SlotTests(PriorityBase, TestCase):
    def test_creneaux_de_l_ouverture_marques_prioritaires(self):
        slots = availability.free_slots(self.teacher, self.start.date())
        self.assertEqual(len(slots), 4)
        self.assertTrue(all(slot.priority for slot in slots))
        self.assertEqual(slots[0].priority_reason, priority.DEFAULT_REASON)
        self.assertEqual(slots[0].replace_hours, 48)
        self.assertIsNone(slots[0].replaces)

    def test_creneau_ordinaire_non_marque(self):
        teacher = make_teacher()
        slot = availability.free_slots(teacher, next_weekday(1).date())[0]
        self.assertFalse(slot.priority)
        self.assertEqual(slot.priority_reason, "")

    def test_horaire_hebdomadaire_dans_l_ouverture_est_prioritaire(self):
        teacher = make_teacher(windows=((1, "14:00", "16:00"),))
        tuesday = next_weekday(1, hour=14, weeks_ahead=2)
        make_opening(teacher, tuesday + dt.timedelta(minutes=60), tuesday + dt.timedelta(hours=3))
        slots = availability.free_slots(teacher, tuesday.date())
        marks = {slot.start_label: slot.priority for slot in slots}
        self.assertEqual(marks["14:00"], False)
        self.assertEqual(marks["15:00"], True)
        self.assertEqual(marks["16:30"], True)

    def test_ouverture_ordinaire_non_marquee(self):
        self.opening.priority = False
        self.opening.save()
        self.assertFalse(any(slot.priority for slot in availability.free_slots(self.teacher, self.start.date())))

    def test_creneau_reserve_non_remplacable_par_defaut(self):
        self.book(NON, "no")
        starts = [slot.starts_at for slot in availability.free_slots(self.teacher, self.start.date())]
        self.assertNotIn(self.start, starts)

    def test_creneau_non_remplacable_propose_avec_include_replaceable(self):
        booking = self.book(NON, "no")
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        replaceable = [slot for slot in slots if slot.replaces]
        self.assertEqual(len(replaceable), 1)
        self.assertEqual(replaceable[0].replaces, booking.pk)
        self.assertEqual(replaceable[0].replace_until, self.start - dt.timedelta(hours=48))
        self.assertTrue(replaceable[0].is_replaceable)

    def test_oui_jamais_remplacable(self):
        self.book(OUI, "yes")
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        self.assertFalse(any(slot.replaces for slot in slots))
        self.assertNotIn(self.start, [slot.starts_at for slot in slots])

    def test_date_limite_passee(self):
        self.book(NON, "no")
        later = self.start - dt.timedelta(hours=47)
        slots = availability.free_slots(self.teacher, self.start.date(), now=later, include_replaceable=True)
        self.assertFalse(any(slot.replaces for slot in slots))

    def test_date_limite_exclue(self):
        self.book(NON, "no")
        at_deadline = self.start - dt.timedelta(hours=48)
        slots = availability.free_slots(self.teacher, self.start.date(), now=at_deadline, include_replaceable=True)
        self.assertFalse(any(slot.replaces for slot in slots))

    def test_pas_de_remplacement(self):
        self.opening.replace_hours = None
        self.opening.save()
        self.book(NON, "no")
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        self.assertFalse(any(slot.replaces for slot in slots))

    def test_deux_rendez_vous_sur_le_creneau_non_remplacable(self):
        # Rendez-vous de 15 minutes saisis à part : le créneau de 30 minutes en chevauche deux.
        make_booking(self.teacher, self.start, minutes=15, priority_answer="no", priority_reason="x")
        make_booking(
            self.teacher, self.start + dt.timedelta(minutes=15), minutes=15, priority_answer="no", priority_reason="x"
        )
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        self.assertNotIn(self.start, [slot.starts_at for slot in slots])

    def test_demande_prioritaire_n_occupe_pas(self):
        make_booking(self.teacher, self.start, status=Booking.Status.CLAIM)
        self.assertIn(self.start, [slot.starts_at for slot in availability.free_slots(self.teacher, self.start.date())])

    def test_fermeture_prioritaire_sur_le_remplacement(self):
        self.book(NON, "no")
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="closed", starts_at=self.start, ends_at=self.start + dt.timedelta(hours=1)
        )
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        self.assertFalse(any(slot.replaces for slot in slots))


class TextTests(TestCase):
    def test_question_par_defaut(self):
        self.assertEqual(priority.question(""), "L'élève prépare-t-il un examen prochainement ?")
        self.assertEqual(priority.someone(""), "un élève qui prépare un examen")

    def test_question_adaptee_au_motif(self):
        self.assertEqual(priority.question("élèves en fin de cycle"), "L'élève fait-il partie des élèves en fin de cycle ?")
        self.assertEqual(priority.offered_to("élèves en fin de cycle"), "Ce créneau est proposé en priorité aux élèves en fin de cycle.")

    def test_date_limite_au_changement_d_heure(self):
        # Dimanche 25 octobre 2026 à 14:00 (heure d'hiver) : 48 heures réelles avant = vendredi 23 à 15:00 (été).
        starts_at = timeutils.aware(dt.date(2026, 10, 25), dt.time(14, 0))
        deadline = priority.replace_deadline(starts_at, 48)
        utc = dt.timezone.utc
        self.assertEqual((starts_at.astimezone(utc) - deadline.astimezone(utc)).total_seconds(), 48 * 3600)
        self.assertEqual(priority.deadline_text(deadline), "vendredi 23 octobre 2026 à 15:00")
        # Fin mars : 48 heures avant le dimanche 29 mars 2026 à 14:00 (été) = vendredi 27 à 13:00 (hiver).
        starts_at = timeutils.aware(dt.date(2026, 3, 29), dt.time(14, 0))
        self.assertEqual(priority.deadline_text(priority.replace_deadline(starts_at, 48)), "vendredi 27 mars 2026 à 13:00")


class CreateTests(PriorityBase, TestCase):
    def test_famille_doit_repondre(self):
        with self.assertRaises(PriorityAnswerRequired):
            self.book(NON, None)
        with self.assertRaises(PriorityAnswerRequired):
            self.book(NON, "peut-être")
        self.assertFalse(Booking.objects.exists())

    def test_reponse_gardee(self):
        booking = self.book(NON, "no")
        self.assertEqual(booking.priority_answer, "no")
        self.assertEqual(booking.priority_reason, priority.DEFAULT_REASON)
        event = booking.events.get(action="created")
        self.assertEqual(event.changes["priority_answer"], "no")

    def test_reponse_ignoree_sur_un_creneau_ordinaire(self):
        teacher = make_teacher()
        booking, _ = create_booking(
            teacher_id=teacher.pk, starts_at=next_weekday(1), student=NON, priority_answer="yes"
        )
        self.assertEqual((booking.priority_answer, booking.priority_reason), ("", ""))

    def test_agent_peut_laisser_la_reponse_vide(self):
        agent = make_user("manager")
        booking = self.book(NON, None, actor=Actor.staff(agent))
        self.assertEqual(booking.priority_answer, "")
        self.assertTrue(booking.on_priority_slot)

    def test_remplacement_immediat(self):
        old = self.book(NON, "no")
        new = self.book(OUI, "yes")
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CANCELLED)
        self.assertEqual(old.cancellation_reason, priority.REPLACED_REASON)
        self.assertEqual(old.replaced_by, new)
        self.assertEqual(new.status, Booking.Status.CONFIRMED)
        self.assertEqual(new.priority_answer, "yes")
        cancel = old.events.get(action="cancelled")
        self.assertEqual(cancel.changes[priority.REPLACED_BY_KEY], new.reference)
        self.assertEqual(cancel.actor_type, BookingEvent.ActorType.SYSTEM)
        self.assertEqual(new.events.get(action="created").changes[priority.REPLACES_KEY], old.reference)
        self.assertTrue(priority.was_replaced(old))
        self.assertTrue(can_rebook_elsewhere(old))

    def test_emails_du_remplacement(self):
        old = self.book(NON, "no")
        new = self.book(OUI, "yes")
        self.assertIn("family_replaced", self.kinds(old))
        replaced = OutboundEmail.objects.get(booking=old, kind="family_replaced")
        self.assertIn("un élève qui prépare un examen", replaced.body_text)
        self.assertIn("/rendez-vous/", replaced.body_text)
        self.assertNotIn("family_cancelled", self.kinds(old))
        teacher_mails = OutboundEmail.objects.filter(kind="teacher_event").order_by("pk")
        keys = [mail.dedupe_key.split(":")[1] for mail in teacher_mails]
        self.assertEqual(keys, ["created", "cancelled", "created"])
        self.assertIn("élève prioritaire", teacher_mails[1].body_text)
        self.assertIn("family_confirmation", self.kinds(new))

    def test_non_ne_remplace_pas_non(self):
        self.book(NON, "no")
        with self.assertRaises(ReplacementRefused):
            self.book(OUI, "no")
        with self.assertRaises(ReplacementRefused):
            self.book(OUI, None, actor=Actor.staff(make_user("manager")))

    def test_oui_n_est_jamais_remplace(self):
        self.book(OUI, "yes")
        with self.assertRaises(SlotUnavailable):
            self.book(AUTRE_OUI, "yes")

    def test_pas_de_chaine(self):
        old = self.book(NON, "no")
        first = self.book(OUI, "yes")
        with self.assertRaises(SlotUnavailable):
            self.book(AUTRE_OUI, "yes")
        old.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual((old.status, first.status), (Booking.Status.CANCELLED, Booking.Status.CONFIRMED))

    def test_date_limite_passee(self):
        self.book(NON, "no")
        with self.assertRaises(SlotUnavailable):
            self.book(OUI, "yes", now=self.start - dt.timedelta(hours=10))

    def test_pas_de_remplacement_pour_cette_ouverture(self):
        self.opening.replace_hours = None
        self.opening.save()
        self.book(NON, "no")
        with self.assertRaises(SlotUnavailable):
            self.book(OUI, "yes")

    def test_reponse_corrigee_en_oui(self):
        old = self.book(NON, "no")
        update_booking(
            booking_id=old.pk, expected_version=old.version, actor=Actor.staff(make_user("admin")),
            changes={"priority_answer": "yes"}, allow_contacts=False,
        )
        with self.assertRaises(SlotUnavailable):
            self.book(OUI, "yes")

    def test_agent_remplace(self):
        agent = make_user("manager")
        old = self.book(NON, "no")
        new = self.book(OUI, "yes", actor=Actor.staff(agent))
        old.refresh_from_db()
        self.assertEqual(old.replaced_by, new)
        self.assertEqual(old.events.get(action="cancelled").actor, agent)

    def test_remplacement_d_une_reservation_en_attente(self):
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        old = self.book(NON, "no")
        self.assertEqual(old.status, Booking.Status.PENDING)
        site.require_email_confirmation = False
        site.save()
        self.book(OUI, "yes")
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CANCELLED)
        # Adresse jamais vérifiée : aucun e-mail d'annulation.
        self.assertNotIn("family_replaced", self.kinds(old))

    def test_reponse_effacee_par_l_anonymisation(self):
        from notifications.services import PurgeReport, _anonymize_booking

        booking = self.book(NON, "no")
        _anonymize_booking(booking, PurgeReport(), timeutils.now(), 12)
        booking.refresh_from_db()
        self.assertEqual(booking.priority_answer, "")
        # Audit RGP-06 : l'historique est réduit à la ligne « anonymisé » ; aucune ne garde la réponse.
        for event in booking.events.all():
            self.assertNotEqual(event.changes.get("priority_answer"), "no")


class ClaimTests(PriorityBase, TestCase):
    """Confirmation par e-mail exigée : la place n'est retirée qu'à la confirmation de la famille prioritaire."""

    def setUp(self):
        super().setUp()
        self.old = self.book(NON, "no", email_verified=True)
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()

    def test_demande_sans_retirer_la_place(self):
        claim = self.book(OUI, "yes")
        self.old.refresh_from_db()
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        self.assertIsNotNone(claim.confirm_by)
        self.assertEqual(self.old.status, Booking.Status.CONFIRMED)
        self.assertEqual(self.kinds(claim), ["family_confirm_request"])
        request = OutboundEmail.objects.get(booking=claim)
        self.assertIn("déjà réservé", request.body_text)
        # Le professeur n'est prévenu de rien.
        self.assertFalse(OutboundEmail.objects.filter(kind="teacher_event", booking=claim).exists())

    def test_confirmation_remplace(self):
        claim = self.book(OUI, "yes")
        booking, outcome = confirm_reservation(booking_id=claim.pk)
        self.assertEqual(outcome, confirmation.CONFIRMED)
        self.old.refresh_from_db()
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(self.old.status, Booking.Status.CANCELLED)
        self.assertEqual(self.old.replaced_by, booking)
        self.assertIn("family_replaced", self.kinds(self.old))
        self.assertEqual(booking.events.get(action="confirmed").changes[priority.REPLACES_KEY], self.old.reference)

    def test_confirmation_apres_la_date_limite(self):
        claim = self.book(OUI, "yes")
        late = self.start - dt.timedelta(hours=47)
        claim.confirm_by = late + dt.timedelta(minutes=5)
        claim.save()
        booking, outcome = confirm_claim(booking_id=claim.pk, now=late)
        self.assertEqual(outcome, CLAIM_FAILED)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertTrue(priority.claim_failed(booking))
        self.assertTrue(can_rebook_elsewhere(booking))
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Booking.Status.CONFIRMED)

    def test_creneau_libere_entre_temps(self):
        claim = self.book(OUI, "yes")
        cancel_booking(booking_id=self.old.pk, expected_version=None, actor=Actor.family())
        booking, outcome = confirm_reservation(booking_id=claim.pk)
        self.assertEqual(outcome, confirmation.CONFIRMED)
        self.assertIsNone(Booking.objects.get(pk=self.old.pk).replaced_by)

    def test_deux_demandes_la_premiere_confirmee_gagne(self):
        first = self.book(OUI, "yes")
        second = self.book(AUTRE_OUI, "yes")
        self.assertEqual(confirm_reservation(booking_id=second.pk)[1], confirmation.CONFIRMED)
        self.assertEqual(confirm_reservation(booking_id=first.pk)[1], CLAIM_FAILED)

    def test_double_clic(self):
        claim = self.book(OUI, "yes")
        confirm_reservation(booking_id=claim.pk)
        self.assertEqual(confirm_reservation(booking_id=claim.pk)[1], confirmation.ALREADY_CONFIRMED)

    def test_expiration(self):
        claim = self.book(OUI, "yes")
        self.assertEqual(confirmation.expire_overdue(now=claim.confirm_by + dt.timedelta(seconds=1)), 1)
        claim.refresh_from_db()
        self.assertEqual(claim.status, Booking.Status.CANCELLED)
        self.assertEqual(confirmation.outcome_of(claim), confirmation.EXPIRED)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Booking.Status.CONFIRMED)

    def test_confirmation_apres_l_echeance(self):
        claim = self.book(OUI, "yes")
        booking, outcome = confirm_claim(booking_id=claim.pk, now=claim.confirm_by)
        self.assertEqual(outcome, confirmation.EXPIRED)

    def test_famille_annule_sa_demande(self):
        claim = self.book(OUI, "yes")
        cancel_booking(booking_id=claim.pk, expected_version=claim.version, actor=Actor.family())
        claim.refresh_from_db()
        self.assertEqual(claim.status, Booking.Status.CANCELLED)
        self.assertNotIn("family_cancelled", self.kinds(claim))

    def test_nouvel_envoi_de_la_demande(self):
        claim = self.book(OUI, "yes")
        self.assertTrue(confirmation.resend_request(booking_id=claim.pk))

    def test_reserver_de_nouveau_apres_expiration(self):
        from core.services.booking import rebook_after_expiry

        claim = self.book(OUI, "yes")
        confirmation.expire_overdue(now=claim.confirm_by + dt.timedelta(seconds=1))
        booking, created = rebook_after_expiry(booking_id=claim.pk)
        self.assertTrue(created)
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(booking.priority_answer, "yes")
        self.old.refresh_from_db()
        self.assertEqual(self.old.replaced_by, booking)

    def test_effacement_annule_la_demande(self):
        from notifications.services import ErasureError, erase_personal_data

        claim = self.book(OUI, "yes")
        # Demande à venir : comme une réservation en attente, elle n'est annulée que sur demande explicite.
        with self.assertRaises(ErasureError):
            erase_personal_data(reference=claim.reference)
        erase_personal_data(reference=claim.reference, cancel_future=True)
        claim.refresh_from_db()
        self.assertEqual(claim.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(claim.anonymized_at)


class MoveTests(PriorityBase, TestCase):
    def test_famille_doit_repondre_en_deplacant(self):
        teacher_booking = self.book(NON, "no", starts_at=self.start + dt.timedelta(minutes=30))
        with self.assertRaises(PriorityAnswerRequired):
            move_booking(
                booking_id=teacher_booking.pk, new_starts_at=self.start, expected_version=teacher_booking.version,
                actor=Actor.family(),
            )
        moved = move_booking(
            booking_id=teacher_booking.pk, new_starts_at=self.start, expected_version=teacher_booking.version,
            actor=Actor.family(), priority_answer="yes",
        )
        self.assertEqual(moved.priority_answer, "yes")

    def test_deplacement_vers_un_creneau_remplacable(self):
        old = self.book(NON, "no")
        other = self.book(OUI, "yes", starts_at=self.start + dt.timedelta(minutes=30))
        with self.assertRaises(ReplacementRefused):
            move_booking(
                booking_id=other.pk, new_starts_at=self.start, expected_version=other.version,
                actor=Actor.family(), priority_answer="no",
            )
        moved = move_booking(
            booking_id=other.pk, new_starts_at=self.start, expected_version=other.version,
            actor=Actor.family(), priority_answer="yes",
        )
        old.refresh_from_db()
        self.assertEqual(old.replaced_by, moved)
        self.assertEqual(moved.events.filter(action="moved").last().changes[priority.REPLACES_KEY], old.reference)

    def test_vers_un_creneau_ordinaire_la_reponse_disparait(self):
        teacher = make_teacher()  # mardi 14:00-17:00
        booking = self.book(NON, "no")
        agent = make_user("admin")
        moved = move_booking(
            booking_id=booking.pk, new_starts_at=next_weekday(1), expected_version=booking.version,
            actor=Actor.staff(agent), new_teacher_id=teacher.pk,
        )
        self.assertEqual((moved.priority_answer, moved.priority_reason), ("", ""))

    def test_agent_garde_la_reponse(self):
        booking = self.book(NON, "no")
        agent = make_user("admin")
        moved = move_booking(
            booking_id=booking.pk, new_starts_at=self.start + dt.timedelta(minutes=30),
            expected_version=booking.version, actor=Actor.staff(agent),
        )
        self.assertEqual(moved.priority_answer, "no")


class RebookElsewhereTests(PriorityBase, TestCase):
    def setUp(self):
        super().setUp()
        self.old = self.book(NON, "no")
        self.new = self.book(OUI, "yes")
        self.old.refresh_from_db()

    def test_autre_creneau_sans_ressaisie(self):
        booking, created = rebook_elsewhere(
            booking_id=self.old.pk, starts_at=self.start + dt.timedelta(minutes=30), priority_answer="no"
        )
        self.assertTrue(created)
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual((booking.student_first_name, booking.email), ("Léa", "non@example.invalid"))
        self.assertEqual(booking.priority_answer, "no")
        again, created_again = rebook_elsewhere(booking_id=self.old.pk, starts_at=self.start + dt.timedelta(hours=1))
        self.assertEqual((again.pk, created_again), (booking.pk, False))

    def test_question_obligatoire(self):
        with self.assertRaises(PriorityAnswerRequired):
            rebook_elsewhere(booking_id=self.old.pk, starts_at=self.start + dt.timedelta(minutes=30))

    def test_seulement_apres_un_remplacement(self):
        with self.assertRaises(InvalidStatus):
            rebook_elsewhere(booking_id=self.new.pk, starts_at=self.start + dt.timedelta(minutes=30))
        cancelled = self.book(AUTRE_OUI, "yes", starts_at=self.start + dt.timedelta(hours=1))
        cancel_booking(booking_id=cancelled.pk, expected_version=None, actor=Actor.family())
        with self.assertRaises(InvalidStatus):
            rebook_elsewhere(booking_id=cancelled.pk, starts_at=self.start + dt.timedelta(minutes=30))


class DeadlineChangeTests(PriorityBase, TestCase):
    def test_seules_les_dates_repoussees_sont_annoncees(self):
        first = self.book(NON, "no")
        second = self.book(StudentInput("B", "Bob", "b@example.invalid", "Cor"), "no", starts_at=self.start + dt.timedelta(minutes=30))
        before = replaceable_deadlines(self.teacher.pk, self.opening.starts_at, self.opening.ends_at, 48, self.now)
        self.assertEqual(set(before), {first.pk, second.pk})
        # Avancée (72 heures avant) : aucun e-mail.
        after = replaceable_deadlines(self.teacher.pk, self.opening.starts_at, self.opening.ends_at, 72, self.now)
        self.assertEqual(notify_postponed_deadlines(before, after), 0)
        # Repoussée (24 heures avant) : un e-mail à chaque famille.
        after = replaceable_deadlines(self.teacher.pk, self.opening.starts_at, self.opening.ends_at, 24, self.now)
        self.assertEqual(notify_postponed_deadlines(before, after), 2)
        email = OutboundEmail.objects.get(booking=first, kind="family_priority_deadline")
        self.assertIn(priority.deadline_text(self.start - dt.timedelta(hours=24)), email.body_text)
        # Supprimée : aucun e-mail.
        self.assertEqual(notify_postponed_deadlines(before, {}), 0)

    def test_remplacement_qui_apparait(self):
        booking = self.book(NON, "no")
        after = replaceable_deadlines(self.teacher.pk, self.opening.starts_at, self.opening.ends_at, 48, self.now)
        self.assertEqual(notify_postponed_deadlines({}, after), 1)
        self.assertIn("family_priority_deadline", self.kinds(booking))


class ConcurrencyTests(TransactionTestCase):
    """Vraies transactions et vrais verrous : jamais deux rendez-vous sur la même heure."""

    def setUp(self):
        self.teacher = make_teacher(windows=())
        self.start = next_weekday(2, hour=14, weeks_ahead=2)
        make_opening(self.teacher, self.start, self.start + dt.timedelta(hours=1))
        self.old, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=NON, priority_answer="no")

    def run_parallel(self, actions):
        barrier = threading.Barrier(len(actions))
        results = [None] * len(actions)

        def worker(index, action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                results[index] = action()
            except Exception as exc:  # noqa: BLE001
                results[index] = exc
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(n, action)) for n, action in enumerate(actions)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(thread.is_alive() for thread in threads), "interblocage ou attente sans fin")
        return results

    def active_at_start(self):
        return Booking.objects.filter(teacher=self.teacher, starts_at=self.start).exclude(
            status__in=Booking.FREEING_STATUSES
        )

    def test_deux_eleves_prioritaires_en_meme_temps(self):
        students = [OUI, AUTRE_OUI, StudentInput("Roux", "Zoé", "z@example.invalid", "Cor")]
        results = self.run_parallel(
            [
                (lambda student=student: create_booking(
                    teacher_id=self.teacher.pk, starts_at=self.start, student=student, priority_answer="yes"
                ))
                for student in students
            ]
        )
        successes = [result for result in results if isinstance(result, tuple)]
        self.assertEqual(len(successes), 1, results)
        self.assertTrue(all(isinstance(r, SlotUnavailable) for r in results if not isinstance(r, tuple)), results)
        self.assertEqual(self.active_at_start().count(), 1)
        self.old.refresh_from_db()
        self.assertEqual(self.old.replaced_by, successes[0][0])

    def test_remplacement_et_annulation_par_la_famille_non(self):
        results = self.run_parallel(
            [
                lambda: create_booking(
                    teacher_id=self.teacher.pk, starts_at=self.start, student=OUI, priority_answer="yes"
                ),
                lambda: cancel_booking(booking_id=self.old.pk, expected_version=None, actor=Actor.family()),
            ]
        )
        self.assertIsInstance(results[0], tuple, results)
        self.assertEqual(self.active_at_start().count(), 1)

    def test_deux_confirmations_de_demandes(self):
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        claims = [
            create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=s, priority_answer="yes")[0]
            for s in (OUI, AUTRE_OUI)
        ]
        results = self.run_parallel([lambda c=c: confirm_reservation(booking_id=c.pk) for c in claims])
        outcomes = sorted(result[1] for result in results)
        self.assertEqual(outcomes, sorted([confirmation.CONFIRMED, CLAIM_FAILED]), results)
        self.assertEqual(self.active_at_start().count(), 1)

    def test_confirmation_et_remplacement_direct_par_un_agent(self):
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        claim, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=OUI, priority_answer="yes")
        agent = make_user("admin")
        results = self.run_parallel(
            [
                lambda: confirm_reservation(booking_id=claim.pk),
                lambda: create_booking(
                    teacher_id=self.teacher.pk, starts_at=self.start, student=AUTRE_OUI, priority_answer="yes",
                    actor=Actor.staff(agent),
                ),
            ]
        )
        self.assertEqual(self.active_at_start().count(), 1, results)

    def test_contrainte_refuse_toujours_deux_rendez_vous(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_booking(self.teacher, self.start, email="x@example.invalid")


class TeacherEmailAndDstTests(PriorityBase, TestCase):
    def test_email_au_professeur_avec_la_reponse(self):
        self.book(NON, "no")
        body = OutboundEmail.objects.get(kind="teacher_event").body_text
        self.assertIn("Créneau prioritaire (élèves qui préparent un examen)", body)
        self.assertIn("L'élève prépare-t-il un examen prochainement ? Non.", body)
        self.assertIn("Un élève prioritaire peut prendre cette place jusqu'au", body)

    def test_creneaux_prioritaires_le_jour_du_passage_a_l_heure_d_hiver(self):
        # Dimanche 31 octobre 2027 : l'heure de 2 h à 3 h existe deux fois.
        day = dt.date(2027, 10, 31)
        start = timeutils.aware(day, dt.time(1, 0))
        end = timeutils.aware(day, dt.time(4, 0))
        make_opening(self.teacher, start, end)
        slots = availability.free_slots(
            self.teacher, day, now=timeutils.aware(dt.date(2027, 10, 1), dt.time(9, 0)), enforce_horizon=False
        )
        self.assertEqual(len(slots), 8)  # 4 heures réelles
        self.assertTrue(all(slot.priority for slot in slots))
        deadline = priority.replace_deadline(slots[2].starts_at, 48)
        utc = dt.timezone.utc
        self.assertEqual((slots[2].starts_at.astimezone(utc) - deadline.astimezone(utc)), dt.timedelta(hours=48))

    def test_message_de_date_limite_perime_non_envoye(self):
        from notifications.services import skip_reason

        booking = self.book(NON, "no")
        after = replaceable_deadlines(self.teacher.pk, self.opening.starts_at, self.opening.ends_at, 24, self.now)
        notify_postponed_deadlines({}, after)
        email = OutboundEmail.objects.get(kind="family_priority_deadline")
        self.assertIsNone(skip_reason(email, self.now))
        update_booking(
            booking_id=booking.pk, expected_version=None, actor=Actor.staff(make_user("admin")),
            changes={"priority_answer": "yes"}, allow_contacts=False,
        )
        email.refresh_from_db()
        self.assertIn("ne peut plus être remplacé", skip_reason(email, self.now))
