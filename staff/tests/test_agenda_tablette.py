"""Agenda sur une tablette de 10 pouces (audit du 27 novembre 2026, point 5) : ce que le serveur rend.

Constats : en 1280 × 800, aucune partie de la grille n'était visible à l'arrivée (huit boutons sur deux lignes, filtres,
liste des ouvertures dépliée) ; en 800 × 1280, la grille était remplacée par la liste sans choix Semaine / Liste ; la
fenêtre de rappels cachait « Nouveau rendez-vous » et les filtres ; les rappels étaient rangés par heure d'alerte.

Ici : la barre de l'agenda (commandes principales, actions secondaires regroupées dans une liste que staff/agenda.js
range sous « Plus d'actions », et qui reste visible sans script), les commandes de chaque rôle et le contrôle serveur
inchangé, la liste des ouvertures repliée, le lien des annulations, la légende sous la grille, l'ordre des rappels.
Le comportement dans Chromium (deux lignes au plus, grille à l'écran, menu au clavier et au doigt, fenêtre de rappels
repliable, Échap et retour du focus, axe-core) : staff/tests/test_agenda_tablette_js.py (e2e/agenda-tablette.cjs).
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
SECONDARY = (
    "Ajouter une ouverture prioritaire",
    "Ajouter un créneau personnel",
    "Horaires habituels",
    "Imprimer la liste",
    "Afficher les annulations",
    "Actualiser",
    "Catégories",
    "Personnaliser mon agenda",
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


class AgendaBarBase(StaffTestCase):
    def page(self, user, **query):
        self.login(user)
        query.setdefault("semaine", FAR_MONDAY.isoformat())
        response = self.client.get(reverse("staff:agenda"), query)
        self.assertEqual(response.status_code, 200)
        return response

    def parts(self, response):
        html = self.html(response)
        toolbar = between(html, '<section class="panel agenda-toolbar"', "</section>")
        menu = between(toolbar, '<ul class="agenda-more-list" id="agenda-autres-actions"', "</ul>")
        return html, toolbar, toolbar.replace(menu, ""), menu


class BarreDeLAgendaTests(AgendaBarBase):
    def test_commandes_principales_dans_la_barre_et_actions_secondaires_regroupees(self):
        html, toolbar, main, menu = self.parts(self.page(self.manager, prof=""))
        main_labels, menu_labels = labels(main), labels(menu)
        for label in PRIMARY:
            with self.subTest(principale=label):
                self.assertIn(label, main_labels)
                self.assertNotIn(label, menu_labels)
        for name in ("Semaine précédente", "Semaine suivante"):
            self.assertIn(f'aria-label="{name}"', main)
        self.assertIn('id="id_semaine"', main)
        self.assertIn('<select id="id_prof" name="prof">', main)
        for label in SECONDARY:
            with self.subTest(secondaire=label):
                self.assertIn(label, menu_labels)
                self.assertNotIn(label, main_labels)
        # Rien de secondaire hors de la barre (avant : huit boutons au-dessus d'elle).
        rest = html.replace(toolbar, "")
        for label in ("Horaires habituels", "Imprimer la liste", "Catégories</a>", "Actualiser"):
            self.assertNotIn(label, rest)
        # Le titre de niveau 2 est la semaine affichée.
        self.assertIn('<h2 class="agenda-week-title">', main)
        self.assertNotIn("L'agenda de la semaine", html)
        # « Nouveau rendez-vous » précède les autres actions et le choix Semaine / Liste (ordre de lecture et de
        # tabulation : semaine, nouveau rendez-vous, autres actions, date, professeur, présentation).
        self.assertLess(main.index("Semaine précédente"), main.index("Nouveau rendez-vous"))
        self.assertLess(toolbar.index("Nouveau rendez-vous"), toolbar.index('id="agenda-autres-actions"'))
        self.assertLess(toolbar.index('id="agenda-autres-actions"'), toolbar.index('id="id_semaine"'))
        self.assertLess(toolbar.index('id="id_prof"'), toolbar.index('aria-label="Présentation de l\'agenda"'))

    def test_sans_script_les_actions_restent_des_liens_visibles(self):
        _html, toolbar, _main, menu = self.parts(self.page(self.manager, prof=""))
        # La liste n'est pas cachée par le gabarit : le script la range sous « Plus d'actions », qu'il crée lui-même.
        self.assertIn('<div class="agenda-more" data-more-actions>', toolbar)
        self.assertNotRegex(menu.split(">", 1)[0], r"\bhidden\b")
        self.assertNotIn("Plus d'actions", toolbar)
        self.assertNotIn("aria-expanded", toolbar)
        links = re.findall(r'<a class="button secondary small-button" href="([^"]+)">', menu)
        self.assertGreaterEqual(len(links), 6)
        # Seule « Imprimer la liste » attend le script (ligne et bouton cachés sans lui).
        self.assertIn('<li hidden><button class="button secondary small-button" type="button" '
                      'data-action="print-agenda" hidden>', menu)

    def test_chaque_role_ne_voit_que_ses_commandes(self):
        limited = make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        cases = {
            # agent : (nouveau rendez-vous, liste des professeurs, actions secondaires attendues)
            "administrateur": (self.admin, {"prof": ""}, True, True, set(SECONDARY)),
            "gestionnaire": (self.manager, {"prof": ""}, True, True, set(SECONDARY)),
            "lecteur": (
                self.reader, {"prof": ""}, False, True,
                {"Imprimer la liste", "Afficher les annulations", "Actualiser", "Personnaliser mon agenda"},
            ),
            "lecteur d'un seul agenda": (
                self.reader_alice, {}, False, False,
                {"Imprimer la liste", "Afficher les annulations", "Actualiser", "Personnaliser mon agenda"},
            ),
            "professeur, son agenda": (self.prof_alice, {}, True, True, set(SECONDARY)),
            # Agenda d'un collègue, en lecture seule : ni ajout chez lui, ni horaires ; « Nouveau rendez-vous » reste
            # (la saisie ne propose que ses propres agendas).
            "professeur, agenda d'un collègue": (
                self.prof_alice, {"prof": self.bruno.pk}, True, True,
                {"Imprimer la liste", "Afficher les annulations", "Actualiser", "Catégories",
                 "Personnaliser mon agenda"},
            ),
            "professeur limité à son agenda": (limited, {}, True, False, set(SECONDARY)),
        }
        for name, (user, query, creates, chooses, secondary) in cases.items():
            with self.subTest(agent=name):
                _html, _toolbar, main, menu = self.parts(self.page(user, **query))
                self.assertEqual("Nouveau rendez-vous" in labels(main), creates)
                self.assertEqual('id="id_prof"' in main, chooses)
                self.assertEqual(set(labels(menu)), secondary)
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
        for name in ("staff:booking_create", "staff:personal_slot_add", "staff:category_list"):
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
        html, toolbar, _main, menu = self.parts(response)
        self.assertNotIn('type="checkbox"', toolbar)
        self.assertIn("Afficher les annulations", labels(menu))
        self.assertIn("annules=1", response.context["cancelled_toggle_url"])
        self.assertIn('<span class="agenda-cancelled-state">Les annulations sont masquées.</span>', html)
        self.assertNotIn('name="annules"', toolbar)
        shown = self.page(self.manager, prof="", annules="1")
        html, toolbar, _main, menu = self.parts(shown)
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
        self.assertIn("Ouvertures et fermetures de la semaine", summary)
        self.assertIn("1 ouverture prioritaire, 1 fermeture", summary)
        # Les actions restent dans la liste dépliée.
        self.assertIn("Modifier", block)
        self.assertIn("Rouvrir", block)

    def test_resume(self):
        closure = mock.Mock(is_closure=True)
        opening = mock.Mock(is_closure=False)
        self.assertEqual(views.changes_summary([object()], []), "1 ouverture prioritaire")
        self.assertEqual(
            views.changes_summary([object(), object()], [opening, closure, closure]),
            "2 ouvertures prioritaires, 1 ouverture, 2 fermetures",
        )
        self.assertEqual(views.changes_summary([], [opening]), "1 ouverture")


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

