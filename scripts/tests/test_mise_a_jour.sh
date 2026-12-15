#!/usr/bin/env bash
# =============================================================================
# Test de scripts/mise_a_jour.sh (« resco-mise-a-jour ») : mise à jour de Debian, de Rendevo, ou des deux.
# Rien n'est installé : fausse version en service, faux apt-get, systemctl, curl (page /sante) et deploy/upgrade.sh
# des kits ; chaque appel est noté dans un journal.
#
# Vérifié :
#   1. aide ; sans choix et sans écran : refus clair ; « --etat » ne change rien ;
#   2. Debian : sources injoignables (même quand apt-get répond 0) ou liste verrouillée par la mise à jour automatique
#      → rien modifié, code 1 ; déjà à jour ; sans écran ni --oui → code 1 ; téléchargement, puis sauvegarde, puis
#      installation, réglages gardés (--force-confold), aucun paquet retiré, Rendevo redémarré et contrôlé ;
#      téléchargement impossible ou verrou de dpkg tenu → rien modifié, code 1 ; installation interrompue ou site
#      muet ensuite → code 2 ; secrets de resco.env jamais transmis ;
#   3. Rendevo : kit le plus récent trouvé (kit des sources ignoré), copié chez root avant d'être vérifié, empreinte
#      exigée sans écran, bonne ou mauvaise empreinte, kit déjà en service ou plus ancien, contenu inattendu refusé,
#      codes 0 / 1 / 2 / imprévu de upgrade.sh, options transmises, copies de travail abandonnées retirées ; signature
#      de l'auteur vérifiée quand sa clé est installée, ancien SHA256SUMS d'une autre livraison sans effet, SHA256SUMS
#      du kit vérifié tout seul (archive conforme acceptée, archive abîmée refusée) ;
#   4. « --tout » : Debian puis Rendevo ; Rendevo pas lancé si Debian demande une intervention ; --kit inexistant
#      refusé avant de toucher à Debian ;
#   5. redémarrage : demandé par Debian (fichier, noyau plus récent ou nouvelle révision du même noyau), jamais sans
#      --redemarrer, jamais après un échec ;
#   6. un seul lancement à la fois (verrou dans le dossier de root) ; journal de chaque lancement, 30 gardés.
#
# Prérequis : bash, coreutils, tar, util-linux (flock), ssh-keygen (paquet openssh-client), être root (le script
# l'exige). Ni réseau, ni base.
# Usage :  sudo scripts/tests/test_mise_a_jour.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (le script l'exige)."; exit 2; }
command -v ssh-keygen >/dev/null 2>&1 || { echo "ssh-keygen introuvable : installez le paquet openssh-client."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

# --- Faux serveur ------------------------------------------------------------------------------------------------
PREFIX="$WORK/opt"
mkdir -p "$WORK/scripts/lib" "$WORK/etc" "$WORK/bin" "$WORK/root" "$WORK/boot" "$WORK/backups"
cp "$REPO/scripts/mise_a_jour.sh" "$REPO/scripts/verify_release.sh" "$WORK/scripts/"
cp "$REPO/scripts/lib/common.sh" "$REPO/scripts/lib/signature.sh" "$WORK/scripts/lib/"
printf 'RESCO_SECRET_KEY=secret-tres-reconnaissable\nRESCO_ALLOWED_HOSTS=rdv.exemple.invalid\n' >"$WORK/etc/resco.env"

# Fausse version en service, avec une fausse sauvegarde qui note son passage.
make_installed() {
    rm -rf "$PREFIX"
    mkdir -p "$PREFIX/releases/$1/scripts"
    echo "$1" >"$PREFIX/releases/$1/VERSION"
    cat >"$PREFIX/releases/$1/scripts/backup.sh" <<'SH'
#!/usr/bin/env bash
echo "sauvegarde $* PGDATABASE=${PGDATABASE:-}" >>"$FAKE_LOG"
f="$FAKE_BACKUPS/resco-avant-maj.dump"; : >"$f"; echo "$f"
SH
    chmod 755 "$PREFIX/releases/$1/scripts/backup.sh"
    ln -sfn "$PREFIX/releases/$1" "$PREFIX/current"
}

# Faux outils. apt-get : FAKE_APT_UPDATE=ko (source injoignable, réponse 0 quand même) ou verrou (mise à jour
# automatique en cours), FAKE_APT_SIM (sortie de la simulation), FAKE_APT_DOWNLOAD=ko (paquets pas téléchargés),
# FAKE_APT_INSTALL=ko (installation interrompue) ou verrou (dpkg occupé). curl : FAKE_HEALTH=ko (site muet).
# dpkg-query : FAKE_KERNEL_PKG (version du paquet du noyau qui tourne).
cat >"$WORK/bin/apt-get" <<'SH'
#!/usr/bin/env bash
echo "apt-get $*" >>"$FAKE_LOG"
env | grep -q 'secret-tres-reconnaissable' && echo "SECRET VU PAR APT" >>"$FAKE_LOG"
case " $* " in
    *" update "*)
        if [[ "${FAKE_APT_UPDATE:-ok}" == "verrou" ]]; then
            echo "E: Could not get lock /var/lib/apt/lists/lock. It is held by process 4242 (apt-get)"
            exit 100
        fi
        if [[ "${FAKE_APT_UPDATE:-ok}" == "ko" ]]; then
            echo "Err:1 http://miroir.exemple.invalid/debian trixie InRelease"
            echo "  Could not resolve 'miroir.exemple.invalid'"
            echo "W: Failed to fetch http://miroir.exemple.invalid/debian/dists/trixie/InRelease"
            echo "W: Some index files failed to download. They have been ignored, or old ones used instead."
        fi
        exit 0 ;;
    *" -s "*) printf '%s\n' "${FAKE_APT_SIM:-}"; exit 0 ;;
    *" --download-only "*)
        echo "TÉLÉCHARGEMENT" >>"$FAKE_LOG"
        [[ "${FAKE_APT_DOWNLOAD:-ok}" == "ko" ]] && { echo "E: Failed to fetch http://miroir.exemple.invalid/debian/pool/main/o/openssl/openssl_3.5.1-1+deb13u1_amd64.deb  403  Forbidden"; exit 100; }
        exit 0 ;;
    *" -y "*)
        echo "INSTALLATION" >>"$FAKE_LOG"
        [[ "${FAKE_APT_INSTALL:-ok}" == "ko" ]] && { echo "E: Sub-process /usr/bin/dpkg returned an error code (1)"; exit 100; }
        [[ "${FAKE_APT_INSTALL:-ok}" == "verrou" ]] && { echo "E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 4242 (unattended-upgr)"; exit 100; }
        exit 0 ;;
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
[[ "$*" == *"linux-image-6.12.1-amd64"* ]] && printf '%s' "${FAKE_KERNEL_PKG:-6.12.1-1}"
exit 0
SH
cat >"$WORK/bin/curl" <<'SH'
#!/usr/bin/env bash
[[ "${FAKE_HEALTH:-ok}" == "ok" ]] || exit 22
echo '{"status": "ok"}'
SH
chmod 755 "$WORK/bin/"*

SIM_3='Reading package lists...
Inst libssl3t64 [3.5.1-1] (3.5.1-1+deb13u1 Debian-Security:13/stable-security [amd64])
Inst openssl [3.5.1-1] (3.5.1-1+deb13u1 Debian-Security:13/stable-security [amd64])
Inst linux-image-6.12.99-amd64 (6.12.99-1 Debian:13.3/stable [amd64])
Conf libssl3t64 (3.5.1-1+deb13u1 Debian-Security:13/stable-security [amd64])'
SIM_0='Reading package lists...
0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.'

# Kit : resco-<version>/deploy/upgrade.sh note son dossier, ses options et ce qu'il voit, et sort avec FAKE_UPGRADE_RC.
make_kit() {
    local version="$1" dest="$2" extra="${3:-}" build="$WORK/build-$1"
    rm -rf "$build"
    mkdir -p "$build/resco-$version/deploy"
    echo "$version" >"$build/resco-$version/VERSION"
    cat >"$build/resco-$version/deploy/upgrade.sh" <<'SH'
#!/usr/bin/env bash
echo "upgrade.sh $* depuis $PWD" >>"$FAKE_LOG"
env | grep -q 'secret-tres-reconnaissable' && echo "SECRET VU PAR UPGRADE" >>"$FAKE_LOG"
exit "${FAKE_UPGRADE_RC:-0}"
SH
    chmod 755 "$build/resco-$version/deploy/upgrade.sh"
    # Repère de fabrication, comme build_release.sh (KIT_COMMIT donné) : sert à reconnaître un kit au même numéro.
    if [[ -n "${KIT_COMMIT:-}" ]]; then printf 'version=%s\ncommit=%s\n' "$version" "$KIT_COMMIT" >"$build/resco-$version/BUILD-INFO"; fi
    if [[ "$extra" == "intrus" ]]; then mkdir -p "$build/autre" && echo x >"$build/autre/f"; fi
    mkdir -p "$(dirname "$dest")"
    if [[ "$extra" == "intrus" ]]; then
        tar -czf "$dest" -C "$build" "resco-$version" autre
    else
        tar -czf "$dest" -C "$build" "resco-$version"
    fi
}

maj() {
    : >"$WORK/log"
    OUT="$(PATH="$WORK/bin:$PATH" FAKE_LOG="$WORK/log" FAKE_BACKUPS="$WORK/backups" RESCO_PREFIX="$PREFIX" \
        RESCO_ETC="$WORK/etc" RESCO_USER=root RESCO_KIT_DIRS="$WORK/root" RESCO_MAJ_WORK="$WORK/travail" \
        RESCO_MAJ_LOG_DIR="$WORK/journaux" RESCO_REBOOT_FLAG="$WORK/reboot-required" RESCO_BOOT_DIR="$WORK/boot" \
        RESCO_RUNNING_KERNEL="6.12.1-amd64" RESCO_KERNEL_BUILD="#1 SMP PREEMPT_DYNAMIC Debian 6.12.1-1 (2026-01-01)" \
        "$WORK/scripts/mise_a_jour.sh" "$@" </dev/null 2>&1)"
    RC=$?
}
logged() { grep -qF -- "$1" "$WORK/log"; }
line_of() { grep -nF -- "$1" "$WORK/log" | head -n 1 | cut -d: -f1; }
empreinte() { sha256sum "$1" | cut -c1-64 | fold -w4 | paste -sd' '; }
reset_kits() { rm -rf "${WORK:?}/root" "${WORK:?}/travail"; mkdir -p "$WORK/root"; }

make_installed 0.7.0-rc2

echo "== 1. Aide, choix, état"
maj --aide
[[ "$RC" -eq 0 && "$OUT" == *"--debian"*"--rendevo"*"--etat"* ]] && ok "aide" || fail "aide : $RC $OUT"
maj
[[ "$RC" -eq 1 && "$OUT" == *"--tout, --debian ou --rendevo"* ]] && ok "sans choix ni écran : refus clair" || fail "sans choix : $RC $OUT"
maj --debian --rendevo
[[ "$RC" -eq 1 && "$OUT" == *"une seule action"* ]] && ok "deux actions : refus" || fail "deux actions : $RC $OUT"
make_kit 0.7.0 "$WORK/root/kit-rendevo-0.7.0/serveur/resco-0.7.0.tar.gz"
FAKE_APT_SIM="$SIM_3" maj --etat
[[ "$RC" -eq 0 && "$OUT" == *"Rendevo en service : 0.7.0-rc2"*"resco-0.7.0.tar.gz (version 0.7.0)"*"en attente : 3"* ]] &&
    ok "état : version, kit, mises à jour en attente" || fail "état : $OUT"
! logged "update" && ! logged "INSTALLATION" && ! logged "upgrade.sh" && ok "état : rien n'est modifié" || fail "état : $(cat "$WORK/log")"

echo "== 2. Debian"
FAKE_APT_UPDATE=ko FAKE_APT_SIM="$SIM_3" maj --debian --oui
[[ "$RC" -eq 1 && "$OUT" == *"ne joint pas ses sources"*"miroir Debian ou un proxy"* ]] &&
    ok "sources injoignables (apt-get a répondu 0) : message clair, code 1" || fail "sources injoignables : $RC $OUT"
! logged "INSTALLATION" && ! logged "sauvegarde" && ok "rien n'est installé ni sauvegardé" || fail "modifié : $(cat "$WORK/log")"

FAKE_APT_UPDATE=verrou FAKE_APT_SIM="$SIM_3" maj --debian --oui
[[ "$RC" -eq 1 && "$OUT" == *"mise à jour automatique"*"Relancez resco-mise-a-jour dans quelques minutes"* && "$OUT" != *"miroir Debian"* ]] &&
    ! logged "INSTALLATION" && ok "liste verrouillée par la mise à jour automatique : « relancez », pas « voir la DSI »" || fail "verrou de la liste : $RC $OUT"

FAKE_APT_SIM="$SIM_3" maj --debian
[[ "$RC" -eq 1 && "$OUT" == *"ajoutez --oui"* ]] && ! logged "TÉLÉCHARGEMENT" && ! logged "INSTALLATION" &&
    ok "sans écran ni --oui : rien installé, code 1 (pas un « non » silencieux)" || fail "sans --oui : $RC $OUT"

FAKE_APT_SIM="$SIM_3" FAKE_APT_DOWNLOAD=ko maj --debian --oui
[[ "$RC" -eq 1 && "$OUT" == *"403  Forbidden"*"pas pu être téléchargées"* && "$OUT" != *"INTERVENTION"* ]] &&
    ! logged "INSTALLATION" && ! logged "sauvegarde" && ok "téléchargement impossible : rien modifié, ni sauvegarde, code 1" || fail "téléchargement : $RC $OUT"

FAKE_APT_SIM="$SIM_3" FAKE_APT_INSTALL=verrou maj --debian --oui
[[ "$RC" -eq 1 && "$OUT" == *"occupé par une autre installation"* && "$OUT" != *"dpkg --configure"* ]] &&
    ok "verrou de dpkg tenu : rien installé, code 1, pas d'intervention" || fail "verrou de dpkg : $RC $OUT"

FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$RC" -eq 0 && "$OUT" == *"Debian  : ✓ déjà à jour"* ]] && ok "déjà à jour (code 0)" || fail "déjà à jour : $RC $OUT"
! logged "INSTALLATION" && ! logged "sauvegarde" && ! logged "try-restart" && ok "ni sauvegarde, ni installation, ni redémarrage de Rendevo" || fail "à jour : $(cat "$WORK/log")"

FAKE_APT_SIM="$SIM_3" maj --debian --oui
[[ "$RC" -eq 0 && "$OUT" == *"3 mise(s) à jour à installer"*"linux-image-6.12.99-amd64 6.12.99-1"*"✓ 3 mise(s) à jour installée(s)"* ]] &&
    ok "trois mises à jour listées puis installées (code 0)" || fail "installation : $RC $OUT"
t="$(line_of "TÉLÉCHARGEMENT")"; s="$(line_of "sauvegarde --type avant-maj")"; i="$(line_of "INSTALLATION")"
r="$(line_of "systemctl try-restart resco.service")"
[[ -n "$t" && -n "$s" && -n "$i" && -n "$r" && "$t" -lt "$s" && "$s" -lt "$i" && "$i" -lt "$r" ]] &&
    ok "téléchargement, puis sauvegarde, puis installation, puis redémarrage de Rendevo" || fail "ordre : $(cat "$WORK/log")"
logged "PGDATABASE=resco" && ok "sauvegarde avec les réglages de la base" || fail "réglages de la base absents : $(cat "$WORK/log")"
grep -F -- " -y " "$WORK/log" | grep -q -- "--force-confold" && grep -F -- " -y " "$WORK/log" | grep -q -- "--with-new-pkgs upgrade" &&
    ! grep -qE "apt-get .*(dist-upgrade|full-upgrade|autoremove|remove)" "$WORK/log" &&
    ok "réglages adaptés gardés, aucun paquet retiré, pas de changement de version de Debian" || fail "options d'apt-get : $(cat "$WORK/log")"
! logged "SECRET VU" && ok "les secrets de resco.env ne sont pas transmis à apt-get" || fail "secret transmis à apt-get"
ls "$WORK/journaux/"*.log >/dev/null 2>&1 && grep -q "3 mise(s) à jour installée(s)" "$WORK/journaux/"*.log &&
    ok "journal du lancement écrit" || fail "journal absent"

FAKE_APT_SIM="$SIM_3" FAKE_APT_INSTALL=ko maj --debian --oui
[[ "$RC" -eq 2 && "$OUT" == *"dpkg --configure -a"* && "$OUT" == *"Debian  : ✗ installation interrompue : INTERVENTION de la DSI"* ]] &&
    ok "installation interrompue : code 2, marche à suivre" || fail "installation interrompue : $RC $OUT"
ls "$WORK/journaux/"*-apt.txt >/dev/null 2>&1 && grep -q "dpkg returned an error" "$WORK/journaux/"*-apt.txt &&
    ok "détail d'apt-get gardé à côté du journal" || fail "détail d'apt-get absent : $(ls "$WORK/journaux")"
! logged "try-restart" && ok "Rendevo pas redémarré après une installation interrompue" || fail "redémarré : $(cat "$WORK/log")"

FAKE_APT_SIM="$SIM_3" FAKE_HEALTH=ko maj --debian --oui
[[ "$RC" -eq 2 && "$OUT" == *"Rendevo ne répond plus"*"journalctl -u resco"* ]] && ok "site muet après les mises à jour : code 2" || fail "site muet : $RC $OUT"

echo "== 3. Rendevo"
reset_kits
make_kit 0.7.0-rc3 "$WORK/root/kit-rendevo-0.7.0-rc3/resco-0.7.0-rc3.tar.gz"
make_kit 0.7.0 "$WORK/root/livraisons/0.7.0/resco-0.7.0.tar.gz"
make_kit 0.6.0 "$WORK/root/resco-0.6.0.tar.gz"
make_kit 0.9.0 "$WORK/root/kit-rendevo-0.9.0/documentation/code-source/resco-0.9.0-source.tar.gz"
KIT="$WORK/root/livraisons/0.7.0/resco-0.7.0.tar.gz"
BON="$(empreinte "$KIT")"

maj --rendevo --oui
[[ "$RC" -eq 1 && "$OUT" == *"--empreinte"* ]] && ! logged "upgrade.sh" && ok "sans écran ni empreinte : kit refusé, rien lancé" || fail "sans empreinte : $RC $OUT"
[[ -z "$(find "$WORK/travail" -maxdepth 1 -name 'rendevo-*' 2>/dev/null)" ]] && ok "copie de travail retirée" || fail "copie restée : $(ls "$WORK/travail")"

maj --rendevo --oui --empreinte "$(tr 'a-f' 'A-F' <<<"$BON")"
[[ "$RC" -eq 0 && "$OUT" == *"Kit trouvé : $KIT (version 0.7.0)"*"Rendevo : ✓ version 0.7.0 en service (avant : 0.7.0-rc2)"* ]] &&
    ok "kit le plus récent choisi (0.7.0, pas le kit des sources), empreinte en majuscules acceptée" || fail "mise à jour : $RC $OUT"
logged "upgrade.sh --oui depuis $WORK/travail/rendevo-0.7.0." && ok "upgrade.sh du kit lancé depuis une copie dans le dossier de root, avec --oui" || fail "lancement : $(cat "$WORK/log")"
[[ "$(stat -c '%a' "$WORK/travail")" == "700" ]] && ok "dossier de travail fermé aux autres comptes (0700)" || fail "droits : $(stat -c '%a' "$WORK/travail")"
! logged "SECRET VU" && ok "les secrets de resco.env ne sont pas transmis à upgrade.sh (il les lit lui-même)" || fail "secret transmis"
[[ -f "$KIT" && -z "$(find "$WORK/travail" -maxdepth 1 -name 'rendevo-*')" ]] && ok "kit d'origine intact, copie de travail retirée" || fail "fichiers : $(ls -R "$WORK/travail")"

maj --rendevo --oui --empreinte "0000 $BON"
[[ "$RC" -eq 1 && "$OUT" == *"ne correspond pas"*"n'est PAS installé"* ]] && ! logged "upgrade.sh" && ok "mauvaise empreinte : refus, rien lancé" || fail "mauvaise empreinte : $RC $OUT"

FAKE_UPGRADE_RC=1 maj --rendevo --oui --empreinte "$BON" --restauration-auto
[[ "$RC" -eq 1 && "$OUT" == *"pas faite : la version 0.7.0-rc2 reste en service"* ]] && ok "échec ou refus de upgrade.sh : code 1, ancienne version en service" || fail "code 1 : $RC $OUT"
logged "upgrade.sh --oui --restauration-auto" && ok "--restauration-auto transmise à upgrade.sh" || fail "option non transmise : $(cat "$WORK/log")"
FAKE_UPGRADE_RC=2 maj --rendevo --oui --empreinte "$BON"
[[ "$RC" -eq 2 && "$OUT" == *"INTERVENTION nécessaire : le site est arrêté"* ]] && ok "intervention nécessaire : code 2" || fail "code 2 : $RC $OUT"
[[ -n "$(find "$WORK/travail" -maxdepth 1 -name 'rendevo-0.7.0.*')" ]] && ok "kit gardé pour l'intervention" || fail "kit retiré"
[[ "$OUT" != *"Site    :"* ]] && ok "pas de contrôle du site arrêté exprès" || fail "contrôle du site : $OUT"
FAKE_UPGRADE_RC=7 maj --rendevo --oui --empreinte "$BON"
[[ "$RC" -eq 2 && "$OUT" == *"arrêt imprévu de la mise à jour (code 7)"*"Site    : ✓ répond"* ]] &&
    ok "code imprévu de upgrade.sh : code 2, et le site est contrôlé (rien n'est supposé)" || fail "code imprévu : $RC $OUT"
mkdir -p "$WORK/travail/rendevo-0.6.9.abandon"
FAKE_UPGRADE_RC=1 maj --rendevo --oui --empreinte "$BON"
[[ ! -e "$WORK/travail/rendevo-0.6.9.abandon" && "$(find "$WORK/travail" -maxdepth 2 -name .intervention | wc -l)" -eq 2 ]] &&
    ok "copie abandonnée (lancement interrompu) retirée, copies gardées pour une intervention conservées" || fail "copies : $(ls -a "$WORK/travail")"
rm -rf "${WORK:?}/travail"

make_installed 0.7.0
maj --rendevo --oui --empreinte "$BON"
[[ "$RC" -eq 0 && "$OUT" == *"déjà à jour (version 0.7.0)"* ]] && ! logged "upgrade.sh" && ok "kit déjà en service : rien à faire" || fail "déjà en service : $RC $OUT"
# Même numéro, autre fabrication : refusé clairement (avant : « déjà à jour », et rien n'était installé sans le dire).
printf 'version=0.7.0\ncommit=aaaa\n' >"$PREFIX/releases/0.7.0/BUILD-INFO"
reset_kits
KIT_COMMIT=bbbb make_kit 0.7.0 "$WORK/root/resco-0.7.0.tar.gz"
maj --rendevo --oui --empreinte "$(empreinte "$WORK/root/resco-0.7.0.tar.gz")"
[[ "$RC" -eq 1 && "$OUT" == *"son contenu est différent"*"PAS installé"*"nouveau numéro de version"* &&
    "$OUT" == *"Rendevo : ✗ kit refusé : même numéro que la version en service (0.7.0), mais contenu différent."* &&
    "$OUT" != *"déjà à jour (version 0.7.0)"* ]] && ! logged "upgrade.sh" &&
    ok "même numéro, contenu différent : refusé clairement (pas « déjà à jour »), code 1, rien lancé" || fail "même numéro, autre contenu : $RC $OUT"
reset_kits
KIT_COMMIT=aaaa make_kit 0.7.0 "$WORK/root/resco-0.7.0.tar.gz"
maj --rendevo --oui --empreinte "$(empreinte "$WORK/root/resco-0.7.0.tar.gz")"
[[ "$RC" -eq 0 && "$OUT" == *"déjà à jour (version 0.7.0)"* ]] && ! logged "upgrade.sh" &&
    ok "même numéro, même fabrication : déjà à jour" || fail "même kit : $RC $OUT"
reset_kits
make_kit 0.6.0 "$WORK/root/resco-0.6.0.tar.gz"
maj --rendevo --oui
[[ "$RC" -eq 0 && "$OUT" == *"plus ancien"* ]] && ! logged "upgrade.sh" && ok "kit plus ancien : rien n'est fait" || fail "plus ancien : $RC $OUT"
reset_kits
maj --rendevo --oui
[[ "$RC" -eq 0 && "$OUT" == *"aucun nouveau kit"* ]] && ok "aucun kit : rien à faire (code 0)" || fail "aucun kit : $RC $OUT"

make_installed 0.7.0-rc2
# Kit d'avant la 0.7.0-rc12 (tout à la racine du kit) : le SHA256SUMS à côté de l'archive suffit.
reset_kits
KD="$WORK/root/kit-rendevo-0.7.0"
make_kit 0.7.0 "$KD/resco-0.7.0.tar.gz"
make_kit 0.7.0 "$KD/resco-0.7.0-source.tar.gz"
(cd "$KD" && sha256sum resco-0.7.0.tar.gz resco-0.7.0-source.tar.gz >SHA256SUMS)
maj --rendevo --oui
[[ "$RC" -eq 0 && "$OUT" == *"Empreinte du kit conforme (fichier SHA256SUMS du kit)."*"✓ version 0.7.0 en service"* ]] &&
    ok "kit rangé à l'ancienne : archive vérifiée toute seule" || fail "kit à l'ancienne : $RC $OUT"
make_installed 0.7.0-rc2
# Kit décompressé tel que livré (0.7.0-rc12 et suivantes) : l'archive et son SHA256SUMS dans serveur/, les sources dans
# documentation/code-source/ ; vérifié sans question ni --empreinte.
reset_kits
KD="$WORK/root/kit-rendevo-0.7.0/serveur"
make_kit 0.7.0 "$KD/resco-0.7.0.tar.gz"
make_kit 0.7.0 "$WORK/root/kit-rendevo-0.7.0/documentation/code-source/resco-0.7.0-source.tar.gz"
echo "réponses" >"$KD/reponses-modele.conf"
(cd "$KD" && sha256sum resco-0.7.0.tar.gz reponses-modele.conf >SHA256SUMS)
maj --rendevo --oui
[[ "$RC" -eq 0 && "$OUT" == *"$KD/resco-0.7.0.tar.gz"*"Empreinte du kit conforme (fichier SHA256SUMS du kit)."*"✓ version 0.7.0 en service"* ]] &&
    ok "SHA256SUMS de la partie serveur/ du kit : archive vérifiée toute seule, sans empreinte à donner" || fail "SHA256SUMS du kit : $RC $OUT"
make_installed 0.7.0-rc2
echo "abîmé" >>"$KD/resco-0.7.0.tar.gz"
maj --rendevo --oui
[[ "$RC" -eq 1 && "$OUT" == *"n'est pas celle du fichier SHA256SUMS"*"Recopiez le kit"* ]] && ! logged "upgrade.sh" &&
    ok "archive qui ne correspond pas au SHA256SUMS du kit : refusée, rien lancé" || fail "archive abîmée : $RC $OUT"
reset_kits
make_kit 0.7.0 "$WORK/root/resco-0.7.0.tar.gz" intrus
maj --rendevo --oui --empreinte "$(empreinte "$WORK/root/resco-0.7.0.tar.gz")"
[[ "$RC" -eq 1 && "$OUT" == *"n'est pas celui attendu"* ]] && ! logged "upgrade.sh" && ok "contenu inattendu (deux dossiers) : refusé" || fail "intrus : $RC $OUT"

echo "== 3 bis. Signature de l'auteur"
reset_kits
LIV="$WORK/root/livraisons/0.7.0"
make_kit 0.7.0 "$LIV/resco-0.7.0.tar.gz"
ssh-keygen -q -t ed25519 -N '' -C auteur -f "$WORK/auteur" </dev/null
printf 'prj-resco namespaces="resco-livraison" %s\n' "$(cat "$WORK/auteur.pub")" >"$WORK/etc/signataires-autorises"
chmod 644 "$WORK/etc/signataires-autorises"
(cd "$LIV" && sha256sum resco-0.7.0.tar.gz >SHA256SUMS && ssh-keygen -q -Y sign -f "$WORK/auteur" -n resco-livraison SHA256SUMS)
maj --rendevo --oui
[[ "$RC" -eq 0 && "$OUT" == *"Signature conforme"*"✓ version 0.7.0 en service"* ]] && ok "kit signé : signature vérifiée, pas d'empreinte à donner" || fail "signé : $RC $OUT"
echo "ajout" >>"$LIV/resco-0.7.0.tar.gz"
maj --rendevo --oui
[[ "$RC" -eq 1 && "$OUT" == *"PAS installé"* ]] && ! logged "upgrade.sh" && ok "kit modifié après signature : refusé" || fail "modifié : $RC $OUT"
make_kit 0.7.1 "$LIV/resco-0.7.1.tar.gz"
maj --rendevo --oui --empreinte "$(empreinte "$LIV/resco-0.7.1.tar.gz")"
[[ "$RC" -eq 0 && "$OUT" == *"Empreinte du kit conforme"*"✓ version 0.7.1 en service"* ]] &&
    ok "SHA256SUMS d'une autre livraison à côté : sans effet, empreinte vérifiée" || fail "ancien SHA256SUMS : $RC $OUT"
rm -f "$WORK/etc/signataires-autorises"

echo "== 4. Tout : Debian, puis Rendevo"
reset_kits
make_kit 0.7.0 "$WORK/root/resco-0.7.0.tar.gz"
BON="$(empreinte "$WORK/root/resco-0.7.0.tar.gz")"
FAKE_APT_SIM="$SIM_3" maj --tout --oui --empreinte "$BON"
[[ "$RC" -eq 0 && "$(line_of "INSTALLATION")" -lt "$(line_of "upgrade.sh")" ]] && ok "Debian d'abord, puis Rendevo (code 0)" || fail "tout : $RC $(cat "$WORK/log")"
FAKE_APT_UPDATE=ko maj --tout --oui --empreinte "$BON"
[[ "$RC" -eq 1 ]] && logged "upgrade.sh" && ok "sources Debian injoignables : Rendevo est quand même mis à jour, code 1" || fail "tout sans Debian : $RC $OUT"
FAKE_APT_SIM="$SIM_3" FAKE_APT_INSTALL=ko maj --tout --oui --empreinte "$BON"
[[ "$RC" -eq 2 && "$OUT" == *"pas lancé : Debian demande d'abord une intervention"* ]] && ! logged "upgrade.sh" &&
    ok "installation de Debian interrompue : Rendevo n'est pas lancé" || fail "tout après échec : $RC $OUT"
FAKE_APT_SIM="$SIM_3" maj --tout --oui --kit "$WORK/root/resco-0.7.9.tar.gz"
[[ "$RC" -eq 1 && "$OUT" == *"Kit introuvable"* ]] && ! logged "apt-get" && ok "--kit inexistant : refusé avant de toucher à Debian" || fail "--kit : $RC $OUT"

echo "== 5. Redémarrage"
FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$OUT" == *"Redémarrage : pas nécessaire"* ]] && ! logged "systemctl reboot" && ok "pas de redémarrage demandé : rien" || fail "sans besoin : $OUT"
touch "$WORK/boot/vmlinuz-6.12.1-amd64" "$WORK/boot/vmlinuz-6.12.99-amd64"
FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$OUT" == *"Debian le demande"*"Pensez à redémarrer"* ]] && ! logged "systemctl reboot" && ok "noyau plus récent : demandé, mais jamais avec --oui seul" || fail "--oui : $OUT"
FAKE_APT_SIM="$SIM_0" maj --debian --oui --redemarrer
logged "systemctl reboot" && ok "--redemarrer : redémarrage" || fail "--redemarrer : $(cat "$WORK/log")"
FAKE_APT_SIM="$SIM_3" FAKE_APT_INSTALL=ko maj --debian --oui --redemarrer
[[ "$RC" -eq 2 && "$OUT" == *"Ne redémarrez pas avant l'intervention"* ]] && ! logged "systemctl reboot" && ok "jamais de redémarrage après un échec" || fail "redémarrage après échec : $OUT"
rm -f "$WORK/boot/"*
FAKE_KERNEL_PKG="6.12.1-2" FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$OUT" == *"Debian le demande"* ]] && ok "même noyau, nouvelle révision du paquet : demandé" || fail "révision du noyau : $OUT"
touch "$WORK/reboot-required"
FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$OUT" == *"Debian le demande"* ]] && ok "fichier reboot-required : demandé" || fail "reboot-required : $OUT"
rm -f "$WORK/reboot-required"

echo "== 6. Un seul lancement, journaux"
mkdir -p "$WORK/travail"
exec 8>"$WORK/travail/verrou"
flock -n 8
FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$RC" -eq 1 && "$OUT" == *"déjà en cours"* ]] && ! logged "apt-get" && ok "deuxième lancement refusé pendant le premier" || fail "verrou : $RC $OUT"
exec 8>&-
for n in $(seq 1 40); do touch -d "2026-01-01 +$n hours" "$WORK/journaux/ancien-$n.log"; done
FAKE_APT_SIM="$SIM_0" maj --debian --oui
[[ "$(find "$WORK/journaux" -name '*.log' | wc -l)" -eq 30 && -n "$(find "$WORK/journaux" -newer "$WORK/journaux/ancien-40.log" -name '*.log')" ]] &&
    ok "30 journaux gardés, dont celui du lancement" || fail "journaux : $(find "$WORK/journaux" -name '*.log' | wc -l)"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
