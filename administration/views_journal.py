"""Administration : journal de sécurité et libellés en français de ses événements et de leurs détails.

Les libellés (EVENT_LABELS, DETAIL_LABELS, FIELD_LABELS…) servent aussi à l'extrait des données personnelles
(administration/privacy.py). Règles communes : administration/views_admin.py.
"""


from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_POST, require_safe

from administration.common import (
    NBSP,
    SECURITY_LOG_SIZE,
    Source,
    log,
    page,
    return_url,
)
from administration.decorators import administrator_required
from administration.forms_admin import (
    LOGIN_FAILURES_CHOICE,
    SecurityFilterForm,
    security_kinds,
)
from administration.views_mail import MAIL_KIND_LABELS
from core import login_alerts, security, timeutils
from core.models import (
    Booking,
    LoginFailureAlert,
    SecurityEvent,
    SiteSettings,
    StaffUser,
    deleted_account_label,
)
from core.services import priority
from reports import csvutil

# ---------------------------------------------------------------------------
# Journal de sécurité
# ---------------------------------------------------------------------------

EVENT_LABELS = {
    "login_success": "Connexion réussie",
    "login_password_ok": "Mot de passe validé",
    "login_failed": "Échec de connexion",
    "mfa_failed": "Code de double authentification refusé",
    "mfa_replay": "Code de double authentification déjà utilisé",
    "mfa_enrolled": "Double authentification activée",
    "mfa_setup_failed": "Échec de l'activation de la double authentification",
    "mfa_reset": "Double authentification réinitialisée",
    "mfa_setup_started": "Code QR d'activation affiché",
    "mfa_activation_sent": "Lien d'enregistrement du téléphone envoyé",
    "logout": "Déconnexion",
    "password_changed": "Mot de passe modifié",
    "password_reset_requested": "Réinitialisation du mot de passe demandée",
    "password_reset_throttled": "Réinitialisation du mot de passe bloquée (trop de demandes)",
    "password_reset_sent": "Lien de réinitialisation envoyé",
    "password_reset_done": "Mot de passe réinitialisé",
    "invitation_sent": "Invitation envoyée",
    "invitation_accepted": "Invitation acceptée",
    "link_invalid": "Lien de compte invalide ou expiré",
    "account_locked": "Compte bloqué (trop d'essais)",
    "account_unlocked": "Compte débloqué",
    "rate_limited": "Limite de débit atteinte",
    "password_enrollment_opened": "Période «\u00a0mot de passe seul\u00a0» ouverte par une commande du serveur",
    "email_change_then_reset": "Adresse e-mail changée par un tiers, puis lien ou réinitialisation (alerte)",
    "links_blocked_after_email_change": "Lien refusé peu après un changement d'adresse fait par un tiers",
    "ip_limit_reached": "Adresse IP\u00a0: limite des échecs de connexion atteinte",
    "admin_created": "Premier administrateur créé",
    "public_booking_created": "Réservation en ligne",
    "personal_move": "Rendez-vous déplacé par la famille",
    "personal_cancel": "Rendez-vous annulé par la famille",
    "personal_privacy_request": "Demande de la famille sur ses données (lien personnel)",
    "personal_token_invalid": "Lien personnel inconnu",
    "personal_rate_limited": "Lien personnel\u00a0: limite de débit atteinte",
    "personal_session_refused": "Lien personnel\u00a0: session refusée",
    # « Recevoir de nouveau mes liens » (personal/views_links.py) : jamais l'adresse e-mail saisie.
    "personal_links_robot": "Demande de renvoi des liens refusée (robot)",
    "personal_links_address_limited": "Demande de renvoi des liens\u00a0: limite par adresse e-mail atteinte",
    "admin_access_denied": "Accès refusé à l'administration",
    "admin_user_created": "Compte créé",
    "admin_user_updated": "Compte modifié",
    "admin_rights_changed": "Droits d'un compte modifiés",
    "admin_profile_created": "Profil de droits créé",
    "admin_profile_changed": "Profil de droits modifié",
    "admin_profile_deleted": "Profil de droits supprimé",
    "preview_started": "Début d'un aperçu «\u00a0Voir comme\u00a0»",
    "preview_ended": "Fin d'un aperçu «\u00a0Voir comme\u00a0»",
    "admin_user_deactivated": "Compte désactivé",
    "admin_user_reactivated": "Compte réactivé",
    "admin_invitation_resent": "Invitation renvoyée",
    "admin_phone_activation_sent": "Lien d'activation du téléphone envoyé par un administrateur",
    "admin_links_cancelled": "Invitation ou lien d'activation du téléphone annulé par un administrateur",
    "admin_password_link_sent": "Lien pour réinitialiser le mot de passe envoyé par un administrateur",
    "admin_teacher_created": "Professeur ajouté",
    "admin_teacher_updated": "Professeur modifié",
    "admin_teacher_activation": "Professeur retiré de la réservation ou remis dans la réservation",
    "admin_teacher_reordered": "Ordre des professeurs modifié",
    "admin_teacher_deleted": "Professeur supprimé",
    "admin_list_item_created": "Valeur de liste ajoutée",
    "admin_list_item_updated": "Valeur de liste modifiée",
    "admin_list_item_activation": "Valeur retirée du formulaire ou remise dans le formulaire",
    "admin_list_item_reordered": "Ordre d'une liste modifié",
    "admin_list_item_deleted": "Valeur de liste supprimée",
    "admin_settings_updated": "Réglages modifiés",
    # Textes du site (administration/views_texts.py)
    "admin_site_text_updated": "Texte du site modifié",
    "admin_site_text_reset": "Texte du site remis à l'origine",
    "admin_mail_requeued": "E-mail renvoyé",
    "admin_mail_cancelled": "Envoi d'un e-mail annulé",
    # Connexion par l'annuaire de la collectivité (section 13.1)
    "admin_auth_source_changed": "Mode de connexion modifié",
    "admin_ldap_relinked": "Compte relié de nouveau à l'annuaire",
    "ldap_unavailable": "Annuaire injoignable",
    "ldap_service_rejected": "Compte de service refusé par l'annuaire",
    "ldap_config_error": "Configuration de l'annuaire fautive",
    "ldap_identity_mismatch": "Identité relue dans l'annuaire différente",
    "ldap_check_bind": "Essai d'un mot de passe d'annuaire (diagnostic)",
    # Connexion par le compte Microsoft de la collectivité (docs/cadrage/06-connexion-oidc.md, section 5)
    "admin_oidc_relinked": "Compte relié à un autre compte Microsoft",
    "oidc_unavailable": "Service de connexion Microsoft injoignable",
    "oidc_config_error": "Configuration de la connexion Microsoft fautive",
    "oidc_token_invalid": "Jeton de connexion Microsoft refusé",
    "oidc_identity_mismatch": "Activation avec un autre compte Microsoft",
    "admin_blocklist_added": "Adresse ou domaine bloqué",
    "admin_blocklist_removed": "Adresse ou domaine débloqué",
    "password_reset_cancelled": "Lien de réinitialisation annulé par l'agent (« pas à l'origine de la demande »)",
    "admin_mail_requeued_all": "Tous les e-mails en attente et en échec renvoyés",
    "admin_blocklist_imported": "Domaines bloqués par import d'un fichier",
    "admin_blocklist_import_removed": "Import de domaines débloqués (adresses bloquées)",
    "admin_blocklist_held_added": "Domaines mis de côté lors d'un import, bloqués après vérification",
    "public_booking_blocked": "Réservation en ligne refusée (adresse bloquée)",
    "personal_move_blocked": "Déplacement par la famille refusé (adresse bloquée)",
    "staff_bulk_cancel": "Annulation en masse",
    "staff_bulk_cancel_failed": "Annulation en masse interrompue",
    # Données personnelles (RGPD) : administration/views_rgpd.py et commande erase_personal_data
    "erase_personal_data": "Effacement de données personnelles à la demande",
    # Droits d'un compte changés par une migration (core/journal_droits.py, audit RGP-09)
    "rights_migration": "Droits d'un compte modifiés par une mise à jour",
    "privacy_access_extract": "Extrait des données d'une personne (droit d'accès)",
    "privacy_mfa_failed": "Code refusé avant une opération sensible (données personnelles, export, droits, comptes)",
    "access_log_exported": "Export du journal des consultations",
    # Enquête après incident (constat d'audit EXP-10) : export du journal de sécurité, alerte d'échecs de connexion.
    "security_log_exported": "Export du journal de sécurité",
    "login_alert_seen": "Alerte « échecs de connexion inhabituels » marquée comme vue",
    "privacy_erasure_conflict": "Effacement refusé (situation changée depuis l'aperçu)",
    "privacy_family_request_handled": "Demande d'une famille marquée comme traitée",
    # Sécurité des comptes : codes de secours, inactivité, appareil reconnu, clé TOTP
    "recovery_code_used": "Code de secours utilisé",
    "recovery_codes_generated": "Codes de secours générés",
    "recovery_codes_shown": "Codes de secours affichés à l'agent",
    "session_expired": "Session terminée automatiquement",
    "session_limit_closed": "Session la plus ancienne fermée (limite de sessions simultanées)",
    "session_closed": "Session fermée par l'agent (page « Mes sessions »)",
    "trusted_device_bypass": "Connexion depuis un appareil reconnu malgré le blocage du compte",
    "device_locked": "Appareil reconnu suspendu (trop d'essais)",
    "totp_key_rotated": "Secrets de double authentification rechiffrés (nouvelle clé)",
    # Confirmation par e-mail des réservations en ligne (core/services/confirmation.py)
    "personal_confirm": "Réservation confirmée par la famille",
    "public_confirmation_resent": "Demande de confirmation renvoyée",
    "booking_confirmation_expired": "Réservations non confirmées annulées",
    "booking_confirmation_extended": "Réservations en attente : nouvelle échéance après une restauration",
    # Commande reissue_links (core/services/links_reissue.py), après une fuite des clés
    "personal_links_reissued": "Liens personnels des familles révoqués et réémis (après une fuite des clés)",
    # Parcours des familles : page « merci » et lien personnel
    "public_email_corrected": "Adresse e-mail corrigée par la famille (page de réservation)",
    "personal_rebook": "Réservation refaite par la famille après le délai de confirmation",
    "personal_rebook_elsewhere": (
        "Autre créneau choisi par la famille après un remplacement par un élève prioritaire "
        "ou une demande prioritaire non aboutie"
    ),
    "personal_other_booking": "Page d'un autre rendez-vous envoyée (lien personnel) : rien n'a été modifié",
    # Audit ux-agents#2 : tous les autres événements écrits par le code. Sans libellé, le journal montrait le code
    # informatique (« export_all », « staff_action_refused »…). Le test test_admin_journal_libelles relève dans le
    # code chaque type passé au journal et exige un libellé ici.
    "export_all": "Export complet des données téléchargé",
    "export_all_refused": "Export complet des données refusé (droit «\u00a0Toutes les coordonnées\u00a0» manquant)",
    "reports_access_denied": "Accès refusé aux rapports",
    "report_saved": "Rapport enregistré",
    "report_updated": "Rapport modifié",
    "report_deleted": "Rapport supprimé",
    "purge_data": "Purge automatique des anciennes données",
    "email_failed": "E-mail en échec (abandonné après plusieurs essais)",
    "mail_queue_neutralized": "E-mails en attente annulés après une restauration",
    "staff_action_refused": "Action refusée à un agent (droits insuffisants)",
    "staff_booking_refused": "Accès refusé à un rendez-vous (hors de ses agendas)",
    "staff_rate_limited": "Espace agents : trop d'actions en peu de temps",
    "staff_booking_created": "Rendez-vous saisi par un agent",
    "staff_booking_updated": "Rendez-vous modifié par un agent",
    "staff_booking_moved": "Rendez-vous déplacé par un agent",
    # Durée d'un rendez-vous changée depuis l'agenda (staff/agenda_moves.py, version 0.6.1).
    "staff_booking_duration_changed": "Durée d'un rendez-vous changée par un agent",
    "staff_booking_cancelled": "Rendez-vous annulé par un agent",
    "staff_booking_attendance": "Présence notée par un agent",
    "staff_link_revoked": "Lien personnel d'une famille désactivé par un agent",
    "staff_notifications_updated": "Notifications d'un professeur modifiées (par lui-même)",
    # « Personnaliser mon agenda » (staff/personnaliser.py) : affichage propre à l'agent, aucun autre compte touché.
    "staff_agenda_display_saved": "Affichage de son agenda personnalisé (par l'agent lui-même)",
    "staff_agenda_display_reset": "Affichage de son agenda remis à l'origine (par l'agent lui-même)",
    # Créneaux personnels de l'agenda (staff/personnels.py, core/services/personal.py)
    "staff_personal_slot_added": "Créneau personnel ajouté dans un agenda",
    "staff_personal_slot_updated": "Créneau personnel modifié",
    "staff_personal_slot_deleted": "Créneau personnel supprimé",
    "staff_personal_slot_refused": "Accès refusé à un créneau personnel (hors de ses agendas)",
    # Catégories de l'agenda, couleur propre et rappel d'un élément (staff/categories.py)
    "staff_category_added": "Catégorie de l'agenda ajoutée",
    "staff_category_updated": "Catégorie de l'agenda modifiée",
    "staff_category_deleted": "Catégorie de l'agenda supprimée",
    "staff_item_look_saved": "Catégorie, couleur ou rappel d'un élément de l'agenda enregistré",
    "availability_refused": "Accès refusé aux disponibilités",
    "availability_rate_limited": "Disponibilités : trop de modifications en peu de temps",
    "availability_duration_changed": "Durée des rendez-vous d'un professeur modifiée",
    "availability_weekly_added": "Horaires habituels ajoutés",
    "availability_weekly_updated": "Horaires habituels modifiés",
    "availability_weekly_deleted": "Horaires habituels supprimés",
    "availability_open_added": "Créneaux ponctuels ou prioritaires ajoutés",
    "availability_open_updated": "Créneaux ponctuels ou prioritaires modifiés",
    "availability_open_deleted": "Créneaux ponctuels ou prioritaires supprimés",
    "availability_closure_created": "Fermeture ajoutée",
    "availability_closure_deleted": "Fermeture supprimée",
    # Fermeture déplacée ou étirée depuis l'agenda (staff/agenda_moves.py) : aucun rendez-vous annulé.
    "availability_closure_updated": "Fermeture déplacée ou changée de durée",
    # Rouvrir un créneau dans une fermeture, depuis l'agenda (views_availability.closure_reopen).
    "availability_closure_reopened": "Créneau rouvert dans une fermeture",
    # Fermeture de l'établissement, pour tous les professeurs (views_school_closure.py, MET-02).
    "availability_school_closure_created": "Fermeture de l'établissement ajoutée",
    "availability_school_closure_reopened": "Fermeture de l'établissement rouverte pour tous",
    "public_rate_limited": "Réservation en ligne : limite de débit atteinte",
    "public_honeypot": "Réservation en ligne refusée (envoi automatique d'un robot)",
    "public_antirobot_failed": "Réservation en ligne refusée (vérification anti-robot non faite)",
    "public_origin_refused": "Réservation en ligne refusée (formulaire envoyé depuis un autre site)",
    "admin_user_deleted": "Compte supprimé (jamais utilisé)",
    # Suppression définitive d'un compte désactivé (administration, views_accounts_delete.user_delete).
    "admin_account_deleted": "Compte supprimé",
    "mfa_phone_changed": "Téléphone de double authentification changé par l'agent",
    # Ancien lien avec Outlook (retiré en version 0.7.0-rc2 : plus aucun nouvel événement de ces types). Libellés
    # gardés pour que les anciens événements restent lisibles. Jamais l'adresse elle-même.
    "outlook_feed_created": "Adresse d'abonnement d'agenda créée",
    "outlook_feed_renewed": "Adresse d'abonnement d'agenda changée (l'ancienne ne fonctionne plus)",
    "outlook_feed_revoked": "Lien avec Outlook coupé (l'adresse d'abonnement ne fonctionne plus)",
    "outlook_feed_updated": "Contenu de l'abonnement d'agenda modifié",
    "calendar_feed_rate_limited": "Abonnement d'agenda : trop de lectures en peu de temps",
}

# Libellés propres à un événement, quand la même clé n'a pas le même sens ailleurs (« bookings » vaut « rendez-vous
# anonymisés » pour la purge, « rendez-vous » pour un effacement à la demande).
EVENT_DETAIL_LABELS = {
    # Adresse IP qui atteint la limite des échecs de connexion (accounts/ip_limits.py, constat d'audit AUT-03).
    "ip_limit_reached": {"limit": "Limite des échecs", "window": "Fenêtre (secondes)"},
    # Déplacement fait avec la case « Prévenir la famille » décochée (valeur « non »).
    "staff_booking_moved": {
        "family_notified": "Famille prévenue par e-mail",
        # Case décochée, mais un e-mail à la famille attendait encore dans la file : il part au nouvel horaire.
        "family_email_refreshed": "E-mail en attente envoyé à la famille avec le nouvel horaire",
    },
    "staff_booking_duration_changed": {
        "family_notified": "Famille prévenue par e-mail",
        "family_email_refreshed": "E-mail en attente envoyé à la famille avec le nouvel horaire",
    },
    "purge_data": {
        "bookings": "Rendez-vous anonymisés",
        "events": "Lignes d'historique réduites ou effacées",
        "links": "Liens personnels supprimés",
        "family_emails": "E-mails aux familles supprimés",
        "security_events": "Entrées du journal de sécurité supprimées",
        "rate_limits": "Compteurs de limitation supprimés",
        "challenges": "Défis anti-robot expirés supprimés",
        "old_emails": "Anciens e-mails de la file supprimés",
        "access_logs": "Entrées du journal des consultations supprimées",
        "blocked_addresses": "Adresses débloquées",
        "personal_slots": "Créneaux personnels de l'agenda supprimés",
        "exceptions": "Fermetures et créneaux ponctuels supprimés",
        "held_for_requests": "Rendez-vous gardés (demande de la famille en attente)",
        "reinforced": "Anciennes anonymisations reprises (référence, dates, historique)",
    },
    "mail_queue_neutralized": {"count": "E-mails annulés"},
    "personal_links_reissued": {
        "new_link_emails": "Rendez-vous confirmés : nouveau lien envoyé",
        "confirmation_requests": "Réservations en attente : nouvelle demande de confirmation",
        "without_email": "Liens réémis sans adresse e-mail (rien envoyé)",
        "revoked_by_staff": "Rendez-vous au lien révoqué par un agent (laissés tels quels)",
        "already_reissued": "Rendez-vous déjà servis avant une reprise (laissés tels quels)",
        "changed_meanwhile": "Rendez-vous changés pendant l'opération (laissés tels quels)",
        "other_links_revoked": "Rendez-vous passés ou annulés : lien révoqué sans envoi",
        "failed": "Rendez-vous en échec",
    },
    "security_log_exported": {
        "kind": "Type d'événement",
        "account": "Compte",
        "ip": "Adresse IP",
        "from_day": "Du",
        "to_day": "Au",
    },
    "login_alert_seen": {
        "window_start": "Échecs comptés depuis",
        "failures": "Échecs de connexion",
        "accounts": "Comptes visés",
        "addresses": "Adresses IP",
        "unknown": "Essais sur des adresses inconnues",
    },
    # « Retirer de la réservation » / « Remettre dans la réservation » (nom 11) ; « Retirer du formulaire » (nom 13).
    "admin_teacher_activation": {"active": "Réservation ouverte"},
    "admin_list_item_activation": {"active": "Proposé dans le formulaire"},
    # Fiche d'un instrument ou d'une classe : son « active » (dans « changes ») n'est pas l'état d'un professeur.
    "admin_list_item_updated": {"active": "Proposé dans le formulaire"},
    # Plages hebdomadaires : « rule » est le numéro de la plage (ailleurs, une règle de la liste de blocage).
    "availability_weekly_added": {"rule": "Horaire n°"},
    "availability_weekly_updated": {"rule": "Horaire n°"},
    "availability_weekly_deleted": {"rule": "Horaire n°"},
}

# Instants enregistrés en ISO 8601 (ouvertures, fermetures) : affichés en heure de Paris, « 11/11/2026 10:00 ».
MOMENT_KEYS = frozenset({"starts_at", "ends_at"})

# Champs d'un rendez-vous modifiés par un agent (« fields » de staff_booking_updated), écrits en français. La valeur
# elle-même n'est jamais au journal (une réponse « examen », par exemple, reste sur le rendez-vous).
BOOKING_FIELD_LABELS = {
    "student_last_name": "nom de l'élève",
    "student_first_name": "prénom de l'élève",
    "instrument": "instrument",
    "class_name": "classe",
    "email": "adresse e-mail",
    "phone": "téléphone",
    "priority_answer": "réponse à la question du créneau prioritaire",
    # Créneau personnel (staff_personal_slot_updated) : le titre et la note eux-mêmes ne sont jamais au journal.
    "title": "titre",
    "note": "note",
    "starts_at": "début",
    "ends_at": "fin",
    "blocks_bookings": "blocage des réservations",
    # Catégorie et couleur propre d'un élément de l'agenda (version 0.6.0).
    "category": "catégorie",
    "color": "couleur",
}

# Ordre d'affichage des sous-clés d'une valeur composée (le journal, en base, ne garde pas l'ordre d'écriture) :
# début avant fin, jour avant les heures, réglages prioritaires à la fin. Les autres sous-clés suivent, dans leur ordre.
NESTED_ORDER = (
    "weekday", "start", "end", "valid_from", "valid_until",
    "starts_at", "ends_at", "duration", "priority", "priority_reason", "replace_hours", "blocks_bookings",
)

# Détails affichés dans cet ordre, quel que soit l'ordre relu en base (le reste de l'ordre ne change pas).
DISPLAY_PAIRS = (("before", "after"), ("starts_at", "ends_at"))

# Sous-clés d'une valeur composée (« Avant » et « Après » d'un horaire hebdomadaire ou d'une ouverture ponctuelle),
# écrites en français ; les autres sous-clés prennent le libellé de DETAIL_LABELS, ou restent telles quelles.
NESTED_LABELS = {
    "weekday": "Jour",
    "start": "Début",
    "end": "Fin",
    "valid_from": "Valable à partir du",
    "valid_until": "Valable jusqu'au",
}

DETAIL_LABELS = {
    "by": "Par",
    # Chantier 9 (constats d'audit AUT-10 et DRO-02).
    "hours": "Durée (heures)",
    "until": "Jusqu'au",
    "email_changed_at": "Adresse changée le",
    "email_changed_by": "Adresse changée par (numéro du compte)",
    "changes": "Changements",
    "path": "Adresse demandée",
    "profile": "Profil",
    "seen_as": "Pendant l'aperçu de",
    "role": "Rôle",
    "teacher": "Professeur",
    "name": "Nom",
    "item": "Valeur",
    "site_text": "Texte",
    "list": "Liste",
    "used": "Rendez-vous qui l'utilisent",
    "active": "Actif",
    "mail": "E-mail n°",
    "mail_kind": "Type d'e-mail",
    "direction": "Sens",
    "reason": "Raison",
    "migration": "Mise à jour",
    "account": "Compte n°",
    "scope": "Zone",
    "booking": "Rendez-vous n°",
    "all_teachers": "Tous les agendas",
    "perimeter": "Agendas choisis",
    "extra_managed": "Agendas gérés en plus",
    "contacts_scope": "Coordonnées des familles",
    "can_edit_texts": "Modifier les textes du site",
    "minutes": "Durée (minutes)",
    "failures": "Échecs",
    # Connexion par l'annuaire de la collectivité (section 13.1)
    "source": "Mode de connexion",
    "sessions_closed": "Sessions fermées",
    # Limite de sessions simultanées (accounts/sessions.py)
    "limit": "Limite de sessions",
    "closed": "Sessions fermées",
    "cause": "Cause",
    "step": "Étape",
    "problem": "Problème",
    "detail": "Précision",
    # Liste de blocage et annulation en masse (EF-23, EF-24)
    "entry": "Adresse bloquée n°",
    "rule": "Règle des adresses bloquées n°",
    "rule_kind": "Type de règle",
    "domain": "Domaine",
    "operation": "Annulation en masse n°",
    "cancelled": "Rendez-vous annulés",
    "skipped": "Rendez-vous non annulés",
    "family_notified": "Familles prévenues",
    "fraud": "Réservations frauduleuses",
    # Données personnelles (RGPD)
    "bookings": "Rendez-vous",
    "cancelled_future": "Rendez-vous à venir annulés",
    "request_number": "Numéro de la demande",
    "request_kind": "Demande de la famille",
    "notified": "E-mails envoyés à la famille",
    "teachers_notified": "E-mails envoyés aux professeurs",
    "notification_domain": "Domaine de la nouvelle adresse de notification",
    "unblocked": "Adresses débloquées",
    "search_by": "Recherche par",
    "receipt": "Reçu n°",
    "rows": "Lignes",
    "count": "Nombre",
    # Sécurité des comptes
    "remaining": "Codes de secours restants",
    "method": "Méthode",
    "context": "Page",
    "idle_minutes": "Délai d'inactivité (minutes)",
    # Ancien lien avec Outlook (retiré) : créneaux personnels compris dans l'abonnement d'agenda.
    "include_personal": "Créneaux personnels compris",
    "recovery_codes_deleted": "Codes de secours supprimés",
    "accounts": "Comptes",
    # Appareil reconnu (accounts/devices.py), clé de la double authentification (commande totp_key), connexion par le
    # compte Microsoft (accounts/views_oidc.py). Les valeurs restent des codes courts (« activation », « aud »…).
    "window": "Essais de l'appareil (quart d'heure)",
    "day": "Essais de l'appareil (jour)",
    "key": "Identifiant de la clé",
    "mfa_trusted": "Code de l'application dispensé (double authentification de Microsoft)",
    "purpose": "Objet",
    "expected": "Compte Microsoft attendu",
    "received": "Compte Microsoft reçu",
    "check": "Contrôle du jeton refusé",
    # Audit ux-agents#2 : détails des événements qui n'avaient pas de libellé.
    "action": "Action",
    "format": "Format",
    "via": "Depuis",
    "email_fp": "Empreinte de l'adresse saisie",
    "email_id": "E-mail n°",
    "attempts": "Tentatives",
    "error": "Erreur",
    "status": "Présence",
    "requested": "Rendez-vous demandés",
    "report": "Rapport n°",
    "shared": "Partagé",
    "fields": "Champs modifiés",
    "before": "Avant",
    "after": "Après",
    "closure": "Fermeture n°",
    # Libellé de repli : detail_lines écrit « Créneaux ponctuels n° » ou « Créneaux prioritaires n° » (opening_label).
    "opening": "Créneaux n°",
    "starts_at": "Début",
    "ends_at": "Fin",
    "cancel_bookings": "Rendez-vous annulés avec",
    # Fermeture de l'établissement (MET-02) et refus définitif d'un e-mail (MET-04).
    "periods": "Périodes fermées",
    "created": "Fermetures ajoutées",
    "already_closed": "Fermetures déjà en place gardées",
    "school_closure": "Fermeture de l'établissement",
    "deleted": "Fermetures retirées",
    "shortened": "Fermetures commencées arrêtées maintenant",
    "permanent": "Refus définitif du serveur",
    "new_link_sent": "Nouveau lien envoyé",
    "previous": "Ancien rendez-vous n°",
    "reminders": "Rappels marqués comme traités",
    "digests": "Récapitulatifs marqués comme traités",
    "added": "Domaines ajoutés",
    "removed": "Entrées retirées",
    "skipped_existing": "Déjà présents",
    "skipped_public": "Messageries grand public écartées",
    "skipped_invalid": "Lignes qui ne sont pas un domaine",
    "fingerprint": "Empreinte",
    "email": "Adresse e-mail",
    "sensitive": "Domaines mis de côté pour vérification",
    "left": "Domaines mis de côté laissés autorisés",
    # Créneaux prioritaires (core/services/priority.py)
    "priority": "Créneaux prioritaires",
    "priority_reason": "Proposés en priorité aux",
    "replace_hours": "Remplacement d'un «\u00a0Non\u00a0» par un élève prioritaire",
    "families_notified": "Familles prévenues d'une date limite repoussée",
    # Durée d'un rendez-vous propre à des horaires habituels ou à des créneaux ponctuels (version 0.7.0-rc2).
    "duration": "Durée d'un rendez-vous",
    # Agenda « comme Outlook » (version 0.6.0) : copie, série répétée chaque semaine, déplacement sans e-mail.
    "copied_from": "Copie de l'élément n°",
    "series_count": "Nombre de dates de la série concernées",
    "bookings_kept": "Rendez-vous déjà pris laissés en place",
    "closures_kept": "Parties de la fermeture gardées",
    "replaced": "Rendez-vous remplacé (identifiant)",
    "claim": "Demande prioritaire à confirmer par la famille",
    # Créneaux personnels de l'agenda
    "personal_slot": "Créneau personnel n°",
    "blocks_bookings": "Bloque les réservations",
    "bookings_under": "Rendez-vous déjà pris sur ce créneau, laissés en place",
    "claims_under": "Demandes prioritaires à confirmer sur ce créneau (n'aboutiront pas s'il bloque encore)",
    "over_personal_slot": "Placé sur un créneau personnel qui bloque les réservations",
    "minutes_before": "Durée avant (minutes)",
    "minutes_after": "Durée après (minutes)",
    "outside_hours": "En dehors des horaires du professeur",
    # Catégories de l'agenda
    "category": "Catégorie n°",
    "items_back_to_base": "Éléments revenus à leur catégorie de base",
    "item_kind": "Élément de l'agenda",
    "item_id": "Élément n°",
    "reminder": "Rappel de l'agent (minutes avant, 0\u00a0: aucun)",
    # Suppression définitive d'un compte
    "saved_reports": "Rapports enregistrés supprimés",
    "notification_email_removed": "Adresse de notification du professeur retirée de sa fiche",
}

# Valeurs codées de certains détails, écrites en clair (audit ux-agents#2 : « action : bulk_cancel » devient
# « Action : annulation en masse »). Une valeur absente de ces tables s'affiche telle quelle : un nom, un domaine ou
# une valeur nouvelle ne disparaissent jamais du journal.
DETAIL_VALUE_LABELS = {
    "action": {
        "bulk_cancel": "annulation en masse",
        "outlook": "lien avec Outlook",
        "create": "saisie d'un rendez-vous",
        "edit": "modification d'un rendez-vous",
        "move": "déplacement d'un rendez-vous",
        "move_target": "déplacement vers l'agenda d'un professeur qu'il ne gère pas",
        "cancel": "annulation d'un rendez-vous",
        "attendance": "présence",
        "link": "lien personnel de la famille",
        "notifications": "réglage des notifications d'un professeur",
        "personal_slot_add": "ajout d'un créneau personnel",
        "personal_slot_edit": "modification d'un créneau personnel",
        "personal_slot_delete": "suppression d'un créneau personnel",
        "agenda_actions": "actions sur l'agenda d'un professeur qu'il ne gère pas",
        "category_list": "catégories de l'agenda (compte en lecture seule)",
        "category_add": "ajout d'une catégorie de l'agenda",
        "category_edit": "modification d'une catégorie de l'agenda",
        "category_delete": "suppression d'une catégorie de l'agenda",
        "item_look": "catégorie, couleur ou rappel d'un élément de l'agenda",
        "agenda_move": "déplacement d'un élément de l'agenda",
        "agenda_move_target": "déplacement vers l'agenda d'un professeur qu'il ne gère pas",
        "agenda_copy": "copie d'un élément de l'agenda",
        "agenda_copy_target": "copie vers l'agenda d'un professeur qu'il ne gère pas",
    },
    "item_kind": {
        "booking": "rendez-vous",
        "personal": "créneau personnel",
        "opening": "créneaux ponctuels",
        "closure": "fermeture",
    },
    "reason": {
        "unknown_account": "aucun compte avec cette adresse",
        "inactive_account": "compte désactivé",
        "locked_account": "compte bloqué",
        "no_password_yet": "mot de passe pas encore choisi (invitation en attente)",
        "bad_password": "mot de passe incorrect",
        "not_ldap_account": "compte qui n'est pas relié à l'annuaire",
        "ldap_not_activated": "compte de l'annuaire pas encore activé",
        "ldap_bad_code": "code de double authentification incorrect",
        "ldap_replay": "code de double authentification déjà utilisé",
        "ldap_bad_recovery_code": "code de secours incorrect",
        "ldap_recovery_replay": "code de secours déjà utilisé",
        "ldap_bad_password": "mot de passe refusé par l'annuaire",
        "ldap_locked": "connexion par l'annuaire bloquée (trop de mots de passe refusés)",
        "ldap_unavailable": "annuaire injoignable",
        "ldap_not_found": "compte introuvable dans l'annuaire",
        "ldap_misconfigured": "configuration de l'annuaire fautive",
        "ldap_identity_mismatch": "identité différente dans l'annuaire",
        "ldap_service_rejected": "compte de service refusé par l'annuaire",
        "oidc_no_flow": "connexion Microsoft expirée (page restée ouverte trop longtemps)",
        "oidc_state": "connexion Microsoft expirée ou déjà utilisée",
        "oidc_provider_error": "erreur signalée par Microsoft",
        "oidc_provider_refused": "connexion refusée par Microsoft",
        "oidc_unknown_account": "compte Microsoft relié à aucun agent",
        "oidc_not_activated": "compte Microsoft pas encore activé",
        "oidc_identity_mismatch": "autre compte Microsoft que celui attendu",
        "oidc_unavailable": "service de connexion Microsoft injoignable",
        "oidc_misconfigured": "configuration de la connexion Microsoft fautive",
        "oidc_token_invalid": "jeton de connexion Microsoft refusé",
        "invalid": "code incorrect ou déjà utilisé",
        "replay": "code déjà utilisé",
        "limited": "trop de codes saisis",
        "enrollment": "activation de la double authentification",
        "regenerated": "nouveaux codes demandés par l'agent",
        # Fin d'un aperçu « Voir comme » (core/preview.py)
        "manual": "retour à son compte",
        "logout": "déconnexion",
        "duration": "30 minutes écoulées",
        "target": "compte ou profil qui ne peut plus être vu",
        "rights": "compte qui n'est plus administrateur",
    },
    "scope": {
        "login": "connexion",
        "login-email": "connexion (même adresse)",
        "password-change": "changement de mot de passe",
        "reset": "mot de passe oublié",
        "link": "lien de compte non valable",
        "mfa": "code de double authentification",
        "phone-activation": "activation du téléphone",
        "activation-mail": "e-mail d'activation",
        "ldap-activation": "activation d'un compte de l'annuaire",
        "oidc": "connexion Microsoft",
        "oidc-activation": "activation d'un compte Microsoft",
        "write": "modifications de rendez-vous",
        "create": "saisie de rendez-vous",
        "bulk": "annulation en masse",
        "bulk_hourly": "annulation en masse (limite par heure)",
        "consultation": "consultation des créneaux",
        "reservation": "réservation",
        "nouvel_envoi": "nouvel envoi de la demande de confirmation",
        "correction_adresse": "correction de l'adresse e-mail",
        # Ancien abonnement d'agenda pour Outlook (retiré) : limite par adresse IP, ou par adresse d'abonnement.
        "ip": "lectures depuis une même adresse IP",
        "abonnement": "lectures d'une même adresse d'abonnement",
    },
    "context": {
        "recovery_codes": "codes de secours",
        "export_all": "export complet des données",
        "erasure": "effacement de données personnelles",
        "access_extract": "extrait des données d'une personne",
        "admin_account": "droits d'administrateur ou toutes les coordonnées",
        "account_email": "changement d'adresse d'un compte",
        "invitation": "invitation",
        "phone_activation": "activation du téléphone",
        "password_link": "réinitialisation du mot de passe",
        "reset_mfa": "réinitialisation de la double authentification",
        "phone_change": "changement de téléphone",
        "delete_account": "suppression d'un compte",
    },
    "purpose": {
        "invitation": "invitation",
        "reset": "mot de passe oublié",
        "reset_cancel": "annulation d'une demande de mot de passe oublié",
        "mfa_activation": "activation du téléphone",
        "ldap_activation": "activation d'un compte de l'annuaire",
        "oidc_activation": "activation d'un compte Microsoft",
    },
    "method": {"recovery_code": "code de secours"},
    "format": {"json": "JSON", "csv": "CSV (tableur)"},
    "via": {"export_data": "commande lancée sur le serveur"},
    "direction": {"up": "vers le haut", "down": "vers le bas"},
    "list": {"instruments": "instruments", "classes": "classes"},
    "status": {value: str(label) for value, label in Booking.Status.choices},
    "mail_kind": MAIL_KIND_LABELS,
    "rule_kind": {"address": "adresse e-mail", "domain": "domaine"},
    "search_by": {"reference": "numéro de rendez-vous", "email": "adresse e-mail"},
    "request_kind": {
        "access": "copie de ses données",
        "rectification": "correction d'une information",
        "erasure": "effacement de ses données",
    },
}

FIELD_LABELS = {
    "email": "Adresse e-mail",
    "full_name": "Nom",
    "profile": "Profil",
    "description": "Pour qui",
    "role": "Rôle",
    "teacher": "Professeur associé",
    "all_teachers": "Tous les agendas",
    "perimeter": "Agendas choisis",
    "extra_managed": "Agendas gérés en plus",
    "contacts_scope": "Coordonnées des familles",
    "can_edit_texts": "Modifier les textes du site",
    "display_name": "Nom affiché",
    "discipline": "Discipline",
    "default_duration": "Durée d'un rendez-vous",
    "color": "Couleur",
    "active": "Réservation ouverte",
    "position": "Ordre",
    "notification_email": "E-mail de notification",
    "notify_each_event": "E-mail à chaque événement",
    "notify_daily_digest": "Récapitulatif quotidien",
    "digest_hour": "Heure du récapitulatif",
    "name": "Libellé",
    "text": "Texte affiché",
    "organization_name": "Nom de l'établissement",
    "service_name": "Nom du service",
    "contact_email": "E-mail de contact",
    "contact_phone": "Téléphone de contact",
    "booking_horizon_days": "Horizon de réservation (jours)",
    "max_active_bookings_per_email": "Rendez-vous à venir par e-mail",
    "family_cutoff_hours": "Délai limite famille (heures)",
    "booking_min_notice_hours": "Délai minimal avant un rendez-vous réservé en ligne (heures)",
    "reminder_hours": "Rappel (heures)",
    "retention_months": "Conservation des données (mois)",
    "personal_link_days": "Validité du lien personnel après le rendez-vous (jours)",
    "log_retention_months": "Conservation des journaux (mois)",
    "access_log_retention_months": "Conservation du journal des consultations (mois)",
    "privacy_notice": "Mentions RGPD",
    "embed_allowed_origins": "Sites autorisés à afficher la réservation",
    "notification_domains": "Domaines autorisés pour les notifications des professeurs",
    "staff_idle_minutes": "Déconnexion après inactivité (minutes)",
    "staff_max_sessions": "Sessions simultanées par agent",
    "require_email_confirmation": "Confirmation par e-mail des réservations",
    "confirmation_minutes": "Délai de confirmation (minutes)",
    "controller_name": "Responsable du traitement",
    "dpo_contact": "Contact du délégué à la protection des données",
    "blocklist_retention_months": "Conservation des adresses bloquées (mois)",
    "accessibility_status": "État de conformité (accessibilité)",
    "accessibility_date": "Date de la déclaration d'accessibilité",
    "accessibility_results": "Résultats de l'audit d'accessibilité",
    "accessibility_schema_url": "Schéma pluriannuel d'accessibilité",
    "accessibility_plan_url": "Plan d'action d'accessibilité",
    "accessibility_auditor": "Auditeurs de l'accessibilité",
    "accessibility_non_compliant": "Contenus non accessibles",
    "accessibility_test_environment": "Environnement de test de l'accessibilité",
    "accessibility_tools": "Outils d'évaluation de l'accessibilité",
    "accessibility_pages": "Pages vérifiées (accessibilité)",
    "auth_source": "Mode de connexion",
    "external_id": "Identifiant dans l'annuaire",
    "priority_replace_hours": "Délai de remplacement proposé (heures)",
    # Ancien lien avec Outlook (versions 0.6.0 à 0.7.0-rc1, retiré) : réglages des anciens événements du journal.
    "outlook_feed_enabled": "Abonnement d'agenda pour Outlook",
    "outlook_invitations_enabled": "Invitations jointes aux e-mails des professeurs",
    "outlook_student_names": "Nom de l'élève dans Outlook",
}

# Valeurs du mode de connexion (« local », « ldap »), écrites en clair dans le journal.
SOURCE_LABELS = dict(Source.choices)

MAX_VALUE_LENGTH = 200


def event_label(kind):
    return EVENT_LABELS.get(kind, kind)


def format_value(value):
    """Valeur d'un détail du journal, en texte court et lisible (le gabarit l'échappe)."""
    if value is None or value == "" or value == []:
        return "aucun"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (list, tuple)):
        text = ", ".join(format_value(item) for item in value)
    elif isinstance(value, dict):
        text = ", ".join(f"{key}\u00a0: {format_value(item)}" for key, item in value.items())
    else:
        text = str(value)
    return text if len(text) <= MAX_VALUE_LENGTH else text[: MAX_VALUE_LENGTH - 1] + "…"


def detail_value(key, value):
    """Valeur d'un détail, écrite en clair si c'est un code connu (DETAIL_VALUE_LABELS), sinon telle quelle.

    Une valeur composée (« Avant », « Après ») est écrite sous-clé par sous-clé, avec des libellés en français
    (NESTED_LABELS, DETAIL_LABELS). Début et fin (MOMENT_KEYS) : « 11/11/2026 10:00 », toujours en heure de Paris,
    quelle que soit la forme enregistrée (UTC dans les anciennes entrées). Délai de remplacement d'une ouverture
    prioritaire : « jusqu'à 48 heures avant le rendez-vous », ou « pas de remplacement ». Jour d'un horaire
    hebdomadaire : son nom.
    """
    if isinstance(value, dict):
        rank = {sub: position for position, sub in enumerate(NESTED_ORDER)}
        items = sorted(value.items(), key=lambda pair: rank.get(pair[0], len(NESTED_ORDER)))
        text = ", ".join(
            f"{NESTED_LABELS.get(sub, DETAIL_LABELS.get(sub, sub))}{NBSP}: {detail_value(sub, item)}"
            for sub, item in items
        )
        return text if len(text) <= MAX_VALUE_LENGTH * 2 else text[: MAX_VALUE_LENGTH * 2 - 1] + "…"
    if key in MOMENT_KEYS and isinstance(value, str):
        moment = timeutils.parse_iso_datetime(value)
        if moment is not None:
            return f"{timeutils.to_local(moment):%d/%m/%Y %H:%M}"
    if key == "fields" and isinstance(value, list) and all(isinstance(item, str) for item in value):
        return format_value([BOOKING_FIELD_LABELS.get(item, item) for item in value])
    if key == "replace_hours" and (value is None or isinstance(value, int)):
        return "pas de remplacement" if value is None else f"jusqu'à {priority.hours_text(value)} avant le rendez-vous"
    if key == "duration" and (value is None or isinstance(value, int)):
        return "durée habituelle du professeur" if value is None else f"{value}\u00a0minutes"
    if key == "weekday" and isinstance(value, int) and 0 <= value < len(timeutils.WEEKDAY_NAMES):
        return timeutils.WEEKDAY_NAMES[value].lower()
    if key in ("valid_from", "valid_until") and isinstance(value, str):
        day = timeutils.parse_iso_date(value)
        return f"{day:%d/%m/%Y}" if day is not None else value
    if isinstance(value, str):
        value = DETAIL_VALUE_LABELS.get(key, {}).get(value, value)
    return format_value(value)


def author_label(value, agent_names, by_name=""):
    """Nom de l'agent noté « by » : son nom actuel, ou « Prénom Nom (compte supprimé) » si son compte a été supprimé
    (nom recopié dans SecurityEvent.by_name). Sans nom recopié (compte disparu sans passer par la suppression de
    l'administration, ni par celle d'un professeur ajouté par erreur) : « agent n°… », comme avant."""
    if value in agent_names:
        return agent_names[value]
    return deleted_account_label(by_name) if by_name else f"agent n°{value}"


def opening_label(detail):
    """Libellé du numéro des créneaux d'un événement « availability_open_… » : « Créneaux prioritaires n° » ou
    « Créneaux ponctuels n° » (noms 1 et 2), d'après « priority » du détail (ajout, suppression) ou de « after »
    (modification). « Créneaux n° » si le détail ne le dit pas."""
    priority = detail.get("priority")
    if priority is None and isinstance(detail.get("after"), dict):
        priority = detail["after"].get("priority")
    if priority is None:
        return DETAIL_LABELS["opening"]
    return "Créneaux prioritaires n°" if priority else "Créneaux ponctuels n°"


def detail_lines(detail, agent_names, kind="", by_name=""):
    """Détail d'un événement sous forme de lignes « Libellé : valeur ».

    `kind` : type de l'événement, pour les libellés qui lui sont propres (EVENT_DETAIL_LABELS). `by_name` : nom
    recopié de l'auteur dont le compte a été supprimé (SecurityEvent.by_name)."""
    if not isinstance(detail, dict):
        return [format_value(detail)]
    labels = {**DETAIL_LABELS, **EVENT_DETAIL_LABELS.get(kind, {})}
    lines = []
    keys = list(detail)
    for earlier, later in DISPLAY_PAIRS:
        if earlier in keys and later in keys and keys.index(later) < keys.index(earlier):
            # Le journal, en base, ne garde pas l'ordre d'écriture : « Avant » avant « Après », le début avant la fin.
            first, second = keys.index(later), keys.index(earlier)
            keys[first], keys[second] = keys[second], keys[first]
    for key in keys:
        value = detail[key]
        if key == "changes" and isinstance(value, dict):
            for field, change in value.items():
                old = change.get("old") if isinstance(change, dict) else None
                new = change.get("new") if isinstance(change, dict) else change
                if field == "auth_source":
                    old, new = SOURCE_LABELS.get(old, old), SOURCE_LABELS.get(new, new)
                # Libellé propre à l'événement d'abord (EVENT_DETAIL_LABELS), puis libellé commun du champ.
                label = EVENT_DETAIL_LABELS.get(kind, {}).get(field) or FIELD_LABELS.get(field, field)
                if field == "external_id" and any(str(value).startswith(("oid:", "sub:")) for value in (old, new)):
                    label = "Identifiant du compte Microsoft"  # source « oidc » (docs/cadrage/06-connexion-oidc.md)
                lines.append(f"{label}{NBSP}: {format_value(old)} → {format_value(new)}")
        elif key == "by" and isinstance(value, int):
            lines.append(f"Par{NBSP}: {author_label(value, agent_names, by_name)}")
        elif key == "opening":
            lines.append(f"{opening_label(detail)}{NBSP}: {detail_value(key, value)}")
        elif key == "source" and isinstance(value, str) and value in SOURCE_LABELS:
            # Mode de connexion (« local », « ldap ») : écrit en clair.
            lines.append(f"{DETAIL_LABELS['source']}{NBSP}: {SOURCE_LABELS[value]}")
        elif key == "source" and value == "manual":
            # Origine d'une entrée de la liste de blocage (EF-24) : saisie par un administrateur…
            lines.append(f"Origine{NBSP}: saisie dans les adresses bloquées")
        elif key == "source" and isinstance(value, str) and value.startswith("operation:"):
            # … ou proposée après une annulation en masse (EF-23).
            lines.append(f"Origine{NBSP}: annulation en masse n°{value.removeprefix('operation:')}")
        elif key == "source" and value == "import":
            # Domaines bloqués par l'import d'un fichier (liste de blocage).
            lines.append(f"Origine{NBSP}: import d'un fichier")
        elif key == "source" and value in ("createadmin", "contact", "resetmfa", "serveur"):
            # Premier administrateur créé, coordonnées du conservatoire enregistrées (assistant d'installation) : en
            # ligne de commande sur le serveur.
            lines.append(f"Origine{NBSP}: commande lancée sur le serveur")
        elif key == "source":
            # Autre origine : ce n'est pas un mode de connexion, la valeur est affichée telle quelle.
            lines.append(f"Origine{NBSP}: {format_value(value)}")
        else:
            lines.append(f"{labels.get(key, key)}{NBSP}: {detail_value(key, value)}")
    return lines


def kind_choices():
    """Types d'événements présents dans le journal, par ordre alphabétique de leur libellé."""
    return sorted(((kind, event_label(kind)) for kind in security_kinds()), key=lambda choice: choice[1].lower())


def filtered_events(form):
    """Événements retenus par les filtres (du plus récent au plus ancien) ; aucun si les filtres sont invalides."""
    events = SecurityEvent.objects.select_related("user")
    if not form.is_valid():
        return events.none()
    data = form.cleaned_data
    if data["kind"] == LOGIN_FAILURES_CHOICE:
        # Les mêmes échecs que ceux de l'alerte de « À traiter » (sans les pannes : core.login_alerts.SYSTEM_REASONS).
        events = events.filter(pk__in=login_alerts.failures().values("pk"))
    elif data["kind"]:
        events = events.filter(kind=data["kind"])
    deleted = form.deleted_account()
    if deleted:
        # Compte supprimé : ses événements, sous le nom et l'adresse recopiés à la suppression, et ce qu'il a fait sur
        # d'autres comptes (auteur recopié dans by_name : seul le nom est gardé, un homonyme supprimé s'y mêlerait).
        events = events.filter(
            Q(user__isnull=True, user_name=deleted[0], user_email=deleted[1]) | Q(by_name=deleted[0])
        )
    elif data["compte"]:
        pk = int(data["compte"])
        events = events.filter(Q(user_id=pk) | Q(detail__by=pk))
    if data["ip"]:
        events = events.filter(ip=data["ip"])
    if data["du"]:
        events = events.filter(at__gte=timeutils.day_bounds(data["du"])[0])
    if data["au"]:
        events = events.filter(at__lt=timeutils.day_bounds(data["au"])[1])
    return events.order_by("-at", "-pk")


def agent_names_for(events):
    """Noms des agents cités dans « by » (un seul accès à la base pour toute la liste)."""
    author_ids = {
        event.detail["by"]
        for event in events
        if isinstance(event.detail, dict) and isinstance(event.detail.get("by"), int)
    }
    return dict(StaffUser.objects.filter(pk__in=author_ids).values_list("pk", "full_name"))


@administrator_required  # version 1.4.2 : pas pour le DPO (choix du propriétaire)
@require_safe
def security_log(request):
    form = SecurityFilterForm(request.GET, kind_choices=kind_choices())
    page_obj = Paginator(filtered_events(form), SECURITY_LOG_SIZE).get_page(request.GET.get("page"))
    events = list(page_obj)
    agent_names = agent_names_for(events)
    rows = [
        {
            "event": event,
            "label": event_label(event.kind),
            "lines": detail_lines(event.detail, agent_names, event.kind, event.by_name),
        }
        for event in events
    ]
    params = request.GET.copy()
    params.pop("page", None)
    return page(
        request,
        "administration/admin_security.html",
        "security",
        "Journal de sécurité",
        "Connexions, échecs, changements de droits et d'accès, du plus récent au plus ancien.",
        filter_form=form,
        rows=rows,
        page_obj=page_obj,
        query=params.urlencode(),
        filters=[(name, value) for name, value in params.items() if value],
        limit=SECURITY_LOG_SIZE,
        filtered=any(value for value in params.values()),
        export_max=SECURITY_EXPORT_MAX_ROWS,
        retention_months=SiteSettings.load().log_retention_months,
    )


SECURITY_EXPORT_HEADER = ["Date et heure", "Événement", "Compte concerné", "E-mail du compte", "Adresse IP", "Détails"]
# Au-delà, l'export est refusé : choisir une période plus courte (même limite que le journal des consultations).
SECURITY_EXPORT_MAX_ROWS = 50_000
# Au plus 10 exports par heure et par administrateur : le fichier contient des adresses IP et des noms d'agents.
SECURITY_EXPORTS_PER_HOUR = 10


@administrator_required  # comme la page : pas pour le DPO (chantier séparé)
@require_POST
def security_log_export(request):
    """Export CSV du journal de sécurité, avec les filtres de la page (enquête après incident, constat EXP-10).

    Le fichier contient des données personnelles (adresses IP des agents et des familles, noms et adresses e-mail des
    agents, numéros de rendez-vous) : réservé aux administrateurs, en POST avec jeton CSRF (un lien ne peut rien
    télécharger), borné en lignes et en nombre d'exports, jamais mis en cache, et noté dans le journal de sécurité
    (« security_log_exported », avec les filtres et le nombre de lignes) comme l'export du journal des consultations.
    Les cellules qui ressembleraient à une formule de tableur sont neutralisées (reports/csvutil.py)."""
    form = SecurityFilterForm(request.POST, kind_choices=kind_choices())
    back = reverse("administration:security")
    if not form.is_valid():
        messages.error(request, "Filtres invalides : corrigez-les sur la page avant d'exporter.")
        return redirect(back)
    query = {name: request.POST[name] for name in form.fields if request.POST.get(name)}
    if query:
        back = f"{back}?{urlencode(query)}"  # retour à la page, avec les mêmes filtres
    # Limite avant le comptage : des demandes répétées ne relancent pas sans fin un comptage du journal entier.
    if not security.allow(f"security-export:{request.user.pk}", SECURITY_EXPORTS_PER_HOUR, 3600):
        messages.error(request, "Trop d'exports en peu de temps. Patientez avant de réessayer.")
        return redirect(back)
    events = filtered_events(form)
    total = events.count()
    if total > SECURITY_EXPORT_MAX_ROWS:
        limit = f"{SECURITY_EXPORT_MAX_ROWS:,}".replace(",", NBSP)
        messages.error(request, f"Plus de {limit}\u00a0événements\u00a0: choisissez une période plus courte.")
        return redirect(back)
    data = form.cleaned_data
    # Compte filtré : son nom seulement (le détail est recopié dans le journal du système, envoyé au collecteur).
    deleted = form.deleted_account()
    if deleted:
        account = deleted_account_label(deleted[0])
    elif data["compte"]:
        account = StaffUser.objects.filter(pk=int(data["compte"])).values_list("full_name", flat=True).first() or ""
    else:
        account = ""
    filters = {
        "kind": form.choice_label("kind"),
        "account": account,
        "ip": data["ip"] or "",
        "from_day": data["du"].strftime("%d/%m/%Y") if data["du"] else "",
        "to_day": data["au"].strftime("%d/%m/%Y") if data["au"] else "",
    }
    # Journal d'abord : même si la fabrication du fichier échouait, la demande reste tracée.
    log(request, "security_log_exported", rows=total, **{key: value for key, value in filters.items() if value})
    agent_names = dict(StaffUser.objects.values_list("pk", "full_name"))
    rows = (
        [
            event.at,
            event_label(event.kind),
            event.account_label,
            event.account_email,
            event.ip or "",
            " | ".join(detail_lines(event.detail, agent_names, event.kind, event.by_name)),
        ]
        for event in events.iterator(chunk_size=2000)
    )
    name = csvutil.file_name("rendevo-journal-securite", timeutils.local_today().isoformat())
    return csvutil.csv_response(SECURITY_EXPORT_HEADER, rows, name)


@administrator_required
@require_POST
def login_alert_seen(request, pk):
    """« Marquer comme vu » l'alerte « échecs de connexion inhabituels » de l'onglet « À traiter » (constat EXP-10).

    Le journal de sécurité garde qui l'a vue, quand, et les nombres affichés à ce moment-là."""
    alert = get_object_or_404(LoginFailureAlert, pk=pk)
    now = timeutils.now()
    numbers = login_alerts.summary(alert, now)
    if login_alerts.mark_seen(alert, now):
        since = f"{timeutils.to_local(alert.window_start):%d/%m/%Y %H:%M}"
        log(request, "login_alert_seen", window_start=since, **numbers)
        messages.success(request, "Alerte marquée comme vue.")
    return redirect(return_url(request, reverse("administration:home")))
