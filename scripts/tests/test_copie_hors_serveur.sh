#!/usr/bin/env bash
# =============================================================================
# Test de scripts/copie_hors_serveur.sh (« resco-copie-hors-serveur ») : copie des clés et des sauvegardes hors du
# serveur, chiffrée. Rien n'est installé ; la sauvegarde de la base est remplacée par un faux backup.sh (aucune base).
#
# Vérifié : deux fichiers chiffrés séparés (clés / sauvegarde), illisibles sans la phrase de passe, lisibles seulement
# par le compte choisi ; ouverture avec la bonne phrase (contenu identique, empreinte vérifiée), refus avec une autre ;
# « --fait » retire les fichiers du serveur et note la date ; état à jour ou en retard ; copie assurée par la DSI.
#
# Prérequis : bash, coreutils, openssl, tar, être root. Usage :  sudo scripts/tests/test_copie_hors_serveur.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (le programme l'exige)."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

# Copie du programme et de sa bibliothèque, avec un faux backup.sh qui « sauvegarde » sans base.
mkdir -p "$WORK/scripts/lib" "$WORK/etc" "$WORK/backups" "$WORK/home"
cp "$REPO/scripts/copie_hors_serveur.sh" "$WORK/scripts/"
cp "$REPO/scripts/lib/common.sh" "$WORK/scripts/lib/"
cat >"$WORK/scripts/backup.sh" <<'EOF'
#!/usr/bin/env bash
f="$RESCO_BACKUP_DIR/resco-$(date -u +%Y%m%dT%H%M%SZ)-manuelle.dump"
head -c 4096 /dev/urandom >"$f"
(cd "$RESCO_BACKUP_DIR" && sha256sum "$(basename "$f")" >"$(basename "$f").sha256")
echo "$f"
EOF
chmod 755 "$WORK/scripts/"*.sh
printf 'RESCO_SECRET_KEY=cle-secrete-tres-reconnaissable\nRESCO_TOTP_KEY=cle-totp-reconnaissable\n' >"$WORK/etc/resco.env"
printf 'ligne de confiance\n' >"$WORK/etc/signataires-autorises"

PHRASE="Phrase d'été très longue, avec « guillemets »"
copie() {
    OUT="$(RESCO_ETC="$WORK/etc" RESCO_BACKUP_DIR="$WORK/backups" RESCO_USER=root RESCO_COPIE_DESTINATION="$WORK/home" \
        RESCO_COPIE_PHRASE="${PHRASE_UTILISEE-$PHRASE}" "$WORK/scripts/copie_hors_serveur.sh" "$@" 2>&1)"
    RC=$?
}

echo "== 1. Préparation des deux fichiers chiffrés"
copie --pour root
DIR="$WORK/home/rendevo-a-copier"
CLES="$(find "$DIR" -name 'rendevo-cles-*.chiffre' 2>/dev/null | head -n 1)"
SAUV="$(find "$DIR" -name 'rendevo-sauvegarde-*.chiffre' 2>/dev/null | head -n 1)"
[[ "$RC" -eq 0 && -f "$CLES" && -f "$SAUV" ]] && ok "deux fichiers séparés : les clés, la sauvegarde" || fail "préparation : $RC $OUT"
[[ "$(stat -c '%a %U' "$CLES")" == "600 root" && "$(stat -c '%a' "$DIR")" == "700" ]] &&
    ok "lisibles par le seul compte choisi (0600, dossier 0700)" || fail "droits : $(stat -c '%a %U' "$CLES") $(stat -c '%a' "$DIR")"
! grep -aq 'reconnaissable' "$CLES" "$SAUV" && ok "contenu chiffré (aucune clé lisible en clair)" || fail "clé lisible en clair"
[[ "$OUT" == *"clé USB n° 1"*"clé USB n° 2"*"--fait"* ]] && ok "consignes : deux clés USB, puis --fait" || fail "consignes : $OUT"
[[ -n "$(ls "$WORK/backups"/resco-*-manuelle.dump 2>/dev/null)" ]] && ok "sauvegarde faite à l'instant" || fail "pas de sauvegarde"

echo "== 2. Ouverture (reconstruction du serveur)"
copie --ouvrir "$CLES"
OUVERT="$(sed -n 's/^Copie ouverte dans \(.*\) :$/\1/p' <<<"$OUT")"
[[ "$RC" -eq 0 && -n "$OUVERT" ]] && cmp -s "$OUVERT/${WORK#/}/etc/resco.env" "$WORK/etc/resco.env" &&
    ok "bonne phrase : clés retrouvées à l'identique" || fail "ouverture des clés : $RC $OUT"
[[ "$OUT" == *"AVANT de lancer l'assistant"* ]] && ok "consigne de remise en place affichée" || fail "consigne : $OUT"
rm -rf -- "$OUVERT"
copie --ouvrir "$SAUV"
OUVERT="$(sed -n 's/^Copie ouverte dans \(.*\) :$/\1/p' <<<"$OUT")"
[[ "$RC" -eq 0 && "$OUT" == *"Empreinte de la sauvegarde conforme"*"resco-restore --remplacer"* ]] &&
    ok "sauvegarde retrouvée, empreinte vérifiée, commande de restauration donnée" || fail "ouverture de la sauvegarde : $OUT"
rm -rf -- "$OUVERT"
PHRASE_UTILISEE="Une autre phrase de passe" copie --ouvrir "$CLES"
[[ "$RC" -ne 0 && "$OUT" == *"phrase de passe différente"* ]] && ! compgen -G "/root/rendevo-copie-ouverte-*" >/dev/null &&
    ok "autre phrase : refus clair, rien n'est laissé" || fail "mauvaise phrase : $RC $OUT"

echo "== 3. Copie faite, état"
copie --etat
[[ "$RC" -ne 0 && "$OUT" == *"jamais faite"* ]] && ok "avant --fait : copie « jamais faite »" || fail "état initial : $RC $OUT"
copie --fait
[[ "$RC" -eq 0 && ! -e "$DIR" && "$(cat "$WORK/backups/derniere-copie-hors-serveur")" == "$(date -u +%F)" ]] &&
    ok "--fait : fichiers retirés du serveur, date notée" || fail "--fait : $RC $OUT"
copie --etat
[[ "$RC" -eq 0 && "$OUT" == *"dernière le"* ]] && ok "copie à jour" || fail "état : $RC $OUT"
date -u -d '-9 days' +%F >"$WORK/backups/derniere-copie-hors-serveur"
copie --etat
[[ "$RC" -ne 0 && "$OUT" == *"--pour"* ]] && ok "copie de plus de 8 jours : en retard, la commande est rappelée" || fail "retard : $RC $OUT"
copie --dsi
copie --etat
[[ "$RC" -eq 0 && "$OUT" == *"assurée par la DSI"* ]] && ok "copie assurée par la DSI : notée" || fail "DSI : $RC $OUT"
copie --pour compte-qui-n-existe-pas
[[ "$RC" -ne 0 && "$OUT" == *"--pour gestion"* ]] && ok "compte inconnu : refus qui donne l'exemple" || fail "compte inconnu : $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
