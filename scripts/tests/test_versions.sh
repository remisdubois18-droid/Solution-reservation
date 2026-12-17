#!/usr/bin/env bash
# =============================================================================
# Test de version_older_than (scripts/lib/common.sh), qui décide si deploy/upgrade.sh doit prévenir que la version
# installée est « plus ANCIENNE » que celle en service.
#
# Garantie vérifiée : l'ordre suit SemVer. Une version candidate passe avant la version finale
# (0.7.0-rc1 < 0.7.0) ; ce qui suit « + » (version modifiée par la collectivité) ne compte pas ; deux versions
# candidates se rangent par leur numéro (rc2 < rc10) : la suite 0.7.0-rc1 → 0.7.0-rc2 → 0.7.0-rc3 → 0.7.0-rc4 →
# 0.7.0-rc5 → 0.7.0-rc6 → 0.7.0-rc7 → 0.7.0-rc8 → 0.7.0-rc9 → 0.7.0-rc10 →
# 0.7.0-rc11 → 0.7.0-rc12 → 0.7.0 → 1.0.0 → 1.1.0 ne pose aucune question.
# « sort -V » seul rangeait 0.7.0-rc1 après 0.7.0.
#
# Prérequis : bash, coreutils. Ni root, ni réseau, ni base.
# Usage :  scripts/tests/test_versions.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») et commandes passées entre apostrophes à « bash -c » :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

older() { bash -c '. "$1/scripts/lib/common.sh"; version_older_than "$2" "$3"' _ "$REPO" "$1" "$2"; }

echo "== Plus ancienne (upgrade.sh prévient)"
while read -r a b; do
    older "$a" "$b" && ok "$a avant $b" || fail "$a devrait passer avant $b"
done <<'EOF'
0.6.2 0.7.0-rc1
0.7.0-rc1 0.7.0
0.7.0-rc1 0.7.0-rc2
0.7.0-rc2 0.7.0
0.6.2 0.7.0-rc2
0.7.0-rc2 0.7.0-rc10
0.7.0-rc2 0.7.0-rc3
0.7.0-rc3 0.7.0
0.7.0-rc3 0.7.0-rc4
0.7.0-rc4 0.7.0
0.7.0-rc4 0.7.0-rc5
0.7.0-rc5 0.7.0
0.7.0-rc5 0.7.0-rc6
0.7.0-rc6 0.7.0-rc7
0.7.0-rc7 0.7.0-rc8
0.7.0-rc8 0.7.0-rc9
0.7.0-rc9 0.7.0-rc10
0.7.0-rc10 0.7.0-rc11
0.7.0-rc11 0.7.0-rc12
0.7.0-rc12 0.7.0
0.7.0-rc12 1.0.0
0.7.0 1.0.0
1.0.0 1.1.0
0.7.0 0.7.1
0.7.0-rc1 0.7.1
0.6.2 0.10.0
0.7.0+collectivite.1 0.7.1
0.7.0-rc1+collectivite.1 0.7.0
EOF

echo "== Pas plus ancienne (mise à jour normale, aucune question)"
while read -r a b; do
    older "$a" "$b" && fail "$a ne devrait pas passer avant $b" || ok "$a pas avant $b"
done <<'EOF'
0.7.0 0.7.0-rc1
0.7.0 0.7.0-rc2
0.7.0-rc2 0.7.0-rc1
0.7.0-rc10 0.7.0-rc2
0.7.0-rc3 0.7.0-rc2
0.7.0-rc4 0.7.0-rc3
0.7.0-rc5 0.7.0-rc4
0.7.0-rc6 0.7.0-rc5
0.7.0-rc7 0.7.0-rc6
0.7.0-rc8 0.7.0-rc7
0.7.0-rc9 0.7.0-rc8
0.7.0-rc10 0.7.0-rc9
0.7.0-rc11 0.7.0-rc10
0.7.0-rc12 0.7.0-rc11
1.0.0 0.7.0-rc12
1.0.0 0.7.0
1.1.0 1.0.0
0.7.0-rc1 0.6.2
0.7.1 0.7.0
0.7.0 0.7.0
0.7.0+collectivite.1 0.7.0
0.7.0 0.7.0+collectivite.1
0.10.0 0.9.9
EOF

echo
if [[ "$FAILURES" -eq 0 ]]; then echo "TOUS LES CONTRÔLES PASSENT"; exit 0; else echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"; exit 1; fi
