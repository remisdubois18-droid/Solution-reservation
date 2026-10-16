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

### Ajouté

- **Licence et propriété du code** (ENF-02) : licence d'utilisation gratuite propriétaire (`LICENSE`,
  `LicenseRef-Resco-Usage-Collectivite`, ni libre ni cédée) et projet de convention avec la collectivité
  (`docs/juridique/`), à faire relire par le service juridique et à signer avant la mise en production ;
  `LICENSE`, `THIRD-PARTY-NOTICES.md` et `docs/juridique` sont inclus dans l'archive de livraison.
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

### Modifié

- Les adresses e-mail des nouvelles réservations sont enregistrées sous forme normalisée (Unicode NFKC, minuscules,
  domaine en ASCII) : le quota par adresse, la recherche et la liste de blocage ne peuvent plus être contournés par
  des lettres « pleine chasse » ou un domaine accentué.
- L'effacement à la demande (`erase_personal_data`) verrouille les professeurs puis les rendez-vous par identifiant
  (même ordre que le reste de l'application) et retire l'adresse des critères des annulations en masse.

### Mise à jour

- Migration `core/0003_blocage_annulation_masse` : création de deux tables (`BulkCancellation`, `BlockedEmail`),
  **réversible**.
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
