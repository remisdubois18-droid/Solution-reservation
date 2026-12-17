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
        self.migrate(None)
        self.assertEqual(self.rights(), before)
        for account in (admin, manager_all, manager_none, professor, reader):
            account = StaffUser.objects.select_related("profile").get(pk=account.pk)
            with self.subTest(compte=account.role, coordonnees=account.contacts_scope):
                self.assertEqual(account.profile.derived_role, account.role)
                self.assertEqual(account.profile.contacts_scope, account.contacts_scope)
        # Gestionnaires : un profil par droit aux coordonnées (le plus fréquent garde le nom « Gestionnaire »).
        self.assertNotEqual(
            StaffUser.objects.get(pk=manager_all.pk).profile_id, StaffUser.objects.get(pk=manager_none.pk).profile_id
        )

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
