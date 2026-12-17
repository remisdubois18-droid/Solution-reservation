"""Tests du mode de connexion des comptes (local ou annuaire) : champs, contraintes de base, migration.

Référence : docs/cadrage/05-connexion-annuaire.md, section 6.
"""

import itertools
import uuid
from io import StringIO

from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from core import timeutils
from core.models import StaffUser
from core.tests.factories import make_user

AuthSource = StaffUser.AuthSource
Role = StaffUser.Role

MIGRATION = "0002_staffuser_auth_source"
BEFORE = [("core", "0001_initial")]
NEW_COLUMNS = ("auth_source", "external_id", "ldap_failures", "ldap_locked_until")
# Contraintes posées par la migration 0002. La dernière, « administrateur = compte local », est retirée par la
# migration 0035 (version 1.1.0) : un administrateur peut être relié à l'annuaire ou à Microsoft.
CONSTRAINTS = (
    "staffuser_external_id_unique",
    "staffuser_external_id_matches_source",
    "staffuser_ldap_no_password",
    "staffuser_admin_is_local",
)
REMOVED_CONSTRAINTS = ("staffuser_admin_is_local",)
# Faux secret TOTP (base32) : seule sa présence compte ici.
FAKE_TOTP_SECRET = "A" * 32
_counter = itertools.count(1)


def new_external_id():
    return f"entryUUID:{uuid.uuid4()}"


def make_ldap_user(with_mfa=False, **extra):
    """Compte annuaire tel que le crée l'administrateur : identifiant épinglé, mot de passe local inutilisable."""
    n = next(_counter)
    values = {"role": Role.PROFESSOR, "external_id": new_external_id(), **extra}
    user = StaffUser.objects.create_user(
        email=f"annuaire{n}@example.invalid", full_name=f"Agent annuaire {n}", auth_source=AuthSource.LDAP, **values
    )
    if with_mfa:
        set_mfa(user)
    return user


def set_mfa(user):
    user.totp_secret = FAKE_TOTP_SECRET
    user.totp_confirmed_at = timeutils.now()
    user.save(update_fields=["totp_secret", "totp_confirmed_at"])


def invited_local_user(**extra):
    n = next(_counter)
    return StaffUser.objects.create_user(email=f"invite{n}@example.invalid", full_name=f"Invité {n}", **extra)


class DefaultsTests(TestCase):
    def test_nouveau_compte_local_par_defaut(self):
        user = make_user()
        user.refresh_from_db()
        self.assertEqual(user.auth_source, AuthSource.LOCAL)
        self.assertEqual(user.external_id, "")
        self.assertEqual(user.ldap_failures, 0)
        self.assertIsNone(user.ldap_locked_until)
        self.assertTrue(user.is_local)

    def test_valeurs_des_sources(self):
        self.assertEqual(AuthSource.LOCAL, "local")
        self.assertEqual(AuthSource.LDAP, "ldap")

    def test_compte_annuaire_n_est_pas_local(self):
        user = make_ldap_user()
        self.assertFalse(user.is_local)
        self.assertFalse(user.has_usable_password())

    def test_ni_mfa_enrol_until_ni_is_directory(self):
        field_names = {field.name for field in StaffUser._meta.get_fields()}
        self.assertNotIn("mfa_enrol_until", field_names)
        self.assertFalse(hasattr(StaffUser, "is_directory"))

    def test_champs_annuaire_non_modifiables_par_formulaire(self):
        for name in ("external_id", "ldap_failures", "ldap_locked_until"):
            self.assertFalse(StaffUser._meta.get_field(name).editable, name)


class SetPasswordTests(TestCase):
    def test_create_user_refuse_un_compte_annuaire_avec_mot_de_passe(self):
        with self.assertRaisesMessage(ValueError, "Un compte de l'annuaire n'a pas de mot de passe local."):
            StaffUser.objects.create_user(
                email="annuaire@example.invalid",
                password="Mot-de-passe-de-test-1",
                full_name="Agent annuaire",
                auth_source=AuthSource.LDAP,
                external_id=new_external_id(),
            )
        self.assertFalse(StaffUser.objects.filter(email="annuaire@example.invalid").exists())

    def test_create_user_compte_annuaire_sans_mot_de_passe(self):
        user = make_ldap_user()
        user.refresh_from_db()
        self.assertEqual(user.auth_source, AuthSource.LDAP)
        self.assertFalse(user.has_usable_password())

    def test_set_password_refuse_pour_un_compte_annuaire(self):
        user = make_ldap_user()
        before = user.password
        with self.assertRaisesMessage(ValueError, "Un compte de l'annuaire n'a pas de mot de passe local."):
            user.set_password("Mot-de-passe-de-test-1")
        self.assertEqual(user.password, before)
        self.assertIsNone(user.password_changed_at)

    def test_mot_de_passe_inutilisable_permis_pour_un_compte_annuaire(self):
        user = make_ldap_user()
        user.set_password(None)
        self.assertFalse(user.has_usable_password())
        user.set_unusable_password()
        user.save()
        self.assertFalse(user.has_usable_password())

    def test_compte_local_inchange(self):
        user = invited_local_user()
        user.set_password("Mot-de-passe-de-test-1")
        user.save()
        user.refresh_from_db()
        self.assertTrue(user.check_password("Mot-de-passe-de-test-1"))
        self.assertIsNotNone(user.password_changed_at)


class ConstraintTests(TestCase):
    """Les quatre règles sont imposées par la base, même sans passer par le modèle (UPDATE direct)."""

    def assertRefused(self, constraint):
        return self.assertRaisesMessage(IntegrityError, constraint)

    def test_les_trois_contraintes_existent_en_base(self):
        with connection.cursor() as cursor:
            names = set(connection.introspection.get_constraints(cursor, StaffUser._meta.db_table))
        for name in CONSTRAINTS:
            if name in REMOVED_CONSTRAINTS:
                self.assertNotIn(name, names)
            else:
                self.assertIn(name, names)

    def test_deux_comptes_sur_la_meme_entree_refuses(self):
        first = make_ldap_user()
        with self.assertRefused("staffuser_external_id_unique"), transaction.atomic():
            make_ldap_user(external_id=first.external_id)

    def test_comptes_locaux_sans_identifiant_non_concernes_par_l_unicite(self):
        make_user()
        make_user()
        self.assertEqual(StaffUser.objects.filter(external_id="").count(), 2)

    def test_compte_annuaire_sans_identifiant_refuse(self):
        with self.assertRefused("staffuser_external_id_matches_source"), transaction.atomic():
            make_ldap_user(external_id="")

    def test_bascule_en_annuaire_sans_identifiant_refusee(self):
        user = invited_local_user()
        with self.assertRefused("staffuser_external_id_matches_source"), transaction.atomic():
            StaffUser.objects.filter(pk=user.pk).update(auth_source=AuthSource.LDAP)

    def test_compte_local_avec_identifiant_refuse(self):
        user = make_user()
        with self.assertRefused("staffuser_external_id_matches_source"), transaction.atomic():
            StaffUser.objects.filter(pk=user.pk).update(external_id=new_external_id())

    def test_mot_de_passe_utilisable_refuse_sur_un_compte_annuaire(self):
        user = make_ldap_user()
        with self.assertRefused("staffuser_ldap_no_password"), transaction.atomic():
            StaffUser.objects.filter(pk=user.pk).update(password=make_password("Mot-de-passe-de-test-1"))

    def test_bascule_en_annuaire_avec_mot_de_passe_utilisable_refusee(self):
        user = make_user()
        with self.assertRefused("staffuser_ldap_no_password"), transaction.atomic():
            StaffUser.objects.filter(pk=user.pk).update(auth_source=AuthSource.LDAP, external_id=new_external_id())

    def test_compte_annuaire_enregistre_sans_set_password_refuse(self):
        user = StaffUser(
            email="contournement@example.invalid",
            full_name="Contournement",
            auth_source=AuthSource.LDAP,
            external_id=new_external_id(),
            password=make_password("Mot-de-passe-de-test-1"),
        )
        with self.assertRefused("staffuser_ldap_no_password"), transaction.atomic():
            user.save()

    # Version 1.1.0 : la contrainte « administrateur = compte local » (staffuser_admin_is_local) est retirée. Le
    # compte de secours est gardé par l'application (dernier administrateur local actif : accounts.services,
    # administration.forms_admin.check_admin_guard ; tests dans test_admin_ldap et test_services_ldap).
    def test_administrateur_annuaire_permis(self):
        admin = make_ldap_user(role=Role.ADMIN)
        self.assertEqual((admin.role, admin.auth_source), (Role.ADMIN, AuthSource.LDAP))

    def test_compte_annuaire_promu_administrateur_permis(self):
        user = make_ldap_user(role=Role.MANAGER)
        StaffUser.objects.filter(pk=user.pk).update(role=Role.ADMIN)
        user.refresh_from_db()
        self.assertEqual(user.role, Role.ADMIN)

    def test_administrateur_local_permis(self):
        admin = make_user(role=Role.ADMIN)
        self.assertTrue(admin.is_local)

    def test_administrateur_annuaire_valide_par_le_modele(self):
        user = StaffUser(
            email="admin.annuaire@example.invalid",
            full_name="Admin annuaire",
            role=Role.ADMIN,
            auth_source=AuthSource.LDAP,
            external_id=new_external_id(),
            password=make_password(None),
        )
        user.validate_constraints()  # aucune contrainte ne le refuse
        self.assertNotIn("staffuser_admin_is_local", [c.name for c in StaffUser._meta.constraints])


class InvitedTests(TestCase):
    """Une seule définition de « invitation (ou activation) en attente » : propriété et requête concordent."""

    def setUp(self):
        self.local_with_password = make_user()
        self.local_invited = invited_local_user()
        self.ldap_pending = make_ldap_user()
        self.ldap_active = make_ldap_user(with_mfa=True)
        self.ldap_secret_not_confirmed = make_ldap_user()
        StaffUser.objects.filter(pk=self.ldap_secret_not_confirmed.pk).update(totp_secret=FAKE_TOTP_SECRET)
        self.ldap_secret_not_confirmed.refresh_from_db()

    def test_proprietes(self):
        self.assertFalse(self.local_with_password.is_invited)
        self.assertTrue(self.local_invited.is_invited)
        self.assertTrue(self.ldap_pending.is_invited)
        self.assertFalse(self.ldap_active.is_invited)
        self.assertTrue(self.ldap_secret_not_confirmed.is_invited)

    def test_compte_local_avec_double_authentification_mais_sans_mot_de_passe(self):
        set_mfa(self.local_invited)
        self.assertTrue(self.local_invited.is_invited)
        self.assertIn(self.local_invited, StaffUser.objects.invited())

    def test_requete_invited(self):
        expected = {self.local_invited.pk, self.ldap_pending.pk, self.ldap_secret_not_confirmed.pk}
        self.assertEqual(set(StaffUser.objects.invited().values_list("pk", flat=True)), expected)

    def test_requete_et_propriete_concordent(self):
        by_property = {user.pk for user in StaffUser.objects.all() if user.is_invited}
        self.assertEqual(set(StaffUser.objects.invited().values_list("pk", flat=True)), by_property)

    def test_requete_combinable_avec_un_filtre(self):
        StaffUser.objects.filter(pk=self.local_invited.pk).update(is_active=False)
        self.assertIn(self.local_invited, StaffUser.objects.invited())
        self.assertNotIn(self.local_invited, StaffUser.objects.invited().filter(is_active=True))


class MigrationTests(TestCase):
    def test_sqlmigrate_backwards(self):
        out = StringIO()
        call_command("sqlmigrate", "core", MIGRATION, backwards=True, stdout=out)
        sql = out.getvalue()
        for column in NEW_COLUMNS:
            self.assertIn(f'DROP COLUMN "{column}"', sql)
        for name in CONSTRAINTS:
            self.assertIn(f'"{name}"', sql)

    def test_valeurs_par_defaut_en_base(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name, column_default, is_nullable FROM information_schema.columns "
                "WHERE table_name = %s AND column_name = ANY(%s)",
                [StaffUser._meta.db_table, list(NEW_COLUMNS)],
            )
            columns = {name: (default, nullable) for name, default, nullable in cursor.fetchall()}
        self.assertTrue(columns["auth_source"][0].startswith("'local'"), columns["auth_source"])
        self.assertTrue(columns["external_id"][0].startswith("''"), columns["external_id"])
        self.assertEqual(columns["ldap_failures"][0], "0")
        self.assertEqual(columns["ldap_locked_until"], (None, "YES"))
        for name in ("auth_source", "external_id", "ldap_failures"):
            self.assertEqual(columns[name][1], "NO", name)

    def test_ancien_code_cree_encore_un_compte_local(self):
        """Retour arrière sans migrations (rollback.sh --ignorer-migrations) : l'ancien modèle ignore les colonnes."""
        old_apps = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        OldStaffUser = old_apps.get_model("core", "StaffUser")
        old = OldStaffUser.objects.create(email="ancien@example.invalid", full_name="Ancien code", password="!x")
        user = StaffUser.objects.get(pk=old.pk)
        self.assertEqual(user.auth_source, AuthSource.LOCAL)
        self.assertEqual(user.external_id, "")
        self.assertEqual(user.ldap_failures, 0)
        self.assertTrue(user.is_invited)

    def test_ancien_code_ne_peut_pas_donner_un_mot_de_passe_a_un_compte_annuaire(self):
        user = make_ldap_user()
        old_apps = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        OldStaffUser = old_apps.get_model("core", "StaffUser")
        old = OldStaffUser.objects.get(pk=user.pk)
        old.password = make_password("Mot-de-passe-de-test-1")
        with self.assertRaisesMessage(IntegrityError, "staffuser_ldap_no_password"), transaction.atomic():
            old.save()


class MigrationRoundTripTests(TransactionTestCase):
    """Migration appliquée sur des comptes existants, puis annulée, puis rejouée."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        # Quoi qu'il arrive, la base revient à son état final pour les tests suivants.
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def test_comptes_existants_restent_locaux_et_retour_arriere(self):
        self.migrate(BEFORE)
        OldStaffUser = self.executor.loader.project_state(BEFORE).apps.get_model("core", "StaffUser")
        admin = OldStaffUser.objects.create(
            email="admin@example.invalid", full_name="Admin", role="admin", password=make_password("Ancien-1")
        )
        prof = OldStaffUser.objects.create(
            email="prof@example.invalid", full_name="Prof", role="professor", password="!x"
        )

        self.migrate(None)
        for account in StaffUser.objects.filter(pk__in=[admin.pk, prof.pk]):
            self.assertEqual(account.auth_source, AuthSource.LOCAL)
            self.assertEqual(account.external_id, "")
            self.assertEqual(account.ldap_failures, 0)
            self.assertIsNone(account.ldap_locked_until)
        self.assertTrue(StaffUser.objects.get(pk=admin.pk).check_password("Ancien-1"))

        # Le professeur passe à l'annuaire, puis la migration est annulée : le compte redevient
        # local, sans mot de passe utilisable (rattachement perdu, à refaire).
        StaffUser.objects.filter(pk=prof.pk).update(auth_source=AuthSource.LDAP, external_id=new_external_id())
        self.migrate(BEFORE)
        self.migrate(None)
        prof = StaffUser.objects.get(pk=prof.pk)
        self.assertEqual(prof.auth_source, AuthSource.LOCAL)
        self.assertEqual(prof.external_id, "")
        self.assertTrue(prof.is_invited)
