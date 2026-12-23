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
#      modifié » est vrai) ; une clé générée est rappelée (« coffre ») à la sortie du script, même en échec ;
#   3. rollback.sh vers une version dont la base n'a pas les migrations (retour vers la version que l'on vient de
#      quitter) : refusé AVANT toute question, sauvegarde ou arrêt, avec la commande upgrade.sh ; après un retour qui
#      a annulé des migrations, le message final donne upgrade.sh, pas rollback.sh ; sans migration, rollback.sh ;
#   4. upgrade.sh réussie sur un serveur installé avec une version qui n'avait que quatre raccourcis : les raccourcis
#      sont posés, resco-copie-hors-serveur et resco-mise-a-jour compris (avant : seulement par install.sh,
#      « commande introuvable »).
#   5. versions candidates : upgrade.sh passe de la 0.7.0-rc1 à la 0.7.0-rc2, puis de la 0.7.0-rc2 à la 0.7.0, sans
#      demander « version plus ANCIENNE » (il le demande dans l'autre sens) ; rollback.sh ramène la 0.7.0-rc2 à la
#      0.7.0-rc1 en annulant core 0028, 0027 puis 0026 (base ramenée à core 0025) et donne upgrade.sh pour revenir à
#      la rc2.
#   6. archive au même numéro que la version en service : refusée avant toute sauvegarde ; si elle a été fabriquée à
#      partir d'un autre code (repère « commit= » de BUILD-INFO), le message le dit et demande un nouveau numéro.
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
# Code 0.4.0 sur une base restée en 0.3.0 (après un retour arrière qui a annulé ses migrations).
PLAN_04_EN_ATTENTE="$PLAN_03
[ ]  core.0004_securite_comptes
[ ]  core.0005_staffuser_oidc"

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
    pertes_retour_arriere) [[ -z "\${FAKE_PERTES:-}" ]] || printf '%s\n' "\$FAKE_PERTES"; exit "\${FAKE_PERTES_RC:-0}" ;;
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
    rm -rf "${WORK:?}/opt" "${WORK:?}/etc" "${WORK:?}/systemd" "${WORK:?}/state" "${WORK:?}/log" "${WORK:?}/sbin"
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
        RESCO_USER=root RESCO_SYSTEMD_DIR="$WORK/systemd" RESCO_ASSUME_YES="${ASSUME_YES:-1}" RESCO_BACKUP_DIR="$WORK/backups" \
        RESCO_BIN_DIR="$WORK/sbin" RESCO_JOURNALD_DIR="$WORK/journald" RESCO_JOURNALD_MAIN="$WORK/journald.conf" \
        RESCO_NGINX_DIR="$WORK/nginx" RESCO_NGINX_PAGES="$WORK/nginx-pages" \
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
# Migrations de 0.4.0 annulées : rollback.sh refuserait d'y revenir (cas 6), upgrade.sh le fait.
grep -q "cd /root/kit-RESCO-0.4.0/serveur/resco-0.4.0 && ./deploy/upgrade.sh" "$WORK/out" && ! grep -q "rollback.sh 0.4.0" "$WORK/out" &&
    ok "pour revenir à 0.4.0, le message donne upgrade.sh (plus rollback.sh)" || fail "message de retour : $(tail -4 "$WORK/out")"
[[ -L "$WORK/sbin/resco-backup" && ! -e "$WORK/sbin/resco-copie-hors-serveur" ]] &&
    ok "raccourcis : ceux des scripts de la version remise en service" || fail "raccourcis : $(ls -l "$WORK/sbin" 2>&1)"

echo "== 3 ter. rollback.sh : ce que le retour fait perdre est dit avant la confirmation"
fresh_install 0.4.0 0.3.0
FAKE_PERTES='Délai minimal : effacé.' ASSUME_YES=0 DRY_RUN_VERDICTS="ok ok" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -ne 0 ]] && grep -q -- "- Délai minimal : effacé." "$WORK/out" && ! logged "essai_retour_arriere" && ! logged "sauvegarde" &&
    ok "liste affichée, puis sans confirmation rien n'est fait" || { fail "code $RC"; tail -5 "$WORK/out"; }
logged "0.4.0 manage.py pertes_retour_arriere core.0005_staffuser_oidc core.0004_securite_comptes" ||
    logged "0.4.0 manage.py pertes_retour_arriere core.0004_securite_comptes core.0005_staffuser_oidc" &&
    ok "demandée à la version en service, pour les migrations à annuler" || fail "appel : $(grep pertes "$WORK/log")"
fresh_install 0.4.0 0.3.0
DRY_RUN_VERDICTS="ok ok" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 0 ]] && grep -q "Aucun des réglages que ce retour efface" "$WORK/out" && ok "rien à perdre : dit aussi" || fail "code $RC"
fresh_install 0.4.0 0.3.0
FAKE_PERTES_RC=1 DRY_RUN_VERDICTS="ok ok" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 0 ]] && grep -q "seront perdus ou sans effet" "$WORK/out" && ok "commande en échec : avertissement général" || fail "code $RC"

echo "== 3 bis. rollback.sh vers une version sans l'unité d'alerte (resco-alerte@.service, version 1.4.2 et avant)"
fresh_install 0.4.0 0.3.0
rm -f "$PREFIX/releases/0.3.0/deploy/systemd/resco-alerte@.service"
: >"$WORK/systemd/resco-alerte@.service"
echo "ancienne unité" >"$WORK/systemd/resco-ldap-check.service"
DRY_RUN_VERDICTS="ok ok" run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.3.0" ]] &&
    ok "retour réussi malgré l'unité absente de la version" || { fail "code $RC"; tail -20 "$WORK/out"; }
[[ ! -e "$WORK/systemd/resco-alerte@.service" && -f "$WORK/systemd/resco-backup.service" ]] &&
    ok "unité d'alerte retirée, autres unités installées" || fail "unités : $(ls "$WORK/systemd")"
cmp -s "$WORK/systemd/resco-ldap-check.service" "$PREFIX/releases/0.3.0/deploy/systemd/resco-ldap-check.service" &&
    [[ ! -e "$WORK/systemd/resco-ldap-check.timer" ]] &&
    ok "contrôle de l'annuaire déjà en place : unité remise à jour ; minuteur absent : non installé" ||
    fail "resco-ldap-check : $(ls "$WORK/systemd")"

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

echo "== 5 bis. upgrade.sh : adresse des alertes, une seule fois, écrite après la sauvegarde"
alertes_env() { grep -E '^RESCO_(OPS|SECURITY)_ALERT_EMAILS=' "$WORK/etc/resco.env" | tr -d "\"'" | sort | paste -sd'|'; }
fresh_install 0.3.0
run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ -z "$(alertes_env)" ]] && grep -q "Adresse des alertes (pannes et sécurité) non réglée" "$WORK/out" &&
    ok "sans écran ni réponse : rien d'écrit, un rappel" || fail "sans réponse : $(alertes_env) $(tail -5 "$WORK/out")"
fresh_install 0.3.0
FAKE_BACKUP=echec RESCO_ALERTES_REPONSE=a@ville.fr run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ "$RC" -eq 1 && -z "$(alertes_env)" ]] && ok "sauvegarde en échec : adresse pas écrite" || fail "échec : $RC $(alertes_env)"
RESCO_ALERTES_REPONSE="a@ville.fr, b@ville.fr" run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ "$(alertes_env)" == "RESCO_OPS_ALERT_EMAILS=a@ville.fr,b@ville.fr|RESCO_SECURITY_ALERT_EMAILS=a@ville.fr,b@ville.fr" ]] &&
    ok "réponse reçue du script de mise à jour : écrite dans les deux réglages" || fail "réponse : $(alertes_env) $(tail -5 "$WORK/out")"
RESCO_ALERTES_REPONSE=autre@ville.fr run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ "$(alertes_env)" == *"=a@ville.fr,b@ville.fr|"* ]] && ok "adresse déjà réglée : jamais remplacée" || fail "remplacée : $(alertes_env)"
fresh_install 0.3.0
RESCO_ALERTES_REPONSE="" run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ "$(alertes_env)" == "RESCO_OPS_ALERT_EMAILS=|RESCO_SECURITY_ALERT_EMAILS=" ]] && ok "« aucun » : noté vide, la question ne reviendra pas" ||
    fail "aucun : $(alertes_env)"
fresh_install 0.3.0
RESCO_ALERTES_REPONSE="pas-une-adresse" run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ "$RC" -eq 1 && -z "$(alertes_env)" ]] && ! logged "sauvegarde" && ok "adresse invalide : refus avant toute modification" || fail "invalide : $RC $(alertes_env)"

echo "== 6. rollback.sh vers une version dont la base n'a pas les migrations : refus, upgrade.sh conseillé"
fresh_install 0.3.0 0.4.0
printf '%s\n' "$PLAN_04_EN_ATTENTE" >"$PREFIX/releases/0.4.0/plan"
run "$REPO/deploy/rollback.sh" 0.4.0
[[ "$RC" -eq 1 ]] && ok "refusé (code 1 : rien de changé)" || fail "code $RC (voir $WORK/out)"
grep -q "2 migration(s) que la base n'a pas encore" "$WORK/out" && grep -q "cd /root/kit-RESCO-0.4.0/serveur/resco-0.4.0 && ./deploy/upgrade.sh" "$WORK/out" &&
    ok "message : migrations manquantes, commande upgrade.sh donnée" || fail "message : $(cat "$WORK/out")"
! grep -q "Confirmer le retour" "$WORK/out" && ok "refus avant la question de confirmation" || fail "question posée avant le refus"
! logged "sauvegarde" && ! logged "systemctl" && ! logged "manage.py migrate" &&
    ok "ni sauvegarde, ni arrêt du site, ni migration" || fail "action avant le refus : $(cat "$WORK/log")"
[[ "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.3.0" ]] && ok "lien « current » inchangé" || fail "lien current modifié"
fresh_install 0.3.0 0.4.0
printf '%s\n' "$PLAN_04_EN_ATTENTE" >"$PREFIX/releases/0.4.0/plan"
run "$REPO/deploy/rollback.sh" --ignorer-migrations 0.4.0
[[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.4.0" ]] && grep -q "des pages de cette version échoueront" "$WORK/out" &&
    ok "--ignorer-migrations force toujours la bascule, avec un avertissement" || fail "forçage : code $RC $(tail -5 "$WORK/out")"

echo "== 7. rollback.sh sans migration à annuler : retour possible par rollback.sh, le message le dit"
fresh_install 0.4.0 0.3.0
make_release 0.4.1 "$PLAN_04"
run "$REPO/deploy/rollback.sh" 0.4.1
[[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.4.1" ]] && ok "bascule vers 0.4.1 (même schéma)" || fail "code $RC $(tail -5 "$WORK/out")"
grep -q "Pour revenir à la version 0.4.0 : $PREFIX/releases/0.4.1/deploy/rollback.sh 0.4.0" "$WORK/out" &&
    ok "message : rollback.sh 0.4.0 (aucune migration annulée)" || fail "message : $(tail -4 "$WORK/out")"

echo "== 7 bis. rollback.sh depuis une version restée sans ses migrations : le message donne upgrade.sh, pas rollback.sh"
# Situation de « Si c'est déjà arrivé » (mise-a-jour.md) : 0.4.0 en service sur une base sans ses migrations
# (site en erreur) ; on revient à 0.3.0, qui a le même schéma appliqué : rien à annuler.
fresh_install 0.4.0 0.3.0
printf '%s\n' "$PLAN_04_EN_ATTENTE" >"$PREFIX/releases/0.4.0/plan"
run "$REPO/deploy/rollback.sh" 0.3.0
[[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.3.0" ]] && ok "retour vers 0.3.0 (même schéma appliqué)" || fail "code $RC $(tail -5 "$WORK/out")"
! logged "manage.py migrate" && ok "aucune migration annulée" || fail "migration annulée : $(cat "$WORK/log")"
grep -q "cd /root/kit-RESCO-0.4.0/serveur/resco-0.4.0 && ./deploy/upgrade.sh" "$WORK/out" && ! grep -q "rollback.sh 0.4.0" "$WORK/out" &&
    ok "pour revenir à 0.4.0, le message donne upgrade.sh (jamais la commande qui laisserait le site en erreur)" || fail "message : $(tail -4 "$WORK/out")"

echo "== 8. upgrade.sh réussie : raccourcis posés sur un serveur qui n'en avait que quatre"
fresh_install 0.3.0
mkdir -p "$WORK/sbin"
for raccourci in manage.sh:resco-manage backup.sh:resco-backup restore.sh:resco-restore verify_release.sh:resco-verifier-livraison; do
    ln -s "$PREFIX/current/scripts/${raccourci%%:*}" "$WORK/sbin/${raccourci#*:}"
done
ARCHIVE="$WORK/maj/resco-0.4.0"
rm -rf "$WORK/maj"; mkdir -p "$ARCHIVE/wheelhouse"
cp -r "$REPO/deploy" "$REPO/scripts" "$ARCHIVE/"
echo "0.4.0" >"$ARCHIVE/VERSION"
: >"$ARCHIVE/requirements.txt"
: >"$ARCHIVE/manage.py"
FAKE_BACKUP=ok run "$ARCHIVE/deploy/upgrade.sh" --oui
[[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.4.0" ]] && ok "mise à jour réussie (code 0)" || { fail "code $RC"; tail -20 "$WORK/out"; }
[[ -L "$WORK/sbin/resco-copie-hors-serveur" && "$(readlink "$WORK/sbin/resco-copie-hors-serveur")" == "$PREFIX/current/scripts/copie_hors_serveur.sh" &&
    "$(readlink -f "$WORK/sbin/resco-copie-hors-serveur")" == "$PREFIX/releases/0.4.0/scripts/copie_hors_serveur.sh" ]] &&
    ok "resco-copie-hors-serveur posé, vers le script de la version en service" || fail "raccourci absent : $(ls -l "$WORK/sbin" 2>&1)"
[[ -L "$WORK/sbin/resco-mise-a-jour" && "$(readlink -f "$WORK/sbin/resco-mise-a-jour")" == "$PREFIX/releases/0.4.0/scripts/mise_a_jour.sh" ]] &&
    ok "resco-mise-a-jour posé aussi" || fail "raccourci resco-mise-a-jour absent : $(ls -l "$WORK/sbin" 2>&1)"
for raccourci in resco-manage resco-backup resco-restore resco-verifier-livraison; do
    [[ -L "$WORK/sbin/$raccourci" && -f "$(readlink -f "$WORK/sbin/$raccourci")" ]] || fail "raccourci $raccourci cassé"
done && ok "les quatre anciens raccourcis mènent toujours à un script"
rm -f "$WORK/sbin/resco-manage"; printf '#!/bin/sh\necho enveloppe de la DSI\n' >"$WORK/sbin/resco-manage"
RESCO_BIN_DIR="$WORK/sbin" RESCO_PREFIX="$PREFIX" bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/release.sh"; install_shortcuts "$2"' _ "$REPO" "$PREFIX/releases/0.4.0" >/dev/null 2>&1
grep -q "enveloppe de la DSI" "$WORK/sbin/resco-manage" && ok "un vrai fichier mis à la place d'un raccourci est conservé" || fail "fichier remplacé par un raccourci"

echo "== 9. Versions candidates : 0.7.0-rc1 → 0.7.0-rc2 → 0.7.0 sans question, retour de la rc2 vers la rc1"
PLAN_RC1="$PLAN_04
[X]  core.0025_rappels_cloche_et_fenetre"
PLAN_RC2="$PLAN_RC1
[X]  core.0026_durees_par_plage
[X]  core.0027_noms_retenus
[X]  core.0028_hauteur_fixe_et_reservation_ouverte"
upgrade_from_to() {  # upgrade_from_to <version en service> <version de l'archive>
    fresh_install 0.3.0
    make_release "$1" "$PLAN_RC2"
    ln -sfn "$PREFIX/releases/$1" "$PREFIX/current"
    ARCHIVE="$WORK/maj/resco-$2"
    rm -rf "$WORK/maj"; mkdir -p "$ARCHIVE/wheelhouse"
    cp -r "$REPO/deploy" "$REPO/scripts" "$ARCHIVE/"
    echo "$2" >"$ARCHIVE/VERSION"
    : >"$ARCHIVE/requirements.txt"
    : >"$ARCHIVE/manage.py"
    FAKE_BACKUP=ok run "$ARCHIVE/deploy/upgrade.sh" --oui
}
for pair in "0.7.0-rc1 0.7.0-rc2" "0.7.0-rc2 0.7.0"; do
    read -r old new <<<"$pair"
    upgrade_from_to "$old" "$new"
    [[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/$new" ]] &&
        ok "mise à jour de la $old vers la $new réussie" || { fail "$old → $new : code $RC"; tail -20 "$WORK/out"; }
    ! grep -q "plus ANCIENNE" "$WORK/out" && ok "$old → $new : aucune question « version plus ANCIENNE »" ||
        fail "$old → $new : « plus ANCIENNE » demandé à tort"
done
upgrade_from_to 0.7.0 0.7.0-rc2
grep -q "La version 0.7.0-rc2 est plus ANCIENNE que la version en service (0.7.0)" "$WORK/out" &&
    ok "0.7.0 → 0.7.0-rc2 : « version plus ANCIENNE » bien demandé" || fail "0.7.0 → 0.7.0-rc2 : avertissement absent"
fresh_install 0.3.0
make_release 0.7.0-rc1 "$PLAN_RC1"
make_release 0.7.0-rc2 "$PLAN_RC2"
ln -sfn "$PREFIX/releases/0.7.0-rc2" "$PREFIX/current"
ln -sfn "$PREFIX/releases/0.7.0-rc1" "$PREFIX/previous"
DRY_RUN_VERDICTS="ok ok" run "$REPO/deploy/rollback.sh"
[[ "$RC" -eq 0 && "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.7.0-rc1" ]] &&
    ok "rollback.sh : la 0.7.0-rc1 (version précédente) est remise en service" || { fail "code $RC"; tail -20 "$WORK/out"; }
logged "0.7.0-rc2 manage.py migrate --noinput core 0025_rappels_cloche_et_fenetre" &&
    ok "migrations 0028, 0027 et 0026 annulées avec le code de la rc2 (base ramenée à core 0025)" || fail "annulation absente : $(cat "$WORK/log")"
grep -q "cd /root/kit-RESCO-0.7.0-rc2/serveur/resco-0.7.0-rc2 && ./deploy/upgrade.sh" "$WORK/out" && ! grep -q "rollback.sh 0.7.0-rc2" "$WORK/out" &&
    ok "pour revenir à la 0.7.0-rc2, le message donne upgrade.sh" || fail "message : $(tail -4 "$WORK/out")"

echo "== 10. upgrade.sh : archive au même numéro que la version en service"
fresh_install 0.4.0
printf 'version=0.4.0\ncommit=aaaa\n' >"$PREFIX/releases/0.4.0/BUILD-INFO"
ARCHIVE="$WORK/resco-0.4.0"
rm -rf "$ARCHIVE"; mkdir -p "$ARCHIVE/wheelhouse"
cp -r "$REPO/deploy" "$REPO/scripts" "$ARCHIVE/"
echo "0.4.0" >"$ARCHIVE/VERSION"
printf 'version=0.4.0\ncommit=bbbb\n' >"$ARCHIVE/BUILD-INFO"
run "$ARCHIVE/deploy/upgrade.sh"
[[ "$RC" -eq 1 ]] && grep -q "même numéro que la version en service (0.4.0), mais son contenu est différent" "$WORK/out" &&
    grep -q "nouveau numéro de version" "$WORK/out" && ! logged "sauvegarde" &&
    ok "même numéro, autre fabrication : refus clair, avant toute sauvegarde" || fail "même numéro, autre contenu : code $RC $(cat "$WORK/out")"
printf 'version=0.4.0\ncommit=aaaa\n' >"$ARCHIVE/BUILD-INFO"
run "$ARCHIVE/deploy/upgrade.sh"
[[ "$RC" -eq 1 ]] && grep -q "La version 0.4.0 est déjà en service." "$WORK/out" && ! grep -q "contenu est différent" "$WORK/out" &&
    ok "même archive : « déjà en service »" || fail "même archive : code $RC $(cat "$WORK/out")"
[[ "$(readlink -f "$PREFIX/current")" == "$PREFIX/releases/0.4.0" && -f "$PREFIX/releases/0.4.0/manage.py" ]] &&
    ok "version en service intacte" || fail "version en service touchée"

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
