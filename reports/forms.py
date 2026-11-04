"""Formulaires du module « rapports » : sélecteur de période, générateur, enregistrement.

Tous les formulaires de consultation sont envoyés en GET (l'adresse contient les choix : on peut la
mettre en favori ou la partager, et rien n'est modifié). Seul l'enregistrement d'un rapport est un POST.
Chaque champ est relié à son aide et à son message d'erreur par aria-describedby ; les erreurs sont
résumées en tête de page (reports/_error_summary.html).
"""

import datetime as dt
import json

from django import forms
from django.core.validators import MaxValueValidator, MinValueValidator

from core.models import Booking, Instrument, SavedReport, SchoolClass, Teacher
from reports import builder, dimensions, periods
from reports.standard import GROUPINGS

DATE_WIDGET = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
# Dates plausibles seulement : une année absurde (ex. 9999) ferait échouer les calculs de jours.
DATE_LIMITS = [
    MinValueValidator(dt.date(2000, 1, 1), message="Choisissez une date à partir de l'année 2000."),
    MaxValueValidator(dt.date(2100, 12, 31), message="Choisissez une date avant l'année 2101."),
]

# Correspondance entre les rubriques de la configuration (reports/builder.py) et les champs du formulaire.
CONFIG_TO_FIELD = {
    "dimensions": "dim2",
    "measure": "mesure",
    "period": "au",
    "statuses": "statuts",
    "sort": "tri",
}


class AccessibleFormMixin:
    """Relie chaque champ à son aide (`aide-…`) et à son erreur (`erreur-…`), et prépare le résumé d'erreurs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._link_fields()

    def full_clean(self):
        super().full_clean()
        self._link_fields()

    def add_error(self, field, error):
        super().add_error(field, error)
        self._link_fields()

    def _link_fields(self):
        errors = self._errors or {}
        for name, field in self.fields.items():
            if field.widget.use_fieldset:
                continue  # groupes de cases : le <fieldset> du gabarit porte le lien
            html_name = self.add_prefix(name)
            described_by = []
            if field.help_text:
                described_by.append(f"aide-{html_name}")
            if name in errors:
                described_by.append(f"erreur-{html_name}")
                field.widget.attrs["aria-invalid"] = "true"
            else:
                field.widget.attrs.pop("aria-invalid", None)
            if described_by:
                field.widget.attrs["aria-describedby"] = " ".join(described_by)
            else:
                field.widget.attrs.pop("aria-describedby", None)

    def error_list(self):
        """[(identifiant du champ, libellé, message), …] pour le résumé d'erreurs ; champ vide = erreur générale."""
        entries = []
        for name, messages in self.errors.items():
            for message in messages:
                if name in self.fields:
                    entries.append((self[name].auto_id, self.fields[name].label, message))
                else:
                    entries.append(("", "", message))
        return entries


def visible_teacher_choices(teacher_ids):
    """Professeurs du périmètre, sous la forme (identifiant en texte, nom)."""
    teachers = Teacher.objects.filter(id__in=teacher_ids)
    return [(str(t.id), t.display_name if t.active else f"{t.display_name} (inactif)") for t in teachers]


# ---------------------------------------------------------------------------
# Sélecteur de période et de professeur (rapports standard)
# ---------------------------------------------------------------------------


MAX_DAYS_BY_DAY = 366  # au-delà, un tableau « par jour » serait trop long à lire
CUSTOM_DATES_HELP = "Utilisé seulement avec «\u00a0Dates précises\u00a0»."


class PeriodForm(AccessibleFormMixin, forms.Form):
    """Période, professeur et (pour le rapport par période) regroupement. Tout est facultatif : valeurs par défaut."""

    du = forms.DateField(
        label="Du", required=False, widget=DATE_WIDGET, validators=DATE_LIMITS, help_text="Au format JJ/MM/AAAA."
    )
    au = forms.DateField(
        label="Au", required=False, widget=DATE_WIDGET, validators=DATE_LIMITS, help_text="Au format JJ/MM/AAAA."
    )
    prof = forms.ChoiceField(label="Professeur", required=False)
    par = forms.ChoiceField(label="Regroupement", required=False, choices=GROUPINGS)

    def __init__(self, data, *, teacher_ids, today, with_grouping=False, max_days=None):
        self.teacher_ids = frozenset(teacher_ids)
        self.today = today
        self.max_days = max_days
        first, last = periods.default_range(today)
        # Valeurs par défaut quand l'adresse ne précise rien : les 30 derniers jours, tous les professeurs.
        filled = data.copy()
        if not filled.get("du"):
            filled["du"] = first.isoformat()
        if not filled.get("au"):
            filled["au"] = last.isoformat()
        super().__init__(filled)
        choices = [("", "Tous les professeurs de mon périmètre")] + visible_teacher_choices(self.teacher_ids)
        self.fields["prof"].choices = choices
        if with_grouping:
            self.fields["par"].choices = GROUPINGS
        else:
            del self.fields["par"]
        self._link_fields()

    def clean(self):
        cleaned = super().clean()
        first, last = cleaned.get("du"), cleaned.get("au")
        if first and last:
            if first > last:
                self.add_error("au", "La date de fin doit être postérieure ou égale à la date de début.")
            elif self.max_days and (last - first).days + 1 > self.max_days:
                self.add_error("au", f"Pour ce rapport, la période ne peut pas dépasser {self.max_days} jours.")
            elif cleaned.get("par") == "day" and (last - first).days + 1 > MAX_DAYS_BY_DAY:
                self.add_error(
                    "par", f"Pour un regroupement par jour, la période ne peut pas dépasser {MAX_DAYS_BY_DAY} jours."
                )
        return cleaned

    def selected_teacher_ids(self):
        """Professeurs retenus : celui qui est choisi, sinon tout le périmètre. Jamais plus que le périmètre."""
        chosen = self.cleaned_data.get("prof")
        if chosen:
            return frozenset({int(chosen)}) & self.teacher_ids
        return self.teacher_ids

    def grouping(self):
        """Regroupement du rapport par période : choix explicite, sinon selon la durée de la période."""
        chosen = self.cleaned_data.get("par")
        if chosen:
            return chosen
        days = (self.cleaned_data["au"] - self.cleaned_data["du"]).days + 1
        if days <= 62:
            return "day"
        return "week" if days <= 250 else "month"

    def query_string(self):
        """Paramètres à conserver dans les liens d'un rapport à l'autre."""
        params = {"du": self.cleaned_data["du"].isoformat(), "au": self.cleaned_data["au"].isoformat()}
        if self.cleaned_data.get("prof"):
            params["prof"] = self.cleaned_data["prof"]
        return params


# ---------------------------------------------------------------------------
# Générateur de rapports
# ---------------------------------------------------------------------------


def _text_choices(values):
    return [(value, value) for value in values]


class BuilderForm(AccessibleFormMixin, forms.Form):
    """Choix du générateur. Les listes de choix sont celles de la liste blanche et du périmètre de l'agent."""

    dim1 = forms.ChoiceField(label="Premier regroupement", choices=[])
    dim2 = forms.ChoiceField(label="Second regroupement", required=False, choices=[])
    mesure = forms.ChoiceField(label="Mesure", choices=list(builder.MEASURES.items()))
    periode = forms.ChoiceField(label="Période", choices=builder.PERIOD_CHOICES)
    du = forms.DateField(
        label="Du (dates précises)",
        required=False,
        widget=DATE_WIDGET,
        validators=DATE_LIMITS,
        help_text=CUSTOM_DATES_HELP,
    )
    au = forms.DateField(
        label="Au (dates précises)",
        required=False,
        widget=DATE_WIDGET,
        validators=DATE_LIMITS,
        help_text=CUSTOM_DATES_HELP,
    )
    profs = forms.MultipleChoiceField(
        label="Professeurs", required=False, widget=forms.CheckboxSelectMultiple,
        help_text="Sans choix, tous les professeurs de votre périmètre sont inclus.",
    )
    instruments = forms.MultipleChoiceField(
        label="Instruments",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Sans choix\u00a0: tous les instruments.",
    )
    classes = forms.MultipleChoiceField(
        label="Classes",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Sans choix\u00a0: toutes les classes.",
    )
    statuts = forms.MultipleChoiceField(
        label="Statuts",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        choices=builder.STATUS_CHOICES,
        help_text="Sans choix\u00a0: tous les statuts sauf «\u00a0Annulé\u00a0».",
    )
    tri = forms.ChoiceField(label="Trier par", choices=list(builder.SORTS.items()))
    sens = forms.ChoiceField(label="Ordre", choices=list(builder.DIRECTIONS.items()))

    # Noms de champs de l'adresse : permet de savoir si l'adresse contient un choix du générateur.
    PARAMETERS = (
        "dim1", "dim2", "mesure", "periode", "du", "au", "profs", "instruments", "classes", "statuts", "tri", "sens"
    )

    def __init__(self, data=None, *, teacher_ids, initial=None):
        super().__init__(data, initial=initial)
        self.teacher_ids = frozenset(teacher_ids)
        self.config = None
        self.fields["dim1"].choices = [(key, d.label) for key, d in builder.DIMENSIONS.items()]
        self.fields["dim2"].choices = [("", "Aucun")] + self.fields["dim1"].choices
        self.fields["profs"].choices = visible_teacher_choices(self.teacher_ids)
        instruments, classes = self._known_texts()
        self.fields["instruments"].choices = _text_choices(instruments)
        self.fields["classes"].choices = _text_choices(classes)

    def _known_texts(self):
        """Instruments et classes proposés : ceux des listes paramétrables et ceux déjà utilisés dans le périmètre."""
        used = Booking.objects.filter(teacher_id__in=self.teacher_ids).order_by()
        instruments = set(Instrument.objects.values_list("name", flat=True))
        instruments |= set(used.values_list("instrument", flat=True).distinct())
        classes = set(SchoolClass.objects.values_list("name", flat=True))
        classes |= set(used.values_list("class_name", flat=True).distinct())
        return (
            sorted((i for i in instruments if i), key=dimensions.collation_key),
            sorted((c for c in classes if c), key=dimensions.collation_key),
        )

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        dimensions = [cleaned["dim1"]] + ([cleaned["dim2"]] if cleaned.get("dim2") else [])
        if cleaned["periode"] == "custom":
            if not cleaned.get("du") or not cleaned.get("au"):
                self.add_error("au", "Indiquez la date de début et la date de fin.")
                return cleaned
            period = {"preset": "custom", "from": cleaned["du"].isoformat(), "to": cleaned["au"].isoformat()}
        else:
            period = {"preset": cleaned["periode"]}
        raw = {
            "version": builder.VERSION,
            "dimensions": dimensions,
            "measure": cleaned["mesure"],
            "period": period,
            "filters": {
                "teachers": [int(value) for value in cleaned["profs"]],
                "instruments": list(cleaned["instruments"]),
                "classes": list(cleaned["classes"]),
                "statuses": list(cleaned["statuts"]),
            },
            "sort": cleaned["tri"],
            "direction": cleaned["sens"],
        }
        try:
            self.config = builder.validate_config(raw)
        except builder.ConfigError as error:
            self.add_error(CONFIG_TO_FIELD.get(error.field), error.message)
        return cleaned


def config_to_data(config):
    """Configuration validée -> valeurs des champs du formulaire (pour préremplir ou fabriquer une adresse)."""
    period = config["period"]
    data = {
        "dim1": config["dimensions"][0],
        "dim2": config["dimensions"][1] if len(config["dimensions"]) > 1 else "",
        "mesure": config["measure"],
        "periode": period["preset"],
        "du": period.get("from", ""),
        "au": period.get("to", ""),
        "profs": [str(i) for i in config["filters"]["teachers"]],
        "instruments": list(config["filters"]["instruments"]),
        "classes": list(config["filters"]["classes"]),
        "statuts": list(config["filters"]["statuses"]),
        "tri": config["sort"],
        "sens": config["direction"],
    }
    return data


def default_builder_data():
    return config_to_data(builder.DEFAULT_CONFIG)


# ---------------------------------------------------------------------------
# Enregistrement d'un rapport
# ---------------------------------------------------------------------------

MAX_CONFIG_BYTES = 20_000
MAX_SAVED_PER_USER = 100


class SaveReportForm(AccessibleFormMixin, forms.Form):
    name = forms.CharField(label="Nom du rapport", max_length=120)
    shared = forms.BooleanField(
        label="Partager avec les autres agents habilités",
        required=False,
        help_text=(
            "Les administrateurs et les gestionnaires pourront ouvrir ce rapport. "
            "Chacun voit les chiffres de son propre périmètre."
        ),
    )
    config_json = forms.CharField(widget=forms.HiddenInput, max_length=MAX_CONFIG_BYTES)

    def __init__(self, *args, owner, report=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.report = report  # rapport en cours de modification, ou None pour une création

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name or any(ord(char) < 32 for char in name):
            raise forms.ValidationError("Indiquez un nom sans caractère de commande.")
        others = SavedReport.objects.filter(owner=self.owner, name__iexact=name)
        if self.report is not None:
            others = others.exclude(pk=self.report.pk)
        if others.exists():
            raise forms.ValidationError("Vous avez déjà un rapport portant ce nom.")
        return name

    def clean_config_json(self):
        try:
            config = builder.validate_config(json.loads(self.cleaned_data["config_json"]))
        except (ValueError, RecursionError):
            # JSON illisible (JSONDecodeError) ou configuration refusée (ConfigError) : ce sont deux ValueError.
            raise forms.ValidationError(
                "La configuration du rapport est invalide\u00a0: relancez l'aperçu avant d'enregistrer."
            ) from None
        return config

    def clean(self):
        cleaned = super().clean()
        if self.report is None and SavedReport.objects.filter(owner=self.owner).count() >= MAX_SAVED_PER_USER:
            raise forms.ValidationError(f"Vous avez atteint la limite de {MAX_SAVED_PER_USER} rapports enregistrés.")
        return cleaned


# ---------------------------------------------------------------------------
# Export complet des données (administrateur)
# ---------------------------------------------------------------------------


class ExportForm(AccessibleFormMixin, forms.Form):
    format = forms.ChoiceField(
        label="Format du fichier",
        choices=[
            ("json", "Un fichier JSON complet (toutes les données, lisible par un autre logiciel)"),
            ("csv", "Des fichiers CSV dans une archive ZIP (un fichier par type de données, pour un tableur)"),
        ],
        widget=forms.RadioSelect,
    )
    # Code de l'application d'authentification : demandé seulement si la dernière double authentification date de plus
    # de 5 minutes (accounts/recent_proof.py), comme pour l'extrait des données d'une famille.
    code = forms.CharField(
        label="Code de double authentification",
        max_length=10,
        help_text=(
            "Votre dernière vérification date de plus de 5\u00a0minutes\u00a0: saisissez les 6 chiffres affichés "
            "par votre application d'authentification."
        ),
        error_messages={"required": "Saisissez le code à 6 chiffres affiché par votre application d'authentification."},
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "spellcheck": "false"}),
    )

    def __init__(self, *args, needs_code=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not needs_code:
            del self.fields["code"]
        self._link_fields()
