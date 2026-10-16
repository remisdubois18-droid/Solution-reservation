# =============================================================================
# PRJ-RESCO — emplacements (« location ») communs, inclus dans le bloc « server » par resco.conf
# et resco-frontal.conf. Installé dans /etc/nginx/snippets/resco-locations.inc.
#
# Variable attendue, définie par le bloc « server » qui inclut ce fichier :
#   $resco_proto  = valeur transmise à l'application dans X-Forwarded-Proto (« https »)
#
# La limitation de débit générale (resco_global : 20 requêtes/s par adresse, rafale de 60) ne
# s'applique qu'aux pages de l'application, pas aux fichiers statiques.
# =============================================================================

# --- Journaux (jeton masqué) ------------------------------------------------------------------------------------
# Rotation par logrotate (/etc/logrotate.d/nginx de Debian : hebdomadaire, 14 semaines) : durée à faire
# valider par le DPO (journaux techniques : 12 mois au plus).
access_log /var/log/nginx/resco-access.log resco_masque;
# Attention : le journal d'ERREURS de nginx peut citer la requête complète (donc le jeton) quand
# gunicorn est injoignable, ou quand la limite de débit refuse une requête (429) : le lien d'activation des
# comptes de l'annuaire est concerné (zone resco_connexion). Il est lisible par root et le groupe adm
# seulement ; gardez-le à ce niveau.
error_log  /var/log/nginx/resco-error.log warn;

# --- Réglages généraux ---------------------------------------------------------------------------------------------------
server_tokens off;
# Les formulaires sont petits : 1 Mo suffit largement (un corps plus gros est refusé avec l'erreur 413).
client_max_body_size 1m;
client_body_timeout 15s;
client_header_timeout 15s;
send_timeout 30s;
keepalive_timeout 30s;
limit_conn resco_conn 40;

# --- Transmission à l'application ------------------------------------------------------------------------------------------
# Ces en-têtes REMPLACENT ceux envoyés par le visiteur (il ne peut donc pas se faire passer pour
# une autre adresse). Ils sont hérités par tous les emplacements qui ne redéfinissent pas proxy_set_header.
proxy_http_version 1.0;
proxy_set_header Host              $http_host;
proxy_set_header X-Forwarded-For   $remote_addr;
proxy_set_header X-Forwarded-Proto $resco_proto;
proxy_set_header X-Real-IP         "";
proxy_connect_timeout 5s;
proxy_send_timeout 35s;
proxy_read_timeout 35s;    # un peu plus que le délai de gunicorn (30 s)
proxy_redirect off;
proxy_hide_header X-Powered-By;
# Complète les en-têtes de sécurité posés par l'application (CSP, HSTS, X-Content-Type-Options,
# Referrer-Policy, Permissions-Policy, COOP…), sans jamais les répéter.
add_header X-Permitted-Cross-Domain-Policies "none" always;

# --- Page de maintenance (application arrêtée ou en cours de redémarrage) -------------------------------
error_page 502 503 504 =503 /maintenance.html;
location = /maintenance.html {
    internal;
    root /usr/share/nginx/resco;
    add_header Retry-After "60" always;
    add_header Cache-Control "no-store" always;
}

# --- Fichiers statiques : servis directement par nginx, sans passer par l'application ---------------------------
# Le dossier est celui de la version en service (le lien « current » change à chaque mise à jour).
# Cache d'un jour : les noms de fichiers ne changent pas d'une version à l'autre ; le navigateur
# revérifie ensuite (ETag), ce qui reste très léger. Passez à « 30d » si le projet adopte des noms
# de fichiers empreintés (ManifestStaticFilesStorage).
location ^~ /static/ {
    alias /opt/resco/current/static/;
    expires 1d;
    # add_header dans un emplacement annule ceux du bloc parent : on répète donc les indispensables.
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
    # Un fichier statique ouvert directement (image SVG…) ne doit exécuter aucun script.
    add_header Content-Security-Policy "default-src 'none'; sandbox" always;
    access_log off;
    gzip on;
    gzip_types text/css application/javascript image/svg+xml;
}

# --- Contrôle de santé : réservé au réseau de supervision ---------------------------------------------------------
# À ADAPTER : indiquez ici les adresses de la supervision de la DSI. Tout le reste est refusé.
location = /sante {
    allow 127.0.0.1;
    allow ::1;
    #allow 192.0.2.0/24;      # réseau de supervision de la DSI (exemple)
    deny all;
    access_log off;
    proxy_pass http://resco_app;
}

# --- Pages sensibles : limitation de débit renforcée sur les envois de formulaires (POST) ---------------
# Connexion des agents, double authentification, mot de passe oublié : 10 envois par minute et par adresse
# (rafale de 5). La limite fine (par compte, par fenêtre de 10 minutes) est faite par l'application.
location ~ ^/gestion/(connexion|double-authentification|mot-de-passe-oublie) {
    limit_req zone=resco_global     burst=60 nodelay;
    limit_req zone=resco_connexion  burst=5  nodelay;
    proxy_pass http://resco_app;
}

# Réservation (page autonome et version intégrée) : 20 envois par minute et par adresse (rafale de 10).
# Un établissement scolaire derrière une seule adresse publique reste très en dessous.
location ~ ^/(integre/)?professeur/[0-9]+/reserver/ {
    limit_req zone=resco_global      burst=60 nodelay;
    limit_req zone=resco_reservation burst=10 nodelay;
    proxy_pass http://resco_app;
}

# --- Tout le reste : l'application ----------------------------------------------------------------------------------------------
location / {
    limit_req zone=resco_global burst=60 nodelay;
    proxy_pass http://resco_app;
}
