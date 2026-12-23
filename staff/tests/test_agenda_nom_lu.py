"""Nom lu des cases de l'agenda (audit du 21 décembre 2026, constat ACC-02, WCAG 2.5.3 « Étiquette dans le nom »).

Avant : chaque case de la vue Semaine (/gestion/agenda, a.agenda-event) portait un aria-label construit à part
(« 14:00 – 14:30 · Léa Alicia · Piano · À venir »), qui ne commençait pas par son texte visible
(« 14:00 – 14:30 À venir Léa Alicia Piano ») : un agent qui pilote l'ordinateur à la voix, en disant ce qu'il voit,
ne trouvait pas la case. Maintenant le nom lu est le texte visible de la case, dans le même ordre, suivi des précisions
(span sr-only) : statut complet, informations masquées par l'agent, ce que fait la case. Même règle pour les lignes de
la vue Liste (a.agenda-list-event).

Le test lit la page rendue : pour chaque lien, le texte visible (sans les parties sr-only, print-only et aria-hidden) et
le nom lu (aria-label s'il y en a un, sinon le texte sans les parties aria-hidden et print-only), espaces (insécables
compris) ramenés à un seul ; le nom lu doit commencer par le texte visible.
"""

import datetime as dt
import re
from html.parser import HTMLParser
from unittest import mock

from core import timeutils
from core.models import AgendaDisplay, AvailabilityException, PersonalSlot
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
CASES = ("agenda-event", "agenda-list-event")


class _Cases(HTMLParser):
    """Liens des cases de l'agenda : (classes, aria-label, texte visible, texte lu sans aria-label)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []  # (balise, caché à l'écran, caché aux aides techniques)
        self.current = None
        self.depth = 0
        self.found = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "a" and self.current is None and any(name in classes for name in CASES):
            self.current = {"classes": classes, "label": attrs.get("aria-label"), "visible": [], "read": []}
            self.depth = len(self.stack)
        if tag in VOID:
            return
        parent_screen, parent_at = (self.stack[-1][1], self.stack[-1][2]) if self.stack else (False, False)
        screen_hidden = parent_screen or "sr-only" in classes or "print-only" in classes
        at_hidden = parent_at or attrs.get("aria-hidden") == "true" or "print-only" in classes
        if attrs.get("hidden") is not None:
            screen_hidden = at_hidden = True
        self.stack.append((tag, screen_hidden or at_hidden, at_hidden))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        while self.stack:
            open_tag = self.stack.pop()[0]
            if open_tag == tag:
                break
        if self.current is not None and tag == "a" and len(self.stack) == self.depth:
            self.found.append(self.current)
            self.current = None

    def handle_data(self, data):
        if self.current is None:
            return
        screen_hidden, at_hidden = (self.stack[-1][1], self.stack[-1][2]) if self.stack else (False, False)
        if not screen_hidden:
            self.current["visible"].append(data)
        if not at_hidden:
            self.current["read"].append(data)


def _clean(parts):
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def cases_of(html):
    parser = _Cases()
    parser.feed(html)
    return [
        {
            "classes": case["classes"],
            "visible": _clean(case["visible"]),
            "name": _clean([case["label"]]) if case["label"] is not None else _clean(case["read"]),
        }
        for case in parser.found
    ]


class AgendaCaseNameTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        # Heure figée au lundi matin de la semaine affichée : ses créneaux libres sont à venir et proposés.
        patcher = mock.patch.object(timeutils, "now", return_value=far(0, 8))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.login(self.admin)
        self.booking(self.alice, far(1, 14), student_first_name="Léa", student_last_name="Alicia", instrument="Piano")
        self.booking(self.bruno, far(1, 15), student_first_name="Hugo", student_last_name="Brunel")
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 16), ends_at=far(1, 17), title="Réunion pédagogique"
        )
        AvailabilityException.objects.create(teacher=self.alice, kind="closed", starts_at=far(1, 9), ends_at=far(1, 10))
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(2, 18), ends_at=far(2, 19), priority=True, replace_hours=48
        )

    def page(self, user=None, **query):
        params = {"semaine": FAR_MONDAY.isoformat(), "prof": ""}
        params.update(query)
        if user is not None:
            self.login(user)
        response = self.client.get(self.url("staff:agenda", **params))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def assertNamesStartWithVisibleText(self, html, kinds):
        cases = cases_of(html)
        for kind in kinds:
            self.assertTrue(any(kind in case["classes"] for case in cases), f"aucune case « {kind} » dans la page")
        for case in cases:
            with self.subTest(case=case["visible"]):
                self.assertTrue(case["visible"], case)
                self.assertTrue(
                    case["name"].startswith(case["visible"]),
                    f"nom lu « {case['name']} » ne commence pas par le texte visible « {case['visible']} »",
                )
                # Dans la grille, les précisions suivent le texte visible : le nom lu dit plus que la case.
                if "agenda-event" in case["classes"]:
                    self.assertGreater(len(case["name"]), len(case["visible"]))
        return cases

    def test_vue_semaine_tous_les_professeurs(self):
        cases = self.assertNamesStartWithVisibleText(
            self.page(), ["agenda-event", "agenda-personal", "agenda-list-event"]
        )
        lea = next(case for case in cases if "Léa Alicia" in case["visible"] and "agenda-event" in case["classes"])
        self.assertTrue(lea["visible"].startswith("14:00 – 14:30 À venir Léa Alicia Piano Alice Martin"), lea)
        self.assertIn("statut : à venir", lea["name"])

    def test_agenda_d_un_professeur_avec_creneaux_libres(self):
        cases = self.assertNamesStartWithVisibleText(
            self.page(prof=str(self.alice.pk)), ["agenda-free-slot", "is-priority-free", "agenda-closure"]
        )
        free = next(case for case in cases if "agenda-free-slot" in case["classes"] and "Libre" in case["visible"])
        self.assertIn("créneau libre, proposé aux familles", free["name"])

    def test_informations_masquees_par_l_agent_dans_les_precisions(self):
        """Statut remplacé par une icône, élève et instrument masqués : ces informations restent dans le nom lu, à la
        fin (« Une information masquée reste dans le nom lu », staff/affichage.py)."""
        AgendaDisplay.objects.create(
            user=self.admin, show_status=False, show_student=False, show_instrument=False, show_time=False
        )
        cases = self.assertNamesStartWithVisibleText(self.page(), ["agenda-event", "agenda-list-event"])
        lea = next(case for case in cases if "Léa Alicia" in case["name"] and "agenda-event" in case["classes"])
        self.assertNotIn("Léa Alicia", lea["visible"])
        self.assertIn("14:00 – 14:30", lea["name"])
        self.assertIn("Piano", lea["name"])
        self.assertIn("statut : à venir", lea["name"])

    def test_aucune_case_n_a_d_aria_label(self):
        html = self.page()
        for case in re.findall(r'<a class="agenda-(?:list-)?event[^>]*>', html):
            self.assertNotIn("aria-label=", case)

    def test_lecteur_semaine_en_lecture_seule(self):
        self.assertNamesStartWithVisibleText(self.page(self.reader), ["agenda-event"])


class CaseDetailsTests(StaffTestCase):
    def test_precisions_d_un_rendez_vous_prioritaire_remplacable(self):
        from staff.display import BookingRow

        row = BookingRow.__new__(BookingRow)
        object.__setattr__(row, "status_label", "À venir")
        object.__setattr__(row, "priority_reason", "élèves qui préparent un examen")
        object.__setattr__(row, "priority_answer_label", "Non")
        object.__setattr__(row, "replaceable_until", far(1, 10) + dt.timedelta(days=1))
        details = row.case_details
        self.assertTrue(details.startswith("statut\u00a0: à venir, créneau prioritaire, réponse\u00a0: non, "), details)
        self.assertIn("remplaçable jusqu'au", details)
