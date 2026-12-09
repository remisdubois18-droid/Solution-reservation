#!/usr/bin/env bash
# =============================================================================
# Rendevo — vérification d'une livraison AVANT de la décompresser : signature de SHA256SUMS par
# l'auteur (clé de confiance /etc/resco/signataires-autorises), puis empreintes des archives.
#
# À lancer depuis la version DÉJÀ INSTALLÉE (son code a été vérifié quand elle a été installée), jamais
# depuis la nouvelle archive : un script tiré d'une archive non vérifiée peut mentir.
#     sudo /opt/resco/current/scripts/verify_release.sh /root/livraisons/0.7.0-rc4
#     sudo resco-verifier-livraison /root/livraisons/0.7.0-rc4        (raccourci posé par install.sh)
# Pour une PREMIÈRE installation, il n'y a pas encore de version installée : utilisez les deux commandes
# de docs/exploitation/signature.md, §5 (ssh-keygen et sha256sum du système).
#
# Le dossier contient les fichiers reçus : resco-<version>.tar.gz (et éventuellement l'archive source),
# SHA256SUMS et SHA256SUMS.sig. Placez-le d'abord dans un dossier appartenant à root et fermé aux autres
# utilisateurs, pour que rien ne change entre la vérification et la décompression.
#
# Options :
#   --confiance FICHIER   fichier des clés de confiance (défaut : /etc/resco/signataires-autorises)
#   --aide                affiche cette aide
#
# Code de sortie : 0 livraison authentique et intacte ; 1 sinon (NE PAS INSTALLER).
# =============================================================================
set -Eeuo pipefail
umask 022

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"
# shellcheck source=scripts/lib/signature.sh
. "$SCRIPT_DIR/lib/signature.sh"

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

DIR=""
TRUSTED="$RESCO_TRUSTED_SIGNERS"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --confiance)
            [[ -n "${2:-}" ]] || die "L'option --confiance attend le chemin du fichier de confiance."
            TRUSTED="$2"
            shift 2
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        -*) die "Option inconnue : $1 (voir --aide)." ;;
        *)
            [[ -z "$DIR" ]] || die "Un seul dossier attendu (voir --aide)."
            DIR="$1"
            shift
            ;;
    esac
done
DIR="${DIR:-.}"

require_command ssh-keygen sha256sum
[[ -d "$DIR" ]] || die "Dossier introuvable : $DIR"
[[ -f "$DIR/SHA256SUMS" ]] || die "SHA256SUMS absent de $DIR."
[[ -f "$DIR/SHA256SUMS.sig" ]] ||
    die "SHA256SUMS.sig absent de $DIR : livraison NON signée. Demandez la signature à l'auteur (docs/exploitation/signature.md)."
[[ -f "$TRUSTED" ]] ||
    die "Fichier de confiance introuvable : $TRUSTED. Installez d'abord la clé publique de l'auteur (docs/exploitation/signature.md, §4)."
check_trusted_signers_file "$TRUSTED"

step "Signature de SHA256SUMS"
FINGERPRINT="$(verify_signature "$DIR/SHA256SUMS" "$DIR/SHA256SUMS.sig" "$TRUSTED")" ||
    die "SIGNATURE INVALIDE : SHA256SUMS n'a pas été signé par une clé de confiance de $TRUSTED, ou il a été modifié. NE L'INSTALLEZ PAS : prévenez l'auteur par téléphone."
log_info "Signature conforme (clé de confiance $FINGERPRINT)."

step "Empreintes des archives"
# --ignore-missing : seules les archives reçues sont vérifiées ; sha256sum échoue si aucune ne l'est.
(cd "$DIR" && sha256sum --check --ignore-missing SHA256SUMS) ||
    die "Empreintes non conformes : une archive est abîmée ou a été remplacée. NE L'INSTALLEZ PAS."

VERIFIED=0
while read -r _ name; do
    name="${name#\*}"
    if [[ "$name" =~ ^resco-([0-9][0-9A-Za-z.+-]*)\.tar\.gz$ && "$name" != *-source.tar.gz && -f "$DIR/$name" ]]; then
        VERIFIED=1
        if [[ -f "$RESCO_PREFIX/current/VERSION" ]]; then
            log_info "Archive d'installation vérifiée : $name (version ${BASH_REMATCH[1]} ; version en service : $(tr -d '[:space:]' <"$RESCO_PREFIX/current/VERSION"))."
        else
            log_info "Archive d'installation vérifiée : $name (version ${BASH_REMATCH[1]})."
        fi
    fi
done <"$DIR/SHA256SUMS"
[[ "$VERIFIED" == "1" ]] || die "Aucune archive d'installation resco-<version>.tar.gz vérifiée dans $DIR."

log_info "Livraison authentique et intacte. Vérifiez que la version est bien celle annoncée par l'auteur (une"
log_info "ancienne version, authentique elle aussi, serait acceptée), puis décompressez-la dans ce dossier."
