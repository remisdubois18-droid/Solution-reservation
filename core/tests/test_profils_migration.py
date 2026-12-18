"""Migration 0036 (profils de droits, version 1.2.0) : aller-retour.

Aller : chaque compte reçoit un profil qui lui donne exactement ses droits (rôle et coordonnées). Retour : refusé,
sans rien modifier, tant qu'un compte a un profil que la version précédente ne saurait pas respecter.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from core.models import Profile, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role
BEFORE = [("core", "0035_administrateur_annuaire")]
PROFILES_1_2 = [("core", "0036_profils")]


class ProfilesMigrationTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def rights(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, role, contacts_scope FROM core_staffuser")
            return {pk: (role, scope) for pk, role, scope in cursor.fetchall()}

    def test_aller_retour_sans_perte_de_droits(self):
        admin = make_user(Role.ADMIN, contacts="all")
        manager_all = make_user(Role.MANAGER, contacts="all")
        manager_none = make_user(Role.MANAGER)
        professor = make_user(Role.PROFESSOR, contacts="own")
        reader = make_user(Role.READER)
        before = self.rights()
        self.migrate(BEFORE)
        self.assertEqual(self.rights(), before)
        self.migrate(PROFILES_1_2)
        self.assertEqual(self.rights(), before)
        with connection.cursor() as cursor:
            cursor.execute("SELECT u.id, p.contacts_scope FROM core_staffuser u JOIN core_profile p ON p.id = u.profile_id")
            scopes = dict(cursor.fetchall())
            cursor.execute("SELECT id, profile_id FROM core_staffuser")
            profiles = dict(cursor.fetchall())
        for account in (admin, manager_all, manager_none, professor, reader):
            with self.subTest(compte=before[account.pk]):
                self.assertEqual(scopes[account.pk], before[account.pk][1])
        # Gestionnaires : un profil par droit aux coordonnées (le plus fréquent garde le nom « Gestionnaire »).
        self.assertNotEqual(profiles[manager_all.pk], profiles[manager_none.pk])

    def test_retour_refuse_avec_un_profil_sur_mesure(self):
        make_user(Role.ADMIN, contacts="all")
        account = make_user(Role.READER)
        accueil = Profile.objects.create(code="accueil", name="Accueil", bookings="write", availability="read",
                                         reports="none")
        account.apply_profile(accueil)
        account.save()
        self.assertEqual(StaffUser.objects.get(pk=account.pk).role, Role.MANAGER)
        with self.assertRaisesMessage(RuntimeError, "Accueil"):
            self.migrate(BEFORE)
        # Rien n'a été modifié : la base est toujours à la dernière migration, le compte garde son profil.
        self.assertEqual(StaffUser.objects.get(pk=account.pk).profile, accueil)
        account = StaffUser.objects.get(pk=account.pk)
        account.apply_profile(Profile.objects.get(code="reader"))
        account.save()
        self.migrate(BEFORE)
        self.assertEqual(self.rights()[account.pk], ("reader", "none"))


class FiveProfilesMigrationTests(TransactionTestCase):
    """Migration 0037 (version 1.4.0) : les cinq profils (décision du 18/12/2026)."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def test_gestionnaires_regroupes_dpo_cree_lecteur_voit_les_fiches(self):
        admin = make_user(Role.ADMIN, contacts="all")
        manager_all = make_user(Role.MANAGER, contacts="all")
        manager_none = make_user(Role.MANAGER)
        reader = make_user(Role.READER)
        professor = make_user(Role.PROFESSOR, contacts="own")
        Profile.objects.filter(code="dpo").delete()
        self.migrate(PROFILES_1_2)
        # Au moins deux variantes de gestionnaire en 1.2.0 (toutes les coordonnées / aucune).
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM core_profile WHERE bookings = 'write' AND agendas = 'seen' AND NOT is_admin")
            self.assertGreaterEqual(cursor.fetchone()[0], 2)
        self.migrate(None)
        manager_all = StaffUser.objects.select_related("profile").get(pk=manager_all.pk)
        manager_none = StaffUser.objects.select_related("profile").get(pk=manager_none.pk)
        # « Passe-les directement au nouveau profil » : un seul Gestionnaire, toutes les coordonnées.
        self.assertEqual(manager_all.profile_id, manager_none.profile_id)
        self.assertEqual(manager_none.contacts_scope, "all")
        self.assertEqual(manager_none.role, Role.MANAGER)
        self.assertEqual(Profile.objects.filter(bookings="write", is_admin=False, agendas="seen").count(), 1)
        manager = manager_all.profile
        self.assertEqual(
            (manager.teachers_admin, manager.accounts_admin, manager.settings_admin, manager.privacy_admin),
            ("write", "write", "write", "none"),
        )
        admin_profile = StaffUser.objects.get(pk=admin.pk).profile
        self.assertEqual(admin_profile.privacy_admin, "write")
        self.assertEqual(StaffUser.objects.get(pk=reader.pk).profile.teachers_admin, "read")
        self.assertEqual(StaffUser.objects.get(pk=professor.pk).profile.teachers_admin, "none")
        dpo = Profile.objects.get(privacy_admin="write", is_admin=False)
        self.assertEqual(dpo.contacts_scope, "all")
        self.assertFalse(StaffUser.objects.filter(profile=dpo).exists())

    def test_relancer_ne_change_rien(self):
        make_user(Role.ADMIN, contacts="all")
        make_user(Role.MANAGER, contacts="all")
        make_user(Role.READER)
        self.migrate(PROFILES_1_2)
        self.migrate(None)
        first = list(Profile.objects.order_by("pk").values())
        self.migrate(PROFILES_1_2)
        self.migrate(None)
        self.assertEqual(Profile.objects.filter(privacy_admin="write", is_admin=False).count(), 1)
        self.assertEqual(list(Profile.objects.order_by("pk").values()), first)
