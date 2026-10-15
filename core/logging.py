"""Filtre de journalisation : masque les jetons secrets présents dans les adresses.

Les adresses /rendez-vous/<jeton>/, /gestion/invitation/<uid>/<jeton>/ et
/gestion/reinitialisation/<uid>/<jeton>/ donnent un pouvoir sur un rendez-vous
ou un compte : on ne les écrit jamais telles quelles dans les journaux.
"""

import logging
import re

_PATTERNS = [
    (re.compile(r"(/rendez-vous/)[A-Za-z0-9_\-]{20,}"), r"\1***"),
    (re.compile(r"(/gestion/(?:invitation|reinitialisation)/[^/\s]+/)[A-Za-z0-9_\-]{10,}"), r"\1***"),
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
