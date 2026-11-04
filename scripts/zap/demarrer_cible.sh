#!/usr/bin/env bash
# =============================================================================
# Rendevo — cible du scan OWASP ZAP : l'application en mode RECETTE (comme la production : cookies « Secure »,
# HSTS, configuration de production de Django), servie par gunicorn DERRIÈRE LE VRAI nginx du projet
# (deploy/nginx/resco-http.inc et resco-locations.inc : en-têtes, limites, fichiers statiques), avec les données de
# démonstration (seed_demo). nginx écoute en HTTP sur la boucle locale et annonce « https » à l'application,
# comme un frontal qui termine TLS (resco-frontal.conf).
#
# Usage (depuis la racine du dépôt, après « python3 -m venv .venv » et l'installation des dépendances) :
#     scripts/zap/demarrer_cible.sh            # démarre, affiche l'adresse, rend la main
#     scripts/zap/demarrer_cible.sh --arreter  # arrête gunicorn et nginx
# Variables : RESCO_DB_* (base PostgreSQL VIDE ou de démonstration, jamais une base réelle), ZAP_PORT (8080).
# Dossier de travail : var/zap/ (journaux, fichiers statiques, configuration nginx générée).
# Ne jamais lancer contre une base réelle : seed_demo y ajouterait des données fictives (le script refuse une base qui
# contient un compte autre que ceux de la démonstration). Script de développement et de CI : absent de l'archive.
# =============================================================================
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="$REPO/var/zap"
PORT="${ZAP_PORT:-8080}"
APP_PORT="${ZAP_APP_PORT:-8000}"
PYTHON="$REPO/.venv/bin/python"
NGINX="$(command -v nginx || echo /usr/sbin/nginx)"

stop() {
    [[ -f "$WORK/gunicorn.pid" ]] && kill "$(cat "$WORK/gunicorn.pid")" 2>/dev/null || true
    [[ -f "$WORK/nginx.pid" ]] && "$NGINX" -p "$WORK" -c "$WORK/nginx.conf" -s stop 2>/dev/null || true
    rm -f "$WORK/gunicorn.pid"
}
if [[ "${1:-}" == "--arreter" ]]; then
    stop
    exit 0
fi

mkdir -p "$WORK/logs" "$WORK/maintenance" "$WORK/tmp"
chmod 755 "$WORK" "$WORK/maintenance"

# Clés propres à ce banc (jamais celles d'un serveur), tirées au premier lancement puis gardées dans var/zap/cles :
# les secrets de démonstration déjà en base restent lisibles d'un lancement à l'autre.
if [[ ! -f "$WORK/cles" ]]; then
    (umask 077; "$PYTHON" -c 'import secrets
for name in ("RESCO_SECRET_KEY", "RESCO_LINK_KEY", "RESCO_TOTP_KEY"):
    print(f"{name}={secrets.token_urlsafe(64)}")' > "$WORK/cles")
fi
set -a
# shellcheck source=/dev/null
source "$WORK/cles"
set +a
export RESCO_ENV=recette
export RESCO_SITE_URL="https://127.0.0.1:$PORT"
export RESCO_ALLOWED_HOSTS="127.0.0.1,localhost"
export RESCO_STATIC_ROOT="$WORK/static"
export RESCO_TRUSTED_PROXIES="127.0.0.1"

cd "$REPO"
# La base doit être désignée explicitement : sans RESCO_DB_NAME, les réglages par défaut viseraient la base « resco »
# du serveur (celle de la production sur un serveur installé).
if [[ -z "${RESCO_DB_NAME:-}" ]]; then
    echo "Indiquez la base réservée au scan : RESCO_DB_NAME=<base vide> $0" >&2
    exit 1
fi
# Aucun envoi réel ni aucun service externe pendant le scan.
unset RESCO_SMTP_HOST RESCO_SMTP_USER RESCO_SMTP_PASSWORD RESCO_LDAP_URI RESCO_OIDC_ISSUER
# Port de l'application déjà pris : nginx relaierait vers un autre service, scanné à la place de l'application.
if curl -s -o /dev/null "http://127.0.0.1:$APP_PORT/" 2>/dev/null; then
    echo "Le port $APP_PORT est déjà utilisé (ZAP_APP_PORT pour en choisir un autre)." >&2
    exit 1
fi
# Garde-fou : seed_demo ajoute des données fictives. On refuse une base qui contient des tables d'une autre
# application, ou un compte d'agent autre que ceux de la démonstration (@demo.invalid) : ce serait une base réelle.
if ! "$PYTHON" manage.py shell -v0 -c '
import sys
from django.apps import apps
from django.db import connection
tables = set(connection.introspection.table_names())
ours = {model._meta.db_table for model in apps.get_models(include_auto_created=True)} | {"django_migrations"}
if tables - ours:
    sys.exit(1)
if "core_staffuser" in tables:
    from core.models import StaffUser
    sys.exit(1 if StaffUser.objects.exclude(email__endswith="@demo.invalid").exists() else 0)
'; then
    echo "Cette base n'est pas une base vide ou de démonstration : refus (utilisez une base vide, réservée au scan)." >&2
    exit 1
fi
"$PYTHON" manage.py migrate --noinput -v0
"$PYTHON" manage.py seed_demo >/dev/null
"$PYTHON" manage.py collectstatic --noinput -v0

# Configuration nginx : les fichiers livrés, chemins ramenés dans var/zap/. Seule différence : la limite générale
# (20 requêtes par seconde) est relevée, sans quoi le robot de ZAP, plus rapide, recevrait des refus 429 sur une
# partie des pages, qui ne seraient pas analysées. Les limites des formulaires restent celles de la production.
cp deploy/nginx/resco-supervision.inc "$WORK/"
for name in resco-http.inc resco-locations.inc; do
    sed -e "s#/var/log/nginx/#$WORK/logs/#g" \
        -e "s#/etc/nginx/snippets/#$WORK/#g" \
        -e "s#/opt/resco/current/static/#$WORK/static/#g" \
        -e "s#/usr/share/nginx/resco#$WORK/maintenance#g" \
        -e "s#127.0.0.1:8000#127.0.0.1:$APP_PORT#g" \
        -e "s#zone=resco_global:10m rate=20r/s#zone=resco_global:10m rate=2000r/s#" \
        "deploy/nginx/$name" > "$WORK/$name"
done
cp deploy/nginx/maintenance.html "$WORK/maintenance/"
cat > "$WORK/nginx.conf" <<EOF
pid $WORK/nginx.pid;
error_log $WORK/logs/global-error.log warn;
events { worker_connections 256; }
http {
    include /etc/nginx/mime.types;
    include $WORK/resco-http.inc;
    # Dossiers temporaires dans var/zap/ : nginx peut ainsi tourner sans être root.
    client_body_temp_path $WORK/tmp/body;
    proxy_temp_path $WORK/tmp/proxy;
    fastcgi_temp_path $WORK/tmp/fastcgi;
    uwsgi_temp_path $WORK/tmp/uwsgi;
    scgi_temp_path $WORK/tmp/scgi;
    server {
        listen 127.0.0.1:$PORT;
        server_name 127.0.0.1;
        set \$resco_proto https;
        include $WORK/resco-locations.inc;
    }
}
EOF
chmod -R a+rX "$WORK/static" "$WORK/maintenance"

stop
"$NGINX" -t -q -p "$WORK" -c "$WORK/nginx.conf"
"$REPO/.venv/bin/gunicorn" resco.wsgi:application --bind "127.0.0.1:$APP_PORT" --workers 2 --timeout 30 \
    --daemon --pid "$WORK/gunicorn.pid" --error-logfile "$WORK/logs/gunicorn.log"
"$NGINX" -p "$WORK" -c "$WORK/nginx.conf"

for _ in $(seq 1 30); do
    if curl -fsS -o /dev/null "http://127.0.0.1:$PORT/a-propos"; then
        echo "Cible prête : http://127.0.0.1:$PORT/ (arrêt : $0 --arreter)"
        exit 0
    fi
    sleep 1
done
echo "La cible ne répond pas : voir $WORK/logs/." >&2
exit 1
