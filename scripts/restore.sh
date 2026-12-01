#!/usr/bin/env bash
# =============================================================================
# Rendevo — restauration guidée d'une sauvegarde.
#
# Deux modes, à choisir explicitement :
#
#   restore.sh --nouvelle-base resco_essai /var/backups/resco/resco-...dump
#       Restaure dans une base NOUVELLE, à côté de la base en service, qui n'est pas touchée.
#       C'est le mode de l'exercice trimestriel de restauration (docs/exploitation/
#       sauvegarde-restauration.md) : on vérifie que la sauvegarde est exploitable.
#
#   restore.sh --remplacer /var/backups/resco/resco-...dump
#       Remplace la base de l'application par la sauvegarde (après un incident). L'application
#       est arrêtée, l'ancienne base est CONSERVÉE sous un autre nom (jamais supprimée par ce
#       script), la sauvegarde est restaurée, les migrations sont appliquées, la file d'e-mails
#       est neutralisée, les réservations en attente de confirmation reçoivent une nouvelle échéance,
#       la clé de la double authentification est contrôlée (avertissement si elle n'ouvre pas les
#       secrets de la sauvegarde), l'application est redémarrée et /sante est contrôlé.
#
#   restore.sh --nettoyer
#       Liste les bases mises de côté par ce programme (ancienne base gardée par --remplacer, bases d'essai de
#       --nouvelle-base), avec leur date, et propose de supprimer chacune : elles contiennent des données
#       personnelles que ni la purge ni les sauvegardes ne voient. La sauvegarde quotidienne signale celles qui ont
#       plus de 7 jours. La base de l'application n'est jamais proposée.
#
# Les bases créées ici sont, comme celle de l'installation, fermées à tout autre rôle que leur propriétaire.
#
# Options :
#   --incident-a "2026-10-15 08:30"  instant de l'incident, si vous le connaissez. Par défaut : MAINTENANT
#                                    (l'instant de la restauration), ce qui est le plus sûr : tout rappel ou
#                                    récapitulatif déjà parti avant ne sera pas renvoyé.
#   --oui                            ne pas demander de confirmation (déconseillé hors script).
#   --aide                           afficher cette aide.
#
# Pourquoi neutraliser la file d'e-mails : entre la sauvegarde et l'incident, l'ancien serveur a
# peut-être déjà envoyé des messages (confirmations, rappels) encore « en attente » dans la
# sauvegarde. Sans précaution, la base restaurée les enverrait une seconde fois aux familles.
# La commande neutralize_mail_queue annule ces messages.
#
# Pourquoi une nouvelle échéance (confirmation par e-mail) : une réservation confirmée
# après la sauvegarde est de nouveau « en attente » dans la base restaurée, échéance souvent
# passée. La commande extend_unconfirmed lui donne 24 heures AVANT que les minuteurs repartent ;
# sinon leur premier passage l'annulerait sans prévenir la famille, qui a reçu la confirmation.
#
# Doit être lancé en root sur le serveur. Prévoyez quelques minutes d'indisponibilité en
# mode --remplacer.
# =============================================================================
# Exigences couvertes (référence interne, non affichée par --aide) : ENF-08, EF-16 (file d'e-mails neutralisée), EF-27 (confirmation par e-mail).
set -Eeuo pipefail
umask 077

# readlink -f : le script peut être appelé par un lien (/usr/local/sbin/resco-*).
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

MODE=""
NEW_DB=""
INCIDENT_AT=""
DUMP=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --nouvelle-base)
            MODE="nouvelle"
            NEW_DB="${2:-}"
            shift 2
            ;;
        --remplacer)
            MODE="remplacer"
            shift
            ;;
        --nettoyer)
            MODE="nettoyer"
            shift
            ;;
        --incident-a)
            INCIDENT_AT="${2:-}"
            shift 2
            ;;
        --oui)
            RESCO_ASSUME_YES=1
            shift
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        -*) die "Option inconnue : $1 (voir --aide)." ;;
        *)
            [[ -z "$DUMP" ]] || die "Un seul fichier de sauvegarde peut être indiqué."
            DUMP="$1"
            shift
            ;;
    esac
done

[[ -n "$MODE" ]] || die "Choisissez un mode : --nouvelle-base NOM, --remplacer ou --nettoyer (voir --aide)."
[[ "$MODE" == "nettoyer" || -n "$DUMP" ]] || die "Indiquez le fichier de sauvegarde à restaurer (voir --aide)."
require_root
require_command pg_restore psql sha256sum date

# --- Réglages de l'application ------------------------------------------------------
load_env_file "$RESCO_ENV_FILE"
export_pg_environment
APP_DB="$PGDATABASE"
APP_ROLE="$PGUSER"
validate_identifier "$APP_DB"
validate_identifier "$APP_ROLE"

# Commentaire posé sur les bases mises de côté : il les fait reconnaître (--nettoyer, signalement de backup.sh) et
# garde leur date. Bases d'une version précédente, sans commentaire : reconnues à leur nom (<base>_avant_restauration_…).
SET_ASIDE_PREFIX="Rendevo : "
# set_aside_comment BASE TEXTE : pose le commentaire (TEXTE sans apostrophe).
set_aside_comment() {
    pg_admin -d postgres -c "COMMENT ON DATABASE \"$1\" IS '$SET_ASIDE_PREFIX$2 le $(date +%F)'" >/dev/null
}

# =============================================================================
# Mode 3 : nettoyage des bases mises de côté
# =============================================================================
if [[ "$MODE" == "nettoyer" ]]; then
    step "Bases mises de côté par les restaurations"
    LIST="$(pg_admin -d postgres -F '|' -c "SELECT d.datname, coalesce(shobj_description(d.oid, 'pg_database'), 'ancienne base mise de côté par une restauration'),
            pg_size_pretty(pg_database_size(d.datname))
        FROM pg_database d
        WHERE d.datname <> '$APP_DB' AND NOT d.datistemplate
          AND (shobj_description(d.oid, 'pg_database') LIKE '$SET_ASIDE_PREFIX%' OR d.datname LIKE '${APP_DB}\\_avant\\_restauration\\_%')
        ORDER BY d.datname")" || die "psql a échoué : impossible de lister les bases. Rien n'a été modifié."
    if [[ -z "$LIST" ]]; then
        log_info "Aucune base mise de côté : rien à supprimer."
        exit 0
    fi
    REMOVED=0
    # Liste lue par le descripteur 4 : l'entrée standard reste au clavier pour les questions.
    while IFS='|' read -r -u 4 name note size; do
        [[ -n "$name" && "$name" != "$APP_DB" ]] || continue
        validate_identifier "$name"
        log_info "Base « $name » ($size) : ${note#"$SET_ASIDE_PREFIX"}."
        if ask_yes_no "Supprimer la base « $name » (elle contient des données personnelles) ?" n; then
            pg_admin -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$name'" >/dev/null
            pg_admin -d postgres -c "DROP DATABASE \"$name\"" >/dev/null
            log_info "Base « $name » supprimée."
            REMOVED=$((REMOVED + 1))
        else
            log_info "Base « $name » gardée."
        fi
    done 4<<<"$LIST"
    log_info "$REMOVED base(s) supprimée(s). La base de l'application « $APP_DB » n'a pas été touchée."
    exit 0
fi

CURRENT="$(current_release)"
[[ -n "$CURRENT" ]] || die "Aucune version de l'application n'est installée ($RESCO_PREFIX/current est absent)."

# --- Contrôles du fichier de sauvegarde -------------------------------------------------
[[ -f "$DUMP" && -r "$DUMP" ]] || die "Fichier de sauvegarde introuvable ou illisible : $DUMP"
DUMP="$(readlink -f "$DUMP")"
step "Contrôle de la sauvegarde"
if [[ -f "$DUMP.sha256" ]]; then
    (cd "$(dirname "$DUMP")" && sha256sum --check --status "$(basename "$DUMP").sha256") ||
        die "L'empreinte SHA-256 du fichier ne correspond pas : le fichier est altéré ou incomplet."
    log_info "Empreinte SHA-256 conforme."
else
    log_warn "Pas de fichier .sha256 à côté de la sauvegarde : l'empreinte n'a pas pu être vérifiée."
fi
# Un utilisateur non root ne peut pas lire le fichier de toute façon (0600) : on lit donc en root,
# puis on lui passe le contenu sur l'entrée standard pour pg_restore (voir plus bas).
pg_restore --list "$DUMP" >/dev/null || die "pg_restore ne sait pas lire ce fichier : sauvegarde corrompue ?"
log_info "Fichier lisible : $(basename "$DUMP")"

if [[ -n "$INCIDENT_AT" ]]; then
    BEFORE_ISO="$(date -d "$INCIDENT_AT" +%Y-%m-%dT%H:%M:%S%:z 2>/dev/null)" ||
        die "Instant de l'incident illisible : « $INCIDENT_AT » (exemple : \"2026-10-15 08:30\")."
else
    # L'instant de la SAUVEGARDE serait trop ancien : les rappels et récapitulatifs partis entre la sauvegarde et
    # l'incident n'ont laissé aucune trace dans la base restaurée et seraient renvoyés. On prend donc « maintenant ».
    BEFORE_ISO="$(date +%Y-%m-%dT%H:%M:%S%:z)"
    log_warn "Instant de l'incident non indiqué : « maintenant » est utilisé. Les messages de confort (rappels,"
    log_warn "récapitulatifs) qui auraient dû partir pendant l'indisponibilité ne seront PAS envoyés ; les"
    log_warn "confirmations déjà enregistrées mais non envoyées sont aussi neutralisées (voir la documentation)."
fi
log_info "Instant utilisé pour neutraliser la file d'e-mails : $BEFORE_ISO"

# --- Fonctions de restauration ---------------------------------------------------------------
create_database() {
    local name="$1"
    validate_identifier "$name"
    pg_admin -d postgres -c "CREATE DATABASE \"$name\" OWNER \"$APP_ROLE\" ENCODING 'UTF8' TEMPLATE template0"
    # Comme à l'installation (deploy/install.sh) : personne d'autre que le propriétaire ne peut se connecter.
    pg_admin -d postgres -c "REVOKE CONNECT ON DATABASE \"$name\" FROM PUBLIC"
}

# Vrai si la base existe. Une ERREUR de psql (authentification, serveur arrêté) n'est PAS lue
# comme « la base n'existe pas » : le script s'arrête (sinon on pourrait écraser la mauvaise base).
database_exists() {
    local answer
    answer="$(pg_admin -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$1'")" ||
        die "psql a échoué : impossible de savoir si la base « $1 » existe. Rien n'a été modifié."
    [[ "$answer" == "1" ]]
}

# Version silencieuse pour le retour arrière : en cas d'erreur de psql, répond « non » sans arrêter.
database_present() {
    [[ "$(pg_admin -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$1'" 2>/dev/null)" == "1" ]]
}

# Restaure le fichier dans la base indiquée, en tant que propriétaire de l'application.
# --single-transaction : tout ou rien (une erreur ne laisse pas une base à moitié remplie).
# La sauvegarde contient aussi l'extension btree_gist de la contrainte anti-chevauchement :
# elle est recréée par pg_restore avec les droits du propriétaire de la base.
restore_into() {
    local db="$1"
    run_as_resco pg_restore --dbname="$db" --no-owner --no-acl --single-transaction --exit-on-error <"$DUMP"
}

post_restore() {
    local db="$1"
    step "Application des migrations (si la sauvegarde est plus ancienne que le code installé)"
    RESCO_DB_NAME="$db" manage_in "$CURRENT" migrate --noinput
    step "Neutralisation de la file d'e-mails avant $BEFORE_ISO"
    RESCO_DB_NAME="$db" manage_in "$CURRENT" neutralize_mail_queue --before "$BEFORE_ISO" --yes
    # Ici, avant le redémarrage des minuteurs (en fin de script) : voir l'en-tête. Un échec arrête la restauration
    # (et, avec --remplacer, remet l'ancienne base), comme celui de la neutralisation.
    step "Nouvelle échéance des réservations en attente de confirmation (24 heures)"
    RESCO_DB_NAME="$db" manage_in "$CURRENT" extend_unconfirmed --yes
    # La clé RESCO_TOTP_KEY n'est PAS dans la sauvegarde (elle est dans /etc/resco/resco.env) : avec une autre clé,
    # la restauration « réussit » et /sante répond, mais aucun agent ne peut plus entrer son code. On avertit sans
    # bloquer (la base restaurée reste utilisable : la bonne clé peut être remise ensuite). Dans un « if » : un échec
    # ne déclenche ni « set -e » ni le retour arrière de --remplacer.
    step "Contrôle de la clé de la double authentification (RESCO_TOTP_KEY)"
    if ! RESCO_DB_NAME="$db" manage_in "$CURRENT" totp_key; then
        TOTP_WARNING=1
        log_warn "$TOTP_WARNING_TEXT"
    fi
}

# Avertissement répété à la fin (sinon il se perd au milieu de la sortie des étapes suivantes).
TOTP_WARNING=0
TOTP_WARNING_TEXT="Secrets de double authentification illisibles dans la base restaurée (ou RESCO_TOTP_KEY absente) : \
RESCO_TOTP_KEY n'est pas la clé de cette sauvegarde. Remettez-la, ou mettez l'ancienne dans RESCO_TOTP_OLD_KEYS, puis \
redémarrez (docs/exploitation/configuration.md, §7). Sinon aucun agent concerné ne peut entrer son code."
remind_totp_warning() {
    if [[ "$TOTP_WARNING" == "1" ]]; then log_warn "$TOTP_WARNING_TEXT"; fi
}

systemctl_quiet() { systemctl "$@" 2>/dev/null || true; }

# =============================================================================
# Mode 1 : base nouvelle (exercice de restauration, contrôle d'une sauvegarde)
# =============================================================================
if [[ "$MODE" == "nouvelle" ]]; then
    validate_identifier "$NEW_DB"
    [[ "$NEW_DB" != "$APP_DB" ]] || die "Pour remplacer la base de l'application, utilisez --remplacer."
    ! database_exists "$NEW_DB" || die "La base « $NEW_DB » existe déjà : choisissez un autre nom ou supprimez-la."

    step "Restauration dans la base nouvelle « $NEW_DB » (la base « $APP_DB » n'est pas touchée)"
    if ! ask_yes_no "Créer la base « $NEW_DB » et y restaurer $(basename "$DUMP") ?" o; then
        die "Opération annulée."
    fi
    create_database "$NEW_DB"
    set_aside_comment "$NEW_DB" "base d’essai créée par resco-restore --nouvelle-base"
    if ! restore_into "$NEW_DB"; then
        pg_admin -d postgres -c "DROP DATABASE IF EXISTS \"$NEW_DB\"" || true
        die "La restauration a échoué : la base « $NEW_DB » a été supprimée. La sauvegarde est peut-être inutilisable."
    fi
    post_restore "$NEW_DB"

    step "Contrôle du contenu restauré"
    run_as_resco psql -X -d "$NEW_DB" -tA -F ' : ' -c \
        "SELECT 'rendez-vous', count(*) FROM core_booking
         UNION ALL SELECT 'comptes agents', count(*) FROM core_staffuser
         UNION ALL SELECT 'professeurs', count(*) FROM core_teacher
         UNION ALL SELECT 'e-mails en file', count(*) FROM core_outboundemail"
    log_info "Restauration réussie dans « $NEW_DB »."
    remind_totp_warning
    log_info "Une fois le contrôle terminé, supprimez la base d'essai :  sudo resco-restore --nettoyer"
    exit 0
fi

# =============================================================================
# Mode 2 : remplacement de la base de l'application
# =============================================================================
STAMP="$(date -u +%Y%m%d%H%M%S)"
OLD_DB="${APP_DB}_avant_restauration_${STAMP}"
validate_identifier "$OLD_DB"

cat >&2 <<EOF

ATTENTION — remplacement de la base de l'application

  Base actuelle      : $APP_DB
  Sera conservée sous : $OLD_DB (pour pouvoir revenir en arrière)
  Sauvegarde utilisée : $(basename "$DUMP")
  Conséquences       : l'application est ARRÊTÉE pendant l'opération ; les rendez-vous créés
                       après l'instant de la sauvegarde ne seront PAS dans la base restaurée.
EOF
if [[ "${RESCO_ASSUME_YES:-0}" != "1" ]]; then
    [[ -t 0 ]] || die "Aucun terminal : confirmation impossible (ajoutez --oui pour confirmer d'avance)."
    read -r -p 'Pour continuer, tapez le mot RESTAURER : ' answer
    [[ "$answer" == "RESTAURER" ]] || die "Opération annulée : aucune modification n'a été faite."
fi

OLD_RENAMED=0
NEW_CREATED=0
MAIN_PID=$$
# Retour arrière après un échec. IMPORTANT : « set -E » fait hériter ce piège aux sous-shells
# (manage_in en lance un) ; sans la garde ci-dessous, il s'exécuterait deux fois — une fois dans le
# sous-shell (dont les drapeaux ne remontent pas au parent) puis dans le parent — et supprimerait
# l'ancienne base remise en place. Seul le shell principal défait, une seule fois, selon l'ÉTAT RÉEL.
rollback_replace() {
    [[ "$BASHPID" == "$MAIN_PID" ]] || return 0
    trap - ERR
    log_error "Échec pendant la restauration : retour à l'état précédent."
    if [[ "$NEW_CREATED" == "1" ]]; then
        # On ne supprime la base restaurée (qui porte le nom de production) que si l'ancienne est bien
        # conservée à côté, ou s'il n'y avait pas d'ancienne base.
        if [[ "$OLD_RENAMED" == "0" ]] || database_present "$OLD_DB"; then
            pg_admin -d postgres -c "DROP DATABASE IF EXISTS \"$APP_DB\"" || true
        else
            log_error "L'ancienne base « $OLD_DB » est introuvable : « $APP_DB » n'est PAS supprimée par précaution."
        fi
    fi
    if [[ "$OLD_RENAMED" == "1" ]] && database_present "$OLD_DB" && ! database_present "$APP_DB"; then
        pg_admin -d postgres -c "ALTER DATABASE \"$OLD_DB\" RENAME TO \"$APP_DB\"" || true
        # Plus « mise de côté » : c'est de nouveau la base de l'application.
        pg_admin -d postgres -c "COMMENT ON DATABASE \"$APP_DB\" IS NULL" >/dev/null 2>&1 || true
    fi
    if database_present "$APP_DB" && ! database_present "$OLD_DB"; then
        [[ "$OLD_RENAMED" == "0" ]] || log_info "L'ancienne base a été remise en place sous le nom « $APP_DB »."
        systemctl_quiet start resco.service resco-scheduler.timer resco-purge.timer resco-backup.timer
    else
        log_error "État de la base à vérifier à la main : « $APP_DB » ou « $OLD_DB » (voir : runuser -u postgres -- psql -l)."
        log_error "Les services n'ont PAS été redémarrés."
    fi
}
trap rollback_replace ERR

step "Arrêt de l'application et des tâches planifiées"
systemctl_quiet stop resco-scheduler.timer resco-purge.timer resco-backup.timer
systemctl_quiet stop resco-scheduler.service resco-purge.service resco-backup.service
systemctl_quiet stop resco.service

step "Mise de côté de l'ancienne base"
if database_exists "$APP_DB"; then
    pg_admin -d postgres -c \
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$APP_DB' AND pid <> pg_backend_pid()" \
        >/dev/null
    pg_admin -d postgres -c "ALTER DATABASE \"$APP_DB\" RENAME TO \"$OLD_DB\""
    OLD_RENAMED=1
    set_aside_comment "$OLD_DB" "ancienne base mise de côté par resco-restore --remplacer"
    log_info "Ancienne base conservée sous le nom « $OLD_DB »."
fi

step "Création de la base et restauration"
create_database "$APP_DB"
NEW_CREATED=1
restore_into "$APP_DB"
post_restore "$APP_DB"
trap - ERR

step "Redémarrage"
systemctl_quiet start resco.service
systemctl_quiet start resco-scheduler.timer resco-purge.timer resco-backup.timer
if wait_health 30 2; then
    log_info "Restauration terminée : l'application répond."
else
    log_error "L'application ne répond pas correctement après la restauration."
    log_error "Consultez : journalctl -u resco.service -n 100. L'ancienne base est toujours disponible : $OLD_DB"
    exit 1
fi
log_info "Quand tout est vérifié (sous quelques jours : elle contient des données personnelles), supprimez l'ancienne base « $OLD_DB » :  sudo resco-restore --nettoyer"
log_info "N'oubliez pas de noter l'incident et de prévenir le délégué à la protection des données si des données personnelles sont concernées."
remind_totp_warning
