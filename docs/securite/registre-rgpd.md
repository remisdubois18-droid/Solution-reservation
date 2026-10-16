# Registre des activités de traitement : fiche « Réservation d'accompagnements musicaux »

> **MODÈLE à valider par le délégué à la protection des données (DPO) de la collectivité.** Ce document est
> préparé à partir du fonctionnement réel de l'application (version 0.3.0). Les éléments entre crochets sont à
> compléter ou à confirmer. Il ne constitue ni un avis juridique ni une analyse d'impact (AIPD), dont la nécessité est
> à apprécier par le DPO (§12). Exigence : ENF-06 (article 30 du RGPD).

| | |
|---|---|
| Version de la fiche | 0.1 (brouillon) |
| Date de création | [à compléter] |
| Dernière mise à jour | [à compléter] |
| Validée par le DPO le | [à compléter] |
| Version de l'application décrite | 0.3.0 |

## 1. Responsable de traitement

| | |
|---|---|
| Organisme | [Ville de Montluçon / Montluçon Communauté : à préciser] — Conservatoire de Montluçon |
| Représentant | [nom et fonction de l'autorité, par exemple le Maire / le Président] |
| Service opérationnel | Conservatoire de Montluçon, service « Accompagnement musical » |
| Responsable fonctionnel | Titulaire du rôle Administrateur de l'application : [nom, fonction, coordonnées] |
| Délégué à la protection des données | [nom, coordonnées] |
| Contact des personnes concernées | [adresse électronique et postale du conservatoire ; affichées dans l'application, paramètre « E-mail de contact »] |

Le **porteur du projet** a développé l'application sur son temps personnel (voir ENF-02). S'il intervient sur la
production, il est **sous-traitant** au sens de l'article 28 du RGPD et une clause doit encadrer cet accès
([architecture §5](../cadrage/03-architecture.md)). La **DSI** [Ville / Communauté : à préciser] héberge le service
(sous-traitant ou service du responsable de traitement, selon l'organisation).

## 2. Nom et finalités du traitement

**Nom** : Réservation en ligne de rendez-vous d'accompagnement musical (PRJ-RESCO).

**Finalités** (déterminées, explicites et légitimes) :

1. Permettre aux familles de réserver, déplacer et annuler un rendez-vous d'accompagnement musical avec un
   professeur du conservatoire.
2. Organiser les plannings des professeurs et gérer les rendez-vous (confirmations, rappels, annulations, absence
   d'un professeur).
3. Informer les familles par e-mail (confirmation, modification, annulation, rappel).
4. Suivre la fréquentation et la présence de manière **statistique et anonyme** (rapports).
5. Assurer la sécurité du service (journal de sécurité, prévention des abus et des réservations parasites).

**Base légale** : [à confirmer par le DPO] — mission d'intérêt public confiée à la collectivité (article 6.1.e) pour
le service public de l'enseignement artistique. Les envois d'e-mails relèvent de la gestion du rendez-vous demandé.
Le consentement n'est pas la base de ce traitement.

## 3. Catégories de personnes concernées

| Catégorie | Précision |
|---|---|
| **Élèves**, dont des **mineurs** | Personnes pour lesquelles un rendez-vous est pris |
| **Responsables légaux / familles** | Personnes qui réservent et reçoivent les e-mails (la réservation est ouverte à tous, pas seulement aux élèves inscrits) |
| **Agents de la collectivité et professeurs** | Utilisateurs de l'espace de gestion (professeurs, gestionnaires, administrateur, lecteurs) |
| **Visiteurs du site** | Adresse IP dans les journaux de sécurité et d'accès |

## 4. Catégories de données

| Catégorie | Données | Caractère |
|---|---|---|
| Identité de l'élève | Nom, prénom | Obligatoire |
| Contact de la famille | Adresse e-mail | Obligatoire |
| | Numéro de téléphone | Facultatif |
| Scolarité / pratique | Instrument | Obligatoire |
| | Classe | Facultatif |
| Rendez-vous | Professeur, date, heure, durée, statut (confirmé, annulé, honoré, absent), motif d'annulation, origine (public / agent), référence | Générées |
| Historique | Qui (agent, famille par lien, système), quand, quelles modifications | Générées |
| Lien personnel | Empreinte du jeton, dates de création, de dernier usage, de révocation (le jeton lui-même n'est pas stocké) | Générées |
| Comptes d'agents | Nom, adresse e-mail, rôle, périmètre, habilitation « coordonnées », empreinte du mot de passe (Argon2), secret de double authentification, compteurs de connexion, préférences de notification | Générées / saisies |
| Journaux de sécurité | Date, type d'événement, compte, **adresse IP**, détails | Générées |
| Journaux techniques | Adresse IP, date, chemin visité (jetons masqués), navigateur, code de réponse (nginx) ; événements de l'application (journald) | Générées |
| File d'e-mails | Destinataire, objet, statut d'envoi ; le contenu est effacé après envoi (il peut contenir un lien secret) | Générées |
| Liste de blocage (EF-24) | Adresses e-mail (forme canonique) et domaines interdits pour les réservations en ligne, motif, auteur, date | Saisies par un administrateur |
| Annulations en masse (EF-23) | Auteur, date, critères de recherche (peuvent contenir une adresse e-mail ou un domaine), motif, numéros des rendez-vous annulés | Générées |

**Aucune donnée sensible** (article 9) ni donnée de paiement ni donnée d'opinion n'est collectée. Pas de
décision automatisée ni de profilage. **Pas de cookie de suivi, pas de service tiers pour le fonctionnement de l'application, pas d'outil de
mesure d'audience.** Cookies strictement nécessaires : protection contre les envois frauduleux (CSRF, tous visiteurs sur
la page autonome), session (agents, et famille qui ouvre son lien ou vient de réserver). L'**adresse IP** est inscrite dans
le journal de sécurité (tronquée au bloc /64 pour l'IPv6) et dans les journaux du serveur web.

## 5. Origine des données

Saisie directe par la famille (formulaire public) ; saisie par un agent (rendez-vous pris par téléphone ou au
guichet) ; générées par l'application (références, historique, journaux).

## 6. Destinataires

| Destinataire | Accès | Condition |
|---|---|---|
| Agents habilités du conservatoire | Selon rôle et périmètre. **Coordonnées** (e-mail, téléphone) : habilitation distincte (aucune / de ses rendez-vous / toutes) | Compte nominatif, double authentification obligatoire |
| Professeur concerné | Ses propres rendez-vous. **Par e-mail** (si activé) : nom, prénom, instrument, classe et référence de l'élève, à l'adresse de notification renseignée pour ce professeur | Idem. **Attention** : l'adresse de notification est saisie librement ; si elle n'appartient pas à la collectivité (messagerie personnelle), il s'agit d'une transmission à un tiers, voire hors UE : **à trancher par le DPO** (liste blanche de domaines possible) |
| Administrateur de l'application | Tous les agendas, les comptes, l'export complet, les journaux | Idem |
| DSI (administrateurs système) | Accès technique aux serveurs, bases et sauvegardes | Tenue à la confidentialité ; accès journalisés [à confirmer] |
| Relais d'envoi d'e-mails de la DSI | Adresse du destinataire et contenu du message, le temps de l'acheminement | Service de la collectivité [à confirmer] |
| Développeur / mainteneur | Aucun accès aux données en fonctionnement normal ; accès éventuel à la production encadré par une clause de sous-traitance (article 28) | [à préciser] |

Aucune donnée n'est vendue ni partagée à des fins commerciales. Hors les cas ci-dessus (relais de messagerie, boîtes
des professeurs), aucune donnée n'est transmise à des tiers. Les **rapports** et statistiques ne contiennent ni nom
d'élève ni coordonnée. Les journaux de PostgreSQL peuvent contenir, en cas d'erreur SQL, des valeurs de requête :
régler `log_min_error_statement = panic` ou en restreindre l'accès [à décider avec la DSI].

## 7. Transferts hors de l'Union européenne

Aucun. Hébergement sur les serveurs de la DSI [localisation à confirmer]. Aucun service tiers, aucune bibliothèque
de suivi, aucune police de caractères ou script chargé depuis l'extérieur.

## 8. Durées de conservation

| Donnée | Durée | Mécanisme |
|---|---|---|
| Identité de l'élève, coordonnées, instrument, classe, historique nominatif, liens personnels, e-mails liés | **12 mois après le rendez-vous** [durée proposée, à valider par le DPO ; réglable de 1 à 120 mois dans l'application] | Anonymisation automatique chaque nuit. **Les statistiques anonymes** (date, professeur, statut ; instrument et classe **seulement s'ils figurent dans les listes officielles** : un texte saisi librement est remplacé par « Non précisé ») sont conservées. **Effacement individuel à la demande** : `manage.py erase_personal_data --reference REF` ou `--email ADRESSE` (voir guide administrateur). |
| Rendez-vous annulés ou passés, sans données personnelles | Durée des statistiques [à fixer] | Conservés sous forme anonyme |
| Journal de sécurité (adresses IP incluses) | **12 mois** [réglable de 1 à 60 mois ; à valider] | Purge automatique chaque nuit |
| Annulations en masse (critères, numéros des rendez-vous) | Comme le journal de sécurité (**12 mois** par défaut) | Purge automatique chaque nuit |
| Liste de blocage (adresses e-mail bloquées) | **Jusqu'au retrait par un administrateur** [durée maximale à fixer avec le DPO ; revue trimestrielle prévue au guide administrateur] | Manuel |
| E-mails de la file d'attente (destinataire, objet ; le **contenu** est effacé dès l'envoi) | **90 jours** après leur création, une fois envoyés, annulés ou en échec | Purge automatique chaque nuit |
| Sessions (identifiants de session) | Expirent après 8 h ; supprimées chaque nuit ; **non sauvegardées** | `clearsessions` dans la purge nocturne |
| Compteurs de limitation de débit (adresses IP), défis anti-robot | 2 jours au plus ; défis expirés supprimés | Purge automatique chaque nuit |
| Journaux nginx (adresses IP, pas de jeton) | **14 semaines** par défaut (rotation hebdomadaire) [à valider ; au plus 12 mois] | `logrotate` |
| Journal systemd | Par défaut jusqu'à 10 % du disque ; durée à borner (ex. 6 mois) [à valider] | `journald.conf` |
| Sauvegardes de la base | **35 jours** (quotidiennes) en local ; 48 heures pour les horaires ; **35 jours au plus** pour les sauvegardes « manuelle » et « avant mise à jour » (borne d'âge de `backup.sh`) ; les sessions ne sont pas sauvegardées ; durée de la copie externe [à fixer par la DSI] | Rotation par `backup.sh` ; copie externe : outil de la DSI |
| Comptes d'agents | Tant que l'agent exerce ; compte **désactivé** au départ ; suppression [à définir] | Action de l'administrateur |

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
  invisible sans service tiers ;
- **Traçabilité** : historique des rendez-vous, journal de sécurité, journaux d'accès sans jeton ;
- **Serveur** : utilisateur dédié sans shell, services en bac à sable, code en lecture seule, base non exposée au
  réseau, dépendances limitées et épinglées avec empreintes, audit hebdomadaire des failles ;
- **Sauvegardes** : horaires, vérifiées, accès restreint (0600), copie externe par la DSI, restauration testée chaque
  trimestre ;
- **Limites reconnues** ([mesures.md §5](mesures.md)) : **pas de chiffrement des données au repos par
  l'application** (à assurer par le chiffrement du disque et des sauvegardes de la DSI), secret de double
  authentification stocké en clair en base, pas de pare-feu applicatif, pas de test d'intrusion.

## 10. Droits des personnes et modalités d'exercice

| Droit | Comment l'exercer | Traitement |
|---|---|---|
| Information (art. 13) | Mentions affichées depuis le formulaire (page « Protection de vos données personnelles »), texte modifiable par l'administrateur | À faire valider par le DPO |
| Accès (art. 15) | Demande au conservatoire [adresse] ; consultation du rendez-vous par le lien personnel | Réponse sous 1 mois ; export des données de la personne par l'administrateur ou la DSI |
| Rectification (art. 16) | Demande au conservatoire ; correction du rendez-vous par un agent habilité | Immédiate |
| Effacement (art. 17) | Demande au conservatoire / DPO | **Aujourd'hui, pas de bouton d'effacement individuel** : traitement par l'exploitant ; effacement automatique à l'échéance. À consigner dans un **registre des demandes** et à **rejouer après toute restauration** |
| Limitation (art. 18) et opposition (art. 21) | Demande au conservatoire / DPO | Traitement manuel [à préciser] |
| Portabilité (art. 20) | Sans objet en principe (mission d'intérêt public) ; export en CSV/JSON possible | |
| Réclamation | CNIL (<https://www.cnil.fr>) | |

Délai de réponse : un mois, prolongeable selon la loi. Contact : [conservatoire] / [DPO].

## 11. Violation de données

Procédure : [incident.md, §6](../exploitation/incident.md) — information immédiate du RSSI et du DPO, notification à la
CNIL **dans les 72 heures** si un risque existe, information des personnes si le risque est élevé, inscription au
registre interne des violations. Contacts d'urgence à renseigner dans ce document.

## 12. Analyse d'impact (AIPD) : à apprécier par le DPO

Éléments pour décider : données de **mineurs** (personnes vulnérables) ; service **exposé sur Internet** ; échelle
limitée (environ 2 000 réservations par an, une vingtaine d'agents) ; pas de profilage, pas de surveillance
systématique, pas de croisement de fichiers, pas de donnée sensible, pas de décision automatisée ; mesures de
sécurité décrites ci-dessus. **Avis du DPO** : [AIPD nécessaire / non nécessaire — motivation].

## 13. Sous-traitance et conventions

| Partie | Rôle | Document |
|---|---|---|
| DSI [Ville / Communauté] | Hébergement, sauvegardes, messagerie | [convention de service / charte, à joindre] |
| Porteur du projet | Éditeur du logiciel, mainteneur ; éventuel accès à la production | Convention d'utilisation du code (ENF-02) ; clause de l'article 28 si accès aux données |
| Fournisseur de messagerie (relais SMTP) | Acheminement des e-mails | [à préciser] |

## 14. Historique de la fiche

| Date | Modification | Par |
|---|---|---|
| [date] | Création du brouillon à partir de la version 0.3.0 | |
| | | |
