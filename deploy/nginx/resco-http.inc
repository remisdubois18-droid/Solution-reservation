# =============================================================================
# Rendevo — définitions nginx communes (niveau « http »).
#
# Installé dans /etc/nginx/snippets/resco-http.inc et inclus EN TÊTE de
# /etc/nginx/sites-available/resco (voir resco.conf ou resco-frontal.conf). Ne contient aucun
# réglage propre au serveur : tout ce qu'il faut adapter (nom de domaine, certificat, adresses
# autorisées pour /sante) est dans resco.conf.
# =============================================================================

# --- 1. Masquage des jetons dans les journaux d'accès (RGPD, ENF-04) -----------------------------------
# L'adresse /rendez-vous/<jeton>/ donne accès à un rendez-vous : elle ne doit pas rester en clair dans
# les journaux (lus par des administrateurs, copiés, sauvegardés). Même précaution pour les liens de
# réinitialisation de mot de passe et d'invitation des agents, et d'activation des comptes de l'annuaire
# (/gestion/connexion-annuaire/activation/…) et des comptes Microsoft (/gestion/connexion-oidc/activation/…) ; le
# code d'autorisation du retour de Microsoft (/gestion/connexion-oidc/retour?code=…) est masqué avec les autres
# paramètres de l'espace agents ; le jeton signé de la page « merci » de la version intégrable
# (/integre/merci/?r=…) est masqué avec tous ses paramètres, comme celui de l'abonnement d'agenda d'un professeur
# pour Outlook (/calendrier/<jeton>.ics). Le jeton est remplacé par ***. Toute nouvelle
# adresse à jeton doit être ajoutée ici ET dans core/logging.py (core/tests/test_masquage_jetons.py le vérifie).
# Les pages fixes (/rendez-vous/deplacer/, /rendez-vous/annuler/…) ne sont pas touchées : un jeton fait
# 43 caractères, on ne masque que les segments d'au moins 20 caractères.
map $request_uri $resco_uri_masque {
    # (les expressions contenant des accolades doivent être entre guillemets pour nginx)
    "~^(?<rv_debut>/rendez-vous/)[^/?]{20,}(?<rv_fin>.*)$"
        "${rv_debut}***${rv_fin}";
    "~^(?<mdp_debut>/gestion/(?:reinitialisation|invitation|connexion-annuaire/activation|connexion-oidc/activation)/)[^/?]+/[^/?]+(?<mdp_fin>.*)$"
        "${mdp_debut}***/***${mdp_fin}";
    # Abonnement d'agenda d'un professeur pour Outlook (/calendrier/<jeton>.ics) : le jeton donne ses rendez-vous.
    "~^(?<cal_debut>/calendrier/)[^/?]{20,}(?<cal_fin>.*)$"
        "${cal_debut}***${cal_fin}";
    # Espace agents : la chaîne de requête contient les recherches (noms, prénoms, e-mails d'élèves). On garde le
    # chemin, on masque les paramètres. (La première expression qui correspond l'emporte : celle-ci vient après
    # les deux précédentes, qui masquent aussi les jetons.)
    "~^(?<g_debut>/gestion/[^?]*)\?.*$"
        "${g_debut}?***";
    # Page « merci » de la version intégrable : jeton signé de la réservation dans les paramètres (?r=…).
    "~^(?<m_debut>/integre/merci/[^?]*)\?.*$"
        "${m_debut}?***";
    default $request_uri;
}

# Format du journal d'accès. Règles : jamais $request (il contient le jeton) ni $request_uri BRUT (la table ci-dessus
# le masque avant de l'écrire : jeton des liens, paramètres de recherche de l'espace agents), jamais
# $http_referer, jamais $request_body (corps des formulaires : noms d'enfants, e-mails…).
log_format resco_masque '$remote_addr [$time_iso8601] "$request_method $resco_uri_masque $server_protocol" '
                        '$status $body_bytes_sent "$http_user_agent" rt=$request_time';

# --- 2. Limitation de débit (complète celle de l'application, qui reste la référence) ----------------------
# Clé = adresse IP du visiteur (réelle : voir real_ip dans resco-frontal.conf si un frontal est devant nginx).
# Pour les zones « _post », seules les requêtes POST sont comptées (une clé vide n'est pas limitée) :
# consulter une page n'épuise pas le quota de connexion.
# Clé de limitation : l'adresse IPv4, ou le préfixe /64 d'une adresse IPv6 (un /64 est le minimum attribué à un
# abonné ; sans regroupement, changer d'adresse à chaque requête contournerait toute limite).
map $remote_addr $resco_cle_ip {
    "~^(?<p64>[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}):" $p64;
    default $remote_addr;
}
map $request_method $resco_cle_post {
    POST    $resco_cle_ip;
    default "";
}
limit_req_zone $resco_cle_ip       zone=resco_global:10m rate=20r/s;
# Connexion des agents : 30 envois par minute et par adresse (constat d'audit AUT-03 ; 10 auparavant). Une connexion
# demande deux envois (mot de passe, puis code) : à 10 par minute, une dizaine d'agents arrivant ensemble derrière la
# même adresse publique (mairie, conservatoire) recevaient des refus. Cette zone ne fait que freiner un débit
# anormal : l'application compte les ÉCHECS par adresse, par compte et par appareil (accounts/ip_limits.py).
limit_req_zone $resco_cle_post     zone=resco_connexion:10m rate=30r/m;
limit_req_zone $resco_cle_post     zone=resco_reservation:10m rate=20r/m;
limit_conn_zone $resco_cle_ip zone=resco_conn:10m;
limit_req_status 429;
limit_conn_status 429;
# Refus (429) écrits au niveau « notice », sous le niveau « warn » du journal d'erreurs (resco-locations.inc) : ils n'y
# figurent donc pas, car la ligne citerait la requête complète, jeton compris (limite n° 6 de mesures.md). Ils restent
# visibles dans le journal d'accès (statut 429, jeton masqué). Pour les voir le temps d'un diagnostic, passez
# temporairement le journal d'erreurs au niveau « notice ».
limit_req_log_level notice;
limit_conn_log_level notice;

# --- 3. Application (gunicorn, uniquement sur la boucle locale) -----------------------------------------------
# Pas de « keepalive » vers gunicorn : ses processus « sync » ferment la connexion après chaque réponse.
upstream resco_app {
    server 127.0.0.1:8000;
}
