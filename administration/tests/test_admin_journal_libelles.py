"""Journal de sécurité : chaque événement et chaque détail s'affiche en français (audit ux-agents#2).

Avant : `event_label` rendait le code brut d'un événement sans libellé. L'administrateur lisait « export_all »,
« staff_action_refused », « availability_refused »… dans la colonne Événement et dans le menu du filtre, et
« action : bulk_cancel » dans le détail, alors que la page « Export complet » promet que le téléchargement est tracé.

Ces tests relèvent dans le code (analyse `ast`) tous les types d'événements et toutes les clés de détail passés aux
fonctions du journal : un nouvel événement sans libellé fait échouer la suite.
"""

import ast
import html
import pathlib
import re

from django.conf import settings
from django.test import SimpleTestCase

from administration import views_admin
from administration.tests.admin_helpers import AdminTestCase, url
from core import security
from core.services.links_reissue import ReissueReport
from notifications.services import PurgeReport

NBSP = chr(0xA0)
ROOT = pathlib.Path(settings.BASE_DIR)
SKIPPED_DIRS = {".venv", "e2e", "loadtest", "tests", "migrations", "node_modules", "var", "dist", "docs"}

# Fonctions qui écrivent dans le journal : core.security.log_event et ses enveloppes des modules.
LOG_FUNCTIONS = {
    "log_event",  # core.security
    "log",  # administration.views_admin, administration.views_availability
    "log_about",  # administration.views_admin
    "log_action",  # staff.common
    "log_throttled",  # public.protection
    "_log_alert",  # accounts.views_oidc
    "_log_ldap_alert",  # accounts.views
}

# Types choisis par une expression (variable, condition) : l'analyse ne les voit pas comme des chaînes passées
# directement. Ajoutez ici tout nouveau type construit de cette façon.
DYNAMIC_KINDS = {
    "availability_weekly_added",  # administration/views_availability.py (ajout ou modification d'un horaire)
    "availability_weekly_updated",
    "mfa_replay",  # accounts/views.py, accounts/views_security.py
    "mfa_failed",
    "admin_oidc_relinked",  # accounts/services.py (switch_auth_source)
    "admin_ldap_relinked",
    "admin_auth_source_changed",
    "oidc_unavailable",  # accounts/views_oidc.py (_REFUSALS)
    "oidc_config_error",
    "oidc_token_invalid",
}

# Détails passés par un dictionnaire (**detail) : leurs clés ne sont pas des arguments nommés visibles par l'analyse.
DYNAMIC_DETAIL_KEYS = set(PurgeReport().counters()) | set(ReissueReport().counters()) | {
    "skipped_existing",  # import de domaines (administration/views_blocklist.py)
    "skipped_public",
    "skipped_invalid",
    "cancelled_future",  # effacement à la demande (notifications/services.py)
    "request_number",
    "notified",
    "teachers_notified",
    "unblocked",
    "search_by",
    "notification_domain",  # staff/views.py
    "fingerprint",
    # Créneaux prioritaires : ouverture (administration/views_availability.py, opening_snapshot) et réservation en
    # ligne (public/views.py).
    "priority",
    "priority_reason",
    "replace_hours",
    "replaced",
    "claim",
}


def python_files():
    for path in ROOT.rglob("*.py"):
        parts = set(path.relative_to(ROOT).parts)
        if parts & SKIPPED_DIRS or path.name.startswith("test"):
            continue
        yield path


def log_calls():
    """Tous les appels aux fonctions du journal dans le code de l'application (hors tests)."""
    for path in python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in LOG_FUNCTIONS:
                yield path, node


def literal_kinds():
    kinds = set()
    for _path, node in log_calls():
        strings = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        if strings:
            kinds.add(strings[0])
    return kinds


def literal_detail_keys():
    keys = set()
    for _path, node in log_calls():
        keys.update(keyword.arg for keyword in node.keywords if keyword.arg not in (None, "user", "request"))
    return keys


def literal_action_values():
    """Valeurs écrites en toutes lettres pour le détail « action » (« bulk_cancel », « agenda_actions »…)."""
    values = set()
    for _path, node in log_calls():
        for keyword in node.keywords:
            if keyword.arg == "action" and isinstance(keyword.value, ast.Constant) and isinstance(
                keyword.value.value, str
            ):
                values.add(keyword.value.value)
    return values


class LabelCoverageTests(SimpleTestCase):
    def test_chaque_action_refusee_a_un_libelle(self):
        """« Action : agenda_actions » s'affichait tel quel : chaque action notée a son libellé en français."""
        values = literal_action_values()
        self.assertIn("agenda_actions", values)  # garde-fou : l'analyse trouve bien ces valeurs
        self.assertIn("bulk_cancel", values)
        missing = sorted(values - set(views_admin.DETAIL_VALUE_LABELS["action"]))
        self.assertEqual(missing, [], "Actions sans libellé dans DETAIL_VALUE_LABELS['action']")
        for value, label in views_admin.DETAIL_VALUE_LABELS["action"].items():
            with self.subTest(value=value):
                self.assertNotIn("_", label)


    def test_l_analyse_trouve_bien_les_appels(self):
        kinds = literal_kinds()
        # Garde-fou : si l'analyse ne trouvait plus rien, les tests suivants passeraient sans rien prouver.
        for kind in ("export_all", "staff_action_refused", "availability_refused", "login_success"):
            self.assertIn(kind, kinds)
        self.assertGreater(len(kinds), 100)

    def test_chaque_type_d_evenement_a_un_libelle(self):
        missing = sorted((literal_kinds() | DYNAMIC_KINDS) - set(views_admin.EVENT_LABELS))
        self.assertEqual(missing, [], "Événements sans libellé dans EVENT_LABELS (administration/views_admin.py)")

    def test_chaque_cle_de_detail_a_un_libelle(self):
        known = set(views_admin.DETAIL_LABELS) | {"by", "changes", "source"}  # traitées à part par detail_lines
        for labels in views_admin.EVENT_DETAIL_LABELS.values():
            known |= set(labels)
        missing = sorted((literal_detail_keys() | DYNAMIC_DETAIL_KEYS) - known)
        self.assertEqual(missing, [], "Détails sans libellé dans DETAIL_LABELS (administration/views_admin.py)")

    def test_libelles_sans_code_informatique(self):
        for kind, label in views_admin.EVENT_LABELS.items():
            with self.subTest(kind=kind):
                self.assertNotIn("_", label)
                self.assertNotEqual(label, kind)
        for key, label in views_admin.DETAIL_LABELS.items():
            with self.subTest(key=key):
                self.assertNotIn("_", label)

    def test_types_de_moins_de_40_caracteres(self):
        # core.security.log_event coupe le type à 40 caractères : au-delà, le libellé ne serait plus trouvé.
        for kind in views_admin.EVENT_LABELS:
            self.assertLessEqual(len(kind), 40, kind)


class SecurityPageTests(AdminTestCase):
    def security_page(self, **params):
        """Texte de la page, sans les valeurs techniques des options du filtre (jamais affichées)."""
        response = self.client.get(url("security"), params)
        self.assertEqual(response.status_code, 200)
        return re.sub(r' value="[^"]*"', "", html.unescape(response.content.decode()))

    def test_export_complet_lisible(self):
        security.log_event("export_all", None, user=self.admin, format="json")
        security.log_event("export_all", None, format="csv", via="export_data")
        page = self.security_page()
        self.assertIn("Export complet des données téléchargé", page)
        self.assertIn(f"Format{NBSP}: JSON", page)
        self.assertIn(f"Format{NBSP}: CSV (tableur)", page)
        self.assertIn(f"Depuis{NBSP}: commande lancée sur le serveur", page)
        self.assertNotIn(">export_all<", page)
        self.assertNotIn("export_data", page)

    def test_action_refusee_lisible(self):
        security.log_event("staff_action_refused", None, user=self.agent, action="bulk_cancel")
        security.log_event("staff_action_refused", None, user=self.agent, action="agenda_actions", teacher=3)
        security.log_event("availability_refused", None, user=self.agent, path="/gestion/administration/disponibilites")
        security.log_event("reports_access_denied", None, user=self.agent, path="/gestion/rapports/")
        page = self.security_page()
        self.assertIn("Action refusée à un agent (droits insuffisants)", page)
        self.assertIn(f"Action{NBSP}: annulation en masse", page)
        self.assertIn(f"Action{NBSP}: actions sur l'agenda d'un professeur qu'il ne gère pas", page)
        self.assertIn("Accès refusé aux disponibilités", page)
        self.assertIn("Accès refusé aux rapports", page)
        for code in ("staff_action_refused", "bulk_cancel", "agenda_actions", "availability_refused",
                     "reports_access_denied"):
            with self.subTest(code=code):
                self.assertNotIn(code, page)

    def test_menu_du_filtre_sans_code(self):
        for kind in ("export_all", "staff_action_refused", "purge_data", "email_failed", "report_saved"):
            security.log_event(kind, None)
        response = self.client.get(url("security"))
        page = html.unescape(response.content.decode())
        start = page.index('name="kind"')
        menu = page[start : page.index("</select>", start)]
        for code in ("export_all", "staff_action_refused", "purge_data", "email_failed", "report_saved"):
            with self.subTest(code=code):
                self.assertIn(f'value="{code}"', menu)  # la valeur technique reste celle du formulaire…
                self.assertNotIn(f">{code}<", menu)  # … mais jamais le texte affiché
        self.assertIn("Purge automatique des anciennes données", menu)
        self.assertIn("E-mail en échec (abandonné après plusieurs essais)", menu)

    def test_valeurs_de_detail_traduites(self):
        security.log_event("login_failed", None, user=self.agent, reason="bad_password", email_fp="abcd1234")
        security.log_event("rate_limited", None, scope="login")
        security.log_event("staff_booking_attendance", None, user=self.agent, booking=12, status="absent")
        security.log_event("email_failed", None, email_id=3, mail_kind="family_reminder", attempts=5)
        security.log_event("admin_teacher_reordered", None, user=self.admin, teacher=1, direction="up")
        security.log_event("privacy_mfa_failed", None, user=self.admin, reason="invalid", context="export_all")
        page = self.security_page()
        for text in (
            f"Raison{NBSP}: mot de passe incorrect",
            f"Zone{NBSP}: connexion",
            f"Présence{NBSP}: Absent",
            f"Type d'e-mail{NBSP}: Rappel à la famille",
            f"Sens{NBSP}: vers le haut",
            f"Raison{NBSP}: code incorrect ou déjà utilisé",
            f"Page{NBSP}: export complet des données",
            f"Tentatives{NBSP}: 5",
        ):
            with self.subTest(text=text):
                self.assertIn(text, page)
        for code in ("bad_password", "family_reminder", "email_fp", "attempts"):
            with self.subTest(code=code):
                self.assertNotIn(code, page)

    def test_valeur_inconnue_affichee_telle_quelle(self):
        # Une valeur sans traduction (nom d'un professeur, domaine…) reste affichée : rien ne disparaît du journal.
        security.log_event("staff_action_refused", None, user=self.agent, action="nouvelle-action")
        self.assertIn(f"Action{NBSP}: nouvelle-action", self.security_page())

    def test_purge_lisible(self):
        security.log_event("purge_data", None, **PurgeReport(bookings=2, security_events=7).counters())
        page = self.security_page()
        self.assertIn("Purge automatique des anciennes données", page)
        self.assertIn(f"Rendez-vous anonymisés{NBSP}: 2", page)
        self.assertIn(f"Entrées du journal de sécurité supprimées{NBSP}: 7", page)
        self.assertNotIn("security_events", page)


class NomsRetenusDuJournalTests(AdminTestCase):
    """Le journal nomme les choses comme les écrans : le champ de la page Intégration, et des créneaux prioritaires
    (nom 1) ou ponctuels (nom 2) selon leur type."""

    def security_page(self):
        response = self.client.get(url("security"))
        self.assertEqual(response.status_code, 200)
        return html.unescape(response.content.decode())

    def test_sites_autorises_meme_libelle_que_la_page_integration(self):
        from administration.forms_admin import SiteSettingsForm
        from administration.views_journal import FIELD_LABELS

        form_label = str(SiteSettingsForm(subject="integration").fields["embed_allowed_origins"].label)
        self.assertTrue(form_label.startswith(FIELD_LABELS["embed_allowed_origins"]), form_label)
        response = self.client.post(url("embed"), {"embed_allowed_origins": "https://www.montlucon.example"})
        self.assertEqual(response.status_code, 302)
        page = self.security_page()
        self.assertIn(f"Sites autorisés à afficher la réservation{NBSP}: aucun → https://www.montlucon.example", page)
        self.assertNotIn("Sites autorisés à intégrer", page)

    def test_numero_des_creneaux_selon_leur_type(self):
        log = security.log_event
        log("availability_open_added", None, user=self.admin, teacher=1, opening=2, priority=True)
        log("availability_open_added", None, user=self.admin, teacher=1, opening=3, priority=False)
        log("availability_open_updated", None, user=self.admin, teacher=1, opening=4, after={"priority": True})
        log("availability_open_deleted", None, user=self.admin, teacher=1, opening=5)
        page = self.security_page()
        self.assertIn(f"Créneaux prioritaires n°{NBSP}: 2", page)
        self.assertIn(f"Créneaux ponctuels n°{NBSP}: 3", page)
        self.assertIn(f"Créneaux prioritaires n°{NBSP}: 4", page)
        self.assertIn(f"Créneaux n°{NBSP}: 5", page)  # détail qui ne dit pas le type : rien de faux n'est écrit
        self.assertNotIn(f"Créneaux ponctuels n°{NBSP}: 2", page)

    def test_champ_active_selon_l_evenement(self):
        # « active » dans les changements d'une fiche : « Proposé dans le formulaire » pour un instrument ou une
        # classe ; « Réservation ouverte » reste celui d'un professeur (entrées écrites avant que sa fiche ne l'ait
        # plus, et bouton « Retirer de la réservation »).
        from administration.views_journal import detail_lines

        changes = {"changes": {"active": {"old": True, "new": False}}}
        self.assertEqual(
            detail_lines(changes, {}, kind="admin_list_item_updated"), [f"Proposé dans le formulaire{NBSP}: oui → non"]
        )
        self.assertEqual(
            detail_lines(changes, {}, kind="admin_teacher_updated"), [f"Réservation ouverte{NBSP}: oui → non"]
        )
        self.assertEqual(
            detail_lines({"active": False}, {}, kind="admin_teacher_activation"), [f"Réservation ouverte{NBSP}: non"]
        )
