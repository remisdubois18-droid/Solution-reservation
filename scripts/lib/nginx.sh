#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# Rendevo — fichiers nginx livrés : mise en place et mise à jour (fonctions partagées par deploy/install.sh,
# deploy/upgrade.sh et deploy/assistant.sh). Sourcé après common.sh.
#
# Fichiers concernés :
#   /etc/nginx/snippets/resco-http.inc et resco-locations.inc   modèles livrés : remplacés à chaque version, SAUF s'ils
#                                                                ont été adaptés à la main ;
#   /usr/share/nginx/resco/maintenance.html                      idem ;
#   /etc/nginx/snippets/resco-supervision.inc                   réseaux autorisés à lire /sante : fichier du SITE, créé
#                                                                s'il manque, JAMAIS remplacé ;
#   /etc/nginx/sites-available/resco-noms-inconnus              refus des noms inconnus (mode standard seulement) ;
#   /etc/nginx/sites-available/resco                            fichier du SITE (TLS, ports, redirection), écrit d'après
#                                                                resco.conf ou resco-frontal.conf : remplacé lui aussi, SAUF
#                                                                s'il a été adapté à la main (voir plus bas, SRV-13) ;
#   /etc/nginx/snippets/resco-security.txt                      signalement des failles, servi à
#                                                                /.well-known/security.txt : fichier du SITE, écrit
#                                                                par l'assistant d'après ses réponses, JAMAIS remplacé.
#
# « Adapté à la main » = différent de toutes les versions livrées : deploy/nginx/modeles-livres.sha256 garde l'empreinte
# de chaque version livrée de ces fichiers. Un fichier identique à l'une d'elles n'a pas été modifié sur le serveur : il
# est remplacé sans rien perdre. Seule adaptation reconnue et reprise : des lignes « allow » ajoutées au bloc /sante, ou
# la ligne d'exemple « #allow 192.0.2.0/24; » décommentée et adaptée (anciennes façons d'autoriser la supervision,
# assistant compris) : leurs valeurs sont déplacées dans resco-supervision.inc.
# Avant cette bibliothèque, upgrade.sh ne remplaçait jamais ces fichiers : les protections ajoutées depuis (journal
# d'erreurs sans jeton…) n'arrivaient pas sur les serveurs mis à jour (constat securite-exploitation#4, audit 0.3.4).
# =============================================================================

RESCO_NGINX_DIR="${RESCO_NGINX_DIR:-/etc/nginx}"
RESCO_NGINX_PAGES="${RESCO_NGINX_PAGES:-/usr/share/nginx/resco}"
RESCO_NGINX_MANAGED=(resco-http.inc resco-locations.inc maintenance.html)
# Rempli par nginx_update_files : fichiers remplacés (l'ancien est gardé à côté, .$NGINX_ESTAMPILLE).
NGINX_SAUVEGARDES=()
NGINX_ESTAMPILLE=""
# Nom d'exemple des modèles du site, remplacé à l'installation par le nom du site (deploy/install.sh, deploy/assistant.sh).
NGINX_SITE_EXAMPLE="reservation.exemple.fr"
# Signalement des failles de sécurité (RFC 9116), servi à /.well-known/security.txt (deploy/nginx/resco-locations.inc).
RESCO_SECURITY_TXT="${RESCO_SECURITY_TXT:-$RESCO_NGINX_DIR/snippets/resco-security.txt}"

# security_txt_champ CHAMP : valeur du premier champ CHAMP (Contact, Expires…) de security.txt (rien s'il n'y est pas).
security_txt_champ() {
    [[ -r "$RESCO_SECURITY_TXT" ]] || return 0
    sed -n "s/^$1:[[:space:]]*//p" "$RESCO_SECURITY_TXT" | head -n 1 | tr -d '\r'
}

# security_txt_ecrire CONTACT AAAA-MM-JJ : écrit security.txt (RFC 9116) : un champ Contact (une adresse e-mail devient
# « mailto: »), un champ Expires (la date donnée, à 23:59:59, heure du serveur) et la langue des échanges. Écriture
# d'un seul coup (fichier temporaire renommé) : nginx ne sert jamais un fichier à moitié écrit. Les valeurs ont déjà été
# contrôlées (deploy/assistant.sh : valide_signalement, valide_expiration).
security_txt_ecrire() {
    local contact="$1" expires tmp
    if [[ "$contact" != *://* && "$contact" != mailto:* ]]; then contact="mailto:$contact"; fi
    expires="$(date -d "$2 23:59:59" '+%Y-%m-%dT%H:%M:%S%:z')" || return 1
    install -d -m 0755 "$(dirname "$RESCO_SECURITY_TXT")" || return 1
    tmp="$(mktemp "$RESCO_SECURITY_TXT.XXXXXX")" || return 1
    if ! { printf '# Signalement des failles de sécurité de ce site (RFC 9116), écrit par deploy/assistant.sh le %s.\n' \
        "$(date '+%d/%m/%Y')" && printf 'Contact: %s\nExpires: %s\nPreferred-Languages: fr\n' "$contact" "$expires"; } >"$tmp" ||
        ! chmod 0644 "$tmp" || ! mv -f -- "$tmp" "$RESCO_SECURITY_TXT"; then
        rm -f -- "$tmp"
        return 1
    fi
}

# security_txt_servi : 0 si le site nginx en place sert security.txt (emplacement de resco-locations.inc ; un fichier
# adapté à la main et pas encore remplacé ne l'a peut-être pas).
security_txt_servi() {
    grep -qF 'location = /.well-known/security.txt' "$RESCO_NGINX_DIR/snippets/resco-locations.inc" 2>/dev/null
}

# nginx_target NOM : chemin, sur le serveur, d'un fichier livré.
nginx_target() {
    case "$1" in
        maintenance.html) printf '%s/maintenance.html' "$RESCO_NGINX_PAGES" ;;
        *) printf '%s/snippets/%s' "$RESCO_NGINX_DIR" "$1" ;;
    esac
}

# nginx_known_model FICHIER NOM DOSSIER_DES_MODELES : 0 si FICHIER est identique au modèle NOM du dossier, ou à une
# version livrée auparavant (liste modeles-livres.sha256 du dossier).
nginx_known_model() {
    local file="$1" name="$2" models="$3" digest
    [[ -f "$file" ]] || return 1
    if cmp -s "$file" "$models/$name"; then return 0; fi
    [[ -f "$models/modeles-livres.sha256" ]] || return 1
    digest="$(sha256sum <"$file" | cut -c1-64)"
    awk -v d="$digest" -v n="$name" '$1 == d && $2 == n { found = 1 } END { exit found ? 0 : 1 }' \
        "$models/modeles-livres.sha256"
}

# Lignes « allow » du bloc « location = /sante » autres que le serveur lui-même (127.0.0.1, ::1) : nginx_sante_allows
# affiche les valeurs des lignes actives (une par ligne) ; nginx_without_sante_allows affiche le fichier sans aucune de
# ces lignes, actives ou commentées. Les modèles 0.3.x avaient une ligne d'exemple commentée (« #allow 192.0.2.0/24; »,
# « À ADAPTER ») : l'exploitant pouvait ajouter des lignes, ou simplement décommenter et adapter celle-ci. Les deux
# façons se ramènent ainsi à la même forme, comparée aux modèles livrés ramenés à cette forme (nginx_update_files).
_nginx_sante_filter() {
    awk -v mode="$2" '
        /^[[:space:]]*location[[:space:]]+=[[:space:]]+\/sante[[:space:]]*\{/ { dans = 1; if (mode == "reste") print; next }
        dans && /^[[:space:]]*\}/ { dans = 0 }
        dans && /^[[:space:]]*#?[[:space:]]*allow[[:space:]]+[^;]+;/ {
            commentee = ($0 ~ /^[[:space:]]*#/)
            v = $0; sub(/^[[:space:]]*#?[[:space:]]*allow[[:space:]]+/, "", v); sub(/[[:space:]]*;.*/, "", v)
            if (v != "127.0.0.1" && v != "::1") { if (mode == "valeurs" && !commentee) print v; next }
        }
        mode == "reste" { print }' "$1"
}
nginx_sante_allows() { _nginx_sante_filter "$1" valeurs; }
nginx_without_sante_allows() { _nginx_sante_filter "$1" reste; }

# nginx_supervision_add FICHIER VALEUR… : ajoute « allow VALEUR; » au fichier des réseaux de la supervision, pour chaque
# valeur qui n'y est pas déjà (relance sans doublon).
nginx_supervision_add() {
    local file="$1" value
    shift
    for value in "$@"; do
        [[ -n "$value" ]] || continue
        if ! awk -v v="$value" '
            /^[[:space:]]*allow[[:space:]]+[^;]+;/ {
                x = $0; sub(/^[[:space:]]*allow[[:space:]]+/, "", x); sub(/[[:space:]]*;.*/, "", x); if (x == v) found = 1
            }
            END { exit found ? 0 : 1 }' "$file"; then
            printf 'allow %s;\n' "$value" >>"$file"
        fi
    done
}

# nginx_uses_supervision_file : 0 si le resco-locations.inc installé lit les réseaux dans resco-supervision.inc.
nginx_uses_supervision_file() {
    grep -qE '^[[:space:]]*include[[:space:]]+[^;]*resco-supervision\.inc;' "$RESCO_NGINX_DIR/snippets/resco-locations.inc" 2>/dev/null
}

# --- Fichier du site (sites-available/resco), SRV-13 --------------------------------------------------------------------
# Écrit à l'installation d'après resco.conf (mode standard) ou resco-frontal.conf (derrière le relais de la DSI), avec ces
# remplacements, faits par install.sh et par l'assistant : nom d'exemple → nom du site (y compris dans les commentaires),
# ligne « # @FRONTAUX@ » → une ligne « set_real_ip_from » par adresse du relais. L'assistant peut ensuite changer le nom
# des lignes « server_name » (changement de nom du site) et le chemin du certificat (Let's Encrypt). Avant, ce fichier
# n'était JAMAIS remplacé : les corrections du modèle (TLS, ports, redirection) n'arrivaient pas sur les serveurs.
# Désormais, le fichier est ramené à la forme du modèle (ces seules différences retirées) ; s'il est alors identique à
# une version livrée du modèle (modeles-livres.sha256), il n'a pas été adapté à la main : il est réécrit d'après le
# nouveau modèle, AVEC les mêmes valeurs (nom, adresses du relais, certificat). Sinon il est conservé, et le nouveau
# modèle, rempli de ces valeurs, est déposé à côté (.nouveau). sites-available/ n'est pas lu par nginx (seuls les liens
# de sites-enabled/ le sont) : ni l'ancien fichier gardé ni le .nouveau ne sont actifs.

# _nginx_literal_replace ANCIEN NOUVEAU : remplace chaque occurrence de la chaîne ANCIEN (texte simple, pas une
# expression) par NOUVEAU dans l'entrée standard.
_nginx_literal_replace() {
    OLD="$1" NEW="$2" awk '
        BEGIN { o = ENVIRON["OLD"]; n = ENVIRON["NEW"] }
        {
            if (o == "") { print; next }
            line = $0; out = ""
            while ((i = index(line, o)) > 0) { out = out substr(line, 1, i - 1) n; line = substr(line, i + length(o)) }
            print out line
        }'
}

# nginx_site_values FICHIER : valeurs propres au serveur, une par ligne, préfixées : « nom X » (une ligne par nom
# DIFFÉRENT des lignes server_name), « ancien X » (nom cité dans les endroits du modèle où l'installation l'a écrit :
# chemin Let's Encrypt, commentaires d'en-tête), « relais X » (set_real_ip_from), « certificat X », « cle X ».
nginx_site_values() {
    awk '
        function valeur(ligne) { sub(/^[[:space:]]*[a-z_]+[[:space:]]+/, "", ligne); sub(/[[:space:]]*;.*$/, "", ligne); return ligne }
        /^[[:space:]]*server_name[[:space:]]/ {
            n = split(valeur($0), t, /[[:space:]]+/)
            for (i = 1; i <= n; i++) if (!(t[i] in vu)) { vu[t[i]] = 1; print "nom " t[i] }
        }
        /^[[:space:]]*set_real_ip_from[[:space:]]/ { print "relais " valeur($0) }
        /^[[:space:]]*ssl_certificate[[:space:]]/ { print "certificat " valeur($0) }
        /^[[:space:]]*ssl_certificate_key[[:space:]]/ { print "cle " valeur($0) }
        {
            s = $0
            while (match(s, /\/etc\/letsencrypt\/live\/[^\/;[:space:]]+\//)) {
                print "ancien " substr(s, RSTART + 22, RLENGTH - 23); s = substr(s, RSTART + RLENGTH)
            }
        }
        /remplace « [^ ]+ » par le nom de domaine/ { s = $0; sub(/.*remplace « /, "", s); sub(/ ».*/, "", s); print "ancien " s }
        /--server-name [^ ]+ / { s = $0; sub(/.*--server-name /, "", s); sub(/ .*/, "", s); print "ancien " s }
    ' "$1"
}

# _nginx_site_normalize FICHIER : le fichier ramené à la forme du modèle (sortie standard) : noms remis au nom d'exemple,
# lignes set_real_ip_from consécutives remises en « # @FRONTAUX@ », certificat remis au chemin du modèle. Code 1 si le
# fichier cite plusieurs noms différents dans ses lignes server_name (adaptation à la main : on ne le réécrit pas).
_nginx_site_normalize() {
    local file="$1" values name tmp
    values="$(nginx_site_values "$file")"
    [[ "$(grep -c '^nom ' <<<"$values")" -eq 1 ]] || return 1
    tmp="$(awk '
        /^    set_real_ip_from [^;]+;$/ { if (!dans) print "    # @FRONTAUX@"; dans = 1; next }
        { dans = 0 }
        /^[[:space:]]*ssl_certificate[[:space:]]/ { sub(/[^[:space:]]+;[[:space:]]*$/, "/etc/ssl/resco/fullchain.pem;") }
        /^[[:space:]]*ssl_certificate_key[[:space:]]/ { sub(/[^[:space:]]+;[[:space:]]*$/, "/etc/ssl/resco/privkey.pem;") }
        { print }' "$file")"
    while IFS= read -r name; do
        tmp="$(_nginx_literal_replace "$name" "$NGINX_SITE_EXAMPLE" <<<"$tmp")"
    done < <(sed -n -e 's/^nom //p' -e 's/^ancien //p' <<<"$values" | awk '!vu[$0]++ { print length($0) " " $0 }' |
        sort -rn | cut -d' ' -f2-)  # le plus long d'abord : un nom contenu dans un autre ne le coupe pas
    printf '%s\n' "$tmp"
}

# nginx_site_model FICHIER MODELES : nom du modèle livré (resco.conf ou resco-frontal.conf) dont FICHIER est une copie
# installée sans adaptation à la main ; code 1 (rien affiché) sinon.
nginx_site_model() {
    local file="$1" models="$2" model tmp rc=1
    tmp="$(mktemp)"
    if _nginx_site_normalize "$file" >"$tmp"; then
        for model in resco.conf resco-frontal.conf; do
            if nginx_known_model "$tmp" "$model" "$models"; then
                printf '%s' "$model"
                rc=0
                break
            fi
        done
    fi
    rm -f -- "$tmp"
    return "$rc"
}

# nginx_site_render MODELE FICHIER_ACTUEL : le modèle (chemin) rempli avec les valeurs du fichier actuel du site (sortie
# standard) : nom du site, adresses du relais, certificat. Mêmes remplacements que l'installation.
nginx_site_render() {
    local model="$1" values name relais="" cert key
    values="$(nginx_site_values "$2")"
    name="$(sed -n 's/^nom //p' <<<"$values" | head -n 1)"
    cert="$(sed -n 's/^certificat //p' <<<"$values" | head -n 1)"
    key="$(sed -n 's/^cle //p' <<<"$values" | head -n 1)"
    while IFS= read -r ip; do
        [[ -n "$ip" ]] && relais+="    set_real_ip_from $ip;"$'\n'
    done < <(sed -n 's/^relais //p' <<<"$values")
    LINES="$relais" CERT="$cert" KEY="$key" awk '
        /# @FRONTAUX@/ { printf "%s", ENVIRON["LINES"]; next }
        /^[[:space:]]*ssl_certificate[[:space:]]/ && ENVIRON["CERT"] != "" { sub(/[^[:space:]]+;[[:space:]]*$/, ""); $0 = $0 ENVIRON["CERT"] ";" }
        /^[[:space:]]*ssl_certificate_key[[:space:]]/ && ENVIRON["KEY"] != "" { sub(/[^[:space:]]+;[[:space:]]*$/, ""); $0 = $0 ENVIRON["KEY"] ";" }
        { print }' "$model" | _nginx_literal_replace "$NGINX_SITE_EXAMPLE" "${name:-$NGINX_SITE_EXAMPLE}"
}

# nginx_update_files DOSSIER_DE_VERSION MODE : met en place les fichiers livrés de la version.
#   MODE « installation » : sans contrôle ni rechargement (install.sh contrôle ensuite toute la configuration) ;
#   MODE « mise-a-jour »  : seulement si la configuration nginx de l'application est déjà installée ; puis nginx -t et
#                           rechargement, ou retour aux anciens fichiers si nginx refuse les nouveaux.
# Un fichier adapté à la main est conservé, le nouveau modèle déposé à côté (.nouveau). Renvoie toujours 0 : un souci
# de configuration nginx ne fait pas échouer l'installation ou la mise à jour de l'application (il est signalé).
nginx_update_files() {
    local release="$1" mode="$2" models="$1/deploy/nginx" name target tmp stamp sup changed=0 adapted relais
    local -a backups=() kept=() values=()
    if [[ "$mode" != "installation" && ! -e "$RESCO_NGINX_DIR/snippets/resco-locations.inc" ]]; then
        log_info "Configuration nginx de l'application absente ($RESCO_NGINX_DIR/snippets) : rien à mettre à jour."
        return 0
    fi
    stamp="avant-$(release_version "$release")"
    install -d -m 0755 "$RESCO_NGINX_DIR/snippets" "$RESCO_NGINX_PAGES"
    sup="$RESCO_NGINX_DIR/snippets/resco-supervision.inc"
    if [[ ! -e "$sup" ]]; then
        install -m 0644 "$models/resco-supervision.inc" "$sup"
        changed=1
    fi
    for name in "${RESCO_NGINX_MANAGED[@]}"; do
        target="$(nginx_target "$name")"
        if [[ ! -e "$target" ]]; then
            install -m 0644 "$models/$name" "$target"
            changed=1
            continue
        fi
        if cmp -s "$models/$name" "$target"; then continue; fi
        adapted=1
        if nginx_known_model "$target" "$name" "$models"; then
            adapted=0
            values=()
        elif [[ "$name" == "resco-locations.inc" ]]; then
            # Réseaux de supervision ajoutés au bloc /sante (lignes ajoutées, ou ligne d'exemple décommentée) : le
            # reste du fichier est-il celui d'une version livrée ? Comparaison avec le modèle actuel et les versions
            # livrées, telles quelles, puis ramenées à la même forme (« ~sante-sans-reseaux » dans la liste).
            tmp="$(mktemp)"
            nginx_without_sante_allows "$target" >"$tmp"
            if nginx_known_model "$tmp" "$name" "$models" ||
                nginx_known_model "$tmp" "$name~sante-sans-reseaux" "$models"; then
                adapted=0
                mapfile -t values < <(nginx_sante_allows "$target")
            fi
            rm -f -- "$tmp"
        fi
        if [[ "$adapted" == "1" ]]; then
            install -m 0644 "$models/$name" "$target.nouveau"
            kept+=("$target")
            continue
        fi
        cp -p -- "$target" "$target.$stamp"
        backups+=("$target")
        if ((${#values[@]})); then
            cp -p -- "$sup" "$sup.$stamp"
            backups+=("$sup")
            nginx_supervision_add "$sup" "${values[@]}"
            log_info "Réseaux autorisés à lire /sante (${values[*]}) déplacés dans $sup, qui ne sera plus remplacé."
        fi
        install -m 0644 "$models/$name" "$target"
        changed=1
        log_info "$target mis à jour (modèle de la version ; l'ancien est gardé : $target.$stamp)."
    done
    # Fichier du site (SRV-13) : réécrit d'après le nouveau modèle s'il n'a pas été adapté à la main, avec ses valeurs.
    target="$RESCO_NGINX_DIR/sites-available/resco"
    if [[ -f "$target" && ! -L "$target" ]]; then
        tmp="$(mktemp)"
        if name="$(nginx_site_model "$target" "$models")"; then
            nginx_site_render "$models/$name" "$target" >"$tmp"
            if ! cmp -s "$tmp" "$target"; then
                cp -p -- "$target" "$target.$stamp"
                backups+=("$target")
                install -m 0644 "$tmp" "$target"
                changed=1
                log_info "$target mis à jour (modèle $name de la version, même nom, même certificat et mêmes adresses du relais ; l'ancien est gardé : $target.$stamp)."
            fi
        else
            if grep -qE '^[[:space:]]*(set_real_ip_from|real_ip_header)[[:space:]]' "$target"; then name=resco-frontal.conf; else name=resco.conf; fi
            nginx_site_render "$models/$name" "$target" >"$tmp"
            if ! cmp -s "$tmp" "$target"; then
                install -m 0644 "$tmp" "$target.nouveau"
                kept+=("$target")
            fi
        fi
        rm -f -- "$tmp"
        # Adresses du relais acceptées avant SRV-14 (un réseau, voire 0.0.0.0/0) : reprises telles quelles, mais signalées.
        relais="$(nginx_site_values "$target" | sed -n 's/^relais //p' | paste -sd ',' -)"
        if [[ -n "$relais" ]] && ! adresses_precises "$relais"; then
            log_warn "$target croit l'adresse du visiteur annoncée par « $relais » (set_real_ip_from) : ce ne sont pas des adresses précises. N'importe quelle machine de ces réseaux pourrait se faire passer pour une autre adresse. Indiquez les adresses exactes du relais de la DSI : ./deploy/regler-ouverture.sh."
        fi
    fi
    # Fichiers remplacés par cet appel (anciens gardés à côté, .$stamp) : install.sh les remet si nginx refuse ensuite.
    # shellcheck disable=SC2034  # lues par deploy/install.sh
    NGINX_SAUVEGARDES=("${backups[@]}")
    # shellcheck disable=SC2034
    NGINX_ESTAMPILLE="$stamp"
    for target in "${kept[@]}"; do
        log_warn "$target a été adapté à la main : conservé tel quel. Le modèle de cette version est à côté ($target.nouveau). Comparez (diff $target $target.nouveau), reportez vos adaptations dans le nouveau modèle, mettez-le à la place de l'ancien, puis : nginx -t && systemctl reload nginx (docs/exploitation/mise-a-jour.md)."
    done
    if [[ "$mode" == "installation" || "$changed" == "0" ]]; then return 0; fi
    if nginx -t >/dev/null 2>&1; then
        if systemctl reload nginx; then
            log_info "Configuration nginx mise à jour et rechargée."
        else
            log_warn "Configuration nginx mise à jour, mais nginx n'a pas été rechargé : lancez systemctl reload nginx."
        fi
    else
        nginx -t || true
        for target in "${backups[@]}"; do cp -p -- "$target.$stamp" "$target"; done
        log_warn "nginx refuse la nouvelle configuration (détail ci-dessus) : anciens fichiers remis en place, le site continue comme avant. Transmettez ce message à la personne qui vous aide."
    fi
    return 0
}

# --- Refus des noms inconnus (fichier resco-noms-inconnus) -------------------------------------------------------------
NGINX_UNKNOWN_NAMES="resco-noms-inconnus"

# nginx_unknown_names_install DOSSIER_DE_VERSION : dépose (ou met à jour) le fichier dans sites-available, sans l'activer.
nginx_unknown_names_install() {
    local models="$1/deploy/nginx" target="$RESCO_NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES"
    install -d -m 0755 "$RESCO_NGINX_DIR/sites-available" "$RESCO_NGINX_DIR/sites-enabled"
    if [[ ! -e "$target" ]] || nginx_known_model "$target" resco-noms-inconnus.conf "$models"; then
        install -m 0644 "$models/resco-noms-inconnus.conf" "$target"
    fi
}

nginx_unknown_names_enabled() { [[ -L "$RESCO_NGINX_DIR/sites-enabled/$NGINX_UNKNOWN_NAMES" ]]; }

# nginx_unknown_names_enable : active le refus des noms inconnus. Sans test : l'appelant contrôle ensuite (nginx -t) et
# appelle nginx_unknown_names_disable si nginx refuse (un autre site de la machine est déjà le site par défaut).
nginx_unknown_names_enable() {
    ln -sfn "$RESCO_NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES" "$RESCO_NGINX_DIR/sites-enabled/$NGINX_UNKNOWN_NAMES"
}

nginx_unknown_names_disable() {
    rm -f -- "$RESCO_NGINX_DIR/sites-enabled/$NGINX_UNKNOWN_NAMES"
}
