#!/usr/bin/env bash
# =============================================================================
# Test de ensure_generated_key (scripts/lib/common.sh), qui génère RESCO_TOTP_KEY dans /etc/resco/resco.env pendant
# deploy/install.sh et deploy/upgrade.sh (relecture C×D).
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

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
