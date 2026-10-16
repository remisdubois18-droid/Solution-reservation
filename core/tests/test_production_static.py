"""Mode production : les pages doivent se rendre avec des fichiers statiques empreints.

Régression d'une revue : en production, STATIC_ROOT d'exécution différait du dossier rempli par
collectstatic, le manifeste de ManifestStaticFilesStorage était introuvable et TOUTES les pages
répondaient 500, alors que /sante (JSON, sans gabarit) restait vert.
"""

import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, override_settings


class ProductionStaticTests(TestCase):
    def test_les_pages_se_rendent_avec_les_statiques_empreints(self):
        with tempfile.TemporaryDirectory() as root:
            storages = {
                "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
            }
            with override_settings(STORAGES=storages, STATIC_ROOT=Path(root)):
                call_command("collectstatic", interactive=False, verbosity=0)
                self.assertTrue((Path(root) / "staticfiles.json").exists())
                pages = ("/", "/confidentialite", "/accessibilite", "/a-propos", "/a-propos/composants-tiers")
                for url in (*pages, "/gestion/connexion"):
                    response = self.client.get(url, follow=True)
                    self.assertEqual(response.status_code, 200, url)
                    self.assertRegex(response.content.decode(), r"/static/resco/css/app\.[0-9a-f]{12}\.css")

    def test_sans_manifeste_la_page_echoue(self):
        """Documente le défaut d'origine : un STATIC_ROOT différent de celui de collectstatic fait échouer les pages."""
        storages = {
            "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
        }
        with tempfile.TemporaryDirectory() as empty, override_settings(STORAGES=storages, STATIC_ROOT=Path(empty)):
            self.client.raise_request_exception = False
            self.assertEqual(self.client.get("/confidentialite").status_code, 500)

    def test_valeur_par_defaut_de_static_root_en_production(self):
        import importlib
        import os

        from resco import settings as settings_module

        keys = ("RESCO_ENV", "RESCO_SECRET_KEY", "RESCO_STATIC_ROOT")
        saved = {k: os.environ.get(k) for k in keys}
        os.environ.update(RESCO_ENV="production", RESCO_SECRET_KEY="x" * 60)
        os.environ.pop("RESCO_STATIC_ROOT", None)
        try:
            importlib.reload(settings_module)
            self.assertEqual(settings_module.STATIC_ROOT, settings_module.BASE_DIR / "static")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            importlib.reload(settings_module)
