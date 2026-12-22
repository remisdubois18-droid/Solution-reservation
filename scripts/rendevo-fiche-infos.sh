#!/usr/bin/env bash
# =============================================================================
# rendevo-fiche-infos.sh — relève, sur le serveur Rendevo, les informations de la « fiche des valeurs propres à
# Montluçon » (dossier d'exploitation, fin de la section 2).
#
#   Usage, en root :   bash /root/kit-RESCO-<version>/serveur/rendevo-fiche-infos.sh
#   (le script est rangé dans la partie serveur/ du kit, à côté de l'archive d'installation)
#
# Ne modifie RIEN sur le serveur. N'écrit AUCUN mot de passe ni aucune clé. Le résultat s'affiche à l'écran et est
# écrit dans /root/fiche-rendevo-<date>.txt (et une copie dans le dossier personnel du compte SSH, pour la récupérer
# avec l'outil de copie habituel).
# =============================================================================
set -uo pipefail
umask 077
export LC_ALL=C.UTF-8

if [[ "$(id -u)" != "0" ]]; then
    echo "À lancer en root : tapez d'abord  su -  puis  bash $(readlink -f "${BASH_SOURCE[0]}")" >&2
    exit 1
fi

ENV_FILE=/etc/resco/resco.env
DESINSTALLER=/opt/resco/current/deploy/desinstaller.sh
if [[ ! -r "$ENV_FILE" || ! -r "$DESINSTALLER" ]]; then
    echo "Rendevo ne semble pas installé sur ce serveur ($ENV_FILE ou $DESINSTALLER absent)." >&2
    exit 1
fi

SORTIE="/root/fiche-rendevo-$(date +%Y-%m-%d).txt"
REGLAGES="$(mktemp)"
trap 'rm -f -- "$REGLAGES"' EXIT

# Les réglages sans secret, tels que l'assistant les relit quand on le relance (cette option NE SUPPRIME RIEN).
if ! bash "$DESINSTALLER" --reglages-seulement "$REGLAGES" </dev/null >/dev/null 2>&1; then
    : # relevé incomplet : les valeurs sont alors lues directement sur le serveur (fonction secours)
fi

# env_val CLE : valeur d'un réglage de /etc/resco/resco.env (jamais appelé pour un secret).
env_val() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$ENV_FILE" | tail -n 1 | sed 's/^"\(.*\)"$/\1/'; }
# secours CLE : la même valeur, lue directement sur le serveur, si le relevé de l'assistant ne l'a pas donnée.
secours() {
    local v
    case "$1" in
        DOMAINE) v="$(env_val RESCO_SITE_URL)"; v="${v#*://}"; printf '%s' "${v%%/*}" ;;
        FRONTAL) env_val RESCO_TRUSTED_PROXIES | tr ',' '\n' | grep -vxE '127\.0\.0\.1|::1|' | paste -sd, - ;;
        SERVEURS_NTP) sed -n 's/^[[:space:]]*NTP[[:space:]]*=[[:space:]]*//p' /etc/systemd/timesyncd.conf.d/*.conf 2>/dev/null | head -n 1 ;;
        MISES_A_JOUR_AUTO)
            if grep -qsE 'Unattended-Upgrade[[:space:]]+"1"' /etc/apt/apt.conf.d/20auto-upgrades; then echo oui; else echo non; fi ;;
        SMTP_HOTE) env_val RESCO_SMTP_HOST ;;
        SMTP_PORT) env_val RESCO_SMTP_PORT ;;
        SMTP_UTILISATEUR) env_val RESCO_SMTP_USER ;;
        MAIL_EXPEDITEUR) env_val RESCO_MAIL_FROM ;;
        ALERTES_EMAIL) env_val RESCO_OPS_ALERT_EMAILS ;;
        ANNUAIRE) if [[ -n "$(env_val RESCO_LDAP_URI)" ]]; then echo oui; else echo non; fi ;;
        ANNUAIRE_ADRESSE) env_val RESCO_LDAP_URI ;;
        ANNUAIRE_IP)
            v="$(env_val RESCO_LDAP_URI)"; v="${v#*://}"; v="${v%%[:/]*}"
            [[ -n "$v" ]] && awk -v n="${v,,}" '$1 !~ /^#/ && tolower($2) == n { print $1; exit }' /etc/hosts ;;
        ANNUAIRE_AUTORITE) env_val RESCO_LDAP_CA_FILE ;;
        ANNUAIRE_COMPTE) env_val RESCO_LDAP_BIND_DN ;;
        ANNUAIRE_BASE) env_val RESCO_LDAP_BASE_DN ;;
        ANNUAIRE_FILTRE) env_val RESCO_LDAP_USER_FILTER ;;
        ANNUAIRE_ATTRIBUT) env_val RESCO_LDAP_LOGIN_ATTRIBUTE ;;
        ANNUAIRE_SEUIL) env_val RESCO_LDAP_AD_LOCKOUT_THRESHOLD ;;
        ANNUAIRE_FENETRE) env_val RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES ;;
        CONTACT_TELEPHONE) base_val TELEPHONE ;;
        CONTACT_EMAIL) base_val EMAIL ;;
    esac
}
# val CLE : valeur d'une ligne CLE=… du relevé de l'assistant, sinon lue directement sur le serveur.
val() {
    local v
    v="$(sed -n "s/^$1=//p" "$REGLAGES" | head -n 1)"
    if [[ -z "$v" ]]; then v="$(secours "$1" 2>/dev/null || true)"; fi
    printf '%s' "$v"
}
# ligne LIBELLÉ VALEUR : une ligne de la fiche ; valeur vide → « (à compléter à la main) ».
ligne() {
    local libelle="$1" n
    n=$((60 - ${#libelle}))
    ((n < 1)) && n=1
    printf '  %s%*s: %s\n' "$libelle" "$n" "" "${2:-(à compléter à la main)}"
}
titre() { printf '\n== %s\n' "$1"; }

compte_ssh="$(logname 2>/dev/null || true)"
[[ "$compte_ssh" == "root" ]] && compte_ssh=""
ip_serveur="$(hostname -I 2>/dev/null | xargs)"

# Administrateurs, délégué à la protection des données : lus dans la base, sans rien modifier.
BASE_INFOS="$(resco-manage shell -c '
from core.models import StaffUser, SiteSettings
s = SiteSettings.objects.filter(pk=1).first() or SiteSettings()
print("DPO=" + (s.dpo_contact or ""))
print("RESPONSABLE=" + (s.controller_name or ""))
print("ETABLISSEMENT=" + (s.organization_name or ""))
print("TELEPHONE=" + (s.contact_phone or ""))
print("EMAIL=" + (s.contact_email or ""))
for u in StaffUser.objects.filter(role=StaffUser.Role.ADMIN, is_active=True).order_by("pk"):
    print("ADMIN=" + u.full_name + " <" + u.email + "> (" + ("annuaire" if u.auth_source == "ldap" else "compte local") + (", double authentification active" if u.has_mfa else ", SANS double authentification") + ")")
' 2>/dev/null || true)"
base_val() { sed -n "s/^$1=//p" <<<"$BASE_INFOS" | head -n 1; }

{
    echo "FICHE DES VALEURS PROPRES À MONTLUÇON — relevée sur le serveur le $(date '+%d/%m/%Y à %H:%M')"
    echo "Aucun mot de passe n'est écrit ici : ils restent à l'endroit prévu par la DSI pour les mots de passe."

    titre "Serveur"
    ligne "Nom de la machine Rendevo" "$(hostname -f 2>/dev/null || hostname)"
    ligne "Adresse IP interne du serveur" "$ip_serveur"
    ligne "Compte SSH de connexion (avant de passer root)" "$compte_ssh"
    ligne "Version de Debian" "$(cat /etc/debian_version 2>/dev/null)"
    ligne "Version de Rendevo en service" "$(cat /opt/resco/current/VERSION 2>/dev/null)"
    ligne "Réseau d'administration SSH de la DSI" "$(val RESEAU_ADMIN)"
    ligne "Pare-feu posé par l'assistant" "$(val PARE_FEU)"
    ligne "Serveur(s) de temps de la DSI" "$(val SERVEURS_NTP)"
    ligne "Mises à jour de sécurité automatiques" "$(val MISES_A_JOUR_AUTO)"
    ligne "Réseau de la supervision autorisé à lire /sante" "$(val RESEAU_SUPERVISION)"

    titre "Site et relais"
    ligne "Nom du site" "$(val DOMAINE)"
    ligne "Adresse IP du relais Nginx Proxy Manager, vue par le serveur" "$(val FRONTAL)"
    ligne "Administrateur du relais (nom, téléphone)" ""
    if [[ -n "$(val FRONTAL)" ]]; then
        ligne "Certificat HTTPS" "sur le relais de la DSI"
    else
        ligne "Certificat HTTPS" "$(val CERTIFICAT)"
    fi

    titre "Envoi des e-mails"
    ligne "Relais d'envoi des e-mails (SMTP) : nom" "$(val SMTP_HOTE)"
    ligne "Port du relais" "$(val SMTP_PORT)"
    ligne "Identifiant sur le relais" "$(val SMTP_UTILISATEUR)"
    ligne "Expéditeur des e-mails" "$(val MAIL_EXPEDITEUR)"
    ligne "Adresse prévenue des pannes et des alertes de sécurité" "$(val ALERTES_EMAIL)"

    titre "Conservatoire et administrateurs"
    ligne "Établissement" "$(base_val ETABLISSEMENT)"
    ligne "Téléphone affiché aux familles" "$(val CONTACT_TELEPHONE)"
    ligne "E-mail de contact affiché aux familles" "$(val CONTACT_EMAIL)"
    ligne "Responsable du traitement" "$(base_val RESPONSABLE)"
    ligne "Délégué à la protection des données" "$(base_val DPO)"
    admins="$(sed -n 's/^ADMIN=//p' <<<"$BASE_INFOS")"
    if [[ -n "$admins" ]]; then
        echo "  Administrateurs de Rendevo (comptes actifs) :"
        while IFS= read -r a; do echo "    - $a"; done <<<"$admins"
    else
        ligne "Administrateurs de Rendevo" ""
    fi

    titre "Annuaire de la collectivité"
    if [[ "$(val ANNUAIRE)" == "oui" ]]; then
        adresse="$(val ANNUAIRE_ADRESSE)"
        ligne "Adresse du contrôleur" "$adresse"
        ligne "Adresse IPv4 fixe de ce contrôleur" "$(val ANNUAIRE_IP)"
        if [[ "$(env_val RESCO_LDAP_TLS)" == "non" || "$adresse" == ldap://* ]]; then
            ligne "Connexion sans chiffrement décidée par la DSI" "oui (date et nom de la personne : à compléter)"
            ligne "Fichier de l'autorité de certification" "sans objet (connexion sans chiffrement)"
        else
            ligne "Connexion sans chiffrement décidée par la DSI" "non"
            ligne "Fichier de l'autorité de certification" "$(val ANNUAIRE_AUTORITE)"
        fi
        ligne "Compte de service en lecture seule" "$(val ANNUAIRE_COMPTE)"
        ligne "Unité d'organisation (base de recherche) des agents" "$(val ANNUAIRE_BASE)"
        ligne "Filtre de recherche des agents (groupe d'admission compris)" "$(val ANNUAIRE_FILTRE)"
        ligne "Attribut qui porte l'adresse e-mail" "$(val ANNUAIRE_ATTRIBUT)"
        ligne "Seuil de verrouillage des comptes" "$(val ANNUAIRE_SEUIL)"
        ligne "Minutes avant remise à zéro du compteur" "$(val ANNUAIRE_FENETRE)"
        if systemctl is-enabled resco-ldap-check.timer >/dev/null 2>&1; then
            ligne "Contrôle quotidien de l'annuaire" "activé"
        else
            ligne "Contrôle quotidien de l'annuaire" "non activé"
        fi
    else
        echo "  Connexion par l'annuaire : non réglée sur ce serveur."
    fi

    titre "Copies et contacts"
    # Fichier du dossier des sauvegardes (au compte de l'application) : lu seulement s'il n'est pas un lien (SRV-07).
    if [[ -f /var/backups/resco/derniere-copie-hors-serveur && ! -L /var/backups/resco/derniere-copie-hors-serveur ]]; then
        ligne "Dernière copie hors du serveur notée" "$(timeout 5 head -c 64 /var/backups/resco/derniere-copie-hors-serveur | head -n 1)"
    else
        ligne "Dernière copie hors du serveur notée" "aucune"
    fi
    ligne "Lieux de rangement des clés USB « Rendevo A » et « Rendevo B »" ""
    ligne "Référent de la DSI (nom, téléphone)" ""
    ligne "Auteur de l'application à prévenir (nom, adresse e-mail)" ""

    titre "Réglages relais (commande resco-infos-relais)"
    resco-infos-relais 2>/dev/null | sed 's/^/  /' || echo "  (commande indisponible)"

    supplements="$(sed -n '/^# Réglages supplémentaires/,$p' "$REGLAGES" | grep -E '^RESCO_[A-Z0-9_]+=' |
        grep -vE '^RESCO_[A-Z0-9_]*(PASSWORD|SECRET|KEY|TOKEN)[A-Z0-9_]*=' || true)"
    if [[ -n "$supplements" ]]; then
        titre "Autres réglages du fichier /etc/resco/resco.env (sans secret)"
        while IFS= read -r a; do echo "  $a"; done <<<"$supplements"
    fi
} >"$SORTIE"

cat "$SORTIE"
echo
echo "Fiche écrite dans : $SORTIE"
if [[ -n "$compte_ssh" && -d "/home/$compte_ssh" ]]; then
    install -m 0600 -o "$compte_ssh" "$SORTIE" "/home/$compte_ssh/$(basename "$SORTIE")" &&
        echo "Copie à récupérer avec l'outil de copie habituel : /home/$compte_ssh/$(basename "$SORTIE")"
fi
echo "Une fois les valeurs reportées dans la procédure, supprimez ces fichiers (ils décrivent le réseau interne)."
