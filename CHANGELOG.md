# Journal des versions

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le versionnement
[SemVer](https://semver.org/lang/fr/) : `MAJEUR.MINEUR.CORRECTIF`. Le numéro de version est dans le
fichier `VERSION` ; c'est lui qui nomme l'archive de livraison (`dist/resco-<version>.tar.gz`).

**Pour l'exploitant** : chaque version indique sous « Mise à jour » si elle contient des migrations de base
de données et si elles sont réversibles. Une migration **non réversible** empêche le retour automatique de
`deploy/upgrade.sh` et de `deploy/rollback.sh` (voir `docs/exploitation/mise-a-jour.md`).

**Pour le développeur** : à chaque modification visible, ajoutez une ligne sous « Non publié », dans la
rubrique adaptée (Ajouté, Modifié, Corrigé, Sécurité, Supprimé, Obsolète). Au moment de livrer, renommez
« Non publié » en numéro de version avec la date, mettez à jour `VERSION`, puis `scripts/build_release.sh`.

## [Non publié]

> **Une seule version, connexion par l'annuaire inactive.** La connexion par l'annuaire est livrée **désactivée** :
> tant que `RESCO_LDAP_URI` est vide, elle n'a aucune page de connexion, aucun texte et la bibliothèque `ldap3` n'est
> même pas chargée (vérifié par des tests). Elle ne s'active qu'après l'accord écrit de la DSI et du RSSI (porte G0
> de `docs/cadrage/05-connexion-annuaire.md`, guide `docs/exploitation/annuaire-ldap.md`). Les migrations s'appliquent
> dans l'ordre `0002` (annuaire), `0003` (annulation en masse et liste de blocage), `0004` (sécurité des comptes des
> agents), `0005` (connexion par le compte Microsoft, inactive tant que `RESCO_OIDC_ISSUER` est vide), `0006`
> (journal des consultations et reçus des demandes RGPD), `0007` (sessions simultanées des agents) puis `0008`
> (confirmation par e-mail des réservations, désactivée par défaut).

### Ajouté

- **Professeurs et comptes reliés** : « Ajouter un professeur » crée aussi son **compte** (rôle Professeur, relié à
  ce professeur, invitation par e-mail), dans une même transaction ; l'adresse e-mail est obligatoire. La liste des
  professeurs signale ceux **« Sans compte »** et leur fiche propose **« Créer son compte »** (formulaire « Nouveau
  compte » pré-rempli).
- **Un professeur peut être limité à son agenda** : la case « Tous les professeurs » vaut maintenant aussi pour les
  comptes Professeur. Décochée, le professeur ne voit que son agenda, ceux qu'il gère en plus et ceux de sa sélection
  (consultation seule). Les professeurs existants gardent la case cochée (aucun changement). Migration
  `0010_perimetre_des_professeurs` (texte d'aide seulement).
- **Listes (instruments, classes)** : la page explique qu'une liste déroulante remplace la saisie libre dès qu'une
  valeur active existe.
- **Mot de passe oublié : lien « je ne suis pas à l'origine de cette demande »** dans l'e-mail de réinitialisation.
  Il ouvre une page avec un bouton **« Annuler le lien »** : le lien de réinitialisation (et tout autre lien reçu par
  e-mail pour ce compte : invitation, activation) cesse aussitôt de fonctionner, au lieu de rester valable 3 jours.
  Le mot de passe actuel ne change pas. Ouvrir le lien n'annule rien (les logiciels de sécurité de la messagerie
  ouvrent les liens) : seul le bouton le fait. Migration `0009_revocation_liens_agents` (champ
  `StaffUser.links_revoked_at`, réversible) ; jetons calculés par `accounts/tokens.py` (identiques à ceux de Django
  tant qu'aucune annulation n'a eu lieu : les liens déjà envoyés restent valables). Journal :
  `password_reset_cancelled`.
- **File des e-mails** : bouton **« Renvoyer tous les e-mails en attente et en échec »** (après confirmation) ;
  **« Renvoyer »** et **« Annuler »** sur chaque message en attente ou en échec, dans la liste et dans le détail
  (« Renvoyer » sur un message en attente le fait partir tout de suite ; « Annuler » s'applique aussi à un échec). Un
  message dont l'envoi est dû ou en cours n'est pas remis à zéro (pas de double envoi). Journal :
  `admin_mail_requeued_all`.
- **Liste de blocage : import d'un fichier de domaines** (Administration → Liste de blocage) : un fichier `.txt` ou
  `.csv` (un domaine par ligne, 900 Ko et 50 000 lignes au plus) bloque d'un coup tous ses domaines, par exemple la
  liste publique des adresses e-mail temporaires (environ 10 000 domaines). Doublons, lignes invalides et
  messageries grand public écartés, avec leur décompte. Chaque import se retire d'un clic (tableau « Imports »). La
  page affiche 200 entrées au plus et propose une recherche. Journal : `admin_blocklist_imported`,
  `admin_blocklist_import_removed`.
- **Nom du logiciel : Rendevo** (anciennement « PRJ-RESCO », nom de projet). Le nouveau nom apparaît dans la page
  « À propos », la licence (identifiant `LicenseRef-Rendevo-Usage-Collectivite`), la convention, la documentation, les
  messages des scripts et l'en-tête de l'export complet. Les noms techniques ne changent pas (dossier `/opt/resco`,
  services `resco*`, variables `RESCO_*`, archive `resco-<version>.tar.gz`, identité de signature `prj-resco`) :
  un serveur déjà installé n'a rien à refaire. Les rubriques des versions passées gardent l'ancien nom.
- **Assistant d'installation** (`deploy/assistant.sh`) et procédure pas à pas pour non-développeurs
  (`docs/exploitation/installation-pas-a-pas.md`) : une seule commande installe tout sur un Debian 13 neuf. Questions
  à l'écran, ou fichier de réponses pour une installation sans question (`--modele`, `--reponses`) ; récapitulatif à
  confirmer avant toute modification. Il prépare le système (heure synchronisée, mises à jour de sécurité
  automatiques, pare-feu nftables limité à SSH depuis le réseau d'administration, 80 et 443), met en place le
  certificat de la DSI (contrôlé : nom, clé, expiration) ou Let's Encrypt, lance `deploy/install.sh`, renseigne le
  relais d'envoi, autorise la supervision sur `/sante`, crée le premier administrateur, puis vérifie
  automatiquement le résultat. Garde-fous : pare-feu refusé si l'opérateur est connecté hors du réseau
  d'administration, puis retiré sans confirmation d'une seconde connexion SSH dans les 3 minutes ; pare-feu existant
  de la DSI jamais remplacé ; fichier de réponses refusé s'il contient un mot de passe lisible par d'autres comptes ;
  mot de passe du relais écrit pour être relu à l'identique par systemd. Journal sans mot de passe dans
  `/root/resco-assistant-<date>.log`. Test : `scripts/tests/test_assistant.sh` (ajouté à la CI).
- **Données personnelles (RGPD) dans l'administration** (EF-25, limite n° 8 de `docs/securite/mesures.md`) : page
  « Données personnelles (RGPD) », réservée aux administrateurs ayant l'habilitation « toutes les coordonnées ».
  Recherche par référence de rendez-vous ou adresse e-mail exacte (en POST, limitée à 30 par heure), aperçu sans effet
  (rendez-vous passés et à venir, historique, liens personnels, e-mails en file, liste de blocage, annulations en
  masse), **effacement** après confirmation (numéro de dossier au format contraint, case cochée, choix pour les
  rendez-vous à venir : annulés sans e-mail ou avec un e-mail récapitulatif sans le nom de l'élève, retrait facultatif
  de la liste de blocage) et **double authentification de moins de 5 minutes** (code ressaisi, anti-rejeu). Exécution
  par le service de la commande `erase_personal_data` ; **reçu** imprimable sans nom ni coordonnée, gardé pour le DPO ;
  **extrait du droit d'accès** (page lisible ou JSON). La page rappelle que les sauvegardes ne sont pas effacées.
- **Journal des consultations** (EF-26, limite n° 7) : une ligne par affichage des coordonnées d'une famille (fiche,
  modification, liste des réservations, annulation en masse, blocage depuis une annulation, export complet, file des
  e-mails, pages RGPD) avec l'agent, la date, le type d'accès et les références, jamais la donnée. Page
  « Journal des consultations » (administrateurs) filtrable par agent, période et référence, export CSV pour le DPO ;
  purge nocturne après une durée réglable dans les paramètres (12 mois par défaut, à valider par le DPO).

- **Limite de sessions simultanées par agent et page « Mes sessions »** (chantier F, ENF-04, limite n° 5 de
  `mesures.md`) : au plus 3 sessions ouvertes par agent (réglable de 1 à 10, « Paramètres », section « Sécurité de
  l'espace agents ») ; à la connexion de trop, la plus ancienne est fermée (jamais la nouvelle refusée), événement
  `session_limit_closed`. Les trois modes de connexion sont concernés. Page « Mes sessions » (icône d'écran) : date,
  dernière activité, appareil approximatif, adresse masquée ; fermer une autre session ou toutes les autres
  (`session_closed`).
- **Scan de sécurité automatique OWASP ZAP** (mode « baseline », passif) dans l'intégration continue (tâche
  `scan-zap`) : application en recette derrière le vrai nginx, données de démonstration ; règles versionnées
  (`scripts/zap/regles.conf`), toute alerte non acceptée fait échouer la tâche. Relançable par la DSI contre la
  recette : `docs/exploitation/scan-securite.md`.
- **Licence et propriété du code** (ENF-02) : licence d'utilisation gratuite propriétaire (`LICENSE`,
  `LicenseRef-Resco-Usage-Collectivite`, ni libre ni cédée) et projet de convention avec la collectivité
  (`docs/juridique/`), à faire relire par le service juridique et à signer avant la mise en production ;
  `LICENSE`, `THIRD-PARTY-NOTICES.md` et `docs/juridique` sont inclus dans l'archive de livraison.
- **Connexion des agents par l'annuaire de la collectivité (LDAP / Active Directory), facultative** (EF-10,
  conception `docs/cadrage/05-connexion-annuaire.md`). La fonction **n'existe pas** tant que `RESCO_LDAP_URI` est
  vide : pages de connexion par l'annuaire absentes (404), aucun lien ni texte sur les pages de connexion, aucun choix
  de mode à la création d'un compte, rien dans `/sante`. Seule exception voulue : un compte resté relié à l'annuaire
  garde son mode affiché et l'action « Repasser en local ».
  - Mode de connexion choisi compte par compte (`local` ou `ldap`). Page « Connexion avec l'annuaire »
    (`/gestion/connexion-annuaire`) : adresse, mot de passe de session et code de double authentification en un
    seul envoi. Première connexion par un lien d'activation reçu par e-mail. La page de connexion locale ne change
    pas (un lien vers la nouvelle page s'y ajoute seulement quand la fonction est activée).
  - Administration : création d'un compte de l'annuaire (le nom de l'entrée trouvée est affiché pour contrôle),
    pages « Relier à l'annuaire » et « Repasser en local », badge « Activation en attente », bouton « Renvoyer
    l'e-mail d'activation », déblocage, nouveaux libellés du journal de sécurité.
  - Commande de diagnostic `ldap_check` (`--email`, `--mot-de-passe`, `--comptes`, `--silencieux`) et unités
    systemd facultatives `resco-ldap-check.service` et `resco-ldap-check.timer` (contrôle quotidien, non activé
    par défaut).
  - `/sante` : clé `checks.ldap_incidents_15min`, présente seulement si la fonction est activée, sans changer
    `status`. Contrôle Django `resco.W101` (avertissement, jamais une erreur) pour une configuration fautive.
  - Neuf variables `RESCO_LDAP_*` (bloc commenté dans `deploy/env/resco.env.example`) ; une valeur fautive ferme
    la fonction sans jamais empêcher le site de démarrer.
  - Banc OpenLDAP de test (`scripts/banc-ldap/`) et tâche d'intégration continue « banc LDAP ».
  - Documentation : `docs/exploitation/annuaire-ldap.md` (document de référence pour la DSI et l'exploitant :
    valeurs, mise en service, recette, dépannage, retrait), configuration, installation, supervision, incidents,
    mise à jour, sauvegarde, guides de l'administrateur et du professeur, mesures de sécurité, registre RGPD,
    guide de reprise.
- **Connexion des agents par le compte Microsoft de la collectivité (OpenID Connect, Microsoft Entra ID),
  facultative** (EF-10, conception `docs/cadrage/06-connexion-oidc.md`, exploitation
  `docs/exploitation/connexion-oidc.md`). Pour une collectivité qui n'a que Microsoft 365 / Entra ID : l'application ne
  voit jamais le mot de passe. La fonction **n'existe pas** tant que `RESCO_OIDC_ISSUER` est vide (pages absentes,
  aucun lien ni texte, rien dans `/sante`). Aucune dépendance ajoutée (bibliothèque standard de Python).
  - Flux « code d'autorisation » avec PKCE, `state` et `nonce`, client confidentiel ; signature RS256 du jeton vérifiée
    avec les clés publiées par Microsoft ; émetteur, audience, locataire, dates, comptes invités contrôlés.
  - Nouveau mode de connexion `oidc`, compte retrouvé par `oid` + `tid` (jamais par l'adresse) ; pages
    `/gestion/connexion-oidc` (bouton « Se connecter avec Microsoft »), retour, et activation par lien reçu par e-mail
    (e-mail `staff_oidc_welcome`). Le **code de l'application d'authentification reste demandé** après Microsoft
    (ou un code de secours, sur la même page que pour un compte local) ; dispense facultative `RESCO_OIDC_TRUST_MFA`,
    jamais par défaut. Verrouillage, appareil reconnu et déconnexion après inactivité : comme pour les autres
    comptes.
  - Administration : mode « Compte Microsoft de la collectivité » à la création, pages « Relier au compte
    Microsoft » et « Repasser en local », libellés du journal. La page de connexion locale reçoit un lien quand la
    fonction est activée. Peut coexister avec la connexion par l'annuaire.
  - Commande `oidc_check` (`--comptes`, `--silencieux`), contrôle Django `resco.W104`, clés `/sante`
    `checks.oidc_incidents_15min` et `checks.oidc_secret_days_left` (fonction activée seulement, sans changer
    `status`). Proxy sortant facultatif (`RESCO_OIDC_PROXY`).
  - Tests : faux fournisseur HTTPS local (`accounts/tests/oidc_provider.py`), test navigateur `e2e/oidc.cjs`.
- **Codes de secours de la double authentification** (limite n° 5 de `docs/securite/mesures.md`) : 10 codes à
  usage unique générés à l'activation (affichés une seule fois), régénérables par l'agent après un code de son
  application (page « Codes de secours », icône de la clé), utilisables à la place du code sur la page de connexion
  locale, après le retour de Microsoft et sur la nouvelle page « Connexion avec l'annuaire et un code de secours »
  (code vérifié et consommé avant toute liaison à l'annuaire). Empreintes seules en base, consommation atomique, mêmes compteurs et limites que le
  code TOTP, journal, e-mail d'information à l'agent, nombre restant sur la fiche du compte ; supprimés par la
  réinitialisation de la double authentification.
- **Déconnexion après inactivité** de l'espace agents : 30 minutes par défaut, réglable de 5 à 240 minutes
  (Administration → Paramètres, « Sécurité de l'espace agents »), message « session expirée par inactivité » ; durée
  maximale de 8 heures désormais contrôlée par l'application. Sans effet sur le site public, les familles et la
  version intégrable ; les requêtes automatiques ne prolongent pas la session.
- **« Appareil reconnu »** (limite n° 19) : après une connexion complète, un cookie signé permet à l'agent de se
  connecter depuis ce navigateur même si un tiers a fait verrouiller son compte ; essais de l'appareil comptés d'avance
  (10 par quart d'heure, 30 par jour) ; règles inchangées pour tout navigateur inconnu ; budget de l'annuaire
  inchangé.
- Commande **`totp_key`** : état de la clé de la double authentification, rotation (`--rechiffrer`), génération.
- **Annulation en masse** (EF-23) : Réservations → « Annulation en masse », pour les gestionnaires et administrateurs,
  dans leur périmètre. Recherche par adresse exacte, domaine, période de réservation, période du rendez-vous,
  professeur, statut et origine ; sélection par cases à cocher ; récapitulatif ; motif obligatoire ; familles non
  prévenues par défaut pour des réservations frauduleuses. Lots transactionnels (verrous professeurs puis
  rendez-vous), critères revérifiés sous verrou, liens personnels révoqués, e-mails en attente annulés, historique de
  chaque rendez-vous, journal de sécurité, un seul e-mail récapitulatif par professeur, opération idempotente.
- **Liste de blocage** (EF-24) : Administration → « Liste de blocage » (adresses exactes, variantes « + » comprises,
  et domaines, sous-domaines compris ; confirmation pour une messagerie grand public). Refus neutre des nouvelles
  réservations en ligne et des déplacements par lien personnel, tracé au journal. Blocage proposé depuis le résultat
  d'une annulation en masse.
- **Page « À propos »** (`/a-propos`, liée depuis le pied de page) : nom et version du logiciel, mention de
  titularité (« PRJ-RESCO est la propriété de son auteur ; la collectivité dispose d'un droit d'utilisation
  gratuit »), contact du conservatoire, et page **Composants tiers** (`/a-propos/composants-tiers`) listant les
  bibliothèques livrées et leurs licences. Un test vérifie que cette liste suit `requirements.txt` et
  `THIRD-PARTY-NOTICES.md`.
- **Signature des archives livrées** (ENF-08) : `scripts/build_release.sh --cle-signature <clé>` signe
  `SHA256SUMS` avec `ssh-keygen -Y sign` (`dist/SHA256SUMS.sig`, et `SHA256SUMS.sig` à la racine de l'archive
  d'installation). Sans clé, la construction se fait comme avant et le signale. Procédure de l'auteur et de la
  DSI (création et transmission de la clé par un second canal, vérification, rotation, perte) :
  `docs/exploitation/signature.md`. Vérificateur à lancer depuis la version installée, avant de décompresser
  une nouvelle archive : `scripts/verify_release.sh` (raccourci `resco-verifier-livraison`). Test :
  `scripts/tests/test_signature.sh` (intégration continue).
- **Confirmation par e-mail des réservations en ligne, facultative** (EF-27 ; limite n° 21 de
  `docs/securite/mesures.md`). Paramètre de l'administration **désactivé par défaut** (« Exiger la confirmation par
  e-mail des réservations en ligne », délai de 30 minutes réglable de 10 minutes à 24 heures). Activé : une
  réservation en ligne (page autonome et version intégrée) bloque le créneau dès la réservation mais reste « En
  attente de confirmation » ; l'e-mail « À confirmer » contient le lien personnel habituel, dont la page propose
  « Confirmer ma réservation » (POST : ouvrir le lien ne confirme rien) ; à la confirmation, e-mail de confirmation
  habituel à la famille et notification au professeur. Avant : ni notification, ni rappel, ni récapitulatif. Sans
  confirmation à temps, la réservation est annulée par le minuteur `run_scheduled` (étape 0) et l'historique le note ;
  la famille qui clique trop tard peut réserver de nouveau le même créneau s'il est libre. Page « Vérifiez votre boîte
  e-mail » avec nouvel envoi limité (une fois toutes les 2 minutes, 3 au plus par réservation, 10 demandes par heure et
  par adresse IP, 5 envois réels par 24 heures vers une même adresse e-mail). Les rendez-vous saisis par un agent ne
  sont jamais soumis. Agents : statut et filtre « En attente de confirmation », déplacement et annulation sans e-mail
  (annulation en masse et fermetures comprises), présence refusée avant confirmation. Rapport « Confirmation par
  e-mail » (taux de confirmation) ; les réservations jamais confirmées sont exclues des autres rapports et anonymisées
  30 jours après leur annulation. Commande `expire_unconfirmed` (diagnostic, `--dry-run`). Après une restauration,
  `restore.sh` donne 24 heures aux réservations en attente (commande `extend_unconfirmed`) avant de relancer les
  minuteurs.

### Modifié

- `set_env_value` (écriture d'une ligne de `/etc/resco/resco.env`) passe de `deploy/install.sh` à
  `scripts/lib/common.sh`, pour servir aussi à l'assistant d'installation. Comportement inchangé.
- **Effacement à la demande** (`erase_personal_data`, commande et page) : la sélection est relue sous verrou (une
  réservation faite pendant l'effacement le fait refuser, rien n'est modifié) ; l'adresse IP des événements de la
  famille liés aux rendez-vous effacés est retirée du journal de sécurité ; le texte des récapitulatifs de professeur
  en échec est effacé ; le journal note le nombre de rendez-vous réellement annulés. Commande : options et messages
  inchangés.
- Politique de confidentialité standard : mention du journal des consultations et de sa durée.

- Dépendances d'exécution : ajout de `ldap3` 2.9.1 (`LGPL-3.0-or-later`, pur Python, utilisée par le seul fichier
  `accounts/directory.py`) et de sa dépendance `pyasn1` 0.6.4 (`BSD-2-Clause`) : 6 bibliothèques directes et 8
  indirectes, soit 14 roues dans le wheelhouse (environ 0,5 Mo de plus). Inventaire et conditions de la LGPL :
  `THIRD-PARTY-NOTICES.md` (§3, §5 et §10).
- `scripts/build_release.sh` : l'essai d'installation importe aussi `ldap3` ; le wheelhouse doit contenir
  exactement une roue par paquet épinglé, et chaque paquet doit figurer dans l'inventaire de
  `THIRD-PARTY-NOTICES.md` (sinon la construction échoue) ; le banc OpenLDAP de test n'entre plus dans l'archive
  d'installation (il reste dans l'archive source).
- `deploy/systemd/resco.service` : `RES_OPTIONS=timeout:1 attempts:2` (utile seulement à la connexion par
  l'annuaire). C'est l'application qui borne la résolution du nom du contrôleur (3 secondes au plus) ; cette option
  raccourcit seulement la résolution abandonnée, qui se termine en arrière-plan.
- `deploy/systemd/resco-scheduler.service` et `resco-purge.service` : la commande est lancée avec `--skip-checks`. Les
  avertissements `resco.W101` d'un réglage d'annuaire fautif ne sont plus répétés chaque minute (ou chaque nuit) dans
  le journal ; ils restent affichés par `install.sh`, `upgrade.sh`, `resco-manage check --deploy` et `ldap_check`.
- `deploy/nginx/resco-http.inc` : le jeton du lien d'activation des comptes de l'annuaire
  (`/gestion/connexion-annuaire/activation/…`) est masqué dans le journal d'accès, comme ceux des invitations ;
  `resco-locations.inc` : commentaire seulement.
- Les adresses e-mail des nouvelles réservations sont enregistrées sous forme normalisée (Unicode NFKC, minuscules,
  domaine en ASCII) : le quota par adresse, la recherche et la liste de blocage ne peuvent plus être contournés par
  des lettres « pleine chasse » ou un domaine accentué.
- L'effacement à la demande (`erase_personal_data`) verrouille les professeurs puis les rendez-vous par identifiant
  (même ordre que le reste de l'application) et retire l'adresse des critères des annulations en masse.

### Corrigé

- `README.md` : le démarrage rapide définit `RESCO_ENV=dev` (sans cette variable, l'application démarre
  en mode production et exige une clé secrète).
- `docs/exploitation/configuration.md` : `RESCO_ENV` absente vaut `production`, et une valeur inconnue
  empêche le site de démarrer (le document disait encore `dev` par défaut, et une faute de frappe traitée comme un
  poste de développement).
- Documentation du masquage des jetons (sans lien avec l'annuaire, mais laissée à ce lot : voir la note ci-dessus) :
  le journal de l'application masque déjà les jetons des liens personnels, invitations et réinitialisations (filtre
  `core/logging.py`, branché sur le gestionnaire `console` de `LOGGING`). `docs/exploitation/supervision.md` (§8.1),
  `docs/securite/mesures.md` (§2 et limite n° 6 du §5) et le piège « Jeton dans les journaux » de
  `docs/reprise-developpeur.md` les disaient encore en clair dans le journal `django.request`, avec un filtre à écrire.
- Relecture de la réunion « sécurité des comptes » et « connexion Microsoft » :
  - déconnexion après inactivité : un agent de l'annuaire ou Microsoft est renvoyé vers la page de connexion de SON
    mode (et non plus vers la page locale, où un agent Microsoft était invité à taper son mot de passe Microsoft), avec
    le message « session expirée », aussi au rechargement qui suit l'ouverture d'un rendez-vous dans l'agenda ;
  - « Créer un compte » : l'introduction et l'aide de l'adresse e-mail ne citent que les modes activés (plus rien de
    l'annuaire quand seule la connexion Microsoft est activée ; le compte Microsoft est cité quand les deux le sont) ;
  - activation d'un compte Microsoft expirée (plus de 5 minutes sur le code QR) : le message dit de rouvrir le lien
    reçu par e-mail (la page de connexion aurait répondu « pas encore activé ») ;
  - journal de sécurité : libellés en français pour les détails des nouveaux événements (essais de l'appareil, objet,
    compte Microsoft attendu ou reçu, contrôle du jeton refusé, identifiant de la clé, dispense du code) ;
  - codes de secours montrés après l'activation : le panneau ne colle plus au titre de la page ;
  - avertissement `resco.W104` : « la connexion reste fermée » n'est plus dit pour un secret client bientôt expiré
    ni pour une valeur inconnue de `RESCO_OIDC_TRUST_MFA` (simples avertissements) ;
  - jours restants du secret client : `oidc_check`, `resco.W104` et `/sante` comptent les mêmes jours calendaires
    (un jour d'écart auparavant, et « a expiré » annoncé à tort le jour de l'échéance, désormais « expire aujourd'hui ») ;
  - `install.sh` et `upgrade.sh` lisent `RESCO_TOTP_KEY` comme systemd (dernière ligne, espaces en tête admis) : une
    ligne en double ou indentée ne fait plus remplacer ni masquer la clé en service ; une ligne ambiguë qui laisserait le
    service sans clé arrête le script sans toucher au fichier ;
  - `upgrade.sh` : la clé est générée APRÈS la sauvegarde préalable (un échec de la sauvegarde ne modifie plus
    `resco.env`, comme le dit le message), et le rappel « copiez ce fichier au coffre » est répété à la fin ;
    `install.sh` avertit quand la clé manquait dans un `resco.env` existant ;
  - `restore.sh` contrôle la clé de la double authentification après la restauration (`totp_key`) et avertit, sans
    bloquer, si elle n'ouvre pas les secrets de la sauvegarde (avant : restauration « réussie », agents bloqués) ;
  - le faux fournisseur OpenID Connect des tests (`e2e/faux_fournisseur_oidc.py`) n'est plus livré dans l'archive
    d'installation (il reste dans l'archive source) ; la construction refuse tout fichier livré qui importe des tests.
- Revue de la fusion des chantiers E, F et G (confirmation par e-mail) :
  - nouvel envoi de la demande de confirmation : le plafond de 5 envois par 24 heures vers une même adresse n'est plus
    entamé par les demandes refusées (« patientez », plus aucun envoi possible). Des clics répétés sur une réservation
    faite avec l'adresse d'une famille ne lui refusent plus le renvoi pour sa vraie réservation ;
  - une famille qui renvoie « Confirmer ma réservation » après l'annulation d'une réservation déjà confirmée (second
    onglet) ne lit plus « Votre réservation est déjà confirmée » au-dessus d'une page qui annonce l'annulation ;
  - restauration avec la confirmation activée : `restore.sh` (les deux modes) donne une nouvelle échéance de 24 heures
    aux réservations en attente **avant** de relancer les minuteurs (commande `extend_unconfirmed`). Avant, une
    réservation confirmée après la sauvegarde était annulée sans prévenir personne au premier passage du minuteur, et
    la consigne manuelle de la documentation arrivait trop tard (`docs/exploitation/sauvegarde-restauration.md`, §6) ;
  - nouvelle mise à jour après un retour arrière de la migration 0008 : les réservations expirées (ou annulées par le
    retour arrière) retrouvent leur marque « jamais confirmée » (anonymisation 30 jours après l'annulation, hors des
    rapports existants) au lieu d'être gardées 12 mois.

### Sécurité

- **CSP sans `style-src-attr 'unsafe-inline'`** (limite n° 13 levée) : plus aucun attribut `style` dans les pages ;
  couleurs des professeurs en feuille `/couleurs-professeurs.css`, position dans l'agenda et barres des rapports en
  classes. Vérifié dans Chromium (`e2e/csp.cjs`, version intégrée comprise).
- **Journal d'erreurs nginx sans jeton** (limite n° 6) : refus de débit au niveau `notice`, adresses à jeton,
  fichiers statiques et page de maintenance dans des emplacements « crit » ; testé avec un vrai nginx.
- Les refus 429 de nginx ont une politique de sécurité du contenu et un texte en français (constat du premier scan
  ZAP) ; la page de maintenance a la sienne (style autorisé par son empreinte).
- **Fusion des chantiers E, F et G** : la page « merci » de la version intégrable (`/integre/merci/?r=…`, jeton signé
  de 10 minutes), qui devient « Vérifiez votre boîte e-mail » avec l'adresse de la famille quand la confirmation par
  e-mail est exigée, est traitée comme les autres adresses à jeton : jeton masqué dans le journal d'accès nginx et
  celui de l'application, journal d'erreurs « crit », `Referrer-Policy: strict-origin` (`resco-http.inc` et
  `resco-locations.inc`, à reporter avec ceux du chantier F, `docs/exploitation/mise-a-jour.md`, §13).
- **Fusion des chantiers E et G** : l'effacement RGPD depuis l'administration traite une réservation **en attente de
  confirmation** comme un rendez-vous à venir (elle était comptée « passée » à l'aperçu et l'effacement était refusé
  à chaque essai) ; l'e-mail facultatif d'effacement ne cite jamais une réservation en attente (adresse non
  vérifiée) ; l'extrait du droit d'accès donne l'échéance de confirmation et la date de confirmation.
- Export complet : les réglages du journal des consultations et de l'espace agents (inactivité, sessions
  simultanées) sont ajoutés en fin de `parametres.csv` et du JSON (format inchangé).
- La trace des sessions ouvertes n'est jamais sauvegardée (`backup.sh`), comme les sessions.
- Connexion par l'annuaire : aucun mot de passe n'est envoyé à l'annuaire sans code de double authentification
  valable ; budget de mots de passe refusés par compte, puis suspension, pour que l'application ne provoque pas à
  elle seule le verrouillage d'un compte dans l'annuaire ; mot de passe d'annuaire jamais conservé ; TLS vérifié
  par la seule autorité de la DSI (LDAPS, ou StartTLS imposé avant tout envoi), nom du contrôleur exigé dans le
  certificat ; deux contraintes de base de données : aucun mot de passe local utilisable pour un compte de
  l'annuaire, administrateur toujours local. Le jeton du lien d'activation n'est écrit en clair ni dans le journal de
  l'application ni dans le journal d'accès nginx.
- `pyasn1` borné à `>=0.6.4` : les versions antérieures sont visées par des avis de sécurité de 2026.
- Connexion par le compte Microsoft : aucun jeton conservé ; échanges HTTPS bornés en temps (l'échange entier, pas
  seulement chaque lecture) et en taille, sans redirection, avec l'hôte de l'émetteur seulement ; un nouvel
  identifiant relié réinitialise la double authentification (une faute de saisie de l'administrateur ne donne accès
  à personne) ; jeton du lien d'activation et code d'autorisation masqués dans les journaux.
- **Secret de double authentification chiffré** (limite n° 2) avec la clé `RESCO_TOTP_KEY`, hors de la base
  (`core/totp_key.py`, bibliothèque standard seulement : HMAC-SHA256 en mode compteur, étiquette d'intégrité, nonce
  aléatoire) : une copie de la base ou une sauvegarde faite après la migration `0004` ne permet plus de fabriquer
  les codes des agents (les sauvegardes antérieures, elles, contiennent les secrets en clair : voir « Mise à jour »).
- **Étape intermédiaire de la connexion revérifiée à chaque page** de la double authentification (code, code de
  secours, enregistrement du téléphone), pour tous les modes de connexion : un administrateur qui bascule un compte,
  le relie à une autre entrée de l'annuaire ou à un autre compte Microsoft, ou réinitialise sa double
  authentification pendant une connexion en cours, rend cette connexion caduque. Sans cela, la page d'activation de
  l'annuaire, la page de connexion locale et l'invitation laissaient l'ancienne preuve aboutir (enregistrement de son
  propre téléphone sur le compte relié ailleurs) ; la course avait été trouvée et corrigée d'abord pour le compte
  Microsoft. L'enregistrement du téléphone n'a lieu que si le compte est encore tel qu'il vient d'être revérifié
  (une re-liaison faite pendant l'envoi du premier code inscrivait le téléphone de l'ancien titulaire).
- **Activation d'un compte Microsoft : authentification Microsoft de la tentative exigée.** Le lien d'activation
  arrive dans la boîte Microsoft 365, souvent ouverte sur le même téléphone que la session Microsoft : après
  « Réinitialiser la double authentification » (téléphone volé), le voleur pouvait ouvrir le lien, Microsoft
  reprenait la session déjà ouverte, et il enregistrait SON téléphone. Désormais l'activation demande `prompt=login`
  et `max_age`, et le jeton doit porter une revendication `auth_time` postérieure au départ de la tentative
  (revendication facultative **à ajouter** dans l'inscription Entra ID, voir « Mise à jour »).
- **Arrêt immédiat de la connexion Microsoft** (`RESCO_OIDC_ISSUER` vidé) : les sessions et les étapes intermédiaires
  déjà ouvertes par Microsoft sont aussi fermées (à la requête suivante), plus seulement les nouveaux départs.
- Secret TOTP en cours d'activation : chiffré aussi dans la table des sessions (`core/session_serializer.py`).
- Deux régénérations simultanées des codes de secours ne laissent plus 20 codes valables (verrou sur le compte).

### Mise à jour

- **Migration** `core.0006_donnees_personnelles` : **additive et réversible** (tables `DataAccessLog` et
  `PrivacyRequest`, colonne `access_log_retention_months` des paramètres, 12 par défaut). Le retour arrière supprime
  le journal des consultations et les reçus : imprimez d'abord les reçus utiles au DPO. Aucune variable à ajouter.

- **Migration** `core.0007_sessions_simultanees` (chantier F) : une table et un réglage, **réversible**. **nginx** :
  `resco-http.inc` et `resco-locations.inc` à reporter dans `/etc/nginx/snippets/` en gardant les adresses de
  `/sante` (`docs/exploitation/mise-a-jour.md`, §13). Les sessions ouvertes avant la mise à jour ne comptent pas dans
  la limite. Chaîne des migrations après la fusion des chantiers E, F et G : 0006 → 0007 → 0008.
- **Migration** `core.0008_confirmation_reservations` (confirmation par e-mail) : **additive et réversible** (deux
  colonnes facultatives sur les rendez-vous, deux paramètres avec valeurs par défaut en base, un index partiel). Au
  retour arrière, les réservations encore en attente de confirmation sont annulées (sans e-mail) : désactiver le
  paramètre le temps du délai avant un retour arrière (`docs/exploitation/mise-a-jour.md`, §14). Rien à configurer.
  Nouvelle mise à jour après un retour arrière : les réservations expirées ou annulées par le retour arrière
  retrouvent leur marque « jamais confirmée » ; celles qu'un agent a annulées avant confirmation (motif libre) ne sont
  pas reconnaissables et suivent la conservation ordinaire (12 mois), sauf effacement à la main
  (`erase_personal_data --reference`).
  Export complet : colonnes `confirm_by` et `confirmed_at` ajoutées en fin de `rendez-vous.csv` (format inchangé).
- **Migration** `core.0002_staffuser_auth_source` : **additive et réversible** (quatre colonnes et quatre contraintes
  sur la table des comptes, valeurs par défaut posées aussi en base). Tous les comptes existants restent locaux.
- Annuaire : aucune variable à ajouter (sans `RESCO_LDAP_*`, rien ne change pour les utilisateurs). `resco.service`,
  `resco-scheduler.service` et `resco-purge.service` sont réinstallés par `upgrade.sh` (nouvelle ligne `RES_OPTIONS`,
  option `--skip-checks`). **Configuration nginx** : `upgrade.sh` signale le changement de `resco-http.inc` mais ne le
  recopie pas ; reportez-le dans `/etc/nginx/snippets/` puis `nginx -t && systemctl reload nginx`, **avant** de
  renseigner `RESCO_LDAP_URI` (`docs/exploitation/mise-a-jour.md`, §11 ; gardez votre `resco-locations.inc`, qui ne
  change que par un commentaire). Les unités `resco-ldap-check.*` ne sont **pas**
  copiées par `install.sh` ni par `upgrade.sh` : elles se copient à la main à la mise en service de l'annuaire
  (`docs/exploitation/annuaire-ldap.md`, §8 et §11).
- **Retour arrière** vers une version sans l'annuaire (détail : `docs/exploitation/mise-a-jour.md`, §11). Avant le
  retour, si la fonction est activée : noter les comptes reliés à l'annuaire et désactiver
  `resco-ldap-check.timer` (l'ancienne version n'a pas la commande `ldap_check`).
  - `deploy/rollback.sh` normal : la migration est annulée et les colonnes supprimées. **Les rattachements à
    l'annuaire sont perdus** : les comptes de l'annuaire redeviennent des comptes locaux sans mot de passe
    utilisable (« Invitation en attente » : leur envoyer une invitation pour qu'ils choisissent un mot de passe
    local). Après une nouvelle mise à jour vers une version avec l'annuaire, **chaque compte est à relier de
    nouveau** (« Relier à l'annuaire »).
  - `deploy/rollback.sh --ignorer-migrations` : les colonnes restent et l'ancien code voit un compte de l'annuaire
    comme « invitation en attente ». **Ne lui renvoyez jamais d'invitation** : la contrainte
    `staffuser_ldap_no_password` refuse d'enregistrer le mot de passe choisi (échec fermé), et la personne verrait
    une erreur.
- Migration `core/0003_blocage_annulation_masse` : création de deux tables (`BulkCancellation`, `BlockedEmail`),
  **réversible**.
- **Migration** `core.0004_securite_comptes` : **réversible**. Ajoute le réglage d'inactivité et la table des codes
  de secours, élargit la colonne du secret TOTP et **chiffre les secrets existants** (les agents n'ont pas à réactiver
  leur téléphone). Son annulation les déchiffre : elle exige la même clé. Elle supprime aussi tous les codes de
  secours des agents et le réglage d'inactivité (retour à 30 minutes) : après un retour par `rollback.sh` puis une
  nouvelle mise à jour, rappeler aux agents de régénérer leurs codes (page « Codes de secours »). **Ne jamais**
  revenir à 0.3.0 avec `rollback.sh --ignorer-migrations` (secrets chiffrés illisibles par l'ancien code).
  **Sauvegardes antérieures** : si une version 0.3.0 a été en service avec des agents inscrits, les sauvegardes
  faites avant cette migration (dont la sauvegarde `avant-maj` de la mise à jour, les sauvegardes horaires et
  quotidiennes antérieures et leurs copies externes) contiennent les secrets **en clair**, toujours valables tant que
  l'agent n'a pas réactivé son téléphone. Fuite d'une telle sauvegarde : réinitialiser la double authentification des
  comptes activés avant la migration (`docs/exploitation/incident.md`, §6.3). Mieux : faire réactiver au moins les
  téléphones des administrateurs après la mise à jour, et détruire les copies externes antérieures dès qu'elles ne
  servent plus (`docs/exploitation/mise-a-jour.md`, §1).
- **Nouvelle variable obligatoire `RESCO_TOTP_KEY`** dans `/etc/resco/resco.env` : générée par `upgrade.sh` (après
  la sauvegarde préalable, avant les migrations) si elle manque. **Copiez ensuite `/etc/resco/resco.env` au coffre de la DSI, à part des
  sauvegardes** : sans cette clé, chaque agent devrait réactiver son téléphone. `check --deploy` échoue sans elle
  (`resco.E102`). Rotation : `docs/exploitation/configuration.md`, §7.
- Les agents connectés pendant la mise à jour gardent leur session (sans délai d'inactivité jusqu'à leur
  reconnexion). Les agents déjà inscrits n'ont pas de codes de secours : ils les génèrent depuis la page « Codes de
  secours » (à leur rappeler).
- **Migration** `core.0005_staffuser_oidc` (connexion par le compte Microsoft) : aucune colonne ; valeur `oidc` et
  contrainte `staffuser_external_id_matches_source` étendue. Réversible, mais le retour arrière est refusé (fermé)
  tant qu'un compte est en mode « Compte Microsoft » : les repasser en local d'abord. Elle suit la `0004`.
- **Retour arrière refusé AVANT l'arrêt du site** : `rollback.sh` (et le retour automatique d'`upgrade.sh`) fait un
  essai à blanc de l'annulation des migrations (commande `essai_retour_arriere` : tout est annulé dans une transaction,
  puis défait). Un refus dû aux données (compte Microsoft pour la `0005`, secret illisible pour la `0004`) arrête
  `rollback.sh` avant la sauvegarde, le site restant en service ; l'essai est refait site arrêté, et un refus à ce
  moment remet le site en service. Avant, l'annulation échouait après l'arrêt, laissant le site arrêté (et parfois la
  `0005` annulée sans la `0004`).
- **Connexion Microsoft déjà inscrite chez Entra ID** : ajouter la revendication facultative **`auth_time`** (jeton
  d'ID) à l'inscription de l'application, comme `acct` (`docs/exploitation/connexion-oidc.md`, §4, étape 6). Sans
  elle, toute **activation** (première connexion, après une réinitialisation de la double authentification ou un
  nouveau compte Microsoft) est refusée (journal : `oidc_token_invalid`, `check : auth_time`) ; les connexions
  ordinaires ne changent pas.
- Une activation de téléphone commencée avant la mise à jour (code QR affiché) doit être reprise : le secret gardé en
  session est désormais chiffré, l'ancien est oublié et un nouveau code QR s'affiche.
- **nginx** : `deploy/nginx/resco-http.inc` masque aussi `/gestion/connexion-oidc/activation/…` (ligne `mdp_debut`) ;
  `upgrade.sh` ne recopie pas ce fichier : le reporter avant d'activer la fonction (`docs/exploitation/mise-a-jour.md`,
  §12).
- Nouveaux réglages facultatifs dans `/etc/resco/resco.env` : `RESCO_AUTHOR_NAME` et `RESCO_LICENSEE_NAME`
  (noms affichés sur la page « À propos » ; vides par défaut).
- `deploy/install.sh` et `deploy/upgrade.sh` vérifient la signature de l'archive **si** la DSI a installé
  `/etc/resco/signataires-autorises` : une archive mal signée, non signée (sauf option `--sans-signature`) ou
  complétée d'un fichier est alors refusée. Sans ce fichier, rien ne change. Ce contrôle détecte les erreurs
  de manipulation ; l'authenticité se vérifie **avant** de décompresser (`docs/exploitation/signature.md`, §5).

## [0.3.0] - 2026-10-15 (première version complète, non encore livrée en production)

Première version avec un vrai serveur. Elle remplace l'aperçu interactif 0.2.1 (page unique avec API
simulée), dont les libellés, l'apparence et les parcours ont été conservés.

### Ajouté

- **Socle** (`core`) : modèle de données PostgreSQL avec contrainte d'exclusion garantissant l'absence de
  chevauchement de rendez-vous par professeur (ENF-05), services de disponibilité et de réservation,
  droits centralisés, jetons, journal de sécurité, limitation de débit, anti-robot invisible (EF-05).
- **Parcours public** (`public`) : choix du professeur, des créneaux par semaine, informations de l'élève,
  récapitulatif et confirmation ; version autonome et version intégrable par `iframe` (EF-01 à EF-09).
- **Lien personnel des familles** (`personal`) : consulter, déplacer ou annuler un rendez-vous, sans compte
  (EF-06).
- **Comptes et connexion des agents** (`accounts`) : mots de passe Argon2, double authentification TOTP
  obligatoire, verrouillage progressif, réinitialisation par e-mail, invitation, commandes `createadmin` et
  `resetmfa` (EF-10, EF-11).
- **Espace agents** (`staff`) : agenda hebdomadaire, liste des réservations, modification, déplacement,
  annulation, présence, notifications personnelles (EF-12, EF-13, EF-17).
- **Administration** (`administration`) : comptes, professeurs, instruments et classes, paramètres, plannings
  (horaires, ouvertures, fermetures avec annulation groupée), intégration, suivi des e-mails, journal de
  sécurité (EF-14, EF-15, EF-18, EF-21).
- **Notifications** (`notifications`) : file d'e-mails persistante avec réessais, rappels, récapitulatifs
  quotidiens, neutralisation de la file après restauration, purge et anonymisation RGPD (EF-16, EF-17, EF-20).
- **Rapports** (`reports`) : rapports standard, générateur, rapports enregistrés, export tableur et export
  complet CSV/JSON (EF-19, EF-22).
- **Déploiement et exploitation** (ENF-02, ENF-03, ENF-08) :
  - archive de livraison installable sans Internet (`scripts/build_release.sh`) avec wheelhouse pour
    Debian 13 / Python 3.13 / x86-64 et empreintes SHA-256 ;
  - `deploy/install.sh`, `deploy/upgrade.sh` (sauvegarde préalable, bascule atomique, retour automatique),
    `deploy/rollback.sh`, et les raccourcis `resco-manage`, `resco-backup`, `resco-restore` ;
  - services et minuteurs systemd durcis, configuration nginx (HTTPS ou derrière le frontal, jetons masqués
    dans les journaux, limitation de débit, page de maintenance) ;
  - `scripts/backup.sh` et `scripts/restore.sh` (pg_dump vérifié, rétention 48 horaires + 35 quotidiennes,
    restauration guidée avec neutralisation de la file d'e-mails) ;
  - intégration continue GitHub (tests, ruff, shellcheck, contrôle de production `scripts/check_deploy.sh`,
    migrations, audit des dépendances, archive), audit hebdomadaire, Dependabot ;
  - documentation d'exploitation, de reprise, guides utilisateur, mesures de sécurité et modèle de registre
    RGPD.

### Sécurité

- CSP stricte (aucun script ni style en ligne), HSTS, cookies sécurisés, CSRF sur tous les envois,
  redirections validées, accès toujours contrôlés côté serveur.
- Dépendances d'exécution limitées à 5 bibliothèques, épinglées avec empreintes (`requirements.txt`).

### Mise à jour

- Première installation : `deploy/install.sh`. Aucune mise à jour depuis une version précédente.
- Migrations : `core.0001_initial` (création du schéma ; installe l'extension PostgreSQL `btree_gist`).

## [0.2.1] - Aperçu interactif (maquette)

Page unique en JavaScript avec une API simulée, servant à valider l'apparence, les libellés et les parcours
(`docs/maquette/PRJ-RESCO-0.2.1-apercu.html`). Aucun serveur, aucune donnée réelle.
