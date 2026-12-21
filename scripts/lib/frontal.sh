#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# Rendevo — informations à donner à la personne qui gère le relais placé devant ce serveur (Nginx Proxy Manager de la
# DSI, ou tout autre « frontal » : relais web, répartiteur de charge). Fonctions partagées par deploy/install.sh
# (affichage à la fin de l'installation) et scripts/infos_relais.sh (commande resco-infos-relais, qui les réaffiche à
# tout moment). Sourcé après common.sh. Ces fonctions ne font que LIRE : rien n'est modifié.
#
# Ce que le relais doit connaître : le nom du site, l'adresse IP de ce serveur, le protocole et le port vers lesquels il
# transmet les requêtes. Mode « derrière le frontal » (install.sh --frontal) : http et port 80, c'est le relais qui gère
# le certificat HTTPS (installation.md, §7). Mode standard : nginx gère HTTPS lui-même (https et port 443).
# « Relais » désigne ici le relais WEB, à ne pas confondre avec le relais d'envoi des e-mails (RESCO_SMTP_*).
# =============================================================================

# frontal_site_nginx : chemin du site nginx de Rendevo (celui de sites-enabled s'il est activé) ; code 1 s'il n'existe
# pas (installation --sans-nginx : le serveur web est géré à part) ou s'il est illisible.
frontal_site_nginx() {
    local dir="${RESCO_NGINX_DIR:-/etc/nginx}" file
    for file in "$dir/sites-enabled/resco" "$dir/sites-available/resco"; do
        if [[ -f "$file" && -r "$file" ]]; then
            printf '%s' "$file"
            return 0
        fi
    done
    return 1
}

# frontal_ecoute_site FICHIER : « https PORT » si le site écoute en HTTPS (ligne « listen … ssl »), sinon « http PORT »
# (port de la première ligne « listen ») ; rien si le fichier n'a aucune ligne « listen ». Les commentaires sont ignorés.
# Formes reconnues : « listen 80; », « listen [::]:443 ssl; », « listen 10.0.0.5:8080; » ; sans port : 80.
frontal_ecoute_site() {
    awk '
        { sub(/#.*/, "") }
        $1 == "listen" && NF >= 2 {
            v = $2
            sub(/;.*/, "", v)
            ssl = ($0 ~ /[[:space:]]ssl([[:space:];]|$)/)
            if (v ~ /^[0-9]+$/) { port = v }
            else if (v ~ /:[0-9]+$/) { port = v; sub(/.*:/, "", port) }
            else { port = 80 }
            if (ssl && https == "") { https = port }
            if (!ssl && http == "") { http = port }
        }
        END {
            if (https != "") { print "https " https }
            else if (http != "") { print "http " http }
        }' "$1"
}

# frontal_adresses_relais FICHIER : adresses du relais auxquelles le site fait confiance (lignes « set_real_ip_from »
# écrites par install.sh --frontal), séparées par des virgules ; rien s'il n'y en a pas.
frontal_adresses_relais() {
    awk '{ sub(/#.*/, "") } $1 == "set_real_ip_from" { v = $2; sub(/;.*/, "", v); printf "%s%s", (n++ ? ", " : ""), v }' "$1"
}

# frontal_pairs_connectes [PORT…] : adresses distantes des connexions TCP établies vers ces ports locaux (tous les ports
# s'il n'y en a aucun), une par ligne, sans la boucle locale ; une adresse IPv4 écrite en IPv6 (::ffff:a.b.c.d) redevient
# une IPv4. Code 1 si la commande ss est absente. Ne demande pas les droits d'administrateur.
frontal_pairs_connectes() {
    command -v ss >/dev/null 2>&1 || return 1
    ss -H -tn state established 2>/dev/null | awk -v ports=" $* " '
        NF >= 2 {
            local_ = $(NF - 1); peer = $NF
            port = local_; sub(/.*:/, "", port)
            if (ports != "  " && index(ports, " " port " ") == 0) next
            sub(/:[0-9]+$/, "", peer); gsub(/^\[|\]$/, "", peer); sub(/%.*/, "", peer); sub(/^::ffff:/, "", peer)
            if (peer ~ /^127\./ || peer == "::1" || peer == "") next
            print peer
        }' | sort -u
}

# frontal_relais_inconnus DECLAREES : lit des adresses (une par ligne) et écrit celles qui n'appartiennent à aucune des
# adresses ou plages DECLAREES (séparées par des virgules, forme de frontal_adresses_relais : « 10.0.0.5, 10.1.0.0/24 »).
# Comparaison faite par Python (module ipaddress) : plages CIDR et IPv6 comprises. Une adresse illisible est écrite.
frontal_relais_inconnus() {
    python3 -I -c '
import ipaddress, sys
nets = []
for item in sys.argv[1].split(","):
    try:
        nets.append(ipaddress.ip_network(item.strip(), strict=False))
    except ValueError:
        pass
for line in sys.stdin:
    value = line.strip()
    if not value:
        continue
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        print(value)
        continue
    if not any(ip.version == net.version and ip in net for net in nets):
        print(value)
' "$1"
}

# frontal_ports_nginx : ports TCP sur lesquels nginx écoute VRAIMENT (hors 127.0.0.1 et ::1), un par ligne, triés ; rien
# si nginx n'écoute sur aucun port (arrêté). Code 1 si on ne peut pas le savoir : commande ss absente, ou commande
# lancée sans les droits d'administrateur sans qu'aucun programme nginx soit visible (ss ne nomme alors pas les
# programmes des autres comptes).
frontal_ports_nginx() {
    local sortie
    command -v ss >/dev/null 2>&1 || return 1
    sortie="$(ss -H -ltnp 2>/dev/null | grep '"nginx"' || true)"
    if [[ -z "$sortie" ]]; then
        [[ "$(id -u)" -eq 0 ]] || return 1
        return 0
    fi
    awk '{ print $4 }' <<<"$sortie" | { grep -vE '^(127\.[0-9.]+|\[::1\]|::1)(%[^:]*)?:' || true; } |
        sed -E 's/.*:([0-9]+)$/\1/' | sort -un
}

# frontal_adresses_ipv4 : adresses IPv4 de ce serveur sur le réseau, une par ligne : ni 127.0.0.1 (le serveur lui-même),
# ni celles des réseaux internes de Docker (interfaces docker0, br-…, veth…) ou d'autres conteneurs et machines
# virtuelles, que le relais ne peut pas joindre.
frontal_adresses_ipv4() {
    command -v ip >/dev/null 2>&1 || return 0
    ip -4 -o addr show scope global 2>/dev/null |
        awk '$3 == "inet" && $2 !~ /^(docker|br-|veth|virbr|lxcbr|lxdbr|podman|cni)/ {
            a = $4; sub(/\/.*/, "", a)
            if (a !~ /^127\./ && !vu[a]++) { print a }
        }'
}

# frontal_nom_site : nom du site, lu dans RESCO_SITE_URL (/etc/resco/resco.env, s'il est lisible), sinon dans le site
# nginx (première valeur de server_name) ; rien s'il est introuvable.
frontal_nom_site() {
    local nom="" site
    if [[ -r "$RESCO_ENV_FILE" ]]; then
        # Sous-shell : rien d'autre de resco.env (les clés) n'arrive dans l'environnement du script.
        nom="$(unset RESCO_SITE_URL; load_env_file "$RESCO_ENV_FILE" >/dev/null 2>&1; printf '%s' "${RESCO_SITE_URL:-}")"
        nom="${nom#*://}"
        nom="${nom%%/*}"
        nom="${nom%%:*}"
    fi
    if [[ -z "$nom" ]] && site="$(frontal_site_nginx)"; then
        nom="$(awk '{ sub(/#.*/, "") } $1 == "server_name" {
            for (i = 2; i <= NF; i++) { v = $i; sub(/;.*/, "", v); if (v != "" && v != "_") { print v; exit } }
        }' "$site")"
    fi
    printf '%s' "$nom"
}

# afficher_infos_relais [NOM] [MODE] : affiche, sur la sortie standard, ce que la personne qui gère le relais doit
# renseigner (champs de Nginx Proxy Manager entre parenthèses). Renvoie toujours 0.
#   NOM  : nom du site (vide : lu dans la configuration en place, voir frontal_nom_site) ;
#   MODE : « frontal » ou « standard », mode demandé à l'installation (vide : déduit du site nginx).
# Le protocole et le port viennent du site nginx en place (lignes « listen ») : c'est lui que nginx sert, même si
# install.sh, relancé dans un autre mode, l'a conservé. Le port est ensuite comparé à ceux sur lesquels nginx écoute
# vraiment (ss), quand on peut le savoir. Sans site nginx (--sans-nginx), protocole et port sont déduits du MODE.
afficher_infos_relais() {
    local nom="${1:-}" mode="${2:-}" site="" ecoute="" schema="" port="" note="" ports="" relais="" alerte ip_texte
    local -a adresses=() alertes=()

    if [[ -z "$nom" ]]; then nom="$(frontal_nom_site)"; fi
    if site="$(frontal_site_nginx)"; then
        ecoute="$(frontal_ecoute_site "$site")"
    else
        site=""
    fi
    if [[ -n "$ecoute" ]]; then
        schema="${ecoute%% *}"
        port="${ecoute#* }"
        local mode_site=standard
        if [[ "$schema" == "http" ]]; then mode_site=frontal; fi
        if [[ -n "$mode" && "$mode" != "$mode_site" ]]; then
            if [[ "$mode_site" == "standard" ]]; then
                alertes+=("Le site nginx en place ($site) est celui du mode standard (HTTPS) : install.sh l'a conservé tel quel, il ne passe donc pas seul derrière le relais. Marche à suivre : installation.md, §7.")
            else
                alertes+=("Le site nginx en place ($site) est celui du mode « derrière le frontal » (HTTP) : install.sh l'a conservé tel quel. Les informations ci-dessus décrivent ce qu'il fait vraiment.")
            fi
        fi
        mode="$mode_site"
        if [[ "$mode" == "frontal" ]]; then relais="$(frontal_adresses_relais "$site")"; fi
        note="lu dans la configuration nginx"
        if ports="$(frontal_ports_nginx)"; then
            if grep -qx -- "$port" <<<"$ports"; then
                note="nginx écoute bien sur ce port"
            else
                ports="$(tr '\n' ' ' <<<"$ports" | sed 's/ *$//')"
                alertes+=("nginx n'écoute pas sur le port $port pour le moment (ports ouverts par nginx : ${ports:-aucun}). Vérifiez : systemctl status nginx, puis nginx -t.")
            fi
        fi
    elif [[ "$mode" == "frontal" ]]; then
        schema=http
        port=80
        note="déduit du mode d'installation : pas de site nginx de Rendevo"
    elif [[ "$mode" == "standard" ]]; then
        schema=https
        port=443
        note="déduit du mode d'installation : pas de site nginx de Rendevo"
    fi

    mapfile -t adresses < <(frontal_adresses_ipv4)
    if [[ ${#adresses[@]} -eq 0 ]]; then
        ip_texte="introuvable (aucune adresse IPv4 hors 127.0.0.1 et Docker : vérifiez avec  ip -4 addr)"
    else
        ip_texte="${adresses[0]}"
        local a
        for a in "${adresses[@]:1}"; do ip_texte+=" ou $a"; done
    fi

    printf '\n== Informations à donner à la personne qui gère le relais (Nginx Proxy Manager)\n'
    printf '   Nom du site               (Domain Names)        : %s\n' "${nom:-introuvable}"
    printf '   Adresse IPv4 du serveur   (Forward Hostname/IP) : %s\n' "$ip_texte"
    if [[ ${#adresses[@]} -gt 1 ]]; then
        printf '                                                     (plusieurs adresses : celle du réseau d'"'"'où vient le relais)\n'
    fi
    if [[ -n "$schema" ]]; then
        printf '   Protocole                 (Scheme)              : %s\n' "$schema"
        printf '   Port                      (Forward Port)        : %s (%s)\n' "$port" "$note"
    else
        printf '   Protocole et port                               : inconnus, faute de site nginx de Rendevo (installation\n'
        printf '                                                     --sans-nginx ?). Derrière un relais : http et 80 ; sinon : https et 443.\n'
    fi
    if [[ "$mode" == "frontal" ]]; then
        printf '   Dans NPM : cocher « Block Common Exploits » ; onglet SSL : le certificat du site et « Force SSL », mais PAS\n'
        printf '   « HSTS Enabled » (l'"'"'application envoie déjà cet en-tête).\n'
        if [[ -n "$relais" ]]; then
            printf '   Adresse du relais attendue par ce serveur (--frontal) : %s. Le port %s de ce serveur ne doit être joignable\n' \
                "$relais" "$port"
            printf '   que depuis le relais (pare-feu).\n'
        else
            printf '   Le port %s de ce serveur ne doit être joignable que depuis le relais (pare-feu).\n' "$port"
        fi
    elif [[ "$mode" == "standard" ]]; then
        printf '   Mode standard : nginx gère lui-même HTTPS et le certificat sur ce serveur.\n'
        printf '   Si un relais est placé devant ce serveur : réinstallez avec --frontal <adresse du relais> (installation.md, §7).\n'
    fi
    for alerte in "${alertes[@]}"; do
        printf '   ATTENTION : %s\n' "$alerte"
    done
    printf '   Détails : docs/exploitation/installation.md, §7.\n'
    return 0
}
