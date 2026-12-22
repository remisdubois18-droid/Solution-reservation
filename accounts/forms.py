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
from core.forms import AccessibleFormMixin

NBSP = " "

PASSWORD_HELP = (
    f"Au moins 12{NBSP}caractères, dont au moins trois types parmi les minuscules, les majuscules, "
    f"les chiffres et les symboles. Sont refusés{NBSP}: votre nom ou votre adresse e-mail, le nom de "
    "l'établissement, les mots de passe courants et les suites de touches (azerty, 123456). Une phrase de plusieurs "
    "mots sans rapport entre eux est un bon choix."
)

# Message volontairement unique pour tous les échecs de connexion : il ne doit jamais
# permettre de deviner si une adresse e-mail correspond à un compte.
LOGIN_FAILED_MESSAGE = "Identifiants incorrects. Vérifiez votre adresse e-mail et votre mot de passe, puis réessayez."
TOO_MANY_ATTEMPTS_MESSAGE = "Trop de tentatives. Patientez quelques minutes avant de réessayer."

# Page d'activation par le lien reçu (l'agent a prouvé qu'il reçoit les e-mails du compte) : un message précis ne
# renseigne plus un attaquant anonyme. Sur la page de connexion, seuls ces deux messages de panne s'affichent ;
# les autres refus reçoivent le message unique LOGIN_FAILED_MESSAGE.
# Aucun sous-code d'Active Directory, texte de la bibliothèque ou DN n'est affiché.
LDAP_PASSWORD_REFUSED_MESSAGE = (
    "L'annuaire de la collectivité a refusé ce mot de passe. Vérifiez le mot de passe de votre session. "
    "S'il a expiré, changez-le sur votre poste ; si votre compte est verrouillé, adressez-vous à la DSI. "
    "Après plusieurs refus, la connexion par l'annuaire est bloquée un moment pour protéger votre compte."
)
# {until} : « pour quelques secondes » ou « jusqu'à 14:35 » (voir ldap_suspended_message). Mêmes mots que la fiche du
# compte, côté administrateur : « Connexion par l'annuaire bloquée jusqu'à 14:35 », bouton « Débloquer ».
LDAP_SUSPENDED_MESSAGE = (
    "Votre connexion par l'annuaire est bloquée {until} après des mots de passe refusés. Cela évite de "
    "verrouiller votre compte dans l'annuaire. Un administrateur peut la débloquer."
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
    LDAP_REFUSED: LOGIN_FAILED_MESSAGE,  # compte désactivé ou modifié entre-temps : message unique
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


class AccessibleForm(AccessibleFormMixin, forms.Form):
    """Formulaire dont les champs sont reliés à leur aide et à leur erreur (accessibilité).

    Le lien entre champ, aide et erreur vient de core.forms (une seule copie pour tout le site). Les identifiants
    sont ceux de accounts/_field.html (« aide-<champ> », « erreur-<champ> » : ces formulaires n'ont pas de préfixe).
    Les vues ajoutent parfois une erreur APRÈS la validation (code faux, mot de passe incorrect) : add_error relie
    alors de nouveau le champ à son message.
    """

    def summary_target(self, bound_field):
        # Le résumé d'erreurs de ces pages vise l'élément que désigne le libellé (comme avant).
        return bound_field.id_for_label


class _CodeInput(forms.TextInput):
    """Champ du code : jamais réaffiché après un refus (comme un mot de passe), un code de secours étant un secret."""

    def format_value(self, value):
        return None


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
    # Audit du 21/12/2026, AUT-01 : un compte de l'annuaire donne son code SUR CETTE PAGE, avec le mot de passe de sa
    # session ; le code est vérifié avant tout envoi à l'annuaire (docs/cadrage/05-connexion-annuaire.md, §4.1). Un
    # compte local peut le laisser vide : il est demandé à l'étape suivante, comme avant. Champ affiché seulement quand
    # la connexion par l'annuaire est activée (gabarit accounts/login.html).
    code = forms.CharField(
        label="Code de double authentification",
        required=False,
        max_length=20,
        strip=True,
        help_text=(
            "Les 6 chiffres de votre application d'authentification, ou un code de secours. Obligatoire si vous vous "
            "connectez avec le mot de passe de votre session (annuaire)\u00a0; sinon, il vous sera demandé à l'étape "
            "suivante."
        ),
        widget=_CodeInput(attrs={"autocomplete": "one-time-code", "autocapitalize": "off", "spellcheck": "false"}),
    )


def login_code_kind(text):
    """Nature d'un code saisi sur la page de connexion : ("totp", 6 chiffres), ("recovery", texte) ou (None, "")."""
    if not text:
        return None, ""
    digits = re.sub(r"[\s-]", "", text)
    if re.fullmatch(r"[0-9]{6}", digits):
        return "totp", digits
    if recovery.normalize(text) is not None:
        return "recovery", text
    return None, ""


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
    "Mot de passe incorrect, ou compte momentanément bloqué après plusieurs erreurs. Vérifiez votre saisie, ou "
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
