#!/usr/bin/env bash
# =============================================================================
# Test de la durée maximale du journal système (scripts/lib/release.sh, install_journald_retention) : posée par
# l'installation et la mise à jour, car ce journal reçoit l'adresse IP des visiteurs (événements de sécurité). Le
# réglage de la DSI est toujours respecté. Rien n'est installé : fichiers écrits dans un dossier de test, systemctl
# remplacé par un faux.
#
# Prérequis : bash, coreutils. Usage :  scripts/tests/test_journal_systeme.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }
mkdir -p "$WORK/bin"
printf '#!/bin/sh\necho "systemctl $*" >>"%s/appels"\nexit 0\n' "$WORK" >"$WORK/bin/systemctl"
chmod 755 "$WORK/bin/systemctl"

journal() {  # journal [VARIABLE=VALEUR…] : lance la fonction ; OUT, RC
    OUT="$(env PATH="$WORK/bin:$PATH" RESCO_JOURNALD_DIR="$WORK/journald.conf.d" RESCO_JOURNALD_MAIN="$WORK/journald.conf" "$@" \
        bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/release.sh"; install_journald_retention' _ "$REPO" 2>&1)"
    RC=$?
}
F="$WORK/journald.conf.d/10-resco.conf"
printf '[Journal]\n#MaxRetentionSec=0\n' >"$WORK/journald.conf"   # fichier livré par Debian : tout en commentaire

echo "== 1. Durée posée, journald relancé"
journal
[[ "$RC" -eq 0 ]] && grep -qx 'MaxRetentionSec=6month' "$F" && grep -qx '\[Journal\]' "$F" && ok "6 mois au plus par défaut" || fail "fichier : $RC $OUT"
grep -q 'restart systemd-journald' "$WORK/appels" && ok "journald relancé pour le prendre en compte" || fail "journald non relancé"
: >"$WORK/appels"
journal
[[ ! -s "$WORK/appels" ]] && ok "relance (mise à jour suivante) : rien ne change, journald pas relancé" || fail "relancé sans raison"
journal RESCO_JOURNALD_MAX_RETENTION=180d
grep -qx 'MaxRetentionSec=180d' "$F" && ok "autre durée choisie dans resco.env : appliquée" || fail "autre durée : $OUT"
journal RESCO_JOURNALD_MAX_RETENTION="six mois"
[[ "$RC" -ne 0 && "$OUT" == *"exemples : 6month"* ]] && grep -qx 'MaxRetentionSec=180d' "$F" && ok "durée illisible : refus clair, fichier inchangé" || fail "durée illisible : $OUT"

echo "== 2. Réglage de la DSI respecté"
rm -f "$F"
printf '[Journal]\nMaxRetentionSec=1year\n' >"$WORK/journald.conf"
journal
[[ "$RC" -eq 0 && ! -e "$F" && "$OUT" == *"déjà fixée par la DSI"* ]] && ok "durée dans journald.conf : rien n'est écrit" || fail "journald.conf de la DSI : $OUT"
printf '[Journal]\n#MaxRetentionSec=0\n' >"$WORK/journald.conf"
mkdir -p "$WORK/journald.conf.d"
printf '[Journal]\nMaxRetentionSec=3month\n' >"$WORK/journald.conf.d/50-dsi.conf"
journal
[[ ! -e "$F" ]] && ok "durée dans un fichier de la DSI du dossier : rien n'est écrit" || fail "fichier de la DSI ignoré"
rm -f "$WORK/journald.conf.d/50-dsi.conf"
printf '[Journal]\nSystemMaxUse=1G\n' >"$F"
journal
grep -qx 'SystemMaxUse=1G' "$F" && ! grep -q MaxRetentionSec "$F" && ok "fichier du même nom écrit par quelqu'un d'autre : conservé" || fail "fichier étranger remplacé"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
