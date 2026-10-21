# Convention d'utilisation du logiciel Rendevo

> **PROJET À FAIRE RELIRE AVANT SIGNATURE.** Texte rédigé avec l'aide d'un outil d'IA ; ce n'est pas un avis juridique.
> Il doit être relu par le service juridique de [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ] avant signature. Les éléments
> entre crochets en majuscules sont à remplir (liste en fin de document). Les « Notes à l'attention du service
> juridique » sont à retirer du texte signé. Guide : [`README.md`](README.md).

## Entre les soussignés

**[NOM Prénom DE L'AUTEUR]**, demeurant [ADRESSE DE L'AUTEUR], agissant à titre personnel, ci-après « l'Auteur » ;

et

**[DÉNOMINATION EXACTE DE LA COLLECTIVITÉ]**, [ADRESSE DE LA COLLECTIVITÉ], représentée par
[NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ], ci-après « la Collectivité ».

## Préambule

L'Auteur a conçu et développé à titre personnel, avec l'aide d'outils d'intelligence artificielle, le logiciel Rendevo :
une application de prise de rendez-vous en ligne, utilisée notamment pour les rendez-vous ponctuels d'accompagnement
musical. La Collectivité, qui exploite le
Conservatoire de Montluçon, souhaite l'utiliser. L'Auteur accepte qu'elle l'utilise **gratuitement et durablement**, sans lui
en transférer la propriété. La présente convention fixe ce cadre ; la licence d'utilisation (fichier `LICENSE`, annexe 1)
fixe le détail des droits.

## Article 1 - Objet

La convention organise l'utilisation du logiciel Rendevo par la Collectivité : propriété, licence, hébergement, données,
continuité et responsabilité. Les mots définis dans la licence (Logiciel, Documentation, Version, Données, Bénéficiaires…)
ont le même sens ici.

## Article 2 - Propriété du Logiciel

2.1. L'Auteur déclare avoir développé le Logiciel à titre personnel, de sa propre initiative, sur son temps personnel et
avec ses moyens propres, en dehors des missions de son poste et sans instruction de la Collectivité (déclaration en
annexe 2).

2.2. La Collectivité en prend acte et **reconnaît que l'Auteur est et reste titulaire de tous les droits** de propriété
intellectuelle sur le Logiciel et la Documentation. Pour autant que de besoin, elle convient que ces droits ne lui sont pas
dévolus (« stipulation contraire » au sens de l'article L113-9 du code de la propriété intellectuelle).[^1]

2.3. La Collectivité ne reçoit que les droits d'utilisation prévus par la licence. Aucun droit n'est cédé.

## Article 3 - Licence et gratuité

3.1. L'Auteur concède à la Collectivité la licence d'utilisation jointe en annexe 1 : droit d'utilisation **gratuit,
durable et non exclusif**, pour les besoins du Conservatoire de Montluçon, avec le droit de faire modifier et maintenir le
Logiciel par la DSI ou un prestataire.

3.2. La convention et la licence sont conclues **sans aucune contrepartie financière**, dans un sens comme dans l'autre.
L'Auteur ne reçoit ni rémunération, ni indemnité, ni remboursement de frais au titre du Logiciel.

## Article 4 - Hébergement et exploitation

4.1. Le Logiciel est hébergé sur les serveurs de la DSI de la Collectivité, qui en assure l'installation, les mises à
jour, les sauvegardes et la supervision, à l'aide des guides fournis (`docs/exploitation/`).

4.2. L'Auteur peut proposer de nouvelles Versions et des corrections, **au mieux de ses disponibilités et sans
engagement de délai ni de service**. La Collectivité décide seule de les installer.

## Article 5 - Versions et code source

5.1. À chaque Version, l'Auteur remet à la Collectivité l'archive d'installation, l'**archive du code source complet**, la
Documentation à jour, le journal des versions, les empreintes de contrôle et le fichier `THIRD-PARTY-NOTICES.md`.

5.2. La Collectivité conserve une copie de référence de chaque Version dans un dépôt qu'elle contrôle
([DÉPÔT DE LA COLLECTIVITÉ]). Chaque remise est consignée par un bordereau (modèle en annexe 3).

## Article 6 - Continuité et reprise par un tiers

6.1. La Collectivité peut, **à tout moment**, faire modifier, maintenir et héberger le Logiciel par la DSI ou par un
prestataire de son choix, notamment si l'Auteur n'est plus disponible, dans les conditions de la licence.

6.2. Le dépôt contient un guide de reprise (`docs/reprise-developpeur.md`) et les tests automatisés nécessaires.

6.3. La fin du contrat de travail de l'Auteur avec la Collectivité, son indisponibilité ou son décès ne mettent pas fin
aux droits de la Collectivité.

## Article 7 - Données personnelles

7.1. Les Données appartiennent à la Collectivité, **responsable de traitement** au sens du RGPD. Elle peut les exporter à
tout moment dans des formats ouverts (CSV, JSON).

7.2. Par défaut, l'Auteur **n'a accès à aucune Donnée de production**. Si un accès devenait nécessaire, il ferait l'objet
d'un avenant conforme à l'article 28 du RGPD, après avis du DPO et du RSSI.

## Article 8 - Sécurité

8.1. La Collectivité décide de la mise en service, après l'homologation qu'elle juge nécessaire (RSSI) et l'avis de son
DPO. Les mesures de sécurité et leurs limites connues sont décrites dans `docs/securite/mesures.md`.

8.2. La Collectivité sait que le Logiciel a été produit avec l'aide d'outils d'IA par une personne qui n'est pas un
professionnel du développement, et qu'il n'a pas fait l'objet d'un audit indépendant à la date de signature.

8.3. L'Auteur informe la DSI dès qu'il a connaissance d'une vulnérabilité, et propose une correction au mieux.

## Article 9 - Responsabilité

9.1. Le Logiciel est fourni gratuitement, **en l'état**, sans garantie ni obligation de support, dans les limites permises
par la loi (la faute lourde et le dol ne sont pas exclus).

9.2. La responsabilité de l'Auteur, s'il en est retenu une, est limitée à [PLAFOND DE RESPONSABILITÉ], sauf faute lourde ou
dol.

9.3. La Collectivité, responsable du service et des Données, répond des réclamations des usagers et des tiers liées à son
exploitation du Logiciel.

## Article 10 - Durée et fin

10.1. La convention est conclue pour une durée indéterminée. Chaque partie peut y mettre fin par lettre, avec un préavis de
trois mois.

10.2. La fin de la convention ne met pas fin à la licence, qui suit ses propres règles (durée, résiliation pour
manquement grave, période de transition de six mois, export des Données).

## Article 11 - Entrée en vigueur ; période avant la signature

11.1. La convention et la licence entrent en vigueur à la date de la dernière signature, une fois accomplies les
formalités internes de la Collectivité (décision ou délibération autorisant la signature, si ses règles l'exigent).[^2]

11.2. Avant cette date, le Logiciel peut être installé par la DSI **en recette uniquement, avec des données fictives**, pour
évaluation. Aucune mise en production n'a lieu avant la signature.

## Article 12 - Droit applicable et différends

Le droit français s'applique. Les parties cherchent d'abord une solution amiable. À défaut, le litige est porté devant la
juridiction compétente selon les règles d'ordre public.[^3]

---

## Signatures

Fait à [LIEU DE SIGNATURE], le [DATE], en deux exemplaires.

| Pour l'Auteur | Pour la Collectivité |
|---|---|
| [NOM Prénom DE L'AUTEUR] | [NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ] |
| Signature précédée de « Lu et approuvé » : | Signature et cachet : |

---

## Annexe 1 - Licence d'utilisation

Le texte de la licence est le fichier [`LICENSE`](../../LICENSE) à la racine du dépôt, dans sa version
[NUMÉRO DE VERSION DE LA LICENCE], paraphé et joint à la présente convention.

## Annexe 2 - Déclaration de l'Auteur

Je soussigné(e) [NOM Prénom DE L'AUTEUR], [INTITULÉ DU POSTE DE L'AUTEUR] à [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ],
déclare sur l'honneur que le logiciel Rendevo a été développé :

- à titre personnel et de ma propre initiative ;
- sur mon temps personnel, en dehors de mon temps de service ;
- avec mes moyens propres (ordinateur et abonnements personnels) ;
- en dehors des missions de mon poste et sans instruction de mon employeur.

Fait à [LIEU DE SIGNATURE], le [DATE]. Signature :

## Annexe 3 - Bordereau de remise d'une version

| Rubrique | Valeur |
|---|---|
| Version | [NUMÉRO DE VERSION] |
| Date de remise | [DATE] |
| Archives remises | `resco-<version>.tar.gz`, `resco-<version>-source.tar.gz` |
| Empreintes (`SHA256SUMS`) | à transmettre par un second canal (courriel distinct, par exemple) |
| Changements | voir `CHANGELOG.md` |
| Déposée dans | [DÉPÔT DE LA COLLECTIVITÉ] |
| Remis par / reçu par | [NOM] / [NOM, DSI] |

---

## Champs à remplir

| Champ | Par qui |
|---|---|
| [NOM Prénom DE L'AUTEUR], [ADRESSE DE L'AUTEUR], [INTITULÉ DU POSTE DE L'AUTEUR] | L'Auteur |
| [DÉNOMINATION EXACTE DE LA COLLECTIVITÉ] (Ville de Montluçon ou Montluçon Communauté ?), [ADRESSE DE LA COLLECTIVITÉ] | La Collectivité |
| [NOM ET FONCTION DE L'AUTORITÉ SIGNATAIRE DE LA COLLECTIVITÉ] | La Collectivité |
| [DÉPÔT DE LA COLLECTIVITÉ] | La DSI |
| [PLAFOND DE RESPONSABILITÉ] | Les deux parties, avec le service juridique |
| [NUMÉRO DE VERSION DE LA LICENCE], [NUMÉRO DE VERSION], [LIEU DE SIGNATURE], [DATE], [NOM] | À la signature ou à la remise |

---

## Notes à l'attention du service juridique (à retirer du texte signé)

Les articles de loi cités n'ont pas pu être vérifiés sur Légifrance pendant la rédaction : merci de les contrôler sur la
version en vigueur.

[^1]: L'article L113-9 du code de la propriété intellectuelle attribue à l'employeur les droits patrimoniaux sur un
    logiciel créé par un employé « dans l'exercice de ses fonctions ou d'après les instructions de son employeur », sauf
    dispositions statutaires ou stipulations contraires ; son dernier alinéa l'étend aux agents des collectivités
    publiques, contractuels compris. L'Auteur déclare que ces conditions ne sont pas réunies (article 2.1) ;
    l'article 2.2 est une précaution. Autres points à examiner : la protection par le droit d'auteur d'un code produit avec
    l'aide d'une IA est incertaine (la licence, article 2.4, donne aux restrictions une valeur contractuelle) ; la
    communication éventuelle du code source détenu par la Collectivité au titre du code des relations entre le public et
    l'administration (codes sources mentionnés à l'article L300-2 ; réserve des droits de propriété intellectuelle de
    l'article L311-4).
[^2]: Une licence gratuite assortie de conditions peut nécessiter une délibération plutôt qu'une simple décision par
    délégation (par exemple article L2122-22, 9°, du code général des collectivités territoriales pour une commune) :
    à apprécier selon la collectivité concernée.
[^3]: Les parties ne peuvent pas choisir entre juridictions administrative et judiciaire. Pour les contestations sur
    l'application de l'article L113-9, et pour les actions relatives à la propriété littéraire et artistique
    (article L331-1), des règles de compétence particulières s'appliquent (voir l'article 18.3 de la licence).
