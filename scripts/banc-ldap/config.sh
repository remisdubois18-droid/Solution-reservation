# shellcheck shell=bash
# shellcheck disable=SC2034  # constantes lues par les scripts qui sourcent ce fichier
# =============================================================================
# config.sh : constantes communes du banc d'essai OpenLDAP (TEST UNIQUEMENT).
# Sourcé par start.sh, stop.sh et selftest.sh. Ne rien exécuter ici.
#
# AVERTISSEMENT : tous les mots de passe ci-dessous sont publics, ils servent
# uniquement aux tests automatiques. Le serveur n'écoute QUE sur 127.0.0.1.
# =============================================================================

# Dossier de ce script (chemin réel, sans lien symbolique).
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

# Tout ce que le banc crée (config slapd, base, certificats, journaux, PID)
# vit dans ce seul dossier. Surchargeable pour les tests en parallèle.
ETAT="${LDAP_FIXTURE_ETAT:-$ICI/.etat}"
CERTS="$ETAT/certs"
DATA="$ETAT/data"
CONFIG_D="$ETAT/slapd.d"
MARQUEUR="$ETAT/.banc-ldap-resco"   # garde-fou : stop.sh --purge ne supprime que s'il existe

# Ports élevés (aucun privilège nécessaire), uniquement sur la boucle locale.
PORT_LDAP="${LDAP_FIXTURE_PORT_LDAP:-3389}"     # clair + StartTLS
PORT_LDAPS="${LDAP_FIXTURE_PORT_LDAPS:-3636}"   # LDAPS (TLS direct)

# Mode de liaison : defaut | permissif | durci (voir README, section « Modes »).
MODE_DEMANDE="${LDAP_FIXTURE_MODE:-}"

# Certificat présenté par le serveur : normal (SAN localhost, 127.0.0.1, ::1)
# | sans-san (CN=localhost seul, pour prouver que l'application le refuse).
CERT_DEMANDE="${LDAP_FIXTURE_CERT:-}"

# --- Annuaire ----------------------------------------------------------------
BASE_DN="dc=resco,dc=test"                       # domaine « .test » : réservé (RFC 6761)
PEOPLE_DN="ou=people,$BASE_DN"
GROUPS_DN="ou=groups,$BASE_DN"

ADMIN_DN="cn=admin,$BASE_DN"                     # administrateur de l'annuaire de test
ADMIN_PW="Admin-Test-1"
CONFIG_ADMIN_DN="cn=admin,cn=config"             # administrateur de cn=config
CONFIG_ADMIN_PW="Config-Test-1"

SVC_DN="cn=svc-resco,ou=services,$BASE_DN"       # compte de service : recherche seule
SVC_PW="Svc-Resco-Test-1"

# Mots de passe des comptes de ou=people (source unique : start.sh, selftest.sh et
# users.md doivent concorder ; selftest.sh le vérifie).
declare -A MDP=(
  [cdurand]='Camille-Test-2026'
  [elefevre]='Élodie-Été-Çà-2026'      # accents : é É ç à
  [pdesactive]='Paul-Test-2026'
  [jmartin1]='Martin1-Test-2026'
  [jmartin2]='Martin2-Test-2026'
  [partage1]='Partage1-Test-2026'
  [partage2]='Partage2-Test-2026'
  [hgroupe]='Hugo-Test-2026'
  [nimbrique]='Nadia-Test-2026'
  [aadmin]='Aline-Test-2026'
  [vverrou]='Victor-Test-2026'
  # « ² » (U+00B2) et une espace insécable (U+00A0) entre « passe » et « Test »,
  # écrits en octets UTF-8 pour rester visibles et exacts : « Mot2²passe Test-2026 ».
  # SASLprep (ldap3 avec un mot de passe str) les changerait en « 2 » et en espace.
  [pspecial]=$'Mot2\xc2\xb2passe\xc2\xa0Test-2026'
)

# Seuil de verrouillage simulé (équivalent « Account lockout threshold » d'AD).
SEUIL_VERROUILLAGE=5
DUREE_VERROUILLAGE_S=30

# --- Outils (slapd n'est pas dans le PATH d'un utilisateur Debian ordinaire) ---
trouver_outil() {  # trouver_outil NOM -> chemin, ou vide
  local n="$1" c
  c="$(command -v "$n" 2>/dev/null || true)"
  if [ -z "$c" ]; then
    for d in /usr/sbin /usr/local/sbin /usr/libexec /usr/local/libexec; do
      [ -x "$d/$n" ] && { c="$d/$n"; break; }
    done
  fi
  printf '%s' "$c"
}
SLAPD="$(trouver_outil slapd)"
SLAPADD="$(trouver_outil slapadd)"
SLAPPASSWD="$(trouver_outil slappasswd)"

# Dossier des schémas et des modules (Debian/Ubuntu ; quelques alternatives).
SCHEMA_DIR=""
for d in /etc/ldap/schema /etc/openldap/schema /usr/local/etc/openldap/schema; do
  [ -f "$d/core.ldif" ] && { SCHEMA_DIR="$d"; break; }
done
MODULE_DIR=""
for d in /usr/lib/ldap /usr/lib/openldap /usr/lib64/openldap /usr/lib/x86_64-linux-gnu/openldap; do
  [ -f "$d/memberof.so" ] && { MODULE_DIR="$d"; break; }
done

# --- Fonctions partagées -----------------------------------------------------

# Affiche le PID du slapd de CE banc s'il tourne (et seulement le sien : on
# vérifie la ligne de commande pour ne jamais viser un PID réattribué).
pid_slapd() {
  local pid
  [ -r "$ETAT/slapd.pid" ] || return 1
  pid="$(cat "$ETAT/slapd.pid" 2>/dev/null)" || return 1
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  [ -r "/proc/$pid/cmdline" ] || return 1
  tr '\0' ' ' < "/proc/$pid/cmdline" | grep -qF -- "-F $CONFIG_D " || return 1
  printf '%s' "$pid"
}

# Vrai si quelque chose écoute déjà sur le port TCP donné (boucle locale).
port_occupe() {
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}
