"""En-tête de l'espace agents entre 801 et 1000 px (tablette de 10,9 pouces en portrait, fenêtre étroite).

Le menu de gauche réapparaît dès 801 px, mais l'en-tête (Réserver · nom de l'agent · Rappels · Mon compte · Se
déconnecter) restait sur une ligne : la page défilait de côté (52 px à 820 px) et « Se déconnecter » sortait de
l'écran. Le nom de l'agent, qui reste dans le menu « Mon compte », est masqué jusqu'à 1000 px. e2e/run.cjs vérifie
dans Chromium qu'aucune page ne défile de côté à 820 et 900 px.
"""

import re

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase

from core.models import StaffUser
from core.tests.factories import make_user
from staff.tests.helpers import StaffTestCase


class HeaderStylesheetTests(SimpleTestCase):
    def test_le_nom_de_l_agent_est_masque_jusqu_a_1000_px(self):
        with open(finders.find("resco/css/app.css"), encoding="utf-8") as handle:
            css = handle.read()
        blocks = re.findall(r"@media\(max-width:(\d+)px\) \{(.*?)\n\}", css, flags=re.S)
        hidden = [int(width) for width, body in blocks if re.search(r"\.header-user \{\s*display:none;\s*\}", body)]
        self.assertIn(1000, hidden)


class HeaderNameInMenuTests(StaffTestCase):
    def test_le_nom_reste_dans_le_menu_mon_compte(self):
        agent = make_user(StaffUser.Role.MANAGER)
        agent.full_name = "Marie-Christine Delaroche-Vasseur"
        agent.save(update_fields=["full_name"])
        self.login(agent)
        page = self.client.get("/gestion/agenda").content.decode()
        self.assertIn('<span class="header-user">Marie-Christine Delaroche-Vasseur</span>', page)
        self.assertIn('<p class="account-menu-name">Marie-Christine Delaroche-Vasseur</p>', page)
