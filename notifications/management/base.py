"""Base commune des commandes du module : une option de silence pour les minuteurs."""

from django.core.management.base import BaseCommand


class NotificationCommand(BaseCommand):
    """Commande qui écrit un résumé lisible, sauf avec `-v 0`.

    Le minuteur lance `run_scheduled` toutes les minutes : s'il écrivait un résumé à chaque passage, le journal
    du serveur (journald) se remplirait de lignes « 0 envoyé, 0 annulé… ». Avec `-v 0`, rien n'est écrit sur la
    sortie standard ; les services journalisent seulement ce qui s'est réellement passé (voir services.py).
    """

    verbosity = 1

    def execute(self, *args, **options):
        self.verbosity = options.get("verbosity", 1)
        return super().execute(*args, **options)

    def say(self, text):
        """Écrit une ligne de résumé (rien avec -v 0)."""
        if self.verbosity > 0:
            self.stdout.write(text)
