"""Export complet des données (EF-22) : JSON ou CSV, pour l'administrateur uniquement.

FORMAT (clé « format_version » = 3) — voir aussi reports/EXPORT.md
-------------------------------------------------------------------
Fichier JSON unique (UTF-8) :

    {
      "format": "resco-export",
      "format_version": 3,                # augmenté à chaque changement incompatible
      "exported_at": "2026-10-15T14:30:00+02:00",
      "exported_by": "Prénom Nom <adresse>" ou "ligne de commande",
      "timezone": "Europe/Paris",
      "contains_personal_data": true,
      "counts": {"teachers": 3, "bookings": 1520, …},
      "settings": {…},
      "teachers": […], "instruments": […], "classes": […], "staff_accounts": […],
      "weekly_availabilities": […], "availability_exceptions": […],
      "bookings": […], "booking_events": […], "saved_reports": […],
      "personal_slots": […], "agenda_categories": […], "calendar_feeds": […],
      "profiles": […], "site_texts": […], "blocked_emails": […], "family_requests": […],
      "privacy_requests": […]
    }

- les dates et heures sont en ISO 8601 avec décalage horaire (heure de Paris) ;
- les liens entre éléments se font par identifiant (« teacher_id », « booking_id »…) ;
- « bookings » contient les coordonnées (e-mail, téléphone) et les noms des élèves : ce sont des données
  personnelles de mineurs, à protéger comme telles.

NE SONT JAMAIS EXPORTÉS : mots de passe (même hachés), secrets de double authentification, jetons des
liens personnels, sel et empreinte des adresses d'abonnement d'agenda, file d'e-mails, journal de sécurité,
sessions, identifiant d'annuaire ou Microsoft d'un compte (external_id) et compteurs d'annuaire (ldap_failures,
ldap_locked_until). Chaque table de la base est soit exportée (SECTIONS, settings, LINK_TABLES), soit nommée dans
NOT_EXPORTED avec sa raison : reports/tests/test_export_complet.py échoue pour une table ajoutée sans être rangée
(constat EXP-07 de l'audit du 21/12/2026).
Le mode de connexion (auth_source) vaut local, ldap ou oidc (compte Microsoft) : l'en-tête de la colonne CSV est
inchangé, LISEZMOI.txt explique les trois.
Les champs exportés sont listés explicitement ci-dessous (liste blanche) : un champ ajouté plus tard au modèle ne
sort pas par erreur.

Le CSV contient les mêmes données en plusieurs fichiers (un par type d'élément), séparateur
point-virgule, UTF-8 avec BOM, dates JJ/MM/AAAA HH:MM (heure de Paris).

ÉCRITURE AU FIL DE L'EAU (constat qualite-code-performance#2) : la page et la commande n'assemblent plus tout
l'export en mémoire. write_json_export et write_zip_export lisent la base par paquets et écrivent directement dans un
fichier (temporaire pour la page, définitif pour la commande) : la mémoire utilisée ne dépend plus du volume de la base
(avant : tout l'historique chargé, puis un seul grand texte JSON indenté, 628 Mo pour 78 000 rendez-vous). Le JSON
garde le même contenu, avec un élément par ligne au lieu d'une indentation complète. Toute la lecture se fait dans
une même photographie de la base (snapshot) : les nombres de « counts », écrits en tête, sont ceux des listes.
collect, build_json, build_csv_files et build_zip restent disponibles (même résultat, en mémoire).

LIEN AVEC OUTLOOK RETIRÉ (version 0.7.0-rc2) : la liste « calendar_feeds » (fichier abonnements-outlook.csv, en-têtes
seulement) est toujours vide et les réglages outlook_feed_enabled, outlook_invitations_enabled et
outlook_student_names valent toujours false, quelle que soit la valeur gardée en base. Clés, fichier et colonnes sont
gardés à leur place : aucun outil qui lit l'export ne casse (format_version restée 2, puis 3 pour les listes
ajoutées). Les retirer sera un changement incompatible (format_version 4), avec la suppression des colonnes en base
(docs/reprise-developpeur.md).
"""

import contextlib
import datetime as dt
import io
import json
import uuid
import zipfile
from collections import defaultdict

from django.db import connection, transaction

from core import timeutils
from core.models import (
    AgendaCategory,
    AvailabilityException,
    BlockedEmail,
    Booking,
    BookingEvent,
    FamilyRequest,
    Instrument,
    PersonalSlot,
    PrivacyRequest,
    Profile,
    SavedReport,
    SchoolClass,
    SiteSettings,
    SiteText,
    StaffUser,
    Teacher,
    WeeklyAvailability,
)
from reports import csvutil

# Identifiant de FORMAT lu par les outils qui relisent l'export : il garde l'ancien nom technique du projet, comme les
# noms du serveur. Seuls les noms des fichiers téléchargés disent « rendevo » (constat qualite-code-performance#7).
FORMAT_NAME = "resco-export"
# Version 2 (0.7.0) : sept en-têtes de colonnes CSV renommés pour suivre les noms de l'application (les clés JSON et
# l'ordre des colonnes ne changent pas). reports/EXPORT.md promet d'augmenter la version pour un champ renommé : un
# tableur ou un script qui repère les colonnes par leur en-tête doit être adapté. reports/tests/test_export_en_tetes.py
# fige les en-têtes : tout renommage passe par une nouvelle version, annoncée dans EXPORT.md.
# Version 3 (constat EXP-07 de l'audit du 21/12/2026) : l'export devient réellement complet. Cinq listes ajoutées à la
# fin (profils de droits, textes du site, adresses bloquées, demandes des familles, demandes RGPD traitées) et le profil
# de chaque compte (colonne ajoutée à la fin de comptes-agents.csv). Rien n'est renommé ni retiré : un lecteur de la
# version 2 qui ignore les clés inconnues lit toujours le fichier ; la version 3 dit seulement qu'une liste absente
# est une erreur, et non un export d'avant ces listes.
FORMAT_VERSION = 3

# Chaque entité : (clé JSON, recherche ORM, intitulé de colonne CSV).
TEACHER_FIELDS = [
    ("id", "id", "Identifiant"),
    ("display_name", "display_name", "Nom affiché"),
    ("discipline", "discipline", "Discipline"),
    ("default_duration", "default_duration", "Durée habituelle d'un rendez-vous (minutes)"),
    ("color", "color", "Couleur"),
    ("active", "active", "Réservation ouverte"),
    ("position", "position", "Ordre dans la liste"),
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
# Instruments : une colonne de plus, à la fin (format inchangé). Un instrument « supprimé » de la page alors que des
# rendez-vous l'utilisent, ou l'ancien libellé d'un instrument renommé, reste en base, retiré de la liste.
INSTRUMENT_FIELDS = [
    *LIST_FIELDS,
    ("retired", "retired", "Retiré de la liste (gardé pour les anciens rendez-vous)"),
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
    ("all_teachers", "all_teachers", "Tous les agendas"),
    (
        "contacts_scope",
        "contacts_scope",
        "Droit de voir les coordonnées (none = aucune, own = de ses rendez-vous, all = toutes)",
    ),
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
    # Durées différentes selon les heures (version 0.7.0) : colonne ajoutée à la fin.
    ("duration", "duration", "Durée d'un rendez-vous (minutes ; vide = durée habituelle du professeur)"),
]
EXCEPTION_FIELDS = [
    ("id", "id", "Identifiant"),
    ("teacher_id", "teacher_id", "Professeur"),
    ("kind", "kind", "Type (open = créneaux ponctuels ou prioritaires, closed = fermeture)"),
    ("starts_at", "starts_at", "Début"),
    ("ends_at", "ends_at", "Fin"),
    ("reason", "reason", "Motif"),
    ("created_by_id", "created_by_id", "Créé par (compte)"),
    ("created_at", "created_at", "Créé le"),
    # Ouvertures prioritaires (core/services/priority.py) : colonnes ajoutées à la fin, format inchangé.
    ("priority", "priority", "Créneaux prioritaires"),
    ("priority_reason", "priority_reason", "Proposés en priorité aux"),
    ("replace_hours", "replace_hours", "Remplacement d'un « Non » possible jusqu'à (heures avant ; vide = jamais)"),
    # Catégories, couleurs et répétition chaque semaine (version 0.6.0) : colonnes ajoutées à la fin.
    ("category_id", "category_id", "Catégorie (identifiant ; vide = catégorie de base)"),
    ("color", "color", "Couleur propre (vide = celle de la catégorie)"),
    ("series", "series", "Série (même valeur pour toutes les dates répétées chaque semaine)"),
    # Durées différentes selon les heures (version 0.7.0) : colonne ajoutée à la fin.
    ("duration", "duration", "Durée d'un rendez-vous (minutes ; vide = durée habituelle du professeur)"),
]
BOOKING_FIELDS = [
    ("id", "id", "Identifiant"),
    ("reference", "reference", "Référence"),
    ("teacher_id", "teacher_id", "Professeur (identifiant)"),
    ("teacher_name", "teacher__display_name", "Professeur"),
    ("starts_at", "starts_at", "Début"),
    ("ends_at", "ends_at", "Fin"),
    ("status", "status", "Statut (confirmed, attended, absent, cancelled, pending, claim)"),
    ("source", "source", "Origine (public, staff)"),
    ("student_last_name", "student_last_name", "Nom de l'élève"),
    ("student_first_name", "student_first_name", "Prénom de l'élève"),
    ("instrument", "instrument", "Instrument"),
    # La classe n'est plus demandée : la colonne garde les valeurs saisies pour les anciens rendez-vous.
    ("class_name", "class_name", "Classe (n'est plus demandée)"),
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
    # Créneaux prioritaires : motif du créneau, réponse de la famille, rendez-vous qui a pris la place.
    ("priority_reason", "priority_reason", "Créneau prioritaire (proposé en priorité aux)"),
    ("priority_answer", "priority_answer", "Réponse à la question du créneau prioritaire (yes = oui, no = non)"),
    ("replaced_by_id", "replaced_by_id", "Remplacé par le rendez-vous (identifiant)"),
    # Catégorie et couleur propre (version 0.6.0).
    ("category_id", "category_id", "Catégorie (identifiant ; vide = catégorie de base)"),
    ("color", "color", "Couleur propre (vide = celle de la catégorie)"),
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
# Créneaux personnels de l'agenda des agents (core.models.PersonalSlot) : liste ajoutée à la fin (format inchangé).
# Titre et note sont des textes libres d'un agent. Le nom de l'auteur n'est exporté que si son compte a été supprimé.
PERSONAL_SLOT_FIELDS = [
    ("id", "id", "Identifiant"),
    ("teacher_id", "teacher_id", "Professeur"),
    ("starts_at", "starts_at", "Début"),
    ("ends_at", "ends_at", "Fin"),
    ("title", "title", "Titre"),
    ("note", "note", "Note"),
    ("blocks_bookings", "blocks_bookings", "Bloque les réservations"),
    ("created_by_id", "created_by_id", "Ajouté par (compte)"),
    ("created_by_name", "created_by_name", "Ajouté par (nom, si le compte a été supprimé)"),
    ("created_at", "created_at", "Ajouté le"),
    ("updated_at", "updated_at", "Modifié le"),
    # Catégorie, couleur propre et série (version 0.6.0).
    ("category_id", "category_id", "Catégorie (identifiant ; vide = catégorie de base)"),
    ("color", "color", "Couleur propre (vide = celle de la catégorie)"),
    ("series", "series", "Série (même valeur pour toutes les dates répétées chaque semaine)"),
]
# Catégories de l'agenda (version 0.6.0) : communes (professeur vide) ou propres à l'agenda d'un professeur. Les
# couleurs qu'un agent a choisies pour lui seul et les rappels de chaque agent (préférences d'affichage) ne sont pas
# exportés.
CATEGORY_FIELDS = [
    ("id", "id", "Identifiant"),
    ("teacher_id", "teacher_id", "Professeur (vide = commune à tous les agendas)"),
    ("name", "name", "Nom"),
    ("color", "color", "Couleur"),
    ("created_by_id", "created_by_id", "Créée par (compte)"),
    ("created_at", "created_at", "Créée le"),
    ("updated_at", "updated_at", "Modifiée le"),
]
# Anciens abonnements d'agenda pour Outlook (versions 0.6.0 à 0.7.0-rc1) : liste toujours vide depuis le retrait du
# lien (voir plus haut) ; ses en-têtes CSV restent figés (reports/tests/test_export_en_tetes.py). Avant : jamais le sel
# ni l'empreinte du jeton, ni la date de dernière lecture.
CALENDAR_FEED_FIELDS = [
    ("id", "id", "Identifiant"),
    ("teacher_id", "teacher_id", "Professeur"),
    ("teacher_name", "teacher__display_name", "Professeur (nom)"),
    ("include_personal", "include_personal", "Créneaux personnels compris"),
    ("created_at", "created_at", "Adresse créée le"),
]
# Profils de droits (Administration → Comptes → Profils, version 1.2.0) : aucun nom ni coordonnée, seulement les
# droits. Chaque compte des agents renvoie à son profil (« profile_id », dernière colonne de comptes-agents.csv).
PROFILE_FIELDS = [
    ("id", "id", "Identifiant"),
    ("code", "code", "Code"),
    ("name", "name", "Nom du profil"),
    ("description", "description", "Pour qui"),
    ("order", "order", "Ordre"),
    ("is_admin", "is_admin", "Administration du site"),
    ("bookings", "bookings", "Rendez-vous des familles (none = aucun accès, read = lecture, write = modification)"),
    ("availability", "availability", "Disponibilités et créneaux personnels (none, read, write)"),
    (
        "contacts_scope",
        "contacts_scope",
        "Coordonnées des familles (none = aucune, own = de ses rendez-vous, all = toutes)",
    ),
    ("reports", "reports", "Statistiques (none, read, write)"),
    ("bulk_cancel", "bulk_cancel", "Annuler plusieurs rendez-vous en une fois"),
    (
        "agendas",
        "agendas",
        "Agendas qu'il modifie (seen = tous ceux qu'il voit, own = le sien et ceux qu'il gère en plus)",
    ),
    ("teachers_admin", "teachers_admin", "Fiches des professeurs (none, read, write)"),
    ("accounts_admin", "accounts_admin", "Comptes des agents (none, read, write)"),
    ("settings_admin", "settings_admin", "Réglages du site, e-mails et adresses bloquées (none, read, write)"),
    ("privacy_admin", "privacy_admin", "Données personnelles des familles et journaux (none, read, write)"),
    ("created_at", "created_at", "Créé le"),
]
# Profil de chaque compte : écrit après les agendas choisis et gérés en plus (dernière colonne de comptes-agents.csv).
STAFF_PROFILE_FIELD = ("profile_id", "profile_id", "Profil de droits (identifiant, voir profils-de-droits.csv)")
# Textes du site modifiés par un administrateur (Réglages → Textes du site) : une ligne par texte modifié ; les textes
# d'origine sont dans le code (core/site_texts.py), pas dans la base.
SITE_TEXT_FIELDS = [
    ("id", "id", "Identifiant"),
    ("key", "key", "Texte (code)"),
    ("text", "text", "Texte affiché"),
    ("updated_at", "updated_at", "Modifié le"),
    ("updated_by_id", "updated_by_id", "Modifié par (compte)"),
    ("updated_by_name", "updated_by_name", "Modifié par (nom)"),
]
# Adresses et domaines bloqués pour les nouvelles réservations en ligne (EF-24) : DONNÉES PERSONNELLES (adresses
# e-mail), comme les coordonnées des rendez-vous.
BLOCKED_EMAIL_FIELDS = [
    ("id", "id", "Identifiant"),
    ("kind", "kind", "Type (address = adresse e-mail, domain = domaine)"),
    ("value", "value", "Adresse ou domaine"),
    ("reason", "reason", "Motif"),
    ("created_by_id", "created_by_id", "Ajoutée par (compte)"),
    ("created_by_name", "created_by_name", "Ajoutée par (nom, si le compte a été supprimé)"),
    ("created_at", "created_at", "Ajoutée le"),
]
# Demandes des familles sur leurs données (EF-25), en attente ou traitées : une demande en attente ne doit pas se perdre
# à un changement d'outil. Les précisions sont un texte libre de la famille, effacé une fois la demande traitée.
FAMILY_REQUEST_FIELDS = [
    ("id", "id", "Identifiant"),
    ("booking_id", "booking_id", "Rendez-vous (identifiant)"),
    ("booking_reference", "booking__reference", "Rendez-vous (référence)"),
    (
        "kind",
        "kind",
        "Demande (access = copie de ses données, rectification = correction, erasure = effacement)",
    ),
    ("message", "message", "Précisions de la famille (effacées une fois la demande traitée)"),
    ("email", "email", "Adresse e-mail au moment de la demande (effacée une fois la demande traitée)"),
    ("created_at", "created_at", "Reçue le"),
    ("handled_at", "handled_at", "Traitée le (vide = à traiter)"),
    ("handled_by_id", "handled_by_id", "Traitée par (compte)"),
    ("handled_by_name", "handled_by_name", "Traitée par (nom)"),
]
# Demandes RGPD traitées depuis l'interface (reçus pour le DPO) : ni nom ni coordonnée de la famille, ni la valeur
# cherchée ; seulement le numéro de la demande, l'agent, les nombres et les références des rendez-vous concernés.
PRIVACY_REQUEST_FIELDS = [
    ("id", "id", "Identifiant"),
    ("kind", "kind", "Type (erasure = effacement, access = accès)"),
    ("request_number", "request_number", "Numéro de la demande"),
    ("created_by_id", "created_by_id", "Traitée par (compte)"),
    ("created_by_name", "created_by_name", "Traitée par (nom)"),
    ("created_at", "created_at", "Traitée le"),
    ("search_by", "search_by", "Recherche par (reference = référence, email = adresse ; jamais la valeur cherchée)"),
    ("counts", "counts", "Nombres"),
    ("references", "references", "Rendez-vous concernés (références)"),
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
    # Créneaux prioritaires : délai de remplacement proposé par défaut.
    "priority_replace_hours",
    # Responsable du traitement, nommé sur la page « Confidentialité ».
    "controller_name",
    # Validité du lien personnel après le rendez-vous (audit RGP-15 ; vide : jusqu'à l'anonymisation).
    "personal_link_days",
    # Délai minimal avant un rendez-vous réservé en ligne (audit MET-03).
    "booking_min_notice_hours",
    "updated_at",
    # Ancien lien avec Outlook (abonnement d'agenda, invitations, nom de l'élève) : toujours false (RETIRED_SETTINGS).
    "outlook_feed_enabled",
    "outlook_invitations_enabled",
    "outlook_student_names",
    # Mentions de la déclaration d'accessibilité du modèle RGAA 4.1 (audit ACC-01), ajoutées en fin de liste.
    "accessibility_auditor",
    "accessibility_non_compliant",
    "accessibility_test_environment",
    "accessibility_tools",
    "accessibility_pages",
]
# Réglages du lien avec Outlook, retiré : valeur neutre écrite à la place de celle de la base (une base venue d'une
# version précédente peut encore dire « activé » : le site n'en tient plus compte, l'export ne le laisse pas croire).
RETIRED_SETTINGS = {
    "outlook_feed_enabled": False,
    "outlook_invitations_enabled": False,
    "outlook_student_names": False,
}
# Listes gardées vides : (clé JSON) ; aucune ligne lue en base, nombre 0 dans « counts ».
RETIRED_SECTIONS = ("calendar_feeds",)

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
    ("creneaux-personnels", "personal_slots"),
    ("categories-agenda", "agenda_categories"),
    ("abonnements-outlook", "calendar_feeds"),
    # Version 3 (constat EXP-07) : fichiers ajoutés à la fin.
    ("profils-de-droits", "profiles"),
    ("textes-du-site", "site_texts"),
    ("adresses-bloquees", "blocked_emails"),
    ("demandes-des-familles", "family_requests"),
    ("demandes-rgpd-traitees", "privacy_requests"),
]

CSV_FILES_BY_KEY = [(key, filename) for filename, key in CSV_FILES]

LABELS = {
    "teachers": TEACHER_FIELDS,
    "instruments": INSTRUMENT_FIELDS,
    "classes": LIST_FIELDS,
    "staff_accounts": STAFF_FIELDS,
    "weekly_availabilities": WEEKLY_FIELDS,
    "availability_exceptions": EXCEPTION_FIELDS,
    "bookings": BOOKING_FIELDS,
    "booking_events": EVENT_FIELDS,
    "saved_reports": REPORT_FIELDS,
    "personal_slots": PERSONAL_SLOT_FIELDS,
    "agenda_categories": CATEGORY_FIELDS,
    "calendar_feeds": CALENDAR_FEED_FIELDS,
    "profiles": PROFILE_FIELDS,
    "site_texts": SITE_TEXT_FIELDS,
    "blocked_emails": BLOCKED_EMAIL_FIELDS,
    "family_requests": FAMILY_REQUEST_FIELDS,
    "privacy_requests": PRIVACY_REQUEST_FIELDS,
}

README_TEXT = (
    "Export complet Rendevo (format_version {version}).\r\n"
    "ATTENTION\u00a0: le fichier «\u00a0rendez-vous.csv\u00a0» contient des données personnelles "
    "(noms d'élèves mineurs, e-mails, téléphones). «\u00a0adresses-bloquees.csv\u00a0» contient des adresses "
    "e-mail, «\u00a0demandes-des-familles.csv\u00a0» les précisions écrites par les familles.\r\n"
    "Conservez ces fichiers dans un emplacement protégé et supprimez-les quand ils ne servent plus.\r\n"
    "Séparateur\u00a0: point-virgule. Encodage\u00a0: UTF-8 avec BOM. "
    "Dates\u00a0: JJ/MM/AAAA HH:MM (heure de Paris).\r\n"
    "Aucun mot de passe, secret de double authentification ni jeton de lien personnel n'est exporté.\r\n"
    "Comptes des agents, mode de connexion\u00a0: local = compte local, ldap = annuaire de la collectivité, "
    "oidc = compte Microsoft de la collectivité. L'identifiant d'annuaire ou Microsoft n'est jamais exporté.\r\n"
    # Compte supprimé (version 0.4.1) : le lien devient vide (SET_NULL) ; seul l'historique garde le nom de l'auteur.
    "Comptes supprimés\u00a0: une case vide dans «\u00a0Créé par (compte)\u00a0» (ouvertures-et-fermetures.csv) ou "
    "dans «\u00a0Compte de l'auteur\u00a0» (historique.csv, quand l'auteur vaut staff) désigne un compte d'agent "
    "supprimé depuis. Dans l'historique, le nom de l'auteur reste dans la colonne «\u00a0Nom de l'auteur\u00a0».\r\n"
    "Classe\u00a0: elle n'est plus demandée lors de la réservation. La colonne «\u00a0Classe (n'est plus demandée)"
    "\u00a0» de rendez-vous.csv et le fichier classes.csv gardent les valeurs saisies pour les anciens rendez-vous.\r\n"
    "Créneaux personnels de l'agenda (creneaux-personnels.csv)\u00a0: vus seulement des agents, jamais des familles. "
    "Le titre et la note sont des textes libres saisis par un agent.\r\n"
    "Catégories de l'agenda (categories-agenda.csv)\u00a0: une case vide dans «\u00a0Professeur\u00a0» désigne une "
    "catégorie commune à tous les agendas. Dans rendez-vous.csv, creneaux-personnels.csv et "
    "ouvertures-et-fermetures.csv, «\u00a0Catégorie\u00a0» renvoie à cette liste (vide = catégorie de base\u00a0: "
    "Rendez-vous, Personnel, Libre ou Fermé) et «\u00a0Couleur propre\u00a0» remplace celle de la catégorie pour cet "
    "élément. «\u00a0Série\u00a0» réunit les dates d'un élément répété chaque semaine.\r\n"
    "Abonnements d'agenda pour Outlook (abonnements-outlook.csv)\u00a0: toujours vide, le site ne propose plus ce "
    "lien. Le fichier est gardé pour que les outils qui lisent cet export continuent de fonctionner. Pour la même "
    "raison, outlook_feed_enabled, outlook_invitations_enabled et outlook_student_names (parametres.csv) valent "
    "toujours «\u00a0non\u00a0».\r\n"
    "Les couleurs qu'un agent a choisies pour lui seul et les rappels de chaque agent ne sont pas exportés.\r\n"
    # Version 3 (constat EXP-07).
    "Profils de droits (profils-de-droits.csv)\u00a0: ce que chaque profil permet\u00a0; la dernière colonne de "
    "comptes-agents.csv donne le profil de chaque compte.\r\n"
    "Textes du site (textes-du-site.csv)\u00a0: seulement les textes modifiés par un administrateur\u00a0; les "
    "autres gardent leur texte d'origine.\r\n"
    "Adresses bloquées (adresses-bloquees.csv)\u00a0: adresses e-mail et domaines refusés pour les nouvelles "
    "réservations en ligne.\r\n"
    "Demandes des familles (demandes-des-familles.csv)\u00a0: une case vide dans «\u00a0Traitée le\u00a0» désigne "
    "une demande encore à traiter.\r\n"
    "Demandes RGPD traitées (demandes-rgpd-traitees.csv)\u00a0: reçus des effacements et des extraits faits depuis "
    "l'application, sans nom ni coordonnée de la famille.\r\n"
)


def json_value(value):
    """Valeur de base de données -> valeur JSON (dates en ISO 8601, heure de Paris ; série : texte)."""
    if isinstance(value, uuid.UUID):
        return str(value)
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


# Tables de liaison des comptes des agents : exportées dans « staff_accounts » (perimeter_teacher_ids,
# extra_managed_teacher_ids), pas en liste propre.
LINK_TABLES = (StaffUser.perimeter.through, StaffUser.extra_managed.through)


def _staff_rows():
    """Comptes des agents, avec leurs périmètres (tables de liaison lues directement, une requête chacune).

    Peu de lignes (quelques dizaines de comptes) : elles sont gardées en mémoire pour leur ajouter les périmètres.
    """
    staff = list(_rows(StaffUser.objects.all(), [*STAFF_FIELDS, STAFF_PROFILE_FIELD]))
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
    return staff


# Listes de l'export, dans l'ordre du document : (clé JSON, modèle, champs). Les comptes des agents ont leur fonction.
SECTIONS = [
    ("teachers", Teacher, TEACHER_FIELDS),
    ("instruments", Instrument, INSTRUMENT_FIELDS),
    ("classes", SchoolClass, LIST_FIELDS),
    ("staff_accounts", StaffUser, STAFF_FIELDS),
    ("weekly_availabilities", WeeklyAvailability, WEEKLY_FIELDS),
    ("availability_exceptions", AvailabilityException, EXCEPTION_FIELDS),
    ("bookings", Booking, BOOKING_FIELDS),
    ("booking_events", BookingEvent, EVENT_FIELDS),
    ("saved_reports", SavedReport, REPORT_FIELDS),
    ("personal_slots", PersonalSlot, PERSONAL_SLOT_FIELDS),
    ("agenda_categories", AgendaCategory, CATEGORY_FIELDS),
    ("calendar_feeds", None, CALENDAR_FEED_FIELDS),
    # Version 3 (constat EXP-07) : listes ajoutées à la fin.
    ("profiles", Profile, PROFILE_FIELDS),
    ("site_texts", SiteText, SITE_TEXT_FIELDS),
    ("blocked_emails", BlockedEmail, BLOCKED_EMAIL_FIELDS),
    ("family_requests", FamilyRequest, FAMILY_REQUEST_FIELDS),
    ("privacy_requests", PrivacyRequest, PRIVACY_REQUEST_FIELDS),
]

# Tables de la base qui ne sont JAMAIS exportées, chacune avec sa raison (« app.Modèle » : raison). Toute autre table
# est exportée : liste de SECTIONS, « settings » (SiteSettings) ou tables de liaison (LINK_TABLES).
# reports/tests/test_export_complet.py vérifie que chaque table de la base est rangée d'un côté ou de l'autre, et que
# reports/EXPORT.md nomme chaque table de l'application jamais exportée : une table ajoutée plus tard sans y penser fait
# échouer le test au lieu de manquer en silence à l'export « complet ».
NOT_EXPORTED = {
    # Tables propres à Django, recréées vides par l'installation : aucune donnée saisie dans l'application.
    "auth.Permission": "table technique de Django (droits de son site d'administration, inutilisé)",
    "auth.Group": "table technique de Django (groupes de son site d'administration, inutilisé)",
    "auth.Group_permissions": "table technique de Django (liaison des deux précédentes)",
    "contenttypes.ContentType": "table technique de Django (liste des tables)",
    "sessions.Session": "sessions de connexion : secrets, jamais sauvegardés non plus",
    # Secrets.
    "core.PersonalLink": "jetons et empreintes des liens personnels des familles : secrets",
    "core.StaffRecoveryCode": "codes de secours de la double authentification : secrets",
    "core.OutboundEmail": "file d'e-mails : leur texte contient les liens personnels des familles",
    "core.CalendarFeed": "anciens abonnements d'agenda pour Outlook (lien retiré) : sel et empreinte de l'adresse "
    "secrète ; la liste « calendar_feeds » reste vide",
    # Éphémères.
    "core.StaffSession": "sessions ouvertes des agents (appareil, adresse masquée) : ne vivent pas plus que la session",
    "core.RateLimitBucket": "compteurs de limitation de débit : éphémères",
    "core.UsedChallenge": "défis anti-robot déjà utilisés : éphémères",
    "core.LinkResendRequest": "demandes « Recevoir de nouveau mes liens » en attente (empreinte de l'adresse) : "
    "supprimées dès leur traitement, dans la minute",
    "core.LoginFailureAlert": "alertes d'échecs de connexion de l'onglet « À traiter » : des dates seulement, les "
    "échecs sont au journal de sécurité",
    # Journaux : consultés dans l'administration, purgés après leur durée de conservation.
    "core.SecurityEvent": "journal de sécurité : consultable dans l'administration, purgé après sa durée de "
    "conservation",
    "core.DataAccessLog": "journal des consultations : consultable et exportable (CSV) dans l'administration, purgé "
    "après sa durée de conservation",
    "core.BulkCancellation": "trace des annulations en masse, purgée avec les journaux : chaque rendez-vous annulé "
    "garde son annulation (statut, date, motif) dans « bookings » et « booking_events »",
    # Préférences d'affichage propres à chaque agent.
    "core.AgendaDisplay": "affichage de l'agenda choisi par chaque agent pour lui-même",
    "core.AgendaCategoryColor": "couleurs des catégories choisies par chaque agent pour lui seul",
    "core.AgendaReminder": "rappels de chaque agent",
    "core.AgendaReminderState": "suite donnée par chaque agent à ses rappels",
}


def settings_values():
    site = SiteSettings.load()
    return {name: RETIRED_SETTINGS.get(name, getattr(site, name)) for name in SETTINGS_FIELDS}


def iter_sections():
    """(clé JSON, lignes) pour chaque liste de l'export ; les lignes sont lues par paquets, à la demande."""
    for key, model, fields in SECTIONS:
        if key in RETIRED_SECTIONS:
            yield key, iter(())
        elif key == "staff_accounts":
            yield key, _staff_rows()
        else:
            yield key, _rows(model.objects.all(), fields)


def counts_in_database():
    """Nombre de lignes de chaque liste (une requête COUNT chacune), sans les lire ; 0 pour une liste retirée."""
    return {key: 0 if key in RETIRED_SECTIONS else model.objects.count() for key, model, _ in SECTIONS}


@contextlib.contextmanager
def snapshot():
    """Une seule photographie de la base pour tout l'export (transaction REPEATABLE READ).

    Les nombres écrits en tête du JSON, les lignes et le journal des consultations décrivent ainsi les mêmes
    rendez-vous, même si une famille réserve pendant l'écriture. Dans une transaction déjà ouverte (tests), le niveau
    d'isolement ne peut plus être choisi : la transaction en cours sert de photographie.
    """
    outermost = not connection.in_atomic_block
    if outermost:
        # Connexion ouverte (et vérifiée, CONN_HEALTH_CHECKS) AVANT la transaction : la commande SET doit être la
        # toute première de la transaction, sinon PostgreSQL la refuse.
        with connection.cursor():
            pass
    with transaction.atomic():
        if outermost:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield


def exported_references(limit):
    """(références des rendez-vous exportés, nombre total) pour le journal des consultations.

    Au-delà de `limit` références, seul leur nombre compte (core.access_log) : la liste n'est alors pas lue.
    """
    total = Booking.objects.count()
    if total > limit:
        return [], total
    return list(Booking.objects.order_by("pk").values_list("reference", flat=True)), total


def collect():
    """Toutes les données à exporter, en mémoire : dictionnaire {clé JSON: liste ou objet}.

    Les exports de la page et de la commande n'en ont plus besoin (write_json_export, write_zip_export) ; gardée pour
    les autres usages et les tests.
    """
    data = {"settings": settings_values()}
    for key, rows in iter_sections():
        data[key] = list(rows)
    return data


def counts_of(data):
    return {key: len(value) for key, value in data.items() if isinstance(value, list)}


def _jsonable(value):
    """Convertit récursivement les dates d'une liste de dictionnaires (ou d'un dictionnaire) en texte ISO 8601."""
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return json_value(value)


def _json_text(value):
    return json.dumps(_jsonable(value), ensure_ascii=False)


def write_json(handle, settings, sections, counts, exported_by):
    """Écrit le document JSON dans `handle` (fichier binaire), une liste après l'autre, un élément par ligne.

    `sections` : (clé, lignes) dans l'ordre du document ; les lignes peuvent être lues au fur et à mesure.
    """
    header = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "exported_at": timeutils.to_local(timeutils.now()).isoformat(timespec="seconds"),
        "exported_by": exported_by,
        "timezone": "Europe/Paris",
        "contains_personal_data": True,
        "counts": counts,
        "settings": settings,
    }
    first = True
    for key, value in header.items():
        handle.write((("{" if first else ",\n") + f"{_json_text(key)}: {_json_text(value)}").encode("utf-8"))
        first = False
    for key, rows in sections:
        handle.write(f",\n{_json_text(key)}: [".encode())
        separator = "\n"
        for row in rows:
            handle.write((separator + _json_text(row)).encode("utf-8"))
            separator = ",\n"
        handle.write(b"\n]")
    handle.write(b"}\n")


def write_json_export(handle, exported_by):
    """Export JSON complet lu dans la base et écrit dans `handle`, sans tout garder en mémoire."""
    with snapshot():
        write_json(handle, settings_values(), iter_sections(), counts_in_database(), exported_by)


def build_json(data, exported_by):
    """Document JSON complet (octets UTF-8), à partir des données de collect()."""
    buffer = io.BytesIO()
    sections = [(key, value) for key, value in data.items() if key != "settings"]
    write_json(buffer, data["settings"], sections, counts_of(data), exported_by)
    return buffer.getvalue()


def _csv_value(value):
    """Listes et dictionnaires deviennent du texte ; les dates sont mises en forme par csvutil.cell."""
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return value


def _csv_table(key, items):
    """En-tête et lignes (lues à la demande) du fichier CSV d'une liste."""
    fields = LABELS[key]
    header = [label for _, _, label in fields]
    keys = [name for name, _, _ in fields]
    extra = []
    if key == "staff_accounts":
        extra = [
            ("perimeter_teacher_ids", "Agendas choisis (professeurs)"),
            ("extra_managed_teacher_ids", "Professeurs gérés en plus"),
            # Version 3 : profil de chaque compte, ajouté à la fin.
            (STAFF_PROFILE_FIELD[0], STAFF_PROFILE_FIELD[2]),
        ]
    elif key == "calendar_feeds":
        extra = [("active", "Adresse active")]
    header += [label for _, label in extra]
    rows = (
        [_csv_value(item[name]) for name in keys] + [_csv_value(item[name]) for name, _ in extra] for item in items
    )
    return header, rows


def _settings_table(settings):
    return ["Paramètre", "Valeur"], [[name, _csv_value(value)] for name, value in settings.items()]


def csv_writers(settings, sections):
    """(nom de fichier, fonction qui écrit ce fichier CSV dans un fichier binaire) : un par liste, plus les paramètres.

    Chaque fonction lit ses lignes au moment où elle écrit : un seul fichier à la fois est en cours de lecture.
    """
    names = dict(CSV_FILES_BY_KEY)
    for key, items in sections:
        header, rows = _csv_table(key, items)
        yield f"{names[key]}.csv", _writer(header, rows)
    header, rows = _settings_table(settings)
    yield "parametres.csv", _writer(header, rows)


def _writer(header, rows):
    return lambda handle: csvutil.write_csv(handle, header, rows)


def build_csv_files(data):
    """{nom de fichier: contenu CSV (octets)} : un fichier par type d'élément, plus les paramètres."""
    files = {}
    sections = [(key, data[key]) for _, key in CSV_FILES]
    for name, write in csv_writers(data["settings"], sections):
        buffer = io.BytesIO()
        write(buffer)
        files[name] = buffer.getvalue()
    return files


def readme_bytes():
    return README_TEXT.format(version=FORMAT_VERSION).encode("utf-8")


def write_zip(handle, settings, sections):
    """Archive ZIP des fichiers CSV et d'un fichier LISEZMOI.txt, écrite fichier par fichier dans `handle`."""
    with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("LISEZMOI.txt", readme_bytes())
        for name, write in csv_writers(settings, sections):
            with archive.open(name, "w") as member:
                write(member)


def write_zip_export(handle):
    """Export CSV complet (archive ZIP) lu dans la base et écrit dans `handle`, sans tout garder en mémoire."""
    with snapshot():
        write_zip(handle, settings_values(), iter_sections())


def build_zip(data):
    """Archive ZIP des fichiers CSV et d'un fichier LISEZMOI.txt (octets), à partir des données de collect()."""
    buffer = io.BytesIO()
    write_zip(buffer, data["settings"], [(key, data[key]) for _, key in CSV_FILES])
    return buffer.getvalue()


def stamp(now=None):
    """Horodatage de nom de fichier : 20261015-143000 (heure de Paris)."""
    return timeutils.to_local(now or timeutils.now()).strftime("%Y%m%d-%H%M%S")
