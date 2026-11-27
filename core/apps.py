from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Cœur Rendevo"

    def ready(self):
        # Contrôles de mise en production lus dans la base (resco.W201, resco.W202) : enregistrés à l'import.
        from core import checks  # noqa: F401
