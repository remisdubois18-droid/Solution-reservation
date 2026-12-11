"""Connexion par l'annuaire SANS chiffrement (RESCO_LDAP_TLS=non), réservée à une décision de la DSI.

Le mode reste fermé tant qu'il n'est pas demandé explicitement ; il exige une adresse ldap:// (jamais ldaps://),
n'utilise ni fichier d'autorité ni StartTLS, et `ldap_check` le signale toujours par un avertissement.
"""

from io import StringIO
from unittest import mock

from django.core.management import call_command

from accounts import directory
from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    TEST_HOST,
    FakeDirectory,
    FakeDirectoryTestCase,
    LdapSimpleTestCase,
    LdapTestCase,
    fake_ldap,
    ldap_settings,
)
from core.models import StaffUser

PLAIN = {"RESCO_LDAP_URI": f"ldap://{TEST_HOST}", "RESCO_LDAP_TLS": "non", "RESCO_LDAP_CA_FILE": ""}


class ConfigurationTests(LdapSimpleTestCase):
    def test_chiffrement_par_defaut(self):
        for value in ("", "oui", "OUI", " oui "):
            with self.subTest(value=value), ldap_settings(RESCO_LDAP_TLS=value):
                self.assertEqual(directory.config_problems(), [])
                self.assertTrue(directory._usable_config().encrypted)
                self.assertFalse(directory.is_plaintext())

    def test_valeur_inconnue_ferme_la_fonction(self):
        for value in ("no", "false", "0", "peut-être"):
            with self.subTest(value=value), ldap_settings(RESCO_LDAP_TLS=value):
                problems = directory.config_problems()
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("RESCO_LDAP_TLS doit valoir oui", problems[0])
                self.assertIsNone(directory._usable_config())

    def test_non_avec_ldap_sans_autorite(self):
        with ldap_settings(**PLAIN):
            self.assertEqual(directory.config_problems(), [])
            config = directory._usable_config()
            self.assertFalse(config.encrypted)
            self.assertEqual((config.port, config.use_ssl, config.ca_file), (389, False, ""))
            self.assertTrue(directory.is_plaintext())

    def test_fichier_d_autorite_ignore(self):
        with ldap_settings(**{**PLAIN, "RESCO_LDAP_CA_FILE": "/inexistant/ldap-ca.pem"}):
            self.assertEqual(directory.config_problems(), [])
            self.assertEqual(directory._usable_config().ca_file, "")

    def test_non_refuse_avec_ldaps(self):
        with ldap_settings(RESCO_LDAP_TLS="non"):
            problems = directory.config_problems()
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("jamais « ldaps:// »", problems[0])

    def test_sans_chiffrement_l_autorite_reste_obligatoire(self):
        with ldap_settings(RESCO_LDAP_URI=f"ldap://{TEST_HOST}", RESCO_LDAP_CA_FILE=""):
            self.assertIn("RESCO_LDAP_CA_FILE manquant", directory.config_problems()[0])

    def test_fonction_desactivee(self):
        with ldap_settings(RESCO_LDAP_URI="", RESCO_LDAP_TLS="non"):
            self.assertFalse(directory.is_plaintext())
            self.assertEqual(directory.config_problems(), [])


class EchangesTests(FakeDirectoryTestCase):
    def test_connexion_en_clair_sans_tls_ni_starttls(self):
        with ldap_settings(**PLAIN):
            result = self.authenticate()
        self.assertEqual(result.status, directory.OK, result)
        self.assertEqual(self.fake.tls_calls, [])
        self.assertNotIn("start_tls", self.fake.operations())
        for call in self.fake.server_calls:
            self.assertIsNone(call["tls"])
            self.assertFalse(call["use_ssl"])
            self.assertEqual(call["port"], 389)
        self.assertIn((self.entry.dn, AGENT_PASSWORD.encode()), self.fake.agent_binds())

    def test_mauvais_mot_de_passe(self):
        with ldap_settings(**PLAIN):
            result = self.authenticate(password="faux")
        self.assertEqual(result.status, directory.BAD_CREDENTIALS)

    def test_mode_chiffre_inchange(self):
        with ldap_settings(RESCO_LDAP_URI=f"ldap://{TEST_HOST}"):
            result = self.authenticate()
        self.assertEqual(result.status, directory.OK)
        self.assertIn("start_tls", self.fake.operations())
        self.assertTrue(self.fake.tls_calls)


class LdapCheckTests(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.fake.add_entry("Camille Durand")
        for _ in range(2):
            make_agent(role=StaffUser.Role.ADMIN)

    def run_check(self):
        out = StringIO()
        with mock.patch("builtins.input", mock.Mock(side_effect=[])):
            try:
                call_command("ldap_check", stdout=out)
                code = 0
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue()

    def test_avertit_toujours(self):
        with ldap_settings(**PLAIN):
            code, output = self.run_check()
        self.assertEqual(code, 2, output)
        self.assertIn("sans chiffrement (RESCO_LDAP_TLS=non)", output)
        self.assertIn("circulent en clair", output)
        self.assertIn("Liaison du compte de service acceptée", output)
        self.assertIn("Recherche d'essai", output)
        self.assertNotIn("Fichier d'autorité :", output)

    def test_code_8_explique(self):
        self.fake.codes = {"service_bind": 8}
        with ldap_settings(**PLAIN):
            code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("exige une connexion signée ou chiffrée", output)
