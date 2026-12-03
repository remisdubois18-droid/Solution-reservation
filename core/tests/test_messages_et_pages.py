"""Messages de confirmation, pages « formulaire seulement » ouvertes directement, accords du français.

Audit complement-parcours#8 et ui-accessibilite#5 : les messages (« Votre réservation est confirmée… ») étaient placés
avant le contenu principal : le lien « Aller au contenu » passait par-dessus, et rien ne leur donnait le focus.
Audit ui-accessibilite#8 : une adresse qui n'accepte qu'un envoi de formulaire, ouverte directement, donnait une
page totalement vide (405) ; l'export complet refusé donnait une ligne de texte brut.
"""

import logging
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login
from core.francais import de
from core.models import StaffUser
from core.tests.factories import make_user

APP_JS = Path(settings.BASE_DIR) / "core" / "static" / "resco" / "js" / "app.js"


def named(user, full_name):
    user.full_name = full_name
    user.save(update_fields=["full_name"])
    return user


class MessagesDansLeContenuPrincipalTests(TestCase):
    def test_les_messages_sont_au_debut_de_main(self):
        admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        login(self.client, admin)
        account = named(make_user(StaffUser.Role.READER), "Inès Fabre")
        # Une action qui pose un message, lu sur la page suivante (après la redirection).
        response = self.client.post(
            reverse("administration:user_deactivate", kwargs={"pk": account.pk}), follow=True
        )
        html = response.content.decode()
        self.assertIn("Le compte d&#x27;Inès Fabre est désactivé", html)
        main = html.index('<main id="main-content"')
        area = html.index('id="notifications"')
        self.assertLess(main, area, "les messages doivent être DANS le contenu principal")
        self.assertLess(html.index("Le compte d&#x27;Inès Fabre est désactivé"), html.index("</main>"))

    def test_le_script_commun_donne_le_focus_au_message(self):
        script = APP_JS.read_text(encoding="utf-8")
        self.assertIn("focusFirstNotice", script)
        # Priorité au résumé d'erreurs et aux champs que la page choisit ; jamais dans la version intégrée.
        self.assertIn("[data-focus-on-load], [autofocus]", script)
        self.assertIn("embedded", script)


class PageFormulaireSeulementTests(TestCase):
    def assertFriendly405(self, response, home_label):
        self.assertEqual(response.status_code, 405)
        html = response.content.decode()
        self.assertIn('<html lang="fr">', html)
        self.assertRegex(html, r"<title>Cette adresse ne s(&#x27;|')ouvre pas directement")
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn(home_label, html)
        self.assertIn("POST", response["Allow"])
        self.assertIn("Content-Security-Policy", response)

    def test_deconnexion_ouverte_directement(self):
        self.assertFriendly405(self.client.get(reverse("accounts:logout")), "Retour à l&#x27;espace agents")

    def test_renvoi_de_l_e_mail_ouvert_directement(self):
        self.assertFriendly405(self.client.get(reverse("public:resend_confirmation")), "Retour à l&#x27;accueil")

    def test_import_de_la_liste_de_blocage_ouvert_directement_par_un_administrateur(self):
        login(self.client, make_user(StaffUser.Role.ADMIN, contacts="all"))
        response = self.client.get(reverse("administration:blocklist_import"))
        self.assertFriendly405(response, "Retour à l&#x27;espace agents")
        self.assertContains(response, 'class="side-nav"', status_code=405)  # menu de l'espace agents gardé

    def test_une_seule_ligne_au_journal(self):
        """Relecture 1 : la page de remplacement était journalisée une seconde fois par Django."""
        with self.assertLogs("django.request", logging.WARNING) as logs:
            self.client.get(reverse("accounts:logout"))
        self.assertEqual(len(logs.records), 1, logs.output)
        self.assertIn("Method Not Allowed", logs.output[0])

    def test_head_et_autres_methodes_inchanges(self):
        response = self.client.head(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.content, b"")
        response = self.client.post(reverse("health"))
        self.assertEqual(response.status_code, 405)
        self.assertNotIn(b"<html", response.content)


class ExportCompletRefuseTests(TestCase):
    def setUp(self):
        self.admin = make_user(StaffUser.Role.ADMIN, contacts="none")
        login(self.client, self.admin)

    def test_vraie_page_avec_explication_et_lien(self):
        response = self.client.get(reverse("reports:export_all"))
        self.assertEqual(response.status_code, 403)
        html = response.content.decode()
        self.assertIn('<html lang="fr">', html)
        self.assertRegex(html, r"<title>[^<]*Accès refusé")
        self.assertIn("L'export complet demande l'accès à toutes les coordonnées", html)
        self.assertIn(f'href="{reverse("administration:users")}"', html)
        self.assertIn(f'href="{reverse("reports:home")}"', html)
        response = self.client.post(reverse("reports:export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"format_version", response.content)

    def test_lien_propose_seulement_si_l_export_est_possible(self):
        export = f'href="{reverse("reports:export_all")}"'
        home = self.client.get(reverse("reports:home"))
        self.assertNotContains(home, export)
        self.assertContains(home, "il demande le droit «&nbsp;Toutes les coordonnées&nbsp;»")
        self.admin.contacts_scope = StaffUser.ContactsScope.ALL
        self.admin.save()
        self.assertContains(self.client.get(reverse("reports:home")), export)


class ElisionTests(SimpleTestCase):
    def test_de_et_d_apostrophe(self):
        cases = {
            "Jean Dupont": "de Jean Dupont",
            "Inès Fabre": "d'Inès Fabre",
            "Émilie Roux": "d'Émilie Roux",
            "Alice Martin": "d'Alice Martin",
            "Œdipe": "d'Œdipe",
            "Yves Lemaire": "d'Yves Lemaire",
            "Yann Le Goff": "de Yann Le Goff",
            "Hugo Bernard": "de Hugo Bernard",
            "Ugo": "d'Ugo",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(de(name), expected)


class ElisionDansLesMessagesTests(TestCase):
    def test_compte_cree_pour_ines(self):
        from django.contrib.messages import get_messages

        admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        login(self.client, admin)
        account = named(make_user(StaffUser.Role.READER), "Inès Fabre")
        response = self.client.post(reverse("administration:user_deactivate", kwargs={"pk": account.pk}))
        texts = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any(text.startswith("Le compte d'Inès Fabre est désactivé") for text in texts), texts)
        self.assertFalse(any("de Inès" in text for text in texts))

    def test_titres_de_page(self):
        admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        login(self.client, admin)
        account = named(make_user(StaffUser.Role.READER), "Éloïse Petit")
        html = self.client.get(reverse("administration:user_edit", kwargs={"pk": account.pk})).content.decode()
        self.assertRegex(html, r"Compte d(&#x27;|')Éloïse Petit")
        self.assertNotIn("Compte de Éloïse", html)
        self.assertIsNone(re.search(r"de Éloïse", html))
