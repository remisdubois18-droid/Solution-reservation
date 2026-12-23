#!/usr/bin/env bash
# =============================================================================
# Test de scripts/mise_a_jour_automatique.sh : le modèle des deux scripts de mise à jour SANS QUESTION que
# scripts/build_release.sh fabrique pour chaque version, avec l'empreinte de son kit : l'application seule
# (Rendevo-mise-a-jour-application-<version>.sh) et le système seul (Rendevo-mise-a-jour-systeme-<version>.sh).
# Les deux sont remplis comme le fait build_release.sh, puis lancés contre un faux serveur. Les kits contiennent le
# VRAI outil de mise à jour (scripts/mise_a_jour.sh et ses bibliothèques) et un faux deploy/upgrade.sh ; apt-get,
# systemctl, curl et dpkg-query sont faux. Chaque appel est noté dans un journal.
#
# Vérifié :
#   1. le modèle non rempli refuse de servir ; aide ; option inconnue refusée ;
#   2. rien n'est touché (ni Debian, ni Rendevo) si le kit manque, s'il n'a pas l'empreinte attendue (abîmé ou
#      remplacé, même sous le bon nom), ou si Rendevo n'est pas installé ;
#   3. kit trouvé à côté du script, ou dans /root (dossier du kit décompressé) ; le bon gardé quand une copie abîmée traîne ;
#   4. sans question (pas d'écran), une seule partie à la fois : l'application (deploy/upgrade.sh --oui du kit) sans jamais
#      toucher à Debian ; le système (téléchargement, sauvegarde, installation) sans jamais toucher à Rendevo ; sources
#      de Debian injoignables : rien d'installé, code 1 ;
#   5. codes de sortie de l'outil repris (0, 1, 2) ;
#   6. redémarrage seulement par le script du système, si Debian le demande, sauf avec --sans-redemarrage, jamais
#      après une intervention ; jamais par celui de l'application ;
#   7. dossier de travail chez root retiré à la fin, même celui d'un lancement interrompu ;
#   8. adresse des alertes : demandée à l'écran, par le script de l'application seulement, sur un serveur qui n'a jamais eu
#      ce réglage ; la réponse est transmise à deploy/upgrade.sh.
#
# Prérequis : bash, coreutils, tar, util-linux (flock), être root (le script l'exige). Ni réseau, ni base.
# Usage :  sudo scripts/tests/test_mise_a_jour_automatique.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (le script l'exige)."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

VERSION="0.7.0-rc3"
KIT_NAME="resco-$VERSION.tar.gz"

# --- Faux serveur ------------------------------------------------------------------------------------------------
PREFIX="$WORK/opt"
mkdir -p "$WORK/etc" "$WORK/bin" "$WORK/backups" "$WORK/livraison"
printf 'RESCO_SECRET_KEY=secret-tres-reconnaissable\nRESCO_ALLOWED_HOSTS=rdv.exemple.invalid\n' >"$WORK/etc/resco.env"

make_installed() {
    rm -rf "$PREFIX"
    mkdir -p "$PREFIX/releases/$1/scripts"
    echo "$1" >"$PREFIX/releases/$1/VERSION"
    cat >"$PREFIX/releases/$1/scripts/backup.sh" <<'SH'
#!/usr/bin/env bash
echo "sauvegarde $*" >>"$FAKE_LOG"
f="$FAKE_BACKUPS/resco-avant-maj.dump"; : >"$f"; echo "$f"
SH
    chmod 755 "$PREFIX/releases/$1/scripts/backup.sh"
    ln -sfn "$PREFIX/releases/$1" "$PREFIX/current"
}

# apt-get : FAKE_APT_UPDATE=ko (sources injoignables), FAKE_APT_SIM (mises à jour en attente).
cat >"$WORK/bin/apt-get" <<'SH'
#!/usr/bin/env bash
echo "apt-get $*" >>"$FAKE_LOG"
case " $* " in
    *" update "*)
        if [[ "${FAKE_APT_UPDATE:-ok}" == "ko" ]]; then
            echo "Err:1 http://miroir.exemple.invalid/debian trixie InRelease"
            echo "W: Some index files failed to download. They have been ignored, or old ones used instead."
        fi
        exit 0 ;;
    *" -s "*) printf '%s\n' "${FAKE_APT_SIM:-}"; exit 0 ;;
    *" --download-only "*) echo "TÉLÉCHARGEMENT" >>"$FAKE_LOG"; exit 0 ;;
    *" -y "*) echo "INSTALLATION" >>"$FAKE_LOG"; exit 0 ;;
esac
exit 0
SH
cat >"$WORK/bin/systemctl" <<'SH'
#!/usr/bin/env bash
echo "systemctl $*" >>"$FAKE_LOG"
exit 0
SH
cat >"$WORK/bin/dpkg-query" <<'SH'
#!/usr/bin/env bash
[[ "$*" == *"linux-image-6.12.1-amd64"* ]] && printf '6.12.1-1'
exit 0
SH
cat >"$WORK/bin/curl" <<'SH'
#!/usr/bin/env bash
echo '{"status": "ok"}'
SH
chmod 755 "$WORK/bin/"*

SIM_3='Reading package lists...
Inst libssl3t64 [3.5.1-1] (3.5.1-1+deb13u1 Debian-Security:13/stable-security [amd64])
Inst openssl [3.5.1-1] (3.5.1-1+deb13u1 Debian-Security:13/stable-security [amd64])
Inst linux-image-6.12.99-amd64 (6.12.99-1 Debian:13.3/stable [amd64])'

# Kit : le vrai outil de mise à jour, et un faux deploy/upgrade.sh qui note son dossier, ses options, s'il a une
# entrée (question possible), et sort avec FAKE_UPGRADE_RC. « $2 » = abime : un octet de plus (autre empreinte).
make_kit() {
    local dest="$1" build="$WORK/build"
    rm -rf "$build"
    mkdir -p "$build/resco-$VERSION/deploy" "$build/resco-$VERSION/scripts/lib"
    echo "$VERSION" >"$build/resco-$VERSION/VERSION"
    cp "$REPO/scripts/mise_a_jour.sh" "$REPO/scripts/verify_release.sh" "$build/resco-$VERSION/scripts/"
    cp "$REPO/scripts/lib/common.sh" "$REPO/scripts/lib/signature.sh" "$build/resco-$VERSION/scripts/lib/"
    cat >"$build/resco-$VERSION/deploy/upgrade.sh" <<'SH'
#!/usr/bin/env bash
echo "upgrade.sh $* depuis $PWD" >>"$FAKE_LOG"
[[ -t 0 ]] && echo "UPGRADE AVEC UN ÉCRAN" >>"$FAKE_LOG"
[[ -v RESCO_ALERTES_REPONSE ]] && echo "alertes=[$RESCO_ALERTES_REPONSE]" >>"$FAKE_LOG"
exit "${FAKE_UPGRADE_RC:-0}"
SH
    chmod 755 "$build/resco-$VERSION/deploy/upgrade.sh" "$build/resco-$VERSION/scripts/"*.sh
    if [[ "${2:-}" == "abime" ]]; then echo "octet de plus" >>"$build/resco-$VERSION/VERSION"; fi
    mkdir -p "$(dirname "$dest")"
    tar -czf "$dest" -C "$build" "resco-$VERSION"
}

# Le script tel que build_release.sh le fabrique (même remplacement), pour le kit de référence. (Un kit refait n'a
# pas la même empreinte : dates des fichiers ; les essais en posent donc des copies, avec put_kit.)
make_kit "$WORK/reference.tar.gz"
EMPREINTE="$(sha256sum "$WORK/reference.tar.gz" | cut -c1-64)"
put_kit() { mkdir -p "$(dirname "$1")" && cp "$WORK/reference.tar.gz" "$1"; }
# Là où l'archive est rangée dans le kit kit-RESCO-<version>.zip décompressé sur le serveur (partie serveur/).
KIT_DIR="$WORK/root/kit-RESCO-$VERSION/serveur"
AUTO="$WORK/livraison/Rendevo-mise-a-jour-application-$VERSION.sh"
SYS="$WORK/livraison/Rendevo-mise-a-jour-systeme-$VERSION.sh"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@EMPREINTE@/$EMPREINTE/g" -e "s/@PARTIE@/application/g" \
    "$REPO/scripts/mise_a_jour_automatique.sh" >"$AUTO"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@EMPREINTE@/$EMPREINTE/g" -e "s/@PARTIE@/systeme/g" \
    "$REPO/scripts/mise_a_jour_automatique.sh" >"$SYS"
# shellcheck disable=SC2016  # texte cherché tel quel dans build_release.sh
grep -qF 'sed -e "s/@VERSION@/$VERSION/g" -e "s/@EMPREINTE@/$ARCHIVE_SHA256/g" -e "s/@PARTIE@/$partie/g"' "$REPO/scripts/build_release.sh" &&
    grep -qF 'for partie in application systeme; do' "$REPO/scripts/build_release.sh" ||
    fail "build_release.sh ne remplit plus le modèle comme ce test : mettez le test à jour"

reset_server() {
    rm -rf "${WORK:?}/root" "${WORK:?}/travail" "${WORK:?}/journaux" "${WORK:?}/reboot-required"
    mkdir -p "$WORK/root"
}

# auto <script> [options] : lancé comme sur le serveur (entrée vide : aucune question ne peut attendre).
auto() {
    local script="$1"
    shift
    : >"$WORK/log"
    OUT="$(PATH="$WORK/bin:$PATH" FAKE_LOG="$WORK/log" FAKE_BACKUPS="$WORK/backups" RESCO_PREFIX="$PREFIX" \
        RESCO_ETC="$WORK/etc" RESCO_USER=root RESCO_KIT_DIRS="$WORK/root" RESCO_MAJ_WORK="$WORK/travail" \
        RESCO_MAJ_LOG_DIR="$WORK/journaux" RESCO_REBOOT_FLAG="$WORK/reboot-required" RESCO_BOOT_DIR="$WORK/boot" \
        RESCO_RUNNING_KERNEL="6.12.1-amd64" RESCO_KERNEL_BUILD="#1 SMP PREEMPT_DYNAMIC Debian 6.12.1-1 (2026-01-01)" \
        bash "$script" "$@" </dev/null 2>&1)"
    RC=$?
}
# auto_ecran <réponses tapées> <script> [options] : la même chose avec un vrai écran (pseudo-terminal de util-linux).
auto_ecran() {
    local tape="$1" commande
    shift
    : >"$WORK/log"
    printf -v commande '%q ' bash "$@"
    OUT="$(printf '%b' "$tape" | PATH="$WORK/bin:$PATH" FAKE_LOG="$WORK/log" FAKE_BACKUPS="$WORK/backups" RESCO_PREFIX="$PREFIX" \
        RESCO_ETC="$WORK/etc" RESCO_USER=root RESCO_KIT_DIRS="$WORK/root" RESCO_MAJ_WORK="$WORK/travail" \
        RESCO_MAJ_LOG_DIR="$WORK/journaux" RESCO_REBOOT_FLAG="$WORK/reboot-required" RESCO_BOOT_DIR="$WORK/boot" \
        RESCO_RUNNING_KERNEL="6.12.1-amd64" RESCO_KERNEL_BUILD="#1 SMP PREEMPT_DYNAMIC Debian 6.12.1-1 (2026-01-01)" \
        FAKE_APT_SIM="" timeout 60 script -qec "$commande" /dev/null 2>&1)"
    RC=$?
}
logged() { grep -qF -- "$1" "$WORK/log"; }
nothing_done() { ! logged "apt-get" && ! logged "upgrade.sh" && ! logged "sauvegarde" && ! logged "systemctl"; }
no_work_left() { [[ -z "$(find "$WORK/travail" -mindepth 1 -maxdepth 1 -name 'automatique.*' 2>/dev/null)" ]]; }

make_installed 0.7.0-rc2
mkdir -p "$WORK/boot"

echo "== 1. Modèle, aide, options"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
auto "$REPO/scripts/mise_a_jour_automatique.sh"
[[ "$RC" -eq 1 && "$OUT" == *"modèle des scripts de mise à jour"* ]] && nothing_done &&
    ok "modèle non rempli : refus, rien n'est touché" || fail "modèle : $RC $OUT"
auto "$AUTO" --aide
[[ "$RC" -eq 0 && "$OUT" == *"Rendevo-mise-a-jour-application-$VERSION.sh"*"Rendevo-mise-a-jour-systeme-$VERSION.sh"*"--sans-redemarrage"* &&
    "$OUT" != *"@VERSION@"* && "$OUT" != *"@PARTIE@"* ]] && ok "aide, avec la version et les deux scripts" || fail "aide : $RC $OUT"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@EMPREINTE@/$EMPREINTE/g" -e "s/@PARTIE@/tout/g" \
    "$REPO/scripts/mise_a_jour_automatique.sh" >"$WORK/livraison/partie-inconnue.sh"
auto "$WORK/livraison/partie-inconnue.sh"
[[ "$RC" -eq 1 && "$OUT" == *"modèle des scripts de mise à jour"* ]] && nothing_done &&
    ok "partie autre que application ou systeme : refus, rien n'est touché" || fail "partie inconnue : $RC $OUT"
auto "$AUTO" --oui
[[ "$RC" -eq 1 && "$OUT" == *"Option inconnue : --oui"* ]] && nothing_done && ok "option inconnue : refus" || fail "option : $RC $OUT"

echo "== 2. Rien n'est touché si le kit manque, n'est pas le bon, ou si Rendevo n'est pas installé"
reset_server
auto "$AUTO"
[[ "$RC" -eq 1 && "$OUT" == *"Kit $KIT_NAME introuvable"*"Rien n'a été modifié"* ]] && nothing_done &&
    ok "kit absent : message clair, code 1" || fail "kit absent : $RC $OUT"
auto "$SYS"
[[ "$RC" -eq 1 && "$OUT" == *"Kit $KIT_NAME introuvable"*"Rien n'a été modifié"* ]] && nothing_done &&
    ok "kit absent, script du système : Debian pas touché, code 1" || fail "kit absent (système) : $RC $OUT"

reset_server
make_kit "$KIT_DIR/$KIT_NAME" abime
auto "$AUTO"
[[ "$RC" -eq 1 && "$OUT" == *"pas celui attendu"*"$KIT_DIR/$KIT_NAME"*"Recopiez le kit"* ]] && nothing_done &&
    ok "kit au bon nom mais autre empreinte : refusé, ni Debian ni Rendevo touchés" || fail "kit abîmé : $RC $OUT"
no_work_left && ok "rien d'ouvert chez root" || fail "dossier de travail ouvert pour un kit refusé"

reset_server
put_kit "$KIT_DIR/$KIT_NAME"
rm -f "$PREFIX/current"
auto "$AUTO"
[[ "$RC" -eq 1 && "$OUT" == *"n'est pas installé sur ce serveur"*"partie C du dossier d'exploitation"* ]] && nothing_done &&
    ok "Rendevo pas installé : renvoi vers l'installation d'un serveur neuf" || fail "pas installé : $RC $OUT"
make_installed 0.7.0-rc2

echo "== 3. Où le kit est cherché"
reset_server
put_kit "$WORK/livraison/$KIT_NAME"
FAKE_APT_SIM="" auto "$AUTO" --sans-redemarrage
[[ "$RC" -eq 0 && "$OUT" == *"Kit vérifié : $WORK/livraison/$KIT_NAME"* ]] &&
    ok "kit à côté du script" || fail "à côté : $RC $OUT"
rm -f "$WORK/livraison/$KIT_NAME"

reset_server
put_kit "$WORK/root/$KIT_NAME"
FAKE_APT_SIM="" auto "$AUTO" --sans-redemarrage
[[ "$RC" -eq 0 && "$OUT" == *"Kit vérifié : $WORK/root/$KIT_NAME"* ]] && ok "kit dans /root" || fail "/root : $RC $OUT"

reset_server
make_kit "$WORK/root/$KIT_NAME" abime
put_kit "$KIT_DIR/$KIT_NAME"
FAKE_APT_SIM="" auto "$AUTO" --sans-redemarrage
[[ "$RC" -eq 0 && "$OUT" == *"Kit vérifié : $KIT_DIR/$KIT_NAME"* ]] &&
    logged "upgrade.sh --oui depuis $WORK/travail/rendevo-$VERSION." &&
    ok "copie abîmée dans /root, bonne dans le dossier du kit : la bonne est installée" || fail "deux copies : $RC $OUT"

echo "== 4. Une seule partie à la fois, sans question"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
touch "$WORK/reboot-required"
FAKE_APT_SIM="$SIM_3" auto "$AUTO"
[[ "$RC" -eq 0 && "$OUT" == *"APPLICATION seulement"*"Debian  : non demandé"*"Rendevo : ✓ version $VERSION en service (avant : 0.7.0-rc2)"*"Mise à jour de l'application terminée"* ]] &&
    ok "application : Rendevo seul, code 0" || fail "application : $RC $OUT"
! logged "apt-get" && ! logged "TÉLÉCHARGEMENT" && ! logged "INSTALLATION" &&
    ok "application : Debian jamais touché (aucun apt-get)" || fail "application a touché Debian : $(cat "$WORK/log")"
logged "upgrade.sh --oui depuis" && ! logged "UPGRADE AVEC UN ÉCRAN" &&
    ok "application : deploy/upgrade.sh --oui du kit, sans écran pour une question" || fail "Rendevo : $(cat "$WORK/log")"
[[ "$OUT" == *"Empreinte du kit conforme"* && "$OUT" != *"Tapez l'empreinte"* ]] &&
    ok "empreinte vérifiée sans rien demander" || fail "empreinte : $OUT"
! logged "systemctl reboot" && [[ "$OUT" == *"Pensez à redémarrer"* ]] &&
    ok "application : jamais de redémarrage, même si Debian l'attend (le bilan le rappelle)" || fail "redémarrage par l'application : $(cat "$WORK/log")"
no_work_left && ok "dossier de travail retiré" || fail "dossier de travail laissé"
compgen -G "$WORK/journaux/*.log" >/dev/null && ok "journal écrit dans le dossier des journaux" || fail "pas de journal"

reset_server
put_kit "$KIT_DIR/$KIT_NAME"
FAKE_APT_SIM="$SIM_3" auto "$SYS"
[[ "$RC" -eq 0 && "$OUT" == *"SYSTÈME seulement"*"Debian  : ✓ 3 mise(s) à jour installée(s)"*"Rendevo : non demandé"*"Mise à jour du système terminée"* ]] &&
    ok "système : Debian seul, code 0" || fail "système : $RC $OUT"
logged "TÉLÉCHARGEMENT" && logged "INSTALLATION" && logged "sauvegarde --type avant-maj" &&
    ok "système : téléchargement, sauvegarde, installation" || fail "Debian : $(cat "$WORK/log")"
! logged "upgrade.sh" && ok "système : Rendevo jamais mis à jour (pas de deploy/upgrade.sh)" ||
    fail "système a mis à jour Rendevo : $(cat "$WORK/log")"
[[ "$OUT" == *"Redémarrage : pas nécessaire"* ]] && ! logged "systemctl reboot" &&
    ok "pas de redémarrage quand Debian ne le demande pas" || fail "redémarrage inutile : $(cat "$WORK/log")"
no_work_left && ok "dossier de travail retiré (système)" || fail "dossier de travail laissé (système)"

reset_server
put_kit "$KIT_DIR/$KIT_NAME"
FAKE_APT_UPDATE=ko FAKE_APT_SIM="$SIM_3" auto "$SYS"
[[ "$RC" -eq 1 && "$OUT" == *"ne joint pas ses sources"*"n'a pas pu se faire"* ]] &&
    ! logged "INSTALLATION" && ! logged "upgrade.sh" && ok "système, sources de Debian injoignables : rien d'installé, code 1" ||
    fail "sources injoignables : $RC $OUT"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
touch "$WORK/reboot-required"
FAKE_APT_UPDATE=ko FAKE_APT_SIM="$SIM_3" auto "$SYS"
[[ "$RC" -eq 1 ]] && ! logged "systemctl reboot" &&
    ok "système, rien n'a pu se faire : pas de redémarrage, même s'il était en attente" || fail "redémarrage après échec : $RC $OUT"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
install -d -m 0700 "$WORK/travail"
(exec 8>"$WORK/travail/verrou-automatique"; flock 8; sleep 3) &
sleep 0.5
FAKE_APT_SIM="" auto "$SYS"
wait
[[ "$RC" -eq 1 && "$OUT" == *"déjà en cours"* ]] && nothing_done &&
    ok "second script lancé pendant le premier : refus, rien n'est touché" || fail "verrou : $RC $OUT"

echo "== 5. Codes de sortie de l'outil"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
FAKE_APT_SIM="" FAKE_UPGRADE_RC=1 auto "$AUTO"
[[ "$RC" -eq 1 && "$OUT" == *"la version 0.7.0-rc2 reste en service"* ]] && ok "échec avec retour à l'ancienne version : code 1" ||
    fail "upgrade 1 : $RC $OUT"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
touch "$WORK/reboot-required"
FAKE_APT_SIM="" FAKE_UPGRADE_RC=2 auto "$AUTO"
[[ "$RC" -eq 2 && "$OUT" == *"INTERVENTION nécessaire"*"incident.md"* ]] && ! logged "systemctl reboot" &&
    ok "intervention : code 2, aucun redémarrage même demandé par Debian" || fail "upgrade 2 : $RC $OUT"

echo "== 6. Redémarrage"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
touch "$WORK/reboot-required"
FAKE_APT_SIM="" auto "$SYS"
[[ "$RC" -eq 0 ]] && logged "systemctl reboot" && ok "système, Debian le demande : redémarrage sans question" ||
    fail "redémarrage : $RC $OUT"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
touch "$WORK/reboot-required"
FAKE_APT_SIM="" auto "$SYS" --sans-redemarrage
[[ "$RC" -eq 0 && "$OUT" == *"Pensez à redémarrer"* ]] && ! logged "systemctl reboot" &&
    ok "système, --sans-redemarrage : pas de redémarrage, le bilan le dit" || fail "sans redémarrage : $RC $OUT"

echo "== 7. Dossier d'un lancement interrompu"
reset_server
put_kit "$KIT_DIR/$KIT_NAME"
mkdir -p "$WORK/travail/automatique.ancien/resco-$VERSION" "$WORK/travail/rendevo-$VERSION.garde"
touch "$WORK/travail/rendevo-$VERSION.garde/.intervention"
FAKE_APT_SIM="" auto "$AUTO" --sans-redemarrage
[[ "$RC" -eq 0 ]] && no_work_left && ok "dossier d'un lancement interrompu retiré" || fail "ancien dossier : $RC $OUT"
[[ -e "$WORK/travail/rendevo-$VERSION.garde/.intervention" ]] && ok "kit gardé pour une intervention laissé en place" ||
    fail "kit d'intervention retiré"

echo "== 8. Adresse des alertes : une seule question, la première fois"
QUESTION="Adresse e-mail prévenue des pannes et des alertes de sécurité"
nouveau_serveur() {
    reset_server
    put_kit "$KIT_DIR/$KIT_NAME"
    make_installed 0.7.0-rc2
    mkdir -p "$WORK/etc"
    printf 'RESCO_ENV=production\n' >"$WORK/etc/resco.env"
}
nouveau_serveur
auto_ecran 'faux\nexploitation@ville.fr\n' "$AUTO"
[[ "$RC" -eq 0 && "$OUT" == *"$QUESTION"*"[dsiinfra@mairie-montlucon.fr]"*"invalide"* ]] && logged "alertes=[exploitation@ville.fr]" &&
    ok "demandée à l'écran (réponse invalide : reposée), réponse transmise à deploy/upgrade.sh" || fail "question : $RC $OUT $(cat "$WORK/log")"
! logged "UPGRADE AVEC UN ÉCRAN" && ok "la suite se fait sans autre question" || fail "écran laissé à upgrade.sh"
nouveau_serveur
auto_ecran '\n' "$AUTO"
logged "alertes=[dsiinfra@mairie-montlucon.fr]" && ok "Entrée : l'adresse proposée" || fail "Entrée : $RC $OUT $(cat "$WORK/log")"
nouveau_serveur
auto_ecran 'aucun\n' "$AUTO"
logged "alertes=[]" && ok "« aucun » : réponse vide transmise" || fail "aucun : $RC $OUT $(cat "$WORK/log")"
nouveau_serveur
auto_ecran '' "$SYS"
[[ "$OUT" != *"$QUESTION"* ]] && ok "script du système : jamais demandée" || fail "système : $OUT"
nouveau_serveur
printf 'RESCO_OPS_ALERT_EMAILS=\n' >>"$WORK/etc/resco.env"
auto_ecran '' "$AUTO"
[[ "$RC" -eq 0 && "$OUT" != *"$QUESTION"* ]] && ! logged "alertes=" && ok "déjà réglée, même vide : pas de question" || fail "déjà réglée : $RC $OUT"
nouveau_serveur
make_installed "$VERSION"
auto_ecran '' "$AUTO"
[[ "$OUT" != *"$QUESTION"* ]] && ok "version déjà en service : pas de question" || fail "même version : $OUT"
nouveau_serveur
FAKE_APT_SIM="" auto "$AUTO"
[[ "$RC" -eq 0 && "$OUT" != *"$QUESTION"* ]] && ! logged "alertes=" && ok "sans écran : pas de question, la mise à jour se fait" || fail "sans écran : $RC $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "Tous les contrôles des scripts de mise à jour sans question (application, système) sont passés."
    exit 0
fi
echo "$FAILURES contrôle(s) en échec."
exit 1
