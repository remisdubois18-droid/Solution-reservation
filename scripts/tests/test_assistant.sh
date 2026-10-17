#!/usr/bin/env bash
# =============================================================================
# Test de l'assistant d'installation (deploy/assistant.sh), fonction par fonction : rien n'est installé, aucun
# service n'est touché. Les fonctions sont chargées en « sourçant » le script (son programme principal ne se lance
# pas dans ce cas).
#
# Vérifié : fichier de réponses (modèle, clés inconnues, droits du fichier qui contient un mot de passe), contrôles des
# réponses, mot de passe du relais relu À L'IDENTIQUE après écriture dans resco.env, pare-feu (accès SSH limité au
# réseau d'administration ; avec un frontal, port 80 réservé au frontal), fichier de pare-feu de la DSI jamais remplacé,
# autorisation de la supervision dans le bloc /sante seulement, passage au certificat Let's Encrypt, contrôle du
# certificat de la DSI, liste des ports ouverts.
# Avec nginx et nft installés, les fichiers produits sont aussi validés par eux (sinon ces contrôles sont signalés
# « ignoré »).
#
# Prérequis : bash, coreutils, python3, openssl, être root (écriture de resco.env en root:root). Ni réseau, ni base.
# Usage :  sudo scripts/tests/test_assistant.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») et commandes passées entre apostrophes à « bash -c » :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (écriture de resco.env avec son propriétaire)."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()      { echo "  ✓ $*"; }
fail()    { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }
ignore()  { echo "  - ignoré : $*"; }

# run 'code' : exécute du code bash avec les fonctions de l'assistant chargées ; RC = code de retour, OUT = sortie.
run() {
    OUT="$(RESCO_ENV_FILE="$WORK/resco.env" RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"; set +e; eval "$2"' _ "$REPO" "$1" 2>&1)"
    RC=$?
}
# yes_no 'code' : 0 si le code réussit.
yes_no() { run "$1"; [[ "$RC" -eq 0 ]]; }

echo "== 1. Fichier de réponses"
"$REPO/deploy/assistant.sh" --modele >"$WORK/modele.conf"
OUT="$(WORK_MODELE="$WORK/modele.conf" RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$WORK_MODELE"; for c in "${REPONSE_CLES[@]}"; do [[ -v "REP[$c]" ]] || echo "absente:$c"; done; printf "%s|%s" "${REP[DOMAINE]}" "${REP[MAIL_EXPEDITEUR]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == "reservation.exemple.fr|Conservatoire de Montluçon <ne-pas-repondre@reservation.exemple.fr>" ]] && ok "le modèle se relit, toutes les clés y figurent" || fail "modèle : $OUT"

printf 'DOMAINE=rdv.ville.fr\r\n  # commentaire\r\nSMTP_HOTE = "relais.ville.fr"\nADMIN_NOM='"'"'Camille Durand'"'"'\n' >"$WORK/r1.conf"
OUT="$(F="$WORK/r1.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"; printf "%s|%s|%s" "${REP[DOMAINE]}" "${REP[SMTP_HOTE]}" "${REP[ADMIN_NOM]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == "rdv.ville.fr|relais.ville.fr|Camille Durand" ]] && ok "fins de ligne Windows, espaces et guillemets" || fail "lecture : $OUT"

printf 'DOMAINE=rdv.ville.fr\nDOMAIN=faute\n' >"$WORK/r2.conf"
OUT="$(F="$WORK/r2.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"' _ "$REPO" 2>&1)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"ligne 2"*"DOMAIN"* ]] && ok "clé inconnue : arrêt avec le numéro de ligne" || fail "clé inconnue acceptée ($RC) : $OUT"

printf 'DOMAINE\n' >"$WORK/r3.conf"
OUT="$(F="$WORK/r3.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"' _ "$REPO" 2>&1)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"ligne 1"* ]] && ok "ligne sans « = » refusée" || fail "ligne sans = acceptée"

printf 'DOMAINE=rdv.ville.fr\nSMTP_MOT_DE_PASSE=secret\n' >"$WORK/r4.conf"
chmod 0644 "$WORK/r4.conf"
OUT="$(F="$WORK/r4.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"' _ "$REPO" 2>&1)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"chmod 600"* ]] && ok "mot de passe dans un fichier lisible par tous : refusé" || fail "fichier 0644 accepté"
chmod 0600 "$WORK/r4.conf"
OUT="$(F="$WORK/r4.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"' _ "$REPO" 2>&1)"; RC=$?
[[ "$RC" -eq 0 ]] && ok "même fichier en 0600 : accepté" || fail "fichier 0600 refusé : $OUT"

printf 'DOMAINE=rdv.ville.fr\nPARE_FEU=oui\nRESEAU_ADMIN=\n' >"$WORK/r5.conf"
OUT="$(F="$WORK/r5.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=1; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"RESEAU_ADMIN"* ]] && ok "pare-feu sans réseau d'administration : refusé (SSH serait fermé)" || fail "pare-feu sans RESEAU_ADMIN accepté : $OUT"

printf 'DOMAINE=rdv.ville.fr\nCERTIFICAT=autre\n' >"$WORK/r6.conf"
OUT="$(F="$WORK/r6.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"CERTIFICAT"* ]] && ok "réponse invalide sans terminal : arrêt qui nomme la clé" || fail "réponse invalide acceptée : $OUT"

printf 'DOMAINE=rdv.ville.fr\nFRONTAL=192.0.2.10\nSMTP_HOTE=\nADMIN_EMAIL=\nRESEAU_SUPERVISION=\n' >"$WORK/r7.conf"
OUT="$(F="$WORK/r7.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions; printf "%s" "${REP[CERTIFICAT]}"' _ "$REPO" 2>/dev/null </dev/null)"; RC=$?
[[ "$RC" -eq 0 && "$OUT" == "frontal" ]] && ok "avec un frontal, aucune question de certificat" || fail "frontal : $RC $OUT"

echo "== 2. Contrôle des réponses"
for v in rdv.ville.fr reservation.montlucon.fr a-b.c.fr; do yes_no "valide_domaine '$v'" && ok "domaine « $v »" || fail "domaine « $v » refusé"; done
for v in localhost "rdv ville.fr" "-rdv.fr" "rdv.ville.fr/" "rdv..fr" ""; do yes_no "valide_domaine '$v'" && fail "domaine « $v » accepté" || ok "domaine « $v » refusé"; done
for v in 587 465 0587; do yes_no "valide_port '$v'" && ok "port $v" || fail "port $v refusé"; done
for v in 0 70000 abc ""; do yes_no "valide_port '$v'" && fail "port « $v » accepté" || ok "port « $v » refusé"; done
for v in "192.0.2.0/24" "192.0.2.7" "2001:db8::/32" "192.0.2.0/24, 198.51.100.0/24"; do yes_no "reseaux_valides '$v'" && ok "réseau « $v »" || fail "réseau « $v » refusé"; done
for v in "192.0.2.0/33" "bastion" "192.0.2.300" ","; do yes_no "reseaux_valides '$v'" && fail "réseau « $v » accepté" || ok "réseau « $v » refusé"; done
for v in "ne-pas-repondre@rdv.ville.fr" "Conservatoire de Montluçon <ne-pas-repondre@rdv.ville.fr>"; do yes_no "valide_expediteur '$v'" && ok "expéditeur « $v »" || fail "expéditeur « $v » refusé"; done
for v in "Conservatoire" "Nom <pas-une-adresse>"; do yes_no "valide_expediteur '$v'" && fail "expéditeur « $v » accepté" || ok "expéditeur « $v » refusé"; done
for v in relais relais.ville.fr 192.0.2.25; do yes_no "valide_hote '$v'" && ok "relais « $v »" || fail "relais « $v » refusé"; done
yes_no 'adresse_dans_reseaux 192.0.2.44 "198.51.100.0/24,192.0.2.0/24"' && ok "adresse dans le réseau d'administration" || fail "adresse non reconnue"
yes_no 'adresse_dans_reseaux 203.0.113.5 "192.0.2.0/24"' && fail "adresse hors réseau acceptée" || ok "adresse hors réseau détectée"
yes_no 'adresse_dans_reseaux ::ffff:192.0.2.44 "192.0.2.0/24"' && ok "adresse IPv4 écrite en IPv6 reconnue" || fail "::ffff:192.0.2.44 non reconnue"
yes_no 'adresse_dans_reseaux "" "192.0.2.0/24"' && fail "adresse vide acceptée" || ok "adresse vide refusée"

echo "== 3. Mot de passe du relais : relu à l'identique par load_env_file (même règle que systemd)"
roundtrip() {
    printf 'RESCO_ENV=production\n' >"$WORK/resco.env"
    PASS="$1" RESCO_ENV_FILE="$WORK/resco.env" RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"; ecrire_reglage RESCO_SMTP_PASSWORD "$PASS"; unset RESCO_SMTP_PASSWORD; load_env_file "$RESCO_ENV_FILE"; printf "%s" "$RESCO_SMTP_PASSWORD"' _ "$REPO" 2>&1
}
for pass in 'simple' 'p@$$ w<o>rd!#' 'a\b\c' '"commence par un guillemet' "'commence par une apostrophe" ' espaces autour ' "l'apostrophe au milieu" 'fin="égal"'; do
    got="$(roundtrip "$pass")"
    [[ "$got" == "$pass" ]] && ok "« $pass »" || fail "« $pass » relu « $got »"
done
[[ "$(stat -c '%a %U' "$WORK/resco.env")" == "640 root" ]] && ok "resco.env reste en 0640" || fail "droits $(stat -c '%a %U' "$WORK/resco.env")"
for pass in "barre\\oblique et l'apostrophe" "'apostrophe en tête et \" guillemet" $'deux\nlignes'; do
    export VALEUR="$pass"
    yes_no 'valeur_env "$VALEUR"' && fail "valeur impossible acceptée : « $pass »" || ok "valeur impossible à relire refusée dès la question"
done

echo "== 4. Pare-feu"
run 'rendu_nftables "192.0.2.0/24,2001:db8::/32" "" "80, 443"'
printf '%s\n' "$OUT" >"$WORK/nft-standard.conf"
grep -qx '        tcp dport 22 ip saddr { 192.0.2.0/24 } accept' "$WORK/nft-standard.conf" &&
    grep -qx '        tcp dport 22 ip6 saddr { 2001:db8::/32 } accept' "$WORK/nft-standard.conf" &&
    [[ "$(grep -c 'dport 22' "$WORK/nft-standard.conf")" -eq 2 ]] && ok "SSH seulement depuis le réseau d'administration (IPv4 et IPv6)" || fail "règles SSH : $OUT"
grep -qx '        tcp dport { 80, 443 } accept' "$WORK/nft-standard.conf" && grep -q 'policy drop' "$WORK/nft-standard.conf" &&
    ok "80 et 443 ouverts, le reste refusé" || fail "règles du site"
run 'rendu_nftables "192.0.2.0/24" "192.0.2.10,198.51.100.0/24" "80"'
printf '%s\n' "$OUT" >"$WORK/nft-frontal.conf"
grep -qx '        tcp dport { 80 } ip saddr { 192.0.2.10/32, 198.51.100.0/24 } accept' "$WORK/nft-frontal.conf" &&
    ! grep -qE 'dport.*443' "$WORK/nft-frontal.conf" && ok "frontal : port 80 réservé au frontal et à la supervision, pas de 443" || fail "frontal : $OUT"
if command -v nft >/dev/null && nft -c -f "$WORK/nft-standard.conf" >/dev/null 2>&1; then
    nft -c -f "$WORK/nft-frontal.conf" >/dev/null 2>&1 && ok "nft valide les deux fichiers" || fail "nft refuse le fichier du mode frontal"
else
    if command -v nft >/dev/null && nft -c -f "$WORK/nft-standard.conf" 2>&1 | grep -qiE 'operation not permitted|permission'; then
        ignore "nft n'a pas les droits réseau dans ce conteneur"
    elif command -v nft >/dev/null; then
        fail "nft refuse le fichier : $(nft -c -f "$WORK/nft-standard.conf" 2>&1 | head -3)"
    else
        ignore "nft n'est pas installé"
    fi
fi
printf '#!/usr/sbin/nft -f\n\nflush ruleset\n\ntable inet filter {\n\tchain input {\n\t\ttype filter hook input priority filter;\n\t}\n\tchain forward {\n\t\ttype filter hook forward priority filter;\n\t}\n\tchain output {\n\t\ttype filter hook output priority filter;\n\t}\n}\n' >"$WORK/nft-debian.conf"
yes_no "nft_remplacable '$WORK/nft-debian.conf'" && ok "fichier livré par Debian (sans règle) : remplaçable" || fail "fichier Debian jugé non remplaçable"
yes_no "nft_remplacable '$WORK/nft-standard.conf'" && ok "fichier écrit par l'assistant : remplaçable (relance)" || fail "fichier de l'assistant jugé non remplaçable"
printf 'table inet filter {\n chain input {\n  type filter hook input priority 0; policy drop;\n  tcp dport 22 accept\n }\n}\n' >"$WORK/nft-dsi.conf"
yes_no "nft_remplacable '$WORK/nft-dsi.conf'" && fail "pare-feu de la DSI jugé remplaçable" || ok "pare-feu de la DSI : jamais remplacé"
yes_no "nft_remplacable '$WORK/absent.conf'" && ok "fichier absent : écrit" || fail "fichier absent refusé"

echo "== 5. Supervision de /sante"
cp "$REPO/deploy/nginx/resco-locations.inc" "$WORK/resco-locations.inc"
run "ajouter_supervision '$WORK/resco-locations.inc' '192.0.2.0/24, 2001:db8::/32'"
[[ "$RC" -eq 0 ]] || fail "ajouter_supervision : $OUT"
bloc="$(awk '/location = \/sante/,/^}/' "$WORK/resco-locations.inc")"
grep -q 'allow 192.0.2.0/24;' <<<"$bloc" && grep -q 'allow 2001:db8::/32;' <<<"$bloc" &&
    [[ "$(grep -n '^ *allow 192.0.2.0/24;' <<<"$bloc" | cut -d: -f1)" -lt "$(grep -n 'deny all;' <<<"$bloc" | cut -d: -f1)" ]] &&
    ok "réseaux autorisés dans le bloc /sante, avant « deny all »" || fail "bloc /sante : $bloc"
[[ "$(grep -c '^ *allow 192.0.2.0/24;' "$WORK/resco-locations.inc")" -eq 1 ]] && ok "aucun autre emplacement modifié" || fail "ajout hors du bloc /sante"
diff <(grep -v 'deploy/assistant.sh' "$WORK/resco-locations.inc") "$REPO/deploy/nginx/resco-locations.inc" >/dev/null &&
    ok "seules les lignes ajoutées diffèrent du modèle" || fail "le reste du fichier a changé"
cp "$WORK/resco-locations.inc" "$WORK/une-fois.inc"
run "ajouter_supervision '$WORK/resco-locations.inc' '192.0.2.0/24'"
cmp -s "$WORK/resco-locations.inc" "$WORK/une-fois.inc" && ok "relance : pas de doublon" || fail "doublon après relance"
if command -v nginx >/dev/null; then
    mkdir -p "$WORK/nginx/logs"
    sed "s#/var/log/nginx/#$WORK/nginx/logs/#g" "$REPO/deploy/nginx/resco-http.inc" >"$WORK/nginx/resco-http.inc"
    sed "s#/var/log/nginx/#$WORK/nginx/logs/#g" "$WORK/resco-locations.inc" >"$WORK/nginx/resco-locations.inc"
    printf 'pid %s/nginx.pid;\nerror_log %s/logs/e.log;\nevents { worker_connections 16; }\nhttp {\n  include %s/resco-http.inc;\n  server {\n    listen 127.0.0.1:18089;\n    set $resco_proto http;\n    include %s/resco-locations.inc;\n  }\n}\n' \
        "$WORK/nginx" "$WORK/nginx" "$WORK/nginx" "$WORK/nginx" >"$WORK/nginx/nginx.conf"
    nginx -t -p "$WORK/nginx" -c "$WORK/nginx/nginx.conf" >/dev/null 2>&1 && ok "nginx accepte le fichier modifié" ||
        fail "nginx refuse : $(nginx -t -p "$WORK/nginx" -c "$WORK/nginx/nginx.conf" 2>&1 | tail -2)"
else
    ignore "nginx n'est pas installé"
fi

echo "== 6. Certificats"
sed 's/reservation\.exemple\.fr/rdv.ville.fr/g' "$REPO/deploy/nginx/resco.conf" >"$WORK/site.conf"
run "site_vers_letsencrypt '$WORK/site.conf' rdv.ville.fr"
grep -qx '    ssl_certificate     /etc/letsencrypt/live/rdv.ville.fr/fullchain.pem;' "$WORK/site.conf" &&
    grep -qx '    ssl_certificate_key /etc/letsencrypt/live/rdv.ville.fr/privkey.pem;' "$WORK/site.conf" &&
    ! grep -qE '^ *ssl_certificate.*/etc/ssl/resco' "$WORK/site.conf" && ok "nginx pointe vers le certificat Let's Encrypt (certificat et clé)" ||
    fail "lignes ssl_certificate : $(grep ssl_certificate "$WORK/site.conf")"
new_cert() { openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$1" -addext "subjectAltName=DNS:$1" -keyout "$2.key" -out "$2.pem" 2>/dev/null; }
new_cert rdv.ville.fr "$WORK/bon"
new_cert rdv.ville.fr "$WORK/autre"
new_cert ailleurs.fr "$WORK/ailleurs"
yes_no "verifier_certificat '$WORK/bon.pem' '$WORK/bon.key' rdv.ville.fr" && ok "certificat de la DSI correct : accepté" || fail "certificat correct refusé : $OUT"
yes_no "verifier_certificat '$WORK/bon.pem' '$WORK/autre.key' rdv.ville.fr" && fail "clé d'un autre certificat acceptée" || ok "clé qui ne correspond pas : refusée"
yes_no "verifier_certificat '$WORK/ailleurs.pem' '$WORK/ailleurs.key' rdv.ville.fr" && fail "certificat d'un autre nom accepté" || ok "certificat d'un autre nom : refusé"
yes_no "verifier_certificat '$WORK/bon.key' '$WORK/bon.key' rdv.ville.fr" && fail "clé fournie à la place du certificat acceptée" || ok "fichiers inversés : refusés"

echo "== 7. Ports ouverts sur le réseau"
mkdir -p "$WORK/bin"
cat >"$WORK/bin/ss" <<'EOF'
#!/bin/sh
cat <<'L'
LISTEN 0 4096 0.0.0.0:22 0.0.0.0:*
LISTEN 0 511 0.0.0.0:443 0.0.0.0:*
LISTEN 0 511 [::]:80 [::]:*
LISTEN 0 2048 127.0.0.1:8000 0.0.0.0:*
LISTEN 0 200 [::1]:5432 [::]:*
LISTEN 0 4096 127.0.0.53%lo:53 0.0.0.0:*
LISTEN 0 4096 *:22 *:*
L
EOF
chmod 755 "$WORK/bin/ss"
OUT="$(PATH="$WORK/bin:$PATH" bash -c '. "$1/deploy/assistant.sh"; ports_publics | tr "\n" " "' _ "$REPO" 2>&1)"
[[ "$OUT" == "22 80 443 " ]] && ok "seuls 22, 80 et 443 comptent (gunicorn, PostgreSQL et le DNS local écoutent en local)" || fail "ports : « $OUT »"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
