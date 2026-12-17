# Connexion des agents par l'annuaire de la collectivité (LDAP / Active Directory) : conception finale

> **Statut** : conception finale (v2), prête à être implémentée. Date : 16 octobre 2026.
> **Remplace** la conception v1, après trois revues indépendantes (attaque, exploitation, simplicité) dont le traitement
> point par point figure en annexe C.
> **Exigences concernées** : EF-10 (connexion), ENF-01 (indépendance), ENF-04 (sécurité), ENF-06 (RGPD).
> **Lecteurs** : le porteur (non développeur), les agents qui écriront le code, la DSI et le RSSI de la collectivité.
> **Ce document ne modifie aucun autre fichier du dépôt.** Les fichiers touchés par l'implémentation sont listés
> à la section 20.
> **Écarts d'implémentation** : le code final s'écarte de cette conception sur quelques points (budget au N-ième
> essai, disjoncteur, résolution DNS, diagnostic, nginx…), relevés à l'**annexe E**. Là où ils divergent, le code fait
> foi.
> **Version 0.7.0-rc10 : une seule page de connexion.** La page à part « Connexion avec l'annuaire » (mot de passe et
> code en un seul envoi, code vérifié d'abord) est remplacée par la page de connexion commune : mot de passe d'abord
> (refus sans réseau pour un compte inconnu, désactivé, bloqué ou pas encore activé, puis budget d'échecs du compte),
> puis la page du code. Les sections 4.1, 4.2 et 4.4 décrivent l'ancienne page ; le fonctionnement actuel est dans
> [annuaire-ldap.md](../exploitation/annuaire-ldap.md) et le risque qui en découle dans
> [mesures.md](../securite/mesures.md) (limite n° 38).

---

## 0. Décisions et justification

**Écart** : « brief » = écart avec les décisions de départ du chef de projet ; « v1 » = écart avec la conception v1.
**Revue** : A = revue d'attaque, B = revue d'exploitation, C = revue de simplicité (numéros en annexe C).

| Id | Décision finale | Justification | Écart | Revue |
|---|---|---|---|---|
| D1 | `ldap3` 2.9.1 + `pyasn1` (`>=0.6.5,<0.7`), épinglés avec empreintes, **confinés dans `accounts/directory.py`** (import paresseux). Mots de passe transmis **en octets UTF-8**. Serveur en **IPv4 seul**, SNI renseigné, **contrôle du SAN fait par l'application** | Seule bibliothèque qui respecte « rien n'est compilé » (`python-ldap` : archive source seule ; `bonsai` : pas de roue Linux ; `django-auth-ldap` impose son parcours). Réserves : dernière stable en 2021, mainteneur unique, LGPL (comme `psycopg`). Plan de sortie : remplacer un fichier. Les essais ont montré que `ldap3` transforme les mots de passe `str` (SASLprep), essaie toutes les adresses d'un nom (IPv6 d'abord), n'envoie pas de SNI et accepte un certificat sans SAN (repli sur le CN) : chacun est neutralisé | v1 : ajouts (IPv4, SNI, SAN) | A9, A10, B1, B2 |
| D2 | **Fonction absente sans `RESCO_LDAP_URI`** : aucune route (404), aucun lien, texte, clé de `/sante`, ni import de `ldap3`. **9 variables** `RESCO_LDAP_*` (au lieu de 11) ; mot de passe du compte de service jamais en base | Conforme au brief. Les deux variables de verrouillage deviennent deux **faits fournis par la DSI** (seuil et fenêtre d'Active Directory) ; le code en déduit le budget. `TIMEOUT` et `ID_ATTRIBUTE` disparaissent (constante ; identifiant auto-descriptif) | v1 : 11 variables | C20 |
| D3 | Chaque compte a une **source** (`local` ou `ldap`). Colonnes : `auth_source`, `external_id` (auto-descriptif), `ldap_failures`, `ldap_locked_until`. **Quatre contraintes de base** : identifiant unique, identifiant présent si et seulement si source `ldap`, **mot de passe local inutilisable si source `ldap`**, **administrateur = compte local** | Le garde-fou de `set_password` ne suffit pas (UPDATE direct, restauration, ancien code après retour arrière) : la base impose l'invariant, l'échec est fermé | brief : renforcé ; v1 : 2 contraintes de plus | A6, C24 |
| D4 | **TOTP obligatoire pour toutes les sources, aucune dispense**, et **vérifié AVANT toute liaison** pour les comptes annuaire (page dédiée, section 4). Première activation : lien e-mail signé + mot de passe d'annuaire + TOTP | Une liaison simple ne prouve aucun second facteur (dispense impossible). Surtout, vérifier le code avant la liaison supprime à la fois l'**oracle de mots de passe de domaine**, la **pulvérisation** et le **levier de verrouillage** de l'annuaire pour un attaquant sans téléphone, ce que la v1 n'évitait pas (revue A1, structurelle). Coût : une vue, un formulaire et deux gabarits de plus | brief : « sauf option » devient « aucune option » ; v1 : parcours changé (D17 v1 était une question au porteur, tranchée ici) | A1, A5, C8 |
| D5 | **Bouclier** : (1) rien n'atteint l'annuaire sans second facteur ; (2) **budget d'échecs par compte** avec **bail en deux transactions courtes**, comptage **pessimiste** (un mot de passe parti dont le sort est inconnu compte) ; (3) `N = max(1, min(3, S − 2))` et **verrou = W + 5 minutes**, où S et W sont le seuil et la fenêtre d'Active Directory fournis par la DSI | Garantit « jamais plus de N mots de passe faux envoyés à l'annuaire par fenêtre » même avec des requêtes simultanées, un délai, une coupure ou un plantage. Le verrou de ligne tenu pendant le réseau est abandonné (il bloquait les 3 processus partagés avec le site public). Marge de 5 minutes : la v1 était à égalité avec la fenêtre d'AD | brief : mécanisme précisé ; v1 : bail, marge, S/W | A3, A8, B11, C4, C20 |
| D6 | Comptes locaux = secours ; un compte annuaire ne bascule **jamais** sur un mot de passe local ; annuaire indisponible = refus fermé + événement, jamais de 500. **Message unique tant que le code TOTP n'est pas valable ; message précis ensuite** (annuaire en panne, mot de passe refusé, accès suspendu) | Conforme au brief (« refus clair ») : après un code valable, la personne a prouvé son second facteur, un message précis ne renseigne plus un attaquant anonyme. La v1 avait dû tout masquer faute de cette preuve | v1 : message précis après le code | A1, B6 |
| D7 | Comptes pré-créés par l'administrateur ; **pas de création à la première connexion (JIT)** ni de rôles par groupes ; groupe d'admission via `RESCO_LDAP_USER_FILTER` | JIT n'est ni plus simple (rôle, périmètre, habilitation « coordonnées » et professeur associé sont des décisions de l'application) ni plus sûr (une modification de groupe côté DSI deviendrait une attribution d'accès à des données de mineurs). La revue confirme | brief : confirmé | verdict A |
| D8 | Bascule local ↔ annuaire par **deux pages dédiées** réservées à l'administrateur, jamais par le formulaire de compte ; mot de passe rendu inutilisable ou invitation envoyée, sessions (y compris l'étape intermédiaire) fermées, TOTP conservé | Le formulaire de compte écrit des champs choisis (`update_fields`) à partir d'une copie : y mettre la source la réécrirait à chaque modification et créerait des états incohérents (revue A6, C17) | v1 : bascule hors `AccountForm` | A6, C17 |
| D9 | **Liaison sûre** : compte de service obligatoire, `authentication=SIMPLE`, TLS vérifié par le seul fichier d'autorité de la DSI (LDAPS ou StartTLS **avant** toute liaison), SAN DNS exigé, pas de références, `read_only`, délais courts, mot de passe vide refusé avant le réseau, filtre échappé, DN de liaison = DN renvoyé, relecture d'identité, **tout code de résultat non prévu = refus fermé**, **journal interne de `ldap3` interdit**, `repr` de connexion interdit | Neutralise les pièges P1 à P20 (section 3.2), chacun couvert par un test | brief : complété | A9, A12, C14 |
| D10 | **Identifiant immuable obligatoire** (`objectGUID` ou `entryUUID`), mémorisé par l'**administrateur** au rattachement, **et c'est lui qui retrouve l'entrée à chaque connexion** (l'e-mail ne sert qu'au rattachement). Attribut de rattachement : `mail` ou `userPrincipalName`. Le nom de l'entrée est affiché à l'administrateur (non stocké) | Une entrée recréée ou une adresse réattribuée est simplement introuvable : la reprise de compte est impossible sans dépendre de la qualité de `mail` pendant la vie du compte (changement de nom, alias, homonymes). Permet aussi de rattacher un agent dont l'adresse diffère entre l'annuaire et l'application. `sAMAccountName` et `uid` sont écartés : ils ne peuvent pas contenir une adresse e-mail (inertes) | brief : « entrée retrouvée par attribut configurable » devient « retrouvée par identifiant » ; v1 : idem | A4, B9, C24 |
| D11 | **Deux pages de connexion** : la vue et le comportement de la page locale restent **strictement inchangés** (seul un lien d'aide s'y ajoute quand la fonction est activée) ; la page « annuaire » (`/gestion/connexion-annuaire`) demande e-mail, mot de passe d'annuaire **et code** en un seul envoi | L'ordre des preuves (code avant mot de passe) impose une page qui porte les deux. Garder la vue locale intacte supprime tout risque de régression sur les comptes existants et rend inutiles une politique de verrouillage par source, le plancher de durée et la modification de `login_view`. Le nom de la route garde le préfixe `/gestion/connexion` : middleware et nginx s'appliquent sans changement | nouveau | A1, C9 |
| D12 | Compte de service **obligatoire** en v1 ; pas de mode « liaison directe sans compte de service » ; un contrôleur **en lecture seule** ou un **relais** est la forme à proposer à la DSI pour une machine exposée | Seul le compte de service permet la recherche par identifiant et le rattachement vérifié. **Correction** : dans Active Directory, tout compte authentifié lit presque tout : ce qui limite réellement le compte est le pare-feu, l'interdiction d'ouverture de session et l'absence de droit sur les attributs sensibles, pas l'ACL de l'unité d'organisation | v1 : texte de R3 et Q7 corrigé | A7 |
| D13 | **Deux budgets distincts** : les codes TOTP gardent la politique locale existante (`failed_logins`, 5 échecs puis 1, 5, 15, 60 min, **code inchangé**) ; les mots de passe d'annuaire ont leur compteur et leur verrou propres (`ldap_failures`, `ldap_locked_until`) | Un compteur partagé verrouillait 30 min pour une faute de frappe de code, rendait le déblocage ambigu (N − 1) et obligeait à modifier `register_failure`, `mfa_verify` et `lock_minutes_for` | v1 : D13 inversée | B4, C7, A13 |
| D14 | **Pas de plancher de durée** des réponses d'échec. Tout refus survenant avant le code valable exécute l'empreinte factice existante | Le plancher de 0,6 s divisait la capacité du site public par 4 à 6 (3 processus synchrones partagés avec les familles) pour masquer un fait de faible valeur. Sans lui, seul un détenteur du téléphone peut observer une différence de durée | v1 : D18 supprimée | A2, B5, C3 |
| D15 | **Une seule adresse de contrôleur** en v1, IPv4 seul, budget total de 10 s, **résolution DNS bornée** (`/etc/hosts` recommandé, `RES_OPTIONS` dans l'unité systemd), **disjoncteurs par processus en mémoire** (30 s réseau, 1 h compte de service) | Les délais de `ldap3` n'étaient pas bornés (boucle sur toutes les adresses d'un nom, DNS sans délai). La haute disponibilité relève d'un nom DNS à plusieurs adresses ou d'une adresse virtuelle côté DSI. Le disjoncteur en mémoire est remis à zéro au redémarrage, ce qui est voulu après correction du mot de passe de service | v1 : 2 URI supprimées | B1, C5, C6 |
| D16 | **Relecture d'identité** après la liaison de l'agent ; « relecture impossible » (indisponibilité) distinguée de « identifiant différent » | Prouve qu'une liaison « réussie » est authentifiée. Un défaut de droits de lecture ne doit pas être présenté comme un détournement de compte | v1 : séparation | C16 |
| D17 | Configuration fautive = **fonction fermée + avertissement** (Django `check`, `ldap_check`, événement), jamais une erreur de démarrage ; **aucune mémorisation** des problèmes | Une faute de frappe dans une option facultative ne doit pas faire tomber le site public ni bloquer `migrate`. Le fichier d'autorité est testé à chaque tentative (un renouvellement ne demande aucun redémarrage) | v1 : mémorisation supprimée | B14 |
| D18 | **Le rôle administrateur est réservé aux comptes locaux** | Un administrateur voit toutes les coordonnées de mineurs et doit pouvoir se connecter quand l'annuaire tombe. La règle remplace le garde-fou « administrateur local de secours » de la v1 (`check_fallback_admin`, interdiction de changer son propre mode, ordre de verrouillage) par une contrainte de base. `check_admin_guard` reste inchangé. **Remplacée en version 1.1.0** (décision du porteur du projet) : un administrateur peut être relié à l'annuaire ; la contrainte de base est retirée (migration `0035`) et l'application garde au moins un administrateur actif en compte local (`last_local_admin`, `check_admin_guard`) | brief D6 : renforcé ; v1 : simplifié | A5, C19, B18 |
| D19 | **Pas de contrôle périodique automatique des départs** ; remplacé par `ldap_check --comptes` (liste les comptes annuaire dont l'entrée est introuvable), lancé à la main chaque trimestre | Une entrée désactivée, supprimée ou retirée du groupe ne peut plus se lier : le départ est détecté à la connexion suivante. Reste une session ouverte (8 h au plus). La commande manuelle couvre la revue trimestrielle sans minuteur ni cas d'échec supplémentaire | brief : confirmé ; v1 : commande ajoutée | C2 |
| D20 | `/sante` **n'est pas dégradé** par l'annuaire (clé séparée `checks.ldap_incidents_15min`) ; **contrôle actif** par `ldap_check` et un **minuteur systemd facultatif** | Un incident LDAP ne doit pas déclencher l'alerte « site en panne » de `check_http`. Un certificat qui expire un vendredi soir doit être vu avant le lundi | v1 : `degraded` supprimé | B3 |
| D21 | **Calendrier** : le code est écrit maintenant et **livré inactif** avec le reste de l'application (mise à jour du 16/10/2026 : une seule version ; activation seulement après G0) ; **portes de décision** G0 (RSSI, DSI) avant tout déploiement, G1 avant la recette, G2 avant l'ouverture aux agents ; **courrier DSI séparé** de la demande d'hébergement ; procédure de retrait documentée | La demande d'hébergement (ouverture début décembre 2026) ne doit pas être retardée par un flux « VM exposée vers l'annuaire interne ». Le code reste inactif tant que `RESCO_LDAP_URI` est vide | v1 : nouveau | B8, C1 |
| D22 | **Tests** : pas de `MOCK_SYNC` (vérifié peu fiable) ; espions de paramètres + faux annuaire écrit à la main + banc OpenLDAP **obligatoire en CI** ; analyse statique par `ast` | `MOCK_SYNC` compare sans tenir compte de la casse et refuse « ² » même en octets : un test pourrait réussir à tort. Un banc ignoré en silence ne prouve rien | v1 : couches revues | C11, C12, C13, C21 |

---

## 1. Résumé

1. L'agent dispose de **deux modes**, choisis compte par compte par l'administrateur : **local** (comportement actuel, page de
   connexion inchangée) ou **annuaire** (mot de passe de sa session Windows, vérifié par l'annuaire de la collectivité).
2. Pour un compte annuaire, la page « Connexion avec l'annuaire » demande **adresse, mot de passe et code** de
   l'application d'authentification. **Le mot de passe n'est transmis à l'annuaire que si le code est valable.** Un attaquant
   sur Internet, même s'il connaît toutes les adresses, ne peut donc ni deviner des mots de passe de domaine par notre
   intermédiaire, ni verrouiller des comptes dans l'annuaire, ni mettre en difficulté tous les agents annuaire d'un coup.
3. La **première connexion** d'un agent annuaire se fait par un **lien reçu par e-mail** (comme l'invitation d'un compte local) :
   lien + mot de passe d'annuaire + enregistrement du téléphone. Personne ne peut enregistrer son téléphone à la place de l'agent
   avec le seul mot de passe.
4. L'application **ne stocke jamais** le mot de passe d'annuaire. Un compte annuaire n'a aucun mot de passe local utilisable (la
   base l'impose) et ne bascule jamais sur un mot de passe local. L'annuaire en panne = refus clair après le code, jamais d'erreur 500.
5. L'administrateur **crée** les comptes (le professeur est rattaché à son agenda) et **rattache** chacun à son entrée d'annuaire.
   L'application mémorise l'**identifiant immuable** de l'entrée (`objectGUID` ou `entryUUID`) et c'est lui qui retrouve l'entrée à
   chaque connexion : une entrée recréée ou une adresse réattribuée ne peut pas reprendre un compte.
6. **Un seul fichier connaît LDAP** (`accounts/directory.py`) ; OIDC pourra s'ajouter plus tard sans refonte (section 18).
7. **Tout est fermé par défaut** : sans `RESCO_LDAP_URI`, rien ne change (aucune route, aucun texte, `ldap3` n'est même pas importé).
   Aucune variable ne permet le texte clair, l'absence de vérification du certificat ou la dispense de TOTP.
8. Le rôle **administrateur** reste réservé aux comptes locaux (compte de secours si l'annuaire tombe).
9. **Prérequis qui peut tout arrêter** : si la collectivité n'a que Microsoft 365 / Entra ID sans Active Directory local, LDAP est
   impossible (section 19, porte G0). La conception est écrite maintenant, livrée inactive, après l'ouverture.

---

## 2. Objectifs, hors-périmètre, reporté

### 2.1 Objectifs

| # | Objectif | Critère de réussite |
|---|---|---|
| O1 | Un professeur ou un agent se connecte avec le mot de passe de son annuaire | parcours complet testé sur le banc OpenLDAP, puis recette sur l'annuaire de la DSI |
| O2 | Les comptes locaux continuent de fonctionner **à l'identique** | la vue de connexion locale n'est pas modifiée et sa page n'ajoute un lien d'aide que lorsque la fonction est activée ; les tests existants passent **sans modification** (des fichiers de test sont **ajoutés**, jamais réécrits, sauf `administration/tests/admin_helpers.py` qui reçoit une ligne) |
| O3 | Une partie seulement des agents est dans l'annuaire | le mode se choisit compte par compte |
| O4 | **La contribution de l'application aux échecs d'authentification de l'annuaire est limitée** à N par fenêtre d'observation, et un attaquant anonyme n'en provoque aucun | N ≤ seuil d'AD − 2, verrou ≥ fenêtre + 5 min ; aucune liaison sans second facteur. **Ce n'est pas une garantie absolue** : les autres appareils de l'agent (téléphone, messagerie) consomment le même compteur d'AD |
| O5 | Aucune régression de sécurité de la connexion | TOTP obligatoire, journal, limites de débit, messages uniques avant le code : tout reste |
| O6 | Indépendance (budget 0, pérennité) | une dépendance directe ajoutée (+ une indirecte), pure Python, dans l'archive hors ligne ; bibliothèque remplaçable en un fichier |
| O7 | Évolutif | OIDC / SAML ajoutables sans refonte (section 18) |

### 2.2 Hors-périmètre de la v1 (décisions, pas oublis)

- Création automatique de comptes à la première connexion (JIT), synchronisation de l'annuaire, rôles ou périmètres déduits des groupes (D7).
- Dispense de double authentification pour les comptes annuaire (D4).
- LDAP en clair, vérification du certificat désactivable, suivi des références, liaison anonyme (D9).
- Kerberos / SASL / NTLM / authentification intégrée Windows. Seule la liaison simple, dans un canal TLS vérifié.
- Toute écriture dans l'annuaire : changement de mot de passe, déverrouillage, création. Le compte de service est en lecture seule.
- Annuaires autres qu'Active Directory et OpenLDAP (389-DS, FreeIPA : l'identifiant immuable y a une autre forme).
- Forêts à plusieurs domaines, catalogue global (3268/3269), plusieurs bases de recherche.
- Un administrateur de l'application rattaché à l'annuaire (D18).

### 2.3 Reporté (écarté de la v1, avec le déclencheur de reprise)

| Élément écarté | Pourquoi | Déclencheur de reprise |
|---|---|---|
| Plancher de durée des échecs (0,6 s) | coût de capacité du site public supérieur au gain (D14) | une enquête montre que « cette adresse est un compte annuaire » est sensible |
| Événement `ldap_spray_suspected` | la pulvérisation est impossible sans second facteur ; bruit probable (lundi matin après un changement de mot de passe imposé) | la DSI demande une alerte ; sinon le filtre « Verrouillés » de la liste des comptes suffit |
| Colonne `mfa_enrol_until` (fenêtre de 3 jours) | remplacée par le lien e-mail signé, plus fort et sans colonne | — |
| Seconde adresse de contrôleur, mémorisation du dernier contrôleur | +3 s par connexion pendant une panne, cas de test doublés (D15) | la DSI ne peut fournir ni nom à plusieurs adresses ni adresse virtuelle ET une panne de contrôleur gêne réellement |
| Lecture de la politique de verrouillage d'AD par `ldap_check` | jamais fiable (stratégies de mots de passe affinées) ; la DSI fournit S et W | — |
| Variables `RESCO_LDAP_TIMEOUT`, `RESCO_LDAP_ID_ATTRIBUTE` | pièges de configuration (D2) | — |
| État « compte annuaire non rattaché » | impossible à créer, interdit par la base (D3) | — |
| `MOCK_SYNC` de `ldap3` | juge de mots de passe peu fiable (D22) | — |
| Disjoncteur persistant en base, `gunicorn` en `gthread`, `limit_conn` nginx global | sans objet une fois le plancher supprimé et l'accès au réseau réservé aux détenteurs d'un second facteur | une attaque de saturation du site public est observée (traitement général du site, indépendant de LDAP) |
| Contrôle périodique automatique des départs | D19 | plus de 50 comptes annuaire, ou exigence de la DSI |
| Champ « adresse dans l'annuaire » mémorisé par compte | non nécessaire : l'administrateur la saisit au rattachement et seul l'identifiant est conservé | — |
| Rôles ou périmètres pilotés par groupes (SCIM) | D7 | jamais sans décision du porteur et du RSSI |
| Lecture par `ldap_check` de l'expiration du compte de service | la DSI le crée avec « mot de passe sans expiration » ; rotation par deux comptes documentée | politique de la DSI contraire |

---

## 3. Constats qui orientent la conception

### 3.1 Ce que le code actuel impose (relu dans le dépôt)

| Élément | Constat | Conséquence |
|---|---|---|
| `accounts/authentication.py` | `complete_login` est le **seul** appelant de `login()` ; `start_pre_mfa` vide la session (anti-fixation) ; `consume_code` fait un `UPDATE` conditionnel anti-rejeu ; `check_password_safely` calcule une empreinte factice | la page annuaire enchaîne `consume_code`, `start_pre_mfa`, `complete_login` **sans les modifier** |
| `register_failure`, `lock_minutes_for` | verrou 1/5/15/60 min tous les 5 échecs, sous verrou de ligne | **inchangés** : ils continuent de compter les **codes** faux de toutes les sources (D13) |
| `accounts/views.py::login_view` | ordre des garde-fous : IP (40/10 min), formulaire, e-mail (10/10 min), `find_user` | **non modifiée** ; la page annuaire reprend les mêmes compteurs et les mêmes clés |
| `accounts/views.py::_choose_password`, `user_from_link` | invitation et réinitialisation s'appuient sur `default_token_generator` (3 jours, lié au mot de passe, à la dernière connexion, à l'e-mail) | le lien d'activation annuaire réutilise ce générateur ; ces vues refusent les comptes non locaux |
| `core/middleware.py::STAFF_PUBLIC_PREFIXES` | contient `/gestion/connexion` (préfixe) | `/gestion/connexion-annuaire` et `/gestion/connexion-annuaire/activation/...` sont déjà publics ; **aucune modification** |
| nginx (`resco-locations.inc`) | `limit_req` 10 POST/min par adresse sur `^/gestion/(connexion\|double-authentification\|mot-de-passe-oublie)` | s'applique aussi à `/gestion/connexion-annuaire...` ; **aucune modification** |
| `deploy/systemd/resco.service` | 3 processus `gunicorn` **synchrones**, délai 30 s, `RestrictAddressFamilies` inclut `AF_INET`/`AF_INET6`, `ProtectSystem=strict` (lecture de `/etc/resco`) | TLS sortant possible sans changement de filtre ; **ajout** de `RES_OPTIONS` (DNS borné) |
| `administration/forms_admin.py` | `AccountForm.save()` écrit **uniquement** les champs du formulaire ; `check_admin_guard` est appelé à 3 endroits (`forms_admin.py` ×2, `views_admin.py` ×1) | la source n'entre **pas** dans `Meta.fields` ; `check_admin_guard` reste inchangé |
| `administration/views_admin.py` | « invitation en attente » = mot de passe inutilisable, à 5 endroits (tableau de bord, filtre, ligne de liste, `account_actions`, fiche) | une propriété `is_invited` et une méthode de gestionnaire `invited()` uniques (section 6) |
| `deploy/install.sh`, `scripts/lib/release.sh` | `RESCO_TIMERS` énumère les minuteurs activés | le minuteur `ldap_check` est **facultatif**, activé à la main |
| Fichiers de la tâche « licence » | `CHANGELOG.md`, `README.md`, `docs/cadrage/01-exigences.md`, `docs/cadrage/03-architecture.md`, `scripts/build_release.sh`, `THIRD-PARTY-NOTICES.md` sont **en cours de modification** (non validés) | toute écriture dans ces fichiers est reportée à la tâche T18, **après la fin** de la tâche licence |
| Dépendances | 5 directes, 12 roues | 6 directes, 14 roues (+0,5 Mo) |

> **Écart d'implémentation** : nginx a finalement été modifié (masquage du jeton du lien d'activation, annexe E, E9).

### 3.2 Pièges de `ldap3` 2.9.1 (tous neutralisés dans `accounts/directory.py`, tous couverts par un test)

| Réf. | Piège | Neutralisation |
|---|---|---|
| P1 | Les mots de passe `str` passent par **SASLprep** (NFKC + suppressions) : « Mot2²passe » est envoyé « Mot22passe ». **Revérifié** : `validate_simple_password("Mot2²passe")` → `b'Mot22passe'`, la version octets reste intacte | `password.encode("utf-8")` ; **aucune normalisation** par l'application (Windows n'en fait pas). Test-sentinelle sans serveur qui échoue bruyamment si une future version change ce comportement |
| P2 | `Tls()` vaut `CERT_NONE` | `Tls(validate=CERT_REQUIRED, ca_certs_file=<PEM de la DSI>, sni=<hôte>)` ; magasin système jamais utilisé |
| P3 | `auto_referrals=True` : suit une référence vers n'importe quel hôte **en lui envoyant le mot de passe** | `auto_referrals=False`, `allowed_referral_hosts=[]`, `searchResRef` ignorées, code 10 = refus |
| P4 | DN vide sans `authentication=SIMPLE` = liaison **anonyme qui réussit** | `authentication=SIMPLE` explicite ; DN ou mot de passe vide refusés avant tout appel |
| P5 | Aucun délai par défaut | `connect_timeout`, `receive_timeout` renseignés ; budget total de 10 s vérifié avant chaque échange |
| P6 | `get_info=SCHEMA` télécharge tout le schéma d'AD | `get_info=NONE` |
| P7 | `auto_bind=True` = liaison **en clair** | `auto_bind=False`, appels explicites `open()`, `start_tls()`, `bind()` |
| P8 | `repr(Connection)` contient le mot de passe | jamais de `repr`, `%r`, `!r` d'une connexion ; `@sensitive_variables` |
| P9 | Le contrôle de nom d'hôte ignore les SAN de type IP, `valid_names=['*']` le désactive | URI par **nom DNS** ; jamais `valid_names` ni `version=` |
| P10 | `escape_rdn` laisse passer NUL | jamais de DN construit à partir d'une saisie |
| P11 | `start_tls()` lit par défaut les informations du serveur | `start_tls(read_server_info=False)` ; résultat vrai exigé **avant** toute liaison portant un mot de passe |
| P12 | Les formateurs d'attributs lèvent `ValueError` sur des valeurs mal formées | lire `raw_attributes` seulement |
| P13 | Les références consomment la limite de taille | `size_limit` explicite, `searchResRef` ignorées, code 4 = ambigu |
| P14 | `pyasn1` 0.6.x émet un `DeprecationWarning` à l'import | `pyasn1>=0.6.5,<0.7` ; ne jamais activer `-W error` sans filtre |
| **P15** | **`Server()` vaut `IP_V6_PREFERRED` et `open()` essaie TOUTES les adresses d'un nom, chacune avec `connect_timeout`** (lu dans `core/server.py` et `strategy/base.py`) : 4 adresses = 12 s pour une ouverture | `mode=IP_V4_ONLY` ; `connect_timeout = min(3, reste du budget)` ; `ldap_check` avertit au-delà de 2 adresses ; une adresse de contrôleur |
| **P16** | **Aucun SNI par défaut** (`Tls.sni` vaut `None`) : un répartiteur de charge sert le mauvais certificat | `Tls(sni=<hôte de l'URI>)` (paramètre accepté par 2.9.1, essayé sur le banc) |
| **P17** | **Un certificat sans SAN (CN seul) est ACCEPTÉ** (copie rétroportée de `match_hostname` avec repli sur le CN), contrairement à ce que supposait la v1 | après `open()`/`start_tls()`, contrôle propre : `getpeercert()["subjectAltName"]` doit contenir `("DNS", hôte)` (ou un joker d'une étiquette), sinon `unavailable` cause `tls_hostname` |
| **P18** | `set_library_log_detail_level` journalise les PDU, **mots de passe de liaison compris** | interdit par le test statique ; test que le niveau est `OFF` après import |
| **P19** | `MOCK_SYNC` : comparaison de mot de passe insensible à la casse, « ² » refusé même en octets | non utilisé (D22) |
| **P20** | **Un filtre mal formé lève `LDAPInvalidFilterError` côté client** (essayé), avant tout envoi, et un `entryUUID` invalide donne code 0 et zéro entrée | exception interceptée = `misconfigured` ; équilibre des parenthèses vérifié par `config_problems()` ; `ldap_check` fait une recherche d'essai avec le vrai filtre |

Python 3.13 / OpenSSL 3.5 refusent en plus : certificat de contrôleur signé en **SHA-1**, clé **RSA 1024**, autorité **sans identifiant de clé (AKI)** (essais de la revue B). `ldap_check` traduit ces refus en conseils (section 14).

### 3.3 Essais réalisés pour cette conception (banc OpenLDAP 2.6.10, `ldap3` 2.9.1, Python 3.13.16)

Scripts : `/tmp/claude-0/-home-user-Solution-reservation/77977abc-02b1-5548-a9d3-d3938d0484a5/scratchpad/final/essai_id.py` (cette conception), `.../ldap/archi/essai_banc.py`, `essai_nfc.py`, `essai_bytes.py` (v1). Hors dépôt, à rejouer sur le banc.

| Constat | Résultat |
|---|---|
| Recherche par `mail` avec le compte de service (LDAPS, CA de la DSI) | une entrée ; `objectGUID` (16 octets), `entryUUID` (texte) et `displayName` lisibles dans `raw_attributes` |
| **Recherche par identifiant épinglé** : `(&(objectClass=person)(entryUUID=<uuid>))` | 1 entrée (casse indifférente) |
| **Recherche par `objectGUID`** avec les 16 octets échappés `\xx` | 1 entrée |
| Identifiant inconnu | code 0, zéro entrée |
| `entryUUID=zzz` (invalide) | code 0, zéro entrée (pas d'erreur serveur) |
| Filtre mal équilibré | `LDAPInvalidFilterError` levée côté client |
| `Server(mode=IP_V4_ONLY)` et `Tls(sni=...)` | acceptés, liaison 0 |
| Liaison de l'agent avec le DN renvoyé par la recherche ; relecture de sa propre entrée | code 0 ; l'identifiant relu est identique |
| Mauvais mot de passe | code 49 `invalidCredentials`, message vide (AD ajoute un sous-code, non reproductible ici) |
| Mot de passe `str` accentué en NFD | **accepté** (SASLprep) ; en **octets** NFD : refusé : les octets partent tels quels |
| `repr(Connection)` | contient le mot de passe |
| Mot de passe vide | `LDAPPasswordIsMandatoryError` avant tout envoi (à ne pas considérer comme suffisant) |

**Correction à une consigne des rapports** : le rapport « banc » conseille de normaliser les mots de passe en NFC. C'est inutile et
contre-productif avec des octets. `scripts/banc-ldap/README.md` est à corriger (tâche T11).

---
## 4. Parcours de connexion

### 4.1 L'ordre des preuves

| Cas | 1re preuve | 2e preuve | 3e preuve |
|---|---|---|---|
| Compte local | mot de passe local (Argon2) | code TOTP | — (**inchangé**, page `/gestion/connexion`) |
| Compte annuaire **déjà activé** | **code TOTP** (téléphone) | **mot de passe d'annuaire** (liaison) | — (page `/gestion/connexion-annuaire`, un seul envoi) |
| Compte annuaire, **première activation** ou après réinitialisation de la double authentification | **lien signé reçu par e-mail** (boîte) | **mot de passe d'annuaire** (liaison) | enregistrement du téléphone (QR) + premier code |

Règle d'or, vérifiée par un test sur chaque chemin de refus : **`directory.authenticate` n'est jamais appelée sans un code TOTP
valable ou sans lien d'activation valable.** Le mot de passe d'annuaire ne part donc vers l'annuaire que pour quelqu'un qui détient
déjà le second facteur de l'agent (ou sa boîte e-mail lors de la première activation).

### 4.2 Page « Connexion avec l'annuaire » (comptes déjà activés)

Route `accounts:ldap_login`, adresse `/gestion/connexion-annuaire`, réponse **404 si la fonction est désactivée**.

```
 Navigateur                    resco (gunicorn)                                        Annuaire (DSI)
     | POST e-mail, mot de passe, code |
     |------------------------------->| nginx : 10 POST/min/adresse (existant) .......... 429
     |                                | A. compteur adresse IP « login-ip » (40/10 min), partagé avec la page locale ... 429
     |                                | B. formulaire valide ? (e-mail, mot de passe <= 200 car., code à 6 chiffres)
     |                                | C. compteur e-mail « login-email » (10/10 min), partagé ......................... 429
     |                                | D. find_user(e-mail)                                   (base locale)
     |                                | E. refus si : inconnu | inactif | verrouillé par des codes faux |
     |                                |    source locale | double authentification non activée
     |                                |    -> empreinte factice + message UNIQUE, AUCUN réseau
     |                                | F. code TOTP valable ? (totp.verify, sans effet de bord)
     |                                |    non -> register_failure (politique locale) + empreinte factice + message UNIQUE
     |                                | ===== à partir d'ici, le second facteur est prouvé : messages précis =====
     |                                | G. mot de passe vide ou composé d'espaces -> message « refusé », aucun réseau
     |                                | H. TRANSACTION 1 (quelques millisecondes) : verrou de ligne, relire le compte
     |                                |    (actif ? source ldap ? identifiant présent ?), refuser s'il est suspendu,
     |                                |    ldap_failures += 1 ; ldap_locked_until = maintenant + 15 s (bail) ; COMMIT
     |                                | I. directory.authenticate(external_id, mot de passe)      (hors de toute transaction)
     |                                |      connexion TLS vérifiée (LDAPS, ou StartTLS) ; contrôle du SAN ...... >|
     |                                |      liaison du compte de service ................................ >|
     |                                |      recherche PAR IDENTIFIANT ÉPINGLÉ (filtre de l'annuaire) ..... >|
     |                                |        0 entrée : not_found ; fermeture de la connexion de service
     |                                |      liaison de l'agent (DN renvoyé, mot de passe en octets) ...... >|
     |                                |      relecture de sa propre entrée : identifiant identique ......... >|
     |                                | J. TRANSACTION 2 : succès -> compteur à 0, bail levé ;
     |                                |    refus ou sort inconnu après envoi -> on GARDE l'incrément (verrou si multiple de N) ;
     |                                |    erreur certainement antérieure à l'envoi -> on RENDRE l'incrément
     |                                | K. consume_code (UPDATE conditionnel anti-rejeu) ; refusé -> message unique
     |                                | L. start_pre_mfa puis complete_login : login(), cycle_key(), mfa_verified = True,
     |<-------------------------------|    clear_failures ; redirection vers l'accueil (ou ?suite=)
```

`start_pre_mfa` puis `complete_login` sont appelés **l'un après l'autre dans la même requête** : on réutilise sans les modifier la
purge de la session (anti-fixation) et le seul appel à `login()`. `complete_login` reste l'unique appelant de `login()`.

### 4.3 Première activation par lien (comptes annuaire sans double authentification)

Route `accounts:ldap_activation`, adresse `/gestion/connexion-annuaire/activation/<uidb64>/<token>/` (elle commence par
`/gestion/connexion` : limites nginx et pages publiques s'appliquent sans changement).

1. `GET` : jeton valable (`default_token_generator`, 3 jours) ET compte actif, source `ldap`, double authentification **non** activée,
   fonction active ; sinon la page « lien invalide » existante (compteur `link-invalid`, 20 / 10 min par adresse).
2. Page : « Mot de passe de votre session » (un seul champ). `POST` : compteurs `login-ip` et `ldap-activation:<pk>` (10 / 10 min), mot de
   passe non vide, puis **mêmes étapes H, I, J** que ci-dessus (bail, liaison, comptage), avec messages précis (le détenteur du lien a
   déjà prouvé qu'il contrôle la boîte e-mail).
3. Succès : `start_pre_mfa` puis redirection vers `mfa_setup` (code QR), **exactement comme après une invitation locale**. Le premier
   code enregistre le téléphone et connecte (`complete_login`).
4. Le lien meurt à la première connexion complète (`last_login` change), après 3 jours, ou dès que l'adresse ou le mot de passe du
   compte change. Réémettre un lien (« Renvoyer l'e-mail d'activation ») ne révoque pas les anciens, comme pour une invitation locale.
5. Les vues `invitation` et `password_reset_confirm` **refusent les comptes non locaux** (lien forgé = page « lien invalide »).

Conséquence : `mfa_setup` ne peut jamais être atteinte par un compte annuaire sans passer par ce lien, puisque `start_pre_mfa` n'est
appelée pour un compte annuaire que par cette vue. **Il n'y a plus de « fenêtre d'activation » à surveiller.**

### 4.4 Messages

**Avant le code valable** (étapes A à F) : le message unique de la page annuaire, quel que soit le motif (inconnu, inactif, verrouillé, compte
local, double authentification non activée, code faux, code rejoué). Même statut 200, même gabarit, même durée approximative (l'empreinte
factice est calculée dans chaque refus).

> Identifiants incorrects. Vérifiez votre adresse e-mail, votre mot de passe de session et le code affiché par votre application
> d'authentification, puis réessayez.

(Le message de la page locale, `LOGIN_FAILED_MESSAGE`, est inchangé.)

**Après le code valable** (étapes G à K) : messages précis, car seul un détenteur du second facteur les lit.

| Résultat | Message affiché |
|---|---|
| mot de passe vide ou refusé par l'annuaire (code 49, quelle que soit la cause AD) | « L'annuaire de la collectivité a refusé ce mot de passe. Vérifiez le mot de passe de votre session. S'il a expiré, changez-le sur votre poste ; si votre compte est verrouillé, adressez-vous à la DSI. Après plusieurs refus, l'accès par l'annuaire est suspendu un moment pour protéger votre compte. » |
| accès suspendu (bail ou verrou du budget) | « L'accès par l'annuaire est suspendu {pour quelques secondes / jusqu'à HH:MM} après des mots de passe refusés. Cela évite de verrouiller votre compte dans l'annuaire. Un administrateur peut lever la suspension. » |
| annuaire injoignable, certificat, délai, disjoncteur, relecture impossible | « L'annuaire de la collectivité ne répond pas pour le moment. Réessayez dans quelques minutes ; si cela dure, prévenez votre administrateur. » |
| compte de service refusé, configuration fautive | « La connexion par l'annuaire est momentanément indisponible. Prévenez votre administrateur. » |
| entrée introuvable (désactivée, hors groupe, supprimée, recréée) ou identifiant relu différent | « Votre compte n'est plus reconnu par l'annuaire de la collectivité (compte désactivé, retiré du groupe d'accès ou recréé). Contactez votre administrateur. » |

Aucun sous-code d'Active Directory, aucun texte de la bibliothèque, aucun DN n'est jamais affiché, ni renvoyé, même en commentaire HTML.
La cause fine (catégorie AD, cause TLS) va **dans le journal** (liste blanche, section 13).

**Aides statiques** (identiques pour tous, **uniquement si la fonction est activée**) :
- Sur la page locale, sous le formulaire : « Vous avez un compte de l'annuaire de la collectivité ? Utilisez la page **Connexion avec
  l'annuaire**. » (lien vers `accounts:ldap_login`).
- Sur la page annuaire : « Saisissez votre adresse e-mail professionnelle, le mot de passe de votre session et le code de votre
  application d'authentification. Le mot de passe est vérifié par l'annuaire de la collectivité et n'est jamais enregistré par cette
  application. **Première connexion : utilisez le lien reçu par e-mail.** »
- Page « mot de passe oublié » : « Si vous vous connectez avec le mot de passe de votre session, il se change auprès de la DSI : cette
  page ne le modifie pas. »

(Espaces insécables avant `:` `?` `!` `;`, règle des tests de typographie ; aucun script ni style en ligne.)

### 4.5 Chemins d'erreur de la page annuaire

| Situation | Étape | Réseau annuaire ? | Compté comme code faux ? | Compté dans le budget annuaire ? | `login_failed.reason` | Événement dédié | Message |
|---|---|---|---|---|---|---|---|
| Trop de POST (adresse ou e-mail) | A, C | non | — | — | — | `rate_limited` | « Trop de tentatives… » (429, inchangé) |
| Compte inconnu | E | non | non | non | `unknown_account` | — | unique |
| Compte inactif | E | non | non | non | `inactive_account` | — | unique |
| Verrouillé par des codes faux | E | non | non | non | `locked_account` | — | unique |
| Compte local saisi sur cette page | E | non | non | non | `not_ldap_account` | — | unique |
| Double authentification non activée | E | non | non | non | `ldap_not_activated` | — | unique |
| Code faux, absent, périmé | F | non | **oui** | non | `ldap_bad_code` | `account_locked` si verrou | unique |
| Code juste déjà utilisé (rejeu) | F ou K | non / oui | **oui** (en F) | non | `ldap_replay` | — | unique |
| Mot de passe vide, espaces | G | non | non | non | `ldap_bad_password` | — | « refusé » |
| Accès suspendu (bail, verrou) | H | non | non | — | `ldap_locked` | — | « suspendu » |
| Compte désactivé ou modifié entre F et H | H | non | non | non | `inactive_account` ou `not_ldap_account` | — | unique |
| Panne réseau, TLS, nom d'hôte, délai, DNS, disjoncteur | I | tentée | non | non (incrément rendu) | `ldap_unavailable` | `ldap_unavailable` (+ cause) | « ne répond pas » |
| Compte de service refusé (49, 50, 53, 8) | I | oui | non | non | `ldap_service_rejected` | `ldap_service_rejected` | « indisponible » |
| Configuration fautive, base introuvable, filtre refusé, référence, plusieurs entrées pour un identifiant | I | selon | non | non | `ldap_misconfigured` | `ldap_config_error` | « indisponible » |
| Entrée introuvable (désactivée, hors groupe, supprimée, recréée) | I | oui (service) | non | non | `ldap_not_found` | — | « plus reconnu » |
| Mot de passe faux (49), y compris restrictions AD | I | oui | non | **oui** | `ldap_bad_password` (+ catégorie AD) | `account_locked` (source `ldap`) au multiple de N | « refusé » |
| Aucune réponse après l'envoi du mot de passe | I | oui | non | **oui (pessimiste)** | `ldap_unavailable` | `ldap_unavailable` | « ne répond pas » |
| Relecture de sa propre entrée impossible | I | oui | non | non (liaison acceptée) | `ldap_unavailable` (`reread_<code>`) | `ldap_unavailable` | « ne répond pas » |
| Identifiant relu différent de l'identifiant épinglé | I | oui | non | non | `ldap_identity_mismatch` | `ldap_identity_mismatch` | « plus reconnu » |
| Code consommé entre-temps par une autre requête | K | oui | non | non | `ldap_replay` | — | unique |

> **Écarts d'implémentation** : disjoncteur d'une heure (message « indisponible », annexe E, E4), page « lien invalide » d'un lien d'activation (E10), expiration de l'étape d'activation (E11), refus du mot de passe rattaché au champ (E12).

---

## 5. Configuration : variables `RESCO_LDAP_*`

Lues dans `resco/settings.py` (de simples `env()` **bruts**, sans aucune conversion ni validation : c'est `directory.py` qui convertit,
borne et rapporte), fichier `/etc/resco/resco.env` (`0640 root:resco`), redémarrage nécessaire (`systemctl restart resco`). **Aucune** n'est
modifiable depuis l'interface web. Une valeur fautive ferme la fonction (D17), elle n'empêche jamais le site de démarrer.

| Nom | Rôle | Défaut sûr | Exemple Active Directory | Exemple OpenLDAP (banc) |
|---|---|---|---|---|
| `RESCO_LDAP_URI` | **Une** adresse : `ldaps://hôte[:636]` (TLS dès le premier octet) ou `ldap://hôte[:389]` (alors **StartTLS imposé** avant toute liaison). **Nom DNS** d'un contrôleur (ou d'un nom à une ou deux adresses IPv4), pas d'adresse IP : le certificat doit porter ce nom en SAN. Vide = fonction **absente** | vide | `ldaps://dc1.ville.fr:636` | `ldaps://localhost:3636` (ou `ldap://localhost:3389`) |
| `RESCO_LDAP_CA_FILE` | Fichier PEM de l'autorité de la DSI (racine **et** intermédiaires, dans le même fichier). **Seule** autorité acceptée. Obligatoire | vide : fermée | `/etc/resco/ldap-ca.pem` | `<banc>/.etat/certs/ca.pem` |
| `RESCO_LDAP_BIND_DN` | Identité du compte de service **en lecture seule** (DN ou UPN). Jamais un compte personnel. Obligatoire | vide : fermée | `CN=svc-resco,OU=Comptes de service,DC=ville,DC=local` | `cn=svc-resco,ou=services,dc=resco,dc=test` |
| `RESCO_LDAP_BIND_PASSWORD` | Mot de passe du compte de service. Contient `PASS` : Django le masque dans ses rapports d'erreur. Jamais en base ni dans le dépôt. **32 caractères alphanumériques plus `-` et `_`** (les caractères `" ' \ # $` sont altérés par l'analyse du fichier d'environnement : `config_problems` les signale) | vide : fermée | (32 caractères aléatoires) | `Svc-Resco-Test-1` |
| `RESCO_LDAP_BASE_DN` | Racine de la recherche : l'unité d'organisation des agents (pas la racine du domaine) | vide : fermée | `OU=Agents,DC=ville,DC=local` | `ou=people,dc=resco,dc=test` |
| `RESCO_LDAP_USER_FILTER` | Filtre que **doit** satisfaire l'entrée : type d'objet, état du compte, **groupe d'admission** (recommandé en production). Parenthèses équilibrées (vérifié). C'est aussi l'**interrupteur d'accès de la DSI** : retirer quelqu'un du groupe lui ferme la porte, sans code | `(&(objectClass=person)(!(objectClass=computer)))` | `(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))(memberOf:1.2.840.113556.1.4.1941:=CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local))` | `(&(objectClass=person)(memberOf=cn=resco-agents,ou=groups,dc=resco,dc=test))` |
| `RESCO_LDAP_LOGIN_ATTRIBUTE` | Attribut dans lequel l'administrateur cherche l'adresse **au rattachement seulement**. Liste fermée : `mail`, `userPrincipalName` (si l'UPN est l'adresse e-mail). `sAMAccountName` et `uid` ne peuvent pas contenir une adresse e-mail : écartés | `mail` | `mail` ou `userPrincipalName` | `mail` |
| `RESCO_LDAP_AD_LOCKOUT_THRESHOLD` | **S** : seuil de verrouillage d'AD (nombre d'échecs), valeur **minimale** parmi toutes les stratégies qui s'appliquent aux agents concernés (y compris stratégies affinées). `0` = pas de verrouillage dans l'annuaire. **Obligatoire** : sans valeur, la fonction est fermée (on force la question à la DSI) | **absent : fermée** | `5` | `0` |
| `RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES` | **W** : fenêtre de réinitialisation du compteur d'échecs d'AD, en minutes. Obligatoire si S > 0 | **absent : fermée** | `30` | `0` |

**Constantes fixées dans le code** (`accounts/directory.py`, jamais en réglage) : délai de connexion et de réponse **3 s** ; budget total d'une tentative
**10 s** (vérifié avant chaque échange) ; bail **15 s** ; disjoncteur réseau **30 s** ; disjoncteur compte de service **3600 s** ; limite de la recherche
par identifiant **2 entrées** (deux = configuration fautive), de la recherche de rattachement **3** ; nom affiché tronqué à 100 caractères.

**Budget déduit de S et W** (`directory.lock_policy()`, seule fonction qui le calcule, appelée par `authentication.py` et `services.py`) :

| S (seuil d'AD) | N (mots de passe faux avant suspension) | Verrou applicatif (minutes) | Remarque |
|---|---|---|---|
| 0 | 3 | 30 | l'application est la seule limite |
| ≥ 5 | 3 | `max(30, W + 5)` ; exemple W = 30 : **35** | cas courant |
| 4 | 2 | `max(30, W + 5)` | |
| 3 | 1 | `max(30, W + 5)` | **à éviter** : une faute de frappe suspend l'agent ; `ldap_check` avertit |
| 1 ou 2 | — | — | fonction fermée (`config_problems`) |

`N = max(1, min(3, S − 2))` (les autres appareils de l'agent consomment le même compteur d'AD). Verrou = **fenêtre d'AD + 5 minutes** :
la v1 prenait exactement la fenêtre, sans marge pour l'écart d'horloge ou un échec attribué par un autre contrôleur.

Notes :
- **Pas de variable `STARTTLS`** : `ldaps://` est toujours chiffré, `ldap://` impose StartTLS. Il n'existe aucun moyen de configurer le texte clair.
- **Pas de variable pour désactiver la double authentification, la vérification du certificat, les références ou le contrôle du SAN.**
- Syntaxe du fichier d'environnement (lu par systemd) : une variable par ligne, pas de commentaire en fin de ligne, éviter `\`. Un nom de groupe
  contenant une virgule ou une parenthèse doit être échappé selon la syntaxe des filtres LDAP (`\28 \29 \5c \2a`) : exemple dans le guide.
- Le filtre AD ci-dessus : `1.2.840.113556.1.4.803` teste le bit « compte désactivé » (un agent désactivé devient « entrée introuvable », sans
  liaison, donc sans échec compté) ; `1.2.840.113556.1.4.1941` suit les groupes imbriqués. Mesurer le temps de réponse à la recette.
- `RESCO_LDAP_LOGIN_ATTRIBUTE` n'est utilisé que par le rattachement. Après rattachement, un changement d'adresse dans l'annuaire n'a **aucun effet**
  sur la connexion (c'est l'identifiant qui compte).

---

## 6. Modèle de données

### 6.1 `core.models.StaffUser` : champs ajoutés (migration `core/migrations/0002_staffuser_auth_source.py`)

| Champ | Type | Défaut (Python et base) | Rôle |
|---|---|---|---|
| `auth_source` | `CharField(max_length=10, choices=AuthSource.choices, default="local", db_default="local")` | `local` | `AuthSource.LOCAL = "local"`, `AuthSource.LDAP = "ldap"` ; `"oidc"` s'ajoutera plus tard |
| `external_id` | `CharField(max_length=128, blank=True, default="", db_default="", editable=False)` | vide | identifiant **immuable et auto-descriptif** de l'entrée : `objectGUID:<uuid>` (AD, converti par `uuid.UUID(bytes_le=...)`, ordre affiché par les outils Windows) ou `entryUUID:<uuid>` (OpenLDAP), minuscules. Posé par l'administrateur au rattachement ; jamais affiché en entier, jamais exporté, jamais journalisé en entier ; vidé à la bascule vers local |
| `ldap_failures` | `PositiveSmallIntegerField(default=0, db_default=0, editable=False)` | `0` | mots de passe d'annuaire refusés (ou de sort inconnu) depuis le dernier succès, bail compris |
| `ldap_locked_until` | `DateTimeField(null=True, blank=True, editable=False)` | `NULL` | fin du **bail** (15 s) ou du **verrou** (35 min typique) du budget d'annuaire |

**`db_default` obligatoire** : sans lui, Django supprime le défaut de la colonne après l'ajout, et un ancien code relancé sur la base migrée
(`rollback.sh --ignorer-migrations`) échouerait à créer un compte (`NOT NULL`). Test de migration sur la présence du défaut.

Contraintes (syntaxe `condition=` déjà utilisée dans le fichier), toutes testées :

| Nom | Règle | Ce qu'elle empêche |
|---|---|---|
| `staffuser_external_id_unique` | `UniqueConstraint(fields=[auth_source, external_id], condition=~Q(external_id=""))` | deux comptes sur la même entrée |
| `staffuser_external_id_matches_source` | `(auth_source="ldap" ET external_id<>"") OU (auth_source="local" ET external_id="")` | compte annuaire non rattaché, compte local avec identifiant |
| `staffuser_ldap_no_password` | `auth_source="local" OU password commence par "!"` | **mot de passe local utilisable sur un compte annuaire**, quelle qu'en soit la cause (UPDATE direct, restauration, ancien code, invitation acceptée après un retour arrière) : l'échec est fermé |
| `staffuser_admin_is_local` | `NON (role="admin" ET auth_source<>"local")` | administrateur rattaché à l'annuaire (D18) |

Garde-fou **dans le modèle** (en plus de la base) : `StaffUser.set_password(raw)` lève `ValueError("Un compte de l'annuaire n'a pas de mot de passe local.")`
si `raw is not None` et que la source n'est pas locale ; `set_password(None)` et `set_unusable_password()` restent permis.

Propriétés et méthodes (**une seule définition** de « invitation en attente », utilisée aux 5 endroits de l'administration) :
- `is_local` : `auth_source == AuthSource.LOCAL` (le contraire se dit « n'est pas local » : aucune propriété `is_directory`, qui mentirait pour un futur compte OIDC) ;
- `is_invited` : source locale **et** mot de passe inutilisable, **ou** source `ldap` **et** double authentification non activée (« activation en attente ») ;
- `StaffUser.objects.invited()` : le même critère en requête (`Q`), pour le tableau de bord et le filtre.

Migration : quatre `AddField` (valeurs par défaut sûres : **tous les comptes existants restent locaux**), quatre contraintes, entièrement réversibles
(`sqlmigrate --backwards`, règle de `docs/exploitation/mise-a-jour.md`). Table d'une vingtaine de lignes : aucun verrou à craindre.

**Retour arrière applicatif** (à écrire dans `CHANGELOG.md` et `mise-a-jour.md`) : `rollback.sh` normal **supprime** les colonnes (migrations inversées) : les
rattachements sont perdus, tous les comptes redeviennent locaux avec un mot de passe inutilisable, et il faut tout rattacher de nouveau (20 comptes au
plus). Avec `--ignorer-migrations`, un ancien code voit un compte annuaire comme « invité » : **ne jamais lui renvoyer d'invitation** (la contrainte
`staffuser_ldap_no_password` fait échouer, fermé, l'enregistrement d'un mot de passe).

### 6.2 Ce qui n'est PAS stocké

DN de l'entrée, nom d'affichage, e-mail de l'annuaire, groupes, mot de passe (ni en clair, ni haché, ni en cache, ni en session), date de changement de
mot de passe, état du compte. Voir section 13.

### 6.3 Sessions

Aucun changement de structure : la session ne contient que `pre_mfa_user_id` pendant l'étape intermédiaire (5 minutes, uniquement pour une activation par
lien ou un compte local), puis `_auth_user_id` et `mfa_verified`. `services.end_sessions` ferme désormais **aussi** les sessions portant
`pre_mfa_user_id` du compte (une étape intermédiaire ouverte survivait à une bascule, une re-liaison ou une réinitialisation de la double authentification).

---
## 7. Architecture du code et module `accounts/directory.py`

```
 resco/settings.py ............ lit RESCO_LDAP_* (de simples env(), aucune validation)
 accounts/directory.py ........ SEUL fichier qui connaît LDAP et ldap3 (import paresseux dans les fonctions)
        ^                      reçoit des chaînes, renvoie un DirectoryResult. Aucun accès base, aucun journal.
        |
 accounts/authentication.py ... budget d'échecs d'annuaire (bail, deux transactions courtes), traduction du résultat
 accounts/forms.py ............ LdapLoginForm et messages
 accounts/views.py ............ ldap_login_view, ldap_activation_view ; gardes dans password_change,
                                password_reset_request, _choose_password (comptes non locaux)
 accounts/services.py ......... lookup_directory_entry, switch_auth_source ; send_invitation, reset_mfa, unlock,
                                end_sessions adaptés
 administration/ .............. création, « Relier à l'annuaire », « Repasser en local » (passe par accounts.services seulement)
 accounts/management/commands/ldap_check.py ... diagnostic pour la DSI et le porteur
```

Règle déjà en vigueur dans `docs/reprise-developpeur.md` : **les modules ne s'appellent pas entre eux** ; `administration` ne dépend que de
`accounts.services`, `core` n'importe jamais un module fonctionnel (il lit seulement les réglages : `ldap_enabled` du contexte se calcule
donc depuis le réglage, comme `directory.is_enabled()`).

**Vocabulaire** (une règle, pour éviter la confusion que la revue C a relevée) : tout ce qui est **visible de l'exploitant** s'appelle `ldap` (réglages
`RESCO_LDAP_*`, source `ldap`, colonnes `ldap_*`, événements `ldap_*`, raisons `ldap_*`, commande `ldap_check`, routes `ldap_*`, variable de gabarit
`ldap_enabled`). Le module et le type de résultat gardent le nom du concept : `directory.py`, `DirectoryResult`.

### 7.1 Contrat de `accounts/directory.py`

```python
@dataclass(frozen=True)
class DirectoryResult:
    status: str                  # voir le tableau ci-dessous
    external_id: str = ""        # "objectGUID:<uuid>" ou "entryUUID:<uuid>" (found, ok)
    display_name: str = ""       # lookup seulement : affiché à l'administrateur, JAMAIS stocké ni journalisé
    counts_as_failure: bool = False   # authenticate : le mot de passe est parti et l'annuaire n'a pas dit qu'il était bon
    detail: str = ""             # valeur d'une LISTE BLANCHE (section 7.4), jamais un message brut, un DN ou une adresse

def is_enabled() -> bool                        # RESCO_LDAP_URI non vide
def config_problems() -> list[str]              # recalculé à chaque appel (peu coûteux) ; ne lève jamais
def lock_policy() -> tuple[int, int]            # (N, minutes de verrou) déduits de S et W ; seule définition de la règle
def lookup(address: str) -> DirectoryResult     # rattachement par l'administrateur ; ne lève JAMAIS
def find_entry(external_id: str) -> DirectoryResult   # lecture seule par identifiant (revue des départs) ; ne lève JAMAIS
def authenticate(external_id: str, password: str) -> DirectoryResult   # ne lève JAMAIS
def diagnose(address=None, password=None, accounts=None) -> list[Step]   # pour ldap_check ; ne lève jamais
def reset_state() -> None                       # remet les disjoncteurs à zéro (tests, ldap_check)
```

| Statut | Signification | Renvoyé par |
|---|---|---|
| `ok` | liaison de l'agent réussie, identifiant relu identique | `authenticate` **seulement** |
| `found` | une entrée correspond ; identifiant (et nom) lus. **Ne prouve rien sur l'authentification** | `lookup`, `find_entry` seulement |
| `bad_credentials` | code 49 (`counts_as_failure=True`, `detail` = catégorie AD) ; ou mot de passe invalide avant tout réseau (`counts_as_failure=False`) | `authenticate` |
| `not_found` | aucune entrée (identifiant inconnu, filtre, groupe, désactivé) | tous |
| `ambiguous` | deux entrées ou plus pour l'adresse (ou code 4) : jamais de choix arbitraire | `lookup` seulement |
| `identity_mismatch` | l'identifiant relu après liaison diffère de l'identifiant épinglé | `authenticate` |
| `unavailable` | réseau, DNS, TLS, nom d'hôte, délai, disjoncteur, protocole, **code de résultat non prévu**, relecture impossible, refus de politique sur la liaison de l'agent | tous |
| `service_rejected` | le compte de service est refusé (liaison ou lecture) | tous |
| `misconfigured` | configuration fautive, base introuvable, identifiant épinglé absent, mal formé ou vide (**refus avant tout réseau**), référence reçue, filtre refusé, plusieurs entrées pour un identifiant | tous |

### 7.2 `authenticate(external_id, password)` pas à pas

Constantes : `TIMEOUT = 3`, `ATTEMPT_BUDGET_SECONDS = 10`, `BREAKER_NETWORK_SECONDS = 30`, `BREAKER_SERVICE_SECONDS = 3600`, `ID_SEARCH_SIZE_LIMIT = 2`,
`LOOKUP_SIZE_LIMIT = 3`. Un budget total est posé au début ; il est vérifié **avant chaque échange** (dépassé : `unavailable`, cause `timeout`) et chaque
`connect_timeout` vaut `min(3, reste du budget)`.

1. `is_enabled()` faux ou `config_problems()` non vide : `misconfigured`, aucun réseau.
2. `external_id` vide ou différent de `objectGUID:<uuid>` / `entryUUID:<uuid>` (UUID canonique) : `misconfigured`, **aucun réseau**. L'invariant « pas d'identifiant épinglé, pas de liaison » est porté par la frontière de confiance elle-même, pas seulement par l'appelant.
3. Mot de passe vide, composé d'espaces ou contenant NUL : `bad_credentials` (`counts_as_failure=False`), aucun réseau. Sinon `secret = password.encode("utf-8")` (P1). La longueur maximale (200) est celle du formulaire.
4. Disjoncteur ouvert (`time.monotonic()` < `_blocked_until`) : `unavailable`, `detail="breaker"`, **aucun socket**.
5. Connexion de service durcie (7.4) : `open()` ; si `ldap://` : `start_tls(read_server_info=False)` et résultat vrai **avant** toute liaison ; puis **contrôle du SAN** (P17). Échec : `unavailable` avec une cause TLS de la liste blanche + disjoncteur 30 s.
6. Liaison du compte de service (mot de passe en octets) : codes 49, 50, 53, 8 = `service_rejected` + disjoncteur 3600 s ; autre échec = `unavailable`.
7. Recherche **par identifiant épinglé** : base `RESCO_LDAP_BASE_DN`, sous-arbre, `dereference_aliases=DEREF_NEVER`, filtre `"(&" + USER_FILTER + "(" + attribut + "=" + valeur + "))"` où, pour `objectGUID`, `valeur` = les 16 octets de `uuid.UUID(texte).bytes_le` chacun échappé `\xx`, et pour `entryUUID`, l'UUID en texte validé ; `attributes=[attribut]`, `size_limit=2`, `time_limit=3`. Seules les entrées de type `searchResEntry` comptent. Zéro entrée = `not_found` ; deux ou plus (ou code 4) = `misconfigured` ; codes 32 ou 10 = `misconfigured` + disjoncteur 3600 s ; 50 ou 53 = `service_rejected` ; **tout autre code ≠ 0 = `unavailable`, `detail=search_<code>`**.
8. `unbind()` de la connexion de service (une seule connexion est ouverte à la fois).
9. Connexion de l'agent (mêmes réglages, mêmes contrôles). Le drapeau « mot de passe envoyé » est levé **juste avant** l'appel `bind()`, avec le **DN renvoyé par la recherche** (jamais un DN construit). Code 0 : suite. **Tout autre résultat, ou toute exception, une fois le drapeau levé, donne `counts_as_failure=True`** : 49 = `bad_credentials` (`detail` = catégorie AD) ; autre = `unavailable`.
10. Relecture avec la connexion de l'agent : base = son DN, portée BASE, filtre `(objectClass=*)`, attribut d'identifiant. Code ≠ 0 ou aucune entrée : `unavailable`, `detail=reread_<code>` (`counts_as_failure=False`, la liaison a été acceptée). Identifiant relu différent : `identity_mismatch`. Identique : `ok`. Cette étape établit qu'une liaison « réussie » est **authentifiée** (une liaison anonyme ne peut pas relire l'entrée).
11. `finally` : `unbind()` des connexions ouvertes, erreurs ignorées. Aucune connexion n'est conservée (ni pool, ni cache, ni stratégie asynchrone).
12. Toute exception (`LDAPException`, `LDAPInvalidFilterError`, `OSError`, `ssl.SSLError`, `ValueError`…) est interceptée : `unavailable` (ou `misconfigured` pour une erreur de configuration TLS ou de filtre) avec une catégorie issue du **nom de la classe** ou de la liste blanche, jamais de `str(exception)`.

`authenticate` est décoré par `@sensitive_variables("password")`. **Aucune fonction du module n'écrit dans un journal** et le module n'active jamais le journal interne de `ldap3` (P18).

`lookup(address)` : étapes 1, 4 à 6 et 8 puis recherche de rattachement : filtre `"(&" + USER_FILTER + "(" + LOGIN_ATTRIBUTE + "=" + escape_filter_chars(address) + "))"`, attributs `objectGUID`, `entryUUID`, `displayName`, `cn`, `size_limit=3`. Zéro entrée : `not_found` ; deux ou plus (ou code 4) : `ambiguous` ; une : `found`, avec l'identifiant préféré `objectGUID` puis `entryUUID` (aucun des deux : `misconfigured`) et `display_name` (nettoyé des caractères de contrôle, tronqué à 100). **Pas de liaison de l'agent.** `find_entry(external_id)` : étapes 1, 2, 4 à 8, sans liaison de l'agent.

### 7.3 Fabrique de connexion (le seul endroit où `ldap3` est paramétré)

| Objet | Réglages imposés |
|---|---|
| `Tls` | `validate=ssl.CERT_REQUIRED`, `ca_certs_file=RESCO_LDAP_CA_FILE`, `sni=<hôte de l'URI>`, rien d'autre (ni `version`, ni `valid_names`) |
| `Server` | `host` et `port` extraits de l'URI, `use_ssl=(schéma == "ldaps")`, `tls=<Tls>`, `get_info=NONE`, `mode=IP_V4_ONLY`, `connect_timeout=min(3, reste)`, `allowed_referral_hosts=[]` |
| `Connection` | `user`, `password` (**octets**), `authentication=SIMPLE`, `auto_bind=False`, `auto_referrals=False`, `raise_exceptions=False`, `receive_timeout=3`, `read_only=True`, stratégie synchrone |

Un test remplace `ldap3.Server`, `Tls` et `Connection` par des espions et vérifie **chaque** réglage ci-dessus. Un test d'analyse statique par `ast` interdit
hors de ce module l'import de `ldap3` et de `pyasn1`, `CERT_NONE`, `auto_bind=True`, `valid_names`, `version=`, `repr(conn)`, les fonctions de journal de la bibliothèque, et
tout appel à `django.contrib.auth.login` hors de `complete_login` (section 15).

### 7.4 Traduction des résultats, catégories

Tout code non prévu est un refus fermé. L'annexe B donne le tableau complet des codes de résultat et des sous-codes d'Active Directory. Les **valeurs de `detail`**
sont des listes blanches : causes TLS (`tls_expired`, `tls_unknown_ca`, `tls_hostname`, `tls_weak_digest`, `tls_weak_key`, `tls_strict`, `tls_other`), causes
réseau (`timeout`, `network`, `dns`, `breaker`), catégories AD d'un refus du mot de passe (`ad_expired`, `ad_must_change`, `ad_locked`, `ad_disabled`, `ad_logon_hours`,
`ad_workstation`, `ad_other`, `password`), codes (`search_<n>`, `agent_bind_<n>`, `reread_<n>`).

---

## 8. Protection de l'annuaire

### 8.1 Objectif

Un attaquant sur Internet connaît les adresses des agents. Il ne doit pouvoir ni **verrouiller** leurs comptes dans l'annuaire (déni de service qui toucherait aussi
leurs postes, leur messagerie et leur VPN), ni **pulvériser** un mot de passe courant contre l'annuaire interne en se cachant derrière l'adresse de la VM (la DSI ne
voit que l'adresse de la VM, pas celle de l'attaquant), ni se servir de l'application pour **valider** des mots de passe de domaine.

**Réponse structurelle (D4, D5)** : aucun mot de passe n'atteint l'annuaire sans second facteur. Le budget d'échecs ne compte donc que les mots de passe faux de gens qui
possèdent déjà le téléphone de l'agent (ou, à la première activation, sa boîte e-mail).

### 8.2 Les contrôles, dans l'ordre (rien n'est tenté sur le réseau avant le dernier)

| # | Contrôle | Clé / seuil | Où | Si dépassé |
|---|---|---|---|---|
| 1 | limite nginx | 10 POST/min par adresse (IPv6 : par /64), rafale 5 | `deploy/nginx/` (existant) | 429 |
| 2 | compteur par adresse | `login-ip:<ip>`, 40 / 10 min, tout POST | partagé avec la page locale | 429 |
| 3 | validité du formulaire | e-mail bien formé, mot de passe ≤ 200 caractères, code à 6 chiffres | `LdapLoginForm` | ré-affichage |
| 4 | compteur par e-mail | `login-email:<empreinte>`, 10 / 10 min, inconnus compris | partagé avec la page locale | 429 |
| 5 | compte inconnu, inactif, verrouillé par des codes, source locale, double authentification non activée | `find_user`, `locked_until` | `ldap_login_view` | refus unique, empreinte factice, aucun réseau |
| 6 | **code TOTP valable** | `totp.verify` sans effet de bord | `ldap_login_view` | refus unique, `register_failure`, empreinte factice, aucun réseau |
| 7 | mot de passe non vide | — | vue et `directory.authenticate` | message « refusé », aucun réseau |
| 8 | **bail** et verrou du budget d'annuaire | `ldap_failures`, `ldap_locked_until` | `authentication.check_ldap_password` (transaction 1) | « accès suspendu », aucun réseau |
| 9 | identifiant épinglé valable, disjoncteur fermé | — | `directory.authenticate` | refus, aucun réseau |
| 10 | après la liaison : enregistrement du sort (transaction 2) | incrément gardé ou rendu | `check_ldap_password` | verrou à chaque multiple de N |

Les contrôles 1, 2 et 4 existent déjà ; **la clé ne contient jamais l'adresse saisie** (`email_fingerprint` gère déjà les variantes Unicode).

### 8.3 Le budget d'échecs du compte, par bail en deux transactions courtes

Pourquoi pas un verrou de ligne tenu pendant la liaison (v1) : il bloquait jusqu'à 10 s tout écrivain d'une ligne dépendant du compte (la clé étrangère
`SecurityEvent.user` prend un verrou partagé sur la ligne), et trois requêtes simultanées immobilisaient les trois processus `gunicorn` qui servent aussi
le public. De plus un mot de passe parti dont la réponse ne revient pas (délai, coupure, processus tué) n'était pas compté.

`authentication.check_ldap_password(user, password)` :

1. **Transaction 1** (verrou de ligne, quelques millisecondes) : relire **toute** la ligne ; refuser si le compte n'est plus actif, plus de source `ldap`, ou sans identifiant ; refuser
   si `ldap_locked_until > maintenant` (verrou **ou** bail d'une autre requête) ; sinon `ldap_failures += 1` et `ldap_locked_until = maintenant + 15 s` (le **bail**). COMMIT.
2. Appel de `directory.authenticate(external_id, password)` **hors de toute transaction**.
3. **Transaction 2** (verrou de ligne, quelques millisecondes) :

| Issue | Effet |
|---|---|
| `ok` | `ldap_failures = 0`, bail levé |
| `counts_as_failure` (code 49, ou mot de passe parti sans réponse définitive : délai, coupure, exception après l'envoi) | incrément **gardé** ; si `ldap_failures % N == 0` : `ldap_locked_until = maintenant + verrou` ; sinon bail levé |
| tout autre résultat (erreur certainement antérieure à l'envoi : connexion, TLS, SAN, compte de service, recherche, identifiant introuvable, configuration ; mot de passe invalide ; relecture impossible ou différente) | incrément **rendu** (jamais sous 0), bail levé |
| **plantage ou arrêt du processus entre 1 et 3** | l'incrément reste et le bail expire seul après 15 s : le comportement est **pessimiste**, jamais optimiste |

Les requêtes simultanées voient le bail et sont refusées **sans réseau** : au plus une liaison est en vol pour un compte, et jamais plus de N mots de passe faux ne sont
envoyés entre deux succès ou deux expirations de verrou. Aucune requête n'attend un verrou pendant le réseau.

**Règles pour la DSI** (section 5) : `N ≤ S − 2` (les autres appareils de l'agent consomment le même compteur d'annuaire) et `verrou ≥ W + 5` (sinon deux cycles d'essais tombent dans la même fenêtre
d'observation d'AD). Illustration : S = 5, W = 30, N = 3, verrou 35 min : l'application ne cause jamais plus de 3 échecs par fenêtre d'AD.

**Sous-codes d'AD** : en v1 **tout code 49 compte** (position pessimiste, simple). Si la recette confirme que certains sous-codes (532, 773, 533, 701, 530, 775) n'incrémentent pas le
compteur d'AD, on les exemptera dans un tuple de la fonction de traduction (changement d'une ligne) : un agent au mot de passe expiré ne sera plus suspendu inutilement.

> **Écart d'implémentation** : au N-ième mot de passe, la suspension complète est posée dès la transaction 1 (annexe E, E1).

### 8.4 Déblocage par un administrateur

`services.unlock` : pour tout compte `failed_logins = 0`, `locked_until = NULL` (inchangé) ; pour un compte annuaire en plus `ldap_locked_until = NULL` et
`ldap_failures = min(ldap_failures, N − 1)`. Le compteur d'AD, lui, n'est pas remis à zéro : donner N nouveaux essais pourrait verrouiller le compte dans l'annuaire.
L'agent a donc **un seul** essai après un déblocage ; s'il se trompe, la suspension revient (à documenter dans le guide administrateur).
Le bouton « Débloquer » (`can_unlock`) s'affiche si un verrou de code **ou** `ldap_locked_until` est dans le futur, ou si `failed_logins > 0` ; **jamais** à cause de
`ldap_failures` seul (sinon il resterait affiché après un déblocage à N − 1).

> **Écart d'implémentation** : le déblocage ne lève pas le bail d'un échange en cours (annexe E, E2). Il lève en revanche la suspension posée d'avance
> pendant l'échange du N-ième mot de passe : dans ce seul cas, deux liaisons peuvent être en vol pour un compte (N + 1 mots de passe, comme R11).

### 8.5 Ce que la conception ne fait volontairement PAS

| Idée | Décision | Motif |
|---|---|---|
| Verrou de ligne tenu pendant la liaison | non | remplacé par le bail (8.3) |
| Compteur de liaisons **par adresse IP** dédié | non | les agents partagent sans doute l'adresse publique de la mairie ; sans second facteur aucune liaison n'est de toute façon possible |
| Disjoncteur **global** qui suspend toutes les liaisons au-delà de N échecs | non | levier de déni de service sur tous les agents |
| Fenêtre glissante pour le budget | non | le compteur consécutif avec verrou ≥ fenêtre + 5 minutes donne la même garantie |
| Plancher de durée des échecs | non | D14 |
| Vérifier le code TOTP **après** la liaison | non | c'était la v1 : oracle de mots de passe de domaine, pulvérisation et levier de verrouillage (revue A1) |
| Verrou plat de 30 min sur les codes TOTP faux | non | la politique locale progressive existante est conservée (D13) |
| Restriction par réseau (`RESCO_LDAP_ALLOWED_NETWORKS`) | non en v1 | l'accès depuis Internet est une exigence du porteur (professeurs à domicile) ; le second facteur obligatoire joue le rôle que jouerait le filtrage. La DSI reste libre de filtrer l'accès au site (mesures.md n°19) |

---

## 9. Provisionnement, rôles, administration

### 9.1 Principe

L'administrateur **crée le compte dans l'application** comme aujourd'hui (nom, rôle, professeur associé, périmètre, habilitation « coordonnées »). Le rôle, le
périmètre et le professeur associé **ne viennent jamais de l'annuaire** : c'est la règle qui garantit qu'une modification de groupe côté DSI ne donne pas accès à des
données de mineurs. Le groupe de l'annuaire est une **condition d'admission** (oui/non), exprimée dans `RESCO_LDAP_USER_FILTER`. **Un administrateur est toujours un compte local** (D18).

### 9.2 Création d'un compte annuaire (`AccountForm`)

1. Deux champs **hors modèle**, visibles **seulement** si la fonction est activée : « Mode de connexion » (compte local avec invitation / annuaire de la collectivité) et « Adresse dans l'annuaire » (laisser vide si c'est
   l'adresse e-mail du compte). **`auth_source` et `external_id` n'entrent jamais dans `Meta.fields` ni dans `update_fields`** : le formulaire ne peut donc pas réécrire la source à partir d'une copie périmée.
   Valeur postée alors que la fonction est désactivée : ignorée.
2. `clean()` : si « annuaire » et rôle administrateur : « Un administrateur doit avoir un compte local : c'est le compte de secours si l'annuaire tombe en panne. » ; sinon `services.lookup_directory_entry(adresse)` (vraie recherche avec le compte de
   service). `found` : identifiant retenu ; `not_found` : « Aucune entrée de l'annuaire ne correspond à cette adresse (ou l'agent n'est pas dans le groupe d'accès). » ; `ambiguous` : « Plusieurs entrées correspondent : précisez l'adresse ou demandez à la DSI de corriger l'annuaire. » ; `unavailable`, `service_rejected`, `misconfigured` : « L'annuaire ne
   répond pas pour le moment : le rattachement ne peut pas être vérifié, réessayez plus tard. » Si un autre compte utilise déjà cet identifiant : refus.
3. `save()` dans `transaction.atomic()` : mot de passe local rendu inutilisable, source et identifiant posés par `services.switch_auth_source`, e-mail d'**activation** mis en file (type `staff_ldap_welcome`, avec le lien de 4.3), journal
   `admin_user_created` avec la source. L'`IntegrityError` d'une création simultanée est rattrapée et devient une erreur de formulaire (plus d'erreur 500).
4. Message de succès : « Compte créé et relié à l'entrée « {nom affiché} » de l'annuaire. » (le nom n'est ni stocké ni journalisé). C'est le contrôle visuel de l'administrateur contre un rattachement à la mauvaise entrée.
5. Une modification ordinaire d'un compte annuaire (rôle, périmètre…) **n'appelle pas l'annuaire** (l'administration ne dépend pas de sa disponibilité). Passer un compte annuaire au rôle administrateur est refusé (même message). L'adresse e-mail du compte reste modifiable : elle n'a **aucun effet** sur l'identité d'annuaire (l'identifiant épinglé fait foi) ; l'e-mail d'activation part à la nouvelle adresse.

### 9.3 Page « Relier à l'annuaire » (`user_ldap_link`, confirmation POST + CSRF, administrateur seulement)

Sert à **passer un compte local à l'annuaire** et à **relier de nouveau** un compte déjà annuaire (entrée recréée, migration de l'annuaire, mauvais rattachement).
Champs : adresse dans l'annuaire (préremplie avec l'e-mail du compte), case « Réinitialiser aussi la double authentification (recommandé si la personne derrière l'entrée a changé) »,
**cochée par défaut pour une re-liaison**. Effet via `services.switch_auth_source` : recherche et épinglage du nouvel identifiant (un identifiant déjà pris par un autre compte est refusé), compteurs remis à zéro, sessions fermées, journal `admin_auth_source_changed` ou
`admin_ldap_relinked` (acteur, préfixe de 8 caractères de l'ancien et du nouvel identifiant, jamais l'identifiant entier). Le nom de l'entrée est affiché dans le message de succès ; si le nom affiché ne ressemble pas à celui du compte, l'administrateur re-lie.

### 9.4 Page « Repasser en local » (`user_ldap_unlink`, confirmation POST + CSRF)

Identifiant d'annuaire effacé, mot de passe laissé inutilisable, **invitation envoyée automatiquement** (lien signé, comme pour un nouveau compte local), compteurs remis à zéro, sessions fermées, TOTP conservé.
Soumise à la limite d'envois d'e-mails (`allow_mail_action`). C'est la réponse type à « mon mot de passe d'annuaire a expiré / je n'ai pas de poste du domaine » : **en un geste**.

### 9.5 Effets d'une bascule (D8)

| Sens | Effets |
|---|---|
| **local vers annuaire** (rôle différent d'administrateur) | recherche et épinglage (échec = bascule refusée) ; mot de passe local rendu **inutilisable** (les jetons d'invitation et de réinitialisation déjà émis meurent) ; `failed_logins`, `locked_until`, `ldap_failures`, `ldap_locked_until` remis à zéro ; **sessions fermées, y compris l'étape intermédiaire** ; **TOTP conservé** : s'il existe, l'agent se connecte tout de suite sur la page annuaire avec son code (l'e-mail `staff_ldap_welcome` l'en informe, sans lien) ; sinon l'e-mail contient le lien d'activation |
| **annuaire vers local** | identifiant effacé ; mot de passe inutilisable jusqu'à l'invitation ; invitation envoyée ; compteurs remis à zéro ; sessions fermées ; TOTP conservé |
| **annuaire vers annuaire** (re-liaison) | nouvel identifiant ; compteurs remis à zéro ; sessions fermées ; double authentification réinitialisée si la case est cochée, avec e-mail d'activation |

`services.switch_auth_source(account, new_source, external_id="", reset_mfa=False, by=None, request=None)` s'exécute dans `transaction.atomic()` avec `select_for_update` sur le compte, écrit des `update_fields`
**explicites** (`password`, `auth_source`, `external_id`, `failed_logins`, `locked_until`, `ldap_failures`, `ldap_locked_until`, plus les champs TOTP si `reset_mfa`), puis `end_sessions`, puis l'e-mail ; il refuse (`ValueError`) un administrateur vers l'annuaire.

> **Écart d'implémentation** : une re-liaison à la même entrée applique la règle du déblocage au lieu de remettre les compteurs à zéro (annexe E, E3).

### 9.6 Garde-fous

- **Administrateur = compte local** (formulaire **et** contrainte de base). `check_admin_guard` (dernier administrateur actif) reste **inchangé** et suffit : puisque tout administrateur est local, il reste toujours un compte de secours tant qu'il reste un administrateur. Pas de `check_fallback_admin`, pas d'interdiction de changer son propre mode (un administrateur ne peut pas devenir annuaire).
- Le compte de secours doit **pouvoir se connecter** : `ldap_check` avertit s'il y a moins de **deux** administrateurs locaux actifs avec double authentification confirmée (téléphone perdu = seule issue : `resetmfa` en ligne de commande par root).
- `createadmin` crée toujours un administrateur local (inchangé).

### 9.7 Affichage et actions selon la source

| Élément | Comportement |
|---|---|
| Badge « Invitation en attente » | `account.is_invited` aux **cinq** endroits de `views_admin.py` et au gabarit de la fiche (compteur du tableau de bord, filtre « invitation », ligne de liste, `account_actions`, fiche) ; pour un compte annuaire le badge se lit « Activation en attente » |
| `can_invite` | `is_invited` ; pour un compte annuaire, bouton « Renvoyer l'e-mail d'activation » |
| `can_password_link` | **faux** pour un compte non local |
| `can_reset_mfa` | inchangé ; pour un compte annuaire, la réinitialisation envoie aussitôt l'e-mail d'activation |
| `can_unlock` | voir 8.4 |
| Fiche | source affichée ; « Relier à l'annuaire » / « Repasser en local » ; l'identifiant n'est jamais affiché en entier (8 premiers caractères) |
| Journal d'administration | libellés des nouveaux événements, détails et du type d'e-mail `staff_ldap_welcome` |

### 9.8 Comptes locaux

Inchangés : invitation par e-mail, mot de passe Argon2id, mot de passe oublié, page `/gestion/connexion`. La source est lue en base après la recherche par e-mail, jamais choisie par une saisie ; **choisir la mauvaise page** donne simplement le message unique.

---
## 10. Double authentification

### 10.1 Règles

- **TOTP obligatoire pour toutes les sources.** Il n'existe aucune variable, aucun réglage, aucun bouton qui l'évite. `login()` n'est appelé qu'à un seul endroit (`complete_login`), après un code TOTP valable.
- **Compte annuaire déjà activé** : le code est vérifié **avant** la liaison (`totp.verify`, sans effet de bord), puis **consommé** après la liaison réussie par le `consume_code` existant (`UPDATE` conditionnel anti-rejeu). Un code rejoué ou consommé entre-temps donne le message unique.
- **Compte annuaire sans double authentification** : seul le lien d'activation ouvre `mfa_setup` (4.3). `enroll()` et `mfa_setup` ne changent pas.
- **Échecs de code** : `register_failure` existant, pour toutes les sources (5 échecs puis verrou de 1, 5, 15, 60 minutes). Les mots de passe d'annuaire ont leur propre budget (section 8) : une faute de frappe de code ne suspend plus l'accès à l'annuaire.
- Pas d'option « l'annuaire impose déjà un second facteur » : une liaison simple ne le prouve pas (D4).

### 10.2 Réinitialisation (téléphone perdu ou volé)

`services.reset_mfa` (action de l'administrateur ou commande `resetmfa` en ligne de commande) : supprime le secret, ferme les sessions **et l'étape intermédiaire**, et, pour un compte
annuaire, **envoie aussitôt l'e-mail d'activation** (lien signé). La personne suit le lien, saisit son mot de passe d'annuaire, enregistre un nouveau téléphone. Tant que ce n'est pas fait, la page annuaire
refuse le compte (message unique). Un attaquant qui connaîtrait le mot de passe d'annuaire ne peut rien enregistrer sans le lien, donc sans la boîte e-mail de l'agent.

### 10.3 Limites assumées

- Le TOTP n'est pas résistant à l'hameçonnage en temps réel (un faux site relayant mot de passe et code à la volée) : c'est déjà le cas des comptes locaux. WebAuthn serait l'évolution.
- Un détenteur du téléphone qui devine le mot de passe d'annuaire est limité à N essais par fenêtre (section 8).

---

## 11. Départ d'un agent, mots de passe, sessions

### 11.1 Départ et changements côté annuaire

| Cas | Effet |
|---|---|
| Entrée désactivée, retirée du groupe d'admission ou supprimée | après un code valable : « compte plus reconnu » (`ldap_not_found`) ou refus 49 ; **session déjà ouverte : jusqu'à 8 h** |
| Entrée **recréée** avec la même adresse (nouvelle personne ou même personne) | l'ancien identifiant est **introuvable** : refus. L'administrateur décide de « Relier à l'annuaire » après avoir vérifié l'identité (le nom de l'entrée s'affiche) |
| Adresse **réattribuée** à une autre personne | l'identifiant épinglé ne bouge pas : **aucune reprise possible** |
| Entrée renommée ou déplacée, adresse changée | la connexion reste valable (l'identifiant est identique) |
| Désactivation du compte **dans l'application** | `is_active = False` ; les sessions sont fermées (`end_sessions`) ; procédure de départ : désactiver aussi dans l'application |

Limite assumée (D19) : pas de contrôle automatique. **Revue trimestrielle** : `sudo resco-manage ldap_check --comptes` liste les comptes annuaire dont l'entrée est introuvable (départ, groupe retiré, entrée recréée).

### 11.2 Mots de passe, invitations, « mot de passe oublié » pour un compte annuaire

- `password_change` : redirection vers l'accueil avec « Votre mot de passe est géré par l'annuaire de la collectivité : adressez-vous à la DSI. », **avant** toute lecture du formulaire ; le lien « Modifier mon mot de passe » du menu « Mon compte » (`core/templates/resco/_account_links.html`) n'est affiché qu'aux comptes locaux.
- `password_reset_request` : réponse, journal et délais **identiques** à ceux d'un compte inconnu ; aucun e-mail pour un compte annuaire. `services.send_password_reset` lève `ValueError` pour un compte non local (défense en profondeur : un futur appelant ne peut pas afficher « lien envoyé » pour rien).
- `_choose_password` (invitation et réinitialisation) : un compte non local est traité comme un lien invalide.
- `send_invitation` d'un compte annuaire : aucun jeton de mot de passe ; e-mail `staff_ldap_welcome` avec le lien d'activation de 4.3 (ou, si la double authentification est déjà activée, sans lien, avec l'adresse de la page annuaire).

---

## 12. Indisponibilité de l'annuaire, délais, supervision

### 12.1 Comportement

| Situation | Comportement |
|---|---|
| Annuaire éteint, réseau coupé, certificat expiré ou non reconnu, nom d'hôte différent, DNS muet | `unavailable` ; **aucune erreur 500** ; message « ne répond pas » (après le code valable) ; événement `ldap_unavailable` (au plus 3 par 10 min et par type) ; disjoncteur 30 s |
| Annuaire muet (accepte la connexion, ne répond pas) | délai de 3 s, puis idem |
| Compte de service refusé (mot de passe changé, compte verrouillé ou expiré) | `service_rejected` ; **disjoncteur de 1 heure** pour ne pas verrouiller le compte de service en le martelant ; événement `ldap_service_rejected` |
| Un compte **local** pendant ces pannes | se connecte normalement (jamais de liaison, jamais de disjoncteur) |
| Un compte **annuaire** pendant ces pannes | refusé ; **ne bascule jamais** sur un mot de passe local (il n'en a pas, la base l'impose) |
| Fonction désactivée alors que des comptes annuaire existent | page annuaire absente (404) ; l'administrateur repasse les comptes nécessaires en local, un par un |

### 12.2 Délais bornés (correction de la v1)

Les délais de `ldap3` ne bornent ni la boucle sur les adresses d'un nom ni la résolution DNS (revues A10, B1). Mesures :

1. `mode=IP_V4_ONLY` et **une seule adresse** de contrôleur ; `ldap_check` avertit si le nom se résout en plus de 2 adresses IPv4 (chaque adresse injoignable coûte 3 s).
2. `connect_timeout = min(3, reste du budget de 10 s)` avant chaque ouverture.
3. **Résolution DNS bornée** : recommander à la DSI l'inscription du contrôleur dans `/etc/hosts` de la VM (le nom reste celui du certificat) ; en complément, `Environment=RES_OPTIONS=timeout:1 attempts:2` dans `deploy/systemd/resco.service` (à vérifier sur Debian 13 : le résolveur local peut avoir ses propres délais). `ldap_check` chronomètre la résolution et avertit au-delà de 200 ms.
4. **Pire cas** pour une tentative : environ 15 s (deux ouvertures de 2 adresses mortes, bornées par le budget), sous les 30 s de `gunicorn`. Avant la correction : 12 s pour une seule ouverture avec 4 adresses.
5. Seul un détenteur du second facteur peut déclencher une tentative réseau : **un attaquant anonyme ne peut plus figer les trois processus** (qui servent aussi les familles). Un annuaire en panne et des agents qui réessaient restent un risque d'exploitation, d'où les mesures 1 à 4 et le disjoncteur.
6. Recette obligatoire : « couper le DNS vers le contrôleur puis tenter 10 connexions avec un code valable : le site public reste réactif ».

> **Écart d'implémentation** : la résolution DNS est bornée par l'application elle-même, `RES_OPTIONS` ne suffisant pas (annexe E, E6).

### 12.3 Disjoncteurs par processus (D15)

Deux états en mémoire : `unavailable` (30 s) et `service_rejected` / `misconfigured` (1 h). Ils sont **remis à zéro** par un redémarrage, un `reload` et le recyclage des processus (`--max-requests 1000`) : jusqu'à trois tentatives de plus (une par processus) contre un compte de service refusé après une
correction. C'est voulu après correction du mot de passe du compte de service (inutile de redémarrer deux fois) ; si le seuil de verrouillage du compte de service est ≤ 3, la DSI doit l'exempter (question 7).
Une base de données comme mémoire commune a été écartée : sans attaquant anonyme capable de déclencher le réseau, elle n'apporte que du code.

> **Écart d'implémentation** : un seul disjoncteur par processus, qui garde le statut de la panne qui l'a ouvert (annexe E, E4 et E5).

### 12.4 Visibilité pour l'administrateur et la supervision

- Événements du journal (section 13) ; `GET /sante` ajoute `checks.ldap_incidents_15min` (nombre d'événements `ldap_unavailable`, `ldap_service_rejected`, `ldap_config_error` des 15 dernières minutes, liste `core.security.LDAP_INCIDENT_EVENTS`), **sans changer `status`** : un incident
  annuaire ne déclenche pas l'alerte « site en panne » de `check_http -s '"status": "ok"'`. La clé est **absente** quand la fonction est désactivée. `docs/exploitation/supervision.md` documente une **alerte distincte, en heures ouvrées**.
- `/sante` n'ouvre **jamais** de connexion réseau (la supervision a un délai de 5 s) : il ne signale que les incidents vus par de vraies tentatives.
- **Contrôle actif** (D20) : `ldap_check` et le minuteur `resco-ldap-check.timer` (facultatif, chaque jour) : un échec ou une expiration proche (certificat du contrôleur ou autorité à moins de 30 jours) place l'unité en état `failed`, visible par la supervision existante
  (`systemctl is-failed`, `supervision.md` §4), et c'est le seul test exécuté sous le **bac à sable réel** du service (l'appel par `resco-manage` passe par `runuser` et ne le reproduit pas).

---

## 13. Journalisation et RGPD

### 13.1 Événements de sécurité (noms de 40 caractères au plus)

| Événement | Quand | Détail enregistré |
|---|---|---|
| `login_failed` (existant) | tout échec de connexion | `reason` (liste en 4.5), `email_fp` (empreinte, jamais l'adresse), `source` = `ldap`, `detail` (liste blanche 7.4) |
| `login_password_ok` (existant) | liaison acceptée | `source` |
| `account_locked` (existant) | verrou posé (codes faux **ou** budget d'annuaire) | `minutes`, `failures`, `source` |
| `ldap_unavailable` | réseau, DNS, TLS, délai, disjoncteur, code inattendu, relecture impossible | `cause` (liste blanche : `timeout`, `network`, `dns`, `breaker`, `tls_*`, `search_<n>`, `agent_bind_<n>`, `reread_<n>`) |
| `ldap_service_rejected` | compte de service refusé | `step` : `bind` ou `search` |
| `ldap_config_error` | configuration fautive | `problem` (catégorie) |
| `ldap_identity_mismatch` | identifiant relu différent | — |
| `admin_auth_source_changed` | bascule de source | `changes.auth_source.old/new`, `by`, préfixes de 8 caractères des identifiants |
| `admin_ldap_relinked` | nouvel identifiant épinglé | `by`, préfixes de 8 caractères |
| `ldap_check_bind` | essai d'un mot de passe réel par `ldap_check --mot-de-passe` | — |

Les événements d'alerte `ldap_*` sont plafonnés par `security.allow("ldap-log:<type>", 3, 600)` : une panne ou une attaque ne remplit pas le journal. Chaque ligne porte la date, l'adresse IP **du client** (pas celle de la VM), l'empreinte de l'identifiant et le compte s'il est connu.
**La DSI ne voit que l'adresse de la VM** dans ses journaux de contrôleur : sur demande, l'application fournit horodatage (à la seconde, **communiqué en UTC**) et adresse source des tentatives pour rapprocher les événements Windows **4625** (échec d'ouverture de session) et **4740** (verrouillage). L'événement 4771 est propre à
Kerberos et ne concerne pas une liaison LDAP simple ; **que l'adresse source figure bien dans ces événements est à vérifier à la recette**.
Ne sont **jamais** journalisés : mot de passe, DN, URI, texte d'une exception, identifiant d'entrée complet, nom affiché, sous-code AD brut.

### 13.2 Données personnelles

| Donnée | Lue dans l'annuaire | Stockée en base | Durée |
|---|---|---|---|
| Existence de l'entrée correspondant à l'identifiant épinglé | oui (compte de service) | non | — |
| Identifiant immuable (`objectGUID` / `entryUUID`) | oui (rattachement, puis à chaque connexion) | oui, `external_id` (donnée d'identification pseudonyme rattachée au compte) | tant que le compte est annuaire ; effacé à la bascule en local |
| Nom affiché (`displayName` ou `cn`) | **au rattachement seulement**, pour l'afficher à l'administrateur (contrôle visuel) | **non** (ni base, ni journal) | durée de la requête |
| DN, adresse de l'annuaire, groupes, état du compte | non (le filtre est évalué côté serveur, rien n'est renvoyé) | non | — |
| Mot de passe d'annuaire | transite par la mémoire du processus pour être transmis | **jamais** (ni clair, ni haché, ni cache, ni session, ni journal) | durée de la requête |
| Source de connexion, compteurs d'annuaire | — | oui | durée du compte |
| Événements | — | oui, journal de sécurité | 12 mois (purge existante) |

À inscrire dans `docs/securite/registre-rgpd.md` : nouveau flux entre l'application et l'annuaire de la collectivité (la DSI reçoit l'identifiant épinglé et le mot de passe saisi ; même responsable de traitement), catégories de données, mesures. À faire valider par le DPO.
**Décision RSSI / DSI avant mise en service** (porte G0, section 19) : une application exposée à Internet reçoit des mots de passe de domaine valables ailleurs (messagerie, VPN, postes). Mesures : mot de passe jamais conservé, aucun envoi sans second facteur, durcissement systemd existant, fonction désactivée par défaut, interrupteurs d'arrêt
(16.2). Alternative à proposer au RSSI : OIDC, qui évite que l'application voie le mot de passe.

---

## 14. Commande de diagnostic `ldap_check`

`python manage.py ldap_check [--email adresse] [--mot-de-passe] [--comptes] [--silencieux]` ; en production : `sudo resco-manage ldap_check`. Fichier : `accounts/management/commands/ldap_check.py`, couche d'affichage mince sur `directory.diagnose()`. Sortie sur `self.stdout` (la règle de lint interdit `print`).
**Aucune écriture en base** (sauf l'événement `ldap_check_bind`), aucun compteur touché, les disjoncteurs sont contournés (`reset_state()` dans ce processus seulement). Fonction désactivée : « rien à vérifier », code 0.
**Codes de sortie** : 0 tout va bien ; 1 échec ; 2 avertissements seuls. Le minuteur traite tout code non nul comme un échec. `--silencieux` n'affiche que les anomalies.

| Étape | Contenu | Aide affichée en cas d'échec |
|---|---|---|
| 1. Configuration | fonction activée ? problèmes de `config_problems()` (URI, autorité, compte de service, base, filtre équilibré, attribut, S et W, caractères interdits du mot de passe de service) ; affiche N et le verrou déduits ; avertit si S = 3 (N = 1) | variable à corriger |
| 2. Autorité | fichier lisible, nombre de certificats, expiration la plus proche | « fichier absent ou vide » ; « expire dans N jours » (avertissement sous 30 jours) ; rappel : un fichier DER se convertit par `openssl x509 -inform der -in ca.cer -out ldap-ca.pem`, chaîne complète dans le même fichier |
| 3. Résolution du nom | durée, nombre d'adresses | avertit au-delà de 200 ms ou de 2 adresses IPv4 ; conseille `/etc/hosts` |
| 4. Transport | connexion, version TLS, nom présenté, **SAN DNS présent**, jours avant l'expiration du certificat du contrôleur, StartTLS le cas échéant | **traduction des refus** : « signature SHA-1 trop faible », « clé RSA trop courte (1024) », « autorité sans identifiant de clé (AKI) », « nom d'hôte différent du SAN », « certificat expiré », « autorité inconnue », « certificat sans SAN (CN seul) : à régénérer », « délai dépassé », « port fermé ou pare-feu » |
| 5. Compte de service | liaison, durée | « refusé : mot de passe changé, compte verrouillé ou expiré ? » |
| 6. Recherche d'essai | recherche avec le **vrai** filtre, `size_limit=1` : base trouvée, filtre accepté, durée | « base introuvable », « filtre refusé » (une erreur de syntaxe est détectée côté client, P20), « droits de lecture insuffisants » |
| 7. Recette | avertit si le filtre ne contient aucun critère de groupe (`memberOf`) ; compte les administrateurs **locaux** actifs avec TOTP confirmé (**avertit sous 2**) ; compte les comptes annuaire | — |
| 8. `--email` | recherche de l'entrée : statut, **nom affiché (dans le terminal seulement)**, compte applicatif rattaché à cet identifiant, identifiant concordant / différent / absent (8 premiers caractères seulement) | — |
| 9. `--comptes` | pour chaque compte annuaire de l'application : `find_entry(external_id)` ; liste ceux dont l'entrée est introuvable (revue des départs) ; ne lie **jamais** un agent | — |
| 10. `--mot-de-passe` (avec `--email`) | **garde-fous** : demande le mot de passe par `getpass`, **refuse** si l'adresse correspond à un compte de l'application (réel ou non) sauf `--meme-pour-un-vrai-compte`, demande une confirmation explicite (« chaque échec compte dans le verrouillage de l'annuaire »), **un seul essai par exécution**, au plus 2 par heure et par adresse (compteur de limitation), journalise `ldap_check_bind` ; exécute `lookup` puis `authenticate` pour l'entrée trouvée et affiche statut et catégorie | — |

**Minuteur facultatif** : `deploy/systemd/resco-ldap-check.service` (`oneshot`, même durcissement que `resco-scheduler.service`, `ExecStart=... manage.py ldap_check --silencieux`) et `resco-ldap-check.timer` (quotidien). Ils sont **installés mais non activés** ;
l'activation fait partie de la mise en service (16.1). `RESCO_TIMERS` (`scripts/lib/release.sh`) n'est pas modifié.

> **Écart d'implémentation** : la recherche d'essai (étape 6) échoue si le filtre ne retient aucune entrée (annexe E, E7).

---
## 15. Stratégie de tests

Principe : **la logique se teste avec des simulations, le protocole et le TLS avec un vrai serveur, les particularités d'Active Directory avec un faux annuaire écrit à la main**, et la recette finale se fait sur l'annuaire réel de la DSI.
Aucun test existant n'est modifié (sauf une ligne ajoutée à `administration/tests/admin_helpers.py`) ; tout est ajouté. La classe de base des tests LDAP appelle `directory.reset_state()` dans `setUp` et `tearDown` (le module garde des disjoncteurs en mémoire).

> **Écart d'implémentation** : une seconde ligne existante est modifiée, comme le demande T10, dans `reports/tests/test_export_all.py` (annexe E, E16).

### 15.1 Couche 1 : simulations (CI normale, sans réseau)

| Cible | Outil | Ce qui est prouvé |
|---|---|---|
| **Règle d'or** de la page annuaire | `unittest.mock.patch` sur `accounts.directory.authenticate` | **jamais appelée** pour : compte inconnu, inactif, verrouillé par des codes, local, sans double authentification, code faux, code absent, code périmé, code rejoué, compte désactivé entre-temps, adresse saisie sur la mauvaise page ; appelée **une fois** pour un code valable |
| Parcours de la page annuaire | patch de `authenticate` / `lookup` | statuts → raisons (4.5), événements, messages unique et précis, aucune erreur 500 (y compris `authenticate` qui lève), comptes locaux inchangés pendant une panne, un seul appel à `login()` |
| **Budget et bail** | `TransactionTestCase`, deux ou trois threads, `authenticate` patchée | trois requêtes simultanées pour un même compte = **un seul appel** ; incrément gardé pour 49 et pour un mot de passe parti sans réponse ; incrément rendu pour toute erreur antérieure à l'envoi ; **processus tué entre les transactions** (exception non rattrapée dans `authenticate`) : l'incrément reste et le bail expire seul ; verrou au multiple de N ; déblocage à N − 1 ; `can_unlock` ; table `lock_policy` (S, W) → (N, verrou), S ≤ 2 fermée |
| Fabrique de connexion | espions sur `ldap3.Tls`, `Server`, `Connection` | chaque réglage de 7.3 ; mot de passe en **octets** ; `IP_V4_ONLY` ; SNI ; `read_only` ; `connect_timeout = min(3, reste)` ; aucun `CERT_NONE` |
| Recherche, liaison, relecture | **faux annuaire écrit à la main** (classe de test) | filtre de rattachement échappé (`*`, `(`, `)`, `\`, NUL, `)(uid=*))(|(uid=*`) ; **filtre d'identifiant** (octets `\xx` pour `objectGUID`, UUID texte pour `entryUUID`) ; deux entrées pour un identifiant = `misconfigured` ; DN de liaison = DN renvoyé (virgule échappée transmise octet pour octet) ; `searchResRef` ignorée ; codes 4, 10, 32, 50, 53 ; **test paramétré sur tous les codes de 0 à 122** : seuls 0 et 49 peuvent produire autre chose qu'un refus générique ; zéro entrée avec code 0 = `not_found` ; `objectGUID` binaire little-endian → UUID ; identifiant relu différent ; relecture impossible ; `external_id` vide ou mal formé et mot de passe vide/espaces/NUL = **zéro appel réseau** ; disjoncteurs (horloge `monotonic` simulée) ; `unbind` appelé même sur exception ; contrôle du SAN (certificat sans SAN refusé) |
| Sous-codes d'AD | même faux annuaire | messages `80090308: LdapErr: DSID-0C09044E, comment: AcceptSecurityContext error, data 52e\|52f\|530\|531\|532\|533\|701\|773\|775` → catégories `ad_*` ; **jamais affichés** ; sous-code `52e` aussi pour un compte inconnu |
| Fuites | mot de passe sentinelle (« SENTINELLE-PW-7F3 ») + exception à chaque étape | absent de `caplog`, `SecurityEvent`, rapport d'erreur 500 (`ExceptionReporter`, variables locales), réponse HTTP, sessions, table de limitation |
| Pièges `ldap3` sans serveur | tests-sentinelles | P1 : `validate_simple_password(b'Mot2\xc2\xb2passe')` renvoie les mêmes octets et la version `str` renvoie `b'Mot22passe'` (échoue bruyamment si la bibliothèque change) ; P18 : niveau de journal de la bibliothèque `OFF` après import |
| Fonction désactivée (D2) | **sous-processus** `python -I` sans `RESCO_LDAP_URI` | `ldap3` et `pyasn1` absents de `sys.modules` après une connexion locale (un test in-process échoue dans la suite complète, la découverte importe tous les modules de test) ; route annuaire = 404 ; aucune chaîne « annuaire », « LDAP », « Active Directory » dans les pages de connexion ; pas de clé `ldap` dans `/sante` ; pas de champ de mode dans les formulaires |
| **Régression locale avec LDAP activé** | sous-classes des classes existantes (`LoginPageTests`, `LoginSuccessTests`, `LoginFailureTests`, `LockoutTests`, `RateLimitTests`, `PasswordResetRequestTests`, `InvitationTests`, `ResetMfaTests`, `UnlockTests`, `PagesTestCase` et ses sous-classes `ContentSecurityTests`, `AccessibilityTests`, `TitleTests`) avec `override_settings` LDAP valide et `directory.*` patché pour lever `AssertionError` | tout compte local se comporte à l'identique et n'appelle jamais l'annuaire ; la page de connexion se rend avec LDAP activé (lien, aide) |
| Modèle | tests de base | 4 contraintes (dont mot de passe inutilisable et administrateur local) ; `set_password` refusé ; `is_invited`, `invited()` ; migration réversible et `db_default` ; comptes existants locaux |
| Services et activation | tests | 4.3 de bout en bout ; lien forgé ou expiré ; lien d'invitation d'un compte annuaire inerte ; `mfa_setup` inaccessible autrement ; `reset_mfa` envoie l'activation ; `end_sessions` ferme l'étape intermédiaire ; `send_password_reset` lève |
| Administration | tests | création annuaire (`found`, `not_found`, `ambiguous`, `unavailable`) ; administrateur refusé ; `IntegrityError` rattrapée ; `AccountForm` n'écrit jamais la source (test de concurrence existant inchangé) ; pages de liaison et de retour en local (effets de 9.5) ; `is_invited` aux cinq endroits ; journal |
| Confinement | analyse statique par **`ast`** des fichiers `.py` hors dossiers de tests | seul `accounts/directory.py` importe `ldap3` et `pyasn1` (nœuds `Import`/`ImportFrom`) ; `django.contrib.auth.login` appelé seulement dans `complete_login` (nœud `Call`) ; aucun `CERT_NONE`, `auto_bind=True`, `valid_names`, `version=`, `repr` d'une connexion, `set_library_log_*` ; commentaires et docstrings ignorés (la v1 par expressions régulières produisait des faux positifs permanents : `complete_login(`, `client.login(`) |

### 15.2 Couche 2 : banc OpenLDAP réel (`scripts/banc-ldap/`, tests `accounts/tests/test_directory_banc.py`)

Un vrai `slapd` lancé sans privilège sur `127.0.0.1` (ports 3389 / 3636), annuaire `dc=resco,dc=test`, certificats jetables, vérifications autonomes (`selftest.sh`). **En CI, `RESCO_BANC_REQUIS=1` transforme l'ignorance en échec** (un banc ignoré en silence ne prouve rien) ; tâche CI séparée ; scripts du banc ajoutés au `shellcheck`.
Ce que seul un vrai serveur prouve :

- LDAPS et StartTLS avec la bonne autorité ; refus avec une autre autorité, un nom absent du SAN, un **certificat sans SAN (CN seul), à ajouter au banc**, un serveur TLS 1.1 ; StartTLS retiré ou refusé : **aucun** octet de mot de passe envoyé.
- Mot de passe vide : refus **sans** liaison (le journal du serveur `.etat/slapd.log` ne contient aucun `BIND` de l'agent), y compris en mode « permissif ».
- **Identifiant épinglé inconnu : zéro liaison de l'agent** (preuve par le journal du serveur).
- **Recherche par `entryUUID` et par `objectGUID`** (attribut du banc) : trouvé ; entrée renommée : toujours trouvée ; entrée **supprimée puis recréée** (compte `cn=admin` du banc) : **introuvable**.
- Délais : serveur suspendu (`kill -STOP`) → échec dans le budget. Référence (`ou=externe`) : zéro connexion vers l'hôte désigné.
- Verrouillage de l'annuaire (compte `vverrou`, 5 échecs = verrouillé 30 s) : l'application s'arrête **avant** le seuil (N = 3).
- Homonymes et mail partagé (`lookup` = ambigu), désactivé (`pdesactive`), hors groupe (`hgroupe`), groupe imbriqué (`nimbrique`), administratrice (`aadmin`).
- Mots de passe accentués (`elefevre` : NFC passe, NFD refusé) et **`pspecial` (², espace insécable), à ajouter au banc**, pour prouver P1 de bout en bout.
- `ldap_check` contre le banc, en succès et dans chaque cas d'échec, y compris `--comptes`.

### 15.3 Couche 3 : particularités d'Active Directory, simulées

OpenLDAP n'est pas AD. Le faux annuaire de la couche 1 couvre aussi : messages AD réels (sous-codes), `objectGUID` binaire little-endian, DN avec virgule échappée, références de résultat, liaison de service réussie mais recherche refusée (50), latence réglable (80 ms, 400 ms) pour vérifier le budget de 10 s et le pire cas de 12.2. **Pas de test chronométré de médianes** (instable par construction) : la durée n'est plus un contrat (D14).

### 15.4 Couche 4 : recette sur l'annuaire de la DSI (obligatoire avant toute ouverture aux agents)

À exécuter avec `ldap_check` et des comptes de test fournis par la DSI : bon mot de passe avec code ; mauvais mot de passe 3 fois (la DSI constate `badPwdCount` = 3 et que l'application s'arrête avant le seuil) ; **mesure, à la minute, du délai de réinitialisation du compteur sur le contrôleur** ; synchronisation NTP de la VM avec les
contrôleurs ; compte désactivé ; mot de passe expiré ; **mot de passe à changer à la première ouverture (sous-code 773) : vérifier si `badPwdCount` augmente** (sinon exempter 532/773, 8.3) ; compte expiré ; heures de connexion ; compte verrouillé ; compte hors groupe ; groupe imbriqué ; **compte du groupe Protected Users** ; **compte à carte à puce obligatoire** ;
mot de passe avec `²`, accents, espace insécable ; nom d'hôte erroné ; contrôleur coupé ; **DNS coupé : dix connexions avec un code valable, le site public reste réactif** ; certificat vérifié par `ldap_check` (ou `openssl s_client -connect <contrôleur>:636 -CAfile <autorité> -verify_hostname <nom> -verify_return_error -x509_strict` : **sans `-x509_strict`, `s_client` répond « OK » sur une autorité sans AKI que Python refuse**) ;
signature LDAP et liaison de canal (événements 2889 et 3039 à 3041) ; restriction « Se connecter à » du compte de service, avec et sans (sous-code 531 possible sur une liaison simple) ; **relecture de sa propre entrée par un agent** (droit de lecture : point **bloquant**) ; rapprochement des événements 4625 et 4740 avec l'adresse source ; temps de réponse de la règle de chaîne ; renouvellement du PEM sans redémarrage.

### 15.5 Environnements

Le banc a été validé sur Ubuntu 24.04 / OpenSSL 3.0, la production est Debian 13 (Python 3.13.5, OpenSSL 3.5). Rejouer le banc dans le conteneur Debian 13 de la CI. Le contournement AppArmor du banc n'a pas pu être vérifié (AppArmor inactif ici).

---

## 16. Exploitation et dépannage

### 16.1 Mise en service (ordre à respecter)

1. Portes G0 et G1 franchies (section 19) : la DSI confirme qu'un annuaire LDAP existe et fournit nom du contrôleur, fichier de l'autorité, compte de service, base, groupe, seuil et fenêtre ; le RSSI a donné son accord de principe sur le flux (variante A, B ou C).
2. Déposer le PEM : `/etc/resco/ldap-ca.pem`, propriétaire `root:resco`, droits `0640` (conversion d'un `.cer` DER : `openssl x509 -inform der -in ca.cer -out ldap-ca.pem`).
3. Inscrire le contrôleur dans `/etc/hosts` de la VM (recommandé) ; `RES_OPTIONS` est fourni par la version.
4. Renseigner les variables dans `/etc/resco/resco.env` (mot de passe de service de 32 caractères sans caractère spécial), puis `sudo systemctl restart resco`.
5. `sudo resco-manage ldap_check`, puis `--email` d'un agent de test.
6. Créer **un** compte de test annuaire, suivre le lien d'activation, enregistrer le téléphone, se connecter sur la page annuaire.
7. Dérouler la recette de 15.4 avec la DSI. Garder la fonction fermée aux agents tant qu'elle n'est pas terminée (porte G2).
8. `sudo systemctl enable --now resco-ldap-check.timer`.
9. Vérifier **deux** administrateurs locaux avec double authentification confirmée ; planifier l'exercice trimestriel du compte de secours.

### 16.2 Interrupteurs d'arrêt

| Qui | Geste | Effet |
|---|---|---|
| Exploitant | vider `RESCO_LDAP_URI`, puis `systemctl restart resco` | plus aucune trace dans l'interface ; page annuaire absente ; comptes annuaire refusés ; comptes locaux inchangés ; l'administrateur repasse les comptes nécessaires en local |
| DSI | désactiver le compte de service | `ldap_service_rejected`, disjoncteur d'une heure, **aucun verrouillage d'agent** |
| DSI | fermer le flux TCP 636 vers la VM | `ldap_unavailable`, aucun verrouillage |
| DSI | retirer un agent du groupe d'admission | l'agent est refusé (« plus reconnu »), sans code ni redémarrage |

### 16.3 Opérations courantes

| Opération | Procédure |
|---|---|
| Changer le mot de passe du compte de service | **rotation par deux comptes** : créer `svc-resco2`, le tester par `ldap_check`, basculer le fichier d'environnement, redémarrer, supprimer l'ancien. À défaut, annoncer une fenêtre de coupure. Le redémarrage remet aussi à zéro un disjoncteur ouvert |
| Renouveler le certificat d'un contrôleur | rien à faire si la même autorité signe ; sinon **remplacer le PEM de façon atomique** (écrire à côté puis `mv`), **sans redémarrage** (le fichier est relu à chaque poignée de main). Le minuteur quotidien signale une expiration sous 30 jours |
| Changer de contrôleur ou de nom DNS | mettre à jour `RESCO_LDAP_URI` et `/etc/hosts`, vérifier que le certificat porte le nouveau nom en SAN, redémarrer |
| Migration de l'annuaire (nouveaux identifiants) | chaque compte annuaire est « relié de nouveau » (case « réinitialiser la double authentification » décochée si les agents gardent leur téléphone) ; prévoir la fenêtre |
| Départ d'un agent | désactiver le compte **dans l'application** (ferme les sessions) en plus de l'annuaire ; revue trimestrielle `ldap_check --comptes` |
| Agent suspendu dans l'application | « Débloquer » ; l'agent a **un** essai. Si son compte est aussi verrouillé dans l'annuaire : DSI |
| Mot de passe d'annuaire expiré, agent qui n'ouvre jamais de session sur un poste du domaine | « Repasser en local » (une invitation lui est envoyée) |
| Exercice trimestriel du compte de secours | se connecter avec un administrateur local pendant que le flux est coupé (ou le compte de service désactivé) ; conserver mot de passe et secret TOTP du compte de secours dans le coffre de la DSI |

### 16.4 Table de diagnostic

| Symptôme (administrateur) | Cause probable | Action |
|---|---|---|
| Tous les agents annuaire échouent ; `ldap_unavailable` cause `tls_*` | certificat expiré, autorité absente du PEM, nom différent du SAN, certificat sans SAN, signature SHA-1, clé RSA 1024, autorité sans AKI | `ldap_check` étapes 2 et 4 (les causes sont traduites) ; la DSI régénère le certificat |
| `ldap_unavailable` cause `timeout`, `network` ou `dns` | contrôleur éteint, pare-feu, DNS lent | `ldap_check` ; `/etc/hosts` ; la DSI |
| **Tous** les agents échouent, `ldap_unavailable` `reread_<n>` | l'agent ne peut pas lire sa propre entrée (droit de lecture) | la DSI corrige les droits (**pas** « Relier de nouveau ») ; `ldap_check --email ... --mot-de-passe` avec un compte de test |
| `ldap_unavailable` `search_<n>` ou `agent_bind_<n>` | code de résultat inattendu | `ldap_check`, annexe B, la DSI |
| `ldap_service_rejected` | mot de passe du compte de service changé ou expiré, compte verrouillé ou désactivé | corriger, redémarrer (le disjoncteur dure 1 h) |
| `ldap_config_error` | base introuvable, filtre refusé, identifiant illisible, référence reçue | `ldap_check` étapes 1 et 6 |
| Un agent : « plus reconnu » (`ldap_not_found`) | désactivé, sorti du groupe, supprimé, **entrée recréée** | `ldap_check --email` et `--comptes` ; si recréée et identité vérifiée : « Relier à l'annuaire » |
| Un agent : « refusé » répété puis « suspendu » | mot de passe oublié, ancien mot de passe sur un téléphone, mot de passe expiré | patienter ou « Débloquer » ; coordonner avec la DSI ; ou « Repasser en local » |
| Un agent : « Identifiants incorrects » alors que mot de passe et code sont justes | mauvaise page (compte local), double authentification non activée (utiliser le lien), horloge du téléphone, compte verrouillé par des codes faux, compte inactif | contrôler la source du compte et le badge « Activation en attente » ; « Renvoyer l'e-mail d'activation » ; « Débloquer » |
| `ldap_identity_mismatch` | entrée modifiée pendant la liaison (rare) | réessayer ; sinon DSI |
| Plusieurs comptes suspendus en même temps | changement de politique ou de mot de passe imposé côté DSI | liste filtrée « Verrouillés » ; prévenir la DSI |
| Une pluie de `login_failed` depuis une adresse | attaque | limites existantes ; informer la DSI |

---

## 17. Risques résiduels

| # | Risque | Gravité | Traitement |
|---|---|---|---|
| R1 | **L'application valide des mots de passe d'annuaire pour quelqu'un qui possède déjà le téléphone** (ou, à la première activation, la boîte e-mail) : un attaquant anonyme n'a plus ce levier | faible | second facteur avant liaison, budget N, journal ; décision RSSI avant mise en service ; alternative OIDC |
| R2 | Compromission du code de l'application (code écrit par IA, sans test d'intrusion) : capture de mots de passe de domaine saisis après un code valable | élevée | mot de passe jamais conservé, durcissement systemd, fonction désactivée par défaut, interrupteurs, OIDC recommandé à terme |
| R3 | Flux réseau d'une machine exposée vers l'annuaire interne ; **le compte de service lit presque tout l'annuaire** (dans AD, tout compte authentifié le peut ; la délégation sur l'unité d'organisation n'ajoute aucune restriction) ; secret lisible par le groupe `resco` | moyenne | limites réelles : **pare-feu** (seul TCP 636/389 vers les contrôleurs désignés, ni 88, ni 445, ni 135), **interdiction d'ouverture de session** du compte, absence de droit sur les attributs sensibles ; **forme à privilégier : contrôleur en lecture seule en zone démilitarisée ou relais LDAP** ; une VM compromise donne un point d'appui de reconnaissance |
| R4 | Déni de service ciblé : cinq codes faux verrouillent la connexion d'un agent 1 minute, puis 5, 15, 60 (**comportement local, mesures.md n°19**) ; **n'atteint plus l'annuaire** | moyenne à faible | accepté et documenté ; déblocage par l'administrateur ; filtrage d'adresses côté DSI recommandé |
| R5 | Enregistrement du téléphone par un tiers | faible | impossible sans le lien reçu par e-mail ; reste la compromission de la boîte e-mail |
| R6 | Session ouverte d'un agent parti : jusqu'à 8 h ; revue manuelle trimestrielle | faible à moyenne | désactivation dans l'application au départ ; `ldap_check --comptes` ; contrôle automatique en évolution |
| R7 | `ldap3` peu entretenu (dernière stable en 2021) ; `pyasn1` a eu 4 correctifs de sécurité en 2026 | moyenne | épinglage avec empreintes, `pip-audit`, Dependabot, confinement en un fichier ; plan B : `python-ldap` (archive avec roue compilée) ou client maison (~300 lignes) |
| R8 | Comportements d'AD non testables ici (sous-codes, signature LDAP, liaison de canal, règle de chaîne, `objectGUID` réel, stratégies de mots de passe affinées, Protected Users, carte à puce) | moyenne | couche 3 + recette obligatoire (15.4) |
| R9 | Disjoncteurs par processus : remis à zéro par redémarrage, `reload` et recyclage | faible | durée d'une heure ; exemption du compte de service du verrouillage |
| R10 | Un SIEM ou une supervision de la DSI réagit à des échecs de liaison venant d'une même adresse (la VM) et l'isole : **indisponibilité du site entier** | moyenne | déclarer la VM à la DSI ; connaître la réponse automatique (question 14) ; sans second facteur aucune pulvérisation ne part de l'application |
| R11 | Déblocage d'un administrateur : le compteur d'AD n'est pas remis à zéro | faible | un seul essai après déblocage (N − 1) |
| R12 | Délais réseau et DNS non intégralement bornés par `ldap3` | moyenne | IPv4 seul, une adresse, budget de 10 s, `/etc/hosts`, `RES_OPTIONS`, recette « DNS coupé » ; seul un détenteur du second facteur peut déclencher une tentative |
| R13 | **Public réel** : professeurs peu présents au conservatoire, mot de passe expiré qu'ils ne peuvent pas changer, « changer à la prochaine ouverture », cartes à puce | moyenne (usage) | ne rattacher à l'annuaire que ceux qui ouvrent une session sur un poste du domaine ; « Repasser en local » en un geste ; questions 2 et 12 |
| R14 | Licence : `ldap3` est sous **LGPL-3.0** (comme `psycopg`). La licence propriétaire (tâche en cours) doit contenir une clause « composants tiers », ne pas interdire le remplacement de la bibliothèque (roue séparée) ni la rétro-ingénierie de débogage (LGPLv3 art. 4) ; fournir les textes de licence et l'accès à la source correspondante | faible | à intégrer à `THIRD-PARTY-NOTICES.md` (T18) ; **aucun avocat n'a relu ce point** : à faire valider par la collectivité |
| R15 | Python 3.13 / OpenSSL 3.5 refusent SHA-1, RSA 1024, autorité sans AKI ; l'ancien AD CS émet encore du SHA-1 | moyenne | question 5, traduction par `ldap_check`, régénération par la DSI ; en dernier recours une sous-classe documentée de `Tls` relâchant uniquement `VERIFY_X509_STRICT`, **jamais** la chaîne ni le nom |
| R16 | Environnement d'essai différent de la production (Ubuntu 24.04 / OpenSSL 3.0 contre Debian 13 / OpenSSL 3.5) | faible | rejouer dans le conteneur Debian 13 de la CI |
| R17 | Hameçonnage en temps réel (relais du mot de passe et du code) | moyenne (existant) | limite commune à tous les comptes TOTP ; WebAuthn en évolution |
| R18 | Retour arrière : les rattachements sont effacés (migration inversée) | faible | documenté (6.1) ; 20 comptes au plus à relier |
| R19 | Mot de passe d'annuaire collé en forme décomposée (NFD, cas Mac) : refusé, comme sur Windows | faible | aucune normalisation (P1) ; à signaler dans le guide |
| R20 | L'événement d'AD (4625) ne porte pas l'adresse de la VM, ou la porte différemment : le rapprochement promis à la DSI est à vérifier | faible | recette 15.4 |

---

## 18. Évolutions : OIDC, SAML, et ce que cette conception laisse ouvert

### 18.1 Ce qui est déjà prévu pour ne pas bloquer

| Brique | Pourquoi elle sert OIDC / SAML |
|---|---|
| `auth_source` extensible | `AuthSource.OIDC` s'ajoute ; `set_password` et la contrainte `staffuser_ldap_no_password` s'étendent à `!= LOCAL` |
| `external_id` générique (`CharField` 128) | contiendrait l'identifiant stable du fournisseur (`sub`, `oid`) ; unicité sur `(auth_source, external_id)` |
| `accounts/directory.py` : contrat « retrouver l'entrée par son identifiant » | un futur `accounts/oidc.py` suivrait la même idée (vérifier le jeton : signature, `iss`, `aud`, `nonce`, expiration, PKCE ; retrouver le compte par `(auth_source, external_id)` ; mêmes contrôles actif / verrouillé ; puis `start_pre_mfa`) |
| Pages d'administration « Relier à l'annuaire » / « Repasser en local », administrateur = compte local, TOTP conservé à la bascule | tels quels |
| Confinement de la bibliothèque en un fichier | un `accounts/oidc.py` n'aurait pas d'effet sur le reste |
| Colonnes `ldap_failures` et `ldap_locked_until` | propres à LDAP : OIDC n'en a pas besoin (l'application ne voit pas le mot de passe) |

### 18.2 Ce qu'OIDC apporterait

L'application **ne voit plus le mot de passe** (R1 et R2 disparaissent dans leur forme actuelle), pas de liaison réseau vers l'annuaire interne depuis la VM, pas de verrouillage de l'annuaire par l'application, MFA du fournisseur lisible dans la revendication `amr` : c'est le seul cadre où une **dispense de TOTP**
(D4) pourrait être envisagée, fournisseur par fournisseur. Pour Entra ID : inscription d'application, flux avec code d'autorisation et PKCE (gratuit) ; imposer le MFA par accès conditionnel demande une licence payante, d'où l'intérêt de garder le TOTP. ProConnect (gratuit pour les collectivités, à vérifier) est une autre piste. SAML demande une
bibliothèque XML-signature compilée (`xmlsec`) : incompatible avec « rien n'est compilé » ; OIDC est préférable.

### 18.3 Ce qu'il faudra écrire le jour venu

Routes de redirection et de retour (`/gestion/sso/...`) et leur ajout à `STAFF_PUBLIC_PREFIXES` de `core/middleware.py` ; bouton sur `login.html` ; extension des contraintes ; politique de confiance de `amr` ; tests. La table de décisions (section 0) et les garde-fous (9.6) restent valables.

---

## 19. Calendrier, portes de décision, retrait

### 19.1 Calendrier (D21)

La demande d'hébergement (`docs/cadrage/04-demande-dsi.md`, **non modifiée**) conditionne l'ouverture de début décembre 2026, recette vers le 20 novembre. Les comptes locaux avec double authentification couvrent déjà l'ouverture. En conséquence :

- le code est écrit maintenant, **inactif tant que `RESCO_LDAP_URI` est vide** (aucune trace dans l'interface), et **livré inactif** dans la version d'ouverture (mise à jour du 16/10/2026) ; son **activation** fait l'objet de sa propre demande de changement (flux, RGPD, analyse de risque, revue de `directory.py`, registre) ;
- le **courrier à la DSI sur l'annuaire** est distinct et part **après l'accord d'hébergement** ; il porte la mention « facultatif, hors chemin critique de l'ouverture » et reprend la fiche de l'annexe D et les questions de la fin de ce document (le bloc A en tête) ;
- la migration `core/0002` (quatre colonnes additives, réversibles) entre dans la version d'ouverture : sans `RESCO_LDAP_URI`, ces colonnes restent à leur valeur par défaut (tous les comptes sont locaux).

### 19.2 Portes de décision (écrites, avant l'étape qu'elles conditionnent)

| Porte | Condition | Conditionne |
|---|---|---|
| **G0** | questions 1, 2, 3 (bloc A) et 12 (position du RSSI sur la réception de mots de passe de domaine par une application exposée à Internet) **répondues par écrit** ; variante de flux choisie (19.3) | tout **déploiement** (même inactif) et la rédaction du courrier de flux |
| **G1** | fichier de l'autorité, compte de service, base, groupe, seuil S et fenêtre W, comptes de test fournis ; flux ouvert | la recette |
| **G2** | recette 15.4 terminée sans point bloquant ; RSSI et DPO ont validé ; registre RGPD à jour ; deux administrateurs locaux confirmés | l'ouverture aux agents (premier compte rattaché pour de vrai) |

**Position sur le calendrier d'écriture** : la revue C proposait de ne rien écrire avant G0. Écarté : le porteur a demandé la fonction ; le code est inactif, confiné et n'a pas de coût en budget ; la plomberie (source du compte, identifiant externe, pages d'administration, lien d'activation, administrateur local) est **réutilisable par OIDC** ; seul `directory.py` et le banc sont propres à LDAP. En revanche, **rien n'est déployé** avant G0.

### 19.3 Variantes de flux à présenter à la DSI

| Variante | Description | Appréciation |
|---|---|---|
| **A** | LDAPS direct de la VM vers 1 contrôleur en lecture-écriture | refus probable pour une machine exposée à Internet |
| **B** | contrôleur **en lecture seule** (RODC) ou **relais LDAP** en zone intermédiaire, compte de service limité à ce seul rôle | **forme à privilégier** |
| **C** | renoncer à LDAP et faire de l'**OIDC** avec le fournisseur d'identité de la DSI (l'application ne voit plus le mot de passe) | la bonne réponse si la DSI n'a qu'Entra ID ou refuse A et B |

### 19.4 Retirer LDAP (à tenir à jour dans `docs/exploitation/annuaire-ldap.md`)

1. Repasser chaque compte annuaire en local (« Repasser en local »).
2. Vider `RESCO_LDAP_URI` et les variables associées ; redémarrer ; désactiver le minuteur.
3. Supprimer `accounts/directory.py`, `accounts/management/commands/ldap_check.py`, les routes, vues, gabarits et pages d'administration `ldap_*`, le banc `scripts/banc-ldap/`, les unités `resco-ldap-check.*`, `RES_OPTIONS` si plus utile.
4. Migration : laisser les quatre colonnes (inactives) ou `migrate core 0001` (supprime les colonnes).
5. Retirer `ldap3` et `pyasn1` de `requirements.in` et régénérer `requirements.txt` ; mettre à jour `THIRD-PARTY-NOTICES.md`.

### 19.5 Décisions attendues du porteur (proposition par défaut entre parenthèses)

1. **Calendrier** : livrer l'annuaire dans la version qui suit l'ouverture, ou dans celle de l'ouverture ? (tranché le 16/10/2026 : livré inactif dans la version d'ouverture, activé après G0)
2. **Administrateur = compte local** : accepter que le rôle administrateur n'utilise jamais l'annuaire (oui).
3. **Deux pages de connexion** : accepter que les agents de l'annuaire utilisent une page dédiée avec le code saisi en même temps que le mot de passe (oui ; l'alternative, une page unique avec un champ « code » facultatif, est moins claire pour les comptes locaux).
4. **Lancer l'écriture du code avant les réponses de la DSI** (oui, code inactif, aucun déploiement avant G0).
5. **Licence** : confirmer auprès du service juridique de la collectivité que `ldap3` sous LGPL-3.0 est compatible avec la licence propriétaire de la tâche en cours (R14).
6. **Suspension après N mots de passe refusés** : accepter qu'un agent soit suspendu 30 à 35 minutes (1 essai si le seuil d'AD est 3) pour protéger son compte de l'annuaire.
7. **Professeurs à rattacher** : ne rattacher que ceux qui ouvrent une session sur un poste du domaine (les autres restent locaux).

---
## 20. Plan d'implémentation

### 20.1 Contrats entre les tâches (à respecter à la lettre pour travailler en parallèle)

| Contrat | Contenu |
|---|---|
| Modèle | `StaffUser.AuthSource.LOCAL/LDAP`, champs `auth_source`, `external_id`, `ldap_failures`, `ldap_locked_until`, quatre contraintes de 6.1, `is_local`, `is_invited`, `StaffUser.objects.invited()`, `set_password` gardé. **Il n'y a ni `mfa_enrol_until` ni `is_directory`** |
| Réglages (`django.conf.settings`) | **neuf chaînes brutes** : `RESCO_LDAP_URI`, `RESCO_LDAP_CA_FILE`, `RESCO_LDAP_BIND_DN`, `RESCO_LDAP_BIND_PASSWORD`, `RESCO_LDAP_BASE_DN`, `RESCO_LDAP_USER_FILTER`, `RESCO_LDAP_LOGIN_ATTRIBUTE`, `RESCO_LDAP_AD_LOCKOUT_THRESHOLD`, `RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES` (valeur absente = chaîne vide). `settings.py` ne convertit ni ne valide rien : `directory.py` convertit, borne et rapporte |
| `accounts.directory` | `DirectoryResult` (champs de 7.1), statuts de 7.1, `is_enabled`, `config_problems`, `lock_policy`, `lookup`, `find_entry`, `authenticate`, `diagnose`, `reset_state`. **`lookup`, `find_entry`, `authenticate` et `diagnose` ne lèvent jamais** |
| `core.security` | `LDAP_INCIDENT_EVENTS = ("ldap_unavailable", "ldap_service_rejected", "ldap_config_error")`, lue par `/sante` (T3) et par `accounts` |
| `accounts.authentication` | `check_ldap_password(user, password) -> LdapAttempt` (champs `outcome` ∈ {`ok`, `refused`, `suspended`, `bad_password`, `unavailable`, `not_found`, `misconfigured`, `identity_mismatch`}, `result`, `retry_at`) ; constantes `LDAP_LEASE_SECONDS = 15` ; `SESSION_USER` ; **signatures existantes inchangées** |
| `accounts.services` (ajouts) | `directory_enabled()`, `lookup_directory_entry(address) -> DirectoryResult`, `switch_auth_source(account, new_source, external_id="", reset_mfa=False, by=None, request=None)` ; `send_invitation`, `reset_mfa`, `unlock`, `end_sessions` adaptés ; `send_password_reset` lève `ValueError` pour un compte non local ; **signatures existantes inchangées** |
| Routes | `accounts:ldap_login` (`/gestion/connexion-annuaire`), `accounts:ldap_activation` (`/gestion/connexion-annuaire/activation/<uidb64>/<token>/`) ; administration : `user_ldap_link`, `user_ldap_unlink` |
| Gabarits et contexte | `accounts/ldap_login.html`, `accounts/ldap_activation.html`, `administration/admin_user_ldap_link.html`, `administration/admin_user_ldap_unlink.html` ; variable de contexte `ldap_enabled` (booléen) ; e-mail `staff_ldap_welcome` (contexte : `link` facultatif) |
| Formulaires et messages | `LdapLoginForm` ; constantes de messages (unique et précis, 4.4) dans `accounts/forms.py` |
| Journal | événements de 13.1 ; raisons de 4.5 |

### 20.2 Tâches à ensembles de fichiers disjoints

Chaque tâche écrit **uniquement** dans les fichiers listés. Une tâche dont toutes les dépendances sont terminées peut être confiée en parallèle sans conflit de fichiers. **Vagues** : A : T1, T2, T3, T11 ; B : T4, T10 ; C : T5, T6, T7, T12 ; D : T8, T9, T14 ; E : T13, T15, T16, T17 ;
F : T18 (après la fin de la tâche « licence » en cours). Les tâches de documentation passent **après** le code (revue B19) : ainsi les messages, événements et libellés décrits sont ceux qui existent.

| Tâche | Contenu | Fichiers | Dépend de |
|---|---|---|---|
| T1 | Dépendances | `requirements.in`, `requirements.txt` | — |
| T2 | Modèle et migration | `core/models.py`, `core/migrations/0002_staffuser_auth_source.py`, `core/tests/test_staffuser_source.py` | — |
| T3 | Réglages, santé, contexte, DNS | `resco/settings.py`, `deploy/env/resco.env.example`, `deploy/systemd/resco.service`, `core/context_processors.py`, `core/views.py`, `core/security.py`, `core/tests/test_ldap_settings.py` | — |
| T4 | Module annuaire | `accounts/directory.py`, `accounts/apps.py`, `accounts/tests/ldap_helpers.py`, `accounts/tests/test_directory.py`, `accounts/tests/test_directory_ad.py` | T1, T3 |
| T5 | Commande `ldap_check` et minuteur | `accounts/management/commands/ldap_check.py`, `accounts/tests/test_ldap_check.py`, `deploy/systemd/resco-ldap-check.service`, `deploy/systemd/resco-ldap-check.timer` | T2, T4 |
| T6 | Services de compte | `accounts/services.py`, `accounts/templates/emails/staff_ldap_welcome.txt`, `accounts/templates/emails/staff_ldap_welcome.subject.txt`, `accounts/management/commands/resetmfa.py`, `accounts/tests/test_services_ldap.py` | T2, T4 |
| T7 | Budget d'annuaire et formulaire | `accounts/authentication.py`, `accounts/forms.py`, `accounts/tests/test_ldap_budget.py` | T2, T3, T4 |
| T8 | Vues, routes, gabarits de connexion | `accounts/views.py`, `accounts/urls.py`, `accounts/templates/accounts/ldap_login.html`, `accounts/templates/accounts/ldap_activation.html`, `accounts/templates/accounts/login.html`, `accounts/templates/accounts/password_reset_request.html`, `core/templates/resco/staff_base.html`, `accounts/tests/test_login_ldap.py`, `accounts/tests/test_ldap_activation.py` | T6, T7 |
| T9 | Administration | `administration/forms_admin.py`, `administration/views_admin.py`, `administration/urls_admin.py`, `administration/templates/administration/admin_user_form.html`, `administration/templates/administration/admin_users.html`, `administration/templates/administration/admin_user_ldap_link.html`, `administration/templates/administration/admin_user_ldap_unlink.html`, `administration/tests/admin_helpers.py`, `administration/tests/test_admin_ldap.py` | T2, T4, T6 |
| T10 | Export complet (facultatif) | `reports/fulldump.py`, `reports/EXPORT.md`, `reports/tests/test_export_all.py` | T2 |
| T11 | Banc OpenLDAP | `scripts/banc-ldap/config.sh`, `start.sh`, `stop.sh`, `selftest.sh`, `users.md`, `README.md`, `.gitignore` | — |
| T12 | Tests du banc | `accounts/tests/test_directory_banc.py` | T4, T11 |
| T13 | Tests transverses | `core/tests/test_ldap_disabled.py`, `core/tests/test_ldap_confinement.py`, `core/tests/test_ldap_local_regression.py` | T6, T8, T9 |
| T14 | Intégration continue | `.github/workflows/ci.yml` | T11, T12 |
| T15 | Documentation d'exploitation | `docs/exploitation/annuaire-ldap.md` (nouveau), `configuration.md`, `installation.md`, `supervision.md`, `incident.md`, `mise-a-jour.md`, `sauvegarde-restauration.md` | T5, T8, T9 |
| T16 | Documentation de sécurité | `docs/securite/mesures.md`, `docs/securite/registre-rgpd.md` | T8, T9 |
| T17 | Documentation utilisateur et de reprise | `docs/utilisateur/guide-administrateur.md`, `docs/utilisateur/guide-professeur.md`, `docs/reprise-developpeur.md` | T8, T9 |
| T18 | Fichiers partagés avec la tâche « licence » | `docs/cadrage/01-exigences.md`, `docs/cadrage/03-architecture.md`, `README.md`, `THIRD-PARTY-NOTICES.md`, `CHANGELOG.md`, `scripts/build_release.sh` | T1, T15, T16, T17 **et fin de la tâche « licence »** |

Le fichier `docs/cadrage/04-demande-dsi.md` n'est **pas** modifié (19.1).

### 20.3 Contenu attendu des tâches (points d'attention)

- **T1** : ajouter `ldap3>=2.9.1,<3` et `pyasn1>=0.6.5,<0.7` (commentaire : alias dépréciés `tagMap`/`typeMap` utilisés par `ldap3` 2.9.1) à `requirements.in` ; régénérer `requirements.txt` avec `pip-compile --generate-hashes --strip-extras` (Internet requis ; **aucune épingle existante ne doit changer**) ; l'en-tête passe de « 5 directes, 7 indirectes » à « 6 et 8 » ; `pip-audit` propre. La ligne d'essai d'installation de `build_release.sh` (`import ..., ldap3`) et le contrôle de 14 roues sont repris par T18.
- **T2** : section 6. Tests : unicité, les quatre contraintes, `set_password`, `is_invited` / `invited()`, comportement par défaut (tous locaux), `sqlmigrate --backwards`, présence des `db_default`.
- **T3** : bloc « Annuaire LDAP (facultatif) » de `settings.py` en **`env()` bruts** ; `context_processors.site` ajoute `ldap_enabled` (calculé depuis le réglage, `core` n'importe pas `accounts`) ; `/sante` ajoute `checks.ldap_incidents_15min` **seulement** si l'URI est renseignée et **sans changer `status`** ; bloc commenté dans `resco.env.example` (pas de commentaire en fin de ligne, mot de passe de service de 32 caractères) ; `RES_OPTIONS=timeout:1 attempts:2` dans `resco.service` avec un commentaire ; **`core/tests/test_hardening.py` ne doit pas être modifié** (il recharge les réglages : aucune erreur à l'import).
- **T4** : sections 7 et annexe B ; `accounts/apps.py` enregistre un contrôle Django de niveau **Warning** (`resco.W101`) par problème de configuration (jamais une erreur : elle bloquerait `migrate`) ; `ldap_helpers.py` fournit `ldap_settings()` (`override_settings`), `make_ldap_agent()`, une fausse connexion enregistreuse, le faux annuaire « façon AD » (codes de résultat paramétrables, sous-codes, `objectGUID` binaire, latence) et une classe de base qui appelle `directory.reset_state()` dans `setUp`/`tearDown` ; mots de passe sentinelles ; aucun accès à l'ORM dans `directory.py` ; pas de `MOCK_SYNC`.
- **T5** : section 14 ; couche d'affichage mince sur `directory.diagnose()` ; unités systemd `oneshot` au même durcissement que `resco-scheduler.service`, **non activées par défaut** ; `ldap_check` fonction désactivée = code 0.
- **T6** : sections 9.5, 10.2, 11.2, 8.4 ; `_link()` accepte la route `ldap_activation` ; `send_invitation` d'un compte annuaire n'émet pas de jeton de mot de passe ; e-mail `staff_ldap_welcome` (lien d'activation seulement si la double authentification n'est pas activée) sans autre secret ; `resetmfa.py` adapte son message (« un e-mail d'activation a été envoyé » pour un compte annuaire) ; `end_sessions` ferme aussi `pre_mfa_user_id`.
- **T7** : sections 8.3 et 4.4 ; `check_ldap_password` en **deux transactions courtes** (jamais de verrou pendant le réseau) ; **`register_failure`, `lock_minutes_for`, `check_password_safely` ne changent pas** ; réécrire le docstring de tête d'`authentication.py` (il promet qu'un module SSO « n'aurait qu'à appeler `start_pre_mfa` » ; renvoyer vers `directory.py` et la section « ajouter un autre mode de connexion » de `reprise-developpeur.md`) ; `LdapLoginForm` (champ `code` identique à `TotpCodeForm`).
- **T8** : sections 4.2, 4.3, 4.4, 11.2 ; `ldap_login_view` : même enchaînement A, B, C que `login_view` (mêmes clés de limitation), **empreinte factice dans tous les refus avant le code**, `register_failure` pour un code faux, `consume_code` **après** la liaison, `start_pre_mfa` puis `complete_login` ; `ldap_activation_view` ; **`login_view` n'est pas modifiée** ; gardes dans `password_change`, `password_reset_request`, `_choose_password` ; la vue entoure `check_ldap_password` d'un `try/except Exception` (événement `ldap_config_error`, message « indisponible ») ; **pas de nouvel appel `mark_safe`** (un test en compte exactement un) ; gabarits sans script ni style en ligne, espaces insécables avant `: ? ! ;`.
- **T9** : section 9 ; `AccountForm` : champs hors modèle, `auth_source` **absent de `Meta.fields`**, `update_fields` inchangés pour une modification ordinaire (test de concurrence existant), création dans `transaction.atomic()`, `IntegrityError` rattrapée ; `is_invited` aux cinq endroits ; routes `user_ldap_link` et `user_ldap_unlink` ajoutées à `CONFIRM_ROUTES` de `admin_helpers.py` ; libellés des nouveaux événements (`EVENT_LABELS`), détails (`DETAIL_LABELS`, `FIELD_LABELS`) et du type d'e-mail (`MAIL_KIND_LABELS`) ; tests de non-régression des messages existants de `check_admin_guard`.
- **T10** : ajouter `auth_source` à la liste blanche d'export ; `external_id` et les champs `ldap_*` ne sont **jamais** exportés ; adapter le test qui compare l'ensemble exact des clés. Facultative.
- **T11** : copier le banc validé sous `scripts/banc-ldap/` ; **ajouter** l'agent `pspecial` (mot de passe contenant `²` et une espace insécable) et un **certificat serveur sans SAN (CN seul)** ; corriger la ligne du `README` qui conseille la normalisation NFC ; directives `# shellcheck shell=bash` et `disable=SC2034` dans `config.sh`.
- **T12** : tests ignorés si le banc est absent **sauf si `RESCO_BANC_REQUIS=1`** ; cas de 15.2 ; recréation d'une entrée avec `cn=admin` ; lecture de `.etat/slapd.log` pour prouver l'absence de liaison.
- **T13** : tests de 15.1 « fonction désactivée » (sous-processus), « confinement » (`ast`) et « régression locale avec LDAP activé ».
- **T14** : tâche séparée « banc LDAP » qui installe `slapd` et `ldap-utils` dans le conteneur Debian 13 (préconfiguration `debconf`), démarre le banc, exécute `accounts.tests.test_directory_banc` avec `RESCO_BANC_REQUIS=1` et `selftest.sh`, rejoue l'import de `ldap3` sous Python 3.13 système ; ajouter `scripts/banc-ldap/*.sh` au glob `shellcheck`.
- **T15 à T17** : un seul document de référence porte les valeurs (`annuaire-ldap.md`) ; les autres documents renvoient à ses noms de constantes (**ne pas recopier** 3 s, 10 s, 35 min…) ; remplacer « 5 bibliothèques » par une formule sans nombre (« les bibliothèques de `requirements.in` ») ; relecture croisée avec le code final.
- **T18** : voir 20.4 ; ajouter `ldap3` à la ligne d'essai d'installation de `build_release.sh` ; contrôle du wheelhouse à 14 roues ; `THIRD-PARTY-NOTICES.md` : `ldap3` LGPL-3.0-or-later remplaçable comme `psycopg`, `pyasn1` BSD-2-Clause, inventaire daté ; `CHANGELOG.md` rubrique « Non publié » **avec la note de retour arrière** (6.1).

### 20.4 Documents à mettre à jour (répartis dans T15 à T18)

`docs/exploitation/annuaire-ldap.md` (nouveau : guide DSI de bout en bout, valeurs, recette, dépannage, interrupteurs, retrait, fiche de l'annexe D) ; `configuration.md` (variables, exemples AD et OpenLDAP) ; `installation.md` (flux réseau, PEM, `/etc/hosts`, `ldap_check`) ;
`supervision.md` (`checks.ldap_incidents_15min` **sans** changer `status`, alerte distincte en heures ouvrées, minuteur) ; `incident.md` (compte suspendu, annuaire en panne, compte de service refusé, certificat expiré, compte de secours) ; `mise-a-jour.md` (migration 0002 additive et réversible, retour arrière qui efface les rattachements) ; `sauvegarde-restauration.md` (PEM de l'autorité à sauvegarder avec la configuration) ;
`docs/securite/mesures.md` (§2, §3.1, §3.4, §3.7, §3.8, §3.9, §5 limites dont le n°19, §6 décisions RSSI/DSI) ; `registre-rgpd.md` (catégories, destinataires, mesures, historique) ; guides administrateur et professeur ; `docs/reprise-developpeur.md` (carte des modules, pièges P1 à P20, section « ajouter un autre mode de connexion ») ;
`CHANGELOG.md`, `README.md`, `THIRD-PARTY-NOTICES.md`, `docs/cadrage/01-exigences.md` (EF-10, ENF-01, ENF-04), `docs/cadrage/03-architecture.md` (comptes et droits, flux vers l'annuaire, réversibilité) : T18, **après la fin de la tâche « licence »** qui les modifie en ce moment.

### 20.5 Définition de « terminé »

`ruff check .` propre ; `manage.py makemigrations --check --dry-run` propre ; `sqlmigrate --backwards core 0002_staffuser_auth_source` fonctionne ; `RESCO_ENV=test RESCO_DB_NAME=resco_test .venv/bin/python manage.py test --parallel 1` vert, **aucun test existant réécrit** (des fichiers sont ajoutés ; une ligne est ajoutée à `admin_helpers.py`) ;
`scripts/check_deploy.sh` vert ; `shellcheck` vert (banc compris) ; tests du banc verts avec `RESCO_BANC_REQUIS=1` ; `pip-audit` propre ; relecture adversariale du code final ; recette DSI (15.4) avant ouverture aux agents.

---

## Annexe A : exemples complets

**Active Directory** (`/etc/resco/resco.env`) :

```
RESCO_LDAP_URI=ldaps://dc1.ville.fr:636
RESCO_LDAP_CA_FILE=/etc/resco/ldap-ca.pem
RESCO_LDAP_BIND_DN=CN=svc-resco,OU=Comptes de service,DC=ville,DC=local
RESCO_LDAP_BIND_PASSWORD=<32 caractères alphanumériques, - et _>
RESCO_LDAP_BASE_DN=OU=Agents,DC=ville,DC=local
RESCO_LDAP_USER_FILTER=(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))(memberOf:1.2.840.113556.1.4.1941:=CN=Rendevo-Agents,OU=Groupes,DC=ville,DC=local))
RESCO_LDAP_LOGIN_ATTRIBUTE=mail
RESCO_LDAP_AD_LOCKOUT_THRESHOLD=5
RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=30
```

Et dans `/etc/hosts` de la VM : `192.0.2.10  dc1.ville.fr` (adresse fournie par la DSI).

**Banc OpenLDAP** (développement et tests uniquement) :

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

## Annexe B : codes de résultat et sous-codes Active Directory (pour `directory.py`)

| Étape | Code LDAP | Traitement |
|---|---|---|
| Liaison de service | 49, 50, 53, 8 | `service_rejected` + disjoncteur 1 h |
| Liaison de service | autres (51, 52, 81…) | `unavailable`, `detail=bind_<n>` |
| Recherche par identifiant | 0, une entrée | suite |
| Recherche par identifiant | 0, zéro entrée | `not_found` |
| Recherche par identifiant | 0, deux entrées, ou 4 | `misconfigured` (un identifiant est unique) |
| Recherche de rattachement | 4, ou deux entrées | `ambiguous` |
| Recherche | 32, 10 | `misconfigured` + disjoncteur 1 h |
| Recherche | 50, 53 | `service_rejected` |
| Recherche | autres | `unavailable`, `detail=search_<n>` |
| Liaison de l'agent | 0 | suite (relecture) |
| Liaison de l'agent | 49 | `bad_credentials`, `counts_as_failure=True`, catégorie AD |
| Liaison de l'agent | tout autre résultat, ou exception, après l'envoi | `unavailable`, `detail=agent_bind_<n>`, `counts_as_failure=True` |
| Relecture | code ≠ 0 ou aucune entrée | `unavailable`, `detail=reread_<n>`, `counts_as_failure=False` |
| Relecture | identifiant différent | `identity_mismatch` |
| **Tout code non listé** | — | **refus fermé** (jamais `ok`, jamais `bad_credentials`) |

Sous-codes AD (`AcceptSecurityContext error, data <code>`) et catégorie de journal : 525 utilisateur inexistant → `password` ; 52e identifiants invalides → `password` ; 52f restriction de compte → `ad_other` ; 530 hors horaires → `ad_logon_hours` ; 531 poste non autorisé → `ad_workstation` ;
532 mot de passe expiré → `ad_expired` ; 533 compte désactivé → `ad_disabled` ; 701 compte expiré → `ad_expired` ; 773 mot de passe à changer → `ad_must_change` ; 775 compte verrouillé → `ad_locked`. Selon les bases de connaissance, 530 à 533, 701 et 773 ne sont renvoyés que lorsque le mot de passe est **correct**, et 775 sans considérer le mot de passe :
raison de plus pour ne **jamais** les montrer à l'utilisateur. À vérifier avec des comptes de test à la recette ; le sous-code ne sert qu'au journal (8.3 pour l'exemption éventuelle du comptage).

---
## Annexe C : traitement des revues (constat par constat)

Trois revues ont été faites sur la conception v1 : **A** (attaque), **B** (exploitation), **C** (simplicité ; ses constats F1 à F31 portent ici les numéros C1 à C31). Verdicts : **Retenu** ; **Retenu réduit** (le fond est pris, le remède est plus léger que proposé) ; **Écarté** ; **Sans objet**.
Aucun constat n'a été jugé faux dans son principe ; deux précisions factuelles sont signalées (B17, C4), et plusieurs remèdes ont été jugés disproportionnés.

| Id | Constat (résumé) | Verdict | Traitement ou raison de l'écart |
|---|---|---|---|
| A1 | TOTP vérifié après la liaison : oracle de mots de passe de domaine, pulvérisation, déni de service permanent des comptes annuaire | Retenu (variante recommandée) | D4, D11, section 4. La variante de repli (liste de réseaux autorisés) est écartée : l'accès depuis Internet est une exigence, le second facteur joue ce rôle (8.5) |
| A2 | Plancher de 0,6 s : coût d'un déni de service du site public multiplié par 6 ; sommeil sous verrou ou sur 429 | Retenu | plancher supprimé (D14). `limit_conn` nginx global et `gunicorn` en `gthread` : écartés, sans objet sans plancher et sans accès réseau pour un anonyme (2.3) |
| A3 | Échecs non comptés après l'envoi (délai, coupure, plantage) ; verrou de ligne tenu pendant l'échange réseau | Retenu | bail en deux transactions, comptage pessimiste (8.3) |
| A4 | Rattachement à l'aveugle : l'administrateur épingle une entrée sans voir de qui il s'agit (initié qui écrit son `mail`) | Retenu réduit | nom de l'entrée affiché (9.2, 9.3), réinitialisation de la double authentification cochée par défaut à la re-liaison, question 8 enrichie. L'attaque exigerait en plus la boîte e-mail ou le téléphone de la victime (lien d'activation, code avant liaison). Écartés : retaper l'adresse, afficher `whenCreated` et le DN, comparaison automatique du nom (disproportionné) |
| A5 | Enrôlement TOTP préemptif : la fenêtre de 3 jours ne prouve pas la possession de la boîte e-mail ; `enroll()` ne reteste pas la fenêtre | Retenu | lien signé à usage unique (4.3) à la place de la fenêtre ; administrateur = compte local (D18). Notification par e-mail à chaque enrôlement : écartée (concerne tous les comptes, hors périmètre) |
| A6 | Chemins d'écriture parallèles de la source, garde-fou incomplet, mot de passe local non interdit en base, sessions intermédiaires non fermées | Retenu | `AccountForm` n'écrit pas la source (9.2), contrainte `staffuser_ldap_no_password` (6.1), `end_sessions` ferme l'étape intermédiaire (6.3), garde-fou unique devenu inutile (D18). Comparaison du couple (source, identifiant) mémorisé dans la session : écartée (couverte par `end_sessions`) |
| A7 | Hypothèse inexacte : dans AD, « lecture seule sur l'OU » ne limite pas la lecture | Retenu | D12, R3, question 7, variante B (19.3). Avertissement de `ldap_check` sur une lecture hors base : écarté (dépend de la structure de l'AD, la lecture est ouverte par défaut) |
| A8 | Règle « verrou ≥ fenêtre » sans marge | Retenu | verrou = W + 5 (D5, section 5) |
| A9 | `ldap3` accepte un certificat sans SAN (repli sur le CN) | Retenu | P17 : contrôle propre du SAN et test sur le banc |
| A10 | Budget de 10 s non respecté avec plusieurs adresses A/AAAA | Retenu | P15, 12.2 |
| A11 | `ldap_check --mot-de-passe` contourne le bouclier et peut verrouiller un vrai compte | Retenu | 14, étape 10 |
| A12 | `authenticate` sans identifiant attendu ; journal interne de la bibliothèque ; constante morte | Retenu | 7.2 étape 2, P18, longueur 200 seule |
| A13 | Compteur partagé mot de passe / TOTP : auto-verrouillage, message d'aide incomplet | Retenu | D13 ; message précis après le code (4.4) |
| A14 | Aucun signal « mot de passe valable mais TOTP faux » | Sans objet | l'ordre est inversé : un mot de passe n'est jamais jugé avant le code |
| A15 | Mot de passe de service dans le fichier d'environnement (caractères altérés) ; conformité aux stratégies affinées « vérifiée » à tort | Retenu | 32 caractères alphanumériques plus `-` et `_`, détection par `config_problems` ; lecture de la politique d'AD supprimée, S et W fournis par la DSI (question 11) |
| B1 | Délais réseau : ouverture non bornée, DNS non borné, disjoncteur perdu au recyclage, « jamais de 500 » faux | Retenu (sauf disjoncteur en base) | 12.2. Disjoncteur persistant en base : écarté, seul un détenteur du second facteur déclenche le réseau et la remise à zéro au redémarrage est voulue (12.3) |
| B2 | Certificats : SHA-1, RSA 1024, AKI refusés ; `s_client` donne un faux vert ; pas de SNI ; conversion DER vers PEM | Retenu | P16, 14 (étape 4), 15.4 (`-x509_strict`), question 5, 16.1 |
| B3 | Supervision passive ; `degraded` déclenche l'alerte de site | Retenu | D20, 12.4, minuteur facultatif |
| B4 | Compteur partagé : 30 min pour une faute de frappe ; seuil d'AD de 3 | Retenu | D13 ; avertissement pour S = 3 (N = 1) |
| B5 | Plancher : capacité du site divisée par 4 (empreinte factice mesurée à 0,15 s) | Retenu | D14 |
| B6 | Journal trop pauvre pour la DSI (cause TLS, sous-code AD, contrôleur) | Retenu réduit | listes blanches (7.4, 13.1). Le rang de l'adresse n'est plus nécessaire (une seule adresse) |
| B7 | Flux DMZ : refus probable, pas de variante, questions manquantes (SIEM, 4625 et 4740) | Retenu | 19.3, annexe D, questions 4 et 14 ; l'événement 4771 (Kerberos) est corrigé en 4625 et 4740 |
| B8 | Ne pas coupler LDAP à la demande d'hébergement ni à la version d'ouverture | Retenu | D21, 19.1 |
| B9 | Retrouver l'entrée par l'identifiant épinglé et non par l'e-mail | Retenu | D10 |
| B10 | Public réel : mots de passe expirés, changement obligatoire, cartes à puce | Retenu | R13, questions 2, 12 et 15, recette, « Repasser en local » ; exemption possible de 532 et 773 (8.3) |
| B11 | Marge nulle verrou / fenêtre | Retenu | = A8 |
| B12 | Deux contrôleurs : bascule coûteuse, étape imprécise | Retenu (par suppression) | une seule adresse (D15) |
| B13 | Compte de service : rotation sans coupure, expiration non vue, restriction « Se connecter à » | Retenu réduit | rotation par deux comptes (16.3), restriction testée à la recette ; lecture de l'expiration par `ldap_check` : écartée (2.3) |
| B14 | `config_problems()` mémorisé : une panne transitoire du fichier d'autorité devient durable | Retenu | D17 |
| B15 | `ldap_check --mot-de-passe` | Retenu | = A11 |
| B16 | Migration 0002 : défaut non conservé en base ; le retour arrière efface les rattachements | Retenu | `db_default`, note de retour arrière (6.1) |
| B17 | Attribut d'identifiant inerte (`sAMAccountName`, `uid`) ; filtre écrit à la main | Retenu | liste fermée `mail` / `userPrincipalName`, exemple de filtre, recherche d'essai avec le vrai filtre. **Précision** : une erreur de syntaxe lève `LDAPInvalidFilterError` côté client (essayé) ; le code 87 du serveur n'est pas ce qu'on observe (P20) |
| B18 | Compte de secours non exercé | Retenu | 9.6, 16.3 |
| B19 | Documentation DSI : interrupteurs côté DSI, rédaction avant le code, fiche de synthèse | Retenu | 16.2, annexe D, documentation après le code (20.2) |
| C1 | Écrire le code avant la réponse de la DSI | Retenu réduit | portes G0 à G2, livraison après l'ouverture, procédure de retrait (19). « Rien dans la branche principale avant G0 » : écarté (19.2) |
| C2 | Périmètre de la v1 : proposition de coupe | Retenu | 2.3 |
| C3 | Plancher de durée : amplification du déni de service, tests instables | Retenu | D14 |
| C4 | Verrou de ligne tenu pendant l'échange ; ligne relue incomplètement | Retenu (autre remède) | bail et relecture complète en transaction 1 (8.3). **Précision** : `nowait` proposé, remplacé par le bail qui supprime aussi le blocage des clés étrangères |
| C5 | Résolution DNS non bornée : « pire cas borné » faux | Retenu | 12.2 |
| C6 | Deux adresses : +3 s par tentative pendant la panne | Retenu | D15 |
| C7 | Budget mélangé à `failed_logins` : pièges pour l'exploitant | Retenu | D13 |
| C8 | Fenêtre d'activation du TOTP : mécanisme lourd pour une protection étroite | Retenu (option B) | lien signé |
| C9 | Régression locale : la suite existante tourne LDAP désactivé ; tâche de connexion trop grosse | Retenu | page locale intacte ; sous-classes avec LDAP activé (15.1) ; T7 et T8 séparées |
| C10 | Contrats entre tâches manquants | Retenu | 20.1 : fonction unique `lock_policy`, `LDAP_INCIDENT_EVENTS` dans `core/security.py`, `resetmfa.py` dans T6, `lookup` / `diagnose` ne lèvent jamais, `settings.py` n'a que des `env()` |
| C11 | Test « `ldap3` absent de `sys.modules` » échoue dans la suite complète | Retenu | sous-processus (15.1) |
| C12 | `MOCK_SYNC` peu fiable (vérifié par la revue) | Retenu | D22 ; test-sentinelle P1 |
| C13 | Preuves clés dans un banc ignoré en silence ; scripts hors `shellcheck` | Retenu | `RESCO_BANC_REQUIS=1`, `shellcheck` (T14) |
| C14 | Codes de résultat non listés : défaut fermé non imposé | Retenu | refus fermé, test sur les codes 0 à 122 |
| C15 | Statut `ok` de `lookup` ambigu ; `authenticate` sans épingle ne refuse pas avant le réseau | Retenu | statut `found` distinct ; refus avant le réseau (7.2 étape 2) |
| C16 | Relecture impossible confondue avec un détournement de compte | Retenu | D16 |
| C17 | `AccountForm` trop chargé | Retenu | D8, 9.2 |
| C18 | « Invitation en attente » déduit de `has_usable_password` à six endroits | Retenu | `is_invited`, `invited()` (6.1, 9.7) |
| C19 | `check_fallback_admin` : doublon de `check_admin_guard`, messages et ordre à protéger | Retenu (par suppression) | D18 : le garde-fou n'existe plus, `check_admin_guard` est inchangé |
| C20 | Réglages à convertir de tête, variables inutiles, marge manquante | Retenu | D2, section 5 |
| C21 | Tests statiques par expressions régulières : faux positifs permanents | Retenu | `ast` (15.1) |
| C22 | Disjoncteur de 1 h : comportements surprenants | Retenu réduit | 12.3, rappel dans le guide ; durée gardée à 1 h tant que la question 7 n'a pas de réponse |
| C23 | `ldap_check --mot-de-passe` | Retenu | = A11 |
| C24 | Constantes mortes, état « non rattaché » inatteignable, attribut inerte | Retenu | longueur 200 seule ; contrainte de base ; liste fermée |
| C25 | `ldap_spray_suspected` : bruit probable | Retenu | supprimé (2.3) |
| C26 | Deux vocabulaires pour la même chose | Retenu | règle de nommage (section 7), `is_local` |
| C27 | 17 documents, chiffres recopiés, nombre de bibliothèques codé en dur | Retenu | un seul document de référence ; `04-demande-dsi.md` non modifié ; formule sans nombre (T15 à T17) |
| C28 | Critère « tests existants inchangés » contradictoire ; docstring d'`authentication.py` devenue fausse | Retenu | O2 reformulé ; docstring réécrit (T7) |
| C29 | Objectif O4 : « garantie dure » surestimée | Retenu | O4 reformulé |
| C30 | Retour arrière applicatif : incohérences non surveillées | Retenu | contrainte de base et consigne (6.1) |
| C31 | Robustesse : exceptions, no-op silencieux, état global | Retenu | la vue entoure l'appel d'un `try/except` ; `ValueError` explicite ; `reset_state()` en `setUp` (15) |

---

## Annexe D : fiche d'identité de l'intégration (pour le RSSI, lisible en deux minutes)

| Rubrique | Contenu |
|---|---|
| Finalité | permettre à une partie des agents de se connecter avec le mot de passe de leur session, en plus des comptes locaux |
| Flux | VM Rendevo vers **un** contrôleur désigné par nom DNS, TCP 636 (LDAPS) ou 389 avec StartTLS ; sens sortant uniquement ; IPv4 |
| Adresse source | l'adresse de la VM (une seule) |
| Volume attendu | quelques dizaines de liaisons par jour (environ 20 agents, 2 000 réservations par an) ; **aucune liaison sans code de double authentification valable** |
| Compte de service | lecture seule : recherche d'une entrée par identifiant ; jamais d'écriture ; secret dans `/etc/resco/resco.env` (`0640 root:resco`), jamais en base |
| Opérations | liaison de service ; recherche (1 entrée) ; liaison de l'agent avec son mot de passe ; lecture de sa propre entrée ; fermeture |
| Attributs lus | identifiant immuable (`objectGUID` ou `entryUUID`) à chaque connexion ; au rattachement seulement : `mail` ou `userPrincipalName`, `displayName` ou `cn` (affichés, non conservés) |
| Données conservées par l'application | l'identifiant d'entrée, la source de connexion, deux compteurs ; **jamais le mot de passe** (ni clair, ni haché, ni cache, ni session, ni journal) |
| Chiffrement | TLS vérifié par l'autorité fournie par la DSI, nom du contrôleur présent en SAN, pas de texte clair possible, pas de suivi de références |
| Journaux produits | événements `ldap_*` (adresse IP du client, empreinte de l'adresse saisie, cause en liste blanche) ; 12 mois ; l'horodatage permet de rapprocher les événements Windows 4625 et 4740 |
| Protection de l'annuaire | aucun mot de passe envoyé sans second facteur ; au plus N ≤ seuil d'AD − 2 mots de passe faux par fenêtre et par compte ; suspension ≥ fenêtre + 5 minutes |
| Interrupteurs | exploitant : vider `RESCO_LDAP_URI` ; DSI : désactiver le compte de service, fermer le flux, retirer un agent du groupe d'admission (aucun verrouillage) |
| Dépendances | `ldap3` (pure Python, LGPL), `pyasn1` (BSD) ; confinées dans un seul fichier |
| Hébergement | VM Debian 13 hébergée par la DSI, accessible depuis Internet |
| Correspondants | à compléter : porteur, exploitant, DSI, RSSI, DPO |

---

## Annexe E : écarts entre la conception et l'implémentation

Relevés lors de la revue du code final (16 octobre 2026). Les décisions de la conception ne sont pas réécrites : cette
annexe dit seulement où le code s'en écarte, et pourquoi. **Là où ils divergent, c'est le code qui fait foi**, avec
[annuaire-ldap.md](../exploitation/annuaire-ldap.md) (valeurs et procédures) et
[reprise-developpeur.md](../reprise-developpeur.md) (pièges du code).

| Id | Sections touchées | Ce que dit la conception | Ce que fait le code | Pourquoi |
|---|---|---|---|---|
| E1 | D5, 8.2 (ligne 10), 8.3 | Transaction 1 : bail de 15 s ; la suspension est posée en transaction 2, au multiple de N. Plantage : « l'incrément reste et le bail expire seul » | Si ce mot de passe est le **N-ième**, la transaction 1 pose **d'avance la suspension complète** (`lock_policy()`), à la place du bail (`_LdapLease.suspends`). Transaction 2 : refus ou sort inconnu (`counts_as_failure`) = suspension gardée, reposée si un administrateur l'a levée pendant l'échange, jamais raccourcie ; mot de passe accepté ou erreur antérieure à l'envoi = suspension levée (comme le bail). Plantage, erreur de base en transaction 2, échange plus long que le bail : l'incrément reste, et le bail expire seul ou la suspension posée d'avance reste | Avec la transaction 2 seule, un processus tué, une base coupée ou un échange de plus de 15 s pendant le N-ième essai laissaient partir jusqu'à 2N mots de passe. D5 tient désormais dans tous ces cas. Effet visible : pendant l'échange du N-ième mot de passe, une requête simultanée lit « suspendu jusqu'à HH:MM » (et non « pour quelques secondes »), et la fiche affiche la suspension et « Débloquer », même si ce mot de passe est finalement accepté (elle est alors levée). Si N = 1 (S = 3), c'est le cas de chaque tentative |
| E2 | 8.4, R11 | `unlock` : `ldap_locked_until = NULL` | `ldap_locked_until = NULL`, **sauf le bail d'un échange en cours** (échéance dans les 15 s qui viennent) ; une date déjà passée est toujours effacée (`services._give_back_one_ldap_try`) | Lever le bail laissait partir une seconde liaison pendant la première (N + 1 refus). Risque résiduel, comme R11 : « Débloquer » ou « Relier de nouveau » (même entrée, E3) pendant l'échange du N-ième mot de passe (de **chaque** mot de passe si N = 1) lève la suspension posée d'avance (E1), qui ne se distingue pas d'une vraie suspension : une seconde liaison peut alors partir pendant la première, et l'invariant « une liaison en vol par compte » (8.3) n'est pas tenu dans ce cas. Cela fait N + 1 mots de passe, autant qu'un déblocage normal (chaque clic rend un essai, rien de plus) |
| E3 | 9.3, 9.5 (re-liaison) | Re-liaison : « compteurs remis à zéro » | Re-liaison à la **même** entrée : règle du déblocage (`ldap_failures = min(f, N − 1)`, suspension levée sauf bail en cours, E2). Autre entrée : remise à zéro. La page « Relier de nouveau » le dit, avec la même condition que le message de « Débloquer » (« si l'accès par l'annuaire était suspendu, un seul nouvel essai de mot de passe est rendu ») | Relier de nouveau à la même entrée donnait N nouveaux essais alors que le compteur de l'annuaire n'avait pas bougé (contraire à 8.4). Risque résiduel, non traité : l'aller-retour « Repasser en local » puis « Relier » remet toujours le compteur à zéro (consigne : « Débloquer » ou attendre la fin de la suspension ; guide de l'administrateur, §2.6) |
| E4 | 4.4, 4.5, 7.1 (statut `unavailable`), 7.2 étape 4, 12.1, 13.1, 16.4 | Disjoncteur ouvert : `unavailable`, `detail=breaker`, message « ne répond pas », `ldap_unavailable` | Le disjoncteur renvoie le **statut de la panne qui l'a ouvert ou prolongé**, avec `detail=breaker` : disjoncteur de 30 s = `unavailable` (« ne répond pas », `ldap_unavailable` cause `breaker`) ; disjoncteur d'une heure = `service_rejected` (`ldap_service_rejected` étape `breaker`, `login_failed` motif `ldap_service_rejected`) ou `misconfigured` (`ldap_config_error` problème `breaker`, motif `ldap_misconfigured`), message « momentanément indisponible. Prévenez votre administrateur. ». `counts_as_failure` reste faux ; `breaker` était déjà une valeur de la liste blanche de `detail` (il devient aussi une valeur de `step` et de `problem`) | Pendant l'heure qui suit un refus du compte de service ou une base fautive, l'agent lisait « réessayez dans quelques minutes » et le journal ne parlait que de `ldap_unavailable`, ce qui égarait le dépannage |
| E5 | 12.3, 7.1 (`reset_state`) | « Deux états en mémoire » (30 s et 1 h) | **Un seul** disjoncteur par processus : l'échéance `_blocked_until`, portée par `_trip()` à la plus lointaine des deux, et le statut retenu `_blocked_status` (E4) ; `reset_state()` remet tout à zéro | Équivalent pour le comportement (ouvert si l'un des deux états l'est = ouvert jusqu'à la plus lointaine échéance), avec moins de code |
| E6 | D15, 12.2 (points 3 et 4), 12.1 (« DNS muet »), R12, annexe C (C5) | Résolution DNS bornée par `/etc/hosts` (recommandé) et `RES_OPTIONS=timeout:1 attempts:2` ; pire cas d'environ 15 s | Mesuré avec un vrai DNS muet : `ldap3` appelle la résolution jusqu'à 4 fois par ouverture, `RES_OPTIONS` ne la borne pas (8 s avec un serveur DNS muet, 24 s avec trois, 48 s avec une ligne `search`). L'application résout donc **elle-même** le nom du contrôleur (`directory._resolve_within`), dans un fil abandonné au bout de `min(3 s, reste du budget)`, avant chaque connexion (compte de service, puis agent) ; un seul fil par processus (tant que le précédent est bloqué : refus immédiat). Échec : `unavailable`, cause `dns`, sans compter d'échec, disjoncteur de 30 s. `/etc/hosts` reste recommandé ; `RES_OPTIONS` ne fait que raccourcir la résolution abandonnée | Le budget de 10 s n'était pas tenu : un DNS muet figeait un processus gunicorn, qui sert aussi les familles. Résidu accepté : la bibliothèque refait la résolution sans borne ; si le DNS tombe dans les millisecondes qui séparent les deux, ce cas n'est pas borné (`/etc/hosts` le supprime) |
| E7 | 14 (étape 6), 3.2 (P20), annexe C (B17) | Recherche d'essai : « base trouvée, filtre accepté » ; une erreur de syntaxe du filtre est détectée côté client | La recherche d'essai n'est réussie que si elle retient **au moins une entrée** (ou atteint la limite de taille). Code 0 sans entrée : **échec**, « le filtre ne retient AUCUNE entrée (groupe d'admission vide ou mal nommé, base, ou droits de lecture du compte de service à vérifier) : tous les agents seraient refusés », code de sortie 1. Un groupe encore vide à la mise en service donne donc aussi un échec (voulu) : il doit compter au moins un membre, le compte de test de la DSI, avant le premier `ldap_check` | Un groupe d'admission renommé ou mal écrit, une base vide ou un filtre mal formé que la bibliothèque laisse partir (par exemple `(=x)` : toutes les erreurs de syntaxe ne sont pas détectées côté client) faisaient refuser tous les agents (« plus reconnu ») sans aucun événement d'alerte, avec un diagnostic, un minuteur et un `/sante` au vert |
| E8 | D15, 7.4 | Causes réseau et TLS en liste blanche | Nom à deux adresses : `ldap3` regroupe les échecs des adresses dans une seule exception ; chaque tentative est classée, et une cause TLS l'emporte quel que soit l'ordre des adresses (sinon, celle de la première) | Un certificat expiré ou une autre autorité étaient classés `network` (« port fermé, pare-feu ») dès que le nom avait deux adresses |
| E9 | 3.1 (ligne nginx), D11 | « nginx : aucune modification » | `deploy/nginx/resco-http.inc` : la table `$resco_uri_masque` masque aussi `/gestion/connexion-annuaire/activation/<uid>/<jeton>/` ; `core/logging.py` de même ; `resco-locations.inc` : commentaire seulement | Le jeton du lien d'activation (qui, avec le mot de passe de domaine, permet d'enregistrer un téléphone) était écrit en clair dans les journaux. `upgrade.sh` ne recopie pas la configuration nginx : geste manuel à la mise à jour (`mise-a-jour.md`, §11). Risque résiduel accepté : le journal d'**erreurs** nginx garde le jeton sur un refus 429 (lisible par `root` et `adm` seulement) |
| E10 | 4.3 (point 1) | Lien d'activation invalide : « la page « lien invalide » existante » | Pour un lien d'activation (`purpose = ldap_activation`, jamais selon l'état du compte), la page propose « Connexion avec l'annuaire » et de demander un nouvel e-mail d'activation à l'administrateur, au lieu de « Recevoir un nouveau lien » ; les liens locaux sont inchangés | « Recevoir un nouveau lien » mène à « Mot de passe oublié », qui n'envoie rien à un compte de l'annuaire |
| E11 | 4.3 (point 3) | Après l'activation, `mfa_setup` « exactement comme après une invitation locale » | Si l'étape intermédiaire (5 min) expire pendant une activation par l'annuaire (fonction active, compte de l'annuaire actif), l'agent est renvoyé vers `accounts:ldap_login` avec `LDAP_ACTIVATION_EXPIRED_MESSAGE` (« Votre activation a expiré. […] rouvrez le lien reçu par e-mail […] ») ; autres cas inchangés | La page locale lui demandait un mot de passe qu'il n'a pas. Non fait (facultatif) : le lien « Annuler et revenir à la connexion » de `mfa_setup.html` mène toujours à la page locale |
| E12 | 4.4, 4.5 | Messages précis après le code, sans précision sur leur place | Le refus du mot de passe par l'annuaire (après un code ou un lien valable) est rattaché au champ « Mot de passe de votre session » (erreur liée au champ, lien du résumé) ; les autres messages restent généraux | Accessibilité (erreurs liées aux champs, `mesures.md` §3.11) |
| E13 | 11.2, 9.5 | Gardes des vues de mot de passe local pour un compte non local | Si le compte est relié à l'annuaire **pendant** l'enregistrement d'un mot de passe local, la base le refuse (contrainte) : invitation et réinitialisation affichent la page « lien non valable », `password_change` affiche « Votre mot de passe est géré par l'annuaire… » et renvoie à l'accueil | Cette course donnait une erreur 500 et un journal `django.request` qui citait la ligne refusée |
| E14 | 9.7 (journal d'administration) | Libellés du détail `source` | « Mode de connexion : … » seulement pour les valeurs `local` et `ldap` ; toute autre valeur (`createadmin`) s'affiche « source : … », comme avant | L'événement « Premier administrateur créé » affichait « Mode de connexion : createadmin » |
| E15 | D17, 12.4 | Avertissement `resco.W101` affiché par les contrôles de Django | Les unités `resco-scheduler.service` et `resco-purge.service` lancent leur commande avec `--skip-checks` : les tâches planifiées ne répètent pas `resco.W101` ; `install.sh`, `upgrade.sh`, `check --deploy` et `ldap_check` le montrent toujours | Sinon l'avertissement revenait chaque minute dans le journal |
| E16 | O2, introduction du §15, 20.5 ; T10 | « Aucun test existant modifié (sauf une ligne de `admin_helpers.py`) » ; mais T10 demande d'« adapter le test qui compare l'ensemble exact des clés » | Deux tests existants touchés, d'une ligne chacun : `CONFIRM_ROUTES` de `admin_helpers.py`, et l'ensemble des clés d'un compte de `reports/tests/test_export_all.py` (ajout de `auth_source`) | Contradiction interne de la conception (T10 contre O2) : l'export contient désormais `auth_source`, le test ne peut pas passer sans cette ligne. À porter par le chef de projet dans O2, au §15 et en 20.5 |
| E17 | D2, 12.1 | Fonction absente : « aucune route (404), aucun lien, texte » | Les pages d'administration « Relier à l'annuaire » (explication sans formulaire) et « Repasser en local » répondent même fonction désactivée ; la fiche d'un compte resté relié garde son mode et l'action « Repasser en local » | Sortie de secours voulue (12.1) ; les tests existants de `CONFIRM_ROUTES` ouvrent ces pages |

---

## Questions à poser à la DSI

Ce courrier part **après l'accord d'hébergement**, séparément de `04-demande-dsi.md` (19.1), avec la fiche de l'annexe D et la mention « facultatif, hors chemin critique de l'ouverture ». Chaque question est suivie de sa raison. **Le bloc A d'abord** : il peut rendre tout le reste inutile.

**A. Existence d'un annuaire interrogeable (bloquant, porte G0)**

1. Existe-t-il un annuaire LDAP interrogeable (Active Directory sur Windows Server, Samba, OpenLDAP) ? Nom des contrôleurs, version de Windows Server. *Si la collectivité n'a qu'Entra ID / Microsoft 365, LDAP est impossible : il faudra OIDC.*
2. Sur un poste d'agent, que donne `dsregcmd /status` (`DomainJoined`) ? Les agents ouvrent-ils leur session avec `DOMAINE\nom` ? Y a-t-il Entra Connect (quel mode d'authentification) ? Un abonnement Entra Domain Services ? Un projet de suppression de l'AD local ? **Combien d'agents, dont combien de professeurs, ouvrent réellement une session sur un poste du domaine ?** Y a-t-il des comptes à carte à puce obligatoire, Windows Hello Entreprise ou du groupe Protected Users ? *Les autres resteront en comptes locaux avec invitation ; un mot de passe d'annuaire qu'on ne peut pas changer sans poste du domaine bloque l'agent.*
3. Un seul domaine ou plusieurs (enfants, forêts) ? Nom DNS du domaine, suffixes UPN. *La v1 ne gère qu'un domaine.*

**B. Réseau et transport**

4. Quel est le nom DNS complet d'**un** contrôleur (ou d'une adresse virtuelle) ? LDAPS 636 de préférence. Le flux TCP depuis la VM (zone exposée à Internet) vers ce contrôleur est-il admissible, et en quel délai ? **Lequel des trois schémas : A (contrôleur en lecture-écriture, direct), B (contrôleur en lecture seule ou relais LDAP en zone intermédiaire), C (pas de LDAP, OIDC avec votre fournisseur d'identité) ?** Le nom peut-il être inscrit dans `/etc/hosts` de la VM avec une adresse stable ? Le DNS de la VM résout-il rapidement ces noms ? *Une seule adresse : les délais de la bibliothèque ne sont pas bornés au-delà.*
5. Qui signe les certificats des contrôleurs ? Peut-on obtenir le PEM de l'autorité racine et des intermédiaires (un `.cer` DER se convertit) ? Le nom utilisé est-il dans les `dNSName` du SAN ? **Algorithme de signature de chaque certificat de la chaîne (SHA-256 au moins), clé RSA d'au moins 2048 bits, usage « authentification du serveur », extensions AKI et SKI présentes ?** LDAPS est-il déjà actif ? Dates d'expiration, renouvellement, qui prévient ? *Python 3.13 et OpenSSL 3.5 refusent SHA-1, RSA 1024 et une autorité sans identifiant de clé.*
6. Valeurs de « LDAP server signing requirements » et de « channel binding » ? TLS 1.2 minimum ? Les liaisons non authentifiées (mot de passe vide) et anonymes sont-elles bloquées (`dSHeuristics`) ? *L'application refuse de toute façon un mot de passe vide avant le réseau ; la réponse documente le comportement du serveur.*

**C. Compte de service**

7. Acceptez-vous un compte de service **en lecture seule** : lecture de `objectGUID`, `mail` / `userPrincipalName`, `displayName` et de l'appartenance au groupe d'admission ; ouverture de session interactive, RDP et batch refusée ; flux autorisé depuis l'adresse de la VM seulement ; mot de passe de 32 caractères alphanumériques **sans expiration** (ou rotation par deux comptes) ; **exempté du verrouillage ou à seuil d'au moins 5** ? Qui le détient ?
   *Attention : dans Active Directory, tout compte authentifié lit déjà presque tout l'annuaire (utilisateurs, groupes, ordinateurs, comptes de service). Ce qui limite réellement ce compte est le pare-feu (seul le port 636 vers le contrôleur désigné, ni 88, ni 445, ni 135), l'interdiction d'ouverture de session et l'absence de droit sur les attributs sensibles, pas une délégation sur l'unité d'organisation.* Un **contrôleur en lecture seule en zone démilitarisée** (politique de réplication de mots de passe vide) ou un **relais LDAP** est-il possible ? *C'est la forme à privilégier pour un hôte exposé à Internet.* L'attribut « Se connecter à » du compte peut provoquer le sous-code 531 sur une liaison simple : s'en passer, restreindre au pare-feu.

**D. Structure et identité**

8. DN de base de recherche (unité d'organisation des agents) ? Nom de connexion de l'agent : UPN, `sAMAccountName` ou e-mail ? L'UPN est-il identique à l'adresse e-mail professionnelle (alors préférer `userPrincipalName`, unique dans la forêt) ? L'attribut `mail` est-il renseigné et **unique** (boîtes partagées, alias, homonymes) ? **Un agent peut-il modifier son propre `mail` ?** *Le rattachement se fait une fois par une recherche sur cet attribut ; ensuite seul l'identifiant immuable compte.* L'adresse des professeurs dans l'annuaire est-elle la même que celle de l'application ?
9. Quand un agent part : compte désactivé, déplacé ou supprimé, sous quel délai ? Une adresse ou un UPN peuvent-ils être réattribués, après quel délai ?

**E. Groupe d'admission**

10. Peut-on créer un groupe de sécurité dédié (par exemple `Rendevo-Agents`) dont la seule fonction est d'autoriser la connexion ? Type et étendue, qui en gère les membres, y a-t-il des groupes imbriqués ? Acceptez-vous le contrôle d'appartenance imbriquée (règle de chaîne) sur une seule entrée ? *Retirer quelqu'un du groupe lui ferme la porte sans intervention sur l'application.*

**F. Verrouillage et mots de passe (déterminent N et le verrou)**

11. Politique effective de verrouillage : **seuil le plus bas** applicable aux agents, aux professeurs (stratégies de mots de passe affinées incluses) et au compte de service ; fenêtre de réinitialisation du compteur ; durée ; qui déverrouille, en quel délai ? La supervision alerte-t-elle sur des verrouillages massifs (événements 4740 et 4625) ? Acceptez-vous que l'application génère des échecs attribués à l'adresse de la VM, plafonnés à seuil − 2 et **jamais sans second facteur** ? *Donne `RESCO_LDAP_AD_LOCKOUT_THRESHOLD` et `RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES` (sans eux la fonction reste fermée).*
12. **Durée de validité des mots de passe, indicateur « changer à la prochaine ouverture de session » à la création des comptes** : comment un agent qui n'ouvre pas de session sur un poste du domaine change-t-il un mot de passe expiré ? Les mots de passe d'annuaire sont-ils déjà protégés par une double authentification sur les services exposés à Internet (messagerie, VPN) ? **Le RSSI accepte-t-il qu'une application exposée à Internet reçoive les mots de passe de domaine des agents, après un code de double authentification valable ?** Une alternative OIDC ou SAML (ADFS, Keycloak, Entra ID, ProConnect) existe-t-elle ?

**G. Conformité et détection**

13. Le RSSI et le DPO ont-ils été informés du nouveau flux ? Faut-il l'inscrire au dossier d'homologation, au registre et à l'analyse d'impact ?
14. Un **SIEM ou un SOC** détecte-t-il des échecs de liaison venant d'une même adresse vers de nombreux comptes (signature de pulvérisation) et réagit-il automatiquement (isolement de la VM, donc site indisponible) ? La VM peut-elle être déclarée ? Les événements Windows **4625** (échec) et **4740** (verrouillage) portent-ils l'adresse de la VM ou celle d'un contrôleur ? Pouvez-vous rapprocher vos journaux des horodatages (UTC) que l'application fournit ? *L'événement 4771 est propre à Kerberos et ne concerne pas une liaison LDAP simple.*

**H. Recette et incidents**

15. Peut-on disposer d'un environnement de test et de comptes de test : normal, désactivé, verrouillé, mot de passe expiré, à changer à la prochaine ouverture, compte expiré, heures de connexion, hors groupe, groupe imbriqué, mail partagé, Protected Users, carte à puce, compte sacrificiel de verrouillage ? Peut-on activer l'audit des événements 2889 et 3039 à 3041 pendant les essais ?
16. Contact et délai pour un incident, une rotation de certificat ou un changement de politique ? La DSI accepte-t-elle les interrupteurs de la section 16.2 (désactiver le compte de service, fermer le flux, retirer un agent du groupe, sans effet de verrouillage) ? La VM est-elle synchronisée en NTP avec les contrôleurs ? Qui conserve le mot de passe et le secret de double authentification du compte de secours dans le coffre de la DSI ?
