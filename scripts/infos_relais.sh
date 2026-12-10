#!/usr/bin/env bash
# =============================================================================
# Rendevo — réaffiche les informations à donner à la personne qui gère le relais placé devant ce serveur (Nginx Proxy
# Manager de la DSI, ou autre frontal) : les mêmes qu'à la fin de l'installation (deploy/install.sh).
#
# À lancer en root (raccourci : resco-infos-relais), à tout moment. La commande NE MODIFIE RIEN :
#     sudo resco-infos-relais
#
# Elle affiche :
#   - le nom du site ;
#   - l'adresse IPv4 de ce serveur sur le réseau interne (toutes s'il y en a plusieurs, sans 127.0.0.1 ni les
#     adresses de Docker) ;
#   - le protocole et le port à renseigner dans le relais : http et 80 en mode « derrière le frontal »
#     (install.sh --frontal), https et 443 en mode standard ; lus dans la configuration nginx, puis comparés au port sur
#     lequel nginx écoute vraiment ;
#   - en mode standard, comment passer derrière un relais (installation.md, §7).
# Sans sudo, elle fonctionne aussi, mais ne peut pas vérifier le port sur lequel nginx écoute vraiment.
#
# Options :
#   --aide     affiche cette aide
# =============================================================================
set -Eeuo pipefail

# readlink -f : le script peut être appelé par un lien (/usr/local/sbin/resco-*).
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"
# shellcheck source=scripts/lib/frontal.sh
. "$SCRIPT_DIR/lib/frontal.sh"

usage() {
    sed -n '3,/^# =====/p' "$(readlink -f "${BASH_SOURCE[0]}")" | sed 's/^# \{0,1\}//' | head -n -1
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) die "Option inconnue : $1 (voir --aide)." ;;
    esac
done

# Nom et mode lus dans la configuration en place (resco.env, site nginx).
afficher_infos_relais "" ""
if [[ "$(id -u)" -ne 0 ]]; then
    log_info "(Commande lancée sans être root : le port sur lequel nginx écoute vraiment n'a peut-être pas pu être vérifié.)"
fi
