"""Formulaires du lien personnel.

La famille ne saisit librement que la date de recherche, pour une annulation au motif « Autre » quelques mots, et
les précisions d'une demande sur ses données. Les autres valeurs (créneau choisi, numéro de version, motif ou type de
demande choisi dans une liste) viennent de champs cachés ou de boutons : elles sont tout de même validées ici, comme
toute donnée reçue.
"""

import re

from django import forms

from core import site_texts, timeutils
from core.models import FamilyRequest
from core.validators import EMAIL_ERROR, OneLineField, clean_email_address

# Motifs proposés à la famille qui annule (version 0.7.0-rc3, motif obligatoire). Depuis la version 0.7.0-rc6, leur
# liste se modifie dans Réglages → Textes du site (texte « annulation.motifs », core/site_texts.py) ; au départ :
# Maladie, Empêchement, Erreur de date ou d'horaire, Rendez-vous plus nécessaire. « Maladie » seul, sans détail : rien
# de plus n'est demandé sur la santé. « Autre » est toujours proposé en dernier : la famille écrit alors quelques mots ;
# sinon, rien de ce qu'elle aurait pu écrire n'est gardé. La valeur envoyée par le formulaire est le libellé simplifié
# (« maladie », « erreur-de-date-ou-dhoraire ») : un motif retiré entre l'affichage et l'envoi est refusé, avec le
# message « Choisissez le motif de l'annulation. ».
OTHER_REASON = site_texts.OTHER_REASON_VALUE
ILLNESS_REASON = "maladie"
REASON_REQUIRED = "Choisissez le motif de l'annulation."
PRECISION_REQUIRED = "Précisez le motif en quelques mots."
# Début du motif enregistré : l'historique, l'e-mail au professeur et celui à la famille disent qui a annulé.
FAMILY_CANCEL_PREFIX = "Annulé par la famille"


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
    """Confirmation d'une annulation : la version du rendez-vous affichée à l'écran et le motif, obligatoire."""

    version = forms.IntegerField(min_value=1)
    motif = forms.ChoiceField(
        label="Motif de l'annulation",
        choices=(),  # motifs en vigueur, posés à la création du formulaire
        widget=forms.RadioSelect,
        error_messages={"required": REASON_REQUIRED, "invalid_choice": REASON_REQUIRED},
    )
    precision = OneLineField(
        label="Précisez le motif",
        max_length=150,
        required=False,
        error_messages={"max_length": "Écrivez 150 caractères au plus (vous en avez écrit %(show_value)d)."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["motif"].choices = site_texts.cancel_reasons()

    @property
    def offers_illness(self):
        """« Maladie » est-il proposé ? (l'aide du champ « Précisez » n'en parle que dans ce cas)."""
        return any(value == ILLNESS_REASON for value, _label in self.fields["motif"].choices)

    def clean(self):
        data = super().clean()
        if data.get("motif") == OTHER_REASON and not data.get("precision"):
            self.add_error("precision", PRECISION_REQUIRED)
        return data

    def reason(self):
        """Motif enregistré : « Annulé par la famille : Maladie », ou les mots écrits avec « Autre »."""
        motif = self.cleaned_data["motif"]
        text = self.cleaned_data["precision"] if motif == OTHER_REASON else dict(self.fields["motif"].choices)[motif]
        return f"{FAMILY_CANCEL_PREFIX} : {text}"

    def error_list(self):
        """[(identifiant visé, message), …] pour le résumé d'erreurs de la page (sans la version), comme
        personal/_error_summary.html : chaque message dit déjà de quel champ il s'agit."""
        targets = {"motif": "motif-annulation", "precision": "id_precision"}
        return [
            (targets[name], message)
            for name in ("motif", "precision")
            for message in self.errors.get(name, [])
        ]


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


class LinkRequestForm(forms.Form):
    """« Recevoir de nouveau mes liens » (personal/views_links.py) : l'adresse e-mail des réservations."""

    email = forms.EmailField(
        label="Adresse e-mail utilisée pour réserver",
        max_length=254,
        help_text="Les liens partent seulement à cette adresse, si elle correspond à un rendez-vous à venir.",
        error_messages={"required": "Indiquez l'adresse e-mail utilisée pour réserver.", "invalid": EMAIL_ERROR},
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off", "spellcheck": "false"}),
    )

    def clean_email(self):
        return clean_email_address(self.cleaned_data["email"], EMAIL_ERROR)
