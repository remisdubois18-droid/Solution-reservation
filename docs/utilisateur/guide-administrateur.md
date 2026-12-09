# Guide de l'administrateur

> Pour le **responsable fonctionnel** de l'application (titulaire du rôle Administrateur). Il explique comment mettre
> le service en route, puis le faire vivre. Aucune compétence technique n'est nécessaire ; les opérations sur le
> serveur sont l'affaire de la DSI ([guides d'exploitation](../exploitation/installation.md)). Exigences : EF-10 à
> EF-22.
> La connexion des agents par l'**annuaire de la collectivité** (facultative, mise en service par la DSI) est
> expliquée au [§2.6](#26-les-comptes-reliés-à-lannuaire-de-la-collectivité-facultatif).

## Votre rôle

L'administrateur a **tous les droits** : comptes et rôles, professeurs, plannings, paramètres, listes, intégration
dans un autre site, suivi des e-mails, journal de sécurité, rapports et export complet. C'est une grande responsabilité,
car l'application contient des données de mineurs. Les règles à retenir :

- Ne partagez jamais votre compte. Chaque personne a le sien.
- Accordez le **strict nécessaire** : mieux vaut un droit de moins qu'un droit de trop.
- Désactivez sans attendre le compte d'une personne qui quitte le service, même si son compte est relié à
  l'annuaire de la collectivité (§2.6).
- Prévenez la DSI, le RSSI et le délégué à la protection des données (DPO) au moindre doute
  ([incident.md](../exploitation/incident.md)).

## 1. Mise en route : la liste de contrôle

Avant d'ouvrir le service au public, faites ces huit étapes **dans cet ordre**.

| # | Étape | Où | Fait ? |
|---|---|---|---|
| 1 | Vous connecter et activer la double authentification | Page de connexion | ☐ |
| 2 | Régler les paramètres du site | Administration → **Paramètres** | ☐ |
| 3 | Relire la liste des instruments | Administration → **Instruments** | ☐ |
| 4 | Ajouter les professeurs | Administration → **Professeurs** | ☐ |
| 5 | Saisir les disponibilités de chaque professeur | Administration → **Professeurs** → « Gérer ses disponibilités » (ou menu **Disponibilités**) | ☐ |
| 6 | Créer les comptes des agents | Administration → **Comptes** | ☐ |
| 7 | Placer la réservation sur le site de la ville | Administration → **Intégration** | ☐ |
| 8 | Faire un essai complet (réserver, recevoir l'e-mail, déplacer, annuler) | Site public | ☐ |

### 1.1 Se connecter pour la première fois

La DSI crée votre compte. Allez sur **[adresse du site]/gestion/**, saisissez votre e-mail et votre mot de passe,
puis **activez la double authentification** : installez une application d'authentification sur votre téléphone
(par exemple FreeOTP ou Aegis), scannez le code QR affiché, saisissez le code à six chiffres. Le compte créé par la
DSI sur le serveur permet cette première activation avec le seul mot de passe pendant 7 jours ; au-delà, la page vous
envoie un lien d'activation par e-mail. La page suivante affiche **vos 10 codes de secours**, une seule fois :
imprimez-les (bouton « Imprimer les codes » : l'impression ne contient que les codes) ou recopiez-les, et rangez-les à
part de votre téléphone (pour un administrateur, idéalement au coffre convenu avec la DSI). Chacun vous connecte une fois sans
téléphone. Sans téléphone ni code de secours, vous ne pouvez plus vous connecter (un autre administrateur peut alors
réinitialiser votre double authentification ; s'il n'y en a pas, la DSI peut le faire). Menu « Mon compte » en haut
à droite, puis « Mes codes de secours » : nombre de codes restants et génération de nouveaux codes (avec le code de
votre application).

Un compte administrateur est **toujours un compte local** (mot de passe propre à l'application), même si la
connexion par l'annuaire de la collectivité est mise en service : c'est le compte de secours quand l'annuaire est en
panne (§2.6).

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
| Rendez-vous à venir par adresse e-mail | 0 (sans limite) | **Laissez 0** : une famille peut avoir plusieurs enfants. Si vous fixez une limite, les variantes « prenom+lea@… » comptent avec « prenom@… », et deux demandes simultanées ne peuvent pas la dépasser. |
| Délai limite de modification par la famille (heures) | 0 = jusqu'au dernier moment | Par exemple 24 pour empêcher les annulations de dernière minute. |
| Rappel avant le rendez-vous (heures) | 24 (0 = aucun rappel) | Une réservation trop tardive pour son rappel reçoit seulement sa confirmation. |
| Conservation des données personnelles (mois) | 12 | **À valider avec le DPO.** Passé ce délai, noms, e-mails et téléphones sont effacés ; les statistiques anonymes restent. |
| Conservation des journaux (mois) | 12 | À valider avec le DPO. |
| Conservation du journal des consultations (mois) | 12 (de 1 à 60 ; vide = 12) | **À valider avec le DPO.** Durée pendant laquelle on garde la trace des agents qui ont consulté les coordonnées des familles (§7.3). |
| Conservation des adresses bloquées (mois) | 12 (de 1 à 120 ; vide = 12) | **À valider avec le DPO.** Une adresse e-mail de la liste de blocage en est retirée automatiquement après ce délai ; les domaines restent jusqu'à ce que vous les retiriez (§4 bis). |
| Contact du délégué à la protection des données, section « Information des personnes (RGPD) » | Adresse e-mail (ou postale) du DPO de la collectivité | Affiché sur la page « Confidentialité » (même si vous avez écrit vos propres mentions), sous le formulaire de réservation, sur la page de demande du lien personnel et en bas des e-mails aux familles. Une adresse e-mail devient un lien cliquable. Vide : la page invite à demander ses coordonnées au conservatoire. |
| Sites autorisés à intégrer la réservation | Voir §6 | Une adresse par ligne, en https. |
| Domaines autorisés pour les adresses de notification des professeurs, section « Information des personnes (RGPD) » | Vide (toutes les adresses acceptées) | **Facultatif.** Les e-mails aux professeurs citent le nom et l'instrument des élèves. Vide (choix retenu par défaut), toutes les adresses de notification sont acceptées, y compris une messagerie personnelle, et la page « Confidentialité » le dit aux familles. Si vous indiquez un domaine (par exemple `montlucon.fr`), seules les adresses qui s'y terminent (sous-domaines compris) reçoivent ces e-mails, et un professeur ne peut plus en choisir une autre dans « Mes notifications » ; une adresse déjà enregistrée hors de la liste ne reçoit plus rien : la section liste ces professeurs, avec un lien vers leur fiche. Tant que le réglage est vide, la section indique les domaines des adresses de notification enregistrées et leur nombre. |
| Mentions d'information sur les données personnelles | Texte validé par le DPO | Vide = texte standard (il reprend les durées réglées ici et celles de l'installation : sauvegardes, journal du serveur). Paragraphes séparés par une ligne vide. Avec votre propre texte, la page ajoute toujours à la suite une partie « Pour exercer vos droits » (lien personnel, coordonnées du conservatoire et du délégué) : inutile de la répéter. |
| Déclaration d'accessibilité, section du même nom | État « non conforme » tant qu'aucun audit n'a été fait | Après un audit : choisissez l'état qu'il donne, la date, collez les résultats (taux, contenus non accessibles, dérogations) et les adresses du schéma pluriannuel et du plan d'action de la collectivité. La page « Accessibilité » et la mention « Accessibilité : … » du pied de page suivent aussitôt. |
| Exiger la confirmation par e-mail des réservations en ligne | **Décoché** (par défaut) | À cocher si des réservations parasites (robots, fausses adresses) se répètent. Une réservation faite en ligne reste « En attente de confirmation » jusqu'à ce que la famille clique sur le lien reçu par e-mail : le créneau est bloqué, mais le professeur n'est prévenu (et le rendez-vous n'entre dans les rapports) qu'à la confirmation. Sans confirmation à temps, elle est annulée automatiquement. Les rendez-vous saisis par un agent ne sont jamais concernés. Voir §4 bis. |
| Créneaux prioritaires : délai de remplacement proposé (heures) | 48 (de 1 à 720 ; vide = 48) | Valeur proposée dans le formulaire d'une **ouverture prioritaire** : un élève prioritaire peut prendre la place d'un élève qui a répondu « Non » jusqu'à ce nombre d'heures avant le rendez-vous. Le professeur ou le gestionnaire la règle pour chaque ouverture (ou choisit « Pas de remplacement ») ; la changer ici ne modifie pas les ouvertures déjà enregistrées. |
| Délai de confirmation (minutes) | 30 (de 10 à 1440 ; vide = 30) | Temps laissé aux familles pour confirmer, jamais au-delà du début du rendez-vous. Plus long : moins de familles prises de court ; plus court : un créneau bloqué par un robot est libéré plus vite. |
| Déconnexion après inactivité (minutes), section « Sécurité de l'espace agents » | 30 (de 5 à 240 ; vide = 30) | Un agent qui n'utilise plus l'espace agents pendant ce délai est déconnecté automatiquement et lit « Votre session a expiré par inactivité ». Deux minutes avant, une fenêtre le prévient et lui propose « Rester connecté(e) » ; s'il était en train de remplir un formulaire, sa saisie lui est remise après sa reconnexion. À valider avec le RSSI ; plus court protège mieux un poste laissé ouvert, mais oblige à se reconnecter plus souvent. Une session ne dure jamais plus de 8 heures. Sans effet sur les familles et le site public. |
| Sessions simultanées par agent, section « Sécurité de l'espace agents » | 3 (de 1 à 10 ; vide = 3) | Nombre d'appareils sur lesquels un même agent peut être connecté en même temps. À la connexion de trop, la session la plus ancienne est fermée (l'agent n'est jamais empêché de se connecter). Chaque agent voit et ferme ses sessions depuis « Mon compte → Mes sessions » (en haut à droite). 1 = un seul poste à la fois ; à valider avec le RSSI. |

Cliquez sur **« Enregistrer les paramètres »**. Les changements sont immédiats.

### 1.3 Instruments

Administration → **Instruments**. Ce sont les choix de la liste déroulante « Instrument » du formulaire de
réservation, pour les familles comme pour les agents. La liste est déjà remplie à l'installation, dans cet ordre :
Flûte traversière, Hautbois, Basson, Saxophone, Clarinette, Trompette, Cor, Tuba, Trombone, Violon, Alto, Contrebasse,
Percussions, Art dramatique, Piano, Chant. Un instrument que vous aviez déjà ajouté n'est pas ajouté une seconde fois.

**Si vous aviez déjà une liste avant la mise à jour**, vos instruments gardent leur place et leur état, et les
nouveaux sont ajoutés à la fin. Relisez donc la liste une fois :

- réactivez ceux qui sont désactivés et que vous voulez proposer (**« Réactiver »**) : un instrument que vous aviez
  désactivé le reste, même s'il fait partie de la liste ci-dessus ;
- supprimez les doublons (par exemple « Flûte » à côté de « Flûte traversière ») ;
- remettez l'ordre voulu avec **« Monter »** et **« Descendre »**.

- **Ajouter** : saisissez le libellé (« Guitare ») sous la liste, puis **« Ajouter »**. Il apparaît à la fin. Un
  instrument déjà dans la liste n'est pas accepté une seconde fois, même écrit autrement (« Flute » à côté de
  « Flûte ») : pour changer son écriture, utilisez **« Modifier »** sur sa ligne.
- **Monter / Descendre** : change l'ordre d'affichage dans la liste déroulante.
- **Modifier** : corrige le libellé. Les rendez-vous déjà pris gardent l'ancien libellé.
- **Désactiver** : retire l'instrument du formulaire pour un temps (**« Réactiver »** le remet).
- **Supprimer** : retire l'instrument de la liste. S'il est déjà utilisé, les rendez-vous qui l'ont gardent leur
  libellé (fiche, rapports, exports) ; pour le proposer de nouveau, ajoutez-le avec le même libellé.

La colonne « Utilisation » compte aussi les rendez-vous où l'instrument est écrit autrement, par exemple saisi
librement autrefois sans accent ni majuscule (« flute » compte pour « Flûte ») : c'est le même instrument. Les pages
« Modifier » et « Supprimer » donnent alors les libellés tels qu'ils sont enregistrés dans ces rendez-vous.

Les rendez-vous ne changent jamais quand vous modifiez la liste. Si vous désactivez ou supprimez tous les
instruments, le champ redevient une zone de texte libre (la réservation reste possible).

La **classe** n'est plus demandée, ni aux familles, ni aux agents. Les classes saisies pour les anciens rendez-vous
restent dans leur historique et dans l'export complet des données.

### 1.4 Les professeurs

Administration → **Professeurs** → **Ajouter un professeur**. Quatre groupes de champs :

- **Identité** : nom affiché (« Alice Martin », tel que les familles le voient) et discipline (« Violon »).
- **Rendez-vous et affichage** : **durée par défaut** d'un rendez-vous (de 5 à 240 minutes ; c'est aussi la durée des
  créneaux proposés), **couleur** dans l'agenda (assez foncée pour que le texte blanc reste lisible), ordre
  d'affichage, et la case **« Proposé aux familles pour la réservation »**. À l'ajout, elle est **cochée** : le
  professeur apparaît tout de suite aux familles, mais sans aucun créneau tant que ses horaires ne sont pas ajoutés
  (badge « Aucun horaire » dans la liste des professeurs, rappel sur l'accueil de l'administration). Décochez-la pour
  le proposer plus tard : le bouton **« Proposer … aux familles »** est en haut de la page de ses disponibilités.
- **Compte de l'espace agents** (à l'ajout seulement) : **adresse e-mail professionnelle** du professeur
  (obligatoire), case **« Voir aussi les agendas de tous ses collègues »** (décochée : il ne voit que son agenda)
  et accès aux **coordonnées des familles** de ses rendez-vous. Le compte (rôle Professeur, relié à ce professeur) est
  créé en même temps et reçoit une **invitation** pour choisir son mot de passe : sans compte, le professeur ne peut
  ni confirmer, ni déplacer, ni annuler ses rendez-vous. Adresse déjà utilisée par un compte : ouvrez ce compte dans
  « Comptes » et donnez-lui le rôle Professeur.
- **Notifications** : adresse e-mail de notification (laissée vide à l'ajout : celle du compte est reprise, si elle
  est dans les domaines autorisés des paramètres ; vidée plus tard sur sa fiche, aucun e-mail n'est envoyé au
  professeur), « Un e-mail à chaque rendez-vous pris, déplacé ou annulé », « Un récapitulatif quotidien » et son
  heure. Aucun e-mail ne part vers une adresse hors des domaines autorisés, ni après le départ du professeur (son
  compte Professeur désactivé), même un e-mail resté en file après une panne : la fiche le signale, et la file des e-mails le marque
  « Plus à jour ». Un professeur sans compte Professeur reste prévenu, même si le compte d'un
  gestionnaire qui lui est rattaché est désactivé. Une adresse déjà enregistrée hors des domaines autorisés n'empêche
  pas d'enregistrer les autres champs de la fiche. Quand un professeur change lui-même son adresse, le journal de
  sécurité garde le domaine de la nouvelle adresse.

**Passer de 1 à plusieurs professeurs** ne demande rien d'autre que d'ajouter ces fiches (EF-21).

La liste signale **« Sans compte »** un professeur ajouté avant cette règle. Sa fiche propose alors **« Créer son
compte »** : le formulaire « Nouveau compte » s'ouvre, déjà rempli (rôle Professeur, ce professeur, son nom, son
agenda seulement et les coordonnées des familles de ses rendez-vous, comme à l'ajout).

La liste signale aussi **« Aucun horaire »** un professeur qui n'a ni horaire de la semaine en cours ou à venir, ni
ouverture ponctuelle à venir : aucun créneau n'est proposé pour lui (le badge mène à ses disponibilités). L'accueil de
l'administration compte les professeurs proposés aux familles sans aucun horaire, et la page de ses disponibilités le
dit en haut.

Un professeur qui a des rendez-vous **ne peut pas être supprimé** : décochez « Proposé aux familles » pour ne plus
le proposer (ses rendez-vous restent). **Professeur ajouté par erreur** (faute de frappe, doublon) : tant qu'il n'a
aucun rendez-vous et que son compte n'a jamais servi (invitation en attente, aucune connexion), sa fiche propose
**« Supprimer ce professeur et son compte… »** ; l'invitation déjà envoyée cesse de fonctionner, et le journal de
sécurité garde le nom et l'adresse du compte supprimé. Un compte qui a déjà servi ne part pas avec le professeur :
désactivez-le, puis supprimez-le si besoin depuis sa fiche (§2.4 bis). Si ce compte doit servir à autre chose, changez
son rôle ou retirez-lui ce professeur associé. Dans les deux cas, la fiche du professeur propose ensuite
**« Supprimer ce professeur… »**, tant qu'il n'a aucun rendez-vous.

### 1.5 Les disponibilités

Pour chaque professeur : bouton **« Gérer ses disponibilités »** (ou menu **Disponibilités**). Voir le
[guide du professeur, §8](guide-professeur.md#8-vos-disponibilités) pour le détail : horaires de la semaine, ouvertures
ponctuelles, fermetures. Contrôlez ensuite en bas de page les **créneaux libres des 4 prochaines semaines** : c'est ce
que verront les familles. Un professeur sans horaire n'a aucun créneau.

**Ouvertures prioritaires** (par exemple pour les élèves qui préparent un examen) : voir le guide du professeur, §8.
Elles se créent, se modifient et se suppriment aussi depuis l'agenda. Le texte « proposé en priorité aux… » est lu
par les familles : il ne doit jamais désigner une donnée sensible (santé, handicap…). La réponse des familles est une
donnée personnelle : elle figure dans l'extrait remis à une famille, et l'anonymisation comme l'effacement à la
demande l'effacent (registre des traitements à jour).

**Depuis l'agenda**, vous pouvez aussi tout faire : un clic sur une heure, un créneau libre ou des heures fermées ouvre
« Que voulez-vous faire ? » (ajouter un rendez-vous, fermer ou rouvrir un créneau, ajouter une ouverture ou un créneau
personnel) ; voir le [guide du professeur, §3](guide-professeur.md#3-lagenda). L'affichage de l'agenda (couleurs,
contenu des cases, heures et jours) se règle **par chaque agent pour lui-même** (« Personnaliser mon agenda ») : il
n'y a aucun réglage commun à faire pour vos collègues.

**Catégories communes.** Bouton **« Catégories »** au-dessus de l'agenda : vous seul créez, renommez, recolorez ou
supprimez les catégories **communes à tous les agendas** (« Concert », « Audition »…) ; chaque professeur, et chaque
agent qui gère son agenda, crée les catégories de cet agenda. Supprimer une catégorie remet ses éléments dans leur
catégorie de base (« Libre », « Personnel »…) : aucun élément n'est supprimé. Les agents en lecture seule ne créent
ni ne modifient aucune catégorie. Voir le [guide du professeur, « Catégories, couleurs et
rappels »](guide-professeur.md#catégories-couleurs-et-rappels).

**Rappels des agents.** Chaque agent qui gère un agenda voit une cloche en haut des pages de l'espace agents (pastille
rouge du nombre de rappels à traiter) et une fenêtre de rappel en bas à droite à l'heure de ses rappels ; les comptes
en lecture seule n'en ont pas. Ce que chacun fait de ses rappels (ouvert, ignoré, reporté) est gardé pour son compte
et supprimé avec lui. Voir le [guide du professeur, « Vos rappels : la cloche et la fenêtre de
rappel »](guide-professeur.md#vos-rappels--la-cloche-et-la-fenêtre-de-rappel).

**Glisser, étirer, copier-coller, répéter.** L'agenda se manipule aussi à la souris, comme Outlook : glisser une case,
tirer son bas, Ctrl+C / Ctrl+V, clic droit. Un rendez-vous ne bouge jamais sans la fenêtre de confirmation et sa case
« Prévenir la famille par e-mail » ; une fermeture déplacée n'annule aucun rendez-vous. Depuis la version 0.6.1, tirer
le bas d'un rendez-vous (ou le bouton « Changer la durée » de son détail) change sa durée, seulement si rien n'occupe
déjà les heures ajoutées. Le journal de sécurité garde chaque déplacement, chaque copie et chaque changement de durée
(« Durée d'un rendez-vous changée par un agent »). Voir le [guide du professeur, « Glisser, étirer, copier-coller,
répéter »](guide-professeur.md#glisser-étirer-copier-coller-répéter-comme-dans-outlook).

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
| **Professeur** | Arrive sur son agenda. Gère ses rendez-vous et ceux qu'on lui confie en plus. Ne voit les agendas de ses collègues (sans les modifier) que si « Voir aussi les agendas de tous ses collègues » est cochée ou s'ils sont cochés dans « Professeurs concernés ». |
| **Gestionnaire** | Gère les rendez-vous et les plannings de tous les professeurs de son périmètre. Peut composer des rapports. |
| **Administrateur** | Tous les droits, y compris cette partie. |

### 2.2 Les habilitations

- **Coordonnées des familles** (e-mail, téléphone) — un droit **distinct** du droit de voir l'agenda :
  *Aucune coordonnée* · *Coordonnées des rendez-vous qu'il gère* · *Toutes les coordonnées de son périmètre*.
  Accordez le plus petit niveau qui suffit.
- **Agendas accessibles** (lecteur, gestionnaire, professeur) : une case dont le libellé suit le rôle choisi
  (« Voir les agendas de tous les professeurs » pour un lecteur, « Gérer les agendas de tous les professeurs » pour un
  gestionnaire, « Voir aussi les agendas de tous ses collègues (consultation seule) » pour un professeur), ou, case
  décochée, une sélection dans « Professeurs concernés » (la liste disparaît quand la case est cochée). Pour un
  **professeur**, case décochée (conseillé, et valeur de départ) : il ne voit **que son agenda**, ceux qu'il gère en
  plus et ceux cochés dans la sélection (consultation seule) ; cochée : il voit aussi, sans les modifier, tous les
  agendas, donc les noms des élèves de ses collègues. Son propre agenda n'est pas proposé dans les listes : il le voit
  toujours.
- **Droits de départ d'un compte Professeur** : par « Ajouter un professeur » comme par le bouton « Créer son
  compte » de sa fiche, le compte part avec son agenda seulement et les coordonnées des familles de ses rendez-vous.
  Dans « Comptes → Nouveau compte », choisir le rôle Professeur règle aussi ces valeurs (tant que vous n'y avez pas
  touché).
- **Professeurs gérés en plus** (pour un professeur) : agendas de collègues dont il peut aussi gérer les rendez-vous.
- **Professeur associé** : obligatoire pour un compte Professeur (c'est l'agenda sur lequel la personne arrive).
  Facultatif pour les autres rôles : cet agenda est alors proposé en premier sur la page des disponibilités, et le
  professeur reste prévenu par e-mail des changements faits par ce compte. Exception : un compte Administrateur ou
  Gestionnaire qui utilise la même adresse que l'adresse de notification du professeur (par exemple une directrice
  qui enseigne, avec un seul compte) est la même personne : elle ne reçoit pas d'e-mail pour ses propres actions.

### 2.3 Créer un compte

1. **Créer un compte**.
2. Saisissez l'**e-mail** (c'est l'identifiant de connexion) et le **nom complet**.
3. Choisissez le **rôle**, le professeur associé (rôle Professeur), le **périmètre** et les habilitations.
4. **« Créer le compte et envoyer l'invitation »**. La personne reçoit un e-mail pour choisir son mot de passe, puis
   configure sa double authentification à sa première connexion.

Tant qu'elle n'a pas répondu, le compte affiche **« Invitation en attente »**.

Si la DSI a mis en service la connexion par l'annuaire, le formulaire montre en plus une rubrique **« Connexion »**
(« Mode de connexion », « Adresse dans l'annuaire ») et le bouton devient **« Créer le compte et envoyer
l'e-mail »**. Laissez « Compte local » pour un compte ordinaire ; pour un compte de l'annuaire, suivez le §2.6.

### 2.4 Les opérations sur un compte (fiche du compte)

| Besoin | Bouton |
|---|---|
| La personne n'a pas reçu son invitation | **Renvoyer l'invitation** (le nouveau lien remplace l'ancien, qui cesse de fonctionner) |
| L'adresse e-mail du compte était fausse | Corrigez-la dans le formulaire, puis **Enregistrer**. Les liens envoyés à l'ancienne adresse cessent de fonctionner, et une activation commencée avec l'un d'eux s'arrête. Si la personne n'a pas fini son activation, le message affiché dit sur quel bouton cliquer pour lui envoyer un lien à la nouvelle adresse |
| L'invitation ou le lien d'activation est parti à une mauvaise adresse, ou l'e-mail a été transféré | **Annuler l'invitation** (ou **Annuler le lien d'activation**) : le lien déjà envoyé ne fonctionne plus, et une activation commencée avec ce lien s'arrête (le téléphone ne peut plus être enregistré) ; vous pourrez en renvoyer un à tout moment. Si la personne qui a reçu l'e-mail par erreur a déjà fini l'activation (la fiche indique un téléphone enregistré), corrigez l'adresse si besoin, puis cliquez sur **Réinitialiser la double authentification** : ses sessions sont fermées et un nouveau lien part à l'adresse du compte |
| Compte local : la personne a choisi son mot de passe mais n'a pas enregistré son téléphone (ou n'a pas reçu l'e-mail après une réinitialisation) | **Envoyer le lien d'activation** (rubrique « Envoyer le lien d'activation du téléphone ») : elle y saisit son mot de passe, puis scanne le code QR. Elle peut aussi le demander elle-même : après son mot de passe, la page propose « M'envoyer le lien d'activation » |
| Compte de l'annuaire : la personne n'a pas activé son accès, ou son lien a expiré | **Renvoyer l'e-mail d'activation** |
| Mot de passe oublié | **Envoyer le lien de mot de passe** (rubrique « Envoyer un lien de réinitialisation du mot de passe » ; vous ne voyez jamais le mot de passe). Comptes locaux seulement : le mot de passe d'un compte de l'annuaire se règle avec la DSI |
| Nouveau téléphone, ou second téléphone de secours | Rien à faire : la personne (vous compris) le fait elle-même depuis **« Mon compte → Changer de téléphone »**, avec le code de son téléphone actuel ; ses codes de secours ne changent pas. Téléphone perdu : elle se connecte avec un code de secours, ouvre cette page et y saisit un autre code de secours |
| Téléphone perdu sans code de secours | **Réinitialiser la double authentification** (confirmation demandée). Supprime aussi ses codes de secours ; de nouveaux sont générés quand elle réactive son téléphone. Compte local : un e-mail « Enregistrez votre téléphone » part aussitôt ; la personne ouvre son lien, saisit son mot de passe et scanne le nouveau code QR (le mot de passe seul ne suffit pas : quelqu'un qui le connaîtrait ne peut pas enregistrer son propre téléphone). Téléphone seulement oublié ou en panne : la personne peut se connecter avec un code de secours, sans vous. La fiche indique combien de codes de secours il lui reste |
| Compte verrouillé après des échecs | **Débloquer le compte** (compte de l'annuaire : **un seul** nouvel essai de mot de passe, §2.6). Le verrouillage ne gêne pas la personne sur un navigateur où elle s'est déjà connectée (« appareil reconnu ») : il a pu être provoqué par quelqu'un d'autre ; regardez le journal (§4) |
| Faire passer un compte local à l'annuaire, ou corriger un rattachement | **Relier à l'annuaire** ou **Relier de nouveau à l'annuaire** (§2.6) |
| Compte de l'annuaire dont le mot de passe de session pose problème (expiré, pas d'ordinateur de la collectivité) | **Repasser en compte local** (§2.6) |
| Départ, absence prolongée, soupçon d'usage frauduleux | **Désactiver le compte** (rien n'est supprimé ; vous pouvez le réactiver). Un compte désactivé est gardé sans limite de durée |
| Compte désactivé qui ne servira plus jamais (départ définitif, doublon, compte créé par erreur) | **Supprimer définitivement ce compte** (§2.4 bis) : seulement pour un compte désactivé ; la suppression ne peut pas être annulée |
| Modifier le rôle ou les droits | Modifier la fiche puis **« Enregistrer les modifications »** |

**Code demandé pour les opérations les plus sensibles.** Si votre dernière double authentification date de plus de
5 minutes, l'application vous demande le code de votre application d'authentification avant de : créer un compte
administrateur ou un compte qui voit toutes les coordonnées (ou donner ces droits à un compte existant), changer
l'adresse e-mail d'un compte, réinitialiser la double authentification d'un agent, lui envoyer un lien (invitation
ou e-mail d'activation renvoyé, lien d'activation du téléphone, lien de réinitialisation du mot de passe), télécharger
l'export complet, supprimer définitivement un compte. Votre saisie est gardée : il suffit de taper le code et de
confirmer. Le code n'est plus demandé
pendant les 5 minutes qui suivent.

Pour votre **propre** compte, vous ne pouvez ni le désactiver, ni le supprimer, ni réinitialiser votre double
authentification, ni vous retirer le rôle d'administrateur : cela évite de vous enfermer dehors.

> **Vérifiez toujours l'identité** de la personne qui demande une réinitialisation (rappel au numéro connu, demande
> écrite de la direction). Ces opérations donnent accès à des données de mineurs.

### 2.4 bis Supprimer définitivement un compte

Un compte **désactivé** est gardé sans limite de durée : vous pouvez le réactiver si la personne revient. Quand il ne
servira plus jamais (départ définitif, doublon, compte créé par erreur), vous pouvez le supprimer :

1. Ouvrez la fiche du compte (Administration → **Comptes**, filtre « État » : « Désactivés »).
2. S'il est encore actif, cliquez d'abord sur **Désactiver le compte**. Le bouton de suppression n'apparaît que
   pour un compte désactivé, et jamais pour votre propre compte.
3. Dans « Actions sur ce compte », cliquez sur **Supprimer définitivement ce compte**.
4. La page dit ce qui sera **supprimé** et ce qui sera **gardé**. Relisez-la, saisissez si besoin le code de votre
   application d'authentification, puis cliquez sur **Supprimer définitivement**. Pour renoncer : **Conserver le
   compte**.

| Supprimé avec le compte | Gardé |
|---|---|
| Le compte, son mot de passe, son rôle, ses agendas accessibles et son accès aux coordonnées | Tous les rendez-vous et leur historique |
| Sa double authentification et ses codes de secours | Le professeur associé, qui reste dans la liste des professeurs avec ses horaires |
| Ses sessions et ses appareils reconnus | Le journal de sécurité et le journal des consultations : son nom (et son adresse) y restent affichés « Prénom Nom (compte supprimé) », pour savoir qui a fait quoi, jusqu'à l'effacement habituel de chaque ligne (12 mois après son écriture, par défaut) |
| Ses rapports enregistrés (la page dit combien) et son affichage personnalisé de l'agenda (« Personnaliser mon agenda ») | Son nom dans l'historique des rendez-vous, les annulations en masse, la liste de blocage et les reçus des demandes RGPD |
| Les liens déjà envoyés (invitation, mot de passe, activation) : ils ne mènent plus à rien ; les e-mails de compte pas encore partis sont annulés | |

**Compte Professeur.** Si c'était le dernier compte Professeur du professeur, son adresse de notification est retirée
de sa fiche : il ne recevait déjà plus d'e-mails depuis la désactivation du compte, et aucun ne repartira. S'il
reprend ses rendez-vous, créez-lui un nouveau compte et indiquez de nouveau son adresse sur sa fiche.

**Après la suppression**, la même adresse e-mail (et la même entrée de l'annuaire ou le même compte Microsoft) peut
servir à créer un nouveau compte. La suppression ne peut pas être annulée ; le journal de sécurité garde la ligne
« Compte supprimé », avec le rôle du compte et votre nom.

### 2.5 Revue périodique des comptes

Tous les trimestres, parcourez la liste : personnes parties, rôles trop larges, coordonnées accordées sans besoin,
comptes jamais activés (« Invitation en attente » depuis longtemps). Désactivez ou corrigez. Les comptes désactivés
qui ne serviront plus peuvent être supprimés (§2.4 bis). Notez la date de la revue.

Si des comptes sont reliés à l'annuaire de la collectivité, ajoutez à cette revue la **revue des départs** et
l'**exercice du compte de secours** (§2.6).

### 2.6 Les comptes reliés à l'annuaire de la collectivité (facultatif)

Cette partie ne vous concerne que si la DSI a mis en service la connexion par l'annuaire (LDAP / Active Directory).
Sinon, aucun de ces écrans n'apparaît, et vous pouvez l'ignorer.

**Le principe.** Un agent dont le compte est relié à l'annuaire se connecte avec le **mot de passe de sa session**
(celui de son ordinateur de travail de la collectivité), plus le code de son téléphone, sur une page à part :
**« Connexion avec l'annuaire »**. L'application ne connaît pas ce mot de passe : elle le fait vérifier par
l'annuaire, et ne le garde jamais. Vous ne pouvez donc ni le voir, ni le changer : c'est l'affaire de la DSI.

Vous continuez à tout décider dans l'application : rôle, périmètre, professeur associé, habilitations. **Rien de cela
ne vient de l'annuaire.** L'annuaire dit seulement « cette personne existe et peut se connecter » (groupe d'accès géré
par la DSI).

> **Avant l'ouverture** : ne reliez aucun vrai compte avant que la DSI et le chef de projet vous confirment la fin de
> la recette (porte G2, [annuaire-ldap.md, §3.1](../exploitation/annuaire-ldap.md#31-portes-de-décision)).

#### Qui relier à l'annuaire ?

- **Oui** : les agents qui ouvrent souvent une session sur un ordinateur de la collectivité. Ils connaissent leur mot
  de passe et peuvent le changer quand il expire.
- **Non** : les personnes qui n'ouvrent jamais ou rarement de session sur un ordinateur de la collectivité (beaucoup de
  professeurs). Un mot de passe expiré les bloquerait. Gardez-les en compte local.
- **Jamais** : un administrateur. Un administrateur a toujours un compte local ; l'application refuse le contraire
  avec le message « Un administrateur doit avoir un compte local : c'est le compte de secours si l'annuaire tombe en
  panne. »

#### Créer un compte de l'annuaire

1. Administration → **Comptes** → **Créer un compte**.
2. Saisissez l'**e-mail** et le **nom complet**. L'e-mail est l'identifiant de connexion, et l'adresse où part
   l'e-mail d'activation.
3. Rubrique **« Connexion »** :
   - **Mode de connexion** : choisissez « Annuaire de la collectivité : la personne se connecte avec le mot de passe de
     sa session » ;
   - **Adresse dans l'annuaire** : laissez vide si c'est la même que l'e-mail du compte. Sinon, saisissez l'adresse de
     la personne telle que la DSI l'a enregistrée dans l'annuaire.
4. Choisissez le **rôle** (pas Administrateur), le professeur associé, le **périmètre** et les habilitations, comme
   pour tout compte.
5. Cliquez sur **« Créer le compte et envoyer l'e-mail »**. L'application cherche la personne dans l'annuaire.
6. **Lisez le message de confirmation** : « Compte créé et relié à l'entrée « Prénom Nom » de l'annuaire. […] ». Le
   nom entre guillemets est celui que l'annuaire connaît. **Il doit être celui de la personne.** Sinon, reliez tout de
   suite le compte à la bonne entrée (« Relier de nouveau à l'annuaire », plus bas). Si le message parle d'une entrée
   « sans nom affiché », vérifiez ce rattachement avec la DSI. Ce nom n'est montré qu'une fois : l'application ne le
   conserve pas.
7. La personne reçoit l'e-mail **« Activez votre accès à l'espace agents »**. Elle y suit un lien (valable trois
   jours), saisit le mot de passe de sa session, puis active sa double authentification. Jusque-là, le compte affiche
   **« Activation en attente »**.

Si l'application refuse :

| Message | Que faire |
|---|---|
| « Aucune entrée de l'annuaire ne correspond à cette adresse (ou l'agent n'est pas dans le groupe d'accès). » | Vérifiez l'adresse. Sinon, demandez à la DSI d'ajouter la personne au groupe d'accès de l'application. |
| « Plusieurs entrées correspondent : précisez l'adresse ou demandez à la DSI de corriger l'annuaire. » | Saisissez une adresse plus précise dans « Adresse dans l'annuaire », ou voyez avec la DSI. |
| « L'annuaire ne répond pas pour le moment : le rattachement ne peut pas être vérifié, réessayez plus tard. » | Réessayez plus tard. Si cela dure, prévenez la DSI. |
| « Cette entrée de l'annuaire est déjà reliée à un autre compte. » | La personne a déjà un compte : cherchez-le dans la liste. |
| « Un administrateur doit avoir un compte local […] » | Choisissez « Compte local », ou un autre rôle. |

#### Reconnaître un compte de l'annuaire

- Dans la **liste des comptes**, la mention « Connexion par l'annuaire » s'affiche dans la colonne « État », sous la
  ligne « Double authentification ». Le filtre « État » propose « Invitation ou activation en attente » et
  « Verrouillés » (qui compte aussi les accès suspendus).
- Sur la **fiche du compte**, rubrique « État du compte » :
  - **Mode de connexion** : « Annuaire de la collectivité (entrée objectGUID:1a2b3c4d…) ». Seul le début de
    l'identifiant de l'entrée s'affiche ; c'est normal ;
  - badges possibles : **« Activation en attente »**, **« Verrouillé jusqu'à HH:MM »** (trop de codes faux),
    **« Accès par l'annuaire suspendu jusqu'à HH:MM »** (trop de mots de passe refusés par l'annuaire).
- Vous modifiez la fiche (nom, rôle, périmètre…) comme d'habitude. Cela n'interroge pas l'annuaire.
- **Changer l'e-mail** d'un compte de l'annuaire ne change pas l'entrée reliée : l'identifiant de l'entrée fait foi.
  Le prochain e-mail d'activation part à la nouvelle adresse.
- Le **mode de connexion ne se change pas dans le formulaire** : utilisez les actions « Relier… » et « Repasser en
  local… » de la fiche.

#### Relier un compte local à l'annuaire

1. Ouvrez la fiche du compte. Dans « Actions sur ce compte », action **« Relier à l'annuaire »** : cliquez sur
   **« Relier… »**.
2. **Adresse dans l'annuaire** : elle est préremplie avec l'e-mail du compte. Corrigez-la si besoin.
3. La case **« Réinitialiser aussi la double authentification »** est décochée : laissez-la ainsi, sauf si la personne
   doit enregistrer de nouveau son téléphone.
4. Lisez « Ce qui va se passer », puis cliquez sur **« Relier à l'annuaire »**.
5. Lisez le message : « Le compte de … est relié à l'entrée « Prénom Nom » de l'annuaire. » **Vérifiez le nom.**

Ce qui change pour la personne :

- son mot de passe propre à l'application ne fonctionne plus (les liens d'invitation ou de réinitialisation déjà
  envoyés non plus) ;
- ses sessions ouvertes sont fermées ;
- sa double authentification est conservée. Elle reçoit un e-mail qui lui indique la page « Connexion avec
  l'annuaire ». Si elle n'avait pas encore activé sa double authentification, elle reçoit à la place l'e-mail
  d'activation ;
- un compte désactivé est relié sans qu'aucun e-mail ne parte.

#### Relier de nouveau à l'annuaire (entrée recréée, mauvaise entrée, migration)

Sur la fiche d'un compte de l'annuaire, l'action s'appelle **« Relier de nouveau à l'annuaire »**. Elle sert quand :

- le nom affiché après un rattachement n'est pas celui de la personne ;
- l'agent voit « Votre compte n'est plus reconnu par l'annuaire de la collectivité » parce que la DSI a **recréé** son
  entrée ;
- la DSI migre son annuaire : elle vous prévient, et chaque compte est relié de nouveau.

Même page, mêmes étapes. Ici, la case « Réinitialiser aussi la double authentification » est **cochée** : la personne
derrière l'entrée a peut-être changé. Laissez-la cochée en cas de doute ; elle recevra un e-mail d'activation et
enregistrera de nouveau son téléphone. Décochez-la seulement si vous êtes sûr qu'il s'agit de la même personne (par
exemple lors d'une migration annoncée par la DSI).

Si l'entrée trouvée est **celle qui était déjà reliée**, le compteur d'essais de l'annuaire n'est pas remis à zéro :
si l'accès par l'annuaire était suspendu, **un seul** nouvel essai de mot de passe est rendu, comme par « Débloquer le
compte » (la page « Ce qui va se passer » le rappelle) ; sinon, l'agent ne gagne aucun essai.
Relier de nouveau n'est donc pas un moyen de rendre plusieurs essais à un agent suspendu. Une autre entrée, elle,
repart de zéro.

> **Vérifiez l'identité** avant de relier un compte à une entrée recréée : une adresse peut avoir été donnée à une
> autre personne. Appelez l'agent, ou demandez confirmation écrite à la DSI.

#### Repasser en compte local

C'est la solution, **en un seul geste**, quand le mot de passe de session pose problème : il a expiré et la personne
n'ouvre jamais de session sur un ordinateur de la collectivité, elle n'a pas d'ordinateur de la collectivité, ou
l'annuaire reste en panne longtemps.

1. Ouvrez la fiche du compte. Action **« Repasser en compte local »** : cliquez sur **« Repasser en local… »**.
2. Lisez « Avant de confirmer », puis cliquez sur **« Repasser en compte local »**.
3. Message : « Le compte de … n'est plus relié à l'annuaire : c'est de nouveau un compte local. Une invitation a été
   mise en file d'envoi […] ».

Ce qui change : le lien avec l'entrée de l'annuaire est effacé ; la personne reçoit une **invitation** pour choisir un
mot de passe propre à l'application ; d'ici là, elle ne peut pas se connecter. Sa double authentification est
conservée et ses sessions sont fermées. Pour un compte désactivé, aucune invitation ne part : renvoyez-la après l'avoir
réactivé.

Cette action reste possible même si la DSI a arrêté la connexion par l'annuaire : c'est la sortie de secours pour les
comptes restés reliés.

> N'utilisez pas « Repasser en compte local » puis « Relier à l'annuaire » pour lever une suspension : cet aller-retour
> remet le compteur d'essais à zéro, alors que celui de l'annuaire, lui, ne l'est pas (risque de verrouiller le compte
> de la personne dans toute la collectivité). Après une suspension, utilisez « Débloquer le compte », ou attendez la fin
> de la suspension.

#### Débloquer un compte de l'annuaire : un seul essai

Un compte de l'annuaire peut être bloqué de deux façons :

| Badge sur la fiche | Cause | Règle |
|---|---|---|
| « Verrouillé jusqu'à HH:MM » | Trop de **codes** de double authentification faux | Comme pour un compte local. |
| « Accès par l'annuaire suspendu jusqu'à HH:MM » | Trop de **mots de passe** refusés par l'annuaire | L'application s'arrête **avant** que l'annuaire ne verrouille le compte de la personne dans toute la collectivité (ordinateur, messagerie…). Le nombre d'essais et la durée de la suspension se déduisent des règles de verrouillage de l'annuaire, fournies par la DSI : voir [annuaire-ldap.md, §6.1](../exploitation/annuaire-ldap.md#61-budget-de-mots-de-passe-dannuaire--n-et-durée-de-la-suspension). |

**« Débloquer le compte »** lève les deux. Mais, pour l'annuaire, l'agent ne retrouve **qu'un seul essai** : le
compteur de l'annuaire, lui, n'est pas remis à zéro. S'il se trompe encore, la suspension revient aussitôt. Le message
le rappelle : « Si l'accès par l'annuaire était suspendu, un seul nouvel essai de mot de passe lui est rendu : en cas
d'erreur, la suspension reviendra. »

Avant de débloquer :

1. Appelez la personne. Assurez-vous qu'elle connaît son bon mot de passe (par exemple, qu'elle vient d'ouvrir sa
   session sur son ordinateur de travail).
2. Si son compte est verrouillé dans l'annuaire lui-même (elle ne peut plus ouvrir de session nulle part), c'est la
   DSI qui le déverrouille.
3. Sinon, débloquez, ou laissez la suspension se terminer seule à l'heure affichée.

« L'accès par l'annuaire est suspendu pour quelques secondes » (vu par l'agent) n'est pas un blocage : une autre
tentative est en cours. Il suffit de patienter. Le dernier essai autorisé est un cas à part : pendant les quelques
secondes où l'annuaire le vérifie, la suspension est déjà posée (l'agent qui clique deux fois lit « suspendu jusqu'à
HH:MM », et la fiche affiche la suspension et « Débloquer le compte »). Si ce mot de passe est accepté, la suspension
est levée aussitôt : rechargez la fiche avant de débloquer. Si vous débloquez pendant ces quelques secondes, un second
essai peut partir en même temps que le premier : c'est l'essai rendu par le déblocage, rien de plus.

#### Téléphone perdu ou changé

Simple changement de téléphone (l'ancien fonctionne encore), ou téléphone perdu avec un code de secours : la personne
le fait elle-même, « Mon compte → Changer de téléphone ». Sinon : **« Réinitialiser la double authentification »**,
comme pour un compte local. Pour un compte de l'annuaire, l'e-mail
d'activation part **aussitôt** : la personne suit le lien, saisit le mot de passe de sa session, puis enregistre son
nouveau téléphone. Vérifiez son identité avant de confirmer.

#### Lien d'activation expiré ou perdu

Action **« Renvoyer l'e-mail d'activation »** sur la fiche (elle n'apparaît que tant que l'activation est en attente).
Les anciens liens restent valables jusqu'à leur expiration.

Si l'agent voit « Ce lien n'est plus valable » en ouvrant un lien d'activation, la page lui dit de vous demander un
nouvel e-mail d'activation, et lui propose la page « Connexion avec l'annuaire » au cas où son accès serait déjà
activé : renvoyez-lui l'e-mail d'activation.

Si l'agent est resté plus de 20 minutes sur la page du code QR pendant son activation, il est renvoyé vers « Connexion
avec l'annuaire » avec le message « Votre activation a expiré […] » : il lui suffit de rouvrir le lien de l'e-mail,
encore valable tant que l'activation n'est pas terminée.

#### Départ d'un agent

1. **Désactivez son compte dans l'application** (« Désactiver le compte »). Cela ferme aussitôt ses sessions ouvertes.
   La désactivation de son entrée par la DSI ne suffit pas : elle empêche les nouvelles connexions, mais une session
   déjà ouverte reste valable jusqu'à 8 heures.
2. Prévenez la DSI, si ce n'est pas déjà fait, pour qu'elle désactive son entrée ou la retire du groupe d'accès.

Un agent change de nom ou d'adresse dans l'annuaire ? Rien à faire : sa connexion continue de fonctionner.

#### Revue trimestrielle des départs

Il n'y a pas de contrôle automatique. Chaque trimestre, demandez à l'exploitant (DSI) de lancer sur le serveur :

```
sudo resco-manage ldap_check --comptes
```

La commande vérifie que l'entrée de chaque compte de l'annuaire existe encore. Pour chaque compte en cause, une ligne
`[ATTENTION]` donne son adresse e-mail, suivie de « Entrée introuvable : départ, retrait du groupe d'accès ou entrée
recréée ? ». Une ligne de bilan termine la liste. Pour chacun de ces comptes :

- l'agent est parti : **désactivez son compte** dans l'application ;
- sinon, voyez avec la DSI : retrait du groupe d'accès voulu ou non, entrée recréée (alors « Relier de nouveau à
  l'annuaire », après avoir vérifié l'identité).

Détails pour l'exploitant :
[annuaire-ldap.md, §10.5](../exploitation/annuaire-ldap.md#105-revue-trimestrielle-des-départs---comptes).

#### Les comptes de secours

Si l'annuaire tombe en panne, aucun agent de l'annuaire ne peut se connecter. Les **administrateurs**, qui ont toujours
un compte local, le peuvent. Ce sont les comptes de secours.

- Gardez **au moins deux administrateurs** actifs, avec leur mot de passe choisi et leur double authentification
  activée. La commande `ldap_check` de la DSI avertit s'il y en a moins de deux.
- **Exercice trimestriel**, avec la DSI : pendant que la DSI coupe l'accès de l'application à l'annuaire, connectez-vous
  avec un compte administrateur. Vous vérifiez ainsi que le secours fonctionne.
- Conservez les éléments d'accès d'un compte de secours selon ce qui est convenu avec la DSI (coffre de la DSI, voir
  [annuaire-ldap.md, §13.7](../exploitation/annuaire-ldap.md#137-exercice-trimestriel-du-compte-de-secours)).
- Si la DSI arrête la connexion par l'annuaire, les agents de l'annuaire ne peuvent plus se connecter : repassez en
  local, un par un, ceux qui doivent continuer à travailler.

#### Ce que vous voyez dans le journal de sécurité

| Événement (et détail) | Signification |
|---|---|
| « Échec de connexion », Raison `ldap_bad_password` | L'annuaire a refusé le mot de passe (après un code valable). |
| « Échec de connexion », Raison `ldap_locked` | Tentative pendant une suspension. |
| « Échec de connexion », Raison `ldap_not_found` | Entrée introuvable : agent parti, retiré du groupe, entrée recréée. |
| « Échec de connexion », Raison `ldap_unavailable` | L'annuaire ne répondait pas. |
| « Échec de connexion », Raison `ldap_not_activated` | L'agent n'a pas encore activé son accès : il doit utiliser le lien de l'e-mail. |
| « Échec de connexion », Raison `not_ldap_account` | Un compte local a été saisi sur la page « Connexion avec l'annuaire ». |
| « Échec de connexion », Raison `no_password_yet` | Un compte sans mot de passe propre à l'application (invitation non acceptée, ou compte de l'annuaire) a été saisi sur la page « Connexion au conservatoire ». |
| « Compte verrouillé (trop d'échecs) », avec « Mode de connexion : Annuaire de la collectivité » | L'accès par l'annuaire vient d'être suspendu. Sans cette mention, ce sont des codes de double authentification faux qui ont verrouillé le compte. |
| « Mode de connexion modifié », « Compte relié de nouveau à l'annuaire » | Vos actions (ou celles d'un autre administrateur) sur la fiche. |
| « Annuaire injoignable », « Compte de service refusé par l'annuaire », « Configuration de l'annuaire fautive », « Identité relue dans l'annuaire différente » | Incident de l'annuaire : prévenez la DSI ([incident.md, §9](../exploitation/incident.md#9-la-connexion-par-lannuaire-ne-fonctionne-plus)). Le nombre de ces lignes est plafonné : il ne compte pas les tentatives. La valeur `breaker` (disjoncteur) signale une tentative refusée sans contacter l'annuaire, juste après la panne : la cause est dans la première ligne de la série (30 secondes pour une panne réseau, une heure pour un compte de service refusé ou un réglage fautif). |
| « Essai d'un mot de passe d'annuaire (diagnostic) » | La DSI a testé un mot de passe avec `ldap_check`. S'il n'était pas annoncé, demandez-lui pourquoi. |

La ligne « Mode de connexion : … » n'apparaît que pour un vrai mode de connexion (« Compte local » ou « Annuaire de la
collectivité »). L'événement « Premier administrateur créé » (commande `createadmin` sur le serveur) affiche
« source : createadmin », comme avant la connexion par l'annuaire.

Liste complète des motifs : [annuaire-ldap.md, §14](../exploitation/annuaire-ldap.md#14-journal).

#### Dépannage : un agent de l'annuaire ne peut pas se connecter

| L'agent voit… | Cause probable | Que faire |
|---|---|---|
| « Identifiants incorrects. Vérifiez votre adresse e-mail, votre mot de passe de session et le code […] » | Compte local sur la mauvaise page, activation pas faite, heure du téléphone déréglée, trop de codes faux, compte désactivé | Ouvrez sa fiche : mode de connexion, badges « Activation en attente » ou « Verrouillé ». Renvoyez l'e-mail d'activation, ou débloquez. |
| « Identifiants incorrects. Vérifiez votre adresse e-mail et votre mot de passe, puis réessayez. » sur la page « Connexion au conservatoire » | Compte de l'annuaire sur la page des comptes locaux | Indiquez-lui la page « Connexion avec l'annuaire » ([adresse du site]/gestion/connexion-annuaire). |
| « L'annuaire de la collectivité a refusé ce mot de passe. […] » | Mot de passe faux, expiré, à changer ; compte verrouillé dans l'annuaire | La DSI. S'il n'a pas d'ordinateur de la collectivité : « Repasser en compte local ». |
| « L'accès par l'annuaire est suspendu jusqu'à HH:MM […] » | Plusieurs mots de passe refusés | Attendre l'heure, ou débloquer : **un seul** essai. |
| « L'annuaire de la collectivité ne répond pas pour le moment. […] » | Panne de l'annuaire ou du réseau | Si cela dure ou touche plusieurs agents : la DSI. Les comptes locaux, eux, fonctionnent. |
| « La connexion par l'annuaire est momentanément indisponible. […] » | Compte de service de l'application refusé, ou réglage fautif | La DSI, tout de suite. |
| « Votre compte n'est plus reconnu par l'annuaire de la collectivité […] » | Entrée désactivée, retirée du groupe, supprimée ou recréée | La DSI. Agent parti : désactivez. Entrée recréée, identité vérifiée : « Relier de nouveau à l'annuaire ». |
| « Ce lien n'est plus valable » | Lien d'activation expiré ou déjà utilisé | « Renvoyer l'e-mail d'activation ». |

Autres cas, côté serveur : [annuaire-ldap.md, §15](../exploitation/annuaire-ldap.md#15-dépannage).

### 2.7 Les comptes reliés au compte Microsoft de la collectivité (facultatif)

Cette partie ne vous concerne que si la DSI a mis en service la connexion par le compte Microsoft (Microsoft
Entra ID / Microsoft 365). Sinon, aucun de ces écrans n'apparaît. Référence technique :
[connexion-oidc.md](../exploitation/connexion-oidc.md).

**Le principe.** L'agent se connecte sur la page de Microsoft, comme pour sa messagerie professionnelle ; l'espace
agents ne voit jamais son mot de passe. Au retour, il saisit **le code de son application d'authentification** (sauf
si la collectivité a décidé de s'en remettre au second facteur de Microsoft). Vous décidez, compte par compte, qui se
connecte ainsi. **Un administrateur garde toujours un compte local** : c'est le compte de secours si Microsoft est
injoignable.

#### Ce qu'il vous faut : l'« ID d'objet » de l'agent

L'application retrouve l'agent par l'**identifiant de son compte Microsoft** (« ID d'objet », de la forme
`9a8b7c6d-1234-4f56-89ab-0123456789ab`), jamais par son adresse e-mail. Demandez-le à la DSI (elle le lit dans le
centre d'administration Microsoft Entra, ou vous fournit un export de tous les agents). Une fois les comptes saisis,
**supprimez ce fichier** (registre RGPD).

#### Créer un compte Microsoft

1. Administration → **Comptes** → **Créer un compte**, comme pour tout compte (e-mail, nom, rôle — pas
   Administrateur —, professeur associé, périmètre, habilitations).
2. Rubrique **« Connexion »** : mode **« Compte Microsoft de la collectivité »**, et l'**ID d'objet** fourni par la DSI.
3. **« Créer le compte et envoyer l'e-mail »**. La personne reçoit **« Activez votre accès à l'espace agents »** : elle
   suit le lien (trois jours), se connecte chez Microsoft **avec ce compte précis**, puis enregistre son téléphone.
   Jusque-là, le compte affiche **« Activation en attente »**.

L'application ne peut pas vérifier l'ID d'objet que vous saisissez. C'est voulu sans risque : si vous vous trompez
(l'identifiant d'un collègue, par exemple), l'activation échoue (« pas celui prévu ») et personne n'entre, car il faut
à la fois la boîte e-mail de la personne et le bon compte Microsoft. Corrigez alors avec « Relier à un autre compte
Microsoft ».

#### Relier un compte existant, ou le relier à un autre compte Microsoft

Fiche du compte → **« Relier au compte Microsoft… »** (ou **« Relier à un autre compte Microsoft… »**) → saisir l'ID
d'objet → confirmer. Effets : le mot de passe propre à l'application est désactivé (compte local), les sessions sont
fermées, **la double authentification est réinitialisée** et un e-mail d'activation est envoyé. Si vous ressaisissez
l'identifiant déjà relié, rien ne change.

#### Repasser en compte local

Fiche du compte → **« Repasser en local… »** : l'identifiant Microsoft est effacé, une invitation est envoyée (la
personne choisit un mot de passe), la double authentification est conservée. C'est la solution si Microsoft est
indisponible pour cette personne. Possible même si la fonction a été désactivée.

#### Téléphone perdu, lien expiré, compte verrouillé

- **Téléphone perdu ou changé** : « Réinitialiser la double authentification » ; un e-mail d'activation part aussitôt
  (connexion Microsoft, mot de passe redemandé, puis nouveau téléphone). **Téléphone perdu ou volé** (la messagerie
  Microsoft 365 y est souvent ouverte) : demandez **d'abord** à la DSI de révoquer les sessions de la personne dans
  Entra ID, de changer son mot de passe et de retirer la méthode d'authentification du téléphone, **puis**
  réinitialisez. Téléphone seulement oublié ou en panne : la personne peut se connecter avec un code de secours, après
  la page de Microsoft, sans vous.
- **Lien d'activation expiré** : « Renvoyer l'e-mail d'activation ».
- **Compte verrouillé** après des codes faux : « Débloquer le compte », comme pour tout compte.
- **Mot de passe Microsoft oublié ou expiré** : c'est la DSI (l'espace agents ne le gère pas).

#### Départ d'un agent

Désactiver son compte Microsoft (DSI) empêche toute nouvelle connexion, mais une session déjà ouverte dure jusqu'à
8 h : **désactivez aussi le compte dans l'espace agents** (cela ferme ses sessions). Chaque trimestre, l'exploitant
lance `sudo resco-manage oidc_check --comptes`, qui liste les comptes Microsoft sans connexion depuis 90 jours.

#### Ce que vous voyez dans le journal de sécurité

| Ligne | Signification |
|---|---|
| « Échec de connexion », mode « Compte Microsoft de la collectivité » | Motif dans le détail : tentative expirée, compte non relié, activation en attente, jeton refusé… |
| « Service de connexion Microsoft injoignable », « Configuration de la connexion Microsoft fautive » | Panne ou réglage : prévenez l'exploitant ([incident.md, §9 bis](../exploitation/incident.md#9-bis-la-connexion-par-le-compte-microsoft-ne-fonctionne-plus)). Lignes plafonnées. |
| « Jeton de connexion Microsoft refusé » | Une vérification du jeton a échoué ; en série, possible attaque : prévenez l'exploitant et le RSSI. |
| « Activation avec un autre compte Microsoft » | La personne s'est connectée avec un compte qui n'est pas celui relié (poste partagé, erreur d'ID d'objet). |
| « Compte relié à un autre compte Microsoft » | Un administrateur a changé l'identifiant relié. |

## 3. Suivre les e-mails

Administration → **E-mails**. Les e-mails passent par une file d'attente : une panne du relais d'envoi **ne fait jamais
perdre une réservation**, les messages partent dès que le service est rétabli.

- La page d'accueil de l'administration affiche **« E-mails en attente d'envoi »** (dont ceux en retard de plus de
  15 minutes) et **« E-mails en échec »**.
- Sur chaque message en attente ou en échec, dans la liste comme dans son **détail** : **« Renvoyer »** le fait
  partir dans la minute (compteur d'essais remis à zéro) ; **« Annuler l'envoi… »** l'abandonne définitivement,
  après une page de confirmation (un message annulé ne peut plus être renvoyé ; la page dit comment renvoyer plus
  tard un lien à la famille ou à l'agent). Un message déjà
  parti ne peut pas être renvoyé : son texte, qui contient des liens personnels, est effacé après l'envoi.
- **« Renvoyer tous les e-mails en attente et en échec »** (en haut de la liste, après confirmation) : à utiliser
  une fois le relais d'envoi réparé (la DSI peut d'abord l'essayer avec `resco-manage sendtestemail`). Les messages devenus inutiles ou
  faux ne partent pas : ils sont annulés automatiquement. C'est le cas d'un rappel, d'une confirmation, d'un avis de
  déplacement ou d'un nouveau lien pour un rendez-vous **passé ou annulé depuis**, d'un message **remplacé par un plus
  récent** sur le même rendez-vous (par exemple l'ancien horaire après un second déplacement), d'un message pour une
  adresse de famille **corrigée depuis**, d'une demande de confirmation périmée, et d'un message à un professeur
  **parti** (compte Professeur désactivé), dont l'adresse **n'est pas dans les domaines autorisés** des paramètres ou
  qu'il a **changée depuis**. Les autres partent même s'ils sont anciens (par exemple un lien de mot de passe expiré) :
  annulez d'abord ceux qui ne servent plus.
- Après une panne, la famille ne reçoit donc jamais en dernier un message devenu faux (« confirmé » après « annulé »,
  ancien horaire après le nouveau). Le **détail** d'un message montre l'état actuel du rendez-vous (avec un lien pour
  l'ouvrir) ; un message qui n'est plus à jour y est signalé et ne propose plus « Renvoyer ». Pour donner à la famille
  les informations à jour, ouvrez le rendez-vous et envoyez-lui un nouveau lien : l'e-mail reprend l'horaire, le
  professeur et le lien personnel.
- Le texte d'un message est effacé dès qu'il part **ou qu'il est annulé** (il contient des liens personnels et le
  nom de l'élève) : un message annulé ne peut plus être renvoyé.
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

Événements propres à la connexion par l'annuaire : voir le §2.6, « Ce que vous voyez dans le journal de sécurité ».

Événements de la sécurité des comptes :

| Événement | Signification | À faire |
|---|---|---|
| Code de secours utilisé | Connexion avec un code de secours (détail : codes restants). L'agent reçoit un e-mail. | Rien, sauf si l'agent dit que ce n'est pas lui : compte compromis ([incident](../exploitation/incident.md), §6.3). |
| Codes de secours générés / affichés à l'agent | Activation de la double authentification ou régénération par l'agent. | Rien. |
| Session terminée automatiquement | Inactivité (ou durée maximale de 8 heures). | Rien. |
| Session la plus ancienne fermée (limite de sessions simultanées) | L'agent s'est connecté sur un appareil de plus que la limite ; sa plus ancienne session a été fermée (détail : limite, nombre fermé). | Rien, sauf si cela se répète depuis des adresses très différentes : compte partagé ou volé (faire changer le mot de passe, réinitialiser la double authentification). |
| Session fermée par l'agent (page « Mes sessions ») | L'agent a fermé une ou plusieurs de ses autres sessions. | Demander à l'agent s'il s'agissait d'une session inconnue. |
| Connexion depuis un appareil reconnu malgré le verrouillage du compte | Le compte avait été verrouillé (par des essais faux, peut-être d'un tiers) ; l'agent s'est connecté depuis son navigateur habituel. | Regardez les échecs qui précèdent : adresses inconnues, répétition = tentative sur ce compte. |
| Appareil reconnu suspendu (trop d'essais) | Plus de 10 essais en un quart d'heure (ou 30 en un jour) depuis un navigateur reconnu ; il est traité comme un inconnu jusqu'à la fin de la période. | Si l'agent n'y est pour rien : son poste a peut-être été utilisé par quelqu'un d'autre. |
| Secrets de double authentification rechiffrés | Rotation de la clé par la DSI (`totp_key --rechiffrer`). | Rien. |
| Compte supprimé | Un administrateur a supprimé définitivement un compte désactivé (détail : rôle, auteur, rapports enregistrés supprimés). « Compte concerné » affiche « Prénom Nom (compte supprimé) ». | Rien, sauf si vous ne l'avez pas demandé. |

Après la suppression d'un compte, toutes les lignes qui le citent (comme compte concerné, ou après « Par ») affichent
« Prénom Nom (compte supprimé) ». Il en va de même dans le journal des consultations, où le filtre « Agent » propose
aussi les comptes supprimés.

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
- **Importer une liste de domaines** (en bas de la page) : choisissez un fichier texte (`.txt`, un domaine par ligne)
  ou un tableur enregistré en `.csv` (domaines dans la première colonne), indiquez un motif (par exemple « e-mails
  temporaires »), puis cliquez sur **Importer le fichier**. Le message indique combien de domaines sont ajoutés et
  combien sont écartés : déjà présents, lignes qui ne sont pas un domaine, et **messageries grand public, jamais
  bloquées par un import**. Fichier de 900 Ko au plus (la liste publique des e-mails temporaires, environ 10 000
  domaines, en fait 200 Ko). Relancer le même import n'ajoute rien.
- **Domaines mis de côté** : un domaine du fichier qui semble utilisé par de vraies personnes **n'est pas bloqué
  d'office**. Ce sont les domaines des adresses des familles dans les rendez-vous à venir (confirmés) ou passés (les
  rendez-vous annulés et ceux jamais confirmés ne comptent pas : après une attaque annulée, les domaines d'e-mails
  temporaires des robots sont bloqués tout de suite), ceux de la collectivité (adresses des agents et des
  professeurs, domaines autorisés des Paramètres, site de réservation) et ceux des administrations et académies
  (`….gouv.fr`, `ac-….fr`). Ils s'affichent en haut de la page, sous **« À vérifier »**, avec la raison (par exemple
  « 3 rendez-vous enregistrés avec ce domaine ») : cochez ceux que vous voulez vraiment bloquer, puis **Bloquer les
  domaines cochés** (ils rejoignent leur import), ou cliquez sur **Ne pas les bloquer**. Les autres domaines du
  fichier, eux, sont bloqués tout de suite, comme avant. Les adresses des familles ne sont jamais affichées :
  seulement le domaine et un nombre de rendez-vous. Une seule vérification attend à la fois : un nouvel import qui
  met d'autres domaines de côté la remplace (le message le dit ; les domaines de la précédente restent autorisés, et
  s'ajoutent un par un si besoin).
- **Retirer un import** : chaque import apparaît dans le tableau **Imports** (date, motif, nombre de domaines) ;
  **Retirer cet import** enlève d'un coup tous ses domaines, après confirmation, sans toucher aux autres entrées. Deux
  imports faits dans la même minute avec le même motif restent distincts : le second porte un numéro
  (« Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires »).
- **Rechercher** : la page n'affiche que les 200 premières entrées ; tapez tout ou partie d'un nom (par exemple
  « yopmail ») pour retrouver les autres. Sans accès à toutes les coordonnées, la recherche ne porte que sur les
  domaines.
- Ce que voit la famille : seulement **« Réservation impossible en ligne pour le moment — contactez le
  conservatoire »** (ou « Modification impossible en ligne » pour un déplacement). Rien n'indique que l'adresse est
  bloquée. Un agent peut toujours **saisir le rendez-vous** pour cette famille, et une famille peut toujours **annuler**
  son rendez-vous par son lien.
- Chaque ajout, retrait et refus est inscrit au journal de sécurité (le numéro de la règle, jamais l'adresse saisie).
- Les adresses ne sont affichées en clair qu'aux administrateurs qui ont accès à **toutes** les coordonnées ; pour les
  autres, elles sont masquées (`je…@exemple.fr`).
- Une **adresse** est retirée automatiquement 12 mois après son ajout (réglage « Conservation des adresses bloquées »,
  §1.2 ; la liste affiche la date du retrait) ; un **domaine** reste jusqu'à ce que vous le retiriez. Revoyez la liste
  chaque trimestre (une adresse bloquée par erreur empêche une famille de réserver en ligne).
- La recherche dans la liste ne fait pas entrer l'adresse cherchée dans l'historique du navigateur ; quand des adresses
  s'affichent en clair, une ligne est ajoutée au journal des consultations (§7.3).

**Confirmation par e-mail** (Administration → Paramètres, « Exiger la confirmation par e-mail des réservations en
ligne », décochée par défaut) : le remède quand l'annulation en masse et la liste de blocage ne suffisent plus (un robot
qui change d'adresse et de domaine à chaque réservation). Une fausse adresse ne confirme jamais : le créneau est libéré
seul au bout du délai (30 minutes par défaut).

- Ce que voient les agents : le statut **« En attente de confirmation »** dans l'agenda, la liste (filtre « Statut »)
  et le détail. Un gestionnaire peut déplacer ou annuler une réservation en attente ; personne n'est prévenu par
  e-mail (l'adresse n'est pas vérifiée). La présence ne peut pas être saisie tant qu'elle n'est pas confirmée.
- Une famille qui n'a pas reçu l'e-mail : vérifier l'adresse (fiche du rendez-vous), la corriger au besoin (une
  nouvelle demande de confirmation part à la nouvelle adresse), ou « Envoyer un nouveau lien ». Si l'échéance est trop
  proche, annulez la réservation en attente et saisissez le rendez-vous vous-même (une saisie par un agent n'est
  jamais soumise à la confirmation).
- Renvoi par la famille (bouton « Renvoyer l'e-mail » de la page « Vérifiez votre boîte e-mail ») : une fois toutes
  les 2 minutes, 3 fois au plus par réservation, et **5 envois par 24 heures vers une même adresse e-mail**, toutes
  réservations confondues (pour ne pas inonder la boîte d'un tiers dont l'adresse aurait été saisie plusieurs fois).
  Au-delà, la famille lit « Vous ne pouvez plus demander de nouvel envoi pour le moment » : c'est la limite, pas une
  panne. Vérifiez l'adresse, puis utilisez « Envoyer un nouveau lien » depuis la fiche (non concerné par ces limites).
- Journal de sécurité : « Réservation confirmée par la famille », « Demande de confirmation renvoyée »,
  « Réservations non confirmées annulées » (une ligne par passage du minuteur, avec le nombre), « Réservations en
  attente : nouvelle échéance après une restauration » (voir sauvegarde-restauration.md, §6).
- Rapport **« Confirmation par e-mail »** : confirmées, délai dépassé, annulées avant confirmation, en attente, taux de
  confirmation. Les réservations jamais confirmées ne sont comptées dans aucun autre rapport.
- Données : une réservation jamais confirmée puis annulée est **anonymisée 30 jours après** (au lieu de la durée de
  conservation habituelle), le temps de repérer un abus et de bloquer les adresses en cause.
- Désactiver le paramètre n'affecte pas les réservations déjà en attente : elles se confirment ou expirent normalement.

## 5. Rapports et export complet

Menu **Rapports** : rapports prêts à l'emploi, générateur (vous le partagez avec les gestionnaires), rapports
enregistrés. **Aucune coordonnée ni nom d'élève** dans les rapports : vous pouvez les montrer à la direction sans
risque. Le rapport « Par classe » n'existe plus, la classe n'étant plus demandée : un ancien favori ramène à l'accueil
des rapports, et un rapport enregistré qui regroupait ou filtrait par classe s'ouvre encore, regroupé autrement, avec
un message (son auteur clique sur « Mettre à jour ce rapport » pour ne plus le voir). Les classes des anciens
rendez-vous restent dans l'export complet.

**Export complet** (réversibilité, EF-22) : Rapports → **Export complet des données** → **Télécharger**. Le fichier
contient **tout** : noms d'élèves, e-mails, téléphones, historique, comptes (sans mots de passe). Il sert à changer
d'outil un jour ou à conserver une copie de sécurité à la demande. **Précautions** : stockez-le dans un emplacement
protégé, ne l'envoyez jamais par e-mail non chiffré, supprimez-le quand il ne sert plus. Chaque téléchargement est
inscrit dans le journal de sécurité. (L'export complet **ne remplace pas** les sauvegardes de la DSI.) Il demande
l'habilitation « Toutes les coordonnées » : sans elle, le lien n'est pas proposé et la page dit comment l'obtenir
(fiche du compte, §2.2). Si vous êtes
connecté depuis plus de 5 minutes, la page demande le code de votre application d'authentification avant le
téléchargement : un poste resté ouvert ne suffit pas pour tout emporter. Un compte supprimé (§2.4 bis) n'est plus
dans la liste des comptes de l'export : la case « Créé par (compte) » des ouvertures et fermetures, ou « Compte de
l'auteur » de l'historique, est alors vide ; dans l'historique, son nom reste dans « Nom de l'auteur » (le fichier
LISEZMOI.txt de l'export CSV le rappelle). L'export contient aussi les **créneaux personnels** de l'agenda (fichier
« creneaux-personnels » : titre, note, heures, blocage des réservations, agent qui l'a ajouté), les **catégories**
de l'agenda (fichier « categories-agenda » : communes ou propres à un professeur, avec leur couleur), la catégorie,
la couleur propre et la série de chaque élément, et la liste des **abonnements d'agenda pour Outlook** (fichier
« abonnements-outlook » : professeur, adresse active ou non, créneaux personnels compris ou non, date de création).
L'adresse secrète d'un abonnement n'y est jamais : après une reprise des données, chaque professeur en crée une
nouvelle. Les couleurs qu'un agent a choisies pour lui seul et ses rappels ne sont pas exportés.

**Créneaux personnels de l'agenda** : les agents qui gèrent un agenda y ajoutent des réunions, concerts ou simples
notes, vus seulement des agents (voir le guide du professeur, « Créneaux personnels dans l'agenda »). Vous les voyez
et les gérez dans tous les agendas. Ils sont supprimés automatiquement quand ils sont terminés depuis la durée
« Conservation des données personnelles » (comme les rendez-vous anciens sont anonymisés). Le journal de sécurité
note chaque ajout, modification et suppression (heures et blocage, jamais le titre ni la note).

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

## 6 bis. Le lien avec Outlook (facultatif)

**Paramètres → « Lien avec Outlook »**. Rendevo envoie les rendez-vous de chaque professeur vers son agenda Outlook,
dans un seul sens. Trois cases, **toutes décochées au départ** :

- **Abonnement d'agenda** : chaque professeur obtient une adresse secrète qu'il ajoute dans Outlook (« Ajouter un
  calendrier → À partir d'Internet ») ; Outlook la relit de lui-même, environ toutes les heures. **Décochée, toutes
  les adresses cessent aussitôt de fonctionner** (elles reprennent si vous la cochez de nouveau). L'adresse doit être
  joignable depuis le poste du professeur, ou depuis le serveur Exchange pour Outlook sur le Web : c'est l'adresse
  publique du site.
- **Invitations jointes aux e-mails des professeurs** : une invitation est jointe à l'e-mail que le professeur reçoit
  déjà pour un nouveau rendez-vous, un déplacement (même fait « sans prévenir la famille ») ou une annulation. Seuls
  les professeurs qui reçoivent un e-mail à chaque événement sont concernés. Un seul e-mail est ajouté : quand le
  professeur déplace ou annule lui-même un rendez-vous, il reçoit un e-mail court qui ne porte que la mise à jour
  pour Outlook (sinon son agenda Outlook garderait l'ancien horaire).
- **Nom de l'élève dans Outlook** : décochée, Outlook affiche seulement « Rendez-vous – instrument » et l'heure ;
  cochée, aussi le prénom et le nom de l'élève. Jamais l'adresse e-mail ni le téléphone de la famille. Cochez-la
  seulement si les agendas Outlook des professeurs restent dans la messagerie de la collectivité.

Le professeur crée et gère son adresse depuis « Mon compte » → « Lien avec Outlook ». Vous pouvez aussi le faire depuis
sa **fiche** (Professeurs → le professeur → section « Lien avec Outlook ») : créer l'adresse et la lui transmettre, la
changer (si elle a été donnée par erreur : l'ancienne ne répond plus), la désactiver, ajouter ses créneaux personnels.
Le journal de sécurité note chaque création, changement et désactivation, jamais l'adresse elle-même. Au départ d'un
professeur (comptes Professeur désactivés), son adresse ne répond plus.

Le professeur trouve une aide pas à pas dans « Lien avec Outlook ». Conseillez-lui **un seul** des deux moyens :
avec les deux, chaque rendez-vous apparaît deux fois dans Outlook.

## 7. Données personnelles : ce que fait l'application, ce qui vous incombe

**Ce que l'application fait seule** (chaque nuit) : à l'échéance de la durée de conservation réglée dans les
paramètres, elle **efface les noms, e-mails et téléphones** des rendez-vous terminés, ainsi que les liens personnels
et les e-mails liés ; elle supprime les anciens journaux. Les **statistiques anonymes** (nombre de rendez-vous par
période, instrument, présence) restent disponibles dans les rapports.

**Ce qui vous incombe** (avec le DPO) :

- faire valider les **durées de conservation** (12 mois par défaut) et les **mentions d'information** ;
- tenir à jour le **registre des traitements** ([modèle fourni](../securite/registre-rgpd.md)) ;
- répondre aux **demandes des personnes** (accès, rectification, effacement) **dans un délai d'un mois**. Les familles
  peuvent les envoyer depuis leur lien personnel : elles arrivent en haut de **Administration > Données personnelles
  (RGPD)** et un e-mail prévient les administrateurs habilités (§7.1). La **rectification** se fait en modifiant le
  rendez-vous. L'**accès** et l'**effacement** se font depuis la **fiche de l'inscrit**, dans la même rubrique (§7.1
  et §7.2), sans passer par le serveur ;
- consulter de temps en temps le **journal des consultations** (§7.3), et le transmettre au DPO s'il le demande ;
- **ne pas conserver** de copies des données en dehors de l'application (exports, captures d'écran, tableurs).

Une **violation de données** (compte piraté, fichier envoyé à la mauvaise personne, perte d'un appareil) doit être
signalée **immédiatement** au DPO et au RSSI : la collectivité a 72 heures pour notifier la CNIL
([incident.md, §6](../exploitation/incident.md)).

### 7.1 La fiche d'un inscrit ; effacer ses données à sa demande (droit à l'effacement)

La rubrique **Données personnelles (RGPD)** de l'administration est réservée aux administrateurs qui ont
l'habilitation « Toutes les coordonnées ».

**La liste des inscrits.** La rubrique commence par la liste de **tous les inscrits** dont les données ne sont pas
encore effacées, rangés par nom de l'élève. Elle montre seulement les noms, le nombre de rendez-vous et la date du
prochain (ou du dernier) : ni e-mail ni téléphone. Pour filtrer la liste, tapez un nom ou un prénom dans le champ
« Chercher un nom ou un prénom ». Une **fiche** regroupe tous les rendez-vous pris avec **une même adresse e-mail** :
des frères et sœurs réservés avec la même adresse sont sur la même fiche.

**Les demandes des familles.** Depuis son lien personnel, une famille peut cliquer sur **« Demander mes données ou
leur effacement »** et choisir : recevoir une copie de ses données, faire corriger une information (elle précise
laquelle) ou faire effacer ses données. La demande vaut pour toute la fiche. Chaque demande envoie un **e-mail** aux
administrateurs qui ont l'habilitation « Toutes les coordonnées » : type de demande et date limite de réponse, sans
nom ni coordonnée de la famille. En haut de la rubrique, la liste **« Demandes des familles à traiter »** les montre,
la plus ancienne d'abord, avec la date limite (un mois après la demande) ou **« En retard »** ; l'accueil de
l'administration en donne le nombre. Chaque ligne ouvre la fiche, où un encadré rappelle la demande, les précisions de
la famille et ce qu'il faut faire :

- **copie** : « Exporter ses données » (§7.2) ; la demande est marquée traitée d'elle-même quand l'extrait est
  produit ;
- **correction** : modifiez le rendez-vous concerné, répondez à la famille, puis cliquez sur **« Marquer comme
  traitée »** ;
- **effacement** : « Anonymiser la fiche » (ci-dessous) ; la demande disparaît avec les données.

La réponse à la famille part de la messagerie du conservatoire, à l'adresse de la fiche : l'application ne l'envoie
pas. La famille voit l'état de sa demande sur son lien personnel (« En cours », puis « Traitée le … »). Une demande
traitée reste rappelée sur la fiche (« Demandes déjà traitées »), sans ses précisions, qui sont effacées. Une demande
envoyée depuis le lien personnel vient de la personne qui a reçu l'e-mail de réservation ; le numéro du dossier du
DPO reste demandé pour l'export et l'effacement.

**La fiche.** Elle montre les élèves et leurs instruments, l'adresse e-mail et les téléphones, les rendez-vous à venir
et l'historique (chaque date ouvre le rendez-vous), et la date à laquelle toute la fiche sera effacée d'elle-même si
rien ne change. En haut, deux boutons : **« Exporter ses données »** (§7.2) et **« Anonymiser la fiche »**. Chaque
ouverture d'une fiche est notée au journal des consultations (§7.3). Depuis un rendez-vous (sa fiche dans l'agenda ou
la liste des réservations), le bouton **« Fiche de la famille (données personnelles) »** y mène directement. Pour
corriger un nom ou une coordonnée (droit de rectification), modifiez le rendez-vous concerné.

**Effacer à la demande.** L'anonymisation automatique efface les données après la durée de conservation réglée dans
les paramètres (12 mois par défaut). Une famille peut demander l'effacement **plus tôt** :

1. **Avant** : vérifiez l'identité du demandeur (par exemple, la demande vient de l'adresse e-mail utilisée pour
   réserver) et demandez au DPO le **numéro du dossier** (par exemple `DPO-2026-014`).
2. **Ouvrir la fiche**, puis **« Anonymiser la fiche »**. Rien n'est encore modifié : la page dit ce qui va se passer
   (nombre de rendez-vous anonymisés, rendez-vous à venir annulés et créneaux libérés). Le détail (lignes d'historique,
   liens personnels, e-mails en attente, entrées de la liste de blocage, annulations en masse qui citent l'adresse)
   s'ouvre avec « Voir le détail de ce qui sera traité ». **Autre façon de faire**, si vous n'avez que la référence
   d'un rendez-vous ou l'adresse e-mail : le formulaire **« Rechercher une personne »**, plus bas sur la même page,
   affiche le même aperçu. Avec une référence, seul ce rendez-vous est concerné ; l'aperçu signale les autres
   rendez-vous de la même adresse, qui ne seront **pas** effacés : recherchez alors par adresse, ou passez par la
   fiche.
3. **Confirmer** : numéro du dossier (sans nom ni adresse : il figure sur le reçu et dans le journal de sécurité),
   choix pour les rendez-vous **à venir** (annulés **sans** prévenir, ou annulés **avec** un e-mail récapitulatif qui
   cite la date, l'heure et le professeur, jamais le nom de l'élève ; une réservation encore **en attente de
   confirmation par e-mail**, comme une **demande prioritaire à confirmer**, est comptée parmi les rendez-vous à venir
   (« Sera annulé » dans l'aperçu) mais n'est jamais citée dans cet e-mail, son adresse n'ayant pas été vérifiée, et
   son professeur, qui n'en avait jamais été prévenu, ne l'est pas non plus), case de confirmation. Dans les deux cas, le **professeur** de chaque rendez-vous
   à venir annulé est prévenu (s'il reçoit un e-mail à chaque événement) par un e-mail qui cite la date et l'heure,
   jamais le nom de l'élève ; son récapitulatif quotidien signale aussi l'annulation (« élève (données effacées à la
   demande de la famille) »). Si l'adresse est dans la
   **liste de blocage**, elle y reste, sauf si vous cochez « Retirer aussi cette adresse » (à décider avec le DPO :
   une adresse bloquée pour un abus peut être gardée).
4. **Code** : si votre dernière double authentification date de plus de 5 minutes, l'application redemande un code de
   votre application d'authentification (les codes de secours ne sont pas acceptés ici). Un compte Microsoft sans
   code d'application doit se déconnecter puis se reconnecter.
5. **Reçu** : après « Anonymiser définitivement », la page affiche un **reçu** (numéro, date, auteur, nombres, références des rendez-vous effacés), sans
   nom ni coordonnée de la famille (références et numéro de dossier restent des données pseudonymes). Imprimez-le ou enregistrez-le en PDF (Ctrl+P) pour le dossier du DPO. Les reçus restent
   consultables depuis la même rubrique (« Demandes traitées »).

Ce qui est effacé : nom, prénom, e-mail, téléphone et motif d'annulation sont remplacés ; l'instrument (et la classe
d'un ancien rendez-vous) n'est conservé que s'il figure dans la liste, même écrit autrement (« flute » pour « Flûte ») ; l'historique, les liens personnels et les e-mails liés
sont nettoyés. Les **statistiques anonymes** restent.

**Créneaux personnels de l'agenda** : leur titre et leur note sont écrits librement par les agents et peuvent citer la
personne (« Rendez-vous avec la maman de Léa ») ; l'effacement **ne les modifie pas**. **Avant d'effacer**, regardez
dans l'aperçu la liste « Créneaux personnels de l'agenda à vérifier » : ceux de l'agenda des professeurs concernés dont
le titre ou la note contient le prénom ou le nom de l'élève. Ouvrez chacun ; s'il concerne cette personne, corrigez-le
(« Modifier », même s'il est terminé) ou supprimez-le, puis refaites la recherche. Cette liste n'est qu'un indice : un
surnom ou une autre orthographe lui échappe, et après l'effacement le nom de l'élève n'est plus connu de
l'application. En cas de doute, parcourez l'agenda des professeurs concernés.

Les **sauvegardes** déjà faites contiennent encore les données jusqu'à leur expiration (au plus 35 jours ; copie
externe selon la durée fixée avec la DSI) : dites-le à la famille. Si une sauvegarde est **restaurée**, les effacements
faits depuis sa date sont perdus, **et leurs reçus aussi** : c'est pourquoi le reçu imprimé ou enregistré en PDF doit
être gardé **hors de l'application**, au dossier du DPO. Il liste les références des rendez-vous effacés, qui
permettent de refaire l'effacement par référence ([sauvegarde-restauration.md](../exploitation/sauvegarde-restauration.md)).

L'exploitant peut toujours effacer en ligne de commande, sur le serveur (même traitement, sans reçu dans l'interface) :

```
sudo resco-manage erase_personal_data --reference ABCD2345
sudo resco-manage erase_personal_data --email famille@exemple.fr [--cancel-future]
```

### 7.2 Répondre à une demande d'accès (extrait des données)

Sur la fiche de l'inscrit (§7.1), le bouton **« Exporter ses données »** ouvre une page qui dit ce que contient
l'extrait et demande le numéro du dossier du DPO, le format et, si besoin, un code de votre application
d'authentification (comme pour l'effacement, étape 4). L'extrait donne tout ce que l'application détient sur les
rendez-vous de la fiche : informations saisies, historique, e-mails préparés (objet et dates,
le texte d'un e-mail envoyé n'étant pas gardé), liens personnels, liste de blocage, consultations de ses coordonnées
par les agents (date et type, sans nom d'agent), actions faites depuis le site (réservation, confirmation, déplacement,
annulation) avec l'adresse IP enregistrée au journal de sécurité, durées de conservation. Deux
formats : une **page lisible** (à imprimer ou enregistrer en PDF) ou un **fichier JSON**. Rien n'est modifié ; un reçu
est gardé. Le même extrait se produit aussi depuis l'aperçu de « Rechercher une personne » (formulaire « Produire
l'extrait des données »). L'extrait contient des données personnelles : envoyez-le seulement au demandeur, ne le laissez pas sur un
poste partagé et supprimez votre copie après l'envoi.

L'extrait ne reprend pas les **créneaux personnels de l'agenda** (textes libres des agents). La page d'export signale ceux qui
contiennent le prénom ou le nom de l'élève (§7.1) : si l'un d'eux concerne la personne, joignez son titre et sa note à
votre réponse, ou corrigez-le s'il n'avait pas à la citer.

### 7.3 Le journal des consultations

Chaque affichage des **coordonnées** d'une famille (fiche ou modification d'un rendez-vous, liste des réservations,
annulation en masse, export complet, file des e-mails, fiche d'un inscrit et autres pages RGPD, adresses de la liste
de blocage) ajoute une ligne au **journal des consultations**
(**Administration > Journal des consultations**) : l'agent, la date, le type d'accès, les références des rendez-vous
affichés (ou leur nombre pour un gros export). Le journal ne contient **jamais** la donnée elle-même. Filtrez par agent,
par période ou par référence de rendez-vous ; le bouton « Exporter » produit un fichier CSV pour le DPO (l'export est
lui-même noté au journal de sécurité). Les consultations par un agent **sans** habilitation aux coordonnées ne sont
pas notées, puisqu'il ne les voit pas. La durée de conservation du journal se règle dans les paramètres (12 mois par
défaut, à valider avec le DPO).

## 8. Calendrier de vos tâches

| Quand | Quoi |
|---|---|
| Chaque semaine | Journal de sécurité ; page d'accueil de l'administration (e-mails en échec, comptes verrouillés). |
| Chaque mois | Coup d'œil au journal des consultations (volumes inhabituels, agent qui consulte hors de son activité). |
| À chaque arrivée ou départ d'un agent | Créer ou désactiver son compte (compte de l'annuaire compris : §2.6). |
| À chaque rentrée / changement de planning | Horaires, ouvertures, fermetures des professeurs ; liste des instruments. |
| Chaque trimestre | Revue des comptes et des habilitations ; revue de la liste de blocage ; vérifier avec la DSI que l'exercice de restauration a été fait. Si des comptes sont reliés à l'annuaire : revue des départs (`ldap_check --comptes`) et exercice du compte de secours (§2.6). |
| Chaque année | Relecture des mentions d'information, de la durée de conservation et du registre avec le DPO ; mise à jour de la liste des sites autorisés. |
