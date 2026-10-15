# PRJ-RESCO — réservation d'accompagnements musicaux

Application web de **réservation de rendez-vous d'accompagnement musical** pour le Conservatoire de
Montluçon. Les familles réservent en ligne, sans compte ; les agents (professeurs, gestionnaires,
administrateur) gèrent les plannings et les rendez-vous depuis un espace protégé par double
authentification.

> **Données de mineurs, service exposé sur Internet.** Lisez [`docs/securite/mesures.md`](docs/securite/mesures.md)
> avant toute mise en production.

Version courante : voir [`VERSION`](VERSION) · Historique : [`CHANGELOG.md`](CHANGELOG.md)

## En bref

| | |
|---|---|
| Pour les familles | Choisir un professeur, un créneau, saisir les informations de l'élève, confirmer. Un lien personnel reçu par e-mail permet de consulter, déplacer ou annuler le rendez-vous. Page autonome ou intégrable dans n'importe quel site. |
| Pour les agents | Agenda hebdomadaire, liste des réservations, plannings (horaires, ouvertures, fermetures), notifications, rapports et exports, administration (comptes, professeurs, listes, paramètres). |
| Technique | Python 3.13 · Django 5.2 LTS · PostgreSQL · gunicorn · nginx · timers systemd. Cible : Debian 13. Sans outil de compilation JavaScript, sans service tiers. |
| Exigences | [`docs/cadrage/01-exigences.md`](docs/cadrage/01-exigences.md) (identifiants EF-xx et ENF-xx repris dans les tests) |

## Licence et propriété du code — À DÉCIDER

**Aucune licence n'est encore accordée sur ce code (licence : à définir).** Tant que ce point n'est pas réglé
par écrit, aucun droit d'utilisation, de copie ou de modification n'est donné au-delà de ce que prévoira la
convention entre le porteur du projet et la collectivité (exigence **ENF-02**, voir
[`docs/cadrage/03-architecture.md`](docs/cadrage/03-architecture.md), section 5). Ne publiez pas ce dépôt et ne
l'installez pas hors du cadre de cette convention. Un fichier `LICENSE` sera ajouté une fois la décision prise.

## Démarrage rapide (développeur)

Prérequis : Python 3.13, PostgreSQL 16 ou 17 (17 sur Debian 13), git. Aucun outil JavaScript n'est nécessaire.

```bash
git clone <adresse du dépôt> && cd Solution-reservation

# 1. Environnement Python : dépendances d'exécution (épinglées, avec empreintes) puis outils de développement
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.txt
.venv/bin/pip install -r requirements-dev.txt

# 2. Base PostgreSQL de développement (adaptez l'hôte, le port et l'utilisateur à votre installation)
export RESCO_DB_HOST=localhost RESCO_DB_PORT=5432 RESCO_DB_USER=postgres RESCO_DB_NAME=resco
createdb -h localhost -U postgres resco

# 3. Tables, premier compte administrateur, serveur de développement
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createadmin --email vous@exemple.fr --nom "Votre Nom"
.venv/bin/python manage.py runserver        # http://localhost:8000
```

En mode développement (`RESCO_ENV=dev`, valeur par défaut), les e-mails ne partent pas : ils sont écrits dans
`var/mail/`. La double authentification se configure à la première connexion (code QR).

**Tests** (une base de test est créée et détruite automatiquement) :

```bash
RESCO_ENV=test RESCO_DB_NAME=resco_test .venv/bin/python manage.py test --parallel 1
.venv/bin/ruff check .                   # analyse statique
scripts/check_deploy.sh                  # configuration de production de Django
```

Le détail (conventions, comment ajouter un champ, passer à la prochaine version LTS de Django, pièges connus)
est dans [`docs/reprise-developpeur.md`](docs/reprise-developpeur.md).

## Structure du dépôt

```text
manage.py            point d'entrée des commandes Django
resco/               configuration du projet (settings.py lit les variables d'environnement), urls, wsgi
core/                SOCLE : modèles, droits (permissions.py), services métier (réservation, disponibilités,
                     e-mails, jetons), sécurité, anti-robot, gabarits et styles communs
public/              parcours public de réservation (page autonome et version intégrable /integre/)
personal/            lien personnel des familles (consulter, déplacer, annuler)
accounts/            connexion des agents, double authentification, mots de passe
staff/               espace agents : agenda, réservations, notifications
administration/      comptes, professeurs, listes, paramètres, plannings, intégration, journal de sécurité
notifications/       file d'e-mails, rappels, récapitulatifs, purge RGPD (commandes planifiées)
reports/             rapports standard, générateur de rapports, exports
deploy/              installation et exploitation : install.sh, upgrade.sh, rollback.sh,
                     systemd/ (services et minuteurs), nginx/ (configuration), env/ (modèle de configuration)
scripts/             backup.sh, restore.sh, build_release.sh, check_deploy.sh, manage.sh, lib/
docs/                cadrage/ (exigences, architecture), exploitation/, utilisateur/, securite/,
                     reprise-developpeur.md, maquette/ (ancien aperçu 0.2.1)
.github/             intégration continue, audit hebdomadaire, Dependabot
requirements.in      les 5 bibliothèques d'exécution (bornes de versions)
requirements.txt     idem, toutes épinglées avec empreintes SHA-256 (généré)
requirements-dev.txt outils de développement (ruff, pip-audit, coverage…)
pyproject.toml       configuration de ruff et de coverage
VERSION              numéro de version (source unique pour l'archive de livraison)
```

Chaque application contient son dossier `tests/`, ses gabarits (`templates/<application>/`) et ses fichiers
statiques (`static/<application>/`).

## Documentation

| Pour qui | Document |
|---|---|
| Exploitation (DSI) | [Installation](docs/exploitation/installation.md) · [Mise à jour](docs/exploitation/mise-a-jour.md) · [Sauvegarde et restauration](docs/exploitation/sauvegarde-restauration.md) · [Supervision](docs/exploitation/supervision.md) · [Configuration](docs/exploitation/configuration.md) · [Incidents](docs/exploitation/incident.md) |
| Développeur qui reprend le projet | [Guide de reprise](docs/reprise-developpeur.md) |
| Utilisateurs | [Familles](docs/utilisateur/guide-famille.md) · [Professeurs](docs/utilisateur/guide-professeur.md) · [Gestionnaires](docs/utilisateur/guide-gestionnaire.md) · [Administrateur](docs/utilisateur/guide-administrateur.md) |
| RSSI, DPO | [Mesures de sécurité](docs/securite/mesures.md) · [Registre RGPD (modèle)](docs/securite/registre-rgpd.md) |
| Cadrage | [Exigences](docs/cadrage/01-exigences.md) · [Étude des options](docs/cadrage/02-etude-options.md) · [Architecture](docs/cadrage/03-architecture.md) · [Demande à la DSI](docs/cadrage/04-demande-dsi.md) |

## Livrer une version

```bash
# 1. Mettre à jour VERSION et CHANGELOG.md, valider (git commit), puis :
scripts/build_release.sh
# 2. dist/ contient resco-<version>.tar.gz (à installer), resco-<version>-source.tar.gz (code source complet)
#    et SHA256SUMS. L'installation se fait sur le serveur avec deploy/install.sh ou deploy/upgrade.sh.
```

L'intégration continue ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) produit la même archive à chaque
modification, dans un conteneur Debian 13.

## Signaler une faille de sécurité

N'ouvrez pas de ticket public. Écrivez au responsable fonctionnel du projet et au RSSI de la collectivité
(coordonnées à renseigner dans [`docs/exploitation/incident.md`](docs/exploitation/incident.md)).
