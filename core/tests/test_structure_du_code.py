"""Organisation du code : une seule copie des outils partagés, pas de dépendance cachée entre fichiers.

- qualite-code-performance#8 : l'outil d'accessibilité des formulaires (AccessibleFormMixin) était recopié trois
  fois (administration/forms_admin.py, forms_availability.py, reports/forms.py) et les copies divergeaient.
- qualite-code-performance#9 : administration/views_admin.py (1 900 lignes, six sujets) servait aussi de boîte à
  outils aux autres fichiers de vues ; core/services/confirmation.py importait des fonctions privées de booking.py à
  l'intérieur de ses fonctions, pour contourner une boucle d'imports.
Les anciens chemins d'import restent valables : c'est vérifié ici aussi.
"""

import ast
import importlib
import pathlib

from django import forms
from django.conf import settings
from django.template.loader import render_to_string
from django.test import SimpleTestCase

ROOT = pathlib.Path(settings.BASE_DIR)
SKIPPED_DIRS = {".venv", "e2e", "loadtest", "tests", "migrations", "node_modules", "var", "dist", "docs"}


def python_files():
    for path in ROOT.rglob("*.py"):
        parts = set(path.relative_to(ROOT).parts)
        if parts & SKIPPED_DIRS or path.name.startswith("test"):
            continue
        yield path


def top_level_names(module):
    tree = ast.parse(pathlib.Path(module.__file__).read_text(encoding="utf-8"))
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [target.id for target in node.targets if isinstance(target, ast.Name)]
    return names


class AccessibleFormMixinTests(SimpleTestCase):
    def test_une_seule_copie(self):
        definitions = []
        for path in python_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == "_link_fields":
                    definitions.append(str(path.relative_to(ROOT)))
        self.assertEqual(definitions, ["core/forms.py"])

    def test_anciens_chemins_d_import(self):
        from accounts import forms as account_forms
        from administration import forms_admin, forms_availability, forms_rgpd, views_blocklist
        from core.forms import AccessibleFormMixin
        from reports import forms as report_forms

        for module in (forms_admin, forms_availability, forms_rgpd, views_blocklist):
            self.assertIs(module.AccessibleFormMixin, AccessibleFormMixin, module.__name__)
        self.assertTrue(issubclass(report_forms.AccessibleFormMixin, AccessibleFormMixin))
        self.assertTrue(issubclass(account_forms.AccessibleForm, AccessibleFormMixin))
        self.assertTrue(issubclass(account_forms.LoginForm, account_forms.AccessibleForm))

    def form_class(self, mixin):
        class Form(mixin, forms.Form):
            day = forms.ChoiceField(label="Jour", choices=[("1", "Lundi"), ("2", "Mardi")], help_text="Un jour.")
            kind = forms.ChoiceField(
                label="Type", choices=[("a", "Ouverture"), ("b", "Fermeture")], widget=forms.RadioSelect,
                help_text="Choisissez.",
            )

            def clean(self):
                raise forms.ValidationError("Erreur générale de l'essai.")

        return Form

    def test_erreurs_generales_une_fois_dans_chaque_presentation(self):
        from administration.forms_availability import AccessibleFormMixin as AvailabilityMixin
        from reports.forms import AccessibleFormMixin as ReportsMixin

        admin_form = self.form_class(AvailabilityMixin)({"day": "9"})
        self.assertFalse(admin_form.is_valid())
        # Administration : erreurs de champ dans error_list, erreurs générales à part (general_errors).
        self.assertEqual([entry[0] for entry in admin_form.error_list()], ["id_day", "id_kind"])
        self.assertEqual(admin_form.general_errors(), ["Erreur générale de l'essai."])
        # Rapports : les erreurs générales sont dans error_list, une seule fois.
        report_form = self.form_class(ReportsMixin)({"day": "9"})
        self.assertFalse(report_form.is_valid())
        messages = [entry[2] for entry in report_form.error_list()]
        self.assertEqual(messages.count("Erreur générale de l'essai."), 1)

    def test_groupe_de_boutons_radio_relie_par_son_fieldset(self):
        from administration.forms_availability import AccessibleFormMixin as AvailabilityMixin

        form = self.form_class(AvailabilityMixin)({"day": "1"})
        form.is_valid()
        self.assertEqual(form.fields["day"].widget.attrs["aria-describedby"], "aide-day")
        self.assertNotIn("aria-describedby", form.fields["kind"].widget.attrs)
        html = render_to_string("administration/availability_field.html", {"field": form["kind"]})
        self.assertIn('<fieldset class="field choice-group"', html)
        self.assertIn('aria-describedby="aide-kind erreur-kind"', html)
        self.assertIn("<legend>Type</legend>", html)


class AdministrationViewsTests(SimpleTestCase):
    SUBJECT_MODULES = (
        "common",
        "views_accounts",
        "views_teachers",
        "views_lists",
        "views_settings",
        "views_mail",
        "views_journal",
    )

    def test_tous_les_noms_restent_importables_depuis_views_admin(self):
        from administration import views_admin

        for name in self.SUBJECT_MODULES:
            module = importlib.import_module(f"administration.{name}")
            for attribute in top_level_names(module):
                self.assertIs(getattr(views_admin, attribute), getattr(module, attribute), f"{name}.{attribute}")
        # Modules atteints par les tests et d'anciens appelants à travers views_admin.
        for attribute in ("security", "account_services", "recent_proof"):
            self.assertTrue(hasattr(views_admin, attribute), attribute)

    def test_les_autres_fichiers_ne_dependent_plus_de_views_admin(self):
        for name in ("views_blocklist", "views_rgpd", "views_oidc", "privacy", *self.SUBJECT_MODULES):
            tree = ast.parse((ROOT / "administration" / f"{name}.py").read_text(encoding="utf-8"))
            imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
            self.assertNotIn("administration.views_admin", imported, name)

    def test_fichiers_par_sujet(self):
        for name in ("views_admin", *self.SUBJECT_MODULES):
            lines = (ROOT / "administration" / f"{name}.py").read_text(encoding="utf-8").count("\n")
            self.assertLess(lines, 1000, name)

    def test_chaque_adresse_mene_a_la_meme_vue(self):
        from django.urls import resolve, reverse

        from administration import views_accounts, views_journal, views_mail

        resolved = {
            "administration:users": views_accounts.users,
            "administration:mail": views_mail.mail_queue,
            "administration:security": views_journal.security_log,
        }
        for name, view in resolved.items():
            self.assertIs(resolve(reverse(name)).func, view, name)


class BookingCommonTests(SimpleTestCase):
    def test_confirmation_n_importe_plus_de_fonction_privee_de_booking(self):
        tree = ast.parse((ROOT / "core" / "services" / "confirmation.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "core.services.booking":
                self.fail(f"import de core.services.booking ligne {node.lineno}")

    def test_anciens_noms_de_booking(self):
        from core.services import booking, booking_common

        self.assertIs(booking.Actor, booking_common.Actor)
        self.assertIs(booking.BookingError, booking_common.BookingError)
        self.assertIs(booking.record_event, booking_common.record_event)
        self.assertIs(booking._lock, booking_common.lock_booking)
        self.assertIs(booking._family_email, booking_common.queue_family_email)
        self.assertTrue(issubclass(booking.SlotUnavailable, booking_common.BookingError))


class DeadCodeTests(SimpleTestCase):
    """qualite-code-performance#11 : fonctions qu'aucune page ni aucun code n'utilisait."""

    def test_code_mort_retire(self):
        from core import timeutils
        from public.templatetags import public_extras

        self.assertFalse(hasattr(timeutils, "minutes_of_day"))
        self.assertNotIn("teacher_style", public_extras.register.filters)
        self.assertIn("tel_href", public_extras.register.filters)

    def test_code_mort_de_l_audit_retire(self):
        """COD-09 (audit du 21/12/2026) : fonctions qui ne servaient qu'aux tests et paramètre jamais lu."""
        import inspect

        from accounts import directory, oidc
        from core.services import series

        self.assertFalse(hasattr(directory, "is_plaintext"))
        self.assertFalse(hasattr(oidc, "is_entra"))
        self.assertNotIn("occurrence_end", inspect.signature(series.series_moment).parameters)


class CoreDependencyTests(SimpleTestCase):
    """Règle de dépendance du guide (docs/reprise-developpeur.md, « Carte des modules ») : core n'importe aucun autre
    module de l'application, même à l'intérieur d'une fonction. Audit du 21/12/2026 (COD-03) :
    core.services.family_requests importait notifications.services (erasure_queryset, désormais dans
    core.services.erasure)."""

    APPS = ("accounts", "administration", "notifications", "personal", "public", "reports", "staff")

    def test_core_n_importe_aucun_autre_module(self):
        found = []
        for path in python_files():
            if path.relative_to(ROOT).parts[0] != "core":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                found += [f"{path.relative_to(ROOT)}:{node.lineno} {name}" for name in names
                          if name.split(".")[0] in self.APPS]
        self.assertEqual(found, [])

    def test_ancien_chemin_d_erasure_queryset(self):
        from core.services.erasure import erasure_queryset
        from notifications import services

        self.assertIs(services.erasure_queryset, erasure_queryset)


class ComplexiteTests(SimpleTestCase):
    """COD-05 (audit du 21/12/2026) : la règle de complexité C901 de ruff empêche l'aggravation (seuil 25)."""

    def test_regle_c901_et_seuil(self):
        import tomllib

        lint = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["ruff"]["lint"]
        self.assertIn("C901", lint["select"])
        self.assertEqual(lint["mccabe"]["max-complexity"], 25)
