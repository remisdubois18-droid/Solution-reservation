#!/usr/bin/env bash
# =============================================================================
# stop.sh : arrête proprement le slapd de test (idempotent : sans effet s'il est
# déjà arrêté).
#
#   ./stop.sh           arrête le serveur, conserve l'annuaire et les certificats
#   ./stop.sh --purge   arrête puis supprime TOUT le dossier d'état du banc
#
# Ne touche qu'au slapd lancé par start.sh (identifié par son PID ET par sa ligne
# de commande), jamais à un autre slapd de la machine.
# =============================================================================
set -euo pipefail
# shellcheck source-path=SCRIPTDIR source=config.sh
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"

PURGE=0
case "${1:-}" in
  "") ;;
  --purge) PURGE=1 ;;
  -h|--help) sed -n '2,11p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) echo "Option inconnue : $1 (voir --help)" >&2; exit 2 ;;
esac

if pid="$(pid_slapd)"; then
  # Un processus suspendu (kill -STOP, utilisé pour simuler une panne) ne traite
  # pas SIGTERM tant qu'il n'est pas relancé : on le réveille d'abord.
  kill -CONT "$pid" 2>/dev/null || true
  kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 100); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.1
  done
  if kill -0 "$pid" 2>/dev/null; then
    echo "slapd (PID $pid) ne s'arrête pas en 10 s : arrêt forcé" >&2
    kill -KILL "$pid" 2>/dev/null || true
    sleep 0.2
  fi
  rm -f "$ETAT/slapd.pid" "$ETAT/slapd.args"
  echo "slapd arrêté (PID $pid)."
else
  rm -f "$ETAT/slapd.pid" "$ETAT/slapd.args" 2>/dev/null || true
  echo "slapd n'était pas démarré."
fi

if [ "$PURGE" -eq 1 ]; then
  # Garde-fou : on ne supprime que si c'est bien un dossier créé par start.sh.
  if [ -f "$MARQUEUR" ] && [ -d "$ETAT" ]; then
    rm -rf -- "$ETAT"
    echo "Dossier d'état supprimé : $ETAT"
  elif [ -e "$ETAT" ]; then
    echo "Refus de supprimer $ETAT : marqueur .banc-ldap-resco absent (ce n'est pas un dossier du banc)." >&2
    exit 1
  fi
fi
