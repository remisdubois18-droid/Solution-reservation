"""Formulaires de l'espace agents.

Tout ce qui vient du navigateur (paramètres d'adresse, champs de formulaire) est
validé ici, jamais directement dans les vues. Les formulaires de filtre sont
envoyés en GET : une valeur invalide ne bloque pas la page, elle est signalée et
la valeur par défaut est utilisée.
"""

import datetime as dt
import re
import unicodedata

from django import forms
from django.core.exceptions import ValidationError

from core import timeutils
from core.forms import ItemLookFieldsMixin, RepeatFieldsMixin
from core.instruments import comparable_label
from core.models import AGENDA_OTHER_KINDS, AGENDA_STATUS_KINDS, AgendaDisplay, Booking, Instrument
from core.services import blocklist, mail
from core.services import booking as booking_service
from core.services.booking import EDITABLE_FIELDS

# Règles de saisie communes avec le formulaire des familles (une seule copie, core/validators.py). Les noms restent
# importables depuis ce module comme avant.
from core.validators import (  # noqa: F401 (noms réexportés : anciens chemins d'import)
    FORBIDDEN_CATEGORIES,
    FORMULA_STARTS,
    PHONE_ALLOWED,
    PHONE_MAX_DIGITS,
    PHONE_MIN_DIGITS,
    OneLineField,
    clean_email_address,
    clean_phone,
)
from staff.affichage import ORIGIN_LOOKS, OTHER_LABELS, OTHER_SWATCHES, STATUS_DEFAULTS, STATUS_LABELS, valid_color

# Les dates des filtres restent dans une plage raisonnable (évite les dépassements de calcul).
MIN_DATE = dt.date(2000, 1, 1)
MAX_DATE = dt.date(2100, 12, 31)

DATE_ERROR = "Cette date n'est pas valide. Saisissez-la sous la forme 25/10/2026."
HIDDEN_FIELD_ERROR = "Le formulaire n'est plus à jour. Choisissez de nouveau le professeur et le créneau."


def date_field(label, required=False):
    return forms.DateField(
        label=label,
        required=required,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        error_messages={"invalid": DATE_ERROR, "required": "Indiquez une date."},
    )


class ErrorSummaryMixin:
    """Liste des erreurs pour le résumé placé en tête de formulaire (accessibilité)."""

    def error_list(self):
        """[(identifiant du champ, libellé, message), …] ; identifiant vide pour une erreur générale."""
        entries = []
        for name, errors in self.errors.items():
            for message in errors:
                if name == "__all__":
                    entries.append(("", "", message))
                elif not isinstance(self.fields[name].widget, forms.HiddenInput):
                    # Groupe de boutons radio : pas d'identifiant de libellé, on vise le groupe (fieldset).
                    target = self[name].id_for_label or self[name].auto_id
                    entries.append((target, self.fields[name].label or name, message))
                elif name != "version":
                    # Champ caché invalide (formulaire modifié ou périmé) : rien à corriger, on le dit simplement.
                    entries.append(("", "", HIDDEN_FIELD_ERROR))
        return entries


class StrictCheckbox(forms.CheckboxInput):
    """Case à cocher d'un filtre : seules les valeurs « 1 », « on » et « true » comptent comme cochées."""

    def value_from_datadict(self, data, files, name):
        return data.get(name) in ("1", "on", "true")


# ---------------------------------------------------------------------------
# Agenda et liste : filtres (GET)
# ---------------------------------------------------------------------------


def _teacher_choices(teachers, empty_label):
    return [("", empty_label)] + [(str(teacher.pk), teacher.display_name) for teacher in teachers]


def _check_date_range(value):
    if value is not None and not MIN_DATE <= value <= MAX_DATE:
        raise ValidationError(DATE_ERROR, code="invalid")
    return value


class AgendaFilterForm(ErrorSummaryMixin, forms.Form):
    """Paramètres de l'agenda : ?semaine=AAAA-MM-JJ&prof=<id>&annules=1&vue=semaine|liste&heures=toutes."""

    semaine = date_field("Aller à la semaine du")
    prof = forms.ChoiceField(label="Professeur", required=False)
    annules = forms.BooleanField(label="Afficher les annulations", required=False, widget=StrictCheckbox)
    # Pas de ChoiceField : une valeur inconnue revient simplement à la vue « semaine » (aucun champ visible à corriger).
    vue = forms.CharField(label="Présentation", required=False, max_length=20)
    # « toutes » : la grille montre toutes les heures, y compris les créneaux libres et les heures fermées en dehors
    # des heures choisies par l'agent (« Afficher toutes les heures », staff/affichage.py). Une autre valeur est
    # ignorée (aucun champ visible à corriger, donc aucune erreur possible : pas de longueur maximale).
    heures = forms.CharField(label="Heures", required=False)

    def __init__(self, *args, teachers, **kwargs):
        super().__init__(*args, **kwargs)
        # Seuls les professeurs visibles par l'agent sont proposés (et acceptés).
        self.fields["prof"].choices = _teacher_choices(teachers, "Tous les professeurs")
        self.fields["prof"].error_messages["invalid_choice"] = "Ce professeur n'est pas disponible."

    def clean_semaine(self):
        return _check_date_range(self.cleaned_data["semaine"])

    def clean_vue(self):
        return "liste" if self.cleaned_data["vue"] == "liste" else "semaine"

    def clean_heures(self):
        return "toutes" if self.cleaned_data["heures"] == "toutes" else ""


# Réponse à la question d'un créneau prioritaire, saisie par un agent : facultative (« Non renseignée »).
PRIORITY_ANSWER_CHOICES = [("yes", "Oui"), ("no", "Non"), ("", "Non renseignée")]
PRIORITY_ANSWER_ERROR = "Choisissez «\u00a0Oui\u00a0», «\u00a0Non\u00a0» ou «\u00a0Non renseignée\u00a0»."


def priority_answer_field(help_text=""):
    return forms.ChoiceField(
        label="Créneau prioritaire\u00a0: réponse à la question",
        required=False,
        choices=PRIORITY_ANSWER_CHOICES,
        widget=forms.RadioSelect,
        help_text=help_text,
        error_messages={"invalid_choice": PRIORITY_ANSWER_ERROR},
    )


class BookingFilterForm(ErrorSummaryMixin, forms.Form):
    """Filtres de la liste des réservations."""

    STATUS_CHOICES = [
        ("", "Tous les statuts"),
        ("a_venir", "À venir"),
        ("a_renseigner", "À renseigner"),
        ("honore", "Venu"),
        ("absent", "Absent"),
        ("annule", "Annulé"),
        ("en_attente", "En attente de confirmation"),
        ("demande", "Demande prioritaire à confirmer"),
    ]
    SORT_CHOICES = [("date", "Plus ancien d'abord"), ("-date", "Plus récent d'abord")]  # audit DES-06 : libellés courts
    # Créneaux prioritaires (core/services/priority.py) : réponse de la famille, rendez-vous encore remplaçables.
    PRIORITY_CHOICES = [
        ("", "Tous les rendez-vous"),
        ("tous", "Sur un créneau prioritaire"),
        ("oui", "Créneau prioritaire, réponse «\u00a0Oui\u00a0»"),
        ("non", "Créneau prioritaire, réponse «\u00a0Non\u00a0»"),
        ("remplacable", "Réponse «\u00a0Non\u00a0», encore remplaçables"),
    ]

    du = date_field("Du")
    au = date_field("Au")
    prof = forms.ChoiceField(label="Professeur", required=False)
    statut = forms.ChoiceField(label="Statut", required=False, choices=STATUS_CHOICES)
    prioritaire = forms.ChoiceField(label="Créneaux prioritaires", required=False, choices=PRIORITY_CHOICES)
    q = forms.CharField(
        label="Rechercher un élève",
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
    )
    tri = forms.ChoiceField(label="Tri", required=False, choices=SORT_CHOICES)

    def __init__(self, *args, teachers, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prof"].choices = _teacher_choices(teachers, "Tous les professeurs")
        self.fields["prof"].error_messages["invalid_choice"] = "Ce professeur n'est pas disponible."

    def clean_du(self):
        return _check_date_range(self.cleaned_data["du"])

    def clean_au(self):
        return _check_date_range(self.cleaned_data["au"])

    def clean(self):
        cleaned = super().clean()
        du, au = cleaned.get("du"), cleaned.get("au")
        if du and au and au < du:
            self.add_error("au", "La date de fin doit être postérieure à la date de début.")
        return cleaned


class DayChoiceForm(ErrorSummaryMixin, forms.Form):
    """Choix du professeur et du jour pour déplacer ou saisir un rendez-vous (GET)."""

    jour = date_field("Aller à une date")
    prof = forms.ChoiceField(label="Professeur", required=False)

    def __init__(self, *args, teachers, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prof"].choices = _teacher_choices(teachers, "Choisir un professeur")
        self.fields["prof"].error_messages["invalid_choice"] = "Ce professeur n'est pas disponible."

    def clean_jour(self):
        return _check_date_range(self.cleaned_data["jour"])


# ---------------------------------------------------------------------------
# Informations de l'élève (modification et saisie par un agent)
# ---------------------------------------------------------------------------


# Libellé ajouté, dans la liste déroulante, à l'instrument actuel d'un rendez-vous quand il n'est pas (ou plus) dans
# la liste de l'administrateur : saisie libre d'avant la liste, instrument désactivé, retiré ou renommé depuis.
OUTSIDE_LIST_SUFFIX = " (hors liste)"


def _list_choices(model, current, blank_label):
    """Liste déroulante des valeurs actives d'un référentiel (les instruments).

    La valeur actuelle du rendez-vous est toujours proposée, telle qu'elle est enregistrée, même si elle n'est pas
    dans la liste : l'agent corrige les autres champs sans être obligé de changer l'instrument.
    - Écrite autrement qu'une valeur de la liste (« piano » saisi librement, « Piano » dans la liste ; même comparaison
      que partout, core.instruments.comparable_label : sans majuscules ni accents) : c'est le même instrument, compté
      sous « Piano » par la page Instruments et gardé à l'anonymisation. Elle prend la place de cette valeur dans la
      liste, sans mention ni option en double, et reste enregistrée telle quelle.
    - Absente de la liste (« ocarina » saisi librement avant la liste, valeur désactivée ou supprimée depuis) : elle est
      ajoutée à la fin, marquée « (hors liste) » pour que l'agent le voie.
    """
    names = list(model.objects.filter(active=True).values_list("name", flat=True))
    if not names:
        return None
    if current and current not in names:
        key = comparable_label(current)
        same = next((index for index, name in enumerate(names) if comparable_label(name) == key), None)
        if same is not None:
            names[same] = current
    choices = [("", blank_label)] + [(name, name) for name in names]
    if current and current not in names:
        choices.append((current, f"{current}{OUTSIDE_LIST_SUFFIX}"))
    return choices


class StudentForm(ErrorSummaryMixin, forms.Form):
    """Nom, instrument et (selon les droits) coordonnées de l'élève (EF-03, EF-13). La classe n'est plus demandée."""

    student_last_name = OneLineField(
        label="Nom de l'élève", max_length=120, error_messages={"required": "Indiquez le nom de l'élève."}
    )
    student_first_name = OneLineField(
        label="Prénom de l'élève", max_length=120, error_messages={"required": "Indiquez le prénom de l'élève."}
    )
    instrument = OneLineField(
        label="Instrument", max_length=80, error_messages={"required": "Indiquez l'instrument de l'élève."}
    )
    email = forms.EmailField(
        label="E-mail de contact",
        max_length=254,
        error_messages={
            "required": "Indiquez une adresse e-mail pour prévenir la famille.",
            "invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.",
        },
        widget=forms.EmailInput(attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}),
    )
    phone = forms.CharField(
        label="Téléphone",
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "off", "inputmode": "tel"}),
    )

    CONTACT_FIELDS = ("email", "phone")

    # Réponse à la question d'un créneau prioritaire : seulement pour un rendez-vous pris sur un tel créneau
    # (formulaire « Modifier ») ou un créneau prioritaire à choisir (saisie). Retirée sinon.
    priority_answer = priority_answer_field()

    def __init__(self, *args, with_contacts=True, current=None, priority_question="", **kwargs):
        """`with_contacts=False` : les champs e-mail et téléphone n'existent pas du tout.

        `current` : valeurs actuelles (l'instrument) à conserver dans la liste déroulante.
        `priority_question` : question du créneau prioritaire ; vide, le champ de la réponse n'existe pas.
        """
        super().__init__(*args, **kwargs)
        current = current or {}
        if not with_contacts:
            for name in self.CONTACT_FIELDS:
                del self.fields[name]
        self._use_list_if_any("instrument", Instrument, current.get("instrument", ""), "Choisir un instrument")
        if priority_question:
            self.fields["priority_answer"].label = f"Créneau prioritaire\u00a0: {priority_question}"
        else:
            del self.fields["priority_answer"]

    def _use_list_if_any(self, name, model, current, blank_label):
        choices = _list_choices(model, current, blank_label)
        if choices is None:
            return  # aucune liste paramétrée : saisie libre
        old = self.fields[name]
        self.fields[name] = forms.ChoiceField(
            label=old.label,
            required=old.required,
            choices=choices,
            error_messages={
                "required": old.error_messages.get("required", "Ce champ est obligatoire."),
                "invalid_choice": "Choisissez une valeur dans la liste proposée.",
            },
        )

    def clean_email(self):
        # Même règle que le formulaire des familles (core/validators.py).
        return clean_email_address(self.cleaned_data["email"], self.fields["email"].error_messages["invalid"])

    def clean_phone(self):
        # Même règle que le formulaire des familles : un numéro qu'une famille a pu enregistrer passe toujours ici.
        return clean_phone(self.cleaned_data["phone"])

    def student_values(self):
        """Valeurs validées des champs de l'élève présents dans le formulaire (clés = champs de Booking)."""
        return {name: self.cleaned_data[name] for name in EDITABLE_FIELDS if name in self.fields}


class VersionedForm(forms.Form):
    """Base des formulaires d'action : porte le numéro de version du rendez-vous affiché.

    Si le rendez-vous a changé depuis l'affichage de la page, le service refuse l'action
    (VersionConflict) au lieu d'écraser la modification de quelqu'un d'autre.
    """

    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class BookingEditForm(StudentForm, VersionedForm):
    pass


class BookingCreateForm(ItemLookFieldsMixin, StudentForm):
    """Saisie d'un rendez-vous par un agent : élève + professeur + créneau choisis ; catégorie, couleur propre et
    rappel dans l'agenda (version 0.6.0), si `category_list` est donnée (catégories des agendas proposés)."""

    prof = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    # Libellé lu dans le résumé des erreurs (« Créneau : Choisissez… ») ; les boutons radio ont leurs propres libellés.
    creneau = forms.CharField(
        label="Créneau", max_length=40, error_messages={"required": "Choisissez un créneau dans la liste."}
    )

    def __init__(self, *args, category_list=None, **kwargs):
        super().__init__(*args, **kwargs)
        if category_list is not None:
            from core.services import categories

            several = len({category.teacher_id for category in category_list if category.teacher_id}) > 1
            self.add_look_fields(
                category_list=category_list,
                base_name=categories.BASE_NAMES[categories.BOOKING],
                several_teachers=several,
            )

    def clean(self):
        cleaned = super().clean()
        if "category" in self.fields:
            self.clean_look(cleaned, cleaned.get("prof"))
        return cleaned

    def clean_creneau(self):
        starts_at = timeutils.parse_iso_datetime(self.cleaned_data["creneau"])
        if starts_at is None:
            raise ValidationError("Ce créneau n'est pas valide. Choisissez-en un autre.")
        return starts_at


class MoveForm(ErrorSummaryMixin, VersionedForm):
    """Déplacement : professeur d'arrivée, créneau choisi, version affichée ; réponse si le créneau est prioritaire."""

    prof = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    # Libellé lu dans le résumé des erreurs (« Créneau : Choisissez… ») ; les boutons radio ont leurs propres libellés.
    creneau = forms.CharField(
        label="Créneau", max_length=40, error_messages={"required": "Choisissez un créneau dans la liste."}
    )
    priority_answer = priority_answer_field()
    # Case « Prévenir la famille » (version 0.6.0), cochée par défaut ; `prevenir_vu` dit qu'elle était affichée (un
    # envoi sans elle, ancien formulaire ou réservation en attente de confirmation, prévient la famille).
    prevenir = forms.BooleanField(
        label="Prévenir la famille par e-mail",
        required=False,
        initial=True,
        help_text="Décochée : la famille ne reçoit pas d'e-mail du déplacement. Prévenez-la alors vous-même.",
    )
    prevenir_vu = forms.CharField(required=False, max_length=1, widget=forms.HiddenInput)

    def notify_family(self):
        """Faux seulement si la case « Prévenir la famille » était affichée et a été décochée."""
        return bool(self.cleaned_data.get("prevenir")) or self.cleaned_data.get("prevenir_vu") != "1"

    def priority_answer_value(self):
        """Réponse à transmettre au service : None si la question n'était pas posée (la réponse actuelle est gardée)."""
        return self.cleaned_data.get("priority_answer", "") if "priority_answer" in self.data else None

    def clean_creneau(self):
        starts_at = timeutils.parse_iso_datetime(self.cleaned_data["creneau"])
        if starts_at is None:
            raise ValidationError("Ce créneau n'est pas valide. Choisissez-en un autre.")
        return starts_at


class CancelForm(ErrorSummaryMixin, VersionedForm):
    motif = OneLineField(
        label="Motif de l'annulation",
        max_length=300,
        help_text="Quelques mots suffisent. Le motif figure dans l'historique et dans l'e-mail envoyé à la famille "
        "et au professeur.",
        error_messages={"required": "Indiquez le motif de l'annulation."},
    )
    prevenir = forms.BooleanField(label="Prévenir la famille par e-mail", required=False, initial=True)


class AttendanceForm(ErrorSummaryMixin, VersionedForm):
    statut = forms.ChoiceField(
        choices=[
            (Booking.Status.ATTENDED, "Venu"),
            (Booking.Status.ABSENT, "Absent"),
            (Booking.Status.CONFIRMED, "À renseigner"),
        ]
    )


class LinkForm(ErrorSummaryMixin, VersionedForm):
    nouveau_lien = forms.BooleanField(
        label="Envoyer un nouveau lien à la famille",
        required=False,
        help_text="La famille reçoit un e-mail contenant un nouveau lien personnel. L'ancien lien ne fonctionne plus.",
    )


# ---------------------------------------------------------------------------
# Préférences de notification du professeur (EF-17)
# ---------------------------------------------------------------------------


class NotificationForm(ErrorSummaryMixin, forms.Form):
    notification_email = forms.EmailField(
        label="Adresse e-mail de notification",
        required=False,
        max_length=254,
        help_text="Les messages sont envoyés à cette adresse.",
        error_messages={"invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr."},
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "off"}),
    )
    notify_each_event = forms.BooleanField(
        label="Un e-mail à chaque événement",
        required=False,
        help_text="Nouvelle réservation, déplacement ou annulation d'un de vos rendez-vous.",
    )
    notify_daily_digest = forms.BooleanField(
        label="Un récapitulatif quotidien",
        required=False,
        help_text="Un seul message par jour avec les rendez-vous à venir.",
    )
    digest_hour = forms.TypedChoiceField(
        label="Heure d'envoi du récapitulatif",
        coerce=int,
        choices=[(hour, f"{hour:02d} h") for hour in range(24)],
        help_text="Heure de Paris.",
    )

    def __init__(self, *args, domains=(), current_address="", **kwargs):
        super().__init__(*args, **kwargs)
        # Domaines acceptés par le conservatoire (réglage de l'administrateur ; vide : toutes les adresses).
        self.domains = list(domains)
        # Adresse déjà enregistrée : gardée telle quelle, elle n'empêche pas de changer les autres réglages (par exemple
        # couper les e-mails) ; la page signale qu'elle ne reçoit rien si elle est hors des domaines.
        self.current_address = (current_address or "").strip().lower()
        if self.domains:
            self.fields["notification_email"].help_text = (
                "Les messages sont envoyés à cette adresse. Elle doit se terminer par "
                f"{mail.domains_label(self.domains)} (adresse de la collectivité)."
            )

    def clean_notification_email(self):
        address = (self.cleaned_data.get("notification_email") or "").strip()
        if address and address.lower() == self.current_address:
            return address
        if address and not mail.domain_allowed(address, self.domains):
            raise forms.ValidationError(
                "Cette adresse n'est pas acceptée pour recevoir les noms des élèves. Indiquez votre adresse de la "
                f"collectivité, qui se termine par {mail.domains_label(self.domains)}."
            )
        return address

    def clean(self):
        cleaned = super().clean()
        wants_mail = cleaned.get("notify_each_event") or cleaned.get("notify_daily_digest")
        if wants_mail and not cleaned.get("notification_email") and "notification_email" not in self.errors:
            self.add_error("notification_email", "Indiquez l'adresse e-mail qui doit recevoir ces messages.")
        return cleaned


# ---------------------------------------------------------------------------
# Annulation en masse (EF-23)
# ---------------------------------------------------------------------------


class BulkSearchForm(ErrorSummaryMixin, forms.Form):
    """Critères de recherche de l'annulation en masse (GET, puis recopiés en champs cachés).

    Les critères se combinent (ET). Au moins un critère autre que le statut et l'origine est exigé : on ne
    propose pas d'annuler « tous les rendez-vous à venir » d'un coup. Les champs e-mail et domaine ne
    sont proposés qu'aux agents qui ont accès aux coordonnées (`with_contacts`).
    """

    STATUS_CHOICES = [("a_venir", "À venir (annulables)"), ("annule", "Déjà annulés")]
    SOURCE_CHOICES = [
        ("", "Toutes les origines"),
        (Booking.Source.PUBLIC, "Réservations en ligne"),
        (Booking.Source.STAFF, "Saisies par un agent"),
    ]
    RESTRICTING = ("email", "domaine", "cree_du", "cree_au", "du", "au", "prof")

    email = forms.EmailField(
        label="Adresse e-mail exacte",
        required=False,
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
        error_messages={"invalid": "Saisissez une adresse e-mail valide, par exemple nom@exemple.fr."},
    )
    domaine = forms.CharField(
        label="Domaine de l'adresse",
        required=False,
        max_length=253,
        # Audit UTI-04 : « domaine » expliqué (la partie après @).
        help_text=(
            "La partie de l'adresse après «\u00a0@\u00a0», par exemple exemple.fr pour marie@exemple.fr. Les adresses "
            "en «\u00a0….exemple.fr\u00a0» (sous-domaines) sont comprises."
        ),
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
    )
    cree_du = date_field("Réservé à partir du")
    cree_au = date_field("Réservé jusqu'au")
    du = date_field("Rendez-vous à partir du")
    au = date_field("Rendez-vous jusqu'au")
    prof = forms.ChoiceField(label="Professeur", required=False)
    statut = forms.ChoiceField(label="Statut", required=False, choices=STATUS_CHOICES)
    origine = forms.ChoiceField(label="Origine", required=False, choices=SOURCE_CHOICES)

    def __init__(self, *args, teachers, with_contacts, **kwargs):
        super().__init__(*args, **kwargs)
        # Seuls les professeurs que l'agent GÈRE sont proposés (et acceptés).
        self.fields["prof"].choices = _teacher_choices(teachers, "Tous les professeurs de vos agendas")
        self.fields["prof"].error_messages["invalid_choice"] = "Ce professeur n'est pas disponible."
        self.with_contacts = with_contacts
        if not with_contacts:
            # Sans accès aux coordonnées, chercher par adresse permettrait de deviner des adresses.
            del self.fields["email"]
            del self.fields["domaine"]

    def clean_email(self):
        return blocklist.normalize_email(self.cleaned_data.get("email"))

    def clean_domaine(self):
        value = blocklist.normalize_domain(self.cleaned_data.get("domaine"))
        if value and not blocklist.DOMAIN_PATTERN.match(value):
            raise ValidationError("Saisissez un nom de domaine valide, par exemple exemple.fr.")
        return value

    def clean_cree_du(self):
        return _check_date_range(self.cleaned_data["cree_du"])

    def clean_cree_au(self):
        return _check_date_range(self.cleaned_data["cree_au"])

    def clean_du(self):
        return _check_date_range(self.cleaned_data["du"])

    def clean_au(self):
        return _check_date_range(self.cleaned_data["au"])

    def clean_statut(self):
        return self.cleaned_data.get("statut") or "a_venir"

    def clean(self):
        cleaned = super().clean()
        for start, end in (("cree_du", "cree_au"), ("du", "au")):
            first, last = cleaned.get(start), cleaned.get(end)
            if first and last and last < first:
                self.add_error(end, "La date de fin ne peut pas précéder la date de début.")
        if not self.errors and not any(cleaned.get(name) for name in self.RESTRICTING):
            what = "adresse, domaine, période, professeur" if self.with_contacts else "période, professeur"
            self.add_error(None, f"Indiquez au moins un critère ({what}) pour limiter la recherche.")
        return cleaned

    def hidden_values(self):
        """[(nom, valeur)] des critères validés, à recopier en champs cachés dans les étapes suivantes."""
        values = []
        for name in self.fields:
            value = self.cleaned_data.get(name)
            if value:
                values.append((name, value.isoformat() if hasattr(value, "isoformat") else str(value)))
        return values


class BulkCancelForm(ErrorSummaryMixin, forms.Form):
    """Récapitulatif de l'annulation en masse : motif obligatoire et choix explicite de prévenir ou non."""

    FRAUD = "fraude"
    OTHER = "autre"
    FRAUD_LABEL = "Réservation frauduleuse"

    categorie = forms.ChoiceField(
        label="Motif de l'annulation",
        choices=[
            (FRAUD, "Réservations frauduleuses ou parasites (fausses adresses, robot)"),
            (OTHER, "Autre motif (à préciser)"),
        ],
        widget=forms.RadioSelect,
        error_messages={"required": "Choisissez le motif de l'annulation."},
    )
    precision = OneLineField(
        label="Précision sur le motif",
        required=False,
        max_length=250,
        help_text="Le motif figure dans l'historique de chaque rendez-vous et, si vous prévenez les familles, dans "
        "leur e-mail (sauf pour des réservations frauduleuses).",
    )
    prevenir = forms.ChoiceField(
        label="Prévenir les familles",
        choices=[
            ("non", "Ne pas prévenir les familles"),
            ("oui", "Prévenir chaque famille par e-mail"),
        ],
        widget=forms.RadioSelect,
        error_messages={"required": "Indiquez si les familles doivent être prévenues."},
    )
    cle = forms.CharField(widget=forms.HiddenInput, max_length=32, min_length=32)
    rdv = forms.CharField(widget=forms.HiddenInput, required=False, max_length=20000)

    def clean_cle(self):
        value = self.cleaned_data["cle"]
        if not re.fullmatch(r"[0-9a-f]{32}", value):
            raise ValidationError("Formulaire invalide.")
        return value

    def clean_rdv(self):
        # « ² ».isdigit() est vrai mais int(« ² ») échoue : on n'accepte que des chiffres ordinaires.
        parts = (part.strip() for part in (self.cleaned_data.get("rdv") or "").split(","))
        return sorted({int(part) for part in parts if re.fullmatch(r"[0-9]{1,18}", part)})

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("categorie") == self.OTHER and not cleaned.get("precision"):
            self.add_error("precision", "Précisez le motif de l'annulation.")
        return cleaned

    @property
    def is_fraud(self):
        return self.cleaned_data.get("categorie") == self.FRAUD

    @property
    def notify(self):
        return self.cleaned_data.get("prevenir") == "oui"

    def reason(self):
        precision = self.cleaned_data.get("precision") or ""
        if self.is_fraud:
            return f"{self.FRAUD_LABEL} ({precision})" if precision else self.FRAUD_LABEL
        return precision


# ---------------------------------------------------------------------------
# Créneaux personnels de l'agenda (staff/personnels.py, core/services/personal.py)
# ---------------------------------------------------------------------------

# Formats d'heure acceptés : celui du navigateur (<input type="time"> envoie HH:MM) et une saisie à la main.
TIME_FORMATS = ["%H:%M", "%H:%M:%S", "%Hh%M", "%Hh"]
# Une date plus lointaine est presque sûrement une faute de frappe (2062 au lieu de 2026).
PERSONAL_MAX_YEARS_AHEAD = 5
# Note d'un créneau personnel : plusieurs lignes permises, mais aucun autre caractère de contrôle.
NOTE_ALLOWED_CONTROLS = {"\n", "\t"}


def time_field(label):
    return forms.TimeField(
        label=label,
        input_formats=TIME_FORMATS,
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
        error_messages={"required": "Indiquez une heure.", "invalid": "Cette heure n'est pas valide. Exemple : 14:30."},
    )


def _to_minute(value):
    return value.replace(second=0, microsecond=0)


def clock_change_message(day, value):
    """Message d'erreur si l'heure `value` du jour `day` est prise dans un changement d'heure ; sinon "".

    Les deux nuits de changement d'heure, certaines heures n'existent pas (heure d'été) ou existent deux fois (heure
    d'hiver) : core.timeutils.clock_change. L'agent choisit une heure en dehors de cette plage.
    """
    kind = timeutils.clock_change(day, value)
    if not kind:
        return ""
    first, after = timeutils.clock_change_hours(day, kind)
    day_text = timeutils.format_day(day)
    choice = f"Choisissez une heure avant {first:%H:%M} ou à partir de {after:%H:%M}."
    if kind == "missing":
        return (
            f"Cette heure n'existe pas le {day_text}\u00a0: à {first:%H:%M}, les horloges passent directement à "
            f"{after:%H:%M} (heure d'été). {choice}"
        )
    last = (dt.datetime.combine(day, after) - dt.timedelta(minutes=1)).time()
    return (
        f"Le {day_text}, les heures de {first:%H:%M} à {last:%H:%M} reviennent deux fois (retour à l'heure "
        f"d'hiver). {choice}"
    )


class AgendaActionsForm(ErrorSummaryMixin, forms.Form):
    """Moment choisi dans l'agenda (GET) : professeur, jour, heure facultative, et créneau exact facultatif.

    ?prof=3&jour=2026-11-12&heure=14:00 (clic sur une heure de la grille, ou formulaire de la page), ou
    ?prof=3&creneau=2026-11-12T14:00:00+01:00 (clic sur un créneau libre ou une fermeture : l'instant exact, sans
    ambiguïté même dans l'heure qui revient deux fois en octobre). Seuls les professeurs dont l'agent gère l'agenda
    sont proposés et acceptés.
    """

    prof = forms.ChoiceField(
        label="Agenda du professeur",
        required=False,
        error_messages={"invalid_choice": "Vous ne pouvez pas modifier l'agenda de ce professeur."},
    )
    jour = date_field("Date")
    heure = forms.TimeField(
        label="Heure (facultative)",
        required=False,
        input_formats=TIME_FORMATS,
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time", "step": 900}),
        help_text="Laissez vide pour voir ce que vous pouvez faire sur toute la journée.",
        error_messages={"invalid": "Cette heure n'est pas valide. Exemple : 14:30."},
    )
    creneau = forms.CharField(required=False, max_length=40, widget=forms.HiddenInput)

    def __init__(self, *args, teachers, **kwargs):
        # Identifiants propres (« moment_prof »…) : dans la boîte de dialogue, ce formulaire côtoie celui des filtres de
        # l'agenda (« id_prof ») ; un identifiant en double rattacherait l'étiquette au mauvais champ.
        kwargs.setdefault("auto_id", "moment_%s")
        super().__init__(*args, **kwargs)
        self.fields["prof"].choices = _teacher_choices(teachers, "Choisir un professeur")

    def clean_jour(self):
        return _check_date_range(self.cleaned_data["jour"])

    def clean_creneau(self):
        """Instant exact (avec fuseau) ; une valeur illisible est ignorée (le jour et l'heure restent valables)."""
        moment = timeutils.parse_iso_datetime(self.cleaned_data.get("creneau") or "")
        if moment is None or not MIN_DATE <= timeutils.to_local(moment).date() <= MAX_DATE:
            return None
        return moment

    def clean(self):
        cleaned = super().clean()
        moment = cleaned.get("creneau")
        if moment is not None:
            # L'instant exact l'emporte : le jour et l'heure affichés sont les siens.
            local = timeutils.to_local(moment)
            cleaned["jour"], cleaned["heure"] = local.date(), local.time().replace(second=0, microsecond=0)
            self._errors.pop("jour", None)
            self._errors.pop("heure", None)
        elif cleaned.get("jour") is None and "jour" not in self._errors:
            self.add_error("jour", "Indiquez une date.")
        return cleaned


def _ids_from_text(text):
    """« 12,15 » → {12, 15} : identifiants de rendez-vous renvoyés par un champ caché (chiffres ordinaires)."""
    parts = (part.strip() for part in (text or "").split(","))
    return {int(part) for part in parts if re.fullmatch(r"[0-9]{1,18}", part)}


class PersonalSlotForm(RepeatFieldsMixin, ItemLookFieldsMixin, ErrorSummaryMixin, forms.Form):
    """Ajout ou modification d'un créneau personnel : professeur, jour, heures, titre, note, blocage des réservations.

    Le professeur ne peut être choisi que parmi ceux dont l'agent gère l'agenda (liste donnée par la vue) ; à la
    modification, il ne change pas (champ retiré). Les heures sont des heures de Paris, sur une seule journée.
    Champs cachés : `modifie` (date de dernière modification lue, pour ne rien écraser) et `rdv_vus` (rendez-vous déjà
    pris sur ce créneau, que l'agent a vus et accepte de laisser en place).
    """

    prof = forms.ChoiceField(
        label="Agenda du professeur",
        error_messages={
            "required": "Choisissez le professeur dont l'agenda reçoit ce créneau.",
            "invalid_choice": "Vous ne pouvez pas ajouter de créneau dans l'agenda de ce professeur.",
        },
    )
    date = date_field("Date", required=True)
    start_time = time_field("Heure de début")
    end_time = time_field("Heure de fin")
    title = OneLineField(
        label="Titre",
        max_length=80,
        allow_formula_start=True,
        help_text="Court, par exemple « Réunion » ou « Concert des élèves ». Vu seulement des "
        "agents, jamais des familles.",
        error_messages={
            "required": "Indiquez un titre court, par exemple « Réunion ».",
            "max_length": "Le titre est limité à 80 caractères.",
        },
        widget=forms.TextInput(attrs={"maxlength": 80, "autocomplete": "off"}),
    )
    note = forms.CharField(
        label="Note",
        required=False,
        max_length=500,
        help_text="500 caractères au plus. Évitez d'y écrire des informations sur la santé ou la vie privée d'une "
        "personne.",
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
        error_messages={"max_length": "La note est limitée à 500 caractères."},
    )
    blocks_bookings = forms.BooleanField(
        label="Bloquer les réservations",
        required=False,
        initial=True,
        help_text="Cochée : ces heures ne sont plus proposées aux familles (les rendez-vous déjà pris restent en "
        "place). Décochée : une simple note dans l'agenda.",
    )
    modifie = forms.CharField(required=False, max_length=64, widget=forms.HiddenInput)
    rdv_vus = forms.CharField(required=False, max_length=2000, widget=forms.HiddenInput)

    starts_at = None
    ends_at = None

    def __init__(self, *args, teachers, fixed_teacher=None, slot=None, series_count=0, **kwargs):
        """`teachers` : professeurs dont l'agent gère l'agenda ; `slot` : créneau modifié (son professeur est gardé :
        `fixed_teacher`, qui vaut celui du créneau s'il n'est pas donné). `series_count` : nombre de dates à venir de
        la série du créneau modifié (0 : créneau seul), pour le choix « Seulement ce créneau / Toute la série ».
        À l'ajout : « Répéter chaque semaine » jusqu'à une date."""
        super().__init__(*args, **kwargs)
        if slot is None:
            self.add_repeat_fields()
        elif slot.series is not None and series_count:
            self.add_scope_field(count=series_count)
        self.slot = slot
        if fixed_teacher is None and slot is not None:
            fixed_teacher = slot.teacher
        self.fixed_teacher = fixed_teacher
        if fixed_teacher is not None:
            del self.fields["prof"]
        else:
            self.fields["prof"].choices = _teacher_choices(teachers, "Choisir un professeur")
        # Catégorie, couleur propre et rappel (version 0.6.0) : catégories communes et celles des agendas proposés.
        from core.services import categories

        if fixed_teacher is not None:
            category_list, several = categories.for_teacher(fixed_teacher.pk), False
        else:
            category_list = categories.for_teachers([teacher.pk for teacher in teachers])
            several = len(teachers) > 1
        self.add_look_fields(
            category_list=category_list, base_name=categories.BASE_NAMES[categories.PERSONAL], several_teachers=several
        )

    @classmethod
    def initial_for(cls, slot):
        """Valeurs d'un créneau existant, pour le formulaire « Modifier »."""
        start, end = timeutils.to_local(slot.starts_at), timeutils.to_local(slot.ends_at)
        return {
            "date": start.date(),
            "start_time": start.time(),
            "end_time": end.time(),
            "title": slot.title,
            "note": slot.note,
            "blocks_bookings": slot.blocks_bookings,
            "modifie": slot.updated_at.isoformat(),
            **cls.look_initial(slot),
        }

    def clean_note(self):
        text = (self.cleaned_data.get("note") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        for char in text:
            if char not in NOTE_ALLOWED_CONTROLS and unicodedata.category(char) in FORBIDDEN_CATEGORIES:
                raise ValidationError("La note contient un caractère non autorisé.", code="forbidden_character")
        return text

    def clean_date(self):
        day = self.cleaned_data.get("date")
        if day is None:
            return day
        _check_date_range(day)
        limit = timeutils.local_today() + dt.timedelta(days=365 * PERSONAL_MAX_YEARS_AHEAD)
        if day > limit:
            raise ValidationError(f"Cette date est trop éloignée (au plus {PERSONAL_MAX_YEARS_AHEAD} ans à l'avance).")
        return day

    def clean_modifie(self):
        return timeutils.parse_iso_datetime(self.cleaned_data.get("modifie") or "")

    def clean_rdv_vus(self):
        return _ids_from_text(self.cleaned_data.get("rdv_vus"))

    def clean(self):
        cleaned = super().clean()
        teacher_id = self.fixed_teacher.pk if self.fixed_teacher is not None else None
        if teacher_id is None and cleaned.get("prof") and re.fullmatch(r"[0-9]{1,9}", cleaned["prof"]):
            teacher_id = int(cleaned["prof"])
        self.clean_look(cleaned, teacher_id)
        day, start, end = cleaned.get("date"), cleaned.get("start_time"), cleaned.get("end_time")
        self.check_repeat(cleaned, day)
        if not (day and start and end):
            return cleaned
        if self._same_moment(day, start, end):
            # Modification qui garde le jour et les heures : les instants enregistrés sont repris tels quels. On peut
            # ainsi corriger le titre, la note ou le blocage d'un créneau terminé (retirer un nom de la note d'hier,
            # par exemple), sans être renvoyé vers « un moment à venir ».
            self.starts_at, self.ends_at = self.slot.starts_at, self.slot.ends_at
            return cleaned
        if end <= start:
            self.add_error(
                "end_time",
                "La fin doit être après le début, le même jour. Pour un créneau qui passe minuit, ajoutez-en un "
                "second pour le jour suivant.",
            )
            return cleaned
        for name, value in (("start_time", start), ("end_time", end)):
            message = clock_change_message(day, value)
            if message:
                # Une heure qui n'existe pas serait décalée d'une heure, une heure qui existe deux fois serait la
                # première des deux : dans les deux cas, le créneau ne serait pas celui que l'agent a lu à l'écran.
                self.add_error(name, message)
                return cleaned
        starts_at, ends_at = timeutils.aware(day, start), timeutils.aware(day, end)
        if ends_at.astimezone(dt.timezone.utc) <= timeutils.now():
            self.add_error("date", self._past_message())
            return cleaned
        self.starts_at, self.ends_at = starts_at, ends_at
        return cleaned

    def _same_moment(self, day, start, end):
        """Vrai en modification si le jour et les heures saisis sont ceux du créneau (à la minute près)."""
        if self.slot is None:
            return False
        old_start, old_end = timeutils.to_local(self.slot.starts_at), timeutils.to_local(self.slot.ends_at)
        return (old_start.date(), _to_minute(old_start.time()), _to_minute(old_end.time())) == (
            day,
            _to_minute(start),
            _to_minute(end),
        )

    def _past_message(self):
        """Moment déjà passé : à l'ajout, choisir un moment à venir ; pour un créneau terminé, garder ses horaires."""
        if self.slot is None or self.slot.ends_at > timeutils.now():
            return "Ce créneau est déjà passé\u00a0: choisissez un moment à venir."
        start, end = timeutils.to_local(self.slot.starts_at), timeutils.to_local(self.slot.ends_at)
        return (
            "Ce moment est déjà passé. Pour corriger seulement le titre, la note ou le blocage, gardez la date et les "
            f"heures du créneau ({timeutils.format_day(start.date())}, de {start:%H:%M} à {end:%H:%M}). Pour le "
            "déplacer, choisissez un moment à venir."
        )

    def teacher_id(self):
        return self.fixed_teacher.pk if self.fixed_teacher is not None else int(self.cleaned_data["prof"])


class ItemMomentForm(ErrorSummaryMixin, forms.Form):
    """Nouveau moment d'un élément de l'agenda : déplacer (glisser-déposer ou bouton « Déplacer »), étirer, dupliquer.

    `kind` (core.services.categories) : « booking » (rendez-vous : jour et heure de début seulement, sa durée ne change
    pas ; case « Prévenir la famille ») ; « personal » (jour, début et fin le même jour, comme le formulaire du
    créneau) ; « opening » et « closure » (date et heure de début, date et heure de fin). Heures de Paris ; une heure
    prise dans un changement d'heure est refusée (clock_change_message). Seuls les professeurs dont l'agent gère
    l'agenda sont proposés (`teachers`) ; la vue revérifie le droit avant d'écrire.
    """

    prof = forms.ChoiceField(
        label="Agenda du professeur",
        error_messages={
            "required": "Choisissez le professeur.",
            "invalid_choice": "Vous ne pouvez pas modifier l'agenda de ce professeur.",
        },
    )
    jour = date_field("Date", required=True)
    debut = time_field("Heure de début")
    jour_fin = date_field("Date de fin")
    fin = time_field("Heure de fin")
    # Rendez-vous : version affichée (rien n'est écrasé), case « Prévenir la famille » (cochée par défaut ; le champ
    # caché `prevenir_vu` distingue « décochée » d'un ancien formulaire qui ne l'avait pas).
    version = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    prevenir = forms.BooleanField(
        label="Prévenir la famille par e-mail",
        required=False,
        initial=True,
        help_text="Décochée : la famille ne reçoit pas d'e-mail. Prévenez-la alors vous-même.",
    )
    prevenir_vu = forms.CharField(required=False, max_length=1, widget=forms.HiddenInput)
    # Rendez-vous : professeur et début montrés dans la question « Déplacer le rendez-vous de Léa au … ? »
    # (`shown_key`). S'ils diffèrent de ce qui est envoyé (l'agent a changé un champ après l'avoir lue), rien ne bouge :
    # la page repose la question avec les nouvelles valeurs.
    vu = forms.CharField(required=False, max_length=64, widget=forms.HiddenInput)
    # Créneau personnel : date de dernière modification lue, rendez-vous déjà pris que l'agent a vus.
    modifie = forms.CharField(required=False, max_length=64, widget=forms.HiddenInput)
    rdv_vus = forms.CharField(required=False, max_length=2000, widget=forms.HiddenInput)

    starts_at = None
    ends_at = None

    def __init__(self, *args, teachers, kind, **kwargs):
        # Identifiants propres (« moment_debut »…) : dans la boîte de dialogue de l'agenda, ce formulaire côtoie celui
        # des filtres (« id_prof ») ; un identifiant en double rattacherait l'étiquette au mauvais champ.
        kwargs.setdefault("auto_id", "nouveau_%s")
        super().__init__(*args, **kwargs)
        self.kind = kind
        self.fields["prof"].choices = _teacher_choices(teachers, "Choisir un professeur")
        if kind == "booking":
            del self.fields["jour_fin"], self.fields["fin"], self.fields["modifie"], self.fields["rdv_vus"]
            self.fields["version"].required = True
        else:
            del self.fields["version"], self.fields["prevenir"], self.fields["prevenir_vu"], self.fields["vu"]
        if kind != "personal":
            self.fields.pop("modifie", None)
            self.fields.pop("rdv_vus", None)
        if kind == "personal":
            del self.fields["jour_fin"]
        if kind in ("opening", "closure"):
            self.fields["jour_fin"].required = True
            self.fields["jour_fin"].error_messages["required"] = "Indiquez la date de fin."

    def clean_jour(self):
        return _check_date_range(self.cleaned_data["jour"])

    def clean_jour_fin(self):
        return _check_date_range(self.cleaned_data.get("jour_fin"))

    def clean_modifie(self):
        return timeutils.parse_iso_datetime(self.cleaned_data.get("modifie") or "")

    def clean_rdv_vus(self):
        return _ids_from_text(self.cleaned_data.get("rdv_vus"))

    def notify_family(self):
        """Faux seulement si la case « Prévenir la famille » était affichée et a été décochée."""
        if "prevenir" not in self.fields:
            return True
        return bool(self.cleaned_data.get("prevenir")) or self.cleaned_data.get("prevenir_vu") != "1"

    def clean(self):
        cleaned = super().clean()
        day, start = cleaned.get("jour"), cleaned.get("debut")
        if not (day and start):
            return cleaned
        start = _to_minute(start)
        message = clock_change_message(day, start)
        if message:
            self.add_error("debut", message)
            return cleaned
        self.starts_at = timeutils.aware(day, start)
        if self.kind == "booking":
            return cleaned
        end = cleaned.get("fin")
        end_day = day if self.kind == "personal" else cleaned.get("jour_fin")
        if end is None or end_day is None:
            self.starts_at = None
            return cleaned
        end = _to_minute(end)
        message = clock_change_message(end_day, end)
        if message:
            self.add_error("fin", message)
            self.starts_at = None
            return cleaned
        ends_at = timeutils.aware(end_day, end)
        if ends_at.astimezone(dt.timezone.utc) <= self.starts_at.astimezone(dt.timezone.utc):
            self.add_error(
                "fin",
                "La fin doit être après le début, le même jour."
                if self.kind == "personal"
                else "La fin doit être après le début.",
            )
            self.starts_at = None
            return cleaned
        if ends_at.astimezone(dt.timezone.utc) <= timeutils.now():
            self.add_error("jour", "Ce moment est déjà passé\u00a0: choisissez un moment à venir.")
            self.starts_at = None
            return cleaned
        self.ends_at = ends_at
        return cleaned

    def teacher_id(self):
        return int(self.cleaned_data["prof"])

    def shown_key(self):
        """« <professeur>|<AAAA-MM-JJTHH:MM> » (heure de Paris) : ce que la question de confirmation montre."""
        return f"{self.teacher_id()}|{timeutils.to_local(self.starts_at):%Y-%m-%dT%H:%M}"

    def question_seen(self):
        """Vrai si l'agent a vu la question pour exactement ce professeur et ce début (rendez-vous)."""
        return (self.cleaned_data.get("vu") or "") == self.shown_key()


class BookingDurationForm(ErrorSummaryMixin, forms.Form):
    """« Changer la durée » d'un rendez-vous (poignée du bas de la case dans l'agenda, ou bouton du détail).

    Même début, nouvelle heure de fin le même jour (heure de Paris, au quart d'heure). Le service
    (core.services.booking.change_duration) vérifie la durée et le chevauchement sous verrou. `vu` : la fin montrée
    dans la question « Changer la durée du rendez-vous de Léa : 14:00 – 15:00 ? » ; si l'heure envoyée diffère,
    rien ne change et la question est reposée.
    """

    fin = time_field("Nouvelle heure de fin")
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    prevenir = forms.BooleanField(
        label="Prévenir la famille par e-mail",
        required=False,
        initial=True,
        help_text="Décochée : la famille ne reçoit pas d'e-mail. Prévenez-la alors vous-même.",
    )
    prevenir_vu = forms.CharField(required=False, max_length=1, widget=forms.HiddenInput)
    vu = forms.CharField(required=False, max_length=16, widget=forms.HiddenInput)

    ends_at = None

    def __init__(self, *args, booking, **kwargs):
        kwargs.setdefault("auto_id", "duree_%s")
        super().__init__(*args, **kwargs)
        self.booking = booking
        self.fields["fin"].widget.attrs["step"] = "900"

    def clean(self):
        cleaned = super().clean()
        end = cleaned.get("fin")
        if end is None:
            return cleaned
        end = _to_minute(end)
        day = timeutils.to_local(self.booking.starts_at).date()
        message = clock_change_message(day, end)
        if message:
            self.add_error("fin", message)
            return cleaned
        ends_at = timeutils.aware(day, end)
        problem = booking_service.duration_problem(self.booking, ends_at)
        if problem:
            self.add_error("fin", problem)
            return cleaned
        self.ends_at = ends_at
        return cleaned

    def shown_key(self):
        return f"{timeutils.to_local(self.ends_at):%H:%M}"

    def question_seen(self):
        return (self.cleaned_data.get("vu") or "") == self.shown_key()

    def notify_family(self):
        return bool(self.cleaned_data.get("prevenir")) or self.cleaned_data.get("prevenir_vu") != "1"


class SeriesScopeForm(RepeatFieldsMixin, ErrorSummaryMixin, forms.Form):
    """« Appliquer à : seulement cette date / toute la série » (suppression d'une occurrence d'une série)."""

    def __init__(self, *args, count, noun="ce créneau", **kwargs):
        super().__init__(*args, **kwargs)
        self.add_scope_field(count=count, noun=noun)


# ---------------------------------------------------------------------------
# Personnaliser mon agenda (affichage choisi par chaque agent pour lui-même)
# ---------------------------------------------------------------------------

COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
COLOR_ERROR = "Choisissez une couleur dans la palette (ou écrivez-la sous la forme #2c6e49)."


class ColorInput(forms.TextInput):
    """Sélecteur de couleur du navigateur ; un ancien navigateur affiche à la place une zone de texte (#rrggbb)."""

    input_type = "color"


def _color_field(label, help_text=""):
    return forms.CharField(
        label=label,
        required=False,
        max_length=7,
        help_text=help_text,
        widget=ColorInput,
        error_messages={"max_length": COLOR_ERROR},
    )


def _clean_color(value):
    """Couleur « #rrggbb » en minuscules, ou "" si rien n'est saisi ; ValidationError sinon."""
    value = (value or "").strip()
    if not value:
        return ""
    if not COLOR_PATTERN.match(value):
        raise ValidationError(COLOR_ERROR, code="invalid")
    return value.lower()


class AgendaDisplayForm(ErrorSummaryMixin, forms.Form):
    """« Personnaliser mon agenda » : couleurs des cases, informations écrites dans les cases, heures et jours de la
    grille, présentation à l'ouverture. Chaque agent ne règle que son propre affichage (la vue enregistre pour
    request.user, jamais pour un autre compte). Toutes les valeurs sont revérifiées ici : couleurs « #rrggbb »,
    heures entières de 0 à 24 dans le bon ordre, au moins un jour.

    Couleurs : pour un statut de rendez-vous, la couleur proposée (staff.affichage.STATUS_DEFAULTS) est enregistrée
    vide, pour rester « la couleur proposée » ; pour une autre sorte de case, la couleur n'est gardée que si
    « Utiliser ma couleur » est cochée (sinon : apparence d'origine).

    `several_agendas` : faux pour un agent qui ne voit qu'un agenda (professeur limité au sien…). La case « Nom du
    professeur, quand plusieurs agendas sont affichés ensemble » ne lui servirait à rien : elle n'est pas proposée, et
    sa valeur enregistrée n'est pas touchée (values() ne la donne pas).

    Aides des heures de la grille et des informations des cases : un paragraphe commun (HOURS_HELP_ID,
    CONTENT_HELP_ID dans le gabarit), relié aux deux listes d'heures par aria-describedby (avec leur erreur), et au
    groupe des cases à cocher par le <fieldset>.
    """

    HOURS_HELP_ID = "aide-heures"
    CONTENT_HELP_ID = "aide-contenu"
    STATUS_COLORS_HELP_ID = "aide-couleurs-statuts"
    OTHER_COLORS_HELP_ID = "aide-autres-cases"

    booking_colors = forms.ChoiceField(
        label="Couleur des rendez-vous",
        choices=AgendaDisplay.BookingColors.choices,
        widget=forms.RadioSelect,
        error_messages={"required": "Choisissez la couleur des rendez-vous.", "invalid_choice": "Choix inconnu."},
    )
    show_time = forms.BooleanField(label="Heure", required=False)
    show_student = forms.BooleanField(label="Nom de l'élève", required=False)
    show_instrument = forms.BooleanField(label="Instrument", required=False)
    show_status = forms.BooleanField(
        label="Statut du rendez-vous (à venir, venu…)",
        required=False,
        help_text="Non coché\u00a0: une petite icône par statut le remplace, expliquée sous la grille.",
    )
    show_priority = forms.BooleanField(
        label="Mention «\u00a0Prioritaire\u00a0» et réponse à la question", required=False
    )
    show_teacher = forms.BooleanField(
        label="Nom du professeur, quand plusieurs agendas sont affichés ensemble",
        required=False,
        help_text="Non coché : dans la grille, seule la couleur de chaque professeur le distingue, et la vue "
        "« Liste » ne l'écrit pas. Son nom reste dans le détail, dans la bulle au survol et pour les lecteurs "
        "d'écran.",
    )
    show_personal_title = forms.BooleanField(label="Titre d'un créneau personnel", required=False)
    start_hour = forms.TypedChoiceField(
        label="La grille commence à",
        coerce=int,
        choices=[(hour, f"{hour:02d}:00") for hour in range(24)],
        error_messages={"invalid_choice": "Choisissez une heure dans la liste."},
    )
    end_hour = forms.TypedChoiceField(
        label="La grille finit à",
        coerce=int,
        choices=[(hour, f"{hour:02d}:00") for hour in range(1, 24)] + [(24, "minuit")],
        error_messages={"invalid_choice": "Choisissez une heure dans la liste."},
    )
    weekdays = forms.TypedMultipleChoiceField(
        label="Jours affichés",
        coerce=int,
        choices=[(number, name) for number, name in enumerate(timeutils.WEEKDAY_NAMES)],
        widget=forms.CheckboxSelectMultiple,
        help_text="Un jour non coché reste affiché la semaine où il compte un rendez-vous ou un créneau personnel.",
        error_messages={"required": "Cochez au moins un jour.", "invalid_choice": "Choisissez des jours de la liste."},
    )
    default_view = forms.ChoiceField(
        label="Présentation à l'ouverture de l'agenda",
        choices=AgendaDisplay.View.choices,
        widget=forms.RadioSelect,
        help_text="Sur téléphone, la semaine est toujours présentée en liste.",
        error_messages={"required": "Choisissez une présentation.", "invalid_choice": "Choix inconnu."},
    )
    scale = forms.ChoiceField(
        label="Hauteur des heures dans la grille",
        choices=AgendaDisplay.Scale.choices,
        widget=forms.RadioSelect,
        # « Normale, sans agrandissement » (choix du propriétaire du 1er décembre 2026) : la même hauteur toutes les
        # semaines (staff.affichage.AgendaLook.week_scale). L'aide dit quoi choisir, avec les libellés exacts des choix
        # (deux commencent par « Normale »).
        help_text=(
            "«\u00a0Normale, agrandie au doigt les semaines de créneaux courts\u00a0» passe d'elle-même à "
            "«\u00a0Très grande\u00a0», sur un écran tactile seulement, les semaines qui ont des rendez-vous ou des "
            "créneaux de moins de 25\u00a0minutes\u00a0; à la souris, ces rendez-vous courts sont dessinés en "
            "petit, leur détail dans la bulle au survol et au clic. Pour garder la même hauteur toutes les semaines, "
            "choisissez "
            "«\u00a0Normale, sans agrandissement\u00a0». Pour plus de place dans chaque case, choisissez "
            "«\u00a0Grande\u00a0» ou «\u00a0Très grande\u00a0»."
        ),
        error_messages={"required": "Choisissez une hauteur.", "invalid_choice": "Choix inconnu."},
    )
    show_cancelled = forms.BooleanField(label="Afficher les annulations à l'ouverture de l'agenda", required=False)
    # Son à l'arrivée d'un rappel (version 0.6.2) : produit par le navigateur, coupé par défaut.
    reminder_sound = forms.BooleanField(
        label="Jouer un petit son à l'arrivée d'un rappel",
        required=False,
        help_text="Le navigateur ne joue le son qu'après un premier clic ou une première touche dans la page.",
    )

    def __init__(
        self, *args, several_agendas=True, category_list=(), category_colors=None, reminders=True, **kwargs
    ):
        super().__init__(*args, **kwargs)
        if not several_agendas:
            del self.fields["show_teacher"]
        if not reminders:
            # Agent qui ne gère aucun agenda : il ne peut pas choisir de rappel, le son ne lui servirait à rien.
            del self.fields["reminder_sound"]
        # Catégories de l'agenda (version 0.6.0) : pour chacune, « Utiliser ma couleur » et la couleur de l'agent, qui
        # remplace pour lui seul la couleur commune. `category_colors` : ses couleurs déjà choisies {id: couleur}.
        self.category_list = list(category_list)
        category_colors = category_colors or {}
        for category in self.category_list:
            own = valid_color(category_colors.get(category.pk, ""))
            self.fields[f"cat_own_{category.pk}"] = forms.BooleanField(
                label="Utiliser ma couleur", required=False, initial=bool(own)
            )
            self.fields[f"cat_color_{category.pk}"] = _color_field(
                f"Ma couleur pour «\u00a0{category.name}\u00a0»",
                help_text=f"Sans «\u00a0Utiliser ma couleur\u00a0»\u00a0: couleur commune ({category.color}).",
            )
            self.fields[f"cat_color_{category.pk}"].initial = own or valid_color(category.color)
        self._link_hours_help()
        # Une couleur par statut (utilisées seulement avec « Une couleur par statut »).
        for kind in AGENDA_STATUS_KINDS:
            self.fields[f"color_{kind}"] = _color_field(STATUS_LABELS[kind])
        # Autres sortes de cases : case « Utiliser ma couleur » et couleur.
        for kind in AGENDA_OTHER_KINDS:
            self.fields[f"own_{kind}"] = forms.BooleanField(label="Utiliser ma couleur", required=False)
            self.fields[f"color_{kind}"] = _color_field(
                f"Ma couleur pour «\u00a0{OTHER_LABELS[kind]}\u00a0»",
                help_text=f"Sans «\u00a0Utiliser ma couleur\u00a0»\u00a0: apparence d'origine ({ORIGIN_LOOKS[kind]}).",
            )

    @staticmethod
    def initial_from(settings):
        """Valeurs proposées à l'ouverture de la page : les réglages de l'agent (ou ceux d'origine)."""
        initial = {
            name: getattr(settings, name)
            for name in (
                "booking_colors", "show_time", "show_student", "show_instrument", "show_status", "show_priority",
                "show_teacher", "show_personal_title", "start_hour", "end_hour", "default_view", "scale",
                "show_cancelled", "reminder_sound",
            )
        }
        initial["weekdays"] = sorted(settings.weekday_set)
        for kind in AGENDA_STATUS_KINDS:
            initial[f"color_{kind}"] = valid_color(settings.color_of(kind)) or STATUS_DEFAULTS[kind]
        for kind in AGENDA_OTHER_KINDS:
            color = valid_color(settings.color_of(kind))
            initial[f"own_{kind}"] = bool(color)
            initial[f"color_{kind}"] = color or OTHER_SWATCHES[kind]
        return initial

    def _link_hours_help(self):
        """Relie les deux listes d'heures à l'aide commune (et à leur erreur, s'il y en a une) : Django ne relie que
        l'aide propre à un champ (help_text)."""
        errors = self._errors or {}
        for name in ("start_hour", "end_hour"):
            described_by = [self.HOURS_HELP_ID]
            if name in errors:
                described_by.append(f"{self[name].auto_id}_error")
            self.fields[name].widget.attrs["aria-describedby"] = " ".join(described_by)

    def full_clean(self):
        super().full_clean()
        self._link_hours_help()

    def clean(self):
        cleaned = super().clean()
        for kind in AGENDA_STATUS_KINDS:
            name = f"color_{kind}"
            if name in cleaned:
                try:
                    cleaned[name] = _clean_color(cleaned[name])
                except ValidationError as error:
                    self.add_error(name, error)
        self._unused_colors = {}
        for kind in AGENDA_OTHER_KINDS:
            name = f"color_{kind}"
            if name in self.errors:
                continue  # valeur déjà refusée (trop longue…) : une seule erreur sur le champ, la sienne
            if not cleaned.get(f"own_{kind}"):
                # Apparence d'origine : la couleur affichée dans le sélecteur n'est pas gardée. Notée pour
                # unused_other_colors() (la vue prévient l'agent si c'est une couleur qu'il vient de choisir).
                try:
                    self._unused_colors[kind] = _clean_color(cleaned.get(name))
                except ValidationError:
                    pass  # couleur illisible, et non utilisée : rien à garder ni à signaler
                cleaned[name] = ""
                continue
            try:
                cleaned[name] = _clean_color(cleaned.get(name))
            except ValidationError as error:
                self.add_error(name, error)
                continue
            if not cleaned[name]:
                self.add_error(name, "Choisissez votre couleur, ou décochez «\u00a0Utiliser ma couleur\u00a0».")
        self._category_colors = {}
        for category in self.category_list:
            name = f"cat_color_{category.pk}"
            if name in self.errors or not cleaned.get(f"cat_own_{category.pk}"):
                continue
            try:
                color = _clean_color(cleaned.get(name))
            except ValidationError as error:
                self.add_error(name, error)
                continue
            if not color:
                self.add_error(name, "Choisissez votre couleur, ou décochez «\u00a0Utiliser ma couleur\u00a0».")
                continue
            self._category_colors[category.pk] = color
        start, end = cleaned.get("start_hour"), cleaned.get("end_hour")
        if start is not None and end is not None and end <= start:
            self.add_error("end_hour", "L'heure de fin de la grille doit être après son heure de début.")
        return cleaned

    def category_colors(self):
        """{id de catégorie: couleur} gardées pour l'agent (« Utiliser ma couleur » cochée). Après is_valid()."""
        return dict(getattr(self, "_category_colors", {}))

    def category_groups(self):
        """[(catégorie, case « Utiliser ma couleur », couleur)] pour le gabarit."""
        return [
            (category, self[f"cat_own_{category.pk}"], self[f"cat_color_{category.pk}"])
            for category in self.category_list
        ]

    def values(self):
        """Champs de core.models.AgendaDisplay à enregistrer (après is_valid())."""
        data = self.cleaned_data
        values = {
            name: data[name]
            for name in (
                "booking_colors", "show_time", "show_student", "show_instrument", "show_status", "show_priority",
                "show_teacher", "show_personal_title", "start_hour", "end_hour", "default_view", "scale",
                "show_cancelled", "reminder_sound",
            )
            if name in self.fields  # « Nom du professeur » non proposé : la valeur enregistrée reste
        }
        values["weekdays"] = "".join(str(day) for day in sorted(set(data["weekdays"])))
        for kind in AGENDA_STATUS_KINDS:
            color = data.get(f"color_{kind}", "")
            values[f"color_{kind}"] = "" if color == STATUS_DEFAULTS[kind] else color
        for kind in AGENDA_OTHER_KINDS:
            values[f"color_{kind}"] = data.get(f"color_{kind}", "")
        return values

    def unseen_status_colors(self, previous):
        """Vrai si l'agent vient de changer une couleur de statut tout en gardant « La couleur de chaque professeur » :
        ces couleurs sont enregistrées mais ne se voient pas dans l'agenda (la vue le lui dit). `previous` : ses
        réglages avant l'enregistrement (None : affichage d'origine). Après is_valid()."""
        values = self.values()
        if values["booking_colors"] != AgendaDisplay.BookingColors.TEACHER:
            return False
        before = {kind: valid_color(previous.color_of(kind)) if previous else "" for kind in AGENDA_STATUS_KINDS}
        return any(values[f"color_{kind}"] != before[kind] for kind in AGENDA_STATUS_KINDS)

    def unused_other_colors(self, previous):
        """Libellés des autres sortes de case (créneau libre, heures fermées…) pour lesquelles l'agent vient de choisir
        une couleur sans cocher «\u00a0Utiliser ma couleur\u00a0» : cette couleur n'est pas gardée (la case garde son
        apparence d'origine), et la vue le lui dit. Le script de la page coche la case dès qu'une couleur est choisie :
        ce cas n'arrive que sans script, ou si l'agent l'a décochée ensuite.

        « Vient de choisir » : la couleur envoyée n'est pas celle que la page montrait (couleur enregistrée, ou couleur
        proposée OTHER_SWATCHES) ; décocher «\u00a0Utiliser ma couleur\u00a0» sans toucher à la couleur est un retour
        voulu à l'apparence d'origine, sans message. `previous` : réglages avant l'enregistrement (None : origine).
        Après is_valid()."""
        unused = []
        for kind in AGENDA_OTHER_KINDS:
            color = getattr(self, "_unused_colors", {}).get(kind)
            if not color:
                continue
            shown = (valid_color(previous.color_of(kind)) if previous else "") or OTHER_SWATCHES[kind]
            if color != shown:
                unused.append(OTHER_LABELS[kind])
        return unused

    def color_fields(self, kinds):
        return [self[f"color_{kind}"] for kind in kinds]


# ---------------------------------------------------------------------------
# Catégories de l'agenda et page « Catégorie, couleur et rappel » d'un élément (version 0.6.0)
# ---------------------------------------------------------------------------

COMMON_CHOICE = "commune"


class CategoryForm(ErrorSummaryMixin, forms.Form):
    """Créer, renommer ou recolorer une catégorie. `owners` : [(valeur, libellé)] des agendas où l'agent peut créer
    une catégorie (« commune » pour un administrateur, puis les professeurs qu'il gère) ; vide à la modification
    (l'agenda d'une catégorie ne change pas)."""

    name = OneLineField(
        label="Nom",
        max_length=40,
        allow_formula_start=True,
        help_text="Court, par exemple « Réunion », « Examen blanc » ou « Concert ».",
        error_messages={
            "required": "Indiquez le nom de la catégorie.",
            "max_length": "Le nom est limité à 40 caractères.",
        },
        widget=forms.TextInput(attrs={"maxlength": 40, "autocomplete": "off"}),
    )
    color = forms.CharField(
        label="Couleur",
        max_length=7,
        widget=ColorInput,
        help_text="La même pour tous les agents. Chacun peut la changer pour lui seul dans « Personnaliser "
        "mon agenda ». Le texte des cases s'écrit de lui-même en blanc ou en foncé, pour rester lisible.",
        error_messages={"required": "Choisissez une couleur.", "max_length": COLOR_ERROR},
    )
    owner = forms.ChoiceField(
        label="Pour quel agenda ?",
        error_messages={
            "required": "Choisissez l'agenda qui reçoit cette catégorie.",
            "invalid_choice": "Vous ne pouvez pas créer de catégorie pour cet agenda.",
        },
    )

    def __init__(self, *args, owners=(), **kwargs):
        super().__init__(*args, **kwargs)
        owners = list(owners)
        if owners:
            self.fields["owner"].choices = [("", "Choisir un agenda")] + owners if len(owners) > 1 else owners
        else:
            del self.fields["owner"]

    def clean_color(self):
        color = _clean_color(self.cleaned_data.get("color"))
        if not color:
            raise ValidationError("Choisissez une couleur.")
        return color

    def owner_teacher_id(self):
        """Professeur choisi (None : catégorie commune). Après is_valid()."""
        value = self.cleaned_data.get("owner", "")
        return None if value == COMMON_CHOICE else int(value)


class ItemLookForm(ItemLookFieldsMixin, ErrorSummaryMixin, forms.Form):
    """Page « Catégorie, couleur et rappel » d'un élément de l'agenda (rendez-vous, créneau personnel, ouverture,
    fermeture). `category_list` : catégories proposées pour l'agenda de l'élément ; `base_name` : sa catégorie de
    base ; `teacher_id` : son professeur (la catégorie choisie doit lui convenir)."""

    def __init__(self, *args, category_list, base_name, teacher_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.teacher_id = teacher_id
        self.add_look_fields(category_list=category_list, base_name=base_name)

    def clean(self):
        cleaned = super().clean()
        self.clean_look(cleaned, self.teacher_id)
        return cleaned
