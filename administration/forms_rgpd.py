"""Formulaires des pages « Données personnelles (RGPD) » de l'administration (administration/views_rgpd.py).

Le critère de recherche (référence ou adresse) voyage dans des champs cachés d'une page à l'autre ; il est
REVALIDÉ à chaque envoi et l'aperçu est recalculé : le navigateur n'est jamais cru sur parole.
Le numéro de la demande va dans le journal de sécurité et sur le reçu : il ne doit contenir aucune donnée
personnelle (une adresse e-mail y est refusée).
"""

import hashlib
import re

from django import forms

from administration.forms_admin import AccessibleFormMixin
from core.models import DELETED_ACCOUNT_TEXT, DataAccessLog, StaffUser, deleted_account_label
from core.services import blocklist

DELETED_AGENT_PREFIX = "supprime-"


def deleted_agent_key(name, email):
    """Valeur du filtre « Agent » pour un compte supprimé : stable, sans l'adresse en clair."""
    digest = hashlib.sha256(f"{name}\n{email}".encode()).hexdigest()[:16]
    return f"{DELETED_AGENT_PREFIX}{digest}"

REFERENCE_PATTERN = re.compile(r"^[A-Z0-9]{4,12}$")
# Numéro de dossier : un préfixe facultatif de lettres (10 au plus), puis des chiffres et des séparateurs, sans espace.
# Volontairement étroit : ni nom, ni prénom, ni adresse ne peuvent s'y glisser (le numéro va au journal de sécurité,
# lisible par tous les administrateurs).
REQUEST_NUMBER_PATTERN = re.compile(r"^(?:[A-Z]{1,10}[-/_]?)?[0-9][0-9\-/_.]{0,29}$")

CODE_HELP = "Les 6 chiffres affichés par votre application d'authentification."
REQUEST_NUMBER_HELP = (
    "Le numéro du dossier de la demande, par exemple « DEM-2026-014 » (lettres facultatives, puis "
    "chiffres et tirets). Il figure sur le reçu et dans le journal de sécurité : ni nom, ni adresse."
)


def code_field():
    return forms.CharField(
        label="Code de double authentification",
        max_length=10,
        required=False,
        help_text=CODE_HELP,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "spellcheck": "false"}),
    )


class CriterionMixin(forms.Form):
    """Une référence de rendez-vous OU une adresse e-mail exacte (jamais les deux)."""

    reference = forms.CharField(
        label="Référence du rendez-vous",
        max_length=12,
        required=False,
        help_text="Les 8 caractères indiqués dans l'e-mail de confirmation, par exemple ABCD2345.",
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false"}),
    )
    email = forms.EmailField(
        label="Adresse e-mail de contact",
        max_length=254,
        required=False,
        help_text="L'adresse exacte utilisée pour réserver : tous les rendez-vous de cette adresse.",
        widget=forms.EmailInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
    )

    def clean_reference(self):
        value = "".join((self.cleaned_data.get("reference") or "").split()).upper()
        if value and not REFERENCE_PATTERN.fullmatch(value):
            raise forms.ValidationError("Une référence ne contient que des lettres et des chiffres (8 caractères).")
        return value

    def clean_email(self):
        # Même forme que celle enregistrée à la réservation (Unicode normalisé, domaine en ASCII).
        return blocklist.normalize_email(self.cleaned_data.get("email") or "")

    def clean(self):
        cleaned = super().clean()
        if not self.errors and bool(cleaned.get("reference")) == bool(cleaned.get("email")):
            self.add_error("reference", "Indiquez soit une référence de rendez-vous, soit une adresse e-mail.")
        return cleaned


class SearchForm(AccessibleFormMixin, CriterionMixin):
    pass


class HiddenCriterionMixin(CriterionMixin):
    """Le critère, en champs cachés (pages d'aperçu et d'exécution)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("reference", "email"):
            self.fields[name].widget = forms.HiddenInput()
            self.fields[name].help_text = ""  # aucune aide affichée : pas de lien aria-describedby vers le vide


class RequestFormMixin(forms.Form):
    request_number = forms.CharField(label="Numéro de la demande", max_length=60, help_text=REQUEST_NUMBER_HELP)

    def clean_request_number(self):
        value = normalize_request_number(self.cleaned_data.get("request_number"))
        if value is None:
            raise forms.ValidationError(REQUEST_NUMBER_ERROR)
        return value


REQUEST_NUMBER_ERROR = (
    "Saisissez un numéro de dossier comme DEM-2026-014 : quelques lettres facultatives, puis des chiffres et des "
    "tirets."
)


def normalize_request_number(value):
    """Numéro de dossier du DPO, sans espaces et en majuscules ; None s'il n'a pas la forme attendue.

    Même règle pour la page de l'administration et la commande erase_personal_data (audit RGP-12).
    """
    value = "".join((value or "").split()).upper()
    # 10 chiffres ou plus : un téléphone ou un numéro de sécurité sociale, pas un numéro de dossier.
    if not REQUEST_NUMBER_PATTERN.fullmatch(value) or len(re.sub(r"\D", "", value)) >= 10:
        return None
    return value


def _ask_code(form, needs_code):
    """Le champ du code n'existe que si la dernière double authentification date de plus de 5 minutes."""
    if needs_code:
        form.fields["code"].required = True
        form.fields["code"].error_messages["required"] = "Saisissez le code de votre application."
    else:
        del form.fields["code"]


class ErasureChoicesMixin(RequestFormMixin):
    """Choix et confirmation de l'effacement, communs à l'aperçu d'une recherche et à la fiche d'un inscrit.

    Les champs facultatifs n'existent que si la situation les rend utiles (rendez-vous à venir, adresse bloquée).
    """

    UPCOMING_CHOICES = [
        ("silent", "Annuler les rendez-vous à venir sans prévenir la famille"),
        ("notify", "Annuler les rendez-vous à venir et envoyer un e-mail récapitulatif à la famille"),
    ]

    upcoming = forms.ChoiceField(
        label="Rendez-vous à venir",
        choices=UPCOMING_CHOICES,
        widget=forms.RadioSelect,
        help_text=(
            "Ils doivent être annulés avant l'effacement. L'e-mail cite la date, l'heure et le professeur, "
            "jamais le nom de l'élève. Dans les deux cas, le professeur d'un rendez-vous confirmé est prévenu de "
            "l'annulation, sans le nom de l'élève. Une réservation ou une demande que la famille n'a pas encore "
            "confirmée est annulée sans aucun e-mail."
        ),
    )
    remove_blocklist = forms.BooleanField(
        label="Débloquer aussi cette adresse",
        required=False,
        help_text=(
            "Laissez décoché si l'adresse a été bloquée pour un abus (intérêt légitime à la garder, à apprécier "
            "avec le délégué à la protection des données)."
        ),
    )
    confirm = forms.BooleanField(
        label="Je confirme que l'identité du demandeur a été vérifiée et que l'effacement est définitif",
        error_messages={"required": "Cochez la case pour confirmer l'effacement."},
    )
    code = code_field()

    field_order = ["request_number", "upcoming", "remove_blocklist", "confirm", "code"]

    def __init__(self, *args, has_upcoming, has_blocked, needs_code, **kwargs):
        super().__init__(*args, **kwargs)
        if not has_upcoming:
            del self.fields["upcoming"]
        if not has_blocked:
            del self.fields["remove_blocklist"]
        _ask_code(self, needs_code)
        self._link_fields()


class ErasureForm(AccessibleFormMixin, HiddenCriterionMixin, ErasureChoicesMixin):
    """Confirmation de l'effacement depuis l'aperçu d'une recherche (le critère voyage en champs cachés)."""

    # Préfixe : les deux formulaires de l'aperçu ont des champs de même nom (identifiants uniques dans la page).
    prefix = "effacement"


class FamilyErasureForm(AccessibleFormMixin, ErasureChoicesMixin):
    """Confirmation de l'anonymisation depuis la fiche d'un inscrit : la famille est désignée par l'adresse de la
    page (le numéro d'un de ses rendez-vous), jamais par le formulaire."""


class AccessChoicesMixin(RequestFormMixin):
    """Production de l'extrait des données (droit d'accès), commune à l'aperçu et à la fiche d'un inscrit."""

    FORMATS = [
        ("page", "Page lisible, à imprimer ou à enregistrer en PDF"),
        ("json", "Fichier JSON (format structuré, réutilisable)"),
    ]

    output = forms.ChoiceField(label="Format de l'extrait", choices=FORMATS, initial="page", widget=forms.RadioSelect)
    code = code_field()

    field_order = ["request_number", "output", "code"]

    def __init__(self, *args, needs_code, **kwargs):
        super().__init__(*args, **kwargs)
        _ask_code(self, needs_code)
        self._link_fields()


class AccessForm(AccessibleFormMixin, HiddenCriterionMixin, AccessChoicesMixin):
    """Extrait demandé depuis l'aperçu d'une recherche (le critère voyage en champs cachés)."""

    prefix = "extrait"


class FamilyAccessForm(AccessibleFormMixin, AccessChoicesMixin):
    """Extrait demandé depuis la fiche d'un inscrit (famille désignée par l'adresse de la page)."""


def deleted_agent_choice(name, email):
    """« Prénom Nom, compte supprimé (adresse) » dans le filtre « Agent », sans deux parenthèses à la suite."""
    if not email:
        return deleted_account_label(name)
    return f"{name}, {DELETED_ACCOUNT_TEXT} ({email})" if name else f"{DELETED_ACCOUNT_TEXT.capitalize()} ({email})"


class AccessLogFilterForm(AccessibleFormMixin, forms.Form):
    """Filtres du journal des consultations (formulaire GET)."""

    agent = forms.ChoiceField(label="Agent", required=False)
    du = forms.DateField(label="Du", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    au = forms.DateField(label="Au", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    reference = forms.CharField(label="Référence de rendez-vous", max_length=12, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        agents = StaffUser.objects.order_by("full_name", "pk").values_list("pk", "full_name", "email")
        # Agents dont le compte a été supprimé : leurs consultations restent dans le journal, sous leur nom recopié
        # (DataAccessLog.user_name), et se filtrent toujours. Valeur du choix : une empreinte courte du nom et de
        # l'adresse, pour ne pas mettre l'adresse dans l'adresse de la page.
        self.deleted_agents = {
            deleted_agent_key(name, email): (name, email)
            for name, email in DataAccessLog.objects.filter(user__isnull=True)
            .exclude(user_name="")
            .order_by()
            .values_list("user_name", "user_email")
            .distinct()
        }
        deleted = sorted(self.deleted_agents.items(), key=lambda item: (item[1][0].lower(), item[1][1]))
        self.fields["agent"].choices = (
            [("", "Tous les agents")]
            + [(str(pk), f"{name} ({email})") for pk, name, email in agents]
            + [(key, deleted_agent_choice(name, email)) for key, (name, email) in deleted]
        )

    def deleted_agent(self):
        """(nom, adresse) de l'agent supprimé choisi dans le filtre, ou None."""
        return self.deleted_agents.get(self.cleaned_data.get("agent") or "")

    def clean_reference(self):
        value = "".join((self.cleaned_data.get("reference") or "").split()).upper()
        if value and not REFERENCE_PATTERN.fullmatch(value):
            raise forms.ValidationError("Une référence ne contient que des lettres et des chiffres.")
        return value

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("du") and cleaned.get("au") and cleaned["du"] > cleaned["au"]:
            self.add_error("au", "La date de fin doit être après la date de début.")
        return cleaned
