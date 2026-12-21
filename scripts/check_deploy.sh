#!/usr/bin/env bash
# =============================================================================
# Rendevo — vérification de la configuration « production » de Django, sans serveur.
#
# Lance « manage.py check --deploy » avec des variables de production FACTICES (aucun secret réel)
# et échoue au moindre avertissement, sauf deux choix assumés du projet :
#   - security.W005 : HSTS n'est pas étendu aux sous-domaines (le site vit sur un sous-domaine de la
#                     collectivité : on ne force pas HTTPS pour tout le domaine parent) ;
#   - security.W021 : pas de « préchargement » HSTS (engagement irréversible, à décider avec la DSI).
#
# Utilisation (intégration continue et poste de développement) :
#     scripts/check_deploy.sh [chemin/vers/python]
#
# Sur le SERVEUR installé derrière un relais (install.sh --frontal, Nginx Proxy Manager de la DSI) :
#     scripts/check_deploy.sh --relais [SECONDES]
# observe pendant SECONDES (30 par défaut) les connexions reçues par nginx et vérifie qu'elles viennent toutes d'une
# adresse déclarée comme relais (lignes « set_real_ip_from » du site nginx). Constat d'audit AUT-03 : si l'adresse
# déclarée est fausse, nginx n'utilise pas l'adresse du visiteur transmise par le relais, tous les visiteurs d'Internet
# paraissent venir du relais, et partagent un seul compteur de connexions par adresse (accounts/ip_limits.py). Ne lit
# que : rien n'est modifié. Code de sortie 1 si une connexion vient d'une adresse non déclarée.
# =============================================================================
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
cd "$REPO_DIR"

if [[ "${1:-}" == "--relais" ]]; then
    DUREE="${2:-30}"
    [[ "$DUREE" =~ ^[0-9]+$ && "$DUREE" -ge 1 ]] || { echo "ERREUR : durée invalide : « $DUREE »." >&2; exit 2; }
    # shellcheck source=scripts/lib/frontal.sh
    . "$REPO_DIR/scripts/lib/frontal.sh"
    if ! SITE="$(frontal_site_nginx)"; then
        echo "Aucun site nginx de Rendevo sur ce serveur : rien à comparer."
        exit 0
    fi
    DECLAREES="$(frontal_adresses_relais "$SITE")"
    if [[ -z "$DECLAREES" ]]; then
        echo "Aucun relais déclaré dans $SITE (installation sans --frontal) : nginx voit directement les visiteurs."
        exit 0
    fi
    PORTS="$(frontal_ports_nginx 2>/dev/null | tr '\n' ' ' || true)"
    [[ -n "${PORTS// /}" ]] || PORTS="80 443"
    echo "Relais déclaré(s) : $DECLAREES. Observation des connexions vers nginx (ports $PORTS) pendant $DUREE s…"
    VUES="$(mktemp)"
    trap 'rm -f "$VUES"' EXIT
    for ((i = 0; i < DUREE; i++)); do
        # shellcheck disable=SC2086 # un port par argument
        frontal_pairs_connectes $PORTS >>"$VUES" || { echo "ERREUR : commande ss absente ou trop ancienne (option -H)." >&2; exit 2; }
        sleep 1
    done
    ADRESSES="$(sort -u "$VUES")"
    if [[ -z "$ADRESSES" ]]; then
        echo "Aucune connexion observée : relancez la vérification pendant que le site est utilisé."
        exit 0
    fi
    INCONNUES="$(frontal_relais_inconnus "$DECLAREES" <<<"$ADRESSES")"
    if [[ -n "$INCONNUES" ]]; then
        echo "ERREUR : nginx reçoit des connexions d'adresses qui ne sont pas déclarées comme relais :" >&2
        while IFS= read -r adresse; do echo "  $adresse" >&2; done <<<"$INCONNUES"
        echo "Si l'une d'elles est celle du relais (Nginx Proxy Manager), l'adresse déclarée à l'installation est" >&2
        echo "fausse : tous les visiteurs paraissent venir du relais et partagent les mêmes limites de connexion." >&2
        echo "Réinstallez avec la bonne adresse (deploy/install.sh --frontal ADRESSE, installation.md §7)." >&2
        echo "S'il s'agit d'accès directs (supervision, essais depuis le réseau interne), vérifiez qu'ils sont voulus." >&2
        exit 1
    fi
    echo "Toutes les connexions observées viennent du relais déclaré."
    exit 0
fi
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
