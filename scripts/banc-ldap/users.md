# Comptes de test du banc OpenLDAP

**Mots de passe publics, valables uniquement sur le banc d'essai (127.0.0.1).
Ne jamais les réutiliser ailleurs.** Source de vérité : `config.sh` (tableau `MDP`) ;
`selftest.sh` vérifie que ce fichier est à jour.

Base : `dc=resco,dc=test` — agents : `ou=people,dc=resco,dc=test` — DN d'un agent : `uid=<identifiant>,ou=people,dc=resco,dc=test`.

Chaque agent porte, comme dans Active Directory : `uid`, `mail`, `sAMAccountName` (= uid),
`userPrincipalName` (= `<uid>@resco.local`, volontairement **différent** du `mail`),
`userAccountControl` (512 actif / 514 désactivé), `objectGUID` (16 octets, fixe),
et, calculés par le serveur, `memberOf` et `entryUUID`.

## Agents (`ou=people`)

| Identifiant (`uid`) | Nom affiché | `mail` | Mot de passe | Situation à tester |
|---|---|---|---|---|
| `cdurand` | Camille Durand | camille.durand@resco.test | `Camille-Test-2026` | Agent actif, membre de `resco-agents` : cas nominal |
| `elefevre` | Élodie Lefèvre | elodie.lefevre@resco.test | `Élodie-Été-Çà-2026` | Mot de passe **avec accents** (UTF-8) ; nom en base64 dans le LDIF. La forme NFD des mêmes caractères est refusée (octets différents) : l'application transmet les octets saisis, **sans normalisation** |
| `pdesactive` | Paul Desactive | paul.desactive@resco.test | `Paul-Test-2026` | **Désactivé** : `userAccountControl=514` + verrou permanent côté serveur : la liaison échoue (49) même avec le bon mot de passe |
| `jmartin1` | Jean Martin | jean.martin@resco.test | `Martin1-Test-2026` | **Homonyme** n°1 : même `cn`/`displayName` que `jmartin2` |
| `jmartin2` | Jean Martin | jean.martin2@resco.test | `Martin2-Test-2026` | **Homonyme** n°2 : une recherche par nom renvoie 2 entrées (ambiguïté à refuser) |
| `partage1` | Pierre Partage | agenda.partage@resco.test | `Partage1-Test-2026` | **Même e-mail** que `partage2` : une recherche par `mail` renvoie 2 entrées (ambiguïté à refuser) |
| `partage2` | Sophie Partage | agenda.partage@resco.test | `Partage2-Test-2026` | idem |
| `hgroupe` | Hugo Horsgroupe | hugo.horsgroupe@resco.test | `Hugo-Test-2026` | Actif mais **hors du groupe** `resco-agents` (membre de `resco-autres`) : refus si l'appartenance est exigée |
| `nimbrique` | Nadia Imbriquee | nadia.imbriquee@resco.test | `Nadia-Test-2026` | Membre de `resco-agents` **uniquement par groupe imbriqué** (`resco-musique` ⊂ `resco-agents`) : `memberOf` ne la montre PAS dans `resco-agents` (même limite qu'AD sans règle de chaîne) |
| `aadmin` | Aline Admin | aline.admin@resco.test | `Aline-Test-2026` | **Administratrice fonctionnelle** du service : membre de `resco-admins` et `resco-agents` |
| `vverrou` | Victor Verrou | victor.verrou@resco.test | `Victor-Test-2026` | Compte **réservé aux tests de verrouillage** (5 échecs = verrouillé 30 s côté annuaire) pour ne pas gêner les autres |
| `pspecial` | Pascal Spécial | pascal.special@resco.test | `Mot2²passe Test-2026` | Mot de passe avec **« ² » (U+00B2) et une espace insécable (U+00A0)** entre « passe » et « Test » (en shell : `$'Mot2\xc2\xb2passe\xc2\xa0Test-2026'`). Accepté en octets UTF-8 exacts ; la forme que produirait SASLprep (`Mot22passe Test-2026`, espace ordinaire) est refusée : prouve le piège P1 de bout en bout |

## Comptes techniques

| Compte | DN | Mot de passe | Rôle |
|---|---|---|---|
| Service applicatif (lecture seule) | `cn=svc-resco,ou=services,dc=resco,dc=test` | `Svc-Resco-Test-1` | Recherche dans `ou=people` et `ou=groups` uniquement ; ne lit **jamais** `userPassword` ; aucune écriture (50) ; ne voit pas `ou=policies`/`ou=services` (32). C'est le compte à configurer dans l'application |
| Administrateur de l'annuaire | `cn=admin,dc=resco,dc=test` | `Admin-Test-1` | Pour que les **tests modifient l'annuaire** (désactiver, renommer, supprimer/recréer, déverrouiller) |
| Administrateur de la configuration | `cn=admin,cn=config` | `Config-Test-1` | Réglages du serveur à chaud (rarement utile) |

## Groupes (`ou=groups`, `groupOfNames`)

| Groupe | Membres directs |
|---|---|
| `cn=resco-agents,ou=groups,dc=resco,dc=test` | cdurand, elefevre, pdesactive, jmartin1, jmartin2, partage1, partage2, vverrou, aadmin, pspecial, et le groupe `resco-musique` |
| `cn=resco-musique,ou=groups,dc=resco,dc=test` | nimbrique (sous-groupe de `resco-agents`) |
| `cn=resco-admins,ou=groups,dc=resco,dc=test` | aadmin |
| `cn=resco-autres,ou=groups,dc=resco,dc=test` | hgroupe |

## Entrée particulière

`ou=externe,dc=resco,dc=test` est une entrée **referral** pointant vers `ldap://annuaire-inexistant.invalid`.
Une recherche en sous-arbre depuis `dc=resco,dc=test` renvoie donc une « référence de recherche »
en plus des entrées : le client ne doit pas la suivre (et ldap3 la range dans `response` avec
le type `searchResRef`, à écarter).
