# Captures d'écran de la version 0.7.0-rc3

Captures des nouveautés de la version candidate **0.7.0-rc3**, prises sur l'application réelle. Elles servent à la
demande de fusion et à l'aperçu `docs/maquette/Rendevo-0.7.0-rc3-apercu.html`, qui les reprend (en WebP, dans le
même fichier HTML). Ce dossier n'est pas livré dans l'archive d'installation (motif `EXCLUDE` de
`scripts/build_release.sh`, `^docs/maquette/`).

## D'où elles viennent

- **`appli-…`** : application réelle 0.7.0-rc3, lancée en développement sur une base de démonstration neuve
  (`migrate`, `seed_demo`). Les écrans « avant » sont ceux de la 0.7.0-rc2, dans `../captures-0.7.0-rc2/` et dans
  l'aperçu de la 0.7.0-rc2 ; aucun n'a été repris ici.
- Aucune image de maquette : l'aperçu de cette version est fait à partir de ces captures, pas d'une maquette dessinée.

Commun à toutes les captures :

- **Données fictives** seulement : comptes de démonstration (`…@demo.invalid`), professeurs et familles inventés
  (`…@famille.invalid`). Juste avant les captures, deux rendez-vous fictifs ont été ajoutés sur la base de
  démonstration, chez Inès Lambert, le mardi 8 décembre 2026 : Jade Moreau (Violoncelle, 10:00) et Noé Petit
  (« Autre », 10:45). Aucun n'a été annulé : les deux pages d'annulation montrent le refus d'un envoi sans motif.
- Pour montrer la réponse du site à un envoi sans motif, l'attribut `required` des champs a été retiré dans le
  navigateur juste avant l'envoi. Sans cela, le navigateur arrête lui-même l'envoi et affiche sa propre bulle ; le
  site refuse aussi l'envoi de son côté, et c'est ce refus que montrent les images.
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
| `appli-accueil-reserver-un-creneau-telephone-390x844.png` | téléphone 390 × 844 | Page d'accueil des familles : titre « Réserver un créneau », plus de petite ligne « Accompagnement musical » au-dessus ; les étapes et le choix du professeur. |
| `appli-formulaire-instruments-violoncelle-autre-1280.png` | ordinateur, 1280 de large | Liste des instruments de l'administration (Réglages, Formulaire de réservation), de « Violon » à la fin de la liste : « Violoncelle » entre « Alto » et « Contrebasse », « Autre » tout en bas. L'image s'arrête à la liste : sa hauteur n'est pas celle d'un écran. |
| `appli-famille-annuler-motif-telephone-390x844.png` | téléphone 390 × 844 | Page « Annuler mon rendez-vous » de la famille, à partir du motif : « Motif de l'annulation » obligatoire, les cinq choix (Maladie, Empêchement, Erreur de date ou d'horaire, Rendez-vous plus nécessaire, Autre), le champ « Si vous avez choisi « Autre » : précisez le motif » et sa phrase d'aide, puis les deux boutons. |
| `appli-famille-annuler-sans-motif-telephone-390x844.png` | téléphone 390 × 844 | La même page après un envoi sans motif, à partir du titre : bloc « Un problème a été détecté » avec le lien « Choisissez le motif de l'annulation. », puis le rendez-vous de Jade Moreau (Violoncelle). |
| `appli-agent-annuler-motif-obligatoire-1280x900.png` | ordinateur 1280 × 900 | Page « Annuler le rendez-vous » du gestionnaire, après un envoi sans motif, à partir du titre : rendez-vous de Noé Petit, résumé de l'erreur, champ « Motif de l'annulation » obligatoire en erreur (« Indiquez le motif de l'annulation. ») avec sa phrase d'aide, « Prévenir la famille par e-mail », boutons. En bas, « Réservation de créneaux » et la version 0.7.0-rc3. |
| `appli-lecteur-agenda-tablette-paysage-1280x800.png` | tablette 1280 × 800, paysage | Agenda d'Inès Lambert vu par le compte « Lecteur », semaine du 7 décembre 2026, grille amenée sur le mardi matin : bouton « Nouveau rendez-vous », créneaux libres de 15 minutes marqués « Libre », rendez-vous de Jade Moreau (Violoncelle) à 10:00. À gauche, la phrase du menu : « Consultation, et saisie d'un rendez-vous sur un créneau libre. » |
| `appli-lecteur-saisie-agenda-consulte-tablette-portrait-800x1280.png` | tablette 800 × 1280, portrait | Page « Nouveau rendez-vous » ouverte en touchant le créneau libre de 09:30 dans l'agenda précédent, à partir du titre : message « Vous consultez l'agenda d'Inès Lambert : vous pouvez y enregistrer un rendez-vous sur un créneau libre… », Inès Lambert choisie, mardi 8 décembre, créneau 09:30 coché, puis les champs de l'élève. |

## Sources

Les scripts qui ont produit ces captures et l'aperçu (préparation des deux rendez-vous fictifs, connexion des comptes
de démonstration, conversion en WebP, construction de l'aperçu, vérification avec axe-core) sont gardés avec les
comptes rendus de la version 0.7.0-rc3, hors du dépôt. Version de l'application au moment des captures : 0.7.0-rc3.
