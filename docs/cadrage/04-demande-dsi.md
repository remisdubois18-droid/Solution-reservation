# PRJ-RESCO — Demande à la DSI

> Texte prêt à envoyer. Les éléments entre crochets sont à compléter.

---

**Objet : PRJ-RESCO — hébergement de l'outil de réservation des accompagnements du conservatoire (ouverture visée début décembre 2026)**

Bonjour,

Le conservatoire va ouvrir un service de réservation en ligne des rendez-vous d'accompagnement musical. Il remplace des réservations sur papier ou dans un outil non conforme au RGPD. Le RSSI et le DPO sont informés.

Volumétrie : environ 2 000 réservations par an, une vingtaine d'agents, jusqu'à une centaine d'utilisateurs simultanés lors des pics. Le service doit être accessible depuis Internet, pour les familles comme pour les agents (avec double authentification).

L'application est développée sur des briques libres et standard, sans licence ni service tiers :
Debian 13, nginx, Python 3.13, PostgreSQL (paquets Debian) et le framework Django 5.2 LTS. Django et ses deux ou trois bibliothèques sont livrés dans l'archive de l'application : le serveur n'a pas besoin d'accès Internet.

## 1. Ce dont nous avons besoin

| Élément | Besoin |
|---|---|
| VM | Debian 13 64 bits sans interface graphique, 2 vCPU, 4 Go de RAM, 40 Go de disque (la base restera sous 1 Go pendant des années). |
| Paquets | `nginx`, `python3`, `python3-venv`, `postgresql` (versions Debian 13). |
| Environnements | Production et recette. La recette peut être sur la même VM (base et nom DNS distincts) si une seconde VM n'est pas possible. |
| Noms DNS | `[reservation.exemple.fr]` (production) et `[recette-reservation.exemple.fr]`. |
| Certificats | Certificats TLS valides et renouvellement automatique (ou terminaison TLS sur votre frontal). |
| Exposition | Accès HTTPS 443 depuis Internet, via votre frontal ou reverse proxy si vous en avez un. Le frontal doit transmettre l'adresse IP réelle du client (`X-Forwarded-For`), utilisée pour la limitation de débit. |
| Messagerie | Un relais SMTP autorisé (port 587 STARTTLS ou 465 TLS, identifiants). Si possible un sous-domaine d'envoi dédié (ex. `[noreply@reservation.exemple.fr]`) avec SPF, DKIM et DMARC, pour que les confirmations ne tombent pas en indésirables. |
| Sauvegarde | Une copie `pg_dump` est produite sur la VM chaque nuit (et chaque heure si vous le souhaitez) dans `/var/backups/resco`. Merci de l'externaliser avec vos outils, **sans copier directement les fichiers de la base en cours d'utilisation**, et de définir avec nous la rétention et un test de restauration. |
| Supervision | Une adresse de contrôle (`/health`) indique l'état de l'application, de la base et de la file d'e-mails. Merci de la surveiller ainsi que le disque et les sauvegardes. |
| Mises à jour système | Application des mises à jour de sécurité Debian, comme sur vos autres serveurs. |
| Accès d'administration | Un compte SSH (via votre bastion ou VPN) pour installer les nouvelles versions de l'application. La VM n'a pas besoin d'accès Internet pour cela : chaque version est livrée sous forme d'archive. |
| Heure | Synchronisation NTP (les rendez-vous sont en heure de Paris). |

## 2. Flux réseau

| Source → destination | Port | Commentaire |
|---|---|---|
| Internet → frontal/VM | TCP 443 | Seul port public. |
| VM → relais SMTP | TCP 587 ou 465 | Envoi des e-mails. |
| Bastion → VM | TCP 22 | Administration seulement. |
| VM → DNS, NTP, dépôts Debian (ou miroir/proxy) | selon vos standards | Mises à jour système. |
| Outils de sauvegarde et de supervision → VM | selon vos outils | — |

PostgreSQL n'écoute que localement ; aucun port de base de données n'est ouvert.

## 3. Calendrier

- Recette : VM disponible **si possible vers le [20 novembre 2026]**.
- Ouverture au public : **début décembre 2026**, après décision d'homologation.

## 4. Questions

1. Quelle DSI est concernée (Ville ou Montluçon Communauté) et qui sera notre interlocuteur ?
2. Avez-vous déjà un frontal ou reverse proxy, un pare-feu applicatif, des certificats automatiques ?
3. La recette peut-elle avoir sa propre VM, ou doit-elle partager celle de production ?
4. Quel relais SMTP, quelle adresse d'expédition, et pouvez-vous configurer SPF, DKIM et DMARC ?
5. Quel outil de sauvegarde, quelle rétention, quel délai de restauration visez-vous ?
6. À terme, la DSI pourrait-elle reprendre la maintenance applicative (code Python/Django documenté et testé) ou désigner un prestataire ?

Merci d'avance,
[Nom, fonction]
