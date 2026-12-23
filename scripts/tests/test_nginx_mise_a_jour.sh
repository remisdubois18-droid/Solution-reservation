#!/usr/bin/env bash
# =============================================================================
# Test de la mise en place des fichiers nginx livrés (scripts/lib/nginx.sh, nginx_update_files), utilisée par
# deploy/install.sh et deploy/upgrade.sh. Rien n'est installé : fichiers écrits dans un dossier de test, nginx et
# systemctl remplacés par des faux (puis, si nginx est installé, la configuration obtenue est validée par lui).
#
# Garanties vérifiées :
#   1. un serveur resté aux fichiers d'une version précédente reçoit ceux de la nouvelle (avant : un simple
#      avertissement, et le journal d'erreurs gardait les jetons des familles) ; l'ancien fichier est gardé à côté ;
#   2. les réseaux de supervision ajoutés au bloc /sante (par l'assistant ou à la main), ou mis en décommentant la
#      ligne d'exemple du modèle (« #allow 192.0.2.0/24; », « À ADAPTER »), passent dans resco-supervision.inc, jamais
#      remplacé ; une ligne restée commentée n'est pas reprise ;
#   3. un fichier adapté autrement est conservé, le nouveau modèle déposé à côté (.nouveau) ;
#   4. si nginx refuse la nouvelle configuration, les anciens fichiers sont remis : le site continue comme avant ;
#   5. le fichier du site (sites-available/resco, écrit d'après resco.conf ou resco-frontal.conf) suit les mêmes règles
#      (SRV-13) : réécrit d'après le nouveau modèle avec le même nom, le même certificat et les mêmes adresses du relais
#      s'il n'a pas été adapté à la main ; sinon conservé, nouveau modèle rempli à côté (.nouveau).
#
# Prérequis : bash, coreutils, git (versions précédentes des fichiers). Usage :  scripts/tests/test_nginx_mise_a_jour.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()      { echo "  ✓ $*"; }
fail()    { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }
ignore()  { echo "  - ignoré : $*"; }

# Version livrée le 21/10/2026 (0.3.x) des trois fichiers remplacés.
ANCIENNE=5c5e40a
git -C "$REPO" cat-file -e "$ANCIENNE:deploy/nginx/resco-locations.inc" 2>/dev/null || { echo "Historique git indisponible : test ignoré."; exit 0; }
mkdir -p "$WORK/bin"
printf '#!/bin/sh\n[ -f "%s/refus" ] && [ "$1" = "-t" ] && { echo "nginx: [emerg] refus simulé" >&2; exit 1; }\nexit 0\n' "$WORK" >"$WORK/bin/nginx"
printf '#!/bin/sh\necho "systemctl $*" >>"%s/appels"\nexit 0\n' "$WORK" >"$WORK/bin/systemctl"
chmod 755 "$WORK/bin/"*

serveur_ancien() {  # dossiers nginx d'un serveur installé avec l'ancienne version, réseaux ajoutés par l'assistant
    rm -rf "$WORK/nginx" "$WORK/pages"
    mkdir -p "$WORK/nginx/snippets" "$WORK/pages"
    git -C "$REPO" show "$ANCIENNE:deploy/nginx/resco-http.inc" >"$WORK/nginx/snippets/resco-http.inc"
    git -C "$REPO" show "$ANCIENNE:deploy/nginx/resco-locations.inc" |
        awk '/^ *deny all;/ && !fait { print "    allow 192.0.2.0/24;    # supervision (deploy/assistant.sh)"; print "    allow 2001:db8::/32;    # supervision (deploy/assistant.sh)"; fait = 1 } { print }' \
            >"$WORK/nginx/snippets/resco-locations.inc"
    git -C "$REPO" show "23920ec:deploy/nginx/maintenance.html" >"$WORK/pages/maintenance.html"
}
mise_a_jour() {  # mise_a_jour [MODE]
    : >"$WORK/appels"
    OUT="$(PATH="$WORK/bin:$PATH" RESCO_NGINX_DIR="$WORK/nginx" RESCO_NGINX_PAGES="$WORK/pages" \
        bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/nginx.sh"; nginx_update_files "$1" "$2"' _ "$REPO" "${1:-mise-a-jour}" 2>&1)"
    RC=$?
}
VERSION="$(tr -d '[:space:]' <"$REPO/VERSION")"
S="$WORK/nginx/snippets"

echo "== 1. Serveur resté aux fichiers d'une version précédente"
serveur_ancien
cp "$S/resco-locations.inc" "$WORK/locations-avant"
mise_a_jour
[[ "$RC" -eq 0 ]] && ok "mise à jour sans erreur" || fail "code $RC : $OUT"
cmp -s "$S/resco-http.inc" "$REPO/deploy/nginx/resco-http.inc" && cmp -s "$S/resco-locations.inc" "$REPO/deploy/nginx/resco-locations.inc" &&
    cmp -s "$WORK/pages/maintenance.html" "$REPO/deploy/nginx/maintenance.html" && ok "les trois fichiers sont ceux de la nouvelle version" || fail "fichiers non remplacés : $OUT"
cmp -s "$S/resco-locations.inc.avant-$VERSION" "$WORK/locations-avant" && ok "ancien fichier gardé à côté (.avant-$VERSION)" || fail "ancien fichier non gardé"
grep -qx 'allow 192.0.2.0/24;' "$S/resco-supervision.inc" && grep -qx 'allow 2001:db8::/32;' "$S/resco-supervision.inc" &&
    ok "réseaux de supervision repris dans resco-supervision.inc" || fail "supervision : $(cat "$S/resco-supervision.inc" 2>/dev/null) $OUT"
grep -q 'reload nginx' "$WORK/appels" && ok "nginx contrôlé puis rechargé" || fail "nginx non rechargé"
mise_a_jour
[[ "$(grep -c '^allow' "$S/resco-supervision.inc")" -eq 2 && ! -s "$WORK/appels" ]] && ok "relance : rien ne change, pas de doublon" || fail "relance : $OUT"

echo "== 1 bis. Ligne d'exemple de supervision décommentée et adaptée (versions 0.3.0 et 0.3.x)"
for version in ffab4c7 "$ANCIENNE"; do
    serveur_ancien
    git -C "$REPO" show "$version:deploy/nginx/resco-locations.inc" >"$S/resco-locations.inc"
    sed -i 's|^    #allow 192.0.2.0/24;      # réseau de supervision de la DSI (exemple)$|    allow 10.20.0.0/16;      # réseau de supervision de la DSI (exemple)|' "$S/resco-locations.inc"
    if [[ "$version" == "$ANCIENNE" ]]; then  # en plus : une ligne ajoutée à la main, une autre laissée en commentaire
        sed -i 's|^    deny all;$|    allow 172.16.5.10;   # sonde de la DSI\n    #allow 10.99.0.0/16;\n    deny all;|' "$S/resco-locations.inc"
    fi
    grep -q '^    allow 10.20.0.0/16;' "$S/resco-locations.inc" || fail "préparation du cas $version"
    mise_a_jour
    if cmp -s "$S/resco-locations.inc" "$REPO/deploy/nginx/resco-locations.inc" && [[ ! -e "$S/resco-locations.inc.nouveau" ]] &&
        grep -qx 'allow 10.20.0.0/16;' "$S/resco-supervision.inc" && ! grep -Eq '^allow (192\.0\.2\.0|10\.99)' "$S/resco-supervision.inc" &&
        [[ "$OUT" != *"adapté à la main"* ]]; then
        ok "$version : modèle remplacé, réseau de la ligne décommentée repris, ligne commentée ignorée"
    else
        fail "$version : $(cat "$S/resco-supervision.inc") $OUT"
    fi
done
[[ "$(grep -c '^allow' "$S/resco-supervision.inc")" -eq 2 ]] && grep -qx 'allow 172.16.5.10;' "$S/resco-supervision.inc" &&
    ok "ligne ajoutée à la main reprise aussi" || fail "ligne ajoutée : $(cat "$S/resco-supervision.inc")"

echo "== 2. Fichier adapté à la main : conservé"
serveur_ancien
printf '# adaptation de la DSI\nclient_max_body_size 5m;\n' >>"$S/resco-http.inc"
cp "$S/resco-http.inc" "$WORK/http-dsi"
mise_a_jour
cmp -s "$S/resco-http.inc" "$WORK/http-dsi" && cmp -s "$S/resco-http.inc.nouveau" "$REPO/deploy/nginx/resco-http.inc" &&
    [[ "$OUT" == *"adapté à la main"*"diff"* ]] && ok "fichier adapté gardé, nouveau modèle à côté, marche à suivre affichée" || fail "fichier adapté : $OUT"
cmp -s "$S/resco-locations.inc" "$REPO/deploy/nginx/resco-locations.inc" && ok "les autres fichiers sont tout de même mis à jour" || fail "autres fichiers"

echo "== 3. nginx refuse la nouvelle configuration : tout est remis comme avant"
serveur_ancien
cp "$S/resco-locations.inc" "$WORK/locations-avant"
touch "$WORK/refus"
mise_a_jour
rm -f "$WORK/refus"
cmp -s "$S/resco-locations.inc" "$WORK/locations-avant" && [[ "$RC" -eq 0 && "$OUT" == *"anciens fichiers remis en place"* ]] &&
    ! grep -q 'reload nginx' "$WORK/appels" && ok "anciens fichiers remis, site inchangé, mise à jour non bloquée" || fail "refus de nginx : $RC $OUT"

echo "== 4. Installation neuve, et serveur sans configuration nginx de l'application"
rm -rf "$WORK/nginx" "$WORK/pages"
mise_a_jour installation
cmp -s "$S/resco-locations.inc" "$REPO/deploy/nginx/resco-locations.inc" && cmp -s "$S/resco-supervision.inc" "$REPO/deploy/nginx/resco-supervision.inc" &&
    [[ -f "$WORK/pages/maintenance.html" && ! -s "$WORK/appels" ]] && ok "installation : fichiers posés, sans rechargement (install.sh le fait)" || fail "installation : $OUT"
rm -rf "$WORK/nginx" "$WORK/pages"
mise_a_jour
[[ "$RC" -eq 0 && ! -e "$S" && "$OUT" == *"rien à mettre à jour"* ]] && ok "configuration nginx gérée par la DSI (--sans-nginx) : rien n'est touché" || fail "sans nginx : $OUT"

echo "== 6. Fichier du site (sites-available/resco) : remplacé s'il n'a pas été adapté à la main (SRV-13)"
SITE="$WORK/nginx/sites-available/resco"
# site_installe VERSION MODELE NOM [ADRESSES] : fichier du site écrit comme le fait deploy/install.sh avec ce modèle.
site_installe() {
    local lignes="" ip
    mkdir -p "$WORK/nginx/sites-available"
    local adresses="${4:-}"
    for ip in ${adresses//,/ }; do lignes+="    set_real_ip_from $ip;"$'\n'; done
    git -C "$REPO" show "$1:deploy/nginx/$2" | NAME="$3" LINES="$lignes" awk '
        /# @FRONTAUX@/ { printf "%s", ENVIRON["LINES"]; next }
        { gsub(/reservation\.exemple\.fr/, ENVIRON["NAME"]); print }' >"$SITE"
}
attendu() {  # attendu MODELE NOM [ADRESSES] : le modèle de cette version, rempli de la même façon
    site_installe HEAD "$@"
    cp "$SITE" "$WORK/site-attendu"
}
# Comme deploy/assistant.sh : site_vers_letsencrypt, remplacer_server_name.
letsencrypt() { sed -E -i -e "s#^([[:space:]]*ssl_certificate[[:space:]]+)[^;]+;#\\1/etc/letsencrypt/live/$2/fullchain.pem;#" \
    -e "s#^([[:space:]]*ssl_certificate_key[[:space:]]+)[^;]+;#\\1/etc/letsencrypt/live/$2/privkey.pem;#" "$1"; }
renommer() { sed -E -i "/^[[:space:]]*server_name[[:space:]]/ s/([[:space:]])${2//./\\.}([[:space:];])/\\1${3}\\2/Ig" "$1"; }

for ancienne in ffab4c7 "$ANCIENNE"; do
    serveur_ancien
    attendu resco.conf rdv.ville.example
    site_installe "$ancienne" resco.conf rdv.ville.example
    cp "$SITE" "$WORK/site-avant"
    mise_a_jour
    cmp -s "$SITE" "$WORK/site-attendu" && cmp -s "$SITE.avant-$VERSION" "$WORK/site-avant" && [[ ! -e "$SITE.nouveau" ]] &&
        grep -q 'reload nginx' "$WORK/appels" && [[ "$OUT" == *"$SITE mis à jour"* ]] &&
        ok "mode standard ($ancienne) : site réécrit d'après le nouveau modèle, même nom, ancien gardé, nginx rechargé" ||
        fail "mode standard ($ancienne) : $(diff "$SITE" "$WORK/site-attendu" | head -n 5) $OUT"
done

serveur_ancien
attendu resco.conf rdv.ville.example
letsencrypt "$WORK/site-attendu" rdv.ville.example
site_installe ffab4c7 resco.conf rdv.ville.example
letsencrypt "$SITE" rdv.ville.example
mise_a_jour
cmp -s "$SITE" "$WORK/site-attendu" && grep -q '^    ssl_certificate     /etc/letsencrypt/live/rdv.ville.example/fullchain.pem;$' "$SITE" &&
    ok "certificat Let's Encrypt posé par l'assistant : gardé" || fail "Let's Encrypt : $(diff "$SITE" "$WORK/site-attendu" | head -n 5) $OUT"

serveur_ancien
attendu resco.conf nouveau.ville.example
site_installe ffab4c7 resco.conf ancien.ville.example
renommer "$SITE" ancien.ville.example nouveau.ville.example
mise_a_jour
cmp -s "$SITE" "$WORK/site-attendu" && ! grep -q ancien.ville.example "$SITE" &&
    ok "site renommé par l'assistant (ancien nom resté dans les commentaires) : réécrit au nouveau nom" ||
    fail "site renommé : $(diff "$SITE" "$WORK/site-attendu" | head -n 5) $OUT"

serveur_ancien
attendu resco-frontal.conf rdv.ville.example 192.0.2.10,2001:db8::10
site_installe "$ANCIENNE" resco-frontal.conf rdv.ville.example 192.0.2.10,2001:db8::10
mise_a_jour
cmp -s "$SITE" "$WORK/site-attendu" && [[ "$(grep -c '^    set_real_ip_from ' "$SITE")" -eq 2 ]] &&
    ok "derrière le relais de la DSI : site réécrit, adresses du relais gardées" ||
    fail "relais : $(diff "$SITE" "$WORK/site-attendu" | head -n 5) $OUT"

serveur_ancien
mise_a_jour
attendu resco.conf rdv.ville.example
mise_a_jour
[[ ! -s "$WORK/appels" && ! -e "$SITE.avant-$VERSION" && ! -e "$SITE.nouveau" ]] && cmp -s "$SITE" "$WORK/site-attendu" &&
    ok "site déjà au modèle de cette version : rien ne change" || fail "site à jour : $(cat "$WORK/appels") $OUT"

for adaptation in directive noms; do
    serveur_ancien
    site_installe ffab4c7 resco.conf rdv.ville.example
    if [[ "$adaptation" == directive ]]; then
        sed -i 's|^    server_name rdv.ville.example;$|&\n    client_max_body_size 20m;   # adaptation de la DSI|' "$SITE"
    else
        sed -i '0,/^    server_name rdv.ville.example;$/s//    server_name rdv.ville.example www.rdv.ville.example;/' "$SITE"
    fi
    cp "$SITE" "$WORK/site-avant"
    attendu resco.conf rdv.ville.example
    site_installe ffab4c7 resco.conf rdv.ville.example
    cp "$WORK/site-avant" "$SITE"
    mise_a_jour
    cmp -s "$SITE" "$WORK/site-avant" && [[ -f "$SITE.nouveau" && "$OUT" == *"$SITE a été adapté à la main"* ]] &&
        grep -q '^    server_name rdv.ville.example;$' "$SITE.nouveau" &&
        ok "site adapté à la main ($adaptation) : conservé, nouveau modèle rempli à côté (.nouveau), marche à suivre affichée" ||
        fail "site adapté ($adaptation) : $(diff "$SITE" "$WORK/site-avant" | head -n 3) $OUT"
done

serveur_ancien
site_installe "$ANCIENNE" resco-frontal.conf rdv.ville.example 10.0.0.0/8
mise_a_jour
[[ "$OUT" == *"ce ne sont pas des adresses précises"*"regler-ouverture.sh"* ]] && grep -q '^    set_real_ip_from 10.0.0.0/8;$' "$SITE" &&
    ok "relais donné comme un réseau (accepté avant SRV-14) : repris tel quel, mais signalé" || fail "relais réseau : $OUT"

# Réinstallation (install.sh) : les fichiers remplacés sont donnés à install.sh, qui les remet si nginx refuse ensuite.
serveur_ancien
site_installe ffab4c7 resco.conf rdv.ville.example
OUT="$(PATH="$WORK/bin:$PATH" RESCO_NGINX_DIR="$WORK/nginx" RESCO_NGINX_PAGES="$WORK/pages" \
    bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/nginx.sh"; nginx_update_files "$1" installation >/dev/null 2>&1
        printf "%s\n" "${NGINX_SAUVEGARDES[@]}" "estampille=$NGINX_ESTAMPILLE"' _ "$REPO" 2>&1)"
grep -qx "$SITE" <<<"$OUT" && grep -qx "estampille=avant-$VERSION" <<<"$OUT" && [[ -f "$SITE.avant-$VERSION" ]] &&
    ok "réinstallation : fichiers remplacés (site compris) connus d'install.sh pour le retour arrière" || fail "réinstallation : $OUT"
grep -q 'for f in "${NGINX_SAUVEGARDES\[@\]}"; do' "$REPO/deploy/install.sh" &&
    ok "install.sh remet les anciens fichiers si nginx refuse la configuration" || fail "install.sh : pas de retour arrière"
# Le site déjà en service reste activé quand nginx refuse ; à la première installation, son lien est retiré.
BLOC="$(sed -n '/^    # Réinstallation d.un site déjà en service/,/^else$/p' "$REPO/deploy/install.sh" | sed '$d')"
activation() {  # activation : lance ce bloc d'install.sh avec nginx qui refuse toujours ; OUT, RC.
    touch "$WORK/refus"
    OUT="$(PATH="$WORK/bin:$PATH" bash -c '. "$1/scripts/lib/common.sh"; . "$1/scripts/lib/nginx.sh"
        NGINX_DIR="$2/activation" SITE_FILE="$2/activation/sites-available/resco" FRONTAL=10.0.0.2 SERVER_NAME=x RELEASE="$1"
        NGINX_SAUVEGARDES=() NGINX_ESTAMPILLE=x
        eval "$3"' _ "$REPO" "$WORK" "$BLOC" 2>&1)"
    RC=$?
    rm -f "$WORK/refus"
}
rm -rf "$WORK/activation"
mkdir -p "$WORK/activation/sites-available" "$WORK/activation/sites-enabled"
echo "server {}" >"$WORK/activation/sites-available/resco"
activation
[[ -n "$BLOC" && "$RC" -ne 0 && ! -L "$WORK/activation/sites-enabled/resco" ]] && ok "première installation refusée par nginx : site non activé" ||
    fail "première installation ($RC) : $OUT"
ln -s "$WORK/activation/sites-available/resco" "$WORK/activation/sites-enabled/resco"
activation
[[ "$RC" -ne 0 && -L "$WORK/activation/sites-enabled/resco" && "$OUT" == *"Le site reste activé"* ]] &&
    ok "réinstallation refusée par nginx : le site reste activé" || fail "réinstallation ($RC) : $OUT"

serveur_ancien
site_installe ffab4c7 resco.conf rdv.ville.example
cp "$SITE" "$WORK/site-avant"
touch "$WORK/refus"
mise_a_jour
rm -f "$WORK/refus"
cmp -s "$SITE" "$WORK/site-avant" && [[ "$OUT" == *"anciens fichiers remis en place"* ]] &&
    ok "nginx refuse : le fichier du site est remis lui aussi" || fail "refus (site) : $OUT"
rm -rf "$WORK/nginx/sites-available"

echo "== 5. La configuration obtenue est acceptée par un vrai nginx"
if command -v nginx >/dev/null && [[ -x "$(command -v nginx)" ]]; then
    serveur_ancien
    mise_a_jour
    V="$WORK/vrai"
    mkdir -p "$V/logs"
    for f in resco-http.inc resco-locations.inc resco-supervision.inc; do
        sed -e "s#/var/log/nginx/#$V/logs/#g" -e "s#/etc/nginx/snippets/#$V/#g" "$S/$f" >"$V/$f"
    done
    printf 'pid %s/nginx.pid;\nerror_log %s/logs/e.log;\nevents { worker_connections 16; }\nhttp {\n  include %s/resco-http.inc;\n  server {\n    listen 127.0.0.1:18091;\n    set $resco_proto https;\n    include %s/resco-locations.inc;\n  }\n}\n' \
        "$V" "$V" "$V" "$V" >"$V/nginx.conf"
    PATH="${PATH#"$WORK/bin:"}" nginx -t -p "$V" -c "$V/nginx.conf" >/dev/null 2>&1 && ok "nginx -t : configuration mise à jour valide (réseaux de supervision compris)" ||
        fail "nginx refuse : $(nginx -t -p "$V" -c "$V/nginx.conf" 2>&1 | tail -2)"
else
    ignore "nginx n'est pas installé"
fi

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
