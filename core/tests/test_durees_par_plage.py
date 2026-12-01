"""Durées différentes selon les heures (version 0.7.0-rc2).

Demande du propriétaire : rendez-vous de 30 minutes en général, mais tous les mardis de 9:00 à 12:00 des créneaux de
15 minutes, puis de 14:00 à 16:00 des créneaux d'une heure. Chaque horaire habituel et chaque ouverture ponctuelle a sa
durée (vide : celle du professeur) ; les plages d'un jour ne sont fusionnées en blocs que si elles se touchent ou se
chevauchent ET ont la même durée ; chaque bloc a une seule grille, à sa durée, à partir de son début. Données anciennes
où deux durées se chevauchent : la plage qui commence la première garde ses heures, l'autre commence à sa fin (à début
égal, l'horaire habituel l'emporte). Heure figée, données fictives.
"""

import datetime as dt
import itertools

from django.db import IntegrityError, transaction
from django.test import TestCase

from core import timeutils
from core.models import AvailabilityException, Booking, OutboundEmail, StaffUser, WeeklyAvailability
from core.services import availability, booking, priority
from core.services.booking import Actor, StudentInput
from core.tests.factories import make_booking, make_teacher, make_user

UTC = dt.timezone.utc
TUESDAY = dt.date(2026, 12, 8)
NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))
MARCH_CHANGE = dt.date(2027, 3, 28)  # dimanche du passage à l'heure d'été (02:00 → 03:00)
OCTOBER_CHANGE = dt.date(2027, 10, 31)  # dimanche du passage à l'heure d'hiver (03:00 → 02:00)


def at(day, hour, minute=0):
    return timeutils.aware(day, dt.time(hour, minute))


def weekly(teacher, day, start, end, duration=None, **extra):
    return WeeklyAvailability.objects.create(
        teacher=teacher, weekday=day.weekday(), start_time=dt.time(*start), end_time=dt.time(*end), duration=duration,
        **extra,
    )


def opening(teacher, day, start, end, duration=None, priority_flag=False, end_day=None):
    return AvailabilityException.objects.create(
        teacher=teacher,
        kind=AvailabilityException.Kind.OPEN,
        starts_at=at(day, *start),
        ends_at=at(end_day or day, *end),
        duration=duration,
        priority=priority_flag,
    )


def owner_example():
    """Le professeur de l'exemple du propriétaire : 30 minutes en général ; le mardi 9:00-12:00 en 15 minutes et
    14:00-16:00 en 1 heure."""
    teacher = make_teacher(duration=30, windows=())
    weekly(teacher, TUESDAY, (9, 0), (12, 0), duration=15)
    weekly(teacher, TUESDAY, (14, 0), (16, 0), duration=60)
    return teacher


class GridCase(TestCase):
    def slots(self, teacher, day, **kwargs):
        options = {"now": NOW, "enforce_horizon": False, "include_replaceable": True, **kwargs}
        return availability.free_slots_by_day(teacher, day, day, **options)[day]

    def summary(self, slots):
        """« 09:00/15 » : début et durée de chaque créneau."""
        return [f"{slot.start_label}/{slot.duration}" for slot in slots]

    def assertNoOverlap(self, slots):
        ordered = sorted(slots, key=lambda slot: slot.starts_at.astimezone(UTC))
        for before, after in itertools.pairwise(ordered):
            self.assertLessEqual(before.ends_at.astimezone(UTC), after.starts_at.astimezone(UTC))


class GridByBlockTests(GridCase):
    def test_exemple_du_proprietaire(self):
        slots = self.slots(owner_example(), TUESDAY)
        morning = [f"{hour:02d}:{minute:02d}/15" for hour in (9, 10, 11) for minute in (0, 15, 30, 45)]
        self.assertEqual(self.summary(slots), morning + ["14:00/60", "15:00/60"])
        self.assertNoOverlap(slots)

    def test_les_autres_jours_gardent_la_duree_habituelle(self):
        teacher = owner_example()
        wednesday = TUESDAY + dt.timedelta(days=1)
        weekly(teacher, wednesday, (14, 0), (15, 0))
        self.assertEqual(self.summary(self.slots(teacher, wednesday)), ["14:00/30", "14:30/30"])

    def test_blocs_qui_se_touchent_avec_des_durees_differentes(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (9, 0), (12, 0), duration=15)
        weekly(teacher, TUESDAY, (12, 0), (13, 0), duration=60)
        slots = self.slots(teacher, TUESDAY)
        self.assertEqual(self.summary(slots)[-2:], ["11:45/15", "12:00/60"])
        self.assertEqual(len(slots), 13)
        self.assertNoOverlap(slots)

    def test_horaire_habituel_et_creneaux_ponctuels_de_durees_differentes(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (16, 0))
        opening(teacher, TUESDAY, (16, 0), (17, 30), duration=45)
        # Deux blocs : la grille de 45 minutes part de 16:00, pas de 14:00.
        self.assertEqual(
            self.summary(self.slots(teacher, TUESDAY)),
            ["14:00/30", "14:30/30", "15:00/30", "15:30/30", "16:00/45", "16:45/45"],
        )

    def test_creneaux_prioritaires_avec_leur_propre_duree(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (15, 0))
        opening(teacher, TUESDAY, (15, 0), (16, 0), duration=20, priority_flag=True)
        slots = self.slots(teacher, TUESDAY)
        self.assertEqual(self.summary(slots), ["14:00/30", "14:30/30", "15:00/20", "15:20/20", "15:40/20"])
        self.assertEqual([slot.priority for slot in slots], [False, False, True, True, True])

    def test_meme_duree_explicite_ou_habituelle_forment_un_seul_bloc(self):
        teacher = make_teacher(duration=40, windows=())
        weekly(teacher, TUESDAY, (14, 0), (15, 0))
        opening(teacher, TUESDAY, (15, 0), (16, 0), duration=40)  # même durée, écrite : un seul bloc
        self.assertEqual(self.summary(self.slots(teacher, TUESDAY)), ["14:00/40", "14:40/40", "15:20/40"])

    def test_duree_imposee_par_l_appelant(self):
        """Glisser-déposer d'un rendez-vous de 30 minutes : sa durée est gardée, découpée depuis le début du bloc."""
        teacher = owner_example()
        options = {"now": NOW, "enforce_horizon": False}
        self.assertIsNotNone(availability.find_slot(teacher, at(TUESDAY, 9, 30), duration=30, **options))
        self.assertIsNone(availability.find_slot(teacher, at(TUESDAY, 9, 15), duration=30, **options))
        self.assertEqual(availability.find_slot(teacher, at(TUESDAY, 9, 15), **options).duration, 15)

    def test_heures_d_ouverture_fusionnees_quelle_que_soit_la_duree(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (9, 0), (12, 0), duration=15)
        weekly(teacher, TUESDAY, (12, 0), (13, 0), duration=60)
        hours = availability.opening_hours_by_day(teacher, TUESDAY, TUESDAY)[TUESDAY]
        self.assertEqual(hours, [(at(TUESDAY, 9).astimezone(UTC), at(TUESDAY, 13).astimezone(UTC))])
        blocks = availability.blocks_by_day(teacher, TUESDAY, TUESDAY)[TUESDAY]
        self.assertEqual([block.minutes for block in blocks], [15, 60])
        self.assertEqual(availability.block_at(blocks, at(TUESDAY, 12, 30)).minutes, 60)
        self.assertIsNone(availability.block_at(blocks, at(TUESDAY, 13, 0)))

    def test_jour_du_passage_a_l_heure_d_ete(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, MARCH_CHANGE, (1, 0), (4, 0), duration=60)
        weekly(teacher, MARCH_CHANGE, (4, 0), (5, 0), duration=15)
        slots = self.slots(teacher, MARCH_CHANGE)
        # 01:00-04:00 ne dure que 2 heures réelles (02:00-03:00 n'existe pas) : 01:00 puis 03:00, d'une heure chacun.
        self.assertEqual(self.summary(slots), ["01:00/60", "03:00/60", "04:00/15", "04:15/15", "04:30/15", "04:45/15"])
        self.assertNoOverlap(slots)

    def test_jour_du_passage_a_l_heure_d_hiver(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, OCTOBER_CHANGE, (1, 0), (4, 0), duration=60)
        weekly(teacher, OCTOBER_CHANGE, (4, 0), (4, 30), duration=15)
        slots = self.slots(teacher, OCTOBER_CHANGE)
        # 01:00-04:00 dure 4 heures réelles : 02:00 existe deux fois (+02:00 puis +01:00).
        self.assertEqual(
            self.summary(slots), ["01:00/60", "02:00/60", "02:00/60", "03:00/60", "04:00/15", "04:15/15"]
        )
        self.assertEqual([slot.starts_at.utcoffset() for slot in slots[1:3]], [dt.timedelta(hours=2), dt.timedelta(hours=1)])
        self.assertNoOverlap(slots)


class LegacyConflictTests(GridCase):
    """Données anciennes ou importées où deux durées se chevauchent : règle déterministe, jamais deux créneaux qui se
    recouvrent."""

    def test_la_plage_qui_commence_la_premiere_garde_ses_heures(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (16, 0))
        opening(teacher, TUESDAY, (15, 0), (17, 0), duration=60)
        # L'ouverture commence à la fin des horaires habituels : 16:00-17:00.
        self.assertEqual(
            self.summary(self.slots(teacher, TUESDAY)), ["14:00/30", "14:30/30", "15:00/30", "15:30/30", "16:00/60"]
        )

    def test_ouverture_qui_commence_avant(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (16, 0))
        opening(teacher, TUESDAY, (13, 0), (15, 0), duration=60)
        self.assertEqual(self.summary(self.slots(teacher, TUESDAY)), ["13:00/60", "14:00/60", "15:00/30", "15:30/30"])

    def test_a_debut_egal_l_horaire_habituel_l_emporte(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (16, 0))
        inside = opening(teacher, TUESDAY, (14, 0), (15, 0), duration=60)
        self.assertEqual(self.summary(self.slots(teacher, TUESDAY)), ["14:00/30", "14:30/30", "15:00/30", "15:30/30"])
        inside.delete()
        opening(teacher, TUESDAY, (14, 0), (17, 0), duration=60)
        self.assertEqual(
            self.summary(self.slots(teacher, TUESDAY)), ["14:00/30", "14:30/30", "15:00/30", "15:30/30", "16:00/60"]
        )

    def test_deux_horaires_habituels_de_durees_differentes(self):
        teacher = make_teacher(duration=30, windows=())
        first = weekly(teacher, TUESDAY, (9, 0), (11, 0), duration=15)
        second = weekly(teacher, TUESDAY, (10, 0), (12, 0), duration=60)
        self.assertEqual(self.summary(self.slots(teacher, TUESDAY))[-2:], ["10:45/15", "11:00/60"])
        conflicts = availability.duration_conflicts(teacher, NOW)
        self.assertEqual(set(conflicts.weekly), {first.pk, second.pk})
        clash = conflicts.weekly[second.pk][0]
        self.assertEqual((clash.kept.pk, clash.cut.pk), (first.pk, second.pk))

    def test_aucun_chevauchement_quelles_que_soient_les_heures_et_les_durees(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (16, 0), duration=20)
        quarter_hours = [(hour, minute) for hour in range(13, 18) for minute in (0, 30)]
        for duration in (15, 45, None):
            for start, end in itertools.combinations(quarter_hours, 2):
                with self.subTest(duration=duration, start=start, end=end):
                    item = opening(teacher, TUESDAY, start, end, duration=duration)
                    self.assertNoOverlap(self.slots(teacher, TUESDAY))
                    item.delete()


class ClashTests(GridCase):
    """Contrôle des formulaires : deux durées différentes sur les mêmes heures d'un même jour."""

    def clash(self, teacher, start, end, minutes, **kwargs):
        return availability.opening_duration_clash(
            teacher, at(TUESDAY, *start), at(TUESDAY, *end), minutes=minutes, **kwargs
        )

    def test_chevauchement_d_une_autre_duree(self):
        teacher = owner_example()
        found = self.clash(teacher, (14, 30), (15, 30), 30)
        self.assertEqual(found.proposed_minutes, 60)
        self.assertEqual([span.label for span in found.spans], ["de 14:00 à 16:00"])

    def test_toucher_seulement_est_permis(self):
        teacher = owner_example()
        self.assertIsNone(self.clash(teacher, (16, 0), (17, 0), 30))
        self.assertIsNone(self.clash(teacher, (12, 0), (14, 0), 45))

    def test_meme_duree_pas_de_conflit(self):
        self.assertIsNone(self.clash(owner_example(), (15, 0), (17, 0), 60))

    def test_deux_durees_deja_en_place_pas_de_proposition(self):
        found = self.clash(owner_example(), (11, 0), (15, 0), 30)
        self.assertIsNone(found.proposed_minutes)
        self.assertEqual([span.minutes for span in found.spans], [15, 60])

    def test_les_heures_de_meme_duree_comptent_parmi_les_durees_en_place(self):
        # Saisie de 11:00 à 15:00 en 15 minutes (ou en 1 heure) : les deux durées sont en place sur ces heures. Proposer
        # l'autre durée ferait tourner le formulaire en rond.
        teacher = owner_example()
        for minutes, other in ((15, 60), (60, 15)):
            with self.subTest(minutes=minutes):
                found = self.clash(teacher, (11, 0), (15, 0), minutes)
                self.assertIsNone(found.proposed_minutes)
                self.assertEqual(found.durations_in_place, {15, 60})
                self.assertEqual([span.minutes for span in found.spans], [other])
                self.assertEqual([span.minutes for span in found.same], [minutes])
                self.assertEqual(
                    [span.label for span in found.overlapped], ["de 09:00 à 12:00", "de 14:00 à 16:00"]
                )

    def test_heures_de_meme_duree_qui_touchent_seulement(self):
        # 11:00-15:00 en 1 heure touche le matin (fini à 11:00) sans le chevaucher : une seule durée en place.
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (9, 0), (11, 0), duration=60)
        weekly(teacher, TUESDAY, (14, 0), (16, 0), duration=15)
        found = self.clash(teacher, (11, 0), (15, 0), 60)
        self.assertEqual(found.proposed_minutes, 15)
        self.assertEqual(found.same, ())

    def test_l_ouverture_modifiee_ne_compte_pas(self):
        teacher = make_teacher(duration=30, windows=())
        item = opening(teacher, TUESDAY, (10, 0), (11, 0), duration=15)
        self.assertIsNotNone(self.clash(teacher, (10, 0), (11, 0), 30))
        self.assertIsNone(self.clash(teacher, (10, 0), (11, 0), 30, exclude_ids={item.pk}))

    def test_decoupage_avec_la_duree_de_l_ouverture(self):
        teacher = owner_example()
        # Même durée que l'après-midi : le découpage du bloc de 14:00 s'applique.
        problem = availability.opening_misalignment(teacher, at(TUESDAY, 15, 30), at(TUESDAY, 17, 0), duration=60)
        self.assertEqual(problem.proposed_label, "16:00 – 17:00")
        # Autre durée, qui touche seulement : son propre bloc, aucune contrainte.
        self.assertIsNone(
            availability.opening_misalignment(teacher, at(TUESDAY, 16, 0), at(TUESDAY, 16, 50), duration=25)
        )

    def test_ouvertures_signalees_sur_la_page(self):
        teacher = owner_example()
        clashing = opening(teacher, TUESDAY, (15, 0), (17, 0), duration=30)
        shifted = opening(teacher, TUESDAY, (11, 50), (12, 30), duration=15)  # prolonge le matin, hors de sa grille
        conflicts = availability.duration_conflicts(teacher, NOW)
        self.assertEqual(list(conflicts.openings), [clashing.pk])
        self.assertEqual(conflicts.openings[clashing.pk].proposed_minutes, 60)
        # Une ouverture en conflit de durée n'est pas signalée deux fois (découpage) ; l'autre, si.
        self.assertEqual([item.pk for item, _problem in availability.misaligned_openings(teacher, NOW)], [shifted.pk])

    def test_ce_que_voient_les_familles_sur_les_heures_en_conflit(self):
        # Créneaux prioritaires d'une heure, puis horaires habituels de 30 minutes sur les mêmes heures : à début égal,
        # les horaires habituels l'emportent. Le conflit le dit (offered) et sait que des horaires habituels en sont.
        teacher = make_teacher(duration=30, windows=())
        exam = opening(teacher, TUESDAY, (14, 0), (16, 0), duration=60, priority_flag=True)
        longer = opening(teacher, TUESDAY, (14, 0), (18, 0), duration=60)
        weekly(teacher, TUESDAY, (14, 0), (17, 0))
        conflicts = availability.duration_conflicts(teacher, NOW).openings
        clash = conflicts[exam.pk]
        self.assertTrue(clash.weekly)
        self.assertEqual([(span.label, span.minutes) for span in clash.offered], [("de 14:00 à 16:00", 30)])
        self.assertEqual(availability.offered_text(clash.offered), "des rendez-vous de 30 minutes")
        self.assertEqual(
            availability.offered_text(conflicts[longer.pk].offered),
            "des rendez-vous de 30 minutes de 14:00 à 17:00, puis d'une heure de 17:00 à 18:00",
        )
        # Même calcul que les créneaux proposés.
        self.assertEqual(self.summary(self.slots(teacher, TUESDAY))[-1], "17:00/60")

    def test_la_duree_habituelle_change_et_cree_un_conflit(self):
        teacher = make_teacher(duration=30, windows=())
        weekly(teacher, TUESDAY, (14, 0), (16, 0))  # durée habituelle
        opening(teacher, TUESDAY, (15, 0), (17, 0), duration=30)
        self.assertFalse(availability.duration_conflicts(teacher, NOW))
        teacher.default_duration = 45
        teacher.save(update_fields=["default_duration"])
        self.assertTrue(availability.duration_conflicts(teacher, NOW))


class DurationBoundsTests(TestCase):
    def test_la_base_refuse_une_duree_hors_bornes(self):
        teacher = make_teacher(windows=())
        for value in (4, 241):
            with self.subTest(value=value), self.assertRaises(IntegrityError), transaction.atomic():
                weekly(teacher, TUESDAY, (9, 0), (10, 0), duration=value)
            with self.subTest(value=value), self.assertRaises(IntegrityError), transaction.atomic():
                opening(teacher, TUESDAY, (9, 0), (10, 0), duration=value)
        self.assertEqual(weekly(teacher, TUESDAY, (9, 0), (10, 0), duration=5).slot_minutes(), 5)
        self.assertEqual(opening(teacher, TUESDAY, (11, 0), (12, 0)).slot_minutes(), 30)


class BookingDurationTests(TestCase):
    """Un rendez-vous dure la durée du créneau pris ; déplacé par la liste des créneaux, il prend le créneau d'arrivée
    tel qu'il est proposé ; déplacé dans l'agenda (glisser-déposer), il garde sa durée."""

    def setUp(self):
        self.teacher = owner_example()

    def book(self, start, **kwargs):
        created, _new = booking.create_booking(
            teacher_id=self.teacher.pk,
            starts_at=start,
            student=StudentInput("Durand", "Lou", "lou.durand@example.invalid", "Piano"),
            now=NOW,
            **kwargs,
        )
        return created

    def test_reservation_sur_un_creneau_de_quinze_minutes(self):
        created = self.book(at(TUESDAY, 9, 15))
        self.assertEqual((created.starts_at, created.ends_at), (at(TUESDAY, 9, 15), at(TUESDAY, 9, 30)))
        self.assertEqual(created.duration, 15)
        later = self.book(at(TUESDAY, 15, 0))
        self.assertEqual(later.duration, 60)

    def test_deplacement_par_la_liste_prend_le_creneau_d_arrivee(self):
        created = self.book(at(TUESDAY, 14, 0))  # 1 heure
        moved = booking.move_booking(
            booking_id=created.pk,
            new_starts_at=at(TUESDAY, 10, 45),
            expected_version=created.version,
            actor=Actor.family(),
            now=NOW,
            keep_duration=False,
        )
        self.assertEqual((moved.starts_at, moved.ends_at), (at(TUESDAY, 10, 45), at(TUESDAY, 11, 0)))
        event = moved.events.filter(action="moved").get()
        self.assertEqual(event.changes["après"]["ends_at"], at(TUESDAY, 11, 0).isoformat())

    def test_glisser_deposer_garde_la_duree(self):
        created = self.book(at(TUESDAY, 9, 0))  # 15 minutes
        moved = booking.move_booking(
            booking_id=created.pk,
            new_starts_at=at(TUESDAY, 14, 0),
            expected_version=created.version,
            actor=Actor.staff(make_user(role=StaffUser.Role.MANAGER)),
            now=NOW,
        )
        self.assertEqual((moved.starts_at, moved.ends_at), (at(TUESDAY, 14, 0), at(TUESDAY, 14, 15)))

    def test_demande_prioritaire_garde_la_duree_de_sa_demande(self):
        AvailabilityException.objects.create(
            teacher=self.teacher, kind=AvailabilityException.Kind.OPEN, starts_at=at(TUESDAY, 9),
            ends_at=at(TUESDAY, 12), duration=15, priority=True, replace_hours=48,
        )
        claim = make_booking(
            self.teacher, at(TUESDAY, 9, 30), minutes=15, status=Booking.Status.CLAIM, priority_answer=priority.YES,
            confirm_by=NOW + dt.timedelta(hours=2),
        )
        self.assertTrue(availability.claim_prospect(claim, NOW).possible)
        confirmed, outcome = booking.confirm_claim(booking_id=claim.pk, now=NOW)
        self.assertEqual(outcome, "confirmed")
        self.assertEqual(confirmed.duration, 15)


class MovedToAnotherTeacherMailTests(TestCase):
    """Rendez-vous déplacé par la liste des créneaux vers un autre professeur, sur un créneau d'une autre durée :
    l'avis au professeur qui le perd cite l'ancien horaire avec SA durée ; celui qui le reçoit, la nouvelle."""

    def test_chaque_avis_donne_la_duree_de_son_horaire(self):
        alice = make_teacher(duration=30, windows=())
        ines = make_teacher(duration=30, windows=())
        weekly(alice, TUESDAY, (14, 0), (17, 0))
        weekly(ines, TUESDAY, (14, 0), (16, 0), duration=60)
        item = make_booking(alice, at(TUESDAY, 14), minutes=30, status=Booking.Status.CONFIRMED)
        moved = booking.move_booking(
            booking_id=item.pk,
            new_starts_at=at(TUESDAY, 14),
            expected_version=item.version,
            actor=Actor.staff(make_user(role=StaffUser.Role.MANAGER)),
            new_teacher_id=ines.pk,
            now=NOW,
            keep_duration=False,
        )
        self.assertEqual(moved.duration, 60)
        lost = OutboundEmail.objects.get(to_address=alice.notification_email, kind="teacher_event")
        self.assertIn("Horaire : 14:00 – 14:30 (30 min)", lost.body_text)
        self.assertNotIn("(60 min)", lost.body_text)
        received = OutboundEmail.objects.get(to_address=ines.notification_email, kind="teacher_event")
        self.assertIn("Horaire : 14:00 – 15:00 (60 min)", received.body_text)
