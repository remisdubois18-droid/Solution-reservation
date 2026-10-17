"""Filtre de journalisation : masque les jetons secrets présents dans les adresses.

Les adresses /rendez-vous/<jeton>/, /gestion/invitation/<uid>/<jeton>/,
/gestion/reinitialisation/<uid>/<jeton>/ et /gestion/connexion-annuaire/activation/<uid>/<jeton>/
(activation d'un compte de l'annuaire : avec le mot de passe de domaine, ce lien permet d'enregistrer
un téléphone) donnent un pouvoir sur un rendez-vous ou un compte : on ne les écrit jamais telles
quelles dans les journaux. Toute nouvelle adresse à jeton doit être ajoutée ici ET dans la table
$resco_uri_masque de deploy/nginx/resco-http.inc (core/tests/test_masquage_jetons.py le vérifie).
"""

import logging
import re

_PATTERNS = [
    (re.compile(r"(/rendez-vous/)[A-Za-z0-9_\-]{20,}"), r"\1***"),
    (
        re.compile(
            r"(/gestion/(?:invitation|reinitialisation|connexion-annuaire/activation|connexion-oidc/activation)"
            r"/[^/\s]+/)[A-Za-z0-9_\-]{10,}"
        ),
        r"\1***",
    ),
    # Retour du fournisseur d'identité : le code d'autorisation et le « state » sont dans les paramètres.
    (re.compile(r"(/gestion/connexion-oidc/retour)\?\S*"), r"\1?***"),
    # Page « merci » de la version intégrable : jeton signé de la réservation (?r=…, 10 minutes), qui donne aussi
    # accès à la page « Vérifiez votre boîte e-mail » (adresse de la famille, nouvel envoi).
    (re.compile(r"(/integre/merci/[^?\s]*)\?\S*"), r"\1?***"),
]


def mask(text):
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class MaskTokensFilter(logging.Filter):
    def filter(self, record):
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 — un message mal formé ne doit jamais empêcher de journaliser
            return True
        masked = mask(message)
        if masked != message:
            record.msg, record.args = masked, ()
        return True
