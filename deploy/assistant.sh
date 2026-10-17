#!/usr/bin/env bash
# =============================================================================
# PRJ-RESCO — assistant d'installation : TOUT installer sur un serveur Debian 13 neuf, en une commande.
#
# À lancer en root, depuis le dossier de l'archive décompressée :
#     tar xzf resco-0.3.0.tar.gz && cd resco-0.3.0
#     sudo ./deploy/assistant.sh                              questions à l'écran, puis installation
#     sudo ./deploy/assistant.sh --reponses /root/reponses.conf    sans aucune question (automatique)
#     ./deploy/assistant.sh --modele > reponses.conf          modèle du fichier de réponses, à remplir
#
# L'assistant enchaîne, dans l'ordre (guide : docs/exploitation/installation-pas-a-pas.md) :
#   1. contrôles (Debian 13, archive complète) ;
#   2. vos réponses (nom de domaine, réseaux de la DSI, certificat, relais d'envoi, administrateur), puis un
#      récapitulatif à confirmer ;
#   3. préparation du système : heure synchronisée, mises à jour de sécurité automatiques, pare-feu ;
#   4. certificat HTTPS fourni par la DSI (s'il y en a un), déposé AVANT l'installation ;
#   5. installation de l'application par deploy/install.sh (paquets, base, configuration, services, nginx) ;
#   6. réglages : relais d'envoi des e-mails, supervision de /sante, certificat Let's Encrypt (si choisi) ;
#   7. création du premier administrateur (le mot de passe se tape à l'écran, jamais dans un fichier) ;
#   8. vérifications automatiques, puis la liste de ce qui reste à faire par des personnes.
#
# Il peut être relancé sans danger : ce qui existe déjà est gardé (configuration, base, clés, certificat).
#
# Options :
#   --reponses FICHIER   lit les réponses dans FICHIER (voir --modele) ; aucune question n'est posée
#   --modele             affiche un fichier de réponses à remplir, puis s'arrête
#   --sans-preparation   ne touche ni à l'heure, ni aux mises à jour automatiques, ni au pare-feu
#                        (la DSI applique ses propres standards)
#   --oui                ne demande pas de confirmer le récapitulatif
#   --aide               affiche cette aide
#
# Journal de l'assistant (sans aucun mot de passe) : /root/resco-assistant-<date>.log
# Variables facultatives (surtout pour les essais) : RESCO_SKIP_OS_CHECK=1, RESCO_SKIP_APT=1.
# =============================================================================
set -Eeuo pipefail
umask 022

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$DEPLOY_DIR/../scripts/lib/common.sh"

NGINX_DIR="${RESCO_NGINX_DIR:-/etc/nginx}"
TLS_DIR="${RESCO_TLS_DIR:-/etc/ssl/resco}"
NFT_FILE="${RESCO_NFT_FILE:-/etc/nftables.conf}"
# Marque écrite en tête du pare-feu : l'assistant ne remplace qu'un fichier qu'il a lui-même écrit, ou celui,
# vide de toute règle, livré par Debian.
NFT_MARK="# Pare-feu écrit par deploy/assistant.sh (PRJ-RESCO)"

# Les réponses : une clé par question. Le fichier de réponses utilise exactement ces noms.
REPONSE_CLES=(DOMAINE FRONTAL RESEAU_ADMIN PARE_FEU RESEAU_SUPERVISION SERVEURS_NTP MISES_A_JOUR_AUTO
    CERTIFICAT CERTIFICAT_FULLCHAIN CERTIFICAT_CLE LETSENCRYPT_EMAIL
    MAIL_EXPEDITEUR SMTP_HOTE SMTP_PORT SMTP_UTILISATEUR SMTP_MOT_DE_PASSE EMAIL_TEST
    ADMIN_EMAIL ADMIN_NOM)
declare -A REP=()
INTERACTIF=0
RESULTATS_OK=0
RESULTATS_KO=0

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

modele_reponses() {
    cat <<'EOF'
# Réponses pour deploy/assistant.sh (PRJ-RESCO). Une ligne CLE=valeur ; les lignes en # sont ignorées.
# Une clé laissée vide = « non » ou « rien ». Protégez ce fichier (chmod 600) et SUPPRIMEZ-LE après
# l'installation : il contient le mot de passe du relais d'envoi.

# Nom de domaine public du site (obligatoire).
DOMAINE=reservation.exemple.fr

# Seulement si la DSI place son propre frontal (reverse proxy) devant ce serveur : son adresse IP
# (plusieurs : séparées par des virgules). Vide = ce serveur reçoit lui-même le trafic Internet (cas courant).
FRONTAL=

# Réseau(x) d'où la DSI administre le serveur en SSH (bastion, VPN), par exemple 192.0.2.0/24.
RESEAU_ADMIN=
# Pare-feu : oui = l'assistant n'ouvre que SSH (depuis RESEAU_ADMIN), 80 et 443 ; non = la DSI s'en charge.
PARE_FEU=oui
# Réseau(x) de la supervision de la DSI, autorisé(s) à lire /sante. Vide = personne (hors serveur lui-même).
RESEAU_SUPERVISION=
# Serveur(s) de temps de la DSI, séparés par des espaces. Vide = serveurs publics de Debian.
SERVEURS_NTP=
# Mises à jour de sécurité de Debian installées automatiquement chaque jour : oui ou non.
MISES_A_JOUR_AUTO=oui

# Certificat HTTPS (ignoré avec un FRONTAL) : dsi = fichiers fournis par la DSI ; letsencrypt = certificat
# gratuit (serveur joignable depuis Internet sur le port 80) ; temporaire = certificat d'essai de 30 jours.
CERTIFICAT=temporaire
# Avec CERTIFICAT=dsi : chemins des deux fichiers fournis (certificat + chaîne, puis clé privée).
CERTIFICAT_FULLCHAIN=
CERTIFICAT_CLE=
# Avec CERTIFICAT=letsencrypt : adresse e-mail qui reçoit les avis d'expiration.
LETSENCRYPT_EMAIL=

# Envoi des e-mails (relais SMTP de la DSI). Vide = les e-mails attendent dans la file jusqu'au réglage.
MAIL_EXPEDITEUR=Conservatoire de Montluçon <ne-pas-repondre@reservation.exemple.fr>
SMTP_HOTE=
SMTP_PORT=587
SMTP_UTILISATEUR=
SMTP_MOT_DE_PASSE=
# Adresse qui recevra un e-mail d'essai à la fin de l'installation (la vôtre). Vide = pas d'essai.
EMAIL_TEST=

# Premier administrateur. Son mot de passe sera demandé à l'écran à la fin (jamais écrit dans ce fichier).
ADMIN_EMAIL=
ADMIN_NOM=
EOF
}

# --- Petites aides ---------------------------------------------------------------
trim() {
    local v="$1"
    v="${v#"${v%%[![:space:]]*}"}"
    v="${v%"${v##*[![:space:]]}"}"
    printf '%s' "$v"
}

cle_connue() {
    local cle
    for cle in "${REPONSE_CLES[@]}"; do
        if [[ "$cle" == "$1" ]]; then return 0; fi
    done
    return 1
}

# lire_reponses FICHIER : remplit REP. Clé inconnue ou ligne mal écrite : arrêt, avec le numéro de la ligne.
lire_reponses() {
    local fichier="$1" ligne cle valeur n=0 droits
    [[ -r "$fichier" ]] || die "Fichier de réponses illisible : $fichier"
    while IFS= read -r ligne || [[ -n "$ligne" ]]; do
        n=$((n + 1))
        ligne="${ligne%$'\r'}" # fichier préparé sous Windows
        ligne="$(trim "$ligne")"
        if [[ -z "$ligne" || "$ligne" == \#* ]]; then continue; fi
        [[ "$ligne" == *=* ]] || die "$fichier, ligne $n : « CLE=valeur » attendu."
        cle="$(trim "${ligne%%=*}")"
        valeur="$(trim "${ligne#*=}")"
        if [[ ${#valeur} -ge 2 && ( ( "$valeur" == \"*\" ) || ( "$valeur" == \'*\' ) ) ]]; then
            valeur="${valeur:1:${#valeur}-2}"
        fi
        cle_connue "$cle" || die "$fichier, ligne $n : clé inconnue « $cle » (liste des clés : $0 --modele)."
        REP[$cle]="$valeur"
    done <"$fichier"
    if [[ -n "${REP[SMTP_MOT_DE_PASSE]:-}" ]]; then
        droits="$(stat -c '%a' "$fichier")"
        if (((8#$droits & 8#077) != 0)); then
            die "$fichier contient un mot de passe mais d'autres comptes peuvent le lire : chmod 600 $fichier, puis relancez."
        fi
    fi
}

# --- Contrôle des réponses -------------------------------------------------------
valide_domaine() { [[ "$1" =~ ^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$ ]]; }
valide_email() { [[ "$1" =~ ^[^[:space:]@\<\>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; }
valide_port() { [[ "$1" =~ ^[0-9]{1,5}$ ]] && ((10#$1 >= 1 && 10#$1 <= 65535)); }
# Nom d'hôte, éventuellement sans point (par exemple « relais »), ou adresse IP.
valide_hote() { [[ "$1" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || reseaux_valides "$1"; }
valide_oui_non() { [[ "$1" == "oui" || "$1" == "non" ]]; }
valide_certificat() { [[ "$1" == "dsi" || "$1" == "letsencrypt" || "$1" == "temporaire" ]]; }
valide_fichier() { [[ -f "$1" && -r "$1" ]]; }
valide_nom() { [[ -n "$1" && "$1" != *[$'\n\r\t']* ]]; }
valide_ntp() { [[ "$1" =~ ^[A-Za-z0-9.:-]+([[:space:]]+[A-Za-z0-9.:-]+)*$ ]]; }
# Expéditeur : « adresse » ou « Nom <adresse> ».
valide_expediteur() {
    local adresse="$1"
    if [[ "$1" =~ \<([^\<\>]+)\>$ ]]; then adresse="${BASH_REMATCH[1]}"; fi
    valide_email "$adresse" && [[ "$1" != *[$'\n\r']* ]]
}

# reseaux_valides "a,b" : chaque élément est une adresse ou un réseau IPv4 / IPv6.
reseaux_valides() {
    python3 -I - "$1" <<'PY'
import ipaddress, sys
items = [x.strip() for x in sys.argv[1].split(",") if x.strip()]
try:
    for x in items:
        ipaddress.ip_network(x, strict=False)
except ValueError:
    sys.exit(1)
sys.exit(0 if items else 1)
PY
}

# reseaux_famille "a,b" 4|6 : les réseaux de cette famille, écrits « a, b » (forme normalisée), ou rien.
reseaux_famille() {
    python3 -I - "$1" "$2" <<'PY'
import ipaddress, sys
nets = [ipaddress.ip_network(x.strip(), strict=False) for x in sys.argv[1].split(",") if x.strip()]
print(", ".join(str(n) for n in nets if n.version == int(sys.argv[2])))
PY
}

# adresse_dans_reseaux IP "a,b" : 0 si IP appartient à l'un des réseaux.
adresse_dans_reseaux() {
    python3 -I - "$1" "$2" <<'PY'
import ipaddress, sys
try:
    ip = ipaddress.ip_address(sys.argv[1].split("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    nets = [ipaddress.ip_network(x.strip(), strict=False) for x in sys.argv[2].split(",") if x.strip()]
except ValueError:
    sys.exit(1)
sys.exit(0 if any(ip in n for n in nets) else 1)
PY
}

vide_ou() {
    local fonction="$1" valeur="$2"
    [[ -z "$valeur" ]] || "$fonction" "$valeur"
}

# demander CLE QUESTION DEFAUT VALIDATEUR [secret] : pose la question (sauf si le fichier de réponses y a déjà
# répondu) jusqu'à obtenir une réponse valide. Sans terminal : valeur par défaut, et arrêt si elle est invalide.
demander() {
    local cle="$1" question="$2" defaut="$3" validateur="$4" secret="${5:-}" reponse invite
    while true; do
        if [[ ! -v "REP[$cle]" ]]; then
            if [[ "$INTERACTIF" == "1" ]]; then
                invite="$question"
                if [[ -n "$defaut" ]]; then invite+=" [$defaut]"; fi
                if [[ -n "$secret" ]]; then
                    read -r -s -p "$invite : " reponse || reponse=""
                    printf '\n' >&2
                else
                    read -r -p "$invite : " reponse || reponse=""
                fi
                reponse="$(trim "$reponse")"
                REP[$cle]="${reponse:-$defaut}"
            else
                REP[$cle]="$defaut"
            fi
        fi
        if "$validateur" "${REP[$cle]}"; then return 0; fi
        if [[ "$INTERACTIF" != "1" ]]; then
            die "Réponse invalide pour $cle : « ${REP[$cle]} » ($question)."
        fi
        log_warn "Réponse invalide : « ${REP[$cle]} ». Recommencez."
        unset "REP[$cle]"
    done
}

v_domaine() { valide_domaine "$1"; }
v_frontal() { vide_ou reseaux_valides "$1"; }
v_reseaux() { vide_ou reseaux_valides "$1"; }
v_ntp() { vide_ou valide_ntp "$1"; }
v_email_facultatif() { vide_ou valide_email "$1"; }
v_hote_facultatif() { vide_ou valide_hote "$1"; }
# Identifiant et mot de passe du relais : tout est permis, sauf ce qui ne pourrait pas être relu à l'identique (valeur_env).
v_ecrivable() { valeur_env "$1" >/dev/null; }
v_expediteur() { valide_expediteur "$1" && valeur_env "$1" >/dev/null; }

poser_les_questions() {
    demander DOMAINE "Nom de domaine public du site (par exemple reservation.ville.fr)" "" v_domaine
    demander FRONTAL "Adresse IP du frontal de la DSI, s'il y en a un devant ce serveur (Entrée = aucun)" "" v_frontal
    if [[ "$PREPARATION" == "1" ]]; then
        demander RESEAU_ADMIN "Réseau d'administration SSH de la DSI, par exemple 192.0.2.0/24 (Entrée = aucun)" "" v_reseaux
        local defaut_pf=non
        if [[ -n "${REP[RESEAU_ADMIN]}" ]]; then defaut_pf=oui; fi
        demander PARE_FEU "Installer le pare-feu (SSH depuis ce réseau seulement, 80 et 443) ? oui/non" "$defaut_pf" valide_oui_non
        if [[ "${REP[PARE_FEU]}" == "oui" && -z "${REP[RESEAU_ADMIN]}" ]]; then
            die "Le pare-feu fermerait SSH à tout le monde : indiquez RESEAU_ADMIN, ou répondez « non » pour PARE_FEU."
        fi
        demander SERVEURS_NTP "Serveur(s) de temps de la DSI, séparés par des espaces (Entrée = ceux de Debian)" "" v_ntp
        demander MISES_A_JOUR_AUTO "Mises à jour de sécurité automatiques ? oui/non" "oui" valide_oui_non
    fi
    demander RESEAU_SUPERVISION "Réseau de la supervision autorisé à lire /sante (Entrée = aucun)" "" v_reseaux
    if [[ -z "${REP[FRONTAL]}" ]]; then
        demander CERTIFICAT "Certificat HTTPS : dsi, letsencrypt ou temporaire" "temporaire" valide_certificat
        if [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then
            demander CERTIFICAT_FULLCHAIN "Chemin du certificat fourni (fullchain.pem : certificat + chaîne)" "" valide_fichier
            demander CERTIFICAT_CLE "Chemin de la clé privée fournie (privkey.pem)" "" valide_fichier
        elif [[ "${REP[CERTIFICAT]}" == "letsencrypt" ]]; then
            demander LETSENCRYPT_EMAIL "Adresse e-mail pour les avis d'expiration du certificat" "" valide_email
        fi
    else
        REP[CERTIFICAT]=frontal
    fi
    demander SMTP_HOTE "Relais d'envoi des e-mails (SMTP) de la DSI (Entrée = plus tard)" "" v_hote_facultatif
    if [[ -n "${REP[SMTP_HOTE]}" ]]; then
        demander SMTP_PORT "Port du relais (587 ou 465)" "587" valide_port
        demander SMTP_UTILISATEUR "Identifiant sur le relais (Entrée = aucun)" "" v_ecrivable
        if [[ -n "${REP[SMTP_UTILISATEUR]}" ]]; then
            demander SMTP_MOT_DE_PASSE "Mot de passe sur le relais (ne s'affiche pas)" "" v_ecrivable secret
        fi
        demander MAIL_EXPEDITEUR "Expéditeur des e-mails" \
            "Conservatoire de Montluçon <ne-pas-repondre@${REP[DOMAINE]}>" v_expediteur
        demander EMAIL_TEST "Votre adresse, pour recevoir un e-mail d'essai (Entrée = pas d'essai)" "" v_email_facultatif
    fi
    demander ADMIN_EMAIL "Adresse e-mail du premier administrateur (Entrée = plus tard)" "" v_email_facultatif
    if [[ -n "${REP[ADMIN_EMAIL]}" ]]; then
        demander ADMIN_NOM "Nom complet de l'administrateur (par exemple Camille Durand)" "" valide_nom
    fi
}

recapitulatif() {
    local cle valeur
    printf '\nRécapitulatif :\n' >&2
    for cle in "${REPONSE_CLES[@]}"; do
        if [[ ! -v "REP[$cle]" ]]; then continue; fi
        valeur="${REP[$cle]}"
        if [[ "$cle" == "SMTP_MOT_DE_PASSE" && -n "$valeur" ]]; then valeur="(renseigné, non affiché)"; fi
        printf '  %-20s %s\n' "$cle" "${valeur:-(vide)}" >&2
    done
    printf '\n' >&2
}

# --- Configuration : valeur sûre pour systemd ----------------------------------------
# valeur_env VALEUR : la valeur telle qu'elle doit être écrite dans resco.env pour que systemd (et load_env_file)
# la relisent À L'IDENTIQUE. Écrite telle quelle si c'est possible (systemd ne lit les guillemets qu'en tête de valeur) ;
# sinon entre apostrophes (rien n'y est interprété), ou entre guillemets si elle contient une apostrophe mais ni « " »
# ni barre oblique inverse (seuls caractères interprétés entre guillemets) ; refusée dans les autres cas (retour 1).
valeur_env() {
    local v="$1"
    if [[ "$v" == *[$'\n\r']* ]]; then return 1; fi
    if [[ "$v" != *\\* && "$v" != \"* && "$v" != \'* && "$v" == "$(trim "$v")" ]]; then
        printf '%s' "$v"
    elif [[ "$v" != *\'* ]]; then
        printf "'%s'" "$v"
    elif [[ "$v" != *\"* && "$v" != *\\* ]]; then
        printf '"%s"' "$v"
    else
        return 1
    fi
}

ecrire_reglage() {
    local cle="$1" valeur
    valeur="$(valeur_env "$2")" ||
        die "La valeur de $cle contient un retour à la ligne, ou à la fois une apostrophe et un caractère spécial : impossible de l'écrire sans risque. Renseignez-la à la main dans $RESCO_ENV_FILE (configuration.md)."
    set_env_value "$cle" "$valeur"
}

# --- Pare-feu (nftables) ---------------------------------------------------------------
# rendu_nftables ADMIN SOURCES_WEB PORTS_WEB : le contenu de /etc/nftables.conf. SOURCES_WEB vide = tout Internet.
rendu_nftables() {
    local admin="$1" web="$2" ports="$3" a4 a6 w4 w6
    a4="$(reseaux_famille "$admin" 4)"
    a6="$(reseaux_famille "$admin" 6)"
    printf '#!/usr/sbin/nft -f\n%s\n' "$NFT_MARK"
    cat <<'EOF'
# Seules connexions entrantes acceptées : SSH depuis le réseau d'administration, et le site.
# Le reste est refusé. À modifier en connaissance de cause, puis : nft -c -f /etc/nftables.conf && systemctl restart nftables
flush ruleset

table inet filter {
    chain input {
        type filter hook input priority 0; policy drop;
        iif lo accept
        ct state established,related accept
        ct state invalid drop
        ip protocol icmp accept
        ip6 nexthdr icmpv6 accept
EOF
    if [[ -n "$a4" ]]; then printf '        tcp dport 22 ip saddr { %s } accept\n' "$a4"; fi
    if [[ -n "$a6" ]]; then printf '        tcp dport 22 ip6 saddr { %s } accept\n' "$a6"; fi
    if [[ -z "$web" ]]; then
        printf '        tcp dport { %s } accept\n' "$ports"
    else
        w4="$(reseaux_famille "$web" 4)"
        w6="$(reseaux_famille "$web" 6)"
        if [[ -n "$w4" ]]; then printf '        tcp dport { %s } ip saddr { %s } accept\n' "$ports" "$w4"; fi
        if [[ -n "$w6" ]]; then printf '        tcp dport { %s } ip6 saddr { %s } accept\n' "$ports" "$w6"; fi
    fi
    cat <<'EOF'
    }
    chain forward {
        type filter hook forward priority 0; policy drop;
    }
    chain output {
        type filter hook output priority 0; policy accept;
    }
}
EOF
}

# nft_remplacable FICHIER : 0 si l'assistant peut écrire ce fichier (absent, écrit par lui, ou sans aucune règle).
nft_remplacable() {
    [[ ! -e "$1" ]] || grep -qF "$NFT_MARK" "$1" || ! grep -qE 'dport|saddr|daddr|accept|drop|reject' "$1"
}

# adresse_client_ssh : l'adresse d'où l'opérateur est connecté en SSH, ou rien (console, ou inconnue).
adresse_client_ssh() {
    local adresse="${SSH_CONNECTION%% *}"
    if [[ -z "$adresse" ]]; then
        # sudo efface SSH_CONNECTION : « who -m » donne l'origine de la session, entre parenthèses.
        adresse="$(who -m 2>/dev/null | sed -n 's/.*(\([0-9A-Fa-f:.]*\)).*/\1/p' | head -n 1 || true)"
    fi
    printf '%s' "$adresse"
}

installer_pare_feu() {
    local web="" ports="80, 443" client tmp sauvegarde reponse
    if [[ -n "${REP[FRONTAL]}" ]]; then
        # Derrière le frontal, nginx n'écoute qu'en HTTP et SEUL le frontal doit pouvoir le joindre (installation.md, §7).
        ports="80"
        web="${REP[FRONTAL]}"
        if [[ -n "${REP[RESEAU_SUPERVISION]}" ]]; then web+=",${REP[RESEAU_SUPERVISION]}"; fi
    fi
    if ! nft_remplacable "$NFT_FILE"; then
        log_warn "$NFT_FILE contient déjà des règles qui ne viennent pas de l'assistant : conservé, pare-feu non modifié."
        return 0
    fi
    tmp="$(mktemp)"
    rendu_nftables "${REP[RESEAU_ADMIN]}" "$web" "$ports" >"$tmp"
    nft -c -f "$tmp" || { rm -f "$tmp"; die "Le pare-feu préparé est refusé par nft (détail ci-dessus) : rien n'a été modifié."; }

    # Garde-fou : ne jamais couper l'accès de la personne qui installe.
    client="$(adresse_client_ssh)"
    if [[ -n "$client" ]] && ! adresse_dans_reseaux "$client" "${REP[RESEAU_ADMIN]}"; then
        rm -f "$tmp"
        die "Vous êtes connecté depuis $client, qui n'est pas dans RESEAU_ADMIN (${REP[RESEAU_ADMIN]}) : le pare-feu vous couperait l'accès SSH. Corrigez RESEAU_ADMIN (ou répondez « non » pour PARE_FEU) et relancez. Rien n'a été modifié."
    fi
    if [[ -z "$client" && -z "${SSH_TTY:-}" && "$INTERACTIF" != "1" ]] && [[ "$(tty 2>/dev/null || true)" != /dev/tty[0-9]* ]]; then
        log_warn "Origine de la connexion inconnue : pare-feu NON activé par prudence. Il est prêt dans $NFT_FILE.propose ; activez-le à la console : cp $NFT_FILE.propose $NFT_FILE && systemctl enable --now nftables"
        install -m 0644 "$tmp" "$NFT_FILE.propose"
        rm -f "$tmp"
        return 0
    fi

    if [[ -e "$NFT_FILE" ]]; then
        sauvegarde="$NFT_FILE.avant-resco"
        if [[ ! -e "$sauvegarde" ]]; then cp -p "$NFT_FILE" "$sauvegarde"; fi
    fi
    install -m 0755 "$tmp" "$NFT_FILE"
    rm -f "$tmp"
    systemctl enable nftables >/dev/null 2>&1 || true
    systemctl restart nftables
    log_info "Pare-feu actif : SSH depuis ${REP[RESEAU_ADMIN]} seulement, site sur le(s) port(s) $ports."
    if [[ "$INTERACTIF" == "1" ]]; then
        # Les connexions déjà ouvertes restent permises (« established ») : seule une NOUVELLE connexion prouve que
        # le réseau d'administration est le bon. Sans réponse « oui » dans les 3 minutes, on retire tout.
        log_info "Vérifiez MAINTENANT, depuis une SECONDE fenêtre, que vous pouvez toujours ouvrir une connexion SSH."
        reponse=""
        read -r -t 180 -p "La nouvelle connexion SSH fonctionne-t-elle ? Sans réponse dans 3 minutes, le pare-feu est retiré. [o/N] " \
            reponse </dev/tty || reponse=""
        printf '\n' >&2
        reponse="${reponse,,}"
        if [[ "$reponse" != "o" && "$reponse" != "oui" ]]; then
            nft flush ruleset
            systemctl disable nftables >/dev/null 2>&1 || true
            if [[ -n "${sauvegarde:-}" ]]; then cp -p "$sauvegarde" "$NFT_FILE"; fi
            die "Pare-feu retiré (aucune règle active). Vérifiez RESEAU_ADMIN avec la DSI, puis relancez l'assistant."
        fi
    fi
}

# --- Supervision de /sante ------------------------------------------------------------
# ajouter_supervision FICHIER "a,b" : ajoute « allow a; » … dans le bloc « location = /sante », juste avant
# « deny all; ». Un réseau déjà autorisé n'est pas ajouté deux fois.
ajouter_supervision() {
    local fichier="$1" reseaux tmp
    reseaux="$(python3 -I - "$2" <<'PY'
import ipaddress, sys
print(" ".join(str(ipaddress.ip_network(x.strip(), strict=False)) for x in sys.argv[1].split(",") if x.strip()))
PY
)"
    tmp="$(mktemp)"
    RESEAUX="$reseaux" awk '
        BEGIN { n = split(ENVIRON["RESEAUX"], voulus, " ") }
        /^[[:space:]]*location[[:space:]]+=[[:space:]]+\/sante[[:space:]]*\{/ { dans = 1 }
        dans && /^[[:space:]]*allow[[:space:]]+[^;]+;/ {
            v = $0; sub(/^[[:space:]]*allow[[:space:]]+/, "", v); sub(/;.*/, "", v); deja[v] = 1
        }
        dans && /^[[:space:]]*deny[[:space:]]+all;/ {
            for (i = 1; i <= n; i++) if (!(voulus[i] in deja)) printf "    allow %s;    # supervision (deploy/assistant.sh)\n", voulus[i]
            dans = 0
        }
        { print }' "$fichier" >"$tmp"
    cat "$tmp" >"$fichier"
    rm -f "$tmp"
}

# --- Certificats ----------------------------------------------------------------------
# verifier_certificat FULLCHAIN CLE DOMAINE : le certificat est valide, couvre le domaine et va avec la clé.
verifier_certificat() {
    local cert="$1" cle="$2" domaine="$3"
    openssl x509 -in "$cert" -noout >/dev/null 2>&1 || die "$cert n'est pas un certificat au format PEM."
    openssl pkey -in "$cle" -noout >/dev/null 2>&1 || die "$cle n'est pas une clé privée PEM (ou elle est protégée par une phrase de passe)."
    [[ "$(openssl x509 -in "$cert" -noout -pubkey)" == "$(openssl pkey -in "$cle" -pubout)" ]] ||
        die "La clé $cle ne correspond pas au certificat $cert."
    openssl x509 -in "$cert" -noout -checkend 0 >/dev/null || die "Le certificat $cert est expiré."
    openssl x509 -in "$cert" -noout -checkhost "$domaine" | grep -q 'does match' ||
        die "Le certificat $cert ne couvre pas le nom $domaine."
}

installer_certificat_dsi() {
    verifier_certificat "${REP[CERTIFICAT_FULLCHAIN]}" "${REP[CERTIFICAT_CLE]}" "${REP[DOMAINE]}"
    install -d -m 0750 -o root -g root "$TLS_DIR"
    if [[ -f "$TLS_DIR/fullchain.pem" ]] && ! cmp -s "${REP[CERTIFICAT_FULLCHAIN]}" "$TLS_DIR/fullchain.pem"; then
        cp -p "$TLS_DIR/fullchain.pem" "$TLS_DIR/fullchain.pem.ancien"
        cp -p "$TLS_DIR/privkey.pem" "$TLS_DIR/privkey.pem.ancien" 2>/dev/null || true
    fi
    install -m 0644 -o root -g root "${REP[CERTIFICAT_FULLCHAIN]}" "$TLS_DIR/fullchain.pem"
    install -m 0600 -o root -g root "${REP[CERTIFICAT_CLE]}" "$TLS_DIR/privkey.pem"
    log_info "Certificat de la DSI installé dans $TLS_DIR."
}

# site_vers_letsencrypt FICHIER DOMAINE : fait lire à nginx le certificat de Let's Encrypt.
site_vers_letsencrypt() {
    local live="/etc/letsencrypt/live/$2"
    sed -E -i \
        -e "s#^([[:space:]]*ssl_certificate[[:space:]]+)[^;]+;#\\1$live/fullchain.pem;#" \
        -e "s#^([[:space:]]*ssl_certificate_key[[:space:]]+)[^;]+;#\\1$live/privkey.pem;#" "$1"
}

installer_letsencrypt() {
    local site="$NGINX_DIR/sites-available/resco" sauvegarde
    if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then apt-get install -y -qq --no-install-recommends certbot; fi
    install -d -m 0755 /var/www/html
    if ! certbot certonly --webroot -w /var/www/html -d "${REP[DOMAINE]}" --non-interactive --agree-tos \
        -m "${REP[LETSENCRYPT_EMAIL]}" --keep-until-expiring --deploy-hook "systemctl reload nginx"; then
        log_warn "Let's Encrypt a refusé le certificat (le nom ${REP[DOMAINE]} pointe-t-il vers ce serveur ? le port 80 est-il ouvert depuis Internet ?). Le certificat temporaire reste en place ; relancez l'assistant une fois le problème réglé."
        return 1
    fi
    sauvegarde="$(mktemp)"
    cp -p "$site" "$sauvegarde"
    site_vers_letsencrypt "$site" "${REP[DOMAINE]}"
    if nginx -t 2>/dev/null; then
        systemctl reload nginx
        rm -f "$sauvegarde"
        log_info "Certificat Let's Encrypt en place ; il se renouvelle tout seul (minuteur certbot.timer)."
    else
        cp -p "$sauvegarde" "$site"
        rm -f "$sauvegarde"
        log_warn "nginx refuse le certificat Let's Encrypt : configuration remise comme avant (certificat temporaire)."
        return 1
    fi
}

# --- Préparation du système ----------------------------------------------------------
preparer_heure() {
    if dpkg-query -W -f='${Status}' chrony ntpsec openntpd 2>/dev/null | grep -q 'install ok installed'; then
        log_info "Un service de temps est déjà installé par la DSI (chrony, ntpsec ou openntpd) : conservé."
    else
        if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then apt-get install -y -qq --no-install-recommends systemd-timesyncd; fi
        if [[ -n "${REP[SERVEURS_NTP]:-}" ]]; then
            install -d -m 0755 /etc/systemd/timesyncd.conf.d
            printf '# Écrit par deploy/assistant.sh (PRJ-RESCO)\n[Time]\nNTP=%s\n' "${REP[SERVEURS_NTP]}" \
                >/etc/systemd/timesyncd.conf.d/resco.conf
            systemctl restart systemd-timesyncd || true
        fi
        timedatectl set-ntp true || log_warn "Impossible d'activer la synchronisation de l'heure (timedatectl set-ntp true)."
    fi
}

preparer_mises_a_jour() {
    if [[ "${REP[MISES_A_JOUR_AUTO]:-oui}" != "oui" ]]; then
        log_info "Mises à jour automatiques : non demandées."
        return 0
    fi
    if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then apt-get install -y -qq --no-install-recommends unattended-upgrades; fi
    # Réglage standard de Debian : chaque jour, mise à jour de la liste et installation des correctifs de SÉCURITÉ.
    printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
        >/etc/apt/apt.conf.d/20auto-upgrades
    log_info "Mises à jour de sécurité automatiques activées (unattended-upgrades)."
}

# --- Vérifications finales ------------------------------------------------------------
resultat() {
    if [[ "$1" == "0" ]]; then
        printf '  ✓ %s\n' "$2" >&2
        RESULTATS_OK=$((RESULTATS_OK + 1))
    else
        printf '  ✗ %s\n' "$2" >&2
        RESULTATS_KO=$((RESULTATS_KO + 1))
    fi
}

egal() { [[ "$1" == "$2" ]]; }

# ports_publics : les ports TCP qui écoutent ailleurs que sur 127.0.0.1 / ::1, un par ligne, triés.
ports_publics() {
    ss -H -ltn | awk '{ print $4 }' | grep -vE '^(127\.[0-9.]+|\[::1\]|::1)(%[^:]*)?:' | sed -E 's/.*:([0-9]+)$/\1/' | sort -un
}

verifications() {
    local release="$1" domaine="${REP[DOMAINE]}" sortie code ports attendus en_trop timer
    systemctl is-active --quiet resco.service
    resultat $? "Application en service (resco.service)"
    for timer in resco-scheduler.timer resco-purge.timer resco-backup.timer; do
        systemctl is-active --quiet "$timer"
        resultat $? "Tâche planifiée active ($timer)"
    done
    systemctl is-active --quiet postgresql
    resultat $? "Base de données PostgreSQL en service"
    wait_health 5 2 2>/dev/null
    resultat $? "Contrôle de santé /sante (application et pages)"

    sortie="$(manage_in "$release" check --deploy 2>&1 || true)"
    if printf '%s\n' "$sortie" | grep -E '\((security|resco)\.[EW][0-9]+\)' | grep -vqE 'security\.W(005|021)'; then
        resultat 1 "Réglages de production (check --deploy) : $(printf '%s\n' "$sortie" | grep -oE '(security|resco)\.[EW][0-9]+' | grep -vE 'W005|W021' | sort -u | tr '\n' ' ')"
    else
        resultat 0 "Réglages de production (check --deploy)"
    fi
    manage_in "$release" totp_key >/dev/null 2>&1
    resultat $? "Clé de la double authentification (totp_key)"

    if [[ -n "${REP[FRONTAL]}" ]]; then attendus="22 80"; else attendus="22 80 443"; fi
    ports="$(ports_publics | tr '\n' ' ')"
    en_trop=""
    for code in $ports; do
        if [[ " $attendus " != *" $code "* ]]; then en_trop+="$code "; fi
    done
    egal "$en_trop" ""
    resultat $? "Ports ouverts sur le réseau : ${ports:-aucun} (attendus : $attendus)"

    if [[ -z "${REP[FRONTAL]}" ]]; then
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$domaine:80:127.0.0.1" "http://$domaine/" || true)"
        egal "$code" 301
        resultat $? "Redirection de http:// vers https:// (code $code)"
        sortie="$(curl -skI --max-time 10 --resolve "$domaine:443:127.0.0.1" "https://$domaine/" || true)"
        grep -qi '^strict-transport-security:' <<<"$sortie" && grep -qi '^content-security-policy:' <<<"$sortie"
        resultat $? "Site en HTTPS avec ses en-têtes de sécurité"
        code="$(curl -sk -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$domaine:443:127.0.0.1" \
            "https://$domaine/sante" || true)"
        # Depuis le serveur lui-même, /sante est autorisé : on vérifie seulement qu'il répond.
        egal "$code" 200
        resultat $? "/sante répond (code $code ; fermé à toute autre adresse que le serveur et la supervision)"
        # Certificat temporaire = auto-signé (émetteur identique au sujet), et pas de certificat Let's Encrypt en service.
        if [[ "$(openssl x509 -in "$TLS_DIR/fullchain.pem" -noout -subject 2>/dev/null | sed 's/^subject=//')" == \
            "$(openssl x509 -in "$TLS_DIR/fullchain.pem" -noout -issuer 2>/dev/null | sed 's/^issuer=//')" ]] &&
            ! grep -qF "/etc/letsencrypt/live/$domaine/" "$NGINX_DIR/sites-available/resco" 2>/dev/null; then
            resultat 1 "Certificat HTTPS définitif (le certificat TEMPORAIRE de 30 jours est en place)"
        else
            resultat 0 "Certificat HTTPS définitif"
        fi
    fi
    compgen -G "$RESCO_BACKUP_DIR/resco-*.dump" >/dev/null
    resultat $? "Première sauvegarde présente dans $RESCO_BACKUP_DIR"
    egal "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)" yes
    resultat $? "Heure synchronisée (NTP)"
    if egal "${REP[SMTP_HOTE]}" ""; then resultat 1 "Relais d'envoi des e-mails renseigné"; else resultat 0 "Relais d'envoi des e-mails renseigné"; fi
}

# --- Programme principal ----------------------------------------------------------------
main() {
    local fichier_reponses="" release journal admins
    PREPARATION=1
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --reponses)
                fichier_reponses="${2:-}"
                [[ -n "$fichier_reponses" ]] || die "--reponses attend un nom de fichier."
                shift 2
                ;;
            --modele)
                modele_reponses
                exit 0
                ;;
            --sans-preparation)
                PREPARATION=0
                shift
                ;;
            --oui)
                RESCO_ASSUME_YES=1
                shift
                ;;
            -h | --help | --aide)
                usage
                exit 0
                ;;
            *) die "Option inconnue : $1 (voir --aide)." ;;
        esac
    done

    require_root
    journal="/root/resco-assistant-$(date +%Y%m%d-%H%M%S).log"
    install -m 0600 /dev/null "$journal"
    exec > >(tee -a "$journal") 2> >(tee -a "$journal" >&2)
    log_info "Journal de l'assistant : $journal"

    # =========================================================================
    step "1/8 Contrôles"
    # =========================================================================
    if [[ "${RESCO_SKIP_OS_CHECK:-0}" != "1" ]]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        [[ "${ID:-}" == "debian" && "${VERSION_ID:-}" == "13" ]] ||
            die "L'application s'installe sur Debian 13. Système détecté : ${PRETTY_NAME:-inconnu}."
        [[ "$(uname -m)" == "x86_64" ]] || die "Architecture $(uname -m) non prise en charge (x86-64 attendu)."
    fi
    [[ -f "$SRC_DIR/VERSION" && -d "$SRC_DIR/wheelhouse" ]] ||
        die "Lancez l'assistant depuis l'archive resco-<version>.tar.gz décompressée (VERSION et wheelhouse/ introuvables)."
    # L'assistant contrôle les adresses réseau avec Python, déjà présent sur la plupart des Debian.
    if ! command -v python3 >/dev/null 2>&1; then
        [[ "${RESCO_SKIP_APT:-0}" != "1" ]] || die "python3 est introuvable."
        log_info "Installation de python3 (nécessaire à l'assistant et à l'application)."
        apt-get update -qq
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3
    fi
    log_info "Archive : PRJ-RESCO $(tr -d '[:space:]' <"$SRC_DIR/VERSION")"

    # =========================================================================
    step "2/8 Vos réponses"
    # =========================================================================
    if [[ -n "$fichier_reponses" ]]; then
        lire_reponses "$fichier_reponses"
        log_info "Réponses lues dans $fichier_reponses."
    elif [[ -t 0 ]]; then
        INTERACTIF=1
        log_info "Répondez aux questions (Entrée = valeur entre crochets). Rien n'est modifié avant votre confirmation."
    else
        die "Pas de terminal pour poser les questions : utilisez --reponses FICHIER (modèle : $0 --modele)."
    fi
    poser_les_questions
    recapitulatif
    if [[ "$INTERACTIF" == "1" && "${RESCO_ASSUME_YES:-0}" != "1" ]]; then
        ask_yes_no "Lancer l'installation avec ces réponses ?" o || die "Installation abandonnée : rien n'a été modifié."
    fi

    # =========================================================================
    step "3/8 Préparation du système"
    # =========================================================================
    if [[ "$PREPARATION" == "1" ]]; then
        if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then
            export DEBIAN_FRONTEND=noninteractive
            apt-get update -qq
            apt-get install -y -qq --no-install-recommends nftables curl openssl ca-certificates iproute2
        fi
        preparer_heure
        preparer_mises_a_jour
        if [[ "${REP[PARE_FEU]:-non}" == "oui" ]]; then
            installer_pare_feu
        else
            log_info "Pare-feu : laissé à la DSI (installation.md, §3)."
        fi
    else
        log_info "Préparation du système ignorée (--sans-preparation) : heure, mises à jour et pare-feu restent à la DSI."
    fi

    # =========================================================================
    step "4/8 Certificat HTTPS"
    # =========================================================================
    case "${REP[CERTIFICAT]}" in
        dsi) installer_certificat_dsi ;;
        letsencrypt) log_info "Certificat Let's Encrypt : demandé à l'étape 6, une fois le site en service." ;;
        frontal) log_info "Le frontal de la DSI gère le certificat." ;;
        *) log_info "Certificat temporaire de 30 jours (créé par l'installation) : à remplacer avant l'ouverture au public." ;;
    esac

    # =========================================================================
    step "5/8 Installation de l'application"
    # =========================================================================
    local -a options=(--server-name "${REP[DOMAINE]}" --sans-admin)
    if [[ -n "${REP[FRONTAL]}" ]]; then options+=(--frontal "${REP[FRONTAL]}"); fi
    if [[ "$INTERACTIF" != "1" || "${RESCO_ASSUME_YES:-0}" == "1" ]]; then options+=(--oui); fi
    "$DEPLOY_DIR/install.sh" "${options[@]}" </dev/null ||
        die "L'installation s'est arrêtée (message ci-dessus ; journal : $journal). Corrigez la cause, puis relancez l'assistant : ce qui est déjà fait est gardé."
    release="$(current_release)"
    [[ -n "$release" ]] || die "Aucune version en service après l'installation."

    # =========================================================================
    step "6/8 Réglages"
    # =========================================================================
    if [[ -n "${REP[SMTP_HOTE]}" ]]; then
        ecrire_reglage RESCO_MAIL_FROM "${REP[MAIL_EXPEDITEUR]}"
        ecrire_reglage RESCO_SMTP_HOST "${REP[SMTP_HOTE]}"
        ecrire_reglage RESCO_SMTP_PORT "${REP[SMTP_PORT]}"
        if [[ -n "${REP[SMTP_UTILISATEUR]}" ]]; then
            ecrire_reglage RESCO_SMTP_USER "${REP[SMTP_UTILISATEUR]}"
            ecrire_reglage RESCO_SMTP_PASSWORD "${REP[SMTP_MOT_DE_PASSE]}"
        fi
        log_info "Relais d'envoi enregistré dans $RESCO_ENV_FILE."
    else
        log_warn "Relais d'envoi non renseigné : les e-mails attendent dans la file. Plus tard : installation.md, §5, étape 5."
    fi
    if [[ "${REP[CERTIFICAT]}" == "temporaire" ]] && ! grep -qE '^RESCO_HSTS_SECONDS=' "$RESCO_ENV_FILE"; then
        # Avec un certificat d'essai, les navigateurs ne « retiennent » HTTPS que 5 minutes (installation.md, §6).
        set_env_value RESCO_HSTS_SECONDS 300
        log_info "RESCO_HSTS_SECONDS=300 (certificat temporaire) : retirez cette ligne une fois le vrai certificat en place."
    fi
    load_env_file "$RESCO_ENV_FILE"
    systemctl restart resco.service
    wait_health 30 2 || die "L'application ne répond plus après les réglages : journalctl -u resco -n 100 --no-pager"

    if [[ -n "${REP[RESEAU_SUPERVISION]}" && -f "$NGINX_DIR/snippets/resco-locations.inc" ]]; then
        cp -p "$NGINX_DIR/snippets/resco-locations.inc" "$NGINX_DIR/snippets/resco-locations.inc.avant-assistant"
        ajouter_supervision "$NGINX_DIR/snippets/resco-locations.inc" "${REP[RESEAU_SUPERVISION]}"
        if nginx -t 2>/dev/null; then
            systemctl reload nginx
            log_info "Supervision autorisée sur /sante : ${REP[RESEAU_SUPERVISION]}."
        else
            cp -p "$NGINX_DIR/snippets/resco-locations.inc.avant-assistant" "$NGINX_DIR/snippets/resco-locations.inc"
            log_warn "nginx refuse l'autorisation de la supervision : fichier remis comme avant (installation.md, §5, étape 6)."
        fi
    fi

    if [[ "${REP[CERTIFICAT]}" == "letsencrypt" ]]; then
        installer_letsencrypt || true
    fi

    if [[ -n "${REP[EMAIL_TEST]:-}" ]]; then
        if manage_in "$release" sendtestemail "${REP[EMAIL_TEST]}"; then
            log_info "E-mail d'essai envoyé à ${REP[EMAIL_TEST]} : vérifiez sa réception (et les indésirables)."
        else
            log_warn "L'e-mail d'essai n'est pas parti : vérifiez le relais (RESCO_SMTP_*) dans $RESCO_ENV_FILE."
        fi
    fi

    # =========================================================================
    step "7/8 Premier administrateur"
    # =========================================================================
    admins="$(manage_in "$release" shell -c \
        'from core.models import StaffUser; print(StaffUser.objects.filter(role=StaffUser.Role.ADMIN).count())' |
        tail -n 1 || echo 0)"
    if [[ "$admins" != "0" ]]; then
        log_info "$admins administrateur(s) déjà présent(s)."
    elif [[ -n "${REP[ADMIN_EMAIL]:-}" && -t 0 ]]; then
        log_info "Choisissez le mot de passe de ${REP[ADMIN_EMAIL]} (12 caractères au moins, de plusieurs types)."
        manage_in "$release" createadmin --email "${REP[ADMIN_EMAIL]}" --nom "${REP[ADMIN_NOM]}" ||
            log_warn "Administrateur non créé. Plus tard : sudo resco-manage createadmin --email … --nom \"…\""
    else
        log_info "À faire depuis un terminal : sudo resco-manage createadmin --email prenom.nom@exemple.fr --nom \"Prénom Nom\""
    fi

    # =========================================================================
    step "8/8 Vérifications"
    # =========================================================================
    set +e
    verifications "$release"
    set -e

    cat >&2 <<EOF

Installation terminée : $RESULTATS_OK vérification(s) réussie(s), $RESULTATS_KO à revoir (✗ ci-dessus).
Site : https://${REP[DOMAINE]}    Connexion des agents : https://${REP[DOMAINE]}/gestion/connexion

Ce qui reste à faire par des personnes (docs/exploitation/installation-pas-a-pas.md, « Après l'installation ») :
  - copier $RESCO_ENV_FILE au coffre de la DSI (il contient les clés : sans lui, une sauvegarde est inutilisable) ;
  - faire externaliser $RESCO_BACKUP_DIR par la DSI ;
  - faire poser SPF, DKIM et DMARC pour le domaine d'envoi (installation.md, §4) ;
  - remplacer le certificat s'il est encore temporaire ;
  - l'administrateur se connecte, active la double authentification et suit le guide de l'administrateur ;
  - faire un essai complet depuis un téléphone (réserver, ouvrir le lien reçu, annuler).
EOF
    if [[ -n "$fichier_reponses" && -n "${REP[SMTP_MOT_DE_PASSE]:-}" ]]; then
        log_warn "Supprimez maintenant le fichier de réponses, qui contient le mot de passe du relais : shred -u $fichier_reponses"
    fi
}

# Le fichier peut être « sourcé » par les tests (scripts/tests/test_assistant.sh) sans rien lancer.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
