# =============================================================================
# Rendevo — emplacements (« location ») communs, inclus dans le bloc « server » par resco.conf
# et resco-frontal.conf. Installé dans /etc/nginx/snippets/resco-locations.inc.
#
# Variable attendue, définie par le bloc « server » qui inclut ce fichier :
#   $resco_proto  = valeur transmise à l'application dans X-Forwarded-Proto (« https »)
#
# La limitation de débit générale (resco_global : 20 requêtes/s par adresse, rafale de 60) ne
# s'applique qu'aux pages de l'application, pas aux fichiers statiques.
# =============================================================================

# --- Journaux (jeton masqué) ------------------------------------------------------------------------------------
# Rotation par logrotate (/etc/logrotate.d/nginx de Debian 13 : un fichier par jour, 14 fichiers gardés, soit environ
# 15 jours ; « rotate N » dans ce fichier pour changer la durée) : durée à faire valider par le DPO (journaux
# techniques : 12 mois au plus).
access_log /var/log/nginx/resco-access.log resco_masque;
# Journal d'ERREURS : nginx y cite la ligne de requête COMPLÈTE (adresse et paramètres), et l'adresse de la page
# précédente (« referrer »), sans aucun masquage possible (une réécriture ne change rien : c'est la ligne reçue qui
# est citée). Pour qu'aucun jeton n'y arrive (docs/securite/mesures.md, limite n° 6) :
#   - les refus de la limitation de débit (429) ne sont plus écrits (niveau « notice » dans resco-http.inc, sous le
#     niveau « warn » de ce journal) ; ils restent comptés dans le journal d'accès, jeton masqué ;
#   - les adresses à jeton ont leur propre emplacement, plus bas, dont le journal d'erreurs ne garde que les erreurs
#     « crit » (aucune ne cite une requête) : une panne de gunicorn sur ces pages reste visible dans le journal
#     d'accès (statut 503, jeton masqué), dans le journal de gunicorn, et par les autres pages ;
#   - les fichiers statiques et la page de maintenance n'écrivent que le niveau « crit » : un fichier absent ou
#     illisible citait la requête d'origine (la page de maintenance est servie À LA PLACE d'une page à jeton quand
#     l'application ne répond pas) ou la page à jeton en « referrer ». Un fichier statique manquant reste visible
#     dans le journal d'accès des pages (statut 404) et par scripts/check_deploy.sh ;
#   - l'espace de gestion (/gestion/) n'écrit lui aussi que le niveau « crit » : ses adresses portent les recherches
#     des agents (nom d'élève, adresse e-mail), voir plus bas.
# Le journal reste lisible par root et le groupe adm seulement ; gardez-le à ce niveau.
error_log  /var/log/nginx/resco-error.log warn;

# --- Réglages généraux ---------------------------------------------------------------------------------------------------
server_tokens off;   # répété ici pour un ancien resco-http.inc adapté à la main (il est aussi au niveau « http »)
# Pas de compression des pages de l'application (SRV-10) : Debian l'active pour tout le serveur (gzip on; dans
# /etc/nginx/nginx.conf). Or une page compressée qui contient à la fois un secret (jeton CSRF, lien personnel) et un
# texte choisi par le visiteur (recherche, champ renvoyé) laisse deviner le secret par la taille des réponses (attaque
# « BREACH »). Les fichiers statiques, sans secret, restent compressés (« gzip on; » de leur emplacement, plus bas).
gzip off;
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
    # Page absente ou illisible : la ligne citerait la requête d'origine, jeton compris (voir en tête de fichier).
    error_log /var/log/nginx/resco-error.log crit;
    add_header Retry-After "60" always;
    add_header Cache-Control "no-store" always;
    # Page servie par nginx, hors application. Politique de sécurité du contenu de cette page statique : rien d'autre
    # que son style intégré, désigné par son empreinte (sha256). Changer le style de maintenance.html oblige à
    # recalculer cette empreinte (core/tests/test_nginx_journal_erreurs.py le vérifie). Aucun commentaire dans
    # maintenance.html : il serait envoyé aux visiteurs avec la page.
    add_header Content-Security-Policy "default-src 'none'; style-src 'sha256-CP9JDYt48FOLTJ0YQ9z41R+oraXttojaS5qQUPERH/I='; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
}

# --- Trop de requêtes (limitation de débit, 429) : réponse courte en texte, avec les en-têtes de sécurité ---------
# Sans cela, nginx renvoie sa page d'erreur par défaut, sans politique de sécurité du contenu (relevé par le scan
# OWASP ZAP, scripts/zap/). Le refus lui-même n'est pas écrit au journal d'erreurs (resco-http.inc).
error_page 429 @trop_de_requetes;
location @trop_de_requetes {
    default_type "text/plain; charset=utf-8";
    add_header Retry-After "60" always;
    add_header Cache-Control "no-store" always;
    add_header Content-Security-Policy "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
    error_log /var/log/nginx/resco-error.log crit;
    return 429 "Trop de requêtes en peu de temps. Merci de patienter une minute avant de réessayer.\n";
}

# --- Envoi trop gros (plus de 1 Mo, 413) : page courte en français, avec les en-têtes de sécurité -------------------
# Sans cela, nginx renvoie sa page par défaut, en anglais, sans lien de retour ni politique de sécurité du contenu
# (cas d'un fichier trop gros importé par un administrateur). Même traitement que la réponse 429 ci-dessus ; le
# journal d'erreurs ne garde que le niveau « crit » (la ligne citerait la requête, peut-être une adresse à jeton).
error_page 413 @trop_gros;
location @trop_gros {
    default_type "text/html; charset=utf-8";
    add_header Cache-Control "no-store" always;
    # Même style que la page de maintenance : même empreinte (à garder identiques ; core/tests/ le vérifie).
    add_header Content-Security-Policy "default-src 'none'; style-src 'sha256-CP9JDYt48FOLTJ0YQ9z41R+oraXttojaS5qQUPERH/I='; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
    error_log /var/log/nginx/resco-error.log crit;
    return 413 '<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex">
  <title>Fichier trop gros</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 0; background: #f6f3f7; color: #2b2230; }
    main { max-width: 36rem; margin: 12vh auto; padding: 0 1rem; line-height: 1.5; }
    h1 { font-size: 1.5rem; margin-bottom: 0.5rem; }
    p { margin: 0.75rem 0; }
  </style>
</head>
<body>
  <main>
    <h1>Fichier trop gros</h1>
    <p>Ce que vous avez envoyé dépasse 1 Mo, la taille maximale acceptée. Rien n’a été enregistré.</p>
    <p>Revenez à la page précédente avec le bouton « Retour » de votre navigateur, puis envoyez un fichier plus
    petit : par exemple, coupez-le en plusieurs fichiers et envoyez-les l’un après l’autre.</p>
    <p><a href="/gestion/">Retour à l’espace de gestion</a></p>
    <p><a href="/">Retour à l’accueil du site</a></p>
  </main>
</body>
</html>
';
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
    # Fichier absent ou illisible : la ligne citerait le « referrer », qui peut être une page à jeton.
    error_log /var/log/nginx/resco-error.log crit;
    gzip on;
    gzip_types text/css application/javascript image/svg+xml;
}

# --- Signalement des failles de sécurité (RFC 9116) : /.well-known/security.txt -----------------------------------
# Fichier propre à chaque site, écrit par l'assistant d'installation à partir de ses réponses (questions
# SIGNALEMENT_CONTACT et SIGNALEMENT_EXPIRATION ; plus tard : deploy/regler-ouverture.sh ; SECURITY.md) dans
# /etc/nginx/snippets/resco-security.txt, que l'installation et les mises à jour ne remplacent jamais. Tant qu'il n'a
# pas été écrit : 404 (aucun contact n'est inventé). Lu à chaque demande : aucun rechargement de nginx à prévoir.
location = /.well-known/security.txt {
    alias /etc/nginx/snippets/resco-security.txt;
    types { }
    default_type "text/plain; charset=utf-8";
    add_header Cache-Control "max-age=86400" always;
    add_header Content-Security-Policy "default-src 'none'; sandbox" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
    access_log off;
    # Fichier absent (pas encore écrit) : pas de ligne au journal d'erreurs à chaque robot qui le cherche.
    error_log /var/log/nginx/resco-error.log crit;
}

# --- Contrôle de santé : réservé au serveur et au réseau de supervision -------------------------------------------
# Les adresses de la supervision de la DSI sont dans un fichier À PART, resco-supervision.inc (« allow 192.0.2.0/24; »),
# que l'installation et les mises à jour ne remplacent jamais : ce fichier-ci peut ainsi être mis à jour sans perdre
# vos réglages. Tout le reste est refusé.
location = /sante {
    allow 127.0.0.1;
    allow ::1;
    include /etc/nginx/snippets/resco-supervision.inc;
    deny all;
    access_log off;
    proxy_pass http://resco_app;
}

# --- Adresses à jeton : aucune ligne au journal d'erreurs (voir en tête de fichier) --------------------------------
# Mêmes limites de débit que les emplacements qui les servaient auparavant. Ces emplacements « regex » sont lus
# AVANT ceux de la connexion, plus bas : le premier qui correspond l'emporte. La liste suit celle des adresses à
# jeton de resco-http.inc ($resco_uri_masque) et de core/logging.py (core/tests/test_nginx_journal_erreurs.py le
# vérifie, avec un vrai nginx s'il est installé).
# Activation d'un compte de l'annuaire ou Microsoft, retour de Microsoft (code d'autorisation) : pages de connexion.
location ~ ^/gestion/connexion-(annuaire/activation/|oidc/activation/|oidc/retour) {
    limit_req zone=resco_global     burst=60 nodelay;
    limit_req zone=resco_connexion  burst=20 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    # Les pages servies à une adresse à jeton (formulaires de réinitialisation, d'activation, page « lien non
    # valable ») ne transmettent que l'origine du site comme « referrer » : la page suivante ne reçoit plus le jeton,
    # qui finirait sinon au journal d'erreurs si elle échouait. « strict-origin » et non « no-referrer » : les
    # formulaires gardent leur en-tête Origin (contrôle CSRF de Django, resco/settings.py).
    proxy_hide_header Referrer-Policy;
    add_header Referrer-Policy "strict-origin" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;  # add_header ici annule ceux du bloc parent
    proxy_pass http://resco_app;
}
# Lien personnel des familles (le jeton fait 43 caractères : les pages fixes /rendez-vous/deplacer/… gardent le
# journal ordinaire), réinitialisation du mot de passe et invitation des agents.
location ~ "^/(rendez-vous/[^/?]{20,}|gestion/(reinitialisation|invitation)/)" {
    limit_req zone=resco_global burst=60 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    # Les pages servies à une adresse à jeton (formulaires de réinitialisation, d'activation, page « lien non
    # valable ») ne transmettent que l'origine du site comme « referrer » : la page suivante ne reçoit plus le jeton,
    # qui finirait sinon au journal d'erreurs si elle échouait. « strict-origin » et non « no-referrer » : les
    # formulaires gardent leur en-tête Origin (contrôle CSRF de Django, resco/settings.py).
    proxy_hide_header Referrer-Policy;
    add_header Referrer-Policy "strict-origin" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;  # add_header ici annule ceux du bloc parent
    proxy_pass http://resco_app;
}
# Page « merci » de la version intégrable : la réservation y est retrouvée par un jeton signé valable 10 minutes,
# dans l'adresse (/integre/merci/?r=…). Quand la confirmation par e-mail est exigée (EF-27), cette page « Vérifiez
# votre boîte e-mail » montre l'adresse de la famille et propose un nouvel envoi : même traitement que les autres
# adresses à jeton (journal d'erreurs « crit », « referrer » réduit à l'origine).
location ~ ^/integre/merci/ {
    limit_req zone=resco_global burst=60 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    proxy_hide_header Referrer-Policy;
    add_header Referrer-Policy "strict-origin" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;  # add_header ici annule ceux du bloc parent
    proxy_pass http://resco_app;
}

# Abonnement d'agenda d'un professeur pour Outlook (/calendrier/<jeton>.ics) : lu par Outlook ou Exchange, sans
# connexion. Même traitement que les autres adresses à jeton (journal d'erreurs « crit », « referrer » réduit à
# l'origine).
location ~ ^/calendrier/ {
    limit_req zone=resco_global burst=60 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    proxy_hide_header Referrer-Policy;
    add_header Referrer-Policy "strict-origin" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;  # add_header ici annule ceux du bloc parent
    proxy_pass http://resco_app;
}

# --- Pages sensibles : limitation de débit renforcée sur les envois de formulaires (POST) ---------------
# Connexion des agents, double authentification, mot de passe oublié : 30 envois par minute et par adresse
# (rafale de 20). La limite fine (échecs par adresse, par compte et par appareil, fenêtre de 10 minutes) est faite par
# l'application.
# Journal d'erreurs « crit » : comme tout l'espace de gestion (plus bas), l'adresse de retour après connexion (« next »)
# peut citer une recherche d'agent.
location ~ ^/gestion/(connexion|double-authentification|mot-de-passe-oublie) {
    limit_req zone=resco_global     burst=60 nodelay;
    limit_req zone=resco_connexion  burst=20 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    proxy_pass http://resco_app;
}

# Réservation (page autonome et version intégrée) : 20 envois par minute et par adresse (rafale de 10).
# Un établissement scolaire derrière une seule adresse publique reste très en dessous.
location ~ ^/(integre/)?professeur/[0-9]+/reserver/ {
    limit_req zone=resco_global      burst=60 nodelay;
    limit_req zone=resco_reservation burst=10 nodelay;
    proxy_pass http://resco_app;
}

# --- Espace de gestion (agents) : journal d'erreurs « crit » (SRV-06) ----------------------------------------------------
# Les recherches des agents passent dans l'adresse (nom d'élève, adresse e-mail : /gestion/reservations?q=…, recherche
# des réservations à annuler…). Quand l'application est lente ou arrêtée, nginx citerait cette adresse en clair dans le
# journal d'erreurs, gardé environ quinze jours. Comme pour les adresses à jeton, ce journal ne garde ici que le niveau
# « crit » : une panne reste visible dans le journal d'accès (statut 502 ou 503), dans celui de gunicorn, et par les
# pages publiques. Emplacement par PRÉFIXE simple, sans « ^~ » : les emplacements « regex » ci-dessus (connexion, adresses
# à jeton, avec leurs limites de débit propres) restent prioritaires pour les adresses qu'ils couvrent.
location /gestion/ {
    limit_req zone=resco_global burst=60 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    proxy_pass http://resco_app;
}
# Même règle pour « /gestion » sans barre finale, et pour la feuille de style des couleurs des professeurs : chargée par
# l'agenda des agents, sa requête porte en « referrer » l'adresse de la page, recherche comprise (la page de gestion
# garde son « referrer » complet : l'application s'en sert pour ramener l'agent à sa page après une reconnexion).
location = /gestion {
    limit_req zone=resco_global burst=60 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    proxy_pass http://resco_app;
}
location = /couleurs-professeurs.css {
    limit_req zone=resco_global burst=60 nodelay;
    error_log /var/log/nginx/resco-error.log crit;
    proxy_pass http://resco_app;
}

# --- Tout le reste : l'application ----------------------------------------------------------------------------------------------
location / {
    limit_req zone=resco_global burst=60 nodelay;
    proxy_pass http://resco_app;
}
