#!/usr/bin/env bash
# =============================================================================
# selftest.sh : vérifie le banc OpenLDAP avec de vraies requêtes (ldap-utils).
# Sert à la fois de contrôle du banc et de documentation exécutable du
# comportement d'un serveur réel (liaison vide, TLS, verrouillage, groupes...).
#
#   ./selftest.sh        suppose le banc démarré (./start.sh). Code retour 0 si tout est bon.
#
# Les attentes dépendent du mode de liaison du serveur en cours (fichier .etat/mode).
# Avec le certificat sans SAN (fichier .etat/certificat), seuls les contrôles TLS
# de ce certificat sont joués : les outils ldap* refusent alors toute connexion TLS.
# Le test rend l'annuaire dans son état initial (compte vverrou déverrouillé,
# entrée temporaire supprimée).
# =============================================================================
set -uo pipefail
# shellcheck source-path=SCRIPTDIR source=config.sh
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"

export LDAPCONF="$ETAT/ldap.conf"        # TLS_CACERT + TLS_REQCERT demand
S="ldaps://127.0.0.1:$PORT_LDAPS"        # LDAPS
C="ldap://127.0.0.1:$PORT_LDAP"          # clair / StartTLS
MODE="$(cat "$ETAT/mode" 2>/dev/null || echo defaut)"
CERT_ACTUEL="$(cat "$ETAT/certificat" 2>/dev/null || echo normal)"
SANS_SAN="$CERTS/serveur-sans-san.pem"
P="$PEOPLE_DN"
N=0; KO=0

verifie() {  # verifie "libellé" ATTENDU OBTENU
  N=$((N+1))
  if [ "$2" = "$3" ]; then printf 'OK     %s\n' "$1"
  else KO=$((KO+1)); printf 'ECHEC  %s  (attendu : %s ; obtenu : %s)\n' "$1" "$2" "$3"; fi
}
rc() { "$@" >/dev/null 2>&1; echo $?; }                    # code retour seul
bind_rc() { rc ldapwhoami -x -H "$S" -D "$1" -w "$2"; }    # liaison simple en LDAPS
svc() { ldapsearch -x -LLL -H "$S" -D "$SVC_DN" -w "$SVC_PW" "$@" 2>&1; }
admin_mod() { ldapmodify -x -H "$S" -D "$ADMIN_DN" -w "$ADMIN_PW" >/dev/null 2>&1; }   # LDIF lu sur l'entrée standard
# Poignée de main TLS avec openssl (options supplémentaires en arguments) ; sortie complète.
tls() { echo | openssl s_client -connect "127.0.0.1:$PORT_LDAPS" -CAfile "$CERTS/ca.pem" "$@" 2>&1; }
empreinte() { openssl x509 -noout -fingerprint -sha256 2>/dev/null; }   # certificat lu sur l'entrée standard

coherence_doc() {
  echo
  echo "== Cohérence de la documentation"
  for u in "${!MDP[@]}"; do
    grep -qF -- "${MDP[$u]}" "$ICI/users.md" 2>/dev/null || { KO=$((KO+1)); N=$((N+1)); echo "ECHEC  mot de passe de $u absent de users.md"; }
  done
  verifie "users.md cite tous les comptes" 0 "$(for u in "${!MDP[@]}"; do grep -q "\`$u\`" "$ICI/users.md" 2>/dev/null || echo manque; done | wc -l)"
}
bilan() {
  echo
  if [ "$KO" -eq 0 ]; then echo "TOUT EST BON ($N vérifications, mode $MODE, certificat $CERT_ACTUEL)."; else echo "$KO ÉCHEC(S) sur $N vérifications."; fi
  exit $(( KO > 0 ))
}

pid_slapd >/dev/null || { echo "Le banc n'est pas démarré : lancer ./start.sh d'abord." >&2; exit 2; }
echo "Mode du serveur : $MODE ; certificat présenté : $CERT_ACTUEL"

# --- Banc lancé avec LDAP_FIXTURE_CERT=sans-san : contrôles de ce seul certificat ---
if [ "$CERT_ACTUEL" = "sans-san" ]; then
  echo
  echo "== Certificat sans SAN (CN=localhost seul) présenté par le serveur"
  verifie "le serveur présente serveur-sans-san.pem" "$(empreinte < "$SANS_SAN")" "$(tls | empreinte)"
  verifie "aucune extension subjectAltName" 0 "$(tls | openssl x509 -noout -text 2>/dev/null | grep -c 'Subject Alternative Name')"
  verifie "chaîne valide avec l'autorité du banc (seul le nom pose problème)" 1 "$(tls -verify_return_error -x509_strict | grep -c 'Verify return code: 0 (ok)')"
  verifie "(piège P17) openssl accepte « localhost » par repli sur le CN, comme ldap3" 1 "$(tls -verify_hostname localhost -verify_return_error | grep -c 'Verify return code: 0 (ok)')"
  if command -v python3 >/dev/null 2>&1; then
    # Module ssl de Python : il se replie AUSSI sur le CN par défaut
    # (hostname_checks_common_name vaut True). Seul un contrôle explicite du SAN
    # (fait par accounts/directory.py) ou ce réglage à False refuse ce certificat.
    essai_python() {  # essai_python True|False -> accepte | refuse | erreur ...
      python3 -I -c '
import socket, ssl, sys
contexte = ssl.create_default_context(cafile=sys.argv[1])
contexte.hostname_checks_common_name = sys.argv[3] == "True"
try:
    with socket.create_connection(("127.0.0.1", int(sys.argv[2])), timeout=3) as brut:
        with contexte.wrap_socket(brut, server_hostname="localhost"):
            print("accepte")
except ssl.SSLCertVerificationError:
    print("refuse")
except OSError as erreur:
    print("erreur", type(erreur).__name__)
' "$CERTS/ca.pem" "$PORT_LDAPS" "$1"
    }
    verifie "(piège P17) module ssl de Python, réglage par défaut : accepte aussi le CN seul" accepte "$(essai_python True)"
    verifie "module ssl de Python sans repli (hostname_checks_common_name = False) : refuse" refuse "$(essai_python False)"
  fi
  verifie "outils ldap* (TLS_REQCERT demand) : LDAPS refusé" 1 "$([ "$(bind_rc "$SVC_DN" "$SVC_PW")" != 0 ] && echo 1 || echo 0)"
  verifie "liaison en clair (boucle locale) toujours possible" 0 "$(rc ldapwhoami -x -H "$C" -D "$SVC_DN" -w "$SVC_PW")"
  coherence_doc
  bilan
fi

echo
echo "== Liaisons simples (LDAPS, certificat vérifié)"
verifie "bon mot de passe"                       0  "$(bind_rc "uid=cdurand,$P" "${MDP[cdurand]}")"
verifie "mauvais mot de passe -> 49"             49 "$(bind_rc "uid=cdurand,$P" 'mauvais')"
verifie "identifiant inconnu -> 49"              49 "$(bind_rc "uid=inconnu,$P" 'x')"
verifie "mot de passe avec accents"              0  "$(bind_rc "uid=elefevre,$P" "${MDP[elefevre]}")"
if command -v python3 >/dev/null 2>&1; then
  nfd="$(python3 -c 'import sys,unicodedata;sys.stdout.write(unicodedata.normalize("NFD",sys.argv[1]))' "${MDP[elefevre]}")"
  verifie "mêmes accents en forme NFD refusés (octets différents)" 49 "$(bind_rc "uid=elefevre,$P" "$nfd")"
fi
# Le serveur compare des octets : toute transformation du mot de passe (SASLprep de
# ldap3 pour un str : « ² » devient « 2 », l'espace insécable une espace) le rend faux.
verifie "mot de passe avec « ² » et espace insécable (octets exacts)" 0 "$(bind_rc "uid=pspecial,$P" "${MDP[pspecial]}")"
sans_exposant="${MDP[pspecial]//$'\xc2\xb2'/2}"
sans_insecable="${MDP[pspecial]//$'\xc2\xa0'/ }"
saslprep="${sans_exposant//$'\xc2\xa0'/ }"
verifie "  ...« ² » remplacé par « 2 » : refusé (49)" 49 "$(bind_rc "uid=pspecial,$P" "$sans_exposant")"
verifie "  ...espace ordinaire au lieu de l'insécable : refusé (49)" 49 "$(bind_rc "uid=pspecial,$P" "$sans_insecable")"
verifie "  ...forme SASLprep (« Mot22passe Test-2026 ») : refusée (49)" 49 "$(bind_rc "uid=pspecial,$P" "$saslprep")"
verifie "compte désactivé (bon mot de passe) -> 49" 49 "$(bind_rc "uid=pdesactive,$P" "${MDP[pdesactive]}")"

echo
echo "== Liaison avec mot de passe VIDE (le piège)"
case "$MODE" in
  permissif)
    verifie "DN + mot de passe vide : le serveur ACCEPTE (rc 0)" 0 "$(bind_rc "uid=cdurand,$P" '')"
    verifie "  ...mais l'identité obtenue est « anonymous »" "anonymous" "$(ldapwhoami -x -H "$S" -D "uid=cdurand,$P" -w '' 2>&1)"
    ;;
  *)
    verifie "DN + mot de passe vide : refusé (53)" 53 "$(bind_rc "uid=cdurand,$P" '')"
    ;;
esac
case "$MODE" in
  durci) verifie "liaison anonyme (DN vide) refusée (48)" 48 "$(rc ldapwhoami -x -H "$S")" ;;
  *)     verifie "liaison anonyme (DN vide) acceptée (0)" 0  "$(rc ldapwhoami -x -H "$S")" ;;
esac
verifie "DN vide + mot de passe non vide -> 49"  49 "$(bind_rc '' 'quelquechose')"
verifie "recherche anonyme refusée (olcRequires authc)" 1 "$(ldapsearch -x -LLL -H "$S" -b "$BASE_DN" '(uid=cdurand)' dn 2>&1 | grep -c 'authentication required\|disallowed')"

echo
echo "== Compte de service (recherche seule)"
verifie "liaison du compte de service"           0  "$(bind_rc "$SVC_DN" "$SVC_PW")"
sortie="$(svc -b "$P" '(uid=cdurand)' sAMAccountName userPrincipalName userAccountControl memberOf entryUUID)"
verifie "trouve cdurand par uid"                 1  "$(grep -c '^dn: uid=cdurand,' <<<"$sortie")"
verifie "attribut AD simulé sAMAccountName"      "sAMAccountName: cdurand" "$(grep '^sAMAccountName' <<<"$sortie")"
verifie "attribut AD simulé userPrincipalName"   "userPrincipalName: cdurand@resco.local" "$(grep '^userPrincipalName' <<<"$sortie")"
verifie "memberOf : resco-agents"                1  "$(grep -c '^memberOf: cn=resco-agents,' <<<"$sortie")"
verifie "entryUUID présent"                      1  "$(grep -c '^entryUUID: ' <<<"$sortie")"
verifie "userPassword jamais lisible"            0  "$(svc -b "$P" '(uid=cdurand)' userPassword | grep -c '^userPassword')"
verifie "écriture refusée (50)" 50 "$(printf 'dn: uid=cdurand,%s\nchangetype: modify\nreplace: sn\nsn: X\n' "$P" | rc ldapmodify -x -H "$S" -D "$SVC_DN" -w "$SVC_PW")"
verifie "branche ou=policies invisible (32)"     32 "$(rc ldapsearch -x -LLL -H "$S" -D "$SVC_DN" -w "$SVC_PW" -b "ou=policies,$BASE_DN" -s base)"
verifie "désactivé : userAccountControl 514"     "userAccountControl: 514" "$(svc -b "$P" '(uid=pdesactive)' userAccountControl | grep '^userAccountControl')"
verifie "désactivé : verrou serveur visible"     1  "$(svc -b "$P" '(uid=pdesactive)' pwdAccountLockedTime | grep -c '^pwdAccountLockedTime')"

echo
echo "== Groupes (memberOf), homonymes, doublons"
verifie "pspecial : dans resco-agents"           1  "$(svc -b "$P" '(uid=pspecial)' memberOf | grep -c 'resco-agents')"
verifie "hgroupe : hors resco-agents"            0  "$(svc -b "$P" '(uid=hgroupe)' memberOf | grep -c 'resco-agents')"
verifie "hgroupe : dans resco-autres"            1  "$(svc -b "$P" '(uid=hgroupe)' memberOf | grep -c 'resco-autres')"
verifie "groupe imbriqué : memberOf direct seulement (pas resco-agents)" 0 "$(svc -b "$P" '(uid=nimbrique)' memberOf | grep -c 'resco-agents')"
verifie "  ...le sous-groupe lui-même est dans resco-agents" 1 "$(svc -b "$GROUPS_DN" '(cn=resco-musique)' memberOf | grep -c 'resco-agents')"
verifie "deux comptes au même nom (cn=Jean Martin)" 2 "$(svc -b "$P" '(cn=Jean Martin)' dn | grep -c '^dn:')"
verifie "deux comptes au même e-mail"            2  "$(svc -b "$P" '(mail=agenda.partage@resco.test)' dn | grep -c '^dn:')"
verifie "recherche d'e-mail insensible à la casse" 1 "$(svc -b "$P" '(mail=CAMILLE.DURAND@RESCO.TEST)' dn | grep -c '^dn:')"
# (sans -LLL : ldapsearch n'affiche les références que dans ce mode)
verifie "référence (referral) renvoyée mais non suivie" 1 "$(ldapsearch -x -H "$S" -D "$SVC_DN" -w "$SVC_PW" -b "$BASE_DN" -s sub '(uid=cdurand)' dn 2>&1 | grep -c '^ref: ldap://annuaire-inexistant')"

echo
echo "== TLS : le certificat est réellement vérifié"
verifie "LDAPS avec la bonne CA"                 0  "$(bind_rc "$SVC_DN" "$SVC_PW")"
verifie "StartTLS avec la bonne CA"              0  "$(rc ldapwhoami -x -ZZ -H "$C" -D "$SVC_DN" -w "$SVC_PW")"
verifie "LDAPS avec une AUTRE CA : refusé"       1  "$([ "$(LDAPTLS_CACERT="$CERTS/faux-ca.pem" rc ldapwhoami -x -H "$S" -D "$SVC_DN" -w "$SVC_PW")" != 0 ] && echo 1 || echo 0)"
verifie "StartTLS avec une AUTRE CA : refusé"    1  "$([ "$(LDAPTLS_CACERT="$CERTS/faux-ca.pem" rc ldapwhoami -x -ZZ -H "$C" -D "$SVC_DN" -w "$SVC_PW")" != 0 ] && echo 1 || echo 0)"
verifie "LDAPS avec le magasin système : refusé (CA de test inconnue)" 1 "$([ "$(LDAPTLS_CACERT=/etc/ssl/certs/ca-certificates.crt rc ldapwhoami -x -H "$S" -D "$SVC_DN" -w "$SVC_PW")" != 0 ] && echo 1 || echo 0)"
verifie "(contre-exemple) TLS_REQCERT=never accepte n'importe quoi : DANGEREUX" 0 "$(LDAPTLS_CACERT="$CERTS/faux-ca.pem" LDAPTLS_REQCERT=never rc ldapwhoami -x -H "$S" -D "$SVC_DN" -w "$SVC_PW")"
if command -v openssl >/dev/null 2>&1; then
  sortie_ssl="$(echo | openssl s_client -connect "127.0.0.1:$PORT_LDAPS" -CAfile "$CERTS/ca.pem" -verify_hostname autre.example -verify_return_error 2>&1)"
  verifie "nom d'hôte absent du certificat détecté" 1 "$(grep -q 'hostname mismatch' <<<"$sortie_ssl" && echo 1 || echo 0)"
  verifie "certificat présenté : SAN DNS:localhost" 1 "$(tls | openssl x509 -noout -ext subjectAltName 2>/dev/null | grep -c 'DNS:localhost')"
  # Certificat sans SAN, présenté seulement avec LDAP_FIXTURE_CERT=sans-san (voir README).
  verifie "certificat sans SAN : signé par l'autorité du banc (contrôle strict)" 0 "$(rc openssl verify -x509_strict -CAfile "$CERTS/ca.pem" "$SANS_SAN")"
  verifie "certificat sans SAN : aucune extension subjectAltName" 0 "$(openssl x509 -in "$SANS_SAN" -noout -text 2>/dev/null | grep -c 'Subject Alternative Name')"
  verifie "certificat sans SAN : CN=localhost" 1 "$(openssl x509 -in "$SANS_SAN" -noout -subject -nameopt RFC2253 2>/dev/null | grep -c 'CN=localhost')"
fi

echo
echo "== Verrouillage de compte côté annuaire (seuil $SEUIL_VERROUILLAGE) et journal"
for _ in $(seq 1 "$SEUIL_VERROUILLAGE"); do bind_rc "uid=vverrou,$P" faux >/dev/null; done
verifie "après $SEUIL_VERROUILLAGE échecs, même le BON mot de passe est refusé (49)" 49 "$(bind_rc "uid=vverrou,$P" "${MDP[vverrou]}")"
verifie "le verrou est visible par le service (pwdAccountLockedTime)" 1 "$(svc -b "$P" '(uid=vverrou)' pwdAccountLockedTime | grep -c '^pwdAccountLockedTime')"
printf 'dn: uid=vverrou,%s\nchangetype: modify\ndelete: pwdAccountLockedTime\n-\ndelete: pwdFailureTime\n' "$P" | ldapmodify -x -e relax -H "$S" -D "$ADMIN_DN" -w "$ADMIN_PW" >/dev/null 2>&1
verifie "déverrouillage par l'administrateur" 0 "$(bind_rc "uid=vverrou,$P" "${MDP[vverrou]}")"
cible="uid=cible-journal-$$"
bind_rc "$cible,$P" x >/dev/null; sleep 0.2
verifie "chaque liaison est tracée dans slapd.log (preuve d'absence de liaison possible)" 1 "$(grep -c "BIND dn=\"$cible," "$ETAT/slapd.log")"

echo
echo "== Identifiant immuable (entryUUID) : suppression + recréation"
tmp="uid=temporaire,$P"
creer() { printf 'dn: %s\nobjectClass: inetOrgPerson\nuid: temporaire\ncn: Tmp\nsn: Tmp\nmail: tmp@resco.test\n' "$tmp" | ldapadd -x -H "$S" -D "$ADMIN_DN" -w "$ADMIN_PW" >/dev/null 2>&1; }
uuid() { svc -b "$P" '(uid=temp*)' entryUUID | grep '^entryUUID'; }
creer; u1="$(uuid)"
printf 'dn: %s\nchangetype: moddn\nnewrdn: uid=temporaire2\ndeleteoldrdn: 1\n' "$tmp" | admin_mod
u1b="$(svc -b "$P" '(uid=temporaire2)' entryUUID | grep '^entryUUID')"
verifie "renommage (changement de DN) : entryUUID conservé" "$u1" "$u1b"
ldapdelete -x -H "$S" -D "$ADMIN_DN" -w "$ADMIN_PW" "uid=temporaire2,$P" >/dev/null 2>&1
creer; u2="$(uuid)"
verifie "suppression puis recréation : entryUUID DIFFÉRENT" 1 "$([ -n "$u2" ] && [ "$u1" != "$u2" ] && echo 1 || echo 0)"
ldapdelete -x -H "$S" -D "$ADMIN_DN" -w "$ADMIN_PW" "$tmp" >/dev/null 2>&1

echo
echo "== Panne de l'annuaire (processus suspendu, comme une DSI injoignable)"
pid="$(pid_slapd)"
trap 'kill -CONT "$pid" 2>/dev/null' EXIT INT TERM
kill -STOP "$pid"; sleep 0.3
verifie "serveur figé : le client ne répond pas (timeout 3 s -> 124)" 124 "$(timeout 3 ldapwhoami -x -H "$S" -D "$SVC_DN" -w "$SVC_PW" >/dev/null 2>&1; echo $?)"
kill -CONT "$pid"; sleep 0.3
verifie "serveur relancé : de nouveau joignable" 0 "$(bind_rc "$SVC_DN" "$SVC_PW")"

coherence_doc
bilan
