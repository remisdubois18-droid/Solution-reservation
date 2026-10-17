#!/usr/bin/env bash
# =============================================================================
# PRJ-RESCO — vérification de la configuration « production » de Django, sans serveur.
#
# Lance « manage.py check --deploy » avec des variables de production FACTICES (aucun secret réel)
# et échoue au moindre avertissement, sauf deux choix assumés du projet :
#   - security.W005 : HSTS n'est pas étendu aux sous-domaines (le site vit sur un sous-domaine de la
#                     collectivité : on ne force pas HTTPS pour tout le domaine parent) ;
#   - security.W021 : pas de « préchargement » HSTS (engagement irréversible, à décider avec la DSI).
#
# Utilisation (intégration continue et poste de développement) :
#     scripts/check_deploy.sh [chemin/vers/python]
# =============================================================================
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
cd "$REPO_DIR"
if [[ -n "${1:-}" ]]; then PYTHON="$1"; elif [[ -x .venv/bin/python ]]; then PYTHON=".venv/bin/python"; else PYTHON="python3"; fi

SECRET="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(64))')"
TOTP_KEY="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(64))')"
OUTPUT="$(RESCO_ENV=production RESCO_SECRET_KEY="$SECRET" RESCO_TOTP_KEY="$TOTP_KEY" RESCO_SITE_URL=https://reservation.exemple.fr \
    RESCO_ALLOWED_HOSTS=reservation.exemple.fr "$PYTHON" manage.py check --deploy 2>&1)" || {
    printf '%s\n' "$OUTPUT" >&2
    echo "ERREUR : manage.py check --deploy a échoué." >&2
    exit 1
}
printf '%s\n' "$OUTPUT"

# Les lignes d'avertissement ressemblent à « ?: (security.W005) message ».
UNEXPECTED="$(printf '%s\n' "$OUTPUT" | grep -E '^[^ ]+: \([a-z_.]+\.[WEC][0-9]+\)' |
    grep -vE '\(security\.(W005|W021)\)' || true)"
if [[ -n "$UNEXPECTED" ]]; then
    echo "ERREUR : avertissements de sécurité inattendus :" >&2
    printf '%s\n' "$UNEXPECTED" >&2
    exit 1
fi
echo "Configuration de production conforme (W005 et W021 acceptés volontairement)."
