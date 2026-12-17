#!/usr/bin/env bash
# =============================================================================
# Rendevo — fabrique le dossier d'exploitation en Word, modifiable (charte documentaire de la DSI) :
# DSI_Dossier-Exploitation-Rendevo_v<version du document>.docx
#
# Source : docs/exploitation/dossier-exploitation.md. Les « @VERSION@ » y sont remplacés par le contenu du fichier
# VERSION, « @DOCVERSION@ » par la version du document (ligne « version-document » de son en-tête). Conversion :
# pandoc avec scripts/dossier/filtre-word.lua (un style Word par sorte de bloc), puis mise en forme de la charte par
# scripts/dossier/mise-en-forme-word.py (A4, Calibri, palette, en-tête et pied de page, tableaux, sommaire de Word).
#
# Utilisation (sur le poste qui construit la livraison, jamais sur le serveur) :
#     scripts/fabriquer_dossier_word.sh                  document dans dist/
#     scripts/fabriquer_dossier_word.sh --sortie /dossier
#     scripts/fabriquer_dossier_word.sh --verifier       dit seulement si les outils sont là (code 0) ou non (code 1)
#     scripts/fabriquer_dossier_word.sh --aide
#
# Outils : pandoc (3.x), Python avec python-docx (requirements-dev.txt ; interpréteur : variable RESCO_PYTHON, sinon
# .venv/bin/python, sinon python3).
#
# Dernière ligne affichée : le chemin du document fabriqué (scripts/build_release.sh la lit).
# =============================================================================
set -Eeuo pipefail
umask 022

DOSSIER_SCRIPTS="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
RACINE="$(cd "$DOSSIER_SCRIPTS/.." && pwd)"
# Pas de scripts/lib/common.sh ici : il impose le PATH du serveur, et pandoc peut être ailleurs sur le poste.
attention() { printf ' /!\\ %s\n' "$*" >&2; }
echec() { printf 'ÉCHEC %s\n' "$*" >&2; exit 1; }

SOURCE_MD="$RACINE/docs/exploitation/dossier-exploitation.md"
FILTRE="$DOSSIER_SCRIPTS/dossier/filtre-word.lua"
MISE_EN_FORME="$DOSSIER_SCRIPTS/dossier/mise-en-forme-word.py"
SORTIE="$RACINE/dist"
VERIFIER=0
if [[ -n "${RESCO_PYTHON:-}" ]]; then PYTHON="$RESCO_PYTHON"
elif [[ -x "$RACINE/.venv/bin/python" ]]; then PYTHON="$RACINE/.venv/bin/python"
else PYTHON="python3"; fi

while [[ $# -gt 0 ]]; do
    case "$1" in
        --sortie)
            [[ -n "${2:-}" ]] || echec "L'option --sortie attend un dossier."
            SORTIE="$2"
            shift 2
            ;;
        --verifier) VERIFIER=1; shift ;;
        -h | --aide | --help) sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1; exit 0 ;;
        *) echec "Option inconnue : $1 (voir --aide)." ;;
    esac
done

manque=""
command -v pandoc >/dev/null 2>&1 || manque+="pandoc "
"$PYTHON" -I -c 'import docx' >/dev/null 2>&1 || manque+="python-docx (pip install -r requirements-dev.txt) "
if [[ "$VERIFIER" == "1" ]]; then
    [[ -z "$manque" ]] && exit 0
    attention "Outils absents pour le dossier d'exploitation en Word : $manque"
    exit 1
fi
[[ -z "$manque" ]] || echec "Outils absents pour fabriquer le dossier d'exploitation en Word : $manque"

[[ -f "$SOURCE_MD" ]] || echec "Source du dossier introuvable : $SOURCE_MD"
VERSION="$(tr -d '[:space:]' <"$RACINE/VERSION")"
[[ -n "$VERSION" ]] || echec "Fichier VERSION vide."
VERSION_DOC="$(sed -n 's/^version-document:[[:space:]]*"\{0,1\}\([0-9][0-9.]*\)"\{0,1\}[[:space:]]*$/\1/p' "$SOURCE_MD" | head -n 1)"
[[ "$VERSION_DOC" =~ ^[0-9]+\.[0-9]+$ ]] || echec "Version du document (« version-document: X.Y ») introuvable dans $SOURCE_MD."

mkdir -p "$SORTIE"
SORTIE="$(cd "$SORTIE" && pwd)"
DOCX="$SORTIE/DSI_Dossier-Exploitation-Rendevo_v$VERSION_DOC.docx"

TRAVAIL="$(mktemp -d)"
trap 'rm -rf "$TRAVAIL"' EXIT

# Le commentaire de tête (notes pour les développeurs) n'a rien à faire dans le document.
sed -e '/^<!--$/,/^-->$/d' "$SOURCE_MD" | sed -e "s/@VERSION@/$VERSION/g" -e "s/@DOCVERSION@/$VERSION_DOC/g" \
    >"$TRAVAIL/dossier.md"
if grep -q '@[A-Z]*@' "$TRAVAIL/dossier.md"; then
    echec "Valeur à remplacer inconnue dans $SOURCE_MD : $(grep -o '@[A-Z]*@' "$TRAVAIL/dossier.md" | sort -u | tr '\n' ' ')"
fi

LC_ALL=C.UTF-8 pandoc --from markdown --to docx --lua-filter "$FILTRE" "$TRAVAIL/dossier.md" -o "$TRAVAIL/dossier.docx"
"$PYTHON" -I "$MISE_EN_FORME" "$TRAVAIL/dossier.docx" "$VERSION" "$VERSION_DOC"
mv -f "$TRAVAIL/dossier.docx" "$DOCX"
[[ "$(head -c 2 "$DOCX")" == "PK" ]] || echec "Le document Word n'a pas été fabriqué : $DOCX"
printf 'Dossier d'"'"'exploitation : %s\n' "$DOCX" >&2
printf '%s\n' "$DOCX"
