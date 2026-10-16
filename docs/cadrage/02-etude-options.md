# PRJ-RESCO : quelle direction pour une solution pérenne ?

> **Statut :** étude documentaire du 15/10/2026, avec contre-vérification indépendante de chaque axe de recherche.
> La position retenue et ses écarts avec cette étude figurent dans [`03-architecture.md`](03-architecture.md).
> **Écart principal :** l'étude recommandait Symfony par défaut. Le porteur a demandé une technologie alignée sur Debian et simple à modifier avec l'IA : la position retenue est Python/Django 5.2 LTS (voir 03, section 1).
> **Écart sur la licence et la propriété (décision du 16/10/2026) :** les passages de cette étude qui parlent de publier le code sous licence libre ou d'un code appartenant à la collectivité sont **remplacés**. Le code reste la propriété de son auteur, qui l'a développé sur son temps personnel ; la collectivité reçoit un droit d'utilisation gratuit et durable (fichier [`LICENSE`](../../LICENSE), exigence ENF-02 et convention dans [`docs/juridique/`](../juridique/README.md)). La question de la publication des codes sources par une administration (point 8 de la section « Questions ») reste à faire trancher par le service juridique.
> Dates de support vérifiées à nouveau le 15/10/2026 (source : endoflife.date, d'après les dépôts officiels) : Symfony 7.4 LTS, correctifs de sécurité jusqu'au 30/11/2029 ; Django 5.2 LTS, jusqu'au 30/04/2028.


*Note de cadrage, état au 15 octobre 2026. Elle s'adresse au porteur du projet (l'administrateur fonctionnel) ainsi qu'à la DSI, au RSSI et au DPO de la collectivité.*

**Notation.**
- **[F]** : fait sourcé et vérifié (code source, documentation officielle, texte).
- **[F?]** : fait sourcé mais non revérifié, parce que le site source était injoignable pendant les vérifications.
- **[C]** : décision du cadrage du 15/10/2026, tirée de `docs/cadrage/01-exigences.md`.
- **[S]** : supposition ou analyse de l'auteur.

Les identifiants EF-xx (exigences fonctionnelles) et ENF-xx (exigences non fonctionnelles) renvoient aux exigences consolidées.

**Limites de cette note.** Pendant les recherches, beaucoup de sites français (.gouv.fr, cnil.fr, entrouvert.com, doc-publik, Légifrance) étaient injoignables. Les vérifications s'appuient donc surtout sur le code source public, sur GitHub. Le quota de recherche web a été épuisé pendant cette synthèse : les versions des paquets fournis par Debian 13 (Python, PHP, PostgreSQL) n'ont pas pu être confirmées et sont marquées [S].

---

## 0. En bref

1. **Aucun produit existant ne respecte les exigences sans compromis.** Les mêmes points manquent partout :
   - lien personnel sans compte, avec délai limite réglable (EF-06) ;
   - accès aux e-mails et téléphones par une habilitation distincte (EF-11) ;
   - modification concurrente refusée au lieu d'être écrasée en silence (EF-13) ;
   - rappel à N heures réglable, envoyé par le serveur de messagerie (SMTP) de la collectivité (EF-16) ;
   - hébergement à la DSI pour 0 € [C].
2. **Le meilleur produit « déjà fait », RDV Service Public, échoue sur au moins 8 exigences.** Il est gratuit [F?], porté par l'État et ouvert aux collectivités, mais plusieurs règles sont figées dans son code [F] : annulation possible jusqu'à 4 h avant, déplacement jusqu'à 2 jours avant, rappel 48 h avant, conservation 2 ans. Il est aussi hébergé par l'État et non par la DSI.
3. **Publik et Lutece sont des socles libres sérieux, déjà utilisés par des collectivités.** Leurs capacités sur les points durs ne sont pas vérifiées. Ils ne valent la peine que si la collectivité y a déjà accès sans surcoût.
4. **Recommandation provisoire : construire sur mesure (direction D).** Il s'agit d'une application web unique et sobre, en Symfony 7.4 LTS (ou en Django LTS si la personne qui reprendra l'application connaît Python), sur PostgreSQL, dans une machine virtuelle Debian de la DSI. Le code serait publié sous licence libre.
5. **Point d'attention majeur.** Sur 10 ans, la pérennité dépend d'abord de **qui maintient l'application**, avant la technologie. Or le cadrage indique « maintenance future : personne n'est identifié » et « développement réalisé par l'IA » [C]. Une application exposée sur Internet avec des données de mineurs ne peut pas rester sans correctifs. Sans personne pour la maintenir ni budget annuel, la recommandation bascule vers RDV Service Public avec compromis. Sinon, il n'y a pas de solution pérenne. **C'est la question n°1.**

---

## 1. Les directions possibles

### 1.0 Ce que le cadrage du 15/10 change [C]

| Décision | Effet sur les options |
|---|---|
| Budget 0 € : aucune licence, aucun abonnement, aucun service tiers payant | Écarte les SaaS commerciaux, Publik en SaaS et tout module payant d'iMuse. |
| Hébergement sur les serveurs Linux de la DSI, obligatoire | Écarte l'instance nationale de RDV Service Public. |
| Aucune dépendance à un éditeur | Pénalise les solutions propriétaires et celles d'un éditeur unique. |
| Tout le monde peut réserver, pas seulement les élèves inscrits | Rend iMuse inadapté comme outil principal, puisqu'il fonctionne avec des comptes d'inscrits. |
| Ouverture avant fin 2026 | Laisse environ 11 semaines, homologation et accessibilité comprises. |
| Comptes agents locaux avec double authentification, SSO plus tard | Compatible avec toutes les options construites. |
| Maintenance future : personne n'est identifié | C'est le risque n°1 pour toute option à construire ou à auto-héberger. |

Une précision du cadrage lève une ambiguïté relevée en vérification. Les « rendez-vous simultanés » de EF-12 concernent **plusieurs professeurs** [C]. On peut donc interdire en base de données les chevauchements pour un même professeur (ENF-05) sans contredire EF-12.

### 1.1 Direction A : étendre ce que la collectivité possède déjà (iMuse, outil de rendez-vous de la Ville)

- **Contexte.** Le conservatoire André-Messager relève de Montluçon Communauté. Ses inscriptions passent par iMuse (SAIGA) [F]. La Ville propose des rendez-vous en ligne pour les cartes d'identité et passeports, avec un outil non identifié [F].
- **Couverture.**
  - Fort sur les référentiels : professeurs, élèves, instruments, classes [F].
  - Aucun module public de prise de rendez-vous sur les disponibilités d'un professeur n'est documenté [F] (une absence de documentation ne prouve pas l'absence du module).
  - Le modèle repose sur des comptes famille avec identifiants, contraire à EF-06 [F].
- **Écarts.**
  - Le public visé dépasse les inscrits [C]. Exemple : les élèves venant d'autres structures prennent aujourd'hui rendez-vous par téléphone pour leur test [F].
  - Les rôles fins, l'habilitation aux coordonnées et le contrôle des modifications concurrentes sont inconnus.
  - L'outil de la Ville relève d'une autre collectivité que le conservatoire (l'Agglo), et son marché n'est peut-être pas extensible [S].
- **Pérennité.** SAIGA est un éditeur français établi (plus de 500 établissements revendiqués) [F?]. Le logiciel est propriétaire.
- **Coût indicatif.** Sur devis, donc non nul [S]. Cela contredit le budget de 0 €.
- **Dépendance.** Totale envers l'éditeur.
- **Risques.** La feuille de route dépend de SAIGA, le contrat est inconnu, et il y a un conflit direct avec EF-06 et avec le public non inscrit.
- **Verdict.** Ce n'est pas une solution cible. iMuse reste à interroger **pour l'interopérabilité** : une API ou un export des listes d'instruments, de classes et de professeurs.

### 1.2 Direction B : RDV Service Public, instance ANCT (rdv.anct.gouv.fr)

- **Identité.**
  - Logiciel libre (licence AGPL-3.0) porté par la DINUM et l'ANCT : 984 commits en 12 mois, dont 43 automatiques, 4 développeurs principaux, dernier commit le 14/10/2026 [F].
  - Pour les collectivités, l'instance est **rdv.anct.gouv.fr**, éditée par l'ANCT. rdv.numerique.gouv.fr est réservée aux services de l'État [F].
- **Couverture [F, d'après le code].**
  - Réservation en ligne avec revérification du créneau par le serveur.
  - Horizon et délai minimal de réservation réglables par motif.
  - Plages récurrentes et absences.
  - Statuts de présence (honoré, absent, excusé, annulé).
  - Historique des modifications (PaperTrail).
  - Réservation par un parent pour un proche mineur.
  - Agenda multi-agents, statistiques, exports, API et webhooks.
  - Dans les notifications, un lien à jeton restreint (avec vérification des initiales) permet de consulter et de déplacer le rendez-vous.
- **Écarts [F, d'après le code].**
  - Délais figés dans le code : annulation jusqu'à 4 h avant, déplacement jusqu'à 2 jours avant, rappel 48 h avant, conservation 2 ans. Cela contredit EF-06, EF-16, EF-18 et EF-20.
  - Pas de champs libres, donc pas d'instrument ni de classe (EF-03).
  - Pas de choix du professeur comme étape (EF-01). Contournement : créer un motif par professeur.
  - La réservation initiale passe par un code envoyé par e-mail, qui crée une fiche usager persistante : c'est un compte implicite (EF-06).
  - Rôles basique, administrateur, intervenant et « agent d'accueil » : pas de rôle Lecteur, pas de lecture seule sur les collègues, pas d'habilitation aux coordonnées (EF-11).
  - Aucun contrôle des modifications concurrentes (pas de champ de version) (EF-13).
  - Les e-mails partent par Brevo, depuis la plateforme de l'État, et non par le relais SMTP de la collectivité (EF-16).
  - Hébergement Scalingo, région Paris, présenté comme qualifié SecNumCloud : ce n'est pas la DSI [C].
- **Non vérifié.**
  - Anti-robot (EF-05), intégration par un bloc à coller (EF-09), récapitulatif quotidien pour les professeurs (EF-17), annulation groupée (EF-15).
  - Accès des professeurs qui n'ont pas d'adresse professionnelle (connexion par ProConnect, lien magique ou mot de passe).
- **Pérennité.**
  - Bonne sur le plan technique [F].
  - Gouvernance incertaine : la réforme DINUM/DITP n'était encore qu'un projet de décret au 01/10/2026 [F?].
  - Le socle Rails 8.0 de l'application perd ses correctifs de sécurité le 07/11/2026 [F]. Une montée de version est donc imminente chez l'équipe nationale.
- **Coût indicatif.** 0 € de licence et d'hébergement en dessous de 10 000 rendez-vous par an [F?] (à confirmer par écrit auprès de l'ANCT). Prévoir 3 à 5 jours de paramétrage [S].
- **Dépendance.** Envers l'État pour la feuille de route : la collectivité peut proposer des évolutions, pas les imposer. La sortie reste possible, puisque le code est ouvert et qu'un export entre instances existe [F].
- **Risques.**
  - Héberger soi-même une copie modifiée (« fork ») pour récupérer le SMTP et l'hébergement DSI serait très lourd : application Rails conçue pour Scalingo, environ 1 000 commits par an à intégrer. C'est déconseillé [S].
  - Accessibilité : la conformité de 94 % au RGAA est une auto-évaluation de 2025, antérieure aux refontes de 2026 [F].
- **Verdict.** C'est l'option la moins chère et la moins exigeante en maintenance. Elle **n'est recevable que si** l'hébergement à la DSI et une dizaine d'exigences deviennent négociables.

### 1.3 Direction C : socle libre de collectivité à adapter (Publik/Chrono ou Lutece Appointment)

**C1 : Publik (Entr'ouvert), modules Chrono (agendas) et w.c.s. (formulaires).**
- **Couverture annoncée [F?].**
  - Agendas de rendez-vous par guichet ou agent, plages horaires et exceptions, durée par type.
  - Délais minimum et maximum, rappels par e-mail ou SMS 1 à 3 jours avant.
  - Déplacement et annulation par l'usager, code de suivi sans compte.
  - Rôles par agenda, vues jour, semaine et mois, statistiques.
  - Formulaires entièrement paramétrables, donc instrument et classe possibles [S].
- **Écarts.**
  - Rappel en jours et non en heures [F?].
  - Saisie de présence documentée seulement pour les événements, pas pour les rendez-vous [F?].
  - Habilitation aux coordonnées, contrôle des modifications concurrentes et RGAA non documentés.
  - En SaaS, envoi des e-mails par l'éditeur [S].
- **Pérennité.** Bonne [S] : licence AGPL, plusieurs prestataires possibles (Entr'ouvert, atReal, IDETIC) [F?], clientèle de grandes collectivités [F?].
- **Coût.** Abonnement SaaS indicatif de 5 000 à 12 800 € HT par an selon la population, mise en œuvre en plus [F?]. Repère : Roannais Agglomération l'a acquis en 2023 sous le seuil de 40 000 € HT [F]. Cela contredit le budget de 0 €. En auto-hébergement, aucune licence mais au moins 6 briques et environ 2 mises à jour par mois [F?] : charge lourde pour une DSI qui ne connaît pas Publik [S].

**C2 : Lutece « Appointment » (Ville de Paris, licence BSD, Java).**
- **Couverture [F].**
  - Semaine type et jours ouvrés, formulaires par rendez-vous.
  - Rappels à délai réglable par formulaire (e-mail et/ou SMS), page d'annulation pour l'usager.
  - Créneau verrouillé pendant la saisie, workflow, API REST, image Docker (CiteLibre).
- **Écarts.** Rôles fins, habilitation aux coordonnées, présence, contrôle des modifications concurrentes, agenda multi-professeurs sur mobile et RGAA : non vérifiés.
- **Pérennité.** Projet actif (version 4.0.0-beta-02 du 07/10/2026, dernier commit le 13/10/2026) [F]. La version majeure 4.0 est encore en bêta [F]. La communauté se limite essentiellement à la Ville de Paris [S].
- **Coût.** Aucune licence. Il faut des compétences Java/Tomcat et probablement un intégrateur [S].

- **Verdict C.** Ces deux socles ne valent la peine que s'ils sont **déjà disponibles** : Publik fourni par l'Agglo ou par un opérateur public de services numériques (OPSN), ou une DSI qui fait déjà du Java pour Lutece. Avant tout engagement, il faut une démonstration ciblée sur les points durs.

### 1.4 Direction D : construire sur mesure, sobre et réversible

- **Couverture.** 100 % des exigences, par construction. EF-01 à EF-22 et ENF-01 à ENF-09 sont réalisables avec des outils standard [S].
- **Socle recommandé.**
  - Une seule application web, avec des pages rendues côté serveur et peu de JavaScript.
  - PostgreSQL. Il interdit les chevauchements par une contrainte d'exclusion native (ENF-05) [F]. SQLite ne peut le faire que par des déclencheurs écrits à la main ; il est aussi moins familier des outils de sauvegarde et de supervision des DSI. Il est donc écarté.
  - Une machine virtuelle Debian à la DSI, services lancés par systemd.
- **Choix du framework : Symfony LTS ou Django LTS.** Les deux sont équivalents sur le fond. Le choix se fait selon les compétences de la personne qui maintiendra l'application.

| Critère | Symfony 7.4 LTS | Django 5.2 LTS, puis 6.2 LTS |
|---|---|---|
| Fin des correctifs de sécurité de la version de départ | Novembre 2029 [F] | Avril 2028 [F] |
| Recouvrement de sécurité entre deux LTS | Environ 2 ans [F] | Environ 1 an [F] |
| Première montée de version obligatoire après une ouverture fin 2026 | Environ 3 ans [S, déduit] | Environ 16 mois [S, déduit] |
| Contrôle des modifications concurrentes (EF-13) | Natif (version gérée par Doctrine) [F] | Champ version à coder, ou bibliothèque django-concurrency [F] |
| Interdiction des chevauchements en base (ENF-05) | Par une migration SQL [F] | Gérée nativement par le framework [F] |
| Tâches planifiées (rappels, file d'e-mails) | Planificateur intégré ou timer systemd [F] | Timer systemd ou bibliothèque django-tasks [F] |
| Interface d'administration | EasyAdmin (MIT, extension tierce) [F] | Intégrée, prévue pour un usage interne [F] |
| Dépendances en production | Plus nombreuses [F] | Environ 17 paquets pour une pile réaliste [F] |
| Vivier de développeurs en France | Probablement plus large [S, baromètre AFUP non vérifié] | Réel, plus concentré dans les grandes villes [S] |
| Version fournie par Debian 13 | PHP 8.4 [S, à vérifier] | Python 3.13 [S, à vérifier] |

  Le framework par défaut est **Symfony 7.4 LTS**. Cela nuance la recherche « construire », qui penchait pour Django. Comme personne n'est identifié pour la maintenance [C], deux critères deviennent déterminants : le délai le plus long avant une montée de version obligatoire [F] et la facilité à trouver un prestataire PHP en France [S]. On passe à Django si la personne qui reprendra l'application travaille en Python. Rails, Laravel et les frameworks Node sont moins adaptés à une petite équipe sur 10 ans : ils n'ont pas de version à support long, ou montent de version majeure chaque année [F].
- **Écarts.** Aucun sur le plan fonctionnel. Tout est **à construire, à prouver et à maintenir** : accessibilité, sécurité, documentation.
- **Pérennité.**
  - Technologies très pérennes : Symfony, Django et PostgreSQL ont une gouvernance stable et des calendrier de support publics [F]. Debian 13 est suivi jusqu'au 30/06/2030 [F].
  - Mais l'application elle-même dépend entièrement de l'existence d'une personne pour la maintenir [S].
- **Coût indicatif [S, non sourcé].**
  - Licences : 0 €.
  - Construction : temps personnel du porteur, hors de ses fonctions, développement assisté par IA ; hébergement et exploitation par la DSI (mise à jour du 16/10/2026).
  - Dépenses externes recommandées : un test de sécurité et un audit d'accessibilité RGAA, de l'ordre de quelques milliers d'euros chacun.
  - Fonctionnement : environ 10 à 20 jours par an (correctifs mensuels, montée de version LTS tous les 2 à 3 ans, passage au RGAA 5, renouvellement de l'homologation). Avec un prestataire à 500–700 € par jour, cela fait environ 5 000 à 14 000 € par an.
  - Sur 10 ans, la direction D **n'est pas moins chère** que Publik en SaaS. Son avantage est l'adéquation aux exigences et l'indépendance, pas le coût.
- **Dépendance.** Aucune envers un éditeur. Le code reste la propriété de son auteur ; la collectivité reçoit un droit d'utilisation gratuit et durable, le code source de chaque version et le droit de le faire maintenir par un tiers (ENF-02, mise à jour du 16/10/2026).
- **Risques.**
  1. Pas de personne identifiée pour la maintenance (critique).
  2. Code produit par IA sans relecture indépendante : il faut un test de sécurité, cohérent avec l'objectif OWASP ASVS niveau 2 (ENF-04).
  3. Délai serré pour une ouverture avant fin 2026.
  4. Agenda accessible au clavier et aux lecteurs d'écran à concevoir soi-même, car le système de design de l'État (DSFR) est interdit aux collectivités [F].

### 1.5 Options écartées

| Option | Motif d'exclusion |
|---|---|
| SaaS commerciaux de rendez-vous (Synbird, RDV360, ClicRDV, Agendize) | Payants, ce qui contredit le budget de 0 € [C]. Rôles fins, présence et contrôle des modifications probablement absents [S]. Incident de sécurité Synbird rapporté dans l'agglomération de Clermont-Ferrand [F]. |
| Microsoft Bookings, Google Workspace | Exposition au Cloud Act, données de mineurs, rôles insuffisants [S]. |
| Easy!Appointments | 7 avis de sécurité en 2026, dont une divulgation de données client sans authentification. Un mainteneur unique (92 % des commits). Pas de rappels [F]. |
| LibreBooking | Faille critique (score CVSS 9.8) avant la version 7.1.0 (13/10/2026). Seule la dernière version est supportée. Conçu pour réserver des ressources (salles, matériel) [F]. |
| Cal.com, devenu Cal.diy | Cal.com est passé en code fermé en avril 2026. Cal.diy est « strictement recommandé pour un usage personnel, hors production » [F]. |
| Nextcloud (Rendez-vous), Dolibarr BookCal, Odoo avec le module OCA resource_booking | Trop pauvres, expérimentaux, ou lourds et centrés sur un compte portail [F/S]. |
| La Suite numérique « Calendars » (ANCT) | Pas de prise de rendez-vous publique [F]. |
| DuoNET, Rhapsodie, Opentalent | Obligerait à changer de logiciel de scolarité, ce qui est disproportionné [S]. |

### 1.6 Couverture des exigences

| Exigences | A iMuse | B RDV Service Public | C1 Publik | C2 Lutece | D Sur mesure |
|---|---|---|---|---|---|
| EF-01 à EF-04 : parcours public, revérification du créneau | Non documenté | Partiel (un motif par professeur) | Probable [F?] | Probable | Oui |
| EF-03, EF-18 : listes d'instruments et de classes | Oui (référentiels) | Non [F] | Probable [S] | Probable | Oui |
| EF-05 : anti-robot invisible, sans service tiers | ? | ? | ? | ? | Oui (ALTCHA ou Cap auto-hébergé) |
| EF-06 : lien personnel sans compte, délai réglable | Non | Non (compte implicite, délais figés) [F] | Probable [F?] | Partiel | Oui |
| EF-09 : intégration par bloc à coller | ? | ? | ? | ? | Oui |
| EF-10 : connexion agents avec double authentification, SSO plus tard | ? | Partiel | ? | ? | Oui |
| EF-11 : 4 rôles et habilitation aux coordonnées | ? | Non [F] | ? | ? | Oui |
| EF-12 : agenda hebdomadaire multi-professeurs, vue mobile | Partiel | Oui, mobile ? | Oui [F?] | ? | Oui |
| EF-13 : présence, historique, refus de l'écrasement | ? | Présence et historique oui, anti-écrasement non [F] | ? | ? | Oui |
| EF-14, EF-15 : plannings, fermetures, annulation groupée | ? | Plannings oui, annulation groupée ? | Oui [F?] | Oui | Oui |
| EF-16 : rappel à N heures, SMTP de la collectivité, file persistante | Partiel | Non (48 h, Brevo) [F] | Partiel (1 à 3 jours) | Oui (rappel), SMTP si auto-hébergé | Oui |
| EF-17, EF-19, EF-22 : récapitulatif professeur, rapports, export | ? | Partiel | Partiel | ? | Oui |
| EF-20 : conservation réglable | ? | Non (2 ans figés) [F] | ? | ? | Oui |
| ENF-05 : interdiction des chevauchements garantie par la base | ? | Non vérifié | ? | Applicatif | Oui |
| Cadrage : 0 €, hébergement DSI, sans éditeur | Non | 0 € oui [F?], DSI non | SaaS non, auto-hébergé oui mais lourd | Oui | Oui |

---

## 2. Matrice de décision

### 2.1 Filtre éliminatoire, si le cadrage actuel est appliqué strictement

| Contrainte | A | B | C1 Publik | C2 Lutece | D |
|---|---|---|---|---|---|
| 0 € de dépense externe récurrente [C] | Non [S] | Oui [F?] | Non en SaaS, oui en auto-hébergement | Oui | Oui (hors audits et maintenance) |
| Hébergement à la DSI [C] | ? | **Non** | Seulement en auto-hébergement | Oui | Oui |
| Ouvert à tout le public, sans compte (EF-06) | **Non** | **Non** (compte implicite) | Probable | Partiel | Oui |
| Délais réglables (EF-06, EF-16, EF-20) | ? | **Non** | Partiel | Partiel | Oui |
| Habilitation aux coordonnées (EF-11) | ? | **Non** | ? | ? | Oui |
| Refus de l'écrasement silencieux (EF-13) | ? | **Non** | ? | ? | Oui |
| **Résultat** | Éliminé | Éliminé | À instruire, en auto-hébergement ou via un OPSN | À instruire si la DSI fait du Java | Retenu |

### 2.2 Notation pondérée (de 1 à 5, 5 = meilleur, appréciation [S])

| Critère | Poids, profil 1 : « exigences d'abord » | Poids, profil 2 : « charge minimale » | A | B | C1 | C2 | D sans repreneur | D avec repreneur |
|---|---|---|---|---|---|---|---|---|
| Couverture fonctionnelle | 30 % | 15 % | 1 | 2 | 3 (non vérifié) | 2 (non vérifié) | 5 | 5 |
| Pérennité du produit et de son porteur | 20 % | 20 % | 3 | 3 | 4 | 3 | 2 | 4 |
| Indépendance et réversibilité | 15 % | 10 % | 1 | 3 | 3 | 4 | 5 | 5 |
| Charge pour la collectivité (exploitation et maintenance) | 15 % | 30 % | 4 | 5 | 4 | 2 | 2 | 2 |
| Ouverture avant fin 2026 | 10 % | 15 % | 1 | 4 | 2 | 2 | 3 | 3 |
| Conformité RGAA, RGS et RGPD à démontrer | 10 % | 10 % | 2 | 4 | 3 | 2 | 3 | 3 |
| **Total, profil 1** | | | 1,95 | 3,20 | 3,25 | 2,50 | 3,55 | **3,95** |
| **Total, profil 2** | | | 2,40 | **3,70** | 3,35 | 2,40 | 3,00 | 3,40 |

« Repreneur » désigne la personne ou le prestataire qui maintiendra l'application.

### 2.3 Lecture

- Avec les **exigences actuelles et une personne identifiée pour la maintenance**, D l'emporte nettement.
- Si personne ne peut maintenir l'application et que la collectivité **accepte des compromis**, B passe en tête. C'est le point de bascule central.
- C1 (Publik) reste proche dans les deux profils. Sa note de couverture n'est toutefois pas vérifiée et son coût SaaS contredit le budget de 0 €. Il ne devient pertinent que s'il est déjà disponible sans surcoût. Dans ce cas, sa note « délai » passerait à 4.
- Les notes sont des appréciations d'expert. Ce qui doit guider la décision, ce sont **les réponses aux questions de la section 3**, et pas la deuxième décimale.

---

## 3. Questions décisives

### 3.1 Arbre de décision

```
Q0  Qui porte juridiquement le service : Montluçon Communauté ou la Ville ?
    (cela détermine la DSI, les outils déjà détenus, le signataire de l'homologation, le DPO)
 │
Q1  Qui maintiendra l'application pendant 10 ans, avec quel temps ou budget annuel ?
 ├── Personne, et aucun budget récurrent possible
 │     └── Q2  Hébergement à la DSI et 0 € sont-ils négociables ?
 │           ├── Oui ── Q3  Les compromis de RDV Service Public sont-ils tous acceptables ?
 │           │            ├── Oui ──> B (instance ANCT), compromis écrits et validés
 │           │            └── Non ──> IMPASSE : obtenir d'abord un repreneur (retour à Q1)
 │           └── Non ──> IMPASSE : aucune option n'est pérenne sans repreneur
 └── Un agent de la DSI ou un prestataire de maintenance est identifié
       └── Q4  Publik ou Lutece est-il déjà disponible sans surcoût (Agglo, OPSN, DSI Java) ?
             ├── Oui ──> démonstration ciblée de 2 semaines sur les 6 exigences dures
             │             ├── Réussie ──> C
             │             └── Échouée ──> D
             └── Non ──> D
                   └── Q5  Quel langage le repreneur maîtrise-t-il ?
                         PHP ──> Symfony 7.4 LTS  |  Python ──> Django 5.2, puis 6.2 LTS
                         Java ──> évaluer Lutece avant D  |  Inconnu ──> Symfony par défaut
```

### 3.2 Questions qui changent la direction

| N° | Question | Selon la réponse |
|---|---|---|
| **Q0** | Le conservatoire relève-t-il bien de Montluçon Communauté ? Qui serait l'autorité d'homologation (Président, DGS) et qui piloterait la démarche ? | Détermine quelle DSI, quels outils existants (Q4), quel DPO, et la soumission éventuelle à NIS2. |
| **Q1** | Qui fera la maintenance applicative pendant 10 ans : correctifs mensuels, montées de version tous les 2 à 3 ans, évolutions ? Un agent DSI nommé, un prestataire avec un budget annuel (même de 5 à 15 jours par an), ou personne ? | Une personne identifiée : D (ou C) devient pérenne. Personne : D est déconseillé, voir Q2 et Q3. |
| **Q2** | D'où vient l'obligation d'hébergement à la DSI : doctrine du RSSI, délibération, choix de souveraineté ? Tiendrait-elle face à une offre gratuite de l'État, hébergée en France sur un cloud présenté comme SecNumCloud, où la collectivité reste responsable de traitement ? | Non négociable : B est définitivement écarté. Négociable : poser Q3. |
| **Q3** | Parmi ces compromis de RDV Service Public, lesquels sont inacceptables ? (a) annulation jusqu'à 4 h avant et déplacement jusqu'à 2 jours avant, figés ; (b) rappel 48 h avant, figé ; (c) conservation 2 ans, figée ; (d) pas d'instrument ni de classe ; (e) un « motif » par professeur ; (f) réservation par code e-mail qui crée une fiche usager ; (g) pas de rôle Lecteur ni d'habilitation aux coordonnées ; (h) pas de refus de l'écrasement ; (i) e-mails envoyés depuis la plateforme de l'État ; (j) pas d'intégration vérifiée par bloc à coller. | Un seul point inacceptable : B est écarté, sauf à financer des contributions au code national, sans garantie qu'elles soient acceptées. Tous acceptables : B est l'option la plus économique. |
| **Q4** | L'Agglo, la Ville ou un opérateur public de mutualisation auquel vous adhérez propose-t-il déjà Publik, Lutece ou un outil de rendez-vous mutualisé, sans surcoût ? Quel outil la Ville utilise-t-elle pour les rendez-vous de cartes d'identité ? | Oui : démonstration ciblée avant de coder. Non : direction D. |
| **Q5** | Quelles technologies le repreneur maîtrise-t-il (PHP/Symfony, Python/Django, Java, .NET) ? Quel socle la DSI exploite-t-elle : Debian ou RHEL, PostgreSQL déjà en production, conteneurs acceptés ou non ? | Détermine le framework de D, ou rend Lutece pertinent. |
| **Q6** | Le « 0 € » exclut-il aussi le test de sécurité avant mise en ligne et l'audit d'accessibilité RGAA ? MonServiceSécurisé recommande des tests complémentaires pour un « portail familles » avec des mineurs [F]. | Si le 0 € est strict, il faut des capacités internes (RSSI, référent accessibilité) ou inscrire un risque résiduel dans l'homologation. B devient alors plus attractif, puisque l'État porte une partie de la sécurité et de l'accessibilité. |
| **Q7** | La date « avant fin 2026 » est-elle impérative (contrainte externe) ou souhaitée ? | Impérative : ouvrir avec un premier lot et une homologation de 6 mois, durée prévue par l'outil [F]. Souhaitée : viser le premier trimestre 2027 avec un audit RGAA complet. |

### 3.3 Questions qui changent la conception, pas la direction

1. **Identité des agents.** Combien de professeurs n'ont pas de compte dans l'annuaire de la collectivité ? Quel annuaire est utilisé (Entra ID, AD avec ADFS, Keycloak) ? ProConnect est-il envisageable ? Il permet d'exiger une double authentification via l'information `amr` qu'il transmet [F].
2. **Messagerie.** Quel est le relais SMTP (Exchange Online ou sur site, Postfix, autre) ? Sait-il signer les messages en DKIM ? Peut-on créer un sous-domaine d'envoi dédié avec SPF, DKIM et DMARC ? Qui gère le DNS ?
3. **Exposition sur Internet.** La DSI dispose-t-elle d'un reverse proxy ou d'un pare-feu applicatif, de certificats et d'une supervision ? Quelle disponibilité le soir et le week-end, quand les familles réservent ? Les sauvegardes sont-elles externalisées et la restauration testée ?
4. **Durées de conservation.** Quelles durées pour les rendez-vous, les coordonnées, les présences et les journaux (1 an est conseillé pour les journaux) ? À fixer avec le DPO et l'archiviste ; un tableau de gestion des Archives de l'Allier existe-t-il ?
5. **Usage de la présence.** Sert-elle à évaluer ou sanctionner les élèves, ou seulement aux statistiques ? Dans le premier cas, une analyse d'impact (AIPD) devient probablement obligatoire.
6. **Champ libre.** Faut-il un champ « remarques » ? Il risque de recueillir des informations de santé ou de handicap.
7. **Charte graphique.** L'Agglo a-t-elle une charte numérique ? Le DSFR lui est interdit [F].
8. **Licence du code.** Acceptez-vous de publier le code sous licence libre (EUPL-1.2 ou AGPL-3.0) et de proposer une mutualisation aux conservatoires de Brest, Versailles Grand Parc et Cergy-Pontoise ? Publier le code est probablement une obligation pour une administration de plus de 50 agents (articles L300-2 et L312-1-1 du code des relations entre le public et l'administration) [S, à faire valider par un juriste].
9. **Relecture du code produit par IA.** Qui relit le code ? Le RSSI accepte-t-il ce mode de production, sous réserve d'un test de sécurité ?
10. **iMuse.** SAIGA peut-il fournir une API ou un export des instruments, classes et professeurs ? Cela concerne seulement l'interopérabilité.
11. **NIS2.** La DSI se prépare-t-elle aux obligations de la future loi Résilience ? Son adoption n'a pas pu être vérifiée.

### 3.4 Vérifications à lancer tout de suite, sans attendre les réponses (2 semaines au plus)

| Action | Responsable | Utile pour |
|---|---|---|
| Démonstration de RDV Service Public (instance ANCT) sur la grille Q3, et confirmation écrite de la gratuité et des conditions d'envoi des e-mails | Porteur | Trancher B |
| Questions écrites à la DSI de l'Agglo : Q4, Q5, et les points 1 à 3 de la section 3.3 | Porteur | Trancher C et préparer D |
| Courrier à SAIGA (module de rendez-vous, API, coût) | Porteur | Interopérabilité |
| Appel aux conservatoires de Brest (clicacc.fr), Versailles Grand Parc et Cergy-Pontoise | Porteur | Retour d'expérience, mutualisation |
| **Sans regret :** ouvrir le dossier MonServiceSécurisé, inscrire le traitement au registre RGPD, rédiger une note sur la nécessité d'une AIPD | DPO, RSSI | Nécessaire quelle que soit l'option |
| **Sans regret :** sous-domaine d'envoi avec SPF, DKIM et DMARC | DSI | Utile pour C et D |

---

## 4. Recommandation provisoire

### 4.1 Recommandation

**Direction D : construire sur mesure.** Une seule application web, sobre, en **Symfony 7.4 LTS** (ou en Django 5.2 puis 6.2 LTS si le repreneur travaille en Python), sur **PostgreSQL**, dans une **machine virtuelle Debian 13 de la DSI**, avec un **code publié sous licence libre**. C'est la seule direction qui respecte en même temps les exigences fonctionnelles, le budget de 0 € en licences, l'hébergement à la DSI et l'absence de dépendance à un éditeur.

**Repli : direction B (RDV Service Public).** À retenir si la condition 1 ci-dessous n'est pas remplie et si les réponses à Q2 et Q3 l'autorisent. **Direction C** seulement si Q4 révèle un socle déjà disponible qui réussit la démonstration.

### 4.2 Architecture de référence

- **Interdiction des chevauchements.** Contrainte d'exclusion PostgreSQL par professeur sur la plage horaire du rendez-vous, rendez-vous annulés exclus (ENF-05) [F]. Les horaires, fermetures et horizon de réservation sont vérifiés par le code dans la même transaction [F].
- **Modifications concurrentes et historique.** Un numéro de version sur chaque rendez-vous refuse une modification concurrente, et une table d'historique conserve chaque changement (EF-13).
- **File d'envoi des e-mails en base.** La réservation et ses e-mails sont enregistrés ensemble. Un timer systemd envoie les rappels, réessaie les envois en échec et produit le récapitulatif des professeurs (EF-16, EF-17). Chaque message porte une clé qui empêche de l'envoyer deux fois. Une procédure de restauration neutralise la file avant le redémarrage, pour ne pas renvoyer des messages déjà partis [S].
- **Lien personnel des familles.** Jeton aléatoire d'au moins 128 bits, stocké haché, valable pour un seul rendez-vous, régénéré après chaque modification, révocable par un agent. L'ouverture du lien n'affiche que la consultation ; déplacer ou annuler exige une action explicite, pour que les filtres de messagerie qui pré-ouvrent les liens n'annulent rien (EF-06) [S, bonnes pratiques à justifier dans l'analyse de risques].
- **Anti-robot.** ALTCHA (MIT) ou Cap (Apache-2.0), auto-hébergé et remplaçable [F], complété par un champ piège invisible et une limitation de débit par adresse IP réelle (EF-05, ENF-04).
- **Comptes agents.** Mots de passe hachés en Argon2, double authentification obligatoire par application d'authentification ou clé de sécurité. L'application est prête pour une connexion unique (OIDC) via l'annuaire ou ProConnect, sans refonte (EF-10).
- **Intégration dans d'autres sites.** Page autonome intégrable en iframe, la liste des sites autorisés étant paramétrable (EF-09) [S].
- **Accessibilité.** Pas de DSFR : feuille de style propre, avec pour cible WCAG 2.2 AA en prévision du RGAA 5 [F].
- **Exploitation.** nginx devant l'application, services systemd, sauvegarde quotidienne de la base et restauration testée, point de contrôle de santé pour la supervision, environnement de recette (ENF-08).
- **Ouverture des données.** Export CSV et JSON (EF-22), import CSV des listes, et import depuis iMuse si SAIGA fournit une API.

### 4.3 Conditions de la recommandation

1. **Une personne identifiée pour la maintenance**, agent de la DSI ou prestataire, avec du temps ou un budget annuel (environ 10 à 20 jours par an [S]), désignée avant la mise en ligne. *Si cette condition n'est pas remplie, la recommandation bascule vers B, ou il n'y a pas de solution pérenne.*
2. **Une relecture indépendante de sécurité** avant l'ouverture : test d'intrusion ou revue de code. MonServiceSécurisé la recommande pour ce type de service [F] et le code est produit par IA [C].
3. **Une homologation RGS signée** via MonServiceSécurisé, niveau 2 « Modérés » [F]. Elle peut être provisoire (6 mois) pour tenir la date.
4. **Une accessibilité démontrée.** Audit RGAA 4.1.2 du parcours public **et** de l'espace agents, déclaration d'accessibilité publiée, nouvel audit au RGAA 5 dans les 18 mois [F].
5. **Une réversibilité outillée.** Code publié dans un dépôt de la collectivité, tests automatisés, guide de reprise, montée de version en une commande (ENF-02, ENF-03).
6. **Les vérifications de la section 3.4 faites** et Q2 à Q4 tranchées. Si B ou C est retenu, les travaux sur D s'arrêtent sans perte majeure, puisque les actions sans regret servent aussi aux autres options.

### 4.4 Calendrier indicatif jusqu'à fin 2026 [S, serré]

| Période | Contenu |
|---|---|
| Jusqu'au 30/10 | Réponses à Q0 à Q7, vérifications de la section 3.4, actions sans regret. |
| Début novembre | Décision de direction (go ou no-go). |
| Novembre | Lot 1 : parcours public, lien personnel, agenda, rôles et habilitations, plannings et fermetures, file d'e-mails, paramètres, export. |
| Début décembre | Recette, test de sécurité, audit RGAA sur un échantillon de pages, déploiement à la DSI. |
| Mi-décembre | Décision d'homologation (durée de 6 mois possible), puis ouverture. |
| Premier trimestre 2027 | Lot 2 : rapports personnalisables (EF-19), raffinements, audit RGAA complet, homologation pleine. |

Ce découpage en deux lots est une **proposition à valider** : il ne supprime aucune exigence.

### 4.5 Incertitudes résiduelles

- **Non vérifié :**
  - la gratuité de RDV Service Public sous 10 000 rendez-vous par an ;
  - toutes les capacités de Publik et ses tarifs ;
  - les versions fournies par Debian 13 ;
  - l'adoption de la loi Résilience (NIS2) et le classement des communautés d'agglomération ;
  - le baromètre AFUP ;
  - les obligations de publication du code (articles du CRPA).
- **Coûts [S].** Les coûts de maintenance et d'audit sont des ordres de grandeur non sourcés. À chiffrer sur devis.
- **Seuil d'achat [F].** Le seuil de dispense de procédure de marché public est de 60 000 € HT depuis le 01/04/2026. Il s'apprécie sur la valeur totale, durée et reconductions comprises. Un marché de maintenance sur 4 ans de l'ordre de 10 000 € par an reste en dessous. Un SaaS sur 10 ans le dépasserait.

---

## 5. Sources

**Cadrage interne**
- `docs/cadrage/01-exigences.md` (exigences consolidées v0.1, décisions du 15/10/2026)

**Conservatoire et existant**
- https://conservatoire.montlucon-communaute.com/actualites/inscriptions-2026-2027/
- https://conservatoire.montlucon-communaute.com/sinscrire/
- https://www.saiga.fr/pages/imuse.php
- https://conservatoire-lemenestrel.fr/documents/imuse_mode_d_emploi_enseignants.pdf
- https://www.montlucon.com/en-1-clic/vos-demarches/carte-national-didentite-et-passeport/
- https://conservatoire.brest.fr/etre-eleve/scolarite/permanences-daccompagnement-au-piano
- https://www.versaillesgrandparc.fr/367/conservatoire/la-vie-scolaire/accompagnement.htm
- https://www.conservatoire-cergypontoise.fr/fr/contenu/repeter-avec-un-accompagnateur-piano

**RDV Service Public**
- https://github.com/betagouv/rdv-service-public
- https://github.com/betagouv/rdv-service-public/blob/production/app/models/rdv.rb
- https://github.com/betagouv/rdv-service-public/blob/production/app/jobs/cron_job.rb
- https://github.com/betagouv/rdv-service-public/blob/production/app/models/motif.rb
- https://github.com/betagouv/rdv-service-public/blob/production/app/models/agent_role.rb
- https://github.com/betagouv/rdv-service-public/blob/production/app/models/user.rb
- https://github.com/betagouv/rdv-service-public/blob/production/app/models/domain.rb
- https://github.com/betagouv/rdv-service-public/blob/production/app/controllers/users/rdvs_controller.rb
- https://github.com/betagouv/rdv-service-public/blob/production/config/environments/production.rb
- https://github.com/betagouv/rdv-service-public/blob/production/docs/3-d%C3%A9ploiement.md
- https://github.com/betagouv/rdv-service-public/blob/production/app/views/static_pages/accessibilite.html.slim
- https://aide.rdv-service-public.fr/a-propos/qui-finance
- https://acteurspublics.fr/articles/la-ditp-devient-la-direction-des-services-publics-et-recupere-une-partie-des-missions-de-la-dinum/

**Publik et Lutece**
- https://publik.entrouvert.com/prise-de-rendez-vous-en-ligne/
- https://doc-publik.entrouvert.com/admin-fonctionnel/prises-de-rendez-vous/rendez-vous/
- https://www.entrouvert.com/e-administration/offre-saas/
- https://comptoir-du-libre.org/fr/softwares/26
- https://politique.pappers.fr/commune/document/e4cc65fbf40d953f8ca0698de9b530e7
- https://github.com/lutece-secteur-public/gru-plugin-appointment
- https://github.com/lutece-secteur-public/gru-module-appointment-alert
- https://citelibre.paris.fr/en/

**Options écartées**
- https://www.synbird.com/fr/agendas-rendez-vous/
- https://www.ville-gap.fr/wp-content/uploads/2025/01/D2025-03-137-Solution-de-prise-de-RV-en-ligne-et-gestion-de-file-dattente.pdf
- https://www.francebleu.fr/auvergne-rhone-alpes/puy-de-dome-63/incident-sur-le-logiciel-synbird-des-donnees-personnelles-potentiellement-visees-dans-l-agglo-de-clermont-ferrand-7162778
- https://github.com/alextselegidis/easyappointments/security
- https://github.com/LibreBooking/librebooking/security/advisories/GHSA-mvjx-72w3-wqhp
- https://github.com/calcom/cal.diy
- https://github.com/nextcloud/calendar
- https://github.com/suitenumerique/calendars
- https://support.duonet.fr/hc/fr/articles/360000952238-Rendez-vous-inscription

**Construction (frameworks, base de données, système)**
- https://github.com/django/django/blob/main/docs/internals/release-process.txt
- https://github.com/django/django/blob/main/docs/releases/6.2.txt
- https://docs.djangoproject.com/en/6.1/ref/contrib/postgres/constraints/
- https://raw.githubusercontent.com/symfony/symfony/7.4/src/Symfony/Component/HttpKernel/Kernel.php
- https://symfony.com/releases/7.4
- https://symfony.com/doc/7.4/scheduler.html
- https://www.doctrine-project.org/projects/doctrine-orm/en/2.20/reference/transactions-and-concurrency.html
- https://packagist.org/packages/easycorp/easyadmin-bundle
- https://www.php.net/supported-versions.php
- https://devguide.python.org/versions/
- https://raw.githubusercontent.com/endoflife-date/endoflife.date/master/products/debian.md
- https://raw.githubusercontent.com/endoflife-date/endoflife.date/master/products/postgresql.md
- https://guides.rubyonrails.org/maintenance_policy.html
- https://github.com/laravel/docs/blob/13.x/releases.md
- https://dotnet.microsoft.com/en-us/platform/support/policy/dotnet-core
- https://github.com/nodejs/Release

**Réglementaire, sécurité, identité, messagerie**
- https://cyber.gouv.fr/le-referentiel-general-de-securite-rgs
- https://github.com/betagouv/mon-service-securise
- https://github.com/betagouv/mon-service-securise/blob/master/svelte/lib/niveauxDeSecurite/donneesNiveauxDeSecurite.ts
- https://github.com/betagouv/mon-service-securise/blob/master/src/modeles/etapes/decision.ts
- https://github.com/DISIC/design.numerique.gouv.fr/blob/master/content/articles/2026-03-02-rgaa5.md
- https://www.banquedesterritoires.fr/accessibilite-web-larcom-pourra-imposer-des-sanctions-allant-jusqua-50000-euros
- https://github.com/GouvernementFR/dsfr
- https://github.com/numerique-gouv/proconnect-documentation/blob/main/doc_fs/eligibilite_installation.md
- https://github.com/numerique-gouv/proconnect-documentation/blob/main/resources/claim_amr.md
- https://www.cnil.fr/fr/liste-traitements-aipd-requise
- https://github.com/altcha-org/altcha
- https://github.com/tiagozip/cap
- https://support.google.com/mail/answer/81126
- https://blog.landot-avocats.net/2026/04/01/marches-publics-relevement-du-seuil-de-dispense-de-procedure-a-60-000-e-des-aujourdhui/
- https://www.economie.gouv.fr/daj/nouvelle-fiche-technique-sur-la-mise-en-oeuvre-de-larticle-31-de-la-loi-du-21-mai-2024-visant-securiser-et-reguler-lespace-numerique-associee-des
- https://acteurspublics.fr/ressource/le-manifeste-des-structures-de-mutualisation-pour-un-numerique-engage-et-mutualise/