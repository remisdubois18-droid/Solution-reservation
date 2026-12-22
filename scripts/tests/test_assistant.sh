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
# à l'abri » ; connexion par l'annuaire (adresse du contrôleur par son nom, mot de passe du compte de service, filtre
# construit avec le groupe et relu à l'identique, autorité PEM, .cer ou .p7b déposée sans clé privée, /etc/hosts sans
# toucher une ligne de la DSI, neuf variables écrites, RESCO_LDAP_URI en dernier, relance qui garde le mot de passe,
# minuteur non activé, vérifications et rappels).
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
# SRV-14 : relais de la DSI = adresses précises seulement ; réseaux très larges refusés sans confirmation explicite.
for v in "192.0.2.10" "192.0.2.10/32" "2001:db8::10" "2001:db8::10/128" "192.0.2.10, 2001:db8::10"; do
    yes_no "adresses_precises '$v'" && ok "relais « $v » : adresse précise" || fail "relais « $v » refusé"
done
for v in "192.0.2.0/24" "0.0.0.0/0" "::/0" "0.0.0.0" "::" "2001:db8::/64" "192.0.2.300" "relais" "," "192.0.2.10, 10.0.0.0/8" \
    "1:2:3:4:5:6:7:8:9" "12345::1" "1::2::3" ":1:" "000.0.0.0" "1:2:3:4:5:6:7"; do
    yes_no "adresses_precises '$v'" && fail "relais « $v » accepté" || ok "relais « $v » refusé (pas une adresse précise)"
done
for v in "0.0.0.0/0" "10.0.0.0/8" "::/0" "2000::/3" "2001:db8::/31" "192.0.2.0/24, 0.0.0.0/1"; do
    run "reseaux_larges '$v'"
    [[ -n "$OUT" ]] && ok "réseau très large détecté : « $v » ($OUT)" || fail "réseau très large non détecté : « $v »"
done
for v in "192.0.2.0/24" "172.16.0.0/16" "192.0.2.7" "2001:db8::/32" "2001:db8:1::/48" "2001:db8::10"; do
    run "reseaux_larges '$v'"
    [[ -z "$OUT" ]] && ok "réseau « $v » : pas trop large" || fail "réseau « $v » jugé trop large : $OUT"
done
printf 'DOMAINE=rdv.ville.fr\nFRONTAL=\nRESEAU_SUPERVISION=0.0.0.0/0\nSMTP_HOTE=\nADMIN_EMAIL=\n' >"$WORK/r10.conf"
OUT="$(F="$WORK/r10.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"RESEAU_SUPERVISION=0.0.0.0/0"*"RESEAUX_LARGES=oui"* ]] &&
    ok "fichier de réponses : supervision ouverte à Internet entier refusée sans RESEAUX_LARGES=oui" || fail "0.0.0.0/0 accepté : $RC $OUT"
printf 'RESEAUX_LARGES=oui\n' >>"$WORK/r10.conf"
OUT="$(F="$WORK/r10.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions; printf "[%s]" "${REP[RESEAU_SUPERVISION]}"' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -eq 0 && "$OUT" == *"[0.0.0.0/0]" && "$OUT" == *"confirmé par RESEAUX_LARGES=oui"* ]] &&
    ok "fichier de réponses : réseau très large gardé avec RESEAUX_LARGES=oui, avertissement affiché" || fail "confirmation : $RC $OUT"
printf 'DOMAINE=rdv.ville.fr\nPARE_FEU=oui\nRESEAU_ADMIN=0.0.0.0/0\nSERVEURS_NTP=\n' >"$WORK/r11.conf"
OUT="$(F="$WORK/r11.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=1; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"RESEAU_ADMIN=0.0.0.0/0"*"RESEAUX_LARGES=oui"* ]] &&
    ok "fichier de réponses : SSH ouvert à Internet entier refusé sans RESEAUX_LARGES=oui" || fail "RESEAU_ADMIN 0.0.0.0/0 accepté : $RC $OUT"
printf 'DOMAINE=rdv.ville.fr\nFRONTAL=192.0.2.0/24\nRESEAU_SUPERVISION=\nSMTP_HOTE=\nADMIN_EMAIL=\n' >"$WORK/r12.conf"
OUT="$(F="$WORK/r12.conf" bash -c '. "$1/deploy/assistant.sh"; PREPARATION=0; lire_reponses "$F"; poser_les_questions' _ "$REPO" 2>&1 </dev/null)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"FRONTAL"*"PRÉCISES"* ]] && ok "fichier de réponses : relais donné comme un réseau refusé" || fail "FRONTAL réseau accepté : $RC $OUT"
QS="Réseau de la supervision"
OUT="$(printf '0.0.0.0/0\nnon\n192.0.2.0/24\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander RESEAU_SUPERVISION "$2" "" v_reseaux; confirmer_reseaux_larges RESEAU_SUPERVISION "$2"; printf "[%s]" "${REP[RESEAU_SUPERVISION]}"' _ "$REPO" "$QS" 2>&1)"
[[ "$OUT" == *"très large"*"[192.0.2.0/24]" ]] && ok "à l'écran : réseau très large signalé, « non » repose la question" || fail "à l'écran (non) : $OUT"
OUT="$(printf '::/0\noui\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander RESEAU_SUPERVISION "$2" "" v_reseaux; confirmer_reseaux_larges RESEAU_SUPERVISION "$2"; printf "[%s]" "${REP[RESEAU_SUPERVISION]}"' _ "$REPO" "$QS" 2>&1)"
[[ "$OUT" == *"[::/0]" ]] && ok "à l'écran : réseau très large gardé sur confirmation explicite (oui)" || fail "à l'écran (oui) : $OUT"
OUT="$(printf '0.0.0.0/0\n\n192.0.2.0/24\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander RESEAU_SUPERVISION "$2" "" v_reseaux; confirmer_reseaux_larges RESEAU_SUPERVISION "$2"; printf "[%s]" "${REP[RESEAU_SUPERVISION]}"' _ "$REPO" "$QS" 2>&1)"
[[ "$OUT" == *"[192.0.2.0/24]" ]] && ok "à l'écran : Entrée vaut « non » (pas de confirmation implicite)" || fail "à l'écran (Entrée) : $OUT"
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
# Coordonnées du conservatoire : celles publiées sur son site sont proposées à l'écran (Entrée les garde) et écrites
# dans le modèle ; une autre réponse est possible ; un téléphone sans chiffre est refusé ; avec un fichier de réponses,
# une clé absente ne change rien.
OUT="$(printf '\n\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander_contact; printf "[%s|%s]" "${REP[CONTACT_TELEPHONE]}" "${REP[CONTACT_EMAIL]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"[04 70 02 27 49|conservatoire-accueil@agglo-montlucon.fr]" ]] &&
    ok "coordonnées à l'écran : celles du site du conservatoire, gardées par Entrée" || fail "coordonnées proposées : $OUT"
OUT="$(printf 'appelez-nous\n04 70 00 00 00\naccueil@conservatoire.fr\n' | bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; demander_contact; printf "[%s|%s]" "${REP[CONTACT_TELEPHONE]}" "${REP[CONTACT_EMAIL]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"Réponse invalide : « appelez-nous »"*"[04 70 00 00 00|accueil@conservatoire.fr]" ]] &&
    ok "coordonnées à l'écran : autre réponse possible, téléphone contrôlé" || fail "coordonnées : $OUT"
OUT="$(bash -c '. "$1/deploy/assistant.sh"; demander_contact; printf "[%s|%s]" "${REP[CONTACT_TELEPHONE]}" "${REP[CONTACT_EMAIL]}"' _ "$REPO" 2>&1 </dev/null)"
[[ "$OUT" == "[|]" ]] && ok "fichier de réponses sans coordonnées : rien n'est changé" || fail "coordonnées absentes : $OUT"
OUT="$(bash "$REPO/deploy/assistant.sh" --modele 2>&1)"
[[ "$OUT" == *$'\nCONTACT_TELEPHONE=04 70 02 27 49\nCONTACT_EMAIL=conservatoire-accueil@agglo-montlucon.fr\n'* ]] &&
    ok "modèle du fichier de réponses : coordonnées du conservatoire déjà remplies" || fail "modèle : $OUT"
OUT="$(bash -c '. "$1/deploy/assistant.sh"; manage_in() { printf "(manage %s)\n" "$*" >&2; }
    REP[CONTACT_TELEPHONE]="04 70 00 00 00"; REP[CONTACT_EMAIL]=""; enregistrer_contact /x
    REP[CONTACT_TELEPHONE]=""; enregistrer_contact /x' _ "$REPO" 2>&1)"
[[ "$(grep -c '(manage' <<<"$OUT")" == 1 && "$OUT" == *"(manage /x contact --telephone 04 70 00 00 00)"* &&
    "$OUT" == *"Coordonnées du conservatoire enregistrées"* ]] &&
    ok "coordonnées écrites par « contact » ; une réponse vide ne retire rien" || fail "enregistrer_contact : $OUT"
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
[[ "$RC" -eq 0 && "$OUT" == *"Nom actuel du site : 192.168.1.50, remplacé par : rdv.ville.fr"* &&
    "$OUT" == *"Vérifications réussies : "*"Nom du site changé : https://rdv.ville.fr"* && "$OUT" != *"mettre à l'abri"* ]] &&
    grep -qx 'RESCO_SITE_URL=https://rdv.ville.fr' "$CD/resco.env" && ok "--changer-domaine : questions, récapitulatif, changement, bilan court" || fail "--changer-domaine : $RC $OUT"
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

echo "== 12. Vérifications finales : administrateur, nom public ; un choix fait aux questions n'est pas un échec"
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
[[ "$OUT" == *"! Essai interne sur l'adresse IP 192.168.1.50, non ouvert au public"*"--changer-domaine"* && "$OUT" != *"✗ Site ouvert"* ]] &&
    ok "essai interne sur adresse IP : remarque « ! » qui dit comment l'ouvrir, pas un échec" || fail "nom public : $OUT"
[[ "$OUT" != *"copiées hors du serveur"* ]] && ok "copie hors du serveur : pas un échec de l'installation (étape du dossier)" ||
    fail "copie : $OUT"
[[ "$OUT" == *"! Relais d'envoi des e-mails : aucun (choisi aux questions)"* && "$OUT" != *"✗ Relais d'envoi"* ]] &&
    ok "aucun relais d'envoi répondu : remarque « ! », pas un échec" || fail "relais d'envoi absent : $OUT"
certificat() {  # certificat RÉPONSE : le certificat temporaire est en service ; RÉPONSE = ce qui a été choisi aux questions
    OUT="$(PATH="$V/bin:$PATH" RESCO_BACKUP_DIR="$V/backups" RESCO_TLS_DIR="$V/tls" RESCO_NGINX_DIR="$V" bash -c '. "$1/deploy/assistant.sh"
        manage_in() { return 0; }; wait_health() { return 0; }; compter_administrateurs() { echo 1; }
        certificat_temporaire_en_service() { return 0; }
        set +e; REP[DOMAINE]=rdv.ville.fr; REP[FRONTAL]=""; REP[SMTP_HOTE]=""; REP[CERTIFICAT]="$2"; verifications /x' _ "$REPO" "$1" 2>&1)"
}
certificat temporaire
[[ "$OUT" == *"! Certificat temporaire de 30 jours en place (choisi aux questions)"* && "$OUT" != *"✗ Certificat"* ]] &&
    ok "certificat temporaire choisi aux questions : remarque, pas un échec" || fail "certificat temporaire choisi : $OUT"
certificat letsencrypt
[[ "$OUT" == *"✗ Certificat HTTPS définitif : le certificat TEMPORAIRE de 30 jours est encore en place"* && "$OUT" != *"choisi aux questions) : pour le certificat"* ]] &&
    ok "certificat définitif demandé mais pas obtenu : ✗ (vraie panne)" || fail "certificat non obtenu : $OUT"
verif rdv.ville.fr 1
[[ "$OUT" == *"✓ Administrateur créé (1 compte(s))"* && "$OUT" == *"✓ Site sous son nom de domaine"* ]] &&
    ok "administrateur et nom de domaine : ✓" || fail "vérifications : $OUT"
printf '#!/bin/sh\necho "10.0.0.2        STREAM rdv.ville.fr"\n' >"$V/bin/getent"
chmod 755 "$V/bin/getent"
verif rdv.ville.fr 1
[[ "$OUT" == *"! Le nom rdv.ville.fr mène à l'adresse 10.0.0.2, qui n'est pas ce serveur"*"https, port 443"*"Adresse IP du frontal"* ]] &&
    ok "nom du site dirigé vers une autre machine sans relais indiqué : remarque (relais en https 443, ou son adresse)" ||
    fail "nom vers une autre machine : $OUT"
rm -f "$V/bin/getent"
OUT="$(bash -c '. "$1/deploy/assistant.sh"; REP[DOMAINE]=rdv.ville.fr; REP[FRONTAL]=""
    RESULTATS_OK=19; RESULTATS_KO=0; RESULTATS_REMARQUES=1; bilan "Installation terminée"
    RESULTATS_KO=2; RESULTATS_REMARQUES=0; bilan "Installation terminée"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"Vérifications réussies : 19    Échecs : 0    Remarques : 1 (! ci-dessus)"*"Installation terminée : https://rdv.ville.fr"*"Connexion des agents : https://rdv.ville.fr/gestion/connexion"* &&
    "$OUT" == *"Échecs : 2"*"relancez ./deploy/assistant.sh"* && "$OUT" != *"Informations à donner"* && "$OUT" != *"reste à faire"* ]] &&
    ok "bilan court : réussies, échecs, adresse du site ; rien à faire à la main" || fail "bilan : $OUT"
OUT="$(bash -c '. "$1/deploy/assistant.sh"; REP[DOMAINE]=rdv.ville.fr; REP[FRONTAL]=10.0.0.2
    afficher_infos_relais() { echo "(informations pour le relais : $*)"; }; bilan "Installation terminée"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"(informations pour le relais : rdv.ville.fr frontal)"*"resco-infos-relais"*"Installation terminée"* && "$OUT" != *"sudo"* ]] &&
    ok "derrière le relais : ses informations à la fin, juste avant le bilan (resco-infos-relais, sans sudo)" || fail "bilan relais : $OUT"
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

echo "== 12 bis. Vérifications finales : coordonnées du conservatoire et domaines des notifications (lus dans la base)"
reglages() {  # reglages SORTIE : ce que répond « check --deploy --database default » (core/checks.py)
    OUT="$(SORTIE="$1" bash -c '. "$1/deploy/assistant.sh"
        manage_in() { if [[ " $* " == *" --database default "* ]]; then printf "%s\n" "$SORTIE"; fi; return 0; }
        set +e; reglages_ouverture /x; echo "KO=$RESULTATS_KO OK=$RESULTATS_OK"' _ "$REPO" 2>&1)"
}
reglages $'WARNINGS:\n?: (resco.W201) Aucun moyen de contact du conservatoire\n?: (resco.W202) Aucun domaine autorisé\n\nSystem check identified 2 issues (0 silenced).'
[[ "$OUT" == *"✗ Coordonnées du conservatoire pour les familles : AUCUNE, à renseigner avant l'ouverture"*"Réglages, « Établissement et contact »"* && "$OUT" == *"KO=1 OK=0"* ]] &&
    ok "aucun moyen de contact : ✗ qui dit où le renseigner" || fail "contact absent : $OUT"
[[ "$OUT" != *"Domaines autorisés"* ]] && ok "domaines des notifications : réglage par défaut, rien à faire à l'installation" ||
    fail "domaines : $OUT"
reglages $'?: (resco.W202) Aucun domaine autorisé\nSystem check identified 1 issue (0 silenced).'
[[ "$OUT" == *"✓ Coordonnées du conservatoire pour les familles renseignées"* && "$OUT" == *"KO=0 OK=1"* ]] &&
    ok "coordonnées renseignées : ✓" || fail "contact présent : $OUT"
reglages 'connection to server failed'
[[ "$OUT" == *"✗ Coordonnées du conservatoire pour les familles : contrôle impossible"* && "$OUT" == *"KO=1"* ]] &&
    ok "base injoignable : ✗ « contrôle impossible », jamais un ✓ par défaut" || fail "contrôle impossible : $OUT"


echo "== 13. Connexion par l'annuaire (LDAP) : réponses, mise en place, vérifications"
A="$WORK/annuaire"
mkdir -p "$A/etc" "$A/nginx/snippets" "$A/systemd" "$A/bin"
export RESCO_HOSTS_FILE="$A/hosts" RESCO_SYSTEMD_DIR="$A/systemd" RESCO_NGINX_DIR="$A/nginx"
for paire in "dc1.ville.fr|ldaps://dc1.ville.fr:636" "ldap://DC1.Ville.fr|ldap://dc1.ville.fr:389" "ldaps://dc1.ville.fr:3269/|ldaps://dc1.ville.fr:3269"; do
    run "uri_annuaire '${paire%%|*}'"
    [[ "$RC" -eq 0 && "$OUT" == "${paire#*|}" ]] && ok "adresse « ${paire%%|*} » écrite ${paire#*|}" || fail "adresse « ${paire%%|*} » : $RC $OUT"
done
for v in "ldaps://192.0.2.10" "https://dc1.ville.fr" "ldaps://dc1.ville.fr:70000" "ldaps://dc1 ville.fr" "ldaps://[2001:db8::1]" "ldaps://-dc1.ville.fr" "ldaps://dc_1.ville.fr" ""; do
    yes_no "uri_annuaire '$v' >/dev/null" && fail "adresse « $v » acceptée" || ok "adresse « $v » refusée"
done
yes_no 'valide_mdp_annuaire "Svc-Resco_Test-1"' && ok "mot de passe du compte de service : lettres, chiffres, - et _" || fail "mot de passe ordinaire refusé"
for c in '"' "'" "\\"; do
    export VALEUR="ab${c}cd"
    yes_no 'valide_mdp_annuaire "$VALEUR"' && fail "mot de passe avec « $c » accepté" || ok "mot de passe avec « $c » refusé (altéré à la lecture de resco.env)"
done
# « $ » et « # » (version 0.7.0-rc8) : acceptés, écrits sans guillemets et relus à l'identique.
export VALEUR='Ab3$x#Y9$Z'
yes_no 'valide_mdp_annuaire "$VALEUR"' && ok "mot de passe avec « \$ » et « # » accepté" || fail "mot de passe avec « \$ » et « # » refusé"
printf 'RESCO_ENV=production\n' >"$WORK/resco.env"
RELU="$(RESCO_ENV_FILE="$WORK/resco.env" RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"; ecrire_reglage RESCO_LDAP_BIND_PASSWORD "$VALEUR"; unset RESCO_LDAP_BIND_PASSWORD; load_env_file "$RESCO_ENV_FILE"; printf "%s" "$RESCO_LDAP_BIND_PASSWORD"' _ "$REPO" 2>&1)"
[[ "$RELU" == "$VALEUR" ]] && grep -qxF "RESCO_LDAP_BIND_PASSWORD=$VALEUR" "$WORK/resco.env" &&
    ok "mot de passe avec « \$ » écrit sans guillemets, relu à l'identique" || fail "relu : « $RELU » ($(cat "$WORK/resco.env"))"
rm -f "$WORK/resco.env"
yes_no 'valide_mdp_annuaire ""' && fail "mot de passe vide accepté sans mot de passe enregistré" || ok "mot de passe vide refusé à la première installation"
printf 'RESCO_LDAP_BIND_PASSWORD=Ancien-Mot-1\n' >"$WORK/resco.env"
yes_no 'valide_mdp_annuaire ""' && ok "mot de passe vide à la relance = celui déjà enregistré est gardé" || fail "relance : mot de passe vide refusé"
rm -f "$WORK/resco.env"

run 'filtre_annuaire "CN=Rendevo (agents)*,OU=Dupont\\, Jean,DC=ville,DC=local"'
FILTRE_ATTENDU='(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))(memberOf:1.2.840.113556.1.4.1941:=CN=Rendevo \28agents\29\2a,OU=Dupont\5c, Jean,DC=ville,DC=local))'
[[ "$OUT" == "$FILTRE_ATTENDU" ]] && ok "filtre construit avec le groupe : comptes actifs, groupes imbriqués, ( ) * \\ codés" || fail "filtre : $OUT"
export FILTRE="$OUT"
yes_no 'valide_filtre_annuaire "$FILTRE"' && ok "ce filtre passe le contrôle de forme de l'application" || fail "filtre construit refusé"
printf 'RESCO_ENV=production\n' >"$WORK/resco.env"
run 'ecrire_reglage RESCO_LDAP_USER_FILTER "$FILTRE"; unset RESCO_LDAP_USER_FILTER; load_env_file "$RESCO_ENV_FILE"; printf "%s" "$RESCO_LDAP_USER_FILTER"'
[[ "$OUT" == "$FILTRE" ]] && grep -qxF "RESCO_LDAP_USER_FILTER='$FILTRE'" "$WORK/resco.env" &&
    ok "filtre relu à l'identique (entre apostrophes : systemd garde les \\28)" || fail "filtre relu « $OUT »"
rm -f "$WORK/resco.env"
for v in "(a=b)(c=d)" "(&(a=b)" " (a=b)" "a=b" "(a=b))("; do
    yes_no "valide_filtre_annuaire '$v'" && fail "filtre « $v » accepté" || ok "filtre « $v » refusé"
done
for v in 0 3 5; do yes_no "valide_seuil '$v'" && ok "seuil $v" || fail "seuil $v refusé"; done
for v in 1 2 abc "" 123456; do yes_no "valide_seuil '$v'" && fail "seuil « $v » accepté" || ok "seuil « $v » refusé"; done
yes_no "valide_fenetre 30" && ! yes_no "valide_fenetre 0" && ok "fenêtre : 30 accepté, 0 refusé" || fail "fenêtre"
run 'attribut_annuaire USERPRINCIPALNAME; attribut_annuaire uid || echo " refusé"'
[[ "$OUT" == "userPrincipalName refusé" ]] && ok "attribut : userPrincipalName (casse corrigée), uid refusé" || fail "attribut : $OUT"
yes_no "valide_ipv4 192.0.2.10" && ! yes_no "valide_ipv4 2001:db8::1" && ! yes_no "valide_ipv4 192.0.2.300" &&
    ok "adresse du contrôleur : IPv4 seulement" || fail "adresse IPv4 du contrôleur"
yes_no "valide_groupe_annuaire 'CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local'" && ! yes_no "valide_groupe_annuaire Rendevo-Agents" &&
    yes_no "valide_groupe_annuaire ''" && ok "groupe : nom complet exigé (vide = pas de groupe)" || fail "groupe d'admission"

# Fichier de l'autorité : PEM, .cer (DER) ou .p7b, converti en PEM ; seuls les certificats sont gardés.
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$A/ca.key" -out "$A/ca.pem" -subj "/CN=Autorite essai" -days 2 2>/dev/null
openssl x509 -in "$A/ca.pem" -outform der -out "$A/ca.cer"
openssl crl2pkcs7 -nocrl -certfile "$A/ca.pem" -outform der -out "$A/ca.p7b"
cat "$A/ca.key" "$A/ca.pem" >"$A/cle-et-ca.pem"
printf 'pas un certificat\n' >"$A/faux.pem"
printf -- '-----BEGIN CERTIFICATE-----\nabime\n-----END CERTIFICATE-----\n' >"$A/abime.pem"
for f in ca.pem ca.cer ca.p7b; do
    yes_no "valide_autorite '$A/$f'" && ok "autorité au format $f acceptée" || fail "autorité $f refusée"
done
for f in faux.pem abime.pem absent.pem; do
    yes_no "valide_autorite '$A/$f'" && fail "autorité $f acceptée" || ok "autorité $f refusée"
done
for f in ca.cer cle-et-ca.pem; do
    run "deposer_autorite '$A/$f' '$A/etc/ldap-ca.pem'"
    [[ "$RC" -eq 0 && "$(stat -c '%a' "$A/etc/ldap-ca.pem")" == "640" ]] && grep -q 'BEGIN CERTIFICATE' "$A/etc/ldap-ca.pem" &&
        ! grep -q 'PRIVATE KEY' "$A/etc/ldap-ca.pem" && openssl x509 -in "$A/etc/ldap-ca.pem" -noout 2>/dev/null &&
        ok "$f déposé en PEM, 0640, sans rien d'autre que les certificats" || fail "dépôt de $f : $OUT"
done

# /etc/hosts : une ligne de l'assistant, remplacée à la relance ; une ligne de la DSI n'est jamais touchée.
printf '127.0.0.1\tlocalhost\n192.0.2.99  dc2.ville.fr\n' >"$A/hosts"
run 'inscrire_controleur 192.0.2.10 dc1.ville.fr; inscrire_controleur 192.0.2.11 dc1.ville.fr; ip_dans_hosts dc1.ville.fr'
[[ "$(grep -c 'dc1.ville.fr' "$A/hosts")" -eq 1 && "$OUT" == *"192.0.2.11" ]] && grep -q '^192.0.2.11  dc1.ville.fr  # Rendevo' "$A/hosts" &&
    ok "contrôleur inscrit dans /etc/hosts, une seule ligne après la relance" || fail "hosts : $OUT / $(cat "$A/hosts")"
cp "$A/hosts" "$A/hosts.avant"
run 'inscrire_controleur 192.0.2.12 DC2.ville.fr'
cmp -s "$A/hosts" "$A/hosts.avant" && [[ "$OUT" == *"192.0.2.99"*"laissée telle quelle"* ]] &&
    ok "ligne de la DSI pour ce nom : jamais touchée, avertissement" || fail "ligne de la DSI : $OUT"
printf "# Your system has configured 'manage_etc_hosts' as True.\n127.0.0.1 localhost\n" >"$A/hosts"
run 'inscrire_controleur 192.0.2.10 dc1.ville.fr'
[[ "$OUT" == *"cloud-init"*"hosts.debian.tmpl"* ]] && ok "/etc/hosts géré par cloud-init : avertissement" || fail "cloud-init : $OUT"

# Fichier de réponses complet, puis mise en place (resco.env, autorité, unités) comme à l'étape 6.
printf 'RESCO_ENV=production\n' >"$A/etc/resco.env"
chmod 0640 "$A/etc/resco.env"
printf '127.0.0.1\tlocalhost\n' >"$A/hosts"
cp "$REPO/deploy/nginx/resco-http.inc" "$A/nginx/snippets/"
reponses_annuaire() {  # reponses_annuaire FICHIER [lignes ajoutées…]
    local f="$1"; shift
    { printf 'DOMAINE=rdv.ville.fr\nANNUAIRE=oui\nANNUAIRE_ADRESSE=dc1.ville.fr\nANNUAIRE_IP=192.0.2.10\n'
      printf 'ANNUAIRE_AUTORITE=%s\nANNUAIRE_COMPTE=CN=svc-resco,OU=Comptes de service,DC=ville,DC=local\n' "$A/ca.cer"
      printf 'ANNUAIRE_MOT_DE_PASSE=Svc-Resco_Test-1\nANNUAIRE_BASE=OU=Agents,DC=ville,DC=local\n'
      printf 'ANNUAIRE_GROUPE=CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local\nANNUAIRE_FILTRE=\nANNUAIRE_ATTRIBUT=mail\n'
      printf 'ANNUAIRE_SEUIL=5\nANNUAIRE_FENETRE=30\n'
      printf '%s\n' "$@"; } >"$f"
    chmod 0600 "$f"
}
annuaire() {  # annuaire FICHIER 'code' : questions lues dans FICHIER, puis le code ; RC et OUT.
    OUT="$(F="$1" RESCO_ENV_FILE="$A/etc/resco.env" RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"
        systemctl() { echo "(systemctl $*)"; }; PREPARATION=0; lire_reponses "$F"; poser_les_questions; set +e; eval "$2"' _ "$REPO" "$2" 2>&1 </dev/null)"
    RC=$?
}
reponses_annuaire "$A/r1.conf"
annuaire "$A/r1.conf" 'recapitulatif; regler_annuaire "$1"'
[[ "$RC" -eq 0 && "$OUT" == *"ANNUAIRE_ADRESSE       ldaps://dc1.ville.fr:636"* && "$OUT" == *"ANNUAIRE_MOT_DE_PASSE  (renseigné, non affiché)"* &&
    "$OUT" != *"Svc-Resco_Test-1"* ]] && ok "récapitulatif : adresse complétée, mot de passe jamais affiché" || fail "récapitulatif : $OUT"
LU="$(RESCO_ENV_FILE="$A/etc/resco.env" bash -c '. "$1/scripts/lib/common.sh"; load_env_file "$RESCO_ENV_FILE"
    printf "%s|" "$RESCO_LDAP_URI" "$RESCO_LDAP_CA_FILE" "$RESCO_LDAP_BIND_DN" "$RESCO_LDAP_BIND_PASSWORD" "$RESCO_LDAP_BASE_DN" \
        "$RESCO_LDAP_LOGIN_ATTRIBUTE" "$RESCO_LDAP_AD_LOCKOUT_THRESHOLD" "$RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES" "$RESCO_LDAP_USER_FILTER"' _ "$REPO")"
[[ "$LU" == "ldaps://dc1.ville.fr:636|$A/etc/ldap-ca.pem|CN=svc-resco,OU=Comptes de service,DC=ville,DC=local|Svc-Resco_Test-1|OU=Agents,DC=ville,DC=local|mail|5|30|(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))(memberOf:1.2.840.113556.1.4.1941:=CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local))|" ]] &&
    ok "les neuf variables RESCO_LDAP_* écrites et relues comme systemd les lit" || fail "resco.env : $LU"
[[ "$(tail -n 1 "$A/etc/resco.env")" == "RESCO_LDAP_URI=ldaps://dc1.ville.fr:636" ]] && ok "RESCO_LDAP_URI (l'interrupteur) écrite en dernier" || fail "ordre : $(tail -n 1 "$A/etc/resco.env")"
[[ -f "$A/systemd/resco-ldap-check.service" && -f "$A/systemd/resco-ldap-check.timer" && "$OUT" == *"(systemctl daemon-reload)"* &&
    "$OUT" != *"enable"* ]] && ok "unités du contrôle quotidien installées, minuteur NON activé (après la recette)" || fail "unités : $OUT"
grep -q '^192.0.2.10  dc1.ville.fr  # Rendevo' "$A/hosts" && ok "contrôleur inscrit dans /etc/hosts" || fail "hosts : $(cat "$A/hosts")"

# Relance : lignes vides = valeurs déjà enregistrées ; mot de passe vide = gardé (jamais proposé, jamais réécrit).
printf 'DOMAINE=rdv.ville.fr\nANNUAIRE=oui\nANNUAIRE_ADRESSE=\nANNUAIRE_AUTORITE=\nANNUAIRE_COMPTE=\nANNUAIRE_MOT_DE_PASSE=\nANNUAIRE_BASE=\nANNUAIRE_SEUIL=\nANNUAIRE_FENETRE=\n' >"$A/r2.conf"
chmod 0600 "$A/r2.conf"
cp "$A/etc/resco.env" "$A/resco.env.avant"
annuaire "$A/r2.conf" 'recapitulatif; regler_annuaire "$1"'
[[ "$RC" -eq 0 && "$OUT" == *"ANNUAIRE_ADRESSE       ldaps://dc1.ville.fr:636"* && "$OUT" == *"ANNUAIRE_IP            192.0.2.10"* &&
    "$OUT" == *"(celui déjà enregistré est gardé)"* ]] && cmp -s "$A/etc/resco.env" "$A/resco.env.avant" &&
    ok "relance : valeurs enregistrées reprises, mot de passe gardé, resco.env identique" || fail "relance : $RC $OUT $(diff "$A/resco.env.avant" "$A/etc/resco.env")"

printf 'DOMAINE=rdv.ville.fr\n' >"$A/r3.conf"
annuaire "$A/r3.conf" 'printf "<%s>" "${REP[ANNUAIRE]}" "${REP[ANNUAIRE_ADRESSE]-absente}"'
[[ "$RC" -eq 0 && "$OUT" == *"<non><absente>" ]] && ok "sans réponse : « non », aucune question sur l'annuaire (réglage en place gardé)" || fail "défaut : $OUT"

reponses_annuaire "$A/r4.conf"
chmod 0644 "$A/r4.conf"
OUT="$(F="$A/r4.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"' _ "$REPO" 2>&1)"; RC=$?
[[ "$RC" -ne 0 && "$OUT" == *"chmod 600"* ]] && ok "mot de passe de l'annuaire dans un fichier lisible par tous : refusé" || fail "fichier 0644 accepté : $OUT"
reponses_annuaire "$A/r5.conf" "ANNUAIRE_MOT_DE_PASSE=Secr3t'Annuaire"
annuaire "$A/r5.conf" 'true'
[[ "$RC" -ne 0 && "$OUT" == *"ANNUAIRE_MOT_DE_PASSE"*"non affichée"* && "$OUT" != *"Secr3t"* ]] &&
    ok "mot de passe de l'annuaire refusé sans être recopié" || fail "mot de passe refusé : $OUT"
for ligne in "ANNUAIRE_SEUIL=2" "ANNUAIRE_ADRESSE=ldaps://192.0.2.10" "ANNUAIRE_GROUPE=Rendevo-Agents" "ANNUAIRE_AUTORITE=$A/faux.pem"; do
    reponses_annuaire "$A/r6.conf" "$ligne"
    annuaire "$A/r6.conf" 'true'
    [[ "$RC" -ne 0 && "$OUT" == *"${ligne%%=*}"* ]] && ok "« $ligne » : arrêt qui nomme la clé" || fail "« $ligne » accepté : $OUT"
done
reponses_annuaire "$A/r7.conf" "ANNUAIRE_SEUIL=0" "ANNUAIRE_FENETRE="
annuaire "$A/r7.conf" 'printf "<%s>" "${REP[ANNUAIRE_FENETRE]}"'
[[ "$RC" -eq 0 && "$OUT" == *"<0>" ]] && ok "seuil 0 (jamais de blocage) : pas de fenêtre demandée" || fail "seuil 0 : $OUT"

# Sans chiffrement (décision de la DSI) : ldap:// seulement, aucune autorité demandée ni déposée, RESCO_LDAP_TLS=non.
lire_ldap() {
    LU="$(RESCO_ENV_FILE="$A/etc/resco.env" bash -c '. "$1/scripts/lib/common.sh"; load_env_file "$RESCO_ENV_FILE"
        printf "%s|" "$RESCO_LDAP_URI" "$RESCO_LDAP_TLS" "$RESCO_LDAP_CA_FILE"' _ "$REPO")"
}
reponses_annuaire "$A/r8.conf" "ANNUAIRE_ADRESSE=ldap://dc1.ville.fr" "ANNUAIRE_SANS_CHIFFREMENT=oui" "ANNUAIRE_AUTORITE=$A/absent.pem"
annuaire "$A/r8.conf" 'regler_annuaire "$1"'
lire_ldap
[[ "$RC" -eq 0 && "$LU" == "ldap://dc1.ville.fr:389|non||" && "$OUT" == *"SANS chiffrement"*"en clair"* ]] &&
    ok "sans chiffrement : ldap://…:389, RESCO_LDAP_TLS=non, aucune autorité, avertissement" || fail "sans chiffrement : $RC $LU $OUT"
reponses_annuaire "$A/r9.conf" "ANNUAIRE_ADRESSE=ldaps://dc1.ville.fr" "ANNUAIRE_SANS_CHIFFREMENT=oui"
annuaire "$A/r9.conf" 'regler_annuaire "$1"'
lire_ldap
[[ "$RC" -eq 0 && "$LU" == "ldaps://dc1.ville.fr:636||$A/etc/ldap-ca.pem|" ]] &&
    ok "ldaps:// : toujours chiffré, RESCO_LDAP_TLS vidée, autorité déposée" || fail "retour au chiffrement : $RC $LU $OUT"
reponses_annuaire "$A/r10.conf" "ANNUAIRE_ADRESSE=ldap://dc1.ville.fr" "ANNUAIRE_SANS_CHIFFREMENT=peut-etre"
annuaire "$A/r10.conf" 'true'
[[ "$RC" -ne 0 && "$OUT" == *"ANNUAIRE_SANS_CHIFFREMENT"* ]] && ok "ANNUAIRE_SANS_CHIFFREMENT : oui ou non seulement" || fail "valeur inconnue acceptée : $OUT"

grep -v 'mdp_debut' "$REPO/deploy/nginx/resco-http.inc" >"$A/nginx/snippets/resco-http.inc"
yes_no 'jeton_masque_par_nginx' && fail "resco-http.inc sans masquage du jeton accepté" || ok "resco-http.inc sans masquage du jeton : fonction non ouverte"
cp "$REPO/deploy/nginx/resco-http.inc" "$A/nginx/snippets/"
yes_no 'jeton_masque_par_nginx' && ok "resco-http.inc livré : jeton masqué" || fail "resco-http.inc livré non reconnu"

# Vérifications finales : ldap_check, puis l'unité du contrôle quotidien (jamais laissée « failed »).
printf '#!/bin/sh\necho "$*" >>"%s"\ncase "$1" in show) echo "${STATUT_UNITE:-0}" ;; esac\nexit 0\n' "$A/systemctl.log" >"$A/bin/systemctl"
chmod 755 "$A/bin/systemctl"
verif_annuaire() {  # verif_annuaire CODE_DE_LDAP_CHECK CODE_DE_L_UNITE
    rm -f "$A/systemctl.log"
    OUT="$(PATH="$A/bin:$PATH" STATUT_UNITE="$2" RESCO_ENV_FILE="$A/etc/resco.env" bash -c '. "$1/deploy/assistant.sh"; CODE="$2"
        manage_in() { if [[ "$CODE" == 1 ]]; then echo "[ÉCHEC]     Recherche d'"'"'essai : le filtre ne retient AUCUNE entrée"; fi
            if [[ "$CODE" == 2 ]]; then echo "[ATTENTION] 0 administrateur(s) local(aux) actif(s)"; fi; return "$CODE"; }
        set +e; verifier_annuaire /x' _ "$REPO" "$1" 2>&1)"
}
verif_annuaire 0 0
[[ "$OUT" == *"✓ Connexion par l'annuaire"*"(ldap_check)"* && "$OUT" == *"✓ Contrôle de l'annuaire dans les conditions réelles"* ]] &&
    grep -qx 'start resco-ldap-check.service' "$A/systemctl.log" && grep -qx 'reset-failed resco-ldap-check.service' "$A/systemctl.log" &&
    ok "ldap_check et resco-ldap-check.service réussis : ✓ (unité remise à zéro après le contrôle)" || fail "vérification annuaire : $OUT"
verif_annuaire 2 2
[[ "$OUT" == *"✓ Connexion par l'annuaire"*"avec des avertissements à lire"*"      [ATTENTION] 0 administrateur"* &&
    "$OUT" == *"✓ Contrôle de l'annuaire dans les conditions réelles"* && "$OUT" != *"✗"* ]] &&
    ok "avertissements seulement (code 2, administrateurs de secours pas encore créés) : ✓, avertissements affichés" || fail "code 2 : $OUT"
verif_annuaire 1 1
[[ "$OUT" == *"✗ Connexion par l'annuaire (ldap_check, code 1"*"      [ÉCHEC]     Recherche d'essai"* &&
    "$OUT" == *"✗ Contrôle de l'annuaire dans les conditions réelles du service (resco-ldap-check.service, code 1 ; détail : journalctl"* ]] &&
    ok "ldap_check en échec : ✗, avec la raison affichée" || fail "échec ldap_check : $OUT"
unset RESCO_HOSTS_FILE RESCO_SYSTEMD_DIR RESCO_NGINX_DIR

echo "== 14. Réglages séparés après l'installation : ouverture, annuaire, système (deploy/regler-*.sh)"
for partie in ouverture annuaire systeme; do
    [[ -x "$REPO/deploy/regler-$partie.sh" ]] && grep -q -- "--partie $partie \"\$@\"" "$REPO/deploy/regler-$partie.sh" &&
        "$REPO/deploy/regler-$partie.sh" --aide | grep -q "SEULEMENT" &&
        ok "deploy/regler-$partie.sh : aide, et lance l'assistant pour cette partie seulement" || fail "deploy/regler-$partie.sh"
done
OUT="$("$REPO/deploy/assistant.sh" --partie autre 2>&1)"
[[ "$OUT" == *"--partie attend annuaire, ouverture ou systeme"* ]] && ok "partie inconnue : refusée" || fail "partie inconnue : $OUT"
for partie in ouverture annuaire; do
    OUT="$(RESCO_ENV_FILE="$WORK/absent.env" RESCO_PREFIX="$WORK/absent" bash -c '. "$1/deploy/assistant.sh"; INTERACTIF=1; "partie_$2"' _ "$REPO" "$partie" 2>&1 </dev/null)"
    [[ "$OUT" == *"lancez d'abord l'installation complète"* ]] && ok "$partie sans installation : dit quoi faire" || fail "$partie sans installation : $OUT"
done
run 'REP=(); INTERACTIF=1; demander FRONTAL "Relais" "10.1.10.33" v_frontal <<<"aucun"; printf "[%s]" "${REP[FRONTAL]}"
    unset "REP[FRONTAL]"; demander FRONTAL "Relais" "10.1.10.33" v_frontal <<<""; printf "[%s]" "${REP[FRONTAL]}"
    INTERACTIF=0; demander DOMAINE "Nom" "aucun" v_domaine'
[[ "$OUT" == *"[][10.1.10.33]"*"Réponse invalide"* ]] && ok "« aucun » efface une valeur proposée, seulement là où le vide est permis" || fail "aucun : $OUT"

# Ouverture : passage DERRIÈRE le relais de la DSI, puis retour sans relais (faux système de la partie 10).
prepare_site rdv.ville.fr
cp "$REPO/deploy/nginx/resco-noms-inconnus.conf" "$CD/nginx/sites-available/resco-noms-inconnus"
ln -sfn "$CD/nginx/sites-available/resco-noms-inconnus" "$CD/nginx/sites-enabled/resco-noms-inconnus"
rm -rf "$CD/opt/releases/0.4.0"
mkdir -p "$CD/opt/releases/0.4.0"
ln -sfn "$REPO/deploy" "$CD/opt/releases/0.4.0/deploy"
ln -sfn "$CD/opt/releases/0.4.0" "$CD/opt/current"
ouverture() {  # ouverture RÉPONSES : partie_ouverture à l'écran, sans pare-feu (PREPARATION=0)
    OUT="$(printf '%b' "$1" | PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" \
        RESCO_TLS_DIR="$CD/tls" RESCO_PREFIX="$CD/opt" RESCO_BACKUP_DIR="$CD" RESCO_ASSUME_YES=1 RESCO_SKIP_APT=1 \
        bash -c '. "$1/deploy/assistant.sh"; verifications() { echo "(vérifications)"; }; afficher_infos_relais() { echo "(infos relais)"; }
            INTERACTIF=1; PREPARATION=0; partie_ouverture' _ "$REPO" 2>&1)"
    RC=$?
}
ouverture '\n10.1.10.33\n\n'
SITE="$CD/nginx/sites-available/resco"
[[ "$RC" -eq 0 ]] && grep -qx '    set_real_ip_from 10.1.10.33;' "$SITE" && ! grep -qE '^[[:space:]]*listen[[:space:]]+443' "$SITE" &&
    grep -q 'server_name rdv.ville.fr;' "$SITE" && [[ ! -e "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] &&
    compgen -G "$SITE.avant-*" >/dev/null && [[ "$OUT" == *"Relais de la DSI : aucun, remplacé par : 10.1.10.33"* && "$OUT" == *"(infos relais)"* ]] &&
    ok "ouverture : passage derrière le relais (HTTP, adresse du relais, noms inconnus retirés, ancien site gardé)" || fail "derrière le relais : $RC $OUT"
ouverture '\n\n\n'
[[ "$RC" -eq 0 && "$OUT" != *"Relais de la DSI : "*"remplacé"* ]] && grep -qx '    set_real_ip_from 10.1.10.33;' "$SITE" &&
    ok "ouverture relancée avec Entrée : relais en place gardé" || fail "relance : $RC $OUT"
ouverture '\naucun\n\n\n'
[[ "$RC" -eq 0 ]] && grep -qE '^[[:space:]]*listen[[:space:]]+443' "$SITE" && ! grep -q 'set_real_ip_from' "$SITE" &&
    [[ -L "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] && openssl x509 -in "$CD/tls/fullchain.pem" -noout -checkhost rdv.ville.fr | grep -q 'does match' &&
    ok "ouverture : retour sans relais (HTTPS par nginx, certificat, refus des noms inconnus)" || fail "retour sans relais : $RC $OUT"
cp "$SITE" "$CD/site-avant"
touch "$CD/nginx-refuse"
ouverture '\n10.1.10.33\n\n'
rm -f "$CD/nginx-refuse"
[[ "$RC" -ne 0 && "$OUT" == *"remis comme avant"* ]] && cmp -s "$SITE" "$CD/site-avant" && [[ -L "$CD/nginx/sites-enabled/resco-noms-inconnus" ]] &&
    ok "ouverture : nginx refuse le nouveau site, tout est remis comme avant" || fail "refus de nginx : $RC $OUT"
ouverture 'rdv2.ville.fr\n\n\n\n'
[[ "$RC" -eq 0 ]] && grep -qx 'RESCO_SITE_URL=https://rdv2.ville.fr' "$CD/resco.env" && grep -q 'server_name rdv2.ville.fr;' "$SITE" &&
    ok "ouverture : changement du nom du site" || fail "changement de nom : $RC $OUT"

# Annuaire seul : questions de l'annuaire seulement (pas de « la régler ? »), enregistrement, vérification.
printf 'RESCO_ENV=production\nRESCO_SITE_URL=https://rdv.ville.fr\n' >"$CD/resco.env"
mkdir -p "$CD/nginx/snippets" "$CD/systemd"
cp "$REPO/deploy/nginx/resco-http.inc" "$CD/nginx/snippets/resco-http.inc"
ESSAI_COMPTE="essai-$RANDOM-$RANDOM-compte"
OUT="$(printf 'ldap://srv-ad.ville.fr\noui\n192.0.2.10\nCN=svc,DC=ville,DC=fr\n%s\nDC=ville,DC=fr\n\n\nmail\n0\n' "$ESSAI_COMPTE" |
    PATH="$CD/bin:$PATH" RESCO_ENV_FILE="$CD/resco.env" RESCO_USER=root RESCO_NGINX_DIR="$CD/nginx" RESCO_PREFIX="$CD/opt" \
    RESCO_HOSTS_FILE="$CD/hosts" RESCO_SYSTEMD_DIR="$CD/systemd" RESCO_ASSUME_YES=1 \
    bash -c '. "$1/deploy/assistant.sh"; verifier_annuaire() { echo "(ldap_check)"; }; INTERACTIF=1; partie_annuaire' _ "$REPO" 2>&1)"
RC=$?
[[ "$RC" -eq 0 && "$OUT" != *"la modifier ?"* && "$OUT" != *"Régler maintenant"* && "$OUT" == *"(ldap_check)"* ]] &&
    grep -qx 'RESCO_LDAP_URI=ldap://srv-ad.ville.fr:389' "$CD/resco.env" && grep -qx 'RESCO_LDAP_TLS=non' "$CD/resco.env" &&
    grep -q '^192.0.2.10  srv-ad.ville.fr' "$CD/hosts" && [[ "$OUT" != *"$ESSAI_COMPTE"* ]] &&
    [[ "$OUT" == *"Connexion des agents par l'annuaire réglée"* ]] &&
    ok "annuaire seul : questions de l'annuaire, réglage enregistré, contrôle, réponse secrète jamais affichée" || fail "annuaire seul : $RC $OUT"

# Système seul : paquets, Python, PostgreSQL, heure, mises à jour, vérifications (faux outils du système).
SY="$WORK/systeme"
mkdir -p "$SY/bin"
printf '#!/bin/sh\necho "install ok installed"\n' >"$SY/bin/dpkg-query"
printf '#!/bin/sh\ncase "$1" in show) echo yes ;; esac\nexit 0\n' >"$SY/bin/timedatectl"
for cmd in systemctl pg_isready psql pg_dump pg_restore runuser; do printf '#!/bin/sh\nexit 0\n' >"$SY/bin/$cmd"; done
chmod 755 "$SY/bin/"*
systeme() {
    OUT="$(printf '\nnon\n' | PATH="$SY/bin:$PATH" RESCO_ENV_FILE="$WORK/absent.env" RESCO_PREFIX="$WORK/absent" RESCO_SKIP_APT=1 \
        RESCO_ASSUME_YES=1 bash -c '. "$1/deploy/assistant.sh"; python3() { if [[ "$1" == "-c" ]]; then return 0; fi; echo "Python 3.13.5"; }
            INTERACTIF=1; partie_systeme' _ "$REPO" 2>&1)"
    RC=$?
}
systeme
[[ "$RC" -eq 0 && "$OUT" == *"✓ Paquets Debian présents : python3 python3-venv postgresql nginx"* && "$OUT" == *"✓ Python 3.13"* &&
    "$OUT" == *"✓ PostgreSQL accepte les connexions"* && "$OUT" == *"✓ Heure synchronisée"* &&
    "$OUT" == *"! Mises à jour de sécurité automatiques : non"* && "$OUT" == *"Rendevo n'est pas encore installé"* ]] &&
    ok "système seul : paquets, Python 3.13, PostgreSQL, heure ; avant l'installation, base et site pas encore contrôlés" || fail "système seul : $RC $OUT"
printf '#!/bin/sh\nexit 1\n' >"$SY/bin/dpkg-query"
systeme
[[ "$OUT" == *"✗ Paquets Debian présents : manquent python3 "* && "$OUT" == *"relancez ./deploy/regler-systeme.sh"* ]] &&
    ok "système seul : paquet manquant signalé, avec le script à relancer" || fail "paquet manquant : $OUT"

echo "== 15. Adresse des alertes (pannes et sécurité) : une seule question, jamais une valeur écrite sans réponse"
# alertes <réponses tapées> [code préalable] : question à l'écran puis enregistrement ; VUES = les deux réglages écrits.
alertes() {
    OUT="$(printf '%b' "$1" | WORK_INSTALLE="$WORK/installe" RESCO_ENV_FILE="$WORK/alertes.env" RESCO_USER=root bash -c \
        '. "$1/deploy/assistant.sh"; INTERACTIF=1; eval "$2"; demander_adresse_alertes; recopier_supplements; enregistrer_alertes' _ "$REPO" "${2:-:}" 2>&1)"
    VUES="$(grep -E '^RESCO_(OPS|SECURITY)_ALERT_EMAILS=' "$WORK/alertes.env" | tr -d '"'"'" | sort | paste -sd'|')"
}
env_alertes() { printf 'RESCO_ENV=production\n' >"$WORK/alertes.env"; [[ $# -eq 0 ]] || printf '%s\n' "$@" >>"$WORK/alertes.env"; }
deux() { [[ "$VUES" == "RESCO_OPS_ALERT_EMAILS=$1|RESCO_SECURITY_ALERT_EMAILS=$1" ]]; }

env_alertes; alertes '\n'
deux "dsiinfra@mairie-montlucon.fr" && ok "Entrée : l'adresse proposée, dans les deux réglages" || fail "Entrée : [$VUES] $OUT"
env_alertes; alertes 'pas une adresse\na@ville.fr,\na@ville.fr, b@ville.fr\n'
deux "a@ville.fr,b@ville.fr" && [[ "$(grep -c 'Réponse invalide' <<<"$OUT")" -eq 2 ]] &&
    ok "deux réponses invalides : question reposée ; plusieurs adresses acceptées" || fail "plusieurs : [$VUES] $OUT"
env_alertes; alertes 'aucun\n'
deux "" && [[ "$OUT" == *"administrateurs du site seulement"* ]] && ok "« aucun » : pas d'adresse, et c'est noté" || fail "aucun : [$VUES] $OUT"
env_alertes RESCO_OPS_ALERT_EMAILS=en-place@ville.fr RESCO_SECURITY_ALERT_EMAILS=en-place@ville.fr; alertes '\n'
deux "en-place@ville.fr" && ok "relance : l'adresse déjà en place est proposée et gardée" || fail "en place : [$VUES] $OUT"
env_alertes RESCO_OPS_ALERT_EMAILS=exploitation@ville.fr RESCO_SECURITY_ALERT_EMAILS=rssi@ville.fr; alertes 'autre@ville.fr\n'
[[ "$VUES" == "RESCO_OPS_ALERT_EMAILS=exploitation@ville.fr|RESCO_SECURITY_ALERT_EMAILS=rssi@ville.fr" && "$OUT" == *"gardées"* ]] &&
    ok "deux adresses différentes réglées à la main : gardées, sans question" || fail "différentes : [$VUES] $OUT"
env_alertes; alertes '\n' 'SUPPLEMENTS=(RESCO_OPS_ALERT_EMAILS=gardee@ville.fr RESCO_SECURITY_ALERT_EMAILS=gardee@ville.fr)'
deux "gardee@ville.fr" && ok "adresse gardée à la désinstallation : proposée" || fail "gardée : [$VUES] $OUT"
env_alertes; alertes 'neuve@ville.fr\n' 'SUPPLEMENTS=(RESCO_OPS_ALERT_EMAILS=gardee@ville.fr RESCO_SECURITY_ALERT_EMAILS=gardee@ville.fr)'
deux "neuve@ville.fr" && ok "la réponse tapée l'emporte sur l'adresse gardée" || fail "réponse contre gardée : [$VUES] $OUT"
mkdir -p "$WORK/installe/current"
env_alertes RESCO_OPS_ALERT_EMAILS= RESCO_SECURITY_ALERT_EMAILS=; alertes '\n' 'RESCO_PREFIX="$WORK_INSTALLE"'
deux "" && [[ "$OUT" != *"dsiinfra"* ]] && ok "relance après « aucun » : Entrée garde « aucun »" || fail "aucun gardé : [$VUES] $OUT"
env_alertes; alertes '\n' 'RESCO_PREFIX="$WORK_INSTALLE"'
deux "dsiinfra@mairie-montlucon.fr" && ok "serveur installé avant la 1.5.0 : l'adresse est proposée" || fail "avant 1.5.0 : [$VUES] $OUT"
env_alertes; alertes 'a..b@ville..fr\naucun\n'
[[ "$OUT" == *"Réponse invalide"* ]] && deux "" && ok "deux points de suite : refusé" || fail "points : [$VUES] $OUT"
env_alertes; alertes '' 'INTERACTIF=0; REP[ALERTES_EMAIL]=aucun'
deux "" && ok "fichier de réponses, « aucun » : accepté" || fail "aucun dans le fichier : [$VUES] $OUT"
env_alertes; alertes '' 'INTERACTIF=0'
[[ -z "$VUES" ]] && ok "fichier de réponses sans adresse : rien n'est écrit" || fail "sans réponse : [$VUES] $OUT"
env_alertes; alertes '' 'INTERACTIF=0; REP[ALERTES_EMAIL]="a@ville.fr"'
deux "a@ville.fr" && ok "fichier de réponses avec une adresse : enregistrée" || fail "fichier : [$VUES] $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
