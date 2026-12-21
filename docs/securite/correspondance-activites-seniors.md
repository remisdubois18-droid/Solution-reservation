# Correspondance des modules de sécurité avec Activités Seniors

> Audit du 21/12/2026, constat COD-04 (option minimale, en attendant la décision de la DSI sur un paquet commun).
> Activités Seniors (dépôt Reservation-Seniors) reprend l'architecture de Rendevo, mais son code de sécurité est
> **réécrit**, pas partagé : un correctif fait ici n'arrive pas là-bas de lui-même. Cette fiche dit, module par
> module, où se trouve la même fonction dans chaque dépôt.

## Règle

**Chaque correctif de sécurité se vérifie dans les deux dépôts.** Concrètement, pour toute modification d'un module
de la liste ci-dessous (ou de toute autre fonction de sécurité) :

1. chercher dans la colonne « Activités Seniors » le module qui fait la même chose (ou le trouver et compléter la
   fiche) ;
2. vérifier si le défaut y existe aussi, avec un test qui le montre ;
3. corriger dans les deux dépôts, ou noter dans le `CHANGELOG.md` de chaque dépôt pourquoi l'autre n'est pas
   concerné ;
4. mettre à jour cette fiche si un module change de nom ou de rôle (une copie dans Activités Seniors reste à créer :
   ce travail ne touche que ce dépôt).

## Fiche module par module

La colonne « Activités Seniors » est **à remplir** par la personne qui fait la première vérification dans ce dépôt
(chemin du fichier, ou « absent » si la fonction n'existe pas là-bas). Elle est laissée vide ici : elle n'a pas été
vérifiée ligne à ligne.

| Fonction de sécurité | Rendevo (ce dépôt) | Activités Seniors |
|---|---|---|
| Étapes de la connexion (mot de passe, verrouillage, double authentification) | `accounts/authentication.py` | |
| Connexion par l'annuaire LDAP / Active Directory | `accounts/directory.py` | |
| Connexion par le compte Microsoft (OpenID Connect) | `accounts/oidc.py`, `accounts/views_oidc.py` | |
| Codes TOTP (RFC 6238) | `accounts/totp.py` | |
| Chiffrement du secret TOTP en base (clé du serveur) | `core/totp_key.py` | |
| Codes de secours | `accounts/recovery.py` | |
| « Appareil reconnu » (verrouillage non provocable par un tiers) | `accounts/devices.py`, `accounts/middleware.py` | |
| Preuve récente de double authentification (opérations sensibles) | `accounts/recent_proof.py` | |
| Sessions simultanées des agents | `accounts/sessions.py` | |
| Opérations sur les comptes (invitations, mots de passe, garde-fous des administrateurs) | `accounts/services.py` | |
| Adresse IP réelle, limitation de débit, journal de sécurité | `core/security.py` | |
| Intergiciels : en-têtes et CSP, espace agents (connexion et double authentification), inactivité | `core/middleware.py` | |
| Droits des agents (profils) | `core/permissions.py` | |
| Contrôle d'accès de l'administration | `administration/decorators.py` | |
| « Voir comme » en lecture seule | `core/preview.py` | |
| Journal des consultations de données personnelles | `core/access_log.py` | |
| Anti-robot (preuve de travail) | `core/antirobot.py` | |
| Protections du parcours public (débit, jetons signés, origine) | `public/protection.py` | |
| Liens personnels des familles (jetons) | `core/services/tokens.py`, `personal/views.py` | |
| Réglages de sécurité Django (cookies, CSRF, hachage, mots de passe) | `resco/settings.py` | |
| Configuration nginx (TLS, en-têtes, noms inconnus, supervision) | `deploy/nginx/` | |
| Installation, mise à jour, retour arrière, désinstallation | `deploy/assistant.sh`, `deploy/install.sh`, `deploy/upgrade.sh`, `deploy/rollback.sh`, `deploy/desinstaller.sh` | |
| Réglages après installation (annuaire, ouverture vers l'extérieur, système) | `deploy/regler-annuaire.sh`, `deploy/regler-ouverture.sh`, `deploy/regler-systeme.sh` | |
| Fonctions communes des scripts (nginx, frontal, vérification et signature du kit) | `scripts/lib/common.sh`, `scripts/lib/nginx.sh`, `scripts/lib/frontal.sh`, `scripts/lib/release.sh`, `scripts/lib/signature.sh` | |
| Mise à jour du serveur (application, Debian) | `scripts/mise_a_jour.sh`, `scripts/mise_a_jour_automatique.sh`, `scripts/verify_release.sh` | |
| Sauvegarde et restauration | `scripts/backup.sh`, `scripts/restore.sh` | |
| Contrôle de la configuration de production | `scripts/check_deploy.sh` | |

## Ce que cette fiche ne fait pas

Elle ne remplace pas un paquet commun aux deux sites (option 1 du constat COD-04 : connexion par l'annuaire et par
Microsoft, double authentification, limitation de débit, en-têtes, fonctions des scripts de déploiement, avec leurs
tests). Ce choix revient à la DSI.
