#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# Rendevo — fonctions communes aux scripts d'exploitation
# (backup.sh, restore.sh, deploy/install.sh, upgrade.sh, rollback.sh).
#
# Ce fichier est « sourcé » (. common.sh), jamais exécuté seul. Il ne change aucun
# réglage du shell (pas de « set -e » ici) : c'est le script appelant qui décide.
#
# Pourquoi une bibliothèque : les mêmes gestes (lire /etc/resco/resco.env, lancer une
# commande Django sous l'utilisateur « resco », contrôler /sante, basculer la version
# courante) servent dans plusieurs scripts. Les écrire une seule fois évite qu'ils
# divergent. Tous les messages sont en français.
# =============================================================================

# --- Emplacements (modifiables par variable d'environnement, surtout pour les essais) ---
RESCO_PREFIX="${RESCO_PREFIX:-/opt/resco}"               # code : releases/<version>/ et lien « current »
RESCO_ETC="${RESCO_ETC:-/etc/resco}"                     # configuration
RESCO_ENV_FILE="${RESCO_ENV_FILE:-$RESCO_ETC/resco.env}" # variables d'environnement de l'application
RESCO_DATA="${RESCO_DATA:-/var/lib/resco}"               # données locales (répertoire personnel de « resco »)
RESCO_BACKUP_DIR="${RESCO_BACKUP_DIR:-/var/backups/resco}"
RESCO_USER="${RESCO_USER:-resco}"                        # utilisateur système de l'application
RESCO_PORT="${RESCO_PORT:-8000}"                         # port local de gunicorn (voir resco.service)
RESCO_RELEASES_TO_KEEP="${RESCO_RELEASES_TO_KEEP:-3}"    # nombre de versions conservées sur le disque
# Réglages SANS secret gardés par deploy/desinstaller.sh, proposés par deploy/assistant.sh à la réinstallation, et copie
# du certificat de l'autorité de l'annuaire (le dossier /etc/resco, où il était, est supprimé).
RESCO_REGLAGES_GARDES="${RESCO_REGLAGES_GARDES:-/root/rendevo-reglages-gardes.conf}"
RESCO_ANNUAIRE_GARDEE="${RESCO_ANNUAIRE_GARDEE:-/root/rendevo-annuaire-ca.pem}"

# Dossier racine du code qui contient CE script (archive décompressée ou version installée).
COMMON_SH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC2034  # utilisée par les scripts qui sourcent cette bibliothèque
SRC_DIR="$(cd "$COMMON_SH_DIR/../.." && pwd)"

# --- Messages -----------------------------------------------------------------
# Quand le script tourne sous systemd, un préfixe « <3> » place la ligne au niveau « erreur »
# dans le journal (journalctl -p err), ce qui permet à la supervision de la repérer.
_prefix() {
    if [[ -n "${JOURNAL_STREAM:-}" ]]; then printf '<%s>' "$1"; fi
}

log_info() { printf '%s%s\n' "$(_prefix 6)" "$*" >&2; }
log_warn() { printf '%sATTENTION : %s\n' "$(_prefix 4)" "$*" >&2; }
log_error() { printf '%sERREUR : %s\n' "$(_prefix 3)" "$*" >&2; }

die() {
    log_error "$*"
    exit 1
}

# Étape numérotée d'une procédure, bien visible dans le terminal.
step() { printf '\n%s== %s\n' "$(_prefix 6)" "$*" >&2; }

# --- Contrôles de base ----------------------------------------------------------
require_root() {
    [[ "$(id -u)" -eq 0 ]] || die "Ce script doit être lancé en root : su - (mot de passe root), puis relancez-le."
}

require_command() {
    local cmd
    for cmd in "$@"; do
        command -v "$cmd" >/dev/null 2>&1 || die "La commande « $cmd » est introuvable. Installez le paquet correspondant."
    done
}

# Pose une question à l'opérateur. Renvoie 0 si la réponse est « o » ou « oui ».
# $1 = question, $2 = réponse par défaut (o/n). Sans terminal : refuse (réponse « non »),
# sauf si RESCO_ASSUME_YES=1 (option --oui des scripts).
ask_yes_no() {
    local question="$1" default="${2:-n}" answer prompt
    if [[ "${RESCO_ASSUME_YES:-0}" == "1" ]]; then return 0; fi
    if [[ ! -t 0 ]]; then return 1; fi
    if [[ "$default" == "o" ]]; then prompt="[O/n]"; else prompt="[o/N]"; fi
    read -r -p "$question $prompt " answer || return 1
    answer="${answer,,}"
    if [[ -z "$answer" ]]; then answer="$default"; fi
    [[ "$answer" == "o" || "$answer" == "oui" || "$answer" == "y" || "$answer" == "yes" ]]
}

# --- Fichier de configuration ---------------------------------------------------
# Lit /etc/resco/resco.env (lignes CLE=valeur) et exporte les variables.
# On n'utilise surtout pas « source » : le fichier est destiné à systemd, dont la syntaxe
# diffère de celle de bash (un « $ » ou un « < » dans un mot de passe serait interprété).
# Règles reconnues, identiques à celles de systemd : lignes vides et lignes commençant
# par # ignorées ; valeur éventuellement entre apostrophes ou guillemets ; pas de commentaire
# en fin de ligne.
load_env_file() {
    local file="${1:-$RESCO_ENV_FILE}" line key value
    [[ -r "$file" ]] || die "Fichier de configuration illisible : $file"
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line#"${line%%[![:space:]]*}"}"
        if [[ -z "$line" || "$line" == \#* || "$line" == \;* ]]; then continue; fi
        if [[ "$line" != *=* ]]; then continue; fi
        key="${line%%=*}"
        value="${line#*=}"
        key="${key%"${key##*[![:space:]]}"}"
        if [[ ! "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then continue; fi
        value="${value%"${value##*[![:space:]]}"}"
        if [[ ${#value} -ge 2 && ( ( "$value" == \"*\" ) || ( "$value" == \'*\' ) ) ]]; then
            value="${value:1:${#value}-2}"
        fi
        export "$key=$value"
    done <"$file"
}

# ensure_generated_key NOM : si la valeur de NOM QUE VOIENT systemd et l'application (load_env_file : espaces en tête
# admis, DERNIÈRE ligne retenue) est absente ou vide (guillemets vides compris), inscrit NOM=<64 octets aléatoires>
# dans $RESCO_ENV_FILE (fichier réécrit puis remplacé d'un coup, propriétaire root:resco, droits 0640). Une valeur
# existante n'est JAMAIS modifiée. Ligne NOM en double ou mal formée (indentée, espace avant « = ») : arrêt (die),
# fichier intact, car on ne devine pas laquelle compte (sinon la clé en service pouvait être remplacée ou masquée).
# Code de retour : 0 si une clé vient d'être générée, 1 si elle existait déjà.
# Toute autre erreur ARRÊTE le script (die) sans toucher au fichier : appelée dans un « if », la fonction ne profite
# ni de « set -e » ni du piège ERR, d'où les contrôles explicites de chaque commande.
ensure_generated_key() {
    local name="$1" value tmp key count
    # Valeur EFFECTIVE, lue dans un sous-shell (rien ne change dans l'environnement du script ; « unset » : une valeur
    # déjà exportée par l'appelant ne doit pas compter).
    value="$(unset "$name"; load_env_file "$RESCO_ENV_FILE" >/dev/null 2>&1; printf '%s' "${!name:-}")"
    if [[ -n "$value" ]]; then return 1; fi
    # Avant d'écrire : au plus une ligne « NOM=… », écrite en tête de ligne. Sinon, on ne touche à rien.
    count="$(grep -cE "^[[:space:]]*${name}[[:space:]]*=" "$RESCO_ENV_FILE" || true)"
    if [[ "${count:-0}" -gt 1 ]] || { [[ "${count:-0}" -eq 1 ]] && ! grep -qE "^${name}=" "$RESCO_ENV_FILE"; }; then
        die "Ligne $name en double ou mal formée dans $RESCO_ENV_FILE : gardez-en une seule, écrite « $name=… » en début de ligne, puis relancez. Rien n'a été modifié."
    fi
    key="$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')" && [[ ${#key} -ge 80 ]] ||
        die "Impossible de générer la clé $name : $RESCO_ENV_FILE n'a pas été modifié."
    tmp="$(mktemp "$(dirname "$RESCO_ENV_FILE")/.resco.env.XXXXXX")" ||
        die "Impossible de créer un fichier temporaire à côté de $RESCO_ENV_FILE (disque plein ?) : rien n'a été modifié."
    if ! K="$name" V="$key" awk 'BEGIN { FS = "=" }
        $1 == ENVIRON["K"] { print ENVIRON["K"] "=" ENVIRON["V"]; found = 1; next }
        { print }
        END { if (!found) print ENVIRON["K"] "=" ENVIRON["V"] }' "$RESCO_ENV_FILE" >"$tmp" ||
        ! grep -qxF "${name}=${key}" "$tmp" ||
        [[ "$(grep -cvE "^${name}=" "$tmp")" -ne "$(grep -cvE "^${name}=" "$RESCO_ENV_FILE")" ]] ||
        ! chown root:"$RESCO_USER" "$tmp" || ! chmod 0640 "$tmp"; then
        rm -f -- "$tmp"
        die "Écriture de la clé $name impossible (disque plein ?) : $RESCO_ENV_FILE n'a pas été modifié."
    fi
    mv -f -- "$tmp" "$RESCO_ENV_FILE" || { rm -f -- "$tmp"; die "Remplacement de $RESCO_ENV_FILE impossible."; }
    return 0
}

# set_env_value CLE VALEUR : remplace la ligne CLE=… de /etc/resco/resco.env (ou l'ajoute) sans interpréter la
# valeur, en gardant le propriétaire root:resco et les droits 0640. Utilisée par deploy/install.sh et deploy/assistant.sh.
set_env_value() {
    local tmp
    tmp="$(mktemp "$(dirname "$RESCO_ENV_FILE")/.resco.env.XXXXXX")"
    K="$1" V="$2" awk 'BEGIN { FS = "=" }
        $1 == ENVIRON["K"] { print ENVIRON["K"] "=" ENVIRON["V"]; found = 1; next }
        { print }
        END { if (!found) print ENVIRON["K"] "=" ENVIRON["V"] }' "$RESCO_ENV_FILE" >"$tmp"
    chown root:"$RESCO_USER" "$tmp"
    chmod 0640 "$tmp"
    mv -f -- "$tmp" "$RESCO_ENV_FILE"
}

# --- Adresse des alertes (pannes et sécurité) ---------------------------------------------------------------------
# Une seule question pour les deux réglages RESCO_OPS_ALERT_EMAILS et RESCO_SECURITY_ALERT_EMAILS (supervision.md, §4.2),
# posée par deploy/assistant.sh et, une seule fois, par la mise à jour d'un serveur installé avant la 1.5.0.
QUESTION_ALERTES="Adresse e-mail prévenue des pannes et des alertes de sécurité (plusieurs : séparées par des virgules ; aucun = pas d'adresse)"
# Valeur PROPOSÉE à l'écran seulement, entre crochets : jamais écrite sans la réponse de l'opérateur.
ALERTES_EMAIL_PROPOSEE="dsiinfra@mairie-montlucon.fr"

# adresses_alertes TEXTE : la liste d'adresses, espaces retirés ; retour 1 si une adresse n'est pas valable.
adresses_alertes() {
    local liste="${1//[[:space:]]/}" adresse
    local -a adresses
    [[ -n "$liste" && "$liste" != *, && "$liste" != ,* ]] || return 1
    IFS=, read -r -a adresses <<<"$liste"
    for adresse in "${adresses[@]}"; do
        [[ "$adresse" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ && "$adresse" != *..* ]] || return 1
    done
    printf '%s' "$liste"
}

# alertes_jamais_reglees : 0 si resco.env n'a aucune des deux lignes, même vide (vide = « aucun » déjà répondu).
alertes_jamais_reglees() {
    [[ -r "$RESCO_ENV_FILE" ]] && ! grep -qE '^[[:space:]]*RESCO_(OPS|SECURITY)_ALERT_EMAILS[[:space:]]*=' "$RESCO_ENV_FILE"
}

# demander_alertes : pose la question à l'écran (mise à jour) et affiche la réponse, vide pour « aucun ».
demander_alertes() {
    local reponse
    while true; do
        read -r -p "$QUESTION_ALERTES [$ALERTES_EMAIL_PROPOSEE] : " reponse || return 1
        reponse="${reponse//[[:space:]]/}"
        if [[ "${reponse,,}" == "aucun" ]]; then return 0; fi
        if adresses_alertes "${reponse:-$ALERTES_EMAIL_PROPOSEE}"; then return 0; fi
        log_warn "Adresse e-mail invalide. Exemple : exploitation@ville.fr. Recommencez."
    done
}

# ecrire_alertes LISTE : enregistre la réponse dans les deux réglages (LISTE vide : administrateurs seulement).
ecrire_alertes() {
    set_env_value RESCO_OPS_ALERT_EMAILS "$1"
    set_env_value RESCO_SECURITY_ALERT_EMAILS "$1"
}

# valeurs_env FICHIER CLE… : une ligne « CLE=valeur » par clé, valeur telle que la voient systemd et l'application
# (load_env_file, dans un sous-shell : rien ne change dans l'environnement du script). Absente et vide se valent.
valeurs_env() {
    local file="$1" key
    shift
    (
        set +e
        for key in "$@"; do unset "$key" 2>/dev/null; done
        load_env_file "$file" >/dev/null 2>&1
        for key in "$@"; do printf '%s=%s\n' "$key" "${!key:-}"; done
    )
}

# ranger_fichier_env MODELE : remet $RESCO_ENV_FILE dans l'ordre et la présentation du modèle (deploy/env/resco.env.example),
# comme après une installation neuve, SANS CHANGER AUCUNE VALEUR. Chaque ligne « NOM=… » du modèle reçoit la valeur en
# place (la dernière ligne NOM du fichier, celle que retiennent systemd et l'application), ou garde celle du modèle si le
# fichier n'en avait pas (le modèle n'écrit que des valeurs par défaut, ou rien) ; les réglages absents du modèle suivent,
# à la fin, tels quels ; les commentaires de l'ancien fichier (anciens exemples) sont retirés. Avant de remplacer le
# fichier, chaque réglage de l'ancien fichier est relu dans le nouveau : s'il ne vaut pas exactement ce qu'il valait,
# rien n'est changé.
# Code de retour : 0 fichier remis en ordre ; 2 déjà en ordre ; 1 rien n'a été changé (contrôle ou écriture en échec).
ranger_fichier_env() {
    local modele="$1" tmp keys
    [[ -r "$modele" && -r "$RESCO_ENV_FILE" ]] || return 1
    tmp="$(mktemp "$(dirname "$RESCO_ENV_FILE")/.resco.env.XXXXXX")" || return 1
    # Analyse identique à load_env_file : espaces en tête retirés, lignes « # » et « ; » ignorées, nom valide, espaces
    # avant le « = » retirés ; la valeur est recopiée telle qu'écrite (guillemets compris).
    if ! awk '
        function cle(ligne,   k) {
            sub(/^[ \t]+/, "", ligne)
            if (ligne == "" || ligne ~ /^[#;]/ || index(ligne, "=") == 0) return ""
            k = substr(ligne, 1, index(ligne, "=") - 1)
            sub(/[ \t]+$/, "", k)
            return (k ~ /^[A-Za-z_][A-Za-z0-9_]*$/) ? k : ""
        }
        FNR == NR {
            k = cle($0)
            if (k != "") {
                ligne = $0
                sub(/^[ \t]+/, "", ligne)
                if (!(k in valeur)) ordre[++n] = k
                valeur[k] = substr(ligne, index(ligne, "=") + 1)
            }
            next
        }
        {
            k = cle($0)
            if (k == "") { print; next }
            if (k in valeur) print k "=" valeur[k]; else print
            vu[k] = 1
        }
        END {
            for (i = 1; i <= n; i++) if (!(ordre[i] in vu)) print ordre[i] "=" valeur[ordre[i]]
        }' "$RESCO_ENV_FILE" "$modele" >"$tmp"; then
        rm -f -- "$tmp"
        return 1
    fi
    if cmp -s "$tmp" "$RESCO_ENV_FILE"; then
        rm -f -- "$tmp"
        return 2
    fi
    keys="$(sed -nE 's/^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=.*/\1/p' "$RESCO_ENV_FILE" | sort -u)"
    # shellcheck disable=SC2086 # une clé par mot, voulu
    if [[ "$(valeurs_env "$RESCO_ENV_FILE" $keys)" != "$(valeurs_env "$tmp" $keys)" ]] ||
        ! chown root:"$RESCO_USER" "$tmp" || ! chmod 0640 "$tmp" || ! mv -f -- "$tmp" "$RESCO_ENV_FILE"; then
        rm -f -- "$tmp"
        return 1
    fi
    return 0
}

# Prépare les variables PG* de libpq à partir des réglages de l'application, pour que pg_dump,
# pg_restore et psql se connectent exactement comme Django (socket Unix par défaut).
export_pg_environment() {
    export PGDATABASE="${RESCO_DB_NAME:-resco}"
    export PGUSER="${RESCO_DB_USER:-resco}"
    export PGPORT="${RESCO_DB_PORT:-5432}"
    if [[ -n "${RESCO_DB_HOST:-}" ]]; then export PGHOST="$RESCO_DB_HOST"; else unset PGHOST; fi
    if [[ -n "${RESCO_DB_PASSWORD:-}" ]]; then export PGPASSWORD="$RESCO_DB_PASSWORD"; else unset PGPASSWORD; fi
    # PGHOSTADDR (complément base-distante.conf de la sauvegarde) ne vaut que pour une base désignée par son nom : une
    # valeur restée d'un ancien réglage ne doit pas détourner une base locale ou désignée par son adresse.
    local bare="${RESCO_DB_HOST:-}"
    bare="${bare#[}"
    if [[ -z "$bare" || "$bare" == /* ]] || est_adresse_ip "${bare%]}"; then unset PGHOSTADDR; fi
}

# --- Administration de PostgreSQL ---------------------------------------------------
# Exécute psql avec les droits de super-utilisateur PostgreSQL (compte système « postgres »),
# nécessaire pour créer le rôle et la base. La commande peut être remplacée par la variable
# RESCO_PG_ADMIN_CMD (par exemple « psql -h localhost -U postgres » pour un essai).
pg_admin() {
    local -a cmd
    if [[ -n "${RESCO_PG_ADMIN_CMD:-}" ]]; then
        read -r -a cmd <<<"$RESCO_PG_ADMIN_CMD"
        (cd / && "${cmd[@]}" -X -v ON_ERROR_STOP=1 -tA "$@")
    else
        # runuser conserve l'environnement : sans le nettoyage ci-dessous, psql (lancé en tant que
        # « postgres ») se connecterait comme PGUSER=resco et l'authentification « peer » échouerait.
        (cd / && runuser -u postgres -- env -u PGUSER -u PGDATABASE -u PGPASSWORD -u PGHOST -u PGHOSTADDR psql \
            -X -v ON_ERROR_STOP=1 -tA "$@")
    fi
}

# est_adresse_ip VALEUR : 0 si VALEUR est une adresse IP (IPv4 en chiffres, ou IPv6) et non un nom de domaine.
est_adresse_ip() {
    [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ || "$1" == *:* ]]
}

# adresses_precises "a,b" : 0 si chaque élément (séparés par des virgules, espaces admises autour) est UNE adresse IPv4
# ou IPv6, écrite seule ou suivie de /32 (IPv4) ou /128 (IPv6) : jamais un réseau, ni l'adresse « non spécifiée »
# (0.0.0.0, ::). C'est le relais (frontal) de la DSI : nginx croit l'adresse du visiteur qu'il annonce ; un réseau, à
# plus forte raison 0.0.0.0/0, permettrait à n'importe qui de se faire passer pour une autre adresse (SRV-14). Contrôle
# en bash seul (install.sh l'utilise avant d'installer quoi que ce soit) ; nginx -t vérifie ensuite l'écriture IPv6.
_groupes_ipv6() {  # _groupes_ipv6 PARTIE : nombre de groupes (1 à 4 chiffres hexadécimaux) de PARTIE, ou code 1
    local partie="$1" groupe n=0
    local -a groupes=()
    [[ -n "$partie" ]] || { printf '0'; return 0; }
    IFS=':' read -r -a groupes <<<"$partie"
    [[ "$partie" != :* && "$partie" != *: ]] || return 1
    for groupe in "${groupes[@]}"; do
        [[ "$groupe" =~ ^[0-9A-Fa-f]{1,4}$ ]] || return 1
        n=$((n + 1))
    done
    printf '%s' "$n"
}

adresses_precises() {
    local liste="$1" item octet n=0 gauche droite ng nd
    local -a items=()
    IFS=',' read -r -a items <<<"$liste"
    for item in "${items[@]}"; do
        item="${item#"${item%%[![:space:]]*}"}"
        item="${item%"${item##*[![:space:]]}"}"
        [[ -n "$item" ]] || continue
        n=$((n + 1))
        if [[ "$item" == *.* ]]; then
            item="${item%/32}"
            [[ "$item" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
            for octet in "${BASH_REMATCH[@]:1}"; do
                [[ ! "$octet" =~ ^0[0-9] ]] && ((10#$octet <= 255)) || return 1
            done
            [[ "$item" != "0.0.0.0" ]] || return 1
        else
            item="${item%/128}"
            [[ "$item" =~ ^[0-9A-Fa-f:]+$ && "$item" != *:::* && ! "$item" =~ ^[0:]+$ ]] || return 1
            if [[ "$item" == *::* ]]; then
                gauche="${item%%::*}"
                droite="${item#*::}"
                [[ "$droite" != *::* ]] || return 1  # un seul « :: »
                ng="$(_groupes_ipv6 "$gauche")" && nd="$(_groupes_ipv6 "$droite")" || return 1
                ((ng + nd <= 7)) || return 1
            else
                ng="$(_groupes_ipv6 "$item")" || return 1
                ((ng == 8)) || return 1
            fi
        fi
    done
    ((n > 0))
}

# reglage_a_reprendre NOM : 0 si le réglage NOM de resco.env peut être gardé à la désinstallation et recopié tel quel à
# la réinstallation (« réglage supplémentaire »). Jamais : un secret (mot de passe, clé), un réglage repris par une
# question de l'assistant ou écrit par l'installation (adresse du site, relais d'envoi, annuaire, durée HSTS de l'essai),
# la base de données (créée de nouveau), le dossier des fichiers statiques (propre à la version installée), le mode de
# mise au point, ni la connexion par le compte Microsoft (elle ne marche pas sans son secret : à régler de nouveau à
# la main, connexion-oidc.md).
reglage_a_reprendre() {
    [[ "$1" =~ ^RESCO_[A-Z0-9_]+$ ]] || return 1
    [[ ! "$1" =~ (PASSWORD|SECRET|TOKEN|_KEY$|_KEYS$) ]] || return 1
    case "$1" in
        RESCO_ENV | RESCO_DEBUG | RESCO_SITE_URL | RESCO_ALLOWED_HOSTS | RESCO_MAIL_FROM | RESCO_SMTP_HOST | \
            RESCO_SMTP_PORT | RESCO_SMTP_USER | RESCO_HSTS_SECONDS | RESCO_STATIC_ROOT | RESCO_DB_* | RESCO_LDAP_* | \
            RESCO_OIDC_*)
            return 1
            ;;
    esac
    return 0
}

# Les noms de base et de rôle sont insérés dans des ordres SQL : on n'accepte que des caractères sûrs.
validate_identifier() {
    [[ "$1" =~ ^[a-z][a-z0-9_]{1,62}$ ]] || die "Nom invalide : « $1 » (minuscules, chiffres et _ uniquement)."
}

# --- Exécution sous l'utilisateur de l'application ------------------------------
# Exécute une commande sous l'identité « resco » (nécessaire pour la connexion PostgreSQL par
# socket Unix : le nom du rôle doit être celui de l'utilisateur système). L'environnement est
# transmis tel quel (les secrets ne passent donc jamais par la liste des arguments).
run_as_resco() {
    if [[ "$(id -un)" == "$RESCO_USER" ]]; then
        "$@"
    else
        runuser -u "$RESCO_USER" -- "$@"
    fi
}

# Lance « manage.py <arguments> » d'une version donnée : manage_in <dossier_version> <arguments…>
manage_in() {
    local release="$1"
    shift
    (cd "$release" && run_as_resco env PYTHONDONTWRITEBYTECODE=1 "$release/venv/bin/python" manage.py "$@")
}

# --- Premier administrateur ----------------------------------------------------------
# Règle complète des mots de passe des agents (resco/settings.py, AUTH_PASSWORD_VALIDATORS), dite AVANT la saisie.
RESCO_PASSWORD_RULE="12 caractères au moins, avec au moins trois types parmi minuscules, majuscules, chiffres et symboles ; sans reprendre le nom ni l'adresse e-mail de la personne ; pas un mot de passe courant ni uniquement des chiffres"

# compter_administrateurs VERSION : nombre de comptes administrateurs (rien si la base ne répond pas).
compter_administrateurs() {
    manage_in "$1" shell -c \
        'from core.models import StaffUser; print(StaffUser.objects.filter(role=StaffUser.Role.ADMIN).count())' \
        2>/dev/null | tail -n 1
}

# creer_administrateur VERSION EMAIL NOM : « createadmin » (mot de passe tapé à l'écran, jamais dans un fichier). Si le
# mot de passe est refusé, la raison est affichée et la question reposée : 3 essais en tout. Renvoie 1 si le compte
# n'est pas créé (l'appelant dit comment le créer plus tard).
creer_administrateur() {
    local release="$1" email="$2" nom="$3" essai erreurs
    erreurs="$(mktemp)"
    for essai in 1 2 3; do
        # La saisie du mot de passe passe par le terminal (/dev/tty) : seule la sortie d'erreur est relue ici.
        if manage_in "$release" createadmin --email "$email" --nom "$nom" 2>"$erreurs"; then
            cat "$erreurs" >&2
            rm -f -- "$erreurs"
            return 0
        fi
        sed 's/^CommandError: /ERREUR : /' "$erreurs" >&2
        # Refus qui ne tient pas au mot de passe (compte existant, adresse invalide, nom vide) : inutile de redemander.
        # Messages exacts de createadmin (« Le nom ne peut pas être vide » ne doit pas être pris pour un refus du mot
        # de passe).
        grep -qE 'Mot de passe refusé|ne sont pas identiques|Le mot de passe ne peut pas être vide' "$erreurs" || break
        if [[ "$essai" -lt 3 ]]; then
            log_warn "Mot de passe refusé (raison ci-dessus). Choisissez-en un autre, essai $((essai + 1)) sur 3 : $RESCO_PASSWORD_RULE."
        fi
    done
    rm -f -- "$erreurs"
    return 1
}

# --- Copie des sauvegardes et des clés hors du serveur (scripts/copie_hors_serveur.sh) -------------------------------
# Le témoin derniere-copie-hors-serveur, à côté des sauvegardes, contient la date de la dernière copie (AAAA-MM-JJ),
# ou « dsi » si la DSI copie elle-même les sauvegardes et /etc/resco avec ses outils.
RESCO_OFFSITE_MAX_DAYS="${RESCO_OFFSITE_MAX_DAYS:-8}"
copie_hors_serveur_temoin() { printf '%s' "${RESCO_OFFSITE_MARK:-$RESCO_BACKUP_DIR/derniere-copie-hors-serveur}"; }

# copie_hors_serveur_etat : affiche l'état en quelques mots ; 0 si la copie est à jour (moins de 8 jours, ou DSI).
copie_hors_serveur_etat() {
    local temoin contenu jour depuis
    temoin="$(copie_hors_serveur_temoin)"
    # Fichier du dossier des sauvegardes (au compte de l'application), lu ici par root : seulement un fichier ordinaire,
    # jamais un lien ni un tube, et ses premiers caractères seulement.
    if [[ -L "$temoin" || ! -f "$temoin" || ! -r "$temoin" ]]; then
        printf 'jamais faite'
        return 1
    fi
    contenu="$(timeout 5 head -c 64 -- "$temoin" | tr -d '\0' | head -n 1)"
    if [[ "$contenu" == dsi* ]]; then
        printf 'assurée par la DSI'
        return 0
    fi
    jour="${contenu%% *}"
    depuis="$(date -u -d "$jour" +%s 2>/dev/null)" || { printf 'date illisible'; return 1; }
    printf 'dernière le %s' "$jour"
    (((($(date -u +%s) - depuis) / 86400) <= RESCO_OFFSITE_MAX_DAYS))
}

# environnement_de_serveur : 0 si RESCO_ENV (déjà lu dans resco.env) désigne un serveur : production (valeur absente
# comprise) ou recette. « dev » ou « test » sur un serveur désactiveraient les protections de production (mode de
# débogage par défaut, clé secrète codée en dur, cookies non sécurisés) sans que Django refuse de démarrer (INJ-01).
environnement_de_serveur() { [[ "${RESCO_ENV:-production}" == "production" || "${RESCO_ENV:-production}" == "recette" ]]; }

# --- Relance de l'application après une mise à jour des paquets (SRV-12) --------------------------------------------
APT_RELANCE_FILE="${RESCO_APT_RELANCE_FILE:-/etc/apt/apt.conf.d/85resco-relance}"
# Réglage de Debian qui active les mises à jour automatiques (écrit par l'assistant, ou par la DSI).
APT_AUTO_UPGRADES_FILE="${RESCO_APT_AUTO_FILE:-/etc/apt/apt.conf.d/20auto-upgrades}"

# ecrire_relance_apres_paquets : après chaque installation de paquets (correctifs de la nuit, ou « apt upgrade »), APT
# lance scripts/relance_apres_paquets.sh de la version en service, qui relance resco.service s'il utilise encore des
# fichiers remplacés (SRV-12). Sans cela, un correctif d'OpenSSL ou de Python n'agissait qu'au redémarrage suivant de
# l'application. Le SERVEUR n'est jamais redémarré automatiquement (décision de la DSI) : seulement signalé.
ecrire_relance_apres_paquets() {
    local script="$RESCO_PREFIX/current/scripts/relance_apres_paquets.sh"
    install -d -m 0755 "$(dirname "$APT_RELANCE_FILE")"
    {
        printf '// Écrit par Rendevo (deploy/assistant.sh, deploy/upgrade.sh) : après chaque installation de paquets, relance resco.service\n'
        printf "// s'il utilise encore des fichiers remplacés par la mise à jour. Ne redémarre jamais le serveur.\n"
        printf 'DPkg::Post-Invoke { "if [ -x %s ]; then %s || true; fi"; };\n' "$script" "$script"
    } >"$APT_RELANCE_FILE"
    chmod 0644 "$APT_RELANCE_FILE"
    log_info "Relance automatique de l'application après les mises à jour des paquets : activée (jamais de redémarrage du serveur)."
}

# mises_a_jour_auto_actives : 0 si les correctifs de sécurité de Debian s'installent automatiquement (unattended-upgrades).
mises_a_jour_auto_actives() { grep -qE 'Unattended-Upgrade[[:space:]]+"1"' "$APT_AUTO_UPGRADES_FILE" 2>/dev/null; }

# --- Versions installées ----------------------------------------------------------
current_release() {
    if [[ -L "$RESCO_PREFIX/current" ]]; then readlink -f "$RESCO_PREFIX/current"; fi
}

previous_release() {
    if [[ -L "$RESCO_PREFIX/previous" ]]; then readlink -f "$RESCO_PREFIX/previous"; fi
}

release_version() {
    [[ -r "$1/VERSION" ]] || die "Pas de fichier VERSION dans $1."
    tr -d '[:space:]' <"$1/VERSION"
}

# Une version ne doit contenir que des caractères sûrs : elle sert de nom de dossier.
validate_version() {
    [[ "$1" =~ ^[0-9]+(\.[0-9]+){1,2}([A-Za-z0-9._+-]*)$ ]] || die "Numéro de version invalide : « $1 »."
}

# version_older_than A B : vrai (0) si A est strictement plus ancienne que B, selon SemVer : une version
# candidate passe avant la version finale (0.7.0-rc1 < 0.7.0 < 0.7.1), et ce qui suit « + » (version modifiée
# par la collectivité, par exemple 0.7.0+collectivite.1) ne compte pas dans l'ordre. « sort -V » seul rangeait
# 0.7.0-rc1 APRÈS 0.7.0.
version_older_than() {
    local a="${1%%+*}" b="${2%%+*}" a_base b_base a_pre="" b_pre=""
    a_base="${a%%-*}"
    b_base="${b%%-*}"
    if [[ "$a" == *-* ]]; then a_pre="${a#*-}"; fi
    if [[ "$b" == *-* ]]; then b_pre="${b#*-}"; fi
    if [[ "$a_base" != "$b_base" ]]; then
        [[ "$(printf '%s\n%s\n' "$a_base" "$b_base" | sort -V | head -n 1)" == "$a_base" ]]
        return
    fi
    if [[ -z "$a_pre" ]]; then return 1; fi
    if [[ -z "$b_pre" ]]; then return 0; fi
    [[ "$a_pre" != "$b_pre" && "$(printf '%s\n%s\n' "$a_pre" "$b_pre" | sort -V | head -n 1)" == "$a_pre" ]]
}

# Bascule atomique du lien symbolique : on crée un lien temporaire puis on le renomme
# (rename(2) est atomique) ; il n'existe donc jamais d'instant où « current » est absent.
switch_link() {
    local name="$1" target="$2" tmp
    tmp="$RESCO_PREFIX/.${name}.nouveau.$$"
    ln -sfn "$target" "$tmp"
    mv -T "$tmp" "$RESCO_PREFIX/$name"
}

# Supprime les anciennes versions : on garde la courante, la précédente et les plus récentes.
prune_releases() {
    local keep="${1:-$RESCO_RELEASES_TO_KEEP}" cur prev dir count=0
    cur="$(current_release)"
    prev="$(previous_release)"
    # ls -t : de la plus récente à la plus ancienne.
    while IFS= read -r dir; do
        dir="$RESCO_PREFIX/releases/$dir"
        count=$((count + 1))
        if [[ "$dir" == "$cur" || "$dir" == "$prev" || "$count" -le "$keep" ]]; then continue; fi
        log_info "Suppression de l'ancienne version $dir"
        rm -rf -- "$dir"
    done < <(ls -1t "$RESCO_PREFIX/releases" 2>/dev/null)
}

# --- Contrôle de santé -----------------------------------------------------------
# Interroge /sante directement sur gunicorn (sans passer par nginx), en se faisant passer pour
# une requête HTTPS arrivée par le proxy (sinon Django répondrait par une redirection vers HTTPS)
# et avec un nom de domaine autorisé (sinon Django refuserait la requête).
health_host() {
    local first
    first="$(printf '%s' "${RESCO_ALLOWED_HOSTS:-}" | tr ',' '\n' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' |
        grep -v -e '^$' -e '^\.' -e '^\*' | head -n 1 || true)"
    printf '%s' "${first:-localhost}"
}

# wait_health [nombre_d_essais] [secondes_entre_essais] : renvoie 0 dès que /sante répond 200.
wait_health() {
    local tries="${1:-30}" delay="${2:-2}" i host body
    host="$(health_host)"
    for ((i = 1; i <= tries; i++)); do
        # /sante ne rend aucun gabarit : on contrôle AUSSI une vraie page (confidentialité), qui échoue
        # en 500 si les fichiers statiques sont introuvables (manifeste absent), ce que /sante ne voit pas.
        if body="$(curl -fsS --max-time 5 -H "Host: $host" -H 'X-Forwarded-Proto: https' \
            "http://127.0.0.1:${RESCO_PORT}/sante" 2>/dev/null)" &&
            curl -fsS --max-time 10 -o /dev/null -H "Host: $host" -H 'X-Forwarded-Proto: https' \
                "http://127.0.0.1:${RESCO_PORT}/confidentialite" 2>/dev/null; then
            log_info "Contrôle de santé réussi (service et page rendue) : $body"
            return 0
        fi
        sleep "$delay"
    done
    return 1
}

# --- Migrations de base de données ------------------------------------------------
# Pour chaque application, donne la dernière migration appliquée connue d'une version :
# une ligne « application migration » par application, de la plus ancienne à la plus récente
# dans le plan de Django. Sert à revenir en arrière après un échec (voir upgrade.sh).
migration_leaves() {
    manage_in "$1" showmigrations --plan |
        awk '/^\[X\]/ { split($2, p, "."); leaf[p[1]] = p[2]; order[p[1]] = NR }
             END { for (a in leaf) print order[a], a, leaf[a] }' |
        sort -n | cut -d' ' -f2-
}

# pending_migrations <version> : migrations que cette version connaît et que la base n'a pas encore
# (« application.nom », une par ligne, dans l'ordre du plan) ; rien si la base est à jour pour elle. Sert à
# rollback.sh pour refuser de mettre en service une version plus récente que la base (upgrade.sh fait ce travail).
pending_migrations() {
    manage_in "$1" showmigrations --plan </dev/null | awk '/^\[ \]/ { print $2 }'
}

# migrations_to_undo <version_qui_connait_les_nouvelles_migrations> <fichier_des_feuilles_d_origine>
# Liste (« application migration », de la plus récente à la plus ancienne) les migrations appliquées
# APRÈS l'état décrit par le fichier : ce sont celles qu'il faudrait défaire pour y revenir.
migrations_to_undo() {
    manage_in "$1" showmigrations --plan </dev/null |
        awk -v before="$2" '
            BEGIN { while ((getline line < before) > 0) { split(line, f, " "); leaf[f[1]] = f[2] } }
            /^\[X\]/ {
                split($2, p, "."); app = p[1]; name = p[2]
                if (!(app in leaf)) { undo[++n] = app " " name; next }
                if (seen[app]) { undo[++n] = app " " name }
                if (name == leaf[app]) { seen[app] = 1 }
            }
            END { for (i = n; i >= 1; i--) print undo[i] }'
}

# rollback_targets <version> <fichier_des_feuilles_d_origine> : une ligne « application=cible » par application à
# ramener en arrière, dans l'ordre où reverse_migrations les traite (cible « zero » : application à retirer).
rollback_targets() {
    local release="$1" before_file="$2" after app leaf wanted
    after="$(migration_leaves "$release" | tac)" || return 1
    while read -r app leaf; do
        [[ -n "$app" ]] || continue
        wanted="$(awk -v a="$app" '$1 == a { print $2 }' "$before_file")"
        if [[ "$wanted" == "$leaf" ]]; then continue; fi
        if [[ -z "$wanted" ]]; then wanted="zero"; fi
        printf '%s=%s\n' "$app" "$wanted"
    done <<<"$after"
    return 0
}

# try_rollback_data <version> <fichier_des_feuilles_d_origine> : essai à blanc, SANS RIEN MODIFIER, de tout le retour
# arrière (commande essai_retour_arriere : migrations annulées dans UNE transaction, puis tout est défait). Repère les
# refus dus aux DONNÉES, que sqlmigrate ne voit pas : core 0005 tant qu'un compte est en mode « Compte Microsoft »,
# core 0004 si un secret de double authentification est illisible. Renvoie 1 en cas de refus (message de la commande
# affiché au-dessus), ou si la liste des migrations est illisible (on ne devine pas).
try_rollback_data() {
    local release="$1" before_file="$2" targets pair
    local -a pairs=()
    targets="$(rollback_targets "$release" "$before_file")" || return 1
    while IFS= read -r pair; do
        if [[ -n "$pair" ]]; then pairs+=("$pair"); fi
    done <<<"$targets"
    if [[ ${#pairs[@]} -eq 0 ]]; then return 0; fi
    if ! manage_in "$release" essai_retour_arriere "${pairs[@]}" </dev/null; then
        log_error "Le retour arrière des migrations serait refusé à cause des DONNÉES de la base (message ci-dessus)."
        return 1
    fi
    return 0
}

# check_reversible <version> <fichier_des_feuilles_d_origine> : vérifie, SANS RIEN MODIFIER, que chaque
# migration à défaire sait être défaite (sqlmigrate --backwards échoue pour une migration non réversible),
# puis que les données de la base le permettent (try_rollback_data, essai à blanc).
# Renvoie 1 et nomme la migration fautive ou le refus dans le cas contraire.
check_reversible() {
    local release="$1" before_file="$2" list app name
    list="$(migrations_to_undo "$release" "$before_file")" || return 1
    while read -r app name; do
        [[ -n "$app" ]] || continue
        if ! manage_in "$release" sqlmigrate --backwards "$app" "$name" </dev/null >/dev/null 2>&1; then
            log_error "La migration « $app.$name » n'est pas réversible."
            return 1
        fi
    done <<<"$list"
    try_rollback_data "$release" "$before_file" || return 1
    return 0
}

# reverse_migrations <version_qui_connait_les_nouvelles_migrations> <fichier_des_feuilles_d_origine>
# Annule, avec le code de la version NOUVELLE (seule à savoir défaire ses migrations), les migrations
# ajoutées depuis l'état décrit par le fichier. Renvoie 1 en cas d'échec : l'appelant doit alors décider
# (restauration de la sauvegarde). À faire précéder de check_reversible, qui évite tout changement partiel.
reverse_migrations() {
    local release="$1" before_file="$2" targets pair app wanted
    targets="$(rollback_targets "$release" "$before_file")" || return 1
    while IFS= read -r pair; do
        [[ -n "$pair" ]] || continue
        app="${pair%%=*}"
        wanted="${pair#*=}"
        log_info "Retour en arrière de l'application « $app » jusqu'à « $wanted »"
        if ! manage_in "$release" migrate --noinput "$app" "$wanted" </dev/null; then
            log_error "Migration non réversible ou en échec pour « $app » (cible « $wanted »)."
            return 1
        fi
    done <<<"$targets"
    return 0
}

# --- Espace disque -----------------------------------------------------------------
free_mb() {
    df -Pm "$1" | awk 'NR == 2 { print $4 }'
}
