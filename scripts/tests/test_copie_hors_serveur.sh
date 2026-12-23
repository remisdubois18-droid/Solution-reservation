#!/usr/bin/env bash
# =============================================================================
# Test de scripts/copie_hors_serveur.sh (« resco-copie-hors-serveur ») : copie des clés et des sauvegardes hors du
# serveur, chiffrée. Rien n'est installé ; la sauvegarde de la base est remplacée par un faux backup.sh (aucune base).
#
# Vérifié : deux fichiers chiffrés séparés (clés / sauvegarde), chacun avec SA phrase de passe (deux phrases
# différentes exigées), illisibles sans elle, lisibles seulement par le compte choisi ; ouverture avec la bonne phrase
# (contenu identique, empreinte vérifiée), refus avec une autre, y compris la phrase de l'autre fichier ; chiffrement
# avec contrôle d'intégrité (gpg) : un fichier modifié ou tronqué est refusé sans rien laisser ; les copies de l'ancien
# format (openssl, sans contrôle d'intégrité) s'ouvrent encore ; consignes de rangement (second site de la
# collectivité, à valider par le délégué à la protection des données ; pas de domicile) ;
# « --fait » retire les fichiers du serveur et note la date ; état à jour ou en retard ; copie assurée par la DSI.
# Sécurité (§4) : le compte choisi (joué par « nobody ») ne peut rien faire écrire à root hors du dossier de dépôt,
# ni lui faire changer le propriétaire ou les droits d'un fichier ou d'un dossier de root, en posant des liens
# symboliques avant ou pendant la préparation (dossier de dépôt piégé, liens posés dedans, dossier échangé contre un
# lien, y compris juste après sa création).
# Réglages hérités du dossier personnel (bit setgid, ACL par défaut) : le dossier de dépôt reçoit quand même le groupe
# du compte et les droits 0750, et la copie se fait.
#
# Prérequis : bash, coreutils, util-linux (setpriv), gpg, openssl (ancien format), tar, être root, comptes « nobody »
# et « daemon » ;
# setfacl (paquet acl) ou python3 pour le cas de l'ACL par défaut.
# Usage :  sudo scripts/tests/test_copie_hors_serveur.sh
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

PHRASE_CLES="Phrase d'été très longue, avec « guillemets »"
PHRASE_BASE="Une autre phrase, pour la sauvegarde seulement"
# PHRASE_UTILISEE : phrase donnée à --ouvrir (par défaut celle des clés).
# SANS_TERMINAL=1 : lancé hors de tout terminal (setsid), pour qu'aucune phrase ne puisse être demandée à l'écran.
copie() {
    local prefixe=()
    if [[ -n "${SANS_TERMINAL:-}" ]]; then prefixe=(setsid -w); fi
    OUT="$(RESCO_ETC="$WORK/etc" RESCO_BACKUP_DIR="$WORK/backups" RESCO_USER=root RESCO_COPIE_DESTINATION="$WORK/home" \
        RESCO_COPIE_PHRASE_CLES="${CLES_UTILISEE-$PHRASE_CLES}" RESCO_COPIE_PHRASE_BASE="${BASE_UTILISEE-$PHRASE_BASE}" \
        RESCO_COPIE_PHRASE="${PHRASE_UTILISEE-$PHRASE_CLES}" "${prefixe[@]}" "$WORK/scripts/copie_hors_serveur.sh" "$@" 2>&1)"
    RC=$?
}
rien_d_ouvert() { ! compgen -G "/root/rendevo-copie-ouverte-*" >/dev/null; }

echo "== 1. Préparation des deux fichiers chiffrés"
copie --pour root
DIR="$WORK/home/rendevo-a-copier"
CLES="$(find "$DIR" -name 'rendevo-cles-*.chiffre' 2>/dev/null | head -n 1)"
SAUV="$(find "$DIR" -name 'rendevo-sauvegarde-*.chiffre' 2>/dev/null | head -n 1)"
[[ "$RC" -eq 0 && -f "$CLES" && -f "$SAUV" ]] && ok "deux fichiers séparés : les clés, la sauvegarde" || fail "préparation : $RC $OUT"
[[ "$(stat -c '%a %U' "$CLES")" == "400 root" && "$(stat -c '%a %U' "$DIR")" == "750 root" ]] &&
    ok "lisibles par le seul compte choisi (0400 ; dossier de root, 0750)" || fail "droits : $(stat -c '%a %U' "$CLES") $(stat -c '%a %U' "$DIR")"
! grep -aq 'reconnaissable' "$CLES" "$SAUV" && ok "contenu chiffré (aucune clé lisible en clair)" || fail "clé lisible en clair"
[[ "$OUT" == *"clé USB n° 1"*"clé USB n° 2"*"--fait"* ]] && ok "consignes : deux clés USB, puis --fait" || fail "consignes : $OUT"
[[ "$OUT" == *"second site de la collectivité"*"délégué à la protection des données"* && "$OUT" != *"domicile"* ]] &&
    ok "rangement : un second site de la collectivité, à faire valider par le DPO (pas de domicile)" || fail "rangement : $OUT"
[[ "$OUT" == *"personne différente"* ]] && ok "consignes : chaque phrase gardée par une personne différente" || fail "phrases : $OUT"
[[ "$(head -c 8 "$CLES")" != "Salted__" && "$(head -c 8 "$SAUV")" != "Salted__" ]] &&
    ok "nouveau format (gpg), pas l'ancien chiffrement sans contrôle d'intégrité" || fail "format openssl encore utilisé"
[[ -n "$(ls "$WORK/backups"/resco-*-manuelle.dump 2>/dev/null)" ]] && ok "sauvegarde faite à l'instant" || fail "pas de sauvegarde"

echo "== 2. Ouverture (reconstruction du serveur)"
PHRASE_UTILISEE="$PHRASE_CLES" copie --ouvrir "$CLES"
OUVERT="$(sed -n 's/^Copie ouverte dans \(.*\) :$/\1/p' <<<"$OUT")"
[[ "$RC" -eq 0 && -n "$OUVERT" ]] && cmp -s "$OUVERT/${WORK#/}/etc/resco.env" "$WORK/etc/resco.env" &&
    ok "bonne phrase : clés retrouvées à l'identique" || fail "ouverture des clés : $RC $OUT"
[[ "$OUT" == *"AVANT de lancer l'assistant"* ]] && ok "consigne de remise en place affichée" || fail "consigne : $OUT"
grep -qE '^ +install -d -m 0750 /etc/resco && cp -a ' <<<"$OUT" && ok "commande de remise en place seule sur sa ligne" || fail "ligne des clés : $OUT"
rm -rf -- "$OUVERT"
PHRASE_UTILISEE="$PHRASE_BASE" copie --ouvrir "$SAUV"
OUVERT="$(sed -n 's/^Copie ouverte dans \(.*\) :$/\1/p' <<<"$OUT")"
[[ "$RC" -eq 0 && "$OUT" == *"Empreinte de la sauvegarde conforme"*"resco-restore --remplacer"* ]] &&
    ok "sauvegarde retrouvée, empreinte vérifiée, commande de restauration donnée" || fail "ouverture de la sauvegarde : $OUT"
# La commande à copier-coller est SEULE sur sa ligne (avant : après une phrase, « Pour : commande introuvable »).
LIGNE="$(grep -E '^ +resco-restore --remplacer ' <<<"$OUT" | sed 's/^ *//')"
DUMP="${LIGNE#resco-restore --remplacer }"
[[ -n "$LIGNE" && "$DUMP" == "$OUVERT"/resco-*.dump && -f "$DUMP" && "$DUMP" != *" "* ]] &&
    ok "ligne à copier : commence par resco-restore, fichier de la copie ouverte, rien d'autre" || fail "ligne de restauration : $OUT"
! grep -qE '[^ ].*resco-restore --remplacer' <<<"$OUT" && ok "aucune phrase devant la commande sur la même ligne" || fail "phrase devant la commande : $OUT"
rm -rf -- "$OUVERT"
PHRASE_UTILISEE="Une autre phrase de passe" copie --ouvrir "$CLES"
[[ "$RC" -ne 0 && "$OUT" == *"phrase de passe différente"* ]] && rien_d_ouvert &&
    ok "autre phrase : refus clair, rien n'est laissé" || fail "mauvaise phrase : $RC $OUT"
# Deux phrases : celle de la sauvegarde n'ouvre pas les clés, celle des clés n'ouvre pas la sauvegarde.
PHRASE_UTILISEE="$PHRASE_BASE" copie --ouvrir "$CLES"
R1=$RC
PHRASE_UTILISEE="$PHRASE_CLES" copie --ouvrir "$SAUV"
[[ "$R1" -ne 0 && "$RC" -ne 0 ]] && rien_d_ouvert &&
    ok "deux phrases distinctes : chacune n'ouvre que son fichier" || fail "une phrase ouvre les deux fichiers : $R1 $RC $OUT"

echo "== 2 bis. Contrôle d'intégrité"
# Un octet modifié au milieu de la copie de la sauvegarde, puis une copie tronquée : refus, rien d'extrait.
cp "$SAUV" "$WORK/modifiee.chiffre"
TAILLE="$(stat -c %s "$WORK/modifiee.chiffre")"
OCTET="$(dd if="$WORK/modifiee.chiffre" bs=1 skip=$((TAILLE / 2)) count=1 2>/dev/null | od -An -tu1 | tr -d ' ')"
printf '%b' "\\$(printf '%03o' $(((OCTET + 1) % 256)))" | dd of="$WORK/modifiee.chiffre" bs=1 seek=$((TAILLE / 2)) conv=notrunc 2>/dev/null
! cmp -s "$SAUV" "$WORK/modifiee.chiffre" || fail "l'octet n'a pas été modifié"
PHRASE_UTILISEE="$PHRASE_BASE" copie --ouvrir "$WORK/modifiee.chiffre"
[[ "$RC" -ne 0 && "$OUT" == *"modifié"* ]] && rien_d_ouvert &&
    ok "copie modifiée (un octet) : refusée, rien n'est extrait" || fail "copie modifiée acceptée : $RC $OUT"
# Copie remplacée par un message OpenPGP NON chiffré (gpg --store), que gpg --decrypt sort sans erreur quelle que soit
# la phrase : refus, rien d'extrait ; idem s'il est mis devant une vraie copie chiffrée.
GNUPG_ESSAI="$(mktemp -d)"
tar -C / -cf "$WORK/piege.tar" "${WORK#/}/etc"
gpg --homedir "$GNUPG_ESSAI" --batch --quiet --store --output "$WORK/rendevo-cles-piege.chiffre" "$WORK/piege.tar"
PHRASE_UTILISEE="n'importe quelle phrase" copie --ouvrir "$WORK/rendevo-cles-piege.chiffre"
[[ "$RC" -ne 0 && "$OUT" == *"pas une copie chiffrée intacte"* ]] && rien_d_ouvert &&
    ok "copie remplacée par un fichier non chiffré (gpg --store) : refusée, rien n'est extrait" || fail "fichier non chiffré accepté : $RC $OUT"
cat "$WORK/rendevo-cles-piege.chiffre" "$CLES" >"$WORK/rendevo-cles-piege2.chiffre"
PHRASE_UTILISEE="$PHRASE_CLES" copie --ouvrir "$WORK/rendevo-cles-piege2.chiffre"
[[ "$RC" -ne 0 ]] && rien_d_ouvert && ok "fichier non chiffré mis devant une vraie copie : refusé" || fail "fichier non chiffré devant une copie accepté : $RC $OUT"
rm -rf -- "$GNUPG_ESSAI"
head -c $((TAILLE * 3 / 4)) "$SAUV" >"$WORK/tronquee.chiffre"
PHRASE_UTILISEE="$PHRASE_BASE" copie --ouvrir "$WORK/tronquee.chiffre"
[[ "$RC" -ne 0 ]] && rien_d_ouvert && ok "copie tronquée : refusée, rien n'est extrait" || fail "copie tronquée acceptée : $RC $OUT"

echo "== 2 ter. Phrases de passe de la préparation"
rm -rf -- "$WORK/home/rendevo-a-copier"
BASE_UTILISEE="$PHRASE_CLES" copie --pour root
[[ "$RC" -ne 0 && "$OUT" == *"identiques"* && ! -e "$WORK/home/rendevo-a-copier" ]] &&
    ok "même phrase pour les clés et la sauvegarde : refus, rien n'est préparé" || fail "phrases identiques acceptées : $RC $OUT"
CLES_UTILISEE="courte" copie --pour root
[[ "$RC" -ne 0 && "$OUT" == *"trop courte"* && ! -e "$WORK/home/rendevo-a-copier" ]] &&
    ok "phrase trop courte : refus, rien n'est préparé" || fail "phrase courte acceptée : $RC $OUT"
SANS_TERMINAL=1 CLES_UTILISEE="" BASE_UTILISEE="" copie --pour root </dev/null
[[ "$RC" -ne 0 && "$OUT" == *"RESCO_COPIE_PHRASE_CLES"* && ! -e "$WORK/home/rendevo-a-copier" ]] &&
    ok "seule l'ancienne variable RESCO_COPIE_PHRASE : refus qui nomme les deux nouvelles" || fail "ancienne variable : $RC $OUT"

echo "== 2 quater. Copie de l'ancien format (openssl, avant gpg)"
mkdir -p "$WORK/ancien"
tar -C / -cf - "${WORK#/}/etc" |
    openssl enc -e -aes-256-cbc -pbkdf2 -iter 600000 -md sha256 -salt -pass fd:3 -out "$WORK/ancien/rendevo-cles-ancien.chiffre" 3<<<"$PHRASE_CLES"
PHRASE_UTILISEE="$PHRASE_CLES" copie --ouvrir "$WORK/ancien/rendevo-cles-ancien.chiffre"
OUVERT="$(sed -n 's/^Copie ouverte dans \(.*\) :$/\1/p' <<<"$OUT")"
[[ "$RC" -eq 0 && "$OUT" == *"ancien format"* && -n "$OUVERT" ]] && cmp -s "$OUVERT/${WORK#/}/etc/resco.env" "$WORK/etc/resco.env" &&
    ok "ancienne copie : ouverte, avec un avertissement (pas de contrôle d'intégrité)" || fail "ancienne copie : $RC $OUT"
[[ -n "$OUVERT" ]] && rm -rf -- "$OUVERT"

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
# Témoin remplacé par le compte de l'application (dossier des sauvegardes) : ni lu à travers un lien, ni attendu.
TEMOIN="$WORK/backups/derniere-copie-hors-serveur"
date -u +%F >"$WORK/temoin-ailleurs"
rm -f "$TEMOIN"
ln -s "$WORK/temoin-ailleurs" "$TEMOIN"
copie --etat
[[ "$RC" -ne 0 && "$OUT" == *"jamais faite"* ]] && ok "témoin remplacé par un lien : pas suivi" || fail "témoin lien : $RC $OUT"
rm -f "$TEMOIN"
mkfifo "$TEMOIN"
# shellcheck disable=SC2016
OUT="$(timeout 10 bash -c '. "$1/scripts/lib/common.sh"; RESCO_BACKUP_DIR="$2" copie_hors_serveur_etat "$2"' _ "$REPO" "$WORK/backups" 2>&1)"
RC=$?
[[ "$RC" -eq 1 && "$OUT" == *"jamais faite"* ]] && ok "témoin remplacé par un tube : pas de blocage" || fail "témoin tube : $RC $OUT"
rm -f "$TEMOIN"
copie --dsi
copie --etat
[[ "$RC" -eq 0 && "$OUT" == *"assurée par la DSI"* ]] && ok "copie assurée par la DSI : notée" || fail "DSI : $RC $OUT"
copie --pour compte-qui-n-existe-pas
[[ "$RC" -ne 0 && "$OUT" == *"--pour root"* ]] && ok "compte inconnu : refus qui donne l'exemple" || fail "compte inconnu : $OUT"

echo "== 4. Le compte choisi ne peut rien détourner (liens symboliques)"
# « nobody » joue le compte gestion : il est maître de son dossier personnel. Cibles : un fichier et un dossier de root.
NOBODY_UID="$(id -u nobody)"
NOBODY_GID="$(id -g nobody)"
chmod 755 "$WORK"
HOME_N="$WORK/home-nobody"
mkdir -m 755 "$HOME_N"
chown nobody: "$HOME_N"
DIR_N="$HOME_N/rendevo-a-copier"
printf 'fichier de root\n' >"$WORK/cible"
chmod 644 "$WORK/cible"
mkdir -m 755 "$WORK/dossier-de-root"
comme_nobody() { setpriv --reuid "$NOBODY_UID" --regid "$NOBODY_GID" --clear-groups -- "$@"; }
copie_nobody() {
    OUT="$(RESCO_ETC="$WORK/etc" RESCO_BACKUP_DIR="$WORK/backups" RESCO_USER=root RESCO_COPIE_DESTINATION="$HOME_N" \
        RESCO_COPIE_PHRASE_CLES="$PHRASE_CLES" RESCO_COPIE_PHRASE_BASE="$PHRASE_BASE" \
        "$WORK/scripts/copie_hors_serveur.sh" --pour nobody 2>&1)"
    RC=$?
}
intacts() {
    [[ "$(stat -c '%U %a' "$WORK/cible")" == "root 644" && "$(cat "$WORK/cible")" == "fichier de root" &&
        "$(stat -c '%U %a' "$WORK/dossier-de-root")" == "root 755" && -z "$(ls -A "$WORK/dossier-de-root")" ]]
}
# Programme lancé sous « nobody » pendant la préparation. MODE=liens : pose dans le dossier de dépôt, dès qu'il
# apparaît, des liens portant les noms des fichiers attendus. MODE=echange : remplace le dossier de dépôt par un lien
# vers un dossier de root. (Texte d'un programme : pas d'expansion ici.)
# shellcheck disable=SC2016
RACER='d="$1"; cible="$2"; dossier="$3"; mode="$4"; fin=$((SECONDS + 20))
while (( SECONDS < fin )); do
    if [[ -d "$d" && ! -L "$d" ]]; then
        if [[ "$mode" == liens ]]; then
            for n in cles sauvegarde; do ln -s "$cible" "$d/rendevo-$n-$(date +%Y%m%d-%H%M).chiffre" 2>/dev/null; done
        else
            mv -T "$d" "$d.$RANDOM" 2>/dev/null && ln -s "$dossier" "$d" 2>/dev/null
        fi
    fi
done'

# a) Piège posé à l'avance : dossier de dépôt au compte, rempli de liens vers le fichier de root.
mkdir "$DIR_N"
for n in cles sauvegarde; do
    for m in 0 1; do ln -s "$WORK/cible" "$DIR_N/rendevo-$n-$(date -d "+$m min" +%Y%m%d-%H%M).chiffre"; done
done
chown -h -R nobody: "$DIR_N"
copie_nobody
C_N="$(find "$DIR_N" -name 'rendevo-cles-*.chiffre' -type f 2>/dev/null | head -n 1)"
[[ "$RC" -eq 0 ]] && intacts && [[ ! -L "$DIR_N" && "$(stat -c '%U:%G %a' "$DIR_N")" == "root:$(id -gn nobody) 750" && -n "$C_N" &&
    "$(stat -c '%U %a' "$C_N")" == "nobody 400" ]] &&
    ok "dossier piégé à l'avance : remplacé par un dossier de root (0750), fichiers au compte (0400), cible intacte" ||
    fail "dossier piégé : $RC $(stat -c '%U %a' "$WORK/cible") $(ls -la "$DIR_N" 2>&1) $OUT"
comme_nobody head -c 16 "$C_N" >/dev/null 2>&1 && ok "le compte lit ses fichiers (WinSCP)" || fail "le compte ne peut pas lire $C_N"
! comme_nobody touch "$DIR_N/essai" 2>/dev/null && ! comme_nobody ln -s "$WORK/cible" "$DIR_N/lien" 2>/dev/null &&
    ok "le compte ne peut rien créer dans le dossier de dépôt" || fail "le compte écrit dans le dossier de dépôt"
copie --fait >/dev/null
# b) Piège posé à l'avance : le dossier de dépôt est un lien vers un dossier de root.
rm -rf -- "$DIR_N"
comme_nobody ln -s "$WORK/dossier-de-root" "$DIR_N"
copie_nobody
[[ "$RC" -eq 0 ]] && intacts && [[ ! -L "$DIR_N" && -d "$DIR_N" ]] &&
    ok "dossier de dépôt remplacé par un lien : le lien est retiré, rien n'est écrit dans le dossier visé" ||
    fail "lien à la place du dossier : $RC $(ls -la "$WORK/dossier-de-root") $OUT"
# c) Pièges posés PENDANT la préparation (trois essais pour chaque façon).
for mode in liens echange; do
    for essai in 1 2 3; do
        # Lancé sans passer par une fonction : $! est alors le programme lui-même, que kill arrête vraiment (sinon il
        # continuerait 20 secondes et fausserait les cas suivants).
        setpriv --reuid "$NOBODY_UID" --regid "$NOBODY_GID" --clear-groups -- \
            bash -c "$RACER" _ "$DIR_N" "$WORK/cible" "$WORK/dossier-de-root" "$mode" &
        PID_RACER=$!
        copie_nobody
        kill "$PID_RACER" 2>/dev/null
        wait "$PID_RACER" 2>/dev/null
        if ! intacts; then
            fail "pendant la préparation ($mode, essai $essai) : $(stat -c '%U %a' "$WORK/cible") $(ls -la "$WORK/dossier-de-root") $OUT"
            continue 2
        fi
        if [[ "$mode" == echange && "$RC" -ne 0 && "$OUT" != *"Relancez la commande"* ]]; then
            fail "échange du dossier ($essai) : refus sans consigne : $OUT"
            continue 2
        fi
        find "$HOME_N" -mindepth 1 -maxdepth 1 -name 'rendevo-a-copier.*' -exec rm -rf -- {} +
    done
    [[ "$mode" == liens ]] && ok "liens posés pendant la préparation : sans effet (3 essais)" ||
        ok "dossier échangé contre un lien pendant la préparation : refus clair ou sans effet (3 essais)"
done

# d) Dossier de dépôt échangé JUSTE après sa création (le compte gagne la course à coup sûr : un faux mkdir fait
#    l'échange) contre un lien vers un dossier vide de root situé ailleurs. Il est à root et vide : seul le contrôle
#    « rangé directement dans le dossier personnel » le distingue. Refus clair ; ce dossier de root reste tel quel.
copie --fait >/dev/null
VRAI_MKDIR="$(command -v mkdir)"
mkdir -m 755 "$WORK/faux-bin" "$WORK/dossier-vide-de-root"
cat >"$WORK/faux-bin/mkdir" <<FAUX_MKDIR
#!/usr/bin/env bash
"$VRAI_MKDIR" "\$@" || exit
d="\${*: -1}"
if [[ "\$(basename -- "\$d")" == rendevo-a-copier ]]; then
    setpriv --reuid $NOBODY_UID --regid $NOBODY_GID --clear-groups -- mv -T "\$d" "\$d.pris" &&
        setpriv --reuid $NOBODY_UID --regid $NOBODY_GID --clear-groups -- ln -s "$WORK/dossier-vide-de-root" "\$d"
fi
FAUX_MKDIR
chmod 755 "$WORK/faux-bin/mkdir"
PATH="$WORK/faux-bin:$PATH" copie_nobody
[[ "$RC" -ne 0 && "$OUT" == *"modifié pendant la préparation"*"Relancez la commande"* ]] && intacts &&
    [[ "$(stat -c '%U:%G %a' "$WORK/dossier-vide-de-root")" == "root:root 755" && -z "$(ls -A "$WORK/dossier-vide-de-root")" &&
        ! -e "$DIR_N" && ! -L "$DIR_N" ]] &&
    ok "dossier échangé juste après sa création contre un dossier vide de root : refus clair, ce dossier reste intact" ||
    fail "échange juste après la création : $RC $(stat -c '%U:%G %a' "$WORK/dossier-vide-de-root") $(ls -A "$WORK/dossier-vide-de-root") $OUT"
rm -rf -- "$DIR_N.pris"

# Dossier de dépôt bien fait pour le compte : à root, groupe du compte, 0750 ; fichiers 0400 au compte, qu'il lit mais
# où il ne peut rien créer.
depot_conforme() {
    C_N="$(find "$DIR_N" -name 'rendevo-cles-*.chiffre' -type f 2>/dev/null | head -n 1)"
    [[ "$RC" -eq 0 && ! -L "$DIR_N" && "$(stat -c '%U:%G %a' "$DIR_N")" == "root:$(id -gn nobody) 750" && -n "$C_N" &&
        "$(stat -c '%U %a' "$C_N")" == "nobody 400" ]] && comme_nobody head -c 16 "$C_N" >/dev/null 2>&1 &&
        ! comme_nobody touch "$DIR_N/essai" 2>/dev/null && intacts
}

# e) Dossier personnel avec le bit setgid (réglage SETGID_HOME d'adduser), de son groupe ou d'un autre groupe : le
#    dossier de dépôt en hériterait (groupe du dossier personnel, droits 2750).
for groupe in "$(id -gn nobody)" root; do
    chgrp "$groupe" "$HOME_N"
    chmod g+s "$HOME_N"
    copie_nobody
    depot_conforme && ok "dossier personnel setgid (groupe $groupe) : dépôt au groupe du compte, droits 0750, copie faite" ||
        fail "dossier personnel setgid (groupe $groupe) : $RC $(stat -c '%U:%G %a' "$DIR_N" 2>&1) $OUT"
    copie --fait >/dev/null
    chmod g-s "$HOME_N"
    chgrp "$(id -gn nobody)" "$HOME_N"
done

# f) ACL par défaut sur le dossier personnel (posée par la DSI), qui donne tous les droits à un autre compte
#    (« daemon ») : le dossier de dépôt en hériterait. Ce compte ne peut ni rien y créer ni lire les fichiers.
DAEMON_UID="$(id -u daemon 2>/dev/null)"
DAEMON_GID="$(id -g daemon 2>/dev/null)"
comme_daemon() { setpriv --reuid "$DAEMON_UID" --regid "$DAEMON_GID" --clear-groups -- "$@"; }
acl_par_defaut() {
    if command -v setfacl >/dev/null 2>&1; then
        setfacl -d -m "u:$2:rwx" "$1"
    else
        python3 -I - "$1" "$2" <<'PY'
import os, struct, sys
U = 0xFFFFFFFF  # entrées : propriétaire rwx, compte rwx, groupe r-x, masque rwx, autres r-x
e = [(0x01, 7, U), (0x02, 7, int(sys.argv[2])), (0x04, 5, U), (0x10, 7, U), (0x20, 5, U)]
os.setxattr(sys.argv[1], "system.posix_acl_default", struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *x) for x in e))
PY
    fi
}
sans_acl_par_defaut() {
    setfacl -k "$1" 2>/dev/null || python3 -I -c 'import os, sys; os.removexattr(sys.argv[1], "system.posix_acl_default")' "$1"
}
if [[ -n "$DAEMON_UID" ]] && acl_par_defaut "$HOME_N" "$DAEMON_UID" 2>/dev/null; then
    copie_nobody
    depot_conforme && ! comme_daemon touch "$DIR_N/essai" 2>/dev/null && ! comme_daemon head -c 16 "$C_N" >/dev/null 2>&1 &&
        ok "ACL par défaut sur le dossier personnel : dépôt 0750, copie faite, l'autre compte ne crée ni ne lit rien" ||
        fail "ACL par défaut : $RC $(stat -c '%U:%G %a' "$DIR_N" 2>&1) $(ls -la "$DIR_N" 2>&1) $OUT"
    copie --fait >/dev/null
    sans_acl_par_defaut "$HOME_N"
else
    echo "  - cas de l'ACL par défaut non essayé : compte « daemon » absent, ni setfacl ni python3, ou disque sans ACL"
fi

# g) Refus qui disent la vraie cause et quoi faire : droits impossibles à poser sur le dossier de dépôt (disque qui ne
#    garde pas les droits : un faux chmod n'agit pas sur « . »), dépôt des fichiers impossible (disque plein : un faux
#    mv échoue). Rien n'est laissé.
mkdir -m 755 "$WORK/faux-chmod" "$WORK/faux-mv"
# (Textes de programmes : pas d'expansion voulue.)
# shellcheck disable=SC2016
printf '#!/usr/bin/env bash\n[[ "${*: -1}" == . ]] && exit 0\nexec %q "$@"\n' "$(command -v chmod)" >"$WORK/faux-chmod/chmod"
# shellcheck disable=SC2016
printf '#!/usr/bin/env bash\n[[ "${*: -1}" == ./ ]] && { echo "mv: plus de place sur le disque" >&2; exit 1; }\nexec %q "$@"\n' \
    "$(command -v mv)" >"$WORK/faux-mv/mv"
chmod 755 "$WORK/faux-chmod/chmod" "$WORK/faux-mv/mv"
PATH="$WORK/faux-chmod:$PATH" copie_nobody
[[ "$RC" -ne 0 && "$OUT" == *"droits voulus"*"un autre compte avec --pour"* && ! -e "$DIR_N" ]] && intacts &&
    ok "droits impossibles à poser : refus qui le dit et propose un autre compte, rien n'est laissé" ||
    fail "droits impossibles : $RC $OUT"
PATH="$WORK/faux-mv:$PATH" copie_nobody
[[ "$RC" -ne 0 && "$OUT" == *"plus de place"*"Libérez de la place"*"relancez la commande"* && ! -e "$DIR_N" ]] && intacts &&
    ok "dépôt impossible (disque plein) : refus qui le dit et dit quoi faire, rien n'est laissé" ||
    fail "dépôt impossible : $RC $OUT"

[[ -z "$(find /var/tmp -maxdepth 1 -name 'rendevo-copie.*' -newer "$WORK/cible" 2>/dev/null)" ]] &&
    ok "aucun dossier de travail laissé dans /var/tmp" || fail "dossier de travail laissé dans /var/tmp"

echo "== 5. Dossier des sauvegardes au compte de l'application : aucun lien suivi par root (SRV-07)"
# Sur le serveur, /var/backups/resco appartient au compte « resco » (0700) : ce compte (joué par « nobody ») peut y poser
# des liens symboliques aux noms que le programme, lancé en root, écrit ou lit. Rien ne doit en sortir hors de ce dossier.
B_R="$WORK/backups-resco"
mkdir -m 700 "$B_R"
chown nobody: "$B_R"
copie_resco() {  # copie_resco ARGUMENTS… : comme « copie », compte de l'application = nobody, sauvegardes dans $B_R
    OUT="$(RESCO_ETC="$WORK/etc" RESCO_BACKUP_DIR="$B_R" RESCO_USER=nobody RESCO_COPIE_DESTINATION="$HOME_N" \
        RESCO_COPIE_PHRASE_CLES="$PHRASE_CLES" RESCO_COPIE_PHRASE_BASE="$PHRASE_BASE" "$WORK/scripts/copie_hors_serveur.sh" "$@" 2>&1)"
    RC=$?
}
pieger() {  # pieger NOM CIBLE : lien posé par le compte de l'application dans son dossier
    rm -f -- "${B_R:?}/$1"
    comme_nobody ln -s "$2" "$B_R/$1"
}
TEMOIN_R="$B_R/derniere-copie-hors-serveur"
pieger derniere-copie-hors-serveur "$WORK/cible"
copie_resco --dsi
[[ "$RC" -eq 0 ]] && intacts && [[ ! -L "$TEMOIN_R" && "$(head -n 1 "$TEMOIN_R")" == "dsi $(date -u +%F)" ]] &&
    ok "--dsi : lien posé à la place du témoin remplacé, jamais suivi (fichier de root intact)" ||
    fail "--dsi : $RC $(cat "$WORK/cible") $(ls -la "$B_R") $OUT"
pieger derniere-copie-hors-serveur "$WORK/cible"
pieger .copie-hors-serveur-en-attente "$WORK/cible"
copie_resco --fait
[[ "$RC" -eq 0 ]] && intacts && [[ ! -L "$TEMOIN_R" && "$(head -n 1 "$TEMOIN_R")" == "$(date -u +%F)" ]] &&
    ok "--fait : témoin écrit sans suivre le lien (fichier de root intact)" ||
    fail "--fait : $RC $(cat "$WORK/cible") $(ls -la "$B_R") $OUT"
# Ancien emplacement de la copie en attente, écrit par le compte de l'application : il désigne un dossier de root au
# nom attendu, que root ne doit pas supprimer.
mkdir -m 755 "$WORK/dossier-de-root/rendevo-a-copier"
rm -f -- "$B_R/.copie-hors-serveur-en-attente"
# shellcheck disable=SC2016  # texte d'un programme lancé par sh
comme_nobody sh -c 'printf "%s\n" "$1" >"$2"' _ "$WORK/dossier-de-root/rendevo-a-copier" "$B_R/.copie-hors-serveur-en-attente"
copie_resco --fait
[[ -d "$WORK/dossier-de-root/rendevo-a-copier" ]] && ok "--fait : un chemin écrit par le compte de l'application n'est pas supprimé" ||
    fail "--fait a supprimé un dossier désigné par le compte de l'application : $OUT"
rmdir -- "$WORK/dossier-de-root/rendevo-a-copier"
# Préparation : empreinte manquante remplacée par un lien vers un fichier de root absent (root l'aurait créé), lien posé
# à l'ancien nom de la copie en attente.
cp -p "$WORK/scripts/backup.sh" "$WORK/backup-normal.sh"
cat >"$WORK/scripts/backup.sh" <<EOF
#!/usr/bin/env bash
f="\$RESCO_BACKUP_DIR/resco-\$(date -u +%Y%m%dT%H%M%SZ)-manuelle.dump"
head -c 4096 /dev/urandom >"\$f"
ln -s "$WORK/cree-par-root" "\$f.sha256"
echo "\$f"
EOF
pieger .copie-hors-serveur-en-attente "$WORK/cible"
copie_resco --pour nobody
[[ "$RC" -eq 0 && ! -e "$WORK/cree-par-root" && ! -L "$WORK/cree-par-root" ]] && intacts &&
    [[ -n "$(find "$DIR_N" -name 'rendevo-sauvegarde-*.chiffre' -type f 2>/dev/null)" ]] &&
    ok "préparation : empreinte écrite sans suivre le lien, rien créé hors du dossier, copie faite" ||
    fail "préparation (empreinte piégée) : $RC $(ls -la "$WORK" "$B_R") $OUT"
copie_resco --fait >/dev/null
[[ ! -e "$DIR_N" ]] && ok "copie en attente retrouvée et retirée par --fait (dossier de root)" || fail "dossier de dépôt laissé : $(ls -la "$HOME_N")"
# Sauvegarde annoncée hors du dossier des sauvegardes (fichier de root) : refusée, la plus récente du dossier est prise.
cat >"$WORK/scripts/backup.sh" <<EOF
#!/usr/bin/env bash
echo "$WORK/cible"
EOF
copie_resco --pour nobody
[[ "$RC" -eq 0 && ! -e "$WORK/cible.sha256" && "$OUT" == *"la plus récente est copiée"* ]] && intacts &&
    ok "sauvegarde annoncée hors du dossier des sauvegardes : ignorée, rien écrit à côté d'elle" ||
    fail "sauvegarde hors du dossier : $RC $(ls -la "$WORK") $OUT"
copie_resco --fait >/dev/null
cp -p "$WORK/backup-normal.sh" "$WORK/scripts/backup.sh"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
