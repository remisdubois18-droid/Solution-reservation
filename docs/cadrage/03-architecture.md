# PRJ-RESCO — Architecture proposée et plan

> Statut : **proposition v0.1, à valider** par l'administrateur fonctionnel, puis par la DSI, le RSSI et le DPO.
> S'appuie sur [`01-exigences.md`](01-exigences.md) et sur l'étude [`02-etude-options.md`](02-etude-options.md).

## 1. Décision proposée

**Construire une application sur mesure, avec des briques libres, standard et remplaçables :**

| Brique | Choix | Pourquoi |
|---|---|---|
| Système | Debian 13 (DSI) | Distribution suivie jusqu'au 30/06/2030. Les mises à jour de sécurité de PHP, PostgreSQL et nginx viennent de Debian, appliquées par la DSI comme pour ses autres serveurs. |
| Langage et framework | PHP 8.4 + **Symfony 7.4 LTS** | Correctifs de sécurité jusqu'au **30/11/2029** : environ 3 ans sans montée de version majeure obligatoire. Framework complet (sécurité, formulaires, e-mails, tâches planifiées, limitation de débit). PHP est le langage web le plus répandu chez les prestataires et dans les DSI de collectivités. |
| Base de données | **PostgreSQL** (version de Debian 13) | Standard libre, sauvegardes classiques (`pg_dump`). Une contrainte d'exclusion interdit physiquement deux rendez-vous qui se chevauchent pour un même professeur. |
| Interface | Pages produites par le serveur (gabarits Twig) + un peu de JavaScript natif, **sans outil de compilation** | Pas de chaîne Node.js qui vieillit. Le parcours fonctionne même si le JavaScript échoue, ce qui aide l'accessibilité. Le design et les parcours de l'aperçu 0.2.1 sont repris comme maquette validée. |
| Serveur web | nginx + PHP-FPM, ou le frontal existant de la DSI | Configuration standard. |
| Tâches planifiées | Timers systemd | Rappels, envoi des e-mails en attente, récapitulatif des professeurs, purge RGPD. |
| Messagerie | Relais SMTP de la DSI | Aucun service tiers. |
| Anti-robot | ALTCHA (licence MIT), hébergé sur le serveur | Invisible, sans tiers, remplaçable. |
| Double authentification | Application d'authentification (TOTP), standard ouvert | Fonctionne avec n'importe quelle application (FreeOTP, Aegis, Google/Microsoft Authenticator…). |

### Pourquoi plus Node.js

L'aperçu 0.2.1 était en Node.js, mais aucun code serveur n'existe ; il n'y a donc rien à jeter. Pour durer 10 ans avec une maintenance minimale, Node.js a deux inconvénients :
- Node.js 24 n'est plus maintenu après avril 2028 ;
- aucun framework Node.js n'a de version à support long : il faut assembler 10 à 15 bibliothèques indépendantes (sessions, CSRF, migrations, e-mails…), chacune avec son propre rythme de mises à jour.

Django (Python) est une alternative équivalente, mais sa version à support long actuelle s'arrête dès avril 2028. On le préférera seulement si le futur repreneur travaille en Python.

## 2. Vue d'ensemble

```text
 Familles (Internet)            Agents (Internet, double authentification)
        │                                   │
        └──────────── HTTPS 443 ────────────┘
                          │
            Frontal DSI ou nginx (TLS, en-têtes de sécurité)
                          │
        ┌─────────────────┴──────────────────────────────┐
        │ VM Debian 13                                    │
        │  PHP-FPM ── application Symfony PRJ-RESCO       │
        │     ├─ parcours public + page intégrable        │
        │     ├─ lien personnel des familles              │
        │     ├─ espace agents (agenda, admin, rapports)  │
        │     └─ export CSV/JSON                          │
        │  Timers systemd : file d'e-mails, rappels,      │
        │                   récapitulatifs, purge RGPD    │
        │  PostgreSQL (local)                             │
        └──────┬────────────────────────┬─────────────────┘
               │                        │
          Relais SMTP DSI        Sauvegarde DSI (copies pg_dump)
```

La recette (tests avant chaque mise à jour) tourne sur la même VM, avec une base et une adresse distinctes, si la DSI ne fournit pas une VM séparée.

## 3. Points de conception qui répondent aux exigences

### Intégrité des réservations (EF-04, ENF-05)
- Contrainte PostgreSQL d'exclusion sur (professeur, plage horaire) pour les rendez-vous non annulés : deux réservations simultanées sur le même créneau ne peuvent pas aboutir toutes les deux, même en cas de bug applicatif.
- Les horaires d'ouverture, les fermetures et l'horizon sont vérifiés dans la même transaction.
- En cas de conflit, la saisie de la famille est conservée et les créneaux libres sont proposés de nouveau.

### Modifications et historique (EF-13)
- Numéro de version sur chaque rendez-vous : une modification faite sur une version périmée est refusée avec un message clair.
- Table d'historique : qui, quand, quoi (anciennes et nouvelles valeurs), y compris les actions des familles par leur lien.

### Lien personnel des familles (EF-06)
- Jeton aléatoire de 256 bits, stocké seulement sous forme d'empreinte en base, valable pour un seul rendez-vous, révocable.
- Ouvrir le lien affiche le rendez-vous sans rien modifier. Déplacer ou annuler demande un clic de confirmation : les antivirus de messagerie qui ouvrent les liens automatiquement ne peuvent rien annuler.
- Délai limite de modification paramétrable.

### Notifications (EF-15 à EF-17)
- Chaque e-mail est enregistré dans une file en base, **dans la même transaction** que l'action qui le provoque. Une panne SMTP retarde l'envoi sans jamais perdre la réservation.
- Un timer envoie la file toutes les minutes avec réessais. Chaque message a une clé unique : il ne peut partir deux fois. Après une restauration, une commande marque comme traités les messages antérieurs à la sauvegarde.
- Chaque professeur choisit : e-mail à chaque événement, récapitulatif quotidien (heure paramétrable), ou les deux.

### Comptes et droits (EF-10, EF-11)
- Mots de passe hachés (Argon2id), double authentification obligatoire, verrouillage progressif après plusieurs échecs, réinitialisation par e-mail.
- Rôles Lecteur, Professeur, Gestionnaire, Administrateur ; périmètre par professeur ; habilitation « coordonnées » séparée (aucune / ses élèves / toutes). Les droits sont vérifiés côté serveur à chaque requête et couverts par des tests automatiques.
- Connexion par l'annuaire de la collectivité (OIDC) ajoutable plus tard sans refonte.

### Intégration dans n'importe quel site (EF-09)
- Un bloc HTML à coller : une `iframe` + un petit script facultatif qui ajuste la hauteur automatiquement. Fonctionne avec WordPress, Drupal, Joomla, un site statique ou tout autre CMS.
- La liste des sites autorisés à intégrer la page est réglée par l'administrateur (en-tête `frame-ancestors`).

### Rapports (EF-19)
- **Lot 1 :** rapports standard (réservations par période, professeur, instrument, classe ; présence ; annulations) avec export tableur.
- **Lot 2 :** générateur de rapports pour la direction (période, filtres, regroupements, indicateurs), rapports enregistrés et réutilisables.
- Aucune coordonnée dans les rapports.

### Conservation (EF-20)
- Purge ou anonymisation automatique chaque nuit selon les durées validées par le DPO. Les statistiques anonymes restent disponibles.
- Proposition de départ à valider : coordonnées et identité supprimées 12 mois après le rendez-vous ; journaux techniques et de sécurité conservés 12 mois.

### Réversibilité : changer une brique sans tout refaire (ENF-01)

| Si demain on veut changer… | Ce qui le permet |
|---|---|
| d'hébergement (autre VM, autre collectivité, cloud) | Composants standard Debian, procédure d'installation écrite, sauvegarde PostgreSQL portable. |
| de base de données | SQL standard via l'ORM Doctrine ; seule la contrainte anti-chevauchement est propre à PostgreSQL et documentée. |
| d'outil de réservation | Export complet CSV/JSON documenté (EF-22). |
| de mode de connexion des agents | Couche d'authentification Symfony : SSO OIDC (annuaire, ProConnect) ajoutable. |
| de prestataire de maintenance | Code standard Symfony, tests automatiques, guide de reprise, licence libre. |
| de site web hôte | Intégration par iframe, indépendante du CMS. |

## 4. Qualité, sécurité et maintenance à 0 €

Le code est écrit par l'IA. Pour qu'il reste fiable et reprenable :
- **Tests automatiques** à chaque modification : règles métier, droits, concurrence (deux réservations simultanées), parcours complets dans un vrai navigateur, contrôles d'accessibilité automatisés.
- **Intégration continue** (GitHub Actions, gratuit) : tests, analyse statique, vérification des failles connues des dépendances (`composer audit`), scan de sécurité automatisé (OWASP ZAP).
- **Mises à jour assistées** : propositions automatiques de mise à jour des dépendances (Dependabot), testées par l'intégration continue.
- **Livraison en archive prête à installer** : la VM de production n'a besoin ni d'Internet ni de Composer ; une commande installe la nouvelle version et une autre revient à la précédente.
- **Documentation** : guide d'installation, guide d'exploitation (sauvegarde, restauration, supervision), guide de reprise pour un développeur, guide utilisateur par rôle.

### Modèle de maintenance minimal (à faire accepter)

| Qui | Quoi | Charge estimée |
|---|---|---|
| DSI | Mises à jour Debian (PHP, PostgreSQL, nginx), sauvegardes, supervision, certificats. | Comme tout serveur. |
| Porteur + IA | Appliquer chaque mois les mises à jour de correctifs proposées automatiquement, une fois les tests au vert ; déployer en recette puis en production avec le guide. | Environ 1 h par mois. |
| À trouver avant fin 2029 | Passage à la version LTS suivante de Symfony. | Quelques jours, une fois tous les 3 ans. |

**Risque résiduel à écrire dans l'homologation :** aujourd'hui une seule personne, non développeuse, porte l'application. Il faut au minimum un suppléant désigné et, à terme, un prestataire ou un agent de la DSI. Publier le code sous licence libre permettrait aussi de mutualiser la maintenance avec d'autres conservatoires.

## 5. Plan proposé pour ouvrir avant fin 2026

| Période | Contenu | Prérequis |
|---|---|---|
| 15 → 23 oct. | Validation de cette proposition ; demande envoyée à la DSI ; questions RSSI et DPO. | Réponses du porteur. |
| 26 oct. → 27 nov. | **Lot 1 développé et testé :** socle, comptes et double authentification, parcours public, lien personnel, anti-robot, agenda, actions sur les rendez-vous, historique, plannings et fermetures, file d'e-mails et rappels, récapitulatifs professeurs, administration et paramètres, rapports standard, export, intégration, purge. | Aucun (développement ici, dans ce dépôt). |
| 30 nov. → 11 déc. | Installation en recette à la DSI ; tests par les agents ; revue de sécurité ; auto-évaluation RGAA ; mentions RGPD et déclaration d'accessibilité ; homologation (éventuellement provisoire, 6 mois). | **VM disponible fin novembre**, SMTP, DNS, certificats. |
| 14 → 18 déc. | Ouverture au public. | Décision d'homologation. |
| 1er trimestre 2027 | **Lot 2 :** générateur de rapports, connexion par l'annuaire (si souhaitée), audit RGAA complet, homologation définitive. | — |

Le chemin critique est la **mise à disposition de la VM par la DSI** : la demande doit partir cette semaine.

## 6. Risques principaux

| Risque | Effet | Parade |
|---|---|---|
| Pas de repreneur identifié | Application qui vieillit sans correctifs | Modèle de maintenance minimal ci-dessus, suppléant désigné, licence libre, recherche d'un repreneur avant 2029. |
| Code produit par IA sans relecture humaine | Faille non détectée | Tests automatiques poussés, scans, revue RSSI ; test d'intrusion dès qu'un budget existe. |
| VM livrée trop tard | Ouverture repoussée | Demande DSI immédiate ; recette possible sur une VM de test temporaire. |
| Formulaire ouvert à tous sans quota | Agenda rempli de fausses réservations | Anti-robot, limitation de débit par IP, annulation groupée par un agent, alerte en cas de pic. Quota par e-mail activable plus tard en paramètre. |
| Réputation de l'adresse d'envoi | E-mails classés en indésirables | Sous-domaine d'envoi avec SPF, DKIM et DMARC. |
