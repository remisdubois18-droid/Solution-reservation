"""Diagnostic de la connexion par le compte Microsoft de la collectivité (OpenID Connect, Microsoft Entra ID).

Usage :
    python manage.py oidc_check               # configuration, adresse de retour, découverte, clés de signature
    python manage.py oidc_check --comptes     # + revue des accès : comptes Microsoft sans connexion depuis 90 jours
    python manage.py oidc_check --silencieux  # n'affiche que les anomalies
En production : sudo resco-manage oidc_check

Référence : docs/cadrage/06-connexion-oidc.md. Couche d'affichage mince : les contrôles réseau sont faits par
accounts.oidc.diagnose() (le seul fichier qui parle au fournisseur). Rien n'est écrit en base.

Codes de sortie : 0 tout va bien (ou fonction désactivée) ; 1 au moins un échec ; 2 des avertissements seulement.
"""

import datetime as dt
import sys

from django.core.management.base import BaseCommand
from django.db.models import Q

from accounts import oidc
from core import timeutils
from core.models import StaffUser

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_WARNINGS = 2
# Revue des accès : un compte Microsoft resté sans connexion aussi longtemps est peut-être celui d'un agent parti.
IDLE_DAYS = 90

LEVEL_LABELS = {
    oidc.STEP_OK: "[OK]",
    oidc.STEP_INFO: "[INFO]",
    oidc.STEP_WARNING: "[ATTENTION]",
    oidc.STEP_ERROR: "[ÉCHEC]",
}
ANOMALIES = (oidc.STEP_WARNING, oidc.STEP_ERROR)


class Command(BaseCommand):
    help = "Vérifie la connexion par le compte Microsoft de la collectivité (OIDC) : configuration, fournisseur, clés."

    def add_arguments(self, parser):
        parser.add_argument(
            "--comptes",
            action="store_true",
            dest="review",
            help=f"Liste les comptes Microsoft actifs sans connexion depuis {IDLE_DAYS} jours (revue des accès).",
        )
        parser.add_argument(
            "--silencieux", action="store_true", dest="quiet", help="N'affiche que les avertissements et les échecs."
        )

    def handle(self, *args, **options):
        steps = oidc.diagnose()
        if oidc.is_enabled():
            steps += self.local_checks(options["review"])
        for step in steps:
            if options["quiet"] and step.level not in ANOMALIES:
                continue
            self.stdout.write(f"{LEVEL_LABELS.get(step.level, '[?]')} {step.message}")
        levels = {step.level for step in steps}
        code = EXIT_FAILURE if oidc.STEP_ERROR in levels else EXIT_WARNINGS if oidc.STEP_WARNING in levels else EXIT_OK
        if code != EXIT_OK:
            sys.exit(code)

    def local_checks(self, review):
        """Ce que seule la base connaît : comptes de secours, comptes Microsoft, revue des accès."""
        steps = []
        accounts = StaffUser.objects.filter(auth_source=StaffUser.AuthSource.OIDC)
        steps.append(oidc.DiagnosticStep("recette", oidc.STEP_INFO, f"{accounts.count()} compte(s) Microsoft."))
        admins = StaffUser.objects.filter(
            role=StaffUser.Role.ADMIN, is_active=True, auth_source=StaffUser.AuthSource.LOCAL
        ).exclude(Q(totp_secret="") | Q(totp_confirmed_at__isnull=True))
        if admins.count() < 2:
            steps.append(
                oidc.DiagnosticStep(
                    "recette",
                    oidc.STEP_WARNING,
                    "Moins de deux administrateurs locaux actifs avec double authentification : ce sont les comptes "
                    "de secours si Microsoft est injoignable.",
                )
            )
        if review:
            limit = timeutils.now() - dt.timedelta(days=IDLE_DAYS)
            idle = accounts.filter(is_active=True).filter(Q(last_login__lt=limit) | Q(last_login__isnull=True))
            for account in idle.order_by("email"):
                steps.append(
                    oidc.DiagnosticStep(
                        "compte",
                        oidc.STEP_WARNING,
                        f"{account.email} : aucune connexion depuis {IDLE_DAYS} jours (départ ? à désactiver ?).",
                    )
                )
            if not idle.exists():
                steps.append(oidc.DiagnosticStep("compte", oidc.STEP_OK, "Aucun compte Microsoft inactif."))
        return steps
