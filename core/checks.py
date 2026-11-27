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

Des AVERTISSEMENTS, jamais des erreurs : une erreur bloquerait `migrate` et le démarrage du service, alors que ces
réglages se corrigent dans l'administration, sans redémarrer. Comme le veut Django, ces contrôles ne lisent la base que
si elle est demandée (`--database default`) : `check`, `migrate`, `runserver` et `scripts/check_deploy.sh` (variables
factices, sans base) ne les lancent pas. Base injoignable ou pas encore migrée : rien n'est signalé ici (d'autres
contrôles le disent).
"""

from django.core import checks
from django.db import DEFAULT_DB_ALIAS, DatabaseError

CONTACT_HINT = (
    "Administration → Paramètres, section « Établissement et contacts » : renseignez au moins le téléphone ou "
    "l'adresse e-mail de contact du conservatoire."
)
DOMAINS_HINT = (
    "Choix par défaut, à confirmer par la DSI. Pour réserver ces e-mails à la messagerie de la collectivité : "
    "Administration → Paramètres, section « Information des personnes (RGPD) », champ « Domaines autorisés pour les "
    "adresses de notification des professeurs ». La règle s'applique à chaque envoi, adresses déjà enregistrées "
    "comprises, sans en modifier aucune."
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
