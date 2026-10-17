#!/usr/bin/env bash
# =============================================================================
# Test des refus de deploy/rollback.sh et de l'ordre des étapes de deploy/upgrade.sh (relecture C×D), avec de
# fausses versions installées : rien n'est installé sur la machine, aucune base n'est utilisée.
#
# Garanties vérifiées :
#   1. rollback.sh : un retour arrière refusé par les DONNÉES de la base (essai à blanc, commande
#      essai_retour_arriere : compte Microsoft, secret illisible) est refusé AVANT la sauvegarde et l'arrêt du site ;
#      s'il n'est refusé qu'à l'essai refait site arrêté, le site est REMIS EN SERVICE sans rien avoir modifié ;
#      sans refus, l'annulation des migrations a lieu, dans l'ordre de l'essai ;
#   2. upgrade.sh : si la sauvegarde préalable échoue, /etc/resco/resco.env n'est PAS modifié (« rien n'a été
#      modifié » est vrai) ; une clé générée est rappelée (« coffre ») à la sortie du script, même en échec.
#
# Prérequis : bash, coreutils, python3 (module venv), être root (les scripts l'exigent). Ni réseau, ni base.
# Usage :  sudo scripts/tests/test_retour_et_mise_a_jour.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (rollback.sh et upgrade.sh l'exigent)."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

PLAN_03='[X]  core.0001_initial
[X]  core.0002_staffuser_auth_source
[X]  core.0003_blocage_annulation_masse'
PLAN_04="$PLAN_03
[X]  core.0004_securite_comptes
[X]  core.0005_staffuser_oidc"

# Faux outils : systemctl et curl notent leurs appels ; /sante répond toujours.
mkdir -p "$WORK/bin"
cat >"$WORK/bin/systemctl" <<'SH'
#!/usr/bin/env bash
echo "systemctl $*" >>"$FAKE_LOG"
[[ "$1" == "is-active" ]] && exit 1
exit 0
SH
printf '#!/usr/bin/env bash\necho "{\\"status\\": \\"ok\\"}"\n' >"$WORK/bin/curl"
chmod +x "$WORK/bin/systemctl" "$WORK/bin/curl"

# make_release <version> <plan de showmigrations> : fausse version installée. Son « python » répond à manage.py :
# showmigrations (plan donné), sqlmigrate (toujours réversible), essai_retour_arriere (verdicts successifs de
# DRY_RUN_VERDICTS, « ok » ou « refus »), migrate et le reste (réussite) ; chaque appel est noté dans $FAKE_LOG.
make_release() {
    local dir="$PREFIX/releases/$1"
    mkdir -p "$dir/venv/bin" "$dir/scripts" "$dir/deploy"
    echo "$1" >"$dir/VERSION"
    : >"$dir/manage.py"
    cp -r "$REPO/deploy/systemd" "$dir/deploy/systemd"
    printf '%s\n' "$2" >"$dir/plan"
    cat >"$dir/venv/bin/python" <<SH
#!/usr/bin/env bash
shift  # manage.py
echo "$1 manage.py \$*" >>"\$FAKE_LOG"
case "\$1" in
    showmigrations) cat "$dir/plan" ;;
    essai_retour_arriere)
        n=\$(( \$(cat "\$FAKE_STATE" 2>/dev/null || echo 0) + 1 )); echo "\$n" >"\$FAKE_STATE"
        [[ "\$(echo "\$DRY_RUN_VERDICTS" | cut -d' ' -f"\$n")" == "ok" ]] && exit 0
        echo "Le retour arrière serait refusé (IntegrityError : simulé)." >&2; exit 1 ;;
esac
exit 0
SH
    cat >"$dir/scripts/backup.sh" <<SH
#!/usr/bin/env bash
echo "sauvegarde $1 \$*" >>"\$FAKE_LOG"
[[ "\${FAKE_BACKUP:-ok}" == "ok" ]] || { echo "No space left on device" >&2; exit 1; }
: >"$WORK/sauvegarde.dump"
echo "$WORK/sauvegarde.dump"
SH
    chmod +x "$dir/venv/bin/python" "$dir/scripts/backup.sh"
}
fresh_install() {  # fresh_install <version en service> [<précédente>]
    rm -rf "${WORK:?}/opt" "${WORK:?}/etc" "${WORK:?}/systemd" "${WORK:?}/state" "${WORK:?}/log"
    PREFIX="$WORK/opt"
    mkdir -p "$PREFIX/releases" "$WORK/etc" "$WORK/systemd"
    printf 'RESCO_ENV=production\nRESCO_ALLOWED_HOSTS=rdv.ville.fr\nRESCO_DB_NAME=resco\n' >"$WORK/etc/resco.env"
    make_release 0.3.0 "$PLAN_03"
    make_release 0.4.0 "$PLAN_04"
    ln -s "$PREFIX/releases/$1" "$PREFIX/current"
    if [[ -n "${2:-}" ]]; then ln -s "$PREFIX/releases/$2" "$PREFIX/previous"; fi
    : >"$WORK/log"
}
run() {  # run <script> <arguments…> : RC = code de sortie, sortie dans $WORK/out
    PATH="$WORK/bin:$PATH" RESCO_PREFIX="$PREFIX" RESCO_ETC="$WORK/etc" RESCO_ENV_FILE="$WORK/etc/resco.env" \
        RESCO_USER=root RESCO_SYSTEMD_DIR="$WORK/systemd" RESCO_ASSUME_YES=1 RESCO_BACKUP_DIR="$WORK/backups" \
        FAKE_LOG="$WORK/log" FAKE_STATE="$WORK/state" "$@" >"$WORK/out" 2>&1 </dev/null
    RC=$?
}
logged() { grep -qF -- "$1" "$WORK/log"; }
line_of() { grep -nF -- "$1" "$WORK/log" | head -n 1 | cut -d: -f1; }

echo "== 1. rollback.sh : refus des données dès l'essai à blanc (site en service)"
fresh_install 0.4.0 0.3.0
DRY_RUN_VERDICTS="refus" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 2 ]] && ok "refusé (code 2)" || fail "code $RC (voir $WORK/out)"
logged "0.4.0 manage.py essai_retour_arriere core=0003_blocage_annulation_masse" && ok "essai à blanc vers core 0003" || fail "essai à blanc absent"
! logged "sauvegarde" && ok "aucune sauvegarde lancée" || fail "sauvegarde lancée avant le refus"
! logged "systemctl stop" && ok "site jamais arrêté" || fail "site arrêté malgré le refus"
! logged "manage.py migrate" && ok "aucune migration annulée" || fail "migration annulée"
grep -q "le site continue de fonctionner" "$WORK/out" && ok "message : le site continue de fonctionner" || fail "message attendu absent"
[[ "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.4.0" ]] && ok "lien « current » inchangé" || fail "lien current modifié"

echo "== 2. rollback.sh : données changées pendant la sauvegarde (refus à l'essai refait site arrêté)"
fresh_install 0.4.0 0.3.0
DRY_RUN_VERDICTS="ok refus" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 2 ]] && ok "refusé (code 2)" || fail "code $RC (voir $WORK/out)"
[[ "$(grep -c "essai_retour_arriere" "$WORK/log")" -eq 2 ]] && ok "deux essais à blanc" || fail "nombre d'essais inattendu"
stop="$(line_of "systemctl stop resco.service")"; start="$(line_of "systemctl start resco.service")"
[[ -n "$stop" && -n "$start" && "$start" -gt "$stop" ]] && ok "site arrêté puis REMIS EN SERVICE" || fail "site laissé arrêté"
logged "systemctl start resco-scheduler.timer" && ok "tâches planifiées relancées" || fail "tâches planifiées non relancées"
! logged "manage.py migrate" && ok "aucune migration annulée" || fail "migration annulée"
[[ "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.4.0" ]] && ok "lien « current » inchangé" || fail "lien current modifié"

echo "== 3. rollback.sh : témoin, sans refus le retour a lieu"
fresh_install 0.4.0 0.3.0
DRY_RUN_VERDICTS="ok ok" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 0 ]] && ok "retour réussi (code 0)" || { fail "code $RC"; tail -20 "$WORK/out"; }
logged "0.4.0 manage.py migrate --noinput core 0003_blocage_annulation_masse" && ok "migrations annulées jusqu'à core 0003" || fail "annulation absente"
[[ "$(line_of "essai_retour_arriere")" -lt "$(line_of "sauvegarde")" ]] && ok "essai à blanc AVANT la sauvegarde" || fail "ordre inattendu"
[[ "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.3.0" ]] && ok "version 0.3.0 en service" || fail "lien current non basculé"

echo "== 4. upgrade.sh : sauvegarde préalable en échec, resco.env intact"
fresh_install 0.3.0
ARCHIVE="$WORK/resco-0.4.0"
rm -rf "$ARCHIVE"; mkdir -p "$ARCHIVE/wheelhouse"
cp -r "$REPO/deploy" "$REPO/scripts" "$ARCHIVE/"
echo "0.4.0" >"$ARCHIVE/VERSION"
cp -p "$WORK/etc/resco.env" "$WORK/env.avant"
FAKE_BACKUP=echec run "$ARCHIVE/deploy/upgrade.sh"
[[ "$RC" -eq 1 ]] && grep -q "rien n'a été modifié" "$WORK/out" && ok "mise à jour abandonnée (code 1)" || fail "code $RC (voir $WORK/out)"
cmp -s "$WORK/etc/resco.env" "$WORK/env.avant" && ok "resco.env NON modifié" || fail "resco.env modifié alors que « rien n'a été modifié »"

echo "== 5. upgrade.sh : clé générée après la sauvegarde, rappel « coffre » à la sortie même en échec"
FAKE_BACKUP=ok run "$ARCHIVE/deploy/upgrade.sh"
[[ "$RC" -ne 0 ]] && ok "installation en échec comme prévu (archive factice)" || fail "réussite inattendue"
grep -q '^RESCO_TOTP_KEY=.\{80,\}' "$WORK/etc/resco.env" && ok "clé générée" || fail "clé absente"
[[ "$(line_of "sauvegarde")" -ge 1 ]] && ok "sauvegarde faite" || fail "sauvegarde absente"
tail -n 3 "$WORK/out" | grep -q "RESCO_TOTP_KEY a été ajoutée" && ok "rappel « coffre » en fin de sortie" || { fail "rappel absent à la sortie"; tail -5 "$WORK/out"; }

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
