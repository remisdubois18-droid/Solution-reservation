# =============================================================================
# Rendevo — réseaux de la supervision autorisés à lire /sante (contrôle de santé).
#
# Installé dans /etc/nginx/snippets/resco-supervision.inc et inclus dans le bloc « location = /sante » de
# resco-locations.inc. CE FICHIER EST LE VÔTRE : l'installation et les mises à jour le créent s'il manque, mais ne le
# remplacent jamais. Le serveur lui-même (127.0.0.1 et ::1) est toujours autorisé ; tout le reste est refusé.
#
# Une ligne par réseau ou adresse de la supervision de la DSI, par exemple :
#     allow 192.0.2.0/24;
# L'assistant d'installation y écrit les réseaux donnés à la question « RESEAU_SUPERVISION ».
# Après une modification :  nginx -t && systemctl reload nginx
# =============================================================================
