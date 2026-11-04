"""Petites règles de français pour les textes construits avec un nom (message, titre de page).

« Le compte de Inès » s'écrit « Le compte d'Inès » : devant une voyelle, « de » s'élide (audit complement-parcours#8).
Devant un y suivi d'une voyelle (Yann, Yasmine), le y se prononce comme une consonne : pas d'élision ; devant un y
suivi d'une consonne (Yves, Yvonne), élision. Devant un h, l'élision dépend du mot (h muet ou aspiré) : on garde « de »,
toujours correct pour un h aspiré et seulement un peu moins élégant pour les autres (« de Hélène »).
"""

import unicodedata

VOWELS = set("aeiouœæ")


def _letters(name):
    """Les deux premières lettres du nom, sans accent ni majuscule."""
    plain = unicodedata.normalize("NFD", name[:2])
    return "".join(char for char in plain if not unicodedata.combining(char)).lower()


def de(name):
    """« de Jean Dupont » ou « d'Inès Fabre » (nom vide : « de »)."""
    name = str(name or "").strip()
    letters = _letters(name)
    first, second = (letters + "  ")[:2]
    elided = first in VOWELS or (first == "y" and second not in VOWELS | {"y", " "})
    return f"d'{name}" if elided else f"de {name}"
