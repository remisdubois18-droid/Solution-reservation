"""Alerte d'exploitation : une tâche planifiée du serveur a échoué (audit EXP-02).

Lancée par systemd (unité resco-alerte@.service, appelée par « OnFailure= » des unités resco, resco-scheduler,
resco-backup, resco-purge et resco-ldap-check) avec le nom de l'unité en échec :

    manage.py unit_failure_alert resco-backup.service

Le message part DIRECTEMENT par le relais SMTP réglé dans resco.env (RESCO_SMTP_*), sans passer par la file
d'e-mails : si resco-scheduler est en panne, la file ne part plus, l'alerte si. Destinataires : les adresses de
RESCO_OPS_ALERT_EMAILS (vide par défaut) puis les administrateurs actifs (lus dans la base ; base injoignable :
adresses réglées seulement). Aucune adresse n'est inventée : sans destinataire, la commande échoue (code 1) et le
dit dans le journal du système.

Le message ne contient aucune donnée personnelle : le nom de la tâche, celui du serveur, l'heure et les commandes à
lancer. Au plus un message toutes les 55 minutes et par tâche (StartLimitIntervalSec de resco-alerte@.service).

Essai, sans panne : « sudo resco-manage unit_failure_alert --essai » (voir docs/exploitation/supervision.md).
"""

import re
import socket

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import timeutils

# Délai propre à l'alerte, plus court que celui de la file (EMAIL_TIMEOUT) : elle tient ainsi dans la durée maximale de
# resco-alerte@.service (5 minutes), même derrière un relais lent.
SMTP_TIMEOUT_SECONDS = 20
# Seules les unités de Rendevo sont acceptées (le nom est recopié dans l'objet du message).
UNIT_PATTERN = re.compile(r"^resco[a-z0-9-]*\.(?:service|timer)$")

WHAT = {
    "resco.service": (
        "L'application web ne fonctionne plus (plusieurs redémarrages automatiques ont échoué) : le site de "
        "réservation est inaccessible aux familles et aux agents."
    ),
    "resco-scheduler.service": (
        "L'envoi des e-mails (file d'attente), des rappels et des récapitulatifs a échoué : les e-mails aux familles "
        "et aux professeurs peuvent ne plus partir."
    ),
    "resco-backup.service": (
        "La sauvegarde de la base de données a échoué : la dernière copie de sécurité valable est plus ancienne."
    ),
    "resco-purge.service": "La purge et l'anonymisation des données périmées (conservation RGPD) ont échoué.",
    "resco-ldap-check.service": (
        "Le contrôle quotidien de la connexion par l'annuaire signale une anomalie (certificat qui expire, compte "
        "de service refusé…)."
    ),
}


class Command(BaseCommand):
    help = "Prévient l'exploitant par e-mail (SMTP direct, sans la file) qu'une tâche planifiée de Rendevo a échoué."

    def add_arguments(self, parser):
        parser.add_argument("unit", nargs="?", default="", help="unité systemd en échec (resco-backup.service…)")
        parser.add_argument("--essai", action="store_true", help="envoie un message d'essai, sans panne")

    def handle(self, *args, **options):
        unit = options["unit"].strip()
        trial = options["essai"]
        if not trial and not UNIT_PATTERN.fullmatch(unit):
            raise CommandError(f"Nom d'unité refusé : {unit[:80]!r} (attendu : resco….service).")
        addresses, note = recipients()
        if not addresses:
            raise CommandError(
                "Alerte NON envoyée : aucun destinataire (RESCO_OPS_ALERT_EMAILS vide et aucun administrateur actif "
                f"lisible{note}). Unité en échec : {unit or 'essai'}."
            )
        host = socket.gethostname()
        subject, body = message(unit, host, trial, note)
        # Un message par destinataire : les adresses de l'exploitant, du RSSI et des administrateurs ne se voient pas.
        connection = get_connection(fail_silently=False, timeout=SMTP_TIMEOUT_SECONDS)
        sent, errors = 0, []
        try:
            connection.open()
            for address in addresses:
                email = EmailMessage(
                    subject=subject,
                    body=body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[address],
                    headers={"Auto-Submitted": "auto-generated"},
                    connection=connection,
                )
                try:
                    sent += email.send()
                except Exception as exc:  # noqa: BLE001 — une adresse refusée n'empêche pas les autres
                    errors.append(f"{type(exc).__name__} : {exc}")
        except Exception as exc:  # noqa: BLE001 — toute panne du relais est rapportée de la même façon
            raise CommandError(
                f"Alerte NON envoyée : le relais SMTP a refusé ou ne répond pas ({type(exc).__name__} : {exc})."
            ) from exc
        finally:
            connection.close()
        if not sent:
            detail = f" ({errors[0]})" if errors else ""
            raise CommandError(f"Alerte NON envoyée : le relais SMTP n'a accepté aucun message{detail}.")
        if errors:
            self.stderr.write(f"{len(errors)} destinataire(s) refusé(s) par le relais : {errors[0]}")
        self.stdout.write(f"Alerte envoyée à {sent} destinataire(s) sur {len(addresses)} : {unit or 'essai'}.")


def recipients():
    """(adresses, remarque) : RESCO_OPS_ALERT_EMAILS puis administrateurs actifs, sans doublon."""
    addresses = list(settings.RESCO_OPS_ALERT_EMAILS)
    note = ""
    try:
        from django.db import connection, transaction

        from core.models import StaffUser

        with transaction.atomic():
            # Base bloquée (verrou, disque plein) : on n'attend pas, l'alerte doit partir avant TimeoutStartSec.
            # Connexion : PGCONNECT_TIMEOUT de l'unité resco-alerte@.service.
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout = '10s'")
            admins = list(
                StaffUser.objects.filter(is_active=True, role=StaffUser.Role.ADMIN)
                .order_by("pk")
                .values_list("email", flat=True)
            )
    except Exception:  # noqa: BLE001 — base injoignable : on prévient au moins les adresses réglées
        admins = []
        note = " ; base de données injoignable"
    seen, result = set(), []
    for address in [*addresses, *admins]:
        if address and address.lower() not in seen:
            seen.add(address.lower())
            result.append(address)
    return result, note


def message(unit, host, trial=False, note=""):
    """(objet, texte) du message d'alerte, sans aucune donnée personnelle."""
    now = timezone.now()
    when = f"le {timeutils.format_day(timeutils.to_local(now).date())} à {timeutils.format_time(now)} (heure de Paris)"
    if trial:
        subject = f"[Rendevo] Essai de l'alerte d'exploitation ({host})"
        lead = (
            f"Message d'essai envoyé {when} depuis le serveur {host}. Aucune panne : il confirme que les alertes "
            "d'exploitation partent bien et arrivent à cette adresse."
        )
        return subject, f"Bonjour,\n\n{lead}\n\n{_footer()}"
    subject = f"[Rendevo] Échec de la tâche {unit} sur {host}"
    what = WHAT.get(unit, "Une tâche de Rendevo a échoué.")
    body = (
        "Bonjour,\n\n"
        f"La tâche {unit} a échoué {when} sur le serveur {host}.\n"
        f"{what}\n\n"
        "À faire sur le serveur (compte administrateur) :\n"
        f"  journalctl -u {unit} -n 50 --no-pager\n"
        f"  systemctl status {unit}\n"
        "puis suivre docs/exploitation/incident.md (fiche correspondante). Une fois la cause réglée :\n"
        f"  systemctl reset-failed {unit}\n\n"
        "Tant que la panne dure, ce message revient au plus une fois toutes les 55 minutes pour cette tâche.\n"
    )
    if note:
        body += (
            "\nRemarque : la base de données n'a pas répondu ; seules les adresses de RESCO_OPS_ALERT_EMAILS sont "
            "prévenues.\n"
        )
    return subject, f"{body}\n{_footer()}"


def _footer():
    return (
        "Message automatique de Rendevo (alerte d'exploitation), envoyé directement par le relais de messagerie, "
        "sans la file d'e-mails. Il ne contient aucune donnée personnelle.\n"
        "Destinataires : RESCO_OPS_ALERT_EMAILS (/etc/resco/resco.env) et les administrateurs actifs du site.\n"
    )
