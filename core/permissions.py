"""Règles de droits des agents (EF-11).

Toutes les vues de l'espace agents DOIVENT passer par ces fonctions : elles
sont la seule source de vérité sur « qui voit quoi » et « qui modifie quoi ».

- Administrateur : tout.
- Gestionnaire : voit et gère les professeurs de son périmètre.
- Lecteur : voit les professeurs de son périmètre, ne modifie rien. Seule exception (version 0.7.0-rc3) : comme
  tout agent qui consulte un agenda, il peut y enregistrer un rendez-vous sur un créneau libre
  (staff.actions.booking_create) ; le déplacer, le modifier ou l'annuler reste à qui gère l'agenda. Depuis le
  constat d'audit DRO-03, la case « saisir un rendez-vous » du profil (Profile.can_book, can_book) permet de la
  retirer : consultation seule.
- Professeur : gère son agenda et ceux qu'on lui a confiés en plus
  (habilitation supplémentaire). Il voit tous les agendas si « Tous les
  professeurs » est coché (réglage par défaut) ; sinon seulement le sien,
  ceux qu'il gère en plus et ceux de son périmètre (consultation seule, plus la saisie d'un rendez-vous sur un
  créneau libre depuis la version 0.7.0-rc3).
- Coordonnées (e-mail, téléphone) : habilitation distincte —
  aucune / celles des rendez-vous qu'il gère / toutes celles qu'il voit.

Version 1.2.0 : ces règles se règlent par PROFIL (core.models.Profile, Administration → Comptes → Profils). Les
quatre profils de départ redonnent exactement les quatre rôles ci-dessus. Pour chaque élément, Lecture ou
Modification : rendez-vous des familles, disponibilités (et créneaux personnels, catégories, rappels), statistiques ;
plus l'annulation en masse, les agendas concernés par la modification (tous ceux qu'il voit, ou « son agenda et ceux
qu'il gère en plus », comme un professeur) et l'administration du site. Le rôle du compte (StaffUser.role) est
déduit du profil : « professeur » = agendas « le sien », « administrateur » = administration du site.
"""

from django.db.models import Q

from core.models import ADMIN_ELEMENTS, DEFAULT_PROFILES, PROFILE_RIGHTS, Profile, StaffUser, Teacher

Role = StaffUser.Role
Scope = StaffUser.ContactsScope
Level = Profile.Level


def profile_of(user):
    """Profil d'un compte. Une ligne sans profil (écrite par une version précédente du code, retour arrière) garde
    les droits de son rôle : profil de départ de ce rôle, non enregistré."""
    if getattr(user, "profile_id", None):
        return user.profile
    base = DEFAULT_PROFILES.get(getattr(user, "role", None), DEFAULT_PROFILES[Role.READER])
    return Profile(
        name=base["name"],
        contacts_scope=getattr(user, "contacts_scope", Scope.NONE),
        **{key: base[key] for key in PROFILE_RIGHTS},
    )


def _active(user):
    return bool(user and user.is_authenticated and user.is_active)


def is_admin(user):
    return _active(user) and user.role == Role.ADMIN


# ---------------------------------------------------------------------------
# Administration élément par élément (version 1.4.0)
# ---------------------------------------------------------------------------

LEVEL_RANK = {Level.NONE: 0, Level.READ: 1, Level.WRITE: 2}
SCOPE_RANK = {Scope.NONE: 0, Scope.OWN: 1, Scope.ALL: 2}
AGENDAS_RANK = {Profile.Agendas.OWN: 0, Profile.Agendas.SEEN: 1}


def admin_level(user, element):
    """Niveau de l'agent (Level.NONE, READ ou WRITE) pour un élément de l'administration (core.models.ADMIN_ELEMENTS :
    teachers_admin, accounts_admin, settings_admin, privacy_admin). Un administrateur a tout en Modification."""
    if element not in ADMIN_ELEMENTS:
        raise ValueError(f"Élément d'administration inconnu : {element}")
    if not _active(user):
        return Level.NONE
    if user.role == Role.ADMIN:
        return Level.WRITE
    return getattr(profile_of(user), element, Level.NONE) or Level.NONE


def has_admin_level(user, element, level):
    """Vrai si l'agent a au moins ce niveau (Level.READ ou Level.WRITE) pour cet élément de l'administration."""
    return LEVEL_RANK.get(admin_level(user, element), 0) >= LEVEL_RANK[level]


def can_enter_administration(user):
    """L'onglet « Administration » : administrateur, ou au moins un élément de l'administration en Lecture."""
    return is_admin(user) or any(admin_level(user, element) != Level.NONE for element in ADMIN_ELEMENTS)


def admin_access_map(user):
    """Ce que l'agent peut faire dans l'administration, pour les menus et les pages (chaque page revérifie)."""
    levels = {element: admin_level(user, element) for element in ADMIN_ELEMENTS}
    return {
        "is_admin": is_admin(user),
        **{f"{element}_read": levels[element] != Level.NONE for element in ADMIN_ELEMENTS},
        "agendas": sees_agendas(user),  # version 1.4.2 : liens vers l'agenda seulement pour qui l'a
        **{f"{element}_write": levels[element] == Level.WRITE for element in ADMIN_ELEMENTS},
        "privacy_requests": can_handle_privacy_requests(user),
        "texts": can_edit_texts(user),
    }


def can_handle_privacy_requests(user):
    """Demandes des familles sur leurs données (copie, effacement), fiche d'un inscrit, anonymisation : « Données
    personnelles » en Modification ET toutes les coordonnées (profil DPO, ou administrateur qui les a)."""
    return (
        _active(user)
        and admin_level(user, "privacy_admin") == Level.WRITE
        and user.contacts_scope == Scope.ALL
    )


def profile_within(profile, reference):
    """Vrai si `profile` ne donne AUCUN droit de plus que `reference` (élément par élément). Un profil
    d'administration n'est jamais « dans » un autre profil que d'administration."""
    if profile.is_admin:
        return bool(reference.is_admin)
    if reference.is_admin:
        return True
    for field in ("bookings", "availability", "reports", *ADMIN_ELEMENTS):
        if LEVEL_RANK.get(getattr(profile, field), 0) > LEVEL_RANK.get(getattr(reference, field), 0):
            return False
    if profile.bulk_cancel and not reference.bulk_cancel:
        return False
    if profile.can_book and not reference.can_book:
        return False
    if AGENDAS_RANK.get(profile.agendas, 1) > AGENDAS_RANK.get(reference.agendas, 1):
        return False
    return SCOPE_RANK.get(profile.contacts_scope, 0) <= SCOPE_RANK.get(reference.contacts_scope, 0)


def can_assign_profile(actor, profile):
    """Donner ce profil à un compte. Administrateur : tous. Sinon (« Comptes des agents » en Modification) : un profil
    qui ne donne aucun droit de plus que le sien, donc jamais Administrateur ni DPO pour un gestionnaire (choix du
    propriétaire, 18/12/2026)."""
    if is_admin(actor):
        return True
    if admin_level(actor, "accounts_admin") != Level.WRITE:
        return False
    return profile_within(profile, profile_of(actor))


def can_manage_account(actor, account):
    """Modifier ce compte, ou agir dessus (invitation, mot de passe, double authentification, déblocage,
    désactivation, suppression, annuaire). Administrateur : tous (avec les garde-fous des vues : soi-même, dernier
    administrateur). Sinon (« Comptes des agents » en Modification) : jamais son propre compte, ni un compte dont le
    profil donne plus de droits que le sien (administrateurs, DPO), ni un compte qui voit des agendas qu'il ne voit
    pas."""
    if not _active(actor):
        return False
    if is_admin(actor):
        return True
    if admin_level(actor, "accounts_admin") != Level.WRITE:
        return False
    if account.pk == actor.pk or account.role == Role.ADMIN:
        return False
    if not profile_within(profile_of(account), profile_of(actor)):
        return False
    if limited_to_perimeter(actor) and not account_in_perimeter(actor, account):
        # Même règle que la liste des comptes (DRO-01) : un compte caché à l'agent limité n'est pas non plus géré
        # par lui.
        return False
    return agendas_within(account, actor)


def agendas_within(account, actor):
    """Vrai si les agendas choisis, associés ou confiés à `account` sont tous dans le périmètre de `actor` (un
    gestionnaire limité à quelques agendas ne règle pas un compte qui en a d'autres). Même périmètre que les listes de
    l'administration : un profil sans rendez-vous garde la main sur les comptes de ses agendas."""
    if actor.all_teachers or actor.role == Role.ADMIN:
        return True
    if account.all_teachers:
        return False
    chosen = set(account.perimeter.values_list("id", flat=True))
    return (chosen | _own_teacher_ids(account)) <= perimeter_teacher_ids(actor)


def can_edit_texts(user):
    """Modifier les textes du site (Réglages → Textes du site) : administrateur ET case « Modifier les textes du site »
    cochée dans la fiche de son compte (StaffUser.can_edit_texts ; le formulaire la décoche pour un autre rôle)."""
    return is_admin(user) and user.can_edit_texts


def sees_agendas(user):
    """L'agent a-t-il l'agenda et les rendez-vous ? Version 1.4.2 : un profil peut n'en avoir aucun (« Rendez-vous
    des familles » en « Aucun accès », profil DPO) ; il ne travaille alors que dans l'administration."""
    return is_admin(user) or (_active(user) and profile_of(user).bookings != Level.NONE)


def visible_teacher_ids(user):
    """Ensemble des identifiants de professeurs que l'agent peut consulter."""
    if not _active(user) or not sees_agendas(user):
        return set()
    if user.role == Role.ADMIN or user.all_teachers:
        return set(Teacher.objects.values_list("id", flat=True))
    ids = set(user.perimeter.values_list("id", flat=True))
    if user.role == Role.PROFESSOR:
        # Un professeur voit toujours ce qu'il gère : son agenda et ceux qu'on lui a confiés en plus.
        ids |= set(user.extra_managed.values_list("id", flat=True))
        if user.teacher_id:
            ids.add(user.teacher_id)
    return ids


def limited_to_perimeter(user):
    """Vrai pour un agent limité à certains agendas (« Ces agendas seulement ») : ni administrateur, ni « Tous les
    agendas ». Dans l'administration, il ne voit et ne touche que ce qui relève de ces agendas (audit du 21/12/2026,
    DRO-01) : e-mails, fiches des professeurs, comptes, blocage depuis une annulation en masse."""
    return not is_admin(user) and not user.all_teachers


def perimeter_teacher_ids(user):
    """Agendas qui délimitent ce que voit dans l'administration un agent limité : ceux qu'il voit dans l'agenda, ou,
    pour un profil sans rendez-vous (qui ne voit aucun agenda), ses agendas choisis et les siens. Sans limite, ne sert
    pas (voir limited_to_perimeter)."""
    if sees_agendas(user):
        return visible_teacher_ids(user)
    if not _active(user):
        return set()
    return set(user.perimeter.values_list("id", flat=True)) | _own_teacher_ids(user)


def teacher_in_perimeter(user, teacher_id):
    """La fiche de ce professeur relève-t-elle de l'agent dans l'administration ? Toujours vrai sans limite."""
    return not limited_to_perimeter(user) or teacher_id in perimeter_teacher_ids(user)


def accounts_in_perimeter(user, accounts):
    """Comptes que l'agent limité voit dans l'administration : le sien, et ceux dont tous les agendas (vus ou gérés)
    sont dans son périmètre (même règle que agendas_within). Jamais un administrateur ni un compte « Tous les
    agendas ». Sans limite : `accounts` inchangé."""
    if not limited_to_perimeter(user):
        return accounts
    visible = perimeter_teacher_ids(user)
    outside = Teacher.objects.exclude(pk__in=visible)
    inside = (
        StaffUser.objects.filter(all_teachers=False)
        .exclude(role=Role.ADMIN)
        .exclude(perimeter__in=outside)
        .exclude(extra_managed__in=outside)
        .filter(Q(teacher__isnull=True) | Q(teacher_id__in=visible))
    )
    return accounts.filter(Q(pk__in=inside.values("pk")) | Q(pk=user.pk))


def account_in_perimeter(user, account):
    return account.pk == user.pk or accounts_in_perimeter(user, StaffUser.objects.filter(pk=account.pk)).exists()


def add_to_perimeter(user, teacher):
    """Un agent limité qui crée un professeur garde la main sur sa fiche : l'agenda entre dans son périmètre."""
    if limited_to_perimeter(user):
        user.perimeter.add(teacher)


def _own_teacher_ids(user):
    """Son agenda (professeur associé) et ceux qu'il gère en plus."""
    ids = set(user.extra_managed.values_list("id", flat=True))
    if user.teacher_id:
        ids.add(user.teacher_id)
    return ids


def _modifiable_teacher_ids(user, element, visible=None, own=None):
    """Agendas sur lesquels l'agent a « Modification » pour cet élément du profil (bookings ou availability).
    `visible`, `own` : agendas qu'il voit, et les siens, s'ils sont déjà calculés (une requête de moins)."""
    if not _active(user):
        return set()
    profile = profile_of(user)
    if getattr(profile, element) != Level.WRITE:
        return set()
    if profile.agendas == Profile.Agendas.OWN and user.role != Role.ADMIN:
        return set(own) if own is not None else _own_teacher_ids(user)
    # Administrateur : tous les agendas, qui sont aussi ceux qu'il voit ; sinon, ceux qu'il voit.
    return set(visible) if visible is not None else visible_teacher_ids(user)


def managed_teacher_ids(user):
    """Ensemble des identifiants de professeurs dont l'agent gère les rendez-vous (« Rendez-vous des familles » en
    Modification, sur les agendas que son profil lui fait modifier)."""
    return _modifiable_teacher_ids(user, "bookings")


def availability_teacher_ids(user):
    """Agendas dont l'agent modifie les disponibilités, les créneaux personnels, les catégories et les rappels
    (« Disponibilités » en Modification)."""
    return _modifiable_teacher_ids(user, "availability")


def organized_teacher_ids(user):
    """Agendas que l'agent organise : il y modifie les rendez-vous OU les disponibilités (catégories de l'agenda,
    rappels, page « Que voulez-vous faire ? »)."""
    return managed_teacher_ids(user) | availability_teacher_ids(user)


def can_view_teacher(user, teacher_id):
    return teacher_id in visible_teacher_ids(user)


def can_manage_teacher(user, teacher_id):
    return teacher_id in managed_teacher_ids(user)


def can_view_booking(user, booking):
    return can_view_teacher(user, booking.teacher_id)


def can_manage_booking(user, booking):
    return can_manage_teacher(user, booking.teacher_id)


def can_view_contacts(user, booking):
    if not can_view_booking(user, booking):
        return False
    if user.contacts_scope == Scope.ALL:
        return True
    if user.contacts_scope == Scope.OWN:
        return can_manage_booking(user, booking)
    return False


def can_edit_contacts(user, booking):
    return can_manage_booking(user, booking) and can_view_contacts(user, booking)


def can_manage_availability(user, teacher_id):
    return teacher_id in availability_teacher_ids(user)


def can_view_reports(user):
    return _active(user) and profile_of(user).reports != Level.NONE


def can_build_reports(user):
    return _active(user) and profile_of(user).reports == Level.WRITE


def can_bulk_cancel(user):
    """Annuler plusieurs rendez-vous en une fois (sur les agendas dont il gère les rendez-vous)."""
    profile = profile_of(user) if _active(user) else None
    return profile is not None and profile.bookings == Level.WRITE and profile.bulk_cancel


def can_book(user):
    """Saisir un rendez-vous sur un créneau libre d'un agenda qu'il consulte (staff.actions.booking_create). Constat
    d'audit DRO-03 : un profil en Lecture peut être limité à la consultation (case du profil décochée)."""
    profile = profile_of(user) if _active(user) else None
    if profile is None or profile.bookings == Level.NONE:
        return False
    return profile.is_admin or profile.bookings == Level.WRITE or profile.can_book


class PermissionSnapshot:
    """Droits calculés une fois par requête, pour les listes et l'agenda."""

    def __init__(self, user):
        self.user = user
        self.visible = visible_teacher_ids(user)
        own = None
        if _active(user) and profile_of(user).agendas == Profile.Agendas.OWN:
            own = _own_teacher_ids(user)
        self.managed = _modifiable_teacher_ids(user, "bookings", self.visible, own)
        # Version 1.2.0 : agendas dont il modifie les disponibilités (créneaux, fermetures, créneaux personnels), et
        # agendas qu'il organise (l'un OU l'autre : catégories, rappels, déplacer ou dupliquer un élément).
        self.availability = _modifiable_teacher_ids(user, "availability", self.visible, own)
        self.organizes = self.managed | self.availability
        self.scope = user.contacts_scope if _active(user) else Scope.NONE

    def can_view(self, booking):
        return booking.teacher_id in self.visible

    def can_manage(self, booking):
        return booking.teacher_id in self.managed

    def manages_kind(self, kind, teacher_id):
        """Peut-il modifier un élément de l'agenda de ce type (core.services.categories : BOOKING, OPENING,
        CLOSURE, PERSONAL) ? Un rendez-vous suit « Rendez-vous des familles », le reste « Disponibilités »."""
        return teacher_id in (self.managed if kind == "booking" else self.availability)

    def kind_teachers(self, kind):
        """Agendas où il peut modifier ce type d'élément."""
        return self.managed if kind == "booking" else self.availability

    def can_view_contacts(self, booking):
        if booking.teacher_id not in self.visible:
            return False
        if self.scope == Scope.ALL:
            return True
        return self.scope == Scope.OWN and booking.teacher_id in self.managed
