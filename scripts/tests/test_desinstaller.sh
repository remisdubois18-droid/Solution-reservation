#!/usr/bin/env bash
# =============================================================================
# Test de la désinstallation complète (deploy/desinstaller.sh) et de la réinstallation avec les réglages gardés
# (deploy/assistant.sh). Rien n'est installé ni supprimé sur la machine : un faux serveur est écrit dans un dossier de
# test (application, configuration, sauvegardes, services, site nginx, certificat, /etc/hosts, pare-feu…), et les
# commandes systemctl, nginx, certbot, getent, userdel, groupdel et psql sont remplacées par des fausses qui notent ce
# qu'on leur demande. L'utilisateur système du test n'existe pas sur la machine.
#
# Garanties vérifiées :
#   1. rien d'installé : rien à faire ; mauvaise confirmation : RIEN n'est supprimé ;
#   2. désinstallation complète, lancée depuis l'application elle-même (/opt/resco/current/deploy) : application,
#      configuration, données, services (et leurs liens d'activation), site nginx et ses fichiers, journaux
#      de nginx et des mises à jour, commandes resco-*, base et rôle PostgreSQL, utilisateur système, ligne du
#      contrôleur dans /etc/hosts ; ce qui n'est pas à l'application reste (autres sites, unités, lignes de la DSI dans
#      /etc/hosts, commande posée par la DSI), ainsi que le pare-feu, l'heure, les mises à jour automatiques, le
#      certificat, la clé de confiance des livraisons et, par défaut, les SAUVEGARDES du serveur (constat EXP-11 de
#      l'audit du 21/12/2026), passées à root et annoncées ;
#   3. réglages gardés : fichier 0600 SANS AUCUN secret (mots de passe, clés, secret Microsoft), au format du fichier
#      de réponses de l'assistant (relu sans erreur par --reponses), avec le nom du site, les réseaux, le certificat,
#      le relais d'envoi, l'annuaire (autorité copiée à côté) et les réglages ajoutés ; jamais le premier administrateur ;
#   4. options --supprimer-sauvegardes (seconde confirmation exigée ; mauvaise réponse : RIEN n'est supprimé ; relancé
#      après une désinstallation : supprime les sauvegardes restées), --garder-sauvegardes (défaut), les deux ensemble
#      refusées, --supprimer-certificat (Let's Encrypt compris) et --ne-rien-garder ; base sur un
#      autre serveur jamais supprimée ; frontal repris tel quel ; certificat temporaire supprimé (sans toucher à
#      celui de Let's Encrypt) ;
#   5. assistant : les réglages gardés sont proposés par défaut (jamais un mot de passe), le filtre de l'annuaire
#      gardé n'écrase pas celui d'un groupe tapé, les réglages ajoutés sont recopiés sans remplacer une valeur déjà
#      enregistrée, et le certificat gardé dans /etc/ssl/resco se réinstalle sur lui-même.
#
# Prérequis : bash, coreutils, python3, openssl, être root (droits des fichiers). Ni réseau, ni base.
# Usage :  sudo scripts/tests/test_desinstaller.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») et code passé entre apostrophes à « bash -c » :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
[[ "$(id -u)" -eq 0 ]] || { echo "À lancer en root (droits et propriétaires des fichiers)."; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

S="$WORK/serveur"         # racine du faux serveur
BIN="$WORK/bin"           # fausses commandes
NOTES="$WORK/notes"       # ce que les fausses commandes ont reçu
USAGER="resco-essai-desinstallation"
MARK_HOSTS="# Rendevo : contrôleur de l'annuaire (deploy/assistant.sh)"
MARK_NFT="# Pare-feu écrit par deploy/assistant.sh (Rendevo)"
CONFIRMATION_SAUVEGARDES="SUPPRIMER LES SAUVEGARDES"
mkdir -p "$BIN" "$NOTES"

# --- Fausses commandes ------------------------------------------------------------------------------------------
# psql : répond comme une base Rendevo (12 rendez-vous, 3 agents, 1 demande de famille en attente) tant que le fichier
# $NOTES/base existe ; chaque ordre SQL est noté dans $NOTES/sql.
cat >"$BIN/psql" <<EOF
#!/bin/bash
sql=""
while [[ \$# -gt 0 ]]; do [[ "\$1" == "-c" ]] && sql="\$2"; shift; done
printf '%s\n' "\$sql" >>"$NOTES/sql"
case "\$sql" in
    *"FROM pg_database d"*) cat "$NOTES/bases-de-cote" 2>/dev/null ;;
    *"FROM pg_database"*) [[ -f "$NOTES/base" ]] && echo 1 ;;
    *"FROM core_booking"*) echo 12 ;;
    *"count(*) FROM core_staffuser"*) echo 3 ;;
    *"FROM core_familyrequest"*) echo 1 ;;
    *"SELECT email, full_name"*) echo "admin@ville.fr|Camille Durand" ;;
    *"FROM core_sitesettings"*) echo "accueil@conservatoire.fr|04 70 00 00 00" ;;
    "DROP DATABASE"*'"resco"'*) rm -f "$NOTES/base" ;;
    "DROP DATABASE"*)
        nom="\${sql#*\"}"; nom="\${nom%%\"*}"
        if [[ ! -f "$NOTES/base-tenace" ]]; then
            grep -vx "\$nom" "$NOTES/bases-de-cote" >"$NOTES/cote.tmp"; mv "$NOTES/cote.tmp" "$NOTES/bases-de-cote"
        fi ;;
esac
exit 0
EOF
# systemctl, nginx, certbot : notent leurs arguments ; « systemctl is-active nginx » répond « actif ».
for cmd in systemctl nginx certbot; do
    printf '#!/bin/bash\necho "%s $*" >>"%s/commandes"\nexit 0\n' "$cmd" "$NOTES" >"$BIN/$cmd"
done
# getent, userdel, groupdel : l'utilisateur du test existe tant qu'il est dans $NOTES/usagers.
cat >"$BIN/getent" <<EOF
#!/bin/bash
grep -qx "\$2" "$NOTES/usagers" 2>/dev/null
EOF
cat >"$BIN/userdel" <<EOF
#!/bin/bash
echo "userdel \$*" >>"$NOTES/commandes"
grep -vx "\$1" "$NOTES/usagers" >"$NOTES/usagers.tmp"; mv "$NOTES/usagers.tmp" "$NOTES/usagers"
EOF
printf '#!/bin/bash\necho "groupdel $*" >>"%s/commandes"\n' "$NOTES" >"$BIN/groupdel"
chmod 755 "$BIN"/*

# --- Certificats d'essai ------------------------------------------------------------------------------------------
# Autorité de test (sert aussi d'autorité de l'annuaire), certificat « de la DSI » qu'elle signe, et certificat
# temporaire auto-signé.
C="$WORK/certificats"
mkdir -p "$C"
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$C/ca.key" -out "$C/ca.pem" -days 30 -subj "/CN=Autorite essai" \
    >/dev/null 2>&1
openssl req -newkey rsa:2048 -nodes -keyout "$C/dsi.key" -out "$C/dsi.csr" -subj "/CN=reservation.ville.fr" \
    >/dev/null 2>&1
printf 'subjectAltName=DNS:reservation.ville.fr\n' >"$C/ext.cnf"
openssl x509 -req -in "$C/dsi.csr" -CA "$C/ca.pem" -CAkey "$C/ca.key" -CAcreateserial -out "$C/dsi.pem" -days 30 \
    -extfile "$C/ext.cnf" >/dev/null 2>&1
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$C/tmp.key" -out "$C/tmp.pem" -days 30 \
    -subj "/CN=reservation.ville.fr" >/dev/null 2>&1

# --- Faux serveur -------------------------------------------------------------------------------------------------
# installer_faux_serveur [standard|frontal|letsencrypt] [dsi|temporaire] : écrit un serveur Rendevo complet.
installer_faux_serveur() {
    local mode="${1:-standard}" cert="${2:-dsi}" version=0.7.0-rc5 rel
    rm -rf "${S:?}" "${NOTES:?}"/*
    mkdir -p "$S"
    rel="$S/opt/resco/releases/$version"
    mkdir -p "$rel/scripts" "$S/opt/resco/releases/0.7.0-rc4"
    cp -R "$REPO/deploy" "$rel/deploy"
    cp -R "$REPO/scripts/lib" "$rel/scripts/lib"
    ln -s "$rel" "$S/opt/resco/current"

    mkdir -p "$S/etc/resco"
    cp "$C/ca.pem" "$S/etc/resco/ldap-ca.pem"
    echo "cle de confiance de l'auteur" >"$S/etc/resco/signataires-autorises"
    cat >"$S/etc/resco/resco.env" <<EOF
RESCO_ENV=production
RESCO_SITE_URL=https://reservation.ville.fr
RESCO_ALLOWED_HOSTS=reservation.ville.fr
RESCO_SECRET_KEY=valeur-secrete-django
RESCO_LINK_KEY=valeur-secrete-liens
RESCO_TOTP_KEY=valeur-secrete-totp
RESCO_DB_NAME=resco
RESCO_MAIL_FROM='Ville de Montluçon <ne-pas-repondre@ville.fr>'
RESCO_SMTP_HOST=relais.ville.fr
RESCO_SMTP_PORT=587
RESCO_SMTP_USER=rendevo
RESCO_SMTP_PASSWORD=valeur-secrete-relais
RESCO_LDAP_URI=ldaps://dc1.ville.local:636
RESCO_LDAP_CA_FILE=$S/etc/resco/ldap-ca.pem
RESCO_LDAP_BIND_DN='CN=svc-resco,OU=Comptes de service,DC=ville,DC=local'
RESCO_LDAP_BIND_PASSWORD=valeur-secrete-annuaire
RESCO_LDAP_BASE_DN=OU=Agents,DC=ville,DC=local
RESCO_LDAP_USER_FILTER=(&(objectCategory=person)(memberOf=CN=Rendevo,OU=Groupes,DC=ville,DC=local))
RESCO_LDAP_LOGIN_ATTRIBUTE=mail
RESCO_LDAP_AD_LOCKOUT_THRESHOLD=5
RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=30
RESCO_HSTS_SECONDS=300
RESCO_STATIC_ROOT=/opt/resco/releases/$version/static
RESCO_BACKUP_KEEP_DAILY=20
RESCO_LICENSEE_NAME=Ville de Montluçon
RESCO_AUTHOR_NAME=
RESCO_TRUSTED_PROXIES=127.0.0.1,::1
RESCO_OIDC_ISSUER=https://login.microsoftonline.com/1234/v2.0
RESCO_OIDC_CLIENT_ID=client-5678
RESCO_OIDC_CLIENT_SECRET=valeur-secrete-microsoft
EOF
    if [[ "$mode" == "distante" ]]; then echo "RESCO_DB_HOST=base.ville.local" >>"$S/etc/resco/resco.env"; fi

    mkdir -p "$S/var/lib/resco" "$S/var/backups/resco" "$S/var/lib/resco-mise-a-jour" "$S/var/log/resco-mise-a-jour"
    echo donnees >"$S/var/lib/resco/fichier"
    echo copie >"$S/var/backups/resco/resco-20261208T020000Z-quotidienne.dump"
    echo journal >"$S/var/log/resco-mise-a-jour/maj.log"

    mkdir -p "$S/systemd/timers.target.wants" "$S/systemd/resco-backup.service.d"
    local u
    for u in resco.service resco-backup.service resco-backup.timer resco-ldap-check.service resco-ldap-check.timer \
        resco-alerte@.service autre.service; do
        echo "[Unit]" >"$S/systemd/$u"
    done
    echo "[Service]" >"$S/systemd/resco-backup.service.d/base-distante.conf"
    ln -s "$S/systemd/resco-backup.timer" "$S/systemd/timers.target.wants/resco-backup.timer"

    mkdir -p "$S/sbin"
    ln -s "$rel/scripts/manage.sh" "$S/sbin/resco-manage"
    ln -s "$rel/scripts/infos_relais.sh" "$S/sbin/resco-infos-relais"
    echo "commande de la DSI" >"$S/sbin/resco-backup"
    echo "autre outil" >"$S/sbin/autre-outil"

    local n="$S/nginx" modele=resco.conf lignes=""
    mkdir -p "$n/sites-available" "$n/sites-enabled" "$n/snippets" "$S/pages" "$S/log/nginx"
    if [[ "$mode" == "frontal" ]]; then
        modele=resco-frontal.conf
        lignes="    set_real_ip_from 10.0.0.2;"$'\n'
    fi
    LINES="$lignes" awk '/# @FRONTAUX@/ { printf "%s", ENVIRON["LINES"]; next }
        { gsub(/reservation\.exemple\.fr/, "reservation.ville.fr"); print }' \
        "$REPO/deploy/nginx/$modele" >"$n/sites-available/resco"
    if [[ "$mode" == "letsencrypt" ]]; then
        sed -E -i "s#^([[:space:]]*ssl_certificate[[:space:]]+)[^;]+;#\\1$S/letsencrypt/live/reservation.ville.fr/fullchain.pem;#" \
            "$n/sites-available/resco"
        mkdir -p "$S/letsencrypt/accounts/acme-v02.api.letsencrypt.org/directory/abc"
        printf '{"body": {"contact": ["mailto:dsi@ville.fr"]}}\n' \
            >"$S/letsencrypt/accounts/acme-v02.api.letsencrypt.org/directory/abc/regr.json"
    fi
    ln -s "$n/sites-available/resco" "$n/sites-enabled/resco"
    cp "$REPO/deploy/nginx/resco-noms-inconnus.conf" "$n/sites-available/resco-noms-inconnus" 2>/dev/null ||
        echo "server {}" >"$n/sites-available/resco-noms-inconnus"
    ln -s "$n/sites-available/resco-noms-inconnus" "$n/sites-enabled/resco-noms-inconnus"
    echo "server {}" >"$n/sites-available/autre"
    cp "$REPO/deploy/nginx/resco-http.inc" "$REPO/deploy/nginx/resco-locations.inc" "$n/snippets/"
    cp "$n/snippets/resco-locations.inc" "$n/snippets/resco-locations.inc.avant-0.6.0"
    printf '# Réseaux de la supervision\n#     allow 192.0.2.0/24;\nallow 198.51.100.0/24;\nallow 127.0.0.1;\n' \
        >"$n/snippets/resco-supervision.inc"
    echo "# autre" >"$n/snippets/autre.inc"
    echo "<html></html>" >"$S/pages/maintenance.html"
    echo "acces" >"$S/log/nginx/resco-access.log"
    echo "acces" >"$S/log/nginx/access.log"

    mkdir -p "$S/tls"
    if [[ "$cert" == "dsi" ]]; then
        cp "$C/dsi.pem" "$S/tls/fullchain.pem"
        cp "$C/dsi.key" "$S/tls/privkey.pem"
    else
        cp "$C/tmp.pem" "$S/tls/fullchain.pem"
        cp "$C/tmp.key" "$S/tls/privkey.pem"
    fi

    printf '127.0.0.1 localhost\n10.0.0.9 intranet.ville.local # ligne de la DSI\n192.0.2.10  dc1.ville.local  %s\n' \
        "$MARK_HOSTS" >"$S/hosts"
    cp "$S/hosts" "$WORK/hosts.avant"
    cat >"$S/nftables.conf" <<EOF
$MARK_NFT
table inet filter {
    chain input {
        tcp dport 22 ip saddr { 192.0.2.0/24, 203.0.113.5 } accept
        tcp dport 22 ip6 saddr { 2001:db8::/32 } accept
        tcp dport { 80, 443 } accept
    }
}
EOF
    mkdir -p "$S/timesyncd"
    printf '# Écrit par deploy/assistant.sh (Rendevo)\n[Time]\nNTP=ntp1.ville.local ntp2.ville.local\n' >"$S/timesyncd/resco.conf"
    printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' >"$S/20auto-upgrades"
    printf 'DPkg::Post-Invoke { "true"; };\n' >"$S/85resco-relance"  # relance après les paquets (SRV-12)

    mkdir -p "$S/root/kit-RESCO-$version/resco-$version" "$S/root/rendevo-a-copier"
    echo kit >"$S/root/kit-RESCO-$version.zip"
    echo kit >"$S/root/kit-RESCO-$version/resco-$version.tar.gz"
    echo copie >"$S/root/rendevo-a-copier/rendevo-cles-20261208.chiffre"

    echo "$USAGER" >"$NOTES/usagers"
    if [[ "$mode" != "distante" ]]; then touch "$NOTES/base"; fi
}

# desinstaller CONFIRMATION [OPTION…] : lance le script de l'application installée (comme on le ferait depuis
# /opt/resco/current/deploy) ; OUT, RC.
desinstaller() {
    local confirmation="$1" script="$S/opt/resco/current/deploy/desinstaller.sh"
    shift
    [[ -x "$script" ]] || script="$REPO/deploy/desinstaller.sh"
    OUT="$(faux_serveur "$script" "$@" <<<"$confirmation" 2>&1)"
    RC=$?
}
# faux_serveur COMMANDE… : lance COMMANDE avec les emplacements du faux serveur.
faux_serveur() {
    env PATH="$BIN:$PATH" RESCO_PG_ADMIN_CMD="$BIN/psql" RESCO_USER="$USAGER" \
        RESCO_PREFIX="$S/opt/resco" RESCO_ETC="$S/etc/resco" RESCO_DATA="$S/var/lib/resco" \
        RESCO_BACKUP_DIR="$S/var/backups/resco" RESCO_SYSTEMD_DIR="$S/systemd" RESCO_BIN_DIR="$S/sbin" \
        RESCO_NGINX_DIR="$S/nginx" RESCO_NGINX_PAGES="$S/pages" RESCO_NGINX_LOG_DIR="$S/log/nginx" \
        RESCO_TLS_DIR="$S/tls" RESCO_LETSENCRYPT_DIR="$S/letsencrypt" RESCO_HOSTS_FILE="$S/hosts" \
        RESCO_NFT_FILE="$S/nftables.conf" RESCO_TIMESYNCD_FILE="$S/timesyncd/resco.conf" \
        RESCO_APT_AUTO_FILE="$S/20auto-upgrades" RESCO_APT_RELANCE_FILE="$S/85resco-relance" \
        RESCO_MAJ_WORK="$S/var/lib/resco-mise-a-jour" \
        RESCO_MAJ_LOG_DIR="$S/var/log/resco-mise-a-jour" RESCO_LIEUX_DES_KITS="$S/root" \
        RESCO_REGLAGES_GARDES="$S/root/rendevo-reglages-gardes.conf" \
        RESCO_ANNUAIRE_GARDEE="$S/root/rendevo-annuaire-ca.pem" RESCO_ENV_FILE="$S/etc/resco/resco.env" \
        "$@"
}
GARDES="$S/root/rendevo-reglages-gardes.conf"
valeur() { sed -n "s/^$1=//p" "$GARDES" | head -n 1; }

echo "== 0. Les marques sont celles de l'assistant"
for m in "$MARK_HOSTS" "$MARK_NFT"; do
    if grep -qF "$m" "$REPO/deploy/assistant.sh" && grep -qF "$m" "$REPO/deploy/desinstaller.sh"; then
        ok "marque identique : $m"
    else
        fail "marque différente dans l'assistant et la désinstallation : $m"
    fi
done

echo "== 1. Rien d'installé ; mauvaise confirmation"
rm -rf "${S:?}" "${NOTES:?}"/*
mkdir -p "$S"
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$OUT" == *"Rien à désinstaller"* ]] && ok "rien d'installé : rien à faire" || fail "rien d'installé ($RC) : $OUT"

installer_faux_serveur
desinstaller "reservation.ville"
if [[ "$RC" -eq 0 && "$OUT" == *"Annulé : rien n'a été supprimé"* && -d "$S/opt/resco" && -f "$S/etc/resco/resco.env" &&
    -f "$NOTES/base" && ! -e "$GARDES" ]] && ! grep -q DROP "$NOTES/sql" 2>/dev/null; then
    ok "mauvaise confirmation : rien n'est supprimé, rien n'est écrit"
else
    fail "mauvaise confirmation ($RC) : $OUT"
fi
[[ "$OUT" == *"12 rendez-vous, 3 compte(s) d'agents"* && "$OUT" == *"encore à traiter : 1"* ]] &&
    ok "l'inventaire montre les rendez-vous, les agents et la demande de famille en attente" || fail "inventaire : $OUT"

echo "== 2. Désinstallation complète (lancée depuis /opt/resco/current/deploy)"
installer_faux_serveur
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$OUT" == *"Rendevo est désinstallé"* ]] && ok "terminée" || fail "désinstallation ($RC) : $OUT"
restes=""
for p in opt/resco var/lib/resco var/lib/resco-mise-a-jour var/log/resco-mise-a-jour \
    etc/resco/resco.env etc/resco/ldap-ca.pem systemd/resco.service systemd/resco-backup.timer \
    systemd/resco-ldap-check.timer systemd/resco-alerte@.service systemd/resco-backup.service.d systemd/timers.target.wants/resco-backup.timer \
    sbin/resco-manage sbin/resco-infos-relais nginx/sites-available/resco nginx/sites-enabled/resco \
    nginx/sites-available/resco-noms-inconnus nginx/sites-enabled/resco-noms-inconnus nginx/snippets/resco-http.inc \
    nginx/snippets/resco-locations.inc nginx/snippets/resco-locations.inc.avant-0.6.0 \
    nginx/snippets/resco-supervision.inc pages log/nginx/resco-access.log 85resco-relance; do
    if [[ -e "$S/$p" || -L "$S/$p" ]]; then restes+=" $p"; fi
done
[[ -z "$restes" ]] && ok "application, données, services, site nginx, journaux et commandes supprimés" ||
    fail "il reste :$restes"
[[ -f "$S/var/backups/resco/resco-20261208T020000Z-quotidienne.dump" && "$(stat -c '%U' "$S/var/backups/resco")" == "root" &&
    "$(stat -c '%U' "$S/var/backups/resco/resco-20261208T020000Z-quotidienne.dump")" == "root" ]] &&
    ok "sans option : les sauvegardes du serveur sont gardées (passées à root)" || fail "sauvegardes non gardées : $OUT"
[[ "$OUT" == *"Gardé : les sauvegardes du serveur"* && "$OUT" == *"sauf ses sauvegardes, gardées dans"* &&
    "$OUT" == *"--supprimer-sauvegardes"* && "$OUT" != *"$CONFIRMATION_SAUVEGARDES"* ]] &&
    ok "sauvegardes gardées : annoncées avant et après, avec l'option pour les supprimer ; pas de seconde question" ||
    fail "annonce des sauvegardes gardées : $OUT"
# Plus ancienne sauvegarde du faux serveur : 08/12/2026 ; durée annoncée aux familles : 35 jours (la plus longue des
# deux bornes : RESCO_BACKUP_KEEP_DAILY=20, sauvegardes manuelles 35 par défaut).
[[ "$OUT" == *"à supprimer au plus tard le 12/01/2027"* && "$OUT" == *"au plus tard le 12/01/2027 : deploy/desinstaller.sh --supprimer-sauvegardes"* ]] &&
    ok "sauvegardes gardées : date limite de suppression (durée annoncée aux familles) donnée avant et après" ||
    fail "date limite des sauvegardes gardées : $OUT"
grep -q 'DROP DATABASE IF EXISTS "resco" WITH (FORCE)' "$NOTES/sql" && grep -q 'DROP ROLE IF EXISTS "resco"' "$NOTES/sql" &&
    ok "base et rôle PostgreSQL supprimés" || fail "ordres SQL : $(cat "$NOTES/sql")"
grep -q "userdel $USAGER" "$NOTES/commandes" && ! grep -qx "$USAGER" "$NOTES/usagers" &&
    ok "utilisateur système supprimé" || fail "utilisateur : $(cat "$NOTES/commandes")"
grep -q "systemctl disable --now" "$NOTES/commandes" && grep -q "systemctl reload nginx" "$NOTES/commandes" &&
    ok "services arrêtés, nginx relu" || fail "commandes : $(cat "$NOTES/commandes")"
# Un gabarit d'unité ne s'arrête pas par son nom : systemctl refuserait toute la commande (audit EXP-02).
grep "systemctl disable --now" "$NOTES/commandes" | grep -q "resco-backup.timer" &&
    ! grep "systemctl" "$NOTES/commandes" | grep -qF "resco-alerte@.service" &&
    ok "gabarit resco-alerte@.service supprimé sans être passé à systemctl" || fail "commandes : $(cat "$NOTES/commandes")"
gardes=""
for p in systemd/autre.service nginx/sites-available/autre nginx/snippets/autre.inc log/nginx/access.log \
    sbin/resco-backup sbin/autre-outil nftables.conf timesyncd/resco.conf 20auto-upgrades tls/fullchain.pem \
    tls/privkey.pem etc/resco/signataires-autorises root/kit-RESCO-0.7.0-rc5.zip \
    root/kit-RESCO-0.7.0-rc5/resco-0.7.0-rc5.tar.gz; do
    [[ -e "$S/$p" ]] || gardes+=" $p"
done
[[ -z "$gardes" ]] && ok "gardés : autres sites et services, commande de la DSI, pare-feu, heure, mises à jour, certificat, clé de confiance, kit" ||
    fail "supprimés à tort :$gardes"
[[ "$OUT" == *"n'est pas un raccourci posé par l'installation"* ]] && ok "commande posée par la DSI signalée et laissée" ||
    fail "commande de la DSI non signalée"
if diff <(grep -vF "$MARK_HOSTS" "$WORK/hosts.avant") "$S/hosts" >/dev/null && ! grep -qF "$MARK_HOSTS" "$S/hosts"; then
    ok "/etc/hosts : seule la ligne du contrôleur est retirée"
else
    fail "/etc/hosts : $(cat "$S/hosts")"
fi
[[ "$OUT" == *"$S/root/kit-RESCO-0.7.0-rc5 "* && "$OUT" == *"$S/root/kit-RESCO-0.7.0-rc5.zip"* &&
    "$OUT" == *"rendevo-cles-20261208.chiffre"* && "$OUT" == *"./deploy/assistant.sh"* ]] &&
    ok "rappels : kit, copies encore présents, commande de réinstallation" || fail "rappels : $OUT"
[[ "$OUT" != *"kit-RESCO-0.7.0-rc5/resco-0.7.0-rc5"* ]] &&
    ok "rappels : le dossier du kit est cité seul, sans ce qu'il contient" || fail "rappels : $OUT"

echo "== 2 bis. Bases laissées par une restauration"
installer_faux_serveur
printf 'resco_avant_restauration_20261201_0200\nresco_essai\n' >"$NOTES/bases-de-cote"
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$OUT" == *"« resco_avant_restauration_20261201_0200 » : 12 rendez-vous"* && "$OUT" == *"« resco_essai »"* ]] &&
    ok "elles sont annoncées avant la confirmation" || fail "bases mises de côté ($RC) : $OUT"
cote="$(grep -n 'DROP DATABASE IF EXISTS "resco_avant_restauration_20261201_0200" WITH (FORCE)' "$NOTES/sql" | cut -d: -f1)"
role="$(grep -n 'DROP ROLE' "$NOTES/sql" | head -n 1 | cut -d: -f1)"
[[ -n "$cote" && -n "$role" && "$cote" -lt "$role" && ! -s "$NOTES/bases-de-cote" ]] &&
    ok "elles sont supprimées, avant le rôle PostgreSQL" || fail "ordres SQL : $(cat "$NOTES/sql")"
installer_faux_serveur
echo resco_essai >"$NOTES/bases-de-cote"
touch "$NOTES/base-tenace"
desinstaller "reservation.ville.fr"
[[ "$OUT" == *"base resco_essai"* && "$OUT" != *"Rendevo est désinstallé"* ]] &&
    ok "une base qui reste est signalée : la fin n'est pas annoncée" || fail "base restée ($RC) : $OUT"
installer_faux_serveur
rm -f "$NOTES/base"
echo resco_essai >"$NOTES/bases-de-cote"
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && ! -s "$NOTES/bases-de-cote" ]] && grep -q "DROP ROLE" "$NOTES/sql" && ok "base principale déjà partie : les autres sont supprimées aussi" ||
    fail "sans base principale ($RC) : $OUT"
installer_faux_serveur
desinstaller "reservation.ville.fr"

echo "== 3. Réglages gardés"
[[ -f "$GARDES" && "$(stat -c '%a' "$GARDES")" == "600" ]] && ok "fichier écrit, en 0600" || fail "fichier des réglages gardés absent ou mal protégé"
if grep -qE 'valeur-secrete|PASSWORD|SECRET|_KEY=|RESCO_HSTS|RESCO_SITE_URL|RESCO_STATIC_ROOT|RESCO_DB_' "$GARDES"; then
    fail "un secret ou un réglage à ne pas reprendre est dans le fichier : $(grep -E 'valeur-secrete|PASSWORD|SECRET|_KEY=|RESCO_HSTS|RESCO_SITE_URL|RESCO_STATIC_ROOT|RESCO_DB_' "$GARDES")"
else
    ok "aucun secret, aucune clé, ni durée HSTS de l'essai, ni base de données"
fi
attendu="reservation.ville.fr||192.0.2.0/24,203.0.113.5,2001:db8::/32|oui|198.51.100.0/24|ntp1.ville.local ntp2.ville.local|oui"
obtenu="$(valeur DOMAINE)|$(valeur FRONTAL)|$(valeur RESEAU_ADMIN)|$(valeur PARE_FEU)|$(valeur RESEAU_SUPERVISION)|$(valeur SERVEURS_NTP)|$(valeur MISES_A_JOUR_AUTO)"
[[ "$obtenu" == "$attendu" ]] && ok "nom du site, réseaux (SSH, supervision), pare-feu, heure, mises à jour" || fail "réseaux : $obtenu"
[[ "$(valeur CERTIFICAT)|$(valeur CERTIFICAT_FULLCHAIN)|$(valeur CERTIFICAT_CLE)" == "dsi|$S/tls/fullchain.pem|$S/tls/privkey.pem" ]] &&
    ok "certificat de la DSI : ses fichiers gardés sont proposés" || fail "certificat : $(valeur CERTIFICAT)"
[[ "$(valeur MAIL_EXPEDITEUR)|$(valeur SMTP_HOTE)|$(valeur SMTP_PORT)|$(valeur SMTP_UTILISATEUR)" == "Ville de Montluçon <ne-pas-repondre@ville.fr>|relais.ville.fr|587|rendevo" ]] &&
    ok "relais d'envoi, sans son mot de passe" || fail "relais : $(grep -E '^(MAIL|SMTP)' "$GARDES")"
attendu="oui|ldaps://dc1.ville.local:636|192.0.2.10|$S/root/rendevo-annuaire-ca.pem|CN=svc-resco,OU=Comptes de service,DC=ville,DC=local|OU=Agents,DC=ville,DC=local|5|30"
obtenu="$(valeur ANNUAIRE)|$(valeur ANNUAIRE_ADRESSE)|$(valeur ANNUAIRE_IP)|$(valeur ANNUAIRE_AUTORITE)|$(valeur ANNUAIRE_COMPTE)|$(valeur ANNUAIRE_BASE)|$(valeur ANNUAIRE_SEUIL)|$(valeur ANNUAIRE_FENETRE)"
[[ "$obtenu" == "$attendu" ]] && cmp -s "$S/root/rendevo-annuaire-ca.pem" "$C/ca.pem" &&
    ok "annuaire, sans le mot de passe du compte de service ; autorité copiée à côté" || fail "annuaire : $obtenu"
[[ "$(valeur ANNUAIRE_FILTRE)" == "(&(objectCategory=person)(memberOf=CN=Rendevo,OU=Groupes,DC=ville,DC=local))" ]] &&
    ok "filtre de l'annuaire relu à l'identique" || fail "filtre : $(valeur ANNUAIRE_FILTRE)"
! grep -qE '^ADMIN_(EMAIL|NOM)=' "$GARDES" && ! grep -q 'admin@ville.fr' "$GARDES" &&
    ok "premier administrateur jamais gardé (jamais pré-rempli)" || fail "administrateur gardé : $(grep '^ADMIN' "$GARDES")"
[[ "$(valeur CONTACT_TELEPHONE)|$(valeur CONTACT_EMAIL)" == "04 70 00 00 00|accueil@conservatoire.fr" ]] &&
    ok "coordonnées du conservatoire" || fail "coordonnées : $(grep '^CONTACT' "$GARDES")"
[[ "$(valeur RESCO_BACKUP_KEEP_DAILY)|$(valeur RESCO_LICENSEE_NAME)" == "20|Ville de Montluçon" ]] &&
    ok "réglages ajoutés à la main" || fail "réglages ajoutés : $(grep '^RESCO_' "$GARDES")"
! grep -qE '^RESCO_(TRUSTED_PROXIES|AUTHOR_NAME)=' "$GARDES" &&
    ok "lignes du modèle laissées à leur valeur (vide, relais nginx local) : pas des réglages ajoutés" ||
    fail "lignes du modèle reprises : $(grep -E '^RESCO_(TRUSTED|AUTHOR)' "$GARDES")"
grep -qx '#   RESCO_OIDC_CLIENT_ID=client-5678' "$GARDES" && ! grep -q '^RESCO_OIDC' "$GARDES" &&
    ok "connexion Microsoft : notée en commentaire seulement (à régler de nouveau avec son secret)" || fail "Microsoft : $(grep OIDC "$GARDES")"
OUT="$(RESCO_REGLAGES_GARDES="$GARDES" bash -c '. "$1/deploy/assistant.sh"; rappel_connexion_microsoft' _ "$REPO" 2>&1)"
[[ "$OUT" == *"    RESCO_OIDC_CLIENT_ID=client-5678"* && "$OUT" == *"connexion-oidc.md"* && "$OUT" != *"valeur-secrete"* ]] &&
    ok "connexion Microsoft : ses réglages sont affichés à la fin de la réinstallation" || fail "rappel Microsoft : $OUT"
OUT="$(F="$GARDES" bash -c '. "$1/deploy/assistant.sh"; lire_reponses "$F"; printf "%s|%s" "${REP[DOMAINE]}" "${#SUPPLEMENTS[@]}"' _ "$REPO" 2>&1)"
[[ "$OUT" == "reservation.ville.fr|2" ]] && ok "même format que le fichier de réponses (relu par --reponses)" || fail "relecture : $OUT"

echo "== 4. Réinstallation : l'assistant propose les réglages gardés"
# assistant 'code' : fonctions de l'assistant chargées, réglages gardés lus, aucune configuration en place ; OUT, RC.
assistant() {
    OUT="$(RESCO_ENV_FILE="$WORK/absent/resco.env" RESCO_REGLAGES_GARDES="$GARDES" RESCO_HOSTS_FILE="$S/hosts" \
        RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"; set +e; lire_reglages_gardes 2>/dev/null; eval "$2"' _ "$REPO" "$1" 2>&1 </dev/null)"
    RC=$?
}
assistant 'PREPARATION=1; REP[SMTP_MOT_DE_PASSE]=tape; REP[ANNUAIRE_MOT_DE_PASSE]=tape-a-nouveau-12345678901234567890; REP[ANNUAIRE_GROUPE]=""
    poser_les_questions >/dev/null 2>&1; echo "rc=$?"
    for c in DOMAINE RESEAU_ADMIN PARE_FEU RESEAU_SUPERVISION SERVEURS_NTP CERTIFICAT CERTIFICAT_FULLCHAIN SMTP_HOTE SMTP_PORT \
        MAIL_EXPEDITEUR ANNUAIRE ANNUAIRE_ADRESSE ANNUAIRE_IP ANNUAIRE_AUTORITE ANNUAIRE_FILTRE ANNUAIRE_SEUIL ADMIN_EMAIL ADMIN_NOM \
        CONTACT_TELEPHONE CONTACT_EMAIL; do
        printf "%s=%s\n" "$c" "${REP[$c]:-}"; done
    for c in "${!GARDES[@]}"; do printf "garde:%s\n" "$c"; done'
attendu="rc=0
DOMAINE=reservation.ville.fr
RESEAU_ADMIN=192.0.2.0/24,203.0.113.5,2001:db8::/32
PARE_FEU=oui
RESEAU_SUPERVISION=198.51.100.0/24
SERVEURS_NTP=ntp1.ville.local ntp2.ville.local
CERTIFICAT=dsi
CERTIFICAT_FULLCHAIN=$S/tls/fullchain.pem
SMTP_HOTE=relais.ville.fr
SMTP_PORT=587
MAIL_EXPEDITEUR=Ville de Montluçon <ne-pas-repondre@ville.fr>
ANNUAIRE=oui
ANNUAIRE_ADRESSE=ldaps://dc1.ville.local:636
ANNUAIRE_IP=192.0.2.10
ANNUAIRE_AUTORITE=$S/root/rendevo-annuaire-ca.pem
ANNUAIRE_FILTRE=(&(objectCategory=person)(memberOf=CN=Rendevo,OU=Groupes,DC=ville,DC=local))
ANNUAIRE_SEUIL=5
ADMIN_EMAIL=
ADMIN_NOM=
CONTACT_TELEPHONE=04 70 00 00 00
CONTACT_EMAIL=accueil@conservatoire.fr"
[[ "$(grep -v '^garde:' <<<"$OUT")" == "$attendu" ]] && ok "chaque réponse gardée est proposée par défaut" ||
    fail "réponses proposées : $(diff <(echo "$attendu") <(grep -v '^garde:' <<<"$OUT"))"
grep -qE '^garde:(SMTP_MOT_DE_PASSE|ANNUAIRE_MOT_DE_PASSE)$' <<<"$OUT" && fail "un mot de passe est proposé" ||
    ok "aucun mot de passe n'est proposé (ils sont redemandés)"

assistant 'PREPARATION=0; REP[ANNUAIRE_MOT_DE_PASSE]=tape-a-nouveau-12345678901234567890
    REP[ANNUAIRE_GROUPE]="CN=Autre groupe,OU=Groupes,DC=ville,DC=local"; REP[SMTP_HOTE]=""
    poser_les_questions >/dev/null 2>&1; printf "%s" "${REP[ANNUAIRE_FILTRE]}"'
[[ "$OUT" == *"CN=Autre groupe"* && "$OUT" != *"CN=Rendevo,"* ]] && ok "groupe tapé : son filtre, pas le filtre gardé" ||
    fail "filtre avec un groupe tapé : $OUT"

printf 'RESCO_ENV=production\nRESCO_BACKUP_KEEP_DAILY=35\n' >"$WORK/reinstalle.env"
chmod 0640 "$WORK/reinstalle.env"
OUT="$(RESCO_ENV_FILE="$WORK/reinstalle.env" RESCO_REGLAGES_GARDES="$GARDES" RESCO_USER=root \
    bash -c '. "$1/deploy/assistant.sh"; lire_reglages_gardes >/dev/null 2>&1; recopier_supplements' _ "$REPO" 2>&1)"
grep -qx 'RESCO_BACKUP_KEEP_DAILY=35' "$WORK/reinstalle.env" && grep -qx "RESCO_LICENSEE_NAME=Ville de Montluçon" "$WORK/reinstalle.env" &&
    ok "réglages ajoutés recopiés ; une valeur déjà enregistrée n'est pas remplacée" || fail "recopie : $(cat "$WORK/reinstalle.env") $OUT"

# Fichier gardé par une version précédente, avec le premier administrateur : jamais proposé.
printf 'SMTP_HOTE=relais.ville.fr\nADMIN_EMAIL=admin@ville.fr\nADMIN_NOM=Camille Durand\n' >"$WORK/ancien-garde.conf"
OUT="$(RESCO_REGLAGES_GARDES="$WORK/ancien-garde.conf" bash -c '. "$1/deploy/assistant.sh"; lire_reglages_gardes >/dev/null 2>&1
    printf "%s|%s|%s" "${GARDES[SMTP_HOTE]:-}" "${GARDES[ADMIN_EMAIL]:-}" "${GARDES[ADMIN_NOM]:-}"' _ "$REPO" 2>&1)"
[[ "$OUT" == "relais.ville.fr||" ]] && ok "ancien fichier gardé : administrateur ignoré, jamais pré-rempli" ||
    fail "ancien fichier gardé : $OUT"

OUT="$(TLS="$S/tls" RESCO_TLS_DIR="$S/tls" RESCO_USER=root bash -c '. "$1/deploy/assistant.sh"
    REP[DOMAINE]=reservation.ville.fr; REP[CERTIFICAT_FULLCHAIN]="$TLS/fullchain.pem"; REP[CERTIFICAT_CLE]="$TLS/privkey.pem"
    chmod 0640 "$TLS/privkey.pem"; installer_certificat_dsi' _ "$REPO" 2>&1)"; RC=$?
[[ "$RC" -eq 0 && "$(stat -c '%a' "$S/tls/privkey.pem")" == "600" ]] && cmp -s "$S/tls/fullchain.pem" "$C/dsi.pem" &&
    ok "certificat gardé dans le dossier des certificats : réinstallé sur lui-même, droits remis" || fail "certificat gardé ($RC) : $OUT"

echo "== 4 bis. Relance de l'assistant sur un serveur installé : réglages en place proposés, rien supprimé"
installer_faux_serveur
EN_PLACE="$WORK/en-place.conf"
rm -f "$EN_PLACE"
OUT="$(faux_serveur "$REPO/deploy/desinstaller.sh" --reglages-seulement "$EN_PLACE" </dev/null 2>&1)"; RC=$?
restes=""
for p in opt/resco etc/resco/resco.env etc/resco/ldap-ca.pem var/backups/resco nginx/sites-enabled/resco; do
    [[ -e "$S/$p" ]] || restes+=" $p"
done
[[ "$RC" -eq 0 && -z "$restes" && -f "$NOTES/base" && ! -e "$GARDES" && ! -e "$S/root/rendevo-annuaire-ca.pem" ]] &&
    ! grep -q DROP "$NOTES/sql" 2>/dev/null &&
    ok "--reglages-seulement : rien n'est supprimé, ni le fichier gardé ni l'autorité copiés" ||
    fail "--reglages-seulement ($RC) : manquent :$restes ; $OUT"
[[ "$(sed -n 's/^SMTP_HOTE=//p' "$EN_PLACE")" == "relais.ville.fr" &&
    "$(sed -n 's/^ANNUAIRE_AUTORITE=//p' "$EN_PLACE")" == "$S/etc/resco/ldap-ca.pem" ]] && ! grep -q 'valeur-secrete' "$EN_PLACE" &&
    ! grep -q '^ADMIN_' "$EN_PLACE" &&
    ok "--reglages-seulement : relais, autorité en place ; ni administrateur ni mot de passe" || fail "réglages en place : $(cat "$EN_PLACE")"

# Contrôleur trouvé par le DNS (aucune ligne de l'assistant dans /etc/hosts) : les réglages sont écrits quand même.
grep -vF "$MARK_HOSTS" "$S/hosts" >"$WORK/hosts.sans" && cat "$WORK/hosts.sans" >"$S/hosts"
rm -f "$EN_PLACE"
OUT="$(faux_serveur "$REPO/deploy/desinstaller.sh" --reglages-seulement "$EN_PLACE" </dev/null 2>&1)"; RC=$?
[[ "$RC" -eq 0 ]] && grep -qx 'ANNUAIRE=oui' "$EN_PLACE" && grep -qx 'ANNUAIRE_IP=' "$EN_PLACE" &&
    ok "--reglages-seulement sans ligne du contrôleur dans /etc/hosts : réglages écrits, adresse vide" ||
    fail "sans ligne dans /etc/hosts ($RC) : $OUT $(cat "$EN_PLACE" 2>/dev/null)"
installer_faux_serveur

# assistant_installe 'code' : fonctions de l'assistant chargées, sur le faux serveur installé ; OUT.
assistant_installe() {
    OUT="$(faux_serveur bash -c '. "$1/deploy/assistant.sh"; set +e; lire_reglages_gardes 2>/dev/null
        proposer_reglages_en_place 2>&1; eval "$2"' _ "$REPO" "$1" 2>&1 </dev/null)"
}
assistant_installe 'for c in SMTP_HOTE SMTP_PORT SMTP_UTILISATEUR MAIL_EXPEDITEUR RESEAU_SUPERVISION ADMIN_EMAIL CONTACT_EMAIL; do
        printf "%s=%s\n" "$c" "${GARDES[$c]:-}"; done; for c in "${!GARDES[@]}"; do printf "garde:%s\n" "$c"; done
    printf "lus=%s\n" "$GARDES_LUS"'
[[ "$OUT" == *"Rendevo est déjà installé : ses réglages sont proposés entre crochets"* && "$OUT" == *"SMTP_HOTE=relais.ville.fr"* &&
    "$OUT" == *"SMTP_PORT=587"* && "$OUT" == *"SMTP_UTILISATEUR=rendevo"* && "$OUT" == *"ADMIN_EMAIL="$'\n'* && "$OUT" != *"admin@ville.fr"* &&
    "$OUT" == *"CONTACT_EMAIL=accueil@conservatoire.fr"* && "$OUT" == *"lus=0"* ]] &&
    ok "relance sur un serveur installé : relais, expéditeur, coordonnées proposés ; administrateur jamais pré-rempli" ||
    fail "relance : $OUT"
grep -qE '^garde:(ANNUAIRE|SMTP_MOT_DE_PASSE)' <<<"$OUT" && fail "annuaire ou mot de passe repris des réglages en place : $OUT" ||
    ok "relance : ni l'annuaire (déjà proposé par ses questions) ni aucun mot de passe repris"
[[ -d "$S/opt/resco" && -f "$S/etc/resco/resco.env" && ! -e "$GARDES" ]] && ok "relance : rien n'est supprimé ni gardé" ||
    fail "relance : fichiers modifiés"
assistant_installe 'REP[SMTP_UTILISATEUR]=rendevo; mdp_smtp_gardable && echo garde-meme; REP[SMTP_UTILISATEUR]=autre
    mdp_smtp_gardable || echo pas-autre'
[[ "$OUT" == *"garde-meme"* && "$OUT" == *"pas-autre"* ]] &&
    ok "mot de passe du relais : Entrée le garde pour le même identifiant, pas pour un autre" || fail "mot de passe gardé : $OUT"

echo "== 5. Options et cas particuliers"
installer_faux_serveur
desinstaller "reservation.ville.fr" --garder-sauvegardes
[[ "$RC" -eq 0 && -f "$S/var/backups/resco/resco-20261208T020000Z-quotidienne.dump" &&
    "$(stat -c '%U' "$S/var/backups/resco")" == "root" && ! -d "$S/opt/resco" ]] &&
    ok "--garder-sauvegardes : les sauvegardes restent (à root), le reste est supprimé" || fail "--garder-sauvegardes ($RC) : $OUT"

# Supprimer aussi les sauvegardes : option explicite ET seconde confirmation (constat EXP-11).
installer_faux_serveur
desinstaller "reservation.ville.fr"$'\n'"supprimer les sauvegardes" --supprimer-sauvegardes
if [[ "$RC" -eq 0 && "$OUT" == *"Annulé : rien n'a été supprimé"* && -d "$S/opt/resco" && -f "$S/etc/resco/resco.env" &&
    -f "$S/var/backups/resco/resco-20261208T020000Z-quotidienne.dump" && ! -e "$GARDES" ]] &&
    ! grep -q DROP "$NOTES/sql" 2>/dev/null; then
    ok "--supprimer-sauvegardes, seconde confirmation mal tapée : rien n'est supprimé"
else
    fail "--supprimer-sauvegardes, seconde confirmation mal tapée ($RC) : $OUT"
fi
[[ "$OUT" == *"Sauvegardes du serveur : $S/var/backups/resco (1 copie(s)"* && "$OUT" == *"dernières copies des données"* &&
    "$OUT" == *"Copie hors du serveur : jamais faite"* && "$OUT" == *"resco-copie-hors-serveur --pour root"* ]] &&
    ok "--supprimer-sauvegardes : sauvegardes annoncées, état de la copie hors du serveur, copie chiffrée proposée" ||
    fail "--supprimer-sauvegardes, avertissement : $OUT"

installer_faux_serveur
desinstaller "reservation.ville.fr" --supprimer-sauvegardes
[[ "$RC" -eq 0 && "$OUT" == *"Annulé : rien n'a été supprimé"* && -d "$S/opt/resco" &&
    -f "$S/var/backups/resco/resco-20261208T020000Z-quotidienne.dump" ]] &&
    ok "--supprimer-sauvegardes sans seconde réponse : rien n'est supprimé" || fail "--supprimer-sauvegardes sans réponse ($RC) : $OUT"

installer_faux_serveur
desinstaller "reservation.ville.fr"$'\n'"$CONFIRMATION_SAUVEGARDES" --supprimer-sauvegardes
[[ "$RC" -eq 0 && "$OUT" == *"Rendevo est désinstallé : plus aucune donnée de l'application sur ce serveur."* &&
    ! -e "$S/var/backups/resco" && ! -d "$S/opt/resco" ]] &&
    ok "--supprimer-sauvegardes, les deux confirmations tapées : sauvegardes supprimées avec le reste" ||
    fail "--supprimer-sauvegardes ($RC) : $OUT"

installer_faux_serveur
desinstaller "reservation.ville.fr" --garder-sauvegardes --supprimer-sauvegardes
[[ "$RC" -ne 0 && "$OUT" == *"ne vont pas ensemble"* && -d "$S/opt/resco" && -d "$S/var/backups/resco" ]] &&
    ok "--garder-sauvegardes et --supprimer-sauvegardes ensemble : refusées, rien supprimé" || fail "options contraires ($RC) : $OUT"

# Relancé après une désinstallation qui a gardé les sauvegardes : il les signale, puis les supprime sur demande.
installer_faux_serveur
desinstaller "reservation.ville.fr"
desinstaller "SUPPRIMER"
[[ "$RC" -eq 0 && "$OUT" == *"Rien à désinstaller"* && "$OUT" == *"Sauvegardes gardées : $S/var/backups/resco"* &&
    -d "$S/var/backups/resco" ]] &&
    ok "relancé sans option : rien à désinstaller, les sauvegardes gardées sont signalées" || fail "relance sans option ($RC) : $OUT"
desinstaller "SUPPRIMER"$'\n'"$CONFIRMATION_SAUVEGARDES" --supprimer-sauvegardes
[[ "$OUT" == *"copier les fichiers resco-*.dump"*"n'est plus installé"* && "$OUT" != *"resco-copie-hors-serveur --pour root"* ]] &&
    ok "relancé : la copie conseillée ne passe plus par l'outil retiré" || fail "relance, conseil de copie : $OUT"
[[ "$RC" -eq 0 && ! -e "$S/var/backups/resco" && "$OUT" == *"plus aucune donnée de l'application sur ce serveur."* ]] &&
    ok "relancé avec --supprimer-sauvegardes : les sauvegardes restées sont supprimées" || fail "relance --supprimer-sauvegardes ($RC) : $OUT"

installer_faux_serveur letsencrypt
desinstaller "reservation.ville.fr" --supprimer-certificat
[[ "$RC" -eq 0 && ! -e "$S/tls" ]] && grep -q "certbot delete --cert-name reservation.ville.fr" "$NOTES/commandes" &&
    ok "--supprimer-certificat : certificat local et certificat Let's Encrypt supprimés" || fail "--supprimer-certificat ($RC) : $OUT"
[[ "$(valeur CERTIFICAT)|$(valeur LETSENCRYPT_EMAIL)" == "letsencrypt|dsi@ville.fr" ]] &&
    ok "Let's Encrypt et son adresse d'avis sont gardés pour la réinstallation" || fail "Let's Encrypt : $(grep -E 'CERTIFICAT|LETSENCRYPT' "$GARDES")"

installer_faux_serveur
echo "ancien" >"$GARDES"
desinstaller "reservation.ville.fr" --ne-rien-garder
[[ "$RC" -eq 0 && ! -e "$GARDES" && ! -e "$S/root/rendevo-annuaire-ca.pem" && ! -e "$S/etc/resco" ]] &&
    ok "--ne-rien-garder : aucun réglage gardé, clé de confiance supprimée" || fail "--ne-rien-garder ($RC) : $OUT"
[[ "$OUT" != *"Pour réinstaller (les réglages gardés"* ]] && ok "--ne-rien-garder : pas de réglages annoncés" || fail "réglages annoncés"

installer_faux_serveur distante
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$OUT" == *"base.ville.local"*"PAS supprimée"* ]] && ! grep -q DROP "$NOTES/sql" 2>/dev/null &&
    ok "base sur un autre serveur : jamais supprimée, la DSI est prévenue" || fail "base distante ($RC) : $OUT"
! grep -q '^ADMIN_EMAIL' "$GARDES" && ok "base distante : pas de premier administrateur lu" || fail "administrateur lu sur la base distante"

installer_faux_serveur frontal
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$(valeur FRONTAL)" == "10.0.0.2" ]] && ! grep -q '^CERTIFICAT' "$GARDES" &&
    ok "frontal : son adresse gardée, pas de question de certificat" || fail "frontal ($RC) : $(valeur FRONTAL)"

installer_faux_serveur standard temporaire
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$(valeur CERTIFICAT)" == "temporaire" && ! -e "$S/tls" ]] &&
    ok "certificat temporaire : supprimé (la réinstallation en crée un neuf), « temporaire » proposé" ||
    fail "certificat temporaire ($RC) : $(valeur CERTIFICAT)"

installer_faux_serveur letsencrypt temporaire
desinstaller "reservation.ville.fr"
[[ "$RC" -eq 0 && "$(valeur CERTIFICAT)" == "letsencrypt" && ! -e "$S/tls" ]] && ! grep -q certbot "$NOTES/commandes" &&
    ok "Let's Encrypt sans option : l'ancien certificat temporaire part, celui de Let's Encrypt reste" ||
    fail "Let's Encrypt sans option ($RC) : $(grep certbot "$NOTES/commandes")"

installer_faux_serveur
desinstaller "reservation.ville.fr" --option-inconnue
[[ "$RC" -ne 0 && "$OUT" == *"Option inconnue"* && -d "$S/opt/resco" ]] && ok "option inconnue : arrêt, rien supprimé" ||
    fail "option inconnue ($RC) : $OUT"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "Désinstallation : tous les contrôles sont passés."
else
    echo "Désinstallation : $FAILURES contrôle(s) en échec."
    exit 1
fi
