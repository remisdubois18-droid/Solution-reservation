"""Saisie des familles gardée d'une page à l'autre (public/static/public/form.js), essayée dans un vrai navigateur.

Audit ux-familles#5 : « Changer de créneau » effaçait tout ce que la famille avait saisi, et « Réserver pour un autre
élève » ne reprenait même pas l'adresse e-mail. Le scénario complet est dans e2e/saisie.cjs (Chromium piloté par
Playwright, sans serveur). Ce test le lance quand Node, Playwright et Chromium sont installés sur le poste ; sinon il
est ignoré (les tests Django n'en dépendent pas),
sauf avec RESCO_NAVIGATEUR_REQUIS=1 qui fait alors échouer le test (core/tests/navigateur.py).
"""

from django.test import SimpleTestCase

from core.tests import navigateur


class DraftScriptInBrowserTests(SimpleTestCase):
    def test_saisie_reprise_apres_changement_de_creneau_et_pour_un_autre_eleve(self):
        node = navigateur.node_for(self, "saisie.cjs")
        navigateur.run(self, node, "saisie.cjs")
