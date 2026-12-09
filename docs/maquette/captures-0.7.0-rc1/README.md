# Captures d'écran de la version 0.7.0-rc1 (avant / après)

Captures jointes à la demande de fusion de la version candidate **0.7.0-rc1**, pour comparer, au même cadrage,
l'application **avant** (version 0.6.2, commit `eeecd69`) et **après** (version 0.7.0-rc1). Ce dossier n'est pas
livré dans l'archive d'installation (motif `EXCLUDE` de `scripts/build_release.sh`, `^docs/maquette/`).

## D'où elles viennent

- **`appli-avant-…`** : application réelle 0.6.2 (commit `eeecd69`), lancée en développement sur une base de
  démonstration.
- **`appli-apres-…`** : application réelle 0.7.0-rc1 (code du commit de livraison, identique à `17c5dc5` hors
  `VERSION`, journal des versions et documentation), lancée en développement sur une base de démonstration neuve
  (`migrate`, `seed_demo`).
- **`maquette-…`** : maquette cliquable `docs/maquette/Rendevo-0.7.0-rc1-apercu.html` (fichier HTML seul, sans serveur),
  pas l'application.

Commun à toutes les captures :

- **Données fictives** seulement : comptes de démonstration (`…@demo.invalid`), professeur « Nina Lambert » et familles
  inventées (`…@famille.invalid`), préparés par le même script avant et après. Les heures des rappels suivent l'horloge
  du moment de la capture (12:10 avant, 16:30 après).
- Chromium (Playwright), navigateur en français, fuseau Europe/Paris, **`deviceScaleFactor` 2** : une image fait le
  double de la taille d'écran indiquée (2560 × 1800 pour 1280 × 900). Tablette et téléphone : écran tactile simulé.
- Le bandeau « Environnement de développement : n'utilisez pas de données réelles » en haut des pages de
  l'application vient du mode développement : il n'existe pas en production.
- Cadrage : l'écran tel qu'il s'affiche (pas de page entière). Pour les pages plus hautes que l'écran, l'image est
  recadrée à la hauteur de l'écran, avec la même règle avant et après : en haut de la page (page de résultat) ou en
  bas de la page (jour choisi, formulaire, là où sont la liste des horaires et le bouton).

## Les images

| Fichier | Écran | Ce qu'elle montre |
|---|---|---|
| `appli-avant-calendrier-bureau-1280x900-jour-choisi-survole.png` | ordinateur 1280 × 900 | Calendrier des familles, mardi 1er décembre choisi, pointeur posé dessus : le contenu du jour choisi devient illisible (blanc sur blanc). Légende de l'étoile, « Uniquement les créneaux disponibles », pastille « 2 créneaux · 30 min » alors que la liste présente aussi, plus bas, un créneau « Déjà réservé ». |
| `appli-apres-calendrier-bureau-1280x900-jour-choisi-survole.png` | ordinateur 1280 × 900 | Même écran : jour choisi foncé et lisible au survol, barre sous ses chiffres, « 2 créneaux » puis « ★ 1 », jeudi « – » puis « ★ 1 », légende sous la semaine, titre « 2 créneaux libres », bloc « Bon à savoir ». |
| `appli-avant-calendrier-telephone-390x844.png` | téléphone 390 × 844 | Même calendrier au téléphone : « 2 ☆ » sous le jour choisi, contenu illisible quand il est touché. |
| `appli-apres-calendrier-telephone-390x844.png` | téléphone 390 × 844 | « 2 » puis « ★ 1 » sur deux lignes, jour choisi lisible, légende qui explique les deux nombres. |
| `appli-avant-jour-sans-creneau-libre-deja-reserve-1280x900.png` | ordinateur 1280 × 900 | Jeudi 3 décembre : aucun créneau libre, seulement un créneau « Déjà réservé » ; rien ne dit qu'il n'y a pas de créneau libre. |
| `appli-apres-jour-sans-creneau-libre-deja-reserve-1280x900.png` | ordinateur 1280 × 900 | Même jour : « Aucun créneau libre ce jour-là », lien « Voir le mercredi 2 décembre : 3 créneaux libres », puis « ★ 1 créneau déjà réservé, accessible aux élèves qui préparent un examen » avec ce que cela veut dire. |
| `appli-avant-formulaire-confirmation-par-email-1280x900.png` | ordinateur 1280 × 900 | Formulaire rempli, confirmation par e-mail exigée : bouton « Confirmer la réservation », rien n'annonce l'étape suivante. |
| `appli-apres-formulaire-confirmation-par-email-1280x900.png` | ordinateur 1280 × 900 | Même formulaire : note « Encore une étape après ce formulaire… dans un délai de 30 minutes », bouton « Recevoir le lien de confirmation », « Changer de créneau » mieux contrasté. |
| `appli-avant-resultat-confirmation-par-email-1280x900.png` | ordinateur 1280 × 900 | Page suivante : « Vérifiez votre boîte e-mail », « Un e-mail a été envoyé » alors qu'il est encore en file d'envoi. |
| `appli-apres-resultat-confirmation-par-email-1280x900.png` | ordinateur 1280 × 900 | « Votre réservation reste à confirmer », « Le lien de confirmation va être envoyé à … », heure limite, « Le créneau vous est réservé jusqu'au … ; ensuite, il est proposé à d'autres familles ». |
| `appli-avant-agenda-tablette-paysage-1280x800-rappels-deplies.png` | tablette 1280 × 800, paysage | Agenda du gestionnaire, semaine chargée, quatre rappels : boutons et filtres occupent l'écran, aucune partie de la grille n'est visible, la fenêtre de rappels cache des commandes, rappels rangés par heure d'alerte. |
| `appli-apres-agenda-tablette-paysage-1280x800-rappels-deplies.png` | tablette 1280 × 800, paysage | Barre sur deux lignes avec « Plus d'actions », liste des ouvertures repliée, grille à l'écran, « Voir samedi et dimanche → », fenêtre de rappels plus basse et bornée, bouton « Réduire », rappels rangés par heure de l'élément. |
| `appli-apres-agenda-tablette-paysage-1280x800-rappels-replies.png` | tablette 1280 × 800, paysage | Même écran après « Réduire » : la fenêtre devient une pastille « 4 rappels · Afficher » en bas à droite. (La 0.6.2 n'avait pas de fenêtre repliable : pas d'image « avant ».) |
| `appli-avant-agenda-tablette-portrait-800x1280.png` | tablette 800 × 1280, portrait | En portrait : boutons sur trois lignes, filtres, liste des ouvertures dépliée ; la semaine passe en liste « téléphone », sans choix Semaine / Liste ; aucun rendez-vous à l'écran. |
| `appli-apres-agenda-tablette-portrait-800x1280.png` | tablette 800 × 1280, portrait | La grille de la semaine reste, avec le choix Semaine / Liste ; rendez-vous visibles dès l'arrivée. |
| `maquette-agenda-plus-d-actions-paysage-1280x800.png` | tablette 1280 × 800, paysage | **Maquette** (pas l'application) : liste « Plus d'actions » ouverte, avec les huit actions du gestionnaire ; la fenêtre de rappels se replie le temps que la liste est ouverte. |

## Sources

Les captures complètes (pages entières, autres tailles, mesures des couleurs et des positions) et les scripts qui les
ont produites sont gardés avec les comptes rendus de la version 0.7.0-rc1, hors du dépôt. Version de l'application
au moment des captures « après » : 0.7.0-rc1.
