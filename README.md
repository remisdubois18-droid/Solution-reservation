# Rendevo — réservation de rendez-vous en ligne

Application web de **prise de rendez-vous en ligne**, utilisable pour tout service qui reçoit sur rendez-vous.
Première utilisation : la réservation de créneaux du Conservatoire de Montluçon. Les familles réservent en ligne, sans compte ; les agents (professeurs, gestionnaires,
administrateur) gèrent les disponibilités des professeurs et les rendez-vous depuis un espace protégé par double
authentification.

> **Données de mineurs, service exposé sur Internet.** Lisez [`docs/securite/mesures.md`](docs/securite/mesures.md)
> avant toute mise en production.

Version courante : voir [`VERSION`](VERSION) · Historique : [`CHANGELOG.md`](CHANGELOG.md)

## En bref

| | |
|---|---|
| Pour les familles | Choisir un professeur, un créneau, saisir les informations de l'élève, confirmer. Un lien personnel reçu par e-mail permet de consulter, déplacer ou annuler le rendez-vous. Page autonome ou intégrable dans n'importe quel site. |
| Pour les agents | Agenda hebdomadaire, liste des réservations, disponibilités des professeurs (horaires habituels, créneaux ponctuels et prioritaires, fermetures), notifications, rapports et exports, administration (comptes, professeurs, formulaire de réservation, réglages). Connexion facultative par l'annuaire de la collectivité (LDAP / Active Directory) ou par le compte Microsoft de la collectivité (OpenID Connect, Entra ID), choisie compte par compte, toujours avec double authentification par défaut : guides d'exploitation [annuaire](docs/exploitation/annuaire-ldap.md) et [compte Microsoft](docs/exploitation/connexion-oidc.md). |
| Technique | Python 3.13 · Django 5.2 LTS · PostgreSQL · gunicorn · nginx · timers systemd. Cible : Debian 13. Sans outil de compilation JavaScript, sans service tiers. |
| Exigences | [`docs/cadrage/01-exigences.md`](docs/cadrage/01-exigences.md) (identifiants EF-xx et ENF-xx repris dans les tests) |

## Licence et propriété du code

**Rendevo appartient à son auteur ([NOM Prénom DE L'AUTEUR]). Ce n'est pas un logiciel libre** (ni MIT, ni GPL) et
il n'est pas cédé : le code, la documentation, les textes et le schéma de données restent la propriété de
l'auteur, **tous droits réservés** sauf la licence ci-dessous. La collectivité (Conservatoire de Montluçon) reçoit
un **droit d'utilisation gratuit et durable** : l'héberger à la DSI, le faire modifier et maintenir par la DSI ou un
prestataire (y compris si l'auteur n'est plus disponible), recevoir le code source à chaque version. Elle ne peut ni
le vendre, ni le publier, ni le donner à un autre organisme sans l'accord écrit de l'auteur. Les **données**
appartiennent à la collectivité et sont exportables en format ouvert. Les composants tiers (Django, psycopg, ldap3…)
gardent leur propre licence, dont la LGPL pour psycopg et ldap3 (bibliothèques séparées, remplaçables) : voir
[`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).

- Licence : [`LICENSE`](LICENSE) (identifiant `LicenseRef-Rendevo-Usage-Collectivite`).
- Convention avec la collectivité (propriété, gratuité, hébergement, code source, données, continuité) :
  [`docs/juridique/convention-mise-a-disposition.md`](docs/juridique/convention-mise-a-disposition.md). Guide, ordre
  des signatures et champs à remplir : [`docs/juridique/README.md`](docs/juridique/README.md).
- **La convention et la licence doivent être signées avant toute mise en production** (exigence **ENF-02**). Avant
  la signature, la licence ne concède aucun droit ; la DSI peut seulement installer le logiciel en recette, avec des
  données fictives (article 11.2 de la convention). Ces textes sont des projets : ils doivent être relus
  par le service juridique de la collectivité avant signature.

Le dépôt est privé. Ne le publiez pas et n'installez pas ce logiciel hors du cadre de la convention.

## Démarrage rapide (développeur)

Prérequis : Python 3.13, PostgreSQL 16 ou 17 (17 sur Debian 13), git. Aucun outil JavaScript n'est nécessaire.

```bash
git clone <adresse du dépôt> && cd Solution-reservation

# 1. Environnement Python : dépendances d'exécution (épinglées, avec empreintes) puis outils de développement
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.txt
.venv/bin/pip install --require-hashes -r requirements-dev.txt

# 2. Mode développement et base PostgreSQL (adaptez l'hôte, le port et l'utilisateur à votre installation)
export RESCO_ENV=dev RESCO_DB_HOST=localhost RESCO_DB_PORT=5432 RESCO_DB_USER=postgres RESCO_DB_NAME=resco
createdb -h localhost -U postgres resco

# 3. Tables, premier compte administrateur, serveur de développement
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createadmin --email vous@exemple.fr --nom "Votre Nom"
.venv/bin/python manage.py runserver        # http://localhost:8000
```

En mode développement (`RESCO_ENV=dev`), les e-mails ne partent pas : ils sont écrits dans `var/mail/`. Sans
`RESCO_ENV`, l'application se croit en production (choix volontaire, du côté sûr) et refuse de démarrer sans clé
secrète. La double authentification se configure à la première connexion (code QR), dans les 24 heures qui suivent
`createadmin` ; au-delà, le lien d'activation envoyé par la page de connexion arrive dans `var/mail/`.

**Tests** (une base de test est créée et détruite automatiquement) :

```bash
RESCO_ENV=test RESCO_DB_NAME=resco_test .venv/bin/python manage.py test --parallel 1
.venv/bin/ruff check .                   # analyse statique
scripts/check_deploy.sh                  # configuration de production de Django
```

Le détail (conventions, comment ajouter un champ, passer à la prochaine version LTS de Django, pièges connus,
tests de la connexion par l'annuaire contre le banc OpenLDAP de `scripts/banc-ldap/`) est dans
[`docs/reprise-developpeur.md`](docs/reprise-developpeur.md).

## Structure du dépôt

```text
manage.py            point d'entrée des commandes Django
resco/               configuration du projet (settings.py lit les variables d'environnement), urls, wsgi
core/                SOCLE : modèles, droits (permissions.py), services métier (réservation, disponibilités,
                     e-mails, jetons), sécurité, anti-robot, gabarits et styles communs
public/              parcours public de réservation (page autonome et version intégrable /integre/)
personal/            lien personnel des familles (consulter, déplacer, annuler)
accounts/            connexion des agents, double authentification, mots de passe ; connexion facultative
                     par l'annuaire (directory.py, seul fichier qui connaît LDAP ; commande ldap_check)
staff/               espace agents : agenda, réservations, notifications
administration/      comptes, professeurs, formulaire de réservation, réglages, disponibilités, intégration,
                     données et sécurité (journal de sécurité, adresses bloquées, demandes des familles)
notifications/       file d'e-mails, rappels, récapitulatifs, purge RGPD (commandes planifiées)
reports/             rapports standard, générateur de rapports, exports
deploy/              installation et exploitation : assistant.sh (installe tout, en posant les questions),
                     install.sh, upgrade.sh, rollback.sh,
                     systemd/ (services et minuteurs), nginx/ (configuration), env/ (modèle de configuration)
scripts/             backup.sh, restore.sh, copie_hors_serveur.sh, build_release.sh, check_deploy.sh, manage.sh, lib/,
                     banc-ldap/ (banc OpenLDAP de test, jamais en production ni dans l'archive d'installation)
docs/                cadrage/ (exigences, architecture), exploitation/, utilisateur/, securite/,
                     reprise-developpeur.md, developpeur/ (notes par version), maquette/ (ancien aperçu 0.2.1)
.github/             intégration continue, audit des failles, Dependabot (lancés à la demande seulement)
requirements.in      les bibliothèques d'exécution (bornes de versions)
requirements.txt     idem, toutes épinglées avec empreintes SHA-256 (généré)
requirements-dev.txt outils de développement (ruff, pip-audit, coverage…), avec empreintes, tiré de requirements-dev.in
pyproject.toml       configuration de ruff et de coverage
VERSION              numéro de version (source unique pour l'archive de livraison)
```

Chaque application contient son dossier `tests/`, ses gabarits (`templates/<application>/`) et ses fichiers
statiques (`static/<application>/`).

## Documentation

| Pour qui | Document |
|---|---|
| Mise en service, sans être développeur | [**Guide d'installation simple**](docs/exploitation/guide-installation-simple.md) (de la clé USB à la première connexion, à suivre ligne par ligne) · [Installation pas à pas](docs/exploitation/installation-pas-a-pas.md) (toutes les options de l'assistant) · [Tout effacer et réinstaller](docs/exploitation/repartir-de-zero.md) (repartir de zéro sur le même serveur) |
| Exploitation (DSI) | [Installation](docs/exploitation/installation.md) · [Mise à jour](docs/exploitation/mise-a-jour.md) · [Sauvegarde et restauration](docs/exploitation/sauvegarde-restauration.md) · [Supervision](docs/exploitation/supervision.md) · [Configuration](docs/exploitation/configuration.md) · [Incidents](docs/exploitation/incident.md) · [Désinstallation](docs/exploitation/desinstallation.md) · [Signature des livraisons](docs/exploitation/signature.md) · [Connexion par l'annuaire (facultative)](docs/exploitation/annuaire-ldap.md) · [Connexion par le compte Microsoft (facultative)](docs/exploitation/connexion-oidc.md) |
| Développeur qui reprend le projet | [Guide de reprise](docs/reprise-developpeur.md) |
| Utilisateurs | [Familles](docs/utilisateur/guide-famille.md) · [Professeurs](docs/utilisateur/guide-professeur.md) · [Gestionnaires](docs/utilisateur/guide-gestionnaire.md) · [Administrateur](docs/utilisateur/guide-administrateur.md) |
| RSSI, délégué à la protection des données (DPO) | [Mesures de sécurité](docs/securite/mesures.md) · [Registre RGPD (modèle)](docs/securite/registre-rgpd.md) |
| Cadrage | [Exigences](docs/cadrage/01-exigences.md) · [Étude des options](docs/cadrage/02-etude-options.md) · [Architecture](docs/cadrage/03-architecture.md) · [Demande à la DSI](docs/cadrage/04-demande-dsi.md) · [Connexion par l'annuaire (conception)](docs/cadrage/05-connexion-annuaire.md) |

## Livrer une version

```bash
# 1. Mettre à jour VERSION et CHANGELOG.md (et THIRD-PARTY-NOTICES.md si une bibliothèque a été ajoutée,
#    retirée ou mise à jour : le script refuse un paquet absent de son inventaire), valider (git commit), puis :
scripts/build_release.sh --cle-signature ~/.ssh/resco-livraison
# 2. dist/ contient resco-<version>.tar.gz (à installer), resco-<version>-source.tar.gz (code source complet),
#    SHA256SUMS et sa signature SHA256SUMS.sig. L'installation se fait sur le serveur avec deploy/install.sh
#    ou deploy/upgrade.sh.
# 3. Sans clé de signature (kit fabriqué dans un environnement éphémère) : le kit dist/kit-RESCO-<version>.zip
#    contient tout, rangé en serveur/ (ce qui sert sur le serveur) et documentation/ (ce qui se lit), et se
#    vérifie tout seul sur le serveur (dans serveur/, sha256sum -c SHA256SUMS répond OK) : rien à remettre à part.
```

Le script passe aussi les bibliothèques livrées à `pip-audit` et s'arrête si une faille connue est signalée
(`--sans-audit` pour passer outre en connaissance de cause).

La signature prouve à la DSI que l'archive vient de l'auteur : création de la clé, transmission de la clé
publique par un second canal et vérification sont décrites dans [`docs/exploitation/signature.md`](docs/exploitation/signature.md).

L'intégration continue ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) produit la même archive dans un
conteneur Debian 13. Elle se lance pour le moment **à la demande** seulement (sur GitHub : onglet Actions,
« Intégration continue », bouton « Run workflow »).

## Signaler une faille de sécurité

N'ouvrez pas de ticket public. Marche à suivre complète : [`SECURITY.md`](SECURITY.md). En bref : écrivez à
l'adresse publiée par le site dans `https://<nom du site>/.well-known/security.txt` (choisie par la collectivité,
installée par l'assistant), ou, à défaut, au RSSI de la collectivité (coordonnées à renseigner dans
[`docs/exploitation/incident.md`](docs/exploitation/incident.md)).
