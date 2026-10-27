"""Visibilité des agendas pour un compte Professeur : tous les agendas (réglage par défaut), ou seulement le sien."""

from django.test import TestCase

from core import permissions
from core.models import StaffUser
from core.tests.factories import make_teacher, make_user

Role = StaffUser.Role


class ProfessorVisibilityTests(TestCase):
    def setUp(self):
        self.alice = make_teacher("Alice Martin")
        self.bruno = make_teacher("Bruno Petit")
        self.chloe = make_teacher("Chloé Durand")

    def professor(self, **extra):
        return make_user(role=Role.PROFESSOR, teacher=self.alice, contacts="own", **extra)

    def test_par_defaut_il_voit_tous_les_agendas_et_ne_gere_que_le_sien(self):
        user = self.professor()
        self.assertEqual(permissions.visible_teacher_ids(user), {self.alice.pk, self.bruno.pk, self.chloe.pk})
        self.assertEqual(permissions.managed_teacher_ids(user), {self.alice.pk})

    def test_limite_a_son_agenda(self):
        user = self.professor(all_teachers=False)
        self.assertEqual(permissions.visible_teacher_ids(user), {self.alice.pk})
        self.assertEqual(permissions.managed_teacher_ids(user), {self.alice.pk})
        self.assertFalse(permissions.can_view_teacher(user, self.bruno.pk))

    def test_limite_avec_agendas_geres_en_plus_et_consultes(self):
        user = self.professor(all_teachers=False)
        user.extra_managed.add(self.bruno)
        user.perimeter.add(self.chloe)
        self.assertEqual(permissions.visible_teacher_ids(user), {self.alice.pk, self.bruno.pk, self.chloe.pk})
        self.assertEqual(permissions.managed_teacher_ids(user), {self.alice.pk, self.bruno.pk})
        self.assertFalse(permissions.can_manage_teacher(user, self.chloe.pk))
