"""Formulaire de réservation de la famille (informations de l'élève).

Les règles de saisie sont dans core/validators.py, communes avec le formulaire des agents. Les noms ci-dessous
(OneLineField, FORMULA_STARTS, PHONE_ALLOWED…) restent importables depuis ce module comme avant.
"""

from django import forms
from django.core.exceptions import ValidationError

from core.models import Booking, Instrument
from core.services.booking import StudentInput
from core.validators import (  # noqa: F401 (noms réexportés : anciens chemins d'import)
    EMAIL_ERROR,
    FORBIDDEN_CATEGORIES,
    FORMULA_STARTS,
    PHONE_ALLOWED,
    PHONE_MAX_DIGITS,
    PHONE_MIN_DIGITS,
    OneLineField,
    check_no_contact_details,
    check_person_name,
    clean_email_address,
    clean_phone,
    suggest_email,
)

EMAIL_CONFIRM_LABEL = "Mon adresse e-mail est correcte, je la garde"


def email_typo_message(suggestion):
    return (
        f"Vérifiez l'adresse\u00a0: vouliez-vous écrire {suggestion}\u00a0? Corrigez-la, ou cochez "
        f"«\u00a0{EMAIL_CONFIRM_LABEL}\u00a0» juste en dessous."
    )


class EmailTypoMixin:
    """Avertissement (non bloquant) quand le domaine de l'adresse ressemble à une faute de frappe (« gmial.com »).

    Une adresse mal tapée est acceptée, et la famille ne reçoit ni son lien ni les rappels. Le formulaire propose
    donc l'adresse sans doute voulue ; la famille la corrige, ou coche « Mon adresse e-mail est correcte » pour
    garder la sienne. `email_suggestion` vaut l'adresse proposée (pour le gabarit), sinon "".
    """

    email_suggestion = ""

    def check_email_typo(self):
        email = self.cleaned_data.get("email")
        if not email or self.cleaned_data.get("email_confirmed"):
            return
        suggestion = suggest_email(email)
        if suggestion:
            self.email_suggestion = suggestion
            self.add_error("email", ValidationError(email_typo_message(suggestion), code="typo"))


class PublicFieldsMixin:
    """Accessibilité des formulaires publics : erreurs et aides reliées aux champs, résumé des erreurs en tête."""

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
                if not isinstance(field.widget, forms.RadioSelect):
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
                # Groupe de boutons radio (question d'un créneau prioritaire) : pas d'identifiant de libellé
                # (id_for_label vide dans Django 5.2) ; le lien vise le <fieldset> du groupe (« id_priority_answer »,
                # public/_priority_question.html), focalisable. Sans cela, le lien « # » ne mènerait nulle part.
                target = self[name].id_for_label or self[name].auto_id
                entries.append((target, self.fields[name].label, message))
        return entries


class BookingForm(EmailTypoMixin, PublicFieldsMixin, forms.Form):
    """Informations de l'élève (EF-03).

    L'instrument est une liste déroulante alimentée par la liste de l'administrateur (Administration →
    Instruments). S'il n'existe aucun instrument actif, le champ devient une saisie libre : jamais de formulaire
    impossible à remplir. La classe n'est plus demandée (un champ « class_name » envoyé est ignoré).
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
            "invalid": EMAIL_ERROR,
        },
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off", "spellcheck": "false"}),
    )
    # Affichée seulement quand l'adresse ressemble à une faute de frappe (voir EmailTypoMixin).
    email_confirmed = forms.BooleanField(label=EMAIL_CONFIRM_LABEL, required=False)
    # Saisie libre, remplacée par une liste déroulante si l'administrateur a défini des instruments.
    instrument = OneLineField(
        label="Instrument",
        max_length=80,
        error_messages={"required": "Indiquez l'instrument de l'élève."},
    )
    phone = forms.CharField(
        label="Téléphone",
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel"}),
    )
    # Question d'un créneau prioritaire (core/services/priority.py) : obligatoire seulement sur un tel créneau ;
    # ailleurs, une valeur envoyée est ignorée. Présentée par public/_priority_question.html.
    priority_answer = forms.ChoiceField(
        label="Réponse à la question du créneau prioritaire",
        required=False,
        choices=Booking.PriorityAnswer.choices,
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": "Répondez « Oui » ou « Non »."},
    )

    def __init__(self, *args, priority_slot=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._use_list_if_any(
            "instrument", Instrument, "Choisir un instrument", "Choisissez l'instrument de l'élève."
        )
        # Créneau prioritaire choisi : la question devient obligatoire, avec son libellé.
        self.priority_slot = priority_slot if priority_slot is not None and priority_slot.priority else None
        if self.priority_slot is not None:
            field = self.fields["priority_answer"]
            field.required = True
            field.label = self.priority_slot.priority_question
            field.error_messages["required"] = "Répondez à la question : « Oui » ou « Non »."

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

    def clean_student_last_name(self):
        return check_person_name(self.cleaned_data["student_last_name"])

    def clean_student_first_name(self):
        return check_person_name(self.cleaned_data["student_first_name"])

    def _free_text(self, name):
        """Valeur de l'instrument ; en saisie libre (sans liste de l'administrateur), ni lien ni coordonnées, car elle
        est recopiée dans les e-mails."""
        value = self.cleaned_data.get(name, "")
        if isinstance(self.fields[name], OneLineField):
            check_no_contact_details(value)
        return value

    def clean_instrument(self):
        return self._free_text("instrument")

    def clean_priority_answer(self):
        return self.cleaned_data.get("priority_answer", "") if self.priority_slot is not None else ""

    def clean_email(self):
        return clean_email_address(self.cleaned_data["email"], self.fields["email"].error_messages["invalid"])

    def clean_phone(self):
        return clean_phone(self.cleaned_data["phone"])

    def clean(self):
        cleaned = super().clean()
        self.check_email_typo()
        return cleaned

    def student_input(self):
        """Les données validées, au format attendu par core.services.booking.create_booking."""
        data = self.cleaned_data
        return StudentInput(
            student_last_name=data["student_last_name"],
            student_first_name=data["student_first_name"],
            email=data["email"],
            instrument=data["instrument"],
            phone=data.get("phone", ""),
        )

    def priority_answer_value(self):
        """Réponse à transmettre au service (None hors créneau prioritaire)."""
        return self.cleaned_data.get("priority_answer") or None if self.priority_slot is not None else None


class EmailCorrectionForm(EmailTypoMixin, forms.Form):
    """« Corriger l'adresse e-mail » des pages « merci » : mêmes règles que l'adresse du formulaire de réservation."""

    email = forms.EmailField(
        label="Adresse e-mail correcte",
        max_length=254,
        error_messages={"required": "Indiquez l'adresse e-mail correcte.", "invalid": EMAIL_ERROR},
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off", "spellcheck": "false"}),
    )
    email_confirmed = forms.BooleanField(label=EMAIL_CONFIRM_LABEL, required=False)
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def clean_email(self):
        return clean_email_address(self.cleaned_data["email"], self.fields["email"].error_messages["invalid"])

    def clean(self):
        cleaned = super().clean()
        self.check_email_typo()
        return cleaned


class LinksRequestForm(PublicFieldsMixin, forms.Form):
    """« Recevoir de nouveau mes liens » (public/views_links.py) : l'adresse e-mail donnée à la réservation."""

    email = forms.EmailField(
        label="Adresse e-mail donnée à la réservation",
        max_length=254,
        help_text="Les liens partent seulement à cette adresse, si elle a servi à réserver un rendez-vous à venir.",
        error_messages={"required": "Indiquez l'adresse e-mail donnée à la réservation.", "invalid": EMAIL_ERROR},
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off", "spellcheck": "false"}),
    )

    def clean_email(self):
        return clean_email_address(self.cleaned_data["email"], self.fields["email"].error_messages["invalid"])
