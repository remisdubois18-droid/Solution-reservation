"""Requêtes répétées (audit MET-06, chantier 22) : pages « E-mails » et « Demandes des familles ».

- Page « E-mails » : ce que skip_reason lit en base (professeur destinataire, départ, domaines, messages plus récents
  du même rendez-vous) est lu une fois pour la page (notifications.services.SkipContext), et non pour chaque ligne.
  Le nombre de requêtes ne dépend plus du nombre de lignes, et le motif affiché est exactement celui d'une lecture
  message par message (celle de l'envoi).
- Liste des inscrits (Demandes des familles) : regroupée par la base, trois requêtes quel que soit le nombre de
  rendez-vous, avec exactement le résultat de l'ancien parcours de tous les rendez-vous (recopié ici comme
  référence).
"""

import datetime as dt

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from administration import families
from administration.tests.admin_helpers import login, url
from core import timeutils
from core.models import Booking, OutboundEmail, SiteSettings, StaffUser
from core.services import booking as svc
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services as notif
from notifications.services import ERASURE_UPCOMING_STATUSES

Role = StaffUser.Role


def student(email, first="Léa", last="Martin"):
    return svc.StudentInput(student_last_name=last, student_first_name=first, email=email, instrument="Violon")


class MailPageQueriesTests(TestCase):
    """Page « E-mails » (tous les messages) : requêtes constantes, motifs identiques à ceux de l'envoi."""

    def setUp(self):
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 9, weeks_ahead=2)
        self.t0 = timeutils.now()
        self.serial = 0

    def scenario(self):
        """Un lot de messages variés, tous en attente : réservation, déplacement (messages remplacés), annulation,
        professeur parti, adresse du professeur changée, ancienne clé sans professeur."""
        self.serial += 1
        n = self.serial
        teacher = make_teacher(
            f"Professeur {n}",
            notification_email=f"prof{n}@montlucon.fr",
            notify_each_event=True,
            windows=((1, "08:00", "19:00"),),
        )
        account = make_user(Role.PROFESSOR, teacher=teacher, all_teachers=False)
        first = svc.create_booking(
            teacher_id=teacher.pk, starts_at=self.start, student=student(f"a{n}@example.invalid"), now=self.t0
        )[0]
        svc.move_booking(
            booking_id=first.pk,
            new_starts_at=self.start + dt.timedelta(hours=1),
            expected_version=first.version,
            actor=svc.Actor.family(),
            now=self.t0,
            keep_duration=False,
        )
        second = svc.create_booking(
            teacher_id=teacher.pk,
            starts_at=self.start + dt.timedelta(hours=3),
            student=student(f"b{n}@example.invalid"),
            now=self.t0,
        )[0]
        svc.cancel_booking(booking_id=second.pk, expected_version=second.version, actor=svc.Actor.family(), now=self.t0)
        # Ancienne clé de notification, sans professeur (avant la règle « même professeur »).
        OutboundEmail.objects.create(
            kind="teacher_event",
            dedupe_key=f"teacher:created:{first.pk}:v9",
            to_address=teacher.notification_email,
            subject="Ancienne clé",
            body_text="texte",
            booking=first,
        )
        if n % 3 == 0:
            account.is_active = False
            account.save()
        elif n % 3 == 1:
            teacher.notification_email = f"autre{n}@montlucon.fr"
            teacher.save()
        # Tout reste en file, une partie en échec.
        OutboundEmail.objects.filter(pk__in=list(OutboundEmail.objects.values_list("pk", flat=True))[::2]).update(
            status=OutboundEmail.Status.FAILED
        )

    def page_queries(self):
        login(self.client, self.admin)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url("mail"), {"state": "tous"})
        self.assertEqual(response.status_code, 200)
        return len(queries), response.context["rows"]

    def test_requetes_constantes_quel_que_soit_le_nombre_de_lignes(self):
        self.scenario()
        small, small_rows = self.page_queries()
        for _ in range(3):
            self.scenario()
        large, large_rows = self.page_queries()
        self.assertGreater(len(large_rows), len(small_rows) + 10)
        self.assertLess(len(large_rows), 50)  # une seule page
        self.assertEqual(large, small)

    def test_motifs_identiques_a_une_lecture_message_par_message(self):
        site = SiteSettings.load()
        site.notification_domains = "montlucon.fr"
        site.save()
        for _ in range(4):
            self.scenario()
        _, rows = self.page_queries()
        reasons = set()
        for row in rows:
            if not row["unsent"]:
                continue
            email = OutboundEmail.objects.select_related("booking").get(pk=row["mail"].pk)
            with self.subTest(kind=email.kind, key=email.dedupe_key):
                expected = notif.skip_reason(email, timeutils.now()) or ""
                self.assertEqual(row["stale"], expected)
                reasons.add(expected)
        # Le jeu de données couvre bien les différents motifs.
        for reason in (
            "",
            notif.TEACHER_LEFT_REASON,
            notif.TEACHER_ADDRESS_CHANGED_REASON,
            "Un message plus récent sur ce rendez-vous le remplace : non envoyé.",
        ):
            self.assertIn(reason, reasons)

    def test_domaine_non_autorise_et_professeur_supprime(self):
        self.scenario()
        site = SiteSettings.load()
        site.notification_domains = "exemple.fr"
        site.save()
        emails = list(OutboundEmail.objects.select_related("booking", "booking__teacher"))
        context = notif.SkipContext(emails)
        for email in emails:
            with self.subTest(kind=email.kind, key=email.dedupe_key):
                if email.status in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
                    self.assertEqual(
                        notif.skip_reason(email, self.t0, context), notif.skip_reason(email, self.t0)
                    )


def reference_family_rows(now):
    """L'ancien calcul de la liste des inscrits (version 1.4.2) : un parcours de TOUS les rendez-vous."""
    rows = {}
    bookings = (
        Booking.objects.filter(anonymized_at__isnull=True)
        .order_by("-starts_at", "-pk")
        .values_list("pk", "email", "student_first_name", "student_last_name", "starts_at", "ends_at", "status")
    )
    for pk, email, first_name, last_name, starts_at, ends_at, status in bookings:
        row = rows.get(email)
        if row is None:
            row = rows[email] = families.FamilyRow(pk=pk)
        row.add_student(first_name, last_name)
        row.total += 1
        if status in ERASURE_UPCOMING_STATUSES and ends_at > now:
            row.upcoming += 1
            row.next_start = starts_at
        elif starts_at <= now and row.last_start is None:
            row.last_start = starts_at
    return sorted(rows.values(), key=lambda row: row.sort_key)


def as_tuples(rows):
    return [(r.pk, r.students, r.total, r.upcoming, r.next_start, r.last_start) for r in rows]


class FamilyRowsTests(TestCase):
    def setUp(self):
        self.now = timeutils.now()

    def family(self, n):
        """Une famille : deux enfants, des écritures différentes du même élève, rendez-vous passés, à venir,
        annulés, deux rendez-vous à la même heure chez deux professeurs, un rendez-vous anonymisé."""
        email = f"famille{n}@example.invalid"
        teachers = [make_teacher(windows=()) for _ in range(2)]
        base = self.now.replace(microsecond=0, second=0) + dt.timedelta(minutes=n)
        S = Booking.Status
        specs = [
            (-60, "Léa", "Martin", S.ATTENDED, 0),
            (-30, "lea", "MARTIN", S.CONFIRMED, 0),
            (-2, "Tom", "Martin", S.CANCELLED, 1),
            (5, "Tom", "Martin", S.CONFIRMED, 0),
            (5, "Zoé", "Martin", S.CONFIRMED, 1),  # même heure, autre professeur
            (12, "Léa ", " Martin", S.PENDING, 0),
            (20, "Tom", "Martin", S.CANCELLED, 0),
        ]
        for days, first, last, status, teacher in specs:
            make_booking(
                teachers[teacher],
                base + dt.timedelta(days=days),
                email=email,
                student_first_name=first,
                student_last_name=last,
                status=status,
            )
        make_booking(
            teachers[0], base - dt.timedelta(days=400), email=email, anonymized_at=self.now, status=S.ATTENDED
        )
        # Rendez-vous en cours (commencé, pas fini) : à venir pour l'effacement.
        make_booking(
            teachers[1], self.now - dt.timedelta(minutes=10), minutes=60, email=email, student_first_name="Ana"
        )

    def test_meme_resultat_que_l_ancien_calcul(self):
        for n in range(4):
            self.family(n)
        make_booking(make_teacher(windows=()), self.now + dt.timedelta(days=3), email="seul@example.invalid")
        self.assertEqual(as_tuples(families.family_rows(self.now)), as_tuples(reference_family_rows(self.now)))

    def test_trois_requetes_quel_que_soit_le_nombre_de_rendez_vous(self):
        self.family(0)
        with self.assertNumQueries(3):
            families.family_rows(self.now)
        for n in range(1, 8):
            self.family(n)
        with self.assertNumQueries(3):
            rows = families.family_rows(self.now)
        self.assertEqual(len(rows), 8)

    def test_liste_vide(self):
        with self.assertNumQueries(3):
            self.assertEqual(families.family_rows(self.now), [])
