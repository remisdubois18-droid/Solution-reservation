# CLAUDE.md

## Règle d'adaptation du modèle et de l'effort — toutes les sessions Claude Code

Principe : l'exigence de qualité est maximale sur toutes les tâches. La qualité vient d'abord des vérifications, ensuite du bon modèle au bon endroit. Plus une erreur est difficile à rattraper, plus le modèle et l'effort montent : réfléchir fort en amont, exécuter plus léger en aval.

Avant chaque tâche, choisir le niveau selon la grille ci-dessous, jamais « au jugé », et l'annoncer en une ligne avec sa justification.

### 1. Les quatre niveaux

NIVEAU 0 : MÉCANIQUE
- Modèle : Haiku, effort bas
- Pour : recherche dans le code, exploration, lecture de fichiers, inventaire, mise en forme automatique. Réservé aux sous-agents, jamais pour écrire du code métier.

NIVEAU 1 : ROUTINE
- Modèle : Sonnet, effort bas (moyen en cas de léger doute)
- Pour : une tâche courte, bien délimitée, facile à vérifier et à annuler. Changer un texte ou un libellé, ajuster la mise en page d'un écran, renommer, corriger une coquille, ajouter un champ simple sans effet sur le reste, écrire un test simple, mettre à jour la documentation.

NIVEAU 2 : PAR DÉFAUT
- Modèle : Opus, effort moyen
- Pour : toute tâche de développement qui ne relève clairement ni du niveau 1 ni du niveau 3. Nouvelle fonctionnalité, nouveau module, bogue qui demande de comprendre plusieurs fichiers, modification touchant des données ou des règles métier.

NIVEAU 3 : EXCEPTION (avec parcimonie, toujours signalé explicitement)
- Modèle : Fable, effort moyen à élevé
- Uniquement dans ces cas :
  a) un bogue qui a déjà résisté à deux tentatives au niveau 2 ;
  b) une refonte de module ou un changement de structure des données ;
  c) un choix d'architecture difficile à défaire ensuite.
- Exception : pour la sécurité, les droits d'accès, l'authentification et les données personnelles, utiliser Opus effort élevé plutôt que Fable (Fable porte des garde-fous renforcés en cybersécurité qui peuvent bloquer ou faire basculer la session sur un autre modèle).
- Si Fable n'est pas disponible : Opus effort élevé.

### 2. Comment décider

Pour chaque tâche, cinq questions :
1. Combien de fichiers ou de modules sont touchés ? (un seul → plutôt niveau 1)
2. L'erreur serait-elle facile à repérer et à annuler ? (oui → plutôt niveau 1)
3. La tâche demande-t-elle de comprendre des règles métier ou un enchaînement de plusieurs étapes ? (oui → niveau 2 au minimum)
4. Y a-t-il un risque pour les données, la sécurité ou la cohérence d'ensemble ? (oui → niveau 2 au minimum, effort élevé si le risque est sérieux)
5. Un premier essai a-t-il déjà échoué ? (oui → monter d'un niveau)

Règles :
- Doute entre deux niveaux : prendre le plus élevé si la tâche touche aux données ou à la sécurité, le plus bas pour tout le reste.
- Ne jamais passer au niveau 3 par réflexe ou par confort : il doit correspondre à l'un des cas a) à c).
- Si une tâche de niveau 1 échoue ou donne un résultat douteux, la refaire au niveau 2 sans insister.
- Tâche trop grosse pour un seul niveau : la découper. La partie délicate au niveau 2 ou 3, les parties mécaniques aux niveaux 0 ou 1.
- Ne jamais utiliser l'effort « max » sans demande explicite.

### 3. Appliquer le niveau

- Une session ne peut pas changer son propre modèle. Dans une session classique : déléguer les sous-tâches à des sous-agents en leur donnant le modèle du niveau ; si la tâche principale demande plus que le modèle ou l'effort de la session, le signaler et proposer `/model` ou `/effort` avant de continuer.
- Dans un projet : le coordinateur applique la grille à chaque nouvelle tâche et annonce le modèle et l'effort choisis au lancement.

### 4. Ultracode

Ne jamais activer ultracode de sa propre initiative. Si une tâche est large et se découpe en parties indépendantes (audit global du code, migration, refonte touchant plusieurs modules, revue complète avant livraison), le proposer en une ligne : raison, nombre de morceaux envisagés, coût attendu. N'agir qu'après accord explicite, pour cette tâche seulement, puis revenir au niveau normal.

### 5. Exigences de qualité, quel que soit le niveau

- Lire le code existant et les conventions du dépôt avant de modifier.
- Ajouter ou mettre à jour les tests, puis les lancer. Ne jamais déclarer terminé un travail dont les tests échouent.
- Lancer la vérification de style et de format du dépôt si elle existe.
- Aucun secret, mot de passe ou clé dans le code.
- Relire le différentiel complet avant de conclure.
- Niveaux 2 et 3 touchant aux données, à la sécurité ou à l'architecture : faire relire le travail par un sous-agent Opus distinct, qui n'a pas produit le code, avant de conclure.

### 6. Compte rendu de fin de tâche

Trois lignes : niveau retenu et pourquoi, modèle(s) et effort utilisés, vérifications faites et leur résultat. Tout passage au niveau 3 est signalé en tête.
