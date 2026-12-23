# Signaler une faille de sécurité

Rendevo traite des données de mineurs et il est ouvert sur Internet. Si vous pensez avoir trouvé une faille de
sécurité (accès à des données d'autrui, contournement de la connexion ou de la double authentification, injection,
fuite d'un jeton…), merci de la signaler **discrètement**.

## Où écrire

1. **N'ouvrez pas de ticket public** et ne publiez rien tant que la faille n'est pas corrigée et la correction
   installée.
2. Écrivez à l'adresse publiée par le site lui-même, dans le champ `Contact` de :

   ```
   https://<nom du site>/.well-known/security.txt
   ```

   Cette adresse est choisie par la collectivité qui exploite le site (en général sa DSI ou son RSSI). Le fichier
   indique aussi, dans le champ `Expires`, jusqu'à quand elle est valable.
3. Si le site ne publie pas encore ce fichier, ou si la date est passée : écrivez au RSSI de la collectivité qui
   exploite le site. Pour les personnes qui ont accès à ce dépôt (DSI, mainteneurs), ses coordonnées sont dans
   [`docs/exploitation/incident.md`](docs/exploitation/incident.md), §0.

## Que mettre dans le message

- l'adresse (la page) concernée et, si vous la connaissez, la version de Rendevo (fichier `VERSION` de
  l'installation) ;
- les étapes pour reproduire, et ce que la faille permet d'obtenir ;
- **aucune donnée personnelle réelle** : si vous avez vu par accident les coordonnées d'une famille ou d'un agent,
  dites-le sans les recopier, et ne les conservez pas.

Pendant vos essais : n'accédez pas aux données d'autrui au-delà du strict nécessaire pour montrer la faille, ne
modifiez et ne supprimez rien, et n'essayez pas de rendre le service indisponible (envoi massif de requêtes).

## Ce qui se passe ensuite

Le message est traité comme un incident de sécurité, selon
[`docs/exploitation/incident.md`](docs/exploitation/incident.md) (RSSI et délégué à la protection des données
prévenus si des données personnelles ont pu être exposées). Une correction est livrée sous la forme d'une nouvelle
version de Rendevo, installée comme toute mise à jour
([`docs/exploitation/mise-a-jour.md`](docs/exploitation/mise-a-jour.md)) ; la ligne correspondante du
[`CHANGELOG.md`](CHANGELOG.md) figure dans la rubrique « Sécurité ». Installez toujours la dernière version publiée.

## Pour l'exploitant : publier l'adresse de signalement

Le fichier `/.well-known/security.txt` est servi par nginx (`deploy/nginx/resco-locations.inc`) à partir de
`/etc/nginx/snippets/resco-security.txt`. Rien n'est publié tant que la collectivité n'a pas choisi l'adresse : le
site répond 404.

- **À l'installation** : l'assistant (`./deploy/assistant.sh`) demande l'adresse (`SIGNALEMENT_CONTACT` : une adresse
  e-mail, ou une adresse `https://` d'un formulaire) et sa date de validité (`SIGNALEMENT_EXPIRATION`, au format
  AAAA-MM-JJ, à moins d'un an : recommandation de la RFC 9116, pour qu'une adresse oubliée ne reste pas publiée).
- **Plus tard, ou pour repousser la date** : `./deploy/regler-ouverture.sh` repose la question, avec les valeurs en
  place entre crochets. Le bilan de l'assistant signale une adresse absente (remarque), valable moins de 30 jours
  (remarque) ou périmée (échec).
- **Vérifier** : `curl -s https://<nom du site>/.well-known/security.txt`.

Les mises à jour ne remplacent jamais ce fichier, et nginx le relit à chaque demande : aucun rechargement à prévoir.
