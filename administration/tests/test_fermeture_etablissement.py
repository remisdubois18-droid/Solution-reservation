"""Fermeture de l'établissement (audit du 21/12/2026, MET-02) : une période ou des jours fériés fermés pour tous les
professeurs, avec l'aperçu des rendez-vous concernés, sans doublon, et « Rouvrir pour tous »."""

import datetime as dt
import uuid
from unittest import mock

from django.urls import reverse
from django.utils.html import escape

from administration.tests.test_admin_teachers import teacher_data
from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    future_day,
    main_url,
    make_booking,
    make_teacher,
    paris,
    url,
)
from core import timeutils
from core.models import AvailabilityException, Booking, BulkCancellation, OutboundEmail, Profile, StaffUser, Teacher
from core.services import availability, bulk_limits, openings, school_closure
from core.tests.factories import make_user

Role = StaffUser.Role


def period_data(day, **overrides):
    data = {"all_day": "on", "start_date": day.isoformat(), "start_time": "", "end_date": "", "end_time": "",
            "reason": "Vacances de printemps"}
    data.update(overrides)
    return data


class SchoolClosureTestCase(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.tuesday = future_day(1)
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        self.b1 = make_booking(self.teacher, paris(self.tuesday, 14, 0), student_first_name="Léa",
                               email="famille1@example.invalid", phone="0611111111")
        self.b2 = make_booking(self.other, paris(self.wednesday, 10, 0), student_first_name="Hugo",
                               email="famille2@example.invalid", phone="0622222222")
        # Du mardi au mercredi : un rendez-vous chez chacun des deux professeurs.
        self.data = period_data(self.tuesday, end_date=self.wednesday.isoformat())

    def post(self, choice=None, data=None, affected=None, client=None):
        data = dict(data or self.data)
        if choice:
            data["choice"] = choice
            data["affected"] = affected if affected is not None else f"{self.b1.pk},{self.b2.pk}"
            data.setdefault("teachers", ",".join(str(pk) for pk in Teacher.objects.values_list("pk", flat=True)))
        return (client or self.client).post(url("school_add"), data)

    def closures(self):
        return AvailabilityException.objects.filter(kind=Kind.CLOSED)


class GardeFousTests(SchoolClosureTestCase):
    def test_professeur_ajoute_depuis_l_apercu_rien_n_est_ferme(self):
        shown = f"{self.teacher.pk},{self.other.pk}"
        make_teacher("Nadia Nouvelle")
        for choice in ("keep", "cancel"):
            with self.subTest(choice=choice):
                response = self.post(choice, data={**self.data, "teachers": shown})
                self.assertContains(response, "Rien n'a été enregistré")
                self.assertFalse(self.closures().exists())
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)

    def test_trop_de_rendez_vous_pour_annuler_ici(self):
        with mock.patch.object(school_closure, "MAX_CANCELLATIONS", 1):
            preview = self.post()
            self.assertContains(preview, "Annulation en masse")
            self.assertNotContains(preview, 'value="cancel"')
            self.post("cancel")  # demande fabriquée : refusée aussi
            self.assertFalse(self.closures().exists())
            self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)
            self.post("keep")
        self.assertEqual(self.closures().count(), 2)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)


class DroitsTests(SchoolClosureTestCase):
    def test_l_administrateur_voit_les_pages_et_le_lien(self):
        for page in (url("school"), url("school_add"), url("school_holidays")):
            with self.subTest(page=page):
                self.assertEqual(self.client.get(page).status_code, 200)
        self.assertContains(self.client.get(main_url(self.teacher)), url("school"))

    def test_un_professeur_ne_ferme_pas_l_etablissement(self):
        client = self.client_for(self.professor())
        for page in (url("school"), url("school_add"), url("school_holidays")):
            with self.subTest(page=page):
                self.assertEqual(client.get(page).status_code, 403)
        self.assertEqual(self.post("keep", client=client).status_code, 403)
        self.assertFalse(self.closures().exists())
        self.assertNotContains(client.get(main_url(self.teacher)), url("school"))
        self.assertTrue(self.events("availability_refused").exists())

    def test_un_gestionnaire_limite_a_une_partie_des_professeurs_est_refuse(self):
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.add(self.teacher)
        client = self.client_for(manager)
        self.assertEqual(client.get(url("school_add")).status_code, 403)
        self.assertEqual(self.post("keep", client=client).status_code, 403)
        self.assertFalse(self.closures().exists())

    def test_un_gestionnaire_de_tous_les_professeurs_peut(self):
        client = self.client_for(make_user(role=Role.MANAGER, all_teachers=True))
        self.assertEqual(client.get(url("school_add")).status_code, 200)

    def test_get_ne_modifie_rien(self):
        self.client.get(url("school_add"), self.data | {"choice": "keep"})
        self.assertFalse(self.closures().exists())


class FermerUnePeriodeTests(SchoolClosureTestCase):
    def test_apercu_tous_les_professeurs_sans_coordonnees(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.closures().exists())  # rien d'enregistré à l'aperçu
        rows = response.context["rows"]
        self.assertEqual([row["student"] for row in rows], [self.b1.student_name, self.b2.student_name])
        self.assertEqual([row["teacher"] for row in rows], ["Alice Martin", "Bruno Petit"])
        for secret in ("famille1@example.invalid", "0611111111", "famille2@example.invalid"):
            self.assertNotContains(response, secret)

    def test_fermer_sans_toucher_aux_rendez_vous(self):
        response = self.post("keep")
        self.assertRedirects(response, url("school"), fetch_redirect_response=False)
        closures = list(self.closures())
        self.assertEqual({item.teacher_id for item in closures}, {self.teacher.pk, self.other.pk})
        self.assertEqual(len({item.school_closure for item in closures}), 1)
        self.assertIsNotNone(closures[0].school_closure)
        self.assertEqual({item.reason for item in closures}, {"Vacances de printemps"})
        for teacher, day in ((self.teacher, self.tuesday), (self.other, self.wednesday)):
            self.assertEqual(availability.free_slots_by_day(teacher, day, day).get(day, []), [])
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)
        self.assertTrue(self.events("availability_school_closure_created").exists())

    def test_fermer_et_annuler_previent_les_familles(self):
        self.post("cancel")
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 2)
        addresses = set(OutboundEmail.objects.values_list("to_address", flat=True))
        self.assertTrue({"famille1@example.invalid", "famille2@example.invalid"} <= addresses)

    def test_liste_changee_rien_n_est_enregistre(self):
        response = self.post("cancel", affected=str(self.b1.pk))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["changed"])
        self.assertFalse(self.closures().exists())
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)

    def test_pas_de_doublon_et_un_nouveau_professeur_rejoint_la_meme_fermeture(self):
        self.post("keep")
        late = make_teacher("Chloé Nouvelle", windows=((1, "09:00", "12:00"),))
        self.post("keep")
        closures = list(self.closures())
        self.assertEqual(len(closures), 3)
        self.assertEqual({item.teacher_id for item in closures}, {self.teacher.pk, self.other.pk, late.pk})
        self.assertEqual(len({item.school_closure for item in closures}), 1)

    def test_fermeture_deja_en_place_gardee(self):
        own = self.make_closure(self.teacher, paris(self.tuesday, 0), paris(self.tuesday + dt.timedelta(days=2), 0))
        self.post("keep")
        self.assertEqual(self.closures().filter(teacher=self.teacher).get(), own)
        self.assertIsNone(own.school_closure)


class JoursFeriesTests(SchoolClosureTestCase):
    def test_jours_proposes_et_coches(self):
        response = self.client.get(url("school_holidays"))
        form = response.context["form"]
        self.assertTrue(8 <= len(form.holidays) <= 12)
        self.assertEqual(form.initial["days"], [day.isoformat() for day, _name in form.holidays])

    def test_fermer_des_jours_feries(self):
        form = self.client.get(url("school_holidays")).context["form"]
        (first, first_name), (second, _name) = form.holidays[:2]
        days = [first.isoformat(), second.isoformat()]
        teachers = f"{self.teacher.pk},{self.other.pk}"
        data = {"days": days, "choice": "keep", "affected": "", "teachers": teachers}
        response = self.client.post(url("school_holidays"), data)
        self.assertRedirects(response, url("school"), fetch_redirect_response=False)
        closures = self.closures()
        self.assertEqual(closures.count(), 4)  # 2 jours × 2 professeurs
        reasons = set(closures.filter(starts_at=paris(first, 0)).values_list("reason", flat=True))
        self.assertEqual(reasons, {f"Jour férié\u00a0: {first_name}"})
        self.assertEqual(closures.values("school_closure").distinct().count(), 2)
        # Déjà fermés pour tous : signalés, plus cochés d'office.
        form = self.client.get(url("school_holidays")).context["form"]
        self.assertNotIn(first.isoformat(), form.initial["days"])
        self.assertIn("déjà fermé", dict(form.fields["days"].choices)[first.isoformat()])

    def test_jour_inconnu_refuse(self):
        response = self.client.post(url("school_holidays"), {"days": ["2027-02-03"], "choice": "keep"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(self.closures().exists())


class RouvrirPourTousTests(SchoolClosureTestCase):
    def test_rouvrir_retire_les_fermetures_de_l_etablissement_seulement(self):
        self.post("keep")
        own = self.make_closure(self.other, paris(self.tuesday, 0), paris(self.tuesday, 12))
        key = self.closures().exclude(pk=own.pk).first().school_closure
        page = self.client.get(url("school_reopen", key))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.closures().count(), 3)  # GET : rien de modifié
        self.client.post(url("school_reopen", key))
        self.assertEqual(list(self.closures()), [own])
        self.assertTrue(self.events("availability_school_closure_reopened").exists())

    def test_fermeture_commencee_sa_partie_passee_reste(self):
        self.post("keep")
        key = self.closures().first().school_closure
        started = timeutils.now() - dt.timedelta(days=1)
        self.closures().update(starts_at=started)
        before = timeutils.now()
        self.client.post(url("school_reopen", key))
        rows = list(self.closures())
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row.starts_at, started)
            self.assertTrue(before <= row.ends_at <= timeutils.now())

    def test_fermeture_deplacee_n_est_plus_celle_de_l_etablissement(self):
        self.post("keep")
        moved = self.closures().get(teacher=self.teacher)
        key = moved.school_closure
        later = moved.starts_at + dt.timedelta(days=21)
        openings.reschedule(moved.pk, starts_at=later, ends_at=later + dt.timedelta(days=1))
        moved.refresh_from_db()
        self.assertIsNone(moved.school_closure)
        self.client.post(url("school_reopen", key))
        self.assertEqual(list(self.closures()), [moved])  # « Rouvrir pour tous » ne la retire pas

    def test_inconnue(self):
        self.assertEqual(self.client.get(url("school_reopen", "0b0c2f1e-1111-4222-8333-444455556666")).status_code,
                         404)

    def test_liste(self):
        self.post("keep")
        response = self.client.get(url("school"))
        self.assertEqual(len(response.context["rows"]), 1)
        self.assertEqual(response.context["rows"][0]["teachers"], 2)
        self.assertEqual(response.context["rows"][0]["missing"], 0)


class AnnulerAvecLaFermetureTests(SchoolClosureTestCase):
    """Annuler les rendez-vous de la période : droit « Annulation en masse » et mêmes plafonds horaires."""

    def planner(self, **rights):
        profile = Profile.objects.create(
            name=f"Planning {Profile.objects.count()}",
            code=f"planning-{Profile.objects.count()}",
            availability="write",
            **{"bookings": "write", "bulk_cancel": False, **rights},
        )
        user = make_user(role=Role.MANAGER, all_teachers=True)
        user.apply_profile(profile)
        user.save()
        return self.client_for(user)

    def test_sans_le_droit_fermer_oui_annuler_non(self):
        for rights in ({}, {"bookings": "read", "bulk_cancel": True}):
            with self.subTest(rights=rights):
                client = self.planner(**rights)
                preview = self.post(client=client)
                self.assertContains(preview, "Votre profil ne permet pas d'annuler", html=False)
                self.assertNotContains(preview, 'value="cancel"')
                self.assertEqual(self.post("cancel", client=client).status_code, 403)
                self.assertFalse(self.closures().exists())
                self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)
        client = self.planner()
        self.assertRedirects(self.post("keep", client=client), url("school"), fetch_redirect_response=False)
        self.assertEqual(self.closures().count(), 2)

    def test_avec_le_droit_l_operation_est_tracee(self):
        self.assertEqual(self.post("cancel", client=self.planner(bulk_cancel=True)).status_code, 302)
        operation = BulkCancellation.objects.get()
        self.assertEqual(set(operation.cancelled_ids), {self.b1.pk, self.b2.pk})
        self.assertEqual((operation.requested, operation.skipped, operation.notify_family), (2, 0, True))
        self.assertEqual(operation.reason, "Vacances de printemps")
        self.assertIsNotNone(operation.finished_at)
        self.assertEqual(self.client.get(reverse("staff:bulk_result", args=[operation.pk])).status_code, 200)

    def test_plafonds_horaires_communs(self):
        BulkCancellation.objects.create(
            key="avant", created_by=self.admin, reason="x", notify_family=True, cancelled_ids=[1, 2]
        )
        with mock.patch.object(bulk_limits, "HOURLY_FAMILY_EMAILS", 3):
            response = self.post("cancel")
            self.assertEqual(response.status_code, 429)
            self.assertFalse(self.closures().exists())
            self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)
            self.assertEqual(self.post("keep").status_code, 302)
        self.assertEqual(BulkCancellation.objects.count(), 1)

    def test_plafond_atteint_par_une_operation_simultanee(self):
        """Le premier contrôle passe, une autre fermeture est enregistrée, le second (sous verrou) refuse tout."""
        with mock.patch.object(bulk_limits, "refusal", side_effect=[None, "plafond"]):
            response = self.post("cancel")
        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.closures().exists())
        self.assertFalse(BulkCancellation.objects.exists())
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 2)


class ProfesseurAjouteEnsuiteTests(SchoolClosureTestCase):
    def test_un_nouveau_professeur_recoit_les_fermetures_a_venir(self):
        self.post("keep")
        group = school_closure.upcoming_groups()[0]
        past = timeutils.now() - dt.timedelta(days=30)
        self.make_closure(self.teacher, past, past + dt.timedelta(days=1))
        AvailabilityException.objects.filter(starts_at=past).update(school_closure=uuid.uuid4())
        response = self.client.post(reverse("administration:teacher_create"), teacher_data(), follow=True)
        added = Teacher.objects.exclude(pk__in=[self.teacher.pk, self.other.pk]).get()
        closure = self.closures().get(teacher=added)
        self.assertEqual(
            (closure.school_closure, closure.starts_at, closure.ends_at, closure.reason),
            (group.key, group.starts_at, group.ends_at, "Vacances de printemps"),
        )
        self.assertContains(response, escape("Les fermetures de l'établissement à venir s'appliquent aussi"))
        self.assertEqual(self.client.get(url("school")).context["rows"][0]["missing"], 0)

    def test_aussi_avec_un_compte_existant(self):
        self.post("keep")
        account = make_user(role=Role.READER)
        self.client.post(
            reverse("administration:teacher_create"), teacher_data(account_email=account.email, link_account="on")
        )
        account.refresh_from_db()
        self.assertIsNotNone(account.teacher)
        self.assertEqual(self.closures().filter(teacher=account.teacher).count(), 1)

    def test_sans_fermeture_aucun_message(self):
        response = self.client.post(reverse("administration:teacher_create"), teacher_data(), follow=True)
        self.assertNotContains(response, "appliquent aussi")
        self.assertFalse(self.closures().exists())
