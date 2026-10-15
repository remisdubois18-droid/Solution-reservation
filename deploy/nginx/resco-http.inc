# =============================================================================
# PRJ-RESCO — définitions nginx communes (niveau « http »).
#
# Installé dans /etc/nginx/snippets/resco-http.inc et inclus EN TÊTE de
# /etc/nginx/sites-available/resco (voir resco.conf ou resco-frontal.conf). Ne contient aucun
# réglage propre au serveur : tout ce qu'il faut adapter (nom de domaine, certificat, adresses
# autorisées pour /sante) est dans resco.conf.
# =============================================================================

# --- 1. Masquage des jetons dans les journaux d'accès (RGPD, ENF-04) -----------------------------------
# L'adresse /rendez-vous/<jeton>/ donne accès à un rendez-vous : elle ne doit pas rester en clair dans
# les journaux (lus par des administrateurs, copiés, sauvegardés). Même précaution pour les liens de
# réinitialisation de mot de passe et d'invitation des agents. Le jeton est remplacé par ***.
# Les pages fixes (/rendez-vous/deplacer/, /rendez-vous/annuler/…) ne sont pas touchées : un jeton fait
# 43 caractères, on ne masque que les segments d'au moins 20 caractères.
map $request_uri $resco_uri_masque {
    # (les expressions contenant des accolades doivent être entre guillemets pour nginx)
    "~^(?<rv_debut>/rendez-vous/)[^/?]{20,}(?<rv_fin>.*)$"
        "${rv_debut}***${rv_fin}";
    "~^(?<mdp_debut>/gestion/(?:reinitialisation|invitation)/)[^/?]+/[^/?]+(?<mdp_fin>.*)$"
        "${mdp_debut}***/***${mdp_fin}";
    default $request_uri;
}

# Format du journal d'accès. Règles : jamais $request ni $request_uri (ils contiennent le jeton), jamais
# $http_referer, jamais $request_body (corps des formulaires : noms d'enfants, e-mails…).
log_format resco_masque '$remote_addr [$time_iso8601] "$request_method $resco_uri_masque $server_protocol" '
                        '$status $body_bytes_sent "$http_user_agent" rt=$request_time';

# --- 2. Limitation de débit (complète celle de l'application, qui reste la référence) ----------------------
# Clé = adresse IP du visiteur (réelle : voir real_ip dans resco-frontal.conf si un frontal est devant nginx).
# Pour les zones « _post », seules les requêtes POST sont comptées (une clé vide n'est pas limitée) :
# consulter une page n'épuise pas le quota de connexion.
map $request_method $resco_cle_post {
    POST    $binary_remote_addr;
    default "";
}
limit_req_zone $binary_remote_addr zone=resco_global:10m rate=20r/s;
limit_req_zone $resco_cle_post     zone=resco_connexion:10m rate=10r/m;
limit_req_zone $resco_cle_post     zone=resco_reservation:10m rate=20r/m;
limit_conn_zone $binary_remote_addr zone=resco_conn:10m;
limit_req_status 429;
limit_conn_status 429;
limit_req_log_level warn;

# --- 3. Application (gunicorn, uniquement sur la boucle locale) -----------------------------------------------
# Pas de « keepalive » vers gunicorn : ses processus « sync » ferment la connexion après chaque réponse.
upstream resco_app {
    server 127.0.0.1:8000;
}
