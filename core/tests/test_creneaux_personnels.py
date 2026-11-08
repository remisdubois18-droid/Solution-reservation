"""Créneaux personnels de l'agenda (core.models.PersonalSlot, core/services/personal.py, availability.py, booking.py).

Demande du propriétaire : un agent qui gère un agenda y ajoute des créneaux personnels, vus seulement des agents ;
« Bloquer les réservations » (coché par défaut) retire ces heures des créneaux proposés aux familles ; un agent qui
place quand même un rendez-vous dessus confirme son choix ; posé sur des rendez-vous déjà pris, le créneau ne les
annule jamais (l'agent est prévenu, avec la liste) ; non bloquant, c'est une simple note.
"""

import datetime as dt

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from core import timeutils
from core.models import Booking, PersonalSlot, SiteSettings
from core.services import availability, confirmation, personal
from core.services.booking import (
    CLAIM_FAILED,
    Actor,
    PersonalSlotConflict,
    SlotUnavailable,
    StudentInput,
    confirm_reservation,
    create_booking,
    move_booking,
)
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from core.tests.test_creneaux_prioritaires import NON, OUI, PriorityBase

ELEVE = StudentInput("Martin", "Léa", "famille@example.invalid", "Violon")


def labels(slots):
    return [slot.start_label for slot in slots]


def values(start, end, title="Réunion", note="", blocks=True):
    return personal.SlotValues(starts_at=start, ends_at=end, title=title, note=note, blocks_bookings=blocks)


class PersonalBase:
    def setUp(self):
        # Mardi de 14:00 à 17:00, rendez-vous de 30 minutes (make_teacher).
        self.teacher = make_teacher("Alice Martin")
        self.other = make_teacher("Bruno Durand")
        self.agent = make_user("manager")
        self.tuesday = next_weekday(1, hour=14)
        self.day = timeutils.to_local(self.tuesday).date()

    def at(self, hour, minute=0, day=None):
        return timeutils.aware(day or self.day, dt.time(hour, minute))

    def slot(self, start, end, teacher=None, blocks=True, title="Réunion", note=""):
        return PersonalSlot.objects.create(
            teacher=teacher or self.teacher, starts_at=start, ends_at=end, title=title, note=note,
            blocks_bookings=blocks, created_by=self.agent,
        )


class EngineTests(PersonalBase, TestCase):
    def test_bloquant_retire_les_heures_proposees_aux_familles(self):
        self.slot(self.at(15), self.at(16))
        slots = availability.free_slots(self.teacher, self.day)
        self.assertEqual(labels(slots), ["14:00", "14:30", "16:00", "16:30"])

    def test_chevauchement_partiel_retire_le_creneau_entier(self):
        self.slot(self.at(15, 10), self.at(15, 20))
        self.assertEqual(
            labels(availability.free_slots(self.teacher, self.day)), ["14:00", "14:30", "15:30", "16:00", "16:30"]
        )

    def test_simple_note_ne_change_rien(self):
        self.slot(self.at(15), self.at(16), blocks=False)
        self.assertEqual(len(availability.free_slots(self.teacher, self.day)), 6)

    def test_autre_professeur_non_touche(self):
        self.slot(self.at(14), self.at(17), teacher=self.other)
        self.assertEqual(len(availability.free_slots(self.teacher, self.day)), 6)

    def test_agents_voient_les_creneaux_bloques_marques(self):
        self.slot(self.at(15), self.at(16), title="Concert")
        slots = availability.free_slots(self.teacher, self.day, include_personal=True)
        self.assertEqual(len(slots), 6)
        blocked = [slot for slot in slots if slot.personal]
        self.assertEqual(labels(blocked), ["15:00", "15:30"])
        self.assertEqual(blocked[0].personal_titles, "« Concert »")
        self.assertEqual(blocked[0].personal[0].period_label, "15:00 – 16:00")

    def test_plusieurs_titres(self):
        self.slot(self.at(15), self.at(15, 30), title="A")
        self.slot(self.at(15, 10), self.at(15, 20), title="B")
        self.slot(self.at(15, 20), self.at(16), title="C")
        slot = availability.find_slot(self.teacher, self.at(15), include_personal=True)
        self.assertEqual(slot.personal_titles, "« A », « B » et « C »")

    def test_find_slot_famille_ne_trouve_pas_un_creneau_bloque(self):
        self.slot(self.at(15), self.at(16))
        self.assertIsNone(availability.find_slot(self.teacher, self.at(15)))
        self.assertIsNotNone(availability.find_slot(self.teacher, self.at(15), include_personal=True))

    def test_passage_a_l_heure_d_hiver(self):
        # Dimanche 31 octobre 2027 : de 2 h à 3 h, l'heure existe deux fois. Plage 01:00 – 04:00 = 4 heures réelles.
        sunday = dt.date(2027, 10, 31)
        teacher = make_teacher(windows=((6, "01:00", "04:00"),))
        now = timeutils.aware(dt.date(2027, 10, 1), dt.time(9, 0))
        # Créneau personnel de 02:00 (heure d'été) à 03:00 (heure d'hiver) : deux heures réelles.
        self.slot(timeutils.aware(sunday, dt.time(2, 0)), timeutils.aware(sunday, dt.time(3, 0)), teacher=teacher)
        slots = availability.free_slots(teacher, sunday, now=now, enforce_horizon=False)
        self.assertEqual(labels(slots), ["01:00", "01:30", "03:00", "03:30"])
        utc = dt.timezone.utc
        self.assertEqual([slot.starts_at.astimezone(utc).hour for slot in slots], [23, 23, 2, 2])
        blocked = availability.free_slots(teacher, sunday, now=now, enforce_horizon=False, include_personal=True)
        self.assertEqual(len(blocked), 8)
        self.assertEqual(sum(1 for slot in blocked if slot.personal), 4)

    def test_passage_a_l_heure_d_ete(self):
        # Dimanche 28 mars 2027 : 02:00 → 03:00. Plage 01:00 – 04:00 = 2 heures réelles (01:00, 01:30, 03:00, 03:30).
        sunday = dt.date(2027, 3, 28)
        teacher = make_teacher(windows=((6, "01:00", "04:00"),))
        now = timeutils.aware(dt.date(2027, 3, 1), dt.time(9, 0))
        self.slot(timeutils.aware(sunday, dt.time(1, 0)), timeutils.aware(sunday, dt.time(3, 30)), teacher=teacher)
        slots = availability.free_slots(teacher, sunday, now=now, enforce_horizon=False)
        self.assertEqual(labels(slots), ["03:30"])


class ServiceTests(PersonalBase, TestCase):
    def test_ajout_simple(self):
        slot, under = personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent)
        self.assertEqual(under, [])
        self.assertEqual(slot.created_by, self.agent)
        self.assertTrue(slot.blocks_bookings)

    def test_bloquant_sur_un_rendez_vous_demande_confirmation_et_n_annule_rien(self):
        booking = make_booking(self.teacher, self.at(15))
        with self.assertRaises(personal.BookingsUnderSlot) as caught:
            personal.add(self.teacher.pk, values(self.at(14, 30), self.at(16)), user=self.agent)
        self.assertEqual([item.pk for item in caught.exception.bookings], [booking.pk])
        self.assertFalse(caught.exception.changed)
        self.assertFalse(PersonalSlot.objects.exists())
        slot, under = personal.add(
            self.teacher.pk, values(self.at(14, 30), self.at(16)), user=self.agent, confirmed_ids={booking.pk}
        )
        self.assertEqual([item.pk for item in under], [booking.pk])
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(booking.version, 1)

    def test_liste_changee_entre_temps(self):
        first = make_booking(self.teacher, self.at(15))
        make_booking(self.teacher, self.at(15, 30), email="autre@example.invalid")
        with self.assertRaises(personal.BookingsUnderSlot) as caught:
            personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent, confirmed_ids={first.pk})
        self.assertTrue(caught.exception.changed)
        self.assertEqual(len(caught.exception.bookings), 2)
        self.assertFalse(PersonalSlot.objects.exists())

    def test_simple_note_sur_un_rendez_vous_sans_confirmation(self):
        make_booking(self.teacher, self.at(15))
        _slot, under = personal.add(self.teacher.pk, values(self.at(15), self.at(16), blocks=False), user=self.agent)
        self.assertEqual(under, [])

    def test_rendez_vous_pris_en_compte(self):
        pending = make_booking(self.teacher, self.at(14), status=Booking.Status.PENDING)
        make_booking(self.teacher, self.at(14, 30), status=Booking.Status.CANCELLED)
        claim = make_booking(self.teacher, self.at(15), status=Booking.Status.CLAIM, email="claim@example.invalid")
        make_booking(self.other, self.at(15, 30))
        under = personal.bookings_under(self.teacher.pk, self.at(14), self.at(17))
        # Relecture 1 : la demande prioritaire à confirmer est listée aussi (elle n'aboutira pas si le blocage reste).
        self.assertEqual([item.pk for item in under], [pending.pk, claim.pk])
        kept, claims = personal.split_under(under)
        self.assertEqual(([item.pk for item in kept], [item.pk for item in claims]), ([pending.pk], [claim.pk]))
        self.assertTrue(personal.is_claim(claims[0]))

    def test_rendez_vous_passes_ignores(self):
        now = timeutils.now()
        make_booking(self.teacher, now - dt.timedelta(hours=2))
        self.assertEqual(personal.bookings_under(self.teacher.pk, now - dt.timedelta(hours=3), now + dt.timedelta(hours=1)), [])

    def test_modification_du_titre_ne_previent_pas_de_nouveau(self):
        booking = make_booking(self.teacher, self.at(15))
        slot, _ = personal.add(
            self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent, confirmed_ids={booking.pk}
        )
        saved, before, under, fields = personal.update(
            slot.pk, values(self.at(15), self.at(16), title="Réunion d'équipe"), expected_updated_at=slot.updated_at
        )
        self.assertEqual(fields, ["title"])
        self.assertEqual([item.pk for item in under], [booking.pk])
        self.assertEqual(before["blocks_bookings"], True)
        self.assertNotIn("title", before)

    def test_modification_qui_couvre_un_nouveau_rendez_vous(self):
        old = make_booking(self.teacher, self.at(15))
        new = make_booking(self.teacher, self.at(16), email="autre@example.invalid")
        slot, _ = personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent, confirmed_ids={old.pk})
        with self.assertRaises(personal.BookingsUnderSlot) as caught:
            personal.update(slot.pk, values(self.at(15), self.at(17)))
        self.assertEqual([item.pk for item in caught.exception.bookings], [new.pk])
        slot.refresh_from_db()
        self.assertEqual(slot.ends_at, self.at(16))

    def test_note_devenue_bloquante_previent(self):
        booking = make_booking(self.teacher, self.at(15))
        slot, _ = personal.add(self.teacher.pk, values(self.at(15), self.at(16), blocks=False), user=self.agent)
        with self.assertRaises(personal.BookingsUnderSlot):
            personal.update(slot.pk, values(self.at(15), self.at(16)))
        personal.update(slot.pk, values(self.at(15), self.at(16)), confirmed_ids={booking.pk})
        slot.refresh_from_db()
        self.assertTrue(slot.blocks_bookings)

    def test_modification_concurrente_refusee(self):
        slot, _ = personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent)
        seen = slot.updated_at
        personal.update(slot.pk, values(self.at(15), self.at(16), title="Autre"), expected_updated_at=seen)
        with self.assertRaises(personal.SlotChanged):
            personal.update(slot.pk, values(self.at(15), self.at(16), title="Écrasé"), expected_updated_at=seen)
        slot.refresh_from_db()
        self.assertEqual(slot.title, "Autre")

    def test_aucune_modification(self):
        slot, _ = personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent)
        updated_at = slot.updated_at
        _saved, _before, _under, fields = personal.update(slot.pk, values(self.at(15), self.at(16)))
        self.assertEqual(fields, [])
        slot.refresh_from_db()
        self.assertEqual(slot.updated_at, updated_at)

    def test_suppression(self):
        slot, _ = personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent)
        detail = personal.delete(slot.pk)
        self.assertEqual(set(detail), {"starts_at", "ends_at", "blocks_bookings"})
        self.assertFalse(PersonalSlot.objects.exists())
        with self.assertRaises(personal.SlotGone):
            personal.delete(slot.pk)
        with self.assertRaises(personal.SlotGone):
            personal.update(slot.pk, values(self.at(15), self.at(16)))

    def test_suppression_d_un_autre_agenda_refusee(self):
        slot, _ = personal.add(self.teacher.pk, values(self.at(15), self.at(16)), user=self.agent)
        with self.assertRaises(personal.SlotGone):
            personal.delete(slot.pk, expected_teacher_id=self.other.pk)
        self.assertTrue(PersonalSlot.objects.filter(pk=slot.pk).exists())

    def test_journal_sans_titre_ni_note(self):
        slot, _ = personal.add(
            self.teacher.pk, values(self.at(15), self.at(16), title="Rendez-vous médical", note="Secret"),
            user=self.agent,
        )
        self.assertEqual(
            personal.snapshot(slot),
            {"starts_at": self.at(15).isoformat(), "ends_at": self.at(16).isoformat(), "blocks_bookings": True},
        )

    def test_blocage_entre(self):
        self.slot(self.at(15), self.at(16))
        self.slot(self.at(14), self.at(14, 30), blocks=False)
        self.assertTrue(personal.blocks_between(self.teacher.pk, self.at(15, 30), self.at(17)))
        self.assertFalse(personal.blocks_between(self.teacher.pk, self.at(14), self.at(15)))
        self.assertFalse(personal.blocks_between(self.other.pk, self.at(15), self.at(16)))


class BookingServiceTests(PersonalBase, TestCase):
    def setUp(self):
        super().setUp()
        self.slot(self.at(15), self.at(16), title="Réunion")

    def test_famille_ne_peut_pas_reserver_une_heure_bloquee(self):
        with self.assertRaises(SlotUnavailable) as caught:
            create_booking(teacher_id=self.teacher.pk, starts_at=self.at(15), student=ELEVE)
        self.assertNotIsInstance(caught.exception, PersonalSlotConflict)
        self.assertFalse(Booking.objects.exists())

    def test_famille_ne_peut_pas_forcer_le_blocage(self):
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.at(15), student=ELEVE, allow_personal=True)
        self.assertFalse(Booking.objects.exists())

    def test_agent_prevenu_puis_confirme(self):
        actor = Actor.staff(self.agent)
        with self.assertRaises(PersonalSlotConflict) as caught:
            create_booking(teacher_id=self.teacher.pk, starts_at=self.at(15), student=ELEVE, actor=actor)
        self.assertEqual(caught.exception.blocks[0].title, "Réunion")
        self.assertFalse(Booking.objects.exists())
        booking, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.at(15), student=ELEVE, actor=actor, allow_personal=True
        )
        self.assertTrue(created)
        self.assertEqual(booking.starts_at, self.at(15))
        self.assertTrue(PersonalSlot.objects.exists())

    def test_heure_libre_sans_confirmation(self):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.at(14), student=ELEVE, actor=Actor.staff(self.agent)
        )
        self.assertEqual(booking.starts_at, self.at(14))

    def test_note_non_bloquante_reservable_par_une_famille(self):
        self.slot(self.at(16), self.at(17), blocks=False)
        booking, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.at(16), student=ELEVE)
        self.assertEqual(booking.starts_at, self.at(16))

    def test_deplacement_par_un_agent(self):
        booking = make_booking(self.teacher, self.at(14))
        actor = Actor.staff(self.agent)
        with self.assertRaises(PersonalSlotConflict):
            move_booking(booking_id=booking.pk, new_starts_at=self.at(15), expected_version=1, actor=actor)
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.at(14))
        moved = move_booking(
            booking_id=booking.pk, new_starts_at=self.at(15), expected_version=1, actor=actor, allow_personal=True
        )
        self.assertEqual(moved.starts_at, self.at(15))

    def test_deplacement_par_la_famille_refuse(self):
        booking = make_booking(self.teacher, self.at(14))
        with self.assertRaises(SlotUnavailable):
            move_booking(
                booking_id=booking.pk, new_starts_at=self.at(15), expected_version=1, actor=Actor.family(),
                allow_personal=True,
            )
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.at(14))


class ReportTests(PersonalBase, TestCase):
    def test_heures_bloquees_non_comptees_comme_proposees(self):
        from reports import queries

        filters = queries.Filters(first_day=self.day, last_day=self.day, teacher_ids=frozenset({self.teacher.pk}))
        before = queries.occupancy_rows(filters, timeutils.now())
        self.slot(self.at(15), self.at(16))
        self.slot(self.at(16), self.at(17), blocks=False)
        after = queries.occupancy_rows(filters, timeutils.now())
        self.assertEqual((before[0]["offered"], after[0]["offered"]), (6, 4))


class PurgeTests(PersonalBase, TestCase):
    def test_supprimes_avec_la_duree_des_rendez_vous(self):
        from notifications import services

        site = SiteSettings.load()
        now = timeutils.now()
        cutoff = services.months_before(now, site.retention_months)
        old = self.slot(cutoff - dt.timedelta(days=2), cutoff - dt.timedelta(days=2) + dt.timedelta(hours=1))
        recent = self.slot(cutoff + dt.timedelta(days=2), cutoff + dt.timedelta(days=2, hours=1))
        dry = services.purge_old_data(dry_run=True, now=now)
        self.assertEqual(dry.personal_slots, 1)
        self.assertTrue(PersonalSlot.objects.filter(pk=old.pk).exists())
        report = services.purge_old_data(now=now)
        self.assertEqual(report.personal_slots, 1)
        self.assertEqual(report.counters()["personal_slots"], 1)
        self.assertFalse(PersonalSlot.objects.filter(pk=old.pk).exists())
        self.assertTrue(PersonalSlot.objects.filter(pk=recent.pk).exists())


class KeptNamesTests(PersonalBase, TestCase):
    def test_nom_garde_si_le_compte_est_supprime(self):
        from accounts.services import keep_names_of_deleted_account

        slot = self.slot(self.at(15), self.at(16))
        self.assertEqual(slot.created_by_label, self.agent.full_name)
        name = self.agent.full_name
        keep_names_of_deleted_account(self.agent)
        self.agent.delete()
        slot.refresh_from_db()
        self.assertIsNone(slot.created_by)
        self.assertEqual(slot.created_by_label, f"{name} (compte supprimé)")


class ExportTests(PersonalBase, TestCase):
    def test_export_complet(self):
        from reports import fulldump

        self.slot(self.at(15), self.at(16), title="Concert", note="Salle 2")
        data = fulldump.collect()
        self.assertEqual(len(data["personal_slots"]), 1)
        item = data["personal_slots"][0]
        self.assertEqual(item["title"], "Concert")
        self.assertEqual(item["note"], "Salle 2")
        self.assertEqual(item["teacher_id"], self.teacher.pk)
        self.assertTrue(item["blocks_bookings"])
        self.assertEqual(item["created_by_id"], self.agent.pk)
        files = fulldump.build_csv_files(data)
        self.assertIn("creneaux-personnels.csv", files)
        self.assertIn("Concert", files["creneaux-personnels.csv"].decode("utf-8-sig"))


class PersonalSlotMigrationTests(TransactionTestCase):
    BEFORE = [("core", "0019_creneaux_prioritaires")]

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def tables(self):
        with connection.cursor() as cursor:
            return connection.introspection.table_names(cursor)

    def test_aller_retour(self):
        teacher = make_teacher()
        booking = make_booking(teacher, next_weekday(1, hour=14))
        self.migrate(self.BEFORE)
        self.assertNotIn("core_personalslot", self.tables())
        self.migrate(None)
        self.assertIn("core_personalslot", self.tables())
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        start = next_weekday(1, hour=15)
        PersonalSlot.objects.create(teacher=teacher, starts_at=start, ends_at=start + dt.timedelta(hours=1), title="X")
        self.assertEqual(PersonalSlot.objects.get().blocks_bookings, True)


class ClaimUnderPersonalSlotTests(PriorityBase, TestCase):
    """Relecture 1 : demande prioritaire à confirmer sous un créneau personnel bloquant.

    Choix : l'agent est prévenu (la demande est dans la liste à confirmer) ; tant que les heures sont bloquées, la
    confirmation de la famille n'aboutit pas (les heures bloquées ne sont plus proposées aux familles), et la famille
    choisit un autre créneau ; si le blocage est retiré avant, la demande aboutit normalement.
    """

    def setUp(self):
        super().setUp()
        self.old = self.book(NON, "no", email_verified=True)
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        self.claim = self.book(OUI, "yes")
        self.agent = make_user("manager")
        self.end = self.start + dt.timedelta(minutes=30)

    def test_demande_listee_avant_d_enregistrer(self):
        with self.assertRaises(personal.BookingsUnderSlot) as caught:
            personal.add(self.teacher.pk, values(self.start, self.end), user=self.agent)
        self.assertEqual([item.pk for item in caught.exception.bookings], [self.old.pk, self.claim.pk])
        self.assertFalse(PersonalSlot.objects.exists())
        with self.assertRaises(personal.BookingsUnderSlot):  # la demande n'a pas été vue : nouvelle confirmation
            personal.add(self.teacher.pk, values(self.start, self.end), user=self.agent, confirmed_ids={self.old.pk})

    def test_confirmation_de_la_famille_n_aboutit_pas_tant_que_le_blocage_reste(self):
        personal.add(
            self.teacher.pk, values(self.start, self.end), user=self.agent, confirmed_ids={self.old.pk, self.claim.pk}
        )
        booking, outcome = confirm_reservation(booking_id=self.claim.pk)
        self.assertEqual(outcome, CLAIM_FAILED)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Booking.Status.CONFIRMED)  # le rendez-vous « Non » reste en place

    def test_blocage_retire_avant_la_confirmation(self):
        slot, _ = personal.add(
            self.teacher.pk, values(self.start, self.end), user=self.agent, confirmed_ids={self.old.pk, self.claim.pk}
        )
        personal.delete(slot.pk)
        booking, outcome = confirm_reservation(booking_id=self.claim.pk)
        self.assertEqual(outcome, confirmation.CONFIRMED)

    def test_simple_note_ne_gene_pas_la_demande(self):
        personal.add(self.teacher.pk, values(self.start, self.end, blocks=False), user=self.agent)
        self.assertEqual(confirm_reservation(booking_id=self.claim.pk)[1], confirmation.CONFIRMED)


class ClockChangeTests(SimpleTestCase):
    """Heures de Paris prises dans un changement d'heure (core.timeutils.clock_change), dates fixes du passé."""

    def test_heure_d_ete(self):
        day = dt.date(2026, 3, 29)
        self.assertEqual(timeutils.clock_change(day, dt.time(1, 59)), "")
        self.assertEqual(timeutils.clock_change(day, dt.time(2, 0)), "missing")
        self.assertEqual(timeutils.clock_change(day, dt.time(2, 59)), "missing")
        self.assertEqual(timeutils.clock_change(day, dt.time(3, 0)), "")
        self.assertEqual(timeutils.clock_change_hours(day, "missing"), (dt.time(2, 0), dt.time(3, 0)))

    def test_heure_d_hiver(self):
        day = dt.date(2026, 10, 25)
        self.assertEqual(timeutils.clock_change(day, dt.time(1, 59)), "")
        self.assertEqual(timeutils.clock_change(day, dt.time(2, 0)), "repeated")
        self.assertEqual(timeutils.clock_change(day, dt.time(2, 30)), "repeated")
        self.assertEqual(timeutils.clock_change(day, dt.time(3, 0)), "")
        self.assertEqual(timeutils.clock_change_hours(day, "repeated"), (dt.time(2, 0), dt.time(3, 0)))

    def test_jour_ordinaire(self):
        day = dt.date(2026, 10, 24)
        self.assertEqual(timeutils.clock_change(day, dt.time(2, 30)), "")
        self.assertIsNone(timeutils.clock_change_hours(day, "repeated"))
        self.assertIsNone(timeutils.clock_change_hours(day, "missing"))
