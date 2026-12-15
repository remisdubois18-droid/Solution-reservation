#!/usr/bin/env bash
# =============================================================================
# Rendevo — préparer ou remettre en état SEULEMENT le système : tout ce qui est obligatoire pour que le site
# fonctionne, sans toucher aux réglages du site ni aux données.
#
# À lancer en root, depuis le dossier de l'archive décompressée :
#     cd /root/kit-rendevo-0.7.0-rc12/serveur/resco-0.7.0-rc12
#     ./deploy/regler-systeme.sh
#
# Ce qu'il fait (peut être lancé avant l'installation, ou après, autant de fois que nécessaire) :
#   - contrôle le système : Debian 13, processeur x86-64 ;
#   - installe ou complète les paquets Debian : python3 et python3-venv (Python 3.13), postgresql (base de
#     données), nginx (serveur web), curl, openssl, ca-certificates, nftables (pare-feu), iproute2 ;
#   - démarre PostgreSQL (et nginx si Rendevo est installé) et les active au démarrage du serveur ;
#   - synchronise l'heure (serveurs de temps de la DSI, ou ceux de Debian) ;
#   - active, si demandé, les mises à jour de sécurité automatiques ;
#   - vérifie tout : paquets, Python 3.13, PostgreSQL, heure, mises à jour, espace disque, et, si Rendevo est
#     installé, sa base, nginx, l'application et /sante.
# Il n'y a ni PHP ni autre langage à installer : l'application est écrite en Python, ses bibliothèques sont dans
# l'archive. La base de Rendevo et sa configuration sont créées par l'installation complète (./deploy/assistant.sh).
#
# Options : --reponses FICHIER (sans question), --oui, --aide.
# Journal : /root/resco-regler-systeme-<date>.log
# =============================================================================
set -Eeuo pipefail
case "${1:-}" in
    -h | --help | --aide)
        sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
        exit 0
        ;;
esac
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/assistant.sh" --partie systeme "$@"
