#!/usr/bin/env bash
# =============================================================================
# Test de la signature des archives livrées (scripts/lib/signature.sh) : signature par l'auteur,
# vérification par deploy/install.sh et deploy/upgrade.sh (fonction verify_archive_checksums), et
# procédure de vérification manuelle de la DSI (docs/exploitation/signature.md).
#
# Garanties vérifiées : une archive signée intacte passe ; une archive modifiée, signée par une autre
# clé, privée de sa signature ou complétée par un fichier est refusée dès que la DSI a installé une
# clé de confiance ; sans clé de confiance, le comportement des versions précédentes est conservé.
#
# Prérequis : bash, coreutils, ssh-keygen (paquet openssh-client). Ni root, ni réseau, ni base.
# Usage :  scripts/tests/test_signature.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») et commandes passées entre apostrophes à « bash -c » :
# shellcheck disable=SC2015,SC2016,SC2094
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"

command -v ssh-keygen >/dev/null 2>&1 || { echo "ssh-keygen introuvable : installez le paquet openssh-client."; exit 2; }

WORK="$(mktemp -d)"
AGENT_PID=""
trap 'rm -rf "$WORK"; [[ -n "$AGENT_PID" ]] && kill "$AGENT_PID" 2>/dev/null' EXIT
FAILURES=0

ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

NS="resco-livraison"
PRINCIPAL="prj-resco"

# --- Clés : celle de l'auteur, et celle d'un tiers ---------------------------------------------------
ssh-keygen -q -t ed25519 -N '' -C "auteur" -f "$WORK/auteur" </dev/null
ssh-keygen -q -t ed25519 -N '' -C "intrus" -f "$WORK/intrus" </dev/null
AUTHOR_FP="$(ssh-keygen -lf "$WORK/auteur.pub" | awk '{print $2}')"
# Fichier de confiance, tel que la DSI le crée (docs/exploitation/signature.md).
mkdir -p "$WORK/etc"
printf '%s namespaces="%s" %s\n' "$PRINCIPAL" "$NS" "$(cat "$WORK/auteur.pub")" >"$WORK/etc/signataires-autorises"
chmod 644 "$WORK/etc/signataires-autorises"

# Bibliothèques testées, chargées comme le font build_release.sh et install.sh.
lib() {  # lib <commandes…> : exécute les commandes après avoir chargé les bibliothèques
    RESCO_ETC="$WORK/etc" bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/release.sh"; shift; eval "$*"' _ "$REPO" "$@"
}

# make_release <dossier> : fausse archive décompressée, avec SHA256SUMS comme build_release.sh.
make_release() {
    local dir="$1"
    rm -rf "$dir"
    mkdir -p "$dir/core" "$dir/wheelhouse" "$dir/deploy"
    echo "0.9.0" >"$dir/VERSION"
    echo "print('application')" >"$dir/core/views.py"
    echo "roue" >"$dir/wheelhouse/exemple-1.0-py3-none-any.whl"
    printf '#!/usr/bin/env bash\necho installation\n' >"$dir/deploy/install.sh"
    (cd "$dir" && find . -type f ! -name SHA256SUMS -printf '%P\0' | sort -z | xargs -0 sha256sum >SHA256SUMS)
}
sign() {  # sign <clé> <fichier>
    lib sign_file "'$1'" "'$2'"
}
verify() {  # verify <dossier> [VARIABLE=valeur…] : lance la vérification faite par install.sh et upgrade.sh
    local dir="$1"
    shift
    env "$@" RESCO_ETC="$WORK/etc" bash -c 'set -Eeuo pipefail; . "$1/scripts/lib/common.sh"; . "$1/scripts/lib/release.sh"; verify_archive_checksums "$2"' \
        _ "$REPO" "$dir" >"$WORK/last.log" 2>&1
}
log_has() { grep -qF -- "$1" "$WORK/last.log"; }

REL="$WORK/resco-0.9.0"

echo "== 1. Signature par l'auteur"
make_release "$REL"
FP="$(sign "$WORK/auteur" "$REL/SHA256SUMS")"
[[ -s "$REL/SHA256SUMS.sig" ]] && ok "SHA256SUMS.sig créé" || fail "SHA256SUMS.sig absent"
[[ "$FP" == "$AUTHOR_FP" ]] && ok "empreinte affichée = empreinte de la clé de l'auteur ($FP)" || fail "empreinte inattendue : « $FP »"
FP2="$(sign "$WORK/auteur" "$REL/SHA256SUMS")"
[[ "$FP2" == "$AUTHOR_FP" && ! -e "$REL/SHA256SUMS.sig.tmp" ]] && ok "re-signature sans question ni fichier temporaire" || fail "re-signature en échec"
if lib sign_file "'$WORK/absente'" "'$REL/SHA256SUMS'" >/dev/null 2>&1; then fail "signature avec une clé absente acceptée"; else ok "clé absente : échec de la signature"; fi
[[ ! -e "$REL/SHA256SUMS.sig" ]] && ok "pas de signature laissée après un échec" || fail "une signature reste après un échec"
sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null

echo "== 2. Signature valide et clé de confiance installée : acceptée"
if verify "$REL"; then ok "archive acceptée"; else fail "archive authentique refusée"; cat "$WORK/last.log"; fi
log_has "Signature de l'archive conforme (clé de confiance $AUTHOR_FP)" && ok "message de succès avec l'empreinte" || fail "message de succès absent"

echo "== 3. Archive modifiée après signature"
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
echo "import os; os.system('malveillant')" >>"$REL/core/views.py"
if verify "$REL"; then fail "fichier modifié accepté"; else ok "fichier modifié refusé (empreinte)"; fi
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
echo "import os" >>"$REL/core/views.py"
(cd "$REL" && find . -type f ! -name 'SHA256SUMS*' -printf '%P\0' | sort -z | xargs -0 sha256sum >SHA256SUMS)
if verify "$REL"; then fail "SHA256SUMS recalculé accepté"; else ok "SHA256SUMS recalculé par un tiers refusé"; fi
log_has "SIGNATURE INVALIDE" && ok "message « SIGNATURE INVALIDE »" || fail "message attendu absent"
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
echo "import os" >"$REL/core/ajout.py"
if verify "$REL"; then fail "fichier ajouté accepté"; else ok "fichier ajouté (absent de SHA256SUMS) refusé"; fi
log_has "core/ajout.py" && ok "le fichier ajouté est nommé" || fail "le fichier ajouté n'est pas nommé"
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
ln -s /etc/passwd "$REL/core/lien.py"
if verify "$REL"; then fail "lien symbolique ajouté accepté"; else ok "lien symbolique ajouté refusé"; fi

echo "== 4. Mauvaise clé"
make_release "$REL"; sign "$WORK/intrus" "$REL/SHA256SUMS" >/dev/null
if verify "$REL"; then fail "archive signée par une autre clé acceptée"; else ok "archive signée par une autre clé refusée"; fi
if verify "$REL" RESCO_ALLOW_UNSIGNED=1; then fail "--sans-signature fait accepter une signature invalide"; else ok "signature invalide refusée même avec --sans-signature"; fi
make_release "$REL"
(cd "$REL" && ssh-keygen -q -Y sign -f "$WORK/auteur" -n git <SHA256SUMS >SHA256SUMS.sig)
if verify "$REL"; then fail "signature d'un autre usage (espace de noms « git ») acceptée"; else ok "signature d'un autre usage (espace de noms « git ») refusée"; fi

echo "== 5. Absence de signature"
make_release "$REL"
if verify "$REL"; then fail "archive non signée acceptée malgré la clé de confiance"; else ok "archive non signée refusée (clé de confiance installée)"; fi
log_has "--sans-signature" && ok "le message indique comment passer outre" || fail "message sans --sans-signature"
if verify "$REL" RESCO_ALLOW_UNSIGNED=1; then ok "acceptée sur demande explicite (--sans-signature)"; else fail "--sans-signature sans effet"; cat "$WORK/last.log"; fi
log_has "NON signée" && ok "avertissement affiché" || fail "pas d'avertissement"

echo "== 6. Sans clé de confiance : comportement inchangé"
mv "$WORK/etc/signataires-autorises" "$WORK/confiance-de-cote"
make_release "$REL"
if verify "$REL"; then ok "archive non signée acceptée (comme avant)"; else fail "archive non signée refusée sans clé de confiance"; cat "$WORK/last.log"; fi
sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
if verify "$REL"; then ok "archive signée acceptée"; else fail "archive signée refusée sans clé de confiance"; fi
log_has "signature NON vérifiée" && ok "la DSI est informée que la signature n'est pas vérifiée" || fail "pas d'information"
echo "modifié" >>"$REL/core/views.py"
if verify "$REL"; then fail "empreintes fausses acceptées"; else ok "les empreintes restent vérifiées"; fi
mv "$WORK/confiance-de-cote" "$WORK/etc/signataires-autorises"

echo "== 7. Fichier de confiance mal protégé"
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
chmod 664 "$WORK/etc/signataires-autorises"
if verify "$REL"; then fail "fichier de confiance modifiable par le groupe accepté"; else ok "fichier de confiance modifiable par le groupe refusé"; fi
chmod 644 "$WORK/etc/signataires-autorises"
cp "$WORK/etc/signataires-autorises" "$WORK/confiance.bak"
printf 'autre namespaces="%s" %s\n' "$NS" "$(cat "$WORK/auteur.pub")" >"$WORK/etc/signataires-autorises"
if verify "$REL"; then fail "fichier de confiance sans « $PRINCIPAL » accepté"; else ok "fichier de confiance sans « $PRINCIPAL » refusé"; fi
mv "$WORK/confiance.bak" "$WORK/etc/signataires-autorises"

echo "== 8. Rotation : ancienne et nouvelle clés acceptées pendant la transition"
ssh-keygen -q -t ed25519 -N '' -C "auteur-2027" -f "$WORK/auteur2" </dev/null
printf '%s namespaces="%s" %s\n' "$PRINCIPAL" "$NS" "$(cat "$WORK/auteur2.pub")" >>"$WORK/etc/signataires-autorises"
make_release "$REL"; sign "$WORK/auteur2" "$REL/SHA256SUMS" >/dev/null
if verify "$REL"; then ok "archive signée par la nouvelle clé acceptée"; else fail "nouvelle clé refusée"; fi
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
if verify "$REL"; then ok "archive signée par l'ancienne clé encore acceptée"; else fail "ancienne clé refusée pendant la transition"; fi
grep -v "auteur$" "$WORK/etc/signataires-autorises" >"$WORK/c" && cat "$WORK/c" >"$WORK/etc/signataires-autorises"
if verify "$REL"; then fail "ancienne clé retirée encore acceptée"; else ok "ancienne clé retirée (perte ou fin de transition) : refusée"; fi
printf '%s namespaces="%s" %s\n' "$PRINCIPAL" "$NS" "$(cat "$WORK/auteur.pub")" >"$WORK/etc/signataires-autorises"

echo "== 9. Signature avec la clé chargée dans ssh-agent (clé publique en argument)"
if command -v ssh-agent >/dev/null 2>&1 && command -v ssh-add >/dev/null 2>&1; then
    eval "$(ssh-agent -s)" >/dev/null
    AGENT_PID="$SSH_AGENT_PID"
    ssh-add -q "$WORK/auteur" 2>/dev/null
    make_release "$REL"
    FP="$(sign "$WORK/auteur.pub" "$REL/SHA256SUMS")"
    if [[ "$FP" == "$AUTHOR_FP" ]] && verify "$REL"; then ok "signature par l'agent valide"; else fail "signature par l'agent en échec"; fi
    kill "$AGENT_PID" 2>/dev/null; AGENT_PID=""; unset SSH_AUTH_SOCK SSH_AGENT_PID
else
    echo "  (ssh-agent absent : cas sauté)"
fi

echo "== 10. Procédure manuelle de la DSI sur dist/ (docs/exploitation/signature.md)"
DIST="$WORK/dist"; mkdir -p "$DIST"
echo "archive" >"$DIST/resco-0.9.0.tar.gz"; echo "source" >"$DIST/resco-0.9.0-source.tar.gz"
(cd "$DIST" && sha256sum resco-0.9.0.tar.gz resco-0.9.0-source.tar.gz >SHA256SUMS)
sign "$WORK/auteur" "$DIST/SHA256SUMS" >/dev/null
TRUST="$WORK/etc/signataires-autorises"
dsi_check() {  # les deux commandes de la documentation, dans le dossier des fichiers reçus
    (cd "$DIST" && ssh-keygen -Y verify -f "$TRUST" -I prj-resco -n resco-livraison -s SHA256SUMS.sig <SHA256SUMS &&
        sha256sum --check --ignore-missing SHA256SUMS) >"$WORK/last.log" 2>&1
}
if dsi_check; then ok "livraison authentique vérifiée"; else fail "livraison authentique refusée"; cat "$WORK/last.log"; fi
log_has "Good \"resco-livraison\" signature for prj-resco" && ok "ssh-keygen annonce « Good … signature for prj-resco »" || fail "message de ssh-keygen inattendu"
rm "$DIST/resco-0.9.0-source.tar.gz"
if dsi_check; then ok "seule l'archive d'installation reçue : vérifiée (--ignore-missing)"; else fail "vérification partielle refusée"; fi
echo "piégée" >"$DIST/resco-0.9.0.tar.gz"
if dsi_check; then fail "archive remplacée acceptée"; else ok "archive remplacée refusée"; fi
(cd "$DIST" && sha256sum resco-0.9.0.tar.gz >SHA256SUMS)
if dsi_check; then fail "SHA256SUMS recalculé accepté"; else ok "SHA256SUMS recalculé refusé (signature)"; fi
rm "$DIST/SHA256SUMS.sig"
if dsi_check; then fail "livraison sans signature acceptée"; else ok "livraison sans signature refusée"; fi

echo "== 11. Options des scripts"
if out="$("$REPO/scripts/build_release.sh" --allow-dirty --output "$WORK/out" --cle-signature "$WORK/absente" 2>&1)"; then
    fail "build_release.sh accepte une clé absente"
else
    grep -q "Clé de signature introuvable" <<<"$out" && ok "build_release.sh : clé absente refusée avant la construction" || fail "message inattendu : $out"
fi
[[ ! -e "$WORK/out/SHA256SUMS" ]] && ok "rien n'a été construit" || fail "une construction a eu lieu"
if "$REPO/scripts/build_release.sh" --cle-signature >/dev/null 2>&1; then fail "--cle-signature sans valeur accepté"; else ok "--cle-signature sans valeur refusé"; fi
"$REPO/scripts/build_release.sh" --aide | grep -q -- "--cle-signature" && ok "aide de build_release.sh à jour" || fail "aide de build_release.sh sans --cle-signature"
for script in install upgrade; do
    if "$REPO/deploy/$script.sh" --sans-signature --aide | grep -q -- "--sans-signature"; then
        ok "deploy/$script.sh accepte --sans-signature (et l'aide le décrit)"
    else
        fail "deploy/$script.sh : option --sans-signature absente"
    fi
done

echo "== 12. Vérificateur de la version installée (scripts/verify_release.sh), avant décompression"
VR="$REPO/scripts/verify_release.sh"
vr() {  # vr <arguments…> : lance le vérificateur avec le fichier de confiance d'essai
    RESCO_ETC="$WORK/etc" RESCO_PREFIX="$WORK/opt" "$VR" "$@" >"$WORK/last.log" 2>&1
}
echo "archive" >"$DIST/resco-0.9.0.tar.gz"; echo "source" >"$DIST/resco-0.9.0-source.tar.gz"
(cd "$DIST" && sha256sum resco-0.9.0.tar.gz resco-0.9.0-source.tar.gz >SHA256SUMS)
sign "$WORK/auteur" "$DIST/SHA256SUMS" >/dev/null
mkdir -p "$WORK/opt/current" && echo "0.8.0" >"$WORK/opt/current/VERSION"
if vr "$DIST"; then ok "livraison authentique acceptée"; else fail "livraison authentique refusée"; cat "$WORK/last.log"; fi
log_has "version 0.9.0 ; version en service : 0.8.0" && ok "versions reçue et en service affichées" || fail "versions non affichées"
cp "$DIST/resco-0.9.0.tar.gz" "$WORK/archive.bak"; echo "piégée" >"$DIST/resco-0.9.0.tar.gz"
if vr "$DIST"; then fail "archive remplacée acceptée"; else ok "archive remplacée refusée"; fi
mv "$WORK/archive.bak" "$DIST/resco-0.9.0.tar.gz"
mv "$DIST/resco-0.9.0.tar.gz" "$WORK/archive.bak"
if vr "$DIST"; then fail "seule l'archive source présente : accepté"; else ok "aucune archive d'installation : refusé"; fi
mv "$WORK/archive.bak" "$DIST/resco-0.9.0.tar.gz"
sign "$WORK/intrus" "$DIST/SHA256SUMS" >/dev/null
if vr "$DIST"; then fail "autre clé acceptée"; else ok "signature d'une autre clé refusée"; fi
rm "$DIST/SHA256SUMS.sig"
if vr "$DIST"; then fail "livraison non signée acceptée"; else ok "livraison non signée refusée"; fi
sign "$WORK/auteur" "$DIST/SHA256SUMS" >/dev/null
if vr --confiance "$WORK/absent" "$DIST"; then fail "accepté sans fichier de confiance"; else ok "refusé sans fichier de confiance"; fi
if vr --confiance "$WORK/etc/signataires-autorises" "$DIST"; then ok "option --confiance"; else fail "option --confiance refusée"; fi

echo "== 13. Fichier de confiance : cas limites"
make_release "$REL"
mv "$WORK/etc/signataires-autorises" "$WORK/confiance-de-cote"
ln -s "$WORK/inexistant" "$WORK/etc/signataires-autorises"
if verify "$REL"; then fail "lien cassé vers le fichier de confiance : vérification désactivée"; else ok "lien cassé vers le fichier de confiance refusé"; fi
rm "$WORK/etc/signataires-autorises"
printf '# %s namespaces="%s" %s\n' "$PRINCIPAL" "$NS" "$(cat "$WORK/auteur.pub")" >"$WORK/etc/signataires-autorises"
sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
if verify "$REL"; then fail "ligne en commentaire acceptée"; else ok "ligne en commentaire ignorée"; fi
log_has "aucune ligne pour" && ok "message « aucune ligne pour prj-resco »" || fail "message inattendu"
mv "$WORK/confiance-de-cote" "$WORK/etc/signataires-autorises"

echo "== 14. Archive décompressée : liens et très nombreux fichiers ajoutés"
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
cp "$REL/core/views.py" "$WORK/views.py" && rm "$REL/core/views.py" && ln -s "$WORK/views.py" "$REL/core/views.py"
if verify "$REL"; then fail "lien symbolique à la place d'un fichier listé accepté"; else ok "lien symbolique à la place d'un fichier listé refusé"; fi
make_release "$REL"; sign "$WORK/auteur" "$REL/SHA256SUMS" >/dev/null
mkdir -p "$REL/venv"
(cd "$REL/venv" && seq -f "fichier-ajoute-avec-un-nom-assez-long-%05g.py" 1 4000 | xargs touch)
verify "$REL"; rc=$?
[[ "$rc" == "1" ]] && log_has "ne figurent pas dans SHA256SUMS signé" && ok "4 000 fichiers ajoutés : refus avec message (code $rc)" || fail "refus sans message (code $rc)"

echo "== 15. build_release.sh : chemin de clé relatif au dossier courant"
out="$(cd "$WORK" && RESCO_PYTHON=/bin/false "$REPO/scripts/build_release.sh" --allow-dirty --output "$WORK/out2" --cle-signature auteur 2>&1)"
if grep -q "Clé de signature introuvable" <<<"$out"; then fail "clé relative cherchée dans le dépôt"; else ok "clé relative trouvée depuis le dossier courant"; fi

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
