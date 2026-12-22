#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# Rendevo — installation d'une « version » sur le serveur (fonctions partagées par
# deploy/install.sh, deploy/upgrade.sh et deploy/rollback.sh). Sourcé après common.sh.
#
# Une version installée est un dossier autonome /opt/resco/releases/<version>/ qui contient :
# le code, un environnement Python (venv/) construit SANS Internet depuis wheelhouse/, et les
# fichiers statiques déjà rassemblés (static/). Le dossier appartient à root et n'est pas
# modifiable par l'application : un défaut dans l'application ne permet donc pas d'altérer
# son propre code. Le lien /opt/resco/current désigne la version en service.
# =============================================================================

RESCO_SYSTEMD_DIR="${RESCO_SYSTEMD_DIR:-/etc/systemd/system}"
# resco-alerte@.service : gabarit de l'alerte par e-mail (OnFailure= des autres unités), jamais activé lui-même.
RESCO_UNITS=(resco.service resco-scheduler.service resco-scheduler.timer resco-purge.service
    resco-purge.timer resco-backup.service resco-backup.timer resco-alerte@.service)
RESCO_TIMERS=(resco-scheduler.timer resco-purge.timer resco-backup.timer)
# Unités qu'une version plus ancienne peut ne pas avoir (retour arrière vers la 1.4.2 ou avant) : absentes de la
# version installée, elles sont retirées de systemd au lieu d'arrêter l'installation (ses unités ne les citent pas).
RESCO_OPTIONAL_UNITS=(resco-alerte@.service)

# shellcheck source=scripts/lib/signature.sh
. "$COMMON_SH_DIR/signature.sh"
# shellcheck source=scripts/lib/nginx.sh
. "$COMMON_SH_DIR/nginx.sh"

# Vérifie la signature (si la DSI a installé une clé de confiance, voir signature.sh), puis les
# empreintes SHA-256 de l'archive (fichier SHA256SUMS produit par build_release.sh).
verify_archive_checksums() {
    local src="$1"
    verify_archive_signature "$src"
    if [[ ! -f "$src/SHA256SUMS" ]]; then
        log_warn "Pas de fichier SHA256SUMS : le contenu de l'archive n'a pas pu être vérifié."
        return 0
    fi
    (cd "$src" && sha256sum --check --quiet SHA256SUMS) ||
        die "Les empreintes SHA-256 ne correspondent pas : l'archive est altérée ou incomplète. Retéléchargez-la."
    log_info "Empreintes de l'archive conformes."
}

# install_release <dossier_source> : construit /opt/resco/releases/<version>/ à côté de la
# version en service, sans rien changer à celle-ci. Idempotent : une installation interrompue
# (marqueur .installation-en-cours) est refaite entièrement.
install_release() {
    local src="$1" version dest
    version="$(release_version "$src")"
    validate_version "$version"
    dest="$RESCO_PREFIX/releases/$version"

    if [[ -d "$dest" && ! -e "$dest/.installation-en-cours" ]]; then
        log_info "La version $version est déjà installée dans $dest."
        return 0
    fi
    [[ -d "$src/wheelhouse" ]] || die "Dossier wheelhouse/ absent de $src : utilisez l'archive resco-<version>.tar.gz."

    step "Installation de la version $version dans $dest"
    rm -rf -- "$dest"
    mkdir -p "$dest"
    touch "$dest/.installation-en-cours"

    # Copie du code (sans éventuel environnement ou fichiers générés d'une version déjà installée).
    (cd "$src" && tar -cf - --exclude=./venv --exclude=./static --exclude=./.installation-en-cours .) |
        tar -C "$dest" -xf -

    log_info "Création de l'environnement Python (sans accès à Internet)"
    python3 -m venv "$dest/venv"
    "$dest/venv/bin/pip" install --disable-pip-version-check --quiet --no-index \
        --find-links "$dest/wheelhouse" --require-hashes -r "$dest/requirements.txt"

    log_info "Précompilation du code"
    "$dest/venv/bin/python" -m compileall -q -j 0 -x '/(venv|wheelhouse|static)/' "$dest" || true

    log_info "Rassemblement des fichiers statiques"
    RESCO_STATIC_ROOT="$dest/static" PYTHONDONTWRITEBYTECODE=1 \
        "$dest/venv/bin/python" "$dest/manage.py" collectstatic --noinput --verbosity 0

    chown -R root:root "$dest"
    chmod -R go-w,a+rX "$dest"
    rm -f "$dest/.installation-en-cours"
    log_info "Version $version prête."
}

# --- Raccourcis d'administration (/usr/local/sbin) -------------------------------------------------------------
# Commandes stables : elles passent par le lien « current », qui change à chaque mise à jour, elles non. Posées par
# install.sh, et par upgrade.sh et rollback.sh après la bascule réussie : une commande apportée par une nouvelle
# version (resco-copie-hors-serveur, version 0.4.0) existe donc aussi sur un serveur mis à jour, pas seulement sur un
# serveur installé avec elle. Avant, seul install.sh les posait : « commande introuvable » après une mise à jour.
# Une commande dont la version en service n'a pas le script n'est pas posée ; un vrai fichier mis à la place d'un
# raccourci (par la DSI) est conservé.
RESCO_BIN_DIR="${RESCO_BIN_DIR:-/usr/local/sbin}"
RESCO_SHORTCUTS=(
    "resco-manage manage.sh"
    "resco-backup backup.sh"
    "resco-restore restore.sh"
    "resco-verifier-livraison verify_release.sh"
    "resco-copie-hors-serveur copie_hors_serveur.sh"
    "resco-infos-relais infos_relais.sh"
    "resco-mise-a-jour mise_a_jour.sh"
)

# install_shortcuts VERSION_INSTALLÉE : pose (ou repose) les raccourcis vers les scripts de la version en service.
install_shortcuts() {
    local release="$1" entry name script link
    install -d -m 0755 "$RESCO_BIN_DIR"
    for entry in "${RESCO_SHORTCUTS[@]}"; do
        name="${entry%% *}"
        script="${entry#* }"
        link="$RESCO_BIN_DIR/$name"
        [[ -f "$release/scripts/$script" ]] || continue
        if [[ -e "$link" && ! -L "$link" ]]; then
            log_info "$link n'est pas un raccourci posé par l'installation : conservé."
            continue
        fi
        ln -sfn "$RESCO_PREFIX/current/scripts/$script" "$link"
    done
}

# Copie les unités systemd d'une version dans /etc/systemd/system et recharge systemd.
install_units() {
    local release="$1" unit
    install -d -m 0755 "$RESCO_SYSTEMD_DIR"
    for unit in "${RESCO_UNITS[@]}"; do
        if [[ ! -f "$release/deploy/systemd/$unit" ]]; then
            if [[ " ${RESCO_OPTIONAL_UNITS[*]} " == *" $unit "* ]]; then
                if [[ -e "$RESCO_SYSTEMD_DIR/$unit" ]]; then
                    log_info "Unité $unit absente de cette version : retirée (les unités de cette version ne la citent pas)."
                fi
                rm -f -- "${RESCO_SYSTEMD_DIR:?}/$unit"
                continue
            fi
            die "Unité systemd absente de la version : $unit"
        fi
        install -m 0644 -o root -g root "$release/deploy/systemd/$unit" "$RESCO_SYSTEMD_DIR/$unit"
    done
    # Contrôle quotidien de l'annuaire (facultatif) : installé par l'assistant à la mise en service de l'annuaire, il
    # est remis à jour ici s'il est déjà en place (sinon il garderait l'unité d'une version précédente, par exemple
    # sans l'alerte par e-mail « OnFailure= »). Jamais installé ni activé ici s'il n'y est pas.
    for unit in resco-ldap-check.service resco-ldap-check.timer; do
        if [[ -f "$RESCO_SYSTEMD_DIR/$unit" && -f "$release/deploy/systemd/$unit" ]]; then
            install -m 0644 -o root -g root "$release/deploy/systemd/$unit" "$RESCO_SYSTEMD_DIR/$unit"
        fi
    done
    install_db_network_dropins
    systemctl daemon-reload
}

# --- Base de données sur un autre serveur (RESCO_DB_HOST) ---------------------------------------------------------
# La sauvegarde et la purge n'ont le droit de joindre que la machine elle-même (IPAddressAllow=localhost dans leurs
# unités) : avec une base sur un autre serveur, elles échoueraient alors que le site fonctionne. Un complément systemd
# (fichier à part, que les mises à jour des unités ne remplacent pas) leur ouvre CE serveur seulement. Sans
# RESCO_DB_HOST (socket Unix, cas recommandé) ou avec une adresse locale : aucun complément, et celui d'un ancien
# réglage est retiré. Appelé par install_units, donc à chaque installation, mise à jour et retour arrière.
# RESCO_DB_HOST donné par son NOM : la sauvegarde (pg_dump) et la purge (psycopg) le résoudraient à chaque lancement,
# mais IPAddressDeny=any bloque aussi la question au serveur de noms (celui de la DSI, dans /etc/resolv.conf) : elles
# échoueraient toujours (« could not translate host name »). Le complément leur donne donc aussi l'adresse, résolue
# ici (PGHOSTADDR, lu par libpq : connexion sans question au serveur de noms ; le nom reste utilisé pour vérifier le
# certificat TLS). Une seule adresse (libpq n'accepte pas une liste pour un seul nom) : la première IPv4, sinon la
# première adresse.
RESCO_DB_DROPIN="base-distante.conf"
RESCO_DB_DROPIN_MARK="# Écrit par l'installation de Rendevo : base de données sur un autre serveur (RESCO_DB_HOST)."

# db_host_addresses HÔTE : les adresses IP à autoriser (une par ligne) ; rien pour une base locale.
db_host_addresses() {
    local host="$1"
    case "$host" in
        "" | /* | localhost | localhost.* | 127.* | ::1 | "[::1]") return 0 ;;
    esac
    host="${host#[}"
    host="${host%]}"
    if est_adresse_ip "$host"; then
        printf '%s\n' "$host"
    else
        getent ahosts "$host" 2>/dev/null | awk '{ print $1 }' | sort -u
    fi
}

install_db_network_dropins() {
    local host="${RESCO_DB_HOST:-}" unit file addresses bare hostaddr=""
    addresses="$(db_host_addresses "$host" | grep -vE '^(127\.|::1$)' | tr '\n' ' ' | sed 's/ $//' || true)"
    bare="${host#[}"
    bare="${bare%]}"
    if [[ -n "$addresses" ]] && ! est_adresse_ip "$bare"; then
        hostaddr="$(tr ' ' '\n' <<<"$addresses" | grep -m 1 -E '^[0-9]+(\.[0-9]+){3}$' || true)"
        [[ -n "$hostaddr" ]] || hostaddr="${addresses%% *}"
    fi
    for unit in resco-backup.service resco-purge.service; do
        file="$RESCO_SYSTEMD_DIR/$unit.d/$RESCO_DB_DROPIN"
        if [[ -z "$addresses" ]]; then
            if [[ -f "$file" ]] && grep -qxF "$RESCO_DB_DROPIN_MARK" "$file"; then rm -f -- "$file"; fi
            continue
        fi
        install -d -m 0755 "$RESCO_SYSTEMD_DIR/$unit.d"
        {
            printf '%s\n# Adresses de %s au moment de l'"'"'installation : relancez la mise à jour (ou install.sh) si elles changent.\n[Service]\nIPAddressAllow=%s\n' \
                "$RESCO_DB_DROPIN_MARK" "$host" "$addresses"
            if [[ -n "$hostaddr" ]]; then
                printf '# Nom résolu ici : le service n'"'"'a pas accès au serveur de noms. libpq se connecte à cette adresse et vérifie le certificat avec le nom.\nEnvironment=PGHOSTADDR=%s\n' \
                    "$hostaddr"
            fi
        } >"$file"
        chmod 0644 "$file"
    done
    if [[ -n "$host" && -z "$addresses" ]] && ! db_host_addresses "$host" | grep -q .; then
        case "$host" in
            /* | localhost | localhost.* | 127.* | ::1 | "[::1]") ;;
            *) log_warn "RESCO_DB_HOST=$host ne correspond à aucune adresse (DNS ?) : la sauvegarde et la purge ne pourront pas joindre la base. Corrigez le nom, puis relancez la mise à jour ou install.sh." ;;
        esac
    elif [[ -n "$hostaddr" ]]; then
        log_info "Base de données sur un autre serveur ($host) : sauvegarde et purge autorisées à joindre $addresses ; elles s'y connectent par l'adresse $hostaddr (sans serveur de noms). Si l'adresse de la base change, relancez la mise à jour ou install.sh."
    elif [[ -n "$addresses" ]]; then
        log_info "Base de données sur un autre serveur ($host) : sauvegarde et purge autorisées à joindre $addresses."
    fi
}

# --- Durée de conservation du journal système (journald) --------------------------------------------------------
# Le journal système reçoit le journal de l'application, dont les événements de sécurité avec l'adresse IP des
# visiteurs (donnée personnelle). Sans réglage, journald ne le borne qu'en taille : les adresses resteraient une durée
# inconnue, au-delà de celle annoncée aux familles. Ce fichier fixe une durée maximale (6 mois par défaut, sous les
# 12 mois du journal de sécurité de l'application ; à faire valider par le DPO). Nom « 10-… » : un fichier de la DSI
# du même dossier, rangé après, l'emporte ; si la DSI règle déjà cette durée, rien n'est écrit.
RESCO_JOURNALD_DIR="${RESCO_JOURNALD_DIR:-/etc/systemd/journald.conf.d}"
RESCO_JOURNALD_MAIN="${RESCO_JOURNALD_MAIN:-/etc/systemd/journald.conf}"
RESCO_JOURNALD_FILE="10-resco.conf"
RESCO_JOURNALD_MARK="# Écrit par l'installation de Rendevo : durée de conservation du journal système."

install_journald_retention() {
    local retention="${RESCO_JOURNALD_MAX_RETENTION:-6month}" file="$RESCO_JOURNALD_DIR/$RESCO_JOURNALD_FILE" other tmp
    if [[ ! "$retention" =~ ^[0-9]+[[:space:]]*(s|min|h|d|day|days|w|week|weeks|month|months|y|year|years)?$ ]]; then
        log_warn "RESCO_JOURNALD_MAX_RETENTION=« $retention » n'est pas une durée (exemples : 6month, 180d, 26w) : durée du journal système inchangée. Corrigez la valeur dans $RESCO_ENV_FILE, puis relancez la mise à jour."
        return 1
    fi
    # Durée déjà fixée par la DSI (fichier principal ou autre fichier du dossier) : on la respecte.
    other="$(grep -lsE '^[[:space:]]*MaxRetentionSec[[:space:]]*=' "$RESCO_JOURNALD_MAIN" "$RESCO_JOURNALD_DIR"/*.conf 2>/dev/null |
        grep -vxF "$file" | head -n 1 || true)"
    if [[ -n "$other" ]]; then
        log_info "Durée de conservation du journal système déjà fixée par la DSI ($other) : conservée."
        return 0
    fi
    if [[ -f "$file" ]] && ! grep -qxF "$RESCO_JOURNALD_MARK" "$file"; then
        log_info "$file existe et n'a pas été écrit par l'installation : conservé."
        return 0
    fi
    tmp="$(mktemp)"
    cat >"$tmp" <<EOF
$RESCO_JOURNALD_MARK
# Le journal de l'application y écrit l'adresse IP des visiteurs (événements de sécurité) : données personnelles, à ne
# pas garder plus longtemps que le journal de sécurité de l'application. Autre durée : RESCO_JOURNALD_MAX_RETENTION dans
# /etc/resco/resco.env, puis relancer la mise à jour ; ou un fichier de la DSI dans ce dossier, rangé après celui-ci.
[Journal]
MaxRetentionSec=$retention
EOF
    if [[ -f "$file" ]] && cmp -s "$tmp" "$file"; then
        rm -f -- "$tmp"
        return 0
    fi
    install -d -m 0755 "$RESCO_JOURNALD_DIR"
    install -m 0644 "$tmp" "$file"
    rm -f -- "$tmp"
    if systemctl restart systemd-journald 2>/dev/null; then
        log_info "Journal système : conservé $retention au plus ($file)."
    else
        log_warn "Durée du journal système écrite dans $file, mais journald n'a pas été relancé : systemctl restart systemd-journald"
    fi
}

# Arrête les minuteurs puis attend (60 s au plus) la fin des tâches en cours, pour ne pas couper
# l'envoi d'un e-mail en plein milieu.
stop_background_jobs() {
    local i unit busy
    systemctl stop "${RESCO_TIMERS[@]}" 2>/dev/null || true
    for ((i = 0; i < 30; i++)); do
        busy=0
        for unit in resco-scheduler.service resco-purge.service resco-backup.service; do
            if systemctl is-active --quiet "$unit" 2>/dev/null; then busy=1; fi
        done
        if [[ "$busy" == "0" ]]; then return 0; fi
        sleep 2
    done
    log_warn "Des tâches planifiées tournent encore après 60 s : elles sont arrêtées."
    systemctl stop resco-scheduler.service resco-purge.service resco-backup.service 2>/dev/null || true
}

start_background_jobs() {
    systemctl start "${RESCO_TIMERS[@]}"
}

# check_demo_accounts VERSION : en production, refuse une base qui a encore des comptes de démonstration ACTIFS
# (@demo.invalid, identifiants peut-être connus de tous : contrôle resco.E203 de core/checks.py, constat CHA-10). Ne lit
# que les contrôles de la base (--tag database) et n'échoue que sur une erreur : les avertissements (coordonnées du
# conservatoire…) restent pour l'assistant et « resco-manage check --deploy --database default ». Rien n'est affiché
# si tout va bien. Hors production (recette, essais), le contrôle ne signale rien. La commande donnée pour retirer les
# comptes passe par resco-manage s'il est installé, sinon (installation neuve sur une base existante) par le dossier de
# la version, avec les réglages de resco.env.
check_demo_accounts() {
    local output command
    if output="$(manage_in "$1" check --deploy --database default --tag database --fail-level ERROR 2>&1)"; then
        return 0
    fi
    printf '%s\n' "$output" >&2
    if ! grep -q '(resco\.E203)' <<<"$output"; then
        log_error "Contrôle de la base impossible ou refusé (détail ci-dessus) : corrigez la cause, puis relancez."
        return 1
    fi
    if command -v resco-manage >/dev/null 2>&1; then
        command="resco-manage seed_demo --retirer-comptes"
    else
        command="set -a; . $RESCO_ENV_FILE; set +a; cd $1 && runuser -u $RESCO_USER -- venv/bin/python manage.py seed_demo --retirer-comptes"
    fi
    log_error "Comptes de démonstration actifs en production (resco.E203, liste ci-dessus) : supprimez-les avec la commande suivante, puis relancez."
    log_error "    $command"
    return 1
}
