"""Essai à blanc du retour arrière des migrations (commande essai_retour_arriere, relecture C×D).

rollback.sh vérifiait seulement que chaque migration SAIT être défaite (« sqlmigrate --backwards ») : un refus dû aux
DONNÉES (core 0005 tant qu'un compte Microsoft existe, core 0004 si un secret est illisible) n'apparaissait qu'après
l'arrêt du site, laissé arrêté. L'essai annule les migrations dans une transaction, puis défait tout : il repère ces
refus sans rien modifier, avant la sauvegarde et l'arrêt du site.
"""

import io

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import TransactionTestCase

from core.models import StaffUser

BACK_TO_03 = "core=0003_blocage_annulation_masse"
PINNED = "oid:99999999-8888-4777-8666-555555555555@11111111-2222-4333-8444-555555555555"


def applied_core():
    return {name for app, name in MigrationRecorder(connection).applied_migrations() if app == "core"}


def raw_secret(pk):
    with connection.cursor() as cursor:
        cursor.execute("SELECT totp_secret FROM core_staffuser WHERE id = %s", [pk])
        return cursor.fetchone()[0]


def table_exists(name):
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [name])
        return cursor.fetchone()[0]


class DryRunTests(TransactionTestCase):
    def dry_run(self, *targets):
        out = io.StringIO()
        call_command("essai_retour_arriere", *targets, stdout=out)
        return out.getvalue()

    def assert_untouched(self):
        self.assertTrue({"0004_securite_comptes", "0005_staffuser_oidc"} <= applied_core())
        self.assertTrue(table_exists("core_staffrecoverycode"))

    def test_compte_microsoft_retour_refuse_rien_n_est_modifie(self):
        user = StaffUser.objects.create_user(
            email="microsoft@example.invalid", full_name="M", auth_source="oidc", external_id=PINNED
        )
        with self.assertRaises(CommandError) as raised:
            self.dry_run(BACK_TO_03)
        self.assertIn("refusé", str(raised.exception))
        self.assert_untouched()
        self.assertEqual(StaffUser.objects.get(pk=user.pk).auth_source, "oidc")

    def test_secret_illisible_retour_refuse(self):
        user = StaffUser.objects.create_user(email="illisible@example.invalid", full_name="I")
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE core_staffuser SET totp_secret = %s WHERE id = %s", ["t1:00000000:" + "A" * 86, user.pk]
            )
        with self.assertRaises(CommandError) as raised:
            self.dry_run(BACK_TO_03)
        self.assertIn("illisible", str(raised.exception))
        self.assert_untouched()

    def test_sans_ces_donnees_retour_possible_et_rien_n_est_ecrit(self):
        user = StaffUser.objects.create_user(email="ok@example.invalid", full_name="O")
        user.totp_secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
        user.save(update_fields=["totp_secret"])
        before = raw_secret(user.pk)
        self.assertTrue(before.startswith("t1:"))
        output = self.dry_run(BACK_TO_03)
        self.assertIn("Retour arrière possible", output)
        self.assert_untouched()
        self.assertEqual(raw_secret(user.pk), before)  # le déchiffrement de la migration a été défait

    def test_plusieurs_cibles_dans_une_seule_transaction(self):
        output = self.dry_run("core=0004_securite_comptes", BACK_TO_03)
        self.assertIn("0004_securite_comptes", output)
        self.assert_untouched()

    def test_cible_mal_ecrite(self):
        for text in ("core", "core=", "=0003_blocage_annulation_masse"):
            with self.subTest(text=text), self.assertRaises(CommandError):
                self.dry_run(text)
        with self.assertRaises(CommandError):
            self.dry_run("core=9999_inconnue")
        self.assert_untouched()
