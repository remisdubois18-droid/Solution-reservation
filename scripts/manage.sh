#!/usr/bin/env bash
# =============================================================================
# Rendevo — lance une commande de gestion Django sur le serveur de production.
#
# Raccourci installé par deploy/install.sh :  sudo resco-manage <commande> [arguments]
#
# Exemples :
#     sudo resco-manage createadmin --email prenom.nom@exemple.fr --nom "Prénom Nom"
#     sudo resco-manage resetmfa --email prenom.nom@exemple.fr
#         (un e-mail d'activation part ; si les e-mails ne partent pas, ajouter --mot-de-passe-suffit :
#          pendant 3 jours, le mot de passe seul suffit pour enregistrer le nouveau téléphone)
#     sudo resco-manage purge_data --dry-run
#     sudo resco-manage showmigrations
#
# Le script charge /etc/resco/resco.env et lance la commande sous l'utilisateur « resco »
# avec la version en service (lien /opt/resco/current) : c'est exactement le contexte des
# services systemd. Sans argument, la liste des commandes disponibles est affichée.
# =============================================================================
set -Eeuo pipefail

# readlink -f : le script peut être appelé par un lien (/usr/local/sbin/resco-*).
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"

require_root
CURRENT="$(current_release)"
[[ -n "$CURRENT" ]] || die "Aucune version installée ($RESCO_PREFIX/current est absent)."
load_env_file "$RESCO_ENV_FILE"
manage_in "$CURRENT" "${@:-help}"
