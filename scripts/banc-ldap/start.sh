#!/usr/bin/env bash
# =============================================================================
# start.sh : démarre un VRAI serveur OpenLDAP (slapd) de test, sans privilège.
#
#   ./start.sh            démarre (ou constate qu'il tourne déjà : idempotent)
#   ./start.sh --reset    arrête, efface l'annuaire et la config, redémarre à neuf
#                         (les certificats sont conservés pour garder une CA stable)
#
# Variables facultatives : LDAP_FIXTURE_ETAT, LDAP_FIXTURE_PORT_LDAP,
# LDAP_FIXTURE_PORT_LDAPS, LDAP_FIXTURE_MODE=defaut|permissif|durci,
# LDAP_FIXTURE_CERT=normal|sans-san (certificat présenté par le serveur).
#
# Effets : uniquement dans le dossier d'état (par défaut ./.etat). Rien n'est
# installé, rien n'est écrit ailleurs. Le serveur écoute sur 127.0.0.1 seulement.
# =============================================================================
set -euo pipefail
# shellcheck source-path=SCRIPTDIR source=config.sh
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"

RESET=0
case "${1:-}" in
  "") ;;
  --reset) RESET=1 ;;
  -h|--help) sed -n '2,15p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) echo "Option inconnue : $1 (voir --help)" >&2; exit 2 ;;
esac

die() { echo "ERREUR : $*" >&2; exit 1; }

# --- 1. Prérequis ------------------------------------------------------------
verifier_prerequis() {
  local manque=0
  [ -n "$SLAPD" ]      || { echo "slapd introuvable"; manque=1; }
  [ -n "$SLAPADD" ]    || { echo "slapadd introuvable"; manque=1; }
  [ -n "$SLAPPASSWD" ] || { echo "slappasswd introuvable"; manque=1; }
  for c in ldapsearch ldapadd ldapmodify ldapwhoami openssl base64; do
    command -v "$c" >/dev/null 2>&1 || { echo "$c introuvable"; manque=1; }
  done
  [ -n "$SCHEMA_DIR" ] || { echo "schémas OpenLDAP (core.ldif) introuvables"; manque=1; }
  [ -n "$MODULE_DIR" ] || { echo "modules OpenLDAP (memberof.so) introuvables"; manque=1; }
  if [ "$manque" -ne 0 ]; then
    cat >&2 <<'EOF'

Installer les paquets (une seule fois, en root, hors de ce script) :
  echo "slapd slapd/no_configuration boolean true" | debconf-set-selections
  DEBIAN_FRONTEND=noninteractive apt-get install -y slapd ldap-utils openssl
(la ligne debconf évite la question interactive et la création d'un annuaire système)
EOF
    exit 1
  fi
  case "$MODE_DEMANDE" in ""|defaut|permissif|durci) ;; *) die "LDAP_FIXTURE_MODE doit valoir defaut, permissif ou durci" ;; esac
  case "$CERT_DEMANDE" in ""|normal|sans-san) ;; *) die "LDAP_FIXTURE_CERT doit valoir normal ou sans-san" ;; esac
}
verifier_prerequis

# --- 2. Déjà démarré ? (idempotence) -----------------------------------------
if [ "$RESET" -eq 1 ]; then
  "$ICI/stop.sh" >/dev/null
  rm -rf "$CONFIG_D" "$DATA" "$ETAT/donnees-chargees" "$ETAT/slapd.log" "$ETAT/ldif"
fi

if pid="$(pid_slapd)"; then
  mode_actuel="$(cat "$ETAT/mode" 2>/dev/null || echo defaut)"
  cert_actuel="$(cat "$ETAT/certificat" 2>/dev/null || echo normal)"
  if [ -n "$MODE_DEMANDE" ] && [ "$MODE_DEMANDE" != "$mode_actuel" ]; then
    die "déjà démarré en mode « $mode_actuel » (PID $pid) ; faire ./stop.sh puis relancer avec LDAP_FIXTURE_MODE=$MODE_DEMANDE"
  fi
  if [ -n "$CERT_DEMANDE" ] && [ "$CERT_DEMANDE" != "$cert_actuel" ]; then
    die "déjà démarré avec le certificat « $cert_actuel » (PID $pid) ; faire ./stop.sh puis relancer avec LDAP_FIXTURE_CERT=$CERT_DEMANDE"
  fi
  echo "Déjà démarré (PID $pid, mode $mode_actuel, certificat $cert_actuel) : ldap://127.0.0.1:$PORT_LDAP et ldaps://127.0.0.1:$PORT_LDAPS"
  exit 0
fi
MODE="${MODE_DEMANDE:-defaut}"   # jamais mémorisé d'un démarrage à l'autre : résultats reproductibles
CERT="${CERT_DEMANDE:-normal}"   # idem

for p in "$PORT_LDAP" "$PORT_LDAPS"; do
  if port_occupe "$p"; then
    die "le port $p est déjà utilisé par un autre programme (changer LDAP_FIXTURE_PORT_LDAP / LDAP_FIXTURE_PORT_LDAPS)"
  fi
done

mkdir -p "$ETAT" "$CERTS" "$DATA"
chmod 700 "$ETAT"
echo "banc d'essai LDAP de RESCO ; ne rien mettre d'important ici" > "$MARQUEUR"

# --- 3. Certificats de test (créés une seule fois) ---------------------------
# Python 3.13 vérifie les certificats en mode strict : la CA doit porter
# basicConstraints critique, keyUsage keyCertSign et un identifiant de clé (SKI/AKI).
generer_certificats() {
  [ -s "$CERTS/ca.pem" ] && [ -s "$CERTS/serveur.pem" ] && [ -s "$CERTS/serveur.key" ] && [ -s "$CERTS/faux-ca.pem" ] && return 0
  echo "Génération de l'autorité de certification de test et du certificat serveur..."
  rm -f "$CERTS"/*
  cat > "$CERTS/ca.cnf" <<'EOF'
[req]
distinguished_name = dn
prompt = no
x509_extensions = ext_ca
[dn]
O = RESCO banc d'essai LDAP
CN = RESCO Test CA
[ext_ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
EOF
  openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -config "$CERTS/ca.cnf" \
    -keyout "$CERTS/ca.key" -out "$CERTS/ca.pem" 2>/dev/null
  cat > "$CERTS/serveur.cnf" <<'EOF'
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1,IP:::1
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
EOF
  openssl req -new -newkey rsa:2048 -nodes -subj "/O=RESCO banc d'essai LDAP/CN=localhost" \
    -keyout "$CERTS/serveur.key" -out "$CERTS/serveur.csr" 2>/dev/null
  openssl x509 -req -in "$CERTS/serveur.csr" -CA "$CERTS/ca.pem" -CAkey "$CERTS/ca.key" \
    -CAcreateserial -days 3650 -extfile "$CERTS/serveur.cnf" -out "$CERTS/serveur.pem" 2>/dev/null
  # « Faux » CA : sert à prouver qu'un client refuse un certificat signé par une
  # autre autorité (le client ne fait confiance qu'à celle-ci). Sa clé est jetée.
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$CERTS/ca.cnf" \
    -subj "/O=Autre organisme/CN=Fausse CA de test" \
    -keyout "$CERTS/faux-ca.key" -out "$CERTS/faux-ca.pem" 2>/dev/null
  rm -f "$CERTS/faux-ca.key" "$CERTS/serveur.csr" "$CERTS/ca.srl"
  chmod 600 "$CERTS/ca.key" "$CERTS/serveur.key"
  chmod 644 "$CERTS/ca.pem" "$CERTS/faux-ca.pem" "$CERTS/serveur.pem"
}
generer_certificats

# Certificat serveur SANS SAN (CN=localhost seul), signé par la MÊME autorité.
# ldap3 l'accepte (repli sur le CN, piège P17 de la conception) : il sert à prouver
# que l'application fait elle-même le contrôle du SAN et le refuse. Créé une fois,
# à part, pour ne pas changer l'autorité d'un banc existant.
generer_certificat_sans_san() {
  [ -s "$CERTS/serveur-sans-san.pem" ] && [ -s "$CERTS/serveur-sans-san.key" ] && return 0
  echo "Génération du certificat serveur sans SAN (CN seul)..."
  cat > "$CERTS/serveur-sans-san.cnf" <<'EOF'
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
EOF
  openssl req -new -newkey rsa:2048 -nodes -subj "/O=RESCO banc d'essai LDAP/CN=localhost" \
    -keyout "$CERTS/serveur-sans-san.key" -out "$CERTS/serveur-sans-san.csr" 2>/dev/null
  openssl x509 -req -in "$CERTS/serveur-sans-san.csr" -CA "$CERTS/ca.pem" -CAkey "$CERTS/ca.key" \
    -CAcreateserial -days 3650 -extfile "$CERTS/serveur-sans-san.cnf" -out "$CERTS/serveur-sans-san.pem" 2>/dev/null
  rm -f "$CERTS/serveur-sans-san.csr" "$CERTS/ca.srl"
  chmod 600 "$CERTS/serveur-sans-san.key"
  chmod 644 "$CERTS/serveur-sans-san.pem"
}
generer_certificat_sans_san

# Certificat présenté par slapd (les deux sont toujours générés).
if [ "$CERT" = "sans-san" ]; then
  CERT_SERVEUR="$CERTS/serveur-sans-san.pem"; CLE_SERVEUR="$CERTS/serveur-sans-san.key"
else
  CERT_SERVEUR="$CERTS/serveur.pem"; CLE_SERVEUR="$CERTS/serveur.key"
fi

# Configuration cliente des outils ldap* (ldapsearch, ldapwhoami...) : vérifie
# toujours le certificat. Utilisée avec  LDAPCONF="$ETAT/ldap.conf".
# IMPORTANT : on désigne le serveur par « 127.0.0.1 » et non « localhost ». libldap
# canonise un NOM par DNS inverse (ici « localhost » devient le nom de la machine,
# absent du certificat) et refuse alors la connexion TLS ; une IP littérale est
# vérifiée contre le SAN iPAddress du certificat, sans résolution.
cat > "$ETAT/ldap.conf" <<EOF
URI ldaps://127.0.0.1:$PORT_LDAPS
BASE $BASE_DN
TLS_CACERT $CERTS/ca.pem
TLS_REQCERT demand
EOF
export LDAPCONF="$ETAT/ldap.conf"

# --- 4. Configuration dynamique cn=config (régénérée à chaque démarrage) -----
hash_ssha() { "$SLAPPASSWD" -h '{SSHA}' -s "$1"; }

lignes_mode() {
  case "$MODE" in
    permissif) echo "olcAllows: bind_anon_dn" ;;     # imite les serveurs qui acceptent DN + mot de passe vide
    durci)     echo "olcDisallows: bind_anon" ;;     # refuse toute liaison anonyme / sans authentification
  esac
}

generer_config() {
  rm -rf "$CONFIG_D"; mkdir -p "$CONFIG_D"
  local f="$ETAT/config.ldif"
  cat > "$f" <<EOF
dn: cn=config
objectClass: olcGlobal
cn: config
olcPidFile: $ETAT/slapd.pid
olcArgsFile: $ETAT/slapd.args
olcLogLevel: none
olcToolThreads: 1
olcTLSCACertificateFile: $CERTS/ca.pem
olcTLSCertificateFile: $CERT_SERVEUR
olcTLSCertificateKeyFile: $CLE_SERVEUR
olcTLSProtocolMin: 3.3
olcTLSVerifyClient: never
$(lignes_mode)

dn: cn=module{0},cn=config
objectClass: olcModuleList
cn: module{0}
olcModulePath: $MODULE_DIR
olcModuleLoad: back_mdb
olcModuleLoad: memberof
olcModuleLoad: ppolicy

dn: cn=schema,cn=config
objectClass: olcSchemaConfig
cn: schema

include: file://$SCHEMA_DIR/core.ldif
include: file://$SCHEMA_DIR/cosine.ldif
include: file://$SCHEMA_DIR/inetorgperson.ldif

# Attributs « à la Active Directory ». Les OID des 4 attributs sont ceux d'AD, pour que
# les bibliothèques clientes (ldap3 : formatage de objectGUID par OID) se comportent
# comme face à un vrai AD. Valable pour CE serveur de test local uniquement.
# La classe auxiliaire adSimPerson, elle, porte un OID privé inventé.
dn: cn=resco-adsim,cn=schema,cn=config
objectClass: olcSchemaConfig
cn: resco-adsim
olcAttributeTypes: ( 1.2.840.113556.1.4.221 NAME 'sAMAccountName' DESC 'simule AD' EQUALITY caseIgnoreMatch SUBSTR caseIgnoreSubstringsMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.15{256} SINGLE-VALUE )
olcAttributeTypes: ( 1.2.840.113556.1.4.656 NAME 'userPrincipalName' DESC 'simule AD' EQUALITY caseIgnoreMatch SUBSTR caseIgnoreSubstringsMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.15{1024} SINGLE-VALUE )
olcAttributeTypes: ( 1.2.840.113556.1.4.8 NAME 'userAccountControl' DESC 'simule AD : 512 actif, 514 desactive' EQUALITY integerMatch ORDERING integerOrderingMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.27 SINGLE-VALUE )
olcAttributeTypes: ( 1.2.840.113556.1.4.2 NAME 'objectGUID' DESC 'simule AD : 16 octets' EQUALITY octetStringMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.40 SINGLE-VALUE )
olcObjectClasses: ( 1.3.6.1.4.1.99999.1.10 NAME 'adSimPerson' DESC 'attributs AD simules' SUP top AUXILIARY MAY ( sAMAccountName \$ userPrincipalName \$ userAccountControl \$ objectGUID ) )

dn: olcDatabase={-1}frontend,cn=config
objectClass: olcDatabaseConfig
objectClass: olcFrontendConfig
olcDatabase: {-1}frontend
olcSizeLimit: 500

dn: olcDatabase={0}config,cn=config
objectClass: olcDatabaseConfig
olcDatabase: {0}config
olcRootDN: $CONFIG_ADMIN_DN
olcRootPW: $(hash_ssha "$CONFIG_ADMIN_PW")
olcAccess: {0}to * by * none

dn: olcDatabase={1}mdb,cn=config
objectClass: olcDatabaseConfig
objectClass: olcMdbConfig
olcDatabase: {1}mdb
olcDbDirectory: $DATA
olcSuffix: $BASE_DN
olcRootDN: $ADMIN_DN
olcRootPW: $(hash_ssha "$ADMIN_PW")
olcDbMaxSize: 67108864
olcLastMod: TRUE
olcRequires: authc
olcDbIndex: objectClass eq
olcDbIndex: uid,mail,sAMAccountName,userPrincipalName,cn eq
olcDbIndex: member,memberOf eq
olcDbIndex: entryUUID,entryCSN eq
olcAccess: {0}to dn.base="" by * read
olcAccess: {1}to dn.base="cn=Subschema" by * read
olcAccess: {2}to attrs=userPassword by self =xw by anonymous auth by * none
olcAccess: {3}to dn.subtree="$PEOPLE_DN" by dn.exact="$SVC_DN" read by self read by * none
olcAccess: {4}to dn.subtree="$GROUPS_DN" by dn.exact="$SVC_DN" read by * none
olcAccess: {5}to dn.base="$BASE_DN" by users read by * none
olcAccess: {6}to dn.subtree="ou=externe,$BASE_DN" by users read by * none
olcAccess: {7}to * by * none

dn: olcOverlay={0}memberof,olcDatabase={1}mdb,cn=config
objectClass: olcOverlayConfig
objectClass: olcMemberOf
olcOverlay: {0}memberof
olcMemberOfGroupOC: groupOfNames
olcMemberOfMemberAD: member
olcMemberOfMemberOfAD: memberOf
olcMemberOfRefInt: FALSE

dn: olcOverlay={1}ppolicy,olcDatabase={1}mdb,cn=config
objectClass: olcOverlayConfig
objectClass: olcPPolicyConfig
olcOverlay: {1}ppolicy
olcPPolicyDefault: cn=default,ou=policies,$BASE_DN
olcPPolicyHashCleartext: FALSE
olcPPolicyUseLockout: FALSE
EOF
  "$SLAPADD" -n 0 -F "$CONFIG_D" -l "$f" 2>"$ETAT/slapadd.err" \
    || { cat "$ETAT/slapadd.err" >&2; die "slapadd (cn=config) a échoué"; }
  echo "$MODE" > "$ETAT/mode"
  echo "$CERT" > "$ETAT/certificat"
}
generer_config

# --- 5. Jeu de données (LDIF) ------------------------------------------------
# Écrit « nom: valeur » ou, si la valeur contient autre chose que de l'ASCII
# imprimable (accents), « nom:: valeur-en-base64 » comme l'exige le format LDIF.
attr() {
  if printf '%s' "$2" | LC_ALL=C grep -q '[^ -~]'; then
    echo "$1:: $(printf '%s' "$2" | base64 -w0)"
  else
    echo "$1: $2"
  fi
}
# objectGUID simulé : 16 octets fixes dérivés de l'identifiant (MD5), donc stables.
guid_b64() { printf 'resco-guid:%s' "$1" | openssl md5 -binary | base64 -w0; }

# user_entry SAM PRENOM NOM MAIL MOTDEPASSE UAC [LIGNES-SUPPLEMENTAIRES]
user_entry() {
  local sam="$1" prenom="$2" nom="$3" mail="$4" mdp="$5" uac="$6" extra="${7:-}"
  echo "dn: uid=$sam,$PEOPLE_DN"
  echo "objectClass: top"
  echo "objectClass: inetOrgPerson"
  echo "objectClass: adSimPerson"
  attr uid "$sam"
  attr cn "$prenom $nom"
  attr sn "$nom"
  attr givenName "$prenom"
  attr displayName "$prenom $nom"
  echo "mail: $mail"
  echo "sAMAccountName: $sam"
  echo "userPrincipalName: $sam@resco.local"
  echo "userAccountControl: $uac"
  echo "objectGUID:: $(guid_b64 "$sam")"
  echo "userPassword: $(hash_ssha "$mdp")"
  [ -n "$extra" ] && echo "$extra"
  echo
}
# groupe NOM MEMBRE-DN...
groupe() {
  local nom="$1"; shift
  echo "dn: cn=$nom,$GROUPS_DN"
  echo "objectClass: groupOfNames"
  echo "cn: $nom"
  for m in "$@"; do echo "member: $m"; done
  echo
}
u() { echo "uid=$1,$PEOPLE_DN"; }

generer_annuaire() {
  mkdir -p "$ETAT/ldif"
  {
    cat <<EOF
dn: $BASE_DN
objectClass: top
objectClass: dcObject
objectClass: organization
dc: resco
o: RESCO banc d'essai LDAP

dn: $PEOPLE_DN
objectClass: organizationalUnit
ou: people

dn: $GROUPS_DN
objectClass: organizationalUnit
ou: groups

dn: ou=services,$BASE_DN
objectClass: organizationalUnit
ou: services

dn: ou=policies,$BASE_DN
objectClass: organizationalUnit
ou: policies

# Entrée de type « referral » : un domaine AD en renvoie aussi (partitions DNS,
# Configuration...). Le client NE doit PAS les suivre (il n'y a rien derrière).
dn: ou=externe,$BASE_DN
objectClass: referral
objectClass: extensibleObject
ou: externe
ref: ldap://annuaire-inexistant.invalid:389/ou=people,dc=resco,dc=test

# Politique de mots de passe : simule le verrouillage de compte d'Active Directory.
dn: cn=default,ou=policies,$BASE_DN
objectClass: device
objectClass: pwdPolicy
cn: default
pwdAttribute: userPassword
pwdLockout: TRUE
pwdMaxFailure: $SEUIL_VERROUILLAGE
pwdLockoutDuration: $DUREE_VERROUILLAGE_S
pwdFailureCountInterval: 300

# Compte de service de l'application : lecture/recherche seule (voir olcAccess).
dn: $SVC_DN
objectClass: person
cn: svc-resco
sn: svc-resco
description: Compte de service RESCO (recherche seulement)
userPassword: $(hash_ssha "$SVC_PW")

EOF
    # Comptes « agents ». UAC 512 = actif, 514 = désactivé (valeurs Active Directory).
    user_entry cdurand    Camille Durand      camille.durand@resco.test   "${MDP[cdurand]}"    512
    user_entry elefevre   Élodie  Lefèvre     elodie.lefevre@resco.test   "${MDP[elefevre]}"    512
    user_entry pdesactive Paul    Desactive    paul.desactive@resco.test   "${MDP[pdesactive]}" 514 \
      "pwdAccountLockedTime: 000001010000Z"
    user_entry jmartin1   Jean    Martin       jean.martin@resco.test      "${MDP[jmartin1]}"    512
    user_entry jmartin2   Jean    Martin       jean.martin2@resco.test     "${MDP[jmartin2]}"    512
    user_entry partage1   Pierre  Partage      agenda.partage@resco.test   "${MDP[partage1]}"    512
    user_entry partage2   Sophie  Partage      agenda.partage@resco.test   "${MDP[partage2]}"    512
    user_entry hgroupe    Hugo    Horsgroupe   hugo.horsgroupe@resco.test  "${MDP[hgroupe]}"     512
    user_entry nimbrique  Nadia   Imbriquee    nadia.imbriquee@resco.test  "${MDP[nimbrique]}"   512
    user_entry aadmin     Aline   Admin        aline.admin@resco.test      "${MDP[aadmin]}"      512
    user_entry vverrou    Victor  Verrou       victor.verrou@resco.test    "${MDP[vverrou]}"     512
    user_entry pspecial   Pascal  Spécial      pascal.special@resco.test   "${MDP[pspecial]}"    512

    # Groupes : on crée les sous-groupes avant le groupe parent (overlay memberOf).
    groupe resco-musique "$(u nimbrique)"
    groupe resco-autres  "$(u hgroupe)"
    groupe resco-admins  "$(u aadmin)"
    groupe resco-agents  "$(u cdurand)" "$(u elefevre)" "$(u pdesactive)" "$(u jmartin1)" \
                         "$(u jmartin2)" "$(u partage1)" "$(u partage2)" "$(u vverrou)" \
                         "$(u aadmin)" "$(u pspecial)" "cn=resco-musique,$GROUPS_DN"
  } > "$ETAT/ldif/annuaire.ldif"
}

# --- 6. Lancement de slapd ---------------------------------------------------
lancer_slapd() {
  : > "$ETAT/slapd.log"
  # AppArmor (actif par défaut sur Debian) confine le chemin /usr/sbin/slapd à
  # /etc/ldap, /var/lib/ldap, /var/tmp : un slapd lancé depuis le dépôt serait refusé.
  # Une COPIE du binaire dans le dossier d'état n'est pas visée par ce profil
  # (il s'attache au chemin exact). Copie rafraîchie à chaque démarrage.
  mkdir -p "$ETAT/bin"
  cmp -s "$SLAPD" "$ETAT/bin/slapd" 2>/dev/null || cp -f "$SLAPD" "$ETAT/bin/slapd"
  # ulimit : évite le démarrage très lent/gourmand de slapd quand la limite
  # de fichiers ouverts du conteneur est énorme. setsid : survit à ce script.
  (
    ulimit -n 1024 2>/dev/null || true
    exec setsid nohup "$ETAT/bin/slapd" -F "$CONFIG_D" \
      -h "ldap://127.0.0.1:$PORT_LDAP/ ldaps://127.0.0.1:$PORT_LDAPS/" \
      -d stats >> "$ETAT/slapd.log" 2>&1 < /dev/null
  ) &
  disown 2>/dev/null || true

  for _ in $(seq 1 100); do
    # Sonde : liaison de l'administrateur (réussit même en mode « durci » qui
    # interdit l'anonyme, et même avant le chargement des données).
    if pid_slapd >/dev/null && ldapwhoami -x -H "ldap://127.0.0.1:$PORT_LDAP" -D "$ADMIN_DN" -w "$ADMIN_PW" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.1
  done
  tail -20 "$ETAT/slapd.log" >&2 || true
  die "slapd ne répond pas au bout de 10 s (voir $ETAT/slapd.log)"
}

generer_annuaire
lancer_slapd

# --- 7. Chargement de l'annuaire (une fois, par StartTLS : test TLS au passage) --
# On charge EN LIGNE (et non avec slapadd) pour que l'overlay memberOf calcule
# les appartenances aux groupes. -M : nécessaire pour l'entrée « referral ».
# Avec le certificat sans SAN, les outils ldap* refusent TLS (127.0.0.1 n'y figure
# pas) : le chargement se fait alors en clair, sur la boucle locale uniquement.
tls_chargement=(-ZZ)
[ "$CERT" = "sans-san" ] && tls_chargement=()
if [ ! -f "$ETAT/donnees-chargees" ]; then
  if ! ldapadd -x "${tls_chargement[@]}" -H "ldap://127.0.0.1:$PORT_LDAP" -D "$ADMIN_DN" -w "$ADMIN_PW" -M \
        -f "$ETAT/ldif/annuaire.ldif" > "$ETAT/ldapadd.log" 2>&1; then
    tail -15 "$ETAT/ldapadd.log" >&2
    "$ICI/stop.sh" >/dev/null || true
    die "chargement de l'annuaire impossible (voir $ETAT/ldapadd.log)"
  fi
  date -u +%FT%TZ > "$ETAT/donnees-chargees"
fi

cat <<EOF
Banc OpenLDAP prêt (PID $(pid_slapd), mode $MODE, certificat $CERT, $("$SLAPD" -VV 2>&1 | grep -o 'slapd [0-9.]*' | head -1)).
  Clair/StartTLS : ldap://127.0.0.1:$PORT_LDAP        LDAPS : ldaps://127.0.0.1:$PORT_LDAPS
  Base           : $BASE_DN        Branche agents : $PEOPLE_DN
  Compte service : $SVC_DN
  Autorité (CA)  : $CERTS/ca.pem   (fausse CA de test : $CERTS/faux-ca.pem)
  Certificat     : $CERT_SERVEUR
  Journal slapd  : $ETAT/slapd.log
  Comptes/mots de passe : voir users.md.   Arrêt : $ICI/stop.sh
EOF
