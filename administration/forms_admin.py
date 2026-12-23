"""Formulaires de la partie « administration » (comptes, professeurs, listes, réglages).

Principes :
- chaque formulaire valide TOUTES ses données côté serveur (le navigateur n'est jamais cru sur parole) ;
- chaque champ est relié à son aide et à son message d'erreur par `aria-describedby` (accessibilité) ;
- les règles de protection (« on ne retire pas le dernier administrateur ») sont écrites une seule fois,
  dans `check_admin_guard`, et réutilisées par les formulaires et par les actions de désactivation ;
- la connexion par l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, section 9) passe
  uniquement par accounts.services : ce fichier ne parle jamais à l'annuaire lui-même.
"""

import datetime as dt
import hashlib
import re

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db.models import Max
from django.utils.html import format_html

from accounts import services as account_services
from core import permissions, security
from core.forms import AccessibleFormMixin
from core.instruments import comparable_label, same_label
from core.models import OutboundEmail, Profile, SecurityEvent, SiteSettings, StaffUser, Teacher
from core.services import mail as mail_service

Role = StaffUser.Role
Scope = StaffUser.ContactsScope
Source = StaffUser.AuthSource

NBSP = "\u00a0"

EMAIL_TAKEN = "Un compte existe déjà avec cette adresse e-mail."

# Identifiant du compte Microsoft d'un agent (connexion OIDC, docs/cadrage/06-connexion-oidc.md, O8).
OIDC_ID_INVALID = (
    "Saisissez l'«\u00a0ID d'objet\u00a0» de l'agent tel que l'affiche le centre d'administration Microsoft Entra, "
    "par exemple 00000000-0000-0000-0000-000000000000."
)
OIDC_ID_HELP = (
    "Fourni par la DSI (centre d'administration Microsoft Entra, fiche de l'utilisateur, «\u00a0ID d'objet\u00a0»). "
    "L'application ne peut pas le vérifier\u00a0: la personne activera son accès par un lien reçu par e-mail, en se "
    "connectant avec ce compte Microsoft, puis enregistrera son téléphone."
)


def oidc_subject_field(required):
    """Champ « ID d'objet Microsoft Entra » (hors modèle)."""
    return forms.CharField(
        label="ID d'objet du compte Microsoft",
        required=required,
        max_length=64,
        help_text=OIDC_ID_HELP,
        error_messages={"required": OIDC_ID_INVALID},
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}),
    )


def find_oidc_id(form, field, text, account_pk=None):
    """Identifiant épinglé tiré de la saisie, s'il est valable et libre ; sinon ajoute l'erreur et renvoie ""."""
    external_id = account_services.oidc_external_id(text or "")
    if not external_id:
        form.add_error(field, OIDC_ID_INVALID)
        return ""
    others = StaffUser.objects.filter(auth_source=Source.OIDC, external_id=external_id).exclude(pk=account_pk)
    if others.exists():
        form.add_error(field, account_services.OIDC_ID_ALREADY_LINKED)
        return ""
    return external_id


# Réponses à la recherche de l'entrée d'un agent dans l'annuaire (section 9.2).
DIRECTORY_NOT_FOUND = (
    "Aucune entrée de l'annuaire ne correspond à cette adresse (ou l'agent n'est pas dans le groupe d'accès)."
)
DIRECTORY_AMBIGUOUS = (
    "Plusieurs entrées correspondent\u00a0: précisez l'adresse ou demandez à la DSI de corriger l'annuaire."
)
DIRECTORY_UNAVAILABLE = (
    "L'annuaire ne répond pas pour le moment\u00a0: le rattachement ne peut pas être vérifié, réessayez plus tard."
)


# ---------------------------------------------------------------------------
# Accessibilité des formulaires : core.forms.AccessibleFormMixin (une seule copie, importée plus haut et toujours
# importable d'ici : « from administration.forms_admin import AccessibleFormMixin »).
# ---------------------------------------------------------------------------



def default_profile_pk():
    """Profil proposé pour un nouveau compte : Lecteur, sinon celui qui donne le moins de droits."""
    profiles = list(Profile.objects.filter(is_admin=False).order_by("order", "pk"))
    for profile in profiles:
        if profile.code == "reader":
            return profile.pk
    levels = {"none": 0, "read": 1, "write": 2}
    scopes = {"none": 0, "own": 1, "all": 2}

    def weight(profile):
        return (
            levels.get(profile.bookings, 0) + levels.get(profile.availability, 0) + levels.get(profile.reports, 0)
            + scopes.get(profile.contacts_scope, 0) + int(profile.bulk_cancel)
        )

    return min(profiles, key=weight).pk if profiles else None

class TeacherChoiceMixin:
    """Dans les listes de professeurs, signale ceux avec qui les familles ne peuvent plus réserver : « (hors
    réservation) », sans accord (le genre du professeur n'est pas connu)."""

    def label_from_instance(self, obj):
        return obj.display_name if obj.active else f"{obj.display_name} (hors réservation)"


class TeacherChoiceField(TeacherChoiceMixin, forms.ModelChoiceField):
    pass


class TeacherMultipleChoiceField(TeacherChoiceMixin, forms.ModelMultipleChoiceField):
    pass


class ProfileSelect(forms.Select):
    """Liste des profils : chaque choix porte le rôle qui en découle (attribut data-role), que le script de la page
    (administration/static/administration/admin.js) lit pour n'afficher que les réglages utiles."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        profile = getattr(value, "instance", None)
        if profile is not None:
            option["attrs"]["data-role"] = profile.derived_role
        return option


class ProfileChoiceField(forms.ModelChoiceField):
    widget = ProfileSelect

    def __init__(self, *args, **kwargs):
        kwargs["queryset"] = Profile.objects.all()
        super().__init__(*args, **kwargs)

    def label_from_instance(self, obj):
        return obj.name


# ---------------------------------------------------------------------------
# Comptes des agents
# ---------------------------------------------------------------------------


class GuardError(Exception):
    """Une règle de protection interdit l'opération. Le message est affichable tel quel."""


def check_admin_guard(*, pk, role, is_active, new_role, new_active, acting_user, lock=False):
    """Refuse de retirer le dernier administrateur actif, le dernier administrateur LOCAL actif (compte de secours
    si l'annuaire ou Microsoft ne répond plus), ou de se retirer soi-même ce rôle.

    - pk, role, is_active : état ACTUEL du compte (tel qu'il est en base) ;
    - new_role, new_active : état voulu ;
    - lock=True : à utiliser dans une transaction juste avant d'enregistrer. Les lignes des
      administrateurs sont alors verrouillées : si deux administrateurs essayaient en même temps
      de se rétrograder l'un l'autre, le second serait refusé au lieu de laisser zéro administrateur.
    """
    if role != Role.ADMIN or not is_active:
        return  # ce compte n'est pas un administrateur actif : rien à protéger
    if new_role == Role.ADMIN and new_active:
        return  # il le reste
    if acting_user is not None and acting_user.pk == pk:
        if not new_active:
            raise GuardError("Vous ne pouvez pas désactiver votre propre compte.")
        raise GuardError(
            "Vous ne pouvez pas vous retirer vous-même le rôle d'administrateur. Demandez-le à un autre administrateur."
        )
    admins = StaffUser.objects.filter(role=Role.ADMIN, is_active=True)
    if lock:
        admins = admins.select_for_update()
    rows = list(admins.values_list("pk", "auth_source"))
    if not [other for other, _source in rows if other != pk]:
        raise GuardError(
            "Ce compte est le dernier administrateur actif. Créez ou activez d'abord un autre "
            "administrateur\u00a0: l'application ne doit jamais se retrouver sans administrateur."
        )
    # Version 1.1.0 : un administrateur peut être relié à l'annuaire ou à Microsoft ; il reste toujours au moins un
    # administrateur LOCAL actif, le compte de secours si l'annuaire ou Microsoft ne répond plus.
    if (pk, Source.LOCAL) in rows and not [other for other, source in rows if other != pk and source == Source.LOCAL]:
        raise GuardError(account_services.last_local_admin_message())


# Droit de voir les coordonnées des familles (nom 23 du choix du propriétaire, version 0.7.0-rc2) : les libellés du
# modèle (core.models.StaffUser.ContactsScope, migration core 0027). Formulaire, liste et journal les lisent ici.
CONTACTS_SCOPE_LABELS = dict(Scope.choices)


def contacts_scope_label(value):
    return CONTACTS_SCOPE_LABELS.get(value, value)


def account_snapshot(account):
    """Photographie lisible des informations et des droits d'un compte (pour le journal « ancien → nouveau »)."""
    if not account.pk:
        return {}
    return {
        "email": account.email,
        "full_name": account.full_name,
        "profile": account.profile.name if account.profile_id else "aucun",
        "role": account.get_role_display(),
        "teacher": account.teacher.display_name if account.teacher_id else "aucun",
        "all_teachers": "oui" if account.all_teachers else "non",
        "perimeter": sorted(account.perimeter.values_list("display_name", flat=True)),
        "extra_managed": sorted(account.extra_managed.values_list("display_name", flat=True)),
        "contacts_scope": contacts_scope_label(account.contacts_scope),
        "can_edit_texts": "oui" if account.can_edit_texts else "non",
    }


# Les deux familles de changements journalisées séparément.
IDENTITY_FIELDS = ("email", "full_name")
RIGHTS_FIELDS = (
    "profile", "role", "teacher", "all_teachers", "perimeter", "extra_managed", "contacts_scope", "can_edit_texts"
)


def snapshot_changes(before, after, fields):
    """{champ: {"old": ancienne valeur, "new": nouvelle valeur}} pour les champs qui ont changé."""
    return {
        name: {"old": before.get(name), "new": after.get(name)}
        for name in fields
        if before.get(name) != after.get(name)
    }


def find_directory_entry(form, field, address, account_pk=None):
    """Cherche dans l'annuaire l'entrée d'un agent, pour la relier à un compte (sections 9.2 et 9.3).

    C'est une vraie recherche, faite avec le compte de service. Renvoie le résultat (statut « found » :
    identifiant de l'entrée et nom affiché) si l'entrée peut être reliée. Sinon, ajoute au formulaire l'erreur
    qui explique pourquoi et renvoie None. `account_pk` : le compte à relier ; il peut déjà être relié à cette
    même entrée (nouveau rattachement), mais aucun AUTRE compte ne doit l'être.
    """
    result = account_services.lookup_directory_entry(address)
    if result.status == "found":
        others = StaffUser.objects.filter(auth_source=Source.LDAP, external_id=result.external_id)
        if others.exclude(pk=account_pk).exists():
            form.add_error(field, account_services.ENTRY_ALREADY_LINKED)
            return None
        return result
    if result.status == "not_found":
        form.add_error(field, DIRECTORY_NOT_FOUND)
    elif result.status == "ambiguous":
        form.add_error(field, DIRECTORY_AMBIGUOUS)
    else:
        # Annuaire injoignable, compte de service refusé, configuration fautive : la cause précise est pour
        # l'exploitant (journal, commande ldap_check), pas pour ce formulaire.
        form.add_error(None, DIRECTORY_UNAVAILABLE)
    return None


# Agendas qu'un agent peut gérer ou consulter (champ all_teachers, nom 24 du choix du propriétaire) : deux boutons
# radio « Tous les agendas » · « Ces agendas seulement » (la liste « Agendas choisis » en dessous). Le titre du groupe
# et l'aide suivent le rôle (audit ux-agents#7) ; l'administrateur n'a pas ce réglage (il voit tout) : le bloc est
# masqué pour lui.
ALL_AGENDAS = "Tous les agendas"
CHOSEN_AGENDAS = "Ces agendas seulement"
ALL_TEACHERS_LABELS = {
    Role.READER: "Agendas qu'il peut consulter",
    Role.MANAGER: "Agendas qu'il peut gérer",
    Role.PROFESSOR: "Agendas de ses collègues qu'il peut consulter (sans les gérer)",
}
ALL_TEACHERS_HELP = {
    Role.READER: (
        f"Lecteur\u00a0: «\u00a0{ALL_AGENDAS}\u00a0», ou seulement ceux cochés dans «\u00a0Agendas "
        "choisis\u00a0»."
    ),
    Role.MANAGER: (
        f"Gestionnaire\u00a0: il gère les rendez-vous de «\u00a0{ALL_AGENDAS}\u00a0», ou seulement de ceux cochés "
        "dans «\u00a0Agendas choisis\u00a0»."
    ),
    Role.PROFESSOR: (
        f"Professeur\u00a0: il voit toujours son agenda. «\u00a0{CHOSEN_AGENDAS}\u00a0» (conseillé)\u00a0: il voit "
        f"en plus ceux cochés dans «\u00a0Agendas choisis\u00a0»\u00a0; «\u00a0{ALL_AGENDAS}\u00a0»\u00a0: il voit "
        "aussi ceux de tous ses collègues, donc les noms de leurs élèves."
    ),
}


class AllAgendasWidget(forms.RadioSelect):
    """« Tous les agendas » (valeur « on », comme une case cochée) ou « Ces agendas seulement » (valeur vide).

    Le champ reste un booléen : « on » donne vrai, une valeur vide ou absente donne faux, exactement comme l'ancienne
    case à cocher (les anciens formulaires et les tests qui envoient « on » gardent leur sens). Comme une case,
    l'absence du champ n'est pas « omise » : elle vaut « Ces agendas seulement »."""

    def __init__(self, attrs=None):
        super().__init__(attrs, choices=[("on", ALL_AGENDAS), ("", CHOSEN_AGENDAS)])

    def format_value(self, value):
        return ["on"] if value in (True, "True", "true", "on", "1") else [""]

    def value_omitted_from_data(self, data, files, name):
        return False


# Version 1.2.0 : le détail de chaque profil est sur la page Comptes → Profils (administration/views_profiles.py).
PROFILE_MORE_HELP = (
    "Chaque profil dit, pour les rendez-vous des familles, les disponibilités et les statistiques\u00a0: Lecture ou "
    "Modification\u00a0; et quelles coordonnées des familles la personne voit. Le profil «\u00a0Administrateur\u00a0» "
    "donne en plus l'administration du site. Modifier un profil change aussitôt les droits de tous ses comptes."
)
TEACHER_MORE_HELP = (
    "Pour les autres rôles, ce choix est facultatif\u00a0: il propose seulement cet agenda en premier dans les "
    "Disponibilités, et le professeur reste prévenu des changements faits par ce compte (sauf si ce compte utilise "
    "l'adresse de notification du professeur\u00a0: c'est alors la même personne)."
)
# Aide du « Mode de connexion » (création d'un compte, ajout d'un professeur). Version 1.1.0 : un administrateur peut
# aussi se connecter par l'annuaire ; il reste toujours au moins un administrateur en compte local (check_admin_guard).
# Elle ne cite que les connexions activées sur ce serveur (rien de l'annuaire si seul Microsoft l'est).
def connection_mode_help():
    return (
        "Il se change ensuite depuis la fiche du compte. Gardez toujours au moins un administrateur en compte "
        f"local\u00a0: c'est le compte de secours si {account_services.rescue_reason()} ne répond plus."
    )


# Les trois modes de connexion proposés à la création d'un compte (formulaire « Créer un compte » et « Ajouter un
# professeur ») ; seuls ceux dont la fonction est activée sur le serveur sont affichés.
AUTH_MODES = [
    (Source.LOCAL, "Compte local\u00a0: la personne choisit son mot de passe grâce à une invitation par e-mail"),
    (Source.LDAP, "Annuaire de la collectivité\u00a0: la personne se connecte avec le mot de passe de sa session"),
    (Source.OIDC, "Compte Microsoft de la collectivité\u00a0: la personne se connecte sur la page de Microsoft"),
]


def enabled_auth_modes():
    """Modes de connexion activés sur ce serveur (le compte local l'est toujours)."""
    return {
        Source.LOCAL: True,
        Source.LDAP: account_services.directory_enabled(),
        Source.OIDC: account_services.oidc_enabled(),
    }


def add_connection_fields(form):
    """Ajoute à un formulaire de création les champs HORS modèle du mode de connexion (section 9.2) : « Mode de
    connexion », et selon les fonctions activées « ID d'objet du compte Microsoft » et « Adresse dans l'annuaire ».
    Ne fait rien si ni l'annuaire ni Microsoft ne sont activés : une valeur postée pour ces champs est alors ignorée.
    La source et l'identifiant ne sont jamais écrits par le formulaire : la vue les pose ensuite avec
    accounts.services.switch_auth_source."""
    enabled = enabled_auth_modes()
    if not (enabled[Source.LDAP] or enabled[Source.OIDC]):
        return
    form.fields["auth_mode"] = forms.ChoiceField(
        label="Mode de connexion",
        choices=[(value, label) for value, label in AUTH_MODES if enabled[value]],
        initial=Source.LOCAL,
        widget=forms.RadioSelect,
        help_text=connection_mode_help(),
        error_messages={"required": "Choisissez le mode de connexion.", "invalid_choice": "Mode inconnu."},
    )
    if enabled[Source.OIDC]:
        form.fields["oidc_subject"] = oidc_subject_field(required=False)
        required_text = "Obligatoire pour un compte Microsoft, à laisser vide sinon. "
        form.fields["oidc_subject"].help_text = required_text + OIDC_ID_HELP
    if enabled[Source.LDAP]:
        form.fields["directory_address"] = forms.EmailField(
            label="Adresse dans l'annuaire",
            required=False,
            max_length=254,
            help_text="Pour un compte de l'annuaire seulement. Laissez vide si c'est l'adresse e-mail du compte.",
            error_messages={"invalid": "Saisissez une adresse valide, par exemple prenom.nom@exemple.fr."},
            widget=forms.EmailInput(attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}),
        )
    form._link_fields()  # relie aussi ces champs à leur aide (accessibilité)


class AccountForm(AccessibleFormMixin, forms.ModelForm):
    """Création et modification d'un compte d'agent (e-mail, nom, rôle, périmètre, coordonnées).

    Connexion par l'annuaire (section 9.2) : à la création, et seulement si la fonction est activée, deux
    champs HORS modèle s'ajoutent (« Mode de connexion », « Adresse dans l'annuaire »). La source et
    l'identifiant d'annuaire ne sont JAMAIS dans Meta.fields, donc jamais dans les champs écrits par save() :
    une modification ordinaire ne peut pas les réécrire à partir d'une copie périmée. Pour un compte de
    l'annuaire, la vue les pose ensuite avec accounts.services.switch_auth_source.
    """

    class Meta:
        model = StaffUser
        fields = [
            "email",
            "full_name",
            "profile",
            "teacher",
            "all_teachers",
            "perimeter",
            "extra_managed",
            "can_edit_texts",
        ]
        field_classes = {
            "teacher": TeacherChoiceField,
            "profile": ProfileChoiceField,
            "perimeter": TeacherMultipleChoiceField,
            "extra_managed": TeacherMultipleChoiceField,
        }
        labels = {
            "email": "Adresse e-mail professionnelle",
            "full_name": "Nom complet",
            "profile": "Profil",
            "teacher": "Professeur associé",
            # Audit ux-agents#7 : « Tous les professeurs » seul ne disait pas ce qui était accordé. Le titre suit le
            # rôle choisi (ALL_TEACHERS_LABELS, adapté aussi par administration/static/administration/admin.js).
            "all_teachers": "Agendas",
            "perimeter": "Agendas choisis",
            "extra_managed": "Agendas qu'il gère en plus",
            "can_edit_texts": "Modifier les textes du site",
        }
        help_texts = {
            "email": (
                "C'est l'identifiant de connexion. L'invitation à créer son mot de passe est envoyée à cette adresse."
            ),
            "full_name": "Prénom et nom, tels qu'ils apparaîtront dans l'application.",
            # Version 1.2.0 : les droits se règlent par profil (Comptes → Profils), coordonnées des familles comprises.
            "profile": (
                "Ce que la personne peut voir et modifier, élément par élément (rendez-vous, disponibilités, "
                "coordonnées des familles, statistiques). Les profils se règlent dans Comptes → Profils."
            ),
            "teacher": (
                "Obligatoire avec un profil qui modifie «\u00a0son agenda\u00a0» (professeur)\u00a0: c'est l'agenda "
                "sur "
                "lequel la personne arrive."
            ),
            # all_teachers : aide d'une phrase par rôle, posée dans __init__ (ALL_TEACHERS_HELP).
            "perimeter": f"À cocher avec «\u00a0{CHOSEN_AGENDAS}\u00a0».",
            "extra_managed": (
                "Pour un compte Professeur\u00a0: agendas de collègues dont il gère aussi les rendez-vous."
            ),
            "can_edit_texts": (
                "Titres et phrases des pages des familles, e-mails qu'elles reçoivent, motifs d'annulation et message "
                "d'information (Réglages → Textes du site). Ce qui est enregistré s'affiche aussitôt à toutes les "
                "familles."
            ),
        }
        widgets = {
            "email": forms.EmailInput(attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}),
            "full_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "all_teachers": AllAgendasWidget,
            "perimeter": forms.CheckboxSelectMultiple,
            "extra_managed": forms.CheckboxSelectMultiple,
        }
        error_messages = {
            "email": {
                "required": "Indiquez l'adresse e-mail professionnelle de l'agent.",
                "invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.",
            },
            "full_name": {"required": "Indiquez le nom complet de l'agent."},
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        # État du compte AVANT toute modification : sert aux garde-fous et au journal.
        self.original = {"pk": self.instance.pk, "role": self.instance.role, "is_active": self.instance.is_active}
        if self.instance.pk is None and not self.initial.get("profile"):
            # Nouveau compte : le profil Lecteur (le moins de droits) est proposé, jamais l'administration.
            self.initial["profile"] = default_profile_pk()
        self.before = account_snapshot(self.instance)
        self.fields["teacher"].empty_label = "Aucun"
        self.fields["profile"].empty_label = None
        self.fields["profile"].required = True
        self.fields["profile"].error_messages["required"] = "Choisissez le profil de la personne."
        self.fields["profile"].more_help = PROFILE_MORE_HELP
        restricted = acting_user is not None and not permissions.is_admin(acting_user)
        account = self.instance
        if restricted and account.pk is not None and not permissions.can_manage_account(acting_user, account):
            # Compte hors de sa portée (administrateur, DPO…) : affiché en consultation seule avec son vrai profil ;
            # la vue refuse tout envoi.
            restricted = False
        if restricted:
            # Version 1.4.0 : un gestionnaire ne donne qu'un profil qui n'a pas plus de droits que le sien (jamais
            # Administrateur ni DPO, choix du propriétaire). clean() le revérifie.
            allowed = [p.pk for p in Profile.objects.all() if permissions.can_assign_profile(acting_user, p)]
            self.fields["profile"].queryset = Profile.objects.filter(pk__in=allowed)
            if self.instance.pk is None and self.initial.get("profile") not in allowed:
                self.initial["profile"] = next(iter(allowed), None)
        self.fields["teacher"].more_help = TEACHER_MORE_HELP
        # Audit UTI-03 : le professeur associé est obligatoire avec un profil « Le sien » ; « (facultatif) » disparaît
        # alors du libellé (admin.js le suit quand le profil change).
        self.fields["teacher"].optional_unless_role = Role.PROFESSOR
        self.fields["teacher"].hide_optional = self.current_role() == Role.PROFESSOR
        self._describe_all_teachers()
        # Entrée de l'annuaire trouvée par clean() à la création d'un compte de l'annuaire (sinon None).
        self.directory_entry = None
        # Compte Microsoft (OIDC) : identifiant épinglé calculé par clean() à la création (sinon "").
        self.oidc_external_id = ""
        creation = self.original["pk"] is None
        if creation and (account_services.directory_enabled() or account_services.oidc_enabled()):
            self._add_directory_fields()
        elif self.instance.auth_source == Source.OIDC:
            self.fields["email"].help_text = (
                "C'est l'adresse où part l'e-mail d'activation. La modifier ne change pas le compte Microsoft relié "
                "à ce compte."
            )
        elif not self.instance.is_local:
            self.fields["email"].help_text = (
                "C'est l'identifiant de connexion, et l'adresse où part l'e-mail d'activation. La modifier ne change "
                "pas l'entrée de l'annuaire reliée à ce compte."
            )

    def current_role(self):
        """Rôle (déduit du profil) à l'affichage : celui du profil envoyé, sinon pré-rempli, sinon celui du compte."""
        if self.is_bound:
            chosen = self.data.get(self.add_prefix("profile"), "")
        else:
            chosen = self.initial.get("profile") or self.instance.profile_id
        profile = Profile.objects.filter(pk=chosen).first() if str(chosen or "").isdigit() else None
        return profile.derived_role if profile is not None else self.instance.role

    def _describe_all_teachers(self):
        """Titre et aide du choix « Tous les agendas » · « Ces agendas seulement » selon le rôle (audit ux-agents#7).

        Le titre de départ suit le rôle affiché ; le script de la page le change quand on choisit un autre rôle
        (attributs data-label-* des boutons radio). L'aide donne une phrase par rôle ; le script ne garde que celle
        du rôle choisi (attributs data-visible-for, comme les autres blocs de la page). Sans script, les trois phrases
        restent lisibles, chacune précédée de son rôle."""
        field = self.fields["all_teachers"]
        role = self.current_role()
        field.label = ALL_TEACHERS_LABELS.get(role, field.label)
        field.widget.attrs.update(
            {f"data-label-{name}": label for name, label in ALL_TEACHERS_LABELS.items()}
            | {"data-label-default": self._meta.labels["all_teachers"]}
        )
        field.help_text = format_html(
            "".join('<span class="role-help" data-visible-for="{}">{}</span>' for _ in ALL_TEACHERS_HELP),
            *[item for pair in ALL_TEACHERS_HELP.items() for item in pair],
        )

    def _add_directory_fields(self):
        """Les deux champs hors modèle de la création d'un compte (section 9.2). Fonction désactivée : ils
        n'existent pas, et une valeur postée pour eux est simplement ignorée."""
        enabled = enabled_auth_modes()
        # L'aide ne cite que les modes activés. Pour un compte Microsoft, l'adresse n'est pas l'identifiant de
        # connexion (il se connecte chez Microsoft) : elle ne sert qu'à l'e-mail d'activation.
        if not enabled[Source.OIDC]:
            self.fields["email"].help_text = (
                "C'est l'identifiant de connexion. L'invitation (compte local) ou l'e-mail d'activation (compte de "
                "l'annuaire) est envoyé à cette adresse."
            )
        elif not enabled[Source.LDAP]:
            self.fields["email"].help_text = (
                "C'est l'identifiant de connexion d'un compte local. L'invitation (compte local) ou l'e-mail "
                "d'activation (compte Microsoft) est envoyé à cette adresse."
            )
        else:
            self.fields["email"].help_text = (
                "C'est l'identifiant de connexion d'un compte local ou de l'annuaire. L'invitation (compte local) ou "
                "l'e-mail d'activation (compte de l'annuaire ou Microsoft) est envoyé à cette adresse."
            )
        add_connection_fields(self)

    @property
    def asks_auth_mode(self):
        """Vrai si le formulaire propose le mode de connexion (création, fonction activée)."""
        return "auth_mode" in self.fields

    # --- Validation ---------------------------------------------------------

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        same = StaffUser.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if same.exists():
            raise ValidationError(EMAIL_TAKEN)
        return email

    def clean_full_name(self):
        name = " ".join(self.cleaned_data["full_name"].split())
        if not name:
            raise ValidationError("Indiquez le nom complet de l'agent.")
        return name

    def clean(self):
        cleaned = super().clean()
        profile = cleaned.get("profile")
        if profile is None:
            return cleaned
        # Version 1.2.0 : le rôle et le droit aux coordonnées découlent du profil choisi (StaffUser.save les recopie) ;
        # ils restent dans cleaned_data pour les garde-fous et la vue (preuve récente pour un accès complet).
        role = cleaned["role"] = profile.derived_role
        cleaned["contacts_scope"] = profile.contacts_scope
        teacher = cleaned.get("teacher")
        if self.acting_user is not None and not permissions.can_assign_profile(self.acting_user, profile):
            self.add_error(
                "profile",
                f"Vous ne pouvez pas donner le profil «{NBSP}{profile.name}{NBSP}» : il a plus de droits que le "
                "vôtre. Demandez-le à un administrateur.",
            )
            return cleaned

        # Cohérence entre le profil et les autres champs.
        if role == Role.PROFESSOR and not teacher and "teacher" not in self.errors:
            # Audit UTI-03 : un professeur qui n'existe pas encore n'est pas dans la liste. Le gabarit montre, sous le
            # champ, où le créer (création d'un compte, avec les droits) ; le message reste neutre.
            self.add_error(
                "teacher",
                f"Un compte avec le profil «{NBSP}{profile.name}{NBSP}» doit être associé à un professeur\u00a0: "
                "choisissez son agenda.",
            )

        # Les champs qui ne concernent pas le rôle choisi sont remis à leur valeur neutre : ainsi la base
        # ne garde jamais de réglage « fantôme » qui prendrait effet à un futur changement de rôle.
        if role == Role.ADMIN:
            cleaned["all_teachers"] = True
        if cleaned.get("all_teachers", True):
            cleaned["perimeter"] = Teacher.objects.none()
        elif role in (Role.READER, Role.MANAGER) and not cleaned.get("perimeter") and "perimeter" not in self.errors:
            self.add_error(
                "perimeter",
                f"Cochez au moins un agenda, ou choisissez «{NBSP}{ALL_AGENDAS}{NBSP}».",
            )
        if role != Role.PROFESSOR:
            cleaned["extra_managed"] = Teacher.objects.none()
        if role != Role.ADMIN:
            cleaned["can_edit_texts"] = False  # droit réservé aux administrateurs
        elif teacher and cleaned.get("extra_managed") is not None:
            cleaned["extra_managed"] = cleaned["extra_managed"].exclude(pk=teacher.pk)
        if role == Role.PROFESSOR and teacher and cleaned.get("perimeter") is not None:
            # Son propre agenda est toujours visible : le cocher dans « Professeurs concernés » ne sert à rien.
            cleaned["perimeter"] = cleaned["perimeter"].exclude(pk=teacher.pk)
        self._check_agendas_within_actor(cleaned)

        # Garde-fou : dernier administrateur, auto-rétrogradation (revérifié au moment d'enregistrer).
        if self.original["pk"]:
            try:
                check_admin_guard(
                    pk=self.original["pk"],
                    role=self.original["role"],
                    is_active=self.original["is_active"],
                    new_role=role,
                    new_active=self.original["is_active"],
                    acting_user=self.acting_user,
                )
            except GuardError as error:
                self.add_error("profile", str(error))

        if cleaned.get("auth_mode") == Source.LDAP:
            self._clean_directory_entry(cleaned)
        elif cleaned.get("auth_mode") == Source.OIDC:
            # L'identifiant saisi doit être valable et libre.
            self.oidc_external_id = find_oidc_id(self, "oidc_subject", cleaned.get("oidc_subject"))
        return cleaned

    def _check_agendas_within_actor(self, cleaned):
        """Version 1.4.0 : un gestionnaire qui ne voit pas tous les agendas ne donne accès qu'aux agendas qu'il voit."""
        actor = self.acting_user
        if actor is None or permissions.is_admin(actor) or actor.all_teachers:
            return
        if cleaned.get("all_teachers", True):
            self.add_error(
                "all_teachers",
                f"Vous ne voyez pas tous les agendas : choisissez «{NBSP}{CHOSEN_AGENDAS}{NBSP}» et cochez des "
                "agendas que vous voyez.",
            )
            return
        seen = permissions.perimeter_teacher_ids(actor)
        chosen = set()
        for name in ("perimeter", "extra_managed"):
            if cleaned.get(name) is not None:
                chosen |= set(cleaned[name].values_list("pk", flat=True))
        if cleaned.get("teacher"):
            chosen.add(cleaned["teacher"].pk)
        if not chosen <= seen:
            self.add_error(None, "Vous ne pouvez donner accès qu'aux agendas que vous voyez vous-même.")

    def _clean_directory_entry(self, cleaned):
        """Création d'un compte de l'annuaire (section 9.2) : l'entrée est cherchée dans l'annuaire avec l'adresse
        indiquée (ou l'adresse e-mail du compte), et doit pouvoir être reliée. Depuis la version 1.1.0, un
        administrateur peut aussi être un compte de l'annuaire. Une modification ordinaire, elle, n'interroge jamais
        l'annuaire."""
        if self.errors:
            return  # l'annuaire n'est interrogé que pour un formulaire par ailleurs correct
        address = cleaned.get("directory_address") or cleaned["email"]
        self.directory_entry = find_directory_entry(self, "directory_address", address)

    def explain_conflict(self):
        """À appeler après un refus de la base (IntegrityError) à l'enregistrement.

        Entre la vérification et l'enregistrement, un autre administrateur a pu prendre la même adresse e-mail, ou
        relier la même entrée de l'annuaire (ou le même compte Microsoft) à un autre compte. Ajoute l'erreur qui
        l'explique et renvoie True ; renvoie False si la cause est inconnue (l'appelant laisse alors l'erreur
        remonter : elle signale un défaut à corriger).
        """
        others = StaffUser.objects.exclude(pk=self.original["pk"])
        if others.filter(email__iexact=self.cleaned_data["email"]).exists():
            self.add_error("email", EMAIL_TAKEN)
            return True
        entry = self.directory_entry
        if entry is not None and others.filter(auth_source=Source.LDAP, external_id=entry.external_id).exists():
            self.add_error("directory_address", account_services.ENTRY_ALREADY_LINKED)
            return True
        if self.oidc_external_id and others.filter(auth_source=Source.OIDC, external_id=self.oidc_external_id).exists():
            self.add_error("oidc_subject", account_services.OIDC_ID_ALREADY_LINKED)
            return True
        return False

    # --- Enregistrement -----------------------------------------------------

    def save(self, commit=True):
        """À appeler dans une transaction : le garde-fou est revérifié avec verrouillage avant d'écrire."""
        if self.original["pk"] and self.acting_user is not None and not permissions.is_admin(self.acting_user):
            # Version 1.4.0 : le compte a pu recevoir entre-temps un profil que le gestionnaire ne gère pas.
            current = StaffUser.objects.select_for_update().get(pk=self.original["pk"])
            if not permissions.can_manage_account(self.acting_user, current):
                raise GuardError(
                    "Ce compte vient de recevoir un profil que vous ne gérez pas : rien n'a été enregistré."
                )
        if self.original["pk"]:
            check_admin_guard(
                pk=self.original["pk"],
                role=self.original["role"],
                is_active=self.original["is_active"],
                new_role=self.cleaned_data["role"],
                new_active=self.original["is_active"],
                acting_user=self.acting_user,
                lock=True,
            )
        elif self.instance._state.adding:
            # Pas de mot de passe à la création : la personne le choisit via le lien d'invitation.
            self.instance.set_unusable_password()
        if not commit:
            return super().save(commit=False)
        account = super().save(commit=False)
        if self.original["pk"]:
            # On n'écrit QUE les champs du formulaire : une connexion ou un échec de connexion survenu pendant
            # la saisie (compteur d'échecs, dernière connexion…) ne doit pas être écrasé par une copie périmée.
            names = [name for name in self._meta.fields if name not in ("perimeter", "extra_managed")]
            account.save(update_fields=names)
        else:
            account.save()
        self.save_m2m()
        return account


class AccountFilterForm(forms.Form):
    """Recherche et filtres de la liste des comptes (formulaire GET : il ne modifie rien).

    États : noms 18, 21 et 22 du choix du propriétaire (« Désactivé », « Invitation en attente », « Bloqué »), pour
    tous les modes de connexion (l'e-mail d'activation d'un compte de l'annuaire est aussi une invitation)."""

    STATES = [
        ("", "Tous les états"),
        ("active", "Actifs"),
        ("inactive", "Désactivés"),
        ("invited", "Invitation en attente"),
        ("locked", "Bloqués"),
        ("no_mfa", "Double authentification à configurer"),
    ]

    q = forms.CharField(
        label="Rechercher un agent",
        max_length=100,
        required=False,
        help_text="",
        widget=forms.TextInput(attrs={"type": "search", "autocomplete": "off"}),
    )
    profile = forms.ModelChoiceField(
        label="Profil", queryset=Profile.objects.all(), required=False, empty_label="Tous les profils"
    )
    state = forms.ChoiceField(label="État", choices=STATES, required=False)


class DirectoryLinkForm(AccessibleFormMixin, forms.Form):
    """Page « Relier à l'annuaire » (section 9.3) : passer un compte local à l'annuaire, ou relier de nouveau un
    compte de l'annuaire (entrée recréée, migration de l'annuaire, mauvais rattachement).

    L'entrée trouvée (identifiant et nom affiché) est gardée dans `self.entry` ; c'est la vue qui fait la bascule.
    """

    address = forms.EmailField(
        label="Adresse dans l'annuaire",
        max_length=254,
        help_text=(
            "L'adresse de l'agent telle qu'elle est enregistrée dans l'annuaire de la collectivité. "
            "Préremplie avec l'adresse e-mail du compte."
        ),
        error_messages={
            "required": "Indiquez l'adresse de l'agent dans l'annuaire.",
            "invalid": "Saisissez une adresse valide, par exemple prenom.nom@exemple.fr.",
        },
        widget=forms.EmailInput(attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}),
    )
    reset_mfa = forms.BooleanField(
        label="Réinitialiser aussi la double authentification (recommandé si la personne derrière l'entrée a changé)",
        required=False,
        help_text=(
            "La personne devra alors enregistrer de nouveau son téléphone, grâce au lien d'activation qu'elle "
            "recevra par e-mail."
        ),
    )

    def __init__(self, *args, account, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        self.entry = None
        self.initial.setdefault("address", account.email)
        # Cochée par défaut pour un nouveau rattachement : la personne derrière l'entrée a peut-être changé.
        self.initial.setdefault("reset_mfa", not account.is_local)

    def clean(self):
        cleaned = super().clean()
        if not self.errors:
            self.entry = find_directory_entry(self, "address", cleaned["address"], account_pk=self.account.pk)
        return cleaned


class OidcLinkForm(AccessibleFormMixin, forms.Form):
    """Page « Relier au compte Microsoft » (connexion OIDC) : l'« ID d'objet » de l'agent, fourni par la DSI.

    L'identifiant épinglé calculé est gardé dans `self.external_id` ; c'est la vue qui fait la bascule. Un nouvel
    identifiant réinitialise toujours la double authentification (accounts.services.switch_auth_source).
    """

    def __init__(self, *args, account, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        self.external_id = ""
        self.fields["subject"] = oidc_subject_field(required=True)
        self._link_fields()

    def clean(self):
        cleaned = super().clean()
        if not self.errors:
            self.external_id = find_oidc_id(self, "subject", cleaned.get("subject"), account_pk=self.account.pk)
        return cleaned


# ---------------------------------------------------------------------------
# Professeurs
# ---------------------------------------------------------------------------

# Rapport de contraste minimal (WCAG 2.2, niveau AA) pour du texte courant.
MIN_CONTRAST = 4.5


def relative_luminance(hex_color):
    """Luminance relative d'une couleur « #rrggbb » (formule WCAG)."""
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(color_a, color_b):
    """Rapport de contraste WCAG entre deux couleurs « #rrggbb » (de 1 à 21)."""
    lighter, darker = sorted((relative_luminance(color_a), relative_luminance(color_b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class ColorInput(forms.TextInput):
    """Sélecteur de couleur du navigateur ; sans lui, la couleur se saisit comme #76546e."""

    input_type = "color"


class TeacherForm(AccessibleFormMixin, forms.ModelForm):
    """Fiche d'un professeur existant : nom, discipline, couleur, notifications.

    Choix du propriétaire (version 0.7.0-rc2) : chaque réglage a un seul endroit. L'ordre se change sur la page
    « Changer l'ordre » (views_teachers.teacher_order), la durée d'un rendez-vous dans les Disponibilités (section
    #duree ; la fiche l'affiche avec un lien « Changer »), la présence dans la réservation par le bouton « Retirer de
    la réservation » / « Remettre dans la réservation » (views_teachers.teacher_toggle). Ces trois champs ne sont donc
    plus dans ce formulaire : une valeur envoyée pour eux est ignorée. À la création (TeacherCreateForm), la durée et
    « Réservation ouverte aux familles » restent demandés."""

    class Meta:
        model = Teacher
        fields = [
            "display_name",
            "discipline",
            "color",
            "notification_email",
            "notify_each_event",
            "notify_daily_digest",
            "digest_hour",
        ]
        labels = {
            "display_name": "Nom affiché",
            "discipline": "Discipline",
            "default_duration": "Durée d'un rendez-vous (minutes)",
            "color": "Couleur de repérage",
            "active": "Réservation ouverte aux familles",
            "notification_email": "Adresse e-mail de notification",
            "notify_each_event": "Un e-mail à chaque rendez-vous pris, déplacé ou annulé",
            "notify_daily_digest": "Un récapitulatif quotidien",
            "digest_hour": "Heure d'envoi du récapitulatif (0 à 23)",
        }
        help_texts = {
            "display_name": "Le nom que les familles voient, par exemple «\u00a0Alice Martin\u00a0».",
            "discipline": "Par exemple «\u00a0Violon\u00a0» ou «\u00a0Formation musicale\u00a0».",
            "default_duration": (
                "De 5 à 240 minutes. C'est la durée des créneaux proposés aux familles\u00a0; elle se change ensuite "
                "dans ses Disponibilités."
            ),
            "color": (
                "Repère dans l'agenda et dans la légende. Le texte blanc doit rester lisible sur cette couleur "
                f"(contraste d'au moins 4,5{NBSP}:{NBSP}1)."
            ),
            "active": "",
            "notification_email": "Sans adresse, aucun e-mail n'est envoyé à ce professeur.",
            "notify_each_event": "",
            "notify_daily_digest": "",
            "digest_hour": "Heure de Paris. Utilisée seulement si le récapitulatif quotidien est coché.",
        }
        widgets = {
            "color": ColorInput,
            "notification_email": forms.EmailInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
        }
        error_messages = {"display_name": {"required": "Indiquez le nom du professeur."}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.before = teacher_snapshot(self.instance)
        self.fields["digest_hour"].widget.attrs.update({"min": "0", "max": "23"})
        if "default_duration" in self.fields:
            self.fields["default_duration"].widget.attrs.update({"min": "5", "max": "240"})
        domains = mail_service.notification_domains()
        if domains:
            self.fields["notification_email"].help_text += (
                f" Adresses acceptées\u00a0: celles qui se terminent par {mail_service.domains_label(domains)} "
                f"(«{NBSP}Domaines autorisés{NBSP}», page «{NBSP}Informations aux familles{NBSP}» de "
                f"«{NBSP}Données et sécurité{NBSP}»)."
            )

    def clean_display_name(self):
        name = " ".join(self.cleaned_data["display_name"].split())
        if not name:
            raise ValidationError("Indiquez le nom du professeur.")
        return name

    def clean_notification_email(self):
        """Adresse hors des domaines autorisés (réglage « Domaines autorisés ») refusée : les e-mails citent le nom
        des élèves.

        Seule une adresse saisie ou modifiée est contrôlée. Une adresse déjà enregistrée avant le réglage des domaines
        n'empêche pas d'enregistrer les autres champs (nom, couleur, durée) : rien ne lui est envoyé, et la fiche le
        signale au-dessus du champ (relecture de rgpd-donnees#1).
        """
        address = (self.cleaned_data.get("notification_email") or "").strip()
        stored = (self.instance.notification_email or "") if self.instance.pk else ""
        if address and address.lower() == stored.strip().lower():
            return address
        domains = mail_service.notification_domains()
        if address and not mail_service.domain_allowed(address, domains):
            raise ValidationError(
                "Cette adresse n'est pas dans les domaines autorisés pour les notifications\u00a0: "
                f"indiquez une adresse qui se termine par {mail_service.domains_label(domains)}, ou laissez vide."
            )
        return address

    def clean_color(self):
        color = self.cleaned_data["color"].strip().lower()
        # Le modèle vérifie le format plus tard seulement : on le contrôle ici avant de calculer le contraste.
        if not re.fullmatch(r"#[0-9a-f]{6}", color):
            raise ValidationError("Choisissez une couleur au format #RRGGBB, par exemple #76546e.")
        ratio = contrast_ratio(color, "#ffffff")
        if ratio < MIN_CONTRAST:
            shown = f"{ratio:.1f}".replace(".", ",")
            raise ValidationError(
                f"Cette couleur est trop claire\u00a0: le texte blanc y serait difficile à lire "
                f"(contraste de {shown}{NBSP}:{NBSP}1, il faut au moins 4,5{NBSP}:{NBSP}1). "
                "Choisissez une couleur plus foncée."
            )
        return color


class TeacherCreateForm(TeacherForm):
    """Ajout d'un professeur AVEC son compte de l'espace agents : sans compte, le professeur ne pourrait ni voir ni
    gérer ses rendez-vous. Le compte (rôle Professeur, relié à ce professeur) reçoit une invitation par e-mail.

    Version 1.1.0 : si l'annuaire (ou Microsoft) est activé, la page demande aussi le « Mode de connexion » du
    nouveau compte, comme « Créer un compte » (mêmes champs : add_connection_fields). Compte de l'annuaire : l'entrée
    est cherchée à l'enregistrement (directory_entry), puis la vue relie le compte (switch_auth_source), qui envoie
    l'e-mail d'activation au lieu de l'invitation.

    Personne qui a déjà un compte (même adresse) : la page propose de lui relier ce professeur (case « Relier ce
    professeur à ce compte », `existing_account`) au lieu d'en créer un autre. Avant, elle renvoyait vers « Comptes »,
    où le rôle Professeur demande un professeur… qu'on ne pouvait pas créer sans nouveau compte.

    La durée d'un rendez-vous et « Réservation ouverte aux familles » se choisissent ici (ensuite : Disponibilités, et
    le bouton « Retirer de la réservation » / « Remettre dans la réservation »). Le nouveau professeur passe en dernier
    dans l'ordre proposé aux familles (« Changer l'ordre » pour le déplacer)."""

    class Meta(TeacherForm.Meta):
        fields = [
            "display_name",
            "discipline",
            "default_duration",
            "color",
            "active",
            "notification_email",
            "notify_each_event",
            "notify_daily_digest",
            "digest_hour",
        ]

    account_email = forms.EmailField(
        label="Adresse e-mail professionnelle du professeur",
        max_length=254,
        help_text=(
            "Identifiant de connexion à l'espace agents. Une invitation y est envoyée pour choisir le mot de passe."
        ),
        error_messages={
            "required": "Indiquez l'adresse e-mail du professeur\u00a0: elle sert à créer son compte.",
            "invalid": "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.",
        },
        widget=forms.EmailInput(attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false"}),
    )
    account_all_teachers = forms.BooleanField(
        label="Voir aussi tous les agendas de ses collègues (sans les gérer)",
        required=False,
        help_text="Décoché\u00a0: il ne voit que son propre agenda. Réglable ensuite dans «\u00a0Comptes\u00a0».",
    )
    account_contacts = forms.ChoiceField(
        label="Coordonnées des familles",
        choices=[
            (Scope.OWN, "Coordonnées de ses rendez-vous (pour joindre une famille)"),
            (Scope.NONE, "Aucune coordonnée"),
        ],
        initial=Scope.OWN,
        widget=forms.RadioSelect,
    )
    link_account = forms.BooleanField(
        label="Relier ce professeur à ce compte",
        required=False,
        help_text=(
            "La personne garde son compte et son mot de passe\u00a0: aucune invitation n'est envoyée. Un compte "
            "Lecteur devient Professeur, avec les deux choix ci-dessous\u00a0; un administrateur ou un gestionnaire "
            "garde son rôle et ses droits."
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Compte qui a déjà l'adresse saisie, sans professeur associé (clean_account_email) : à relier si la case
        # « Relier ce professeur à ce compte » est cochée.
        self.existing_account = None
        # Nouveau compte de l'annuaire : l'entrée trouvée par clean() ; compte Microsoft : l'identifiant épinglé.
        self.directory_entry = None
        self.oidc_external_id = ""
        add_connection_fields(self)
        if self.asks_auth_mode:
            # Seules les connexions activées sont citées (rien de l'annuaire si seul Microsoft l'est, et inversement).
            enabled = enabled_auth_modes()
            labels = {Source.LDAP: "de l'annuaire", Source.OIDC: "Microsoft"}
            others = " ou ".join(label for source, label in labels.items() if enabled[source])
            self.fields["account_email"].help_text = (
                "Identifiant de connexion à l'espace agents. L'invitation (compte local) ou l'e-mail d'activation "
                f"(compte {others}) y est envoyé."
            )
        # Un nouveau professeur passe en dernier (move_item renumérote ensuite 1, 2, 3…).
        last = Teacher.objects.aggregate(last=Max("position"))["last"]
        self.instance.position = 0 if last is None else last + 1
        # Audit ux-agents#13 : un nouveau professeur n'a encore aucun horaire. Proposé aussitôt aux familles, il
        # apparaît sur la page publique sans aucun créneau. Relecture 1 : la case reste COCHÉE par défaut, comme
        # avant (consigne du propriétaire : un réglage qui restreint garde le comportement actuel) ; l'aide dit quand
        # la décocher, et le badge « Aucun horaire », l'accueil de l'administration et le bandeau des disponibilités
        # rappellent l'étape suivante. Décochée, le bouton « Remettre … dans la réservation » est en haut de la page de
        # ses disponibilités (affiché tout de suite, avant tout horaire). Aide sans accord : le genre du professeur
        # n'est pas connu.
        self.fields["active"].help_text = (
            "Cochée, son nom apparaît tout de suite dans la liste des professeurs que voient les familles, même sans "
            "horaire (elles ne peuvent réserver qu'une fois ses horaires ajoutés). Pour ouvrir la réservation plus "
            "tard, décochez-la\u00a0: la fiche restera «\u00a0Hors réservation\u00a0» jusqu'à ce que vous "
            "choisissiez «\u00a0Remettre dans la réservation\u00a0» en haut de la fiche."
        )
        # Audit ux-agents#8 : à la création, un champ vide n'empêche pas les e-mails, l'adresse du compte est recopiée
        # (views_admin.teacher_create). L'aide de la fiche d'un professeur existant (« Sans adresse, aucun e-mail… »)
        # serait fausse ici ; c'est cette aide-ci, reliée au champ, qu'entend un lecteur d'écran.
        domains = mail_service.notification_domains()
        if domains:
            label = mail_service.domains_label(domains)
            self.fields["notification_email"].help_text = (
                f"Adresses acceptées\u00a0: celles qui se terminent par {label}. Laissée vide, l'adresse du compte "
                "ci-dessus est utilisée si elle en fait partie."
            )
        else:
            self.fields["notification_email"].help_text = (
                "Laissée vide, l'adresse du compte ci-dessus est utilisée\u00a0: le professeur reçoit ses "
                "notifications dans sa boîte."
            )

    def clean_account_email(self):
        email = self.cleaned_data["account_email"].strip().lower()
        account = StaffUser.objects.select_related("teacher").filter(email__iexact=email).first()
        if account is not None and account.teacher_id:
            raise ValidationError(
                f"{EMAIL_TAKEN} Ce compte est déjà relié au professeur «{NBSP}{account.teacher.display_name}{NBSP}»"
                f"\u00a0: un compte ne se relie qu'à un seul professeur. Choisissez une autre adresse, ou changez son "
                f"professeur associé dans «{NBSP}Comptes{NBSP}»."
            )
        self.existing_account = account
        return email

    @property
    def asks_auth_mode(self):
        """Vrai si la page propose le mode de connexion du nouveau compte (annuaire ou Microsoft activé)."""
        return "auth_mode" in self.fields

    def clean(self):
        cleaned = super().clean()
        account = self.existing_account
        if account is not None and not cleaned.get("link_account"):
            self.add_error(
                "account_email",
                f"{EMAIL_TAKEN} C'est celui de {account.full_name} ({account.get_role_display()}). Pour lui relier "
                f"ce professeur, cochez «{NBSP}Relier ce professeur à ce compte{NBSP}» juste en dessous, puis "
                "enregistrez.",
            )
        if account is not None:
            return cleaned  # compte existant relié : il garde son mode de connexion, le choix est ignoré
        mode = cleaned.get("auth_mode")
        if mode == Source.OIDC:
            self.oidc_external_id = find_oidc_id(self, "oidc_subject", cleaned.get("oidc_subject"))
        elif mode == Source.LDAP and not self.errors and cleaned.get("account_email"):
            # L'annuaire n'est interrogé que pour un formulaire par ailleurs correct (comme « Créer un compte »).
            address = cleaned.get("directory_address") or cleaned["account_email"]
            self.directory_entry = find_directory_entry(self, "directory_address", address)
        return cleaned

    def explain_conflict(self):
        """Après un refus de la base (IntegrityError) : adresse prise, ou entrée de l'annuaire (compte Microsoft)
        reliée entre-temps à un autre compte. Ajoute l'erreur qui l'explique."""
        entry = self.directory_entry
        def taken(source, external_id):
            return bool(external_id) and StaffUser.objects.filter(auth_source=source, external_id=external_id).exists()

        if entry is not None and taken(Source.LDAP, entry.external_id):
            self.add_error("directory_address", account_services.ENTRY_ALREADY_LINKED)
        elif taken(Source.OIDC, self.oidc_external_id):
            self.add_error("oidc_subject", account_services.OIDC_ID_ALREADY_LINKED)
        else:
            self.add_error("account_email", EMAIL_TAKEN)


def teacher_snapshot(teacher):
    """Valeurs d'un professeur suivies dans le journal."""
    if not teacher.pk:
        return {}
    return {
        "display_name": teacher.display_name,
        "discipline": teacher.discipline,
        "default_duration": teacher.default_duration,
        "color": teacher.color,
        "active": "oui" if teacher.active else "non",
        "position": teacher.position,
        "notification_email": teacher.notification_email,
        "notify_each_event": "oui" if teacher.notify_each_event else "non",
        "notify_daily_digest": "oui" if teacher.notify_daily_digest else "non",
        "digest_hour": teacher.digest_hour,
    }


# ---------------------------------------------------------------------------
# Liste des instruments
# ---------------------------------------------------------------------------


class ListItemForm(AccessibleFormMixin, forms.Form):
    """Ajout (libellé seul) ou modification (libellé + actif) d'un instrument.

    Un instrument retiré de la liste (champ `retired`, caché de la page) ne compte pas comme un doublon : ajouter
    son libellé le remet dans la liste (la vue le retrouve avec `retired_match`), et renommer un autre instrument
    avec ce libellé le remplace.
    """

    name = forms.CharField(
        label="Libellé",
        max_length=80,
        error_messages={"required": "Indiquez un libellé."},
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    active = forms.BooleanField(
        label="Proposé dans le formulaire de réservation",
        required=False,
        help_text="Décochez pour retirer cet instrument du formulaire, sans toucher aux rendez-vous existants.",
    )

    def __init__(self, *args, model, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.model = model
        self.instance = instance
        if instance is None:
            del self.fields["active"]  # une valeur ajoutée est active d'emblée
        else:
            self.initial.setdefault("name", instance.name)
            self.initial.setdefault("active", instance.active)

    def clean_name(self):
        """Libellé sans espaces en trop, refusé s'il est déjà dans la liste, même écrit autrement.

        Même comparaison que partout (core.instruments.comparable_label) : « Flute » est refusé à côté de « Flûte ».
        Changer seulement l'écriture d'une valeur (« Flute » → « FLUTE ») reste permis même si une autre ligne s'écrit
        presque pareil (« Flûte », doublon laissé par une ancienne version) : ce n'est pas un nouveau doublon. Seul
        le même libellé à la casse près est alors refusé, comme avant.
        """
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise ValidationError("Indiquez un libellé.")
        others = self.model.objects.filter(retired=False)
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if self.instance is not None and comparable_label(name) == comparable_label(self.instance.name):
            candidates = others.filter(name__iexact=name)
        else:
            candidates = same_label(others, name)
        same = candidates.order_by("position", "pk").first()
        if same is None:
            return name
        if same.name == name:
            raise ValidationError("Ce libellé existe déjà dans la liste.")
        raise ValidationError(
            f"Ce libellé existe déjà dans la liste, écrit «\u00a0{same.name}\u00a0»\u00a0: pour changer son "
            "écriture, choisissez «\u00a0Modifier\u00a0» sur sa ligne."
        )

    def retired_match(self):
        """Instrument retiré de la liste qui porte déjà ce libellé (même écrit autrement), ou None."""
        same = self.model.objects.filter(retired=True)
        if self.instance is not None:
            same = same.exclude(pk=self.instance.pk)
        return same_label(same, self.cleaned_data["name"]).order_by("pk").first()


# ---------------------------------------------------------------------------
# Réglages du site (une page par sujet)
# ---------------------------------------------------------------------------

# Origine autorisée à intégrer la réservation : « https://domaine » avec port facultatif,
# sans chemin, sans joker, sans espace. Cette valeur est copiée dans l'en-tête de sécurité
# `frame-ancestors` : une validation stricte empêche d'y glisser autre chose qu'un site.
ORIGIN_PATTERN = re.compile(
    r"^https://(?P<host>(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62})(?::(?P<port>[0-9]{1,5}))?$"
)
MAX_ORIGINS = 20
PHONE_PATTERN = re.compile(r"^[0-9+().\s-]{6,40}$")


def normalize_origin(line):
    """Origine propre (minuscules, sans barre finale ni port 443) ou None si elle n'est pas valide."""
    candidate = line.strip().rstrip("/").lower()
    match = ORIGIN_PATTERN.match(candidate)
    if not match:
        return None
    host, port = match.group("host"), match.group("port")
    if port is None:
        return f"https://{host}"
    number = int(port)
    if not 1 <= number <= 65535:
        return None
    return f"https://{host}" if number == 443 else f"https://{host}:{number}"


class SettingsSubject:
    """Un sujet des réglages : une page courte avec son propre bouton « Enregistrer ».

    `space` : « reglages » (onglet Réglages) ou « donnees » (onglet Données et sécurité). `fields` : les réglages de
    la page, dans l'ordre d'affichage ; chacun appartient à un seul sujet (enregistrer un sujet ne touche à aucun
    réglage d'un autre). Le sujet « integration » est affiché par la page Intégration (code à coller et sites
    autorisés sur une seule page, views_settings.embed).
    """

    def __init__(self, key, space, title, description, fields, lead=""):
        self.key = key
        self.space = space
        self.title = title
        self.description = description  # phrase de la liste des sujets
        self.fields = tuple(fields)
        self.lead = lead  # phrase sous le titre de la page du sujet


SETTINGS_SUBJECTS = (
    SettingsSubject(
        "reservation",
        "reglages",
        "Réservation et rappels",
        "Jusqu'à quand les familles réservent et modifient, délai minimal avant un rendez-vous, confirmation par "
        "e-mail, rappel avant le rendez-vous, délai des créneaux prioritaires.",
        [
            "booking_horizon_days",
            "booking_min_notice_hours",
            "family_cutoff_hours",
            "max_active_bookings_per_email",
            # Confirmation par e-mail (désactivée par défaut) : le professeur n'est prévenu qu'à la confirmation.
            "require_email_confirmation",
            "confirmation_minutes",
            "reminder_hours",
            "priority_replace_hours",
        ],
        lead="Ces réglages s'appliquent aussitôt aux nouvelles réservations et aux prochains rappels.",
    ),
    SettingsSubject(
        "etablissement",
        "reglages",
        "Établissement et contact",
        "Nom de l'établissement et du service, e-mail et téléphone que les familles peuvent utiliser.",
        ["organization_name", "service_name", "contact_email", "contact_phone"],
        lead="Ces informations s'affichent sur le site public, dans les e-mails et sur les pages d'information.",
    ),
    SettingsSubject(
        "integration",
        "reglages",
        "Intégration",
        "Le code à coller dans une page du site de la ville, et les sites autorisés à afficher la réservation.",
        ["embed_allowed_origins"],
    ),
    SettingsSubject(
        "accessibilite",
        "reglages",
        "Déclaration d'accessibilité",
        "État de conformité, date de la déclaration, résultats et liens publiés par la collectivité.",
        [
            "accessibility_status",
            "accessibility_date",
            "accessibility_results",
            "accessibility_auditor",
            "accessibility_non_compliant",
            "accessibility_test_environment",
            "accessibility_tools",
            "accessibility_pages",
            "accessibility_schema_url",
            "accessibility_plan_url",
        ],
        lead=(
            "Ces informations s'affichent sur la page «\u00a0Accessibilité\u00a0» et dans le pied de chaque page. "
            "Mettez-les à jour après chaque audit d'accessibilité."
        ),
    ),
    SettingsSubject(
        "conservation",
        "donnees",
        "Conservation des données",
        "Combien de temps garder les données personnelles, les journaux et les adresses bloquées.",
        [
            "retention_months",
            "personal_link_days",
            "log_retention_months",
            "access_log_retention_months",
            "blocklist_retention_months",
        ],
        lead=(
            "Les durées sont appliquées chaque nuit. Ne les changez qu'avec l'accord du délégué à la protection des "
            "données."
        ),
    ),
    SettingsSubject(
        "informations",
        "donnees",
        "Informations aux familles",
        "Responsable du traitement, contact du délégué à la protection des données, texte sur les données "
        "personnelles, domaines autorisés pour les e-mails aux professeurs.",
        # Domaines des adresses de notification : les e-mails aux professeurs citent le nom des élèves.
        ["controller_name", "dpo_contact", "privacy_notice", "notification_domains"],
        lead="Ce que les familles lisent sur leurs données personnelles, et à qui leurs questions sont adressées.",
    ),
    SettingsSubject(
        "connexions",
        "donnees",
        "Sécurité des connexions",
        "Déconnexion après inactivité et sessions ouvertes en même temps par un agent.",
        ["staff_idle_minutes", "staff_max_sessions"],
        lead="Ces réglages concernent l'espace agents seulement, pas le site des familles.",
    ),
)
SUBJECTS_BY_KEY = {subject.key: subject for subject in SETTINGS_SUBJECTS}


class SiteSettingsForm(AccessibleFormMixin, forms.ModelForm):
    """Les réglages du site. Chaque page n'en montre qu'un sujet (`subject=`, voir SETTINGS_SUBJECTS) ; sans sujet,
    tous les champs (même validation, mêmes bornes et mêmes valeurs par défaut).

    Chaque champ a une phrase d'aide courte qui dit quoi faire (`help_text`, reliée au champ) ; le reste des
    explications (`MORE_HELP`) s'affiche derrière « En savoir plus » (élément details, sans script).
    """

    booking_horizon_days = forms.IntegerField(
        label="Réservations ouvertes à l'avance (jours)",
        min_value=1,
        max_value=730,
        help_text="Indiquez jusqu'à combien de jours à l'avance une famille peut réserver (de 1 à 730).",
    )
    booking_min_notice_hours = forms.IntegerField(
        label="Délai minimal avant un rendez-vous réservé en ligne (heures)",
        min_value=0,
        max_value=720,
        required=False,
        help_text=(
            "Une famille ne peut pas réserver en ligne un rendez-vous qui commence dans moins de N heures "
            "(0 ou laissé vide\u00a0: aucun délai)."
        ),
    )
    max_active_bookings_per_email = forms.IntegerField(
        label="Rendez-vous à venir par adresse e-mail",
        min_value=0,
        max_value=50,
        help_text=(
            "0 signifie sans limite\u00a0: c'est le réglage conseillé, car une famille peut avoir plusieurs enfants."
        ),
    )
    family_cutoff_hours = forms.IntegerField(
        label="Délai limite de modification par la famille (heures)",
        min_value=0,
        max_value=720,
        help_text=(
            "Une famille ne peut plus déplacer ni annuler son rendez-vous moins de N heures avant son début "
            "(0\u00a0: jusqu'au dernier moment)."
        ),
    )
    priority_replace_hours = forms.IntegerField(
        label="Créneaux prioritaires\u00a0: délai de remplacement proposé (heures)",
        min_value=1,
        max_value=720,
        required=False,
        help_text=(
            "Valeur proposée dans le formulaire des créneaux prioritaires, de 1 à 720 heures (laissé vide\u00a0: 48)."
        ),
    )
    reminder_hours = forms.IntegerField(
        label="Rappel avant le rendez-vous (heures)",
        min_value=0,
        max_value=336,
        help_text="Un e-mail de rappel part N heures avant le rendez-vous (de 0 à 336\u00a0; 0\u00a0: aucun rappel).",
    )
    retention_months = forms.IntegerField(
        label="Conservation des données personnelles (mois)",
        min_value=1,
        max_value=120,
        help_text=(
            "Durée, après le rendez-vous, pendant laquelle les noms, e-mails et téléphones sont gardés (de 1 à 120)."
        ),
    )
    personal_link_days = forms.IntegerField(
        label="Validité du lien personnel après le rendez-vous (jours)",
        min_value=1,
        max_value=3660,
        required=False,
        help_text=(
            "Le lien envoyé à la famille ne s'ouvre plus N jours après la fin du rendez-vous, de 1 à 3660 (laissé "
            "vide : jusqu'à l'effacement des données)."
        ),
    )
    log_retention_months = forms.IntegerField(
        label="Conservation des journaux (mois)",
        min_value=1,
        max_value=60,
        help_text="Durée de conservation du journal de sécurité et des journaux techniques (de 1 à 60).",
    )
    access_log_retention_months = forms.IntegerField(
        label="Conservation du journal des consultations (mois)",
        min_value=1,
        max_value=60,
        required=False,
        help_text="Durée de conservation du journal des consultations, de 1 à 60 (laissé vide\u00a0: 12).",
    )

    blocklist_retention_months = forms.IntegerField(
        label="Conservation des adresses bloquées (mois)",
        min_value=1,
        max_value=120,
        required=False,
        help_text=(
            "Une adresse e-mail bloquée est débloquée automatiquement après ce délai, de 1 à 120 (laissé vide\u00a0: "
            "12)."
        ),
    )

    # Confirmation par e-mail des réservations en ligne (core/services/confirmation.py).
    require_email_confirmation = forms.BooleanField(
        label="Exiger la confirmation par e-mail des réservations en ligne",
        required=False,
        help_text=(
            "Cochez pour que la réservation ne soit définitive qu'après un clic de la famille sur le lien reçu par "
            "e-mail."
        ),
    )
    confirmation_minutes = forms.IntegerField(
        label="Délai de confirmation (minutes)",
        min_value=10,
        max_value=1440,
        required=False,
        help_text=(
            "Temps laissé à la famille pour confirmer, de 10 à 1440\u00a0minutes (laissé vide\u00a0: 30, la valeur "
            "conseillée)."
        ),
    )

    staff_idle_minutes = forms.IntegerField(
        label="Déconnexion après inactivité (minutes)",
        min_value=5,
        max_value=240,
        required=False,
        help_text=(
            "Délai sans activité avant la déconnexion automatique d'un agent, de 5 à 240\u00a0minutes (laissé "
            "vide\u00a0: 30, la valeur conseillée)."
        ),
    )

    staff_max_sessions = forms.IntegerField(
        label="Sessions simultanées par agent",
        min_value=1,
        max_value=10,
        required=False,
        help_text=(
            "Nombre de sessions qu'un agent peut avoir ouvertes en même temps, de 1 à 10 (laissé vide\u00a0: 3, la "
            "valeur conseillée)."
        ),
    )

    # Déclaration d'accessibilité (page « Accessibilité » et pied de page) : modifiable après un audit.
    accessibility_status = forms.ChoiceField(
        label="État de conformité au référentiel d'accessibilité (RGAA)",
        choices=SiteSettings.Accessibility.choices,
        required=False,
        widget=forms.RadioSelect,
        help_text="Gardez «\u00a0non conforme\u00a0» tant qu'aucun audit d'accessibilité n'a été fait.",
    )
    accessibility_schema_url = forms.URLField(
        label="Adresse du schéma pluriannuel de mise en accessibilité",
        required=False,
        max_length=500,
        assume_scheme="https",
        help_text=(
            "Page du site de la collectivité où est publié le schéma pluriannuel de mise en accessibilité, par "
            "exemple https://www.ville.fr/accessibilite. Laissez vide tant qu'il n'est pas publié : la page "
            "« Accessibilité » le dit alors."
        ),
        widget=forms.URLInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
        error_messages={"invalid": "Saisissez une adresse de page web, par exemple https://www.ville.fr/accessibilite."},
    )
    accessibility_plan_url = forms.URLField(
        label="Adresse du plan d'action de l'année",
        required=False,
        max_length=500,
        assume_scheme="https",
        help_text=(
            "Page où est publié le plan d'action de l'année. S'il est publié sur la même page que le schéma, "
            "indiquez la même adresse. Laissez vide tant qu'il n'est pas publié."
        ),
        widget=forms.URLInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
        error_messages={"invalid": "Saisissez une adresse de page web, par exemple https://www.ville.fr/accessibilite."},
    )
    accessibility_date = forms.DateField(
        label="Date de la déclaration",
        required=False,
        input_formats=["%Y-%m-%d", "%d/%m/%Y"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        help_text="Date de la dernière mise à jour de la déclaration (au format JJ/MM/AAAA si aucun calendrier ne "
        "s'affiche).",
        error_messages={"invalid": "Saisissez une date valide, par exemple 15/01/2027."},
    )

    # Explications longues, derrière « En savoir plus » (la phrase d'aide du champ dit seulement quoi faire).
    MORE_HELP = {
        "booking_min_notice_hours": (
            "Les créneaux trop proches ne sont plus proposés aux familles, ni sur le site public ni par leur lien "
            "personnel (déplacement). Un agent peut toujours saisir un rendez-vous dans ce délai depuis l'agenda."
        ),
        "contact_email": (
            "Proposée aux familles pour toute question, et quand elles ne peuvent pas réserver ou modifier leur "
            "rendez-vous en ligne (aucun professeur ou aucun créneau proposé, réservation refusée, délai dépassé)."
        ),
        "contact_phone": (
            "Proposé aux familles pour toute question, et quand elles ne peuvent pas réserver ou modifier leur "
            "rendez-vous en ligne. Il devient un lien qui lance l'appel sur un téléphone."
        ),
        "max_active_bookings_per_email": (
            "Nombre maximal de rendez-vous à venir pour une même adresse e-mail (de 0 à 50). Les variantes comme "
            "«\u00a0prenom+lea@…\u00a0» comptent avec «\u00a0prenom@…\u00a0»."
        ),
        "require_email_confirmation": (
            "Le créneau est bloqué dès la réservation\u00a0; sans confirmation dans le délai ci-dessous, il est "
            "libéré automatiquement. Freine les robots et les fausses adresses. Sans effet sur les rendez-vous "
            "saisis par un agent."
        ),
        "confirmation_minutes": (
            "1440\u00a0minutes font 24\u00a0heures. Le délai ne va jamais au-delà du début du rendez-vous."
        ),
        "reminder_hours": (
            "Une réservation faite trop tard pour recevoir son rappel reçoit seulement sa confirmation."
        ),
        "priority_replace_hours": (
            "Un élève prioritaire peut prendre la place d'un élève qui a répondu «\u00a0Non\u00a0» jusqu'à N heures "
            "avant le rendez-vous. Le professeur ou le gestionnaire peut changer cette valeur pour chaque ajout de "
            "créneaux prioritaires, ou choisir «\u00a0pas de remplacement\u00a0». La changer ici ne modifie pas les "
            "créneaux prioritaires déjà enregistrés."
        ),
        "retention_months": (
            "Passé ce délai, ils sont effacés\u00a0; les statistiques anonymes restent disponibles. À valider avec "
            "le délégué à la protection des données."
        ),
        "personal_link_days": (
            "Au-delà, la famille ne voit plus son rendez-vous en ligne et passe par le conservatoire, ou par le "
            "délégué à la protection des données, pour exercer ses droits. À valider avec le délégué à la protection "
            "des données."
        ),
        "access_log_retention_months": (
            "Ce journal garde la trace des agents qui ont consulté les coordonnées des familles. À valider avec le "
            "délégué à la protection des données."
        ),
        "blocklist_retention_months": (
            "Les domaines bloqués ne sont pas concernés\u00a0: ils restent jusqu'à ce que vous les débloquiez. À "
            "valider avec le délégué à la protection des données."
        ),
        "staff_idle_minutes": "Une session ne dure de toute façon jamais plus de 8\u00a0heures.",
        "staff_max_sessions": (
            "À la connexion de trop, la session la plus ancienne est fermée\u00a0: l'agent n'est jamais empêché de "
            "se connecter. Chacun voit et ferme ses sessions depuis la page «\u00a0Mes sessions\u00a0»."
        ),
        "accessibility_status": (
            "Après un audit, choisissez l'état qu'il donne (partiellement conforme\u00a0: au moins 50\u00a0% des "
            "critères respectés\u00a0; totalement conforme\u00a0: 100\u00a0%). Cet état est écrit dans le pied de "
            "chaque page."
        ),
        "accessibility_results": (
            "Séparez les paragraphes par une ligne vide. Laissé vide, la page indique qu'aucun audit d'accessibilité "
            "n'a encore été fait."
        ),
        "accessibility_auditor": (
            "Affiché sur la page «\u00a0Accessibilité\u00a0» en tête des résultats («\u00a0L'audit de conformité "
            "réalisé par …\u00a0»)."
        ),
        "accessibility_non_compliant": (
            "Séparez les parties par une ligne vide. Laissé vide, la rubrique n'est pas affichée sur la page "
            "«\u00a0Accessibilité\u00a0». Inutile pour un site totalement conforme."
        ),
        "accessibility_test_environment": (
            "Ces mentions (environnement de test, outils, pages vérifiées) sont demandées par le modèle de "
            "déclaration du RGAA 4.1, dans la partie «\u00a0Établissement de cette déclaration\u00a0»."
        ),
        "privacy_notice": (
            "Ce texte s'affiche sur la page «\u00a0Confidentialité\u00a0» et depuis le formulaire de réservation."
        ),
        "controller_name": (
            "Il est nommé sur la page «\u00a0Confidentialité\u00a0» («\u00a0… est le responsable du "
            "traitement\u00a0»)."
        ),
        "dpo_contact": (
            "Il s'affiche en haut de la page «\u00a0Confidentialité\u00a0», l'adresse e-mail en lien pour écrire "
            "directement, sous le formulaire de réservation et en bas des e-mails aux familles. Laissé vide, la page "
            "invite à passer par le conservatoire."
        ),
        "notification_domains": (
            "Laissé vide (réglage par défaut)\u00a0: aucune restriction, toutes les adresses de notification "
            "reçoivent ces e-mails, y compris une messagerie personnelle, et la page «\u00a0Confidentialité\u00a0» le "
            "signale aux familles. Si vous indiquez un ou plusieurs domaines, un par ligne ou séparés par des "
            "virgules, seules les adresses qui s'y terminent (sous-domaines compris) recevront ces e-mails, et un "
            "professeur ne pourra pas en choisir une autre. La règle est vérifiée à chaque envoi, y compris pour les "
            "adresses déjà enregistrées\u00a0: elles ne sont pas modifiées, mais celles qui sont hors de ces domaines "
            "ne reçoivent plus rien (elles sont listées ci-dessous)."
        ),
        "embed_allowed_origins": (
            "Seuls ces sites peuvent afficher la réservation dans leurs pages\u00a0; ailleurs, le cadre reste vide. "
            "Uniquement en https, sans chemin ni joker (*), 20\u00a0sites au plus. Un port est possible, par exemple "
            "https://www.exemple.fr:8443."
        ),
    }

    class Meta:
        model = SiteSettings
        fields = [
            "organization_name",
            "service_name",
            "contact_email",
            "contact_phone",
            "booking_horizon_days",
            "booking_min_notice_hours",
            "max_active_bookings_per_email",
            "family_cutoff_hours",
            "reminder_hours",
            "retention_months",
            "log_retention_months",
            "access_log_retention_months",
            "privacy_notice",
            "embed_allowed_origins",
            "notification_domains",
            "staff_idle_minutes",
            "staff_max_sessions",
            "require_email_confirmation",
            "confirmation_minutes",
            "controller_name",
            "dpo_contact",
            "blocklist_retention_months",
            "accessibility_status",
            "accessibility_date",
            "accessibility_results",
            "accessibility_schema_url",
            "accessibility_plan_url",
            "priority_replace_hours",
            "accessibility_auditor",
            "accessibility_non_compliant",
            "accessibility_test_environment",
            "accessibility_tools",
            "accessibility_pages",
            "personal_link_days",
        ]
        labels = {
            "organization_name": "Nom de l'établissement",
            "service_name": "Nom du service",
            "contact_email": "Adresse e-mail de contact",
            "contact_phone": "Téléphone de contact",
            "privacy_notice": "Mentions d'information sur les données personnelles",
            "embed_allowed_origins": "Sites autorisés à afficher la réservation",
            "notification_domains": "Domaines autorisés pour les adresses de notification des professeurs",
            "controller_name": "Responsable du traitement",
            "dpo_contact": "Contact du délégué à la protection des données",
            "accessibility_results": "Résultats de l'audit d'accessibilité",
            "accessibility_auditor": "Auditeurs (personnes ou organisme)",
            "accessibility_non_compliant": "Contenus non accessibles",
            "accessibility_test_environment": "Environnement de test",
            "accessibility_tools": "Outils utilisés pour évaluer l'accessibilité",
            "accessibility_pages": "Pages vérifiées",
        }
        help_texts = {
            "organization_name": (
                "Écrivez le nom tel que les familles le connaissent, par exemple «\u00a0Conservatoire de "
                "Montluçon\u00a0»."
            ),
            "service_name": "Par exemple «\u00a0Réservation de créneaux\u00a0».",
            "contact_email": "Renseignez au moins cette adresse ou le téléphone.",
            "contact_phone": "Renseignez au moins ce téléphone ou l'adresse e-mail, par exemple 04 70 00 00 00.",
            "privacy_notice": (
                "Laissez vide pour afficher le texte standard. Séparez les paragraphes par une ligne vide. La partie "
                "«\u00a0Pour exercer vos droits\u00a0» est toujours ajoutée sous votre texte\u00a0: inutile de la "
                "répéter."
            ),
            "embed_allowed_origins": (
                "Une adresse par ligne, sous la forme https://www.exemple.fr. Laissez vide pour n'autoriser aucun site."
            ),
            # Décision du propriétaire (version 0.4.1) : réglage gardé, facultatif et vide par défaut. Le libellé dit
            # déjà « (facultatif) » (gabarit admin_field.html) : l'aide ne le répète pas.
            "notification_domains": (
                "Les e-mails aux professeurs citent le nom et l'instrument des élèves. Laissez vide pour n'imposer "
                "aucune restriction, ou indiquez un domaine par ligne, par exemple montlucon.fr."
            ),
            "controller_name": (
                "La collectivité responsable des données des familles, par exemple «\u00a0Montluçon Communauté\u00a0»."
            ),
            "dpo_contact": (
                "Adresse e-mail ou postale du délégué de la collectivité, par exemple "
                "«\u00a0dpo@montlucon-communaute.fr\u00a0». Toujours affichée sur la page "
                "«\u00a0Confidentialité\u00a0», même avec vos propres mentions."
            ),
            "accessibility_results": (
                "Après un audit\u00a0: taux de conformité (par exemple «\u00a0X\u00a0% des critères du RGAA "
                "version 4.1 sont respectés\u00a0»)."
            ),
            "accessibility_auditor": "Nom des personnes ou de l'organisme qui ont réalisé l'audit d'accessibilité.",
            "accessibility_non_compliant": (
                "Tels que le rapport d'audit d'accessibilité les donne\u00a0: non-conformités, dérogations pour "
                "charge disproportionnée, contenus non soumis à l'obligation d'accessibilité."
            ),
            "accessibility_test_environment": (
                "Navigateurs et aides techniques utilisés, tels que le rapport d'audit d'accessibilité les donne."
            ),
            "accessibility_tools": "Outils utilisés, tels que le rapport d'audit d'accessibilité les donne.",
            "accessibility_pages": (
                "Une page par ligne, nom et adresse, telles que le rapport d'audit d'accessibilité les donne."
            ),
        }
        widgets = {
            "contact_email": forms.EmailInput(attrs={"autocomplete": "off"}),
            "contact_phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "off"}),
            "privacy_notice": forms.Textarea(attrs={"rows": 10}),
            "embed_allowed_origins": forms.Textarea(
                attrs={
                    "rows": 4,
                    "autocapitalize": "off",
                    "spellcheck": "false",
                    "placeholder": "https://www.exemple.fr",
                }
            ),
            "notification_domains": forms.Textarea(
                attrs={"rows": 3, "autocapitalize": "off", "spellcheck": "false", "placeholder": "montlucon.fr"}
            ),
            "dpo_contact": forms.TextInput(attrs={"autocomplete": "off"}),
            "accessibility_results": forms.Textarea(attrs={"rows": 6}),
            "accessibility_auditor": forms.TextInput(attrs={"autocomplete": "off"}),
            "accessibility_non_compliant": forms.Textarea(attrs={"rows": 8}),
            "accessibility_test_environment": forms.Textarea(attrs={"rows": 4}),
            "accessibility_tools": forms.Textarea(attrs={"rows": 4}),
            "accessibility_pages": forms.Textarea(attrs={"rows": 6}),
        }
        error_messages = {
            "organization_name": {"required": "Indiquez le nom de l'établissement."},
            "service_name": {"required": "Indiquez le nom du service."},
            "controller_name": {"required": "Indiquez le responsable du traitement, par exemple Montluçon Communauté."},
        }

    def __init__(self, *args, subject=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Un sujet : seuls ses champs restent dans le formulaire. Les autres ne sont ni lus, ni validés, ni
        # enregistrés (ModelForm n'écrit que les champs du formulaire ; la vue n'enregistre que ces colonnes).
        self.subject = SUBJECTS_BY_KEY[subject] if subject else None
        if self.subject is not None:
            for name in list(self.fields):
                if name not in self.subject.fields:
                    del self.fields[name]
            # Ordre de la page : celui du sujet.
            self.order_fields(self.subject.fields)
        self.tracked = [name for name in self.Meta.fields if name in self.fields]
        self.before = settings_snapshot(self.instance, self.tracked)
        # Le modèle n'impose pas de longueur maximale aux textes longs : on la fixe ici.
        for name, limit in (
            ("privacy_notice", 20000),
            ("embed_allowed_origins", 2000),
            ("notification_domains", 2000),
            ("accessibility_results", 20000),
            ("accessibility_non_compliant", 20000),
            ("accessibility_test_environment", 5000),
            ("accessibility_tools", 5000),
            ("accessibility_pages", 10000),
        ):
            if name in self.fields:
                self.fields[name].validators.append(MaxLengthValidator(limit))
                self.fields[name].widget.attrs["maxlength"] = str(limit)
        for name, text in self.MORE_HELP.items():
            if name in self.fields:
                self.fields[name].more_help = text

    def changes(self):
        """Réglages de ce formulaire modifiés par l'enregistrement : {champ: {"old": …, "new": …}} (après save)."""
        return snapshot_changes(self.before, settings_snapshot(self.instance, self.tracked), self.tracked)

    def clean_booking_min_notice_hours(self):
        """Champ laissé vide : aucun délai (0), le comportement d'avant ce réglage."""
        value = self.cleaned_data.get("booking_min_notice_hours")
        return 0 if value is None else value

    def clean_access_log_retention_months(self):
        """Champ laissé vide : la valeur par défaut (12 mois), et non une conservation illimitée."""
        value = self.cleaned_data.get("access_log_retention_months")
        return 12 if value is None else value

    def clean_blocklist_retention_months(self):
        """Champ laissé vide : la valeur par défaut (12 mois), et non une conservation illimitée."""
        value = self.cleaned_data.get("blocklist_retention_months")
        return 12 if value is None else value

    def clean_staff_idle_minutes(self):
        """Champ laissé vide : la valeur conseillée (30 minutes), et non une absence de délai."""
        value = self.cleaned_data.get("staff_idle_minutes")
        return 30 if value is None else value

    def clean_staff_max_sessions(self):
        """Champ laissé vide : la valeur conseillée (3 sessions)."""
        value = self.cleaned_data.get("staff_max_sessions")
        return 3 if value is None else value

    def clean_confirmation_minutes(self):
        """Champ laissé vide : la valeur conseillée (30 minutes)."""
        value = self.cleaned_data.get("confirmation_minutes")
        return 30 if value is None else value

    def clean_priority_replace_hours(self):
        """Champ laissé vide : la valeur proposée par défaut (48 heures)."""
        value = self.cleaned_data.get("priority_replace_hours")
        return 48 if value is None else value

    def clean_contact_phone(self):
        phone = " ".join(self.cleaned_data["contact_phone"].split())
        if phone and not PHONE_PATTERN.match(phone):
            raise ValidationError("Saisissez un numéro de téléphone valide, par exemple 04 70 00 00 00.")
        return phone

    def clean_privacy_notice(self):
        return self.cleaned_data["privacy_notice"].strip()

    def clean_controller_name(self):
        return " ".join(self.cleaned_data["controller_name"].split())

    def clean_dpo_contact(self):
        return " ".join(self.cleaned_data["dpo_contact"].split())

    def clean_accessibility_status(self):
        """Champ absent ou vide : « non conforme », l'état à déclarer tant qu'aucun audit n'a été fait."""
        return self.cleaned_data.get("accessibility_status") or SiteSettings.Accessibility.NONE

    def clean_accessibility_date(self):
        """Champ laissé vide : la date déjà enregistrée (la déclaration en a toujours une)."""
        return self.cleaned_data.get("accessibility_date") or self.instance.accessibility_date

    def clean_accessibility_results(self):
        return self.cleaned_data["accessibility_results"].strip()

    def clean_accessibility_auditor(self):
        return " ".join(self.cleaned_data["accessibility_auditor"].split())

    def clean_accessibility_non_compliant(self):
        return self.cleaned_data["accessibility_non_compliant"].strip()

    def clean_accessibility_test_environment(self):
        return self.cleaned_data["accessibility_test_environment"].strip()

    def clean_accessibility_tools(self):
        return self.cleaned_data["accessibility_tools"].strip()

    def clean_accessibility_pages(self):
        return self.cleaned_data["accessibility_pages"].strip()

    def clean_notification_domains(self):
        """Un domaine par ligne : « montlucon.fr » ou « @montlucon.fr », accents permis ; doublons retirés.

        Plusieurs domaines sur une ligne, séparés par des virgules, des points-virgules ou des espaces (« montlucon.fr,
        agglo.fr »), sont aussi acceptés : ils sont enregistrés un par ligne.
        """
        domains = []
        problems = []
        for number, line in enumerate(self.cleaned_data["notification_domains"].splitlines(), start=1):
            for item in re.split(r"[,;\s]+", line):
                if not item.strip():
                    continue
                if mail_service.normalize_domain(item) is None:
                    shown = item.strip()[:60]
                    problems.append(f"Ligne {number}{NBSP}: «{NBSP}{shown}{NBSP}» n'est pas un nom de domaine.")
                    continue
                domain = item.strip().lstrip("@").strip().rstrip(".").lower()
                if domain not in domains:
                    domains.append(domain)
        if problems:
            problems.append(
                "Écrivez seulement des noms de domaine, sans adresse ni «\u00a0https://\u00a0», un par ligne, par "
                "exemple montlucon.fr ou agglo-montlucon.fr."
            )
            raise ValidationError(problems)
        if len(domains) > MAX_ORIGINS:
            raise ValidationError(f"Indiquez {MAX_ORIGINS} domaines au plus.")
        return "\n".join(domains)

    def clean_embed_allowed_origins(self):
        origins = []
        problems = []
        for number, line in enumerate(self.cleaned_data["embed_allowed_origins"].splitlines(), start=1):
            if not line.strip():
                continue
            origin = normalize_origin(line)
            if origin is None:
                shown = line.strip()[:60]
                problems.append(f"Ligne {number}{NBSP}: «{NBSP}{shown}{NBSP}» n'est pas une adresse valide.")
            elif origin not in origins:
                origins.append(origin)
        if problems:
            problems.append(
                "Chaque ligne doit être de la forme https://www.exemple.fr (ou avec un port, "
                "https://www.exemple.fr:8443)\u00a0: en https, sans chemin, sans espace et sans joker (*)."
            )
            raise ValidationError(problems)
        if len(origins) > MAX_ORIGINS:
            raise ValidationError(f"Indiquez {MAX_ORIGINS} sites au plus.")
        return "\n".join(origins)


# Textes longs : le journal n'en garde que la longueur et une empreinte.
SUMMARIZED_SETTINGS = (
    "privacy_notice",
    "accessibility_results",
    "accessibility_non_compliant",
    "accessibility_test_environment",
    "accessibility_tools",
    "accessibility_pages",
)


def settings_snapshot(site, fields=None):
    """Valeurs des réglages suivies dans le journal (les textes longs sont résumés). `fields` : ceux d'un sujet."""
    values = {}
    for field in fields if fields is not None else SiteSettingsForm.Meta.fields:
        value = getattr(site, field)
        if field in SUMMARIZED_SETTINGS:
            fingerprint = hashlib.sha256(value.encode()).hexdigest()[:8]
            value = f"{len(value)} caractères (empreinte {fingerprint})"
        elif field == "accessibility_date":
            value = value.isoformat() if value else ""
        elif field in ("embed_allowed_origins", "notification_domains"):
            value = [line for line in value.splitlines() if line.strip()]
        values[field] = value
    return values


# ---------------------------------------------------------------------------
# E-mails, journal de sécurité
# ---------------------------------------------------------------------------


class MailFilterForm(forms.Form):
    """Filtre de la page « E-mails » par état (formulaire GET). Vide : « À traiter » (vue par défaut) ; « tous » :
    tous les e-mails. États : nom 25 du choix du propriétaire (« En attente », « Envoyé », « En échec », « Annulé »)."""

    STATES = [
        ("", "À traiter"),
        (OutboundEmail.Status.PENDING, "En attente"),
        (OutboundEmail.Status.FAILED, "En échec"),
        (OutboundEmail.Status.SENT, "Envoyés"),
        (OutboundEmail.Status.CANCELLED, "Annulés"),
        ("tous", "Tous"),
    ]

    state = forms.ChoiceField(label="État", choices=STATES, required=False)


# Choix du filtre « Type d'événement » qui regroupe tous les échecs de connexion (core.login_alerts.FAILURE_KINDS).
LOGIN_FAILURES_CHOICE = "echecs-connexion"
# Bornes des dates des filtres : une date extrême (9999-12-31) ferait déborder le calcul de la fin de journée.
SECURITY_LOG_FIRST_DAY = dt.date(2000, 1, 1)
SECURITY_LOG_LAST_DAY = dt.date(2100, 12, 31)


class SecurityFilterForm(AccessibleFormMixin, forms.Form):
    """Filtres du journal de sécurité (formulaire GET ; repris par l'export CSV en POST).

    Enquête après incident (constat d'audit EXP-10) : type d'événement, compte, adresse IP et période. Le compte
    choisi retient les événements qui le concernent ET ceux qu'il a faits sur d'autres comptes (« by » du détail).
    Comptes supprimés : leurs événements restent sous le nom recopié (SecurityEvent.user_name) ; valeur du choix :
    une empreinte courte, pour ne pas mettre l'adresse dans l'adresse de la page (comme le journal des consultations).
    Un type d'événement inconnu (lien ancien, type purgé) est ignoré, comme avant ; un autre filtre invalide n'affiche
    rien, avec son message : une enquête ne doit pas lire « tout le journal » en croyant lire un extrait.
    Adresse IPv6 : le journal n'en garde que le préfixe /64 (core.security._normalize) ; l'adresse saisie est ramenée
    à ce préfixe.
    """

    kind = forms.ChoiceField(label="Type d'événement", choices=[("", "Tous les types")], required=False)
    compte = forms.ChoiceField(
        label="Compte",
        required=False,
        help_text="Événements qui concernent ce compte ou faits par lui.",
    )
    ip = forms.GenericIPAddressField(
        label="Adresse IP",
        required=False,
        unpack_ipv4=True,
        error_messages={"invalid": "Saisissez une adresse IP complète (IPv4 ou IPv6)."},
        help_text="IPv6\u00a0: le journal ne garde que le préfixe /64 de l'adresse.",
    )
    du = forms.DateField(label="Du", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    au = forms.DateField(label="Au", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def __init__(self, *args, kind_choices=(), **kwargs):
        from administration.forms_rgpd import deleted_agent_choice, deleted_agent_key  # forms_rgpd importe ce module

        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = (
            [("", "Tous les types"), (LOGIN_FAILURES_CHOICE, "Tous les échecs de connexion (hors pannes)")]
            + list(kind_choices)
        )
        kind = self.data.get("kind") if self.is_bound else ""
        if kind and kind not in dict(self.fields["kind"].choices):
            self.data = self.data.copy()
            self.data["kind"] = ""
        agents = StaffUser.objects.order_by("full_name", "pk").values_list("pk", "full_name", "email")
        self.deleted_accounts = {
            deleted_agent_key(name, email): (name, email)
            for name, email in SecurityEvent.objects.filter(user__isnull=True)
            .exclude(user_name="")
            .order_by()
            .values_list("user_name", "user_email")
            .distinct()
        }
        deleted = sorted(self.deleted_accounts.items(), key=lambda item: (item[1][0].lower(), item[1][1]))
        self.fields["compte"].choices = (
            [("", "Tous les comptes")]
            + [(str(pk), f"{name} ({email})") for pk, name, email in agents]
            + [(key, deleted_agent_choice(name, email)) for key, (name, email) in deleted]
        )

    def deleted_account(self):
        """(nom, adresse) du compte supprimé choisi, ou None."""
        return self.deleted_accounts.get(self.cleaned_data.get("compte") or "")

    def choice_label(self, name):
        """Libellé du choix retenu dans un champ à liste (pour le journal de l'export), "" si aucun."""
        value = self.cleaned_data.get(name) or ""
        return dict(self.fields[name].choices).get(value, "") if value else ""

    def clean_ip(self):
        value = self.cleaned_data.get("ip") or ""
        if not value:
            return ""
        normalized = security.normalize_ip(value)
        if not normalized:
            raise ValidationError("Saisissez une adresse IP complète (IPv4 ou IPv6).")
        return normalized

    def clean(self):
        cleaned = super().clean()
        for name in ("du", "au"):
            day = cleaned.get(name)
            if day and not SECURITY_LOG_FIRST_DAY <= day <= SECURITY_LOG_LAST_DAY:
                self.add_error(name, "Choisissez une date entre l'an 2000 et l'an 2100.")
        if cleaned.get("du") and cleaned.get("au") and cleaned["du"] > cleaned["au"]:
            self.add_error("au", "La date de fin doit être après la date de début.")
        return cleaned


def security_kinds():
    """Types d'événements présents dans le journal."""
    return list(SecurityEvent.objects.order_by().values_list("kind", flat=True).distinct())
