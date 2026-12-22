"""Calcul anti-robot du navigateur (core/static/resco/js/antirobot.js), essayé dans un vrai navigateur.

Audit : un formulaire laissé ouvert plus de 20 minutes était refusé une première fois (« vérification de sécurité »,
ux-familles#6), et le calcul, une empreinte du navigateur attendue à chaque essai, prenait jusqu'à 25 secondes sur un
téléphone lent (ux-familles#14). Le scénario complet est dans e2e/antirobot.cjs (Chromium piloté par Playwright,
sans serveur : défis fabriqués et revérifiés par Node, horloge de la page décalée). Ce test le lance quand Node,
Playwright et Chromium sont installés sur le poste ; sinon il est ignoré (les tests Django n'en dépendent pas),
sauf avec RESCO_NAVIGATEUR_REQUIS=1 qui fait alors échouer le test (core/tests/navigateur.py).
"""

from django.test import SimpleTestCase

from core.tests import navigateur


class AntirobotScriptInBrowserTests(SimpleTestCase):
    def test_calcul_juste_rapide_et_renouvele_apres_15_minutes(self):
        node = navigateur.node_for(self, "antirobot.cjs")
        navigateur.run(self, node, "antirobot.cjs")
