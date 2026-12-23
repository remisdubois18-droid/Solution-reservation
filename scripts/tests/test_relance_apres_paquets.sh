#!/usr/bin/env bash
# =============================================================================
# Test de scripts/relance_apres_paquets.sh (SRV-12) et de sa mise en place par deploy/assistant.sh. Rien n'est relancé
# ni installé : systemctl, logger, reboot et shutdown sont remplacés par des faux ; /proc et les cgroups sont imités dans
# un dossier de test.
#
# Garanties vérifiées :
#   1. resco.service est relancé (try-restart) si l'un de ses processus utilise une bibliothèque ou un interpréteur
#      remplacé par la mise à jour (« (deleted) » sous /usr ou /lib), et seulement dans ce cas ;
#   2. un fichier temporaire supprimé exprès (/tmp, memfd) ne déclenche rien ; service arrêté : rien ;
#   3. le SERVEUR n'est jamais redémarré : un redémarrage demandé par Debian (/run/reboot-required) est seulement écrit
#      au journal ; le programme n'arrête jamais APT (code 0, même si la relance échoue) ;
#   4. l'assistant écrit le réglage d'APT qui lance le programme de la version en service, et signale un redémarrage du
#      serveur demandé comme une remarque, pas comme une panne.
#
# Prérequis : bash, coreutils. Usage :  scripts/tests/test_relance_apres_paquets.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») et commandes passées entre apostrophes à « bash -c » :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

mkdir -p "$WORK/bin" "$WORK/proc" "$WORK/cgroup/system.slice/resco.service"
cat >"$WORK/bin/systemctl" <<EOF
#!/bin/sh
echo "systemctl \$*" >>"$WORK/appels"
case "\$*" in
    "show -p MainPID --value resco.service") cat "$WORK/mainpid" ;;
    "show -p ControlGroup --value resco.service") echo /system.slice/resco.service ;;
    "try-restart resco.service") [ -f "$WORK/relance-impossible" ] && exit 1; exit 0 ;;
esac
exit 0
EOF
for commande in logger reboot shutdown poweroff; do
    printf '#!/bin/sh\necho "%s $*" >>"%s/appels"\nexit 0\n' "$commande" "$WORK" >"$WORK/bin/$commande"
done
chmod 755 "$WORK/bin/"*

# processus PID EXE [LIGNE_MAPS…] : un processus imité dans $WORK/proc.
processus() {
    local pid="$1" exe="$2"
    shift 2
    mkdir -p "$WORK/proc/$pid"
    ln -sfn "$exe" "$WORK/proc/$pid/exe"
    printf '%s\n' "$@" >"$WORK/proc/$pid/maps"
}
LIB_OK="7f00 r-xp 00000000 fe:01 1234 /usr/lib/x86_64-linux-gnu/libssl.so.3"
LIB_REMPLACEE="7f00 r-xp 00000000 fe:01 1234 /usr/lib/x86_64-linux-gnu/libssl.so.3 (deleted)"
TMP_SUPPRIME="7f10 rw-s 00000000 00:01 99 /tmp/wgunicorn-abc (deleted)"
MEMFD="7f20 rw-s 00000000 00:01 98 /memfd:python (deleted)"
# situation MAINPID PROCS : processus principal et contenu de cgroup.procs.
situation() {
    rm -rf "${WORK:?}/proc/"* "$WORK/relance-impossible" "$WORK/reboot-required" "$WORK/reboot-required.pkgs"
    printf '%s\n' "$1" >"$WORK/mainpid"
    local -a pids=()
    read -r -a pids <<<"$2"
    printf '%s\n' "${pids[@]}" >"$WORK/cgroup/system.slice/resco.service/cgroup.procs"
}
lancer() {
    : >"$WORK/appels"
    OUT="$(PATH="$WORK/bin:$PATH" RESCO_PROC_DIR="$WORK/proc" RESCO_CGROUP_DIR="$WORK/cgroup" \
        RESCO_REBOOT_REQUIRED_FILE="$WORK/reboot-required" bash "$REPO/scripts/relance_apres_paquets.sh" 2>&1)"
    RC=$?
}
relance() { grep -q '^systemctl try-restart resco.service$' "$WORK/appels"; }
jamais_redemarre() { ! grep -qE '^(reboot|shutdown|poweroff)|^systemctl (reboot|poweroff|halt|kexec)' "$WORK/appels"; }

echo "== 1. Relance de l'application quand elle utilise un fichier remplacé"
situation 100 "100 101 102"
processus 100 /usr/bin/python3.13 "$LIB_OK"
processus 101 /usr/bin/python3.13 "$LIB_OK"
processus 102 /usr/bin/python3.13 "$LIB_OK" "$LIB_REMPLACEE"
lancer
[[ "$RC" -eq 0 ]] && relance && [[ "$OUT" == *"resco.service relancé"* ]] && jamais_redemarre &&
    ok "bibliothèque remplacée dans un processus de travail : service relancé, message au journal" || fail "bibliothèque remplacée : $RC $OUT $(cat "$WORK/appels")"
situation 100 "100"
processus 100 "/usr/bin/python3.13 (deleted)" "$LIB_OK"
lancer
relance && ok "interpréteur Python remplacé : service relancé" || fail "interpréteur remplacé : $(cat "$WORK/appels")"
situation 100 ""
rm -f "$WORK/cgroup/system.slice/resco.service/cgroup.procs"
processus 100 /usr/bin/python3.13 "$LIB_REMPLACEE"
lancer
relance && ok "sans liste du cgroup : processus principal examiné" || fail "sans cgroup : $(cat "$WORK/appels")"

echo "== 2. Rien à relancer"
situation 100 "100 101"
processus 100 /usr/bin/python3.13 "$LIB_OK"
processus 101 /usr/bin/python3.13 "$LIB_OK" "$TMP_SUPPRIME" "$MEMFD"
lancer
[[ "$RC" -eq 0 ]] && ! relance && ok "fichiers à jour, temporaires supprimés exprès : pas de relance" || fail "relance à tort : $(cat "$WORK/appels")"
situation 0 ""
lancer
[[ "$RC" -eq 0 ]] && ! relance && ok "service arrêté : rien" || fail "service arrêté : $(cat "$WORK/appels")"

echo "== 3. Jamais de redémarrage du serveur, jamais d'échec d'APT"
situation 100 "100"
processus 100 /usr/bin/python3.13 "$LIB_REMPLACEE"
printf '*** System restart required ***\n' >"$WORK/reboot-required"
printf 'linux-image-6.12.0-1-amd64\nlibc6\n' >"$WORK/reboot-required.pkgs"
lancer
[[ "$RC" -eq 0 && "$OUT" == *"Redémarrage du SERVEUR demandé"*"linux-image-6.12.0-1-amd64 libc6"*"Rien n'est redémarré"* ]] &&
    jamais_redemarre && grep -q '^logger -t resco-relance' "$WORK/appels" &&
    ok "redémarrage demandé par Debian : écrit au journal, serveur NON redémarré" || fail "redémarrage demandé : $RC $OUT $(cat "$WORK/appels")"
touch "$WORK/relance-impossible"
lancer
[[ "$RC" -eq 0 && "$OUT" == *"n'a pas pu être relancé"* ]] && ok "relance impossible : signalée, code 0 (APT continue)" || fail "relance impossible : $RC $OUT"

echo "== 4. Mise en place par l'assistant"
OUT="$(RESCO_APT_RELANCE_FILE="$WORK/apt/85resco-relance" RESCO_PREFIX=/opt/resco RESCO_USER=root \
    bash -c '. "$1/deploy/assistant.sh"; ecrire_relance_apres_paquets' _ "$REPO" 2>&1)"
F="$WORK/apt/85resco-relance"
grep -qx 'DPkg::Post-Invoke { "if \[ -x /opt/resco/current/scripts/relance_apres_paquets.sh \]; then /opt/resco/current/scripts/relance_apres_paquets.sh || true; fi"; };' "$F" 2>/dev/null &&
    [[ "$(stat -c '%a' "$F")" == 644 ]] && ! grep -qi 'reboot' "$F" &&
    ok "réglage d'APT : lance le programme de la version en service, sans jamais bloquer APT ni redémarrer" || fail "réglage d'APT : $OUT $(cat "$F" 2>&1)"
if command -v apt-config >/dev/null 2>&1; then
    APT_CONFIG=/dev/null apt-config -c "$F" dump 2>/dev/null | grep -q 'DPkg::Post-Invoke' &&
        ok "apt-config relit le réglage sans erreur" || fail "apt-config refuse le réglage : $(apt-config -c "$F" dump 2>&1 | tail -n 2)"
fi
# Serveurs déjà installés : deploy/upgrade.sh pose le même réglage quand les mises à jour automatiques sont actives.
grep -qE '^if mises_a_jour_auto_actives; then$' "$REPO/deploy/upgrade.sh" &&
    grep -qE '^    ecrire_relance_apres_paquets \|\| log_warn ' "$REPO/deploy/upgrade.sh" &&
    ok "mise à jour de Rendevo : réglage posé aussi sur les serveurs déjà installés" || fail "upgrade.sh ne pose pas le réglage"
printf 'APT::Periodic::Unattended-Upgrade "1";\n' >"$WORK/20auto-upgrades"
RESCO_APT_AUTO_FILE="$WORK/20auto-upgrades" bash -c '. "$1/scripts/lib/common.sh"; mises_a_jour_auto_actives' _ "$REPO" &&
    ok "mises à jour automatiques actives : reconnues" || fail "mises à jour automatiques non reconnues"
printf 'APT::Periodic::Unattended-Upgrade "0";\n' >"$WORK/20auto-upgrades"
! RESCO_APT_AUTO_FILE="$WORK/20auto-upgrades" bash -c '. "$1/scripts/lib/common.sh"; mises_a_jour_auto_actives' _ "$REPO" &&
    ok "mises à jour automatiques désactivées : rien n'est posé" || fail "désactivées mais reconnues actives"
OUT="$(RESCO_REBOOT_REQUIRED_FILE="$WORK/reboot-required" RESCO_USER=root \
    bash -c '. "$1/deploy/assistant.sh"; remarque_redemarrage_serveur; printf "[%s|%s]" "$RESULTATS_KO" "$RESULTATS_REMARQUES"' _ "$REPO" 2>&1)"
[[ "$OUT" == *"! Redémarrage du serveur demandé"*"linux-image-6.12.0-1-amd64 libc6"*"[0|1]" ]] &&
    ok "vérifications : redémarrage demandé signalé comme remarque, pas comme panne" || fail "remarque : $OUT"
rm -f "$WORK/reboot-required"
OUT="$(RESCO_REBOOT_REQUIRED_FILE="$WORK/reboot-required" RESCO_USER=root \
    bash -c '. "$1/deploy/assistant.sh"; remarque_redemarrage_serveur; printf "[%s]" "$RESULTATS_REMARQUES"' _ "$REPO" 2>&1)"
[[ "$OUT" == "[0]" ]] && ok "vérifications : rien à signaler sans redémarrage demandé" || fail "sans redémarrage : $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
