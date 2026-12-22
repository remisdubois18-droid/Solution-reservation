"""« Personnaliser mon agenda » : hauteur « Normale, sans agrandissement » (choix du propriétaire du 1er décembre 2026).

Depuis la relecture de la version 0.7.0-rc2, la hauteur « Normale » passe d'elle-même à « Très grande » les semaines
qui ont des rendez-vous ou des créneaux de moins de 25 minutes (staff.affichage.AgendaLook.week_scale). Le
propriétaire a demandé un choix de plus, pour qui préfère garder la même hauteur toutes les semaines : « Normale, sans
agrandissement » (valeur « fixe », core.models.AgendaDisplay.Scale.FIXED).

Vérifié ici :
- les quatre choix, dans l'ordre Normale, agrandie au doigt les semaines de créneaux courts · Normale, sans agrandissement ·
  Grande · Très grande, et une aide qui dit quoi choisir en citant les libellés exacts (deux commencent par
  « Normale ») ;
- le choix s'enregistre par le formulaire, et la page rouverte le montre coché ;
- une semaine de créneaux de 15 minutes est dessinée à l'échelle normale avec « fixe » (aucune classe d'échelle,
  2,4 px par minute pour le glisser-déposer) ; avec « Normale », à l'échelle normale à la souris et en « Très grande »
  au doigt seulement (classe agenda-scale-doigt, audit du 21 décembre 2026, constat DES-01) ;
- « fixe » ne passe jamais par staff.agenda.SCALES (aucune erreur), ni par la feuille agenda-grille.css : les vues
  qui lisent l'échelle (semaine d'un professeur avec ses créneaux libres, tous les professeurs, liste, feuille
  imprimée, feuille des couleurs du compte) répondent normalement.
"""

import datetime as dt
import re
from html import unescape
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse

from administration.tests.test_espaces_insecables import FrenchPunctuationMixin
from core import timeutils
from core.models import AgendaDisplay, StaffUser, WeeklyAvailability
from core.tests.factories import make_teacher, make_user
from staff import affichage, agenda, forms
from staff.affichage import AgendaLook
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far
from staff.tests.test_agenda_personnalisable import ORIGIN_POST

Scale = AgendaDisplay.Scale
NBSP = "\N{NO-BREAK SPACE}"


def case(start, minutes, **extra):
    return type("Case", (), {"starts_at": start, "ends_at": start + dt.timedelta(minutes=minutes), **extra})()


class ChoixTests(FrenchPunctuationMixin, SimpleTestCase):
    def test_quatre_choix_dans_l_ordre(self):
        self.assertEqual(
            Scale.choices,
            [
                ("normal", "Normale, agrandie au doigt les semaines de créneaux courts"),
                ("fixe", "Normale, sans agrandissement"),
                ("large", "Grande"),
                ("xlarge", "Très grande"),
            ],
        )
        self.assertEqual(forms.AgendaDisplayForm().fields["scale"].choices, Scale.choices)
        # Le champ de la base garde sa longueur (10 caractères) : la nouvelle valeur y tient.
        self.assertLessEqual(len(Scale.FIXED), AgendaDisplay._meta.get_field("scale").max_length)
        self.assertEqual(AgendaDisplay._meta.get_field("scale").default, Scale.NORMAL)

    def test_aucun_libelle_ne_parle_plus_d_affichage_d_origine(self):
        # « Normale, sans agrandissement » ressemble plus à l'ancien affichage : « (affichage d'origine) » sur
        # « Normale » tromperait.
        for _value, label in Scale.choices:
            self.assertNotIn("origine", label)

    def test_l_aide_dit_quoi_choisir(self):
        text = str(forms.AgendaDisplayForm().fields["scale"].help_text)
        self.assertFrenchPunctuation(text)
        plain = text.replace(NBSP, " ")
        # Le libellé exact du choix qui s'agrandit : deux choix commencent par « Normale ».
        self.assertIn(
            "« Normale, agrandie au doigt les semaines de créneaux courts » passe d'elle-même à « Très grande », sur un "
            "écran tactile seulement, les semaines qui ont des rendez-vous ou des créneaux de moins de 25 minutes",
            plain,
        )
        self.assertNotIn("« Normale » ", plain)
        labels = [str(label) for _value, label in Scale.choices]
        for quoted in re.findall(r"« (.+?) »", plain):
            self.assertIn(quoted, labels)  # l'aide ne cite que des choix qui existent
        self.assertIn("Pour garder la même hauteur toutes les semaines, choisissez « Normale, sans agrandissement ».",
                      plain)
        self.assertIn("choisissez « Grande » ou « Très grande ».", plain)

    def test_fixe_n_est_pas_une_echelle_dessinee(self):
        self.assertNotIn(Scale.FIXED, agenda.SCALES)
        self.assertEqual(affichage.drawn_scale(Scale.FIXED), "normal")
        self.assertEqual(affichage.drawn_scale("??"), "normal")
        for name in agenda.SCALES:
            self.assertEqual(affichage.drawn_scale(name), name)
        self.assertEqual(AgendaLook.class_of_scale(Scale.FIXED), "")
        self.assertEqual(AgendaLook.class_of_scale("normal"), "")
        self.assertEqual(AgendaLook.class_of_scale("large"), "agenda-scale-large")
        self.assertEqual(AgendaLook.class_of_scale("xlarge"), "agenda-scale-xlarge")
        sheet = (Path(agenda.__file__).parent / "static" / agenda.GRID_STYLESHEET).read_text(encoding="utf-8")
        self.assertNotIn("agenda-scale-fixe", sheet)
        self.assertEqual(sheet, agenda.grid_stylesheet())  # feuille produite inchangée

    def test_reglage_relu(self):
        look = AgendaLook(AgendaDisplay(scale=Scale.FIXED), saved=True)
        self.assertEqual(look.scale, "fixe")  # le choix de l'agent, montré coché dans la page de réglage
        self.assertEqual(look.pixels_per_minute, agenda.PIXELS_PER_MINUTE)
        self.assertEqual(look.scale_class, "")

    def test_echelle_de_la_semaine(self):
        short, usual = [case(far(1, 9), 15)], [case(far(1, 9), 30)]
        fixed = AgendaLook(AgendaDisplay(scale=Scale.FIXED), saved=True)
        self.assertEqual(fixed.week_scale(short), "normal")
        self.assertEqual(fixed.week_scale(usual), "normal")
        self.assertEqual(fixed.week_scale([]), "normal")
        self.assertFalse(fixed.touch_enlarged(short))
        self.assertEqual(fixed.grid_scale_class(short), "")
        # « Normale » : échelle normale dessinée, agrandie au doigt seulement (constat DES-01).
        normal = AgendaLook(AgendaDisplay())
        self.assertEqual(normal.week_scale(short), "normal")
        self.assertTrue(normal.touch_enlarged(short))
        self.assertEqual(normal.grid_scale_class(short), "agenda-scale-doigt")
        self.assertEqual(normal.week_scale(usual), "normal")
        self.assertEqual(normal.grid_scale_class(usual), "")
        self.assertEqual(AgendaLook(AgendaDisplay(scale="large"), saved=True).week_scale(short), "large")
        self.assertEqual(AgendaLook(AgendaDisplay(scale="xlarge"), saved=True).week_scale(usual), "xlarge")


class FormulaireTests(StaffTestCase):
    def post(self, user, **changes):
        self.login(user)
        return self.client.post(reverse("staff:agenda_display"), dict(ORIGIN_POST, **changes))

    def test_le_choix_s_enregistre_et_se_relit(self):
        for user in (self.prof_alice, self.manager, self.admin):
            with self.subTest(role=user.role):
                response = self.post(user, scale="fixe")
                self.assertRedirects(response, reverse("staff:agenda"), fetch_redirect_response=False)
                self.assertEqual(AgendaDisplay.objects.get(user=user).scale, Scale.FIXED)
                page = self.html(self.client.get(reverse("staff:agenda_display")))
                self.assertRegex(page, r'<input type="radio" name="scale" value="fixe"[^>]*checked')
                self.assertNotRegex(page, r'<input type="radio" name="scale" value="normal"[^>]*checked')

    def test_ordre_des_choix_dans_la_page(self):
        self.login(self.manager)
        page = unescape(self.html(self.client.get(reverse("staff:agenda_display"))))
        values = re.findall(r'<input type="radio" name="scale" value="([^"]+)"', page)
        self.assertEqual(values, ["normal", "fixe", "large", "xlarge"])
        positions = [
            page.index(f">{label}</label>")
            for label in (
                "Normale, agrandie au doigt les semaines de créneaux courts",
                "Normale, sans agrandissement",
                "Grande",
                "Très grande",
            )
        ]
        self.assertEqual(positions, sorted(positions))

    def test_valeur_inconnue_refusee(self):
        response = self.post(self.manager, scale="fixee")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choix inconnu.")
        self.assertFalse(AgendaDisplay.objects.exists())


class AgendaTests(StaffTestCase):
    """L'agenda d'Inès (exemple du propriétaire) : le mardi de 09:00 à 12:00 en créneaux de 15 minutes."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=far(0, 8))  # lundi de la semaine affichée
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ines = make_teacher("Inès Lambert", color="#7b3f61", windows=())
        WeeklyAvailability.objects.create(
            teacher=self.ines, weekday=1, start_time=dt.time(9), end_time=dt.time(12), duration=15
        )
        WeeklyAvailability.objects.create(
            teacher=self.ines, weekday=1, start_time=dt.time(14), end_time=dt.time(16), duration=60
        )
        self.booking(self.ines, far(1, 9), minutes=15, student_first_name="Lila", student_last_name="Morel")
        self.prof_ines = make_user(StaffUser.Role.PROFESSOR, teacher=self.ines, contacts="own")

    def agenda(self, user, **query):
        self.login(user)
        response = self.client.get(reverse("staff:agenda"), {"semaine": FAR_MONDAY.isoformat(), **query})
        self.assertEqual(response.status_code, 200)
        return response

    def scroll_classes(self, html):
        return re.search(r'<div class="agenda-scroll ([^"]*)"', html).group(1).split()

    def test_fixe_semaine_de_creneaux_de_15_minutes_a_l_echelle_normale(self):
        AgendaDisplay.objects.create(user=self.prof_ines, scale=Scale.FIXED)
        response = self.agenda(self.prof_ines)
        html = self.html(response)
        self.assertFalse([name for name in self.scroll_classes(html) if name.startswith("agenda-scale-")])
        self.assertIn('data-pixels-per-minute="2.4"', html)
        self.assertEqual(response.context["grid_scale_class"], "")
        grid = response.context["grid"]
        booking = next(event for event in grid.events if not getattr(event.row, "is_free_slot", False))
        self.assertTrue(booking.compact)  # 15 minutes = 36 px à l'échelle normale
        free = [event for event in grid.events if getattr(event.row, "is_free_slot", False)]
        self.assertTrue(free)  # créneaux libres de 15 minutes dessinés, eux aussi à l'échelle normale
        self.assertTrue(all(event.compact for event in free if event.end_minute - event.start_minute == 15))

    def test_normale_semaine_de_creneaux_de_15_minutes_agrandie_au_doigt(self):
        # Sans réglage, puis avec « Normale » enregistrée : échelle normale écrite par le serveur (souris), classe
        # agenda-scale-doigt qui l'agrandit sur un écran tactile seulement (constat DES-01).
        for saved in (False, True):
            if saved:
                AgendaDisplay.objects.create(user=self.prof_ines, scale=Scale.NORMAL)
            with self.subTest(saved=saved):
                html = self.html(self.agenda(self.prof_ines))
                self.assertIn("agenda-scale-doigt", self.scroll_classes(html))
                self.assertNotIn("agenda-scale-xlarge", self.scroll_classes(html))
                self.assertIn('data-pixels-per-minute="2.4"', html)

    def test_fixe_semaine_ordinaire(self):
        AgendaDisplay.objects.create(user=self.manager, scale=Scale.FIXED)
        self.booking(self.alice, far(1, 14), minutes=30)
        html = self.html(self.agenda(self.manager, prof=self.alice.pk))
        self.assertFalse([name for name in self.scroll_classes(html) if name.startswith("agenda-scale-")])
        self.assertIn('data-pixels-per-minute="2.4"', html)

    def test_les_vues_qui_lisent_l_echelle_repondent(self):
        """Semaine d'Inès, tous les professeurs, vue Liste (celle du téléphone et de la feuille imprimée), semaines
        voisines, toutes les heures, feuille des couleurs du compte : aucune erreur avec « fixe »."""
        AgendaDisplay.objects.create(user=self.manager, scale=Scale.FIXED, start_hour=9, end_hour=17)
        for query in (
            {"prof": self.ines.pk},
            {"prof": ""},
            {"prof": self.ines.pk, "vue": "liste"},
            {"prof": "", "vue": "liste", "annules": "1"},
            {"prof": self.ines.pk, "heures": "toutes"},
        ):
            with self.subTest(query=query):
                response = self.agenda(self.manager, **query)
                self.assertNotIn("agenda-scale-", self.html(response))
                self.assertContains(response, "Lila Morel")
        for monday in (FAR_MONDAY - dt.timedelta(days=7), FAR_MONDAY + dt.timedelta(days=7)):
            response = self.client.get(reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": ""})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse("staff:agenda_display")).status_code, 200)
        self.assertEqual(self.client.get(reverse("staff:agenda_display_css")).status_code, 200)

    def test_grande_et_tres_grande_inchangees(self):
        for value, per_minute in (("large", "3.2"), ("xlarge", "4")):
            AgendaDisplay.objects.update_or_create(user=self.prof_ines, defaults={"scale": value})
            with self.subTest(scale=value):
                html = self.html(self.agenda(self.prof_ines))
                self.assertIn(f"agenda-scale-{value}", self.scroll_classes(html))
                self.assertIn(f'data-pixels-per-minute="{per_minute}"', html)
