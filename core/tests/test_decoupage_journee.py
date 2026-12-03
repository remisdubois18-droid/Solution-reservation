"""Découpage d'une journée : les créneaux proposés pour un professeur ne se chevauchent jamais.

Constat du 30 novembre 2026 (version 0.7.0-rc1) : chaque plage (horaires habituels, ouvertures ponctuelles) était
découpée à partir de son propre début. Horaires habituels 14:00-16:00 et ouverture prioritaire 14:15-15:15 donnaient
14:00-14:30, 14:15-14:45, 14:30-15:00… : des créneaux qui se recouvrent, alors qu'un professeur ne peut pas être à deux
endroits à la fois. Règle retenue (core.services.availability) : les plages d'un jour qui se chevauchent ou se touchent
sont fusionnées, puis chaque bloc continu est découpé à partir de son début (une seule grille), en temps réel (UTC) ;
un créneau est prioritaire si son début tombe dans une ouverture prioritaire. opening_misalignment propose à l'agent
des heures qui tombent sur ce découpage. Heure figée, données fictives.
"""

import datetime as dt
import itertools

from django.test import TestCase

from core import timeutils
from core.models import AvailabilityException, Booking, WeeklyAvailability
from core.services import availability, priority
from core.tests.factories import make_booking, make_teacher

UTC = dt.timezone.utc
TUESDAY = dt.date(2026, 12, 8)  # mardi
WEDNESDAY = dt.date(2026, 12, 9)
NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))
MARCH_CHANGE = dt.date(2027, 3, 28)  # dimanche du passage à l'heure d'été (02:00 → 03:00)
OCTOBER_CHANGE = dt.date(2027, 10, 31)  # dimanche du passage à l'heure d'hiver (03:00 → 02:00)


def at(day, hour, minute=0):
    return timeutils.aware(day, dt.time(hour, minute))


def opening(teacher, day, start, end, *, priority_flag=True, replace_hours=None):
    return AvailabilityException.objects.create(
        teacher=teacher,
        kind=AvailabilityException.Kind.OPEN,
        priority=priority_flag,
        replace_hours=replace_hours,
        starts_at=at(day, *start),
        ends_at=at(day, *end),
    )


class GridTestCase(TestCase):
    def slots(self, teacher, day, **kwargs):
        options = {"now": NOW, "enforce_horizon": False, "include_replaceable": True, **kwargs}
        return availability.free_slots_by_day(teacher, day, day, **options)[day]

    def labels(self, slots):
        """« 14:30* » pour un créneau prioritaire, « 14:00 » sinon."""
        return [slot.start_label + ("*" if slot.priority else "") for slot in slots]

    def assertNoOverlap(self, slots):
        ordered = sorted(slots, key=lambda slot: slot.starts_at.astimezone(UTC))
        for before, after in itertools.pairwise(ordered):
            self.assertLessEqual(
                before.ends_at.astimezone(UTC), after.starts_at.astimezone(UTC), f"{before.iso} chevauche {after.iso}"
            )

    def tuesday_teacher(self, duration=30):
        return make_teacher(duration=duration, windows=((TUESDAY.weekday(), "14:00", "16:00"),))


class SlotGridTests(GridTestCase):
    """Le calcul des créneaux (filet de sécurité : vaut aussi pour les données déjà enregistrées)."""

    def test_ouverture_alignee_rien_ne_change(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (14, 0), (15, 0))
        self.assertEqual(self.labels(self.slots(teacher, TUESDAY)), ["14:00*", "14:30*", "15:00", "15:30"])

    def test_ouverture_decalee_a_l_interieur_des_horaires(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (14, 15), (15, 15))
        slots = self.slots(teacher, TUESDAY)
        self.assertNoOverlap(slots)
        # Avant : 14:00, 14:15*, 14:30*, 14:45*, 15:00*, 15:30. Désormais une seule grille, partie de 14:00 ; les
        # créneaux dont le début tombe dans l'ouverture sont prioritaires.
        self.assertEqual(self.labels(slots), ["14:00", "14:30*", "15:00*", "15:30"])

    def test_ouverture_qui_depasse_en_fin_de_journee(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (15, 15), (16, 45))
        slots = self.slots(teacher, TUESDAY)
        self.assertNoOverlap(slots)
        # Bloc 14:00-16:45 : 16:30-17:00 dépasserait, il n'est pas proposé.
        self.assertEqual(self.labels(slots), ["14:00", "14:30", "15:00", "15:30*", "16:00*"])

    def test_ouverture_qui_commence_avant_les_horaires_habituels(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (13, 15), (14, 45))
        slots = self.slots(teacher, TUESDAY)
        self.assertNoOverlap(slots)
        # Le bloc commence à 13:15 : toute la journée est découpée à partir de là (le reste, 15:45-16:00, est perdu).
        self.assertEqual(self.labels(slots), ["13:15*", "13:45*", "14:15*", "14:45", "15:15"])

    def test_deux_ouvertures_decalees_entre_elles(self):
        teacher = make_teacher(duration=30, windows=())
        opening(teacher, WEDNESDAY, (10, 0), (11, 0), priority_flag=False)
        opening(teacher, WEDNESDAY, (10, 45), (12, 0), priority_flag=False)
        slots = self.slots(teacher, WEDNESDAY)
        self.assertNoOverlap(slots)
        self.assertEqual(self.labels(slots), ["10:00", "10:30", "11:00", "11:30"])

    def test_plages_qui_se_touchent_forment_une_seule_grille(self):
        # 40 minutes : avant, 14:00-14:40 puis 15:00-15:40 (20 minutes perdues de chaque côté de 15:00).
        teacher = make_teacher(duration=40, windows=((TUESDAY.weekday(), "14:00", "15:00"),))
        opening(teacher, TUESDAY, (15, 0), (16, 0), priority_flag=False)
        slots = self.slots(teacher, TUESDAY)
        self.assertNoOverlap(slots)
        self.assertEqual(self.labels(slots), ["14:00", "14:40", "15:20"])
        # Deux horaires habituels qui se touchent : même règle.
        other = make_teacher(
            duration=45, windows=((TUESDAY.weekday(), "14:00", "15:00"), (TUESDAY.weekday(), "15:00", "16:00"))
        )
        self.assertEqual(self.labels(self.slots(other, TUESDAY)), ["14:00", "14:45"])
        # 30 minutes : les plages se touchent sur une limite de créneau, rien ne change.
        third = make_teacher(duration=30, windows=((TUESDAY.weekday(), "14:00", "15:00"),))
        opening(third, TUESDAY, (15, 0), (16, 0), priority_flag=False)
        self.assertEqual(self.labels(self.slots(third, TUESDAY)), ["14:00", "14:30", "15:00", "15:30"])

    def test_duree_qui_ne_divise_pas_la_plage(self):
        teacher = self.tuesday_teacher(duration=45)
        opening(teacher, TUESDAY, (15, 0), (17, 0))
        slots = self.slots(teacher, TUESDAY)
        self.assertNoOverlap(slots)
        # Avant : 14:00, 14:45 (habituels) et 15:00*, 15:45* (ouverture) : 14:45-15:30 recouvrait 15:00-15:45.
        self.assertEqual(self.labels(slots), ["14:00", "14:45", "15:30*", "16:15*"])
        self.assertTrue(all(slot.duration == 45 for slot in slots))

    def test_jour_du_passage_a_l_heure_d_ete(self):
        teacher = make_teacher(duration=30, windows=((MARCH_CHANGE.weekday(), "00:00", "05:00"),))
        opening(teacher, MARCH_CHANGE, (3, 15), (4, 15))
        slots = self.slots(teacher, MARCH_CHANGE)
        self.assertNoOverlap(slots)
        # L'heure de 02:00 à 03:00 n'existe pas : la grille avance en temps réel et la saute.
        self.assertEqual(
            self.labels(slots), ["00:00", "00:30", "01:00", "01:30", "03:00", "03:30*", "04:00*", "04:30"]
        )
        self.assertTrue(all(slot.duration == 30 for slot in slots))

    def test_jour_du_passage_a_l_heure_d_hiver(self):
        teacher = make_teacher(duration=30, windows=((OCTOBER_CHANGE.weekday(), "01:00", "04:00"),))
        opening(teacher, OCTOBER_CHANGE, (3, 15), (3, 45))
        slots = self.slots(teacher, OCTOBER_CHANGE)
        self.assertNoOverlap(slots)
        # L'heure de 02:00 à 03:00 existe deux fois : deux séries de créneaux distinctes (+02:00 puis +01:00).
        self.assertEqual(
            self.labels(slots), ["01:00", "01:30", "02:00", "02:30", "02:00", "02:30", "03:00", "03:30*"]
        )
        offsets = [slot.starts_at.utcoffset() for slot in slots[2:6]]
        self.assertEqual(offsets, [dt.timedelta(hours=hours) for hours in (2, 2, 1, 1)])

    def test_rendez_vous_pris_a_un_ancien_horaire_decale(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (14, 15), (15, 15))
        booking = make_booking(teacher, at(TUESDAY, 14, 15))  # pris quand 14:15 était encore proposé
        slots = self.slots(teacher, TUESDAY)
        # Il reste en place et bloque les deux créneaux qu'il chevauche.
        self.assertEqual(self.labels(slots), ["15:00*", "15:30"])
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(booking.starts_at, at(TUESDAY, 14, 15))
        # Rendez-vous « Non » à cet horaire : il ne commence pas un créneau de la grille, il n'est plus remplaçable.
        booking.priority_answer = priority.NO
        booking.priority_reason = priority.DEFAULT_REASON
        booking.save(update_fields=["priority_answer", "priority_reason"])
        AvailabilityException.objects.filter(teacher=teacher).update(replace_hours=48)
        self.assertEqual(self.labels(self.slots(teacher, TUESDAY)), ["15:00*", "15:30"])

    def test_un_debut_decale_n_est_plus_reservable(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (14, 15), (15, 15))
        options = {"now": NOW, "enforce_horizon": False, "include_replaceable": True}
        self.assertIsNone(availability.find_slot(teacher, at(TUESDAY, 14, 15), **options))
        self.assertTrue(availability.find_slot(teacher, at(TUESDAY, 14, 30), **options).priority)
        # Durée choisie par un agent : même grille, partie du début du bloc.
        self.assertIsNotNone(availability.find_slot(teacher, at(TUESDAY, 15, 0), duration=60, **options))
        self.assertIsNone(availability.find_slot(teacher, at(TUESDAY, 14, 15), duration=60, **options))

    def test_demande_prioritaire_a_un_ancien_horaire_decale(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (14, 15), (15, 15), replace_hours=48)
        claim = make_booking(
            teacher,
            at(TUESDAY, 14, 15),
            status=Booking.Status.CLAIM,
            priority_answer=priority.YES,
            confirm_by=NOW + dt.timedelta(hours=2),
        )
        # La confirmation n'aboutirait pas : 14:15 n'est plus un créneau ; la page proposera un autre créneau.
        self.assertTrue(availability.claim_prospect(claim, NOW).lost)

    def test_heures_d_ouverture_fusionnees(self):
        teacher = self.tuesday_teacher()
        opening(teacher, TUESDAY, (15, 15), (16, 45))
        hours = availability.opening_hours_by_day(teacher, TUESDAY, TUESDAY)[TUESDAY]
        self.assertEqual(hours, [(at(TUESDAY, 14).astimezone(UTC), at(TUESDAY, 16, 45).astimezone(UTC))])

    def test_aucun_chevauchement_quelles_que_soient_les_heures(self):
        """Filet de sécurité : horaires habituels 14:00-16:00 et ouverture à n'importe quel quart d'heure, avec
        plusieurs durées : jamais deux créneaux qui se recouvrent, jamais un créneau hors des heures d'ouverture."""
        quarter_hours = [(hour, minute) for hour in range(13, 18) for minute in (0, 15, 30, 45)]
        for duration in (20, 30, 45):
            teacher = self.tuesday_teacher(duration=duration)
            for start, end in itertools.combinations(quarter_hours, 2):
                with self.subTest(duration=duration, start=start, end=end):
                    item = opening(teacher, TUESDAY, start, end)
                    slots = self.slots(teacher, TUESDAY)
                    self.assertNoOverlap(slots)
                    hours = availability.opening_hours_by_day(teacher, TUESDAY, TUESDAY)[TUESDAY]
                    for slot in slots:
                        start_utc, end_utc = slot.starts_at.astimezone(UTC), slot.ends_at.astimezone(UTC)
                        self.assertTrue(any(first <= start_utc and end_utc <= last for first, last in hours))
                    item.delete()


class MisalignmentTests(GridTestCase):
    """Heures proposées à l'agent (opening_misalignment) : jamais plus de temps que demandé, sauf pour finir sur une
    limite de créneau."""

    def problem(self, teacher, day, start, end, **kwargs):
        return availability.opening_misalignment(teacher, at(day, *start), at(day, *end), **kwargs)

    def assertProposal(self, problem, label, grid_start):
        self.assertIsNotNone(problem)
        self.assertEqual(problem.proposed_label, label)
        self.assertEqual(problem.grid_start_label, grid_start)

    def test_heures_alignees_ou_ouverture_isolee(self):
        teacher = self.tuesday_teacher()
        self.assertIsNone(self.problem(teacher, TUESDAY, (14, 0), (15, 0)))
        self.assertIsNone(self.problem(teacher, TUESDAY, (15, 0), (17, 0)))  # prolonge les horaires
        self.assertIsNone(self.problem(teacher, TUESDAY, (13, 0), (14, 0)))  # les précède, sur la grille
        self.assertIsNone(self.problem(teacher, TUESDAY, (17, 10), (18, 20)))  # ne touche rien : sa propre grille
        self.assertIsNone(self.problem(teacher, WEDNESDAY, (10, 15), (11, 15)))  # pas d'horaire ce jour-là

    def test_decalee_a_l_interieur(self):
        problem = self.problem(self.tuesday_teacher(), TUESDAY, (14, 15), (15, 15))
        self.assertProposal(problem, "14:30 – 15:00", "14:00")
        self.assertEqual(problem.duration, 30)

    def test_qui_depasse_en_fin_de_journee(self):
        self.assertProposal(self.problem(self.tuesday_teacher(), TUESDAY, (15, 15), (16, 45)), "15:30 – 16:30", "14:00")

    def test_qui_commence_avant_les_horaires(self):
        teacher = self.tuesday_teacher()
        self.assertProposal(self.problem(teacher, TUESDAY, (13, 15), (14, 45)), "13:30 – 14:30", "14:00")
        self.assertProposal(self.problem(teacher, TUESDAY, (13, 15), (14, 0)), "13:30 – 14:00", "14:00")

    def test_deux_ouvertures_decalees_entre_elles(self):
        teacher = make_teacher(duration=30, windows=())
        first = opening(teacher, WEDNESDAY, (10, 0), (11, 0))
        self.assertProposal(self.problem(teacher, WEDNESDAY, (10, 45), (12, 0)), "11:00 – 12:00", "10:00")
        # L'ouverture modifiée elle-même ne compte pas.
        self.assertIsNone(self.problem(teacher, WEDNESDAY, (10, 20), (11, 20), exclude_ids={first.pk}))

    def test_plages_qui_se_touchent(self):
        teacher = self.tuesday_teacher(duration=45)
        # 16:00 n'est pas sur la grille 14:00, 14:45, 15:30, 16:15… ; 17:00 l'est.
        self.assertProposal(self.problem(teacher, TUESDAY, (16, 0), (17, 0)), "16:15 – 17:00", "14:00")
        # Une fin égale à celle des horaires habituels ne change rien à ce qui est proposé : acceptée.
        self.assertIsNone(self.problem(teacher, TUESDAY, (14, 45), (16, 0)))

    def test_duree_qui_ne_divise_pas_la_plage(self):
        teacher = self.tuesday_teacher(duration=45)
        self.assertProposal(self.problem(teacher, TUESDAY, (15, 0), (17, 0)), "15:30 – 17:00", "14:00")

    def test_moins_d_un_creneau_apres_ajustement(self):
        teacher = self.tuesday_teacher()
        # 14:10-14:35 : aucun créneau entier dedans ; on propose celui qui en recouvre le plus, 14:00-14:30.
        self.assertProposal(self.problem(teacher, TUESDAY, (14, 10), (14, 35)), "14:00 – 14:30", "14:00")
        # 14:20-14:50 : 14:30-15:00 en recouvre 20 minutes, 14:00-14:30 seulement 10.
        self.assertProposal(self.problem(teacher, TUESDAY, (14, 20), (14, 50)), "14:30 – 15:00", "14:00")
        # Début sur la grille, fin trop proche : un créneau entier, qui finit sur une limite de créneau.
        self.assertProposal(self.problem(teacher, TUESDAY, (16, 0), (16, 20)), "16:00 – 16:30", "14:00")

    def test_la_proposition_tombe_toujours_sur_le_decoupage(self):
        for duration in (20, 30, 45):
            teacher = self.tuesday_teacher(duration=duration)
            opening(teacher, TUESDAY, (10, 0), (11, 10), priority_flag=False)
            for start, end in itertools.combinations([(h, m) for h in range(9, 18) for m in (0, 10, 25, 40)], 2):
                problem = self.problem(teacher, TUESDAY, start, end)
                if problem is None or problem.proposed is None:
                    continue
                with self.subTest(duration=duration, start=start, end=end):
                    proposed_start, proposed_end = problem.proposed
                    self.assertIsNone(
                        availability.opening_misalignment(teacher, proposed_start, proposed_end), problem.proposed_label
                    )

    def test_jour_du_changement_d_heure(self):
        teacher = make_teacher(duration=30, windows=((MARCH_CHANGE.weekday(), "00:00", "05:00"),))
        self.assertProposal(self.problem(teacher, MARCH_CHANGE, (3, 15), (4, 15)), "03:30 – 04:00", "00:00")
        self.assertIsNone(self.problem(teacher, MARCH_CHANGE, (3, 0), (4, 0)))

    def test_horaire_habituel_hors_de_sa_periode_de_validite(self):
        teacher = self.tuesday_teacher()
        WeeklyAvailability.objects.filter(teacher=teacher).update(valid_until=TUESDAY - dt.timedelta(days=1))
        self.assertIsNone(self.problem(teacher, TUESDAY, (14, 15), (15, 15)))

    def test_ouvertures_a_venir_mal_calees(self):
        teacher = self.tuesday_teacher()
        shifted = opening(teacher, TUESDAY, (14, 15), (15, 15))
        opening(teacher, TUESDAY + dt.timedelta(days=7), (14, 0), (15, 0))
        opening(teacher, TUESDAY - dt.timedelta(days=14), (14, 15), (15, 15))  # terminée : pas listée
        found = availability.misaligned_openings(teacher, NOW - dt.timedelta(days=14))
        self.assertEqual([item.pk for item, _problem in found][-1:], [shifted.pk])
        self.assertEqual(len(found), 2)
        found = availability.misaligned_openings(teacher, NOW)
        self.assertEqual([(item.pk, problem.proposed_label) for item, problem in found], [(shifted.pk, "14:30 – 15:00")])
