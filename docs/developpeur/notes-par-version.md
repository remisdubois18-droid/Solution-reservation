# Notes techniques par version (guide développeur)

> Annexe du [guide de reprise](../reprise-developpeur.md), qui est rangé par sujet. Ces notes, écrites au fil des
> versions, disent ce qui a changé pour un développeur à chaque version ; elles restent valables tant que le guide ou
> le code ne disent pas autre chose. Pour l'historique fonctionnel, voir [CHANGELOG.md](../../CHANGELOG.md).

## Version 1.1.0 : ce qui change pour un développeur

Nouveautés compatibles : administrateur relié à l'annuaire ou au compte Microsoft, mode de connexion à l'ajout d'un
professeur, page « Droits de chaque rôle ».

- **Administrateur hors compte local** : la contrainte `staffuser_admin_is_local` est retirée (migration réversible
  `core 0035_administrateur_annuaire` ; son retour échoue tant qu'un administrateur n'est pas local, ce que l'essai
  à blanc de `rollback.sh` détecte). La règle devient « au moins un administrateur actif en compte local » (le compte
  de secours), tenue par l'application : `accounts.services.last_local_admin` (avec verrou dans
  `switch_auth_source`) et `last_local_admin_message`, et `administration.forms_admin.check_admin_guard` (changement de
  rôle, désactivation, suppression). `ldap_check` et `oidc_check` comptaient déjà les seuls administrateurs locaux.
- **« Ajouter un professeur »** : `TeacherCreateForm` reçoit les mêmes champs de connexion que `AccountForm`
  (`add_connection_fields` : « Mode de connexion », « Adresse dans l'annuaire », « ID d'objet », seulement si
  l'annuaire ou Microsoft est en service). `teacher_create` crée le compte puis appelle `switch_auth_source`
  (e-mail d'activation) ou `send_invitation` (compte local) ; un conflit d'unicité passe par
  `TeacherCreateForm.explain_conflict`.
- **Tableau des droits** : `administration/roles.py` est la seule source du tableau (page
  `administration:roles`, gabarit `admin_roles.html`). Le §2.2 bis du guide de l'administrateur en reprend chaque
  ligne mot pour mot : `administration/tests/test_admin_droits_roles.py` le vérifie, et confronte les cases aux
  fonctions de `core/permissions.py`. Une règle de droits qui change se change donc à trois endroits : le code, `roles.py`
  et le guide (les tests signalent l'oubli).

## Version 1.0.0 : ce qui change pour un développeur

Première version stable : la 0.7.0-rc12 figée comme base de référence. Aucune migration, aucun changement de code
de l'application.

- **Numéro** : `VERSION` vaut 1.0.0 ; ordre 0.7.0-rc12 < 0.7.0 < 1.0.0 (`scripts/tests/test_versions.sh`). Les
  versions suivantes suivent SemVer : correctif 1.0.x, nouveauté compatible 1.x.0.
- **Dossier d'exploitation** : version 1.0, validée (pastille verte : `.pastille.vert`, mise en forme par
  `scripts/dossier/filtre-word.lua` et `scripts/dossier/mise-en-forme-word.py`).
- **Base de référence** : toute évolution part de cette version ; une modification passe par la rubrique « Non
  publié » du `CHANGELOG.md`, puis un nouveau numéro et un nouveau kit.

## Version 0.7.0-rc12 : ce qui change pour un développeur

Douzième version candidate : la 0.7.0-rc11, avec un kit rangé en deux parties. Aucune migration, aucun changement de
l'application.

- **`scripts/build_release.sh`** : le kit `kit-RESCO-<version>.zip` contient `LISEZMOI.txt`, `serveur/` (archive
  d'installation, script de mise à jour sans question, `reponses-modele.conf`, `domaines-email-temporaires.txt`, et
  un `SHA256SUMS` propre à ces quatre fichiers, signé avec `--cle-signature`) et `documentation/` (dossier
  d'exploitation en PDF, guides, `code-source/` avec l'archive des sources). `make_zip` range aussi les
  sous-dossiers. `dist/` ne change pas (deux archives, `SHA256SUMS` des deux, signature).
- **Scripts** : aucun changement de fonctionnement. `resco-mise-a-jour` et le script de mise à jour sans question
  cherchaient déjà le kit sur trois niveaux de dossiers dans `/root`, et `SHA256SUMS` à côté de l'archive.
  `deploy/rollback.sh` cite le dossier de l'archive d'une version selon le rangement de son kit (`dossier_du_kit` :
  `serveur/` depuis la 0.7.0-rc12, la racine du kit avant). En-têtes et messages : `/root/kit-RESCO-<version>/serveur`.
- **Tests** : `scripts/tests/test_mise_a_jour.sh` et `scripts/tests/test_mise_a_jour_automatique.sh` utilisent le
  nouveau rangement ; ordre des versions 0.7.0-rc11 < 0.7.0-rc12 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc11 : ce qui change pour un développeur

Onzième version candidate : la 0.7.0-rc10, plus trois scripts de réglage séparés. Aucune migration.

- **`deploy/regler-ouverture.sh`, `deploy/regler-annuaire.sh`, `deploy/regler-systeme.sh`** : enveloppes minces
  (aide propre, puis `exec deploy/assistant.sh --partie <partie> "$@"`). Toute la logique reste dans
  `deploy/assistant.sh`, pour que les questions, contrôles et messages soient ceux de l'installation complète.
- **`deploy/assistant.sh`** : option `--partie annuaire|ouverture|systeme` ; `main` fait les contrôles et la lecture des
  réponses (ou des réglages en place), puis appelle `partie_annuaire`, `partie_ouverture` ou `partie_systeme`.
  Nouvelles fonctions : `installation_en_place`, `confirmer`, `bilan_partie`, `redemarrer_application`,
  `frontal_en_place`, `meme_liste`, `ecrire_site_nginx` (site nginx réécrit d'après `resco.conf` ou
  `resco-frontal.conf`, ancien gardé en `resco.avant-<date>`, tout remis si `nginx -t` refuse), `paquet_installe`,
  `base_presente`, liste `PAQUETS_SYSTEME`. `bilan` cite `SCRIPT_A_RELANCER`. Dans `demander`, la réponse `aucun`
  efface une valeur proposée quand le validateur accepte le vide. Journal : `/root/resco-regler-<partie>-<date>.log`.
- **`deploy/desinstaller.sh`** : `ecrire_reglages_gardes` ne s'arrête plus (pipefail) quand `/etc/hosts` n'a pas de
  ligne de l'assistant pour le contrôleur de l'annuaire.
- **`scripts/build_release.sh`** : les trois scripts font partie des fichiers indispensables de l'archive.
- **Tests** : `scripts/tests/test_assistant.sh`, partie 14 (enveloppes, passage derrière le relais et retour, refus de
  nginx, changement de nom, annuaire seul, système seul) ; `scripts/tests/test_desinstaller.sh` (réglages en place
  sans ligne dans `/etc/hosts`).
- **Ordre des versions** : 0.7.0-rc10 < 0.7.0-rc11 < 0.7.0 (`scripts/tests/test_versions.sh`).
- **Dépendances** : Django 5.2.20 (correctifs de sécurité ; `pip-audit` refusait la 5.2.19). `requirements.in`,
  `requirements.txt` (bloc Django seul), `core/third_party.py` et `THIRD-PARTY-NOTICES.md` suivent.

## Version 0.7.0-rc10 : ce qui change pour un développeur

Dixième version candidate : la 0.7.0-rc9, plus une seule page de connexion pour les comptes locaux et les comptes de
l'annuaire. Aucune migration.

- **`accounts/views.py`** : `login_view` appelle `_directory_first_step` pour un compte de l'annuaire (fonction
  activée) : `_ldap_account_refusal` sans réseau (empreinte factice), `_check_directory_password`, puis
  `start_pre_mfa` et `mfa_verify` / `mfa_recovery` comme un compte local. `login_page_for` ne renvoie plus vers une
  page de l'annuaire ; `core/middleware.py` (`LOGIN_PAGES`) de même. `ldap_login_view` et `ldap_recovery_login_view`
  ne font plus que rediriger (404 si la fonction est désactivée). Retirés : `_ldap_login`, `_ldap_code_refusal`,
  `_ldap_recovery_refusal`, `LdapLoginForm`, `LdapRecoveryLoginForm`, `LDAP_LOGIN_FAILED_MESSAGE`, gabarits
  `ldap_login.html` et `ldap_recovery.html`.
- **Tests** : `accounts/tests/test_login_ldap.py` et `test_recovery_ldap.py` réécrits ; aide `ldap_login()` dans
  `accounts/tests/ldap_helpers.py` (mot de passe puis code).
- **Ordre des versions** : 0.7.0-rc9 < 0.7.0-rc10 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc9 : ce qui change pour un développeur

Neuvième version candidate : la 0.7.0-rc8, plus une liaison à l'annuaire sans chiffrement, sur décision de la DSI.
Aucune migration.

- **`RESCO_LDAP_TLS`** (`resco/settings.py`, dixième réglage `RESCO_LDAP_*`) : vide ou `oui` = chiffrement
  obligatoire (inchangé) ; `non` = liaison en clair. `accounts/directory.py` : `_tls_choice()`, `is_plaintext()`
  (retirée depuis, elle ne servait qu'aux tests),
  champ `_Config.encrypted` ; `_new_connection` ne crée alors aucun `ldap3.Tls`, `_establish` ne fait ni StartTLS ni
  contrôle du SAN ; `RESCO_LDAP_CA_FILE` est ignorée ; `non` avec `ldaps://` est un problème de configuration.
  `ldap_check` : étape « autorite » remplacée par un avertissement (`PLAINTEXT_WARNING`), transport en
  avertissement, explication du code 8 en clair. Tests : `accounts/tests/test_directory_sans_chiffrement.py`.
- **Assistant** (`deploy/assistant.sh`) : clé `ANNUAIRE_SANS_CHIFFREMENT` (`demander_chiffrement_annuaire`), posée
  seulement avec `ldap://` ; `regler_annuaire` écrit `RESCO_LDAP_TLS=non` sans déposer d'autorité, ou vide la
  variable. Tests : `scripts/tests/test_assistant.sh`.
- **Ordre des versions** : 0.7.0-rc8 < 0.7.0-rc9 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc8 : ce qui change pour un développeur

Huitième version candidate : la 0.7.0-rc7, plus un mot de passe du compte de service de l'annuaire qui peut contenir
`$` et `#`. Aucune migration.

- **Caractères refusés dans `RESCO_LDAP_BIND_PASSWORD`** : `accounts/directory.py` (`_ENV_FILE_UNSAFE`) et
  `deploy/assistant.sh` (`valide_mdp_annuaire`) ne refusent plus que `"`, `'`, `\`, les caractères de contrôle et
  une espace au début ou à la fin. `$` et `#` sont sûrs dans `resco.env` écrit sans guillemets : `EnvironmentFile` de
  systemd ne développe pas `$` et ne lit `#` comme commentaire qu'en début de ligne ; `load_env_file`
  (`scripts/lib/common.sh`) lit la ligne telle quelle. Tests : `accounts/tests/test_directory.py`,
  `scripts/tests/test_assistant.sh` (écriture par `ecrire_reglage`, relecture identique par `load_env_file`).
- **Ordre des versions** : 0.7.0-rc7 < 0.7.0-rc8 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc7 : ce qui change pour un développeur

Septième version candidate : la 0.7.0-rc6, plus un agenda toujours affiché et des champs alignés. Aucune migration.

- **Agenda toujours affiché** (`staff/views.py`, `staff/templates/staff/agenda.html`) : la grille n'est plus
  conditionnée par `can_add_here` ; seuls « Ajouter » sous les jours et le clic sur les heures le restent (semaine pas
  entièrement passée, agenda géré). Sans professeur visible, une courte phrase « Aucun professeur pour l'instant ».
  Le menu « Ajouter ou modifier » (`staff.agenda_edit.edit_menu`) reçoit `teacher_url` (entrée « Un professeur »,
  administrateur seulement) ; « Les catégories de l'agenda » est aussi proposée à l'administrateur sans agenda géré.
  Tests : `staff/tests/test_agenda_tablette.py` (`AgendaSansProfesseurTests`), `test_agenda_modifiable_relecture.py`.
- **Alignement des champs côte à côte** (`core/static/resco/css/app.css`, « Champs côte à côte ») : dans
  `.form-grid`, `.period-grid`, `.builder-grid` et `.filter-bar`, la case à remplir prend `margin-top:auto` (libellés
  en haut, cases en bas), seulement dans un conteneur où aucune aide ni erreur n'est écrite APRÈS la case (`:has()`).
  `staff/templates/staff/_field.html` écrit donc l'aide avant la case, comme `administration/admin_field.html` et
  `reports/_field.html`. `.filter-bar` passe en `align-items:stretch`, ses boutons restent en bas.
- **Ordre des versions** : 0.7.0-rc6 < 0.7.0-rc7 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc6 : ce qui change pour un développeur

Sixième version candidate : la 0.7.0-rc5, plus les textes du site modifiables dans le navigateur. Une migration
(`0034`). **Chaque kit remis porte un nouveau numéro** (fichier `VERSION`) : une version installée n'est jamais
remplacée par une autre du même numéro (dossier `/opt/resco/releases/<version>`).

- **Textes du site** (Administration → Réglages → Textes du site) : `core/site_texts.py` liste chaque texte
  modifiable (`TEXTS` : clé, place, libellé, texte d'origine recopié du gabarit mot pour mot, genre `LINE`, `TEXT` ou
  `LIST`, variables `{date}`/`{heure}` permises, facultatif ou non) ; un texte modifié est une ligne de
  `core.models.SiteText` (clé, texte, auteur, date), « Remettre le texte d'origine » la supprime. Les gabarits
  l'affichent avec `{% texte "clé" date=… heure=… %}` (`core/templatetags/resco.py` ; HTML échappé, sauts de ligne en
  `<br>` ; e-mails en texte brut) et `{% texte_present "clé" as var %}` (encadré seulement si le texte est rempli).
  Lecture en base : une fois par page (`request._resco_texts`), une fois par e-mail, une fois pour toute une série
  dans un bloc `site_texts.shared()` (annulation en masse, `cancel_many`). Saisie vérifiée par `site_texts.check()`
  (longueur, variables connues, motifs : 10 au plus, « Autre » refusé car toujours ajouté). Motifs d'annulation :
  `site_texts.cancel_reasons()`, valeur envoyée = libellé simplifié (`slugify`), « autre » toujours en dernier
  (`personal/forms.py`, `CancelForm`). Pages : `administration/views_texts.py`, `forms_texts.py`, gabarits
  `admin_texts*.html` ; journal : `admin_site_text_updated` (avant/après), `admin_site_text_reset`.
- **Droit de modifier les textes** : `StaffUser.can_edit_texts`, vérifié par `core.permissions.can_edit_texts`
  (administrateur ET droit). Case « Modifier les textes du site » du formulaire des comptes (`AccountForm`,
  `administration/forms_admin.py`), affichée pour le rôle Administrateur et remise à faux pour un autre rôle dans
  `clean()` ; elle fait partie de `RIGHTS_FIELDS` (journal `admin_rights_changed`, « non → oui »). Un administrateur
  sans ce droit voit la page `admin_texts_forbidden.html` (403), avec un lien vers sa fiche. Migration
  `core.0034_textes_du_site` (champ et table ; retour : tout disparaît).
- **Ajouter un texte modifiable** : une entrée dans `TEXTS` (texte d'origine = celui du gabarit), puis la balise
  `{% texte "clé" %}` à sa place. `core/tests/test_textes_du_site.py` vérifie que chaque clé sert dans un gabarit, que
  chaque balise vise une clé connue et que les textes d'origine passent la vérification ;
  `administration/tests/test_admin_textes.py` couvre la page, le droit et le journal.
- **Aide dans l'outil** : « Que voulez-vous faire ? » a un groupe « Aide » (`administration/views_guides.py`, `GUIDES`)
  qui sert les guides de `docs/utilisateur/` en texte brut aux administrateurs (`/gestion/administration/guides/<nom>`).
- **Kit** : `scripts/build_release.sh` ajoute `docs/utilisateur/guide-administrateur.md` sous le nom
  `GUIDE-ADMINISTRATEUR.md`.
- **Kit au même numéro** : `scripts/mise_a_jour.sh` (`kit_build_commit`, `installed_build_commit`) compare la ligne
  `commit=` de `BUILD-INFO` dans l'archive du kit (lue avec `tar -O`, sans rien extraire) et dans la version en
  service : différente, le kit est refusé (`RENDEVO_CODE=1`) au lieu de « déjà à jour » ; inconnue d'un côté, rien ne
  change. `deploy/upgrade.sh` fait la même comparaison avant de dire « déjà en service ». Tests :
  `scripts/tests/test_mise_a_jour.sh` (faux kits avec `KIT_COMMIT`) et `scripts/tests/test_retour_et_mise_a_jour.sh`
  (cas 10).
- **Professeur relié à un compte existant** : `TeacherCreateForm` (`administration/forms_admin.py`) garde dans
  `existing_account` le compte qui a déjà l'adresse saisie (sans professeur associé ; déjà relié : refus) et exige la
  case `link_account`, affichée seulement dans ce cas ; `link_existing_account` (`administration/views_teachers.py`)
  crée la fiche et la relie, Lecteur → Professeur (choix « Agendas » et « Coordonnées » de la page), gestionnaire
  limité : fiche ajoutée à `perimeter` ; aucune invitation ; journal `admin_teacher_created` et
  `admin_rights_changed`. Tests : `TeacherLinkedToExistingAccountTests` (`administration/tests/test_admin_teachers.py`).
- **Ordre des versions** : 0.7.0-rc5 < 0.7.0-rc6 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc5 : ce qui change pour un développeur

Cinquième version candidate : la 0.7.0-rc4, plus la désinstallation complète et la réinstallation avec les réglages
gardés, et la page « Confidentialité » reprise du texte du délégué à la protection des données. Une migration
(`0033`).

- **Désinstallation** : `deploy/desinstaller.sh` (tout dans `main()`, pour pouvoir supprimer `/opt/resco` même lancé
  depuis `/opt/resco/current/deploy`). Inventaire, confirmation par le nom du site, puis services (`resco*`, liens
  d'activation compris), site nginx et ses fichiers, base et rôle (`pg_admin`, jamais une base distante),
  application, configuration (sauf `signataires-autorises`), sauvegardes, commandes (liens seulement), ligne du
  contrôleur dans `/etc/hosts`, utilisateur ; contrôle final. Garde le certificat (sauf le temporaire), le pare-feu,
  l'heure, les mises à jour automatiques, la durée du journal système. Chaque emplacement se remplace par une variable
  d'environnement (`RESCO_NGINX_DIR`, `RESCO_TLS_DIR`, `RESCO_HOSTS_FILE`…), pour le test.
- **Réglages gardés** : `ecrire_reglages_gardes` écrit `$RESCO_REGLAGES_GARDES` (`/root/rendevo-reglages-gardes.conf`,
  0600) au format du fichier de réponses de l'assistant, sans aucun secret, et copie l'autorité de l'annuaire dans
  `$RESCO_ANNUAIRE_GARDEE`. Les réglages supplémentaires sont ceux que `reglage_a_reprendre` (`scripts/lib/common.sh`)
  accepte : jamais un secret (`PASSWORD`, `SECRET`, `TOKEN`, `_KEY`, `_KEYS`), ni un réglage repris par une question
  ou écrit par l'installation, ni la base, ni `RESCO_STATIC_ROOT`, ni la connexion Microsoft (notée en commentaire).
- **Assistant** : `lire_reglages_gardes` (questions à l'écran seulement) remplit `GARDES`, qui remplace la valeur par
  défaut dans `demander` ; le filtre de l'annuaire gardé (`FILTRE_GARDE`) n'est proposé que sans groupe tapé ;
  `recopier_supplements` écrit les réglages supplémentaires absents de `resco.env` (aussi les lignes `RESCO_…` d'un
  fichier de réponses) ; `copier_certificat` réinstalle un certificat déjà dans `/etc/ssl/resco` sans le copier sur
  lui-même. Le fichier des réglages gardés est supprimé à la fin d'une installation réussie.
- **Relance sur un serveur installé** : sans réglages gardés, `proposer_reglages_en_place` appelle
  `deploy/desinstaller.sh --reglages-seulement FICHIER` (ne supprime rien, entrée fermée ; `reglages_en_place` écrit
  le même fichier qu'à la désinstallation, sans copier l'autorité de l'annuaire), puis `lire_reglages_gardes FICHIER`
  (sans les clés `ANNUAIRE*`, que `demander_annuaire` propose déjà ; `GARDES_LUS` reste à 0, rien n'est supprimé à
  la fin). `mdp_smtp_gardable` : Entrée au mot de passe du relais garde celui de `resco.env` pour le même
  identifiant.
- **Test** : `scripts/tests/test_desinstaller.sh` (faux serveur dans un dossier de test ; faux `systemctl`, `nginx`,
  `certbot`, `getent`, `userdel`, `groupdel` et `psql` par `RESCO_PG_ADMIN_CMD` ; utilisateur système inexistant).
- **Fin de l'assistant** : `bilan TITRE` affiche `Vérifications réussies : N    Échecs : N`, puis l'adresse du site et
  celle de la connexion des agents ; plus aucune liste de gestes à faire. `resultat 1` est réservé aux vraies pannes ;
  un choix fait aux questions (certificat temporaire, essai sur adresse IP, aucun relais d'envoi) passe par
  `remarque` (ligne `!`, compteur `RESULTATS_REMARQUES`, jamais un échec). `nom_vers_une_autre_machine` signale, sans
  relais déclaré, un nom de site qui mène à une autre adresse que le serveur (relais de la DSI non déclaré). Derrière
  un relais (`derriere_frontal`), le bloc de `afficher_infos_relais` (`scripts/lib/frontal.sh`) vient juste avant le
  bilan. `install.sh --par-assistant` n'affiche plus sa propre liste de fin. Aucun message ne cite `sudo` : tout se
  fait en root (`require_root` dit `su -`).
- **Coordonnées du conservatoire** : questions `CONTACT_TELEPHONE` et `CONTACT_EMAIL` (`demander_contact` ; à
  l'écran, valeur proposée `CONTACT_TELEPHONE_PUBLIE` / `CONTACT_EMAIL_PUBLIE`, celles du site du conservatoire, ou
  celle déjà enregistrée à la relance ; écrites aussi dans le modèle `--modele` ; avec un fichier de réponses, une clé
  absente ne change rien), enregistrées par `enregistrer_contact` avec la commande
  `resco-manage contact [--email E] [--telephone T]` (`administration/management/commands/contact.py` : mêmes règles
  que la page Réglages, option absente = valeur gardée, option vide = valeur effacée, journal
  `admin_settings_updated` avec `source="contact"` seulement si une valeur change). La désinstallation les garde
  (`coordonnees_conservatoire`).
- **`resco.env`** : modèle sans réglage en commentaire, une ligne active par réglage courant ; dans `resco/settings.py`,
  `env`, `env_bool` et `env_list` traitent une valeur vide comme absente (valeur par défaut). `ranger_fichier_env
  MODELE` (`scripts/lib/common.sh`), appelée par `install.sh` sur un fichier existant, le réécrit dans l'ordre du
  modèle (dernière ligne retenue pour chaque nom, réglages hors modèle à la fin, commentaires retirés) et ne le
  remplace que si `valeurs_env` relit exactement les mêmes valeurs (codes 0, 2 = déjà en ordre, 1 = rien changé).
  Tests : `scripts/tests/test_cles_env.sh` (cas 8 à 10), `core.tests.test_ldap_settings.EnvExampleTests`.
- **Page « Confidentialité »** (`core/templates/resco/privacy.html`) : texte du délégué à la protection des données
  (base légale : intérêt légitime ; droits exercés en contactant le conservatoire). Nouveau
  réglage `SiteSettings.controller_name` (« responsable du traitement », sujet « Informations aux familles »,
  obligatoire) ; `dpo_contact` vaut au départ l'adresse du délégué (`CONTROLLER_NAME` et `DPO_CONTACT` dans
  `core/models.py`). Encadré `.delegue-box` en haut de page, adresse en lien `mailto:` (filtre `email_links`), avec le
  texte standard comme avec celui de l'administrateur. Migration `core.0033_responsable_et_delegue` : ajoute le champ,
  remplit `dpo_contact` s'il est vide (un contact saisi reste) ; au retour, le champ disparaît et le contact garde sa
  valeur. Tests : `core/tests/test_mentions_du_delegue.py`.
- **Kit** : `scripts/build_release.sh` ajoute `docs/exploitation/repartir-de-zero.md` au kit d'installation, sous le
  nom `GUIDE-TOUT-EFFACER-ET-REINSTALLER.md`.
- **Ordre des versions** : 0.7.0-rc4 < 0.7.0-rc5 < 0.7.0 (`scripts/tests/test_versions.sh`).

## Version 0.7.0-rc4 : ce qui change pour un développeur

Quatrième version candidate : la 0.7.0-rc3, plus le relais de la DSI, l'annuaire dans l'assistant d'installation, une
fiche par inscrit et les demandes des familles sur leurs données.

- **Relais de la DSI (Nginx Proxy Manager)** : `scripts/lib/frontal.sh` (`afficher_infos_relais` : nom du site, adresses
  IPv4 internes, protocole et port lus dans le site nginx en place et comparés à l'écoute réelle), appelé à la fin de
  `deploy/install.sh` et par `scripts/infos_relais.sh` (raccourci `resco-infos-relais`, posé par `install.sh` et
  `scripts/lib/release.sh`). Test : `scripts/tests/test_infos_relais.sh`.
- **Annuaire dans l'assistant** : `deploy/assistant.sh` (`demander_annuaire`, `regler_annuaire`, `verifier_annuaire`,
  `rappel_annuaire` ; contrôles `uri_annuaire`, `filtre_annuaire`, `attribut_annuaire`… alignés sur ceux de
  l'application). Clés `ANNUAIRE_…` facultatives dans le fichier de réponses. Test : `scripts/tests/test_assistant.sh`.
- **Fiche par inscrit** : `administration/families.py` (`family_rows` pour la liste, `family_of` pour une fiche,
  regroupée par adresse e-mail à partir du numéro interne d'un rendez-vous ; `pending_rows` pour les demandes en
  attente) ; vues dans `administration/views_rgpd.py` (page « Demandes des familles », fiche, export, anonymisation,
  qui reprennent les protections de l'extrait et de l'effacement) ; journal des consultations : type `family`
  (`core.0031_journal_fiche_inscrit`, libellés seulement). Test : `administration/tests/test_rgpd_fiches.py`.
- **Demandes des familles** : modèle `FamilyRequest` (`core/models.py`, `core.0032_demandes_des_familles`) ; service
  `core/services/family_requests.py` (`submit`, `pending`, `answer_by` : un mois, `mark_handled`,
  `handle_access_requests` appelé quand l'extrait est produit) ; page de la famille `personal/views_privacy.py` et
  `personal/forms.py` (`PrivacyRequestForm`) ; e-mail à chaque compte qui peut traiter la demande
  (`core.permissions.can_handle_privacy_requests` : « Données personnelles » en Modification et « Toutes les
  coordonnées », donc le DPO et l'administrateur qui les a ; audit RGP-10)
  (`core/templates/emails/staff_family_request.txt`, sans nom ni coordonnée). Page « À traiter » :
  `administration/todo.py` (élément `family_request` et nombre dans l'onglet, seulement pour ces mêmes comptes).
  Tests : `personal/tests/test_demande_donnees.py`, `administration/tests/test_rgpd_demandes.py`.
- **Page Confidentialité** : `core/templates/resco/privacy.html` et `_privacy_rights.html` (partie « Pour exercer vos
  droits » toujours ajoutée sous le texte de l'administrateur, contact du délégué toujours affiché) ; filtre
  `email_links` (`core/templatetags/resco.py`). Test : `core/tests/test_declarations.py`.
- **Migrations** : `0031` et `0032`, numérotées après celles de la 0.7.0-rc3 ; retour vers la rc3 : `rollback.sh`
  annule `0032` (table supprimée, demandes perdues) puis `0031`.
- **Ordre des versions** : 0.7.0-rc3 < 0.7.0-rc4 < 0.7.0 (`scripts/tests/test_versions.sh`).
- **État de la branche** : la 0.7.0-rc4 réunit la 0.7.0-rc3 (`27c058a`) et les travaux de la PR n° 8 (`0abdca1`).

## Version 0.7.0-rc3 : ce qui change pour un développeur

Troisième version candidate : demandes du conservatoire du 2 décembre 2026.

- **Instruments** : `core/instruments.py` (liste de départ : « Violoncelle » après « Alto », « Autre » à la fin, au
  singulier : la famille choisit un seul instrument) et `core.0029_instruments_violoncelle_et_autre` (données
  seulement ; libellés écrits dans la migration ; retour : retire les deux s'ils viennent de la liste de départ, ne
  sont pas retirés et ne servent à aucun rendez-vous). Test : `core/tests/test_instruments_depart.py` (0018 puis 0029
  = liste du code ; écritures voisines « violoncelle », « Autres » non doublées ; aller-retour).
- **Motif d'annulation** :
  - familles : `personal/forms.py` (`CancelForm` : `motif` parmi `CANCEL_REASONS`, `precision` obligatoire avec
    « autre », 150 caractères ; `reason()` écrit « Annulé par la famille : … » dans `Booking.cancellation_reason`) ;
    `personal/views.py` (`perform_cancel` : une version périmée garde l'ancien message de conflit, avant toute erreur
    de motif ; sinon la page est rendue de nouveau avec le résumé des erreurs) ;
  - agents : `staff/forms.py` (`CancelForm.motif` obligatoire) ;
  - e-mail au professeur : `core/templates/emails/teacher_event.txt` (« Motif de l'annulation », sauf remplacement).
  Tests : `personal/tests/test_cancel.py` (`CancelReasonTests`), `staff/tests/test_cancel.py`. Le registre des
  traitements laisse au DPO l'appréciation de « Maladie ».
- **« Accompagnement » retiré** : `core.0030_nom_du_service_reservation_de_creneaux` (valeur par défaut de
  `SiteSettings.service_name` ; `RunPython` qui ne renomme que la valeur exacte « Accompagnement musical », retour
  symétrique). Gabarits des e-mails aux familles, `public/templates/public/home.html` (plus de surtitre ; discipline
  affichée seulement si renseignée), `seed_demo` (disciplines Piano, Cordes, Chant). Test :
  `core/tests/test_nom_du_service.py`.
- **Saisie depuis un agenda consulté** (`staff/actions.py`, `booking_create`) : la page s'ouvre pour tout agent qui
  consulte au moins un agenda ouvert (`visible_teachers`) ; refus 403 seulement s'il n'y en a aucun. Pour un agenda
  consulté sans être géré (`snapshot.managed`) : `create_booking(..., allow_replace=False, allow_personal=False)`
  (`SlotUnavailable` si le créneau est un « Déjà réservé » remplaçable, `PersonalSlotConflict` rendu comme créneau
  indisponible), ni catégorie ni couleur, créneaux libres seulement dans le choix (`include_replaceable`,
  `include_personal` faux), phrase `read_only_teacher` en haut de la page. Agenda : `free_slot_rows(..., can_book=True)`
  donne un `create_url` sans `actions_url` (`staff/agenda_edit.py`) ; `staff/prioritaires.py` idem pour les créneaux
  prioritaires ; `FreeRange.opens_dialog` (`staff/display.py`) : la vue Liste ouvre la saisie comme une page.
  `agenda.html` : pour une case sans `actions_url`, pas de `data-booking-link`, `data-can-edit`, `data-copyable`,
  `data-resizable` ni `data-opening-id` (ni fenêtre, ni glisser, ni copie). Menu « Ajouter ou modifier » inchangé
  (« Un rendez-vous » seulement pour qui gère au moins un agenda). Tests : `staff/tests/test_create.py`,
  `staff/tests/test_creneaux_prioritaires.py` (lecteur sur un créneau prioritaire libre ; pas de remplacement d'un
  « Non », même par une demande fabriquée), `staff/tests/test_agenda_modifiable.py` (`ReadOnlyAgendaTests`),
  `staff/tests/test_agenda_tablette_js.py` (« Nouveau rendez-vous » pour le lecteur).
- **Textes des rôles** : `administration/forms_admin.py` (`ROLE_MORE_HELP`, `ALL_TEACHERS_LABELS`, case « Voir aussi
  tous les agendas de ses collègues (sans les gérer) ») et la note sous le menu (`core/templates/resco/staff_base.html`).
- **Ordre des versions** : 0.7.0-rc2 < 0.7.0-rc3 < 0.7.0 (`scripts/tests/test_versions.sh`).
- **Retour vers la rc2** : `rollback.sh` annule `0030` puis `0029` ; aucune colonne en jeu.
- **Adresse du site** : aucun changement de code. `permanences.montlucon.fr` se règle sur le serveur
  (`deploy/assistant.sh --changer-domaine`) ; liste des décisions de la DSI dans `docs/exploitation/mise-a-jour.md`,
  « Version 0.7.0-rc3 ».
- **Mise à jour sans question** : `scripts/mise_a_jour_automatique.sh` est un modèle (`@VERSION@`, `@EMPREINTE@`,
  `@PARTIE@`) ; `scripts/build_release.sh` le remplit deux fois pour chaque version (depuis la 1.3.0) :
  `Rendevo-mise-a-jour-application-<version>.sh` (`PARTIE=application`) et `Rendevo-mise-a-jour-systeme-<version>.sh`
  (`PARTIE=systeme`), rangés dans le kit (`dist/kit-RESCO-<version>.zip`). Jusqu'à la 1.2.0, un seul script
  (`Rendevo-mise-a-jour-automatique-<version>.sh`, `--tout`). Chaque script ne fait que trouver et vérifier le kit,
  puis lance `scripts/mise_a_jour.sh` **du kit** : `--rendevo --oui --kit --empreinte` (application, jamais de
  redémarrage) ou `--debian --oui --redemarrer` (système) : toute règle de mise à jour se change dans
  `mise_a_jour.sh`, pas dans le modèle. Son dossier de travail s'appelle
  `automatique.*` (jamais `rendevo-*`, que `mise_a_jour.sh` retire). Test : `scripts/tests/test_mise_a_jour_automatique.sh`
  (kits contenant le vrai `mise_a_jour.sh` ; il échoue si `build_release.sh` ne remplit plus le modèle de la même
  façon).
- **État de la branche** : la 0.7.0-rc2 s'arrête à `1c8f6d4` ; la 0.7.0-rc3 est `1c8f6d4..HEAD`.
- **Aperçu** : `docs/maquette/Rendevo-0.7.0-rc3-apercu.html`, fait comme celui de la 0.7.0-rc2 (captures de
  l'application réelle sur le site de démonstration, intégrées en WebP). Captures d'origine, en PNG :
  `docs/maquette/captures-0.7.0-rc3/` (avec son `README.md`).

## Version 0.7.0-rc2 : ce qui change pour un développeur

Deuxième version candidate pour la recette interne de la DSI. Les changements de code sont décrits dans les sections
déjà citées : « Durées différentes selon les heures, page « Disponibilités » », « Menu « Ajouter ou modifier » de
l'agenda », « Lien avec Outlook : retiré », « Professeurs, Comptes et E-mails de l'administration » et, pour les
réglages par sujet, `administration/views_settings.py` (en-tête). En plus :

- **Ordre des versions** : 0.6.2 < 0.7.0-rc1 < 0.7.0-rc2 < 0.7.0 (`version_older_than`, `scripts/lib/common.sh`).
  `upgrade.sh` passe de la rc1 à la rc2, puis de la rc2 à la 0.7.0, sans demander « version plus ANCIENNE » (il le
  demande dans l'autre sens) ; `rollback.sh` ne compare pas les versions : il revient à la précédente, ou à celle
  qu'on lui donne, en annulant les migrations qu'elle ne connaît pas. Tests : `scripts/tests/test_versions.sh` (cas
  rc2) et `scripts/tests/test_retour_et_mise_a_jour.sh`, partie 9 (rc1 → rc2 → 0.7.0 sur de fausses versions
  installées, puis retour rc2 → rc1 qui ramène `core` à `0025` et donne `upgrade.sh` pour revenir).
- **Migrations** : `core.0026_durees_par_plage` (colonne `duration` et ses contraintes, réversible ; le retour arrière
  supprime la colonne, donc les durées propres), `core.0027_noms_retenus` (libellés seulement, `sqlmigrate` n'écrit
  que « no-op ») et `core.0028_hauteur_fixe_et_reservation_ouverte` (choix « fixe » de `AgendaDisplay.scale` et
  libellé « réservation ouverte » de `Teacher.active`, « no-op » à l'aller ; au retour, un `RunPython` remet « fixe »
  à « normal » avant que les choix de la rc1 reviennent. Sans cette conversion, la rc1 ne tomberait pas en erreur :
  son agenda dessine une valeur inconnue en « normal » (`AgendaLook`), mais « Personnaliser mon agenda » n'y
  cocherait aucune hauteur et en redemanderait une à l'enregistrement. Test :
  `core/tests/test_hauteur_fixe_migration.py`, aller-retour depuis `0027`). Le retour vers la rc1 annule donc `0028`,
  `0027` puis `0026`. Aucune pour le retrait d'Outlook (colonnes et table gardées, inutilisées).
- **Export complet** : `FORMAT_VERSION = 2` (`reports/fulldump.py`) ; les en-têtes de chaque fichier CSV sont figés
  par `reports/tests/test_export_en_tetes.py` : tout renommage passe par une nouvelle version, annoncée dans
  `reports/EXPORT.md`.
- **Garde-fous des noms retenus** : `core/tests/test_noms_retenus.py` (gabarits, chaînes Python affichées, scripts) et
  `core/tests/test_guides_a_jour.py` (guides des agents et de la DSI, ancres des liens, section de retour arrière).
  État d'un professeur, sans accord (le genre n'est pas connu) : « Réservation ouverte » / « Hors réservation » et
  « (hors réservation) » dans les listes ; motifs interdits `(?-i:Proposé) aux familles(?! pour toute question)`,
  `Il n['’]est plus proposé aux familles`, `(?-i:Retiré)e? de la réservation` et `\(retirée? de la réservation\)`
  (majuscule exigée : « proposé aux familles » reste juste pour un créneau, comme la sorte d'événement « Professeur
  retiré de la réservation ou remis dans la réservation » du journal), et leurs formes en phrase
  `\best retirée? de la réservation`, `\ble remettre dans la réservation`, `plus aucun professeur n['’]est proposé`,
  `\bil ne sera plus proposé aux familles` (sauf suivi de « . Vous verrez les rendez-vous concernés » : la fenêtre de
  l'agenda le dit d'un créneau à fermer) ; « Changer les horaires habituels » aussi (choix du propriétaire du
  1er décembre 2026 : « Modifier les horaires habituels du mardi »). `e2e/run.cjs` refuse les mêmes textes
  (`OLD_NAMES`). Test de chaque écran : `administration/tests/test_etat_professeur_sans_accord.py` (messages de la
  suppression compris : « La fiche d'Inès Lambert est supprimée. »). Journal de sécurité : un libellé propre à
  l'événement passe avant celui du champ (`EVENT_DETAIL_LABELS`, aussi pour les champs de « changes ») ; « active »
  d'un instrument ou d'une classe s'écrit « Proposé dans le formulaire », « Réservation ouverte » reste celui d'un
  professeur.
- **Tests depuis le dépôt principal** : `accounts.tests.test_oidc_protocol` (test de confinement) parcourt tout le
  dépôt ; une copie de travail laissée dans `.claude/worktrees/` le fait échouer. Retirez-les (`git worktree remove`)
  avant de lancer la suite.
- **État de la branche** `claude/rc-0.7.0-audit-2026-11-27` : la 0.7.0-rc1 s'arrête à `da63729` ; la 0.7.0-rc2 est
  `da63729..HEAD` : deux fusions (durées et agenda ; administration), les noms retenus, les corrections de la relecture
  (trois fusions), le retrait d'Outlook, la livraison (version, journal, captures, aperçu), puis les choix du
  1er décembre 2026 (trois fusions : textes de l'état d'un professeur et de la fenêtre de l'agenda, hauteur « Normale,
  sans agrandissement », avertissement avant d'enregistrer des horaires habituels ; migration `0028`).
- **Aperçu** : `docs/maquette/Rendevo-0.7.0-rc2-apercu.html` (retiré du dépôt depuis) n'est pas une maquette
  cliquable : c'est une page qui présente les nouveautés avec des captures de l'application réelle (site de
  démonstration, données fictives), intégrées en WebP, et ce qu'il faut essayer. Il ne montre plus le lien avec
  Outlook. Captures d'origine, en PNG : `docs/maquette/captures-0.7.0-rc2/` (avec son `README.md`). Les maquettes
  cliquables des versions précédentes simulent l'ancienne administration et le lien avec Outlook : ne pas s'y fier
  pour la 0.7.0-rc2.
- Django 5.2.20, annoncée pour le 2 décembre 2026, n'est pas dans cette version (Django 5.2.19) : prévoir la version
  corrective (`docs/exploitation/mise-a-jour.md`, §8).

## Version 0.7.0-rc1 : ce qui change pour un développeur

Version candidate pour la recette interne de la DSI, aucune migration. Les changements de code sont décrits dans les
sections déjà citées : « Familles, même compte partout » (créneaux prioritaires), `claim_prospect` (confirmation par
e-mail exigée), « Agenda sur une tablette de 10 pouces » et « Coordonnées du conservatoire, version, traces
internes ». En plus :

- **Dépendances** : Django 5.2.19 et gunicorn 27.0.1 ; gunicorn n'a plus de dépendance, `packaging` a quitté
  `requirements.txt` (13 roues). L'unité `deploy/systemd/resco.service` lance gunicorn avec `--no-control-socket` :
  `core/tests/test_service_gunicorn.py` fait analyser la ligne `ExecStart` par le gunicorn épinglé et la compare à
  nginx et systemd ; toute option ajoutée à l'unité passe par ce test. `scripts/zap/demarrer_cible.sh` (poste de
  développement) n'a pas cette option. `pip-audit` ne voyait pas les failles corrigées par Django 5.2.19 (plages de
  commits seulement dans leurs fiches) : comparer aussi la version épinglée à la dernière 5.2.x
  (`docs/exploitation/mise-a-jour.md`, §8). Django 5.2.20 est annoncée pour le 2 décembre 2026.
- **Tests dans Chromium lancés par la suite Django** : `public/tests/test_calendrier_couleurs_js.py`
  (`e2e/calendrier.cjs`) et `staff/tests/test_agenda_tablette_js.py` (`e2e/agenda-tablette.cjs`), sur des pages
  rendues par Django à heure figée, sans serveur ; ignorés sans Node, Playwright ou Chromium. Pour les lancer, installez
  `e2e/` (`npm install`) avant la suite.
- **Numéro de version avec suffixe** (`0.7.0-rc1`) : accepté par `validate_version` (`scripts/lib/common.sh`) et
  `scripts/verify_release.sh` ; l'archive s'appelle `resco-0.7.0-rc1.tar.gz`. `upgrade.sh` compare les versions avec
  `version_older_than` (`scripts/lib/common.sh`, ordre SemVer : `0.7.0-rc1` < `0.7.0` < `0.7.1`, ce qui suit « + »
  ignoré ; `sort -V` seul rangeait `0.7.0-rc1` après `0.7.0`) ; test `scripts/tests/test_versions.sh`.
- **Maquette cliquable** : `docs/maquette/Rendevo-0.7.0-rc1-apercu.html` (retirée du dépôt depuis), groupe
  « Nouveautés de la 0.7.0-rc1 » en tête de « Comment tester ». Elle reprend les corrections de la relecture :
  coordonnées d'une semaine sans créneau libre ni semaine libre ensuite (professeur de démonstration « Paul
  Garnier »), heure limite réelle dans la note du formulaire, phrases des pages « à confirmer » et du lien d'une
  demande, demande qui ne peut plus aboutir, fenêtre de rappels repliée pendant que « Plus d'actions » est ouvert.
  Écarts qui restent avec l'application : pages « Confidentialité », « Accessibilité », « Composants tiers », page
  d'erreur et version intégrée non reproduites ; liens de contact vers une page d'explication (ni `tel:` ni
  `mailto:`, rien n'est envoyé) ; e-mail seulement « en file » puis « envoyé » (jamais en échec), sans limites de
  renvoi par adresse IP ni par destinataire ; échéance de confirmation vérifiée à l'affichage d'une page, pas par le
  minuteur ; question d'un créneau prioritaire toujours celle du motif par défaut ; suite donnée aux rappels gardée
  par rôle dans le navigateur, et fenêtre repliée oubliée au rechargement du fichier ; pas de variante sans script de
  l'agenda ; ni contrôles `resco.W201` / `W202`, ni assistant d'installation. Captures avant / après de l'application :
  `docs/maquette/captures-0.7.0-rc1/` (avec son `README.md`). Tout `docs/maquette/` reste hors de l'archive
  d'installation (`EXCLUDE` de `scripts/build_release.sh`).

## Revue finale de la 0.5.0 (tests)

Corrections après la revue finale, chacune avec ses tests : `administration/tests/test_rgpd_demande_prioritaire.py`
(demande prioritaire annoncée à l'aperçu RGPD et annulée seulement sur choix), `core/tests/test_revue_finale_050.py`,
`public/tests/test_revue_finale_050.py`, `personal/tests/test_revue_finale_050.py` (ce que lit la famille, résumé
d'erreurs, question en erreur), `staff/tests/test_revue_finale_050.py` (refus noté, « Nouveau rendez-vous », fin du
créneau personnel, fenêtre, couleurs, noms lus, lecture seule) et `administration/tests/test_revue_finale_050.py`
(aperçu des Disponibilités). `e2e/run.cjs` vérifie à 320 et 640 px le détail, la fenêtre et « Modifier » d'un
rendez-vous prioritaire « Non ».

**Maquette cliquable de la 0.5.0** (retirée du dépôt depuis, comme toutes les maquettes et captures des
versions 0.5.0 à 0.7.0-rc3 citées plus bas : elles restent dans l'historique git, jusqu'au commit `0ed67d0` ;
seul l'aperçu 0.2.1, origine des tracés d'icônes, reste dans `docs/maquette/`) :
`docs/maquette/Rendevo-0.5.0-apercu.html` (un seul fichier, sans serveur ni
Internet, données fictives, aucun envoi) permet de tester les nouveautés de la 0.5.0 par double-clic dans Edge ou
Chrome ; sa page d'accueil « Comment tester » liste les parcours à essayer. Elle n'est pas livrée dans l'archive.
