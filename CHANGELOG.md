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

## [1.5.1] - 2026-12-22

> Corrections et finitions de la 1.5.0, après sa relecture. **Une migration, réversible** (`core 0051`).

### Ajouté

- `deploy/rollback.sh` affiche, avant sa question de confirmation, les réglages en service que le retour fait perdre
  (nouvelle commande `resco-manage pertes_retour_arriere`, qui ne modifie rien).
- Une fermeture de l'établissement en cours ou à venir s'applique aussi à un professeur ajouté ensuite ; un message le
  dit à sa création.
- `/sante` : `checks.mail_refused_24h`, nombre d'adresses refusées par le serveur de messagerie depuis 24 heures.

### Modifié

- Fermeture de l'établissement : annuler les rendez-vous de la période demande le droit « Annulation en masse » du
  profil et compte dans ses plafonds horaires. Sans ce droit, la fermeture reste possible sans toucher aux rendez-vous.
- `/sante` reste `ok` pour quelques adresses mal saisies ; l'état passe à `degraded` à partir de cinq adresses refusées
  en 24 heures (`docs/exploitation/supervision.md`).
- Rapports : une phrase signale qu'une période contient des rendez-vous déjà anonymisés.
- Purge de nuit plus rapide sur une grosse base (deux index).
- `deploy/desinstaller.sh` traite aussi les bases laissées par une restauration : elles sont annoncées avant la
  confirmation, supprimées avec la base de l'application, et contrôlées à la fin.
- `deploy/install.sh` relancé sur un serveur en service : si nginx refuse la configuration, le site reste activé avec
  ses anciens fichiers.
- Codes de secours, liste des professeurs, demandes des familles et témoin de la copie hors du serveur : corrections de
  détail.
- Agenda au doigt et petits écrans : hauteur des créneaux de 30 minutes et champs jamais cachés par la barre du bas.
- Bibliothèque `sqlparse` (utilisée par Django) mise à jour : 0.6.1.
- **Dossier de projet en Word mis à jour** (`docs/projet/`, remis dans `documentation/` du kit) : les six documents
  décrivent la version 1.5.1.

### Mise à jour

Une migration, à la suite de `core 0050`, réversible : `core 0051_purge_et_demandes` ajoute une colonne aux demandes des
familles (remplie avec l'adresse actuelle du rendez-vous) et deux index. Aucune variable nouvelle, aucune question
nouvelle. Depuis la 1.4.2, lire aussi « Mise à jour » de la 1.5.0.

## [1.5.0] - 2026-12-22

> Corrections de l'audit du 21/12/2026, réunies sur une seule branche (chantiers 1, 3, 6, 8 à 11 et 13 à 24). **Douze
> migrations, réversibles** (`core 0039` à `core 0050`) : voir « Mise à jour » avant d'installer.

### Ajouté

- **Adresse des alertes demandée par les scripts** (choix du propriétaire, 22/12/2026) : « Adresse e-mail prévenue des
  pannes et des alertes de sécurité ». Posée par l'assistant d'installation après le relais d'envoi (`ALERTES_EMAIL`
  dans le fichier de réponses) et, une seule fois, par la mise à jour d'un serveur qui n'a pas encore ce réglage
  (`Rendevo-mise-a-jour-application-<version>.sh`, `deploy/upgrade.sh`). Une réponse remplit `RESCO_OPS_ALERT_EMAILS` et
  `RESCO_SECURITY_ALERT_EMAILS`. L'adresse entre crochets n'est qu'une proposition : sans écran, avec `--oui` ou sans
  réponse dans le fichier, rien n'est écrit. Deux listes différentes, réglées à la main, sont gardées.
- Kit : `documentation/inventaire-logiciel-CycloneDX.json`, l'inventaire des bibliothèques de l'application (format
  CycloneDX), produit par `cyclonedx-bom` (outil de développement) depuis `requirements.txt`.
- Aide intégrée (audit du 21/12/2026, chantier 20, constat UTI-01) : les guides d'utilisation se lisent en page
  lisible dans l'espace agents, avec un sommaire et, en tête, une fiche « L'essentiel en une page » tirée de chaque
  guide. Lien **« Aide »** dans le menu « Mon compte » pour **tous** les agents (professeur, lecteur et DPO compris) :
  chacun arrive sur son guide et lit aussi ceux du professeur, du gestionnaire et des familles ; le guide de
  l'administrateur reste réservé à qui entre dans l'administration. Les parties propres à la connexion par l'annuaire
  ou par le compte Microsoft ne s'affichent que si l'installation a mis ce mode en service. Le Markdown est converti
  côté serveur par `markdown-it-py` (nouvelle dépendance pur Python, licence MIT, avec `mdurl` ; empreintes dans
  `requirements.txt`, licences dans `THIRD-PARTY-NOTICES.md`) ; tout HTML écrit dans un guide est affiché comme du
  texte, sans image ni lien autre qu'interne, vers un autre guide ou en https. L'ancienne adresse
  `/gestion/administration/guides/<nom>` (texte brut) renvoie vers la nouvelle page `/gestion/aide/<nom>/`.
- Dossier de projet en Word, selon la charte DSI, dans `docs/projet/` : conception fonctionnelle, architecture
  technique (DAT), guide développeur, guide utilisateur, dossier RGPD et fiche sauvegarde et restauration
  (`PRJ-RESCO_*_v1.0.docx`). `scripts/build_release.sh` les remet dans `documentation/` du kit et les cite dans
  `LISEZMOI.txt`. Aucun changement de l'application.
- Alerte d'exploitation par e-mail (audit EXP-02) : les unités `resco`, `resco-scheduler`, `resco-backup`,
  `resco-purge` et `resco-ldap-check` lancent en cas d'échec la nouvelle unité gabarit `resco-alerte@.service`
  (`OnFailure=`), qui envoie un message **directement** par le relais SMTP de `resco.env` (commande
  `unit_failure_alert`), sans la file d'e-mails : il part même si `resco-scheduler` est en panne. Un message par
  destinataire, au plus un toutes les 55 minutes et par unité ; base de données injoignable abandonnée au bout de
  5 secondes. Destinataires : `RESCO_OPS_ALERT_EMAILS` (nouvelle variable, vide par défaut) puis les administrateurs
  actifs (lus dans la base : base en panne et variable vide, personne n'est prévenu). Essai :
  `resco-manage unit_failure_alert --essai`. L'unité est installée par `install_units` (liste `RESCO_UNITS`, donc par
  l'assistant, l'installation et la mise à jour), qui remet aussi à jour `resco-ldap-check.service` et son minuteur
  quand ils sont déjà en place.
- `/sante` ajoute `checks.security_alerts_15min` (alertes de sécurité des 15 dernières minutes), à titre
  d'information : `status` ne change pas.
- Déclaration d'accessibilité (audit ACC-01) : nouvelles mentions du modèle RGAA 4.1 réglables dans
  Administration → Réglages → « Déclaration d'accessibilité » : auditeurs, contenus non accessibles, environnement
  de test, outils utilisés, pages vérifiées. Vides par défaut ; affichées sur la page « Accessibilité » quand elles
  sont remplies. La page du réglage liste ce qui manque encore (« La déclaration d'accessibilité est incomplète »,
  lien vers chaque champ) et la liste des réglages affiche « N mentions à compléter ». Ces réglages sont aussi
  dans l'export complet et dans le journal (textes longs résumés).
- Profils : case « Saisir un rendez-vous sur un créneau libre » (constat d'audit DRO-03). Décochée, un profil en
  Lecture ne fait que consulter les agendas (accueil, contrôle interne, remplaçant) : ni bouton « Nouveau
  rendez-vous », ni lien sur les créneaux libres, et /gestion/reservations/nouveau/ répond 403 (GET et POST). Cochée
  pour tous les profils existants, Lecteur de départ compris : rien ne change tant qu'on ne la décoche pas.
- Réglages facultatifs `RESCO_PASSWORD_FORBIDDEN_WORDS` (mots interdits en plus dans les mots de passe),
  `RESCO_EMAIL_CHANGE_ALERT_HOURS` (24 par défaut) et `RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS` (0 par défaut :
  pas de blocage) : voir `docs/exploitation/configuration.md`.
- `scripts/check_deploy.sh --relais [SECONDES]`, à lancer sur le serveur installé derrière un relais : vérifie que
  les connexions reçues par nginx viennent bien de l'adresse déclarée comme relais (constat d'audit AUT-03).
- `/sante` : clés d'information `ip_limit_reached_15min` (adresses qui ont atteint la limite des échecs de connexion)
  et `password_only_enrollment_open` (comptes pour lesquels le mot de passe seul suffit encore à enregistrer un
  téléphone). Elles ne changent pas `status`.
- Commande `reissue_links` (`resco-manage reissue_links`, audit AUT-04) : après une fuite de `resco.env` avec la
  base, révoque le lien de chaque rendez-vous à venir et envoie le nouveau à la famille (e-mail « nouveau lien », ou
  nouvelle demande de confirmation pour une réservation en attente), comme « Envoyer un nouveau lien à la famille » depuis la fiche ;
  `--essai` compte sans rien modifier ni envoyer ; `--revoquer-les-autres` révoque aussi, sans envoi, les liens encore
  actifs des autres rendez-vous (passés, annulés, échéance de confirmation passée) ; `--depuis` reprend une opération
  interrompue sans envoyer de second lien. Chaque rendez-vous est revérifié sous son verrou : un lien révoqué par un
  agent, avant ou pendant l'opération, reste révoqué. Événement `personal_links_reissued` au journal de sécurité
  (comptes seulement).
- Réglage `RESCO_SECRET_KEY_FALLBACKS` (vide par défaut, comportement inchangé) : anciennes clés secrètes acceptées
  pour vérifier, le temps d'un changement de clé par prudence. Jamais la clé qui a fuité. Une session d'agent encore
  acceptée par Django grâce à une ancienne clé reste comptée dans la limite de sessions simultanées et visible dans
  « Mes sessions » (`accounts/sessions.py`).
- Relance automatique de l'application après une mise à jour des paquets Debian (audit du 21/12/2026, SRV-12) :
  l'assistant, avec les mises à jour automatiques, pose `/etc/apt/apt.conf.d/85resco-relance`, qui lance
  `scripts/relance_apres_paquets.sh` après chaque installation de paquets (posé aussi par `deploy/upgrade.sh` sur les
  serveurs déjà installés dont les mises à jour automatiques sont actives) ; `resco.service` est relancé s'il utilise
  encore une bibliothèque ou un interpréteur remplacé. Le **serveur n'est jamais redémarré automatiquement** : un
  redémarrage demandé par Debian (`/run/reboot-required`) est écrit au journal, signalé par `/sante`
  (`"reboot_required": true`, sans changer `status`) et par une remarque des vérifications de l'assistant. Retiré
  par `deploy/desinstaller.sh`.
- **Signalement des failles** (audit du 21/12/2026, CHA-06) : `SECURITY.md` dit comment signaler une faille, et le
  site sert `/.well-known/security.txt` (RFC 9116 : contact, date d'expiration, langue fr) depuis
  `/etc/nginx/snippets/resco-security.txt`, fichier du site jamais remplacé par les mises à jour. L'assistant (et
  `deploy/regler-ouverture.sh`) demande l'adresse et sa date de validité (questions `SIGNALEMENT_CONTACT` et
  `SIGNALEMENT_EXPIRATION`, sans valeur proposée) ; tant qu'aucune adresse n'a été donnée, rien n'est publié (404).
  Le bilan signale une adresse absente, valable moins de 30 jours ou périmée, ou un fichier que nginx ne sert pas
  (`resco-locations.inc` adapté à la main). « aucun » à l'écran retire une adresse déjà publiée.
- **Fermeture de l'établissement** (MET-02) : une période fermée pour tous les professeurs en une seule saisie
  (Disponibilités → « fermetures de l'établissement »), avec l'aperçu des rendez-vous concernés de tous les
  professeurs et le choix de les garder ou de les annuler. Réservée aux agents qui gèrent les disponibilités de tous
  les professeurs. Une fermeture ordinaire est créée chez chaque professeur (reliées par `school_closure`), sans
  doublon si un professeur est déjà fermé ; « Rouvrir pour tous » (une fermeture déjà commencée s'arrête maintenant,
  sa partie passée reste). Au plus 100 rendez-vous annulés en une fois (au-delà : « Annulation en masse ») ; un
  professeur ajouté depuis l'aperçu n'est jamais fermé sans que l'agent le voie. Une fermeture déplacée ou redimensionnée dans l'agenda devient celle de son seul professeur.
- **Jours fériés français pré-remplis** (MET-02) : ceux des 12 prochains mois, calculés sans réseau
  (`core/services/holidays.py`, date de Pâques), à cocher. Pas d'import des vacances scolaires.
- Audit du 21/12/2026, chantier 18 : `RESCO_NAVIGATEUR_REQUIS=1` fait échouer les six tests Django qui pilotent
  Chromium (`*_js.py`) quand Node, Playwright, axe-core ou Chromium manquent, au lieu de les ignorer
  (`core/tests/navigateur.py`, COD-02). Guide développeur : section « Modèle des droits » (profils, calcul des droits,
  revérifications par page, « Voir comme », tests garants), guide rangé par sujet, notes par version en annexe
  (`docs/developpeur/notes-par-version.md`) (COD-03). Fiche de correspondance des modules de sécurité avec Activités
  Seniors et règle « vérifier chaque correctif de sécurité dans les deux dépôts »
  (`docs/securite/correspondance-activites-seniors.md`) (COD-04).
- Règle de complexité C901 de ruff, seuil 25, dans `pyproject.toml` : empêche qu'une fonction devienne plus
  complexe que la plus complexe d'aujourd'hui (audit du 21/12/2026, COD-05, partie sans découpage).
- Réglage « Délai minimal avant un rendez-vous réservé en ligne (heures) » dans Réglages → Réservation et rappels
  (audit MET-03). **0 par défaut : aucun délai, comportement inchangé.** Au-delà, les créneaux qui commencent dans
  moins de ce délai ne sont plus proposés aux familles (site public, déplacement et nouveau créneau par le lien
  personnel), et une réservation ou un déplacement envoyés quand même sur un tel créneau sont refusés. Un agent n'y
  est pas soumis. Guide administrateur et guide de configuration à jour.
- **« Recevoir de nouveau mes liens »** (chantier 24, UTI-05) : une famille qui a perdu l'e-mail de confirmation
  saisit son adresse sur `/rendez-vous/mes-liens/` (lien depuis « Bon à savoir » de l'accueil, la page « Ouvrez votre
  lien personnel » et la page « Ce lien n'est plus utilisable »). La tâche planifiée (`run_scheduled`, étape « 0 bis ») cherche, dans la minute,
  les rendez-vous à venir, non anonymisés, dont l'adresse enregistrée est celle saisie (forme normalisée :
  majuscules, espaces et domaine accentué compris ; jamais une variante « +… »). Pour chacun, un e-mail
  `family_link_resent` part à cette adresse avec le lien actif (`core.services.tokens.email_token` : aucun nouveau
  type de jeton, les anciens liens restent valables), et l'historique du rendez-vous le note (« Lien personnel
  renvoyé à la demande de la famille »). Une réservation en attente reçoit de nouveau sa demande de confirmation,
  dans la limite des nouveaux envois existante. Rien ne part pour un rendez-vous dont un agent a révoqué les liens.
  Service : `core/services/link_resend.py` ; vue : `personal/views_links.py`.

### Modifié

- **Fermetures et créneaux ponctuels** (RGP-13) : supprimés par la purge de nuit quand ils sont terminés depuis la
  durée de conservation des données personnelles (comme les créneaux personnels). Le taux de remplissage d'une
  période plus ancienne n'en tient plus compte. L'aide du motif dit : « N'indiquez pas la raison d'une absence
  (santé, vie privée). »
- **Lien personnel** (RGP-15) : nouveau réglage « Validité du lien personnel après le rendez-vous (jours) »
  (Réglages → Conservation des données). Vide par défaut : le lien vaut jusqu'à l'anonymisation, comme avant.
- La grille de l'agenda et la page d'une journée ne dessinent plus les rendez-vous anonymisés (ils n'ont plus de
  date réelle) ; les rapports les comptent toujours, au mois : un rapport par jour ou par semaine sur une période
  anonymisée les met tous au 1er du mois.
- Pour les développeurs (RGP-09) : `core.journal_droits.RightsJournal` inscrit au journal de sécurité chaque compte
  dont une migration change les droits (`rights_migration`), à employer dans toute future migration de droits
  (`docs/reprise-developpeur.md`, §4).
- Supervision et relecture du journal de sécurité (audit EXP-09) : `docs/exploitation/supervision.md` ajoute les
  contrôles de sécurité n° 9 à 12 (dont les trois alertes du journal du système à régler par la DSI), les alertes
  par e-mail (§4.2) et une consigne de relecture par rôle (§8.4 : administrateur fonctionnel chaque jour ouvré, RSSI
  chaque mois), à valider par le RSSI avant l'ouverture. `incident.md` §0 : contacts et réglages de supervision « à
  remplir par la DSI » ; §5 : conduite à tenir sur alerte. Mêmes consignes dans le dossier d'exploitation (source de
  la procédure Word, à régénérer). `installation.md` et `configuration.md` : nouvelles variables.
- Retour arrière vers une version sans `resco-alerte@.service` (1.4.2 et avant) : l'unité est retirée au lieu
  d'arrêter `rollback.sh` ; la désinstallation ne passe plus de gabarit d'unité à `systemctl`.
- Page « Accessibilité » : « Contenus non accessibles » a sa propre rubrique ; environnement de test, outils et
  pages vérifiées s'affichent en listes (une ligne saisie = un élément). Le champ « Résultats de l'audit » ne porte
  plus la liste des contenus non accessibles, qui a son champ. Aide du plan d'action : s'il est publié sur la page
  du schéma, indiquer la même adresse.
- SRV-13 : les mises à jour remplacent aussi le fichier du site nginx (`/etc/nginx/sites-available/resco` : TLS,
  ports, redirection) s'il n'a pas été adapté à la main, en gardant le nom du site, le chemin du certificat (DSI ou
  Let's Encrypt) et les adresses du relais ; l'ancien est gardé à côté (`resco.avant-<version>`). Un site adapté est
  conservé, et le nouveau modèle, déjà rempli de ces valeurs, déposé à côté (`resco.nouveau`). Si nginx refuse la
  nouvelle configuration, les anciens fichiers sont remis (mise à jour, et désormais réinstallation par `install.sh`). Empreintes des modèles
  `resco.conf` et `resco-frontal.conf` ajoutées à `deploy/nginx/modeles-livres.sha256`.
- Documentation des risques de la chaîne logicielle : `ldap3` sans version stable depuis 2021, décision attendue
  (`docs/securite/mesures.md`, §5 point 29, CHA-07) ; bibliothèques natives embarquées par `psycopg-binary` hors des
  mises à jour de Debian, règle de livraison et variante préparée avec la libpq du système, non appliquée
  (`docs/exploitation/mise-a-jour.md`, §8 ; `THIRD-PARTY-NOTICES.md`, §11 point 1 ; CHA-08).
- **Export complet réellement complet** (constat EXP-07 de l'audit du 21/12/2026) : **`format_version` passe à 3**.
  Cinq listes ajoutées à la fin du JSON et cinq fichiers CSV : profils de droits (`profiles`,
  `profils-de-droits.csv`), textes du site modifiés (`site_texts`, `textes-du-site.csv`), adresses et domaines
  bloqués (`blocked_emails`, `adresses-bloquees.csv` : adresses e-mail), demandes des familles en attente ou traitées
  (`family_requests`, `demandes-des-familles.csv`) et demandes RGPD traitées (`privacy_requests`,
  `demandes-rgpd-traitees.csv`) ; profil de chaque compte (`profile_id`, dernière colonne de `comptes-agents.csv`).
  Rien n'est renommé ni retiré. Les tables jamais exportées sont nommées une à une, avec leur raison, dans
  `reports/EXPORT.md` (dont le journal des consultations et les annulations en masse) ; un test échoue pour toute
  table ajoutée sans être rangée (`reports/tests/test_export_complet.py`). La page « Export complet » le dit ; le
  journal des consultations note en plus le nombre d'adresses bloquées exportées (comme la page de la liste de
  blocage). Un outil qui lit l'export et vérifie `format_version == 2` est à adapter. **À faire valider par le DPO**
  avant publication : l'export contient désormais les adresses bloquées et les précisions écrites par les familles
  (registre des activités de traitement non modifié ici).
- **Désinstallation : les sauvegardes du serveur sont gardées par défaut** (constat EXP-11) :
  `deploy/desinstaller.sh` ne supprime plus `/var/backups/resco` sans l'option **`--supprimer-sauvegardes`** et une
  seconde confirmation (taper `SUPPRIMER LES SAUVEGARDES` ; toute autre réponse annule tout). Avec cette option, il
  rappelle la date de la dernière copie hors du serveur et propose d'en faire d'abord une copie chiffrée
  (`resco-copie-hors-serveur --pour root`). Sauvegardes gardées : annoncées avant et après, avec la date à laquelle
  la plus ancienne atteint la durée de conservation annoncée aux familles ; relancé, le script les signale et les
  supprime sur demande. `--garder-sauvegardes` reste accepté (sans effet : c'est le défaut). La réinstallation
  (`deploy/install.sh`) rend les sauvegardes gardées à l'utilisateur `resco`, pour que la sauvegarde horaire, la
  purge par âge et la restauration les reprennent (restaurer l'une d'elles demande aussi les clés de la copie hors du
  serveur). Guides : `docs/exploitation/desinstallation.md`, `repartir-de-zero.md`, `dossier-exploitation.md` (B1,
  B7). **À faire valider par le DPO** avant publication : sans réinstallation, plus rien ne purge les sauvegardes
  gardées (le script donne la date limite, mais la suppression est à faire à la main), alors que la page
  « Confidentialité » annonce leur effacement au bout de 35 jours au plus et que le registre (§8) dit que la
  désinstallation les efface. Une archive de 0.7.0-rc5 à 1.4.2 les supprime encore par défaut.
- **Agenda sur ordinateur** : avec la hauteur « Normale », une semaine de rendez-vous ou de créneaux courts (moins de
  25 minutes) n'est plus agrandie à la souris ; elle ne l'est plus qu'au doigt (écran tactile). Les rendez-vous
  courts sont dessinés en version compacte (heure, statut et nom), leur détail dans la bulle au survol, au clic et au focus clavier. La
  barre, la ligne des compteurs et les en-têtes des jours prennent moins de hauteur à la souris : la grille commence
  plus haut et la semaine se lit à l'arrivée. Le choix s'appelle désormais « Normale, agrandie au doigt les semaines
  de créneaux courts » (même valeur enregistrée) ; aides et guides professeur et gestionnaire mis à jour.
- **Taille du texte de l'espace agents** : texte courant et tableaux à 15 px, boutons, onglets et menus à 14 px au
  moins ; 12 à 13 px seulement pour le secondaire (étiquettes, compteurs, mentions). Les pages des familles ne
  changent pas.
- Tests (`RESCO_ENV=test`) : la console n'affiche plus que les messages ERROR, pour que les échecs ressortent du
  résultat ; les journaux gardent leur niveau et restent vérifiables (audit, COD-08). Aucun effet en production.
- Commentaires de l'agenda (`staff/views.py`) : le fonctionnement actuel au lieu de l'historique des versions
  (audit, COD-06).
- Moins de requêtes répétées (audit MET-06) : la page « E-mails » lit une fois pour toute la page ce qui dit si un
  message ne partira plus (professeur destinataire, départ, domaines, messages plus récents) ; le rapport
  « Remplissage » lit horaires, ouvertures et fermetures, rendez-vous de tous les professeurs en trois requêtes ;
  la liste des inscrits de « Demandes des familles » est regroupée par la base (une ligne par famille et par élève)
  au lieu de lire chaque rendez-vous. Mêmes résultats affichés.
- Écrans et mots de l'espace agents (audit du 21/12/2026, chantier 23 ; `core 0049`, libellés
  seulement).
  - Page Profils : « Aucun accès » au lieu de « none » pour les disponibilités d'un profil sans agenda (DPO) ; un
    essai échoue si une valeur possible d'un réglage n'a pas de libellé (DES-03).
  - La note sous le menu de gauche décrit le profil réel (agendas, disponibilités, éléments de l'administration),
    plus l'ancien rôle ; l'état vide de « À traiter » cite les tâches que les droits permettent (DES-04).
  - « Annuler » est réservé à l'annulation d'un rendez-vous ou d'un envoi : on quitte un formulaire par « Revenir
    sans enregistrer », une fenêtre par « Fermer » (DES-05).
  - Réservations : les listes des filtres gardent au moins 13 em (libellés non coupés à 1440 px) ; tri « Plus ancien
    d'abord » / « Plus récent d'abord » ; plus de second titre « Les réservations » (DES-06, DES-07).
  - Une seule formule de résumé d'erreurs partout, familles comprises : « Le formulaire contient N erreur(s) » ;
    le lien « Réserver » de l'en-tête des agents devient « Voir le site public », dans « Mon compte » (DES-07).
  - Fiche d'un rendez-vous : actions sous le titre, libellés et valeurs sur 40 rem au plus, historique en dernier
    (DES-10).
  - Lien personnel : bouton direct « Envoyer un nouveau lien à la famille » sur la fiche (l'ancien lien est
    désactivé) ; « Désactiver le lien sans en envoyer » en action secondaire ; la page cite « la famille a perdu son
    e-mail ». Mêmes droits, même version, même limite de débit (UTI-02).
  - « Créer un compte » : « (facultatif) » disparaît du professeur associé avec un profil Professeur ; lien
    « Nouveau professeur ? Ajoutez-le dans Professeurs » et phrase dans le message d'erreur (UTI-03).
  - Mots : « Venu » au lieu de « Honoré » (bouton de présence, filtres, rapports), « rendez-vous » au lieu de
    « RDV », « Désactiver » au lieu de « Révoquer », sigle DPO développé, « anonymiser » et « domaine » expliqués,
    « part dans quelques minutes » au lieu de « mise en file d'envoi » ; familles : plus de « cookies » ni de
    « révoqué », « Rouvrez le lien de votre e-mail » puis les coordonnées du conservatoire (UTI-04).
  - Téléphone : les rubriques du menu des agents passent à la ligne au lieu d'être coupées ; dans l'agenda, les
    boutons d'action passent sous la liste des jours (UTI-06). Recouvrement avec le chantier 19 (ACC-03, en-tête à
    200 %) : ce chantier ne touche ni l'en-tête ni sa taille de texte.
  - Guides (administrateur, gestionnaire, professeur) mis à jour.

### Corrigé

- **Demande en attente** (RGP-08) : la purge de nuit n'anonymise plus un rendez-vous dont une demande de la famille
  attend d'être traitée (elle la supprimait sans réponse), ni les autres rendez-vous de la même adresse (la demande
  vise toute la fiche) ; elle les reprend après le traitement. « À traiter » le signale.
- **Mention sous le formulaire de réservation** (RGP-11) : elle nomme le responsable du traitement réglé
  (« Montluçon Communauté » au départ), plus le nom de l'établissement.
- **Commande `erase_personal_data`** (RGP-12) : `--dossier` obligatoire ; elle crée le même reçu que la page de
  l'administration et affiche les références d'origine à garder pour refaire l'effacement après une restauration.
- Documentation de `RESCO_LINK_KEY` (`configuration.md`, `reprise-developpeur.md`, `mesures.md`, audit AUT-05) : la
  changer ne coupe pas les liens déjà envoyés (un lien est reconnu par l'empreinte gardée en base) ; elle casse les
  liens des e-mails suivants tant qu'ils ne sont pas réémis. Pour couper un lien : « Désactiver le lien sans en envoyer », ou
  réémettre (`tokens.issue_link`, commande `reissue_links`).
- Changer `RESCO_SECRET_KEY` ne casse pas les liens des futurs e-mails quand `RESCO_LINK_KEY` est renseignée (toute
  installation par `install.sh`) : fiche d'incident, `configuration.md` et commentaires d'`install.sh` corrigés
  (AUT-12).
- `installation.md` §11 et `sauvegarde-restauration.md` §4 : `/etc/resco` va vers un stockage distinct de celui des
  sauvegardes de la base (AUT-13).
- **E-mails en double avec un relais lent** (MET-04) : délai d'attente SMTP porté de 20 à 60 s ; au premier délai
  dépassé, l'envoi s'arrête et la file est suspendue 5 minutes (les messages réservés mais pas encore essayés sont
  rendus sans compter de tentative ; le message en cours, peut-être déjà remis, attend 15 minutes et le dit dans la
  page « E-mails ») ; plus aucun message n'est commencé après 3 minutes d'envoi, pour tenir dans la
  durée maximale de la tâche (`TimeoutStartSec=15min`) ; un refus définitif du destinataire (codes étendus 5.1.1,
  5.1.2, 5.1.3, 5.1.6, 5.1.10, 5.2.1) met aussitôt le message « en échec » au lieu de 8 essais. Les autres refus 5xx
  (sans code étendu, expéditeur ou relais refusé : souvent un réglage qui toucherait toute la file) restent retentés.
- **Contrôles en base** (MET-05) : durée habituelle d'un professeur entre 5 et 240 minutes, statut d'un rendez-vous
  et d'un e-mail parmi les valeurs permises, jour de la semaine ≤ 6, heure du récapitulatif ≤ 23. Garde-fou dans le
  calcul des créneaux : une durée nulle ne fait plus tourner la boucle sans fin.
- Page « Profils » : le cadre du tableau a son propre nom (sa légende), distinct de celui de la section, et les
  actions Modifier, Copier, Voir comme font 24 px de haut au moins (cible au doigt).
- Liste de la cloche des rappels, jusqu'à 1000 px de large : elle s'ouvre sous l'en-tête, contre son bord droit ; elle
  ne laisse plus du lien « Rapports » qu'une bande trop étroite pour le doigt.
- Scénarios de bout en bout à jour de la version 1.4.2 : `e2e/agenda-tablette.cjs` attend « Un professeur » dans
  « Ajouter ou modifier » pour qui peut en ajouter ; `e2e/csp.cjs` lit l'échelle de l'agenda choisie par l'agent ;
  axe-core est trouvé comme tout module Node. Les dix scénarios passent en local.
- Code : `core` n'importe plus aucun autre module (`erasure_queryset` déplacée dans `core/services/erasure.py`,
  toujours importable depuis `notifications.services`) ; un test le vérifie.
- **Nom lu des cases de l'agenda** (lecteurs d'écran, commande vocale) : il commence par le texte visible de la
  case, dans le même ordre, puis donne les précisions (statut complet, priorité, informations masquées, actions
  possibles) ; plus d'`aria-label` qui remplaçait le texte visible. Même chose dans la vue Liste.
- **Texte agrandi à 200 %** : l'en-tête passe à la ligne au lieu de déborder, le nom de l'agent n'est plus coupé ;
  les cases de l'agenda s'allongent au lieu de rogner leur texte, le nom de l'élève passe à la ligne (plus de points
  de suspension) ; la grille suit la taille du texte.
- Menus « Ajouter ou modifier » et « Plus d'actions » : la liste s'aligne exactement sur le bord droit de son bouton
  (un arrondi la décalait d'un demi-pixel).
- Formulaires des familles (réservation, annulation, demande sur les données, recherche par date du lien
  personnel) : attribut `novalidate`, toutes les erreurs passent par le résumé du site au lieu des bulles du
  navigateur ; dans ce résumé, la puce reste sur la première ligne d'un message long (DES-08).
- Formulaire de réservation : l'encart « Professeur choisi » est remplacé par le lien « Changer de professeur » ;
  « Votre créneau » en haut et un récapitulatif court près du bouton ; l'instrument de la discipline du professeur
  est présélectionné quand il figure dans la liste (DES-09).
- Logo « Montluçon » à 11 px au moins ; liens du pied de page et des licences (« Composants tiers ») avec une zone de
  clic de 44 px de haut ; étiquettes des cases (« Personnaliser mon agenda ») de 24 px de haut au moins (DES-11).
- Parcours public : textes d'information à 0,875 rem au moins, consignes et aides des champs à 1 rem ; aides des
  champs et pied de page des pages du lien personnel aussi (ACC-04).
- Lecteurs d'écran : phrase de l'astérisque lue correctement ; récapitulatif de la réservation en liste de
  définitions ; cadre du tableau de la page Profils nommé autrement que sa section ; cadre du tableau de l'aperçu
  d'une fermeture atteignable au clavier, nommé (ACC-05).

### Sécurité

- **Anonymisation** (RGP-06) : un rendez-vous anonymisé ne garde plus sa référence (remplacée par une valeur
  aléatoire qui commence par « 0 »), ni son heure (début ramené au premier jour du mois, durée gardée ; annulation et
  confirmation au mois ; création, modification et anonymisation au jour), ni son historique (réduit à la ligne
  « anonymisé », plus la dernière annulation et l'expiration, sans nom ni valeur, pour les rapports). Le jour de
  l'anonymisation est lui aussi ramené au mois (il redonnait le jour du rendez-vous). Le lien « remplacé par un élève
  prioritaire » est rompu dans les deux sens et la référence d'origine effacée de l'historique de l'autre rendez-vous ;
  la clé anti-double envoi, les rappels d'agenda des agents, et le numéro du rendez-vous et l'adresse IP des actions
  de la famille au journal de sécurité sont effacés. Effacement d'un rendez-vous à venir : la référence change tout
  de suite, les dates restent exactes 24 h pour que le récapitulatif du professeur dise l'annulation. Les rendez-vous
  anonymisés par une version antérieure sont repris une fois par la purge de nuit. Le reçu et la commande gardent la
  référence d'origine.
- **Demandes des familles** (RGP-10) : l'alerte part à tout compte actif qui peut les traiter (« Données
  personnelles » en Modification et toutes les coordonnées : le DPO, plus seulement les administrateurs).
- Alertes de sécurité par e-mail (audit EXP-04) : rafale d'échecs de connexion (10 échecs sur au moins 3 comptes en
  10 minutes, hors pannes de l'annuaire et connexion Microsoft : seule parade à l'essai d'un mot de passe courant sur
  beaucoup de comptes locaux), blocage d'un compte administrateur (une fois par heure et par compte), `mfa_reset`,
  invitation ou réactivation d'un compte administrateur ou DPO, changement de droits ou de profil qui donne le rôle
  administrateur ou les droits du DPO, `preview_started`, `export_all`, `admin_created`, désactivation de la
  confirmation des réservations par e-mail. Un e-mail sans donnée de famille est mis en file pour les administrateurs
  actifs et les adresses de `RESCO_SECURITY_ALERT_EMAILS` (vide par défaut) ; l'administration ne peut pas l'annuler.
  Plafond `RESCO_SECURITY_ALERT_MAX_PER_HOUR` (20) par heure, compté à part pour ce qu'une personne non connectée peut
  provoquer, pour qu'elle ne fasse pas taire les autres alertes. Une alerte en panne ne fait jamais échouer l'action
  journalisée (point de sauvegarde de la transaction) et reste comptée. Lignes `security_alert …` au journal du
  système.
- **Agent limité à certains agendas** (« Ces agendas seulement », audit du 21/12/2026, DRO-01) : dans
  l'administration, il ne voit et ne traite plus que ce qui relève de ses agendas. Page « E-mails » (liste, détail,
  renvoi, annulation, « Tout renvoyer », compteurs de « À traiter ») : messages des rendez-vous et des professeurs de
  ses agendas, jamais ceux des comptes d'agents. Fiches des professeurs (liste, modification, retrait, suppression) et
  comptes (liste, fiche) : son périmètre seulement, 404 au-delà. Blocage des adresses d'une annulation en masse : refusé
  si un rendez-vous de l'opération sort de son périmètre, comme la page de résultat. L'ordre des professeurs demande
  « Tous les agendas ». Un professeur qu'il ajoute entre dans son périmètre. Un compte caché ne peut pas non plus être
  géré par l'adresse directe. Profil sans rendez-vous : son périmètre est celui de ses agendas choisis. Rien ne change
  pour l'administrateur ni pour un agent « Tous les agendas ».
- **Connexion par l'annuaire** (audit du 21/12/2026, AUT-01 et AUT-07) : un compte de l'annuaire donne son code (ou un
  code de secours) sur la page de connexion, avec son mot de passe de session, dans le même envoi. Le code est vérifié
  **avant** tout échange avec l'annuaire : sans le téléphone de l'agent, on ne peut plus essayer son mot de passe
  Windows depuis Internet ni faire suspendre son accès (limite n° 38 levée). Code absent ou faux : message unique,
  aucun échange, un code faux compte comme un échec de code. Un code (ou un code de secours) est consommé dès qu'il
  fait partir un mot de passe : il ne permet qu'un seul essai auprès de l'annuaire. Les refus sans échange avec
  l'annuaire (bail en cours, suspension) calculent aussi l'empreinte factice : le temps de réponse ne dit plus rien de
  l'état du compte. Le champ « Code de double authentification » n'apparaît que si la connexion par l'annuaire est
  activée ; un compte local peut le laisser vide (son code est demandé à l'étape suivante, comme avant) ou le remplir
  (connexion en un envoi).
- **Mots de passe des agents** (constat d'audit AUT-02) : refus des mots de passe d'une liste française (Richelieu,
  CC BY 4.0) et des 100 000 mots de passe divulgués les plus fréquents (liste du NCSC, copie de SecLists), livrées
  hors ligne dans `accounts/data/` (mentions : THIRD-PARTY-NOTICES.md §7.5) ; refus des mots du site (application,
  établissement, service, responsable du traitement), des suites de clavier et des répétitions, et de tout mot de
  passe qui CONTIENT le prénom, le nom ou la partie locale de l'adresse e-mail. Les mots de passe déjà enregistrés ne
  sont pas touchés : la règle s'applique au prochain changement.
- **Compteurs de connexion par adresse IP** (AUT-03) : seuls les échecs comptent (un essai réussi est rendu), un
  appareil reconnu pour le compte saisi n'est pas compté, une adresse qui atteint la limite est inscrite au journal
  (`ip_limit_reached`) et signalée par `/sante`. nginx : zone `resco_connexion` relevée de 10 à 30 envois par minute
  (rafale de 20). Pas de liste d'adresses de la mairie ni de filtrage par réseau.
- **Changement de téléphone et nouveaux codes de secours** (AUT-08) : les autres sessions de l'agent sont fermées ;
  l'e-mail d'information le dit.
- **Liens envoyés aux agents** (AUT-09) : réinitialisation du mot de passe valable 1 heure (3 jours avant),
  activation du téléphone 24 heures, invitation 3 jours ; chaque sorte de lien a son propre jeton. Les liens de
  réinitialisation et d'activation du téléphone envoyés avant la mise à jour ne fonctionnent plus (en demander un
  nouveau) ; les invitations envoyées avant restent valables.
- **Compte préparé sur le serveur** (AUT-10) : avec `createadmin` ou `resetmfa --mot-de-passe-suffit`, le mot de
  passe seul suffit pour enregistrer le téléphone pendant 24 heures (7 et 3 jours avant) ; la période se ferme à la
  première connexion complète, est inscrite au journal (`password_enrollment_opened`) et comptée par `/sante`.
- **Cookies** (AUT-11) : en production et en recette, `__Host-resco_session` et `__Host-resco_csrf`. **Les agents
  devront se reconnecter une fois** après la mise à jour (l'ancienne session n'est plus lue) ; un formulaire resté
  ouvert pendant la mise à jour affiche « Formulaire expiré ».
- **Adresse e-mail d'un agent changée par un tiers** (DRO-02) : avis à l'ancienne adresse (date, auteur, nouvelle
  adresse masquée) ; alerte aux administrateurs (e-mail et journal, `email_change_then_reset`) si un lien de mot de
  passe, d'invitation ou d'activation part, ou si la double authentification est réinitialisée, dans les 24 heures ;
  blocage facultatif de ces envois pour tout autre qu'un administrateur.
- **Fiche d'incident** (`docs/exploitation/incident.md`, §6.3) : la ligne « Fuite de la clé secrète » dit d'abord que
  cette clé suffit à elle seule à lire les réservations en ligne et à détourner l'adresse d'une réservation non
  confirmée (page « merci » de la version intégrée) : la changer tout de suite, examiner les événements
  `public_email_corrected`, ne jamais la mettre dans `RESCO_SECRET_KEY_FALLBACKS` ; liste complète des effets du
  changement (AUT-06). Nouvelle ligne « Fuite de `/etc/resco/resco.env` » : changer `RESCO_LINK_KEY`, puis révoquer
  et réémettre les liens (`reissue_links`) ; changer la clé sans révoquer ne coupe aucun lien déjà calculé (AUT-04).
- **Copies hors du serveur** (`resco-copie-hors-serveur`, audit AUT-13 et EXP-12) : deux phrases de passe
  différentes, l'une pour les clés, l'autre pour la sauvegarde de la base, à garder par deux personnes différentes
  (deux phrases identiques sont refusées) ; chiffrement avec contrôle d'intégrité (`gpg`, AES-256 : un fichier modifié,
  tronqué ou remplacé par un fichier non chiffré est refusé à l'ouverture, rien n'est extrait ; la ligne d'état de
  gpg est vérifiée). Les phrases ne passent plus dans l'environnement de la sauvegarde lancée sous le compte `resco`. Les copies de l'ancien format (openssl) s'ouvrent encore,
  avec un avertissement. Rangement proposé : coffre de la mairie et un second site de la collectivité, à faire valider
  par le délégué à la protection des données (au lieu du domicile du responsable). Pour un script :
  `RESCO_COPIE_PHRASE_CLES` et `RESCO_COPIE_PHRASE_BASE` (`RESCO_COPIE_PHRASE` ne sert plus qu'à `--ouvrir`).
Corrections de l'audit du 21/12/2026, chantier 11 (durcissement du serveur).
- INJ-01 : en production et en recette, l'application refuse de démarrer si `RESCO_DEBUG` vaut vrai
  (`ImproperlyConfigured`, comme pour une clé secrète absente) ; `deploy/upgrade.sh` lance `manage.py check --deploy`
  sur la nouvelle version avant de la mettre en service, et s'arrête, sans rien modifier, si `resco.env` donne à
  `RESCO_ENV` une autre valeur que production (ou rien) ou recette.
- SRV-06 : l'espace de gestion (`/gestion/…`, connexion comprise, ainsi que `/couleurs-professeurs.css`, chargée par
  l'agenda avec l'adresse de la page en « referrer ») n'écrit plus au journal d'erreurs de nginx que le niveau « crit » : les recherches des agents (nom d'élève, adresse e-mail) n'y sont plus citées en clair quand
  l'application est lente ou arrêtée. Une panne reste visible dans le journal d'accès (paramètres masqués), dans celui
  de gunicorn et par les pages publiques.
- SRV-07 : `resco-copie-hors-serveur` (lancé en root) n'écrit plus rien dans le dossier des sauvegardes, qui appartient
  au compte de l'application : témoin de la dernière copie et empreinte manquante sont écrits avec les droits de ce
  compte, par un fichier temporaire renommé (un lien symbolique posé à ce nom est remplacé, jamais suivi) ; la copie en
  attente est notée dans `/etc/resco`, et `--fait` ne supprime qu'un dossier de dépôt créé par root ; une sauvegarde
  annoncée hors du dossier des sauvegardes est ignorée, et l'empreinte manquante est calculée avec les droits du compte.
  `rendevo-fiche-infos.sh` ne lit plus le témoin s'il est un lien symbolique.
- SRV-08 : `server_tokens off` au niveau « http » (`resco-http.inc`) : le port 80 (redirection) ne donne plus la
  version de nginx ni le nom du système.
- SRV-09 : la limitation de débit de nginx regroupe toutes les adresses IPv6 d'un même bloc /64, y compris quand
  nginx écrit le préfixe sous forme abrégée (`2001:db8::…`) ; avant, chaque adresse d'un tel bloc avait sa propre limite.
  Une adresse IPv4 écrite à la mode IPv6 (`::ffff:a.b.c.d`) garde sa propre clé.
- SRV-10 : plus de compression gzip des pages de l'application (attaque BREACH : jeton CSRF et texte choisi par le
  visiteur dans la même réponse) ; les fichiers statiques restent compressés.
- SRV-14 : l'assistant refuse pour `RESEAU_ADMIN` et `RESEAU_SUPERVISION` un réseau plus large qu'un /16 (IPv4) ou
  qu'un /32 (IPv6), donc aussi `0.0.0.0/0` et `::/0`, sauf confirmation explicite (« oui » à l'écran, ou
  `RESEAUX_LARGES=oui` dans le fichier de réponses) ; le frontal de la DSI (`FRONTAL`, `install.sh --frontal`) ne
  s'indique plus que par des adresses IP précises, jamais par un réseau. Un site nginx qui croit encore un réseau
  (`set_real_ip_from`) est signalé à chaque mise à jour.
- **Comptes de démonstration en production** (audit du 21/12/2026, CHA-10) : nouveau contrôle `resco.E203` de
  `check --deploy --database default`, une erreur en production pour tout compte actif en `@demo.invalid` (identifiants
  peut-être publics). `deploy/install.sh` et `deploy/upgrade.sh` le lancent avant de basculer vers la nouvelle version
  et s'arrêtent, l'ancienne version restant en service, avec la commande `resco-manage seed_demo --retirer-comptes`.
  Comptes illisibles alors que la table existe : erreur `resco.E204` (refus plutôt que passage sans contrôle). Le bilan
  de l'assistant signale aussi `resco.E203`.
- **Chaîne de construction** (CHA-09) : actions GitHub épinglées par empreinte de commit et images de conteneur par
  empreinte `sha256` (relevées à la source officielle) ; outils de développement générés par pip-compile avec leurs
  empreintes (`requirements-dev.in` → `requirements-dev.txt`, à installer avec `--require-hashes`). Les workflows
  restent lancés à la demande seulement.
- Enquête après incident (audit du 21/12/2026, EXP-10) :
  - journal de sécurité : filtres par compte (événements qui le concernent ou qu'il a faits, comptes supprimés
    compris), par adresse IP (IPv6 : préfixe /64, comme le journal) et par période, choix « Tous les échecs de
    connexion », 200 événements par page ;
  - export CSV des événements filtrés, réservé aux administrateurs (POST avec jeton CSRF, 50 000 lignes et 10 exports
    par heure au plus, cellules de formule neutralisées, jamais mis en cache), noté dans le journal
    (`security_log_exported`, avec les filtres et le nombre de lignes) ;
  - ligne « Échecs de connexion inhabituels » dans « À traiter » (administrateurs) : au moins
    `RESCO_LOGIN_ALERT_FAILURES` échecs (20 par défaut, `0` pour désactiver) en 24 heures, avec le nombre de comptes
    visés et d'adresses IP ; elle reste affichée jusqu'à « Marquer comme vu » (`login_alert_seen`) ;
  - à la connexion, l'agent voit le nombre de tentatives qui ont échoué sur son compte depuis sa dernière connexion ;
  - les pannes de l'annuaire ou du compte Microsoft (injoignable, mal réglé, étape expirée) restent au journal mais ne
    comptent ni pour l'alerte ni pour ce message.
- Journaux (EXP-08) : marche à suivre pour copier le journal système et le journal d'accès nginx vers le collecteur de
  la DSI (`docs/exploitation/supervision.md`, §8.5 ; geste de la DSI). Durées de conservation sur le serveur
  inchangées, à fixer avec le DPO et le RSSI.
- « Recevoir de nouveau mes liens » (UTI-05) : la page répond toujours la même chose, que l'adresse soit connue ou
  non, et fait le même travail dans les deux cas : elle n'enregistre qu'une empreinte HMAC de l'adresse dans une
  file (`LinkResendRequest`), sans lire aucun rendez-vous ; la file est traitée par la tâche planifiée et chaque
  demande supprimée dès qu'elle est traitée. Anti-robot existant, champ piège, jeton CSRF ; 10 demandes par heure
  et par adresse IP, 3 par jour et par adresse e-mail (sans changer la réponse), et au plus un renvoi par
  rendez-vous et par 24 heures (une liste d'adresses ne permet pas d'inonder les familles). L'adresse saisie n'est
  écrite dans aucun journal. Nouveaux événements du journal de sécurité : `personal_links_robot`,
  `personal_links_address_limited`.

### Supprimé

- Maquettes et captures des versions 0.5.0 à 0.7.0-rc3 dans `docs/maquette/` (16 Mo, hors de l'archive
  d'installation) : elles restent dans l'historique git. L'aperçu 0.2.1, origine des tracés d'icônes cités dans
  `THIRD-PARTY-NOTICES.md`, est gardé (audit, COD-06).
- Code mort : `accounts.directory.is_plaintext()` et `accounts.oidc.is_entra()`, qui ne servaient qu'aux tests, et
  le paramètre inutilisé `occurrence_end` de `core.services.series.series_moment()` (audit, COD-09). Aucun
  changement de comportement.

### Mise à jour

Douze migrations, à la suite de `core 0038`, toutes réversibles :

- `core 0039_declaration_accessibilite_mentions_rgaa` : cinq colonnes vides ajoutées aux réglages. Après la mise à jour,
  si la liste des contenus non accessibles avait été collée dans « Résultats de l'audit », la déplacer dans le nouveau
  champ « Contenus non accessibles » (Réglages → « Déclaration d'accessibilité »).
- `core 0040_periode_mot_de_passe_seul_24_heures` (données) : périodes « mot de passe seul » déjà ouvertes ramenées à
  24 heures ; retour arrière sans effet.
- `core 0041_profil_saisie_rendez_vous` : colonne `can_book` des profils, ajoutée si absente et gardée au retour
  arrière, comme en 0037.
- `core 0042_anonymisation_hors_contrainte_de_chevauchement` : la contrainte « jamais deux rendez-vous qui se
  chevauchent » laisse de côté les rendez-vous anonymisés. Au retour arrière, la base garde la nouvelle contrainte
  (l'ancienne ne pourrait plus être posée sur des rendez-vous anonymisés superposés), qui protège tout autant l'ancien
  code. La première purge de nuit après la mise à jour reprend tous les rendez-vous déjà anonymisés (une transaction
  par rendez-vous) : elle peut durer plus longtemps que d'habitude.
- `core 0043_lien_personnel_validite` : réglage `personal_link_days` (vide).
- `core 0044_alerte_echecs_connexion` : nouvelle table des alertes d'échecs de connexion.
- `core 0045_controles_en_base` : contraintes de contrôle. **Si une donnée existante ne respecte pas une règle, la mise
  à jour s'arrête avant toute modification** et indique les identifiants à corriger.
- `core 0046_fermeture_etablissement` : colonne facultative `school_closure`.
- `core 0047_hauteur_normale_agrandie_au_doigt` et `core 0049_libelle_venu_au_lieu_de_honore` : libellés de choix
  seulement (aucune requête SQL).
- `core 0048_delai_minimal_reservation_en_ligne` : une colonne ajoutée aux réglages, 0 par défaut.
- `core 0050_renvoi_des_liens` : nouvelle table `core_linkresendrequest` et nouvelle valeur `link_resent` de
  l'historique des rendez-vous.

À faire ou à savoir sur le serveur :

- La mise à jour s'arrête (sans rien modifier) si la base de production contient encore un compte de démonstration
  actif : `resco-manage seed_demo --retirer-comptes`, puis relancer.
- Nouvelles empreintes des modèles nginx `resco-http.inc` et `resco-locations.inc` dans
  `deploy/nginx/modeles-livres.sha256`.
- Paquet Debian `gpg` ajouté à ceux qu'installent `install.sh` et l'assistant (chiffrement des copies hors du
  serveur). Sur un serveur déjà installé qui utilise `resco-copie-hors-serveur` : `apt-get install gpg` (la commande
  le dit si `gpg` manque).
- Nouveau réglage facultatif `RESCO_LOGIN_ALERT_FAILURES` (`docs/exploitation/configuration.md`).
- Une question la première fois : l'adresse des alertes. Elle est écrite après la sauvegarde ; un retour à la 1.4.2 la
  garde dans `resco.env`, sans effet.

## [1.4.2] - 2026-12-18

> Choix du propriétaire : le DPO n'a pas besoin de l'agenda, des réservations, des rapports ni du journal de
> sécurité. **Une migration de données, réversible** (`core 0038`).

### Modifié

- **Profil sans agenda** : « Rendez-vous des familles » peut être en « Aucun accès » (disponibilités et statistiques
  suivent) pour un profil qui a au moins un élément de l'administration. Ni Agenda ni Réservations dans le menu ;
  /gestion/ mène à l'administration ; les pages de l'agenda répondent 403 (core.middleware.AgendaAccessMiddleware).
- **DPO** : ni agenda, ni réservations, ni rapports ; la fiche d'un inscrit ne renvoie plus vers l'agenda.
- **Journal de sécurité** : administrateur seulement (avant : « Données personnelles » en Lecture).
- L'export complet n'est plus proposé sur « Données et sécurité » qu'à l'administrateur.

### Mise à jour

- Migration `core 0038` (données seulement, réversible). Partie A, étape A5.

## [1.4.1] - 2026-12-18

> Correction demandée après la mise en service de la 1.4.0. **Aucune migration.**

### Corrigé

- **« Voir comme »** suit les droits du profil vu : l'administration de la cible s'affiche (rubriques que son profil
  ouvre : Comptes, Professeurs, Réglages pour un gestionnaire, données personnelles pour un DPO), toujours en
  consultation seule. La 1.4.0 la fermait en dur, ce qui faussait l'aperçu d'un gestionnaire.

### Mise à jour

- Aucune migration, aucune variable nouvelle. Partie A, étape A5.

## [1.4.0] - 2026-12-18

> Cinq profils (Administrateur, Gestionnaire, Professeur, Lecteur, DPO) et l'administration réglable élément par
> élément. **Une migration, réversible** (`core 0037`).

### Ajouté

- **Administration dans les profils** : quatre réglages Aucun accès / Lecture / Modification, « Fiches des
  professeurs », « Comptes des agents », « Réglages du site » et « Données personnelles des familles ». En Lecture,
  la page s'affiche en consultation seule (bandeau, champs grisés, aucun bouton d'envoi) et tout envoi est refusé.
- **Profil DPO** : demandes des familles (effacement, copie, anonymisation), conservation des données, informations
  aux familles, journal des consultations et journal de sécurité ; toutes les coordonnées, rendez-vous en lecture.
  Créé sans compte : seul un administrateur le donne.

### Modifié

- **Gestionnaire** : gère les professeurs (ajout avec son compte, fiche, ordre, retrait, suppression), les comptes des
  agents et les réglages du site, e-mails et adresses bloquées. Il ne touche jamais à un compte d'administrateur ou
  de DPO, ni au sien (consultation seule), et ne donne jamais un profil qui a plus de droits que le sien ni un agenda
  qu'il ne voit pas. Restent à l'administrateur : les profils, les textes du site, la sécurité des connexions,
  « Voir comme », l'export complet et le lien d'un compte existant avec l'annuaire ou Microsoft.
- **Lecteur** : voit aussi les fiches des professeurs (« il voit tout en lecture ») ; il garde la réservation d'un
  créneau libre.
- Les variantes « Gestionnaire (…) » créées par la 1.2.0 sont regroupées sur le profil Gestionnaire, avec toutes les
  coordonnées des familles (choix du propriétaire du 18/12/2026).
- Demandes des familles : réservées au profil qui a « Données personnelles des familles » en Modification et toutes
  les coordonnées (DPO, administrateur).
- « Voir comme » n'ouvre jamais l'administration de la cible (comme en 1.2.0).

### Sécurité

- Donner un profil qui gère les comptes ou les données personnelles demande, comme l'administration, un code de
  double authentification récent. Chaque garde-fou des comptes est revérifié à l'enregistrement, sous verrou.

### Mise à jour

- Migration `core 0037`, réversible : ses quatre colonnes restent en base au retour (sans effet pour la 1.3.0). Voir
  `docs/exploitation/mise-a-jour.md`, « Version 1.4.0 ». Aucune variable nouvelle. Partie A, étape A5.

## [1.3.0] - 2026-12-18

> Mise à jour du serveur en **deux scripts séparés** : l'application seule, ou le système seul. Application
> inchangée par ailleurs. **Aucune migration.**

### Modifié

- **Kit** : la mise à jour sans question `Rendevo-mise-a-jour-automatique-<version>.sh`, qui mettait à jour Debian
  puis Rendevo à la suite, est remplacée par deux scripts indépendants, rangés dans `serveur/` du kit :
  `Rendevo-mise-a-jour-application-<version>.sh` (Rendevo seul, `resco-mise-a-jour --rendevo` ; Debian n'est pas
  touché, le serveur n'est jamais redémarré) et `Rendevo-mise-a-jour-systeme-<version>.sh` (logiciels de Debian
  seuls, `resco-mise-a-jour --debian` ; redémarrage si Debian le demande, sauf `--sans-redemarrage`). On ne pousse
  plus une mise à jour du système pas encore éprouvée en même temps que celle de l'application. Les deux viennent
  du même modèle, `scripts/mise_a_jour_automatique.sh` (`@PARTIE@`), et sont vérifiés par `SHA256SUMS` (six lignes).
- Procédure d'exploitation (Word, partie 1 / A), guides de mise à jour et dossier d'exploitation : étapes A5
  (application) et A6 (système) séparées.

### Mise à jour

- Aucune migration, aucune variable nouvelle. Depuis la 1.2.0 : partie A, étape A5 seulement suffit (l'étape A6
  quand on décide de mettre à jour Debian).

## [1.2.0] - 2026-12-17

> Profils de droits réglables et aperçu « Voir comme ». Compatible avec la 1.1.0 : **aucun compte ne change de
> droits**. **Une migration, réversible** (retour refusé tant qu'un compte a un profil sur mesure, voir ci-dessous).

### Ajouté

- **Profils de droits** (Administration → Comptes → « Profils », qui remplace « Droits de chaque rôle ») : un tableau,
  une colonne par profil ; pour chaque élément, **Lecture** ou **Modification** (ou **Aucun accès** pour les
  statistiques) : rendez-vous des familles, disponibilités (horaires, créneaux, fermetures, durée, créneaux
  personnels), agendas modifiés (tous ceux qu'il voit, ou le sien), annulation en masse, coordonnées des familles
  (aucune, de ses rendez-vous, toutes), statistiques, administration du site. On crée un profil, on en copie un, on
  le modifie (les droits de tous ses comptes changent aussitôt) ou on supprime un profil sans compte. Quatre profils
  de départ redonnent exactement les quatre anciens rôles. Chaque création, modification ou suppression est notée
  au journal de sécurité ; donner plus de droits à un profil qui a des comptes (Lecture → Modification, « Toutes »
  les coordonnées…) demande de confirmer la double authentification. Un compte créé avec la fiche d'un professeur
  reçoit le profil « Professeur » tel que vous l'avez réglé ; un nouveau compte se voit proposer le profil Lecteur.
- **« Voir comme »** : depuis la page Profils (un profil) ou la fiche d'un compte (une personne), l'administrateur
  voit l'espace agents exactement comme elle, en **lecture seule** : bandeau « Aperçu : vous voyez l'outil comme… »
  sur chaque page, bouton « Revenir à mon compte ». Rien ne peut être modifié, téléchargé ni exporté ; les pages
  « Mon compte » sont fermées ; les coordonnées des familles ne s'affichent que si l'administrateur et la personne
  peuvent les voir. Fin automatique après 30 minutes ou à la déconnexion (même pour inactivité). Début et fin notés
  au journal de sécurité, au nom de l'administrateur (les consultations aussi). Garde-fou de la base : pendant
  l'aperçu, seules les lectures passent.

### Modifié

- **Fiche d'un compte** : on y choisit le **profil** (à la place du rôle et du droit aux coordonnées, désormais
  dans le profil). La liste des comptes se filtre par profil ; le nom du profil s'affiche en haut de chaque page.
- Menus de l'espace agents : « Disponibilités » n'apparaît qu'aux profils qui les modifient, « Rapports » qu'aux
  profils qui ont accès aux statistiques.
- Guide de l'administrateur : §2.1 à §2.3 réécrits (profils, « Voir comme »).

### Mise à jour

- Migration `core 0036_profils`, **réversible** : elle crée les profils et donne à chaque compte celui qui lui garde
  exactement ses droits (variante « Gestionnaire (toutes les coordonnées) », etc. quand le droit aux coordonnées
  diffère). Le rôle et le droit aux coordonnées restent recopiés dans chaque compte.
- **Retour arrière vers la 1.1.0** : refusé, sans rien modifier, tant qu'un compte a un profil qui ne correspond pas
  exactement à l'un des quatre rôles (la 1.1.0 lui donnerait les droits de son rôle, parfois plus larges). Donnez
  d'abord à ces comptes l'un des quatre profils de départ ; le message du refus les nomme.
- Aucune variable nouvelle, aucun fichier nginx ni unité systemd à reporter.

## [1.1.0] - 2026-12-17

> Nouveautés compatibles avec la 1.0.0 : administrateur relié à l'annuaire, mode de connexion à l'ajout d'un
> professeur, tableau des droits de chaque rôle. **Une migration, réversible.**

### Ajouté

- **« Ajouter un professeur » propose le mode de connexion du compte** créé avec la fiche, comme « Créer un compte »,
  si l'annuaire ou le compte Microsoft est en service : compte local (invitation pour choisir le mot de passe),
  annuaire de la collectivité (« Adresse dans l'annuaire », facultative si c'est l'e-mail saisi ; le message de
  confirmation donne le nom de l'entrée trouvée ; e-mail d'activation) ou compte Microsoft (« ID d'objet »).
  Auparavant, le compte du professeur était toujours un compte local. Sans annuaire ni Microsoft, rien ne change.
- **Page « Droits de chaque rôle »** (Administration → Comptes ; aussi depuis la fiche d'un compte, sous « Rôle », et
  depuis « Que voulez-vous faire ? ») : pour l'administrateur, le gestionnaire, le professeur et le lecteur, ce que
  chacun peut voir, ajouter, modifier ou supprimer (rendez-vous, coordonnées des familles, disponibilités,
  catégories et rappels, statistiques, administration, son compte), avec le sens de « Agendas vus », « Agendas
  gérés » et « Coordonnées des familles », et les garde-fous. Le même tableau est au §2.2 bis du guide de
  l'administrateur.
- **`rendevo-fiche-infos.sh`** dans la partie `serveur/` du kit (et `scripts/` du dépôt) : relève sur le serveur la
  fiche des valeurs propres à Montluçon (lecture seule, sans aucun mot de passe). `SHA256SUMS` du kit : cinq lignes.

### Modifié

- **Procédure d'exploitation en Word**, modifiable : le kit contient la procédure validée par la DSI,
  `PRJ-RESCO-Procedure-Exploitation-v1.0.docx` (étapes A, C, B, D, E, F), à la place du dossier en PDF.
- **Kit renommé `kit-RESCO-<version>.zip`** (dossier `kit-RESCO-<version>/`), comme demandé par la DSI ; procédure
  Word, guides et scripts mis au nouveau nom.
- **Premier administrateur jamais pré-rempli** : son adresse e-mail et son nom ne sont plus gardés par
  `deploy/desinstaller.sh` (ni lus sur l'installation en place) et ne sont plus proposés entre crochets par
  l'assistant, même s'ils sont dans un fichier gardé par une version précédente ; ils se tapent à chaque installation.
- **Un administrateur peut être relié à l'annuaire ou au compte Microsoft** : à la création du compte, en le reliant
  ensuite, ou en nommant administrateur un compte déjà relié. Règle qui remplace « un administrateur est toujours un
  compte local » : il reste toujours **au moins un administrateur actif en compte local**, le compte de secours si
  l'annuaire ou Microsoft ne répond plus. L'application refuse de relier à l'annuaire, de désactiver ou de changer de
  rôle ce dernier administrateur local, avec le message « Ce compte est le dernier administrateur local actif :
  c'est le compte de secours si l'annuaire ne répond plus. Créez ou activez d'abord un autre administrateur en compte
  local. » Le contrôle `ldap_check` compte toujours les administrateurs locaux (avertissement sous deux).
- Message de la page de connexion quand Microsoft ne répond pas : « Un administrateur en compte local peut toujours
  se connecter. »
- Guides (administrateur, mise à jour simple), dossier d'exploitation 1.2, annuaire, compte Microsoft, incidents,
  mesures de sécurité et registre RGPD : nouvelle règle des administrateurs.

### Mise à jour

- Migration `core 0035_administrateur_annuaire`, **réversible** : elle retire la contrainte de base « administrateur
  = compte local ». Aucune variable nouvelle, aucun fichier nginx ni unité systemd à reporter ; mise à jour par la
  partie A du dossier d'exploitation.
- Retour vers la 1.0.0 sans perte, après avoir repassé en compte local les administrateurs reliés à l'annuaire ou à
  Microsoft (sinon `rollback.sh` refuse le retour à l'essai à blanc, sans rien modifier).

## [1.0.0] - 2026-12-15

> **Première version stable** : la 0.7.0-rc12, éprouvée en service à l'issue de la recette de la DSI, figée comme base
> de référence. **Aucune migration, aucun changement de l'application.** Les versions de recette 0.7.0-rc1 à
> 0.7.0-rc12, décrites ci-dessous, en font toutes partie.

### Modifié

- Numéro de version 1.0.0 (kit `kit-rendevo-1.0.0.zip`, archive `resco-1.0.0.tar.gz`, script
  `Rendevo-mise-a-jour-automatique-1.0.0.sh`).
- Dossier d'exploitation en version 1.0 (validée) ; guides et procédures au numéro 1.0.0.

### Corrigé

- Dossier d'exploitation : emplacement des trois scripts de réglage et de la désinstallation précisé
  (`serveur/resco-<version>` du kit) ; guide d'installation simple : la vérification du kit affiche quatre lignes `OK`.

### Documentation du kit (17/12/2026)

- Dossier d'exploitation 1.1 : nouveau nom du site `planning-des-messagers.montlucon.fr`, à changer une seule fois
  sur le serveur avec `./deploy/regler-ouverture.sh` (étape D4) ; annuaire réglé dès l'installation (étape C7) ;
  réglage du système avec `./deploy/regler-systeme.sh` (étape F6) ; plus de durée annoncée avant le mot de passe de
  l'administrateur. Guide de mise à jour simple : nouveau nom du site.
- Kit `kit-rendevo-1.0.0.zip` refait avec cette documentation : sa partie `serveur/` est celle du 15/12/2026, octet
  pour octet (mêmes empreintes dans `SHA256SUMS`). L'application et la mise à jour ne changent pas.

### Mise à jour

- Depuis la 0.7.0-rc12 : aucune migration, aucune variable nouvelle ; mise à jour par la partie A du dossier
  d'exploitation. Retour vers la 0.7.0-rc12 sans perte. Depuis une version plus ancienne, les notes des versions de
  recette s'appliquent aussi.

## [0.7.0-rc12] - 2026-12-15

> **Douzième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc11, avec un **kit
> rangé en deux parties**. **Aucune migration, aucun changement de l'application.** Elle n'est pas destinée à la
> production tant que la recette n'est pas terminée.

### Modifié

- Kit `kit-rendevo-<version>.zip` rangé en deux parties bien séparées, plus `LISEZMOI.txt` (par où commencer) :
  `serveur/` contient ce qui sert sur le serveur (l'archive d'installation, le script de mise à jour sans question,
  `reponses-modele.conf`, `domaines-email-temporaires.txt`, et un `SHA256SUMS` qui vérifie ces quatre fichiers) ;
  `documentation/` contient ce qui se lit (le dossier d'exploitation en PDF, les guides, et `code-source/` avec
  l'archive des sources à conserver). Les commandes se lancent depuis `/root/kit-rendevo-<version>/serveur`.
- Dossier d'exploitation (version 0.8), guides et procédures : chemins `/root/kit-rendevo-<version>/serveur`, quatre
  lignes `OK` à la vérification du kit, annexe 1 en deux tableaux.
- `deploy/rollback.sh` : le dossier cité pour relancer une mise à jour suit le rangement du kit de la version visée
  (`serveur/` depuis la 0.7.0-rc12, racine du kit avant).

### Corrigé

- Guide de mise à jour simple : les nouveautés de la 0.7.0-rc10 portaient le numéro de la version suivante ; celles
  de la 0.7.0-rc11 manquaient.

### Mise à jour

- Aucune migration, aucune variable nouvelle. `resco-mise-a-jour` et le script de mise à jour sans question trouvent
  le kit dans son nouveau rangement comme dans l'ancien. Retour vers la 0.7.0-rc11 sans perte.

## [0.7.0-rc11] - 2026-12-14

> **Onzième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc10, plus **trois
> scripts de réglage séparés**, pour refaire une partie de l'installation sans relancer l'installation complète.
> **Aucune migration.** Elle n'est pas destinée à la production tant que la recette n'est pas terminée.

### Ajouté

- `deploy/regler-ouverture.sh` : règle seulement l'**ouverture vers l'extérieur** d'un site installé : nom de domaine,
  relais (frontal) de la DSI devant le serveur, réseau d'administration SSH et pare-feu, réseau de la supervision,
  certificat HTTPS. Passer derrière le relais, ou revenir sans relais, réécrit le site nginx d'après le modèle livré
  (l'ancien fichier est gardé à côté, `resco.avant-<date>`) et retire ou remet le refus des noms inconnus ; tout est
  remis comme avant si nginx refuse. Fin : vérifications et informations pour la personne qui gère le relais.
- `deploy/regler-annuaire.sh` : règle seulement la **connexion des agents par l'annuaire** (mêmes questions que
  l'assistant, réglages en place proposés, mot de passe du compte de service jamais affiché), redémarre
  l'application et contrôle la connexion (`ldap_check` et contrôle dans les conditions réelles du service).
- `deploy/regler-systeme.sh` : prépare ou remet en état seulement le **système** (Debian 13, paquets python3,
  python3-venv, postgresql, nginx, curl, openssl, ca-certificates, nftables, iproute2 ; Python 3.13 ; PostgreSQL
  démarré ; heure synchronisée ; mises à jour de sécurité automatiques), puis vérifie tout, y compris, si Rendevo est
  installé, sa base, nginx, l'application et `/sante`. Utilisable avant l'installation.
- Ces trois scripts lancent l'assistant avec la nouvelle option `--partie ouverture|annuaire|systeme` ; chacun a son
  journal (`/root/resco-regler-<partie>-<date>.log`), son récapitulatif à confirmer et accepte `--reponses FICHIER`.
  L'installation complète (`./deploy/assistant.sh`) fait toujours tout en une fois.
- Aux questions de l'assistant, « aucun » efface une valeur proposée entre crochets, là où une réponse vide est
  permise (par exemple : plus de relais de la DSI devant le serveur).

### Sécurité

- Django 5.2.20 (au lieu de 5.2.19) : correctifs de sécurité publiés pour la branche 5.2. Licence inchangée
  (`THIRD-PARTY-NOTICES.md`).

### Corrigé

- `deploy/desinstaller.sh --reglages-seulement` (lecture des réglages en place quand on relance l'assistant) s'arrêtait
  sans rien écrire quand le contrôleur de l'annuaire était trouvé par le DNS (aucune ligne de l'assistant dans
  `/etc/hosts`) : les réglages en place n'étaient alors pas proposés.

### Mise à jour

- Aucune migration, aucune variable nouvelle. Retour vers la 0.7.0-rc10 sans perte (elle revient à Django 5.2.19).

## [0.7.0-rc10] - 2026-12-11

> **Dixième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc9, plus **une seule
> page de connexion** pour les comptes locaux et les comptes de l'annuaire. **Aucune migration.** Elle n'est pas
> destinée à la production tant que la recette n'est pas terminée.

### Modifié

- **Une seule page de connexion** (`/gestion/connexion`) : un agent relié à l'annuaire de la collectivité y saisit son
  adresse et le mot de passe de sa session, puis le code de son téléphone (ou un code de secours) sur la même page du
  code que les comptes locaux. Le mot de passe est vérifié par l'annuaire avant le code, dans la limite du budget
  d'échecs du compte : un compte inconnu, désactivé, bloqué ou pas encore activé est refusé sans aucun échange avec
  l'annuaire, et l'application ne fait jamais verrouiller un compte dans l'annuaire. Tous les refus donnent le message
  unique de la page ; seules une panne de l'annuaire et une erreur de réglage ont leur propre message.
- Les anciennes adresses `/gestion/connexion-annuaire` et `/gestion/connexion-annuaire/secours` renvoient vers la page
  de connexion (adresse de retour gardée). La page d'activation par le lien reçu par e-mail est inchangée.
- E-mail « Votre accès à l'espace agents par l'annuaire », page « Ce lien n'est plus valable », messages de
  l'administration et guides : ils indiquent la page de connexion habituelle.
- Documentation : guides du professeur et de l'administrateur, annuaire, incidents, mise à jour, mesures de sécurité
  (nouvelle limite n° 38) et registre des traitements.

### Supprimé

- Les pages « Connexion avec l'annuaire » et « Connexion avec l'annuaire et un code de secours ».

### Mise à jour

- Aucune migration, aucune variable nouvelle. Retour vers la 0.7.0-rc9 sans perte ; les agents de l'annuaire y
  retrouvent la page à part « Connexion avec l'annuaire ».

## [0.7.0-rc9] - 2026-12-11

> **Neuvième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc8, plus une
> liaison à l'annuaire **sans chiffrement**, possible seulement sur décision de la DSI. **Aucune migration.** Elle
> n'est pas destinée à la production tant que la recette n'est pas terminée.

### Ajouté

- **Connexion par l'annuaire sans chiffrement** (`RESCO_LDAP_TLS=non`, nouvelle variable facultative) : pour un
  contrôleur qui n'a pas de certificat valable, quand la DSI décide de s'en passer. Adresse `ldap://` obligatoire
  (refusée avec `ldaps://`), ni StartTLS ni fichier d'autorité. Le mot de passe du compte de service et celui de
  chaque agent qui se connecte circulent alors **en clair** sur le réseau : l'assistant le dit avant d'enregistrer, et
  `ldap_check` l'affiche en avertissement à chaque passage (code de sortie 2). Un refus du contrôleur qui exige la
  signature LDAP (code 8) est expliqué. Vide (par défaut) : chiffrement vérifié obligatoire, comme avant.
- **Assistant** : nouvelle question « Connexion SANS chiffrement, décidée par la DSI ? » (clé
  `ANNUAIRE_SANS_CHIFFREMENT`), posée seulement avec une adresse `ldap://` ; avec `oui`, le fichier de l'autorité
  n'est pas demandé. Revenir à `ldaps://` vide `RESCO_LDAP_TLS`.
- Documentation : annuaire (§5.3), configuration, installation, dossier d'exploitation, mesures de sécurité
  (limite n° 32) et registre des traitements.

### Mise à jour

- Aucune migration. Retour vers la 0.7.0-rc8 sans perte ; avec `RESCO_LDAP_TLS=non`, la 0.7.0-rc8 ferme toutefois la
  connexion par l'annuaire (elle exige le chiffrement) ; les comptes locaux se connectent toujours.

## [0.7.0-rc8] - 2026-12-11

> **Huitième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc7, plus un mot de
> passe du compte de service de l'annuaire qui peut contenir `$` et `#`. **Aucune migration.** Elle n'est pas
> destinée à la production tant que la recette n'est pas terminée.

### Corrigé

- **Connexion par l'annuaire : mot de passe du compte de service avec `$` ou `#`**. L'assistant et l'application
  refusaient ces deux symboles, alors que le fichier `/etc/resco/resco.env` les garde tels quels : systemd ne remplace
  pas un `$` dans `EnvironmentFile`, et un `#` n'y commence un commentaire qu'en début de ligne. Ils sont maintenant
  acceptés ; seuls `"`, `'`, `\`, un caractère de contrôle et une espace au début ou à la fin restent refusés.
  L'assistant écrit un tel mot de passe sans guillemets et le relit à l'identique (contrôle ajouté aux tests de
  l'assistant). Documentation de l'annuaire, de la configuration et de l'installation mise à jour.

### Mise à jour

- Aucune migration, aucune variable nouvelle. Retour vers la 0.7.0-rc7 sans perte ; avec un mot de passe contenant
  `$` ou `#`, la 0.7.0-rc7 ferme toutefois la connexion par l'annuaire (les comptes locaux se connectent toujours).

## [0.7.0-rc7] - 2026-12-11

> **Septième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc6, plus un agenda
> qui garde sa grille et son menu « Ajouter ou modifier » même vide, et des champs côte à côte enfin alignés.
> **Aucune migration.** Elle n'est pas destinée à la production tant que la recette n'est pas terminée.

### Modifié

- **Agenda : la grille de la semaine reste toujours affichée**, même sans aucun rendez-vous, sans créneau ouvert,
  pour une semaine passée, en lecture seule, et avant le premier professeur. Une courte phrase au-dessus dit seulement
  que la semaine est vide et quoi faire. Avant, une semaine vide passée (ou un site sans professeur) n'affichait qu'un
  grand message, sans grille. Rien ne s'ajoute pour autant à un jour passé.
- **Agenda, menu « Ajouter ou modifier » : nouvelle entrée « Un professeur »** (administrateur seulement), qui ouvre
  la fiche d'un nouveau professeur. Le menu reste donc là même sur un site qui n'a encore aucun professeur, avec aussi
  « Les catégories de l'agenda » ; l'agenda dit « Aucun professeur pour l'instant » et propose de commencer par là.

### Corrigé

- **Champs côte à côte décalés** : quand l'un porte une phrase d'aide et pas son voisin, les deux cases à remplir
  sont maintenant à la même hauteur (libellés alignés en haut, cases en bas). Concernait notamment « Heure de début » /
  « Heure de fin » (horaires habituels), la période et le professeur des Rapports, la barre de filtres des
  Réservations (« Rechercher un élève »), la fiche d'un compte, l'annulation en masse et le journal des
  consultations. Dans les formulaires de l'espace agents, la phrase d'aide est désormais écrite avant la case, comme
  ailleurs dans le site. Le bouton « Enregistrer » de la durée des rendez-vous est aligné sur sa case.

### Mise à jour

- **Aucune migration** : la mise à jour se fait comme d'habitude (`resco-mise-a-jour`, ou `deploy/upgrade.sh`), et le
  retour vers la 0.7.0-rc6 ne perd rien. Il ne faut jamais tout effacer et réinstaller pour mettre à jour.

## [0.7.0-rc6] - 2026-12-11

> **Sixième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc5, plus les
> **textes du site** (pages des familles, e-mails, motifs d'annulation, message d'information), modifiables dans le
> navigateur par les administrateurs qui en ont reçu le droit dans la fiche de leur compte, et « Ajouter un
> professeur » qui relie la fiche à un compte déjà existant. Le numéro change pour que
> la mise à jour s'applique aussi à un serveur qui a déjà une 0.7.0-rc5 : une version n'est jamais remplacée par une
> autre du même numéro. **Une migration, réversible.** Elle n'est pas destinée à la production tant que la recette
> n'est pas terminée.

### Ajouté

- **Textes du site modifiables dans le navigateur** : Administration → Réglages → **Textes du site**. Sans rien
  connaître à l'informatique, un administrateur change un titre ou une phrase des pages des familles (accueil, choix
  du créneau, formulaire, réservation enregistrée, lien personnel, annulation), la formule de politesse, l'objet et la
  phrase principale des e-mails aux familles (confirmation, réservation à confirmer, rappel, déplacement, annulation)
  et la phrase « ne pas répondre ». Chaque texte montre son texte d'origine, se modifie dans un formulaire, s'affiche
  aussitôt (« Voir la page ») et se remet à l'origine d'un clic (« Remettre le texte d'origine »). Les objets et
  phrases des e-mails acceptent `{date}` et `{heure}` ; une variable inconnue est refusée avec la liste de celles
  permises. Chaque modification est notée au journal de sécurité (« Texte du site modifié », avant et après).
- **Droit « Modifier les textes du site »**, en plus du rôle Administrateur : une case de la fiche d'un compte
  d'administrateur (Administration → Comptes), décochée au départ, comme les autres droits. Pour un autre rôle, elle
  est retirée à l'enregistrement. Un administrateur sans ce droit voit, sur la page « Textes du site », comment
  l'obtenir, avec un lien vers sa fiche. Chaque droit donné ou retiré est noté au journal (« Modifier les textes du
  site : non → oui »).
- **Message d'information** en haut de l'accueil et du choix du créneau (fermeture pendant les vacances,
  permanence…), vide au départ : rien ne s'affiche tant qu'il n'est pas rempli. Il se règle dans les textes du site.
- **Motifs d'annulation modifiables** (liste proposée à la famille qui annule) : un motif par ligne, 10 au plus,
  « Autre » toujours proposé en dernier. Une famille qui avait ouvert la page avant une modification et choisi un
  motif retiré entre-temps voit sa liste mise à jour, sans erreur.
- **« Que voulez-vous faire ? »** : nouvelles tâches (changer un titre, une phrase ou un e-mail, les motifs
  d'annulation, le message d'information, modifier les pages Confidentialité et Accessibilité) et un groupe **Aide**
  qui ouvre les guides de l'administrateur, du gestionnaire, du professeur et des familles dans le navigateur.
- Le kit contient le **guide de l'administrateur** (`GUIDE-ADMINISTRATEUR.md`), à remettre à la personne qui fera
  vivre le site.

### Corrigé

- **Ajouter un professeur pour une personne qui a déjà un compte** (même adresse e-mail, par exemple un
  administrateur qui enseigne aussi) : la page refusait l'adresse et renvoyait vers « Comptes », où le rôle
  Professeur demande un professeur… qu'on ne pouvait pas créer sans un nouveau compte. Elle donne maintenant le nom et
  le rôle du compte, et propose la case **« Relier ce professeur à ce compte »** : la fiche est créée et reliée à ce
  compte, sans nouveau compte ni invitation. Un compte Lecteur devient Professeur (avec les choix de la page) ; un
  administrateur ou un gestionnaire garde son rôle et ses droits (un gestionnaire limité à certains agendas reçoit
  celui-ci). Chaque changement est noté au journal (« Professeur associé : aucun → … »). Un compte déjà relié à un
  autre professeur reste refusé.
- **Kit au même numéro que la version en service** : `resco-mise-a-jour` (et le script de mise à jour sans question,
  qui le lance) répondait « déjà à jour » et n'installait rien, même quand le kit contenait un autre code. Il compare
  maintenant le repère de fabrication (ligne `commit=` du fichier `BUILD-INFO`) : un tel kit est refusé, rien n'est
  modifié, et le bilan le dit (`Rendevo : ✗ kit refusé : même numéro que la version en service (…), mais contenu
  différent. Demandez un kit avec un nouveau numéro.`, code 1). `deploy/upgrade.sh` le dit aussi, au lieu de « La
  version … est déjà en service. ». Un kit identique à la version en service reste « déjà à jour ».

### Mise à jour

- **Une migration, réversible** : `core.0034_textes_du_site` (textes modifiés et droit de les modifier, vides au
  départ : le site garde ses textes). Depuis la 0.7.0-rc4, la migration `core.0033_responsable_et_delegue` de la
  0.7.0-rc5 s'applique aussi. Aucune variable, aucun fichier nginx ni unité systemd à reporter.
- **Après la mise à jour**, personne n'a le droit de modifier les textes : un administrateur le donne dans la fiche
  d'un compte (Administration → Comptes, case « Modifier les textes du site »). Rien à faire sur le serveur.
- **Retour arrière vers la 0.7.0-rc5** (`deploy/rollback.sh`) : la migration `0034` est annulée. Les textes modifiés
  et le droit de les modifier sont perdus (le site reprend ses textes d'origine). Aucun rendez-vous n'est touché.
- **Comment mettre à jour** depuis la 0.7.0-rc5 ou la 0.7.0-rc4 : copier `kit-rendevo-0.7.0-rc6.zip` dans `/root`, le
  décompresser, le vérifier (`sha256sum -c SHA256SUMS` répond `OK`), puis `bash
  Rendevo-mise-a-jour-automatique-0.7.0-rc6.sh` dans `/root/kit-rendevo-0.7.0-rc6` (dossier d'exploitation, partie A ;
  guide de mise à jour simple), ou comme avant `resco-mise-a-jour` ou `deploy/upgrade.sh`. La mise à jour garde toutes
  les données : il ne faut jamais tout effacer et réinstaller pour passer à une nouvelle version.

## [0.7.0-rc5] - 2026-12-09

> **Cinquième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc4, plus **la
> désinstallation complète**, pour repartir de zéro sur le même serveur (ou arrêter le service), et **la
> réinstallation avec les réglages gardés** : l'assistant propose les réponses déjà données, seuls les mots de passe
> sont à retaper. **Un seul kit**, `kit-rendevo-0.7.0-rc5.zip`, réunit tout (archives, script de mise à jour, guides,
> **dossier d'exploitation** au format de la DSI en PDF) ; sur le serveur, tout se range dans `/root`. **Une
> migration, réversible.** Elle n'est pas destinée à la production tant que la recette n'est pas terminée.

### Ajouté

- **Désinstallation complète** : `deploy/desinstaller.sh`, lancé en root depuis le dossier de l'archive. Il affiche
  ce qui sera supprimé (nombre de rendez-vous et de comptes d'agents, demandes des familles encore à traiter) et ce
  qui est gardé, puis demande de taper le nom du site : toute autre réponse annule sans rien toucher. Il supprime les
  services (`resco*`, contrôle de l'annuaire compris, et leurs liens d'activation), le site nginx et ses fichiers
  (snippets, refus des noms inconnus, page de maintenance, journaux `resco-*`), la base PostgreSQL et son rôle,
  l'application, les commandes `resco-*` (un vrai fichier posé à leur place par la DSI est laissé), la configuration
  et ses clés, les données, les sauvegardes, les dossiers de travail et journaux de `resco-mise-a-jour`, la ligne du
  contrôleur de l'annuaire dans `/etc/hosts` (les autres lignes restent) et l'utilisateur système ; puis il contrôle
  qu'il ne reste rien. Il garde le certificat (sauf un certificat temporaire, que la réinstallation recrée), la clé de
  confiance des livraisons signées, le pare-feu, l'heure synchronisée, les mises à jour de sécurité automatiques, la
  durée maximale du journal système et les paquets Debian. Une base placée sur un autre serveur n'est jamais
  supprimée (la DSI est prévenue). Options : `--garder-sauvegardes`, `--supprimer-certificat` (Let's Encrypt compris),
  `--ne-rien-garder`. À la fin, rappels : copies hors du serveur, application d'authentification des agents, éléments
  côté DSI, kits et copies encore présents. Il va jusqu'au bout même lancé depuis l'application installée.
- **Réglages gardés** pour la réinstallation, dans `/root/rendevo-reglages-gardes.conf` (lisible par root seulement),
  au format du fichier de réponses de l'assistant, **sans aucun mot de passe ni aucune clé** : nom du site, relais de
  la DSI, réseaux (SSH, supervision), pare-feu, serveurs de temps, mises à jour automatiques, certificat, relais
  d'envoi et expéditeur, annuaire (l'autorité est copiée dans `/root/rendevo-annuaire-ca.pem`), premier
  administrateur, réglages ajoutés à la main dans `resco.env` ; la connexion par le compte Microsoft y est seulement
  notée en commentaire (elle se règle de nouveau avec son secret ; l'assistant affiche ces réglages à la fin de la
  réinstallation).
- **L'assistant reprend les réglages gardés** : chaque question propose la réponse gardée entre crochets (jamais un
  mot de passe) ; le filtre de l'annuaire gardé n'est proposé que si aucun groupe n'est tapé ; les réglages ajoutés à
  la main sont recopiés dans `resco.env` sans remplacer une valeur déjà enregistrée. Le fichier est supprimé à la fin
  d'une installation réussie. Un fichier de réponses peut aussi contenir des lignes `RESCO_…=valeur` (sans secret),
  recopiées de la même façon.
- Guides : `docs/exploitation/desinstallation.md` (ce qui est supprimé et gardé, options, après) et
  `docs/exploitation/repartir-de-zero.md` (tout effacer et réinstaller, pas à pas, pour une personne non
  informaticienne), ajouté au kit sous le nom `GUIDE-TOUT-EFFACER-ET-REINSTALLER.md`.
- Test `scripts/tests/test_desinstaller.sh`, lancé par l'intégration continue (faux serveur dans un dossier de test).
- **Coordonnées du conservatoire demandées par l'assistant** : `Téléphone du conservatoire, affiché aux familles` et
  `E-mail de contact du conservatoire, affiché aux familles`, **déjà remplies** avec les coordonnées publiées sur le
  site du conservatoire (`04 70 02 27 49`, `conservatoire-accueil@agglo-montlucon.fr`) : Entrée les garde, et le
  modèle du fichier de réponses les contient. Elles sont enregistrées par la nouvelle commande `resco-manage contact [--email …] [--telephone …]`
  (mêmes règles que la page Réglages ; sans option, elle affiche les valeurs ; chaque changement est noté au journal,
  « Origine : commande lancée sur le serveur »). La désinstallation les garde pour la réinstallation.
- **Dossier d'exploitation** au format de la charte documentaire de la DSI, dans le kit :
  `DSI_Dossier-Exploitation-Rendevo_v0.1.pdf`. Page de garde (synthèse, historique, principe, mode d'emploi), puis
  des étapes numérotées à suivre dans l'ordre, chacune avec la commande, le résultat attendu et quoi faire en cas de
  problème : mettre à jour sans rien effacer (partie A), tout effacer et réinstaller (B), serveur neuf (C), relais
  Nginx Proxy Manager de la DSI, page à remettre à son administrateur (D), connexion par l'annuaire (E), copie hors du
  serveur et correctifs de Debian (F), tableau « En cas de problème », données personnelles, contenu du kit et
  rangement dans `/root`, commandes du serveur. Il remplace `PROCEDURE-INSTALLATION.pdf`. Source :
  `docs/exploitation/dossier-exploitation.md`, mise en PDF par `scripts/fabriquer_dossier_pdf.sh` (en-tête et pied de
  page de la charte, sommaire numéroté), que `scripts/build_release.sh` appelle : l'option `--procedure-pdf`
  disparaît, `--sans-dossier-pdf` sert à l'intégration continue (pas de pandoc ni de navigateur). Test
  `scripts/tests/test_dossier.sh` : versions, sommaire, contenu du kit, vérification par `SHA256SUMS`, rien à
  déposer hors de `/root`, et chaque message cité existe encore mot pour mot dans les scripts et les écrans.
### Modifié

- **Un seul kit, tout au même endroit** : `kit-rendevo-<version>.zip` remplace le kit d'installation
  (`Rendevo-kit-installation-…zip`), le kit de mise à jour (`Rendevo-mise-a-jour-…zip`) et le script de mise à jour
  remis à part. Il contient un dossier `kit-rendevo-<version>/` : les deux archives, `SHA256SUMS`, le script de mise
  à jour sans question, le dossier d'exploitation, les guides en texte, `reponses-modele.conf`,
  `domaines-email-temporaires.txt` et un `LISEZMOI.txt`. Il se copie dans `/root` et se décompresse dans
  `/root/kit-rendevo-<version>` (`python3 -m zipfile -e … /root`) : rien n'est déposé ailleurs sur le serveur. Le
  dossier d'exploitation, les guides et la procédure ne passent plus par `/home/gestion`, sauf, dans les guides pour
  une personne non informaticienne, quand WinSCP se connecte avec `gestion` (Debian refuse par défaut la connexion
  de root à distance) : le kit est alors rangé dans `/root` dès la première commande.
- **Le kit se vérifie tout seul : plus d'empreinte à recevoir à part** (SMS, téléphone). Une fois le kit
  décompressé, `sha256sum -c SHA256SUMS` répond `OK` pour chaque archive (dossier d'exploitation, étapes A4, B5 et
  C5 ; guides simples ; `LISEZMOI.txt`). Le script de mise à jour sans
  question vérifie toujours l'archive avec l'empreinte écrite en lui, et `resco-mise-a-jour` la vérifie lui aussi
  avec le `SHA256SUMS` du kit, sans question (`Empreinte du kit conforme (fichier SHA256SUMS du kit).`) ; il ne demande
  l'empreinte que pour une archive copiée seule. Cette vérification repère un kit incomplet ou abîmé pendant une
  copie ; la preuve que le kit vient de l'auteur reste la signature (`docs/exploitation/signature.md`).
- **Fin de l'assistant : un bilan court**, `Vérifications réussies : …    Échecs : …`, puis `Installation terminée :`
  avec l'adresse du site et celle de la connexion des agents. Plus de liste « ce qui reste à faire » ni de rappel en
  fin d'installation : on répond aux questions, rien d'autre. Un choix fait aux questions (certificat temporaire,
  essai interne sur une adresse IP, aucun relais d'envoi des e-mails) est une **remarque** (ligne `!`), plus un
  échec ; un ✗ signale une vraie panne. La vérification « Sauvegardes et clés copiées hors du serveur » et la remarque
  sur les domaines autorisés des notifications des professeurs ne sont plus affichées à la fin de l'installation.
  `deploy/install.sh --par-assistant` n'affiche plus sa propre liste de fin au milieu de l'installation.
- **Derrière le relais de la DSI**, le bloc `Informations à donner à la personne qui gère le relais` s'affiche à la
  fin, avec la commande qui le réaffiche (`resco-infos-relais`). Sans relais déclaré, une remarque signale un nom de
  site qui mène à une autre machine que le serveur (relais non déclaré à l'assistant).
- **`/etc/resco/resco.env` lisible d'un coup d'œil** : le modèle ne contient plus de réglages en commentaire, chaque
  réglage courant est une ligne active (`NOM=valeur`, vide = valeur par défaut), regroupés par thème. Relancer
  l'assistant (ou `deploy/install.sh`) remet un fichier existant dans cet ordre **sans changer aucune valeur** (chaque
  valeur est relue avant de remplacer le fichier ; au moindre écart, il est gardé tel quel). Dans l'application, une
  valeur vide vaut désormais la valeur par défaut, comme une ligne absente.
- **Page « Confidentialité »** : elle reprend le texte du délégué à la protection des données de la collectivité.
  Montluçon Communauté est nommée responsable du traitement (nouveau réglage « Responsable du traitement », dans
  Administration → Données et sécurité → Informations aux familles) ; la base légale est l'intérêt légitime du
  responsable de traitement ; les droits s'exercent en contactant le conservatoire (ou depuis le lien personnel). Un **encadré en haut de page** donne
  l'adresse e-mail du délégué, en lien : un clic ouvre la messagerie pour lui écrire. Le contact du délégué vaut
  `dpo@montlucon-communaute.fr` au départ ; la mise à jour le remplit s'il était vide (un contact déjà saisi reste).
  Migration `core.0033_responsable_et_delegue`, réversible.
- Durées de conservation (12 mois pour les données d'un rendez-vous, le journal de sécurité, le journal des
  consultations et les adresses bloquées) : le guide de l'administrateur et le registre RGPD les donnent comme
  retenues par le délégué à la protection des données.
- **Page « Accessibilité »** : sans adresse de schéma pluriannuel ni de plan d'action renseignée, elle dit que la
  collectivité ne les a pas encore publiés (elle annonçait un envoi « sur simple demande » d'un document qui peut ne
  pas exister). L'exemple d'adresse de l'administration devient `https://www.ville.fr/accessibilite`.
- **Plus de `sudo`** dans les messages des scripts ni dans les guides : tout se fait en root (`su -`), et `sudo` n'est
  en général pas installé sur le serveur. `resco-infos-relais` se lance tel quel.
- `resco-mise-a-jour` et le script de mise à jour sans question ne cherchent plus le kit que dans `/root` (plus dans
  `/home`). `resco-copie-hors-serveur` propose `--pour root` (fichiers dans `/root/rendevo-a-copier`) ; `--pour
  <compte>` reste possible. La désinstallation cite un dossier de kit décompressé seul, sans tout son contenu. Après un
  retour arrière, `deploy/rollback.sh` donne la commande depuis `/root/kit-rendevo-<version>/resco-<version>`.

### Corrigé

- **L'assistant relancé sur un serveur déjà installé propose les réglages en place** : nom du site, relais de la DSI, réseaux, pare-feu, serveurs de temps, certificat, relais
  d'envoi des e-mails (adresse, port, identifiant), expéditeur, administrateur ; Entrée garde chacun. Avant, seul le
  nom du site était proposé et tout était à retaper. Les réglages sont lus par `deploy/desinstaller.sh
  --reglages-seulement FICHIER`, qui ne supprime rien.
- **Le mot de passe du relais d'envoi se garde avec Entrée** à la relance (`Entrée = garder celui déjà enregistré`,
  pour le même identifiant) : une réponse vide l'effaçait.
- L'assistant s'arrêtait en erreur quand le certificat de la DSI indiqué était déjà celui de `/etc/ssl/resco` (même
  fichier) : il le laisse maintenant en place et remet ses droits.

### Mise à jour

- **Une migration, réversible** : `core.0033_responsable_et_delegue` (réglage « Responsable du traitement »,
  contact du délégué rempli s'il était vide). Aucune variable, aucun fichier nginx ni unité systemd à reporter. La
  désinstallation ne se lance jamais d'elle-même : rien ne change pour un serveur mis à jour.
- **Retour arrière vers la 0.7.0-rc4** (`deploy/rollback.sh`) : la migration est annulée. Le réglage « Responsable du
  traitement » est perdu ; le contact du délégué garde sa valeur.
- **Comment mettre à jour** depuis la 0.7.0-rc4 : copier `kit-rendevo-0.7.0-rc5.zip` dans `/root`, le décompresser,
  le vérifier (`sha256sum -c SHA256SUMS` répond `OK`), puis `bash Rendevo-mise-a-jour-automatique-0.7.0-rc5.sh` dans
  `/root/kit-rendevo-0.7.0-rc5` (dossier d'exploitation, partie A ; guide de mise à jour simple), ou comme avant
  `resco-mise-a-jour` ou `deploy/upgrade.sh`. Depuis une version plus ancienne, les remarques des versions
  intermédiaires s'appliquent aussi (migrations `0031` et `0032` de la 0.7.0-rc4, notamment).

## [0.7.0-rc4] - 2026-12-09

> **Quatrième version candidate pour la recette interne de la DSI** : tout le contenu de la 0.7.0-rc3, plus
> **la publication derrière le relais de la DSI** (l'installation dit à la personne qui gère Nginx Proxy Manager ce
> qu'elle doit renseigner), **la connexion des agents par l'annuaire réglée depuis l'assistant d'installation**,
> **une fiche par inscrit** dans « Demandes des familles », d'où l'on exporte ou anonymise ses données, et **les
> demandes des familles sur leurs données envoyées depuis leur lien personnel** (copie, correction ou effacement), qui
> arrivent dans l'administration avec le délai de réponse. La page Confidentialité affiche toujours le contact du
> délégué à la protection des données. **Deux migrations réversibles.** Elle n'est pas destinée à la production tant
> que la recette n'est pas terminée.

### Ajouté

- **Informations pour le relais** placé devant le serveur (Nginx Proxy Manager, ou tout autre frontal) : à la fin de
  `deploy/install.sh`, un bloc « Informations à donner à la personne qui gère le relais » donne le nom du site,
  l'adresse IPv4 du serveur sur le réseau interne (toutes s'il en a plusieurs, sans `127.0.0.1` ni les adresses de
  Docker), le protocole et le port à renseigner (`http` et `80` en mode `--frontal`, `https` et `443` sinon). Le port
  est lu dans le site nginx en place et comparé à celui sur lequel nginx écoute vraiment ; un écart est signalé. Derrière
  le relais, le bloc rappelle aussi l'adresse du relais attendue par le serveur et les réglages de NPM ; en mode
  standard, une ligne conseille de réinstaller avec `--frontal <adresse du relais>`.
- Nouvelle commande **`resco-infos-relais`** (`scripts/infos_relais.sh`) : réaffiche ces informations à tout moment,
  sans rien modifier. Fonction commune avec `install.sh` dans `scripts/lib/frontal.sh`.
- `installation.md`, §7 : **réglages côté Nginx Proxy Manager** (`http`, adresse du serveur, port `80`, « Block Common
  Exploits » ; onglet SSL : certificat et « Force SSL », sans « HSTS Enabled », que l'application envoie déjà), rappel
  des trois conditions du frontal, et marche à suivre pour passer derrière le relais une installation déjà faite en
  mode standard (`install.sh` garde le site nginx existant : relancé avec `--frontal`, il ne change pas le mode seul, et
  le signale désormais).
- **Connexion par l'annuaire dans l'assistant d'installation** (`deploy/assistant.sh`), facultative : une question
  « Régler maintenant la connexion des agents par l'annuaire ? » (réponse par défaut : non), puis, si oui, les
  éléments fournis par la DSI : adresse du contrôleur (un nom seul vaut `ldaps://nom:636`), son adresse IPv4 pour
  `/etc/hosts`, fichier de l'autorité de certification (PEM, `.cer` ou `.p7b`, converti), compte de service et son mot
  de passe (jamais affiché), unité d'organisation des agents, groupe d'admission (le filtre Active Directory est
  construit avec lui : comptes actifs, groupes imbriqués, caractères spéciaux du nom codés), attribut de l'adresse
  e-mail, seuil et fenêtre de verrouillage de l'annuaire. Chaque réponse est contrôlée avec les règles de
  l'application : une réponse acceptée ne ferme pas la fonction ensuite. Mêmes clés `ANNUAIRE_…` dans le fichier de
  réponses (`--modele`). L'assistant dépose l'autorité dans `/etc/resco/ldap-ca.pem` (`root:resco`, `0640`), inscrit
  le contrôleur dans `/etc/hosts` (une ligne de la DSI n'est jamais touchée), écrit les neuf variables `RESCO_LDAP_*`
  (`RESCO_LDAP_URI` en dernier), installe les unités du contrôle quotidien sans activer le minuteur, puis vérifie
  avec `ldap_check` et `resco-ldap-check.service`. Il refuse d'ouvrir la fonction si nginx ne masque pas le jeton du
  lien d'activation. Relancé, il propose les valeurs déjà enregistrées et garde le mot de passe si on ne le retape
  pas ; « non » ne change rien. Les rappels de fin disent ce qui reste à faire par des personnes (essai de bout en
  bout, recette avec la DSI, administrateurs locaux, minuteur). Guide : `installation-pas-a-pas.md`, §6.
- **Une fiche par inscrit** (Administration → Données et sécurité → Demandes des familles) : la page commence par la liste de tous les
  inscrits dont les données ne sont pas encore effacées, rangés par nom de l'élève, avec le nombre de rendez-vous et
  la date du prochain (ou du dernier), sans e-mail ni téléphone ; un champ filtre la liste par nom ou prénom. Une fiche
  regroupe les rendez-vous d'une même adresse e-mail (frères et sœurs compris) : élèves et instruments, e-mail,
  téléphones, rendez-vous à venir et historique, date à laquelle tout sera effacé de lui-même. Deux boutons :
  **« Exporter ses données »** (page lisible ou JSON) et **« Anonymiser la fiche »** (ce qui va se passer, dit
  simplement, avec le détail à déplier). Les protections de l'effacement et de l'extrait restent les mêmes (numéro du
  dossier du délégué à la protection des données, code de double authentification récent, aperçu revérifié, reçu, journal de sécurité). L'ouverture
  d'une fiche est notée au journal des consultations ; l'adresse de la page porte le numéro interne d'un rendez-vous,
  jamais l'e-mail ni le nom. La recherche par référence ou par adresse reste possible, plus bas sur la même page.
- Bouton **« Fiche de la famille (données personnelles) »** sur la fiche d'un rendez-vous, pour les administrateurs
  qui ont le droit « Toutes les coordonnées ». Guide de l'administrateur, §7.1 et §7.2.
- **Demande d'une famille sur ses données, depuis son lien personnel** : sous « Mon rendez-vous », un bloc « Vos
  données personnelles » et un bouton **« Demander mes données ou leur effacement »**. La page qui s'ouvre dit ce que
  le conservatoire garde et combien de temps, quels rendez-vous sont concernés (tous ceux de la même adresse e-mail),
  et propose trois choix : recevoir une copie, faire corriger une information (précision obligatoire), faire effacer
  ses données (avec le nombre de rendez-vous à venir qui seraient annulés). La famille voit ensuite ses demandes,
  « En cours » ou « Traitée le … », et la date limite de réponse (un mois). Une même demande déjà en attente n'est pas
  envoyée deux fois ; cinq envois au plus par heure et par lien. Guide des familles, « Vos données personnelles ».
- **Alerte des administrateurs** : chaque demande envoie un e-mail aux administrateurs qui ont le droit « Toutes
  les coordonnées », avec le type de demande, la date limite et l'adresse de la page « Demandes des familles » ; il
  ne contient ni le nom ni les coordonnées de la famille.
- **Demandes à traiter dans l'administration** : en haut de la page « Demandes des familles », la liste « Demandes des
  familles à traiter », la plus ancienne d'abord, avec la date limite ou « En retard ». Sur la fiche de la famille, un
  encadré par demande (type, date, précisions, ce qu'il faut faire) et un bouton **« Marquer comme traitée »** ; les
  demandes déjà traitées sont rappelées en dessous. Une demande de copie est marquée traitée d'elle-même quand l'extrait
  des données est produit ; une demande d'effacement disparaît avec les données. La page « À traiter » de l'administration
  les signale (« Voir les demandes »), avec la date limite de la plus ancienne ou le nombre de demandes en retard, et
  les compte dans son onglet. Les demandes figurent dans l'extrait remis à la famille. Guide de l'administrateur, §7.

### Modifié

- **Page Confidentialité** : quand le contact du délégué à la protection des données est renseigné (Données et
  sécurité → Informations aux familles), il apparaît toujours, même si l'établissement a remplacé le texte standard par ses propres mentions. Une partie
  « Pour exercer vos droits » est ajoutée à la suite de ces mentions : le lien personnel, les coordonnées du
  conservatoire et celles du délégué. Une adresse e-mail écrite dans ce contact devient un lien cliquable, ici comme
  dans la note du formulaire de réservation. Le numéro de téléphone du conservatoire est cliquable lui aussi.
- Note du formulaire de réservation : elle indique que la demande peut se faire depuis le lien personnel envoyé par
  e-mail. Aides de la page « Informations aux familles » (mentions d'information, contact du délégué) mises à jour en
  conséquence.

### Corrigé

- `annuaire-ldap.md` (§8, étape 1) et `mise-a-jour.md` : la commande qui vérifie que nginx masque le jeton du lien
  d'activation cherchait un texte qui n'existe plus depuis l'ajout des comptes Microsoft (elle n'affichait rien même
  avec le bon fichier, et faisait recopier `resco-http.inc` pour rien).

### Mise à jour

- **Deux migrations, réversibles**, appliquées par `deploy/upgrade.sh` comme les autres :
  - `core.0031_journal_fiche_inscrit` ajoute le type « Fiche d'un inscrit » à la liste des choix du journal des
    consultations ; aucune instruction SQL, la base ne change pas ;
  - `core.0032_demandes_des_familles` crée la table des demandes des familles.
- **Retour arrière vers la 0.7.0-rc3** (`deploy/rollback.sh`, qui annule `0032`, puis `0031`) : la table des demandes
  est supprimée avec les demandes reçues, traitées ou non. **Traitez ou notez les demandes en attente avant de
  revenir en arrière.** Les ouvertures de fiche déjà notées au journal restent, affichées sous leur code `family`.
  Aucun rendez-vous n'est touché. Détail : `docs/exploitation/mise-a-jour.md`, « Version 0.7.0-rc4 ».
- Aucune variable, aucun fichier nginx ni unité systemd à reporter ; les adresses des pages existantes ne changent
  pas. `deploy/upgrade.sh` pose le nouveau raccourci `resco-infos-relais`. Rien ne change pour une installation sans
  relais, à part le bloc d'informations affiché à la fin de `install.sh`.
- Un fichier de réponses préparé pour une version précédente de l'assistant reste valable : les clés `ANNUAIRE_…` sont
  facultatives (absentes = « non », rien ne change).
- **Comment mettre à jour** depuis la 0.7.0-rc3 : `Rendevo-mise-a-jour-automatique-0.7.0-rc4.sh` (guide de mise à
  jour simple), ou comme avant `resco-mise-a-jour` ou `deploy/upgrade.sh`. Depuis une version plus ancienne, les
  remarques des versions intermédiaires s'appliquent aussi (migrations `0029` et `0030` de la 0.7.0-rc3, notamment).

### À faire par la DSI

- **Délégué à la protection des données** : renseigner son contact (Données et sécurité → Informations aux familles)
  s'il ne l'est pas ; il s'affiche désormais sur la page Confidentialité. Lui signaler le nouveau canal de demande
  (le lien personnel) et l'alerte envoyée aux administrateurs qui ont le droit « Toutes les coordonnées » : au moins
  un tel administrateur doit avoir une adresse e-mail qui est lue.
- **Publication derrière le relais** : transmettre à la personne qui gère Nginx Proxy Manager le bloc affiché à la fin
  de l'installation (ou `sudo resco-infos-relais`).
- **Connexion par l'annuaire** (facultative) : réunir avec l'équipe de l'annuaire les éléments demandés par
  l'assistant, puis faire l'essai de bout en bout et la recette avec elle (`installation-pas-a-pas.md`, §6).

## [0.7.0-rc3] - 2026-12-02

> **Troisième version candidate pour la recette interne de la DSI** : elle réalise les demandes du conservatoire du
> 2 décembre 2026 (deux instruments, motif d'annulation obligatoire, « Réservation de créneaux » à la place
> d'« accompagnement », saisie d'un rendez-vous depuis tout agenda consulté). **Deux migrations réversibles**, sur les
> données seulement. L'adresse `permanences.montlucon.fr` se règle sur le serveur par la DSI (voir
> « Mise à jour »). Elle n'est pas destinée à la production tant que la recette n'est pas terminée.

### Ajouté

- **Formulaire de réservation — deux instruments** : **« Violoncelle »**, entre « Alto » et « Contrebasse », et
  **« Autre »** (au singulier : la famille choisit un seul instrument), tout en bas de la liste. Liste de départ des
  nouvelles installations et migration `0029` pour les installations existantes.
- **Familles — motif d'annulation obligatoire.** Sur la page « Annuler mon rendez-vous », la famille choisit un motif :
  Maladie · Empêchement · Erreur de date ou d'horaire · Rendez-vous plus nécessaire · Autre (avec quelques mots, 150
  caractères au plus ; « Maladie » ne demande aucun détail). Sans motif, rien n'est annulé et la page le dit (résumé
  des erreurs en haut, lien vers le choix, focus posé dessus, cases de 44 px). Le motif est enregistré dans
  l'historique (« Annulé par la famille : Maladie ») et figure dans l'e-mail d'annulation envoyé au professeur
  (« Motif de l'annulation : … »).
- **Agents — saisie d'un rendez-vous depuis tout agenda consulté.** Un lecteur, ou un professeur qui voit l'agenda
  d'un collègue sans le gérer, peut y enregistrer un rendez-vous, sans repasser par la page d'accueil : en touchant un
  créneau libre (la case mène directement à la saisie sur ce créneau), ou par « Nouveau rendez-vous », qui s'ouvre sur
  l'agenda affiché. La page le dit : « Vous consultez l'agenda de … : vous pouvez y enregistrer un rendez-vous sur un
  créneau libre ». Seulement des **créneaux libres** : pas de rendez-vous « Déjà réservé » à remplacer (le serveur
  refuse aussi une demande fabriquée), pas de passage outre un créneau personnel qui bloque les réservations, ni
  catégorie ni couleur. Le professeur est prévenu comme pour tout rendez-vous saisi par un agent ; l'historique dit qui
  l'a saisi. Déplacer, modifier ou annuler ce rendez-vous reste à qui gère l'agenda (aucun autre bouton ne s'ajoute :
  ni « Que voulez-vous faire ? », ni glisser-déposer, ni menu « Ajouter ou modifier » pour un lecteur).
- **Exploitation — mise à jour sans aucune question.** `scripts/build_release.sh` fabrique, à côté des kits,
  `Rendevo-mise-a-jour-automatique-<version>.sh` (depuis `scripts/mise_a_jour_automatique.sh`). Ce script contient
  l'empreinte de son kit : lancé en `root` (`bash Rendevo-mise-a-jour-automatique-<version>.sh`), il trouve le kit à
  côté de lui, dans `/root` ou dans `/home/…`, garde la copie qui a cette empreinte, puis lance l'outil de mise à jour
  du kit avec toutes les réponses : Debian, sauvegarde, Rendevo, contrôle du site, redémarrage seulement si Debian le
  demande (`--sans-redemarrage` pour ne jamais redémarrer). Kit absent, abîmé ou remplacé, ou Rendevo pas installé :
  rien n'est touché. À transmettre **à part du kit**, comme l'empreinte. Test : `scripts/tests/test_mise_a_jour_automatique.sh`
  (lancé par l'intégration continue).
- **Exploitation — kit de mise à jour** `Rendevo-mise-a-jour-<version>.zip`, fabriqué lui aussi par
  `scripts/build_release.sh` : l'archive d'installation, `SHA256SUMS` (et `SHA256SUMS.sig`), le guide de mise à jour
  simple (`GUIDE-MISE-A-JOUR-SIMPLE.md`) et `domaines-email-temporaires.txt`. Le guide le citait déjà, sans qu'aucun
  outil ne le fabrique. Le guide passe à trois étapes : copier le kit et le script, se connecter, lancer le script.

### Modifié

- **Agents — motif d'annulation obligatoire** aussi pour un agent (champ « Motif », marqué obligatoire, message
  « Indiquez le motif de l'annulation. »). Le motif figure dans l'historique et dans l'e-mail envoyé à la famille et au
  professeur.
- **« Accompagnement » retiré des pages et des e-mails.** Accueil : le surtitre « Accompagnement musical » disparaît,
  le titre devient **« Réserver un créneau »**, et la discipline d'un professeur ne s'affiche que si elle est
  renseignée. E-mails aux familles (confirmation, rappel, annulation, déplacement, remplacement, demande de
  confirmation, changement d'adresse, effacement) : « votre rendez-vous » sans « d'accompagnement musical ». Page
  « Données personnelles », espace de la famille, titre de la réservation intégrée au site de la ville (« Réserver un
  créneau »), exemples de l'administration (« Formation musicale »).
- **Nom du service** : **« Réservation de créneaux »** (valeur de départ ; migration `0030` pour une installation qui
  avait gardé « Accompagnement musical »). Un nom choisi par l'administrateur n'est pas touché.
- **Aides sur les rôles** (Administration → Comptes, et note sous le menu de l'espace agents) : elles disent la
  nouvelle règle. « Agendas de ses collègues qu'il peut consulter (sans les gérer) » ; case « Voir aussi tous les
  agendas de ses collègues (sans les gérer) » dans « Ajouter un professeur » ; « Consultation, et saisie d'un
  rendez-vous sur un créneau libre » pour un lecteur.
- **Guides** : famille (motif d'annulation, « Réserver un créneau »), professeur (saisie dans l'agenda d'un collègue,
  motif obligatoire), gestionnaire, administrateur (rôles, saisie dans un agenda consulté).
- **Registre des traitements** (`docs/securite/registre-rgpd.md`) : le motif d'annulation choisi par la famille est
  décrit ; **point à apprécier par le DPO** : « Maladie », seul, peut être lu comme une donnée de santé (voir « À faire
  par la DSI »).

### Mise à jour

- **Deux migrations, réversibles**, appliquées par `deploy/upgrade.sh` comme les autres ; aucune table ni colonne
  (« no-op » pour le schéma) :
  - `core.0029_instruments_violoncelle_et_autre` ajoute « Violoncelle » après « Alto » et « Autre » à la fin (rien
    n'est ajouté si l'instrument existe déjà, quelle que soit son écriture ; aucun instrument existant n'est modifié) ;
  - `core.0030_nom_du_service_reservation_de_creneaux` renomme le service seulement s'il valait exactement
    « Accompagnement musical ».
- **Retour arrière vers la 0.7.0-rc2** (`deploy/rollback.sh`, qui annule `0030`, puis `0029`) : le nom du service
  revient à « Accompagnement musical » (s'il n'a pas été changé à la main) ; « Violoncelle » et « Autre » quittent la
  liste s'ils ne servent à aucun rendez-vous (sinon ils restent). Aucun rendez-vous n'est touché ; les motifs déjà
  enregistrés restent dans l'historique. Détail : `docs/exploitation/mise-a-jour.md`, « Version 0.7.0-rc3 ».
- Aucune variable, aucun fichier nginx ni unité systemd ; les adresses des pages ne changent pas. Export complet :
  `format_version` reste 2 ; la colonne « Motif d'annulation » contient aussi le motif choisi par la famille.
- **Comment mettre à jour** : `Rendevo-mise-a-jour-automatique-0.7.0-rc3.sh` (guide de mise à jour simple, étape 3),
  ou comme avant `resco-mise-a-jour` ou `deploy/upgrade.sh`. Le script fonctionne aussi depuis une version qui n'a pas
  encore `resco-mise-a-jour`.

### À faire par la DSI

- **Adresse du site `permanences.montlucon.fr`** : enregistrement DNS, ports 80 et 443, certificat (celui de la DSI
  ou Let's Encrypt), puis `./deploy/assistant.sh --changer-domaine` depuis le dossier du kit. **À décider** : l'ancienne adresse cesse d'être acceptée, et les liens déjà envoyés par
  e-mail (liens personnels des familles, invitations des agents) la portent ; garder une redirection de l'ancienne
  adresse vers la nouvelle, ou accepter qu'ils ne répondent plus. Connexion Microsoft activée : nouvelle adresse de
  retour à déclarer dans Entra ID. Réservation affichée dans le site de la ville : recopier le code d'intégration.
  Étapes : `docs/exploitation/mise-a-jour.md`, « Version 0.7.0-rc3 ».
- **DPO** : apprécier le motif « Maladie » (donnée de santé au sens de l'article 9 du RGPD, ou simple motif
  d'absence) ; s'il faut le retirer, la liste se réduit sans migration. Mettre à jour le **nom du traitement** dans le
  registre (il parle encore d'« accompagnements musicaux » : laissé tel quel, c'est au DPO de le renommer).
- Prévenir les agents des trois changements (motif obligatoire, motif des familles dans l'e-mail du professeur,
  saisie depuis un agenda consulté).
- **Mise à jour sans question** : choisir par quel canal le script `Rendevo-mise-a-jour-automatique-<version>.sh`
  parvient à l'installateur (jamais dans le même envoi que le kit), et s'il peut redémarrer le serveur tout seul quand
  Debian le demande (sinon : `--sans-redemarrage`). La partie Debian demande le miroir ou le proxy déjà signalé pour
  `resco-mise-a-jour` ; sans lui, Rendevo est mis à jour et Debian ne l'est pas.

## [0.7.0-rc2] - 2026-12-01

> **Deuxième version candidate pour la recette interne de la DSI** : elle réalise les choix du conservatoire pour
> l'agenda, les disponibilités des professeurs et l'administration, avec des rendez-vous de durées différentes selon
> les heures. Un seul nom par fonction, partout. Le lien avec Outlook est retiré. **Trois migrations réversibles**
> (le retour arrière fait perdre les durées propres : voir « Mise à jour »). Elle n'est pas destinée à la production
> tant que la recette n'est pas terminée.

### Ajouté

- **Exploitation — `resco-mise-a-jour`**, une seule commande pour mettre à jour le serveur, avec un menu : « Tout »
  (Debian, puis Rendevo), « Debian seulement », « Rendevo seulement » ou « Voir l'état » ; mêmes choix en options
  (`--tout`, `--debian`, `--rendevo`, `--etat`). **Debian** : paquets pris aux sources déjà réglées sur le serveur
  (miroir ou proxy de la DSI, le serveur n'ayant pas accès à internet) ; sources injoignables : rien n'est modifié et
  le script le dit ; sinon liste des mises à jour, question, téléchargement (un échec ne modifie rien), sauvegarde
  de la base, installation sans retrait de paquet ni changement de version de Debian, réglages adaptés à la main
  gardés, puis Rendevo redémarré et contrôlé.
  **Rendevo** : le kit `resco-<version>.tar.gz` déposé par WinSCP est trouvé seul (le plus récent), copié dans un
  dossier réservé à `root`, vérifié avant d'être ouvert (signature de l'auteur si sa clé est installée, sinon
  empreinte reçue à part, tapée ou comparée à l'écran), puis installé par `deploy/upgrade.sh` du kit (sauvegarde et
  retour automatique comme avant). À la fin : un bilan, puis « Redémarrer le serveur maintenant ? » si Debian le
  demande (réponse par défaut : non). Journal de chaque lancement dans `/var/log/resco-mise-a-jour/`. Raccourci posé
  par l'installation et par chaque mise à jour, comme les autres ; la mise à jour vers cette version se fait encore
  à la main (le serveur n'a pas la commande avant).
- **Agents — menu « Ajouter ou modifier »** dans la barre de l'agenda, à côté de « Nouveau rendez-vous ». Deux
  groupes, chaque entrée avec une courte phrase d'aide :
  - **Ajouter** : Un rendez-vous · Des créneaux ponctuels · Des créneaux prioritaires · Une fermeture · Un créneau
    personnel · Des horaires habituels ;
  - **Modifier** : Les horaires habituels · Les créneaux ponctuels et prioritaires · Les fermetures (rouvrir) · La
    durée des rendez-vous · Les catégories de l'agenda.

  Chaque entrée mène au formulaire, ou à la bonne partie de la page Disponibilités du professeur affiché ; sans
  professeur choisi, une page « Pour quel professeur ? » vient d'abord. Une entrée n'est écrite que pour qui a le droit
  de s'en servir (jamais pour un lecteur) et la page visée revérifie tout. Sans script, ce sont des liens ordinaires ;
  avec, un bouton à menu au clavier (Entrée, Espace, flèches, Début, Fin, Échap) et au doigt, qui ne sort pas de
  l'écran d'une tablette.
- **Agents — durées différentes selon les heures** (demande du conservatoire : rendez-vous de 30 minutes en général,
  mais le mardi de 9:00 à 12:00 des créneaux de 15 minutes, puis de 14:00 à 16:00 des créneaux d'une heure) :
  - chaque horaire habituel et chaque ajout de créneaux ponctuels ou prioritaires a sa « Durée d'un rendez-vous » :
    « Durée habituelle du professeur (30 minutes) » ou « Autre durée : [__] minutes » (5 à 240) ;
  - les heures d'un même jour sont découpées par blocs de même durée ; deux durées différentes ne s'enregistrent
    jamais sur les mêmes heures : le formulaire dit quelles heures ont déjà une autre durée, propose la durée en place
    quand il n'y en a qu'une, et nomme les dates concernées d'une série ;
  - un rendez-vous pris sur un créneau dure la durée de ce créneau (familles, agents, « Nouveau rendez-vous » depuis
    une heure de l'agenda) ; le glisser-déposer et l'étirement dans l'agenda ne changent pas ;
  - des horaires habituels ajoutés par-dessus des créneaux d'une autre durée sont signalés (message, page
    Disponibilités, fenêtre de l'agenda) avec ce que voient les familles et quoi faire ;
  - le rapport « Remplissage » et les créneaux libres suivent ce découpage ; la démonstration (`seed_demo`) reprend
    l'exemple du conservatoire avec la professeure fictive Inès Lambert.
- **Familles — la durée de chaque créneau** : quand elle change dans la journée, chaque horaire la dit (« 09:15 –
  09:30 · 15 min », « 14:00 – 15:00 · 1 h ») et le haut de la liste résume « 15 min ou 1 h » ; le formulaire redit la
  durée du créneau choisi (« Durée : 1 heure »). Les lecteurs d'écran l'entendent une seule fois, en toutes lettres.
- **Agents — avertissement avant d'enregistrer des horaires habituels** qui changeraient la durée de créneaux libres
  déjà proposés aux familles : rien n'est enregistré au premier envoi ; le formulaire (« Ajouter des horaires
  habituels » ou « Modifier ces horaires habituels ») revient avec les valeurs saisies et le bloc « Attention : ces
  créneaux changeront de durée pour les familles », une ligne par jour (« mardi 8 décembre 2026, de 14:00 à 16:00 :
  rendez-vous de 30 minutes au lieu d'une heure. », cinq jours au plus, puis « et N autres dates. »), et propose
  « Enregistrer quand même ». La liste est recalculée au second envoi ; si elle a changé entre-temps, elle est montrée
  de nouveau (« Cette liste a changé depuis l'écran précédent : vérifiez-la de nouveau. »). Les rendez-vous déjà pris
  gardent leur durée. Sans changement de durée, l'enregistrement se fait au premier envoi, comme avant, et de même
  pour un professeur hors réservation (les familles ne voient pas ses créneaux) ; le message après l'enregistrement
  et les signalements de la page Disponibilités restent.
- **Agents — hauteur « Normale, sans agrandissement »** dans « Personnaliser mon agenda », pour garder la même
  hauteur des heures toutes les semaines, même celles qui ont des créneaux de moins de 25 minutes. « Normale »
  s'appelle désormais « Normale, agrandie les semaines de créneaux courts » ; l'aide du réglage nomme ce choix en
  entier et dit quoi choisir.
- **Administrateurs — onglets « À traiter » et « Que voulez-vous faire ? »** (sept onglets : À traiter · Que
  voulez-vous faire ? · Professeurs · Comptes · E-mails · Réglages · Données et sécurité) :
  - **À traiter** (l'adresse de l'administration y mène) : seulement ce qui demande une action, chaque ligne avec son
    bouton : e-mails en échec ou en attente depuis plus de 15 minutes, comptes bloqués (« Débloquer »), invitations
    dont le lien n'est plus valable (« Renvoyer l'invitation »), professeurs dont la réservation est ouverte sans aucun
    horaire, contact du conservatoire manquant, adresses de notification hors des domaines autorisés. Un nombre sur
    l'onglet ; sinon « Rien à traiter pour le moment. » ;
  - **Que voulez-vous faire ?** : des tâches écrites avec des verbes, en quatre groupes (Professeurs et créneaux,
    Comptes des agents, Familles et e-mails, Site et réglages). Les tâches sur un professeur passent par « Pour quel
    professeur ? ».
- **Administrateurs — « Changer l'ordre »** des professeurs et des instruments : une page avec « Monter » et
  « Descendre » (le champ « Ordre d'affichage » quitte les fiches).
- **Administrateurs — « Données et sécurité »** : Demandes des familles, Adresses bloquées, Journal des consultations,
  Journal de sécurité, Conservation des données, Informations aux familles, Sécurité des connexions, et un lien vers
  l'export complet. « Demandes des familles » est visible de tout administrateur ; sans le droit « Toutes les
  coordonnées », la page dit à qui s'adresser (le refus reste vérifié par le serveur).

### Modifié

- **Un seul nom par fonction**, sur les écrans, dans les messages, les titres d'onglet du navigateur, les e-mails aux
  agents, le journal de sécurité, les commandes d'exploitation et les guides : « Horaires habituels », « Créneaux
  ponctuels », « Créneaux prioritaires », « Fermer une période » et « Rouvrir », « Disponibilités », « agenda »
  (« planning » disparaît), « Nouveau rendez-vous », « Catégorie, couleur et rappel », « Retirer de la réservation »,
  « Retirer du formulaire », « Comptes », « Créer un compte », « Désactiver le compte », « Réinitialiser la double
  authentification », « Réinitialiser le mot de passe », « Renvoyer l'invitation », « Débloquer », « Tous les agendas
  · Ces agendas seulement », « Aucune coordonnée · Coordonnées de ses rendez-vous · Toutes les coordonnées » (le mot
  « habilitation » disparaît), états d'un e-mail « En attente · Envoyé · En échec · Annulé », « Réglages » (plus
  « Paramètres »), « Adresses bloquées » (plus « Liste de blocage »), « Intégration », « Demandes des familles »,
  « délégué à la protection des données », « E-mails », « Catégories de l'agenda ».
- **Agenda** : « Plus d'actions » ne garde que Imprimer la liste, Afficher / Masquer les annulations, Actualiser et
  Personnaliser mon agenda. La fenêtre « Que voulez-vous faire ? » donne la durée des rendez-vous à l'heure choisie et
  propose « Modifier les horaires habituels du mardi » (le jour cliqué). La liste repliée s'appelle « Créneaux
  ponctuels, prioritaires et fermetures de la semaine ». Une semaine qui compte des rendez-vous ou des créneaux de
  moins de 25 minutes est dessinée plus haute avec la hauteur « Normale, agrandie les semaines de créneaux courts »
  (l'ancienne « Normale ») ; un choix « Normale, sans agrandissement », « Grande » ou « Très grande » reste respecté.
- **Page Disponibilités** : en haut, Ajouter des horaires habituels · Ajouter des créneaux ponctuels · Ajouter des
  créneaux prioritaires · Fermer une période ; puis Durée d'un rendez-vous (« 30 minutes · Changer », la durée
  habituelle se règle à ce seul endroit), Horaires habituels, Créneaux ponctuels, Créneaux prioritaires, Fermetures
  (« Rouvrir ») et Aperçu (replié). Chaque ligne dit la durée de ses rendez-vous.
- **Déplacer un rendez-vous** (famille par son lien personnel, ou agent par la page « Déplacer ») : le rendez-vous
  prend le créneau choisi tel qu'il est proposé, début et fin ; sa durée peut donc changer, et le récapitulatif le
  dit (« 15 minutes (au lieu de 30 minutes) »).
- **Réglages : une page courte par sujet**, chacune avec son « Enregistrer » : Formulaire de réservation (ce que
  remplissent les familles : la liste des instruments, « Retirer du formulaire », « Supprimer cet instrument »,
  « Changer l'ordre »), Réservation et rappels, Établissement et contact, Intégration (le code à coller et les sites
  autorisés sur une seule page), Déclaration d'accessibilité. Conservation des données, Informations aux familles et
  Sécurité des connexions sont dans « Données et sécurité ». Chaque réglage a une phrase qui dit quoi faire, le reste
  derrière « En savoir plus ». Enregistrer un sujet ne touche à aucun autre réglage. En quittant une page modifiée
  sans enregistrer, la page prévient. Bornes, valeurs par défaut, contrôles et journal de sécurité sont inchangés.
- **Professeurs** et **Comptes** : une action principale par ligne (« Ouvrir la fiche ») et un menu « Autres actions »
  (qui marche sans script ; Échap ou un appui à côté le referme). « Retirer de la réservation » se défait d'un clic
  (« Remettre dans la réservation »), sans confirmation. L'état d'un professeur s'écrit sans accord : « Réservation
  ouverte » ou « Hors réservation » (pastilles de la liste, de « Changer l'ordre » et de la fiche), « (hors
  réservation) » après son nom dans les listes de professeurs (comptes, Disponibilités, statistiques), case
  « Réservation ouverte aux familles » à l'ajout, « Réservation ouverte : oui / non » au journal de sécurité (pour un
  instrument retiré depuis sa fiche, « Proposé dans le formulaire : oui → non ») ; les messages disent « Les familles
  ne peuvent plus réserver avec ce professeur », et la suppression d'un professeur ajouté par erreur « La fiche
  d'Inès Lambert est supprimée. » ; les boutons « Retirer de la réservation » et « Remettre dans la réservation » ne
  changent pas. La fiche d'un professeur commence par
  « Disponibilités » et dit sa « Durée habituelle » avec « Changer », et les horaires qui ont leur propre durée. La
  fiche d'un compte se lit dans l'ordre État du compte → Que faire pour ce compte ? → Identité et droits → Supprimer ;
  la recherche des comptes reste.
- **E-mails** : la page s'ouvre sur « À traiter » (en échec, en retard) ; « Renvoyer » et « Annuler l'envoi »
  restent.
- **Export complet** : `format_version` passe à 2 ; sept en-têtes de colonnes CSV prennent les noms de l'application ;
  colonne « Durée d'un rendez-vous » ajoutée (détail sous « Mise à jour »).
- **Espace agents entre 801 et 1000 px de large** : les rubriques passent en bande au-dessus du contenu (comme sous
  800 px) et le nom de l'agent n'est plus que dans « Mon compte » : plus de défilement de côté, barre de l'agenda sur
  deux lignes.

### Corrigé

Corrections de la relecture de cette version candidate, avant sa livraison :

- **Durées** : l'avis au professeur qui perd un rendez-vous déplacé vers un collègue donne la durée de l'ancien
  horaire ; le formulaire des créneaux ne proposait pas toujours la même durée d'un envoi à l'autre, et l'étendait
  sans le dire à toute une série ; « Ajouter des créneaux… » depuis une heure de l'agenda arrive avec la durée de
  cette heure-là ; un conflit de durées dit ce que voient vraiment les familles et quoi faire (page, message après
  l'enregistrement, fenêtre de l'agenda).
- **Double envoi** : un second envoi de « Ajouter des créneaux ponctuels » n'enregistre pas les mêmes créneaux deux
  fois ; « Retirer du formulaire » envoyé deux fois ne remet plus l'instrument ; « Retirer de la réservation » envoyé
  deux fois n'écrit plus deux retraits au journal de sécurité ; « Ajouter des horaires habituels » envoyé deux fois
  dit « Ces horaires habituels sont déjà enregistrés… : rien n'a été ajouté une seconde fois. » au lieu d'une erreur
  de chevauchement.
- **Familles** : la durée d'un créneau est lue une seule fois par les lecteurs d'écran et écrite de la même façon
  d'une page à l'autre (« 1 h », « 1 heure », plus « 60 min »).
- **Administration** : le champ qui a le focus n'est plus caché sous la barre « Enregistrer » ; liens de « Que
  voulez-vous faire ? » de 44 px de haut ; liens soulignés dans les fiches ; le message après « Retirer… » ou
  « Remettre… » reste à l'écran ; messages sans accord au masculin pour un professeur ; « Autre durée : [__]
  minutes » sur une ligne.
- **Agenda sur tablette** : une semaine de rendez-vous de 15 minutes se lit en portrait (cases de 60 px).
- **Textes** : la commande d'envoi des e-mails, les messages des comptes (invitation, « bloquée », « Débloquer ») et
  le journal de sécurité (« Sites autorisés à afficher la réservation », « Créneaux prioritaires n° ») disent les
  mêmes mots que les pages ; espaces insécables dans les textes ajoutés par cette version.
- **Scénarios de bout en bout** : `e2e/rappels.cjs` libère l'heure de son rendez-vous d'essai au lieu de s'arrêter
  sur une erreur.

### Supprimé

- **Le lien avec Outlook**, à la demande du conservatoire (ce n'est pas un besoin exprimé aujourd'hui) : l'abonnement
  d'agenda (`/calendrier/<jeton>.ics`) et les invitations jointes aux e-mails des professeurs. Disparaissent : le sujet
  « Lien avec Outlook » des Réglages, la page « Lien avec Outlook » du menu « Mon compte » et ses pages de
  confirmation, « Aide Outlook pas à pas », la partie Outlook de la fiche d'un professeur, la tâche « Régler le lien
  avec Outlook », l'e-mail court « Pour votre agenda Outlook… » et les phrases sur l'invitation jointe. Les e-mails
  aux professeurs sont en texte seul.
  - Les anciennes adresses d'abonnement répondent « introuvable » (404), la même chose pour tout jeton : un calendrier
    déjà ajouté dans Outlook ne se met plus à jour, le professeur peut le supprimer. Les anciennes pages de l'espace
    agents et de l'administration ramènent à l'agenda, aux Réglages ou à la fiche du professeur, sans rien écrire.
  - Un e-mail à un professeur mis en file avant la mise à jour part sans son invitation, et sans la phrase qui
    l'annonçait ; l'e-mail court « Pour votre agenda Outlook… » encore en file est annulé (« Annulé » sur la page
    « E-mails »).
  - Les données restent en base, inutilisées : trois réglages (`outlook_feed_enabled`, `outlook_invitations_enabled`,
    `outlook_student_names`), la colonne `calendar_text` des e-mails et la table `core_calendarfeed`. Une version
    suivante les retirera (migration annoncée dans ses notes). Les anciens événements du journal de sécurité restent
    lisibles.

### Mise à jour

- **Trois migrations, réversibles**, appliquées par `deploy/upgrade.sh` comme les autres :
  - `core.0026_durees_par_plage` ajoute une colonne facultative `duration` (5 à 240 minutes, contrôlée aussi par la
    base) aux horaires habituels et aux créneaux ponctuels ou prioritaires ; vide pour toutes les lignes existantes,
    elle ne change rien tant qu'un agent ne choisit pas « Autre durée » ;
  - `core.0027_noms_retenus` ne change que des libellés (aucune requête SQL) ;
  - `core.0028_hauteur_fixe_et_reservation_ouverte` ajoute le choix « Normale, sans agrandissement » (valeur `fixe`)
    à la hauteur des heures de l'agenda et renomme deux libellés (« Normale, agrandie les semaines de créneaux
    courts », « réservation ouverte ») ; aucune requête SQL à l'aller.
- **Retour arrière vers la 0.7.0-rc1** (`deploy/rollback.sh`, qui annule `0028`, puis `0027`, puis `0026`) : les
  agents réglés sur « Normale, sans agrandissement » retrouvent « Normale » (la 0.7.0-rc1 ne connaît pas ce choix) ;
  surtout, la **durée propre de chaque horaire habituel et de chaque ajout de créneaux est perdue** ; tous reprennent
  la durée habituelle de leur professeur, et une nouvelle mise à jour vers la 0.7.0-rc2 ne la rend pas. Les
  rendez-vous déjà pris gardent leurs heures. **Notez ces durées avant le retour** avec un export complet (colonne
  « Durée d'un rendez-vous » de `horaires-hebdomadaires.csv` et `ouvertures-et-fermetures.csv`) :
  `docs/exploitation/mise-a-jour.md`, « Version 0.7.0-rc2 ». Pour Outlook, le retour n'a rien de plus à faire : le
  lien y revient tel qu'il était.
- **Aucune migration pour le retrait d'Outlook**, aucune nouvelle variable, aucune unité systemd. **Fichiers nginx
  inchangés, à garder tels quels** : l'emplacement `^/calendrier/` et le masquage `cal_debut` du journal d'accès
  restent utiles (un retour à la 0.7.0-rc1 rendrait les anciens jetons valables). Les adresses des pages ne changent
  pas (favoris, guides, liens des e-mails aux agents).
- **Export complet** (`reports/EXPORT.md`) : **`format_version` passe à 2**. Sept en-têtes de colonnes CSV sont
  renommés — `professeurs.csv` : « Durée par défaut (minutes) » → « Durée habituelle d'un rendez-vous (minutes) »,
  « Proposé au public » → « Réservation ouverte », « Ordre d'affichage » → « Ordre dans la liste » ;
  `comptes-agents.csv` : « Périmètre : tous les professeurs » → « Tous les agendas », « Accès aux coordonnées » →
  « Droit de voir les coordonnées (none = aucune, own = de ses rendez-vous, all = toutes) », « Périmètre
  (professeurs) » → « Agendas choisis (professeurs) » ; `ouvertures-et-fermetures.csv` : « Type (open = ouverture,
  closed = fermeture) » → « Type (open = créneaux ponctuels ou prioritaires, closed = fermeture) ». Colonne « Durée
  d'un rendez-vous (minutes ; vide = durée habituelle du professeur) » ajoutée à la fin de
  `horaires-hebdomadaires.csv` et `ouvertures-et-fermetures.csv` (clé JSON `duration`). Clés JSON, noms de fichiers
  et ordre des colonnes existantes inchangés. Lien avec Outlook : `abonnements-outlook.csv` (liste `calendar_feeds`)
  toujours vide et les trois réglages `outlook_*` toujours à « non » (`false`), sans changer de version. **Tout outil
  qui repère les colonnes de ces trois fichiers par leur en-tête, ou qui exige `format_version` 1, doit être
  adapté** ; un outil qui les lit par leur position n'a rien à changer.
- **Après la mise à jour** : ouvrir l'onglet « À traiter » de l'administration (contact du conservatoire manquant,
  professeurs sans horaire, e-mails en échec…) ; prévenir les professeurs qui avaient ajouté leur agenda dans Outlook
  qu'ils peuvent le supprimer ; lancer `sudo resco-manage check --deploy --database default` (seuls `security.W005` et
  `security.W021` sont attendus, plus `resco.W201` sans contact du conservatoire et `resco.W202` sans domaine choisi
  pour les notifications des professeurs). Django 5.2.20, annoncée pour le 2 décembre 2026, n'est pas encore dans
  cette version (Django 5.2.19).

## [0.7.0-rc1] - 2026-11-27

> **Version candidate pour la recette interne de la DSI**, après l'audit de l'interface, de l'ergonomie et de la
> sécurité de la 0.6.2 : réservation plus claire pour les familles, agenda utilisable sur une tablette de 10 pouces,
> coordonnées du conservatoire partout où une famille en a besoin, Django et gunicorn à jour. **Aucune migration de
> base de données.** Elle n'est pas destinée à la production tant que la recette n'est pas terminée.

### Corrigé

- **Calendrier des familles** (réservation en ligne, version intégrée, « Déplacer » et « Choisir un autre créneau » du
  lien personnel)
  - Le jour choisi reste lisible quand le pointeur ou le doigt est dessus (le texte devenait blanc sur blanc). Un
    jour sans créneau ne change plus d'aspect au survol. Contour des jours plus visible, et barre sous le jour choisi :
    la couleur n'est plus le seul repère.
  - La case du jour, la phrase lue par les lecteurs d'écran et la liste des horaires comptent la même chose : « 2
    créneaux » puis « ★ 1 » sous le jour ; dans la liste, « 2 créneaux libres », puis « 1 créneau déjà réservé,
    accessible aux élèves qui préparent un examen » (motif réglé par le conservatoire). « Uniquement les créneaux
    libres » n'est écrit que si c'est vrai pour le jour affiché.
  - Jour sans créneau libre : « – » dans la case, « Aucun créneau libre ce jour-là » et un lien vers le jour libre le
    plus proche ; la page s'ouvre sur un jour qui a des créneaux libres.
  - Semaine sans créneau libre et aucune semaine libre ensuite : la page donne les coordonnées du conservatoire au lieu
    de s'arrêter là, et ne répète plus « Aucun créneau libre ». Même chose dans le lien personnel quand aucun autre
    créneau ne peut être proposé.
  - Créneau « Déjà réservé » : avant de valider, chaque réponse dit ce qu'elle donne (place prise tout de suite, ou
    attribuée seulement à la confirmation par e-mail, et jusqu'à quelle date).
- **Formulaire de réservation** : le bouton dit ce qui va se passer. « Confirmer la réservation » quand la réservation
  est enregistrée tout de suite ; « Recevoir le lien de confirmation » quand la confirmation par e-mail est exigée,
  avec, juste avant, l'étape à venir et le délai (ou l'heure limite, si le rendez-vous commence avant la fin du délai).
- **Pages qui suivent l'envoi**
  - Un e-mail encore en file d'envoi n'est plus annoncé « envoyé » : « Vous allez recevoir un e-mail… » ; « a été
    envoyé » seulement s'il est parti ; un échec d'envoi est dit, avec quoi faire.
  - Réservation à confirmer : titre « Votre réservation reste à confirmer », heure limite, « Le créneau vous est réservé
    jusqu'au … ».
  - Demande sur un créneau « Déjà réservé » : « Votre demande reste à confirmer », « Ce créneau n'est pas encore à
    vous », et jusqu'à quand l'élève inscrit peut être remplacé. La page qu'ouvre le lien de l'e-mail dit la même
    chose. Si l'élève inscrit ne peut plus être remplacé, la page, la page du lien et l'e-mail le disent et proposent
    tout de suite un autre créneau.
  - Lien personnel (déplacer, confirmer, choisir un autre créneau) : « Un e-mail de confirmation va vous être envoyé ».
- **Boutons des pages publiques** : contours des boutons secondaires, des horaires et de « Changer de créneau » assez
  contrastés ; « Réserver » et « Espace agents » de l'en-tête à 44 px de haut partout ; « Réserver pour un autre
  élève » et « Choisir un autre professeur » ont la même apparence.
- **Coordonnées du conservatoire sans impasse** : un seul bloc de contact, avec le téléphone et l'e-mail en liens
  cliquables (appel, messagerie), sur toutes les pages où une famille doit joindre le conservatoire (accueil sans
  professeur, semaine sans créneau, réservation refusée en ligne, pages « merci », lien personnel, « À propos »,
  « Confidentialité », « Accessibilité », page d'erreur) et dans les e-mails. Sans aucune coordonnée renseignée, la
  phrase dit « adressez-vous directement au conservatoire », jamais un lien vide.
- **Agenda sur une tablette de 10 pouces** (1280 × 800 et 800 × 1280)
  - La grille est à l'écran dès l'arrivée : barre de l'agenda sur deux lignes (semaine, « Aujourd'hui », « Nouveau
    rendez-vous », **« Plus d'actions »** ; puis date, professeur, Semaine / Liste), liste « Ouvertures et fermetures
    de la semaine » repliée avec son résumé, légende sous la grille.
  - En portrait, la grille et le choix Semaine / Liste restent ; seul le téléphone montre toujours la liste.
  - Les jours qui dépassent sont nommés (« Voir samedi et dimanche → »).
- **Fenêtre de rappels** : elle ne cache plus la barre de l'agenda (hauteur limitée, la liste défile dedans) ; bouton
  **« Réduire »** qui la replie en petite pastille, gardée repliée d'une page à l'autre jusqu'au rappel suivant ;
  la liste de la cloche et « Plus d'actions » la replient le temps d'être ouvertes ; Échap la replie et rend le
  focus ; boutons de 44 px. Les rappels sont rangés par heure de l'élément (comme Outlook), dans la fenêtre, la
  cloche et « Mes rappels ».
- En-tête de l'espace agents : il ne déborde plus sur un écran étroit (mot « Rappels » de la cloche caché sous 700 px).
- Liens de la liste des professeurs dont l'adresse de notification est refusée : cibles agrandies.
- **Mise à jour depuis une version candidate** : `deploy/upgrade.sh` range maintenant une version candidate avant
  la version finale (0.7.0-rc1 < 0.7.0) ; passer de la 0.7.0-rc1 à la 0.7.0 ne demandera plus « version plus
  ANCIENNE, continuer ? ».
- **Créneaux qui se chevauchaient** quand une ouverture ponctuelle était « décalée » par rapport aux horaires de la
  semaine : avec des horaires de 14:00 à 16:00 et une ouverture prioritaire de 14:15 à 15:15, les familles voyaient
  14:00, 14:15, 14:30, 14:45… alors qu'un professeur ne peut pas être à deux endroits à la fois.
  - Pour un professeur et un jour, les plages qui se chevauchent ou se touchent forment un seul bloc, découpé à
    partir de son début : deux créneaux proposés ne se chevauchent jamais (pages des familles, lien personnel, agenda,
    aperçu des disponibilités, rapport « Remplissage »). Un créneau reste prioritaire si son début tombe dans une
    ouverture prioritaire.
  - Formulaire d'une ouverture (ajout, modification, toute une série, depuis l'agenda aussi) : des heures qui ne
    tombent pas sur ce découpage ne sont plus enregistrées ; le formulaire revient avec des heures ajustées, par
    exemple « Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 14:00. Nous proposons
    14:30 – 15:00 : vérifiez puis enregistrez. » Une ouverture répétée chaque semaine est vérifiée à chaque date.
    Même règle pour une ouverture déplacée, étirée ou dupliquée dans l'agenda.
  - Après un changement d'horaire de la semaine ou de durée des rendez-vous, un message signale les ouvertures à venir
    qui ne tombent plus sur le découpage ; la page « Disponibilités » les marque, avec des heures proposées.

### Modifié

- **Accueil** : une seule consigne pour choisir un professeur ; bloc « Bon à savoir » qui commence par « Plusieurs
  enfants ? Faites une réservation par enfant, avec la même adresse e-mail ».
- **Numéro de version** : il n'est plus sur la page publique « À propos » ; il est dans le pied de page de toutes les
  pages de l'espace agents (« Rendevo, version 0.7.0-rc1 »). La mention « droit d'utilisation gratuit » n'apparaît
  que si la collectivité bénéficiaire est renseignée (`RESCO_LICENSEE_NAME`).
- « Mon rendez-vous » (lien personnel) donne toujours les coordonnées du conservatoire ; la page d'erreur affiche une
  phrase même sans coordonnées.
- **Agenda** : « Afficher les annulations » / « Masquer les annulations » est un lien de « Plus d'actions » (les
  anciennes adresses restent lues) ; la liste « Professeur » n'apparaît que s'il y a un choix ; « Mes notifications »
  reste dans le menu de gauche seulement.
- **Administrateur averti** quand aucun moyen de contact n'est renseigné (Paramètres, tableau de bord) ; domaines
  autorisés pour les notifications des professeurs mieux expliqués (liste vide = aucune restriction, règle vérifiée à
  chaque envoi, adresses déjà enregistrées comprises, sans en modifier aucune ; adresses refusées signalées au tableau
  de bord). Deux nouveaux contrôles dans `manage.py check --deploy --database default` : **`resco.W201`** (aucun
  moyen de contact) et **`resco.W202`** (aucun domaine autorisé), repris par les vérifications finales de l'assistant
  d'installation.

### Sécurité

- En-tête `Cross-Origin-Resource-Policy` : `same-origin` sur toutes les pages (aucun autre site ne peut les
  charger comme ressource), `cross-origin` pour la version intégrable `/integre/`.
- En-tête `Cross-Origin-Embedder-Policy: require-corp` sur toutes les pages (la CSP n'autorisait déjà que les
  ressources du site lui-même).
- **Django 5.2.18 → 5.2.19** (3 novembre 2026, dernier correctif de la 5.2 LTS), qui corrige CVE-2026-108147
  (mémoire épuisable par l'analyse d'un envoi de fichier ; la seule qui concerne Rendevo, bornée par nginx à 1 Mo),
  CVE-2026-111211, CVE-2026-111362, CVE-2026-114582 (géographie, non utilisée) et CVE-2026-113593 (cache, non
  utilisé).
- **gunicorn 23.0.0 → 27.0.1** (12 novembre 2026, seule version entretenue ; aucun avis de sécurité publié après la
  23.0.0, analyse des requêtes HTTP renforcée). Option **`--no-control-socket`** ajoutée à `resco.service` : sans
  elle, gunicorn 27 tenterait de créer une interface de pilotage dans le répertoire de `resco` (interdit d'écriture)
  et écrirait une erreur au journal à chaque démarrage. Des requêtes anormales arrivées jusqu'à gunicorn peuvent
  recevoir de nouveaux codes (414, 431, 400) ; aucun pour un navigateur normal.
- **Django 5.2.20 est pré-annoncée pour le 2 décembre 2026** (liste django-announce, 25 novembre : sept failles, dont
  deux de gravité « haute », sans détail avant la publication). Prévoir une version corrective dès sa sortie (seule
  la ligne Django change). `pip-audit` ne signalait pas les failles corrigées par la 5.2.19 : suivre aussi les
  annonces de Django (`docs/exploitation/mise-a-jour.md`, §8).
- Plus aucune trace du travail interne ni numéro de version sur les pages publiques, et plus de commentaires de
  travail dans les feuilles de style et scripts servis.

### Supprimé

- Dépendance `packaging` (gunicorn n'en a plus besoin) : 13 roues livrées au lieu de 14.
- Sur « Composants tiers », la consigne d'emplacement des fichiers de licences (les licences et les mentions
  obligatoires restent).
- Dans la barre de l'agenda, la case « Afficher les annulations » et son bouton « Afficher », et le doublon « Mes
  notifications ».

### Mise à jour

- **Aucune migration**, aucune nouvelle variable, aucun fichier nginx à reporter. Mise à jour habituelle
  (`deploy/upgrade.sh`).
- **Ouvertures ponctuelles déjà enregistrées** : dès la mise à jour, une ouverture « décalée » ne propose plus les
  créneaux qui chevauchaient les autres ; ses créneaux suivent le découpage du jour. Les rendez-vous déjà pris à un
  ancien horaire décalé restent en place et bloquent les créneaux qu'ils chevauchent ; une demande prioritaire à un
  tel horaire n'aboutit pas à sa confirmation (la famille se voit proposer un autre créneau). Après la mise à jour,
  ouvrir la page « Disponibilités » de chaque professeur et ajuster les ouvertures signalées.
- **L'unité `resco.service` change** (`--no-control-socket`) : `upgrade.sh` la réinstalle avec la version (et
  `systemctl daemon-reload`). Si un complément local redéfinit `ExecStart` (`systemctl cat resco.service`), il faut y
  ajouter l'option, sinon une ligne d'erreur s'écrit au journal à chaque démarrage (sans autre effet).
- **Retour arrière vers 0.6.2** par `deploy/rollback.sh`, sans migration à annuler : il remet l'unité de la 0.6.2
  (gunicorn 23, sans l'option).
- Après la mise à jour : renseigner le téléphone ou l'e-mail du conservatoire (Administration → Paramètres) avant
  d'ouvrir le service aux familles, décider des domaines autorisés pour les notifications, puis lancer
  `sudo resco-manage check --deploy --database default` (seuls `security.W005` et `security.W021` sont attendus,
  plus `resco.W202` si aucun domaine n'est choisi).

## [0.6.2] - 2026-11-17

> **Version de confort, décidée par le conservatoire** : les rappels « sautent aux yeux », comme dans Outlook, sur
> toutes les pages de l'espace agents. Une migration réversible.

### Ajouté

- **Cloche des rappels** dans l'en-tête de toutes les pages de l'espace agents (jamais sur celles des familles), avec
  une **pastille rouge** du nombre de rappels à traiter. Un clic ouvre la liste des rappels du jour, vus ou non, avec
  « Ouvrir ». Sans JavaScript, la cloche mène à la nouvelle page **« Mes rappels »**, qui offre les mêmes boutons.
- **Fenêtre de rappel** en bas à droite, qui s'ouvre seule à l'heure du rappel sans bloquer la page ni prendre le
  focus : « 🔔 2 rappels », puis pour chacun l'heure, l'élève et l'instrument (ou le titre du créneau), « Dans 15
  minutes », et les boutons **« Ouvrir »**, **« Rappeler dans »** (5 min, 15 min, 1 h) et **« Ignorer »**. Plusieurs
  rappels sont listés dans la même fenêtre. Sur téléphone, elle se place en bas, sur toute la largeur.
- Un rappel **ouvert ou ignoré ne revient plus, sur aucun poste** de l'agent ; un rappel reporté revient partout à la
  nouvelle heure. Ce choix est gardé sur le serveur, pour chaque compte : un collègue garde ses propres rappels.
- **Titre de l'onglet** « (N) Rappel – … » tant qu'un rappel reste à traiter.
- **Petit son** au choix dans « Personnaliser mon agenda » (partie « Rappels », coupé au départ, bouton « Écouter le
  son »), produit par le navigateur, sans fichier ; il ne sonne qu'après un premier clic ou une première touche dans
  la page.
- **Accessibilité** : chaque nouveau rappel est annoncé aux lecteurs d'écran sans déplacer le focus ;
  **Alt + Maj + R** mène à la fenêtre (ou ouvre la liste de la cloche), **Échap** ramène là où l'on était ; boutons
  nommés avec le rappel qu'ils concernent.

### Modifié

- L'alerte des rappels en haut de l'agenda (bouton « J'ai vu ») est remplacée par la fenêtre de rappel.
- La liste des rappels est relue chaque minute (toutes les cinq minutes avant), sans prolonger la session de l'agent.

### Mise à jour

- **Une migration réversible** (`core.0025_rappels_cloche_et_fenetre` : table de la suite donnée aux rappels par
  chaque agent, colonne du choix du son). Aucune nouvelle variable, aucun fichier nginx ni unité systemd à reporter.
  Mise à jour habituelle (`deploy/upgrade.sh`) ; retour arrière vers 0.6.1 par `deploy/rollback.sh` (la migration est
  annulée : un rappel déjà ignoré peut revenir une fois, le choix du son est perdu).

## [0.6.1] - 2026-11-10

> **Version corrective de fonctionnalité, décidée par le conservatoire** : la durée d'un rendez-vous se change dans
> l'agenda, si personne n'a réservé là où il s'étend. Aucune migration.

### Ajouté

- **Changer la durée d'un rendez-vous**, en tirant le bas de sa case dans l'agenda, par le clic droit (« Changer la
  durée… »), ou par le bouton **« Changer la durée »** de son détail (au clavier et sans JavaScript).
  - Une fenêtre demande toujours la confirmation : « Changer la durée du rendez-vous de Léa : 14:00 – 15:00 ? »,
    avec la case **« Prévenir la famille par e-mail »** cochée. La famille reçoit l'e-mail habituel de changement
    d'horaire ; le professeur est prévenu comme pour un déplacement (invitation Outlook mise à jour si les
    invitations sont activées).
  - Même début, durée de 15 minutes à 4 heures, au quart d'heure.
  - **Refusé, avec un message qui dit ce qui gêne**, si les heures ajoutées chevauchent un autre rendez-vous (même en
    attente de confirmation), une demande prioritaire, un créneau personnel « Bloquer les réservations » ou une
    fermeture. Vérifié sous le verrou du professeur ; la contrainte de la base reste la garantie finale.
  - Au-delà des heures d'ouverture habituelles du professeur : permis si rien n'est réservé, avec un avertissement.
  - Les créneaux libres recouverts ne sont plus proposés aux familles ; ceux libérés en raccourcissant le sont de
    nouveau.
  - Historique du rendez-vous (« Changement de durée », « Durée : 30 min → 1 h ») et journal de sécurité (« Durée
    d'un rendez-vous changée par un agent »).

### Modifié

- Un créneau prioritaire n'est proposé « à remplacer » que s'il est celui du rendez-vous « Non » : un rendez-vous
  « Non » allongé ne rend pas remplaçable le créneau qu'il recouvre.
- E-mails de changement d'horaire : quand seul l'horaire de fin change, la famille lit « La durée de votre rendez-vous
  … a changé » (objet « Horaire modifié ») et le professeur « La durée d'un rendez-vous a changé ».

### Mise à jour

- **Aucune migration**, aucune nouvelle variable, aucun fichier nginx ni unité systemd à reporter. Mise à jour
  habituelle (`deploy/upgrade.sh`) ; retour arrière vers 0.6.0 sans perte (les rendez-vous gardent la durée
  choisie). Voir `docs/exploitation/mise-a-jour.md`, §17.

## [0.6.0] - 2026-11-10

> **Version de fonctionnalités, demandée par le conservatoire.** Des **catégories avec couleur** dans l'agenda ; un
> agenda **« comme Outlook »** (glisser-déposer, étirer, copier-coller, répéter chaque semaine) ; des **rappels** dans
> le navigateur ; un **lien avec Outlook** (abonnement d'agenda et invitations), désactivé tant que l'administrateur
> ne l'active pas. Rien n'est retiré : les boutons et les pages habituels restent, et tout se fait encore au clavier
> et sans JavaScript. Trois migrations, toutes réversibles (`0022` à `0024`, voir « Mise à jour »).

### Ajouté

- **Catégories et couleurs dans l'agenda**
  - En ajoutant un créneau personnel, une ouverture ou un rendez-vous, on choisit une **catégorie**. « Libre » et
    « Personnel » existent toujours ; chaque professeur crée les siennes pour son agenda (« Réunion », « Concert »…),
    les agents qui gèrent cet agenda aussi, et l'administrateur crée des catégories **communes** à tous.
  - Page **« Catégories »** (au-dessus de l'agenda) : créer, renommer, changer la couleur, supprimer. Un élément
    d'une catégorie supprimée reprend sa catégorie de base : rien n'est perdu.
  - La couleur d'une catégorie est la même pour tous ; **« Personnaliser mon agenda »** permet à chacun de la changer
    pour lui seul. Un élément peut aussi avoir **sa propre couleur**. Le nom de la catégorie est toujours écrit dans
    la case et dans la légende : la couleur n'est jamais le seul repère.
  - Bouton **« Catégorie et rappel »** dans le détail d'un élément déjà enregistré.
- **Agenda « comme Outlook »** (en plus des boutons, qui restent)
  - **Glisser-déposer** un élément vers un autre jour ou une autre heure, et vers un autre professeur dans la vue
    « Tous les professeurs ». Pour un **rendez-vous**, une fenêtre demande toujours confirmation (« Déplacer le
    rendez-vous de Léa au jeudi 12 novembre à 14:00 ? »), avec la case **« Prévenir la famille »** cochée ; si l'on
    change le jour, l'heure ou le professeur dans cette fenêtre, la question suit, et rien ne bouge sans avoir
    confirmé la question affichée.
  - **Étirer** un créneau personnel, une ouverture ou une fermeture en tirant le bas de sa case. La durée d'un
    rendez-vous ne s'étire pas : c'est celle des créneaux du professeur.
  - **Copier-coller** (Ctrl+C sur une case, Ctrl+V sur une heure), **clic droit** (« Déplacer… », « Dupliquer… »,
    « Copier ») et pages **« Déplacer »** et **« Dupliquer »** pour le faire au clavier. Un rendez-vous ne se duplique
    pas.
  - **Répéter chaque semaine** jusqu'à une date (un an au plus) un créneau personnel ou une ouverture, même après un
    changement d'heure ; ensuite, modifier ou supprimer **« Seulement ce créneau »** ou **« Toute la série »** (toutes
    les dates à venir).
  - Une ouverture prioritaire glissée qui préviendrait des familles (date limite repoussée) ouvre la fenêtre de
    confirmation, qui le dit ; une ouverture déplacée ou copiée donne les mêmes avertissements que la page
    « Modifier » (plage mal découpée, fermeture qui la recouvre). Lâcher une case hors de la grille ne déplace rien.
- **Rappels dans le navigateur** : pour chaque élément, « Me prévenir » 5 minutes, 15 minutes, 1 heure ou 1 jour
  avant. Une alerte s'affiche quand l'agenda est ouvert (« J'ai vu » la ferme, pour cet agent seulement). Rien sur le
  téléphone, aucun e-mail.
- **Lien avec Outlook** (Paramètres, rubrique « Lien avec Outlook », trois cases décochées au départ)
  - **Abonnement d'agenda** : chaque professeur obtient une adresse secrète à ajouter dans Outlook (« À partir
    d'Internet ») ; ses rendez-vous, et s'il le choisit ses créneaux personnels, s'y mettent à jour environ toutes les
    heures. Gérée depuis « Mon compte » → « Lien avec Outlook » ou la fiche du professeur : créer, changer,
    désactiver. Jamais l'adresse e-mail ni le téléphone de la famille.
  - **Invitations** jointes à l'e-mail que le professeur reçoit pour un nouveau rendez-vous, un déplacement ou une
    annulation : Outlook place, met à jour ou retire le rendez-vous. Quand le professeur déplace ou annule lui-même
    un rendez-vous, il reçoit un e-mail court qui ne porte que cette mise à jour.
  - **Nom de l'élève dans Outlook** : décochée, Outlook affiche « Rendez-vous – instrument » et l'heure.
  - Page d'aide pas à pas pour le professeur.
- **Export complet** : catégories (communes et par professeur), catégorie, couleur propre et série de chaque élément,
  liste des abonnements d'agenda (professeur, adresse active ou non, créneaux personnels compris ou non, date de
  création), sans l'adresse secrète. Le format reste `format_version` 1 (ajouts seulement).

### Modifié

- **Phrase des créneaux prioritaires** côté familles : « Créneau proposé en priorité aux élèves qui préparent un
  examen. Tous les élèves peuvent le réserver. » Le motif reste celui de l'ouverture.
- Déplacement **« sans prévenir la famille »** : si un e-mail à la famille attendait encore dans la file
  (confirmation juste après la réservation, panne de messagerie), il part avec le nouvel horaire au lieu de l'ancien,
  et l'agent en est informé.
- **Journal de sécurité** : nouveaux événements (catégories, couleur et rappel d'un élément, fermeture déplacée,
  adresses d'abonnement d'agenda), libellés en français ; jamais l'adresse secrète d'un abonnement.
- **Registre RGPD** et mesures de sécurité : abonnement d'agenda, invitations, copies dans Outlook.

### Sécurité

- Adresse d'abonnement : jeton de 256 bits, jamais stocké en clair ni écrit dans les journaux (masqué aussi par
  nginx), même réponse « introuvable » dans tous les cas de refus, limite de lectures par adresse et par adresse IP.
  Une adresse changée a son propre compteur : la nouvelle répond tout de suite.

### Mise à jour

- **Migrations**, toutes **réversibles**, appliquées par `upgrade.sh` (site arrêté quelques secondes, comme
  d'habitude) :
  - `core.0022_categories_couleurs_rappels` : nouvelles tables (catégories, couleur d'une catégorie choisie par un
    agent pour lui seul, rappels) et deux colonnes vides (« catégorie », « couleur propre ») sur les rendez-vous, les
    créneaux personnels, les ouvertures et les fermetures. Aucune donnée existante n'est modifiée. Retour arrière :
    les catégories, couleurs et rappels saisis depuis sont perdus ; aucun rendez-vous ni créneau n'est touché.
  - `core.0023_series_repetees` : une colonne vide « série » sur les créneaux personnels, les ouvertures et les
    fermetures. Retour arrière : la colonne est retirée ; les dates d'une série restent dans l'agenda, chacune devient
    un élément seul.
  - `core.0024_lien_outlook` : trois réglages dans les Paramètres (décochés), une colonne vide pour l'invitation
    jointe à un e-mail, et la table des abonnements d'agenda. Retour arrière : les adresses d'abonnement sont
    supprimées (les calendriers abonnés dans Outlook cessent de se mettre à jour) ; une invitation encore en file part
    sans pièce jointe.
- Aucune nouvelle variable dans `/etc/resco/resco.env`, aucune unité systemd ni tâche planifiée.
- **Fichiers nginx** : `resco-http.inc` et `resco-locations.inc` changent (adresse d'abonnement masquée dans le
  journal). `upgrade.sh` les remplace s'ils n'ont pas été adaptés à la main. **Si vous les avez adaptés à la main**,
  il dépose les nouveaux modèles à côté (`.nouveau`) : reportez les deux ajouts avant d'activer l'abonnement, puis
  `nginx -t && systemctl reload nginx` (`docs/exploitation/mise-a-jour.md`, §17).
- **Rien d'autre à faire.** Le lien avec Outlook reste désactivé tant que l'administrateur ne l'active pas.

## [0.5.0] - 2026-11-08

> **Version de fonctionnalités, demandée par le conservatoire.** L'instrument se choisit dans une liste que
> l'administrateur gère ; le champ « Classe » est retiré partout (les classes déjà saisies sont gardées dans
> l'historique et les exports) ; des créneaux **prioritaires** (élèves qui préparent un examen, par exemple), visibles
> et réservables par tous ; des créneaux **personnels** dans l'agenda, vus seulement des agents ; un agenda où l'on
> fait tout (ajouter, modifier, supprimer un rendez-vous ou un créneau) et que chaque agent peut **personnaliser**
> pour lui-même. Rien d'autre n'est retiré : pages, adresses, commandes et réglages existants sont tous là. Cinq
> migrations, toutes réversibles (`0017` à `0021`, voir « Mise à jour »).

### Ajouté

- **Familles**
  - **Instrument choisi dans une liste déroulante** : Flûte traversière, Hautbois, Basson, Saxophone, Clarinette,
    Trompette, Cor, Tuba, Trombone, Violon, Alto, Contrebasse, Percussions, Art dramatique, Piano, Chant (liste
    modifiable par l'administrateur). Si l'administrateur désactive ou supprime tous les instruments, le champ
    redevient une zone de texte : la réservation reste toujours possible.
  - **Créneaux « Prioritaire »** : marqués d'une étoile et du mot « Prioritaire » (pas seulement par la couleur),
    avec une phrase qui explique à qui ils sont proposés en priorité. **Tout le monde peut les réserver** : la famille
    répond à une question (« L'élève prépare-t-il un examen prochainement ? »), « Oui » ou « Non ».
    - Avec « Non », la famille lit **avant de valider** jusqu'à quand un élève prioritaire peut prendre sa place ;
      cette date est aussi dans l'e-mail de confirmation, sur la page « merci » et sur la page « Mon rendez-vous ».
    - Un créneau déjà réservé avec « Non » et encore remplaçable est montré à part, « Déjà réservé » : seul un élève
      qui répond « Oui » peut le prendre ; avec « Non », d'autres créneaux proches sont proposés, sans rien perdre de
      la saisie.
    - **Place prise par un élève prioritaire** : la famille reçoit un e-mail poli, puis **« Choisir un autre
      créneau »** depuis son lien personnel, avec le même professeur, sans rien ressaisir (le nouveau rendez-vous est
      confirmé tout de suite). Un rendez-vous « Oui » n'est jamais remplacé.
    - Si le conservatoire demande de confirmer chaque réservation par e-mail, choisir un créneau « Déjà réservé »
      fait une **demande** : rien n'est retiré à l'autre famille tant que la demande n'est pas confirmée.
    - Mêmes règles sur la version intégrée dans un autre site et pour un déplacement par le lien personnel.
    - La famille ne lit sa réponse que si elle en a donné une (jamais « Non renseignée » pour un rendez-vous saisi
      par le conservatoire sans réponse) ; un rendez-vous pris sur un créneau ordinaire n'est jamais présenté comme
      prioritaire, même si une ouverture prioritaire est ajoutée ensuite sur ces heures.
- **Agents : l'agenda modifiable** (`/gestion/agenda`)
  - Dans l'agenda d'un professeur, les **créneaux libres** proposés aux familles sont dessinés (« Libre »,
    « Prioritaire · libre »), ainsi que les **heures fermées** (« Fermé »), avec une légende ; le nombre de créneaux
    libres est donné au-dessus de la grille.
  - Un clic sur une heure vide, un créneau libre ou des heures fermées ouvre **« Que voulez-vous faire ? »** :
    ajouter un rendez-vous (professeur, jour et heure déjà choisis), fermer ce créneau ou toute la journée,
    **rouvrir ce créneau seulement** (nouveau : le reste de la fermeture est gardé) ou toute la période fermée,
    ajouter, modifier ou supprimer une ouverture ponctuelle ou prioritaire, ajouter un créneau personnel. Chaque action
    ouvre la page habituelle déjà remplie, puis ramène à l'agenda. Un rendez-vous se modifie, se déplace et s'annule
    toujours depuis son détail.
  - **Au clavier** : un lien « Ajouter » à côté de chaque jour à venir ouvre la même fenêtre ; Échap la ferme et rend
    le focus. **Sans JavaScript**, les mêmes liens ouvrent une page complète qui fait la même chose. **Sur
    téléphone**, les créneaux libres qui se suivent sont regroupés sur une ligne.
  - Liste **« Ouvertures et fermetures de la semaine »** au-dessus de la grille (modifier, supprimer, rouvrir) et
    bouton **« Horaires habituels »** vers la page Disponibilités.
  - Un rendez-vous ajouté depuis l'agenda **disparaît aussitôt** des créneaux proposés sur le site des familles ; un
    créneau fermé n'y est plus proposé, un créneau rouvert l'est de nouveau.
  - Lecteurs et collègues en lecture seule voient les créneaux libres et les heures fermées, sans aucune commande.
  - **« Nouveau rendez-vous »** s'ouvre sur le professeur et la semaine affichés ; un créneau personnel ajouté depuis
    un créneau libre finit avec ce créneau (jamais après le début du rendez-vous suivant).
- **Agents : créneaux prioritaires**
  - Une **ouverture ponctuelle peut être prioritaire** (page Disponibilités ou agenda) : case « Proposer ces créneaux
    en priorité », texte « Proposés en priorité aux… » (prérempli « élèves qui préparent un examen »), et
    remplacement possible jusqu'à un nombre d'heures avant chaque rendez-vous (48 proposé) ou « Pas de
    remplacement ». Nouvelle page **« Modifier »** une ouverture ponctuelle. Quand la date limite d'un rendez-vous
    « Non » déjà pris est repoussée (ou réapparaît), sa famille reçoit un e-mail.
  - Dans l'agenda et la liste : « Prioritaire · Oui », « Prioritaire · Non », « Non · remplaçable » avec la date
    limite ; le détail d'un rendez-vous dit tout (réponse, date limite, demandes en attente, « remplacé par ») et
    propose **« Remplacer par un élève prioritaire »**.
  - Saisie, déplacement et modification d'un rendez-vous : l'agent indique la réponse (« Oui », « Non » ou « Non
    renseignée ») ; passer la réponse à « Non » sur un rendez-vous encore remplaçable prévient la famille par e-mail.
  - Liste « Réservations » : filtre **« Créneaux prioritaires »** (Oui, Non, « Non » encore remplaçables) et statut
    « Demande prioritaire à confirmer ». Les e-mails au professeur donnent la réponse.
  - Administrateur : réglage **« Créneaux prioritaires : délai de remplacement proposé »** dans Paramètres (48 heures).
  - Page Disponibilités : l'aperçu des créneaux libres écrit **« Prioritaire »** sur les jours et les créneaux d'une
    ouverture prioritaire, comme les familles les voient.
  - La réponse « Oui » n'est pas vérifiable : les guides disent comment repérer un abus (« Prioritaire · Oui »,
    historique « remplace / remplacé par ») et y répondre (réponse corrigée, « Pas de remplacement », liste de
    blocage).
- **Agents : créneaux personnels**
  - **« Ajouter un créneau personnel »** dans l'agenda (réunion, concert, simple note) : date, heures, titre court,
    note facultative, et case **« Bloquer les réservations »**, cochée d'avance (décochée : simple note). Modifier et
    supprimer depuis son détail, même un créneau terminé (pour corriger un titre ou retirer un nom de la note).
  - **Vu seulement des agents** qui ont accès à cet agenda (lecteurs et collègues en lecture seule), **jamais des
    familles** ; modifiable seulement par les agents qui gèrent l'agenda.
  - Heures bloquées : plus proposées aux familles ; un agent peut encore y placer un rendez-vous en cochant une case de
    confirmation. Les rendez-vous déjà pris sur ces heures restent en place : la page les liste avant d'enregistrer.
  - Dans la case : « Bloqué » (cadenas, fond hachuré) ou « Note » (crayon, pointillés), puis le titre. La page
    Disponibilités signale les jours où des heures sont bloquées. Supprimés automatiquement quand ils sont terminés
    depuis la durée de conservation des données (12 mois par défaut). Ils ne s'impriment pas sur la feuille de la
    semaine.
- **Agents : « Personnaliser mon agenda »** (bouton au-dessus de l'agenda et menu « Mon compte »), pour tous les
  rôles. Chaque agent règle **son** affichage ; rien ne change pour ses collègues ni pour les familles :
  - couleur des rendez-vous (celle de chaque professeur, ou une couleur par statut) et des autres cases (libre,
    prioritaire libre, personnel, fermé) ;
  - ce qui est écrit dans les cases (heure, élève, instrument, statut, mention « Prioritaire », professeur, titre
    d'un créneau personnel) ; une information masquée reste dans le détail, la bulle et pour les lecteurs d'écran ;
  - heures et jours de la grille, vue à l'ouverture (Semaine ou Liste), annulations affichées, hauteur des heures ;
  - **« Revenir à l'affichage d'origine »**, après confirmation.
  Le texte reste toujours lisible (blanc, foncé ou noir selon la couleur choisie) ; la couleur n'est jamais le seul
  repère (mots, bordures, motifs, et une icône quand le statut est masqué) ; la feuille imprimée ne change pas. Sans
  réglage, l'agenda est exactement celui d'avant.
- **Administrateurs**
  - Page **« Instruments »** : la liste de départ est remplie à l'installation et à la mise à jour ; **supprimer un
    instrument déjà utilisé** est maintenant possible (il quitte la liste et les formulaires, les rendez-vous gardent
    leur instrument dans leur fiche, les rapports et les exports). Sur cette page, « Flute » et « Flûte » sont le
    même instrument (doublon refusé, rendez-vous comptés ensemble), comme pour l'anonymisation ; les rapports
    montrent l'instrument tel qu'il est enregistré.
  - Export complet : fichier `creneaux-personnels.csv` (et liste `personal_slots` du JSON).
  - Effacement et extrait à la demande : l'aperçu signale les créneaux personnels dont le titre ou la note contient
    le prénom ou le nom de l'élève, à corriger avant d'effacer ; une **demande prioritaire** en attente de
    confirmation y est annoncée (« Sera annulé ») et n'est annulée que si l'administrateur le choisit, comme une
    réservation en attente ; l'extrait donne la réponse à la question d'un créneau prioritaire.
  - Journal de sécurité : créneaux personnels ajoutés, modifiés, supprimés ou refusés ; ouverture ponctuelle modifiée ;
    créneau rouvert dans une fermeture ; rendez-vous placé sur un créneau personnel qui bloque les réservations ;
    autre créneau choisi par une famille après un remplacement ; affichage de l'agenda personnalisé ou remis à
    l'origine.
- **Accessibilité des nouveaux écrans** : le résumé d'erreurs du formulaire des familles mène à la question d'un
  créneau prioritaire ; sur le lien personnel, une question laissée sans réponse est marquée en erreur ; le détail
  d'un rendez-vous prioritaire tient à 320 px ; la fenêtre de l'agenda donne le focus à ses erreurs ; tirets et
  pointillés restent visibles avec une couleur foncée, et les bordures des couleurs claires se voient aussi sur le
  fond des pages ; les noms lus des cases reprennent les mots écrits (« Bloqué », date limite courte) et ne sont plus
  lus deux fois en lecture seule ; aide sous « Nom du professeur » dans « Personnaliser mon agenda » ; bordure des
  boutons « Ajouter » plus foncée ; légende de l'étoile en phrase complète sur téléphone.

### Modifié

- Agenda : le **nom du professeur** n'est plus écrit sur les cases dans l'agenda d'un seul professeur ; il reste
  quand plusieurs agendas sont affichés ensemble (« Tous les professeurs »).
- Agenda : la liste « Ouvertures prioritaires de la semaine » s'appelle « Ouvertures et fermetures de la semaine » et
  contient aussi les ouvertures ordinaires et les fermetures ; un clic sur un créneau prioritaire libre ouvre
  « Que voulez-vous faire ? » (la saisie d'un rendez-vous y est la première action).
- Agenda : le motif d'une fermeture ou d'une ouverture n'est montré qu'aux agents qui gèrent cet agenda (comme sur la
  page Disponibilités) ; lecteurs et collègues lisent « Fermé » ou « Ouverture ».
- Fermetures écrites jour par jour, sans « 00:00 » (« jeudi 12 novembre, de 09:30 à la fin de la journée »), dans
  l'agenda et sur la page Disponibilités ; la confirmation de la suppression d'une fermeture dit quels créneaux
  resteront occupés (rendez-vous gardé, créneau personnel, autre fermeture).
- Administration : l'écran « Instruments et classes » s'appelle « Instruments » (même adresse).
- Rapport « Remplissage » : les heures bloquées par un créneau personnel ne comptent plus comme proposées.
- Suppression définitive d'un compte d'agent : son affichage personnalisé de l'agenda part avec lui (la page de
  confirmation le dit).
- Résumés d'erreurs des formulaires : liens plus hauts, plus faciles à toucher ; le champ du créneau s'appelle
  « Créneau » (et non plus « creneau ») dans « Nouveau rendez-vous » et « Déplacer ».
- Démonstration (`seed_demo`) : liste des seize instruments, rendez-vous sans classe, deux créneaux personnels
  d'exemple.
- Documentation : guides de la famille, du professeur, du gestionnaire et de l'administrateur ; exigences (créneaux
  prioritaires, créneaux personnels, rapports sans la classe) ; registre RGPD et mesures de sécurité ; guide de
  reprise ; guide de mise à jour (§16) ; nom de l'archive et du kit (`resco-0.5.0.tar.gz`,
  `Rendevo-kit-installation-0.5.0.zip`) dans les guides d'installation et de mise à jour.

### Corrigé

- Une adresse modifiée à la main avec une date hors du calendrier ne provoque plus d'erreur du serveur : saisie d'un
  rendez-vous par un agent, déplacement par la famille depuis son lien personnel (la page répond normalement ou
  refuse poliment).

### Retiré

- **Le champ « Classe »**, à la demande du conservatoire, **partout** : formulaire des familles (page du site et
  version intégrée), page « merci », pages du lien personnel, formulaires des agents (nouveau rendez-vous,
  modification), agenda, liste et recherche des réservations, annulation en masse, e-mails, page « Confidentialité »,
  administration (la liste des classes n'est plus gérée), rapport « Par classe » et regroupement ou filtre par classe
  du générateur de rapports.
  - **Aucune donnée n'est effacée** : les classes déjà saisies restent dans l'historique de chaque rendez-vous, dans
    l'export complet (colonne « Classe (n'est plus demandée) », fichier `classes.csv`) et dans l'extrait remis à une
    famille, jusqu'à l'anonymisation habituelle.
  - Les anciens liens continuent de répondre : l'adresse du rapport « Par classe » ramène à l'accueil des rapports,
    celles de l'ancienne liste des classes à la page « Instruments », chacune avec une explication ; un rapport
    enregistré qui regroupait ou filtrait par classe s'ouvre encore, regroupé autrement, avec un message (« Mettre à
    jour ce rapport » pour ne plus le voir). Une classe envoyée par une page restée ouverte est ignorée ; un e-mail
    déjà en file avant la mise à jour part normalement.

### Sécurité

- Créneaux personnels : droits vérifiés par le serveur à chaque requête ; un agent qui ne voit pas l'agenda reçoit
  « introuvable », et la tentative est notée au journal de sécurité, comme un ajout demandé dans un agenda que
  l'agent ne gère pas. Le **titre et la note** (textes libres qui
  peuvent citer quelqu'un) ne sont **jamais** écrits dans les journaux.
- La **réponse « Oui » / « Non »** d'une famille n'est jamais écrite dans le journal de sécurité ni dans le journal du
  système ; pour une action de famille, le journal du système ne contient pas non plus le numéro du rendez-vous
  remplacé.
- Couleurs personnalisées : vérifiées par le serveur et par la base (« #rrggbb » seulement), servies par une feuille de
  style propre à l'agent connecté (`/gestion/agenda/mes-couleurs.css`, jamais gardée en cache) : la politique de
  sécurité du contenu reste stricte (aucun style dans la page).
- Page « Que voulez-vous faire ? » en lecture seule, réservée aux agents qui gèrent l'agenda (sinon page « Lecture
  seule », tentative notée au journal) ; toutes les modifications passent par les formulaires existants (POST, jeton
  CSRF, journal) ; le remplacement d'un élève « Non » se fait en une seule transaction, sous verrou, sans jamais deux
  rendez-vous à la même heure.

### Mise à jour

- **Migrations**, toutes **réversibles**, appliquées par `upgrade.sh` (site arrêté quelques secondes, comme
  d'habitude) :
  - `core.0017_instruments_retires_et_liste_de_depart` : deux colonnes aux instruments (« retiré de la liste »,
    « inscrit avec la liste de départ »), fausses pour toutes les lignes existantes ; ajout instantané. Retour
    arrière : les colonnes sont supprimées ; un instrument « supprimé » entre-temps alors qu'il était utilisé
    redevient un instrument désactivé, visible dans l'administration (rien n'est perdu).
  - `core.0018_instruments_liste_de_depart` : ajoute à la fin de la liste les instruments de la liste du conservatoire
    qui manquent, sans toucher aux instruments déjà présents (libellé, ordre, état) ni ajouter un instrument déjà là
    sous une autre écriture (« flute traversiere »). Retour arrière : retire seulement les instruments qu'elle a
    ajoutés, s'ils n'ont pas été modifiés et qu'aucun rendez-vous ne les utilise.
  - `core.0019_creneaux_prioritaires` : colonnes des ouvertures prioritaires, des rendez-vous (motif, réponse,
    rendez-vous qui a pris la place) et des paramètres (délai proposé : 48 heures), nouveau statut « Demande
    prioritaire à confirmer » ; la contrainte qui empêche deux rendez-vous à la même heure est recréée (quelques
    secondes au plus). Aucune donnée existante n'est modifiée. Retour arrière : les demandes prioritaires encore à
    confirmer sont annulées (leur lien le dit à la famille), puis les colonnes sont retirées : réponses, motifs et
    dates limites saisis depuis sont perdus ; les rendez-vous restent, comme des rendez-vous ordinaires, et les
    ouvertures prioritaires deviennent des ouvertures ordinaires.
  - `core.0020_creneaux_personnels` : nouvelle table, aucune table existante modifiée. Retour arrière : la table est
    supprimée, donc **les créneaux personnels saisis depuis la mise à jour sont perdus**, et les heures qu'ils
    bloquaient sont de nouveau proposées aux familles. L'export complet (fichier `creneaux-personnels.csv`) en garde
    une copie si vous le faites avant.
  - `core.0021_affichage_agenda` : nouvelle table, aucune table existante modifiée. Retour arrière : la table est
    supprimée ; chaque agent retrouve l'affichage d'origine de l'agenda.
- Aucune nouvelle variable dans `/etc/resco/resco.env`, aucun fichier nginx ni unité systemd modifié, aucune nouvelle
  commande ni tâche planifiée (les créneaux personnels anciens sont supprimés par la purge de chaque nuit, déjà en
  place). Les e-mails en file au moment de la mise à jour partent normalement.
- **Après la mise à jour, si l'installation avait déjà une liste d'instruments**, l'administrateur la relit une fois
  (Administration → Instruments) : les nouveaux instruments sont ajoutés à la fin ; réactivez ceux qui sont
  désactivés, supprimez les doublons (« Flûte » à côté de « Flûte traversière »), remettez l'ordre voulu avec
  « Monter » / « Descendre » (`docs/exploitation/mise-a-jour.md`, §16). Le délai de remplacement proposé (48 heures)
  se change, si besoin, dans Paramètres.
- **Rien d'autre à faire pour l'exploitant.**

## [0.4.1] - 2026-11-05

> **Petite version.** Deux décisions du porteur du projet : un compte d'agent désactivé est gardé sans limite de
> durée, et l'administrateur peut désormais le supprimer définitivement ; les adresses de notification des
> professeurs ne sont pas réservées à la messagerie de la collectivité (le réglage reste facultatif et vide par
> défaut). Rien n'est retiré ; désactiver et réactiver un compte fonctionnent comme avant. Une migration, réversible.

### Ajouté

- **Administrateurs**
  - **« Supprimer définitivement ce compte »** sur la fiche d'un compte **désactivé** (jamais son propre compte ; un
    compte actif dit de le désactiver d'abord). La page de confirmation dit ce qui part (compte, mot de passe,
    double authentification et codes de secours, sessions et appareils reconnus, rapports enregistrés, avec leur
    nombre, droits et périmètre, liens déjà envoyés, e-mails de compte pas encore partis) et ce qui reste
    (rendez-vous et historique, professeur associé, journaux), puis demande le code de l'application
    d'authentification si la dernière vérification date de plus de 5 minutes. Bouton « Conserver le compte » pour
    renoncer.
  - Événement **« Compte supprimé »** au journal de sécurité, avec le rôle du compte et l'administrateur qui l'a
    supprimé.
  - Après la suppression, l'adresse e-mail (et l'entrée de l'annuaire ou le compte Microsoft) peut servir à créer un
    nouveau compte.
  - Journal des consultations : le filtre « Agent » propose aussi les comptes supprimés.

### Modifié

- **Le nom d'un agent dont le compte est supprimé reste affiché**, « Prénom Nom (compte supprimé) », dans le journal
  de sécurité (compte concerné et « Par »), le journal des consultations (page et export CSV, avec son adresse),
  l'historique des rendez-vous, les annulations en masse, la liste de blocage et les reçus des demandes RGPD, jusqu'à
  la purge habituelle des journaux. Ses actions ne sont jamais prises pour celles d'une famille (extrait et
  effacement des données d'une famille). Les comptes jamais utilisés supprimés avec un professeur ajouté par erreur
  gardent aussi leur nom au journal.
- Suppression du dernier compte Professeur d'un professeur : son adresse de notification est retirée de sa fiche,
  pour qu'aucun e-mail ne reparte vers un professeur parti (la page de confirmation le dit).
- Fiche d'un professeur dont le compte a déjà servi : la note (et le message affiché si l'on tente de le supprimer)
  dit aussi qu'on peut désactiver ce compte puis le supprimer définitivement depuis sa fiche ; le professeur, s'il n'a
  aucun rendez-vous, peut ensuite être supprimé.
- Export complet : le fichier `LISEZMOI.txt` de l'export CSV explique qu'une case « Créé par (compte) » ou « Compte
  de l'auteur » vide désigne un compte supprimé depuis (le nom de l'auteur reste dans l'historique).
- Réglage « Domaines autorisés pour les adresses de notification des professeurs » : l'aide dit qu'il est facultatif
  et ce qu'il fait (il ne renvoie plus à une décision à prendre). Fonctionnement inchangé, vide par défaut.
- Documentation : guide de l'administrateur (§2.4 bis, « Supprimer définitivement un compte »), registre RGPD et
  mesures de sécurité (décisions inscrites, durée des comptes désactivés), guide de reprise ; nom de l'archive et du
  kit (`resco-0.4.1.tar.gz`, `Rendevo-kit-installation-0.4.1.zip`) dans les guides d'installation et de mise à jour.

### Mise à jour

- **Migration**, **réversible**, appliquée par `upgrade.sh` :
  - `core.0016_noms_des_comptes_supprimes` : ajoute des colonnes texte, vides, au journal de sécurité, au journal
    des consultations, aux annulations en masse et à la liste de blocage, où le nom d'un agent est recopié quand son
    compte est supprimé. Aucune donnée existante n'est modifiée ; ajout instantané, même sur un gros journal.
    Retour arrière : les colonnes sont supprimées ; les noms recopiés pour les comptes supprimés entre-temps sont
    perdus, même si la 0.4.1 est réinstallée ensuite (ces lignes affichent alors « Compte supprimé » ou « Aucun »).
    Les actions de ces agents redeviennent des lignes sans agent, comme celles d'une famille : après un retour
    arrière, ne traitez pas de demande d'accès ou d'effacement pour un rendez-vous modifié par un agent supprimé
    entre-temps (l'extrait pourrait montrer l'action de l'agent avec son adresse IP, et l'effacement effacer cette
    adresse du journal), tant que ces lignes du journal de sécurité n'ont pas été purgées (12 mois par défaut).
- Aucune nouvelle variable, aucun fichier nginx modifié. **Rien d'autre à faire pour l'exploitant.**

## [0.4.0] - 2026-11-05

> **Version de corrections.** Elle corrige les 102 points relevés par l'audit de la version 0.3.4 : sécurité,
> fonctionnement, ergonomie, accessibilité, données personnelles, installation et exploitation, qualité du code.
> Aucune page, adresse, commande, option ni réglage n'a été retiré. Chaque nouveau réglage a une valeur par défaut
> qui garde le fonctionnement actuel. Cinq migrations, toutes réversibles (`0011` à `0015`, voir « Mise à jour »).

### Ajouté

- **Familles**
  - **« Ce n'est pas la bonne adresse ? Corriger l'adresse e-mail »** sur la page « Votre réservation est
    enregistrée » et sur « Vérifiez votre boîte e-mail » : l'e-mail repart à la bonne adresse avec un nouveau lien
    personnel, l'ancien lien cesse de fonctionner et l'ancienne adresse reçoit un court avis sans nom ni horaire.
    Deux corrections au plus par réservation ; jamais pour une adresse déjà vérifiée (réservation confirmée depuis
    l'e-mail) ni après l'échéance de confirmation.
  - **Adresse mal tapée signalée** pendant la saisie (« vouliez-vous écrire …@gmail.com ? »), avec un bouton qui
    corrige en un clic et une case pour garder l'adresse telle quelle.
  - **Saisie gardée** quand la famille change de créneau (dans l'onglet du navigateur, 10 minutes au plus, effacée
    dès la réservation enregistrée ; la page « Confidentialité » le dit) ; « Réserver de nouveau » en un clic après
    un délai de confirmation dépassé (même créneau s'il est encore libre, toute la saisie reprise).
  - **Annuler une réservation en attente de confirmation** depuis son lien personnel.
  - **Pages d'erreur 400 et 403 en français**, avec le retour vers le bon espace (site public ou espace agents).
- **Agents**
  - **Menu « Mon compte »** avec des libellés écrits (et non plus des icônes seules) et nouvelle page **« Changer
    de téléphone »** : nouveau téléphone ou second téléphone de secours, avec le code du téléphone actuel ou un code
    de secours, sans passer par un administrateur ; les codes de secours ne changent pas. Si le code QR a expiré
    (15 minutes), la page le dit et explique quoi faire.
  - **Avertissement deux minutes avant la déconnexion pour inactivité**, bouton **« Rester connecté(e) »** ; si la
    session expire quand même, **« Me reconnecter »** remet la saisie en cours dans le formulaire (jamais les mots
    de passe ni les codes). Une panne passagère du réseau n'est plus prise pour une session expirée.
  - **Enregistrer son téléphone par un lien reçu par e-mail** (page « Enregistrer votre téléphone », bouton
    « M'envoyer le lien d'activation » ; l'e-mail dit qui a demandé le lien : l'agent, l'administrateur ou le
    serveur) ; sur téléphone, boutons **« Ajouter à mon application
    d'authentification »** et **« Copier la clé »** ; page **« Codes de secours »** qui s'imprime seule (aucun nom
    d'élève sur la feuille).
  - **E-mail « Votre mot de passe a été modifié »** après chaque changement ou réinitialisation du mot de passe.
  - **Impression** : bouton « Imprimer la liste » de l'agenda (rendez-vous jour par jour, case « Présent » à
    cocher, sans les coordonnées des familles) ; listes imprimées sans menus ni boutons, adresses e-mail entières.
  - **Agenda** ouvert sur le premier rendez-vous de la semaine ; les rendez-vous cachés plus bas dans la grille sont
    signalés au-dessus de la grille et dans l'en-tête du jour.
  - **Rendez-vous passé** : l'annulation propose « Absent » et part sans e-mail à la famille par défaut.
- **Administrateurs**
  - Fiche d'un compte : boutons **« Envoyer le lien d'activation »** (téléphone d'un compte local), **« Annuler
    l'invitation »** ou **« Annuler le lien d'activation »** (e-mail perdu, transféré ou parti à une mauvaise
    adresse).
  - **Nouveaux réglages** dans « Paramètres », tous facultatifs : **domaines autorisés pour les adresses de
    notification des professeurs** (vide par défaut : toutes acceptées) ; **contact du délégué à la protection des
    données** (affiché sur la page « Confidentialité ») ; **déclaration d'accessibilité** (état « non conforme »
    par défaut, date, résultats, schéma pluriannuel, plan d'action) ; **conservation des adresses bloquées**
    (12 mois par défaut, puis retrait automatique la nuit ; la liste de blocage donne la date exacte du retrait).
  - Professeur ajouté par erreur : **supprimable avec son compte** tant qu'il n'a aucun rendez-vous et que son
    compte n'a jamais servi ; professeur sans aucun horaire signalé « Aucun horaire » dans la liste et sur l'accueil
    de l'administration.
  - **Import de domaines bloqués** : un domaine qui semble utilisé par de vraies personnes (familles qui ont réservé,
    collectivité, administrations) n'est plus bloqué d'office : il attend sous « À vérifier » que l'administrateur
    le coche ; les autres domaines du fichier sont bloqués tout de suite, comme avant.
  - Les **professeurs sont prévenus** quand un rendez-vous arrive dans leur agenda ou le quitte (déplacement vers
    un collègue), et quand une famille fait effacer ses données ; l'e-mail « rendez-vous déplacé » donne l'ancien
    horaire.
- **Installation et exploitation**
  - Commande **`resco-copie-hors-serveur`** (`--pour <compte>`, `--fait`, `--dsi`, `--etat`, `--ouvrir`) : prépare
    deux fichiers chiffrés (clés et sauvegarde) à copier chaque semaine sur deux clés USB ; l'assistant ajoute la
    vérification « Sauvegardes et clés copiées hors du serveur » et le guide d'installation simple une partie
    « Mettre Rendevo à l'abri ».
  - **`deploy/assistant.sh --changer-domaine`** : change vraiment le nom du site (liens des e-mails, nginx,
    certificat, refus des noms inconnus), sans repasser par toute l'installation ; une adresse IP n'est acceptée
    comme nom qu'en « essai interne », après confirmation (`ESSAI_INTERNE=oui` dans un fichier de réponses).
    Nouvelles vérifications « Site ouvert au public » et « Administrateur créé ».
  - **`resco-restore --nettoyer`** : liste les bases mises de côté par une restauration et propose de supprimer
    chacune ; la sauvegarde quotidienne les signale après 7 jours.
  - **`seed_demo --retirer-comptes`** : supprime les comptes de démonstration et ceux du test de charge.
  - **`resetmfa --mot-de-passe-suffit`** : si les e-mails ne partent pas, le téléphone s'active 3 jours avec le seul
    mot de passe.
  - **`build_release.sh`** contrôle les failles connues des bibliothèques (`pip-audit`) à chaque livraison
    (`--sans-audit` pour passer outre en connaissance de cause) et affiche l'empreinte de l'archive en 16 groupes de
    4 caractères, à transmettre par un autre canal et à comparer sur le serveur. Il produit aussi le **kit remis à
    l'installateur**, `Rendevo-kit-installation-<version>.zip` (archives, empreintes, procédure, guide simple,
    `reponses-modele.conf`) ; `--procedure-pdf` y ajoute la procédure en PDF.
  - **Guide d'installation simple** : certificat HTTPS définitif obtenu dès l'installation quand le site a son nom
    (réponse `letsencrypt`), marche à suivre pour un site resté en certificat provisoire, relecture des nouveaux
    réglages après la mise à jour.
  - **nginx** : page française « Fichier trop gros » (envoi de plus de 1 Mo) ; site par défaut qui refuse les noms
    inconnus (`resco-noms-inconnus.conf`) ; réseaux de supervision dans `resco-supervision.inc`, jamais remplacé.

### Modifié

- **Enregistrer un téléphone exige la boîte e-mail, même pour un compte local** : un lien reçu par e-mail
  (invitation, réinitialisation ou lien d'activation), puis le mot de passe. « Réinitialiser la double
  authentification » envoie aussitôt ce lien. Exceptions : le premier administrateur créé par `createadmin` garde
  7 jours pour activer son téléphone avec son seul mot de passe, `resetmfa --mot-de-passe-suffit` 3 jours.
  L'étape du code QR dure 20 minutes au lieu de 5, et le même code QR revient après une reconnexion dans le même
  navigateur.
- **Code de l'application redemandé** (si la dernière double authentification date de plus de 5 minutes) pour :
  l'export complet, donner le rôle Administrateur ou l'accès à toutes les coordonnées, changer l'adresse e-mail
  d'un compte, réinitialiser la double authentification, envoyer un lien de mot de passe, une invitation ou un lien
  d'activation. La page « Confirmez que c'est bien vous » garde la saisie et fonctionne sans JavaScript. « Changer
  de téléphone » demande un code à chaque fois.
- **Un nouvel envoi remplace l'ancien lien** (invitation, activation) ; changer l'adresse e-mail d'un compte annule
  aussi les liens déjà envoyés et arrête une activation commencée avec l'un d'eux (le message dit sur quel bouton
  cliquer pour en envoyer un à la nouvelle adresse).
- **Anti-robot** : calcul environ dix fois plus rapide sur un téléphone lent, défi renouvelé tout seul après
  15 minutes de formulaire ouvert, message sans jargon.
- **Saisie des familles** : le nom et le prénom de l'élève n'acceptent que des lettres (toutes les langues, prénoms
  persans et indiens compris) et les signes d'un nom (barre oblique d'un nom double comprise : « Dupont/Martin ») ; l'instrument et la classe refusent les adresses web, e-mail et
  les numéros de téléphone, mais acceptent les années scolaires (« 2025-2026 », « 2025 2026 ») et les abréviations.
  Les règles du téléphone sont les mêmes pour les familles et pour les agents.
- **Mise en page** : version intégrée qui montre le haut de la nouvelle page ; horaires plus haut sur téléphone ;
  cibles tactiles de 44 px ; sept jours visibles dès 360 px ; même calendrier pour réserver et pour déplacer.
- **Accessibilité** : tailles de texte qui suivent le réglage du navigateur, jamais sous 12 px ; champs mieux
  visibles ; plus de défilement de côté à 320 px ni en zoom à 200 % ; mode « contraste élevé » de Windows ; messages
  au début du contenu et lus aussitôt ; statut toujours lisible dans l'agenda ; en-tête qui s'agrandit pour un nom
  d'établissement long ; « d'Inès » au lieu de « de Inès ».
- **Page « Confidentialité »** : contact du délégué, durées réelles (sauvegardes, journaux du serveur), saisie gardée
  dans l'onglet ; mention des données lue avant le bouton de réservation. Les durées des sauvegardes et du journal
  système sont lues dans la configuration du serveur.
- **Journal de sécurité** entièrement en français ; aides des formulaires d'administration justes selon le rôle ;
  plus aucune commande du serveur à l'écran.
- **Rapports** : « Remplissage » sur un an dix fois plus rapide, « Annulations » allégé ; export complet écrit au
  fil de l'eau (la mémoire du serveur ne dépend plus du volume) ; fichiers téléchargés nommés « rendevo-… ».
- **File des e-mails** : les messages partent dans l'ordre ; un message devenu faux (rendez-vous annulé ou déplacé
  entre-temps) n'est jamais envoyé ; « Renvoyer » n'est plus proposé pour un tel message ; annuler un message demande
  une confirmation.
- **Mise à jour** : `upgrade.sh` et `install.sh` remplacent les fichiers nginx livrés s'ils n'ont pas été adaptés
  (ancienne version gardée, nouveau modèle déposé à côté d'un fichier adapté, avec la marche à suivre) ;
  `upgrade.sh` et `rollback.sh` reposent aussi les raccourcis des commandes (`resco-manage`,
  `resco-copie-hors-serveur`…), comme `install.sh`.
- **Sauvegardes** : les horaires et quotidiennes ont aussi un âge maximal (35 jours par défaut), pour que la durée
  annoncée aux familles tienne même après une panne.
- **Journal système** limité à 6 mois par l'installation et chaque mise à jour.
- Bibliothèque `pyasn1` 0.6.5.
- **Test de charge** : en recette, les comptes des agents simulés reçoivent un mot de passe et un secret tirés au
  hasard à chaque préparation, écrits seulement dans le fichier des créneaux.

### Corrigé

- **E-mails** : après une panne de messagerie, plus de « confirmé » reçu après « annulé », ni d'ancien horaire en
  dernier ; plus d'e-mail vers une adresse corrigée ; pas de rappel en double après une confirmation tardive ; un
  gestionnaire rattaché à un professeur n'éteint plus ses notifications ; un professeur parti n'est plus prévenu ;
  un auteur n'est plus prévenu de ses propres actions.
- **Familles** : deux liens personnels ouverts (deux enfants) n'agissent plus l'un sur l'autre ; « Vérifiez votre
  boîte e-mail » et « Renvoyer l'e-mail » restent utilisables jusqu'à l'échéance, même au-delà de 8 heures ; page
  « Le délai de confirmation est dépassé » cohérente, qui ne disparaît plus ; plafond de rendez-vous par adresse
  tenu pour deux demandes simultanées ; nuit du passage à l'heure d'hiver sans désordre.
- **Agents** : page du lien « je ne suis pas à l'origine de cette demande » qui dit la vérité sur le mot de passe ;
  textes justes pour une invitation expirée ; mêmes droits de départ pour un professeur, quel que soit le bouton
  utilisé pour créer son compte ; menu du professeur stable d'une page à l'autre ; aide du champ « Rôle » de
  nouveau juste ; deux imports de domaines faits dans la même minute bien distincts.
- **Export en ligne de commande** (`export_data`) : tout ou rien, plus aucun fichier tronqué sous un nom normal ;
  message en français qui dit quoi faire si la base ne répond pas, dès le lancement ou en cours de route.
- **Retour arrière** : `rollback.sh` vers une version dont la base n'a pas les migrations (retour à la version que
  l'on vient de quitter) mettait en service un code qui répondait par des erreurs ; il refuse désormais sans rien
  modifier et donne la commande `upgrade.sh` à lancer depuis l'archive de cette version, que rappelle aussi son
  message de fin. Plus de référence interne dans son aide.
- **Installation** : mot de passe administrateur refusé expliqué et redemandé ; base de données sur un autre
  serveur : sauvegarde et purge qui fonctionnent ; HSTS d'un an posé avec le vrai certificat ; une durée de journal
  mal écrite n'arrête pas l'installation ; procédure de fuite : la copie du journal de sécurité fonctionne.
- **Effacement à la demande** : une adresse corrigée par un agent est retrouvée.

### Sécurité

- **Recette** : `seed_demo` et la préparation du test de charge tirent au hasard mot de passe et secret de double
  authentification (plus aucun accès avec des valeurs connues de tous) et refusent une base qui contient des
  rendez-vous de vraies familles ; les comptes de démonstration restés avec les valeurs fixes sont alors bloqués.
- Le lien « je ne suis pas à l'origine de cette demande » a son propre jeton : il ne contient plus le lien de
  réinitialisation. « Mot de passe oublié » répond toujours dans le même temps (il ne révèle plus les adresses des
  agents).
- Nouveau secret du changement de téléphone chiffré dans la table des sessions.
- Anti-robot signé : un défi trafiqué ne provoque plus d'erreur du serveur.
- Noms d'élèves sans lien ni numéro : plus de texte d'hameçonnage recopié dans les e-mails du conservatoire.
- Une adresse déjà vérifiée ne se change plus depuis la page « merci » restée ouverte.
- Journal système : plus aucun numéro de rendez-vous à côté de l'adresse IP d'une famille, et 6 mois au plus.
- Cookie de protection des formulaires et cookie de la page « Vérifiez votre boîte e-mail » effacés à la fermeture
  du navigateur.
- Texte d'un e-mail annulé effacé aussitôt ; adresses de notification des professeurs limitées aux domaines réglés,
  contrôlées aussi à l'envoi.
- Consultations de la liste de blocage tracées au journal des consultations ; extrait du droit d'accès complété
  (adresses IP des actions de la famille, journal des consultations).
- Installation : mot de passe du relais jamais recopié dans le journal de l'assistant ; liens personnels absents du
  journal d'erreurs nginx après une mise à jour ; bases mises de côté par une restauration fermées aux autres
  comptes ; noms inconnus refusés par nginx ; empreinte du kit à comparer avant l'installation.
- `pyasn1` 0.6.5 (quatre avis de sécurité corrigés) ; fichiers servis au public sans chemins ni noms internes.

### Mise à jour

- **Migrations**, toutes **réversibles**, appliquées par `upgrade.sh` :
  - `core.0011_activation_telephone_par_mot_de_passe` : colonne facultative de l'activation du téléphone par le
    seul mot de passe. Un premier administrateur créé par `createadmin` qui ne s'est encore jamais connecté garde
    7 jours pour activer son téléphone avec son mot de passe. Retour arrière : la colonne disparaît.
  - `core.0012_domaines_notification_et_textes_annules` : réglage des domaines de notification (vide : rien ne
    change) ; le texte des e-mails déjà annulés est effacé. Retour arrière : le réglage disparaît, le texte effacé
    n'est pas restauré (ces messages ne repartent jamais).
  - `core.0013_declaration_accessibilite_et_delegue` : déclaration d'accessibilité et contact du délégué, avec des
    valeurs par défaut en base. Retour arrière : les textes saisis sont perdus, la page reprend le texte standard.
  - `core.0014_blocage_journal_et_adresses_normalisees` : réglage de conservation des adresses bloquées (12 mois),
    nouveau type « Liste de blocage » du journal des consultations, adresses des rendez-vous remises sous leur forme
    normalisée. Retour arrière : le réglage disparaît (les adresses bloquées ne sont plus retirées), les adresses
    normalisées restent (même boîte aux lettres).
  - `core.0015_index_date_historique` : un index sur la date de l'historique des rendez-vous. Retour arrière :
    l'index est supprimé.
- **Nouvelles variables** facultatives dans `/etc/resco/resco.env` (`docs/exploitation/configuration.md`, §3) :
  `RESCO_BACKUP_MAX_AGE_DAYS` (âge maximal des sauvegardes horaires et quotidiennes, par défaut
  `RESCO_BACKUP_KEEP_DAILY`, soit 35) et `RESCO_JOURNALD_MAX_RETENTION` (durée du journal système, `6month` par
  défaut). `RESCO_COPIE_PHRASE` (phrase de passe de `resco-copie-hors-serveur` pour un usage en script) ne s'inscrit
  **pas** dans ce fichier. L'application lit aussi `RESCO_BACKUP_*` et `RESCO_JOURNALD_MAX_RETENTION` pour annoncer
  les vraies durées : après une modification, `systemctl restart resco`.
- **Ce que fait `upgrade.sh`** : il remplace les fichiers nginx livrés qui n'ont pas été adaptés et reprend les
  lignes de supervision dans `resco-supervision.inc` ; il pose `/etc/systemd/journald.conf.d/10-resco.conf` (sauf
  durée déjà fixée par la DSI) ; il ajoute le droit de joindre une base sur un autre serveur à la sauvegarde et à la
  purge ; il pose les raccourcis des commandes qui manquent, dont `resco-copie-hors-serveur`. Détail :
  `docs/exploitation/mise-a-jour.md`, §15.
- **À faire par l'exploitant** :
  1. avant d'installer, comparer l'empreinte de l'archive, groupe par groupe, avec celle reçue par un autre canal ;
  2. si un fichier nginx avait été adapté à la main : reporter le modèle `.nouveau` déposé à côté (la mise à jour
     affiche la marche à suivre) ;
  3. une fois la supervision réglée sur le **nom** du site, activer le refus des noms inconnus (commande dans
     `mise-a-jour.md`, §15 ; il n'est pas activé d'office sur un serveur déjà installé) ;
  4. faire la première copie hors du serveur (`sudo resco-copie-hors-serveur --pour <compte>`), puis chaque
     semaine ; si la DSI copie déjà sauvegardes et clés, le noter une fois avec `--dsi` ;
  5. dans « Paramètres », faire relire par l'administrateur la déclaration d'accessibilité, le contact du délégué,
     les domaines de notification et la conservation des adresses bloquées ;
  6. en recette : supprimer les comptes de démonstration et de charge restés avec les anciennes valeurs
     (`sudo resco-manage seed_demo --retirer-comptes`).
- **Retour arrière puis retour à 0.4.0** : après un retour à une version 0.3.x (`rollback.sh`, qui annule les
  migrations 0011 à 0015), revenir à 0.4.0 se fait en relançant `./deploy/upgrade.sh` depuis l'archive 0.4.0
  décompressée, **pas** avec le `rollback.sh` de la version 0.3.x : celui-ci n'applique pas les migrations et le
  site répondrait par des erreurs (`mise-a-jour.md`, §7, dit aussi comment s'en sortir si c'est déjà fait).
- **Agents** : un compte local sans téléphone enregistré (double authentification réinitialisée avant la mise à jour,
  ou invitation acceptée sans activation finie) passe désormais par un lien reçu par e-mail : l'agent clique
  « M'envoyer le lien d'activation » après son mot de passe, ou l'administrateur clique « Envoyer le lien
  d'activation » sur sa fiche. Les agents déjà connectés gardent leur session.

## [0.3.1] à [0.3.4] - octobre 2026 (versions de travail, regroupées)

> **Entrée regroupée.** Ces quatre numéros n'avaient pas d'entrée propre : tout ce qui suit était noté sous
> « Non publié ». D'après l'historique du dépôt, le fichier `VERSION` est passé à 0.3.1 le 23/10/2026 (import d'un
> fichier de domaines dans la liste de blocage, avec tout le travail fait depuis la 0.3.0 : annuaire, compte
> Microsoft, sécurité des comptes, données personnelles, sessions simultanées, confirmation par e-mail, assistant
> d'installation, nom Rendevo…), à 0.3.2 le même jour (renvoi et annulation des e-mails de la file), à 0.3.3 le
> 27/10/2026 (annuler le lien de réinitialisation depuis l'e-mail) et à 0.3.4 le même jour (professeurs reliés à un
> compte, professeur limité à son agenda). Ces dates sont celles du changement du numéro dans le dépôt, pas d'une
> livraison en production.

> **Une seule version, connexion par l'annuaire inactive.** La connexion par l'annuaire est livrée **désactivée** :
> tant que `RESCO_LDAP_URI` est vide, elle n'a aucune page de connexion, aucun texte et la bibliothèque `ldap3` n'est
> même pas chargée (vérifié par des tests). Elle ne s'active qu'après l'accord écrit de la DSI et du RSSI (porte G0
> de `docs/cadrage/05-connexion-annuaire.md`, guide `docs/exploitation/annuaire-ldap.md`). Les migrations s'appliquent
> dans l'ordre `0002` (annuaire), `0003` (annulation en masse et liste de blocage), `0004` (sécurité des comptes des
> agents), `0005` (connexion par le compte Microsoft, inactive tant que `RESCO_OIDC_ISSUER` est vide), `0006`
> (journal des consultations et reçus des demandes RGPD), `0007` (sessions simultanées des agents), `0008`
> (confirmation par e-mail des réservations, désactivée par défaut), `0009` (annulation des liens envoyés aux agents)
> puis `0010` (périmètre des professeurs).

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
