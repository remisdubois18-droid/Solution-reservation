#!/usr/bin/env bash
# =============================================================================
# Rendevo — première installation sur un serveur Debian 13 (« trixie »).
#
# À lancer en root, depuis le dossier de l'archive décompressée :
#     tar xzf resco-1.5.1.tar.gz && cd resco-1.5.1
#     ./deploy/install.sh --server-name reservation.exemple.fr
#
# Le serveur n'a PAS besoin d'accès à Internet pour ce script (seuls les paquets Debian sont
# installés, depuis le miroir habituel de la DSI) : les bibliothèques Python viennent de l'archive.
#
# Ce que fait le script (il peut être relancé sans danger : ce qui existe déjà est conservé) :
#   1.  vérifie le système (Debian 13, Python 3.13, x86-64) et l'intégrité de l'archive (et sa
#       signature, si la DSI a installé la clé de confiance de l'auteur : docs/exploitation/signature.md) ;
#   2.  installe les paquets Debian : python3, python3-venv, postgresql, nginx, curl, openssl ;
#   3.  crée l'utilisateur système « resco » (sans shell) et les dossiers ;
#   4.  crée le rôle et la base PostgreSQL « resco » (connexion par socket Unix : AUCUN mot de
#       passe, rien n'écoute sur le réseau) ;
#   5.  crée /etc/resco/resco.env (clés générées : secrète, liens personnels, double authentification) s'il n'existe
#       pas ; s'il existe, le remet dans l'ordre du modèle sans changer aucune valeur et y ajoute une clé manquante ;
#   6.  installe l'application dans /opt/resco/releases/<version>/ et active le lien « current », et les raccourcis
#       resco-manage, resco-backup, resco-restore, resco-verifier-livraison, resco-copie-hors-serveur,
#       resco-infos-relais et resco-mise-a-jour ;
#   7.  applique les migrations de la base ;
#   8.  installe les unités systemd (et la durée maximale du journal système) et la configuration nginx, puis démarre
#       tout ;
#   9.  contrôle /sante, fait une première sauvegarde, propose de créer l'administrateur, puis affiche les
#       informations à donner à la personne qui gère le relais placé devant ce serveur (Nginx Proxy Manager de la
#       DSI) : nom du site, adresse IPv4 du serveur, protocole et port (à réafficher à tout moment : resco-infos-relais).
#
# Options :
#   --server-name NOM    nom de domaine public du site (obligatoire ; ou variable RESCO_SERVER_NAME)
#   --frontal IP[,IP…]   mode « derrière le frontal de la DSI » : nginx écoute en HTTP simple et fait
#                        confiance à ces adresses pour connaître l'adresse réelle des visiteurs
#   --sans-nginx         n'installe pas la configuration nginx (vous gérez le serveur web vous-même)
#   --sans-admin         ne propose pas la création de l'administrateur
#   --sans-signature     accepte une archive NON signée alors qu'une clé de confiance est installée
#                        (/etc/resco/signataires-autorises) ; à n'utiliser qu'en connaissance de cause
#                        (voir docs/exploitation/signature.md). Sans clé de confiance, rien ne change.
#   --oui                répond « oui » aux questions
#   --par-assistant      appelé par deploy/assistant.sh : ni bilan ni liste « à faire » à la fin (l'assistant fait
#                        lui-même ces réglages, puis affiche son propre bilan)
#   --aide               affiche cette aide
#
# Variables facultatives (surtout pour les essais) : RESCO_SKIP_OS_CHECK=1, RESCO_SKIP_APT=1.
# =============================================================================
set -Eeuo pipefail
umask 022

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$DEPLOY_DIR/../scripts/lib/common.sh"
# shellcheck source=scripts/lib/release.sh
. "$DEPLOY_DIR/../scripts/lib/release.sh"
# shellcheck source=scripts/lib/frontal.sh
. "$DEPLOY_DIR/../scripts/lib/frontal.sh"

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

SERVER_NAME="${RESCO_SERVER_NAME:-}"
FRONTAL=""
WITH_NGINX=1
WITH_ADMIN=1
PAR_ASSISTANT=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --server-name)
            SERVER_NAME="${2:-}"
            shift 2
            ;;
        --frontal)
            FRONTAL="${2:-}"
            shift 2
            ;;
        --sans-nginx)
            WITH_NGINX=0
            shift
            ;;
        --sans-admin)
            WITH_ADMIN=0
            shift
            ;;
        --sans-signature)
            RESCO_ALLOW_UNSIGNED=1
            shift
            ;;
        --oui)
            RESCO_ASSUME_YES=1
            shift
            ;;
        --par-assistant)
            PAR_ASSISTANT=1
            shift
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) die "Option inconnue : $1 (voir --aide)." ;;
    esac
done

NGINX_DIR="${RESCO_NGINX_DIR:-/etc/nginx}"
TLS_DIR="${RESCO_TLS_DIR:-/etc/ssl/resco}"

# =============================================================================
step "1/9 Contrôles préalables"
# =============================================================================
require_root

if [[ "${RESCO_SKIP_OS_CHECK:-0}" != "1" ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    [[ "${ID:-}" == "debian" && "${VERSION_ID:-}" == "13" ]] ||
        die "Ce script est prévu pour Debian 13. Système détecté : ${PRETTY_NAME:-inconnu}."
    [[ "$(uname -m)" == "x86_64" ]] || die "Architecture $(uname -m) non prise en charge (x86-64 attendu)."
else
    log_warn "Contrôle du système désactivé (RESCO_SKIP_OS_CHECK=1)."
fi

[[ -f "$SRC_DIR/VERSION" && -d "$SRC_DIR/wheelhouse" ]] ||
    die "Lancez ce script depuis l'archive resco-<version>.tar.gz décompressée (VERSION et wheelhouse/ introuvables)."
verify_archive_checksums "$SRC_DIR"
VERSION="$(release_version "$SRC_DIR")"
validate_version "$VERSION"

if [[ -z "$SERVER_NAME" ]]; then
    if [[ -t 0 ]]; then
        read -r -p "Nom de domaine public du site (par exemple reservation.exemple.fr) : " SERVER_NAME
    fi
fi
[[ "$SERVER_NAME" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] ||
    die "Indiquez un nom de domaine valide avec --server-name (reçu : « $SERVER_NAME »)."
if [[ -n "$FRONTAL" ]]; then
    # Adresses précises seulement (SRV-14) : nginx croit l'adresse du visiteur annoncée par ces machines.
    adresses_precises "$FRONTAL" ||
        die "Adresses du frontal invalides : « $FRONTAL ». Indiquez la ou les adresses IP précises du frontal de la DSI, séparées par des virgules (par exemple 192.0.2.10), jamais un réseau (192.0.2.0/24, 0.0.0.0/0)."
fi

EXISTING="$(current_release)"
if [[ -n "$EXISTING" && "$EXISTING" != "$RESCO_PREFIX/releases/$VERSION" ]]; then
    die "Une version est déjà installée ($EXISTING). Pour installer la version $VERSION, utilisez deploy/upgrade.sh."
fi
log_info "Installation de Rendevo $VERSION pour https://$SERVER_NAME"

# =============================================================================
step "2/9 Paquets Debian"
# =============================================================================
if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    # gpg : chiffrement des copies hors du serveur (scripts/copie_hors_serveur.sh).
    apt-get install -y -qq --no-install-recommends python3 python3-venv postgresql nginx curl openssl ca-certificates gpg
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)' ||
    die "Python 3.13 est exigé (les bibliothèques de l'archive sont compilées pour lui). Trouvé : $(python3 --version 2>&1)."
require_command psql pg_dump pg_restore runuser

# =============================================================================
step "3/9 Utilisateur système et dossiers"
# =============================================================================
if ! getent passwd "$RESCO_USER" >/dev/null; then
    useradd --system --user-group --home-dir "$RESCO_DATA" --no-create-home --shell /usr/sbin/nologin "$RESCO_USER"
    log_info "Utilisateur système « $RESCO_USER » créé (sans shell, sans mot de passe)."
fi
install -d -m 0755 -o root -g root "$RESCO_PREFIX" "$RESCO_PREFIX/releases"
install -d -m 0750 -o root -g "$RESCO_USER" "$RESCO_ETC"
install -d -m 0750 -o "$RESCO_USER" -g "$RESCO_USER" "$RESCO_DATA"
install -d -m 0700 -o "$RESCO_USER" -g "$RESCO_USER" "$RESCO_BACKUP_DIR"
# Sauvegardes gardées par une désinstallation (deploy/desinstaller.sh les garde par défaut et les passe à root) :
# rendues à « resco », pour que la sauvegarde (son verrou .verrou), la purge par âge et la restauration les reprennent.
# Seulement les fichiers du dossier lui-même qui sont à root (le « / » final suit un dossier remplacé par un lien vers
# un autre disque) ; sans changer de système de fichiers ni suivre un lien symbolique (-h).
find "$RESCO_BACKUP_DIR/" -xdev -mindepth 1 -maxdepth 1 -user root -exec chown -h "$RESCO_USER:$RESCO_USER" {} +

# =============================================================================
step "4/9 Configuration (/etc/resco/resco.env)"
# =============================================================================
ENV_CREATED=0
if [[ ! -f "$RESCO_ENV_FILE" ]]; then
    ENV_CREATED=1
    install -m 0640 -o root -g "$RESCO_USER" "$SRC_DIR/deploy/env/resco.env.example" "$RESCO_ENV_FILE"
    set_env_value RESCO_ENV production
    set_env_value RESCO_SITE_URL "https://$SERVER_NAME"
    set_env_value RESCO_ALLOWED_HOSTS "$SERVER_NAME"
    # Réglages de base de données donnés dans l'environnement de l'installation (cas particuliers, essais).
    for var in RESCO_DB_NAME RESCO_DB_USER RESCO_DB_HOST RESCO_DB_PORT; do
        if [[ -n "${!var:-}" ]]; then set_env_value "$var" "${!var}"; fi
    done
    log_info "Fichier de configuration créé : $RESCO_ENV_FILE"
else
    # Fichier d'une installation précédente : remis dans l'ordre du modèle (lignes actives, sans anciens exemples en
    # commentaire), valeurs strictement inchangées (contrôlé avant de remplacer le fichier).
    RANGE=0
    ranger_fichier_env "$SRC_DIR/deploy/env/resco.env.example" || RANGE=$?
    case "$RANGE" in
        0) log_info "Fichier de configuration existant remis dans l'ordre du modèle, valeurs inchangées : $RESCO_ENV_FILE" ;;
        2) log_info "Fichier de configuration existant conservé : $RESCO_ENV_FILE" ;;
        *) log_warn "Fichier de configuration existant conservé tel quel (sa remise en ordre n'a pas pu être contrôlée ; il fonctionne) : $RESCO_ENV_FILE" ;;
    esac
fi
# La clé secrète signe les sessions, les liens de réinitialisation et les défis anti-robot. Elle ne sert aux liens
# personnels des familles que si RESCO_LINK_KEY est vide (cette dernière est générée juste après). Elle n'est générée
# qu'une fois : la changer déconnecte tout le monde (docs/exploitation/incident.md, §6.3).
SECRET_LINE="$(grep -E '^RESCO_SECRET_KEY=' "$RESCO_ENV_FILE" | head -n 1 || true)"
if [[ -z "${SECRET_LINE#RESCO_SECRET_KEY=}" ]]; then
    set_env_value RESCO_SECRET_KEY "$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
    log_info "Clé secrète générée (stockée uniquement dans $RESCO_ENV_FILE)."
fi
# Clé des liens personnels : DISTINCTE de la clé secrète, pour pouvoir changer la clé secrète (rotation après un
# incident) sans toucher aux liens des familles. À sauvegarder avec la configuration : sans elle, les liens des
# e-mails envoyés ensuite ne fonctionnent plus (docs/exploitation/sauvegarde-restauration.md). La changer ne coupe
# pas les liens déjà envoyés : seule leur révocation le fait (commande reissue_links, docs/exploitation/incident.md).
LINK_LINE="$(grep -E '^RESCO_LINK_KEY=' "$RESCO_ENV_FILE" | head -n 1 || true)"
if [[ -z "${LINK_LINE#RESCO_LINK_KEY=}" ]]; then
    set_env_value RESCO_LINK_KEY "$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
    log_info "Clé des liens personnels générée (stockée uniquement dans $RESCO_ENV_FILE)."
fi
# Clé qui chiffre les secrets de double authentification et hache les codes de secours (core/totp_key.py) :
# hors de la base, pour qu'une copie de la base ou d'une sauvegarde ne suffise pas à fabriquer les codes des agents.
# À sauvegarder À PART des sauvegardes de la base (coffre de la DSI) : sans elle, chaque agent doit réactiver son
# téléphone (docs/exploitation/sauvegarde-restauration.md).
if ensure_generated_key RESCO_TOTP_KEY; then
    if [[ "$ENV_CREATED" == "1" ]]; then
        log_info "Clé de la double authentification générée (stockée uniquement dans $RESCO_ENV_FILE)."
    else
        # Fichier existant sans la clé (reconstruction avec une copie du coffre prise avant la version 0.4, ou
        # mauvaise copie) : les secrets d'une sauvegarde faite avec une autre clé seront illisibles.
        log_warn "RESCO_TOTP_KEY manquait dans $RESCO_ENV_FILE : une NOUVELLE clé a été générée. Une sauvegarde faite avec une autre clé sera illisible (chaque agent devrait réactiver son téléphone) : remettez la clé d'origine, ou mettez-la dans RESCO_TOTP_OLD_KEYS (configuration.md, §7). Copiez ensuite ce fichier au coffre de la DSI."
    fi
fi
chown root:"$RESCO_USER" "$RESCO_ENV_FILE"
chmod 0640 "$RESCO_ENV_FILE"
load_env_file "$RESCO_ENV_FILE"

# =============================================================================
step "5/9 Base de données PostgreSQL"
# =============================================================================
if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then
    systemctl enable --now postgresql
    for _ in $(seq 1 30); do
        if pg_isready -q; then break; fi
        sleep 1
    done
    pg_isready -q || die "PostgreSQL ne répond pas (essayez : systemctl status postgresql)."
fi
DB_NAME="${RESCO_DB_NAME:-resco}"
DB_ROLE="${RESCO_DB_USER:-resco}"
validate_identifier "$DB_NAME"
validate_identifier "$DB_ROLE"
if [[ "$(pg_admin -d postgres -c "SELECT 1 FROM pg_roles WHERE rolname = '$DB_ROLE'")" != "1" ]]; then
    pg_admin -d postgres -c "CREATE ROLE \"$DB_ROLE\" LOGIN"
    log_info "Rôle PostgreSQL « $DB_ROLE » créé (sans mot de passe : authentification par socket Unix)."
fi
if [[ "$(pg_admin -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'")" != "1" ]]; then
    pg_admin -d postgres -c "CREATE DATABASE \"$DB_NAME\" OWNER \"$DB_ROLE\" ENCODING 'UTF8' TEMPLATE template0"
    log_info "Base « $DB_NAME » créée."
fi
# Personne d'autre que le propriétaire ne peut se connecter à la base.
pg_admin -d postgres -c "REVOKE CONNECT ON DATABASE \"$DB_NAME\" FROM PUBLIC"

# =============================================================================
step "6/9 Installation de l'application"
# =============================================================================
install_release "$SRC_DIR"
RELEASE="$RESCO_PREFIX/releases/$VERSION"
# Relance sur une base existante : en production, pas de compte de démonstration actif (resco.E203), vérifié AVANT de
# basculer vers cette version (base neuve : rien à lire, le contrôle passe).
check_demo_accounts "$RELEASE"
if [[ "$(current_release)" != "$RELEASE" ]]; then
    switch_link current "$RELEASE"
fi
manage_in "$RELEASE" check

# Raccourcis stables (le lien « current » change à chaque mise à jour, ces commandes non) : resco-manage,
# resco-backup, resco-restore, resco-verifier-livraison, resco-copie-hors-serveur, resco-infos-relais,
# resco-mise-a-jour (scripts/lib/release.sh).
install_shortcuts "$RELEASE"

# =============================================================================
step "7/9 Migrations de la base"
# =============================================================================
manage_in "$RELEASE" migrate --noinput

# =============================================================================
step "8/9 Services systemd et nginx"
# =============================================================================
install_units "$RELEASE"
# Durée maximale du journal système, qui contient l'adresse IP des visiteurs (scripts/lib/release.sh).
install_journald_retention || true

if [[ "$WITH_NGINX" == "1" ]]; then
    install -d -m 0755 "$NGINX_DIR/snippets" "$NGINX_DIR/sites-available" "$NGINX_DIR/sites-enabled"
    # Fichiers livrés (scripts/lib/nginx.sh) : un fichier identique à une version livrée est remplacé par celui de
    # cette version ; un fichier adapté à la main est conservé (nouveau modèle déposé à côté, .nouveau). Les réseaux
    # de la supervision vivent dans resco-supervision.inc, jamais remplacé.
    nginx_update_files "$RELEASE" installation

    SITE_FILE="$NGINX_DIR/sites-available/resco"
    if [[ -n "$FRONTAL" ]]; then TEMPLATE="$RELEASE/deploy/nginx/resco-frontal.conf"; else TEMPLATE="$RELEASE/deploy/nginx/resco.conf"; fi
    if [[ -f "$SITE_FILE" ]]; then
        # Fichier déjà là (réinstallation) : nginx_update_files, plus haut, l'a réécrit d'après le nouveau modèle s'il
        # n'avait pas été adapté à la main, en gardant son nom, son certificat et les adresses du relais ; sinon il est
        # conservé, et le nouveau modèle est à côté (.nouveau). Il n'est jamais écrasé par les réponses de ce lancement.
        log_info "Configuration nginx existante gardée : $SITE_FILE (modèle de cette version : $TEMPLATE)"
    else
        # Un joker « # @FRONTAUX@ » du modèle devient une ligne set_real_ip_from par adresse de frontal.
        FRONTAL_LINES=""
        if [[ -n "$FRONTAL" ]]; then
            IFS=',' read -r -a FRONTAL_IPS <<<"$FRONTAL"
            for ip in "${FRONTAL_IPS[@]}"; do FRONTAL_LINES+="    set_real_ip_from $ip;"$'\n'; done
        fi
        NAME="$SERVER_NAME" LINES="$FRONTAL_LINES" awk '
            /# @FRONTAUX@/ { printf "%s", ENVIRON["LINES"]; next }
            { gsub(/reservation\.exemple\.fr/, ENVIRON["NAME"]); print }' "$TEMPLATE" >"$SITE_FILE"
        chmod 0644 "$SITE_FILE"
    fi

    if [[ -z "$FRONTAL" ]] && [[ ! -f "$TLS_DIR/fullchain.pem" || ! -f "$TLS_DIR/privkey.pem" ]]; then
        # Sans certificat, nginx refuserait de démarrer. On en crée un TEMPORAIRE pour que le site réponde ;
        # les navigateurs afficheront un avertissement tant que le vrai certificat n'est pas en place.
        install -d -m 0750 -o root -g root "$TLS_DIR"
        # Site installé sur une adresse IP (essai interne) : le certificat la nomme comme telle.
        if est_adresse_ip "$SERVER_NAME"; then SAN="IP:$SERVER_NAME"; else SAN="DNS:$SERVER_NAME"; fi
        openssl req -x509 -newkey rsa:3072 -nodes -days 30 -subj "/CN=$SERVER_NAME" \
            -addext "subjectAltName=$SAN" -keyout "$TLS_DIR/privkey.pem" -out "$TLS_DIR/fullchain.pem" \
            2>/dev/null
        chmod 0600 "$TLS_DIR/privkey.pem"
        log_warn "CERTIFICAT TEMPORAIRE auto-signé (30 jours) créé dans $TLS_DIR."
        log_warn "Remplacez fullchain.pem et privkey.pem par le certificat fourni par la DSI, puis : systemctl reload nginx"
    fi

    # Réinstallation d'un site déjà en service : il doit le rester si la nouvelle configuration est refusée.
    SITE_ACTIF_AVANT=0
    if [[ -e "$NGINX_DIR/sites-enabled/resco" ]]; then SITE_ACTIF_AVANT=1; fi
    ln -sfn "$SITE_FILE" "$NGINX_DIR/sites-enabled/resco"
    # Le site d'accueil par défaut de Debian répondrait sinon aux noms inconnus : on retire son lien (le fichier reste).
    if [[ -L "$NGINX_DIR/sites-enabled/default" ]]; then rm -f "$NGINX_DIR/sites-enabled/default"; fi
    # Refus des noms inconnus (adresse IP tapée à la place du nom, robots d'Internet) : en mode standard, sauf pour un
    # site installé sur une adresse IP (essai interne : le navigateur y arrive sans nom). Déposé et activé à la
    # première installation seulement : un fichier présent mais désactivé l'a été volontairement, on le respecte.
    UNKNOWN_NAMES_NEW=0
    if [[ -z "$FRONTAL" ]] && ! est_adresse_ip "$SERVER_NAME" &&
        [[ ! -e "$NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES" ]]; then
        nginx_unknown_names_install "$RELEASE"
        nginx_unknown_names_enable
        UNKNOWN_NAMES_NEW=1
    fi
    if [[ "$UNKNOWN_NAMES_NEW" == "1" ]] && ! nginx -t >/dev/null 2>&1; then
        nginx_unknown_names_disable
        if nginx -t >/dev/null 2>&1; then
            log_warn "Un autre site de la machine est déjà le site « par défaut » de nginx : le refus des noms inconnus n'est pas activé (fichier prêt : $NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES)."
        fi
    fi
    if nginx -t 2>/dev/null; then
        systemctl enable nginx
        systemctl reload-or-restart nginx
        log_info "nginx configuré et rechargé."
    else
        nginx -t || true
        # Fichiers livrés remplacés plus haut (réinstallation) : les anciens sont remis, comme le fait upgrade.sh.
        for f in "${NGINX_SAUVEGARDES[@]}"; do
            if [[ -f "$f.$NGINX_ESTAMPILLE" ]]; then cp -p -- "$f.$NGINX_ESTAMPILLE" "$f"; fi
        done
        if ((${#NGINX_SAUVEGARDES[@]})); then log_warn "Anciens fichiers nginx remis en place : ${NGINX_SAUVEGARDES[*]}."; fi
        if [[ "$SITE_ACTIF_AVANT" == "1" ]]; then
            if nginx -t >/dev/null 2>&1; then
                die "La nouvelle configuration nginx est invalide (détail ci-dessus). L'ancienne est remise : le site reste servi comme avant. Corrigez la cause puis relancez ce script."
            fi
            die "La configuration nginx est invalide (détail ci-dessus), même avec les anciens fichiers. Le site reste activé et nginx n'a pas été rechargé : ne le redémarrez pas avant d'avoir corrigé la cause, puis relancez ce script."
        fi
        rm -f "$NGINX_DIR/sites-enabled/resco"
        die "La configuration nginx est invalide (détail ci-dessus). Corrigez $SITE_FILE puis relancez ce script."
    fi
else
    log_info "Configuration nginx non installée (--sans-nginx) : voir deploy/nginx/ pour les modèles."
fi

systemctl enable --now resco.service
systemctl enable --now "${RESCO_TIMERS[@]}"

# =============================================================================
step "9/9 Contrôles finaux"
# =============================================================================
if wait_health 30 2; then
    log_info "L'application répond."
else
    log_error "L'application ne répond pas. Consultez : journalctl -u resco.service -n 100 --no-pager"
    exit 1
fi

log_info "Première sauvegarde de contrôle"
run_as_resco "$RELEASE/scripts/backup.sh" --type manuelle >/dev/null ||
    log_warn "La première sauvegarde a échoué : corrigez avant la mise en service (journalctl -t backup.sh)."

if [[ "$WITH_ADMIN" == "1" ]]; then
    ADMIN_COUNT="$(compter_administrateurs "$RELEASE" || true)"
    if [[ "${ADMIN_COUNT:-0}" == "0" ]]; then
        if [[ -t 0 ]] && ask_yes_no "Aucun administrateur n'existe. Le créer maintenant ?" o; then
            ADMIN_EMAIL=""
            ADMIN_NAME=""
            # Réponse vide (ou seulement des espaces) : la question est reposée, avec ce qu'il faut taper.
            while [[ -z "${ADMIN_EMAIL//[[:space:]]/}" ]]; do
                read -r -p "Adresse e-mail de l'administrateur : " ADMIN_EMAIL || break
                [[ -n "${ADMIN_EMAIL//[[:space:]]/}" ]] || log_warn "Tapez l'adresse e-mail de l'administrateur (par exemple camille.durand@ville.fr)."
            done
            while [[ -z "${ADMIN_NAME//[[:space:]]/}" ]]; do
                read -r -p "Nom complet (par exemple Camille Durand) : " ADMIN_NAME || break
                [[ -n "${ADMIN_NAME//[[:space:]]/}" ]] || log_warn "Le nom ne peut pas être vide : tapez le prénom et le nom (par exemple Camille Durand)."
            done
            log_info "Mot de passe : $RESCO_PASSWORD_RULE."
            # Mot de passe refusé : la question est reposée (3 essais) ; l'installation, déjà faite, n'échoue pas pour autant.
            creer_administrateur "$RELEASE" "$ADMIN_EMAIL" "$ADMIN_NAME" ||
                log_warn "Administrateur NON créé : l'espace de gestion reste fermé. À faire : resco-manage createadmin --email $ADMIN_EMAIL --nom \"$ADMIN_NAME\""
        else
            log_info "Plus tard :  resco-manage createadmin --email prenom.nom@exemple.fr --nom \"Prénom Nom\""
        fi
    else
        log_info "$ADMIN_COUNT administrateur(s) déjà présent(s)."
    fi
fi

if [[ "$PAR_ASSISTANT" == "1" ]]; then
    # L'assistant règle lui-même le relais d'envoi, la supervision et le certificat, puis affiche son bilan.
    log_info "Application Rendevo $VERSION installée."
    exit 0
fi
if [[ -n "$FRONTAL" ]]; then
    TLS_NOTE="  - vérifier avec la DSI les trois conditions du frontal (installation.md, §7) ;"
else
    TLS_NOTE="  - remplacer le certificat temporaire s'il y en a un (installation.md, §6) ;"
fi
cat >&2 <<EOF

Installation terminée : Rendevo $VERSION est en service sur https://$SERVER_NAME
À faire maintenant (détails dans docs/exploitation/installation.md) :
  - renseigner le relais SMTP dans $RESCO_ENV_FILE (RESCO_SMTP_*), puis : systemctl restart resco
$TLS_NOTE
  - autoriser le réseau de supervision pour /sante (installation.md, §5, étape 6) ;
  - brancher la supervision sur /sante et sur les sauvegardes ($RESCO_BACKUP_DIR) ;
  - mettre à l'abri, HORS du serveur et chaque semaine, $RESCO_ETC (les clés) et $RESCO_BACKUP_DIR : copie par
    la DSI avec ses outils (jamais la copie à chaud des fichiers PostgreSQL), ou  resco-copie-hors-serveur --aide
EOF

# Informations pour la personne qui gère le relais placé devant ce serveur (Nginx Proxy Manager) : nom du site, adresse
# IPv4, protocole et port (scripts/lib/frontal.sh). Le protocole et le port sont lus dans le site nginx réellement en
# place. Simple affichage : l'installation, terminée, n'échoue pas à cause de lui.
if [[ -n "$FRONTAL" ]]; then MODE_RELAIS=frontal; else MODE_RELAIS=standard; fi
afficher_infos_relais "$SERVER_NAME" "$MODE_RELAIS" >&2 || true
printf '   Pour réafficher ces informations à tout moment, sans rien modifier :  resco-infos-relais\n' >&2
