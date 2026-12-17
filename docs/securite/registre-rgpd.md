# Registre des activités de traitement : fiche « Réservation d'accompagnements musicaux »

> **MODÈLE à valider par le délégué à la protection des données (DPO) de la collectivité.** Ce document est
> préparé à partir du fonctionnement réel de l'application (version 0.7.0-rc10). Les éléments entre crochets sont à
> compléter ou à confirmer. Il ne constitue ni un avis juridique ni une analyse d'impact (AIPD), dont la nécessité est
> à apprécier par le DPO (§12). Exigence : ENF-06 (article 30 du RGPD).

| | |
|---|---|
| Version de la fiche | 0.3 (brouillon) |
| Date de création | [à compléter] |
| Dernière mise à jour | 11/12/2026 : version 0.7.0-rc10, une seule page de connexion pour les comptes locaux et les comptes de l'annuaire (aucune donnée nouvelle) ; version 0.7.0-rc9, liaison à l'annuaire sans chiffrement possible sur décision de la DSI ; version 0.7.0-rc8, mot de passe du compte de service de l'annuaire (aucun changement des données) ; version 0.7.0-rc7, agenda et alignement des champs (aucun changement des données) ; version 0.7.0-rc6, textes du site modifiables (aucune donnée des familles) ; 10/12/2026 : réponse du DPO : responsable du traitement (Montluçon Communauté), base légale (intérêt légitime), contact du délégué, durées de conservation (§1, §2, §8) ; 09/12/2026 : version 0.7.0-rc5, désinstallation complète (effacement de toutes les données du serveur ; réglages gardés pour la réinstallation, dont l'adresse et le nom du premier administrateur) (§8, §14) ; 09/12/2026 : version 0.7.0-rc4, demandes des familles sur leurs données envoyées depuis le lien personnel (copie, correction, effacement), contact du délégué toujours affiché sur la page « Confidentialité » (§4, §8, §10, §14) ; 02/12/2026 : version 0.7.0-rc3, motif d'annulation obligatoire (§4, §12, §14) ; 01/12/2026 : version 0.7.0-rc2, lien avec Outlook retiré (abonnement d'agenda, invitations jointes aux e-mails des professeurs, nom de l'élève dans Outlook) : plus aucune donnée envoyée vers Outlook, anciennes adresses d'abonnement gardées en base sans usage (§4, §6, §7, §8, §14) ; 10/11/2026 : version 0.6.1, durée d'un rendez-vous modifiable par un agent (aucune nouvelle donnée) ; 10/11/2026 : version 0.6.0, catégories et rappels de l'agenda, lien avec Outlook (facultatif et désactivé par défaut), export complet (§4, §6, §7, §8, §14) ; 08/11/2026 : version 0.5.0, instrument choisi dans une liste, classe plus demandée, créneaux prioritaires (réponse de la famille), créneaux personnels de l'agenda, affichage de l'agenda propre à chaque agent (§3, §4, §6, §8, §10, §14) ; 05/11/2026 : version 0.4.1, adresses de notification des professeurs (décision), comptes d'agents désactivés gardés sans limite et suppression définitive possible (§6, §8, §14) ; 04/11/2026 : mise à jour après l'audit de la version 0.3.4 (contact du délégué, durées réelles des journaux, liste de blocage, extrait, cookie des formulaires) (§14) ; 17/10/2026 : sessions ouvertes des agents (limite de sessions simultanées) ; 16/10/2026 : connexion facultative des agents par l'annuaire de la collectivité, puis par le compte Microsoft de la collectivité (Entra ID) ; sécurité des comptes des agents (codes de secours, appareil reconnu) (§14) |
| Validée par le DPO le | [à compléter] |
| Version de l'application décrite | 0.7.0-rc10 (11/12/2026 : une seule page de connexion pour tous les agents, sans changement des données) ; 0.7.0-rc9 (11/12/2026 : liaison à l'annuaire sans chiffrement possible, sur décision de la DSI) ; 0.7.0-rc8 (11/12/2026 : caractères acceptés dans le mot de passe du compte de service de l'annuaire, sans changement des données) ; 0.7.0-rc7 (11/12/2026 : affichage de l'agenda et des formulaires, sans changement des données) ; 0.7.0-rc6 (11/12/2026 : textes du site modifiables par les administrateurs, sans donnée des familles) ; 0.7.0-rc5 (09/12/2026 : désinstallation complète, sans nouvelle donnée) ; 0.7.0-rc4 (09/12/2026 : demandes des familles depuis le lien personnel, fiche par inscrit pour les administrateurs) ; 0.7.0-rc3 (02/12/2026 : motif d'annulation) ; 0.7.0-rc2 (01/12/2026 : lien avec Outlook retiré ; aucune nouvelle donnée personnelle depuis la 0.6.1) ; 0.6.1 (10/11/2026 : durée d'un rendez-vous modifiable dans l'agenda) ; 0.6.0 (10/11/2026 : catégories et couleurs de l'agenda, glisser-déposer et éléments répétés chaque semaine, rappels dans le navigateur, lien avec Outlook facultatif) ; 0.5.0 (06/11/2026 : liste des instruments, classe retirée, créneaux prioritaires, créneaux personnels, agenda modifiable et personnalisable ; 0.4.1 : suppression définitive d'un compte d'agent désactivé ; 0.4.0 : corrections de l'audit de la 0.3.4) ; la connexion par l'annuaire et celle par le compte Microsoft restent **inactives** tant que l'exploitant ne les a pas configurées (`RESCO_LDAP_URI`, `RESCO_OIDC_ISSUER`) |

## 1. Responsable de traitement

| | |
|---|---|
| Organisme | Montluçon Communauté — Conservatoire de Montluçon |
| Représentant | [nom et fonction de l'autorité, par exemple le Maire / le Président] |
| Service opérationnel | Conservatoire de Montluçon, service « Accompagnement musical » |
| Responsable fonctionnel | Titulaire du rôle Administrateur de l'application : [nom, fonction, coordonnées] |
| Délégué à la protection des données | dpo@montlucon-communaute.fr — réglage de l'application « Contact du délégué à la protection des données » (Paramètres → Informations aux familles), rempli au départ : affiché dans un encadré en haut de la page « Confidentialité » (adresse e-mail en lien), sous le formulaire de réservation et en bas des e-mails aux familles |
| Contact des personnes concernées | [adresse électronique et postale du conservatoire ; affichées dans l'application, paramètre « E-mail de contact »] |

Le **porteur du projet** a développé l'application sur son temps personnel (voir ENF-02). S'il intervient sur la
production, il est **sous-traitant** au sens de l'article 28 du RGPD et une clause doit encadrer cet accès
([architecture §5](../cadrage/03-architecture.md)). La **DSI** [Ville / Communauté : à préciser] héberge le service
(sous-traitant ou service du responsable de traitement, selon l'organisation). Elle gère aussi l'**annuaire de la
collectivité** (Active Directory), que l'application interroge si la connexion par l'annuaire est activée (§6).

## 2. Nom et finalités du traitement

**Nom** : Réservation en ligne de rendez-vous d'accompagnement musical (Rendevo).

**Finalités** (déterminées, explicites et légitimes) :

1. Permettre aux familles de réserver, déplacer et annuler un rendez-vous d'accompagnement musical avec un
   professeur du conservatoire.
2. Organiser les plannings des professeurs et gérer les rendez-vous (confirmations, rappels, annulations, absence
   d'un professeur).
3. Informer les familles par e-mail (confirmation, modification, annulation, rappel).
4. Suivre la fréquentation et la présence de manière **statistique et anonyme** (rapports).
5. Assurer la sécurité du service (authentification des agents, journal de sécurité, prévention des abus et des
   réservations parasites). Un agent se connecte avec un compte propre à l'application (« compte local ») ou, si la
   fonction est activée et que l'administrateur l'a décidé pour lui, avec le mot de passe de sa session de travail,
   vérifié par l'annuaire de la collectivité (« compte de l'annuaire »), ou avec son compte Microsoft de la
   collectivité, vérifié par Microsoft Entra ID (« compte Microsoft » ; l'application ne voit pas le mot de passe).
6. Tracer les consultations des coordonnées des familles par les agents (journal des consultations) et garder la
   preuve des demandes d'exercice des droits traitées (reçus), pour répondre au DPO et aux personnes concernées.

**Base légale** (retenue par le DPO) : intérêt légitime du responsable de traitement (article 6.1.f). Les envois
d'e-mails relèvent de la gestion du rendez-vous demandé. Le consentement n'est pas la base de ce traitement.

## 3. Catégories de personnes concernées

| Catégorie | Précision |
|---|---|
| **Élèves**, dont des **mineurs** | Personnes pour lesquelles un rendez-vous est pris |
| **Responsables légaux / familles** | Personnes qui réservent et reçoivent les e-mails (la réservation est ouverte à tous, pas seulement aux élèves inscrits) |
| **Agents de la collectivité et professeurs** | Utilisateurs de l'espace de gestion (professeurs, gestionnaires, administrateur, lecteurs), dont ceux dont le compte est relié à l'annuaire de la collectivité (au moins un administrateur reste en compte local) |
| **Visiteurs du site** | Adresse IP dans les journaux de sécurité et d'accès |
| **Personnes citées dans un créneau personnel** (novembre 2026) | Le titre et la note d'un créneau personnel de l'agenda sont des textes libres d'un agent : ils peuvent citer une personne (« Rendez-vous avec la maman de Léa »). Les guides demandent de ne pas y écrire d'information sur la santé ou la vie privée |

## 4. Catégories de données

| Catégorie | Données | Caractère |
|---|---|---|
| Identité de l'élève | Nom, prénom | Obligatoire |
| Contact de la famille | Adresse e-mail | Obligatoire |
| | Numéro de téléphone | Facultatif |
| Scolarité / pratique | Instrument (choisi dans la liste de l'administrateur) | Obligatoire |
| | Classe : **n'est plus demandée** (novembre 2026) ; les valeurs saisies avant restent dans l'historique et les exports des anciens rendez-vous, jusqu'à leur anonymisation | Ancien champ facultatif |
| Rendez-vous | Professeur, date, heure, durée, statut (confirmé, annulé, honoré, absent, **en attente de confirmation**, **demande prioritaire à confirmer**), motif d'annulation (obligatoire depuis la version 0.7.0-rc3 : écrit par l'agent, ou choisi par la famille dans une liste fermée — « Maladie », « Empêchement », « Erreur de date ou d'horaire », « Rendez-vous plus nécessaire » — ou écrit en 150 caractères au plus avec « Autre »), origine (public / agent), référence ; si la confirmation par e-mail est exigée : échéance de confirmation et date de la confirmation par la famille | Générées |
| Créneau prioritaire (novembre 2026) | Sur un créneau proposé en priorité à certains élèves (par défaut, les élèves qui préparent un examen ; texte choisi par l'agent pour chaque ouverture) : motif du créneau, **réponse de la famille à la question** (« Oui » / « Non »), rendez-vous qui a pris la place d'un rendez-vous « Non » (référence, dans l'historique). Un rendez-vous « Non » peut être annulé au profit d'un élève qui répond « Oui », jusqu'à une date limite affichée à la famille avant qu'elle valide ; si un agent enregistre ensuite la réponse « Non » (correction), la famille en est prévenue par e-mail avec la date limite. La réponse n'est **jamais** écrite dans le journal de sécurité ni dans le journal du système (seulement « rendez-vous remplacé » et « demande prioritaire ») : elle ne reste que sur le rendez-vous et dans son historique, effacés avec lui | Obligatoire pour la famille sur un tel créneau ; facultative pour un agent |
| Créneau personnel de l'agenda (novembre 2026) | Professeur, date, heures, **titre** (80 caractères) et **note** (500 caractères) saisis librement par un agent, case « Bloquer les réservations », agent qui l'a ajouté (nom gardé si son compte est supprimé), dates d'ajout et de modification. Vu **seulement des agents** qui voient l'agenda du professeur ; **jamais des familles** (pages publiques, version intégrée, lien personnel, e-mails, extrait remis à une famille). Le journal de sécurité garde l'ajout, la modification et la suppression **sans le titre ni la note** (seulement les heures et le blocage) | Saisies par un agent |
| Catégories et rappels de l'agenda (version 0.6.0) | **Catégories** (nom libre de 40 caractères et couleur, communes ou propres à l'agenda d'un professeur, agent qui l'a créée) ; catégorie, couleur propre et série (éléments répétés chaque semaine) de chaque rendez-vous, créneau personnel, ouverture ou fermeture ; **couleur choisie par un agent pour lui seul** et **rappels** choisis par un agent pour un élément (délai : 5 minutes à 1 jour). Préférences de travail des agents, sans donnée des familles ; rappels et couleurs personnelles supprimés avec le compte de l'agent, jamais envoyés ailleurs que dans son navigateur | Saisies par les agents |
| Historique | Qui (agent, famille par lien, système), quand, quelles modifications. Le nom de l'agent est noté à chaque action : il reste affiché « Prénom Nom (compte supprimé) » après la suppression de son compte | Générées |
| Lien personnel | Empreinte du jeton, dates de création, de dernier usage, de révocation (le jeton lui-même n'est pas stocké) | Générées |
| Comptes d'agents | Nom, adresse e-mail, rôle, périmètre, habilitation « coordonnées », empreinte du mot de passe (Argon2), secret de double authentification (**chiffré** avec une clé du serveur hors de la base), **empreintes des codes de secours** (jamais les codes ; date de création et d'utilisation), compteurs de connexion, préférences de notification, **affichage de l'agenda choisi par l'agent pour lui-même** (novembre 2026 : couleurs des cases, informations écrites dans les cases, heures et jours de la grille, présentation ; supprimé avec le compte), **mode de connexion** (compte local, annuaire de la collectivité ou compte Microsoft de la collectivité) | Générées / saisies |
| Compte relié à l'annuaire (si la fonction est activée) | **Identifiant immuable de l'entrée** de l'agent dans l'annuaire (`objectGUID` ou `entryUUID` : donnée d'identification pseudonyme, jamais affichée en entier ni exportée) ; compteur de mots de passe d'annuaire refusés et date de fin de suspension de l'accès par l'annuaire. **Aucun mot de passe** : le mot de passe local est inutilisable (la base l'impose) et le mot de passe d'annuaire n'est jamais enregistré | Lue dans l'annuaire (identifiant) / générées |
| Compte relié au compte Microsoft (si la fonction est activée) | **Identifiant immuable** de l'agent chez Microsoft : « ID d'objet » (`oid`) et ID du locataire (`tid`), sous la forme `oid:<oid>@<tid>` (donnée d'identification pseudonyme, jamais affichée en entier ni exportée). **Aucun mot de passe**, aucun jeton, aucun nom ni adresse reçus de Microsoft | Saisi par l'administrateur (fourni par la DSI), confirmé par Microsoft à l'activation |
| Journaux de sécurité | Date, type d'événement, compte (nom et adresse recopiés dans la ligne si le compte est supprimé, comme le nom de l'agent qui a agi), **adresse IP**, détails. Pour la connexion par l'annuaire : motif du refus, cause technique prise dans une liste fermée (dont la catégorie d'un mot de passe refusé par l'annuaire : incorrect, expiré, à changer, compte verrouillé ou désactivé, hors des heures ou du poste autorisés), empreinte de l'adresse saisie (jamais l'adresse elle-même), 8 premiers caractères de l'identifiant d'entrée lors d'un rattachement (jamais l'identifiant entier ni le nom de l'entrée) | Générées |
| Sessions ouvertes des agents (limite de sessions simultanées, page « Mes sessions ») | Compte, date de connexion, **appareil approximatif** (navigateur et système, déduits de l'en-tête `User-Agent` qui n'est **pas** conservé : « Firefox · Windows »), **adresse IP masquée** (dernier nombre en IPv4 : `192.0.2.x` ; trois premiers groupes en IPv6), clé de la session. Montrées à l'agent seul ; le journal de sécurité garde le nombre de sessions fermées et la limite | Générées |
| Journaux techniques | Adresse IP, date, chemin visité (jetons masqués), navigateur, code de réponse (nginx) ; événements de l'application (journald) : type d'événement, compte d'agent, **adresse IP** et détails ; pour une action de famille, **sans aucun numéro de rendez-vous** (ni le rendez-vous concerné, ni l'ancien pour une réservation refaite) (l'adresse IP n'y est donc plus reliée à la famille) | Générées |
| File d'e-mails | Destinataire, objet, statut d'envoi ; le contenu est effacé après envoi **ou annulation** (il peut contenir un lien secret) ; une invitation d'agenda mise en file par une version précédente est effacée de la même façon et n'est jamais envoyée | Générées |
| Anciennes adresses d'abonnement d'agenda (lien avec Outlook des versions 0.6.0 à 0.7.0-rc1, **retiré**) | Une ligne par professeur qui en avait créé une : sel et empreinte du jeton (l'adresse ne répond plus : « introuvable »), choix « créneaux personnels compris », dates de création et de dernière lecture. **Gardées en base sans usage** (retour arrière simple vers la version précédente) : ni lues, ni affichées, ni exportées, ni transmises. **Plus aucune donnée n'est envoyée vers Outlook** (ni abonnement, ni invitation jointe aux e-mails des professeurs, ni nom de l'élève) | Générées |
| Liste de blocage (EF-24) | Adresses e-mail (forme canonique) et domaines interdits pour les réservations en ligne, motif, auteur, date. Une adresse bloquée peut être celle d'une vraie personne dont l'adresse a été utilisée par un tiers | Saisies par un administrateur |
| Annulations en masse (EF-23) | Auteur, date, critères de recherche (peuvent contenir une adresse e-mail ou un domaine), motif, numéros des rendez-vous annulés | Générées |
| Journal des consultations (EF-26) | Agent (nom et adresse recopiés dans la ligne si son compte est supprimé), date et heure, type d'accès (fiche, liste, export, liste de blocage…), **références** des rendez-vous dont les coordonnées ont été affichées (au plus 500 par ligne) et nombre de lignes (pour la liste de blocage : nombre d'adresses affichées en clair, sans référence). **Jamais** la donnée affichée elle-même. Donnée personnelle des **agents** (traçabilité de leurs accès), indirectement liée aux familles par la référence | Générées |
| Demandes des familles envoyées depuis le lien personnel (EF-25) | Rendez-vous d'où part la demande, type (copie, correction ou effacement), date, **précisions** écrites par la famille (facultatives, sauf pour une correction ; 1 000 caractères au plus), date de traitement et administrateur qui l'a traitée. Les précisions sont effacées dès que la demande est traitée | Saisies par la famille |
| Reçus des demandes traitées (EF-25) | Type (effacement ou accès), numéro du dossier du DPO, agent, date, critère utilisé (« référence » ou « adresse », jamais sa valeur), nombres, références des rendez-vous. Ni nom ni coordonnée de la famille, mais des **données pseudonymes** : la famille connaît ses références et le dossier du DPO relie le numéro de demande à la personne ; elles servent à refaire l'effacement après une restauration | Générées |

**Aucune donnée sensible** (article 9) ni donnée de paiement ni donnée d'opinion n'est collectée. Le texte d'une
ouverture prioritaire est choisi par l'agent : il ne doit jamais désigner une donnée sensible (santé, handicap…) ; les
guides le rappellent, et la réponse « Oui » ne doit révéler qu'une situation scolaire (préparer un examen, par exemple).
**Point à apprécier par le DPO (version 0.7.0-rc3)** : le motif d'annulation « Maladie », proposé à la famille à la
demande du conservatoire, dit seulement que l'élève (ou un proche) est malade, sans aucun détail ; il peut néanmoins être
regardé comme une donnée concernant la santé (article 9). Mesures : aucun détail n'est demandé ni gardé (un texte écrit
avec « Maladie » est ignoré), la famille peut toujours choisir « Empêchement » ; le motif n'est lu que par les agents qui
voient le rendez-vous et par son professeur (e-mail d'annulation, s'il a choisi d'être prévenu à chaque événement) ; il
est effacé par l'anonymisation (12 mois, ou 30 jours pour une réservation jamais confirmée) et par l'effacement à la
demande, et figure dans l'extrait remis à la famille. Si le DPO l'écarte, il suffit de retirer « Maladie » de la liste
(`personal/forms.py`, `CANCEL_REASONS`) : les motifs déjà enregistrés suivent les durées ci-dessus. Pas de
décision automatisée ni de profilage. **Pas de cookie de suivi, pas de service tiers pour le fonctionnement de l'application, pas d'outil de
mesure d'audience.** Cookies strictement nécessaires : protection contre les envois frauduleux (CSRF `resco_csrf`, tous
visiteurs sur la page autonome, **effacé à la fermeture du navigateur**), session (agents, et famille qui ouvre son lien
ou vient de réserver ; effacée à la fermeture du navigateur), page « Votre réservation reste à confirmer » (`resco_merci`,
seulement pour une réservation à confirmer : identifiant et heure de la réservation, signés ; chemin `/merci/`, effacé
à la fermeture du navigateur, 25 heures au plus), **« appareil reconnu »**
(agents seulement, `resco_appareil`, limité à l'espace agents, 90 jours : numéro du compte, identifiant aléatoire
de l'appareil et empreinte de l'état du compte, signés ; sert uniquement à ne pas bloquer l'agent quand un tiers
fait verrouiller son compte, sécurité : cookie strictement nécessaire, sans consentement). **Stockage dans l'onglet du
navigateur** (`sessionStorage`, jamais envoyé au serveur, effacé à la fermeture de l'onglet) : la saisie du formulaire
des familles (nom et prénom de l'élève, adresse e-mail, instrument, téléphone), pour la reprendre quand la
famille change de créneau, plus reprise après **10 minutes** sans frappe et effacée dès que la réservation est
enregistrée (la page « Confidentialité » le dit) ; côté agents, la saisie d'un formulaire en cours quand la session
expire (« Me reconnecter »), jamais les mots de passe ni les codes, remise après la reconnexion pour le même agent et
la même page, **une heure** au plus. Ces deux stockages servent seulement au service demandé (strictement
nécessaires, sans consentement). Les essais d'un appareil
reconnu sont comptés en base (compteurs de limitation de débit, supprimés par la purge de nuit : 3 jours au plus, voir les durées de conservation). L'**adresse IP** est inscrite dans
le journal de sécurité (tronquée au bloc /64 pour l'IPv6) et dans les journaux du serveur web.

**Connexion par l'annuaire : données lues ou transmises, mais non conservées.**

| Donnée | Quand | Ce qu'en fait l'application |
|---|---|---|
| **Nom affiché de l'entrée** (`displayName`, sinon `cn`) | Au **rattachement** seulement : création d'un compte de l'annuaire, page « Relier à l'annuaire » | Montré une fois à l'administrateur, dans le message de confirmation, pour qu'il vérifie qu'il a relié la bonne personne. **Jamais enregistré** en base ni écrit au journal. Le message transite par le cookie de messages de Django (signé mais non chiffré, `HttpOnly`, `Secure`) dans le navigateur de l'administrateur, et disparaît dès l'affichage de la page suivante ; exceptionnellement, si ce cookie déborde, par la session (supprimée chaque nuit, jamais sauvegardée). La commande de diagnostic `ldap_check --email` l'affiche aussi, dans le terminal de l'exploitant seulement |
| **Mot de passe de session** de l'agent | À chaque connexion par l'annuaire, et à la première activation | Transmis à l'annuaire dans un canal chiffré et vérifié (en clair seulement si la DSI a choisi `RESCO_LDAP_TLS=non` : risque décrit dans `docs/securite/mesures.md`, limite n° 32), seulement pour un compte activé et non bloqué (page de connexion), ou après un lien d'activation valable, et dans la limite du budget d'échecs du compte. Il ne reste que dans la mémoire du processus, le temps de la requête : ni en base, ni en cache, ni en session, ni dans un journal, ni dans un rapport d'erreur |
| DN de l'entrée (son « chemin » dans l'annuaire) | À chaque connexion | Renvoyé par la recherche et réutilisé aussitôt pour vérifier le mot de passe ; en mémoire le temps de la requête, jamais enregistré ni journalisé |
| Groupes, état du compte, adresse e-mail de l'annuaire | — | Non lus : l'appartenance au groupe d'admission et, selon le filtre choisi par la DSI, l'état du compte sont évalués par l'annuaire lui-même (filtre de recherche). Seule exception : quand l'annuaire refuse un mot de passe, la catégorie de ce refus est inscrite au journal (voir ci-dessus). L'adresse e-mail n'est envoyée à l'annuaire qu'au rattachement (et par `ldap_check --email`), comme critère de recherche |

**Connexion par le compte Microsoft : données reçues de Microsoft Entra ID, non conservées.** À chaque connexion,
l'application reçoit de Microsoft, dans un échange direct chiffré et vérifié, un jeton d'identité signé contenant :
`oid`, `tid`, `sub` (identifiants), `name` (nom affiché), `preferred_username` (nom d'utilisateur, souvent l'adresse
professionnelle), les dates d'émission et d'expiration, l'identifiant de session Microsoft (`sid`) et, si la DSI les
a ajoutées, `acct` (membre ou invité), `amr`, `acrs`, `auth_time` (méthodes et date de l'authentification). Seuls
`oid` et `tid` servent (comparés à l'identifiant enregistré) ; le jeton et toutes les autres valeurs ne vivent que
le temps de la requête : **ni en base, ni en session, ni dans un journal**. L'application ne demande aucune
permission d'accès aux données Microsoft 365 (aucune API Microsoft Graph). Le journal ne garde que le motif d'un
refus (liste fermée) et, pour un rattachement ou une activation refusée, 8 caractères de l'identifiant.
**Export des ID d'objet** fourni par la DSI pour relier les comptes : fichier interne, à **détruire** après la saisie.

## 5. Origine des données

Saisie directe par la famille (formulaire public) ; saisie par un agent (rendez-vous pris par téléphone ou au
guichet) ; générées par l'application (références, historique, journaux). Comptes reliés à l'annuaire : l'identifiant
de l'entrée est lu dans l'**annuaire de la collectivité** par le compte de service de l'application, quand
l'administrateur relie le compte ; le nom affiché de l'entrée est lu au même moment, montré à l'administrateur et non
conservé (§4). L'existence de l'entrée est ensuite vérifiée à chaque connexion. Comptes Microsoft : l'« ID d'objet »
de l'agent est fourni par la DSI (centre d'administration Entra ID) et saisi par l'administrateur ; il est confirmé
par Microsoft lors de l'activation, puis à chaque connexion (§4).

## 6. Destinataires

| Destinataire | Accès | Condition |
|---|---|---|
| Agents habilités du conservatoire | Selon rôle et périmètre. **Coordonnées** (e-mail, téléphone) : habilitation distincte (aucune / de ses rendez-vous / toutes) | Compte nominatif, double authentification obligatoire |
| Professeur concerné | Ses propres rendez-vous. **Par e-mail** (si activé) : nom, prénom, instrument et référence de l'élève (et, pour un créneau prioritaire, la réponse à la question posée à la famille), à l'adresse de notification renseignée pour ce professeur | Idem. **Attention** : l'adresse de notification est choisie par le professeur ; si elle n'appartient pas à la collectivité (messagerie personnelle), il s'agit d'une transmission à un tiers, voire hors UE. **Décision du 05/11/2026 (porteur du projet) : les adresses de notification ne sont pas réservées à la messagerie de la collectivité** ; le professeur choisit son adresse, et la page « Confidentialité » le dit aux familles. Le réglage « Domaines autorisés pour les adresses de notification des professeurs » (Paramètres) reste disponible, **facultatif et vide par défaut** (toutes les adresses acceptées) : rempli avec le domaine de la collectivité, toute autre adresse serait refusée à la saisie et ne recevrait plus rien. Rien ne part non plus après le départ du professeur (tous ses comptes Professeur désactivés ; un professeur sans compte Professeur reste prévenu). Ces deux règles sont vérifiées au moment de l'envoi, y compris pour un e-mail resté en file après une panne puis renvoyé ; un e-mail en file pour une adresse que le professeur a changée depuis ne part pas non plus. Tant que le réglage est vide, la page des paramètres montre les domaines des adresses enregistrées et leur nombre, et la page « Confidentialité » dit aux familles que l'adresse du professeur peut être une messagerie personnelle. Le journal de sécurité garde le domaine de chaque nouvelle adresse choisie par un professeur |
| Administrateur de l'application | Tous les agendas, les comptes, l'export complet, les journaux. Au rattachement d'un compte à l'annuaire : le nom affiché de l'entrée trouvée (non conservé) ; ensuite, seuls les 8 premiers caractères de l'identifiant d'entrée | Idem |
| DSI (administrateurs système) | Accès technique aux serveurs, bases et sauvegardes ; la commande de diagnostic de l'annuaire affiche, dans le terminal, le nom de l'entrée cherchée | Tenue à la confidentialité ; accès journalisés [à confirmer] |
| Annuaire de la collectivité (contrôleur Active Directory géré par la DSI), si la connexion par l'annuaire est activée | À chaque connexion d'un agent de l'annuaire : l'**identifiant de son entrée** (recherche par le compte de service) puis le **mot de passe saisi** (vérification). Au rattachement : l'adresse e-mail cherchée. Les journaux du contrôleur enregistrent les échecs, avec l'adresse de la VM (jamais celle de l'agent) | Service du responsable de traitement : **pas de transmission à un tiers**. Rien n'est transmis pour un compte inconnu, désactivé, bloqué ou pas encore activé ; au plus quelques mots de passe refusés par compte avant suspension ; canal chiffré et vérifié. Flux à inscrire au dossier d'homologation [à confirmer par le DPO] |
| Microsoft (Entra ID), si la connexion par le compte Microsoft est activée | L'application n'envoie à Microsoft que les paramètres techniques de la demande de connexion (identifiant de l'application, adresse de retour, valeurs aléatoires à usage unique) et le code reçu au retour. C'est le **navigateur de l'agent** qui s'authentifie chez Microsoft, qui reçoit son adresse IP, son navigateur et ses identifiants, comme pour sa messagerie professionnelle | Traitement de la collectivité dans le cadre de son contrat Microsoft 365 existant (Microsoft sous-traitant) [à confirmer par le DPO] ; aucune donnée d'élève ni de famille n'est transmise |
| DSI (administrateurs de l'annuaire), sur demande | Horodatage (UTC) et **adresse IP du client** des tentatives de connexion par l'annuaire, pour rapprocher ses propres journaux (événements Windows 4625 et 4740), qui ne voient que l'adresse de la VM | Demande motivée (incident, verrouillage), limitée au nécessaire, par un canal sûr |
| Relais d'envoi d'e-mails de la DSI | Adresse du destinataire et contenu du message, le temps de l'acheminement | Service de la collectivité [à confirmer] |
| Développeur / mainteneur | Aucun accès aux données en fonctionnement normal ; accès éventuel à la production encadré par une clause de sous-traitance (article 28) | [à préciser] |

Aucune donnée n'est vendue ni partagée à des fins commerciales. Hors les cas ci-dessus (relais de messagerie, boîtes
des professeurs), aucune donnée n'est transmise à des tiers (l'annuaire de la collectivité n'est pas un tiers).
L'identifiant d'entrée et les compteurs d'annuaire ne figurent jamais dans l'export complet ; seul le mode de
connexion y figure. Les **rapports** et statistiques ne contiennent ni nom d'élève ni coordonnée. Les journaux de
PostgreSQL peuvent contenir, en cas d'erreur SQL, des valeurs de requête :
régler `log_min_error_statement = panic` ou en restreindre l'accès [à décider avec la DSI].

## 7. Transferts hors de l'Union européenne

Aucun. Hébergement sur les serveurs de la DSI [localisation à confirmer]. Aucun service tiers, aucune bibliothèque
de suivi, aucune police de caractères ou script chargé depuis l'extérieur. La connexion par l'annuaire ne s'adresse
qu'à un contrôleur de l'annuaire de la collectivité (Active Directory installé chez elle) [localisation à confirmer] ;
la connexion par le compte Microsoft (Entra ID, facultative) fait intervenir Microsoft, déjà fournisseur de la
collectivité pour Microsoft 365 : les données d'authentification de l'agent (pas celles des élèves ni des familles)
sont traitées par Microsoft selon le contrat de la collectivité (périmètre « EU Data Boundary » à vérifier)
[à apprécier par le DPO]. Le lien avec Outlook, retiré, ne transmet plus rien.

## 8. Durées de conservation

| Donnée | Durée | Mécanisme |
|---|---|---|
| Identité de l'élève, coordonnées, instrument, classe, réponse à la question d'un créneau prioritaire, historique nominatif, liens personnels, e-mails liés | **12 mois après le rendez-vous** [durée retenue par le DPO ; réglable de 1 à 120 mois dans l'application] | Anonymisation automatique chaque nuit. **Les statistiques anonymes** (date, professeur, statut ; instrument (et classe d'un ancien rendez-vous) **seulement s'il figure dans la liste**, même écrit autrement (« flute » pour « Flûte ») : un texte saisi librement est remplacé par « Non précisé ». Un instrument supprimé de la liste ou renommé alors que des rendez-vous l'utilisent reste connu de la liste, caché) sont conservées. **Effacement individuel à la demande** : page « Données personnelles (RGPD) » de l'administration, ou `manage.py erase_personal_data --reference REF` / `--email ADRESSE` (voir guide administrateur, §7.1). |
| **Réservation en ligne jamais confirmée par e-mail** puis annulée (délai dépassé, ou annulée par un agent avant confirmation ; de même pour une **demande prioritaire** jamais confirmée ou qui n'a pas abouti) : identité de l'élève, adresse e-mail **non vérifiée** (robot, faute de frappe ou adresse d'un tiers), téléphone, instrument, classe, réponse à la question d'un créneau prioritaire | **30 jours après l'annulation** [proposé, à valider par le DPO] : le temps de repérer un abus et, au besoin, de bloquer les adresses en cause (EF-24) | Anonymisation automatique chaque nuit (même traitement que ci-dessus). Exception : après un retour à une version sans confirmation par e-mail puis une nouvelle mise à jour, une réservation jamais confirmée qu'un agent avait annulée (motif libre) n'est plus reconnaissable et suit la durée générale (12 mois), sauf effacement à la main (`erase_personal_data --reference`, `docs/exploitation/mise-a-jour.md`, §14) ; les réservations expirées gardent les 30 jours |
| Rendez-vous annulés ou passés, sans données personnelles | Durée des statistiques [à fixer] | Conservés sous forme anonyme |
| Créneaux personnels de l'agenda (titre, note, heures, auteur) | **Même durée que les rendez-vous** : supprimés quand ils sont terminés depuis la durée de conservation des données (12 mois par défaut, réglage « Conservation des données ») ; avant, suppression par un agent qui gère l'agenda. Rien n'en est gardé pour les statistiques | Purge automatique chaque nuit (`purge_data`) |
| Journal de sécurité (adresses IP incluses) | **12 mois** [durée retenue par le DPO ; réglable de 1 à 60 mois] | Purge automatique chaque nuit |
| Annulations en masse (critères, numéros des rendez-vous) | Comme le journal de sécurité (**12 mois** par défaut) | Purge automatique chaque nuit |
| Journal des consultations | **12 mois** [durée retenue par le DPO ; réglable de 1 à 60 mois] | Purge automatique chaque nuit |
| Demandes des familles envoyées depuis le lien personnel | Précisions effacées dès le traitement ; la demande elle-même (type et dates) disparaît avec les données de la famille : effacement à sa demande ou anonymisation automatique à l'échéance | Automatique |
| Reçus des demandes traitées (effacement, accès) | **Non purgés automatiquement** (preuve que la demande a été traitée ; données pseudonymes : numéro de dossier et références) [durée à fixer par le DPO] | Manuel |
| E-mail « vos rendez-vous sont annulés et vos données effacées » (option de l'effacement) | Jusqu'à son envoi, puis au plus une nuit (supprimé par la purge dès qu'il n'est plus en attente) | Purge automatique chaque nuit |
| Liste de blocage : adresses e-mail bloquées | **12 mois après leur ajout** [réglable de 1 à 120 mois dans l'application, Paramètres → « Conservation des adresses bloquées » ; durée retenue par le DPO], ou avant, retrait par un administrateur ; la date du retrait automatique est affichée dans la liste | Purge automatique chaque nuit |
| Liste de blocage : domaines bloqués (messageries jetables) | Jusqu'au retrait par un administrateur (donnée non personnelle) | Manuel |
| E-mails de la file d'attente (destinataire, objet ; le **contenu** est effacé dès l'envoi ou l'annulation, et pour un récapitulatif de professeur dès l'effacement d'un de ses élèves) | **90 jours** après leur création, une fois envoyés, annulés ou en échec | Purge automatique chaque nuit |
| Sessions (identifiants de session) | Expirent après 8 h, ou après l'inactivité réglée (30 minutes par défaut) pour l'espace agents ; supprimées chaque nuit ; **non sauvegardées** | `clearsessions` dans la purge nocturne |
| Sessions ouvertes des agents (appareil approximatif, adresse masquée) | Le temps de la session : ligne effacée à la déconnexion et à la fermeture de la session (limite, « Mes sessions ») ; celle d'une session terminée autrement (inactivité, durée de 8 h, mot de passe changé, fermeture par un administrateur) à la connexion suivante de l'agent, ou au plus tard par la purge de nuit qui suit l'expiration de la session en base (environ 8 h après sa dernière activité) ; **jamais sauvegardées** (`backup.sh`, comme les sessions) | Automatique |
| Empreintes des codes de secours | Jusqu'à la génération de nouveaux codes par l'agent ou la réinitialisation de sa double authentification (les codes utilisés gardent leur date d'utilisation jusque-là) ; supprimées avec le compte | Automatique |
| Cookie « appareil reconnu » (navigateur de l'agent) | 90 jours, renouvelé à chaque connexion ; sans effet dès que le mot de passe, la double authentification ou l'adresse du compte change | Navigateur |
| Saisie du formulaire des familles gardée dans l'onglet du navigateur (`sessionStorage`) | Plus reprise après 10 minutes sans frappe ; effacée dès que la réservation est enregistrée, et à la fermeture de l'onglet ; jamais envoyée au serveur | Navigateur |
| Saisie d'un agent gardée quand sa session expire (`sessionStorage`, « Me reconnecter » ; jamais les mots de passe ni les codes) | Une heure au plus ; effacée une fois remise dans le formulaire, et à la fermeture de l'onglet | Navigateur |
| Compteurs de limitation de débit (adresses IP, identifiant aléatoire d'un appareil reconnu), défis anti-robot | 3 jours au plus (supprimés par la première purge de nuit qui suit leurs 2 jours) ; défis expirés supprimés | Purge automatique chaque nuit |
| Journaux nginx (adresses IP ; jetons masqués dans le journal d'accès, et absents du journal d'erreurs sauf cas résiduel : [mesures.md](mesures.md), §5, n° 6) | **Environ 15 jours** : réglage de Debian 13 (un fichier par jour, 14 fichiers gardés) [à valider ; plus long si une enquête sur plusieurs semaines doit rester possible, au plus 12 mois] | `logrotate` (`/etc/logrotate.d/nginx`, fichier de Debian) |
| Journal systemd (événements de l'application, dont l'adresse IP des événements de sécurité ; pour une action de famille, sans aucun numéro de rendez-vous) | **6 mois au plus**, posé par l'installation et les mises à jour (`/etc/systemd/journald.conf.d/10-resco.conf`, réglable : `RESCO_JOURNALD_MAX_RETENTION`), sauf si la DSI fixe déjà une durée ; et au plus 10 % du disque [à valider] ; ni la purge de l'application ni l'effacement à la demande ne l'atteignent | `journald.conf` |
| Sauvegardes de la base | **35 jours** (quotidiennes) en local ; 48 heures pour les horaires ; **35 jours au plus** pour les sauvegardes « manuelle » et « avant mise à jour » (borne d'âge de `backup.sh`, réglable : `RESCO_BACKUP_MAX_AGE_DAYS`, `RESCO_BACKUP_MAX_AGE_OTHER_DAYS` ; la page « Confidentialité » reprend la valeur réglée) ; les sessions ne sont pas sauvegardées ; copie hors du serveur faite avec l'outil de l'installation : 4 à 5 semaines au plus (consigne du guide d'installation) ; autre copie externe [durée à fixer par la DSI] | Rotation par `backup.sh` ; copie externe : outil de l'installation ou de la DSI |
| Comptes d'agents | Tant que l'agent exerce ; compte **désactivé** au départ. **Décision du 05/11/2026 (porteur du projet) : un compte désactivé est gardé sans limite de durée** (il peut être réactivé si l'agent revient). L'administrateur peut le **supprimer définitivement** à tout moment (« Supprimer définitivement ce compte », depuis la version 0.4.1, seulement pour un compte désactivé) : le compte, son mot de passe, sa double authentification et ses codes de secours, ses sessions, ses rapports enregistrés, ses droits et son périmètre sont effacés ; les rendez-vous, le professeur associé, l'historique et les journaux sont gardés, avec le **nom** de l'agent (et son adresse dans le journal de sécurité et le journal des consultations), recopié au moment de la suppression pour savoir qui a fait quoi, jusqu'à la purge normale de ces journaux ; l'historique des rendez-vous et les reçus des demandes traitées, qui ne sont pas purgés, gardent le nom seul. Les sauvegardes gardent le compte jusqu'à leur expiration | Action de l'administrateur |
| Identifiant d'entrée d'annuaire d'un compte | Tant que le compte est relié à l'annuaire ; **effacé** quand il repasse en compte local ou quand le compte est supprimé ; un compte désactivé le garde (repasser en local un compte désactivé, ou le supprimer, efface l'identifiant) | Action de l'administrateur (« Repasser en local ») ; sauvegardes : comme la base |
| Compteur et suspension de l'accès par l'annuaire | Durée du compte ; compteur remis à zéro à chaque connexion réussie, à chaque changement de mode de connexion et à chaque rattachement à une autre entrée (un nouveau rattachement à la même entrée, comme un déblocage, ne rend qu'un essai) ; suspension levée à son échéance ou par l'administrateur | Automatique |
| Nom affiché de l'entrée d'annuaire | **Non conservé** : le temps d'afficher le message de confirmation à l'administrateur (§4) | — |
| Mot de passe d'annuaire | **Jamais conservé** : le temps de la requête, en mémoire | — |
| Anciennes adresses d'abonnement d'agenda (lien avec Outlook, retiré) | Gardées sans usage jusqu'à la suppression du professeur (en cascade) ou jusqu'à la version qui supprimera la table [suppression plus tôt à décider avec le DPO] | Suppression en cascade ; migration d'une version suivante |
| Copies faites dans Outlook par une version précédente (calendrier abonné, invitations acceptées) | Hors de Rendevo, dans la messagerie du professeur : **hors de la purge et de l'effacement de Rendevo**. Le calendrier abonné ne se met plus à jour ; les guides invitent le professeur à le supprimer d'Outlook [à apprécier par le DPO] | Gérées dans la messagerie |

| Toutes les données, à l'arrêt du service ou pour repartir de zéro | Effacées par la **désinstallation complète** (`deploy/desinstaller.sh`, depuis la version 0.7.0-rc5) : base, sauvegardes du serveur, configuration et clés, journaux nginx de l'application. Restent : les copies faites hors du serveur (les détruire ou les garder relève de la décision du délégué à la protection des données) ; le journal système, jusqu'à sa durée maximale (6 mois au plus) ; les réglages sans secret gardés pour la réinstallation (`/root/rendevo-reglages-gardes.conf`, lisible par root seulement), qui contiennent l'adresse e-mail et le nom du premier administrateur, jusqu'à la fin de la réinstallation (supprimés par l'assistant) ou jusqu'à leur suppression à la main (`--ne-rien-garder`) | Action de l'administrateur système |

Remarque : une donnée supprimée de l'application subsiste dans les sauvegardes jusqu'à leur expiration (§9) ; après
une restauration, les suppressions faites depuis la sauvegarde doivent être rejouées.

## 9. Mesures de sécurité

Détail : [mesures.md](mesures.md). Résumé :

- **Accès** : comptes nominatifs, mots de passe Argon2 (12 caractères minimum), **double authentification
  obligatoire**, verrouillage progressif, droits par rôle et par périmètre, coordonnées en habilitation distincte,
  contrôle systématique côté serveur ;
- **Lien personnel des familles** : jeton de 256 bits (la table des liens ne garde que sel et empreinte ; le texte des e-mails qui contenait le lien est effacé après envoi), révocable, un lien par rendez-vous,
  confirmation avant toute modification ;
- **Protection du service** : HTTPS (TLS 1.2/1.3, HSTS), protection CSRF, CSP stricte, limitation de débit, anti-robot
  invisible sans service tiers ; **confirmation par e-mail des réservations en ligne** (facultative, désactivée par
  défaut) : une fausse adresse ne bloque un créneau que le temps du délai de confirmation, l'e-mail de demande ne
  reprend aucun texte saisi (le service ne peut pas servir à envoyer un texte choisi par un tiers), renvoi limité ;
- **Traçabilité** : historique des rendez-vous, journal de sécurité, journaux d'accès sans jeton, **journal des
  consultations** (quel agent a affiché les coordonnées de quel rendez-vous, sans la donnée elle-même) ;
- **Agenda des agents** (version 0.5.0) : créneaux personnels vus seulement des agents qui ont accès à l'agenda du
  professeur, jamais des familles, modifiables seulement par ceux qui le gèrent ; leur titre et leur note, comme la
  réponse d'une famille à la question d'un créneau prioritaire, ne sont jamais écrits dans les journaux ;
- **Exercice des droits** : effacement et extrait depuis l'administration, réservés aux administrateurs ayant toutes
  les coordonnées, avec double authentification récente, aperçu sans effet et reçu sans nom ni coordonnée ;
- **Serveur** : utilisateur dédié sans shell, services en bac à sable, code en lecture seule, base non exposée au
  réseau, dépendances limitées et épinglées avec empreintes, audit hebdomadaire des failles ;
- **Comptes des agents** : secret de double authentification chiffré avec une clé gardée hors de la base et des
  sauvegardes (les sauvegardes faites avant la migration `0004`, si une version 0.3.0 a été en service avec des agents
  inscrits, contiennent les secrets en clair : `docs/securite/mesures.md`, limite n° 2) ; codes de secours à usage unique (empreintes seules), e-mail d'information à chaque utilisation ;
  déconnexion après inactivité ; limite de sessions simultanées et page « Mes sessions » ; « appareil reconnu »
  contre le verrouillage provoqué par un tiers ;
- **Sauvegardes** : horaires, vérifiées, accès restreint (0600), copie externe par la DSI, restauration testée chaque
  trimestre ;
- **Connexion par l'annuaire** (facultative, désactivée par défaut) : une seule page de connexion pour tous les agents ;
  aucun mot de passe transmis à l'annuaire pour un compte inconnu, désactivé, bloqué ou pas encore activé ; mot de passe d'annuaire jamais conservé ; échanges chiffrés et
  certificat vérifié par l'autorité de la DSI (sauf liaison en clair décidée par la DSI, `RESCO_LDAP_TLS=non`) ; compte de service en lecture seule ; entrée retrouvée par un
  identifiant immuable (une adresse réattribuée ne donne accès à aucun compte) ; nom affiché non conservé ;
  budget d'échecs qui évite de faire verrouiller les comptes dans l'annuaire ; administrateurs toujours en compte
  local ; identifiant d'entrée exclu de l'export complet et des journaux (8 caractères au plus). Mise en service
  après décision du RSSI et recette avec la DSI ([mesures.md §3.1, §3.8, §6](mesures.md)) ;
- **Connexion par le compte Microsoft** (facultative, désactivée par défaut) : l'application ne voit jamais le mot de
  passe ; jeton d'identité dont la signature, l'émetteur, l'audience, le locataire et les dates sont vérifiés ; compte
  retrouvé par un identifiant immuable (jamais par l'adresse) ; code de double authentification de l'application
  toujours demandé par défaut ; activation par un lien reçu par e-mail ; aucun jeton conservé ; administrateurs
  toujours en compte local ([connexion-oidc.md](../exploitation/connexion-oidc.md)) ;
- **Limites reconnues** ([mesures.md §5](mesures.md)) : **pas de chiffrement des données au repos par
  l'application** (à assurer par le chiffrement du disque et des sauvegardes de la DSI), clé du secret de double
  authentification sur le même serveur que la base (une prise du serveur lui-même livre les secrets), pas de pare-feu applicatif, pas de test d'intrusion ; si la connexion
  par l'annuaire est activée, l'application voit passer les mots de passe de domaine saisis par les agents.

## 10. Droits des personnes et modalités d'exercice

| Droit | Comment l'exercer | Traitement |
|---|---|---|
| Information (art. 13) | Mentions affichées depuis le formulaire, avant le bouton de confirmation, et page « Protection de vos données personnelles » (texte standard, ou texte de l'administrateur, toujours suivi de « Pour exercer vos droits » : lien personnel, coordonnées du conservatoire et du délégué) ; contact du délégué repris s'il est saisi dans les Paramètres ; durées des sauvegardes et du journal du serveur lues dans les réglages de l'installation | À faire valider par le DPO |
| Accès (art. 15) | Depuis le **lien personnel** (« Demander mes données ou leur effacement », choix « Recevoir une copie de mes données ») ou demande au conservatoire [adresse] ; consultation du rendez-vous par le lien personnel | Réponse sous 1 mois ; **extrait des données de la personne** par un administrateur (page « Données personnelles (RGPD) », page lisible ou fichier JSON) ; reçu gardé. L'extrait contient les rendez-vous et leur historique, les e-mails, les liens personnels, la liste de blocage, le **journal des consultations** (date et type d'accès) et les **actions de la famille inscrites au journal de sécurité, avec l'adresse IP** (réservation, confirmation, déplacement, annulation par le lien). Il ne donne pas le nom des agents intervenus ou qui ont consulté (seulement leur catégorie ou le type d'accès) [à apprécier par le DPO] ; il ne reprend pas le journal du système ni les journaux nginx (hors de l'application, durées bornées ci-dessus), ni les créneaux personnels de l'agenda : l'aperçu signale ceux qui contiennent le prénom ou le nom de l'élève, l'administrateur joint à sa réponse le titre et la note de ceux qui concernent la personne |
| Rectification (art. 16) | Depuis le **lien personnel** (choix « Faire corriger une information », précision obligatoire) ou demande au conservatoire ; correction du rendez-vous par un agent habilité | Immédiate |
| Effacement (art. 17) | Depuis le **lien personnel** (choix « Faire effacer mes données ») ou demande au conservatoire / DPO | Par un administrateur ayant toutes les coordonnées, depuis la page « Données personnelles (RGPD) » (ou par l'exploitant, commande `erase_personal_data`) ; effacement automatique à l'échéance. Les **créneaux personnels de l'agenda** ne sont pas modifiés par l'effacement : l'aperçu liste ceux de l'agenda des professeurs concernés dont le titre ou la note contient le prénom ou le nom de l'élève, que l'administrateur corrige ou supprime **avant** d'effacer s'ils citent la personne (simple indice : un surnom ou une autre orthographe lui échappe ; la commande le rappelle). Les **reçus** de l'application tiennent lieu de **registre des demandes** traitées ; les effacements sont à **rejouer après toute restauration** (liste des reçus). La liste de blocage garde l'adresse sauf décision contraire (case à cocher lors d'un effacement par adresse), au plus la durée réglée (12 mois par défaut) [intérêt légitime à apprécier par le DPO]. Une adresse corrigée par un agent est enregistrée sous la même forme que celle saisie à la réservation : la recherche par adresse la retrouve |
| Limitation (art. 18) et opposition (art. 21) | Demande au conservatoire / DPO | Traitement manuel [à préciser] |
| Portabilité (art. 20) | Sans objet en principe (mission d'intérêt public) ; export en CSV/JSON possible | |
| Réclamation | CNIL (<https://www.cnil.fr>) | |

Délai de réponse : un mois, prolongeable selon la loi. Contact : [conservatoire] / [DPO]. Une demande envoyée depuis
le lien personnel prévient par e-mail les administrateurs qui ont le droit « Toutes les coordonnées » (type de
demande et date limite, sans nom ni coordonnée) et apparaît dans « Demandes des familles » et dans la page « À
traiter » avec sa date limite, jusqu'à ce qu'elle soit traitée ;
la famille voit son état sur son lien personnel. La réponse elle-même part de la messagerie du conservatoire.

## 11. Violation de données

Procédure : [incident.md, §6](../exploitation/incident.md) — information immédiate du RSSI et du DPO, notification à la
CNIL **dans les 72 heures** si un risque existe, information des personnes si le risque est élevé, inscription au
registre interne des violations. Contacts d'urgence à renseigner dans ce document.

## 12. Analyse d'impact (AIPD) : à apprécier par le DPO

Éléments pour décider : données de **mineurs** (personnes vulnérables) ; service **exposé sur Internet** ; échelle
limitée (environ 2 000 réservations par an, une vingtaine d'agents) ; pas de profilage, pas de surveillance
systématique, pas de croisement de fichiers, pas de donnée sensible (sauf, peut-être, le motif d'annulation « Maladie » : §4), pas de décision automatisée ; mesures de
sécurité décrites ci-dessus. Si la connexion par l'annuaire est activée : nouveau flux entre une application
exposée à Internet et l'annuaire interne de la collectivité, qui voit passer les mots de passe de domaine des agents
concernés (valables aussi pour leur poste, leur messagerie, leur VPN), après un code de double authentification.
Si la connexion par le compte Microsoft est activée : l'application ne voit pas les mots de passe ; elle reçoit
l'identité de l'agent de Microsoft (§4) ; dépendance au service en nuage de Microsoft pour la connexion des agents
concernés (au moins un administrateur reste en compte local).
**Avis du DPO** : [AIPD nécessaire / non nécessaire — motivation].

## 13. Sous-traitance et conventions

| Partie | Rôle | Document |
|---|---|---|
| DSI [Ville / Communauté] | Hébergement, sauvegardes, messagerie ; annuaire de la collectivité et compte de service en lecture seule (si la connexion par l'annuaire est activée) | [convention de service / charte, à joindre] |
| Porteur du projet | Éditeur du logiciel, mainteneur ; éventuel accès à la production | Convention d'utilisation du code (ENF-02) ; clause de l'article 28 si accès aux données |
| Fournisseur de messagerie (relais SMTP) | Acheminement des e-mails | [à préciser] |
| Microsoft (Entra ID), si la connexion par le compte Microsoft est activée | Authentification des agents concernés | Contrat Microsoft 365 de la collectivité [à vérifier par le DPO] |

## 14. Historique de la fiche

| Date | Modification | Par |
|---|---|---|
| [date] | Création du brouillon à partir de la version 0.3.0 | |
| 16/10/2026 | Connexion facultative des agents par l'annuaire de la collectivité (version suivante) : finalité 5, personnes, catégories de données (mode de connexion, identifiant d'entrée, compteurs ; nom affiché lu au rattachement et non conservé ; mot de passe jamais conservé), origine, destinataires (annuaire de la collectivité, DSI sur demande), transferts, durées, mesures, AIPD, sous-traitance. **À valider par le DPO avant le premier agent relié à l'annuaire** (porte G2) | |
| 16/10/2026 | Sécurité des comptes des agents : secret de double authentification chiffré, empreintes des codes de secours (catégories de données, durées), cookie « appareil reconnu » (strictement nécessaire), déconnexion après inactivité ; mesures et limites mises à jour. Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 17/10/2026 | Confirmation par e-mail des réservations en ligne (facultative, désactivée par défaut) : statut « en attente de confirmation », échéance et date de confirmation (catégories de données) ; e-mail de demande de confirmation envoyé à une adresse **non vérifiée**, qui ne reprend **aucun texte saisi** (ni nom, ni instrument, ni classe) ; réservations jamais confirmées anonymisées 30 jours après leur annulation (durées) ; tant qu'elles existent, les agents
les voient (nom saisi, et adresse pour les agents habilités aux coordonnées) avec le statut « En attente de confirmation »,
pour repérer les abus. Aucune nouvelle catégorie de personnes ni nouveau destinataire. **Durée de 30 jours à valider par le DPO** | |
| 16/10/2026 | Connexion facultative des agents par le compte Microsoft de la collectivité (OIDC, Entra ID) : finalité 5, catégories de données (identifiant `oid@tid`, données reçues de Microsoft et non conservées, export des ID d'objet à détruire), origine, destinataires (Microsoft), transferts, mesures, AIPD, sous-traitance. **À valider par le DPO avant le premier agent relié** | |
| 17/10/2026 | Exercice des droits dans l'interface et journal des consultations : catégories de données (journal des consultations, reçus des demandes), durées (journal des consultations 12 mois à valider, reçus non purgés, e-mail d'effacement), mesures, droits d'accès et d'effacement. **Durées à valider par le DPO** | |
| 17/10/2026 | Durcissement technique (chantier F) : sessions ouvertes des agents (catégorie de données : appareil approximatif, adresse masquée ; durée : celle de la session), journal d'erreurs nginx sans jeton, CSP sans attribut style, scan de sécurité automatique. Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 04/11/2026 | Mise à jour après l'audit de la version 0.3.4 : version décrite 0.4.0 ; contact du délégué (réglage de l'application) ; journaux nginx gardés environ 15 jours (et non 14 semaines) ; journal du système borné à 6 mois par l'installation, sans numéro de rendez-vous pour les actions des familles ; adresses de la liste de blocage retirées après 12 mois (réglable) ; consultation des adresses de la liste de blocage tracée au journal des consultations ; extrait complété (journal des consultations, actions de la famille avec adresse IP) ; cookie CSRF et cookie `resco_merci` effacés à la fermeture du navigateur ; copie des sauvegardes hors du serveur (4 à 5 semaines) ; comptes d'agents désactivés gardés sans limite : **durée à fixer par le DPO**. Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 05/11/2026 | Version 0.4.1, décisions du porteur du projet : (1) les adresses de notification des professeurs ne sont pas réservées à la messagerie de la collectivité ; le réglage des domaines autorisés reste facultatif et vide par défaut (§6) ; (2) comptes d'agents désactivés gardés sans limite de durée, avec la **suppression définitive** possible par l'administrateur ; le nom de l'agent (et son adresse dans les journaux qui l'affichaient) reste dans les journaux jusqu'à leur purge normale (durées). Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 06/11/2026 | Créneaux prioritaires (version suivante) : catégorie de données « créneau prioritaire » (motif choisi par l'agent, réponse « Oui » / « Non » de la famille, rendez-vous qui a pris la place) ; le professeur reçoit la réponse dans ses e-mails (destinataires) ; la réponse suit les durées du rendez-vous (12 mois, ou 30 jours pour une réservation ou une demande prioritaire jamais confirmée), est effacée par l'anonymisation et l'effacement à la demande, et figure dans l'extrait remis à la famille ; nouveaux e-mails à la famille (« place prise par un élève prioritaire », « nouvelle date limite »). Le motif d'une ouverture ne doit jamais désigner une donnée sensible. Aucune nouvelle catégorie de personnes ni nouveau destinataire. **À valider par le DPO** | |
| 08/11/2026 | Créneaux prioritaires, après relecture : la réponse « Oui » / « Non » n'est plus écrite dans le journal de sécurité ni dans le journal du système (elle y serait restée 12 mois après l'effacement du rendez-vous) ; seuls le rendez-vous remplacé et la demande prioritaire y figurent. Nouvel envoi de l'e-mail « date limite de remplacement » quand un agent enregistre la réponse « Non » sur un rendez-vous encore remplaçable (la famille ne perd jamais sa place sans en avoir été prévenue). Aucune nouvelle catégorie de données, de personnes ni de destinataire. **À valider par le DPO** avec la ligne du 06/11/2026 | |
| 08/11/2026 | Créneaux prioritaires, après la deuxième relecture : l'e-mail « date limite de remplacement » part aussi quand une ouverture prioritaire est **ajoutée** (ou supprimée au profit d'une autre) sur des rendez-vous « Non » déjà pris dont la date limite est repoussée ou réapparaît ; s'il remplace l'e-mail « réponse passée à « Non » » pas encore parti, il le dit aussi. L'extrait remis à la famille écrit la réponse « Oui » / « Non » en clair (le fichier JSON garde la valeur enregistrée) ; l'aperçu et le reçu de l'effacement citent la réponse parmi les données effacées. Une demande prioritaire annulée garde dans son historique la mention « demande prioritaire » (sans donnée de la famille, effacée par l'anonymisation avec le reste de l'historique). Aucune nouvelle catégorie de données, de personnes ni de destinataire | |
| 08/11/2026 | Créneaux personnels de l'agenda (version suivante) : nouvelle catégorie de données (titre et note libres d'un agent, heures, blocage des réservations, auteur), personnes qui peuvent y être citées, durée de conservation (celle des rendez-vous, suppression automatique la nuit), export complet (fichier « creneaux-personnels »), journal de sécurité sans le titre ni la note. Destinataires : les agents qui voient l'agenda, jamais les familles. **Durée à valider par le DPO** | |
| 08/11/2026 | Créneaux personnels, exercice des droits : l'aperçu de l'effacement et de l'extrait signale les créneaux personnels dont le titre ou la note contient le prénom ou le nom de l'élève, à corriger ou supprimer avant l'effacement, à joindre à la réponse d'une demande d'accès ; la commande d'effacement le rappelle | |
| 08/11/2026 | Version 0.5.0 : version décrite ; **instrument** choisi dans la liste gérée par l'administrateur (saisie libre seulement si la liste est vide) ; **classe plus demandée** (minimisation : les valeurs déjà saisies restent dans l'historique, l'export complet et l'extrait des anciens rendez-vous, jusqu'à leur anonymisation, qui ne garde pour les statistiques qu'un instrument ou une classe connus de l'application) ; **affichage de l'agenda** choisi par chaque agent pour lui-même (couleurs, informations écrites dans les cases, heures et jours : préférences d'affichage, sans donnée des familles), rangé avec son compte et supprimé avec lui. Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 10/11/2026 | Lien avec Outlook (version 0.6.0, facultatif, désactivé par défaut) : catégorie de données (abonnement d'agenda, contenu envoyé vers Outlook : horaire, instrument, catégorie, nom de l'élève seulement si l'administrateur le choisit, jamais de coordonnée de la famille), destinataire (agenda Outlook du professeur), transferts, durées (copies dans Outlook hors de la purge) | |
| 10/11/2026 | Version 0.6.0 : version décrite ; **catégories et rappels de l'agenda** (catégorie de données : noms de catégories saisis par les agents, couleurs, rappels propres à chaque agent, sans donnée des familles) ; **export complet** : catégories, catégorie, couleur et série de chaque élément, liste des abonnements d'agenda (professeur, active ou non, créneaux personnels compris ou non, date de création), **jamais** le sel ni l'empreinte de l'adresse ; lien avec Outlook : un professeur qui déplace ou annule lui-même un rendez-vous reçoit un e-mail court qui ne porte que la mise à jour pour Outlook (même contenu que l'invitation, effacé après envoi) ; déplacement « sans prévenir la famille » : un e-mail à la famille encore en file part au nouvel horaire au lieu de l'ancien (exactitude des données). Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 10/11/2026 | Version 0.6.1 : version décrite ; un agent qui gère l'agenda peut changer la durée d'un rendez-vous (historique du rendez-vous et journal de sécurité, comme un déplacement ; la famille reçoit l'e-mail habituel de changement d'horaire si l'agent le laisse coché). Aucune nouvelle catégorie de données, de personnes ni de destinataire | |
| 01/12/2026 | Version 0.7.0-rc2 : version décrite ; **lien avec Outlook retiré** (décision du porteur du projet : pas un besoin exprimé) : plus aucun contenu envoyé vers Outlook (abonnement d'agenda, invitations jointes aux e-mails des professeurs, nom de l'élève) ; destinataire « agenda Outlook du professeur » retiré (§6), transfert retiré (§7) ; les anciennes adresses d'abonnement restent en base sans usage jusqu'à une version suivante (§4, §8) ; l'export complet garde un fichier « abonnements-outlook » toujours vide. Aucune nouvelle catégorie de données ni de personnes | |
| 02/12/2026 | Version 0.7.0-rc3 : **motif d'annulation obligatoire** (catégories de données) : l'agent l'écrit ; la famille le choisit dans une liste fermée (« Maladie » sans aucun détail, « Empêchement », « Erreur de date ou d'horaire », « Rendez-vous plus nécessaire ») ou l'écrit en quelques mots avec « Autre » ; le professeur le lit dans l'e-mail d'annulation (destinataire déjà prévu). Mêmes durées et même effacement que le reste du rendez-vous. **À valider par le DPO** : « Maladie » peut être regardé comme une donnée de santé (§4, §12). Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| 10/12/2026 | Réponse du DPO : responsable du traitement **Montluçon Communauté** ; base légale **intérêt légitime** (article 6.1.f) ; contact du délégué **dpo@montlucon-communaute.fr**, rempli au départ dans l'application et mis en avant en haut de la page « Confidentialité » ; durées de conservation retenues (données d'un rendez-vous, journal de sécurité, journal des consultations, adresses bloquées : 12 mois) ; texte de la page « Confidentialité » repris (§1, §2, §8) | |
| 11/12/2026 | Version 0.7.0-rc6 : version décrite ; **textes du site modifiables** par les administrateurs qui en ont le droit (pages et e-mails des familles, motifs d'annulation, message d'information) : aucune nouvelle donnée des familles ; chaque texte modifié garde le nom de l'agent qui l'a changé et la date, et la modification est notée au journal de sécurité (avant et après), comme les autres réglages | |
| 11/12/2026 | Version 0.7.0-rc7 : version décrite ; l'agenda garde sa grille même vide et les champs côte à côte sont alignés. Aucune donnée nouvelle, aucun changement de traitement. | |
| 11/12/2026 | Version 0.7.0-rc8 : version décrite ; le mot de passe du compte de service de l'annuaire peut contenir `$` et `#`. Aucune donnée nouvelle, aucun changement de traitement. | |
| 11/12/2026 | Version 0.7.0-rc9 : version décrite ; liaison à l'annuaire **sans chiffrement** possible (`RESCO_LDAP_TLS=non`), sur décision de la DSI : le mot de passe de domaine des agents circule alors en clair entre le serveur et le contrôleur (`docs/securite/mesures.md`, limite n° 32). Aucune donnée nouvelle. | |
| 11/12/2026 | Version 0.7.0-rc10 : version décrite ; une seule page de connexion : le mot de passe de session d'un agent de l'annuaire est vérifié avant le code, dans la limite du budget d'échecs du compte, jamais pour un compte inconnu, désactivé, bloqué ou pas encore activé (`docs/securite/mesures.md`, limite n° 38). Aucune donnée nouvelle. | |
| 09/12/2026 | Version 0.7.0-rc5 : version décrite ; désinstallation complète : effacement de toutes les données de l'application sur le serveur, à l'arrêt du service ou pour repartir de zéro ; restent les copies faites hors du serveur, le journal système jusqu'à sa durée maximale et, jusqu'à la réinstallation, des réglages sans secret dont l'adresse et le nom du premier administrateur (§8). Aucune nouvelle catégorie de données, de personnes ni de destinataire | |
| 09/12/2026 | Version 0.7.0-rc4 : version décrite ; exercice des droits depuis le lien personnel : nouvelle catégorie de données (demandes des familles : type, dates, précisions effacées au traitement), durée (jusqu'à l'effacement des données de la famille), modalités d'exercice (accès, rectification, effacement) ; e-mail sans nom ni coordonnée aux administrateurs qui ont le droit « Toutes les coordonnées » ; contact du délégué toujours affiché sur la page « Confidentialité ». Aucune nouvelle catégorie de personnes ni nouveau destinataire | |
| | | |
