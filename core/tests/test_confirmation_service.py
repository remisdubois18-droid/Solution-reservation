"""Confirmation par e-mail des réservations en ligne : service (core/services/confirmation.py) et ses effets.

Chaque règle a ici un test qui échoue sans elle : créneau bloqué dès la réservation, aucune notification au
professeur ni rappel avant confirmation, confirmation à usage unique et limitée dans le temps, expiration par la
tâche planifiée, réservations d'agents jamais soumises, rapports, purge.
"""

import datetime as dt
import logging
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from core import timeutils
from core.models import (
    Booking,
    BookingEvent,
    OutboundEmail,
    PersonalLink,
    SecurityEvent,
    SiteSettings,
)
from core.services import availability, confirmation, tokens
from core.services.booking import (
    Actor,
    InvalidStatus,
    LimitReached,
    SlotUnavailable,
    StudentInput,
    cancel_booking,
    cancel_many,
    create_booking,
    create_closure,
    move_booking,
    revoke_link,
    set_attendance,
    update_booking,
)
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services
from reports import confirmations as confirmation_report
from reports import queries

REQUEST = confirmation.REQUEST_KIND


def student(**extra):
    values = dict(
        student_last_name="Robot",
        student_first_name="Texte-Choisi-Par-Un-Robot",
        email="Famille@Example.invalid",
        instrument="Instrument-Inventé",
        class_name="Classe-Inventée",
    )
    values.update(extra)
    return StudentInput(**values)


def emails(kind, booking=None):
    queryset = OutboundEmail.objects.filter(kind=kind)
    if booking is not None:
        queryset = queryset.filter(booking=booking)
    return list(queryset.order_by("pk"))


class ConfirmationTestCase(TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.teacher = make_teacher("Alice Martin", windows=((1, "09:00", "18:00"),))
        self.slot = next_weekday(1, hour=14)
        self.now = timeutils.now()
        self.site = SiteSettings.load()

    def enable(self, minutes=30):
        self.site.require_email_confirmation = True
        self.site.confirmation_minutes = minutes
        self.site.save()

    def book(self, slot=None, actor=None, now=None, **extra):
        booking, created = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=slot or self.slot,
            student=student(**extra),
            actor=actor,
            now=now or self.now,
        )
        self.assertTrue(created)
        return booking


class CreationTests(ConfirmationTestCase):
    def test_desactivee_par_defaut_parcours_inchange(self):
        self.assertFalse(SiteSettings.load().require_email_confirmation)
        self.assertEqual(SiteSettings.load().confirmation_minutes, 30)
        booking = self.book()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertIsNone(booking.confirm_by)
        self.assertEqual(len(emails("family_confirmation", booking)), 1)
        self.assertEqual(len(emails("teacher_event", booking)), 1)
        self.assertEqual(emails(REQUEST), [])

    def test_activee_reservation_en_attente_avec_echeance(self):
        self.enable(minutes=45)
        booking = self.book()
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertEqual(booking.confirm_by, self.now + dt.timedelta(minutes=45))
        self.assertIsNone(booking.confirmed_at)
        self.assertTrue(booking.never_confirmed)
        self.assertEqual(booking.get_status_display(), "En attente de confirmation")

    def test_demande_envoyee_sans_notification_du_professeur(self):
        self.enable()
        booking = self.book()
        self.assertEqual(len(emails(REQUEST, booking)), 1)
        self.assertEqual(emails("family_confirmation"), [])
        self.assertEqual(emails("teacher_event"), [])

    def test_demande_contient_le_lien_personnel_et_aucun_texte_saisi(self):
        self.enable()
        booking = self.book()
        message = emails(REQUEST, booking)[0]
        link = tokens.link_url(tokens.active_token(booking))
        self.assertIn(link, message.body_text)
        self.assertIn("Confirmer ma réservation", message.body_text)
        self.assertIn(booking.reference, message.body_text)
        self.assertIn("À confirmer", message.subject)
        for typed in ("Texte-Choisi-Par-Un-Robot", "Robot", "Instrument-Inventé", "Classe-Inventée"):
            self.assertNotIn(typed, message.body_text)
            self.assertNotIn(typed, message.subject)
        # Le jeton n'est jamais en clair en base (seulement son empreinte).
        token = tokens.active_token(booking)
        self.assertFalse(PersonalLink.objects.filter(token_hash=token).exists())
        self.assertTrue(PersonalLink.objects.filter(token_hash=tokens.hash_token(token)).exists())

    def test_echeance_jamais_apres_le_debut(self):
        self.enable(minutes=600)
        soon = self.now.replace(microsecond=0) + dt.timedelta(minutes=50)
        with mock.patch.object(availability, "find_slot") as find_slot:
            find_slot.return_value = availability.Slot(soon, soon + dt.timedelta(minutes=30))
            booking = self.book(slot=soon)
        self.assertEqual(booking.confirm_by, soon)

    def test_reservation_d_un_agent_jamais_soumise(self):
        self.enable()
        manager = make_user("manager")
        booking = self.book(actor=Actor.staff(manager))
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertIsNone(booking.confirm_by)
        self.assertEqual(emails(REQUEST), [])
        self.assertEqual(len(emails("family_confirmation", booking)), 1)

    def test_le_creneau_est_bloque_des_la_reservation(self):
        self.enable()
        self.book()
        self.assertIsNone(availability.find_slot(self.teacher, self.slot, now=self.now))
        with self.assertRaises(SlotUnavailable):
            self.book(email="autre@example.invalid")

    def test_contrainte_d_exclusion_couvre_les_reservations_en_attente(self):
        make_booking(self.teacher, self.slot, status=Booking.Status.PENDING, confirm_by=self.now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_booking(self.teacher, self.slot + dt.timedelta(minutes=15), email="b@example.invalid")

    def test_limite_par_adresse_compte_les_reservations_en_attente(self):
        self.enable()
        self.site.max_active_bookings_per_email = 1
        self.site.save()
        self.book()
        with self.assertRaises(LimitReached):
            self.book(slot=self.slot + dt.timedelta(hours=1))


class ConfirmTests(ConfirmationTestCase):
    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()

    def test_confirmation(self):
        later = self.now + dt.timedelta(minutes=5)
        booking, outcome = confirmation.confirm(booking_id=self.booking.pk, now=later)
        self.assertEqual(outcome, confirmation.CONFIRMED)
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(booking.confirmed_at, later)
        self.assertEqual(booking.version, 2)
        self.assertFalse(booking.never_confirmed)
        self.assertTrue(booking.events.filter(action=BookingEvent.Action.CONFIRMED).exists())
        # La famille reçoit la confirmation habituelle, avec le MÊME lien personnel ; le professeur est prévenu.
        receipt = emails("family_confirmation", booking)
        self.assertEqual(len(receipt), 1)
        self.assertIn(tokens.link_url(tokens.active_token(booking)), receipt[0].body_text)
        self.assertEqual(len(emails("teacher_event", booking)), 1)

    def test_double_clic_sans_doublon(self):
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        booking, outcome = confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        self.assertEqual(outcome, confirmation.ALREADY_CONFIRMED)
        self.assertEqual(booking.version, 2)
        self.assertEqual(len(emails("family_confirmation", booking)), 1)
        self.assertEqual(len(emails("teacher_event", booking)), 1)

    def test_demande_pas_encore_partie_retiree_a_la_confirmation(self):
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        self.assertEqual(emails(REQUEST)[0].status, OutboundEmail.Status.CANCELLED)

    def test_juste_avant_l_echeance(self):
        just_before = self.booking.confirm_by - dt.timedelta(microseconds=1)
        _, outcome = confirmation.confirm(booking_id=self.booking.pk, now=just_before)
        self.assertEqual(outcome, confirmation.CONFIRMED)

    def test_a_l_instant_exact_de_l_echeance_le_creneau_est_libere(self):
        booking, outcome = confirmation.confirm(booking_id=self.booking.pk, now=self.booking.confirm_by)
        self.assertEqual(outcome, confirmation.EXPIRED)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertTrue(booking.events.filter(action=BookingEvent.Action.EXPIRED).exists())
        self.assertEqual(emails("family_confirmation"), [])
        self.assertEqual(emails("teacher_event"), [])
        self.assertIsNotNone(availability.find_slot(self.teacher, self.slot, now=self.now))

    def test_apres_expiration_la_confirmation_est_refusee(self):
        confirmation.expire_overdue(now=self.booking.confirm_by)
        booking, outcome = confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        self.assertEqual(outcome, confirmation.EXPIRED)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_annulee_par_un_agent_avant_confirmation(self):
        cancel_booking(booking_id=self.booking.pk, expected_version=None, actor=Actor.staff(make_user("manager")))
        booking, outcome = confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        self.assertEqual(outcome, confirmation.CANCELLED)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_reservation_non_soumise(self):
        ordinary = make_booking(self.teacher, self.slot + dt.timedelta(hours=1), email="x@example.invalid")
        booking, outcome = confirmation.confirm(booking_id=ordinary.pk, now=self.now)
        self.assertEqual(outcome, confirmation.NOT_APPLICABLE)
        self.assertEqual(booking.version, 1)


class ExpireTests(ConfirmationTestCase):
    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()

    def test_rien_avant_l_echeance(self):
        before = self.booking.confirm_by - dt.timedelta(seconds=1)
        self.assertEqual(confirmation.expire_overdue(now=before), 0)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)

    def test_expiration_libere_le_creneau_et_journalise(self):
        self.assertEqual(confirmation.expire_overdue(now=self.booking.confirm_by), 1)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(self.booking.cancellation_reason, confirmation.EXPIRED_REASON)
        self.assertEqual(self.booking.version, 2)
        event = self.booking.events.get(action=BookingEvent.Action.EXPIRED)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.SYSTEM)
        security = SecurityEvent.objects.get(kind="booking_confirmation_expired")
        self.assertEqual(security.detail, {"count": 1})
        self.assertIsNotNone(availability.find_slot(self.teacher, self.slot, now=self.now))

    def test_personne_n_est_prevenu_et_la_demande_non_envoyee_est_retiree(self):
        confirmation.expire_overdue(now=self.booking.confirm_by)
        self.assertEqual(emails("family_cancelled"), [])
        self.assertEqual(emails("teacher_event"), [])
        self.assertEqual(emails(REQUEST)[0].status, OutboundEmail.Status.CANCELLED)

    def test_idempotente(self):
        confirmation.expire_overdue(now=self.booking.confirm_by)
        self.assertEqual(confirmation.expire_overdue(now=self.booking.confirm_by), 0)
        self.assertEqual(self.booking.events.filter(action=BookingEvent.Action.EXPIRED).count(), 1)
        self.assertEqual(SecurityEvent.objects.filter(kind="booking_confirmation_expired").count(), 1)

    def test_une_reservation_confirmee_n_expire_pas(self):
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        self.assertEqual(confirmation.expire_overdue(now=self.booking.confirm_by + dt.timedelta(hours=1)), 0)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)

    def test_mode_essai(self):
        self.assertEqual(confirmation.expire_overdue(now=self.booking.confirm_by, dry_run=True), 1)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)

    def test_par_lots(self):
        for hour in (10, 11, 12):
            self.book(slot=self.slot.replace(hour=hour), email=f"r{hour}@example.invalid")
        with mock.patch.object(confirmation, "EXPIRE_BATCH_SIZE", 2):
            self.assertEqual(confirmation.expire_overdue(now=self.booking.confirm_by), 4)
        self.assertFalse(Booking.objects.filter(status=Booking.Status.PENDING).exists())

    def test_commande_expire_unconfirmed(self):
        out = StringIO()
        with mock.patch.object(timeutils, "now", return_value=self.booking.confirm_by):
            call_command("expire_unconfirmed", "--dry-run", stdout=out)
            self.assertIn("Mode essai", out.getvalue())
            call_command("expire_unconfirmed", stdout=out)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)

    def test_run_scheduled_annule_puis_n_envoie_pas_la_demande(self):
        with mock.patch.object(timeutils, "now", return_value=self.booking.confirm_by):
            call_command("run_scheduled", verbosity=0)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(emails(REQUEST)[0].status, OutboundEmail.Status.CANCELLED)

    def test_run_scheduled_une_panne_de_l_expiration_n_empeche_pas_l_envoi(self):
        from django.core import mail
        from django.core.management import CommandError

        with mock.patch.object(confirmation, "expire_overdue", side_effect=RuntimeError("panne")):
            with self.assertRaises(CommandError) as raised:
                call_command("run_scheduled", verbosity=0, stderr=StringIO())
        self.assertIn("0. expire_unconfirmed", str(raised.exception))
        self.assertEqual([m.to[0] for m in mail.outbox], ["famille@example.invalid"])

    def test_demande_non_envoyee_si_l_echeance_est_passee(self):
        message = emails(REQUEST)[0]
        message.booking = self.booking
        self.assertIsNone(services.skip_reason(message, self.now))
        self.assertIsNotNone(services.skip_reason(message, self.booking.confirm_by))
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        message.booking.refresh_from_db()
        self.assertIsNotNone(services.skip_reason(message, self.now))


class ResendTests(ConfirmationTestCase):
    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()

    def test_nouvel_envoi_limite(self):
        for number in range(confirmation.MAX_RESENDS):
            self.assertTrue(confirmation.resend_request(booking_id=self.booking.pk, now=self.now))
            self.assertEqual(confirmation.resends_left(self.booking), confirmation.MAX_RESENDS - number - 1)
        self.assertFalse(confirmation.resend_request(booking_id=self.booking.pk, now=self.now))
        self.assertEqual(len(emails(REQUEST, self.booking)), 1 + confirmation.MAX_RESENDS)
        # Un seul exemplaire en attente : les précédents, pas encore partis, sont retirés.
        pending = [m for m in emails(REQUEST) if m.status == OutboundEmail.Status.PENDING]
        self.assertEqual(len(pending), 1)
        self.assertEqual(self.booking.events.filter(action=BookingEvent.Action.CONFIRMATION_SENT).count(), 3)

    def test_refuse_apres_l_echeance_ou_la_confirmation(self):
        self.assertFalse(confirmation.resend_request(booking_id=self.booking.pk, now=self.booking.confirm_by))
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        self.assertFalse(confirmation.resend_request(booking_id=self.booking.pk, now=self.now))


class RestoreTests(ConfirmationTestCase):
    """Revue E×F×G : après une restauration (scripts/restore.sh), une réservation confirmée APRÈS la sauvegarde est de
    nouveau « en attente », échéance passée. extend_unconfirmed, lancée avant le redémarrage des minuteurs, lui donne
    une nouvelle échéance : le premier passage de run_scheduled ne l'annule plus sans prévenir personne."""

    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()  # en attente dans la sauvegarde ; confirmée ensuite sur l'ancien serveur
        self.restored_at = self.booking.confirm_by + dt.timedelta(hours=1)  # échéance passée à la restauration

    def restore_now(self):
        return mock.patch.object(timeutils, "now", return_value=self.restored_at)

    def test_le_premier_passage_du_minuteur_n_annule_plus_la_reservation(self):
        out = StringIO()
        with self.restore_now():
            call_command("extend_unconfirmed", "--yes", stdout=out)
            call_command("run_scheduled", verbosity=0)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)
        expected = min(self.restored_at + dt.timedelta(hours=confirmation.RESTORE_GRACE_HOURS), self.booking.starts_at)
        self.assertEqual(self.booking.confirm_by, expected)
        self.assertFalse(self.booking.events.filter(action=BookingEvent.Action.EXPIRED).exists())
        self.assertIn("1 réservation(s) en attente reçoivent une nouvelle échéance", out.getvalue())
        self.assertIn("filtre « En attente de confirmation »", out.getvalue())
        event = SecurityEvent.objects.get(kind="booking_confirmation_extended")
        self.assertEqual(event.detail, {"count": 1})
        # La famille peut encore confirmer (elle croit l'avoir déjà fait : un agent la rappelle).
        _, outcome = confirmation.confirm(booking_id=self.booking.pk, now=self.restored_at)
        self.assertEqual(outcome, confirmation.CONFIRMED)

    def test_jamais_au_dela_du_debut_du_rendez_vous_et_seulement_les_reservations_en_attente(self):
        other = make_teacher("Bruno Petit")
        soon = make_booking(
            other, self.restored_at + dt.timedelta(hours=2), status=Booking.Status.PENDING,
            confirm_by=self.now, source=Booking.Source.PUBLIC, email="b@example.invalid",
        )
        confirmed = make_booking(other, self.slot, email="c@example.invalid")
        with self.restore_now():
            self.assertEqual(confirmation.extend_after_restore(), 2)
        soon.refresh_from_db()
        confirmed.refresh_from_db()
        self.assertEqual(soon.confirm_by, soon.starts_at)
        self.assertIsNone(confirmed.confirm_by)

    def test_sans_reservation_en_attente_rien_n_est_modifie(self):
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        out = StringIO()
        call_command("extend_unconfirmed", stdout=out)  # pas de question : rien à faire
        self.assertIn("0 réservation(s) en attente de confirmation.", out.getvalue())
        self.assertFalse(SecurityEvent.objects.filter(kind="booking_confirmation_extended").exists())

    def test_confirmation_demandee_sans_yes(self):
        from django.core.management import CommandError

        before = self.booking.confirm_by
        with mock.patch("builtins.input", return_value="non"), self.assertRaises(CommandError):
            call_command("extend_unconfirmed", stdout=StringIO())
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.confirm_by, before)
        with mock.patch("builtins.input", side_effect=EOFError), self.assertRaises(CommandError):
            call_command("extend_unconfirmed", stdout=StringIO())


class StaffOperationsTests(ConfirmationTestCase):
    """Les agents gèrent une réservation en attente (déplacer, annuler, fermeture, annulation en masse)."""

    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()
        self.manager = make_user("manager", contacts="all")

    def test_annulation_par_un_agent_sans_e_mail(self):
        cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=Actor.staff(self.manager))
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(emails("family_cancelled"), [])
        self.assertEqual(emails("teacher_event"), [])
        self.assertEqual(emails(REQUEST)[0].status, OutboundEmail.Status.CANCELLED)
        self.assertTrue(self.booking.never_confirmed)

    def test_la_famille_peut_annuler_mais_pas_deplacer_une_reservation_en_attente(self):
        """Audit ux-familles#8 : la famille qui s'est trompée libère le créneau tout de suite (sans e-mail), au lieu
        de devoir confirmer d'abord ou de le bloquer jusqu'à l'échéance. Le déplacement reste refusé."""
        with self.assertRaises(InvalidStatus):
            move_booking(
                booking_id=self.booking.pk,
                new_starts_at=self.slot.replace(hour=16),
                expected_version=1,
                actor=Actor.family(),
                now=self.now,
            )
        cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=Actor.family(), now=self.now)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(emails("family_cancelled"), [])
        self.assertEqual(emails("teacher_event"), [])
        self.assertEqual(emails(REQUEST)[0].status, OutboundEmail.Status.CANCELLED)

    def test_la_famille_ne_peut_plus_annuler_apres_l_echeance(self):
        with self.assertRaises(InvalidStatus):
            cancel_booking(
                booking_id=self.booking.pk, expected_version=1, actor=Actor.family(), now=self.booking.confirm_by
            )

    def test_deplacement_par_un_agent_reste_en_attente_sans_e_mail(self):
        moved = move_booking(
            booking_id=self.booking.pk,
            new_starts_at=self.slot.replace(hour=16),
            expected_version=1,
            actor=Actor.staff(self.manager),
            now=self.now,
        )
        self.assertEqual(moved.status, Booking.Status.PENDING)
        self.assertEqual(moved.starts_at, self.slot.replace(hour=16))
        self.assertEqual(emails("family_moved"), [])
        self.assertEqual(emails("teacher_event"), [])
        # La famille confirme ensuite le nouvel horaire.
        booking, outcome = confirmation.confirm(booking_id=moved.pk, now=self.now)
        self.assertEqual((outcome, booking.starts_at), (confirmation.CONFIRMED, self.slot.replace(hour=16)))

    def test_presence_refusee_tant_que_non_confirmee(self):
        past_now = self.slot + dt.timedelta(hours=1)
        for status in (Booking.Status.CONFIRMED, Booking.Status.ATTENDED):
            with self.assertRaises(InvalidStatus):
                set_attendance(
                    booking_id=self.booking.pk,
                    expected_version=None,
                    actor=Actor.staff(self.manager),
                    status=status,
                    now=past_now,
                )
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)

    def test_nouvelle_adresse_saisie_par_un_agent(self):
        update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=Actor.staff(self.manager),
            changes={"email": "nouvelle@example.invalid"},
            allow_contacts=True,
        )
        requests = emails(REQUEST)
        self.assertEqual([m.status for m in requests], [OutboundEmail.Status.CANCELLED, OutboundEmail.Status.PENDING])
        self.assertEqual(requests[1].to_address, "nouvelle@example.invalid")
        self.assertEqual(emails("family_confirmation"), [])

    def test_nouveau_lien_envoye_par_un_agent(self):
        revoke_link(booking_id=self.booking.pk, actor=Actor.staff(self.manager), send_new=True)
        self.assertEqual(emails("family_new_link"), [])
        requests = emails(REQUEST)
        self.assertEqual(requests[0].status, OutboundEmail.Status.CANCELLED)
        self.assertIn(tokens.link_url(tokens.active_token(self.booking)), requests[-1].body_text)

    def test_fermeture_annule_les_reservations_en_attente(self):
        _, cancelled = create_closure(
            teacher_id=self.teacher.pk,
            starts_at=self.slot - dt.timedelta(hours=1),
            ends_at=self.slot + dt.timedelta(hours=1),
            reason="Absence",
            actor=Actor.staff(self.manager),
            cancel_bookings=True,
            now=self.now,
        )
        self.assertEqual([b.pk for b in cancelled], [self.booking.pk])
        self.assertEqual(emails("family_cancelled"), [])

    def test_annulation_en_masse_couvre_les_reservations_en_attente(self):
        result = cancel_many(
            booking_ids=[self.booking.pk],
            allowed_teacher_ids=[self.teacher.pk],
            actor=Actor.staff(self.manager),
            reason="Robots",
            notify_family=True,
            now=self.now,
        )
        self.assertEqual(result.cancelled, [self.booking.pk])
        self.assertEqual(emails("family_cancelled"), [])
        self.assertEqual(emails(REQUEST)[0].status, OutboundEmail.Status.CANCELLED)


class NotificationsTests(ConfirmationTestCase):
    def setUp(self):
        super().setUp()
        self.enable()

    def test_aucun_rappel_tant_que_non_confirmee(self):
        self.site.reminder_hours = 336
        self.site.save()
        booking = self.book()
        BookingEvent.objects.filter(booking=booking).update(at=self.now - dt.timedelta(days=30))
        Booking.objects.filter(pk=booking.pk).update(created_at=self.now - dt.timedelta(days=30))
        services.queue_reminders(now=self.now)
        self.assertEqual(emails("family_reminder"), [])

    def test_recapitulatif_ignore_les_reservations_non_confirmees(self):
        start = self.now + dt.timedelta(hours=2)
        make_booking(self.teacher, start, status=Booking.Status.PENDING, confirm_by=self.now + dt.timedelta(hours=1),
                     student_first_name="Inconnu")
        context = services._digest_context(self.teacher, self.site, self.now, timeutils.local_today(self.now))
        names = [line.student for line in context["today_lines"] + context["tomorrow_lines"]]
        self.assertNotIn("Inconnu Martin", names)

    def test_recapitulatif_annonce_la_confirmation_pas_la_creation(self):
        booking = self.book()
        expired = self.book(slot=self.slot.replace(hour=10), email="robot@example.invalid",
                            student_first_name="Jamais")
        confirmation.confirm(booking_id=booking.pk, now=self.now)
        confirmation.expire_overdue(now=expired.confirm_by)
        changes = services._recent_changes(self.teacher, timeutils.now() + dt.timedelta(seconds=1))
        self.assertEqual([change.label for change in changes], ["Nouvelle réservation"])
        self.assertNotIn("Jamais", " ".join(change.student for change in changes))


class PurgeAndErasureTests(ConfirmationTestCase):
    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()
        confirmation.expire_overdue(now=self.booking.confirm_by)

    def test_reservation_expiree_anonymisee_apres_trente_jours(self):
        cancelled_at = Booking.objects.get(pk=self.booking.pk).cancelled_at
        services.purge_old_data(now=cancelled_at + dt.timedelta(days=29))
        self.assertIsNone(Booking.objects.get(pk=self.booking.pk).anonymized_at)
        services.purge_old_data(now=cancelled_at + dt.timedelta(days=31))
        booking = Booking.objects.get(pk=self.booking.pk)
        self.assertIsNotNone(booking.anonymized_at)
        self.assertNotIn("Robot", booking.student_last_name)
        self.assertFalse(PersonalLink.objects.filter(booking=booking).exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=booking).exists())

    def test_une_reservation_confirmee_garde_la_duree_normale(self):
        other = self.book(slot=self.slot.replace(hour=10), email="vraie@example.invalid")
        confirmation.confirm(booking_id=other.pk, now=self.now)
        services.purge_old_data(now=self.now + dt.timedelta(days=31))
        self.assertIsNone(Booking.objects.get(pk=other.pk).anonymized_at)

    def test_effacement_annule_une_reservation_en_attente(self):
        pending = self.book(slot=self.slot.replace(hour=10), email="efface@example.invalid")
        services.erase_personal_data(email="efface@example.invalid", cancel_future=True)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(pending.anonymized_at)

    def test_effacement_refuse_sans_option_pour_une_reservation_en_attente(self):
        self.book(slot=self.slot.replace(hour=10), email="efface@example.invalid")
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data(email="efface@example.invalid")


class ReportsTests(ConfirmationTestCase):
    """Les réservations non confirmées sont comptées à part et ne faussent pas les rapports existants."""

    def setUp(self):
        super().setUp()
        self.enable()
        self.confirmed = self.book(slot=self.slot.replace(hour=9), email="a@example.invalid")
        confirmation.confirm(booking_id=self.confirmed.pk, now=self.now)
        self.expired = self.book(slot=self.slot.replace(hour=10), email="b@example.invalid")
        confirmation.expire_overdue(now=self.expired.confirm_by)
        self.pending = self.book(slot=self.slot.replace(hour=11), email="c@example.invalid")
        self.dropped = self.book(slot=self.slot.replace(hour=12), email="d@example.invalid")
        cancel_booking(booking_id=self.dropped.pk, expected_version=None, actor=Actor.staff(make_user("manager")))
        self.ordinary = make_booking(self.teacher, self.slot.replace(hour=13), email="e@example.invalid")
        day = timeutils.to_local(self.slot).date()
        self.filters = queries.Filters(first_day=day, last_day=day, teacher_ids=frozenset({self.teacher.pk}))

    def test_rapports_existants_sans_les_non_confirmees(self):
        ids = set(queries.filtered_bookings(self.filters, self.now, all_statuses=True).values_list("pk", flat=True))
        self.assertEqual(ids, {self.confirmed.pk, self.ordinary.pk})
        counts = queries.aggregate(queries.filtered_bookings(self.filters, self.now), [], self.now)[0]
        self.assertEqual((counts["total"], counts["cancelled"]), (2, 0))
        rows = queries.cancellations_by_teacher(self.filters, self.now)
        self.assertEqual((rows[0]["total"], rows[0]["cancelled"]), (2, 0))

    def test_rapport_confirmation(self):
        row = confirmation_report.confirmation_rows(self.filters)[0]
        self.assertEqual(
            {name: row[name] for name in confirmation_report.COUNTERS},
            {"total": 4, "confirmed": 1, "expired": 1, "cancelled": 1, "pending": 1},
        )
        from reports.standard import BY_SLUG, ReportContext

        result = BY_SLUG["confirmations"].build(ReportContext(filters=self.filters, now=self.now))
        total = result.tables[0].total
        self.assertAlmostEqual(total["rate"], 100 / 3, places=3)
        self.assertEqual(result.kpis[0].label, "Taux de confirmation")
