#!/usr/bin/env bash
# =============================================================================
# Rendevo — copie des clés et des sauvegardes HORS du serveur (à faire chaque semaine).
#
# Une sauvegarde qui reste sur le disque du serveur disparaît avec lui (panne, vol, effacement). Et sans les clés de
# /etc/resco/resco.env, une sauvegarde retrouvée ne suffit pas : les liens envoyés aux familles ne marchent plus et
# chaque agent doit réactiver sa double authentification. Ce programme prépare donc deux fichiers CHIFFRÉS (phrase de
# passe choisie à l'écran), à copier sur deux supports différents (clés USB), rangés à deux endroits différents :
#   rendevo-cles-<date>.chiffre        les clés et réglages (dossier /etc/resco) ;
#   rendevo-sauvegarde-<date>.chiffre  une sauvegarde de la base, faite à l'instant.
# Les deux sont séparés exprès : une sauvegarde volée sans les clés ne permet pas de fabriquer les codes des agents.
#
# À lancer en root (raccourci : resco-copie-hors-serveur) :
#     resco-copie-hors-serveur --pour gestion      prépare les deux fichiers dans /home/gestion/rendevo-a-copier/,
#                                                  à récupérer avec WinSCP (connexion avec ce compte)
#     resco-copie-hors-serveur --fait              une fois les fichiers copiés : les retire du serveur et note la date
#     resco-copie-hors-serveur --dsi               la DSI copie elle-même /var/backups/resco et /etc/resco avec ses
#                                                  outils (chiffrés, hors du serveur) : le noter une fois pour toutes
#     resco-copie-hors-serveur --etat              date de la dernière copie
#     resco-copie-hors-serveur --ouvrir FICHIER    déchiffre une copie (reconstruction du serveur, exercice annuel)
#     resco-copie-hors-serveur --aide              cette aide
#
# La phrase de passe (12 caractères au moins) est demandée deux fois à l'écran ; pour un script, variable
# RESCO_COPIE_PHRASE. Notez-la sur papier, rangée à l'abri : sans elle, les copies sont illisibles. Chiffrement :
# openssl (AES-256, clé dérivée de la phrase par PBKDF2), déjà installé sur le serveur.
#
# La date de la dernière copie est notée dans /var/backups/resco/derniere-copie-hors-serveur : l'assistant
# d'installation l'affiche dans ses vérifications (✗ si la dernière copie a plus de 8 jours).
# =============================================================================
set -Eeuo pipefail
umask 077

# readlink -f : le script peut être appelé par un lien (/usr/local/sbin/resco-*).
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"

usage() {
    sed -n '3,/^# =====/p' "$(readlink -f "${BASH_SOURCE[0]}")" | sed 's/^# \{0,1\}//' | head -n -1
}

COPY_DIR_NAME="rendevo-a-copier"
CIPHER=(-aes-256-cbc -pbkdf2 -iter 600000 -md sha256)
PENDING="$RESCO_BACKUP_DIR/.copie-hors-serveur-en-attente"

# phrase_de_passe CONFIRMER : la phrase (sortie standard), lue à l'écran (deux fois si CONFIRMER=1) ou dans
# RESCO_COPIE_PHRASE.
phrase_de_passe() {
    local confirmer="$1" phrase seconde essai
    if [[ -n "${RESCO_COPIE_PHRASE:-}" ]]; then
        printf '%s' "$RESCO_COPIE_PHRASE"
        return 0
    fi
    [[ -r /dev/tty ]] || die "Aucun terminal pour taper la phrase de passe (ou variable RESCO_COPIE_PHRASE)."
    for essai in 1 2 3; do
        read -r -s -p "Phrase de passe des copies (12 caractères au moins, rien ne s'affiche) : " phrase </dev/tty || phrase=""
        printf '\n' >&2
        if [[ "$confirmer" != "1" ]]; then
            printf '%s' "$phrase"
            return 0
        fi
        if [[ ${#phrase} -lt 12 ]]; then
            log_warn "Trop courte (${#phrase} caractères) : 12 au moins, par exemple quatre mots. Recommencez ($essai sur 3)."
            continue
        fi
        read -r -s -p "La même phrase, une seconde fois : " seconde </dev/tty || seconde=""
        printf '\n' >&2
        if [[ "$phrase" == "$seconde" ]]; then
            printf '%s' "$phrase"
            return 0
        fi
        log_warn "Les deux saisies diffèrent. Recommencez ($essai sur 3)."
    done
    die "Phrase de passe non confirmée : rien n'a été préparé. Relancez la commande."
}

# chiffrer SORTIE PHRASE : chiffre l'entrée standard dans SORTIE (la phrase passe par un descripteur, jamais par la
# ligne de commande, visible des autres processus).
chiffrer() {
    openssl enc -e "${CIPHER[@]}" -salt -pass fd:3 -out "$1" 3<<<"$2"
}

dechiffrer() {
    openssl enc -d "${CIPHER[@]}" -pass fd:3 -in "$1" 3<<<"$2"
}

preparer() {
    local user="$1" home dir stamp phrase backup group gid f
    home="$(getent passwd "$user" | cut -d: -f6)" || die "Compte « $user » inconnu sur ce serveur : indiquez votre identifiant (celui de WinSCP), par exemple --pour gestion."
    # RESCO_COPIE_DESTINATION : autre dossier parent que le dossier personnel (essais automatiques).
    home="${RESCO_COPIE_DESTINATION:-$home}"
    [[ -n "$home" && -d "$home" ]] || die "Le compte « $user » n'a pas de dossier personnel : indiquez un autre compte."
    group="$(id -gn "$user")"
    gid="$(id -g "$user")"
    require_command setpriv
    phrase="$(phrase_de_passe 1)"

    step "Sauvegarde de la base, à l'instant"
    if ! backup="$(run_as_resco "$SCRIPT_DIR/backup.sh" --type manuelle | tail -n 1)" || [[ ! -f "$backup" ]]; then
        backup="$(find "$RESCO_BACKUP_DIR" -maxdepth 1 -type f -name 'resco-*Z-*.dump' | sort | tail -n 1)"
        [[ -n "$backup" ]] || die "Aucune sauvegarde disponible et la sauvegarde de l'instant a échoué (message ci-dessus) : rien n'a été préparé."
        log_warn "La sauvegarde de l'instant a échoué : la plus récente est copiée à la place ($(basename "$backup"))."
    fi
    [[ -f "$backup.sha256" ]] || (cd "$RESCO_BACKUP_DIR" && sha256sum "$(basename "$backup")" >"$(basename "$backup").sha256")

    step "Chiffrement des deux fichiers"
    # Sécurité : le compte choisi est maître de son dossier personnel ; il pourrait y poser, pendant l'opération, un
    # lien symbolique vers un fichier de root (/etc/shadow…) que root suivrait en écrivant ou en changeant des droits.
    # Les fichiers sont donc fabriqués, relus et mis à leurs droits dans un dossier temporaire réservé à root (dans
    # /var/tmp, qui est sur disque : une sauvegarde peut être grosse). Le dossier de dépôt est ensuite créé d'un coup
    # (mkdir, qui échoue si le nom existe, lien compris) au nom de root, groupe du compte, droits 0750 : le compte lit
    # et récupère les fichiers avec WinSCP, mais ne peut rien y créer. On y entre (cd -P), on vérifie que c'est bien
    # lui, et les fichiers y sont déplacés par un chemin relatif : rien ne peut plus être détourné.
    PREPARE_TMP="$(mktemp -d "${RESCO_COPIE_TMP:-/var/tmp}/rendevo-copie.XXXXXXXX")" ||
        die "Impossible de créer un dossier de travail dans ${RESCO_COPIE_TMP:-/var/tmp} (disque plein ?) : rien n'a été préparé."
    trap 'rm -rf -- "$PREPARE_TMP"' EXIT
    stamp="$(date +%Y%m%d-%H%M)"
    tar -C / -cf - "${RESCO_ETC#/}" | chiffrer "$PREPARE_TMP/rendevo-cles-$stamp.chiffre" "$phrase"
    tar -C "$(dirname "$backup")" -cf - "$(basename "$backup")" "$(basename "$backup").sha256" |
        chiffrer "$PREPARE_TMP/rendevo-sauvegarde-$stamp.chiffre" "$phrase"
    # Relecture : chaque fichier se déchiffre avec la phrase donnée (sinon rien n'est laissé).
    for f in "$PREPARE_TMP"/*.chiffre; do
        dechiffrer "$f" "$phrase" | tar -tf - >/dev/null || die "Relecture impossible de $(basename "$f") : rien n'a été préparé. Relancez la commande."
    done
    chown "$user:$group" "$PREPARE_TMP"/*.chiffre
    chmod 0400 "$PREPARE_TMP"/*.chiffre

    dir="$home/$COPY_DIR_NAME"
    # Dossier d'une copie précédente (ou nom déjà pris) : retiré. rm ne suit pas les liens symboliques.
    rm -rf -- "$dir"
    if ! (umask 027 && setpriv --regid "$gid" --clear-groups -- mkdir -- "$dir"); then
        die "Impossible de créer le dossier $dir (un fichier ou un dossier du même nom vient d'y être posé ?) : rien n'a été préparé. Relancez la commande."
    fi
    if ! (
        cd -P -- "$dir" || exit 1
        [[ "$(stat -c '%u:%g:%a' .)" == "0:$gid:750" && -z "$(find . -mindepth 1 -maxdepth 1 -print -quit)" ]] || exit 1
        mv -- "$PREPARE_TMP"/*.chiffre ./
    ); then
        rm -rf -- "$dir"
        die "Le dossier $dir a été modifié pendant la préparation : rien n'a été laissé. Relancez la commande."
    fi
    rm -rf -- "$PREPARE_TMP"
    trap - EXIT
    printf '%s\n' "$dir" >"$PENDING"

    cat >&2 <<EOF

Deux fichiers chiffrés sont prêts dans $dir :
  rendevo-cles-$stamp.chiffre        → sur la clé USB n° 1 (les clés)
  rendevo-sauvegarde-$stamp.chiffre  → sur la clé USB n° 2 (les données)
1. Avec WinSCP (connexion avec le compte « $user »), ouvrez le dossier $COPY_DIR_NAME et copiez chaque fichier sur
   sa clé USB. Sur chaque clé, gardez les copies des 4 dernières semaines et supprimez les plus anciennes (les
   données des familles ne doivent pas être gardées plus de 5 semaines).
2. Rangez les deux clés à deux endroits différents, hors du bâtiment si possible (par exemple : coffre de la mairie,
   domicile du responsable). Gardez la phrase de passe sur papier, à l'abri, ailleurs que les clés.
3. Puis tapez ici :  resco-copie-hors-serveur --fait
EOF
}

fait() {
    local dir=""
    if [[ -r "$PENDING" ]]; then dir="$(head -n 1 "$PENDING")"; fi
    if [[ -n "$dir" && "$(basename "$dir")" == "$COPY_DIR_NAME" && -d "$dir" ]]; then
        rm -rf -- "$dir"
        log_info "Fichiers retirés du serveur : $dir"
    fi
    rm -f -- "$PENDING"
    date -u +%F >"$(copie_hors_serveur_temoin)"
    log_info "Copie hors du serveur notée le $(date +%d/%m/%Y). Prochaine copie : dans une semaine, le $(date -d '+7 days' +%d/%m/%Y)."
}

ouvrir() {
    local file="$1" phrase dir
    [[ -f "$file" && -r "$file" ]] || die "Fichier introuvable : $file"
    phrase="$(phrase_de_passe 0)"
    dir="/root/rendevo-copie-ouverte-$(date +%Y%m%d-%H%M%S)"
    install -d -m 0700 "$dir"
    if ! dechiffrer "$file" "$phrase" | tar -C "$dir" --no-same-owner -xf -; then
        rm -rf -- "$dir"
        die "Impossible d'ouvrir $file : phrase de passe différente de celle de la copie, ou fichier abîmé. Rien n'a été modifié."
    fi
    log_info "Copie ouverte dans $dir :"
    (cd "$dir" && find . -type f | sed 's#^\./#  #' | sort) >&2
    if compgen -G "$dir/resco-*.dump" >/dev/null; then
        (cd "$dir" && sha256sum --check --quiet ./*.sha256) && log_info "Empreinte de la sauvegarde conforme."
        cat >&2 <<EOF
Pour remettre ces données en service (application installée) :  resco-restore --remplacer $(ls "$dir"/resco-*.dump)
EOF
    else
        cat >&2 <<EOF
Pour reconstruire le serveur : AVANT de lancer l'assistant d'installation, remettez ces fichiers en place :
    install -d -m 0750 /etc/resco && cp -a $dir/${RESCO_ETC#/}/. /etc/resco/
(l'installation garde un fichier de configuration existant, donc les mêmes clés). Puis supprimez $dir.
EOF
    fi
}

ACTION=""
TARGET=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --pour)
            [[ -n "${2:-}" ]] || die "--pour attend votre identifiant sur le serveur (celui de WinSCP), par exemple --pour gestion."
            ACTION=preparer
            TARGET="$2"
            shift 2
            ;;
        --ouvrir)
            [[ -n "${2:-}" ]] || die "--ouvrir attend le fichier .chiffre à ouvrir."
            ACTION=ouvrir
            TARGET="$2"
            shift 2
            ;;
        --fait | --dsi | --etat)
            ACTION="${1#--}"
            shift
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) die "Option inconnue : $1 (voir --aide)." ;;
    esac
done
[[ -n "$ACTION" ]] || {
    usage
    exit 1
}
require_root
require_command openssl tar sha256sum
case "$ACTION" in
    preparer) preparer "$TARGET" ;;
    fait) fait ;;
    dsi)
        printf 'dsi %s\n' "$(date -u +%F)" >"$(copie_hors_serveur_temoin)"
        log_info "Noté : la DSI copie elle-même $RESCO_BACKUP_DIR et $RESCO_ETC hors du serveur (chiffrés). Pour revenir aux copies sur clé USB : resco-copie-hors-serveur --pour <identifiant>."
        ;;
    etat)
        if etat="$(copie_hors_serveur_etat)"; then
            log_info "Copie hors du serveur : $etat."
        else
            log_warn "Copie hors du serveur : $etat. À faire : resco-copie-hors-serveur --pour <identifiant>."
            exit 1
        fi
        ;;
    ouvrir) ouvrir "$TARGET" ;;
esac
