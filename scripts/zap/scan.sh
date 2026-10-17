#!/usr/bin/env bash
# =============================================================================
# PRJ-RESCO — scan de sécurité automatique OWASP ZAP, mode « baseline » (passif : le robot parcourt les pages et
# analyse les réponses ; il n'envoie aucune attaque et n'envoie aucun formulaire en POST : spider.postform=false,
# donc ni réservation, ni demande de mot de passe oublié, ni tentative de connexion).
#
# Pages scannées : le site public (accueil, disponibilités, réservation, pages d'information, d'où le robot suit
# les liens), la version intégrable (/integre/) et la page de connexion des agents (/gestion/connexion).
# Règles : scripts/zap/regles.conf, versionné. Toute alerte d'une règle non acceptée (IGNORE, avec sa
# justification) fait ÉCHOUER le scan (code de retour 1). Rapports HTML et JSON dans var/zap/rapports/.
#
# Usage :
#     scripts/zap/scan.sh [ADRESSE]      # par défaut http://127.0.0.1:8080 (cible de scripts/zap/demarrer_cible.sh)
# Contre la recette de la DSI : scripts/zap/scan.sh https://recette-reservation.exemple.fr
# (voir docs/exploitation/scan-securite.md ; jamais contre la production sans l'accord du RSSI).
# Prérequis : Docker (image officielle de ZAP, épinglée ci-dessous par son empreinte).
# =============================================================================
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET="${1:-http://127.0.0.1:8080}"
TARGET="${TARGET%/}"
# Image officielle de ZAP 2.17.0, épinglée par empreinte : une image remplacée sur le registre n'est pas utilisée.
# Mise à jour : « docker pull ghcr.io/zaproxy/zaproxy:stable », puis recopier ici la nouvelle empreinte
# (docker image inspect --format '{{index .RepoDigests 0}}' ghcr.io/zaproxy/zaproxy:stable).
IMAGE="${ZAP_IMAGE:-ghcr.io/zaproxy/zaproxy@sha256:5ccfff9a411743ab2615136a2edd7416bec9ce41572fa94e935df38c14adb2b6}"
OUT="$REPO/var/zap/rapports"

mkdir -p "$OUT"
cp "$REPO/scripts/zap/regles.conf" "$OUT/regles.conf"
chmod 777 "$OUT"  # l'image travaille sous un utilisateur non privilégié (« zap »)

# Un seul fil pour le robot. Il reste plus rapide que la limitation de débit de nginx (20 requêtes par seconde et par
# adresse) : contre la recette, une partie des pages reçoit des refus 429 et n'est pas analysée (à vérifier dans le
# rapport). La cible de l'intégration continue (demarrer_cible.sh) relève cette limite pour l'adresse du robot.
# « jeton » : jeton signé du formulaire de réservation de la version intégrable, qui y remplace le jeton CSRF de Django
# (impossible dans un cadre d'un autre site : public/protection.py) ; déclaré à ZAP pour que la règle 10202 (absence
# de jeton anti-CSRF) reste en FAIL et vérifie tous les autres formulaires.
ZAP_OPTIONS="-config spider.thread=1 -config spider.postform=false -config connection.timeoutInSecs=30"
ZAP_OPTIONS+=" -config anticsrf.tokens.token(50).name=jeton -config anticsrf.tokens.token(50).enabled=true"

# --autooff : mode classique de zap-baseline.py. Avec son « Automation Framework » (mode par défaut), les options
# « -config spider.* » ci-dessus sont ignorées, et le robot envoie les formulaires en POST.
# Comme toujours avec zap-baseline.py en mode classique, une alerte de niveau « information » ne fait pas échouer le
# scan (elle figure dans le rapport) ; toute alerte de niveau faible, moyen ou élevé d'une règle FAIL le fait échouer.
FAILED=0
for page in "/" "/integre/" "/gestion/connexion"; do
    name="$(echo "$page" | tr -c 'a-z0-9\n' '-' | sed 's/^-*//; s/-*$//')"
    name="${name:-accueil}"
    echo "=== Scan de $TARGET$page (rapport : var/zap/rapports/$name.html) ==="
    docker run --rm --network host -v "$OUT:/zap/wrk:rw" "$IMAGE" zap-baseline.py \
        --autooff -t "$TARGET$page" -c regles.conf -m 2 -r "$name.html" -J "$name.json" -z "$ZAP_OPTIONS"
    code=$?
    # 0 : aucune alerte ; 1 : alerte d'une règle FAIL ; 2 : alerte d'une règle WARN (non acceptée) ; 3 : erreur.
    if [[ $code -ne 0 ]]; then
        echo "*** Échec du scan de $page (code $code) : alerte non acceptée ou erreur. Voir var/zap/rapports/$name.html."
        FAILED=1
    fi
done
exit "$FAILED"
