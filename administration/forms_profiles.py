"""Formulaire d'un profil de droits (Administration → Comptes → Profils, version 1.2.0).

Les phrases d'aide viennent de administration/roles.py (même texte que la page Profils et le guide). Les règles :
- « Rendez-vous » et « Disponibilités » : Lecture ou Modification (l'agenda se voit toujours) ;
- « Coordonnées de ses rendez-vous » et l'annulation en masse demandent « Rendez-vous » en Modification ;
- un profil d'administration a tous les droits (seules les coordonnées se choisissent) ;
- version 1.4.0 : quatre éléments de l'administration (professeurs, comptes, réglages, données personnelles), chacun
  Aucun accès / Lecture / Modification ; « Données personnelles » en Modification demande toutes les coordonnées ;
- on ne peut ni donner ni retirer l'administration à un profil qui a déjà des comptes : on change plutôt le profil
  de ces comptes, avec les garde-fous des comptes (dernier administrateur, compte de secours).
"""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import slugify

from administration.roles import ELEMENTS_BY_FIELD
from core.forms import AccessibleFormMixin
from core.models import ADMIN_ELEMENTS, ContactsScope, Profile, StaffUser

Level = Profile.Level
NBSP = "\u00a0"
# Codes qui sont aussi des adresses de la page Profils (administration/urls_admin.py).
RESERVED_CODES = {"nouveau"}


def _choices(field):
    """Choix d'un réglage : libellé court et phrase d'explication, pris dans administration/roles.py."""
    return [(value, f"{short}{NBSP}: {text}") for value, short, text in ELEMENTS_BY_FIELD[field].meanings]


class ProfileForm(AccessibleFormMixin, forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["name", "description", "is_admin", "bookings", "availability", "agendas", "bulk_cancel",
                  "can_book", "contacts_scope", "reports", *ADMIN_ELEMENTS]
        labels = {
            "name": "Nom du profil",
            "description": "Pour qui\u00a0? (une phrase)",
            "is_admin": ELEMENTS_BY_FIELD["is_admin"].title,
            "bookings": ELEMENTS_BY_FIELD["bookings"].title,
            "availability": ELEMENTS_BY_FIELD["availability"].title,
            "agendas": ELEMENTS_BY_FIELD["agendas"].title,
            "bulk_cancel": ELEMENTS_BY_FIELD["bulk_cancel"].title,
            "can_book": ELEMENTS_BY_FIELD["can_book"].title,
            "contacts_scope": ELEMENTS_BY_FIELD["contacts_scope"].title,
            "reports": ELEMENTS_BY_FIELD["reports"].title,
            **{field: ELEMENTS_BY_FIELD[field].title for field in ADMIN_ELEMENTS},
        }
        help_texts = {
            "name": "Par exemple «\u00a0Secrétariat\u00a0» ou «\u00a0Professeur coordinateur\u00a0».",
            "description": "Affichée dans la liste des profils et dans la fiche d'un compte.",
            "is_admin": ELEMENTS_BY_FIELD["is_admin"].meanings[0][2],
            "bulk_cancel": ELEMENTS_BY_FIELD["bulk_cancel"].meanings[0][2],
            "can_book": ELEMENTS_BY_FIELD["can_book"].meanings[0][2],
        }
        widgets = {
            "bookings": forms.RadioSelect,
            "availability": forms.RadioSelect,
            "agendas": forms.RadioSelect,
            "contacts_scope": forms.RadioSelect,
            "reports": forms.RadioSelect,
            **dict.fromkeys(ADMIN_ELEMENTS, forms.RadioSelect),
            "name": forms.TextInput(attrs={"autocomplete": "off"}),
            "description": forms.TextInput(attrs={"autocomplete": "off"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.accounts = self.instance.accounts.count() if self.instance.pk else 0
        for field in ("bookings", "availability", "agendas", "contacts_scope", "reports", *ADMIN_ELEMENTS):
            self.fields[field].choices = _choices(field)
        # Version 1.4.2 : sans agenda (« Rendez-vous des familles » en Aucun accès), pas de disponibilités ; le
        # réglage peut donc rester sans choix (Profile.normalize le met à Aucun accès).
        self.fields["availability"].required = False
        # « Aucun accès » n'a de libellé (page Profils, journal) que pour un profil sans agenda : il ne se choisit pas
        # ici, Profile.normalize le met tout seul quand « Rendez-vous des familles » est en Aucun accès.
        self.fields["availability"].choices = [
            choice for choice in self.fields["availability"].choices if choice[0] != Level.NONE
        ]
        for field in ADMIN_ELEMENTS:
            # Version 1.4.0 : non coché = « Aucun accès » (une page restée ouverte pendant la mise à jour n'a pas ces
            # réglages ; un profil d'administration les ignore).
            self.fields[field].required = False
        if self.accounts:
            # Donner ou retirer l'administration à des comptes : par leur fiche (garde-fous des administrateurs).
            self.fields["is_admin"].disabled = True
            self.fields["is_admin"].help_text = (
                f"Ce profil a {self.accounts} compte(s)\u00a0: l'administration ne se change pas ici. Pour donner ou "
                "retirer l'administration à une personne, changez le profil dans la fiche de son compte."
            )

    @property
    def admin_profile(self):
        if self.is_bound and not self.fields["is_admin"].disabled:
            return bool(self.data.get(self.add_prefix("is_admin")))
        return self.instance.is_admin

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise ValidationError("Indiquez le nom du profil.")
        if Profile.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Un profil porte déjà ce nom.")
        return name

    def _clean_admin_element(self, field):
        if self.add_prefix(field) not in self.data:
            # Réglage absent de l'envoi (page ouverte avant la mise à jour) : la valeur actuelle est gardée.
            return getattr(self.instance, field, None) or Level.NONE
        return self.cleaned_data.get(field) or Level.NONE

    def clean_teachers_admin(self):
        return self._clean_admin_element("teachers_admin")

    def clean_accounts_admin(self):
        return self._clean_admin_element("accounts_admin")

    def clean_settings_admin(self):
        return self._clean_admin_element("settings_admin")

    def clean_privacy_admin(self):
        return self._clean_admin_element("privacy_admin")

    def clean(self):
        cleaned = super().clean()
        narrowed = cleaned.get("contacts_scope") not in (None, ContactsScope.ALL)
        if self.instance.pk and self.instance.is_admin and narrowed:
            # Les demandes des familles (copie, effacement) et l'export complet demandent un administrateur actif avec
            # toutes les coordonnées : il en reste toujours un.
            others = StaffUser.objects.filter(
                is_active=True, role=StaffUser.Role.ADMIN, contacts_scope=ContactsScope.ALL
            ).exclude(profile=self.instance)
            if self.instance.accounts.filter(is_active=True).exists() and not others.exists():
                self.add_error(
                    "contacts_scope",
                    "Aucun autre administrateur actif n'a toutes les coordonnées\u00a0: les demandes des familles et "
                    "l'export complet deviendraient impossibles. Gardez «\u00a0Toutes\u00a0», ou donnez d'abord à un "
                    "administrateur un profil d'administration qui les a.",
                )
        if cleaned.get("is_admin"):
            return cleaned  # tous les droits : Profile.normalize remet les autres réglages au maximum
        if cleaned.get("bookings") == Level.NONE:
            cleaned["availability"] = cleaned["reports"] = Level.NONE
            if all((cleaned.get(field) or Level.NONE) == Level.NONE for field in ADMIN_ELEMENTS):
                self.add_error(
                    "bookings",
                    "Sans agenda, la personne n'aurait rien à ouvrir\u00a0: donnez au moins un élément de "
                    "l'administration (Lecture ou Modification), ou laissez les rendez-vous en Lecture.",
                )
        elif not cleaned.get("availability"):
            self.add_error("availability", "Choisissez Lecture ou Modification.")
        writes = cleaned.get("bookings") == Level.WRITE
        if cleaned.get("contacts_scope") == ContactsScope.OWN and not writes:
            self.add_error(
                "contacts_scope",
                "«\u00a0De ses rendez-vous\u00a0» suppose de modifier des rendez-vous\u00a0: choisissez "
                "«\u00a0Aucune\u00a0» "
                "ou «\u00a0Toutes\u00a0», ou mettez «\u00a0Rendez-vous des familles\u00a0» en Modification.",
            )
        if cleaned.get("agendas") == Profile.Agendas.OWN and self.instance.pk:
            without_teacher = self.instance.accounts.filter(teacher__isnull=True).count()
            if without_teacher:
                self.add_error(
                    "agendas",
                    f"{without_teacher} compte(s) de ce profil n'ont pas de professeur associé\u00a0: avec «\u00a0Le "
                    "sien\u00a0», ils ne modifieraient plus aucun agenda. Associez-leur d'abord un professeur, ou "
                    "créez un autre profil.",
                )
        if cleaned.get("privacy_admin") == Level.WRITE and cleaned.get("contacts_scope") != ContactsScope.ALL:
            self.add_error(
                "privacy_admin",
                "Les demandes des familles montrent leurs coordonnées\u00a0: avec «\u00a0Données "
                "personnelles\u00a0» en Modification, choisissez «\u00a0Toutes\u00a0» pour «\u00a0Coordonnées des "
                "familles\u00a0».",
            )
        if cleaned.get("bulk_cancel") and not writes:
            self.add_error(
                "bulk_cancel",
                "Annuler plusieurs rendez-vous suppose de pouvoir les modifier\u00a0: mettez «\u00a0Rendez-vous des "
                "familles\u00a0» en Modification, ou décochez cette case.",
            )
        return cleaned

    def save(self, commit=True):
        profile = super().save(commit=False)
        if not profile.code:
            base = slugify(profile.name)[:30] or "profil"
            code, suffix = base, 2
            while code in RESERVED_CODES or Profile.objects.filter(code=code).exists():
                code, suffix = f"{base}-{suffix}", suffix + 1
            profile.code = code
        if not profile.pk:
            last = Profile.objects.order_by("-order").values_list("order", flat=True).first() or 0
            profile.order = last + 10
        if commit:
            profile.save()
        return profile


def profile_summary(profile):
    """Réglages d'un profil, dans l'ordre de la page : [(titre, libellé court)]. Pour le journal et la page."""
    return [(element.title, element.label(getattr(profile, element.field))) for element in ELEMENTS_BY_FIELD.values()]


def profile_snapshot(profile):
    """Photographie lisible d'un profil (journal « ancien → nouveau »)."""
    if not profile.pk:
        return {}
    return {"name": profile.name, "description": profile.description, **dict(profile_summary(profile))}
