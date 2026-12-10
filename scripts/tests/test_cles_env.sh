#!/usr/bin/env bash
# =============================================================================
# Test de ensure_generated_key (scripts/lib/common.sh), qui génère RESCO_TOTP_KEY dans /etc/resco/resco.env pendant
# deploy/install.sh et deploy/upgrade.sh (relecture C×D), et de ranger_fichier_env (remise en ordre du fichier d'une
# installation précédente, valeurs inchangées).
#
# Garantie vérifiée : la fonction lit la valeur QUE VOIENT systemd et l'application (load_env_file : espaces en tête
# admis, DERNIÈRE ligne retenue). Une clé en service n'est jamais remplacée ni masquée ; une ligne en double ou mal
# formée qui laisserait le service sans clé arrête le script SANS toucher au fichier (on ne devine pas).
#
# Prérequis : bash, coreutils, python3, être root (la fonction donne le fichier à root:resco). Ni réseau, ni base.
# Usage :  sudo scripts/tests/test_cles_env.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») et commandes passées entre apostrophes à « bash -c » :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (la fonction change le propriétaire du fichier)."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

ENV_FILE="$WORK/resco.env"
KEY="CLE-EXISTANTE-0123456789-0123456789-0123456789"
# run_key : appelle ensure_generated_key RESCO_TOTP_KEY sur $ENV_FILE ; RC = code de retour, OUT = messages.
run_key() {
    OUT="$(RESCO_ENV_FILE="$ENV_FILE" RESCO_USER=root bash -c '. "$1/scripts/lib/common.sh"; ensure_generated_key RESCO_TOTP_KEY' _ "$REPO" 2>&1)"
    RC=$?
}
# Valeur que retient systemd (même règle que load_env_file : dernière ligne, espaces en tête admis).
effective() {
    RESCO_ENV_FILE="$ENV_FILE" bash -c '. "$1/scripts/lib/common.sh"; unset RESCO_TOTP_KEY; load_env_file "$RESCO_ENV_FILE"; printf "%s" "${RESCO_TOTP_KEY:-}"' _ "$REPO"
}
write_env() { printf "%b" "$1" >"$ENV_FILE"; chmod 0640 "$ENV_FILE"; cp -p "$ENV_FILE" "$WORK/avant"; }
unchanged() { cmp -s "$ENV_FILE" "$WORK/avant"; }

echo "== 1. Clé absente : générée, ajoutée, droits 0640"
write_env 'RESCO_ENV=production\nRESCO_SITE_URL=https://rdv.ville.fr'
run_key
[[ "$RC" -eq 0 ]] && ok "code 0 (clé générée)" || fail "code $RC : $OUT"
[[ "$(effective | wc -c)" -ge 80 ]] && ok "clé vue par systemd" || fail "clé absente après génération"
[[ "$(grep -c '^RESCO_ENV=production$' "$ENV_FILE")" -eq 1 && "$(grep -c '^RESCO_SITE_URL=' "$ENV_FILE")" -eq 1 ]] && ok "autres lignes intactes (fichier sans fin de ligne)" || fail "autres lignes modifiées"
[[ "$(stat -c '%a' "$ENV_FILE")" == "640" ]] && ok "droits 0640" || fail "droits $(stat -c '%a' "$ENV_FILE")"

echo "== 2. Clé vide (vide, ou guillemets vides) : remplacée sur place"
for empty in 'RESCO_TOTP_KEY=' 'RESCO_TOTP_KEY=""' "RESCO_TOTP_KEY=''"; do
    write_env "RESCO_ENV=production\n$empty\nRESCO_DB_NAME=resco\n"
    run_key
    [[ "$RC" -eq 0 && "$(grep -c '^RESCO_TOTP_KEY=' "$ENV_FILE")" -eq 1 && "$(effective | wc -c)" -ge 80 ]] && ok "« $empty » remplacée" || fail "« $empty » : code $RC, $OUT"
done

echo "== 3. Clé existante : jamais modifiée"
write_env "RESCO_TOTP_KEY=$KEY\n"
run_key
[[ "$RC" -eq 1 ]] && unchanged && ok "code 1, fichier intact" || fail "code $RC, fichier modifié ?"

echo "== 4. Ligne vide PUIS la vraie clé (systemd retient la dernière) : rien n'est modifié"
write_env "RESCO_TOTP_KEY=\nRESCO_ENV=production\nRESCO_TOTP_KEY=$KEY\n"
run_key
[[ "$RC" -eq 1 ]] && unchanged && [[ "$(effective)" == "$KEY" ]] && ok "clé en service conservée" || fail "clé en service touchée (code $RC) : $OUT"

echo "== 5. Ligne indentée qui porte la clé : rien n'est ajouté par-dessus"
write_env "  RESCO_TOTP_KEY=$KEY\n"
run_key
[[ "$RC" -eq 1 ]] && unchanged && [[ "$(effective)" == "$KEY" ]] && ok "clé en service non masquée" || fail "clé masquée (code $RC) : $OUT"

echo "== 6. Lignes en double ou mal formées qui laissent le service SANS clé : arrêt, fichier intact"
for bad in "RESCO_TOTP_KEY=$KEY\nRESCO_TOTP_KEY=\n" "  RESCO_TOTP_KEY=\n" "RESCO_TOTP_KEY = \n"; do
    write_env "RESCO_ENV=production\n$bad"
    run_key
    [[ "$RC" -ne 0 ]] && [[ "$OUT" == *"en double ou mal formée"* ]] && unchanged && ok "arrêt sans modification ($(printf '%s' "$bad" | head -c 30)…)" || fail "cas « $bad » : code $RC, $OUT"
done

echo "== 7. Variable déjà exportée par le script appelant : seule compte la valeur du fichier"
write_env "RESCO_ENV=production\n"
OUT="$(RESCO_TOTP_KEY="$KEY" RESCO_ENV_FILE="$ENV_FILE" RESCO_USER=root bash -c '. "$1/scripts/lib/common.sh"; ensure_generated_key RESCO_TOTP_KEY' _ "$REPO" 2>&1)"
RC=$?
[[ "$RC" -eq 0 && "$(effective | wc -c)" -ge 80 ]] && ok "clé écrite dans le fichier" || fail "code $RC : $OUT"

# --- ranger_fichier_env : fichier d'une installation précédente remis dans l'ordre du modèle, valeurs inchangées ---------
MODELE="$REPO/deploy/env/resco.env.example"
run_ranger() {
    OUT="$(RESCO_ENV_FILE="$ENV_FILE" RESCO_USER=root bash -c '. "$1/scripts/lib/common.sh"; ranger_fichier_env "$2"' _ "$REPO" "$MODELE" 2>&1)"
    RC=$?
}
# toutes_valeurs FICHIER CLÉS_DE : valeurs vues par systemd et l'application (load_env_file) dans FICHIER, une par ligne,
# pour chaque réglage écrit dans CLÉS_DE (l'ancien fichier).
toutes_valeurs() {
    bash -c '. "$1/scripts/lib/common.sh"; keys="$(sed -nE "s/^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=.*/\1/p" "$3" | sort -u)"
        valeurs_env "$2" $keys' _ "$REPO" "$1" "$2"
}

echo "== 8. Ancien fichier (exemples en commentaire, valeurs ajoutées à la fin) : remis dans l'ordre, valeurs identiques"
write_env "# ancien en-tête\n#RESCO_MAIL_FROM=Exemple <x@exemple.fr>\nRESCO_ENV=production\nRESCO_SECRET_KEY=$KEY\n#RESCO_SMTP_PORT=587\nRESCO_SITE_URL=https://rdv.ville.fr\nRESCO_ALLOWED_HOSTS=rdv.ville.fr\n  RESCO_TOTP_KEY=$KEY-totp\nRESCO_LINK_KEY=\nRESCO_LINK_KEY=$KEY-lien\nRESCO_MAIL_FROM='Conservatoire <ne-pas-repondre@ville.fr>'\nRESCO_SMTP_HOST=smtp.ville.fr\nRESCO_SMTP_PORT = 465\nRESCO_HSTS_SECONDS=300\nRESCO_BACKUP_KEEP_DAILY=20"
run_ranger
[[ "$RC" -eq 0 ]] && ok "code 0 (remis en ordre)" || fail "code $RC : $OUT"
[[ "$(toutes_valeurs "$ENV_FILE" "$WORK/avant")" == "$(toutes_valeurs "$WORK/avant" "$WORK/avant")" ]] && ok "chaque réglage vaut exactement ce qu'il valait" || fail "une valeur a changé"
[[ "$(grep -c '^#RESCO_' "$ENV_FILE")" -eq 0 ]] && ok "plus aucun ancien exemple en commentaire" || fail "anciens exemples restés"
[[ "$(sed -n 's/=.*//p' "$ENV_FILE" | grep -v '^#' | head -n 3 | paste -sd ' ')" == "RESCO_ENV RESCO_SECRET_KEY RESCO_LINK_KEY" ]] && ok "ordre du modèle" || fail "ordre : $(sed -n 's/=.*//p' "$ENV_FILE" | head -n 5 | paste -sd ' ')"
grep -qxF "RESCO_MAIL_FROM='Conservatoire <ne-pas-repondre@ville.fr>'" "$ENV_FILE" && grep -qxE 'RESCO_SMTP_PORT= ?465' "$ENV_FILE" && grep -qxF "RESCO_TOTP_KEY=$KEY-totp" "$ENV_FILE" && ok "valeurs recopiées à leur place, telles qu'écrites (guillemets gardés)" || fail "valeurs mal recopiées"
[[ "$(grep -c '^RESCO_LINK_KEY=' "$ENV_FILE")" -eq 1 ]] && grep -qxF "RESCO_LINK_KEY=$KEY-lien" "$ENV_FILE" && ok "ligne en double : la valeur en service gardée, une seule ligne" || fail "double mal traité"
[[ "$(tail -n 2 "$ENV_FILE" | paste -sd ' ')" == "RESCO_HSTS_SECONDS=300 RESCO_BACKUP_KEEP_DAILY=20" ]] && ok "réglages hors modèle gardés à la fin" || fail "fin : $(tail -n 2 "$ENV_FILE" | paste -sd ' ')"
grep -qxF 'RESCO_DB_NAME=resco' "$ENV_FILE" && grep -qxF 'RESCO_OIDC_ISSUER=' "$ENV_FILE" &&
    ok "réglage absent de l'ancien fichier : ligne du modèle (sa valeur par défaut, ou vide)" || fail "réglage absent mal écrit"
[[ "$(stat -c '%a' "$ENV_FILE")" == "640" ]] && ok "droits 0640" || fail "droits $(stat -c '%a' "$ENV_FILE")"

echo "== 9. Relancé sur un fichier déjà en ordre : code 2, fichier intact"
cp -p "$ENV_FILE" "$WORK/avant"
run_ranger
[[ "$RC" -eq 2 ]] && unchanged && ok "rien n'est réécrit" || fail "code $RC, fichier modifié ?"

echo "== 10. Fichier neuf (modèle) : déjà en ordre"
cp "$MODELE" "$ENV_FILE"; cp -p "$ENV_FILE" "$WORK/avant"
run_ranger
[[ "$RC" -eq 2 ]] && unchanged && ok "modèle inchangé" || fail "code $RC"

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
