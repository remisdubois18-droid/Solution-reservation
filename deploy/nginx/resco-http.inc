# =============================================================================
# Rendevo — définitions nginx communes (niveau « http »).
#
# Installé dans /etc/nginx/snippets/resco-http.inc et inclus EN TÊTE de
# /etc/nginx/sites-available/resco (voir resco.conf ou resco-frontal.conf). Ne contient aucun
# réglage propre au serveur : tout ce qu'il faut adapter (nom de domaine, certificat, adresses
# autorisées pour /sante) est dans resco.conf.
# =============================================================================

# --- 0. Version de nginx et du système masquée (SRV-08) -----------------------------------------------------------
# Au niveau « http » : vaut pour TOUS les blocs « server », y compris celui du port 80 (redirection vers HTTPS, page
# d'erreur de nginx) qui n'inclut pas resco-locations.inc. Sans cela, les pages d'erreur et l'en-tête « Server » du port
# 80 donnaient la version de nginx et le nom du système, utiles à qui cherche une faille connue. (Ce fichier est inclus
# au niveau « http » : le réglage s'applique aussi aux autres sites de la machine, ce qui est voulu.)
server_tokens off;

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
# nginx écrit l'adresse IPv6 sous forme abrégée : la plus longue suite de groupes nuls devient « :: ». Quand elle tombe
# dans les quatre premiers groupes (préfixe comme 2001:db8:0:0::/64, ou 2001:db8::/64), le préfixe n'est plus écrit en
# toutes lettres : chaque adresse du /64 donnait une clé différente, et la limite ne regroupait plus rien (SRV-09).
# Les lignes ci-dessous rétablissent les quatre groupes du préfixe, selon la place du « :: » (k = nombre de groupes
# écrits avant lui, m = nombre de groupes écrits après ; les groupes nuls sont rendus par « 0 ») ; la première qui
# correspond l'emporte. Résultat identique pour toutes les adresses d'un même /64 (core/tests/test_nginx_durcissement.py le
# vérifie, avec un vrai nginx s'il est installé). Une adresse IPv4 ne contient pas « : » : elle reste sa propre clé.
map $remote_addr $resco_cle_ip {
    # Quatre premiers groupes écrits en toutes lettres (pas de « :: », ou « :: » après le quatrième groupe).
    "~^(?<v6a>[0-9a-fA-F]{1,4}):(?<v6b>[0-9a-fA-F]{1,4}):(?<v6c>[0-9a-fA-F]{1,4}):(?<v6d>[0-9a-fA-F]{1,4}):" "${v6a}:${v6b}:${v6c}:${v6d}";
    # « :: » après le troisième groupe (k = 3, m ≤ 3) : le quatrième groupe est nul.
    "~^(?<v6a>[0-9a-fA-F]{1,4}):(?<v6b>[0-9a-fA-F]{1,4}):(?<v6c>[0-9a-fA-F]{1,4})::" "${v6a}:${v6b}:${v6c}:0";
    # « :: » après le deuxième groupe (k = 2, m ≤ 4) : troisième et quatrième groupes nuls.
    "~^(?<v6a>[0-9a-fA-F]{1,4}):(?<v6b>[0-9a-fA-F]{1,4})::" "${v6a}:${v6b}:0:0";
    # « :: » après le premier groupe, suivi de cinq groupes (k = 1, m = 5) : le quatrième groupe est le premier écrit
    # après « :: ».
    "~^(?<v6a>[0-9a-fA-F]{1,4})::(?<v6h>[0-9a-fA-F]{1,4}):[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}$" "${v6a}:0:0:${v6h}";
    # « :: » après le premier groupe, quatre groupes au plus ensuite (k = 1, m ≤ 4).
    "~^(?<v6a>[0-9a-fA-F]{1,4})::" "${v6a}:0:0:0";
    # Adresse IPv4 écrite à la mode IPv6 (::ffff:a.b.c.d ou ::a.b.c.d, par exemple transmise par un relais à double
    # pile) : sa clé est l'adresse IPv4 elle-même, comme si elle était arrivée en IPv4 (sinon toutes partageraient la
    # clé « 0:0:0:0 » de la dernière ligne, donc une seule limite pour tous les visiteurs).
    "~^::(ffff:)?(?<v6ipv4>[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})$" "${v6ipv4}";
    # « :: » en tête, suivi de six ou de cinq groupes (k = 0, m = 6 ou 5).
    "~^::(?<v6h>[0-9a-fA-F]{1,4}):(?<v6i>[0-9a-fA-F]{1,4}):[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}$" "0:0:${v6h}:${v6i}";
    "~^::(?<v6h>[0-9a-fA-F]{1,4}):[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}$" "0:0:0:${v6h}";
    # « :: » en tête, quatre groupes au plus ensuite (k = 0, m ≤ 4).
    "~^::" "0:0:0:0";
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
