"""Journal des consultations de données personnelles (core/access_log.py, limite n° 7 de docs/securite/mesures.md).

Chaque page qui affiche les coordonnées d'une famille écrit UNE ligne (agent, type d'accès, références, nombre),
jamais la donnée elle-même ; rien n'est écrit quand aucune coordonnée n'est montrée.
"""

import datetime as dt
import json

from django.test import TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login, make_mail
from core import access_log, timeutils
from core.models import DataAccessLog, SiteSettings, StaffUser
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services

Role = StaffUser.Role
Kind = DataAccessLog.Kind
SECRETS = ("Secretnom", "secret-famille@example.invalid", "0611223344")


class JournalTestCase(TestCase):
    def setUp(self):
        self.teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        self.booking = make_booking(
            self.teacher,
            next_weekday(1, hour=10),
            student_last_name="Secretnom",
            email="secret-famille@example.invalid",
            phone="0611223344",
        )
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.reader = make_user(Role.READER, contacts="none")

    def as_user(self, user):
        self.client.logout()
        login(self.client, user)

    def entries(self, kind=None):
        entries = DataAccessLog.objects.all()
        return entries.filter(kind=kind) if kind else entries

    def assert_no_personal_data(self):
        for entry in self.entries():
            dumped = json.dumps([entry.kind, entry.references, entry.count])
            for secret in SECRETS:
                self.assertNotIn(secret, dumped)


class PagesJournaliseesTests(JournalTestCase):
    def test_fiche_d_un_rendez_vous(self):
        self.as_user(self.admin)
        self.client.get(reverse("staff:booking_detail", args=[self.booking.pk]))
        entry = self.entries(Kind.DETAIL).get()
        self.assertEqual(entry.user, self.admin)
        self.assertEqual(entry.references, [self.booking.reference])
        self.assertEqual(entry.count, 1)
        self.assert_no_personal_data()

    def test_fiche_en_boite_de_dialogue(self):
        self.as_user(self.admin)
        self.client.get(reverse("staff:booking_detail", args=[self.booking.pk]) + "?fragment=1")
        self.assertEqual(self.entries(Kind.DETAIL).count(), 1)

    def test_fiche_sans_habilitation_aux_coordonnees_non_journalisee(self):
        self.as_user(self.reader)
        response = self.client.get(reverse("staff:booking_detail", args=[self.booking.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.entries().exists())

    def test_rendez_vous_anonymise_non_journalise(self):
        services.erase_personal_data(reference=self.booking.reference, cancel_future=True)
        self.as_user(self.admin)
        self.client.get(reverse("staff:booking_detail", args=[self.booking.pk]))
        self.assertFalse(self.entries(Kind.DETAIL).exists())

    def test_liste_des_reservations_une_ligne_par_page(self):
        other = make_booking(self.teacher, next_weekday(1, hour=11), email="autre@example.invalid")
        self.as_user(self.admin)
        self.client.get(reverse("staff:bookings"))
        entry = self.entries(Kind.LIST).get()
        self.assertEqual(sorted(entry.references), sorted([self.booking.reference, other.reference]))
        self.assertEqual(entry.count, 2)
        self.assert_no_personal_data()

    def test_liste_sans_habilitation_non_journalisee(self):
        self.as_user(self.reader)
        self.client.get(reverse("staff:bookings"))
        self.assertFalse(self.entries().exists())

    def test_liste_avec_habilitation_limitee_ne_compte_que_les_coordonnees_montrees(self):
        other_teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        shown = make_booking(other_teacher, next_weekday(1, hour=12))
        prof = make_user(Role.PROFESSOR, teacher=other_teacher, contacts="own")
        self.as_user(prof)
        self.client.get(reverse("staff:bookings"))
        entry = self.entries(Kind.LIST).get()
        self.assertEqual(entry.references, [shown.reference])

    def test_formulaire_de_modification(self):
        self.as_user(self.admin)
        self.client.get(reverse("staff:booking_edit", args=[self.booking.pk]))
        self.assertEqual(self.entries(Kind.EDIT).get().references, [self.booking.reference])

    def test_annulation_en_masse_recherche_par_adresse(self):
        self.as_user(self.admin)
        response = self.client.get(
            reverse("staff:bulk_search"), {"email": "secret-famille@example.invalid", "statut": "a_venir"}
        )
        self.assertEqual(response.status_code, 200)
        entry = self.entries(Kind.BULK).get()
        self.assertEqual(entry.references, [self.booking.reference])
        self.assert_no_personal_data()

    def test_export_complet(self):
        self.as_user(self.admin)
        response = self.client.post(reverse("reports:export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 200)
        entry = self.entries(Kind.EXPORT).get()
        self.assertEqual(entry.count, 1)
        self.assertEqual(entry.references, [self.booking.reference])

    def test_page_d_export_sans_telechargement_non_journalisee(self):
        self.as_user(self.admin)
        self.client.get(reverse("reports:export_all"))
        self.assertFalse(self.entries().exists())

    def test_file_des_e_mails(self):
        make_mail(to="secret-famille@example.invalid", booking=self.booking)
        make_mail(kind="staff_invitation", to="agent@example.invalid")
        self.as_user(self.admin)
        # « À traiter » (vue par défaut) ne montre pas ces e-mails en attente depuis peu : rien n'est noté.
        self.client.get(reverse("administration:mail"))
        self.assertFalse(self.entries(Kind.MAIL).exists())
        self.client.get(reverse("administration:mail"), {"state": "tous"})
        entry = self.entries(Kind.MAIL).get()
        self.assertEqual(entry.count, 1)  # l'invitation d'un agent ne compte pas
        self.assertEqual(entry.references, [self.booking.reference])
        self.assert_no_personal_data()

    def test_detail_d_un_e_mail(self):
        mail = make_mail(to="secret-famille@example.invalid")
        self.as_user(self.admin)
        self.client.get(reverse("administration:mail_detail", args=[mail.pk]))
        self.assertEqual(self.entries(Kind.MAIL).get().count, 1)

    def test_file_des_e_mails_adresses_masquees_non_journalisee(self):
        make_mail(to="secret-famille@example.invalid")
        admin = make_user(Role.ADMIN, contacts="own")
        self.as_user(admin)
        self.client.get(reverse("administration:mail"))
        self.assertFalse(self.entries().exists())


class PurgeDuJournalTests(JournalTestCase):
    def test_purge_selon_la_duree_reglee(self):
        now = timeutils.now()
        old = DataAccessLog.objects.create(user=self.admin, kind=Kind.DETAIL, references=["A"], count=1)
        recent = DataAccessLog.objects.create(user=self.admin, kind=Kind.DETAIL, references=["B"], count=1)
        DataAccessLog.objects.filter(pk=old.pk).update(at=now - dt.timedelta(days=200))
        DataAccessLog.objects.filter(pk=recent.pk).update(at=now - dt.timedelta(days=100))
        site = SiteSettings.load()
        site.access_log_retention_months = 6
        site.save()
        report = services.purge_old_data(now=now)
        self.assertEqual(report.access_logs, 1)
        self.assertFalse(DataAccessLog.objects.filter(pk=old.pk).exists())
        self.assertTrue(DataAccessLog.objects.filter(pk=recent.pk).exists())

    def test_duree_par_defaut_un_an(self):
        self.assertEqual(SiteSettings.load().access_log_retention_months, 12)
        now = timeutils.now()
        entry = DataAccessLog.objects.create(user=self.admin, kind=Kind.LIST, count=3)
        DataAccessLog.objects.filter(pk=entry.pk).update(at=now - dt.timedelta(days=300))
        services.purge_old_data(now=now)
        self.assertTrue(DataAccessLog.objects.filter(pk=entry.pk).exists())


class EcritureTests(JournalTestCase):
    def test_trop_de_references_seul_le_nombre_est_garde(self):
        class Request:
            user = self.admin

        references = [f"R{index:06d}" for index in range(DataAccessLog.MAX_REFERENCES + 1)]
        entry = access_log.record(Request(), Kind.EXPORT, references)
        self.assertEqual(entry.references, [])
        self.assertEqual(entry.count, DataAccessLog.MAX_REFERENCES + 1)

    def test_rien_sans_agent_ni_ligne(self):
        class Anonymous:
            user = None

        class Request:
            user = self.admin

        self.assertIsNone(access_log.record(Anonymous(), Kind.DETAIL, ["A"]))
        self.assertIsNone(access_log.record(Request(), Kind.LIST, []))
        self.assertFalse(DataAccessLog.objects.exists())
