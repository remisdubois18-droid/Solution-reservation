"""Filtres de gabarit propres au parcours public."""

from django import template

register = template.Library()


@register.filter
def tel_href(phone):
    """Numéro utilisable dans un lien tel: (chiffres et « + » initial seulement)."""
    text = str(phone or "")
    digits = "".join(c for c in text if c in "0123456789")
    return ("+" if text.strip().startswith("+") else "") + digits
