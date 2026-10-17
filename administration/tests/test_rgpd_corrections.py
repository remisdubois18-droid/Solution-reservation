"""Corrections de la relecture adversariale des pages RGPD (administration/views_rgpd.py, erase_personal_data)."""

from unittest import mock

from django.urls import reverse

from administration.tests.test_rgpd_interface import EMAIL, RgpdTestCase, url
from core.models import Booking, DataAccessLog, PrivacyRequest, SecurityEvent
from core.tests.factories import make_booking, make_teacher, next_weekday
from notifications import services


def booking_appears_when_teachers_are_locked(teacher):
    """Simule une réservation (même adresse, autre professeur) faite juste avant les verrous de l'effacement."""
    real = services.Teacher

    class Objects:
        @staticmethod
        def select_for_update():
            make_booking(teacher, next_weekday(4, hour=16), email=EMAIL)
            return real.objects.select_for_update()

    class FakeTeacher:
        objects = Objects

    return mock.patch.object(services, "Teacher", FakeTeacher)


class LimiteDeRechercheTests(RgpdTestCase):
    def test_les_pages_d_execution_comptent_dans_la_limite(self):
        for _ in range(30):
            self.client.post(url("rgpd_erase"), {"effacement-email": "inconnu@example.invalid"})
        response = self.client.post(url("rgpd_extract"), {"extrait-email": EMAIL})
        self.assertRedirects(response, url("rgpd"))
        response = self.client.post(url("rgpd_erase"), {"effacement-email": EMAIL})
        self.assertRedirects(response, url("rgpd"))
        self.assertFalse(DataAccessLog.objects.exists())


class NumeroDeDemandeTests(RgpdTestCase):
    def test_numero_sans_donnee_personnelle(self):
        for bad in ("Dupont Marie", "x@example.invalid", "DUPONTMARIE12", "DPO 2026 Durand"):
            self.assertEqual(self.erase(request_number=bad).status_code, 400, bad)
        self.assertFalse(self.anonymized(self.past))

    def test_formats_acceptes(self):
        self.assertEqual(self.erase(request_number="dpo-2026-014").status_code, 302)
        self.assertEqual(PrivacyRequest.objects.get().request_number, "DPO-2026-014")


class CourseSousVerrouTests(RgpdTestCase):
    def test_reservation_entre_l_apercu_et_le_verrou(self):
        other = make_teacher(windows=((4, "09:00", "18:00"),))
        with booking_appears_when_teachers_are_locked(other):
            response = self.erase()
        self.assertEqual(response.status_code, 409)
        self.assertFalse(self.anonymized(self.past))
        self.assertFalse(PrivacyRequest.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="privacy_erasure_conflict").exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="erase_personal_data").exists())

    def test_commande_reservation_pendant_l_effacement(self):
        other = make_teacher(windows=((4, "09:00", "18:00"),))
        with booking_appears_when_teachers_are_locked(other), self.assertRaises(services.ErasureError):
            services.erase_personal_data(email=EMAIL, cancel_future=True)
        self.assertFalse(self.anonymized(self.past))

    def test_selection_differente_de_l_apercu(self):
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data(email=EMAIL, cancel_future=True, expected_references=[self.past.reference])
        self.assertFalse(self.anonymized(self.past))

    def test_journal_nombre_reellement_annule(self):
        Booking.objects.filter(pk=self.future.pk).update(status=Booking.Status.CANCELLED)
        services.erase_personal_data(email=EMAIL)
        self.assertEqual(SecurityEvent.objects.get(kind="erase_personal_data").detail["cancelled_future"], 0)


class JournalTests(RgpdTestCase):
    def test_requete_head_non_journalisee(self):
        self.client.head(reverse("staff:booking_detail", args=[self.past.pk]))
        self.assertFalse(DataAccessLog.objects.exists())

    def test_gros_export_retrouve_par_reference(self):
        export = DataAccessLog.objects.create(user=self.admin, kind=DataAccessLog.Kind.EXPORT, count=900)
        DataAccessLog.objects.create(user=self.admin, kind=DataAccessLog.Kind.LIST, references=["AUTRE123"], count=1)
        response = self.client.get(url("access_log"), {"reference": self.past.reference})
        self.assertEqual([row["entry"].pk for row in response.context["rows"]], [export.pk])


class EffacementCompletTests(RgpdTestCase):
    def test_ip_de_la_famille_effacee_du_journal_de_securite(self):
        from core.models import SecurityEvent

        family = SecurityEvent.objects.create(kind="public_booking_created", ip="192.0.2.7", detail={"booking": self.past.pk})
        agent = SecurityEvent.objects.create(
            kind="staff_booking_updated", ip="192.0.2.8", user=self.admin, detail={"booking": self.past.pk}
        )
        other = SecurityEvent.objects.create(kind="public_booking_created", ip="192.0.2.9", detail={"booking": self.other.pk})
        services.erase_personal_data(reference=self.past.reference)
        for event in (family, agent, other):
            event.refresh_from_db()
        self.assertIsNone(family.ip)
        self.assertEqual(agent.ip, "192.0.2.8")
        self.assertEqual(other.ip, "192.0.2.9")

    def test_recapitulatif_en_echec_efface(self):
        from core.models import OutboundEmail

        failed = OutboundEmail.objects.create(
            kind=services.DIGEST_KIND, dedupe_key=f"digest:{self.teacher.pk}:2026-01-01", to_address="p@example.invalid",
            subject="Récapitulatif", body_text="Secretnom Secretprenom", status=OutboundEmail.Status.FAILED,
        )
        services.erase_personal_data(reference=self.past.reference)
        failed.refresh_from_db()
        self.assertNotIn("Secretnom", failed.body_text)

    def test_numero_ressemblant_a_un_telephone_refuse(self):
        for bad in ("0612345678", "06.12.34.56.78", "1850375123456"):
            self.assertEqual(self.erase(request_number=bad).status_code, 400, bad)

    def test_adresse_saisie_en_pleine_chasse_retrouvee(self):
        preview = self.search(email="SECRET-FAMILLE@ＥＸＡＭＰＬＥ.invalid").context["preview"]
        self.assertEqual(len(preview.bookings), 2)


class ExtraitCompletTests(RgpdTestCase):
    def test_consultations_sans_nom_d_agent(self):
        agent = self.admin
        DataAccessLog.objects.create(user=agent, kind=DataAccessLog.Kind.DETAIL, references=[self.past.reference], count=1)
        data = __import__("json").loads(self.extract(output="json").content)
        self.assertIn("Fiche d'un rendez-vous", [item["type"] for item in data["consultations"]])
        self.assertNotIn(agent.full_name, str(data["consultations"]))

    def test_autres_rendez_vous_de_l_adresse_signales(self):
        response = self.extract(criterion={"reference": self.past.reference})
        self.assertContains(response, "recherchez par adresse pour un extrait complet")


class JournalPagesSupplementairesTests(RgpdTestCase):
    def test_modification_reaffichee_journalisee(self):
        self.client.post(reverse("staff:booking_edit", args=[self.future.pk]), {"version": "999"})
        self.client.post(reverse("staff:booking_edit", args=[self.future.pk]), {"version": str(self.future.version)})
        self.assertTrue(DataAccessLog.objects.filter(kind=DataAccessLog.Kind.EDIT).exists())

    def test_blocage_depuis_une_annulation_en_masse(self):
        from core.models import BulkCancellation

        operation = BulkCancellation.objects.create(key="b" * 32, reason="Spam", cancelled_ids=[self.future.pk])
        response = self.client.get(url("blocklist_from_operation", pk=operation.pk))
        self.assertEqual(response.status_code, 200)
        entry = DataAccessLog.objects.get(kind=DataAccessLog.Kind.BULK)
        self.assertEqual(entry.references, [self.future.reference])
