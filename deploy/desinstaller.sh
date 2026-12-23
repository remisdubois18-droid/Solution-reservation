#!/usr/bin/env bash
# =============================================================================
# Rendevo — désinstallation complète : l'application ET toutes ses données, pour repartir sur une base saine.
# IRRÉVERSIBLE.
#
# À lancer en root, depuis le dossier d'une archive décompressée (celle du kit) :
#     cd /root/kit-RESCO-<version>/serveur/resco-<version> && ./deploy/desinstaller.sh
#
# Supprime, après confirmation (taper le nom du site) :
#   - les services (application, tâches planifiées, purge, sauvegarde, contrôle de l'annuaire) ;
#   - la base PostgreSQL « resco » et son rôle : rendez-vous, familles, comptes des agents, journaux, e-mails… ;
#   - l'application (/opt/resco), les commandes resco-* et l'utilisateur système « resco » ;
#   - la configuration (/etc/resco : clés, mots de passe du relais d'envoi et du compte de service de l'annuaire) ;
#   - les journaux et dossiers de travail des mises à jour ;
#   - le site nginx « resco », ses fichiers (snippets, page de maintenance, refus des noms inconnus) et ses journaux ;
#   - la ligne du contrôleur de l'annuaire écrite dans /etc/hosts par l'assistant.
# Garde :
#   - les sauvegardes du serveur (/var/backups/resco, passées à root) : ce sont les dernières copies des données sur
#     ce serveur. Elles ne sont plus purgées automatiquement ; une réinstallation les reprend (et les purge de nouveau
#     après leur durée). Pour les supprimer aussi : --supprimer-sauvegardes, avec une seconde confirmation ;
#   - le certificat (/etc/ssl/resco, ou celui de Let's Encrypt), réutilisé par la réinstallation ; un certificat
#     temporaire est supprimé (la réinstallation en crée un neuf) ;
#   - la clé de confiance des livraisons signées (/etc/resco/signataires-autorises), si la DSI l'a installée ;
#   - ce qui protège le serveur avec ou sans l'application : pare-feu, heure synchronisée, mises à jour de sécurité
#     automatiques, durée maximale du journal système (il contient encore des adresses IP notées par l'application :
#     elles s'effacent ainsi d'elles-mêmes) ; les paquets Debian (PostgreSQL, nginx, Python) ;
#   - les réglages SANS secret (nom du site, relais de la DSI, réseaux, certificat, relais d'envoi sans son mot de
#     passe, annuaire sans le mot de passe du compte de service, réglages ajoutés à la main ; jamais l'adresse
#     ni le nom du premier administrateur)
#     dans /root/rendevo-reglages-gardes.conf, et le certificat de l'autorité de l'annuaire dans
#     /root/rendevo-annuaire-ca.pem : deploy/assistant.sh les propose pour réinstaller sans tout retaper, sauf les
#     mots de passe ;
#   - les copies faites hors du serveur (resco-copie-hors-serveur, copies de la DSI) et le journal de l'assistant
#     (/root/resco-assistant-*.log, sans mot de passe).
#
# Options :
#   --supprimer-sauvegardes  supprime AUSSI les sauvegardes du serveur (/var/backups/resco) : seconde confirmation
#                            (taper « SUPPRIMER LES SAUVEGARDES »). Faire d'abord une copie hors du serveur
#                            (resco-copie-hors-serveur --pour root) si les données doivent être gardées. Relancé
#                            après une désinstallation, supprime les sauvegardes qui restent
#   --garder-sauvegardes     ne supprime pas /var/backups/resco (c'est le comportement par défaut)
#   --supprimer-certificat   supprime aussi le certificat (/etc/ssl/resco, et celui de Let's Encrypt pour ce site)
#   --ne-rien-garder         n'écrit pas les réglages gardés (et supprime ceux qui existent), ni la clé de confiance
#   --reglages-seulement F   NE SUPPRIME RIEN : écrit seulement dans F les réglages sans secret de l'installation en
#                            place (utilisé par deploy/assistant.sh, qui les propose quand on le relance)
#   --aide                   affiche cette aide
#
# Guide pas à pas : docs/exploitation/repartir-de-zero.md ; détail : docs/exploitation/desinstallation.md.
# =============================================================================
set -Eeuo pipefail
umask 077

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$DEPLOY_DIR/../scripts/lib/common.sh"
# shellcheck source=scripts/lib/release.sh
. "$DEPLOY_DIR/../scripts/lib/release.sh"
# shellcheck source=scripts/lib/frontal.sh
. "$DEPLOY_DIR/../scripts/lib/frontal.sh"

# Emplacements (modifiables par variable d'environnement pour les essais : scripts/tests/test_desinstaller.sh).
NGINX_DIR="${RESCO_NGINX_DIR:-/etc/nginx}"
NGINX_LOG_DIR="${RESCO_NGINX_LOG_DIR:-/var/log/nginx}"
TLS_DIR="${RESCO_TLS_DIR:-/etc/ssl/resco}"
LETSENCRYPT_DIR="${RESCO_LETSENCRYPT_DIR:-/etc/letsencrypt}"
HOSTS_FILE="${RESCO_HOSTS_FILE:-/etc/hosts}"
NFT_FILE="${RESCO_NFT_FILE:-/etc/nftables.conf}"
TIMESYNCD_FILE="${RESCO_TIMESYNCD_FILE:-/etc/systemd/timesyncd.conf.d/resco.conf}"
APT_AUTO_FILE="${RESCO_APT_AUTO_FILE:-/etc/apt/apt.conf.d/20auto-upgrades}"
# (Relance de l'application après les mises à jour des paquets : APT_RELANCE_FILE, scripts/lib/common.sh ; retirée
# avec l'application.)
MAJ_WORK="${RESCO_MAJ_WORK:-/var/lib/resco-mise-a-jour}"
MAJ_LOG_DIR="${RESCO_MAJ_LOG_DIR:-/var/log/resco-mise-a-jour}"
LIEUX_DES_KITS="${RESCO_LIEUX_DES_KITS:-/root /home}"
SIGNATAIRES="$RESCO_ETC/signataires-autorises"
# Marques écrites par deploy/assistant.sh (mêmes textes : le test le vérifie).
HOSTS_MARK="# Rendevo : contrôleur de l'annuaire (deploy/assistant.sh)"
# Seconde confirmation, exigée pour supprimer aussi les sauvegardes du serveur (constat EXP-11 de l'audit du 21/12/2026).
CONFIRMATION_SAUVEGARDES="SUPPRIMER LES SAUVEGARDES"
NFT_MARK="# Pare-feu écrit par deploy/assistant.sh (Rendevo)"

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

# reglage NOM : la valeur de NOM dans resco.env, lue comme l'application la lit (vide si absente).
reglage() {
    [[ -r "$RESCO_ENV_FILE" ]] || return 0
    (unset "$1"; load_env_file "$RESCO_ENV_FILE" >/dev/null 2>&1; printf '%s' "${!1:-}")
}

# nom_du_site : le nom du site (RESCO_SITE_URL sans https:// ni port), ou rien.
nom_du_site() {
    local url
    url="$(reglage RESCO_SITE_URL)"
    url="${url#*://}"
    url="${url%%/*}"
    printf '%s' "${url%%:*}"
}

# base_locale : 0 si la base est sur ce serveur (socket Unix, ou localhost).
base_locale() {
    case "$(reglage RESCO_DB_HOST)" in
        "" | /* | localhost | localhost.* | 127.* | ::1 | "[::1]") return 0 ;;
    esac
    return 1
}

# sql BASE REQUÊTE : une valeur lue dans la base (super-utilisateur PostgreSQL) ; rien si elle ne répond pas.
sql() {
    pg_admin -d "$1" -c "$2" 2>/dev/null || true
}

# bases_mises_de_cote BASE ROLE : bases de l'application restées après une restauration (ancienne base mise de côté par
# « resco-restore --remplacer », base d'essai de « --nouvelle-base »), une par ligne. Mêmes repères que « resco-restore
# --nettoyer » (scripts/restore.sh) ; reconnues à leur seul commentaire, elles doivent aussi appartenir au rôle ROLE.
bases_mises_de_cote() {
    sql postgres "SELECT d.datname FROM pg_database d WHERE d.datname <> '$1' AND NOT d.datistemplate
        AND (d.datname LIKE '${1//_/\\_}\\_avant\\_restauration\\_%'
            OR (shobj_description(d.oid, 'pg_database') LIKE 'Rendevo : %' AND pg_get_userbyid(d.datdba) = '$2'))
        ORDER BY d.datname"
}

# certificat_auto_signe FICHIER : 0 pour un certificat temporaire (émetteur identique au sujet).
certificat_auto_signe() {
    [[ "$(openssl x509 -in "$1" -noout -subject 2>/dev/null | sed 's/^subject=//')" == \
        "$(openssl x509 -in "$1" -noout -issuer 2>/dev/null | sed 's/^issuer=//')" ]]
}

# site_letsencrypt FICHIER : 0 si le site nginx lit un certificat de Let's Encrypt (ligne active).
site_letsencrypt() {
    [[ -n "$1" ]] && grep -qE "^[[:space:]]*ssl_certificate[[:space:]]+$LETSENCRYPT_DIR/live/" "$1" 2>/dev/null
}

# email_letsencrypt : l'adresse donnée à Let's Encrypt pour les avis d'expiration (compte de certbot), ou rien.
email_letsencrypt() {
    local compte
    compte="$(find "$LETSENCRYPT_DIR/accounts" -name regr.json 2>/dev/null | head -n 1)"
    [[ -n "$compte" ]] || return 0
    python3 -I - "$compte" <<'PY' 2>/dev/null || true
import json, sys
contacts = json.load(open(sys.argv[1])).get("body", {}).get("contact", [])
print(next((c[len("mailto:"):] for c in contacts if c.startswith("mailto:")), ""))
PY
}

# reseaux_ssh : les réseaux d'où SSH est permis, dans le pare-feu écrit par l'assistant (« a,b »), ou rien.
reseaux_ssh() {
    grep -qF "$NFT_MARK" "$NFT_FILE" 2>/dev/null || return 0
    awk '/tcp dport 22 ip6? saddr \{/ { sub(/.*saddr \{[[:space:]]*/, ""); sub(/[[:space:]]*\}.*/, ""); print }' \
        "$NFT_FILE" | tr -d ' ' | paste -sd, -
}

# reseaux_supervision : les réseaux autorisés à lire /sante (hors le serveur lui-même), « a,b », ou rien.
reseaux_supervision() {
    {
        awk '/^[[:space:]]*allow[[:space:]]+[^;]+;/ { v = $2; sub(/;.*/, "", v); print v }' \
            "$NGINX_DIR/snippets/resco-supervision.inc" 2>/dev/null || true
        if [[ -r "$NGINX_DIR/snippets/resco-locations.inc" ]]; then
            nginx_sante_allows "$NGINX_DIR/snippets/resco-locations.inc" 2>/dev/null || true
        fi
    } | grep -vxE '127\.0\.0\.1|::1' | awk '!vu[$0]++' | paste -sd, -
}

# echeance_sauvegardes : date (JJ/MM/AAAA) à laquelle la plus ancienne sauvegarde du serveur atteint la durée de
# conservation annoncée aux familles (page « Confidentialité » : la plus longue des deux bornes d'âge de backup.sh, comme
# core/retention.py, backup_days), ou rien. L'âge est lu dans le nom du fichier, comme le fait backup.sh. À lire AVANT
# la suppression de resco.env. Sans l'application, plus rien ne purge les sauvegardes gardées : cette date dit avant
# quand les supprimer si l'application n'est pas réinstallée.
echeance_sauvegardes() {
    local jours autres fichier plus_ancienne=""
    jours="$(reglage RESCO_BACKUP_MAX_AGE_DAYS)"
    [[ "$jours" =~ ^[0-9]{1,5}$ ]] && ((10#$jours > 0)) || jours="$(reglage RESCO_BACKUP_KEEP_DAILY)"
    [[ "$jours" =~ ^[0-9]{1,5}$ ]] && ((10#$jours > 0)) || jours=35
    autres="$(reglage RESCO_BACKUP_MAX_AGE_OTHER_DAYS)"
    [[ "$autres" =~ ^[0-9]{1,5}$ ]] && ((10#$autres > 0)) || autres=35
    if ((10#$autres > 10#$jours)); then jours="$autres"; fi
    for fichier in "$RESCO_BACKUP_DIR"/resco-*Z-*.dump; do
        [[ "$(basename "$fichier")" =~ ^resco-([0-9]{8})T[0-9]{6}Z- ]] || continue
        if [[ -z "$plus_ancienne" || "${BASH_REMATCH[1]}" < "$plus_ancienne" ]]; then plus_ancienne="${BASH_REMATCH[1]}"; fi
    done
    [[ -n "$plus_ancienne" ]] || return 0
    date -u -d "$plus_ancienne + $((10#$jours)) days" '+%d/%m/%Y' 2>/dev/null || true
}

# coordonnees_conservatoire BASE : « e-mail|téléphone » de contact du conservatoire (Paramètres), ou rien.
coordonnees_conservatoire() {
    sql "$1" "SELECT contact_email, contact_phone FROM core_sitesettings WHERE id = 1"
}

# ecrire_reglages_gardes FICHIER BASE_LOCALE(0/1) : les réponses de l'assistant, sans aucun secret, d'après ce qui est
# installé ; le certificat de l'autorité de l'annuaire est copié à côté. Format : celui du fichier de réponses de
# l'assistant (deploy/assistant.sh --modele), plus les réglages supplémentaires RESCO_…=valeur.
ecrire_reglages_gardes() {
    local fichier="$1" base="$2" site site_nginx frontal contact cle autorite nom ip
    site="$(nom_du_site)"
    site_nginx="$(frontal_site_nginx || true)"
    frontal=""
    if [[ -n "$site_nginx" ]]; then frontal="$(frontal_adresses_relais "$site_nginx" | tr -d ' ')"; fi
    local tmp
    tmp="$(mktemp)"
    {
        cat <<EOF
# Réglages SANS secret gardés par deploy/desinstaller.sh le $(date '+%d/%m/%Y à %H:%M'), pour réinstaller Rendevo.
# deploy/assistant.sh les propose entre crochets (Entrée pour garder chacun) ; seuls les mots de passe sont à retaper.
# Aucun mot de passe ni aucune clé n'est écrit ici. Une fois la réinstallation réussie, l'assistant supprime ce fichier.
EOF
        printf 'DOMAINE=%s\n' "$site"
        if est_adresse_ip "$site"; then printf 'ESSAI_INTERNE=oui\n'; fi
        printf 'FRONTAL=%s\n' "$frontal"
        if grep -qF "$NFT_MARK" "$NFT_FILE" 2>/dev/null; then
            printf 'RESEAU_ADMIN=%s\nPARE_FEU=oui\n' "$(reseaux_ssh)"
        else
            printf 'PARE_FEU=non\n'
        fi
        printf 'RESEAU_SUPERVISION=%s\n' "$(reseaux_supervision)"
        if [[ -r "$TIMESYNCD_FILE" ]]; then
            printf 'SERVEURS_NTP=%s\n' "$(sed -n 's/^[[:space:]]*NTP[[:space:]]*=[[:space:]]*//p' "$TIMESYNCD_FILE" | head -n 1)"
        fi
        if grep -qE 'Unattended-Upgrade[[:space:]]+"1"' "$APT_AUTO_FILE" 2>/dev/null; then
            printf 'MISES_A_JOUR_AUTO=oui\n'
        else
            printf 'MISES_A_JOUR_AUTO=non\n'
        fi
        if [[ -z "$frontal" ]]; then
            if site_letsencrypt "$site_nginx"; then
                printf 'CERTIFICAT=letsencrypt\nLETSENCRYPT_EMAIL=%s\n' "$(email_letsencrypt)"
            elif [[ "$SUPPRIMER_CERTIFICAT" == "0" && -f "$TLS_DIR/fullchain.pem" && -f "$TLS_DIR/privkey.pem" ]] &&
                ! certificat_auto_signe "$TLS_DIR/fullchain.pem"; then
                printf 'CERTIFICAT=dsi\nCERTIFICAT_FULLCHAIN=%s\nCERTIFICAT_CLE=%s\n' \
                    "$TLS_DIR/fullchain.pem" "$TLS_DIR/privkey.pem"
            else
                printf 'CERTIFICAT=temporaire\n'
            fi
        fi
        if [[ -n "$(reglage RESCO_SMTP_HOST)" ]]; then
            printf 'MAIL_EXPEDITEUR=%s\nSMTP_HOTE=%s\nSMTP_PORT=%s\nSMTP_UTILISATEUR=%s\n' "$(reglage RESCO_MAIL_FROM)" \
                "$(reglage RESCO_SMTP_HOST)" "$(reglage RESCO_SMTP_PORT)" "$(reglage RESCO_SMTP_USER)"
        fi
        if [[ -n "$(reglage RESCO_LDAP_URI)" ]]; then
            autorite=""
            if [[ -r "$(reglage RESCO_LDAP_CA_FILE)" && "${COPIER_AUTORITE:-1}" == "1" ]]; then
                install -m 0644 -o root -g root "$(reglage RESCO_LDAP_CA_FILE)" "$RESCO_ANNUAIRE_GARDEE"
                autorite="$RESCO_ANNUAIRE_GARDEE"
            elif [[ -r "$(reglage RESCO_LDAP_CA_FILE)" ]]; then
                autorite="$(reglage RESCO_LDAP_CA_FILE)"
            fi
            nom="$(reglage RESCO_LDAP_URI)"
            nom="${nom#*://}"
            nom="${nom%%[:/]*}"
            # Sans ligne de l'assistant dans /etc/hosts (contrôleur trouvé par le DNS), grep ne trouve rien : ce n'est
            # pas une erreur, l'adresse reste vide.
            ip="$({ grep -F "$HOSTS_MARK" "$HOSTS_FILE" 2>/dev/null || true; } | awk -v n="${nom,,}" 'tolower($2) == n { print $1; exit }')"
            printf 'ANNUAIRE=oui\nANNUAIRE_ADRESSE=%s\nANNUAIRE_IP=%s\nANNUAIRE_AUTORITE=%s\nANNUAIRE_COMPTE=%s\n' \
                "$(reglage RESCO_LDAP_URI)" "$ip" "$autorite" "$(reglage RESCO_LDAP_BIND_DN)"
            printf 'ANNUAIRE_BASE=%s\nANNUAIRE_FILTRE=%s\nANNUAIRE_ATTRIBUT=%s\nANNUAIRE_SEUIL=%s\nANNUAIRE_FENETRE=%s\n' \
                "$(reglage RESCO_LDAP_BASE_DN)" "$(reglage RESCO_LDAP_USER_FILTER)" \
                "$(reglage RESCO_LDAP_LOGIN_ATTRIBUTE)" "$(reglage RESCO_LDAP_AD_LOCKOUT_THRESHOLD)" \
                "$(reglage RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES | grep -vx 0 || true)"
        else
            printf 'ANNUAIRE=non\n'
        fi
        # Jamais l'adresse ni le nom du premier administrateur : ils ne sont jamais pré-remplis à la réinstallation.
        contact=""
        if [[ "$base" == "1" ]]; then contact="$(coordonnees_conservatoire "$(reglage RESCO_DB_NAME | grep . || echo resco)")"; fi
        if [[ "$contact" == *"|"* ]]; then
            printf 'CONTACT_TELEPHONE=%s\nCONTACT_EMAIL=%s\n' "${contact#*|}" "${contact%%|*}"
        fi
        # Adresse publiée pour signaler une faille (/.well-known/security.txt, écrit par l'assistant) : proposée de
        # nouveau, avec sa date de validité (redemandée si elle est passée).
        if [[ -n "$(security_txt_champ Contact)" ]]; then
            printf 'SIGNALEMENT_CONTACT=%s\nSIGNALEMENT_EXPIRATION=%s\n' "$(security_txt_champ Contact | sed 's/^mailto://')" \
                "$(security_txt_champ Expires | cut -c1-10)"
        fi
        # Réglages ajoutés à la main dans resco.env (nom de la collectivité, durées des sauvegardes…), sans secret.
        printf '\n# Réglages supplémentaires, recopiés tels quels dans /etc/resco/resco.env après la réinstallation :\n'
        for cle in $(grep -oE '^[[:space:]]*RESCO_[A-Z0-9_]+[[:space:]]*=' "$RESCO_ENV_FILE" 2>/dev/null |
            tr -d ' =' | awk '!vu[$0]++'); do
            # La valeur que donne déjà le modèle du fichier (relais nginx local) n'est pas un réglage ajouté.
            if reglage_a_reprendre "$cle" && [[ -n "$(reglage "$cle")" ]] &&
                ! [[ "$cle" == RESCO_TRUSTED_PROXIES && "$(reglage "$cle")" == "127.0.0.1,::1" ]]; then
                printf '%s=%s\n' "$cle" "$(reglage "$cle")"
            fi
        done
        if [[ -n "$(reglage RESCO_OIDC_ISSUER)" ]]; then
            printf '\n# Connexion par le compte Microsoft : à régler de nouveau à la main, avec son secret '
            printf '(docs/exploitation/connexion-oidc.md).\n'
            for cle in RESCO_OIDC_ISSUER RESCO_OIDC_TENANT_ID RESCO_OIDC_CLIENT_ID RESCO_OIDC_PROXY RESCO_OIDC_TRUST_MFA; do
                if [[ -n "$(reglage "$cle")" ]]; then printf '#   %s=%s\n' "$cle" "$(reglage "$cle")"; fi
            done
        fi
    } >"$tmp"
    install -m 0600 -o root -g root "$tmp" "$fichier"
    rm -f -- "$tmp"
}

# reglages_en_place FICHIER : --reglages-seulement. Écrit les réglages sans secret de l'installation en place, comme
# avant une désinstallation, mais NE SUPPRIME RIEN et ne copie pas le certificat de l'autorité de l'annuaire (son
# chemin actuel est écrit). deploy/assistant.sh les propose entre crochets quand on le relance.
reglages_en_place() {
    local fichier="$1" db base=0
    [[ -r "$RESCO_ENV_FILE" ]] || die "Rendevo n'est pas installé ici ($RESCO_ENV_FILE absent) : aucun réglage à lire."
    db="$(reglage RESCO_DB_NAME)"
    db="${db:-resco}"
    validate_identifier "$db"
    if base_locale && [[ "$(sql postgres "SELECT 1 FROM pg_database WHERE datname = '$db'")" == "1" ]]; then base=1; fi
    COPIER_AUTORITE=0 ecrire_reglages_gardes "$fichier" "$base"
}

# Tout est dans main() : bash lit la fonction en entier avant de commencer, il peut donc supprimer /opt/resco même si
# le script est lancé depuis /opt/resco/current/deploy/.
main() {
    # Les sauvegardes du serveur sont GARDÉES par défaut (constat EXP-11) : les supprimer demande une option explicite
    # et une seconde confirmation.
    local garder_sauvegardes=1 option_sauvegardes="" garder_reglages=1 reglages_seulement=""
    SUPPRIMER_CERTIFICAT=0
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --reglages-seulement)
                [[ -n "${2:-}" ]] || die "--reglages-seulement attend un nom de fichier."
                reglages_seulement="$2"
                shift 2
                ;;
            --garder-sauvegardes | --supprimer-sauvegardes)
                if [[ -n "$option_sauvegardes" && "$option_sauvegardes" != "$1" ]]; then
                    die "--garder-sauvegardes et --supprimer-sauvegardes ne vont pas ensemble : choisir l'une des deux."
                fi
                option_sauvegardes="$1"
                if [[ "$1" == "--supprimer-sauvegardes" ]]; then garder_sauvegardes=0; else garder_sauvegardes=1; fi
                shift
                ;;
            --supprimer-certificat) SUPPRIMER_CERTIFICAT=1; shift ;;
            --ne-rien-garder) garder_reglages=0; shift ;;
            -h | --help | --aide) usage; exit 0 ;;
            *) die "Option inconnue : $1 (voir --aide)." ;;
        esac
    done
    require_root
    if [[ -n "$reglages_seulement" ]]; then
        reglages_en_place "$reglages_seulement"
        return 0
    fi
    cd /

    # --- Ce qui est installé -----------------------------------------------------------------------------------
    local site base=0 base_distante="" db role rdv="?" agents="?" demandes="0" nb_sauvegardes=0 elements=() element
    local site_nginx letsencrypt=0 temporaire=0 echeance="" autres_bases=() autre
    site="$(nom_du_site)"
    db="$(reglage RESCO_DB_NAME)"
    db="${db:-resco}"
    role="$(reglage RESCO_DB_USER)"
    role="${role:-resco}"
    validate_identifier "$db"
    validate_identifier "$role"
    site_nginx="$(frontal_site_nginx || true)"
    if site_letsencrypt "$site_nginx"; then letsencrypt=1; fi
    # Certificat temporaire (auto-signé, 30 jours) : rien à garder, la réinstallation en crée un neuf.
    if [[ -f "$TLS_DIR/fullchain.pem" ]] && certificat_auto_signe "$TLS_DIR/fullchain.pem"; then temporaire=1; fi

    if [[ -r "$RESCO_ENV_FILE" ]] && ! base_locale; then
        base_distante="$(reglage RESCO_DB_HOST)"
    elif [[ -n "${RESCO_PG_ADMIN_CMD:-}" ]] || command -v psql >/dev/null 2>&1; then
        if [[ -z "${RESCO_PG_ADMIN_CMD:-}" ]]; then systemctl start postgresql >/dev/null 2>&1 || true; fi
        if [[ "$(sql postgres "SELECT 1 FROM pg_database WHERE datname = '$db'")" == "1" ]]; then
            base=1
            rdv="$(sql "$db" 'SELECT count(*) FROM core_booking')"
            agents="$(sql "$db" 'SELECT count(*) FROM core_staffuser')"
            demandes="$(sql "$db" 'SELECT count(*) FROM core_familyrequest WHERE handled_at IS NULL')"
            elements+=("Base de données « $db » : ${rdv:-?} rendez-vous, ${agents:-?} compte(s) d'agents")
        fi
        while IFS= read -r autre; do
            [[ -n "$autre" ]] || continue
            validate_identifier "$autre"
            autres_bases+=("$autre")
            elements+=("Base laissée par une restauration « $autre » : $(sql "$autre" 'SELECT count(*) FROM core_booking') rendez-vous")
        done <<<"$(bases_mises_de_cote "$db" "$role")"
    fi
    if [[ -d "$RESCO_PREFIX" ]]; then
        elements+=("Application : $RESCO_PREFIX (versions : $(find "$RESCO_PREFIX/releases" -mindepth 1 -maxdepth 1 \
            -printf '%f\n' 2>/dev/null | sort | paste -sd ' ' -)) et les commandes resco-*")
    fi
    if [[ -d "$RESCO_ETC" && -n "$(find "$RESCO_ETC" -mindepth 1 ! -path "$SIGNATAIRES" -print -quit)" ]]; then
        elements+=("Configuration et clés : $RESCO_ETC")
    fi
    if [[ -d "$RESCO_BACKUP_DIR" ]]; then
        nb_sauvegardes="$(find "$RESCO_BACKUP_DIR" -maxdepth 1 -type f -name 'resco-*.dump' | wc -l)"
        echeance="$(echeance_sauvegardes)"
        if [[ "$garder_sauvegardes" == "0" ]]; then
            elements+=("Sauvegardes du serveur : $RESCO_BACKUP_DIR ($nb_sauvegardes copie(s), $(du -sh "$RESCO_BACKUP_DIR" | cut -f1))")
        fi
    fi
    if compgen -G "$RESCO_SYSTEMD_DIR/resco*" >/dev/null; then elements+=("Services systemd resco*"); fi
    if compgen -G "$NGINX_DIR/sites-available/resco*" >/dev/null || compgen -G "$NGINX_DIR/snippets/resco-*" >/dev/null; then
        elements+=("Site nginx « resco », ses fichiers et ses journaux")
    fi
    if grep -qF "$HOSTS_MARK" "$HOSTS_FILE" 2>/dev/null; then
        elements+=("Ligne du contrôleur de l'annuaire dans $HOSTS_FILE")
    fi
    if getent passwd "$RESCO_USER" >/dev/null 2>&1; then elements+=("Utilisateur système « $RESCO_USER »"); fi
    if [[ "$temporaire" == "1" ]]; then
        elements+=("Certificat temporaire : $TLS_DIR (la réinstallation en crée un neuf)")
    elif [[ "$SUPPRIMER_CERTIFICAT" == "1" && -d "$TLS_DIR" ]]; then
        elements+=("Certificat : $TLS_DIR")
    fi
    if [[ "$SUPPRIMER_CERTIFICAT" == "1" && "$letsencrypt" == "1" ]]; then
        elements+=("Certificat Let's Encrypt de $site")
    fi
    if [[ "$garder_reglages" == "0" ]]; then
        if [[ -f "$RESCO_REGLAGES_GARDES" ]]; then elements+=("Réglages gardés : $RESCO_REGLAGES_GARDES"); fi
        if [[ -f "$SIGNATAIRES" ]]; then elements+=("Clé de confiance des livraisons : $SIGNATAIRES"); fi
    fi

    if [[ ${#elements[@]} -eq 0 ]]; then
        log_info "Rien à désinstaller : Rendevo n'est pas (ou plus) installé sur ce serveur."
        if [[ -d "$RESCO_BACKUP_DIR" ]]; then
            log_info "Sauvegardes gardées : $RESCO_BACKUP_DIR ($nb_sauvegardes copie(s)) ; pour les supprimer : --supprimer-sauvegardes."
        fi
        exit 0
    fi

    printf '\n\033[1;31m  DÉSINSTALLATION COMPLÈTE DE RENDEVO%s\033[0m\n\n' "${site:+ ($site)}" >&2
    echo "  Sera supprimé DÉFINITIVEMENT :" >&2
    for element in "${elements[@]}"; do echo "    - $element" >&2; done
    echo >&2
    if [[ "$SUPPRIMER_CERTIFICAT" == "0" ]] && [[ ( -d "$TLS_DIR" && "$temporaire" == "0" ) || "$letsencrypt" == "1" ]]; then
        echo "  Gardé : le certificat, réutilisé par la réinstallation (--supprimer-certificat pour le supprimer aussi)." >&2
    fi
    echo "  Gardé : le pare-feu, l'heure synchronisée, les mises à jour de sécurité, la durée du journal système et les" >&2
    echo "  paquets Debian (PostgreSQL, nginx, Python) : ils protègent le serveur, avec ou sans l'application." >&2
    if [[ "$garder_sauvegardes" == "1" && -d "$RESCO_BACKUP_DIR" ]]; then
        echo "  Gardé : les sauvegardes du serveur, $RESCO_BACKUP_DIR ($nb_sauvegardes copie(s)) ; elles contiennent toutes" >&2
        echo "  les données et ne seront plus purgées automatiquement (--supprimer-sauvegardes pour les supprimer aussi)." >&2
        echo "  Les restaurer après une réinstallation demande aussi les clés de la copie hors du serveur (rendevo-cles-…)." >&2
        if [[ -n "$echeance" ]]; then
            echo "  Sans réinstallation, à supprimer au plus tard le $echeance (durée de conservation annoncée aux familles)." >&2
        fi
    fi
    if [[ "$garder_reglages" == "1" && -r "$RESCO_ENV_FILE" ]]; then
        echo "  Gardé : les réglages sans secret dans $RESCO_REGLAGES_GARDES (pour réinstaller sans tout retaper)." >&2
    fi
    if [[ "$garder_reglages" == "1" && -f "$SIGNATAIRES" ]]; then
        echo "  Gardé : la clé de confiance des livraisons signées ($SIGNATAIRES)." >&2
    fi
    echo >&2
    if [[ -n "$base_distante" ]]; then
        log_warn "La base de données est sur un autre serveur ($base_distante) : elle n'est PAS supprimée. Sa suppression revient à la DSI."
    fi
    if [[ "$demandes" =~ ^[0-9]+$ && "$demandes" -gt 0 ]]; then
        log_warn "Demandes des familles sur leurs données encore à traiter : $demandes (Administration, « Demandes des familles ») ; elles seront perdues."
    fi
    log_warn "Aucun retour possible. Les copies faites HORS du serveur (resco-copie-hors-serveur, copies de la DSI) ne sont pas touchées."
    if [[ "$garder_sauvegardes" == "0" && -d "$RESCO_BACKUP_DIR" ]]; then
        log_warn "Les sauvegardes du serveur seront supprimées aussi : ce sont les dernières copies des données sur ce serveur. Copie hors du serveur : $(copie_hors_serveur_etat || true)."
        if [[ -d "$RESCO_PREFIX/current" ]]; then
            log_warn "Si les données doivent être gardées (décision prise avec le délégué à la protection des données) : annuler, faire d'abord une copie chiffrée hors du serveur (resco-copie-hors-serveur --pour root), puis relancer."
        else
            # Relancé après une désinstallation : l'outil de copie et les clés ne sont plus sur le serveur.
            log_warn "Si les données doivent être gardées (décision prise avec le délégué à la protection des données) : annuler, copier les fichiers resco-*.dump de $RESCO_BACKUP_DIR hors du serveur, chiffrés (l'outil resco-copie-hors-serveur n'est plus installé), puis relancer."
        fi
    fi
    echo >&2

    local attendu="${site:-SUPPRIMER}" saisie
    read -r -p "Pour confirmer, tapez « $attendu » (autre chose = annuler) : " saisie || saisie=""
    saisie="$(printf '%s' "$saisie" | tr -d '\r' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
    if [[ "$saisie" != "$attendu" ]]; then
        log_info "Annulé : rien n'a été supprimé."
        exit 0
    fi
    if [[ "$garder_sauvegardes" == "0" && -d "$RESCO_BACKUP_DIR" ]]; then
        read -r -p "Pour supprimer AUSSI les sauvegardes du serveur, tapez « $CONFIRMATION_SAUVEGARDES » (autre chose = annuler) : " saisie || saisie=""
        saisie="$(printf '%s' "$saisie" | tr -d '\r' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
        if [[ "$saisie" != "$CONFIRMATION_SAUVEGARDES" ]]; then
            log_info "Annulé : rien n'a été supprimé (pour garder les sauvegardes, relancer sans --supprimer-sauvegardes)."
            exit 0
        fi
    fi

    # --- Réglages gardés pour réinstaller (avant de supprimer la configuration) -----------------------------------
    if [[ "$garder_reglages" == "1" && -r "$RESCO_ENV_FILE" ]]; then
        ecrire_reglages_gardes "$RESCO_REGLAGES_GARDES" "$base"
        log_info "Réglages sans secret gardés dans $RESCO_REGLAGES_GARDES (aucun mot de passe n'y est)."
    elif [[ "$garder_reglages" == "0" ]]; then
        rm -f -- "$RESCO_REGLAGES_GARDES" "$RESCO_ANNUAIRE_GARDEE"
    fi

    step "1/5 Arrêt des services"
    local unites=() unite
    for unite in "$RESCO_SYSTEMD_DIR"/resco*.service "$RESCO_SYSTEMD_DIR"/resco*.timer; do
        # Un gabarit (resco-alerte@.service) ne s'arrête pas par son nom : systemctl refuserait toute la commande.
        if [[ -e "$unite" && "$unite" != *@.service ]]; then unites+=("$(basename "$unite")"); fi
    done
    if [[ ${#unites[@]} -gt 0 ]]; then
        systemctl disable --now "${unites[@]}" >/dev/null 2>&1 || true
        systemctl stop "${unites[@]}" >/dev/null 2>&1 || true
    fi
    rm -rf -- "$RESCO_SYSTEMD_DIR"/resco*.service "$RESCO_SYSTEMD_DIR"/resco*.timer "$RESCO_SYSTEMD_DIR"/resco*.d
    # Liens d'activation laissés si systemd ne répondait pas (« disable » les retire d'habitude).
    find "$RESCO_SYSTEMD_DIR" -mindepth 2 -maxdepth 2 -path '*.wants/resco*' -type l -delete 2>/dev/null || true
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl reset-failed 'resco*' >/dev/null 2>&1 || true
    log_info "Services arrêtés et retirés."

    step "2/5 Site nginx"
    rm -f -- "$NGINX_DIR/sites-enabled/resco" "$NGINX_DIR/sites-enabled/$NGINX_UNKNOWN_NAMES"
    rm -f -- "$NGINX_DIR/sites-available/resco" "$NGINX_DIR/sites-available/resco."* \
        "$NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES" "$NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES."*
    rm -f -- "$NGINX_DIR/snippets/resco-"*
    rm -rf -- "$RESCO_NGINX_PAGES"
    rm -f -- "$NGINX_LOG_DIR/resco-"*
    if command -v nginx >/dev/null 2>&1 && systemctl is-active --quiet nginx 2>/dev/null; then
        if nginx -t >/dev/null 2>&1; then
            systemctl reload nginx || true
        else
            log_warn "nginx signale une erreur dans une autre configuration : « nginx -t » pour la voir."
        fi
    fi
    log_info "Site nginx retiré."

    step "3/5 Base de données"
    if [[ ${#autres_bases[@]} -gt 0 ]]; then
        for autre in "${autres_bases[@]}"; do
            pg_admin -d postgres -c "DROP DATABASE IF EXISTS \"$autre\" WITH (FORCE)" >/dev/null
            log_info "Base « $autre » supprimée (laissée par une restauration)."
        done
    fi
    if [[ "$base" == "1" ]]; then
        pg_admin -d postgres -c "DROP DATABASE IF EXISTS \"$db\" WITH (FORCE)" >/dev/null
        log_info "Base « $db » supprimée."
    elif [[ -n "$base_distante" ]]; then
        log_warn "Base sur un autre serveur ($base_distante) : non supprimée."
    else
        log_info "Aucune base « $db » sur ce serveur."
    fi
    if [[ "$base" == "1" || ${#autres_bases[@]} -gt 0 ]] &&
        ! pg_admin -d postgres -c "DROP ROLE IF EXISTS \"$role\"" >/dev/null 2>&1; then
        log_warn "Rôle PostgreSQL « $role » non supprimé (il possède encore autre chose)."
    fi

    step "4/5 Application, configuration et sauvegardes"
    rm -rf -- "$RESCO_PREFIX" "$RESCO_DATA" "$MAJ_WORK" "$MAJ_LOG_DIR"
    rm -f -- "$APT_RELANCE_FILE"
    if [[ -d "$RESCO_ETC" ]]; then
        if [[ "$garder_reglages" == "1" && -f "$SIGNATAIRES" ]]; then
            find "$RESCO_ETC" -mindepth 1 ! -path "$SIGNATAIRES" -delete
            chown root:root "$RESCO_ETC" "$SIGNATAIRES"
            log_info "Clé de confiance des livraisons gardée : $SIGNATAIRES (vérifie la signature du kit à la réinstallation)."
        else
            rm -rf -- "$RESCO_ETC"
        fi
    fi
    if [[ "$garder_sauvegardes" == "0" ]]; then
        rm -rf -- "$RESCO_BACKUP_DIR"
    elif [[ -d "$RESCO_BACKUP_DIR" ]]; then
        # L'utilisateur « resco » va disparaître : ses fichiers n'appartiendraient plus à personne.
        chown -R root:root "$RESCO_BACKUP_DIR"
    fi
    local entree nom lien
    for entree in "${RESCO_SHORTCUTS[@]}"; do
        nom="${entree%% *}"
        lien="$RESCO_BIN_DIR/$nom"
        if [[ -L "$lien" ]]; then
            rm -f -- "$lien"
        elif [[ -e "$lien" ]]; then
            log_warn "$lien n'est pas un raccourci posé par l'installation : laissé en place."
        fi
    done
    if grep -qF "$HOSTS_MARK" "$HOSTS_FILE" 2>/dev/null; then
        local tmp
        tmp="$(mktemp)"
        grep -vF "$HOSTS_MARK" "$HOSTS_FILE" >"$tmp" || true
        # Contenu remplacé, fichier gardé (mêmes droits, même propriétaire) ; les lignes de la DSI restent.
        cat -- "$tmp" >"$HOSTS_FILE"
        rm -f -- "$tmp"
    fi
    if [[ "$SUPPRIMER_CERTIFICAT" == "1" || "$temporaire" == "1" ]]; then rm -rf -- "$TLS_DIR"; fi
    if [[ "$SUPPRIMER_CERTIFICAT" == "1" ]]; then
        if [[ "$letsencrypt" == "1" && -n "$site" ]]; then
            if command -v certbot >/dev/null 2>&1; then
                certbot delete --cert-name "$site" --non-interactive >/dev/null 2>&1 ||
                    log_warn "Certificat Let's Encrypt de $site non supprimé : certbot delete --cert-name $site"
            fi
        fi
    fi
    if getent passwd "$RESCO_USER" >/dev/null 2>&1; then
        userdel "$RESCO_USER" 2>/dev/null || log_warn "Utilisateur « $RESCO_USER » non supprimé."
    fi
    if getent group "$RESCO_USER" >/dev/null 2>&1; then groupdel "$RESCO_USER" 2>/dev/null || true; fi
    log_info "Fichiers supprimés."

    step "5/5 Contrôle"
    local restes=()
    if [[ -e "$RESCO_PREFIX" ]]; then restes+=("$RESCO_PREFIX"); fi
    if [[ -d "$RESCO_ETC" && -n "$(find "$RESCO_ETC" -mindepth 1 ! -path "$SIGNATAIRES" -print -quit)" ]]; then
        restes+=("$RESCO_ETC")
    fi
    if [[ "$garder_sauvegardes" == "0" && -e "$RESCO_BACKUP_DIR" ]]; then restes+=("$RESCO_BACKUP_DIR"); fi
    if compgen -G "$RESCO_SYSTEMD_DIR/resco*" >/dev/null; then restes+=("$RESCO_SYSTEMD_DIR/resco*"); fi
    if compgen -G "$NGINX_DIR/sites-enabled/resco*" >/dev/null; then restes+=("$NGINX_DIR/sites-enabled/resco*"); fi
    if getent passwd "$RESCO_USER" >/dev/null 2>&1; then restes+=("utilisateur $RESCO_USER"); fi
    if [[ "$base" == "1" && "$(sql postgres "SELECT 1 FROM pg_database WHERE datname = '$db'")" == "1" ]]; then
        restes+=("base $db")
    fi
    if [[ -z "$base_distante" ]]; then
        while IFS= read -r autre; do
            if [[ -n "$autre" ]]; then restes+=("base $autre"); fi
        done <<<"$(bases_mises_de_cote "$db" "$role")"
    fi
    [[ ${#restes[@]} -eq 0 ]] || die "Il reste : ${restes[*]}"
    if [[ "$garder_sauvegardes" == "1" && -d "$RESCO_BACKUP_DIR" ]]; then
        log_info "Rendevo est désinstallé : plus aucune donnée de l'application sur ce serveur, sauf ses sauvegardes, gardées dans $RESCO_BACKUP_DIR."
    else
        log_info "Rendevo est désinstallé : plus aucune donnée de l'application sur ce serveur."
    fi

    echo >&2
    echo "  Reste à faire à la main, si besoin :" >&2
    if [[ "$garder_sauvegardes" == "1" && -d "$RESCO_BACKUP_DIR" ]]; then
        echo "    - sauvegardes gardées dans $RESCO_BACKUP_DIR : elles contiennent toutes les données et ne sont plus purgées ;" >&2
        echo "      une réinstallation les reprend ; sinon, les supprimer selon la décision prise avec le délégué à la" >&2
        echo "      protection des données${echeance:+, au plus tard le $echeance} : deploy/desinstaller.sh --supprimer-sauvegardes," >&2
        echo "      depuis le dossier d'une archive décompressée du kit ;" >&2
    fi
    echo "    - copies faites hors du serveur (clés USB, coffre de la DSI) : elles contiennent encore toutes les données ;" >&2
    echo "      les détruire ou les garder, selon la décision prise avec le délégué à la protection des données ;" >&2
    echo "    - agents : supprimer l'entrée « Rendevo » de leur application d'authentification (une nouvelle sera créée) ;" >&2
    echo "    - côté DSI, si l'application n'est pas réinstallée : nom du site (DNS), relais Nginx Proxy Manager, compte" >&2
    echo "      d'envoi des e-mails, compte de service de l'annuaire, application déclarée dans Entra ID, supervision ;" >&2
    if [[ "$letsencrypt" == "1" && "$SUPPRIMER_CERTIFICAT" == "0" ]]; then
        echo "    - certificat Let's Encrypt gardé ; si l'application n'est pas réinstallée : certbot delete --cert-name $site ;" >&2
    fi
    local restes_kits
    # shellcheck disable=SC2086  # LIEUX_DES_KITS : liste de dossiers séparés par des espaces
    # Un dossier de kit décompressé (/root/kit-RESCO-<version>) est cité seul, sans tout ce qu'il contient.
    restes_kits="$(find $LIEUX_DES_KITS -maxdepth 3 \( -type d -name 'kit-RESCO-*' -prune \) -print \
        -o \( -name 'kit-RESCO-*.zip' -o -name 'resco-*.tar.gz' -o -name 'resco-[0-9]*' -type d \
        -o -name 'Rendevo-*.zip' -o -name 'Rendevo-mise-a-jour-*.sh' -o -name 'rendevo-*.chiffre' \
        -o -name 'resco-assistant-*.log' \) -print 2>/dev/null | sort | tr '\n' ' ')"
    if [[ -n "$restes_kits" ]]; then
        echo "    - kits, copies chiffrées et journaux de l'assistant encore présents : $restes_kits" >&2
    fi
    if [[ "$garder_reglages" == "1" && -f "$RESCO_REGLAGES_GARDES" ]]; then
        echo >&2
        echo "  Pour réinstaller (les réglages gardés seront proposés, seuls les mots de passe sont à retaper) :" >&2
        echo "      ./deploy/assistant.sh" >&2
    fi
}

main "$@"
