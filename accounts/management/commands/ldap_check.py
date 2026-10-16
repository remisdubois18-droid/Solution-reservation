"""Diagnostic de la connexion par l'annuaire de la collectivité (LDAP / Active Directory).

Usage :
    python manage.py ldap_check                                        # configuration, certificat, compte de service
    python manage.py ldap_check --email agent@ville.fr                 # + recherche de l'entrée d'un agent
    python manage.py ldap_check --email test@ville.fr --mot-de-passe   # + essai d'un vrai mot de passe (compte de test)
    python manage.py ldap_check --comptes                              # + revue des départs (chaque trimestre)
    python manage.py ldap_check --silencieux                           # n'affiche que les anomalies (minuteur)
En production : sudo resco-manage ldap_check

Référence : docs/cadrage/05-connexion-annuaire.md, section 14.

Ce fichier n'est qu'une couche d'affichage : les contrôles réseau sont faits par accounts.directory.diagnose()
(le seul fichier qui parle à l'annuaire). La commande y ajoute ce que seule la base de données connaît :
comptes de secours, comptes reliés à l'annuaire, et les garde-fous de --mot-de-passe.

Codes de sortie : 0 tout va bien (ou fonction désactivée : rien à vérifier) ; 1 au moins un échec ;
2 des avertissements seulement. Le minuteur resco-ldap-check.timer traite tout code différent de 0 comme un échec.

Rien n'est écrit en base et aucun compteur d'un compte n'est touché. Seules exceptions, pour --mot-de-passe :
le compteur de limitation (2 essais par heure et par adresse) et l'événement « ldap_check_bind » du journal.
Le mot de passe n'est jamais un argument de la ligne de commande (il resterait dans l'historique du terminal) :
il est demandé sans écho, une seule fois.
"""

import getpass
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from accounts import directory
from accounts.authentication import email_fingerprint
from core import security
from core.models import StaffUser

# --mot-de-passe : au plus 2 essais par heure et par adresse (une liaison refusée compte dans le verrouillage
# de l'annuaire). La clé de limitation contient l'empreinte de l'adresse, jamais l'adresse elle-même.
BIND_TRIES = 2
BIND_WINDOW_SECONDS = 3600
CONFIRMATION_WORD = "oui"

# Codes de sortie (le minuteur systemd traite tout code différent de 0 comme un échec).
EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_WARNINGS = 2

LEVEL_LABELS = {
    directory.STEP_OK: "[OK]",
    directory.STEP_INFO: "[INFO]",
    directory.STEP_WARNING: "[ATTENTION]",
    directory.STEP_ERROR: "[ÉCHEC]",
}
ANOMALIES = (directory.STEP_WARNING, directory.STEP_ERROR)


def short_id(external_id):
    """« objectGUID:f31915d1… » : un identifiant d'annuaire n'est jamais affiché en entier."""
    attribute, _, text = external_id.partition(":")
    return f"{attribute}:{text[:8]}…" if text else "(aucun)"


def exit_code(steps):
    """1 dès qu'une étape est en échec, 2 s'il n'y a que des avertissements, sinon 0."""
    levels = {step.level for step in steps}
    if directory.STEP_ERROR in levels:
        return EXIT_FAILURE
    if directory.STEP_WARNING in levels:
        return EXIT_WARNINGS
    return EXIT_OK


class Command(BaseCommand):
    help = (
        "Diagnostic de la connexion par l'annuaire LDAP : configuration, autorité, nom, certificat, compte de "
        "service, recherche d'essai, comptes de secours ; --email, --mot-de-passe et --comptes en option."
    )
    # La commande affiche elle-même les problèmes de configuration de l'annuaire : les contrôles Django
    # (resco.W101) les répéteraient avant le diagnostic.
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--email", help="Adresse d'un agent à rechercher dans l'annuaire (rattachement d'essai).")
        parser.add_argument(
            "--mot-de-passe",
            action="store_true",
            dest="try_password",
            help=(
                "Avec --email : essaie un vrai mot de passe d'annuaire, demandé sans écho. Chaque refus compte dans "
                "le verrouillage de l'annuaire : à réserver à un compte de test de la DSI."
            ),
        )
        parser.add_argument(
            "--meme-pour-un-vrai-compte",
            action="store_true",
            dest="real_account",
            help="Avec --mot-de-passe : accepte une adresse (ou une entrée) reliée à un compte de l'application.",
        )
        parser.add_argument(
            "--comptes",
            action="store_true",
            dest="review",
            help="Revue des départs : vérifie que l'entrée de chaque compte annuaire actif existe encore.",
        )
        parser.add_argument(
            "--silencieux", action="store_true", dest="quiet", help="N'affiche que les anomalies (minuteur systemd)."
        )

    def handle(self, *args, **options):
        address = (options["email"] or "").strip()
        if options["try_password"] and not address:
            raise CommandError("--mot-de-passe s'utilise avec --email (adresse du compte de test).")
        if options["real_account"] and not options["try_password"]:
            raise CommandError("--meme-pour-un-vrai-compte s'utilise avec --mot-de-passe.")
        self.quiet = options["quiet"]

        if not directory.is_enabled():
            # Fonction désactivée : une seule ligne « rien à vérifier », code 0, aucun accès réseau ni base.
            self.show(directory.diagnose())
            return

        password = None
        if options["try_password"]:
            password = self.ask_password(address, options["real_account"])
        accounts = self.directory_accounts() if options["review"] else None
        steps = directory.diagnose(
            address=address or None,
            password=password,
            accounts=[account.external_id for account in accounts] if accounts is not None else None,
        )
        report = self.build_report(steps, address, accounts)
        self.show(report)
        code = exit_code(report)
        if code != EXIT_OK:
            sys.exit(code)

    # -------------------------------------------------------------------------------------------
    # Garde-fous de --mot-de-passe (section 14, étape 10)
    # -------------------------------------------------------------------------------------------

    def ask_password(self, address, real_account):
        """Renvoie le mot de passe saisi, ou None si l'essai est impossible (le diagnostic dira pourquoi).

        Un essai sans second facteur contourne le bouclier de la page de connexion : un refus compte dans le
        verrouillage de l'annuaire. D'où les garde-fous, dans cet ordre : aucun compte de l'application
        (sauf --meme-pour-un-vrai-compte), confirmation explicite, limite de 2 essais par heure, un seul essai,
        événement « ldap_check_bind » dans le journal.
        """
        # 1. Adresse d'un compte de l'application (actif ou non, local ou annuaire).
        account = StaffUser.objects.filter(email__iexact=address).first()
        if account is not None and not real_account:
            raise CommandError(
                f"{address} est l'adresse d'un compte de l'application\u00a0: un mot de passe refusé compterait dans "
                "le verrouillage de son compte d'annuaire. Utilisez un compte de test de la DSI, ou ajoutez "
                "--meme-pour-un-vrai-compte si c'est voulu."
            )
        # 2. Entrée de l'annuaire reliée à un compte de l'application (adresse différente dans l'annuaire).
        directory.reset_state()  # disjoncteurs de ce processus seulement (ceux du site ne sont pas touchés)
        found = directory.lookup(address)
        if found.status != directory.FOUND:
            self.stdout.write(
                "Essai du mot de passe abandonné\u00a0: l'entrée de cette adresse n'a pas été trouvée (voir le "
                "diagnostic ci-dessous). Aucun mot de passe n'a été demandé ni envoyé."
            )
            return None
        linked = StaffUser.objects.filter(auth_source=StaffUser.AuthSource.LDAP, external_id=found.external_id).first()
        if linked is not None and not real_account:
            raise CommandError(
                f"Cette entrée de l'annuaire est reliée au compte {linked.email} de l'application\u00a0: un mot de "
                "passe refusé compterait dans son verrouillage. Utilisez un compte de test de la DSI, ou ajoutez "
                "--meme-pour-un-vrai-compte si c'est voulu."
            )
        # 3. Confirmation explicite.
        real = account or linked
        self.stdout.write(f"Essai d'un vrai mot de passe d'annuaire pour {address}.")
        if real is not None:
            self.stdout.write(f"ATTENTION\u00a0: c'est l'entrée du compte {real.email} de l'application.")
        self.stdout.write(
            "Chaque échec compte dans le verrouillage de l'annuaire. Un seul essai, au plus "
            f"{BIND_TRIES} par heure pour cette adresse\u00a0; l'essai est inscrit au journal de sécurité."
        )
        answer = self.read_line(f"Pour continuer, tapez « {CONFIRMATION_WORD} »\u00a0: ")
        if answer.strip().lower() != CONFIRMATION_WORD:
            raise CommandError("Essai annulé\u00a0: aucun mot de passe n'a été envoyé.")
        # 4. Limite : 2 essais par heure et par adresse (clé : empreinte de l'adresse).
        fingerprint = email_fingerprint(address)
        if not security.allow(f"ldap-check-bind:{fingerprint}", BIND_TRIES, BIND_WINDOW_SECONDS):
            raise CommandError(
                f"Limite atteinte\u00a0: {BIND_TRIES} essais de mot de passe par heure pour cette adresse. "
                "Réessayez plus tard."
            )
        # 5. Saisie sans écho, une seule fois.
        try:
            password = getpass.getpass(f"Mot de passe d'annuaire de {address} (rien ne s'affiche)\u00a0: ")
        except (EOFError, KeyboardInterrupt):
            raise CommandError("Saisie impossible\u00a0: lancez la commande dans un terminal.") from None
        if not password.strip():
            raise CommandError("Mot de passe vide\u00a0: aucun essai.")
        # 6. Journal, AVANT l'envoi : l'essai reste tracé même si le processus est interrompu.
        security.log_event("ldap_check_bind", None, user=real, email_fp=fingerprint)
        return password

    def read_line(self, prompt):
        try:
            return input(prompt)
        except (EOFError, KeyboardInterrupt):
            raise CommandError("Saisie impossible\u00a0: lancez la commande dans un terminal.") from None

    # -------------------------------------------------------------------------------------------
    # Ce que seule la base connaît
    # -------------------------------------------------------------------------------------------

    @staticmethod
    def directory_accounts():
        """Comptes annuaire actifs (revue des départs). Un compte désactivé ne peut de toute façon plus se connecter."""
        return list(StaffUser.objects.filter(auth_source=StaffUser.AuthSource.LDAP, is_active=True).order_by("email"))

    def build_report(self, steps, address, accounts):
        """Étapes de diagnose(), complétées par la recette en base, le compte relié à l'entrée de --email et le
        bilan de --comptes. La recette prend place juste avant les étapes propres à --email et --comptes."""
        by_id = {account.external_id: account for account in accounts or ()}
        report = []
        recipe_added = False
        for step in steps:
            if step.name in ("email", "mot_de_passe", "compte") and not recipe_added:
                report += self.recipe_steps()
                recipe_added = True
            if step.name == "compte":
                step = self.describe_account(step, by_id.get(step.subject))
            report.append(step)
            if step.name == "email" and step.result is not None and step.result.status == directory.FOUND:
                report.append(self.link_step(address, step.result.external_id))
        if not recipe_added:
            report += self.recipe_steps()
        if accounts is not None:
            report.append(self.review_summary(report, accounts))
        return report

    @staticmethod
    def recipe_steps():
        """Recette (section 14, étape 7) : au moins deux comptes de secours, et les comptes reliés à l'annuaire."""
        try:
            admins = StaffUser.objects.filter(
                role=StaffUser.Role.ADMIN, auth_source=StaffUser.AuthSource.LOCAL, is_active=True
            )
            # Un compte de secours doit pouvoir se connecter : mot de passe ET double authentification confirmée.
            rescue = [admin for admin in admins if admin.has_mfa and admin.has_usable_password()]
            active = StaffUser.objects.filter(auth_source=StaffUser.AuthSource.LDAP, is_active=True).count()
            waiting = StaffUser.objects.invited().filter(auth_source=StaffUser.AuthSource.LDAP, is_active=True).count()
        except DatabaseError:
            return [
                directory.Step(
                    "recette", directory.STEP_ERROR, "Base de données inaccessible\u00a0: recette non faite."
                )
            ]
        if len(rescue) >= 2:
            first = directory.Step(
                "recette",
                directory.STEP_OK,
                f"{len(rescue)} administrateurs locaux actifs avec mot de passe et double authentification "
                "confirmée (comptes de secours si l'annuaire tombe en panne).",
            )
        else:
            first = directory.Step(
                "recette",
                directory.STEP_WARNING,
                f"{len(rescue)} administrateur(s) local(aux) actif(s) avec mot de passe et double authentification "
                "confirmée\u00a0: il en faut au moins deux, ce sont les comptes de secours si l'annuaire tombe "
                "en panne.",
            )
        second = directory.Step(
            "recette",
            directory.STEP_INFO,
            f"Comptes reliés à l'annuaire\u00a0: {active} actif(s), dont {waiting} en attente d'activation.",
        )
        return [first, second]

    @staticmethod
    def link_step(address, external_id):
        """Pour --email : quel compte de l'application est relié à l'entrée trouvée, et le compte qui porte cette
        adresse a-t-il le même identifiant (concordant), un autre (différent) ou aucun (absent) ?"""
        by_address = StaffUser.objects.filter(email__iexact=address).first()
        linked = StaffUser.objects.filter(auth_source=StaffUser.AuthSource.LDAP, external_id=external_id).first()
        level = directory.STEP_OK if linked is not None else directory.STEP_INFO
        text = f"Compte de l'application relié à cette entrée\u00a0: {linked.email if linked else 'aucun'}. "
        if by_address is None:
            text += "Aucun compte de l'application ne porte cette adresse."
        elif by_address == linked:
            text += "Identifiant concordant."
        elif by_address.is_local:
            text += f"Le compte {by_address.email} est un compte local (identifiant d'annuaire absent)."
        elif by_address.auth_source == StaffUser.AuthSource.OIDC:
            # Compte Microsoft (OIDC) : son identifiant n'est pas celui d'une entrée de l'annuaire.
            text += (
                f"Le compte {by_address.email} est un compte Microsoft (identifiant d'annuaire absent)\u00a0: "
                "«\u00a0Relier à l'annuaire\u00a0» le ferait passer du compte Microsoft à l'annuaire."
            )
        else:
            level = directory.STEP_WARNING
            text += (
                f"Le compte {by_address.email} est relié à une autre entrée ({short_id(by_address.external_id)}, "
                f"trouvée\u00a0: {short_id(external_id)})\u00a0: entrée recréée\u00a0? Vérifiez l'identité de la "
                "personne avant « Relier à l'annuaire »."
            )
        return directory.Step("email", level, text)

    @staticmethod
    def describe_account(step, account):
        """Étape « compte » de diagnose() : on y ajoute l'adresse du compte et 8 caractères de l'identifiant."""
        who = f"{account.email} ({short_id(step.subject)})" if account else short_id(step.subject)
        return directory.Step(step.name, step.level, f"{who}\u00a0: {step.message}", step.result, step.subject)

    @staticmethod
    def review_summary(report, accounts):
        """Bilan de --comptes : combien d'entrées sont introuvables (départ, groupe retiré, entrée recréée)."""
        checked = [step for step in report if step.name == "compte" and step.subject]
        missing = [step for step in checked if step.level == directory.STEP_WARNING]
        failed = [step for step in checked if step.level == directory.STEP_ERROR]
        if not accounts:
            return directory.Step(
                "compte", directory.STEP_INFO, "Revue des départs\u00a0: aucun compte annuaire actif."
            )
        if not checked:
            return directory.Step(
                "compte",
                directory.STEP_INFO,
                "Revue des départs non faite\u00a0: corrigez d'abord l'étape en échec ci-dessus.",
            )
        if missing:
            return directory.Step(
                "compte",
                directory.STEP_WARNING,
                f"Revue des départs\u00a0: {len(missing)} compte(s) sur {len(checked)} dont l'entrée est introuvable. "
                "Agent parti\u00a0: désactivez son compte dans l'application. Sinon, voyez avec la DSI (groupe "
                "d'accès, entrée recréée).",
            )
        if failed:
            return directory.Step(
                "compte",
                directory.STEP_INFO,
                f"Revue des départs\u00a0: {len(failed)} vérification(s) impossible(s) sur {len(checked)}.",
            )
        return directory.Step(
            "compte",
            directory.STEP_OK,
            f"Revue des départs\u00a0: {len(checked)} compte(s) vérifié(s), toutes les entrées existent encore.",
        )

    # -------------------------------------------------------------------------------------------
    # Affichage
    # -------------------------------------------------------------------------------------------

    def show(self, steps):
        """Une ligne par étape ; --silencieux : les anomalies seulement (rien du tout si tout va bien)."""
        anomalies = [step for step in steps if step.level in ANOMALIES]
        for step in anomalies if self.quiet else steps:
            self.stdout.write(self.line(step))
        if self.quiet and not anomalies:
            return
        errors = sum(step.level == directory.STEP_ERROR for step in steps)
        warnings = sum(step.level == directory.STEP_WARNING for step in steps)
        self.stdout.write(
            f"Bilan\u00a0: {errors} échec(s), {warnings} avertissement(s) (code de sortie {exit_code(steps)})."
        )

    def line(self, step):
        label = LEVEL_LABELS.get(step.level, f"[{step.level}]")
        style = {
            directory.STEP_OK: self.style.SUCCESS,
            directory.STEP_WARNING: self.style.WARNING,
            directory.STEP_ERROR: self.style.ERROR,
        }.get(step.level)
        text = f"{label:<12}{step.message}"
        return style(text) if style else text
