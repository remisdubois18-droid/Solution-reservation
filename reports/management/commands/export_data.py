"""Export complet des données en ligne de commande (EF-22).

Usage :
    python manage.py export_data --format json --output /chemin/vers/un/dossier
    python manage.py export_data --format csv  --output /chemin/vers/un/dossier

Les fichiers contiennent des DONNÉES PERSONNELLES de mineurs. Le dossier est donc créé avec les droits
0700 (lui seul peut y entrer) et chaque fichier avec les droits 0600. Si le dossier existe déjà avec des
droits plus larges, la commande refuse d'y écrire. Aucun mot de passe ni secret de double authentification
n'est exporté. Le format est décrit dans reports/fulldump.py et reports/EXPORT.md.
"""

import os
import stat
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core import security
from reports import fulldump


class Command(BaseCommand):
    help = "Exporte toutes les données (JSON ou CSV) dans un dossier protégé (droits 0700, fichiers 0600)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--format", required=True, choices=["json", "csv"], help="json (un fichier) ou csv (plusieurs fichiers)."
        )
        parser.add_argument("--output", required=True, help="Dossier de destination (créé s'il n'existe pas).")

    def handle(self, *args, **options):
        export_format = options["format"]
        directory = self.prepare_directory(Path(options["output"]).expanduser())

        # Journal d'abord : la demande est tracée même si l'écriture échoue ensuite.
        security.log_event("export_all", None, format=export_format, via="export_data")
        stamp = fulldump.stamp()

        # Écriture au fil de l'eau, fichier par fichier, dans une même photographie de la base : la mémoire utilisée
        # ne dépend pas du volume (reports/fulldump.py).
        with fulldump.snapshot():
            counts = fulldump.counts_in_database()
            if export_format == "json":
                files = [(f"rendevo-export-complet-{stamp}.json", self.json_writer())]
            else:
                files = [
                    (f"rendevo-export-{stamp}-{name}", write)
                    for name, write in fulldump.csv_writers(fulldump.settings_values(), fulldump.iter_sections())
                ]
                files.append((f"rendevo-export-{stamp}-LISEZMOI.txt", fulldump.readme_bytes()))
            for name, content in files:
                self.write_private_file(directory / name, content)
                self.stdout.write(f"  {directory / name}")

        counts = ", ".join(f"{key} : {count}" for key, count in counts.items())
        self.stdout.write(self.style.SUCCESS(f"Export terminé ({counts})."))
        self.stdout.write(
            self.style.WARNING(
                "ATTENTION\u00a0: ces fichiers contiennent des données personnelles de mineurs. "
                "Conservez-les dans un emplacement protégé et supprimez-les dès qu'ils ne servent plus."
            )
        )

    def prepare_directory(self, directory):
        """Crée le dossier (0700) ou vérifie qu'un dossier existant n'est accessible qu'à son propriétaire."""
        if directory.exists():
            if not directory.is_dir():
                raise CommandError(f"{directory} existe et n'est pas un dossier.")
            if stat.S_IMODE(directory.stat().st_mode) & 0o077:
                raise CommandError(
                    f"Le dossier {directory} est accessible à d'autres utilisateurs. "
                    f"Choisissez un nouveau dossier, ou restreignez-le avec\u00a0: chmod 700 {directory}"
                )
            return directory
        try:
            directory.mkdir(mode=0o700, parents=True)
            os.chmod(directory, 0o700)  # le masque système (umask) ne doit pas assouplir ces droits
        except OSError as error:
            raise CommandError(f"Impossible de créer le dossier {directory} : {error.strerror}") from None
        return directory

    def json_writer(self):
        return lambda handle: fulldump.write_json_export(handle, "ligne de commande")

    def write_private_file(self, path, content):
        """Écrit un fichier lisible par son seul propriétaire ; refuse d'écraser un fichier existant.

        `content` : des octets, ou une fonction qui écrit elle-même le fichier (export au fil de l'eau).
        """
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise CommandError(f"Le fichier {path} existe déjà\u00a0: il n'est pas écrasé.") from None
        except OSError as error:
            raise CommandError(f"Impossible d'écrire {path} : {error.strerror}") from None
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            if callable(content):
                content(handle)
            else:
                handle.write(content)
