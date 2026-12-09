"""Filtres de gabarit propres au parcours public.

`tel_href` est désormais une balise commune (core/templatetags/resco.py, chargée dans tous les gabarits) : ce module
la garde sous le même nom pour les gabarits qui chargent encore « public_extras ».
"""

from django import template

from core.templatetags.resco import tel_href

register = template.Library()
register.filter("tel_href", tel_href)
