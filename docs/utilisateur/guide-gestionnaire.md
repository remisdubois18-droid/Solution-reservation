# Guide du gestionnaire

> Pour les agents qui gèrent les rendez-vous de **plusieurs professeurs** (secrétariat, direction). Ce guide
> complète le [guide du professeur](guide-professeur.md), dont les écrans sont les mêmes : lisez-le d'abord. Ici, les
> différences et les tâches propres au gestionnaire (EF-11 à EF-15, EF-19).

## Ce qui change par rapport à un professeur

| | Professeur | Gestionnaire |
|---|---|---|
| Agendas qu'on **voit** | Tous, en lecture seule (sauf le sien et ceux qui lui sont confiés) | Ceux de son **périmètre** (voir ci-dessous) |
| Rendez-vous qu'on **gère** | Les siens, et ceux de collègues qu'on lui a confiés | **Tous ceux de son périmètre** |
| Disponibilités (horaires, fermetures) | Les siennes | Celles de tous les professeurs de son périmètre |
| Générateur de rapports | Rapports standard seulement | Rapports standard **et** générateur, rapports enregistrés |
| Page d'arrivée | Son agenda | L'agenda de son périmètre |
| Comptes, professeurs, paramètres | Non | Non (réservé à l'administrateur) |

**Votre périmètre** est la liste des professeurs que l'administrateur vous a attribués (ou « tous les
professeurs »). Vous ne voyez et ne gérez rien en dehors. Si un professeur manque, demandez à l'administrateur.

**Les coordonnées des familles** (e-mail, téléphone) sont un droit distinct. Selon ce que l'administrateur a
accordé, vous voyez : aucune coordonnée, celles des rendez-vous que vous gérez, ou toutes celles de votre périmètre.
Si vous voyez « Accès restreint », c'est normal. Ne demandez pas à un collègue de vous les communiquer en dehors du
site : c'est précisément ce que ce droit sépare.

## Tâches courantes

### Suivre l'activité

- **Agenda** : choisissez un professeur ou « Tous les professeurs », une semaine, éventuellement « Afficher les
  annulations ». Les rendez-vous simultanés de plusieurs professeurs s'affichent côte à côte.
- **Réservations** : le tableau de tous les rendez-vous de votre périmètre. Filtrez par **période**, **professeur**,
  **statut** ; **recherchez un élève** par son nom ; triez par date. Utile pour retrouver un rendez-vous quand une
  famille appelle.

### Prendre un rendez-vous pour une famille (par téléphone, au guichet)

1. **« Nouveau rendez-vous »**.
2. Choisissez le **professeur** et un **créneau libre** (seuls les créneaux libres sont proposés).
3. Renseignez l'élève : nom, prénom, instrument (dans la liste), e-mail et téléphone si la famille les donne.
4. Enregistrez. Si une adresse e-mail est saisie, la famille reçoit la confirmation avec son **lien personnel**.

### Déplacer, modifier, annuler

Ouvrez le rendez-vous (depuis l'agenda ou la liste), puis **« Déplacer »**, **« Modifier »** ou **« Annuler le
rendez-vous »**. La famille est prévenue par e-mail pour un déplacement ou une annulation. L'annulation est
définitive et libère le créneau. Chaque action est inscrite dans l'**historique** du rendez-vous (qui, quand, quoi).

Une réservation **« En attente de confirmation »** (confirmation par e-mail activée par l'administrateur) se déplace et
s'annule de la même façon, mais **personne n'est prévenu par e-mail** : l'adresse n'a pas encore été vérifiée et le
professeur n'a jamais été averti. La famille confirme ensuite le nouvel horaire depuis le même lien. Pour retrouver ces
réservations : liste « Réservations », filtre **Statut → « En attente de confirmation »**. La présence ne se note
qu'une fois la réservation confirmée.

Un rendez-vous **déjà commencé** dont la présence n'est pas renseignée (« À renseigner ») peut encore être annulé (par
exemple une famille qui avait prévenu par téléphone). La page propose alors d'abord **« Indiquer « Absent » »** si
l'élève n'est simplement pas venu, et la case **« Prévenir la famille par e-mail »** y est décochée : l'e-mail
d'annulation l'inviterait à choisir un autre créneau. Cochez-la si vous voulez quand même la prévenir.

Le professeur est prévenu par e-mail (s'il l'a demandé). Pour un déplacement **vers un autre professeur**, celui qui
perd le rendez-vous reçoit « Rendez-vous retiré de votre agenda » et l'autre « Nouveau rendez-vous dans votre agenda ».
Si vous corrigez aussitôt un déplacement fait par erreur, la famille et le professeur ne reçoivent qu'un e-mail, qui
cite l'horaire qu'ils connaissaient (ou « Rendez-vous maintenu » si vous avez remis l'horaire d'origine).

Si le site affiche **« Ce rendez-vous a été modifié entre-temps »**, c'est qu'un collègue ou la famille l'a modifié
pendant que votre page était ouverte : rien n'a été écrasé, vérifiez la version à jour puis recommencez.

### Réservations parasites : annuler en masse

Un robot ou une personne malveillante peut remplir des créneaux avec de fausses adresses. Plutôt que d'annuler les
rendez-vous un par un : **Réservations → « Annulation en masse »** (gestionnaires et administrateurs seulement ;
uniquement les professeurs de votre périmètre).

1. **Recherchez** avec un ou plusieurs critères, qui se combinent : **adresse e-mail exacte**, **domaine** de l'adresse
   (par exemple `exemple.fr`, sous-domaines compris), **période de réservation** (date à laquelle le rendez-vous a été
   pris), **période du rendez-vous**, **professeur**, **origine** (en ligne ou saisi par un agent). Au moins un critère
   parmi l'adresse, le domaine, les périodes et le professeur est demandé. La recherche par adresse ou par domaine
   n'est proposée que si vous avez accès aux coordonnées.
2. La liste affiche le **nombre** de rendez-vous trouvés (500 au plus à la fois : au-delà, affinez les critères).
   Tout est coché ; décochez ce qui ne doit pas être annulé (boutons **« Tout cocher »** / **« Tout décocher »**).
3. **« Vérifier la sélection avant d'annuler »** : le récapitulatif rappelle le **nombre exact** et les **critères**.
   Rien n'est encore annulé.
4. Choisissez le **motif** (obligatoire) et si les familles sont **prévenues par e-mail**. Pour des **réservations
   frauduleuses**, laissez « Ne pas prévenir les familles » (choix par défaut) : les adresses sont souvent fausses ou
   usurpées, et le conservatoire ne doit pas envoyer d'e-mails à des inconnus. Les e-mails encore en attente pour ces
   rendez-vous (confirmation, rappel) sont annulés dans tous les cas.
5. **« Annuler ces N rendez-vous »**. Les créneaux redeviennent libres, les liens personnels ne fonctionnent plus,
   chaque rendez-vous garde la trace de l'opération dans son historique (« Annulation en masse n° … »). Chaque
   professeur concerné reçoit **un seul** e-mail récapitulatif (s'il a demandé à être prévenu).

Un double clic ou un rechargement de la page ne relance rien : la page de résultat de l'opération s'affiche. Un rendez-vous
modifié entre-temps (déplacé par la famille hors des critères, déjà annulé, déjà commencé) n'est pas annulé : il est
compté dans « Non annulés ». Pour **empêcher ces adresses de réserver à nouveau**, transmettez le numéro de l'opération
à l'administrateur : il peut les ajouter à la **liste de blocage** depuis la page de résultat.

### Noter la présence

Après le rendez-vous, ouvrez-le et choisissez **« Honoré »** ou **« Absent »**. Les rendez-vous passés non renseignés
apparaissent avec le statut **« À renseigner »** : parcourez-les régulièrement (filtre « Statut » de la liste) pour
garder des taux de présence fiables dans les rapports.

### Une famille a perdu son lien, ou l'a transmis à quelqu'un d'autre

Ouvrez le rendez-vous, rubrique **« Lien personnel de la famille »** :

- **« Révoquer le lien personnel »** : l'ancien lien (dans l'e-mail de confirmation) ne fonctionne plus. Cochez
  l'option d'envoi pour que la famille reçoive **un nouveau lien** par e-mail.
- Si le lien est déjà révoqué : **« Envoyer un nouveau lien »**.
- Un lien révoqué **sans** nouvel envoi le reste : un déplacement ou une annulation ne le recrée pas. La famille est
  prévenue sans lien (l'e-mail l'invite à contacter le conservatoire) ; une réservation en attente de confirmation ne
  reçoit rien. Envoyez un nouveau lien quand la situation est réglée.

Avant d'envoyer, assurez-vous de parler à la bonne personne (l'adresse e-mail du rendez-vous doit être la sienne).

### Une famille ne reçoit pas ses e-mails

Vérifiez l'adresse (corrigez-la si elle est fausse, avec le droit « coordonnées »), demandez de regarder dans les
indésirables, puis envoyez un nouveau lien. Une fois l'adresse corrigée, plus aucun e-mail en attente ne part vers
l'ancienne adresse : la nouvelle reçoit la confirmation et un nouveau lien. Pour une réservation **en attente de confirmation**, la correction de
l'adresse ou le nouveau lien envoie une nouvelle **demande de confirmation** ; si l'échéance est trop proche, annulez la
réservation en attente et saisissez le rendez-vous vous-même (une saisie par un agent est toujours confirmée). Si tous les e-mails sont concernés, prévenez l'administrateur : il voit la
file des e-mails (rubrique « E-mails » de l'administration).

### Créneaux prioritaires (élèves qui préparent un examen, par exemple)

Mêmes écrans que les professeurs (voir le guide du professeur, « Créneaux prioritaires dans l'agenda ») : vous
créez, modifiez et supprimez les ouvertures prioritaires des professeurs que vous gérez, depuis l'agenda ou la page
**Disponibilités**, et vous réglez pour chacune la date limite de remplacement (ou « Pas de remplacement »). En vue
**« Tous les professeurs »**, **« Ajouter une ouverture prioritaire »** vous demande d'abord le professeur. Passer la
réponse d'une famille à « Non » dans **« Modifier »** lui envoie un e-mail avec la date limite, si son rendez-vous
peut encore être remplacé. Dans la
liste **« Réservations »**, le filtre **« Créneaux prioritaires »** retrouve les rendez-vous « Oui », « Non », ou
« Non » encore remplaçables. Pour placer vous-même un élève prioritaire à la place d'un rendez-vous « Non » :
détail du rendez-vous, **« Remplacer par un élève prioritaire »**. Si la confirmation par e-mail est exigée, une
famille prioritaire qui réserve un créneau « Déjà réservé » fait une **demande** : rien n'est retiré à l'autre
famille avant sa confirmation (statut « Demande prioritaire à confirmer » dans la liste ; le détail du rendez-vous
visé la signale). De même, une réservation **en attente de confirmation** que vous déplacez ne peut pas prendre la
place d'un rendez-vous « Non » : attendez sa confirmation, ou choisissez un créneau libre. Ajouter ou supprimer une
ouverture prioritaire sur des horaires où des rendez-vous « Non » sont déjà pris prévient par e-mail les familles
dont la date limite est repoussée (ou qui redeviennent remplaçables), comme une modification.

**La réponse « Oui » n'est pas vérifiée** : une famille qui la donne prend la place d'un rendez-vous « Non » encore
remplaçable. Pour repérer un abus et y répondre (historique « Remplace le rendez-vous … » / « Remplacé par le
rendez-vous … », réponse corrigée, rendez-vous annulé puis l'autre élève replacé, « Pas de remplacement » pour une
ouverture, liste de blocage tenue par l'administrateur) : guide du professeur, « Créneaux prioritaires dans
l'agenda ».

### Modifier l'agenda directement

Mêmes écrans que les professeurs (voir le guide du professeur, « Modifier l'agenda directement ») : choisissez un
professeur dans l'agenda pour voir ses **créneaux libres** (« Libre ») et ses **heures fermées** (« Fermé »). Un clic
sur une heure vide, un créneau libre ou des heures fermées ouvre **« Que voulez-vous faire ? »** : ajouter un
rendez-vous (heure et professeur déjà choisis), fermer ou rouvrir un créneau, ajouter, modifier ou supprimer une
ouverture ponctuelle (ordinaire ou prioritaire), ajouter un créneau personnel. En vue **« Tous les professeurs »**, la
fenêtre vous demande d'abord le professeur (seulement ceux que vous gérez). Un lecteur ne voit aucune de ces
commandes. Les horaires de chaque semaine restent sur la page **Disponibilités** (« Plus d'actions » → « Horaires
habituels »).
Le **motif** d'une fermeture ou d'une ouverture n'est montré qu'aux agents qui gèrent cet agenda : les lecteurs et
les professeurs qui consultent un collègue lisent seulement « Fermé » ou « Ouverture ». Sur un jour fermé ou trop
lointain (au-delà de la date jusqu'à laquelle les réservations sont ouvertes), la fenêtre dit quoi faire d'abord.
Avant de rouvrir, l'aide sous chaque lien « Rouvrir » dit si les créneaux seront vraiment proposés aux familles (un
rendez-vous gardé, un créneau personnel qui bloque les réservations ou une autre fermeture peut encore les occuper).
Si vous ne gérez qu'un seul agenda, la fenêtre ouverte sur un autre professeur vous propose de choisir le moment dans
le vôtre.

### Créneaux personnels de l'agenda (réunion, concert, simple note)

Mêmes écrans que les professeurs (voir le guide du professeur, « Créneaux personnels dans l'agenda ») : depuis
l'agenda, **« Plus d'actions »** → **« Ajouter un créneau personnel »** dans l'agenda d'un professeur que vous gérez (choisissez le professeur
dans le formulaire), puis **« Modifier »** ou **« Supprimer »** depuis son détail. Il n'est vu que des agents qui ont
accès à cet agenda, **jamais des familles**. Avec **« Bloquer les réservations »** (cochée d'avance), ces heures ne
sont plus proposées aux familles ; les rendez-vous déjà pris restent en place (la page les liste et vous confirmez).
Pour placer quand même un rendez-vous sur ces heures (saisie ou déplacement), cochez la case de confirmation sous la
liste des créneaux. Un lecteur voit ces créneaux sans pouvoir les modifier. Dans **Disponibilités**, l'aperçu des
créneaux libres signale les jours où un créneau personnel bloque des heures, et le jour choisi donne ces heures avec
un lien vers le créneau : c'est souvent la raison d'une heure qui n'est pas proposée aux familles.

### Catégories, couleurs et rappels

Comme les professeurs (voir le guide du professeur, « Catégories, couleurs et rappels ») : **« Plus d'actions »** →
**« Catégories »** au-dessus de l'agenda pour créer, renommer, recolorer ou supprimer les catégories des agendas que vous gérez (les
catégories communes sont celles de l'administrateur) ; liste « Catégorie », case « Donner une couleur propre à cet
élément » et liste « Me prévenir » en ajoutant un créneau personnel ou une ouverture, ou par le bouton « Catégorie et
rappel » du détail. Vos rappels ne s'affichent que chez vous : cloche en haut de chaque page de l'espace agents
(pastille rouge du nombre de rappels à traiter) et fenêtre de rappel en bas à droite, avec « Ouvrir », « Rappeler
dans » (5 min, 15 min, 1 h) et « Ignorer » (voir le guide du professeur, « Vos rappels : la cloche et la fenêtre de
rappel »). Un rappel ouvert ou ignoré ne revient sur aucun de vos postes. Sur une tablette, **« Réduire »** replie la
fenêtre en une pastille qui ne cache plus l'agenda.


### Glisser, étirer, copier-coller, répéter

Comme les professeurs (voir le guide du professeur, « Glisser, étirer, copier-coller, répéter ») : dans l'agenda d'un
professeur que vous gérez, glissez une case vers un autre jour ou une autre heure, tirez le bas d'une case pour changer
sa fin, Ctrl+C puis Ctrl+V pour copier, clic droit pour « Déplacer… » ou « Dupliquer… ». Un rendez-vous ne bouge
jamais sans la fenêtre de confirmation, où la case « Prévenir la famille par e-mail » est cochée. Depuis la version
0.6.1, la durée d'un rendez-vous se change aussi en tirant le bas de sa case, ou par le bouton « Changer la durée » de
son détail : la fenêtre demande « Changer la durée du rendez-vous de Léa : 14:00 – 15:00 ? ». C'est refusé, avec un
message, si les heures ajoutées sont déjà occupées (autre rendez-vous, même en attente, demande prioritaire, créneau
personnel bloquant, fermeture). Après les heures d'ouverture du professeur, c'est permis, avec un avertissement. Dans la vue « Tous
les professeurs », la fenêtre s'ouvre toujours et vous y choisissez le professeur d'arrivée (seulement ceux que vous
gérez). Les boutons « Déplacer » et « Dupliquer » font la même chose au clavier. Créneaux personnels et ouvertures
peuvent être répétés chaque semaine jusqu'à une date ; on modifie ou supprime ensuite une date ou toute la série.

### Personnaliser l'affichage de votre agenda

Comme les professeurs (voir le guide du professeur, « Personnaliser l'affichage de votre agenda ») :
**« Plus d'actions »** → **« Personnaliser mon agenda »** au-dessus de l'agenda, ou menu **« Mon compte »**. Couleur des rendez-vous (couleur de
chaque professeur, ou une couleur par statut), couleur des autres cases, informations écrites dans les cases (le nom
du professeur, utile en vue « Tous les professeurs », peut rester ; la case n'est pas proposée à qui ne voit qu'un
agenda), heures et jours de la grille (avec des heures choisies, les créneaux libres et les heures fermées en dehors
ne sont pas dessinés dans la grille mais nommés sous le titre, avec « Afficher toutes les heures » ; la vue « Liste »
et le téléphone les montrent toujours), présentation à l'ouverture. « Enregistrer » vous ramène à l'agenda. Ces choix
ne valent que pour vous ; « Revenir à l'affichage d'origine… » les efface, après confirmation. La feuille imprimée
reste complète.

## Gérer les plannings des professeurs

Menu **« Disponibilités »**. Choisissez le professeur dans **« Planning du professeur »** puis **« Afficher ce
planning »**. Vous pouvez, pour chaque professeur de votre périmètre :

- fixer la **durée des rendez-vous** ;
- gérer ses **horaires de la semaine** ;
- ajouter des **ouvertures ponctuelles** ;
- ajouter des **fermetures**.

Une ouverture ponctuelle qui chevauche ou touche les horaires de la semaine du professeur (ou une autre ouverture du
même jour) suit leur découpage : si ses heures n'y tombent pas, le formulaire revient avec des heures ajustées à
vérifier puis à enregistrer. Même règle depuis l'agenda (ajouter, déplacer, étirer ou dupliquer une ouverture). Voir
le guide du professeur, §8, « Heures sur le découpage des rendez-vous ».

Un avertissement s'affiche si le professeur n'est pas proposé au public (« Ce professeur n'est pas proposé au public
pour le moment »).

### Absence d'un professeur : fermer et prévenir les familles

C'est la situation la plus délicate, car elle touche des familles réelles. Avancez dans cet ordre :

1. Planning du professeur → **« Ajouter une fermeture »**.
2. Saisissez la **période** (cochez « Journée entière » si besoin) et un **motif** si vous le souhaitez (il sera écrit
   dans l'e-mail aux familles ; sans motif, l'e-mail indique « Absence du professeur »).
3. **« Vérifier les rendez-vous concernés »**. **Rien n'est enregistré à ce stade.** Le site vous montre la liste des
   rendez-vous confirmés qui tombent pendant la fermeture (nom de l'élève, date, heure ; aucune coordonnée).
4. Choisissez :
   - **« Fermer sans toucher aux rendez-vous existants »** : les rendez-vous restent, personne n'est prévenu. À
     choisir si vous préférez appeler les familles ou reporter vous-même ;
   - **« Fermer ET annuler… en prévenant les familles par e-mail »** : annulation groupée ; chaque famille reçoit un
     e-mail avec un lien pour choisir un autre créneau. **Irréversible.**
5. **« Enregistrer la fermeture »**.

Si la liste a changé entre-temps (une famille a réservé ou annulé), le site vous le dit et n'enregistre rien tant que
vous n'avez pas revu la liste à jour.

Pour **supprimer** une fermeture (absence annulée), utilisez **« Supprimer la fermeture »** dans la liste. Les
rendez-vous déjà annulés ne sont pas rétablis.

## Rapports

Menu **« Rapports »**. Vous disposez de :

- **Vue d'ensemble** : chiffres de la période choisie (rendez-vous, présence, annulations), limités à votre
  périmètre ;
- **Rapports prêts à l'emploi** : par période, par professeur, par instrument, taux de présence,
  annulations ;
- **Générateur de rapports** (gestionnaire et administrateur) : composez un rapport en quatre étapes —
  *1. Que voulez-vous calculer ? 2. Sur quelle période ? 3. Quels rendez-vous retenir ? 4. Comment trier ?* —
  puis **« Afficher l'aperçu »**. Vous pouvez l'**exporter en CSV** (lisible par Excel et LibreOffice) ou
  l'**enregistrer** ;
- **Rapports enregistrés** : les vôtres et ceux que vos collègues ont partagés ; un rapport partagé affiche toujours
  les chiffres de **votre** périmètre.

Les rapports ne contiennent **jamais** de noms d'élèves ni de coordonnées. Les rendez-vous annulés ne sont comptés
que si vous choisissez le statut « Annulé » ou la mesure « Taux d'annulation ».

La classe n'est plus demandée : le rapport « Par classe » et le regroupement par classe n'existent plus. Un rapport
enregistré qui les utilisait s'ouvre encore, regroupé autrement, avec un message ; cliquez sur **« Mettre à jour ce
rapport »** pour ne plus le voir.

L'**export complet des données** est réservé à l'administrateur : il contient des données personnelles.

## Règles de bon usage

- Ne consultez que ce dont vous avez besoin pour votre travail. Les modifications sont inscrites dans l'historique
  des rendez-vous, et les actions sensibles dans le journal de sécurité.
- Ne transmettez jamais de coordonnées par messagerie non sécurisée.
- Fermez votre session en quittant votre poste.
- Un doute sur un accès, un message suspect, une donnée envoyée à la mauvaise personne ? **Prévenez
  immédiatement l'administrateur** : [nom, téléphone, adresse e-mail]. Il alertera le RSSI et le délégué à la
  protection des données si nécessaire.
