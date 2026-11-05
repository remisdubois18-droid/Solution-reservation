#!/usr/bin/env bash
# =============================================================================
# Test de la rétention de scripts/backup.sh sur une base PostgreSQL JETABLE : aucune sauvegarde horaire ou
# quotidienne ne dépasse la durée annoncée (35 jours par défaut), même après des jours sans sauvegarde ; le
# fonctionnement normal ne perd aucune sauvegarde ; une durée relevée par l'exploitant est respectée ; les bases mises
# de côté par une restauration depuis plus de 7 jours sont signalées.
#
# Prérequis : un PostgreSQL accessible en super-utilisateur sans mot de passe, pg_dump, pg_restore, psql, être root.
# Usage :  PGTEST_HOST=localhost PGTEST_PORT=5433 PGTEST_SUPERUSER=postgres scripts/tests/test_sauvegarde_retention.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
HOST="${PGTEST_HOST:-localhost}"
PORT="${PGTEST_PORT:-5432}"
SUPER="${PGTEST_SUPERUSER:-postgres}"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root."; exit 2; }

DB="resco_retentiontest"
WORK="$(mktemp -d)"
FAILURES=0
sql() { psql -X -qAt -h "$HOST" -p "$PORT" -U "$SUPER" -d "$1" -c "$2"; }
cleanup() {
    rm -rf "$WORK"
    for d in "$DB" "${DB}_avant_restauration_20250101000000" "${DB}_essai_recent"; do
        sql postgres "DROP DATABASE IF EXISTS \"$d\"" >/dev/null 2>&1
    done
}
trap cleanup EXIT
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

cleanup; WORK="$(mktemp -d)"
sql postgres "CREATE DATABASE \"$DB\"" >/dev/null
sql "$DB" "CREATE TABLE core_booking(id int, ref text); INSERT INTO core_booking SELECT g, repeat('x', 50) FROM generate_series(1, 200) g" >/dev/null
printf 'RESCO_DB_NAME=%s\nRESCO_DB_USER=%s\nRESCO_DB_HOST=%s\nRESCO_DB_PORT=%s\n' "$DB" "$SUPER" "$HOST" "$PORT" >"$WORK/resco.env"

# fausses_sauvegardes TYPE NOMBRE ÉCART_EN_HEURES DÉCALAGE_EN_HEURES : fichiers datés dans le passé (le nom fait foi).
fausses_sauvegardes() {
    local i stamp
    for ((i = 0; i < $2; i++)); do
        stamp="$(date -u -d "-$(($4 + i * $3)) hours" +%Y%m%dT%H%M%SZ)"
        printf 'faux' >"$WORK/b/resco-$stamp-$1.dump"
        printf 'faux' >"$WORK/b/resco-$stamp-$1.dump.sha256"
    done
}
sauvegarde() {
    OUT="$(RESCO_ENV_FILE="$WORK/resco.env" RESCO_USER=root "$@" "$REPO/scripts/backup.sh" --dir "$WORK/b" --type quotidienne 2>&1)"
    RC=$?
}
# plus_vieille TYPE : âge en jours de la plus ancienne sauvegarde de ce type.
plus_vieille() {
    local f
    f="$(find "$WORK/b" -maxdepth 1 -name "resco-*Z-$1.dump" | sort | head -n 1)"
    [[ -n "$f" ]] || { echo 0; return; }
    f="$(basename "$f" | sed -E 's/^resco-([0-9]{8})T([0-9]{2})([0-9]{2})([0-9]{2})Z.*/\1 \2:\3:\4/')"
    echo $((($(date -u +%s) - $(date -u -d "$f" +%s)) / 86400))
}

echo "== 1. Des jours sans sauvegarde : rien ne dépasse 35 jours"
mkdir -p "$WORK/b"
fausses_sauvegardes quotidienne 35 48 24      # une tous les deux jours : la plus vieille a 70 jours
fausses_sauvegardes horaire 48 1 1500         # 48 horaires vieilles de plus de 60 jours (serveur arrêté)
sauvegarde env
[[ "$RC" -eq 0 ]] && ok "sauvegarde réussie" || fail "sauvegarde : $OUT"
[[ "$(plus_vieille quotidienne)" -le 35 ]] && ok "quotidiennes : la plus ancienne a $(plus_vieille quotidienne) jours (35 au plus)" ||
    fail "quotidienne de $(plus_vieille quotidienne) jours gardée"
[[ -z "$(find "$WORK/b" -name '*-horaire.dump')" && -z "$(find "$WORK/b" -name '*-horaire.dump.sha256')" ]] &&
    ok "horaires de plus de 35 jours supprimées (avec leur empreinte)" || fail "horaires anciennes gardées"
[[ -n "$(find "$WORK/b" -newer "$WORK/resco.env" -name 'resco-*-quotidienne.dump')" ]] && ok "la sauvegarde du jour est gardée" || fail "sauvegarde du jour absente"

echo "== 2. Fonctionnement normal : rien de plus n'est supprimé"
rm -rf "$WORK/b"; mkdir -p "$WORK/b"
fausses_sauvegardes quotidienne 34 24 24      # une par jour, de 1 à 34 jours
fausses_sauvegardes horaire 47 1 1
sauvegarde env
[[ "$(find "$WORK/b" -name '*-quotidienne.dump' | wc -l)" -eq 35 && "$(find "$WORK/b" -name '*-horaire.dump' | wc -l)" -eq 47 ]] &&
    ok "35 quotidiennes et 47 horaires gardées" || fail "quotidiennes : $(find "$WORK/b" -name '*-quotidienne.dump' | wc -l), horaires : $(find "$WORK/b" -name '*-horaire.dump' | wc -l)"

echo "== 3. Durée relevée par l'exploitant (RESCO_BACKUP_KEEP_DAILY=60) : respectée"
rm -rf "$WORK/b"; mkdir -p "$WORK/b"
fausses_sauvegardes quotidienne 50 24 24
sauvegarde env RESCO_BACKUP_KEEP_DAILY=60
[[ "$(find "$WORK/b" -name '*-quotidienne.dump' | wc -l)" -eq 51 ]] && ok "50 jours de quotidiennes gardés" || fail "quotidiennes : $(find "$WORK/b" -name '*-quotidienne.dump' | wc -l)"
sleep 1
sauvegarde env RESCO_BACKUP_KEEP_DAILY=60 RESCO_BACKUP_MAX_AGE_DAYS=abc
[[ "$RC" -ne 0 && "$OUT" == *"nombre entier attendu"* ]] && ok "réglage d'âge invalide : refus clair" || fail "réglage invalide : $OUT"

echo "== 4. Bases mises de côté par une restauration : signalées après 7 jours"
sql postgres "CREATE DATABASE \"${DB}_avant_restauration_20250101000000\"" >/dev/null
sql postgres "CREATE DATABASE \"${DB}_essai_recent\"" >/dev/null
sql postgres "COMMENT ON DATABASE \"${DB}_essai_recent\" IS 'Rendevo : base d’essai créée par resco-restore --nouvelle-base le $(date +%F)'" >/dev/null
sauvegarde env
[[ "$RC" -eq 0 && "$OUT" == *"${DB}_avant_restauration_20250101000000"*"resco-restore --nettoyer"* ]] &&
    ok "ancienne base de plus de 7 jours signalée, avec la commande de nettoyage" || fail "signalement : $OUT"
[[ "$OUT" != *"${DB}_essai_recent"* ]] && ok "base mise de côté aujourd'hui : pas encore signalée" || fail "base récente signalée"
sql postgres "COMMENT ON DATABASE \"${DB}_essai_recent\" IS 'Rendevo : base d’essai créée par resco-restore --nouvelle-base le 2026-01-02'" >/dev/null
sleep 1  # le nom d'une sauvegarde porte la seconde
sauvegarde env
[[ "$OUT" == *"${DB}_essai_recent"* ]] && ok "base d'essai oubliée depuis des mois : signalée" || fail "base d'essai ancienne non signalée : $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
