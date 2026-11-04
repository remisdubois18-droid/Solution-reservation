"""Formulaires de l'espace de connexion.

Tous héritent de AccessibleForm : chaque champ est relié à son texte d'aide et à
son message d'erreur par `aria-describedby` (les lecteurs d'écran les annoncent
avec le champ), et `error_list()` alimente le résumé d'erreurs placé en tête de page.
"""

import datetime as dt
import re

from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables

from accounts import recovery
from accounts.authentication import (
    LDAP_BAD_PASSWORD,
    LDAP_IDENTITY_MISMATCH,
    LDAP_LEASE_SECONDS,
    LDAP_MISCONFIGURED,
    LDAP_NOT_FOUND,
    LDAP_REFUSED,
    LDAP_SUSPENDED,
    LDAP_UNAVAILABLE,
)
from core import timeutils

NBSP = " "

PASSWORD_HELP = (
    f"Au moins 12{NBSP}caractères, dont au moins trois types parmi les minuscules, les majuscules, "
    "les chiffres et les symboles. Évitez votre nom, votre adresse e-mail et les mots de passe courants."
)

# Message volontairement unique pour tous les échecs de connexion : il ne doit jamais
# permettre de deviner si une adresse e-mail correspond à un compte.
LOGIN_FAILED_MESSAGE = "Identifiants incorrects. Vérifiez votre adresse e-mail et votre mot de passe, puis réessayez."
TOO_MANY_ATTEMPTS_MESSAGE = "Trop de tentatives. Patientez quelques minutes avant de réessayer."

# Page « Connexion avec l'annuaire » (docs/cadrage/05-connexion-annuaire.md, section 4.4).
# Tant que le code n'est pas reconnu valable : message UNIQUE, quel que soit le motif (compte inconnu,
# inactif, local, sans double authentification, code faux ou déjà utilisé…).
LDAP_LOGIN_FAILED_MESSAGE = (
    "Identifiants incorrects. Vérifiez votre adresse e-mail, votre mot de passe de session et le code "
    "affiché par votre application d'authentification, puis réessayez."
)
# Après un code valable, la personne a prouvé son second facteur : un message précis ne renseigne plus
# un attaquant anonyme. Aucun sous-code d'Active Directory, texte de la bibliothèque ou DN n'est affiché.
LDAP_PASSWORD_REFUSED_MESSAGE = (
    "L'annuaire de la collectivité a refusé ce mot de passe. Vérifiez le mot de passe de votre session. "
    "S'il a expiré, changez-le sur votre poste ; si votre compte est verrouillé, adressez-vous à la DSI. "
    "Après plusieurs refus, l'accès par l'annuaire est suspendu un moment pour protéger votre compte."
)
# {until} : « pour quelques secondes » ou « jusqu'à 14:35 » (voir ldap_suspended_message).
LDAP_SUSPENDED_MESSAGE = (
    "L'accès par l'annuaire est suspendu {until} après des mots de passe refusés. Cela évite de verrouiller "
    "votre compte dans l'annuaire. Un administrateur peut lever la suspension."
)
LDAP_UNAVAILABLE_MESSAGE = (
    "L'annuaire de la collectivité ne répond pas pour le moment. Réessayez dans quelques minutes ; "
    "si cela dure, prévenez votre administrateur."
)
LDAP_OUT_OF_SERVICE_MESSAGE = (
    "La connexion par l'annuaire est momentanément indisponible. Prévenez votre administrateur."
)
LDAP_NOT_RECOGNIZED_MESSAGE = (
    "Votre compte n'est plus reconnu par l'annuaire de la collectivité (compte désactivé, retiré du groupe "
    "d'accès ou recréé). Contactez votre administrateur."
)

# Message de chaque refus de accounts.authentication.check_ldap_password (sauf « suspended », qui
# contient une heure : voir ldap_attempt_message).
LDAP_ATTEMPT_MESSAGES = {
    LDAP_REFUSED: LDAP_LOGIN_FAILED_MESSAGE,  # compte désactivé ou modifié entre-temps : message unique
    LDAP_BAD_PASSWORD: LDAP_PASSWORD_REFUSED_MESSAGE,
    LDAP_UNAVAILABLE: LDAP_UNAVAILABLE_MESSAGE,
    LDAP_MISCONFIGURED: LDAP_OUT_OF_SERVICE_MESSAGE,
    LDAP_NOT_FOUND: LDAP_NOT_RECOGNIZED_MESSAGE,
    LDAP_IDENTITY_MISMATCH: LDAP_NOT_RECOGNIZED_MESSAGE,
}


def ldap_suspended_message(retry_at):
    """Message « accès suspendu » : « pour quelques secondes » (une autre tentative est en cours) ou
    « jusqu'à HH:MM », heure de Paris (suspension après plusieurs mots de passe refusés, ou posée d'avance
    pendant l'échange du N-ième mot de passe : une requête simultanée la voit déjà)."""
    if retry_at - timeutils.now() <= dt.timedelta(seconds=LDAP_LEASE_SECONDS):
        until = "pour quelques secondes"
    else:
        until = f"jusqu'à {timeutils.format_time(retry_at)}"
    return LDAP_SUSPENDED_MESSAGE.format(until=until)


def ldap_attempt_message(attempt):
    """Message à afficher après un refus de check_ldap_password (attempt.outcome différent de « ok »)."""
    if attempt.outcome == LDAP_SUSPENDED:
        return ldap_suspended_message(attempt.retry_at)
    # Issue imprévue : refus, avec le message qui conduit à prévenir l'administrateur.
    return LDAP_ATTEMPT_MESSAGES.get(attempt.outcome, LDAP_OUT_OF_SERVICE_MESSAGE)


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


def session_password_field():
    """Mot de passe de l'annuaire (celui de la session de l'agent sur son poste).

    Gardé tel que saisi, espaces compris (strip=False) : accounts/directory.py le transmet sans aucune
    normalisation. Il n'est jamais enregistré par l'application. Un mot de passe fait d'espaces passe ce
    contrôle de forme : il est refusé APRÈS le code, sans réseau (message « refusé », section 4.2).
    """
    return forms.CharField(
        label="Mot de passe de votre session",
        max_length=200,
        strip=False,
        error_messages={"required": "Indiquez le mot de passe de votre session."},
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class LdapLoginForm(LoginForm, TotpCodeForm):
    """Page « Connexion avec l'annuaire » : adresse, mot de passe de session ET code, en un seul envoi.

    L'adresse vient de LoginForm et le code de TotpCodeForm (mêmes contrôles, mêmes messages). Ce
    formulaire ne contrôle que la forme : c'est la vue qui vérifie le code AVANT que le mot de passe
    parte vers l'annuaire.
    """

    password = session_password_field()

    field_order = ["email", "password", "code"]


def recovery_code_field():
    """Code de secours (téléphone perdu ou indisponible). Minuscules, espaces et tirets acceptés."""
    return forms.CharField(
        label="Code de secours",
        max_length=30,
        help_text=f"10{NBSP}caractères, par exemple ABCDE-FGHJK. Chaque code ne sert qu'une fois.",
        error_messages={"required": "Saisissez un de vos codes de secours."},
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false"}),
    )


def clean_recovery_value(value):
    """Forme canonique du code de secours saisi (accounts.recovery.normalize), ou erreur de saisie."""
    canonical = recovery.normalize(value)
    if canonical is None:
        raise ValidationError(
            f"Un code de secours comporte 10{NBSP}lettres et chiffres, par exemple ABCDE-FGHJK. Vérifiez votre saisie.",
            code="invalid",
        )
    return canonical


class RecoveryCodeForm(AccessibleForm):
    """Connexion avec un compte local : code de secours à la place du code TOTP (étape 2)."""

    recovery_code = recovery_code_field()

    def clean_recovery_code(self):
        return clean_recovery_value(self.cleaned_data["recovery_code"])


class LdapRecoveryLoginForm(LoginForm):
    """Page « Connexion avec l'annuaire et un code de secours » : adresse, mot de passe de session, code de secours.

    Le champ du code s'appelle « code », comme sur la page avec le code TOTP : la vue commune
    (accounts.views._ldap_login) lit cleaned_data["code"].
    """

    password = session_password_field()
    code = recovery_code_field()

    field_order = ["email", "password", "code"]

    def clean_code(self):
        return clean_recovery_value(self.cleaned_data["code"])


class LdapActivationForm(AccessibleForm):
    """Première activation d'un compte de l'annuaire (lien reçu par e-mail) : le mot de passe de session seul."""

    password = session_password_field()


class PhoneActivationForm(AccessibleForm):
    """Lien d'activation du téléphone d'un compte local (accounts.views.mfa_activation) : le mot de passe seul.

    Le lien prouve la boîte e-mail, le mot de passe prouve la personne : ensemble, ils permettent d'enregistrer un
    téléphone. L'adresse n'est pas redemandée (le lien désigne le compte) ; un champ caché la donne aux gestionnaires
    de mots de passe (gabarit)."""

    password = forms.CharField(
        label="Mot de passe",
        max_length=200,
        strip=False,
        error_messages={"required": "Indiquez votre mot de passe."},
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


PHONE_ACTIVATION_REFUSED_MESSAGE = (
    "Mot de passe incorrect, ou compte momentanément verrouillé après plusieurs erreurs. Vérifiez votre saisie, ou "
    "patientez quelques minutes. Mot de passe oublié\u00a0: choisissez-en un nouveau avec le lien sous le formulaire."
)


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
