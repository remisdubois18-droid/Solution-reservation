#!/usr/bin/env bash
# =============================================================================
# Rendevo — relance de l'application après une mise à jour des paquets Debian (SRV-12).
#
# Les correctifs de sécurité installés chaque nuit (unattended-upgrades) remplacent les fichiers sur le disque, mais
# un programme déjà lancé garde les ANCIENS en mémoire jusqu'à son redémarrage : sans relance, l'application continuait
# avec l'ancienne bibliothèque (OpenSSL, Python…) parfois pendant des semaines. APT appelle ce programme après chaque
# installation de paquets (fichier /etc/apt/apt.conf.d/85resco-relance, posé par deploy/assistant.sh avec les mises à
# jour automatiques ; également après un « apt upgrade » à la main). Il :
#   - relance resco.service (systemctl try-restart : rien s'il est arrêté) si l'un de ses processus utilise encore un
#     fichier du système remplacé par la mise à jour (« (deleted) » dans /proc/<pid>/maps ou /proc/<pid>/exe, sous /usr
#     ou /lib) ; la relance est brève (quelques secondes), les visiteurs voient au pire la page de maintenance ;
#   - ne redémarre JAMAIS le serveur. Si une mise à jour le demande (noyau, bibliothèque C : /run/reboot-required), il
#     l'écrit seulement dans le journal système ; /sante (« reboot_required ») et les vérifications de l'assistant le
#     signalent aussi. Le redémarrage du serveur reste une décision de la DSI, à planifier.
# N'arrête jamais APT : sort toujours avec le code 0. Messages dans le journal système (journalctl -t resco-relance).
#
# Usage (à la main, pour essayer) :  /opt/resco/current/scripts/relance_apres_paquets.sh
# =============================================================================
set -uo pipefail

SERVICE="${RESCO_RELANCE_SERVICE:-resco.service}"
PROC_DIR="${RESCO_PROC_DIR:-/proc}"
CGROUP_DIR="${RESCO_CGROUP_DIR:-/sys/fs/cgroup}"
REBOOT_FILE="${RESCO_REBOOT_REQUIRED_FILE:-/run/reboot-required}"

journal() {
    logger -t resco-relance -- "$1" 2>/dev/null || true
    printf 'resco-relance : %s\n' "$1" >&2
}

# processus_du_service : PID des processus du service (cgroup du service ; à défaut, son processus principal).
processus_du_service() {
    local main cgroup
    main="$(systemctl show -p MainPID --value "$SERVICE" 2>/dev/null)"
    [[ "$main" =~ ^[0-9]+$ && "$main" != 0 ]] || return 0
    cgroup="$(systemctl show -p ControlGroup --value "$SERVICE" 2>/dev/null)"
    if [[ -n "$cgroup" && -r "$CGROUP_DIR$cgroup/cgroup.procs" ]]; then
        cat -- "$CGROUP_DIR$cgroup/cgroup.procs"
    else
        printf '%s\n' "$main"
    fi
}

# utilise_un_fichier_remplace PID : 0 si le processus utilise un fichier du système (sous /usr ou /lib) supprimé ou
# remplacé depuis son lancement. Les fichiers temporaires supprimés exprès (/tmp, /dev/shm, memfd) ne comptent pas.
utilise_un_fichier_remplace() {
    local pid="$1" exe
    exe="$(readlink -- "$PROC_DIR/$pid/exe" 2>/dev/null || true)"
    if [[ "$exe" =~ ^/(usr|lib)[^[:space:]]*\ \(deleted\)$ ]]; then return 0; fi
    grep -qE '[[:space:]]/(usr|lib)[^[:space:]]* \(deleted\)$' -- "$PROC_DIR/$pid/maps" 2>/dev/null
}

relance=0
while IFS= read -r pid; do
    [[ "$pid" =~ ^[0-9]+$ ]] || continue
    if utilise_un_fichier_remplace "$pid"; then
        relance=1
        break
    fi
done < <(processus_du_service)

if [[ "$relance" == "1" ]]; then
    if systemctl try-restart "$SERVICE" >/dev/null 2>&1; then
        journal "$SERVICE relancé : il utilisait encore des fichiers remplacés par la mise à jour des paquets."
    else
        journal "$SERVICE n'a pas pu être relancé après la mise à jour des paquets : systemctl status $SERVICE."
    fi
fi

if [[ -e "$REBOOT_FILE" ]]; then
    paquets="$(paste -sd ' ' -- "$REBOOT_FILE.pkgs" 2>/dev/null || true)"
    journal "Redémarrage du SERVEUR demandé par la mise à jour${paquets:+ de : $paquets} ($REBOOT_FILE). Rien n'est redémarré automatiquement : à planifier avec la DSI."
fi
exit 0
