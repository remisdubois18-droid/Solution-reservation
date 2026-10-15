"""Formulaires du lien personnel.

Aucun champ n'est saisi librement par la famille, sauf la date de recherche :
les autres valeurs (créneau choisi, numéro de version) viennent de champs
cachés. Elles sont tout de même validées ici, comme toute donnée reçue.
"""

from django import forms

from core import timeutils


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
