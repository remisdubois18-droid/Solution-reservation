"""Version intégrable : le haut de la page revient à l'écran après chaque changement de page dans l'iframe.

Audit ux-familles#1 : le site hôte gardait sa position de défilement ; après le choix d'un créneau ou la réservation,
la famille restait en bas de l'écran, sans voir le titre ni « Vérifiez votre boîte e-mail ». Le scénario complet est
dans e2e/integre.cjs (Chromium piloté par Playwright, sans serveur : un site hôte et le service sur deux origines
simulées, avec et sans le script facultatif de l'hôte). Ce test le lance quand Node, Playwright et Chromium sont
installés sur le poste ; sinon il est ignoré (les tests Django n'en dépendent pas),
sauf avec RESCO_NAVIGATEUR_REQUIS=1 qui fait alors échouer le test (core/tests/navigateur.py).
"""

from django.test import SimpleTestCase

from core.tests import navigateur


class EmbedScrollInBrowserTests(SimpleTestCase):
    def test_le_titre_de_la_nouvelle_page_est_a_l_ecran(self):
        node = navigateur.node_for(self, "integre.cjs")
        navigateur.run(self, node, "integre.cjs")
