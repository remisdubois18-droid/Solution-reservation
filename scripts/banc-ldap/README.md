# Banc d'essai OpenLDAP (tests de la connexion annuaire)

Un **vrai serveur OpenLDAP** (`slapd`) lancé à la demande, sans privilège, pour tester
la connexion LDAP de PRJ-RESCO contre un serveur réel plutôt que contre des simulations.
Tout vit dans un seul dossier (`.etat/`, ignoré par git) ; le serveur n'écoute que sur
`127.0.0.1`. **Test uniquement** : mots de passe publics, certificats jetables.

Rôle dans la stratégie de tests : couche 2 de la section 15.2 de
`docs/cadrage/05-connexion-annuaire.md`. Les tests Python qui l'utilisent sont dans
`accounts/tests/test_directory_banc.py` : ils sont ignorés si le banc ne tourne pas,
**sauf avec `RESCO_BANC_REQUIS=1`** (intégration continue), qui transforme l'absence du banc en échec.

## Installation (une fois, en root, hors de ces scripts)

```bash
echo "slapd slapd/no_configuration boolean true" | debconf-set-selections   # pas d'annuaire système, pas de question
DEBIAN_FRONTEND=noninteractive apt-get install -y slapd ldap-utils openssl
```

Vérifié sur Ubuntu 24.04 (OpenLDAP 2.6.10, TLS par GnuTLS), proxy d'entreprise compris. Debian 13
fournit OpenLDAP 2.6.x avec les mêmes chemins : **non essayé sur Debian 13** (à rejouer dans le conteneur de la CI).
Si un service `slapd` système démarre malgré tout : `systemctl disable --now slapd`.

## Utilisation

Depuis ce dossier (`scripts/banc-ldap/`) :

| Commande | Effet |
|---|---|
| `./start.sh` | Démarre (≈ 1 s ; ≈ 3 s la toute première fois : génération des certificats). Idempotent : si déjà démarré, le dit et sort avec 0. |
| `./start.sh --reset` | Remet l'annuaire à neuf (efface config et données ; garde les certificats). À lancer avant une suite de tests, et après une mise à jour de ces scripts (nouveaux comptes). |
| `LDAP_FIXTURE_MODE=permissif ./start.sh` | Mode de liaison alternatif (voir plus bas). Valeurs : `defaut` (si absent), `permissif`, `durci`. |
| `LDAP_FIXTURE_CERT=sans-san ./start.sh` | Le serveur présente le certificat **sans SAN** (voir « Certificat sans SAN »). Valeurs : `normal` (si absent), `sans-san`. |
| `./stop.sh` | Arrêt propre (SIGTERM ; même si le serveur est suspendu). Idempotent. |
| `./stop.sh --purge` | Arrête et supprime tout `.etat/` (refuse si le marqueur du banc est absent). |
| `./selftest.sh` | 54 vérifications sur le serveur réel (55 en mode `permissif`, 9 avec le certificat sans SAN ; ≈ 5 s). Exécutable en documentation du comportement. |

Variables : `LDAP_FIXTURE_ETAT` (dossier d'état), `LDAP_FIXTURE_PORT_LDAP` (3389), `LDAP_FIXTURE_PORT_LDAPS` (3636),
`LDAP_FIXTURE_MODE`, `LDAP_FIXTURE_CERT`. Le mode et le certificat ne sont jamais mémorisés d'un démarrage à l'autre ;
les changer exige `stop.sh` puis `start.sh`.
Plusieurs bancs peuvent tourner en parallèle avec des dossiers et ports différents. Exécution
vérifiée en utilisateur non-root (uid 65534). Le binaire `slapd` est copié dans `.etat/bin/` pour échapper
au profil AppArmor de Debian (qui limite `/usr/sbin/slapd` à `/etc/ldap`, `/var/lib/ldap`, `/var/tmp` ; non
vérifiable dans le conteneur de développement où AppArmor est inactif : si `start.sh` échoue avec `apparmor="DENIED"` dans
`dmesg`, mettre le profil en `aa-complain`).

## Connexion

| | |
|---|---|
| Clair + StartTLS | `ldap://127.0.0.1:3389` |
| LDAPS | `ldaps://127.0.0.1:3636` (certificat serveur : SAN `localhost`, `127.0.0.1`, `::1`) |
| Autorité de certification | `.etat/certs/ca.pem` (RSA 3072, 10 ans). `.etat/certs/faux-ca.pem` : autre CA, pour prouver qu'un certificat non reconnu est refusé |
| Certificat sans SAN | `.etat/certs/serveur-sans-san.pem` et `.key` : `CN=localhost` seul, signé par `ca.pem` (voir plus bas) |
| Base / agents | `dc=resco,dc=test` / `ou=people,dc=resco,dc=test` |
| Compte de service | `cn=svc-resco,ou=services,dc=resco,dc=test` / `Svc-Resco-Test-1` (recherche seule) |
| Administrateur (pour modifier l'annuaire dans les tests) | `cn=admin,dc=resco,dc=test` / `Admin-Test-1` |
| Journal du serveur | `.etat/slapd.log` (chaque `BIND dn=...` y figure : permet de prouver qu'**aucune liaison** n'a eu lieu) |

Comptes, mots de passe et cas qu'ils couvrent : **`users.md`**. Journal : niveau `stats`.
Pour les outils `ldap*` : `export LDAPCONF=$PWD/.etat/ldap.conf` (CA + vérification du certificat obligatoire).

### Réglages de l'application pour ce banc

Dans un fichier d'environnement de développement (jamais en production), `<banc>` étant le chemin
absolu de ce dossier :

```
RESCO_LDAP_URI=ldaps://localhost:3636
RESCO_LDAP_CA_FILE=<banc>/.etat/certs/ca.pem
RESCO_LDAP_BIND_DN=cn=svc-resco,ou=services,dc=resco,dc=test
RESCO_LDAP_BIND_PASSWORD=Svc-Resco-Test-1
RESCO_LDAP_BASE_DN=ou=people,dc=resco,dc=test
RESCO_LDAP_USER_FILTER=(&(objectClass=person)(memberOf=cn=resco-agents,ou=groups,dc=resco,dc=test))
RESCO_LDAP_LOGIN_ATTRIBUTE=mail
RESCO_LDAP_AD_LOCKOUT_THRESHOLD=0
RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=0
```

L'application désigne le serveur par le **nom** `localhost` (et non `127.0.0.1`) : le contrôle de nom de
`ldap3` ignore les SAN de type adresse IP (piège P9 de la conception).

## Comportements réels observés (OpenLDAP 2.6.10, `selftest.sh`)

| Cas | Résultat |
|---|---|
| Bon / mauvais mot de passe | 0 / 49 (`Invalid credentials`) |
| Compte désactivé, verrouillé, inconnu, mauvais mot de passe | **tous 49, sans détail** (AD ajoute un sous-code dans le message : `data 52e/533/775`, non reproduit ici) |
| **DN + mot de passe vide**, mode `defaut` | **53** `unauthenticated bind (DN with no password) disallowed` |
| idem, mode `permissif` (`olcAllows: bind_anon_dn`) | **0, mais identité = `anonymous`** : le piège. Le serveur « accepte » sans authentifier ; seule une vérification applicative préalable protège |
| Liaison anonyme (DN vide, mot de passe vide) | 0 en `defaut`/`permissif` ; **48** en `durci` (`olcDisallows: bind_anon`, qui interdit aussi la lecture anonyme du rootDSE) |
| DN vide + mot de passe non vide | 49 dans tous les modes |
| Recherche sans authentification | 53 `authentication required` (`olcRequires: authc`) |
| Compte de service | lit `ou=people`/`ou=groups`, jamais `userPassword` ; écriture → 50 ; `ou=policies` → 32 (inexistant pour lui) |
| Verrouillage annuaire | 5 échecs → verrouillé 30 s ; **même le bon mot de passe est alors refusé (49)**. Déverrouillage : supprimer `pwdAccountLockedTime` et `pwdFailureTime` avec `ldapmodify -e relax` |
| Mot de passe avec accents (`elefevre`) | accepté en UTF-8 ; **la forme NFD des mêmes lettres est refusée** (le serveur compare des octets) : l'application transmet les octets UTF-8 tels que saisis, **sans aucune normalisation** (ni NFC, ni SASLprep ; Windows n'en fait pas non plus) |
| Mot de passe avec `²` et espace insécable (`pspecial`) | accepté en octets UTF-8 exacts ; refusé (49) si `²` devient `2`, si l'espace insécable devient une espace ordinaire, ou sous la forme que produit SASLprep (`Mot22passe Test-2026`) |
| `entryUUID` | conservé par un renommage de l'entrée (DN/uid/mail changés), **différent** après suppression + recréation : identifiant immuable fiable |
| Référence (`ou=externe`) | renvoyée comme « search reference » en recherche sous `dc=resco,dc=test` ; à ignorer (ldap3 : type `searchResRef` dans `response`) |
| LDAPS / StartTLS avec la bonne CA | OK (TLS 1.3 négocié ; le serveur refuse TLS 1.0 et 1.1, accepte 1.2) |
| Avec une autre CA, ou le magasin système | **refusé** (`Can't contact LDAP server` / `-11`). `TLS_REQCERT=never` accepte tout : à proscrire |
| Certificat sans SAN (`CN=localhost` seul) | chaîne valide ; **accepté** pour `localhost` par `openssl s_client`, par `ldap3` et par le module `ssl` de Python avec ses réglages par défaut (repli sur le CN) ; refusé par les outils `ldap*` (adresse 127.0.0.1) et par Python avec `hostname_checks_common_name = False` |
| Serveur suspendu (`kill -STOP`) | le client attend indéfiniment : `ldapwhoami` 124 sous `timeout 3` ; ldap3 `LDAPSocketReceiveError` après `receive_timeout` |

Côté **ldap3 2.9.1** (vérifié) : un mot de passe vide ou `None` lève `LDAPPasswordIsMandatoryError` avant tout envoi
(ne pas s'y fier seul : tester soi-même) ; un mot de passe passé en `str` subit **SASLprep** (`²` devient `2`, l'espace
insécable une espace ordinaire) : avec `pspecial`, la version `str` est refusée (49) et la version **octets** acceptée
(piège P1) ; la connexion LDAPS vers `localhost` fonctionne avec `Tls(validate=CERT_REQUIRED, ca_certs_file=...)` ;
le contexte SSL strict par défaut de Python 3.13 accepte aussi la CA de test (extensions `basicConstraints` critique,
`keyUsage`, SKI/AKI présentes) ; un certificat **sans SAN** est accepté (repli sur le CN, piège P17) ;
`objectGUID` est rendu `{f31915d1-…}` grâce à l'OID d'AD.

**Piège outils `ldap*` (libldap)** : avec `localhost`, libldap remplace le nom par le résultat d'un DNS inverse
(ici `vm`), absent du certificat, et refuse TLS. Les scripts utilisent donc `127.0.0.1` (vérifié via le SAN IP).
Ne concerne pas ldap3.

## Certificat sans SAN

`start.sh` génère toujours, en plus du certificat normal, `.etat/certs/serveur-sans-san.pem` (et sa clé) :
mêmes extensions, même autorité, mais **aucun `subjectAltName`**, seulement `CN=localhost`. Il sert à prouver
que l'application fait elle-même le contrôle du SAN (piège P17) : `ldap3` l'accepte, `accounts/directory.py`
doit le refuser (`unavailable`, cause `tls_hostname`) **avant toute liaison** (aucun `BIND` de l'agent dans
`slapd.log`). Deux façons de le présenter :

1. **Un second banc** qui le présente, à côté du banc principal (dossier et ports distincts ; son autorité est
   **la sienne** : `<dossier>/certs/ca.pem`) :

   ```bash
   export LDAP_FIXTURE_ETAT=$PWD/.etat-sans-san LDAP_FIXTURE_PORT_LDAP=3390 LDAP_FIXTURE_PORT_LDAPS=3637
   LDAP_FIXTURE_CERT=sans-san ./start.sh    # application : ldaps://localhost:3637, CA .etat-sans-san/certs/ca.pem
   ./selftest.sh                            # contrôles propres à ce certificat (9)
   ./stop.sh --purge
   ```

   Avec ce certificat, les outils `ldap*` refusent TLS : l'annuaire est chargé en clair (boucle locale)
   et `selftest.sh` ne joue que les contrôles TLS de ce certificat.
2. **Un petit serveur TLS** lancé par le test lui-même (module `ssl` de Python) avec
   `.etat/certs/serveur-sans-san.pem` et `.key` du banc principal, autorité `.etat/certs/ca.pem` :
   suffisant, car le refus doit intervenir juste après la poignée de main, avant tout échange LDAP.

## Modes de liaison

`defaut` : réglages standard d'OpenLDAP. `permissif` : imite les serveurs qui acceptent DN + mot de passe vide
(l'application **doit** refuser avant d'envoyer ; Active Directory est réputé se comporter ainsi, à confirmer par la DSI).
`durci` : `olcDisallows: bind_anon`, la réponse à « comment l'interdire ». Changer de mode exige `stop.sh` puis `start.sh`.

## Recettes pour simuler des événements (administrateur `cn=admin,dc=resco,dc=test`)

```bash
export LDAPCONF=$PWD/.etat/ldap.conf ; H=ldaps://127.0.0.1:3636 ; A="-x -H $H -D cn=admin,dc=resco,dc=test -w Admin-Test-1"
# Désactiver un agent (comme AD : drapeau + refus de liaison)
ldapmodify $A <<'EOF'
dn: uid=cdurand,ou=people,dc=resco,dc=test
changetype: modify
replace: userAccountControl
userAccountControl: 514
-
add: pwdAccountLockedTime
pwdAccountLockedTime: 000001010000Z
EOF
# Changer son e-mail / le retirer d'un groupe / supprimer puis recréer (nouvel entryUUID) : ldapmodify, ldapdelete, ldapadd classiques
# Panne ou lenteur de l'annuaire :
kill -STOP $(cat .etat/slapd.pid)    # le serveur se fige (timeouts)   ...   kill -CONT $(cat .etat/slapd.pid)
./stop.sh                            # serveur injoignable (connexion refusée)
```

Un test qui modifie l'annuaire le remet dans son état initial (ou lance `./start.sh --reset` à la fin) :
le banc est partagé par tous les tests qui l'utilisent.

## Ce que ce banc NE reproduit PAS d'Active Directory, et comment le couvrir

| Différence | Couverture prévue |
|---|---|
| Attributs AD natifs | **Simulés** sur le vrai serveur (classe `adSimPerson`, OID d'AD pour `sAMAccountName`, `userPrincipalName`, `userAccountControl`, `objectGUID`), donc l'attribut de recherche configurable est testé pour de bon. La valeur de `objectGUID` est fixe ; `entryUUID` joue l'identifiant immuable OpenLDAP |
| `userAccountControl` et verrou | Le drapeau est une simple donnée (514 = désactivé) ; le refus de liaison vient du module `ppolicy`. Décodage des bits (0x2 désactivé, 0x10000 sans expiration…) et `lockoutTime` : **tests unitaires** sur des valeurs fabriquées |
| Codes d'échec détaillés (`data 52e/533/775/532…`) | OpenLDAP renvoie 49 sans détail : **tests unitaires** avec des messages AD fabriqués, cas « refus clair + événement de sécurité » |
| Groupes imbriqués (`memberOf:1.2.840.113556.1.4.1941:=`), groupe principal (absent de `memberOf`) | Non géré par OpenLDAP (le compte `nimbrique` montre la limite du `memberOf` direct) : **tests unitaires** avec un faux annuaire qui répond comme AD ; décider côté produit si l'imbrication est supportée |
| `objectGUID` binaire réel (ordre d'octets mixte) | Tests unitaires de la conversion avec des octets AD connus |
| Pagination (limite 1000), références vers d'autres partitions (DNS, Configuration), Catalogue global (3268/3269) | Une référence est simulée ici ; pagination et partitions : tests unitaires |
| DN avec virgule échappée (`CN=Durand\, Camille`), RDN en `CN=`, liaison par `user@domaine` | Ici le RDN est `uid=` : tests unitaires sur l'échappement ; la liaison UPN ne peut se tester que sur AD |
| Signature LDAP / liaison de canal imposées par la politique du domaine | Hors banc : à vérifier lors de la recette avec la DSI |
| Politique de verrouillage réelle (seuil, durée, réinitialisation, réplication entre contrôleurs) | Ici 5 échecs / 30 s, configurables dans `config.sh` : sert à prouver le bouclier (seuil applicatif < 5) ; valeurs réelles à obtenir de la DSI |

L'annuaire est isolé derrière un seul module, `accounts/directory.py` : ce banc réel sert aux tests
d'intégration, un faux annuaire « façon AD » écrit à la main aux tests unitaires (`accounts/tests/ldap_helpers.py`).
Une recette finale sur le vrai AD de la DSI reste indispensable avant toute ouverture aux agents (section 15.4).

## Fichiers

`config.sh` (constantes, mots de passe) · `start.sh` · `stop.sh` · `selftest.sh` · `users.md` · `.gitignore`.
Aucun autre fichier à garder : certificats, configuration et données sont générés au démarrage dans `.etat/`
(ou `.etat-<nom>/` pour un second banc), ignorés par git. Vérification des scripts : `shellcheck -x scripts/banc-ldap/*.sh`.
