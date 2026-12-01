# Captures d'écran de la version 0.7.0-rc2

Captures des nouveautés de la version candidate **0.7.0-rc2**, prises sur l'application réelle. Elles servent à la
demande de fusion et à l'aperçu `docs/maquette/Rendevo-0.7.0-rc2-apercu.html`, qui les reprend (en WebP, dans le
même fichier HTML). Ce dossier n'est pas livré dans l'archive d'installation (motif `EXCLUDE` de
`scripts/build_release.sh`, `^docs/maquette/`).

## D'où elles viennent

- **`appli-…`** : application réelle 0.7.0-rc2 (code du commit de livraison), lancée en développement sur une base de
  démonstration neuve (`migrate`, `seed_demo`). Les nouveautés de cette version n'existaient pas dans la 0.7.0-rc1 :
  il n'y a pas d'image « avant ».
- Aucune image de maquette : l'aperçu de cette version est fait à partir de ces captures, pas d'une maquette dessinée.

Commun à toutes les captures :

- **Données fictives** seulement : comptes de démonstration (`…@demo.invalid`), professeurs et familles inventés
  (`…@famille.invalid`). Inès Lambert reprend l'exemple du conservatoire : le mardi, rendez-vous de 15 minutes de
  09:00 à 12:00, puis d'une heure de 14:00 à 16:00 ; 30 minutes les autres jours.
- Pour l'onglet « À traiter » et la page « E-mails », un e-mail en échec et un compte bloqué ont été préparés sur la
  base de démonstration juste avant les captures, puis retirés.
- Chromium (Playwright), navigateur en français, fuseau Europe/Paris, **`deviceScaleFactor` 2** : une image fait le
  double de la taille d'écran indiquée (2560 × 1600 pour 1280 × 800). Tablette et téléphone : écran tactile simulé ;
  ordinateur : souris.
- Le bandeau « Environnement de développement : n'utilisez pas de données réelles » en haut des pages vient du mode
  développement : il n'existe pas en production.
- Cadrage : l'écran tel qu'il s'affiche. Pour une page plus haute que l'écran, l'image est prise dans la page entière,
  à partir de l'endroit montré (indiqué ci-dessous), sans faire défiler la page.

## Les images

| Fichier | Écran | Ce qu'elle montre |
|---|---|---|
| `appli-agenda-menu-ajouter-ou-modifier-tablette-paysage-1280x800.png` | tablette 1280 × 800, paysage | Agenda du gestionnaire, Inès Lambert, semaine du 7 décembre 2026 : menu « Ajouter ou modifier » ouvert, groupes « Ajouter » (six entrées) et « Modifier » (cinq entrées), chacune avec sa phrase d'aide. « Plus d'actions » à côté. |
| `appli-agenda-fenetre-mardi-ines-lambert-tablette-portrait-800x1280.png` | tablette 800 × 1280, portrait | Fenêtre « Que voulez-vous faire ? » d'un créneau libre du mardi 8 décembre à 09:15 : « Horaires habituels : chaque mardi, de 09:00 à 12:00, rendez-vous de 15 minutes », puis les actions, jusqu'à « Changer les horaires habituels du mardi ». |
| `appli-disponibilites-ines-lambert-15-min-et-1-h-1280x900.png` | ordinateur 1280 × 900 | Page Disponibilités d'Inès Lambert, à partir de la rangée de boutons : « Durée d'un rendez-vous : 30 minutes · Changer », puis les horaires habituels du mardi, 09:00 – 12:00 en rendez-vous de 15 minutes et 14:00 – 16:00 en rendez-vous d'une heure. |
| `appli-famille-mardi-15-min-ou-1-h-telephone-390x844.png` | téléphone 390 × 844 | Page de réservation des familles, à partir de la semaine : mardi 8 décembre choisi, « 13 créneaux libres · 15 min ou 1 h », phrase sur la durée qui change, chaque horaire avec sa durée (« · 15 min », « · 1 h »). |
| `appli-administration-a-traiter-1280x800.png` | ordinateur 1280 × 800 | Onglet « À traiter » avec le nombre 2 : un e-mail en échec (« Voir les e-mails en échec ») et un compte bloqué jusqu'à une heure donnée (« Débloquer »). Les sept onglets de l'administration. |
| `appli-administration-que-voulez-vous-faire-1280x900.png` | ordinateur 1280 × 900 | Onglet « Que voulez-vous faire ? » : tâches écrites avec des verbes, groupes Professeurs et créneaux, Comptes des agents, Familles et e-mails (Site et réglages plus bas). |
| `appli-professeurs-autres-actions-1280x900.png` | ordinateur 1280 × 900 | Onglet « Professeurs », à partir des onglets : « Ouvrir la fiche » sur chaque ligne, menu « Autres actions » d'Inès Lambert ouvert (Disponibilités, Ajouter des créneaux prioritaires, Fermer une période, Retirer de la réservation), « Ajouter un professeur » et « Changer l'ordre ». |
| `appli-fiche-compte-tablette-portrait-800x1280.png` | tablette 800 × 1280, portrait | Fiche du compte d'Alice Martin : « État du compte », puis « Que faire pour ce compte ? » (Téléphone perdu ou changé, Réinitialiser le mot de passe, Désactiver le compte). |
| `appli-e-mails-a-traiter-1280x800.png` | ordinateur 1280 × 800 | Onglet « E-mails », ouvert sur « À traiter » : un e-mail « En échec » après 8 essais, avec son motif, « Renvoyer » et « Autres actions » ; filtres En attente, En échec, Envoyés, Annulés, Tous. |
| `appli-reglages-liste-des-sujets-1280x900.png` | ordinateur 1280 × 900 | Onglet « Réglages » : les cinq sujets (Formulaire de réservation, Réservation et rappels, Établissement et contact, Intégration, Déclaration d'accessibilité), chacun avec sa phrase et son résumé. Plus de sujet « Lien avec Outlook ». |
| `appli-reglages-reservation-et-rappels-1280x900.png` | ordinateur 1280 × 900 | Sujet « Réservation et rappels » : rangée des sujets, « Tous les réglages », réglages avec leur phrase d'aide, barre « Enregistrer » / « Annuler » en bas de l'écran. |
| `appli-reglages-formulaire-de-reservation-autres-actions-1280x900.png` | ordinateur 1280 × 900 | Sujet « Formulaire de réservation », à partir des onglets : liste des instruments (« Proposé », nombre de rendez-vous), menu « Autres actions » de Flûte traversière ouvert (« Retirer du formulaire », « Supprimer cet instrument »), « Changer l'ordre ». |
| `appli-donnees-et-securite-1280x800.png` | ordinateur 1280 × 800 | Onglet « Données et sécurité » : Demandes des familles, Adresses bloquées, Journal des consultations, Journal de sécurité, Conservation des données, Informations aux familles, Sécurité des connexions. |

## Sources

Les scripts qui ont produit ces captures et l'aperçu (connexion des comptes de démonstration, préparation de l'e-mail
en échec et du compte bloqué, conversion en WebP, construction de l'aperçu, vérification avec axe-core) sont gardés
avec les comptes rendus de la version 0.7.0-rc2, hors du dépôt. Version de l'application au moment des captures :
0.7.0-rc2.
