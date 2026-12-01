"""Ouvertures prioritaires dans la rubrique Disponibilités (créer, modifier, supprimer), et délai proposé par défaut.

Demande du propriétaire : la date limite de remplacement se règle POUR CHAQUE ouverture prioritaire, par l'agent qui
la crée ou la modifie (professeur ou gestionnaire), pré-remplie avec le réglage de l'administrateur (48 heures), avec
un choix « Pas de remplacement ». Modifier la date limite vaut pour les rendez-vous « Non » déjà pris ; une date
repoussée est annoncée par e-mail aux familles concernées, une date avancée ou supprimée ne l'est pas.
"""

import datetime as dt
from html import unescape

from django.test import TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login
from core import timeutils
from core.models import AvailabilityException, OutboundEmail, SecurityEvent, SiteSettings, StaffUser
from core.services.booking import StudentInput, create_booking
from core.tests.factories import make_teacher, make_user, next_weekday

Role = StaffUser.Role


class PriorityOpeningTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Alice Martin", windows=())
        self.other = make_teacher("Bruno Petit", windows=())
        self.prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        self.manager = make_user(Role.MANAGER)
        self.reader = make_user(Role.READER)
        self.day = next_weekday(3, hour=10, weeks_ahead=2).date()
        self.agenda = f"{reverse('staff:agenda')}?semaine={self.day.isoformat()}"

    def text(self, response):
        return unescape(response.content.decode())

    def data(self, **overrides):
        values = {
            "date": self.day.isoformat(),
            "start_time": "10:00",
            "end_time": "11:00",
            "reason": "",
            "priority": "on",
            "priority_reason": "élèves qui préparent un examen",
            "replacement": "delai",
            "replace_hours": "48",
        }
        values.update(overrides)
        return {key: value for key, value in values.items() if value is not None}

    def add_url(self):
        return reverse("administration:availability_open_add", args=[self.teacher.pk])

    def make_opening(self, hours=48):
        start = timeutils.aware(self.day, dt.time(10, 0))
        return AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=1),
            priority=True, replace_hours=hours,
        )

    def book_no(self, email="non@example.invalid", minute=0):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=timeutils.aware(self.day, dt.time(10, minute)),
            student=StudentInput("Martin", "Léa", email, "Violon"),
            priority_answer="no",
        )
        return booking

    def test_formulaire_pre_rempli_avec_le_reglage(self):
        site = SiteSettings.load()
        site.priority_replace_hours = 72
        site.save()
        login(self.client, self.prof)
        page = self.text(self.client.get(self.add_url(), {"prioritaire": "1", "jour": self.day.isoformat()}))
        self.assertIn('name="replace_hours" value="72"', page)
        self.assertIn('value="élèves qui préparent un examen"', page)
        self.assertIn("Pas de remplacement", page)
        self.assertRegex(page, r'name="priority"[^>]*checked')

    def test_professeur_cree_une_ouverture_prioritaire(self):
        login(self.client, self.prof)
        response = self.client.post(self.add_url(), self.data(replace_hours="24"))
        self.assertEqual(response.status_code, 302)
        opening = AvailabilityException.objects.get()
        self.assertEqual((opening.priority, opening.replace_hours), (True, 24))
        self.assertEqual(opening.priority_reason, "élèves qui préparent un examen")
        event = SecurityEvent.objects.get(kind="availability_open_added")
        self.assertEqual(event.detail["replace_hours"], 24)
        self.assertTrue(event.detail["priority"])

    def test_pas_de_remplacement(self):
        login(self.client, self.prof)
        self.client.post(self.add_url(), self.data(replacement="aucun", replace_hours=""))
        self.assertIsNone(AvailabilityException.objects.get().replace_hours)

    def test_ouverture_ordinaire(self):
        login(self.client, self.prof)
        self.client.post(self.add_url(), self.data(priority=None))
        opening = AvailabilityException.objects.get()
        self.assertEqual((opening.priority, opening.priority_reason, opening.replace_hours), (False, "", None))

    def test_erreurs(self):
        login(self.client, self.prof)
        for overrides, field in (
            ({"priority_reason": ""}, "priority_reason"),
            ({"replace_hours": ""}, "replace_hours"),
            ({"replace_hours": "0"}, "replace_hours"),
            ({"replace_hours": "1000"}, "replace_hours"),
            ({"replacement": ""}, "replacement"),
        ):
            with self.subTest(**overrides):
                response = self.client.post(self.add_url(), self.data(**overrides))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].has_error(field))
        self.assertFalse(AvailabilityException.objects.exists())

    def test_retour_a_l_agenda(self):
        login(self.client, self.prof)
        response = self.client.post(self.add_url(), {**self.data(), "next": self.agenda})
        self.assertRedirects(response, self.agenda, fetch_redirect_response=False)
        response = self.client.post(self.add_url(), {**self.data(start_time="11:00", end_time="12:00"),
                                                     "next": "https://pirate.example/"})
        self.assertNotIn("pirate", response["Location"])

    def test_droits(self):
        login(self.client, self.reader)
        self.assertEqual(self.client.post(self.add_url(), self.data()).status_code, 403)
        login(self.client, self.prof)
        other_url = reverse("administration:availability_open_add", args=[self.other.pk])
        self.assertEqual(self.client.post(other_url, self.data()).status_code, 403)
        self.assertFalse(AvailabilityException.objects.exists())
        opening = self.make_opening()
        login(self.client, self.reader)
        self.assertEqual(
            self.client.post(reverse("administration:availability_open_edit", args=[opening.pk]), self.data()).status_code,
            403,
        )

    def test_get_ne_modifie_rien(self):
        opening = self.make_opening()
        login(self.client, self.manager)
        self.client.get(reverse("administration:availability_open_edit", args=[opening.pk]))
        self.client.get(reverse("administration:availability_open_delete", args=[opening.pk]))
        self.assertTrue(AvailabilityException.objects.filter(pk=opening.pk, replace_hours=48).exists())

    def test_liste_des_ouvertures(self):
        self.make_opening()
        login(self.client, self.prof)
        page = self.text(self.client.get(reverse("administration:availability"), {"prof": self.teacher.pk}))
        self.assertIn("Prioritaire", page)
        self.assertIn("Proposés en priorité aux élèves qui préparent un examen.", page)
        self.assertIn("jusqu'à 48 heures avant le rendez-vous", page)
        self.assertIn("Modifier", page)

    def edit(self, opening, **overrides):
        url = reverse("administration:availability_open_edit", args=[opening.pk])
        return self.client.post(url, self.data(**overrides))

    def test_date_limite_repoussee_annoncee(self):
        opening = self.make_opening(hours=48)
        first = self.book_no()
        self.book_no(email="deux@example.invalid", minute=30)
        login(self.client, self.prof)
        response = self.edit(opening, replace_hours="24")
        self.assertEqual(response.status_code, 302)
        mails = OutboundEmail.objects.filter(kind="family_priority_deadline")
        self.assertEqual(mails.count(), 2)
        self.assertIn("nouvelle date limite", mails.get(booking=first).subject)
        # Vrai aussi quand c'est un agent qui a enregistré la réponse « Non » après la réservation.
        self.assertIn("la réponse enregistrée à la question posée est « Non »", mails.get(booking=first).body_text)
        event = SecurityEvent.objects.get(kind="availability_open_updated")
        self.assertEqual(event.detail["families_notified"], 2)
        self.assertEqual(event.detail["before"]["replace_hours"], 48)
        self.assertEqual(event.detail["after"]["replace_hours"], 24)

    def test_date_limite_avancee_ou_supprimee_sans_email(self):
        opening = self.make_opening(hours=48)
        self.book_no()
        login(self.client, self.prof)
        self.edit(opening, replace_hours="72")
        self.edit(opening, replacement="aucun", replace_hours="")
        self.edit(opening, priority=None)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_priority_deadline").exists())
        opening.refresh_from_db()
        self.assertFalse(opening.priority)

    def test_remplacement_qui_redevient_possible(self):
        opening = self.make_opening(hours=None)
        self.book_no()
        login(self.client, self.prof)
        self.edit(opening, replace_hours="48")
        self.assertEqual(OutboundEmail.objects.filter(kind="family_priority_deadline").count(), 1)

    def test_suppression_depuis_l_agenda(self):
        opening = self.make_opening()
        login(self.client, self.manager)
        url = reverse("administration:availability_open_delete", args=[opening.pk])
        page = self.text(self.client.get(url, {"next": self.agenda}))
        self.assertIn("aucun rendez-vous déjà pris ne pourra plus être remplacé", page)
        self.assertIn("Retour à l'agenda", page)
        response = self.client.post(url, {"next": self.agenda})
        self.assertRedirects(response, self.agenda, fetch_redirect_response=False)
        self.assertFalse(AvailabilityException.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="availability_open_deleted").exists())


class PrioritySettingTests(TestCase):
    def test_reglage_enregistre_et_exporte(self):
        from administration.tests.test_admin_settings import settings_data, subject_url
        from reports.fulldump import SETTINGS_FIELDS

        admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, admin)
        response = self.client.post(subject_url("priority_replace_hours"), settings_data(priority_replace_hours="36"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SiteSettings.load().priority_replace_hours, 36)
        self.assertIn("priority_replace_hours", SETTINGS_FIELDS)
        # Laissé vide : la valeur proposée par défaut.
        self.client.post(subject_url("priority_replace_hours"), settings_data(priority_replace_hours=""))
        self.assertEqual(SiteSettings.load().priority_replace_hours, 48)


class PriorityPrivacyTests(TestCase):
    """La réponse « examen » est une donnée de la famille : extrait RGPD, effacement à la demande, purge."""

    def setUp(self):
        self.teacher = make_teacher("Alice Martin", windows=())
        start = next_weekday(3, hour=10, weeks_ahead=2)
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=1), priority=True,
            replace_hours=48,
        )
        self.booking, _ = create_booking(
            teacher_id=self.teacher.pk, starts_at=start, student=StudentInput("Martin", "Léa", "lea@example.invalid", "Violon"),
            priority_answer="no",
        )

    def test_extrait(self):
        from administration.privacy import Criterion, extract

        data = extract(Criterion(email="lea@example.invalid"), "D-1")
        row = data["rendez_vous"][0]
        self.assertEqual(row["creneau_prioritaire"], "élèves qui préparent un examen")
        self.assertEqual(row["reponse_question_prioritaire"], "Non")

    def test_effacement_a_la_demande(self):
        from notifications.services import erase_personal_data

        erase_personal_data(email="lea@example.invalid", cancel_future=True)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.priority_answer, "")
        self.assertNotIn("no", [event.changes.get("priority_answer") for event in self.booking.events.all()])
