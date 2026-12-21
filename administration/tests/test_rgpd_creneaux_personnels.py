"""Exercice des droits et créneaux personnels de l'agenda (relecture 1 des créneaux personnels).

Le titre et la note d'un créneau personnel sont des textes libres des agents, qui peuvent citer une famille
(« Rendez-vous avec la maman de Léa ») ; ni l'anonymisation ni l'effacement à la demande ne les modifient. L'aperçu de
la page « Données personnelles (RGPD) » signale donc ceux qui contiennent le prénom ou le nom de l'élève, pour que
l'administrateur les corrige AVANT d'effacer ; la commande d'effacement le rappelle.
"""

import datetime as dt
import io
from html import unescape

from django.core.management import call_command
from django.urls import reverse

from administration import privacy
from administration.tests.test_rgpd_interface import EMAIL, RgpdTestCase
from core.models import Booking, PersonalSlot
from core.tests.factories import make_booking, make_teacher, next_weekday


class PreviewPersonalSlotsTests(RgpdTestCase):
    def setUp(self):
        super().setUp()
        self.start = next_weekday(1, hour=16)

    def personal(self, title, note="", teacher=None, hours=0):
        start = self.start + dt.timedelta(hours=hours)
        return PersonalSlot.objects.create(
            teacher=teacher or self.teacher, starts_at=start, ends_at=start + dt.timedelta(minutes=30),
            title=title, note=note, created_by=self.admin,
        )

    def page(self, **criterion):
        response = self.search(**(criterion or {"email": EMAIL}))
        self.assertEqual(response.status_code, 200)
        return unescape(response.content.decode())

    def test_creneaux_qui_citent_l_eleve_signales(self):
        by_title = self.personal("Appel famille SECRETNOM")
        by_note = self.personal("Réunion", note="Avec la maman de secretprenom", hours=1)
        self.personal("Concert des élèves", hours=2)
        other_teacher = self.personal("Secretnom", teacher=make_teacher(name="Bruno Autre"), hours=3)
        page = self.page()
        self.assertIn("Créneaux personnels de l'agenda à vérifier <strong>avant d'effacer</strong>", page)
        self.assertIn(reverse("staff:personal_slot_detail", args=[by_title.pk]), page)
        self.assertIn(reverse("staff:personal_slot_detail", args=[by_note.pk]), page)
        self.assertNotIn("Concert des élèves", page)
        # Seulement l'agenda des professeurs des rendez-vous trouvés.
        self.assertNotIn(reverse("staff:personal_slot_detail", args=[other_teacher.pk]), page)

    def test_aucun_creneau_mais_rappel(self):
        self.personal("Concert des élèves")
        page = self.page()
        self.assertNotIn("à vérifier <strong>avant d'effacer", page)
        self.assertIn("Créneaux personnels de l'agenda\u00a0: aucun ne contient le prénom ou le nom", page)
        self.assertIn("L'effacement ne les modifie pas", page)

    def test_recherche_par_reference(self):
        slot = self.personal("Secretprenom au téléphone")
        page = self.page(reference=self.future.reference)
        self.assertIn(reverse("staff:personal_slot_detail", args=[slot.pk]), page)

    def test_noms_trop_courts_ignores(self):
        make_booking(self.teacher, self.start + dt.timedelta(days=7), student_first_name="Al",
                     student_last_name="Bo", email="court@example.invalid")
        self.personal("Albert et Bob")
        self.assertNotIn("à vérifier <strong>avant d'effacer", self.page(email="court@example.invalid"))

    def test_liste_coupee(self):
        for index in range(privacy.PERSONAL_SLOTS_SHOWN + 2):
            self.personal(f"Secretnom {index}", hours=index)
        bookings = list(Booking.objects.filter(email=EMAIL))
        found = privacy.personal_slots_citing(bookings)
        self.assertEqual(len(found), privacy.PERSONAL_SLOTS_SHOWN + 1)
        page = self.page()
        self.assertIn("D'autres créneaux personnels contiennent aussi ce prénom ou ce nom", page)
        self.assertEqual(page.count('href="/gestion/agenda/personnel/'), privacy.PERSONAL_SLOTS_SHOWN)

    def test_effacement_ne_touche_pas_aux_creneaux(self):
        slot = self.personal("Appel Secretnom")
        response = self.erase()
        self.assertEqual(response.status_code, 302)  # vers le reçu
        self.assertFalse(Booking.objects.filter(email=EMAIL).exists())
        slot.refresh_from_db()
        self.assertEqual(slot.title, "Appel Secretnom")  # à corriger par l'administrateur, comme l'aperçu le dit


class EraseCommandReminderTests(RgpdTestCase):
    def test_la_commande_rappelle_les_creneaux_personnels(self):
        out = io.StringIO()
        call_command("erase_personal_data", dossier="DEM-1", reference=self.past.reference, stdout=out)
        self.assertIn(
            "Les créneaux personnels de l'agenda ne sont pas modifiés : s'ils citent cette personne (titre ou note), "
            "corrigez-les ou supprimez-les depuis l'agenda.",
            out.getvalue(),
        )
