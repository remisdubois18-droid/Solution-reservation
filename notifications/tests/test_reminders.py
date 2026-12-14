"""Rappels aux familles : fenêtre, pas de rappel rétroactif, déplacement, déduplication, heure d'été (EF-16)."""

import datetime as dt
import re
from io import StringIO
from unittest import mock

from django.core.management import call_command

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink
from core.services import tokens
from core.services.booking import Actor, move_booking
from core.tests.factories import make_teacher, make_user
from notifications import services
from notifications.tests.helpers import NotificationTestCase, hold_advisory_lock, paris

UTC = dt.timezone.utc


def reminders():
    return OutboundEmail.objects.filter(kind="family_reminder")


class ReminderWindowTests(NotificationTestCase):
    def test_rappel_mis_en_file_pour_un_rendez_vous_dans_la_fenetre(self):
        booking = self.booking_in(20)
        report = services.queue_reminders()
        self.assertEqual(report.queued, 1)
        email = reminders().get()
        self.assertEqual(email.booking, booking)
        self.assertEqual(email.to_address, booking.email)
        self.assertEqual(email.status, OutboundEmail.Status.PENDING)
        start = booking.starts_at.astimezone(UTC).isoformat()
        self.assertRegex(email.dedupe_key, rf"^reminder:{booking.pk}:{re.escape(start)}:[0-9a-f]{{8}}$")
        self.assertEqual(email.dedupe_key, services.reminder_key(booking))

    def test_contenu_du_rappel(self):
        booking = self.booking_in(20)
        services.queue_reminders()
        email = reminders().get()
        local = timeutils.to_local(booking.starts_at)
        day = timeutils.format_day(local.date())
        self.assertEqual(email.subject, f"Rappel : rendez-vous le {day} à {timeutils.format_time(booking.starts_at)}")
        self.assertIn("Nous vous rappelons votre rendez-vous", email.body_text)
        self.assertIn("Élève : Léa Dupont", email.body_text)
        self.assertIn("Professeur : Alice Martin", email.body_text)
        self.assertIn(f"Référence : {booking.reference}", email.body_text)
        # Le lien personnel est celui du rendez-vous (et il n'en crée pas un second à chaque passage).
        self.assertIn(tokens.link_url(tokens.current_token(booking)), email.body_text)

    def test_le_gabarit_sait_si_la_famille_peut_encore_annuler_en_ligne(self):
        """Le contexte du rappel indique si le délai limite de modification est dépassé."""
        self.booking_in(20)
        with mock.patch("notifications.services.mail.enqueue", wraps=services.mail.enqueue) as enqueue:
            services.queue_reminders()
            self.assertTrue(enqueue.call_args.args[2]["can_change"])  # pas de délai limite : modifiable
            reminders().delete()
            self.site.family_cutoff_hours = 48
            self.site.save()
            services.queue_reminders()
            self.assertFalse(enqueue.call_args.args[2]["can_change"])  # délai limite 48 h > 20 h restantes

    def test_hors_fenetre_pas_de_rappel_puis_rappel_quand_elle_s_ouvre(self):
        self.booking_in(30)
        self.assertEqual(services.queue_reminders().queued, 0)
        self.assertEqual(services.queue_reminders(now=self.now + dt.timedelta(hours=7)).queued, 1)

    def test_delai_parametrable(self):
        self.set_reminder_hours(48)
        self.booking_in(40)
        self.assertEqual(services.queue_reminders().queued, 1)

    def test_rappels_desactives(self):
        self.set_reminder_hours(0)
        self.booking_in(10)
        report = services.queue_reminders()
        self.assertTrue(report.disabled)
        self.assertEqual(reminders().count(), 0)

    def test_rendez_vous_passe_annule_ou_deja_traite_ignores(self):
        self.booking_in(-1)
        self.booking_in(5, status=Booking.Status.CANCELLED)
        self.booking_in(6, status=Booking.Status.ATTENDED)
        self.booking_in(7, status=Booking.Status.ABSENT)
        self.assertEqual(services.queue_reminders().queued, 0)

    def test_rendez_vous_anonymise_ignore(self):
        booking = self.booking_in(10)
        Booking.objects.filter(pk=booking.pk).update(anonymized_at=self.now)
        self.assertEqual(services.queue_reminders().queued, 0)

    def test_rendez_vous_sans_adresse_ignore(self):
        self.booking_in(10, email="")
        self.assertEqual(services.queue_reminders().queued, 0)
        self.assertEqual(reminders().count(), 0)

    def test_plusieurs_professeurs_plusieurs_familles(self):
        other = make_teacher("Bruno Petit")
        self.booking_in(5)
        self.booking_in(6, teacher=other, email="autre@example.invalid")
        self.assertEqual(services.queue_reminders().queued, 2)
        self.assertEqual(
            set(reminders().values_list("to_address", flat=True)),
            {"famille.dupont@example.invalid", "autre@example.invalid"},
        )


class ReminderNotRetroactiveTests(NotificationTestCase):
    """Pas de rappel si le rendez-vous a été pris (ou déplacé) après le moment du rappel."""

    def test_reserve_apres_le_moment_du_rappel_pas_de_rappel(self):
        # Rendez-vous dans 20 h, pris il y a 2 h : le rappel aurait dû partir il y a 4 h.
        self.booking_in(20, created=self.now - dt.timedelta(hours=2))
        report = services.queue_reminders()
        self.assertEqual((report.queued, report.too_late), (0, 1))
        self.assertEqual(reminders().count(), 0)

    def test_reserve_avant_le_moment_du_rappel_rappel_envoye(self):
        # Pris il y a 5 h, le rappel était dû il y a 4 h : la famille doit être rappelée.
        self.booking_in(20, created=self.now - dt.timedelta(hours=5))
        self.assertEqual(services.queue_reminders().queued, 1)

    def test_reserve_la_veille_pour_le_lendemain_rappel_a_l_ouverture_de_la_fenetre(self):
        booking = self.booking_in(30, created=self.now - dt.timedelta(hours=1))
        self.assertEqual(services.queue_reminders().queued, 0)  # fenêtre pas encore ouverte
        self.assertEqual(services.queue_reminders(now=booking.starts_at - dt.timedelta(hours=24)).queued, 1)

    def test_deplace_apres_le_moment_du_rappel_pas_de_rappel(self):
        booking = self.booking_in(20)
        BookingEvent.objects.create(
            booking=booking,
            at=self.now - dt.timedelta(hours=1),
            actor_type=BookingEvent.ActorType.STAFF,
            action=BookingEvent.Action.MOVED,
        )
        report = services.queue_reminders()
        self.assertEqual((report.queued, report.too_late), (0, 1))

    def test_deplace_bien_avant_le_moment_du_rappel_rappel_envoye(self):
        booking = self.booking_in(20)
        BookingEvent.objects.create(
            booking=booking,
            at=self.now - dt.timedelta(days=2),
            actor_type=BookingEvent.ActorType.STAFF,
            action=BookingEvent.Action.MOVED,
        )
        self.assertEqual(services.queue_reminders().queued, 1)

    def test_les_autres_evenements_ne_comptent_pas_comme_un_deplacement(self):
        booking = self.booking_in(20)
        BookingEvent.objects.create(
            booking=booking,
            at=self.now - dt.timedelta(minutes=5),
            actor_type=BookingEvent.ActorType.STAFF,
            action=BookingEvent.Action.UPDATED,
        )
        self.assertEqual(services.queue_reminders().queued, 1)

    def test_dernier_deplacement_seul_compte(self):
        booking = self.booking_in(20)
        for age in (dt.timedelta(days=5), dt.timedelta(hours=1)):
            BookingEvent.objects.create(
                booking=booking,
                at=self.now - age,
                actor_type=BookingEvent.ActorType.STAFF,
                action=BookingEvent.Action.MOVED,
            )
        self.assertEqual(services.queue_reminders().queued, 0)


class ReminderMoveTests(NotificationTestCase):
    """Avec le vrai service de déplacement."""

    def setUp(self):
        super().setUp()
        # Ouvert tous les jours de 8 h à 20 h : n'importe quel horaire plein du jour convient.
        self.teacher = make_teacher(
            "Alice Martin", duration=30, windows=tuple((day, "08:00", "20:00") for day in range(7))
        )
        self.agent = Actor.staff(make_user())

    def hour_slot(self, days_ahead, hour):
        day = timeutils.local_today() + dt.timedelta(days=days_ahead)
        return timeutils.aware(day, dt.time(hour, 0))

    def test_deplacement_annule_l_ancien_rappel_et_replanifie_le_nouveau(self):
        old_start = self.hour_slot(2, 10)
        booking = self.booking_at(old_start, teacher=self.teacher)
        now = old_start - dt.timedelta(hours=5)  # dans la fenêtre de rappel de l'ancien horaire
        self.assertEqual(services.queue_reminders(now=now).queued, 1)
        old_reminder = reminders().get()

        new_start = self.hour_slot(2, 15)
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=new_start,
            expected_version=booking.version,
            actor=self.agent,
            now=now,
        )
        old_reminder.refresh_from_db()
        self.assertEqual(old_reminder.status, OutboundEmail.Status.CANCELLED)

        # Déplacé « maintenant », 10 h avant le nouvel horaire : la famille vient de recevoir l'e-mail de
        # déplacement, le moment du rappel (24 h avant) est dépassé, il n'y a rien à rappeler.
        move_events = BookingEvent.objects.filter(booking=moved, action=BookingEvent.Action.MOVED)
        move_events.update(at=now)
        report = services.queue_reminders(now=now)
        self.assertEqual((report.queued, report.too_late), (0, 1))

        # Si le déplacement date de plusieurs jours, le nouvel horaire reçoit son propre rappel.
        move_events.update(at=now - dt.timedelta(days=4))
        self.assertEqual(services.queue_reminders(now=now).queued, 1)
        new_reminder = reminders().exclude(pk=old_reminder.pk).get()
        self.assertEqual(new_reminder.dedupe_key, services.reminder_key(moved))
        self.assertNotEqual(new_reminder.dedupe_key, old_reminder.dedupe_key)
        self.assertIn("15:00", new_reminder.body_text)

    def test_deplacement_loin_de_l_echeance_le_rappel_sera_envoye_a_l_heure(self):
        old_start = self.hour_slot(3, 10)
        booking = self.booking_at(old_start, teacher=self.teacher)
        now = old_start - dt.timedelta(days=2)  # hors fenêtre : aucun rappel encore en file
        new_start = self.hour_slot(4, 15)
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=new_start,
            expected_version=booking.version,
            actor=self.agent,
            now=now,
        )
        BookingEvent.objects.filter(booking=moved, action=BookingEvent.Action.MOVED).update(at=now)
        self.assertEqual(services.queue_reminders(now=now).queued, 0)  # pas encore dans la fenêtre
        opening = new_start - dt.timedelta(hours=24)
        self.assertEqual(services.queue_reminders(now=opening).queued, 1)


class ReminderDeduplicationTests(NotificationTestCase):
    def test_un_seul_rappel_par_horaire(self):
        self.booking_in(10)
        services.queue_reminders()
        report = services.queue_reminders()
        self.assertEqual((report.queued, report.already_queued), (0, 1))
        self.assertEqual(reminders().count(), 1)

    def test_pas_de_nouveau_rappel_apres_envoi(self):
        self.booking_in(10)
        services.queue_reminders()
        services.send_pending_emails()
        self.assertEqual(services.queue_reminders().queued, 0)
        self.assertEqual(reminders().count(), 1)

    def test_pas_de_nouveau_rappel_apres_annulation_de_la_file(self):
        """Un rappel neutralisé après une restauration n'est pas recréé (il est peut-être déjà parti)."""
        self.booking_in(10)
        services.queue_reminders()
        reminders().update(status=OutboundEmail.Status.CANCELLED)
        self.assertEqual(services.queue_reminders().queued, 0)

    def test_le_lien_personnel_n_est_pas_regenere_a_chaque_passage(self):
        booking = self.booking_in(10)
        services.queue_reminders()
        services.queue_reminders()
        self.assertEqual(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).count(), 1)

    def test_deux_horaires_deux_rappels(self):
        booking = self.booking_in(10)
        services.queue_reminders()
        later = dt.timedelta(hours=2)
        Booking.objects.filter(pk=booking.pk).update(
            starts_at=booking.starts_at + later, ends_at=booking.ends_at + later
        )
        reminders().update(status=OutboundEmail.Status.CANCELLED)  # ce que fait le service de déplacement
        self.assertEqual(services.queue_reminders().queued, 1)
        self.assertEqual(reminders().count(), 2)


class ReminderDryRunAndLockTests(NotificationTestCase):
    def test_mode_essai_n_ecrit_rien(self):
        booking = self.booking_in(10)
        report = services.queue_reminders(dry_run=True)
        self.assertEqual(report.queued, 1)
        self.assertEqual(OutboundEmail.objects.count(), 0)
        self.assertEqual(PersonalLink.objects.filter(booking=booking).count(), 0)

    def test_verrou_deja_pris(self):
        self.booking_in(10)
        hold_advisory_lock(self, services.LOCK_QUEUE)
        report = services.queue_reminders()
        self.assertTrue(report.locked)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_commande(self):
        self.booking_in(10)
        self.booking_in(30)
        out = StringIO()
        call_command("schedule_reminders", stdout=out)
        self.assertIn("1 mis en file", out.getvalue())
        out = StringIO()
        call_command("schedule_reminders", "--dry-run", stdout=out)
        self.assertIn("Mode essai", out.getvalue())
        self.assertIn("1 déjà préparés", out.getvalue())

    def test_commande_rappels_desactives(self):
        self.set_reminder_hours(0)
        out = StringIO()
        call_command("schedule_reminders", stdout=out)
        self.assertIn("désactivés", out.getvalue())


class ReminderDaylightSavingTests(NotificationTestCase):
    """Le délai est un nombre d'heures écoulées : il ne dépend pas du passage à l'heure d'été ou d'hiver."""

    def booking_on(self, start):
        # Créé bien avant, à une date fixe : « maintenant » est ici une heure injectée.
        return self.booking_at(start, created=start - dt.timedelta(days=10))

    def test_passage_a_l_heure_d_ete_dernier_dimanche_de_mars(self):
        # Dimanche 29 mars 2026, 10 h à Paris = 08 h UTC (heure d'été, UTC+2). La veille, Paris est en UTC+1.
        start = paris(2026, 3, 29, 10, 0)
        self.assertEqual(start.astimezone(UTC), dt.datetime(2026, 3, 29, 8, 0, tzinfo=UTC))
        booking = self.booking_on(start)

        # 24 h écoulées avant = samedi 08 h UTC (9 h à Paris), et non samedi 10 h à Paris (= 09 h UTC).
        before = dt.datetime(2026, 3, 28, 7, 59, tzinfo=UTC)
        self.assertEqual(services.queue_reminders(now=before).queued, 0)
        opening = dt.datetime(2026, 3, 28, 8, 0, tzinfo=UTC)
        self.assertEqual(services.queue_reminders(now=opening).queued, 1)

        email = reminders().get()
        self.assertIn("dimanche 29 mars 2026 à 10:00", email.subject)
        self.assertIn("Horaire : 10:00 – 10:30", email.body_text)
        self.assertEqual(booking.starts_at, start)

    def test_passage_a_l_heure_d_hiver_dernier_dimanche_d_octobre(self):
        # Dimanche 25 octobre 2026, 10 h à Paris = 09 h UTC (heure d'hiver, UTC+1). La veille, Paris est en UTC+2.
        start = paris(2026, 10, 25, 10, 0)
        self.assertEqual(start.astimezone(UTC), dt.datetime(2026, 10, 25, 9, 0, tzinfo=UTC))
        self.booking_on(start)

        before = dt.datetime(2026, 10, 24, 8, 59, tzinfo=UTC)
        self.assertEqual(services.queue_reminders(now=before).queued, 0)
        opening = dt.datetime(2026, 10, 24, 9, 0, tzinfo=UTC)  # samedi 11 h à Paris
        self.assertEqual(services.queue_reminders(now=opening).queued, 1)

        email = reminders().get()
        self.assertIn("dimanche 25 octobre 2026 à 10:00", email.subject)

    def test_rendez_vous_pendant_l_heure_repetee_de_la_nuit_d_octobre(self):
        # 2 h 30 le 25 octobre 2026 : cette heure existe deux fois ; la première est en heure d'été (00 h 30 UTC).
        start = paris(2026, 10, 25, 2, 30)
        self.booking_on(start)
        opening = start.astimezone(UTC) - dt.timedelta(hours=24)
        self.assertEqual(services.queue_reminders(now=opening).queued, 1)
        self.assertIn("02:30", reminders().get().subject)

    def test_cle_de_deduplication_identique_quel_que_soit_le_fuseau_de_lecture(self):
        booking = self.booking_on(paris(2026, 3, 29, 10, 0))
        in_paris = Booking(pk=booking.pk, starts_at=paris(2026, 3, 29, 10, 0), email=booking.email)
        self.assertEqual(services.reminder_key(booking), services.reminder_key(in_paris))
        self.assertIn("2026-03-29T08:00:00+00:00:", services.reminder_key(booking))


class ReminderHardeningTests(NotificationTestCase):
    """Corrections de la revue : délai dépassé, lien révoqué durable, adresse corrigée."""

    def _booking(self):
        from core.models import SiteSettings
        from core.services.booking import StudentInput, create_booking
        from core.tests.factories import make_teacher

        self.site = SiteSettings.load()
        self.site.reminder_hours = 24
        self.site.family_cutoff_hours = 6
        self.site.contact_phone = "04 70 00 00 00"
        self.site.save()
        teacher = make_teacher(windows=tuple((d, "08:00", "20:00") for d in range(7)))
        created = paris(2026, 4, 1, 9, 0)
        booking, _ = create_booking(
            teacher_id=teacher.pk,
            starts_at=paris(2026, 4, 7, 10, 0),
            student=StudentInput("Dupont", "Léa", "famille@example.invalid", "Piano"),
            now=created,
        )
        # created_at est posé automatiquement à l'instant réel : on le recule pour simuler une réservation ancienne.
        Booking.objects.filter(pk=booking.pk).update(created_at=created)
        booking.refresh_from_db()
        return booking

    def _reminder_body(self, booking, now):
        services.queue_reminders(now=now)
        return OutboundEmail.objects.get(booking=booking, kind="family_reminder").body_text

    def test_delai_depasse_ne_propose_plus_d_annuler_en_ligne(self):
        booking = self._booking()
        body = self._reminder_body(booking, paris(2026, 4, 7, 5, 0))  # 5 h avant : délai limite de 6 h dépassé
        self.assertIn("délai pour modifier ou annuler", body)
        self.assertNotIn("/rendez-vous/", body)
        self.assertIn("04 70 00 00 00", body)

    def test_avant_le_delai_le_lien_est_propose(self):
        booking = self._booking()
        body = self._reminder_body(booking, paris(2026, 4, 6, 12, 0))
        self.assertIn("/rendez-vous/", body)

    def test_un_lien_revoque_n_est_pas_recree_par_le_rappel(self):
        from core.models import PersonalLink
        from core.services import tokens

        booking = self._booking()
        tokens.revoke_links(booking)
        body = self._reminder_body(booking, paris(2026, 4, 6, 12, 0))
        self.assertNotIn("/rendez-vous/", body)
        self.assertEqual(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).count(), 0)
        self.assertIn("En cas d'empêchement, contactez le conservatoire au 04 70 00 00 00.", body)

    def test_adresse_corrigee_le_rappel_part_vers_la_nouvelle_adresse(self):
        from core.services.booking import Actor, update_booking
        from core.tests.factories import make_user

        booking = self._booking()
        services.queue_reminders(now=paris(2026, 4, 6, 12, 0))
        old = OutboundEmail.objects.get(booking=booking, kind="family_reminder")
        self.assertEqual(old.to_address, "famille@example.invalid")
        update_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=Actor.staff(make_user("manager", contacts="all")),
            changes={"email": "nouvelle@example.invalid"},
            allow_contacts=True,
        )
        old.refresh_from_db()
        self.assertEqual(old.status, OutboundEmail.Status.CANCELLED)  # ne partira plus à l'ancienne adresse
        services.queue_reminders(now=paris(2026, 4, 6, 12, 5))
        new = OutboundEmail.objects.get(booking=booking, kind="family_reminder", to_address="nouvelle@example.invalid")
        self.assertEqual(new.status, OutboundEmail.Status.PENDING)
