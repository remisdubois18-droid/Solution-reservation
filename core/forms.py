"""Outils communs aux formulaires de l'espace agents : accessibilité des champs et résumé d'erreurs.

Une seule copie, partagée par l'administration (administration/forms_admin.py, forms_availability.py, forms_rgpd.py,
views_blocklist.py), les rapports (reports/forms.py) et les pages de connexion (accounts.forms.AccessibleForm). Avant,
chacun en avait la sienne et elles commençaient à diverger (constat qualite-code-performance#8) : une correction
d'accessibilité faite dans l'une ne profitait pas aux autres. Les anciens chemins d'import
(administration.forms_admin.AccessibleFormMixin, accounts.forms.AccessibleForm…) restent valables.

Le résumé d'erreurs de staff (staff.forms.ErrorSummaryMixin) reste à part : il ne relie pas les champs et traite
autrement les champs cachés (message « formulaire plus à jour ») ; le fondre ici changerait ses pages.
"""

import datetime as dt
import re

from django import forms


class AccessibleFormMixin:
    """Relie chaque champ à son aide et à son erreur, et prépare le résumé d'erreurs.

    Les identifiants posés ici (`aide-<champ>`, `erreur-<champ>`) sont ceux que les gabarits de champ
    (administration/admin_field.html, reports/_field.html) donnent aux blocs d'aide et d'erreur. Pour un groupe de
    cases ou de boutons radio, c'est le <fieldset> du gabarit qui porte ce lien : le champ n'en reçoit pas.

    Erreurs générales (qui ne concernent aucun champ) : deux présentations existent, selon le gabarit du résumé.
    - `general_errors_in_list = False` (administration) : error_list() ne donne que les erreurs de champ, et le
      gabarit affiche general_errors() à part ;
    - `general_errors_in_list = True` (rapports) : error_list() les donne aussi, sous la forme ("", "", message).
    Chaque erreur apparaît ainsi une fois et une seule dans le résumé.
    """

    general_errors_in_list = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._link_fields()

    def full_clean(self):
        super().full_clean()
        self._link_fields()

    def add_error(self, field, error):
        # Les vues ajoutent parfois une erreur après la validation : il faut alors relier le champ.
        super().add_error(field, error)
        self._link_fields()

    def _link_fields(self):
        errors = self._errors or {}
        for name, field in self.fields.items():
            if field.widget.use_fieldset:
                # Cases à cocher et boutons radio : c'est le <fieldset> du gabarit qui est relié.
                continue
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

    def summary_target(self, bound_field):
        """Identifiant visé par le lien du résumé d'erreurs : le champ, ou le <fieldset> d'un groupe."""
        return bound_field.auto_id

    def error_list(self):
        """[(identifiant du champ, libellé, message), …] pour le résumé ; ("", "", message) = erreur générale."""
        entries = []
        for name, messages in self.errors.items():
            for message in messages:
                if name in self.fields:
                    entries.append((self.summary_target(self[name]), self.fields[name].label, message))
                elif self.general_errors_in_list:
                    entries.append(("", "", message))
        return entries

    def general_errors(self):
        """Erreurs qui ne concernent pas un champ en particulier."""
        return list(self.non_field_errors())


# ---------------------------------------------------------------------------
# Catégorie, couleur propre et rappel d'un élément de l'agenda (version 0.6.0, core/services/categories.py)
# ---------------------------------------------------------------------------
# Champs ajoutés aux formulaires qui créent ou modifient un élément de l'agenda (créneau personnel, ouverture,
# rendez-vous) et à la page « Catégorie, couleur et rappel » de chaque élément. Chaque gabarit les présente avec ses
# propres gabarits de champ (staff ou administration) : seules leurs définitions et leur vérification sont ici.

LOOK_COLOR_ERROR = "Choisissez une couleur dans la palette (ou écrivez-la sous la forme #2c6e49)."
LOOK_DEFAULT_COLOR = "#4f6d8f"
# Chiffres ordinaires seulement : "²".isdigit() est vrai, mais int("²") échoue.
_DIGITS = re.compile(r"[0-9]{1,9}")


class LookColorInput(forms.TextInput):
    """Sélecteur de couleur du navigateur ; un ancien navigateur affiche à la place une zone de texte (#rrggbb)."""

    input_type = "color"


def category_choices(category_list, base_name, several_teachers=False):
    """Choix de la liste « Catégorie » : la catégorie de base, puis les catégories communes, puis celles de chaque
    agenda (groupes nommés : deux catégories de même nom restent distinctes)."""
    from core.francais import de

    choices = [("", f"{base_name} (catégorie de base)")]
    common = [(str(category.pk), category.name) for category in category_list if category.teacher_id is None]
    if common:
        choices.append(("Catégories communes à tous les agendas", common))
    by_teacher = {}
    for category in category_list:
        if category.teacher_id is not None:
            by_teacher.setdefault(category.teacher_id, []).append(category)
    for items in by_teacher.values():
        if several_teachers:
            label = f"Catégories de l'agenda {de(items[0].teacher.display_name)}"
        else:
            label = "Catégories de cet agenda"
        choices.append((label, [(str(category.pk), category.name) for category in items]))
    return choices


class ItemLookFieldsMixin:
    """Ajoute les champs `category`, `own_color`, `color` et `reminder` à un formulaire (add_look_fields), et les
    vérifie (clean_look). La catégorie choisie doit convenir à l'agenda de l'élément : commune, ou propre à ce
    professeur ; une valeur forgée ou périmée est refusée avec un message, jamais enregistrée."""

    LOOK_FIELD_NAMES = ("category", "own_color", "color", "reminder")

    def add_look_fields(self, *, category_list, base_name, several_teachers=False, with_reminder=True):
        from core.services import categories

        self._look_categories = {category.pk: category for category in category_list}
        self.fields["category"] = forms.ChoiceField(
            label="Catégorie",
            required=False,
            choices=category_choices(category_list, base_name, several_teachers),
            help_text="Sa couleur repère l'élément dans l'agenda. Les catégories se créent dans « Catégories "
            "de l'agenda ».",
            error_messages={"invalid_choice": "Choisissez une catégorie de la liste."},
        )
        self.fields["own_color"] = forms.BooleanField(
            label="Donner une couleur propre à cet élément",
            required=False,
            help_text="Elle remplace celle de la catégorie, pour cet élément seulement.",
        )
        self.fields["color"] = forms.CharField(
            label="Couleur propre",
            required=False,
            max_length=7,
            initial=LOOK_DEFAULT_COLOR,
            widget=LookColorInput,
            error_messages={"max_length": LOOK_COLOR_ERROR},
        )
        if with_reminder:
            self.fields["reminder"] = forms.TypedChoiceField(
                label="Me prévenir",
                required=False,
                coerce=int,
                empty_value=0,
                choices=categories.REMINDER_CHOICES,
                help_text="Une alerte s'affiche dans votre navigateur quand votre agenda est ouvert. Elle n'est que "
                "pour vous : vos collègues choisissent leurs propres rappels.",
                error_messages={"invalid_choice": "Choisissez un délai de la liste."},
            )

    @staticmethod
    def look_initial(item=None, reminder=0):
        """Valeurs proposées pour un élément existant (ou un nouvel élément : catégorie de base, sans couleur)."""
        color = getattr(item, "color", "") or ""
        return {
            "category": str(item.category_id) if item is not None and item.category_id else "",
            "own_color": bool(color),
            "color": color or LOOK_DEFAULT_COLOR,
            "reminder": reminder,
        }

    def clean_look(self, cleaned, teacher_id):
        """Vérifie la catégorie (pour l'agenda `teacher_id`, s'il est connu) et la couleur propre."""
        category_id = cleaned.get("category") or ""
        if category_id and teacher_id is not None and "category" not in self.errors:
            category = self._look_categories.get(int(category_id)) if _DIGITS.fullmatch(category_id) else None
            if category is None or category.teacher_id not in (None, teacher_id):
                self.add_error(
                    "category", "Cette catégorie n'est pas proposée dans cet agenda : choisissez-en une autre."
                )
        if "color" in self.errors:
            return
        color = (cleaned.get("color") or "").strip().lower()
        if not cleaned.get("own_color"):
            cleaned["color"] = ""
        elif not re.fullmatch(r"#[0-9a-f]{6}", color):
            self.add_error("color", LOOK_COLOR_ERROR)
        else:
            cleaned["color"] = color

    def look_values(self):
        """(id de catégorie ou None, couleur propre ou "", délai du rappel en minutes) après is_valid()."""
        data = self.cleaned_data
        category_id = data.get("category") or ""
        return (
            int(category_id) if _DIGITS.fullmatch(category_id) else None,
            data.get("color") or "",
            data.get("reminder") or 0,
        )


# ---------------------------------------------------------------------------
# Répéter chaque semaine, et portée d'une modification dans une série (version 0.6.0)
# ---------------------------------------------------------------------------

SCOPE_ONE = "one"
SCOPE_SERIES = "series"


class RepeatFieldsMixin:
    """Champs « Répéter chaque semaine » / « Jusqu'au » (ajout d'un créneau personnel ou d'une ouverture) et
    « Appliquer à » (modification ou suppression d'une occurrence d'une série). Les heures restent celles de Paris
    chaque semaine (core/services/series.py)."""

    def add_repeat_fields(self):
        self.fields["repeat"] = forms.BooleanField(
            label="Répéter chaque semaine",
            required=False,
            help_text="Le même jour de la semaine, aux mêmes heures, jusqu'à la date choisie ci-dessous.",
        )
        self.fields["until"] = forms.DateField(
            label="Jusqu'au (inclus)",
            required=False,
            input_formats=["%Y-%m-%d", "%d/%m/%Y"],
            widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            help_text="Un an au plus après la première date. Vous pourrez ensuite modifier ou supprimer une seule "
            "date ou toute la série.",
            error_messages={"invalid": "Cette date n'est pas valide. Exemple : 15/10/2026."},
        )

    def add_scope_field(self, *, count, noun="ce créneau"):
        """`count` : nombre d'occurrences visées par « toute la série » (celle-ci et les suivantes non terminées)."""
        others = count - 1
        series_label = "Toute la série" + (
            f" ({count} dates à venir, celle-ci comprise)" if others > 0 else " (cette date est la seule à venir)"
        )
        self.fields["scope"] = forms.ChoiceField(
            label="Appliquer à",
            choices=[(SCOPE_ONE, f"Seulement {noun}"), (SCOPE_SERIES, series_label)],
            initial=SCOPE_ONE,
            widget=forms.RadioSelect,
            help_text="Les dates déjà passées de la série ne changent jamais.",
            error_messages={"required": "Choisissez si la modification vaut pour cette date ou pour toute la série.",
                            "invalid_choice": "Choisissez une des deux possibilités."},
        )

    def check_repeat(self, cleaned, first_day):
        """Vérifie « Jusqu'au » quand « Répéter chaque semaine » est cochée (premier jour connu)."""
        from core.services import series

        if "repeat" not in self.fields or not cleaned.get("repeat") or first_day is None:
            return
        until = cleaned.get("until")
        if "until" in self.errors:
            return
        if until is None:
            self.add_error("until", "Indiquez jusqu'à quelle date répéter.")
        elif until < first_day + dt.timedelta(days=7):
            self.add_error("until", "Choisissez une date au moins une semaine après la première date.")
        elif until > series.latest_until(first_day):
            self.add_error(
                "until",
                f"Choisissez une date au plus tard le {series.latest_until(first_day):%d/%m/%Y} (un an après la "
                "première date).",
            )

    def repeat_until(self):
        """Date de fin de la répétition (formulaire valide), ou None sans répétition."""
        data = self.cleaned_data
        return data.get("until") if data.get("repeat") else None

    def applies_to_series(self):
        return self.cleaned_data.get("scope") == SCOPE_SERIES
