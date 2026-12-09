"""Formulaires du lien personnel.

La famille ne saisit librement que la date de recherche et les précisions d'une demande sur ses données : les autres
valeurs (créneau choisi, numéro de version, type de demande) viennent de champs cachés ou d'une liste de choix. Elles
sont tout de même validées ici, comme toute donnée reçue.
"""

import re

from django import forms

from core import timeutils
from core.models import FamilyRequest


class DayChoiceForm(forms.Form):
    """Choix d'une journée dans le calendrier de déplacement (recherche par date)."""

    jour = forms.DateField(
        label="Aller à une date",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        error_messages={"invalid": "Cette date n'est pas valide. Saisissez-la sous la forme 25/10/2026."},
    )

    def __init__(self, *args, first_day, last_day, **kwargs):
        super().__init__(*args, **kwargs)
        self.first_day = first_day
        self.last_day = last_day

    def clean_jour(self):
        day = self.cleaned_data["jour"]
        if not self.first_day <= day <= self.last_day:
            raise forms.ValidationError(
                "Choisissez une date comprise entre le %(debut)s et le %(fin)s.",
                params={
                    "debut": timeutils.format_day(self.first_day),
                    "fin": timeutils.format_day(self.last_day),
                },
            )
        return day


class SlotChoiceForm(forms.Form):
    """Créneau choisi : heure de début au format ISO 8601 avec fuseau horaire.

    Le créneau n'est qu'une proposition : le serveur vérifie qu'il est toujours
    libre avant de l'afficher, puis encore une fois au moment de confirmer.
    """

    creneau = forms.CharField(max_length=40)

    def clean_creneau(self):
        starts_at = timeutils.parse_iso_datetime(self.cleaned_data["creneau"])
        if starts_at is None:
            raise forms.ValidationError("Ce créneau n'est pas valide. Choisissez-en un autre.")
        return starts_at


class MoveConfirmForm(SlotChoiceForm):
    """Confirmation d'un déplacement : le créneau et la version du rendez-vous affichée à l'écran."""

    version = forms.IntegerField(min_value=1)


class CancelForm(forms.Form):
    """Confirmation d'une annulation : la version du rendez-vous affichée à l'écran."""

    version = forms.IntegerField(min_value=1)


# Caractères de contrôle (sauf retour à la ligne) retirés des précisions : rien d'invisible n'arrive dans l'écran
# de l'administrateur.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


class PrivacyRequestForm(forms.Form):
    """Demande sur ses données personnelles : copie, correction ou effacement, avec des précisions facultatives."""

    CHOICES = [
        (FamilyRequest.Kind.ACCESS, "Recevoir une copie de mes données"),
        (FamilyRequest.Kind.RECTIFICATION, "Faire corriger une information"),
        (FamilyRequest.Kind.ERASURE, "Faire effacer mes données"),
    ]

    demande = forms.ChoiceField(
        label="Que souhaitez-vous\u00a0?",
        choices=CHOICES,
        widget=forms.RadioSelect,
        error_messages={"required": "Choisissez votre demande.", "invalid_choice": "Choisissez votre demande."},
    )
    precisions = forms.CharField(
        label="Précisions",
        required=False,
        max_length=FamilyRequest.MESSAGE_MAX_LENGTH,
        widget=forms.Textarea(attrs={"rows": 4, "maxlength": FamilyRequest.MESSAGE_MAX_LENGTH}),
        help_text=(
            "Obligatoire pour une correction\u00a0: indiquez ce qu'il faut corriger. Inutile de redonner vos "
            "coordonnées, le conservatoire les a déjà."
        ),
        error_messages={
            "max_length": "Les précisions sont trop longues\u00a0: %(limit_value)d caractères au plus.",
        },
    )

    def clean_precisions(self):
        text = _CONTROL_CHARACTERS.sub(" ", self.cleaned_data["precisions"].replace("\r\n", "\n"))
        return "\n".join(line.strip() for line in text.strip().split("\n"))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("demande") == FamilyRequest.Kind.RECTIFICATION and not cleaned.get("precisions"):
            self.add_error("precisions", "Indiquez l'information à corriger.")
        return cleaned
