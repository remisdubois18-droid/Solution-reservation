"""Validation des mots de passe (recommandation CNIL : longueur et variété de caractères)."""

import re

from django.core.exceptions import ValidationError


class CharacterClassesValidator:
    """Exige au moins trois types de caractères parmi minuscules, majuscules, chiffres, symboles."""

    def validate(self, password, user=None):
        classes = [
            re.search(r"[a-zà-ÿ]", password),
            re.search(r"[A-ZÀ-Þ]", password),
            re.search(r"\d", password),
            re.search(r"[^\w\s]|_", password),
        ]
        if sum(1 for c in classes if c) < 3:
            raise ValidationError(
                "Le mot de passe doit mélanger au moins trois types de caractères "
                "(minuscules, majuscules, chiffres, symboles).",
                code="password_too_simple",
            )

    def get_help_text(self):
        return "Au moins 12 caractères, avec au moins trois types parmi minuscules, majuscules, chiffres et symboles."
