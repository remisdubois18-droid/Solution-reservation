# Guide de l'administrateur

> Pour le **responsable fonctionnel** de l'application (titulaire du profil Administrateur). Il explique comment mettre
> le service en route, puis le faire vivre. Aucune compétence technique n'est nécessaire ; les opérations sur le
> serveur sont l'affaire de la DSI ([guides d'exploitation](../exploitation/installation.md)).
> La connexion des agents par l'**annuaire de la collectivité** (facultative, mise en service par la DSI) est <!-- connexion:annuaire -->
> expliquée au [§2.6](#26-les-comptes-reliés-à-lannuaire-de-la-collectivité-facultatif). <!-- connexion:annuaire -->
> Ce guide se lit aussi dans l'application : menu **Mon compte** → **Aide** (ou, dans l'administration, **Que
> voulez-vous faire ?** → **Aide**), avec ceux des gestionnaires, des professeurs et des familles (à leur transmettre).

## L'essentiel en une page

- **Votre rôle** : vous avez tous les droits sur une application qui contient des données de mineurs. Ne partagez
  jamais votre compte, accordez le strict nécessaire, désactivez sans attendre le compte d'une personne qui part.
- **Mise en route**, dans cet ordre (§1) : vous connecter et activer la double authentification, faire les réglages du
  site, relire la liste des instruments, ajouter les professeurs, saisir leurs disponibilités, créer les comptes des
  agents, placer la réservation sur le site de la ville, faire un essai complet.
- **Les onglets de l'administration** : **À traiter** (la page d'arrivée : seulement ce qui demande une action),
  **Que voulez-vous faire ?**, **Professeurs**, **Comptes**, **E-mails**, **Réglages**, **Données et sécurité**.
- **Les comptes** : un profil par agent (§2.1) ; renvoyer une invitation, débloquer, réinitialiser le mot de passe ou
  la double authentification depuis la fiche du compte (§2.4). Créez dès le départ un second compte administrateur.
- **Suivre** : les e-mails envoyés (§3), le journal de sécurité (§4), les réservations parasites (§4 bis).
- **Données personnelles** : demandes des familles, fiche d'un inscrit, journal des consultations (§7).
- **Vos tâches régulières** (chaque semaine, chaque mois, chaque trimestre, chaque année) : §8.
- **Au moindre doute**, prévenez la DSI, le RSSI et le délégué à la protection des données.

## Votre rôle

L'administrateur a **tous les droits** : comptes et profils, professeurs et leurs disponibilités, réglages, formulaire
de réservation, intégration dans le site de la ville, suivi des e-mails, données et sécurité, rapports et export
complet. C'est une grande responsabilité,
car l'application contient des données de mineurs. Les règles à retenir :

- Ne partagez jamais votre compte. Chaque personne a le sien.
- Accordez le **strict nécessaire** : mieux vaut un droit de moins qu'un droit de trop.
- Désactivez sans attendre le compte d'une personne qui quitte le service, même si son compte est relié à
  l'annuaire de la collectivité (§2.6).
- Prévenez la DSI, le RSSI et le délégué à la protection des données au moindre doute
  ([incident.md](../exploitation/incident.md)).

## L'administration en un coup d'œil

Menu de gauche → **Administration**. Une rangée d'onglets, toujours la même :

| Onglet | Ce que vous y trouvez |
|---|---|
| **À traiter** | Seulement ce qui demande une action, chaque ligne avec son bouton : e-mails en échec ou en retard, comptes bloqués (bouton « Débloquer »), invitations en attente dont le lien n'est plus valable (bouton « Renvoyer l'invitation »), professeurs en « Réservation ouverte » sans aucun horaire (bouton « Ajouter des horaires habituels »), contact du conservatoire manquant, adresses de notification hors des domaines autorisés. Un nombre s'affiche sur l'onglet quand il y a quelque chose. Sinon : « Rien à traiter pour le moment. ». C'est la page d'arrivée de l'administration. |
| **Que voulez-vous faire ?** | Les tâches courantes, écrites avec des verbes et rangées par thème : Professeurs et créneaux (par exemple « Ajouter des créneaux prioritaires (examens…) »), Comptes des agents, Familles et e-mails, Site et réglages (dont « Changer un titre ou une phrase d'une page, ou un e-mail envoyé aux familles »), et **Aide** : les guides d'utilisation, lisibles dans le navigateur. Chaque tâche mène à la bonne page ; pour un professeur, la page « Pour quel professeur ? » le demande d'abord. |
| **Professeurs** | La liste des professeurs, « Changer l'ordre », « Ajouter un professeur » (§1.4). |
| **Comptes** | Les comptes des agents (§2). |
| **E-mails** | Les e-mails envoyés par le site (§3). |
| **Réglages** | Les réglages du site, un sujet par page (§1.2), les textes du site (§1.2 bis) et le formulaire de réservation (§1.3). |
| **Données et sécurité** | Demandes des familles, adresses bloquées, journal des consultations, journal de sécurité, conservation des données, informations aux familles, sécurité des connexions, et le lien vers l'export complet des données (§4, §4 bis, §7). |

Dans chaque liste (professeurs, comptes, e-mails, instruments), une ligne a **une action principale** (par exemple
« Ouvrir la fiche ») et un menu **« Autres actions »** pour le reste.

## 1. Mise en route : la liste de contrôle

Avant d'ouvrir le service au public, faites ces huit étapes **dans cet ordre**.

| # | Étape | Où | Fait ? |
|---|---|---|---|
| 1 | Vous connecter et activer la double authentification | Page de connexion | ☐ |
| 2 | Faire les réglages du site | Administration → **Réglages** | ☐ |
| 3 | Relire la liste des instruments | Administration → **Réglages** → **Formulaire de réservation** | ☐ |
| 4 | Ajouter les professeurs | Administration → **Professeurs** | ☐ |
| 5 | Saisir les disponibilités de chaque professeur | Administration → **Professeurs** → fiche du professeur → **« Disponibilités »** (ou menu **Disponibilités**) | ☐ |
| 6 | Créer les comptes des agents | Administration → **Comptes** | ☐ |
| 7 | Placer la réservation sur le site de la ville | Administration → **Réglages** → **Intégration** | ☐ |
| 8 | Faire un essai complet (réserver, recevoir l'e-mail, déplacer, annuler) | Site public | ☐ |

### 1.1 Se connecter pour la première fois

La DSI crée votre compte. Allez sur **[adresse du site]/gestion/**, saisissez votre e-mail et votre mot de passe,
puis **activez la double authentification** : installez une application d'authentification sur votre téléphone
(par exemple FreeOTP ou Aegis), scannez le code QR affiché, saisissez le code à six chiffres. Le compte créé par la
DSI sur le serveur permet cette première activation avec le seul mot de passe pendant 24 heures ; au-delà, la page vous
envoie un lien d'activation par e-mail. La page suivante affiche **vos 10 codes de secours**, une seule fois :
imprimez-les (bouton « Imprimer les codes » : l'impression ne contient que les codes) ou recopiez-les, et rangez-les à
part de votre téléphone (pour un administrateur, idéalement au coffre convenu avec la DSI). Chacun vous connecte une fois sans
téléphone. Sans téléphone ni code de secours, vous ne pouvez plus vous connecter (un autre administrateur peut alors
réinitialiser votre double authentification ; s'il n'y en a pas, la DSI peut le faire). Menu « Mon compte » en haut
à droite, puis « Mes codes de secours » : nombre de codes restants et génération de nouveaux codes (avec le code de
votre application).

Un compte administrateur peut être un compte local (mot de passe propre à l'application) ou, si la DSI a mis en
service la connexion par l'annuaire ou par le compte Microsoft, un compte de l'annuaire ou un compte Microsoft. Mais
il reste toujours **au moins un administrateur actif en compte local** : c'est le compte de secours quand l'annuaire
ou Microsoft ne répond plus (§2.6). L'application refuse de retirer ce dernier administrateur local (changement de
profil, désactivation, suppression ou passage à l'annuaire).

> **Conseil** : créez dès le départ **un second compte administrateur** (par exemple pour un suppléant désigné par
> la direction). Le projet est exposé au risque d'un seul administrateur, sans suppléant : un second compte évite une
> impasse en cas d'absence ou de perte du téléphone.

### 1.2 Les réglages du site

Administration → **Réglages**. La page liste les sujets, avec leurs valeurs actuelles ; chaque sujet est une page
courte avec son propre bouton **« Enregistrer »**, qui n'enregistre que les réglages de cette page (rien d'un autre
sujet ne change). Sous chaque réglage, une phrase dit quoi faire ; le reste des explications est derrière **« En
savoir plus »**. Si vous quittez la page (lien **« Tous les réglages »**) sans avoir enregistré vos modifications, une
fenêtre vous propose « Enregistrer », « Quitter sans enregistrer » ou « Rester sur cette page ». Les changements sont
immédiats.

| Sujet | Où |
|---|---|
| Formulaire de réservation | Réglages (§1.3) |
| Réservation et rappels | Réglages |
| Établissement et contact | Réglages |
| Intégration | Réglages (§6) |
| Déclaration d'accessibilité | Réglages |
| Textes du site | Réglages (§1.2 bis) |
| Conservation des données | Données et sécurité |
| Informations aux familles | Données et sécurité |
| Sécurité des connexions | Données et sécurité |

| Réglage (sujet) | Quoi mettre | Conseil |
|---|---|---|
| Nom de l'établissement, nom du service (Établissement et contact) | « Conservatoire de Montluçon », « Réservation de créneaux » | Affichés aux familles et dans les e-mails. |
| Adresse e-mail et téléphone de contact (Établissement et contact) | Ceux du secrétariat | **À renseigner avant l'ouverture (au moins l'un des deux).** Proposés aux familles pour toute question et chaque fois qu'elles ne peuvent pas réserver ou modifier en ligne (aucun professeur, aucun créneau, réservation refusée, délai dépassé, lien personnel inutilisable, e-mails) : le téléphone est un lien d'appel, l'e-mail un lien d'écriture. Vides, ces pages disent seulement « adressez-vous directement au conservatoire », l'onglet « À traiter » le signale (bouton « Renseigner le contact »), et la vérification de l'installation par la DSI le rappelle aussi. |
| Réservations ouvertes à l'avance (jours) (Réservation et rappels) | 180 (de 1 à 730) | Jusqu'à quand une famille peut réserver. |
| Rendez-vous à venir par adresse e-mail (Réservation et rappels) | 0 (sans limite) | **Laissez 0** : une famille peut avoir plusieurs enfants. Si vous fixez une limite, les variantes « prenom+lea@… » comptent avec « prenom@… », et deux demandes simultanées ne peuvent pas la dépasser. |
| Délai minimal avant un rendez-vous réservé en ligne (heures) (Réservation et rappels) | 0 = aucun délai | Une famille ne peut pas réserver en ligne (ni déplacer par son lien personnel) un rendez-vous qui commence dans moins de ce nombre d'heures : ces créneaux ne lui sont plus proposés. Un agent peut toujours saisir un rendez-vous dans ce délai depuis l'agenda. |
| Délai limite de modification par la famille (heures) (Réservation et rappels) | 0 = jusqu'au dernier moment | Par exemple 24 pour empêcher les annulations de dernière minute. |
| Rappel avant le rendez-vous (heures) (Réservation et rappels) | 24 (0 = aucun rappel) | Une réservation trop tardive pour son rappel reçoit seulement sa confirmation. |
| Exiger la confirmation par e-mail des réservations en ligne (Réservation et rappels) | **Décoché** (par défaut) | À cocher si des réservations parasites (robots, fausses adresses) se répètent. Une réservation faite en ligne reste « En attente de confirmation » jusqu'à ce que la famille clique sur le lien reçu par e-mail : le créneau est bloqué, mais le professeur n'est prévenu (et le rendez-vous n'entre dans les rapports) qu'à la confirmation. Sans confirmation à temps, elle est annulée automatiquement. Les rendez-vous saisis par un agent ne sont jamais concernés. Voir §4 bis. |
| Délai de confirmation (minutes) (Réservation et rappels) | 30 (de 10 à 1440 ; vide = 30) | Temps laissé aux familles pour confirmer, jamais au-delà du début du rendez-vous. Plus long : moins de familles prises de court ; plus court : un créneau bloqué par un robot est libéré plus vite. |
| Créneaux prioritaires : délai de remplacement proposé (heures) (Réservation et rappels) | 48 (de 1 à 720 ; vide = 48) | Valeur proposée dans le formulaire des **créneaux prioritaires** : un élève prioritaire peut prendre la place d'un élève qui a répondu « Non » jusqu'à ce nombre d'heures avant le rendez-vous. Le professeur ou le gestionnaire la règle pour chaque ajout (ou choisit « Pas de remplacement ») ; la changer ici ne modifie pas les créneaux prioritaires déjà enregistrés. |
| Sites autorisés à afficher la réservation (Intégration) | Voir §6 | Une adresse par ligne, en https. |
| Déclaration d'accessibilité | État « non conforme » tant qu'aucun audit n'a été fait ; toutes les autres mentions vides | Après un audit RGAA (fait par un prestataire ou par la collectivité, pas par le logiciel), recopiez ce que donne son rapport : l'état, la date, les résultats (taux de conformité), le nom des auditeurs, les contenus non accessibles (non-conformités, dérogations pour charge disproportionnée, contenus non soumis), l'environnement de test (navigateurs et aides techniques), les outils et les pages vérifiées ; puis les adresses du schéma pluriannuel et du plan d'action de l'année publiés par la collectivité (la même adresse deux fois si le plan est publié sur la page du schéma). Environnement de test, outils et pages : un élément par ligne, affiché en liste. N'inventez rien : une mention vide n'est pas affichée, ou la page dit qu'elle sera publiée. Tant qu'il manque une mention exigée par le modèle de déclaration du RGAA 4.1, la page du réglage l'indique en haut (« La déclaration d'accessibilité est incomplète », avec un lien vers chaque champ) et la liste des réglages affiche « N mentions à compléter ». La page « Accessibilité » et la mention « Accessibilité : … » du pied de page suivent aussitôt. |
| Conservation des données personnelles (mois) (Conservation des données) | 12 | Durée retenue par le délégué à la protection des données : ne la changez qu'avec son accord. Chaque nuit, les rendez-vous terminés depuis ce délai sont rendus anonymes automatiquement : noms, e-mails et téléphones sont effacés ; les statistiques anonymes restent (instrument, statut, dates). |
| Conservation des journaux (mois) (Conservation des données) | 12 | Durée retenue par le délégué à la protection des données. |
| Conservation du journal des consultations (mois) (Conservation des données) | 12 (de 1 à 60 ; vide = 12) | Durée retenue par le délégué à la protection des données. Durée pendant laquelle on garde la trace des agents qui ont consulté les coordonnées des familles (§7.3). |
| Conservation des adresses bloquées (mois) (Conservation des données) | 12 (de 1 à 120 ; vide = 12) | Durée retenue par le délégué à la protection des données. Une adresse e-mail bloquée est débloquée automatiquement après ce délai ; les domaines restent bloqués jusqu'à ce que vous les débloquiez (§4 bis). |
| Responsable du traitement (Informations aux familles) | Montluçon Communauté | Nommé sur la page « Confidentialité » (« Montluçon Communauté est le responsable du traitement ») et dans l'encadré du délégué. Obligatoire. |
| Contact du délégué à la protection des données (Informations aux familles) | dpo@montlucon-communaute.fr | Affiché dans un encadré en haut de la page « Confidentialité », bien visible (même si vous avez écrit vos propres mentions), puis dans « Quels sont vos droits ? », sous le formulaire de réservation, sur la page de demande du lien personnel et en bas des e-mails aux familles. Une adresse e-mail devient un lien cliquable. Vide : la page invite à demander ses coordonnées au conservatoire. |
| Domaines autorisés pour les adresses de notification des professeurs (Informations aux familles) | Vide (toutes les adresses acceptées) | **Facultatif.** Les e-mails aux professeurs citent le nom et l'instrument des élèves. Vide (choix retenu par défaut), toutes les adresses de notification sont acceptées, y compris une messagerie personnelle, et la page « Confidentialité » le dit aux familles. Si vous indiquez un domaine (par exemple `montlucon.fr`), seules les adresses qui s'y terminent (sous-domaines compris) reçoivent ces e-mails, et un professeur ne peut plus en choisir une autre dans « Mes notifications » ; une adresse déjà enregistrée hors de la liste ne reçoit plus rien (la règle est vérifiée à chaque envoi, messages déjà en attente compris ; aucune adresse n'est modifiée) : la page et l'onglet « À traiter » le signalent, la page liste ces professeurs, avec un lien vers leur fiche, et la page « E-mails » donne la raison de chaque message non envoyé. Tant que le réglage est vide, la page le dit (« Aucun domaine indiqué : aucune restriction ») et indique les domaines des adresses de notification enregistrées et leur nombre ; la vérification de l'installation par la DSI le rappelle. |
| Mentions d'information sur les données personnelles (Informations aux familles) | Texte validé par le délégué à la protection des données | Vide = texte standard (il reprend les durées réglées ici et celles de l'installation : sauvegardes, journal du serveur). Paragraphes séparés par une ligne vide. Avec votre propre texte, la page ajoute toujours à la suite une partie « Pour exercer vos droits » (lien personnel, coordonnées du conservatoire et du délégué) : inutile de la répéter. |
| Déconnexion après inactivité (minutes) (Sécurité des connexions) | 30 (de 5 à 240 ; vide = 30) | Un agent qui n'utilise plus l'espace agents pendant ce délai est déconnecté automatiquement et lit « Votre session a expiré par inactivité ». Deux minutes avant, une fenêtre le prévient et lui propose « Rester connecté(e) » ; s'il était en train de remplir un formulaire, sa saisie lui est remise après sa reconnexion. À valider avec le RSSI ; plus court protège mieux un poste laissé ouvert, mais oblige à se reconnecter plus souvent. Une session ne dure jamais plus de 8 heures. Sans effet sur les familles et le site public. |
| Sessions simultanées par agent (Sécurité des connexions) | 3 (de 1 à 10 ; vide = 3) | Nombre d'appareils sur lesquels un même agent peut être connecté en même temps. À la connexion de trop, la session la plus ancienne est fermée (l'agent n'est jamais empêché de se connecter). Chaque agent voit et ferme ses sessions depuis « Mon compte → Mes sessions » (en haut à droite). 1 = un seul poste à la fois ; à valider avec le RSSI. |

### 1.2 bis Les textes du site

Administration → **Réglages** → **Textes du site**. Cette page change, sans aucune connaissance technique, les textes
que voient les familles :

- les titres et les phrases principales des pages de réservation (accueil, choix du créneau, formulaire, réservation
  enregistrée), de la page du lien personnel et de l'annulation ;
- un **message d'information** en haut de l'accueil et du choix du créneau (par exemple « Pas de rendez-vous pendant
  les vacances de Noël. ») : vide au départ, rien n'est affiché ;
- les **motifs d'annulation** proposés aux familles, un par ligne (« Autre » est toujours proposé en dernier) ;
- la première ligne (« Bonjour, ») et la phrase du bas de tous les e-mails ; l'objet et la phrase principale des
  e-mails « Rendez-vous confirmé », « À confirmer », de rappel, « Rendez-vous déplacé » et « Rendez-vous annulé ».

**Qui peut s'en servir.** Un administrateur qui a, en plus, le droit **« Modifier les textes du site »**, décoché au
départ. Il se donne dans la fiche du compte, comme les autres droits (§2.2) : **Comptes**, **« Ouvrir la fiche »** sur
la ligne de la personne (ou sur la vôtre), cochez **« Modifier les textes du site »** dans « Textes du site », puis
**« Enregistrer les modifications »**. La page des textes s'ouvre aussitôt. Décochez la case pour retirer le droit. Il ne concerne que
les comptes Administrateur : pour un autre profil, la case est retirée à l'enregistrement. Sans ce droit, la page
« Textes du site » dit comment l'obtenir. Chaque droit donné ou retiré est noté au journal de sécurité
(« Modifier les textes du site : non → oui »).

**Modifier un texte.** Cliquez sur **« Modifier »** à côté du texte. Le texte d'origine est rappelé sous le champ.
Écrivez le nouveau texte, puis **« Enregistrer »** : il s'affiche aussitôt sur le site, et dans les e-mails préparés
à partir de ce moment. **« Voir la page »** ouvre la page dans un nouvel onglet pour vérifier.

- Les objets d'e-mail peuvent contenir `{date}` (le jour du rendez-vous) et `{heure}` (l'heure de début), remplacés à
  l'envoi. Tout autre mot entre accolades est refusé, avec un message qui dit lesquels sont permis.
- Un titre tient sur une ligne ; une phrase peut avoir plusieurs paragraphes (une ligne vide entre deux).
- Motifs d'annulation : un par ligne, 10 au plus. Le motif choisi est noté dans l'historique du rendez-vous et dans
  l'e-mail au professeur. Si vous retirez « Maladie », l'aide de la page d'annulation n'en parle plus.

**Revenir en arrière.** Sur la page du texte, **« Remettre le texte d'origine »** remet le texte livré avec
l'application. Chaque changement est noté au journal de sécurité (« Texte du site modifié », avec l'ancien et le
nouveau texte) : on retrouve toujours ce qui a été écrit, quand et par qui. La liste montre, pour chaque texte, s'il
est d'origine ou modifié (date et auteur).

**Ce qui ne se change pas ici.** Les phrases qui dépendent des réglages ou de la situation d'un rendez-vous (délais,
confirmation par e-mail, créneaux prioritaires…), les libellés des champs du formulaire et le reste des e-mails. Le nom
de l'établissement et son contact, les délais, les instruments, les pages Confidentialité et Accessibilité ont leurs
propres réglages (§1.2, §1.3). L'apparence (couleurs, symbole en haut des pages) fait partie de l'application : la
changer demande une nouvelle version.

### 1.3 Le formulaire de réservation (instruments)

Administration → **Réglages** → **Formulaire de réservation**. Cet espace ne contient que ce que les familles
remplissent : la liste **Instruments**, c'est-à-dire les choix de la liste déroulante « Instrument » du formulaire de
réservation, pour les familles comme pour les agents. La liste est déjà remplie à l'installation, dans cet ordre :
Flûte traversière, Hautbois, Basson, Saxophone, Clarinette, Trompette, Cor, Tuba, Trombone, Violon, Alto, Contrebasse,
Percussions, Art dramatique, Piano, Chant. Un instrument que vous aviez déjà ajouté n'est pas ajouté une seconde fois.

**Si vous aviez déjà une liste avant la mise à jour**, vos instruments gardent leur place et leur état, et les
nouveaux sont ajoutés à la fin. Relisez donc la liste une fois :

- remettez dans le formulaire ceux que vous voulez proposer et qui sont marqués **« Retiré »** (« Autres actions » →
  **« Remettre dans le formulaire »**) : un instrument que vous aviez retiré le reste, même s'il fait partie de la
  liste ci-dessus ;
- supprimez les doublons (par exemple « Flûte » à côté de « Flûte traversière ») ;
- remettez l'ordre voulu avec **« Changer l'ordre »**.

Chaque ligne donne le nom, l'état (**« Proposé »** ou **« Retiré »**) et le nombre de rendez-vous, avec :

- **Ajouter** : saisissez le libellé (« Guitare ») sous la liste, puis **« Ajouter »**. Il apparaît à la fin. Un
  instrument déjà dans la liste n'est pas accepté une seconde fois, même écrit autrement (« Flute » à côté de
  « Flûte ») : pour changer son écriture, utilisez **« Modifier »** sur sa ligne.
- **Modifier** (action principale de la ligne) : corrige le libellé. Les rendez-vous déjà pris gardent l'ancien
  libellé.
- **« Autres actions »** → **« Retirer du formulaire »** : l'instrument n'est plus proposé, pour un temps
  (**« Remettre dans le formulaire »** le remet). Aucune confirmation : l'action se défait d'un clic.
- **« Autres actions »** → **« Supprimer cet instrument »** : retire l'instrument de la liste. S'il est déjà utilisé,
  les rendez-vous qui l'ont gardent leur libellé (fiche, rapports, exports) ; pour le proposer de nouveau, ajoutez-le
  avec le même libellé. Pour le retirer seulement pour un temps, choisissez plutôt « Retirer du formulaire ».
- **« Changer l'ordre »** : une page avec **« Monter »** et **« Descendre »** sur chaque ligne ; l'ordre est celui de
  la liste déroulante.

La colonne « Utilisation » compte aussi les rendez-vous où l'instrument est écrit autrement, par exemple saisi
librement autrefois sans accent ni majuscule (« flute » compte pour « Flûte ») : c'est le même instrument. Les pages
« Modifier » et « Supprimer » donnent alors les libellés tels qu'ils sont enregistrés dans ces rendez-vous.

Les rendez-vous ne changent jamais quand vous modifiez la liste. Si vous retirez ou supprimez tous les instruments,
le champ redevient une zone de texte libre (la réservation reste possible).

La **classe** n'est plus demandée, ni aux familles, ni aux agents. Les classes saisies pour les anciens rendez-vous
restent dans leur historique et dans l'export complet des données.

### 1.4 Les professeurs

Administration → **Professeurs**. Une ligne par professeur : son état (**« Réservation ouverte »** ou **« Hors
réservation »**), « Aucun horaire », « Sans compte », sa discipline, la durée de ses rendez-vous et le nombre de
rendez-vous à venir. Action principale : **« Ouvrir la fiche »**. **« Autres actions »** : **« Disponibilités »**,
**« Ajouter des horaires habituels »** (seulement s'il n'en a aucun), **« Ajouter des créneaux prioritaires »**,
**« Fermer une période »**, **« Retirer de la réservation »** (ou **« Remettre dans la réservation »**). Le bouton
**« Changer l'ordre »**, au-dessus de la liste, ouvre une page avec **« Monter »** et **« Descendre »** : c'est l'ordre
dans lequel les familles voient les professeurs.

**Ajouter un professeur** : depuis cette liste, ou depuis l'agenda (**« Ajouter ou modifier »** → **« Un
professeur »**). Sur un site qui n'a encore aucun professeur, l'agenda garde sa grille et son menu et vous propose de
commencer par là. Quatre groupes de champs.

- **Identité** : nom affiché (« Alice Martin », tel que les familles le voient) et discipline (« Violon »).
- **Rendez-vous et affichage** : **durée d'un rendez-vous** (de 5 à 240 minutes ; c'est sa durée habituelle, celle
  des créneaux proposés quand ses horaires n'en disent pas d'autre), **couleur** dans l'agenda (assez foncée pour que
  le texte blanc reste lisible), et la case **« Réservation ouverte aux familles »**. À l'ajout, elle est **cochée** :
  le professeur apparaît tout de suite aux familles, mais sans aucun créneau tant que ses horaires ne sont pas ajoutés
  (« Aucun horaire » dans la liste, ligne dans « À traiter »). Pour ouvrir la réservation plus tard, décochez-la : la
  fiche reste **« Hors réservation »** jusqu'à ce que vous choisissiez **« Remettre dans la réservation »**, en haut
  de sa fiche. Le nouveau professeur passe en dernier dans l'ordre.
- **Compte de l'espace agents** (à l'ajout seulement) : **adresse e-mail professionnelle** du professeur
  (obligatoire), case **« Voir aussi tous les agendas de ses collègues (sans les gérer) »** (décochée : il ne voit
  que son agenda) et **coordonnées des familles** de ses rendez-vous. Le compte (profil Professeur, relié à ce
  professeur) est créé en même temps : sans compte, le professeur ne peut ni confirmer, ni déplacer, ni annuler ses
  rendez-vous. Si la DSI a mis en service la connexion par l'annuaire ou par le compte Microsoft, choisissez aussi le
  **« Mode de connexion »**, comme pour « Créer un compte » (§2.3 et §2.6) :
  - **Compte local** : le professeur reçoit une **invitation** pour choisir son mot de passe ;
  <!-- connexion:annuaire -->
  - **Annuaire de la collectivité** : laissez **« Adresse dans l'annuaire »** vide si c'est l'adresse e-mail saisie
    au-dessus. L'application cherche le professeur dans l'annuaire ; le message de confirmation donne le nom de
    l'entrée trouvée (**vérifiez que c'est bien lui**). Il reçoit un **e-mail d'activation** : il y saisit le mot de
    passe de sa session, puis active sa double authentification ;
  <!-- /connexion:annuaire -->
  - **Compte Microsoft de la collectivité** : saisissez son « ID d'objet » (§2.7). Il reçoit un e-mail d'activation. <!-- connexion:microsoft -->

  Sans annuaire ni Microsoft, le compte est un compte local, avec une invitation. **La personne a déjà un compte** (même
  adresse e-mail, par exemple un administrateur qui enseigne aussi) : la page le dit, avec le nom et le profil du
  compte, et propose la case **« Relier ce professeur à ce compte »** ; cochez-la, puis **Ajouter ce professeur**. La
  fiche est reliée à ce compte, sans nouveau compte ni invitation : la personne se connecte comme d'habitude. Un
  compte Lecteur devient Professeur (avec les deux choix ci-dessus) ; un administrateur ou un gestionnaire garde son
  profil et ses droits (un gestionnaire limité à certains agendas reçoit aussi celui-ci). Un compte déjà relié à un
  autre professeur est refusé.
- **Notifications** : adresse e-mail de notification (laissée vide à l'ajout : celle du compte est reprise, si elle
  est dans les domaines autorisés ; vidée plus tard sur sa fiche, aucun e-mail n'est envoyé au professeur), « Un
  e-mail à chaque rendez-vous pris, déplacé ou annulé », « Un récapitulatif quotidien » et son heure. Aucun e-mail ne
  part vers une adresse hors des domaines autorisés, ni après le départ du professeur (son compte Professeur
  désactivé), même un e-mail resté en attente après une panne : la fiche le signale, et la page « E-mails » le marque
  « Plus à jour ». Un professeur sans compte Professeur reste prévenu, même si le compte d'un gestionnaire qui lui est
  rattaché est désactivé. Une adresse déjà enregistrée hors des domaines autorisés n'empêche pas d'enregistrer les
  autres champs de la fiche. Quand un professeur change lui-même son adresse, le journal de sécurité garde le domaine
  de la nouvelle adresse.

**La fiche d'un professeur** commence par son état, **« Durée habituelle : 30 minutes · Changer »** (« Changer »
ouvre la partie « Durée d'un rendez-vous » de ses Disponibilités : la durée ne se règle qu'à cet endroit ; si certains
de ses horaires ont leur propre durée, une phrase le dit dessous, par exemple « Certains horaires ont leur propre
durée : 15 minutes, 1 heure »), le nombre de rendez-vous à venir, puis les boutons **« Disponibilités »**, **« Ajouter des créneaux prioritaires »** et **« Retirer
de la réservation »**. Le formulaire dessous ne garde que l'identité, la couleur dans l'agenda et les notifications.

**Retirer de la réservation** : les familles ne peuvent plus réserver avec ce professeur ; ses rendez-vous restent.
Son état devient **« Hors réservation »**. Aucune confirmation n'est demandée : **« Remettre dans la réservation »**
défait l'action d'un clic (état **« Réservation ouverte »**). Les listes de professeurs (comptes, statistiques,
Disponibilités) ajoutent « (hors réservation) » après son nom.

**Passer de 1 à plusieurs professeurs** ne demande rien d'autre que d'ajouter ces fiches.

La liste signale **« Sans compte »** un professeur ajouté avant cette règle. Sa fiche propose alors **« Créer un
compte »** (partie « Compte de l'espace agents ») : le formulaire « Créer un compte » s'ouvre, déjà rempli (profil
Professeur, ce professeur, son nom, son agenda seulement et les coordonnées des familles de ses rendez-vous, comme à
l'ajout).

La liste signale aussi **« Aucun horaire »** un professeur qui n'a ni horaire habituel de la semaine en cours ou à
venir, ni créneaux ponctuels à venir : aucun créneau n'est proposé pour lui. L'onglet « À traiter » donne une ligne
par professeur en « Réservation ouverte » sans aucun horaire, avec le bouton **« Ajouter des horaires habituels »**, et la
page de ses Disponibilités le dit en haut.

Un professeur qui a des rendez-vous **ne peut pas être supprimé** : choisissez « Retirer de la réservation » pour que
les familles ne puissent plus réserver avec ce professeur (ses rendez-vous restent). **Professeur ajouté par erreur** (faute de frappe, doublon) : tant qu'il n'a
aucun rendez-vous et que son compte n'a jamais servi (invitation en attente, aucune connexion), sa fiche propose
**« Supprimer ce professeur et son compte… »** ; l'invitation déjà envoyée cesse de fonctionner, et le journal de
sécurité garde le nom et l'adresse du compte supprimé. Un compte qui a déjà servi ne part pas avec le professeur :
désactivez-le, puis supprimez-le si besoin depuis sa fiche (§2.4 bis). Si ce compte doit servir à autre chose, changez
son profil ou retirez-lui ce professeur associé. Dans les deux cas, la fiche du professeur propose ensuite
**« Supprimer ce professeur… »**, tant qu'il n'a aucun rendez-vous.

### 1.5 Les disponibilités

Pour chaque professeur : bouton **« Disponibilités »** de sa fiche (ou menu **Disponibilités**). En haut de la page,
quatre boutons : « Ajouter des horaires habituels », « Ajouter des créneaux ponctuels », « Ajouter des créneaux
prioritaires », « Fermer une période ». Dessous : la **durée d'un rendez-vous** (« 30 minutes · Changer »), les
**horaires habituels**, les **créneaux ponctuels**, les **créneaux prioritaires**, les **fermetures** (bouton
« Rouvrir ») et l'**aperçu** replié des créneaux libres des 4 prochaines semaines : c'est ce que verront les familles.
Voir le [guide du professeur, §8](guide-professeur.md#8-vos-disponibilités) pour le détail. Un professeur sans horaire
n'a aucun créneau.

**Des durées différentes selon les heures.** Chaque horaire habituel et chaque ajout de créneaux ponctuels ou
prioritaires a sa **« Durée d'un rendez-vous »** : « Durée habituelle du professeur » ou « Autre durée ». Exemple :
rendez-vous de 30 minutes en général, mais chaque mardi des créneaux de 15 minutes de 09:00 à 12:00, puis des créneaux
d'une heure de 14:00 à 16:00 : ajoutez deux horaires habituels le mardi, l'un en « Autre durée : 15 minutes », l'autre
en « Autre durée : 60 minutes ». Les familles voient la durée de chaque créneau, et un rendez-vous dure la durée de son
créneau. Des créneaux ponctuels ou prioritaires ne se mettent jamais sur des heures déjà ouvertes avec une autre
durée : s'il n'y a qu'une durée en place sur ces heures, le formulaire la propose, à vérifier puis à enregistrer ; s'il
y en a plusieurs, ou si quelques dates seulement d'une série sont concernées, son message dit quelles heures ou quelles
dates changer. Deux horaires habituels en vigueur le même jour ne se chevauchent jamais : le formulaire demande
d'autres heures. Des horaires habituels ajoutés ou modifiés par-dessus des créneaux ponctuels ou prioritaires d'une
autre durée sont, eux, enregistrés, après confirmation. **Avant d'enregistrer**, le formulaire des horaires habituels
prévient quand des créneaux libres déjà proposés aux familles changeraient de durée : rien n'est enregistré, la liste
des dates et heures concernées s'affiche avec l'ancienne et la nouvelle durée (« mardi 8 décembre 2026, de 14:00 à
16:00 : rendez-vous de 30 minutes au lieu d'une heure. »), puis **« Enregistrer quand même »**, ou corrigez les heures
ou la durée. Les rendez-vous déjà pris gardent leur durée ; si la liste change entre-temps, elle est montrée de
nouveau avant d'enregistrer. Pour un professeur hors réservation, les familles ne voient aucun de ses créneaux : ses
horaires habituels sont enregistrés directement. Une fois ces horaires enregistrés, un message le signale aussitôt, et
la page Disponibilités aussi, sur la ligne des créneaux concernés, avec quoi faire (modifier ces créneaux, ou les
horaires habituels de ce jour-là). Des créneaux ponctuels qui chevauchent ou touchent les horaires habituels suivent leur découpage : si leurs heures n'y tombent pas,
le formulaire propose des heures ajustées, à vérifier puis à enregistrer ; après un changement d'horaire ou de durée,
les créneaux à ajuster sont signalés dans la liste (guide du professeur, §8).

**Créneaux prioritaires** (par exemple pour les élèves qui préparent un examen) : voir le guide du professeur, §8.
Ils se créent, se modifient et se suppriment aussi depuis l'agenda, et depuis « Que voulez-vous faire ? » →
« Ajouter des créneaux prioritaires (examens…) ». Le texte « proposé en priorité aux… » est lu par les familles : il ne
doit jamais désigner une donnée sensible (santé, handicap…). La réponse des familles est une donnée personnelle : elle
figure dans l'extrait remis à une famille, et l'anonymisation comme l'effacement à la demande l'effacent (registre
des traitements à jour).

**Depuis l'agenda**, vous pouvez aussi tout faire : le bouton **« Ajouter ou modifier »**, au-dessus de l'agenda,
réunit l'ajout d'un rendez-vous, de créneaux ponctuels ou prioritaires, d'une fermeture, d'un créneau personnel ou
d'horaires habituels, d'un professeur (**« Un professeur »**, pour l'administrateur seulement), et la modification
des horaires habituels, des créneaux, des fermetures, de la durée des rendez-vous et des catégories. La grille et ce
bouton restent affichés même quand la semaine est vide ou passée, et même avant le premier professeur ; un clic sur une heure, un créneau libre ou des heures fermées ouvre « Que voulez-vous
faire ? » (nouveau rendez-vous, fermer ou rouvrir, ajouter des créneaux ponctuels ou prioritaires, créneau personnel,
« Modifier les horaires habituels du mardi ») ; voir le [guide du professeur, §3](guide-professeur.md#3-lagenda). L'affichage de l'agenda (couleurs,
contenu des cases, heures et jours) se règle **par chaque agent pour lui-même** (« Personnaliser mon agenda ») : il
n'y a aucun réglage commun à faire pour vos collègues. Chacun y choisit aussi la hauteur des heures dans la grille, par
exemple « Normale, sans agrandissement » pour garder la même hauteur toutes les semaines.

**Catégories communes.** **« Ajouter ou modifier »** → **« Les catégories de l'agenda »** au-dessus de l'agenda (ou
« Que voulez-vous faire ? » → « Créer une catégorie commune à tous les agendas ») : vous seul créez, renommez, recolorez
ou supprimez les catégories **communes à tous les agendas** (« Concert », « Audition »…) ; chaque professeur, et chaque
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
« Prévenir la famille par e-mail » ; une fermeture déplacée n'annule aucun rendez-vous. Tirer le bas d'un rendez-vous (ou le bouton « Changer la durée » de son détail) change sa durée, seulement si rien n'occupe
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

Administration → **Comptes**. La recherche et le filtre « État » (Actifs, Désactivés, Invitation en attente, Bloqués,
Double authentification à configurer) retrouvent un compte. Chaque ligne a l'action principale **« Ouvrir la
fiche »** et un menu **« Autres actions »** qui ne propose que ce qui a un sens dans l'état du compte (par exemple
« Débloquer » pour un compte bloqué).

### 2.1 Les profils

Chaque compte a un **profil**. Un profil dit, pour chaque partie de l'outil, si la personne n'y a **aucun accès**, y a
accès en **lecture** ou en **modification**. Les profils se règlent dans Administration → **Comptes** →
**« Profils »** : un tableau montre côte à côte ce que permet chaque profil, et chaque profil s'ouvre pour être
modifié (bouton **« Modifier »**) ou servir de modèle à un nouveau (bouton **« Copier »**).

Cinq profils existent au départ (version 1.4.0). Depuis cette version, l'administration se règle aussi élément par
élément : fiches des professeurs, comptes des agents, réglages du site, données personnelles (§2.2 bis). La mise à
jour 1.4.0 passe les gestionnaires existants sur le nouveau profil Gestionnaire (qui a toutes les coordonnées) et crée
le profil DPO (aucun compte ne l'a au départ) :

| Profil | En bref |
|---|---|
| **Administrateur** | Tous les droits, y compris ce qui n'est qu'à lui : profils, comptes d'administrateur et de délégué à la protection des données (DPO), textes du site, sécurité des connexions, « Voir comme », export complet. |
| **Gestionnaire** | Tous les agendas (rendez-vous, disponibilités, rapports), les professeurs (ajouter, modifier, retirer, supprimer), les comptes des agents (créer, modifier, désactiver, supprimer, aider) et les réglages du site, e-mails et adresses bloquées. Il voit les comptes d'administrateur et de DPO sans pouvoir y toucher, ne touche pas à son propre compte et ne donne jamais un profil qui a plus de droits que le sien. Ni textes du site, ni profils, ni données personnelles. |
| **Professeur** | Modifie son agenda ; consulte ceux de ses collègues, tous ou ceux choisis dans son compte, et peut y réserver un créneau libre. |
| **Lecteur** | Consulte tout en lecture (agendas, statistiques, fiches des professeurs) et peut réserver un créneau libre. Pour une consultation seule (accueil, contrôle interne, remplaçant), créez un profil en Lecture avec « Saisir un rendez-vous sur un créneau libre » sur Non. |
| **DPO** | Délégué à la protection des données : demandes des familles (copie, effacement), fiche d'un inscrit, anonymisation, conservation des données, informations aux familles, journal des consultations. Ni agenda, ni réservations, ni rapports, ni journal de sécurité ; toutes les coordonnées. Seul un administrateur crée ou modifie un compte DPO. |

Vous pouvez renommer ces profils, changer leurs réglages ou en créer d'autres (par exemple « Accueil » : rendez-vous
en modification, disponibilités en lecture). **Changer un profil change les droits de tous les comptes qui l'ont** :
la page le rappelle et dit combien de comptes sont concernés. Un profil qui a encore des comptes ne peut pas être
supprimé.

**Rendez-vous saisi dans un agenda consulté.** Tout compte qui voit un agenda peut y enregistrer un rendez-vous, depuis
cet agenda (un créneau libre, ou « Nouveau rendez-vous »), sans repasser par la page d'accueil. S'il ne modifie pas
les rendez-vous de cet agenda, il ne choisit que parmi les **créneaux libres** : il ne remplace pas un rendez-vous
« Déjà réservé », ne passe pas outre un créneau personnel qui bloque les réservations, ne choisit ni catégorie ni
couleur. Le professeur est prévenu comme pour tout rendez-vous saisi par un agent. Déplacer, modifier ou annuler ce
rendez-vous reste à qui modifie les rendez-vous de l'agenda. L'historique du rendez-vous dit qui l'a saisi.

### 2.2 Ce qui se règle dans la fiche d'un compte

- **Profil** : voir §2.1 et §2.2 bis.
- **Agendas** : deux choix, **« Tous les agendas »** ou **« Ces agendas seulement »** (les professeurs cochés dans
  **« Agendas choisis »**). Ce sont les agendas que la personne **voit** ; son profil dit ce qu'elle peut y faire.
  Pour un profil qui ne modifie que **« Le sien »** (comme Professeur), « Ces agendas seulement » sans rien cocher
  (conseillé, et valeur de départ) : il ne voit **que son agenda** et ceux qu'il gère en plus ; « Tous les agendas » :
  il voit aussi, sans les modifier, tous les agendas, donc les noms des élèves de ses collègues. Son propre agenda
  n'est pas proposé dans les listes : il le voit toujours. Les longues explications sont derrière « En savoir plus ».
  Dans l'administration, « Ces agendas seulement » limite aussi ce que la personne voit et touche : les e-mails des
  rendez-vous et des professeurs de ces agendas (pas ceux des comptes d'agents), les fiches de ces professeurs, les
  comptes dont tous les agendas sont parmi les siens, et le blocage des adresses d'une annulation en masse dont tous
  les rendez-vous sont dans ces agendas. Un professeur qu'elle ajoute entre dans ses agendas. Changer l'ordre des
  professeurs, que voient toutes les familles, demande « Tous les agendas ».
- **Droits de départ d'un compte de professeur** : par « Ajouter un professeur » comme par le bouton « Créer un
  compte » de sa fiche, le compte part avec son agenda seulement et un profil qui ne modifie que le sien.
- **Agendas qu'il gère en plus** (profil qui modifie « Le sien ») : agendas de collègues dont il peut aussi modifier
  les rendez-vous et les disponibilités, comme les siens.
- **Modifier les textes du site** (administrateurs seulement, décoché au départ) : ouvre Réglages → Textes du site
  (§1.2 bis). Ne le donnez qu'aux personnes chargées des textes que voient les familles.
- **Professeur associé** : obligatoire pour un profil qui modifie « Le sien » (c'est l'agenda sur lequel la personne
  arrive). Facultatif pour les autres profils : cet agenda est alors proposé en premier sur la page des
  disponibilités, et le professeur reste prévenu par e-mail des changements faits par ce compte. Exception : un compte
  qui utilise la même adresse que l'adresse de notification du professeur (par exemple une directrice qui enseigne,
  avec un seul compte) est la même personne : elle ne reçoit pas d'e-mail pour ses propres actions.

### 2.2 bis Qui peut faire quoi ?

Le même tableau est dans l'application : Administration → **Comptes** → **« Profils »** (aussi depuis la fiche d'un
compte, sous « Profil »). Chaque ligne du tableau est un réglage du profil ; voici ce que veut dire chaque choix.

**Rendez-vous des familles**

- Aucun accès : Ni agenda, ni liste des rendez-vous, ni disponibilités : la personne ne travaille que dans l'administration (par exemple le délégué à la protection des données, ou DPO).
- Lecture : Voir les rendez-vous (agenda, liste, fiche), et réserver un créneau libre comme le ferait une famille si « Saisir un rendez-vous sur un créneau libre » est sur Oui.
- Modification : En plus : modifier, déplacer, annuler un rendez-vous et noter la présence.

**Disponibilités**

- Aucun accès : Seulement quand « Rendez-vous des familles » est en Aucun accès : sans agenda, pas de disponibilités.
- Lecture : Voir les créneaux libres, les fermetures et les créneaux personnels dans l'agenda.
- Modification : En plus : ajouter, modifier, supprimer les horaires habituels, les créneaux ponctuels ou prioritaires, les fermetures, la durée des rendez-vous et les créneaux personnels.

**Agendas modifiés**

- Tous ceux qu'il voit : La modification vaut pour tous les agendas que la personne voit.
- Le sien : La modification vaut seulement pour l'agenda du professeur associé au compte, et pour ceux qu'il gère en plus (réglés dans la fiche du compte). Les autres agendas restent en lecture.

**Annuler plusieurs rendez-vous en une fois**

- Oui : Annulation en masse, sur les agendas où il modifie les rendez-vous.
- Non : Les rendez-vous s'annulent un par un.

**Saisir un rendez-vous sur un créneau libre**

- Oui : Bouton « Nouveau rendez-vous » sur les agendas qu'il voit. Toujours Oui avec les rendez-vous en Modification.
- Non : Consultation seule (accueil, contrôle interne, remplaçant) : ni bouton, ni saisie. Toujours Non sans accès aux rendez-vous.

**Coordonnées des familles**

- Aucune : L'e-mail et le téléphone des familles restent masqués.
- De ses rendez-vous : Visibles (et modifiables) seulement pour les rendez-vous qu'il peut modifier.
- Toutes : Visibles pour tous les rendez-vous qu'il voit.

**Statistiques**

- Aucun accès : La rubrique Rapports n'apparaît pas.
- Lecture : Voir les statistiques de ses agendas et les enregistrer en tableur.
- Modification : En plus : créer, modifier, supprimer ses propres rapports et ouvrir les rapports partagés.

**Fiches des professeurs**

- Aucun accès : L'onglet Professeurs de l'administration n'apparaît pas.
- Lecture : Voir la liste et la fiche des professeurs, sans rien modifier.
- Modification : En plus : modifier la fiche d'un professeur, l'ordre, le retirer de la réservation ou le supprimer ; ajouter un professeur, avec son compte, si « Comptes des agents » est aussi en Modification.

**Comptes des agents**

- Aucun accès : L'onglet Comptes de l'administration n'apparaît pas.
- Lecture : Voir la liste et la fiche des comptes, et la page Profils, sans rien modifier.
- Modification : En plus : créer, modifier, désactiver et supprimer les comptes dont le profil n'a pas plus de droits que le sien, et les aider (invitation, mot de passe, double authentification, déblocage). Jamais les comptes d'administrateur ou de DPO, ni le sien.

**Réglages du site**

- Aucun accès : Les onglets Réglages et E-mails n'apparaissent pas.
- Lecture : Voir les réglages (formulaire de réservation, réservation et rappels, établissement, intégration, accessibilité), les e-mails envoyés et les adresses bloquées.
- Modification : En plus : les modifier, renvoyer ou annuler un e-mail, bloquer ou débloquer une adresse. Les textes du site restent à l'administrateur.

**Données personnelles des familles**

- Aucun accès : Le journal des consultations et les pages sur les données personnelles n'apparaissent pas.
- Lecture : Voir le journal des consultations, la conservation des données et les informations aux familles.
- Modification : En plus : les demandes des familles (copie, effacement), la fiche d'un inscrit, l'anonymisation (effacer le nom et les coordonnées), les durées de conservation et la page Confidentialité. Demande aussi « Toutes » les coordonnées.

**Administrateur (tous les droits)**

- Oui : Tous les droits sur tous les agendas et toute l'administration, plus ce qui n'est qu'à l'administrateur : profils, comptes d'administrateur et de DPO, textes du site, sécurité des connexions, journal de sécurité, « Voir comme », export complet. Seules les coordonnées des familles se choisissent.
- Non : L'administration suit les quatre réglages ci-dessus.

**Pour tous les comptes**

- Chaque compte voit les agendas choisis dans sa fiche (« Tous les agendas » ou une liste) ; un compte relié à un professeur voit toujours son agenda.
- Effacer les données d'une famille demande « Données personnelles » en Modification avec « Toutes » les coordonnées (délégué à la protection des données ou DPO, administrateur) ; l'export complet des données est réservé à l'administrateur qui a « Toutes » les coordonnées.
- Modifier les textes du site demande en plus la case « Modifier les textes du site » dans la fiche d'un compte d'administrateur.
- Un compte qui gère les comptes des agents ne donne jamais un profil qui a plus de droits que le sien.
- Chacun change son mot de passe (compte local), sa double authentification et ferme ses sessions. Un compte dont le profil modifie « Le sien » règle les e-mails reçus pour son agenda (Mes notifications).

**Voir l'outil comme un collègue ou un profil.** Sur la page « Profils » (bouton **« Voir comme »** de chaque profil)
et sur la fiche d'un compte, vous ouvrez un aperçu : l'outil s'affiche exactement comme pour cette personne ou ce
profil, avec en haut de chaque page le bandeau « Aperçu : vous voyez l'outil comme… » et le bouton **« Revenir à mon
compte »**. L'aperçu suit les droits réglés dans le profil : l'administration y apparaît avec les seules rubriques
que le profil ouvre (Comptes, Professeurs, Réglages pour un gestionnaire), en consultation seule. Pendant l'aperçu, rien ne peut être modifié ni téléchargé, et les coordonnées des familles ne s'affichent
que si vous-même et la personne pouvez les voir. L'aperçu s'arrête seul après 30 minutes ou à la déconnexion. Chaque
aperçu (début et fin) est noté dans le journal de sécurité. C'est le moyen le plus sûr de vérifier un profil avant de
le donner.

**Garde-fous.** Il reste toujours au moins un administrateur actif, et au moins **un administrateur en compte
local** : c'est le compte de secours si l'annuaire ne répond plus. Personne ne peut se retirer à lui-même un profil
d'administration, ni désactiver ou supprimer son propre compte. Un profil qui a des comptes ne peut ni devenir ni
cesser d'être un profil d'administration (changez plutôt le profil des comptes, un par un). Donner **plus de droits**
à un profil qui a des comptes (par exemple passer de Lecture à Modification, ou donner « Toutes » les coordonnées)
demande de confirmer votre double authentification : la page dit ce qui s'élargit et combien de comptes sont
concernés. Un profil d'administration garde « Toutes » les coordonnées tant qu'aucun autre administrateur actif ne
les a (elles servent aux demandes des familles et à l'export complet). Toutes les pages de l'espace agents
demandent la double authentification.

### 2.3 Créer un compte

1. **Créer un compte**.
2. Saisissez l'**e-mail** (c'est l'identifiant de connexion) et le **nom complet**.
3. Choisissez le **profil**, le professeur associé (profil qui modifie « Le sien », comme Professeur) et les
   **agendas**.
4. Cliquez sur **« Créer un compte »**. La personne reçoit un e-mail pour choisir son mot de passe, puis configure sa
   double authentification à sa première connexion.

Tant qu'elle n'a pas répondu, le compte affiche **« Invitation en attente »**.

Si la DSI a mis en service la connexion par l'annuaire ou par le compte Microsoft, le formulaire montre en plus une
rubrique **« Connexion »** (« Mode de connexion », « Adresse dans l'annuaire » ou identifiant Microsoft). Laissez
« Compte local » pour un compte ordinaire ; pour un compte de l'annuaire, suivez le §2.6.

### 2.4 Les opérations sur un compte (fiche du compte)

La fiche d'un compte est rangée dans cet ordre : **État du compte** (actif ou désactivé, invitation en attente,
bloqué, mode de connexion, double authentification, codes de secours, dernière connexion) → **Que faire pour ce
compte ?** (seulement les actions utiles dans son état, chacune avec sa situation au-dessus) → **Identité et droits**
(le formulaire) → **Supprimer ce compte**.

| Besoin | Bouton |
|---|---|
| La personne n'a pas reçu son invitation, ou son lien n'est plus valable (compte local, de l'annuaire ou Microsoft) | **Renvoyer l'invitation** (le nouveau lien remplace l'ancien, qui cesse de fonctionner) |
| L'adresse e-mail du compte était fausse | Corrigez-la dans « Identité et droits », puis **« Enregistrer les modifications »**. Les liens envoyés à l'ancienne adresse cessent de fonctionner, et une activation commencée avec l'un d'eux s'arrête. Si la personne n'a pas fini son activation, le message affiché dit sur quel bouton cliquer pour lui envoyer un lien à la nouvelle adresse. L'**ancienne adresse reçoit un avis** (date, auteur, nouvelle adresse masquée). Si un lien de mot de passe, d'invitation ou d'activation part vers ce compte, ou si sa double authentification est réinitialisée, dans les 24 heures qui suivent un changement d'adresse fait par une autre personne que son titulaire, **les administrateurs reçoivent une alerte** par e-mail |
| L'invitation est partie à une mauvaise adresse, ou l'e-mail a été transféré | **Annuler l'invitation** (ou, pour le lien du téléphone, **Annuler le lien d'activation du téléphone**) : le lien déjà envoyé ne fonctionne plus, et une activation commencée avec ce lien s'arrête (le téléphone ne peut plus être enregistré) ; vous pourrez en renvoyer un à tout moment. Si la personne qui a reçu l'e-mail par erreur a déjà fini l'activation (la fiche indique un téléphone enregistré), corrigez l'adresse si besoin, puis cliquez sur **Réinitialiser la double authentification** : ses sessions sont fermées et un nouveau lien part à l'adresse du compte |
| Compte local : la personne a choisi son mot de passe mais n'a pas enregistré son téléphone (ou n'a pas reçu l'e-mail après une réinitialisation) | **Envoyer le lien d'activation du téléphone** (situation « Téléphone pas encore enregistré ») : elle y saisit son mot de passe, puis scanne le code QR. Elle peut aussi le demander elle-même : après son mot de passe, la page propose « M'envoyer le lien d'activation » |
| Mot de passe oublié | **Réinitialiser le mot de passe** (vous ne voyez jamais le mot de passe ; la personne reçoit un lien pour en choisir un nouveau). Comptes locaux seulement : le mot de passe d'un compte de l'annuaire se règle avec la DSI |
| Nouveau téléphone, ou second téléphone de secours | Rien à faire : la personne (vous compris) le fait elle-même depuis **« Mon compte → Changer de téléphone »**, avec le code de son téléphone actuel ; ses codes de secours ne changent pas. Téléphone perdu : elle se connecte avec un code de secours, ouvre cette page et y saisit un autre code de secours |
| Téléphone perdu ou changé, sans code de secours | **Réinitialiser la double authentification…** (situation « Téléphone perdu ou changé » ; confirmation demandée). Supprime aussi ses codes de secours ; de nouveaux sont générés quand elle réactive son téléphone. Compte local : un e-mail « Enregistrez votre téléphone » part aussitôt ; la personne ouvre son lien, saisit son mot de passe et scanne le nouveau code QR (le mot de passe seul ne suffit pas : quelqu'un qui le connaîtrait ne peut pas enregistrer son propre téléphone). Téléphone seulement oublié ou en panne : la personne peut se connecter avec un code de secours, sans vous. La fiche indique combien de codes de secours il lui reste |
| Compte bloqué après des échecs (« Bloqué jusqu'à 10:42 ») | **Débloquer** (compte de l'annuaire : **un seul** nouvel essai de mot de passe, §2.6). Le blocage ne gêne pas la personne sur un navigateur où elle s'est déjà connectée (« appareil reconnu ») : il a pu être provoqué par quelqu'un d'autre ; regardez le journal (§4). Un compte bloqué apparaît aussi dans « À traiter », avec son bouton « Débloquer » |
| Faire passer un compte local à l'annuaire, ou corriger un rattachement | **« Changer le mode de connexion »** → **Relier à l'annuaire** ou **Relier de nouveau à l'annuaire** (§2.6) |
| Compte de l'annuaire dont le mot de passe de session pose problème (expiré, pas d'ordinateur de la collectivité) | **« Changer le mode de connexion »** → **Repasser en compte local** (§2.6) |
| Départ, absence prolongée, soupçon d'usage frauduleux | **Désactiver le compte…** (rien n'est supprimé ; **« Réactiver le compte »** le rétablit). Un compte désactivé est gardé sans limite de durée |
| Compte désactivé qui ne servira plus jamais (départ définitif, doublon, compte créé par erreur) | **Supprimer définitivement ce compte…** (§2.4 bis) : seulement pour un compte désactivé ; la suppression ne peut pas être annulée |
| Modifier le profil ou les droits | « Identité et droits », puis **« Enregistrer les modifications »** |

**Code demandé pour les opérations les plus sensibles.** Si votre dernière double authentification date de plus de
5 minutes, l'application vous demande le code de votre application d'authentification avant de : créer un compte
administrateur ou un compte qui voit toutes les coordonnées (ou donner ces droits à un compte existant), changer
l'adresse e-mail d'un compte, réinitialiser la double authentification d'un agent, lui envoyer un lien (invitation
renvoyée, lien d'activation du téléphone, lien pour réinitialiser le mot de passe), télécharger
l'export complet, supprimer définitivement un compte. Votre saisie est gardée : il suffit de taper le code et de
confirmer. Le code n'est plus demandé
pendant les 5 minutes qui suivent.

Pour votre **propre** compte, vous ne pouvez ni le désactiver, ni le supprimer, ni réinitialiser votre double
authentification, ni vous retirer le profil d'administration : cela évite de vous enfermer dehors.

> **Vérifiez toujours l'identité** de la personne qui demande une réinitialisation (rappel au numéro connu, demande
> écrite de la direction). Ces opérations donnent accès à des données de mineurs.

### 2.4 bis Supprimer définitivement un compte

Un compte **désactivé** est gardé sans limite de durée : vous pouvez le réactiver si la personne revient. Quand il ne
servira plus jamais (départ définitif, doublon, compte créé par erreur), vous pouvez le supprimer :

1. Ouvrez la fiche du compte (Administration → **Comptes**, filtre « État » : « Désactivés »).
2. S'il est encore actif, cliquez d'abord sur **Désactiver le compte…**. La suppression n'est possible que pour un
   compte désactivé, et jamais pour votre propre compte : la partie « Supprimer ce compte » dit la marche à suivre.
3. Dans la partie **« Supprimer ce compte »**, cliquez sur **Supprimer définitivement ce compte…**.
4. La page dit ce qui sera **supprimé** et ce qui sera **gardé**. Relisez-la, saisissez si besoin le code de votre
   application d'authentification, puis cliquez sur **Supprimer définitivement**. Pour renoncer : **Conserver le
   compte**.

| Supprimé avec le compte | Gardé |
|---|---|
| Le compte, son mot de passe, son profil, ses agendas et son droit de voir les coordonnées | Tous les rendez-vous et leur historique |
| Sa double authentification et ses codes de secours | Le professeur associé, qui reste dans la liste des professeurs avec ses horaires |
| Ses sessions et ses appareils reconnus | Le journal de sécurité et le journal des consultations : son nom (et son adresse) y restent affichés « Prénom Nom (compte supprimé) », pour savoir qui a fait quoi, jusqu'à l'effacement habituel de chaque ligne (12 mois après son écriture, par défaut) |
| Ses rapports enregistrés (la page dit combien) et son affichage personnalisé de l'agenda (« Personnaliser mon agenda ») | Son nom dans l'historique des rendez-vous, les annulations en masse, les adresses bloquées et les reçus des demandes des familles |
| Les liens déjà envoyés (invitation, mot de passe, activation) : ils ne mènent plus à rien ; les e-mails de compte pas encore partis sont annulés | |

**Compte Professeur.** Si c'était le dernier compte Professeur du professeur, son adresse de notification est retirée
de sa fiche : il ne recevait déjà plus d'e-mails depuis la désactivation du compte, et aucun ne repartira. S'il
reprend ses rendez-vous, créez-lui un nouveau compte et indiquez de nouveau son adresse sur sa fiche.

**Après la suppression**, la même adresse e-mail (et la même entrée de l'annuaire ou le même compte Microsoft) peut
servir à créer un nouveau compte. La suppression ne peut pas être annulée ; le journal de sécurité garde la ligne
« Compte supprimé », avec le profil du compte et votre nom.

### 2.5 Revue périodique des comptes

Tous les trimestres, parcourez la liste : personnes parties, profils trop larges, coordonnées accordées sans besoin,
comptes jamais activés (filtre « Invitation en attente » ; l'onglet « À traiter » signale les invitations dont le lien
n'est plus valable). Désactivez ou corrigez. Les comptes désactivés
qui ne serviront plus peuvent être supprimés (§2.4 bis). Notez la date de la revue.

Si des comptes sont reliés à l'annuaire de la collectivité, ajoutez à cette revue la **revue des départs** et
l'**exercice du compte de secours** (§2.6).

<!-- connexion:annuaire -->
### 2.6 Les comptes reliés à l'annuaire de la collectivité (facultatif)

Cette partie ne vous concerne que si la DSI a mis en service la connexion par l'annuaire (LDAP / Active Directory).
Sinon, aucun de ces écrans n'apparaît, et vous pouvez l'ignorer.

**Le principe.** Un agent dont le compte est relié à l'annuaire se connecte avec le **mot de passe de sa session**
(celui de son ordinateur de travail de la collectivité), plus le code de son téléphone, sur **la même page de
connexion que tous les agents**. L'application ne connaît pas ce mot de passe : elle le fait vérifier par
l'annuaire, et ne le garde jamais. Vous ne pouvez donc ni le voir, ni le changer : c'est l'affaire de la DSI.

Vous continuez à tout décider dans l'application : profil, agendas, professeur associé, droits. **Rien de cela
ne vient de l'annuaire.** L'annuaire dit seulement « cette personne existe et peut se connecter » (groupe d'accès géré
par la DSI).

> **Avant l'ouverture** : ne reliez aucun vrai compte avant que la DSI et le chef de projet vous confirment la fin de
> la recette (porte G2, [annuaire-ldap.md, §3.1](../exploitation/annuaire-ldap.md#31-portes-de-décision)).

#### Qui relier à l'annuaire ?

- **Oui** : les agents qui ouvrent souvent une session sur un ordinateur de la collectivité. Ils connaissent leur mot
  de passe et peuvent le changer quand il expire.
- **Non** : les personnes qui n'ouvrent jamais ou rarement de session sur un ordinateur de la collectivité (beaucoup de
  professeurs). Un mot de passe expiré les bloquerait. Gardez-les en compte local.
- **Les administrateurs** : c'est possible, à une condition. Il reste toujours au moins un administrateur actif en
  compte local, le compte de secours si l'annuaire ne répond plus. Relier à l'annuaire le dernier administrateur local
  est refusé avec le message « Ce compte est le dernier administrateur local actif : c'est le compte de secours si
  l'annuaire ne répond plus. Créez ou activez d'abord un autre administrateur en compte local. »

#### Créer un compte de l'annuaire

1. Administration → **Comptes** → **Créer un compte**.
2. Saisissez l'**e-mail** et le **nom complet**. L'e-mail est l'identifiant de connexion, et l'adresse où part
   l'invitation (un e-mail d'activation).
3. Rubrique **« Connexion »** :
   - **Mode de connexion** : choisissez « Annuaire de la collectivité : la personne se connecte avec le mot de passe de
     sa session » ;
   - **Adresse dans l'annuaire** : laissez vide si c'est la même que l'e-mail du compte. Sinon, saisissez l'adresse de
     la personne telle que la DSI l'a enregistrée dans l'annuaire.
4. Choisissez le **profil** (Administrateur compris), le professeur associé et les **agendas**, comme pour tout
   compte.
5. Cliquez sur **« Créer un compte »**. L'application cherche la personne dans l'annuaire.
6. **Lisez le message de confirmation** : « Compte créé et relié à l'entrée « Prénom Nom » de l'annuaire. […] ». Le
   nom entre guillemets est celui que l'annuaire connaît. **Il doit être celui de la personne.** Sinon, reliez tout de
   suite le compte à la bonne entrée (« Relier de nouveau à l'annuaire », plus bas). Si le message parle d'une entrée
   « sans nom affiché », vérifiez ce rattachement avec la DSI. Ce nom n'est montré qu'une fois : l'application ne le
   conserve pas.
7. La personne reçoit l'e-mail **« Activez votre accès à l'espace agents »**. Elle y suit un lien (valable trois
   jours), saisit le mot de passe de sa session, puis active sa double authentification. Jusque-là, le compte affiche
   **« Invitation en attente »**.

Si l'application refuse :

| Message | Que faire |
|---|---|
| « Aucune entrée de l'annuaire ne correspond à cette adresse (ou l'agent n'est pas dans le groupe d'accès). » | Vérifiez l'adresse. Sinon, demandez à la DSI d'ajouter la personne au groupe d'accès de l'application. |
| « Plusieurs entrées correspondent : précisez l'adresse ou demandez à la DSI de corriger l'annuaire. » | Saisissez une adresse plus précise dans « Adresse dans l'annuaire », ou voyez avec la DSI. |
| « L'annuaire ne répond pas pour le moment : le rattachement ne peut pas être vérifié, réessayez plus tard. » | Réessayez plus tard. Si cela dure, prévenez la DSI. |
| « Cette entrée de l'annuaire est déjà reliée à un autre compte. » | La personne a déjà un compte : cherchez-le dans la liste. |
| « Ce compte est le dernier administrateur local actif […] » | Créez ou activez d'abord un autre administrateur en compte local, puis recommencez. |

#### Reconnaître un compte de l'annuaire

- Dans la **liste des comptes**, la ligne du compte indique son mode de connexion. Le filtre « État » propose
  « Invitation en attente » et « Bloqués » (qui compte aussi les connexions par l'annuaire bloquées).
- Sur la **fiche du compte**, rubrique « État du compte » :
  - **Mode de connexion** : « Annuaire de la collectivité (entrée objectGUID:1a2b3c4d…) ». Seul le début de
    l'identifiant de l'entrée s'affiche ; c'est normal ;
  - états possibles : **« Invitation en attente »**, **« Bloqué jusqu'à HH:MM »** (trop de codes faux),
    **« Connexion par l'annuaire bloquée jusqu'à HH:MM »** (trop de mots de passe refusés par l'annuaire).
- Vous modifiez la fiche (nom, profil, agendas…) comme d'habitude. Cela n'interroge pas l'annuaire.
- **Changer l'e-mail** d'un compte de l'annuaire ne change pas l'entrée reliée : l'identifiant de l'entrée fait foi.
  La prochaine invitation part à la nouvelle adresse.
- Le **mode de connexion ne se change pas dans le formulaire** : utilisez les actions « Relier… » et « Repasser en
  local… » derrière **« Changer le mode de connexion »**, sur la fiche.

#### Relier un compte local à l'annuaire

1. Ouvrez la fiche du compte. Dans « Que faire pour ce compte ? », ouvrez **« Changer le mode de connexion »**,
   puis **« Relier à l'annuaire »** : cliquez sur **« Relier… »**.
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
si la connexion par l'annuaire était bloquée, **un seul** nouvel essai de mot de passe est rendu, comme par
« Débloquer » (la page « Ce qui va se passer » le rappelle) ; sinon, l'agent ne gagne aucun essai.
Relier de nouveau n'est donc pas un moyen de rendre plusieurs essais à un agent suspendu. Une autre entrée, elle,
repart de zéro.

> **Vérifiez l'identité** avant de relier un compte à une entrée recréée : une adresse peut avoir été donnée à une
> autre personne. Appelez l'agent, ou demandez confirmation écrite à la DSI.

#### Repasser en compte local

C'est la solution, **en un seul geste**, quand le mot de passe de session pose problème : il a expiré et la personne
n'ouvre jamais de session sur un ordinateur de la collectivité, elle n'a pas d'ordinateur de la collectivité, ou
l'annuaire reste en panne longtemps.

1. Ouvrez la fiche du compte, **« Changer le mode de connexion »**, puis **« Repasser en compte local »** : cliquez
   sur **« Repasser en local… »**.
2. Lisez « Avant de confirmer », puis cliquez sur **« Repasser en compte local »**.
3. Message : « Le compte de … n'est plus relié à l'annuaire : c'est de nouveau un compte local. Une invitation part
   dans quelques minutes […] ».

Ce qui change : le lien avec l'entrée de l'annuaire est effacé ; la personne reçoit une **invitation** pour choisir un
mot de passe propre à l'application ; d'ici là, elle ne peut pas se connecter. Sa double authentification est
conservée et ses sessions sont fermées. Pour un compte désactivé, aucune invitation ne part : renvoyez-la après l'avoir
réactivé.

Cette action reste possible même si la DSI a arrêté la connexion par l'annuaire : c'est la sortie de secours pour les
comptes restés reliés.

> N'utilisez pas « Repasser en compte local » puis « Relier à l'annuaire » pour lever une suspension : cet aller-retour
> remet le compteur d'essais à zéro, alors que celui de l'annuaire, lui, ne l'est pas (risque de bloquer le compte de
> la personne dans toute la collectivité). Après une suspension, utilisez « Débloquer », ou attendez la fin de la
> suspension.

#### Débloquer un compte de l'annuaire : un seul essai

Un compte de l'annuaire peut être bloqué de deux façons :

| État sur la fiche | Cause | Règle |
|---|---|---|
| « Bloqué jusqu'à HH:MM » | Trop de **codes** de double authentification faux | Comme pour un compte local. |
| « Connexion par l'annuaire bloquée jusqu'à HH:MM » | Trop de **mots de passe** refusés par l'annuaire | L'application s'arrête **avant** que l'annuaire ne verrouille le compte de la personne dans toute la collectivité (ordinateur, messagerie…). Le nombre d'essais et la durée de la suspension se déduisent des règles de verrouillage de l'annuaire, fournies par la DSI : voir [annuaire-ldap.md, §6.1](../exploitation/annuaire-ldap.md#61-budget-de-mots-de-passe-dannuaire--n-et-durée-de-la-suspension). |

**« Débloquer »** lève les deux. Mais, pour l'annuaire, l'agent ne retrouve **qu'un seul essai** : le
compteur de l'annuaire, lui, n'est pas remis à zéro. S'il se trompe encore, sa connexion par l'annuaire est aussitôt
bloquée de nouveau. Le message le rappelle : « Si sa connexion par l'annuaire était bloquée, un seul nouvel essai de
mot de passe lui est rendu : en cas d'erreur, elle sera de nouveau bloquée. »

Avant de débloquer :

1. Appelez la personne. Assurez-vous qu'elle connaît son bon mot de passe (par exemple, qu'elle vient d'ouvrir sa
   session sur son ordinateur de travail).
2. Si son compte est verrouillé dans l'annuaire lui-même (elle ne peut plus ouvrir de session nulle part), c'est la
   DSI qui le déverrouille.
3. Sinon, débloquez, ou laissez le blocage se terminer seul à l'heure affichée.

« Votre connexion par l'annuaire est bloquée pour quelques secondes » (vu par l'agent) n'est pas un vrai blocage : une
autre tentative est en cours. Il suffit de patienter. Le dernier essai autorisé est un cas à part : pendant les quelques
secondes où l'annuaire le vérifie, le blocage est déjà posé (l'agent qui clique deux fois lit « bloquée jusqu'à
HH:MM », et la fiche affiche le blocage et « Débloquer »). Si ce mot de passe est accepté, le blocage
est levé aussitôt : rechargez la fiche avant de débloquer. Si vous débloquez pendant ces quelques secondes, un second
essai peut partir en même temps que le premier : c'est l'essai rendu par le déblocage, rien de plus.

#### Téléphone perdu ou changé

Simple changement de téléphone (l'ancien fonctionne encore), ou téléphone perdu avec un code de secours : la personne
le fait elle-même, « Mon compte → Changer de téléphone ». Sinon : **« Réinitialiser la double authentification »**,
comme pour un compte local. Pour un compte de l'annuaire, l'e-mail
d'activation part **aussitôt** : la personne suit le lien, saisit le mot de passe de sa session, puis enregistre son
nouveau téléphone. Vérifiez son identité avant de confirmer.

#### Lien d'activation expiré ou perdu

Action **« Renvoyer l'invitation »** sur la fiche (elle n'apparaît que tant que l'invitation est en attente ; l'onglet
« À traiter » la propose aussi quand le lien n'est plus valable). Le nouveau lien remplace l'ancien.

Si l'agent voit « Ce lien n'est plus valable » en ouvrant un lien d'activation, la page lui dit de vous demander de lui
renvoyer l'invitation, et lui propose la page de connexion au cas où son accès serait déjà activé :
renvoyez-lui l'invitation.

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
resco-manage ldap_check --comptes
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

Si l'annuaire tombe en panne, aucun agent de l'annuaire ne peut se connecter. Les **administrateurs en compte local**
le peuvent : ce sont les comptes de secours. L'application en garde toujours au moins un.

- Gardez **au moins deux administrateurs en compte local** actifs, avec leur mot de passe choisi et leur double
  authentification activée. La commande `ldap_check` de la DSI avertit s'il y en a moins de deux.
- **Exercice trimestriel**, avec la DSI : pendant que la DSI coupe l'accès de l'application à l'annuaire, connectez-vous
  avec un compte administrateur. Vous vérifiez ainsi que le secours fonctionne.
- Conservez les éléments d'accès d'un compte de secours selon ce qui est convenu avec la DSI (coffre de la DSI, voir
  [annuaire-ldap.md, §13.7](../exploitation/annuaire-ldap.md#137-exercice-trimestriel-du-compte-de-secours)).
- Si la DSI arrête la connexion par l'annuaire, les agents de l'annuaire ne peuvent plus se connecter : repassez en
  local, un par un, ceux qui doivent continuer à travailler.

#### Ce que vous voyez dans le journal de sécurité

| Événement (et détail) | Signification |
|---|---|
| « Échec de connexion », Raison `ldap_bad_password` | L'annuaire a refusé le mot de passe de session. |
| « Échec de connexion », Raison `ldap_locked` | Tentative pendant une suspension. |
| « Échec de connexion », Raison `ldap_not_found` | Entrée introuvable : agent parti, retiré du groupe, entrée recréée. |
| « Échec de connexion », Raison `ldap_unavailable` | L'annuaire ne répondait pas. |
| « Échec de connexion », Raison `ldap_not_activated` | L'agent n'a pas encore activé son accès : il doit utiliser le lien de l'e-mail. |
| « Échec de connexion », Raison `no_password_yet` | Un compte sans mot de passe propre à l'application (invitation non acceptée, ou compte de l'annuaire alors que la connexion par l'annuaire est arrêtée) a essayé de se connecter. |
| « Compte bloqué (trop d'essais) », avec « Mode de connexion : Annuaire de la collectivité » | La connexion par l'annuaire vient d'être bloquée. Sans cette mention, ce sont des codes de double authentification faux qui ont bloqué le compte. |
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
| « Identifiants incorrects. Vérifiez votre adresse e-mail et votre mot de passe, puis réessayez. » | Mot de passe de session faux, expiré ou à changer ; activation pas faite ; connexion bloquée après plusieurs mots de passe refusés ; compte bloqué par des codes faux ; compte désactivé, ou plus reconnu par l'annuaire | Ouvrez sa fiche : mode de connexion, état « Invitation en attente » ou « Bloqué ». Le journal donne la raison exacte (tableau ci-dessus). Renvoyez l'invitation, ou « Débloquer » (**un seul** essai pour l'annuaire). Mot de passe expiré ou compte bloqué dans l'annuaire : la DSI. S'il n'a pas d'ordinateur de la collectivité : « Repasser en compte local ». |
| « Ce code n'est pas valable ou a déjà été utilisé. […] » (page du code) | Heure du téléphone déréglée, code déjà utilisé | Heure automatique sur le téléphone ; sinon « Réinitialiser la double authentification ». |
| « L'annuaire de la collectivité ne répond pas pour le moment. […] » | Panne de l'annuaire ou du réseau | Si cela dure ou touche plusieurs agents : la DSI. Les comptes locaux, eux, fonctionnent. |
| « La connexion par l'annuaire est momentanément indisponible. […] » | Compte de service de l'application refusé, ou réglage fautif | La DSI, tout de suite. |
| « Ce lien n'est plus valable » | Lien d'activation expiré ou déjà utilisé | « Renvoyer l'invitation ». |

Autres cas, côté serveur : [annuaire-ldap.md, §15](../exploitation/annuaire-ldap.md#15-dépannage).

<!-- /connexion:annuaire -->
<!-- connexion:microsoft -->
### 2.7 Les comptes reliés au compte Microsoft de la collectivité (facultatif)

Cette partie ne vous concerne que si la DSI a mis en service la connexion par le compte Microsoft (Microsoft
Entra ID / Microsoft 365). Sinon, aucun de ces écrans n'apparaît. Référence technique :
[connexion-oidc.md](../exploitation/connexion-oidc.md).

**Le principe.** L'agent se connecte sur la page de Microsoft, comme pour sa messagerie professionnelle ; l'espace
agents ne voit jamais son mot de passe. Au retour, il saisit **le code de son application d'authentification** (sauf
si la collectivité a décidé de s'en remettre au second facteur de Microsoft). Vous décidez, compte par compte, qui se
connecte ainsi, administrateurs compris. **Il reste toujours au moins un administrateur actif en compte local** :
c'est le compte de secours si Microsoft est injoignable.

#### Ce qu'il vous faut : l'« ID d'objet » de l'agent

L'application retrouve l'agent par l'**identifiant de son compte Microsoft** (« ID d'objet », de la forme
`9a8b7c6d-1234-4f56-89ab-0123456789ab`), jamais par son adresse e-mail. Demandez-le à la DSI (elle le lit dans le
centre d'administration Microsoft Entra, ou vous fournit un export de tous les agents). Une fois les comptes saisis,
**supprimez ce fichier** (registre des traitements).

#### Créer un compte Microsoft

1. Administration → **Comptes** → **Créer un compte**, comme pour tout compte (e-mail, nom, profil — pas
   Administrateur —, professeur associé, agendas, droit de voir les coordonnées).
2. Rubrique **« Connexion »** : mode **« Compte Microsoft de la collectivité »**, et l'**ID d'objet** fourni par la DSI.
3. **« Créer un compte »**. La personne reçoit **« Activez votre accès à l'espace agents »** : elle suit le lien (trois
   jours), se connecte chez Microsoft **avec ce compte précis**, puis enregistre son téléphone. Jusque-là, le compte
   affiche **« Invitation en attente »**.

L'application ne peut pas vérifier l'ID d'objet que vous saisissez. C'est voulu sans risque : si vous vous trompez
(l'identifiant d'un collègue, par exemple), l'activation échoue (« pas celui prévu ») et personne n'entre, car il faut
à la fois la boîte e-mail de la personne et le bon compte Microsoft. Corrigez alors avec « Relier à un autre compte
Microsoft ».

#### Relier un compte existant, ou le relier à un autre compte Microsoft

Fiche du compte → **« Changer le mode de connexion »** → **« Relier au compte Microsoft… »** (ou **« Relier à un
autre compte Microsoft… »**) → saisir l'ID
d'objet → confirmer. Effets : le mot de passe propre à l'application est désactivé (compte local), les sessions sont
fermées, **la double authentification est réinitialisée** et un e-mail d'activation est envoyé. Si vous ressaisissez
l'identifiant déjà relié, rien ne change.

#### Repasser en compte local

Fiche du compte → **« Changer le mode de connexion »** → **« Repasser en local… »** : l'identifiant Microsoft est effacé, une invitation est envoyée (la
personne choisit un mot de passe), la double authentification est conservée. C'est la solution si Microsoft est
indisponible pour cette personne. Possible même si la fonction a été désactivée.

#### Téléphone perdu, lien expiré, compte bloqué

- **Téléphone perdu ou changé** : « Réinitialiser la double authentification » ; un e-mail d'activation part aussitôt
  (connexion Microsoft, mot de passe redemandé, puis nouveau téléphone). **Téléphone perdu ou volé** (la messagerie
  Microsoft 365 y est souvent ouverte) : demandez **d'abord** à la DSI de révoquer les sessions de la personne dans
  Entra ID, de changer son mot de passe et de retirer la méthode d'authentification du téléphone, **puis**
  réinitialisez. Téléphone seulement oublié ou en panne : la personne peut se connecter avec un code de secours, après
  la page de Microsoft, sans vous.
- **Lien d'activation expiré** : « Renvoyer l'invitation ».
- **Compte bloqué** après des codes faux : « Débloquer », comme pour tout compte.
- **Mot de passe Microsoft oublié ou expiré** : c'est la DSI (l'espace agents ne le gère pas).

#### Départ d'un agent

Désactiver son compte Microsoft (DSI) empêche toute nouvelle connexion, mais une session déjà ouverte dure jusqu'à
8 h : **désactivez aussi le compte dans l'espace agents** (cela ferme ses sessions). Chaque trimestre, l'exploitant
lance `resco-manage oidc_check --comptes`, qui liste les comptes Microsoft sans connexion depuis 90 jours.

#### Ce que vous voyez dans le journal de sécurité

| Ligne | Signification |
|---|---|
| « Échec de connexion », mode « Compte Microsoft de la collectivité » | Motif dans le détail : tentative expirée, compte non relié, compte Microsoft pas encore activé, jeton refusé… |
| « Service de connexion Microsoft injoignable », « Configuration de la connexion Microsoft fautive » | Panne ou réglage : prévenez l'exploitant ([incident.md, §9 bis](../exploitation/incident.md#9-bis-la-connexion-par-le-compte-microsoft-ne-fonctionne-plus)). Lignes plafonnées. |
| « Jeton de connexion Microsoft refusé » | Une vérification du jeton a échoué ; en série, possible attaque : prévenez l'exploitant et le RSSI. |
| « Activation avec un autre compte Microsoft » | La personne s'est connectée avec un compte qui n'est pas celui relié (poste partagé, erreur d'ID d'objet). |
| « Compte relié à un autre compte Microsoft » | Un administrateur a changé l'identifiant relié. |

<!-- /connexion:microsoft -->
## 3. Suivre les e-mails

Administration → **E-mails**. Les e-mails attendent leur tour avant de partir : une panne du relais d'envoi **ne fait
jamais perdre une réservation**, les messages partent dès que le service est rétabli.

- La page s'ouvre sur **« À traiter »** : les e-mails **en échec**, et ceux **en attente** depuis plus de 15 minutes.
  Les filtres donnent aussi « En attente », « En échec », « Envoyés », « Annulés » et « Tous ». Les états s'écrivent
  partout de la même façon : **En attente**, **Envoyé**, **En échec**, **Annulé**. Rien à traiter : la page le dit, avec
  un lien « Voir tous les e-mails ». L'onglet « À traiter » de l'administration compte aussi ces e-mails.
- Sur chaque ligne, l'action principale est **« Renvoyer »** pour un e-mail en échec encore à jour, sinon
  **« Ouvrir »** ; **« Autres actions »** propose « Ouvrir le message », « Renvoyer » et « Annuler l'envoi… ».
  **« Renvoyer »** fait partir le message dans la minute (compteur d'essais remis à zéro) ; **« Annuler l'envoi… »**
  l'abandonne définitivement, après une page de confirmation (un message annulé ne peut plus être renvoyé ; la page dit
  comment renvoyer plus tard un lien à la famille ou à l'agent). Un message déjà parti ne peut pas être renvoyé : son
  texte, qui contient des liens personnels, est effacé après l'envoi.
- **« Renvoyer les e-mails en attente et en échec… »** (en haut de la liste, après confirmation) : à utiliser une fois
  le relais d'envoi réparé (la DSI peut d'abord l'essayer avec `resco-manage sendtestemail`). Les messages devenus
  inutiles ou faux ne partent pas : ils sont annulés automatiquement. C'est le cas d'un rappel, d'une confirmation,
  d'un avis de déplacement ou d'un nouveau lien pour un rendez-vous **passé ou annulé depuis**, d'un message **remplacé
  par un plus récent** sur le même rendez-vous (par exemple l'ancien horaire après un second déplacement), d'un message
  pour une adresse de famille **corrigée depuis**, d'une demande de confirmation périmée, et d'un message à un
  professeur **parti** (compte Professeur désactivé), dont l'adresse **n'est pas dans les domaines autorisés** ou qu'il
  a **changée depuis**. Les autres partent même s'ils sont anciens (par exemple un lien expiré pour réinitialiser un mot
  de passe) : annulez d'abord ceux qui ne servent plus.
- Les adresses des familles ne s'affichent en clair qu'aux administrateurs qui ont le droit « Toutes les
  coordonnées » ; sinon : « Adresse masquée ».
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

Administration → **Données et sécurité** → **Journal de sécurité**. Il liste, du plus récent au plus ancien, les connexions et leurs échecs,
les changements de droits, les créations de comptes, les téléchargements d'export, etc. : date et heure, événement,
compte concerné, adresse IP, détails, 200 événements par page. Filtrez par type d'événement (dont « Tous les échecs
de connexion (hors pannes) », les mêmes que ceux de l'alerte ci-dessous), par compte (les événements qui le concernent et ceux qu'il a faits), par adresse IP et par période.
**Exporter ces événements (CSV)** télécharge les événements filtrés (au plus 50 000 : filtrez sur une période plus
courte au besoin). Le fichier contient des données personnelles (adresses IP, noms et adresses e-mail des agents,
numéros de rendez-vous) : ne le transmettez qu'aux personnes chargées de l'enquête et supprimez-le quand il ne sert
plus. Chaque export est noté dans le journal (« Export du journal de sécurité »).

**Échecs de connexion inhabituels.** Quand les échecs de connexion dépassent un seuil sur 24 heures (20 par défaut,
réglé par la DSI), une ligne apparaît dans **À traiter** : nombre d'échecs, de comptes visés et d'adresses IP. Elle
reste affichée jusqu'à ce que vous cliquiez sur **Marquer comme vu**, après avoir regardé les échecs dans le journal
(lien de la ligne). L'agent qui se connecte voit lui aussi, en haut de la page, le nombre de tentatives qui ont échoué
sur son compte depuis sa dernière connexion : s'il ne les reconnaît pas, il vous prévient.

À consulter **une fois par semaine** et à chaque doute. Signaux à prendre au sérieux : nombreux échecs de connexion
sur un compte ou depuis une même adresse, connexion à une heure inhabituelle, compte créé ou droits modifiés sans
que vous l'ayez demandé. Dans ce cas : désactivez le compte concerné et suivez la
[procédure d'incident](../exploitation/incident.md). Le journal est conservé selon la durée réglée dans « Conservation
des données », puis effacé automatiquement.

Événements propres à la connexion par l'annuaire : voir le §2.6, « Ce que vous voyez dans le journal de sécurité ».

Événements de la sécurité des comptes :

| Événement | Signification | À faire |
|---|---|---|
| Code de secours utilisé | Connexion avec un code de secours (détail : codes restants). L'agent reçoit un e-mail. | Rien, sauf si l'agent dit que ce n'est pas lui : compte compromis ([incident](../exploitation/incident.md), §6.3). |
| Codes de secours générés / affichés à l'agent | Activation de la double authentification ou régénération par l'agent. | Rien. |
| Session terminée automatiquement | Inactivité (ou durée maximale de 8 heures). | Rien. |
| Session la plus ancienne fermée (limite de sessions simultanées) | L'agent s'est connecté sur un appareil de plus que la limite ; sa plus ancienne session a été fermée (détail : limite, nombre fermé). | Rien, sauf si cela se répète depuis des adresses très différentes : compte partagé ou volé (faire changer le mot de passe, réinitialiser la double authentification). |
| Session fermée par l'agent (page « Mes sessions ») | L'agent a fermé une ou plusieurs de ses autres sessions. | Demander à l'agent s'il s'agissait d'une session inconnue. |
| Connexion depuis un appareil reconnu malgré le blocage du compte | Le compte avait été bloqué (par des essais faux, peut-être d'un tiers) ; l'agent s'est connecté depuis son navigateur habituel. | Regardez les échecs qui précèdent : adresses inconnues, répétition = tentative sur ce compte. |
| Appareil reconnu suspendu (trop d'essais) | Plus de 10 essais en un quart d'heure (ou 30 en un jour) depuis un navigateur reconnu ; il est traité comme un inconnu jusqu'à la fin de la période. | Si l'agent n'y est pour rien : son poste a peut-être été utilisé par quelqu'un d'autre. |
| Secrets de double authentification rechiffrés | Rotation de la clé par la DSI (`totp_key --rechiffrer`). | Rien. |
| Compte supprimé | Un administrateur a supprimé définitivement un compte désactivé (détail : rôle, auteur, rapports enregistrés supprimés). « Compte concerné » affiche « Prénom Nom (compte supprimé) ». | Rien, sauf si vous ne l'avez pas demandé. |

Après la suppression d'un compte, toutes les lignes qui le citent (comme compte concerné, ou après « Par ») affichent
« Prénom Nom (compte supprimé) ». Il en va de même dans le journal des consultations, où le filtre « Agent » propose
aussi les comptes supprimés.

## 4 bis. Réservations parasites : annulation en masse et adresses bloquées

**Annulation en masse** (Réservations → « Annulation en masse ») : comme pour les gestionnaires, voir le
[guide du gestionnaire](guide-gestionnaire.md#réservations-parasites--annuler-en-masse). L'opération est inscrite au
journal de sécurité (« Annulation en masse ») avec son numéro et le nombre de rendez-vous annulés. Vous pouvez ouvrir
le résultat de toutes les opérations, y compris celles des gestionnaires (le numéro figure dans le journal et dans
l'historique des rendez-vous) : `/gestion/reservations/annulation-en-masse/<numéro>/`.

**Adresses bloquées** (Administration → **Données et sécurité** → **Adresses bloquées**) : adresses e-mail et
domaines qui ne peuvent plus servir à une **nouvelle** réservation en ligne, ni au **déplacement** d'un rendez-vous par
le lien personnel.

- **Bloquer une adresse ou un domaine** : choisissez « Adresse e-mail » ou « Domaine », puis **« Bloquer »**. Une adresse bloque aussi ses variantes avec « + »
  (`nom+1@exemple.fr`) ; un domaine bloque aussi ses sous-domaines (`mail.exemple.fr`). Bloquer une **messagerie grand
  public** (gmail.com, orange.fr, laposte.net…) demande une confirmation : cela empêcherait de nombreuses familles de
  réserver.
- **Depuis une annulation en masse** : sur la page de résultat, **« Bloquer ces adresses ou ce domaine »** propose les
  adresses (cochées) et les domaines (cochés, sauf messageries grand public) des rendez-vous annulés.
- **Débloquer** une adresse ou un domaine : bouton « Débloquer », après confirmation.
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
  professeurs, domaines autorisés des réglages, site de réservation) et ceux des administrations et académies
  (`….gouv.fr`, `ac-….fr`). Ils s'affichent en haut de la page, sous **« À vérifier »**, avec la raison (par exemple
  « 3 rendez-vous enregistrés avec ce domaine ») : cochez ceux que vous voulez vraiment bloquer, puis **Bloquer les
  domaines cochés** (ils rejoignent leur import), ou cliquez sur **Ne pas les bloquer**. Les autres domaines du
  fichier, eux, sont bloqués tout de suite, comme avant. Les adresses des familles ne sont jamais affichées :
  seulement le domaine et un nombre de rendez-vous. Une seule vérification attend à la fois : un nouvel import qui
  met d'autres domaines de côté la remplace (le message le dit ; les domaines de la précédente restent autorisés, et
  s'ajoutent un par un si besoin).
- **Débloquer un import** : chaque import apparaît dans le tableau **Imports** (date, motif, nombre de domaines) ;
  **Débloquer cet import** débloque d'un coup tous ses domaines, après confirmation, sans toucher aux autres entrées. Deux
  imports faits dans la même minute avec le même motif restent distincts : le second porte un numéro
  (« Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires »).
- **Rechercher** : la page n'affiche que les 200 premières entrées ; tapez tout ou partie d'un nom (par exemple
  « yopmail ») pour retrouver les autres. Sans accès à toutes les coordonnées, la recherche ne porte que sur les
  domaines.
- Ce que voit la famille : seulement **« Réservation impossible en ligne pour le moment — contactez le
  conservatoire »** (ou « Modification impossible en ligne » pour un déplacement). Rien n'indique que l'adresse est
  bloquée. Un agent peut toujours **saisir le rendez-vous** pour cette famille, et une famille peut toujours **annuler**
  son rendez-vous par son lien.
- Chaque blocage, déblocage et refus est inscrit au journal de sécurité (le numéro de la règle, jamais l'adresse
  saisie).
- Les adresses ne sont affichées en clair qu'aux administrateurs qui ont le droit « Toutes les coordonnées » ; pour
  les autres, elles sont masquées (`je…@exemple.fr`).
- Une **adresse** est débloquée automatiquement 12 mois après son blocage (réglage « Conservation des adresses
  bloquées », §1.2 ; la liste affiche la date) ; un **domaine** reste bloqué jusqu'à ce que vous le débloquiez. Revoyez
  la liste chaque trimestre (une adresse bloquée par erreur empêche une famille de réserver en ligne).
- La recherche dans la liste ne fait pas entrer l'adresse cherchée dans l'historique du navigateur ; quand des adresses
  s'affichent en clair, une ligne est ajoutée au journal des consultations (§7.3).

**Confirmation par e-mail** (Administration → Réglages → Réservation et rappels, « Exiger la confirmation par e-mail
des réservations en ligne », décochée par défaut) : le remède quand l'annulation en masse et les adresses bloquées ne
suffisent plus (un robot
qui change d'adresse et de domaine à chaque réservation). Une fausse adresse ne confirme jamais : le créneau est libéré
seul au bout du délai (30 minutes par défaut).

- Ce que voient les agents : le statut **« En attente de confirmation »** dans l'agenda, la liste (filtre « Statut »)
  et le détail. Un gestionnaire peut déplacer ou annuler une réservation en attente ; personne n'est prévenu par
  e-mail (l'adresse n'est pas vérifiée). La présence ne peut pas être saisie tant qu'elle n'est pas confirmée.
- Une famille qui n'a pas reçu l'e-mail : vérifier l'adresse (fiche du rendez-vous), la corriger au besoin (une
  nouvelle demande de confirmation part à la nouvelle adresse), ou « Envoyer un nouveau lien ». Si l'échéance est trop
  proche, annulez la réservation en attente et saisissez le rendez-vous vous-même (une saisie par un agent n'est
  jamais soumise à la confirmation).
- Renvoi par la famille (bouton « Renvoyer l'e-mail » de la page « Votre réservation reste à confirmer ») : une fois toutes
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
- Décocher ce réglage n'affecte pas les réservations déjà en attente : elles se confirment ou expirent normalement.

## 5. Rapports et export complet

Menu **Rapports** : rapports prêts à l'emploi, générateur (vous le partagez avec les gestionnaires), rapports
enregistrés. **Aucune coordonnée ni nom d'élève** dans les rapports : vous pouvez les montrer à la direction sans
risque. Le rapport « Par classe » n'existe plus, la classe n'étant plus demandée : un ancien favori ramène à l'accueil
des rapports, et un rapport enregistré qui regroupait ou filtrait par classe s'ouvre encore, regroupé autrement, avec
un message (son auteur clique sur « Mettre à jour ce rapport » pour ne plus le voir). Les classes des anciens
rendez-vous restent dans l'export complet.

**Export complet** (réversibilité) : Rapports → **Export complet des données** → **Télécharger** (lien aussi dans
« Données et sécurité »). Le fichier
contient **tout** : noms d'élèves, e-mails, téléphones, historique, comptes (sans mots de passe). Il sert à changer
d'outil un jour ou à conserver une copie de sécurité à la demande. **Précautions** : stockez-le dans un emplacement
protégé, ne l'envoyez jamais par e-mail non chiffré, supprimez-le quand il ne sert plus. Chaque téléchargement est
inscrit dans le journal de sécurité. (L'export complet **ne remplace pas** les sauvegardes de la DSI.) Il demande le
droit « Toutes les coordonnées » : sans lui, le lien n'est pas proposé et la page dit comment l'obtenir (fiche du
compte, §2.2). Si vous êtes
connecté depuis plus de 5 minutes, la page demande le code de votre application d'authentification avant le
téléchargement : un poste resté ouvert ne suffit pas pour tout emporter. Un compte supprimé (§2.4 bis) n'est plus
dans la liste des comptes de l'export : la case « Créé par (compte) » des créneaux ponctuels et fermetures, ou
« Compte de l'auteur » de l'historique, est alors vide ; dans l'historique, son nom reste dans « Nom de l'auteur » (le fichier
LISEZMOI.txt de l'export CSV le rappelle). L'export contient aussi les **créneaux personnels** de l'agenda (fichier
« creneaux-personnels » : titre, note, heures, blocage des réservations, agent qui l'a ajouté), les **catégories**
de l'agenda (fichier « categories-agenda » : communes ou propres à un professeur, avec leur couleur), la catégorie,
la couleur propre et la série de chaque élément, et la durée propre de chaque horaire habituel et de chaque ajout de
créneaux ponctuels. Le fichier « abonnements-outlook » est toujours vide : Rendevo ne propose plus de lien avec
Outlook, et le fichier reste là pour que les outils qui lisent l'export continuent de fonctionner. Les couleurs qu'un
agent a choisies pour lui seul et ses rappels ne sont pas exportés.

**Créneaux personnels de l'agenda** : les agents qui gèrent un agenda y ajoutent des réunions, concerts ou simples
notes, vus seulement des agents (voir le guide du professeur, « Créneaux personnels dans l'agenda »). Vous les voyez
et les gérez dans tous les agendas. Ils sont supprimés automatiquement quand ils sont terminés depuis la durée
« Conservation des données personnelles » (comme les rendez-vous anciens sont anonymisés). Le journal de sécurité
note chaque ajout, modification et suppression (heures et blocage, jamais le titre ni la note). Les **fermetures et
créneaux ponctuels** terminés depuis la même durée sont supprimés de même ; dans leur motif, n'indiquez jamais la
raison d'une absence (santé, vie privée).

**Rendez-vous anonymisés** : ils ne gardent plus leur référence, leur jour ni leur heure (ramenés au premier jour du
mois), ni leur historique. Ils ne sont plus dessinés dans l'agenda et restent comptés dans les rapports, **au mois** :
un rapport par jour ou par semaine qui couvre une période anonymisée les compte tous le 1er du mois (ou dans la
semaine qui le contient), et une période qui coupe un mois anonymisé le compte en entier ou pas du tout. Le rapport le
signale : choisissez alors des mois entiers et le regroupement par mois. Un rendez-vous rattaché à une
demande de la famille encore en attente (et les autres rendez-vous de la même adresse) n'est anonymisé qu'après le
traitement de la demande : « À traiter » le signale.

## 6. Afficher la réservation sur le site de la ville

Administration → **Réglages** → **Intégration** (une seule page : les sites autorisés et le code à coller). La
réservation fonctionne en page autonome (un simple lien suffit) ou **dans une page de votre site**.

1. **Autoriser le site de la ville** : dans « Sites autorisés à afficher la réservation », ajoutez l'adresse du site
   qui affichera la réservation, **une adresse par ligne**, en https, sans chemin ni joker : `https://www.exemple.fr`.
   Cliquez sur **« Enregistrer »**.
2. **Coller le code dans la page du site** : cliquez sur **« Copier le code »**.
3. Collez-le dans une page de votre site, à l'endroit voulu (WordPress : bloc « HTML personnalisé » ; Drupal,
   Joomla : un bloc ou une page en code HTML). La deuxième ligne (le script) est facultative : elle ajuste la hauteur
   du cadre pour éviter une double barre de défilement.
4. Enregistrez la page et ouvrez-la : la réservation doit s'afficher dans le cadre.

Sur un site **non autorisé**, le cadre reste vide : c'est voulu, pour qu'on ne puisse pas copier votre réservation sur
un site malveillant. Si vous changez l'adresse de votre site (par exemple `www` ajouté ou retiré), mettez la liste à
jour.

## 7. Données personnelles : ce que fait l'application, ce qui vous incombe

**Ce que l'application fait seule** (chaque nuit) : à l'échéance de la durée de conservation réglée dans
« Conservation des données », elle **efface les noms, e-mails et téléphones** des rendez-vous terminés, ainsi que les liens personnels
et les e-mails liés ; elle supprime les anciens journaux. Les **statistiques anonymes** (nombre de rendez-vous par
période, instrument, présence) restent disponibles dans les rapports.

**Ce qui vous incombe** (avec le délégué à la protection des données) :

- faire valider les **durées de conservation** (12 mois par défaut) et les **mentions d'information** ;
- tenir à jour le **registre des traitements** ([modèle fourni](../securite/registre-rgpd.md)) ;
- répondre aux **demandes des personnes** (accès, rectification, effacement) **dans un délai d'un mois**. Les familles
  peuvent les envoyer depuis leur lien personnel : elles arrivent en haut de la page **Administration → Données et
  sécurité → Demandes des familles**, et un e-mail prévient les administrateurs qui ont le droit « Toutes les
  coordonnées » (§7.1). La **rectification** se fait en modifiant le rendez-vous. L'**accès** et l'**effacement** se
  font depuis la **fiche de l'inscrit**, sur la même page (§7.1 et §7.2), sans passer par le serveur ;
- consulter de temps en temps le **journal des consultations** (§7.3), et le transmettre au délégué à la protection
  des données s'il le demande ;
- **ne pas conserver** de copies des données en dehors de l'application (exports, captures d'écran, tableurs).

Une **violation de données** (compte piraté, fichier envoyé à la mauvaise personne, perte d'un appareil) doit être
signalée **immédiatement** au délégué à la protection des données et au RSSI : la collectivité a 72 heures pour notifier la CNIL
([incident.md, §6](../exploitation/incident.md)).

### 7.1 La fiche d'un inscrit ; effacer ses données à sa demande (droit à l'effacement)

La page **Demandes des familles** (Administration → Données et sécurité) est visible de tout administrateur, mais elle
ne s'ouvre qu'avec le droit « Toutes les coordonnées » : sans lui, elle dit à qui s'adresser.

**La liste des inscrits.** La page commence par la liste de **tous les inscrits** dont les données ne sont pas
encore effacées, rangés par nom de l'élève. Elle montre seulement les noms, le nombre de rendez-vous et la date du
prochain (ou du dernier) : ni e-mail ni téléphone. Pour filtrer la liste, tapez un nom ou un prénom dans le champ
« Chercher un nom ou un prénom ». Une **fiche** regroupe tous les rendez-vous pris avec **une même adresse e-mail** :
des frères et sœurs réservés avec la même adresse sont sur la même fiche.

**Les demandes des familles.** Depuis son lien personnel, une famille peut cliquer sur **« Demander mes données ou
leur effacement »** et choisir : recevoir une copie de ses données, faire corriger une information (elle précise
laquelle) ou faire effacer ses données. La demande vaut pour toute la fiche. Chaque demande envoie un **e-mail** aux
administrateurs qui ont le droit « Toutes les coordonnées » : type de demande et date limite de réponse, sans
nom ni coordonnée de la famille. En haut de la page, la liste **« Demandes des familles à traiter »** les montre,
la plus ancienne d'abord, avec la date limite (un mois après la demande) ou **« En retard »** ; elles figurent aussi
dans **« À traiter »**, l'accueil de l'administration. Chaque ligne ouvre la fiche, où un encadré rappelle la demande, les précisions de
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
délégué à la protection des données reste demandé pour l'export et l'effacement.

**La fiche.** Elle montre les élèves et leurs instruments, l'adresse e-mail et les téléphones, les rendez-vous à venir
et l'historique (chaque date ouvre le rendez-vous), et la date à laquelle toute la fiche sera effacée d'elle-même si
rien ne change. En haut, deux boutons : **« Exporter ses données »** (§7.2) et **« Anonymiser la fiche »**. Chaque
ouverture d'une fiche est notée au journal des consultations (§7.3). Depuis un rendez-vous (sa fiche dans l'agenda ou
la liste des réservations), le bouton **« Fiche de la famille (données personnelles) »** y mène directement. Pour
corriger un nom ou une coordonnée (droit de rectification), modifiez le rendez-vous concerné.

**Effacer à la demande.** L'anonymisation automatique efface les données après la durée de conservation réglée dans
« Conservation des données » (12 mois par défaut). Une famille peut demander l'effacement **plus tôt** :

1. **Avant** : vérifiez l'identité du demandeur (par exemple, la demande vient de l'adresse e-mail utilisée pour
   réserver) et demandez au délégué à la protection des données le **numéro du dossier** (par exemple
   `DEM-2026-014`).
2. **Ouvrir la fiche**, puis **« Anonymiser la fiche »**. Rien n'est encore modifié : la page dit ce qui va se passer
   (nombre de rendez-vous anonymisés, rendez-vous à venir annulés et créneaux libérés). Le détail (lignes d'historique,
   liens personnels, e-mails en attente, adresses bloquées, annulations en masse qui citent l'adresse)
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
   demande de la famille) »). Si l'adresse fait partie des
   **adresses bloquées**, elle le reste, sauf si vous cochez « Débloquer aussi cette adresse » (à décider avec le
   délégué à la protection des données : une adresse bloquée pour un abus peut être gardée).
4. **Code** : si votre dernière double authentification date de plus de 5 minutes, l'application redemande un code de
   votre application d'authentification (les codes de secours ne sont pas acceptés ici). Un compte Microsoft sans
   code d'application doit se déconnecter puis se reconnecter.
5. **Reçu** : après « Anonymiser définitivement », la page affiche un **reçu** (numéro, date, auteur, nombres, références des rendez-vous effacés), sans
   nom ni coordonnée de la famille (références et numéro de dossier restent des données pseudonymes). Imprimez-le ou
   enregistrez-le en PDF (Ctrl+P) pour le dossier du délégué à la protection des données. Les reçus restent
   consultables depuis la même page (partie « Demandes traitées »).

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
être gardé **hors de l'application**, au dossier du délégué à la protection des données. Il liste les références des rendez-vous effacés, qui
permettent de refaire l'effacement par référence ([sauvegarde-restauration.md](../exploitation/sauvegarde-restauration.md)).

L'exploitant peut toujours effacer en ligne de commande, sur le serveur (même traitement). Le numéro du dossier du
délégué à la protection des données est obligatoire : la commande crée le même reçu que la page (visible dans la liste
des demandes traitées, « traitée par : Commande erase_personal_data (serveur) ») et affiche les références d'origine,
à garder au dossier pour refaire l'effacement après une restauration :

```
resco-manage erase_personal_data --dossier DEM-2026-014 --reference ABCD2345
resco-manage erase_personal_data --dossier DEM-2026-014 --email famille@exemple.fr [--cancel-future]
```

### 7.2 Répondre à une demande d'accès (extrait des données)

Sur la fiche de l'inscrit (§7.1), le bouton **« Exporter ses données »** ouvre une page qui dit ce que contient
l'extrait et demande le numéro du dossier du délégué à la protection des données, le format et, si besoin, un code de votre application
d'authentification (comme pour l'effacement, étape 4). L'extrait donne tout ce que l'application détient sur les
rendez-vous de la fiche : informations saisies, historique, e-mails préparés (objet et dates,
le texte d'un e-mail envoyé n'étant pas gardé), liens personnels, adresses bloquées, consultations de ses coordonnées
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
annulation en masse, export complet, page « E-mails », demandes des familles et fiche d'un inscrit, adresses bloquées) ajoute une ligne au
**journal des consultations** (**Administration → Données et sécurité → Journal des consultations**) : l'agent, la date, le type d'accès, les références des rendez-vous
affichés (ou leur nombre pour un gros export). Le journal ne contient **jamais** la donnée elle-même. Filtrez par agent,
par période ou par référence de rendez-vous ; le bouton « Exporter » produit un fichier CSV pour le délégué à la
protection des données (l'export est lui-même noté au journal de sécurité). Les consultations par un agent **sans** le
droit de voir les coordonnées ne sont pas notées, puisqu'il ne les voit pas. La durée de conservation du journal se
règle dans « Conservation des données » (12 mois par défaut, à valider avec le délégué à la protection des données).

## 8. Calendrier de vos tâches

| Quand | Quoi |
|---|---|
| Chaque semaine | Journal de sécurité ; onglet « À traiter » de l'administration (e-mails en échec, comptes bloqués, invitations à renvoyer). |
| Chaque mois | Coup d'œil au journal des consultations (volumes inhabituels, agent qui consulte hors de son activité). |
| À chaque arrivée ou départ d'un agent | Créer ou désactiver son compte (compte de l'annuaire compris : §2.6). |
| À chaque rentrée / changement d'horaires | Horaires habituels (et leurs durées), créneaux ponctuels et prioritaires, fermetures des professeurs ; liste des instruments. |
| Chaque trimestre | Revue des comptes et des droits ; revue des adresses bloquées ; vérifier avec la DSI que l'exercice de restauration a été fait. Si des comptes sont reliés à l'annuaire : revue des départs (`ldap_check --comptes`) et exercice du compte de secours (§2.6). |
| Chaque année | Relecture des mentions d'information, de la durée de conservation et du registre avec le délégué à la protection des données ; mise à jour de la liste des sites autorisés. |
