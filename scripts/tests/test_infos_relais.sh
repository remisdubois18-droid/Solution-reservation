#!/usr/bin/env bash
# =============================================================================
# Test des informations à donner à la personne qui gère le relais placé devant le serveur (Nginx Proxy Manager) :
# fonction commune afficher_infos_relais (scripts/lib/frontal.sh), affichée à la fin de deploy/install.sh et par la
# commande resco-infos-relais (scripts/infos_relais.sh). Rien n'est installé : fichiers écrits dans un dossier de test,
# commandes ip et ss remplacées par des fausses.
#
# Garanties vérifiées :
#   1. derrière le relais (--frontal) : nom du site, TOUTES les adresses IPv4 du serveur sans 127.0.0.1 ni celles de
#      Docker, http et 80, réglages de NPM (Block Common Exploits, Force SSL, pas de HSTS), adresse du relais attendue ;
#   2. mode standard : https et 443, et la ligne qui conseille de réinstaller avec --frontal ;
#   3. le port est celui du site nginx en place, comparé au port sur lequel nginx écoute vraiment ;
#   4. sans site nginx (--sans-nginx) : protocole et port déduits du mode d'installation ;
#   5. site nginx conservé dans l'autre mode (install.sh relancé avec --frontal) : signalé ;
#   6. la commande resco-infos-relais (appelée par son lien) affiche la même chose et NE MODIFIE RIEN ;
#   7. install.sh affiche le bloc à la fin, et le raccourci resco-infos-relais est posé comme les autres.
#
# Prérequis : bash, coreutils. Usage :  scripts/tests/test_infos_relais.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

# Fausses commandes : « ip » rend les adresses de $WORK/ip.txt (forme de « ip -4 -o addr show scope global »), « ss »
# les ports de $WORK/ss.txt (forme de « ss -H -ltnp »).
mkdir -p "$WORK/bin"
printf '#!/bin/sh\n[ "$1" = "-4" ] || exit 1\ncat "%s/ip.txt" 2>/dev/null\n' "$WORK" >"$WORK/bin/ip"
printf '#!/bin/sh\ncat "%s/ss.txt" 2>/dev/null\n' "$WORK" >"$WORK/bin/ss"
chmod 755 "$WORK/bin/"*

# Adresses d'un serveur ordinaire avec Docker installé : deux cartes réseau (dont une adresse secondaire), le pont de
# Docker, un réseau Docker créé par un « docker compose », une interface de conteneur, et la boucle locale.
cat >"$WORK/ip.txt" <<'EOF'
1: lo    inet 127.0.0.1/8 scope host lo\       valid_lft forever preferred_lft forever
2: eth0    inet 10.1.2.3/24 brd 10.1.2.255 scope global eth0\       valid_lft forever preferred_lft forever
2: eth0    inet 10.1.2.4/24 brd 10.1.2.255 scope global secondary eth0\       valid_lft forever preferred_lft forever
3: ens19    inet 192.168.5.7/24 brd 192.168.5.255 scope global ens19\       valid_lft forever preferred_lft forever
4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\       valid_lft forever preferred_lft forever
5: br-3f2a1b4c5d6e    inet 172.18.0.1/16 brd 172.18.255.255 scope global br-3f2a1b4c5d6e\       valid_lft forever preferred_lft forever
6: veth1a2b3c4@if5    inet 169.254.10.1/16 scope global veth1a2b3c4\       valid_lft forever preferred_lft forever
EOF

# nginx écoute sur les ports PORT… (IPv4 et IPv6), plus des ports d'autres programmes et un port nginx local.
ss_nginx() {
    local p
    {
        for p in "$@"; do
            printf 'LISTEN 0      511          0.0.0.0:%s        0.0.0.0:*    users:(("nginx",pid=812,fd=6),("nginx",pid=811,fd=6))\n' "$p"
            printf 'LISTEN 0      511             [::]:%s           [::]:*    users:(("nginx",pid=812,fd=7),("nginx",pid=811,fd=7))\n' "$p"
        done
        printf 'LISTEN 0      511        127.0.0.1:8080      0.0.0.0:*    users:(("nginx",pid=812,fd=9))\n'
        printf 'LISTEN 0      2048       127.0.0.1:8000      0.0.0.0:*    users:(("gunicorn",pid=900,fd=5))\n'
        printf 'LISTEN 0      128          0.0.0.0:22        0.0.0.0:*    users:(("sshd",pid=500,fd=3))\n'
    } >"$WORK/ss.txt"
}

N="$WORK/nginx"
SITE="$N/sites-available/resco"
# site MODE [ADRESSES_DU_RELAIS] : site nginx écrit comme le fait install.sh (modèle livré, nom du site, adresses).
site() {
    local modele=resco.conf lignes="" ip
    rm -rf "$N"
    mkdir -p "$N/sites-available" "$N/sites-enabled"
    if [[ "$1" == "frontal" ]]; then
        modele=resco-frontal.conf
        IFS=',' read -r -a ips <<<"${2:-}"
        for ip in "${ips[@]}"; do lignes+="    set_real_ip_from $ip;"$'\n'; done
    fi
    NAME=reservation.ville.fr LINES="$lignes" awk '
        /# @FRONTAUX@/ { printf "%s", ENVIRON["LINES"]; next }
        { gsub(/reservation\.exemple\.fr/, ENVIRON["NAME"]); print }' "$REPO/deploy/nginx/$modele" >"$SITE"
    ln -s "$SITE" "$N/sites-enabled/resco"
}
printf 'RESCO_ENV=production\nRESCO_SITE_URL=https://reservation.ville.fr\nRESCO_SECRET_KEY=secret-a-ne-pas-afficher\n' >"$WORK/resco.env"

# infos [NOM] [MODE] : lance la fonction commune ; OUT, RC.
infos() {
    OUT="$(PATH="$WORK/bin:$PATH" RESCO_NGINX_DIR="$N" RESCO_ENV_FILE="$WORK/resco.env" \
        bash -c 'set -Eeuo pipefail; . "$1/scripts/lib/common.sh"; . "$1/scripts/lib/frontal.sh"; afficher_infos_relais "$2" "$3"' \
        _ "$REPO" "${1:-}" "${2:-}" 2>&1)"
    RC=$?
}
ligne() { grep -F -- "$1" <<<"$OUT" | head -n 1; }  # ligne TEXTE : première ligne de OUT qui contient TEXTE

echo "== 1. Derrière le relais (install.sh --frontal)"
site frontal 192.0.2.10
ss_nginx 80
infos reservation.ville.fr frontal
[[ "$RC" -eq 0 && "$OUT" == *"Informations à donner à la personne qui gère le relais (Nginx Proxy Manager)"* ]] &&
    ok "bloc affiché sous son titre" || fail "bloc : $RC $OUT"
[[ "$(ligne 'Domain Names')" == *": reservation.ville.fr" ]] && ok "nom du site" || fail "nom : $(ligne 'Domain Names')"
L="$(ligne 'Forward Hostname/IP')"
[[ "$L" == *"10.1.2.3 ou 10.1.2.4 ou 192.168.5.7" ]] && ok "toutes les adresses IPv4 du serveur, adresse secondaire comprise" || fail "adresses : $L"
[[ "$OUT" != *"127.0.0.1"* && "$OUT" != *"172.17."* && "$OUT" != *"172.18."* && "$OUT" != *"169.254."* ]] &&
    ok "ni 127.0.0.1, ni les adresses de Docker (docker0, br-…, veth…)" || fail "adresses en trop : $OUT"
[[ "$OUT" == *"celle du réseau d'où vient le relais"* ]] && ok "plusieurs adresses : laquelle choisir est expliqué" || fail "explication absente"
[[ "$(ligne '(Scheme)')" == *": http" && "$(ligne '(Forward Port)')" == *": 80 (nginx écoute bien sur ce port)" ]] &&
    ok "http et 80, port vérifié auprès de nginx" || fail "protocole et port : $(ligne '(Scheme)') / $(ligne '(Forward Port)')"
[[ "$OUT" == *"Block Common Exploits"* && "$OUT" == *"Force SSL"* && "$OUT" == *"PAS"*"HSTS Enabled"* ]] &&
    ok "réglages de NPM : Block Common Exploits, Force SSL, pas de HSTS" || fail "réglages NPM : $OUT"
[[ "$OUT" == *"Adresse du relais attendue par ce serveur (--frontal) : 192.0.2.10."*"ne doit être joignable"*"que depuis le relais"* ]] &&
    ok "adresse du relais attendue et rappel du pare-feu" || fail "adresse du relais : $OUT"
[[ "$OUT" != *"réinstallez"* && "$OUT" != *"ATTENTION"* && "$OUT" != *"secret-a-ne-pas-afficher"* ]] &&
    ok "pas de conseil de réinstallation, pas d'alerte, aucune clé de resco.env affichée" || fail "lignes en trop : $OUT"
site frontal 192.0.2.10,192.0.2.11
infos
[[ "$OUT" == *"(--frontal) : 192.0.2.10, 192.0.2.11."* && "$(ligne 'Domain Names')" == *": reservation.ville.fr" ]] &&
    ok "plusieurs adresses de relais ; nom lu dans resco.env" || fail "relais multiples : $OUT"

echo "== 2. Mode standard (nginx gère HTTPS)"
site standard
ss_nginx 80 443
infos reservation.ville.fr standard
[[ "$(ligne '(Scheme)')" == *": https" && "$(ligne '(Forward Port)')" == *": 443 (nginx écoute bien sur ce port)" ]] &&
    ok "https et 443, port vérifié auprès de nginx" || fail "protocole et port : $OUT"
[[ "$(ligne 'réinstallez')" == *"Si un relais est placé devant ce serveur : réinstallez avec --frontal <adresse du relais>"* ]] &&
    ok "une ligne conseille de réinstaller avec --frontal <adresse du relais>" || fail "conseil absent : $OUT"
[[ "$OUT" != *"Block Common Exploits"* && "$OUT" != *"ATTENTION"* ]] && ok "rien d'autre (pas d'alerte)" || fail "lignes en trop : $OUT"

echo "== 3. Port réellement écouté par nginx"
site frontal 192.0.2.10
sed -i -e 's/^    listen 80;/    listen 8081;/' -e 's/^    listen \[::\]:80;/    listen [::]:8081;/' "$SITE"
ss_nginx 8081
infos
[[ "$(ligne '(Forward Port)')" == *": 8081 (nginx écoute bien sur ce port)" && "$OUT" == *"Le port 8081 de ce serveur"* ]] &&
    ok "port adapté à la main dans le site (8081) : c'est lui qui est donné" || fail "port adapté : $OUT"
ss_nginx 80
infos
[[ "$(ligne '(Forward Port)')" == *": 8081 (lu dans la configuration nginx)" &&
    "$(ligne ATTENTION)" == *"nginx n'écoute pas sur le port 8081 pour le moment (ports ouverts par nginx : 80)"* ]] &&
    ok "nginx n'écoute pas sur ce port : signalé, avec les ports qu'il ouvre (sans ses ports locaux)" || fail "écart : $OUT"
site frontal 192.0.2.10
ss_nginx 8080 180
infos
[[ "$(ligne ATTENTION)" == *"nginx n'écoute pas sur le port 80 pour le moment (ports ouverts par nginx : 180 8080)"* ]] &&
    ok "port comparé en entier (80 n'est ni 8080 ni 180)" || fail "comparaison du port : $OUT"
rm -f "$WORK/ss.txt"
infos
if [[ "$(id -u)" -eq 0 ]]; then
    [[ "$(ligne ATTENTION)" == *"(ports ouverts par nginx : aucun)"* ]] && ok "nginx arrêté : signalé" || fail "nginx arrêté : $OUT"
else
    [[ "$(ligne '(Forward Port)')" == *"(lu dans la configuration nginx)" && "$OUT" != *"ATTENTION"* ]] &&
        ok "sans droits d'administrateur : port lu dans la configuration, sans fausse alerte" || fail "sans root : $OUT"
fi

echo "== 4. Sans site nginx de Rendevo (install.sh --sans-nginx)"
rm -rf "$N"
ss_nginx 80
infos reservation.ville.fr frontal
[[ "$(ligne '(Scheme)')" == *": http" && "$(ligne '(Forward Port)')" == *": 80 (déduit du mode d'installation"* && "$OUT" != *"ATTENTION"* ]] &&
    ok "mode --frontal : http et 80, déduits du mode" || fail "sans nginx, frontal : $OUT"
infos reservation.ville.fr standard
[[ "$(ligne '(Scheme)')" == *": https" && "$(ligne '(Forward Port)')" == *": 443 (déduit du mode d'installation"* && "$OUT" == *"réinstallez avec --frontal"* ]] &&
    ok "mode standard : https et 443, déduits du mode" || fail "sans nginx, standard : $OUT"
infos
[[ "$RC" -eq 0 && "$OUT" == *"Protocole et port"*"inconnus"* && "$(ligne 'Domain Names')" == *": reservation.ville.fr" ]] &&
    ok "mode inconnu : dit clairement, sans erreur" || fail "mode inconnu : $OUT"

echo "== 5. Site nginx conservé dans l'autre mode"
site standard
ss_nginx 80 443
infos reservation.ville.fr frontal
[[ "$(ligne '(Forward Port)')" == *": 443"* && "$(ligne ATTENTION)" == *"est celui du mode standard (HTTPS) : install.sh l'a conservé tel quel"*"installation.md, §7"* ]] &&
    ok "--frontal demandé, site standard conservé : informations du site réel, et alerte" || fail "standard conservé : $OUT"
site frontal 192.0.2.10
ss_nginx 80
infos reservation.ville.fr standard
[[ "$(ligne '(Forward Port)')" == *": 80"* && "$(ligne ATTENTION)" == *"mode « derrière le frontal » (HTTP)"* ]] &&
    ok "mode standard demandé, site « derrière le frontal » conservé : signalé" || fail "frontal conservé : $OUT"

echo "== 6. Commande resco-infos-relais"
site frontal 192.0.2.10
ss_nginx 80
mkdir -p "$WORK/sbin"
ln -s "$REPO/scripts/infos_relais.sh" "$WORK/sbin/resco-infos-relais"
etat() { (cd "$WORK" && find . -print0 | sort -z | xargs -0 stat -c '%n %s %Y %a'; cat resco.env "$SITE") | sha256sum; }
AVANT="$(etat)"
CMD="$(PATH="$WORK/bin:$PATH" RESCO_NGINX_DIR="$N" RESCO_ENV_FILE="$WORK/resco.env" "$WORK/sbin/resco-infos-relais" 2>&1)"
RC=$?
infos reservation.ville.fr frontal
[[ "$RC" -eq 0 && "$CMD" == *"$OUT"* ]] && ok "appelée par son lien : mêmes informations qu'à la fin de l'installation" || fail "commande : $RC $CMD"
[[ "$(etat)" == "$AVANT" ]] && ok "rien n'est modifié (dossiers et fichiers identiques)" || fail "la commande a modifié des fichiers"
AIDE="$("$WORK/sbin/resco-infos-relais" --aide 2>&1)"
[[ "$AIDE" == *"NE MODIFIE RIEN"* && "$AIDE" == *"--aide"* && "$AIDE" != *"set -E"* ]] && ok "--aide" || fail "aide : $AIDE"
"$WORK/sbin/resco-infos-relais" --inconnue >/dev/null 2>&1
[[ $? -eq 1 ]] && ok "option inconnue refusée" || fail "option inconnue acceptée"

echo "== 7. install.sh et raccourci"
# install.sh entier ne se lance pas ici (root, paquets Debian, PostgreSQL) : on vérifie qu'il charge la fonction et
# l'appelle à la fin, avec le nom du site et le mode, après le message « Installation terminée ».
I="$REPO/deploy/install.sh"
grep -qF '. "$DEPLOY_DIR/../scripts/lib/frontal.sh"' "$I" &&
    [[ "$(grep -n '^afficher_infos_relais "$SERVER_NAME" "$MODE_RELAIS"' "$I" | cut -d: -f1)" -gt "$(grep -n '^Installation terminée' "$I" | cut -d: -f1)" ]] &&
    grep -qE '^if \[\[ -n "\$FRONTAL" \]\]; then MODE_RELAIS=frontal; else MODE_RELAIS=standard; fi$' "$I" &&
    ok "install.sh affiche le bloc à la fin (mode frontal ou standard)" || fail "appel absent de install.sh"
OUT="$(RESCO_BIN_DIR="$WORK/sbin-raccourcis" RESCO_PREFIX="$WORK/opt" \
    bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/release.sh"; install_shortcuts "$1"' _ "$REPO" 2>&1)"
[[ "$(readlink "$WORK/sbin-raccourcis/resco-infos-relais")" == "$WORK/opt/current/scripts/infos_relais.sh" ]] &&
    ok "raccourci resco-infos-relais posé vers la version en service (install.sh, upgrade.sh, rollback.sh)" || fail "raccourci : $OUT $(ls -l "$WORK/sbin-raccourcis" 2>&1)"
[[ -x "$REPO/scripts/infos_relais.sh" ]] && ok "script exécutable" || fail "scripts/infos_relais.sh n'est pas exécutable"

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
