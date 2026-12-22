#!/usr/bin/env bash
# =============================================================================
# Rendevo — assistant d'installation : TOUT installer sur un serveur Debian 13 neuf, en une commande.
#
# À lancer en root, depuis le dossier de l'archive décompressée :
#     tar xzf resco-1.5.1.tar.gz && cd resco-1.5.1
#     ./deploy/assistant.sh                              questions à l'écran, puis installation
#     ./deploy/assistant.sh --reponses /root/reponses.conf    sans aucune question (automatique)
#     ./deploy/assistant.sh --modele > reponses.conf          modèle du fichier de réponses, à remplir
#
# L'assistant enchaîne, dans l'ordre (guide : docs/exploitation/installation-pas-a-pas.md) :
#   1. contrôles (Debian 13, archive complète) ;
#   2. vos réponses (nom de domaine, réseaux de la DSI, certificat, relais d'envoi, connexion des agents par
#      l'annuaire de la collectivité si la DSI l'a préparée, administrateur), puis un récapitulatif à confirmer ;
#   3. préparation du système : heure synchronisée, mises à jour de sécurité automatiques, pare-feu ;
#   4. certificat HTTPS fourni par la DSI (s'il y en a un), déposé AVANT l'installation ;
#   5. installation de l'application par deploy/install.sh (paquets, base, configuration, services, nginx) ;
#   6. réglages : relais d'envoi des e-mails, connexion par l'annuaire (si choisie), supervision de /sante,
#      certificat Let's Encrypt (si choisi) ;
#   7. création du premier administrateur (le mot de passe se tape à l'écran, jamais dans un fichier) ;
#   8. vérifications automatiques, puis un bilan court : vérifications réussies et échecs, adresse du site.
#
# Il peut être relancé sans danger : ce qui existe déjà est gardé (configuration, base, clés, certificat).
#
# Options :
#   --reponses FICHIER   lit les réponses dans FICHIER (voir --modele) ; aucune question n'est posée
#   --modele             affiche un fichier de réponses à remplir, puis s'arrête
#   --sans-preparation   ne touche ni à l'heure, ni aux mises à jour automatiques, ni au pare-feu
#                        (la DSI applique ses propres standards)
#   --changer-domaine    change seulement le nom du site d'une installation existante (par exemple pour ouvrir au
#                        public un essai installé sur l'adresse IP du serveur) : adresse des liens envoyés par e-mail,
#                        nom accepté par le site, configuration nginx et certificat
#   --partie PARTIE      refait UNE partie seulement, sur une installation existante (sauf « systeme ») :
#                        ouverture (nom du site, relais de la DSI, pare-feu, supervision, certificat, adresse de
#                        signalement des failles), annuaire
#                        (connexion des agents par l'annuaire), systeme (paquets Debian, Python, PostgreSQL, heure,
#                        mises à jour). Plus simple : deploy/regler-ouverture.sh, deploy/regler-annuaire.sh,
#                        deploy/regler-systeme.sh, qui la lancent
#   --oui                ne demande pas de confirmer le récapitulatif
#   --aide               affiche cette aide
#
# Relancer l'assistant avec un AUTRE nom de domaine fait la même chose que --changer-domaine, en plus du reste.
#
# Journal de l'assistant (sans aucun mot de passe) : /root/resco-assistant-<date>.log
# Variables facultatives (surtout pour les essais) : RESCO_SKIP_OS_CHECK=1, RESCO_SKIP_APT=1, RESCO_HOSTS_FILE.
# =============================================================================
set -Eeuo pipefail
umask 022

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$DEPLOY_DIR/../scripts/lib/common.sh"
# shellcheck source=scripts/lib/nginx.sh
. "$DEPLOY_DIR/../scripts/lib/nginx.sh"
# shellcheck source=scripts/lib/frontal.sh
. "$DEPLOY_DIR/../scripts/lib/frontal.sh"

NGINX_DIR="${RESCO_NGINX_DIR:-/etc/nginx}"
TLS_DIR="${RESCO_TLS_DIR:-/etc/ssl/resco}"
# Dossier lu par nginx pour la vérification de Let's Encrypt (bloc « /.well-known/acme-challenge/ » du site).
LETSENCRYPT_WEBROOT="${RESCO_LETSENCRYPT_WEBROOT:-/var/www/html}"
NFT_FILE="${RESCO_NFT_FILE:-/etc/nftables.conf}"
# Marque écrite en tête du pare-feu : l'assistant ne remplace qu'un fichier qu'il a lui-même écrit, ou celui,
# vide de toute règle, livré par Debian.
NFT_MARK="# Pare-feu écrit par deploy/assistant.sh (Rendevo)"
# Connexion par l'annuaire : /etc/hosts (nom du contrôleur) et dossier des unités du contrôle quotidien.
HOSTS_FILE="${RESCO_HOSTS_FILE:-/etc/hosts}"
HOSTS_MARK="# Rendevo : contrôleur de l'annuaire (deploy/assistant.sh)"
SYSTEMD_DIR="${RESCO_SYSTEMD_DIR:-/etc/systemd/system}"
# Fichier que Debian pose quand un redémarrage du SERVEUR est nécessaire (jamais fait automatiquement, SRV-12). Le
# réglage d'APT qui relance l'application après une mise à jour des paquets : scripts/lib/common.sh.
REBOOT_REQUIRED_FILE="${RESCO_REBOOT_REQUIRED_FILE:-/run/reboot-required}"

# Les réponses : une clé par question. Le fichier de réponses utilise exactement ces noms.
REPONSE_CLES=(DOMAINE ESSAI_INTERNE FRONTAL RESEAU_ADMIN PARE_FEU RESEAU_SUPERVISION RESEAUX_LARGES SERVEURS_NTP MISES_A_JOUR_AUTO
    CERTIFICAT CERTIFICAT_FULLCHAIN CERTIFICAT_CLE LETSENCRYPT_EMAIL
    MAIL_EXPEDITEUR SMTP_HOTE SMTP_PORT SMTP_UTILISATEUR SMTP_MOT_DE_PASSE EMAIL_TEST ALERTES_EMAIL
    ANNUAIRE ANNUAIRE_ADRESSE ANNUAIRE_SANS_CHIFFREMENT ANNUAIRE_IP ANNUAIRE_AUTORITE ANNUAIRE_COMPTE ANNUAIRE_MOT_DE_PASSE ANNUAIRE_BASE
    ANNUAIRE_GROUPE ANNUAIRE_FILTRE ANNUAIRE_ATTRIBUT ANNUAIRE_SEUIL ANNUAIRE_FENETRE
    ADMIN_EMAIL ADMIN_NOM CONTACT_TELEPHONE CONTACT_EMAIL SIGNALEMENT_CONTACT SIGNALEMENT_EXPIRATION)
# Réponses secrètes : jamais affichées, et le fichier de réponses qui en contient doit être protégé (chmod 600).
REPONSES_SECRETES=(SMTP_MOT_DE_PASSE ANNUAIRE_MOT_DE_PASSE)
declare -A REP=()
# Réglages gardés par deploy/desinstaller.sh (fichier $RESCO_REGLAGES_GARDES, sans aucun secret) : proposés entre
# crochets à la place des valeurs par défaut. SUPPLEMENTS : réglages « RESCO_…=valeur » à recopier dans resco.env.
declare -A GARDES=()
FILTRE_GARDE=""
SUPPLEMENTS=()
GARDES_LUS=0
INTERACTIF=0
# Coordonnées publiées sur le site du conservatoire (page « Nous contacter ») : proposées aux questions (Entrée les
# garde) et écrites dans le modèle du fichier de réponses.
CONTACT_TELEPHONE_PUBLIE="04 70 02 27 49"
CONTACT_EMAIL_PUBLIE="conservatoire-accueil@agglo-montlucon.fr"
RESULTATS_OK=0
RESULTATS_KO=0
RESULTATS_REMARQUES=0
# Script à relancer après un échec (bilan) : l'assistant, ou le réglage séparé qui vient d'être lancé (deploy/regler-*.sh).
SCRIPT_A_RELANCER="./deploy/assistant.sh"
# Partie à refaire seule (option --partie, utilisée par deploy/regler-*.sh) : vide = installation complète.
PARTIE=""
# 1 quand « aucun » a été tapé à la question du signalement alors qu'une adresse était publiée : security.txt est retiré.
SIGNALEMENT_RETIRER=0

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

modele_reponses() {
    sed -e "s|^CONTACT_TELEPHONE=\$|CONTACT_TELEPHONE=$CONTACT_TELEPHONE_PUBLIE|" \
        -e "s|^CONTACT_EMAIL=\$|CONTACT_EMAIL=$CONTACT_EMAIL_PUBLIE|" <<'EOF'
# Réponses pour deploy/assistant.sh (Rendevo). Une ligne CLE=valeur ; les lignes en # sont ignorées.
# Une clé laissée vide = « non » ou « rien ». Protégez ce fichier (chmod 600) et SUPPRIMEZ-LE après
# l'installation : il contient des mots de passe (relais d'envoi, annuaire).

# Nom de domaine public du site (obligatoire).
DOMAINE=reservation.exemple.fr
# Seulement si DOMAINE est l'adresse IP du serveur : oui = essai interne, NON ouvert au public (les familles ne
# pourront ni réserver depuis chez elles ni ouvrir les liens reçus par e-mail). Plus tard, pour ouvrir au public :
# deploy/assistant.sh --changer-domaine.
ESSAI_INTERNE=

# Seulement si la DSI place son propre frontal (reverse proxy) devant ce serveur : son adresse IP précise
# (plusieurs : séparées par des virgules ; jamais un réseau). Vide = ce serveur reçoit lui-même le trafic Internet
# (cas courant).
FRONTAL=

# Réseau(x) d'où la DSI administre le serveur en SSH (bastion, VPN), par exemple 192.0.2.0/24.
RESEAU_ADMIN=
# Pare-feu : oui = l'assistant n'ouvre que SSH (depuis RESEAU_ADMIN), 80 et 443 ; non = la DSI s'en charge.
PARE_FEU=oui
# Réseau(x) de la supervision de la DSI, autorisé(s) à lire /sante. Vide = personne (hors serveur lui-même).
RESEAU_SUPERVISION=
# Un réseau plus large qu'un /16 (IPv4) ou qu'un /32 (IPv6) dans RESEAU_ADMIN ou RESEAU_SUPERVISION, et à plus forte
# raison Internet entier (0.0.0.0/0, ::/0), est refusé : SSH ou /sante seraient ouverts à beaucoup trop de monde.
# oui = ce choix est voulu et confirmé par la DSI. Vide = refusé.
RESEAUX_LARGES=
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
# Adresse e-mail prévenue des pannes (site, envoi des e-mails, sauvegarde…) et des alertes de sécurité, en plus des
# administrateurs du site ; plusieurs : séparées par des virgules. Vide = rien de changé ; aucun = pas d'adresse (supervision.md, §4.2).
ALERTES_EMAIL=

# Connexion des agents avec le mot de passe de l'annuaire de la collectivité (LDAP / Active Directory), FACULTATIVE
# (docs/exploitation/annuaire-ldap.md). oui = la régler maintenant : seulement si la DSI a fourni TOUS les éléments
# ci-dessous (§3.2) et ouvert le passage vers son contrôleur. non = ne rien changer (un réglage déjà en place est
# gardé) ; on peut la régler plus tard en relançant l'assistant. Avec oui, une ligne laissée vide garde la valeur
# déjà enregistrée sur le serveur (relance), sauf ANNUAIRE_GROUPE.
ANNUAIRE=non
# Adresse du contrôleur, par son NOM (celui que porte son certificat), jamais par une adresse IP :
# ldaps://dc1.ville.fr:636 (recommandé) ou ldap://dc1.ville.fr:389. Un nom seul vaut ldaps://nom:636.
ANNUAIRE_ADRESSE=
# Avec une adresse ldap:// seulement : oui = connexion SANS chiffrement, sur décision de la DSI (le contrôleur n'a pas
# de certificat valable) ; les mots de passe des agents circulent alors en clair sur le réseau, et ANNUAIRE_AUTORITE
# n'est pas demandé. non (recommandé) = chiffrement par StartTLS, vérifié avec l'autorité de la DSI.
ANNUAIRE_SANS_CHIFFREMENT=non
# Adresse IPv4 fixe de ce contrôleur, inscrite dans /etc/hosts (recommandé). Vide = le DNS sera utilisé.
ANNUAIRE_IP=
# Fichier de l'autorité de certification de la DSI (racine ET intermédiaires) : .pem, .cer ou .p7b. Il est copié,
# au format PEM, dans /etc/resco/ldap-ca.pem.
ANNUAIRE_AUTORITE=
# Compte de service en lecture seule (DN ou UPN), jamais le compte d'une personne, et son mot de passe
# (lettres, chiffres et symboles comme $ # ! @ % - _ ; seuls " ' \ sont refusés).
ANNUAIRE_COMPTE=
ANNUAIRE_MOT_DE_PASSE=
# Unité d'organisation des agents (pas la racine du domaine), par exemple OU=Agents,DC=ville,DC=local.
ANNUAIRE_BASE=
# Groupe d'admission (recommandé) : nom complet du groupe des agents autorisés, par exemple
# CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local. Il doit déjà contenir au moins un membre (le compte de test de la
# DSI). Vide = pas de groupe.
ANNUAIRE_GROUPE=
# Filtre de recherche des agents. Vide = filtre Active Directory construit avec le groupe (comptes de personnes
# actifs, membres du groupe) ; à la relance sans groupe, le filtre déjà enregistré. À remplir seulement pour un autre
# annuaire (OpenLDAP…), sur indication de la DSI.
ANNUAIRE_FILTRE=
# Attribut qui porte l'adresse e-mail des agents : mail, ou userPrincipalName si c'est l'adresse e-mail.
ANNUAIRE_ATTRIBUT=mail
# Verrouillage des comptes dans l'annuaire, fourni par la DSI : seuil = nombre de mots de passe faux avant blocage
# (0 = jamais bloqué ; 1 et 2 refusés) ; fenêtre = minutes avant la remise à zéro du compteur d'échecs.
ANNUAIRE_SEUIL=
ANNUAIRE_FENETRE=

# Premier administrateur. Son mot de passe sera demandé à l'écran à la fin (jamais écrit dans ce fichier).
ADMIN_EMAIL=
ADMIN_NOM=

# Coordonnées du conservatoire, affichées aux familles qui ne peuvent pas réserver en ligne : celles publiées sur
# le site du conservatoire. Vide = valeur déjà enregistrée gardée (Administration → Réglages, « Établissement et
# contact »).
CONTACT_TELEPHONE=
CONTACT_EMAIL=

# Signalement des failles de sécurité, publié à https://DOMAINE/.well-known/security.txt (RFC 9116 ; SECURITY.md) :
# adresse e-mail suivie par la DSI ou le RSSI (ou adresse https:// d'un formulaire de la collectivité), et date jusqu'à
# laquelle elle est valable (AAAA-MM-JJ, à moins d'un an : à repousser chaque année avec deploy/regler-ouverture.sh).
# Aucune valeur n'est proposée : à décider par la collectivité. Vide = rien de changé (rien de publié tant qu'aucune
# adresse n'a été donnée).
SIGNALEMENT_CONTACT=
SIGNALEMENT_EXPIRATION=

# Facultatif : réglages supplémentaires de /etc/resco/resco.env, une ligne RESCO_…=valeur (configuration.md), sans
# mot de passe ni clé. Ils y sont recopiés après l'installation, sauf ceux qui y sont déjà.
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
        if ! cle_connue "$cle" && reglage_a_reprendre "$cle"; then
            SUPPLEMENTS+=("$cle=$valeur")
            continue
        fi
        cle_connue "$cle" || die "$fichier, ligne $n : clé inconnue « $cle » (liste des clés : $0 --modele)."
        REP[$cle]="$valeur"
    done <"$fichier"
    if contient_un_secret; then
        droits="$(stat -c '%a' "$fichier")"
        if (((8#$droits & 8#077) != 0)); then
            die "$fichier contient un mot de passe mais d'autres comptes peuvent le lire : chmod 600 $fichier, puis relancez."
        fi
    fi
}

# lire_reglages_gardes [FICHIER] : réglages gardés par deploy/desinstaller.sh, s'il y en a (réinstallation, questions
# posées à l'écran). Les mots de passe n'y sont jamais : ils sont redemandés. Une ligne inattendue est ignorée.
# Avec FICHIER (réglages de l'installation en place, voir proposer_reglages_en_place) : lus de la même façon, sauf
# ceux de l'annuaire, que demander_annuaire propose déjà ; le fichier gardé n'est alors pas marqué comme repris.
lire_reglages_gardes() {
    local fichier="${1:-$RESCO_REGLAGES_GARDES}" en_place="${1:+1}" ligne cle valeur
    [[ -f "$fichier" && -r "$fichier" ]] || return 0
    while IFS= read -r ligne || [[ -n "$ligne" ]]; do
        ligne="$(trim "${ligne%$'\r'}")"
        if [[ -z "$ligne" || "$ligne" == \#* || "$ligne" != *=* ]]; then continue; fi
        cle="$(trim "${ligne%%=*}")"
        valeur="$(trim "${ligne#*=}")"
        if [[ " ${REPONSES_SECRETES[*]} " == *" $cle "* ]]; then
            continue
        elif [[ "$cle" == ADMIN_EMAIL || "$cle" == ADMIN_NOM ]]; then
            # Jamais pré-remplis (adresse et nom d'une personne), même dans un fichier d'une version précédente.
            continue
        elif [[ -n "$en_place" && "$cle" == ANNUAIRE* ]]; then
            continue
        elif [[ "$cle" == "ANNUAIRE_FILTRE" ]]; then
            # Proposé seulement sans groupe d'admission (demander_annuaire) : un groupe tapé donne un autre filtre.
            FILTRE_GARDE="$valeur"
        elif cle_connue "$cle"; then
            GARDES[$cle]="$valeur"
        elif reglage_a_reprendre "$cle"; then
            SUPPLEMENTS+=("$cle=$valeur")
        fi
    done <"$fichier"
    if [[ -n "$en_place" ]]; then
        log_info "Rendevo est déjà installé : ses réglages sont proposés entre crochets, Entrée pour garder chacun. Mots de passe : Entrée pour garder ceux déjà enregistrés."
        return 0
    fi
    GARDES_LUS=1
    log_info "Réglages gardés à la désinstallation ($fichier) : ils sont proposés entre crochets, Entrée pour garder chacun. Seuls les mots de passe sont à retaper."
}

# proposer_reglages_en_place : relance sur un serveur où Rendevo est installé, sans réglages gardés : les réglages en
# place (relais d'envoi, expéditeur, réseaux, certificat, administrateur…) sont lus par deploy/desinstaller.sh
# --reglages-seulement, qui NE SUPPRIME RIEN (entrée fermée : aucune question ne peut lui être répondue), puis
# proposés entre crochets, comme après une désinstallation. Échec de lecture : questions sans proposition, comme avant.
proposer_reglages_en_place() {
    local tmp
    [[ "$GARDES_LUS" == "0" && -r "$RESCO_ENV_FILE" && -r "$DEPLOY_DIR/desinstaller.sh" ]] || return 0
    tmp="$(mktemp)"
    if bash "$DEPLOY_DIR/desinstaller.sh" --reglages-seulement "$tmp" </dev/null >/dev/null 2>&1; then
        lire_reglages_gardes "$tmp"
    fi
    rm -f -- "$tmp"
}

# mdp_smtp_gardable : 0 si un mot de passe du relais est déjà enregistré pour le même identifiant (Entrée le garde).
mdp_smtp_gardable() {
    [[ -n "$(valeur_reglage RESCO_SMTP_PASSWORD)" && -n "${REP[SMTP_UTILISATEUR]:-}" &&
        "${REP[SMTP_UTILISATEUR]}" == "$(valeur_reglage RESCO_SMTP_USER)" ]]
}

# contient_un_secret : 0 si l'une des réponses secrètes (mots de passe) est renseignée.
contient_un_secret() {
    local cle
    for cle in "${REPONSES_SECRETES[@]}"; do
        if [[ -n "${REP[$cle]:-}" ]]; then return 0; fi
    done
    return 1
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
# Nom d'une personne : au moins un caractère visible (pas seulement des espaces), sur une ligne.
valide_nom() { [[ "$1" == *[![:space:]]* && "$1" != *[$'\n\r\t']* ]]; }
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

# reseaux_larges "a,b" : les réseaux plus larges qu'un /16 en IPv4 ou qu'un /32 en IPv6 (Internet entier compris :
# 0.0.0.0/0, ::/0), écrits « a, b » ; rien s'il n'y en a pas (SRV-14). Liste déjà contrôlée par reseaux_valides.
reseaux_larges() {
    python3 -I - "$1" <<'PY'
import ipaddress, sys
nets = [ipaddress.ip_network(x.strip(), strict=False) for x in sys.argv[1].split(",") if x.strip()]
print(", ".join(str(n) for n in nets if n.prefixlen < (16 if n.version == 4 else 32)))
PY
}

# confirmer_reseaux_larges CLE QUESTION : RESEAU_ADMIN ou RESEAU_SUPERVISION qui contient un réseau très large
# (reseaux_larges) : SSH ou /sante seraient ouverts à beaucoup trop de monde, jusqu'à Internet entier (SRV-14). Refusé
# sauf confirmation explicite : à l'écran, question oui/non (non = la question CLE est reposée) ; sans terminal, ligne
# RESEAUX_LARGES=oui du fichier de réponses.
confirmer_reseaux_larges() {
    local cle="$1" question="$2" larges
    while true; do
        larges="$(reseaux_larges "${REP[$cle]:-}")"
        if [[ -z "$larges" ]]; then return 0; fi
        if [[ "$INTERACTIF" != "1" ]]; then
            [[ "${REP[RESEAUX_LARGES]:-}" == "oui" ]] ||
                die "$cle=${REP[$cle]} contient un réseau très large ($larges) : plus large qu'un /16 (IPv4) ou qu'un /32 (IPv6), jusqu'à Internet entier pour 0.0.0.0/0 ou ::/0. Indiquez le réseau exact de la DSI, ou, si ce choix est voulu, ajoutez la ligne RESEAUX_LARGES=oui au fichier de réponses."
            log_warn "$cle : réseau très large gardé ($larges), confirmé par RESEAUX_LARGES=oui."
            return 0
        fi
        log_warn "$cle : « ${REP[$cle]} » contient un réseau très large ($larges), plus large qu'un /16 (IPv4) ou qu'un /32 (IPv6) ; 0.0.0.0/0 et ::/0 désignent Internet entier."
        unset "REP[RESEAUX_LARGES]"
        demander RESEAUX_LARGES "Garder ce réseau très large ? oui (choix voulu, confirmé par la DSI) ou non (le corriger)" "non" valide_oui_non
        if [[ "${REP[RESEAUX_LARGES]}" == "oui" ]]; then return 0; fi
        unset "REP[$cle]"
        demander "$cle" "$question" "" v_reseaux
    done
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
    local cle="$1" question="$2" defaut="$3" validateur="$4" secret="${5:-}" reponse invite affichee
    if [[ -n "${GARDES[$cle]:-}" ]]; then defaut="${GARDES[$cle]}"; fi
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
                # « aucun » efface une valeur proposée entre crochets, pour une question où le vide est permis
                # (par exemple : plus de relais de la DSI devant le serveur).
                if [[ "${reponse,,}" == "aucun" ]] && "$validateur" ""; then REP[$cle]=""; fi
            else
                REP[$cle]="$defaut"
            fi
        fi
        if "$validateur" "${REP[$cle]}"; then return 0; fi
        # Une réponse secrète (mot de passe) n'est JAMAIS recopiée : ce message va aussi dans le journal de
        # l'assistant, que l'on joint aux demandes d'aide.
        if [[ -n "$secret" ]]; then affichee="(non affichée)"; else affichee="« ${REP[$cle]} »"; fi
        if [[ "$INTERACTIF" != "1" ]]; then
            die "Réponse invalide pour $cle : $affichee ($question).$(aide_reponse "$cle")"
        fi
        log_warn "Réponse invalide : $affichee.$(aide_reponse "$cle") Recommencez."
        unset "REP[$cle]"
    done
}

# aide_reponse CLE : ce qu'il faut savoir pour réussir une réponse refusée (vide si rien de particulier).
aide_reponse() {
    case "$1" in
        SMTP_UTILISATEUR | SMTP_MOT_DE_PASSE)
            printf ' Une valeur qui contient à la fois une apostrophe et un guillemet ou une barre oblique inverse ne peut pas être enregistrée : demandez-en une autre à la DSI, ou renseignez-la à la main (configuration.md).' ;;
        DOMAINE) printf ' Exemple : reservation.ville.fr (sans https:// ni barre oblique).' ;;
        FRONTAL)
            printf '%s' " La ou les adresses IP PRÉCISES du relais de la DSI, séparées par des virgules (par exemple 192.0.2.10), jamais un réseau (192.0.2.0/24, 0.0.0.0/0) : ce serveur croit l'adresse du visiteur qu'elles annoncent." ;;
        ANNUAIRE_ADRESSE)
            printf '%s' " Exemple : ldaps://dc1.ville.fr:636. Le NOM du contrôleur, celui que porte son certificat, jamais son adresse IP (elle va dans la question suivante, pour /etc/hosts)." ;;
        ANNUAIRE_SANS_CHIFFREMENT) printf '%s' " Répondez oui ou non." ;;
        ANNUAIRE_IP) printf '%s' " Une adresse IPv4, par exemple 192.0.2.10 (l'annuaire se joint en IPv4 seulement)." ;;
        ANNUAIRE_AUTORITE)
            printf '%s' " Chemin complet d'un fichier lisible (PEM, .cer ou .p7b) qui contient la racine ET les intermédiaires de l'autorité de la DSI (annuaire-ldap.md, §8, étape 2)." ;;
        ANNUAIRE_COMPTE) printf '%s' " Par exemple CN=svc-resco,OU=Comptes de service,DC=ville,DC=local (ou svc-resco@ville.local)." ;;
        ANNUAIRE_MOT_DE_PASSE)
            printf '%s' " Les caractères \" ' \\ sont refusés (altérés à la lecture du fichier de configuration), ainsi qu'une espace au début ou à la fin. Les lettres, les chiffres et les symboles comme \$ # ! @ % - _ sont acceptés." ;;
        ANNUAIRE_BASE) printf '%s' " Par exemple OU=Agents,DC=ville,DC=local." ;;
        ANNUAIRE_GROUPE) printf '%s' " Le nom COMPLET du groupe, par exemple CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local (Entrée = pas de groupe)." ;;
        ANNUAIRE_FILTRE)
            printf '%s' " Un seul filtre entre parenthèses, parenthèses équilibrées, sans espace autour ; une parenthèse dans un nom de groupe s'écrit \\28 ou \\29." ;;
        ANNUAIRE_ATTRIBUT) printf '%s' " mail, ou userPrincipalName si c'est l'adresse e-mail des agents." ;;
        ANNUAIRE_SEUIL)
            printf '%s' " Un nombre entier, fourni par la DSI (0 si l'annuaire ne bloque jamais les comptes). 1 et 2 sont refusés : trop bas pour laisser une marge aux autres appareils de l'agent ; demandez à la DSI d'en appliquer au moins 3 (5 de préférence)." ;;
        ANNUAIRE_FENETRE) printf '%s' " Un nombre entier de minutes, au moins 1, fourni par la DSI." ;;
        ALERTES_EMAIL) printf '%s' " Exemple : exploitation@ville.fr, ou plusieurs adresses séparées par des virgules ; « aucun » = pas d'adresse." ;;
        SIGNALEMENT_CONTACT)
            printf '%s' " Une adresse e-mail (par exemple celle du RSSI), ou une adresse https:// complète ; « aucun » = rien de publié (une adresse déjà publiée est retirée)." ;;
        SIGNALEMENT_EXPIRATION)
            printf '%s' " Une date au format AAAA-MM-JJ, après aujourd'hui et à moins d'un an (par exemple $(date -d '+6 months' '+%Y-%m-%d'))." ;;
        *) ;;
    esac
}

v_domaine() { valide_domaine "$1"; }
v_frontal() { vide_ou adresses_precises "$1"; }
v_reseaux() { vide_ou reseaux_valides "$1"; }
v_ntp() { vide_ou valide_ntp "$1"; }
v_email_facultatif() { vide_ou valide_email "$1"; }
# Téléphone du conservatoire : mêmes règles que la page des réglages (au moins un chiffre).
valide_telephone() { [[ "$1" =~ ^[0-9+().[:space:]-]{6,40}$ && "$1" =~ [0-9] ]]; }
v_telephone_facultatif() { vide_ou valide_telephone "$1"; }
v_alertes() { [[ -z "$1" || "${1,,}" == "aucun" ]] || adresses_alertes "$1" >/dev/null; }
v_hote_facultatif() { vide_ou valide_hote "$1"; }
# valide_signalement : adresse e-mail, ou adresse https:// (formulaire de signalement de la collectivité).
valide_signalement() {
    valide_email "$1" || [[ "$1" =~ ^https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^[:space:]\"\'\<\>]*)?$ ]]
}
v_signalement() { vide_ou valide_signalement "$1"; }
# valide_expiration AAAA-MM-JJ : une vraie date, après aujourd'hui et à moins d'un an (RFC 9116, §2.5.5 : une adresse
# de signalement ne doit pas rester publiée sans que personne ne l'ait revue).
valide_expiration() {
    local jour
    [[ "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || return 1
    jour="$(date -d "$1" '+%Y-%m-%d' 2>/dev/null)" || return 1
    [[ "$jour" == "$1" && "$1" > "$(date '+%Y-%m-%d')" && "$1" < "$(date -d '+1 year' '+%Y-%m-%d')" ]]
}
# Identifiant et mot de passe du relais : tout est permis, sauf ce qui ne pourrait pas être relu à l'identique (valeur_env).
v_ecrivable() { valeur_env "$1" >/dev/null; }
v_expediteur() { valide_expediteur "$1" && valeur_env "$1" >/dev/null; }

# --- Connexion par l'annuaire (LDAP / Active Directory) : contrôle des réponses ------------------------------------
# Mêmes règles que l'application (accounts/directory.py, config_problems) : une réponse acceptée ici ne ferme pas la
# fonction ensuite (avertissement resco.W101). Référence : docs/exploitation/annuaire-ldap.md, §5.1.

# uri_annuaire VALEUR : l'adresse du contrôleur écrite « ldaps://nom:port » ou « ldap://nom:port » (nom en minuscules ;
# un nom seul vaut ldaps://nom:636), ou retour 1 : un NOM DNS, jamais une adresse IP (le certificat porte ce nom).
uri_annuaire() {
    python3 -I - "$1" <<'PY'
import re, sys
value = sys.argv[1].strip()
if "://" not in value:
    value = "ldaps://" + value
match = re.fullmatch(r"(ldaps?)://([^:/?#@\s\[\]]+)(?::([0-9]{1,5}))?/?", value, re.IGNORECASE)
if not match:
    sys.exit(1)
scheme, host, port = match.group(1).lower(), match.group(2).lower(), match.group(3)
port = int(port) if port else (636 if scheme == "ldaps" else 389)
labels = host.split(".")
if not 1 <= port <= 65535 or len(host) > 253 or all(label.isdigit() for label in labels):
    sys.exit(1)
if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
    sys.exit(1)
print(f"{scheme}://{host}:{port}")
PY
}

# nom_controleur URI : le nom du contrôleur dans une adresse écrite par uri_annuaire.
nom_controleur() {
    local nom="${1#*://}"
    printf '%s' "${nom%:*}"
}

valide_ipv4() {
    python3 -I - "$1" <<'PY'
import ipaddress, sys
try:
    ipaddress.IPv4Address(sys.argv[1])
except ValueError:
    sys.exit(1)
PY
}

# autorite_en_pem FICHIER : les certificats du fichier de l'autorité, au format PEM (seuls les blocs CERTIFICATE sont
# gardés). Accepte le PEM, un certificat DER (.cer) et une chaîne PKCS#7 (.p7b, DER ou PEM).
autorite_en_pem() {
    local fichier="$1"
    [[ -f "$fichier" && -r "$fichier" ]] || return 1
    if grep -q -- '-----BEGIN CERTIFICATE-----' "$fichier"; then
        tr -d '\r' <"$fichier" | sed -n '/^-----BEGIN CERTIFICATE-----$/,/^-----END CERTIFICATE-----$/p'
    elif grep -q -- '-----BEGIN PKCS7-----' "$fichier"; then
        openssl pkcs7 -in "$fichier" -print_certs 2>/dev/null |
            sed -n '/^-----BEGIN CERTIFICATE-----$/,/^-----END CERTIFICATE-----$/p'
    elif openssl x509 -inform der -in "$fichier" -noout 2>/dev/null; then
        openssl x509 -inform der -in "$fichier" 2>/dev/null
    else
        openssl pkcs7 -inform der -in "$fichier" -print_certs 2>/dev/null |
            sed -n '/^-----BEGIN CERTIFICATE-----$/,/^-----END CERTIFICATE-----$/p'
    fi
}

# valide_autorite FICHIER : le fichier se lit comme le lit l'application (au moins un certificat, aucun abîmé), et ne
# dépasse pas la taille d'un fichier d'autorité (1 Mo).
valide_autorite() {
    [[ -f "$1" && -r "$1" ]] && (($(stat -c '%s' "$1") <= 1000000)) || return 1
    autorite_en_pem "$1" | python3 -I -c '
import ssl, sys
data = sys.stdin.read()
if "-----BEGIN CERTIFICATE-----" not in data:
    sys.exit(1)
try:
    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=data)
except (ssl.SSLError, ValueError):
    sys.exit(1)
'
}

# sans_controle VALEUR : au moins un caractère visible, et aucun caractère de contrôle (retour à la ligne, tabulation…).
sans_controle() { [[ "$1" == *[![:space:]]* && "$1" != *[[:cntrl:]]* ]]; }

# Compte de service : DN ou UPN ; base : un DN (contient « = »). Les deux doivent pouvoir être relus à l'identique.
valide_compte_annuaire() { sans_controle "$1" && valeur_env "$1" >/dev/null; }
valide_base_annuaire() { valide_compte_annuaire "$1" && [[ "$1" == *=* ]]; }

# Mot de passe du compte de service : caractères que la lecture du fichier d'environnement n'altère pas. « $ » et « # »
# sont acceptés (version 0.7.0-rc8) : systemd et load_env_file les lisent tels quels, sans rien remplacer ; seuls « " »,
# « ' » et « \ » restent refusés. Vide accepté seulement si un mot de passe est déjà enregistré (relance : il est gardé).
valide_mdp_annuaire() {
    if [[ -z "$1" ]]; then [[ -n "$(valeur_reglage RESCO_LDAP_BIND_PASSWORD)" ]]; return; fi
    sans_controle "$1" && [[ "$1" != *[\"\'\\]* && "$1" == "$(trim "$1")" ]]
}

# Groupe d'admission : vide (pas de groupe), ou le nom complet du groupe (« CN=…,… »).
valide_groupe_annuaire() {
    [[ -z "$1" ]] || { sans_controle "$1" && [[ "${1,,}" == cn=*,* ]]; }
}

# filtre_annuaire GROUPE : le filtre Active Directory des agents : comptes de personnes, actifs (un compte désactivé
# devient « introuvable »), membres du groupe d'admission, groupes imbriqués compris. Dans le nom du groupe, les
# caractères \ ( ) * s'écrivent avec les codes des filtres LDAP (\5c \28 \29 \2a).
filtre_annuaire() {
    local filtre='(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))' groupe
    if [[ -n "$1" ]]; then
        groupe="$(printf '%s' "$1" | sed -e 's/\\/\\5c/g' -e 's/(/\\28/g' -e 's/)/\\29/g' -e 's/\*/\\2a/g')"
        filtre+="(memberOf:1.2.840.113556.1.4.1941:=$groupe)"
    fi
    printf '%s)' "$filtre"
}

# valide_filtre_annuaire FILTRE : un seul filtre entre parenthèses, parenthèses équilibrées, sans espace autour, et
# relu à l'identique dans resco.env.
valide_filtre_annuaire() {
    local filtre="$1" i c profondeur=0
    sans_controle "$filtre" && [[ "$filtre" == \(*\) ]] && valeur_env "$filtre" >/dev/null || return 1
    for ((i = 0; i < ${#filtre}; i++)); do
        c="${filtre:i:1}"
        if [[ "$c" == "(" ]]; then
            profondeur=$((profondeur + 1))
        elif [[ "$c" == ")" ]]; then
            profondeur=$((profondeur - 1))
            if ((profondeur < 0 || (profondeur == 0 && i != ${#filtre} - 1))); then return 1; fi
        fi
    done
    ((profondeur == 0))
}

# attribut_annuaire VALEUR : mail ou userPrincipalName, écrit comme l'application l'attend ; retour 1 sinon.
attribut_annuaire() {
    case "${1,,}" in
        mail) printf 'mail' ;;
        userprincipalname) printf 'userPrincipalName' ;;
        *) return 1 ;;
    esac
}

# Seuil de verrouillage de l'annuaire : un entier ; 0 = jamais bloqué ; 1 et 2 refusés (pas de marge pour les autres
# appareils de l'agent). Fenêtre : un entier de minutes, au moins 1.
valide_seuil() { [[ "$1" =~ ^[0-9]{1,5}$ ]] && ((10#$1 != 1 && 10#$1 != 2)); }
valide_fenetre() { [[ "$1" =~ ^[0-9]{1,5}$ ]] && ((10#$1 >= 1)); }

v_adresse_annuaire() { uri_annuaire "$1" >/dev/null; }
v_ipv4_facultative() { vide_ou valide_ipv4 "$1"; }
v_attribut_annuaire() { attribut_annuaire "$1" >/dev/null; }

# domaine_configure : le nom du site déjà enregistré dans resco.env (RESCO_SITE_URL), ou rien (première installation).
domaine_configure() {
    local url
    [[ -r "$RESCO_ENV_FILE" ]] || return 0
    url="$(unset RESCO_SITE_URL; load_env_file "$RESCO_ENV_FILE" >/dev/null 2>&1; printf '%s' "${RESCO_SITE_URL:-}")"
    url="${url#*://}"
    url="${url%%/*}"
    printf '%s' "${url%%:*}"
}

# avertir_essai_interne : ce que veut dire un site installé sur une adresse IP (affiché avant la confirmation).
avertir_essai_interne() {
    cat >&2 <<EOF

« ${REP[DOMAINE]} » est une ADRESSE IP, pas un nom de domaine. Le site sera un ESSAI INTERNE :
  - il ne sera joignable que depuis le réseau du bâtiment, avec un avertissement de sécurité du navigateur
    (certificat provisoire) ;
  - les familles ne pourront PAS réserver depuis chez elles, ni ouvrir le lien reçu par e-mail.
Pour ouvrir le service au public, il faudra un nom de domaine (à demander au service informatique ou à la DSI),
puis cette commande, qui change le nom sans rien perdre :  ./deploy/assistant.sh --changer-domaine

EOF
}

# demander_domaine : le nom du site ; une adresse IP n'est acceptée qu'avec la confirmation « essai interne ».
demander_domaine() {
    local defaut
    defaut="$(domaine_configure)"
    while true; do
        demander DOMAINE "Nom de domaine public du site (par exemple reservation.ville.fr ; adresse IP du serveur = essai interne)" "$defaut" v_domaine
        if ! est_adresse_ip "${REP[DOMAINE]}"; then
            REP[ESSAI_INTERNE]="non"
            return 0
        fi
        if [[ "$INTERACTIF" != "1" ]]; then
            [[ "${REP[ESSAI_INTERNE]:-}" == "oui" ]] ||
                die "DOMAINE=${REP[DOMAINE]} est une adresse IP : le site ne serait pas joignable par les familles. Indiquez le nom de domaine du site, ou, pour un essai interne non ouvert au public, ajoutez la ligne ESSAI_INTERNE=oui au fichier de réponses."
            return 0
        fi
        avertir_essai_interne
        unset "REP[ESSAI_INTERNE]"
        demander ESSAI_INTERNE "Installer cet essai interne, non ouvert au public ? oui (essai) ou non (taper un nom de domaine)" "" valide_oui_non
        if [[ "${REP[ESSAI_INTERNE]}" == "oui" ]]; then return 0; fi
        unset "REP[DOMAINE]" "REP[ESSAI_INTERNE]"
    done
}

demander_certificat() {
    demander CERTIFICAT "Certificat HTTPS : dsi, letsencrypt ou temporaire" "temporaire" valide_certificat
    if [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then
        demander CERTIFICAT_FULLCHAIN "Chemin du certificat fourni (fullchain.pem : certificat + chaîne)" "" valide_fichier
        demander CERTIFICAT_CLE "Chemin de la clé privée fournie (privkey.pem)" "" valide_fichier
    elif [[ "${REP[CERTIFICAT]}" == "letsencrypt" ]]; then
        demander LETSENCRYPT_EMAIL "Adresse e-mail pour les avis d'expiration du certificat" "" valide_email
    fi
}

poser_les_questions() {
    demander_domaine
    demander FRONTAL "Adresse IP du frontal de la DSI, s'il y en a un devant ce serveur (Entrée = aucun)" "" v_frontal
    if [[ "$PREPARATION" == "1" ]]; then
        demander RESEAU_ADMIN "Réseau d'administration SSH de la DSI, par exemple 192.0.2.0/24 (Entrée = aucun)" "" v_reseaux
        confirmer_reseaux_larges RESEAU_ADMIN "Réseau d'administration SSH de la DSI, par exemple 192.0.2.0/24 (Entrée = aucun)"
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
    confirmer_reseaux_larges RESEAU_SUPERVISION "Réseau de la supervision autorisé à lire /sante (Entrée = aucun)"
    if [[ -z "${REP[FRONTAL]}" ]]; then
        demander_certificat
    else
        REP[CERTIFICAT]=frontal
    fi
    demander SMTP_HOTE "Relais d'envoi des e-mails (SMTP) de la DSI (Entrée = plus tard)" "" v_hote_facultatif
    if [[ -n "${REP[SMTP_HOTE]}" ]]; then
        demander SMTP_PORT "Port du relais (587 ou 465)" "587" valide_port
        demander SMTP_UTILISATEUR "Identifiant sur le relais (Entrée = aucun)" "" v_ecrivable
        if [[ -n "${REP[SMTP_UTILISATEUR]}" ]] && mdp_smtp_gardable; then
            demander SMTP_MOT_DE_PASSE "Mot de passe sur le relais (ne s'affiche pas ; Entrée = garder celui déjà enregistré)" \
                "" v_ecrivable secret
        elif [[ -n "${REP[SMTP_UTILISATEUR]}" ]]; then
            demander SMTP_MOT_DE_PASSE "Mot de passe sur le relais (ne s'affiche pas)" "" v_ecrivable secret
        fi
        demander MAIL_EXPEDITEUR "Expéditeur des e-mails" \
            "Conservatoire de Montluçon <ne-pas-repondre@${REP[DOMAINE]}>" v_expediteur
        demander EMAIL_TEST "Votre adresse, pour recevoir un e-mail d'essai (Entrée = pas d'essai)" "" v_email_facultatif
    fi
    demander_adresse_alertes
    demander_annuaire
    demander ADMIN_EMAIL "Adresse e-mail du premier administrateur (Entrée = plus tard)" "" v_email_facultatif
    if [[ -n "${REP[ADMIN_EMAIL]}" ]]; then
        demander ADMIN_NOM "Nom complet de l'administrateur (par exemple Camille Durand)" "" valide_nom
    fi
    demander_contact
    demander_signalement
}

# demander_adresse_alertes : une seule adresse (ou liste) pour les pannes et la sécurité. La valeur déjà réglée, ou gardée
# à la désinstallation (SUPPLEMENTS), est proposée ; sinon ALERTES_EMAIL_PROPOSEE, à l'écran seulement. Deux listes
# différentes, réglées à la main : gardées telles quelles, sans question.
demander_adresse_alertes() {
    local pannes securite supplement proposee=""
    pannes="$(valeur_reglage RESCO_OPS_ALERT_EMAILS)"
    securite="$(valeur_reglage RESCO_SECURITY_ALERT_EMAILS)"
    if [[ -z "$pannes$securite" ]]; then
        for supplement in "${SUPPLEMENTS[@]}"; do
            case "$supplement" in
                RESCO_OPS_ALERT_EMAILS=*) pannes="${supplement#*=}" ;;
                RESCO_SECURITY_ALERT_EMAILS=*) securite="${supplement#*=}" ;;
            esac
        done
    fi
    if [[ "$INTERACTIF" == "1" ]]; then
        if [[ -n "$pannes" && -n "$securite" && "$pannes" != "$securite" ]]; then
            log_info "Adresses des alertes déjà réglées séparément (pannes : $pannes ; sécurité : $securite) : gardées."
            return 0
        fi
        proposee="${pannes:-$securite}"
        # Rendevo déjà installé et réglages vides : « aucun » a été répondu, Entrée le garde.
        if [[ -z "$proposee" ]] && { [[ ! -e "$RESCO_PREFIX/current" ]] || alertes_jamais_reglees; }; then
            proposee="$ALERTES_EMAIL_PROPOSEE"
        fi
    fi
    demander ALERTES_EMAIL "$QUESTION_ALERTES" "$proposee" v_alertes
}

# enregistrer_alertes : écrit la réponse, APRÈS les réglages supplémentaires recopiés (la réponse l'emporte). Vide dans
# un fichier de réponses : rien de changé ; vide à l'écran : « aucun » a été tapé.
enregistrer_alertes() {
    [[ -v "REP[ALERTES_EMAIL]" ]] || return 0
    if [[ -z "${REP[ALERTES_EMAIL]}" && "$INTERACTIF" != "1" ]]; then return 0; fi
    if [[ -z "${REP[ALERTES_EMAIL]}" || "${REP[ALERTES_EMAIL],,}" == "aucun" ]]; then
        ecrire_alertes ""
        log_info "Alertes (pannes et sécurité) : administrateurs du site seulement."
    else
        ecrire_alertes "$(adresses_alertes "${REP[ALERTES_EMAIL]}")"
        log_info "Alertes (pannes et sécurité) envoyées à : ${REP[ALERTES_EMAIL]}."
    fi
}

# demander_signalement : adresse publiée pour signaler une faille de sécurité (/.well-known/security.txt) et date
# jusqu'à laquelle elle est valable. Aucune valeur n'est inventée : à la relance, celles déjà publiées sont proposées
# (réglages en place, lus par deploy/desinstaller.sh) ; sinon rien. Sans adresse, rien n'est changé.
demander_signalement() {
    if [[ "$INTERACTIF" == "1" && ! -v "REP[SIGNALEMENT_CONTACT]" ]]; then
        cat >&2 <<'EOF'

Signalement des failles de sécurité (https://<site>/.well-known/security.txt, SECURITY.md) : l'adresse où écrire
quand on découvre une faille dans ce site (adresse e-mail suivie par la DSI ou le RSSI, ou adresse https:// d'un
formulaire), et la date jusqu'à laquelle elle est valable (moins d'un an ; à repousser avec deploy/regler-ouverture.sh).
Entrée sans valeur proposée : rien de publié pour l'instant. « aucun » : retire l'adresse déjà publiée.
EOF
    fi
    demander SIGNALEMENT_CONTACT "Adresse pour signaler une faille de sécurité (e-mail ou https://)" "" v_signalement
    # À l'écran, avec une adresse publiée proposée entre crochets, une réponse vide ne peut venir que de « aucun ».
    if [[ "$INTERACTIF" == "1" && -z "${REP[SIGNALEMENT_CONTACT]}" && -n "${GARDES[SIGNALEMENT_CONTACT]:-}" ]]; then
        SIGNALEMENT_RETIRER=1
    fi
    if [[ -n "${REP[SIGNALEMENT_CONTACT]}" ]]; then
        demander SIGNALEMENT_EXPIRATION "Adresse valable jusqu'au (AAAA-MM-JJ, à moins d'un an)" "" valide_expiration
    fi
}

# enregistrer_signalement : publie les réponses dans security.txt (scripts/lib/nginx.sh). Sans adresse : rien de changé,
# sauf « aucun » tapé à l'écran à la place d'une adresse publiée (SIGNALEMENT_RETIRER) : le fichier est retiré.
enregistrer_signalement() {
    if [[ "$SIGNALEMENT_RETIRER" == "1" ]]; then
        rm -f -- "$RESCO_SECURITY_TXT"
        log_info "Adresse de signalement des failles retirée : /.well-known/security.txt répond 404."
        return 0
    fi
    [[ -n "${REP[SIGNALEMENT_CONTACT]:-}" ]] || return 0
    if security_txt_ecrire "${REP[SIGNALEMENT_CONTACT]}" "${REP[SIGNALEMENT_EXPIRATION]}"; then
        log_info "Signalement des failles publié : https://${REP[DOMAINE]:-<site>}/.well-known/security.txt (valable jusqu'au ${REP[SIGNALEMENT_EXPIRATION]})."
    else
        log_warn "Signalement des failles NON publié ($RESCO_SECURITY_TXT) : relancez ./deploy/regler-ouverture.sh."
    fi
}

# demander_contact : coordonnées du conservatoire affichées aux familles (Réglages, « Établissement et contact »). À
# l'écran, celles publiées sur le site du conservatoire sont proposées (ou celles déjà enregistrées, à la relance) :
# Entrée les garde. Avec un fichier de réponses, une clé absente ne change rien (le modèle écrit les deux).
demander_contact() {
    local telephone="" email=""
    if [[ "$INTERACTIF" == "1" ]]; then
        telephone="$CONTACT_TELEPHONE_PUBLIE"
        email="$CONTACT_EMAIL_PUBLIE"
    fi
    demander CONTACT_TELEPHONE "Téléphone du conservatoire, affiché aux familles" "$telephone" v_telephone_facultatif
    demander CONTACT_EMAIL "E-mail de contact du conservatoire, affiché aux familles" "$email" v_email_facultatif
}

# enregistrer_contact VERSION : écrit les coordonnées répondues dans les Paramètres (commande « contact »). Une réponse
# vide ne retire rien (une valeur saisie dans l'administration est gardée).
enregistrer_contact() {
    local options=()
    if [[ -n "${REP[CONTACT_TELEPHONE]:-}" ]]; then options+=(--telephone "${REP[CONTACT_TELEPHONE]}"); fi
    if [[ -n "${REP[CONTACT_EMAIL]:-}" ]]; then options+=(--email "${REP[CONTACT_EMAIL]}"); fi
    [[ ${#options[@]} -gt 0 ]] || return 0
    if manage_in "$1" contact "${options[@]}" >/dev/null; then
        log_info "Coordonnées du conservatoire enregistrées (affichées aux familles)."
    else
        log_warn "Coordonnées du conservatoire NON enregistrées : à saisir dans Administration → Réglages, « Établissement et contact »."
    fi
}

# vide_vers_defaut CLE… : une réponse laissée vide dans le fichier de réponses prend la valeur par défaut de la question
# (pour l'annuaire : la valeur déjà enregistrée sur le serveur).
vide_vers_defaut() {
    local cle
    for cle in "$@"; do
        if [[ -v "REP[$cle]" && -z "${REP[$cle]}" ]]; then unset "REP[$cle]"; fi
    done
}

# demander_annuaire : connexion des agents par l'annuaire de la collectivité (facultative). « non » ne change rien :
# un réglage déjà en place est gardé (le retirer : annuaire-ldap.md, §16). À la relance, chaque question propose la
# valeur déjà enregistrée ; le mot de passe du compte de service n'est jamais proposé ni affiché (Entrée = le garder).
# demander_chiffrement_annuaire : avec une adresse ldap:// seulement, la connexion sans chiffrement décidée par la DSI
# (RESCO_LDAP_TLS=non). Avec ldaps://, toujours chiffrée.
demander_chiffrement_annuaire() {
    local defaut=non
    if [[ "${REP[ANNUAIRE_ADRESSE]}" == ldaps://* ]]; then
        REP[ANNUAIRE_SANS_CHIFFREMENT]=non
        return 0
    fi
    if [[ "$(valeur_reglage RESCO_LDAP_TLS)" == "non" ]]; then defaut=oui; fi
    if [[ "$INTERACTIF" == "1" && ! -v "REP[ANNUAIRE_SANS_CHIFFREMENT]" ]]; then
        cat >&2 <<'EOF'

Sans chiffrement, le mot de passe de chaque agent qui se connecte circule en clair entre ce serveur et le contrôleur.
Répondez « oui » seulement si la DSI l'a décidé (par exemple, contrôleur sans certificat valable). Sinon « non » :
la connexion sera chiffrée (StartTLS) et vérifiée avec le fichier de l'autorité de la DSI.
EOF
    fi
    demander ANNUAIRE_SANS_CHIFFREMENT "Connexion SANS chiffrement, décidée par la DSI ? oui/non" "$defaut" valide_oui_non
    if [[ "${REP[ANNUAIRE_SANS_CHIFFREMENT]}" == "oui" ]]; then
        log_warn "Connexion par l'annuaire SANS chiffrement : les mots de passe des agents circuleront en clair sur le réseau. À remplacer par ldaps:// dès que le contrôleur aura un certificat valable (annuaire-ldap.md, §5.3)."
    fi
}

demander_annuaire() {
    local actuelle filtre_actuel defaut_filtre
    actuelle="$(valeur_reglage RESCO_LDAP_URI)"
    if [[ "$INTERACTIF" == "1" && ! -v "REP[ANNUAIRE]" ]]; then
        cat >&2 <<'EOF'

Connexion des agents avec le mot de passe de l'annuaire de la collectivité (LDAP / Active Directory), facultative.
Répondez « oui » seulement si la DSI a déjà fourni tous les éléments (docs/exploitation/annuaire-ldap.md, §3.2) et
ouvert le passage vers son contrôleur. Sinon « non » : vous pourrez la régler plus tard en relançant l'assistant.
EOF
    fi
    if [[ -n "$actuelle" ]]; then
        demander ANNUAIRE "Connexion par l'annuaire déjà réglée ($actuelle) : la modifier ? oui/non" "non" valide_oui_non
    else
        demander ANNUAIRE "Régler maintenant la connexion des agents par l'annuaire ? oui/non" "non" valide_oui_non
    fi
    if [[ "${REP[ANNUAIRE]}" != "oui" ]]; then return 0; fi
    vide_vers_defaut ANNUAIRE_ADRESSE ANNUAIRE_SANS_CHIFFREMENT ANNUAIRE_IP ANNUAIRE_AUTORITE ANNUAIRE_COMPTE ANNUAIRE_BASE ANNUAIRE_FILTRE \
        ANNUAIRE_ATTRIBUT ANNUAIRE_SEUIL ANNUAIRE_FENETRE
    demander ANNUAIRE_ADRESSE "Adresse du contrôleur, par son nom, par exemple ldaps://dc1.ville.fr:636" "$actuelle" \
        v_adresse_annuaire
    REP[ANNUAIRE_ADRESSE]="$(uri_annuaire "${REP[ANNUAIRE_ADRESSE]}")"
    demander_chiffrement_annuaire
    demander ANNUAIRE_IP "Adresse IPv4 fixe de ce contrôleur, à inscrire dans /etc/hosts (Entrée = passer par le DNS)" \
        "$(ip_dans_hosts "$(nom_controleur "${REP[ANNUAIRE_ADRESSE]}")")" v_ipv4_facultative
    if [[ "${REP[ANNUAIRE_SANS_CHIFFREMENT]}" == "oui" ]]; then
        REP[ANNUAIRE_AUTORITE]=""
    else
        demander ANNUAIRE_AUTORITE "Chemin du fichier de l'autorité de certification de la DSI (racine et intermédiaires)" \
            "$(valeur_reglage RESCO_LDAP_CA_FILE)" valide_autorite
    fi
    demander ANNUAIRE_COMPTE "Compte de service en lecture seule, par exemple CN=svc-resco,OU=Comptes de service,DC=ville,DC=local" \
        "$(valeur_reglage RESCO_LDAP_BIND_DN)" valide_compte_annuaire
    if [[ -n "$(valeur_reglage RESCO_LDAP_BIND_PASSWORD)" ]]; then
        demander ANNUAIRE_MOT_DE_PASSE "Mot de passe du compte de service (ne s'affiche pas ; Entrée = garder celui déjà enregistré)" \
            "" valide_mdp_annuaire secret
    else
        demander ANNUAIRE_MOT_DE_PASSE "Mot de passe du compte de service (ne s'affiche pas)" "" valide_mdp_annuaire secret
    fi
    demander ANNUAIRE_BASE "Unité d'organisation des agents, par exemple OU=Agents,DC=ville,DC=local" \
        "$(valeur_reglage RESCO_LDAP_BASE_DN)" valide_base_annuaire
    demander ANNUAIRE_GROUPE "Groupe d'admission (recommandé), par exemple CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local (Entrée = aucun)" \
        "" valide_groupe_annuaire
    # Sans groupe, à la relance : le filtre déjà enregistré est proposé (il peut contenir le groupe).
    filtre_actuel="$(valeur_reglage RESCO_LDAP_USER_FILTER)"
    filtre_actuel="${filtre_actuel:-$FILTRE_GARDE}"
    if [[ -z "${REP[ANNUAIRE_GROUPE]}" && -n "$filtre_actuel" ]]; then
        defaut_filtre="$filtre_actuel"
    else
        defaut_filtre="$(filtre_annuaire "${REP[ANNUAIRE_GROUPE]}")"
    fi
    if [[ -z "${REP[ANNUAIRE_GROUPE]}" && -z "$filtre_actuel" ]]; then
        log_warn "Sans groupe d'admission, l'administrateur pourra relier tout compte actif de l'unité, et la DSI ne pourra pas fermer l'accès d'un agent en le retirant d'un groupe. Recommandé : un groupe (annuaire-ldap.md, §3.2)."
    fi
    demander ANNUAIRE_FILTRE "Filtre de recherche des agents (Entrée = celui proposé, pour Active Directory)" "$defaut_filtre" \
        valide_filtre_annuaire
    demander ANNUAIRE_ATTRIBUT "Attribut qui porte l'adresse e-mail des agents : mail ou userPrincipalName" \
        "$(valeur_reglage RESCO_LDAP_LOGIN_ATTRIBUTE | grep . || echo mail)" v_attribut_annuaire
    REP[ANNUAIRE_ATTRIBUT]="$(attribut_annuaire "${REP[ANNUAIRE_ATTRIBUT]}")"
    demander ANNUAIRE_SEUIL "Seuil de verrouillage des comptes dans l'annuaire, fourni par la DSI (mots de passe faux avant blocage ; 0 = jamais)" \
        "$(valeur_reglage RESCO_LDAP_AD_LOCKOUT_THRESHOLD)" valide_seuil
    if ((10#${REP[ANNUAIRE_SEUIL]} > 0)); then
        demander ANNUAIRE_FENETRE "Minutes avant que l'annuaire remette à zéro son compteur d'échecs, fournies par la DSI" \
            "$(valeur_reglage RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES | grep -vx 0 || true)" valide_fenetre
    else
        REP[ANNUAIRE_FENETRE]=0
    fi
}

recapitulatif() {
    local cle valeur
    printf '\nRécapitulatif :\n' >&2
    for cle in "${REPONSE_CLES[@]}"; do
        if [[ ! -v "REP[$cle]" ]]; then continue; fi
        valeur="${REP[$cle]}"
        if [[ " ${REPONSES_SECRETES[*]} " == *" $cle "* ]]; then
            if [[ -n "$valeur" ]]; then
                valeur="(renseigné, non affiché)"
            elif [[ "$cle" == "ANNUAIRE_MOT_DE_PASSE" ]] || { [[ "$cle" == "SMTP_MOT_DE_PASSE" ]] && mdp_smtp_gardable; }; then
                valeur="(celui déjà enregistré est gardé)"
            fi
        fi
        printf '  %-22s %s\n' "$cle" "${valeur:-(vide)}" >&2
    done
    if [[ ${#SUPPLEMENTS[@]} -gt 0 ]]; then
        printf "  Réglages supplémentaires (recopiés s'ils manquent) : %s\n" \
            "$(printf '%s\n' "${SUPPLEMENTS[@]%%=*}" | paste -sd ' ' -)" >&2
    fi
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

# recopier_supplements : écrit dans resco.env les réglages supplémentaires (réglages gardés à la désinstallation, ou
# lignes RESCO_… du fichier de réponses) qui n'y sont pas déjà : une valeur déjà enregistrée n'est jamais remplacée.
recopier_supplements() {
    local supplement cle valeur n=0
    for supplement in "${SUPPLEMENTS[@]}"; do
        cle="${supplement%%=*}"
        valeur="${supplement#*=}"
        if [[ -z "$valeur" || -n "$(valeur_reglage "$cle")" ]]; then continue; fi
        if valeur_env "$valeur" >/dev/null; then
            ecrire_reglage "$cle" "$valeur"
            n=$((n + 1))
        else
            log_warn "$cle non recopié (valeur impossible à écrire sans risque) : à renseigner à la main dans $RESCO_ENV_FILE."
        fi
    done
    if [[ "$n" -gt 0 ]]; then log_info "$n réglage(s) supplémentaire(s) recopié(s) dans $RESCO_ENV_FILE."; fi
}

# --- Connexion par l'annuaire : mise en place (annuaire-ldap.md, §8, étapes 2, 3, 5 et 6) ---------------------------
# hosts_adresse NOM : lit un fichier au format /etc/hosts sur l'entrée standard ; l'adresse de la première ligne qui
# porte NOM (commentaires ignorés), ou rien.
hosts_adresse() {
    awk -v nom="${1,,}" '{ sub(/#.*/, ""); for (i = 2; i <= NF; i++) if (tolower($i) == nom) { print $1; exit } }'
}

# ip_dans_hosts NOM : l'adresse inscrite pour NOM dans /etc/hosts, ou rien.
ip_dans_hosts() {
    [[ -n "$1" && -r "$HOSTS_FILE" ]] || return 0
    hosts_adresse "$1" <"$HOSTS_FILE"
}

# inscrire_controleur IP NOM : la ligne « IP  NOM » dans /etc/hosts (recommandé : la connexion ne dépend plus du DNS ;
# le nom reste celui du certificat). Une ligne écrite par l'assistant est remplacée ; une ligne écrite par quelqu'un
# d'autre pour ce nom n'est jamais touchée (avertissement si son adresse diffère).
inscrire_controleur() {
    local ip="$1" nom="$2" autre tmp
    autre="$({ grep -vF "$HOSTS_MARK" "$HOSTS_FILE" 2>/dev/null || true; } | hosts_adresse "$nom")"
    if [[ -n "$autre" ]]; then
        if [[ "$autre" == "$ip" ]]; then
            log_info "$HOSTS_FILE : $nom y est déjà inscrit avec l'adresse $ip."
        else
            log_warn "$HOSTS_FILE associe déjà $nom à l'adresse $autre (ligne qui n'a pas été écrite par l'assistant) : laissée telle quelle. Vérifiez avec la DSI laquelle de $autre et $ip est la bonne, puis corrigez ce fichier à la main."
        fi
        return 0
    fi
    tmp="$(mktemp)"
    { grep -vF "$HOSTS_MARK" "$HOSTS_FILE" 2>/dev/null || true; printf '%s  %s  %s\n' "$ip" "$nom" "$HOSTS_MARK"; } >"$tmp"
    # Contenu remplacé, fichier gardé (mêmes droits, même propriétaire).
    cat -- "$tmp" >"$HOSTS_FILE"
    rm -f -- "$tmp"
    log_info "$HOSTS_FILE : $nom inscrit avec l'adresse $ip."
    if grep -q 'manage_etc_hosts' "$HOSTS_FILE"; then
        log_warn "$HOSTS_FILE est réécrit par cloud-init à chaque démarrage : ajoutez aussi la ligne « $ip  $nom » au modèle /etc/cloud/templates/hosts.debian.tmpl, sinon elle disparaîtra au prochain redémarrage."
    fi
}

# deposer_autorite SOURCE CIBLE : le fichier de l'autorité de la DSI, converti au format PEM (seuls les certificats sont
# gardés), déposé dans CIBLE, lisible par le service et par personne d'autre (root:resco, 0640). Le durcissement de
# systemd masque /home et /tmp au service : le fichier doit être dans /etc/resco.
deposer_autorite() {
    local source="$1" cible="$2" tmp nombre
    tmp="$(mktemp "$(dirname "$cible")/.ldap-ca.XXXXXX")"
    if ! autorite_en_pem "$source" >"$tmp" || ! grep -q -- '-----BEGIN CERTIFICATE-----' "$tmp"; then
        rm -f -- "$tmp"
        die "Fichier de l'autorité illisible : $source (annuaire-ldap.md, §8, étape 2)."
    fi
    chown root:"$RESCO_USER" "$tmp"
    chmod 0640 "$tmp"
    mv -f -- "$tmp" "$cible"
    nombre="$(grep -c -- '-----BEGIN CERTIFICATE-----' "$cible")"
    log_info "Autorité de la DSI déposée dans $cible : $nombre certificat(s). Il faut la racine ET les intermédiaires : sinon, le contrôle de l'étape 8 le signale."
}

# jeton_masque_par_nginx : 0 si nginx masque, dans son journal, le jeton du lien d'activation reçu par e-mail par un
# agent relié à l'annuaire (ligne « mdp_debut » de resco-http.inc). Sinon, ne pas ouvrir la fonction (§8, étape 1).
jeton_masque_par_nginx() {
    grep -qE '^[^#]*mdp_debut[^#]*connexion-annuaire/activation' "$NGINX_DIR/snippets/resco-http.inc" 2>/dev/null
}

# installer_unites_annuaire VERSION : les deux unités du contrôle quotidien de l'annuaire, sans activer le minuteur (il
# s'active après la recette avec la DSI : systemctl enable --now resco-ldap-check.timer).
installer_unites_annuaire() {
    local release="$1" unite
    install -d -m 0755 "$SYSTEMD_DIR"
    for unite in resco-ldap-check.service resco-ldap-check.timer; do
        install -m 0644 -o root -g root "$release/deploy/systemd/$unite" "$SYSTEMD_DIR/$unite"
    done
    systemctl daemon-reload
}

# regler_annuaire VERSION : écrit la connexion par l'annuaire d'après les réponses ANNUAIRE_*. RESCO_LDAP_URI, qui
# ouvre la fonction, est écrite en dernier. L'appelant redémarre ensuite l'application.
regler_annuaire() {
    local release="$1" cible=""
    if [[ "${REP[ANNUAIRE_SANS_CHIFFREMENT]:-non}" == "oui" ]]; then
        ecrire_reglage RESCO_LDAP_TLS non
    else
        cible="$(dirname "$RESCO_ENV_FILE")/ldap-ca.pem"
        deposer_autorite "${REP[ANNUAIRE_AUTORITE]}" "$cible"
        ecrire_reglage RESCO_LDAP_TLS ""
    fi
    if [[ -n "${REP[ANNUAIRE_IP]:-}" ]]; then
        inscrire_controleur "${REP[ANNUAIRE_IP]}" "$(nom_controleur "${REP[ANNUAIRE_ADRESSE]}")"
    fi
    ecrire_reglage RESCO_LDAP_CA_FILE "$cible"
    ecrire_reglage RESCO_LDAP_BIND_DN "${REP[ANNUAIRE_COMPTE]}"
    if [[ -n "${REP[ANNUAIRE_MOT_DE_PASSE]:-}" ]]; then
        ecrire_reglage RESCO_LDAP_BIND_PASSWORD "${REP[ANNUAIRE_MOT_DE_PASSE]}"
    fi
    ecrire_reglage RESCO_LDAP_BASE_DN "${REP[ANNUAIRE_BASE]}"
    ecrire_reglage RESCO_LDAP_USER_FILTER "${REP[ANNUAIRE_FILTRE]}"
    ecrire_reglage RESCO_LDAP_LOGIN_ATTRIBUTE "${REP[ANNUAIRE_ATTRIBUT]}"
    ecrire_reglage RESCO_LDAP_AD_LOCKOUT_THRESHOLD "$((10#${REP[ANNUAIRE_SEUIL]}))"
    ecrire_reglage RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES "$((10#${REP[ANNUAIRE_FENETRE]}))"
    ecrire_reglage RESCO_LDAP_URI "${REP[ANNUAIRE_ADRESSE]}"
    installer_unites_annuaire "$release"
    log_info "Connexion par l'annuaire enregistrée dans $RESCO_ENV_FILE ; contrôle complet à l'étape 8 (ldap_check)."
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

# autoriser_supervision "a,b" : autorise ces réseaux à lire /sante, dans resco-supervision.inc (fichier du site, jamais
# remplacé par une mise à jour). Ancienne configuration (sans ce fichier, adaptée à la main) : dans resco-locations.inc,
# comme avant. Fichier remis comme avant si nginx refuse.
autoriser_supervision() {
    local reseaux fichier
    read -r -a reseaux <<<"$(python3 -I - "$1" <<'PY'
import ipaddress, sys
print(" ".join(str(ipaddress.ip_network(x.strip(), strict=False)) for x in sys.argv[1].split(",") if x.strip()))
PY
)"
    if nginx_uses_supervision_file; then
        fichier="$NGINX_DIR/snippets/resco-supervision.inc"
        [[ -e "$fichier" ]] || install -m 0644 "$DEPLOY_DIR/nginx/resco-supervision.inc" "$fichier"
        cp -p "$fichier" "$fichier.avant-assistant"
        nginx_supervision_add "$fichier" "${reseaux[@]}"
    else
        fichier="$NGINX_DIR/snippets/resco-locations.inc"
        cp -p "$fichier" "$fichier.avant-assistant"
        ajouter_supervision "$fichier" "$1"
    fi
    if nginx -t 2>/dev/null; then
        systemctl reload nginx
        log_info "Supervision autorisée sur /sante : $1 (fichier $fichier)."
    else
        cp -p "$fichier.avant-assistant" "$fichier"
        log_warn "nginx refuse l'autorisation de la supervision : fichier remis comme avant (installation.md, §5, étape 6)."
    fi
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
    # Le certificat déjà en place (réinstallation : il est gardé par deploy/desinstaller.sh) n'est pas recopié sur
    # lui-même, ce qui échouerait ; ses droits sont remis.
    copier_certificat "${REP[CERTIFICAT_FULLCHAIN]}" "$TLS_DIR/fullchain.pem" 0644
    copier_certificat "${REP[CERTIFICAT_CLE]}" "$TLS_DIR/privkey.pem" 0600
    log_info "Certificat de la DSI installé dans $TLS_DIR."
}

# copier_certificat SOURCE CIBLE DROITS : copie SOURCE en CIBLE (root, DROITS), ou remet seulement les droits si
# SOURCE est déjà CIBLE.
copier_certificat() {
    if [[ "$1" -ef "$2" ]]; then
        chown root:root "$2"
        chmod "$3" "$2"
    else
        install -m "$3" -o root -g root "$1" "$2"
    fi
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
    install -d -m 0755 "$LETSENCRYPT_WEBROOT"
    if ! certbot certonly --webroot -w "$LETSENCRYPT_WEBROOT" -d "${REP[DOMAINE]}" --non-interactive --agree-tos \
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

# certificat_temporaire_en_service NOM : 0 si nginx sert encore le certificat temporaire (auto-signé : émetteur
# identique au sujet), et non un certificat Let's Encrypt. C'est l'état réel du serveur, pas la réponse à la question
# « Certificat HTTPS » : à la relance, Entrée (« temporaire ») laisse en place un certificat définitif déjà posé.
# Seule une ligne « ssl_certificate » active compte : le modèle du site cite le chemin de Let's Encrypt en commentaire.
certificat_temporaire_en_service() {
    certificat_auto_signe "$TLS_DIR/fullchain.pem" &&
        ! grep -qE "^[[:space:]]*ssl_certificate[[:space:]]+/etc/letsencrypt/live/${1//./\\.}/" \
            "$NGINX_DIR/sites-available/resco" 2>/dev/null
}

# valeur_reglage CLÉ : la valeur de CLÉ dans resco.env (vide si absente), lue comme systemd la lit.
valeur_reglage() {
    [[ -r "$RESCO_ENV_FILE" ]] || return 0
    (unset "$1"; load_env_file "$RESCO_ENV_FILE" >/dev/null 2>&1; printf '%s' "${!1:-}")
}

# HSTS_COURT : durée HSTS que l'assistant pose pour un essai au certificat temporaire (5 minutes).
HSTS_COURT=300
hsts_court_en_place() { grep -qxE "[[:space:]]*RESCO_HSTS_SECONDS[[:space:]]*=[[:space:]]*${HSTS_COURT}[[:space:]]*" "$RESCO_ENV_FILE" 2>/dev/null; }

# certificat_definitif_hsts : une fois le certificat définitif en place (certificat de la DSI, ou Let's Encrypt obtenu),
# retire la durée HSTS courte (RESCO_HSTS_SECONDS=300) posée pour l'essai au certificat temporaire, puis redémarre
# l'application : sinon le site ouvert au public n'annoncerait HTTPS que pour 5 minutes au lieu d'un an (valeur par
# défaut). Une autre valeur, choisie par la DSI, est gardée. Sans effet si la ligne n'y est pas.
certificat_definitif_hsts() {
    local tmp
    hsts_court_en_place || return 0
    tmp="$(mktemp "$(dirname "$RESCO_ENV_FILE")/.resco.env.XXXXXX")"
    grep -vxE "[[:space:]]*RESCO_HSTS_SECONDS[[:space:]]*=[[:space:]]*${HSTS_COURT}[[:space:]]*" "$RESCO_ENV_FILE" >"$tmp" || true
    chown root:"$RESCO_USER" "$tmp"
    chmod 0640 "$tmp"
    mv -f -- "$tmp" "$RESCO_ENV_FILE"
    unset RESCO_HSTS_SECONDS
    load_env_file "$RESCO_ENV_FILE"
    systemctl restart resco.service
    if wait_health 30 2; then
        log_info "Certificat définitif en place : la durée HSTS courte de l'essai (RESCO_HSTS_SECONDS=$HSTS_COURT) est retirée ; les navigateurs retiendront HTTPS un an."
    else
        log_warn "La durée HSTS courte de l'essai est retirée, mais l'application ne répond pas après le redémarrage : journalctl -u resco -n 100 --no-pager"
    fi
}

# --- Changement du nom du site -----------------------------------------------------------
# Relancer l'assistant avec un autre nom, ou --changer-domaine : install.sh garde resco.env et le site nginx existants
# (relance sans danger), l'assistant change donc lui-même ce qui dépend du nom. Avant, la relance ne changeait rien et
# le site refusait le nouveau nom (constat securite-exploitation#3, audit 0.3.4).

# hotes_remplaces "a,b" ANCIEN NOUVEAU : la liste RESCO_ALLOWED_HOSTS où ANCIEN devient NOUVEAU (NOUVEAU ajouté en
# tête s'il n'y est pas), sans doublon ; les autres noms sont gardés.
hotes_remplaces() {
    python3 -I - "$1" "$2" "$3" <<'PY'
import sys
items = [x.strip() for x in sys.argv[1].split(",") if x.strip()]
old, new = sys.argv[2].lower(), sys.argv[3]
out = []
for item in items:
    value = new if item.lower() == old else item
    if value.lower() not in [o.lower() for o in out]:
        out.append(value)
if new.lower() not in [o.lower() for o in out]:
    out.insert(0, new)
print(",".join(out))
PY
}

# remplacer_server_name FICHIER ANCIEN NOUVEAU : dans les lignes « server_name » du fichier, ANCIEN devient NOUVEAU.
remplacer_server_name() {
    local ancien="${2//./\\.}"
    sed -E -i "/^[[:space:]]*server_name[[:space:]]/ s/([[:space:]])${ancien}([[:space:];])/\\1${3}\\2/Ig" "$1"
}

# site_vers_certificat_local FICHIER : nginx lit de nouveau le certificat de /etc/ssl/resco (après Let's Encrypt).
site_vers_certificat_local() {
    sed -E -i \
        -e "s#^([[:space:]]*ssl_certificate[[:space:]]+)/etc/letsencrypt/[^;]+;#\\1$TLS_DIR/fullchain.pem;#" \
        -e "s#^([[:space:]]*ssl_certificate_key[[:space:]]+)/etc/letsencrypt/[^;]+;#\\1$TLS_DIR/privkey.pem;#" "$1"
}

# certificat_couvre FICHIER NOM : 0 si le certificat est valable pour NOM (nom de domaine ou adresse IP).
certificat_couvre() {
    local option=-checkhost
    if est_adresse_ip "$2"; then option=-checkip; fi
    openssl x509 -in "$1" -noout "$option" "$2" 2>/dev/null | grep -q 'does match'
}

# certificat_auto_signe FICHIER : 0 pour un certificat temporaire (émetteur identique au sujet).
certificat_auto_signe() {
    [[ "$(openssl x509 -in "$1" -noout -subject 2>/dev/null | sed 's/^subject=//')" == \
        "$(openssl x509 -in "$1" -noout -issuer 2>/dev/null | sed 's/^issuer=//')" ]]
}

# creer_certificat_temporaire NOM : certificat d'essai de 30 jours pour NOM, l'ancien gardé en .ancien.
creer_certificat_temporaire() {
    local nom="$1" san="DNS:$1"
    if est_adresse_ip "$nom"; then san="IP:$nom"; fi
    install -d -m 0750 -o root -g root "$TLS_DIR"
    if [[ -f "$TLS_DIR/fullchain.pem" ]]; then
        cp -p "$TLS_DIR/fullchain.pem" "$TLS_DIR/fullchain.pem.ancien"
        cp -p "$TLS_DIR/privkey.pem" "$TLS_DIR/privkey.pem.ancien" 2>/dev/null || true
    fi
    openssl req -x509 -newkey rsa:3072 -nodes -days 30 -subj "/CN=$nom" -addext "subjectAltName=$san" \
        -keyout "$TLS_DIR/privkey.pem" -out "$TLS_DIR/fullchain.pem" 2>/dev/null
    chmod 0600 "$TLS_DIR/privkey.pem"
    log_info "Certificat temporaire de 30 jours créé pour $nom (à remplacer avant l'ouverture au public)."
}

# changer_domaine ANCIEN NOUVEAU : adresse des liens envoyés par e-mail (RESCO_SITE_URL), nom accepté par le site
# (RESCO_ALLOWED_HOSTS), nom du site nginx, certificat temporaire, refus des noms inconnus. Tout est remis comme avant
# si nginx refuse le résultat. Le certificat de la DSI (étape 4) et Let's Encrypt (étape 6) sont posés à part.
changer_domaine() {
    local ancien="$1" nouveau="$2" site="$NGINX_DIR/sites-available/resco" hotes env_avant site_avant inconnus_avant=0
    step "Changement du nom du site : $ancien → $nouveau"
    env_avant="$(mktemp)"
    cp -p "$RESCO_ENV_FILE" "$env_avant"
    hotes="$(unset RESCO_ALLOWED_HOSTS; load_env_file "$RESCO_ENV_FILE" >/dev/null 2>&1; printf '%s' "${RESCO_ALLOWED_HOSTS:-}")"
    set_env_value RESCO_SITE_URL "https://$nouveau"
    set_env_value RESCO_ALLOWED_HOSTS "$(hotes_remplaces "$hotes" "$ancien" "$nouveau")"
    if [[ -f "$site" ]]; then
        site_avant="$(mktemp)"
        cp -p "$site" "$site_avant"
        # Refus des noms inconnus actif AVANT le changement. Un site sur adresse IP ne l'a jamais (un navigateur qui
        # vient par l'adresse IP n'annonce aucun nom) : s'il est actif ici, c'est install.sh, relancé avec le nouveau
        # nom, qui vient de l'activer. En remise en état, le site revient à son adresse IP : refus retiré.
        if nginx_unknown_names_enabled && ! est_adresse_ip "$ancien"; then inconnus_avant=1; fi
        remplacer_server_name "$site" "$ancien" "$nouveau"
        # Mode standard (nginx gère HTTPS) : certificat et refus des noms inconnus. Derrière un frontal : rien de plus.
        if grep -qE '^[[:space:]]*listen[[:space:]]+443' "$site"; then
            # Un certificat Let's Encrypt de l'ancien nom ne vaut pas pour le nouveau : nginx relit celui de $TLS_DIR
            # (certificat de la DSI posé à l'étape 4, ou temporaire) ; Let's Encrypt, s'il est choisi, suit à l'étape 6.
            site_vers_certificat_local "$site"
            if [[ "${REP[CERTIFICAT]:-temporaire}" != "dsi" ]] && { [[ ! -f "$TLS_DIR/fullchain.pem" ]] ||
                certificat_auto_signe "$TLS_DIR/fullchain.pem" || ! certificat_couvre "$TLS_DIR/fullchain.pem" "$nouveau"; }; then
                creer_certificat_temporaire "$nouveau"
            fi
            if est_adresse_ip "$nouveau"; then
                # Un navigateur qui vient par l'adresse IP n'annonce aucun nom : le refus des noms inconnus le bloquerait.
                nginx_unknown_names_disable
            elif est_adresse_ip "$ancien" || [[ ! -e "$NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES" ]]; then
                nginx_unknown_names_install "$DEPLOY_DIR/.."
                nginx_unknown_names_enable
            fi
        fi
        if ! nginx -t >/dev/null 2>&1 && nginx_unknown_names_enabled && [[ "$inconnus_avant" == "0" ]]; then
            nginx_unknown_names_disable
            log_warn "Un autre site de la machine est déjà le site « par défaut » de nginx : refus des noms inconnus non activé."
        fi
        if ! nginx -t; then
            cp -p "$env_avant" "$RESCO_ENV_FILE"
            cp -p "$site_avant" "$site"
            if [[ "$inconnus_avant" == "1" ]]; then nginx_unknown_names_enable; else nginx_unknown_names_disable; fi
            rm -f -- "$env_avant" "$site_avant"
            die "nginx refuse la configuration au nouveau nom (détail ci-dessus) : tout a été remis comme avant, le site fonctionne toujours sous le nom $ancien. Transmettez ce message à la personne qui vous aide."
        fi
        systemctl reload nginx
        rm -f -- "$site_avant"
    fi
    rm -f -- "$env_avant"
    load_env_file "$RESCO_ENV_FILE"
    systemctl restart resco.service
    wait_health 30 2 || die "L'application ne répond plus après le changement de nom : journalctl -u resco -n 100 --no-pager"
    if grep -qiE "^RESCO_MAIL_FROM=.*@${ancien//./\\.}([^A-Za-z0-9.-]|$)" "$RESCO_ENV_FILE"; then
        log_warn "L'adresse d'expédition des e-mails (RESCO_MAIL_FROM) utilise encore l'ancien nom $ancien : faites-la corriger avec la DSI (relancez l'assistant avec la bonne réponse à « Expéditeur des e-mails »)."
    fi
    log_info "Nom du site changé : https://$nouveau. Les e-mails envoyés à partir de maintenant contiennent des liens à ce nom ; un lien envoyé avant (à l'ancien nom) peut être renvoyé par un agent depuis la fiche du rendez-vous (« Lien personnel de la famille »)."
}

# --- Préparation du système ----------------------------------------------------------
preparer_heure() {
    if dpkg-query -W -f='${Status}' chrony ntpsec openntpd 2>/dev/null | grep -q 'install ok installed'; then
        log_info "Un service de temps est déjà installé par la DSI (chrony, ntpsec ou openntpd) : conservé."
    else
        if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then apt-get install -y -qq --no-install-recommends systemd-timesyncd; fi
        if [[ -n "${REP[SERVEURS_NTP]:-}" ]]; then
            install -d -m 0755 /etc/systemd/timesyncd.conf.d
            printf '# Écrit par deploy/assistant.sh (Rendevo)\n[Time]\nNTP=%s\n' "${REP[SERVEURS_NTP]}" \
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
    ecrire_relance_apres_paquets
}

# remarque_redemarrage_serveur : signale un redémarrage du serveur demandé par une mise à jour (Debian pose
# /run/reboot-required : noyau, bibliothèque C…). Une remarque, pas une panne : rien n'est redémarré automatiquement.
remarque_redemarrage_serveur() {
    local paquets
    [[ -e "$REBOOT_REQUIRED_FILE" ]] || return 0
    paquets="$(paste -sd ' ' -- "$REBOOT_REQUIRED_FILE.pkgs" 2>/dev/null || true)"
    remarque "Redémarrage du serveur demandé par une mise à jour${paquets:+ ($paquets)} : les correctifs concernés ne s'appliquent qu'après lui. Rien n'est redémarré automatiquement : à planifier avec la DSI, à un moment calme (systemctl reboot ; le site est coupé environ une minute)"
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

# remarque TEXTE : information qui n'est pas une panne (choix fait aux questions) ; ne compte pas comme un échec.
remarque() {
    printf '  ! %s\n' "$1" >&2
    RESULTATS_REMARQUES=$((RESULTATS_REMARQUES + 1))
}

egal() { [[ "$1" == "$2" ]]; }

# ports_publics : les ports TCP qui écoutent ailleurs que sur 127.0.0.1 / ::1, un par ligne, triés.
ports_publics() {
    ss -H -ltn | awk '{ print $4 }' | grep -vE '^(127\.[0-9.]+|\[::1\]|::1)(%[^:]*)?:' | sed -E 's/.*:([0-9]+)$/\1/' | sort -un
}

# reglages_ouverture VERSION : réglages des Paramètres (dans la base) à décider avant l'ouverture aux familles, lus par
# « check --deploy --database default » (core/checks.py). Sans coordonnées du conservatoire (resco.W201, demandées aux
# questions) : ✗, les familles bloquées en ligne ne sauraient pas comment le joindre. Le domaine autorisé pour les
# notifications des professeurs (resco.W202) n'est pas affiché ici : réglage par défaut, vu dans l'administration.
reglages_ouverture() {
    local sortie
    sortie="$(manage_in "$1" check --deploy --database default 2>&1 || true)"
    if ! grep -q 'System check identified' <<<"$sortie"; then
        resultat 1 "Coordonnées du conservatoire pour les familles : contrôle impossible (resco-manage check --deploy --database default)"
        return 0
    fi
    if grep -q '(resco\.E203)' <<<"$sortie"; then
        resultat 1 "Comptes de démonstration ACTIFS dans cette base de production (resco.E203 ; identifiants peut-être connus de tous) : resco-manage seed_demo --retirer-comptes"
    fi
    if grep -q '(resco\.W201)' <<<"$sortie"; then
        resultat 1 "Coordonnées du conservatoire pour les familles : AUCUNE, à renseigner avant l'ouverture (Administration → Réglages, « Établissement et contact »)"
    else
        resultat 0 "Coordonnées du conservatoire pour les familles renseignées (téléphone ou e-mail)"
    fi
}

# verifier_signalement : adresse publiée pour signaler une faille (/.well-known/security.txt) et sa date de validité.
# Pas encore publiée : remarque (la collectivité doit d'abord la choisir). Périmée : ✗. Moins de 30 jours : remarque.
verifier_signalement() {
    local expires fin maintenant
    if [[ ! -s "$RESCO_SECURITY_TXT" ]]; then
        remarque "Aucune adresse publiée pour signaler une faille de sécurité (/.well-known/security.txt) : une fois choisie par la collectivité, relancez ./deploy/regler-ouverture.sh (SECURITY.md)"
        return 0
    fi
    if ! security_txt_servi; then
        resultat 1 "Adresse de signalement des failles écrite, mais nginx ne sert pas /.well-known/security.txt : $NGINX_DIR/snippets/resco-locations.inc a été adapté à la main ; reportez-y l'emplacement « security.txt » du modèle ($NGINX_DIR/snippets/resco-locations.inc.nouveau, ou deploy/nginx/resco-locations.inc), puis : nginx -t && systemctl reload nginx"
        return 0
    fi
    expires="$(security_txt_champ Expires)"
    maintenant="$(date '+%s')"
    fin="$(date -d "$expires" '+%s' 2>/dev/null || echo 0)"
    if ((fin <= maintenant)); then
        resultat 1 "Adresse de signalement des failles (security.txt) PÉRIMÉE depuis le ${expires:0:10} : relancez ./deploy/regler-ouverture.sh pour la confirmer et repousser la date"
    elif ((fin - maintenant < 30 * 86400)); then
        remarque "Adresse de signalement des failles (security.txt) valable jusqu'au ${expires:0:10} seulement : relancez ./deploy/regler-ouverture.sh pour la confirmer et repousser la date"
    else
        resultat 0 "Adresse de signalement des failles publiée (security.txt, valable jusqu'au ${expires:0:10})"
    fi
}

# nom_vers_une_autre_machine NOM : sans relais de la DSI indiqué, si le nom du site mène (DNS vu du serveur) à une
# autre machine, c'est sans doute le relais de la DSI (Nginx Proxy Manager) : remarque, car il doit alors transmettre
# en https, port 443 (ou bien on indique son adresse à la question du frontal, et il transmet en http, port 80).
nom_vers_une_autre_machine() {
    local ip
    ip="$(getent ahostsv4 "$1" 2>/dev/null | awk 'NR == 1 { print $1 }')"
    [[ -n "$ip" && "$ip" != 127.* ]] || return 0
    if frontal_adresses_ipv4 | grep -qxF -- "$ip"; then return 0; fi
    remarque "Le nom $1 mène à l'adresse $ip, qui n'est pas ce serveur : si c'est le relais de la DSI (Nginx Proxy Manager), il doit transmettre en https, port 443 ; pour qu'il transmette en http, port 80, relancez l'assistant et tapez l'adresse du relais à la question « Adresse IP du frontal »"
}

verifications() {
    local release="$1" domaine="${REP[DOMAINE]}" sortie code ports attendus en_trop timer frontal="${REP[FRONTAL]:-}" relais
    # --changer-domaine ne repose pas toutes les questions : frontal et relais sont alors lus dans la configuration en
    # place (site nginx sans HTTPS = derrière un frontal ; relais = RESCO_SMTP_HOST de resco.env).
    if [[ -z "$frontal" && -f "$NGINX_DIR/sites-available/resco" ]] &&
        ! grep -qE '^[[:space:]]*listen[[:space:]]+443' "$NGINX_DIR/sites-available/resco"; then
        frontal="frontal"
    fi
    relais="${REP[SMTP_HOTE]:-}"
    if [[ -z "$relais" ]]; then relais="$(valeur_reglage RESCO_SMTP_HOST)"; fi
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
    reglages_ouverture "$release"
    verifier_signalement

    if [[ -n "$frontal" ]]; then attendus="22 80"; else attendus="22 80 443"; fi
    ports="$(ports_publics | tr '\n' ' ')"
    en_trop=""
    for code in $ports; do
        if [[ " $attendus " != *" $code "* ]]; then en_trop+="$code "; fi
    done
    egal "$en_trop" ""
    resultat $? "Ports ouverts sur le réseau : ${ports:-aucun} (attendus : $attendus)"

    if [[ -z "$frontal" ]]; then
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
        if certificat_temporaire_en_service "$domaine" && [[ "${REP[CERTIFICAT]:-temporaire}" == "temporaire" ]]; then
            remarque "Certificat temporaire de 30 jours en place (choisi aux questions) : pour le certificat définitif, relancez l'assistant et répondez dsi ou letsencrypt"
        elif certificat_temporaire_en_service "$domaine"; then
            resultat 1 "Certificat HTTPS définitif : le certificat TEMPORAIRE de 30 jours est encore en place (le message ci-dessus dit pourquoi ; relancez l'assistant une fois la cause corrigée)"
        elif hsts_court_en_place; then
            resultat 1 "Certificat HTTPS définitif, mais HTTPS n'est retenu par les navigateurs que 5 minutes (retirez la ligne RESCO_HSTS_SECONDS=$HSTS_COURT de $RESCO_ENV_FILE, puis : systemctl restart resco)"
        else
            resultat 0 "Certificat HTTPS définitif"
        fi
    fi
    if est_adresse_ip "$domaine"; then
        remarque "Essai interne sur l'adresse IP $domaine, non ouvert au public (choisi aux questions ; pour l'ouvrir : ./deploy/assistant.sh --changer-domaine)"
    else
        resultat 0 "Site sous son nom de domaine ($domaine)"
        if [[ -z "$frontal" ]]; then nom_vers_une_autre_machine "$domaine"; fi
    fi
    sortie="$(compter_administrateurs "$release" || true)"
    if [[ "$sortie" =~ ^[0-9]+$ && "$sortie" -ge 1 ]]; then
        resultat 0 "Administrateur créé ($sortie compte(s)) : connexion à l'espace de gestion possible"
    else
        resultat 1 "Administrateur créé : AUCUN, l'espace de gestion reste fermé (relancez l'assistant, ou : resco-manage createadmin --email prenom.nom@exemple.fr --nom \"Prénom Nom\")"
    fi
    compgen -G "$RESCO_BACKUP_DIR/resco-*.dump" >/dev/null
    resultat $? "Première sauvegarde présente dans $RESCO_BACKUP_DIR"
    egal "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)" yes
    resultat $? "Heure synchronisée (NTP)"
    if egal "$relais" ""; then
        remarque "Relais d'envoi des e-mails : aucun (choisi aux questions) : les e-mails attendent dans la file, rien n'est perdu ; pour le régler, relancez l'assistant et répondez à « Relais d'envoi des e-mails »"
    else
        resultat 0 "Relais d'envoi des e-mails renseigné ($relais)"
    fi
    if [[ -n "$(valeur_reglage RESCO_LDAP_URI)" ]]; then
        verifier_annuaire "$release"
    fi
    remarque_redemarrage_serveur
}

# verifier_annuaire VERSION : la connexion par l'annuaire, contrôlée par ldap_check (contrôleur, certificat, compte de
# service, recherche d'essai avec le filtre), puis par l'unité du contrôle quotidien, qui lit resco.env comme systemd et
# tourne dans le bac à sable réel du service (annuaire-ldap.md, §8, étapes 5 et 6). Code 2 de ldap_check = des
# avertissements seulement (à la première installation, toujours celui des deux administrateurs locaux de secours, pas
# encore créés) : la connexion fonctionne, les avertissements sont affichés sous la coche.
verifier_annuaire() {
    local release="$1" sortie code
    sortie="$(manage_in "$release" ldap_check --silencieux 2>&1)"
    code=$?
    case "$code" in
        0) resultat 0 "Connexion par l'annuaire : contrôleur, certificat, compte de service et recherche d'essai (ldap_check)" ;;
        2) resultat 0 "Connexion par l'annuaire : contrôleur, certificat, compte de service et recherche d'essai (ldap_check), avec des avertissements à lire :" ;;
        *) resultat 1 "Connexion par l'annuaire (ldap_check, code $code ; détail : resco-manage ldap_check ; annuaire-ldap.md, §10) :" ;;
    esac
    if [[ "$code" != "0" && -n "$sortie" ]]; then printf '%s\n' "$sortie" | sed 's/^/      /' >&2; fi
    if [[ -f "$SYSTEMD_DIR/resco-ldap-check.service" ]]; then
        systemctl start resco-ldap-check.service >/dev/null 2>&1
        code="$(systemctl show -p ExecMainStatus --value resco-ldap-check.service 2>/dev/null)"
        # Contrôle ponctuel : l'unité ne reste pas « failed » à cause d'un simple avertissement (la supervision la
        # signalerait) ; son journal est gardé.
        systemctl reset-failed resco-ldap-check.service >/dev/null 2>&1
        if [[ "$code" == "0" || "$code" == "2" ]]; then
            resultat 0 "Contrôle de l'annuaire dans les conditions réelles du service (resco-ldap-check.service)"
        else
            resultat 1 "Contrôle de l'annuaire dans les conditions réelles du service (resco-ldap-check.service, code ${code:-inconnu} ; détail : journalctl -u resco-ldap-check -n 30 --no-pager)"
        fi
    fi
}

# --- Réglages séparés : deploy/regler-ouverture.sh, deploy/regler-annuaire.sh, deploy/regler-systeme.sh -------
# Chacun refait UNE partie de l'installation, sans toucher au reste : il pose seulement ses questions (réglages en place
# proposés entre crochets), affiche un récapitulatif à confirmer, applique, puis vérifie. L'installation complète
# (./deploy/assistant.sh, sans option) continue de tout faire en une fois.

# installation_en_place : la version en service ; arrêt si Rendevo n'est pas encore installé.
installation_en_place() {
    local release
    release="$(current_release)"
    [[ -n "$release" && -r "$RESCO_ENV_FILE" ]] ||
        die "Rendevo n'est pas encore installé sur ce serveur : lancez d'abord l'installation complète (./deploy/assistant.sh)."
    printf '%s' "$release"
}

# confirmer QUESTION : demande confirmation à l'écran (sauf --oui ou fichier de réponses) ; « non » : rien n'est modifié.
confirmer() {
    if [[ "$INTERACTIF" == "1" && "${RESCO_ASSUME_YES:-0}" != "1" ]]; then
        ask_yes_no "$1" o || die "Abandon : rien n'a été modifié."
    fi
}

# bilan_partie TITRE : vérifications réussies et échecs, pour un réglage séparé.
bilan_partie() {
    local remarques=""
    if [[ "$RESULTATS_REMARQUES" -gt 0 ]]; then remarques="    Remarques : $RESULTATS_REMARQUES (! ci-dessus)"; fi
    printf '\n  Vérifications réussies : %s    Échecs : %s%s\n' "$RESULTATS_OK" "$RESULTATS_KO" "$remarques" >&2
    if [[ "$RESULTATS_KO" -gt 0 ]]; then
        printf '  Échec (✗ ci-dessus) : relancez %s et corrigez la réponse en cause (Entrée garde les autres).\n' "$SCRIPT_A_RELANCER" >&2
    fi
    printf '\n  %s\n\n' "$1" >&2
}

# redemarrer_application : relit resco.env, redémarre l'application et attend qu'elle réponde.
redemarrer_application() {
    load_env_file "$RESCO_ENV_FILE"
    systemctl restart resco.service
    wait_health 30 2 || die "L'application ne répond plus après le réglage : journalctl -u resco -n 100 --no-pager"
}

# --- Annuaire seul ---
partie_annuaire() {
    local release
    release="$(installation_en_place)"
    step "2/4 Vos réponses : connexion des agents par l'annuaire"
    # Ce script n'existe que pour régler l'annuaire : la question « la régler / la modifier ? » est déjà répondue.
    if [[ ! -v "REP[ANNUAIRE]" ]]; then REP[ANNUAIRE]=oui; fi
    demander_annuaire
    if [[ "${REP[ANNUAIRE]}" != "oui" ]]; then
        log_info "ANNUAIRE=non : rien n'est modifié. Pour retirer la connexion par l'annuaire : docs/exploitation/annuaire-ldap.md, §16."
        return 0
    fi
    recapitulatif
    confirmer "Enregistrer cette connexion par l'annuaire ?"

    step "3/4 Réglage"
    jeton_masque_par_nginx ||
        die "Connexion par l'annuaire NON réglée : $NGINX_DIR/snippets/resco-http.inc (adapté à la main) ne masque pas, dans le journal de nginx, le jeton du lien d'activation envoyé aux agents. Reportez-y la ligne « mdp_debut » de $release/deploy/nginx/resco-http.inc, puis : nginx -t && systemctl reload nginx, et relancez ce script (annuaire-ldap.md, §8, étape 1)."
    regler_annuaire "$release"
    redemarrer_application

    step "4/4 Vérifications"
    set +e
    systemctl is-active --quiet resco.service
    resultat $? "Application en service (resco.service)"
    wait_health 5 2 2>/dev/null
    resultat $? "Contrôle de santé /sante (application et pages)"
    verifier_annuaire "$release"
    set -e
    SCRIPT_A_RELANCER="./deploy/regler-annuaire.sh"
    bilan_partie "Connexion des agents par l'annuaire réglée : https://$(domaine_configure)/gestion/connexion (même page pour les comptes locaux)."
}

# --- Ouverture vers l'extérieur seule ---

# frontal_en_place : adresses du relais de la DSI auxquelles le site nginx fait confiance (« a,b »), vide en mode
# standard (nginx gère HTTPS lui-même).
frontal_en_place() {
    local site="$NGINX_DIR/sites-available/resco"
    [[ -f "$site" ]] || return 0
    frontal_adresses_relais "$site" | tr -d ' '
}

# meme_liste "a,b" "b,a" : 0 si les deux listes d'adresses contiennent les mêmes éléments.
meme_liste() {
    [[ "$(tr ',' '\n' <<<"$1" | sed '/^$/d' | sort -u)" == "$(tr ',' '\n' <<<"$2" | sed '/^$/d' | sort -u)" ]]
}

# ecrire_site_nginx VERSION NOM FRONTAL : réécrit le site nginx d'après le modèle livré : derrière le relais de la DSI
# (FRONTAL = ses adresses : HTTP seulement, le relais gère le certificat) ou en mode standard (FRONTAL vide : nginx gère
# HTTPS). L'ancien fichier est gardé à côté (resco.avant-<date>) ; tout est remis comme avant si nginx refuse.
ecrire_site_nginx() {
    local release="$1" nom="$2" frontal="$3" site="$NGINX_DIR/sites-available/resco" modele lignes="" ip sauvegarde
    local inconnus_avant=0
    local -a adresses=()
    if [[ -n "$frontal" ]]; then modele="$release/deploy/nginx/resco-frontal.conf"; else modele="$release/deploy/nginx/resco.conf"; fi
    [[ -f "$modele" ]] || die "Modèle nginx introuvable : $modele."
    if [[ -n "$frontal" ]]; then
        IFS=',' read -r -a adresses <<<"$frontal"
        for ip in "${adresses[@]}"; do
            ip="$(trim "$ip")"
            if [[ -n "$ip" ]]; then lignes+="    set_real_ip_from $ip;"$'\n'; fi
        done
    fi
    if nginx_unknown_names_enabled; then inconnus_avant=1; fi
    sauvegarde=""
    if [[ -f "$site" ]]; then
        sauvegarde="$site.avant-$(date +%Y%m%d-%H%M%S)"
        cp -p "$site" "$sauvegarde"
    fi
    NAME="$nom" LINES="$lignes" awk '
        /# @FRONTAUX@/ { printf "%s", ENVIRON["LINES"]; next }
        { gsub(/reservation\.exemple\.fr/, ENVIRON["NAME"]); print }' "$modele" >"$site"
    chmod 0644 "$site"
    ln -sfn "$site" "$NGINX_DIR/sites-enabled/resco"
    if [[ -n "$frontal" ]]; then
        # Derrière le relais, c'est lui qui reçoit tous les noms : le refus des noms inconnus n'a plus lieu d'être ici.
        nginx_unknown_names_disable
    else
        if [[ "${REP[CERTIFICAT]:-temporaire}" != "dsi" ]] && { [[ ! -f "$TLS_DIR/fullchain.pem" || ! -f "$TLS_DIR/privkey.pem" ]] ||
            ! certificat_couvre "$TLS_DIR/fullchain.pem" "$nom"; }; then
            creer_certificat_temporaire "$nom"
        fi
        if ! est_adresse_ip "$nom"; then
            nginx_unknown_names_install "$release"
            nginx_unknown_names_enable
            if ! nginx -t >/dev/null 2>&1 && [[ "$inconnus_avant" == "0" ]]; then
                nginx_unknown_names_disable
                log_warn "Un autre site de la machine est déjà le site « par défaut » de nginx : refus des noms inconnus non activé."
            fi
        fi
    fi
    if ! nginx -t; then
        if [[ -n "$sauvegarde" ]]; then cp -p "$sauvegarde" "$site"; else rm -f -- "$site" "$NGINX_DIR/sites-enabled/resco"; fi
        if [[ "$inconnus_avant" == "1" ]]; then nginx_unknown_names_enable; else nginx_unknown_names_disable; fi
        die "nginx refuse le nouveau site (détail ci-dessus) : tout a été remis comme avant, le site fonctionne comme avant."
    fi
    systemctl reload nginx
    if [[ -n "$frontal" ]]; then
        log_info "Site nginx passé DERRIÈRE le relais de la DSI ($frontal) : HTTP, port 80 ; le relais gère le certificat HTTPS. Ancien fichier : ${sauvegarde:-aucun}."
    else
        log_info "Site nginx passé en mode standard : nginx gère HTTPS (ports 80 et 443). Ancien fichier : ${sauvegarde:-aucun}."
    fi
}

partie_ouverture() {
    local release ancien frontal_avant
    release="$(installation_en_place)"
    ancien="$(domaine_configure)"
    frontal_avant="$(frontal_en_place)"
    step "2/5 Vos réponses : ouverture vers l'extérieur"
    log_info "Actuellement : site https://${ancien:-?}, $(if [[ -n "$frontal_avant" ]]; then printf 'derrière le relais de la DSI (%s)' "$frontal_avant"; else printf 'sans relais devant (nginx gère HTTPS)'; fi)."
    if [[ ! -v "GARDES[FRONTAL]" ]]; then GARDES[FRONTAL]="$frontal_avant"; fi
    demander_domaine
    demander FRONTAL "Adresse IP du relais (frontal) de la DSI devant ce serveur (aucun = pas de relais : nginx gère HTTPS)" \
        "${GARDES[FRONTAL]}" v_frontal
    if [[ "$PREPARATION" == "1" ]]; then
        demander RESEAU_ADMIN "Réseau d'administration SSH de la DSI, par exemple 192.0.2.0/24 (Entrée = aucun)" "" v_reseaux
        confirmer_reseaux_larges RESEAU_ADMIN "Réseau d'administration SSH de la DSI, par exemple 192.0.2.0/24 (Entrée = aucun)"
        local defaut_pf=non
        if [[ -n "${REP[RESEAU_ADMIN]}" ]]; then defaut_pf=oui; fi
        demander PARE_FEU "Installer le pare-feu (SSH depuis ce réseau seulement, 80 et 443) ? oui/non" "$defaut_pf" valide_oui_non
        if [[ "${REP[PARE_FEU]}" == "oui" && -z "${REP[RESEAU_ADMIN]}" ]]; then
            die "Le pare-feu fermerait SSH à tout le monde : indiquez RESEAU_ADMIN, ou répondez « non » pour PARE_FEU."
        fi
    fi
    demander RESEAU_SUPERVISION "Réseau de la supervision autorisé à lire /sante (Entrée = aucun)" "" v_reseaux
    confirmer_reseaux_larges RESEAU_SUPERVISION "Réseau de la supervision autorisé à lire /sante (Entrée = aucun)"
    if [[ -z "${REP[FRONTAL]}" ]]; then
        demander_certificat
    else
        REP[CERTIFICAT]=frontal
    fi
    demander_signalement
    recapitulatif
    if [[ -n "$ancien" && "${ancien,,}" != "${REP[DOMAINE],,}" ]]; then
        printf '  Nom actuel du site : %s, remplacé par : %s\n' "$ancien" "${REP[DOMAINE]}" >&2
    fi
    if ! meme_liste "$frontal_avant" "${REP[FRONTAL]}"; then
        printf '  Relais de la DSI : %s, remplacé par : %s\n' "${frontal_avant:-aucun}" "${REP[FRONTAL]:-aucun (nginx gère HTTPS)}" >&2
    fi
    printf '\n' >&2
    confirmer "Appliquer ces réglages d'ouverture vers l'extérieur ?"

    step "3/5 Pare-feu"
    if [[ "$PREPARATION" != "1" ]]; then
        log_info "Pare-feu : non modifié (--sans-preparation)."
    elif [[ "${REP[PARE_FEU]}" == "oui" ]]; then
        installer_pare_feu
    else
        if grep -qF "$NFT_MARK" "$NFT_FILE" 2>/dev/null && ! meme_liste "$frontal_avant" "${REP[FRONTAL]}"; then
            log_warn "Le pare-feu écrit par l'assistant est toujours en place et correspond à l'ANCIEN réglage du relais : il peut bloquer le site. Répondez « oui » au pare-feu pour le refaire, ou faites-le adapter par la DSI ($NFT_FILE)."
        else
            log_info "Pare-feu : laissé à la DSI (installation.md, §3)."
        fi
    fi

    step "4/5 Site, nom et certificat"
    if [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then installer_certificat_dsi; fi
    if ! meme_liste "$frontal_avant" "${REP[FRONTAL]}"; then
        ecrire_site_nginx "$release" "${ancien:-${REP[DOMAINE]}}" "${REP[FRONTAL]}"
    fi
    if [[ -n "$ancien" && "${ancien,,}" != "${REP[DOMAINE],,}" ]]; then
        changer_domaine "$ancien" "${REP[DOMAINE]}"
    elif [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then
        nginx -t && systemctl reload nginx
    fi
    if [[ -n "${REP[RESEAU_SUPERVISION]}" && -f "$NGINX_DIR/snippets/resco-locations.inc" ]]; then
        autoriser_supervision "${REP[RESEAU_SUPERVISION]}"
    fi
    enregistrer_signalement
    if [[ "${REP[CERTIFICAT]}" == "letsencrypt" ]]; then
        if installer_letsencrypt; then certificat_definitif_hsts; fi
    elif [[ "${REP[CERTIFICAT]}" == "dsi" || "${REP[CERTIFICAT]}" == "frontal" ]]; then
        # Derrière le relais, c'est lui qui présente le vrai certificat : la durée HSTS courte d'un essai n'a plus lieu
        # d'être.
        certificat_definitif_hsts
    elif [[ "${REP[CERTIFICAT]}" == "temporaire" ]] && certificat_temporaire_en_service "${REP[DOMAINE]}" &&
        ! grep -qE '^RESCO_HSTS_SECONDS=' "$RESCO_ENV_FILE"; then
        set_env_value RESCO_HSTS_SECONDS "$HSTS_COURT"
    fi
    redemarrer_application

    step "5/5 Vérifications"
    set +e
    verifications "$release"
    set -e
    SCRIPT_A_RELANCER="./deploy/regler-ouverture.sh"
    bilan "Ouverture vers l'extérieur réglée"
}

# --- Système seul (système d'exploitation, paquets, Python, base de données, heure, mises à jour) ---

# PAQUETS_SYSTEME : paquets Debian indispensables au site (installés par deploy/install.sh et l'assistant).
PAQUETS_SYSTEME=(python3 python3-venv postgresql nginx curl openssl ca-certificates nftables iproute2 gpg)

# paquet_installe NOM : 0 si le paquet Debian est installé.
paquet_installe() { dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q 'install ok installed'; }

# base_presente : 0 si le rôle et la base PostgreSQL de Rendevo existent (noms lus dans resco.env, sinon « resco »).
base_presente() {
    local base role
    base="$(valeur_reglage RESCO_DB_NAME)"
    role="$(valeur_reglage RESCO_DB_USER)"
    base="${base:-resco}"
    role="${role:-resco}"
    [[ "$base" =~ ^[a-z][a-z0-9_]{1,62}$ && "$role" =~ ^[a-z][a-z0-9_]{1,62}$ ]] || return 1
    [[ "$(pg_admin -d postgres -c "SELECT 1 FROM pg_roles WHERE rolname = '$role'" 2>/dev/null)" == "1" ]] &&
        [[ "$(pg_admin -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$base'" 2>/dev/null)" == "1" ]]
}

partie_systeme() {
    local release paquet manquants="" libre
    release="$(current_release)"
    step "2/5 Vos réponses : système"
    demander SERVEURS_NTP "Serveur(s) de temps de la DSI, séparés par des espaces (Entrée = ceux de Debian)" "" v_ntp
    demander MISES_A_JOUR_AUTO "Mises à jour de sécurité automatiques ? oui/non" "oui" valide_oui_non
    recapitulatif
    printf '  Paquets Debian installés ou complétés : %s\n\n' "${PAQUETS_SYSTEME[*]}" >&2
    confirmer "Préparer le système avec ces réponses ?"

    step "3/5 Paquets Debian (Python, PostgreSQL, nginx, outils)"
    if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq
        apt-get install -y -qq --no-install-recommends "${PAQUETS_SYSTEME[@]}"
    fi
    python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)' ||
        die "Python 3.13 est exigé (les bibliothèques de l'archive sont compilées pour lui). Trouvé : $(python3 --version 2>&1)."
    require_command psql pg_dump pg_restore runuser

    step "4/5 Base de données, heure et mises à jour"
    if [[ "${RESCO_SKIP_APT:-0}" != "1" ]]; then
        systemctl enable --now postgresql
        for _ in $(seq 1 30); do
            if pg_isready -q; then break; fi
            sleep 1
        done
    fi
    if [[ -n "$release" ]]; then systemctl enable --now nginx >/dev/null 2>&1 || true; fi
    preparer_heure
    preparer_mises_a_jour

    step "5/5 Vérifications"
    set +e
    # shellcheck disable=SC1091
    (. /etc/os-release && [[ "${ID:-}" == "debian" && "${VERSION_ID:-}" == "13" ]])
    resultat $? "Système Debian 13 ($(. /etc/os-release 2>/dev/null; printf '%s' "${PRETTY_NAME:-inconnu}"))"
    for paquet in "${PAQUETS_SYSTEME[@]}"; do
        if ! paquet_installe "$paquet"; then manquants+="$paquet "; fi
    done
    egal "$manquants" ""
    resultat $? "Paquets Debian présents : ${manquants:+manquent $manquants}${manquants:-${PAQUETS_SYSTEME[*]}}"
    python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)'
    resultat $? "Python 3.13 ($(python3 --version 2>&1))"
    systemctl is-active --quiet postgresql
    resultat $? "Base de données PostgreSQL en service"
    pg_isready -q
    resultat $? "PostgreSQL accepte les connexions (pg_isready)"
    egal "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)" yes
    resultat $? "Heure synchronisée (NTP)"
    if [[ "${REP[MISES_A_JOUR_AUTO]}" == "oui" ]]; then
        paquet_installe unattended-upgrades && grep -qE 'Unattended-Upgrade[[:space:]]+"1"' /etc/apt/apt.conf.d/20auto-upgrades 2>/dev/null
        resultat $? "Mises à jour de sécurité automatiques"
        grep -qF 'relance_apres_paquets.sh' "$APT_RELANCE_FILE" 2>/dev/null
        resultat $? "Application relancée après les mises à jour des paquets ($APT_RELANCE_FILE)"
    else
        remarque "Mises à jour de sécurité automatiques : non (choisi aux questions)"
    fi
    remarque_redemarrage_serveur
    libre="$(free_mb / 2>/dev/null)"
    [[ "$libre" =~ ^[0-9]+$ ]] && ((libre >= 1024))
    resultat $? "Espace disque libre : ${libre:-?} Mo (au moins 1024 Mo conseillés)"
    if [[ -n "$release" ]]; then
        base_presente
        resultat $? "Base de Rendevo présente (rôle et base PostgreSQL)"
        systemctl is-active --quiet nginx
        resultat $? "Serveur web nginx en service"
        systemctl is-active --quiet resco.service
        resultat $? "Application en service (resco.service)"
        wait_health 5 2 2>/dev/null
        resultat $? "Contrôle de santé /sante (application et pages)"
    else
        remarque "Rendevo n'est pas encore installé : la base et l'application seront créées par l'installation complète (./deploy/assistant.sh)"
    fi
    set -e
    SCRIPT_A_RELANCER="./deploy/regler-systeme.sh"
    bilan_partie "Système prêt pour Rendevo."
}

# --- Programme principal ----------------------------------------------------------------
# derriere_frontal : 0 si le site est publié par le relais de la DSI (réponse FRONTAL, ou, pour --changer-domaine qui ne
# repose pas la question, site nginx en place sans HTTPS).
derriere_frontal() {
    [[ -n "${REP[FRONTAL]:-}" ]] && return 0
    [[ -f "$NGINX_DIR/sites-available/resco" ]] && ! grep -qE '^[[:space:]]*listen[[:space:]]+443' "$NGINX_DIR/sites-available/resco"
}

# bilan TITRE : la fin : vérifications réussies et échecs, puis l'adresse du site. Un échec
# est une vraie panne (un choix fait aux questions n'est qu'une remarque « ! ») : relancer l'assistant, Entrée garde
# chaque réponse. Derrière le relais de la DSI, les informations pour la personne qui le gère viennent juste avant.
bilan() {
    local remarques=""
    if derriere_frontal; then
        afficher_infos_relais "${REP[DOMAINE]}" frontal >&2 || true
        printf '   Pour réafficher ces informations à tout moment, sans rien modifier :  resco-infos-relais\n' >&2
    fi
    if [[ "$RESULTATS_REMARQUES" -gt 0 ]]; then remarques="    Remarques : $RESULTATS_REMARQUES (! ci-dessus)"; fi
    printf '\n  Vérifications réussies : %s    Échecs : %s%s\n' "$RESULTATS_OK" "$RESULTATS_KO" "$remarques" >&2
    if [[ "$RESULTATS_KO" -gt 0 ]]; then
        printf '  Échec (✗ ci-dessus) : relancez %s et corrigez la réponse en cause (Entrée garde les autres).\n' "$SCRIPT_A_RELANCER" >&2
    fi
    printf '\n  %s : https://%s\n' "$1" "${REP[DOMAINE]}" >&2
    printf '  Connexion des agents : https://%s/gestion/connexion\n\n' "${REP[DOMAINE]}" >&2
}

# rappel_connexion_microsoft : la connexion par le compte Microsoft n'est pas réinstallée (son secret n'est jamais
# gardé). Ses réglages, notés en commentaire par deploy/desinstaller.sh, sont affichés avant la suppression du fichier
# des réglages gardés.
rappel_connexion_microsoft() {
    local ligne lignes=()
    while IFS= read -r ligne; do
        if [[ "$ligne" =~ ^#[[:space:]]*(RESCO_OIDC_[A-Z_]+=.*)$ ]]; then lignes+=("${BASH_REMATCH[1]}"); fi
    done <"$RESCO_REGLAGES_GARDES"
    [[ ${#lignes[@]} -gt 0 ]] || return 0
    printf '\nConnexion par le compte Microsoft : pas réinstallée (son secret n%s jamais gardé). La DSI la règle de\n' \
        "'est" >&2
    printf 'nouveau (docs/exploitation/connexion-oidc.md), avec son secret et ces réglages, à noter maintenant :\n' >&2
    printf '    %s\n' "${lignes[@]}" >&2
}

# changer_domaine_seulement : option --changer-domaine (installation existante).
changer_domaine_seulement() {
    local ancien release site="$NGINX_DIR/sites-available/resco"
    release="$(current_release)"
    ancien="$(domaine_configure)"
    [[ -n "$release" && -n "$ancien" ]] ||
        die "Aucune installation trouvée sur ce serveur : lancez d'abord l'installation complète (./deploy/assistant.sh, sans option)."
    step "Changement du nom du site (actuellement : $ancien)"
    demander_domaine
    if [[ "${REP[DOMAINE],,}" == "${ancien,,}" ]]; then
        log_info "Le site porte déjà le nom ${REP[DOMAINE]} : rien à changer."
        return 0
    fi
    if grep -qE '^[[:space:]]*listen[[:space:]]+443' "$site" 2>/dev/null; then
        demander_certificat
    else
        REP[CERTIFICAT]=frontal
    fi
    recapitulatif
    printf '  Nom actuel du site : %s, remplacé par : %s\n\n' "$ancien" "${REP[DOMAINE]}" >&2
    if [[ "$INTERACTIF" == "1" && "${RESCO_ASSUME_YES:-0}" != "1" ]]; then
        ask_yes_no "Changer le nom du site ?" o || die "Changement abandonné : rien n'a été modifié."
    fi
    if [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then installer_certificat_dsi; fi
    changer_domaine "$ancien" "${REP[DOMAINE]}"
    if [[ "${REP[CERTIFICAT]}" == "letsencrypt" ]]; then
        if installer_letsencrypt; then certificat_definitif_hsts; fi
    elif [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then
        certificat_definitif_hsts
    fi
    if [[ "${REP[CERTIFICAT]}" == "temporaire" ]] && certificat_temporaire_en_service "${REP[DOMAINE]}" &&
        ! grep -qE '^RESCO_HSTS_SECONDS=' "$RESCO_ENV_FILE"; then
        set_env_value RESCO_HSTS_SECONDS 300
        load_env_file "$RESCO_ENV_FILE"
        systemctl restart resco.service
        wait_health 30 2 || true
    fi
    step "Vérifications"
    set +e
    verifications "$release"
    set -e
    bilan "Nom du site changé"
}

main() {
    local fichier_reponses="" release journal admins ancien_domaine="" changer_seulement=0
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
            --changer-domaine)
                changer_seulement=1
                shift
                ;;
            --partie)
                PARTIE="${2:-}"
                [[ "$PARTIE" == "annuaire" || "$PARTIE" == "ouverture" || "$PARTIE" == "systeme" ]] ||
                    die "--partie attend annuaire, ouverture ou systeme."
                shift 2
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
    local total=8
    case "$PARTIE" in
        annuaire) total=4 ;;
        ouverture | systeme) total=5 ;;
    esac
    journal="/root/resco-${PARTIE:+regler-$PARTIE}${PARTIE:-assistant}-$(date +%Y%m%d-%H%M%S).log"
    install -m 0600 /dev/null "$journal"
    exec > >(tee -a "$journal") 2> >(tee -a "$journal" >&2)
    log_info "Journal de l'assistant : $journal"

    # =========================================================================
    step "1/$total Contrôles"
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
    log_info "Archive : Rendevo $(tr -d '[:space:]' <"$SRC_DIR/VERSION")"

    # =========================================================================
    if [[ -z "$PARTIE" ]]; then step "2/8 Vos réponses"; fi
    # =========================================================================
    if [[ -n "$fichier_reponses" ]]; then
        lire_reponses "$fichier_reponses"
        log_info "Réponses lues dans $fichier_reponses."
    elif [[ -t 0 ]]; then
        INTERACTIF=1
        log_info "Répondez aux questions (Entrée = valeur entre crochets). Rien n'est modifié avant votre confirmation."
        lire_reglages_gardes
        proposer_reglages_en_place
    else
        die "Pas de terminal pour poser les questions : utilisez --reponses FICHIER (modèle : $0 --modele)."
    fi
    if [[ "$changer_seulement" == "1" ]]; then
        changer_domaine_seulement
        return 0
    fi
    if [[ -n "$PARTIE" ]]; then
        "partie_$PARTIE"
        if [[ -n "$fichier_reponses" ]] && contient_un_secret; then
            log_warn "Supprimez maintenant le fichier de réponses, qui contient un mot de passe : shred -u $fichier_reponses"
        fi
        return 0
    fi
    poser_les_questions
    recapitulatif
    # Relance avec un autre nom : appliqué après l'installation (install.sh garde la configuration existante).
    ancien_domaine="$(domaine_configure)"
    if [[ -n "$ancien_domaine" && "${ancien_domaine,,}" != "${REP[DOMAINE],,}" ]]; then
        printf '  Nom actuel du site : %s, remplacé par : %s\n\n' "$ancien_domaine" "${REP[DOMAINE]}" >&2
    else
        ancien_domaine=""
    fi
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
    local -a options=(--server-name "${REP[DOMAINE]}" --sans-admin --par-assistant)
    if [[ -n "${REP[FRONTAL]}" ]]; then options+=(--frontal "${REP[FRONTAL]}"); fi
    if [[ "$INTERACTIF" != "1" || "${RESCO_ASSUME_YES:-0}" == "1" ]]; then options+=(--oui); fi
    "$DEPLOY_DIR/install.sh" "${options[@]}" </dev/null ||
        die "L'installation s'est arrêtée (message ci-dessus ; journal : $journal). Corrigez la cause, puis relancez l'assistant : ce qui est déjà fait est gardé."
    release="$(current_release)"
    [[ -n "$release" ]] || die "Aucune version en service après l'installation."
    if [[ -n "$ancien_domaine" ]]; then
        changer_domaine "$ancien_domaine" "${REP[DOMAINE]}"
    fi

    # =========================================================================
    step "6/8 Réglages"
    # =========================================================================
    if [[ -n "${REP[SMTP_HOTE]}" ]]; then
        ecrire_reglage RESCO_MAIL_FROM "${REP[MAIL_EXPEDITEUR]}"
        ecrire_reglage RESCO_SMTP_HOST "${REP[SMTP_HOTE]}"
        ecrire_reglage RESCO_SMTP_PORT "${REP[SMTP_PORT]}"
        if [[ -n "${REP[SMTP_UTILISATEUR]}" && -z "${REP[SMTP_MOT_DE_PASSE]}" ]] && mdp_smtp_gardable; then
            log_info "Mot de passe du relais déjà enregistré : gardé."
        elif [[ -n "${REP[SMTP_UTILISATEUR]}" ]]; then
            ecrire_reglage RESCO_SMTP_USER "${REP[SMTP_UTILISATEUR]}"
            ecrire_reglage RESCO_SMTP_PASSWORD "${REP[SMTP_MOT_DE_PASSE]}"
        fi
        log_info "Relais d'envoi enregistré dans $RESCO_ENV_FILE."
    elif [[ -n "$(valeur_reglage RESCO_SMTP_HOST)" ]]; then
        log_info "Relais d'envoi déjà enregistré ($(valeur_reglage RESCO_SMTP_HOST)) : conservé."
    else
        log_warn "Relais d'envoi non renseigné : les e-mails attendent dans la file. Plus tard : installation.md, §5, étape 5."
    fi
    if [[ "${REP[ANNUAIRE]:-non}" == "oui" ]]; then
        if jeton_masque_par_nginx; then
            regler_annuaire "$release"
        else
            log_warn "Connexion par l'annuaire NON réglée : $NGINX_DIR/snippets/resco-http.inc (adapté à la main) ne masque pas, dans le journal de nginx, le jeton du lien d'activation envoyé aux agents. Reportez-y la ligne « mdp_debut » de $release/deploy/nginx/resco-http.inc, puis : nginx -t && systemctl reload nginx, et relancez l'assistant (annuaire-ldap.md, §8, étape 1)."
        fi
    elif [[ -n "$(valeur_reglage RESCO_LDAP_URI)" ]]; then
        log_info "Connexion par l'annuaire déjà réglée ($(valeur_reglage RESCO_LDAP_URI)) : conservée."
    fi
    if [[ "${REP[CERTIFICAT]}" == "temporaire" ]] && certificat_temporaire_en_service "${REP[DOMAINE]}" &&
        ! grep -qE '^RESCO_HSTS_SECONDS=' "$RESCO_ENV_FILE"; then
        # Avec un certificat d'essai, les navigateurs ne « retiennent » HTTPS que 5 minutes (installation.md, §6).
        # Pas à la relance d'un site qui a déjà son vrai certificat (Entrée = « temporaire » à la question).
        set_env_value RESCO_HSTS_SECONDS 300
        log_info "RESCO_HSTS_SECONDS=300 (certificat temporaire) : l'assistant retire cette ligne quand le vrai certificat est posé avec lui (relance, ou --changer-domaine) ; certificat posé à la main : retirez-la, puis systemctl restart resco."
    fi
    recopier_supplements
    enregistrer_alertes
    load_env_file "$RESCO_ENV_FILE"
    systemctl restart resco.service
    wait_health 30 2 || die "L'application ne répond plus après les réglages : journalctl -u resco -n 100 --no-pager"
    enregistrer_contact "$release"
    enregistrer_signalement

    if [[ -n "${REP[RESEAU_SUPERVISION]}" && -f "$NGINX_DIR/snippets/resco-locations.inc" ]]; then
        autoriser_supervision "${REP[RESEAU_SUPERVISION]}"
    fi

    if [[ "${REP[CERTIFICAT]}" == "letsencrypt" ]]; then
        if installer_letsencrypt; then certificat_definitif_hsts; fi
    elif [[ "${REP[CERTIFICAT]}" == "dsi" ]]; then
        certificat_definitif_hsts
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
    admins="$(compter_administrateurs "$release" || true)"
    if [[ "$admins" =~ ^[0-9]+$ && "$admins" != "0" ]]; then
        log_info "$admins administrateur(s) déjà présent(s)."
    elif [[ -n "${REP[ADMIN_EMAIL]:-}" && -t 0 ]]; then
        log_info "Choisissez le mot de passe de ${REP[ADMIN_EMAIL]} : $RESCO_PASSWORD_RULE."
        creer_administrateur "$release" "${REP[ADMIN_EMAIL]}" "${REP[ADMIN_NOM]}" ||
            log_warn "Administrateur NON créé : l'espace de gestion reste fermé. Relancez l'assistant (rien n'est perdu), ou tapez : resco-manage createadmin --email ${REP[ADMIN_EMAIL]} --nom \"${REP[ADMIN_NOM]}\""
    else
        log_info "À faire depuis un terminal : resco-manage createadmin --email prenom.nom@exemple.fr --nom \"Prénom Nom\""
    fi

    # =========================================================================
    step "8/8 Vérifications"
    # =========================================================================
    set +e
    verifications "$release"
    set -e

    if [[ -n "$fichier_reponses" ]] && contient_un_secret; then
        log_warn "Supprimez maintenant le fichier de réponses, qui contient un mot de passe : shred -u $fichier_reponses"
    fi
    if [[ "$GARDES_LUS" == "1" ]]; then
        rappel_connexion_microsoft
        rm -f -- "$RESCO_REGLAGES_GARDES" "$RESCO_ANNUAIRE_GARDEE"
        log_info "Réglages gardés à la désinstallation repris : $RESCO_REGLAGES_GARDES supprimé."
    fi
    bilan "Installation terminée"
}

# Le fichier peut être « sourcé » par les tests (scripts/tests/test_assistant.sh) sans rien lancer.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
