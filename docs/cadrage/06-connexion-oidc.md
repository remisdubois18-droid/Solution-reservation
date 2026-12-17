# Connexion des agents par le fournisseur d'identité de la collectivité (OpenID Connect, Microsoft Entra ID) : conception

> **Statut** : conception v1, relue par une revue sceptique (annexe A), avant implémentation. Date : 16 octobre 2026.
> **Exigences concernées** : EF-10 (connexion), ENF-01 (indépendance), ENF-04 (sécurité), ENF-06 (RGPD).
> **Pourquoi** : si la collectivité n'a que Microsoft 365 / Entra ID, sans Active Directory local, la connexion par
> l'annuaire (LDAP, [`05-connexion-annuaire.md`](05-connexion-annuaire.md)) est impossible. OpenID Connect (OIDC) est
> l'évolution prévue par sa section 18 : **l'application ne voit plus jamais le mot de passe** de l'agent et n'ouvre
> aucun flux vers un annuaire interne.
> **Lecteurs** : le porteur (non développeur), les développeurs, la DSI et le RSSI.
> **Écarts d'implémentation** : relevés à l'annexe B. Là où ils divergent, le code fait foi.

---

## 0. Décisions et justification

| Id | Décision | Justification |
|---|---|---|
| O1 | **Aucune nouvelle dépendance.** Un seul fichier, `accounts/oidc.py`, parle au fournisseur, avec la seule bibliothèque standard de Python (`http.client`, `ssl`, `json`, `hashlib`, `hmac`, `secrets`, `base64`) | Budget 0 €, pérennité, ENF-01. Les bibliothèques OIDC (`authlib`, `mozilla-django-oidc`, `PyJWT` + `cryptography`) imposent leur parcours ou une bibliothèque compilée de plus ; le besoin réel tient en quelques centaines de lignes lisibles, testées contre un faux fournisseur |
| O2 | **Signature RS256 vérifiée** avec la clé publique du JWKS, en bibliothèque standard : vérification RSASSA-PKCS1-v1_5 (RFC 8017, §8.2.2) = une exponentiation modulaire (`pow`) puis **comparaison de l'encodage complet attendu** (jamais d'analyse de la structure déchiffrée). **En plus**, le jeton n'est accepté que s'il vient de l'échange direct avec le point de jeton, en TLS vérifié | La vérification d'une signature RSA n'utilise que des données publiques : pas de risque de fuite par canal auxiliaire. La comparaison de l'encodage complet ferme la classe d'attaques de Bleichenbacher 2006 (analyse laxiste de l'encodage). Défense en profondeur : un jeton falsifié est refusé même si le TLS était contourné, et un jeton injecté autrement que par l'échange direct n'est jamais lu. Le recours au seul TLS (OIDC Core §3.1.3.7, point 6), permis par la norme, n'est donc **pas** retenu |
| O3 | **Fonction absente tant que `RESCO_OIDC_ISSUER` est vide** : routes en 404, aucun lien, texte, choix de mode ni clé de `/sante`. Variables `RESCO_OIDC_*` dans `/etc/resco/resco.env` ; le **secret client n'est jamais en base**. Configuration fautive = fonction fermée + avertissement Django `resco.W104`, jamais une erreur de démarrage | Même règle que l'annuaire (D2, D17 de la conception LDAP) |
| O4 | **Flux « code d'autorisation » avec PKCE (S256), `state` et `nonce`**, client confidentiel (secret client envoyé dans le corps, `client_secret_post`), `response_mode=query`, portées `openid profile`, `prompt=select_account`. Départ en POST avec CSRF ; la réponse de départ élargit sa directive CSP `form-action` à l'hôte du fournisseur | Flux recommandé (OAuth 2.0 Security BCP, RFC 9700). `query` et non `form_post` : le retour est une navigation GET de premier niveau, pour laquelle le témoin de session `SameSite=Lax` est envoyé (un POST venant de Microsoft ne l'aurait pas). `profile` est nécessaire pour recevoir `oid`. `select_account` : sur un poste partagé, Microsoft ne reprend pas en silence la session de l'agent précédent. Chrome applique `form-action` à la redirection qui suit un formulaire : sans l'élargissement, le départ serait bloqué |
| O5 | **Découverte** par `<émetteur>/.well-known/openid-configuration` : HTTPS obligatoire, certificat vérifié (magasin du système, ou `RESCO_OIDC_CA_FILE`), délais bornés (résolution du nom comprise), taille de réponse bornée, **aucune redirection suivie**, `issuer` découvert **identique** à `RESCO_OIDC_ISSUER`, et **les trois points d'accès utilisés** (autorisation, jeton, clés) **sur l'hôte de l'émetteur** (les autres, comme `userinfo_endpoint` sur `graph.microsoft.com`, sont ignorés). Proxy sortant facultatif (`RESCO_OIDC_PROXY`, tunnel `CONNECT`, TLS de bout en bout avec Microsoft) | Un document de découverte piégé ne peut pas envoyer le navigateur ni le serveur vers un autre hôte. Pour Entra ID, ces trois points sont sur `login.microsoftonline.com`. Beaucoup de collectivités imposent un proxy sortant |
| O6 | **Validation stricte du jeton d'identité** : `alg` = `RS256` exactement (ni `none`, ni `HS256`, ni en-tête `crit`, `jku`, `x5u`, `jwk`), `kid` connu du JWKS, signature ; `iss` = émetteur ; `aud` = identifiant client (si plusieurs audiences, `azp` obligatoire) ; `azp` = identifiant client s'il est présent ; `exp`, `iat`, `nbf` (tolérance d'horloge 120 s ; `iat` de moins de 10 min) ; `nonce` = celui de la session ; **Entra ID** : `ver` = `2.0`, `tid` = locataire attendu, `oid` présent (GUID), comptes invités et personnels refusés (`idp` présent et différent du locataire, sous sa forme v2 ou v1 `https://sts.windows.net/<tid>/` ; `acct` **exigée** et égale à 0). Clés RSA de 2048 à 8192 bits, exposant 65537 | Liste de l'OIDC Core §3.1.3.7, durcie. Le locataire est vérifié deux fois (émetteur propre au locataire, puis `tid`) |
| O7 | **Comptes pré-créés et rattachés** par l'administrateur, comme pour l'annuaire. Nouvelle source `oidc`. Identifiant **immuable** dans `external_id` : `oid:<oid>@<tid>` (Entra ID) ou `sub:<empreinte SHA-256 de émetteur + sub>` (autre fournisseur). **Le compte est toujours retrouvé par cet identifiant, jamais par l'adresse e-mail** (ni `email`, ni `preferred_username`, ni `upn`, modifiables) | Recommandation de Microsoft (« use `oid` and `tid` ») ; une adresse réattribuée ou un compte recréé ne reprend jamais un compte de l'application. Pas de création à la première connexion (JIT), pas de rôles par groupes : D7 de la conception LDAP |
| O8 | **Rattachement par l'« ID d'objet »** que la DSI lit dans le centre d'administration Entra (ou exporte en CSV pour tous les agents). L'application ne peut pas le vérifier (aucune API Microsoft Graph, aucune permission demandée) : un **nouvel identifiant épinglé réinitialise toujours la double authentification** et l'agent **active** son compte par un **lien reçu par e-mail**, qui exige, dans le même parcours, la connexion Microsoft **dont l'identifiant doit être celui épinglé**, puis l'enregistrement du téléphone | L'activation prouve la boîte e-mail, l'identité Microsoft (authentification faite pendant la tentative : `prompt=login`, `auth_time`, B10) et le téléphone. Ce ne sont pas trois preuves indépendantes quand la boîte (Microsoft 365) et le compte Microsoft tombent ensemble (mot de passe Microsoft volé) : limite n° 32 de `docs/securite/mesures.md`. Une faute de copie de l'identifiant (celui d'un collègue) ne donne donc **jamais** accès au compte : le collègue n'a pas la boîte e-mail. Sans cela, avec `RESCO_OIDC_TRUST_MFA`, le collègue serait entré directement. Coût : l'agent rescanne un code QR une fois, à la bascule |
| O9 | **Double authentification** : par défaut, **le code TOTP de l'application reste demandé** après le retour de Microsoft (page existante `mfa_verify`, inchangée). Option `RESCO_OIDC_TRUST_MFA` (`amr` ou `acrs:<identifiant>`) qui dispense du code **seulement** si le jeton prouve une authentification multifacteur **de cette connexion** : avec l'option, la demande porte `prompt=login` et `max_age=600`, et la dispense exige `auth_time` de moins de 10 minutes (revendication facultative à ajouter) ; à défaut, le code est demandé. **Jamais de dispense par défaut**, et l'activation par lien (avec enregistrement du téléphone) reste obligatoire même avec l'option. Décision écrite du RSSI avant de l'activer | Le MFA d'Entra ID imposé par accès conditionnel demande une licence payante (Entra ID P1) que la collectivité n'a peut-être pas : le TOTP de l'application est alors le seul second facteur. Avec l'option, le téléphone enregistré reste le recours si l'option est retirée |
| O10 | **Administrateur = compte local** (contrainte `staffuser_admin_is_local`, déjà générale ; **remplacée en version 1.1.0** par « au moins un administrateur actif en compte local », tenue par l'application) ; **comptes locaux de secours inchangés** ; la page de connexion locale (`login_view`) **n'est pas modifiée** (son gabarit reçoit seulement un lien quand la fonction est activée) | Si Microsoft est injoignable, ou si la configuration est fautive, les administrateurs se connectent toujours |
| O11 | **OIDC et LDAP peuvent coexister** : chaque compte a une seule source, choisie par l'administrateur | Aucune interaction technique (pages, routes, compteurs et journaux distincts). Utile pendant une migration de l'annuaire local vers Entra ID. Chaque fonction se désactive seule |
| O12 | **Refus fermé** : fournisseur injoignable, certificat refusé, réponse inattendue, jeton invalide = refus avec un message clair, **jamais une erreur 500**, jamais de bascule vers un mot de passe local (un compte `oidc` n'en a pas : la base l'impose). Disjoncteur par processus de 30 s après une panne | Comme pour l'annuaire (D6) |
| O13 | **Messages** : avant un jeton valable (session expirée, `state` faux, erreur renvoyée par Microsoft, jeton invalide), message **générique**. Après un jeton valable (identité prouvée par Microsoft), message **précis** : aucun compte relié, activation en attente, compte verrouillé | Un message précis ne renseigne qu'une personne déjà authentifiée par le locataire de la collectivité |
| O14 | **Aucun jeton conservé** : ni jeton d'identité, ni jeton d'accès, ni jeton de rafraîchissement, ni nom, ni adresse reçus de Microsoft. Seul l'identifiant épinglé est en base | Minimisation (ENF-06). L'application n'appelle aucune API Microsoft |
| O15 | **Pas de déconnexion fédérée** en v1 : « Se déconnecter » ferme la session de l'application, pas celle de Microsoft | Simplicité ; la session de l'application dure 8 h au plus, comme pour les autres comptes. À signaler dans le guide (poste partagé : se déconnecter aussi de Microsoft 365) |

---

## 1. Parcours

### 1.1 Connexion d'un compte déjà activé

```
 Navigateur                       resco                                              Microsoft Entra ID
 GET /gestion/connexion-oidc  --> page « Connexion avec le compte de la collectivité » (bouton)
 POST (CSRF)                  --> A. compteur par adresse IP « oidc-ip » ........................ 429
                                  B. configuration utilisable ? découverte (cache 1 h) ...... panne : message
                                  C. state, nonce, code_verifier aléatoires, rangés dans la session
                                     (« oidc_flows », indexées par state, 10 min, 3 au plus : plusieurs onglets)
                              <-- 302 vers le point d'autorisation (client_id, redirect_uri, scope, state,
                                     nonce, code_challenge S256, response_mode=query) ------------------------->
                                                                                      authentification Microsoft
 GET /gestion/connexion-oidc/retour?code=…&state=…  <---------------------------------------------------------
                                  D. compteur « oidc-ip » ; tentative lue ET RETIRÉE de la session (usage unique)
                                  E. tentative absente ou expirée, state différent (comparaison à temps constant),
                                     paramètre « iss » différent (RFC 9207), erreur renvoyée par Microsoft
                                     -> message générique, AUCUN échange réseau
                                  F. échange du code au point de jeton (POST, secret client, code_verifier)
                                     ............................................................................>
                                  G. validation du jeton d'identité (O6) ; JWKS rechargé une fois si « kid » inconnu
                                  H. identifiant épinglé calculé (O7) ; compte cherché par (oidc, identifiant)
                                  I. refus PRÉCIS si : aucun compte, inactif, verrouillé (codes faux), activation en attente
                                  J. start_pre_mfa (session entièrement renouvelée) puis :
                                     - par défaut : redirection vers mfa_verify (code TOTP, page existante) ;
                                     - RESCO_OIDC_TRUST_MFA et MFA prouvé par le jeton : complete_login
```

`complete_login` reste **l'unique appelant** de `login()` (test `ast` existant). `mfa_verify`, son verrouillage progressif
(5 codes faux, puis 1, 5, 15, 60 min) et ses limites restent ceux des autres comptes.

### 1.2 Activation (première connexion, ou après un nouvel identifiant ou une réinitialisation de la double authentification)

1. L'administrateur relie le compte (création, ou page « Relier au compte Microsoft ») : identifiant épinglé, double
   authentification effacée, e-mail `staff_oidc_welcome` avec un **lien signé** (jeton `default_token_generator`,
   3 jours, lié au mot de passe inutilisable, à la dernière connexion et à l'adresse).
2. `GET /gestion/connexion-oidc/activation/<uid>/<jeton>/` : lien valable ET compte actif, source `oidc`, sans double
   authentification ; sinon la page « lien invalide » existante (compteur `link-invalid`).
3. `POST` (CSRF) : compteurs `oidc-ip` et `oidc-activation:<pk>` ; même départ qu'en 1.1, la tentative mémorise en plus
   le compte et le jeton du lien.
4. Retour : mêmes étapes D à G ; le jeton doit en plus porter `auth_time` postérieur au départ de la tentative (la
   demande porte `prompt=login` et `max_age=600` : une session Microsoft déjà ouverte ne suffit pas ; refus
   `check : auth_time` sinon, B10) ; puis le lien est **revérifié** (jeton toujours valable, compte toujours actif,
   `oidc`, sans double authentification) et l'identifiant calculé doit être **égal à l'identifiant épinglé** du
   compte ; sinon refus « ce compte Microsoft n'est pas celui prévu » et événement `oidc_identity_mismatch`.
5. `start_pre_mfa` puis `mfa_setup` (code QR), exactement comme une invitation ; le premier code connecte et tue le lien.

C'est le **seul** chemin qui ouvre `mfa_setup` à un compte `oidc`.

### 1.3 Ce qui ne change pas

Page locale, page de l'annuaire, invitation, mot de passe oublié (un compte `oidc` reçoit la même réponse qu'une adresse
inconnue, sans e-mail), changement de mot de passe (refusé avant lecture du formulaire), site public, familles.

---

## 2. Configuration : variables `RESCO_OIDC_*`

Lues brutes dans `resco/settings.py` ; c'est `accounts/oidc.py` qui contrôle. Redémarrage nécessaire.

| Variable | Obligatoire | Rôle |
|---|---|---|
| `RESCO_OIDC_ISSUER` | oui (vide = fonction absente) | émetteur, par exemple `https://login.microsoftonline.com/<ID du locataire>/v2.0` ; HTTPS, sans paramètre ni fragment ; `common`, `organizations` et `consumers` refusés |
| `RESCO_OIDC_CLIENT_ID` | oui | « ID d'application (client) » de l'inscription |
| `RESCO_OIDC_CLIENT_SECRET` | oui | « valeur » du secret client (jamais en base ; le nom contient `SECRET` : masqué dans les rapports d'erreur de Django) |
| `RESCO_OIDC_TENANT_ID` | oui pour Entra ID | « ID du locataire » ; doit figurer dans l'émetteur ; vérifié dans `tid` |
| `RESCO_OIDC_TRUST_MFA` | non (vide = code TOTP toujours demandé) | `amr` : dispense si `amr` contient `mfa` ; `acrs:<id>` : dispense si `acrs` contient ce contexte d'authentification (demandé à Microsoft par le paramètre `claims`). Toute autre valeur : ignorée (code demandé) et avertissement |
| `RESCO_OIDC_CA_FILE` | non | autorité de certification à utiliser **à la place** du magasin du système (recette, proxy d'inspection TLS de la DSI) |
| `RESCO_OIDC_PROXY` | non | proxy sortant `http://hôte:port` (sans identifiants) : tunnel `CONNECT`, TLS vérifié de bout en bout avec Microsoft |
| `RESCO_OIDC_SECRET_EXPIRES` | non (recommandé) | date d'expiration du secret client (`AAAA-MM-JJ`) : avertissement de `oidc_check`, du contrôle Django et de `/sante` 30 jours avant |

L'adresse de retour n'est pas réglable : `RESCO_SITE_URL` + `/gestion/connexion-oidc/retour`. Elle est affichée par la
commande `oidc_check` pour être recopiée à l'identique dans l'inscription.

---

## 3. Modèle de données (migration `core/migrations/0005_staffuser_oidc.py`)

- `StaffUser.AuthSource.OIDC = "oidc"` (« Compte Microsoft de la collectivité »).
- Contrainte `staffuser_external_id_matches_source` étendue : `(source ∈ {ldap, oidc} ET identifiant non vide) OU
  (source = local ET identifiant vide)`. Les autres contraintes (`staffuser_ldap_no_password`,
  `staffuser_admin_is_local`, unicité `(source, identifiant)`) valent déjà pour toute source non locale.
- `is_invited` et `StaffUserManager.invited()` : un compte `oidc` sans double authentification est « activation en
  attente », comme un compte de l'annuaire.
- Aucune colonne ajoutée (pas de compteur : l'application ne voit pas le mot de passe). Migration réversible ; le retour
  arrière échoue (fermé) tant qu'un compte `oidc` existe : les repasser en local d'abord.

---

## 4. Menaces et protections

| # | Menace | Protection | Test |
|---|---|---|---|
| M1 | Jeton forgé ou modifié | signature RS256 vérifiée avec le JWKS ; `alg` imposé ; jeton lu seulement dans la réponse directe du point de jeton | jeton signé par une autre clé, octet modifié, `alg: none`, `HS256` signé avec la clé publique, `kid` inconnu |
| M2 | Rejeu d'un jeton ou d'un retour | `nonce` lié à la session ; tentative retirée de la session à la première lecture ; code à usage unique côté Microsoft | même retour présenté deux fois ; jeton d'une autre session (`nonce` différent) |
| M3 | CSRF de connexion (« login CSRF »), injection de code | `state` aléatoire de 256 bits lié à la session ; départ en POST avec CSRF ; PKCE S256 | `state` absent, faux ; tentative d'une autre session |
| M4 | Jeton d'un autre locataire, d'une autre application, invité | émetteur propre au locataire, `tid`, `aud`, `azp`, `idp` | locataire faux, audience fausse, `azp` faux, invité |
| M5 | Jeton périmé ou futur | `exp`, `nbf`, `iat` (tolérance 120 s) | jeton expiré, émis dans le futur, trop ancien |
| M6 | Reprise d'un compte par une adresse réattribuée | compte retrouvé par `oid` + `tid` seulement | même adresse, autre `oid` : refus |
| M7 | Mauvais identifiant saisi par l'administrateur | activation obligatoire par lien e-mail + identité égale à l'identifiant épinglé + téléphone (O8) | activation avec un autre compte Microsoft : refus |
| M8 | Découverte ou point d'accès piégé, redirection ouverte | HTTPS, certificat, même hôte, aucune redirection suivie, `issuer` identique | point d'accès sur un autre hôte, 302, HTTP, certificat d'une autre autorité |
| M9 | Fournisseur lent ou en panne : processus bloqués (ils servent aussi les familles) | délai de 5 s par échange et budget de 10 s par connexion, résolution du nom bornée, réponses bornées (1 Mo), disjoncteur de 30 s, compteur par adresse | serveur muet, réponse énorme, panne puis disjoncteur |
| M10 | Amplification : un anonyme fait appeler Microsoft par le serveur | un appel au point de jeton exige une tentative ouverte dans la même session (`state`) ; compteur `oidc-ip` ; limite nginx des pages de connexion | — |
| M11 | Fuite du code ou du lien d'activation dans les journaux | adresses masquées dans `core/logging.py` et `$resco_uri_masque` de nginx | test de masquage existant (parcourt toutes les routes à jeton) + retour |
| M12 | Fuite du secret client | variable d'environnement seulement, jamais journalisée, masquée dans les rapports d'erreur, `sensitive_variables` | sentinelle absente des journaux et réponses |
| M13 | Hameçonnage en temps réel | limite commune avec le TOTP (mesures.md n° 24 c) ; Microsoft peut imposer une méthode résistante (FIDO2) | — |
| M14 | Dispense de TOTP abusive | jamais par défaut ; seulement `amr` contenant `mfa` (émis par Entra ID seulement après un MFA réel) ou `acrs` attendu, lus dans un jeton dont la signature est vérifiée | option absente : code demandé même avec `mfa` ; option `amr` sans `mfa` : code demandé |
| M15 | Session de l'application ouverte après le départ de l'agent | 8 h au plus ; désactiver aussi le compte dans l'application (ferme les sessions) ; arrêt immédiat (`RESCO_OIDC_ISSUER` vidé) : sessions et étapes intermédiaires des comptes Microsoft fermées à la requête suivante (B11) | session ouverte puis fonction désactivée : déconnexion ; code ou code de secours après l'arrêt : refus |
| M17 | Session Microsoft volée (téléphone déverrouillé, hameçonnage relayé) et boîte Microsoft 365 lue par le voleur : après « Réinitialiser la double authentification », il ouvre le lien d'activation et enregistre son téléphone | activation : `prompt=login`, `max_age=600` et `auth_time` postérieur au départ de la tentative, exigés (B10) ; procédure « téléphone volé » : la DSI révoque les sessions et change le mot de passe avant la réinitialisation | `auth_time` vieux de 3 jours, absent, antérieur au départ ou futur : refus ; récent : activation |
| M16 | Clé de signature tournée par Microsoft | JWKS rechargé si `kid` inconnu (au plus une fois par minute) | rotation |

**Ce qui n'est pas couvert** : la sécurité du compte Microsoft lui-même (mot de passe, MFA, accès conditionnel) relève
de la DSI ; une compromission du locataire de la collectivité ou de l'inscription d'application (secret volé par un
administrateur Entra) permet de se présenter comme n'importe quel agent — d'où le TOTP conservé par défaut.

---

## 5. Journal et RGPD

| Événement | Quand | Détail |
|---|---|---|
| `login_failed` (existant) | tout refus | `source=oidc`, `reason` (liste fermée : `oidc_no_flow`, `oidc_state`, `oidc_provider_error`, `oidc_unavailable`, `oidc_token_invalid`, `oidc_unknown_account`, `inactive_account`, `locked_account`, `oidc_not_activated`, `oidc_identity_mismatch`…), `detail` en liste blanche |
| `login_password_ok` (existant) | jeton accepté | `source=oidc`, `mfa_trusted` |
| `oidc_unavailable` | réseau, TLS, délai, réponse inattendue | `cause` (liste blanche) ; au plus 3 par 10 min |
| `oidc_config_error` | configuration fautive | `problem` ; au plus 3 par 10 min |
| `oidc_token_invalid` | jeton refusé (signature, émetteur, audience, locataire…) : possible attaque | `check` ; au plus 3 par 10 min |
| `oidc_identity_mismatch` | activation avec un autre compte Microsoft | préfixes de 8 caractères |
| `admin_auth_source_changed`, `admin_oidc_relinked` | bascule, nouvel identifiant | préfixes de 8 caractères |

Jamais journalisés : code, jetons, secret, `state`, `nonce`, identifiant complet, nom, adresse reçus de Microsoft.
`/sante` (fonction activée seulement) : `checks.oidc_incidents_15min`, sans changer `status`.

**Données reçues d'Entra ID** (registre RGPD) : `oid`, `tid`, `sub`, `name`, `preferred_username`, `amr`/`acrs` s'ils
sont configurés, horodatages. Seuls `oid` et `tid` sont conservés (identifiant épinglé, durée du compte). Le reste ne
vit que le temps de la requête. Microsoft reçoit l'adresse IP et le navigateur de l'agent lors de son authentification
(traitement de la collectivité, contrat Microsoft 365 existant). L'application ne demande aucune permission Microsoft
Graph.

---

## 6. Tests

1. **Faux fournisseur** (`accounts/tests/oidc_provider.py`) : un vrai serveur HTTPS local (fil d'exécution, port
   aléatoire), certificat signé par une **autorité de test** générée pour les tests, découverte, autorisation (renvoie un
   code), jeton (vérifie secret, `code_verifier`, `redirect_uri`, code à usage unique), JWKS ; chaque réponse peut être
   altérée par le test (jeton falsifié, mauvaise clé, `alg`, revendications, redirection, lenteur, taille).
2. **Bout en bout** avec le client de test de Django : connexion complète, activation, TOTP, dispense, chaque refus
   (`nonce` rejoué, `state` absent, locataire ou audience faux, jeton expiré, signature fausse…), aucune erreur 500.
3. **RSA** : vecteurs de vérification, encodage dégradé, exposant 3 (Bleichenbacher), clé trop courte.
4. **Fonction désactivée** : routes 404, aucun texte, rien dans `/sante`, aucun mode proposé.
5. **Régression** : comptes locaux et de l'annuaire inchangés, OIDC activé.
6. **Modèle et administration** : contrainte, migration réversible, bascules, liens.
7. **Navigateur** (`e2e/`) : si simple, un parcours avec le faux fournisseur.

---

## 7. Questions pour la DSI (à joindre au courrier)

1. La collectivité a-t-elle **Entra ID** (Microsoft 365) pour tous les agents concernés, y compris les professeurs ?
   Quel est l'**ID du locataire** ?
2. Qui peut **inscrire une application** (rôle « Administrateur d'application ») et créer le secret client ? Qui en
   assure la **rotation** (durée de validité proposée : 12 mois, rappel au calendrier) ?
3. La VM peut-elle joindre `login.microsoftonline.com` en HTTPS (port 443) **directement** ? Un **proxy sortant** est-il
   imposé (non pris en charge par la v1 : à signaler) ? Une inspection TLS (autorité interne à fournir) ?
4. L'**accès conditionnel** (licence Entra ID P1) est-il disponible ? Si oui : MFA imposé à cette application ?
   Restriction aux appareils gérés, aux pays ? Souhaitez-vous que l'application se fie à ce MFA
   (`RESCO_OIDC_TRUST_MFA`) ? Décision écrite du RSSI nécessaire.
5. La revendication facultative `amr` (ou `acrs`) peut-elle être ajoutée au jeton d'identité ?
6. Faut-il restreindre l'application à un **groupe** d'agents (« Affectation requise » sur l'application d'entreprise) ?
   (Recommandé.)
7. La DSI peut-elle fournir l'**ID d'objet** de chaque agent concerné (export CSV des utilisateurs) ?
8. Les comptes invités (B2B) doivent-ils être exclus ? (La v1 les refuse ; la revendication facultative `acct` le
   confirme.)
9. **« Affectation requise »** sur l'application d'entreprise, limitée au groupe des agents concernés : **exigée**
   (première barrière contre tout compte du locataire qui ne devrait pas entrer).
10. Procédure de départ : la DSI prévient l'administrateur de l'application, qui désactive aussi le compte (la
    désactivation dans Entra ID n'est pas propagée ; une session ouverte dure 8 h au plus).

---

## Annexe A : traitement de la revue sceptique (16/10/2026)

| # | Constat | Gravité | Traitement |
|---|---|---|---|
| 1 | CSP `form-action 'self'` : Chrome bloque la redirection vers Microsoft après le POST de départ | bloquant | **retenu** : la réponse de départ porte `form-action 'self' https://<hôte du fournisseur>` (O4) ; test d'en-tête et test navigateur |
| 2 | « Tous les points d'accès sur l'hôte » fermerait la fonction (`userinfo_endpoint` sur `graph.microsoft.com`) | bloquant | **retenu** : seuls les trois points utilisés sont contrôlés (O5) |
| 3 | `amr` peu fiable, MFA ancien de la session Microsoft | important | **en partie** : l'option est exigée par le cahier des charges et reste désactivée par défaut ; `amr` est bien une revendication facultative des jetons v2 (documentation Microsoft, « v2.0-specific optional claims ») ; ajout de `prompt=login`, `max_age` et du contrôle d'`auth_time` (O9) ; décision écrite du RSSI |
| 4 | Poste partagé : session Microsoft reprise en silence | important | **retenu** : `prompt=select_account` (ou `login` avec la dispense) |
| 5 | Contrôle des invités par `idp` faux (forme v1) | important | **retenu** : `idp` absent, égal à l'émetteur ou à `https://sts.windows.net/<tid>/` ; `acct` = 0 s'il est présent ; « Affectation requise » exigée (question 9) |
| 6 | Proxy sortant fréquent | important | **retenu** : `RESCO_OIDC_PROXY` (tunnel `CONNECT`, une vingtaine de lignes, testé) |
| 7 | Expiration du secret client | important | **retenu** : `invalid_client` = configuration fautive explicite ; `RESCO_OIDC_SECRET_EXPIRES` et avertissement 30 jours avant ; `client_secret_post` |
| 8 | Départs non propagés | important | **retenu** : procédure (question 10) ; `oidc_check --comptes` liste les comptes `oidc` sans connexion depuis 90 jours |
| 9 | RFC 9207 : `iss` non envoyé par Entra | mineur | **retenu** : comparé s'il est présent, jamais exigé |
| 10 | Plusieurs onglets | mineur | **retenu** : 3 tentatives au plus, indexées par `state` ; message dédié si la tentative est introuvable |
| 11 | Anciens liens d'activation | mineur | déjà couvert : chaque bascule appelle `set_unusable_password()` (nouvelle empreinte), les anciens liens meurent |
| 12 | Précisions RSA, `ver` | mineur | **retenu** : longueur = k, s < n, 2048 bits au moins, e = 65537, `kty`/`use`, base64url strict ; `ver` = `2.0` |
| 13 | Amplification, sessions anonymes | mineur | compteur par adresse et nginx jugés suffisants ; `clearsessions` (purge existante) à vérifier en exploitation |
| 14 | Résolution bornée puis connexion à l'adresse résolue | mineur | déjà ainsi |
| 15 | Export CSV des ID d'objet | mineur | **retenu** : registre RGPD (à détruire après saisie) |
| — | Branche « autre fournisseur » (`sub`) inutile | complexité | **non retenu** : une dizaine de lignes, testées avec le faux fournisseur ; elle garde ouverte une piste gratuite (ProConnect) sans refonte. Documentée « non recettée » |

## Annexe B : écarts entre la conception et l'implémentation (et relectures du code)

| # | Écart | Raison |
|---|---|---|
| B1 | La directive CSP `form-action` est élargie sur la **page du bouton** (connexion, activation), et non sur la réponse de redirection | Le test navigateur (`e2e/oidc.cjs`) a montré que Chrome applique la directive de la page qui contient le formulaire à la redirection qui suit son envoi |
| B2 | `acct` est **exigée** (refus si absente), au lieu d'être seulement contrôlée si présente | Relecture de sécurité : `idp` n'est pas garanti dans un jeton v2 ; sans `acct`, un invité relié par erreur passerait |
| B3 | La dispense `acrs:<id>` exige aussi `amr` = `mfa` ; `oidc_check` avertit quand une dispense est active | Relecture : `acrs` peut être émise alors que la stratégie d'accès conditionnel est désactivée ou en « rapport seulement » |
| B4 | Chaque échange HTTPS tourne dans un fil attendu au plus le reste du budget ; la connexion est coupée à l'échéance | Relecture : les délais de `http.client` bornent chaque lecture, pas l'échange ; un serveur au compte-gouttes tenait un processus jusqu'à ce que gunicorn le tue, avant l'ouverture du disjoncteur |
| B5 | Toutes les adresses du nom sont essayées (quatre au plus) | Une VM sans route IPv6 aurait échoué si la première adresse était IPv6 |
| B6 | Un refus pendant l'activation réaffiche la **page d'activation** | Relecture d'accessibilité : la page de connexion, où le compte n'est pas encore activé, était une impasse |
| B8 | L'étape intermédiaire ouverte par le retour de Microsoft garde la trace de ce qui a été prouvé (compte, identifiant épinglé, empreinte du mot de passe inutilisable, but « connexion » ou « activation ») et elle est revérifiée à chaque page de la double authentification, codes de secours compris (d'abord `accounts/oidc_session.py` ; lors de la fusion avec le chantier « sécurité des comptes », généralisé à tous les modes de connexion : `accounts.authentication.pre_mfa_proof_holds`, appelé par `_pre_mfa_user`) ; `mfa_setup` exige le but « activation » pour un compte non local | Relecture de concurrence : une bascule faite par un administrateur pendant le retour n'était pas vue par `end_sessions` (session pas encore en base) ; l'ancien titulaire pouvait atteindre `mfa_setup` sans le lien e-mail |
| B9 | Relier de nouveau au même identifiant ne touche à rien ; « Repasser en local » de l'annuaire refuse un compte Microsoft (qui a sa propre page) ; message « administrateur » propre à Microsoft | Relecture de régressions |
| B7 | Quand la fonction est désactivée, `switch_auth_source(…, "oidc")` lève « Mode de connexion inconnu » | Fonction absente ; un test existant de l'annuaire l'attend (aucun test existant n'est réécrit) |
| B10 | L'**activation** demande `prompt=login` et `max_age=600` (même sans la dispense) et exige `auth_time` postérieur au départ de la tentative ; `auth_time` devient une revendication facultative **obligatoire** de l'inscription, comme `acct` | Relecture de la réunion des chantiers : `prompt=select_account` laissait Microsoft reprendre une session déjà ouverte ; le voleur d'une session Microsoft et de la boîte Microsoft 365 enregistrait son téléphone après une réinitialisation. La borne « après le départ » (et non « moins de 10 minutes ») prouve que `prompt=login` a été suivi : Entra ID ne s'engage pas sur `max_age` |
| B11 | Arrêt immédiat : un compte Microsoft n'a ni session ni étape intermédiaire tant que `RESCO_OIDC_ISSUER` est vide (`core.middleware.auth_source_disabled`) | Relecture : seules les nouvelles connexions étaient coupées ; une session ou une étape ouverte avant l'arrêt restait valable (jusqu'à 8 h), ce qui ne fermait pas l'accès d'un attaquant en cas de compromission du locataire |
