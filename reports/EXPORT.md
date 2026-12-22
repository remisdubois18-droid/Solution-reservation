# Export complet des données (EF-22) — format `format_version` 3

Cet export permet de récupérer **toutes les données** de Rendevo dans des formats ouverts, par exemple pour
changer d'outil (ENF-01) ou pour une sauvegarde de sécurité. Il contient des **données personnelles de mineurs** :
à conserver dans un emplacement protégé et à supprimer quand il ne sert plus.

## Obtenir l'export

| Moyen | Qui | Détail |
|---|---|---|
| Page « Export complet » de l'espace agents (`/gestion/rapports/export-complet/`) | Administrateur uniquement | Téléchargement par un formulaire POST (jeton CSRF). L'accès est inscrit dans le journal de sécurité (`export_all`) et dans le journal des consultations (rendez-vous exportés et, depuis la version 3, nombre d'adresses bloquées). Limité à 5 exports par heure. |
| `python manage.py export_data --format json --output <dossier>` | Personne ayant accès au serveur | Un fichier JSON. |
| `python manage.py export_data --format csv --output <dossier>` | Idem | Plusieurs fichiers CSV + `LISEZMOI.txt`. |

La commande crée le dossier avec les droits `0700` et chaque fichier avec les droits `0600`. Elle refuse d'écrire
dans un dossier existant accessible à d'autres utilisateurs, et elle n'écrase jamais un fichier existant.
Chaque exécution est inscrite dans le journal de sécurité (`export_all`, `via: export_data`).

**Tout ou rien.** Pendant l'écriture, chaque fichier porte un nom provisoire caché, `.en-cours-<nom définitif>` (les
outils de copie de sauvegarde excluent les fichiers cachés). Les fichiers ne prennent leur nom définitif qu'une fois
**tous** terminés. Si l'export échoue (base de données qui redémarre, disque plein, Ctrl+C, arrêt du processus,
fenêtre SSH fermée), la commande supprime les fichiers de cet export et dit en français ce qui s'est passé et quoi
faire ; il suffit de la relancer. Lancée avec `nohup`, elle continue même si la fenêtre SSH se ferme. Seul un arrêt
brutal (`kill -9`, coupure de courant) peut laisser un fichier `.en-cours-…` : la commande suivante dans le même
dossier le signale, pour qu'il soit supprimé (il contient des données personnelles).

## Ce qui est exporté, et ce qui ne l'est jamais

Exporté : paramètres du service, professeurs, liste des instruments (avec la colonne « retiré de la liste »), ancienne
liste des classes (la classe n'est plus demandée ; colonne « Classe (n'est plus demandée) » des rendez-vous), comptes des agents (nom, e-mail,
rôle, droits, agendas confiés, mode de connexion), horaires habituels, créneaux ponctuels ou prioritaires et
fermetures, **rendez-vous avec noms des élèves et coordonnées**, historique des rendez-vous, rapports enregistrés,
créneaux personnels de l'agenda (titre, note, horaires, blocage des réservations ; vus seulement des agents, jamais des familles),
catégories de l'agenda (communes ou propres à un professeur, avec leur couleur), catégorie, couleur propre et série
de chaque rendez-vous, créneau personnel, créneau ponctuel ou prioritaire et fermeture. La liste des abonnements d'agenda pour Outlook est
toujours vide : le lien avec Outlook est retiré (voir « Évolution du format »).
Depuis la version 3 du format : **profils de droits** (et le profil de chaque compte), **textes du site** modifiés par
un administrateur, **adresses et domaines bloqués** (adresses e-mail : données personnelles), **demandes des
familles** sur leurs données, en attente ou traitées (avec les précisions écrites par la famille tant que la demande
n'est pas traitée), **demandes RGPD traitées** depuis l'application (reçus pour le délégué à la protection des données :
numéro de la demande, agent, nombres et références des rendez-vous, jamais de nom ni de coordonnée de la famille).

**Jamais exporté** : mots de passe (même hachés), secrets de double authentification, compteurs de verrouillage,
jetons et empreintes des liens personnels des familles, sel et empreinte des adresses d'abonnement d'agenda (l'adresse
secrète d'un professeur ne peut donc pas être retrouvée à partir de l'export) et date de leur dernière lecture, clés
d'idempotence, file d'e-mails (leur texte contient des
liens personnels), journal de sécurité, sessions, couleurs qu'un agent a choisies pour lui seul et rappels de chaque agent (préférences
d'affichage). Pour un compte relié à l'annuaire de la collectivité : ni
l'identifiant de son entrée dans l'annuaire (`external_id`), ni les compteurs et le verrou de l'annuaire
(`ldap_failures`, `ldap_locked_until`) ; seul le mode de connexion (`auth_source`) est exporté. Les champs exportés
sont écrits **un par un** dans `reports/fulldump.py` (liste blanche) : un champ ajouté plus tard au modèle de données
ne sort donc pas par erreur.

Chaque table de la base est soit exportée, soit nommée ci-dessous avec la raison pour laquelle elle ne l'est jamais
(`NOT_EXPORTED` dans `reports/fulldump.py`). Un test (`reports/tests/test_export_complet.py`) échoue si une table
ajoutée plus tard n'est rangée nulle part, ou si elle manque à ce tableau.

| Table jamais exportée | Raison |
|---|---|
| `PersonalLink` | jetons et empreintes des liens personnels des familles : secrets |
| `StaffRecoveryCode` | codes de secours de la double authentification : secrets |
| `OutboundEmail` | file d'e-mails : leur texte contient les liens personnels des familles |
| `CalendarFeed` | anciens abonnements d'agenda pour Outlook (lien retiré) : sel et empreinte de l'adresse secrète ; la liste `calendar_feeds` reste vide |
| `StaffSession` | sessions ouvertes des agents (appareil, adresse masquée) : elles ne vivent pas plus que la session |
| `RateLimitBucket`, `UsedChallenge` | compteurs de limitation de débit et défis anti-robot déjà utilisés : éphémères |
| `LinkResendRequest` | demandes « Recevoir de nouveau mes liens » en attente (empreinte de l'adresse) : supprimées dès leur traitement |
| `LoginFailureAlert` | alertes d'échecs de connexion de « À traiter » : des dates seulement |
| `SecurityEvent` | journal de sécurité : consultable dans l'administration, purgé après sa durée de conservation |
| `DataAccessLog` | journal des consultations : consultable et exportable (CSV) dans l'administration, purgé après sa durée de conservation |
| `BulkCancellation` | trace des annulations en masse, purgée avec les journaux : chaque rendez-vous annulé garde son annulation (statut, date, motif) dans `bookings` et `booking_events` |
| `AgendaDisplay`, `AgendaCategoryColor`, `AgendaReminder`, `AgendaReminderState` | préférences d'affichage propres à chaque agent : affichage de son agenda, couleurs choisies pour lui seul, rappels et suite qu'il leur a donnée |
| Tables propres à Django (`auth`, `contenttypes`, `sessions`) | recréées par l'installation, sans donnée saisie dans l'application ; les sessions de connexion sont des secrets |

## Format JSON

Un seul fichier UTF-8, nommé `rendevo-export-complet_<date-heure>.json` (page web) ou
`rendevo-export-complet-<date-heure>.json` (ligne de commande). Toutes les dates et heures sont en ISO 8601 avec le
décalage horaire de Paris (`2026-03-03T14:00:00+01:00`) ; les heures seules (`start_time`) sont au format `HH:MM:SS`.
Les liens entre éléments se font par identifiant. Chaque élément d'une liste tient sur sa propre ligne : le fichier
est écrit au fur et à mesure (la mémoire du serveur ne dépend pas du volume de la base) et reste lisible dans un
éditeur de texte. La clé `format` garde la valeur `resco-export` (identifiant technique du format, inchangé).

```json
{
  "format": "resco-export",
  "format_version": 3,
  "exported_at": "2026-10-15T14:30:00+02:00",
  "exported_by": "Prénom Nom <adresse@exemple.fr>",
  "timezone": "Europe/Paris",
  "contains_personal_data": true,
  "counts": {"teachers": 3, "bookings": 1520, "...": 0},
  "settings": {"organization_name": "...", "booking_horizon_days": 180, "...": "..."},
  "teachers": [{"id": 1, "display_name": "Alice Martin", "default_duration": 30, "active": true, "...": "..."}],
  "instruments": [{"id": 1, "name": "Violon", "active": true, "position": 0, "retired": false}],
  "classes": [{"id": 1, "name": "Cycle 1", "active": true, "position": 0}],
  "staff_accounts": [{"id": 1, "email": "...", "role": "admin", "auth_source": "local", "perimeter_teacher_ids": [],
                      "...": "..."}],
  "weekly_availabilities": [{"id": 1, "teacher_id": 1, "weekday": 1, "start_time": "14:00:00", "...": "..."}],
  "availability_exceptions": [{"id": 1, "teacher_id": 1, "kind": "closed", "starts_at": "...", "...": "..."}],
  "bookings": [{"id": 1, "reference": "K7M2XQ4P", "teacher_id": 1, "starts_at": "...", "status": "attended",
                "student_last_name": "...", "email": "...", "phone": "...", "...": "..."}],
  "booking_events": [{"id": 1, "booking_id": 1, "at": "...", "action": "created", "changes": {}, "...": "..."}],
  "saved_reports": [{"id": 1, "name": "...", "owner_id": 1, "shared": false, "config": {}}],
  "personal_slots": [{"id": 1, "teacher_id": 1, "starts_at": "...", "ends_at": "...", "title": "Réunion",
                      "note": "", "blocks_bookings": true, "created_by_id": 2, "category_id": 3, "color": "",
                      "series": "6f1c…", "...": "..."}],
  "agenda_categories": [{"id": 3, "teacher_id": 1, "name": "Réunion", "color": "#2c6e49", "...": "..."}],
  "calendar_feeds": [],
  "profiles": [{"id": 1, "code": "administrateur", "name": "Administrateur", "is_admin": true, "...": "..."}],
  "site_texts": [{"id": 1, "key": "...", "text": "...", "updated_at": "...", "updated_by_id": 1, "...": "..."}],
  "blocked_emails": [{"id": 1, "kind": "address", "value": "...", "reason": "...", "...": "..."}],
  "family_requests": [{"id": 1, "booking_id": 1, "booking_reference": "K7M2XQ4P", "kind": "access",
                       "message": "...", "handled_at": null, "...": "..."}],
  "privacy_requests": [{"id": 1, "kind": "erasure", "request_number": "...", "search_by": "reference",
                        "counts": {}, "references": ["K7M2XQ4P"], "...": "..."}]
}
```

### Valeurs à connaître

| Champ | Valeurs |
|---|---|
| `bookings[].status` | `confirmed` (à venir, ou passé sans présence saisie : « à renseigner »), `attended` (honoré), `absent`, `cancelled`, `pending` (réservation en ligne en attente de confirmation par e-mail) |
| `bookings[].confirm_by`, `bookings[].confirmed_at` | confirmation par e-mail : échéance, et instant de la confirmation par la famille. `confirm_by` renseigné et `confirmed_at` vide = réservation jamais confirmée (en attente, ou annulée : délai dépassé ou annulation avant confirmation) ; vides tous les deux = réservation non soumise à la confirmation |
| `bookings[].source` | `public` (réservation en ligne), `staff` (saisie par un agent) |
| `booking_events[].actor_type` | `family`, `staff`, `system` |
| `booking_events[].action` | `created`, `updated`, `moved`, `cancelled`, `attendance`, `link_revoked`, `link_sent`, `anonymized`, `confirmed` (confirmation par la famille), `expired` (annulation faute de confirmation), `confirm_sent` (nouvel envoi de la demande de confirmation) |
| `availability_exceptions[].kind` | `open` (créneaux ponctuels ou prioritaires), `closed` (fermeture) |
| `weekly_availabilities[].weekday` | 0 = lundi … 6 = dimanche |
| `personal_slots[].blocks_bookings` | `true` : ces heures ne sont pas proposées aux familles ; `false` : simple note dans l'agenda |
| `personal_slots[].created_by_id`, `created_by_name` | compte de l'agent qui a ajouté le créneau ; s'il a été supprimé depuis, identifiant vide et nom gardé |
| `agenda_categories[].teacher_id` | professeur dont c'est la catégorie, ou `null` : catégorie commune à tous les agendas |
| `…[].category_id` (rendez-vous, créneaux personnels, ouvertures et fermetures) | catégorie de `agenda_categories`, ou `null` : catégorie de base (Rendez-vous, Personnel, Libre ou Fermé) |
| `…[].color` (mêmes listes) | couleur propre de l'élément (`#rrggbb`), qui remplace celle de la catégorie ; vide : celle de la catégorie |
| `…[].series` (créneaux personnels, ouvertures et fermetures) | même valeur pour toutes les dates d'un élément répété chaque semaine ; `null` : élément seul |
| `calendar_feeds` | toujours `[]` (lien avec Outlook retiré ; le fichier CSV `abonnements-outlook` n'a que sa ligne d'en-têtes) |
| `settings.outlook_feed_enabled`, `settings.outlook_invitations_enabled`, `settings.outlook_student_names` | toujours `false` (`non` dans `parametres.csv`), quelle que soit la valeur gardée en base |
| `staff_accounts[].role` | `reader`, `professor`, `manager`, `admin` |
| `staff_accounts[].contacts_scope` | `none`, `own`, `all` |
| `staff_accounts[].auth_source` | `local` (compte local : mot de passe propre à l'application), `ldap` (annuaire de la collectivité : le mot de passe est vérifié par l'annuaire, l'application n'en a aucun) |
| `staff_accounts[].profile_id` | profil de droits du compte (liste `profiles`) |
| `profiles[].bookings`, `availability`, `reports`, `teachers_admin`, `accounts_admin`, `settings_admin`, `privacy_admin` | `none` (aucun accès), `read` (lecture), `write` (modification) |
| `profiles[].agendas` | `seen` (tous les agendas qu'il voit), `own` (son agenda et ceux qu'il gère en plus) |
| `blocked_emails[].kind` | `address` (adresse e-mail), `domain` (domaine, sous-domaines compris) |
| `family_requests[].kind` | `access` (copie de ses données), `rectification` (correction), `erasure` (effacement) ; `handled_at` vide : demande encore à traiter |
| `privacy_requests[].kind`, `search_by` | `erasure` ou `access` ; recherche par `reference` ou `email` (jamais la valeur cherchée) |
| `staff_accounts[].mfa_confirmed_at` | date d'activation de la double authentification, ou `null` (le secret n'est jamais exporté) |

Un rendez-vous dont `anonymized_at` est renseigné a déjà perdu ses données personnelles (durée de conservation, EF-20).

Un compte `ldap` n'a pas de mot de passe dans l'application, et le lien vers son entrée dans l'annuaire n'est pas
exporté : après une reprise des données, il faut le relier de nouveau à l'annuaire (ou en faire un compte local).

## Format CSV

Une archive ZIP `rendevo-export-complet_<date-heure>_csv.zip` (page web) ou plusieurs fichiers
`rendevo-export-<date-heure>-<nom>.csv` (ligne de commande), un fichier par type d'élément :
`professeurs`, `instruments`, `classes`, `comptes-agents`, `horaires-hebdomadaires`, `ouvertures-et-fermetures`,
`rendez-vous`, `historique`, `rapports-enregistres`, `creneaux-personnels`, `categories-agenda`, `abonnements-outlook`,
`profils-de-droits`, `textes-du-site`, `adresses-bloquees`, `demandes-des-familles`, `demandes-rgpd-traitees`,
`parametres`, plus un fichier `LISEZMOI`.

- UTF-8 **avec BOM**, séparateur **point-virgule**, fin de ligne `CRLF`, première ligne = en-têtes en français ;
- dates `JJ/MM/AAAA HH:MM` (heure de Paris), heures `HH:MM`, booléens `oui` / `non` ;
- protection contre l'injection de formule : une cellule de texte qui commence par `=`, `+`, `-`, `@`, une
  tabulation ou un retour chariot est précédée d'une apostrophe (`'+33612345678`). Retirez l'apostrophe si vous
  réimportez ces données dans un autre outil ;
- les listes (périmètre d'un compte) sont écrites `1, 2, 3` ; l'historique contient son détail en JSON compact.

## Évolution du format

Version 0.6.0 : listes `agenda_categories` et `calendar_feeds` et colonnes `category_id`, `color`, `series` ajoutées à
la fin. Ce sont des ajouts : `format_version` reste 1.

Version 0.7.0 : **`format_version` passe à 2**. Sept en-têtes de colonnes CSV sont renommés pour suivre les noms de
l'application. Un tableur, une requête Power Query ou un script qui repère les colonnes par leur en-tête doit être
adapté ; un outil qui les repère par leur position n'a rien à changer.

| Fichier CSV | Ancien en-tête (`format_version` 1) | Nouvel en-tête (`format_version` 2) | Clé JSON (inchangée) |
|---|---|---|---|
| `professeurs` | Durée par défaut (minutes) | Durée habituelle d'un rendez-vous (minutes) | `default_duration` |
| `professeurs` | Proposé au public | Réservation ouverte | `active` |
| `professeurs` | Ordre d'affichage | Ordre dans la liste | `position` |
| `comptes-agents` | Périmètre : tous les professeurs | Tous les agendas | `all_teachers` |
| `comptes-agents` | Accès aux coordonnées | Droit de voir les coordonnées (none = aucune, own = de ses rendez-vous, all = toutes) | `contacts_scope` |
| `comptes-agents` | Périmètre (professeurs) | Agendas choisis (professeurs) | `perimeter_teacher_ids` |
| `ouvertures-et-fermetures` | Type (open = ouverture, closed = fermeture) | Type (open = créneaux ponctuels ou prioritaires, closed = fermeture) | `kind` |

Ajouts de la même version (ils ne changeraient pas la version à eux seuls) : la durée d'un rendez-vous de chaque
plage, clé `duration` des listes `weekly_availabilities` et `availability_exceptions`, colonne « Durée d'un
rendez-vous (minutes ; vide = durée habituelle du professeur) » ajoutée **à la fin** de `horaires-hebdomadaires` et
de `ouvertures-et-fermetures`. Vide (`null` en JSON) : la plage suit la durée habituelle du professeur
(`default_duration`). Les clés JSON, les valeurs, les noms de fichiers et l'ordre des colonnes existantes ne changent
pas.

Version 0.7.0-rc2 : **le lien avec Outlook est retiré** ; `format_version` **reste 2**. Choix retenu pour que les
outils de la DSI continuent de fonctionner sans rien changer : les clés, le fichier et les colonnes sont **gardés à leur
place, avec une valeur neutre**, plutôt que retirés (un retrait serait un changement incompatible, donc une nouvelle
version).

| Élément | Avant | Depuis la 0.7.0-rc2 |
|---|---|---|
| Liste JSON `calendar_feeds`, fichier `abonnements-outlook.csv` | un abonnement par professeur qui en avait créé un | toujours vide (`[]` ; en CSV, la ligne d'en-têtes seule, en-têtes inchangés) ; `counts.calendar_feeds` vaut 0 |
| Réglages `outlook_feed_enabled`, `outlook_invitations_enabled`, `outlook_student_names` (`settings`, `parametres.csv`) | valeur réglée par l'administrateur | toujours `false` (`non`) : le site ne les lit plus, même si la base dit encore « activé » |

Un outil qui lisait ces éléments n'a rien à changer : il trouve une liste vide et des réglages désactivés, ce qui est
exact. Une version suivante retirera ces clés, ce fichier et ces colonnes, avec les colonnes et la table restées en
base : ce sera `format_version` 4, annoncé ici.

Version 3 (constat EXP-07 de l'audit du 21/12/2026) : **`format_version` passe à 3**, parce que l'export devient
réellement complet. Cinq listes sont ajoutées **à la fin** du JSON, et cinq fichiers CSV à l'archive :

| Clé JSON | Fichier CSV | Contenu |
|---|---|---|
| `profiles` | `profils-de-droits` | profils de droits (Administration → Comptes → Profils) |
| `site_texts` | `textes-du-site` | textes du site modifiés par un administrateur (les autres gardent leur texte d'origine) |
| `blocked_emails` | `adresses-bloquees` | adresses et domaines bloqués pour les nouvelles réservations en ligne |
| `family_requests` | `demandes-des-familles` | demandes des familles sur leurs données, en attente ou traitées |
| `privacy_requests` | `demandes-rgpd-traitees` | reçus des effacements et extraits faits depuis l'application |

La clé `profile_id` est ajoutée aux comptes des agents (`staff_accounts`), et la colonne « Profil de droits
(identifiant, voir profils-de-droits.csv) » **à la fin** de `comptes-agents.csv`. Rien n'est renommé ni retiré : un
outil de la version 2 qui ignore les clés et les fichiers qu'il ne connaît pas lit toujours l'export. La nouvelle
version dit qu'une liste absente est une erreur, et non un export fait avant l'ajout de ces listes.

`format_version` est augmenté à chaque changement **incompatible** (champ renommé ou supprimé, changement de sens),
en JSON comme en CSV : renommer un en-tête de colonne CSV en est un. Les en-têtes de chaque fichier CSV sont figés
par un test ; tout renommage passe par une nouvelle version, annoncée ici.
Ajouter un champ ou une nouvelle liste ne change pas la version à lui seul (la version 3 est une exception voulue, pour
marquer l'export devenu complet) : un lecteur doit ignorer les clés qu'il ne connaît pas.
Une nouvelle valeur possible d'un champ (par exemple un futur mode de connexion dans `auth_source`) ne la change pas
non plus : un lecteur doit accepter une valeur qu'il ne connaît pas.
