"""Filtres de gabarit propres au parcours public."""

from django import template

from core import teacher_colors

register = template.Library()


@register.filter
def teacher_style(teacher):
    """Variables CSS de la couleur d'un professeur : fond de l'avatar et couleur de son texte.

    Les pages n'utilisent plus ce filtre (aucun attribut « style » : CSP) ; la règle est maintenant celle de la feuille
    des couleurs (core/teacher_colors.py, classe posée par le filtre teacher_color_class). Gardé pour les tests de
    la règle de contraste.
    """
    return teacher_colors.color_variables(getattr(teacher, "color", "") or "")


@register.filter
def tel_href(phone):
    """Numéro utilisable dans un lien tel: (chiffres et « + » initial seulement)."""
    text = str(phone or "")
    digits = "".join(c for c in text if c in "0123456789")
    return ("+" if text.strip().startswith("+") else "") + digits
