"""Formulaire de réservation de la famille (informations de l'élève)."""

import re
import unicodedata

from django import forms
from django.core.exceptions import ValidationError

from core.models import Instrument, SchoolClass
from core.services.booking import StudentInput

# Catégories Unicode refusées dans un texte d'une ligne : caractères de contrôle
# (retour à la ligne, tabulation…), de mise en forme invisibles (espace de
# largeur nulle…), séparateurs de ligne et caractères non attribués.
FORBIDDEN_CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}

# Un tableur interprète une cellule qui commence par l'un de ces signes comme
# une formule. Aucun nom, instrument ou classe légitime n'y ressemble : on les
# refuse pour protéger les agents qui exporteront les données (EF-22).
FORMULA_STARTS = "=+-@"

PHONE_ALLOWED = re.compile(r"[0-9+()./ -]+")
PHONE_MIN_DIGITS = 6
PHONE_MAX_DIGITS = 15


class OneLineField(forms.CharField):
    """Champ texte d'une ligne : sans caractères de contrôle, espaces superflus retirés."""

    def __init__(self, *args, allow_formula_start=False, **kwargs):
        self.allow_formula_start = allow_formula_start
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        text = super().to_python(value)  # retire déjà les espaces en début et en fin
        if not text:
            return text
        if any(unicodedata.category(char) in FORBIDDEN_CATEGORIES for char in text):
            raise ValidationError("Ce champ contient un caractère non autorisé.", code="forbidden_character")
        # Les espaces multiples (et les espaces insécables) deviennent une seule espace.
        text = " ".join(text.split())
        if not self.allow_formula_start and text[0] in FORMULA_STARTS:
            raise ValidationError("Ce champ ne peut pas commencer par = + - ou @.", code="formula_start")
        return text


class BookingForm(forms.Form):
    """Informations de l'élève (EF-03).

    Instrument et classe sont des listes déroulantes alimentées par les
    listes paramétrables de l'administrateur. S'il n'existe aucun instrument
    (ou aucune classe) actif, le champ devient une saisie libre.
    """

    student_last_name = OneLineField(
        label="Nom de l'élève",
        max_length=120,
        error_messages={"required": "Indiquez le nom de l'élève."},
        widget=forms.TextInput(attrs={"autocomplete": "family-name"}),
    )
    student_first_name = OneLineField(
        label="Prénom de l'élève",
        max_length=120,
        error_messages={"required": "Indiquez le prénom de l'élève."},
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    email = forms.EmailField(
        label="E-mail de contact",
        max_length=254,
        help_text="L'adresse de l'élève ou de son représentant. "
        "Une même adresse peut servir pour plusieurs enfants.",
        error_messages={
            "required": "Indiquez une adresse e-mail pour recevoir la confirmation.",
            "invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.",
        },
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off", "spellcheck": "false"}),
    )
    # Saisie libre, remplacée par une liste déroulante si l'administrateur a défini des instruments.
    instrument = OneLineField(
        label="Instrument",
        max_length=80,
        error_messages={"required": "Indiquez l'instrument de l'élève."},
    )
    class_name = OneLineField(label="Classe", max_length=80, required=False)
    phone = forms.CharField(
        label="Téléphone",
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._use_list_if_any(
            "instrument", Instrument, "Choisir un instrument", "Choisissez l'instrument de l'élève."
        )
        self._use_list_if_any("class_name", SchoolClass, "Non précisée", "")

    def _use_list_if_any(self, field_name, model, blank_label, required_message):
        """Remplace un champ libre par une liste déroulante des valeurs actives, s'il y en a."""
        names = list(model.objects.filter(active=True).values_list("name", flat=True))
        if not names:
            return
        old = self.fields[field_name]
        self.fields[field_name] = forms.ChoiceField(
            label=old.label,
            required=old.required,
            choices=[("", blank_label)] + [(name, name) for name in names],
            error_messages={
                "required": required_message,
                "invalid_choice": "Choisissez une valeur dans la liste proposée.",
            },
        )

    # --- Contrôles propres à chaque champ ------------------------------------

    def clean_email(self):
        email = self.cleaned_data["email"]
        domain = email.rpartition("@")[2]
        # « nom@localhost » est syntaxiquement valide mais ne peut pas recevoir de courrier sur Internet.
        if "." not in domain or email[0] in FORMULA_STARTS:
            raise ValidationError(self.fields["email"].error_messages["invalid"], code="invalid")
        return email

    def clean_phone(self):
        phone = " ".join(self.cleaned_data["phone"].split())
        if not phone:
            return ""
        digits = sum(1 for char in phone if char in "0123456789")
        if not PHONE_ALLOWED.fullmatch(phone) or not PHONE_MIN_DIGITS <= digits <= PHONE_MAX_DIGITS:
            raise ValidationError(
                "Saisissez un numéro de téléphone valide (chiffres, espaces et les signes + . - ( ) uniquement).",
                code="invalid",
            )
        return phone

    # --- Accessibilité --------------------------------------------------------

    def link_errors_to_fields(self):
        """Relie chaque champ à son aide et à son erreur (attribut aria-describedby).

        À appeler juste avant l'affichage. Les identifiants correspondent à
        ceux du gabarit public/_field.html.
        """
        for name, field in self.fields.items():
            described_by = []
            if field.help_text:
                described_by.append(f"aide-{name}")
            if name in self.errors:
                described_by.append(f"erreur-{name}")
                field.widget.attrs["aria-invalid"] = "true"
            if described_by:
                field.widget.attrs["aria-describedby"] = " ".join(described_by)

    def error_list(self):
        """Erreurs sous la forme [(identifiant du champ, libellé, message), …] pour le résumé en tête de page."""
        entries = []
        for name, messages in self.errors.items():
            if name not in self.fields:
                continue
            for message in messages:
                entries.append((self[name].id_for_label, self.fields[name].label, message))
        return entries

    def student_input(self):
        """Les données validées, au format attendu par core.services.booking.create_booking."""
        data = self.cleaned_data
        return StudentInput(
            student_last_name=data["student_last_name"],
            student_first_name=data["student_first_name"],
            email=data["email"],
            instrument=data["instrument"],
            class_name=data.get("class_name", ""),
            phone=data.get("phone", ""),
        )
