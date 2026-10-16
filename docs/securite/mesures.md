# Mesures de sécurité : risques, mesures en place, limites

> **Statut : document de travail à valider par le RSSI et le DPO de la collectivité.** Il décrit ce qui est
> réellement mis en œuvre dans la version 0.3.0, y compris ce qui **ne l'est pas** (§5). Référentiel visé :
> OWASP ASVS niveau 2 (ENF-04). Aucune certification ni test d'intrusion n'a été réalisé à ce jour.
> Documents liés : [registre RGPD](registre-rgpd.md), [incident](../exploitation/incident.md),
> [supervision](../exploitation/supervision.md), [exigences](../cadrage/01-exigences.md).

## 1. Contexte et enjeux

| Élément | Description |
|---|---|
| Données | Noms et prénoms d'élèves (mineurs), instrument, classe, e-mail et téléphone des familles ; comptes d'agents (nom, e-mail, rôle) ; rendez-vous et historique. Pas de donnée sensible au sens de l'article 9 du RGPD, pas de paiement. |
| Exposition | Service accessible depuis Internet, pour les familles (sans compte) et pour les agents (avec double authentification). |
| Volume | Environ 2 000 réservations par an ; une vingtaine d'agents ; pics à l'ouverture des créneaux. |
| Principaux risques | Accès non autorisé aux données de mineurs ; compromission d'un compte d'agent ; réservations parasites (robots) ; fuite par sauvegarde, export ou journal ; indisponibilité ; perte de données ; maintenance abandonnée (un seul porteur, sans suppléant). |

## 2. Synthèse

| Domaine | État |
|---|---|
| Authentification des agents (mot de passe + double authentification obligatoire) | Fait |
| Contrôle d'accès côté serveur, par rôle, périmètre et habilitation « coordonnées » | Fait |
| Protection contre les attaques web courantes (CSRF, XSS par CSP, injection, redirections) | Fait |
| Limitation de débit, anti-robot invisible | Fait (voir limites §5) |
| Intégrité des réservations garantie par la base | Fait |
| Journalisation de sécurité, masquage des jetons dans les journaux d'accès | Fait (limites §5) |
| Chiffrement en transit (HTTPS, SMTP, base locale) | Fait ; liaison nginx → gunicorn en clair sur la boucle locale |
| Sauvegardes vérifiées, restauration testable | Fait ; copie externe et chiffrement : **à la charge de la DSI** |
| Durcissement du serveur (utilisateur dédié, bac à sable systemd, code en lecture seule) | Fait |
| Chaîne d'approvisionnement (dépendances épinglées avec empreintes, audit) | Fait |
| **Chiffrement des données au repos** | **Non fait** par l'application (§5) |
| **Secret de double authentification chiffré** | **Non fait** (§5) |
| **Pare-feu applicatif (WAF), détection d'intrusion** | **Non fait** (§5) |
| Test d'intrusion, relecture humaine du code | **Non fait** (§5) |

## 3. Risques et mesures en place

Légende de l'état : **F** = fait ; **P** = partiel ; la colonne « Où » renvoie aux fichiers.

### 3.1 Authentification et sessions des agents (EF-10, ENF-04)

| Risque | Mesure | État | Où |
|---|---|---|---|
| Vol ou devinette de mot de passe | Mots de passe hachés **Argon2** ; au moins **12 caractères**, plusieurs types de caractères, refus des mots de passe courants, numériques ou proches de l'identité | F | `resco/settings.py`, `accounts/validators.py` |
| Usage d'un mot de passe volé | **Double authentification obligatoire** (TOTP, code à 6 chiffres, pas de 30 s, tolérance d'un pas) ; sans elle aucune page de l'espace agents n'est accessible | F | `accounts/totp.py`, `core/middleware.py` (`StaffAreaMiddleware`) |
| Rejeu d'un code intercepté | Un code déjà utilisé est refusé (événement `mfa_replay`) | F | `accounts/` |
| Force brute sur la connexion | **Verrouillage progressif** : tous les 5 échecs consécutifs, 1, 5, 15 puis 60 minutes ; limitation par adresse (40 essais / 10 min) et par compte (10 / 10 min) ; limitation nginx (10 envois / min / adresse) | F | `accounts/authentication.py`, `accounts/views.py`, `deploy/nginx/` |
| Force brute sur le code de double authentification | 60 essais / 10 min par adresse, 10 / 10 min par compte ; l'étape « mot de passe validé » expire en 5 minutes | F | `accounts/authentication.py` |
| Réinitialisation de mot de passe détournée | Lien signé, usage unique, valable 3 jours ; limitation (10 demandes / h / adresse, 3 / h / e-mail) | F | `accounts/views.py` |
| Fixation ou vol de session | Cookie `resco_session` **HttpOnly, Secure, SameSite=Lax** ; clé de session renouvelée à la connexion complète ; durée **8 h** et fin à la fermeture du navigateur ; session invalide tant que la double authentification n'est pas passée ; **déconnexion par POST** | F | `resco/settings.py`, `accounts/authentication.py` |
| Perte du téléphone / accès administrateur perdu | Réinitialisation par un autre administrateur ou par commande sur le serveur (`resetmfa`), tracée | F | `accounts/management/commands/` |
| Compte d'un ancien agent resté actif | Désactivation (rien n'est supprimé), revue trimestrielle recommandée | P (procédure) | [guide administrateur](../utilisateur/guide-administrateur.md) |
| Pas d'expiration par inactivité | La session dure 8 h au plus mais n'expire pas après une inactivité courte | **Non fait** | §5 |

### 3.2 Contrôle d'accès (EF-11, EF-07)

| Risque | Mesure | État | Où |
|---|---|---|---|
| Un agent voit ou modifie ce qui n'est pas à lui | Toutes les vues passent par `core.permissions` (une seule source de vérité) : rôle, **périmètre** de professeurs, **gestion** séparée de la **consultation** ; requêtes toujours restreintes au périmètre ; accès refusé journalisé et limité en débit | F | `core/permissions.py`, `staff/`, `administration/decorators.py` |
| Fuite de coordonnées | L'habilitation « coordonnées » est **distincte** de celle de l'agenda (aucune / celles de ses rendez-vous / toutes) ; les coordonnées **ne sont pas placées dans le contexte du gabarit** si l'agent n'y a pas droit ; les rapports n'en contiennent jamais | F | `core/permissions.py`, `staff/display.py`, `reports/` |
| Accès par un contrôle côté navigateur seulement | Aucun droit n'est appliqué par JavaScript ou par masquage dans la page : tout est contrôlé par le serveur à chaque requête (testé par des tests de droits par rôle) | F | tests de chaque module |
| Les familles voient les données d'autres familles | Le parcours public n'expose jamais les réservations ni les coordonnées d'autrui (seuls des créneaux libres) | F | `public/` |
| Modification concurrente écrasée | Numéro de **version** sur chaque rendez-vous : une modification sur version périmée est refusée, rien n'est écrasé ; **historique** de chaque changement (qui, quand, quoi) | F | `core/services/booking.py` |

### 3.3 Attaques web courantes (ENF-04)

| Risque | Mesure | État | Où |
|---|---|---|---|
| CSRF | Jeton CSRF Django sur tout `POST` ; cookie `resco_csrf` HttpOnly, Secure, SameSite=Lax ; **aucune modification de données en `GET`** (ouvrir un lien personnel ne modifie rien ; déplacer/annuler demande une confirmation) ; version intégrée (sans cookie utilisable dans une `iframe`) : jeton signé et limité dans le temps | F | `resco/settings.py`, `public/protection.py` |
| XSS | Échappement automatique de Django, jamais `\|safe` sur une donnée saisie ; **CSP stricte** : `default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, `frame-ancestors 'none'` (ou liste blanche pour la version intégrable) ; aucun script ni style en ligne. **Exception assumée** : `style-src-attr 'unsafe-inline'` pour quelques attributs `style` calculés (couleur d'un professeur, position dans l'agenda) | F | `core/middleware.py` |
| Injection SQL | ORM de Django, requêtes paramétrées ; pas de SQL assemblé à partir de saisies | F | tout le code |
| Redirection ouverte | Paramètres `next` validés avec `url_has_allowed_host_and_scheme` | F | `accounts/`, `staff/` |
| Détournement de clic (clickjacking) | `X-Frame-Options: DENY` et `frame-ancestors 'none'`, sauf version intégrable limitée aux sites autorisés par l'administrateur | F | `core/middleware.py` |
| Usurpation de nom de domaine (en-tête Host) | `ALLOWED_HOSTS` ; origines CSRF de confiance limitées à l'adresse du site | F | `resco/settings.py` |
| Sniffing de type, fuite de référent, API sensibles | `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` (et non `no-referrer` : avec `no-referrer`, les navigateurs envoient `Origin: null` aux formulaires et le contrôle CSRF de Django les refuse tous), `Permissions-Policy` (caméra, micro, géolocalisation, paiement interdits), `Cross-Origin-Opener-Policy: same-origin` ; nginx : `server_tokens off`, `X-Permitted-Cross-Domain-Policies: none`, CSP « sandbox » sur les fichiers statiques | F | `resco/settings.py`, `deploy/nginx/` |
| Pages sensibles gardées en cache | `Cache-Control: no-store` sur tout l'espace agents | F | `core/middleware.py` |
| Messages d'erreur trop bavards | Pas d'information sensible dans les erreurs (pages 403/404/500 sobres, `DEBUG` désactivé hors développement, messages génériques sur les liens et codes invalides) | F | `core/views.py`, `resco/settings.py` |
| Téléversement de fichiers | Non applicable : l'application n'accepte aucun fichier | — | — |

### 3.4 Limitation de débit et anti-robot (EF-05)

| Où | Limite | Réaction |
|---|---|---|
| nginx, pages de l'application | 20 requêtes/s par adresse, rafale de 60 | 429 |
| nginx, connexion (POST) | 10 / min / adresse, rafale de 5 | 429 |
| nginx, réservation (POST) | 20 / min / adresse, rafale de 10 | 429 |
| Application, consultation publique | 300 consultations / 10 min / adresse (seuil large : une école ou une mairie partage souvent une seule adresse) | message, journal |
| Application, tentatives de réservation | 20 / heure / adresse | message, journal |
| Application, ouverture de lien personnel | 60 / 10 min / adresse ; liens invalides : 8 / 10 min / adresse ; modifications par lien : 20 / heure | message, journal |
| Application, défi anti-robot | 120 / 10 min / adresse (les adresses IPv6 sont regroupées par bloc /64, aussi dans nginx) | 429 |
| Application, agents | 120 écritures et 30 créations / 10 min / compte ; 10 annulations en masse / 10 min / compte (500 rendez-vous au plus chacune), au plus 1 000 rendez-vous annulés et 300 familles prévenues par heure et par compte ; 30 actions de messagerie / heure (administration) | message, journal |

Les adresses sont les **adresses réelles** des visiteurs (en-tête `X-Forwarded-For` reçu d'un proxy de confiance
seulement, `RESCO_TRUSTED_PROXIES`). **Anti-robot invisible** (preuve de travail au format ALTCHA, sans service
tiers) : le serveur propose un défi signé (valable 20 minutes, **usage unique**), le navigateur le résout en
arrière-plan ; **champ piège** invisible ; pas de quota par e-mail ni de délai minimal (décisions du 15/10/2026).

**Après une attaque** (EF-23, EF-24) : un gestionnaire ou l'administrateur retrouve les réservations parasites
(adresse, domaine, période de réservation…) et les **annule en masse** sans écrire aux adresses (choix par défaut
pour une fraude : l'application ne sert pas de relais de spam ; les e-mails encore en attente sont annulés).
L'administrateur peut ensuite **bloquer** les adresses ou le domaine pour les nouvelles réservations en ligne et les
déplacements par lien personnel. Le refus est **neutre** (même message que la limite par adresse : rien n'indique
qu'une adresse est bloquée) et tracé au journal (numéro de la règle, jamais l'adresse saisie).

| Risque propre à ces fonctions | Mesure |
|---|---|
| Un gestionnaire annule hors de son périmètre | Recherche, récapitulatif et confirmation limités aux professeurs **gérés** ; sélection du navigateur jamais crue : revérifiée sous verrou (périmètre, statut, critères) |
| Deviner une adresse par la recherche | Critères e-mail et domaine réservés aux agents habilités aux coordonnées ; affichage selon l'habilitation |
| Double clic, rechargement, envois simultanés | Clé d'opération unique (contrainte en base) : la même opération n'est jamais lancée deux fois |
| Interblocage avec un déplacement, une réservation ou un effacement à la demande | Même ordre de verrous partout (professeurs puis rendez-vous, par identifiant ; l'effacement à la demande suit désormais cet ordre), lots de 100 en transactions courtes |
| Compte d'agent détourné qui vide l'agenda | Réservé aux gestionnaires et administrateurs, double authentification, limite de débit, journal de sécurité, historique de chaque rendez-vous ; une annulation reste définitive (pas de restauration automatique) |
| Bloquer par erreur une messagerie grand public | Confirmation explicite demandée ; aucun domaine coché d'office depuis une annulation (un lot frauduleux réutilise souvent de vraies adresses) |
| Contourner la liste par l'écriture de l'adresse | Adresses normalisées avant enregistrement et comparaison : Unicode (NFKC, lettres pleine chasse), minuscules, domaine en ASCII (IDNA), guillemets et partie « +… » retirés pour la comparaison |
| Écrire « réservation frauduleuse » à une personne dont l'adresse a été usurpée | Si les familles sont prévenues malgré tout, l'e-mail ne cite pas ce motif |
| Opération coupée en cours (délai du serveur) | Chaque lot est validé séparément et l'avancement enregistré : la page de résultat montre ce qui a été annulé ; une nouvelle recherche retrouve le reste |

### 3.5 Lien personnel des familles (EF-06)

| Risque | Mesure | État |
|---|---|---|
| Lien deviné | Jeton de **256 bits** ; dans la table des liens, seuls un sel et l'**empreinte** SHA-256 sont stockés. Le jeton peut être recalculé avec la clé du serveur (`RESCO_LINK_KEY`), donc quiconque obtient la base **et** cette clé peut refabriquer les liens. Après envoi, le texte des e-mails (qui contenait le lien) est **effacé** de la file : le lien n'y reste pas. Limitation des liens invalides | F |
| Lien transmis à un tiers | Un lien = **un seul rendez-vous** ; **révocable** par un agent ; nouveau lien sur demande | F |
| Action déclenchée par un antivirus de messagerie qui ouvre les liens | Ouvrir ne modifie rien ; déplacer et annuler demandent un clic de confirmation (POST + CSRF) | F |
| Jeton dans les journaux ou les en-têtes | Masqué dans le journal d'accès nginx et dans les journaux d'erreurs de l'application ; `Referrer-Policy: same-origin` (rien n'est envoyé aux autres sites) ; le lien est ensuite remplacé par une session | F (limites §5) |
| Lien envoyé par e-mail non chiffré | Risque inhérent à l'e-mail : le lien ne donne accès qu'à un rendez-vous, jusqu'au délai limite | P (accepté) |

### 3.6 Intégrité et disponibilité (ENF-05, ENF-09)

| Risque | Mesure | État |
|---|---|---|
| Deux rendez-vous sur le même créneau | **Contrainte d'exclusion PostgreSQL** (par professeur et par plage horaire, hors rendez-vous annulés) : impossible même en cas de bug ; vérification des horaires, fermetures et horizon dans la même transaction | F |
| Perte de réservation en cas de panne de messagerie | File d'e-mails persistante (même transaction que l'action), réessais, clé unique anti-doublon ; neutralisation après restauration | F |
| Perte de données | Sauvegarde horaire vérifiée (48 horaires + 35 quotidiennes), copie externe par la DSI, exercice de restauration trimestriel ([procédure](../exploitation/sauvegarde-restauration.md)) | F / P |
| Indisponibilité | Redémarrage automatique des services, page de maintenance, contrôle de santé `/sante`, supervision proposée | F |
| Charge excessive | gunicorn 3 processus, limites nginx, limites de ressources systemd | F |

### 3.7 Journalisation et traçabilité (ENF-04)

- **Journal de sécurité** en base (consultable dans l'administration) : connexions réussies/échouées, double
  authentification, mots de passe, créations de comptes et d'invitations, verrouillages, accès refusés, limitations
  de débit, liens invalides, réservations par le public, déplacements et annulations par les familles, échecs
  d'e-mail, téléchargements d'export, purge, annulations en masse, ajouts et retraits de la liste de blocage,
  réservations et déplacements refusés par la liste de blocage. Chaque ligne : date, type, compte, adresse IP, détails. Durée de
  conservation réglable (12 mois par défaut), purgée automatiquement. Les lignes répétitives sont plafonnées (3 par
  adresse, par type et par 10 minutes) pour qu'une attaque n'inonde pas le journal.
- **Historique des rendez-vous** : qui a fait quoi et quand (agent, famille par lien, système).
- **Journal systemd** (application, tâches planifiées) et **journal d'accès nginx**, sans corps de requête, sans
  `Referer`, **jetons masqués**.
- Voir [supervision.md](../exploitation/supervision.md) pour l'exploitation de ces journaux.

### 3.8 Chiffrement en transit

| Liaison | Mesure |
|---|---|
| Visiteur → site | HTTPS (TLS 1.2 et 1.3, suites à confidentialité persistante), HSTS un an (réduit pendant la recette), redirection HTTP → HTTPS ; cookies « Secure » |
| Application → relais d'envoi | STARTTLS (port 587) ou TLS (port 465), identifiants dans le fichier de configuration |
| Application → PostgreSQL | Socket Unix locale : aucun réseau, aucun mot de passe (authentification par identité du processus) |
| nginx → gunicorn | HTTP en clair sur `127.0.0.1` (même machine) |
| Sauvegardes → copie externe | À la charge de la DSI (transfert chiffré exigé : [sauvegarde](../exploitation/sauvegarde-restauration.md)) |

### 3.9 Serveur, déploiement et chaîne d'approvisionnement (ENF-08)

| Risque | Mesure | État |
|---|---|---|
| Compromission de l'application → système | Utilisateur système `resco` **sans shell** ; services systemd avec **bac à sable** (`NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `PrivateDevices`, filtrage des appels système, aucune capacité, familles de sockets restreintes, limites mémoire) : indice d'exposition systemd ≈ 1,3 sur 10 ; **aucun chemin persistant accessible en écriture** pour l'application web (seul un `/tmp` privé et temporaire) | F |
| Altération du code par l'application | Code installé en **lecture seule**, propriétaire `root` | F |
| Secrets | Fichier de configuration `0640 root:resco` ; clé secrète aléatoire de 64 octets générée à l'installation ; pas de secret dans le dépôt | F |
| Base accessible depuis le réseau | PostgreSQL n'écoute que localement ; accès par socket et identité ; connexion à la base interdite à tout autre rôle | F |
| Bibliothèque piégée ou altérée | **5 bibliothèques** d'exécution, toutes versions **épinglées avec empreintes** (`--require-hashes`) ; installation depuis l'archive, sans Internet ; roues binaires uniquement (rien n'est compilé sur le serveur) ; empreintes de l'archive vérifiées | F |
| Archive livrée remplacée ou modifiée (authenticité) | `SHA256SUMS` **signé par l'auteur** (`ssh-keygen -Y sign`, clé Ed25519) ; vérification par la DSI **avant décompression**, avec `ssh-keygen` du système ou le vérificateur de la version déjà installée (`verify_release.sh`), contre la clé publique de l'auteur confirmée par un second canal et installée dans `/etc/resco/signataires-autorises` ; contrôle complémentaire par `install.sh` et `upgrade.sh` (erreurs de manipulation) ([signature](../exploitation/signature.md)) | F (activation par la DSI : limite 23) |
| Faille connue dans une bibliothèque | `pip-audit` à chaque modification et chaque semaine, Dependabot, délais de mise à jour proposés ([mise à jour](../exploitation/mise-a-jour.md)) | F |
| Mise à jour qui casse le service | Sauvegarde préalable, installation à côté, bascule atomique, contrôle de santé, retour automatique | F |

### 3.10 Protection des données personnelles (ENF-06, EF-08, EF-20, EF-22)

| Exigence | Mesure | État |
|---|---|---|
| Minimisation | Obligatoires : nom, prénom de l'élève, e-mail, instrument. Facultatifs : classe, téléphone. Pas de compte famille | F |
| Information | Mentions accessibles depuis le formulaire ; texte modifiable par l'administrateur ; responsable de traitement et contact affichés | F |
| Conservation limitée | Anonymisation/purge **automatique** chaque nuit à l'échéance réglée (12 mois par défaut, à valider avec le DPO) ; journaux purgés ; statistiques anonymes conservées | F |
| Droits des personnes | Rectification : modification du rendez-vous ; accès : consultation par lien ; export complet (CSV/JSON). **Effacement avant l'échéance : pas de fonction dédiée** | P |
| Traces de l'accès aux données | Historique des modifications ; téléchargements d'export tracés. **Les simples consultations ne sont pas journalisées** | P |
| Registre, AIPD, violations | Modèle de fiche : [registre-rgpd.md](registre-rgpd.md) ; procédure : [incident.md §6](../exploitation/incident.md) ; analyse AIPD à décider avec le DPO | P |
| Sous-traitance | Si le porteur accède à la production : clause de l'article 28 (convention, [architecture §5](../cadrage/03-architecture.md)) | À faire |

### 3.11 Accessibilité (ENF-07)

Conformité RGAA 4.1 visée : gabarits avec libellés associés, erreurs liées aux champs et résumé d'erreurs, titres
hiérarchisés, navigation au clavier, focus visible, contrastes contrôlés, tableaux légendés, cibles tactiles de
44 px, lecture à 320 px, aucune information par la seule couleur ; page « Déclaration d'accessibilité » **publiée mais à compléter** : l'état de conformité est « non évalué » tant que l'audit RGAA n'a pas eu lieu.
Les contrôles automatiques (outil `axe` de `requirements-dev.txt`) ne détectent qu'une partie des défauts : un
**audit manuel** par un tiers reste à planifier avant d'afficher un taux de conformité.

## 4. Matrice exigences ↔ mesures

| Exigence | Mesures principales | État |
|---|---|---|
| ENF-01 Indépendance | Composants tiers libres (5 bibliothèques, voir `THIRD-PARTY-NOTICES.md`), formats d'export ouverts (CSV/JSON), SQL standard sauf la contrainte d'exclusion | F |
| ENF-02 Propriété et droits d'usage | Licence d'utilisation gratuite (`LICENSE`, code propriété de l'auteur) ; archive source complète livrée à chaque version ; convention à faire relire par le juridique puis signer avant la production (`docs/juridique/`) | À faire (signature) |
| ENF-03 Reprise par un tiers | [Guide de reprise](../reprise-developpeur.md), tests, journal des versions, code commenté | F |
| ENF-04 Sécurité | §3.1 à §3.9 ; ASVS 2 visé, non audité | P |
| ENF-05 Intégrité des réservations | Contrainte d'exclusion PostgreSQL (§3.6) | F |
| ENF-06 RGPD | §3.10 ; registre à valider par le DPO ; AIPD à décider | P |
| ENF-07 Accessibilité | §3.11 ; audit manuel à faire | P |
| ENF-08 Exploitation | Scripts d'installation, mise à jour, sauvegarde, restauration, supervision ; recette sur machine séparée recommandée | F |
| ENF-09 Performance | Dimensionnement prévu pour ~100 utilisateurs simultanés ; **pas de test de charge réalisé** | P |

## 5. Ce qui N'EST PAS fait (limites connues, à accepter ou à traiter)

| # | Limite | Conséquence | Piste |
|---|---|---|---|
| 1 | **Pas de chiffrement des données au repos par l'application** (base, sauvegardes, exports). | Quiconque obtient le disque, un instantané de machine virtuelle ou une sauvegarde lit les données de mineurs. | Chiffrement du disque de la machine virtuelle et du stockage des sauvegardes **par la DSI** (à exiger) ; chiffrement des sauvegardes (`gpg`, `age`) à l'externalisation. |
| 2 | **Secret de double authentification (TOTP) stocké en clair en base** (`StaffUser.totp_secret`). | Une fuite de la base ou d'une sauvegarde compromet le second facteur de **tous** les agents (le mot de passe, lui, est haché). | Chiffrer ce champ avec une clé dédiée (hors base) ; en attendant, protéger base et sauvegardes (point 1). |
| 3 | **Aucun pare-feu applicatif (WAF)**, aucune détection d'intrusion, pas de blocage automatique d'adresses (type fail2ban). | La protection repose sur le code, la CSP, les limites de débit et le durcissement. Un scanneur massif n'est pas arrêté avant d'atteindre l'application. | WAF du frontal de la DSI (ou ModSecurity) ; fail2ban sur le journal nginx. |
| 4 | **Aucun test d'intrusion ni relecture humaine du code** (code produit avec l'IA). Le scan automatisé OWASP ZAP prévu dans l'architecture **n'est pas encore dans l'intégration continue**. | Des failles peuvent subsister malgré les tests automatiques. | Revue du RSSI ; test d'intrusion dès qu'un budget existe ; ajouter ZAP à `ci.yml`. |
| 5 | **Pas d'expiration de session par inactivité** ni de limite de sessions simultanées ; pas de **codes de secours** pour la double authentification. | Un poste laissé ouvert reste utilisable jusqu'à 8 h ; un téléphone perdu impose une intervention d'un administrateur. | Délai d'inactivité de 30 à 60 minutes ; codes de secours à usage unique. |
| 6 | **Jetons des liens personnels dans certains journaux** : le journal d'**erreurs** nginx et le journal `django.request` (erreurs 4xx/5xx) peuvent citer le chemin complet, donc le jeton (pour la requête d'ouverture du lien). | Un lecteur de ces journaux pourrait utiliser un lien actif. | Filtre de journalisation masquant les jetons ; accès restreint aux journaux (`root`, groupe `adm`). |
| 7 | **Les consultations de données personnelles ne sont pas journalisées** (seulement les modifications et les actions sensibles). | Impossible de savoir a posteriori quel agent a **lu** quel rendez-vous. | Journaliser l'ouverture du détail avec coordonnées. |
| 8 | **Effacement individuel** : fait par commande (`erase_personal_data`, sur le serveur), pas par l'interface. | Une demande d'effacement passe par l'exploitant ; les sauvegardes déjà faites gardent les données jusqu'à leur expiration (35 jours au plus). | Ajouter une action dans l'interface si les demandes sont fréquentes. |
| 9 | **Clé des liens personnels** (`RESCO_LINK_KEY`) : la changer rend inutilisables TOUS les liens déjà envoyés. | Une rotation de cette clé est coûteuse ; la clé secrète générale (`SECRET_KEY`) peut, elle, tourner sans casser les liens (clé dédiée). | À sauvegarder avec la configuration ; réémettre les liens si rotation. |
| 10 | **Pas de vérification des mots de passe contre des fuites publiques** (seulement une liste de mots de passe courants). | Un mot de passe déjà fuité mais « complexe » est accepté (atténué par la double authentification). | Contrôle contre une base de mots de passe compromis, hors ligne. |
| 11 | **E-mails non chiffrés de bout en bout** : le lien personnel voyage dans l'e-mail de confirmation. | Une boîte de messagerie compromise donne accès au rendez-vous concerné. | Accepté (usage grand public) ; délai limite de modification. |
| 12 | **Pas d'archivage continu de la base** (WAL / restauration à la minute). | Perte maximale d'une heure en cas de sinistre. | Archivage PostgreSQL par la DSI si nécessaire. |
| 13 | **`style-src-attr 'unsafe-inline'`** : les attributs `style` sont autorisés par la CSP. | Un attaquant pouvant injecter du HTML pourrait altérer l'apparence (pas exécuter de script). | Accepté : l'échappement systématique rend l'injection improbable. |
| 14 | **Pas de HSTS étendu aux sous-domaines ni de préchargement.** | Choix délibéré (le site est sur un sous-domaine de la collectivité). | À revoir avec la DSI. |
| 15 | **Test de charge fait en bac à sable seulement** (voir [performance](../exploitation/performance.md)) : 100 utilisateurs simultanés, 0 erreur, 0 double réservation. | Pas mesuré sur Debian 13, sur la VM réelle, ni avec nginx et le vrai relais de messagerie. | Rejouer `loadtest/run.py` sur la recette de la DSI. |
| 16 | **Une seule personne, non développeuse, sans suppléant, porte l'application.** | Risque de maintenance (ENF-03). | Convention (droit de faire maintenir par un tiers), documentation de reprise, mises à jour automatisées. |
| 17 | **Recette éventuellement sur la même machine que la production.** | Séparation incomplète des environnements. | Machine de recette distincte. |
| 19 | **Verrouillage de compte exploitable pour gêner un agent** : 5 mots de passe faux envoyés par n'importe qui verrouillent le compte 1 minute (puis 5, 15, 60 minutes en cas de répétition). | Déni de service ciblé sur la connexion d'un agent, y compris l'administrateur (un lien de réinitialisation ou l'administrateur lève le verrou). | Comportement voulu contre la force brute ; à atténuer par un filtrage d'adresses côté DSI (accès agents depuis le réseau interne ou un VPN). |
| 20 | **Le quota de rendez-vous par e-mail (désactivé par défaut) est un oracle d'existence d'adresse** : s'il est activé, le refus ou l'acceptation révèle qu'une adresse a des rendez-vous à venir. | Fuite d'un bit d'information sur une adresse déjà connue de l'attaquant. | Ne pas l'activer ; la limitation de débit et l'anti-robot sont les protections retenues. |
| 21 | **L'anti-robot est un ralentisseur, pas une barrière** (preuve de travail de l'ordre de la seconde). | Un attaquant déterminé peut remplir des créneaux avec de fausses réservations, en changeant d'adresse et de domaine à chaque fois. | Surveillance ; **annulation en masse** et **liste de blocage** (EF-23, EF-24, §3.4) pour nettoyer puis freiner ; confirmation par e-mail à construire si le problème se répète. |
| 22 | **Liste de blocage contournable** : elle porte sur l'adresse saisie (variantes « + » et sous-domaines compris), pas sur la personne. Pas de normalisation propre à chaque messagerie (points de Gmail, alias). | Un attaquant qui change de domaine n'est pas arrêté ; bloquer une messagerie grand public gênerait de vraies familles. | Ralentisseur seulement, avec la limitation de débit et l'anti-robot ; confirmation par e-mail si besoin. **Annulation en masse limitée à 500 rendez-vous par opération** (affiner les critères au-delà). |
| 23 | **Signature des archives facultative tant que la DSI n'a pas installé la clé publique de l'auteur** ; pas de serveur de révocation ; l'intégration continue produit des archives non signées. Le contrôle de `install.sh` et `upgrade.sh` s'exécute avec le code de l'archive contrôlée : il ne protège pas contre une archive piégée, seule la vérification avant décompression le fait. Une ancienne version authentique passe la vérification (pas de garantie de fraîcheur). | Sans fichier de confiance, ou si la vérification avant décompression est sautée, une archive remplacée avec un `SHA256SUMS` recalculé est installée. Une clé compromise reste acceptée jusqu'à ce que la DSI retire sa ligne. | Installer la clé publique dès la première livraison ([signature](../exploitation/signature.md), §4) ; retrait manuel de la clé en cas de compromission (§8) ; n'installer que des archives signées par l'auteur, jamais celles de l'intégration continue. |
| 18 | Adresses IP dans les journaux nginx et systemd : **données personnelles**. | À inscrire au registre ; durée à valider. | Voir [registre](registre-rgpd.md). |

## 6. Décisions à prendre par le RSSI et le DPO

1. Exiger le chiffrement du disque et des sauvegardes (point 1) ; décider du chiffrement du secret TOTP (point 2).
2. Valider les durées de conservation : données personnelles (12 mois), journaux (12 mois), sauvegardes (35 jours en
   local ; durée de la copie externe), journaux nginx (14 semaines).
3. Décider du WAF/fail2ban (point 3) et de la date du test d'intrusion (point 4).
4. Décider si une AIPD est nécessaire (données de mineurs, échelle limitée, pas de profilage) ; l'inscrire à
   l'homologation.
5. Inscrire à l'homologation le risque « porteur unique sans suppléant » (point 16).
6. Valider la procédure de notification d'une violation ([incident.md §6](../exploitation/incident.md)) et le circuit
   de décision (qui informe la CNIL, qui informe les familles).
