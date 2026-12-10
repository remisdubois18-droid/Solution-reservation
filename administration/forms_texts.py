"""Formulaire de la page « Modifier un texte » (Réglages → Textes du site, administration/views_texts.py).

Les règles d'un texte (longueur, variables permises, motifs d'annulation) sont dans core/site_texts.py : ce formulaire
les applique et présente les erreurs comme les autres pages de l'administration.
"""

from django import forms
from django.core.exceptions import ValidationError

from core import site_texts
from core.forms import AccessibleFormMixin


class SiteTextForm(AccessibleFormMixin, forms.Form):
    text = forms.CharField(required=False, strip=False)

    def __init__(self, *args, definition, **kwargs):
        super().__init__(*args, **kwargs)
        self.definition = definition
        field = self.fields["text"]
        field.label = definition.label
        field.help_text = definition.hint
        if definition.kind == site_texts.LINE:
            field.widget = forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "true"})
        else:
            rows = 6 if definition.kind == site_texts.LIST else 4
            field.widget = forms.Textarea(attrs={"rows": rows, "spellcheck": "true"})
        self._link_fields()  # le champ vient d'être remplacé : le relier de nouveau à son aide

    def clean_text(self):
        try:
            return site_texts.check(self.definition, self.cleaned_data.get("text"))
        except ValidationError as error:
            raise forms.ValidationError(error.messages) from error
