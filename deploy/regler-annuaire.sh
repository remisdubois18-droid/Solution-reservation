#!/usr/bin/env bash
# =============================================================================
# Rendevo — régler SEULEMENT la connexion des agents par l'annuaire de la collectivité (LDAP / Active Directory),
# après l'installation, sans toucher au reste.
#
# À lancer en root, depuis le dossier de l'archive décompressée (la même version que celle installée) :
#     cd /root/kit-rendevo-0.7.0-rc12/serveur/resco-0.7.0-rc12
#     ./deploy/regler-annuaire.sh
#
# Questions (les réglages en place sont proposés entre crochets : Entrée garde chacun ; le mot de passe du compte de
# service ne s'affiche jamais, Entrée garde celui déjà enregistré) : adresse du contrôleur, connexion sans chiffrement
# (seulement si la DSI l'a décidé), adresse IP du contrôleur, autorité de certification, compte de service, unité des
# agents, groupe, filtre, attribut de l'adresse e-mail, seuil et durée de verrouillage.
# Puis un récapitulatif à confirmer, l'enregistrement dans /etc/resco/resco.env, le redémarrage de l'application et
# le contrôle complet de la connexion (ldap_check). Les agents se connectent ensuite sur la page de connexion unique.
# Retirer la connexion par l'annuaire : docs/exploitation/annuaire-ldap.md, §16.
#
# Options : --reponses FICHIER (sans question), --oui, --aide.
# Journal (sans aucun mot de passe) : /root/resco-regler-annuaire-<date>.log
# =============================================================================
set -Eeuo pipefail
case "${1:-}" in
    -h | --help | --aide)
        sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
        exit 0
        ;;
esac
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/assistant.sh" --partie annuaire "$@"
