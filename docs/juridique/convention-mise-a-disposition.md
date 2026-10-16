# Convention de licence d'utilisation, d'hébergement et de reprise du logiciel PRJ-RESCO

Entre [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ] et [NOM Prénom DE L'AUTEUR]

Version 1.0 du 16 octobre 2026 (texte final proposé à la signature). Fichier : `docs/juridique/convention-mise-a-disposition.md`.

> **TEXTE À FAIRE RELIRE AVANT SIGNATURE.** Ce texte a été rédigé avec l'aide d'un outil d'IA. Ce n'est **pas** un avis juridique. Il doit être relu et validé par le **service juridique de [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ]**, avec la DRH, le RSSI et le délégué à la protection des données (DPO), et, idéalement, par un **conseil de l'auteur** [NOM Prénom DE L'AUTEUR] avant toute signature. Les « Notes à l'attention du service juridique » en fin de document signalent les points incertains et sont **à retirer du texte signé**. Les éléments entre crochets en majuscules sont des **champs à remplir** (liste en annexe 6). Les cases à cocher (☐) sont des choix à faire avant signature. Guide de signature et ordre des étapes : `docs/juridique/README.md`.

---

## Entre les soussignés

Vu la délibération n° [IDENTIFIANT DE LA DÉLIBÉRATION OU DE LA DÉCISION AUTORISANT LA SIGNATURE], exécutoire le [DATE], qui approuve la présente convention, en constate l'intérêt général et autorise sa signature,[^1]

**[DÉNOMINATION EXACTE DE LA COLLECTIVITÉ]**, [FORME JURIDIQUE], dont le siège est à [ADRESSE DE LA COLLECTIVITÉ], représentée par [NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ],

ci-après « **la Collectivité** » (si l'employeur de l'Auteur est une autre personne publique, [EMPLOYEUR DE L'AUTEUR SI DIFFÉRENT DE L'EXPLOITANT DU CONSERVATOIRE], elle est aussi partie à la Convention, la signe, et « la Collectivité » les désigne ensemble),

et

**[NOM Prénom DE L'AUTEUR]**, demeurant [ADRESSE DE L'AUTEUR], agissant **à titre personnel**, également agent contractuel de la Collectivité en qualité de [INTITULÉ DU POSTE ET RÉFÉRENCE DU CONTRAT DE L'AUTEUR],

ci-après « **l'Auteur** »,

ensemble « **les Parties** ».

## Préambule

Le Conservatoire de Montluçon, exploité par la Collectivité, a besoin d'un outil de réservation en ligne de rendez-vous ponctuels d'accompagnement musical (environ 20 agents, environ 2 000 réservations par an, données de mineurs). L'Auteur a conçu et développé de **sa propre initiative**, sans commande ni instruction, avec l'aide d'outils d'intelligence artificielle, le logiciel **PRJ-RESCO**. La Collectivité, informée le [DATE DE PREMIÈRE INFORMATION DE LA COLLECTIVITÉ], a exprimé son intérêt pour l'utiliser gratuitement (voir l'article 3).

La Collectivité dispose d'un budget nul pour cet outil. Elle souhaite l'héberger à la DSI, l'utiliser gratuitement et durablement, et pouvoir le faire maintenir par un tiers, sans en devenir propriétaire. Les Parties conviennent de ce qui suit.

---

## Titre 1 - Objet et pièces

### Article 1 - Objet

La Convention fixe les conditions dans lesquelles l'Auteur met le logiciel PRJ-RESCO à la disposition de la Collectivité par une licence d'utilisation gratuite, et dans lesquelles celle-ci l'héberge, l'exploite et l'utilise. Elle règle : la titularité des droits ; l'hébergement et l'exploitation par la DSI ; la protection des données personnelles ; la sécurité ; la continuité du service en cas d'indisponibilité de l'Auteur ; la déontologie ; la durée et la fin. Les mots définis dans la licence (Logiciel, Documentation, Version, Données, Bénéficiaires, Composants tiers) ont le même sens ici.

### Article 2 - Pièces contractuelles

La Convention comprend les pièces suivantes. En cas de contradiction, l'ordre de priorité est : 1) l'annexe 3 pour le traitement des données personnelles, quand elle est activée ; 2) la licence (annexe 1) pour l'étendue des droits d'utilisation, et son article 13 pour le support ; 3) la Convention ; 4) les autres annexes.

| Annexe | Contenu |
|---|---|
| 1 | Licence d'utilisation gratuite du logiciel PRJ-RESCO (fichier `LICENSE`, `LicenseRef-Resco-Usage-Collectivite`) |
| 2 | Déclaration de l'Auteur (A), attestations de faits de l'autorité hiérarchique et de la DRH (B), désignation de l'interlocuteur de la Collectivité (C) ; annexe 2 bis : relevé des périodes de développement et dossier de preuve |
| 3 | Modèle de clause de sous-traitance de l'article 28 du RGPD (à joindre à un avenant, selon l'article 14) |
| 4 | Modèle de bordereau de remise d'une version |
| 5 | Composants tiers : fichier `THIRD-PARTY-NOTICES.md` à jour |
| 6 | Champs à remplir et valeurs par défaut |
| 7 | Protocole de remise provisoire, à signer avant toute remise du code |

---

## Titre 2 - Titularité des droits et déclarations

### Article 3 - Déclarations de l'Auteur

L'Auteur déclare et atteste sur l'honneur, **de bonne foi et à sa connaissance**, et reprend ces déclarations dans l'annexe 2. Une erreur involontaire n'entraîne aucune sanction contractuelle et donne lieu à régularisation par avenant (article 4.4).

- a) **Hors fonctions.** La conception et le développement de logiciels ne font pas partie des missions de son poste ni de son contrat (fiche de poste, contrat, lettre de mission).
- b) **Hors instructions.** Il n'a reçu aucune instruction, mission, commande ni demande (écrite ou verbale) de développer PRJ-RESCO ou un outil équivalent. Le fait que le besoin ait été constaté par le Conservatoire n'est pas une instruction. La Collectivité (Conservatoire, DSI, RSSI, DPO) en a été informée pour la première fois le [DATE DE PREMIÈRE INFORMATION DE LA COLLECTIVITÉ] ; les échanges postérieurs sont listés en annexe 2 bis et n'ont constitué ni commande ni instruction.
- c) **Hors temps de service.** Les périodes de travail sur le Logiciel, depuis le [DATE DE DÉBUT DU DÉVELOPPEMENT], figurent dans le relevé de l'annexe 2 bis. Elles se situent en dehors des heures de service de l'Auteur ([QUOTITÉ ET HORAIRES DE TRAVAIL DE L'AUTEUR]), ou pendant des jours de congé, de repos ou de non-travail listés dans ce relevé. Les dates de commit de l'historique du dépôt n'ont qu'une valeur d'indice, car elles sont modifiables ; la preuve repose sur le relevé, les pièces de l'annexe 2 bis et, le cas échéant, un horodatage par un tiers. Les parties rappellent que le critère légal n'est pas le temps de travail mais l'exercice des fonctions ou les instructions de l'employeur (article L113-9 du code de la propriété intellectuelle).
- d) **Moyens propres.** Il a utilisé son matériel, ses comptes, sa connexion et ses abonnements personnels (y compris le service d'IA et le dépôt de code), et n'a utilisé ni matériel, ni réseau, ni licence, ni donnée personnelle, ni document non public de la Collectivité. Aucune donnée réelle de production n'a servi aux essais. Les seules informations relatives à la Collectivité qu'il a reprises (volumétrie approximative, contraintes d'hébergement) lui ont été communiquées aux dates et par les personnes listées en annexe 2 bis. À sa connaissance, aucune information confidentielle, nominative ou sensible de la Collectivité n'est reproduite dans le Logiciel ou la Documentation.
- e) **Contribution et outils d'IA.** Le code a été produit avec l'assistance d'outils d'IA générative. Sa contribution personnelle consiste en : [DESCRIPTION DE LA CONTRIBUTION DE L'AUTEUR : expression du besoin, spécifications, choix d'architecture, arbitrages, sélection, tests, validation]. Il a utilisé [OUTIL ET CONDITIONS À VÉRIFIER PAR L'AUTEUR : nom et version de l'outil, compte personnel, conditions d'utilisation à la date de l'utilisation, jointes à l'annexe 2], dont les conditions, qu'il a lues, indiquent que l'utilisateur détient les droits sur le résultat ; il n'en tire aucune garantie de non-contrefaçon. Il conserve, pour la durée de la licence, l'historique daté de ses spécifications, instructions à l'outil, arbitrages et validations ; il en remet des extraits en cas de contestation de sa contribution, sans ouvrir ses comptes personnels.[^2]
- f) **Seul auteur.** Aucune autre personne physique n'a écrit de code, de documentation ou de textes du Logiciel ; à défaut, la liste de ces personnes et les cessions ou licences écrites obtenues sont jointes à l'annexe 2.
- g) **Pas de droit de tiers connu.** Il n'a pas connaissance de droit d'un tiers sur le code original qui ferait obstacle à la licence. Il ne garantit pas l'absence de ressemblance avec du code tiers produit par un outil d'IA. Les Composants tiers sont inventoriés dans l'annexe 5.
- h) **Pas de verrou.** À sa connaissance, le Logiciel ne contient aucune clé d'activation, date d'expiration, télémétrie ni mécanisme de télécommande.
- i) **Engagement pour l'avenir.** Il ne travaillera sur le Logiciel qu'en dehors de son temps de service (article 6).

### Article 4 - Titularité : constat et stipulation

4.1. **Constat.** Les Parties constatent que le Logiciel n'a été ni commandé, ni financé, ni dirigé par la Collectivité et que, d'après les déclarations de l'article 3 et les pièces de l'annexe 2, il a été créé hors des fonctions de l'Auteur et hors de ses instructions. La Collectivité reconnaît que l'Auteur est titulaire des droits de propriété intellectuelle sur le Logiciel et la Documentation tels que définis dans la licence.

4.2. **Stipulation contraire.** À titre subsidiaire, et quelle que soit la qualification qui serait un jour retenue au regard de l'article L113-9 du code de la propriété intellectuelle (dont le dernier alinéa rend la règle applicable aux agents de l'État, des collectivités publiques et des établissements publics à caractère administratif, la Collectivité considérant qu'elle vise les agents contractuels comme les titulaires), la Collectivité stipule, par la délibération visée en tête qui constate l'intérêt général de la Convention, que les droits patrimoniaux sur le Logiciel et la Documentation, dans leur état à la date de signature, ne lui sont pas dévolus et demeurent à l'Auteur. Cette stipulation est **autonome** : elle ne dépend pas de l'exactitude de détail des déclarations de l'article 3.[^3]

4.3. **Évolutions futures.** Il en va de même des évolutions du Logiciel réalisées par l'Auteur après la signature (notamment la connexion à l'annuaire prévue à l'article 12, les mises à jour et les corrections), y compris lorsqu'elles répondent à un besoin exprimé par la Collectivité : une expression de besoin n'est pas une instruction (article 30). Pour les contributions des autres agents de la Collectivité et celles des prestataires, la licence (article 6) s'applique.

4.4. **Régularisation et sauvegarde.** Une inexactitude involontaire ou de détail de l'article 3 donne lieu à régularisation par avenant et reste sans effet sur la titularité. Seule une déclaration fausse faite sciemment sur un fait essentiel peut remettre en cause la stipulation de l'article 4.2, et alors pour la seule partie du Logiciel concernée. Pour toute partie dont une juridiction jugerait qu'elle a été créée dans l'exercice des fonctions de l'Auteur ou d'après les instructions de la Collectivité, et à laquelle la stipulation ne peut être opposée, la stipulation est réputée non écrite : la Collectivité y exerce les droits que la loi lui reconnaît, et la licence reste en vigueur pour le surplus.

4.5. **Non-contestation.** La Collectivité ne conteste pas cette titularité et n'invoque pas la qualité d'agent de l'Auteur pour revendiquer des droits, sous les réserves de l'article 2.5 de la licence (défense dans une procédure, demande d'avis de bonne foi). Les Modifications faites par la Collectivité ou ses prestataires relèvent de l'article 6 de la licence.

### Article 5 - Vérification des faits par l'employeur

5.1. Avant la signature, [NOM ET FONCTION DE L'AUTORITÉ HIÉRARCHIQUE DE L'AUTEUR] et [NOM ET COORDONNÉES DE LA DRH OU DU RÉFÉRENT DÉONTOLOGUE] **vérifient** les déclarations de l'article 3 sur pièces (annexe 2 bis) et **attestent des faits** dans l'annexe 2 (partie B), en cochant chaque point exact et en indiquant leurs réserves : le développement n'entre pas dans les fonctions de l'Auteur ; la Collectivité n'a donné aucune instruction ; aucun moyen de la Collectivité n'a été employé ; la situation de cumul d'activités a été examinée (article 29) ; la mesure de déport de l'article 28 est en place. Cette attestation porte sur des faits : elle ne tient pas lieu de décision de la Collectivité et ne contient aucune renonciation, qui relève de la seule délibération (article 4.2).

5.2. Cette attestation est la condition préalable à l'hébergement du Logiciel par la DSI et à son homologation. À défaut d'attestation ou en cas de réserves portant sur l'un de ces points, les Parties ne signent pas la Convention en l'état.[^4]

### Article 6 - Travail et échanges de l'Auteur sur le Logiciel en temps de service

6.1. Les Parties s'interdisent de confier à l'Auteur un travail sur le Logiciel pendant son temps de service, sauf avenant écrit qui en règle d'abord le régime des droits sur la contribution, ses effets sur l'article L113-9 et le contrôle déontologique. Les tâches que l'Auteur accomplirait **en tant qu'agent** autour du Logiciel (par exemple la saisie de paramètres) relèvent de ses fonctions et ne confèrent à la Collectivité aucun droit sur le Logiciel d'origine, sauf stipulation écrite d'un avenant conforme au présent article.

6.2. Les échanges entre l'Auteur et la Collectivité relatifs au Logiciel (réunions, réponses au RSSI, au DPO ou à la DSI, séance de passation, point annuel, diagnostic) ont lieu en dehors du temps de service de l'Auteur. Lorsque la Collectivité en demande la tenue pendant ce temps, elle l'autorise par écrit au préalable, soit au titre d'une absence, d'un congé ou d'une récupération pris à la demande de l'Auteur, soit par avenant pour le seul transfert de connaissances (article 25.3). Ces échanges n'entrent pas dans l'exercice de ses fonctions et ne lui confèrent aucun droit supplémentaire ni aucune obligation de service.

### Article 7 - Licence

L'Auteur concède à la Collectivité la licence figurant en annexe 1. Elle est **gratuite**, non exclusive, accordée pour la durée de protection des droits, irrévocable sauf manquement grave non réparé dans les conditions de son article 15. Elle **ne transfère aucun droit de propriété**. Elle prévoit notamment : l'hébergement par la DSI ; la reproduction pour sauvegarde et recette ; la modification et la maintenance par la Collectivité ou un tiers, **y compris si l'Auteur n'est plus disponible** ; la remise du code source à chaque Version. Elle interdit la revente, la sous-licence, la redistribution et la mise à disposition d'autres organismes sans accord écrit.

---

## Titre 3 - Hébergement et exploitation par la DSI

### Article 8 - Hébergement et livraison

8.1. La Collectivité héberge le Logiciel sur une machine virtuelle Debian 13 fournie par sa DSI, accessible depuis Internet, avec une instance de production et, de préférence, une instance de recette sur une machine séparée. [LIEU ET NOM DE L'HÉBERGEMENT : à confirmer par la DSI, avec indication du pays de localisation des données.]

8.2. La **DSI seule** installe et met à jour le Logiciel en production, à partir de l'**archive de livraison** (`resco-<version>.tar.gz`), en suivant les guides d'installation et de mise à jour du dépôt (`docs/exploitation/`), d'abord en recette, puis en production. Elle ne recompile rien sur le serveur et n'installe pas de composant hors de l'archive. L'Auteur n'installe, ne configure ni n'administre aucune instance de production ; il peut aider à la recette sur des données fictives.

8.3. La DSI n'installe une Version que si : a) l'archive du code source correspondante est déposée dans le dépôt de la Collectivité (article 22.2) avec le bordereau signé ; b) les empreintes (`SHA256SUMS`) de l'archive de livraison ont été vérifiées et ont été transmises par un canal distinct de celui de l'archive (par exemple le dépôt de la Collectivité et un courrier électronique), une signature numérique vérifiable pouvant s'y ajouter ; c) la DSI ou le mainteneur désigné (article 24.2) a reconstruit l'archive de livraison à partir de l'archive source, dans son propre environnement, et a obtenu un résultat identique ou dont les différences sont expliquées (ligne correspondante du bordereau).[^5]

### Article 9 - Répartition des tâches

| Tâche | Qui | Précision |
|---|---|---|
| Machine virtuelle, système Debian et correctifs de sécurité, PostgreSQL, nginx, certificats TLS, DNS | **DSI** | Selon ses pratiques habituelles |
| Chiffrement du disque et du stockage des sauvegardes, pare-feu, filtrage d'adresses, WAF ou équivalent | **DSI** | À décider avec le RSSI (`docs/securite/mesures.md`, §5 et §6) |
| Relais de messagerie (SMTP), réputation d'envoi (SPF, DKIM, DMARC) | **DSI** | |
| Installation, mise à jour et retour arrière du Logiciel en production (`deploy/install.sh`, `upgrade.sh`, `rollback.sh`) | **DSI seule** | Après recette validée par l'administrateur fonctionnel (article 8.2) |
| Sauvegardes (horaires, quotidiennes), copie externe chiffrée, **test de restauration** | **DSI** | Durées de conservation validées par le DPO |
| Supervision (`/sante`, disque, certificats, journaux d'erreurs), alertes | **DSI** | Voir `docs/exploitation/supervision.md` |
| Premier niveau d'assistance aux agents | **Collectivité** (administrateur fonctionnel) | |
| Administration fonctionnelle : comptes, droits, listes, paramètres, textes d'information, demandes des personnes concernées | **Collectivité** : [NOM ET FONCTION DE L'ADMINISTRATEUR FONCTIONNEL ET DE SON SUPPLÉANT] | **Jamais l'Auteur** (article 30) |
| Registre des traitements, information des personnes, durées de conservation, violations de données | **Collectivité** (DPO : [NOM ET COORDONNÉES DU DPO]) | |
| Homologation de sécurité | **Collectivité** (RSSI : [NOM ET COORDONNÉES DU RSSI]) | Articles 18 et 19 |
| Mises à jour régulières des bibliothèques, validation par les tests automatiques, correction des vulnérabilités, passage à Django 6.2 LTS (entre avril 2027 et avril 2028, selon `docs/cadrage/03-architecture.md`), tests de restauration, dépôt des Versions | **Mainteneur désigné** (article 24.2) | Agent de la DSI ou prestataire sous contrat conforme à l'article 4.2 de la licence |
| Dépôt des Versions dans le dépôt de la Collectivité et bordereau | **DSI** | Article 22 |
| Production de Versions, de correctifs, d'évolutions (dont la connexion à l'annuaire), documentation | **Auteur, sans obligation** | « Au mieux », hors temps de service, sans délai (article 26) |

Les interventions de l'Auteur sont des **intentions** : engagements de moyens, « au mieux », **hors temps de service**, sans obligation de résultat ni de délai, sans astreinte, comme le prévoit l'article 13 de la licence. La Collectivité ne fonde son plan de continuité, son analyse de risques ni son homologation sur aucun engagement de l'Auteur, et ne lui adresse aucune demande à échéance.[^6]

### Article 10 - Accès de l'Auteur à la production

L'Auteur n'a **pas d'accès** à la production ni aux sauvegardes. Pour un diagnostic, la DSI peut ouvrir un accès ponctuel à un environnement de recette ou à un extrait sans donnée personnelle, sur demande écrite, limité à l'objet de la demande, tracé et supervisé. Les conditions de l'article 14 s'appliquent à tout accès à des Données de production.

### Article 11 - Disponibilité

Aucun niveau de service n'est garanti par l'Auteur. La Collectivité prévoit dans son plan de continuité un mode dégradé (par exemple prise de rendez-vous par téléphone) pour les périodes d'indisponibilité. La disponibilité de l'hébergement relève de la DSI.

### Article 12 - Connexion des agents à l'annuaire (LDAP)

12.1. **Fonction facultative et d'initiative de l'Auteur.** L'Auteur, de sa propre initiative et en dehors de son temps de service, étudie une fonction de connexion des agents par l'annuaire de la Collectivité (LDAP ou protocole fédéré). Cette étude n'est l'objet d'aucune commande ni instruction de la Collectivité, n'a pas de calendrier imposé et ne crée aucune obligation : elle n'est ni une condition de la Convention, ni de l'hébergement, ni de l'homologation. L'Auteur la développe et la teste sur un annuaire de test qu'il installe lui-même avec des comptes fictifs ; la Collectivité ne lui fournit ni cahier des charges, ni compte, ni accès à l'annuaire réel. La Collectivité peut aussi faire développer cette fonction par la DSI ou un tiers (licence, article 4.1 e) ; les droits sur cette contribution suivent alors l'article 6 de la licence.[^7]

12.2. **Sécurité de la connexion.** La fonction privilégie une **authentification déléguée** (OIDC, SAML ou CAS) auprès du fournisseur d'identité de la Collectivité, afin que l'application ne reçoive jamais le mot de passe de l'annuaire. Une liaison LDAP directe n'est mise en service qu'après homologation et à ces conditions : LDAPS ou StartTLS avec vérification du certificat ; flux limité à l'adresse de l'application ; compte de service en lecture seule, limité à l'unité d'organisation ou aux groupes nécessaires ; aucune conservation ni journalisation du mot de passe ; double authentification maintenue (EF-10) ; verrouillage et limitation de débit ; correspondance entre groupes de l'annuaire et rôles de l'application validée par le RSSI ; test d'intrusion spécifique de ce chemin d'authentification (article 19 b).

12.3. **Rôle de la DSI.** Elle intervient uniquement en aval, comme pour toute Version : fournir un annuaire d'essai pour la recette, recetter la Version remise, configurer (compte de service, correspondance groupes/rôles, secret conservé dans le fichier de configuration à accès restreint et renouvelé), puis mettre en production. Ses retours sont des constats de recette, non des instructions de développement. Si la DSI veut spécifier ou financer ce module, il fait l'objet d'un contrat distinct (article 31) ou d'un développement par ses propres agents, non d'un travail de l'Auteur.

12.4. **Données de l'annuaire.** L'identifiant, le nom, l'adresse électronique et l'appartenance à des groupes sont des données personnelles des agents : la Collectivité met à jour son registre des traitements avant la mise en service.

12.5. **Responsabilité.** L'Auteur ne répond ni de la correspondance entre groupes et rôles, ni des paramètres de l'annuaire, ni du compte de service, ni des conséquences d'une compromission de l'annuaire ou de la configuration de la Collectivité.

---

## Titre 4 - Données personnelles

### Article 13 - Rôles

13.1. La Collectivité est **responsable de traitement** (articles 4, point 7, et 24 du RGPD) pour l'ensemble des Données de l'application. Elle détermine les finalités et les durées de conservation. L'Auteur ne détermine ni les finalités ni les moyens du traitement.

13.2. La DSI héberge les Données : elle agit comme **service de la Collectivité** (ou comme service commun lié à elle par convention). Si elle appartient à une autre personne morale (par exemple une communauté ou un syndicat), un acte de sous-traitance ou de mise à disposition de service distinct de la présente Convention est nécessaire, et la Collectivité le fait établir avant la remise du code pour la recette. Cette convention reprend les clauses de l'article 4.2 de la licence (confidentialité, usage limité, restitution).

13.3. L'Auteur **n'est pas, par défaut, destinataire ni sous-traitant** : il n'accède pas aux Données (article 10).

### Article 14 - Accès de l'Auteur aux données de production

14.1. **Régime par défaut : aucun accès (régime A).** L'Auteur n'accède à aucune Donnée de production. Les diagnostics se font sur des données d'essai ou anonymisées ; en cas de besoin, un agent de la DSI exécute les commandes et lui transmet des extraits sans donnée personnelle. Quel que soit le régime : aucune Donnée de production n'est transmise à un outil d'IA externe ni copiée sur un poste personnel ; les essais utilisent des données fictives.

14.2. **Tout autre régime exige un avenant préalable**, signé après avis du DPO et du RSSI, qui qualifie le rôle de l'Auteur (sous-traitant au sens de l'article 28 du RGPD, ou agent sous l'autorité du responsable de traitement) et fixe les garanties. L'annexe 3 est le modèle de clause si l'Auteur est sous-traitant. L'Auteur n'est jamais tenu d'accéder aux Données de production et peut refuser sans motif ; il ne peut être requis, en qualité d'agent, d'intervenir sur le Logiciel.[^8]

### Article 15 - Conception et conformité

15.1. L'Auteur fournit les éléments techniques qui aident la Collectivité à respecter le RGPD : modèle de fiche du registre (`docs/securite/registre-rgpd.md`), minimisation des champs, durées de conservation réglables (12 mois par défaut, à valider par le DPO), purge automatique, commande d'effacement individuel, export complet, historique des modifications.

15.2. La Collectivité (DPO) valide le registre, décide de l'analyse d'impact (données de mineurs), rédige les mentions d'information, traite les demandes des personnes et fixe les durées de conservation, y compris celles des sauvegardes. L'Auteur ne garantit pas la conformité de l'usage de la Collectivité (article 12 de la licence) et apporte son assistance « au mieux ».

### Article 16 - Violations de données et incidents

La Collectivité et la DSI suivent la procédure `docs/exploitation/incident.md`. Elles informent l'Auteur de tout incident lié au Logiciel, sans donnée personnelle. L'Auteur informe la DSI et le RSSI dès qu'il en a connaissance effective et dans la mesure du possible de toute vulnérabilité ou faille qui pourrait entraîner une violation de données, afin que la Collectivité puisse respecter son obligation de notification (articles 33 et 34 du RGPD).

---

## Titre 5 - Sécurité

### Article 17 - Mesures et limites connues

17.1. Les mesures de sécurité sont décrites dans `docs/securite/mesures.md` (référentiel visé : OWASP ASVS niveau 2). **À la date de la Convention, elles n'ont fait l'objet d'aucun audit ni test d'intrusion**, et le code n'a pas été relu par un développeur indépendant. La section « Ce qui N'EST PAS fait » de ce document liste des limites connues.

17.2. La Collectivité en prend connaissance et les traite dans son homologation (accepter, corriger ou compenser) et dans les conditions de l'article 19. L'Auteur n'en garantit pas la résolution.

### Article 18 - Homologation

18.1. L'homologation de sécurité relève du RSSI et de l'autorité de la Collectivité. L'Auteur fournit la documentation et répond à leurs questions (article 6.2).

18.2. L'Auteur **ne participe pas** à la décision d'homologation (article 28).

### Article 19 - Conditions préalables à la mise en production

La Collectivité n'ouvre le service au public qu'après constat écrit par [AUTORITÉ D'HOMOLOGATION] que les conditions suivantes sont remplies. Elles reprennent les conditions de la recommandation de l'étude de cadrage (`docs/cadrage/02-etude-options.md`, section 4.3).[^9]

- a) **Mainteneur nommé.** Désignation par décision de la Collectivité d'un mainteneur (agent de la DSI ou prestataire sous contrat conforme à l'article 4.2 de la licence) disposant d'un temps ou d'un budget annuel, qui a reconstruit la Version à partir de l'archive source et suivi une séance de passation.
- b) **Revue de sécurité indépendante** (test d'intrusion ou revue de code) : constats critiques et élevés corrigés ou formellement acceptés par l'autorité, y compris, si elle est activée, pour le chemin d'authentification de l'article 12.
- c) **Homologation** signée, mentionnant le risque résiduel.
- d) **Protection des données** : inscription au registre des traitements et décision écrite du DPO sur l'analyse d'impact.
- e) **Accessibilité** : audit, ou déclaration d'accessibilité indiquant l'état de non-conformité avec un plan d'action.
- f) **Assurance** : attestation de l'assureur de la Collectivité que le service, tel qu'exploité, est couvert, ou décision motivée de l'autorité d'accepter l'absence de couverture ; attestation de l'Auteur sur l'étendue de sa propre garantie.
- g) **Rôles** : déport (article 28), séparation des rôles (article 30) et délibération exécutoire (article 38) en place.

### Article 20 - Vulnérabilités et mises à jour

20.1. Le **mainteneur désigné** surveille les vulnérabilités des bibliothèques (`pip-audit` à chaque modification et chaque semaine, propositions automatiques de mise à jour testées par l'intégration continue) et livre les Versions de correction.

20.2. **Objectifs que la Collectivité se donne pour son mainteneur**, sans engagement de service ni pénalité : vulnérabilité critique ou exploitée : correctif proposé sous 5 jours ouvrés après sa connaissance ; vulnérabilité élevée : sous 15 jours ; autres : dans la prochaine Version régulière. L'Auteur contribue « au mieux » aux corrections, **sans délai garanti** ; ces objectifs ne sont ni une obligation de résultat de l'Auteur, ni un fondement de responsabilité à son encontre.

20.3. En cas de risque grave non corrigé, la Collectivité peut appliquer elle-même ou faire appliquer un correctif ou mettre le service en mode dégradé (article 11).

### Article 21 - Audits et tests d'intrusion

La Collectivité peut faire auditer le Logiciel (sécurité, accessibilité, protection des données) et faire réaliser des tests d'intrusion. Les rapports sont confidentiels. Elle en communique à l'Auteur les constats utiles à la correction, dans la limite de ce qui ne compromet pas sa sécurité.

---

## Titre 6 - Continuité et pérennité

### Article 22 - Remise du code source à chaque Version

22.1. À **chaque Version** installée ou destinée à l'être, l'Auteur remet à la DSI : l'archive de livraison, l'**archive du code source complet** (`resco-<version>-source.tar.gz`), les empreintes (`SHA256SUMS`), le journal des versions (`CHANGELOG.md`), la Documentation à jour et `THIRD-PARTY-NOTICES.md`. L'archive de livraison contient notamment `LICENSE`, `THIRD-PARTY-NOTICES.md` et `docs/juridique`.

22.2. La DSI dépose ces éléments dans un **dépôt contrôlé par la Collectivité** : [DÉPÔT DE LA COLLECTIVITÉ : adresse et nom], à accès restreint à des personnes nommées, sauvegardé, et en tient le bordereau (annexe 4). Ce dépôt, et non le dépôt de travail de l'Auteur, constitue la **copie de référence** de la Collectivité.

22.3. L'accès au code source est une obligation de la licence (article 5) ; il n'est pas conditionné au bon déroulement de la Convention.

### Article 23 - Documentation de reprise

L'Auteur s'efforce de tenir à jour, à chaque Version, la documentation qui permet à un développeur Python/Django qualifié de **reprendre le Logiciel sans lui** : guide de reprise (`docs/reprise-developpeur.md`), guides d'installation et d'exploitation, tests automatiques, journal des versions, décisions de conception dans les commentaires du code. Cette obligation est de moyens.

### Article 24 - Reprise par un tiers et mainteneur désigné

24.1. La Collectivité peut à tout moment faire maintenir, modifier et héberger le Logiciel par la DSI ou un prestataire (article 4.1 f de la licence), dans le respect de l'article 4.2 de la licence (contrat, confidentialité, restitution). L'information de l'Auteur est faite dans les 30 jours.

24.2. **Mainteneur désigné** : [NOM ET FONCTION DU MAINTENEUR DÉSIGNÉ], désigné par décision de la Collectivité (article 19 a). Le risque « Auteur unique, non développeur » est traité par cette désignation, et non accepté par défaut. Aucun suppléant de l'Auteur n'est identifié à ce jour : [NOM D'UNE PERSONNE DE CONFIANCE ÉVENTUELLE, OU « AUCUN »].

24.3. À la demande de la Collectivité, l'Auteur assure « au mieux » **une séance de passation** avec le mainteneur, sans rémunération (article 6.2).

24.4. Les Modifications du repreneur relèvent de l'article 6 de la licence.

### Article 25 - Indisponibilité de l'Auteur et fin de son contrat de travail

25.1. L'Auteur est **indisponible** si : il le déclare par écrit ; il ne répond pas dans les 30 jours à une demande écrite adressée à [ADRESSE ÉLECTRONIQUE DE L'AUTEUR] (10 jours pour un risque de sécurité) ; il décède ou se trouve durablement empêché ; son contrat de travail avec la Collectivité prend fin, pour quelque cause que ce soit.

25.2. En ce cas, la Collectivité n'a **aucune formalité supplémentaire** à accomplir : elle peut modifier et faire maintenir le Logiciel (licence, article 4.1 f). La licence engage les héritiers et ayants droit de l'Auteur (licence, article 16.2).

25.3. **Passation en fin de contrat.** Dès que la fin de son contrat est connue, et si possible au plus tard 3 mois avant celle-ci, l'Auteur remet une Version finale à jour, met à jour la documentation de reprise et assure une passation avec le mainteneur désigné. Cet engagement est **ferme**. La passation peut se faire sur le temps de service par avenant écrit conforme à l'article 6, pour le seul transfert de connaissances, sans droit nouveau pour l'Auteur.[^10]

### Article 26 - Cessation des engagements de l'Auteur

26.1. L'Auteur peut cesser ses engagements « au mieux » des articles 9, 20, 23, 24.3 et 36 avec un **préavis de 6 mois**, sans effet sur la licence. Pendant ce préavis, il s'efforce de remettre la dernière Version, le code source et la Documentation.

26.2. La Collectivité peut mettre fin à la Convention à tout moment avec un préavis de 3 mois, ou plus tôt si elle cesse d'utiliser le Logiciel. La licence n'est pas affectée (article 34.2).

26.3. L'Auteur ne résilie la Convention en cours de période que pour manquement grave de la Collectivité, dans les conditions de l'article 15.3 de la licence.

---

## Titre 7 - Déontologie

### Article 27 - Gratuité et absence de rémunération

27.1. L'Auteur ne perçoit **aucune rémunération, indemnité, prime, avantage en nature ni remboursement de frais** de la Collectivité à raison du Logiciel, de la licence ou de la Convention. Il ne facture rien.

27.2. Aucune promesse d'emploi, d'avancement, de régime indemnitaire ou d'avantage de carrière n'est liée à la Convention. La rémunération statutaire ou contractuelle de l'Auteur pour ses fonctions est sans lien avec elle.

### Article 28 - Prévention des conflits d'intérêts et déport

28.1. L'Auteur a un **intérêt** dans le Logiciel qu'il fournit à son employeur. Il le déclare par écrit à son autorité hiérarchique. Il **ne participe pas** (préparation, rédaction, relecture, instruction, validation, décision, avis, signature) : à la décision de la Collectivité d'adopter, de conserver ou d'abandonner le Logiciel ; à la signature de la Convention pour la Collectivité ; à l'homologation ; à toute décision, document de budget ou de commande publique relatif au Logiciel ou à sa maintenance ; à l'évaluation de son propre travail sur le Logiciel.[^11]

28.2. La Collectivité désigne [NOM ET FONCTION DE LA PERSONNE QUI TRAITE LES DÉCISIONS RELATIVES AU LOGICIEL EN LIEU ET PLACE DE L'AUTEUR], autre que l'Auteur, pour ces décisions, et formalise le déport par une décision écrite de l'autorité hiérarchique ☐ jointe à l'annexe 2. Avant la délibération, cette personne réexamine le besoin et l'étude des options, en rend compte à l'autorité, qui motive son choix.

28.3. **Actes antérieurs.** Les documents de cadrage et demandes préparés avant la signature (étude des options, demande à la DSI) sont repris à son compte, après examen, par la personne désignée à l'article 28.2 avant la décision de l'autorité. À compter de la désignation, l'Auteur n'adresse plus aucun document de décision à la DSI, au RSSI ou au DPO.

### Article 29 - Cumul d'activités

29.1. L'activité de l'Auteur sur le Logiciel est **gratuite**. Qu'elle relève ou non de la production d'une œuvre de l'esprit au sens de l'article L123-2 du code général de la fonction publique, l'Auteur l'a **déclarée par écrit** à son autorité hiérarchique, et la Collectivité en a pris acte. Cocher :[^12]

- ☐ L'Auteur a déclaré cette activité à son autorité hiérarchique le [DATE DE LA DÉCLARATION DE CUMUL], et la Collectivité en a pris acte, après avis du référent déontologue joint à l'annexe 2.
- ☐ L'Auteur a obtenu l'autorisation de cumul le [DATE DE LA DÉCLARATION DE CUMUL] (autorisation exigée par sa situation d'emploi).

29.2. Si l'Auteur envisageait une activité **rémunérée** liée au Logiciel (licence payante à d'autres organismes, conseil, prestation, formation), il s'engage à en informer préalablement sa hiérarchie et à obtenir les autorisations requises avant de la commencer. La Convention ne l'y autorise pas. Il informe la Collectivité dans les 30 jours de toute licence consentie à un autre organisme public (nom, date).

### Article 30 - Séparation des rôles

30.1. L'Auteur n'est titulaire d'**aucun rôle d'administration de l'application en production** (compte Administrateur, accès aux sauvegardes, aux journaux ou à la base de données) et n'est pas l'interlocuteur de la DSI pour le Logiciel. L'administration fonctionnelle est confiée à [NOM ET FONCTION DE L'ADMINISTRATEUR FONCTIONNEL ET DE SON SUPPLÉANT], désignés avant la signature. L'Auteur peut intervenir en recette sur des données fictives. Si l'Auteur est aujourd'hui le seul administrateur, son remplacement est une condition de l'article 19.

30.2. Toute demande de la Collectivité relative au Logiciel (évolution, correction, information, intervention) est adressée à l'Auteur en sa seule qualité de titulaire des droits ; elle n'est ni un ordre ni une instruction hiérarchique au sens de l'article L113-9 du code de la propriété intellectuelle. L'Auteur est libre de l'accepter ou de la refuser et de n'y répondre qu'en dehors de son temps de service. Le refus ou l'absence de réponse ne peut lui être reproché dans son évaluation, son régime indemnitaire ni le renouvellement de son contrat. Cette qualité ne donne à l'Auteur aucun droit supplémentaire sur le Logiciel.

### Article 31 - Maintenance payante éventuelle

31.1. La Convention et la licence sont **gratuites**. Elles ne créent **aucun contrat à titre onéreux**. Aucune obligation d'une Partie n'est la contrepartie d'une obligation de l'autre au sens de l'article L1111-1 du code de la commande publique : le dépôt des Versions, le bordereau, le suivi annuel et les conditions d'exercice de la licence sont des modalités de sécurité d'usage et de réversibilité de la Collectivité, non un prix. Les Parties n'entendent pas conclure une donation.

31.2. Si la Collectivité envisageait un jour une prestation **payante** (maintenance, évolutions, formation, hébergement, assistance), elle ferait l'objet d'un **contrat distinct**, soumis au code de la commande publique : un contrat conclu à titre onéreux avec un opérateur économique pour répondre à ses besoins est un marché public (article L1111-1), soumis aux principes de liberté d'accès, d'égalité de traitement et de transparence (article L3) et aux règles de publicité et de mise en concurrence selon les seuils en vigueur.[^13]

31.3. **Tant que l'Auteur est agent de la Collectivité**, il ne peut pas être le titulaire de ce contrat et s'abstient de tout acte relatif à son attribution ou à son exécution, dans les conditions prévues par la loi et ses obligations déontologiques. Après la fin de ses fonctions, sa candidature éventuelle serait examinée au regard des règles de déontologie applicables, après avis du service juridique et, s'il y a lieu, du référent déontologue.

31.4. La licence gratuite **ne confère à l'Auteur aucune exclusivité, aucune priorité ni aucun avantage** dans une procédure de commande publique, et la Collectivité reste libre de confier la maintenance à tout prestataire. Les spécifications d'un futur marché ne sont pas rédigées pour favoriser l'Auteur. Le code source et la Documentation peuvent être communiqués, sous engagement de confidentialité, à tous les candidats (licence, article 4.1 i).

31.5. La gratuité de la licence n'est conditionnée à aucune commande future : il n'y a pas de logique « gratuit maintenant, payant ensuite ».

---

## Titre 8 - Responsabilité et confidentialité

### Article 32 - Responsabilité

32.1. Les articles 12 et 13 de la licence s'appliquent : fourniture en l'état, absence de garantie, responsabilité de l'Auteur limitée aux dommages directs et prévisibles résultant de sa faute prouvée et plafonnée à [PLAFOND DE RESPONSABILITÉ], sauf dol, faute lourde, dommage corporel ou toute responsabilité que la loi interdit de limiter ; garantie de la Collectivité contre les réclamations de tiers (licence, article 12.6).

32.2. Chaque Partie répond de ses propres tâches (article 9). L'Auteur ne répond pas des défaillances de l'hébergement, des sauvegardes, de la messagerie ou de la configuration, qui relèvent de la DSI. La Collectivité reste responsable de ses traitements de Données et de l'usage du Logiciel par ses agents.

32.3. L'Auteur vérifie auprès de son assureur si son assurance de responsabilité civile couvre cette activité ; la Collectivité vérifie la couverture de son propre contrat pour l'usage du Logiciel (article 19 f). [VÉRIFICATION D'ASSURANCE À FAIRE PAR CHACUNE DES PARTIES : résultat et date.]

### Article 33 - Confidentialité

33.1. Le code source et la Documentation technique sont confidentiels (article 5.3 de la licence).

33.2. L'Auteur respecte la **discrétion professionnelle** (article L121-7 du code général de la fonction publique) et la confidentialité de toute information non publique de la Collectivité à laquelle il a accès en qualité d'agent. Il ne les utilise pas dans son activité d'Auteur.

33.3. Ces obligations survivent à la fin de la Convention.

---

## Titre 9 - Durée, fin et différends

### Article 34 - Durée

34.1. La Convention prend effet à la date prévue à l'article 38, pour **3 ans**, et se renouvelle par tacite reconduction pour des périodes d'**1 an**, sauf non-renouvellement notifié 6 mois avant l'échéance par l'une des Parties.

34.2. La **licence** a sa propre durée (article 3.4 de la licence) : la fin de la Convention n'entraîne pas la fin de la licence, sauf résiliation de celle-ci dans les conditions de son article 15.

34.3. La Convention est **indépendante du contrat de travail** de l'Auteur : sa fin, sa rupture, son non-renouvellement ou un litige à son sujet n'affectent ni la Convention ni la licence. L'Auteur ne peut s'en prévaloir pour obtenir une rémunération, un avantage de carrière ou une indemnité à raison du Logiciel. La Convention ne limite ni le pouvoir hiérarchique ou disciplinaire de la Collectivité, ni l'usage des déclarations de l'article 3 et de l'annexe 2 dans toute procédure.

34.4. **Survie.** Survivent à la fin de la Convention les articles 4, 14, 27 à 31, 33, 35 et 37.

### Article 35 - Fin et réversibilité

35.1. **Fin de la Convention seule.** Cessent les engagements « au mieux » de l'Auteur (article 26) ; l'Auteur remet, s'il le peut, la dernière Version, le code source et la Documentation à jour ; la licence se poursuit selon ses termes.

35.2. **Fin de la licence.** S'appliquent la période de transition de 6 mois et l'article 15.6 de la licence ; la DSI **exporte l'ensemble des Données** en format ouvert (CSV et JSON, sauvegarde PostgreSQL) ; la Collectivité conserve une copie scellée du code source (article 15.6 de la licence).

35.3. Les Données restent la propriété et sous la maîtrise de la Collectivité. L'Auteur n'en détient aucune copie. Leur archivage ou leur purge suit les décisions du DPO et la réglementation sur les archives publiques (accord de l'administration des archives pour toute élimination).[^14]

### Article 36 - Suivi annuel et modification

Les Parties font un point **annuel** en [MOIS DU POINT ANNUEL], hors temps de service de l'Auteur (article 6.2), avec la DSI, l'administrateur fonctionnel, le mainteneur désigné, le RSSI et le DPO : Versions livrées, vulnérabilités, risques, état du dépôt de la Collectivité, documentation, évolution des besoins. Toute modification de la Convention fait l'objet d'un avenant écrit signé des deux Parties.

### Article 37 - Droit applicable et différends

La Convention est régie par le **droit français**. Les Parties tentent de régler tout différend à l'amiable pendant 60 jours (licence, article 18.1). À défaut, les règles de l'article 18.3 de la licence s'appliquent : les Parties ne dérogent pas aux règles de compétence d'ordre public ; toute contestation sur l'application de l'article L113-9 du code de la propriété intellectuelle relève du tribunal judiciaire du siège de l'employeur de l'Auteur ; les actions civiles relatives à la propriété littéraire et artistique relèvent des tribunaux judiciaires désignés en application de l'article L331-1 du même code ; les autres différends relèvent de la juridiction compétente selon la nature du contrat, déterminée par le service juridique avant signature. La phase amiable ne fait obstacle ni aux référés ni aux mesures conservatoires. Aucune stipulation ne confère à la Collectivité un pouvoir de modification ou de résiliation unilatérale, ni ne permet de se prévaloir de la continuité du service public pour exiger des prestations de l'Auteur, dans la mesure permise par la loi.[^15]

### Article 38 - Entrée en vigueur : condition suspensive

La Convention et la licence ne prennent effet qu'à la date où la délibération visée en tête est devenue exécutoire et, au plus tôt, à la date de la dernière signature. **Jusqu'à cette date, aucun droit d'utilisation n'est concédé**, sauf la remise provisoire de l'article 39.

### Article 39 - Remise provisoire avant l'entrée en vigueur

Jusqu'à l'entrée en vigueur de la Convention, la remise du Logiciel à la DSI pour la recette et l'homologation est faite à titre précaire, révocable et pour ce seul objet, dans les conditions du protocole de l'annexe 7, qui est signé avant toute remise. Elle ne vaut ni licence, ni cession, ni droit d'usage en production. À défaut de signature de la Convention avant le [DATE LIMITE DE SIGNATURE DE LA CONVENTION], la Collectivité détruit toutes les copies et le certifie par écrit. Les Données de recette sont fictives.

### Article 40 - Dispositions finales

40.1. **Notifications** : par lettre recommandée avec accusé de réception ou par courrier électronique avec accusé de réception, aux adresses de l'article 17.5 de la licence.

40.2. **Divisibilité, absence de renonciation, langue** : articles 17.3, 17.4 et 17.6 de la licence.

40.3. **Compétence de la Collectivité** : l'autorité signataire agit en vertu de la délibération visée en tête ; sa déclaration ne s'y substitue pas.

---

## Signatures

Vu la délibération n° [IDENTIFIANT DE LA DÉLIBÉRATION OU DE LA DÉCISION AUTORISANT LA SIGNATURE], exécutoire le [DATE].

Fait à [LIEU DE SIGNATURE], le [DATE], en deux exemplaires originaux.

| Pour l'Auteur | Pour la Collectivité |
|---|---|
| [NOM Prénom DE L'AUTEUR] | [NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ] |
| Signature précédée de « Lu et approuvé » : | Signature et cachet : |

**Visas de validation** (chacun pour son périmètre ; ce ne sont pas de simples prises de connaissance) : ☐ Service juridique (qualification du contrat, délibération, article 11 de la licence sur les documents administratifs) ☐ DSI : [NOM ET COORDONNÉES DU RESPONSABLE DE LA DSI] ☐ RSSI ☐ DPO.

---

## Annexe 1 - Licence

Voir le fichier `LICENSE` à la racine du dépôt : « Licence d'utilisation gratuite du logiciel PRJ-RESCO » (`LicenseRef-Resco-Usage-Collectivite`), signée le même jour.

---

## Annexe 2 - Déclaration de l'Auteur et attestations

### Partie A - Déclaration sur l'honneur de l'Auteur

Je soussigné [NOM Prénom DE L'AUTEUR], agent contractuel de [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ] en qualité de [INTITULÉ DU POSTE ET RÉFÉRENCE DU CONTRAT DE L'AUTEUR], déclare sur l'honneur, de bonne foi et à ma connaissance (cocher) :

- ☐ le développement du logiciel PRJ-RESCO **ne relève pas de mes fonctions** (fiche de poste, contrat, lettre de mission) ;
- ☐ je n'ai reçu **aucune instruction, mission ni commande**, écrite ou verbale, pour le développer ; la Collectivité en a été informée pour la première fois le [DATE DE PREMIÈRE INFORMATION DE LA COLLECTIVITÉ] ;
- ☐ je l'ai développé **en dehors de mon temps de service** (horaires : [QUOTITÉ ET HORAIRES DE TRAVAIL DE L'AUTEUR]) ou pendant des jours de congé, de repos ou de non-travail, comme le montre le relevé de l'annexe 2 bis ;
- ☐ je n'ai utilisé **aucun moyen de la Collectivité** (matériel, réseau, logiciel, donnée personnelle, document non public) ; les seules informations reprises sont celles listées en annexe 2 bis ;
- ☐ je n'ai utilisé **aucune donnée réelle** de production pour mes essais ;
- ☐ les **outils d'IA** employés l'ont été sous mes comptes personnels, dans des conditions lues et jointes ci-après qui indiquent que l'utilisateur détient les droits sur le résultat : [OUTIL ET CONDITIONS À VÉRIFIER PAR L'AUTEUR] ;
- ☐ je décris ma contribution personnelle ainsi : [DESCRIPTION DE LA CONTRIBUTION DE L'AUTEUR] ;
- ☐ aucune autre personne physique n'a écrit de code, de documentation ou de textes du Logiciel (ou la liste est jointe) ;
- ☐ je n'ai connaissance d'aucun droit de tiers faisant obstacle à la licence ;
- ☐ je m'engage à ne travailler sur le Logiciel qu'en dehors de mon temps de service.

Fait à [LIEU DE SIGNATURE], le [DATE]. Signature :

### Partie B - Attestation de faits de l'autorité hiérarchique et de la DRH (contresignature)

Nous soussignés [NOM ET FONCTION DE L'AUTORITÉ HIÉRARCHIQUE DE L'AUTEUR] et [NOM ET COORDONNÉES DE LA DRH OU DU RÉFÉRENT DÉONTOLOGUE], après vérification sur pièces, attestons **des faits suivants** (cocher chaque point exact) :

- ☐ la fiche de poste et le contrat de l'Auteur ([INTITULÉ DU POSTE ET RÉFÉRENCE DU CONTRAT DE L'AUTEUR]) ne comportent **aucune mission de conception ou de développement de logiciel** ;
- ☐ la Collectivité n'a donné **aucune instruction, ordre, mission ni commande** relatifs au Logiciel, et en a été informée pour la première fois le [DATE DE PREMIÈRE INFORMATION DE LA COLLECTIVITÉ] ;
- ☐ aucun **moyen de la Collectivité** (matériel, réseau, logiciel, donnée) n'a été mis à disposition de l'Auteur pour le développer, à notre connaissance ;
- ☐ nous n'avons **aucun élément contraire** à la déclaration de la partie A (horaires, plannings, congés, connexions, productions) ;
- ☐ la **situation de cumul d'activités** a été examinée et l'article 29 est exact ;
- ☐ la **mesure de déport** de l'article 28 est formalisée par la décision du [DATE] ;
- ☐ nous avons pris connaissance de la licence et de la Convention.

Cette partie atteste des faits ; elle ne vaut ni reconnaissance de titularité ni renonciation, qui relèvent de la délibération (article 4.2). Réserves éventuelles : ______________________________________________

Fait à [LIEU DE SIGNATURE], le [DATE]. Signatures et cachets :

### Partie C - Désignation de l'interlocuteur de la Collectivité (déport)

Pour toute décision relative au Logiciel, l'interlocuteur de la Collectivité est [NOM ET FONCTION DE LA PERSONNE QUI TRAITE LES DÉCISIONS RELATIVES AU LOGICIEL EN LIEU ET PLACE DE L'AUTEUR]. Signature de l'autorité : ______

### Annexe 2 bis - Relevé des périodes de développement et dossier de preuve

*À établir par l'Auteur, vérifier par la DRH sur pièces, avant la signature de la partie A.*

**Périodes de travail sur le Logiciel**

| Date | Heures (début - fin) | Situation de l'Auteur ce jour-là (congé, repos, jour non travaillé, hors horaires) | Pièce justificative (planning, bulletin, demande de congé) |
|---|---|---|---|
| | | | |

**Échanges et informations reçues de la Collectivité**

| Date | Interlocuteur | Objet (information, question, demande, commande ?) | Information de la Collectivité reprise dans le Logiciel ou la Documentation |
|---|---|---|---|
| | | | |

**Pièces du dossier de preuve** (cocher celles qui sont réunies) : ☐ fiche de poste ☐ contrat et avenants ☐ planning réel, congés et jours non travaillés couvrant les dates de développement ☐ chronologie des échanges avec le Conservatoire et la DSI ☐ exports datés des sessions avec l'outil d'IA (conservés par l'Auteur, extraits remis sur demande) ☐ conditions d'utilisation de l'outil d'IA, à la date de l'utilisation ☐ horodatage externe de la première version (dépôt auprès d'un tiers de confiance, enveloppe numérique ou dépôt probatoire) ☐ avis écrit du référent déontologue.

---

## Annexe 3 - Modèle de clause de sous-traitance (article 28 du RGPD)

*Cette annexe ne s'applique que si un avenant, signé après avis du DPO et du RSSI, qualifie l'Auteur de sous-traitant (article 14.2). Elle est signée avant tout accès.*[^16]

**1. Objet et durée.** L'Auteur (le « sous-traitant ») est autorisé à traiter, pour le compte de la Collectivité (le « responsable de traitement »), les données personnelles strictement nécessaires à l'opération suivante : [OBJET PRÉCIS DE L'ACCÈS : par exemple diagnostic d'une anomalie]. Durée : [DURÉE DE L'ACCÈS], renouvelable par écrit.

**2. Nature et finalité.** Consultation et, le cas échéant, correction de données dans l'environnement de la Collectivité, aux seules fins de diagnostic et de dépannage du Logiciel.

**3. Données et personnes concernées.** Données de réservation (nom, prénom de l'élève, e-mail de contact, instrument, classe, téléphone), comptes des agents, journaux techniques et de sécurité. Personnes concernées : élèves, **dont des mineurs**, parents ou représentants, agents de la Collectivité.

**4. Obligations du sous-traitant.**

- a) Traiter les données **sur instruction documentée** du responsable de traitement (la présente annexe et les demandes écrites de la DSI) ; l'informer sans délai s'il estime une instruction contraire au RGPD.
- b) Garantir la **confidentialité** : toute personne autorisée à traiter les données s'est engagée à la confidentialité.
- c) Mettre en œuvre les mesures de **sécurité** de l'article 32 du RGPD : accès par un compte nominatif temporaire, **uniquement sur un poste ou un accès fourni par la DSI, jamais sur un poste personnel**, aucune copie locale, aucune sauvegarde hors de l'environnement de la Collectivité.
- d) **Aucun sous-traitant ultérieur** sans autorisation écrite préalable du responsable de traitement. Tout sous-traitant ultérieur autorisé est lié par les mêmes obligations, et l'Auteur reste pleinement responsable à son égard. En particulier : aucune donnée n'est transmise à un outil d'IA ni à un service tiers.
- e) **Aucun transfert** hors de l'Espace économique européen.
- f) **Assistance** : aider le responsable de traitement à garantir le respect des articles 32 à 36 du RGPD (sécurité, notification et communication des violations, analyse d'impact, consultation préalable) et pour les demandes d'exercice des droits, dans la mesure de ses moyens.
- g) **Violation** : notifier au responsable de traitement toute violation de données **dans les meilleurs délais et au plus tard 24 heures** après en avoir pris connaissance, pendant la durée de l'accès.
- h) **Fin de la mission** : **au choix du responsable de traitement**, supprimer ou lui restituer toutes les données et détruire les copies existantes, sauf obligation légale de conservation, et le certifier par écrit.
- i) **Audit** : mettre à disposition les informations nécessaires pour démontrer le respect de ces obligations et permettre les audits.

**5. Obligations du responsable de traitement.** Fournir les données et instructions, documenter l'accès dans son registre, tracer l'accès et le révoquer à la fin.

**6. Responsabilité.** Rémunération nulle. Chaque Partie répond de ses obligations propres au titre du RGPD ; l'article 32 de la Convention s'applique dans les limites de la loi, et la Collectivité garantit l'Auteur de toute réclamation des personnes concernées dans la mesure où l'article 82 du RGPD le permet.

Fait à [LIEU DE SIGNATURE], le [DATE]. Signatures : l'Auteur / la Collectivité.

---

## Annexe 4 - Modèle de bordereau de remise d'une version

| Champ | Valeur |
|---|---|
| Version | |
| Date de remise | |
| Empreinte SHA-256 de l'archive de livraison | |
| Empreinte SHA-256 de l'archive du code source | |
| Empreintes transmises par un canal distinct (lequel) | |
| Nature des changements (résumé du journal des versions) | |
| Migrations de base de données | ☐ aucune ☐ réversibles ☐ non réversibles (retour arrière manuel) |
| Composants ajoutés ou retirés (inventaire à jour) | |
| Analyse de licences et de similitude effectuée (outil, date, résultat) | |
| Reconstruction de l'archive par la DSI ou le mainteneur : résultat | |
| Remis par (Auteur) | |
| Reçu par (DSI) | |
| Déposé dans le dépôt de la Collectivité le | |
| Installé en recette le / en production le | |

---

## Annexe 5 - Composants tiers

Le fichier `THIRD-PARTY-NOTICES.md`, à jour à la date de chaque Version, fait partie de la Convention. Les composants tiers (Django, psycopg, et autres) gardent leurs propres licences (licence, article 14).

---

## Annexe 6 - Champs à remplir et valeurs par défaut

**Champs à remplir** (crochets en majuscules) :

| Champ | À compléter par |
|---|---|
| [NOM Prénom DE L'AUTEUR], [ADRESSE DE L'AUTEUR], [ADRESSE ÉLECTRONIQUE DE L'AUTEUR], [INTITULÉ DU POSTE ET RÉFÉRENCE DU CONTRAT DE L'AUTEUR], [QUOTITÉ ET HORAIRES DE TRAVAIL DE L'AUTEUR] | L'Auteur, vérifié par la DRH |
| [DESCRIPTION DE LA CONTRIBUTION DE L'AUTEUR], [OUTIL ET CONDITIONS À VÉRIFIER PAR L'AUTEUR], [DATE DE DÉBUT DU DÉVELOPPEMENT], [DATE DE PREMIÈRE INFORMATION DE LA COLLECTIVITÉ], [DATE DE LA DÉCLARATION DE CUMUL] | L'Auteur |
| [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ], [FORME JURIDIQUE], [ADRESSE DE LA COLLECTIVITÉ], [EMPLOYEUR DE L'AUTEUR SI DIFFÉRENT DE L'EXPLOITANT DU CONSERVATOIRE], [NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ], [IDENTIFIANT DE LA DÉLIBÉRATION OU DE LA DÉCISION AUTORISANT LA SIGNATURE] | La Collectivité |
| [NOM ET FONCTION DE L'AUTORITÉ HIÉRARCHIQUE DE L'AUTEUR], [NOM ET COORDONNÉES DE LA DRH OU DU RÉFÉRENT DÉONTOLOGUE], [NOM ET FONCTION DE LA PERSONNE QUI TRAITE LES DÉCISIONS RELATIVES AU LOGICIEL EN LIEU ET PLACE DE L'AUTEUR], [NOM ET FONCTION DE L'ADMINISTRATEUR FONCTIONNEL ET DE SON SUPPLÉANT] | La Collectivité (DRH) |
| [NOM ET COORDONNÉES DU RESPONSABLE DE LA DSI], [NOM ET COORDONNÉES DU RSSI], [NOM ET COORDONNÉES DU DPO], [AUTORITÉ D'HOMOLOGATION], [NOM ET FONCTION DU MAINTENEUR DÉSIGNÉ] | La Collectivité |
| [LIEU ET NOM DE L'HÉBERGEMENT], [DÉPÔT DE LA COLLECTIVITÉ] | La DSI |
| [NOM D'UNE PERSONNE DE CONFIANCE ÉVENTUELLE, OU « AUCUN »] | Les deux Parties |
| [PLAFOND DE RESPONSABILITÉ], [VÉRIFICATION D'ASSURANCE À FAIRE PAR CHACUNE DES PARTIES] | Le service juridique, avec chaque Partie |
| [OBJET PRÉCIS DE L'ACCÈS], [DURÉE DE L'ACCÈS] (annexe 3) | Seulement si un avenant qualifie l'Auteur de sous-traitant |
| [MOIS DU POINT ANNUEL], [DATE LIMITE DE SIGNATURE DE LA CONVENTION], [NUMÉRO DE VERSION] (annexe 7), [LIEU DE SIGNATURE], [DATE] | À la signature |

**Cases à cocher** : situation de cumul d'activités (article 29.1) ; décision de déport jointe (article 28.2) ; pièces jointes de l'annexe 2 bis ; déclarations de l'annexe 2 (parties A et B) ; visas de validation.

**Valeurs par défaut retenues dans ce projet** (à confirmer ou à changer) : durée de la Convention 3 ans, reconduction par 1 an, non-renouvellement avec préavis de 6 mois ; préavis de la Collectivité 3 mois ; préavis de cessation des engagements de l'Auteur 6 mois ; objectifs de correction des vulnérabilités du mainteneur 5 jours ouvrés (critique), 15 jours (élevée) ; indisponibilité de l'Auteur après 30 jours sans réponse (10 jours pour la sécurité) ; passation au plus tard 3 mois avant la fin du contrat ; information du nouveau prestataire 30 jours ; notification d'une violation par le sous-traitant 24 heures ; période de transition 6 mois ; phase amiable 60 jours ; régime d'accès aux données A (aucun accès).

---

## Annexe 7 - Protocole de remise provisoire (à signer avant toute remise du code)

*Page autonome, à signer par l'Auteur et par la DSI (ou l'autorité de la Collectivité) avant toute remise du code pour la recette. Elle peut être détachée de la Convention.*

1. **Objet.** Remise du logiciel PRJ-RESCO, version [NUMÉRO DE VERSION], à la DSI de [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ] pour la seule recette, l'homologation et la revue de sécurité.
2. **Nature.** La remise est faite à titre précaire et révocable. Elle ne vaut ni licence, ni cession, ni droit d'usage en production, ni droit de copie hors de l'environnement de recette. Le code reste confidentiel et appartient à l'Auteur.
3. **Données.** L'environnement de recette ne contient que des données fictives.
4. **Pas de commande.** Cette remise et les retours de la DSI (constats de recette, revue de sécurité) ne constituent ni une commande, ni une instruction, ni une mission confiée à l'Auteur.
5. **Fin.** À défaut de signature de la Convention avant le [DATE LIMITE DE SIGNATURE DE LA CONVENTION], ou à la première demande écrite de l'Auteur, la Collectivité détruit toutes les copies et le certifie par écrit sous 15 jours.
6. **Interlocuteur de la Collectivité.** [NOM ET FONCTION DE LA PERSONNE QUI TRAITE LES DÉCISIONS RELATIVES AU LOGICIEL EN LIEU ET PLACE DE L'AUTEUR].

Fait à [LIEU DE SIGNATURE], le [DATE]. Signatures : l'Auteur / la Collectivité.

---

## Notes à l'attention du service juridique (à retirer du texte signé)

Aucune citation d'article n'a pu être contrôlée sur Légifrance au moment de la rédaction (site injoignable depuis l'environnement de rédaction). **Chaque article cité est à vérifier sur la version en vigueur.** Les notes de la licence (`LICENSE`) complètent celles-ci.

[^1]: Compétence de signature : une licence gratuite assortie de conditions et de charges ne relève probablement pas des dons que le maire peut accepter par délégation (code général des collectivités territoriales, article L2122-22, 9° : dons « qui ne sont grevés ni de conditions ni de charges ») : une délibération de l'organe délibérant est vraisemblablement nécessaire, motivant l'intérêt général (usage gratuit et durable, continuité du service, absence de dépense), transmise au contrôle de légalité, **ni préparée ni rapportée par l'Auteur**. Règle équivalente à vérifier pour une communauté. Le juridique doit aussi **qualifier le contrat** (contrat à titre gratuit, absence d'avantage en nature tenant lieu de prix, requalification possible en marché public ou en libéralité) et joindre à la délibération une **note de qualification signée du service juridique**. Si l'employeur de l'Auteur n'est pas l'exploitant du Conservatoire (Ville ou Communauté : le registre RGPD laisse ce point ouvert), c'est l'employeur qui doit signer et décider de la stipulation de l'article 4.2.

[^2]: La protection d'un code produit avec des outils d'IA n'est pas assurée en droit français : la loi protège les créations originales d'une personne physique, et la part de choix créatifs humains compte (l'arrêt d'assemblée plénière du 7 mars 1986 sur l'apport intellectuel est un repère, à confirmer). La déclaration de l'Auteur sert de preuve de sa contribution ; la clause 2.4 de la licence donne en plus aux restrictions une valeur contractuelle. Les conditions d'utilisation de l'outil d'IA doivent être lues par l'Auteur : elles déterminent ce qu'il peut faire du résultat et la responsabilité en cas de réclamation d'un tiers. Le texte demande à l'Auteur de déclarer ce qu'il a lu, non de donner un avis de droit.

[^3]: L'article L113-9 du code de la propriété intellectuelle dévolue à l'employeur les droits patrimoniaux sur les logiciels et leur documentation créés par un employé dans l'exercice de ses fonctions **ou** d'après les instructions de son employeur, « sauf dispositions statutaires ou stipulations contraires » ; son dernier alinéa étend la règle aux agents de l'État, des collectivités publiques et des établissements publics à caractère administratif ; son deuxième alinéa soumet toute contestation sur son application au tribunal judiciaire du siège de l'employeur. L'article L113-10 ne traite **pas** des agents publics (il concerne les œuvres orphelines) : la rédaction du projet précédent qui le citait a été corrigée. Les critères sont **alternatifs** : travailler hors horaires ou à domicile n'est pas décisif si le logiciel répond à un besoin professionnel (jurisprudence rapportée : cour d'appel de Rennes, 1er juillet 2014, à vérifier). **Arbitrage entre deux revues** : (a) rendre la stipulation conditionnelle à l'exactitude de l'article 3 (protège la Collectivité mais ruine la sécurité de l'Auteur) ; (b) la rendre autonome (protège l'Auteur mais expose la Collectivité à un abandon gratuit d'actif public). La rédaction retenue : constat à titre principal, stipulation autonome à titre subsidiaire, **tombant uniquement en cas de dol**, avec un repli (article 4.4) qui préserve la licence pour le surplus. Risque résiduel : une renonciation gratuite d'une personne publique au profit de son agent est attaquable (libéralité, contrôle de légalité) ; elle est donc faite par délibération motivée, non par une simple attestation de la hiérarchie. Les articles L131-3-1 à L131-3-3 (droit d'exploitation des œuvres des agents publics autres que les logiciels) ne sont pas cités dans le dispositif : leur application aux collectivités territoriales n'est pas établie, et ils pourraient viser les textes et documents du projet ; à examiner.

[^4]: La contresignature ne doit pas être une formalité. Un successeur, un contrôle ou un contentieux pourrait contester que le développement ait été hors fonctions : poste lié au numérique, besoin venant de la propre mission de l'Auteur, horaires ou moyens qui se recoupent, hiérarchie ayant « encouragé » le projet. **Pièces du dépôt à corriger avant toute remise à la DSI** (elles contredisent les déclarations et seront communicables) : l'étude des options mentionne « temps interne du porteur et de la DSI » ; elle présente aussi le porteur comme « administrateur fonctionnel », recommande de construire sur mesure et de publier sous licence libre ; les exigences citent un « questionnaire de cadrage » ; l'historique de versions montre 14 commits, tous signés « Claude », dont 10 un jeudi (jour ouvré en principe) entre 10 h et 16 h 30 : si ce jour n'était pas un jour de congé ou de repos de l'Auteur, la déclaration de l'article 3 c ne peut pas être signée. Éviter toute instruction ou commande formelle, même amicale, avant la signature. Si le poste de l'Auteur touche au numérique ou à l'administration fonctionnelle du service, ou si le dossier de preuve ne tient pas, **ne pas signer ce montage** : basculer vers un scénario où la Collectivité est titulaire (article L113-9) avec un accord distinct pour l'Auteur (paternité, éventuelle licence de retour), décidé avec l'avis du référent déontologue.

[^5]: Une somme de contrôle transmise par le même canal que l'archive ne prouve pas son authenticité. Le script `scripts/build_release.sh` ne produit pas de signature numérique à ce jour : le contrôle réel est la reconstruction par la DSI (c). Une signature (clé publique remise par un canal distinct) est une évolution à prévoir. Le point (a) garantit que la Collectivité dispose du code source de toute Version installée, même si l'Auteur disparaît entre deux Versions.

[^6]: Risque de requalification : plus les engagements récurrents de l'Auteur (mises à jour mensuelles, correctifs sous délai, documentation) sont réguliers, plus ils ressemblent à une prestation de maintenance, donc à une instruction pour les versions futures (article L113-9), à une activité qui n'est plus « gratuite et ponctuelle », ou à un travail effectif non rémunéré dont l'Auteur pourrait réclamer le paiement plus tard. D'où la rédaction « intentions » et le transfert au mainteneur désigné des tâches qui fondent la continuité (condition de l'étude de cadrage).

[^7]: Risque : un module développé pour répondre à un besoin exprimé par la Collectivité, avec son concours, ressemble à une création « d'après les instructions » de l'employeur (article L113-9), et la Collectivité pourrait se retrouver titulaire du module au sein d'un logiciel qui appartient à l'Auteur. D'où : initiative de l'Auteur, hors temps de service, annuaire de test installé par lui, aucune pièce ni aucun accès fourni par la Collectivité, et la stipulation prospective de l'article 4.3. Si la DSI veut spécifier ou financer ce module, un contrat distinct s'impose. Le besoin figure déjà dans le dépôt (exigence EF-10 : connexion par l'annuaire ajoutable plus tard). Choix de bibliothèque non fait : `ldap3` (LGPL, dernière publication ancienne) ou `python-ldap` (compilation) sont des pistes à examiner, la bibliothèque devant être inventoriée dans `THIRD-PARTY-NOTICES.md`.

[^8]: Une personne physique peut être sous-traitant au sens de l'article 28 du RGPD. Un agent qui traite des données sur instruction de son employeur agit « sous l'autorité du responsable de traitement » (articles 29 et 32.4) et n'est pas sous-traitant. Le régime « accès sur instruction, en qualité d'agent » du projet précédent a été **supprimé** : il permettait à la hiérarchie d'ordonner à l'Auteur d'intervenir sur son propre logiciel, ce qui réintroduit l'instruction de l'employeur. Dès que l'accès sert l'activité d'Auteur, le régime sous-traitant (annexe 3) est plus sûr, mais il expose l'Auteur à la responsabilité de l'article 82 du RGPD : un plafond contractuel n'est pas opposable aux personnes concernées. Le régime A protège les deux Parties.

[^9]: Reprend les quatre conditions de la section 4.3 de l'étude de cadrage (mainteneur nommé, relecture de sécurité indépendante, homologation, accessibilité) et y ajoute la protection des données, l'assurance et les rôles. Sans ces conditions, la solution serait ouverte à Internet pour des données de mineurs, avec un code produit par IA, un mainteneur unique non développeur et un budget nul : aucun RSSI ne pourrait raisonnablement l'homologuer, et la seule voie de continuité (reprise par un tiers) n'aurait ni tiers désigné ni financement. L'article 19 protège aussi l'Auteur. Il est volontairement une condition posée à la Collectivité, non une obligation de l'Auteur.

[^10]: La fin du contrat de travail d'un agent contractuel est l'événement le plus probable d'indisponibilité et de perte de motivation, et le moment où le logiciel risque d'être abandonné. Un contrat ne peut pas lier l'autorité qui décide du renouvellement d'un contrat à durée déterminée : l'article 30.2 vaut surtout comme preuve ; à confirmer par le juridique.

[^11]: Article 432-12 du code pénal (prise illégale d'intérêts). Sa rédaction a été modifiée en 2021 (intérêt « de nature à compromettre » l'impartialité, l'indépendance ou l'objectivité) puis, d'après des sources non officielles, fin 2025 : citer le texte en vigueur à la signature, sans reproduire ses formules dans la Convention. La gratuité réduit le risque mais ne l'écarte pas, car l'intérêt peut être moral ou de réputation. Le déport et la décision par une autre personne sont les protections les plus importantes ; l'Auteur ayant déjà participé à la préparation de la décision (étude des options, demande à la DSI), l'article 28.3 fait **reprendre ces actes** par la personne désignée, et l'avis du référent déontologue est à recueillir avant la délibération. Règles de déontologie : code général de la fonction publique, articles L121-1 et suivants (applicables aux contractuels). Voir aussi l'article 432-13 du code pénal pour les trois années suivant la fin des fonctions.

[^12]: Le cumul d'activités des agents publics (code général de la fonction publique, article L123-1 et suivants) interdit en principe l'exercice à titre professionnel d'une activité privée lucrative. L'article L123-2 dispose que la production d'œuvres de l'esprit s'exerce librement, dans le respect des dispositions relatives au droit d'auteur des agents publics et sous réserve des articles L121-6 et L121-7. **Incohérence évitée** : la protection du code produit par IA est incertaine (licence, note 3), donc l'Auteur ne peut pas à la fois s'en prévaloir pour la liberté du cumul et la nier pour sa responsabilité. D'où l'obligation de déclarer l'activité dans tous les cas, sans affirmer dans un document signé la qualification d'œuvre de l'esprit. L'activité visée à l'article 29.2 (licences payantes à d'autres organismes) dépasse la production d'œuvres de l'esprit : autorisation de cumul à examiner.

[^13]: Les seuils de dispense de publicité et de mise en concurrence changent ; vérifier ceux en vigueur à la date d'une éventuelle commande. Un marché de gré à gré avec un agent de la Collectivité qu'elle emploie serait très exposé (conflit d'intérêts, cumul, favoritisme : article 432-14 du code pénal).

[^14]: Les documents produits ou reçus par une collectivité dans sa mission relèvent du régime des archives publiques : leur élimination suppose l'accord de l'administration des archives (code du patrimoine, à vérifier). Le DPO ne peut pas décider seul.

[^15]: Voir la note 19 de la licence : les parties ne peuvent pas choisir entre ordres de juridiction, et la compétence peut être partagée entre juge judiciaire (titularité, propriété littéraire et artistique) et juge administratif (exécution, selon la qualification). Les deux documents doivent porter la même rédaction. Un contrat qualifié d'administratif pourrait donner à la Collectivité des prérogatives (résiliation pour motif d'intérêt général) qui contredisent l'irrévocabilité voulue : d'où la dernière phrase, à faire valider.

[^16]: La clause reprend les mentions de l'article 28.3 du RGPD (objet, durée, nature, finalité, données, personnes, instructions, confidentialité, sécurité, sous-traitance ultérieure, assistance, sort des données, audit). Le DPO de la Collectivité doit la comparer à son modèle de clause. Le délai de 24 heures laisse au responsable de traitement le temps de respecter les 72 heures de l'article 33.
