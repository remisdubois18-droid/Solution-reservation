"""Répartition des rendez-vous en couloirs (staff.agenda.assign_lanes) : fonction pure, sans base de données."""

import random

from django.test import SimpleTestCase

from staff.agenda import assign_lanes


class AssignLanesTests(SimpleTestCase):
    def test_aucun_rendez_vous(self):
        self.assertEqual(assign_lanes([]), [])

    def test_un_seul_rendez_vous_occupe_toute_la_largeur(self):
        self.assertEqual(assign_lanes([(600, 630)]), [(0, 1)])

    def test_deux_rendez_vous_simultanes(self):
        self.assertEqual(assign_lanes([(600, 630), (600, 630)]), [(0, 2), (1, 2)])

    def test_trois_rendez_vous_en_meme_temps(self):
        self.assertEqual(assign_lanes([(600, 630), (600, 630), (600, 630)]), [(0, 3), (1, 3), (2, 3)])

    def test_rendez_vous_consecutifs_ne_se_chevauchent_pas(self):
        # Intervalles semi-ouverts [début, fin) : 10 h-10 h 30 puis 10 h 30-11 h partagent le même couloir.
        self.assertEqual(assign_lanes([(600, 630), (630, 660)]), [(0, 1), (0, 1)])

    def test_une_minute_de_chevauchement_suffit(self):
        self.assertEqual(assign_lanes([(600, 631), (630, 660)]), [(0, 2), (1, 2)])

    def test_chevauchements_en_chaine(self):
        # A chevauche B, B chevauche C, mais A et C ne se chevauchent pas : C reprend le couloir de A.
        result = assign_lanes([(0, 60), (30, 90), (60, 120)])
        self.assertEqual(result, [(0, 2), (1, 2), (0, 2)])

    def test_longue_chaine_reste_dans_deux_couloirs(self):
        intervals = [(i * 30, i * 30 + 45) for i in range(8)]
        result = assign_lanes(intervals)
        self.assertEqual({lanes for _lane, lanes in result}, {2})
        self.assertEqual([lane for lane, _lanes in result], [0, 1, 0, 1, 0, 1, 0, 1])

    def test_groupes_independants(self):
        result = assign_lanes([(600, 630), (600, 630), (720, 750)])
        self.assertEqual(result, [(0, 2), (1, 2), (0, 1)])

    def test_rendez_vous_imbriques(self):
        # Un long rendez-vous contient deux courts : les courts partagent le deuxième couloir.
        result = assign_lanes([(0, 120), (10, 20), (30, 40)])
        self.assertEqual(result, [(0, 2), (1, 2), (1, 2)])

    def test_le_resultat_suit_l_ordre_de_l_entree(self):
        result = assign_lanes([(660, 690), (600, 630), (600, 630)])
        self.assertEqual(result, [(0, 1), (0, 2), (1, 2)])

    def test_meme_debut_le_plus_long_en_premier(self):
        result = assign_lanes([(600, 620), (600, 700)])
        self.assertEqual(result[1], (0, 2))
        self.assertEqual(result[0], (1, 2))

    def test_intervalle_invalide(self):
        with self.assertRaises(ValueError):
            assign_lanes([(600, 600)])
        with self.assertRaises(ValueError):
            assign_lanes([(700, 600)])

    def test_aucun_chevauchement_dans_un_meme_couloir_sur_des_donnees_aleatoires(self):
        generator = random.Random(2035)
        for _ in range(200):
            intervals = []
            for _ in range(generator.randint(1, 14)):
                start = generator.randrange(0, 1380, 5)
                intervals.append((start, start + generator.randrange(5, 120, 5)))
            result = assign_lanes(intervals)
            for first in range(len(intervals)):
                lane, lanes = result[first]
                self.assertLess(lane, lanes)
                for second in range(first + 1, len(intervals)):
                    overlap = intervals[first][0] < intervals[second][1] and intervals[second][0] < intervals[first][1]
                    if overlap:
                        self.assertNotEqual(result[first][0], result[second][0], (intervals, result))
                        # Deux rendez-vous qui se chevauchent sont dans le même groupe, donc le même nombre de couloirs.
                        self.assertEqual(result[first][1], result[second][1])
