#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# PRJ-RESCO — installation d'une « version » sur le serveur (fonctions partagées par
# deploy/install.sh, deploy/upgrade.sh et deploy/rollback.sh). Sourcé après common.sh.
#
# Une version installée est un dossier autonome /opt/resco/releases/<version>/ qui contient :
# le code, un environnement Python (venv/) construit SANS Internet depuis wheelhouse/, et les
# fichiers statiques déjà rassemblés (static/). Le dossier appartient à root et n'est pas
# modifiable par l'application : un défaut dans l'application ne permet donc pas d'altérer
# son propre code. Le lien /opt/resco/current désigne la version en service.
# =============================================================================

RESCO_SYSTEMD_DIR="${RESCO_SYSTEMD_DIR:-/etc/systemd/system}"
RESCO_UNITS=(resco.service resco-scheduler.service resco-scheduler.timer resco-purge.service
    resco-purge.timer resco-backup.service resco-backup.timer)
RESCO_TIMERS=(resco-scheduler.timer resco-purge.timer resco-backup.timer)

# shellcheck source=scripts/lib/signature.sh
. "$COMMON_SH_DIR/signature.sh"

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

# Copie les unités systemd d'une version dans /etc/systemd/system et recharge systemd.
install_units() {
    local release="$1" unit
    install -d -m 0755 "$RESCO_SYSTEMD_DIR"
    for unit in "${RESCO_UNITS[@]}"; do
        [[ -f "$release/deploy/systemd/$unit" ]] || die "Unité systemd absente de la version : $unit"
        install -m 0644 -o root -g root "$release/deploy/systemd/$unit" "$RESCO_SYSTEMD_DIR/$unit"
    done
    systemctl daemon-reload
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
