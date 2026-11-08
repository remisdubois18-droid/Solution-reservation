"""Créneaux prioritaires, côté administration : corrections après la deuxième relecture.

- Ajouter (ou supprimer) une ouverture prioritaire peut rendre remplaçables des rendez-vous « Non » déjà pris, ou
  repousser leur date limite : leur famille est prévenue par e-mail, comme pour une modification (règle 6a). Les dates
  limites comparées sont celles qui s'appliquent vraiment (ouvertures qui se chevauchent comprises).
- Formulaire d'une ouverture : les réglages prioritaires, obligatoires seulement selon la case et le choix du
  remplacement, n'ont pas l'attribut required (le serveur les vérifie).
- Extrait RGPD (page lisible) : la réponse s'écrit « Oui » / « Non » ; l'aperçu et le reçu de l'effacement citent la
  réponse à la question d'un créneau prioritaire.
"""

import datetime as dt
import json
import re
from html import unescape

from django.test import TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login
from administration.tests.test_rgpd_interface import EMAIL, RgpdTestCase
from core import timeutils
from core.models import AvailabilityException, Booking, OutboundEmail, SecurityEvent, StaffUser
from core.services import priority
from core.services.booking import Actor, StudentInput, create_booking, update_booking
from core.tests.factories import make_teacher, make_user, next_weekday

Role = StaffUser.Role
KIND = "family_priority_deadline"


class OpeningNotificationTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Hugo Bernard", windows=())
        self.prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        self.manager = make_user(Role.MANAGER)
        self.day = next_weekday(5, hour=10, weeks_ahead=2).date()
        self.start = timeutils.aware(self.day, dt.time(10, 0))
        self.opening = self.make_opening(hours=48)
        self.no = self.book("jules@example.invalid", "no")

    def text(self, response):
        return unescape(response.content.decode()).replace("\u00a0", " ")

    def make_opening(self, hours=48, start=None, length=60):
        start = start or self.start
        return AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(minutes=length),
            priority=True, replace_hours=hours,
        )

    def book(self, email, answer, minute=0):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.start + dt.timedelta(minutes=minute),
            student=StudentInput("Garcia", "Jules", email, "Violon"),
            priority_answer=answer,
        )
        return booking

    def data(self, **overrides):
        values = {
            "date": self.day.isoformat(),
            "start_time": "10:00",
            "end_time": "11:00",
            "reason": "",
            "priority": "on",
            "priority_reason": "élèves qui préparent un examen",
            "replacement": "delai",
            "replace_hours": "24",
        }
        values.update(overrides)
        return {key: value for key, value in values.items() if value is not None}

    def add(self, **overrides):
        url = reverse("administration:availability_open_add", args=[self.teacher.pk])
        return self.client.post(url, self.data(**overrides), follow=True)

    def delete(self, opening):
        url = reverse("administration:availability_open_delete", args=[opening.pk])
        return self.client.post(url, follow=True)

    def deadline_emails(self, booking=None):
        return OutboundEmail.objects.filter(booking=booking or self.no, kind=KIND)

    # --- Ajouter ------------------------------------------------------------------------------------------------

    def test_supprimer_puis_rajouter_avec_un_delai_plus_court_previent_la_famille(self):
        login(self.client, self.prof)
        self.delete(self.opening)
        self.assertFalse(priority.priority_of(self.no).replaceable)
        self.assertFalse(self.deadline_emails().exists())  # date limite supprimée : aucun e-mail
        page = self.text(self.add(replace_hours="24"))
        self.assertIn("Ouverture prioritaire ajoutée", page)
        self.assertIn(
            "Des rendez-vous déjà pris sur cette plage avec la réponse « Non » peuvent maintenant être remplacés "
            "par un élève prioritaire : 1 famille concernée est prévenue par e-mail, avec la date limite.",
            page,
        )
        deadline = self.start - dt.timedelta(hours=24)
        state = priority.priority_of(self.no)
        self.assertEqual((state.replaceable, state.deadline), (True, deadline))
        email = self.deadline_emails().get()
        self.assertEqual(email.to_address, "jules@example.invalid")
        self.assertIn(f"jusqu'au {priority.deadline_text(deadline)}", email.body_text)
        event = SecurityEvent.objects.get(kind="availability_open_added")
        self.assertEqual(event.detail["families_notified"], 1)

    def test_rajout_avec_le_meme_delai_previent_aussi(self):
        # Après la suppression, la page de la famille ne parlait plus de remplacement : elle est prévenue de nouveau.
        login(self.client, self.prof)
        self.delete(self.opening)
        self.add(replace_hours="48")
        self.assertEqual(self.deadline_emails().count(), 1)

    def test_ajout_sans_remplacement_ou_ordinaire_aucun_email(self):
        login(self.client, self.manager)
        self.delete(self.opening)
        self.add(replacement="aucun", replace_hours="")
        self.add(priority=None, start_time="10:00", end_time="10:30")
        self.assertFalse(self.deadline_emails().exists())
        ordinary = SecurityEvent.objects.filter(kind="availability_open_added").order_by("pk").last()
        self.assertNotIn("families_notified", ordinary.detail)
        page = self.text(self.client.get(reverse("administration:availability"), {"prof": self.teacher.pk}))
        self.assertNotIn("famille concernée", page)

    def test_ajout_par_dessus_une_ouverture_qui_s_applique_deja(self):
        # L'ouverture existante (début le plus tôt) s'applique toujours : rien ne change pour la famille.
        login(self.client, self.prof)
        self.add(start_time="10:00", end_time="12:00", replace_hours="1")
        self.assertFalse(self.deadline_emails().exists())
        self.assertEqual(priority.priority_of(self.no).deadline, self.start - dt.timedelta(hours=48))
        event = SecurityEvent.objects.get(kind="availability_open_added")
        self.assertEqual(event.detail["families_notified"], 0)

    def test_reponse_oui_et_reservation_en_attente_jamais_prevenues(self):
        yes = self.book("oui@example.invalid", "yes", minute=30)
        login(self.client, self.prof)
        self.delete(self.opening)
        self.add(replace_hours="24")
        self.assertFalse(self.deadline_emails(yes).exists())

    # --- Modifier -------------------------------------------------------------------------------------------------

    def test_modifier_une_ouverture_qui_ne_s_applique_pas(self):
        # Deuxième ouverture qui commence plus tard : elle ne fixe pas la date limite du rendez-vous de 10:30.
        later = self.book("deux@example.invalid", "no", minute=30)
        second = self.make_opening(hours=72, start=self.start + dt.timedelta(minutes=30), length=60)
        login(self.client, self.prof)
        url = reverse("administration:availability_open_edit", args=[second.pk])
        self.client.post(url, self.data(start_time="10:30", end_time="11:30", replace_hours="1"))
        self.assertFalse(self.deadline_emails(later).exists())
        self.assertEqual(priority.priority_of(later).deadline, later.starts_at - dt.timedelta(hours=48))

    def test_deplacer_la_plage_d_une_ouverture(self):
        # La plage avance d'une demi-heure : le rendez-vous de 10:00 n'est plus couvert (aucun e-mail), celui de
        # 11:00 le devient (e-mail). Celui-ci a été pris « Non » sur une ouverture prioritaire supprimée depuis
        # (le rendez-vous garde sa réponse) ; à sa place, une ouverture ordinaire.
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=self.start + dt.timedelta(minutes=60),
            ends_at=self.start + dt.timedelta(minutes=90),
        )
        eleven = self.book("onze@example.invalid", "", minute=60)
        Booking.objects.filter(pk=eleven.pk).update(priority_answer="no", priority_reason=priority.DEFAULT_REASON)
        eleven.refresh_from_db()
        self.assertFalse(priority.priority_of(eleven).replaceable)
        login(self.client, self.prof)
        url = reverse("administration:availability_open_edit", args=[self.opening.pk])
        self.client.post(url, self.data(start_time="10:30", end_time="11:30", replace_hours="48"))
        self.assertFalse(self.deadline_emails().exists())
        self.assertEqual(self.deadline_emails(eleven).count(), 1)
        event = SecurityEvent.objects.get(kind="availability_open_updated")
        self.assertEqual(event.detail["families_notified"], 1)

    # --- Supprimer ------------------------------------------------------------------------------------------------

    def test_supprimer_quand_une_autre_ouverture_couvre_les_horaires(self):
        second = self.make_opening(hours=12, start=self.start - dt.timedelta(minutes=0), length=120)
        # Même début : la plus ancienne (identifiant le plus petit) s'applique, 48 heures.
        self.assertEqual(priority.priority_of(self.no).deadline, self.start - dt.timedelta(hours=48))
        login(self.client, self.prof)
        url = reverse("administration:availability_open_delete", args=[self.opening.pk])
        page = self.text(self.client.get(url))
        self.assertIn("sauf aux horaires couverts par une autre ouverture prioritaire", page)
        self.assertNotIn("aucun rendez-vous déjà pris ne pourra plus être remplacé", page)
        page = self.text(self.delete(self.opening))
        self.assertIn("avec une date limite de remplacement plus tardive : 1 famille concernée est prévenue", page)
        email = self.deadline_emails().get()
        self.assertIn(priority.deadline_text(self.start - dt.timedelta(hours=12)), email.body_text)
        event = SecurityEvent.objects.get(kind="availability_open_deleted")
        self.assertEqual(event.detail["families_notified"], 1)
        self.assertTrue(second.pk)

    def test_supprimer_sans_autre_ouverture(self):
        login(self.client, self.prof)
        url = reverse("administration:availability_open_delete", args=[self.opening.pk])
        self.assertIn("aucun rendez-vous déjà pris ne pourra plus être remplacé", self.text(self.client.get(url)))
        self.delete(self.opening)
        self.assertFalse(self.deadline_emails().exists())
        self.assertNotIn("families_notified", SecurityEvent.objects.get(kind="availability_open_deleted").detail)


class OpeningFormRequiredTests(TestCase):
    """Réglages prioritaires sans attribut required : ils ne servent que selon la case et le choix du remplacement."""

    def setUp(self):
        self.teacher = make_teacher("Hugo Bernard", windows=())
        login(self.client, make_user(Role.PROFESSOR, teacher=self.teacher))
        self.day = next_weekday(5, hour=10, weeks_ahead=2).date()

    def tag(self, page, name):
        return [match for match in re.findall(r"<input[^>]*>", page) if f'name="{name}"' in match]

    def test_aucun_required_sur_les_reglages_prioritaires(self):
        url = reverse("administration:availability_open_add", args=[self.teacher.pk])
        page = self.client.get(url, {"prioritaire": "1"}).content.decode()
        for name in ("priority_reason", "replace_hours", "replacement"):
            tags = self.tag(page, name)
            self.assertTrue(tags, name)
            for tag in tags:
                self.assertNotIn("required", tag, name)
        # Le délai garde ses bornes, et les champs du moment restent obligatoires pour le navigateur.
        self.assertIn('min="1"', self.tag(page, "replace_hours")[0])
        self.assertIn('max="720"', self.tag(page, "replace_hours")[0])
        self.assertIn("required", self.tag(page, "date")[0])
        # Présentés comme à remplir (pas de « facultatif ») tant que le formulaire n'est pas envoyé.
        self.assertNotIn("Proposés en priorité aux <span class=\"optional\">", page)

    def test_champs_sans_objet_vides_acceptes(self):
        url = reverse("administration:availability_open_add", args=[self.teacher.pk])
        data = {"date": self.day.isoformat(), "start_time": "17:00", "end_time": "18:00", "priority": "on",
                "priority_reason": "élèves qui préparent un examen", "replacement": "aucun", "replace_hours": ""}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        data = {"date": self.day.isoformat(), "start_time": "18:00", "end_time": "19:00", "priority_reason": "",
                "replacement": "delai", "replace_hours": ""}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(AvailabilityException.objects.count(), 2)

    def test_le_serveur_exige_ce_qui_s_applique(self):
        url = reverse("administration:availability_open_add", args=[self.teacher.pk])
        data = {"date": self.day.isoformat(), "start_time": "17:00", "end_time": "18:00", "priority": "on",
                "priority_reason": "", "replacement": "delai", "replace_hours": ""}
        page = unescape(self.client.post(url, data).content.decode())
        self.assertIn("Indiquez à qui ces créneaux sont proposés en priorité.", page)
        self.assertIn("Indiquez le délai en heures, par exemple 48.", page)
        self.assertFalse(AvailabilityException.objects.exists())


class PriorityExtractTests(RgpdTestCase):
    """Extrait RGPD lisible : réponse en clair ; aperçu et reçu de l'effacement complets."""

    def setUp(self):
        super().setUp()
        start = next_weekday(3, hour=10, weeks_ahead=2)
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=1),
            priority=True, replace_hours=48,
        )
        self.prio, _ = create_booking(
            teacher_id=self.teacher.pk, starts_at=start,
            student=StudentInput("Secretnom", "Secretprenom", EMAIL, "Violon"), priority_answer="yes",
        )
        update_booking(
            booking_id=self.prio.pk, expected_version=self.prio.version, actor=Actor.staff(self.admin),
            changes={"priority_answer": "no"}, allow_contacts=True,
        )

    def test_page_lisible(self):
        page = unescape(self.extract().content.decode()).replace("\u00a0", " ")
        self.assertIn("Réponse à la question du créneau prioritaire : Oui", page)  # réservation
        self.assertIn("Réponse à la question du créneau prioritaire : Oui → Non", page)  # modification
        self.assertNotIn("yes = oui", page)
        self.assertNotIn("question du créneau prioritaire : no", page)
        self.assertNotIn("question du créneau prioritaire : yes", page)

    def test_fichier_json_garde_la_valeur_enregistree(self):
        response = self.extract(output="json")
        data = json.loads(b"".join(response.streaming_content) if response.streaming else response.content)
        row = next(item for item in data["rendez_vous"] if item["reference"] == self.prio.reference)
        self.assertEqual(row["reponse_question_prioritaire"], "Non")
        values = [event["valeurs"] for event in row["historique"]]
        self.assertIn("yes", [value.get("priority_answer") for value in values])
        self.assertIn(["yes", "no"], [value.get("priority_answer") for value in values])

    def test_apercu_de_l_effacement(self):
        page = unescape(self.search(email=EMAIL).content.decode()).replace("\u00a0", " ")
        self.assertIn(
            "nom, prénom, e-mail, téléphone et motif d'annulation remplacés, réponse à la question d'un créneau "
            "prioritaire effacée",
            page,
        )

    def test_recu_de_l_effacement(self):
        response = self.erase()
        page = unescape(self.client.get(response["Location"]).content.decode()).replace("\u00a0", " ")
        self.assertIn("réponse à la question d'un créneau prioritaire effacée", page)
        self.prio.refresh_from_db()
        self.assertEqual(self.prio.priority_answer, "")
        self.assertEqual(self.prio.status, Booking.Status.CANCELLED)
