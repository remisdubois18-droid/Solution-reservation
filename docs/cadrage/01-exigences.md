# Rendevo — Exigences consolidées

> Statut : **projet v0.1, à valider par l'administrateur fonctionnel**.
> Sources : synthèse des échanges précédents (règles conservées telles quelles), aperçu interactif 0.2.1, réponses au questionnaire de cadrage du 15 octobre 2026.
> Chaque exigence porte un identifiant (`EF-xx` fonctionnelle, `ENF-xx` non fonctionnelle) repris dans les tests automatisés.

## 1. Décisions de cadrage

| Sujet | Décision |
|---|---|
| Budget | 0 € : aucune licence, aucun abonnement, aucun service tiers payant. |
| Hébergement | Serveurs de la DSI (Linux), obligatoire. |
| Développement | Réalisé par l'IA ; le porteur du projet n'est pas développeur. |
| Maintenance future | Personne n'est identifié : la solution doit pouvoir être reprise par n'importe quel développeur ou prestataire. |
| Dépendance | Aucune dépendance à un éditeur ou à un produit : un changement ultérieur (hébergement, base, interface, outil) ne doit pas imposer de tout refaire. |
| Existant | Aucun code serveur réutilisable ; l'aperçu 0.2.1 sert de maquette validée. Aucune solution interne de réservation. |
| Situation actuelle | Réservations sur papier ou outil non conforme au RGPD. |
| Ouverture | Avant fin 2026. |
| Public | Tout le monde peut réserver (pas uniquement les élèves inscrits). |
| Paiement | Aucun. |
| Volumétrie | 1 professeur aujourd'hui, plusieurs demain ; environ 20 agents ; environ 2 000 réservations par an. |
| Accès agents | Depuis Internet (domicile, téléphone). Une partie seulement des professeurs a un compte de la collectivité. |
| Responsable fonctionnel | Le titulaire du rôle Administrateur. |
| RSSI, DPO | Informés. |
| Propriété du code | **Décision du 16/10/2026 : le code, la documentation, les textes et le schéma de données restent la propriété exclusive du porteur** (aucune licence libre, aucune cession). La collectivité reçoit un droit d'utilisation gratuit et durable par une licence (`LICENSE`) et une convention (`docs/juridique/`), signées **avant la mise en production** (voir ENF-02). Les données appartiennent à la collectivité. |
| Suppléant | Aucun identifié à ce jour (risque accepté, à inscrire dans l'homologation). |
| Connexion par l'annuaire | **Décisions du 16/10/2026** (conception [`05-connexion-annuaire.md`](05-connexion-annuaire.md)) : le code est écrit maintenant et reste **inactif tant que `RESCO_LDAP_URI` est vide** ; il est livré inactif avec les autres fonctions (mise à jour du 16/10/2026 : une seule version) et n'est activé qu'après les réponses écrites de la DSI et du RSSI (porte G0). **Deux pages de connexion** : la page des comptes locaux reste inchangée, une page dédiée sert aux comptes de l'annuaire. Le rôle **administrateur est réservé aux comptes locaux** (comptes de secours si l'annuaire tombe). Pour protéger les comptes de l'annuaire du verrouillage, l'application n'y envoie qu'un nombre limité de mots de passe refusés par compte (N, déduit du seuil de verrouillage de l'annuaire), puis suspend l'accès au moins pendant la fenêtre de verrouillage de l'annuaire plus 5 minutes. |
| Technologie | Composants alignés sur Debian et simples à faire évoluer avec l'IA (voir `03-architecture.md`). |

## 2. Exigences fonctionnelles

### Réservation publique

- **EF-01 — Choix du professeur.** La famille choisit un professeur actif. Aucune coordonnée n'est demandée à cette étape.
- **EF-02 — Disponibilités.** Navigation par semaine, choix du jour puis d'un créneau. Seuls les créneaux libres sont proposés, en heure de Paris, dans l'horizon de réservation paramétré.
- **EF-03 — Informations de l'élève.** Obligatoires : nom, prénom, e-mail de contact, instrument. Facultatif : téléphone. L'instrument se choisit dans une liste déroulante paramétrable par l'administrateur (ajouter, renommer, désactiver, supprimer, ordonner), remplie à l'installation de seize instruments ; sans aucun instrument actif, le champ redevient une saisie libre. **Décision du porteur (novembre 2026) : la classe n'est plus demandée**, ni aux familles ni aux agents ; les valeurs déjà saisies restent dans l'historique des rendez-vous et dans les exports.
- **EF-04 — Confirmation.** Un récapitulatif précède le bouton « Confirmer la réservation ». Le clic sur un créneau n'enregistre rien. Le créneau est bloqué au moment de la confirmation, après revérification par le serveur. Si le créneau vient d'être pris, les saisies sont conservées et la famille choisit un autre créneau.
- **EF-05 — Anti-robot invisible.** Une vérification anti-robot sans action de l'utilisateur et sans service tiers. Pas de quota par e-mail, pas de délai minimal avant le rendez-vous (décisions du 15/10/2026).
- **EF-06 — Lien personnel.** Pas de compte famille. L'e-mail de confirmation contient un lien personnel permettant de consulter, déplacer ou annuler le rendez-vous jusqu'au délai limite paramétré. Le lien est révocable par un agent. Une même adresse peut servir à plusieurs enfants.
- **EF-07 — Confidentialité.** Le parcours public n'expose jamais les réservations ni les coordonnées des autres personnes.
- **EF-08 — Information RGPD.** Les mentions d'information sont accessibles depuis le formulaire.
- **EF-09 — Intégration.** La réservation fonctionne en page autonome et s'intègre facilement dans n'importe quel site (quel que soit le CMS) par un simple bloc à coller. La liste des sites autorisés à l'intégrer est paramétrable.

### Espace agents

- **EF-10 — Connexion.** Accessible depuis Internet. Comptes locaux avec double authentification obligatoire. **Connexion facultative par l'annuaire de la collectivité** (LDAP / Active Directory), choisie compte par compte par l'administrateur : l'agent utilise le mot de passe de sa session Windows, vérifié par l'annuaire, **et** le code de son application d'authentification, vérifié **avant** tout envoi du mot de passe à l'annuaire. La première connexion d'un nouveau compte de l'annuaire se fait par un lien reçu par e-mail. Le mot de passe d'annuaire n'est jamais conservé ; un compte de l'annuaire n'a aucun mot de passe local ; un administrateur a toujours un compte local. Tant qu'elle n'est pas configurée, la fonction n'existe pas (aucune page de connexion par l'annuaire, aucun lien ni texte, aucun choix de mode ; seule exception : un compte resté relié garde son mode affiché sur sa fiche, et l'administrateur peut toujours le repasser en local). **Connexion facultative par le compte Microsoft de la collectivité** (OpenID Connect, Microsoft Entra ID ; conception [`06-connexion-oidc.md`](06-connexion-oidc.md)), choisie compte par compte de la même façon : l'agent se connecte sur la page de Microsoft (l'application ne voit jamais son mot de passe), puis saisit le code de son application d'authentification (dispense seulement sur décision écrite, si le jeton prouve un MFA) ; compte retrouvé par son identifiant immuable chez Microsoft, jamais par l'adresse ; première connexion par un lien reçu par e-mail ; absente tant que `RESCO_OIDC_ISSUER` est vide.
- **EF-11 — Rôles et habilitations.**

  | Rôle | Droits |
  |---|---|
  | Lecteur | Consultation seule dans son périmètre. |
  | Professeur | Arrive sur son agenda ; gère ses rendez-vous ; lecture seule sur ceux des collègues sauf habilitation supplémentaire. |
  | Gestionnaire | Gère les rendez-vous de tous les professeurs de son périmètre. |
  | Administrateur | Gère rendez-vous, comptes, rôles, habilitations, professeurs et paramètres. |

  L'accès aux e-mails et téléphones est une **habilitation distincte** (aucun / ses élèves / tous), indépendante du droit de voir l'agenda.
- **EF-12 — Agenda hebdomadaire.** Lundi à dimanche, bouton « Aujourd'hui », accès direct à une semaine, filtre par professeur, panneau de détail sans quitter l'agenda, annulations affichées sur demande, liste chronologique par jour sur téléphone. Les rendez-vous simultanés de plusieurs professeurs ne se masquent pas.
- **EF-13 — Actions sur un rendez-vous** (selon habilitations) :
  - modifier les informations de l'élève ;
  - corriger les coordonnées si l'habilitation le permet ;
  - déplacer vers un créneau libre en conservant la durée ;
  - annuler après confirmation ;
  - renseigner la présence (honoré / absent).

  Chaque modification est historisée. Une modification concurrente est détectée et refusée sans écrasement silencieux.
- **EF-14 — Plannings.** Horaires hebdomadaires récurrents, ouvertures ponctuelles, fermetures, durée par défaut par professeur.
- **EF-15 — Absence d'un professeur.** Une fermeture qui recouvre des rendez-vous existants propose leur annulation groupée, avec un e-mail aux familles (motif facultatif).
- **EF-16 — Notifications aux familles.** Confirmation, modification, annulation, rappel N heures avant (paramétrable). Les e-mails passent par une file d'attente persistante : une panne de messagerie ne fait jamais perdre une réservation ; les envois sont réessayés ; une restauration ne renvoie pas les messages déjà partis.
- **EF-17 — Notifications aux professeurs.** Chaque professeur choisit : un e-mail à chaque événement, un récapitulatif quotidien, ou les deux.
- **EF-18 — Administration.** Comptes, rôles, habilitations, professeurs (ajout, désactivation), paramètres : horizon de réservation, délai de rappel, délai limite famille, liste des instruments (la liste des classes n'est plus gérée depuis la version 0.5.0, la classe n'étant plus demandée), durées de conservation, sites autorisés pour l'intégration.
- **EF-19 — Rapports.** Rapports standard prêts à l'emploi (réservations par période, par professeur, par instrument ; taux de présence ; annulations). Le rapport par classe est retiré depuis la version 0.5.0 : la classe n'est plus demandée, ses anciennes valeurs restent dans l'export complet. La direction peut composer ses propres rapports (période, filtres, regroupements, indicateurs) et les exporter en tableur. Les rapports ne contiennent pas de coordonnées.
- **EF-20 — Conservation.** Purge ou anonymisation automatique des données personnelles selon les durées validées avec le DPO ; les statistiques anonymes restent disponibles.
- **EF-21 — Plusieurs professeurs.** Passer de 1 à N professeurs ne demande qu'un paramétrage.
- **EF-22 — Export complet.** L'administrateur peut exporter l'ensemble des données dans des formats ouverts (CSV, JSON).
- **EF-23 — Annulation en masse.** Les gestionnaires et administrateurs retrouvent, dans leur périmètre, des rendez-vous à venir par critères combinables (adresse e-mail exacte, domaine, période de réservation, période du rendez-vous, professeur, statut), cochent ceux à annuler, vérifient un récapitulatif (nombre exact, critères), puis les annulent en une fois avec un motif obligatoire, en choisissant de prévenir ou non les familles (par défaut non pour des réservations frauduleuses). Créneaux libérés, liens personnels révoqués, chaque annulation et l'opération tracées ; opération idempotente ; plusieurs centaines de rendez-vous à la fois.
- **EF-24 — Liste de blocage.** L'administrateur interdit des adresses e-mail exactes et des domaines pour les nouvelles réservations en ligne et le déplacement par lien personnel. La famille ne voit qu'un message neutre ; les refus sont tracés au journal de sécurité. Les adresses d'une annulation en masse peuvent être bloquées depuis sa page de résultat.
- **EF-25 — Exercice des droits depuis l'interface.** Un administrateur ayant l'habilitation « toutes les coordonnées » retrouve une personne par la référence d'un rendez-vous ou son adresse e-mail exacte, voit un aperçu de ce qui sera effacé ou anonymisé (rendez-vous passés et à venir, e-mails en file, liens personnels, liste de blocage), puis efface ses données (annulation préalable des rendez-vous à venir, avec ou sans e-mail) après confirmation explicite et double authentification récente, ou produit l'extrait de ses données (page lisible et JSON). Même traitement que la commande d'effacement ; reçu imprimable sans nom ni coordonnée ; les sauvegardes ne sont pas effacées et la page le dit.
- **EF-26 — Journal des consultations.** Chaque affichage des coordonnées d'une famille (fiche, modification, liste, annulation en masse, export, file des e-mails, pages RGPD) est tracé : agent, date, type d'accès, références des rendez-vous ou nombre de lignes, jamais la donnée elle-même. Consultation filtrable (agent, période, référence) et export pour le DPO, réservés aux administrateurs ; purge automatique après une durée réglable (12 mois par défaut, à valider par le DPO).
- **EF-27 — Confirmation par e-mail des réservations en ligne (facultative).** Paramètre de l'administration, **désactivé par défaut** (le parcours ne change pas tant qu'il n'est pas activé), avec un délai réglable (30 minutes par défaut, de 10 minutes à 24 heures, jamais au-delà du début du rendez-vous). Activé : une réservation faite en ligne (page autonome ou intégrée) bloque le créneau **dès la réservation** (EF-03 et ENF-05 inchangés) mais reste « en attente de confirmation » jusqu'à ce que la famille clique, depuis le lien reçu par e-mail, sur « Confirmer ma réservation » ; aucune notification au professeur ni rappel avant la confirmation ; sans confirmation dans le délai, la réservation est annulée automatiquement (tâche planifiée, historique) et la famille qui clique ensuite voit un message clair et peut réserver de nouveau si le créneau est libre. Les rendez-vous saisis par un agent ne sont jamais soumis à la confirmation. Les réservations non confirmées sont comptées à part (taux de confirmation) et anonymisées 30 jours après leur annulation.

## 3. Exigences non fonctionnelles

- **ENF-01 — Indépendance.** Pour les composants tiers : uniquement des logiciels libres, standard et largement répandus (ils gardent leur propre licence, voir `THIRD-PARTY-NOTICES.md`) ; le code propre au projet, lui, n'est pas un logiciel libre (voir ENF-02). Interfaces documentées (API, schéma de base, formats d'export) pour pouvoir remplacer une brique sans refaire les autres. Les bibliothèques d'exécution se limitent à celles de `requirements.in` ; celle d'une fonction facultative (le client LDAP `ldap3`, pour la connexion par l'annuaire) n'est utilisée que par un seul fichier (`accounts/directory.py`), pour pouvoir être remplacée sans toucher au reste.
- **ENF-02 — Propriété et droits d'usage.** Le code, la documentation, les textes et le schéma de données restent la **propriété exclusive du porteur** : pas de licence libre (ni MIT, ni GPL), pas de cession. Les **données** appartiennent à la collectivité, responsable de traitement, et sont exportables en formats ouverts (CSV, JSON). Une **licence d'utilisation** (`LICENSE`) et une **convention** écrite (`docs/juridique/`), signées **avant la mise en production**, accordent à la collectivité : un droit d'utilisation **gratuit et durable** (durée de protection des droits, irrévocable sauf manquement grave non réparé) pour le Conservatoire ; le droit de **faire modifier, maintenir et héberger** le code par la DSI ou un tiers, y compris si le porteur n'est plus disponible et sans avoir à le justifier ; la **remise du code source à chaque version**. La **responsabilité du porteur est limitée** (fourniture en l'état, sans obligation de support). Le partage avec d'autres organismes, la revente et la publication exigent l'accord écrit du porteur. Le porteur étant agent contractuel de la collectivité, la convention contient aussi sa déclaration que le développement a été fait à titre personnel, sur son temps personnel, hors de ses missions et sans instruction (article L113-9 du code de la propriété intellectuelle), et précise qu'aucune somme n'est versée.
- **ENF-03 — Reprise par un tiers.** Code conventionnel, commenté là où c'est utile, tests automatisés, guide de reprise, journal des versions.
- **ENF-04 — Sécurité.** HTTPS ; double authentification des agents ; mots de passe hachés (Argon2) ; protection CSRF ; politique CSP stricte, sans script, style ni attribut `style` en ligne ; nombre de sessions simultanées par agent limité (réglable), avec la liste de ses sessions et leur fermeture par l'agent ; scan de sécurité automatique à chaque modification ; aucun jeton de lien secret dans les journaux du serveur web ; limitation de débit par adresse IP réelle derrière le proxy ; journaux de sécurité ; dépendances minimales et surveillées. Pour la connexion par l'annuaire : liaison uniquement en TLS vérifié par l'autorité de la DSI ; aucun mot de passe envoyé à l'annuaire sans code de double authentification valable ; nombre limité de mots de passe refusés envoyés par compte, pour que l'application ne provoque pas à elle seule le verrouillage d'un compte dans l'annuaire ; mot de passe d'annuaire jamais conservé (ni en base, ni en session, ni dans un journal) ; annuaire en panne = refus clair, jamais de bascule vers un mot de passe local. Référentiel visé : OWASP ASVS niveau 2.
- **ENF-05 — Intégrité des réservations.** L'impossibilité de deux rendez-vous qui se chevauchent pour un même professeur est garantie par la base de données elle-même, pas seulement par le code.
- **ENF-06 — RGPD.** Données de mineurs : minimisation, mentions d'information, inscription au registre, analyse de la nécessité d'une AIPD, durées de conservation, droits des personnes.
- **ENF-07 — Accessibilité.** Conformité RGAA 4.1 visée, déclaration d'accessibilité publiée.
- **ENF-08 — Exploitation.** Composants issus de la distribution Linux de la DSI quand c'est possible ; démarrage automatique ; sauvegardes cohérentes externalisées et restauration testée ; point de contrôle de santé pour la supervision ; environnement de recette.
- **ENF-09 — Performance.** Environ 100 utilisateurs simultanés, pics à l'ouverture des créneaux.
