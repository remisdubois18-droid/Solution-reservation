"""Source « oidc » des comptes (compte Microsoft de la collectivité) : contraintes de la base et migration 0005.

Référence : docs/cadrage/06-connexion-oidc.md, section 3.
"""

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from core.models import StaffUser

AuthSource = StaffUser.AuthSource
OID_ID = "oid:99999999-8888-4777-8666-555555555555@11111111-2222-4333-8444-555555555555"
BEFORE = [("core", "0003_blocage_annulation_masse")]


def oidc_user(**extra):
    values = {"email": "agent.microsoft@example.invalid", "full_name": "Agent Microsoft", "role": "professor"}
    values.update(extra)
    return StaffUser.objects.create_user(
        auth_source=AuthSource.OIDC, external_id=values.pop("external_id", OID_ID), **values
    )


class OidcConstraintTests(TestCase):
    def test_compte_microsoft_valable(self):
        user = oidc_user()
        self.assertFalse(user.is_local)
        self.assertFalse(user.has_usable_password())

    def test_identifiant_obligatoire(self):
        with self.assertRaisesMessage(IntegrityError, "staffuser_external_id_matches_source"), transaction.atomic():
            oidc_user(external_id="")

    def test_identifiant_unique_par_source(self):
        oidc_user()
        with self.assertRaisesMessage(IntegrityError, "staffuser_external_id_unique"), transaction.atomic():
            oidc_user(email="autre@example.invalid")

    def test_pas_de_mot_de_passe_local(self):
        user = oidc_user()
        with self.assertRaises(ValueError):
            user.set_password("Mot-de-passe-local-1")
        with self.assertRaisesMessage(IntegrityError, "staffuser_ldap_no_password"), transaction.atomic():
            StaffUser.objects.filter(pk=user.pk).update(password="argon2$faux")

    def test_administrateur_permis(self):
        # Version 1.0.0 : un administrateur peut être un compte Microsoft (contrainte staffuser_admin_is_local retirée).
        self.assertEqual(oidc_user(role="admin").role, "admin")

    def test_compte_local_sans_identifiant(self):
        with self.assertRaisesMessage(IntegrityError, "staffuser_external_id_matches_source"), transaction.atomic():
            StaffUser.objects.create_user(email="l@example.invalid", full_name="L", external_id=OID_ID)

    def test_source_inconnue_refusee(self):
        with self.assertRaisesMessage(IntegrityError, "staffuser_external_id_matches_source"), transaction.atomic():
            StaffUser.objects.create_user(email="s@example.invalid", full_name="S", auth_source="saml", external_id="x")


class OidcInvitedTests(TestCase):
    def test_activation_en_attente_meme_regle_en_python_et_en_requete(self):
        from core import timeutils

        pending = oidc_user()
        active = oidc_user(email="actif@example.invalid", external_id=OID_ID.replace("9999", "7777", 1))
        active.totp_secret = "JBSWY3DPEHPK3PXP"
        active.totp_confirmed_at = timeutils.now()
        active.save(update_fields=["totp_secret", "totp_confirmed_at"])
        self.assertTrue(pending.is_invited)
        self.assertFalse(active.is_invited)
        invited = set(StaffUser.objects.invited().values_list("pk", flat=True))
        self.assertIn(pending.pk, invited)
        self.assertNotIn(active.pk, invited)
        for user in StaffUser.objects.all():
            self.assertEqual(user.is_invited, user.pk in invited)


class OidcMigrationTests(TransactionTestCase):
    """Migration 0005 annulée puis rejouée ; le retour arrière échoue (fermé) tant qu'un compte « oidc » existe."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def test_aller_retour(self):
        self.migrate(BEFORE)
        Old = self.executor.loader.project_state(BEFORE).apps.get_model("core", "StaffUser")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Old.objects.create(
                email="x@example.invalid", full_name="X", auth_source="oidc", external_id=OID_ID, password="!x"
            )
        self.migrate(None)
        user = oidc_user()
        self.assertEqual(StaffUser.objects.get(pk=user.pk).auth_source, AuthSource.OIDC)

    def test_retour_arriere_refuse_avec_un_compte_microsoft(self):
        oidc_user()
        with self.assertRaises(IntegrityError):
            self.migrate(BEFORE)
        StaffUser.objects.filter(auth_source=AuthSource.OIDC).update(auth_source=AuthSource.LOCAL, external_id="")
        self.migrate(BEFORE)
