#!/usr/bin/env bash
# =============================================================================
# Rendevo — mise à jour d'une seule partie du serveur, l'APPLICATION ou le SYSTÈME, toutes les réponses déjà données.
#
# Une seule question possible, avant de commencer, pour l'application seulement : l'adresse e-mail des alertes, si ce
# serveur n'a jamais eu ce réglage (installé avant la 1.5.0). Sans écran, elle n'est pas posée : un rappel s'affiche.
#
# Ce modèle donne DEUX scripts, fabriqués pour une seule version par scripts/build_release.sh et rangés ensemble
# (dossier serveur/) dans le kit kit-RESCO-@VERSION@.zip :
#   Rendevo-mise-a-jour-application-@VERSION@.sh   Rendevo seulement, vers la version @VERSION@ ; Debian n'est pas
#                                                  touché et le serveur n'est jamais redémarré ;
#   Rendevo-mise-a-jour-systeme-@VERSION@.sh       logiciels de Debian seulement (correctifs, PostgreSQL, nginx,
#                                                  noyau…) ; Rendevo reste à sa version.
# Les deux sont indépendants : on peut mettre à jour l'application sans pousser une mise à jour du système pas encore
# éprouvée, ou l'inverse. Pour tout mettre à jour : l'application, puis le système.
# Chacun contient l'empreinte de l'archive resco-@VERSION@.tar.gz : rien à taper ni à comparer.
#
# À lancer en root, sur le serveur où Rendevo est déjà installé, une fois le kit décompressé dans /root :
#     cd /root/kit-RESCO-@VERSION@/serveur
#     bash Rendevo-mise-a-jour-application-@VERSION@.sh      (l'application)
#     bash Rendevo-mise-a-jour-systeme-@VERSION@.sh          (le système)
#
# L'archive resco-@VERSION@.tar.gz est cherchée à côté de ce script, puis dans /root.
#
# Dans l'ordre :
#   1. empreinte de l'archive vérifiée : un kit abîmé ou modifié est refusé, et rien n'est changé ;
#   2. mise à jour par l'outil du kit, toutes les réponses déjà données :
#      - application (resco-mise-a-jour --rendevo) : sauvegarde, nouvelle version de Rendevo, contrôle du site ; en cas
#        d'échec, l'ancienne version revient toute seule ;
#      - système (resco-mise-a-jour --debian) : logiciels de Debian, si le serveur joint le miroir ou le proxy prévu
#        par la DSI (sinon rien n'est changé), après une sauvegarde de la base ; Rendevo est ensuite redémarré et
#        contrôlé ;
#   3. système seulement : redémarrage du serveur à la fin, si Debian le demande (nouveau noyau) ; le site est coupé
#      environ une minute.
#
# Options :
#   --sans-redemarrage   (système) ne redémarre jamais le serveur : le bilan dit s'il faut le faire
#   --aide               cette aide
#
# Journal : /var/log/resco-mise-a-jour/ (un fichier par lancement).
#
# Codes de sortie : 0 tout est fait (ou déjà à jour) ; 1 rien n'a pu se faire, sans dommage (kit absent ou refusé,
# Rendevo pas installé ici, sources de Debian injoignables, ancienne version de Rendevo remise en service) ;
# 2 INTERVENTION nécessaire (voir le bilan et docs/exploitation/incident.md).
#
# Sécurité : l'empreinte écrite dans ce script, comme « sha256sum -c SHA256SUMS » lancé avant lui dans le dossier du
# kit, repère une archive incomplète ou abîmée pendant une copie ; rien n'est à recevoir à part. Elle ne prouve pas
# que le kit vient de l'auteur (ce script voyage avec lui) : si la DSI a installé la clé de l'auteur et que le kit est
# signé, la signature est vérifiée en plus.
# =============================================================================
set -Eeuo pipefail
umask 077

# Valeurs écrites par scripts/build_release.sh.
VERSION="@VERSION@"
EMPREINTE="@EMPREINTE@"
# Partie mise à jour : application (Rendevo seulement) ou systeme (Debian seulement).
PARTIE="@PARTIE@"

# Emplacements (modifiables par variable d'environnement, pour les essais) : les mêmes que resco-mise-a-jour.
RESCO_PREFIX="${RESCO_PREFIX:-/opt/resco}"
RESCO_KIT_DIRS="${RESCO_KIT_DIRS:-/root}"
RESCO_MAJ_WORK="${RESCO_MAJ_WORK:-/var/lib/resco-mise-a-jour}"

info() { printf '%s\n' "$*" >&2; }
stop() {
    printf '\nERREUR : %s\n' "$1" >&2
    printf "Rien n'a été modifié.\n" >&2
    exit 1
}
usage() {
    sed -n '3,/^# =====/p' "$(readlink -f "${BASH_SOURCE[0]}")" | sed 's/^# \{0,1\}//' | head -n -1
}

REBOOT=1
while [[ $# -gt 0 ]]; do
    case "$1" in
        --sans-redemarrage) REBOOT=0; shift ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) stop "Option inconnue : $1 (voir --aide)." ;;
    esac
done

# Le modèle lui-même (dans le dépôt ou dans une version installée) ne met rien à jour.
if [[ ! "$VERSION" =~ ^[0-9]+(\.[0-9]+){1,2}([A-Za-z0-9._+-]*)$ || ! "$EMPREINTE" =~ ^[0-9a-f]{64}$ ||
    ! "$PARTIE" =~ ^(application|systeme)$ ]]; then
    stop "Ce fichier est le modèle des scripts de mise à jour : utilisez Rendevo-mise-a-jour-application-<version>.sh ou Rendevo-mise-a-jour-systeme-<version>.sh, rangés dans le kit de chaque version."
fi
[[ "$(id -u)" -eq 0 ]] || stop "À lancer en root : tapez « su - », puis relancez la commande."
for tool in sha256sum tar find; do
    command -v "$tool" >/dev/null 2>&1 || stop "Commande $tool introuvable sur ce serveur."
done

KIT_NAME="resco-$VERSION.tar.gz"
if [[ "$PARTIE" == "application" ]]; then
    info "Rendevo : mise à jour de l'APPLICATION seulement, vers la version $VERSION. Debian n'est pas touché."
else
    info "Rendevo : mise à jour du SYSTÈME seulement (logiciels de Debian), sans question. Rendevo reste à sa version."
fi

# --- 1. Le kit, vérifié --------------------------------------------------------------------------------------------
SELF_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
CANDIDATES=()
if [[ -f "$SELF_DIR/$KIT_NAME" ]]; then CANDIDATES+=("$SELF_DIR/$KIT_NAME"); fi
for dir in $RESCO_KIT_DIRS; do
    [[ -d "$dir" ]] || continue
    while IFS= read -r -d '' file; do
        [[ "$file" == "$SELF_DIR/$KIT_NAME" ]] || CANDIDATES+=("$file")
    done < <(find "$dir" -maxdepth 3 -type f -name "$KIT_NAME" -print0 2>/dev/null)
done
if [[ "${#CANDIDATES[@]}" -eq 0 ]]; then
    stop "Kit $KIT_NAME introuvable. Décompressez de nouveau le kit dans /root (python3 -m zipfile -e kit-RESCO-$VERSION.zip /root), puis relancez depuis le dossier /root/kit-RESCO-$VERSION/serveur."
fi
KIT=""
for file in "${CANDIDATES[@]}"; do
    if [[ "$(sha256sum "$file" | cut -c1-64)" == "$EMPREINTE" ]]; then
        KIT="$file"
        break
    fi
done
if [[ -z "$KIT" ]]; then
    info "Kit trouvé, mais pas celui attendu (abîmé pendant la copie, ou modifié) :"
    for file in "${CANDIDATES[@]}"; do info "    $file"; done
    stop "Recopiez le kit dans /root et décompressez-le de nouveau, puis relancez. Si cela continue, appelez la personne qui vous l'a remis."
fi
info "Kit vérifié : $KIT (empreinte conforme)."

if [[ ! -L "$RESCO_PREFIX/current" ]]; then
    stop "Rendevo n'est pas installé sur ce serveur : ce script met à jour une installation existante. Pour une première installation, suivez la partie C du dossier d'exploitation (installer sur un serveur neuf)."
fi
if [[ -r "$RESCO_PREFIX/current/VERSION" ]]; then
    info "Version en service : $(tr -d '[:space:]' <"$RESCO_PREFIX/current/VERSION")."
fi

# --- 2. L'outil de mise à jour du kit, dans un dossier de root -------------------------------------------------------
# Copie dans un dossier fermé aux autres comptes, vérifiée de nouveau : le kit ne peut plus changer entre la
# vérification et l'ouverture. Seul le dossier scripts/ en est sorti, puis la copie est retirée (l'outil fait la
# sienne). Les dossiers laissés par un lancement précédent (redémarrage du serveur) sont retirés.
install -d -m 0700 "$RESCO_MAJ_WORK"
# Un seul script à la fois (application ou système) : un second effacerait le dossier de travail du premier.
exec 8>"$RESCO_MAJ_WORK/verrou-automatique"
if command -v flock >/dev/null 2>&1 && ! flock -n 8; then
    stop "Une autre mise à jour est déjà en cours sur ce serveur : attendez qu'elle se termine."
fi
find "$RESCO_MAJ_WORK" -mindepth 1 -maxdepth 1 -type d -name 'automatique.*' -exec rm -rf -- '{}' + 2>/dev/null || true
WORK="$(mktemp -d "$RESCO_MAJ_WORK/automatique.XXXXXX")"
trap 'rm -rf -- "$WORK"' EXIT
cp -- "$KIT" "$WORK/$KIT_NAME" 2>/dev/null ||
    stop "Copie du kit impossible dans $RESCO_MAJ_WORK : place insuffisante sur le disque ?"
[[ "$(sha256sum "$WORK/$KIT_NAME" | cut -c1-64)" == "$EMPREINTE" ]] ||
    stop "Le kit a changé pendant la copie : relancez."
tar -xzf "$WORK/$KIT_NAME" -C "$WORK" --no-same-owner "resco-$VERSION/scripts" 2>/dev/null ||
    stop "Le kit ne s'ouvre pas (dossier resco-$VERSION/scripts absent)."
rm -f -- "$WORK/$KIT_NAME"
TOOL="$WORK/resco-$VERSION/scripts/mise_a_jour.sh"
[[ -f "$TOOL" ]] || stop "Le kit ne contient pas l'outil de mise à jour (scripts/mise_a_jour.sh)."

# Adresse des alertes (scripts/lib/common.sh) : posée ici, car l'outil est lancé sans écran ; deploy/upgrade.sh du kit
# lit la réponse et l'enregistre après la sauvegarde. Jamais posée si la version est déjà en service, ni si
# la question ne se verrait pas (messages envoyés dans un fichier).
if [[ "$PARTIE" == "application" && -t 0 && -t 2 && "$(cat "$RESCO_PREFIX/current/VERSION" 2>/dev/null)" != "$VERSION" ]] &&
    bash -c '. "$1"; alertes_jamais_reglees' _ "$WORK/resco-$VERSION/scripts/lib/common.sh"; then
    RESCO_ALERTES_REPONSE="$(bash -c '. "$1"; demander_alertes' _ "$WORK/resco-$VERSION/scripts/lib/common.sh")" ||
        stop "Mise à jour abandonnée à la question."
    export RESCO_ALERTES_REPONSE
fi

# --- 3. Mise à jour d'une seule partie -----------------------------------------------------------------
# Entrée vide (</dev/null) : aucune question ne peut attendre une réponse ; --oui donne celles des deux outils
# (resco-mise-a-jour et deploy/upgrade.sh), --empreinte remplace la comparaison à l'écran.
if [[ "$PARTIE" == "application" ]]; then
    # Jamais de redémarrage : le serveur n'a pas changé (le bilan rappelle seulement un redémarrage déjà en attente).
    OPTIONS=(--rendevo --oui --kit "$KIT" --empreinte "$EMPREINTE")
    FAIT="Mise à jour de l'application terminée."
else
    OPTIONS=(--debian --oui)
    if [[ "$REBOOT" == "1" ]]; then OPTIONS+=(--redemarrer); fi
    FAIT="Mise à jour du système terminée."
fi
CODE=0
bash "$TOOL" "${OPTIONS[@]}" </dev/null || CODE=$?

case "$CODE" in
    0) info "$FAIT" ;;
    1) info "La mise à jour n'a pas pu se faire, sans dommage : voir le bilan ci-dessus (journal dans /var/log/resco-mise-a-jour/)." ;;
    *) info "INTERVENTION nécessaire : voir le bilan ci-dessus et docs/exploitation/incident.md (journal dans /var/log/resco-mise-a-jour/)." ;;
esac
exit "$CODE"
