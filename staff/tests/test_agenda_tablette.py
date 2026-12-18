"""Agenda sur une tablette de 10 pouces (audit du 27 novembre 2026, point 5) : ce que le serveur rend.

Constats : en 1280 × 800, aucune partie de la grille n'était visible à l'arrivée (huit boutons sur deux lignes, filtres,
liste des ouvertures dépliée) ; en 800 × 1280, la grille était remplacée par la liste sans choix Semaine / Liste ; la
fenêtre de rappels cachait « Nouveau rendez-vous » et les filtres ; les rappels étaient rangés par heure d'alerte.

Ici : la barre de l'agenda (commandes principales ; menus « Ajouter ou modifier » (version 0.7.0-rc2) et « Plus
d'actions », des listes de liens que staff/agenda.js range chacune sous un bouton, et qui restent visibles sans script),
les commandes de chaque rôle et le contrôle serveur inchangé, la liste de la semaine repliée, le lien des annulations,
la légende sous la grille, l'ordre des rappels. Le menu « Ajouter ou modifier » lui-même (adresses, droits par entrée) :
staff/tests/test_agenda_menu.py. Le comportement dans Chromium (deux lignes au plus, grille à l'écran, menu au clavier
et au doigt, fenêtre de rappels repliable, Échap et retour du focus, axe-core) : staff/tests/test_agenda_tablette_js.py
(e2e/agenda-tablette.cjs).
"""

import re
from html import unescape
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from core import timeutils
from core.models import AgendaReminder, AvailabilityException, PersonalSlot, StaffUser
from core.tests.factories import make_user
from staff import views
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far

Role = StaffUser.Role
ROOT = Path(settings.BASE_DIR)

PRIMARY = ("Nouveau rendez-vous", "Aujourd'hui", "Afficher", "Semaine", "Liste")
# « Plus d'actions » : ce qui ne change pas l'agenda.
SECONDARY = ("Imprimer la liste", "Afficher les annulations", "Actualiser", "Personnaliser mon agenda")
# « Ajouter ou modifier » : tout ce qui change l'agenda, en deux groupes.
EDIT_ADD = (
    "Un rendez-vous",
    "Des créneaux ponctuels",
    "Des créneaux prioritaires",
    "Une fermeture",
    "Un créneau personnel",
    "Des horaires habituels",
)
EDIT_CHANGE = (
    "Les horaires habituels",
    "Les créneaux ponctuels et prioritaires",
    "Les fermetures (rouvrir)",
    "La durée des rendez-vous",
    "Les catégories de l'agenda",
)
EDIT_ALL = set(EDIT_ADD) | set(EDIT_CHANGE)
EDIT_HOLDER = '<div class="agenda-more agenda-edit-menu" data-more-actions data-menu-label="Ajouter ou modifier">'
MORE_HOLDER = (
    """<div class="agenda-more" data-more-actions data-menu-label="Plus d'actions" """
    'data-toggle-class="agenda-more-toggle">'
)


def between(text, start, end):
    begin = text.index(start)
    return text[begin : text.index(end, begin) + len(end)]


def labels(fragment):
    """Textes visibles des liens et boutons d'un morceau de page (icônes et textes cachés retirés)."""
    found = []
    for inner in re.findall(r"<(?:a|button)\b[^>]*>(.*?)</(?:a|button)>", fragment, re.S):
        inner = re.sub(r'<span class="sr-only">.*?</span>', "", inner, flags=re.S)
        found.append(re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", inner))).strip())
    return found


def entry_names(fragment):
    """Noms des entrées du menu « Ajouter ou modifier » (sans leur phrase d'aide)."""
    return [unescape(name) for name in re.findall(r'<span class="agenda-edit-name" id="[^"]+">(.*?)</span>', fragment)]


class AgendaBarBase(StaffTestCase):
    def page(self, user, **query):
        self.login(user)
        query.setdefault("semaine", FAR_MONDAY.isoformat())
        response = self.client.get(reverse("staff:agenda"), query)
        self.assertEqual(response.status_code, 200)
        return response

    def parts(self, response):
        """(page, barre, barre sans les deux menus, « Plus d'actions », « Ajouter ou modifier » ou "")."""
        html = self.html(response)
        toolbar = between(html, '<section class="panel agenda-toolbar"', "</section>")
        menu = between(toolbar, '<ul class="agenda-more-list" id="agenda-autres-actions"', "</ul>")
        edit = ""
        if EDIT_HOLDER in toolbar:
            edit = toolbar[toolbar.index(EDIT_HOLDER) : toolbar.index(MORE_HOLDER)]
        return html, toolbar, toolbar.replace(menu, "").replace(edit, ""), menu, edit


class BarreDeLAgendaTests(AgendaBarBase):
    def test_commandes_principales_dans_la_barre_et_actions_secondaires_regroupees(self):
        html, toolbar, main, menu, edit = self.parts(self.page(self.manager, prof=""))
        main_labels, menu_labels = labels(main), labels(menu)
        for label in PRIMARY:
            with self.subTest(principale=label):
                self.assertIn(label, main_labels)
                self.assertNotIn(label, menu_labels)
                self.assertNotIn(label, entry_names(edit))
        for name in ("Semaine précédente", "Semaine suivante"):
            self.assertIn(f'aria-label="{name}"', main)
        self.assertIn('id="id_semaine"', main)
        self.assertIn('<select id="id_prof" name="prof">', main)
        self.assertEqual(menu_labels, list(SECONDARY))
        # Version 1.4.0 : le gestionnaire ajoute aussi un professeur (fiche et compte).
        self.assertEqual(entry_names(edit), [*EDIT_ADD, "Un professeur", *EDIT_CHANGE])
        for label in (*SECONDARY, *EDIT_ADD, *EDIT_CHANGE):
            with self.subTest(secondaire=label):
                self.assertNotIn(label, main_labels)
        # Rien de secondaire hors de la barre (avant : huit boutons au-dessus d'elle).
        rest = html.replace(toolbar, "")
        for label in ("Horaires habituels", "Imprimer la liste", "Catégories</a>", "Actualiser", "data-menu-entry"):
            self.assertNotIn(label, rest)
        self.assertEqual(entry_names(rest), [])
        # Le titre de niveau 2 est la semaine affichée.
        self.assertIn('<h2 class="agenda-week-title">', main)
        self.assertNotIn("L'agenda de la semaine", html)
        # « Nouveau rendez-vous » précède les menus et le choix Semaine / Liste (ordre de lecture et de tabulation :
        # semaine, nouveau rendez-vous, ajouter ou modifier, plus d'actions, date, professeur, présentation).
        self.assertLess(main.index("Semaine précédente"), main.index("Nouveau rendez-vous"))
        self.assertLess(toolbar.index("Nouveau rendez-vous"), toolbar.index('id="agenda-ajouter-modifier"'))
        self.assertLess(toolbar.index('id="agenda-ajouter-modifier"'), toolbar.index('id="agenda-autres-actions"'))
        self.assertLess(toolbar.index('id="agenda-autres-actions"'), toolbar.index('id="id_semaine"'))
        self.assertLess(toolbar.index('id="id_prof"'), toolbar.index('aria-label="Présentation de l\'agenda"'))

    def test_sans_script_les_actions_restent_des_liens_visibles(self):
        _html, toolbar, _main, menu, edit = self.parts(self.page(self.manager, prof=""))
        # Les listes ne sont pas cachées par le gabarit : le script les range sous « Ajouter ou modifier » et « Plus
        # d'actions », des boutons qu'il crée lui-même (nom donné par data-menu-label).
        self.assertIn(MORE_HOLDER, toolbar)
        self.assertIn(EDIT_HOLDER, toolbar)
        self.assertNotRegex(menu.split(">", 1)[0], r"\bhidden\b")
        edit_list = between(edit, '<div class="agenda-more-list agenda-edit-list"', ">")
        self.assertNotRegex(edit_list, r"\bhidden\b")
        self.assertNotIn("<button", edit)
        self.assertNotIn("aria-expanded", toolbar)
        links = re.findall(r'<a class="button secondary small-button" href="([^"]+)">', menu)
        self.assertEqual(len(links), 3)
        entries = re.findall(r'<a class="agenda-edit-link" href="([^"]+)"', edit)
        self.assertEqual(len(entries), len(EDIT_ALL) + 1)  # + « Un professeur » (gestionnaire, version 1.4.0)
        self.assertTrue(all(href.startswith("/gestion/") for href in entries))
        # Seule « Imprimer la liste » attend le script (ligne et bouton cachés sans lui) ; l'icône du bouton « Ajouter
        # ou modifier » aussi (le script la place dans le bouton).
        self.assertIn('<li hidden><button class="button secondary small-button" type="button" '
                      'data-action="print-agenda" hidden>', menu)
        self.assertIn('<span class="agenda-menu-icon" data-menu-icon hidden>', edit)

    def test_chaque_role_ne_voit_que_ses_commandes(self):
        limited = make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        cases = {
            # agent : (nouveau rendez-vous, liste des professeurs, entrées « Ajouter ou modifier »)
            "administrateur": (self.admin, {"prof": ""}, True, True, EDIT_ALL | {"Un professeur"}),
            # Version 1.4.0 : le gestionnaire ajoute aussi un professeur (fiche et compte).
            "gestionnaire": (self.manager, {"prof": ""}, True, True, EDIT_ALL | {"Un professeur"}),
            # Version 0.7.0-rc3 : le lecteur saisit un rendez-vous dans les agendas qu'il consulte (créneau libre).
            "lecteur": (self.reader, {"prof": ""}, True, True, set()),
            "lecteur d'un seul agenda": (self.reader_alice, {}, True, False, set()),
            "professeur, son agenda": (self.prof_alice, {}, True, True, EDIT_ALL),
                # Agenda d'un collègue, en lecture seule : ni ajout chez lui, ni horaires ; « Nouveau rendez-vous » et
            # « Un rendez-vous » restent (saisie sur un créneau libre de ce collègue ou dans ses propres agendas),
            # et ses catégories.
            "professeur, agenda d'un collègue": (
                self.prof_alice, {"prof": self.bruno.pk}, True, True, {"Un rendez-vous", "Les catégories de l'agenda"},
            ),
            "professeur limité à son agenda": (limited, {}, True, False, EDIT_ALL),
        }
        for name, (user, query, creates, chooses, entries) in cases.items():
            with self.subTest(agent=name):
                _html, toolbar, main, menu, edit = self.parts(self.page(user, **query))
                self.assertEqual("Nouveau rendez-vous" in labels(main), creates)
                self.assertEqual('id="id_prof"' in main, chooses)
                # « Plus d'actions » : les mêmes quatre actions pour tous.
                self.assertEqual(set(labels(menu)), set(SECONDARY))
                self.assertEqual(set(entry_names(edit)), entries)
                # Aucune entrée : pas de menu du tout (lecteur).
                self.assertEqual(EDIT_HOLDER in toolbar, bool(entries))
                if not chooses:
                    self.assertRegex(main, r'<input type="hidden" name="prof" value="\d+">')

    def test_le_professeur_limite_ne_voit_que_lui(self):
        limited = make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        self.booking(self.alice, far(1, 10), student_first_name="Zélie")
        self.booking(self.bruno, far(1, 11), student_first_name="Yanis")
        response = self.page(limited, prof=self.alice.pk)  # adresse modifiée à la main
        page = self.html(response)
        self.assertNotIn("Zélie", page)
        self.assertIn("Yanis", page)
        self.assertNotIn("Alice Martin", page)
        # L'erreur est dite, sans lien vers la liste « Professeur », qui n'est pas affichée.
        self.assertIn("Ce professeur n&#x27;est pas disponible.", page)
        self.assertNotIn('href="#id_prof"', page)
        self.assertNotIn('id="id_prof"', page)

    def test_liste_des_reservations_garde_le_lien_vers_la_liste_professeur(self):
        """Liste des réservations d'un lecteur limité à un professeur : la liste « Professeur » y reste affichée ;
        l'erreur d'une adresse modifiée à la main (ancien signet) mène donc à elle, comme avant."""
        for user in (self.reader_alice, make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)):
            with self.subTest(user=user.email):
                self.login(user)
                page = self.client.get(reverse("staff:bookings"), {"prof": "999999"}).content.decode()
                self.assertIn('<select id="id_prof" name="prof">', page)
                summary = between(page, 'id="error-summary"', "</ul>")
                self.assertIn('<a href="#id_prof">Professeur&nbsp;: Ce professeur n&#x27;est pas disponible.</a>', summary)

    def test_controle_serveur_inchange(self):
        """Les liens ne sont qu'un raccourci : les pages visées refusent toujours ce que l'agent ne peut pas faire."""
        self.login(self.reader)
        # Version 0.7.0-rc3 : la saisie d'un rendez-vous est ouverte au lecteur (créneau libre seulement :
        # staff/tests/test_create.py) ; le reste lui reste refusé.
        for name in ("staff:personal_slot_add", "staff:category_list"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.login(self.prof_alice)
        response = self.client.get(reverse("staff:personal_slot_add"), {"prof": self.bruno.pk})
        self.assertNotContains(response, f'<option value="{self.bruno.pk}"')

    def test_en_tete_resserre_et_legende_sous_la_grille(self):
        self.booking(self.alice, far(1, 14))
        html = self.html(self.page(self.admin, prof=""))
        self.assertIn('<body class="agenda-page">', html)
        self.assertIn("<h1>Agenda</h1>", html)
        self.assertLess(html.index('class="panel agenda-surface'), html.index('class="agenda-legend"'))
        self.assertLess(html.index('class="agenda-legend"'), html.index("Pour voir les créneaux libres"))


class AnnulationsTests(AgendaBarBase):
    def test_un_lien_pour_les_afficher_puis_les_masquer(self):
        response = self.page(self.manager, prof="")
        html, toolbar, _main, menu, _edit = self.parts(response)
        self.assertNotIn('type="checkbox"', toolbar)
        self.assertIn("Afficher les annulations", labels(menu))
        self.assertIn("annules=1", response.context["cancelled_toggle_url"])
        self.assertIn('<span class="agenda-cancelled-state">Les annulations sont masquées.</span>', html)
        self.assertNotIn('name="annules"', toolbar)
        shown = self.page(self.manager, prof="", annules="1")
        html, toolbar, _main, menu, _edit = self.parts(shown)
        self.assertIn("Masquer les annulations", labels(menu))
        self.assertIn('<input type="hidden" name="annules" value="1">', toolbar)
        self.assertNotIn("annules", shown.context["cancelled_toggle_url"])


class OuverturesEtFermeturesTests(AgendaBarBase):
    def test_liste_repliee_et_resumee_dans_son_titre(self):
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(2, 10), ends_at=far(2, 11), priority=True,
            replace_hours=48,
        )
        AvailabilityException.objects.create(teacher=self.alice, kind="closed", starts_at=far(1, 9), ends_at=far(1, 12))
        html = self.html(self.page(self.admin, prof=self.alice.pk))
        block = between(html, '<details class="panel priority-openings">', "</details>")
        self.assertNotIn("<details open", html)
        summary = between(block, "<summary", "</summary>")
        self.assertIn("Créneaux ponctuels, prioritaires et fermetures de la semaine", summary)
        self.assertIn("1 période de créneaux prioritaires, 1 fermeture", summary)
        # Les actions restent dans la liste dépliée.
        self.assertIn("Modifier", block)
        self.assertIn("Rouvrir", block)
        # Noms retenus (version 0.7.0-rc2) : plus d'« ouverture » dans la liste.
        self.assertIn("Créneaux prioritaires</span>", block)
        self.assertIn("Fermeture</span>", block)
        self.assertNotIn("uverture", re.sub(r"<[^>]+>", "", block).replace("heure d'ouverture", ""))

    def test_resume(self):
        closure = mock.Mock(is_closure=True)
        opening = mock.Mock(is_closure=False)
        self.assertEqual(views.changes_summary([object()], []), "1 période de créneaux prioritaires")
        self.assertEqual(
            views.changes_summary([object(), object()], [opening, closure, closure]),
            "2 périodes de créneaux prioritaires, 1 période de créneaux ponctuels, 2 fermetures",
        )
        self.assertEqual(views.changes_summary([], [opening]), "1 période de créneaux ponctuels")


class OrdreDesRappelsTests(StaffTestCase):
    """Rangés par heure de l'élément, puis heure du rappel (comme la fenêtre de rappel d'Outlook) : un rendez-vous de
    14:00 annoncé 15 minutes avant venait après une réunion de 14:30 annoncée une heure avant."""

    NOW = far(1, 13, 50)

    def setUp(self):
        super().setUp()
        lesson = self.booking(starts_at=far(1, 14), student_first_name="Léa", student_last_name="Durand")
        meeting = PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 14, 30), ends_at=far(1, 15, 30), title="Réunion pédagogique"
        )
        rehearsal = PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 14), ends_at=far(1, 15), title="Répétition"
        )
        AgendaReminder.objects.create(user=self.prof_alice, booking=lesson, minutes=15)  # rappel à 13:45
        AgendaReminder.objects.create(user=self.prof_alice, personal_slot=meeting, minutes=60)  # 13:30
        AgendaReminder.objects.create(user=self.prof_alice, personal_slot=rehearsal, minutes=60)  # 13:00

    def frozen(self):
        return mock.patch.object(timeutils, "now", return_value=self.NOW)

    def test_service_json_et_page_dans_le_meme_ordre(self):
        expected = ["Répétition", "Léa Durand – Violon", "Réunion pédagogique"]
        from core.services import categories

        self.assertEqual([entry.due.title for entry in categories.agent_reminders(self.prof_alice, self.NOW)], expected)
        self.login(self.prof_alice)
        with self.frozen():
            data = self.client.get(reverse("staff:agenda_reminders"), HTTP_X_RESCO_AUTOMATIQUE="1").json()
            page = self.html(self.client.get(reverse("staff:my_reminders")))
        self.assertEqual([item["title"] for item in data["reminders"]], expected)
        self.assertEqual(data["pending"], 3)
        positions = [page.index(title) for title in expected]
        self.assertEqual(positions, sorted(positions))


class FeuillesEtScriptsTests(SimpleTestCase):
    """Ce que le navigateur reçoit pour la tablette (le comportement est vérifié dans Chromium, voir plus haut)."""

    def text(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_tablette_en_portrait_garde_la_grille_le_telephone_la_liste(self):
        app = self.text("core/static/resco/css/app.css")
        self.assertRegex(
            app, r"@media\(max-width:640px\) \{\n  \.agenda-scroll,\.agenda-view-switch \{\n    display:none;"
        )
        self.assertNotRegex(app, r"@media\(max-width:800px\) \{[^@]*\.agenda-scroll,\.agenda-view-switch \{")
        staff = self.text("staff/static/staff/staff.css")
        self.assertRegex(staff, r"@media\(max-width:900px\) \{\n  \.agenda-scroll \{\n    --ag-zoom:\.72;")
        grid = self.text("staff/static/staff/agenda-grille.css")
        self.assertIn("minmax(calc(var(--ag-d1) * var(--ag-zoom,1)),1fr)", grid)

    def test_fenetre_de_rappels_bornee_et_cibles_de_44_pixels(self):
        app = self.text("core/static/resco/css/app.css")
        window = between(app, "\n.reminder-window {", "}")
        self.assertIn("max-height:min(28rem, 45vh);", window)
        buttons = between(app, ".reminder-window-close,\n.reminder-window-fold {", "}")
        self.assertIn("min-width:44px;", buttons)
        self.assertIn("min-height:44px;", buttons)
        self.assertIn(".reminder-window .button,\n.reminder-panel .button {\n  min-height:44px;", app)

    def test_scripts(self):
        agenda = self.text("staff/static/staff/agenda.js")
        for fragment in (
            "toggle.setAttribute('aria-expanded', 'false');",
            "toggle.setAttribute('aria-controls', list.id);",
            "close(true);",
            "holder.addEventListener('focusout'",
            # La fenêtre de rappels se replie le temps que « Plus d'actions » est ouvert (comme pour la cloche).
            "toggle.setAttribute('data-fold-reminders', '');",
            "toggle.dispatchEvent(new CustomEvent('menu-toggle', { bubbles: true }));",
            "box.style.maxHeight = room + 'px';",
            "' (plus à ' + side + ' dans la grille)'",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, agenda)
        reminders = self.text("core/static/resco/js/rappels.js")
        for fragment in (
            "var FOLD_KEY = 'rendevo-rappels-replies-' + USER;",
            "fold.setAttribute('aria-expanded', folded ? 'false' : 'true');",
            "foldWord.textContent = folded ? 'Afficher' : 'Réduire';",
            "setFolded(!panel.hidden || pageMenuOpen() || byAgent);",
            "document.querySelector('[data-fold-reminders][aria-expanded=\"true\"]')",
            "document.addEventListener('menu-toggle', applyFold);",
            "headers: { Accept: 'application/json', 'X-Resco-Automatique': '1' }",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, reminders)


class AgendaSansProfesseurTests(StaffTestCase):
    """Site qui ne compte encore aucun professeur (demande du 11 décembre 2026) : la grille et le menu « Ajouter ou
    modifier » restent là, pour tout commencer depuis l'agenda."""

    def setUp(self):
        super().setUp()
        from core.models import Teacher

        Teacher.objects.all().delete()

    def get(self, user):
        self.login(user)
        response = self.client.get(reverse("staff:agenda"))
        self.assertEqual(response.status_code, 200)
        return self.html(response)

    def test_l_administrateur_garde_la_grille_et_peut_ajouter_un_professeur(self):
        html = self.get(self.admin)
        self.assertIn("agenda-grid-body", html)
        self.assertIn("Aucun professeur pour l'instant", html)
        self.assertIn(EDIT_HOLDER, html)
        names = entry_names(html)
        self.assertIn("Un professeur", names)
        self.assertIn("Les catégories de l'agenda", names)
        self.assertIn(f'href="{reverse("administration:teacher_create")}"', html)
        # Rien qui demande un professeur : ni « Nouveau rendez-vous », ni « Ajouter » sous les jours.
        self.assertNotIn("Nouveau rendez-vous", html)
        self.assertNotIn("data-day-add", html)

    def test_un_lecteur_voit_la_grille_sans_menu(self):
        reader = make_user(Role.READER)
        html = self.get(reader)
        self.assertIn("agenda-grid-body", html)
        self.assertNotIn(EDIT_HOLDER, html)
        self.assertIn("Aucun agenda ne vous est encore confié", html)
