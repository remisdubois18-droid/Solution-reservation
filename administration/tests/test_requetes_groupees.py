"""Pages qui répétaient des requêtes ou chargeaient tout (audit MET-06).

- Page « E-mails » : ce dont skip_reason a besoin (paramètres du site, professeurs, comptes, messages plus récents) est
  lu une fois pour toute la page ; le nombre de requêtes ne dépend plus du nombre de lignes, et chaque motif reste
  exactement celui du calcul message par message.
- Rapport « Remplissage » : horaires, ouvertures/fermetures et rendez-vous de tous les professeurs en trois requêtes.
- Page « Demandes des familles » : la liste des inscrits est regroupée en SQL, en une requête.
"""

import datetime as dt

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from administration import families
from administration.tests.admin_helpers import AdminTestCase, url
from core import timeutils
from core.models import AvailabilityException, Booking, OutboundEmail, SiteSettings, StaffUser
from core.services import availability
from core.services import booking as svc
from core.services import mail as mail_service
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services as notif
from reports import queries

Role = StaffUser.Role
Status = OutboundEmail.Status


def student(email="famille@example.invalid", first="Camille"):
    return svc.StudentInput("Dupont", first, email, "Piano")


def make_teachers(count):
    teachers = []
    for _ in range(count):
        teacher = make_teacher(duration=30, windows=((1, "14:00", "17:00"),))
        make_user(Role.PROFESSOR, teacher=teacher, all_teachers=False)
        teachers.append(teacher)
    return teachers


def fill_queue(teachers, start):
    """Pour chaque professeur : une réservation (confirmation à la famille + annonce au professeur), dont les messages
    partent, puis déplacée (les premiers messages deviennent « remplacés »), puis une autre annulée. Tous les messages
    passent ensuite « en échec »."""
    for teacher in teachers:
        booking, _ = svc.create_booking(teacher_id=teacher.pk, starts_at=start, student=student())
        OutboundEmail.objects.filter(booking=booking).update(status=Status.SENT)
        svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=start + dt.timedelta(minutes=30),
            expected_version=booking.version,
            actor=svc.Actor.system(),
        )
        other, _ = svc.create_booking(
            teacher_id=teacher.pk, starts_at=start + dt.timedelta(hours=1), student=student("autre@example.invalid")
        )
        svc.cancel_booking(booking_id=other.pk, expected_version=other.version, actor=svc.Actor.system())
    OutboundEmail.objects.update(status=Status.FAILED)


class SkipContextTests(TestCase):
    """Le motif calculé avec le contexte de la page est celui du calcul message par message."""

    def setUp(self):
        self.teachers = make_teachers(3)
        self.start = next_weekday(1, 14, weeks_ahead=2)
        fill_queue(self.teachers, self.start)
        # Un professeur parti, un autre dont l'adresse a changé, un domaine autorisé : chaque motif est représenté.
        StaffUser.objects.filter(teacher=self.teachers[0]).update(is_active=False)
        type(self.teachers[1]).objects.filter(pk=self.teachers[1].pk).update(
            notification_email="nouvelle@example.invalid"
        )
        # Message à l'ancienne clé, sans professeur : le professeur est lu sur le rendez-vous.
        email = OutboundEmail.objects.filter(kind="teacher_event", booking__teacher=self.teachers[2]).first()
        OutboundEmail.objects.filter(pk=email.pk).update(dedupe_key=f"teacher:created:{email.booking_id}:v1")

    def reasons(self, with_context):
        emails = list(OutboundEmail.objects.select_related("booking__teacher").order_by("-pk"))
        context = notif.skip_context(emails) if with_context else None
        now = timeutils.now()
        return {email.pk: notif.skip_reason(email, now, context) for email in emails}

    def test_memes_motifs_avec_ou_sans_contexte(self):
        without = self.reasons(False)
        self.assertEqual(self.reasons(True), without)
        # Les cas attendus sont bien présents (sinon le test ne prouverait rien).
        found = set(without.values())
        self.assertIn(notif.TEACHER_LEFT_REASON, found)
        self.assertIn(notif.TEACHER_ADDRESS_CHANGED_REASON, found)
        self.assertIn(mail_service.SUPERSEDED_REASON, found)
        self.assertIn(None, found)

    def test_memes_motifs_avec_des_domaines_autorises(self):
        SiteSettings.objects.update(notification_domains="montlucon.fr")
        self.assertEqual(self.reasons(True), self.reasons(False))

    def test_contexte_en_quatre_requetes_au_plus(self):
        emails = list(OutboundEmail.objects.select_related("booking__teacher"))
        with self.assertNumQueries(4):
            context = notif.skip_context(emails)
        now = timeutils.now()
        with self.assertNumQueries(0):
            for email in emails:
                if email.kind != mail_service.FAMILY_PRIORITY_DEADLINE_KIND:
                    notif.skip_reason(email, now, context)


class PageEmailsTests(AdminTestCase):
    def count_queries(self):
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(url("mail"), {"state": "tous"})
        self.assertEqual(response.status_code, 200)
        return len(captured), len(response.context["rows"])

    def test_le_nombre_de_requetes_ne_depend_pas_du_nombre_de_lignes(self):
        start = next_weekday(1, 14, weeks_ahead=2)
        fill_queue(make_teachers(1), start)
        few, few_rows = self.count_queries()
        fill_queue(make_teachers(3), start)
        many, many_rows = self.count_queries()
        self.assertGreater(many_rows, few_rows)
        self.assertEqual(many, few)


class RemplissageTests(TestCase):
    def setUp(self):
        self.first_day = dt.date(2026, 3, 2)
        self.last_day = self.first_day + dt.timedelta(days=27)
        self.now = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))
        self.teachers = make_teachers(4)
        tuesday = self.first_day + dt.timedelta(days=1)
        for teacher in self.teachers:
            make_booking(teacher, timeutils.aware(tuesday, dt.time(14)))
            AvailabilityException.objects.create(
                teacher=teacher,
                kind="closed",
                starts_at=timeutils.aware(tuesday + dt.timedelta(days=7), dt.time(15)),
                ends_at=timeutils.aware(tuesday + dt.timedelta(days=7), dt.time(16)),
            )

    def rows(self, teachers):
        filters = queries.Filters(
            first_day=self.first_day,
            last_day=self.last_day,
            teacher_ids=frozenset(teacher.pk for teacher in teachers),
        )
        with CaptureQueriesContext(connection) as captured:
            rows = queries.occupancy_rows(filters, self.now)
        return rows, len(captured)

    def test_donnees_des_professeurs_en_trois_requetes(self):
        ids = [teacher.pk for teacher in self.teachers]
        with self.assertNumQueries(3):
            availability.teachers_calendar_data(ids, self.first_day, self.last_day)

    def test_le_nombre_de_requetes_ne_depend_pas_du_nombre_de_professeurs(self):
        SiteSettings.load()  # la ligne des paramètres existe : le premier appel ne la crée pas
        _, one = self.rows(self.teachers[:1])
        _, four = self.rows(self.teachers)
        self.assertEqual(four, one)
        self.assertEqual(four, 7)  # paramètres, professeurs, rendez-vous par semaine, créneaux personnels, 3 lectures

    def test_memes_creneaux_que_le_calcul_par_professeur(self):
        data = availability.teachers_calendar_data(
            [teacher.pk for teacher in self.teachers], self.first_day, self.last_day
        )
        for teacher in self.teachers:
            options = {"now": self.now, "enforce_horizon": False}
            self.assertEqual(
                availability.free_slots_by_day(teacher, self.first_day, self.last_day, **options, **data[teacher.pk]),
                availability.free_slots_by_day(teacher, self.first_day, self.last_day, **options),
            )
        rows, _ = self.rows(self.teachers)
        self.assertEqual({row["booked"] for row in rows if row["booked"]}, {1})


class ListeDesInscritsTests(TestCase):
    def setUp(self):
        teacher = make_teacher(windows=())
        start = next_weekday(1, 9)
        past = timeutils.now() - dt.timedelta(days=30)
        for index in range(12):
            make_booking(teacher, start + dt.timedelta(hours=index), email=f"famille{index % 3}@example.invalid",
                         student_first_name=f"Élève{index % 2}")
            make_booking(teacher, past + dt.timedelta(hours=index), email=f"famille{index % 3}@example.invalid",
                         student_first_name=f"Élève{index % 2}", status=Booking.Status.CONFIRMED)

    def test_une_seule_requete_regroupee_en_sql(self):
        with self.assertNumQueries(1), CaptureQueriesContext(connection) as captured:
            rows = families.family_rows()
        # Regroupé par la base (une ligne par élève d'une famille), et non une ligne par rendez-vous.
        self.assertIn("GROUP BY", captured[0]["sql"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(sum(row.total for row in rows), 24)
        for row in rows:
            self.assertEqual(row.upcoming, 4)
            self.assertIsNotNone(row.next_start)
            self.assertIsNotNone(row.last_start)
            latest = Booking.objects.filter(pk=row.pk).values_list("email", flat=True).get()
            newest = Booking.objects.filter(email=latest).order_by("-starts_at", "-pk").first()
            self.assertEqual(row.pk, newest.pk)
