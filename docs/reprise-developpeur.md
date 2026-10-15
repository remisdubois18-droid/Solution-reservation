# Guide de reprise pour un développeur

> Public : un développeur ou un prestataire qui reprend PRJ-RESCO (exigence **ENF-03**). Pas besoin de connaître
> le projet : ce guide donne la carte, les commandes et les pièges. Complément : [exigences](cadrage/01-exigences.md),
> [architecture](cadrage/03-architecture.md), [exploitation](exploitation/installation.md).

## 1. Ce que fait l'application, en dix lignes

PRJ-RESCO permet aux familles de réserver un rendez-vous d'accompagnement musical avec un professeur du
Conservatoire de Montluçon, **sans compte** : elles reçoivent un lien personnel par e-mail pour consulter, déplacer
ou annuler. Les agents (lecteur, professeur, gestionnaire, administrateur) se connectent avec mot de passe **et**
double authentification pour gérer agendas, plannings, notifications, rapports et paramètres. Ce sont des
**données de mineurs** sur Internet : la sécurité et le RGPD priment sur le reste.

Pile : **Python 3.13 · Django 5.2 LTS · PostgreSQL · gunicorn · nginx · timers systemd**, cible Debian 13. Cinq
bibliothèques seulement (Django, psycopg, argon2-cffi, gunicorn, segno). Gabarits Django rendus côté serveur,
CSS maison et un peu de JavaScript natif (aucun outil de compilation, aucune bibliothèque JS). Le site fonctionne
sans JavaScript (amélioration progressive).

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
| `core/` | **Socle gelé et testé** : modèles, droits, services métier, sécurité, anti-robot, gabarits communs | `models.py`, `permissions.py`, `services/booking.py`, `services/availability.py`, `services/mail.py`, `services/tokens.py`, `security.py`, `middleware.py`, `timeutils.py`, `templatetags/resco.py` |
| `public/` | Parcours public (EF-01 à EF-09) : professeur → disponibilités → formulaire → confirmation ; page autonome **et** version intégrable | `views.py`, `forms.py`, `planning.py`, `protection.py`, `urls.py` |
| `personal/` | Lien personnel (EF-06) : ouvrir, consulter, déplacer, annuler | `views.py`, `display.py` |
| `accounts/` | Connexion des agents, double authentification TOTP, mots de passe, invitations (EF-10) | `authentication.py`, `views.py`, `totp.py`, `services.py` |
| `staff/` | Espace agents (EF-12, EF-13, EF-17) : agenda, réservations, notifications | `views.py`, `actions.py`, `forms.py`, `display.py` |
| `administration/` | Comptes, professeurs, listes, paramètres, plannings, intégration, suivi des e-mails, journal de sécurité (EF-14, EF-15, EF-18) | `views_admin.py`, `views_availability.py`, `forms_*.py`, `decorators.py` |
| `notifications/` | File d'e-mails persistante, rappels, récapitulatifs, purge RGPD (EF-16, EF-17, EF-20) ; commandes planifiées | `services.py`, `management/commands/` |
| `reports/` | Rapports standard, générateur, export tableur, export complet (EF-19, EF-22) | `standard.py`, `builder.py`, `queries.py`, `fulldump.py` |
| `deploy/`, `scripts/` | Installation, mise à jour, sauvegarde, restauration, livraison (ENF-08) | voir [exploitation](exploitation/installation.md) |

**Règle de dépendance** : tous les modules dépendent de `core` ; `core` ne dépend d'aucun autre. Les modules
fonctionnels ne s'appellent pas entre eux, sauf pour les besoins de gabarits partagés. Toute écriture de rendez-vous
passe par **`core.services.booking`** (jamais directement par le modèle).

### Cheminement d'une requête

`nginx` → `gunicorn` → intergiciels (`SecurityMiddleware`, `ClientIpMiddleware` : adresse réelle du visiteur,
sessions, CSRF, authentification, `SecurityHeadersMiddleware` : CSP, `StaffAreaMiddleware` : tout `/gestion/` exige
un agent connecté **et** ayant passé la double authentification) → vue → services → modèles.

### Les noms d'adresses à ne pas renommer

Les gabarits communs et les autres modules s'appuient sur : `public:home`, `personal:open`, `accounts:login`,
`accounts:logout` (POST), `accounts:password_change`, `staff:home`, `staff:agenda`, `staff:bookings`,
`administration:home`, `administration:availability`, `reports:home`, `privacy`, `accessibility`, `health`,
`antirobot_challenge`. Les espaces de noms `public` et `embed` pointent vers les **mêmes** `urls` (`public/urls.py`) :
écrivez des vues et gabarits qui fonctionnent dans les deux, avec `{% url %}` (jamais de chemin en dur).

### Où est chaque exigence

| Exigence | Où |
|---|---|
| EF-01 à EF-09 | `public/`, `personal/`, `core/antirobot.py`, `core/services/` |
| EF-10, EF-11 | `accounts/`, `core/permissions.py` |
| EF-12, EF-13 | `staff/`, `core/services/booking.py` |
| EF-14, EF-15 | `administration/views_availability.py`, `core/services/availability.py` |
| EF-16, EF-17 | `notifications/`, `core/services/mail.py` |
| EF-18, EF-21 | `administration/` |
| EF-19, EF-22 | `reports/` |
| EF-20 | `notifications/services.py` (`purge_old_data`) |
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
.venv/bin/pip install -r requirements-dev.txt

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
.venv/bin/shellcheck -x deploy/*.sh scripts/*.sh scripts/lib/*.sh
.venv/bin/pip-audit -r requirements.txt --require-hashes --disable-pip
.venv/bin/coverage run manage.py test --parallel 1 && .venv/bin/coverage report
```

- **`--parallel 1`** : les tests de concurrence (deux réservations simultanées, verrous) utilisent de vraies
  transactions et la contrainte PostgreSQL ; ne les parallélisez pas.
- `RESCO_ENV=test` utilise un hachage de mot de passe rapide et un courrier en mémoire (`locmem`) : aucun e-mail
  ne part. En `dev`, les e-mails sont écrits dans `var/mail/`.
- Les tests citent les identifiants d'exigences (`EF-xx`, `ENF-xx`) dans leurs noms ou docstrings : cherchez-les
  avec `grep -rn "EF-13" */tests`.
- Pour reproduire l'intégration continue dans l'environnement exact de production :
  `docker run --rm -it -v "$PWD":/src -w /src debian:trixie bash`, puis les commandes de `.github/workflows/ci.yml`.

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

## 5. Comment ajouter un champ (exemple : un champ « niveau » sur le rendez-vous)

1. **Modèle** (`core/models.py`) : ajoutez le champ avec une valeur par défaut ou `blank=True` — un ajout facultatif
   ne casse ni les données existantes ni l'ancienne version du code. Puis
   `python manage.py makemigrations core -n ajout_niveau`. Vérifiez qu'elle est **réversible** :
   `python manage.py sqlmigrate --backwards core 0002_ajout_niveau`
   ([mise-a-jour.md, §6](exploitation/mise-a-jour.md)). Pour une suppression ou un renommage, faites-le en deux
   versions (ajouter puis supprimer).
2. **Service** (`core/services/booking.py`) : si agents ou familles peuvent le modifier, ajoutez-le à
   `EDITABLE_FIELDS` (c'est ce qui est historisé dans `BookingEvent`) ; si c'est une **coordonnée**, ajoutez-le aussi
   à `CONTACT_FIELDS` — la modification passe alors par l'habilitation « coordonnées ».
3. **Formulaires** : `public/forms.py` (famille), `staff/forms.py` (agents). Validez la longueur et le format.
4. **Gabarits** : `public/templates/public/booking_form.html` et `success.html`, `personal/templates/personal/_summary.html`,
   `staff/templates/staff/_booking_detail.html`, `booking_edit.html`, `booking_create.html`, `bookings.html`.
   Rappel : un champ de coordonnée ne doit **pas** arriver dans le gabarit d'un agent qui n'y a pas droit.
5. **Libellés d'historique** : `staff/display.py` et `administration/views_admin.py` (`FIELD_LABELS`).
6. **E-mails** : gabarits de `notifications/templates/` si le champ doit y figurer.
7. **Rapports** : `reports/dimensions.py`, `queries.py`, `forms.py` pour un regroupement, et `reports/fulldump.py`
   pour l'**export complet** (EF-22). Les rapports ne contiennent jamais de coordonnées (EF-19).
8. **RGPD** : si le champ est une donnée personnelle, il doit être **vidé par l'anonymisation**
   (`notifications/services.py`, `_anonymize_booking`), figurer dans le
   [registre des traitements](securite/registre-rgpd.md) et dans le texte de confidentialité (paramètre
   « mentions d'information »).
9. **Tests** : `core/tests/factories.py`, un test de formulaire, un test de service (cas nominal et rejet), un test de
   **droits**, un test d'anonymisation ; adaptez les tests de l'export complet.
10. **Documentation** : `CHANGELOG.md` (rubrique « Mise à jour » : migration réversible ?), guides utilisateur si
    l'interface change.
11. `makemigrations --check --dry-run`, `ruff check .`, la suite de tests ; l'intégration continue refait les trois.

## 6. Passer à la prochaine version LTS de Django

Django 5.2 LTS est maintenu jusqu'au **30/04/2028**. La LTS suivante (6.2) est prévue en **avril 2027** : la
migration se fait dans la fenêtre **avril 2027 → avril 2028** (une à deux journées).

1. **Se mettre à jour au dernier 5.2.x** (Dependabot propose les correctifs) et corriger tous les avertissements :
   `RESCO_ENV=test .venv/bin/python -W error::DeprecationWarning manage.py test --parallel 1` (et
   `-W error::PendingDeprecationWarning`). Le code est écrit sans fonction obsolète pour que cette étape reste légère.
2. **Lire les notes de version** de chaque version intermédiaire (6.0, 6.1, 6.2) : rubriques « Backwards
   incompatible changes » et « Features removed ». Passer par chaque version feature (5.2 → 6.0 → 6.1 → 6.2) dans une
   branche, tests à chaque fois, est la méthode la plus sûre : les avertissements d'obsolescence de 5.2 deviennent des
   erreurs en 6.0, etc.
3. **Compatibilité** : vérifier que la nouvelle version de Django accepte Python 3.13 (et la version de `psycopg`).
4. **Modifier `requirements.in`** (`Django>=6.2,<6.3`), puis régénérer `requirements.txt` avec les empreintes :
   `pip-compile --generate-hashes --strip-extras --output-file requirements.txt requirements.in`.
   Dans `.github/dependabot.yml`, **retirer la règle `ignore` de Django** (elle gèle le saut de version majeure).
5. `makemigrations --check --dry-run` (Django peut modifier des migrations d'applications intégrées), `ruff`,
   tests, `scripts/check_deploy.sh`, `pip-audit`.
6. **Vérifier à la main** : un parcours complet de réservation, la connexion avec double authentification, un envoi
   d'e-mail, une purge, le rendu des gabarits (changements possibles du moteur de gabarits), les en-têtes de sécurité.
7. `CHANGELOG.md`, `VERSION` (version mineure), `scripts/build_release.sh`, **essai en recette** avec une copie de
   la base de production (`upgrade.sh` rejoue les migrations), puis production.

## 7. Pièges connus

| Piège | Explication | Où |
|---|---|---|
| **Contrainte d'exclusion** | L'absence de chevauchement est garantie par PostgreSQL (`booking_no_overlap`, intervalles semi-ouverts `[début, fin)`, hors rendez-vous annulés) via l'extension `btree_gist` (installée par la migration `0001`, extension « fiable » depuis PostgreSQL 13 : le propriétaire de la base peut la créer). Toute écriture de rendez-vous doit passer par `core.services.booking`, qui traduit la violation de contrainte en message « créneau déjà pris » et conserve la saisie de la famille. Les tests de concurrence exigent des transactions réelles. Pas de SQLite. | `core/models.py`, `core/services/booking.py` |
| **Fuseau horaire** | La base stocke en UTC ; tout l'affichage et le calcul des créneaux est en **Europe/Paris**. N'utilisez jamais `datetime.now()` ni de date naïve ; `.date()` sur un `datetime` UTC donne la date UTC, pas celle de Paris : passez par `timeutils.to_local()`. Les journées de changement d'heure font 23 ou 25 heures : construisez les bornes avec `timeutils.aware()` / `day_bounds()`. Les horaires hebdomadaires sont des heures locales. | `core/timeutils.py` |
| **File d'e-mails** | Un e-mail est une **ligne en base créée dans la même transaction** que l'action qui le provoque (jamais d'envoi synchrone dans une vue). Une clé unique empêche les doublons. L'envoi se fait **uniquement** par le minuteur `run_scheduled` (chaque minute), sous verrous consultatifs PostgreSQL. Après une restauration de sauvegarde, il faut lancer `neutralize_mail_queue --before <instant>` (le script `restore.sh` le fait) sinon les familles reçoivent des doublons. | `notifications/services.py`, `core/services/mail.py` |
| **Adresse IP derrière le proxy** | `core.security.client_ip` croit `X-Forwarded-For` seulement si la connexion vient d'une adresse de `RESCO_TRUSTED_PROXIES`. gunicorn doit donc écouter en **TCP sur 127.0.0.1** : avec une socket Unix, `REMOTE_ADDR` est vide, `client_ip` renvoie `None` et toute la limitation de débit par adresse cesse de fonctionner. | `core/security.py`, `deploy/systemd/resco.service` |
| **Jetons des liens personnels** | Le jeton est dérivé par HMAC de `SECRET_KEY` et d'un sel stocké en base. La clé utilisée est `RESCO_LINK_KEY` (par défaut `SECRET_KEY`) : la changer rend inutilisables TOUS les liens déjà envoyés. `install.sh` génère une clé dédiée, distincte de `SECRET_KEY`, pour pouvoir faire tourner `SECRET_KEY` sans casser les liens. `RESCO_LINK_KEY` fait partie des éléments à sauvegarder avec la configuration. | `core/services/tokens.py` |
| **Jeton dans les journaux** | Le chemin `/rendez-vous/<jeton>/` est masqué dans le journal d'accès nginx, mais pas dans le journal d'erreurs nginx ni dans les messages du logger `django.request` (erreurs 4xx/5xx) : un filtre de journalisation masquant les jetons serait une amélioration utile. | `deploy/nginx/resco-http.inc`, `resco/settings.py` |
| **Secret TOTP en clair** | Le secret de double authentification d'un agent est stocké tel quel en base (`StaffUser.totp_secret`) : nécessaire pour vérifier les codes. Protection : accès à la base et sauvegardes restreints. Amélioration possible : chiffrement avec une clé dédiée. | `core/models.py`, `accounts/totp.py` |
| **Espaces de noms `public` / `embed`** | Mêmes `urls`, deux préfixes. Un lien codé en dur casse l'un des deux. Les en-têtes CSP diffèrent (`frame-ancestors`) selon l'espace de noms. | `resco/urls.py`, `core/middleware.py` |
| **CSP et JavaScript** | Un script ou style en ligne est silencieusement bloqué par le navigateur. Après toute modification d'interface, ouvrez la console du navigateur : aucune violation CSP ne doit apparaître. | `core/middleware.py` |
| **Fichiers statiques sans empreinte** | Les noms de fichiers ne changent pas d'une version à l'autre ; nginx les met en cache un jour. Après une mise à jour, un navigateur peut garder l'ancien CSS jusqu'à 24 h. Amélioration : `ManifestStaticFilesStorage`. | `deploy/nginx/resco-locations.inc` |
| **Migrations** | Une migration non réversible empêche le retour automatique de `upgrade.sh`. Procédez en deux temps (ajouter puis supprimer) et signalez-la dans le `CHANGELOG.md`. | [mise-a-jour.md](exploitation/mise-a-jour.md) |
| **Tests et parallélisme** | `--parallel 1` obligatoire (voir §3). Les bases de test portent le nom `test_<RESCO_DB_NAME>` : donnez à chaque développeur ou agent en parallèle son propre `RESCO_DB_NAME`. | |
| **Environnement Python de production** | Un `venv` contient des chemins en dur : on ne le déplace pas, on le reconstruit (`install.sh` / `upgrade.sh` le font depuis `wheelhouse/`). Le wheelhouse est construit pour **CPython 3.13, Linux x86-64** (Debian 13) ; pour une autre architecture, adaptez `--platform` dans `scripts/build_release.sh`. | `scripts/build_release.sh` |

## 8. Livrer une version

1. Mettre à jour `CHANGELOG.md` (section de la version, rubrique « Mise à jour » !) et `VERSION`.
2. Valider (`git commit`) : `scripts/build_release.sh` refuse de construire depuis un dépôt modifié.
3. `scripts/build_release.sh` → `dist/resco-<version>.tar.gz` (à installer), `resco-<version>-source.tar.gz` (code
   source complet remis à la collectivité, ENF-02) et `SHA256SUMS`. L'intégration continue produit la même archive.
4. Transmettre à la DSI avec les empreintes ; essai en recette ; production avec `deploy/upgrade.sh`.

## 9. Où demander de l'aide

- Documentation Django 5.2 : <https://docs.djangoproject.com/en/5.2/>
- Notes de sécurité de Django : <https://www.djangoproject.com/weblog/>
- Les décisions de conception sont expliquées dans les commentaires et docstrings des fichiers `core/` ;
  l'historique git (`git log --stat`) donne le « pourquoi » de chaque ajout.
