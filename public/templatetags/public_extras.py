"""Filtres de gabarit propres au parcours public."""

import re

from django import template

register = template.Library()

DEFAULT_COLOR = "#76546e"
INK = (0x28, 0x26, 0x2A)  # couleur du texte du site (variable --ink)
WHITE = (255, 255, 255)
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _luminance(rgb):
    """Luminance relative WCAG d'une couleur (r, v, b) de 0 à 255."""
    channels = []
    for value in rgb:
        c = value / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(first, second):
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@register.filter
def teacher_style(teacher):
    """Variables CSS de la couleur d'un professeur : fond de l'avatar et couleur de son texte.

    La couleur est saisie par l'administrateur : on la revérifie ici (format
    #RRGGBB) avant de la placer dans un attribut style, et on choisit entre
    blanc et texte sombre celui qui reste le plus lisible (contraste WCAG).
    """
    color = getattr(teacher, "color", "") or ""
    if not HEX_COLOR.match(color):
        color = DEFAULT_COLOR
    rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
    ink = "#ffffff" if _contrast(rgb, WHITE) >= _contrast(rgb, INK) else "#28262a"
    return f"--teacher-color:{color};--teacher-ink:{ink}"


@register.filter
def tel_href(phone):
    """Numéro utilisable dans un lien tel: (chiffres et « + » initial seulement)."""
    text = str(phone or "")
    digits = "".join(c for c in text if c in "0123456789")
    return ("+" if text.strip().startswith("+") else "") + digits
