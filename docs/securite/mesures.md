# Mesures de sécurité : risques, mesures en place, limites

> **Statut : document de travail à valider par le RSSI et le DPO de la collectivité.** Il décrit ce qui est
> réellement mis en œuvre dans la version 0.3.0, y compris ce qui **ne l'est pas** (§5). Référentiel visé :
> OWASP ASVS niveau 2 (ENF-04). Aucune certification ni test d'intrusion n'a été réalisé à ce jour.
> **Connexion des agents par l'annuaire de la collectivité (LDAP / Active Directory)** : fonction facultative, écrite
> et testée, livrée inactive ; elle **n'existe pas** tant que `RESCO_LDAP_URI` est vide
> (cas par défaut). Les lignes qui la concernent sont marquées « Annuaire ». Les valeurs (délais, limites, durées de
> suspension) ne sont pas recopiées ici : elles sont dans [annuaire-ldap.md](../exploitation/annuaire-ldap.md), avec
> le nom de la constante du code qui les porte. Conception et justification :
> [05-connexion-annuaire.md](../cadrage/05-connexion-annuaire.md).
> Documents liés : [registre RGPD](registre-rgpd.md), [incident](../exploitation/incident.md),
> [supervision](../exploitation/supervision.md), [exigences](../cadrage/01-exigences.md).

## 1. Contexte et enjeux

| Élément | Description |
|---|---|
| Données | Noms et prénoms d'élèves (mineurs), instrument, classe, e-mail et téléphone des familles ; comptes d'agents (nom, e-mail, rôle) ; rendez-vous et historique. Pas de donnée sensible au sens de l'article 9 du RGPD, pas de paiement. |
| Exposition | Service accessible depuis Internet, pour les familles (sans compte) et pour les agents (avec double authentification). |
| Volume | Environ 2 000 réservations par an ; une vingtaine d'agents ; pics à l'ouverture des créneaux. |
| Principaux risques | Accès non autorisé aux données de mineurs ; compromission d'un compte d'agent ; réservations parasites (robots) ; fuite par sauvegarde, export ou journal ; indisponibilité ; perte de données ; maintenance abandonnée (un seul porteur, sans suppléant). |

## 2. Synthèse

| Domaine | État |
|---|---|
| Authentification des agents (mot de passe + double authentification obligatoire) | Fait |
| Annuaire : connexion des agents avec le mot de passe de leur session (facultative, inactive par défaut) ; aucun mot de passe envoyé à l'annuaire sans code de double authentification valable | Fait et testé sur un banc OpenLDAP ; **recette sur l'annuaire de la DSI non faite** ; mise en service soumise aux décisions du §6 |
| Compte Microsoft (OIDC, Entra ID) : connexion des agents sans que l'application voie le mot de passe (facultative, inactive par défaut) ; code de double authentification de l'application toujours demandé par défaut | Fait et testé contre un faux fournisseur local ; **recette avec la DSI non faite** ; mise en service soumise aux décisions du §6 (11 et 12) |
| Contrôle d'accès côté serveur, par rôle, périmètre et habilitation « coordonnées » | Fait |
| Protection contre les attaques web courantes (CSRF, XSS par CSP, injection, redirections) | Fait |
| Limitation de débit, anti-robot invisible | Fait (voir limites §5) |
| Intégrité des réservations garantie par la base | Fait |
| Journalisation de sécurité, masquage des jetons (liens personnels, invitations, réinitialisations, activation d'un compte de l'annuaire) dans le journal d'accès nginx et le journal de l'application | Fait (limites §5) |
| Chiffrement en transit (HTTPS, SMTP, base locale) | Fait ; liaison nginx → gunicorn en clair sur la boucle locale |
| Sauvegardes vérifiées, restauration testable | Fait ; copie externe et chiffrement : **à la charge de la DSI** |
| Durcissement du serveur (utilisateur dédié, bac à sable systemd, code en lecture seule) | Fait |
| Chaîne d'approvisionnement (dépendances épinglées avec empreintes, audit) | Fait |
| **Chiffrement des données au repos** | **Non fait** par l'application (§5) |
| Secret de double authentification chiffré avec une clé hors de la base ; codes de secours ; déconnexion après inactivité ; « appareil reconnu » contre le verrouillage provoqué par un tiers | Fait (§3.1) ; la clé `RESCO_TOTP_KEY` se garde **à part** des sauvegardes |
| **Pare-feu applicatif (WAF), détection d'intrusion** | **Non fait** (§5) |
| Test d'intrusion, relecture humaine du code | **Non fait** (§5) |

## 3. Risques et mesures en place

Légende de l'état : **F** = fait ; **P** = partiel ; la colonne « Où » renvoie aux fichiers.

### 3.1 Authentification et sessions des agents (EF-10, ENF-04)

| Risque | Mesure | État | Où |
|---|---|---|---|
| Vol ou devinette de mot de passe | Mots de passe hachés **Argon2** ; au moins **12 caractères**, plusieurs types de caractères, refus des mots de passe courants, numériques ou proches de l'identité | F | `resco/settings.py`, `accounts/validators.py` |
| Usage d'un mot de passe volé | **Double authentification obligatoire** (TOTP, code à 6 chiffres, pas de 30 s, tolérance d'un pas) ; sans elle aucune page de l'espace agents n'est accessible | F | `accounts/totp.py`, `core/middleware.py` (`StaffAreaMiddleware`) |
| Rejeu d'un code intercepté | Un code déjà utilisé est refusé (événement `mfa_replay`) | F | `accounts/` |
| Force brute sur la connexion | **Verrouillage progressif** : tous les 5 échecs consécutifs, 1, 5, 15 puis 60 minutes ; limitation par adresse (40 essais / 10 min) et par compte (10 / 10 min) ; limitation nginx (10 envois / min / adresse). Annuaire : la page « Connexion avec l'annuaire » partage ces compteurs, et ses codes faux suivent le même verrouillage. Les codes de secours comptent exactement comme les codes TOTP (mêmes compteurs, mêmes limites) | F | `accounts/authentication.py`, `accounts/views.py`, `deploy/nginx/` |
| Force brute sur le code de double authentification | 60 essais / 10 min par adresse, 10 / 10 min par compte ; l'étape « mot de passe validé » expire en 5 minutes | F | `accounts/authentication.py` |
| Réinitialisation de mot de passe détournée | Lien signé, usage unique, valable 3 jours ; limitation (10 demandes / h / adresse, 3 / h / e-mail) | F | `accounts/views.py` |
| Fixation ou vol de session | Cookie `resco_session` **HttpOnly, Secure, SameSite=Lax** ; clé de session renouvelée à la connexion complète ; durée **8 h au plus après la connexion** (contrôlée par l'application, même avec de l'activité) et fin à la fermeture du navigateur ; session invalide tant que la double authentification n'est pas passée ; **déconnexion par POST** | F | `resco/settings.py`, `accounts/authentication.py`, `core/middleware.py` |
| Poste laissé ouvert | **Déconnexion après inactivité** de l'espace agents : 30 minutes par défaut, réglable par l'administrateur de 5 à 240 minutes (« Paramètres », section « Sécurité de l'espace agents ») ; message « session expirée par inactivité » sur la page de connexion ; événement `session_expired`. Les requêtes automatiques (HEAD, préchargement du navigateur, en-tête `X-Resco-Automatique`) ne prolongent pas la session ; le site public, les familles et le mode intégré ne sont pas concernés. Précision : à la minute près (l'heure d'activité n'est réécrite qu'une fois par minute) | F | `core/middleware.py` (`StaffIdleTimeoutMiddleware`) |
| Perte du téléphone / accès administrateur perdu | **10 codes de secours** à usage unique, générés à l'activation de la double authentification et affichés une seule fois, régénérables par l'agent après un code TOTP valable (les anciens cessent alors de fonctionner) ; utilisables à la place du code sur la page de connexion locale, après le retour de Microsoft (même page `mfa_recovery`, même étape intermédiaire revérifiée) et sur une page « Connexion avec l'annuaire et un code de secours » (où le code est vérifié **et consommé avant toute liaison** : un code = un seul essai de mot de passe d'annuaire). Seule l'empreinte HMAC-SHA256 est stockée (clé dérivée de `RESCO_TOTP_KEY`, liée au compte) ; consommation par une écriture conditionnelle unique (deux requêtes simultanées : une seule gagne) ; événement `recovery_code_used` et **e-mail d'information à l'agent** ; nombre restant visible par l'agent et sur la fiche du compte. Sinon : réinitialisation par un autre administrateur ou par commande sur le serveur (`resetmfa`), tracée, qui supprime aussi les codes de secours | F | `accounts/recovery.py`, `accounts/views_security.py`, `accounts/management/commands/` |
| Copie de la base ou d'une sauvegarde : fabrication des codes de double authentification de tous les agents | **Secret TOTP chiffré** en base avec la clé du serveur `RESCO_TOTP_KEY` (dans `/etc/resco/resco.env`, jamais dans la base), bibliothèque standard seulement : flux HMAC-SHA256 en mode compteur, nonce aléatoire de 128 bits, étiquette d'intégrité HMAC-SHA256 vérifiée avant le déchiffrement (« chiffrer puis authentifier »), sous-clés séparées. Une valeur illisible (clé perdue, altérée) n'accepte aucun code et garde l'activation d'un nouveau téléphone fermée (échec fermé). Les secrets existants ont été chiffrés par la migration 0004 sans réactivation des téléphones. Rotation : `totp_key --rechiffrer`. **Choix de la bibliothèque standard plutôt que `cryptography`** : besoin minuscule (une vingtaine de secrets de 32 caractères), HMAC-SHA256 déjà utilisé partout dans le projet, construction relue ; une dépendance compilée, souvent mise à jour, irait contre la politique de dépendances (ENF-01, ENF-08) pour un gain nul ici | F | `core/totp_key.py`, `core/migrations/0004_securite_comptes.py` |
| Verrouillage du compte provoqué par un tiers (n'importe qui connaissant l'adresse) | **« Appareil reconnu »** (OWASP, *device cookies*) : après une connexion complète, le navigateur reçoit un cookie signé `resco_appareil` (90 jours, HttpOnly, SameSite=Strict, limité à `/gestion/`, sans aucun secret de l'agent). Avec ce cookie, pour CE compte, ni le verrouillage du compte ni la limite par adresse e-mail ne s'appliquent ; chaque essai de l'appareil, réussi ou non, est compté **d'avance** par un incrément atomique en base (au plus 10 par quart d'heure et 30 par jour : des requêtes simultanées ne dépassent pas ces plafonds), après quoi l'appareil redevient un inconnu. Sans ce cookie (cas de tout attaquant), les règles sont inchangées. Le cookie meurt si le mot de passe, la double authentification, le mode de connexion ou l'adresse changent, ou si le compte est désactivé. Le budget de l'annuaire (`ldap_failures`) et le compteur par adresse IP s'appliquent à tous. Événements `trusted_device_bypass` et `device_locked`. Compte Microsoft : mêmes règles au retour de Microsoft et sur les pages du code ; le cookie (SameSite=Strict) n'étant en général pas envoyé au retour de Microsoft, un compte Microsoft verrouillé y est refusé même depuis son appareil reconnu (un tiers ne peut de toute façon pas le verrouiller : limite n° 19). Écarté : un verrouillage par réseau d'origine (un attaquant réparti sur plusieurs réseaux aurait plus d'essais ; IPv6, CGNAT et réseau partagé de la collectivité le rendent imprévisible) | F | `accounts/devices.py`, `accounts/middleware.py`, `accounts/views.py` |
| Bascule d'un compte par l'administrateur pendant qu'une connexion est en cours (course : la session de l'étape intermédiaire n'est écrite en base qu'à la fin de la requête, `end_sessions` ne la voit pas) | L'étape intermédiaire garde la trace de ce que la première étape a prouvé (compte, mode de connexion, identifiant épinglé, empreinte du mot de passe, but « connexion » ou « activation ») ; elle est **revérifiée à chaque page** de la double authentification, codes de secours compris, pour les comptes locaux, de l'annuaire et Microsoft. Un compte de l'annuaire ou Microsoft n'enregistre un téléphone (`mfa_setup`) qu'au bout du lien d'activation | F | `accounts/authentication.py` (`pre_mfa_proof_holds`), `accounts/views.py` (`_pre_mfa_user`) |
| Compte d'un ancien agent resté actif | Désactivation (rien n'est supprimé), revue trimestrielle recommandée | P (procédure) | [guide administrateur](../utilisateur/guide-administrateur.md) |
| Annuaire : un attaquant se sert de l'application pour deviner ou « pulvériser » des mots de passe de domaine, ou pour faire verrouiller des comptes dans l'annuaire | Page dédiée « Connexion avec l'annuaire » : adresse, mot de passe de session **et code** en un seul envoi. **Le code est vérifié d'abord : sans code valable (ou, à la première connexion, sans le lien d'activation reçu par e-mail), aucun mot de passe ne part vers l'annuaire.** Avant ce code, tout refus (compte inconnu, désactivé, verrouillé, local, pas encore activé, code faux ou déjà utilisé) donne le même message, avec une empreinte factice et sans aucun échange réseau. La page de connexion locale est inchangée | F | `accounts/views.py` (`ldap_login_view`, `ldap_activation`) |
| Annuaire : l'application fait verrouiller le compte d'un agent dans l'annuaire (donc aussi son poste, sa messagerie, son VPN) | **Budget d'échecs par compte**, distinct de celui des codes : au plus N mots de passe d'annuaire refusés, avec N ≤ seuil de l'annuaire − 2, puis l'accès par l'annuaire est **suspendu** au moins le temps de la fenêtre de l'annuaire + 5 minutes (`directory.lock_policy()`, seule définition de la règle, à partir du seuil et de la fenêtre fournis par la DSI). L'échec est compté **avant** l'envoi, sous un bail (`LDAP_LEASE_SECONDS`) : une seule liaison à la fois par compte (sauf l'exception ci-dessous), et un mot de passe parti sans réponse (délai, coupure, processus arrêté) reste compté ; au N-ième mot de passe, la **suspension elle-même est posée avant l'envoi**, si bien qu'un processus arrêté ou une base de données indisponible pendant l'échange ne peut pas la faire perdre. Déblocage par un administrateur, ou nouveau rattachement à la **même** entrée : **un seul** essai est rendu (un bail en cours n'est pas levé). Limites : l'aller-retour « Repasser en local » puis « Relier à l'annuaire » remet le compteur à zéro (geste d'administrateur, tracé au journal) ; si un administrateur clique « Débloquer » ou « Relier de nouveau » (même entrée) pendant l'échange du N-ième mot de passe (de chaque mot de passe si N = 1), la suspension posée d'avance est levée comme une vraie suspension, et une seconde liaison peut partir pendant la première (N + 1 mots de passe, autant qu'un déblocage normal). Valeurs : [annuaire-ldap.md, §6.1](../exploitation/annuaire-ldap.md#61-budget-de-mots-de-passe-dannuaire--n-et-durée-de-la-suspension) | F | `accounts/authentication.py` (`check_ldap_password`), `accounts/directory.py` |
| Annuaire : le mot de passe de domaine est conservé ou divulgué | Jamais enregistré (ni en clair, ni haché, ni en cache, ni en session, ni dans un journal) ; transmis en octets tels que saisis, dans un canal TLS vérifié (§3.8) ; masqué dans les rapports d'erreur (`sensitive_post_parameters`, `sensitive_variables`) ; journal interne de la bibliothèque `ldap3` interdit (s'il est activé, rien n'est envoyé) ; aucun message de l'annuaire, DN ni sous-code d'Active Directory n'est affiché | F | `accounts/directory.py`, `accounts/views.py` |
| Annuaire : un compte de l'annuaire retombe sur un mot de passe local (ancien code, restauration, modification directe de la base) | La **base de données** impose : pas de mot de passe local utilisable pour un compte de l'annuaire ; identifiant d'entrée présent si et seulement si le compte est relié à l'annuaire ; une entrée pour un seul compte ; **administrateur = compte local**. Changement de mot de passe, « mot de passe oublié » (même réponse et même journal que pour une adresse inconnue), invitation et réinitialisation refusent un compte de l'annuaire | F | `core/models.py` (contraintes), `accounts/views.py`, `accounts/services.py` |
| Annuaire : reprise d'un compte par une entrée recréée ou une adresse e-mail réattribuée | L'entrée est retrouvée à chaque connexion par son **identifiant immuable** (`objectGUID` ou `entryUUID`), épinglé par l'administrateur au rattachement, jamais par l'adresse e-mail ; le nom de l'entrée est montré à l'administrateur (contrôle visuel, jamais conservé) ; après la liaison, l'identifiant est relu (différent : refus). Le mode de connexion se choisit à la création du compte ; ensuite, il ne change que par deux pages d'administration dédiées (« Relier à l'annuaire », « Repasser en local »), jamais par la modification du compte | F | `accounts/directory.py`, `accounts/services.py` (`switch_auth_source`), `administration/` |
| Annuaire : un tiers enregistre son téléphone sur le compte d'un agent | La double authentification d'un compte de l'annuaire ne s'active que par le **lien signé reçu par e-mail** (même jeton qu'une invitation) **et** le mot de passe d'annuaire ; une réinitialisation de la double authentification renvoie ce lien ; les sessions, étape intermédiaire comprise, sont fermées à chaque changement de mode de connexion, de rattachement ou de double authentification | F | `accounts/views.py`, `accounts/services.py` |
| Annuaire : annuaire en panne, plus aucun administrateur ne peut se connecter | Refus fermé avec un message clair (après le code), jamais d'erreur 500 ; comptes locaux et site des familles inchangés ; délais bornés, résolution du nom du contrôleur comprise, et disjoncteur ([annuaire-ldap.md, §6.2](../exploitation/annuaire-ldap.md#62-délais-limites-et-disjoncteurs) ; limites : §5, point 28) ; **le rôle administrateur est réservé aux comptes locaux** (comptes de secours) ; `ldap_check` avertit s'il y a moins de deux administrateurs locaux opérationnels | F | `accounts/`, `core/models.py` |
| Compte Microsoft (OIDC) : jeton d'identité forgé, modifié ou rejoué | Flux « code d'autorisation » avec **PKCE (S256)**, `state` (256 bits, lié à la session, usage unique) et `nonce` ; le jeton n'est lu que dans la réponse **directe** du point de jeton (TLS vérifié) **et** sa **signature RS256** est vérifiée avec les clés publiées par Microsoft (vérification en bibliothèque standard : comparaison de l'encodage complet, clés de 2048 bits au moins, exposant 65537) ; `alg` imposé (ni `none`, ni `HS256`), en-têtes `jku`/`jwk`/`x5u`/`crit` refusés ; `iss`, `aud`, `azp`, `exp`, `nbf`, `iat` (10 min), `nonce`, `tid`, `ver` ; comptes invités et personnels refusés | F | `accounts/oidc.py` |
| Compte Microsoft : connexion forcée dans le navigateur d'un agent (« login CSRF »), fixation de session | Départ en POST avec jeton CSRF ; retour accepté seulement pour une tentative ouverte dans la **même** session (`state`, comparaison à temps constant), retirée à la première lecture ; session entièrement renouvelée au retour | F | `accounts/views_oidc.py` |
| Compte Microsoft : reprise d'un compte par une adresse réattribuée, un compte recréé ou un mauvais identifiant saisi | Compte retrouvé par `oid` + `tid` (immuables), **jamais par l'adresse** ; un **nouvel** identifiant épinglé réinitialise toujours la double authentification, et l'activation exige ensemble le lien reçu par e-mail, la connexion avec **le** compte Microsoft épinglé et l'enregistrement du téléphone : une faute de saisie ne donne accès à personne | F | `accounts/services.py`, `accounts/views_oidc.py` |
| Compte Microsoft : le second facteur de l'application est contourné | Code TOTP **toujours demandé par défaut** après le retour de Microsoft (page `mfa_verify` commune), ou un code de secours (page `mfa_recovery` commune : mêmes compteurs, même verrouillage, par `accounts/devices.py`) ; dispense seulement si `RESCO_OIDC_TRUST_MFA` est réglée (décision du RSSI) **et** que le jeton signé prouve un MFA de cette connexion (`amr` = `mfa` ou `acrs` attendu, `auth_time` de moins de 10 min, `prompt=login`) ; `mfa_setup` n'est atteignable que par le lien d'activation ; la dispense ne lève jamais un verrouillage | F | `accounts/views_oidc.py`, `accounts/oidc.py` |
| Compte Microsoft : fournisseur injoignable, lent ou piégé | Refus fermé (message clair, jamais d'erreur 500, jamais de mot de passe local) ; HTTPS vérifié (magasin du système ou autorité de la DSI), points d'accès sur l'hôte de l'émetteur seulement, aucune redirection suivie, réponses de 1 Mo au plus, délais et budget de 10 s (résolution du nom comprise), disjoncteur de 30 s ; administrateurs toujours en compte local | F | `accounts/oidc.py` |
| Annuaire : départ d'un agent | Entrée désactivée, retirée du groupe d'admission ou supprimée : refus dès la connexion suivante. Pas de contrôle automatique : revue trimestrielle par `ldap_check --comptes` ; une session déjà ouverte dure jusqu'à 8 h, d'où la désactivation du compte dans l'application au départ | P (procédure) | [annuaire-ldap.md, §10.5](../exploitation/annuaire-ldap.md#105-revue-trimestrielle-des-départs---comptes) |

### 3.2 Contrôle d'accès (EF-11, EF-07)

| Risque | Mesure | État | Où |
|---|---|---|---|
| Un agent voit ou modifie ce qui n'est pas à lui | Toutes les vues passent par `core.permissions` (une seule source de vérité) : rôle, **périmètre** de professeurs, **gestion** séparée de la **consultation** ; requêtes toujours restreintes au périmètre ; accès refusé journalisé et limité en débit | F | `core/permissions.py`, `staff/`, `administration/decorators.py` |
| Fuite de coordonnées | L'habilitation « coordonnées » est **distincte** de celle de l'agenda (aucune / celles de ses rendez-vous / toutes) ; les coordonnées **ne sont pas placées dans le contexte du gabarit** si l'agent n'y a pas droit ; les rapports n'en contiennent jamais | F | `core/permissions.py`, `staff/display.py`, `reports/` |
| Accès par un contrôle côté navigateur seulement | Aucun droit n'est appliqué par JavaScript ou par masquage dans la page : tout est contrôlé par le serveur à chaque requête (testé par des tests de droits par rôle) | F | tests de chaque module |
| Les familles voient les données d'autres familles | Le parcours public n'expose jamais les réservations ni les coordonnées d'autrui (seuls des créneaux libres) | F | `public/` |
| Modification concurrente écrasée | Numéro de **version** sur chaque rendez-vous : une modification sur version périmée est refusée, rien n'est écrasé ; **historique** de chaque changement (qui, quand, quoi) | F | `core/services/booking.py` |

### 3.3 Attaques web courantes (ENF-04)

| Risque | Mesure | État | Où |
|---|---|---|---|
| CSRF | Jeton CSRF Django sur tout `POST` ; cookie `resco_csrf` HttpOnly, Secure, SameSite=Lax ; **aucune modification de données en `GET`** (ouvrir un lien personnel ne modifie rien ; déplacer/annuler demande une confirmation) ; version intégrée (sans cookie utilisable dans une `iframe`) : jeton signé et limité dans le temps | F | `resco/settings.py`, `public/protection.py` |
| XSS | Échappement automatique de Django, jamais `\|safe` sur une donnée saisie ; **CSP stricte** : `default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, `frame-ancestors 'none'` (ou liste blanche pour la version intégrable) ; aucun script ni style en ligne. **Exception assumée** : `style-src-attr 'unsafe-inline'` pour quelques attributs `style` calculés (couleur d'un professeur, position dans l'agenda) | F | `core/middleware.py` |
| Injection SQL | ORM de Django, requêtes paramétrées ; pas de SQL assemblé à partir de saisies | F | tout le code |
| Redirection ouverte | Paramètres `next` validés avec `url_has_allowed_host_and_scheme` | F | `accounts/`, `staff/` |
| Détournement de clic (clickjacking) | `X-Frame-Options: DENY` et `frame-ancestors 'none'`, sauf version intégrable limitée aux sites autorisés par l'administrateur | F | `core/middleware.py` |
| Usurpation de nom de domaine (en-tête Host) | `ALLOWED_HOSTS` ; origines CSRF de confiance limitées à l'adresse du site | F | `resco/settings.py` |
| Sniffing de type, fuite de référent, API sensibles | `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` (et non `no-referrer` : avec `no-referrer`, les navigateurs envoient `Origin: null` aux formulaires et le contrôle CSRF de Django les refuse tous), `Permissions-Policy` (caméra, micro, géolocalisation, paiement interdits), `Cross-Origin-Opener-Policy: same-origin` ; nginx : `server_tokens off`, `X-Permitted-Cross-Domain-Policies: none`, CSP « sandbox » sur les fichiers statiques | F | `resco/settings.py`, `deploy/nginx/` |
| Pages sensibles gardées en cache | `Cache-Control: no-store` sur tout l'espace agents | F | `core/middleware.py` |
| Messages d'erreur trop bavards | Pas d'information sensible dans les erreurs (pages 403/404/500 sobres, `DEBUG` désactivé hors développement, messages génériques sur les liens et codes invalides) | F | `core/views.py`, `resco/settings.py` |
| Téléversement de fichiers | Non applicable : l'application n'accepte aucun fichier | — | — |

### 3.4 Limitation de débit et anti-robot (EF-05)

| Où | Limite | Réaction |
|---|---|---|
| nginx, pages de l'application | 20 requêtes/s par adresse, rafale de 60 | 429 |
| nginx, connexion (POST) | 10 / min / adresse, rafale de 5 | 429 |
| nginx, réservation (POST) | 20 / min / adresse, rafale de 10 | 429 |
| Application, consultation publique | 300 consultations / 10 min / adresse (seuil large : une école ou une mairie partage souvent une seule adresse) | message, journal |
| Application, tentatives de réservation | 20 / heure / adresse | message, journal |
| Application, ouverture de lien personnel | 60 / 10 min / adresse ; liens invalides : 8 / 10 min / adresse ; modifications par lien : 20 / heure | message, journal |
| Application, défi anti-robot | 120 / 10 min / adresse (les adresses IPv6 sont regroupées par bloc /64, aussi dans nginx) | 429 |
| Application, agents | 120 écritures et 30 créations / 10 min / compte ; 10 annulations en masse / 10 min / compte (500 rendez-vous au plus chacune), au plus 1 000 rendez-vous annulés et 300 familles prévenues par heure et par compte ; 30 actions de messagerie / heure (administration) | message, journal |
| Annuaire : nginx, pages de connexion | la limite « connexion (POST) » ci-dessus s'applique aussi à `/gestion/connexion-annuaire` et à sa page d'activation (même préfixe, limite inchangée ; seul le masquage des jetons a reçu cette nouvelle adresse) | 429 |
| Annuaire : application, page « Connexion avec l'annuaire » | **mêmes compteurs** par adresse et par compte que la page locale (§3.1), partagés avec elle | 429, journal |
| Annuaire : application, page d'activation (lien reçu par e-mail) | le même compteur par adresse que les pages de connexion, plus un compteur de mots de passe essayés **par compte** (`LDAP_ACTIVATION_LIMIT`) ; liens invalides : compteur existant | 429, journal |
| Annuaire : mots de passe envoyés à l'annuaire | budget d'échecs par compte (§3.1) : au plus N refus, puis suspension de l'accès par l'annuaire | message, journal |
| Annuaire : événements d'alerte du journal (`ldap_*`) | plafonnés **par type d'événement**, tous comptes et toutes adresses confondus (`LDAP_ALERT_LIMIT`) : une panne ou une attaque ne remplit pas le journal | — |

Les adresses sont les **adresses réelles** des visiteurs (en-tête `X-Forwarded-For` reçu d'un proxy de confiance
seulement, `RESCO_TRUSTED_PROXIES`). **Anti-robot invisible** (preuve de travail au format ALTCHA, sans service
tiers) : le serveur propose un défi signé (valable 20 minutes, **usage unique**), le navigateur le résout en
arrière-plan ; **champ piège** invisible ; pas de quota par e-mail ni de délai minimal (décisions du 15/10/2026).
Valeurs des limites propres à l'annuaire : [annuaire-ldap.md, §6.3](../exploitation/annuaire-ldap.md#63-limites-de-débit-et-verrouillages-communs-avec-la-page-locale).

**Après une attaque** (EF-23, EF-24) : un gestionnaire ou l'administrateur retrouve les réservations parasites
(adresse, domaine, période de réservation…) et les **annule en masse** sans écrire aux adresses (choix par défaut
pour une fraude : l'application ne sert pas de relais de spam ; les e-mails encore en attente sont annulés).
L'administrateur peut ensuite **bloquer** les adresses ou le domaine pour les nouvelles réservations en ligne et les
déplacements par lien personnel. Le refus est **neutre** (même message que la limite par adresse : rien n'indique
qu'une adresse est bloquée) et tracé au journal (numéro de la règle, jamais l'adresse saisie).

| Risque propre à ces fonctions | Mesure |
|---|---|
| Un gestionnaire annule hors de son périmètre | Recherche, récapitulatif et confirmation limités aux professeurs **gérés** ; sélection du navigateur jamais crue : revérifiée sous verrou (périmètre, statut, critères) |
| Deviner une adresse par la recherche | Critères e-mail et domaine réservés aux agents habilités aux coordonnées ; affichage selon l'habilitation |
| Double clic, rechargement, envois simultanés | Clé d'opération unique (contrainte en base) : la même opération n'est jamais lancée deux fois |
| Interblocage avec un déplacement, une réservation ou un effacement à la demande | Même ordre de verrous partout (professeurs puis rendez-vous, par identifiant ; l'effacement à la demande suit désormais cet ordre), lots de 100 en transactions courtes |
| Compte d'agent détourné qui vide l'agenda | Réservé aux gestionnaires et administrateurs, double authentification, limite de débit, journal de sécurité, historique de chaque rendez-vous ; une annulation reste définitive (pas de restauration automatique) |
| Bloquer par erreur une messagerie grand public | Confirmation explicite demandée ; aucun domaine coché d'office depuis une annulation (un lot frauduleux réutilise souvent de vraies adresses) |
| Contourner la liste par l'écriture de l'adresse | Adresses normalisées avant enregistrement et comparaison : Unicode (NFKC, lettres pleine chasse), minuscules, domaine en ASCII (IDNA), guillemets et partie « +… » retirés pour la comparaison |
| Écrire « réservation frauduleuse » à une personne dont l'adresse a été usurpée | Si les familles sont prévenues malgré tout, l'e-mail ne cite pas ce motif |
| Opération coupée en cours (délai du serveur) | Chaque lot est validé séparément et l'avancement enregistré : la page de résultat montre ce qui a été annulé ; une nouvelle recherche retrouve le reste |

### 3.5 Lien personnel des familles (EF-06)

| Risque | Mesure | État |
|---|---|---|
| Lien deviné | Jeton de **256 bits** ; dans la table des liens, seuls un sel et l'**empreinte** SHA-256 sont stockés. Le jeton peut être recalculé avec la clé du serveur (`RESCO_LINK_KEY`), donc quiconque obtient la base **et** cette clé peut refabriquer les liens. Après envoi, le texte des e-mails (qui contenait le lien) est **effacé** de la file : le lien n'y reste pas. Limitation des liens invalides | F |
| Lien transmis à un tiers | Un lien = **un seul rendez-vous** ; **révocable** par un agent ; nouveau lien sur demande | F |
| Action déclenchée par un antivirus de messagerie qui ouvre les liens | Ouvrir ne modifie rien ; déplacer et annuler demandent un clic de confirmation (POST + CSRF) | F |
| Jeton dans les journaux ou les en-têtes | Masqué dans le journal d'accès nginx et dans les journaux d'erreurs de l'application ; `Referrer-Policy: same-origin` (rien n'est envoyé aux autres sites) ; le lien est ensuite remplacé par une session | F (limites §5) |
| Lien envoyé par e-mail non chiffré | Risque inhérent à l'e-mail : le lien ne donne accès qu'à un rendez-vous, jusqu'au délai limite | P (accepté) |

### 3.6 Intégrité et disponibilité (ENF-05, ENF-09)

| Risque | Mesure | État |
|---|---|---|
| Deux rendez-vous sur le même créneau | **Contrainte d'exclusion PostgreSQL** (par professeur et par plage horaire, hors rendez-vous annulés) : impossible même en cas de bug ; vérification des horaires, fermetures et horizon dans la même transaction | F |
| Perte de réservation en cas de panne de messagerie | File d'e-mails persistante (même transaction que l'action), réessais, clé unique anti-doublon ; neutralisation après restauration | F |
| Perte de données | Sauvegarde horaire vérifiée (48 horaires + 35 quotidiennes), copie externe par la DSI, exercice de restauration trimestriel ([procédure](../exploitation/sauvegarde-restauration.md)) | F / P |
| Indisponibilité | Redémarrage automatique des services, page de maintenance, contrôle de santé `/sante`, supervision proposée | F |
| Charge excessive | gunicorn 3 processus, limites nginx, limites de ressources systemd | F |

### 3.7 Journalisation et traçabilité (ENF-04)

- **Journal de sécurité** en base (consultable dans l'administration) : connexions réussies/échouées, double
  authentification, mots de passe, créations de comptes et d'invitations, verrouillages, accès refusés, limitations
  de débit, liens invalides, réservations par le public, déplacements et annulations par les familles, échecs
  d'e-mail, téléchargements d'export, purge, annulations en masse, ajouts et retraits de la liste de blocage,
  réservations et déplacements refusés par la liste de blocage, codes de secours (générés, affichés, utilisés),
  fins de session automatiques, passages et suspensions d'un appareil reconnu, rotation de la clé TOTP. Les codes
  de secours eux-mêmes ne sont jamais journalisés. Chaque ligne : date, type, compte, adresse IP, détails. Durée de
  conservation réglable (12 mois par défaut), purgée automatiquement. Les lignes répétitives sont plafonnées (3 par
  adresse, par type et par 10 minutes) pour qu'une attaque n'inonde pas le journal.
- **Annuaire** : chaque refus sur les deux pages de l'annuaire est un `login_failed` avec un motif (`reason`), la
  source `ldap`, l'empreinte de l'adresse saisie (jamais l'adresse) et, s'il y a lieu, une cause technique prise
  dans une **liste fermée** (`detail`). Événements propres : `ldap_unavailable` (cause), `ldap_service_rejected`
  (étape), `ldap_config_error` (problème, ou nom de la classe d'une erreur imprévue), `ldap_identity_mismatch`,
  `admin_auth_source_changed` et `admin_ldap_relinked` (bascule et nouveau rattachement, avec le seul début de
  l'identifiant d'entrée), `ldap_check_bind` (essai d'un vrai mot de passe par la commande de diagnostic) ;
  `account_locked` porte la source `ldap` quand c'est le budget de l'annuaire qui suspend l'accès. Les événements
  d'alerte `ldap_*` sont plafonnés par type, tous comptes confondus (§3.4). **Ne sont jamais journalisés** : mot de
  passe, DN, adresse de l'annuaire, texte d'une exception, identifiant d'entrée complet, nom affiché de l'entrée,
  sous-code brut d'Active Directory. L'horodatage et l'adresse du client permettent à la DSI, sur demande, de
  rapprocher ses propres événements (Windows 4625 et 4740), car l'annuaire ne voit que l'adresse de la VM. Liste
  complète : [annuaire-ldap.md, §14](../exploitation/annuaire-ldap.md#14-journal).
- **Annuaire, supervision** : `/sante` ajoute le nombre d'incidents d'annuaire récents (`checks.ldap_incidents_15min`)
  **sans changer son état** (une panne de l'annuaire n'est pas une panne du site) ; un contrôle quotidien facultatif
  (`resco-ldap-check.timer`) signale une panne, une erreur de configuration ou un certificat proche de l'expiration
  ([supervision.md, §2.1 et §4.1](../exploitation/supervision.md#21-connexion-par-lannuaire--checksldap_incidents_15min)).
- **Historique des rendez-vous** : qui a fait quoi et quand (agent, famille par lien, système).
- **Journal systemd** (application, tâches planifiées) et **journal d'accès nginx**, sans corps de requête, sans
  `Referer`, **jetons masqués**.
- Voir [supervision.md](../exploitation/supervision.md) pour l'exploitation de ces journaux.

### 3.8 Chiffrement en transit

| Liaison | Mesure |
|---|---|
| Visiteur → site | HTTPS (TLS 1.2 et 1.3, suites à confidentialité persistante), HSTS un an (réduit pendant la recette), redirection HTTP → HTTPS ; cookies « Secure » |
| Application → relais d'envoi | STARTTLS (port 587) ou TLS (port 465), identifiants dans le fichier de configuration |
| Application → PostgreSQL | Socket Unix locale : aucun réseau, aucun mot de passe (authentification par identité du processus) |
| nginx → gunicorn | HTTP en clair sur `127.0.0.1` (même machine) |
| Compte Microsoft : application → `login.microsoftonline.com` (facultatif) | HTTPS (TLS 1.2 au moins), certificat et nom vérifiés par le magasin d'autorités du système (ou `RESCO_OIDC_CA_FILE`) ; à travers un proxy sortant éventuel, tunnel `CONNECT` et TLS **de bout en bout** avec Microsoft ; aucune variable ne désactive la vérification |
| Annuaire : application → contrôleur de l'annuaire (facultatif) | LDAPS (port 636), ou StartTLS **imposé** avant toute liaison (port 389) ; certificat vérifié par la **seule** autorité fournie par la DSI (`RESCO_LDAP_CA_FILE`, jamais le magasin du système), avec le nom du contrôleur envoyé (SNI) ; le nom doit figurer dans le **SAN** du certificat, contrôle fait par l'application elle-même (un certificat sans SAN est refusé) ; IPv4, un seul contrôleur désigné par son nom ; références jamais suivies ; liaison simple uniquement, dans ce canal vérifié. **Aucune variable ne permet** le texte clair, l'absence de vérification du certificat ou du nom. Pas de connexion gardée ouverte |
| Sauvegardes → copie externe | À la charge de la DSI (transfert chiffré exigé : [sauvegarde](../exploitation/sauvegarde-restauration.md)) |

### 3.9 Serveur, déploiement et chaîne d'approvisionnement (ENF-08)

| Risque | Mesure | État |
|---|---|---|
| Compromission de l'application → système | Utilisateur système `resco` **sans shell** ; services systemd avec **bac à sable** (`NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `PrivateDevices`, filtrage des appels système, aucune capacité, familles de sockets restreintes, limites mémoire) : indice d'exposition systemd ≈ 1,3 sur 10 ; **aucun chemin persistant accessible en écriture** pour l'application web (seul un `/tmp` privé et temporaire) | F |
| Altération du code par l'application | Code installé en **lecture seule**, propriétaire `root` | F |
| Secrets | Fichier de configuration `0640 root:resco` ; clé secrète aléatoire de 64 octets générée à l'installation ; pas de secret dans le dépôt. Annuaire : le mot de passe du compte de service est dans ce même fichier, jamais en base ; le fichier de l'autorité de la DSI est à côté (`0640 root:resco`) | F |
| Base accessible depuis le réseau | PostgreSQL n'écoute que localement ; accès par socket et identité ; connexion à la base interdite à tout autre rôle | F |
| Bibliothèque piégée ou altérée | Les bibliothèques d'exécution de `requirements.in`, toutes versions **épinglées avec empreintes** (`--require-hashes`) ; installation depuis l'archive, sans Internet ; roues binaires uniquement (rien n'est compilé sur le serveur) ; empreintes de l'archive vérifiées. Annuaire : `ldap3` (et sa dépendance `pyasn1`) n'est utilisée que par **un seul fichier**, `accounts/directory.py`, et n'est même pas chargée quand la fonction est désactivée (vérifié par une analyse statique du code et un test en sous-processus) | F |
| Archive livrée remplacée ou modifiée (authenticité) | `SHA256SUMS` **signé par l'auteur** (`ssh-keygen -Y sign`, clé Ed25519) ; vérification par la DSI **avant décompression**, avec `ssh-keygen` du système ou le vérificateur de la version déjà installée (`verify_release.sh`), contre la clé publique de l'auteur confirmée par un second canal et installée dans `/etc/resco/signataires-autorises` ; contrôle complémentaire par `install.sh` et `upgrade.sh` (erreurs de manipulation) ([signature](../exploitation/signature.md)) | F (activation par la DSI : limite 30) |
| Faille connue dans une bibliothèque | `pip-audit` à chaque modification et chaque semaine, Dependabot, délais de mise à jour proposés ([mise à jour](../exploitation/mise-a-jour.md)). Annuaire : `ldap3` est peu entretenue (§5) | F |
| Annuaire : compromission de l'application → annuaire interne de la collectivité | Flux **sortant** vers un seul contrôleur, sur le seul port LDAPS (ou 389 avec StartTLS) ; compte de service **en lecture seule** (aucune écriture dans l'annuaire, ni mot de passe, ni déverrouillage) ; bac à sable systemd inchangé ; résolution du nom du contrôleur bornée par l'application (en quelques secondes, refus sans aucun envoi), contrôleur inscrit dans `/etc/hosts` (recommandé). La vraie limite du compte de service est le **pare-feu de la DSI** et l'interdiction d'ouverture de session : dans Active Directory, tout compte authentifié lit presque tout l'annuaire (§5, §6) | P (dépend de la DSI) |
| Annuaire : configuration fautive ou fonction inutilisée | Une valeur fautive **ferme** la fonction (refus sans réseau) et produit un avertissement (`resco.W101`, `ldap_check`), jamais une erreur de démarrage ; aucun moyen de configurer le texte clair ou de désactiver la double authentification. Sans `RESCO_LDAP_URI` : pages de connexion par l'annuaire absentes (404), aucun lien ni texte sur les pages de connexion, aucun choix de mode à la création d'un compte, rien dans `/sante`. Seules restent les deux pages d'administration « Relier à l'annuaire » (explication sans formulaire, aucun lien n'y mène) et « Repasser en local », proposée sur la fiche d'un compte encore relié, qui garde aussi l'affichage de son mode de connexion : c'est la sortie de secours après la désactivation de la fonction | F |
| Mise à jour qui casse le service | Sauvegarde préalable, installation à côté, bascule atomique, contrôle de santé, retour automatique | F |

### 3.10 Protection des données personnelles (ENF-06, EF-08, EF-20, EF-22)

| Exigence | Mesure | État |
|---|---|---|
| Minimisation | Obligatoires : nom, prénom de l'élève, e-mail, instrument. Facultatifs : classe, téléphone. Pas de compte famille | F |
| Information | Mentions accessibles depuis le formulaire ; texte modifiable par l'administrateur ; responsable de traitement et contact affichés | F |
| Conservation limitée | Anonymisation/purge **automatique** chaque nuit à l'échéance réglée (12 mois par défaut, à valider avec le DPO) ; journaux purgés ; statistiques anonymes conservées | F |
| Droits des personnes | Rectification : modification du rendez-vous ; accès : consultation par lien ; export complet (CSV/JSON). **Effacement avant l'échéance : pas de fonction dédiée** | P |
| Traces de l'accès aux données | Historique des modifications ; téléchargements d'export tracés. **Les simples consultations ne sont pas journalisées** | P |
| Registre, AIPD, violations | Modèle de fiche : [registre-rgpd.md](registre-rgpd.md) ; procédure : [incident.md §6](../exploitation/incident.md) ; analyse AIPD à décider avec le DPO | P |
| Sous-traitance | Si le porteur accède à la production : clause de l'article 28 (convention, [architecture §5](../cadrage/03-architecture.md)) | À faire |

### 3.11 Accessibilité (ENF-07)

Conformité RGAA 4.1 visée : gabarits avec libellés associés, erreurs liées aux champs et résumé d'erreurs, titres
hiérarchisés, navigation au clavier, focus visible, contrastes contrôlés, tableaux légendés, cibles tactiles de
44 px, lecture à 320 px, aucune information par la seule couleur ; page « Déclaration d'accessibilité » **publiée mais à compléter** : l'état de conformité est « non évalué » tant que l'audit RGAA n'a pas eu lieu.
Les contrôles automatiques (outil `axe` de `requirements-dev.txt`) ne détectent qu'une partie des défauts : un
**audit manuel** par un tiers reste à planifier avant d'afficher un taux de conformité.

## 4. Matrice exigences ↔ mesures

| Exigence | Mesures principales | État |
|---|---|---|
| ENF-01 Indépendance | Composants tiers libres (les bibliothèques d'exécution de `requirements.in`, voir `THIRD-PARTY-NOTICES.md`), formats d'export ouverts (CSV/JSON), SQL standard sauf la contrainte d'exclusion | F |
| ENF-02 Propriété et droits d'usage | Licence d'utilisation gratuite (`LICENSE`, code propriété de l'auteur) ; archive source complète livrée à chaque version ; convention à faire relire par le juridique puis signer avant la production (`docs/juridique/`) | À faire (signature) |
| ENF-03 Reprise par un tiers | [Guide de reprise](../reprise-developpeur.md), tests, journal des versions, code commenté | F |
| ENF-04 Sécurité | §3.1 à §3.9 ; ASVS 2 visé, non audité | P |
| ENF-05 Intégrité des réservations | Contrainte d'exclusion PostgreSQL (§3.6) | F |
| ENF-06 RGPD | §3.10 ; registre à valider par le DPO ; AIPD à décider | P |
| ENF-07 Accessibilité | §3.11 ; audit manuel à faire | P |
| ENF-08 Exploitation | Scripts d'installation, mise à jour, sauvegarde, restauration, supervision ; recette sur machine séparée recommandée | F |
| ENF-09 Performance | Dimensionnement prévu pour ~100 utilisateurs simultanés ; **pas de test de charge réalisé** | P |

## 5. Ce qui N'EST PAS fait (limites connues, à accepter ou à traiter)

| # | Limite | Conséquence | Piste |
|---|---|---|---|
| 1 | **Pas de chiffrement des données au repos par l'application** (base, sauvegardes, exports). | Quiconque obtient le disque, un instantané de machine virtuelle ou une sauvegarde lit les données de mineurs. | Chiffrement du disque de la machine virtuelle et du stockage des sauvegardes **par la DSI** (à exiger) ; chiffrement des sauvegardes (`gpg`, `age`) à l'externalisation. |
| 2 | **Secret de double authentification : chiffré, mais la clé est sur le même serveur** (`RESCO_TOTP_KEY` dans `/etc/resco/resco.env`). Une copie de la base ou d'une sauvegarde ne suffit plus ; une compromission du serveur lui-même (lecture de la base ET du fichier de configuration) livre toujours les secrets. **Perdre la clé** oblige chaque agent à réactiver son téléphone (réinitialisation par un administrateur ; commande `totp_key` pour lister les comptes touchés). | Seconde ligne de défense, pas une protection contre la prise du serveur. | Garder la clé au coffre de la DSI, à part des sauvegardes ([sauvegarde-restauration.md](../exploitation/sauvegarde-restauration.md)) ; rotation après toute fuite du fichier ([configuration.md](../exploitation/configuration.md)) ; à terme, un module matériel (HSM) ou un coffre de secrets si la DSI en propose un. |
| 3 | **Aucun pare-feu applicatif (WAF)**, aucune détection d'intrusion, pas de blocage automatique d'adresses (type fail2ban). | La protection repose sur le code, la CSP, les limites de débit et le durcissement. Un scanneur massif n'est pas arrêté avant d'atteindre l'application. | WAF du frontal de la DSI (ou ModSecurity) ; fail2ban sur le journal nginx. |
| 4 | **Aucun test d'intrusion ni relecture humaine du code** (code produit avec l'IA). Le scan automatisé OWASP ZAP prévu dans l'architecture **n'est pas encore dans l'intégration continue**. | Des failles peuvent subsister malgré les tests automatiques. | Revue du RSSI ; test d'intrusion dès qu'un budget existe ; ajouter ZAP à `ci.yml`. |
| 5 | **Pas de limite de sessions simultanées** (la déconnexion après inactivité et les codes de secours sont faits, §3.1). Les codes de secours sont un secret durable, sur papier : leur vol (avec le mot de passe, ou l'accès au compte Microsoft de l'agent) vaut le téléphone, une fois par code. Une session ouverte avant la mise à jour 0.4 n'est pas soumise au délai d'inactivité (elle reste bornée à 8 h par sa date d'expiration en base). | Un agent peut être connecté sur plusieurs postes à la fois. | E-mail d'information à chaque code de secours utilisé ; conseil de rangement dans les guides ; limite de sessions si le besoin apparaît. |
| 6 | **Jetons des liens dans le journal d'erreurs de nginx** : les jetons (lien personnel, invitation, réinitialisation, activation d'un compte de l'annuaire) sont masqués dans le journal d'accès nginx (`deploy/nginx/resco-http.inc`) et dans le journal de l'application (`core/logging.py`), mais le journal d'**erreurs** de nginx peut citer la requête complète, jeton compris : quand gunicorn ne répond pas, ou quand la limite de débit refuse une requête (429), ce qui touche en particulier la page d'activation d'un compte de l'annuaire (zone de limitation des pages de connexion). | Un lecteur de ce journal pourrait utiliser un lien encore valable (pour le lien d'activation : seulement avec le mot de passe de domaine de l'agent). | Accepté : journal lisible par `root` et le groupe `adm` seulement, à garder ainsi. Toute nouvelle adresse à jeton doit être ajoutée aux deux listes de masquage (un test le vérifie). |
| 7 | **Les consultations de données personnelles ne sont pas journalisées** (seulement les modifications et les actions sensibles). | Impossible de savoir a posteriori quel agent a **lu** quel rendez-vous. | Journaliser l'ouverture du détail avec coordonnées. |
| 8 | **Effacement individuel** : fait par commande (`erase_personal_data`, sur le serveur), pas par l'interface. | Une demande d'effacement passe par l'exploitant ; les sauvegardes déjà faites gardent les données jusqu'à leur expiration (35 jours au plus). | Ajouter une action dans l'interface si les demandes sont fréquentes. |
| 9 | **Clé des liens personnels** (`RESCO_LINK_KEY`) : la changer rend inutilisables TOUS les liens déjà envoyés. | Une rotation de cette clé est coûteuse ; la clé secrète générale (`SECRET_KEY`) peut, elle, tourner sans casser les liens (clé dédiée). | À sauvegarder avec la configuration ; réémettre les liens si rotation. |
| 10 | **Pas de vérification des mots de passe contre des fuites publiques** (seulement une liste de mots de passe courants). | Un mot de passe déjà fuité mais « complexe » est accepté (atténué par la double authentification). | Contrôle contre une base de mots de passe compromis, hors ligne. |
| 11 | **E-mails non chiffrés de bout en bout** : le lien personnel voyage dans l'e-mail de confirmation. | Une boîte de messagerie compromise donne accès au rendez-vous concerné. | Accepté (usage grand public) ; délai limite de modification. |
| 12 | **Pas d'archivage continu de la base** (WAL / restauration à la minute). | Perte maximale d'une heure en cas de sinistre. | Archivage PostgreSQL par la DSI si nécessaire. |
| 13 | **`style-src-attr 'unsafe-inline'`** : les attributs `style` sont autorisés par la CSP. | Un attaquant pouvant injecter du HTML pourrait altérer l'apparence (pas exécuter de script). | Accepté : l'échappement systématique rend l'injection improbable. |
| 14 | **Pas de HSTS étendu aux sous-domaines ni de préchargement.** | Choix délibéré (le site est sur un sous-domaine de la collectivité). | À revoir avec la DSI. |
| 15 | **Test de charge fait en bac à sable seulement** (voir [performance](../exploitation/performance.md)) : 100 utilisateurs simultanés, 0 erreur, 0 double réservation. | Pas mesuré sur Debian 13, sur la VM réelle, ni avec nginx et le vrai relais de messagerie. | Rejouer `loadtest/run.py` sur la recette de la DSI. |
| 16 | **Une seule personne, non développeuse, sans suppléant, porte l'application.** | Risque de maintenance (ENF-03). | Convention (droit de faire maintenir par un tiers), documentation de reprise, mises à jour automatisées. |
| 17 | **Recette éventuellement sur la même machine que la production.** | Séparation incomplète des environnements. | Machine de recette distincte. |
| 18 | Adresses IP dans les journaux nginx et systemd : **données personnelles**. | À inscrire au registre ; durée à valider. | Voir [registre](registre-rgpd.md). |
| 19 | **Verrouillage de compte exploitable pour gêner un agent, réduit à ses nouveaux appareils** : 5 mots de passe faux (compte local) ou 5 codes faux (page « Connexion avec l'annuaire »), envoyés par n'importe qui connaissant l'adresse, verrouillent le compte 1 minute (puis 5, 15, 60 minutes en cas de répétition) **pour les appareils inconnus seulement** : l'agent se connecte normalement depuis un navigateur où il s'est déjà connecté (« appareil reconnu », §3.1). Restent gênés : un premier poste, un navigateur dont les cookies ont été effacés ou une navigation privée. Un voleur du poste de l'agent (cookie compris), ou le collègue suivant sur un **poste partagé** (le cookie survit à la déconnexion), obtient au plus 10 essais par quart d'heure et 30 par jour sur cet appareil, moins qu'un inconnu face au verrouillage progressif, avant de retomber sous le verrouillage commun ; le code TOTP reste exigé. Sur un poste partagé, se connecter en navigation privée (guides). Annuaire : ce verrou reste **dans l'application** et n'atteint jamais l'annuaire, puisqu'aucun mot de passe n'y part sans code valable ; seul un détenteur du téléphone de l'agent peut, en plus, faire suspendre l'accès par l'annuaire (N mots de passe refusés, §3.1). Compte Microsoft : non concerné, aucun code ne peut être essayé sans passer d'abord par la connexion Microsoft de l'agent. | Déni de service ciblé sur la connexion d'un agent, y compris l'administrateur (un lien de réinitialisation ou l'administrateur lève le verrou ; un compte de l'annuaire n'a pas de lien de réinitialisation : un administrateur, ou l'attente). Le poste, la messagerie et le VPN de l'agent ne sont pas touchés. | Comportement voulu contre la force brute ; à atténuer par un filtrage d'adresses côté DSI (accès agents depuis le réseau interne ou un VPN). Un filtrage par réseau propre à l'annuaire a été écarté : les professeurs se connectent aussi de chez eux, et le second facteur vérifié avant tout envoi joue ce rôle. |
| 20 | **Le quota de rendez-vous par e-mail (désactivé par défaut) est un oracle d'existence d'adresse** : s'il est activé, le refus ou l'acceptation révèle qu'une adresse a des rendez-vous à venir. | Fuite d'un bit d'information sur une adresse déjà connue de l'attaquant. | Ne pas l'activer ; la limitation de débit et l'anti-robot sont les protections retenues. |
| 21 | **L'anti-robot est un ralentisseur, pas une barrière** (preuve de travail de l'ordre de la seconde). | Un attaquant déterminé peut remplir des créneaux avec de fausses réservations, en changeant d'adresse et de domaine à chaque fois. | Surveillance ; **annulation en masse** et **liste de blocage** (EF-23, EF-24, §3.4) pour nettoyer puis freiner ; confirmation par e-mail à construire si le problème se répète. |
| 22 | **Liste de blocage contournable** : elle porte sur l'adresse saisie (variantes « + » et sous-domaines compris), pas sur la personne. Pas de normalisation propre à chaque messagerie (points de Gmail, alias). | Un attaquant qui change de domaine n'est pas arrêté ; bloquer une messagerie grand public gênerait de vraies familles. | Ralentisseur seulement, avec la limitation de débit et l'anti-robot ; confirmation par e-mail si besoin. **Annulation en masse limitée à 500 rendez-vous par opération** (affiner les critères au-delà). |
| 23 | **Annuaire : l'application voit les mots de passe de domaine.** Après un code valable, le mot de passe de session saisi traverse la mémoire de l'application pour être transmis à l'annuaire ; ce mot de passe ouvre aussi le poste, la messagerie et le VPN de l'agent. | Une compromission de l'application (code produit avec l'IA, sans test d'intrusion : point 4) permettrait de capter les mots de passe de domaine saisis par les agents. | Décision du RSSI avant tout déploiement (§6) ; fonction désactivée par défaut ; ne rattacher que les agents qui en ont besoin ; interrupteurs d'arrêt ([annuaire-ldap.md, §12](../exploitation/annuaire-ldap.md#12-interrupteurs-darrêt)) ; ou bien la connexion par le compte Microsoft (OIDC, points 31 à 34), où l'application ne voit pas le mot de passe. |
| 24 | **Annuaire : ce que le second facteur vérifié avant la liaison ne couvre pas.** (a) Le détenteur du téléphone de l'agent, ou d'un code intercepté, peut faire vérifier des mots de passe d'annuaire : un code valable n'est consommé qu'après une liaison réussie, il sert donc à plusieurs essais pendant sa durée de validité. (b) À la première activation, le lien reçu par e-mail tient lieu de second facteur. (c) Le code ne résiste pas à l'hameçonnage en temps réel (faux site qui relaie mot de passe et code à la volée). | (a) Au plus N mots de passe essayés, puis l'accès par l'annuaire est suspendu. (b) Qui contrôle la boîte e-mail de l'agent peut essayer N mots de passe et, s'il connaît déjà le mot de passe de domaine, enregistrer son propre téléphone. (c) Pour un compte de l'annuaire, l'hameçonnage livre un mot de passe valable bien au-delà de l'application. | Budget d'échecs et journal (§3.1, §3.7) ; protéger les boîtes e-mail des agents ; WebAuthn en évolution, ou la connexion par le compte Microsoft (points 31 à 34). Consommer le code dès sa vérification (un seul essai de mot de passe par code) est une amélioration possible, à décider. |
| 25 | **Annuaire : compte de service et flux vers l'annuaire interne.** Dans Active Directory, tout compte authentifié lit presque tout l'annuaire ; le mot de passe du compte de service est lisible par le processus de l'application. | Une machine exposée à Internet, si elle est compromise, devient un point d'appui pour explorer l'annuaire de la collectivité. | Pare-feu de la DSI (seul le port LDAPS vers le contrôleur désigné), interdiction d'ouverture de session du compte de service, aucun droit sur les attributs sensibles ; **forme à privilégier : contrôleur en lecture seule ou relais LDAP en zone intermédiaire** (variante B, §6). |
| 26 | **Annuaire : pas de contrôle automatique des départs.** | Un agent dont l'entrée est désactivée est refusé à la connexion suivante, mais une session déjà ouverte reste valable jusqu'à 8 h. | Désactiver aussi le compte dans l'application au départ (ferme les sessions) ; revue trimestrielle `ldap_check --comptes`. |
| 27 | **Annuaire : comportements d'Active Directory non vérifiés à ce jour** (les essais ont été faits sur un banc OpenLDAP) : sous-codes de refus, signature LDAP et liaison de canal, stratégies de mots de passe affinées, comptes « Protected Users » ou à carte à puce, présence de l'adresse de la VM dans les événements 4625 et 4740, réaction d'un SIEM ou d'un SOC de la DSI à des échecs de liaison venant de la VM. | Surprises possibles à la mise en service ; au pire, un SIEM qui isole automatiquement la VM rend **tout le site** indisponible. | **Recette obligatoire** sur l'annuaire de la DSI avant l'ouverture aux agents ([annuaire-ldap.md, §9](../exploitation/annuaire-ldap.md#9-recette-avec-la-dsi-obligatoire-avant-louverture-aux-agents)) ; déclarer la VM à la supervision de la DSI. |
| 28 | **Annuaire : délais et disjoncteur imparfaits.** La bibliothèque ne borne ni la résolution des noms ni la boucle sur les adresses d'un nom : l'application résout donc elle-même le nom du contrôleur, en temps borné (fil abandonné au bout de quelques secondes, un seul à la fois par processus), avant chaque connexion ; la bibliothèque refait ensuite cette résolution sans borne, et un DNS qui tomberait dans les quelques millisecondes qui séparent les deux n'est pas couvert. Le disjoncteur est tenu en mémoire, un par processus, et remis à zéro à chaque redémarrage. | Un annuaire ou un DNS en panne peut ralentir, le temps de quelques tentatives (quelques secondes chacune), les processus qui servent aussi les familles ; un redémarrage permet quelques essais de plus contre un compte de service refusé. | Un seul contrôleur, en IPv4 ; budget de temps par tentative ; résolution bornée par l'application ; contrôleur inscrit dans `/etc/hosts` (supprime le cas résiduel) ; seul un détenteur du second facteur déclenche un échange ; recette « DNS coupé » ; compte de service exempté du verrouillage par la DSI. |
| 29 | **Annuaire : `ldap3` est peu entretenue** (dernière version stable en 2021, un seul mainteneur) ; sa dépendance `pyasn1` a connu plusieurs correctifs de sécurité. | Une faille pourrait tarder à être corrigée. | Versions épinglées avec empreintes, `pip-audit`, Dependabot ; bibliothèque confinée dans un seul fichier, donc remplaçable sans toucher au reste. |
| 30 | **Signature des archives facultative tant que la DSI n'a pas installé la clé publique de l'auteur** ; pas de serveur de révocation ; l'intégration continue produit des archives non signées. Le contrôle de `install.sh` et `upgrade.sh` s'exécute avec le code de l'archive contrôlée : il ne protège pas contre une archive piégée, seule la vérification avant décompression le fait. Une ancienne version authentique passe la vérification (pas de garantie de fraîcheur). | Sans fichier de confiance, ou si la vérification avant décompression est sautée, une archive remplacée avec un `SHA256SUMS` recalculé est installée. Une clé compromise reste acceptée jusqu'à ce que la DSI retire sa ligne. | Installer la clé publique dès la première livraison ([signature](../exploitation/signature.md), §4) ; retrait manuel de la clé en cas de compromission (§8) ; n'installer que des archives signées par l'auteur, jamais celles de l'intégration continue. |
| 31 | **Compte Microsoft : vérification de la signature écrite pour le projet** (bibliothèque standard, une quarantaine de lignes) plutôt qu'une bibliothèque reconnue, pour ne pas ajouter de dépendance. | Une erreur dans ce code affaiblirait la vérification ; le jeton n'est de toute façon accepté que s'il vient de l'échange direct avec Microsoft en TLS vérifié (OpenID Connect Core, §3.1.3.7). | Tests (vecteurs, falsifications, exposant 3) ; relecture humaine à prévoir (point 4) ; remplaçable par une bibliothèque en un seul fichier (`accounts/oidc.py`). |
| 32 | **Compte Microsoft : dépendance à Microsoft et à son locataire.** Une compromission du locataire Entra ID ou du secret client permet de se présenter comme n'importe quel agent relié ; la désactivation d'un compte dans Entra ID n'est pas propagée (une session ouverte dure 8 h au plus) ; pas de déconnexion fédérée. | Le TOTP de l'application, demandé par défaut, reste la barrière ; avec la dispense (`RESCO_OIDC_TRUST_MFA`), la sécurité repose entièrement sur Microsoft. | Dispense désactivée par défaut, décision du RSSI ; secret à 12 mois et rotation ([connexion-oidc.md, §8.1](../exploitation/connexion-oidc.md#81-rotation-du-secret-client-avant-son-expiration)) ; « Affectation requise » ; désactiver aussi le compte dans l'application au départ ; revue `oidc_check --comptes`. |
| 33 | **Compte Microsoft : poste partagé.** Microsoft peut garder ouverte la session de l'agent précédent. | Un agent pourrait passer la page de Microsoft avec le compte d'un collègue. | `prompt=select_account` (ou `login` avec la dispense) ; le code de l'application de l'agent reste demandé ; conseil affiché sur la page (se déconnecter de Microsoft avant de partir). |
| 34 | **Compte Microsoft : proxy sortant sans authentification** seulement. | Un proxy qui exige un mot de passe n'est pas pris en charge. | Exemption du flux vers `login.microsoftonline.com` par la DSI. |

## 6. Décisions à prendre par le RSSI, le DPO et la DSI

1. Exiger le chiffrement du disque et des sauvegardes (point 1) ; garder la clé `RESCO_TOTP_KEY` au coffre, à part des
   sauvegardes (point 2 ; le secret TOTP est chiffré depuis la version 0.4).
2. Valider les durées de conservation : données personnelles (12 mois), journaux (12 mois), sauvegardes (35 jours en
   local ; durée de la copie externe), journaux nginx (14 semaines).
3. Décider du WAF/fail2ban (point 3) et de la date du test d'intrusion (point 4).
4. Décider si une AIPD est nécessaire (données de mineurs, échelle limitée, pas de profilage) ; l'inscrire à
   l'homologation.
5. Inscrire à l'homologation le risque « porteur unique sans suppléant » (point 16).
6. Valider la procédure de notification d'une violation ([incident.md §6](../exploitation/incident.md)) et le circuit
   de décision (qui informe la CNIL, qui informe les familles).

**Connexion par l'annuaire** (facultative). Rien n'est déployé, même inactif, avant la porte G0 ; détail des portes
et des pièces à fournir : [annuaire-ldap.md, §3](../exploitation/annuaire-ldap.md#3-avant-de-commencer).

7. **RSSI, porte G0** : accepter ou refuser, par écrit, qu'une application exposée à Internet reçoive les mots de
   passe de domaine des agents après un code de double authentification valable (points 23 et 24). Alternative à
   lui proposer : la connexion par le compte Microsoft (OIDC, Entra ID), où l'application ne voit jamais le mot de
   passe (développée, inactive par défaut : points 11 et 12).
8. **DSI et RSSI, porte G0** : confirmer qu'un annuaire LDAP interrogeable existe (Active Directory local, pas
   seulement Entra ID / Microsoft 365) et choisir la variante de flux : A, LDAPS direct vers un contrôleur en
   lecture-écriture (refus probable pour une machine exposée) ; **B, contrôleur en lecture seule ou relais LDAP en
   zone intermédiaire (à privilégier)** ; C, OIDC à la place de LDAP (point 25).
9. **DSI, porte G1** : créer un compte de service en lecture seule (ouverture de session refusée, mot de passe de
   32 caractères parmi les lettres, chiffres, `-` et `_`, sans expiration, compte exempté du verrouillage ou à seuil
   d'au moins 5) ; n'ouvrir que le port LDAPS vers le contrôleur désigné ; fournir l'autorité de certification,
   l'unité d'organisation, le groupe d'admission, ainsi que le **seuil et la fenêtre de verrouillage** de l'annuaire
   (sans eux la fonction reste fermée) ; déclarer la VM à son SIEM ou SOC (point 27).
10. **RSSI et DPO, porte G2** (avant le premier agent rattaché pour de vrai) : recette sur l'annuaire de la DSI
    terminée sans point bloquant (point 27) ; flux inscrit au dossier d'homologation, au [registre](registre-rgpd.md)
    et, si le DPO le juge utile, à l'analyse d'impact ; au moins deux administrateurs locaux opérationnels, dont les
    mots de passe et secrets de double authentification sont gardés dans le coffre de la DSI ; exercice trimestriel
    du compte de secours planifié.

**Connexion par le compte Microsoft (OIDC, Entra ID)** (facultative) : [connexion-oidc.md, §3](../exploitation/connexion-oidc.md#3-avant-de-commencer).

11. **RSSI, DPO et porteur** : décider l'activation ; mettre à jour le registre (données reçues de Microsoft) ; décider,
    par écrit, si le code de double authentification de l'application peut être dispensé quand Microsoft prouve un
    MFA (`RESCO_OIDC_TRUST_MFA`, désactivée par défaut ; points 32 et 33).
12. **DSI** : inscrire l'application (locataire unique, adresse de retour exacte, secret à 12 mois et sa rotation,
    « Affectation requise » au groupe des agents, revendication `acct`), fournir les ID d'objet, ouvrir le flux
    HTTPS vers `login.microsoftonline.com` (ou le proxy) ; recette ([connexion-oidc.md, §9](../exploitation/connexion-oidc.md#9-recette-avec-la-dsi-avant-louverture-aux-agents)).
