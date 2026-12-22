#!/usr/bin/env bash
# =============================================================================
# Test de « scripts/check_deploy.sh --relais » (constat d'audit AUT-03) : l'adresse du relais déclarée à l'installation
# (lignes set_real_ip_from du site nginx) correspond-elle à celle qui se connecte vraiment ? Rien n'est installé : site
# nginx écrit dans un dossier de test (RESCO_NGINX_DIR), commande ss remplacée par une fausse, aucune connexion réseau.
#
# Garanties vérifiées :
#   1. toutes les connexions viennent du relais déclaré (adresse seule ou plage CIDR) : code 0 ;
#   2. une connexion d'une autre adresse (relais mal déclaré) : code 1 et l'adresse est citée ;
#   3. la boucle locale et les connexions vers d'autres ports que ceux de nginx sont ignorées ;
#   4. sans relais déclaré, ou sans connexion observée : code 0 et message explicite.
#
# Prérequis : bash, coreutils, python3. Usage :  scripts/tests/test_controle_relais.sh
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

# Fausse commande ss : « -ltnp » (ports d'écoute) rend nginx sur le port 80 ; « state established » rend
# $WORK/etablies.txt (forme de « ss -H -tn state established » : Recv-Q Send-Q Local:Port Peer:Port).
mkdir -p "$WORK/bin" "$WORK/nginx/sites-enabled"
cat >"$WORK/bin/ss" <<EOF
#!/bin/sh
case "\$*" in
    *-ltnp*) printf 'LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("nginx",pid=812,fd=6))\n' ;;
    *established*) cat "$WORK/etablies.txt" 2>/dev/null ;;
esac
EOF
printf '#!/bin/sh\nexit 0\n' >"$WORK/bin/sleep"
chmod 755 "$WORK/bin/"*

site() {
    {
        echo "server {"
        echo "    listen 80;"
        for ip in "$@"; do echo "    set_real_ip_from $ip;"; done
        echo "}"
    } >"$WORK/nginx/sites-enabled/resco"
}
run() {
    PATH="$WORK/bin:$PATH" RESCO_NGINX_DIR="$WORK/nginx" "$REPO/scripts/check_deploy.sh" --relais 2 >"$WORK/out" 2>&1
}

echo "1. Connexions venant du relais déclaré"
site 10.1.2.50
cat >"$WORK/etablies.txt" <<'EOF'
0 0 10.1.2.3:80 10.1.2.50:51234
0 0 [::ffff:10.1.2.3]:80 [::ffff:10.1.2.50]:51240
0 0 127.0.0.1:8000 127.0.0.1:40000
0 0 10.1.2.3:22 192.168.9.9:52000
EOF
run && ok "code 0" || fail "code 0 attendu : $(cat "$WORK/out")"
grep -q "viennent du relais déclaré" "$WORK/out" && ok "message de réussite" || fail "message : $(cat "$WORK/out")"

echo "2. Relais déclaré sous forme de plage"
site 10.1.2.0/24
run && ok "plage CIDR reconnue" || fail "plage : $(cat "$WORK/out")"

echo "3. Relais mal déclaré : connexions d'une autre adresse"
site 10.1.2.99
run
code=$?
[[ $code -eq 1 ]] && ok "code 1" || fail "code 1 attendu, obtenu $code"
grep -q "10.1.2.50" "$WORK/out" && ok "adresse réelle citée" || fail "adresse absente : $(cat "$WORK/out")"
grep -q "192.168.9.9" "$WORK/out" && fail "connexion SSH (port 22) comptée à tort" || ok "autres ports ignorés"
grep -q "127.0.0.1" "$WORK/out" && fail "boucle locale comptée à tort" || ok "boucle locale ignorée"

echo "4. Sans relais déclaré, ou sans connexion"
site
run && grep -q "Aucun relais déclaré" "$WORK/out" && ok "pas de relais : rien à comparer" || fail "sans relais : $(cat "$WORK/out")"
site 10.1.2.50
: >"$WORK/etablies.txt"
run && grep -q "Aucune connexion observée" "$WORK/out" && ok "aucune connexion : message" || fail "vide : $(cat "$WORK/out")"

if [[ $FAILURES -gt 0 ]]; then
    echo "ÉCHEC : $FAILURES vérification(s)."
    exit 1
fi
echo "Tous les tests du contrôle du relais sont passés."
