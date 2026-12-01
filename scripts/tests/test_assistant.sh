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
# certificat de la DSI, liste des ports ouverts ; réponse secrète jamais recopiée ; adresse IP = essai interne confirmé ;
# changement du nom d'un site installé (durée HSTS de l'essai retirée avec le vrai certificat, remise en état d'un
# essai interne sans refus des noms inconnus) ; premier administrateur (3 essais, nom vide distingué d'un mot de passe
# refusé) ; vérifications finales (administrateur, nom public, copie hors du serveur, relais et frontal relus dans la
# configuration après --changer-domaine, coordonnées du conservatoire et domaines des notifications) et rappel « mettre
# à l'abri ».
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
# Sortie de nft lue d'abord : avec « pipefail », « nft … | grep -q » valait l'échec de nft même quand grep trouvait
# le refus de droits, et le contrôle échouait au lieu d'être signalé comme ignoré.
if ! command -v nft >/dev/null; then
    ignore "nft n'est pas installé"
elif NFT_OUT="$(nft -c -f "$WORK/nft-standard.conf" 2>&1)"; then
    nft -c -f "$WORK/nft-frontal.conf" >/dev/null 2>&1 && ok "nft valide les deux fichiers" || fail "nft refuse le fichier du mode frontal"
elif grep -qiE 'operation not permitted|permission' <<<"$NFT_OUT"; then
    ignore "nft n'a pas les droits réseau dans ce conteneur"
else
    fail "nft refuse le fichier : $(head -3 <<<"$NFT_OUT")"
fi
printf '#!/usr/sbin/nft -f\n\nflush ruleset\n\ntable inet filter {\n\tchain input {\n\t\ttype filter hook input priority filter;\n\t}\n\tchain forward {\n\t\ttype filter hook forward priority filter;\n\t}\n\tchain output {\n\t\ttype filter hook output priority filter;\n\t}\n}\n' >"$WORK/nft-debian.conf"
yes_no "nft_remplacable '$WORK/nft-debian.conf'" && ok "fichier livré par Debian (sans règle) : remplaçable" || fail "fichier Debian jugé non remplaçable"
yes_no "nft_remplacable '$WORK/nft-standard.conf'" && ok "fichier écrit par l'assistant : remplaçable (relance)" || fail "fichier de l'assistant jugé non remplaçable"
printf 'table inet filter {\n chain input {\n  type filter hook input priority 0; policy drop;\n  tcp dport 22 accept\n }\n}\n' >"$WORK/nft-dsi.conf"
yes_no "nft_remplacable '$WORK/nft-dsi.conf'" && fail "pare-feu de la DSI jugé remplaçable" || ok "pare-feu de la DSI : jamais remplacé"
yes_no "nft_remplacable '$WORK/absent.conf'" && ok "fichier absent : écrit" || fail "fichier absent refusé"

echo "== 5. Supervision de /sante"
# Ancienne configuration (resco-locations.inc sans fichier à part, adapté à la main) : ajout dans le bloc /sante.
git -C "$REPO" show 5c5e40a:deploy/nginx/resco-locations.inc >"$WORK/ancien-locations.inc" 2>/dev/null ||
    cp "$REPO/deploy/nginx/resco-locations.inc" "$WORK/ancien-locations.inc"
cp "$WORK/ancien-locations.inc" "$WORK/resco-locations.inc"
run "ajouter_supervision '$WORK/resco-locations.inc' '192.0.2.0/24, 2001:db8::/32'"
[[ "$RC" -eq 0 ]] || fail "ajouter_supervision : $OUT"
bloc="$(awk '/location = \/sante/,/^}/' "$WORK/resco-locations.inc")"
grep -q 'allow 192.0.2.0/24;' <<<"$bloc" && grep -q 'allow 2001:db8::/32;' <<<"$bloc" &&
    [[ "$(grep -n '^ *allow 192.0.2.0/24;' <<<"$bloc" | cut -d: -f1)" -lt "$(grep -n 'deny all;' <<<"$bloc" | cut -d: -f1)" ]] &&
    ok "ancienne configuration : réseaux autorisés dans le bloc /sante, avant « deny all »" || fail "bloc /sante : $bloc"
[[ "$(grep -c '^ *allow 192.0.2.0/24;' "$WORK/resco-locations.inc")" -eq 1 ]] && ok "aucun autre emplacement modifié" || fail "ajout hors du bloc /sante"
diff <(grep -v 'deploy/assistant.sh' "$WORK/resco-locations.inc") "$WORK/ancien-locations.inc" >/dev/null &&
    ok "seules les lignes ajoutées diffèrent du modèle" || fail "le reste du fichier a changé"
cp "$WORK/resco-locations.inc" "$WORK/une-fois.inc"
run "ajouter_supervision '$WORK/resco-locations.inc' '192.0.2.0/24'"
cmp -s "$WORK/resco-locations.inc" "$WORK/une-fois.inc" && ok "relance : pas de doublon" || fail "doublon après relance"

# Configuration actuelle : les réseaux vont dans resco-supervision.inc, jamais remplacé ; resco-locations.inc reste
# identique au modèle (il pourra donc être mis à jour sans rien perdre).
mkdir -p "$WORK/n5/snippets" "$WORK/bin5"
cp "$REPO/deploy/nginx/resco-locations.inc" "$WORK/n5/snippets/"
printf '#!/bin/sh\nexit 0\n' >"$WORK/bin5/nginx"
printf '#!/bin/sh\nexit 0\n' >"$WORK/bin5/systemctl"
chmod 755 "$WORK/bin5/nginx" "$WORK/bin5/systemctl"
OUT="$(PATH="$WORK/bin5:$PATH" RESCO_NGINX_DIR="$WORK/n5" bash -c '. "$1/deploy/assistant.sh"; autoriser_supervision "192.0.2.0/24, 2001:db8::/32"; autoriser_supervision "192.0.2.0/24"' _ "$REPO" 2>&1)"
cmp -s "$WORK/n5/snippets/resco-locations.inc" "$REPO/deploy/nginx/resco-locations.inc" &&
    ok "resco-locations.inc laissé identique au modèle" || fail "resco-locations.inc modifié : $OUT"
[[ "$(grep -cE '^allow (192\.0\.2\.0/24|2001:db8::/32);$' "$WORK/n5/snippets/resco-supervision.inc")" -eq 2 ]] &&
    ok "réseaux écrits dans resco-supervision.inc, sans doublon à la relance" || fail "resco-supervision.inc : $(cat "$WORK/n5/snippets/resco-supervision.inc")"
printf '#!/bin/sh\n[ "$1" = "-t" ] && exit 1\nexit 0\n' >"$WORK/bin5/nginx"
cp "$WORK/n5/snippets/resco-supervision.inc" "$WORK/sup-avant.inc"
OUT="$(PATH="$WORK/bin5:$PATH" RESCO_NGINX_DIR="$WORK/n5" bash -c '. "$1/deploy/assistant.sh"; autoriser_supervision "198.51.100.0/24"' _ "$REPO" 2>&1)"
cmp -s "$WORK/n5/snippets/resco-supervision.inc" "$WORK/sup-avant.inc" && [[ "$OUT" == *"remis comme avant"* ]] &&
    ok "nginx refuse : fichier remis comme avant" || fail "refus de nginx : $OUT"

if command -v nginx >/dev/null; then
    mkdir -p "$WORK/nginx/logs"
    cp "$WORK/n5/snippets/resco-supervision.inc" "$WORK/nginx/"
    sed "s#/var/log/nginx/#$WORK/nginx/logs/#g" "$REPO/deploy/nginx/resco-http.inc" >"$WORK/nginx/resco-http.inc"
    sed -e "s#/var/log/nginx/#$WORK/nginx/logs/#g" -e "s#/etc/nginx/snippets/#$WORK/nginx/#g" \
        "$REPO/deploy/nginx/resco-locations.inc" >"$WORK/nginx/resco-locations.inc"
    printf 'pid %s/nginx.pid;\nerror_log %s/logs/e.log;\nevents { worker_connections 16; }\nhttp {\n  include %s/resco-http.inc;\n  server {\n    listen 127.0.0.1:18089;\n    set $resco_proto http;\n    include %s/resco-locations.inc;\n  }\n}\n' \
        "$WORK/nginx" "$WORK/nginx" "$WORK/nginx" "$WORK/nginx" >"$WORK/nginx/nginx.conf"
    nginx -t -p "$WORK/nginx" -c "$WORK/nginx/nginx.conf" >/dev/null 2>&1 && ok "nginx accepte la configuration avec les réseaux de supervision" ||
        fail "nginx refuse : $(nginx -t -p "$WORK/nginx" -c "$WORK/nginx/nginx.conf" 2>&1 | tail -2)"
    sed "s#/var/log/nginx/#$WORK/nginx/logs/#g" "$WORK/resco-locations.inc" >"$WORK/nginx/resco-locations.inc"
    nginx -t -p "$WORK/nginx" -c "$WORK/nginx/nginx.conf" >/dev/null 2>&1 && ok "nginx accepte aussi l'ancienne configuration modifiée" ||
        fail "nginx refuse l'ancienne configuration : $(nginx -t -p "$WORK/nginx" -c "$WORK/nginx/nginx.conf" 2>&1 | tail -2)"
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

echo "== 8. Réponse secrète jamais recopiée (écran et journal de l'assistant)"
SECRET="Secr3t'Mot\\dePasse"
printf 'DOMAINE=rdv.ville.fr\nSMTP_HOTE=relais.ville.fr\nSMTP_UTILISATEUR=compte\nSMTP_MOT_DE_PASSE=%s\nADMIN_EMAIL=\n' "$SECRET" >"$WORK/r8.conf"
chmod 0600 "$WORK/r8.conf"
OUT="$(F="$WORK/r8.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"SMTP_MOT_DE_PASSE"*"non affichée"* && "$OUT" != *"Secr3t"* ]] &&
    ok "fichier de réponses : mot de passe refusé sans être recopié" || fail "fichier de réponses : $OUT"
OUT="$(printf '%s\n%s\n' "$SECRET" "BonMotDePasse" | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander SMTP_MOT_DE_PASSE "Mot de passe" "" v_ecrivable secret; [[ "${REP[SMTP_MOT_DE_PASSE]}" == "BonMotDePasse" ]] && echo REPRIS' _ "$REPO" 2>&1)"
[[ "$OUT" == *"non affichée"* && "$OUT" == *"REPRIS"* && "$OUT" != *"Secr3t"* ]] &&
    ok "question à l'écran : mot de passe refusé sans être recopié, question reposée" || fail "question à l'écran : $OUT"
OUT="$(printf 'mauvais domaine\nrdv.ville.fr\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander DOMAINE "Domaine" "" v_domaine' _ "$REPO" 2>&1)"
[[ "$OUT" == *"« mauvais domaine »"* ]] && ok "réponse ordinaire refusée : toujours recopiée (aide à corriger)" || fail "réponse ordinaire : $OUT"

echo "== 9. Nom du site : adresse IP = essai interne, confirmé"
for v in 192.168.1.50 10.0.0.1 2001:db8::1; do yes_no "est_adresse_ip '$v'" && ok "« $v » est une adresse IP" || fail "« $v » non reconnue"; done
for v in rdv.ville.fr reservation.montlucon.fr 1a.ville.fr; do yes_no "est_adresse_ip '$v'" && fail "« $v » prise pour une adresse IP" || ok "« $v » est un nom"; done
printf 'DOMAINE=192.168.1.50\nFRONTAL=\nRESEAU_SUPERVISION=\nSMTP_HOTE=\nADMIN_EMAIL=\n' >"$WORK/r9.conf"
OUT="$(F="$WORK/r9.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"ESSAI_INTERNE=oui"* ]] && ok "fichier de réponses : adresse IP refusée sans ESSAI_INTERNE=oui" || fail "adresse IP acceptée : $OUT"
printf 'ESSAI_INTERNE=oui\n' >>"$WORK/r9.conf"
OUT="$(F="$WORK/r9.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions; printf "%s|%s" "${REP[DOMAINE]}" "${REP[ESSAI_INTERNE]}"' _ "$REPO" 2>/dev/null </dev/null)"; RC=$?
[[ "$RC" -eq 0 && "$OUT" == "192.168.1.50|oui" ]] && ok "fichier de réponses : essai interne accepté avec ESSAI_INTERNE=oui" || fail "essai interne : $RC $OUT"
OUT="$(printf '192.168.1.50\nnon\nrdv.ville.fr\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander_domaine; printf "[%s|%s]" "${REP[DOMAINE]}" "${REP[ESSAI_INTERNE]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"ESSAI INTERNE"*"--changer-domaine"*"[rdv.ville.fr|non]" ]] && ok "à l'écran : explication, « non », puis nom de domaine" || fail "à l'écran (non) : $OUT"
OUT="$(printf '192.168.1.50\noui\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander_domaine; printf "[%s|%s]" "${REP[DOMAINE]}" "${REP[ESSAI_INTERNE]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"[192.168.1.50|oui]" ]] && ok "à l'écran : essai interne confirmé" || fail "à l'écran (oui) : $OUT"
printf 'RESCO_SITE_URL=https://192.168.1.50\n' >"$WORK/resco.env"
OUT="$(printf '\n' | RESCO_ENV_FILE="$WORK/resco.env" bash -c '. "$1/deploy/assistant.sh"; domaine_configure; echo; INTERACTIF=1; REP[DOMAINE]=rdv.ville.fr; demander_domaine; printf "[%s]" "${REP[DOMAINE]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == "192.168.1.50"* ]] && ok "nom actuel relu dans resco.env (proposé par défaut à la relance)" || fail "domaine_configure : $OUT"
run 'hotes_remplaces "192.168.1.50" 192.168.1.50 rdv.ville.fr'
[[ "$OUT" == "rdv.ville.fr" ]] && ok "RESCO_ALLOWED_HOSTS : ancien nom remplacé" || fail "hotes : $OUT"
run 'hotes_remplaces "ancien.ville.fr,interne.ville.fr" ANCIEN.ville.fr rdv.ville.fr'
[[ "$OUT" == "rdv.ville.fr,interne.ville.fr" ]] && ok "RESCO_ALLOWED_HOSTS : les autres noms de la DSI sont gardés" || fail "hotes : $OUT"
run 'hotes_remplaces "autre.ville.fr" 192.168.1.50 rdv.ville.fr'
[[ "$OUT" == "rdv.ville.fr,autre.ville.fr" ]] && ok "RESCO_ALLOWED_HOSTS : nouveau nom ajouté en tête" || fail "hotes : $OUT"

echo "== 10. Changement du nom d'un site installé (relance ou --changer-domaine)"
# Faux système : nginx, systemctl et curl (contrôle de santé) répondent « oui » ; tout est écrit dans $WORK.
CD="$WORK/cd"
mkdir -p "$CD/bin" "$CD/nginx/sites-available" "$CD/nginx/sites-enabled" "$CD/tls"
for cmd in systemctl curl; do printf '#!/bin/sh\nexit 0\n' >"$CD/bin/$cmd"; done
printf '#!/bin/sh\n[ -f "%s/nginx-refuse" ] && [ "$1" = "-t" ] && { echo "nginx: [emerg] refus simulé" >&2; exit 1; }\nexit 0\n' "$CD" >"$CD/bin/nginx"
chmod 755 "$CD/bin/"*
prepare_site() {  # prepare_site NOM : installation faite avec ce nom (comme install.sh)
    rm -f "$CD/nginx/sites-enabled/"* "$CD/nginx/sites-available/resco-noms-inconnus"
    sed "s/reservation\.exemple\.fr/$1/g" "$REPO/deploy/nginx/resco.conf" >"$CD/nginx/sites-available/resco"
    printf 'RESCO_ENV=production\nRESCO_SITE_URL=https://%s\nRESCO_ALLOWED_HOSTS=%s\nRESCO_MAIL_FROM=Conservatoire <ne-pas-repondre@%s>\n' "$1" "$1" "$1" >"$CD/resco.env"
    local san="DNS:$1"; [[ "$1" =~ ^[0-9.]+$ ]] && san="IP:$1"
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$1" -addext "subjectAltName=$san" \
        -keyout "$CD/tls/privkey.pem" -out "$CD/tls/fullchain.pem" 2>/dev/null
}
changer() {  # changer ANCIEN NOUVEAU [CERTIFICAT]
    OUT="$(PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" RESCO_TLS_DIR="$CD/tls" \
        bash -c '. "$1/deploy/assistant.sh"; REP[CERTIFICAT]="$4"; changer_domaine "$2" "$3"' _ "$REPO" "$1" "$2" "${3:-temporaire}" 2>&1)"
    RC=$?
}
prepare_site 192.168.1.50
changer 192.168.1.50 rdv.ville.fr
[[ "$RC" -eq 0 ]] && ok "essai interne → nom de domaine : réussi" || fail "changement : $OUT"
grep -qx 'RESCO_SITE_URL=https://rdv.ville.fr' "$CD/resco.env" && grep -qx 'RESCO_ALLOWED_HOSTS=rdv.ville.fr' "$CD/resco.env" &&
    ok "liens des e-mails et nom accepté par le site : nouveau nom" || fail "resco.env : $(cat "$CD/resco.env")"
[[ "$(grep -c 'server_name rdv.ville.fr;' "$CD/nginx/sites-available/resco")" -eq 2 ]] && ! grep -E '^ *server_name' "$CD/nginx/sites-available/resco" | grep -q '192.168.1.50' &&
    ok "nginx : nouveau nom dans les deux blocs « server »" || fail "server_name : $(grep server_name "$CD/nginx/sites-available/resco")"
openssl x509 -in "$CD/tls/fullchain.pem" -noout -checkhost rdv.ville.fr | grep -q 'does match' && [[ -f "$CD/tls/fullchain.pem.ancien" ]] &&
    ok "certificat temporaire refait pour le nouveau nom (l'ancien gardé)" || fail "certificat : $(openssl x509 -in "$CD/tls/fullchain.pem" -noout -subject)"
[[ -L "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] && ok "refus des noms inconnus activé (site sous son nom)" || fail "noms inconnus non activés"
[[ "$OUT" == *"RESCO_MAIL_FROM"*"192.168.1.50"* ]] && ok "expéditeur des e-mails resté à l'ancien nom : signalé" || fail "expéditeur non signalé : $OUT"
changer rdv.ville.fr 192.168.1.60
[[ "$RC" -eq 0 && ! -e "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] && grep -qx 'RESCO_SITE_URL=https://192.168.1.60' "$CD/resco.env" &&
    openssl x509 -in "$CD/tls/fullchain.pem" -noout -checkip 192.168.1.60 | grep -q 'does match' &&
    ok "nom → adresse IP : refus des noms inconnus retiré, certificat temporaire à l'adresse IP" || fail "vers IP : $OUT"
prepare_site 192.168.1.50
cp "$CD/resco.env" "$CD/env-avant"; cp "$CD/nginx/sites-available/resco" "$CD/site-avant"
touch "$CD/nginx-refuse"
changer 192.168.1.50 rdv.ville.fr
rm -f "$CD/nginx-refuse"
[[ "$RC" -ne 0 && "$OUT" == *"remis comme avant"* ]] && cmp -s "$CD/resco.env" "$CD/env-avant" && cmp -s "$CD/nginx/sites-available/resco" "$CD/site-avant" &&
    [[ ! -e "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] && ok "nginx refuse : configuration et nom remis comme avant" || fail "refus de nginx : $RC $OUT"
# Option --changer-domaine : questions (nom, certificat), récapitulatif, puis le même changement.
prepare_site 192.168.1.50
mkdir -p "$CD/opt/releases/0.4.0"
ln -sfn "$CD/opt/releases/0.4.0" "$CD/opt/current"
OUT="$(printf 'rdv.ville.fr\n\n' | PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" \
    RESCO_TLS_DIR="$CD/tls" RESCO_PREFIX="$CD/opt" RESCO_BACKUP_DIR="$CD" RESCO_ASSUME_YES=1 \
    bash -c '. "$1/deploy/assistant.sh"; verifications() { echo "(vérifications)"; }; INTERACTIF=1; changer_domaine_seulement' _ "$REPO" 2>&1)"
RC=$?
[[ "$RC" -eq 0 && "$OUT" == *"Nom actuel du site : 192.168.1.50, remplacé par : rdv.ville.fr"* && "$OUT" == *"mettre à l'abri"* ]] &&
    grep -qx 'RESCO_SITE_URL=https://rdv.ville.fr' "$CD/resco.env" && ok "--changer-domaine : questions, récapitulatif, changement, rappel final" || fail "--changer-domaine : $RC $OUT"
# Ouverture au public avec un vrai certificat : la durée HSTS courte de l'essai interne est retirée (Let's Encrypt
# obtenu, ou certificat de la DSI), une durée choisie par la DSI est gardée.
printf '#!/bin/sh\necho "certbot $*" >>"%s/appels-certbot"\nexit 0\n' "$CD" >"$CD/bin/certbot"
chmod 755 "$CD/bin/certbot"
ouvrir() {  # ouvrir RÉPONSES : --changer-domaine depuis l'essai interne 192.168.1.50 (RESCO_HSTS_SECONDS=300)
    prepare_site 192.168.1.50
    printf 'RESCO_HSTS_SECONDS=%s\n' "${HSTS:-300}" >>"$CD/resco.env"
    OUT="$(printf '%b' "$1" | PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" \
        RESCO_TLS_DIR="$CD/tls" RESCO_PREFIX="$CD/opt" RESCO_BACKUP_DIR="$CD" RESCO_ASSUME_YES=1 RESCO_SKIP_APT=1 \
        RESCO_LETSENCRYPT_WEBROOT="$CD/webroot" \
        bash -c '. "$1/deploy/assistant.sh"; verifications() { echo "(vérifications)"; }; INTERACTIF=1; changer_domaine_seulement' _ "$REPO" 2>&1)"
    RC=$?
}
ouvrir 'rdv.ville.fr\nletsencrypt\nsecretariat@ville-montlucon.fr\n'
[[ "$RC" -eq 0 ]] && grep -qF '/etc/letsencrypt/live/rdv.ville.fr/fullchain.pem' "$CD/nginx/sites-available/resco" &&
    ! grep -q '^RESCO_HSTS_SECONDS=' "$CD/resco.env" && [[ "$OUT" == *"durée HSTS courte de l'essai"*"retirée"* ]] &&
    ok "ouverture au public avec Let's Encrypt : durée HSTS de l'essai retirée (un an par défaut)" || fail "HSTS après Let's Encrypt : $RC $(grep HSTS "$CD/resco.env") $OUT"
new_cert_cd() { openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$1" -addext "subjectAltName=DNS:$1" -keyout "$CD/$1.key" -out "$CD/$1.pem" 2>/dev/null; }
new_cert_cd rdv.ville.fr
ouvrir "rdv.ville.fr\ndsi\n$CD/rdv.ville.fr.pem\n$CD/rdv.ville.fr.key\n"
[[ "$RC" -eq 0 ]] && cmp -s "$CD/tls/fullchain.pem" "$CD/rdv.ville.fr.pem" && ! grep -q '^RESCO_HSTS_SECONDS=' "$CD/resco.env" &&
    ok "ouverture au public avec le certificat de la DSI : durée HSTS de l'essai retirée" || fail "HSTS après certificat DSI : $RC $(grep HSTS "$CD/resco.env") $OUT"
HSTS=600 ouvrir 'rdv.ville.fr\nletsencrypt\nsecretariat@ville-montlucon.fr\n'
grep -qx 'RESCO_HSTS_SECONDS=600' "$CD/resco.env" && ok "durée HSTS choisie par la DSI : gardée" || fail "HSTS de la DSI : $(grep HSTS "$CD/resco.env")"
printf '#!/bin/sh\nexit 1\n' >"$CD/bin/certbot"
ouvrir 'rdv.ville.fr\nletsencrypt\nsecretariat@ville-montlucon.fr\n'
grep -qx 'RESCO_HSTS_SECONDS=300' "$CD/resco.env" && [[ "$OUT" == *"Let's Encrypt a refusé"* ]] &&
    ok "Let's Encrypt refusé : certificat temporaire et durée courte gardés" || fail "refus de Let's Encrypt : $(grep HSTS "$CD/resco.env") $OUT"
rm -f "$CD/bin/certbot"
# Relance avec Entrée (« temporaire ») sur un site qui a déjà son vrai certificat : la durée courte n'est pas remise.
prepare_site rdv.ville.fr
run_cd() { OUT="$(PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" RESCO_TLS_DIR="$CD/tls" bash -c '. "$1/deploy/assistant.sh"; set +e; eval "$2"' _ "$REPO" "$1" 2>&1)"; RC=$?; }
run_cd 'certificat_temporaire_en_service rdv.ville.fr'
[[ "$RC" -eq 0 ]] && ok "certificat temporaire en service : reconnu" || fail "certificat temporaire non reconnu : $RC $OUT"
run_cd 'site_vers_letsencrypt "$NGINX_DIR/sites-available/resco" rdv.ville.fr; certificat_temporaire_en_service rdv.ville.fr'
[[ "$RC" -ne 0 ]] && ok "certificat Let's Encrypt en service : la relance avec « temporaire » ne remet pas la durée courte" || fail "Let's Encrypt pris pour temporaire"
# Relance complète d'un essai interne avec un nom : install.sh a déjà activé le refus des noms inconnus ; si nginx refuse
# le nouveau nom, le site revient à son adresse IP SANS ce refus (sinon il serait injoignable).
prepare_site 192.168.1.50
cp "$REPO/deploy/nginx/resco-noms-inconnus.conf" "$CD/nginx/sites-available/resco-noms-inconnus"
ln -s "$CD/nginx/sites-available/resco-noms-inconnus" "$CD/nginx/sites-enabled/resco-noms-inconnus"
touch "$CD/nginx-refuse"
changer 192.168.1.50 rdv.ville.fr
rm -f "$CD/nginx-refuse"
[[ "$RC" -ne 0 && "$OUT" == *"remis comme avant"* && ! -e "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] &&
    grep -qx 'RESCO_SITE_URL=https://192.168.1.50' "$CD/resco.env" &&
    ok "nginx refuse le nouveau nom : essai interne remis sur son adresse IP, sans refus des noms inconnus" || fail "remise en état : $RC $(ls "$CD/nginx/sites-enabled") $OUT"
prepare_site rdv.ville.fr
OUT="$(printf '\n' | PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" RESCO_PREFIX="$CD/opt" \
    bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; changer_domaine_seulement' _ "$REPO" 2>&1)"
[[ "$OUT" == *"porte déjà le nom rdv.ville.fr : rien à changer"* ]] && ok "--changer-domaine avec le même nom (Entrée) : rien à changer" || fail "même nom : $OUT"
OUT="$(RESCO_ENV_FILE="$WORK/absent.env" RESCO_PREFIX="$WORK/absent" bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; changer_domaine_seulement' _ "$REPO" 2>&1 </dev/null)"
[[ "$OUT" == *"lancez d'abord l'installation complète"* ]] && ok "--changer-domaine sans installation : dit quoi faire" || fail "sans installation : $OUT"
if command -v nginx >/dev/null; then
    # Ports d'essai sur la boucle locale (nginx -t ouvre les ports) ; lignes IPv6 retirées si la machine n'a pas IPv6.
    mkdir -p "$CD/vrai"
    sed -e 's/listen 80 /listen 127.0.0.1:18090 /; s/listen 443 /listen 127.0.0.1:18443 /' \
        -e 's/listen \[::\]:80 /listen [::1]:18090 /; s/listen \[::\]:443 /listen [::1]:18443 /' \
        "$REPO/deploy/nginx/resco-noms-inconnus.conf" >"$CD/vrai/noms.conf"
    [[ -e /proc/net/if_inet6 ]] || sed -i '/listen \[::1\]/d' "$CD/vrai/noms.conf"
    printf 'pid %s/nginx.pid;\nerror_log %s/e.log;\nevents { worker_connections 16; }\nhttp {\n  include %s;\n}\n' "$CD/vrai" "$CD/vrai" "$CD/vrai/noms.conf" >"$CD/vrai/nginx.conf"
    nginx -t -p "$CD/vrai" -c "$CD/vrai/nginx.conf" >/dev/null 2>&1 && ok "nginx accepte le fichier de refus des noms inconnus" ||
        fail "nginx refuse resco-noms-inconnus.conf : $(nginx -t -p "$CD/vrai" -c "$CD/vrai/nginx.conf" 2>&1 | tail -2)"
else
    ignore "nginx n'est pas installé"
fi

echo "== 11. Premier administrateur : mot de passe refusé = question reposée (3 essais)"
cat >"$WORK/faux-createadmin.sh" <<'EOF'
manage_in() {
    N=$((N + 1)); echo "$N" >"$COMPTE"
    case "$MODE" in
        refus2) [ "$N" -ge 3 ] && { echo "Administrateur créé"; return 0; }
                echo "CommandError: Mot de passe refusé : Le mot de passe est trop semblable au champ « nom complet »." >&2; return 1 ;;
        refus) echo "CommandError: Mot de passe refusé : Ce mot de passe est trop courant." >&2; return 1 ;;
        existe) echo "CommandError: Un compte existe déjà avec cette adresse e-mail." >&2; return 1 ;;
        nom) echo "CommandError: Le nom ne peut pas être vide." >&2; return 1 ;;
        vide) [ "$N" -ge 2 ] && { echo "Administrateur créé"; return 0; }
              echo "CommandError: Le mot de passe ne peut pas être vide." >&2; return 1 ;;
    esac
}
EOF
admin() {
    OUT="$(N=0 MODE="$1" COMPTE="$WORK/compte" bash -c '. "$1/deploy/assistant.sh"; . "$2"; creer_administrateur /x camille.durand@ville.fr "Camille Durand"' _ "$REPO" "$WORK/faux-createadmin.sh" 2>&1)"
    RC=$?
}
admin refus2
[[ "$RC" -eq 0 && "$(cat "$WORK/compte")" == "3" && "$OUT" == *"trop semblable"* && "$OUT" == *"essai 2 sur 3"* && "$OUT" == *"sans reprendre le nom"* ]] &&
    ok "refusé deux fois (raison affichée, règle complète rappelée), créé au troisième essai" || fail "3 essais : $RC $(cat "$WORK/compte") $OUT"
admin refus
[[ "$RC" -ne 0 && "$(cat "$WORK/compte")" == "3" ]] && ok "trois refus : arrêt, l'appelant le signale" || fail "trois refus : $RC $(cat "$WORK/compte")"
admin existe
[[ "$RC" -ne 0 && "$(cat "$WORK/compte")" == "1" && "$OUT" == *"existe déjà"* ]] && ok "refus qui ne tient pas au mot de passe : pas de nouvel essai inutile" || fail "compte existant : $(cat "$WORK/compte") $OUT"
admin nom
[[ "$RC" -ne 0 && "$(cat "$WORK/compte")" == "1" && "$OUT" == *"Le nom ne peut pas être vide"* && "$OUT" != *"Mot de passe refusé"* ]] &&
    ok "nom vide : pas pris pour un refus du mot de passe" || fail "nom vide : $(cat "$WORK/compte") $OUT"
admin vide
[[ "$RC" -eq 0 && "$(cat "$WORK/compte")" == "2" && "$OUT" == *"essai 2 sur 3"* ]] && ok "mot de passe vide : question reposée" || fail "mot de passe vide : $(cat "$WORK/compte") $OUT"
for v in "Camille Durand" "Jean-François O'Neil" "Nguyễn Thị Minh Khai" "Ana María de la Cruz-Fernández"; do
    yes_no "valide_nom \"$v\"" && ok "nom « $v » accepté" || fail "nom « $v » refusé"
done
for v in "" "   " $'\t'; do
    yes_no "valide_nom \"$v\"" && fail "nom vide ou fait d'espaces accepté : « $v »" || ok "nom vide ou fait d'espaces (« $v ») : refusé"
done

echo "== 12. Vérifications finales : administrateur, nom public, copie hors du serveur"
V="$WORK/verif"
mkdir -p "$V/bin" "$V/backups" "$V/tls"
for cmd in systemctl curl timedatectl; do printf '#!/bin/sh\nexit 0\n' >"$V/bin/$cmd"; done
printf '#!/bin/sh\nexit 0\n' >"$V/bin/ss"
chmod 755 "$V/bin/"*
touch "$V/backups/resco-20261104T020500Z-quotidienne.dump"
verif() {  # verif DOMAINE NOMBRE_D_ADMINISTRATEURS
    OUT="$(PATH="$V/bin:$PATH" RESCO_BACKUP_DIR="$V/backups" RESCO_TLS_DIR="$V/tls" RESCO_NGINX_DIR="$V" bash -c '. "$1/deploy/assistant.sh"
        NB="$3"; manage_in() { return 0; }; wait_health() { return 0; }; compter_administrateurs() { echo "$NB"; }
        set +e; REP[DOMAINE]="$2"; REP[FRONTAL]=""; REP[SMTP_HOTE]=""; verifications /x' _ "$REPO" "$1" "$2" 2>&1)"
}
verif 192.168.1.50 0
[[ "$OUT" == *"✗ Administrateur créé"* ]] && ok "aucun administrateur : ✗ visible" || fail "administrateur : $OUT"
[[ "$OUT" == *"✗ Site ouvert au public : NON, essai interne"*"--changer-domaine"* ]] && ok "essai interne sur adresse IP : ✗ qui dit comment l'ouvrir" || fail "nom public : $OUT"
[[ "$OUT" == *"✗ Sauvegardes et clés copiées hors du serveur (jamais faite"* ]] && ok "copie hors du serveur jamais faite : ✗" || fail "copie : $OUT"
date -u +%F >"$V/backups/derniere-copie-hors-serveur"
verif rdv.ville.fr 1
[[ "$OUT" == *"✓ Administrateur créé (1 compte(s))"* && "$OUT" == *"✓ Site sous son nom de domaine"* && "$OUT" == *"✓ Sauvegardes et clés copiées hors du serveur (dernière le"* ]] &&
    ok "administrateur, nom de domaine et copie récente : ✓" || fail "vérifications : $OUT"
# Comme après --changer-domaine : ni FRONTAL ni SMTP_HOTE parmi les réponses (avant : arrêt sur « unbound variable »).
cp "$REPO/deploy/nginx/resco.conf" "$V/resco.conf"
mkdir -p "$V/sites-available"
sed 's/reservation\.exemple\.fr/rdv.ville.fr/g' "$REPO/deploy/nginx/resco.conf" >"$V/sites-available/resco"
printf 'RESCO_SMTP_HOST=smtp.ville-montlucon.fr\nRESCO_HSTS_SECONDS=300\n' >"$V/resco.env"
OUT="$(PATH="$V/bin:$PATH" RESCO_ENV_FILE="$V/resco.env" RESCO_BACKUP_DIR="$V/backups" RESCO_TLS_DIR="$V/tls" RESCO_NGINX_DIR="$V" bash -c '. "$1/deploy/assistant.sh"
    manage_in() { return 0; }; wait_health() { return 0; }; compter_administrateurs() { echo 1; }
    site_vers_letsencrypt "$NGINX_DIR/sites-available/resco" rdv.ville.fr
    set +e; REP[DOMAINE]=rdv.ville.fr; REP[CERTIFICAT]=letsencrypt; verifications /x; echo "FIN"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"FIN" && "$OUT" != *"unbound"* && "$OUT" == *"✓ Relais d'envoi des e-mails renseigné (smtp.ville-montlucon.fr)"* ]] &&
    ok "--changer-domaine : vérifications complètes, relais déjà en place reconnu (pas de ✗ à tort)" || fail "vérifications après --changer-domaine : $OUT"
[[ "$OUT" == *"✗ Certificat HTTPS définitif, mais HTTPS n'est retenu"*"RESCO_HSTS_SECONDS=300"* ]] &&
    ok "vrai certificat avec la durée HSTS de l'essai : ✗ qui dit quoi faire" || fail "HSTS courte non signalée : $OUT"
rm -rf "$V/sites-available" "$V/resco.env"
date -u -d '-20 days' +%F >"$V/backups/derniere-copie-hors-serveur"
verif rdv.ville.fr 1
[[ "$OUT" == *"✗ Sauvegardes et clés copiées hors du serveur (dernière le"* ]] && ok "copie de plus de 8 jours : ✗" || fail "copie ancienne : $OUT"
echo dsi >"$V/backups/derniere-copie-hors-serveur"
verif rdv.ville.fr 1
[[ "$OUT" == *"✓ Sauvegardes et clés copiées hors du serveur (assurée par la DSI"* ]] && ok "copie assurée par la DSI : ✓" || fail "copie DSI : $OUT"

echo "== 12 bis. Vérifications finales : coordonnées du conservatoire et domaines des notifications (lus dans la base)"
reglages() {  # reglages SORTIE : ce que répond « check --deploy --database default » (core/checks.py)
    OUT="$(SORTIE="$1" bash -c '. "$1/deploy/assistant.sh"
        manage_in() { if [[ " $* " == *" --database default "* ]]; then printf "%s\n" "$SORTIE"; fi; return 0; }
        set +e; reglages_ouverture /x; echo "KO=$RESULTATS_KO OK=$RESULTATS_OK"' _ "$REPO" 2>&1)"
}
reglages $'WARNINGS:\n?: (resco.W201) Aucun moyen de contact du conservatoire\n?: (resco.W202) Aucun domaine autorisé\n\nSystem check identified 2 issues (0 silenced).'
[[ "$OUT" == *"✗ Coordonnées du conservatoire pour les familles : AUCUNE, à renseigner avant l'ouverture"*"Réglages, « Établissement et contact »"* && "$OUT" == *"KO=1 OK=0"* ]] &&
    ok "aucun moyen de contact : ✗ qui dit où le renseigner" || fail "contact absent : $OUT"
[[ "$OUT" == *"! Domaines autorisés pour les notifications des professeurs : aucun, donc aucune restriction"*"DSI"* ]] &&
    ok "aucun domaine autorisé : remarque « ! » (choix par défaut à confirmer), sans croix de plus" || fail "domaines : $OUT"
reglages $'?: (resco.W202) Aucun domaine autorisé\nSystem check identified 1 issue (0 silenced).'
[[ "$OUT" == *"✓ Coordonnées du conservatoire pour les familles renseignées"* && "$OUT" == *"KO=0 OK=1"* && "$OUT" == *"! Domaines"* ]] &&
    ok "coordonnées renseignées : ✓, la remarque sur les domaines reste" || fail "contact présent : $OUT"
reglages 'System check identified no issues (0 silenced).'
[[ "$OUT" == *"✓ Coordonnées du conservatoire"* && "$OUT" != *"! Domaines"* ]] && ok "domaines renseignés : plus de remarque" || fail "tout renseigné : $OUT"
reglages 'connection to server failed'
[[ "$OUT" == *"✗ Coordonnées du conservatoire pour les familles : contrôle impossible"* && "$OUT" == *"KO=1"* ]] &&
    ok "base injoignable : ✗ « contrôle impossible », jamais un ✓ par défaut" || fail "contrôle impossible : $OUT"

rm -f "$V/backups/derniere-copie-hors-serveur"
OUT="$(RESCO_BACKUP_DIR="$V/backups" bash -c '. "$1/deploy/assistant.sh"; a_mettre_a_l_abri' _ "$REPO" 2>&1)"
[[ "$OUT" == *"mettre à l'abri, HORS de ce serveur"*"resco.env"*"resco-copie-hors-serveur --pour"* ]] && ok "rappel final bien en vue tant que la copie n'est pas faite" || fail "rappel : $OUT"
date -u +%F >"$V/backups/derniere-copie-hors-serveur"
OUT="$(RESCO_BACKUP_DIR="$V/backups" bash -c '. "$1/deploy/assistant.sh"; a_mettre_a_l_abri' _ "$REPO" 2>&1)"
[[ -z "$OUT" ]] && ok "copie récente : pas de rappel" || fail "rappel inutile : $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
