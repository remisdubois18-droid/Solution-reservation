#!/usr/bin/env bash
# =============================================================================
# Rendevo — régler SEULEMENT l'ouverture vers l'extérieur, après l'installation, sans toucher au reste.
#
# À lancer en root, depuis le dossier de l'archive décompressée (la même version que celle installée) :
#     cd /root/kit-RESCO-1.4.2/serveur/resco-1.4.2
#     ./deploy/regler-ouverture.sh
#
# Questions (les réglages en place sont proposés entre crochets : Entrée garde chacun) :
#   - nom de domaine du site ;
#   - adresse IP du relais (frontal) de la DSI devant ce serveur, ou aucun (nginx gère alors HTTPS lui-même) ;
#   - réseau d'administration SSH et pare-feu ;
#   - réseau de la supervision autorisé à lire /sante ;
#   - certificat HTTPS (dsi, letsencrypt ou temporaire), seulement sans relais devant ;
#   - adresse publiée pour signaler une faille de sécurité, et date de validité (/.well-known/security.txt, SECURITY.md).
# Puis un récapitulatif à confirmer, le réglage (passage derrière le relais ou retour sans relais : site nginx refait,
# l'ancien est gardé à côté ; changement de nom ; pare-feu ; supervision ; certificat ; security.txt), les vérifications et les
# informations à donner à la personne qui gère le relais.
#
# Options : --reponses FICHIER (sans question), --sans-preparation (pare-feu laissé à la DSI), --oui, --aide.
# Journal (sans aucun mot de passe) : /root/resco-regler-ouverture-<date>.log
# =============================================================================
set -Eeuo pipefail
case "${1:-}" in
    -h | --help | --aide)
        sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
        exit 0
        ;;
esac
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/assistant.sh" --partie ouverture "$@"
