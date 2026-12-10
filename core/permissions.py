"""Règles de droits des agents (EF-11).

Toutes les vues de l'espace agents DOIVENT passer par ces fonctions : elles
sont la seule source de vérité sur « qui voit quoi » et « qui modifie quoi ».

- Administrateur : tout.
- Gestionnaire : voit et gère les professeurs de son périmètre.
- Lecteur : voit les professeurs de son périmètre, ne modifie rien. Seule exception (version 0.7.0-rc3) : comme
  tout agent qui consulte un agenda, il peut y enregistrer un rendez-vous sur un créneau libre
  (staff.actions.booking_create) ; le déplacer, le modifier ou l'annuler reste à qui gère l'agenda.
- Professeur : gère son agenda et ceux qu'on lui a confiés en plus
  (habilitation supplémentaire). Il voit tous les agendas si « Tous les
  professeurs » est coché (réglage par défaut) ; sinon seulement le sien,
  ceux qu'il gère en plus et ceux de son périmètre (consultation seule, plus la saisie d'un rendez-vous sur un
  créneau libre depuis la version 0.7.0-rc3).
- Coordonnées (e-mail, téléphone) : habilitation distincte —
  aucune / celles des rendez-vous qu'il gère / toutes celles qu'il voit.
"""

from core.models import StaffUser, Teacher

Role = StaffUser.Role
Scope = StaffUser.ContactsScope


def _active(user):
    return bool(user and user.is_authenticated and user.is_active)


def is_admin(user):
    return _active(user) and user.role == Role.ADMIN


def can_edit_texts(user):
    """Modifier les textes du site (Réglages → Textes du site) : administrateur ET droit donné sur le serveur.

    Le droit (StaffUser.can_edit_texts) ne se donne qu'avec la commande « resco-manage textes --autoriser ADRESSE » ;
    un compte qui n'est plus administrateur le garde en base, mais il ne sert plus à rien."""
    return is_admin(user) and user.can_edit_texts


def visible_teacher_ids(user):
    """Ensemble des identifiants de professeurs que l'agent peut consulter."""
    if not _active(user):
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


def managed_teacher_ids(user):
    """Ensemble des identifiants de professeurs dont l'agent gère les rendez-vous."""
    if not _active(user):
        return set()
    if user.role == Role.ADMIN:
        return set(Teacher.objects.values_list("id", flat=True))
    if user.role == Role.MANAGER:
        return visible_teacher_ids(user)
    if user.role == Role.PROFESSOR:
        ids = set(user.extra_managed.values_list("id", flat=True))
        if user.teacher_id:
            ids.add(user.teacher_id)
        return ids
    return set()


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
    return can_manage_teacher(user, teacher_id)


def can_view_reports(user):
    return _active(user)


def can_build_reports(user):
    return _active(user) and user.role in (Role.ADMIN, Role.MANAGER)


class PermissionSnapshot:
    """Droits calculés une fois par requête, pour les listes et l'agenda."""

    def __init__(self, user):
        self.user = user
        self.visible = visible_teacher_ids(user)
        self.managed = managed_teacher_ids(user)
        self.scope = user.contacts_scope if _active(user) else Scope.NONE

    def can_view(self, booking):
        return booking.teacher_id in self.visible

    def can_manage(self, booking):
        return booking.teacher_id in self.managed

    def can_view_contacts(self, booking):
        if booking.teacher_id not in self.visible:
            return False
        if self.scope == Scope.ALL:
            return True
        return self.scope == Scope.OWN and booking.teacher_id in self.managed
