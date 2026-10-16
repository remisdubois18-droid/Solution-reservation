# Dossier juridique de PRJ-RESCO : licence, convention, ordre de signature

> **À FAIRE RELIRE AVANT SIGNATURE.** Les documents de ce dossier ont été rédigés avec l'aide d'un outil d'IA. Ce n'est **pas** un avis juridique. Chacun doit être relu et validé par le **service juridique de [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ]** et, idéalement, par un **conseil de l'auteur** [NOM Prénom DE L'AUTEUR] avant toute signature. Les citations d'articles de loi n'ont pas pu être contrôlées sur Légifrance au moment de la rédaction : elles sont toutes à vérifier.

Version 1.0 du 16 octobre 2026.

## 1. La décision en quelques lignes

- **PRJ-RESCO appartient à son auteur.** Ce n'est ni un logiciel libre (ni MIT, ni GPL), ni un logiciel cédé à la collectivité. L'auteur garde tous ses droits sur le code, la documentation, les textes et le schéma de données.
- **La collectivité a le droit de l'utiliser gratuitement et durablement** pour le Conservatoire de Montluçon : l'héberger à la DSI, le faire modifier et maintenir par la DSI ou un prestataire (y compris si l'auteur n'est plus disponible), recevoir le code source à chaque version, exporter ses données en format ouvert. Elle ne peut ni le vendre, ni le publier, ni le donner à un autre organisme sans l'accord écrit de l'auteur.
- **Les données appartiennent à la collectivité** (responsable de traitement RGPD).
- **L'auteur est aussi agent contractuel de la collectivité.** Or la loi (article L113-9 du code de la propriété intellectuelle) donne en principe à l'employeur les droits sur un logiciel créé par un agent « dans l'exercice de ses fonctions ou d'après les instructions de son employeur », sauf « stipulation contraire ». **La licence seule ne suffit donc pas** : il faut une convention écrite, acceptée par la collectivité par une délibération, qui constate que le développement est hors fonctions et hors instructions et qui prévoit la stipulation contraire.

## 2. À quoi sert chaque document

| Document | Où | À quoi il sert | Rédigé par |
|---|---|---|---|
| **Licence d'utilisation gratuite** | [`LICENSE`](../../LICENSE) (racine du dépôt) | Dit ce que la collectivité a le droit de faire avec le logiciel (utiliser, héberger, modifier, faire maintenir) et ce qu'elle n'a pas le droit de faire (vendre, publier, partager avec un autre organisme). C'est l'annexe 1 de la convention. Ne produit aucun effet tant que la convention n'est pas signée et entrée en vigueur. | Projet IA, à valider par le juridique |
| **Convention de licence d'utilisation, d'hébergement et de reprise** (et ses annexes) | [`convention-mise-a-disposition.md`](convention-mise-a-disposition.md) | Règle tout le reste : qui est titulaire, déclaration de l'auteur (hors fonctions, hors instructions, hors temps de service), vérification par l'employeur, répartition des tâches avec la DSI, connexion à l'annuaire (LDAP), données personnelles, sécurité, conditions avant la mise en production, continuité si l'auteur disparaît, déontologie (déport, cumul d'activités, aucune rémunération), responsabilité, fin. | Projet IA, à valider par le juridique |
| Annexe 2 (A, B, C) et 2 bis | Dans la convention | A : déclaration sur l'honneur de l'auteur. B : attestation des **faits** par la hiérarchie et la DRH. C : désignation de la personne qui décide à la place de l'auteur. 2 bis : relevé des périodes de développement et dossier de preuve. | A, 2 bis : l'auteur. B, C : la collectivité |
| Annexe 3 | Dans la convention | Modèle de clause de sous-traitance RGPD (article 28), **seulement** si un avenant permet un jour à l'auteur d'accéder à des données de production. Par défaut : aucun accès. | Le DPO compare à son modèle |
| Annexe 4 | Dans la convention | Bordereau à remplir à chaque version remise à la DSI. | Auteur et DSI |
| Annexe 7 | Dans la convention | Protocole de remise provisoire : **une page à signer avant de donner le code** à la DSI pour la recette. | Auteur et DSI |
| **Composants tiers** | [`THIRD-PARTY-NOTICES.md`](../../THIRD-PARTY-NOTICES.md) | Liste des licences de Django, psycopg et des autres composants, qui gardent leur propre licence. Fait partie de la convention (annexe 5) et est livré avec chaque version. | Projet |
| Ce guide | `docs/juridique/README.md` | Explique l'ordre des étapes et les champs à remplir. N'a aucune valeur contractuelle. | Projet |

L'archive de livraison (`scripts/build_release.sh`) contient `LICENSE`, `THIRD-PARTY-NOTICES.md` et le dossier `docs/juridique`.

## 3. Qui signe quoi

| Document | Signataires | Remarque |
|---|---|---|
| Protocole de remise provisoire (annexe 7) | L'auteur et la DSI (ou l'autorité de la collectivité) | **Avant** de donner le code pour la recette |
| Déclaration de l'auteur (annexe 2, partie A) | L'auteur | Après avoir établi le relevé de l'annexe 2 bis |
| Attestation de faits (annexe 2, partie B) | La hiérarchie de l'auteur et la DRH (ou le référent déontologue) ; l'employeur si ce n'est pas l'exploitant du Conservatoire | Ils attestent des **faits** sur pièces ; ils ne décident rien |
| Désignation de l'interlocuteur de la collectivité (annexe 2, partie C) et décision de déport | L'autorité de la collectivité | L'auteur n'y participe pas |
| **Délibération** (ou décision par délégation expresse) | L'organe compétent de la collectivité | Approuve la convention, motive l'intérêt général, autorise la signature. Ni préparée ni rapportée par l'auteur. |
| **Convention et licence** | L'auteur, à titre personnel ; l'autorité signataire de la collectivité (et l'employeur de l'auteur s'il est différent) | Signées le même jour. Visas de validation : juridique, DSI, RSSI, DPO. |
| Avenant éventuel d'accès aux données (annexe 3) | L'auteur et la collectivité | Seulement après avis du DPO et du RSSI |

## 4. Dans quel ordre, et avant quelle étape du projet

Le calendrier du projet (`docs/cadrage/03-architecture.md`, section 6) vise une recette vers le 20 novembre 2026 et une ouverture début décembre. **Les étapes juridiques ci-dessous sont sur le chemin critique** : la délibération dépend du calendrier de l'assemblée. Si elles ne sont pas terminées, l'ouverture est repoussée ; on n'ouvre pas sans elles.

| Étape | Quoi | Avant quelle étape du projet |
|---|---|---|
| **0. Tout de suite** | L'auteur **cesse de rédiger des documents de décision** pour la DSI, le RSSI ou le DPO (déport) ; la collectivité désigne une autre personne. L'auteur rassemble son dossier de preuve (annexe 2 bis : planning réel, congés, chronologie des échanges, exports de ses sessions avec l'outil d'IA, conditions d'utilisation de l'outil). Il déclare par écrit son activité à sa hiérarchie (cumul d'activités) et demande l'avis du référent déontologue. Il consulte, s'il le souhaite, son propre conseil. | Avant tout nouvel échange formel avec la DSI |
| **1. Revue juridique** | Le service juridique relit la licence et la convention et tranche les points bloquants de la section 6 (obligation éventuelle de publier le code, qualification du contrat, employeur et exploitant, juridiction, compétence du signataire, plafond de responsabilité, assurances). | Avant la remise du code pour la recette |
| **2. Remise provisoire** | Signature du protocole de l'annexe 7, puis remise du code à la DSI **à titre précaire**, pour la recette et la revue de sécurité sur données fictives. | Recette (vers le 20 novembre) |
| **3. Délibération** | L'organe compétent approuve la convention. La délibération est transmise au contrôle de légalité et devient exécutoire. | Avant la signature |
| **4. Signature** | Annexe 2 (A, B, C), puis convention et licence le même jour, avec les visas de validation. Rien n'a d'effet avant que la délibération soit exécutoire (article 38). | **Avant l'hébergement en production et l'homologation** (article 5.2) |
| **5. Conditions de l'article 19** | Mainteneur nommé, revue de sécurité indépendante, homologation, décision du DPO, audit ou déclaration d'accessibilité, assurance, rôles en place. Constat écrit de l'autorité d'homologation. | **Avant l'ouverture au public** |
| **6. Ensuite** | À chaque version : bordereau de remise (annexe 4) et dépôt dans le dépôt de la collectivité. Chaque année : point annuel (article 36). Au bout de 3 ans : reconduction ou non-renouvellement. | En continu |

## 5. Champs à remplir

Les champs sont repérables par des **crochets en majuscules** dans `LICENSE` et dans la convention. Une recherche de `[` suffit à les retrouver ; aucun nom propre n'a été inventé.

| Champ | À compléter par |
|---|---|
| [NOM Prénom DE L'AUTEUR], [ADRESSE DE L'AUTEUR], [ADRESSE ÉLECTRONIQUE DE L'AUTEUR] (aussi utilisée pour les demandes de l'article 25 : 30 jours sans réponse) | L'auteur |
| [INTITULÉ DU POSTE ET RÉFÉRENCE DU CONTRAT DE L'AUTEUR], [QUOTITÉ ET HORAIRES DE TRAVAIL DE L'AUTEUR] | L'auteur, vérifié par la DRH |
| [DATE DE DÉBUT DU DÉVELOPPEMENT], [DATE DE PREMIÈRE INFORMATION DE LA COLLECTIVITÉ], [DATE DE LA DÉCLARATION DE CUMUL] | L'auteur (à vérifier avec l'historique et les courriels) |
| [DESCRIPTION DE LA CONTRIBUTION DE L'AUTEUR] : besoin, spécifications, architecture, arbitrages, sélection, tests, validation | L'auteur |
| [OUTIL ET CONDITIONS À VÉRIFIER PAR L'AUTEUR] : outil d'IA, compte personnel, conditions d'utilisation sur la propriété du résultat | L'auteur |
| [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ] (Ville de Montluçon ou Montluçon Communauté ?), [FORME JURIDIQUE], [ADRESSE DE LA COLLECTIVITÉ], [ADRESSE DE NOTIFICATION DE LA COLLECTIVITÉ], [EMPLOYEUR DE L'AUTEUR SI DIFFÉRENT DE L'EXPLOITANT DU CONSERVATOIRE] | La collectivité |
| [NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ], [IDENTIFIANT DE LA DÉLIBÉRATION OU DE LA DÉCISION AUTORISANT LA SIGNATURE] | La collectivité |
| [NOM ET FONCTION DE L'AUTORITÉ HIÉRARCHIQUE DE L'AUTEUR], [NOM ET COORDONNÉES DE LA DRH OU DU RÉFÉRENT DÉONTOLOGUE] | La collectivité |
| [NOM ET FONCTION DE LA PERSONNE QUI TRAITE LES DÉCISIONS RELATIVES AU LOGICIEL EN LIEU ET PLACE DE L'AUTEUR] (déport) | La collectivité |
| [NOM ET FONCTION DE L'ADMINISTRATEUR FONCTIONNEL ET DE SON SUPPLÉANT] (**pas l'auteur**), [NOM ET FONCTION DU MAINTENEUR DÉSIGNÉ], [AUTORITÉ D'HOMOLOGATION] | La collectivité |
| [NOM ET COORDONNÉES DU RESPONSABLE DE LA DSI], [NOM ET COORDONNÉES DU RSSI], [NOM ET COORDONNÉES DU DPO] | La collectivité |
| [LIEU ET NOM DE L'HÉBERGEMENT] (avec le pays), [DÉPÔT DE LA COLLECTIVITÉ] (copie de référence du code) | La DSI |
| [NOM D'UNE PERSONNE DE CONFIANCE ÉVENTUELLE, OU « AUCUN »] (suppléant de l'auteur) | Les deux parties |
| [PLAFOND DE RESPONSABILITÉ], [VÉRIFICATION D'ASSURANCE À FAIRE PAR CHACUNE DES PARTIES] | Le service juridique, avec chaque partie |
| [OBJET PRÉCIS DE L'ACCÈS], [DURÉE DE L'ACCÈS] | Seulement si un avenant d'accès aux données (annexe 3) est un jour décidé |
| [MOIS DU POINT ANNUEL], [DATE LIMITE DE SIGNATURE DE LA CONVENTION], [NUMÉRO DE VERSION] (annexe 7), [LIEU DE SIGNATURE], [DATE], [ANNÉE] | À la signature |

**Cases à cocher** (☐) : situation de cumul d'activités (article 29.1), décision de déport jointe (article 28.2), déclarations de l'annexe 2 (parties A et B), pièces de l'annexe 2 bis, visas de validation.

**Les « Notes à l'attention du service juridique »** à la fin de `LICENSE` et de la convention sont à lire par le juridique et **à retirer du texte signé**.

## 6. Points d'attention (du plus important au moins important)

1. **Le montage repose sur des faits à vérifier.** Il n'est valable que si le développement est réellement hors des fonctions de l'auteur, hors instructions et hors temps de service. Les pièces actuelles du dépôt disent le contraire à plusieurs endroits (voir la note 4 de la convention). Si le poste de l'auteur touche au numérique ou à l'administration du service, ou si le dossier de preuve ne tient pas, il faut changer de montage (la collectivité titulaire des droits, avec un accord distinct pour l'auteur).
2. **Une obligation de publier le code peut rendre la licence propriétaire impossible.** À trancher par le juridique avant toute signature (note 13 de la licence).
3. **La délibération est indispensable** et l'auteur ne peut ni la préparer ni la rapporter. Sans elle, la renonciation de la collectivité à ses droits est attaquable.
4. **Pas d'ouverture au public sans les conditions de l'article 19** (mainteneur nommé, revue de sécurité indépendante, homologation, etc.).
5. **L'auteur ne doit pas rester l'administrateur fonctionnel** de l'application en production, ni valider les documents de décision qui le concernent.
6. **Aucune rémunération, aucune commande payante** à l'auteur tant qu'il est agent : une maintenance payante serait un contrat distinct de commande publique.
7. **La licence gratuite ne contient plus de retour obligatoire des modifications** vers l'auteur (risque de requalification en marché public).

## 7. Cohérence du reste du dépôt (à traiter par la suite)

Ces fichiers ne font pas partie du dossier juridique et n'ont pas été modifiés par cette livraison. Ils sont à aligner sur la licence **avant leur remise à la DSI** (ils seront communicables) :

- `docs/cadrage/02-etude-options.md` : mentions de « temps interne du porteur et de la DSI », « le code appartient à la collectivité », « code publié sous licence libre » et mutualisation avec d'autres conservatoires.
- `docs/securite/mesures.md` (matrice des exigences, lignes ENF-01 et ENF-02) : « licence à décider » et « logiciels libres ».
- `docs/cadrage/03-architecture.md` (tableau des technologies) et le registre RGPD : la ligne « Porteur + IA » de maintenance et le point Ville / Communauté.
- Une mention de titularité visible dans l'application (page « À propos » ou pied de page) : à ajouter dans une prochaine version si l'auteur le souhaite.
