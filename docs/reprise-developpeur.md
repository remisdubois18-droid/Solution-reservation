# Guide de reprise pour un développeur

> Public : un développeur ou un prestataire qui reprend Rendevo (exigence **ENF-03**). Pas besoin de connaître
> le projet : ce guide donne la carte, les commandes et les pièges. Complément : [exigences](cadrage/01-exigences.md),
> [architecture](cadrage/03-architecture.md), [exploitation](exploitation/installation.md).

## 1. Ce que fait l'application, en dix lignes

Rendevo permet aux familles de réserver un créneau (un rendez-vous ponctuel) avec un professeur du
Conservatoire de Montluçon, **sans compte** : elles reçoivent un lien personnel par e-mail pour consulter, déplacer
ou annuler. Les agents (lecteur, professeur, gestionnaire, administrateur) se connectent avec mot de passe **et**
double authentification pour gérer agendas, plannings, notifications, rapports et paramètres. Le mot de passe est
propre à l'application (compte local) ou, si la collectivité l'a mis en service, celui de la session de l'agent,
vérifié par l'annuaire LDAP / Active Directory (§2, « Connexion par l'annuaire »). Ce sont des **données de mineurs**
sur Internet : la sécurité et le RGPD priment sur le reste.

Pile : **Python 3.13 · Django 5.2 LTS · PostgreSQL · gunicorn · nginx · timers systemd**, cible Debian 13. Peu de
bibliothèques : celles de `requirements.in`, chacune commentée (Django, psycopg, argon2-cffi, gunicorn, segno ; `ldap3`
et sa dépendance `pyasn1` pour la connexion facultative par l'annuaire), toutes sans compilation. Gabarits Django rendus
côté serveur, CSS maison et un peu de JavaScript natif (aucun outil de compilation, aucune bibliothèque JS). Le site
fonctionne sans JavaScript (amélioration progressive).

## 2. Carte des modules

```text
                       ┌────────────────────────── core ───────────────────────────┐
                       │ models · permissions · services/(availability, booking,   │
                       │ mail, tokens) · security · antirobot · middleware ·       │
                       │ timeutils · templatetags · gabarits et CSS communs        │
                       └──▲────────▲─────────▲───────────▲──────────▲────────▲──────┘
                          │        │         │           │          │        │
 public ── personal    accounts   staff   administration  reports  notifications
 (familles)(lien perso) (connexion)(agenda) (plannings,    (rapports,(file d'e-mails,
                                              comptes…)     exports)  rappels, purge)
```

| Module | Rôle | Fichiers à connaître |
|---|---|---|
| `resco/` | Configuration : `settings.py` (tout vient de variables d'environnement `RESCO_*`), `urls.py`, `wsgi.py` | `settings.py` |
| `core/` | **Socle gelé et testé** : modèles, droits, services métier, sécurité, anti-robot, gabarits communs, chiffrement du secret TOTP (`totp_key.py` : clé `RESCO_TOTP_KEY`, champ `EncryptedTotpSecretField`), déconnexion après inactivité (`StaffIdleTimeoutMiddleware`) ; règles d'envoi aux professeurs dans `services/mail.py` (`teacher_address` : pas d'adresse, adresse hors des domaines autorisés du réglage `notification_domains` ou professeur parti = rien ne part ; `teacher_has_left` : tous ses comptes Professeur désactivés, seuls ces comptes comptent ; `is_author` : le professeur n'est pas prévenu de ses propres actions, l'auteur étant son compte Professeur ou un compte Administrateur ou Gestionnaire rattaché à lui qui utilise son adresse de notification) ; `views_outlook.py` (ancienne adresse d'abonnement d'agenda : « introuvable » pour tout jeton, le lien avec Outlook étant retiré en version 0.7.0-rc2) ; `retention.py` (durées des sauvegardes et du journal du serveur lues dans les réglages de l'installation, en texte pour les familles) ; `francais.py` (`de(nom)` : « de Jean », « d'Inès », aussi filtre de gabarit `{{ nom|de }}`) ; filtre `brand_parts` (logo construit depuis le nom de l'établissement) ; `forms.py` (`AccessibleFormMixin` : seule copie de l'outil qui relie chaque champ à son aide et à son erreur, utilisé par l'administration, les rapports et `accounts.forms.AccessibleForm`) ; `services/booking_common.py` (`Actor`, `record_event`, `lock_booking`, `queue_family_email`, `BookingError`, partagés par `booking.py` et `confirmation.py` sans boucle d'imports ; toujours importables depuis `core.services.booking`, `_lock` et `_family_email` compris) ; version 0.5.0 : `instruments.py` (liste de départ, comparaison des libellés), `services/priority.py` (créneaux prioritaires), `services/personal.py` (créneaux personnels de l'agenda), modèles `PersonalSlot` et `AgendaDisplay` (affichage de l'agenda propre à chaque agent), `teacher_colors.case_colors` (couleurs lisibles) | `models.py`, `permissions.py`, `services/booking.py`, `services/availability.py`, `services/priority.py`, `services/personal.py`, `services/openings.py`, `services/series.py`, `instruments.py`, `services/mail.py`, `services/tokens.py`, `services/confirmation.py`, `security.py`, `middleware.py`, `timeutils.py`, `totp_key.py`, `templatetags/resco.py`, `retention.py`, `francais.py`, `forms.py`, `services/booking_common.py` |
| `public/` | Parcours public (EF-01 à EF-09) : professeur → disponibilités → formulaire → confirmation ; page autonome **et** version intégrable ; page « Votre réservation reste à confirmer » et nouvel envoi (EF-27) | `views.py`, `forms.py`, `planning.py`, `protection.py`, `urls.py`, `views_confirmation.py` |
| `personal/` | Lien personnel (EF-06) : ouvrir, consulter, déplacer, annuler ; « Confirmer ma réservation » (EF-27) ; « Choisir un autre créneau » après un remplacement par un élève prioritaire (EF-28) | `views.py`, `display.py`, `views_confirmation.py`, `views_priority.py` |
| `accounts/` | Connexion des agents (compte local, annuaire de la collectivité, ou compte Microsoft par OIDC), double authentification TOTP, codes de secours, « appareil reconnu », mots de passe, invitations, diagnostics `ldap_check`, `oidc_check` et `totp_key` (EF-10) | `authentication.py`, `views.py`, `totp.py`, `services.py`, `directory.py`, `recovery.py`, `devices.py`, `views_security.py`, `oidc.py`, `views_oidc.py` |
| `staff/` | Espace agents (EF-12, EF-13, EF-17, EF-29) : agenda (modifiable : créneaux libres, heures fermées, « Que voulez-vous faire ? » ; personnalisable par chaque agent : « Personnaliser mon agenda »), réservations, notifications, créneaux personnels ; `outlook.py` : anciennes adresses du lien avec Outlook (retiré), qui mènent à l'agenda | `views.py`, `actions.py`, `forms.py`, `display.py`, `agenda.py`, `slots.py`, `prioritaires.py`, `personnels.py`, `agenda_edit.py`, `affichage.py`, `personnaliser.py`, `categories.py`, `agenda_moves.py`, `outlook.py` |
| `administration/` | Comptes, professeurs, listes, paramètres, plannings, intégration, suivi des e-mails, journal de sécurité (EF-14, EF-15, EF-18) | Vues rangées par sujet : `common.py` (outils communs : `page`, `log`, `log_about`, `posted_data`, `confirmation_page`, `allow_mail_action`, `paginate`, `return_url`, `move_item`), `views_accounts.py` (comptes, invitations, annuaire, `account_actions`), `views_accounts_delete.py` (suppression définitive d'un compte, `user_delete`), `views_teachers.py`, `views_lists.py`, `views_settings.py` (paramètres et intégration), `views_mail.py` (file des e-mails, `MAIL_KIND_LABELS`, `requeue`), `views_journal.py` (journal de sécurité, `EVENT_LABELS`, `DETAIL_LABELS`, `FIELD_LABELS`, `detail_lines`) ; `views_admin.py` garde le tableau de bord et réexporte tous les anciens noms (`urls_admin.py` passe toujours par lui : adresses inchangées) ; `views_availability.py`, `forms_*.py`, `decorators.py` |
| `notifications/` | File d'e-mails persistante, rappels, récapitulatifs, purge RGPD (EF-16, EF-17, EF-20) ; commandes planifiées | `services.py`, `management/commands/` |
| `reports/` | Rapports standard, générateur, export tableur, export complet (EF-19, EF-22) | `standard.py`, `builder.py`, `queries.py`, `fulldump.py` |
| `deploy/`, `scripts/` | Installation, mise à jour, sauvegarde, restauration, livraison (ENF-08) ; banc OpenLDAP de test (`scripts/banc-ldap/`) | voir [exploitation](exploitation/installation.md) |

**Règle de dépendance** : tous les modules dépendent de `core` ; `core` ne dépend d'aucun autre. Les modules
fonctionnels ne s'appellent pas entre eux, sauf pour les besoins de gabarits partagés. Toute écriture de rendez-vous
passe par **`core.services.booking`** (jamais directement par le modèle).

### Cheminement d'une requête

`nginx` → `gunicorn` → intergiciels (`SecurityMiddleware`, `ClientIpMiddleware` : adresse réelle du visiteur,
sessions, CSRF, authentification, `SecurityHeadersMiddleware` : CSP, `StaffIdleTimeoutMiddleware` : fin d'une session
d'agent inactive ou de plus de 8 heures, `StaffAreaMiddleware` : tout `/gestion/` exige un agent connecté **et** ayant
passé la double authentification, `accounts.middleware.AccountSecurityMiddleware` : cookie « appareil reconnu » après
une connexion complète, puis **en dernier** `MethodNotAllowedPageMiddleware` : une adresse « formulaire seulement »
ouverte en GET reçoit la page 405 en français au lieu d'une page vide) → vue → services → modèles.

### Données personnelles : journal des consultations, effacement et extrait (EF-25, EF-26)

- **Journal des consultations** (`core/access_log.py`) : toute page qui AFFICHE l'e-mail ou le téléphone d'une famille
  appelle `access_log.record_rows` (lignes `BookingRow`) ou `access_log.record` ; une insertion par affichage, rien
  si aucune coordonnée n'est montrée, rien en HEAD, jamais la donnée elle-même. **Une nouvelle page qui montre des
  coordonnées doit l'appeler**, avec un test qui échoue sans l'appel (`core/tests/test_journal_consultations.py`).
  Type `DataAccessLog.Kind.BLOCKLIST` : liste de blocage, nombre d'adresses affichées en clair, sans référence (elles
  ne sont liées à aucun rendez-vous). La recherche dans la liste de blocage part en POST (`action=rechercher`),
  pour que l'adresse cherchée n'entre pas dans l'historique du navigateur ; `?q=` reste accepté.
- **Effacement** : une seule logique, `notifications.services.erase_personal_data` (commande et page), et une seule
  sélection, `erasure_queryset` (aperçu, extrait, exécution). Ordre des verrous inchangé (professeurs puis rendez-vous)
  ; la page passe `expected_references` (rendez-vous montrés à l'aperçu), comparés **sous verrou**. Les rendez-vous à
  venir sont annulés par `core.services.booking.cancel_before_erasure` (la règle « toute écriture de rendez-vous
  passe par `core.services.booking` » vaut donc ici aussi). « À venir » = `notifications.services.
  ERASURE_UPCOMING_STATUSES` (confirmé, en attente, **demande prioritaire**), un seul ensemble pour le garde-fou
  (`cancel_future`), la boucle et l'aperçu (`administration.privacy.upcoming_of`, « Sera annulé ») ; la phrase sur les
  professeurs prévenus n'apparaît que pour un rendez-vous confirmé (`Preview.teachers_notified`). Leurs professeurs sont prévenus par
  `booking.notify_teachers_of_erasure` (e-mail `teacher_erasure_cancelled`, rattaché à aucun rendez-vous, sans nom
  d'élève ni référence). `erasure_queryset(email=…)` cherche la forme normalisée de l'adresse
  (`blocklist.normalize_email`, celle de la réservation) **et** l'ancienne forme en minuscules ; `update_booking`
  enregistre la forme normalisée quand un agent corrige l'adresse. Exception voulue
  à la règle de dépendance : `administration/` importe `notifications.services` pour ne pas dupliquer ce service.
- **Double authentification récente** (`accounts/recent_proof.py`) : preuve de moins de 5 minutes (connexion, quel
  qu'en soit le second facteur, ou code ressaisi sur la page). Opérations protégées : pages RGPD, export complet,
  création ou modification qui donne le rôle Administrateur ou toutes les coordonnées, changement de l'adresse
  e-mail d'un compte (`user_edit` ; une simple différence de majuscules ne compte pas), réinitialisation de la double
  authentification, envoi d'un lien à un autre agent : lien de mot de passe, « Renvoyer l'invitation » ou
  « Renvoyer l'e-mail d'activation » (`user_invite`), lien d'activation du téléphone (`user_phone_activation`),
  suppression définitive d'un compte (`user_delete`).
  « Annuler l'invitation » ou « Annuler le lien d'activation » (`user_links_cancel`) reste sans code : rien n'est
  envoyé. Outils : `recent_proof.is_recent`,
  `recent_proof.verify_posted_code` (code posté avec le formulaire) et `recent_proof.step_up_page` (page
  « Confirmez que c'est bien vous » qui renvoie le formulaire tel quel, sans JavaScript). À réutiliser pour toute
  nouvelle opération sensible. Exception : « Changer de téléphone » (`accounts/views_security.mfa_change_phone`)
  n'utilise PAS la preuve récente de la connexion : un code (application actuelle, ou code de secours) est saisi sur
  la page à chaque fois, même juste après la connexion.
- **Liste de blocage, date du retrait annoncée** : `notifications.services.blocklist_removal_day` refait le calcul
  de `purge_old_data` (seuil `months_before` pris à l'heure de la purge de nuit, `PURGE_TIME`, 03 h 15 comme
  `deploy/systemd/resco-purge.timer`). Si l'heure du minuteur change, changez aussi `PURGE_TIME` ; un test compare la
  date affichée au retrait effectif.
- **Reçus** (`PrivacyRequest`) : jamais purgés automatiquement ; ni nom ni coordonnée, mais des données pseudonymes
  (numéro de dossier, références d'origine). La commande `erase_personal_data` exige `--dossier` et crée le même reçu
  que la page (`PrivacyRequest.COMMAND_LABEL` comme auteur ; numéro vérifié par
  `administration.forms_rgpd.normalize_request_number`, la règle de la page) ; elle affiche les références d'origine,
  même avec `-v 0` (audit RGP-12).
- **Anonymisation** (`notifications.services._anonymize_booking`, puis `_blur_booking`, audit RGP-06) : en plus des
  noms et coordonnées, la référence est remplacée par une valeur aléatoire qui commence par `0`
  (`ANONYMIZED_REFERENCE_PREFIX`, chiffre absent des références ordinaires), le début est ramené au premier jour du
  mois à 0 h (durée gardée) ; l'annulation, la confirmation et son échéance, la modification et l'anonymisation au
  premier jour de leur mois (le jour de l'anonymisation redonnerait celui du rendez-vous) ; la création au jour ;
  clé anti-double envoi vidée, rappels d'agenda supprimés, numéro du rendez-vous et IP retirés des actions de la
  famille au journal de sécurité ; l'historique est réduit à la ligne « anonymisé », plus la dernière
  annulation et l'expiration (type et auteur seulement, pour les rapports : `KEPT_EVENT_ACTIONS`) ; le lien
  `replaced_by` est rompu dans les deux sens. `report.references` garde la référence d'ORIGINE (reçu, rejeu après une
  restauration). La contrainte `booking_no_overlap` laisse de côté les rendez-vous anonymisés
  (`core.0039_anonymisation_hors_contrainte_de_chevauchement`, dont le retour arrière garde la nouvelle contrainte en
  base) ; un rendez-vous à venir effacé à la demande garde ses dates 24 h (préfixe `1`, `DEFERRED_REFERENCE_PREFIX`,
  pour le récapitulatif du professeur) ; la grille de l'agenda et la page d'une journée ne
  les dessinent plus (plus de date réelle). Un rendez-vous anonymisé par une version antérieure (référence sans `0`)
  est repris une fois par la purge de nuit (`_reinforce_old_anonymizations`). **Ne relisez jamais l'heure ou la
  référence d'un rendez-vous anonymisé** : elles ne sont plus celles d'origine.
- **Demandes en attente et purge** (audit RGP-08) : la purge de nuit n'anonymise pas un rendez-vous qui porte une
  `FamilyRequest` non traitée, ni les autres rendez-vous de la même adresse (`held_for_requests`, recontrôlé sous
  le verrou du rendez-vous) ; « À traiter » le signale. L'effacement à la demande, lui, supprime la demande.
- **Fermetures et créneaux ponctuels** (audit RGP-13) : supprimés par la purge de nuit quand ils sont terminés depuis
  `SiteSettings.retention_months` mois, comme les créneaux personnels (`_delete_old_exceptions`).
- **Lien personnel** (audit RGP-15) : `SiteSettings.personal_link_days` (vide par défaut : jusqu'à l'anonymisation) ;
  `core.services.tokens.link_expired` est vérifié à l'ouverture du lien (`personal.views.open_link`) et à chaque
  requête de la session (`find_session_link`).
### Durcissement technique (chantier F : CSP sans attribut `style`, sessions simultanées, journal d'erreurs nginx, ZAP)

- **Aucun attribut `style` dans les pages** (la CSP n'a plus `style-src-attr 'unsafe-inline'`). Une valeur calculée
  passe par une **classe** : couleur d'un professeur = classe `teacher-color-<pk>` (filtre `teacher_color_class`) +
  balise `{% teacher_colors_stylesheet %}` dans l'en-tête de la page (feuille `/couleurs-professeurs.css`,
  `core/teacher_colors.py`, versionnée par empreinte) ; position dans l'agenda = classes de
  `staff/static/staff/agenda-grille.css`, **fichier produit** par `staff.agenda.grid_stylesheet()` (commande de
  régénération dans la docstring de cette fonction ; un test vérifie qu'il est à jour) ; barres des rapports =
  `bar-wN`. Un script peut modifier `element.style.x` (CSSOM, permis), jamais `setAttribute('style')` ni
  `innerHTML` avec `style=`.
  `core/tests/test_csp_sans_style.py` refuse tout `style=` dans les gabarits ; `e2e/csp.cjs` le vérifie dans Chromium.
  Les commentaires des feuilles de style et des scripts servis aux visiteurs ne citent ni chemin du dépôt, ni
  commande, ni test, ni travail interne (audit, constat, recette, numéro de version)
  (`core/tests/test_feuilles_servies_sans_trace.py`) : ces indications vont dans le code Python.
- **Sessions simultanées** (`accounts/sessions.py`) : `complete_login` appelle `sessions.register`, seul point
  d'entrée, pour les trois modes de connexion. Une nouvelle façon de connecter un agent doit passer par
  `complete_login`. La trace (`core.StaffSession`) suit la clé de session grâce au moteur `core/session_store.py`
  (`SESSION_ENGINE`) : ne remplacez pas ce moteur sans reprendre ce suivi. Fermer une session = supprimer sa ligne
  `django_session` (`sessions._close`).
- **Journal d'erreurs nginx** : une nouvelle adresse à jeton doit aussi être servie par un emplacement « crit » de
  `deploy/nginx/resco-locations.inc` (`core/tests/test_nginx_journal_erreurs.py`, avec un vrai nginx s'il est
  installé). Un jeton passé en **paramètre** (et non dans le chemin) échappe à la recherche automatique des routes
  à `token` : il s'ajoute à la main dans `token_addresses()` de ce test, comme le retour de Microsoft et la page
  « merci » de la version intégrable (`/integre/merci/?r=…`, `embed_success_address()` de
  `core/tests/test_masquage_jetons.py`).
- **Scan ZAP** : `scripts/zap/` et [scan-securite.md](exploitation/scan-securite.md). Une nouvelle alerte se corrige,
  ou se justifie dans `scripts/zap/regles.conf` avec l'accord du RSSI.
- **Fichiers nginx livrés** (`scripts/lib/nginx.sh`) : `install.sh` et `upgrade.sh` remplacent `resco-http.inc`,
  `resco-locations.inc` et `maintenance.html` sur le serveur **s'ils sont identiques à une version livrée**, listée
  dans `deploy/nginx/modeles-livres.sha256`. **Toute modification de l'un d'eux (ou de `resco-noms-inconnus.conf`)
  ajoute l'empreinte de la nouvelle version à cette liste, sans retirer les anciennes** (`sha256sum deploy/nginx/<f>`) ;
  `core/tests/test_nginx_livraison.py` le vérifie. Les réseaux de supervision vivent dans `resco-supervision.inc`
  (jamais remplacé) : n'ajoutez rien de propre à un site dans les autres fichiers. Aucun commentaire HTML dans une
  page servie par nginx (`maintenance.html`, page 413 de `resco-locations.inc`) : il partirait chez le visiteur.
- **Données de démonstration** (`seed_demo`) : mot de passe et secret de double authentification **fixes** seulement
  en `dev` et `test` (tests de bout en bout, poste du développeur) ; en recette, tirés au hasard et affichés une fois,
  et refus d'une base contenant des rendez-vous de vraies familles ; `--retirer-comptes` supprime les comptes
  `@demo.invalid` (`core/tests/test_seed_demo.py`). La préparation du test de charge (`loadtest/prepare.py`) suit la
  même règle : hors `dev` et `test`, mot de passe et secret des 20 comptes `loadagentNN` tirés au hasard à chaque
  passage et écrits dans le fichier `--slots` (droits 0600) que relit `loadtest/run.py`, refus d'une base avec de
  vraies familles (`core/tests/test_preparation_charge.py`).

### Instruments et classe (version 0.5.0)

- **Liste des instruments** (`core.Instrument`, page Administration → Instruments, `administration/views_lists.py`) :
  dès qu'un instrument actif existe, le champ « Instrument » des familles (`public/forms.py`) et des agents
  (`staff/forms.py`) est une liste déroulante ; sans aucun, une saisie libre (jamais de formulaire impossible). Le
  rendez-vous garde le **libellé en texte** (`Booking.instrument`) : renommer, désactiver ou supprimer un instrument ne
  touche jamais aux rendez-vous. Dans le formulaire des agents, l'instrument actuel d'un rendez-vous hors de la liste
  (« ocarina » saisi librement autrefois) reste proposé, marqué « (hors liste) » (`staff.forms.OUTSIDE_LIST_SUFFIX`).
  Écrit autrement qu'un instrument de la liste (« piano » pour « Piano »), il n'est pas « hors liste » : il prend la
  place de cet instrument dans la liste déroulante, tel qu'il est enregistré, sans option en double
  (`staff.forms._list_choices`), et n'est pas réécrit à l'enregistrement.
- **Une seule comparaison des libellés** : `core.instruments.comparable_label` (sans majuscules, sans accents, espaces
  réduites ; « flute  traversiere » = « Flûte traversière »), avec `same_label` (lignes d'une liste au même libellé)
  et `has_label`. Elle sert partout : liste de départ, formulaire « Modifier » des agents, page Instruments (nombre de
  rendez-vous `usage_counts` / `usage_of`, doublon refusé à l'ajout et au renommage `ListItemForm.clean_name`,
  instrument retiré remis dans la liste `retired_match` / `_put_back`, ancien libellé gardé au renommage),
  anonymisation (`_anonymize_booking`, instrument et classe), reprise de la saisie côté navigateur
  (`public/static/public/form.js`, `comparable`). Ne pas réintroduire de `name__iexact` ou de `.lower()` sur un
  libellé d'instrument : un rendez-vous « flute » serait compté hors de « Flûte », « Supprimer » effacerait la ligne
  comme inutilisée et l'anonymisation le remplacerait par « Non précisé ». Seule exception : renommer une ligne sans
  changer sa forme comparable (« Flute » → « FLUTE ») ne compare qu'à la casse près, pour qu'un doublon laissé par
  une ancienne version (« Flute » à côté de « Flûte ») reste modifiable.
- **Liste de départ** : `core/instruments.py` (`DEFAULT_INSTRUMENTS`, `add_default_instruments`, comparaison
  `comparable_label` sans majuscules ni accents) ; inscrite par la migration `core.0018_instruments_liste_de_depart`
  (copie figée de la liste, marque `from_default_list`) ; son retour arrière ne retire que les instruments qu'elle a
  ajoutés, au libellé inchangé, non retirés et inutilisés. `seed_demo` utilise la même liste.
- **Instrument retiré** (`Instrument.retired`, migration 0017) : « Supprimer » un instrument utilisé, ou renommer un
  instrument utilisé, garde une ligne cachée (inactive, retirée) avec l'ancien libellé. L'anonymisation
  (`notifications.services._anonymize_booking`) ne garde pour les statistiques qu'un instrument connu de la table
  (même écrit autrement, retirés compris), sous le libellé du rendez-vous : sans cette ligne, l'instrument des
  anciens rendez-vous deviendrait « Non précisé ». Ajouter de nouveau le même libellé remet la ligne dans la liste
  (`_put_back`). La page et l'ordre (`move_item(..., queryset=)`) ne voient que les instruments non retirés
  (`shown_items`).
- **Classe retirée** : plus demandée ni modifiable (`EDITABLE_FIELDS`, `create_booking` l'ignore ; `StudentInput`
  garde le champ pour les appels par position). La colonne `Booking.class_name` et la table `SchoolClass` restent
  (aucune donnée effacée) : historique du rendez-vous (`staff/display.py`, `FIELD_LABELS`), export complet (colonne
  « Classe (n'est plus demandée) »), extrait RGPD (seulement si elle existe), anonymisation. Les adresses de
  l'ancienne liste (`listes/classes/…`) et du rapport « Par classe » ramènent à la page avec un message
  (`RETIRED_KINDS`, `reports.standard.RETIRED_REPORTS`). Un rapport enregistré qui regroupait ou filtrait par classe
  s'ouvre encore : `reports.builder.retire_class` (appliquée par `validate_config`) retire ces choix et
  `retired_notes` le dit à l'écran.
- **Tests** : le lanceur `resco/test_runner.py` (réglage `TEST_RUNNER`) vide la liste des instruments juste après les
  migrations de la base de test, pour que chaque test parte d'une liste vide (saisie libre) quel que soit l'ordre ;
  un test qui veut la liste la crée. La migration est vérifiée par `core/tests/test_instruments_depart.py`.

### Découpage d'une journée en créneaux (version 0.7.0-rc1)

Demande du propriétaire : « on ne doit pas pouvoir avoir d'horaire décalé […] un professeur ne peut pas être à deux
endroits à la fois ».

- **Règle** (`core/services/availability.py`) : pour un professeur et un jour, les plages (horaires hebdomadaires en
  vigueur ce jour-là, ouvertures ponctuelles bornées à la journée) qui se chevauchent **ou se touchent** sont
  fusionnées (`merge_ranges`, instants UTC) ; chaque bloc continu est découpé à partir de **son** début, en avançant en
  UTC (changement d'heure : heure manquante sautée, heure doublée = deux créneaux distincts, comme avant). Deux
  créneaux d'un même jour ne se chevauchent donc jamais, quelles que soient les données enregistrées. Avant, chaque
  plage était découpée à partir de son propre début et seul un ensemble `seen` évitait deux créneaux au même instant :
  horaires 14:00-16:00 et ouverture 14:15-15:15 donnaient 14:00, 14:15, 14:30… Un créneau est prioritaire si son
  **début** tombe dans une ouverture prioritaire (inchangé). Fermetures, rendez-vous et créneaux personnels retirent
  des créneaux mais ne déplacent jamais la grille. `opening_hours_by_day` utilise la même fusion.
- **Effets** : tous les appelants passent par `free_slots_by_day` (`free_slots`, `find_slot` : un début hors de la
  grille n'est plus réservable, y compris avec la durée choisie par un agent, découpée elle aussi depuis le début du
  bloc ; `claim_prospect` / `confirm_claim` : une demande prioritaire à un ancien horaire décalé n'aboutit pas,
  `CLAIM_FAILED`, autre créneau proposé ; rapport « Remplissage », aperçu des Disponibilités, agenda). Un rendez-vous
  pris à un ancien horaire décalé reste affiché et bloque les créneaux qu'il chevauche ; un rendez-vous « Non » à un
  tel horaire n'est plus remplaçable (il ne commence pas un créneau de la grille, `_slot`). Deux plages qui se touchent
  avec une durée qui ne les divise pas donnent une grille continue (14:00-15:00 et 15:00-16:00 en 40 minutes :
  14:00, 14:40, 15:20 au lieu de 14:00 et 15:00).
- **Accompagnement de l'agent** : `availability.opening_misalignment(teacher, début, fin, exclude_ids=…)` dit si une
  ouverture d'UN jour chevauche ou touche d'autres plages de ce jour sans que son début et sa fin tombent sur leur
  découpage (début du premier bloc touché + n × durée du professeur, n négatif possible ; une fin égale à la fin d'une
  plage touchée est acceptée) et propose des heures dans le sens le plus sûr (`Misalignment.proposed`) : début reporté
  au découpage suivant, fin avancée au précédent, jamais plus de temps que demandé ; s'il ne reste pas un créneau
  entier, le créneau du découpage qui recouvre le plus la demande (seul cas où la fin peut dépasser). La proposition
  est revérifiée (une plage plus courte peut ne plus toucher les mêmes blocs). `misaligned_openings` liste les
  ouvertures à venir concernées (deux requêtes).
  - `administration.forms_availability.OpeningForm` (ajout, modification avec `instance=`, « Toute la série » via
    `openings.series_moments`, répétition via `series.weekly_ranges`) : erreur sur « Heure de début » (ou « Heure de
    fin » si seule la fin change), heures proposées réécrites dans `form.data`, texte de `grid_sentence`. Une même
    proposition doit convenir à toutes les dates ; sinon, pas de proposition : l'agent répète sur moins de
    semaines, ou modifie les dates une par une.
  - `staff/agenda_moves.opening_grid_error` : même règle pour une ouverture déplacée, étirée ou dupliquée (jamais
    d'envoi direct après un glisser-déposer décalé ; un POST décalé est refusé).
  - `views_availability.warn_shifted_openings` après un horaire hebdomadaire ajouté, modifié ou supprimé et après un
    changement de durée (seulement les ouvertures qui ne tombaient pas déjà à côté) ; `opening_rows` remplace
    l'avertissement « plage mal découpée » par `grid_warning` pour une ouverture mal calée.
  - Tests : `core/tests/test_decoupage_journee.py`, `administration/tests/test_availability_decoupage.py`,
    `staff/tests/test_agenda_decoupage.py`.

### Durées différentes selon les heures, page « Disponibilités » (version 0.7.0-rc2)

Demande du propriétaire : rendez-vous de 30 minutes en général, mais « tous les mardis de 9h à 12h des créneaux de
15 min puis de 14h à 16h des créneaux d'une heure ».

- **Données** (migration `core.0026_durees_par_plage`, réversible : le retour arrière retire les colonnes, tout reprend
  la durée du professeur) : `WeeklyAvailability.duration` et `AvailabilityException.duration` (vide = durée habituelle,
  `Teacher.default_duration` ; contrainte de base 5 à 240) ; `slot_minutes(teacher)` donne la durée réelle.
- **Découpage** (`core/services/availability.py`) : `_day_parts` (plages du jour avec leur durée), `_resolve_parts`
  (données anciennes où deux durées se chevauchent : la plage qui commence la première garde ses heures, l'autre
  commence à sa fin ; à début égal, l'horaire habituel l'emporte), `day_blocks` (fusion seulement si même durée ET
  chevauchement ou contact), puis une grille par bloc, à sa durée. `free_slots_by_day(duration=…)` impose une durée à
  tous les blocs (glisser-déposer d'un rendez-vous, demande prioritaire) ; sans elle, chaque bloc prend la sienne.
  `blocks_by_day` / `block_at` : blocs d'un jour (agenda : durée de la plage de l'heure cliquée, `agenda_edit`).
  `opening_hours_by_day` fusionne toutes les heures, quelle que soit la durée. Textes : `duration_text`,
  `of_duration`, `short_duration_text` ; `Slot.duration_label`, `short_duration_label`.
- **Contrôles** : `opening_duration_clash` (formulaire des créneaux ponctuels, `OpeningForm._check_duration` : rien
  n'est enregistré, la durée en place est proposée, champs réécrits), puis `opening_misalignment(duration=…)` avec les
  seules plages de même durée ; `staff.agenda_moves.opening_grid_error` fait de même. Les heures de même durée
  chevauchées comptent parmi les durées en place (`DurationClash.same`, `durations_in_place`) : deux durées en place,
  aucune proposition (sinon le formulaire proposait l'une, puis l'autre, sans fin). Série dont une partie seulement des
  dates est concernée : durée non réécrite, dates nommées. Horaires habituels entre eux : le formulaire refuse déjà
  tout chevauchement ; des horaires habituels ajoutés sur des créneaux ponctuels d'une autre durée sont acceptés et
  signalés. `duration_conflicts` (page, après un changement d'horaire ou de durée habituelle : `warn_shifted_openings`)
  signale les données en conflit, avec ce que voient vraiment les familles (`DurationClash.offered`,
  `opening_conflict`, `offered_text` ; aussi dans la fenêtre « Que voulez-vous faire ? » de l'agenda) et quoi faire.
  Depuis une heure de l'agenda, les liens « Ajouter des créneaux… » transmettent la durée de cette heure (`duree`).
- **Double envoi** : le formulaire « Ajouter des créneaux ponctuels » appelle `create_openings(skip_existing=True)` :
  sous le verrou du professeur, une plage déjà enregistrée à l'identique (mêmes heures, même sorte, même durée) n'est
  pas ajoutée une seconde fois (`Outcome.already`, message à l'agent). La copie depuis l'agenda ne change pas.
  Horaires habituels : des horaires identiques déjà enregistrés (mêmes heures, mêmes dates de validité, même durée
  réelle : `WeeklyAvailabilityForm.duplicate`) donnent « Ces horaires habituels sont déjà enregistrés… » au lieu de
  l'erreur de chevauchement ; rien n'est enregistré ni journalisé une seconde fois.
- **Avertissement avant d'enregistrer des horaires habituels** (choix du 1er décembre 2026) : une seule vue,
  `views_availability.weekly_form_page` (ajout et modification, depuis la page Disponibilités, l'agenda ou « Pour
  quel professeur ? »). `weekly_duration_warning` appelle `core.services.availability.weekly_duration_changes(teacher,
  form.proposed_rule(), replaced=…)` : les créneaux libres à venir (horizon de réservation) sont calculés deux fois
  par `free_slots_by_day`, avec les horaires en base puis avec les horaires proposés (paramètre `rules`, copie non
  enregistrée : rien n'est écrit), en un nombre de requêtes fixe. `slot_duration_changes(before, after)` garde les
  créneaux recouverts par des créneaux d'une autre durée (`DurationChange`, périodes voisines regroupées) ; un créneau
  qui disparaît, un nouveau ou un décalé de même durée n'est pas listé. S'il y en a, rien n'est enregistré : le
  formulaire revient (200) avec le bloc « Attention : ces créneaux changeront de durée pour les familles »
  (`forms_availability.duration_change_warning` / `duration_change_line`, `DURATION_CHANGE_DAYS` = 5 jours cités,
  puis « et N autres dates. ») et le bouton « Enregistrer quand même », qui renvoie l'empreinte sha256 de la liste
  (`duration_changes_key`, champ `CONFIRM_FIELD` = « confirmer »). Au second envoi, la liste est recalculée sous le
  verrou du professeur : enregistrée si l'empreinte est la même ou s'il n'y a plus de changement, sinon montrée de
  nouveau (« Cette liste a changé depuis l'écran précédent… »). Gabarits `availability_weekly_form.html` (bloc
  `role="group"`, `data-focus-on-load`, focus placé par `availability.js`) et `availability_base.html` (titre de page
  « Attention : … »). Professeur hors réservation (`teacher.active` faux, relu sous le verrou) : aucun avertissement,
  les familles ne voient pas ses créneaux ; enregistrement direct. Le message après l'enregistrement et
  `warn_shifted_openings` restent. Tests :
  `administration/tests/test_availability_avertir_durees.py`, `core/tests/test_guides_a_jour.py` (les trois guides),
  `e2e/run.cjs` (section 5 bis).
- **Rendez-vous** : un rendez-vous dure la durée de son créneau (`create_booking`). `move_booking(keep_duration=False)`
  : choix dans la liste des créneaux (lien personnel, page « Déplacer » d'un agent), le créneau d'arrivée tel qu'il
  est proposé ; par défaut (glisser-déposer, `agenda_moves`) la durée est gardée comme avant. Familles :
  `priority.slot_groups` donne `durations_label` / `mixed_durations` (pastille, phrase et durée sur chaque bouton de
  `public/_slot_list.html`) ; agents : `SlotPicker.durations_label` / `mixed_durations` (`staff/_slot_radios.html`).
- **Page Disponibilités** (`administration/views_availability.py`, gabarit `availability_page.html`) : rangée de
  boutons (`add_links`), sections `#duree` (« 30 minutes · Changer », `details` ouvert par `?changer=duree` ou une
  erreur), `#horaires-habituels` (et `#horaires-<jour>` par jour), `#creneaux-ponctuels`, `#creneaux-prioritaires`,
  `#fermetures` (« Rouvrir » = `closure_delete`), `#apercu` (replié). Formulaires : `SlotDurationFieldsMixin`
  (`duration_choice` « habituelle » / « autre », absent = habituelle ; `duration`). Horaires habituels : retour à
  l'agenda par `next` (`agenda_return`).
- **« Pour quel professeur ? »** (`administration:availability_open_add_choose`, adresse inchangée) : paramètre
  `cible` (`CHOOSE_TARGETS` : `ajouter-creneaux-ponctuels`, `ajouter-creneaux-prioritaires`,
  `ajouter-horaires-habituels`, `fermer-une-periode`, et les sections `horaires-habituels`, `creneaux-ponctuels`,
  `creneaux-prioritaires`, `fermetures`, `duree`) ; sans `cible`, comme avant (`prioritaire=1`).
- **Démonstration** : `seed_demo` crée « Inès Lambert » avec l'exemple du propriétaire.
- **Export complet** : clé `duration` (colonne CSV ajoutée à la fin) des horaires habituels et des ouvertures ; sept
  en-têtes CSV renommés aux noms de l'application, donc `format_version` 2 (`reports/EXPORT.md`, « Évolution du
  format »). `reports/tests/test_export_en_tetes.py` fige les en-têtes de chaque fichier CSV.
- **Tests** : `core/tests/test_durees_par_plage.py`, `administration/tests/test_availability_durees.py`,
  `administration/tests/test_availability_double_envoi.py`, `public/tests/test_durees_familles.py`,
  `personal/tests/test_durees_deplacement.py`, `staff/tests/test_durees_agents.py`,
  `staff/tests/test_agenda_decoupage.py` (`AgendaOpeningDurationTests`), `reports/tests/test_remplissage_durees.py`,
  `reports/tests/test_export_en_tetes.py`.

### Créneaux prioritaires (version 0.5.0)

- **Données** (migration `core.0019_creneaux_prioritaires`, réversible) : `AvailabilityException.priority`,
  `priority_reason` (complète « proposé en priorité aux… » ; vide = `priority.DEFAULT_REASON`), `replace_hours`
  (remplacement d'un « Non » jusqu'à N heures avant CHAQUE rendez-vous ; `None` = pas de remplacement) ;
  `Booking.priority_reason` (motif au moment de la réservation, vide = créneau ordinaire), `priority_answer`
  (`yes` / `no` / vide), `replaced_by` (rendez-vous qui a pris la place) ; `SiteSettings.priority_replace_hours` (48,
  valeur proposée dans le formulaire). Le retour arrière annule d'abord les demandes prioritaires (`claim`).
- **Règles** : `core/services/priority.py` (textes, ouverture qui contient un instant, date limite en heures RÉELLES,
  `is_replaceable`, `priorities_of` pour une liste, `slot_groups` et `form_warning` pour les gabarits, `log_detail`).
  Un créneau est prioritaire si son DÉBUT tombe dans une ouverture prioritaire. Moteur :
  `availability.free_slots_by_day(..., include_replaceable=True)` ajoute les créneaux occupés par UN SEUL rendez-vous
  « Non » encore remplaçable (`Slot.replaces`, `Slot.replace_until`) ; sans ce choix (rapports, aperçu), rien ne change.
- **Écritures** (toutes dans `core.services.booking`) : `create_booking` et `move_booking` prennent
  `priority_answer` (obligatoire pour une famille sur un créneau prioritaire : `PriorityAnswerRequired` ; « Non » sur
  un créneau remplaçable : `ReplacementRefused`, sous-classe de `SlotUnavailable`). Verrous : professeur, puis le
  rendez-vous « Non » (`_take_over`, revérifié sous verrou), puis l'adresse (même ordre que `correct_family_email`).
  `_replace_locked` annule le « Non » AVANT d'écrire le nouveau rendez-vous (contrainte `booking_no_overlap`), e-mail
  `family_replaced`, professeur prévenu (« cancelled » avec `replaced`, puis « created »), historique `remplacé_par` /
  `remplace`. Un « Oui » n'est jamais remplacé ; un rendez-vous remplacé ne revient jamais.
- **Confirmation par e-mail exigée** : un « Oui » sur un créneau remplaçable crée une **demande** (`Booking.Status.CLAIM`)
  qui N'OCCUPE PAS le créneau (la contrainte et le moteur la laissent de côté : `Booking.FREEING_STATUSES`) ; le « Non »
  reste. `confirm_reservation` choisit : `confirm_claim` (verrous professeur → demande → « Non », remplacement si encore
  possible, sinon annulation `CLAIM_FAILED`) ou `confirmation.confirm`. Ce que donnerait la confirmation à un instant
  donné, sans rien écrire : `availability.claim_prospect` (même calcul que `confirm_claim`), lu par la page « Votre
  demande reste à confirmer », la page du lien (`personal/unconfirmed.html`) et l'e-mail de demande à chaque envoi :
  encore possible (date limite de remplacement si elle tombe avant l'échéance), ou plus possible (la page le dit,
  propose un autre créneau ; le bouton du lien devient « Choisir un autre créneau », même formulaire de confirmation). Les demandes expirent comme les réservations en
  attente (`Booking.AWAITING_STATUSES` dans `confirmation.py`, `skip_reason`, effacement, extension après
  restauration). Elles n'apparaissent pas dans la grille de l'agenda ; le détail du « Non » les signale.
- **Ce que lit la famille** (`BookingPriority.for_family`, `has_answer`, `booked`) : un rendez-vous ordinaire qu'une
  ouverture prioritaire couvre après coup (`priority_reason` vide) a un état pour les agents (détail, agenda), mais
  le lien personnel, la page « merci » et les e-mails (`emails/_priority.txt`) n'en parlent pas ; une réponse vide
  (saisie d'un agent) n'affiche jamais « Non renseignée » côté famille. Les agents gardent tout.
- **Familles** : `public/_slot_list.html` (créneaux du jour : « Prioritaire », puis « Déjà réservé » à part) et
  `public/_priority_question.html` (question, avertissement « Non » AVANT la validation) servent aussi au lien
  personnel. Rendez-vous remplacé ou demande non aboutie : `personal/views_priority.py` (« Choisir un autre créneau »,
  `rebook_elsewhere`, clé `autre-<id>`, adresse prouvée par le lien). Envoi sans réponse (déplacement, « Choisir un
  autre créneau ») : redirection avec `erreur=reponse`, la page passe `answer_error` à `_priority_question.html`
  (groupe en erreur, relié au message) et préfixe le titre par « Erreur : » ; le bandeau reste. Résumé d'erreurs du
  formulaire de réservation (`public.forms.BookingForm.error_list`) : pour un groupe de boutons radio,
  `id_for_label` est vide dans Django 5.2, le lien vise `auto_id` (`#id_priority_answer`, le `<fieldset>`).
- **Réponse non vérifiée** : la réponse « Oui » est déclarative ; risque accepté et parades écrits dans
  [mesures.md](securite/mesures.md) (§3.6, point 36 du §5, décision 6 ter) et dans les guides.
- **Agents** : `staff/prioritaires.py` (créneaux prioritaires libres `FreeSlotRow` dans la grille, ouvertures de la
  semaine, liens vers `administration:availability_open_add` / `_edit` / `_delete` avec `next` vers l'agenda, accepté
  par `views_availability.agenda_return`). En vue « Tous les professeurs », un agent qui gère plusieurs plannings passe
  d'abord par `administration:availability_open_add_choose` (formulaire GET, `TeacherChoiceForm`, seulement les
  professeurs gérés ; un seul : redirection directe). `DayColumn.count` ne compte que les rendez-vous ; le script de
  l'agenda ignore `.agenda-free-slot`. Ajouter, modifier ou supprimer une ouverture (`open_add`, `open_edit`,
  `open_delete`) : `booking.current_deadlines` avant / après, sous le verrou du professeur (dates limites qui
  s'appliquent VRAIMENT : ouverture qui contient le rendez-vous selon `priority.opening_at`, ouvertures qui se
  chevauchent comprises ; pour une modification, ancienne ET nouvelle plage), puis `notify_postponed_deadlines`
  (e-mail `family_priority_deadline` seulement si la date limite est repoussée ou réapparaît ; nombre dans le
  message et dans le journal, `families_notified`). `replaceable_deadlines` (un délai donné) reste pour les anciens
  appels. Si l'e-mail « réponse passée à « Non » » (clé `…:answer:…`) n'est pas encore parti, le nouvel e-mail le
  remplace (`mail.SUPERSEDES`) et reprend `answer_changed` (`_answer_change_unsent`).
- **Réservation en attente déplacée par un agent** : `move_booking` refuse le remplacement d'un « Non » quand la
  réservation déplacée est `PENDING` (`PendingCannotReplace`, sous-classe de `ReplacementRefused`, message pour
  l'agent) ; `staff.actions.booking_move` ne lui propose pas les créneaux « Déjà réservé » et le dit. Seule une
  demande prioritaire (`CLAIM`, confirmée par `confirm_claim`) prend la place à la confirmation.
- **Demande prioritaire annulée** (expirée, annulée par la famille ou un agent) : clé `priority.CLAIM_KEY`
  (« demande_prioritaire ») dans l'événement `expired` / `cancelled` ; `priority.was_claim` choisit les textes des
  pages de la famille (`personal/unconfirmed.html`, `cancel.html`, `cancelled.html`, `public/check_email.html`) :
  jamais « créneau libéré ». `views_confirmation.rebook_slot` : si le même créneau est encore « Déjà réservé »
  (`rebook_replaces`), la page dit que le réserver de nouveau prend la place de l'autre élève.
- **Réponse passée à « Non » par un agent** (`update_booking`, champ `priority_answer` de `EDITABLE_FIELDS`) :
  `warn_answer_no` envoie le même e-mail `family_priority_deadline` (variante `answer_changed`) si le rendez-vous est
  confirmé et encore remplaçable (`priority.deadline_if_no`) ; `booking.answer_warning` donne la date annoncée au
  message de `staff.actions.booking_edit`, et `prioritaires.edit_answer_note` la phrase du formulaire. Adresse changée
  en même temps : la nouvelle confirmation le dit déjà. La réponse d'une demande (`CLAIM`) ne se modifie pas.
- **Phrases des agents** : `staff/slots.py` (`slot_note`, `SlotPicker.answer_note`, attribut `data-priority-note`
  recopié par `staff/staff.js` sous la question) donne la date limite du créneau choisi ; chiffre du jour = créneaux
  libres seulement (`PickerDay.replaceable` à part, étoile expliquée sous la semaine), comme côté familles
  (`d.free`, `public/_day_label.html`, `public/_day_legend.html`) ; `priority.slot_groups` ne donne la légende
  « Tous les élèves peuvent le réserver » que s'il reste un créneau prioritaire libre.
- **Familles, même compte partout** (version 0.7.0) : la case du jour (`d.free`, puis l'étoile et `d.replaceable`),
  la phrase lue (`priority.day_counts_text`) et les groupes de `public/_slot_list.html` (`free_label`,
  `reserved_label` : « 1 créneau déjà réservé, accessible aux élèves qui préparent un examen », motif réglé ou
  `priority.MIXED_AUDIENCE`) disent la même chose ; « Uniquement les créneaux libres »
  (`public/_availability_caption.html`) seulement pour un jour sans créneau « Déjà réservé ». Jour par défaut : le
  premier qui a un créneau libre ; jour sans créneau libre : lien vers un jour libre (`next_free`) ; semaine sans
  créneau libre : raccourci vers la prochaine semaine libre (`next_week`), à défaut les coordonnées du conservatoire
  (`week_notice` : dit une fois pour la semaine, `_slot_list.html` ne le redit pas pour le jour) ; lien personnel sans
  jour libre ni semaine suivante : coordonnées (`contact_lead` passé à `_slot_list.html`). Formulaire public : bouton
  `public.views.submit_label` (« Confirmer la réservation » ou « Recevoir le lien de confirmation »), note avant
  l'envoi si la confirmation par e-mail est exigée (délai réglé, ou échéance réelle `confirmation_until` quand le
  rendez-vous commence avant la fin du délai : `confirmation.deadline_for`) ; pages « merci » :
  `public.views.email_state` (un e-mail encore en file n'est jamais annoncé « envoyé »). Couleurs de la bande des jours : `e2e/calendrier.cjs`.
- **Journal** : `priority.log_detail` n'écrit JAMAIS la réponse (donnée de la famille, qui resterait 12 mois après
  l'effacement) : seulement `replaced` et `claim`. Autre créneau choisi après un remplacement : événement
  `personal_rebook_elsewhere` (et non `personal_rebook`). Ouvertures : `opening_snapshot` en ISO heure de Paris ;
  `views_journal.detail_value` écrit `starts_at` / `ends_at` (`MOMENT_KEYS`) « 11/11/2026 10:00 » quelle que soit la
  forme enregistrée, et les sous-clés des valeurs « Avant » / « Après » en français (`NESTED_LABELS`).
- **Données personnelles** : la réponse est effacée par `_anonymize_booking` (et des clés de l'historique, non sûres),
  figure dans l'extrait RGPD et l'export complet ; la clé `replaced` du journal de sécurité est retirée du journal du
  système pour une action de famille (`core.security.FAMILY_BOOKING_KEYS`).

### Créneaux personnels de l'agenda (version 0.5.0)

- **Données** (migration `core.0020_creneaux_personnels`, réversible : le retour arrière supprime la table, donc les
  créneaux saisis depuis) : `core.PersonalSlot` (professeur, `starts_at`, `ends_at`, `title` 80 caractères, `note` 500,
  `blocks_bookings` vrai par défaut, `created_by` en `SET_NULL` + `created_by_name` recopié à la suppression du compte :
  entrée de `accounts.services.KEPT_NAMES`). Vu des agents qui voient l'agenda (`visible`), modifié par ceux qui le
  gèrent (`managed`) ; jamais des familles.
- **Écritures** : `core/services/personal.py` (`add`, `update`, `delete`), sous le verrou du **professeur** (même verrou
  que la réservation), puis du créneau. Un créneau bloquant posé sur des rendez-vous à venir (`bookings_under` :
  `STATUSES_UNDER` = `UPCOMING_STATUSES` + `claim`) lève `BookingsUnderSlot` tant que l'agent n'a pas confirmé CETTE
  liste (`confirmed_ids`, revérifiée sous verrou ; à la modification, seuls les rendez-vous nouvellement couverts
  comptent). Jamais d'annulation. Une **demande prioritaire** (`claim`, `is_claim`, `split_under`) est listée à part :
  elle n'occupe pas le créneau et `confirm_claim` recalcule le créneau SANS `include_personal` ; si les heures sont
  encore bloquées quand la famille confirme, elle n'aboutit pas (`CLAIM_FAILED`, autre créneau proposé). C'est voulu
  (les heures bloquées ne sont plus proposées aux familles) ; l'agent en est prévenu dans la liste, le détail, le
  message après l'enregistrement et le journal (`claims_under`). `update` refuse une version périmée
  (`expected_updated_at`, `SlotChanged`).
- **Moteur** : `availability.free_slots_by_day` retire les créneaux qui chevauchent un créneau personnel bloquant,
  comme une fermeture (familles, rapports, aperçu). Avec `include_personal=True` (saisie et déplacement par un agent
  seulement : `staff/actions.py`, `staff/slots.py`), ils restent, marqués `Slot.personal` (`PersonalBlock`).
  `booking.create_booking` / `move_booking` : un agent sur un tel créneau sans `allow_personal` → `PersonalSlotConflict`
  (sous-classe de `SlotUnavailable`, rien n'est écrit) ; une famille ne le trouve jamais (`SlotUnavailable`). Le rapport
  « Remplissage » lit les blocs de tous les professeurs en une requête (`blocking_personal_slots`, `personal_blocks=`).
- **Pages** : `staff/personnels.py` (`personal_slot_add`, `_detail` avec `?fragment=1` pour la boîte de dialogue de
  l'agenda, `_edit`, `_delete`), adresses `/gestion/agenda/personnel/…`. Formulaire `staff.forms.PersonalSlotForm`
  (heures de Paris sur une journée). **Changement d'heure** : `timeutils.clock_change(jour, heure)` (« missing » : heure
  qui n'existe pas, « repeated » : heure qui existe deux fois) et `clock_change_hours` ; toute heure de début ou de fin
  prise dedans est refusée (`staff.forms.clock_change_message` : « avant 02:00 ou à partir de 03:00 »), un créneau qui
  ENJAMBE le changement garde sa durée réelle. **Modification** (`slot=`) : si la date et les heures saisies sont
  celles du créneau (à la minute), ses instants enregistrés sont repris tels quels (`_same_moment`), sans contrôle du
  passé ni du changement d'heure : on corrige le titre, la note ou le blocage d'un créneau terminé. Confirmation d'un
  créneau bloquant dans la saisie et le déplacement : case `malgre_personnel` (`staff/_personal_confirm.html`), message
  `staff.actions.personal_conflict_message`, relié à la case, qui cite le bouton de la page (`CREATE_BUTTON`,
  `MOVE_BUTTON` : à garder identiques aux gabarits). Agenda : `staff.display.PersonalSlotRow` (« Bloqué » / « Note »
  avec icône sur la première ligne de la case, comme le statut d'un rendez-vous, `short_mark` ; puis le titre et
  « Personnel » ; « Personnel · bloqué » / « Personnel · note » dans le détail, `mark` ; motif ; nom du professeur
  seulement en vue « Tous les professeurs »), `DayColumn.personal_count` (ne compte pas comme rendez-vous, mais dit
  dans le nom de la colonne), `agenda.js` (`data-dialog-label` ; ouverture sur le premier rendez-vous OU créneau
  personnel ; « plus bas » pour les deux, avec le détail « 1 rendez-vous et 1 créneau personnel »). Masqués à
  l'impression, comme leur nombre au-dessus de la grille (classe `.screen-only`, masquée par la feuille d'impression
  commune) et les jours qui n'ont qu'eux. Le bouton de retour du détail dit « Retour à la page précédente » quand
  `next` n'est pas l'agenda (`comes_from_agenda`). Créneau introuvable (supprimé entre-temps, ou hors du périmètre :
  même texte, rien n'est révélé) : `visible_slot` renvoie None et `slot_gone_page` répond une page 404 propre, avec
  la saisie envoyée (`typed_values`, jamais mise dans une adresse) et un lien d'ajout qui reprend la date et les
  heures. Dans le choix d'un créneau (`staff/_slot_radios.html`), un créneau à la fois bloqué et prioritaire (ou
  « Déjà réservé ») porte les deux mentions, et `SlotPicker.free_priority_slot` le compte pour la légende.
- **Disponibilités** (`administration/views_availability.py`) : l'aperçu des créneaux libres lit les blocs une fois
  (`blocking_personal_slots`, passés à `free_slots_by_day(personal_blocks=…)`), marque les jours touchés
  (`CalendarDay.personal`, `days_touched`), marque « Prioritaire » les jours (`CalendarDay.priority`) et les créneaux
  libres d'une ouverture prioritaire, et liste les heures bloquées du jour choisi (`personal_block_rows`, lien vers
  le détail avec `next` vers la page). La page n'est ouverte qu'aux agents qui gèrent le planning, qui voient donc cet
  agenda.
- **Exercice des droits** : ni l'anonymisation ni l'effacement ne touchent aux créneaux personnels (textes libres).
  L'aperçu RGPD (`administration.privacy.personal_slots_citing`) liste ceux de l'agenda des professeurs concernés dont
  le titre ou la note contient le prénom ou le nom d'un élève (3 lettres au moins, sans tenir compte des majuscules,
  30 au plus) : l'administrateur les corrige avant d'effacer. La commande `erase_personal_data` le rappelle.
- **Agenda demandé hors du périmètre** (requête forgée sur `personal_slot_add`, ou droits retirés depuis l'affichage) :
  `staff.personnels.refused_teacher` note `staff_action_refused` (`action=personal_slot_add`, `teacher` si ce sont des
  chiffres ordinaires) ; le formulaire refuse ensuite la valeur (200, saisie gardée), rien n'est créé.
- **Journal** : `staff_personal_slot_added` / `_updated` / `_deleted` / `_refused` ; détails `personal_slot`,
  `starts_at`, `ends_at`, `blocks_bookings`, `bookings_under`, `fields` — **jamais le titre ni la note** (textes libres
  gardés moins longtemps que le journal). `over_personal_slot` sur `staff_booking_created` / `_moved` quand l'agent a
  confirmé un créneau bloqué.
- **Conservation et export** : `notifications.services._delete_old_personal_slots` (même seuil que l'anonymisation des
  rendez-vous, compteur `personal_slots` de la purge) ; export complet `personal_slots` / `creneaux-personnels.csv`.

### Agenda modifiable (version 0.5.0)

Demande du propriétaire : tout se fait depuis l'agenda (ajouter, modifier, supprimer un créneau ou un rendez-vous).
Aucune nouvelle écriture : l'agenda mène aux pages existantes (saisie d'un rendez-vous, ouverture, fermeture, créneau
personnel), qui revérifient les droits et reviennent à l'agenda par `next` ; seule « rouvrir une partie d'une
fermeture » est nouvelle.

- **`staff/agenda_edit.py`** : `free_slot_rows` (créneaux libres de la semaine, MÊME calcul que les familles :
  `availability.free_slots_by_day` sans `include_replaceable` ni `include_personal`, horizon compris ; professeur
  inactif : aucun ; paramètres du site et créneaux personnels déjà lus par la vue, pas de requête de plus),
  `closure_rows` (fermetures coupées aux heures d'ouverture du jour, `availability.opening_hours_by_day`, pour qu'une
  fermeture d'une semaine ne remplisse pas la grille de minuit à minuit), `week_exceptions` (une requête pour les
  ouvertures et fermetures de la semaine, partagée avec `prioritaires.week_priority(..., exceptions=)`),
  `week_changes` (liste « Ouvertures et fermetures de la semaine »), et la page **`agenda_actions`**
  (`staff:agenda_actions`, `/gestion/agenda/actions/`, GET seulement) : `?prof=&jour=&heure=` ou `?prof=&creneau=<instant
  ISO>` (créneau exact, sans ambiguïté dans l'heure répétée d'octobre), `&fragment=1` pour la boîte de dialogue,
  `&next=` pour le retour. Elle dit ce qui se trouve à ce moment (`StateLine`) et propose des liens (`ActionLink`) ;
  réservée aux professeurs GÉRÉS par l'agent (`AgendaActionsForm.prof` ne propose qu'eux ; aucun : page 403 ; professeur
  demandé hors de ses agendas gérés : erreur du formulaire ; les deux notés `staff_action_refused`). Heure prise dans
  un changement d'heure : `staff.forms.clock_change_message`, seules les actions de la journée restent.
- **Vue `staff.views.agenda`** : `several` (plusieurs agendas superposés) ou `single` (un seul professeur, choisi ou
  seul visible). Nom du professeur sur les cases et dans le texte lu (`show_teacher` des lignes) seulement si
  `several`. Créneaux libres ordinaires et heures fermées seulement en vue `single` (en vue superposée : créneaux
  prioritaires libres comme avant, et une phrase pour choisir un professeur). « Ajouter » par jour (`DayColumn.add_url`,
  jours à venir) et attributs `data-actions-url`, `data-start-minute`, `data-pixels-per-minute`, `data-day` pour le
  clic sur une heure, seulement pour un agent qui gère l'agenda affiché. Semaine vide à venir : la grille reste
  affichée pour lui (on doit pouvoir y ajouter) ; semaine passée vide : non. Nombre de requêtes fixe, quel que soit le nombre de rendez-vous, de créneaux et
  de fermetures (`AgendaPerformanceTests`, `SingleAgendaQueriesTests`).
- **Lignes** (`staff/display.py`) : `FreeSlotRow` sert aux créneaux ordinaires (`reason` vide) et prioritaires
  (`is_priority`), avec `actions_url` / `link_url` ; `FreeRange` et `list_entries` regroupent les créneaux libres
  consécutifs dans la vue Liste (téléphone) ; `ClosureRow` ; `show_teacher` sur toutes les lignes. `staff/agenda.py` :
  `DayColumn.count` ne compte que les rendez-vous, `free_count` (ordinaires), `priority_free_count`, `closure_count`,
  `WeekGrid.is_empty`.
- **Disponibilités** (`administration/views_availability.py`) : `closure_add` pré-remplie (`jour`, `debut`, `fin`,
  `journee=1`, `closure_initial`) et `next` gardé par le formulaire, l'aperçu et la confirmation (`agenda_return`) ;
  `closure_delete` avec `next` ; **`closure_reopen`** (`availability_closure_reopen`, `debut` / `fin` en instants ISO,
  GET = confirmation sans effet, POST sous le verrou du professeur, fermeture relue : raccourcie, coupée en deux ou
  supprimée ; événement `availability_closure_reopened`, détail `closures_kept`) ; `open_add` pré-remplie (`debut`,
  `fin`). `availability_delete.html` accepte `hidden_values` et `submit_safe`.
- **Script** (`staff/static/staff/agenda.js`) : `openFragment` charge tout lien `data-booking-link` dans le `<dialog>`
  (rendez-vous, créneau personnel, créneau libre, heures fermées, « Ajouter ») ; clic sur une heure vide : quart d'heure
  calculé depuis `data-start-minute` et l'échelle ; formulaires `data-dialog-form` (GET) affichés dans la boîte ; focus
  sur le résumé d'erreurs s'il y en a un (`[data-focus-on-load]`), sinon sur le titre quand le contenu change, retour
  au lien « Ajouter » du jour (retrouvé par sa date) à la fermeture. Sans script, les mêmes liens ouvrent les pages
  complètes.
- **« Nouveau rendez-vous »** de la barre d'outils (`staff.views.new_booking_url`) : dans l'agenda d'un seul professeur
  géré, `prof` et `jour` (premier jour à venir de la semaine affichée) ; sinon `next` seul.
- **Créneau personnel depuis un créneau précis** (`creneau=`, `build_moment_actions(..., exact=True)`) :
  `agenda_edit._personal_end` préremplit la fin à la fin de ce créneau, jamais après le début du rendez-vous suivant ;
  un clic sur une heure (`heure=`) ou « Ajouter » d'un jour gardent une heure (`PERSONAL_DEFAULT_MINUTES`).
- **Feuille de style** : `.agenda-free-slot` (vert, tirets) et `.is-priority-free` (ambre, rayures), `.agenda-closure`,
  `.agenda-day-add`, légende `.legend-kind`, page des actions `.moment-*`. Rien de tout cela à l'impression.
- **Motifs** (texte libre d'une fermeture ou d'une ouverture ordinaire : « arrêt maladie »…) : montrés seulement aux
  agents qui GÈRENT ce professeur (`closure_rows(can_manage=…)`, `week_changes` : `reason` vide sinon), comme sur la
  page Disponibilités, réservée à ces agents. Ne pas les rendre à un lecteur ou à un collègue en lecture seule
  (`ReasonsVisibilityTests`). La page des actions, réservée aux agents qui gèrent l'agenda, les montre.
- **Ce qui empêche d'ajouter** (`Found`, calculé une fois par `build_moment_actions`) : `beyond_horizon` (jour au-delà
  de `booking_horizon_days` : ni les familles ni les agents ne réservent ; la fenêtre et l'agenda donnent la date),
  `whole_day_closed` et `hours_closed` (fermetures FUSIONNÉES, `_union` / `_covers` : une journée fermée en deux
  morceaux l'est aussi), créneaux bloqués par un créneau personnel (`day_personal_free`, `include_personal=True` comme
  la saisie : « Ajouter un rendez-vous sur ce créneau (confirmation demandée) »). L'aide des ouvertures ne promet des
  créneaux aux familles que si rien ne les en empêche (`_opening_warning`).
- **Rouvrir** (`_reopen_actions`) : « Rouvrir ce créneau » seulement si le créneau cliqué EST la fermeture (mêmes
  instants) ; fermeture plus grande : « Rouvrir ce créneau seulement » (`closure_reopen`) et « Rouvrir toute la période
  fermée » (avec la période, aussi dans `ActionLink.sr_suffix` pour les lecteurs d'écran) ; heure hors des horaires
  (pas de créneau) : « Rouvrir toute la période fermée » seule. Ce que deviennent les créneaux rouverts se calcule à
  UN endroit, `core.services.availability.reopen_obstacles` (rendez-vous gardés, créneaux personnels bloquants,
  AUTRES fermetures et si elles couvrent toute la période ; la fermeture rouverte mise à part) : aides de la fenêtre
  (`_slot_outcome`, `_period_outcome`), confirmation et message de `closure_reopen` (`reopened_text`), confirmation de
  `closure_delete` (`deleted_closure_text`). Plusieurs fermetures à la même heure : chaque lien « Rouvrir » porte la
  période de sa fermeture (aide écrite et `sr_suffix`).
- **Périodes sans « 00:00 »** : `prioritaires.period_text` / `period_phrase`, `agenda_edit._period` et
  `administration.views_availability.describe_period` écrivent jour par jour (« de 09:30 à la fin de la journée »,
  « du début de la journée à 09:00 », « (journée entière) »). Une fermeture qui ne touche aucune heure d'ouverture de
  la semaine est signalée dans la liste (`ChangeItem.outside_hours`, heures de `week_hours` : horaires habituels de
  tous les professeurs affichés en UNE requête, `availability.opening_hours_by_day(..., rules=)`).
- **Changement d'heure** : la vue Liste trie les lignes d'un jour par INSTANT (UTC) avant `list_entries` (la grille
  les range par heure affichée). Pas de fermeture, d'ouverture ni de créneau personnel prérempli avec une heure prise
  dans le changement d'heure (`_wall_clock`, `_form_hours` : les formulaires saisissent « jour + heure » et ne
  sauraient pas laquelle des deux 02:30 ; attention à `fold=1`, que `.time()` garde) ; le libellé dit alors « ce
  jour-là » au lieu d'annoncer une heure non préremplie, et la phrase « tombe pendant le changement d'heure » est
  réservée à ce cas. Un créneau qui finit à minuit (23:30 – 00:00) se ferme avec `jour_fin=` (lendemain, 00:00 ;
  `closure_initial` remplit la date de fin). Dans les textes, `_hm_text` précise « (heure d'été) » / « (heure
  d'hiver) » pour une heure qui existe deux fois (`_hm` reste la valeur « HH:MM » des adresses).
- **Adresses modifiées à la main** : `prof` n'est lu comme numéro que s'il est fait de chiffres ordinaires
  (`re.fullmatch(r"[0-9]{1,9}")` : `"²".isdigit()` est vrai mais `int("²")` échoue) ; `timeutils.parse_iso_datetime`
  refuse un instant hors de `EARLIEST_DATE` – `LATEST_DATE` (1900 – 2999), dont la conversion de fuseau ou le calcul
  de la journée lèverait `OverflowError` (`creneau`, `debut`, `fin` : valeur ignorée, ou « Ce créneau n'est plus
  valable »).
- **Page des actions** : identifiants `moment_prof`, `moment_jour`, `moment_heure` (`AgendaActionsForm`,
  `auto_id="moment_%s"`), distincts de ceux des filtres de l'agenda (`id_prof`) dans la boîte de dialogue ; erreur
  « prof » écrite en texte simple quand la liste n'est pas affichée (un seul agenda géré : titres « Choisissez le
  moment » / « Choisir le moment », et `choice_intro` dit sur quel agenda « Voir les actions » ouvre la page) ; champ
  caché `choisir=1` dans son formulaire : « Voir les actions » sans professeur répond « Choisissez un professeur. ».
  Refus noté `staff_action_refused`, `action="agenda_actions"` (libellé dans `DETAIL_VALUE_LABELS`), `teacher` =
  professeur demandé.
- **Semaine passée** (`can_add_here` : la semaine compte un jour d'aujourd'hui ou à venir) : ni grille vide, ni
  consigne « Ajouter », ni clic sur les heures. Dans la semaine en cours, les colonnes des jours passés portent
  `is-past` et le script n'y ouvre rien ; il retrouve le lien « Ajouter » d'une colonne par sa date
  (`data-day-add="AAAA-MM-JJ"`) pour y rendre le focus, sinon le cadre de la grille (`.agenda-scroll`, focalisable).
- **Tests** : `staff/tests/test_agenda_modifiable.py` (grille, droits par rôle, page des actions, fermer et rouvrir,
  changement d'heure, parcours de bout en bout : un rendez-vous ajouté depuis l'agenda disparaît du site des familles) ;
  `staff/tests/test_agenda_modifiable_relecture.py` (motifs par rôle, jour fermé, horizon, noms des actions
  « Rouvrir », périodes, focus, semaine passée, journal, erreurs, créneau personnel, nuit du changement d'heure) ;
  `staff/tests/test_agenda_modifiable_relecture2.py` (adresses modifiées à la main sans erreur 500, aides de
  « Rouvrir » et fermetures qui se chevauchent, créneau qui finit à minuit, heures d'été et d'hiver, agent d'un seul
  agenda).

### Agenda personnalisable (version 0.5.0)

Demande du propriétaire : l'agenda doit être personnalisable (couleur des cases, contenu…), chaque agent pour
lui-même (aucun réglage commun). Page « Personnaliser mon agenda » (`staff:agenda_display`,
`/gestion/agenda/personnaliser/`), liée depuis l'agenda (avec `next`) et depuis le menu « Mon compte »
(`resco/_account_links.html`), ouverte à tous les rôles.

- **Données** (migration `core.0021_affichage_agenda`, réversible : le retour arrière supprime la table, chaque agent
  retrouve l'affichage d'origine) : `core.AgendaDisplay`, une ligne par agent (`OneToOneField`, **CASCADE** : supprimée
  avec le compte ; `accounts.services.deletion_counts["agenda_display"]` et une phrase sur la page de confirmation).
  Couleurs `color_<sorte>` (`AGENDA_STATUS_KINDS` : confirmed, pending, unrecorded, attended, absent, cancelled ;
  `AGENDA_OTHER_KINDS` : free, priority, personal, closure) en « #rrggbb » minuscules ou vide, `booking_colors`
  (« teacher » : couleur de chaque professeur, l'origine ; « status » : une couleur par statut), `show_*` (heure,
  élève, instrument, statut, mention prioritaire, professeur, titre d'un créneau personnel), `start_hour` /
  `end_hour` (0–23 / 1–24, heures de Paris), `weekdays` (« 0123456 », 0 = lundi), `default_view`, `show_cancelled`,
  `scale` (normal, fixe, large, xlarge ; « fixe » = « Normale, sans agrandissement », dessinée à l'échelle normale
  toutes les semaines : cette valeur n'est **jamais** dans `staff.agenda.SCALES`, `staff.affichage.drawn_scale` est le
  seul passage d'une hauteur choisie vers les échelles dessinées et donne « normal » pour « fixe » ou une valeur
  inconnue ; au retour vers la 0.7.0-rc1, la migration `core.0028` remet « fixe » à « normal »). Contraintes de base
  sur les couleurs, les heures et les jours. **Pas de ligne =
  affichage d'origine** ; « Revenir à l'affichage d'origine » (`agenda_display_reset`) : GET = page de confirmation
  (`staff/agenda_display_reset.html`, « Oui, revenir à l'origine » / « Garder mes choix », sans script), POST =
  supprime la ligne. La page de réglage y mène par un lien, plus par un formulaire qui effaçait d'un clic.
- **`staff/affichage.py`** : `look_for(user)` → `AgendaLook` (valeurs illisibles → valeurs d'origine), palette proposée
  par statut (`STATUS_DEFAULTS`), libellés, `case_classes(sorte)` (« has-own-color ag-own-<sorte> »), `stylesheet()`
  (une règle de variables `--ag-fill`, `--ag-fill-alt`, `--ag-ink`, `--ag-edge` par sorte colorée, aucun commentaire),
  `stylesheet_url` (vide sans couleur : aucune requête de plus). Couleurs calculées par
  `core.teacher_colors.case_colors` : texte blanc, sombre ou **noir** (`readable_ink`, 4,5:1 garanti, y compris sur la
  teinte des motifs), bordure à 3:1 sur le fond le plus sombre où une case ou une pastille de légende peut se trouver
  (`PAGE_BACKGROUND`, #f7f6f2, donc aussi sur le blanc et la colonne du jour). Couleur foncée : bordure de la couleur
  du fond ; `background-clip:padding-box` (fin de `staff.css`) garde visibles les vides des tirets et des pointillés. Feuille servie par `staff:agenda_display_css`
  (`/gestion/agenda/mes-couleurs.css`, propre à l'agent connecté, `no-store` comme tout `/gestion/`, `Vary: Cookie`).
  Règles qui utilisent ces variables : fin de `staff/static/staff/staff.css` (`@media screen` : rien à l'impression).
  La forme des cases (tirets, pointillés, motifs, texte barré, mots) ne change jamais.
- **Gabarit** (`staff/agenda.html`, `{% load agenda_affichage %}`) : filtres `case_look` (ligne) et `kind_look` (nom de
  sorte, légende) de `staff/templatetags/agenda_affichage.py` ; `case_kind` sur chaque ligne de `staff/display.py`.
  Le nom lu (`summary`) reprend les mots écrits dans la case (« bloqué », « jusqu'au 09/11 14:30 », puis la date
  complète) pour la commande vocale ; en lecture seule (case sans lien), le texte visible porte `aria-hidden` et seule
  la phrase `sr-only` est lue. Une information masquée n'est jamais retirée du nom lu (`aria-label` = `summary`) ni de l'info-bulle ; dans la vue
  Liste, elle reste imprimée (`print-only` : feuille d'émargement complète) et l'heure reste écrite. **Statut masqué**
  : icône par statut (`display.STATUS_ICONS`, `BookingRow.status_icon`) dans une étiquette blanche, et légende des
  statuts présents (`legend_statuses`) dès qu'une couleur ou une icône remplace le mot. Chaque icône de statut ne sert
  à rien d'autre dans l'agenda (« À renseigner » : `question`, « Annulé » : `calendar-x` ; le crayon est celui d'une
  « Note », le cercle barré celui de « Fermé » ; test `IconesDesStatutsTests`). En mode « une couleur par
  statut », la légende des couleurs des professeurs disparaît.
- **Grille** (`staff.agenda.build_week(..., start_minute=, end_minute=, weekdays=, pixels_per_minute=,
  fixed_hours=)`, valeurs d'origine par défaut) : la plage s'élargit toujours aux rendez-vous et aux créneaux
  personnels des jours affichés. Heures d'origine (8 h – 19 h, `AgendaLook.fixed_hours` faux) : elle s'élargit aussi
  aux créneaux libres et aux fermetures, comme avant. **Heures choisies** (`fixed_hours` vrai) : un créneau libre ou
  une fermeture entièrement en dehors n'est pas dessiné (`WeekGrid.outside_hours`), à cheval sur une limite il est
  dessiné dans la plage (texte de la case : ses vraies heures) ; la vue nomme les absents sous le titre
  (`affichage.outside_hours_notes`, créneaux consécutifs regroupés par jour) avec « Afficher toutes les heures »
  (paramètre `heures=toutes` de l'agenda, `AgendaFilterForm.heures`, gardé par `agenda_query` et le formulaire des
  filtres, seulement pour un agent qui a choisi ses heures) puis « Revenir à vos heures ». Sans cela, choisir « 13:00 »
  était sans effet pour un professeur qui reçoit aussi le matin. **La vue Liste n'a pas de grille** : elle montre
  aussi ces cases (`DayColumn.outside_hours`, `DayColumn.rows`, `display.day_entries`, ordre des instants) ; les
  nombres (`free_count`, `closure_count`…), la légende et `is_empty` les comptent. Les deux phrases des heures sont
  propres à la grille : absentes en vue Liste, cachées sur téléphone (classe `agenda-grid-note`, `staff.css`, sous
  640 px, là où la liste remplace la grille). Un jour masqué qui compte un rendez-vous ou un
  créneau personnel est **affiché quand même** (`WeekGrid.forced_days`, phrase sous le titre), les autres sont dans
  `hidden_days` (phrase, avec un lien vers la page de réglage, `display_url`). Ces phrases sont `screen-only` : la feuille imprimée ne change pas. Moins de 7 jours : classe `ag-cols<n>` ; hauteur : classe `agenda-scale-<nom>` (variable
  `--ag-ppm`, quadrillage) ; `SCALES` ; tout dans la feuille produite `agenda-grille.css` (à régénérer).
- **Vue** (`staff.views.agenda`) : `annules` et `vue` de l'adresse priment ; absents, ceux de l'agent.
  `agenda_query(..., look)` n'écrit `annules` / `vue` que s'ils diffèrent de l'ouverture de l'agent (`annules=0` quand
  l'agent les affiche d'habitude) : sans réglage, les adresses sont celles d'avant. Depuis la version 0.7.0, les
  annulations se choisissent par le lien `cancelled_toggle_url` des autres actions (plus de case) ; le formulaire des
  filtres garde le choix en cours par un champ caché `annules` s'il diffère de celui de l'agent (une adresse
  `annules=0&annules=1` reste lue : la dernière valeur compte). Une requête de plus par page (les réglages).
- **Page de réglage** (`staff.forms.AgendaDisplayForm`) : `several_agendas=False` (agent qui ne voit qu'un agenda,
  `len(permissions_of(request).visible) <= 1`) retire la case « Nom du professeur… » ; `values()` ne la donne plus et
  la valeur enregistrée reste. Aides communes reliées : `aide-heures` sur les deux listes d'heures (aria-describedby
  posé par `_link_hours_help`, avec l'identifiant de leur erreur après validation), `aide-contenu` et
  `aide-couleurs-statuts` sur leur `<fieldset>`, `aide-autres-cases` sur chaque groupe « Autres cases ». Couleur de
  statut changée alors que « La couleur de chaque professeur » reste choisie (`unseen_status_colors`) : message
  d'information après l'enregistrement. Couleur choisie pour une autre case sans « Utiliser ma couleur »
  (`unused_other_colors` : couleur envoyée différente de celle que la page montrait ; décocher sans toucher à la
  couleur est un retour voulu à l'origine) : non gardée, message d'information. `affichage.js` coche « Une couleur par
  statut du rendez-vous » ou « Utiliser ma couleur » dès qu'une couleur change, l'annonce aux lecteurs d'écran (zone
  `annonce-affichage`, `role="status"`) et montre les phrases d'aide qui le disent (`data-script-only`, `hidden` sans
  script : sans lui elles seraient fausses). `clean()` ne revérifie pas une couleur déjà refusée par le champ (trop
  longue) : une seule erreur. **« Enregistrer » ramène à l'agenda** (`next`, sinon `staff:agenda`) ; le retour à
  l'origine, sans `next`, revient à la page de réglage.
- **Journal** : `staff_agenda_display_saved` et `staff_agenda_display_reset`, sans détail (préférences d'affichage).
- **Tests** : `staff/tests/test_agenda_personnalisable.py` (lisibilité de 4 913 couleurs, base, page et rôles, CSRF,
  adresses de retour, feuille du compte, agenda : origine inchangée, couleurs, contenu masqué mais lu et imprimé,
  statut par icône, heures, jours forcés, présentation, annulations, hauteur, requêtes, nuits du changement d'heure,
  suppression du compte ; après la relecture 1 : heures choisies tenues et « Afficher toutes les heures », phrases
  non imprimées, aides reliées, message des couleurs de statut, icônes propres aux statuts, case du professeur selon
  le rôle, confirmation du retour à l'origine ; après la relecture 2 : retour à l'agenda après « Enregistrer », couleur
  d'une autre case non gardée et message, phrases du script, une seule erreur par couleur, vue Liste avec toutes les
  heures (nuit du passage à l'heure d'hiver comprise), lien de la phrase des jours non affichés).

### Revue finale de la 0.5.0 (tests)

Corrections après la revue finale, chacune avec ses tests : `administration/tests/test_rgpd_demande_prioritaire.py`
(demande prioritaire annoncée à l'aperçu RGPD et annulée seulement sur choix), `core/tests/test_revue_finale_050.py`,
`public/tests/test_revue_finale_050.py`, `personal/tests/test_revue_finale_050.py` (ce que lit la famille, résumé
d'erreurs, question en erreur), `staff/tests/test_revue_finale_050.py` (refus noté, « Nouveau rendez-vous », fin du
créneau personnel, fenêtre, couleurs, noms lus, lecture seule) et `administration/tests/test_revue_finale_050.py`
(aperçu des Disponibilités). `e2e/run.cjs` vérifie à 320 et 640 px le détail, la fenêtre et « Modifier » d'un
rendez-vous prioritaire « Non ».

**Maquette cliquable de la 0.5.0** : `docs/maquette/Rendevo-0.5.0-apercu.html` (un seul fichier, sans serveur ni
Internet, données fictives, aucun envoi) permet de tester les nouveautés de la 0.5.0 par double-clic dans Edge ou
Chrome ; sa page d'accueil « Comment tester » liste les parcours à essayer. Elle n'est pas livrée dans l'archive.

### Catégories, couleurs et rappels (version 0.6.0)

Demande du propriétaire : choisir une catégorie (« Libre », « Personnel », puis « Réunion », « Concert »… créées par
chaque professeur pour son agenda, ou communes créées par l'administrateur) en ajoutant un élément ; une couleur par
catégorie, la même pour tous mais changeable par chacun pour lui seul ; une couleur propre à un élément ; des rappels
dans le navigateur (aucun, 5 min, 15 min, 1 h, 1 jour). Phrase des créneaux prioritaires côté familles :
« … Tous les élèves peuvent le réserver. » (sans « une question vous sera posée »).

- **Données** (migration `core.0022_categories_couleurs_rappels`, réversible : le retour arrière supprime tables et
  colonnes, donc les catégories, couleurs et rappels saisis depuis) : `core.AgendaCategory` (`teacher` vide =
  commune ; nom unique sans tenir compte des majuscules par agenda, `nulls_distinct=False`), `AgendaCategoryColor`
  (couleur d'un agent pour une catégorie), `AgendaReminder` (rappel d'UN agent pour UN élément : rendez-vous, créneau
  personnel ou ouverture/fermeture, exactement un ; délais 5, 15, 60, 1440). `category` (SET_NULL : catégorie
  supprimée = catégorie de base) et `color` (« #rrggbb » ou vide, contrainte en base) sur `Booking`, `PersonalSlot`,
  `AvailabilityException`. Les catégories de base (`categories.BASE_NAMES`) ne sont pas des lignes ; leurs noms sont
  réservés.
- **Règles** : `core/services/categories.py` (droits : commune = administrateur, d'un agenda = `managed_teacher_ids` ;
  `category_for` refuse une catégorie d'un autre agenda ; `usage_counts`, `delete` ; couleurs des agents ; rappels
  `set_reminder`, `due_reminders` qui relit les agendas visibles). Écritures : `booking.set_agenda_look` (verrou du
  rendez-vous, ni version, ni historique, ni e-mail), `personal.add/update/set_look` (`SlotValues.category_id`,
  `color`), `categories.set_exception_look` ; `move_booking` vers un autre professeur retire une catégorie propre à
  l'ancien agenda (une commune reste). Formulaires : `core.forms.ItemLookFieldsMixin` (champs `category`,
  `own_color`, `color`, `reminder`) dans `PersonalSlotForm`, `OpeningForm` (avec `teacher=`) et `ItemLookForm`.
- **Pages** (`staff/categories.py`) : « Catégories de l'agenda » (`category_list`, `_add`, `_edit`, `_delete` :
  lecteur 403, catégorie d'un agenda non visible 404 noté au journal comme pour un élément, commune non
  administrateur 403), « Catégorie, couleur et
  rappel » d'un élément (`item_look`, `/gestion/agenda/apparence/<rendez-vous|personnel|ouverture|fermeture>/<n>/`,
  agenda géré seulement), feuille des teintes (`tints_css`, `?c=2c6e49-f0c808`, couleurs revérifiées, règles
  `.ag-tint-<hex>` calculées par `teacher_colors.case_colors`), rappels JSON (`agenda_reminders`). Journal :
  `staff_category_added/_updated/_deleted`, `staff_item_look_saved` (jamais le nom d'une catégorie ni une couleur).
- **Agenda** : lignes de `staff/display.py` avec `category_id`, `category_name`, `category_color`, `own_color`
  (`look_values`, catégorie lue seulement si `select_related` l'a chargée ; catégorie d'un autre agenda ignorée) ;
  créneau libre coloré par son ouverture (`opening_look`, `opening_id`). `AgendaLook.tint` : couleur propre > couleur
  de l'agent > couleur commune ; `row_classes` (filtre `case_look`), `category_legend`, `tints`. Nom de la catégorie
  écrit dans la case (`event-category`), dans le nom lu (`category_suffix`) et dans la légende. Une requête de plus
  par page (couleurs de l'agent). **Pour le glisser-déposer** (section suivante) : chaque case porte `data-item-kind`
  (booking, personal, free, closure), `data-item-id` (ou `data-opening-id`), `data-teacher`, `data-starts`,
  `data-ends` (ISO, heure de Paris) et `data-can-edit` si l'agent gère cet élément.
- **Rappels** : depuis la version 0.6.2, cloche et fenêtre de rappel sur toutes les pages de l'espace agents (section
  « Rappels comme Outlook (version 0.6.2) »). L'alerte en haut de l'agenda et `staff/static/staff/rappels.js` ont
  disparu.
- **Personnaliser mon agenda** : partie « Couleur des catégories » (`cat_own_<n>`, `cat_color_<n>`) ; « Revenir à
  l'affichage d'origine » efface aussi ces couleurs. Suppression d'un compte : couleurs et rappels partent avec lui.
- **Tests** : `staff/tests/test_categories_rappels.py` (services, droits par rôle, CSRF, pages, agenda, ouverture,
  personnaliser, rappels dont la nuit du passage à l'heure d'été, déplacement vers un autre professeur, phrase des
  familles).

### Agenda « comme Outlook » : glisser-déposer, étirer, copier-coller, répéter (version 0.6.0)

Demande du propriétaire : glisser-déposer vers un autre jour, une autre heure ou un autre professeur (confirmation et
case « Prévenir la famille » pour un rendez-vous), étirer la durée, copier-coller et « Dupliquer », répéter chaque
semaine jusqu'à une date. Les boutons existants restent ; tout se fait aussi au clavier et sans JavaScript.

- **Données** (migration `core.0023_series_repetees`, réversible : le retour arrière retire la colonne, les
  occurrences restent comme éléments seuls) : `series` (UUID, vide = élément seul) sur `PersonalSlot` et
  `AvailabilityException`. Chaque occurrence est une ligne ordinaire.
- **Services** : `core/services/series.py` (calculs purs : `weekly_ranges` aux mêmes heures de Paris, jours sautés
  quand l'heure tombe dans le changement d'heure, `MAX_WEEKS` = 52 ; `wall_shift` / `wall_delta` : décalage à l'heure
  de l'horloge ; `series_moment`). `core/services/personal.py` : `reschedule` (heures et agenda, une seule
  occurrence, verrous des deux professeurs dans l'ordre des numéros puis du créneau, `BookingsUnderSlot` comme
  `update`), `copy`, `add_series`, `series_members` (occurrences non terminées, celle choisie comprise),
  `update_series` (heures recopiées seulement si l'agent les a changées pour cette date ; `unchanged` pour celles qui
  tomberaient dans le changement d'heure ou le passé), `delete_series`. `core/services/openings.py` (ouvertures ET
  fermetures) : `create_openings` (utilisé aussi par `administration.views_availability.open_add`), `reschedule`,
  `copy`, `update_series`, `delete_series` ; dates limites des « Non » avant / après sous le verrou
  (`current_deadlines`, `notify_postponed_deadlines`) ; une fermeture déplacée, étirée ou copiée **n'annule jamais**
  de rendez-vous (`kept`, message à l'agent). `openings.families_to_notify` : nombre de familles qu'un déplacement
  ou une copie d'ouverture préviendrait (date limite repoussée), calculé dans une transaction annulée aussitôt (rien
  n'est écrit). `booking.move_booking(..., notify_family=False)` : pas d'e-mail
  `family_moved` (le professeur est prévenu, l'historique porte `FAMILY_NOT_NOTIFIED_KEY`, affiché « Famille non
  prévenue par e-mail ») ; une réservation en attente reçoit toujours sa nouvelle demande de confirmation. Un e-mail
  à la famille encore en file (`FAMILY_STATE_KINDS` : confirmation, déplacement précédent, nouveau lien) qui citait
  l'ancien horaire part au nouvel horaire à sa place (`_refresh_unsent_family_email` ; le rendez-vous renvoyé porte
  `family_email_refreshed`, que `staff.actions.moved_page` dit à l'agent et note au journal).
- **Pages** (`staff/agenda_moves.py`) : `agenda_move` (`/gestion/agenda/deplacer/<sorte>/<n>/`, sortes `rendez-vous`,
  `personnel`, `ouverture`, `fermeture`) et `agenda_copy` (`/gestion/agenda/dupliquer/…`, rendez-vous : 409, il
  appartient à une famille). GET = formulaire `staff.forms.ItemMomentForm` (identifiants `nouveau_*`), prérempli par
  `?prof=&jour=&debut=` (décalage de l'élément ; `depuis` : début de la case glissée, pour un morceau de fermeture) ou
  `?jour_fin=&fin=` (étirer) ; rien n'est modifié. `?fragment=1` : boîte de dialogue. `?direct=1` : le formulaire porte
  `data-auto-submit` quand rien n'est à confirmer (jamais pour un rendez-vous, ni s'il y a des rendez-vous dessous, ni
  en changeant de professeur, ni pour une ouverture dont le déplacement préviendrait des familles : la fenêtre dit
  combien). Rendez-vous : la question montrée (« Déplacer le rendez-vous de Léa au … chez … ? ») est renvoyée dans le
  champ caché `vu` (« <professeur>|<AAAA-MM-JJTHH:MM> », `ItemMomentForm.shown_key`) ; en POST, si le professeur ou
  le début envoyés diffèrent (ou si la question n'a jamais été montrée), rien ne bouge et la page repose la question
  (`question_changed`). Avec le script, la fenêtre (`data-refresh-question`) se recharge à chaque changement de
  professeur, de date ou d'heure (`?prevenir=0` garde la case décochée). Après le déplacement ou la copie d'une
  ouverture : avertissements de la page « Modifier » (`administration.views_availability.opening_warnings`). Rendez-vous : `booking_check` dit si l'heure est un créneau libre (sinon liens vers les
  heures libres du jour), bloquée par un créneau personnel (case `malgre_personnel`) ou prise par un « Non »
  remplaçable (renvoi à la page « Déplacer »). Droits : élément hors des agendas vus = 404 noté
  (`staff_action_refused`, `action` = `agenda_move` / `agenda_copy`), non géré = 403, professeur d'arrivée non géré
  refusé (formulaire, puis `agenda_move_target` / `agenda_copy_target`). La page « Déplacer » habituelle d'un
  rendez-vous (`booking_move`) a aussi la case « Prévenir la famille » (`MoveForm.prevenir`, `prevenir_vu` : un ancien
  formulaire sans elle prévient la famille).
- **Répéter** : `core.forms.RepeatFieldsMixin` (`repeat`, `until` vérifié par `check_repeat`, `scope` « Seulement… /
  Toute la série ») dans `PersonalSlotForm` (ajout ; `scope` en modification si `series_count`) et `OpeningForm`
  (`adding=True`, `series_count`). Suppression : `SeriesScopeForm` (créneau personnel), `scope_choices` de
  `availability_delete.html` (ouverture). Rappel choisi à l'ajout : posé sur chaque occurrence.
- **Journal** : déplacement d'un créneau personnel = `staff_personal_slot_updated` (avant / après avec `teacher`) ;
  d'une ouverture = `availability_open_updated` ; d'une fermeture = `availability_closure_updated` (nouveau,
  `bookings_kept`). Copie : événement d'ajout habituel avec `copied_from`. Série : `series_count`. Déplacement d'un
  rendez-vous sans e-mail : `family_notified` = faux sur `staff_booking_moved`.
- **Script** (`staff/static/staff/agenda.js`, dernier bloc ; grille avec `data-move-base`, `data-copy-base` —
  « SORTE/0/ » remplacé —, `data-next`, `data-today`, `data-several` ou `data-teacher`, seulement pour un agent qui
  gère l'agenda affiché) : glisser à la souris ou au stylet (événements de pointeur, jamais au doigt : sur écran tactile
  le doigt fait défiler, les boutons restent), poignée `.agenda-resize-handle` sur les cases `data-resizable`, Ctrl+C
  / Ctrl+V (copie gardée dans `sessionStorage`, et en mémoire si indisponible), « Coller ici » ajouté à la fenêtre
  « Que voulez-vous faire ? » (événement `agenda-loaded` de la boîte), menu du clic droit (`role="menu"`, flèches,
  Échap ; ajouté dans `<main>`, en position fixe, fermé au défilement). Pointeur relâché hors de la grille : rien ne
  bouge (« Déplacement annulé. »). Il ne fait qu'ouvrir les pages ci-dessus (`window.rendevoAgenda.open`, avec envoi direct du formulaire
  `data-auto-submit` lu par `DOMParser`). Cases : `data-copyable`, `data-resizable`, `data-label`, et pour une
  fermeture ou un créneau libre d'ouverture `data-shown-starts` / `data-shown-ends`. Liste de la semaine et détail
  d'un créneau personnel : boutons « Déplacer » et « Dupliquer » (`staff.links.item_move_url`, `item_copy_url`).
- **Durée d'un rendez-vous** (version 0.6.1, décision du propriétaire : « oui si personne n'a réservé là où
  l'étirement va ») : voir la section suivante.
- **Tests** : `staff/tests/test_agenda_glisser.py` (calculs de série et changement d'heure, « Prévenir la famille »,
  page de confirmation, heure non libre, version périmée, autre professeur, droits par rôle, 404 noté, CSRF, créneaux
  personnels déplacés / étirés / copiés, fermeture qui laisse les rendez-vous, morceau d'une fermeture de plusieurs
  jours, ouverture prioritaire et dates limites, séries des créneaux personnels et des ouvertures, attributs de la
  grille ; concurrence réelle : deux glissements vers la même heure, un seul aboutit).

### Changer la durée d'un rendez-vous (version 0.6.1)

- **Service** : `core.services.booking.change_duration` (agent seulement ; même début, nouvelle fin). Verrou du
  professeur puis du rendez-vous (ordre de `move_booking`), version vérifiée, rendez-vous à venir (`UPCOMING_STATUSES`,
  pas commencé). `duration_problem` : 15 min à 4 h (`MIN_DURATION_MINUTES`, `MAX_DURATION_MINUTES`), fin au quart
  d'heure de l'horloge, le même jour (durée comptée en UTC : juste au changement d'heure). `duration_obstacles` :
  seules les heures **ajoutées** [fin actuelle, nouvelle fin) sont vérifiées ; tout rendez-vous non annulé
  (`pending` et `claim` compris, bien que `claim` n'occupe pas le créneau pour la contrainte), créneau personnel
  `blocks_bookings`, fermeture. Refus : `DurationRefused` (`obstacles`, message lisible). `booking_no_overlap` reste
  la garantie ultime (traduite en `DurationRefused`). `outside_opening_hours` : hors des heures du jour
  (`availability.opening_hours_by_day`) = permis, `outside_hours` sur le rendez-vous renvoyé.
- **Historique et e-mails** : action `moved` avec `avant` / `après` comme un déplacement (les calculs de l'horaire
  connu, `mail.state_at`, marchent tels quels) et `DURATION_CHANGED_KEY` (`{"avant": 30, "après": 60}`), affichée
  « Changement de durée » et « Durée : 30 min → 1 h » (`staff.display`). E-mails d'un déplacement : `family_moved`
  (texte « La durée de votre rendez-vous… a changé » quand le début ne change pas), ou rien avec `notify_family=False`
  (`_refresh_unsent_family_email` comme pour un déplacement), nouvelle demande pour une réservation en attente,
  `notify_teacher(…, "moved")` (texte seul : plus d'invitation Outlook depuis la 0.7.0-rc2).
- **Créneaux des familles** : le moteur retire tout créneau qui chevauche un rendez-vous. `availability._slot` ne
  propose un créneau prioritaire « remplaçable » que si le rendez-vous « Non » **commence** à ce créneau : un « Non »
  étiré ne rend pas remplaçable le créneau qu'il recouvre.
- **Page** : `staff.agenda_moves.agenda_duration` (`/gestion/agenda/duree/rendez-vous/<n>/`, nom `agenda_duration`,
  autre sorte = 404), formulaire `staff.forms.BookingDurationForm` (`fin`, `version`, `prevenir`, `vu` = fin montrée
  dans la question ; si elle diffère, la question est reposée). `?fin=HH:MM` (poignée), `?fragment=1` (boîte). Droits
  comme « Déplacer » (404 noté hors des agendas vus, 403 non géré, `action` = `agenda_duration`). Journal
  `staff_booking_duration_changed` (`minutes_before`, `minutes_after`, `outside_hours`, `family_notified`). Bouton
  « Changer la durée » du détail (`action_flags["duration"]`, `booking_links["duration"]`).
- **Script** : grille `data-duration-base` ; case de rendez-vous à venir géré : `data-resizable` ; la poignée ouvre
  toujours la fenêtre (jamais d'envoi direct) ; menu du clic droit « Changer la durée… ».
- **Tests** : `staff/tests/test_agenda_duree.py` (service, refus par sorte d'obstacle, heures d'ouverture, changement
  d'heure, e-mail au professeur sans invitation jointe, page, droits par rôle, CSRF, grille, concurrence réelle
  étirement / réservation).
- **Maquette cliquable** : `docs/maquette/Rendevo-0.6.1-apercu.html` (comme celles de la 0.5.0 et de la 0.6.0, gardées) ;
  scénario « Changer la durée d'un rendez-vous » en tête de « Comment tester ».

### Rappels comme Outlook : cloche et fenêtre de rappel (version 0.6.2)

Demande du propriétaire : les rappels « ne sautaient pas aux yeux » (alerte en haut de l'agenda seulement). Proposition
retenue : une cloche dans l'en-tête de toutes les pages de l'espace agents et une fenêtre de rappel façon Outlook en
bas à droite. Jamais sur les pages des familles.

- **Données** (migration `core.0025_rappels_cloche_et_fenetre`, réversible) : `core.AgendaReminderState` (suite donnée
  par UN agent à UN rappel : `key`, `done_at` = ignoré ou ouvert, `snoozed_until` = reporté, `expires_at` ; unique par
  agent et clé, CASCADE avec le compte, compté dans `accounts.services.deletion_counts`) ;
  `AgendaDisplay.reminder_sound` (son, coupé par défaut, `db_default`). La clé d'un rappel
  (`DueReminder.key` : sorte, élément, délai, début) change si l'élément est déplacé ou le délai changé : c'est alors
  un nouveau rappel. Les lignes périmées d'un agent sont supprimées au passage (`set_reminder_state`).
- **Règles** (`core/services/categories.py`) : `agent_reminders` (rappels utiles aujourd'hui avec leur état
  `UPCOMING`, `PENDING` = à traiter, de l'heure du rappel ou du report jusqu'à la FIN de l'élément, `DONE`, `PAST` ;
  `today` pour la liste de la cloche ; une seule requête pour un agent sans rappel, droits relus seulement s'il en a),
  `pending_count`, `set_reminder_state` (`open`, `dismiss`, `snooze` avec `SNOOZE_MINUTES` 5, 15, 60), `delay_text`.
  `DueReminder` porte aussi `ends_at`, `title` (« Léa Martin – Piano », titre du créneau, « Ouverture de créneaux »,
  « Heures fermées ») et `teacher_name`.
- **Vues** (`staff/rappels.py`) : `agenda_reminders` (JSON, même adresse `agenda/rappels.json` ; `now`, `sound`,
  `pending`, `reminders` avec `alert_at` = heure du rappel ou du report, `state`, `done`, `today`, `url`) ;
  `my_reminders` (page « Mes rappels », `/gestion/rappels/`, où mène la cloche sans script) ; `reminder_action`
  (POST, CSRF, `too_many_actions` : `cle`, `action` = ouvrir / ignorer / reporter, `minutes`, `next` ; JSON si
  `Accept: application/json`, sinon redirection et message ; clé absente de la liste de l'agent = 404 JSON ou message,
  ce qui couvre les rappels d'un autre et les agendas qu'il ne voit plus). Le nom du professeur n'est écrit que pour
  l'agenda d'un autre.
- **Gabarits** : balises `reminders_bell` (dans `header_nav` de `resco/staff_base.html`) et `reminders_window` (bloc
  `staff_scripts`) de `core/templatetags/resco.py`, gabarits `resco/_reminders_bell.html` et
  `resco/_reminders_window.html`. Rien pour un lecteur (il ne peut pas choisir de rappel). Calcul une fois par page
  (`request._resco_reminders`) avec les droits déjà lus par la vue s'ils sont là : **une requête de plus par page** de
  l'espace agents (limites des tests de nombre de requêtes relevées d'une unité). Base indisponible (page d'erreur) :
  ni cloche ni fenêtre.
- **Script** `core/static/resco/js/rappels.js` (toutes les pages des agents) : la cloche devient un bouton
  (`aria-expanded`) qui ouvre la liste du jour ; la fenêtre (`section` nommée par son titre) s'ouvre sans prendre le
  focus ; zone d'annonce `#rappels-annonce` (`aria-live="assertive"`) présente dès le chargement ; Alt + Maj + R ;
  « Ouvrir » est un vrai formulaire POST (la page suivante est l'élément) ; « Rappeler dans » et « Ignorer » par
  `fetch` ; titre de l'onglet ; son par `AudioContext` (deux bips), créé au premier clic ou à la première touche ; une
  apparition (clé et heure) n'est annoncée et ne sonne qu'une fois par navigateur (`localStorage`), la fenêtre masquée
  par la croix le reste dans l'onglet jusqu'à un nouveau rappel (`sessionStorage`) ; onglets du même navigateur tenus
  à jour par `BroadcastChannel`. Liste relue chaque minute avec **`X-Resco-Automatique: 1`** (ne prolonge pas la
  session, `core.middleware.is_background_request`) ; arrêt si la session est finie (redirection, 401, 403). Styles
  dans `resco/css/app.css` (« Rappels de l'espace agents »).
- **Tests** : `staff/tests/test_rappels_cloche.py` (états, report, ignorer, ouvrir, état par compte sur deux postes,
  collègue, droits, CSRF, sans script, cloche sur chaque espace, lecteur, familles, son, session non prolongée, heure
  figée) ; `e2e/rappels.cjs` dans Chromium (fenêtre seule, focus, titre, annonce, raccourci, report, second poste,
  « Ouvrir », son, 390 px, sans script, axe-core) : `E2E_BASE`, `E2E_DB`, et `E2E_CHROMIUM` pour un Chromium déjà
  installé.
- **Maquette cliquable** : `docs/maquette/Rendevo-0.6.2-apercu.html` (les précédentes sont gardées) ; scénario
  « Rappels : la cloche et la fenêtre » en tête de « Comment tester » (un rappel de démonstration arrive peu après
  l'ouverture).

### Agenda sur une tablette de 10 pouces (version 0.7.0)

Audit du 27 novembre 2026 (point 5) : en 1280 × 800, la grille commençait sous le bas de l'écran ; en 800 × 1280, la
liste remplaçait la grille sans choix ; la fenêtre de rappels cachait la barre de l'agenda ; rappels rangés par heure
d'alerte. Mesures avant / après dans Chromium : grille à 1 131 px → 441 px en paysage (bandeau de développement
compris), cadre entier à l'écran.

- **Barre** (`staff/agenda.html`, section `.agenda-toolbar`, styles en fin de « Imprimer la liste » dans `staff.css`) :
  ligne 1 = semaine (`<h2 class="agenda-week-title">`, titre de niveau 2 de la page), « Nouveau rendez-vous », le menu
  « Ajouter ou modifier » (version 0.7.0-rc2, section suivante) et la liste `#agenda-autres-actions`
  (`[data-more-actions]`) des actions secondaires (depuis la 0.7.0-rc2 : impression, annulations, actualiser,
  personnaliser seulement) ; sous 1 200 px, la semaine passe sur une ligne à elle, au-dessus ; ligne 2 = date,
  professeur (seulement si `teachers|length > 1`, sinon champ caché `prof` ; `staff.views.agenda_errors` écrit alors
  l'erreur de ce champ sans lien vers lui ; la liste des réservations, elle, affiche toujours la liste « Professeur »
  et garde `form.error_list`), « Afficher », Semaine / Liste. Les conditions d'affichage des liens n'ont
  pas changé (rôles) ; « Mes notifications » n'est plus que dans le menu de gauche. Étiquettes à gauche des champs à
  partir de 1 240 px de large. En-tête de page resserré par la classe `agenda-page` du `<body>`.
- **« Plus d'actions »** (`staff/agenda.js`, bloc qui suit « Imprimer la liste », commun aux deux menus de la barre
  depuis la 0.7.0-rc2) : sans script, la liste reste des liens visibles ; avec lui, bouton à déplier
  (`aria-expanded`, `aria-controls`), Entrée, Flèches, Début / Fin, Échap qui rend le focus, Tab ou clic à côté qui
  referme ; liste placée sous le bouton et ramenée dans l'écran (`place()`). Pas de `role="menu"` : ce sont des liens.
- **Liste « Créneaux ponctuels, prioritaires et fermetures de la semaine »** (avant la 0.7.0-rc2 : « Ouvertures et
  fermetures de la semaine ») : `<details>` replié, titre résumé par `staff.views.changes_summary` (« 2 périodes de
  créneaux prioritaires, 1 fermeture »). **Légende** et phrase « Pour voir les créneaux libres… » sous la grille.
- **Grille** : tablette en portrait gardée (la liste n'est forcée que sous 640 px, `app.css`) ; sous 900 px, largeurs
  minimales des jours multipliées par `--ag-zoom` (0,72), variable lue par `agenda-grille.css` (produite par
  `staff.agenda.grid_stylesheet`). `agenda.js` : cadre réduit à la place qui reste sous la barre (au moins 260 px,
  `style.maxHeight` par le CSSOM, permis par la CSP ; événement `agenda-frame` pour les repères) ; jours coupés à droite
  ou à gauche nommés (« Voir samedi et dimanche → », classe `agenda-side-days`) et bord assombri (`more-right`,
  `more-left`) ; ouverture sur le premier rendez-vous s'il dépasse de moins de 60 px. Au doigt, le glissement vertical
  passe à la page en fin de grille (`overscroll-behavior:contain auto`).
- **Rappels** : `categories.agent_reminders` trie par heure de l'élément, puis heure du rappel (fenêtre, cloche et
  « Mes rappels » dans le même ordre). `rappels.js` : fenêtre bornée (`max-height:min(28rem, 45vh)`, la liste défile
  dedans), bouton « Réduire » / « Afficher » (`aria-expanded`, classe `is-folded`, gardé dans `sessionStorage` sous
  `rendevo-rappels-replies-<agent>` jusqu'à un nouveau rappel), Échap replie et rend le focus à l'élément d'origine
  (`focusin`, sinon la cloche) ; la liste de la cloche replie la fenêtre le temps qu'elle est ouverte, de même que
  « Plus d'actions » de l'agenda (bouton `data-fold-reminders`, événement `menu-toggle` envoyé par `agenda.js` à
  chaque ouverture et fermeture ; sans cela, la fenêtre cachait ses derniers liens en 1280 × 800). Le clic sur
  « Afficher » garde le sens qu'il avait à l'appui (`pointerdown`), la liste se refermant entre-temps. Boutons de
  44 × 44 px. Le mot « Rappels » de la cloche est caché sous 700 px (l'en-tête débordait à 640 px).
- **Tests** : `staff/tests/test_agenda_tablette.py` (barre et rôles, contrôle serveur, annulations, liste repliée,
  ordre des rappels, feuilles et scripts) ; `staff/tests/test_agenda_tablette_js.py` lance `e2e/agenda-tablette.cjs`
  (Chromium, sans serveur : pages rendues par Django, heure figée) en 1280 × 800 et 800 × 1280 au doigt, 1280 × 900 à
  la souris et au clavier, 390 × 844 ; ignoré sans Node, Playwright ou Chromium.

### Menu « Ajouter ou modifier » de l'agenda (version 0.7.0-rc2)

Choix du propriétaire : proposition A (un bouton à côté de « Nouveau rendez-vous »), avec les horaires habituels et
tout ce qui change l'agenda, pour tout modifier depuis l'agenda.

- **Contenu** (`staff.agenda_edit.edit_menu` → `EditMenu`, entrées `MenuEntry` : `key`, `label`, `hint`, `url`, `icon`) :
  groupe « Ajouter » (un rendez-vous, des créneaux ponctuels, des créneaux prioritaires, une fermeture, un créneau
  personnel, des horaires habituels) et groupe « Modifier » (les horaires habituels, les créneaux ponctuels et
  prioritaires, les fermetures, la durée des rendez-vous, les catégories de l'agenda). Adresses : celles du tableau
  « Pour l'étape agenda » de la section « Durées différentes selon les heures » (ajouts avec `jour` = premier jour à
  venir de la semaine affichée et `next` = l'agenda ; « Modifier » vers les ancres `#horaires-habituels`,
  `#creneaux-ponctuels`, `#fermetures`, `#duree` de la page Disponibilités). Professeur : celui de l'agenda affiché
  s'il est géré ; vue « Tous les professeurs » : le seul agenda géré, sinon `administration:availability_open_add_choose`
  avec `cible` (même nom que l'ancre pour les « Modifier »). « Un rendez-vous », « Un créneau personnel » et « Les
  catégories de l'agenda » reprennent les liens de la vue (`new_booking_url`, `add_personal_url`, liste des
  catégories). Entrée sans adresse = absente ; menu vide (lecteur) = pas de menu. Les pages visées revérifient tout.
- **Gabarit** : `staff/agenda.html` (`[data-more-actions][data-menu-label="Ajouter ou modifier"]`, liste
  `#agenda-ajouter-modifier`, groupes `role="group"` titrés), entrée `staff/_agenda_menu_entry.html` (nom lu = titre du
  groupe + nom de l'entrée par `aria-labelledby`, phrase d'aide en `aria-describedby`, `data-menu-entry` = `key`).
- **Script** (`staff/agenda.js`) : chaque `[data-more-actions]` reçoit son bouton (`data-menu-label`, classe
  `agenda-menu-toggle`, plus `data-toggle-class` : « Plus d'actions » garde `agenda-more-toggle`, que lit
  `e2e/agenda-tablette.cjs`) ; icône du bouton prise dans `[data-menu-icon]` ; ouvrir l'un referme l'autre ; la liste
  est placée sous son bouton, alignée à droite et ramenée dans l'écran, hauteur bornée à la place qui reste
  (`max-height` par le CSSOM, la liste défile dedans) ; `data-fold-reminders` replie la fenêtre de rappels.
- **Feuille** (`staff/staff.css`) : en menu, deux colonnes (une sous 640 px) ; sans script, cases sous la première
  ligne de la barre ; entrées de 44 px au moins, sans soulignement (règle commune des liens d'une liste contournée :
  icône, place, bordure sans script). Sous 1 200 px, `.agenda-week-nav` passe en `display:contents` et le titre de la
  semaine prend une ligne à lui : flèches, « Aujourd'hui », « Nouveau rendez-vous » et les deux menus tiennent sur une
  ligne en 800 × 1280.
- **Fenêtre « Que voulez-vous faire ? »** : noms retenus (« Nouveau rendez-vous sur ce créneau », « Fermer ce
  créneau », « Fermer ce jour-là », « Ajouter des créneaux ponctuels / prioritaires … », « Modifier ces créneaux… »),
  durée des rendez-vous de chaque plage dans « Ce jour-là » / « À cette heure », et groupe « Horaires habituels » avec
  « Modifier les horaires habituels du mardi » (`_weekly_action`, `weekly_link(teacher, day)` → `#horaires-mardi`),
  proposé même pour un moment passé.
- **Tests** : `staff/tests/test_agenda_menu.py` (adresses de chaque entrée, parcours par « Pour quel professeur ? »,
  droits et refus serveur, fenêtre, pages liées, script et feuille) ; `test_agenda_tablette.py` (barre et rôles).

### Coordonnées du conservatoire, version, traces internes (version 0.7.0)

Audit du 27 novembre 2026 (points 3 et 4) : renvois vers le conservatoire sans aucun moyen de le joindre, e-mail et
téléphone non cliquables, numéro de version et mot « archive de livraison » sur les pages publiques, commentaires de
travail dans les feuilles et scripts servis.

- **Un seul composant de contact** : `core/templates/resco/_contact.html` (variable facultative `contact_lead`, début
  de la phrase : « Pour organiser votre rendez-vous » donne « Pour organiser votre rendez-vous, contactez le
  conservatoire : » puis un lien « tel: » et un lien « mailto: » de 44 px ; sans aucun moyen : « …, adressez-vous
  directement au conservatoire. », jamais de lien vide) ; e-mails : `core/templates/emails/_contact.txt` (une ligne,
  sans retour final). `SiteSettings.contact_phone_href` (chiffres seulement, `core.models.phone_href`, aussi filtre
  `tel_href` commun) et `SiteSettings.has_contact` (un téléphone sans chiffre ne compte pas). Tout nouvel écran ou
  e-mail qui renvoie une famille vers le conservatoire passe par eux ; les pages du lien personnel (`home`,
  `elsewhere`, `unconfirmed`) l'affichent toujours, parce que les messages « Contactez le conservatoire » des vues y
  ramènent. Clé `contact` des avertissements du formulaire (`public.views.NOTICE_*`) : le début de phrase.
- **Administrateur averti** sans moyen de contact : section « Établissement et contacts » des Paramètres
  (`#contact-manquant`), tableau de bord, et contrôle **`resco.W201`** ; aucun domaine autorisé pour les notifications
  des professeurs : note `#domaines-non-restreints` des Paramètres et **`resco.W202`** (choix par défaut, gardé). Les
  deux contrôles sont dans `core/checks.py` : `deploy=True`, étiquette `database`, ils ne lisent la base qu'avec
  `check --deploy --database default` (ni `migrate`, ni `runserver`, ni `scripts/check_deploy.sh`) ; l'assistant les
  lance dans ses vérifications finales (`reglages_ouverture` : ✗ pour W201 ; W202, choix par défaut, n'y est pas
  signalé). La règle des
  domaines s'applique à la mise en file (`mail.teacher_address`) **et** à l'envoi
  (`notifications.services.teacher_recipient_reason`), adresses déjà enregistrées comprises, sans en modifier aucune.
- **Version** : plus sur la page publique « À propos » ; pied de page de l'espace agents (`resco/staff_base.html`, bloc
  `footer_extra`, balise `resco_version`). La licence (article 7.1 f) protège les mentions de version de l'interface :
  la mention reste dans l'interface. « Droit d'utilisation gratuit » : seulement si `RESCO_LICENSEE_NAME` est renseigné.
- **Traces internes** : `core/tests/test_feuilles_servies_sans_trace.py` couvre les feuilles et scripts servis **et**
  les textes visibles (gabarits hors commentaires de gabarit, pages rendues en production, e-mails, ancienne adresse
  d'abonnement, export CSV,
  chaînes des vues et services, Paramètres d'une installation neuve, bandeau d'environnement, maquette hors archive).
  Motifs : `VISIBLE_FORBIDDEN` et `visible_traces()` du même fichier ; « audit » n'y est permis que près de
  « accessibilité » ou « conformité » (déclaration RGAA). Contacts : `core/tests/test_coordonnees_conservatoire.py`
  (quatre configurations sur chaque écran concerné).

### Version 0.7.0-rc1 : ce qui change pour un développeur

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
- **Maquette cliquable** : `docs/maquette/Rendevo-0.7.0-rc1-apercu.html` (les précédentes sont gardées), groupe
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

### Version 0.7.0-rc2 : ce qui change pour un développeur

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
- **Aperçu** : `docs/maquette/Rendevo-0.7.0-rc2-apercu.html` (les précédents sont gardés) n'est pas une maquette
  cliquable : c'est une page qui présente les nouveautés avec des captures de l'application réelle (site de
  démonstration, données fictives), intégrées en WebP, et ce qu'il faut essayer. Il ne montre plus le lien avec
  Outlook. Captures d'origine, en PNG : `docs/maquette/captures-0.7.0-rc2/` (avec son `README.md`). Les maquettes
  cliquables des versions précédentes simulent l'ancienne administration et le lien avec Outlook : ne pas s'y fier
  pour la 0.7.0-rc2.
- Django 5.2.20, annoncée pour le 2 décembre 2026, n'est pas dans cette version (Django 5.2.19) : prévoir la version
  corrective (`docs/exploitation/mise-a-jour.md`, §8).

### Version 0.7.0-rc3 : ce qui change pour un développeur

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

### Version 1.1.0 : ce qui change pour un développeur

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

### Version 1.0.0 : ce qui change pour un développeur

Première version stable : la 0.7.0-rc12 figée comme base de référence. Aucune migration, aucun changement de code
de l'application.

- **Numéro** : `VERSION` vaut 1.0.0 ; ordre 0.7.0-rc12 < 0.7.0 < 1.0.0 (`scripts/tests/test_versions.sh`). Les
  versions suivantes suivent SemVer : correctif 1.0.x, nouveauté compatible 1.x.0.
- **Dossier d'exploitation** : version 1.0, validée (pastille verte : `.pastille.vert`, mise en forme par
  `scripts/dossier/filtre-word.lua` et `scripts/dossier/mise-en-forme-word.py`).
- **Base de référence** : toute évolution part de cette version ; une modification passe par la rubrique « Non
  publié » du `CHANGELOG.md`, puis un nouveau numéro et un nouveau kit.

### Version 0.7.0-rc12 : ce qui change pour un développeur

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

### Version 0.7.0-rc11 : ce qui change pour un développeur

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

### Version 0.7.0-rc10 : ce qui change pour un développeur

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

### Version 0.7.0-rc9 : ce qui change pour un développeur

Neuvième version candidate : la 0.7.0-rc8, plus une liaison à l'annuaire sans chiffrement, sur décision de la DSI.
Aucune migration.

- **`RESCO_LDAP_TLS`** (`resco/settings.py`, dixième réglage `RESCO_LDAP_*`) : vide ou `oui` = chiffrement
  obligatoire (inchangé) ; `non` = liaison en clair. `accounts/directory.py` : `_tls_choice()`, `is_plaintext()`,
  champ `_Config.encrypted` ; `_new_connection` ne crée alors aucun `ldap3.Tls`, `_establish` ne fait ni StartTLS ni
  contrôle du SAN ; `RESCO_LDAP_CA_FILE` est ignorée ; `non` avec `ldaps://` est un problème de configuration.
  `ldap_check` : étape « autorite » remplacée par un avertissement (`PLAINTEXT_WARNING`), transport en
  avertissement, explication du code 8 en clair. Tests : `accounts/tests/test_directory_sans_chiffrement.py`.
- **Assistant** (`deploy/assistant.sh`) : clé `ANNUAIRE_SANS_CHIFFREMENT` (`demander_chiffrement_annuaire`), posée
  seulement avec `ldap://` ; `regler_annuaire` écrit `RESCO_LDAP_TLS=non` sans déposer d'autorité, ou vide la
  variable. Tests : `scripts/tests/test_assistant.sh`.
- **Ordre des versions** : 0.7.0-rc8 < 0.7.0-rc9 < 0.7.0 (`scripts/tests/test_versions.sh`).

### Version 0.7.0-rc8 : ce qui change pour un développeur

Huitième version candidate : la 0.7.0-rc7, plus un mot de passe du compte de service de l'annuaire qui peut contenir
`$` et `#`. Aucune migration.

- **Caractères refusés dans `RESCO_LDAP_BIND_PASSWORD`** : `accounts/directory.py` (`_ENV_FILE_UNSAFE`) et
  `deploy/assistant.sh` (`valide_mdp_annuaire`) ne refusent plus que `"`, `'`, `\`, les caractères de contrôle et
  une espace au début ou à la fin. `$` et `#` sont sûrs dans `resco.env` écrit sans guillemets : `EnvironmentFile` de
  systemd ne développe pas `$` et ne lit `#` comme commentaire qu'en début de ligne ; `load_env_file`
  (`scripts/lib/common.sh`) lit la ligne telle quelle. Tests : `accounts/tests/test_directory.py`,
  `scripts/tests/test_assistant.sh` (écriture par `ecrire_reglage`, relecture identique par `load_env_file`).
- **Ordre des versions** : 0.7.0-rc7 < 0.7.0-rc8 < 0.7.0 (`scripts/tests/test_versions.sh`).

### Version 0.7.0-rc7 : ce qui change pour un développeur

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

### Version 0.7.0-rc6 : ce qui change pour un développeur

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

### Version 0.7.0-rc5 : ce qui change pour un développeur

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

### Version 0.7.0-rc4 : ce qui change pour un développeur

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

### Lien avec Outlook : retiré (version 0.7.0-rc2)

Le lien avec Outlook des versions 0.6.0 à 0.7.0-rc1 (abonnement d'agenda `/calendrier/<jeton>.ics` et invitation
iCalendar jointe aux e-mails des professeurs) est **retiré** par décision du propriétaire (« pas un besoin exprimé
aujourd'hui ») : il avait refusé l'abonnement relu régulièrement (trafic), et l'invitation n'annulait pas la réunion
dans Outlook dans tous les cas (annulation en masse, effacement d'une famille, professeur qui ne reçoit plus un e-mail
à chaque événement, invitations décochées après coup). Ce qui reste, et pourquoi :

- **Code** : `core/icalendar.py`, `core/services/outlook.py`, les gabarits `staff/outlook*.html`, `staff/outlook.js`
  et leurs règles CSS sont supprimés. Restent seulement :
  - `core/views_outlook.calendar_feed` (nom `calendar_feed`, GET/HEAD) : 404 en texte simple, **même texte pour tout
    jeton**, `Cache-Control: no-store`, sans lire la base ni rien noter, sans limitation (rien à deviner) ; gardé
    pour les agendas abonnés en 0.6.x, qui relisent leur adresse ;
  - `staff/outlook.retired_page` (noms `staff:outlook`, `_renew`, `_revoke`, `_help`) : message, puis l'agenda ;
  - `administration.views_teachers.teacher_outlook` (noms `teacher_outlook`, `_renew`, `_revoke`, administrateur
    seulement) : message, puis la fiche du professeur ; `views_settings.RETIRED_SUBJECTS` : l'ancien sujet
    `/parametres/outlook` ramène à la liste des Réglages. Aucune de ces adresses n'écrit quoi que ce soit, même en
    POST (jeton CSRF et droits toujours vérifiés avant) ; aucun événement n'est noté.
- **E-mails** : `mail.notify_teacher` met en file le texte seul (plus de `previous_span`, plus d'e-mail court au
  professeur auteur : `is_author` ne fait plus que retirer ses avis périmés) ; `mail.enqueue` n'a plus de
  `calendar_text` ; `notifications.services._message_of` envoie toujours un `EmailMessage` texte. Un message mis en
  file avant la mise à jour : son invitation n'est jamais jointe et elle est effacée avec le texte (envoi, annulation,
  `_claim_batch` gardent `calendar_text=""`) ; l'e-mail court « Pour votre agenda Outlook… » encore en file est
  annulé par `skip_reason` (`OUTLOOK_ONLY_SUBJECT`, `OUTLOOK_ONLY_REASON`).
- **Journal de sécurité** : plus aucun événement `outlook_feed_*` ni `calendar_feed_rate_limited` ; leurs libellés
  restent dans `administration/views_journal.py` (`EVENT_LABELS`, `DETAIL_LABELS`, `DETAIL_VALUE_LABELS`,
  `FIELD_LABELS`) pour que les anciens événements restent lisibles.
- **Export complet** : liste `calendar_feeds` toujours vide et réglages `outlook_*` à `false`
  (`fulldump.RETIRED_SECTIONS`, `RETIRED_SETTINGS`) ; clés, fichier et en-têtes gardés, `format_version` reste 2
  (`reports/EXPORT.md`, « Évolution du format »).
- **nginx** : `deploy/nginx` inchangé (emplacement `^/calendrier/` au journal d'erreurs « crit », masquage `cal_debut`) :
  sans danger, et le masquage reste utile (un retour à la 0.7.0-rc1 rendrait les anciens jetons valables) ; `core/logging.py`
  masque toujours `/calendrier/<jeton>`.
- **Base de données : aucune migration dans cette version** (retour arrière vers la 0.7.0-rc1 sans rien à faire).
  Restent **inutilisées**, à supprimer par une migration d'une version suivante (avec `format_version` 3 de l'export) :
  - `SiteSettings.outlook_feed_enabled`, `outlook_invitations_enabled`, `outlook_student_names` (colonnes de
    `core_sitesettings`) : plus aucun code ne les lit, même à « activé » (base venue de la 0.6.x) ; aucun formulaire
    ne les contient ;
  - `OutboundEmail.calendar_text` (colonne de `core_outboundemail`) : toujours vide pour un nouveau message ;
  - le modèle `CalendarFeed` (table `core_calendarfeed` : sel, empreinte, `include_personal`, `created_at`,
    `last_used_at`) : plus rien ne la lit ni ne l'écrit ; supprimée en cascade avec le professeur.
  Cette migration devra aussi retirer leurs entrées de `reports/fulldump.py` (et `RETIRED_*`), de
  `administration/tests/test_admin_reglages_sujets.py` (`RETIRED`) et des tests du retrait ; garder les libellés du
  journal tant que des événements anciens peuvent exister (durée de conservation du journal).
- **Démonstration** : `seed_demo` ne règle rien du lien ; l'adresse de notification de « Inès Lambert » est
  `ines@demo.invalid` (`seed_demo.demo_address`, sans accent : un vrai serveur d'e-mails refuse un accent avant
  l'arobase).
- **Tests** : `core/tests/test_retrait_outlook.py` (e-mails aux professeurs en texte seul pour chaque événement, même
  avec les anciennes cases à « activé » ; messages mis en file avant ; ancienne adresse d'abonnement en 404 pour un
  jeton valable avant) ; `administration/tests/test_retrait_outlook.py` (Réglages, fiche, « Mon compte », anciennes
  adresses sans effet pour chaque rôle, aucune trace « Outlook » dans les pages des agents ni dans les textes
  affichables hors des exceptions listées, anciens événements du journal lisibles).
- **Noms retenus** : les noms 14, 15 et 32 du tableau du propriétaire (« Couper le lien avec Outlook », « Aide
  Outlook pas à pas », « Lien avec Outlook ») n'ont plus d'objet ; leurs anciens noms restent dans
  `core/tests/test_noms_retenus.OLD_NAMES` (inoffensif).
- Les « comme Outlook » de l'agenda et des rappels (glisser-déposer, fenêtre de rappel) ne sont pas le lien : ils ne
  figurent que dans des commentaires et dans les guides, rien à retirer.

### Sécurité des comptes des agents (codes de secours, inactivité, appareil reconnu, secret TOTP chiffré)

Référence : [mesures.md, §3.1](securite/mesures.md). Points à connaître avant de toucher à la connexion :

- **Secret TOTP chiffré** (`core/totp_key.py`) : `StaffUser.totp_secret` est un `EncryptedTotpSecretField`. En
  Python, le secret est en clair ; en base, `t1:<id de clé>:<base64>` (HMAC-SHA256 en mode compteur + étiquette
  HMAC, chiffrer puis authentifier). Conséquences : seul un filtre `totp_secret=""` a un sens ; un `UPDATE` en SQL
  brut doit chiffrer lui-même (`totp_key.encrypt`) ; une valeur illisible devient un `UnreadableSecret` (aucun code
  accepté, `has_mfa` vrai, valeur brute réécrite telle quelle). En développement et en test, la clé est dérivée de
  `SECRET_KEY` si `RESCO_TOTP_KEY` est vide ; en production elle est obligatoire (contrôles `resco.W102`/`E102`).
  Commande `totp_key` (état, `--rechiffrer`, `--generer`).
- **Codes de secours** (`accounts/recovery.py`, modèle `core.StaffRecoveryCode`) : empreintes HMAC liées au compte,
  consommation par un seul `UPDATE … WHERE used_at IS NULL`. Les échecs passent par `devices.register_failure`, comme
  ceux du code TOTP. Page de l'annuaire : `_ldap_login(…, with_recovery_code=True)` vérifie **et consomme** le code à
  l'étape F, avant toute liaison. Générés à l'activation (`mfa_setup` → `recovery.issue_on_enrollment`) et gardés
  chiffrés en session ; `mfa_setup` redirige ensuite vers `accounts:recovery_codes?suite=…`, qui les affiche une
  fois sur une page imprimable seule (bouton « Imprimer les codes », puis « J'ai noté mes codes, continuer » vers
  la page demandée au départ). En secours, s'ils n'ont pas été vus, ils s'affichent en tête de la première page
  (`accounts.context_processors`, `accounts/_pending_recovery_codes.html`).
- **Inactivité** : `complete_login` pose `staff_login_at` et `staff_last_activity` (secondes Unix) ; une session sans
  ces horodatages (ouverte avant la 0.4, ou par `force_login` dans les tests) n'est ni contrôlée ni modifiée. Tout
  script qui interrogerait le serveur à intervalles réguliers doit envoyer `X-Resco-Automatique: 1`. Les aides
  `login` des tests (`administration/tests/admin_helpers.py`, `reports/tests/helpers.py`) posent `staff_login_at`,
  comme une vraie connexion.
- **Avertissement avant la déconnexion** (`core/static/resco/js/session.js`, balise `staff_session_timer` de
  `core/templatetags/resco.py`) : fenêtre deux minutes avant, « Rester connecté(e) » (seul moyen de prolonger :
  POST sur `accounts:session_extend`). Le temps restant est lu sur `accounts:session_status` avec
  `X-Resco-Automatique` (ne prolonge rien). La session n'est dite expirée que sur une redirection ou un refus 401 /
  403 ; une réponse 5xx, un réseau coupé ou une réponse illisible donnent un nouvel essai (10 s, puis doublé jusqu'à
  60 s, aussitôt à l'événement `online`). « Me reconnecter » garde la saisie (`sessionStorage`, jamais les mots de
  passe ni les codes), marquée `manual` : elle est remise après la reconnexion, même si la session vivait encore.
  Un POST arrivé après l'expiration renvoie, après la reconnexion, à la page du `Referer` (même site, sous
  `/gestion/`), et non à l'adresse de l'envoi (`core/middleware.py`, `_return_path`).
- **Appareil reconnu** (`accounts/devices.py`) : dans les vues, utilisez `devices.is_locked`,
  `devices.register_failure`, `devices.lock_as_seen_by` et `devices.bypasses_email_limit` au lieu des fonctions de
  `authentication`, dont les signatures sont figées par un test de contrat. Chaque essai avec un cookie valable est
  compté **avant** la vérification (incrément atomique), une fois par requête. Le budget de l'annuaire
  (`ldap_failures`) n'est jamais concerné.
- **Étape intermédiaire revérifiée** (`accounts.authentication.pre_mfa_proof_holds`, appelée par
  `accounts.views._pre_mfa_user`) : `start_pre_mfa` garde dans la session la trace de ce que la première étape a
  prouvé (compte, mode de connexion, identifiant épinglé, empreinte du mot de passe, but « connexion »), et chaque page
  de la double authentification la compare au compte relu en base. Au bout d'un lien reçu par e-mail (invitation,
  activation de l'annuaire ou Microsoft, activation du téléphone d'un compte local), appelez
  `mark_pre_mfa_activation(request)` juste après `start_pre_mfa` : la boîte e-mail est alors prouvée (but
  « activation », heure `proven_at`). Toute nouvelle page de cette étape (comme `mfa_recovery`) doit passer par
  `_pre_mfa_user`.
- **Enregistrer un téléphone exige la boîte e-mail, même pour un compte local**
  (`accounts.authentication.may_enroll_phone`, appelée par `mfa_setup`) : le mot de passe seul ne suffit pas, sauf
  pendant `StaffUser.password_enrollment_until` (compte préparé sur le serveur : `createadmin` et
  `resetmfa --mot-de-passe-suffit`, 24 heures ; constantes `FIRST_ADMIN_ENROLLMENT_HOURS`, `RESET_ENROLLMENT_HOURS` ;
  période fermée par la première connexion complète, `close_password_enrollment` ; ouverture inscrite au journal,
  `password_enrollment_opened`, et comptée par `/sante`, `password_only_enrollment_open`).
  Sinon `mfa_setup` affiche la page qui envoie le lien (`_activation_by_email`, 3 envois par heure) ; le lien mène à
  `accounts:mfa_activation` (`/gestion/invitation/<uid>/<jeton>/telephone/` : mot de passe, puis code QR),
  envoyé par `services.send_mfa_activation` (e-mail `staff_mfa_activation`). L'étape du code QR dure
  `ENROLLMENT_SECONDS` (20 minutes), celle du code d'un téléphone déjà enregistré `PRE_MFA_SECONDS` (5 minutes).
  La clé en cours d'activation et la preuve de la boîte e-mail restent dans le même navigateur, pour le même compte,
  à la reconnexion (`SESSION_SECRET_OWNER`, `SESSION_ACTIVATION_KEPT`) : le même code QR revient ; jamais sur le
  compte. `SESSION_SECRET_AT` (heure du tirage de la clé) : seul le navigateur dont la clé a été tirée après une
  autre affiche « Ce code QR est nouveau ».
- **Annulation des liens** : `StaffUser.links_revoked_at`, posé par `accounts.services.revoke_links`
  (`send_invitation` et `send_mfa_activation` l'appellent : un nouvel envoi remplace l'ancien lien ; « Annuler
  l'invitation » ou « Annuler le lien d'activation » de l'administration ; « je ne suis pas à l'origine de cette
  demande » ; changement réel de l'adresse e-mail dans `user_edit`, dans la même transaction, une simple différence
  de majuscules ne comptant pas). `activation_proof_current(proof, user)` refuse une preuve de la boîte e-mail antérieure à cette date
  (dans `may_enroll_phone`, `pre_mfa_proof_holds` et la reprise `SESSION_ACTIVATION_KEPT` de `start_pre_mfa`) ;
  `enroll` n'écrit que si `links_revoked_at` n'a pas changé pendant la requête. Les liens de réinitialisation ne
  sont pas annulés par une nouvelle demande de mot de passe. Routes de l'administration : `user_links_cancel` et
  `user_phone_activation` (POST seulement, dans `ACTION_ROUTES` de `administration/tests/admin_helpers.py`).
- **Suppression définitive d'un compte** (version 0.4.1) : vue `administration.views_accounts_delete.user_delete`
  (`comptes/<pk>/supprimer`, GET = page de confirmation sans effet, POST + CSRF + `recent_proof.verify_posted_code`,
  contexte `delete_account` ; gabarit `admin_user_delete.html`, champ du code partagé avec `admin_confirm.html` :
  `_recent_code_field.html`), règle commune bouton/serveur `deletion_refusal` (dans `account_actions` :
  `can_delete`), textes `deletion_points` (durée des journaux : `retention_text`), page de refus sans formulaire
  (titre `refusal_title` : « pour l'instant » pour un compte actif seulement). Service `accounts.services.delete_account(account, by, request)` : verrous
  dans l'ordre de `teacher_delete` (professeur, puis compte), refus d'un compte actif, de son propre compte ou d'un
  compte déjà supprimé (`ValueError`, message affichable), sessions fermées (`end_sessions`), e-mails `staff_*` pas
  encore partis annulés, adresse de notification du professeur retirée si c'était son dernier compte Professeur
  (`notification_address_to_remove` : sans cela `mail.teacher_has_left` redeviendrait faux et les e-mails
  repartiraient), événement `admin_account_deleted`, puis **`keep_names_of_deleted_account`** avant `delete()`.
  Celle-ci recopie le nom (et l'adresse) dans les champs figés `SecurityEvent.user_name`, `user_email`, `by_name` (auteur
  noté `by` dans le détail), `DataAccessLog.user_name`, `user_email`, `BulkCancellation.created_by_name`,
  `BlockedEmail.created_by_name` (liste `KEPT_NAMES` ; migration `0016_noms_des_comptes_supprimes`, champs
  `kept_name_field` avec `db_default=""`). `BookingEvent.actor_label` (nom du moment de l'action, suivi de
  « (compte supprimé) » à la suppression) et `PrivacyRequest.created_by_name` gardaient déjà le nom
  (`NAMES_KEPT_ELSEWHERE`) ; `AvailabilityException.created_by` n'est affiché nulle part (l'export complet donne
  une case vide, expliquée dans `LISEZMOI.txt` : `reports.fulldump.README_TEXT`). **Tout nouveau
  lien vers `StaffUser` en `SET_NULL`** va dans l'une des deux listes (`accounts/tests/test_suppression_compte.py`).
  Affichage : `core.models.deleted_account_label` (« Prénom Nom (compte supprimé) ») par les propriétés
  `SecurityEvent.account_label`, `DataAccessLog.agent_label`, `created_by_label` des
  annulations en masse, de la liste de blocage et des reçus ; `views_journal.author_label` pour « Par ». **Événement
  sans compte = famille ou système** seulement s'il n'a pas de nom recopié : utilisez `SecurityEvent.without_agent()`
  (extrait `administration/privacy.py`, effacement `notifications.services.erase_personal_data`), jamais
  `filter(user__isnull=True)` seul. Le filtre « Agent » du journal des consultations propose les comptes supprimés
  (`AccessLogFilterForm.deleted_agents`, valeur `supprime-<empreinte>` sans l'adresse, libellé
  `deleted_agent_choice` : « Prénom Nom, compte supprimé (adresse) »). `user_edit` et
  `user_reactivate` relisent la ligne sous verrou : une suppression concurrente donne une page 404 ou un message,
  jamais un compte recréé par `save()`. `teacher_delete` (compte jamais utilisé) recopie aussi les noms.
- **Jetons** (`accounts/tokens.py`) : `link_token_generator` pour les liens (invitation, réinitialisation, activation),
  et un second générateur à sel propre, `cancel_token_generator`, pour le lien « je ne suis pas à l'origine de cette
  demande » : retirer « annuler/ » de ce lien ne donne pas le lien de réinitialisation.
- **Secrets en attente chiffrés dans la session** (`core/session_serializer.py`, réglage `SESSION_SERIALIZER`) : la
  table `django_session` est signée mais pas chiffrée. Les clés de `ENCRYPTED_KEYS` y sont chiffrées avec
  `RESCO_TOTP_KEY`, chacune avec son contexte : `pre_mfa_secret` (activation d'un téléphone) et
  `phone_change_secret` (« Changer de téléphone »). Le code lit et écrit ces clés en clair ; une valeur illisible
  est oubliée (nouveau code QR). Toute nouvelle clé de session qui contient un secret TOTP (ou équivalent) s'ajoute
  à `ENCRYPTED_KEYS`, avec un test qui lit la ligne brute de `django_session`
  (`accounts/tests/test_session_secret_chiffre.py`).

### Connexion par l'annuaire (LDAP / Active Directory, facultative)

Références : [conception](cadrage/05-connexion-annuaire.md) (décisions D1 à D22, contrats entre fichiers en 20.1) et
[document d'exploitation](exploitation/annuaire-ldap.md), **seul document qui porte les valeurs** (délais, limites,
durées) avec le nom de la constante du code : si vous changez une valeur, mettez à jour son tableau. Tant que
`RESCO_LDAP_URI` est vide, la fonction n'existe pas : pages de connexion par l'annuaire en 404, aucun lien ni texte,
aucune clé dans `/sante`, `ldap3` jamais importée.

```text
 resco/settings.py ............ RESCO_LDAP_* : neuf env() bruts, aucune conversion ni validation
 core/ ........................ modèle (source, identifiant, compteurs, 4 contraintes), ldap_enabled, /sante
        (core lit seulement les réglages : il n'importe jamais accounts)
 accounts/directory.py ........ SEUL fichier qui connaît LDAP et ldap3 (import paresseux) ;
        ^                      reçoit des chaînes, renvoie un DirectoryResult ;
        |                      aucune base, aucun journal ; ne lève jamais
 accounts/authentication.py ... check_ldap_password : budget d'échecs du compte (bail, deux transactions courtes)
 accounts/forms.py, views.py .. page de connexion commune et « Activer votre accès », gardes des mots de passe
 accounts/services.py ......... seule porte d'entrée pour l'administration : lookup_directory_entry, switch_auth_source…
 accounts/management/commands/ldap_check.py ... diagnostic, couche d'affichage sur directory.diagnose()
 administration/ .............. création, « Relier à l'annuaire », « Repasser en local » (via accounts.services)
```

| Où | Quoi |
|---|---|
| `resco/settings.py` | Bloc « Annuaire LDAP (facultatif) » : les neuf réglages `RESCO_LDAP_*`, en chaînes brutes (valeur absente = chaîne vide). C'est `directory.py` qui convertit, borne et rapporte. |
| `core/models.py`, `core/migrations/0002_staffuser_auth_source.py` | `StaffUser.AuthSource` (`local`, `ldap`), `auth_source`, `external_id` (`objectGUID:<uuid>` ou `entryUUID:<uuid>`), `ldap_failures`, `ldap_locked_until` ; quatre contraintes (identifiant unique, identifiant présent si et seulement si source `ldap`, mot de passe local inutilisable hors source `local`, administrateur = compte local, cette dernière retirée en 1.1.0 par la `0035`) ; `is_local`, `is_invited`, `StaffUser.objects.invited()` ; `set_password` refusé hors source `local`. |
| `core/security.py`, `core/views.py`, `core/context_processors.py` | `LDAP_INCIDENT_EVENTS` ; clé `checks.ldap_incidents_15min` de `/sante` (sans changer `status`) ; variable de gabarit `ldap_enabled`. |
| `accounts/apps.py` | Contrôle Django `resco.W101` (avertissement, jamais une erreur : il bloquerait `migrate`) par problème de configuration. |
| `accounts/directory.py` | `is_enabled`, `config_problems`, `lock_policy` (seule définition du budget N et de la durée de suspension), `lookup`, `find_entry`, `authenticate`, `diagnose`, `reset_state` ; fabrique de connexion durcie ; résolution bornée du nom du contrôleur (`_resolve_within`) ; disjoncteur (`_trip`, `_breaker_result`) ; listes blanches de `detail`. |
| `accounts/authentication.py` | `check_ldap_password(user, password) -> LdapAttempt` (`outcome`, `result`, `retry_at`), `LDAP_LEASE_SECONDS` ; transaction 1 `_take_ldap_lease` (bail, ou suspension complète posée d'avance au N-ième mot de passe : `_LdapLease.suspends`), transaction 2 `_record_ldap_result` ; `register_failure`, `consume_code`, `start_pre_mfa`, `complete_login` **inchangés**. |
| `accounts/forms.py` | `LdapActivationForm` ; messages `LDAP_*_MESSAGE` (sur la page de connexion, seuls la panne et l'erreur de réglage ont leur message ; les autres refus reçoivent `LOGIN_FAILED_MESSAGE`). |
| `accounts/views.py`, `accounts/urls.py` | `login_view` → `_directory_first_step` pour un compte de l'annuaire (refus sans réseau, puis `_check_directory_password`, puis `start_pre_mfa` et la page du code commune) ; `ldap_login_view` et `ldap_recovery_login_view` ne font plus que renvoyer vers la page commune (anciennes adresses) ; `ldap_activation` (4.3) ; `_show_directory_errors` (page d'activation : le mot de passe refusé est rattaché au champ « password ») ; `_pre_mfa_user` (étape du code QR expirée pendant une activation par l'annuaire : retour vers la page de connexion avec `LDAP_ACTIVATION_EXPIRED_MESSAGE`) ; `_invalid_link` (conseil propre au lien d'activation) ; gardes de `password_change`, `password_reset_request`, `_choose_password` pour les comptes non locaux, et `_save_local_password` (compte relié à l'annuaire pendant l'enregistrement d'un mot de passe local : page « lien non valable » ou message, jamais d'erreur 500). |
| `accounts/services.py` | `directory_enabled`, `lookup_directory_entry`, `switch_auth_source`, `short_external_id` ; `send_invitation`, `reset_mfa`, `unlock`, `end_sessions` adaptés ; `_give_back_one_ldap_try` (règle du déblocage : un seul essai rendu, bail en cours jamais levé), partagée par `unlock` et la re-liaison à la même entrée ; `send_password_reset` lève `ValueError` pour un compte non local. |
| `accounts/management/commands/ldap_check.py`, `resetmfa.py` | Diagnostic (`--email`, `--mot-de-passe`, `--comptes`, `--silencieux`) ; `resetmfa` envoie l'e-mail d'activation d'un compte de l'annuaire. |
| `accounts/templates/` | `accounts/ldap_activation.html` (les pages `ldap_login.html` et `ldap_recovery.html` ont été retirées en 0.7.0-rc10) ; e-mail `emails/staff_ldap_welcome.*` (lien d'activation seulement si la double authentification n'est pas activée). |
| `administration/forms_admin.py`, `views_accounts.py`, `views_journal.py`, `views_mail.py`, `templates/administration/` | `AccountForm` (champs hors modèle `auth_mode`, `directory_address`, à la création seulement), `DirectoryLinkForm`, `find_directory_entry` (`forms_admin.py`) ; vues `user_ldap_link`, `user_ldap_unlink` et `account_actions` (`views_accounts.py`) ; libellés du journal `EVENT_LABELS`, `DETAIL_LABELS`, `FIELD_LABELS` (`views_journal.py`) et `MAIL_KIND_LABELS` (`views_mail.py`). |
| `reports/fulldump.py` | Export complet : `auth_source` seulement ; `external_id` et `ldap_*` ne sont jamais exportés. |
| `deploy/` | Bloc commenté de `deploy/env/resco.env.example` ; `RES_OPTIONS` dans `systemd/resco.service` (raccourcit la résolution DNS abandonnée ; la borne est tenue par `directory._resolve_within`) ; `--skip-checks` dans `systemd/resco-scheduler.service` et `resco-purge.service` (pas d'avertissement `resco.W101` chaque minute) ; minuteur facultatif `systemd/resco-ldap-check.service` et `.timer`, installés mais non activés ; masquage du lien d'activation dans `nginx/resco-http.inc`. |
| `core/logging.py` | Filtre qui masque les jetons des adresses à jeton dans le journal de l'application, lien d'activation de l'annuaire compris. Sa liste et la table `$resco_uri_masque` de `deploy/nginx/resco-http.inc` vont ensemble : `core/tests/test_masquage_jetons.py` parcourt toutes les routes à jeton et vérifie les deux. |
| `scripts/banc-ldap/` | Banc OpenLDAP réel (`start.sh`, `stop.sh`, `selftest.sh`, comptes dans `users.md`) ; tâche CI `banc-ldap` de `.github/workflows/ci.yml`. |

**Règles propres à cette fonction** (chacune est vérifiée par un test) :

- **Confinement** : seul `accounts/directory.py` importe `ldap3` et `pyasn1`, et seulement dans ses fonctions (import
  paresseux) ; seul le module `accounts` appelle `accounts.directory` ; l'administration passe par
  `accounts.services`. Vérifié par analyse `ast` (`core/tests/test_ldap_confinement.py`) et, pour l'import, en
  sous-processus (`core/tests/test_ldap_disabled.py`).
- **Règle d'or** : `directory.authenticate` n'est jamais appelée sans un code TOTP valable (page de connexion) ou un
  lien d'activation valable (première connexion). Avant ce point : message **unique**, empreinte de mot de passe
  factice, aucun réseau (`GoldenRuleTests` de `accounts/tests/test_login_ldap.py`). Après : messages précis, sans
  jamais un sous-code d'Active Directory, un texte de la bibliothèque ni un DN.
- **Deux budgets distincts** : les codes faux suivent la politique locale existante (`register_failure`, toutes
  sources) ; les mots de passe d'annuaire, le budget `ldap_failures` / `ldap_locked_until` tenu par
  `check_ldap_password`, en deux transactions courtes autour du réseau (jamais un verrou de ligne pendant l'échange).
  Au N-ième mot de passe, la suspension complète est posée **dès la transaction 1**, à la place du bail : un processus
  tué, une erreur de base ou un échange plus long que le bail ne peuvent pas la faire perdre (jamais plus de N mots de
  passe envoyés entre deux suspensions).
- `complete_login` reste le **seul** appelant de `django.contrib.auth.login` ; `login_view` (page locale) n'a pas été
  modifiée.
- La source d'un compte n'est **jamais** dans `AccountForm.Meta.fields` ni dans un `update_fields` ordinaire : seul
  `accounts.services.switch_auth_source` l'écrit (compte verrouillé, mot de passe rendu inutilisable dans le **même**
  `save()`, sans quoi la contrainte de base refuse l'écriture).
- **Écart connu à D2** : les deux pages d'administration `user_ldap_link` et `user_ldap_unlink` existent même fonction
  désactivée (les tests existants de `CONFIRM_ROUTES` les ouvrent et attendent 200 ; « Repasser en local » doit rester
  possible). Fonction désactivée, la page de liaison n'affiche qu'une explication et refuse tout envoi.

**Règle de nommage** (une seule, pour éviter deux vocabulaires) :

| Ce qui est visible de l'exploitant s'appelle `ldap` | Le concept, dans le code, s'appelle `directory` |
|---|---|
| réglages `RESCO_LDAP_*`, valeur de source `ldap`, colonnes `ldap_failures` et `ldap_locked_until`, événements `ldap_*`, motifs `ldap_*` du journal, commande `ldap_check`, routes `ldap_login`, `ldap_activation`, `user_ldap_link`, `user_ldap_unlink`, gabarits `ldap_*.html`, variable de gabarit `ldap_enabled`, constantes `LDAP_*` | module `accounts/directory.py`, `DirectoryResult`, `directory_enabled()`, `lookup_directory_entry()`, `DirectoryLinkForm`, `find_directory_entry()`, champ `directory_address` |

Le contraire de « local » se dit « n'est pas local » (`not user.is_local`) : il n'existe volontairement pas de
propriété `is_directory`, qui mentirait le jour où une autre source (OIDC) existera (§6). Dans l'interface :
« annuaire de la collectivité », « mot de passe de votre session », « compte local », « Activation en attente ».

### Professeurs, Comptes et E-mails de l'administration (version 0.7.0-rc2)

- **Listes à une action principale** (`admin_teachers.html`, `admin_users.html`, `admin_mail.html`) : une ligne
  `.item-row`, une action principale, puis « Autres actions » (`<details class="more-actions">`, sans script). Les
  actions du menu restent des formulaires POST avec jeton CSRF (champ `next` vers la liste) ou des liens vers leur page
  de confirmation ; chaque vue revérifie tout (`account_actions`, `teacher_toggle`, `mail_retry`…).
- **Un réglage, un endroit** : la fiche d'un professeur (`TeacherForm`) n'a plus ni l'ordre ni la durée ni la case de
  l'état (`active`). L'ordre se change sur `administration:teacher_order` (gabarit commun `admin_list_order.html`, aussi
  utilisé par les instruments), la durée dans les Disponibilités (`#duree`), la présence par `teacher_toggle`
  (« Retirer de la réservation » / « Remettre dans la réservation », champ `active` = état voulu). À la création,
  `TeacherCreateForm` garde la durée et la case (« Réservation ouverte aux familles »), et place le professeur en
  dernier. L'état s'affiche sans accord : « Réservation ouverte » / « Hors réservation » (libellé du champ :
  « réservation ouverte », migration `core.0028`).
- **Libellés du modèle = noms retenus** (migration `core/0027_noms_retenus`, libellés seulement) : états d'un e-mail
  (« En attente », « Envoyé », « En échec », « Annulé »), droit sur les coordonnées (« Aucune coordonnée »,
  « Coordonnées de ses rendez-vous », « Toutes les coordonnées »), types d'accès (« E-mails », « Adresses bloquées »),
  « Créneaux ponctuels ou prioritaires ». `forms_admin.CONTACTS_SCOPE_LABELS`, `views_mail.MAIL_STATE_LABELS` et
  `views_rgpd.ACCESS_KIND_LABELS` les reprennent tels quels : `get_…_display` affiche donc aussi le nom retenu (extrait
  pour une demande d'accès, par exemple).
- **« Tous les agendas » / « Ces agendas seulement »** : le champ `all_teachers` reste un booléen, affiché en boutons
  radio par `forms_admin.AllAgendasWidget` (« on » = tous, vide ou absent = ceux cochés, comme l'ancienne case).
- **E-mails** : la page s'ouvre sur « À traiter » (`views_mail.todo_filter` : en échec, ou en attente depuis plus de
  `LATE_MINUTES`) ; `?state=tous` montre tout. `todo.py` reprend `failed_mails` / `late_mails` de `views_mail`.

### Les noms d'adresses à ne pas renommer

Les gabarits communs et les autres modules s'appuient sur : `public:home`, `personal:open`, `accounts:login`,
`accounts:logout` (POST), `accounts:password_change`, `staff:home`, `staff:agenda`, `staff:bookings`,
`administration:home`, `administration:availability`, `reports:home`, `privacy`, `accessibility`, `health`,
`antirobot_challenge`. Depuis la version 0.5.0, l'agenda et les pages Disponibilités se renvoient l'un à l'autre par
`staff:agenda_actions`, `staff:personal_slot_add` / `_detail` / `_edit` / `_delete`, `staff:agenda_display` (aussi
dans le menu « Mon compte », `resco/_account_links.html`), `staff:agenda_display_css` (feuille chargée par l'agenda),
`administration:availability_open_add` / `_open_add_choose` / `_open_edit` / `_open_delete`,
`administration:availability_closure_add` / `_closure_delete` / `_closure_reopen`. Depuis la version 0.6.0 :
`calendar_feed` (ancienne adresse d'abonnement, déjà copiée dans des agendas Outlook : le chemin
`/calendrier/<jeton>.ics` reste déclaré et répond « introuvable » depuis le retrait du lien avec Outlook) ; côté
familles, `personal:choose`
(« Choisir un autre créneau » après un remplacement, depuis la page du lien personnel). Les espaces de noms `public` et `embed` pointent vers les **mêmes** `urls` (`public/urls.py`) :
écrivez des vues et gabarits qui fonctionnent dans les deux, avec `{% url %}` (jamais de chemin en dur).

Connexion par l'annuaire : `accounts:ldap_login` (page de connexion, e-mail `staff_ldap_welcome`, lien d'aide de
`login.html`) et `accounts:ldap_activation` (lien construit par `accounts.services._link`) ; leurs chemins commencent
par `/gestion/connexion`, ce qui les rend publics (`core.middleware.STAFF_PUBLIC_PREFIXES`) et soumis à la limite nginx
sans autre réglage. `administration:user_ldap_link` et `administration:user_ldap_unlink` figurent dans
`CONFIRM_ROUTES` de `administration/tests/admin_helpers.py`. Les noms d'événements de
`core.security.LDAP_INCIDENT_EVENTS` sont lus par `/sante` et la supervision.

### Où est chaque exigence

| Exigence | Où |
|---|---|
| EF-01 à EF-09 | `public/`, `personal/`, `core/antirobot.py`, `core/services/` |
| EF-10, EF-11 | `accounts/` (connexion par l'annuaire : `accounts/directory.py` et §2), `core/permissions.py` |
| EF-12, EF-13 | `staff/`, `core/services/booking.py` |
| EF-14, EF-15 | `administration/views_availability.py`, `core/services/availability.py` |
| EF-16, EF-17 | `notifications/`, `core/services/mail.py` |
| EF-18, EF-21 | `administration/` |
| EF-19, EF-22 | `reports/` |
| EF-20 | `notifications/services.py` (`purge_old_data`) |
| EF-25 | `administration/views_rgpd.py`, `administration/families.py` (liste des inscrits, fiche d'un inscrit, demandes en attente), `administration/privacy.py`, `accounts/recent_proof.py`, `notifications/services.py` (`erase_personal_data` ; `_anonymize_booking` supprime aussi les demandes), `core/services/family_requests.py` et modèle `FamilyRequest` (demandes envoyées depuis le lien personnel : dédoublonnage par famille, e-mail `staff_family_request` sans nom, date limite à un mois, traitement), `personal/views_privacy.py` et `PrivacyRequestForm` (page « Mes données personnelles » du lien personnel), `core/templates/resco/_privacy_rights.html` (« Pour exercer vos droits », toujours ajouté à la page Confidentialité), filtre `email_links` |
| EF-26 | `core/access_log.py`, modèle `DataAccessLog`, `administration/views_rgpd.py` (page du journal) |
| EF-27 | `core/services/confirmation.py` (tout le cycle), `public/views_confirmation.py`, `personal/views_confirmation.py`, étape 0 de `run_scheduled`, `reports/confirmations.py` |
| EF-28 | `core/services/priority.py`, `core/services/booking.py` (remplacement, `confirm_claim`, `rebook_elsewhere`), `personal/views_priority.py`, `staff/prioritaires.py`, `administration/views_availability.py` (`open_add`, `open_edit`) |
| EF-29 | `core/services/personal.py`, `core/services/availability.py` (`include_personal`), `core/services/booking.py` (`PersonalSlotConflict`), `staff/personnels.py`, `staff/actions.py` (case `malgre_personnel`) |
| ENF-04 | `core/middleware.py`, `core/security.py`, `resco/settings.py`, `deploy/` |
| ENF-05 | `core/models.py` (contrainte `booking_no_overlap`) |
| ENF-07 | gabarits, `core/static/resco/css/app.css`, déclaration d'accessibilité |
| ENF-08 | `deploy/`, `scripts/` |

## 3. Lancer l'application et les tests

Prérequis : Python 3.13, PostgreSQL 16 ou 17 avec un rôle pouvant créer des bases (les tests créent la base
`test_<nom>` et l'extension `btree_gist`).

```bash
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.txt
.venv/bin/pip install --require-hashes -r requirements-dev.txt

# Variables de développement (PostgreSQL local ; adaptez)
export RESCO_DB_HOST=localhost RESCO_DB_PORT=5432 RESCO_DB_USER=postgres RESCO_DB_NAME=resco
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createadmin --email vous@exemple.fr --nom "Votre Nom"
.venv/bin/python manage.py runserver

# Tests (tous, ou un module)
RESCO_ENV=test RESCO_DB_NAME=resco_test .venv/bin/python manage.py test --parallel 1
RESCO_ENV=test RESCO_DB_NAME=resco_test .venv/bin/python manage.py test staff --parallel 1

# Qualité
.venv/bin/ruff check .                         # analyse statique (règles dans pyproject.toml)
.venv/bin/python manage.py makemigrations --check --dry-run   # échoue si une migration manque
scripts/check_deploy.sh                        # configuration de production
.venv/bin/shellcheck -x deploy/*.sh scripts/*.sh scripts/lib/*.sh scripts/banc-ldap/*.sh scripts/zap/*.sh scripts/tests/*.sh
.venv/bin/pip-audit -r requirements.txt --require-hashes --disable-pip    # aussi lancé par scripts/build_release.sh

# Scripts d'exploitation (en root ; rien n'est installé sur la machine, tout se passe dans un dossier temporaire ;
# l'intégration continue les lance tous, PostgreSQL compris)
sudo scripts/tests/test_assistant.sh            # assistant : réponses, pare-feu, nom du site, annuaire, administrateur, vérifications
sudo scripts/tests/test_nginx_mise_a_jour.sh    # fichiers nginx livrés remplacés, adaptations gardées
sudo scripts/tests/test_copie_hors_serveur.sh   # copie chiffrée des clés et des sauvegardes
sudo scripts/tests/test_mise_a_jour.sh          # resco-mise-a-jour : Debian (faux apt-get), kit, empreinte, signature
sudo scripts/tests/test_mise_a_jour_automatique.sh  # mise à jour sans question : empreinte écrite dans le script
scripts/tests/test_base_distante.sh             # base sur un autre serveur : complément systemd
scripts/tests/test_journal_systeme.sh           # durée maximale du journal système
scripts/tests/test_infos_relais.sh              # informations pour le relais (Nginx Proxy Manager), resco-infos-relais
sudo scripts/tests/test_signature.sh           # vérification de l'archive et de sa signature
sudo scripts/tests/test_cles_env.sh            # clés de /etc/resco/resco.env
sudo scripts/tests/test_retour_et_mise_a_jour.sh   # retour arrière puis nouvelle mise à jour
# avec un PostgreSQL de test (super-utilisateur sans mot de passe) :
sudo PGTEST_HOST=localhost PGTEST_PORT=5433 PGTEST_SUPERUSER=postgres scripts/tests/test_restore.sh
sudo PGTEST_HOST=localhost PGTEST_PORT=5433 PGTEST_SUPERUSER=postgres scripts/tests/test_sauvegarde_retention.sh
.venv/bin/coverage run manage.py test --parallel 1 && .venv/bin/coverage report
```

- **`--parallel 1`** : les tests de concurrence (deux réservations simultanées, verrous) utilisent de vraies
  transactions et la contrainte PostgreSQL ; ne les parallélisez pas.
- `RESCO_ENV=test` utilise un hachage de mot de passe rapide et un courrier en mémoire (`locmem`) : aucun e-mail
  ne part. En `dev`, les e-mails sont écrits dans `var/mail/`.
- Les tests citent les identifiants d'exigences (`EF-xx`, `ENF-xx`) dans leurs noms ou docstrings : cherchez-les
  avec `grep -rn "EF-13" */tests`.
- **Scénarios navigateur sans serveur** : `e2e/session.cjs` (avertissement avant la déconnexion), `e2e/antirobot.cjs`
  (calcul anti-robot), `e2e/saisie.cjs` (saisie des familles gardée d'une page à l'autre) et `e2e/integre.cjs`
  (version intégrable). Playwright sert des pages d'essai et simule les réponses (et l'horloge) : aucun serveur
  Django. Les tests `core/tests/test_session_js.py`, `core/tests/test_antirobot_js.py`,
  `public/tests/test_saisie_js.py` et `public/tests/test_integre_js.py` les lancent quand Node, Playwright et
  Chromium sont installés ; sinon ils sont ignorés. À la main : `node e2e/session.cjs` (code 0 si tout va bien).
- Pour reproduire l'intégration continue dans l'environnement exact de production :
  `docker run --rm -it -v "$PWD":/src -w /src debian:trixie bash`, puis les commandes de `.github/workflows/ci.yml`.

### Tests de la connexion par l'annuaire et banc OpenLDAP

La suite complète contient les tests de la connexion par l'annuaire **sans réseau** (simulations). Seuls les tests
« banc » demandent un vrai serveur OpenLDAP, lancé à la demande sur `127.0.0.1` (ports 3389 et 3636) par les scripts de
`scripts/banc-ldap/` ([mode d'emploi](../scripts/banc-ldap/README.md), comptes et mots de passe publics dans
`users.md`) :

```bash
scripts/banc-ldap/start.sh            # --reset après une mise à jour des scripts du banc
scripts/banc-ldap/selftest.sh         # le banc vérifie son propre comportement
RESCO_BANC_REQUIS=1 RESCO_ENV=test RESCO_DB_NAME=resco_test .venv/bin/python manage.py test \
    accounts.tests.test_directory_banc accounts.tests.test_login_ldap accounts.tests.test_ldap_activation \
    accounts.tests.test_directory_corrections --parallel 1
scripts/banc-ldap/stop.sh
```

- Banc absent : les tests « banc » sont **ignorés** (poste sans `slapd`), sauf avec `RESCO_BANC_REQUIS=1`, qui fait de
  l'absence un **échec** (un banc ignoré en silence ne prouve rien). La tâche CI `banc-ldap` l'utilise pour
  `accounts.tests.test_directory_banc`, pour les classes de bout en bout `BancEndToEndTests` (`test_login_ldap`) et
  `BancActivationTests` (`test_ldap_activation`), et pour `ZeroEntryBancTests` (`test_directory_corrections` :
  recherche d'essai qui ne retient aucune entrée, sur le vrai serveur) ; dans la tâche principale, faute de banc,
  elles sont ignorées. Une nouvelle classe « banc » s'ajoute à la liste de cette tâche, sinon elle ne tourne nulle
  part en intégration continue.
- Le banc est **partagé** : un test le rend dans son état initial (entrées temporaires effacées, compte verrouillé
  déverrouillé, jamais un agent laissé en échec). Ce qui dérangerait les autres (serveur suspendu, certificat sans
  SAN) se fait sur un second banc privé (`PrivateBancTestCase`).
- Classes de base, dans `accounts/tests/ldap_helpers.py` : `LdapTestCase`, `LdapSimpleTestCase` (et `LdapTestMixin`)
  appellent `directory.reset_state()` avant et après chaque test (le module garde en mémoire le disjoncteur et le fil de
  résolution DNS en cours) et posent des réglages LDAP valides (`ldap_settings()`) ; `FakeDirectoryTestCase` branche en
  plus un **faux annuaire écrit à la main** (`FakeDirectory` : espions sur `ldap3.Tls`, `Server`, `Connection`, codes de
  résultat et sous-codes d'Active Directory paramétrables, `objectGUID` binaire, latence simulée). Agent prêt à
  l'emploi : `make_ldap_agent()`. Fuites : `SENTINEL_PASSWORD`, `capture_all_logs()`. **Jamais `MOCK_SYNC`** de `ldap3`
  (il compare les mots de passe sans tenir compte de la casse ; un test l'interdit).
- « Fonction désactivée, bibliothèque jamais chargée » se teste **en sous-processus** (`python -I`) : dans la suite
  complète, la découverte des tests importe déjà `ldap3`.
- **Régression locale** : `core/tests/test_ldap_local_regression.py` rejoue des classes de tests existantes de la
  connexion locale avec la fonction activée et `accounts.directory` piégée (toute utilisation échoue). Une nouvelle
  classe de tests de la connexion locale y a sa place.
- **Résolution DNS bornée** : `accounts/tests/test_directory_dns.py` (`MuteDnsTests`) la prouve avec un vrai serveur DNS
  muet (trois sockets UDP locaux sur le port 53) et un sous-processus lancé sous `unshare --mount`, qui voit son propre
  `/etc/resolv.conf`. Il exige d'être **root** sous Linux, avec `unshare` : sinon il est **ignoré**. La même règle est
  vérifiée partout, sans réseau, par `BoundedResolutionTests` (`accounts/tests/test_directory_corrections.py`).
- Les corrections de la revue du code ont leurs propres fichiers de tests :
  `accounts/tests/test_directory_corrections.py` (résolution bornée, recherche d'essai sans entrée, erreurs groupées
  d'un nom à deux adresses, cause gardée par le disjoncteur ; sa classe `ZeroEntryBancTests` utilise le banc),
  `test_ldap_budget_corrections.py` (suspension posée d'avance, déblocage et re-liaison pendant un échange),
  `test_ldap_pages_corrections.py`, `test_password_race.py`, `administration/tests/test_admin_journal_source.py`,
  `core/tests/test_masquage_jetons.py` et `core/tests/test_taches_planifiees_controles.py`.
- Aucun test existant n'a été réécrit pour cette fonction, à deux exceptions près, toutes deux d'une ligne : une ligne
  ajoutée à `CONFIRM_ROUTES` de `administration/tests/admin_helpers.py`, et la clé `auth_source` ajoutée à l'ensemble
  exact des clés attendues d'un compte dans `JsonTests.test_comptes_sans_mot_de_passe_ni_secret`
  (`reports/tests/test_export_all.py`), comme le prévoit la tâche T10 de la conception (l'export complet contient
  désormais le mode de connexion) ; les autres tests de l'export propres à l'annuaire sont ajoutés dans la classe
  `AnnuaireTests` du même fichier (avec les imports qui leur servent). La conception (O2, introduction du §15, critère
  20.5) ne cite que la première : écart noté en annexe E de la conception.

### Style des tests

Voir `core/tests/factories.py` (fabriques de professeurs, agents, rendez-vous) et `core/tests/test_booking_service.py`.
Un module = un dossier `tests/` avec cas nominaux, erreurs, **droits** (chaque rôle) et **sécurité** (CSRF, accès
croisés entre professeurs, injection, limitation de débit). Un correctif de bug commence par un test qui échoue.

## 4. Conventions

Ces règles s'appliquent à tout nouveau code (la relecture les vérifie).

**Code**
- Vues basées sur des **fonctions** ou des classes Django standard, **formulaires Django** (`forms.Form`,
  `ModelForm`) pour valider ; pas de métaprogrammation ; code lisible par un débutant en Django.
- Commentaires et docstrings **en français, qui expliquent le POURQUOI**. Lignes de 120 caractères au plus.
- **Dates et heures : toujours via `core.timeutils`** (heure de Paris), jamais de `datetime` naïf. Les statuts
  affichés viennent de `Booking.status_key` / `display_status`.
- **Réglages de la page « Paramètres »** (`SiteSettings`) : tout nouveau réglage va aussi dans
  `reports/fulldump.SETTINGS_FIELDS` (export complet ; `core/tests/test_integration_efg.py` le vérifie). Derniers
  ajoutés : `notification_domains`, `dpo_contact`, `accessibility_*` (déclaration d'accessibilité),
  `blocklist_retention_months`, `personal_link_days`. Les `outlook_*` (lien avec Outlook, retiré) y restent avec une valeur neutre
  (`fulldump.RETIRED_SETTINGS`), sans être dans aucun sujet des Réglages.

**Migrations qui changent des droits** (audit RGP-09)
- Toute migration qui change les droits d'un compte (profil d'un compte, droits d'un profil, rôle, coordonnées,
  agendas, textes du site) utilise `core.journal_droits.RightsJournal` : `snapshot()` avant les changements,
  `record()` après, à l'aller comme au retour. Une ligne « Droits d'un compte modifiés par une mise à jour »
  (`rights_migration`) est inscrite au journal de sécurité pour chaque compte touché, avec l'avant et l'après.
  Exemple d'emploi dans la docstring du module ; test : `core/tests/test_journal_droits.py`. La migration
  `core.0037_profils_administration` (version 1.4.0) l'a précédé : ses effets ne sont pas au journal, la revue des
  gestionnaires revient à l'administrateur et au DPO.

**Sécurité** (données de mineurs, service exposé sur Internet)
- **CSRF** sur tout `POST` ; **aucune modification de données en `GET`**.
- Tout accès est contrôlé **côté serveur** par `core.permissions` — jamais par JavaScript ni par un simple masquage
  dans le gabarit. Ne mettez pas les coordonnées dans le contexte du gabarit quand l'agent n'y a pas droit.
- Requêtes **toujours restreintes au périmètre** de l'agent (`visible_teacher_ids`, `managed_teacher_ids`).
- Échappement automatique de Django ; **jamais `|safe` sur une donnée saisie**.
- Redirections `next` validées avec `url_has_allowed_host_and_scheme`.
- Pas d'information sensible dans les messages d'erreur ; événements importants via `core.security.log_event` ;
  limitation de débit via `core.security.allow`.
- **CSP stricte** : aucun `<script>` ni `<style>` en ligne, aucun `onclick`. Scripts dans
  `<module>/static/<module>/*.js` (`<script src defer>` dans `{% block scripts %}`), styles propres au module dans un
  fichier statique (`{% block extra_head %}`). Les attributs `style="…"` ne sont tolérés que pour une valeur calculée
  (couleur d'un professeur, position dans l'agenda).

**Interface**
- 100 % français (accents, espace insécable avant `: ; ? !`, guillemets « »), vouvoiement, ton clair et rassurant,
  sans jargon technique.
- Accessibilité RGAA / WCAG 2.2 AA : un `<label>` par champ, erreurs liées au champ (`aria-describedby`) et résumé
  d'erreurs en tête de formulaire, un seul `<h1>`, `aria-current`, `<caption>` et `<th scope>` pour les tableaux,
  cibles tactiles de 44 px, lisible à 320 px, rien transmis par la seule couleur. Réutilisez les classes de
  `core/static/resco/css/app.css` et les variables CSS (contrastes validés).
- **Tailles de texte en `rem`** (base `html{font-size:100%}`, texte courant `body{font-size:.9375rem}`), **jamais
  sous 12 px** (`.75rem`) pour un texte utile, sauf le nom de la ville du logo (`.brand-town`) et les initiales
  décoratives (`.avatar`) ; jamais en `px`. Vérifié par `core/tests/test_feuilles_de_style.py`, avec le contraste
  de la bordure des champs (`var(--faint)`, 3:1 au moins).
- **Messages** (`#notifications`) : au début de `<main>` ; le script commun leur donne le focus au chargement, sauf
  si la page le met déjà ailleurs (`[data-focus-on-load]`, `[autofocus]`) et dans la version intégrée.
- **Agenda, vue Semaine** (`staff/static/staff/staff.css`) : la première ligne d'un rendez-vous (`.event-head`)
  donne l'heure de début, l'heure de fin si elle tient (`.event-end`, CSS seul : elle s'affiche entière ou pas du
  tout) et le statut, prioritaire sur l'heure de fin ; « En attente de confirmation » s'écrit « En attente » dans
  la case (libellé complet dans l'info-bulle, le nom lu et la vue Liste).

## 5. Comment ajouter un champ (exemple : un champ « niveau » sur le rendez-vous)

1. **Modèle** (`core/models.py`) : ajoutez le champ avec une valeur par défaut ou `blank=True` — un ajout facultatif
   ne casse ni les données existantes ni l'ancienne version du code. Puis
   `python manage.py makemigrations core -n ajout_niveau`. Vérifiez qu'elle est **réversible** :
   `python manage.py sqlmigrate --backwards core 0003_ajout_niveau`
   ([mise-a-jour.md, §6](exploitation/mise-a-jour.md)). Si son annulation peut être refusée par les données (une
   contrainte rétablie, une conversion qui peut échouer), c'est l'essai à blanc `essai_retour_arriere` qui le voit avant
   l'arrêt du site (`scripts/lib/common.sh`, `check_reversible`) : signalez-le dans le `CHANGELOG.md`. Pour une suppression ou un renommage, faites-le en deux
   versions (ajouter puis supprimer).
2. **Service** (`core/services/booking.py`) : si agents ou familles peuvent le modifier, ajoutez-le à
   `EDITABLE_FIELDS` (c'est ce qui est historisé dans `BookingEvent`) ; si c'est une **coordonnée**, ajoutez-le aussi
   à `CONTACT_FIELDS` — la modification passe alors par l'habilitation « coordonnées ».
3. **Formulaires** : `public/forms.py` (famille), `staff/forms.py` (agents). Validez la longueur et le format.
4. **Gabarits** : `public/templates/public/booking_form.html` et `success.html`, `personal/templates/personal/_summary.html`,
   `staff/templates/staff/_booking_detail.html`, `booking_edit.html`, `booking_create.html`, `bookings.html`.
   Rappel : un champ de coordonnée ne doit **pas** arriver dans le gabarit d'un agent qui n'y a pas droit.
5. **Libellés d'historique** : `staff/display.py` et `administration/views_journal.py` (`FIELD_LABELS`).
6. **E-mails** : gabarits de `notifications/templates/` si le champ doit y figurer.
7. **Rapports** : `reports/dimensions.py`, `queries.py`, `forms.py` pour un regroupement, et `reports/fulldump.py`
   pour l'**export complet** (EF-22). Les rapports ne contiennent jamais de coordonnées (EF-19). Une **nouvelle
   table** se range soit dans l'export (`SECTIONS`, `LABELS`, `CSV_FILES`), soit dans `NOT_EXPORTED` avec sa raison
   et dans le tableau « Table jamais exportée » de `reports/EXPORT.md` : `reports/tests/test_export_complet.py`
   échoue sinon (constat EXP-07 de l'audit du 21/12/2026).
8. **RGPD** : si le champ est une donnée personnelle, il doit être **vidé par l'anonymisation**
   (`notifications/services.py`, `_anonymize_booking`), figurer dans le
   [registre des traitements](securite/registre-rgpd.md) et dans le texte de confidentialité (paramètre
   « mentions d'information »).
9. **Tests** : `core/tests/factories.py`, un test de formulaire, un test de service (cas nominal et rejet), un test de
   **droits**, un test d'anonymisation ; adaptez les tests de l'export complet.
10. **Documentation** : `CHANGELOG.md` (rubrique « Mise à jour » : migration réversible ?), guides utilisateur si
    l'interface change.
11. `makemigrations --check --dry-run`, `ruff check .`, la suite de tests ; l'intégration continue refait les trois.

## 6. Ajouter un autre mode de connexion

**La connexion OIDC (Microsoft Entra ID) existe désormais** (conception
[`06-connexion-oidc.md`](cadrage/06-connexion-oidc.md), exploitation
[`connexion-oidc.md`](exploitation/connexion-oidc.md)) ; elle a suivi la liste ci-dessous, qui reste le guide pour un
mode de plus (par exemple ProConnect, déjà possible en grande partie avec la branche « autre fournisseur » de
`accounts/oidc.py`, non recettée). Carte du code OIDC :

| Fichier | Rôle |
|---|---|
| `accounts/oidc.py` | SEUL fichier qui parle au fournisseur, en bibliothèque standard : configuration (`config_problems`, `trust_mfa_problem`, `secret_warning`), découverte et clés en cache, `new_flow`, `authorization_url`, `redeem` (échange du code, vérification **RS256** maison `rsa_pkcs1_sha256_verify`, revendications), `external_id_from_input`, `diagnose`. Échanges HTTPS bornés (`_exchange_within` : fil attendu au plus le budget, connexion coupée à l'échéance), proxy `CONNECT` (`_open_tunnel`), disjoncteur. Ne lève jamais ; `detail` en liste blanche |
| `accounts/views_oidc.py` | `oidc_login` (page et départ POST), `oidc_callback` (retour), `oidc_activation` ; tentatives dans `session["oidc_flows"]` (3 au plus, usage unique) ; CSP `form-action` élargie sur les pages du bouton (`_allow_provider_form_action`) ; puis `start_pre_mfa` → `mfa_verify` (inchangée), ou `complete_login` si dispense |
| `accounts/services.py` | `oidc_enabled`, `oidc_external_id`, `activation_possible` ; `switch_auth_source` accepte `oidc` (nouvel identifiant ⇒ double authentification réinitialisée) ; `send_invitation` (e-mail `staff_oidc_welcome`), `reset_mfa`, `unlock` (règle de l'annuaire réservée aux comptes `ldap`) |
| `administration/views_oidc.py`, `forms_admin.py` | « Relier au compte Microsoft » (`OidcLinkForm`), « Repasser en local » ; mode `oidc` dans `AccountForm` |
| `core/migrations/0005_staffuser_oidc.py` | source `oidc`, contrainte `staffuser_external_id_matches_source` étendue |
| `accounts/tests/oidc_provider.py`, `oidc_helpers.py` | **faux fournisseur HTTPS** (vrai serveur local, autorité et clés de test dans `oidc_data/`, valables 100 ans, sans valeur hors des tests), classe de base `OidcTestCase` |
| `e2e/oidc.cjs`, `e2e/faux_fournisseur_oidc.py` | test navigateur (Chromium) contre le faux fournisseur |

Rappel de l'origine (conception de l'annuaire, section 18) : avec OIDC l'application ne voit plus le mot de passe de
domaine et n'ouvre plus de flux vers l'annuaire interne. SAML est déconseillé : il demande une bibliothèque de signature XML compilée (`xmlsec`), alors
que la règle du projet est « rien n'est compilé ».

**Ce qui sert tel quel** : la source du compte (`auth_source`, extensible) et l'identifiant externe générique
(`external_id`, 128 caractères, unique par source) ; « au moins un administrateur local » ; les gardes fondées sur
`is_local` ; la double authentification obligatoire et ses fonctions (`start_pre_mfa`, `mfa_verify`,
`complete_login`) ; `end_sessions` ; l'export complet, qui ne sort que `auth_source`.

**Ce n'est pas « appeler `start_pre_mfa()` »**. Liste de contrôle, dans l'ordre :

1. **Décider par écrit** (RSSI, DPO, porteur) : flux, données reçues, registre RGPD. La double authentification de
   l'application reste obligatoire ; une dispense fondée sur la revendication `amr` du fournisseur serait une décision
   écrite, fournisseur par fournisseur (conception, D4 et 18.2).
2. **Modèle** (`core/models.py`, nouvelle migration additive et réversible, avec `db_default` comme la 0002) :
   - ajoutez la valeur à `StaffUser.AuthSource` (par exemple `OIDC = "oidc", "Fournisseur d'identité de la
     collectivité"`) ;
   - **étendez la contrainte `staffuser_external_id_matches_source`** : elle n'énumère que `local` et `ldap`, et la
     base refuse tout compte d'une autre source tant qu'elle n'est pas modifiée ;
   - `staffuser_ldap_no_password`, `last_local_admin` et `set_password` traitent déjà toute source différente
     de `local` ; l'unicité `(auth_source, external_id)` aussi ;
   - définissez « en attente » pour la nouvelle source **à deux endroits identiques** : `is_invited` (Python) et
     `StaffUserManager.invited()` (requête). Un test compare les deux.
3. **Un module confiné**, sur le modèle de `accounts/directory.py` : seul fichier qui importe la bibliothèque, import
   paresseux, aucun accès base ni journal, statuts de résultat en liste fermée, ne lève jamais, tout cas imprévu =
   refus, `detail` en liste blanche. Ajoutez la bibliothèque aux règles de `core/tests/test_ldap_confinement.py`
   (`LDAP_LIBRARIES`) et au test en sous-processus de `core/tests/test_ldap_disabled.py`. Dépendance pure Python dans
   `requirements.in`, puis `pip-compile --generate-hashes`, `THIRD-PARTY-NOTICES.md` et la ligne d'essai d'import de
   `scripts/build_release.sh`.
4. **Réglages** `RESCO_OIDC_*` : de simples `env()` bruts dans `settings.py` ; réglage principal vide = fonction
   **absente** (404, aucun lien, aucun texte, bibliothèque non importée). Variable de gabarit calculée depuis le réglage
   dans `core/context_processors.py` (`core` n'importe jamais `accounts`). Contrôle Django de niveau avertissement,
   comme `resco.W101` dans `accounts/apps.py` : jamais une erreur.
5. **Routes et vues** : redirection vers le fournisseur et retour. Un chemin qui commence par `/gestion/connexion`
   (comme `connexion-annuaire`) est déjà public pour `core/middleware.py` (`STAFF_PUBLIC_PREFIXES`) et limité par
   nginx ; sinon (par exemple `/gestion/sso/…`, conception 18.3), ajoutez-le à `STAFF_PUBLIC_PREFIXES` **et** à la
   limite `limit_req` de `deploy/nginx/resco-locations.inc`. Au retour : `state`, `nonce`, PKCE, signature, `iss`,
   `aud`, expiration ; compte retrouvé par `(auth_source, external_id)`, **jamais par l'adresse e-mail** ; mêmes refus
   que l'étape E de la page de l'annuaire (inactif, verrouillé, autre source), avec un message unique ; puis le second
   facteur (`start_pre_mfa`, puis `mfa_verify`). La première activation de la double authentification ne s'ouvre que
   par un lien signé envoyé par e-mail, comme `ldap_activation` : `mfa_setup` ne doit jamais être atteignable
   autrement pour un compte non local. Ne modifiez pas `login_view`. `complete_login` reste le seul appelant de
   `login()` (test `ast`) ; elle pose aussi les horodatages de la déconnexion après inactivité et le signal du cookie
   « appareil reconnu » : le nouveau mode en profite sans rien faire. Les verrouillages se lisent par
   `accounts/devices.py` (pas par `authentication.is_locked`). Codes de secours : après le retour du fournisseur, la
   page commune `mfa_recovery` les accepte (c'est le cas du compte Microsoft) ; si le nouveau mode offre au contraire
   une page qui demande le second facteur AVANT d'envoyer un mot de passe ailleurs, ils doivent y être vérifiés avant
   tout échange, comme `_ldap_login`. L'étape intermédiaire est revérifiée par `_pre_mfa_user` (ci-dessus, « Étape
   intermédiaire revérifiée »). Toute adresse qui porte un jeton s'ajoute au filtre `core/logging.py` **et** à la table
   `$resco_uri_masque` de `deploy/nginx/resco-http.inc` (`core/tests/test_masquage_jetons.py` le vérifie) ; une
   modification de ce fichier nginx doit être signalée dans le `CHANGELOG.md`, car `upgrade.sh` ne le recopie pas.
6. **Relire chaque `not is_local`**. Certains signifient vraiment « pas de mot de passe local » et valent pour toute
   source : `password_change`, `password_reset_request`, `_choose_password` / `user_from_link` (`accounts/views.py`),
   `send_password_reset` (`accounts/services.py`), le lien « Modifier mon mot de passe » du menu « Mon compte »
   (`core/templates/resco/_account_links.html`), `can_password_link` et `user_password_link`
   (`administration/views_accounts.py`), le refus « administrateur » de `AccountForm.clean`. **D'autres supposent
   « non local = annuaire » et doivent tester la source** :
   - `accounts/services.py` : `send_invitation` (e-mail `staff_ldap_welcome`), `reset_mfa` (lien d'activation de
     l'annuaire), `unlock` (applique `directory.lock_policy()`), `switch_auth_source` (n'accepte que `local` et
     `ldap`) ;
   - `accounts/management/commands/resetmfa.py` (message) ;
   - `administration/views_accounts.py` : `account_actions` (`can_invite`, `can_ldap_unlink`), `user_invite`,
     `user_reset_mfa`, `user_unlock`, `user_ldap_link` (`relink`), `user_ldap_unlink` ;
   - `administration/forms_admin.py` : aide du champ e-mail, `AUTH_MODES`, case cochée par défaut de
     `DirectoryLinkForm` ;
   - gabarits `admin_users.html` (« Connexion par l'annuaire », « Activation en attente ») et `admin_user_form.html`
     (badges, actions).
   Les tests directs `== AuthSource.LDAP` (`accounts/authentication.py`, `accounts/views.py`, `ldap_check.py`,
   `forms_admin.py`) restent justes : ils ne concernent que l'annuaire.
7. **Administration** : un mode de plus dans `AccountForm.AUTH_MODES` ; une page « Relier à … » (généralisez
   `user_ldap_link` ou écrivez la sienne, confirmation POST + CSRF, ajoutée à `CONFIRM_ROUTES`) ; « Repasser en local »
   fonctionne déjà pour toute source si `switch_auth_source` l'accepte. Libellés : `EVENT_LABELS`, `DETAIL_LABELS`
   (`views_journal.py`), `MAIL_KIND_LABELS` (`views_mail.py`) ; `SOURCE_LABELS` se déduit des `choices`.
8. **Journal** : noms d'événements de 40 caractères au plus ; détails en liste blanche ; jamais un jeton, un secret ni
   un identifiant externe entier (`short_external_id`) ; événements d'alerte plafonnés par `security.allow` (comme
   `LDAP_ALERT_LIMIT`) ; si `/sante` doit les compter, une liste dans `core/security.py` comme
   `LDAP_INCIDENT_EVENTS`, sans changer `status`.
9. **Tests**, par couches comme pour l'annuaire : simulations du protocole, serveur réel si possible (avec une
   variable du type `RESCO_BANC_REQUIS` en CI), règle d'or (aucune connexion sans second facteur), fonction désactivée
   en sous-processus, confinement `ast`, sous-classes de régression locale.
10. **Documentation** : un document d'exploitation de référence comme `docs/exploitation/annuaire-ldap.md`, registre
    RGPD, mesures de sécurité, guides utilisateur, `CHANGELOG.md` avec la note de retour arrière.

## 7. Passer à la prochaine version LTS de Django

Django 5.2 LTS est maintenu jusqu'au **30/04/2028**. La LTS suivante (6.2) est prévue en **avril 2027** : la
migration se fait dans la fenêtre **avril 2027 → avril 2028** (une à deux journées).

1. **Se mettre à jour au dernier 5.2.x** (Dependabot propose les correctifs) et corriger tous les avertissements :
   `RESCO_ENV=test .venv/bin/python -W error::DeprecationWarning manage.py test --parallel 1` (et
   `-W error::PendingDeprecationWarning`). Le code est écrit sans fonction obsolète pour que cette étape reste légère.
   Exception connue : `pyasn1` signale deux alias dépréciés à l'import de `ldap3` (piège P14, §8) ; `directory._ldap3()`
   ignore précisément ces deux avertissements. N'élargissez pas ce filtre.
2. **Lire les notes de version** de chaque version intermédiaire (6.0, 6.1, 6.2) : rubriques « Backwards
   incompatible changes » et « Features removed ». Passer par chaque version feature (5.2 → 6.0 → 6.1 → 6.2) dans une
   branche, tests à chaque fois, est la méthode la plus sûre : les avertissements d'obsolescence de 5.2 deviennent des
   erreurs en 6.0, etc.
3. **Compatibilité** : vérifier que la nouvelle version de Django accepte Python 3.13 (et la version de `psycopg`).
4. **Modifier `requirements.in`** (`Django>=6.2,<6.3`), puis régénérer `requirements.txt` avec les empreintes :
   `pip-compile --generate-hashes --strip-extras --output-file requirements.txt requirements.in`.
   Dans `.github/dependabot.yml`, **retirer la règle `ignore` de Django** (elle gèle le saut de version majeure).
   Ne relevez pas les bornes de `ldap3` et `pyasn1` sans relire leurs commentaires dans `requirements.in`.
5. `makemigrations --check --dry-run` (Django peut modifier des migrations d'applications intégrées), `ruff`,
   tests (banc LDAP compris, §3), `scripts/check_deploy.sh`, `pip-audit`.
6. **Vérifier à la main** : un parcours complet de réservation, la connexion avec double authentification, un envoi
   d'e-mail, une purge, le rendu des gabarits (changements possibles du moteur de gabarits), les en-têtes de sécurité.
7. `CHANGELOG.md`, `VERSION` (version mineure), `scripts/build_release.sh`, **essai en recette** avec une copie de
   la base de production (`upgrade.sh` rejoue les migrations), puis production.

## 8. Pièges connus

| Piège | Explication | Où |
|---|---|---|
| **Contrainte d'exclusion** | L'absence de chevauchement est garantie par PostgreSQL (`booking_no_overlap`, intervalles semi-ouverts `[début, fin)`, hors rendez-vous annulés) via l'extension `btree_gist` (installée par la migration `0001`, extension « fiable » depuis PostgreSQL 13 : le propriétaire de la base peut la créer). Toute écriture de rendez-vous doit passer par `core.services.booking`, qui traduit la violation de contrainte en message « créneau déjà pris » et conserve la saisie de la famille. Les tests de concurrence exigent des transactions réelles. Pas de SQLite. | `core/models.py`, `core/services/booking.py` |
| **Fuseau horaire** | La base stocke en UTC ; tout l'affichage et le calcul des créneaux est en **Europe/Paris**. N'utilisez jamais `datetime.now()` ni de date naïve ; `.date()` sur un `datetime` UTC donne la date UTC, pas celle de Paris : passez par `timeutils.to_local()`. Les journées de changement d'heure font 23 ou 25 heures : construisez les bornes avec `timeutils.aware()` / `day_bounds()`. Les horaires hebdomadaires sont des heures locales. | `core/timeutils.py` |
| **File d'e-mails** | Un e-mail est une **ligne en base créée dans la même transaction** que l'action qui le provoque (jamais d'envoi synchrone dans une vue). Une clé unique empêche les doublons. L'envoi se fait **uniquement** par le minuteur `run_scheduled` (chaque minute), sous verrous consultatifs PostgreSQL. Après une restauration de sauvegarde, il faut lancer `neutralize_mail_queue --before <instant>` (le script `restore.sh` le fait) sinon les familles reçoivent des doublons. Un message à la famille qui décrit l'état d'un rendez-vous (confirmation, déplacement, nouveau lien, annulation) rend faux les plus anciens du même rendez-vous : `core.services.mail.supersede` les annule à la mise en file (`booking_common.queue_family_email`, alias `booking._family_email` ; `notify_teacher` ; `confirmation.queue_request`), et `notifications.services.skip_reason` revérifie à l'envoi (rendez-vous annulé ou passé, message plus récent, adresse corrigée). Tout message à un professeur (`mail.TEACHER_KINDS` : `teacher_event`, `teacher_digest`, `teacher_bulk_cancelled`, `teacher_erasure_cancelled`) est revérifié à l'envoi par `notifications.services.teacher_recipient_reason` (domaines autorisés, départ, adresse changée depuis) ; le professeur est lu dans la clé du message (`mail.teacher_recipient`) : toute nouvelle sorte de message à un professeur s'ajoute à `mail.TEACHER_RECIPIENT_KEYS`. Pour annuler des e-mails, passez par `mail.cancel` ou `mail.cancel_unsent` : ils effacent aussi le texte (jamais un `.update(status=CANCELLED)` direct). | `notifications/services.py`, `core/services/mail.py` |
| **Ancien horaire d'un avis de déplacement** | L'horaire « avant » cité est celui que le destinataire connaît (dernier message parti qui donnait l'horaire, ou ce que la famille a vu en agissant elle-même), pas l'horaire intermédiaire d'un avis jamais parti : `mail.family_known_schedule` et `mail.moved_context` pour la famille, `_teacher_known_schedule` dans `notify_teacher` pour le professeur. Il est calculé avec l'historique `BookingEvent` (action « moved », champ « avant ») : ne changez pas la forme de ce champ sans adapter `mail.state_at`. | `core/services/mail.py` |
| **Adresse IP derrière le proxy** | `core.security.client_ip` croit `X-Forwarded-For` seulement si la connexion vient d'une adresse de `RESCO_TRUSTED_PROXIES`. gunicorn doit donc écouter en **TCP sur 127.0.0.1** : avec une socket Unix, `REMOTE_ADDR` est vide, `client_ip` renvoie `None` et toute la limitation de débit par adresse cesse de fonctionner. | `core/security.py`, `deploy/systemd/resco.service` |
| **Jetons des liens personnels** | Le jeton est dérivé par HMAC d'une clé du serveur et d'un sel stocké en base ; la base garde le sel et l'**empreinte** SHA-256 du jeton, et `tokens.resolve` reconnaît un lien par cette empreinte. La clé utilisée est `RESCO_LINK_KEY` (par défaut `SECRET_KEY`). **La changer ne coupe pas les liens déjà envoyés** (leur empreinte en base ne change pas) ; elle casse les liens des e-mails suivants (`email_token` recalcule le jeton avec la nouvelle clé, l'empreinte ne correspond plus) tant qu'ils ne sont pas réémis. Pour couper un lien : `tokens.revoke_links` (« Révoquer le lien » sur la fiche) ou `tokens.issue_link`, qui révoque puis réémet ; après une fuite des clés, la commande `reissue_links` (`core/services/links_reissue.py`) le fait pour tous les rendez-vous à venir. `install.sh` génère une clé dédiée, distincte de `SECRET_KEY`, pour pouvoir faire tourner `SECRET_KEY` sans toucher aux liens. `RESCO_LINK_KEY` fait partie des éléments à sauvegarder avec la configuration. Pour un e-mail à la famille, utilisez `tokens.email_token` (il respecte une révocation des liens par un agent : il n'en recrée pas ; `reminder_token` en est un alias), jamais `tokens.current_token`. | `core/services/tokens.py` |
| **CSP et redirection vers un autre site après un formulaire** | Chrome applique la directive `form-action` de la page **qui contient le formulaire** à la redirection qui suit son envoi. Le bouton « Se connecter avec Microsoft » (POST puis 302 vers Microsoft) n'aboutit que parce que sa page élargit `form-action` à l'hôte du fournisseur ; poser l'en-tête sur la réponse de redirection ne sert à rien. Seul un test navigateur le voit (`e2e/oidc.cjs`). | `accounts/views_oidc.py` |
| **Délais de `http.client`** | Le délai d'une socket borne chaque opération, pas l'échange : un serveur qui envoie un octet toutes les quatre secondes tient le processus indéfiniment. D'où `_exchange_within` dans `accounts/oidc.py` (fil attendu au plus le budget, connexion coupée). | `accounts/oidc.py` |
| **Jeton dans les journaux** | Les adresses à jeton (`/rendez-vous/<jeton>/`, invitation, réinitialisation, activation d'un compte de l'annuaire) sont masquées dans le journal d'accès nginx (table `$resco_uri_masque`) et dans le journal de l'application (filtre `core/logging.py`, branché sur le gestionnaire `console` de `LOGGING`). **Toute nouvelle route à jeton** doit être ajoutée aux deux listes : `core/tests/test_masquage_jetons.py` parcourt les routes qui ont un paramètre `token` et échoue sinon. Journal d'**erreurs** nginx : il cite la requête brute ; la route doit aussi être servie par un emplacement « crit » de `resco-locations.inc` (`core/tests/test_nginx_journal_erreurs.py`). | `core/logging.py`, `deploy/nginx/resco-http.inc`, `deploy/nginx/resco-locations.inc`, `resco/settings.py` |
| **Secret TOTP chiffré** | `StaffUser.totp_secret` est chiffré de façon transparente avec `RESCO_TOTP_KEY` (hors base). Un `UPDATE` en SQL brut ou une restauration manuelle doivent passer par `core.totp_key.encrypt` : une valeur en clair est refusée (échec fermé). Les tests posent des secrets en clair sur l'objet Python : c'est le champ qui chiffre. Ne reliez jamais un secret à une valeur de `SECRET_KEY` en production. | `core/totp_key.py`, `core/models.py` |
| **Réservation en attente de confirmation (EF-27)** | Statut `pending` : il **bloque** le créneau (la contrainte ne met de côté que `cancelled`) mais n'est pas `confirmed`. Une requête qui cherche les rendez-vous « à venir » doit choisir : `status__in=Booking.UPCOMING_STATUSES` (occupe le créneau, annulable par un agent : fermeture, annulation en masse, effacement) ou `status=CONFIRMED` (annoncé au professeur : rappels, présence). Une réservation jamais confirmée (`confirm_by` renseigné, `confirmed_at` vide) n'est pas un rendez-vous : `reports/queries.filtered_bookings` l'exclut, le récapitulatif des professeurs aussi. Confirmation et expiration ne verrouillent **que** la ligne du rendez-vous (`core/services/confirmation.py`) : n'y ajoutez jamais un verrou de professeur après, l'ordre « professeur puis rendez-vous » serait inversé. L'expiration passe par l'étape 0 de `run_scheduled` (appel direct, pas une étape de `STEPS`). Après une restauration, `restore.sh` lance `extend_unconfirmed` (24 heures de plus pour toutes les réservations en attente) **avant** de relancer les minuteurs : une réservation confirmée après la sauvegarde y est de nouveau en attente, échéance passée. Le compteur de renvoi par adresse destinataire (`public/views_confirmation.py`) n'est entamé qu'au moment d'un envoi réel : gardez les refus gratuits avant lui. | `core/services/confirmation.py`, `core/models.py` |
| **Demande prioritaire (`claim`)** | Statut qui n'occupe PAS le créneau (`Booking.FREEING_STATUSES`, contrainte `booking_no_overlap` modifiée par la migration 0019) : une requête qui exclut seulement `cancelled` pour trouver les créneaux occupés est fausse ; utilisez `exclude(status__in=Booking.FREEING_STATUSES)`. Elle attend sa confirmation comme `pending` (`Booking.AWAITING_STATUSES`). Sa confirmation prend le verrou du **professeur** d'abord (`booking.confirm_claim`), contrairement à `confirmation.confirm` : ne la confirmez jamais par `confirmation.confirm`, passez par `booking.confirm_reservation`. | `core/services/booking.py`, `core/models.py` |
| **Créneau personnel bloquant** | Il retire des heures aux familles comme une fermeture, mais ne touche jamais aux rendez-vous existants. Un nouvel écran d'agent qui place un rendez-vous doit appeler le moteur avec `include_personal=True` ET proposer une confirmation (`allow_personal`) : sans cela, l'agent ne voit pas ces heures, ou tombe sur `PersonalSlotConflict`. Un parcours de famille ne passe jamais `include_personal`. | `core/services/availability.py`, `core/services/booking.py` |
| **Export complet** | Écrit au fil de l'eau (`reports/fulldump.py` : `write_json_export`, `write_zip_export`, base lue par paquets dans une même photographie, `snapshot`) : dans un fichier temporaire anonyme pour la page (`tempfile.TemporaryFile`, puis envoi par morceaux avec `FileResponse` ; fichier effacé à la fin de l'envoi), dans les fichiers définitifs pour la commande `export_data`. Ne revenez pas à `collect()` + `build_json()` pour la page ou la commande : tout l'export serait en mémoire (628 Mo pour 78 000 rendez-vous à l'audit) ; elles restent disponibles (même résultat, en mémoire). | `reports/fulldump.py`, `reports/views_export.py` |
| **Retour arrière de la migration 0004** | Elle chiffre les secrets ; l'annuler les déchiffre (clé nécessaire). `rollback.sh --ignorer-migrations` vers 0.3.0 casserait la double authentification de tous les agents. | `core/migrations/0004_securite_comptes.py` |
| **Espaces de noms `public` / `embed`** | Mêmes `urls`, deux préfixes. Un lien codé en dur casse l'un des deux. Les en-têtes CSP diffèrent (`frame-ancestors`) selon l'espace de noms. | `resco/urls.py`, `core/middleware.py` |
| **CSP et JavaScript** | Un script, un style ou un **attribut `style`** en ligne est silencieusement bloqué par le navigateur. Après toute modification d'interface, ouvrez la console du navigateur, ou lancez `e2e/csp.cjs` : aucune violation CSP ne doit apparaître. | `core/middleware.py` |
| **Variables CSS héritées dans l'agenda** | Les classes `ag-*` ne posent que des variables (`--ag-h`…), et les variables CSS **s'héritent** : un élément placé dans un rendez-vous ou dans le corps de la grille voit les valeurs de son parent. Les règles de position ne s'appliquent qu'à `.agenda-event`, `.agenda-hours>span` et aux grilles : n'utilisez pas ces variables ailleurs. `--ag-ppm` (hauteur des heures choisie par l'agent ; « Normale » passe à « Très grande » les semaines de cases de moins de 25 minutes, `AgendaLook.week_scale`, jamais avec « fixe », « Normale, sans agrandissement », qui passe par `drawn_scale`) est posée sur le cadre `.agenda-scroll` et volontairement héritée ; les couleurs choisies (`--ag-fill`…) sont posées sur la case elle-même. | `staff/agenda.py`, `staff/static/staff/agenda-grille.css`, `staff/affichage.py` |
| **Fichiers statiques empreints** | En production, `ManifestStaticFilesStorage` donne à chaque fichier un nom qui change avec son contenu (`collectstatic` à la construction, manifeste lu au démarrage : sans lui, toutes les pages répondent 500) ; nginx les garde en cache un jour. Écrivez toujours `{% static %}` : un chemin écrit en dur garderait l'ancien fichier jusqu'à 24 h après une mise à jour. Les feuilles produites par l'application (`/couleurs-professeurs.css`, `/gestion/agenda/mes-couleurs.css`) ne sont pas des fichiers statiques. | `resco/settings.py`, `deploy/nginx/resco-locations.inc` |
| **Migrations** | Une migration non réversible empêche le retour automatique de `upgrade.sh`. Procédez en deux temps (ajouter puis supprimer) et signalez-la dans le `CHANGELOG.md`. | [mise-a-jour.md](exploitation/mise-a-jour.md) |
| **Instruments dans les tests** | La migration 0018 remplit la liste des instruments, mais le lanceur des tests (`resco/test_runner.py`) la vide après les migrations : un test part toujours d'une liste vide (champ en saisie libre). Créez les instruments dont le test a besoin ; ne comptez pas sur ceux de la migration. | `resco/test_runner.py`, `core/tests/test_instruments_depart.py` |
| **Tests et parallélisme** | `--parallel 1` obligatoire (voir §3). Les bases de test portent le nom `test_<RESCO_DB_NAME>` : donnez à chaque développeur ou agent en parallèle son propre `RESCO_DB_NAME`. | |
| **Heure réelle et hasard dans les tests** | Un test donne le même résultat à toute heure et pour tout tirage. Un créneau « le jour même », « la semaine en cours » ou une date limite « dans N heures » changent selon le moment où la suite tourne (dimanche soir, minuit, changement d'heure) : figez l'heure **dans le test**, `mock.patch.object(timeutils, "now", return_value=timeutils.aware(jour, heure))` (`local_today()` suit ; `timezone.now()` et `auto_now` non), comme `test_rien_avant_aujourd_hui` ; codes TOTP : `clock_at()` de `accounts/tests/helpers.py`. Les jetons des liens envoyés aux agents comptent en heure de Paris sans fuseau (générateur de Django) : « il y a une minute » se calcule depuis l'instant réel (`timezone.localtime(timezone.now() - …).replace(tzinfo=None)`), jamais `datetime.now() - …`, qui tombe dans l'heure sautée le jour du passage à l'heure d'été. Jamais de `skipTest` selon l'heure. Une valeur tirée au hasard (nonce, jeton, secret) ne doit pas pouvoir faire réussir ou échouer le test : une altération base64 se fait sur un bit qui compte (`flip` de `test_totp_key.py`, le dernier caractère porte des bits de remplissage ignorés au décodage). | `core/timeutils.py`, `public/tests/test_pages.py`, `accounts/tests/test_reset.py`, `accounts/tests/test_totp_key.py` |
| **Environnement Python de production** | Un `venv` contient des chemins en dur : on ne le déplace pas, on le reconstruit (`install.sh` / `upgrade.sh` le font depuis `wheelhouse/`). Le wheelhouse est construit pour **CPython 3.13, Linux x86-64** (Debian 13) ; pour une autre architecture, adaptez `--platform` dans `scripts/build_release.sh`. | `scripts/build_release.sh` |
| **Bibliothèque `ldap3`** | Vingt pièges relevés et neutralisés, chacun couvert par un test : tableau ci-dessous. Ne modifiez la fabrique de connexion qu'en les relisant. | `accounts/directory.py` |
| **Disjoncteur en mémoire** | `directory.py` garde **un seul** disjoncteur par processus : la variable de module `_blocked_until` (échéance sur l'horloge monotone), ouverte 30 s (`BREAKER_NETWORK_SECONDS`) ou 1 h (`BREAKER_SERVICE_SECONDS`) selon la cause. `_trip()` garde la plus lointaine des échéances : une panne courte ne raccourcit jamais un disjoncteur d'une heure. `_blocked_status` retient le statut de la panne qui l'a ouvert ou prolongé : tant qu'il est ouvert, toute tentative rend ce statut (`unavailable`, `service_rejected` ou `misconfigured`) avec `detail` = `breaker`, sans réseau. Les « deux états » de la conception (12.3) se réduisent à cela sans changer le comportement. `reset_state()` le ferme en entier. Un test qui simule une panne le laisse ouvert pour le test suivant : toute classe de test de l'annuaire hérite de `LdapTestMixin`, qui appelle `directory.reset_state()`. En production, un redémarrage, un `reload` ou le recyclage des processus le remet à zéro (voulu ; il y en a un par processus gunicorn). | `accounts/directory.py`, `accounts/tests/ldap_helpers.py` |
| **Résolution DNS du contrôleur** | `ldap3` ne la borne pas. `_resolve_within()` résout donc le nom dans un fil **daemon** abandonné au bout de `budget.connect_timeout()` (3 s au plus), avant la connexion du compte de service (`_service_connection`) et de nouveau avant celle de l'agent ; sans réponse, refus `unavailable` / `dns` (rien n'est parti : jamais compté comme un échec) et disjoncteur de 30 s. Un seul fil à la fois par processus (`_pending_resolution`) : tant que le précédent est bloqué, refus immédiat, sans nouveau fil. Le résultat n'est pas transmis à `ldap3`, qui résout de nouveau (résidu accepté : un DNS qui tombe entre les deux n'est pas borné ; passer l'adresse par l'attribut privé `Server._address_info` a été écarté). L'étape « résolution » de `ldap_check` utilise `_resolve()` sans fil (commande lancée à la main ou par le minuteur, plafond de 5 minutes). | `accounts/directory.py` |
| **Une seule page de connexion (0.7.0-rc10)** | Un compte de l'annuaire passe par `login_view` : refus **sans réseau** (compte inconnu, désactivé, verrouillé, pas encore activé : `_ldap_account_refusal`, empreinte factice), puis mot de passe vérifié par `check_ldap_password` (budget du compte), puis la page du code commune (`mfa_verify`, `mfa_recovery`). Ne remettez pas de page de connexion à part : l'usage demandé est une page unique. Tout refus donne `LOGIN_FAILED_MESSAGE`, sauf panne (`LDAP_UNAVAILABLE`) et erreur de réglage (`LDAP_MISCONFIGURED`). | `accounts/views.py` |
| **Mot de passe d'annuaire** | Transmis en **octets UTF-8, tel que saisi** : aucune normalisation (piège P1), aucun `strip()` (le formulaire garde les espaces). Jamais stocké, jamais journalisé, `@sensitive_variables` partout où il passe. | `accounts/directory.py`, `accounts/forms.py` |
| **Retour arrière avec des comptes de l'annuaire** | `rollback.sh` inverse la migration 0002 : les rattachements sont perdus et tous les comptes redeviennent locaux, à relier de nouveau. Avec `--ignorer-migrations`, l'ancien code voit un compte de l'annuaire comme « invité » : ne jamais lui renvoyer d'invitation (la contrainte `staffuser_ldap_no_password` fait échouer l'enregistrement d'un mot de passe). | [mise-a-jour.md, §11](exploitation/mise-a-jour.md#11-mises-à-jour-et-connexion-par-lannuaire-facultative) |
| **Page « lien invalide » et comptes de l'annuaire** | Le conseil de `accounts/link_invalid.html` dépend seulement de l'adresse demandée (variable `ldap_activation`, posée par `_invalid_link` quand `purpose == "ldap_activation"`), jamais de l'état du compte : un lien d'activation propose la page de connexion (bouton « Se connecter ») et de demander un nouvel e-mail d'activation à l'administrateur ; les liens d'invitation et de réinitialisation gardent « Recevoir un nouveau lien » (« mot de passe oublié », qui n'envoie rien à un compte de l'annuaire). | `accounts/views.py`, `accounts/templates/accounts/link_invalid.html` |

### Pièges de la bibliothèque `ldap3` 2.9.1 (P1 à P20)

Constatés par des essais (conception, section 3.2). Tous sont neutralisés dans `accounts/directory.py` ; la plupart y
sont cités sous leur numéro (`grep -nE "\bP[0-9]{1,2}\b" accounts/directory.py`). Tests :
`accounts/tests/test_directory.py` (simulations), `test_directory_ad.py` (particularités d'Active Directory), `test_directory_banc.py` (banc réel),
`core/tests/test_ldap_confinement.py` (analyse `ast` du reste du code).

| Réf. | Ce que fait `ldap3` 2.9.1 | Neutralisation | Test principal |
|---|---|---|---|
| P1 | Un mot de passe `str` passe par SASLprep : « Mot2²passe » part « Mot22passe » | Mot de passe en **octets UTF-8**, aucune normalisation | `PasswordTests`, `LibraryPitfallTests` (sentinelle) ; banc : compte `pspecial` |
| P2 | `Tls()` ne vérifie pas le certificat par défaut | `validate=CERT_REQUIRED`, seule l'autorité de `RESCO_LDAP_CA_FILE` | `ConnectionFactoryTests` ; confinement ; banc `TransportTests` |
| P3 | Suit les références vers n'importe quel hôte, **en y envoyant le mot de passe** | `auto_referrals=False`, `allowed_referral_hosts=[]`, références ignorées, code 10 = refus | `ConnectionFactoryTests`, `ReferenceTests` (AD) ; banc `test_referral_is_never_followed` |
| P4 | DN vide sans `authentication=SIMPLE` = liaison anonyme qui **réussit** | `authentication=SIMPLE` ; DN ou mot de passe vide refusés avant tout appel | `ConnectionFactoryTests`, `PasswordTests` ; banc `PermissiveServerTests` |
| P5 | Aucun délai par défaut | Délais de connexion et de réponse ; budget total vérifié avant chaque échange | `BudgetTests`, `LatencyTests` (AD) ; banc (serveur suspendu) |
| P6 | Télécharge tout le schéma d'AD | `get_info=NONE` | `ConnectionFactoryTests` |
| P7 | `auto_bind=True` = liaison **en clair** | `auto_bind=False`, `open()`, `start_tls()`, `bind()` explicites | `ConnectionFactoryTests` ; confinement |
| P8 | `repr(Connection)` contient le mot de passe | Jamais de `repr`, `%r`, `!r` d'une connexion ; `@sensitive_variables` | confinement ; `LeakTests` |
| P9 | Contrôle de nom ignorant les SAN de type IP ; `valid_names=['*']` le désactive | URI par **nom DNS** ; jamais `valid_names` ni `version=` | `ConfigProblemsTests` ; confinement ; banc `TransportTests` |
| P10 | `escape_rdn` laisse passer NUL | Jamais de DN construit à partir d'une saisie : la liaison utilise le DN renvoyé par la recherche | `AuthenticateTests`, `DistinguishedNameTests` (AD) |
| P11 | `start_tls()` lit les informations du serveur par défaut | `start_tls(read_server_info=False)`, résultat « vrai » exigé avant toute liaison | `ConnectionFactoryTests` ; banc `TransportTests` |
| P12 | Les formateurs d'attributs lèvent `ValueError` sur une valeur mal formée | Lecture de `raw_attributes` seulement | `AuthenticateTests` |
| P13 | Les références consomment la limite de taille | `size_limit` explicite, références ignorées, code 4 = ambigu | `ReferenceTests` (AD) |
| P14 | `pyasn1` 0.6 émet un `DeprecationWarning` à l'import | `pyasn1>=0.6.5,<0.7` ; filtre précis de ces deux avertissements à l'import | `LibraryPitfallTests` |
| P15 | `Server()` préfère IPv6 et essaie **toutes** les adresses d'un nom, chacune avec son délai | `mode=IP_V4_ONLY` ; délai de connexion borné par le reste du budget ; une seule adresse de contrôleur | `ConnectionFactoryTests`, `LatencyTests` (AD) |
| P16 | Aucun SNI | `Tls(sni=<hôte de l'URI>)` | `ConnectionFactoryTests` |
| P17 | Un certificat **sans SAN** (CN seul) est accepté | Contrôle propre du SAN DNS après l'ouverture TLS | `SanTests` ; banc `CertificateWithoutSanTests` |
| P18 | `set_library_log_detail_level` journalise les échanges, mots de passe compris | Jamais activé ; niveau `OFF` vérifié à chaque tentative, sinon refus sans envoi | `LibraryPitfallTests` ; confinement |
| P19 | `MOCK_SYNC` compare les mots de passe sans tenir compte de la casse | Jamais utilisé, même dans les tests (faux annuaire écrit à la main) | `ConnectionFactoryTests` ; confinement |
| P20 | Un filtre mal formé lève `LDAPInvalidFilterError` côté client ; un `entryUUID` invalide donne zéro entrée ; mais certains filtres mal formés (`(=x)`) partent sans erreur et ne retiennent aucune entrée | Exception interceptée = `misconfigured` ; parenthèses vérifiées par `config_problems()` ; recherche d'essai par `ldap_check`, en **échec** si le code est 0 sans aucune entrée | `ConfigProblemsTests`, `LookupFilterTests`, `ZeroEntryFilterTests` |

En plus de `ldap3` : Python 3.13 et OpenSSL 3.5 refusent un certificat signé en SHA-1, une clé RSA de 1024 bits et une
autorité sans identifiant de clé (AKI). `ldap_check` traduit ces refus en conseils ; la correction est côté DSI. Si
`ldap3` devait être remplacée (bibliothèque peu entretenue), seul `accounts/directory.py` change : garder son contrat
(conception, 7.1) et rejouer tous ces tests.

## 9. Livrer une version

1. Mettre à jour `CHANGELOG.md` (section de la version, rubrique « Mise à jour » !) et `VERSION`.
2. Valider (`git commit`) : `scripts/build_release.sh` refuse de construire depuis un dépôt modifié.
3. `scripts/build_release.sh` → `dist/resco-<version>.tar.gz` (à installer), `resco-<version>-source.tar.gz` (code
   source complet remis à la collectivité, ENF-02), `SHA256SUMS` (et `SHA256SUMS.sig` avec `--cle-signature`), et le
   **kit**, `dist/kit-RESCO-<version>.zip`, le seul fichier remis à la DSI, pour tout (installation, mise à jour,
   réinstallation) : un dossier `kit-RESCO-<version>/` (décompressé dans `/root` du serveur, rien ailleurs) rangé
   en deux parties, plus `LISEZMOI.txt`. **`serveur/`** : l'archive d'installation, les deux **scripts de mise à jour
   sans question**, `Rendevo-mise-a-jour-application-<version>.sh` et `Rendevo-mise-a-jour-systeme-<version>.sh`
   (`scripts/mise_a_jour_automatique.sh` avec la version, la partie et l'empreinte de l'archive d'installation écrites
   dedans), `reponses-modele.conf` (`deploy/assistant.sh --modele`), `domaines-email-temporaires.txt`,
   `rendevo-fiche-infos.sh` (fiche des valeurs propres à Montluçon, lecture seule), et un `SHA256SUMS` propre à ces six
   fichiers (signé avec `--cle-signature`).
   **`documentation/`** : la procédure d'exploitation validée par la DSI (`PRJ-RESCO-Procedure-Exploitation-v1.0.docx`, Word, dans `docs/exploitation/`), les guides
   en texte (`PROCEDURE-INSTALLATION.md`, `GUIDE-INSTALLATION-SIMPLE.md`, `GUIDE-MISE-A-JOUR-SIMPLE.md`,
   `GUIDE-TOUT-EFFACER-ET-REINSTALLER.md`, `GUIDE-ADMINISTRATEUR.md`) et `code-source/` (l'archive des sources)
   (installation pas à pas, §4 ; dossier d'exploitation, annexe 1).
   Le kit se vérifie tout seul sur le serveur, rien n'est à remettre à part : `sha256sum -c SHA256SUMS`, dans
   `serveur/`, répond `OK` (dossier d'exploitation, étapes A4, B5, C5), et chaque script de mise à jour vérifie l'archive
   avec l'empreinte écrite en lui.
   L'intégration continue produit les mêmes fichiers, sans le document Word (`--sans-dossier`).
   **Le dossier d'exploitation** (`docs/exploitation/dossier-exploitation.md`, charte documentaire de la DSI) est mis
   en Word, modifiable, par `scripts/fabriquer_dossier_word.sh`, que la construction appelle (pandoc avec
   `scripts/dossier/filtre-word.lua`, puis `scripts/dossier/mise-en-forme-word.py` : A4, Calibri, en-tête et pied de
   page de la charte, sommaire de Word, `@VERSION@` remplacé par le contenu de `VERSION`). Il faut sur le poste :
   pandoc et python-docx (`requirements-dev.txt`) ; absents, la construction s'arrête dès le début. À chaque version : relire la section 1
   (« Ce qui change dans la version … », titre et sommaire à la nouvelle version) ; à chaque changement du dossier
   lui-même : sa version (`version-document`, ligne du tableau des versions). `scripts/tests/test_dossier.sh` vérifie
   ces versions, le sommaire, que chaque message cité existe encore mot pour mot dans les scripts (un message changé
   dans un script doit l'être aussi dans le dossier), que les fichiers de l'annexe 1 sont bien mis dans le kit, et
   que le dossier ne fait rien déposer hors de `/root`.
4. Transmettre à la DSI avec les empreintes ; essai en recette ; production avec `deploy/upgrade.sh`.

## 10. Où demander de l'aide

- Documentation Django 5.2 : <https://docs.djangoproject.com/en/5.2/>
- Notes de sécurité de Django : <https://www.djangoproject.com/weblog/>
- Les décisions de conception sont expliquées dans les commentaires et docstrings des fichiers `core/` ;
  l'historique git (`git log --stat`) donne le « pourquoi » de chaque ajout.
- Connexion par l'annuaire : [conception](cadrage/05-connexion-annuaire.md) (décisions et revues, annexe C) et
  [exploitation](exploitation/annuaire-ldap.md).
