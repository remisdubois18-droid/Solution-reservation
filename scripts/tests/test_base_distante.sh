#!/usr/bin/env bash
# =============================================================================
# Test du complément systemd pour une base de données sur un autre serveur (scripts/lib/release.sh,
# install_db_network_dropins) : la sauvegarde et la purge, fermées au réseau sauf à la machine elle-même, reçoivent le
# droit de joindre le serveur de la base, et lui seul. Rien n'est installé : les fichiers sont écrits dans un dossier
# de test.
#
# Prérequis : bash, coreutils, getent. Usage :  scripts/tests/test_base_distante.sh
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

dropins() {  # dropins VALEUR_DE_RESCO_DB_HOST : écrit (ou retire) les compléments dans $WORK/systemd
    OUT="$(RESCO_SYSTEMD_DIR="$WORK/systemd" RESCO_DB_HOST="$1" bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/release.sh"; install_db_network_dropins' _ "$REPO" 2>&1)"
    RC=$?
}
B="$WORK/systemd/resco-backup.service.d/base-distante.conf"
P="$WORK/systemd/resco-purge.service.d/base-distante.conf"

echo "== 1. Base sur un autre serveur (adresse IP)"
dropins 192.0.2.40
[[ "$RC" -eq 0 && -f "$B" && -f "$P" ]] && ok "complément écrit pour la sauvegarde et pour la purge" || fail "compléments : $RC $OUT"
grep -qx 'IPAddressAllow=192.0.2.40' "$B" && grep -qx '\[Service\]' "$B" && ok "seule l'adresse de la base est ouverte" || fail "contenu : $(cat "$B" 2>/dev/null)"
[[ "$OUT" == *"192.0.2.40"* ]] && ok "message qui le dit" || fail "message : $OUT"

echo "== 2. Base sur un autre serveur (nom d'hôte résolu)"
dropins base-introuvable.invalid
[[ "$OUT" == *"ne correspond à aucune adresse"* ]] && ok "nom introuvable : avertissement clair" || fail "nom introuvable : $OUT"
host="$(hostname)"
if getent ahosts "$host" | awk '{ print $1 }' | grep -qvE '^(127\.|::1$)'; then
    dropins "$host"
    grep -q '^IPAddressAllow=' "$B" && ok "nom de la machine résolu en adresse(s)" || fail "nom résolu : $OUT"
else
    echo "  - ignoré : le nom de cette machine ne se résout qu'en adresse locale"
fi

echo "== 3. Base locale (cas recommandé) : aucun complément, l'ancien est retiré"
dropins 192.0.2.40
for value in "" /var/run/postgresql localhost 127.0.0.1 ::1; do
    dropins "$value"
    [[ "$RC" -eq 0 && ! -e "$B" && ! -e "$P" ]] && ok "RESCO_DB_HOST=« $value » : aucun complément" || fail "« $value » : $(ls "$WORK/systemd"/*/ 2>/dev/null) $OUT"
done
mkdir -p "$WORK/systemd/resco-backup.service.d"
printf '[Service]\nIPAddressAllow=198.51.100.7\n' >"$B"
dropins ""
[[ -f "$B" ]] && ok "fichier du même nom écrit par la DSI : jamais retiré" || fail "fichier de la DSI supprimé"

echo "== 4. Unités livrées : la sauvegarde et la purge restent fermées au reste du réseau"
for unit in resco-backup.service resco-purge.service; do
    grep -qx 'IPAddressDeny=any' "$REPO/deploy/systemd/$unit" && grep -qx 'IPAddressAllow=localhost' "$REPO/deploy/systemd/$unit" &&
        ok "$unit : IPAddressDeny=any, IPAddressAllow=localhost" || fail "$unit : restriction réseau modifiée"
done

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
