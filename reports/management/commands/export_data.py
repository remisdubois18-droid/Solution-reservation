"""Export complet des données en ligne de commande (EF-22).

Usage :
    python manage.py export_data --format json --output /chemin/vers/un/dossier
    python manage.py export_data --format csv  --output /chemin/vers/un/dossier

Les fichiers contiennent des DONNÉES PERSONNELLES de mineurs. Le dossier est donc créé avec les droits
0700 (lui seul peut y entrer) et chaque fichier avec les droits 0600. Si le dossier existe déjà avec des
droits plus larges, la commande refuse d'y écrire. Aucun mot de passe ni secret de double authentification
n'est exporté. Le format est décrit dans reports/fulldump.py et reports/EXPORT.md.

Tout ou rien (relecture du constat qualite-code-performance#2) : la base est lue au fil de l'eau, donc une panne en
cours de route (base redémarrée, disque plein, Ctrl+C, arrêt du processus, fenêtre SSH fermée) arrive alors qu'une
partie seulement est écrite. Chaque fichier est donc écrit sous un nom provisoire caché « .en-cours-<nom> » (même règle
que les sauvegardes, docs/exploitation/sauvegarde-restauration.md §4 : les outils de copie de la DSI excluent les
fichiers cachés), et ne prend son nom définitif qu'une fois TOUS les fichiers de l'export terminés. En cas d'erreur, les
fichiers de cet export sont supprimés et la commande dit en français ce qui s'est passé et quoi faire (CommandError :
code de sortie 1 ; --traceback donne le détail technique). SIGTERM et SIGHUP sont traités comme Ctrl+C, sauf s'ils sont
déjà ignorés (nohup). Un arrêt brutal (kill -9, coupure de courant) ne laisse que des fichiers « .en-cours- » : la
commande suivante dans le même dossier les signale.
"""

import contextlib
import os
import signal
import stat
import threading
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from core import security
from reports import fulldump

# Préfixe des fichiers en cours d'écriture (fichiers cachés, que les outils de copie excluent).
PARTIAL_PREFIX = ".en-cours-"

# Arrêts demandés qui interrompent l'export comme Ctrl+C, pour que ses fichiers soient supprimés : arrêt du processus
# (kill, systemd) et fenêtre SSH fermée.
STOP_SIGNALS = ("SIGTERM", "SIGHUP")


def _interrupt(signum, frame):
    raise KeyboardInterrupt


@contextlib.contextmanager
def stops_interrupt():
    """Pendant l'export, SIGTERM et SIGHUP lèvent KeyboardInterrupt au lieu d'arrêter net le processus.

    Seuls les signaux laissés à leur comportement par défaut sont repris : un SIGHUP ignoré exprès (commande lancée
    avec nohup pour survivre à la fermeture de la fenêtre SSH) reste ignoré. Les réglages d'avant sont remis à la fin.
    """
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for name in STOP_SIGNALS:
            number = getattr(signal, name, None)
            if number is not None and signal.getsignal(number) == signal.SIG_DFL:
                previous[number] = signal.signal(number, _interrupt)
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


class Command(BaseCommand):
    help = "Exporte toutes les données (JSON ou CSV) dans un dossier protégé (droits 0700, fichiers 0600)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--format", required=True, choices=["json", "csv"], help="json (un fichier) ou csv (plusieurs fichiers)."
        )
        parser.add_argument("--output", required=True, help="Dossier de destination (créé s'il n'existe pas).")

    def handle(self, *args, **options):
        export_format = options["format"]
        target = Path(options["output"]).expanduser()
        created = not os.path.lexists(target)
        directory = self.prepare_directory(target)
        leftovers = self.unfinished_files(directory)

        # Journal d'abord : la demande est tracée même si l'écriture échoue ensuite. C'est aussi le premier accès à la
        # base : si elle ne répond pas dès le lancement, la commande s'arrête ici, sur un message en français, sans
        # aucun fichier écrit (et sans le dossier qu'elle venait de créer).
        try:
            security.log_event("export_all", None, format=export_format, via="export_data")
        except DatabaseError as error:
            if created:
                with contextlib.suppress(OSError):
                    directory.rmdir()  # vide : rien n'a encore été écrit
            raise CommandError(self.database_unavailable(error)) from error
        stamp = fulldump.stamp()

        written = []  # (nom provisoire, nom définitif) des fichiers de cet export
        published = []  # noms définitifs déjà donnés par cet export
        with stops_interrupt():
            try:
                counts = self.write_files(directory, export_format, stamp, written)
                # Tous les fichiers sont complets : ils prennent maintenant leur nom définitif.
                for partial, final in written:
                    self.publish(partial, final)
                    published.append(final)
            except BaseException as error:
                remaining = self.discard([partial for partial, _ in written] + published)
                raise CommandError(self.explain(error, directory, bool(written), remaining)) from error

        for final in published:
            self.stdout.write(f"  {final}")
        counts = ", ".join(f"{key} : {count}" for key, count in counts.items())
        self.stdout.write(self.style.SUCCESS(f"Export terminé ({counts})."))
        self.stdout.write(
            self.style.WARNING(
                "ATTENTION\u00a0: ces fichiers contiennent des données personnelles de mineurs. "
                "Conservez-les dans un emplacement protégé et supprimez-les dès qu'ils ne servent plus."
            )
        )
        if leftovers:
            self.stdout.write(
                self.style.WARNING(
                    "Ce dossier contient aussi des fichiers d'un export qui n'est pas allé jusqu'au bout (leur nom "
                    "commence par « .en-cours- »). Si aucun autre export n'est en cours, supprimez-les\u00a0: ils "
                    "contiennent des données personnelles.\n"
                    + "\n".join(f"  {path}" for path in leftovers)
                )
            )

    def write_files(self, directory, export_format, stamp, written):
        """Écrit les fichiers de l'export sous leur nom provisoire, en les ajoutant à `written` ; renvoie les nombres.

        Écriture au fil de l'eau, fichier par fichier, dans une même photographie de la base : la mémoire utilisée ne
        dépend pas du volume (reports/fulldump.py).
        """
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
                final = directory / name
                partial = directory / f"{PARTIAL_PREFIX}{name}"
                self.refuse_existing(final)
                self.write_private_file(partial, content, final=final)
                written.append((partial, final))
        return counts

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

    def unfinished_files(self, directory):
        """Fichiers « .en-cours-rendevo-export… » laissés par un export arrêté brutalement (ou encore en cours)."""
        try:
            return sorted(path for path in directory.glob(f"{PARTIAL_PREFIX}rendevo-export*") if path.is_file())
        except OSError:
            return []

    def json_writer(self):
        return lambda handle: fulldump.write_json_export(handle, "ligne de commande")

    def refuse_existing(self, final):
        if os.path.lexists(final):
            raise CommandError(
                f"Le fichier {final} existe déjà\u00a0: il n'est pas écrasé. Relancez la commande dans quelques "
                "secondes (le nom des fichiers contient l'heure) ou choisissez un autre dossier."
            )

    def write_private_file(self, path, content, final=None):
        """Écrit un fichier lisible par son seul propriétaire ; refuse d'écraser un fichier existant.

        `content` : des octets, ou une fonction qui écrit elle-même le fichier (export au fil de l'eau).
        `final` : nom définitif quand `path` est le nom provisoire (pour les messages).
        Tout ou rien : si l'écriture échoue, le fichier commencé est supprimé. Le contenu est forcé sur le disque
        (fsync) avant de rendre la main : après une coupure de courant, un fichier à son nom définitif est complet.
        """
        shown = final or path
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if final is None:
                raise CommandError(f"Le fichier {path} existe déjà\u00a0: il n'est pas écrasé.") from None
            raise CommandError(
                f"Un export est déjà en cours d'écriture sous ce nom ({path}). Attendez qu'il se termine, ou "
                "supprimez ce fichier s'il reste d'un export interrompu, puis relancez la commande."
            ) from None
        except OSError as error:
            raise CommandError(
                f"Impossible d'écrire {shown} : {error.strerror}. Vérifiez les droits et la place libre du dossier, "
                "ou choisissez un autre dossier."
            ) from None
        try:
            with os.fdopen(descriptor, "wb") as handle:
                os.fchmod(handle.fileno(), 0o600)
                if callable(content):
                    content(handle)
                else:
                    handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(path)
            raise

    def publish(self, partial, final):
        """Donne au fichier terminé son nom définitif, sans jamais écraser un fichier du même nom."""
        try:
            os.link(partial, final)  # échoue si `final` existe déjà : pas d'écrasement, même entre deux exports
        except FileExistsError:
            self.refuse_existing(final)
            raise
        except OSError:
            # Système de fichiers sans liens physiques : simple renommage, après la même vérification.
            self.refuse_existing(final)
            os.rename(partial, final)
            return
        try:
            os.unlink(partial)
        except OSError:
            with contextlib.suppress(OSError):
                os.unlink(final)  # le nom définitif n'est gardé qu'avec le reste de l'export
            raise

    def discard(self, paths):
        """Supprime les fichiers de cet export ; renvoie ceux qui n'ont pas pu l'être."""
        remaining = []
        for path in paths:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            except OSError:
                remaining.append(path)
        return remaining

    def database_unavailable(self, error):
        """Message quand la base ne répond pas au lancement : rien n'a commencé, aucun fichier n'est écrit."""
        return (
            f"L'export n'a pas commencé\u00a0: la base de données ne répond pas{self.database_cause(error)}. "
            "Aucun fichier n'a été écrit. Vérifiez que la base de données fonctionne (elle redémarre peut-être après "
            "une mise à jour), puis relancez la commande."
        )

    def database_cause(self, error):
        """Première ligne du message de la base, entre parenthèses (le détail technique reste dans --traceback)."""
        detail = str(error).strip().splitlines()
        return f" ({detail[0].strip()})" if detail else ""

    def explain(self, error, directory, started, remaining):
        """Message d'échec en français : ce qui s'est passé, ce qui reste sur le disque, quoi faire."""
        if remaining:
            outcome = (
                " Ces fichiers inachevés n'ont pas pu être supprimés\u00a0; supprimez-les à la main, ils contiennent "
                "des données personnelles\u00a0: " + ", ".join(str(path) for path in remaining) + "."
            )
        elif isinstance(error, CommandError):
            outcome = " Les fichiers déjà écrits par cet export ont été supprimés." if started else ""
        else:
            outcome = " Aucun fichier de cet export n'a été gardé."
        if isinstance(error, CommandError):
            # Refus déjà expliqué, avec ce qu'il faut faire (fichier existant, dossier impossible à écrire…).
            return error.args[0] + outcome
        if isinstance(error, KeyboardInterrupt):
            what, todo = "L'export a été interrompu.", "Relancez la commande pour faire un nouvel export."
        elif isinstance(error, DatabaseError):
            what = (
                "L'export n'a pas abouti\u00a0: la base de données a cessé de répondre ou a renvoyé une erreur"
                f"{self.database_cause(error)}."
            )
            todo = (
                "Vérifiez que la base de données fonctionne (elle redémarre peut-être après une mise à jour), "
                "puis relancez la commande."
            )
        elif isinstance(error, OSError):
            what = (
                f"L'export n'a pas abouti\u00a0: impossible d'écrire dans le dossier {directory} "
                f"({error.strerror or error})."
            )
            todo = "Libérez de la place sur le disque ou choisissez un autre dossier, puis relancez la commande."
        else:
            what = f"L'export n'a pas abouti ({type(error).__name__}\u00a0: {error})."
            todo = (
                "Relancez la commande\u00a0; si l'erreur revient, ajoutez --traceback pour obtenir le détail technique."
            )
        return f"{what}{outcome} {todo}"
