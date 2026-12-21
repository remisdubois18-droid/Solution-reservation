"""Fermeture de l'établissement pour tous les professeurs (audit MET-02) et jours fériés français pré-remplis."""

import datetime as dt
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse

from administration import views_establishment
from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    future_day,
    make_booking,
    make_teacher,
    messages_with_level,
    page_text,
    paris,
)
from core import permissions
from core.models import AvailabilityException, Booking, OutboundEmail, StaffUser, Teacher
from core.services import availability, holidays
from core.tests.factories import make_user

Role = StaffUser.Role
URL = reverse("administration:establishment_closure")


def closure_data(day, **overrides):
    data = {"all_day": "on", "start_date": day.isoformat(), "start_time": "", "end_date": "", "end_time": "",
            "reason": "Lundi de Pâques"}
    data.update(overrides)
    return data


class JoursFeriesTests(SimpleTestCase):
    # Dates de Pâques publiées (calendrier grégorien), dont des années limites de l'algorithme.
    EASTER = {
        1818: dt.date(1818, 3, 22),
        2000: dt.date(2000, 4, 23),
        2019: dt.date(2019, 4, 21),
        2024: dt.date(2024, 3, 31),
        2025: dt.date(2025, 4, 20),
        2026: dt.date(2026, 4, 5),
        2027: dt.date(2027, 3, 28),
        2028: dt.date(2028, 4, 16),
        2030: dt.date(2030, 4, 21),
        2038: dt.date(2038, 4, 25),
        2285: dt.date(2285, 3, 22),
    }

    def test_paques_sur_plusieurs_annees(self):
        for year, expected in self.EASTER.items():
            with self.subTest(year=year):
                self.assertEqual(holidays.easter_sunday(year), expected)
                self.assertEqual(holidays.easter_sunday(year).weekday(), 6)

    def test_onze_jours_feries_2026(self):
        days = {name: day for day, name in holidays.french_holidays(2026)}
        self.assertEqual(len(days), 11)
        self.assertEqual(days["Lundi de Pâques"], dt.date(2026, 4, 6))
        self.assertEqual(days["Ascension"], dt.date(2026, 5, 14))
        self.assertEqual(days["Lundi de Pentecôte"], dt.date(2026, 5, 25))
        self.assertEqual(days["Fête nationale"], dt.date(2026, 7, 14))
        self.assertEqual(days["Armistice 1918"], dt.date(2026, 11, 11))

    def test_jours_mobiles_toujours_au_bon_jour_de_la_semaine(self):
        for year in range(2020, 2061):
            days = {name: day for day, name in holidays.french_holidays(year)}
            with self.subTest(year=year):
                self.assertEqual(days["Lundi de Pâques"].weekday(), 0)
                self.assertEqual(days["Ascension"].weekday(), 3)
                self.assertEqual(days["Lundi de Pentecôte"].weekday(), 0)
                self.assertEqual([day for day, _ in holidays.french_holidays(year)],
                                 sorted(day for day, _ in holidays.french_holidays(year)))

    def test_periode_a_cheval_sur_deux_annees(self):
        found = holidays.upcoming_holidays(dt.date(2026, 12, 20), dt.date(2027, 1, 5))
        self.assertEqual(found, [(dt.date(2026, 12, 25), "Noël"), (dt.date(2027, 1, 1), "Jour de l'an")])


class FermetureEtablissementTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.day = future_day(1)  # mardi : self.teacher reçoit ce jour-là
        self.b1 = make_booking(self.teacher, paris(self.day, 14, 0), student_first_name="Léa",
                               student_last_name="Martin", email="famille1@example.invalid")
        self.b2 = make_booking(self.other, paris(self.day, 10, 0), student_first_name="Hugo",
                               student_last_name="Durand", email="famille2@example.invalid")

    def closures(self):
        return AvailabilityException.objects.filter(kind=Kind.CLOSED)

    def confirm(self, choice, affected, **overrides):
        """Envoi de l'écran de confirmation, avec la liste des professeurs montrée par l'aperçu."""
        teachers = ",".join(str(pk) for pk in Teacher.objects.values_list("pk", flat=True))
        data = {**closure_data(self.day, **overrides), "choice": choice, "affected": affected, "teachers": teachers}
        return self.client.post(URL, data)

    def test_formulaire_propose_des_jours_feries(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        labels = [item["label"] for item in response.context["holidays"]]
        self.assertGreaterEqual(len(labels), 10)  # douze mois : 11 jours fériés, parfois 10 ou 12
        self.assertTrue(any("Noël" in label for label in labels))

    def test_jour_ferie_pre_remplit_date_et_motif(self):
        response = self.client.get(URL, {"jour": "2027-03-29", "motif": "Lundi de Pâques"})
        form = response.context["form"]
        self.assertEqual(form.initial["start_date"], dt.date(2027, 3, 29))
        self.assertEqual(form.initial["reason"], "Lundi de Pâques")
        self.assertTrue(form.initial["all_day"])

    def test_apercu_liste_les_rendez_vous_de_tous_les_professeurs_sans_rien_enregistrer(self):
        response = self.client.post(URL, closure_data(self.day))
        self.assertTemplateUsed(response, "administration/establishment_closure_preview.html")
        text = page_text(response)
        for name in ("Léa Martin", "Hugo Durand", "Alice Martin", "Bruno Petit"):
            self.assertIn(name, text)
        self.assertNotIn("famille1@example.invalid", text)  # aucune coordonnée des familles
        self.assertEqual(response.context["count"], 2)
        self.assertEqual(self.closures().count(), 0)

    def test_fermer_sans_annuler_ferme_chaque_professeur(self):
        response = self.confirm("keep", f"{self.b1.pk},{self.b2.pk}")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(self.closures().values_list("teacher_id", flat=True)), {self.teacher.pk, self.other.pk})
        self.assertEqual(set(self.closures().values_list("reason", flat=True)), {"Lundi de Pâques"})
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)
        # Plus aucun créneau proposé ce jour-là.
        slots = availability.free_slots_by_day(self.teacher, self.day, self.day)
        self.assertEqual(slots[self.day], [])
        self.assertEqual(self.events("availability_establishment_closed").count(), 1)
        self.assertIn("2 rendez-vous existants restent en place", " ".join(messages_with_level(response, "success")))

    def test_fermer_et_annuler_previent_les_familles_avec_le_motif(self):
        self.confirm("cancel", f"{self.b1.pk},{self.b2.pk}", reason="")
        for booking in (self.b1, self.b2):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
            self.assertEqual(booking.cancellation_reason, "Fermeture de l'établissement")
        self.assertEqual(OutboundEmail.objects.filter(booking__in=[self.b1, self.b2]).exclude(kind__startswith="teacher")
                         .values("booking").distinct().count(), 2)

    def test_liste_changee_entre_temps_rien_n_est_annule(self):
        response = self.confirm("cancel", str(self.b1.pk))
        self.assertTemplateUsed(response, "administration/establishment_closure_preview.html")
        self.assertTrue(response.context["changed"])
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)

    def test_professeur_deja_ferme_n_a_pas_de_seconde_fermeture(self):
        self.make_closure(self.teacher, paris(self.day, 0), paris(self.day + dt.timedelta(days=1), 0))
        self.confirm("keep", "")
        self.assertEqual(self.closures().filter(teacher=self.teacher).count(), 1)
        self.assertEqual(self.closures().filter(teacher=self.other).count(), 1)

    def test_professeur_ajoute_depuis_l_apercu_rien_n_est_ferme(self):
        """Relecture : un professeur créé entre l'aperçu et la confirmation n'est pas fermé sans avoir été montré."""
        shown = ",".join(str(pk) for pk in Teacher.objects.values_list("pk", flat=True))
        make_teacher("Claire Neuve", duration=30)
        data = {**closure_data(self.day), "choice": "keep", "affected": "", "teachers": shown}
        response = self.client.post(URL, data)
        self.assertTemplateUsed(response, "administration/establishment_closure_preview.html")
        self.assertTrue(response.context["changed"])
        self.assertEqual(self.closures().count(), 0)

    def test_trop_de_rendez_vous_pour_annuler_ici(self):
        with mock.patch.object(views_establishment, "MAX_CANCELLATIONS", 1):
            preview = self.client.post(URL, closure_data(self.day))
            self.assertTrue(preview.context["too_many"])
            self.assertNotIn('value="cancel"', preview.content.decode())
            self.confirm("cancel", f"{self.b1.pk},{self.b2.pk}")
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)

    def test_get_n_enregistre_rien(self):
        self.client.get(URL, {**closure_data(self.day), "choice": "keep"})
        self.assertEqual(self.closures().count(), 0)


class FermetureEtablissementDroitsTests(AvailabilityTestCase):
    def test_professeur_refuse(self):
        client = self.client_for(self.professor())
        self.assertEqual(client.get(URL).status_code, 403)
        day = future_day(1)
        response = client.post(URL, {**closure_data(day), "choice": "keep", "affected": ""})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AvailabilityException.objects.exists())

    def test_gestionnaire_d_une_partie_des_professeurs_refuse(self):
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.add(self.teacher)
        self.assertFalse(permissions.can_close_establishment(manager))
        self.assertEqual(self.client_for(manager).get(URL).status_code, 403)

    def test_gestionnaire_de_tous_les_professeurs_autorise(self):
        manager = make_user(role=Role.MANAGER, all_teachers=True)
        self.assertTrue(permissions.can_close_establishment(manager))
        self.assertEqual(self.client_for(manager).get(URL).status_code, 200)

    def test_lien_seulement_pour_qui_peut_fermer(self):
        main = reverse("administration:availability") + f"?prof={self.teacher.pk}"
        self.assertIn(URL, self.client.get(main).content.decode())
        professor = self.client_for(self.professor())
        self.assertNotIn(URL, professor.get(main).content.decode())

    def test_lecteur_refuse(self):
        reader = make_user(role=Role.READER)
        self.assertEqual(self.client_for(reader).get(URL).status_code, 403)
