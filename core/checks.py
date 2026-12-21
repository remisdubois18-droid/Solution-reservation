"""Contrôles de mise en production lus dans la base : réglages des Paramètres à décider avant l'ouverture.

`manage.py check --deploy --database default` (l'assistant d'installation le lance dans ses vérifications finales) :

- resco.W201 : aucun moyen de contact du conservatoire (téléphone ou e-mail). Les pages et les e-mails qui renvoient
  une famille vers le conservatoire (aucun professeur, aucun créneau, réservation refusée, délai de modification
  dépassé…) ne peuvent alors que lui dire de « s'adresser directement au conservatoire » (resco/_contact.html). À
  corriger avant l'ouverture aux familles.
- resco.W202 : aucun domaine autorisé pour les adresses de notification des professeurs. C'est le réglage par défaut,
  gardé par décision du propriétaire (version 0.4.1) : aucune restriction, les noms des élèves partent vers toutes les
  adresses enregistrées, messageries personnelles comprises. L'avertissement rend ce choix visible pour que la DSI le
  confirme ou indique le domaine de la collectivité ; il ne bloque rien.
- resco.E203 : en production (RESCO_ENV=production), un compte d'agent ACTIF en @demo.invalid (seed_demo, test de
  charge). En développement, ces comptes ont un mot de passe et un secret de double authentification publics (dans le
  code) : arrivés en production avec une base de recette ou de développement, ils ouvriraient l'espace de gestion à
  quiconque les lit (constat CHA-10 de l'audit du 21/12/2026). Une ERREUR : deploy/install.sh et deploy/upgrade.sh la
  lancent (check_demo_accounts, scripts/lib/release.sh) et s'arrêtent avant de toucher au service.

resco.W201 et W202 sont des AVERTISSEMENTS : ces réglages se corrigent dans l'administration, sans redémarrer.
L'erreur resco.E203 ne bloque ni `migrate` ni le démarrage du service : comme le veut Django, ces contrôles ne lisent
la base que si elle est demandée (`--database default`) ; `check`, `migrate`, `runserver` et `scripts/check_deploy.sh`
(variables factices, sans base) ne les lancent pas. Base injoignable ou pas encore migrée : rien n'est signalé ici
(d'autres contrôles le disent).
"""

from django.conf import settings
from django.core import checks
from django.db import DEFAULT_DB_ALIAS, DatabaseError

CONTACT_HINT = (
    "Administration → Réglages, « Établissement et contact » : renseignez au moins le téléphone ou "
    "l'adresse e-mail de contact du conservatoire."
)
DOMAINS_HINT = (
    "Choix par défaut, à confirmer par la DSI. Pour réserver ces e-mails à la messagerie de la collectivité : "
    "Administration → Données et sécurité, « Informations aux familles », champ « Domaines autorisés pour les "
    "adresses de notification des professeurs ». La règle s'applique à chaque envoi, adresses déjà enregistrées "
    "comprises, sans en modifier aucune."
)
DEMO_ACCOUNTS_HINT = (
    "Supprimez-les sur le serveur : resco-manage seed_demo --retirer-comptes (ou désactivez-les dans Administration "
    "→ Comptes), puis relancez l'installation ou la mise à jour."
)


@checks.register(checks.Tags.database, deploy=True)
def check_opening_settings(app_configs=None, databases=None, **kwargs):
    if not databases or DEFAULT_DB_ALIAS not in databases:
        return []
    from core.models import SiteSettings

    try:
        site = SiteSettings.objects.filter(pk=1).first() or SiteSettings()
    except DatabaseError:
        return []
    warnings = []
    if not site.has_contact:
        warnings.append(
            checks.Warning(
                "Aucun moyen de contact du conservatoire n'est renseigné : les familles qui ne peuvent pas réserver "
                "ou modifier leur rendez-vous en ligne ne sauront pas comment le joindre.",
                hint=CONTACT_HINT,
                id="resco.W201",
            )
        )
    if not site.notification_domain_list():
        warnings.append(
            checks.Warning(
                "Aucun domaine autorisé pour les adresses de notification des professeurs : aucune restriction, les "
                "e-mails qui citent le nom des élèves partent vers toutes les adresses, y compris une messagerie "
                "personnelle.",
                hint=DOMAINS_HINT,
                id="resco.W202",
            )
        )
    return warnings


@checks.register(checks.Tags.database, deploy=True)
def check_demo_accounts(app_configs=None, databases=None, **kwargs):
    """resco.E203 : en production, aucun compte actif en @demo.invalid (voir l'en-tête du module)."""
    if not databases or DEFAULT_DB_ALIAS not in databases or settings.RESCO_ENV != "production":
        return []
    from core.management.commands.seed_demo import DEMO_ACCOUNT_DOMAIN
    from core.models import StaffUser

    try:
        # Seules l'adresse et la case « actif » sont lues : contrôle possible par le code d'une nouvelle version sur
        # une base pas encore migrée (deploy/upgrade.sh le lance avant les migrations).
        emails = sorted(
            StaffUser.objects.filter(is_active=True, email__iendswith=DEMO_ACCOUNT_DOMAIN).values_list(
                "email", flat=True
            )
        )
    except DatabaseError:
        return []
    if not emails:
        return []
    return [
        checks.Error(
            f"Comptes de démonstration actifs en production ({len(emails)}) : {', '.join(emails)}. Leurs identifiants "
            "peuvent être connus de tous (seed_demo) : ils ouvriraient l'espace de gestion.",
            hint=DEMO_ACCOUNTS_HINT,
            id="resco.E203",
        )
    ]
