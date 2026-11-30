"""Formulaires de la gestion des disponibilités (EF-14, EF-15).

Principes :
- chaque formulaire valide TOUTES ses données côté serveur (le navigateur n'est jamais cru sur parole) ;
- les dates et les heures sont saisies dans des champs séparés (plus accessibles qu'un champ
  « date et heure ») et toujours comprises comme des heures de Paris : la conversion en datetime
  avec fuseau passe uniquement par `core.timeutils.aware` et `core.timeutils.day_bounds` ;
- chaque champ est relié à son aide et à son message d'erreur par `aria-describedby`.
"""

import datetime as dt

from django import forms

from core import timeutils
from core.forms import SCOPE_SERIES, AccessibleFormMixin, ItemLookFieldsMixin, RepeatFieldsMixin
from core.models import AvailabilityException, WeeklyAvailability
from core.services import availability, categories, openings, series
from core.services import priority as priority_rules

NBSP = "\u00a0"

# Formats acceptés : le format du navigateur (<input type="date"> envoie AAAA-MM-JJ), et la saisie
# à la main (jj/mm/aaaa) pour les navigateurs qui n'ont pas de sélecteur de date.
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y"]
TIME_FORMATS = ["%H:%M", "%H:%M:%S", "%Hh%M", "%Hh"]

# Une date plus éloignée que cela est presque sûrement une faute de frappe (2062 au lieu de 2026).
MAX_YEARS_AHEAD = 5

# Limites de la durée d'un rendez-vous (les mêmes que celles du modèle Teacher).
MIN_DURATION = 5
MAX_DURATION = 240


# ---------------------------------------------------------------------------
# Petites fonctions de calcul et de présentation
# ---------------------------------------------------------------------------


def to_utc(value):
    """Datetime avec fuseau → UTC.

    Deux datetimes qui portent le MÊME objet de fuseau (ici « Paris ») se comparent selon leur
    heure affichée, sans tenir compte du changement d'heure. En passant par UTC, on compare des
    instants réels : c'est ce que fait la base de données.
    """
    return value.astimezone(dt.timezone.utc)


def minutes_between(start_time, end_time):
    """Nombre de minutes entre deux heures d'une même journée."""
    return (end_time.hour * 60 + end_time.minute) - (start_time.hour * 60 + start_time.minute)


def format_minutes(total):
    """« 45 min », « 2 h », « 2 h 10 » (espaces insécables)."""
    hours, minutes = divmod(total, 60)
    if not hours:
        return f"{minutes}{NBSP}min"
    if not minutes:
        return f"{hours}{NBSP}h"
    return f"{hours}{NBSP}h{NBSP}{minutes:02d}"


def plural(count, singular, plural_form):
    """« 1 rendez-vous », « 3 rendez-vous » : accord d'un mot avec un nombre."""
    return f"{count}{NBSP}{singular if count < 2 else plural_form}"


def range_warning(total_minutes, duration):
    """Avertissement (texte) si une plage ne se découpe pas exactement en rendez-vous, sinon « ».

    Les créneaux sont des rendez-vous consécutifs de `duration` minutes à partir du début de la
    plage : le reste de la division est perdu (jamais proposé aux familles).
    """
    if total_minutes < duration:
        return (
            f"Cette plage dure {format_minutes(total_minutes)}, soit moins qu'un rendez-vous "
            f"({duration}{NBSP}minutes){NBSP}: aucun créneau ne sera proposé."
        )
    lost = total_minutes % duration
    if lost:
        return (
            f"Cette plage dure {format_minutes(total_minutes)}, ce qui n'est pas un multiple de la durée d'un "
            f"rendez-vous ({duration}{NBSP}minutes){NBSP}: les {plural(lost, 'dernière minute', 'dernières minutes')} "
            "ne seront jamais proposées."
        )
    return ""


def grid_sentence(problem, day_text=""):
    """« Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 14:00. »

    `problem` : core.services.availability.Misalignment. `day_text` (« mardi 15 décembre 2026 ») nomme le jour quand ce
    n'est pas celui que l'agent a saisi (une autre date d'une ouverture répétée).
    """
    grid = f"découpés toutes les {problem.duration}{NBSP}minutes à partir de {problem.grid_start_label}"
    if day_text:
        return f"Le {day_text}, les rendez-vous sont {grid}."
    return f"Les rendez-vous de ce jour-là sont {grid}."


def grid_warning(problem):
    """Avertissement d'une ouverture déjà enregistrée qui ne tombe pas sur le découpage de sa journée (liste de la
    page « Disponibilités »)."""
    text = f"{grid_sentence(problem)} Modifiez cette ouverture pour qu'elle commence et finisse sur ce découpage"
    if problem.proposed_label:
        return f"{text}{NBSP}: nous proposons {problem.proposed_label}."
    return f"{text}."


def _periods_overlap(from_a, until_a, from_b, until_b):
    """Deux périodes de validité se recoupent-elles ? Une borne absente (None) veut dire « sans limite »."""
    a_starts_before_b_ends = until_b is None or from_a is None or from_a <= until_b
    b_starts_before_a_ends = until_a is None or from_b is None or from_b <= until_a
    return a_starts_before_b_ends and b_starts_before_a_ends


def _single_line(text):
    """Un motif tient sur une ligne : les retours à la ligne et espaces multiples deviennent un espace."""
    return " ".join((text or "").split())


# Accessibilité des formulaires : core.forms.AccessibleFormMixin (une seule copie, importée plus haut et toujours
# importable d'ici).


def date_field(label, required=True, help_text=""):
    return forms.DateField(
        label=label,
        required=required,
        help_text=help_text,
        input_formats=DATE_FORMATS,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        error_messages={
            "required": f"Indiquez {'la' if label.lower().startswith('date') else 'une'} {label.lower()}.",
            "invalid": "Cette date n'est pas valide. Exemple\u00a0: 15/10/2026.",
        },
    )


def time_field(label, required=True, help_text=""):
    return forms.TimeField(
        label=label,
        required=required,
        help_text=help_text,
        input_formats=TIME_FORMATS,
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
        error_messages={
            "required": "Indiquez une heure.",
            "invalid": "Cette heure n'est pas valide. Exemple\u00a0: 14:30.",
        },
    )


def reason_field(help_text):
    return forms.CharField(
        label="Motif",
        required=False,
        max_length=200,
        help_text=help_text,
        widget=forms.TextInput(attrs={"maxlength": 200, "autocomplete": "off"}),
        error_messages={"max_length": "Le motif est limité à 200 caractères."},
    )


def check_not_too_far(form, field_name, day):
    """Refuse une date plus éloignée que MAX_YEARS_AHEAD ans (probable faute de frappe)."""
    limit = timeutils.local_today() + dt.timedelta(days=365 * MAX_YEARS_AHEAD)
    if day > limit:
        form.add_error(field_name, f"Cette date est trop éloignée (au plus {MAX_YEARS_AHEAD}{NBSP}ans à l'avance).")
        return False
    return True


# ---------------------------------------------------------------------------
# Horaires hebdomadaires récurrents
# ---------------------------------------------------------------------------


class WeeklyAvailabilityForm(AccessibleFormMixin, forms.ModelForm):
    """Ajout ou modification d'une plage hebdomadaire d'un professeur.

    Le professeur ne vient JAMAIS du formulaire : la vue le donne (après avoir vérifié les droits).
    """

    weekday = forms.TypedChoiceField(
        label="Jour de la semaine",
        choices=WeeklyAvailability.WEEKDAYS,
        coerce=int,
        error_messages={
            "required": "Choisissez un jour de la semaine.",
            "invalid_choice": "Choisissez un jour de la semaine dans la liste.",
        },
    )
    start_time = time_field("Heure de début")
    end_time = time_field("Heure de fin", help_text="Une plage ne peut pas dépasser minuit.")
    valid_from = date_field(
        "À partir du", required=False, help_text="Laissez vide pour une plage valable dès maintenant."
    )
    valid_until = date_field(
        "Jusqu'au (inclus)", required=False, help_text="Laissez vide pour une plage sans date de fin."
    )

    class Meta:
        model = WeeklyAvailability
        fields = ["weekday", "start_time", "end_time", "valid_from", "valid_until"]

    def __init__(self, *args, teacher, **kwargs):
        super().__init__(*args, **kwargs)
        self.teacher = teacher
        # Le modèle exige un professeur : on le pose avant la validation, jamais depuis la saisie.
        self.instance.teacher = teacher

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_time"), cleaned.get("end_time")
        valid_from, valid_until = cleaned.get("valid_from"), cleaned.get("valid_until")
        weekday = cleaned.get("weekday")

        ok = True
        if start and end and end <= start:
            if end < start:
                message = (
                    f"La fin ({end:%H:%M}) est avant le début ({start:%H:%M}). "
                    "Une plage ne peut pas passer minuit\u00a0: créez-en une autre pour le jour suivant."
                )
            else:
                message = "La fin doit être après le début."
            self.add_error("end_time", message)
            ok = False
        if valid_from and valid_until and valid_until < valid_from:
            self.add_error("valid_until", "Cette date doit être le même jour que la date de début, ou après.")
            ok = False
        for name in ("valid_from", "valid_until"):
            if cleaned.get(name) and not check_not_too_far(self, name, cleaned[name]):
                ok = False

        if ok and start and end and weekday is not None:
            self._check_overlap(weekday, start, end, valid_from, valid_until)
        return cleaned

    def _check_overlap(self, weekday, start, end, valid_from, valid_until):
        """Refuse une plage qui en chevauche une autre du même jour (aux mêmes dates de validité).

        Deux plages qui se touchent (l'une finit à 14:00, l'autre commence à 14:00) sont acceptées.
        """
        others = WeeklyAvailability.objects.filter(teacher=self.teacher, weekday=weekday)
        if self.instance.pk:
            others = others.exclude(pk=self.instance.pk)
        for other in others:
            if not (start < other.end_time and other.start_time < end):
                continue
            if not _periods_overlap(valid_from, valid_until, other.valid_from, other.valid_until):
                continue
            self.add_error(
                "start_time",
                f"Cette plage chevauche l'horaire du {other.get_weekday_display().lower()} de "
                f"{other.start_time:%H:%M} à {other.end_time:%H:%M}, déjà enregistré. "
                "Modifiez cet horaire existant ou choisissez d'autres heures.",
            )
            return


# ---------------------------------------------------------------------------
# Ouvertures ponctuelles
# ---------------------------------------------------------------------------


# Remplacement d'un rendez-vous « Non » sur une ouverture prioritaire (core/services/priority.py).
REPLACE_WITH_DELAY = "delai"
REPLACE_NEVER = "aucun"


class _ServerChecked:
    """Champ obligatoire seulement selon un autre (case « prioritaire », choix du remplacement).

    Le serveur le vérifie (OpeningForm._clean_priority, avec des messages rédigés) ; le navigateur, lui, ne voit pas
    le lien entre les champs : l'attribut required ferait annoncer « obligatoire » par les lecteurs d'écran (et
    bloquerait l'envoi sans l'attribut novalidate du formulaire) pour un champ sans objet. Il n'est donc jamais écrit.
    """

    def use_required_attribute(self, initial):
        return False


class ServerCheckedTextInput(_ServerChecked, forms.TextInput):
    pass


class ServerCheckedNumberInput(_ServerChecked, forms.NumberInput):
    pass


class ServerCheckedRadioSelect(_ServerChecked, forms.RadioSelect):
    pass


class OpeningForm(RepeatFieldsMixin, ItemLookFieldsMixin, AccessibleFormMixin, forms.Form):
    """Ouverture ponctuelle : un jour précis, de telle heure à telle heure ; éventuellement « prioritaire ».

    Ouverture prioritaire (demande du propriétaire) : ses créneaux restent proposés à tous, avec une autre présentation
    et une question à la famille. Le professeur (ou un gestionnaire) choisit, pour CETTE ouverture, jusqu'à quand un
    élève prioritaire peut prendre la place d'un élève qui a répondu « Non » : N heures avant chaque rendez-vous
    (pré-rempli avec le réglage de l'administrateur), ou pas de remplacement.
    """

    date = date_field("Date")
    start_time = time_field("Heure de début")
    end_time = time_field("Heure de fin")
    reason = reason_field("Pour vous repérer dans la liste (200 caractères au plus).")
    priority = forms.BooleanField(
        label="Proposer ces créneaux en priorité",
        required=False,
        help_text=(
            "Les créneaux restent proposés à tous les élèves, avec une autre couleur et la mention « Prioritaire ». "
            "En réservant, la famille répond à une question (par exemple : l'élève prépare-t-il un examen ?)."
        ),
    )
    priority_reason = forms.CharField(
        label="Proposés en priorité aux",
        required=False,
        max_length=120,
        help_text=(
            "Complète la phrase « Ce créneau est proposé en priorité aux… », vue par les familles. Par "
            f"exemple : {priority_rules.DEFAULT_REASON}."
        ),
        widget=ServerCheckedTextInput(attrs={"maxlength": 120, "autocomplete": "off"}),
        error_messages={
            "max_length": "Ce texte est limité à 120 caractères.",
            "required": "Indiquez à qui ces créneaux sont proposés en priorité.",
        },
    )
    replacement = forms.ChoiceField(
        label="Un élève prioritaire peut-il prendre la place d'un élève qui a répondu « Non » ?",
        required=False,
        choices=[
            (REPLACE_WITH_DELAY, "Remplacement possible, jusqu'au délai indiqué ci-dessous"),
            (REPLACE_NEVER, "Pas de remplacement"),
        ],
        widget=ServerCheckedRadioSelect,
        error_messages={"required": "Choisissez si un élève prioritaire peut prendre la place d'un autre."},
        help_text=(
            "La famille qui répond « Non » en est prévenue avant de réserver, avec la date et l'heure "
            "limites. Si sa place est prise, elle reçoit un e-mail pour choisir un autre créneau."
        ),
    )
    replace_hours = forms.IntegerField(
        label="Remplacement possible jusqu'à (heures avant le rendez-vous)",
        required=False,
        min_value=1,
        max_value=720,
        widget=ServerCheckedNumberInput,
        help_text=(
            "Par exemple 48 : un rendez-vous du jeudi à 14:00 peut être remplacé jusqu'au mardi à 14:00. "
            "Au-delà, plus de remplacement."
        ),
        error_messages={
            "min_value": "Indiquez au moins 1 heure.",
            "max_value": "Indiquez 720 heures (30 jours) au plus.",
            "invalid": "Indiquez un nombre d'heures, par exemple 48.",
            "required": "Indiquez le délai en heures, par exemple 48.",
        },
    )

    starts_at = None
    ends_at = None

    def __init__(self, *args, teacher=None, adding=False, series_count=0, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Ouverture modifiée (None à l'ajout) : mise à part quand on vérifie le découpage de sa journée.
        self.instance = instance
        # Répéter chaque semaine (à l'ajout) ; « Seulement cette ouverture / Toute la série » (modification d'une
        # occurrence d'une série : `series_count` dates à venir). Version 0.6.0.
        if adding:
            self.add_repeat_fields()
        elif series_count:
            self.add_scope_field(count=series_count, noun="cette ouverture")
        # Catégorie, couleur propre et rappel dans l'agenda (version 0.6.0) : catégories communes et celles de l'agenda
        # de ce professeur. Sans professeur (anciens appels), pas de ces champs.
        self.teacher = teacher
        if teacher is not None:
            self.add_look_fields(
                category_list=categories.for_teacher(teacher.pk), base_name=categories.BASE_NAMES[categories.OPENING]
            )
            self._link_fields()
        # Les réglages d'une ouverture prioritaire ne sont obligatoires que si la case est cochée (et le délai, que si
        # le remplacement est possible). Page affichée (formulaire non envoyé) : ils sont présentés comme obligatoires,
        # sans la mention « facultatif » qui tromperait l'agent, mais sans l'attribut required (ServerChecked…).
        if self.is_bound:
            checked = bool(self.data.get("priority"))
            self.fields["priority_reason"].required = checked
            self.fields["replacement"].required = checked
            self.fields["replace_hours"].required = checked and self.data.get("replacement") == REPLACE_WITH_DELAY
        else:
            for name in ("priority_reason", "replacement", "replace_hours"):
                self.fields[name].required = True

    @classmethod
    def initial_for(cls, site_settings, instance=None):
        """Valeurs proposées : celles de l'ouverture modifiée, sinon le motif et le délai par défaut."""
        if instance is None:
            return {
                "priority_reason": priority_rules.DEFAULT_REASON,
                "replacement": REPLACE_WITH_DELAY,
                "replace_hours": site_settings.priority_replace_hours,
                **cls.look_initial(),
            }
        local_start, local_end = timeutils.to_local(instance.starts_at), timeutils.to_local(instance.ends_at)
        return {
            "date": local_start.date(),
            "start_time": local_start.time(),
            "end_time": local_end.time(),
            "reason": instance.reason,
            "priority": instance.priority,
            "priority_reason": instance.priority_reason or priority_rules.DEFAULT_REASON,
            "replacement": (
                REPLACE_NEVER if instance.priority and instance.replace_hours is None else REPLACE_WITH_DELAY
            ),
            "replace_hours": instance.replace_hours or site_settings.priority_replace_hours,
            **cls.look_initial(instance),
        }

    def clean_reason(self):
        return _single_line(self.cleaned_data.get("reason"))

    def clean_priority_reason(self):
        return _single_line(self.cleaned_data.get("priority_reason"))

    def priority_values(self):
        """(priority, priority_reason, replace_hours) à enregistrer sur l'ouverture (formulaire valide)."""
        data = self.cleaned_data
        if not data.get("priority"):
            return False, "", None
        hours = data.get("replace_hours") if data.get("replacement") == REPLACE_WITH_DELAY else None
        return True, data.get("priority_reason") or priority_rules.DEFAULT_REASON, hours

    def _clean_priority(self, cleaned):
        if not cleaned.get("priority"):
            return
        if not cleaned.get("priority_reason") and "priority_reason" not in self.errors:
            self.add_error("priority_reason", "Indiquez à qui ces créneaux sont proposés en priorité.")
        replacement = cleaned.get("replacement")
        if replacement not in (REPLACE_WITH_DELAY, REPLACE_NEVER):
            self.add_error("replacement", "Choisissez si un élève prioritaire peut prendre la place d'un autre.")
        elif replacement == REPLACE_WITH_DELAY and cleaned.get("replace_hours") is None:
            if "replace_hours" not in self.errors:
                self.add_error("replace_hours", "Indiquez le délai en heures, par exemple 48.")

    def clean(self):
        cleaned = super().clean()
        if self.teacher is not None:
            self.clean_look(cleaned, self.teacher.pk)
        self._clean_priority(cleaned)
        day, start, end = cleaned.get("date"), cleaned.get("start_time"), cleaned.get("end_time")
        self.check_repeat(cleaned, day)
        if not (day and start and end):
            return cleaned
        if end <= start:
            self.add_error("end_time", "La fin doit être après le début.")
            return cleaned
        if not check_not_too_far(self, "date", day):
            return cleaned
        starts_at, ends_at = timeutils.aware(day, start), timeutils.aware(day, end)
        if to_utc(ends_at) <= timeutils.now():
            self.add_error("date", "Cette ouverture est déjà passée\u00a0: choisissez un moment à venir.")
            return cleaned
        self.starts_at, self.ends_at = starts_at, ends_at
        if self.teacher is not None:
            self._check_grid(cleaned)
        return cleaned

    # Découpage de la journée (demande du propriétaire, version 0.7.0-rc1) : un professeur ne peut pas être à deux
    # endroits à la fois. Une ouverture qui chevauche ou touche, ce jour-là, les horaires habituels ou une autre
    # ouverture suit leur découpage (core.services.availability.free_slots_by_day). Si ses heures n'y tombent pas, elle
    # n'est pas enregistrée : le formulaire revient avec des heures alignées et une phrase qui les explique ; un second
    # envoi les enregistre. Des heures décalées renvoyées telles quelles sont refusées de la même façon.

    def _occurrences(self, cleaned):
        """(dates enregistrées par ce formulaire [(début, fin), …], ouvertures qu'elles remplacent {pk}).

        Ajout répété chaque semaine : chaque date (core.services.series). Modification de toute la série : chaque date
        dont les heures changent (core.services.openings.series_moments ; celles qui gardent leurs heures, dans le
        changement d'heure ou le passé, ne sont pas vérifiées). Sinon : la seule date saisie.
        """
        first = [(self.starts_at, self.ends_at)]
        if self.instance is None:
            until = cleaned.get("until") if "repeat" in self.fields and cleaned.get("repeat") else None
            if until is None or "until" in self.errors:
                return first, set()
            ranges, _skipped = series.weekly_ranges(self.starts_at, self.ends_at, until)
            return ranges, set()
        if "scope" in self.fields and cleaned.get("scope") == SCOPE_SERIES:
            now = timeutils.now()
            members = openings.series_members(self.instance, now)
            moments, unchanged = openings.series_moments(self.instance, members, self.starts_at, self.ends_at, now)
            kept = {member.pk for member in unchanged}
            ranges = sorted(
                (moment for pk, moment in moments.items() if pk not in kept), key=lambda moment: to_utc(moment[0])
            )
            return ranges, {member.pk for member in members}
        return first, {self.instance.pk}

    def _check_grid(self, cleaned):
        ranges, replaced = self._occurrences(cleaned)
        if not ranges:
            return
        first_start = min(to_utc(start) for start, _end in ranges)
        last_end = max(to_utc(end) for _start, end in ranges)
        # Deux requêtes pour toutes les dates, quel que soit leur nombre.
        rules = list(WeeklyAvailability.objects.filter(teacher=self.teacher))
        known = list(
            AvailabilityException.objects.filter(
                teacher=self.teacher,
                kind=AvailabilityException.Kind.OPEN,
                starts_at__lt=last_end + dt.timedelta(days=1),
                ends_at__gt=first_start - dt.timedelta(days=1),
            )
        )

        def problem_at(start, end):
            return availability.opening_misalignment(
                self.teacher, start, end, exclude_ids=replaced, rules=rules, openings=known
            )

        problems = [found for found in (problem_at(start, end) for start, end in ranges) if found is not None]
        if not problems:
            return
        problem = problems[0]
        several = len(ranges) > 1
        typed_day = timeutils.to_local(self.starts_at).date()
        day_text = timeutils.format_day(problem.day) if several and problem.day != typed_day else ""
        message = grid_sentence(problem, day_text)
        proposed = problem.proposed
        if proposed is not None:
            start_time = timeutils.to_local(proposed[0]).time()
            end_time = timeutils.to_local(proposed[1]).time()
            # Les mêmes heures doivent convenir à toutes les dates (elles sont les mêmes chaque semaine).
            if timeutils.to_local(proposed[1]).date() != problem.day or any(
                problem_at(timeutils.aware(day, start_time), timeutils.aware(day, end_time)) is not None
                for day in sorted({timeutils.to_local(start).date() for start, _end in ranges})
            ):
                proposed = None
        if proposed is None:
            if several and self.instance is not None:
                message += (
                    f" Ce découpage n'est pas le même toutes les semaines{NBSP}: modifiez ces dates une par une, avec "
                    f"«{NBSP}Seulement cette ouverture{NBSP}»."
                )
            elif several:
                message += (
                    f" Ce découpage n'est pas le même toutes les semaines{NBSP}: répétez l'ouverture sur moins de "
                    "semaines, ou ajoutez les autres dates une par une."
                )
            else:
                message += " Choisissez une heure de début et une heure de fin qui tombent sur ce découpage."
            self.add_error("start_time", message)
            return
        label = f"{start_time:%H:%M} – {end_time:%H:%M}" + (" pour toutes les dates" if several else "")
        message += f" Nous proposons {label}{NBSP}: vérifiez puis enregistrez."
        # Le formulaire revient avec les heures proposées : l'agent les relit et enregistre (ou en choisit d'autres).
        data = self.data.copy()
        data[self.add_prefix("start_time")] = f"{start_time:%H:%M}"
        data[self.add_prefix("end_time")] = f"{end_time:%H:%M}"
        self.data = data
        typed_start = timeutils.to_local(self.starts_at).time()
        self.add_error("start_time" if start_time != typed_start else "end_time", message)


# ---------------------------------------------------------------------------
# Fermetures
# ---------------------------------------------------------------------------


class ClosureForm(AccessibleFormMixin, forms.Form):
    """Fermeture : journée entière, plusieurs jours, ou seulement quelques heures.

    - « Journée entière » cochée : les heures sont ignorées, la fermeture va du début du premier
      jour à la fin du dernier jour (jour de fin inclus), en heure de Paris ;
    - sinon : dates et heures de début et de fin.
    Si la date de fin est vide, la fermeture a lieu le même jour que la date de début.
    """

    all_day = forms.BooleanField(
        label="Journée entière",
        required=False,
        help_text="Cochée, les heures ci-dessous sont ignorées.",
    )
    start_date = date_field("Date de début")
    start_time = time_field("Heure de début", required=False)
    end_date = date_field(
        "Date de fin (incluse)", required=False, help_text="Laissez vide si la fermeture a lieu le même jour."
    )
    end_time = time_field("Heure de fin", required=False)
    reason = reason_field(
        "200 caractères au plus. Si vous annulez des rendez-vous, "
        "les familles verront ce motif dans l'e-mail."
    )

    starts_at = None
    ends_at = None

    def clean_reason(self):
        return _single_line(self.cleaned_data.get("reason"))

    def clean(self):
        cleaned = super().clean()
        start_date = cleaned.get("start_date")
        if not start_date:
            return cleaned  # l'erreur de la date de début est déjà enregistrée
        end_date = cleaned.get("end_date") or start_date
        all_day = cleaned.get("all_day")

        ok = check_not_too_far(self, "start_date", start_date)
        if ok and cleaned.get("end_date"):
            ok = check_not_too_far(self, "end_date", end_date)
        if not ok:
            return cleaned

        if all_day:
            # « Les heures sont ignorées » : même mal écrites, elles ne doivent pas bloquer l'enregistrement.
            self._errors.pop("start_time", None)
            self._errors.pop("end_time", None)
            if end_date < start_date:
                self.add_error("end_date", "La date de fin doit être le même jour ou après la date de début.")
                return cleaned
            # day_bounds donne minuit → minuit en heure de Paris : correct même un jour de changement d'heure
            # (le dernier dimanche de mars dure 23 heures, celui d'octobre 25 heures).
            starts_at = timeutils.day_bounds(start_date)[0]
            ends_at = timeutils.day_bounds(end_date)[1]
        else:
            start_time, end_time = cleaned.get("start_time"), cleaned.get("end_time")
            if start_time is None:
                self.add_error("start_time", "Indiquez l'heure de début, ou cochez «\u00a0Journée entière\u00a0».")
            if end_time is None:
                self.add_error("end_time", "Indiquez l'heure de fin, ou cochez «\u00a0Journée entière\u00a0».")
            if start_time is None or end_time is None:
                return cleaned
            starts_at = timeutils.aware(start_date, start_time)
            ends_at = timeutils.aware(end_date, end_time)
            if to_utc(ends_at) <= to_utc(starts_at):
                self.add_error("end_time", "La fermeture doit se terminer après son début.")
                return cleaned

        if to_utc(ends_at) <= timeutils.now():
            self.add_error("start_date", "Cette période est déjà terminée\u00a0: choisissez un moment à venir.")
            return cleaned
        self.starts_at, self.ends_at = starts_at, ends_at
        return cleaned

    def hidden_values(self):
        """Valeurs VALIDÉES à renvoyer d'une étape à l'autre : [(nom du champ, valeur), …].

        L'écran de confirmation les remet dans des champs cachés. Elles sont revalidées à l'étape
        suivante : un champ caché modifié à la main n'a donc aucun pouvoir particulier.
        """
        cleaned = self.cleaned_data
        all_day = bool(cleaned.get("all_day"))
        start_time, end_time = cleaned.get("start_time"), cleaned.get("end_time")
        return [
            ("all_day", "on" if all_day else ""),
            ("start_date", cleaned["start_date"].isoformat()),
            ("start_time", "" if all_day or start_time is None else f"{start_time:%H:%M}"),
            ("end_date", (cleaned.get("end_date") or cleaned["start_date"]).isoformat()),
            ("end_time", "" if all_day or end_time is None else f"{end_time:%H:%M}"),
            ("reason", cleaned.get("reason", "")),
        ]


# ---------------------------------------------------------------------------
# Durée d'un rendez-vous
# ---------------------------------------------------------------------------


class DurationForm(AccessibleFormMixin, forms.Form):
    """Durée par défaut d'un rendez-vous pour un professeur (EF-14)."""

    default_duration = forms.IntegerField(
        label="Durée d'un rendez-vous (minutes)",
        min_value=MIN_DURATION,
        max_value=MAX_DURATION,
        help_text=f"Entre {MIN_DURATION} et {MAX_DURATION} minutes. Les rendez-vous déjà pris ne changent pas.",
        error_messages={
            "required": "Indiquez la durée d'un rendez-vous, en minutes.",
            "invalid": "Indiquez un nombre entier de minutes. Exemple\u00a0: 30.",
            "min_value": f"La durée doit être d'au moins {MIN_DURATION}\u00a0minutes.",
            "max_value": f"La durée ne peut pas dépasser {MAX_DURATION}\u00a0minutes.",
        },
    )


class TeacherChoiceForm(AccessibleFormMixin, forms.Form):
    """Choix du professeur avant d'ajouter une ouverture depuis l'agenda en vue « Tous les professeurs ».

    Seuls les professeurs dont l'agent gère le planning sont proposés (la vue revérifie les droits).
    """

    prof = forms.TypedChoiceField(
        label="Professeur",
        coerce=int,
        help_text="L'ouverture sera ajoutée au planning de ce professeur.",
        error_messages={
            "required": "Choisissez un professeur.",
            "invalid_choice": "Choisissez un professeur de la liste.",
        },
    )

    def __init__(self, *args, teachers=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prof"].choices = [("", "Choisir un professeur")] + [
            (teacher.pk, teacher.display_name) for teacher in teachers
        ]
