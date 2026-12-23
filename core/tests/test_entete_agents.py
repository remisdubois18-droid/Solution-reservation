"""En-tête et rubriques de l'espace agents entre 801 et 1000 px (tablette de 10,9 pouces en portrait, fenêtre
étroite).

Le menu de gauche réapparaissait dès 801 px, mais l'en-tête (Réserver · nom de l'agent · Rappels · Mon compte · Se
déconnecter) restait sur une ligne : la page défilait de côté (52 px à 820 px) et « Se déconnecter » sortait de
l'écran ; la barre de l'agenda prenait quatre lignes de commandes. Jusqu'à 1000 px, le nom de l'agent (qui reste dans
le menu « Mon compte ») est masqué et les rubriques passent en bande au-dessus du contenu, comme en 800 px.
e2e/run.cjs vérifie dans Chromium qu'aucune page ne défile de côté à 820 et 900 px, et e2e/agenda-tablette.cjs que la
barre de l'agenda tient sur deux lignes de commandes.
"""

import re

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase

from core.models import StaffUser
from core.tests.factories import make_user
from staff.tests.helpers import StaffTestCase


def media_blocks():
    """Blocs @media(max-width:Npx) de la feuille commune : [(N, contenu)]."""
    with open(finders.find("resco/css/app.css"), encoding="utf-8") as handle:
        css = handle.read()
    return [(int(width), body) for width, body in re.findall(r"@media\(max-width:(\d+)px\) \{(.*?)\n\}", css, re.S)]


class HeaderStylesheetTests(SimpleTestCase):
    def test_le_nom_de_l_agent_est_masque_jusqu_a_1000_px(self):
        hidden = [width for width, body in media_blocks() if re.search(r"\.header-user \{\s*display:none;\s*\}", body)]
        self.assertIn(1000, hidden)

    def test_rubriques_en_bande_jusqu_a_1000_px(self):
        # De 801 à 1000 px, le menu de gauche (155 px) laissait trop peu de place : la barre de l'agenda prenait quatre
        # lignes de commandes (801 à 870 px) et la grille descendait d'une centaine de pixels. Les rubriques passent
        # en bande au-dessus du contenu, comme en 800 px (e2e/agenda-tablette.cjs : deux lignes au plus à 820 et 900).
        bands = [width for width, body in media_blocks() if re.search(r"\.management-layout \{\s*display:block;", body)]
        self.assertIn(1000, bands)
        # Plusieurs blocs « jusqu'à 1000 px » existent dans la feuille (liste de la cloche, plus bas) : celui de la bande.
        body = next(text for width, text in media_blocks() if width == 1000 and ".management-layout {" in text)
        # Le menu passe à la ligne, il ne défile plus.
        self.assertRegex(body, r"\.side-nav \{\s*display:flex;\s*flex-wrap:wrap;\s*overflow:visible;")
        self.assertRegex(body, r"\.nav-note \{\s*display:none;")


class HeaderNameInMenuTests(StaffTestCase):
    def test_le_nom_reste_dans_le_menu_mon_compte(self):
        agent = make_user(StaffUser.Role.MANAGER)
        agent.full_name = "Marie-Christine Delaroche-Vasseur"
        agent.save(update_fields=["full_name"])
        self.login(agent)
        page = self.client.get("/gestion/agenda").content.decode()
        self.assertIn('<span class="header-user">Marie-Christine Delaroche-Vasseur</span>', page)
        self.assertIn('<p class="account-menu-name">Marie-Christine Delaroche-Vasseur</p>', page)


class ReminderPanelStylesheetTests(SimpleTestCase):
    def test_liste_de_la_cloche_contre_le_bord_de_l_en_tete_jusqu_a_1000_px(self):
        # Audit du 21/12/2026 (COD-02, e2e/agenda-tablette.cjs avec axe-core) : alignée sur la cloche, la liste
        # laissait du lien « Rapports » une bande de 5 px à 800 px (cible trop petite au doigt).
        bodies = [text for width, text in media_blocks() if width == 1000]
        self.assertTrue(
            any(re.search(r"\.reminder-menu \{\s*position:static;", text) for text in bodies)
            and any(re.search(r"\.reminder-panel \{\s*right:12px;", text) for text in bodies)
        )
