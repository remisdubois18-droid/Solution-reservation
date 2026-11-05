"""Feuilles de style et scripts servis : leurs commentaires ne décrivent pas l'organisation interne du code.

Constat complement-securite#5 : la feuille /couleurs-professeurs.css commençait par « Couleurs des professeurs
(core/teacher_colors.py) », et plusieurs fichiers de /static/ citaient des chemins du dépôt, une commande de
développement (« .venv/bin/python manage.py shell -c … ») ou un nom de test. N'importe quel visiteur peut lire ces
fichiers. Les explications pour le développeur restent dans le code Python (docstrings, commentaires).

Une adresse publique (https://…, /couleurs-professeurs.css) et le nom d'un fichier servi (accounts.js) restent permis :
ils ne disent rien du dépôt.
"""

import re

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase

PROJECT_DIRS = r"(?:docs|core|staff|accounts|administration|reports|personal|public|notifications|resco|deploy|scripts|e2e)"
FORBIDDEN = re.compile(
    "|".join(
        (
            rf"\b{PROJECT_DIRS}/",  # dossier du dépôt
            r"\b[\w<>*-]+(?:/[\w<>*.-]+)+\.(?:py|html|md|txt|inc|sh|cjs|css|js)\b",  # chemin de fichier
            r"\b\w+\.(?:py|html|md|inc|cjs)\b",  # nom de fichier du code (gabarit, module, document)
            rf"\b{PROJECT_DIRS}\.[a-z_]+(?:\.[A-Za-z_]|\()",  # nom Python pointé (module.fonction())
            r"manage\.py|\.venv\b|\bpython\b|shell -c",  # commande de développement
            r"\btests?/|\btest_\w+",  # tests
        )
    )
)
URL = re.compile(r"https?://\S+")
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)
JS_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\\])//[^\n]*", re.S)


def internal_traces(name, content):
    content = URL.sub("", content)
    pattern = JS_COMMENT if name.endswith(".js") else CSS_COMMENT
    found = []
    for comment in pattern.finditer(content):
        found += [f"{name} : {match.group(0)}" for match in FORBIDDEN.finditer(comment.group(0))]
    return found


class ServedFilesTests(SimpleTestCase):
    def test_commentaires_des_fichiers_statiques(self):
        found = []
        for finder in finders.get_finders():
            for path, storage in finder.list(["*.min.*"]):
                if path.endswith((".css", ".js")):
                    with storage.open(path) as handle:
                        found += internal_traces(path, handle.read().decode("utf-8", "replace"))
        self.assertEqual(found, [])

    def test_le_controle_reconnait_les_traces(self):
        # Le contrôle lui-même : les formes relevées par l'audit sont bien détectées, une adresse publique non.
        samples = {
            "/* Couleurs des professeurs (core/teacher_colors.py). */": 1,
            '/* .venv/bin/python manage.py shell -c "from staff import agenda" */': 1,
            "/* core/tests/test_csp_sans_style.py vérifie qu'il est à jour. */": 1,
            "/* Reprise de la maquette (docs/maquette/). */": 1,
            "/* Largeur des barres (reports.tables.Cell.bar_class). */": 1,
            "/* Codes de secours (accounts/recovery_codes.html). */": 1,
            "/* Feuille /couleurs-professeurs.css, ajoutée par accounts.js. */": 0,
            '/* <script src="https://reservation.exemple.fr/static/public/embed-host.js"> */': 0,
        }
        for comment, expected in samples.items():
            self.assertEqual(bool(internal_traces("essai.css", comment)), bool(expected), comment)


class TeacherColorsStylesheetTests(TestCase):
    def test_feuille_des_couleurs_sans_commentaire_interne(self):
        from core.tests.factories import make_teacher

        make_teacher("Élodie N'Guessan", color="#355c7d")
        response = self.client.get("/couleurs-professeurs.css")
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertEqual(internal_traces("couleurs-professeurs.css", text), [])
        self.assertNotIn("teacher_colors", text)
        self.assertIn("--teacher-color:#355c7d;", text)
