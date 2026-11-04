"""Export complet des données (EF-22) : JSON ou CSV, pour l'administrateur uniquement.

FORMAT (clé « format_version » = 1) — voir aussi reports/EXPORT.md
-------------------------------------------------------------------
Fichier JSON unique (UTF-8) :

    {
      "format": "resco-export",
      "format_version": 1,                # augmenté à chaque changement incompatible
      "exported_at": "2026-10-15T14:30:00+02:00",
      "exported_by": "Prénom Nom <adresse>" ou "ligne de commande",
      "timezone": "Europe/Paris",
      "contains_personal_data": true,
      "counts": {"teachers": 3, "bookings": 1520, …},
      "settings": {…},
      "teachers": […], "instruments": […], "classes": […], "staff_accounts": […],
      "weekly_availabilities": […], "availability_exceptions": […],
      "bookings": […], "booking_events": […], "saved_reports": […]
    }

- les dates et heures sont en ISO 8601 avec décalage horaire (heure de Paris) ;
- les liens entre éléments se font par identifiant (« teacher_id », « booking_id »…) ;
- « bookings » contient les coordonnées (e-mail, téléphone) et les noms des élèves : ce sont des données
  personnelles de mineurs, à protéger comme telles.

NE SONT JAMAIS EXPORTÉS : mots de passe (même hachés), secrets de double authentification, jetons des
liens personnels, file d'e-mails, journal de sécurité, sessions, identifiant d'annuaire ou Microsoft d'un compte
(external_id) et compteurs d'annuaire (ldap_failures, ldap_locked_until). Le mode de connexion (auth_source) vaut
local, ldap ou oidc (compte Microsoft) : l'en-tête de la colonne CSV est inchangé, LISEZMOI.txt explique les trois.
Les champs exportés sont listés explicitement ci-dessous (liste blanche) : un champ ajouté plus tard au modèle ne
sort pas par erreur.

Le CSV contient les mêmes données en plusieurs fichiers (un par type d'élément), séparateur
point-virgule, UTF-8 avec BOM, dates JJ/MM/AAAA HH:MM (heure de Paris).
"""

import datetime as dt
import io
import json
import zipfile
from collections import defaultdict

from core import timeutils
from core.models import (
    AvailabilityException,
    Booking,
    BookingEvent,
    Instrument,
    SavedReport,
    SchoolClass,
    SiteSettings,
    StaffUser,
    Teacher,
    WeeklyAvailability,
)
from reports import csvutil

FORMAT_NAME = "resco-export"
FORMAT_VERSION = 1

# Chaque entité : (clé JSON, recherche ORM, intitulé de colonne CSV).
TEACHER_FIELDS = [
    ("id", "id", "Identifiant"),
    ("display_name", "display_name", "Nom affiché"),
    ("discipline", "discipline", "Discipline"),
    ("default_duration", "default_duration", "Durée par défaut (minutes)"),
    ("color", "color", "Couleur"),
    ("active", "active", "Proposé au public"),
    ("position", "position", "Ordre d'affichage"),
    ("notification_email", "notification_email", "E-mail de notification"),
    ("notify_each_event", "notify_each_event", "E-mail à chaque événement"),
    ("notify_daily_digest", "notify_daily_digest", "Récapitulatif quotidien"),
    ("digest_hour", "digest_hour", "Heure du récapitulatif"),
    ("created_at", "created_at", "Créé le"),
]
LIST_FIELDS = [
    ("id", "id", "Identifiant"),
    ("name", "name", "Libellé"),
    ("active", "active", "Actif"),
    ("position", "position", "Ordre"),
]
# Comptes des agents : AUCUN mot de passe, AUCUN secret TOTP (ces champs ne sont jamais demandés à la base).
# Annuaire : seul le mode de connexion (auth_source) est exporté. L'identifiant de l'entrée dans l'annuaire
# (external_id) et les compteurs d'annuaire (ldap_failures, ldap_locked_until) ne le sont jamais
# (docs/cadrage/05-connexion-annuaire.md, section 6.1).
STAFF_FIELDS = [
    ("id", "id", "Identifiant"),
    ("email", "email", "E-mail"),
    ("full_name", "full_name", "Nom complet"),
    ("role", "role", "Rôle"),
    ("teacher_id", "teacher_id", "Professeur associé"),
    ("all_teachers", "all_teachers", "Périmètre\u00a0: tous les professeurs"),
    ("contacts_scope", "contacts_scope", "Accès aux coordonnées"),
    ("is_active", "is_active", "Actif"),
    ("auth_source", "auth_source", "Mode de connexion (local = compte local, ldap = annuaire)"),
    ("mfa_confirmed_at", "totp_confirmed_at", "Double authentification activée le"),
    ("created_at", "created_at", "Créé le"),
]
WEEKLY_FIELDS = [
    ("id", "id", "Identifiant"),
    ("teacher_id", "teacher_id", "Professeur"),
    ("weekday", "weekday", "Jour (0 = lundi)"),
    ("start_time", "start_time", "Début"),
    ("end_time", "end_time", "Fin"),
    ("valid_from", "valid_from", "Valable à partir du"),
    ("valid_until", "valid_until", "Valable jusqu'au"),
]
EXCEPTION_FIELDS = [
    ("id", "id", "Identifiant"),
    ("teacher_id", "teacher_id", "Professeur"),
    ("kind", "kind", "Type (open = ouverture, closed = fermeture)"),
    ("starts_at", "starts_at", "Début"),
    ("ends_at", "ends_at", "Fin"),
    ("reason", "reason", "Motif"),
    ("created_by_id", "created_by_id", "Créé par (compte)"),
    ("created_at", "created_at", "Créé le"),
]
BOOKING_FIELDS = [
    ("id", "id", "Identifiant"),
    ("reference", "reference", "Référence"),
    ("teacher_id", "teacher_id", "Professeur (identifiant)"),
    ("teacher_name", "teacher__display_name", "Professeur"),
    ("starts_at", "starts_at", "Début"),
    ("ends_at", "ends_at", "Fin"),
    ("status", "status", "Statut (confirmed, attended, absent, cancelled, pending)"),
    ("source", "source", "Origine (public, staff)"),
    ("student_last_name", "student_last_name", "Nom de l'élève"),
    ("student_first_name", "student_first_name", "Prénom de l'élève"),
    ("instrument", "instrument", "Instrument"),
    ("class_name", "class_name", "Classe"),
    ("email", "email", "E-mail de contact"),
    ("phone", "phone", "Téléphone"),
    ("version", "version", "Version"),
    ("created_at", "created_at", "Créé le"),
    ("updated_at", "updated_at", "Modifié le"),
    ("cancelled_at", "cancelled_at", "Annulé le"),
    ("cancellation_reason", "cancellation_reason", "Motif d'annulation"),
    ("anonymized_at", "anonymized_at", "Anonymisé le"),
    # Confirmation par e-mail (core/services/confirmation.py) : colonnes ajoutées à la fin, format inchangé.
    ("confirm_by", "confirm_by", "À confirmer avant"),
    ("confirmed_at", "confirmed_at", "Confirmé par la famille le"),
]
EVENT_FIELDS = [
    ("id", "id", "Identifiant"),
    ("booking_id", "booking_id", "Rendez-vous (identifiant)"),
    ("booking_reference", "booking__reference", "Rendez-vous (référence)"),
    ("at", "at", "Date"),
    ("actor_type", "actor_type", "Auteur (family, staff, system)"),
    ("actor_id", "actor_id", "Compte de l'auteur"),
    ("actor_label", "actor_label", "Nom de l'auteur"),
    ("action", "action", "Action"),
    ("changes", "changes", "Détail"),
]
REPORT_FIELDS = [
    ("id", "id", "Identifiant"),
    ("name", "name", "Nom"),
    ("owner_id", "owner_id", "Propriétaire (compte)"),
    ("shared", "shared", "Partagé"),
    ("config", "config", "Configuration"),
    ("created_at", "created_at", "Créé le"),
    ("updated_at", "updated_at", "Modifié le"),
]
SETTINGS_FIELDS = [
    "organization_name",
    "service_name",
    "contact_email",
    "contact_phone",
    "booking_horizon_days",
    "reminder_hours",
    "family_cutoff_hours",
    "max_active_bookings_per_email",
    "retention_months",
    "log_retention_months",
    "embed_allowed_origins",
    "privacy_notice",
    "require_email_confirmation",
    "confirmation_minutes",
    # Réglages ajoutés en fin de liste (format inchangé) : conservation du journal des consultations, sécurité de
    # l'espace agents. Tout champ de la page « Paramètres » doit figurer ici (reports/tests/test_export_all.py).
    "access_log_retention_months",
    "staff_idle_minutes",
    "staff_max_sessions",
    # Domaines autorisés pour les adresses de notification des professeurs (audit rgpd-donnees#1).
    "notification_domains",
    # Contact du délégué à la protection des données et déclaration d'accessibilité (chantier conformité).
    "dpo_contact",
    "blocklist_retention_months",
    "accessibility_status",
    "accessibility_date",
    "accessibility_results",
    "accessibility_schema_url",
    "accessibility_plan_url",
    "updated_at",
]

# Fichiers CSV : (nom du fichier, clé dans le JSON, intitulés). Les « settings » sont traités à part.
CSV_FILES = [
    ("professeurs", "teachers"),
    ("instruments", "instruments"),
    ("classes", "classes"),
    ("comptes-agents", "staff_accounts"),
    ("horaires-hebdomadaires", "weekly_availabilities"),
    ("ouvertures-et-fermetures", "availability_exceptions"),
    ("rendez-vous", "bookings"),
    ("historique", "booking_events"),
    ("rapports-enregistres", "saved_reports"),
]

LABELS = {
    "teachers": TEACHER_FIELDS,
    "instruments": LIST_FIELDS,
    "classes": LIST_FIELDS,
    "staff_accounts": STAFF_FIELDS,
    "weekly_availabilities": WEEKLY_FIELDS,
    "availability_exceptions": EXCEPTION_FIELDS,
    "bookings": BOOKING_FIELDS,
    "booking_events": EVENT_FIELDS,
    "saved_reports": REPORT_FIELDS,
}

README_TEXT = (
    "Export complet Rendevo (format_version {version}).\r\n"
    "ATTENTION\u00a0: le fichier «\u00a0rendez-vous.csv\u00a0» contient des données personnelles "
    "(noms d'élèves mineurs, e-mails, téléphones).\r\n"
    "Conservez ces fichiers dans un emplacement protégé et supprimez-les quand ils ne servent plus.\r\n"
    "Séparateur\u00a0: point-virgule. Encodage\u00a0: UTF-8 avec BOM. "
    "Dates\u00a0: JJ/MM/AAAA HH:MM (heure de Paris).\r\n"
    "Aucun mot de passe, secret de double authentification ni jeton de lien personnel n'est exporté.\r\n"
    "Comptes des agents, mode de connexion\u00a0: local = compte local, ldap = annuaire de la collectivité, "
    "oidc = compte Microsoft de la collectivité. L'identifiant d'annuaire ou Microsoft n'est jamais exporté.\r\n"
)


def json_value(value):
    """Valeur de base de données -> valeur JSON (dates en ISO 8601, heure de Paris)."""
    if isinstance(value, dt.datetime):
        return timeutils.to_local(value).isoformat() if value.tzinfo else value.isoformat()
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    return value


def _rows(queryset, fields):
    """Lignes sous forme de dictionnaires {clé: valeur}, lues par paquets (peu de mémoire)."""
    lookups = [lookup for _, lookup, _ in fields]
    keys = [key for key, _, _ in fields]
    for values in queryset.order_by("pk").values_list(*lookups).iterator(chunk_size=2000):
        yield dict(zip(keys, values))


def collect():
    """Toutes les données à exporter : dictionnaire {clé JSON: liste ou objet}."""
    site = SiteSettings.load()
    staff = list(_rows(StaffUser.objects.all(), STAFF_FIELDS))
    # Périmètres : tables de liaison lues directement (une requête chacune).
    perimeter = defaultdict(list)
    links = StaffUser.perimeter.through.objects.order_by("pk").values_list("staffuser_id", "teacher_id")
    for user_id, teacher_id in links:
        perimeter[user_id].append(teacher_id)
    managed = defaultdict(list)
    links = StaffUser.extra_managed.through.objects.order_by("pk").values_list("staffuser_id", "teacher_id")
    for user_id, teacher_id in links:
        managed[user_id].append(teacher_id)
    for account in staff:
        account["perimeter_teacher_ids"] = perimeter.get(account["id"], [])
        account["extra_managed_teacher_ids"] = managed.get(account["id"], [])

    return {
        "settings": {name: getattr(site, name) for name in SETTINGS_FIELDS},
        "teachers": list(_rows(Teacher.objects.all(), TEACHER_FIELDS)),
        "instruments": list(_rows(Instrument.objects.all(), LIST_FIELDS)),
        "classes": list(_rows(SchoolClass.objects.all(), LIST_FIELDS)),
        "staff_accounts": staff,
        "weekly_availabilities": list(_rows(WeeklyAvailability.objects.all(), WEEKLY_FIELDS)),
        "availability_exceptions": list(_rows(AvailabilityException.objects.all(), EXCEPTION_FIELDS)),
        "bookings": list(_rows(Booking.objects.all(), BOOKING_FIELDS)),
        "booking_events": list(_rows(BookingEvent.objects.all(), EVENT_FIELDS)),
        "saved_reports": list(_rows(SavedReport.objects.all(), REPORT_FIELDS)),
    }


def counts_of(data):
    return {key: len(value) for key, value in data.items() if isinstance(value, list)}


def _jsonable(value):
    """Convertit récursivement les dates d'une liste de dictionnaires (ou d'un dictionnaire) en texte ISO 8601."""
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return json_value(value)


def build_json(data, exported_by):
    """Document JSON complet (octets UTF-8)."""
    document = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "exported_at": timeutils.to_local(timeutils.now()).isoformat(timespec="seconds"),
        "exported_by": exported_by,
        "timezone": "Europe/Paris",
        "contains_personal_data": True,
        "counts": counts_of(data),
        **{key: _jsonable(value) for key, value in data.items()},
    }
    return json.dumps(document, ensure_ascii=False, indent=1).encode("utf-8")


def _csv_value(value):
    """Listes et dictionnaires deviennent du texte ; les dates sont mises en forme par csvutil.cell."""
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return value


def build_csv_files(data):
    """{nom de fichier: contenu CSV (octets)} : un fichier par type d'élément, plus les paramètres."""
    files = {}
    for filename, key in CSV_FILES:
        fields = LABELS[key]
        header = [label for _, _, label in fields]
        keys = [name for name, _, _ in fields]
        extra = []
        if key == "staff_accounts":
            extra = [
                ("perimeter_teacher_ids", "Périmètre (professeurs)"),
                ("extra_managed_teacher_ids", "Professeurs gérés en plus"),
            ]
        header += [label for _, label in extra]
        rows = [
            [_csv_value(item[name]) for name in keys] + [_csv_value(item[name]) for name, _ in extra]
            for item in data[key]
        ]
        files[f"{filename}.csv"] = csvutil.csv_bytes(header, rows)
    settings_rows = [[name, _csv_value(value)] for name, value in data["settings"].items()]
    files["parametres.csv"] = csvutil.csv_bytes(["Paramètre", "Valeur"], settings_rows)
    return files


def build_zip(data):
    """Archive ZIP des fichiers CSV et d'un fichier LISEZMOI.txt (octets)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("LISEZMOI.txt", README_TEXT.format(version=FORMAT_VERSION).encode("utf-8"))
        for name, content in build_csv_files(data).items():
            archive.writestr(name, content)
    return buffer.getvalue()


def stamp(now=None):
    """Horodatage de nom de fichier : 20261015-143000 (heure de Paris)."""
    return timeutils.to_local(now or timeutils.now()).strftime("%Y%m%d-%H%M%S")
