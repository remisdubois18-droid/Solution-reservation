#!/usr/bin/env bash
# =============================================================================
# Rendevo — copie des clés et des sauvegardes HORS du serveur (à faire chaque semaine).
#
# Une sauvegarde qui reste sur le disque du serveur disparaît avec lui (panne, vol, effacement). Et sans les clés de
# /etc/resco/resco.env, une sauvegarde retrouvée ne suffit pas : les liens envoyés aux familles ne marchent plus et
# chaque agent doit réactiver sa double authentification. Ce programme prépare donc deux fichiers CHIFFRÉS, chacun
# avec SA phrase de passe (deux phrases différentes, choisies à l'écran), à copier sur deux supports différents (clés
# USB), rangés à deux endroits différents :
#   rendevo-cles-<date>.chiffre        les clés et réglages (dossier /etc/resco), phrase « des clés » ;
#   rendevo-sauvegarde-<date>.chiffre  une sauvegarde de la base, faite à l'instant, phrase « de la sauvegarde ».
# Les deux sont séparés exprès : une sauvegarde volée sans les clés ne permet pas de fabriquer les codes des agents ni
# les liens des familles. Deux phrases, gardées par deux personnes différentes : quelqu'un qui obtient les deux clés
# USB et UNE phrase n'ouvre qu'un des deux fichiers.
#
# À lancer en root (raccourci : resco-copie-hors-serveur) :
#     resco-copie-hors-serveur --pour root         prépare les deux fichiers dans /root/rendevo-a-copier/ (avec le
#                                                  kit, dans /root), à récupérer avec l'outil de copie habituel ;
#                                                  --pour <compte> : dans le dossier personnel de ce compte, si l'outil
#                                                  se connecte avec lui
#     resco-copie-hors-serveur --fait              une fois les fichiers copiés : les retire du serveur et note la date
#     resco-copie-hors-serveur --dsi               la DSI copie elle-même /var/backups/resco et /etc/resco avec ses
#                                                  outils (chiffrés, hors du serveur) : le noter une fois pour toutes
#     resco-copie-hors-serveur --etat              date de la dernière copie
#     resco-copie-hors-serveur --ouvrir FICHIER    déchiffre une copie (reconstruction du serveur, exercice annuel)
#     resco-copie-hors-serveur --aide              cette aide
#
# Chaque phrase de passe (12 caractères au moins) est demandée deux fois à l'écran ; les deux doivent être
# différentes. Pour un script : RESCO_COPIE_PHRASE_CLES et RESCO_COPIE_PHRASE_BASE (préparation), RESCO_COPIE_PHRASE
# (--ouvrir, la phrase du fichier ouvert). Notez chaque phrase sur papier, rangée à l'abri par une personne différente :
# sans elle, la copie correspondante est illisible. Chiffrement avec contrôle d'intégrité : gpg (paquet Debian « gpg »,
# installé par install.sh ; sur un serveur plus ancien : apt-get install gpg), AES-256, clé dérivée de la phrase
# (S2K itéré, SHA-512), paquet chiffré avec code de détection des modifications (MDC) : un fichier abîmé, modifié ou
# remplacé par un fichier non chiffré est refusé à l'ouverture (ligne d'état de gpg vérifiée). Les copies faites avant cette version (openssl, une seule phrase, sans contrôle
# d'intégrité) s'ouvrent encore avec --ouvrir, avec un avertissement.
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
# Chiffrement des nouvelles copies (gpg, chiffrement symétrique avec contrôle d'intégrité). Sans agent ni trousseau
# de root : un dossier gpg temporaire, réservé à root, est créé pour chaque opération puis effacé.
GPG_CIPHER=(--symmetric --cipher-algo AES256 --s2k-mode 3 --s2k-digest-algo SHA512 --s2k-count 65011712)
# Ancien format (copies faites avant la version qui a introduit gpg) : seulement pour les ouvrir.
LEGACY_CIPHER=(-aes-256-cbc -pbkdf2 -iter 600000 -md sha256)
# Copie préparée, en attente de « --fait » (chemin du dossier de dépôt). Rangée dans $RESCO_ETC, dossier de root où le
# compte de l'application ne peut rien écrire : root y lit le dossier qu'il supprimera. Avant (SRV-07), elle était dans
# le dossier des sauvegardes, qui appartient à ce compte : il pouvait y poser un lien symbolique que root suivait en
# écrivant, ou y désigner un autre dossier à supprimer. L'ancien emplacement est encore lu (copie préparée avant la
# mise à jour), mais seulement s'il a été écrit par root.
PENDING="$RESCO_ETC/.copie-hors-serveur-en-attente"
PENDING_ANCIEN="$RESCO_BACKUP_DIR/.copie-hors-serveur-en-attente"

# ecrire_comme_resco FICHIER TEXTE : écrit TEXTE (et un saut de ligne) dans FICHIER, rangé dans le dossier des
# sauvegardes, qui appartient au compte de l'application. Écrit AVEC LES DROITS DE CE COMPTE, dans un fichier temporaire
# renommé ensuite (mv -T) : un lien symbolique posé à ce nom est remplacé, jamais suivi, et root n'écrit jamais dans ce
# dossier (SRV-07).
ecrire_comme_resco() {
    # (Texte d'un programme lancé par sh : pas d'expansion ici.)
    # shellcheck disable=SC2016
    run_as_resco sh -c 'umask 077; t="$(mktemp "$(dirname "$1")/.resco-ecriture.XXXXXXXX")" || exit 1
        if printf "%s\n" "$2" >"$t" && mv -fT -- "$t" "$1"; then exit 0; fi
        rm -f -- "$t"; exit 1' _ "$1" "$2"
}

# sauvegarde_du_dossier FICHIER : 0 si FICHIER est une sauvegarde rangée directement dans le dossier des sauvegardes
# (resco-….dump, fichier ordinaire, pas un lien). Le chemin vient du compte de l'application (backup.sh) : root ne lit
# ni n'écrit rien ailleurs sur sa seule parole.
sauvegarde_du_dossier() {
    [[ "$(dirname -- "$1")" == "${RESCO_BACKUP_DIR%/}" && "$(basename -- "$1")" == resco-*.dump && -f "$1" && ! -L "$1" ]]
}

# phrase_de_passe CONFIRMER LIBELLÉ VARIABLE [INVITE] : la phrase (sortie standard), lue dans la variable
# d'environnement VARIABLE si elle est renseignée, sinon à l'écran (deux fois si CONFIRMER=1). LIBELLÉ dit de quelle
# phrase il s'agit ; INVITE, le texte affiché (écrit en entier par l'appelant : le dossier d'exploitation le cite).
phrase_de_passe() {
    local confirmer="$1" libelle="$2" variable="$3" invite="${4:-}" phrase seconde essai
    if [[ -z "$invite" ]]; then invite="Phrase de passe $libelle (12 caractères au moins, rien ne s'affiche) : "; fi
    phrase="${!variable:-}"
    if [[ -n "$phrase" ]]; then
        if [[ "$confirmer" == "1" && ${#phrase} -lt 12 ]]; then
            die "$variable : phrase trop courte (${#phrase} caractères) : 12 au moins. Rien n'a été préparé."
        fi
        printf '%s' "$phrase"
        return 0
    fi
    [[ -r /dev/tty ]] || die "Aucun terminal pour taper la phrase de passe $libelle (ou variable $variable)."
    for essai in 1 2 3; do
        read -r -s -p "$invite" phrase </dev/tty || phrase=""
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

# gpg_cmd DOSSIER_GPG ARGUMENTS… : gpg sans agent, sans trousseau de root, sans mémoire des phrases ; la phrase est
# lue sur le descripteur 3 (jamais sur la ligne de commande, visible des autres processus).
gpg_cmd() {
    local home="$1"
    shift
    gpg --homedir "$home" --batch --quiet --no-tty --no-autostart --no-symkey-cache --no-options --yes \
        --passphrase-fd 3 --pinentry-mode loopback "$@"
}

# chiffrer DOSSIER_GPG SORTIE PHRASE : chiffre l'entrée standard dans SORTIE.
chiffrer() {
    gpg_cmd "$1" "${GPG_CIPHER[@]}" --output "$2" 3<<<"$3"
}

# ancien_format FICHIER : 0 si FICHIER a été chiffré par une version précédente (openssl enc, en-tête « Salted__ »).
ancien_format() {
    [[ "$(head -c 8 -- "$1" 2>/dev/null)" == "Salted__" ]]
}

# dechiffrement_verifie FICHIER_ETAT : 0 si la ligne d'état de gpg montre UN seul contenu, lu À L'INTÉRIEUR d'un
# paquet chiffré par phrase de passe, déchiffré et dont le code de détection des modifications (MDC) est bon. Sans ce
# contrôle, un message OpenPGP NON chiffré (gpg --store), mis à la place d'une copie, sortirait avec le code 0 quelle
# que soit la phrase tapée.
dechiffrement_verifie() {
    awk '
        $1 != "[GNUPG:]" { next }
        $2 == "BEGIN_DECRYPTION" { begun = 1 }
        $2 == "PLAINTEXT" { plain++; if (!begun) bad = 1 }
        $2 == "DECRYPTION_OKAY" { okay = 1 }
        $2 == "GOODMDC" { mdc = 1 }
        $2 == "BADMDC" || $2 == "DECRYPTION_FAILED" || $2 == "ERROR" || $2 == "FAILURE" { bad = 1 }
        END { exit !(begun && okay && mdc && plain == 1 && !bad) }
    ' "$1"
}

# dechiffrer DOSSIER_GPG FICHIER PHRASE : écrit le contenu déchiffré sur la sortie standard. Code de sortie non nul
# si la phrase est fausse, si le fichier a été abîmé ou modifié, ou s'il n'est pas chiffré (gpg ne le dit qu'À LA
# FIN : ne rien utiliser de ce qui est sorti avant d'avoir vérifié le code de sortie).
dechiffrer() {
    if ancien_format "$2"; then
        require_command openssl
        openssl enc -d "${LEGACY_CIPHER[@]}" -pass fd:3 -in "$2" 3<<<"$3"
    else
        rm -f -- "$1/etat"
        gpg_cmd "$1" --status-file "$1/etat" --decrypt -- "$2" 3<<<"$3" || return 1
        dechiffrement_verifie "$1/etat" || {
            log_warn "$(basename -- "$2") : ce fichier n'est pas une copie chiffrée intacte (contrôle d'intégrité absent ou faux)."
            return 1
        }
    fi
}

preparer() {
    local user="$1" home home_id dir stamp phrase_cles phrase_base backup group gid rc empreinte
    home="$(getent passwd "$user" | cut -d: -f6)" || die "Compte « $user » inconnu sur ce serveur : indiquez root, ou votre identifiant sur le serveur : --pour root."
    # RESCO_COPIE_DESTINATION : autre dossier parent que le dossier personnel (essais automatiques).
    home="${RESCO_COPIE_DESTINATION:-$home}"
    [[ -n "$home" && -d "$home" ]] || die "Le compte « $user » n'a pas de dossier personnel : indiquez un autre compte."
    group="$(id -gn "$user")"
    gid="$(id -g "$user")"
    if [[ -n "${RESCO_COPIE_PHRASE:-}" && -z "${RESCO_COPIE_PHRASE_CLES:-}${RESCO_COPIE_PHRASE_BASE:-}" ]]; then
        log_warn "RESCO_COPIE_PHRASE ne sert plus qu'à --ouvrir : la préparation demande deux phrases différentes (RESCO_COPIE_PHRASE_CLES et RESCO_COPIE_PHRASE_BASE)."
    fi
    log_info "Deux phrases de passe DIFFÉRENTES vont être demandées : celle des clés, puis celle de la sauvegarde. Chacune sera gardée par une personne différente."
    phrase_cles="$(phrase_de_passe 1 "des CLÉS" RESCO_COPIE_PHRASE_CLES \
        "Phrase de passe des CLÉS, fichier rendevo-cles (12 caractères au moins, rien ne s'affiche) : ")"
    phrase_base="$(phrase_de_passe 1 "de la SAUVEGARDE" RESCO_COPIE_PHRASE_BASE \
        "Phrase de passe de la SAUVEGARDE, fichier rendevo-sauvegarde (12 caractères au moins, rien ne s'affiche) : ")"
    [[ "$phrase_cles" != "$phrase_base" ]] ||
        die "Les deux phrases de passe sont identiques : choisissez-en deux différentes, gardées par deux personnes différentes. Rien n'a été préparé."
    # Les phrases sont lues : elles ne passent pas dans l'environnement des programmes lancés ensuite (backup.sh et
    # pg_dump tournent sous le compte resco, qui pourrait lire leur environnement).
    unset RESCO_COPIE_PHRASE_CLES RESCO_COPIE_PHRASE_BASE RESCO_COPIE_PHRASE

    step "Sauvegarde de la base, à l'instant"
    if ! backup="$(run_as_resco "$SCRIPT_DIR/backup.sh" --type manuelle | tail -n 1)" || ! sauvegarde_du_dossier "$backup"; then
        backup="$(find "$RESCO_BACKUP_DIR" -maxdepth 1 -type f -name 'resco-*Z-*.dump' | sort | tail -n 1)"
        [[ -n "$backup" ]] || die "Aucune sauvegarde disponible et la sauvegarde de l'instant a échoué (message ci-dessus) : rien n'a été préparé."
        log_warn "La sauvegarde de l'instant a échoué : la plus récente est copiée à la place ($(basename "$backup"))."
    fi
    if [[ ! -f "$backup.sha256" || -L "$backup.sha256" ]]; then
        # Empreinte absente (ou lien) : calculée ET écrite avec les droits du compte de l'application (SRV-07) : root ne
        # lit pas un fichier que ce compte aurait remplacé, entre-temps, par un lien vers un fichier de root.
        # (Texte d'un programme lancé par sh : pas d'expansion ici.)
        # shellcheck disable=SC2016
        empreinte="$(run_as_resco sh -c 'cd "$1" && sha256sum -- "$2"' _ "$RESCO_BACKUP_DIR" "$(basename "$backup")")" ||
            empreinte=""
        if [[ -z "$empreinte" ]] || ! ecrire_comme_resco "$backup.sha256" "$empreinte"; then
            die "Impossible d'écrire l'empreinte de la sauvegarde dans $RESCO_BACKUP_DIR (message ci-dessus) : rien n'a été préparé."
        fi
    fi

    step "Chiffrement des deux fichiers"
    # Sécurité : le compte choisi est maître de son dossier personnel ; il pourrait y poser, pendant l'opération, un
    # lien symbolique vers un fichier de root (/etc/shadow…) que root suivrait en écrivant ou en changeant des droits.
    # Les fichiers sont donc fabriqués, relus et mis à leurs droits dans un dossier temporaire réservé à root (dans
    # /var/tmp, qui est sur disque : une sauvegarde peut être grosse). Le dossier de dépôt est ensuite créé d'un coup
    # par root, fermé à tous (mkdir -m 0700, qui échoue si le nom existe, lien compris). On y entre (cd -P) et on
    # vérifie que c'est bien lui : à root, vide, rangé directement dans le dossier personnel (le compte a pu, entre
    # les deux, l'échanger contre un lien vers un autre dossier vide de root). Puis on lui donne, en agissant sur
    # « . » (l'inode vérifié, sans suivre aucun chemin du compte), le groupe du compte et les droits 0750, quels que
    # soient ceux hérités du dossier personnel (bit setgid, ACL par défaut posée par la DSI) : le compte lit et
    # récupère les fichiers avec WinSCP, mais ne peut rien y créer. Les fichiers y sont enfin déplacés par un chemin
    # relatif : rien ne peut plus être détourné.
    PREPARE_TMP="$(mktemp -d "${RESCO_COPIE_TMP:-/var/tmp}/rendevo-copie.XXXXXXXX")" ||
        die "Impossible de créer un dossier de travail dans ${RESCO_COPIE_TMP:-/var/tmp} (disque plein ?) : rien n'a été préparé."
    trap 'rm -rf -- "$PREPARE_TMP"' EXIT
    install -d -m 0700 "$PREPARE_TMP/gpg"
    stamp="$(date +%Y%m%d-%H%M)"
    tar -C / -cf - "${RESCO_ETC#/}" | chiffrer "$PREPARE_TMP/gpg" "$PREPARE_TMP/rendevo-cles-$stamp.chiffre" "$phrase_cles" ||
        die "Chiffrement des clés impossible (raison ci-dessus) : rien n'a été préparé."
    tar -C "$(dirname "$backup")" -cf - "$(basename "$backup")" "$(basename "$backup").sha256" |
        chiffrer "$PREPARE_TMP/gpg" "$PREPARE_TMP/rendevo-sauvegarde-$stamp.chiffre" "$phrase_base" ||
        die "Chiffrement de la sauvegarde impossible (raison ci-dessus) : rien n'a été préparé."
    # Relecture : chaque fichier se déchiffre avec SA phrase, intégrité vérifiée (sinon rien n'est laissé).
    dechiffrer "$PREPARE_TMP/gpg" "$PREPARE_TMP/rendevo-cles-$stamp.chiffre" "$phrase_cles" | tar -tf - >/dev/null ||
        die "Relecture impossible de rendevo-cles-$stamp.chiffre : rien n'a été préparé. Relancez la commande."
    dechiffrer "$PREPARE_TMP/gpg" "$PREPARE_TMP/rendevo-sauvegarde-$stamp.chiffre" "$phrase_base" | tar -tf - >/dev/null ||
        die "Relecture impossible de rendevo-sauvegarde-$stamp.chiffre : rien n'a été préparé. Relancez la commande."
    chown "$user:$group" "$PREPARE_TMP"/*.chiffre
    chmod 0400 "$PREPARE_TMP"/*.chiffre

    dir="$home/$COPY_DIR_NAME"
    # Le dossier personnel lui-même ne peut pas être échangé par le compte (son dossier parent est à root).
    home_id="$(stat -L -c '%d:%i' -- "$home")"
    # Dossier d'une copie précédente (ou nom déjà pris) : retiré. rm ne suit pas les liens symboliques.
    rm -rf -- "$dir"
    if ! (umask 077 && mkdir -m 0700 -- "$dir"); then
        die "Impossible de créer le dossier $dir (raison ci-dessus) : rien n'a été préparé. Relancez la commande ; si le refus revient, indiquez un autre compte avec --pour."
    fi
    # Codes de sortie : 1 = dossier échangé ou modifié, 2 = droits impossibles à poser, 3 = dépôt des fichiers impossible.
    rc=0
    (
        cd -P -- "$dir" || exit 1
        [[ "$(stat -c '%u' .)" == 0 && "$(stat -c '%d:%i' ..)" == "$home_id" &&
            -z "$(find . -mindepth 1 -maxdepth 1 -print -quit)" ]] || exit 1
        # ACL retirée d'abord (setfacl -b redonne au groupe ses droits d'origine), droits posés ensuite. Sans setfacl,
        # l'ACL reste mais chmod la borne : personne d'autre que root ne peut rien créer ici. 00750 et non 0750 :
        # chmod garde sinon le bit setgid d'un dossier.
        if command -v setfacl >/dev/null 2>&1; then setfacl -b . 2>/dev/null || true; fi
        chgrp -- "$gid" . && chmod 00750 . || exit 2
        [[ "$(stat -c '%u:%g:%a' .)" == "0:$gid:750" ]] || exit 2
        mv -- "$PREPARE_TMP"/*.chiffre ./ || exit 3
    ) || rc=$?
    if [[ "$rc" -ne 0 ]]; then
        rm -rf -- "$dir"
        case "$rc" in
            2) die "Impossible de donner au dossier $dir les droits voulus (à root, groupe $group, droits 0750) : rien n'a été laissé. Le dossier personnel de « $user » ne garde sans doute pas les droits des fichiers (partage réseau ?) : indiquez un autre compte avec --pour, dont le dossier personnel est sur ce serveur." ;;
            3) die "Impossible de déposer les fichiers dans $dir (raison ci-dessus, disque plein ?) : rien n'a été laissé. Libérez de la place dans $home, puis relancez la commande." ;;
            *) die "Le dossier $dir a été modifié pendant la préparation : rien n'a été laissé. Relancez la commande." ;;
        esac
    fi
    rm -rf -- "$PREPARE_TMP"
    trap - EXIT
    rm -f -- "$PENDING"
    printf '%s\n' "$dir" >"$PENDING"

    cat >&2 <<EOF

Deux fichiers chiffrés sont prêts dans $dir :
  rendevo-cles-$stamp.chiffre        → sur la clé USB n° 1 (les clés, phrase des clés)
  rendevo-sauvegarde-$stamp.chiffre  → sur la clé USB n° 2 (les données, phrase de la sauvegarde)
1. Avec l'outil de copie habituel (connexion avec le compte « $user »), ouvrez le dossier $dir
   et copiez chaque fichier sur sa clé USB. Sur chaque clé, gardez les copies des 4 dernières semaines et supprimez
   les plus anciennes (les données des familles ne doivent pas être gardées plus de 5 semaines).
2. Rangez les deux clés à deux endroits différents, dans des locaux de la collectivité (par exemple : coffre de la
   mairie, et un second site de la collectivité ; lieux à faire valider par le délégué à la protection des données).
   Chaque phrase de passe est notée sur papier et gardée par une personne différente (l'une celle des clés, l'autre
   celle de la sauvegarde), ailleurs que les clés USB.
3. Puis tapez ici :  resco-copie-hors-serveur --fait
EOF
}

# ecrit_par_root FICHIER : 0 si FICHIER est un fichier ordinaire (pas un lien) appartenant à root.
ecrit_par_root() { [[ -f "$1" && ! -L "$1" && "$(stat -c '%u' -- "$1")" == 0 ]]; }

fait() {
    local dir="" pending
    for pending in "$PENDING" "$PENDING_ANCIEN"; do
        if ecrit_par_root "$pending"; then
            dir="$(head -n 1 -- "$pending")"
            break
        fi
    done
    # Le dossier de dépôt est créé par root (à root, jamais un lien) : on ne supprime rien d'autre.
    if [[ -n "$dir" && "$(basename -- "$dir")" == "$COPY_DIR_NAME" && -d "$dir" && ! -L "$dir" &&
        "$(stat -c '%u' -- "$dir")" == 0 ]]; then
        rm -rf -- "$dir"
        log_info "Fichiers retirés du serveur : $dir"
    fi
    # rm ne suit pas les liens : l'ancien emplacement, dans le dossier des sauvegardes, est retiré sans risque.
    rm -f -- "$PENDING" "$PENDING_ANCIEN"
    ecrire_comme_resco "$(copie_hors_serveur_temoin)" "$(date -u +%F)"
    log_info "Copie hors du serveur notée le $(date +%d/%m/%Y). Prochaine copie : dans une semaine, le $(date -d '+7 days' +%d/%m/%Y)."
}

ouvrir() {
    local file="$1" phrase dir libelle="de cette copie"
    [[ -f "$file" && -r "$file" ]] || die "Fichier introuvable : $file"
    case "$(basename -- "$file")" in
        rendevo-cles-*) libelle="des CLÉS" ;;
        rendevo-sauvegarde-*) libelle="de la SAUVEGARDE" ;;
    esac
    if ancien_format "$file"; then
        log_warn "Copie de l'ancien format (avant gpg) : une seule phrase pour les deux fichiers, et aucun contrôle d'intégrité. Après la reconstruction, refaites une copie : resco-copie-hors-serveur --pour <identifiant>."
    fi
    phrase="$(phrase_de_passe 0 "$libelle" RESCO_COPIE_PHRASE)"
    dir="/root/rendevo-copie-ouverte-$(date +%Y%m%d-%H%M%S)"
    install -d -m 0700 "$dir" "$dir/.gpg"
    # Déchiffré d'abord dans un fichier : gpg ne signale un fichier modifié qu'à la fin. Rien n'est extrait avant que
    # le déchiffrement complet, intégrité comprise, ait réussi.
    if ! dechiffrer "$dir/.gpg" "$file" "$phrase" >"$dir/.copie.tar" || ! tar -C "$dir" --no-same-owner -xf "$dir/.copie.tar"; then
        rm -rf -- "$dir"
        die "Impossible d'ouvrir $file : phrase de passe différente de celle de la copie, ou fichier abîmé ou modifié. Rien n'a été modifié."
    fi
    rm -rf -- "$dir/.copie.tar" "$dir/.gpg"
    log_info "Copie ouverte dans $dir :"
    (cd "$dir" && find . -type f | sed 's#^\./#  #' | sort) >&2
    if compgen -G "$dir/resco-*.dump" >/dev/null; then
        (cd "$dir" && sha256sum --check --quiet ./*.sha256) && log_info "Empreinte de la sauvegarde conforme."
        # Commande seule sur sa ligne, en retrait (comme pour les clés) : copiée-collée telle quelle pendant une
        # reconstruction, la ligne entière doit être une commande (avant : phrase et commande sur la même ligne).
        cat >&2 <<EOF
Pour remettre ces données en service (application installée), copiez-collez la ligne suivante :
    resco-restore --remplacer $(find "$dir" -maxdepth 1 -type f -name 'resco-*.dump' | sort | tail -n 1)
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
            [[ -n "${2:-}" ]] || die "--pour attend root, ou votre identifiant sur le serveur : --pour root."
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
require_command tar sha256sum
if [[ "$ACTION" == preparer || ("$ACTION" == ouvrir && -f "$TARGET" && ! "$(head -c 8 -- "$TARGET" 2>/dev/null)" == "Salted__") ]] &&
    ! command -v gpg >/dev/null 2>&1; then
    die "La commande « gpg » est introuvable (chiffrement des copies). Installez-la : apt-get install gpg"
fi
case "$ACTION" in
    preparer) preparer "$TARGET" ;;
    fait) fait ;;
    dsi)
        ecrire_comme_resco "$(copie_hors_serveur_temoin)" "dsi $(date -u +%F)"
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
