"""Formulaires de l'espace de connexion.

Tous héritent de AccessibleForm : chaque champ est relié à son texte d'aide et à
son message d'erreur par `aria-describedby` (les lecteurs d'écran les annoncent
avec le champ), et `error_list()` alimente le résumé d'erreurs placé en tête de page.
"""

import re

from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables

NBSP = " "

PASSWORD_HELP = (
    f"Au moins 12{NBSP}caractères, dont au moins trois types parmi les minuscules, les majuscules, "
    "les chiffres et les symboles. Évitez votre nom, votre adresse e-mail et les mots de passe courants."
)

# Message volontairement unique pour tous les échecs de connexion : il ne doit jamais
# permettre de deviner si une adresse e-mail correspond à un compte.
LOGIN_FAILED_MESSAGE = "Identifiants incorrects. Vérifiez votre adresse e-mail et votre mot de passe, puis réessayez."
TOO_MANY_ATTEMPTS_MESSAGE = "Trop de tentatives. Patientez quelques minutes avant de réessayer."


class AccessibleForm(forms.Form):
    """Formulaire dont les champs sont reliés à leur aide et à leur erreur (accessibilité)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._link_fields()

    def full_clean(self):
        super().full_clean()
        self._link_fields()

    def add_error(self, field, error):
        """Les vues ajoutent parfois une erreur APRÈS la validation (code faux, mot de passe incorrect) :
        il faut alors relier de nouveau le champ à son message."""
        super().add_error(field, error)
        self._link_fields()

    def _link_fields(self):
        """Pose aria-describedby / aria-invalid. Les identifiants sont ceux de accounts/_field.html."""
        errors = self._errors or {}
        for name, field in self.fields.items():
            described_by = []
            if field.help_text:
                described_by.append(f"aide-{name}")
            if name in errors:
                described_by.append(f"erreur-{name}")
                field.widget.attrs["aria-invalid"] = "true"
            else:
                field.widget.attrs.pop("aria-invalid", None)
            if described_by:
                field.widget.attrs["aria-describedby"] = " ".join(described_by)
            else:
                field.widget.attrs.pop("aria-describedby", None)

    def error_list(self):
        """Erreurs de champ sous la forme [(identifiant du champ, libellé, message), …] pour le résumé."""
        entries = []
        for name, messages in self.errors.items():
            if name not in self.fields:
                continue
            for message in messages:
                entries.append((self[name].id_for_label, self.fields[name].label, message))
        return entries

    def general_errors(self):
        """Erreurs qui ne concernent pas un champ en particulier (ex. : « Identifiants incorrects »)."""
        return list(self.non_field_errors())


class LoginForm(AccessibleForm):
    email = forms.EmailField(
        label="Adresse e-mail professionnelle",
        max_length=254,
        error_messages={
            "required": "Indiquez votre adresse e-mail.",
            "invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.",
        },
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autocapitalize": "off", "spellcheck": "false"}),
    )
    password = forms.CharField(
        label="Mot de passe",
        max_length=200,
        strip=False,
        error_messages={"required": "Indiquez votre mot de passe."},
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class TotpCodeForm(AccessibleForm):
    """Saisie du code à 6 chiffres. Les espaces (« 123 456 ») sont acceptés."""

    code = forms.CharField(
        label="Code à 6 chiffres",
        max_length=10,
        error_messages={"required": "Saisissez le code à 6 chiffres affiché par votre application."},
        widget=forms.TextInput(
            attrs={
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "pattern": "[0-9 ]*",
                "autocapitalize": "off",
                "spellcheck": "false",
            }
        ),
    )

    def clean_code(self):
        digits = re.sub(r"[\s-]", "", self.cleaned_data["code"])
        if not re.fullmatch(r"[0-9]{6}", digits):
            raise ValidationError("Le code comporte exactement 6 chiffres. Vérifiez votre saisie.", code="invalid")
        return digits


class PasswordResetRequestForm(AccessibleForm):
    email = forms.EmailField(
        label="Adresse e-mail professionnelle",
        max_length=254,
        error_messages={
            "required": "Indiquez votre adresse e-mail.",
            "invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.",
        },
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off", "spellcheck": "false"}),
    )


class SetPasswordForm(AccessibleForm):
    """Choix d'un nouveau mot de passe (invitation, réinitialisation).

    Les règles (12 caractères, variété, mots de passe courants, ressemblance avec
    l'e-mail ou le nom) sont celles de AUTH_PASSWORD_VALIDATORS dans les réglages.
    """

    new_password1 = forms.CharField(
        label="Nouveau mot de passe",
        max_length=200,
        strip=False,
        help_text=PASSWORD_HELP,
        error_messages={"required": "Choisissez un mot de passe."},
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    new_password2 = forms.CharField(
        label="Confirmer le nouveau mot de passe",
        max_length=200,
        strip=False,
        help_text="Saisissez de nouveau le même mot de passe pour éviter une faute de frappe.",
        error_messages={"required": "Confirmez le mot de passe en le saisissant une seconde fois."},
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    @sensitive_variables("password1", "password2")
    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("new_password1")
        password2 = cleaned.get("new_password2")
        if password1 and password2 and password1 != password2:
            self.add_error("new_password2", "Les deux mots de passe ne sont pas identiques.")
        elif password1:
            try:
                password_validation.validate_password(password1, self.user)
            except ValidationError as error:
                self.add_error("new_password1", error)
        return cleaned

    def save(self):
        """Enregistre le mot de passe (haché par Django ; la date de changement est mise à jour)."""
        self.user.set_password(self.cleaned_data["new_password1"])
        self.user.save(update_fields=["password", "password_changed_at"])
        return self.user


class PasswordChangeForm(SetPasswordForm):
    """Changement de mot de passe par un agent connecté : l'ancien mot de passe est exigé."""

    old_password = forms.CharField(
        label="Mot de passe actuel",
        max_length=200,
        strip=False,
        error_messages={"required": "Saisissez votre mot de passe actuel."},
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    field_order = ["old_password", "new_password1", "new_password2"]

    @sensitive_variables("old_password")
    def clean_old_password(self):
        old_password = self.cleaned_data["old_password"]
        if not self.user.check_password(old_password):
            raise ValidationError("Votre mot de passe actuel est incorrect.", code="password_incorrect")
        return old_password

    @sensitive_variables("old_password", "new_password")
    def clean(self):
        cleaned = super().clean()
        old_password = cleaned.get("old_password")
        new_password = cleaned.get("new_password1")
        if old_password and new_password and old_password == new_password and "new_password1" not in self.errors:
            self.add_error("new_password1", "Le nouveau mot de passe doit être différent de l'actuel.")
        return cleaned
