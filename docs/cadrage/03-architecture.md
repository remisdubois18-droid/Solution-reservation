# Rendevo — Architecture proposée et plan

> Statut : **proposition v0.2, à valider** par le porteur, puis par la DSI, le RSSI et le DPO.
> S'appuie sur [`01-exigences.md`](01-exigences.md) et sur l'étude [`02-etude-options.md`](02-etude-options.md).
> v0.2 (15/10/2026) : Symfony est remplacé par Python/Django, à la demande du porteur : la technologie doit aller avec Debian et rester simple à modifier avec l'IA. Le plan est resserré.
> 16/10/2026 : connexion facultative des agents par l'annuaire de la collectivité (LDAP / Active Directory), conçue dans [`05-connexion-annuaire.md`](05-connexion-annuaire.md) : sections 1 et 2, « Comptes et droits », « Flux vers l'annuaire », réversibilité, plan et risques.
> 16/10/2026 : connexion facultative des agents par le compte Microsoft de la collectivité (OpenID Connect, Entra ID), conçue dans [`06-connexion-oidc.md`](06-connexion-oidc.md) : schéma, « Comptes et droits », « Flux vers Microsoft », réversibilité, plan.

## 1. Décision proposée

**Construire une application sur mesure, avec le moins de composants possible, presque tous fournis par Debian :**

| Brique | Choix | Origine | Qui met à jour |
|---|---|---|---|
| Système | Debian 13 | DSI | DSI |
| Langage | **Python 3.13** | Paquet Debian (installé de base) | DSI, par les mises à jour Debian |
| Base de données | **PostgreSQL** | Paquet Debian | DSI |
| Serveur web | nginx (ou le frontal de la DSI) | Paquet Debian | DSI |
| Framework | **Django 5.2 LTS** | Site officiel Django, livré dans l'archive de l'application | Mainteneur désigné, avec l'IA (section 4) ; mise à jour proposée automatiquement |
| Autres bibliothèques Python | Le strict minimum, listé dans `requirements.in` : pilote PostgreSQL, hachage Argon2, serveur d'application (gunicorn), codes QR (segno) ; pour la connexion facultative par l'annuaire, un client LDAP pur Python (`ldap3`) | Idem | Idem |
| Interface | Gabarits Django + CSS + un peu de JavaScript natif, **sans outil de compilation** | Code de l'application | — |
| Tâches planifiées | Timers systemd | Debian | — |

### Pourquoi Python/Django

- **Aligné sur Debian.** Python est présent sur tout serveur Debian. PostgreSQL et nginx sont des paquets standard.
- **Simple à lire et à modifier avec l'IA.** Python est le langage le plus lisible pour un non-développeur. Django est l'un des frameworks les mieux connus des IA, et son organisation est conventionnelle : un futur développeur s'y retrouve tout de suite.
- **Complet, donc moins de code à risque.** Django fournit en standard sessions, protection CSRF, hachage des mots de passe, formulaires, e-mails, traductions, migrations de base et tests. Un outil « plus léger » (Flask, Express, PHP sans framework) obligerait à réécrire ces protections soi-même : plus de code, plus de risques, plus de maintenance.
- **Interdiction des chevauchements gérée nativement** avec PostgreSQL (contrainte d'exclusion, ENF-05).

### Pourquoi Django vient du site officiel et non de Debian

Debian 13 fournit Django **4.2**, dont le support officiel s'est arrêté en avril 2026. Debian en assure seul la maintenance de sécurité. Or, le 15/10/2026, son suivi de sécurité montre plusieurs failles de 2026 encore ouvertes pour Debian 13, marquées « no-dsa » : aucun correctif dédié n'est prévu. Ce n'est pas suffisant pour une application exposée sur Internet avec des données de mineurs.

On utilise donc **Django 5.2 LTS** du site officiel, maintenu jusqu'au **30/04/2028**. Il est livré dans l'archive de chaque version de l'application : le serveur n'a pas besoin d'Internet. La montée vers la LTS suivante (6.2, prévue en avril 2027) se fera dans la fenêtre avril 2027 → avril 2028. Le code est écrit sans fonctions obsolètes pour que ce passage reste léger.

### Alternatives écartées

| Option | Motif |
|---|---|
| Node.js (aperçu 0.2.1) | Aucun code serveur n'existe. Node.js 24 n'est plus maintenu en avril 2028, et aucun framework Node n'a de version à support long : il faut assembler 10 à 15 bibliothèques indépendantes. |
| Symfony (PHP) | Équivalent sur le fond, mais plus lourd : beaucoup de fichiers de configuration, plus de 50 paquets à suivre. Moins simple à lire pour un non-développeur. |
| Django de Debian (4.2) | Correctifs de sécurité en retard (voir plus haut). |

## 2. Vue d'ensemble

```text
 Familles (Internet)            Agents (Internet, double authentification)
        │                                   │
        └──────────── HTTPS 443 ────────────┘
                          │
            Frontal DSI ou nginx (TLS, en-têtes de sécurité)
                          │
        ┌─────────────────┴───────────────────────────────┐
        │ VM Debian 13                                    │
        │  gunicorn ── application Django Rendevo       │
        │     ├─ parcours public + page intégrable        │
        │     ├─ lien personnel des familles              │
        │     ├─ espace agents (agenda, admin, rapports)  │
        │     └─ export CSV/JSON                          │
        │  Timers systemd : file d'e-mails, rappels,      │
        │                   récapitulatifs, purge RGPD    │
        │  PostgreSQL (local)                             │
        │  Connexion par l'annuaire (facultative) ────────┼──► Annuaire DSI (un contrôleur,
        │                                                 │    LDAPS sortant, IPv4)
        │  Connexion Microsoft (facultative) ─────────────┼──► login.microsoftonline.com:443
        │                                                 │    (HTTPS sortant, direct ou par le proxy DSI)
        └──────┬────────────────────────┬─────────────────┘
               │                        │
          Relais SMTP DSI        Sauvegarde DSI (copies pg_dump)
```

La recette (tests avant chaque mise à jour) tourne sur la même VM, avec une base et une adresse distinctes, si la DSI ne fournit pas une VM séparée.

Les flux vers l'annuaire et vers Microsoft n'existent que si la fonction correspondante est configurée (`RESCO_LDAP_URI`, `RESCO_OIDC_ISSUER` ; voir « Flux vers l'annuaire » et « Flux vers Microsoft » en section 3) ; sans ces fonctions facultatives, la VM n'a besoin que du relais SMTP et de la sauvegarde. Chacune fait l'objet d'un courrier à la DSI distinct de la demande d'hébergement ([`05-connexion-annuaire.md`](05-connexion-annuaire.md), §19.1 ; [`06-connexion-oidc.md`](06-connexion-oidc.md), §7).

## 3. Points de conception qui répondent aux exigences

### Intégrité des réservations (EF-04, ENF-05)
- Contrainte PostgreSQL d'exclusion sur (professeur, plage horaire) pour les rendez-vous non annulés : deux réservations simultanées sur le même créneau ne peuvent pas aboutir toutes les deux, même en cas de bug applicatif.
- Les horaires d'ouverture, les fermetures et l'horizon sont vérifiés dans la même transaction.
- En cas de conflit, la saisie de la famille est conservée et les créneaux libres sont proposés de nouveau.

### Modifications et historique (EF-13)
- Numéro de version sur chaque rendez-vous : une modification faite sur une version périmée est refusée avec un message clair.
- Table d'historique : qui, quand, quoi (anciennes et nouvelles valeurs), y compris les actions des familles par leur lien.

### Lien personnel des familles (EF-06)
- Jeton aléatoire de 256 bits, valable pour un seul rendez-vous, révocable. La table des liens ne garde que sel et empreinte ; le jeton est recalculable avec une clé du serveur dédiée (`RESCO_LINK_KEY`), et le texte des e-mails (qui contient le lien) est effacé de la file après envoi.
- Ouvrir le lien affiche le rendez-vous sans rien modifier. Déplacer ou annuler demande un clic de confirmation : les antivirus de messagerie qui ouvrent les liens automatiquement ne peuvent rien annuler.
- Délai limite de modification paramétrable.

### Notifications (EF-15 à EF-17)
- Chaque e-mail est enregistré dans une file en base, **dans la même transaction** que l'action qui le provoque. Une panne SMTP retarde l'envoi sans jamais perdre la réservation.
- Un timer envoie la file toutes les minutes avec réessais. Chaque message a une clé unique : il ne peut partir deux fois. Après une restauration, une commande marque comme traités les messages antérieurs à la sauvegarde.
- Chaque professeur choisit : e-mail à chaque événement, récapitulatif quotidien (heure paramétrable), ou les deux.

### Comptes et droits (EF-10, EF-11)
- Mots de passe hachés (Argon2id), double authentification obligatoire par application d'authentification (TOTP, standard ouvert), verrouillage progressif après plusieurs échecs, réinitialisation par e-mail.
- Rôles Lecteur, Professeur, Gestionnaire, Administrateur ; périmètre par professeur ; habilitation « coordonnées » séparée (aucune / ses élèves / toutes). Les droits sont vérifiés côté serveur à chaque requête et couverts par des tests automatiques.
- **Connexion par l'annuaire de la collectivité (facultative).** Chaque compte a un mode de connexion, choisi par l'administrateur : **local** (ci-dessus) ou **annuaire** (LDAP / Active Directory). Un agent de l'annuaire se connecte sur une page dédiée avec le mot de passe de sa session Windows **et** le code de son application d'authentification ; le code est vérifié **avant** que le mot de passe parte vers l'annuaire. Pour un nouveau compte de l'annuaire, la première connexion passe par un lien reçu par e-mail. L'application ne conserve jamais ce mot de passe ; elle retient l'identifiant immuable de l'entrée d'annuaire (`objectGUID` ou `entryUUID`), qui la retrouve à chaque connexion.
- Les rôles, périmètres et habilitations restent **décidés dans l'application**, jamais déduits des groupes de l'annuaire (un groupe ne sert qu'à autoriser la connexion). Il reste toujours **au moins un administrateur actif en compte local** (l'application l'impose depuis la version 1.0.0, qui permet un administrateur relié à l'annuaire) : c'est le compte de secours si l'annuaire tombe.
- Sans `RESCO_LDAP_URI`, la fonction n'existe pas (aucune page de connexion par l'annuaire, aucun lien ni texte, aucun choix de mode ; seule exception : un compte resté relié garde son mode affiché sur sa fiche, et l'administrateur peut toujours le repasser en local). Un seul fichier connaît LDAP (`accounts/directory.py`).
- **Connexion par le compte Microsoft de la collectivité (facultative)**, sur le même modèle : troisième mode de connexion, **compte Microsoft** (OpenID Connect, Microsoft Entra ID). L'agent saisit son mot de passe sur la page de Microsoft : l'application ne le voit jamais. Le code de l'application d'authentification reste demandé par défaut. Le compte est retrouvé par l'ID d'objet et l'ID du locataire, jamais par l'adresse e-mail ; la première connexion passe par un lien reçu par e-mail, avec une authentification Microsoft faite pendant la tentative. Sans `RESCO_OIDC_ISSUER`, la fonction n'existe pas. Un seul fichier parle au fournisseur (`accounts/oidc.py`). Conception : [`06-connexion-oidc.md`](06-connexion-oidc.md) ; exploitation : `docs/exploitation/connexion-oidc.md`.

### Flux vers l'annuaire (facultatif)
- **Sortant seulement** : la VM vers **un** contrôleur de l'annuaire désigné par son nom DNS, TCP 636 (LDAPS) ou 389 avec StartTLS imposé, en IPv4 ; aucun flux entrant. Le certificat du contrôleur est vérifié avec la seule autorité fournie par la DSI.
- **Compte de service en lecture seule** (recherche d'une entrée par son identifiant) ; son mot de passe est dans le fichier de configuration du serveur, jamais en base.
- **Protection de l'annuaire** : aucun mot de passe n'est envoyé sans code de double authentification valable ; après un nombre limité de mots de passe refusés, l'accès d'un compte par l'annuaire est suspendu, pour que l'application ne provoque pas à elle seule le verrouillage de ce compte dans l'annuaire (valeurs : `docs/exploitation/annuaire-ldap.md`, §6.1).
- **Annuaire en panne** : les comptes de l'annuaire sont refusés avec un message clair, sans jamais basculer sur un mot de passe local ; les comptes locaux et le site des familles fonctionnent normalement ; le contrôle de santé (`/sante`) ne passe pas en erreur.
- **Forme à privilégier** pour une machine exposée à Internet : un contrôleur en lecture seule ou un relais en zone intermédiaire. La variante est choisie par écrit avec la DSI et le RSSI avant tout déploiement (porte G0 de la conception, section 19).

### Flux vers Microsoft (facultatif)
- **Sortant seulement** : la VM vers `login.microsoftonline.com`, TCP 443 (HTTPS), directement ou par le proxy de la DSI (`RESCO_OIDC_PROXY`, tunnel `CONNECT`, TLS de bout en bout) ; aucun flux entrant. Certificat vérifié avec le magasin du système (ou l'autorité d'inspection de la DSI).
- Aucune permission Microsoft Graph, aucune API Microsoft appelée : seulement la découverte, les clés de signature et l'échange du code. Secret client dans le fichier de configuration du serveur, jamais en base.
- **Microsoft injoignable** : les comptes Microsoft sont refusés avec un message clair ; les comptes locaux (dont au moins un administrateur) et le site des familles fonctionnent normalement ; `/sante` ne passe pas en erreur. Détail : `docs/exploitation/connexion-oidc.md`, §2.

### Anti-robot (EF-05)
- Preuve de travail inspirée du protocole public ALTCHA, réécrite pour ce projet (`core/antirobot.py`) : un petit calcul fait automatiquement par le navigateur, vérifié par le serveur. Invisible pour la famille, sans service tiers, sans composant ALTCHA embarqué (voir `THIRD-PARTY-NOTICES.md`, §7.2).
- Complété par un champ piège invisible et une limitation de débit par adresse IP réelle.

### Intégration dans n'importe quel site (EF-09)
- Un bloc HTML à coller : une `iframe` + un petit script facultatif qui ajuste la hauteur automatiquement. Fonctionne avec WordPress, Drupal, Joomla, un site statique ou tout autre CMS.
- La liste des sites autorisés à intégrer la page est réglée par l'administrateur (en-tête `frame-ancestors`).

### Rapports (EF-19)
- Rapports standard (réservations par période, professeur, instrument ; présence ; annulations). La classe n'est plus demandée depuis la version 0.5.0 : son rapport est retiré, ses anciennes valeurs restent dans l'export complet.
- Générateur de rapports pour la direction (période, filtres, regroupements, indicateurs), rapports enregistrés et réutilisables.
- Export tableur (CSV lisible par Excel et LibreOffice). Aucune coordonnée dans les rapports.

### Conservation (EF-20)
- Purge ou anonymisation automatique chaque nuit selon les durées validées par le DPO. Les statistiques anonymes restent disponibles.
- Proposition de départ à valider : coordonnées et identité supprimées 12 mois après le rendez-vous ; journaux techniques et de sécurité conservés 12 mois.

### Réversibilité : changer une brique sans tout refaire (ENF-01)

| Si demain on veut changer… | Ce qui le permet |
|---|---|
| d'hébergement (autre VM, autre collectivité, cloud) | Composants standard Debian, procédure d'installation écrite, sauvegarde PostgreSQL portable. |
| de base de données | SQL standard via l'ORM de Django ; seule la contrainte anti-chevauchement est propre à PostgreSQL et documentée. |
| d'outil de réservation | Export complet CSV/JSON documenté (EF-22). |
| de mode de connexion des agents | Mode choisi compte par compte (local, annuaire ou compte Microsoft) ; « Repasser en local » en un geste ; fonctions annuaire et Microsoft retirables (procédures : `docs/exploitation/annuaire-ldap.md`, §16, et `docs/exploitation/connexion-oidc.md`, §11) ; un autre fournisseur OpenID Connect (ProConnect…) s'ajoute dans le seul fichier `accounts/oidc.py` (jamais essayé). |
| de bibliothèque LDAP | `ldap3` n'est utilisée que par `accounts/directory.py` : la remplacer (autre bibliothèque ou petit client écrit pour le projet) ne touche que ce fichier. |
| de personne pour la maintenance | Code Django conventionnel, tests automatiques, guide de reprise, droit de faire modifier prévu par la convention. |
| de site web hôte | Intégration par iframe, indépendante du CMS. |

## 4. Qualité, sécurité et maintenance à 0 €

Le code est écrit par l'IA. Pour qu'il reste fiable et reprenable :
- **Tests automatiques** à chaque modification : règles métier, droits, concurrence (deux réservations simultanées), parcours complets dans un vrai navigateur, contrôles d'accessibilité automatisés.
- **Intégration continue gratuite** (GitHub Actions) dans un conteneur **Debian 13 identique à la production** : tests, analyse statique, vérification des failles connues des bibliothèques, scan de sécurité automatisé (OWASP ZAP « baseline », dans une tâche séparée sur la machine du service, contre l'application derrière le vrai nginx : `scripts/zap/`) ; une tâche séparée teste la connexion par l'annuaire contre un vrai serveur OpenLDAP.
- **Mises à jour assistées** : propositions automatiques de mise à jour (Dependabot), testées par l'intégration continue.
- **Livraison en archive prête à installer** : une commande installe la nouvelle version, une autre revient à la précédente.
- **Documentation** : guide d'installation, guide d'exploitation (sauvegarde, restauration, supervision), guide de reprise pour un développeur, guide utilisateur par rôle.

### Modèle de maintenance minimal

| Qui | Quoi | Charge estimée |
|---|---|---|
| DSI | Mises à jour Debian (Python, PostgreSQL, nginx), sauvegardes, supervision, certificats. | Comme tout serveur. |
| Mainteneur désigné (agent de la DSI ou prestataire), avec l'IA ; le porteur contribue « au mieux », sans obligation | Valider les mises à jour de Django proposées automatiquement (environ une par mois), une fois les tests au vert ; installer en recette puis en production avec le guide (la DSI seule installe en production). | Environ 1 h par mois. |
| Mainteneur désigné, avec l'IA | Passage à Django 6.2 LTS entre avril 2027 et avril 2028. | Une à deux journées. |

**Risque résiduel à écrire dans l'homologation :** une seule personne, non développeuse, sans suppléant, porte l'application. Parade : désigner un mainteneur (agent de la DSI ou prestataire) avant la mise en ligne (recommandé), et la licence donne à la collectivité le droit de faire maintenir le code par un tiers, avec une documentation suffisante pour cela.

## 5. Propriété du code, licence et convention avec la collectivité

**Décision du porteur (16/10/2026) :** le produit n'appartient pas à la collectivité ; elle a seulement le droit de l'utiliser gratuitement. Le code, la documentation, les textes et le schéma de données restent la **propriété exclusive du porteur** (ENF-02). Il n'y a donc **ni licence libre (ni MIT, ni GPL), ni cession**. Les composants tiers (Django, psycopg, etc.) gardent leur propre licence (`THIRD-PARTY-NOTICES.md`). Le dépôt GitHub est privé.

Le porteur étant **agent contractuel de la collectivité**, la licence s'accompagne d'une **convention écrite** : l'article L113-9 du code de la propriété intellectuelle donne en principe à l'employeur les droits sur un logiciel créé par un agent « dans l'exercice de ses fonctions ou d'après les instructions de son employeur », sauf stipulation contraire. Le porteur y déclare avoir développé le logiciel à titre personnel, sur son temps personnel, hors de ses missions et sans instruction, et la collectivité reconnaît qu'il en reste propriétaire. Les textes sont dans `docs/juridique/` (guide : `docs/juridique/README.md`) et `LICENSE`, et **doivent être relus par le service juridique de la collectivité** avant signature.

Contenu de la licence et de la convention :

1. **Droit d'utilisation gratuit et durable**, non exclusif, pour la durée de protection des droits, irrévocable sauf manquement grave non réparé ; limité aux besoins du Conservatoire de Montluçon. Pas de vente, de publication, de sous-licence ni de mise à disposition d'autres organismes sans accord écrit du porteur.
2. **Droit de faire modifier, maintenir et héberger** le code par la DSI ou un prestataire, à tout moment, notamment si le porteur n'est plus disponible.
3. **Remise du code source et de la documentation** à chaque version, avec un bordereau, dans un dépôt contrôlé par la collectivité.
4. **Gratuité** : aucune somme versée, dans un sens comme dans l'autre.
5. **Absence de garantie et limitation de responsabilité** du porteur ; aucune obligation de support (propositions de versions et de corrections « au mieux »).
6. **Données** : la collectivité en est propriétaire et responsable de traitement ; export complet en formats ouverts. Par défaut, le porteur n'accède à aucune donnée de production (un accès éventuel passerait par un avenant conforme à l'article 28 du RGPD).
7. **Sécurité** : la collectivité décide de la mise en service après son homologation (RSSI) et l'avis du DPO.

**Ordre des étapes :** relecture juridique, formalités internes de la collectivité (décision ou délibération si ses règles l'exigent), signature, ouverture. Avant la signature, la DSI peut installer le logiciel en recette avec des données fictives ; rien ne s'ouvre en production avant la signature.

## 6. Plan

Le développement est rapide : **de l'ordre d'une à deux semaines de travail** pour tout le périmètre, générateur de rapports compris, avec les tests. L'aperçu 0.2.1 a été fait en quelques jours parce qu'il simulait le serveur ; le vrai serveur (sécurité, concurrence, e-mails, droits, purge, tests) représente plusieurs fois plus de code, mais reste une affaire de jours pour l'IA.

**Ce qui prend du temps, ce sont les étapes qui dépendent de personnes :**

| Étape | Qui | Durée typique |
|---|---|---|
| Développement complet et tests | IA | 1 à 2 semaines |
| Mise à disposition de la VM, du SMTP, du DNS, des certificats | DSI | Variable : à demander **tout de suite** |
| Essais par les agents en recette, corrections | Agents + IA | 1 semaine |
| Revue de sécurité, mentions RGPD, registre, déclaration d'accessibilité (rédigées par l'IA, validées par le RSSI et le DPO) | RSSI, DPO | 1 à 2 semaines, en parallèle |
| Décision d'homologation (provisoire 6 mois possible) | Autorité de la collectivité | Variable |
| Relecture juridique et signature de la licence et de la convention | Collectivité (juridique) + porteur | Variable : à engager **tôt**, nécessaire avant l'ouverture |

Une ouverture **début décembre 2026** est possible si la DSI fournit la VM vers le 20 novembre. La connexion par l'annuaire de la collectivité et la connexion par le compte Microsoft sont les seules fonctions repoussées, parce qu'elles dépendent de la DSI (la seconde est livrée elle aussi inactive tant que `RESCO_OIDC_ISSUER` est vide, et s'active d'après `docs/exploitation/connexion-oidc.md`, §3 et §7). Pour l'annuaire : son code est écrit et livré **inactif tant que `RESCO_LDAP_URI` est vide** ; il n'est activé qu'après les portes de décision G0 (réponses écrites de la DSI et du RSSI), G1 (éléments techniques fournis) et G2 (recette sur l'annuaire de la DSI) : voir la section 19 de [`05-connexion-annuaire.md`](05-connexion-annuaire.md). La demande d'hébergement n'en dépend pas, et le courrier à la DSI sur l'annuaire part séparément, après l'accord d'hébergement.

## 7. Risques principaux

| Risque | Effet | Parade |
|---|---|---|
| Pas de suppléant, porteur non développeur | Application qui vieillit sans correctifs | Mises à jour automatisées et testées, documentation de reprise, convention avec droit de faire maintenir par un tiers. |
| Code produit par IA sans relecture humaine | Faille non détectée | Tests automatiques poussés, scans, revue par le RSSI ; test d'intrusion dès qu'un budget existe. |
| Propriété du code floue | Refus d'hébergement ou litige | Licence et convention signées avant la mise en production (section 5). |
| VM livrée trop tard | Ouverture repoussée | Demande DSI immédiate. |
| Formulaire ouvert à tous sans quota | Agenda rempli de fausses réservations | Anti-robot (un ralentisseur, pas une barrière), limitation de débit par IP (adresses IPv6 regroupées par /64), annulation individuelle par un agent ; l'annulation en lot par adresse e-mail reste à construire. Quota par e-mail activable plus tard en paramètre, désactivé par défaut. |
| Réputation de l'adresse d'envoi | E-mails classés en indésirables | Sous-domaine d'envoi avec SPF, DKIM et DMARC. |
| Connexion par l'annuaire (facultative) : une application exposée à Internet reçoit des mots de passe de domaine et ouvre un flux vers l'annuaire interne | Mots de passe captés si l'application était compromise ; point d'appui vers le réseau interne | Fonction désactivée par défaut ; code de double authentification vérifié avant tout envoi ; mot de passe jamais conservé ; flux sortant limité à un contrôleur ; interrupteurs d'arrêt pour l'exploitant et la DSI ; décision écrite du RSSI avant tout déploiement (porte G0) ; OIDC recommandé à terme (l'application ne verrait plus le mot de passe). |
