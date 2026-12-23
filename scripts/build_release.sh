#!/usr/bin/env bash
# =============================================================================
# Rendevo — construction de l'archive de livraison.
#
# À lancer sur un poste ou en intégration continue AYANT ACCÈS À INTERNET (le serveur de
# production, lui, n'en a pas besoin). Produit dans dist/ :
#
#   resco-<version>.tar.gz          archive à INSTALLER : code, documentation, scripts de
#                                   déploiement, et wheelhouse/ (les bibliothèques Python
#                                   téléchargées en roues binaires pour Debian 13, Python 3.13,
#                                   x86-64). Sans tests ni outils de développement.
#   resco-<version>-source.tar.gz   code source COMPLET (tests inclus), sans wheelhouse : c'est la
#                                   « remise du code source à chaque version » de la convention.
#   SHA256SUMS                      empreintes des deux archives (à transmettre avec elles).
#   SHA256SUMS.sig                  signature de SHA256SUMS par l'auteur, si une clé de signature est
#                                   fournie (voir « Signature » ci-dessous et docs/exploitation/signature.md).
#   kit-RESCO-<version>.zip      LE KIT remis à la DSI, TOUT AU MÊME ENDROIT : un seul fichier pour mettre à jour,
#                                   tout réinstaller ou installer un serveur neuf. Il contient un dossier
#                                   kit-RESCO-<version>/ (copié dans /root du serveur, puis « python3 -m zipfile -e
#                                   kit-RESCO-<version>.zip /root » : tout arrive dans /root/kit-RESCO-<version>,
#                                   rien ailleurs), rangé en deux parties :
#                                     LISEZMOI.txt     par où commencer ;
#                                     serveur/         ce qui sert sur le serveur : l'archive d'installation, les deux
#                                                      scripts de mise à jour, l'un pour l'application
#                                                      seule (Rendevo-mise-a-jour-application-<version>.sh), l'autre
#                                                      pour le système seul (Rendevo-mise-a-jour-systeme-<version>.sh),
#                                                      faits depuis scripts/mise_a_jour_automatique.sh (ils contiennent
#                                                      l'empreinte de l'archive d'installation), le fichier de réponses à remplir
#                                                      (reponses-modele.conf, produit par deploy/assistant.sh --modele),
#                                                      la liste des domaines d'e-mails temporaires
#                                                      (domaines-email-temporaires.txt), la fiche des valeurs propres à
#                                                      Montluçon (rendevo-fiche-infos.sh) et SHA256SUMS (empreintes de
#                                                      tous ces fichiers ; SHA256SUMS.sig si signé) ;
#                                     documentation/   ce qui se lit : la procédure d'exploitation en Word, modifiable
#                                                      (PRJ-RESCO-Procedure-Exploitation-v1.0.docx, voir plus bas), les
#                                                      guides en texte (PROCEDURE-INSTALLATION.md,
#                                                      GUIDE-INSTALLATION-SIMPLE.md, GUIDE-MISE-A-JOUR-SIMPLE.md,
#                                                      GUIDE-TOUT-EFFACER-ET-REINSTALLER.md, GUIDE-ADMINISTRATEUR.md), et
#                                                      le dossier de projet en Word (docs/projet/PRJ-RESCO_*_v1.2.docx :
#                                                      conception fonctionnelle, DAT, guide développeur, guide
#                                                      utilisateur, RGPD, sauvegarde et restauration),
#                                                      inventaire-logiciel-CycloneDX.json (les bibliothèques de
#                                                      l'archive, avec cyclonedx-bom de requirements-dev.txt) et
#                                                      code-source/ (le code source complet, à conserver).
#
# La version vient du fichier VERSION à la racine du dépôt.
#
# Pièces juridiques : les deux archives contiennent LICENSE (licence d'utilisation gratuite),
# THIRD-PARTY-NOTICES.md (licences des composants tiers) et docs/juridique/ (convention avec la collectivité).
# Ces fichiers viennent de « git ls-files » : ils doivent donc être validés dans git (le script refuse de
# construire si ce n'est pas le cas) ; la construction échoue s'ils manquent dans l'une des deux archives.
#
# Utilisation :
#     scripts/build_release.sh                 construction normale (dépôt git propre exigé)
#     scripts/build_release.sh --allow-dirty   inclut aussi les fichiers non validés (essais)
#     scripts/build_release.sh --output /dossier
#     scripts/build_release.sh --cle-signature ~/.ssh/resco-livraison    construction signée
#     scripts/build_release.sh --sans-audit    construit même si pip-audit signale des failles (en connaissance de
#                                              cause : à noter dans le CHANGELOG)
#     scripts/build_release.sh --sans-dossier
#                                              kit SANS le dossier d'exploitation en Word (intégration continue, poste
#                                              sans les outils ci-dessous) : à ne jamais remettre à la DSI
#
# Procédure d'exploitation : docs/exploitation/PRJ-RESCO-Procedure-Exploitation-v1.0.docx, le document Word validé
# par la DSI (modèle de la procédure d'Activités Seniors), mis tel quel dans le kit (--sans-dossier : kit sans elle).
# Le dossier détaillé (docs/exploitation/dossier-exploitation.md, scripts/fabriquer_dossier_word.sh) reste dans le dépôt.
#
# Failles connues : les bibliothèques livrées sont passées à pip-audit (requirements-dev.txt ; il faut Internet). Une
# faille connue arrête la construction ; pip-audit absent : simple avertissement (lancez-le alors à la main :
# pip-audit -r requirements.txt --require-hashes --disable-pip).
#
# Vérification du kit : il se vérifie tout seul sur le serveur, rien n'est à remettre à part. Une fois décompressé,
# « sha256sum -c SHA256SUMS » lancé dans serveur/ répond OK pour chaque fichier (procédure d'exploitation, étapes A4,
# B4, C4), et chacun des deux scripts de mise à jour vérifie l'archive avec l'empreinte écrite en lui. Cela repère un kit incomplet ou abîmé pendant une
# copie ; la preuve que le kit vient de l'auteur, c'est la signature (ci-dessous). L'empreinte du kit entier est
# affichée à la fin, pour mémoire.
#
# Signature (facultative) : avec --cle-signature FICHIER (ou la variable RESCO_SIGNING_KEY), SHA256SUMS
# est signé avec « ssh-keygen -Y sign » : celui de dist/ (dist/SHA256SUMS.sig, vérifié par la DSI avant
# de décompresser) et celui de l'intérieur de l'archive d'installation (SHA256SUMS.sig à sa racine,
# vérifié par deploy/install.sh et deploy/upgrade.sh). FICHIER est la clé privée, ou sa clé publique
# (.pub) si la clé privée est chargée dans ssh-agent (la phrase de passe n'est alors demandée qu'une
# fois). Sans clé, la construction se fait comme avant, sans signature, et le signale.
#
# Variables facultatives : RESCO_PYTHON (interpréteur utilisé pour pip, par défaut .venv/bin/python
# s'il existe, sinon python3), SOURCE_DATE_EPOCH (date figée dans l'archive, pour qu'une même
# version reconstruite donne exactement le même fichier).
#
# Les roues sont téléchargées avec --only-binary=:all: : rien n'est compilé, ni ici, ni sur le
# serveur. Les empreintes de requirements.txt sont vérifiées au téléchargement. Le wheelhouse doit
# contenir exactement une roue par paquet épinglé, et chaque paquet doit figurer dans l'inventaire
# des composants tiers (tableau du §3 de THIRD-PARTY-NOTICES.md) : une bibliothèque ajoutée sans y
# être inscrite (licence à vérifier) bloque la construction.
# =============================================================================
# Exigences couvertes (référence interne, non affichée par --aide) : ENF-02 (pièces juridiques), ENF-08.
set -Eeuo pipefail
umask 022

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$REPO_DIR/scripts/lib/common.sh"
cd "$REPO_DIR"

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

ALLOW_DIRTY=0
SKIP_AUDIT=0
OUTPUT_DIR="$REPO_DIR/dist"
SIGNING_KEY="${RESCO_SIGNING_KEY:-}"
DOSSIER_WORD=1
# Procédure d'exploitation validée par la DSI (Word, modifiable), remise telle quelle dans documentation/ du kit.
PROCEDURE_WORD="docs/exploitation/PRJ-RESCO-Procedure-Exploitation-v1.0.docx"
# Dossier de projet (Word, charte DSI), remis tel quel dans documentation/ du kit, dans cet ordre.
DOSSIER_PROJET=(
    docs/projet/PRJ-RESCO_Dossier_Conception_Fonctionnelle_v1.2.docx
    docs/projet/PRJ-RESCO_Dossier_Architecture_Technique_DAT_v1.2.docx
    docs/projet/PRJ-RESCO_Guide_Developpeur_v1.2.docx
    docs/projet/PRJ-RESCO_Guide_Utilisateur_v1.2.docx
    docs/projet/PRJ-RESCO_Dossier_RGPD_DPD_v1.2.docx
    docs/projet/PRJ-RESCO_Fiche_Sauvegarde_Restauration_v1.2.docx
)
while [[ $# -gt 0 ]]; do
    case "$1" in
        --allow-dirty)
            ALLOW_DIRTY=1
            shift
            ;;
        --sans-audit)
            SKIP_AUDIT=1
            shift
            ;;
        --output)
            OUTPUT_DIR="${2:-}"
            shift 2
            ;;
        --cle-signature)
            [[ -n "${2:-}" ]] || die "L'option --cle-signature attend le chemin de la clé."
            SIGNING_KEY="$2"
            shift 2
            ;;
        --sans-dossier | --sans-dossier-pdf)
            DOSSIER_WORD=0
            shift
            ;;
        --procedure-pdf)
            die "L'option --procedure-pdf n'existe plus : la procédure d'exploitation en Word est mise dans le kit toute seule."
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) die "Option inconnue : $1 (voir --aide)." ;;
    esac
done

require_command git tar gzip sha256sum python3 find sort
[[ -f VERSION ]] || die "Fichier VERSION introuvable à la racine du dépôt."
VERSION="$(tr -d '[:space:]' <VERSION)"
validate_version "$VERSION"
# Chemin relatif : relatif au dossier d'où le script a été lancé (« cd "$REPO_DIR" » plus haut l'a changé).
if [[ -n "$SIGNING_KEY" && "$SIGNING_KEY" != /* ]]; then SIGNING_KEY="$OLDPWD/$SIGNING_KEY"; fi
# shellcheck source=scripts/lib/signature.sh
. "$REPO_DIR/scripts/lib/signature.sh"
if [[ -n "$SIGNING_KEY" ]]; then
    check_signing_key "$SIGNING_KEY"
else
    log_warn "Aucune clé de signature (--cle-signature ou RESCO_SIGNING_KEY) : les archives ne seront pas signées."
fi
if [[ "$DOSSIER_WORD" == "1" ]]; then
    # Vérifiée dès le début : la procédure validée par la DSI, au numéro de ce kit.
    [[ -f "$REPO_DIR/$PROCEDURE_WORD" ]] || die "Procédure d'exploitation absente : $PROCEDURE_WORD."
    python3 -I - "$REPO_DIR/$PROCEDURE_WORD" "kit-RESCO-$VERSION.zip" <<'PYEOF' ||
import sys, zipfile
texte = zipfile.ZipFile(sys.argv[1]).read("word/document.xml").decode("utf-8")
sys.exit(0 if sys.argv[2] in texte else 1)
PYEOF
        die "La procédure $PROCEDURE_WORD ne cite pas kit-RESCO-$VERSION.zip : mettez-la au numéro de ce kit."
else
    log_warn "--sans-dossier : le kit n'aura PAS la procédure d'exploitation en Word. Ne le remettez pas à la DSI."
fi
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "Ce n'est pas un dépôt git : impossible de lister les fichiers."

if [[ -x "$REPO_DIR/.venv/bin/python" ]]; then DEFAULT_PYTHON="$REPO_DIR/.venv/bin/python"; else DEFAULT_PYTHON="python3"; fi
PYTHON="${RESCO_PYTHON:-$DEFAULT_PYTHON}"

COMMIT="$(git rev-parse HEAD 2>/dev/null || echo inconnu)"
if [[ -n "$(git status --porcelain --untracked-files=normal)" ]]; then
    DIRTY=1
else
    DIRTY=0
fi
if [[ "$DIRTY" == "1" && "$ALLOW_DIRTY" != "1" ]]; then
    git status --short >&2
    die "Des modifications ne sont pas validées dans git. Validez-les (git commit) ou utilisez --allow-dirty pour un essai."
fi
if [[ -z "${SOURCE_DATE_EPOCH:-}" ]]; then
    if [[ "$DIRTY" == "0" ]]; then SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"; else SOURCE_DATE_EPOCH="$(date +%s)"; fi
fi
export SOURCE_DATE_EPOCH

WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
NAME="resco-$VERSION"
STAGE="$WORK/$NAME"
mkdir -p "$STAGE" "$OUTPUT_DIR"

# --- 1. Liste des fichiers du dépôt -----------------------------------------------------
step "Liste des fichiers (version $VERSION, commit ${COMMIT:0:12}$([[ "$DIRTY" == "1" ]] && echo ', ÉTAT NON VALIDÉ'))"
ALL_LIST="$WORK/tous.lst"
RUNTIME_LIST="$WORK/execution.lst"
# git ls-files : seulement les fichiers suivis (jamais .venv, var/, secrets oubliés…).
# Avec --allow-dirty, on ajoute les nouveaux fichiers non encore suivis (mais pas ceux ignorés).
if [[ "$ALLOW_DIRTY" == "1" ]]; then
    git ls-files -z --cached --others --exclude-standard
else
    git ls-files -z
fi | while IFS= read -r -d '' path; do
    # Un fichier suivi mais supprimé dans le répertoire de travail est ignoré.
    if [[ -f "$path" ]]; then printf '%s\0' "$path"; fi
done >"$ALL_LIST"

# Exclus de l'archive d'installation : tests, outils de développement, intégration continue,
# banc OpenLDAP de test (scripts/banc-ldap/ : faux annuaire et comptes d'essai, jamais en production),
# faux fournisseur OpenID Connect des tests (e2e/faux_fournisseur_oidc.py : il importe accounts/tests/, exclu ;
# il reste dans l'archive source), lanceur de la cible du scan ZAP (scripts/zap/demarrer_cible.sh : il crée des
# données de démonstration ; scan.sh et regles.conf restent livrés, pour un scan de la recette), ancienne maquette,
# source du dossier d'exploitation et ses outils de mise en page (le document Word fabriqué est dans le kit ; la source reste
# dans l'archive source), dossier de projet en Word (docs/projet/, remis dans documentation/ du kit), éventuels résultats
# de construction.
EXCLUDE='(^|/)tests/|^scripts/dossier/|^scripts/fabriquer_dossier_word\.sh$|^docs/exploitation/dossier-exploitation\.md$|^docs/exploitation/PRJ-.*\.docx$|^docs/projet/|^\.github/|^\.gitignore$|^\.gitattributes$|^requirements-dev\.(txt|in)$|^pyproject\.toml$|^scripts/banc-ldap/|^e2e/faux_fournisseur_oidc\.py$|^scripts/zap/demarrer_cible\.sh$|^docs/maquette/|^dist/|^var/'
while IFS= read -r -d '' path; do
    if [[ ! "$path" =~ $EXCLUDE ]]; then printf '%s\0' "$path"; fi
done <"$ALL_LIST" >"$RUNTIME_LIST"
log_info "$(tr -cd '\0' <"$RUNTIME_LIST" | wc -c) fichiers dans l'archive d'installation, $(tr -cd '\0' <"$ALL_LIST" | wc -c) dans l'archive source."

tar -C "$REPO_DIR" --null -T "$RUNTIME_LIST" -cf - | tar -C "$STAGE" -xf -
# Garde-fou : aucun fichier Python livré ne doit importer un module de tests (exclus ci-dessus) ; un tel fichier est
# un outil de test, inutilisable et sans rapport avec la production (cas du faux fournisseur OpenID Connect).
if grep -rlE --include='*.py' '^[[:space:]]*(from|import)[[:space:]]+[A-Za-z_.]*\.tests([.[:space:]]|$)' "$STAGE" >&2; then
    die "Un fichier de l'archive d'installation importe un module de tests (voir ci-dessus) : ajoutez-le à EXCLUDE."
fi
for required in deploy/assistant.sh deploy/regler-ouverture.sh deploy/regler-annuaire.sh deploy/regler-systeme.sh \
    deploy/install.sh deploy/upgrade.sh deploy/rollback.sh scripts/backup.sh scripts/restore.sh \
    manage.py requirements.txt VERSION \
    LICENSE THIRD-PARTY-NOTICES.md docs/juridique/README.md docs/juridique/convention-mise-a-disposition.md; do
    [[ -e "$STAGE/$required" ]] || die "Fichier indispensable absent de l'archive : $required (les pièces juridiques LICENSE, THIRD-PARTY-NOTICES.md et docs/juridique/ doivent être validées dans git)"
done
chmod 755 "$STAGE"/deploy/*.sh "$STAGE"/scripts/*.sh

# --- 2. Wheelhouse : les bibliothèques Python, téléchargées en roues binaires ---------------
step "Téléchargement du wheelhouse (Debian 13, Python 3.13, x86-64)"
WHEELHOUSE="$STAGE/wheelhouse"
mkdir -p "$WHEELHOUSE"
# --require-hashes : pip refuse tout fichier dont l'empreinte n'est pas dans requirements.txt.
# --only-binary=:all: : aucune archive source, donc aucune compilation.
# Les marqueurs « platform » couvrent la glibc de Debian 13 (2.41) et celles, plus anciennes, que
# les roues « manylinux » déclarent exiger.
"$PYTHON" -m pip download \
    --disable-pip-version-check --quiet \
    --require-hashes --only-binary=:all: \
    --python-version 3.13 --implementation cp --abi cp313 --abi abi3 --abi none \
    --platform manylinux_2_28_x86_64 --platform manylinux_2_26_x86_64 --platform manylinux_2_17_x86_64 \
    --platform manylinux2014_x86_64 --platform manylinux_2_5_x86_64 --platform manylinux1_x86_64 \
    -r requirements.txt -d "$WHEELHOUSE"

step "Contrôle du wheelhouse : aucune source, bonne plateforme, une roue par paquet épinglé, tout est inventorié"
# L'inventaire lu est celui qui part dans l'archive ($STAGE), pas une copie de travail.
"$PYTHON" -I - "$WHEELHOUSE" requirements.txt "$STAGE/THIRD-PARTY-NOTICES.md" <<'PYEOF'
import os
import re
import sys

wheelhouse, requirements, notices = sys.argv[1], sys.argv[2], sys.argv[3]
pattern = re.compile(
    r"^(?P<name>[^-]+)-(?P<version>[^-]+)(?:-(?P<build>\d[^-]*))?-(?P<py>[^-]+)-(?P<abi>[^-]+)-(?P<plat>[^-]+)\.whl$"
)


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


problems = []
found = {}
for filename in sorted(os.listdir(wheelhouse)):
    match = pattern.match(filename)
    if not match:
        problems.append(f"{filename} : ce n'est pas une roue binaire (source ou fichier inattendu)")
        continue
    tags = match.groupdict()
    py_tags = tags["py"].split(".")
    abi_tags = tags["abi"].split(".")
    ok_python = any(
        t in {"py3", "py313", "cp313"} or (t.startswith("cp3") and "abi3" in abi_tags and int(t[3:]) <= 313)
        for t in py_tags
    )
    if not ok_python:
        problems.append(f"{filename} : version de Python incompatible avec 3.13")
    ok_platform = False
    for plat in tags["plat"].split("."):
        if plat == "any":
            ok_platform = True
        elif plat.endswith("_x86_64") and plat.startswith(("manylinux", "linux")):
            glibc = re.match(r"manylinux_2_(\d+)_x86_64$", plat)
            if plat.startswith("manylinux") and (not glibc or int(glibc.group(1)) <= 41):
                ok_platform = True
    if not ok_platform:
        problems.append(f"{filename} : plateforme incompatible avec Debian 13 x86-64")
    found.setdefault(normalize(tags["name"]), []).append((tags["version"], filename))

pins = {}
for line in open(requirements, encoding="utf-8"):
    match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", line)
    if match:
        pins[normalize(match.group(1))] = match.group(2)

for name, version in pins.items():
    versions = found.get(name, [])
    if not any(v == version for v, _ in versions):
        problems.append(f"{name}=={version} : aucune roue dans le wheelhouse")
for name, versions in found.items():
    if name not in pins:
        problems.append(f"{name} : roue inattendue (absente de requirements.txt)")
    elif len(versions) > 1:
        # Deux roues pour un même paquet (deux versions ou deux plateformes) : on ne saurait pas
        # laquelle pip installerait sur le serveur. Il en faut exactement une.
        files = ", ".join(filename for _, filename in versions)
        problems.append(f"{name} : {len(versions)} roues au lieu d'une ({files})")

# Inventaire des composants tiers : tableau « | Paquet | Version | ... » du §3 de THIRD-PARTY-NOTICES.md.
# Toute roue livrée doit y figurer (licence vérifiée avant la remise d'une version, article 14.4 de
# LICENSE), et tout paquet inventorié doit être livré. Une version différente n'est qu'un avertissement :
# une mise à jour de sécurité ne doit pas être bloquée par la documentation, qui est à rattraper.
inventory = {}
in_section = False
for line in open(notices, encoding="utf-8"):
    if line.startswith("## "):
        in_section = line.startswith("## 3.")
    elif in_section and line.startswith("|"):
        # Ligne du tableau : 1re colonne le paquet, 2e sa version (l'en-tête et la ligne « |---| » sont
        # écartés parce que leur 2e colonne ne commence pas par un chiffre).
        cells = [cell.strip().strip("`*").strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.match(r"^\d", cells[1]):
            inventory[normalize(cells[0])] = cells[1]
if not inventory:
    problems.append(f"{notices} : tableau des bibliothèques Python (§3) introuvable")
else:
    for name in found:
        if name not in inventory:
            problems.append(
                f"{name} : absent de l'inventaire THIRD-PARTY-NOTICES.md (§3) : vérifiez sa licence et inscrivez-le"
            )
    for name in inventory:
        if name not in found:
            problems.append(
                f"{name} : inventorié dans THIRD-PARTY-NOTICES.md (§3) mais absent du wheelhouse : retirez-le"
            )
    for name, version in pins.items():
        if name in inventory and inventory[name] != version:
            print(
                f"AVERTISSEMENT : {name} est épinglé en {version} mais inventorié en {inventory[name]} : "
                "mettez à jour THIRD-PARTY-NOTICES.md (§3).",
                file=sys.stderr,
            )

if problems:
    print("\n".join("ERREUR : " + p for p in problems), file=sys.stderr)
    sys.exit(1)
print(
    f"{sum(len(v) for v in found.values())} roues binaires, {len(pins)} paquets épinglés, "
    f"{len(inventory)} inventoriés dans THIRD-PARTY-NOTICES.md : conforme."
)
PYEOF

# --- 2 bis. Failles connues des bibliothèques livrées (pip-audit) -------------------------------------
step "Failles connues des bibliothèques livrées (pip-audit)"
if [[ "$SKIP_AUDIT" == "1" ]]; then
    log_warn "Contrôle des failles connues SAUTÉ à votre demande (--sans-audit) : notez-le dans le CHANGELOG de la version."
elif ! "$PYTHON" -c 'import pip_audit' >/dev/null 2>&1; then
    log_warn "pip-audit est introuvable (outils de développement : pip install -r requirements-dev.txt) : failles connues NON vérifiées. Lancez à la main : pip-audit -r requirements.txt --require-hashes --disable-pip"
elif ! "$PYTHON" -m pip_audit -r requirements.txt --require-hashes --disable-pip; then
    die "pip-audit signale des failles connues dans les bibliothèques livrées (liste ci-dessus), ou n'a pas pu interroger la base des avis (Internet ?). Montez la version corrigée (requirements.in, puis pip-compile, voir l'en-tête de requirements.txt), ou, en connaissance de cause, relancez avec --sans-audit."
fi

# --- 3. Essai d'installation hors ligne, comme sur le serveur -----------------------------------
step "Essai d'installation sans Internet (pip install --no-index)"
if "$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)'; then
    "$PYTHON" -m venv "$WORK/essai-venv"
    "$WORK/essai-venv/bin/pip" install --disable-pip-version-check --quiet --no-index \
        --find-links "$WHEELHOUSE" --require-hashes -r requirements.txt
    # ldap3 (et pyasn1) servent à la connexion facultative par l'annuaire : l'application ne les charge
    # que si RESCO_LDAP_URI est renseignée, mais on vérifie ici qu'ils s'importent. Ne pas ajouter
    # « -W error » : ldap3 2.9.1 provoque à l'import un avertissement d'obsolescence de pyasn1, sans gravité.
    "$WORK/essai-venv/bin/python" -I -c \
        'import django, psycopg, argon2, gunicorn, segno, ldap3, pyasn1, markdown_it, mdurl; print("Django", django.get_version(), "- psycopg", psycopg.__version__, "- ldap3", ldap3.__version__)'
else
    log_warn "L'interpréteur $PYTHON n'est pas en version 3.13 : essai d'installation sauté (il aura lieu à l'installation)."
fi

# --- 4. Fichiers d'identification et empreintes internes ----------------------------------------------
step "Empreintes et informations de construction"
{
    echo "version=$VERSION"
    echo "commit=$COMMIT"
    echo "depot=$([[ "$DIRTY" == "1" ]] && echo 'modifie (essai, non validé)' || echo 'propre')"
    echo "construit_le=$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y-%m-%dT%H:%M:%SZ)"
    echo "cible=Debian 13 (trixie), Python 3.13, x86-64"
} >"$STAGE/BUILD-INFO"
# shellcheck disable=SC2094  # SHA256SUMS est exclu de la liste (! -name) : pas de lecture du fichier écrit
(cd "$STAGE" && find . -type f ! -name SHA256SUMS -printf '%P\0' | sort -z | xargs -0 sha256sum >SHA256SUMS)
log_info "$(wc -l <"$STAGE/SHA256SUMS") fichiers listés dans SHA256SUMS."
if [[ -n "$SIGNING_KEY" ]]; then
    # Signature de l'intérieur de l'archive : SHA256SUMS.sig n'est pas listé dans SHA256SUMS.
    # (Affectation séparée : avec « set -e », un échec de signature arrête bien la construction.)
    SIGNING_FINGERPRINT="$(sign_file "$SIGNING_KEY" "$STAGE/SHA256SUMS")"
    log_info "Archive d'installation signée (clé $SIGNING_FINGERPRINT)."
fi

# --- 5. Archives -----------------------------------------------------------------------------------------
pack() {
    # pack <dossier_parent> <nom_du_dossier> <fichier_sortie> : archive reproductible
    # (ordre trié, propriétaires neutres, date figée, gzip sans horodatage).
    tar -C "$1" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" -cf - "$2" |
        gzip -n -9 >"$3"
}

step "Création des archives dans $OUTPUT_DIR"
pack "$WORK" "$NAME" "$OUTPUT_DIR/$NAME.tar.gz"

SRC_NAME="$NAME-source"
mkdir -p "$WORK/$SRC_NAME"
tar -C "$REPO_DIR" --null -T "$ALL_LIST" -cf - | tar -C "$WORK/$SRC_NAME" -xf -
pack "$WORK" "$SRC_NAME" "$OUTPUT_DIR/$SRC_NAME.tar.gz"

(cd "$OUTPUT_DIR" && sha256sum "$NAME.tar.gz" "$SRC_NAME.tar.gz" >SHA256SUMS)
# Une signature laissée par une construction précédente ne correspondrait plus : on la retire toujours.
rm -f -- "$OUTPUT_DIR/SHA256SUMS.sig"
if [[ -n "$SIGNING_KEY" ]]; then
    SIGNING_FINGERPRINT="$(sign_file "$SIGNING_KEY" "$OUTPUT_DIR/SHA256SUMS")"
fi

# make_zip <dossier> <fichier .zip> : fichiers du dossier (et de ses sous-dossiers) rangés dans un dossier de même nom
# que le .zip (sans .zip), dates figées comme les archives (une même version donne le même kit). « python3 -m zipfile
# -e kit.zip /root » donne donc un seul dossier /root/<nom du kit>, rien d'autre. Module zipfile de Python : aucun
# outil de plus.
make_zip() {
    rm -f -- "$2"
    python3 -I - "$1" "$2" "$SOURCE_DATE_EPOCH" <<'PYEOF'
import os
import sys
import time
import zipfile

source, destination, epoch = sys.argv[1], sys.argv[2], int(sys.argv[3])
stamp = time.gmtime(max(epoch, 315532800))[:6]  # le format zip ne connaît pas les dates d'avant 1980
folder = os.path.basename(destination)[: -len(".zip")] + "/"
temporary = destination + ".en-cours"


def add_folder(kit, name):
    info = zipfile.ZipInfo(name, date_time=stamp)
    info.external_attr = (0o40755 << 16) | 0x10
    kit.writestr(info, b"")


with zipfile.ZipFile(temporary, "w") as kit:
    add_folder(kit, folder)
    for root, dirs, files in os.walk(source):
        dirs.sort()
        relative = os.path.relpath(root, source)
        prefix = folder if relative == "." else folder + relative.replace(os.sep, "/") + "/"
        for name in dirs:
            add_folder(kit, prefix + name + "/")
        for name in sorted(files):
            info = zipfile.ZipInfo(prefix + name, date_time=stamp)
            # Les archives .tar.gz sont déjà compressées : rangées telles quelles.
            info.compress_type = zipfile.ZIP_STORED if name.endswith(".gz") else zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            with open(os.path.join(root, name), "rb") as handle:
                kit.writestr(info, handle.read())
os.replace(temporary, destination)
PYEOF
}

# --- 5 bis. Scripts de mise à jour sans question : l'application seule, le système seul ------------------------------
# Faits pour cette version seulement : ils contiennent l'empreinte de l'archive d'installation et la vérifient tout
# seuls. Deux scripts séparés, pour ne jamais devoir mettre à jour Debian en même temps que Rendevo (ni l'inverse).
# Rangés DANS le kit (ci-dessous).
APP_SCRIPT="Rendevo-mise-a-jour-application-$VERSION.sh"
SYS_SCRIPT="Rendevo-mise-a-jour-systeme-$VERSION.sh"
ARCHIVE_SHA256="$(sha256sum "$OUTPUT_DIR/$NAME.tar.gz" | cut -c1-64)"
for partie in application systeme; do
    if [[ "$partie" == "application" ]]; then script="$APP_SCRIPT"; else script="$SYS_SCRIPT"; fi
    step "Script de mise à jour sans question ($partie) : $script"
    # La version ne contient que des chiffres, lettres et « . _ + - » (validate_version) : rien à protéger pour sed.
    sed -e "s/@VERSION@/$VERSION/g" -e "s/@EMPREINTE@/$ARCHIVE_SHA256/g" -e "s/@PARTIE@/$partie/g" \
        "$STAGE/scripts/mise_a_jour_automatique.sh" >"$WORK/$script"
    if grep -qE '@(VERSION|EMPREINTE|PARTIE)@' "$WORK/$script" || ! grep -qxF "EMPREINTE=\"$ARCHIVE_SHA256\"" "$WORK/$script" ||
        ! grep -qxF "VERSION=\"$VERSION\"" "$WORK/$script" || ! grep -qxF "PARTIE=\"$partie\"" "$WORK/$script" ||
        ! bash -n "$WORK/$script"; then
        die "Script de mise à jour sans question mal formé (scripts/mise_a_jour_automatique.sh, partie $partie)."
    fi
done

# --- 5 ter. Le kit (.zip) remis à la DSI : tout au même endroit, en deux parties ---------------------------------------
# Un seul fichier pour tout (mise à jour, réinstallation, serveur neuf), copié dans /root du serveur et décompressé
# dans /root/kit-RESCO-<version> : rien n'est rangé ailleurs. Deux parties bien séparées : serveur/ (ce qui sert sur
# le serveur) et documentation/ (ce qui se lit). Ce que décrivent le dossier d'exploitation et les guides
# (installation pas à pas, §4 ; guide d'installation simple, partie 3 ; guide de mise à jour simple).
KIT="kit-RESCO-$VERSION.zip"
step "Kit : $OUTPUT_DIR/$KIT"
KIT_DIR="$WORK/kit"
KIT_SERVEUR="$KIT_DIR/serveur"
KIT_DOC="$KIT_DIR/documentation"
mkdir -p "$KIT_SERVEUR" "$KIT_DOC/code-source"
# Partie « serveur » : tout ce qui sert sur le serveur, vérifié par un SHA256SUMS qui lui est propre.
cp "$OUTPUT_DIR/$NAME.tar.gz" "$KIT_SERVEUR/"
install -m 0755 "$WORK/$APP_SCRIPT" "$KIT_SERVEUR/$APP_SCRIPT"
install -m 0755 "$WORK/$SYS_SCRIPT" "$KIT_SERVEUR/$SYS_SCRIPT"
bash "$STAGE/deploy/assistant.sh" --modele >"$KIT_SERVEUR/reponses-modele.conf"
grep -q '^DOMAINE=' "$KIT_SERVEUR/reponses-modele.conf" ||
    die "Modèle du fichier de réponses vide ou incomplet (deploy/assistant.sh --modele)."
cp "$STAGE/docs/exploitation/domaines-email-temporaires.txt" "$KIT_SERVEUR/"
# Fiche des valeurs propres à Montluçon (lecture seule, sans secret) : prise dans le dépôt, à côté de l'archive.
install -m 0755 "$REPO_DIR/scripts/rendevo-fiche-infos.sh" "$KIT_SERVEUR/rendevo-fiche-infos.sh"
(cd "$KIT_SERVEUR" &&
    sha256sum "$NAME.tar.gz" "$APP_SCRIPT" "$SYS_SCRIPT" rendevo-fiche-infos.sh reponses-modele.conf domaines-email-temporaires.txt \
        >SHA256SUMS)
if [[ -n "$SIGNING_KEY" ]]; then sign_file "$SIGNING_KEY" "$KIT_SERVEUR/SHA256SUMS" >/dev/null; fi
# Partie « documentation » : ce qui se lit, et le code source complet à conserver.
cp "$OUTPUT_DIR/$SRC_NAME.tar.gz" "$KIT_DOC/code-source/"
cp "$STAGE/docs/exploitation/installation-pas-a-pas.md" "$KIT_DOC/PROCEDURE-INSTALLATION.md"
cp "$STAGE/docs/exploitation/guide-installation-simple.md" "$KIT_DOC/GUIDE-INSTALLATION-SIMPLE.md"
cp "$STAGE/docs/exploitation/guide-mise-a-jour-simple.md" "$KIT_DOC/GUIDE-MISE-A-JOUR-SIMPLE.md"
cp "$STAGE/docs/exploitation/repartir-de-zero.md" "$KIT_DOC/GUIDE-TOUT-EFFACER-ET-REINSTALLER.md"
cp "$STAGE/docs/utilisateur/guide-administrateur.md" "$KIT_DOC/GUIDE-ADMINISTRATEUR.md"
DOSSIER=""
DOSSIER_FICHIER="(procédure d'exploitation en Word : absent de ce kit d'essai)"
if [[ "$DOSSIER_WORD" == "1" ]]; then
    DOSSIER="$REPO_DIR/$PROCEDURE_WORD"
    cp "$DOSSIER" "$KIT_DOC/"
    DOSSIER_FICHIER="$(basename "$DOSSIER")"
fi
for doc in "${DOSSIER_PROJET[@]}"; do
    [[ -f "$REPO_DIR/$doc" ]] || die "Document du dossier de projet absent : $doc."
    cp "$REPO_DIR/$doc" "$KIT_DOC/"
done
# Inventaire des bibliothèques (CycloneDX, JSON) : exactement celles de requirements.txt, donc des roues de l'archive
# d'installation, avec leurs empreintes. Reproductible (ni date du jour, ni numéro tiré au hasard).
INVENTAIRE="$KIT_DOC/inventaire-logiciel-CycloneDX.json"
"$PYTHON" -m cyclonedx_py requirements --output-reproducible --mc-type application --of JSON \
    -o "$WORK/inventaire.json" "$STAGE/requirements.txt" ||
    die "Inventaire des bibliothèques impossible (cyclonedx-bom absent ? .venv/bin/pip install --require-hashes -r requirements-dev.txt)."
"$PYTHON" -I - "$WORK/inventaire.json" "$INVENTAIRE" "$VERSION" <<'PYEOF'
import json
import sys

source, destination, version = sys.argv[1:4]
with open(source, encoding="utf-8") as fichier:
    bom = json.load(fichier)
# L'application elle-même, sujet de l'inventaire.
bom.setdefault("metadata", {})["component"] = {
    "type": "application", "bom-ref": f"rendevo@{version}", "name": "Rendevo", "version": version,
}
if not bom.get("components"):
    sys.exit("Inventaire CycloneDX vide.")
with open(destination, "w", encoding="utf-8") as fichier:
    json.dump(bom, fichier, ensure_ascii=False, indent=2, sort_keys=True)
    fichier.write("\n")
PYEOF
cat >"$KIT_DIR/LISEZMOI.txt" <<EOF
Rendevo $VERSION : le kit complet
=================================

Tout est dans ce kit : mise à jour, réinstallation complète, serveur neuf, réglage d'une partie. Sur le serveur, il
se copie dans /root et se décompresse dans /root/kit-RESCO-$VERSION ; rien n'est rangé ailleurs.

Le kit est rangé en deux parties :

  serveur/          CE QUI SERT SUR LE SERVEUR (on y travaille en root)
    $NAME.tar.gz
                    l'application et tous ses scripts : installation, mise à jour, réglages séparés
                    (ouverture vers l'extérieur, annuaire, système), désinstallation
    $APP_SCRIPT
                    la mise à jour de l'APPLICATION seule (partie A) ; une question, la première
                    fois : l'adresse e-mail des alertes
    $SYS_SCRIPT
                    la mise à jour sans question du SYSTÈME seul, Debian (partie A)
    reponses-modele.conf
                    le fichier de réponses, pour une installation sans question
    domaines-email-temporaires.txt
                    les adresses e-mail jetables à bloquer (facultatif)
    rendevo-fiche-infos.sh
                    la fiche des valeurs propres à Montluçon, relevée sur le serveur (ne modifie rien)
    SHA256SUMS      les empreintes de tous ces fichiers (vérification du kit)

  documentation/    CE QUI SE LIT (sur un poste, ou imprimé)
    $DOSSIER_FICHIER
                    la procédure d'exploitation (Word, modifiable), à suivre étape par étape :
                      partie A : mettre à jour sans rien effacer (cas normal)
                      partie B : tout effacer et réinstaller
                      partie C : installer sur un serveur neuf
    PROCEDURE-INSTALLATION.md, GUIDE-INSTALLATION-SIMPLE.md, GUIDE-MISE-A-JOUR-SIMPLE.md,
    GUIDE-TOUT-EFFACER-ET-REINSTALLER.md
                    les mêmes opérations, en texte
    GUIDE-ADMINISTRATEUR.md
                    l'utilisation de l'administration (réglages, textes du site, comptes), à remettre à la
                    personne qui administre le site
    PRJ-RESCO_Dossier_Conception_Fonctionnelle_v1.2.docx
                    le dossier de conception fonctionnelle : règles, parcours, schémas
    PRJ-RESCO_Dossier_Architecture_Technique_DAT_v1.2.docx
                    le dossier d'architecture technique (DAT) : serveur, flux, sécurité, schémas
    PRJ-RESCO_Guide_Developpeur_v1.2.docx
                    le guide développeur : où trouver et modifier une information dans le code
    PRJ-RESCO_Guide_Utilisateur_v1.2.docx
                    le guide utilisateur : l'utilisation au quotidien, et les demandes RGPD pour le DPO
    PRJ-RESCO_Dossier_RGPD_DPD_v1.2.docx
                    la fiche du registre RGPD et les éléments pour le DPO
    PRJ-RESCO_Fiche_Sauvegarde_Restauration_v1.2.docx
                    la sauvegarde, la restauration et la reprise après incident
    inventaire-logiciel-CycloneDX.json
                    l'inventaire des bibliothèques de l'application (format CycloneDX, lisible par machine), avec
                    leurs versions et leurs empreintes
    code-source/    le code source complet, remis à chaque version : à conserver, inutile pour installer

Sur le serveur, en root (su -), toujours dans cet ordre :
  1. Décompresser le kit, puis entrer dans sa partie « serveur » :
         python3 -m zipfile -e kit-RESCO-$VERSION.zip /root && cd /root/kit-RESCO-$VERSION/serveur
  2. Vérifier le kit :
         sha256sum -c SHA256SUMS
     Chaque ligne doit se terminer par OK (ou Réussi). Autre chose : s'arrêter, ne rien installer, recopier le kit.
  3. Mettre à jour (partie A), une partie à la fois, chacune quand on le décide :
         bash $APP_SCRIPT      l'application seule (Debian n'est pas touché)
         bash $SYS_SCRIPT      le système seul (Rendevo reste à sa version)
     Pour tout le reste (réinstaller, installer, régler une partie), décompresser l'application :
         tar xzf $NAME.tar.gz && cd $NAME
     puis la suite de la procédure d'exploitation (par exemple ./deploy/assistant.sh ou ./deploy/regler-annuaire.sh).
EOF
make_zip "$KIT_DIR" "$OUTPUT_DIR/$KIT"
zip_content() { python3 -I -c 'import sys, zipfile; print(", ".join(zipfile.ZipFile(sys.argv[1]).namelist()))' "$1"; }
log_info "Contenu du kit : $(zip_content "$OUTPUT_DIR/$KIT")"
KIT_SHA256="$(sha256sum "$OUTPUT_DIR/$KIT" | cut -c1-64)"

# --- 6. Dernier contrôle du contenu de l'archive d'installation -----------------------------------------------
if tar tzf "$OUTPUT_DIR/$NAME.tar.gz" | grep -E '/tests/|/banc-ldap/|\.pyc$|/\.git/|\.env$|\.sqlite3$' >&2; then
    die "L'archive contient des fichiers qui n'ont rien à y faire (voir ci-dessus)."
fi
# Les pièces juridiques doivent figurer dans les DEUX archives (installation et code source).
for archive in "$NAME.tar.gz:$NAME" "$SRC_NAME.tar.gz:$SRC_NAME"; do
    archive_file="${archive%%:*}"
    archive_dir="${archive##*:}"
    tar tzf "$OUTPUT_DIR/$archive_file" >"$WORK/contenu.lst"
    for required in LICENSE THIRD-PARTY-NOTICES.md docs/juridique/README.md docs/juridique/convention-mise-a-disposition.md; do
        grep -qxF "$archive_dir/$required" "$WORK/contenu.lst" ||
            die "L'archive $archive_file ne contient pas $required (licence, mentions des composants tiers ou convention)."
    done
done
log_info "Pièces juridiques présentes dans les deux archives : LICENSE, THIRD-PARTY-NOTICES.md, docs/juridique/."
log_info "Archive d'installation : $OUTPUT_DIR/$NAME.tar.gz ($(du -h "$OUTPUT_DIR/$NAME.tar.gz" | cut -f1))"
log_info "Archive source         : $OUTPUT_DIR/$SRC_NAME.tar.gz ($(du -h "$OUTPUT_DIR/$SRC_NAME.tar.gz" | cut -f1))"
log_info "Empreintes             : $OUTPUT_DIR/SHA256SUMS"
log_info "Kit (tout au même endroit) : $OUTPUT_DIR/$KIT ($(du -h "$OUTPUT_DIR/$KIT" | cut -f1))"
if [[ -n "$SIGNING_KEY" ]]; then
    log_info "Signature              : $OUTPUT_DIR/SHA256SUMS.sig (clé $SIGNING_FINGERPRINT)"
else
    log_warn "Archives NON signées : fournissez --cle-signature pour une livraison (docs/exploitation/signature.md)."
fi
cat "$OUTPUT_DIR/SHA256SUMS"

# Rien à remettre à part : le kit se vérifie tout seul sur le serveur. Son empreinte est affichée pour mémoire.
cat >&2 <<EOF

======================================================================================================================
 Kit à remettre : $KIT (il contient tout ; rien d'autre à envoyer).
 Sur le serveur, une fois décompressé, dans /root/kit-RESCO-$VERSION/serveur :  sha256sum -c SHA256SUMS
 doit répondre OK pour chaque fichier (procédure d'exploitation, étapes A4, B4, C4).
 Empreinte du kit, pour mémoire : $KIT_SHA256
======================================================================================================================
EOF
