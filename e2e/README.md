# Tests de bout en bout (navigateur réel)

Ce script pilote l'application dans Chromium comme le ferait une famille ou un agent :
réservation complète, lien personnel (consulter, déplacer, annuler), connexion avec double
authentification, agenda (menu « Ajouter ou modifier »), administration (onglets « À traiter » et
« Que voulez-vous faire ? », Réglages par sujet, Données et sécurité, « Changer l'ordre », « Pour quel
professeur ? »), rapports, affichage sur téléphone (390 px), et audit d'accessibilité **axe-core**
(WCAG 2.2 AA) de chaque page. Il vérifie aussi qu'aucun ancien nom (« planning », « habilitation »,
« Paramètres du site », « Liste de blocage »…) ne s'affiche sur les pages de l'administration. Dans
l'administration, il vérifie aussi, en 800 × 1280, 1280 × 800 et 390 × 844 au doigt, qu'aucun champ qui reçoit le
focus au clavier ne se cache sous la barre « Enregistrer » des Réglages, que les liens de « Que voulez-vous faire ? »
font 44 px de haut, que « Autre durée [__] minutes » tient sur une ligne et que le formulaire des horaires habituels
prévient avant d'enregistrer des créneaux qui changeraient de durée (avertissement qui reçoit le focus, bouton
« Enregistrer quand même » de 44 px, rien d'enregistré au premier envoi) ; à 1280 px, qu'après « Retirer de la
réservation » ou « Retirer du formulaire » le message est à l'écran avec le focus, que les menus « Autres actions »
se referment par Échap ou par un clic à côté, et que les liens des fiches sont soulignés ; et qu'aucune page de
l'espace agents ne défile de côté à 820 et 900 px. Il échoue au moindre problème : erreur JavaScript, violation de la
politique de sécurité du contenu (CSP), requête en échec, défilement horizontal sur téléphone, violation
d'accessibilité.

Ce que les tests Django (`manage.py test`) ne peuvent pas voir : le comportement réel du
navigateur (en-tête `Origin` des formulaires, exécution de la preuve anti-robot, CSP,
rendu à 320 px, focus clavier).

## Utilisation

```bash
cd e2e && npm install                      # une fois (axe-core et playwright)
npx playwright install chromium            # ou utiliser un Chromium déjà installé
# base de recette avec des données de démonstration :
createdb resco_e2e
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e ../.venv/bin/python ../manage.py migrate
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e ../.venv/bin/python ../manage.py seed_demo
# serveur :
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e RESCO_SITE_URL=http://127.0.0.1:8801 \
  ../.venv/bin/python ../manage.py runserver 127.0.0.1:8801 --noreload &
# test (captures d'écran dans e2e/shots/) :
node run.cjs
```

Variables : `E2E_BASE` (adresse du site), `E2E_DB` (base utilisée pour lire les e-mails et le
secret TOTP de démonstration), `E2E_OUT` (dossier des captures).

Les comptes et le secret TOTP de démonstration viennent de `manage.py seed_demo`
(interdit en production). Ne jamais lancer ce test contre la production.

## Tout lancer avant une livraison (recette sur un poste de développement)

Les scénarios ne sont dans aucune intégration continue : ils se lancent sur un poste, **jamais contre la production**,
uniquement sur 127.0.0.1. Ordre conseillé, base `resco_e2e` préparée comme ci-dessus :

| Scénario | Comment le lancer | Serveur |
|---|---|---|
| `session.cjs`, `antirobot.cjs`, `saisie.cjs`, `integre.cjs`, `calendrier.cjs`, `agenda-tablette.cjs` | par les tests Django `*_js.py` (ci-dessous) | aucun (pages rendues par le test) |
| `run.cjs` | `node run.cjs` | `runserver 127.0.0.1:8801` sur `resco_e2e` |
| `csp.cjs` | `node csp.cjs` | le même |
| `rappels.cjs` | `node rappels.cjs` (un peu plus de deux minutes) | le même |
| `oidc.cjs` | `node oidc.cjs` | le même, relancé avec les variables `RESCO_OIDC_*` et le faux fournisseur (section suivante) |

Les modules sont cherchés comme le fait Node (`require.resolve`) : `npm ci` dans ce dossier, ou un Playwright et un
axe-core déjà installés ailleurs (variable `NODE_PATH`). Un Chromium déjà installé convient s'il correspond à la version
de Playwright ; sinon `npx playwright install chromium`.

**Tests Django qui pilotent Chromium** (`core/tests/navigateur.py`) : sans Node, Playwright, axe-core ou Chromium, ils
sont *ignorés* (« skipped »), ce qui laisse croire à « 0 échec » sur un poste mal équipé. Avec
`RESCO_NAVIGATEUR_REQUIS=1`, l'absence d'un outil les fait **échouer** : à poser sur le poste de recette.

```bash
RESCO_NAVIGATEUR_REQUIS=1 RESCO_ENV=test ../.venv/bin/python ../manage.py test --parallel 1 \
  core.tests.test_session_js core.tests.test_antirobot_js public.tests.test_saisie_js public.tests.test_integre_js \
  public.tests.test_calendrier_couleurs_js staff.tests.test_agenda_tablette_js
```

Dernier passage complet : 21/12/2026, sur le code de la version 1.4.2 corrigé (chantier 18 de l'audit) : les dix
scénarios sans problème (Node 22, axe-core 4.10.2, et un Playwright 1.63 avec son Chromium installés hors de ce dossier
par `NODE_PATH`, et non le 1.56.1 de `package.json`).

## Connexion par le compte Microsoft (OIDC), contre le faux fournisseur

`oidc.cjs` vérifie dans Chromium ce que les tests Django ne voient pas : la directive CSP `form-action` de la page
du bouton laisse partir la redirection vers le fournisseur, le témoin de session (`SameSite=Lax`) revient avec le
retour, et les pages ne présentent ni violation CSP ni violation d'accessibilité. Le fournisseur est le **faux**
fournisseur des tests (`accounts/tests/oidc_provider.py`), lancé sur `https://localhost:8802` : le serveur ne
contacte jamais Microsoft. Son lanceur `e2e/faux_fournisseur_oidc.py` n'est que dans le dépôt et l'archive source
(comme les tests qu'il importe), jamais dans l'archive d'installation.

```bash
# depuis la racine du dépôt, base resco_e2e préparée comme ci-dessus
.venv/bin/python e2e/faux_fournisseur_oidc.py 8802 &
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e RESCO_SITE_URL=http://127.0.0.1:8801 \
  RESCO_OIDC_ISSUER=https://localhost:8802 RESCO_OIDC_CLIENT_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee \
  RESCO_OIDC_CLIENT_SECRET='SENTINELLE-SECRET-CLIENT-9Q~x' \
  RESCO_OIDC_CA_FILE="$PWD/accounts/tests/oidc_data/ca.pem" \
  .venv/bin/python manage.py runserver 127.0.0.1:8801 --noreload &
cd e2e && node oidc.cjs
```

Le script crée puis supprime le compte `microsoft@demo.invalid`. Le navigateur accepte le certificat de test
(`ignoreHTTPSErrors`) ; le serveur, lui, le vérifie avec l'autorité de test.

## Politique de sécurité du contenu sans attribut `style` (chantier F)

`csp.cjs` vérifie dans Chromium, contre la même base de démonstration et le même serveur que `run.cjs`, qu'aucune
violation de CSP n'apparaît sur les pages qui affichent des valeurs calculées, et que le rendu est resté le même :
couleurs des professeurs (accueil, disponibilités, **version intégrée dans un vrai cadre** d'un site hôte autorisé,
servi par le script sur `http://localhost:8899`), agenda (colonnes alignées sur les en-têtes, rendez-vous à la bonne
hauteur, légende), pastilles et aperçu de couleur de l'administration, barres des rapports, page « Mes sessions »
(avec axe-core). Le script autorise un instant l'origine du site hôte dans les paramètres, puis la retire.
Depuis la fusion des chantiers E, F et G, il ouvre aussi les pages de la **confirmation par e-mail** (« Vérifiez
votre boîte e-mail » de la version intégrable, « Confirmer ma réservation » du lien personnel, puis le clic sur le
bouton), avec axe-core, pour une réservation en attente qu'il crée puis supprime.

```bash
cd e2e && node csp.cjs
```

## Avertissement avant la déconnexion pour inactivité, sans serveur

`session.cjs` essaie le script `core/static/resco/js/session.js` dans Chromium, **sans serveur ni base** : la page,
les réponses du serveur et l'horloge sont simulées. Il vérifie qu'une panne passagère (réponse 502, réseau coupé) ne
fait pas croire à une session expirée, qu'un échec de « Rester connecté(e) » garde la fenêtre ouverte, et que la
saisie est remise après « Me reconnecter ». Le test Django `core/tests/test_session_js.py` le lance quand Node,
Playwright et Chromium sont installés.

```bash
node session.cjs
```

## Calcul anti-robot du navigateur, sans serveur

`antirobot.cjs` essaie le script `core/static/resco/js/antirobot.js` dans Chromium, **sans serveur ni base** : les
défis sont fabriqués par Node et chaque réponse du navigateur y est revérifiée. Il vérifie que le calcul est juste
(adresse chiffrée ou non, sel court ou long, solution de repli), qu'un formulaire resté ouvert plus de 15 minutes
redemande un défi avant l'envoi (un seul clic suffit) et qu'un défi momentanément indisponible est redemandé. Le test
Django `core/tests/test_antirobot_js.py` le lance quand Node, Playwright et Chromium sont installés.

```bash
node antirobot.cjs
```

## Saisie des familles gardée d'une page à l'autre, sans serveur

`saisie.cjs` essaie le script `public/static/public/form.js` dans Chromium, **sans serveur ni base** : après
« Changer de créneau », le formulaire du nouveau créneau reprend la saisie ; la réservation enregistrée l'efface ;
« Réserver pour un autre élève » ne reprend que l'e-mail et le téléphone ; une saisie de plus de 30 minutes n'est pas
reprise ; le bouton « Utiliser … » d'une adresse mal tapée remplit le champ. Le test Django
`public/tests/test_saisie_js.py` le lance quand Node, Playwright et Chromium sont installés.

```bash
node saisie.cjs
```

## Version intégrable : haut de page ramené à l'écran, sans serveur

`integre.cjs` affiche le service dans l'iframe d'un site hôte simulé (deux origines différentes) avec les vrais
scripts `public/static/public/embed-child.js` et `embed-host.js`. Après un changement de page dans l'iframe (choix
d'un créneau, réservation), le titre de la nouvelle page doit être à l'écran, avec ou sans le script facultatif de
l'hôte ; une ancre (`#creneaux`) est respectée ; la première page ne fait rien défiler. Le test Django
`public/tests/test_integre_js.py` le lance quand Node, Playwright et Chromium sont installés.

```bash
node integre.cjs
```

## Bande des jours : couleurs réellement rendues, sans serveur

`calendrier.cjs` mesure dans Chromium (`getComputedStyle`, fond effectivement peint sous chaque texte) chaque état
d'un jour de la bande des jours : normal, survolé, choisi, choisi et survolé, focus clavier (Tab), focus et survol,
après un appui au doigt, sans créneau ; à 1280 × 900 (souris), 390 × 844 (téléphone tactile), 800 × 1280 et
1280 × 800 (tablette tactile). Il échoue si un texte du jour passe sous 4,5:1, si la bordure d'un jour proposé ou le
contour de focus passe sous 3:1, si le jour choisi n'a pas d'autre repère que sa couleur, ou si la page défile de
côté. Le test Django `public/tests/test_calendrier_couleurs_js.py` rend les vraies pages (réservation, version
intégrable, déplacement du lien personnel) et le lance quand Node, Playwright et Chromium sont installés. Contre un
serveur de démonstration :

```bash
E2E_BASE=http://127.0.0.1:8801 CAL_PAGES='/professeur/1/?semaine=2026-11-30&jour=2026-12-01' node calendrier.cjs
```

## Agenda des agents sur une tablette, sans serveur

`agenda-tablette.cjs` vérifie dans Chromium l'agenda des agents en 1280 × 800, 800 × 1280 et 820 × 1180 au doigt, en
1280 × 900 et 900 × 800 à la souris et au clavier, et en 390 × 844 : barre de l'agenda sur deux lignes, rendez-vous de
15 minutes lisible (nom de l'élève entier dans sa case, créneaux libres de 44 px), boutons à menu « Ajouter ou modifier »
(présent pour qui gère l'agenda, groupes « Ajouter » et « Modifier », dans l'écran) et « Plus d'actions » (réduit à
Imprimer la liste, les annulations, Actualiser, Personnaliser mon agenda), au clavier, au doigt et sans script ; ouvrir
l'un referme l'autre ; grille à l'écran dès l'arrivée, jours cachés nommés, fenêtre de rappels repliable qui ne couvre ni
la barre ni la liste « Plus d'actions », ordre des rappels, axe-core, CSP. Il n'a pas de mode « contre un serveur » :
le test Django `staff/tests/test_agenda_tablette_js.py` rend les pages de l'agenda (heure figée, gestionnaire,
professeur limité, lecteur, professeur qui reçoit en créneaux de 15 minutes) et les réponses de la liste des rappels
dans un dossier, puis lance
`node agenda-tablette.cjs <dossier>`, quand Node, Playwright, axe-core et Chromium sont installés.

```bash
RESCO_ENV=test RESCO_DB_NAME=resco_test ../.venv/bin/python ../manage.py test staff.tests.test_agenda_tablette_js --parallel 1
```

## Rappels des agents : cloche et fenêtre de rappel (version 0.6.2)

`rappels.cjs` vérifie dans Chromium, contre le site de démonstration (comptes de `seed_demo`), la cloche et la fenêtre
de rappel : il crée lui-même deux rappels pour `alice@demo.invalid` (un dû tout de suite, un autre une minute plus tard),
puis vérifie que la fenêtre s'ouvre seule sans prendre le focus, le titre de l'onglet, l'annonce aux lecteurs d'écran,
Alt + Maj + R, « Rappeler dans » et « Ignorer » enregistrés sur le serveur (rien ne revient sur un second poste),
« Ouvrir », le son, l'affichage à 390 px, la page « Mes rappels » sans JavaScript, et l'audit axe-core. Compter un peu
plus de deux minutes (attente du second rappel et d'un nouveau code de double authentification).

Il peut tourner sur la même base, juste après `run.cjs` : le rendez-vous de son rappel commence 15 minutes après le
lancement ; si un autre rendez-vous d'Alice occupe déjà ces heures (celui que `run.cjs` vient de réserver, par
exemple), il l'annule d'abord, sans e-mail à la famille, et le dit au début du compte rendu (« Préparation :
rendez-vous d'Alice annulés… »).

```bash
E2E_BASE=http://127.0.0.1:8801 E2E_DB=resco_e2e node rappels.cjs   # E2E_CHROMIUM=/usr/bin/chromium : navigateur déjà installé
```
