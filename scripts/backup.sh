#!/usr/bin/env bash
# =============================================================================
# Rendevo — sauvegarde de la base PostgreSQL.
#
# Produit un fichier « pg_dump » au format personnalisé, daté (heure UTC), lisible par le
# seul utilisateur « resco » (0600), vérifié, puis applique la rétention.
#
# Utilisation (le minuteur resco-backup.timer l'appelle chaque heure) :
#     backup.sh                         type automatique : « quotidienne » pour la première
#                                       sauvegarde de la journée (UTC), sinon « horaire »
#     backup.sh --type manuelle         sauvegarde à la demande (avant une intervention)
#     backup.sh --type avant-maj        sauvegarde préalable à une mise à jour (upgrade.sh)
#     backup.sh --dir /autre/dossier    autre dossier de destination
#
# Rétention (modifiable dans /etc/resco/resco.env) :
#     RESCO_BACKUP_KEEP_HOURLY=48   sauvegardes horaires conservées (2 jours)
#     RESCO_BACKUP_KEEP_DAILY=35    sauvegardes quotidiennes conservées (5 semaines)
#     RESCO_BACKUP_KEEP_OTHER=10    sauvegardes manuelles / avant mise à jour conservées
#     RESCO_BACKUP_MAX_AGE_DAYS     âge maximal (jours) des sauvegardes horaires et quotidiennes ; par défaut
#                                   RESCO_BACKUP_KEEP_DAILY (35) : aucune ne dépasse la durée annoncée aux familles,
#                                   même après des jours sans sauvegarde (serveur arrêté, panne)
#     RESCO_BACKUP_MAX_AGE_OTHER_DAYS=35  âge maximal des sauvegardes manuelles / avant mise à jour
#     RESCO_BACKUP_MIN_FREE_MB=500  espace libre minimal exigé avant de commencer
#
# Chaque jour (sauvegarde quotidienne), les bases mises de côté par une restauration depuis plus de 7 jours sont
# signalées dans le journal (resco-restore --nettoyer les supprime) : la purge et les sauvegardes ne les voient pas.
#
# Résultat : le chemin du fichier créé est écrit sur la sortie standard (les messages vont sur
# la sortie d'erreur, donc dans le journal systemd). Le code de sortie est différent de 0 au
# moindre problème : la supervision peut ainsi détecter un échec (systemctl is-failed
# resco-backup.service) ; le fichier « derniere-sauvegarde-ok » permet aussi de contrôler
# l'ancienneté de la dernière sauvegarde réussie.
#
# IMPORTANT : on sauvegarde avec pg_dump (copie cohérente, même base en service). Ne copiez
# JAMAIS le répertoire de données de PostgreSQL (/var/lib/postgresql) pendant qu'il tourne :
# la copie serait incohérente et probablement inutilisable.
# =============================================================================
# Exigences couvertes (référence interne, non affichée par --aide) : ENF-08.
set -Eeuo pipefail
umask 077

# readlink -f : le script peut être appelé par un lien (/usr/local/sbin/resco-*).
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"

# Lancé par root (à la main), le script se relance sous l'utilisateur « resco » : la connexion à
# PostgreSQL par socket Unix n'accepte que le rôle du même nom, et les sauvegardes lui appartiennent.
if [[ "$(id -u)" -eq 0 && "$RESCO_USER" != "root" ]] && getent passwd "$RESCO_USER" >/dev/null; then
    exec runuser -u "$RESCO_USER" -- "$(readlink -f "${BASH_SOURCE[0]}")" "$@"
fi

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

BACKUP_TYPE="auto"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --type)
            BACKUP_TYPE="${2:-}"
            shift 2
            ;;
        --dir)
            RESCO_BACKUP_DIR="${2:-}"
            shift 2
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) die "Option inconnue : $1 (voir --help)." ;;
    esac
done

case "$BACKUP_TYPE" in
    auto | horaire | quotidienne | manuelle | avant-maj) ;;
    *) die "Type de sauvegarde inconnu : « $BACKUP_TYPE » (auto, horaire, quotidienne, manuelle ou avant-maj)." ;;
esac

# Réglages : fichier de configuration s'il existe (sinon on se contente de l'environnement).
if [[ -r "$RESCO_ENV_FILE" ]]; then load_env_file "$RESCO_ENV_FILE"; fi
export_pg_environment
KEEP_HOURLY="${RESCO_BACKUP_KEEP_HOURLY:-48}"
KEEP_DAILY="${RESCO_BACKUP_KEEP_DAILY:-35}"
KEEP_OTHER="${RESCO_BACKUP_KEEP_OTHER:-10}"
# Âge maximal des sauvegardes « manuelle » et « avant-maj » (en jours) : sans cette borne elles survivraient
# des années tant que le nombre ne dépasse pas KEEP_OTHER, alors que les données personnelles ne doivent pas
# être conservées plus longtemps que la durée annoncée (registre RGPD).
MAX_AGE_OTHER_DAYS="${RESCO_BACKUP_MAX_AGE_OTHER_DAYS:-35}"
# Même borne d'âge pour les sauvegardes horaires et quotidiennes. Le nombre gardé (KEEP_*) ne suffit pas : après des
# jours sans sauvegarde, les plus anciennes resteraient au-delà de la durée annoncée. Par défaut, le nombre de
# quotidiennes en jours : rien ne change tant que la sauvegarde passe chaque jour.
MAX_AGE_DAYS="${RESCO_BACKUP_MAX_AGE_DAYS:-$KEEP_DAILY}"
MIN_FREE_MB="${RESCO_BACKUP_MIN_FREE_MB:-500}"
for value in "$KEEP_HOURLY" "$KEEP_DAILY" "$KEEP_OTHER" "$MIN_FREE_MB" "$MAX_AGE_OTHER_DAYS" "$MAX_AGE_DAYS"; do
    [[ "$value" =~ ^[0-9]+$ ]] || die "Réglage de rétention invalide : « $value » (nombre entier attendu)."
done
if [[ "$KEEP_HOURLY" -lt 1 || "$KEEP_DAILY" -lt 1 || "$KEEP_OTHER" -lt 1 || "$MAX_AGE_DAYS" -lt 1 ]]; then
    die "Les nombres de sauvegardes à conserver et leur âge maximal doivent être au moins égaux à 1."
fi

require_command pg_dump pg_restore sha256sum flock df

mkdir -p "$RESCO_BACKUP_DIR"
chmod 700 "$RESCO_BACKUP_DIR" 2>/dev/null || true

# Une seule sauvegarde à la fois (le verrou est libéré automatiquement à la fin du script).
exec 9>"$RESCO_BACKUP_DIR/.verrou"
if ! flock -n 9; then
    die "Une autre sauvegarde est déjà en cours."
fi

PARTIAL=""
cleanup() {
    if [[ -n "$PARTIAL" ]]; then rm -f -- "$PARTIAL" "$PARTIAL.liste"; fi
}
trap cleanup EXIT
trap 'log_error "La sauvegarde a échoué (ligne $LINENO). Aucune sauvegarde valide n'"'"'a été produite."' ERR

# --- 1. Type de la sauvegarde ----------------------------------------------------
TODAY_UTC="$(date -u +%Y%m%d)"
if [[ "$BACKUP_TYPE" == "auto" ]]; then
    if compgen -G "$RESCO_BACKUP_DIR/resco-${TODAY_UTC}T*-quotidienne.dump" >/dev/null; then
        BACKUP_TYPE="horaire"
    else
        BACKUP_TYPE="quotidienne"
    fi
fi

# --- 2. Espace disque --------------------------------------------------------------
AVAILABLE_MB="$(free_mb "$RESCO_BACKUP_DIR")"
if [[ "$AVAILABLE_MB" -lt "$MIN_FREE_MB" ]]; then
    die "Espace disque insuffisant dans $RESCO_BACKUP_DIR : ${AVAILABLE_MB} Mo libres, ${MIN_FREE_MB} Mo exigés."
fi

# --- 3. Copie de la base ------------------------------------------------------------
log_info "Sauvegarde ($BACKUP_TYPE) de la base « $PGDATABASE » vers $RESCO_BACKUP_DIR"
PARTIAL="$RESCO_BACKUP_DIR/.en-cours-$$.dump"
# --no-owner / --no-acl : la sauvegarde ne dépend pas du nom du rôle propriétaire, ce qui permet
# de la restaurer dans une autre base ou sur un autre serveur.
# --exclude-table-data : on ne sauvegarde JAMAIS les sessions (identifiants déjà validés par la double
# authentification : les rejouer après une restauration serait un risque), ni les compteurs de limitation de
# débit ni les défis anti-robot (éphémères), ni la trace des sessions ouvertes des agents (core_staffsession :
# appareil approximatif et adresse masquée, qui ne vivent pas plus que leur session). Les agents se reconnectent
# simplement après une restauration.
pg_dump --format=custom --no-owner --no-acl \
    --exclude-table-data=django_session --exclude-table-data=core_ratelimitbucket \
    --exclude-table-data=core_usedchallenge --exclude-table-data=core_staffsession --file "$PARTIAL"

# --- 4. Vérification d'intégrité ------------------------------------------------------
SIZE="$(stat -c %s "$PARTIAL")"
if [[ "$SIZE" -lt 1024 ]]; then
    die "Le fichier produit est anormalement petit ($SIZE octets) : sauvegarde rejetée."
fi
# pg_restore --list relit tout l'index du fichier : il échoue si le fichier est tronqué ou corrompu.
pg_restore --list "$PARTIAL" >"$PARTIAL.liste"
if ! grep -q 'TABLE DATA' "$PARTIAL.liste"; then
    die "La sauvegarde ne contient aucune donnée de table : rejetée."
fi
TABLES="$(grep -c 'TABLE DATA' "$PARTIAL.liste" || true)"

# --- 5. Nom définitif ---------------------------------------------------------------------
# L'horodatage est pris APRÈS la copie : il est donc postérieur à l'instantané de la base.
# restore.sh s'en sert comme « instant de la sauvegarde » pour neutraliser la file d'e-mails.
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FINAL="$RESCO_BACKUP_DIR/resco-$STAMP-$BACKUP_TYPE.dump"
if [[ -e "$FINAL" ]]; then die "Le fichier $FINAL existe déjà."; fi
mv -- "$PARTIAL" "$FINAL"
rm -f -- "$PARTIAL.liste"
PARTIAL=""
chmod 600 "$FINAL"
(cd "$RESCO_BACKUP_DIR" && sha256sum "$(basename "$FINAL")" >"$(basename "$FINAL").sha256")
chmod 600 "$FINAL.sha256"

# --- 6. Rétention --------------------------------------------------------------------------
# apply_retention <motif du type> <nombre à garder> : supprime les plus anciennes au-delà.
apply_retention() {
    local kind="$1" keep="$2" old
    while IFS= read -r old; do
        [[ -n "$old" ]] || continue
        log_info "Rétention : suppression de $(basename "$old")"
        rm -f -- "$old" "$old.sha256"
    done < <(find "$RESCO_BACKUP_DIR" -maxdepth 1 -type f -name "resco-*Z-$kind.dump" | sort -r | tail -n +"$((keep + 1))")
}
# apply_age_retention <motif du type> <jours> : supprime les sauvegardes plus vieilles que la limite. L'âge est lu
# dans le NOM du fichier (resco-AAAAMMJJTHHMMSSZ-type.dump) et non dans sa date de modification, qu'une copie
# ou une restauration peut changer.
apply_age_retention() {
    local kind="$1" days="$2" cutoff file base stamp epoch
    cutoff="$(date -u -d "-$days days" +%s)"
    while IFS= read -r file; do
        [[ -n "$file" ]] || continue
        base="$(basename "$file")"
        if [[ "$base" =~ ^resco-([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z- ]]; then
            stamp="${BASH_REMATCH[1]}-${BASH_REMATCH[2]}-${BASH_REMATCH[3]} ${BASH_REMATCH[4]}:${BASH_REMATCH[5]}:${BASH_REMATCH[6]}"
            epoch="$(date -u -d "$stamp" +%s 2>/dev/null || echo "$cutoff")"
            if [[ "$epoch" -lt "$cutoff" ]]; then
                log_info "Rétention (âge > $days jours) : suppression de $base"
                rm -f -- "$file" "$file.sha256"
            fi
        fi
    done < <(find "$RESCO_BACKUP_DIR" -maxdepth 1 -type f -name "resco-*Z-$kind.dump")
}
apply_retention horaire "$KEEP_HOURLY"
apply_retention quotidienne "$KEEP_DAILY"
apply_retention manuelle "$KEEP_OTHER"
apply_retention avant-maj "$KEEP_OTHER"
apply_age_retention manuelle "$MAX_AGE_OTHER_DAYS"
apply_age_retention avant-maj "$MAX_AGE_OTHER_DAYS"
# Après la création ET la vérification de la nouvelle sauvegarde : il en reste toujours au moins une.
apply_age_retention quotidienne "$MAX_AGE_DAYS"
apply_age_retention horaire "$MAX_AGE_DAYS"

# --- 6 bis. Bases mises de côté par une restauration (resco-restore), oubliées depuis plus de 7 jours ---------------
# Elles contiennent des données personnelles que la purge et les sauvegardes ne voient pas. Signalées une fois par jour
# (sauvegarde quotidienne), sans faire échouer la sauvegarde ; une erreur de lecture est ignorée.
if [[ "$BACKUP_TYPE" == "quotidienne" ]]; then
    SET_ASIDE="$(psql -X -At -d "$PGDATABASE" -c "SELECT string_agg(datname, ', ' ORDER BY datname) FROM (
            SELECT d.datname, coalesce(substring(shobj_description(d.oid, 'pg_database') from '([0-9]{4}-[0-9]{2}-[0-9]{2})')::date,
                                       to_date(substring(d.datname from '_avant_restauration_([0-9]{8})'), 'YYYYMMDD')) AS mis_de_cote
            FROM pg_database d
            WHERE d.datname <> current_database() AND NOT d.datistemplate
              AND (shobj_description(d.oid, 'pg_database') LIKE 'Rendevo : %' OR d.datname LIKE current_database() || '\_avant\_restauration\_%')
        ) b WHERE mis_de_cote < current_date - 7" 2>/dev/null || true)"
    if [[ -n "$SET_ASIDE" ]]; then
        log_warn "Base(s) mise(s) de côté par une restauration depuis plus de 7 jours : $SET_ASIDE. Elles contiennent des données personnelles : une fois la restauration vérifiée, supprimez-les avec  sudo resco-restore --nettoyer"
    fi
fi

# --- 7. Témoin de réussite pour la supervision -------------------------------------------------
printf '%s\n' "$STAMP" >"$RESCO_BACKUP_DIR/.derniere-sauvegarde-ok.tmp"
mv -f -- "$RESCO_BACKUP_DIR/.derniere-sauvegarde-ok.tmp" "$RESCO_BACKUP_DIR/derniere-sauvegarde-ok"

log_info "Sauvegarde terminée : $(basename "$FINAL") ($SIZE octets, $TABLES tables vérifiées)."
printf '%s\n' "$FINAL"
