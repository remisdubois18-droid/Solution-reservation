#!/usr/bin/env bash
# =============================================================================
# Test de scripts/restore.sh sur une base PostgreSQL JETABLE, avec injection d'un échec à chaque
# étape. Vérifie la garantie centrale : la base d'origine n'est JAMAIS perdue, quel que soit l'échec.
#
# Prérequis : un PostgreSQL local accessible en super-utilisateur SANS mot de passe (trust ou socket),
# les commandes psql, pg_dump, pg_restore, createdb, et être root (le script restore.sh l'exige).
#
# Usage :  PGTEST_HOST=localhost PGTEST_PORT=5433 PGTEST_SUPERUSER=postgres scripts/tests/test_restore.sh
#
# Ce test avait été écrit après qu'une revue a montré que restore.sh --remplacer pouvait détruire la
# base de production (piège ERR exécuté deux fois à cause d'un sous-shell). Il doit rester vert.
# =============================================================================
# Les contrôles s'écrivent « condition && ok … || fail … » : ok ne fait qu'un echo (toujours vrai), donc fail
# ne s'exécute que si la condition échoue. L'avertissement SC2015 de shellcheck ne s'applique pas ici.
# shellcheck disable=SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
HOST="${PGTEST_HOST:-localhost}"
PORT="${PGTEST_PORT:-5432}"
SUPER="${PGTEST_SUPERUSER:-postgres}"
export PGHOST="$HOST" PGPORT="$PORT" PGUSER="$SUPER"

[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (restore.sh l'exige)."; exit 2; }

WORK="$(mktemp -d)"
DB="resco_restoretest"
FAILURES=0
trap 'rm -rf "$WORK"; psql -X -qAt -d postgres -c "DROP DATABASE IF EXISTS \"$DB\"" -c "DROP DATABASE IF EXISTS \"${DB}_nouvelle\"" -c "DROP DATABASE IF EXISTS \"${DB}_autre_application\"" >/dev/null 2>&1; for d in $(psql -X -qAt -d postgres -c "SELECT datname FROM pg_database WHERE datname LIKE '"'"'${DB}_avant_restauration_%'"'"'"); do psql -X -qAt -d postgres -c "DROP DATABASE \"$d\"" >/dev/null 2>&1; done' EXIT

ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }
sql()  { psql -X -qAt -d "$1" -c "$2"; }
db_exists() { [[ "$(sql postgres "SELECT 1 FROM pg_database WHERE datname='$1'")" == "1" ]]; }

# --- Faux environnement d'installation -------------------------------------------------------
PREFIX="$WORK/opt"; mkdir -p "$PREFIX/releases/1.0.0/venv/bin" "$WORK/etc" "$WORK/backups"
ln -s "$PREFIX/releases/1.0.0" "$PREFIX/current"
cat >"$WORK/etc/resco.env" <<ENV
RESCO_DB_NAME=$DB
RESCO_DB_USER=$SUPER
RESCO_DB_HOST=$HOST
RESCO_DB_PORT=$PORT
RESCO_ENV=production
RESCO_SITE_URL=https://test.invalid
ENV
# Faux « python » : manage.py migrate / neutralize_mail_queue réussissent ou échouent selon FAIL_STEP.
cat >"$PREFIX/releases/1.0.0/venv/bin/python" <<'PY'
#!/usr/bin/env bash
# $1 = manage.py, $2 = commande
[[ "${FAIL_STEP:-}" == "$2" ]] && { echo "échec simulé de $2" >&2; exit 1; }
exit 0
PY
chmod +x "$PREFIX/releases/1.0.0/venv/bin/python"
: >"$PREFIX/releases/1.0.0/manage.py"
# Faux curl : le contrôle de santé final réussit.
mkdir -p "$WORK/bin"; printf '#!/usr/bin/env bash\necho "{\\"status\\": \\"ok\\"}"\n' >"$WORK/bin/curl"; chmod +x "$WORK/bin/curl"
printf '#!/usr/bin/env bash\nexit 0\n' >"$WORK/bin/systemctl"; chmod +x "$WORK/bin/systemctl"

run_restore() {  # run_restore <arguments restore.sh…>
    PATH="$WORK/bin:$PATH" RESCO_PREFIX="$PREFIX" RESCO_ETC="$WORK/etc" RESCO_ENV_FILE="$WORK/etc/resco.env" \
        RESCO_USER=root RESCO_PG_ADMIN_CMD="psql -h $HOST -p $PORT -U $SUPER" RESCO_ASSUME_YES=1 \
        "$REPO/scripts/restore.sh" "$@" >"$WORK/last.log" 2>&1
}
fresh_production_db() {  # base « de production » avec une donnée POSTÉRIEURE à la sauvegarde
    sql postgres "DROP DATABASE IF EXISTS \"$DB\"" >/dev/null
    sql postgres "CREATE DATABASE \"$DB\"" >/dev/null
    sql "$DB" "CREATE TABLE core_booking(id int, ref text); CREATE TABLE core_staffuser(id int); CREATE TABLE core_teacher(id int);
               CREATE TABLE core_outboundemail(id int); INSERT INTO core_booking VALUES (1,'AVANT-SAUVEGARDE')" >/dev/null
}
make_backup() {
    DUMP="$WORK/backups/resco-20261015T080000Z-test.dump"
    pg_dump -Fc -d "$DB" -f "$DUMP" && (cd "$WORK/backups" && sha256sum "$(basename "$DUMP")" >"$(basename "$DUMP").sha256")
    sql "$DB" "INSERT INTO core_booking VALUES (2,'APRES-SAUVEGARDE-DONNEE-TEMOIN')" >/dev/null
}
witness_survives() {  # la donnée postérieure à la sauvegarde existe-t-elle encore dans la base de production ?
    db_exists "$DB" && [[ "$(sql "$DB" "SELECT count(*) FROM core_booking WHERE ref='APRES-SAUVEGARDE-DONNEE-TEMOIN'" 2>/dev/null)" == "1" ]]
}

echo "== 1. --remplacer : succès"
fresh_production_db; make_backup
if FAIL_STEP="" run_restore --remplacer "$DUMP"; then ok "restore.sh --remplacer réussi"; else fail "échec inattendu (voir $WORK/last.log)"; cat "$WORK/last.log"; fi
[[ "$(sql "$DB" "SELECT count(*) FROM core_booking" 2>/dev/null)" == "1" ]] && ok "base restaurée (état de la sauvegarde)" || fail "contenu restauré inattendu"
OLD="$(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'" | head -1)"
[[ -n "$OLD" && "$(sql "$OLD" "SELECT count(*) FROM core_booking WHERE ref='APRES-SAUVEGARDE-DONNEE-TEMOIN'")" == "1" ]] && ok "ancienne base conservée avec sa donnée témoin" || fail "ancienne base non conservée"

for step in migrate neutralize_mail_queue; do
    echo "== 2. --remplacer : échec simulé de « $step » (le cas qui détruisait la production)"
    for d in $(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'"); do sql postgres "DROP DATABASE \"$d\"" >/dev/null; done
    fresh_production_db; make_backup
    if FAIL_STEP="$step" run_restore --remplacer "$DUMP"; then fail "le script aurait dû échouer"; else ok "le script échoue comme prévu"; fi
    if witness_survives; then ok "LA BASE D'ORIGINE EST INTACTE (donnée témoin présente sous le nom de production)"; else fail "BASE D'ORIGINE PERDUE après échec de $step"; tail -20 "$WORK/last.log"; fi
    n="$(sql postgres "SELECT count(*) FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'")"
    [[ "$n" == "0" ]] && ok "pas de base résiduelle" || fail "$n base(s) « avant_restauration » résiduelle(s)"
done

echo "== 3. --remplacer : sauvegarde tronquée (échec de pg_restore)"
for d in $(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'"); do sql postgres "DROP DATABASE \"$d\"" >/dev/null; done
fresh_production_db; make_backup; head -c 200 "$DUMP" >"$DUMP.cut"; mv "$DUMP.cut" "$DUMP"; rm -f "$DUMP.sha256"
if run_restore --remplacer "$DUMP"; then fail "le script aurait dû refuser une sauvegarde tronquée"; else ok "sauvegarde tronquée refusée"; fi
witness_survives && ok "base d'origine intacte" || fail "BASE D'ORIGINE PERDUE (sauvegarde tronquée)"

echo "== 4. --nouvelle-base : succès, la production n'est pas touchée"
fresh_production_db; make_backup
if run_restore --nouvelle-base "${DB}_nouvelle" "$DUMP"; then ok "restauration dans une base nouvelle"; else fail "échec inattendu"; cat "$WORK/last.log"; fi
witness_survives && ok "base de production intacte" || fail "production modifiée par --nouvelle-base"
db_exists "${DB}_nouvelle" && ok "base d'essai créée" || fail "base d'essai absente"
sql postgres "DROP DATABASE IF EXISTS \"${DB}_nouvelle\"" >/dev/null

echo "== 5. --nouvelle-base : échec de migrate, la base d'essai est supprimée, la production intacte"
fresh_production_db; make_backup
if FAIL_STEP=migrate run_restore --nouvelle-base "${DB}_nouvelle" "$DUMP"; then fail "aurait dû échouer"; else ok "échec attendu"; fi
witness_survives && ok "base de production intacte" || fail "production perdue"

# Ajouté par la relecture C×D : la clé RESCO_TOTP_KEY n'est pas dans la sauvegarde. Si celle du serveur n'ouvre pas les
# secrets restaurés (commande totp_key en échec), la restauration se termine, mais un avertissement le dit (deux fois).
TOTP_WARNING="Secrets de double authentification illisibles"
for mode in nouvelle remplacer; do
    echo "== 6. --$mode : clé de la double authentification qui n'ouvre pas la sauvegarde (avertissement, sans blocage)"
    for d in $(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'"); do sql postgres "DROP DATABASE \"$d\"" >/dev/null; done
    sql postgres "DROP DATABASE IF EXISTS \"${DB}_nouvelle\"" >/dev/null 2>&1  # base d'essai laissée par le cas 5
    fresh_production_db; make_backup
    if [[ "$mode" == "nouvelle" ]]; then set -- --nouvelle-base "${DB}_nouvelle" "$DUMP"; else set -- --remplacer "$DUMP"; fi
    if FAIL_STEP=totp_key run_restore "$@"; then ok "restauration terminée malgré la clé"; else fail "échec inattendu (voir $WORK/last.log)"; tail -20 "$WORK/last.log"; fi
    [[ "$(grep -c "$TOTP_WARNING" "$WORK/last.log")" -ge 2 ]] && ok "avertissement affiché, et répété à la fin" || fail "avertissement de la clé absent"
    sql postgres "DROP DATABASE IF EXISTS \"${DB}_nouvelle\"" >/dev/null 2>&1
    # Ancienne base mise de côté par --remplacer : son nom porte la seconde, une seconde restauration la heurterait.
    for d in $(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'"); do sql postgres "DROP DATABASE \"$d\"" >/dev/null; done
    if FAIL_STEP="" run_restore "$@"; then ok "témoin : restauration sans avertissement"; else fail "échec inattendu du témoin"; fi
    ! grep -q "$TOTP_WARNING" "$WORK/last.log" && ok "aucun avertissement quand la clé ouvre la sauvegarde" || fail "avertissement à tort"
    sql postgres "DROP DATABASE IF EXISTS \"${DB}_nouvelle\"" >/dev/null 2>&1
done

# Ajouté par la revue E×F×G (confirmation par e-mail) : une réservation confirmée après la sauvegarde est de nouveau
# « en attente » dans la base restaurée, échéance passée. extend_unconfirmed doit lui donner une nouvelle échéance
# AVANT que les minuteurs repartent : sinon le premier passage de run_scheduled l'annule sans prévenir personne.
# Le faux « python » et le faux systemctl notent désormais leurs appels, dans l'ordre, dans un même fichier.
CALLS="$WORK/appels.log"
cat >"$PREFIX/releases/1.0.0/venv/bin/python" <<PY
#!/usr/bin/env bash
# \$1 = manage.py, \$2 = commande ; on note aussi la base visée.
echo "manage \$2 \${RESCO_DB_NAME:-}" >>"$CALLS"
[[ "\${FAIL_STEP:-}" == "\$2" ]] && { echo "échec simulé de \$2" >&2; exit 1; }
exit 0
PY
printf '#!/usr/bin/env bash\necho "systemctl $*" >>"%s"\nexit 0\n' "$CALLS" >"$WORK/bin/systemctl"
line_of() { grep -n -m 1 -- "$1" "$CALLS" | cut -d: -f1; }  # numéro de la première ligne d'appels qui correspond
drop_leftovers() {
    for d in $(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'"); do sql postgres "DROP DATABASE \"$d\"" >/dev/null; done
    sql postgres "DROP DATABASE IF EXISTS \"${DB}_nouvelle\"" >/dev/null 2>&1
}

echo "== 7. --nouvelle-base : nouvelle échéance des réservations en attente, dans la base d'essai"
drop_leftovers; fresh_production_db; make_backup; : >"$CALLS"
if FAIL_STEP="" run_restore --nouvelle-base "${DB}_nouvelle" "$DUMP"; then ok "restauration dans une base nouvelle"; else fail "échec inattendu (voir $WORK/last.log)"; tail -20 "$WORK/last.log"; fi
grep -qx "manage extend_unconfirmed ${DB}_nouvelle" "$CALLS" && ok "extend_unconfirmed lancée sur la base d'essai" || fail "extend_unconfirmed non lancée sur la base d'essai"

echo "== 8. --remplacer : nouvelle échéance AVANT le redémarrage des minuteurs"
drop_leftovers; fresh_production_db; make_backup; : >"$CALLS"
if FAIL_STEP="" run_restore --remplacer "$DUMP"; then ok "restore.sh --remplacer réussi"; else fail "échec inattendu (voir $WORK/last.log)"; tail -20 "$WORK/last.log"; fi
extend_at="$(line_of "^manage extend_unconfirmed $DB\$")"
neutralize_at="$(line_of "^manage neutralize_mail_queue $DB\$")"
timers_at="$(line_of '^systemctl start .*resco-scheduler.timer')"
[[ -n "$extend_at" ]] && ok "extend_unconfirmed lancée sur la base restaurée" || fail "extend_unconfirmed non lancée"
[[ -n "$extend_at" && -n "$neutralize_at" && "$extend_at" -gt "$neutralize_at" ]] && ok "après la neutralisation de la file" || fail "ordre inattendu avec neutralize_mail_queue"
[[ -n "$extend_at" && -n "$timers_at" && "$extend_at" -lt "$timers_at" ]] && ok "AVANT le redémarrage des minuteurs" || fail "minuteurs redémarrés avant la nouvelle échéance"

echo "== 9. --remplacer : échec simulé de « extend_unconfirmed » (l'ancienne base est remise en place)"
drop_leftovers; fresh_production_db; make_backup; : >"$CALLS"
if FAIL_STEP=extend_unconfirmed run_restore --remplacer "$DUMP"; then fail "le script aurait dû échouer"; else ok "le script échoue comme prévu"; fi
witness_survives && ok "LA BASE D'ORIGINE EST INTACTE" || { fail "BASE D'ORIGINE PERDUE après échec de extend_unconfirmed"; tail -20 "$WORK/last.log"; }
[[ -z "$(sql postgres "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = '$DB'")" ]] &&
    ok "base remise en place : plus marquée « mise de côté » (--nettoyer ne la proposera jamais)" || fail "base de l'application marquée « mise de côté »"
n="$(sql postgres "SELECT count(*) FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'")"
[[ "$n" == "0" ]] && ok "pas de base résiduelle" || fail "$n base(s) « avant_restauration » résiduelle(s)"

# Ajouté par le chantier « installation » (audit 0.3.4, constat securite-exploitation#10) : la base recréée garde la
# protection de l'installation (connexion fermée à PUBLIC) ; les bases mises de côté sont reconnaissables, datées, et
# « --nettoyer » les supprime sans jamais toucher à la base de l'application.
public_connect() { sql postgres "SELECT has_database_privilege('public', '$1', 'CONNECT')"; }
echo "== 10. Bases recréées fermées à PUBLIC, bases mises de côté repérées puis nettoyées"
drop_leftovers; fresh_production_db; make_backup
sql postgres "REVOKE CONNECT ON DATABASE \"$DB\" FROM PUBLIC" >/dev/null
if FAIL_STEP="" run_restore --remplacer "$DUMP"; then ok "restore.sh --remplacer réussi"; else fail "échec inattendu (voir $WORK/last.log)"; tail -20 "$WORK/last.log"; fi
[[ "$(public_connect "$DB")" == "f" ]] && ok "base restaurée : connexion fermée à PUBLIC, comme à l'installation" || fail "base restaurée ouverte à PUBLIC"
OLD="$(sql postgres "SELECT datname FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%'" | head -1)"
[[ "$(sql postgres "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = '$OLD'")" == "Rendevo : ancienne base mise de côté par resco-restore --remplacer le $(date +%F)" ]] &&
    ok "ancienne base marquée et datée" || fail "commentaire de l'ancienne base : $(sql postgres "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = '$OLD'")"
grep -q "resco-restore --nettoyer" "$WORK/last.log" && ok "fin de restauration : la commande de nettoyage est donnée" || fail "commande de nettoyage absente"
if FAIL_STEP="" run_restore --nouvelle-base "${DB}_nouvelle" "$DUMP"; then ok "base d'essai créée"; else fail "base d'essai : échec"; fi
[[ "$(public_connect "${DB}_nouvelle")" == "f" ]] && ok "base d'essai : connexion fermée à PUBLIC" || fail "base d'essai ouverte à PUBLIC"
sql postgres "CREATE DATABASE \"${DB}_avant_restauration_20250101000000\"" >/dev/null  # mise de côté par une version précédente
sql postgres "CREATE DATABASE \"${DB}_autre_application\"" >/dev/null
if run_restore --nettoyer; then ok "--nettoyer réussi"; else fail "--nettoyer : échec"; cat "$WORK/last.log"; fi
n="$(sql postgres "SELECT count(*) FROM pg_database WHERE datname LIKE '${DB}_avant_restauration_%' OR datname = '${DB}_nouvelle'")"
[[ "$n" == "0" ]] && ok "bases mises de côté supprimées (marquées, ou nommées par une version précédente)" || fail "$n base(s) mise(s) de côté restante(s)"
db_exists "$DB" && db_exists "${DB}_autre_application" && ok "base de l'application et base étrangère intactes" || fail "--nettoyer a supprimé une base qu'il ne devait pas toucher"
sql postgres "DROP DATABASE IF EXISTS \"${DB}_autre_application\"" >/dev/null
run_restore --nettoyer && grep -q "Aucune base mise de côté" "$WORK/last.log" && ok "rien à nettoyer : dit clairement" || fail "--nettoyer sans base : $(cat "$WORK/last.log")"

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
