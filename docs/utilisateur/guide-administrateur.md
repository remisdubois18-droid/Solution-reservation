# Guide de l'administrateur

> Pour le **responsable fonctionnel** de l'application (titulaire du rôle Administrateur). Il explique comment mettre
> le service en route, puis le faire vivre. Aucune compétence technique n'est nécessaire ; les opérations sur le
> serveur sont l'affaire de la DSI ([guides d'exploitation](../exploitation/installation.md)). Exigences : EF-10 à
> EF-22.

## Votre rôle

L'administrateur a **tous les droits** : comptes et rôles, professeurs, plannings, paramètres, listes, intégration
dans un autre site, suivi des e-mails, journal de sécurité, rapports et export complet. C'est une grande responsabilité,
car l'application contient des données de mineurs. Les règles à retenir :

- Ne partagez jamais votre compte. Chaque personne a le sien.
- Accordez le **strict nécessaire** : mieux vaut un droit de moins qu'un droit de trop.
- Désactivez sans attendre le compte d'une personne qui quitte le service.
- Prévenez la DSI, le RSSI et le délégué à la protection des données (DPO) au moindre doute
  ([incident.md](../exploitation/incident.md)).

## 1. Mise en route : la liste de contrôle

Avant d'ouvrir le service au public, faites ces huit étapes **dans cet ordre**.

| # | Étape | Où | Fait ? |
|---|---|---|---|
| 1 | Vous connecter et activer la double authentification | Page de connexion | ☐ |
| 2 | Régler les paramètres du site | Administration → **Paramètres** | ☐ |
| 3 | Remplir les listes d'instruments et de classes | Administration → **Instruments et classes** | ☐ |
| 4 | Ajouter les professeurs | Administration → **Professeurs** | ☐ |
| 5 | Saisir les disponibilités de chaque professeur | Administration → **Professeurs** → « Gérer ses disponibilités » (ou menu **Disponibilités**) | ☐ |
| 6 | Créer les comptes des agents | Administration → **Comptes** | ☐ |
| 7 | Placer la réservation sur le site de la ville | Administration → **Intégration** | ☐ |
| 8 | Faire un essai complet (réserver, recevoir l'e-mail, déplacer, annuler) | Site public | ☐ |

### 1.1 Se connecter pour la première fois

La DSI crée votre compte. Allez sur **[adresse du site]/gestion/**, saisissez votre e-mail et votre mot de passe,
puis **activez la double authentification** : installez une application d'authentification sur votre téléphone
(par exemple FreeOTP ou Aegis), scannez le code QR affiché, saisissez le code à six chiffres. Conservez votre
téléphone : sans lui, vous ne pouvez plus vous connecter (un autre administrateur peut alors réinitialiser votre
double authentification ; s'il n'y en a pas, la DSI peut le faire).

> **Conseil** : créez dès le départ **un second compte administrateur** (par exemple pour un suppléant désigné par
> la direction). Le projet est exposé au risque d'un seul administrateur, sans suppléant : un second compte évite une
> impasse en cas d'absence ou de perte du téléphone.

### 1.2 Paramètres du site

Administration → **Paramètres**.

| Paramètre | Quoi mettre | Conseil |
|---|---|---|
| Nom de l'établissement, nom du service | « Conservatoire de Montluçon », « Accompagnement musical » | Affichés aux familles et dans les e-mails. |
| Adresse e-mail et téléphone de contact | Ceux du secrétariat | Proposés aux familles pour toute question. |
| Réservations ouvertes à l'avance (jours) | 180 (de 1 à 730) | Jusqu'à quand une famille peut réserver. |
| Rendez-vous à venir par adresse e-mail | 0 (sans limite) | **Laissez 0** : une famille peut avoir plusieurs enfants. |
| Délai limite de modification par la famille (heures) | 0 = jusqu'au dernier moment | Par exemple 24 pour empêcher les annulations de dernière minute. |
| Rappel avant le rendez-vous (heures) | 24 (0 = aucun rappel) | Une réservation trop tardive pour son rappel reçoit seulement sa confirmation. |
| Conservation des données personnelles (mois) | 12 | **À valider avec le DPO.** Passé ce délai, noms, e-mails et téléphones sont effacés ; les statistiques anonymes restent. |
| Conservation des journaux (mois) | 12 | À valider avec le DPO. |
| Sites autorisés à intégrer la réservation | Voir §6 | Une adresse par ligne, en https. |
| Mentions d'information sur les données personnelles | Texte validé par le DPO | Vide = texte standard. Paragraphes séparés par une ligne vide. |

Cliquez sur **« Enregistrer les paramètres »**. Les changements sont immédiats.

### 1.3 Instruments et classes

Administration → **Instruments et classes**. Ce sont les choix proposés dans le formulaire de réservation.

- **Ajouter** : saisissez le libellé (« Violon ») dans la liste voulue, puis **« Ajouter »**.
- **Monter / Descendre** : change l'ordre d'affichage.
- **Modifier** : corrige le libellé.
- **Désactiver** : retire la valeur du formulaire sans toucher aux rendez-vous existants (préférable à la suppression).
- **Supprimer** : possible seulement pour une valeur **jamais utilisée**.

### 1.4 Les professeurs

Administration → **Professeurs** → **Ajouter un professeur**. Trois groupes de champs :

- **Identité** : nom affiché (« Alice Martin », tel que les familles le voient) et discipline (« Violon »).
- **Rendez-vous et affichage** : **durée par défaut** d'un rendez-vous (de 5 à 240 minutes ; c'est aussi la durée des
  créneaux proposés), **couleur** dans l'agenda (assez foncée pour que le texte blanc reste lisible), ordre
  d'affichage, et la case **« Proposé aux familles pour la réservation »**.
- **Notifications** : adresse e-mail de notification (sans adresse, aucun e-mail n'est envoyé au professeur), « Un
  e-mail à chaque rendez-vous pris, déplacé ou annulé », « Un récapitulatif quotidien » et son heure.

**Passer de 1 à plusieurs professeurs** ne demande rien d'autre que d'ajouter ces fiches (EF-21).

Un professeur qui a des rendez-vous ou des comptes associés **ne peut pas être supprimé** : décochez « Proposé aux
familles » pour ne plus le proposer (ses rendez-vous restent). Il n'est supprimable que s'il n'a ni rendez-vous ni
compte.

### 1.5 Les disponibilités

Pour chaque professeur : bouton **« Gérer ses disponibilités »** (ou menu **Disponibilités**). Voir le
[guide du professeur, §8](guide-professeur.md#8-vos-disponibilités) pour le détail : horaires de la semaine, ouvertures
ponctuelles, fermetures. Contrôlez ensuite en bas de page les **créneaux libres des 4 prochaines semaines** : c'est ce
que verront les familles. Un professeur sans horaire n'a aucun créneau.

### 1.6 Les comptes des agents

Voir §2.

### 1.7 L'intégration dans le site de la ville

Voir §6.

### 1.8 L'essai complet

1. Ouvrez la page publique dans une fenêtre de navigation privée, sur ordinateur **et** sur téléphone.
2. Réservez un créneau avec **votre propre adresse e-mail**.
3. Vérifiez l'e-mail de confirmation (arrivée en boîte de réception, pas en spams), le lien personnel, le rendez-vous
   dans l'agenda.
4. Déplacez-le, puis annulez-le avec le lien.
5. Vérifiez **Administration → E-mails** : aucun échec.
6. Si l'e-mail n'arrive pas : contactez la DSI (relais d'envoi, SPF/DKIM/DMARC).

## 2. Les comptes des agents

Administration → **Comptes**.

### 2.1 Les rôles

| Rôle | Ce que la personne peut faire |
|---|---|
| **Lecteur** | Consulter, dans son périmètre. Ne modifie rien. |
| **Professeur** | Arrive sur son agenda. Gère ses rendez-vous. Voit les autres agendas en lecture seule, sauf ceux qu'on lui confie en plus. |
| **Gestionnaire** | Gère les rendez-vous et les plannings de tous les professeurs de son périmètre. Peut composer des rapports. |
| **Administrateur** | Tous les droits, y compris cette partie. |

### 2.2 Les habilitations

- **Coordonnées des familles** (e-mail, téléphone) — un droit **distinct** du droit de voir l'agenda :
  *Aucune coordonnée* · *Coordonnées des rendez-vous qu'il gère* · *Toutes les coordonnées de son périmètre*.
  Accordez le plus petit niveau qui suffit.
- **Périmètre** (pour un lecteur ou un gestionnaire) : « Tous les professeurs », ou une sélection de professeurs.
- **Professeurs gérés en plus** (pour un professeur) : agendas de collègues dont il peut aussi gérer les rendez-vous.
- **Professeur associé** : obligatoire pour un compte Professeur (c'est l'agenda sur lequel la personne arrive).

### 2.3 Créer un compte

1. **Créer un compte**.
2. Saisissez l'**e-mail** (c'est l'identifiant de connexion) et le **nom complet**.
3. Choisissez le **rôle**, le professeur associé (rôle Professeur), le **périmètre** et les habilitations.
4. **« Créer le compte et envoyer l'invitation »**. La personne reçoit un e-mail pour choisir son mot de passe, puis
   configure sa double authentification à sa première connexion.

Tant qu'elle n'a pas répondu, le compte affiche **« Invitation en attente »**.

### 2.4 Les opérations sur un compte (fiche du compte)

| Besoin | Bouton |
|---|---|
| La personne n'a pas reçu son invitation | **Renvoyer l'invitation** |
| Mot de passe oublié | **Envoyer un lien de réinitialisation du mot de passe** (vous ne voyez jamais le mot de passe) |
| Téléphone perdu ou changé | **Réinitialiser la double authentification** (confirmation demandée) |
| Compte verrouillé après des échecs | **Débloquer le compte** |
| Départ, absence prolongée, soupçon d'usage frauduleux | **Désactiver le compte** (rien n'est supprimé ; vous pouvez le réactiver) |
| Modifier le rôle ou les droits | Modifier la fiche puis **« Enregistrer les modifications »** |

Pour votre **propre** compte, vous ne pouvez ni le désactiver, ni réinitialiser votre double authentification, ni
vous retirer le rôle d'administrateur : cela évite de vous enfermer dehors.

> **Vérifiez toujours l'identité** de la personne qui demande une réinitialisation (rappel au numéro connu, demande
> écrite de la direction). Ces opérations donnent accès à des données de mineurs.

### 2.5 Revue périodique des comptes

Tous les trimestres, parcourez la liste : personnes parties, rôles trop larges, coordonnées accordées sans besoin,
comptes jamais activés (« Invitation en attente » depuis longtemps). Désactivez ou corrigez. Notez la date de la
revue.

## 3. Suivre les e-mails

Administration → **E-mails**. Les e-mails passent par une file d'attente : une panne du relais d'envoi **ne fait jamais
perdre une réservation**, les messages partent dès que le service est rétabli.

- La page d'accueil de l'administration affiche **« E-mails en attente d'envoi »** (dont ceux en retard de plus de
  15 minutes) et **« E-mails en échec »**.
- Ouvrez un message pour en voir le détail. **« Renvoyer »** le remet dans la file (il partira dans la minute) ;
  **« Annuler »** l'abandonne.
- Des messages en retard en grand nombre signalent une panne du relais : prévenez la DSI.
- Un échec isolé vient souvent d'une adresse erronée : corrigez-la dans le rendez-vous avant de renvoyer.

## 4. Le journal de sécurité

Administration → **Journal de sécurité**. Il liste, du plus récent au plus ancien, les connexions et leurs échecs,
les changements de droits, les créations de comptes, les téléchargements d'export, etc. : date et heure, événement,
compte concerné, adresse IP, détails. Filtrez par type d'événement.

À consulter **une fois par semaine** et à chaque doute. Signaux à prendre au sérieux : nombreux échecs de connexion
sur un compte ou depuis une même adresse, connexion à une heure inhabituelle, compte créé ou droits modifiés sans
que vous l'ayez demandé. Dans ce cas : désactivez le compte concerné et suivez la
[procédure d'incident](../exploitation/incident.md). Le journal est conservé selon la durée réglée dans les
paramètres, puis effacé automatiquement.

## 4 bis. Réservations parasites : annulation en masse et liste de blocage

**Annulation en masse** (Réservations → « Annulation en masse ») : comme pour les gestionnaires, voir le
[guide du gestionnaire](guide-gestionnaire.md#réservations-parasites--annuler-en-masse). L'opération est inscrite au
journal de sécurité (« Annulation en masse ») avec son numéro et le nombre de rendez-vous annulés. Vous pouvez ouvrir
le résultat de toutes les opérations, y compris celles des gestionnaires (le numéro figure dans le journal et dans
l'historique des rendez-vous) : `/gestion/reservations/annulation-en-masse/<numéro>/`.

**Liste de blocage** (Administration → **Liste de blocage**) : adresses e-mail et domaines qui ne peuvent plus servir
à une **nouvelle** réservation en ligne, ni au **déplacement** d'un rendez-vous par le lien personnel.

- **Ajouter** : choisissez « Adresse e-mail » ou « Domaine ». Une adresse bloque aussi ses variantes avec « + »
  (`nom+1@exemple.fr`) ; un domaine bloque aussi ses sous-domaines (`mail.exemple.fr`). Bloquer une **messagerie grand
  public** (gmail.com, orange.fr, laposte.net…) demande une confirmation : cela empêcherait de nombreuses familles de
  réserver.
- **Depuis une annulation en masse** : sur la page de résultat, **« Bloquer ces adresses ou ce domaine »** propose les
  adresses (cochées) et les domaines (cochés, sauf messageries grand public) des rendez-vous annulés.
- **Retirer** une entrée : bouton « Retirer », après confirmation.
- Ce que voit la famille : seulement **« Réservation impossible en ligne pour le moment — contactez le
  conservatoire »** (ou « Modification impossible en ligne » pour un déplacement). Rien n'indique que l'adresse est
  bloquée. Un agent peut toujours **saisir le rendez-vous** pour cette famille, et une famille peut toujours **annuler**
  son rendez-vous par son lien.
- Chaque ajout, retrait et refus est inscrit au journal de sécurité (le numéro de la règle, jamais l'adresse saisie).
- Les adresses ne sont affichées en clair qu'aux administrateurs qui ont accès à **toutes** les coordonnées ; pour les
  autres, elles sont masquées (`je…@exemple.fr`).
- Les entrées restent jusqu'à ce que vous les retiriez : revoyez la liste chaque trimestre (une adresse bloquée par
  erreur empêche une famille de réserver en ligne).

## 5. Rapports et export complet

Menu **Rapports** : rapports prêts à l'emploi, générateur (vous le partagez avec les gestionnaires), rapports
enregistrés. **Aucune coordonnée ni nom d'élève** dans les rapports : vous pouvez les montrer à la direction sans
risque.

**Export complet** (réversibilité, EF-22) : Rapports → **Export complet des données** → **Télécharger**. Le fichier
contient **tout** : noms d'élèves, e-mails, téléphones, historique, comptes (sans mots de passe). Il sert à changer
d'outil un jour ou à conserver une copie de sécurité à la demande. **Précautions** : stockez-le dans un emplacement
protégé, ne l'envoyez jamais par e-mail non chiffré, supprimez-le quand il ne sert plus. Chaque téléchargement est
inscrit dans le journal de sécurité. (L'export complet **ne remplace pas** les sauvegardes de la DSI.)

## 6. Afficher la réservation sur le site de la ville

Administration → **Intégration**. La réservation fonctionne en page autonome (un simple lien suffit) ou **dans une
page de votre site**.

1. Dans **Paramètres → Sites autorisés à intégrer la réservation**, ajoutez l'adresse du site qui affichera la
   réservation, **une adresse par ligne**, en https, sans chemin ni joker : `https://www.exemple.fr`. Enregistrez.
2. Dans **Intégration**, cliquez sur **« Copier le code »**.
3. Collez-le dans une page de votre site, à l'endroit voulu (WordPress : bloc « HTML personnalisé » ; Drupal,
   Joomla : un bloc ou une page en code HTML). La deuxième ligne (le script) est facultative : elle ajuste la hauteur
   du cadre pour éviter une double barre de défilement.
4. Enregistrez la page et ouvrez-la : la réservation doit s'afficher dans le cadre.

Sur un site **non autorisé**, le cadre reste vide : c'est voulu, pour qu'on ne puisse pas copier votre réservation sur
un site malveillant. Si vous changez l'adresse de votre site (par exemple `www` ajouté ou retiré), mettez la liste à
jour.

## 7. Données personnelles : ce que fait l'application, ce qui vous incombe

**Ce que l'application fait seule** (chaque nuit) : à l'échéance de la durée de conservation réglée dans les
paramètres, elle **efface les noms, e-mails et téléphones** des rendez-vous terminés, ainsi que les liens personnels
et les e-mails liés ; elle supprime les anciens journaux. Les **statistiques anonymes** (nombre de rendez-vous par
période, instrument, classe, présence) restent disponibles dans les rapports.

**Ce qui vous incombe** (avec le DPO) :

- faire valider les **durées de conservation** (12 mois par défaut) et les **mentions d'information** ;
- tenir à jour le **registre des traitements** ([modèle fourni](../securite/registre-rgpd.md)) ;
- répondre aux **demandes des personnes** : accès, rectification, effacement. La **rectification** se fait en
  modifiant le rendez-vous. L'**accès** : une famille peut consulter son rendez-vous avec son lien ; pour un export
  de ses données, voir avec le DPO. Pour un **effacement avant l'échéance**, transmettez la demande au DPO et à
  l'exploitant (DSI) : cette version n'a pas de bouton d'effacement individuel (évolution à prévoir) ;
- **ne pas conserver** de copies des données en dehors de l'application (exports, captures d'écran, tableurs).

Une **violation de données** (compte piraté, fichier envoyé à la mauvaise personne, perte d'un appareil) doit être
signalée **immédiatement** au DPO et au RSSI : la collectivité a 72 heures pour notifier la CNIL
([incident.md, §6](../exploitation/incident.md)).

### 7.1 Effacer les données d'une famille à sa demande (droit à l'effacement)

L'anonymisation automatique efface les données après la durée de conservation réglée dans les paramètres (12 mois par défaut). Une famille peut demander
l'effacement **plus tôt**. Après avoir vérifié son identité et prévenu le DPO, un administrateur système lance sur le serveur :

```
sudo resco-manage erase_personal_data --reference ABCD2345
sudo resco-manage erase_personal_data --email famille@exemple.fr
```

- `--reference` : un seul rendez-vous ; `--email` : tous les rendez-vous de cette adresse.
- Un rendez-vous **encore à venir** est refusé, sauf avec `--cancel-future` : il est alors annulé **sans e-mail** (l'adresse
  va disparaître) avant d'être rendu anonyme.
- Nom, prénom, e-mail et téléphone sont remplacés ; l'instrument et la classe ne sont conservés que s'ils figurent dans
  vos listes officielles. L'historique, les liens personnels et les e-mails en attente sont aussi nettoyés.
- Les **sauvegardes** déjà faites contiennent encore les données jusqu'à leur expiration (au plus 35 jours) : dites-le à la
  famille. Notez la demande dans le registre des exercices de droits.

## 8. Calendrier de vos tâches

| Quand | Quoi |
|---|---|
| Chaque semaine | Journal de sécurité ; page d'accueil de l'administration (e-mails en échec, comptes verrouillés). |
| À chaque arrivée ou départ d'un agent | Créer ou désactiver son compte. |
| À chaque rentrée / changement de planning | Horaires, ouvertures, fermetures des professeurs ; instruments et classes. |
| Chaque trimestre | Revue des comptes et des habilitations ; revue de la liste de blocage ; vérifier avec la DSI que l'exercice de restauration a été fait. |
| Chaque année | Relecture des mentions d'information, de la durée de conservation et du registre avec le DPO ; mise à jour de la liste des sites autorisés. |
