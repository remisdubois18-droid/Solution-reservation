"""Script d'avertissement avant la déconnexion (core/static/resco/js/session.js), essayé dans un vrai navigateur.

Relecture : le script déclarait la session expirée à la moindre panne passagère (réponse 502 pendant un redémarrage,
réseau du téléphone pas encore revenu, échec du clic « Rester connecté(e) »), alors qu'elle vivait encore ; « Me
reconnecter » ramenait l'agent sur sa page et la saisie promise était jetée. Le scénario complet est dans
e2e/session.cjs (Chromium piloté par Playwright, sans serveur : réponses et horloge simulées). Ce test le lance quand
Node, Playwright et Chromium sont installés sur le poste ; sinon il est ignoré (les tests Django n'en dépendent pas),
sauf avec RESCO_NAVIGATEUR_REQUIS=1 qui fait alors échouer le test (core/tests/navigateur.py).
"""

from django.test import SimpleTestCase

from core.tests import navigateur


class SessionScriptInBrowserTests(SimpleTestCase):
    def test_panne_passagere_rester_connecte_et_saisie_remise(self):
        node = navigateur.node_for(self, "session.cjs")
        navigateur.run(self, node, "session.cjs")
