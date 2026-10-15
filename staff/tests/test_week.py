"""Grille de la semaine (staff.agenda.build_week) : plage horaire, positions, jours, changement d'heure."""

import datetime as dt
from dataclasses import dataclass

from django.test import SimpleTestCase

from core import timeutils
from staff.agenda import DEFAULT_COLOR, build_week, safe_color, week_label


@dataclass
class Stub:
    """Un rendez-vous minimal : l'agenda n'a besoin que des horaires et de la couleur."""

    starts_at: object
    ends_at: object
    teacher_color: str = "#2a6f97"


def at(day, hour, minute=0):
    return timeutils.aware(day, dt.time(hour, minute))


def stub(day, hour, minute=0, minutes=30, **extra):
    start = at(day, hour, minute)
    return Stub(start, start + dt.timedelta(minutes=minutes), **extra)


MONDAY = dt.date(2035, 3, 5)
TUESDAY = MONDAY + dt.timedelta(days=1)


class WeekGridTests(SimpleTestCase):
    def build(self, rows, monday=MONDAY):
        return build_week(rows, monday, today=monday)

    def test_semaine_vide_plage_par_defaut(self):
        grid = self.build([])
        self.assertEqual((grid.start_minute, grid.end_minute), (8 * 60, 19 * 60))
        self.assertEqual(len(grid.days), 7)
        self.assertEqual([day.count for day in grid.days], [0] * 7)
        self.assertEqual(grid.event_count, 0)
        self.assertEqual(grid.hours[0][0], "08:00")
        self.assertEqual(grid.hours[-1][0], "18:00")

    def test_jours_du_lundi_au_dimanche(self):
        grid = self.build([])
        self.assertEqual([day.name for day in grid.days][0], "Lundi")
        self.assertEqual(grid.days[6].name, "Dimanche")
        self.assertEqual(grid.days[6].date, dt.date(2035, 3, 11))
        self.assertTrue(grid.days[0].is_today)

    def test_plage_elargie_avant_8h_et_apres_19h(self):
        grid = self.build([stub(MONDAY, 7, 30), stub(MONDAY, 20, 15, minutes=45)])
        self.assertEqual(grid.start_minute, 7 * 60)
        self.assertEqual(grid.end_minute, 21 * 60)
        self.assertEqual(grid.hours[0][0], "07:00")
        self.assertEqual(grid.hours[-1][0], "20:00")

    def test_plage_non_elargie_pour_un_rendez_vous_dans_la_journee(self):
        grid = self.build([stub(MONDAY, 9), stub(MONDAY, 18, 30)])
        self.assertEqual((grid.start_minute, grid.end_minute), (8 * 60, 19 * 60))

    def test_position_et_hauteur(self):
        grid = self.build([stub(TUESDAY, 14, 0, minutes=30)])
        event = grid.days[1].events[0]
        # 6 heures après 8 h = 360 minutes x 2,4 px = 864 px ; 30 minutes = 72 px.
        self.assertIn("top:864px", event.style)
        self.assertIn("height:72px", event.style)
        self.assertEqual((event.start_minute, event.end_minute), (840, 870))
        self.assertFalse(event.compact)

    def test_rendez_vous_court_est_compact(self):
        grid = self.build([stub(TUESDAY, 14, 0, minutes=15)])
        self.assertTrue(grid.days[1].events[0].compact)

    def test_les_nombres_du_style_utilisent_le_point_decimal(self):
        grid = self.build([stub(TUESDAY, 14, 0), stub(TUESDAY, 14, 0), stub(TUESDAY, 14, 0)])
        for event in grid.days[1].events:
            self.assertNotIn(",", event.style.replace("calc(", ""))
        self.assertIn("width:calc(33.3333% - 4px)", grid.days[1].events[0].style)

    def test_rendez_vous_simultanes_dans_des_couloirs_distincts(self):
        grid = self.build([stub(TUESDAY, 14, 0), stub(TUESDAY, 14, 0), stub(TUESDAY, 14, 15)])
        events = grid.days[1].events
        self.assertEqual({event.lanes for event in events}, {3})
        self.assertEqual(sorted(event.lane for event in events), [0, 1, 2])
        lefts = {event.style.split("left:")[1].split(";")[0] for event in events}
        self.assertEqual(len(lefts), 3)

    def test_rendez_vous_consecutifs_gardent_toute_la_largeur(self):
        grid = self.build([stub(TUESDAY, 14, 0), stub(TUESDAY, 14, 30)])
        self.assertEqual([event.lanes for event in grid.days[1].events], [1, 1])

    def test_colonne_plus_large_quand_les_rendez_vous_se_cotoient(self):
        grid = self.build([stub(TUESDAY, 14), stub(TUESDAY, 14), stub(TUESDAY, 14), stub(TUESDAY, 14)])
        self.assertIn("minmax(496px,1fr)", grid.scroll_style)  # 4 couloirs x 124 px
        self.assertIn("minmax(100px,1fr)", grid.scroll_style)  # jour vide
        self.assertTrue(grid.scroll_style.startswith("--agenda-columns:54px"))

    def test_rendez_vous_hors_semaine_ignores(self):
        grid = self.build([stub(MONDAY - dt.timedelta(days=1), 10), stub(MONDAY + dt.timedelta(days=7), 10)])
        self.assertEqual(grid.event_count, 0)

    def test_dimanche_soir_et_lundi_minuit_sont_dans_la_bonne_semaine(self):
        sunday = MONDAY + dt.timedelta(days=6)
        grid = self.build([stub(sunday, 23, 30), stub(MONDAY, 0, 0)])
        self.assertEqual(grid.days[6].count, 1)
        self.assertEqual(grid.days[0].count, 1)
        self.assertEqual(grid.start_minute, 0)
        self.assertEqual(grid.end_minute, 24 * 60)

    def test_rendez_vous_a_cheval_sur_minuit_s_arrete_a_24h(self):
        grid = self.build([stub(TUESDAY, 23, 30, minutes=60)])
        event = grid.days[1].events[0]
        self.assertEqual(event.end_minute, 24 * 60)

    def test_couleur_non_conforme_remplacee(self):
        evil = Stub(at(TUESDAY, 12), at(TUESDAY, 12, 30), teacher_color="red;background:url(//evil)")
        grid = self.build([evil])
        self.assertIn(f"--event-color:{DEFAULT_COLOR};", grid.days[1].events[0].style)
        self.assertNotIn("evil", grid.days[1].events[0].style)

    def test_couleur_du_professeur_utilisee(self):
        grid = self.build([stub(TUESDAY, 10, teacher_color="#b5651d")])
        self.assertIn("--event-color:#b5651d;", grid.days[1].events[0].style)


class ChangementHeureTests(SimpleTestCase):
    """Les jours de changement d'heure, les rendez-vous restent à l'heure affichée sur l'horloge."""

    def test_changement_d_heure_de_printemps(self):
        # Dimanche 25 mars 2035 : à 2 h il est 3 h. Un rendez-vous à 10 h reste dans la colonne du dimanche, à 10 h.
        monday = dt.date(2035, 3, 19)
        sunday = dt.date(2035, 3, 25)
        grid = build_week([stub(sunday, 10, 0), stub(monday, 10, 0)], monday, today=monday)
        sunday_event = grid.days[6].events[0]
        monday_event = grid.days[0].events[0]
        self.assertEqual(sunday_event.start_minute, 600)
        self.assertEqual(monday_event.start_minute, 600)
        self.assertEqual(
            sunday_event.style.split("top:")[1].split("px")[0], monday_event.style.split("top:")[1].split("px")[0]
        )

    def test_changement_d_heure_d_automne(self):
        # Dimanche 28 octobre 2035 : à 3 h il est 2 h. Les rendez-vous de 9 h et 17 h gardent leur place.
        monday = dt.date(2035, 10, 22)
        sunday = dt.date(2035, 10, 28)
        grid = build_week([stub(sunday, 9, 0), stub(sunday, 17, 30)], monday, today=monday)
        self.assertEqual([e.start_minute for e in grid.days[6].events], [540, 1050])

    def test_semaine_du_changement_d_heure_a_toujours_sept_jours(self):
        grid = build_week([], dt.date(2035, 10, 22), today=dt.date(2035, 10, 22))
        self.assertEqual([d.date.day for d in grid.days], [22, 23, 24, 25, 26, 27, 28])

    def test_rendez_vous_d_heure_d_ete_place_selon_l_heure_de_paris(self):
        # 10 h à Paris en été = 08 h UTC : la position suit l'heure de Paris, pas l'heure UTC.
        day = dt.date(2035, 7, 3)
        monday = timeutils.monday_of(day)
        row = stub(day, 10, 0)
        self.assertEqual(row.starts_at.astimezone(dt.timezone.utc).hour, 8)
        grid = build_week([row], monday, today=monday)
        self.assertEqual(grid.days[1].events[0].start_minute, 600)


class OutilsTests(SimpleTestCase):
    def test_safe_color(self):
        self.assertEqual(safe_color("#AbCdEf"), "#AbCdEf")
        for bad in ("", None, "red", "#fff", "#12345g", "#123456;x", "javascript:1"):
            self.assertEqual(safe_color(bad), DEFAULT_COLOR)

    def test_week_label(self):
        self.assertEqual(week_label(dt.date(2035, 3, 5)), "Du 5 mars au 11 mars 2035")

    def test_week_label_a_cheval_sur_deux_annees(self):
        self.assertEqual(week_label(dt.date(2035, 12, 31)), "Du 31 décembre 2035 au 6 janvier 2036")
