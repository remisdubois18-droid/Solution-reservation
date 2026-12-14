#!/usr/bin/env bash
# =============================================================================
# Rendevo — fabrique le dossier d'exploitation en PDF (charte documentaire de la DSI) :
# DSI_Dossier-Exploitation-Rendevo_v<version du document>.pdf
#
# Source : docs/exploitation/dossier-exploitation.md. Les « @VERSION@ » y sont remplacés par le contenu du fichier
# VERSION, « @DOCVERSION@ » par la version du document (ligne « version-document » de son en-tête). Mise en forme :
# scripts/dossier/style.css ; impression : scripts/dossier/imprimer.js (en-tête et pied de page de la charte, numéros
# de page du sommaire).
#
# Utilisation :
#     scripts/fabriquer_dossier_pdf.sh                  PDF dans dist/
#     scripts/fabriquer_dossier_pdf.sh --sortie /dossier
#     scripts/fabriquer_dossier_pdf.sh --verifier       dit seulement si les outils sont là (code 0) ou non (code 1)
#     scripts/fabriquer_dossier_pdf.sh --aide
#
# Outils (sur le poste qui construit la livraison, jamais sur le serveur) : pandoc, node avec playwright (et son
# navigateur Chromium), pdftotext (paquet poppler-utils), et la police Calibri ou Carlito (paquet fonts-crosextra-carlito,
# mêmes dimensions que Calibri) avec DejaVu Sans Mono.
#
# Dernière ligne affichée : le chemin du PDF fabriqué (scripts/build_release.sh la lit).
# =============================================================================
set -Eeuo pipefail
umask 022

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

usage() {
    sed -n '3,/^# =====/p' "$(readlink -f "${BASH_SOURCE[0]}")" | sed 's/^# \{0,1\}//' | head -n -1
}

SOURCE="$REPO_ROOT/docs/exploitation/dossier-exploitation.md"
STYLE="$SCRIPT_DIR/dossier/style.css"
IMPRIMER="$SCRIPT_DIR/dossier/imprimer.js"
SORTIE="$REPO_ROOT/dist"
VERIFIER=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --sortie)
            [[ -n "${2:-}" ]] || die "L'option --sortie attend un dossier."
            SORTIE="$2"
            shift 2
            ;;
        --verifier) VERIFIER=1; shift ;;
        -h | --aide | --help) usage; exit 0 ;;
        *) die "Option inconnue : $1 (voir --aide)." ;;
    esac
done

# outils_manquants : la liste des outils absents (vide si tout est là).
outils_manquants() {
    local absents=() outil
    for outil in pandoc node pdftotext; do
        command -v "$outil" >/dev/null 2>&1 || absents+=("$outil")
    done
    if command -v node >/dev/null 2>&1 && ! node -e "require('playwright')" >/dev/null 2>&1; then
        absents+=("playwright (module node)")
    fi
    # grep sans -q : il lit tout (avec -q, fc-list recevrait SIGPIPE, et pipefail ferait croire la police absente).
    if command -v fc-list >/dev/null 2>&1 && ! fc-list : family | grep -iE 'calibri|carlito' >/dev/null; then
        absents+=("police Calibri ou Carlito (fonts-crosextra-carlito)")
    fi
    printf '%s' "${absents[*]:-}"
}

manque="$(outils_manquants)"
if [[ "$VERIFIER" == "1" ]]; then
    if [[ -n "$manque" ]]; then
        log_warn "Outils absents pour le dossier d'exploitation en PDF : $manque."
        exit 1
    fi
    exit 0
fi
[[ -z "$manque" ]] || die "Outils absents pour fabriquer le dossier d'exploitation en PDF : $manque."

[[ -f "$SOURCE" ]] || die "Source du dossier introuvable : $SOURCE"
VERSION="$(tr -d '[:space:]' <"$REPO_ROOT/VERSION")"
[[ -n "$VERSION" ]] || die "Fichier VERSION vide."
VERSION_DOC="$(sed -n 's/^version-document:[[:space:]]*"\{0,1\}\([0-9][0-9.]*\)"\{0,1\}[[:space:]]*$/\1/p' "$SOURCE" | head -n 1)"
[[ "$VERSION_DOC" =~ ^[0-9]+\.[0-9]+$ ]] || die "Version du document (« version-document: X.Y ») introuvable dans $SOURCE."

mkdir -p "$SORTIE"
SORTIE="$(cd "$SORTIE" && pwd)"
PDF="$SORTIE/DSI_Dossier-Exploitation-Rendevo_v$VERSION_DOC.pdf"

TRAVAIL="$(mktemp -d)"
trap 'rm -rf "$TRAVAIL"' EXIT

sed -e "s/@VERSION@/$VERSION/g" -e "s/@DOCVERSION@/$VERSION_DOC/g" "$SOURCE" >"$TRAVAIL/dossier.md"
if grep -q '@[A-Z]*@' "$TRAVAIL/dossier.md"; then
    die "Valeur à remplacer inconnue dans $SOURCE : $(grep -o '@[A-Z]*@' "$TRAVAIL/dossier.md" | sort -u | tr '\n' ' ')"
fi

LC_ALL=C.UTF-8 pandoc --from markdown --to html5 --wrap=none "$TRAVAIL/dossier.md" -o "$TRAVAIL/corps.html"

{
    printf '<!DOCTYPE html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
    printf "<title>Dossier d'exploitation — Rendevo %s</title>\n<style>\n" "$VERSION"
    cat "$STYLE"
    printf '</style>\n</head>\n<body>\n'
    cat "$TRAVAIL/corps.html"
    printf '</body>\n</html>\n'
} >"$TRAVAIL/dossier.html"

node "$IMPRIMER" "$TRAVAIL/dossier.html" "$PDF" "$VERSION" "$VERSION_DOC" >&2
[[ "$(head -c 5 "$PDF")" == "%PDF-" ]] || die "Le PDF n'a pas été fabriqué : $PDF"
printf '%s\n' "$PDF"
