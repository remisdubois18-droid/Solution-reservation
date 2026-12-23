"""Modèle de données de Rendevo.

Toutes les dates/heures sont stockées en UTC (USE_TZ) et affichées en heure
de Paris. Les durées sont exprimées en minutes.
"""

import datetime as dt
import secrets

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeBoundary, RangeOperators
from django.contrib.postgres.indexes import GinIndex
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Func, Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.totp_key import EncryptedTotpSecretField


class TsTzRange(Func):
    """Plage horaire PostgreSQL [début, fin) utilisée par la contrainte anti-chevauchement."""

    function = "TSTZRANGE"
    output_field = DateTimeRangeField()


# ---------------------------------------------------------------------------
# Référentiels
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Catégorie et couleur d'un élément de l'agenda (version 0.6.0, core/services/categories.py)
# ---------------------------------------------------------------------------
# Couleur propre à UN élément (rendez-vous, créneau personnel, ouverture, fermeture) : « #rrggbb » en minuscules, ou
# vide (couleur de sa catégorie). Elle n'arrive dans la page que par une feuille de style servie (CSP).
ITEM_COLOR_PATTERN = r"^#[0-9a-f]{6}$"


def item_category_field():
    """Catégorie d'un élément de l'agenda. Vide : sa catégorie de base (« Libre » pour une ouverture, « Personnel »
    pour un créneau personnel…). Catégorie supprimée : l'élément retombe dans sa catégorie de base (SET_NULL), rien
    d'autre ne change."""
    return models.ForeignKey(
        "AgendaCategory", null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name="catégorie"
    )


def item_color_field():
    return models.CharField("couleur propre", max_length=7, blank=True, default="", db_default="")


# Durée d'un rendez-vous propre à un horaire habituel ou à des créneaux ponctuels (version 0.7.0-rc2, demande du
# propriétaire : « tous les mardis de 9:00 à 12:00 des créneaux de 15 minutes, puis de 14:00 à 16:00 des créneaux
# d'une heure »). Vide : la durée habituelle du professeur (Teacher.default_duration). Mêmes bornes qu'elle.
SLOT_DURATION_MIN = 5
SLOT_DURATION_MAX = 240


def slot_duration_field():
    return models.PositiveSmallIntegerField(
        "durée d'un rendez-vous (minutes)",
        null=True,
        blank=True,
        validators=[MinValueValidator(SLOT_DURATION_MIN), MaxValueValidator(SLOT_DURATION_MAX)],
    )


def slot_duration_constraint(prefix):
    """Durée vide, ou comprise entre SLOT_DURATION_MIN et SLOT_DURATION_MAX minutes (vérifiée aussi par la base)."""
    return models.CheckConstraint(
        condition=Q(duration__isnull=True)
        | Q(duration__gte=SLOT_DURATION_MIN, duration__lte=SLOT_DURATION_MAX),
        name=f"{prefix}_duration_bounds",
    )


def item_series_field():
    """Série d'un élément répété chaque semaine (version 0.6.0) : même valeur sur toutes ses occurrences, vide pour un
    élément seul. Chaque occurrence est une ligne ordinaire (modifiable ou supprimable seule) ; la série permet de
    modifier ou de supprimer toutes ses occurrences à venir en une fois (core/services/series.py)."""
    return models.UUIDField("série", null=True, blank=True, editable=False, db_index=True)


def item_color_constraint(prefix):
    return models.CheckConstraint(
        condition=Q(color="") | Q(color__regex=ITEM_COLOR_PATTERN), name=f"{prefix}_color_format"
    )


class Teacher(models.Model):
    """Professeur (ou accompagnateur) proposant des rendez-vous."""

    display_name = models.CharField("nom affiché", max_length=120)
    discipline = models.CharField("discipline", max_length=120, blank=True)
    default_duration = models.PositiveSmallIntegerField(
        "durée habituelle d'un rendez-vous (minutes)",
        default=30,
        validators=[MinValueValidator(SLOT_DURATION_MIN), MaxValueValidator(SLOT_DURATION_MAX)],
    )
    color = models.CharField(
        "couleur",
        max_length=7,
        default="#76546e",
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Couleur au format #RRGGBB.")],
    )
    active = models.BooleanField("réservation ouverte", default=True)
    position = models.PositiveSmallIntegerField("ordre dans la liste", default=0)
    notification_email = models.EmailField("e-mail de notification", blank=True)
    notify_each_event = models.BooleanField("e-mail à chaque événement", default=True)
    notify_daily_digest = models.BooleanField("récapitulatif quotidien", default=False)
    digest_hour = models.PositiveSmallIntegerField(
        "heure du récapitulatif", default=7, validators=[MaxValueValidator(23)]
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "display_name"]
        # Règles vérifiées aussi par la base (MET-05) : une durée nulle faisait tourner sans fin le calcul des
        # créneaux. Données existantes vérifiées par la migration 0045_controles_en_base.
        constraints = [
            models.CheckConstraint(
                condition=Q(default_duration__gte=SLOT_DURATION_MIN, default_duration__lte=SLOT_DURATION_MAX),
                name="teacher_default_duration_bounds",
            ),
            models.CheckConstraint(condition=Q(digest_hour__lte=23), name="teacher_digest_hour_valid"),
        ]
        verbose_name = "professeur"

    def __str__(self):
        return self.display_name

    @property
    def initials(self):
        parts = [p for p in self.display_name.replace("-", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or "?"


class ListItem(models.Model):
    name = models.CharField("libellé", max_length=80, unique=True)
    active = models.BooleanField("actif", default=True)
    position = models.PositiveSmallIntegerField("ordre", default=0)

    class Meta:
        abstract = True
        ordering = ["position", "name"]

    def __str__(self):
        return self.name


class Instrument(ListItem):
    # Instrument « supprimé » par l'administrateur alors que des rendez-vous l'utilisent, ou ancien libellé d'un
    # instrument renommé : la ligne reste en base, inactive et cachée de la page « Instruments ». Le rendez-vous garde
    # son libellé en texte ; cette ligne sert à l'anonymisation (notifications.services._anonymize_booking), qui ne
    # garde pour les statistiques qu'un instrument connu de la liste. Toujours inactif (jamais proposé).
    retired = models.BooleanField("retiré de la liste", default=False, db_default=False)
    # Ajouté par les migrations 0018 et 0029 (liste de départ, core/instruments.py) : leur retour arrière retire
    # ceux-là seulement, et seulement s'ils ne servent à aucun rendez-vous.
    from_default_list = models.BooleanField(
        "inscrit avec la liste de départ", default=False, db_default=False, editable=False
    )

    class Meta(ListItem.Meta):
        verbose_name = "instrument"


class SchoolClass(ListItem):
    """Ancienne liste des classes. La classe n'est plus demandée (ni aux familles, ni aux agents) et la liste n'est
    plus gérée dans l'administration : la table reste, avec ses valeurs, pour l'export complet et l'anonymisation
    des anciens rendez-vous (Booking.class_name)."""

    class Meta(ListItem.Meta):
        verbose_name = "classe"


# ---------------------------------------------------------------------------
# Comptes des agents
# ---------------------------------------------------------------------------


class ContactsScope(models.TextChoices):
    """Droit de voir l'e-mail et le téléphone des familles (StaffUser.ContactsScope, Profile.contacts_scope)."""

    NONE = "none", "Aucune coordonnée"
    OWN = "own", "Coordonnées de ses rendez-vous"
    ALL = "all", "Toutes les coordonnées"


class Profile(models.Model):
    """Profil de droits (version 1.2.0) : ce qu'un agent peut voir ou modifier, élément par élément.

    Chaque compte a un profil (Administration → Comptes → Profils). Les règles sont appliquées par
    core/permissions.py, qui lit le profil du compte. Le rôle et le droit aux coordonnées du compte
    (StaffUser.role, StaffUser.contacts_scope) en sont DÉDUITS et recopiés dans le compte à chaque
    enregistrement (StaffUser.save, Profile.save) : le code et les garde-fous qui les lisent restent justes, et une
    version précédente du code, relancée sur une base migrée (retour arrière), retrouve les mêmes droits.
    """

    class Level(models.TextChoices):
        NONE = "none", "Aucun accès"
        READ = "read", "Lecture"
        WRITE = "write", "Modification"

    class Agendas(models.TextChoices):
        SEEN = "seen", "Tous les agendas qu'il voit"
        OWN = "own", "Son agenda et ceux qu'il gère en plus"

    code = models.SlugField("code", max_length=40, unique=True)
    name = models.CharField("nom du profil", max_length=60, unique=True)
    description = models.CharField("pour qui", max_length=250, blank=True, default="")
    order = models.PositiveSmallIntegerField("ordre", default=100)
    is_admin = models.BooleanField("administration du site", default=False)
    bookings = models.CharField(
        "rendez-vous des familles", max_length=8, choices=Level.choices, default=Level.READ
    )
    availability = models.CharField(
        "disponibilités et créneaux personnels", max_length=8, choices=Level.choices, default=Level.READ
    )
    contacts_scope = models.CharField(
        "coordonnées des familles", max_length=8, choices=ContactsScope.choices, default=ContactsScope.NONE
    )
    reports = models.CharField("statistiques", max_length=8, choices=Level.choices, default=Level.READ)
    bulk_cancel = models.BooleanField("annuler plusieurs rendez-vous en une fois", default=False)
    # Constat d'audit DRO-03 : saisir un rendez-vous sur un créneau libre (staff.actions.booking_create). Cochée par
    # défaut, comme le comportement d'avant (tout agent qui consulte un agenda pouvait y saisir un rendez-vous) ;
    # décochée, le profil ne fait que consulter (accueil, contrôle interne, remplaçant). Forcée par normalize : vraie en
    # Modification, fausse sans accès aux rendez-vous ; seul un profil en Lecture la choisit.
    can_book = models.BooleanField(
        "saisir un rendez-vous sur un créneau libre", default=True, db_default=True
    )
    agendas = models.CharField(
        "agendas qu'il modifie", max_length=8, choices=Agendas.choices, default=Agendas.SEEN
    )
    # Version 1.4.0 : l'administration se règle élément par élément (avant : tout ou rien avec « is_admin »). Un profil
    # d'administration (is_admin) a tout en Modification ; les autres choisissent. Règles : core/permissions.py
    # (admin_level, can_manage_account), pages : administration/decorators.py (admin_access).
    teachers_admin = models.CharField(
        "fiches des professeurs", max_length=8, choices=Level.choices, default=Level.NONE, db_default=Level.NONE
    )
    accounts_admin = models.CharField(
        "comptes des agents", max_length=8, choices=Level.choices, default=Level.NONE, db_default=Level.NONE
    )
    settings_admin = models.CharField(
        "réglages du site, e-mails et adresses bloquées",
        max_length=8,
        choices=Level.choices,
        default=Level.NONE,
        db_default=Level.NONE,
    )
    privacy_admin = models.CharField(
        "données personnelles des familles et journaux",
        max_length=8,
        choices=Level.choices,
        default=Level.NONE,
        db_default=Level.NONE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "profil"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.normalize()
        super().save(*args, **kwargs)
        # Les comptes de ce profil reçoivent aussitôt le rôle et le droit aux coordonnées qui en découlent.
        StaffUser.objects.filter(profile=self).exclude(
            role=self.derived_role, contacts_scope=self.contacts_scope
        ).update(role=self.derived_role, contacts_scope=self.contacts_scope)

    def normalize(self):
        """Un profil d'administration a tous les droits sur tous les agendas (seules les coordonnées se
        choisissent) : les autres réglages sont forcés, pour que la base ne garde jamais de réglage trompeur."""
        if self.is_admin:
            self.bookings = self.availability = self.reports = self.Level.WRITE
            self.bulk_cancel = True
            self.can_book = True
            self.agendas = self.Agendas.SEEN
            for field in ADMIN_ELEMENTS:
                setattr(self, field, self.Level.WRITE)
        else:
            if self.bookings == self.Level.NONE:
                # Version 1.4.2 : aucun agenda (profil qui ne travaille que dans l'administration, comme le DPO) :
                # ni disponibilités, ni statistiques, ni annulation en masse.
                self.availability = self.reports = self.Level.NONE
            elif self.availability == self.Level.NONE:
                self.availability = self.Level.READ  # qui voit l'agenda voit ses créneaux : Lecture au minimum
            if self.bookings != self.Level.WRITE:
                self.bulk_cancel = False  # annuler en masse, c'est modifier des rendez-vous
            if self.bookings == self.Level.WRITE:
                self.can_book = True  # qui modifie les rendez-vous en saisit
            elif self.bookings == self.Level.NONE:
                self.can_book = False  # sans accès aux rendez-vous, aucune saisie

    @property
    def derived_role(self):
        """Rôle recopié dans les comptes de ce profil (StaffUser.role) : il sert aux garde-fous des administrateurs,
        aux journaux, et au code qui distingue « son agenda » (professeur)."""
        if self.is_admin:
            return StaffUser.Role.ADMIN
        if self.agendas == self.Agendas.OWN:
            return StaffUser.Role.PROFESSOR
        if self.Level.WRITE in (self.bookings, self.availability):
            return StaffUser.Role.MANAGER
        return StaffUser.Role.READER

    @classmethod
    def for_teacher(cls, contacts_scope):
        """Profil du compte créé ou relié avec la fiche d'un professeur (« Ajouter un professeur ») : un profil
        « Le sien » tel que l'administrateur l'a réglé, jamais les droits d'origine du rôle. D'abord le profil
        « Professeur » s'il modifie toujours « Le sien », sinon le premier profil « Le sien » ; s'il n'a pas les
        coordonnées demandées, un profil « Le sien » qui les a, sinon une variante qui copie ses réglages."""
        contacts_scope = contacts_scope or ContactsScope.NONE
        candidates = list(
            cls.objects.filter(is_admin=False, agendas=cls.Agendas.OWN).order_by("order", "pk")
        )
        candidates.sort(key=lambda profile: profile.code != StaffUser.Role.PROFESSOR)  # « Professeur » d'abord
        if not candidates:
            return cls.for_legacy(StaffUser.Role.PROFESSOR, contacts_scope)
        for profile in candidates:
            if profile.contacts_scope == contacts_scope:
                return profile
        base = candidates[0]
        rights = {right: getattr(base, right) for right in PROFILE_RIGHTS}
        same = cls.objects.filter(contacts_scope=contacts_scope, **rights).order_by("order", "pk").first()
        if same is not None:
            return same
        code = f"{base.code}-{contacts_scope}"[:40]
        name = f"{base.name} ({ContactsScope(contacts_scope).label.lower()})"[:60]
        first_code, first_name, suffix = code, name, 2
        while cls.objects.filter(Q(code=code) | Q(name=name)).exists():
            code, name = f"{first_code[:36]}-{suffix}", f"{first_name[:56]} {suffix}"
            suffix += 1
        return cls.objects.create(
            code=code, name=name, description=base.description, order=base.order + 1,
            contacts_scope=contacts_scope, **rights,
        )

    @classmethod
    def for_legacy(cls, role, contacts_scope):
        """Profil qui donne exactement les droits d'un ancien couple (rôle, coordonnées) : celui de départ du rôle s'il
        a ces coordonnées, sinon sa variante (créée au besoin). Sert à la migration 0036, et au code qui crée encore
        un compte par son rôle (commande createadmin, ajout d'un professeur, jeux de données de test)."""
        role = role if role in DEFAULT_PROFILES else StaffUser.Role.READER
        contacts_scope = contacts_scope or ContactsScope.NONE
        base = DEFAULT_PROFILES[role]
        rights = {key: value for key, value in base.items() if key in PROFILE_RIGHTS}
        same = cls.objects.filter(contacts_scope=contacts_scope, **rights).order_by("order", "pk").first()
        if same is not None:
            return same
        code, name = role, base["name"]
        if cls.objects.filter(Q(code=code) | Q(name=name)).exists():
            code = f"{role}-{contacts_scope}"
            name = f"{base['name']} ({ContactsScope(contacts_scope).label.lower()})"
        first_code, first_name, suffix = code, name, 2
        while cls.objects.filter(Q(code=code) | Q(name=name)).exists():
            code, name = f"{first_code}-{suffix}", f"{first_name} {suffix}"
            suffix += 1
        return cls.objects.create(
            code=code,
            name=name,
            description=base["description"],
            order=base["order"],
            contacts_scope=contacts_scope,
            **rights,
        )


# Éléments de l'administration réglables dans un profil (version 1.4.0), chacun Aucun accès / Lecture / Modification.
ADMIN_ELEMENTS = ("teachers_admin", "accounts_admin", "settings_admin", "privacy_admin")

# Réglages de droits d'un profil (hors nom, description et coordonnées).
PROFILE_RIGHTS = (
    "is_admin", "bookings", "availability", "reports", "bulk_cancel", "can_book", "agendas", *ADMIN_ELEMENTS
)

# Les profils de départ. Version 1.2.0 : exactement les droits des quatre rôles des versions 1.1.0 et antérieures
# (administration/roles.py de la version 1.1.0). Version 1.4.0 (choix du propriétaire, 18/12/2026) : cinq profils,
# l'administration se règle élément par élément.
# - Administrateur : tout.
# - Gestionnaire : tous les agendas, et l'administration sauf ce qui reste à l'administrateur (textes du site, profils,
#   comptes d'administrateur et de DPO, connexion à l'annuaire, « Voir comme ») et au DPO (données personnelles).
# - Professeur : son agenda ; ceux de ses collègues en lecture, tous ou une sélection (fiche du compte).
# - Lecteur : tout en lecture, plus la réservation d'un créneau libre.
# - DPO : les demandes des familles sur leurs données, l'anonymisation, la conservation et les journaux.
# Le droit aux coordonnées, réglé jusqu'à la 1.1.0 compte par compte, vient en plus (Profile.for_legacy).
DEFAULT_PROFILES = {
    "admin": {
        "name": "Administrateur",
        "description": "Tous les droits, y compris l'administration du site.",
        "order": 10,
        "is_admin": True,
        "bookings": "write",
        "availability": "write",
        "reports": "write",
        "bulk_cancel": True,
        "can_book": True,
        "agendas": "seen",
        "teachers_admin": "write",
        "accounts_admin": "write",
        "settings_admin": "write",
        "privacy_admin": "write",
    },
    "manager": {
        "name": "Gestionnaire",
        "description": (
            "Gère tous les agendas, les professeurs, les comptes (sauf administrateurs et DPO) et les réglages du site "
            "(sauf les textes)."
        ),
        "order": 20,
        "is_admin": False,
        "bookings": "write",
        "availability": "write",
        "reports": "write",
        "bulk_cancel": True,
        "can_book": True,
        "agendas": "seen",
        "teachers_admin": "write",
        "accounts_admin": "write",
        "settings_admin": "write",
        "privacy_admin": "none",
    },
    "professor": {
        "name": "Professeur",
        "description": "Gère son agenda ; consulte ceux de ses collègues choisis dans son compte.",
        "order": 30,
        "is_admin": False,
        "bookings": "write",
        "availability": "write",
        "reports": "read",
        "bulk_cancel": False,
        "can_book": True,
        "agendas": "own",
        "teachers_admin": "none",
        "accounts_admin": "none",
        "settings_admin": "none",
        "privacy_admin": "none",
    },
    "reader": {
        "name": "Lecteur",
        "description": "Consulte tout en lecture et peut réserver un créneau libre.",
        "order": 40,
        "is_admin": False,
        "bookings": "read",
        "availability": "read",
        "reports": "read",
        "bulk_cancel": False,
        "can_book": True,  # constat d'audit DRO-03 : cochée pour garder le fonctionnement d'avant
        "agendas": "seen",
        "teachers_admin": "read",
        "accounts_admin": "none",
        "settings_admin": "none",
        "privacy_admin": "none",
    },
}

# Profil de départ du délégué à la protection des données (version 1.4.0). Il n'est pas un « rôle » (StaffUser.Role) :
# son rôle recopié est Lecteur (Profile.derived_role), d'où un dictionnaire à part. Seul un administrateur donne ce
# profil (core.permissions.can_assign_profile).
DPO_PROFILE = {
    "code": "dpo",
    "name": "DPO",
    "description": (
        "Délégué à la protection des données : demandes des familles, anonymisation, conservation, journal des "
        "consultations."
    ),
    "order": 50,
    "contacts_scope": "all",
    "is_admin": False,
    # Version 1.4.2 (choix du propriétaire) : ni agenda, ni réservations, ni rapports.
    "bookings": "none",
    "availability": "none",
    "reports": "none",
    "bulk_cancel": False,
    "can_book": False,
    "agendas": "seen",
    "teachers_admin": "none",
    "accounts_admin": "none",
    "settings_admin": "none",
    "privacy_admin": "write",
}


class StaffUserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("L'adresse e-mail est obligatoire.")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def get_by_natural_key(self, username):
        return self.get(email__iexact=username)

    def invited(self):
        """Comptes en attente d'invitation (local) ou d'activation (annuaire) : même règle que `is_invited`.

        Ne filtre pas les comptes désactivés : à l'appelant d'ajouter `.filter(is_active=True)` si besoin.
        """
        local = Q(auth_source=StaffUser.AuthSource.LOCAL, password__startswith=UNUSABLE_PASSWORD_PREFIX)
        no_mfa = Q(totp_secret="") | Q(totp_confirmed_at__isnull=True)
        # Annuaire ou fournisseur d'identité : l'activation (lien reçu par e-mail) enregistre le téléphone.
        external = Q(auth_source__in=[StaffUser.AuthSource.LDAP, StaffUser.AuthSource.OIDC]) & no_mfa
        return self.filter(local | external)


class StaffUser(AbstractBaseUser):
    """Compte d'un agent (lecteur, professeur, gestionnaire, administrateur)."""

    class Role(models.TextChoices):
        READER = "reader", "Lecteur"
        PROFESSOR = "professor", "Professeur"
        MANAGER = "manager", "Gestionnaire"
        ADMIN = "admin", "Administrateur"

    ContactsScope = ContactsScope

    class AuthSource(models.TextChoices):
        """Qui vérifie le mot de passe de l'agent (docs/cadrage/05-connexion-annuaire.md, section 6)."""

        LOCAL = "local", "Compte local"
        LDAP = "ldap", "Annuaire de la collectivité"
        # Fournisseur d'identité OpenID Connect (Microsoft Entra ID) : docs/cadrage/06-connexion-oidc.md.
        OIDC = "oidc", "Compte Microsoft de la collectivité"

    email = models.EmailField("e-mail", unique=True)
    full_name = models.CharField("nom complet", max_length=150)
    role = models.CharField("rôle", max_length=12, choices=Role.choices, default=Role.READER)
    # Version 1.2.0 : profil de droits du compte (Administration → Comptes → Profils). Le rôle ci-dessus et le droit
    # aux coordonnées (contacts_scope) en sont déduits à chaque enregistrement (save). Vide en base seulement pour
    # une ligne écrite par une version précédente du code (retour arrière) : elle reçoit son profil à son prochain
    # enregistrement, et ses droits restent ceux de son rôle (core.permissions.profile_of).
    profile = models.ForeignKey(
        Profile,
        verbose_name="profil",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="accounts",
    )
    teacher = models.ForeignKey(
        Teacher,
        verbose_name="professeur associé",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="accounts",
        help_text="Pour un compte Professeur : son propre agenda.",
    )
    all_teachers = models.BooleanField(
        "tous les agendas",
        default=True,
        help_text=(
            "Lecteurs, gestionnaires et professeurs : tous les agendas, ou ces agendas seulement (un professeur voit "
            "toujours son agenda et ceux qu'il gère en plus)."
        ),
    )
    perimeter = models.ManyToManyField(
        Teacher, verbose_name="agendas choisis", blank=True, related_name="+"
    )
    extra_managed = models.ManyToManyField(
        Teacher,
        verbose_name="professeurs gérés en plus",
        blank=True,
        related_name="+",
        help_text="Droit supplémentaire d'un professeur sur l'agenda de collègues.",
    )
    contacts_scope = models.CharField(
        "droit de voir les coordonnées des familles",
        max_length=8,
        choices=ContactsScope.choices,
        default=ContactsScope.NONE,
    )
    is_active = models.BooleanField("actif", default=True)
    # Droit de modifier les textes du site (Réglages → Textes du site), en plus du rôle Administrateur : case
    # « Modifier les textes du site » de la fiche d'un compte d'administrateur (Administration → Comptes), décochée au
    # départ. Voir core.permissions.can_edit_texts.
    can_edit_texts = models.BooleanField("peut modifier les textes du site", default=False, db_default=False)

    # Chiffré en base avec la clé du serveur RESCO_TOTP_KEY (core/totp_key.py) : en clair en Python seulement.
    totp_secret = EncryptedTotpSecretField(max_length=200, blank=True, editable=False)
    totp_confirmed_at = models.DateTimeField(null=True, blank=True, editable=False)
    totp_last_step = models.BigIntegerField(default=0, editable=False)
    failed_logins = models.PositiveIntegerField(default=0, editable=False)
    locked_until = models.DateTimeField(null=True, blank=True, editable=False)
    password_changed_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Annulation par l'agent des liens reçus par e-mail (« je ne suis pas à l'origine de cette demande ») : entre dans
    # le calcul des jetons (accounts/tokens.py), donc tout lien envoyé avant cette date cesse de fonctionner.
    links_revoked_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Jusqu'à cette date, le mot de passe SEUL suffit pour enregistrer un téléphone (compte local sans double
    # authentification) : administrateur créé sur le serveur (commande createadmin), ou double authentification
    # réinitialisée sur le serveur avec l'option qui le permet (commande resetmfa). Sinon, un téléphone ne
    # s'enregistre qu'au bout d'un lien reçu par e-mail (invitation, activation) : quelqu'un qui connaît seulement
    # le mot de passe ne peut pas enregistrer le sien (accounts.authentication.may_enroll_phone).
    password_enrollment_until = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    # Connexion par l'annuaire de la collectivité (LDAP / Active Directory). Les défauts sont
    # aussi posés en base (db_default) : un ancien code relancé sur une base migrée peut
    # toujours créer un compte, qui est alors local.
    auth_source = models.CharField(
        "mode de connexion",
        max_length=10,
        choices=AuthSource.choices,
        default=AuthSource.LOCAL,
        db_default=AuthSource.LOCAL,
    )
    # Identifiant immuable de l'entrée d'annuaire, « objectGUID:<uuid> » ou « entryUUID:<uuid> », ou de
    # l'agent chez le fournisseur d'identité, « oid:<oid>@<tid> » (Entra ID) ou « sub:<empreinte> »,
    # posé par l'administrateur au rattachement. Jamais affiché en entier, exporté ni journalisé.
    external_id = models.CharField(
        "identifiant dans l'annuaire", max_length=128, blank=True, default="", db_default="", editable=False
    )
    # Budget de mots de passe d'annuaire, distinct de failed_logins / locked_until (codes TOTP).
    ldap_failures = models.PositiveSmallIntegerField(default=0, db_default=0, editable=False)
    ldap_locked_until = models.DateTimeField(null=True, blank=True, editable=False)

    objects = StaffUserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name"]
        verbose_name = "compte agent"
        # La base impose les règles des comptes annuaire, même en cas d'UPDATE direct, de
        # restauration ou d'ancien code après un retour arrière : l'échec est fermé.
        constraints = [
            # Deux comptes ne peuvent pas être reliés à la même entrée de l'annuaire.
            models.UniqueConstraint(
                fields=["auth_source", "external_id"],
                condition=~Q(external_id=""),
                name="staffuser_external_id_unique",
            ),
            # Un compte annuaire ou du fournisseur d'identité a toujours un identifiant ; un compte local n'en a jamais.
            models.CheckConstraint(
                condition=(Q(auth_source__in=["ldap", "oidc"]) & ~Q(external_id=""))
                | (Q(auth_source="local") & Q(external_id="")),
                name="staffuser_external_id_matches_source",
            ),
            # Un compte qui n'est pas local n'a jamais de mot de passe local utilisable
            # (les mots de passe inutilisables de Django commencent par « ! »).
            models.CheckConstraint(
                condition=Q(auth_source="local") | Q(password__startswith=UNUSABLE_PASSWORD_PREFIX),
                name="staffuser_ldap_no_password",
            ),
            # Version 1.1.0 : la contrainte « un administrateur est toujours un compte local »
            # (staffuser_admin_is_local) est retirée (migration 0035). Le compte de secours est gardé par
            # l'application : il reste toujours au moins un administrateur local actif
            # (accounts.services.last_local_admin).
        ]

    def __str__(self):
        return self.full_name or self.email

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name.split(" ")[0] if self.full_name else self.email

    @property
    def has_mfa(self):
        return bool(self.totp_secret and self.totp_confirmed_at)

    @property
    def recovery_codes_remaining(self):
        """Codes de secours encore utilisables (accounts/recovery.py)."""
        return self.recovery_codes.filter(used_at__isnull=True).count()

    @property
    def is_local(self):
        """Le mot de passe est vérifié par l'application (le contraire se dit « n'est pas local »)."""
        return self.auth_source == self.AuthSource.LOCAL

    @property
    def is_invited(self):
        """Invitation en attente (compte local sans mot de passe utilisable) ou activation en attente
        (compte annuaire sans double authentification). Même règle que `StaffUser.objects.invited()`."""
        local = self.auth_source == self.AuthSource.LOCAL and not self.has_usable_password()
        external = self.auth_source in (self.AuthSource.LDAP, self.AuthSource.OIDC) and not self.has_mfa
        return local or external

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        # Valeurs lues en base : save() reconnaît ainsi un rôle ou des coordonnées posés directement par le code.
        instance._rights_loaded = (instance.__dict__.get("profile_id"), instance.__dict__.get("role"),
                                   instance.__dict__.get("contacts_scope"))
        return instance

    def apply_profile(self, profile=None):
        """Pose le profil, puis recopie dans le compte le rôle et le droit aux coordonnées qui en découlent.

        Sans profil donné : le profil actuel (relu en base, au cas où il vient d'être modifié), sauf si le code a posé
        directement un autre rôle ou d'autres coordonnées (code et jeux de données d'avant les profils) : le compte
        reçoit alors le profil qui donne exactement ces droits (Profile.for_legacy). Un compte sans profil aussi."""
        if profile is not None:
            self.profile = profile
        else:
            loaded = getattr(self, "_rights_loaded", None)
            legacy_change = loaded is not None and loaded[0] == self.profile_id and (
                (self.role, self.contacts_scope) != loaded[1:]
            )
            if self.profile_id is None or legacy_change:
                self.profile = Profile.for_legacy(self.role, self.contacts_scope)
            else:
                self.profile = Profile.objects.get(pk=self.profile_id)
        self.role = self.profile.derived_role
        self.contacts_scope = self.profile.contacts_scope

    def save(self, *args, **kwargs):
        synced = {"profile", "role", "contacts_scope"}
        update_fields = kwargs.get("update_fields")
        if update_fields is None or synced & set(update_fields):
            self.apply_profile()
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | synced
        super().save(*args, **kwargs)
        self._rights_loaded = (self.profile_id, self.role, self.contacts_scope)

    def set_password(self, raw_password):
        # Garde-fou en plus de la contrainte staffuser_ldap_no_password : un compte qui n'est pas
        # local n'a jamais de mot de passe local. set_password(None) (mot de passe inutilisable) reste permis.
        if raw_password is not None and not self.is_local:
            raise ValueError("Un compte de l'annuaire n'a pas de mot de passe local.")
        super().set_password(raw_password)
        self.password_changed_at = timezone.now()


# Compte supprimé définitivement par un administrateur (accounts.services.delete_account) : les journaux et
# l'historique gardent le nom de l'agent, recopié au moment de la suppression dans un champ texte de la ligne (le
# lien vers le compte, lui, devient vide). Ce texte suit le nom partout où l'interface dit « par qui ».
DELETED_ACCOUNT_TEXT = "compte supprimé"


def deleted_account_label(name):
    """« Prénom Nom (compte supprimé) », ou « Compte supprimé » si aucun nom n'a été gardé (ligne plus ancienne)."""
    name = (name or "").strip()
    return f"{name} ({DELETED_ACCOUNT_TEXT})" if name else DELETED_ACCOUNT_TEXT.capitalize()


def kept_name_field(verbose_name, max_length=150):
    """Champ texte figé (nom ou adresse d'un compte supprimé) : vide tant que le compte existe.

    db_default : une version précédente du code, relancée sur une base migrée (retour arrière en cours), peut toujours
    écrire une ligne sans connaître ce champ."""
    return models.CharField(verbose_name, max_length=max_length, blank=True, default="", db_default="", editable=False)


# ---------------------------------------------------------------------------
# Disponibilités
# ---------------------------------------------------------------------------


class WeeklyAvailability(models.Model):
    """Plage horaire récurrente chaque semaine (ex. : mardi 14:00 → 17:00)."""

    WEEKDAYS = [
        (0, "Lundi"),
        (1, "Mardi"),
        (2, "Mercredi"),
        (3, "Jeudi"),
        (4, "Vendredi"),
        (5, "Samedi"),
        (6, "Dimanche"),
    ]

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="weekly_availabilities")
    weekday = models.PositiveSmallIntegerField("jour", choices=WEEKDAYS)
    start_time = models.TimeField("début")
    end_time = models.TimeField("fin")
    valid_from = models.DateField("à partir du", null=True, blank=True)
    valid_until = models.DateField("jusqu'au", null=True, blank=True)
    # Durée d'un rendez-vous sur ces horaires ; vide : durée habituelle du professeur (slot_minutes).
    duration = slot_duration_field()

    class Meta:
        ordering = ["teacher", "weekday", "start_time"]
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="weekly_end_after_start"),
            models.CheckConstraint(condition=Q(weekday__lte=6), name="weekly_weekday_valid"),
            slot_duration_constraint("weekly"),
        ]
        verbose_name = "horaire habituel"

    def __str__(self):
        return f"{self.get_weekday_display()} {self.start_time:%H:%M}–{self.end_time:%H:%M}"

    def slot_minutes(self, teacher=None):
        """Durée réelle d'un rendez-vous sur ces horaires : la sienne, sinon celle du professeur (`teacher` évite une
        requête quand il est déjà lu)."""
        return self.duration or (teacher or self.teacher).default_duration


class AvailabilityException(models.Model):
    """Ouverture ponctuelle ou fermeture (absence, vacances…)."""

    class Kind(models.TextChoices):
        OPEN = "open", "Créneaux ponctuels ou prioritaires"
        CLOSED = "closed", "Fermeture"

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="exceptions")
    kind = models.CharField("type", max_length=6, choices=Kind.choices)
    starts_at = models.DateTimeField("début")
    ends_at = models.DateTimeField("fin")
    reason = models.CharField("motif", max_length=200, blank=True)
    # Ouverture « prioritaire » (core/services/priority.py) : ses créneaux restent proposés à tous, mais en priorité aux
    # élèves décrits par priority_reason (« élèves qui préparent un examen » par défaut). La famille répond à une
    # question en réservant ; sa réponse est gardée sur le rendez-vous (Booking.priority_answer).
    priority = models.BooleanField("créneaux prioritaires", default=False, db_default=False)
    priority_reason = models.CharField(
        "proposés en priorité aux", max_length=120, blank=True, default="", db_default=""
    )
    # Remplacement d'un rendez-vous pris avec la réponse « Non » par celui d'un élève prioritaire : possible jusqu'à
    # ce nombre d'heures avant le début de chaque rendez-vous de la tranche. Vide : pas de remplacement. Réglé par
    # l'agent pour chaque ouverture (pré-rempli avec SiteSettings.priority_replace_hours).
    replace_hours = models.PositiveSmallIntegerField(
        "remplacement possible jusqu'à (heures avant le rendez-vous)",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(720)],
    )
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    # Catégorie et couleur dans l'agenda des agents (jamais montrées aux familles).
    category = item_category_field()
    color = item_color_field()
    # Ouverture répétée chaque semaine (même valeur sur chaque occurrence) ; vide pour une ouverture seule.
    series = item_series_field()
    # Créneaux ponctuels ou prioritaires : durée d'un rendez-vous ; vide : durée habituelle du professeur. Sans objet
    # pour une fermeture (toujours vide).
    duration = slot_duration_field()
    # Fermeture de l'établissement (MET-02) : même valeur sur les fermetures de tous les professeurs créées ensemble
    # pour une même période (administration/views_school_closure.py) ; vide pour une fermeture d'un seul professeur.
    # Chaque fermeture reste une ligne ordinaire du professeur : le calcul des créneaux n'en tient pas compte.
    school_closure = models.UUIDField("fermeture de l'établissement", null=True, blank=True, editable=False,
                                      db_index=True)

    class Meta:
        ordering = ["starts_at"]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="exception_end_after_start"),
            item_color_constraint("exception"),
            slot_duration_constraint("exception"),
        ]
        verbose_name = "créneaux ponctuels ou fermeture"

    def slot_minutes(self, teacher=None):
        """Durée réelle d'un rendez-vous sur ces créneaux : la sienne, sinon celle du professeur."""
        return self.duration or (teacher or self.teacher).default_duration


class PersonalSlot(models.Model):
    """Créneau personnel d'un agenda : réunion, concert, répétition, simple note…

    - Vu SEULEMENT par les agents qui voient l'agenda de ce professeur (core.permissions.visible_teacher_ids) ; jamais
      par les familles (pages publiques, version intégrée, lien personnel, e-mails, exports qui leur sont remis).
    - Ajouté, modifié et supprimé par un agent qui gère cet agenda (managed_teacher_ids) : core/services/personal.py
      (écritures, sous le verrou du professeur) et staff/personnels.py (pages, ouvertes depuis l'agenda).
    - « Bloquer les réservations » (coché par défaut) : ses heures ne sont plus proposées aux familles
      (core/services/availability.py). Un agent qui place quand même un rendez-vous dessus le confirme
      (core.services.booking.PersonalSlotConflict). Les rendez-vous déjà pris ne sont JAMAIS annulés : l'agent qui
      ajoute le créneau en est seulement prévenu. Non bloquant : une simple note dans l'agenda.
    - Titre et note sont des textes libres d'un agent (ils peuvent citer une personne) : le créneau est supprimé par la
      purge quand il est terminé depuis plus de SiteSettings.retention_months mois, comme les rendez-vous anciens sont
      anonymisés (notifications.services.purge_old_data). Il figure dans l'export complet de l'administrateur.
    """

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="personal_slots")
    starts_at = models.DateTimeField("début")
    ends_at = models.DateTimeField("fin")
    title = models.CharField("titre", max_length=80)
    note = models.CharField("note", max_length=500, blank=True, default="", db_default="")
    blocks_bookings = models.BooleanField("bloque les réservations", default=True, db_default=True)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Nom de l'auteur recopié si son compte est supprimé (accounts.services.keep_names_of_deleted_account).
    created_by_name = kept_name_field("ajouté par (compte supprimé)")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Catégorie (« Réunion », « Concert »… ; vide : « Personnel ») et couleur propre dans l'agenda.
    category = item_category_field()
    color = item_color_field()
    # Créneau répété chaque semaine (même valeur sur chaque occurrence) ; vide pour un créneau seul.
    series = item_series_field()

    class Meta:
        ordering = ["starts_at", "pk"]
        indexes = [models.Index(fields=["teacher", "starts_at"])]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="personal_slot_end_after_start"),
            item_color_constraint("personal_slot"),
        ]
        verbose_name = "créneau personnel"
        verbose_name_plural = "créneaux personnels"

    def __str__(self):
        return self.title

    @property
    def created_by_label(self):
        """Auteur affiché : son nom, « Prénom Nom (compte supprimé) », ou "" (inconnu)."""
        if self.created_by is not None:
            return self.created_by.full_name or self.created_by.email
        return deleted_account_label(self.created_by_name) if self.created_by_name else ""


# ---------------------------------------------------------------------------
# Réservations
# ---------------------------------------------------------------------------


def new_reference():
    # 8 caractères sans ambiguïté (pas de 0/O, 1/I/L).
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


class Booking(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "À venir"
        ATTENDED = "attended", "Venu"
        ABSENT = "absent", "Absent"
        CANCELLED = "cancelled", "Annulé"
        # Réservation en ligne qui attend que la famille clique sur le lien reçu par e-mail
        # (SiteSettings.require_email_confirmation, core/services/confirmation.py). Le créneau est bloqué
        # (la contrainte booking_no_overlap ne laisse de côté que les annulés), mais le professeur n'est
        # pas prévenu et aucun rappel ne part. Sans confirmation à temps, le rendez-vous est annulé.
        PENDING = "pending", "En attente de confirmation"
        # Demande d'un élève prioritaire (réponse « Oui ») sur un créneau prioritaire déjà réservé avec la réponse
        # « Non », quand la confirmation par e-mail est exigée (core/services/priority.py). Elle N'OCCUPE PAS le
        # créneau (la contrainte booking_no_overlap la laisse de côté, comme un rendez-vous annulé) : le rendez-vous
        # « Non » reste en place tant que la famille prioritaire n'a pas confirmé. À la confirmation, le remplacement
        # se fait s'il est encore possible ; sinon la demande est annulée. Sans confirmation à temps, elle expire.
        CLAIM = "claim", "Demande prioritaire à confirmer"

    # Statuts d'un rendez-vous à venir qui occupe son créneau (annulable par un agent, une fermeture…).
    UPCOMING_STATUSES = (Status.CONFIRMED, Status.PENDING)
    # Statuts qui n'occupent PAS le créneau : la contrainte booking_no_overlap et le calcul des disponibilités les
    # laissent de côté.
    FREEING_STATUSES = (Status.CANCELLED, Status.CLAIM)
    # Réservations en ligne qui attendent la confirmation de la famille par e-mail (échéance confirm_by).
    AWAITING_STATUSES = (Status.PENDING, Status.CLAIM)

    class PriorityAnswer(models.TextChoices):
        """Réponse de la famille (ou de l'agent) à la question d'un créneau prioritaire."""

        YES = "yes", "Oui"
        NO = "no", "Non"

    class Source(models.TextChoices):
        PUBLIC = "public", "Réservation en ligne"
        STAFF = "staff", "Saisie par un agent"

    reference = models.CharField("référence", max_length=12, unique=True, default=new_reference, editable=False)
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    teacher = models.ForeignKey(Teacher, on_delete=models.PROTECT, related_name="bookings")
    starts_at = models.DateTimeField("début")
    ends_at = models.DateTimeField("fin")
    status = models.CharField("statut", max_length=10, choices=Status.choices, default=Status.CONFIRMED)
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.PUBLIC)

    student_last_name = models.CharField("nom de l'élève", max_length=120)
    student_first_name = models.CharField("prénom de l'élève", max_length=120)
    instrument = models.CharField("instrument", max_length=80)
    # Classe : n'est plus demandée. La colonne garde les valeurs saisies avant ; elles ne s'affichent plus que dans
    # l'historique du rendez-vous et les exports (export complet, extrait RGPD). Aucun nouveau rendez-vous n'en a.
    class_name = models.CharField("classe", max_length=80, blank=True)
    email = models.EmailField("e-mail de contact", max_length=254)
    phone = models.CharField("téléphone", max_length=40, blank=True)

    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField("motif d'annulation", max_length=300, blank=True)
    anonymized_at = models.DateTimeField(null=True, blank=True)
    # Confirmation par e-mail (core/services/confirmation.py). `confirm_by` n'est renseigné que pour une
    # réservation en ligne soumise à la confirmation : c'est l'échéance après laquelle le créneau est libéré.
    # `confirmed_at` : instant où la famille a confirmé. confirm_by renseigné ET confirmed_at vide = réservation
    # jamais confirmée (en attente, ou annulée avant confirmation) : elle est comptée à part dans les rapports.
    confirm_by = models.DateTimeField("à confirmer avant", null=True, blank=True, editable=False)
    confirmed_at = models.DateTimeField("confirmé par la famille le", null=True, blank=True, editable=False)
    # Créneau prioritaire (core/services/priority.py) : motif de l'ouverture au moment de la réservation (vide : créneau
    # ordinaire) et réponse à la question (« yes », « no », ou vide si personne n'a répondu : rendez-vous saisi par un
    # agent sans réponse, ou créneau ordinaire). La réponse est une donnée de la famille : effacée par l'anonymisation.
    priority_reason = models.CharField(
        "créneau prioritaire (proposé en priorité aux)", max_length=120, blank=True, default="", db_default=""
    )
    priority_answer = models.CharField(
        "réponse à la question du créneau prioritaire",
        max_length=3,
        choices=PriorityAnswer.choices,
        blank=True,
        default="",
        db_default="",
    )
    # Rendez-vous « Non » annulé parce qu'un élève prioritaire a pris sa place : le rendez-vous qui l'a remplacé
    # (historique « qui remplace qui », page du lien personnel). Un rendez-vous remplacé ne revient jamais tout seul.
    replaced_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="replaced", editable=False
    )
    # Catégorie et couleur dans l'agenda des agents (core.services.booking.set_agenda_look) : jamais montrées à la
    # famille, ni dans ses e-mails. Ce ne sont pas des données de la famille : l'anonymisation les garde.
    category = item_category_field()
    color = item_color_field()

    class Meta:
        ordering = ["starts_at"]
        indexes = [
            models.Index(fields=["teacher", "starts_at"]),
            models.Index(fields=["starts_at"]),
            models.Index(fields=["email"]),
            # Recherche, chaque minute, des réservations en attente dont l'échéance est passée.
            models.Index(fields=["confirm_by"], condition=Q(status="pending"), name="booking_pending_confirm_by"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="booking_end_after_start"),
            # Statut parmi les valeurs permises (MET-05) ; liste tenue égale à Status.values (test core/tests).
            models.CheckConstraint(
                condition=Q(status__in=["confirmed", "attended", "absent", "cancelled", "pending", "claim"]),
                name="booking_status_valid",
            ),
            item_color_constraint("booking"),
            # Garantie physique : jamais deux rendez-vous actifs qui se chevauchent
            # pour un même professeur (ENF-05). Intervalles semi-ouverts [début, fin).
            # Une demande prioritaire à confirmer (« claim ») n'occupe pas le créneau : elle est laissée de côté,
            # comme un rendez-vous annulé. Elle ne devient un rendez-vous qu'après l'annulation de celui qu'elle
            # remplace, dans la même transaction (core/services/priority.py).
            # Un rendez-vous anonymisé est aussi laissé de côté (audit RGP-06) : son début est ramené au premier jour
            # du mois (notifications.services._blur_booking), il n'occupe plus aucun créneau réel. Il est toujours
            # passé ou annulé (l'effacement annule d'abord les rendez-vous à venir).
            ExclusionConstraint(
                name="booking_no_overlap",
                expressions=[
                    ("teacher", RangeOperators.EQUAL),
                    (TsTzRange("starts_at", "ends_at", RangeBoundary()), RangeOperators.OVERLAPS),
                ],
                condition=~Q(status__in=["cancelled", "claim"]) & Q(anonymized_at__isnull=True),
            ),
        ]
        verbose_name = "rendez-vous"

    def __str__(self):
        return f"{self.reference} · {self.student_first_name} {self.student_last_name}"

    @property
    def duration(self):
        # En UTC, comme Slot.duration : deux heures du MÊME fuseau se soustraient « à l'heure murale » en Python, ce
        # qui donnait -30 min juste après une réservation dans l'heure répétée du passage à l'heure d'hiver.
        utc = dt.timezone.utc
        return int((self.ends_at.astimezone(utc) - self.starts_at.astimezone(utc)).total_seconds() // 60)

    @property
    def is_active(self):
        return self.status != self.Status.CANCELLED

    @property
    def never_confirmed(self):
        """Réservation soumise à la confirmation par e-mail et jamais confirmée (en attente ou annulée avant)."""
        return self.confirm_by is not None and self.confirmed_at is None

    @property
    def student_name(self):
        return f"{self.student_first_name} {self.student_last_name}".strip()

    @property
    def on_priority_slot(self):
        """Vrai si le rendez-vous a été pris (ou déplacé) sur un créneau prioritaire."""
        return bool(self.priority_reason)

    def display_status(self, now=None):
        """Libellé affiché : un rendez-vous passé sans présence saisie est « À renseigner »."""
        now = now or timezone.now()
        if self.status == self.Status.CONFIRMED and self.starts_at <= now:
            return "À renseigner"
        return self.get_status_display()

    def status_key(self, now=None):
        now = now or timezone.now()
        if self.status == self.Status.CONFIRMED and self.starts_at <= now:
            return "unrecorded"
        return self.status


class PersonalLink(models.Model):
    """Lien personnel envoyé à la famille. Sel et empreinte du jeton sont stockés, jamais le jeton lui-même."""

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="links")
    # Le jeton est recalculable à partir du sel et de la clé du serveur (HMAC),
    # ce qui permet de remettre le même lien dans chaque e-mail sans le stocker.
    salt = models.CharField(max_length=32)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class BookingEvent(models.Model):
    """Historique d'un rendez-vous : qui a fait quoi, quand, avec quelles valeurs."""

    class ActorType(models.TextChoices):
        FAMILY = "family", "Famille"
        STAFF = "staff", "Agent"
        SYSTEM = "system", "Système"

    class Action(models.TextChoices):
        CREATED = "created", "Réservation"
        UPDATED = "updated", "Modification des informations"
        MOVED = "moved", "Déplacement"
        CANCELLED = "cancelled", "Annulation"
        ATTENDANCE = "attendance", "Présence"
        LINK_REVOKED = "link_revoked", "Désactivation du lien personnel"
        LINK_SENT = "link_sent", "Envoi d'un nouveau lien personnel"
        ANONYMIZED = "anonymized", "Anonymisation (durée de conservation)"
        # Confirmation par e-mail des réservations en ligne (core/services/confirmation.py).
        CONFIRMED = "confirmed", "Confirmation par la famille"
        EXPIRED = "expired", "Annulation faute de confirmation"
        CONFIRMATION_SENT = "confirm_sent", "Nouvel envoi de l'e-mail de confirmation"
        # « Recevoir de nouveau mes liens » (core/services/link_resend.py) : le lien actif, inchangé, est renvoyé.
        LINK_RESENT = "link_resent", "Lien personnel renvoyé à la demande de la famille"

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(default=timezone.now)
    actor_type = models.CharField(max_length=8, choices=ActorType.choices)
    actor = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    actor_label = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=16, choices=Action.choices)
    changes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["at", "id"]
        # Le récapitulatif des professeurs cherche chaque minute les événements des dernières 24 heures
        # (notifications.services._recent_changes) : sans index, toute la table était relue, et elle grossit avec les
        # années (l'historique des rendez-vous anonymisés est gardé).
        # Second index : la purge de nuit cherche, pour chaque rendez-vous, les historiques qui citent sa référence
        # (notifications.services._blur_booking).
        indexes = [
            models.Index(fields=["at"], name="core_bookingevent_at_idx"),
            # Sans file d'attente (fastupdate) : elle serait relue en entier à chaque recherche.
            GinIndex(
                fields=["changes"], name="bookingevent_changes_gin", opclasses=["jsonb_path_ops"], fastupdate=False
            ),
        ]


class BulkCancellation(models.Model):
    """Annulation en masse de rendez-vous par un agent (EF-23), par exemple après des réservations parasites.

    Une ligne par opération. La clé unique `key`, tirée au hasard sur la page de récapitulatif, rend
    l'opération idempotente : un double clic ou un rechargement retrouve la même opération au lieu d'en
    lancer une seconde. Les critères peuvent contenir une adresse e-mail : la ligne est purgée avec les
    journaux (durée de conservation des journaux).
    """

    # Début de la ligne de critère qui cite une adresse e-mail : masquée à l'affichage pour un agent sans accès
    # aux coordonnées, effacée par le droit à l'effacement (notifications.services.erase_personal_data).
    EMAIL_CRITERION = "Adresse e-mail\u00a0: "

    key = models.CharField(max_length=64, unique=True, editable=False)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Nom de l'agent, recopié si son compte est supprimé (deleted_account_label).
    created_by_name = kept_name_field("demandée par (compte supprimé)")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    criteria = models.JSONField("critères", default=list, blank=True)
    reason = models.CharField("motif", max_length=300)
    fraud = models.BooleanField("réservations frauduleuses", default=False)
    notify_family = models.BooleanField("familles prévenues", default=False)
    requested = models.PositiveIntegerField("rendez-vous sélectionnés", default=0)
    cancelled_ids = models.JSONField("rendez-vous annulés", default=list, blank=True)
    skipped = models.PositiveIntegerField("rendez-vous non annulés", default=0)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "annulation en masse"

    @property
    def created_by_label(self):
        """Qui l'a demandée : le nom de l'agent, même si son compte a été supprimé depuis."""
        if self.created_by is not None:
            return self.created_by.full_name or self.created_by.email
        return deleted_account_label(self.created_by_name)


class BlockedEmail(models.Model):
    """Adresse e-mail ou domaine interdit pour les NOUVELLES réservations en ligne (EF-24).

    Géré par les administrateurs. Une adresse est enregistrée sous sa forme canonique (minuscules, sans
    la partie « +… » : bloquer jean@exemple.fr bloque aussi jean+1@exemple.fr). Un domaine bloque aussi
    ses sous-domaines (exemple.fr bloque mail.exemple.fr).
    """

    class Kind(models.TextChoices):
        ADDRESS = "address", "Adresse e-mail"
        DOMAIN = "domain", "Domaine"

    kind = models.CharField("type", max_length=8, choices=Kind.choices)
    value = models.CharField("valeur", max_length=254)
    reason = models.CharField("motif", max_length=200, blank=True)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Nom de l'agent, recopié si son compte est supprimé (deleted_account_label).
    created_by_name = kept_name_field("ajoutée par (compte supprimé)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["kind", "value"]
        constraints = [models.UniqueConstraint(fields=["kind", "value"], name="blockedemail_unique_value")]
        verbose_name = "adresse ou domaine bloqué"

    def __str__(self):
        return self.value

    @property
    def created_by_label(self):
        """Qui l'a ajoutée : le nom de l'agent, même si son compte a été supprimé depuis."""
        if self.created_by is not None:
            return self.created_by.full_name or self.created_by.email
        return deleted_account_label(self.created_by_name)


# ---------------------------------------------------------------------------
# Messagerie (file d'attente persistante)
# ---------------------------------------------------------------------------


class OutboundEmail(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        SENT = "sent", "Envoyé"
        FAILED = "failed", "En échec"
        CANCELLED = "cancelled", "Annulé"

    # Essais d'envoi au plus. Un message « en échec » qui en a moins a été refusé définitivement par le serveur du
    # destinataire (notifications.services._record_failure ; /sante distingue les deux cas).
    MAX_ATTEMPTS = 8

    kind = models.CharField(max_length=40)
    dedupe_key = models.CharField(max_length=200, unique=True)
    booking = models.ForeignKey(Booking, null=True, blank=True, on_delete=models.SET_NULL, related_name="emails")
    to_address = models.EmailField(max_length=254)
    subject = models.CharField(max_length=250)
    body_text = models.TextField()
    # Ancienne invitation d'agenda (texte iCalendar) jointe à l'e-mail d'un professeur par le lien avec Outlook,
    # retiré en version 0.7.0-rc2 : plus rien ne l'écrit ni ne l'envoie (toujours vide pour un nouveau message). Une
    # valeur venue d'une version précédente est effacée avec le texte du message (envoi, annulation :
    # core.services.mail.cancel). Colonne gardée pour un retour arrière simple ; une version suivante pourra la retirer.
    calendar_text = models.TextField(blank=True, default="", db_default="")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["status", "next_attempt_at"])]
        # Statut parmi les valeurs permises (MET-05) ; liste tenue égale à Status.values (test core/tests).
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["pending", "sent", "failed", "cancelled"]), name="outbound_email_status_valid"
            )
        ]


# ---------------------------------------------------------------------------
# Paramètres, sécurité, rapports
# ---------------------------------------------------------------------------


class StaffRecoveryCode(models.Model):
    """Code de secours de la double authentification (accounts/recovery.py), à usage unique.

    Seule l'empreinte est stockée : HMAC-SHA256 du code avec une clé dérivée de RESCO_TOTP_KEY (hors base).
    `key_id` dit quelle clé a servi (rotation). Un code utilisé garde sa ligne (`used_at`) jusqu'à la
    prochaine génération : on peut ainsi distinguer « déjà utilisé » de « faux » dans le journal.
    """

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="recovery_codes")
    code_hash = models.CharField(max_length=64)
    key_id = models.CharField(max_length=16)
    created_at = models.DateTimeField(default=timezone.now)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "code_hash"], name="recoverycode_unique_hash"),
        ]
        verbose_name = "code de secours"


class StaffSession(models.Model):
    """Session ouverte par un agent après la double authentification (accounts/sessions.py).

    Sert à limiter le nombre de sessions simultanées d'un agent (la plus ancienne est fermée au-delà de la limite)
    et à les lui montrer (page « Mes sessions »). Données réduites au minimum : appareil approximatif (« Firefox ·
    Windows », jamais l'en-tête complet du navigateur) et adresse IP déjà masquée (« 192.0.2.x »). Une ligne est
    effacée à la déconnexion, à la fermeture de la session ; celle d'une session terminée autrement (inactivité,
    durée maximale, mot de passe changé) l'est à la connexion suivante de l'agent ou à sa page « Mes sessions », et
    au plus tard par la purge nocturne qui suit l'expiration de la session en base. Jamais sauvegardée.
    `session_key` suit la clé de la session Django quand celle-ci change (core.session_store).
    """

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="open_sessions")
    session_key = models.CharField(max_length=40, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    device = models.CharField("appareil", max_length=60, blank=True)
    network = models.CharField("adresse (masquée)", max_length=45, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name = "session d'agent"

    @classmethod
    def purge_closed(cls):
        """Efface les lignes des sessions qui n'existent plus ou ont expiré (déconnexion par effacement de la session,
        fermeture par un administrateur, durée dépassée). Appelée à chaque connexion et par la purge nocturne."""
        from django.contrib.sessions.models import Session

        alive = Session.objects.filter(session_key=models.OuterRef("session_key"), expire_date__gt=timezone.now())
        return cls.objects.filter(~models.Exists(alive)).delete()[0]


# Date de la première déclaration d'accessibilité livrée avec l'application (l'administrateur la change après un audit).
ACCESSIBILITY_DECLARED_ON = dt.date(2026, 11, 4)


def accessibility_declared_on():
    return ACCESSIBILITY_DECLARED_ON


# Valeurs de départ des mentions sur les données personnelles, données par le délégué à la protection des données de
# la collectivité ; l'administrateur peut les changer (Administration → Paramètres, « Informations aux familles »).
CONTROLLER_NAME = "Montluçon Communauté"
DPO_CONTACT = "dpo@montlucon-communaute.fr"


class SiteSettings(models.Model):
    """Paramètres modifiables par l'administrateur (ligne unique, id = 1)."""

    organization_name = models.CharField("nom de l'établissement", max_length=150, default="Conservatoire de Montluçon")
    service_name = models.CharField("nom du service", max_length=150, default="Réservation de créneaux")
    contact_email = models.EmailField("e-mail de contact", blank=True)
    contact_phone = models.CharField("téléphone de contact", max_length=40, blank=True)
    booking_horizon_days = models.PositiveSmallIntegerField(
        "réservations ouvertes à l'avance (jours)",
        default=180,
        validators=[MinValueValidator(1), MaxValueValidator(730)],
    )
    reminder_hours = models.PositiveSmallIntegerField(
        "rappel avant le rendez-vous (heures, 0 = aucun)", default=24, validators=[MaxValueValidator(336)]
    )
    family_cutoff_hours = models.PositiveSmallIntegerField(
        "délai limite de modification par la famille (heures)", default=0, validators=[MaxValueValidator(720)]
    )
    # Audit MET-03 : délai minimal entre la réservation en ligne et le début du rendez-vous. 0 (défaut) : aucun délai,
    # comportement d'avant ce réglage. Familles seulement (core.services.availability.free_slots_by_day, family=True).
    booking_min_notice_hours = models.PositiveSmallIntegerField(
        "délai minimal avant un rendez-vous réservé en ligne (heures)",
        default=0,
        validators=[MaxValueValidator(720)],
    )
    max_active_bookings_per_email = models.PositiveSmallIntegerField(
        "rendez-vous à venir par e-mail (0 = sans limite)", default=0
    )
    retention_months = models.PositiveSmallIntegerField(
        "conservation des données personnelles après le rendez-vous (mois)",
        default=12,
        validators=[MinValueValidator(1), MaxValueValidator(120)],
    )
    log_retention_months = models.PositiveSmallIntegerField(
        "conservation des journaux (mois)", default=12, validators=[MinValueValidator(1), MaxValueValidator(60)]
    )
    # Journal des consultations de données personnelles (DataAccessLog) : durée propre, à valider avec le DPO.
    access_log_retention_months = models.PositiveSmallIntegerField(
        "conservation du journal des consultations (mois)",
        default=12,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
    )
    # Lien personnel (audit RGP-15) : nombre de jours, après la fin du rendez-vous, pendant lesquels le lien envoyé à
    # la famille s'ouvre encore (core.services.tokens.link_expired). Vide : jusqu'à l'anonymisation du rendez-vous,
    # comme avant ce réglage. La valeur est une durée de conservation : à fixer avec le délégué à la protection des
    # données.
    personal_link_days = models.PositiveSmallIntegerField(
        "validité du lien personnel après le rendez-vous (jours)",
        null=True,
        blank=True,
        default=None,
        db_default=None,
        validators=[MinValueValidator(1), MaxValueValidator(3660)],
    )
    # Liste de blocage (EF-24) : une ADRESSE bloquée est retirée automatiquement après cette durée (purge de nuit) ;
    # les domaines restent jusqu'à leur retrait par un administrateur (audit rgpd-donnees#5).
    blocklist_retention_months = models.PositiveSmallIntegerField(
        "conservation des adresses bloquées (mois)",
        default=12,
        db_default=12,
        validators=[MinValueValidator(1), MaxValueValidator(120)],
    )
    embed_allowed_origins = models.TextField(
        "sites autorisés à intégrer la réservation",
        blank=True,
        help_text="Une adresse par ligne, par exemple https://www.exemple.fr",
    )
    privacy_notice = models.TextField("mentions d'information (RGPD)", blank=True)
    # Responsable du traitement (RGPD, article 13) : la collectivité dont relève le conservatoire, nommée sur la page
    # « Confidentialité ». Distinct du nom de l'établissement, que les familles connaissent.
    controller_name = models.CharField(
        "responsable du traitement", max_length=150, default=CONTROLLER_NAME, db_default=CONTROLLER_NAME
    )
    # Coordonnées du délégué à la protection des données (RGPD, article 13) : page « Confidentialité » (encadré en
    # haut de page, adresse e-mail cliquable), mention du formulaire de réservation et pied des e-mails. Vide : la
    # page invite à passer par le conservatoire.
    dpo_contact = models.CharField(
        "contact du délégué à la protection des données",
        max_length=300,
        blank=True,
        default=DPO_CONTACT,
        db_default=DPO_CONTACT,
    )
    # Domaines acceptés pour les adresses de notification des professeurs (core/services/mail.py). Vide : toutes les
    # adresses sont acceptées (comportement d'avant ce réglage). Un domaine par ligne, sans « @ ».
    notification_domains = models.TextField(
        "domaines autorisés pour les adresses de notification des professeurs", blank=True, default="", db_default=""
    )
    # Confirmation par e-mail des réservations en ligne (core/services/confirmation.py). Désactivée par défaut :
    # le parcours habituel ne change pas tant que l'administrateur ne l'active pas. Valeurs aussi posées en base
    # (db_default) : un ancien code relancé sur une base migrée peut toujours créer la ligne des paramètres.
    require_email_confirmation = models.BooleanField(
        "exiger la confirmation par e-mail des réservations en ligne", default=False, db_default=False
    )
    confirmation_minutes = models.PositiveSmallIntegerField(
        "délai de confirmation (minutes)",
        default=30,
        db_default=30,
        validators=[MinValueValidator(10), MaxValueValidator(1440)],
    )
    # Déconnexion automatique de l'espace agents après une période sans activité (core.middleware).
    staff_idle_minutes = models.PositiveSmallIntegerField(
        "déconnexion après inactivité (minutes)",
        default=30,
        validators=[MinValueValidator(5), MaxValueValidator(240)],
    )
    # Sessions simultanées d'un même agent (accounts/sessions.py) : au-delà, la plus ancienne est fermée.
    staff_max_sessions = models.PositiveSmallIntegerField(
        "sessions simultanées par agent",
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    # Créneaux prioritaires (core/services/priority.py) : délai proposé par défaut dans le formulaire d'une ouverture
    # prioritaire, pour le remplacement d'un rendez-vous « Non » (chaque ouverture garde son propre réglage).
    priority_replace_hours = models.PositiveSmallIntegerField(
        "délai de remplacement proposé par défaut (heures avant le rendez-vous)",
        default=48,
        db_default=48,
        validators=[MinValueValidator(1), MaxValueValidator(720)],
    )

    # Déclaration d'accessibilité (loi n° 2005-102, article 47 ; décret n° 2019-768) : état de conformité au RGAA,
    # affiché sur la page « Accessibilité » et dans le pied de chaque page. Sans audit, l'état est « non conforme ».
    # Modifiable par l'administrateur après un audit, sans développeur.
    class Accessibility(models.TextChoices):
        NONE = "non", "non conforme"
        PARTIAL = "partial", "partiellement conforme"
        FULL = "full", "totalement conforme"

    accessibility_status = models.CharField(
        "état de conformité au RGAA",
        max_length=8,
        choices=Accessibility.choices,
        default=Accessibility.NONE,
        db_default=Accessibility.NONE,
    )
    accessibility_date = models.DateField(
        "date de la déclaration d'accessibilité",
        default=accessibility_declared_on,
        db_default=ACCESSIBILITY_DECLARED_ON,
    )
    accessibility_results = models.TextField(
        "résultats de l'audit d'accessibilité", blank=True, default="", db_default=""
    )
    accessibility_schema_url = models.URLField(
        "adresse du schéma pluriannuel de mise en accessibilité", max_length=500, blank=True, default="", db_default=""
    )
    accessibility_plan_url = models.URLField(
        "adresse du plan d'action de l'année", max_length=500, blank=True, default="", db_default=""
    )
    # Mentions du modèle de déclaration du RGAA 4.1 (audit ACC-01) : qui a fait l'audit, contenus non accessibles,
    # environnement de test, outils, pages vérifiées. Vides par défaut : l'administrateur les remplit après l'audit,
    # rien n'est inventé ; tant qu'ils manquent, la page du réglage dit ce qui reste à compléter.
    accessibility_auditor = models.CharField(
        "auditeurs (personnes ou organisme)", max_length=300, blank=True, default="", db_default=""
    )
    accessibility_non_compliant = models.TextField(
        "contenus non accessibles", blank=True, default="", db_default=""
    )
    accessibility_test_environment = models.TextField(
        "environnement de test (navigateurs et aides techniques)", blank=True, default="", db_default=""
    )
    accessibility_tools = models.TextField(
        "outils utilisés pour évaluer l'accessibilité", blank=True, default="", db_default=""
    )
    accessibility_pages = models.TextField(
        "pages ayant fait l'objet de la vérification", blank=True, default="", db_default=""
    )
    # Ancien lien avec Outlook (abonnement d'agenda, invitations jointes aux e-mails des professeurs, nom de l'élève),
    # retiré en version 0.7.0-rc2 : le code ne lit plus ces trois réglages, même s'ils valent « activé » dans une base
    # venue d'une version précédente. Colonnes gardées pour un retour arrière simple ; une version suivante pourra les
    # retirer (docs/reprise-developpeur.md).
    outlook_feed_enabled = models.BooleanField("abonnement d'agenda pour Outlook", default=False, db_default=False)
    outlook_invitations_enabled = models.BooleanField(
        "invitations jointes aux e-mails des professeurs", default=False, db_default=False
    )
    outlook_student_names = models.BooleanField("nom de l'élève dans Outlook", default=False, db_default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "réglages"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def allowed_origins(self):
        return [line.strip().rstrip("/") for line in self.embed_allowed_origins.splitlines() if line.strip()]

    def notification_domain_list(self):
        """Domaines autorisés pour les adresses de notification des professeurs, tels que saisis (liste vide : tous).

        La comparaison avec une adresse se fait dans core.services.mail (domain_allowed).
        """
        domains = []
        for line in (self.notification_domains or "").splitlines():
            domain = line.strip().lstrip("@").strip().lower().rstrip(".")
            if domain and domain not in domains:
                domains.append(domain)
        return domains

    @property
    def contact_phone_href(self):
        """Numéro du conservatoire pour un lien « tel: » (chiffres seulement), ou "" s'il n'y en a pas d'utilisable.

        Un téléphone saisi sans aucun chiffre (le formulaire accepte « ------ ») ne compte pas : jamais de lien vide.
        """
        return phone_href(self.contact_phone)

    @property
    def has_contact(self):
        """Vrai si les familles ont au moins un moyen de joindre le conservatoire (téléphone ou e-mail).

        Faux : les pages et les e-mails qui renvoient vers le conservatoire le disent sans lien ni coordonnée
        (gabarits resco/_contact.html et emails/_contact.txt), et l'administrateur en est averti (Paramètres, tableau
        de bord, contrôle resco.W201 de core/checks.py).
        """
        return bool((self.contact_email or "").strip() or self.contact_phone_href)

    def accessibility_missing(self):
        """Mentions de la déclaration d'accessibilité qui restent à remplir, dans l'ordre de la page du réglage.

        Liste de (nom du réglage, libellé). Le modèle de déclaration du RGAA 4.1 attend les résultats de l'audit, les
        contenus non accessibles (sauf site totalement conforme), l'environnement de test, les outils, les pages
        vérifiées, et les liens vers le schéma pluriannuel et le plan d'action de l'année de la collectivité (la même
        adresse si le plan est publié sur la page du schéma). Les auteurs de l'audit sont demandés avec les
        résultats. Rien n'est bloqué : la page du réglage affiche la liste ; la page publique n'affiche que ce qui est
        rempli et n'affirme rien sur le reste.
        """
        missing = []
        if not self.accessibility_results.strip():
            missing.append(("accessibility_results", "les résultats de l'audit (taux de conformité)"))
        if not self.accessibility_auditor.strip():
            missing.append(("accessibility_auditor", "le nom des auditeurs ou de l'organisme"))
        if self.accessibility_status != self.Accessibility.FULL and not self.accessibility_non_compliant.strip():
            missing.append(("accessibility_non_compliant", "la liste des contenus non accessibles"))
        if not self.accessibility_test_environment.strip():
            missing.append(("accessibility_test_environment", "l'environnement de test"))
        if not self.accessibility_tools.strip():
            missing.append(("accessibility_tools", "les outils utilisés"))
        if not self.accessibility_pages.strip():
            missing.append(("accessibility_pages", "les pages vérifiées"))
        if not self.accessibility_schema_url.strip():
            missing.append(("accessibility_schema_url", "l'adresse du schéma pluriannuel"))
        if not self.accessibility_plan_url.strip():
            missing.append(("accessibility_plan_url", "l'adresse du plan d'action de l'année"))
        return missing


def phone_href(phone):
    """Numéro utilisable dans un lien « tel: » : chiffres, et « + » initial seulement ("" sans aucun chiffre).

    « +33 (0)4 70 00 00 00 » donne « +33470000000 » : le « (0) » des numéros internationaux écrits à la française
    ne se compose pas.
    """
    text = str(phone or "").strip()
    if text.startswith("+"):
        text = text.replace("(0)", "")
    digits = "".join(c for c in text if c in "0123456789")
    if not digits:
        return ""
    return ("+" if text.startswith("+") else "") + digits


class SiteText(models.Model):
    """Texte du site écrit par un administrateur autorisé (Réglages → Textes du site, administration/views_texts.py).

    La liste des textes modifiables, leur place et leur texte d'origine sont dans core/site_texts.py. Une ligne n'existe
    que pour un texte modifié : « Remettre le texte d'origine » la supprime, et un texte enregistré identique à
    l'origine n'en crée pas. Une clé qui n'est plus dans la liste (texte retiré d'une version) est ignorée.
    """

    key = models.CharField("texte", max_length=80, unique=True)
    text = models.TextField("texte affiché", blank=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)
    updated_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Nom de l'agent noté à l'enregistrement : la page dit qui l'a modifié, même après la suppression du compte.
    updated_by_name = models.CharField("modifié par", max_length=150, blank=True, default="")

    class Meta:
        ordering = ["key"]
        verbose_name = "texte du site modifié"

    def __str__(self):
        return self.key


class SecurityEvent(models.Model):
    """Journal de sécurité (connexions, échecs, changements de droits).

    `user` vide : événement d'une famille, du système, ou d'une adresse inconnue… ou d'un compte supprimé depuis. Ce
    dernier cas se reconnaît à `user_name`, rempli à la suppression du compte (accounts.services.delete_account) : les
    actions d'un agent supprimé ne passent jamais pour celles d'une famille (extrait et effacement RGPD :
    `without_agent`). `by_name` : nom de l'agent noté « by » dans le détail, recopié de même à la suppression de son
    compte. Ces noms partent avec la ligne, à la purge du journal.
    """

    at = models.DateTimeField(default=timezone.now, db_index=True)
    kind = models.CharField(max_length=40)
    user = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ip = models.GenericIPAddressField(null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    user_name = kept_name_field("compte concerné (compte supprimé)")
    user_email = kept_name_field("adresse du compte concerné (compte supprimé)", max_length=254)
    by_name = kept_name_field("auteur (compte supprimé)")

    class Meta:
        ordering = ["-at"]
        # La purge de nuit cherche, pour chaque rendez-vous, les lignes de la famille qui portent son numéro
        # (notifications.services._blur_booking).
        indexes = [
            GinIndex(
                fields=["detail"], name="securityevent_detail_gin", opclasses=["jsonb_path_ops"], fastupdate=False
            )
        ]

    @classmethod
    def without_agent(cls):
        """Événements sans compte d'agent (famille, système), sans ceux des comptes supprimés depuis."""
        return cls.objects.filter(user__isnull=True, user_name="")

    @property
    def account_deleted(self):
        return self.user_id is None and bool(self.user_name)

    @property
    def account_label(self):
        """Nom du compte concerné (« Prénom Nom (compte supprimé) » après la suppression du compte), ou ""."""
        if self.user is not None:
            return self.user.full_name or self.user.email
        return deleted_account_label(self.user_name) if self.user_name else ""

    @property
    def account_email(self):
        return self.user.email if self.user is not None else self.user_email


class LoginFailureAlert(models.Model):
    """Alerte « échecs de connexion inhabituels » (constat d'audit EXP-10), montrée aux administrateurs (« À traiter »).

    Ouverte par core.login_alerts quand le nombre d'échecs de connexion sur 24 heures atteint le seuil
    (RESCO_LOGIN_ALERT_FAILURES) ; elle reste affichée, même après ces 24 heures, jusqu'à ce qu'un administrateur la
    marque comme vue (`seen_at`, et l'événement « login_alert_seen » du journal de sécurité, qui dit qui l'a vue).
    Une seule alerte ouverte à la fois (contrainte). Ne contient aucune donnée personnelle : seulement des dates ; les
    nombres de comptes et d'adresses IP sont recalculés depuis le journal de sécurité. Purgée avec ce journal.
    """

    opened_at = models.DateTimeField("ouverte le", default=timezone.now)
    window_start = models.DateTimeField("échecs comptés depuis")
    seen_at = models.DateTimeField("marquée comme vue le", null=True, blank=True)

    class Meta:
        ordering = ["-opened_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["seen_at"],
                condition=Q(seen_at__isnull=True),
                nulls_distinct=False,
                name="loginalert_one_open",
            )
        ]
        verbose_name = "alerte d'échecs de connexion"


class RateLimitBucket(models.Model):
    """Compteur de limitation de débit (fenêtre fixe)."""

    key = models.CharField(max_length=200)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "window_start"], name="ratelimit_unique_window")]


class LinkResendRequest(models.Model):
    """Demande « Recevoir de nouveau mes liens » en attente (core/services/link_resend.py).

    La page n'enregistre que cette ligne, de la même façon pour toute adresse : la recherche des rendez-vous et la
    mise en file des e-mails sont faites par la tâche planifiée (run_scheduled, chaque minute), hors de la requête de
    la famille. Seule une empreinte (HMAC) de l'adresse est gardée, jamais l'adresse ; la ligne est supprimée dès
    qu'elle est traitée.
    """

    address_key = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


class UsedChallenge(models.Model):
    """Défis anti-robot déjà utilisés (usage unique)."""

    signature = models.CharField(max_length=128, unique=True)
    expires_at = models.DateTimeField(db_index=True)


class SavedReport(models.Model):
    name = models.CharField("nom", max_length=120)
    owner = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="reports")
    shared = models.BooleanField("partagé avec les autres agents autorisés", default=False)
    config = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]


# ---------------------------------------------------------------------------
# Affichage de l'agenda choisi par chaque agent (« Personnaliser mon agenda »)
# ---------------------------------------------------------------------------

# Couleur d'une case : « #rrggbb » en minuscules, ou vide (apparence d'origine, ou couleur proposée pour un statut).
AGENDA_COLOR_PATTERN = r"^#[0-9a-f]{6}$"
# Jours affichés : chiffres des jours (0 = lundi … 6 = dimanche), chacun une fois au plus, dans l'ordre.
AGENDA_WEEKDAYS_PATTERN = r"^0?1?2?3?4?5?6?$"
AGENDA_STATUS_KINDS = ("confirmed", "pending", "unrecorded", "attended", "absent", "cancelled")
AGENDA_OTHER_KINDS = ("free", "priority", "personal", "closure")


def _agenda_color_field(verbose_name):
    return models.CharField(verbose_name, max_length=7, blank=True, default="")


class AgendaDisplay(models.Model):
    """Affichage de l'agenda choisi par un agent POUR LUI-MÊME (page « Personnaliser mon agenda », staff/affichage.py).

    - Rien n'est partagé : chaque agent règle son propre affichage, il n'existe aucun réglage commun. Ces réglages ne
      changent que la présentation de l'agenda de cet agent (couleurs, informations écrites dans les cases, heures et
      jours de la grille, présentation à l'ouverture) : jamais ce que l'agent a le droit de voir ou de faire.
    - Pas de ligne (ou ligne supprimée par « Revenir à l'affichage d'origine ») : l'agenda garde son affichage
      d'origine. La ligne est supprimée avec le compte de l'agent (CASCADE).
    - Couleurs (`color_<sorte de case>`) : « #rrggbb » ou vide, vérifiées par le formulaire ET par la base
      (contraintes ci-dessous). Elles n'arrivent dans la page que par la feuille de style du compte, jamais par un
      attribut « style » (CSP) ; la couleur du texte y est calculée pour rester lisible (core/teacher_colors.py).
      Statuts des rendez-vous (`color_confirmed`… `color_cancelled`) : utilisés seulement si `booking_colors` vaut
      « status » (vide = couleur proposée pour ce statut). Autres cases (`color_free`, `color_priority`,
      `color_personal`, `color_closure`) : vide = apparence d'origine.
    - Heures de la grille : de `start_hour` à `end_hour` (heures de Paris, 24 = minuit) ; la grille s'agrandit
      d'elle-même pour un rendez-vous ou un créneau personnel en dehors. Avec d'autres heures que celles d'origine
      (8 h – 19 h), un créneau libre ou des heures fermées en dehors ne sont pas dessinés : l'agenda les nomme, avec un
      lien pour afficher toutes les heures. Avec les heures d'origine, la grille s'agrandit aussi pour eux.
    - Hauteur des heures (`scale`) : « normal » (la valeur d'origine) passe d'elle-même à « Très grande » les semaines
      de rendez-vous ou de créneaux de moins de 25 minutes, sur un écran tactile seulement depuis l'audit du
      21 décembre 2026, constat DES-01 (staff.affichage.AgendaLook.touch_enlarged) ; « fixe »
      (« Normale, sans agrandissement », choix du propriétaire du 1er décembre 2026) garde l'échelle normale toutes
      les semaines. « fixe » n'est PAS une échelle de staff.agenda.SCALES : seule AgendaLook la traduit en « normal ».
      Le code de la version 0.7.0-rc1 ne la connaît pas : la migration qui l'ajoute la remet à « normal » au retour.
    """

    class BookingColors(models.TextChoices):
        TEACHER = "teacher", "La couleur de chaque professeur (affichage d'origine)"
        STATUS = "status", "Une couleur par statut du rendez-vous"

    class View(models.TextChoices):
        WEEK = "semaine", "Semaine"
        LIST = "liste", "Liste"

    class Scale(models.TextChoices):
        NORMAL = "normal", "Normale, agrandie au doigt les semaines de créneaux courts"
        FIXED = "fixe", "Normale, sans agrandissement"
        LARGE = "large", "Grande"
        XLARGE = "xlarge", "Très grande"

    user = models.OneToOneField(StaffUser, on_delete=models.CASCADE, related_name="agenda_display")
    booking_colors = models.CharField(
        "couleur des rendez-vous", max_length=10, choices=BookingColors.choices, default=BookingColors.TEACHER
    )
    color_confirmed = _agenda_color_field("couleur « à venir »")
    color_pending = _agenda_color_field("couleur « en attente de confirmation »")
    color_unrecorded = _agenda_color_field("couleur « à renseigner »")
    color_attended = _agenda_color_field("couleur « venu »")
    color_absent = _agenda_color_field("couleur « absent »")
    color_cancelled = _agenda_color_field("couleur « annulé »")
    color_free = _agenda_color_field("couleur des créneaux libres")
    color_priority = _agenda_color_field("couleur des créneaux prioritaires libres")
    color_personal = _agenda_color_field("couleur des créneaux personnels")
    color_closure = _agenda_color_field("couleur des heures fermées")
    show_time = models.BooleanField("heure", default=True)
    show_student = models.BooleanField("élève", default=True)
    show_instrument = models.BooleanField("instrument", default=True)
    show_status = models.BooleanField("statut", default=True)
    show_priority = models.BooleanField("mention prioritaire et réponse", default=True)
    show_teacher = models.BooleanField("professeur (plusieurs agendas affichés)", default=True)
    show_personal_title = models.BooleanField("titre d'un créneau personnel", default=True)
    start_hour = models.PositiveSmallIntegerField("début de la grille", default=8)
    end_hour = models.PositiveSmallIntegerField("fin de la grille", default=19)
    weekdays = models.CharField("jours affichés", max_length=7, default="0123456")
    default_view = models.CharField(
        "présentation à l'ouverture", max_length=10, choices=View.choices, default=View.WEEK
    )
    show_cancelled = models.BooleanField("annulations affichées à l'ouverture", default=False)
    scale = models.CharField("hauteur des heures", max_length=10, choices=Scale.choices, default=Scale.NORMAL)
    # Petit son à l'arrivée d'un rappel (version 0.6.2), produit par le navigateur ; coupé par défaut.
    reminder_sound = models.BooleanField("son des rappels", default=False, db_default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "affichage de l'agenda d'un agent"
        verbose_name_plural = "affichages de l'agenda des agents"
        constraints = [
            models.CheckConstraint(
                condition=Q(start_hour__lte=23)
                & Q(end_hour__gte=1)
                & Q(end_hour__lte=24)
                & Q(end_hour__gt=F("start_hour")),
                name="agenda_display_hours",
            ),
            models.CheckConstraint(
                condition=Q(weekdays__regex=AGENDA_WEEKDAYS_PATTERN) & ~Q(weekdays=""), name="agenda_display_weekdays"
            ),
        ] + [
            models.CheckConstraint(
                condition=Q(**{f"color_{kind}": ""}) | Q(**{f"color_{kind}__regex": AGENDA_COLOR_PATTERN}),
                name=f"agenda_display_color_{kind}",
            )
            for kind in AGENDA_STATUS_KINDS + AGENDA_OTHER_KINDS
        ]

    def __str__(self):
        return f"Affichage de l'agenda de {self.user_id}"

    def color_of(self, kind):
        """Couleur enregistrée pour une sorte de case (« free », « confirmed »…), ou "" (aucune, ou sorte inconnue)."""
        if kind not in AGENDA_STATUS_KINDS + AGENDA_OTHER_KINDS:
            return ""
        return getattr(self, f"color_{kind}", "") or ""

    @property
    def weekday_set(self):
        """Jours affichés, en numéros Python (0 = lundi) ; tous si la valeur enregistrée est illisible."""
        days = {int(char) for char in self.weekdays or "" if char in "0123456"}
        return days or set(range(7))


# ---------------------------------------------------------------------------
# Catégories de l'agenda, couleurs propres à chaque agent et rappels (version 0.6.0)
# ---------------------------------------------------------------------------


class AgendaCategory(models.Model):
    """Catégorie d'un élément de l'agenda (« Réunion », « Examen blanc », « Concert »…), avec sa couleur.

    - Catégorie COMMUNE (`teacher` vide) : créée par un administrateur, proposée dans tous les agendas.
    - Catégorie d'un professeur : créée pour SON agenda par lui ou par un agent qui gère cet agenda ; proposée
      seulement pour les éléments de cet agenda.
    - « Libre » et « Personnel » (et « Rendez-vous », « Fermé ») ne sont pas des lignes de cette table : ce sont les
      catégories de base des éléments (core/services/categories.py, BASE_NAMES), qui ne se suppriment pas.
    - La couleur est la même pour tous les agents ; chacun peut la changer pour lui seul (AgendaCategoryColor, page
      « Personnaliser mon agenda »). Une couleur propre à un élément (champ `color` de l'élément) passe avant.
    - Supprimée : ses éléments retombent dans leur catégorie de base (SET_NULL), rien d'autre ne change.
    """

    teacher = models.ForeignKey(
        Teacher,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="agenda_categories",
        verbose_name="professeur (vide : commune à tous)",
    )
    name = models.CharField("nom", max_length=40)
    color = models.CharField("couleur", max_length=7)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "pk"]
        verbose_name = "catégorie de l'agenda"
        verbose_name_plural = "catégories de l'agenda"
        constraints = [
            models.CheckConstraint(condition=Q(color__regex=ITEM_COLOR_PATTERN), name="agenda_category_color"),
            # Deux catégories du même agenda (ou deux catégories communes) ne portent pas le même nom.
            models.UniqueConstraint(
                Lower("name"),
                "teacher",
                name="agenda_category_unique_name",
                nulls_distinct=False,
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_common(self):
        return self.teacher_id is None


class AgendaCategoryColor(models.Model):
    """Couleur d'une catégorie choisie par UN agent pour son propre agenda (« Personnaliser mon agenda »).

    Supprimée avec le compte, avec la catégorie, et par « Revenir à l'affichage d'origine ».
    """

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="agenda_category_colors")
    category = models.ForeignKey(AgendaCategory, on_delete=models.CASCADE, related_name="agent_colors")
    color = models.CharField("couleur", max_length=7)

    class Meta:
        verbose_name = "couleur d'une catégorie choisie par un agent"
        verbose_name_plural = "couleurs des catégories choisies par les agents"
        constraints = [
            models.UniqueConstraint(fields=["user", "category"], name="agenda_category_color_once"),
            models.CheckConstraint(condition=Q(color__regex=ITEM_COLOR_PATTERN), name="agenda_category_color_format"),
        ]


class AgendaReminder(models.Model):
    """Rappel choisi par UN agent pour UN élément de l'agenda : une alerte s'affiche dans son navigateur, quand son
    agenda est ouvert, `minutes` avant le début de l'élément (staff/static/staff/rappels.js).

    Chaque agent choisit ses propres rappels : un collègue qui voit le même agenda n'est pas dérangé. Exactement un
    des trois éléments est renseigné ; le rappel disparaît avec l'élément (CASCADE) ou avec le compte. Aucune
    notification ne part ailleurs (ni e-mail, ni téléphone).
    """

    MINUTES_CHOICES = [(5, "5 minutes avant"), (15, "15 minutes avant"), (60, "1 heure avant"), (1440, "1 jour avant")]

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="agenda_reminders")
    booking = models.ForeignKey(Booking, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    personal_slot = models.ForeignKey(PersonalSlot, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    exception = models.ForeignKey(
        AvailabilityException, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    minutes = models.PositiveSmallIntegerField("délai", choices=MINUTES_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "rappel dans l'agenda"
        verbose_name_plural = "rappels dans l'agenda"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(booking__isnull=False, personal_slot__isnull=True, exception__isnull=True)
                    | Q(booking__isnull=True, personal_slot__isnull=False, exception__isnull=True)
                    | Q(booking__isnull=True, personal_slot__isnull=True, exception__isnull=False)
                ),
                name="agenda_reminder_one_item",
            ),
            models.CheckConstraint(condition=Q(minutes__in=[5, 15, 60, 1440]), name="agenda_reminder_minutes"),
            models.UniqueConstraint(
                fields=["user", "booking"], condition=Q(booking__isnull=False), name="agenda_reminder_booking_once"
            ),
            models.UniqueConstraint(
                fields=["user", "personal_slot"],
                condition=Q(personal_slot__isnull=False),
                name="agenda_reminder_personal_once",
            ),
            models.UniqueConstraint(
                fields=["user", "exception"],
                condition=Q(exception__isnull=False),
                name="agenda_reminder_exception_once",
            ),
        ]


class AgendaReminderState(models.Model):
    """Ce qu'UN agent a fait d'un rappel (version 0.6.2) : ignoré ou ouvert (`done_at`), ou reporté
    (`snoozed_until`). Gardé côté serveur, par compte : un rappel traité ne revient sur aucun poste de cet agent, et un
    collègue qui a le même rappel garde le sien.

    `key` : la clé du rappel (core.services.categories.DueReminder.key : sorte, élément, délai et heure de début). Un
    élément déplacé ou un délai changé donne une autre clé, donc un nouveau rappel. `expires_at` : au-delà, la ligne ne
    sert plus (le lendemain du début de l'élément) ; elle est supprimée au passage suivant de cet agent
    (core.services.categories.set_reminder_state) et avec le compte (CASCADE).
    """

    user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="agenda_reminder_states")
    key = models.CharField("rappel", max_length=80)
    done_at = models.DateTimeField("ignoré ou ouvert le", null=True, blank=True)
    snoozed_until = models.DateTimeField("reporté jusqu'à", null=True, blank=True)
    expires_at = models.DateTimeField("inutile après")

    class Meta:
        verbose_name = "suite donnée à un rappel"
        verbose_name_plural = "suites données aux rappels"
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="agenda_reminder_state_once"),
        ]


class CalendarFeed(models.Model):
    """Ancien abonnement d'agenda d'un professeur pour Outlook (adresse secrète), retiré en version 0.7.0-rc2.

    Table gardée pour un retour arrière simple, inutilisée : plus rien ne la lit ni ne l'écrit, l'adresse
    /calendrier/<jeton>.ics répond « introuvable » pour tout jeton (core/views_outlook.py), l'export complet donne une
    liste vide. Une version suivante pourra la supprimer (docs/reprise-developpeur.md). Ce qui suit décrit l'usage
    d'avant.

    Une seule adresse par professeur. Comme pour les liens personnels des familles, le jeton n'est pas stocké : il
    est recalculé (HMAC) depuis le sel et une clé du serveur, pour que le professeur puisse revoir son adresse ; la
    base garde son empreinte, qui sert à le retrouver. « Changer d'adresse » tire un nouveau sel (l'ancienne adresse
    ne répond plus) ; « Désactiver » supprime la ligne. `last_used_at` (à l'heure près) montre au professeur que son
    agenda lit bien l'adresse. Supprimé avec le professeur.
    """

    teacher = models.OneToOneField(Teacher, on_delete=models.CASCADE, related_name="calendar_feed")
    salt = models.CharField(max_length=32)
    token_hash = models.CharField(max_length=64, unique=True)
    # Créneaux personnels de l'agenda ajoutés aux rendez-vous (titre seulement), si le professeur le choisit.
    include_personal = models.BooleanField("créneaux personnels compris", default=False, db_default=False)
    created_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "abonnement d'agenda"
        verbose_name_plural = "abonnements d'agenda"


# ---------------------------------------------------------------------------
# Protection des données : consultations et demandes des personnes (RGPD)
# ---------------------------------------------------------------------------


class DataAccessLog(models.Model):
    """Journal des consultations de données personnelles : QUI a vu les coordonnées des familles, QUAND et OÙ.

    Une ligne par affichage (fiche d'un rendez-vous, page de liste, export…), écrite par core.access_log.
    On n'y écrit JAMAIS la donnée elle-même (ni nom, ni e-mail, ni téléphone) : seulement le type d'accès, les
    références des rendez-vous affichés (au plus MAX_REFERENCES) et le nombre de lignes. Purgé après
    SiteSettings.access_log_retention_months mois (notifications.services.purge_old_data).
    """

    class Kind(models.TextChoices):
        DETAIL = "detail", "Fiche d'un rendez-vous"
        EDIT = "edit", "Modification d'un rendez-vous"
        LIST = "list", "Liste des réservations"
        BULK = "bulk", "Annulation en masse"
        EXPORT = "export", "Export complet des données"
        MAIL = "mail", "E-mails"
        PRIVACY_SEARCH = "privacy_search", "Recherche d'une personne (RGPD)"
        FAMILY = "family", "Fiche d'un inscrit (RGPD)"
        ACCESS_EXTRACT = "access_extract", "Extrait pour une demande d'accès (RGPD)"
        ERASURE = "erasure", "Effacement à la demande (RGPD)"
        BLOCKLIST = "blocklist", "Adresses bloquées"

    # Au-delà (export complet), seul le nombre de lignes est gardé : la liste serait sans intérêt et très longue.
    MAX_REFERENCES = 500

    at = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField("type d'accès", max_length=16, choices=Kind.choices)
    references = models.JSONField("rendez-vous affichés", default=list, blank=True)
    count = models.PositiveIntegerField("nombre de lignes", default=0)
    # Nom et adresse de l'agent, recopiés à la suppression de son compte (accounts.services.delete_account) : le
    # journal dit toujours qui a consulté. Purgés avec la ligne.
    user_name = kept_name_field("agent (compte supprimé)")
    user_email = kept_name_field("adresse de l'agent (compte supprimé)", max_length=254)

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [
            models.Index(fields=["user", "at"], name="dataaccess_user_at"),
            # Recherche « qui a vu ce rendez-vous ? » (references @> [...]) sans parcourir toute la table.
            GinIndex(fields=["references"], opclasses=["jsonb_path_ops"], name="dataaccess_references"),
        ]
        verbose_name = "consultation de données personnelles"

    @property
    def agent_label(self):
        """Nom de l'agent (« Prénom Nom (compte supprimé) » après la suppression de son compte)."""
        if self.user is not None:
            return self.user.full_name or self.user.email
        return deleted_account_label(self.user_name)

    @property
    def agent_email(self):
        return self.user.email if self.user is not None else self.user_email


class PrivacyRequest(models.Model):
    """Demande d'exercice des droits traitée depuis l'interface (effacement ou accès) : le reçu pour le DPO.

    Ne contient aucune coordonnée ni aucun nom de la famille : le numéro de la demande (dossier du DPO), l'agent, la
    date, le critère de recherche utilisé (« référence » ou « adresse », jamais sa valeur), les nombres et les
    références des rendez-vous. Ces références sont des données PSEUDONYMES (la famille les connaît, le dossier du
    DPO relie le numéro de demande à la personne) : elles servent à refaire l'effacement après une restauration.
    La ligne n'est pas purgée automatiquement : c'est la preuve qu'une demande a été traitée (durée à fixer par le
    DPO).
    """

    class Kind(models.TextChoices):
        ERASURE = "erasure", "Effacement"
        ACCESS = "access", "Accès (extrait des données)"

    class SearchBy(models.TextChoices):
        REFERENCE = "reference", "Référence de rendez-vous"
        EMAIL = "email", "Adresse e-mail"

    kind = models.CharField("type de demande", max_length=8, choices=Kind.choices)
    request_number = models.CharField("numéro de la demande", max_length=60)
    created_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by_name = models.CharField("traitée par", max_length=150, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    search_by = models.CharField("recherche par", max_length=10, choices=SearchBy.choices)
    counts = models.JSONField("nombres", default=dict, blank=True)
    references = models.JSONField("rendez-vous concernés", default=list, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "demande RGPD traitée"

    # Reçu d'un effacement fait sur le serveur par la commande erase_personal_data (audit RGP-12) : aucun compte.
    COMMAND_LABEL = "Commande erase_personal_data (serveur)"

    @property
    def created_by_label(self):
        """Qui l'a traitée : le nom noté à l'enregistrement, suivi de « (compte supprimé) » si le compte n'existe plus.
        Le reçu, gardé sans limite de durée, ne garde pas l'adresse e-mail d'un compte supprimé."""
        if self.created_by is not None:
            return self.created_by_name or self.created_by.full_name or self.created_by.email
        if self.created_by_name == self.COMMAND_LABEL:
            return self.COMMAND_LABEL
        return deleted_account_label(self.created_by_name)


class FamilyRequest(models.Model):
    """Demande d'une famille sur ses données personnelles, envoyée depuis son lien personnel (EF-25).

    La famille choisit : recevoir une copie de ses données, faire corriger une information ou les faire effacer, avec
    des précisions facultatives. La demande vise toute la fiche de l'inscrit (les rendez-vous de la même adresse
    e-mail) ; elle est rattachée au rendez-vous du lien ouvert, qui suffit à retrouver la fiche. Les administrateurs
    qui ont toutes les coordonnées la voient dans « Demandes des familles » et en sont prévenus par un e-mail
    sans nom ni coordonnée (core/services/family_requests.py).

    Les précisions sont un texte libre de la famille : elles sont effacées dès que la demande est traitée. La demande
    elle-même est supprimée quand le rendez-vous est anonymisé (notifications.services._anonymize_booking) : le reçu
    de l'extrait ou de l'effacement (PrivacyRequest) reste la preuve du traitement. La purge de nuit n'anonymise pas
    un rendez-vous dont une demande attend encore (audit RGP-08, notifications.services.held_for_requests) : elle le
    reprend après le traitement ; seul un effacement à la demande la supprime avant.
    """

    class Kind(models.TextChoices):
        ACCESS = "access", "Copie de ses données"
        RECTIFICATION = "rectification", "Correction d'une information"
        ERASURE = "erasure", "Effacement de ses données"

    MESSAGE_MAX_LENGTH = 1000

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="family_requests")
    kind = models.CharField("demande", max_length=16, choices=Kind.choices)
    message = models.TextField("précisions de la famille", blank=True, default="")
    # Adresse de la fiche visée par la demande : si un agent corrige ensuite l'adresse du rendez-vous, les autres
    # rendez-vous de la fiche restent gardés jusqu'au traitement (held_for_requests). Effacée avec les précisions.
    email = models.EmailField("adresse e-mail au moment de la demande", max_length=254, blank=True, default="",
                              db_default="")
    created_at = models.DateTimeField("reçue le", default=timezone.now, db_index=True)
    handled_at = models.DateTimeField("traitée le", null=True, blank=True)
    handled_by = models.ForeignKey(StaffUser, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # Nom de l'agent noté au traitement : la ligne dit toujours qui l'a traitée, même après la suppression du compte.
    handled_by_name = models.CharField("traitée par", max_length=150, blank=True, default="")

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["handled_at", "created_at"], name="familyrequest_pending")]
        verbose_name = "demande d'une famille sur ses données"

    @property
    def handled_by_label(self):
        """Qui l'a traitée (« Prénom Nom (compte supprimé) » si le compte n'existe plus), vide si elle attend."""
        if self.handled_at is None:
            return ""
        if self.handled_by is not None:
            return self.handled_by_name or self.handled_by.full_name or self.handled_by.email
        return deleted_account_label(self.handled_by_name)
