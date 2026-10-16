"""Confinement de la connexion par l'annuaire (LDAP / Active Directory) : analyse statique du code.

Référence : docs/cadrage/05-connexion-annuaire.md, décisions D1, D9 et D22, sections 3.2 (pièges de ldap3),
7.3 (fabrique de connexion) et 15.1 (ligne « Confinement »).

Le code de l'application (tous les fichiers .py du dépôt, hors dossiers de tests, environnement virtuel et
archives) est lu avec le module `ast` : seuls les vrais nœuds de code comptent. Les commentaires et le texte des
docstrings sont donc ignorés (la v1 cherchait par expressions régulières et se trompait sur `complete_login(` ou
`client.login(`). Règles vérifiées :
- seul accounts/directory.py importe ldap3 et pyasn1, et seulement à l'intérieur de ses fonctions (import
  paresseux : fonction désactivée = bibliothèque jamais chargée) ;
- seul le module accounts parle à accounts.directory (l'administration passe par accounts.services) ;
- `django.contrib.auth.login` n'est utilisé qu'à un endroit : l'appel de `complete_login` ;
- aucun réglage dangereux de la bibliothèque : CERT_NONE, auto_bind autre que False, valid_names, version=,
  journal interne de ldap3 (set_library_log_*), repr d'une connexion (elle contient le mot de passe, piège P8) ;
- aucun MOCK_SYNC, même dans les tests (D22).
Les deux derniers tests vérifient l'analyse elle-même, sur de petits exemples.
"""

import ast
import os
from pathlib import Path

from django.test import SimpleTestCase

REPO_DIR = Path(__file__).resolve().parents[2]
DIRECTORY_MODULE = "accounts/directory.py"
AUTHENTICATION_MODULE = "accounts/authentication.py"

# Dossiers jamais lus : environnement virtuel et dossiers cachés (les noms commençant par « . »), fichiers
# générés, archives de livraison, dépendances de l'outil e2e. « tests » : les tests ont le droit d'importer
# ldap3 (exceptions et pièges de la bibliothèque) ; ils ne sont lus que pour la règle MOCK_SYNC.
GENERATED_DIRECTORIES = {"__pycache__", "node_modules", "dist", "var", "static_collected"}
TEST_DIRECTORIES = {"tests"}

LDAP_LIBRARIES = ("ldap3", "pyasn1")
LOGIN_FUNCTIONS = ("django.contrib.auth.login", "django.contrib.auth.alogin")
# Noms qui n'ont rien à faire dans le code : vérification du certificat désactivée (P2), liaison automatique,
# c'est-à-dire en clair (P7), contrôle de nom d'hôte désactivé (P9), stratégies factices de ldap3 (D22).
FORBIDDEN_NAMES = (
    "CERT_NONE",
    "CERT_OPTIONAL",
    "valid_names",
    "AUTO_BIND_DEFAULT",
    "AUTO_BIND_NO_TLS",
    "AUTO_BIND_TLS_BEFORE_BIND",
    "AUTO_BIND_TLS_AFTER_BIND",
    "MOCK_SYNC",
    "MOCK_ASYNC",
)
# Journal interne de ldap3 : il écrit les échanges, mots de passe compris (P18).
FORBIDDEN_PREFIX = "set_library_log"


# ---------------------------------------------------------------------------
# Lecture des fichiers et analyse
# ---------------------------------------------------------------------------


def python_files(include_tests=False):
    """Chemins (relatifs au dépôt, séparateur « / ») des fichiers Python lus par l'analyse."""
    skipped = GENERATED_DIRECTORIES if include_tests else GENERATED_DIRECTORIES | TEST_DIRECTORIES
    found = []
    for folder, subfolders, names in os.walk(REPO_DIR):
        subfolders[:] = sorted(name for name in subfolders if name not in skipped and not name.startswith("."))
        for name in sorted(names):
            if not name.endswith(".py"):
                continue
            if name.startswith("test_") and not include_tests:
                continue
            found.append((Path(folder) / name).relative_to(REPO_DIR).as_posix())
    return found


def docstring_nodes(tree):
    """Nœuds qui portent une docstring (module, classe, fonction) : leur texte n'est pas du code."""
    nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if isinstance(first.value.value, str):
                    nodes.add(id(first.value))
    return nodes


class CodeScan(ast.NodeVisitor):
    """Ce que contient un fichier, lu dans son arbre syntaxique (jamais dans son texte brut).

    Les noms importés sont suivis : après `from django.contrib.auth import login as connecter`, un appel
    `connecter(...)` est bien reconnu comme `django.contrib.auth.login(...)`.
    """

    def __init__(self, source):
        self.imports = []  # (ligne, module importé, fonction englobante ou "")
        self.calls = []  # (ligne, nom complet de la fonction appelée, {paramètre nommé: nœud de la valeur})
        self.login_uses = []  # (ligne, fonction englobante, appel direct ?) : usages de login() de Django
        self.identifiers = []  # (ligne, nom) : variables, attributs et noms importés
        self.attribute_assignments = []  # (ligne, attribut, nœud de la valeur) : « objet.attribut = valeur »
        self.strings = []  # (ligne, texte) des chaînes, docstrings exclues
        self.repr_uses = []  # (ligne, expression) : repr(...) et conversions !r des f-strings
        self.aliases = {}  # nom local -> nom complet
        self._scope = []
        self._called = set()
        tree = ast.parse(source)
        self._docstrings = docstring_nodes(tree)
        for node in ast.walk(tree):  # premier passage : les noms importés, où qu'ils soient
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self.aliases[alias.asname] = alias.name
                    else:
                        first = alias.name.split(".")[0]
                        self.aliases[first] = first
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    self.aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        self.visit(tree)

    def full_name(self, node):
        """« django.contrib.auth.login » pour `login`, `auth.login` ou `django.contrib.auth.login` ; sinon None."""
        if isinstance(node, ast.Name):
            return self.aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            base = self.full_name(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    def _function(self):
        return ".".join(self._scope)

    # --- Portée (fonction englobante) ------------------------------------------------

    def _visit_scope(self, node):
        self._scope.append(node.name)
        self.generic_visit(node)
        self._scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _visit_scope

    # --- Imports -------------------------------------------------------------------------

    def visit_Import(self, node):
        for alias in node.names:
            self.imports.append((node.lineno, alias.name, self._function()))
            self.identifiers.append((node.lineno, alias.asname or alias.name))

    def visit_ImportFrom(self, node):
        module = "." * node.level + (node.module or "")
        self.imports.append((node.lineno, module, self._function()))
        for alias in node.names:
            self.imports.append((node.lineno, f"{module}.{alias.name}", self._function()))
            self.identifiers.append((node.lineno, alias.name))

    # --- Appels, noms, chaînes ---------------------------------------------------------

    def visit_Call(self, node):
        name = self.full_name(node.func)
        self.calls.append((node.lineno, name, {kw.arg: kw.value for kw in node.keywords if kw.arg}))
        first = node.args[0] if node.args else None
        if name in ("importlib.import_module", "__import__") and isinstance(first, ast.Constant):
            self.imports.append((node.lineno, str(first.value), self._function()))  # import dynamique
        if name == "repr":
            self.repr_uses.append((node.lineno, ast.unparse(first) if first is not None else ""))
        self._called.add(id(node.func))
        self.generic_visit(node)

    def _note_login(self, node):
        if self.full_name(node) in LOGIN_FUNCTIONS:
            self.login_uses.append((node.lineno, self._function(), id(node) in self._called))

    def visit_Name(self, node):
        self.identifiers.append((node.lineno, node.id))
        if isinstance(node.ctx, ast.Load):
            self._note_login(node)

    def visit_Attribute(self, node):
        self.identifiers.append((node.lineno, node.attr))
        if isinstance(node.ctx, ast.Load):
            self._note_login(node)
        self.generic_visit(node)

    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Attribute):
                self.attribute_assignments.append((node.lineno, target.attr, node.value))
        self.generic_visit(node)

    def visit_FormattedValue(self, node):
        if node.conversion == ord("r"):
            self.repr_uses.append((node.lineno, ast.unparse(node.value)))
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and id(node) not in self._docstrings:
            self.strings.append((node.lineno, node.value))


_scans = {}


def scan(relative):
    """Analyse d'un fichier du dépôt (gardée en mémoire : chaque fichier n'est lu qu'une fois)."""
    if relative not in _scans:
        _scans[relative] = CodeScan((REPO_DIR / relative).read_text(encoding="utf-8"))
    return _scans[relative]


def is_library(module, libraries=LDAP_LIBRARIES):
    return any(module == library or module.startswith(library + ".") for library in libraries)


def is_false(node):
    return isinstance(node, ast.Constant) and node.value is False


def dangerous_settings(code):
    """Réglages dangereux de la bibliothèque trouvés dans un fichier : liste de (ligne, explication)."""
    problems = []
    for line, name in code.identifiers:
        if name in FORBIDDEN_NAMES or name.startswith(FORBIDDEN_PREFIX):
            problems.append((line, f"nom interdit {name}"))
    for line, function, keywords in code.calls:
        if "valid_names" in keywords:
            problems.append((line, f"valid_names= dans {function}()"))
        for name in ("auto_bind", "auto_referrals"):
            if name in keywords and not is_false(keywords[name]):
                problems.append((line, f"{name}= autre que False dans {function}()"))
        if "check_hostname" in keywords and is_false(keywords["check_hostname"]):
            problems.append((line, f"check_hostname=False dans {function}()"))
        if function and function.split(".")[-1] in ("Tls", "Server", "Connection") and "version" in keywords:
            problems.append((line, f"version= dans {function}()"))
    for line, attribute, value in code.attribute_assignments:
        if attribute == "check_hostname" and is_false(value):
            problems.append((line, "check_hostname = False"))
    for line, expression in code.repr_uses:
        if "conn" in expression.lower():
            problems.append((line, f"repr d'une connexion ({expression})"))
    return problems


# ---------------------------------------------------------------------------
# Règles
# ---------------------------------------------------------------------------


class FilesListTests(SimpleTestCase):
    """L'analyse lit bien tout le code de l'application, et lui seul (sinon les autres tests ne prouveraient rien)."""

    def test_le_code_de_l_application_est_lu(self):
        files = python_files()
        for expected in (
            DIRECTORY_MODULE,
            AUTHENTICATION_MODULE,
            "accounts/views.py",
            "accounts/services.py",
            "administration/views_admin.py",
            "administration/forms_admin.py",
            "core/views.py",
            "resco/settings.py",
            "manage.py",
        ):
            self.assertIn(expected, files)
        self.assertGreater(len(files), 50)

    def test_ni_tests_ni_environnement_virtuel(self):
        for relative in python_files():
            with self.subTest(fichier=relative):
                parts = relative.split("/")
                self.assertNotIn("tests", parts)
                self.assertFalse(any(part.startswith(".") for part in parts), relative)
                self.assertFalse(parts[-1].startswith("test_"))


class LibraryConfinementTests(SimpleTestCase):
    def test_seul_le_module_annuaire_importe_ldap3_et_pyasn1(self):
        for relative in python_files():
            for line, module, _function in scan(relative).imports:
                if is_library(module):
                    with self.subTest(fichier=relative, ligne=line):
                        self.assertEqual(relative, DIRECTORY_MODULE, f"import de {module}")
        # Contrôle de l'analyse : les imports du module annuaire sont bien vus.
        self.assertTrue(any(is_library(module) for _line, module, _function in scan(DIRECTORY_MODULE).imports))

    def test_import_paresseux_dans_le_module_annuaire(self):
        """Jamais au chargement du module (pas même dans un `if` ou un `try` de premier niveau) : seulement dans une
        fonction, au moment d'un échange avec l'annuaire."""
        for line, module, function in scan(DIRECTORY_MODULE).imports:
            if is_library(module):
                with self.subTest(ligne=line, module=module):
                    self.assertNotEqual(function, "", "import au chargement du module")

    def test_seul_le_module_accounts_parle_au_module_annuaire(self):
        """L'administration et les autres modules passent par accounts.services (section 7)."""
        importers = set()
        for relative in python_files():
            for _line, module, _function in scan(relative).imports:
                if is_library(module, ("accounts.directory",)):
                    importers.add(relative)
        self.assertIn("accounts/services.py", importers)  # contrôle de l'analyse
        for relative in sorted(importers):
            with self.subTest(fichier=relative):
                self.assertTrue(relative.startswith("accounts/"), relative)


class DjangoLoginTests(SimpleTestCase):
    def test_login_de_django_appele_seulement_dans_complete_login(self):
        """`complete_login` reste l'unique appelant de `login()` (section 4.2) : la page de l'annuaire, comme la
        page locale, ne connecte personne sans double authentification validée."""
        uses = []
        for relative in python_files():
            uses += [(relative, function, called) for _line, function, called in scan(relative).login_uses]
        self.assertEqual(uses, [(AUTHENTICATION_MODULE, "complete_login", True)])

    def test_aucun_autre_nom_pour_login(self):
        """Le nom `login` de Django n'est importé que par accounts/authentication.py."""
        for relative in python_files():
            for line, module, _function in scan(relative).imports:
                if module in LOGIN_FUNCTIONS:
                    with self.subTest(fichier=relative, ligne=line):
                        self.assertEqual(relative, AUTHENTICATION_MODULE)


class DangerousSettingsTests(SimpleTestCase):
    def test_aucun_reglage_dangereux_dans_le_code(self):
        """CERT_NONE, liaison automatique, valid_names, version=, journal interne de ldap3, repr d'une connexion."""
        for relative in python_files():
            with self.subTest(fichier=relative):
                self.assertEqual(dangerous_settings(scan(relative)), [])

    def test_fabrique_de_connexion_explicite(self):
        """Dans accounts/directory.py, les valeurs par défaut dangereuses de ldap3 sont toujours remplacées
        explicitement : Tls vérifie le certificat (CERT_NONE par défaut, P2), Connection ne se lie jamais seule et ne
        suit aucune référence (P3, P7). Aucun paramètre `version` nulle part dans ce module (P9)."""
        code = scan(DIRECTORY_MODULE)
        found = {"Tls": 0, "Server": 0, "Connection": 0}
        for line, function, keywords in code.calls:
            short = (function or "").split(".")[-1]
            with self.subTest(ligne=line, appel=function):
                self.assertNotIn("version", keywords)
                if short not in found:
                    continue
                found[short] += 1
                if short == "Tls":
                    self.assertEqual(code.full_name(keywords.get("validate")), "ssl.CERT_REQUIRED")
                if short == "Connection":
                    self.assertTrue(is_false(keywords.get("auto_bind")), "auto_bind=False obligatoire")
                    self.assertTrue(is_false(keywords.get("auto_referrals")), "auto_referrals=False obligatoire")
        self.assertEqual(found, {"Tls": 1, "Server": 1, "Connection": 1})  # une seule fabrique (section 7.3)

    def test_aucun_repr_dans_le_module_annuaire(self):
        """Le module manipule des connexions dont repr() contient le mot de passe (P8) : ni repr(), ni !r, ni %r."""
        code = scan(DIRECTORY_MODULE)
        self.assertEqual(code.repr_uses, [])
        for line, text in code.strings:
            with self.subTest(ligne=line):
                self.assertNotIn("%r", text)
                self.assertNotIn("!r}", text)

    def test_aucun_mock_sync_meme_dans_les_tests(self):
        """D22 : MOCK_SYNC compare les mots de passe sans tenir compte de la casse : un test réussirait à tort."""
        for relative in python_files(include_tests=True):
            for line, name in scan(relative).identifiers:
                with self.subTest(fichier=relative, ligne=line):
                    self.assertNotIn(name, ("MOCK_SYNC", "MOCK_ASYNC"))


# ---------------------------------------------------------------------------
# L'analyse elle-même
# ---------------------------------------------------------------------------

INNOCENT_SOURCE = '''
"""Docstring de module : import ldap3, CERT_NONE, auto_bind=True, set_library_log_detail_level, repr(conn)."""

# Commentaire : from django.contrib.auth import login ; login(request, user) ; import pyasn1 ; valid_names=["*"]


def complete_login_ailleurs(client):
    """complete_login(request, user), client.login(email, mot_de_passe), Tls(version=1)."""
    client.login(email="x", password="y")  # méthode du client de test, pas login() de Django
    return complete_login(client)


def ouvrir(server, Connection):
    return Connection(server, auto_bind=False, auto_referrals=False)
'''

GUILTY_SOURCE = """
import importlib
import ssl
from django.contrib import auth
from django.contrib.auth import login as connecter
from ldap3.utils.log import set_library_log_detail_level


def mauvais(request, user, ldap3, conn):
    import pyasn1
    connecter(request, user)
    auth.login(request, user)
    importlib.import_module("ldap3.core")
    tls = ldap3.Tls(validate=ssl.CERT_NONE, version=2, valid_names=["*"])
    connection = ldap3.Connection(ldap3.Server("h"), auto_bind=True)
    context = ssl.create_default_context()
    context.check_hostname = False
    return f"{conn!r}", repr(connection), tls, context, pyasn1
"""


class CodeScanTests(SimpleTestCase):
    def test_commentaires_et_docstrings_ignores(self):
        code = CodeScan(INNOCENT_SOURCE)
        self.assertEqual(code.imports, [])
        self.assertEqual(code.login_uses, [])
        self.assertEqual(code.repr_uses, [])
        self.assertEqual(dangerous_settings(code), [])
        self.assertEqual({text for _line, text in code.strings}, {"x", "y"})  # seules les vraies chaînes

    def test_infractions_detectees(self):
        code = CodeScan(GUILTY_SOURCE)
        modules = [module for _line, module, _function in code.imports]
        self.assertIn("ldap3.utils.log.set_library_log_detail_level", modules)
        self.assertIn("ldap3.core", modules)  # import dynamique
        self.assertIn(("pyasn1", "mauvais"), [(module, function) for _line, module, function in code.imports])
        self.assertEqual([(function, called) for _line, function, called in code.login_uses], [("mauvais", True)] * 2)
        self.assertEqual([expression for _line, expression in code.repr_uses], ["conn", "connection"])
        problems = {problem for _line, problem in dangerous_settings(code)}
        for expected in (
            "nom interdit CERT_NONE",
            "nom interdit set_library_log_detail_level",
            "valid_names= dans ldap3.Tls()",
            "version= dans ldap3.Tls()",
            "auto_bind= autre que False dans ldap3.Connection()",
            "check_hostname = False",
            "repr d'une connexion (conn)",
            "repr d'une connexion (connection)",
        ):
            self.assertIn(expected, problems)
