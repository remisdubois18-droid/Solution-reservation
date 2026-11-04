"""Journal de sécurité : le détail « source » d'un événement n'est un « Mode de connexion » que pour les vraies valeurs
de mode de connexion (« local », « ldap »).

La commande createadmin écrit l'événement admin_created avec source = « createadmin » : la page l'affiche comme une
origine, et non « Mode de connexion : createadmin », qui évoque un mode de connexion inexistant, et cela même quand la
fonction est désactivée. Depuis l'audit ux-agents#2, cette origine est écrite en clair (« Origine : commande lancée sur
le serveur ») au lieu du code « source : createadmin ».
"""

import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import override_settings

from administration.tests.admin_helpers import AdminTestCase, url
from administration.views_admin import detail_lines
from core import security
from core.models import StaffUser

NBSP = chr(0xA0)


@override_settings(RESCO_LDAP_URI="")
class SecurityLogSourceTests(AdminTestCase):
    def security_page(self):
        response = self.client.get(url("security"))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_premier_administrateur_cree_en_ligne_de_commande(self):
        with mock.patch.dict(os.environ, {"RESCO_ADMIN_PASSWORD": "Secours-Tres-Solide-2026!"}):
            call_command(
                "createadmin", "--email", "secours@example.fr", "--nom", "Compte de secours", stdout=StringIO()
            )
        html = self.security_page()
        self.assertIn("Premier administrateur créé", html)
        self.assertIn(f"Origine{NBSP}: commande lancée sur le serveur", html)
        self.assertNotIn("createadmin", html)
        self.assertNotIn("Mode de connexion", html)

    def test_les_vrais_modes_de_connexion_restent_traduits(self):
        security.log_event("invitation_sent", None, user=self.agent, source=StaffUser.AuthSource.LDAP)
        security.log_event("login_password_ok", None, user=self.agent, source=StaffUser.AuthSource.LOCAL)
        html = self.security_page()
        self.assertIn(f"Mode de connexion{NBSP}: Annuaire de la collectivité", html)
        self.assertIn(f"Mode de connexion{NBSP}: Compte local", html)

    def test_detail_lines(self):
        self.assertEqual(
            detail_lines({"source": "createadmin"}, {}), [f"Origine{NBSP}: commande lancée sur le serveur"]
        )
        # Valeur inattendue (liste) : jamais d'erreur.
        self.assertEqual(detail_lines({"source": ["x"]}, {}), [f"Origine{NBSP}: x"])
        self.assertEqual(
            detail_lines({"source": "ldap"}, {}), [f"Mode de connexion{NBSP}: Annuaire de la collectivité"]
        )
