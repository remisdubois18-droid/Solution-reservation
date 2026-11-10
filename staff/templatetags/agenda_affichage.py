"""Filtre des gabarits de l'agenda : couleur d'une case choisie par l'agent (« Personnaliser mon agenda »).

    {% load agenda_affichage %}
    <a class="agenda-event …{{ event.row|case_look:look }}">

`look` est l'AgendaLook de l'agent (staff/affichage.py). Le filtre rend « has-own-color ag-own-<sorte> » (avec
l'espace qui le sépare des classes précédentes) si l'agent a choisi une couleur pour cette sorte de case, sinon une
chaîne vide : l'affichage d'origine garde exactement ses classes. `kind_look` fait de même à partir du nom de la sorte
de case (légende). Dans le gabarit, le filtre se colle donc à la classe précédente, sans espace.
"""

from django import template

register = template.Library()


@register.filter
def case_look(row, look):
    """Couleur d'une case : celle de son élément ou de sa catégorie (« has-own-color ag-tint-… », version 0.6.0),
    sinon celle choisie par l'agent pour cette sorte de case, sinon rien (apparence d'origine)."""
    if look is None or not hasattr(look, "case_classes"):
        return ""
    if hasattr(look, "row_classes"):
        classes = look.row_classes(row)
    else:
        classes = look.case_classes(getattr(row, "case_kind", ""))
    return f" {classes}" if classes else ""


@register.filter
def kind_look(kind, look):
    """Même chose pour une sorte de case donnée par son nom (« free », « confirmed »…) : pastilles de la légende."""
    if look is None or not hasattr(look, "case_classes"):
        return ""
    classes = look.case_classes(str(kind))
    return f" {classes}" if classes else ""
