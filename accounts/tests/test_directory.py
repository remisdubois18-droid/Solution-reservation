"""Tests du module annuaire (accounts/directory.py), sans réseau : faux annuaire et espions.

Référence : docs/cadrage/05-connexion-annuaire.md, sections 3.2 (pièges P1 à P20), 7, 8, 12, 15.1 et annexe B.
Les particularités d'Active Directory (sous-codes, objectGUID, latence) sont dans test_directory_ad.py.
"""

import ast
import io
import os
import pathlib
import ssl
import subprocess
import sys
import tempfile
import uuid
from unittest import mock

from django.core import checks
from django.core.management import call_command
from django.test import override_settings
from django.views.debug import ExceptionReporter

from accounts import directory
from accounts.apps import check_ldap_configuration
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    SENTINEL_PASSWORD,
    TEST_BASE_DN,
    TEST_HOST,
    TEST_SERVICE_DN,
    TEST_SERVICE_PASSWORD,
    TEST_USER_FILTER,
    FakeConnection,
    FakeDirectory,
    FakeDirectoryTestCase,
    LdapSimpleTestCase,
    LdapTestCase,
    ca_file_for_tests,
    capture_all_logs,
    fake_ldap,
    ldap_settings,
    make_ldap_agent,
)
from core.models import StaffUser

MODULE_PATH = pathlib.Path(directory.__file__)
REPO_ROOT = MODULE_PATH.resolve().parent.parent

# Statuts d'un « refus générique » : ni succès, ni jugement sur le mot de passe ou l'entrée.
GENERIC_REFUSALS = {directory.UNAVAILABLE, directory.SERVICE_REJECTED, directory.MISCONFIGURED}


# ---------------------------------------------------------------------------
# Configuration, budget, contrôle Django
# ---------------------------------------------------------------------------


class ConfigProblemsTests(LdapSimpleTestCase):
    def assertProblem(self, setting, value, mention=None):
        with ldap_settings(**{setting: value}):
            problems = directory.config_problems()
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(mention or setting, problems[0])
        return problems[0]

    def test_valid_configuration_has_no_problem(self):
        self.assertEqual(directory.config_problems(), [])

    def test_disabled_function_has_nothing_to_check(self):
        with ldap_settings(RESCO_LDAP_URI="", RESCO_LDAP_CA_FILE="", RESCO_LDAP_BIND_PASSWORD=""):
            self.assertFalse(directory.is_enabled())
            self.assertEqual(directory.config_problems(), [])

    def test_is_enabled_is_the_raw_uri_test(self):
        # Même expression que core.context_processors : une URI faite d'espaces « active » la fonction,
        # qui reste fermée par un problème de configuration.
        with ldap_settings(RESCO_LDAP_URI="   "):
            self.assertTrue(directory.is_enabled())
            self.assertEqual(len(directory.config_problems()), 1)

    def test_bad_uris(self):
        for uri in (
            "ldaps://192.0.2.10:636",  # adresse IP : le certificat doit porter un NOM (P9)
            "ldaps://192.0.2.10",
            "ldap://[::1]:389",
            "ldaps://dc1.resco.test:636/OU=Agents",
            "ldaps://dc1.resco.test:99999",
            "ldaps://dc1.resco.test:0",
            "https://dc1.resco.test",
            "dc1.resco.test",
            " ldaps://dc1.resco.test",
            "ldaps://-dc1.resco.test",
            "ldaps://dc1..resco.test",
            "ldaps://dc1.resco.test.",
            "ldaps://user@dc1.resco.test",
            "ldaps://dc1.resco.test?x",
            "ldapi:///var/run/slapd.sock",
        ):
            with self.subTest(uri=uri):
                self.assertProblem("RESCO_LDAP_URI", uri)

    def test_good_uris(self):
        for uri in ("ldaps://dc1.resco.test", "LDAPS://DC1.resco.test:3636", "ldap://localhost:3389", "ldap://dc1/"):
            with self.subTest(uri=uri), ldap_settings(RESCO_LDAP_URI=uri):
                self.assertEqual(directory.config_problems(), [])

    def test_uri_ports_and_starttls(self):
        cases = {
            "ldaps://dc1.resco.test": ("dc1.resco.test", 636, True),
            "ldap://dc1.resco.test": ("dc1.resco.test", 389, False),
            "ldaps://DC1.Resco.Test:3636": ("dc1.resco.test", 3636, True),
        }
        for uri, expected in cases.items():
            with self.subTest(uri=uri), ldap_settings(RESCO_LDAP_URI=uri):
                config = directory._usable_config()
                self.assertEqual((config.host, config.port, config.use_ssl), expected)

    def test_ca_file_problems(self):
        with tempfile.TemporaryDirectory() as folder:
            der = os.path.join(folder, "ca.cer")
            with open(der, "wb") as handle:
                handle.write(b"\x30\x82\x03\x47 binaire DER")
            broken = os.path.join(folder, "abime.pem")
            with open(broken, "w", encoding="ascii") as handle:
                handle.write("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
            for value in ("", "ldap-ca.pem", os.path.join(folder, "absent.pem"), folder, der, broken):
                with self.subTest(value=value):
                    self.assertProblem("RESCO_LDAP_CA_FILE", value)

    def test_ca_file_is_read_again_at_each_call(self):
        # D17 : jamais mémorisé. Un fichier qui disparaît ferme la fonction ; remis en place, elle rouvre.
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "ca.pem")
            with open(ca_file_for_tests(), encoding="ascii") as source, open(path, "w", encoding="ascii") as target:
                target.write(source.read())
            with ldap_settings(RESCO_LDAP_CA_FILE=path):
                self.assertEqual(directory.config_problems(), [])
                os.rename(path, path + ".old")
                self.assertEqual(len(directory.config_problems()), 1)
                os.rename(path + ".old", path)
                self.assertEqual(directory.config_problems(), [])

    def test_service_account(self):
        self.assertProblem("RESCO_LDAP_BIND_DN", "")
        self.assertProblem("RESCO_LDAP_BIND_DN", "CN=svc\x00,DC=resco")
        self.assertProblem("RESCO_LDAP_BIND_PASSWORD", "")
        self.assertProblem("RESCO_LDAP_BASE_DN", "")
        self.assertProblem("RESCO_LDAP_BASE_DN", "  ")

    def test_service_password_characters_spoiled_by_the_environment_file(self):
        for character in "\"'\\":
            secret = f"Sentinelle{character}Secret-De-Service-0123456789"
            with self.subTest(character=character):
                problem = self.assertProblem("RESCO_LDAP_BIND_PASSWORD", secret)
                self.assertNotIn(secret, problem)  # la valeur n'est jamais recopiée
        self.assertProblem("RESCO_LDAP_BIND_PASSWORD", " Secret-avec-espace-au-debut-000")
        self.assertProblem("RESCO_LDAP_BIND_PASSWORD", "Secret-avec-espace-a-la-fin-000 ")
        with ldap_settings(RESCO_LDAP_BIND_PASSWORD="Abc_def-0123456789_ABCDEFGHIJKLMN"):
            self.assertEqual(directory.config_problems(), [])
        # « $ » et « # » (version 0.7.0-rc8) : lus tels quels par systemd et les scripts, donc acceptés.
        with ldap_settings(RESCO_LDAP_BIND_PASSWORD="Ab3$Cd#Ef9$Gh_0123456789"):
            self.assertEqual(directory.config_problems(), [])

    def test_user_filter(self):
        for value in (
            "(&(objectClass=person)",
            "(objectClass=person))",
            "objectClass=person",
            "(objectClass=person)(mail=*)",
            " (objectClass=person)",
            "(objectClass=person) ",
            "(objectClass=person)\n",
            "(&(objectClass=person))(|(uid=*)",
        ):
            with self.subTest(value=value):
                self.assertProblem("RESCO_LDAP_USER_FILTER", value)

    def test_user_filter_default(self):
        with ldap_settings(RESCO_LDAP_USER_FILTER=""):
            self.assertEqual(directory.config_problems(), [])
            self.assertEqual(directory._usable_config().user_filter, directory.DEFAULT_USER_FILTER)
        self.assertEqual(directory.DEFAULT_USER_FILTER, "(&(objectClass=person)(!(objectClass=computer)))")

    def test_login_attribute_closed_list(self):
        for value in ("uid", "sAMAccountName", "cn", "mail;binary", "mail "):
            with self.subTest(value=value):
                self.assertProblem("RESCO_LDAP_LOGIN_ATTRIBUTE", value)
        for value, expected in (("", "mail"), ("mail", "mail"), ("USERPRINCIPALNAME", "userPrincipalName")):
            with self.subTest(value=value), ldap_settings(RESCO_LDAP_LOGIN_ATTRIBUTE=value):
                self.assertEqual(directory.config_problems(), [])
                self.assertEqual(directory._usable_config().login_attribute, expected)

    def test_lockout_facts_from_the_dsi(self):
        bad = [("", "30"), ("cinq", "30"), ("-1", "30"), ("1", "30"), ("2", "30"), ("5", ""), ("5", "0"), ("5", "x")]
        for threshold, window in bad:
            with (
                self.subTest(threshold=threshold, window=window),
                ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD=threshold, RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=window),
            ):
                self.assertTrue(directory.config_problems())
        good = [("0", ""), ("0", "0"), ("3", "30"), ("5", "30"), (" 5 ", " 30 "), ("10", "1")]
        for threshold, window in good:
            with (
                self.subTest(threshold=threshold, window=window),
                ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD=threshold, RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=window),
            ):
                self.assertEqual(directory.config_problems(), [])
        with ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD="0", RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES="abc"):
            self.assertTrue(directory.config_problems())

    def test_never_raises(self):
        with ldap_settings(RESCO_LDAP_BIND_DN=None, RESCO_LDAP_BASE_DN=42):
            self.assertEqual(len(directory.config_problems()), 2)
        with mock.patch.object(directory, "_read_config", side_effect=RuntimeError("panne")):
            self.assertEqual(len(directory.config_problems()), 1)


class LockPolicyTests(LdapSimpleTestCase):
    def test_table_of_section_5(self):
        cases = {
            ("0", ""): (3, 30),
            ("0", "0"): (3, 30),
            ("5", "30"): (3, 35),
            ("10", "30"): (3, 35),
            ("4", "30"): (2, 35),
            ("3", "30"): (1, 35),
            ("5", "10"): (3, 30),  # verrou jamais sous 30 minutes
            ("5", "60"): (3, 65),
            ("2", "30"): (1, 35),  # fonction fermée par config_problems de toute façon
        }
        for (threshold, window), expected in cases.items():
            with (
                self.subTest(threshold=threshold, window=window),
                ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD=threshold, RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=window),
            ):
                self.assertEqual(directory.lock_policy(), expected)

    def test_rule_holds_for_every_threshold(self):
        # Jamais plus de S − 2 mots de passe faux envoyés, verrou au moins égal à la fenêtre + 5 minutes.
        for threshold in range(3, 60):
            for window in (1, 15, 30, 90, 1440):
                with ldap_settings(
                    RESCO_LDAP_AD_LOCKOUT_THRESHOLD=str(threshold), RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=str(window)
                ):
                    failures, minutes = directory.lock_policy()
                self.assertTrue(1 <= failures <= min(3, threshold - 2))
                self.assertGreaterEqual(minutes, window + 5)
                self.assertGreaterEqual(minutes, 30)

    def test_unreadable_values_give_the_most_cautious_rule(self):
        for threshold in ("", "abc", "-3"):
            with self.subTest(threshold=threshold), ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD=threshold):
                self.assertEqual(directory.lock_policy(), (1, 30))


class DjangoCheckTests(LdapSimpleTestCase):
    def test_registered(self):
        self.assertIn(check_ldap_configuration, checks.registry.registry.get_checks())

    def test_one_warning_per_problem_never_an_error(self):
        with ldap_settings(RESCO_LDAP_URI="ldaps://192.0.2.1", RESCO_LDAP_AD_LOCKOUT_THRESHOLD=""):
            messages = check_ldap_configuration()
        self.assertEqual(len(messages), 2)
        for message in messages:
            self.assertIsInstance(message, checks.Warning)
            self.assertEqual(message.level, checks.WARNING)
            self.assertEqual(message.id, "resco.W101")
            self.assertIn("ldap_check", message.hint)

    def test_silent_when_valid_or_disabled(self):
        self.assertEqual(check_ldap_configuration(), [])
        with ldap_settings(RESCO_LDAP_URI="", RESCO_LDAP_BIND_PASSWORD=""):
            self.assertEqual(check_ldap_configuration(), [])

    def test_check_command_does_not_fail(self):
        out, err = io.StringIO(), io.StringIO()
        with ldap_settings(RESCO_LDAP_BASE_DN=""):
            call_command("check", stdout=out, stderr=err)
        self.assertIn("resco.W101", out.getvalue() + err.getvalue())


class MisconfigurationClosesTheFunctionTests(FakeDirectoryTestCase):
    def test_no_network_when_configuration_is_wrong(self):
        with ldap_settings(RESCO_LDAP_BASE_DN=""):
            results = [
                self.authenticate(),
                directory.lookup("camille.durand@resco.test"),
                directory.find_entry(self.external_id),
            ]
        for result in results:
            self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "config"))
            self.assertFalse(result.counts_as_failure)
        self.assertNoNetwork()

    def test_no_network_when_function_is_disabled(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "config"))
        self.assertNoNetwork()


# ---------------------------------------------------------------------------
# Fabrique de connexion : chaque réglage de la section 7.3 (espions)
# ---------------------------------------------------------------------------


class ConnectionFactoryTests(FakeDirectoryTestCase):
    def test_every_setting_of_section_7_3(self):
        ldap3 = directory._ldap3()
        self.assertEqual(self.authenticate().status, directory.OK)
        self.assertEqual(len(self.fake.connection_calls), 2)  # compte de service, puis agent
        for tls in self.fake.tls_calls:
            # Seule l'autorité de la DSI, certificat exigé, SNI ; ni version ni valid_names (P2, P9, P16).
            self.assertEqual(
                tls, {"validate": ssl.CERT_REQUIRED, "ca_certs_file": ca_file_for_tests(), "sni": TEST_HOST}
            )
        for server in self.fake.server_calls:
            self.assertEqual(
                set(server),
                {"host", "port", "use_ssl", "tls", "get_info", "mode", "connect_timeout", "allowed_referral_hosts"},
            )
            self.assertEqual(server["host"], TEST_HOST)
            self.assertEqual(server["port"], 636)
            self.assertIs(server["use_ssl"], True)
            self.assertEqual(server["get_info"], ldap3.NONE)  # aucune lecture du schéma (P6)
            self.assertEqual(server["mode"], ldap3.IP_V4_ONLY)  # P15
            self.assertEqual(server["allowed_referral_hosts"], [])  # P3
            self.assertLessEqual(server["connect_timeout"], 3)
            self.assertGreater(server["connect_timeout"], 0)
        service, agent = self.fake.connection_calls
        expected_keys = {
            "user",
            "password",
            "authentication",
            "auto_bind",
            "auto_referrals",
            "raise_exceptions",
            "receive_timeout",
            "read_only",
            "client_strategy",
        }
        for kwargs in (service, agent):
            self.assertEqual(set(kwargs), expected_keys)
            self.assertEqual(kwargs["authentication"], ldap3.SIMPLE)  # P4
            self.assertIs(kwargs["auto_bind"], False)  # P7
            self.assertIs(kwargs["auto_referrals"], False)  # P3
            self.assertIs(kwargs["raise_exceptions"], False)
            self.assertEqual(kwargs["receive_timeout"], 3)  # P5
            self.assertIs(kwargs["read_only"], True)
            self.assertEqual(kwargs["client_strategy"], ldap3.SYNC)  # jamais MOCK_SYNC (P19)
            self.assertIsInstance(kwargs["password"], bytes)  # P1
        self.assertEqual(service["user"], TEST_SERVICE_DN)
        self.assertEqual(service["password"], TEST_SERVICE_PASSWORD.encode())
        self.assertEqual(agent["user"], self.entry.dn)
        self.assertEqual(agent["password"], AGENT_PASSWORD.encode())

    def test_exchanges_in_order_one_connection_at_a_time(self):
        self.authenticate()
        operations = self.fake.operations()
        self.assertEqual(operations, ["open", "bind", "search", "unbind", "open", "bind", "search", "unbind"])
        # Les binds et open() sont appelés sans lecture des informations du serveur.
        self.assertTrue(all(call[4] is False for call in self.fake.calls if call[0] == "bind"))

    def test_starttls_before_any_bind(self):
        with ldap_settings(RESCO_LDAP_URI=f"ldap://{TEST_HOST}"):
            self.assertEqual(self.authenticate().status, directory.OK)
        self.assertEqual(
            self.fake.operations(),
            ["open", "start_tls", "bind", "search", "unbind", "open", "start_tls", "bind", "search", "unbind"],
        )
        for server in self.fake.server_calls:
            self.assertIs(server["use_ssl"], False)
            self.assertEqual(server["port"], 389)
        # P11 : StartTLS sans lecture des informations du serveur.
        self.assertEqual([call[2] for call in self.fake.calls if call[0] == "start_tls"], [False, False])

    def test_starttls_refused_means_no_bind(self):
        self.fake.start_tls_result = False
        with ldap_settings(RESCO_LDAP_URI=f"ldap://{TEST_HOST}"):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "tls_other"))
        self.assertNotIn("bind", self.fake.operations())
        self.assertAllClosed()

    def test_starttls_must_answer_exactly_true(self):
        # P11 : même si la couche TLS semble en place, seule la réponse « vrai » autorise une liaison.
        original = FakeConnection.start_tls

        def odd_start_tls(conn, read_server_info=True):
            original(conn, read_server_info)
            return answer

        for answer in (None, False, 0, "", 1, "oui"):
            with self.subTest(answer=answer), ldap_settings(RESCO_LDAP_URI=f"ldap://{TEST_HOST}"):
                directory.reset_state()
                self.fake.calls.clear()
                with mock.patch.object(FakeConnection, "start_tls", odd_start_tls):
                    result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "tls_other"))
                self.assertNotIn("bind", self.fake.operations())

    def test_starttls_error_means_no_bind(self):
        from ldap3.core.exceptions import LDAPStartTLSError

        self.fake.failures["start_tls"] = LDAPStartTLSError("startTLS failed - protocolError")
        with ldap_settings(RESCO_LDAP_URI=f"ldap://{TEST_HOST}"):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "tls_other"))
        self.assertNotIn("bind", self.fake.operations())

    def test_connect_timeout_is_the_rest_of_the_budget(self):
        # Ouverture du compte de service : 8,5 s (adresse lente). Il reste 1,5 s pour l'ouverture de l'agent.
        original_open = FakeConnection.open

        def slow_open(conn, read_server_info=True):
            original_open(conn, read_server_info)
            if conn.is_service:
                conn.fake.advance(8.5)

        with mock.patch.object(FakeConnection, "open", slow_open):
            self.assertEqual(self.authenticate().status, directory.OK)
        timeouts = [server["connect_timeout"] for server in self.fake.server_calls]
        self.assertEqual(timeouts[0], 3)
        self.assertAlmostEqual(timeouts[1], 1.5)


# ---------------------------------------------------------------------------
# Mot de passe (P1), identifiant épinglé, filtres
# ---------------------------------------------------------------------------


class PasswordTests(FakeDirectoryTestCase):
    def test_password_sent_as_exact_utf8_bytes(self):
        # « ² » et espace insécable : SASLprep les transformerait (P1) ; NFD reste NFD (aucune normalisation).
        for password in ("Mot2²passe\u00a0Test-2026", "Élodie-été", "Élodie-Été-Çà-2026", " espace "):
            with self.subTest(password=password):
                self.fake.calls.clear()
                self.entry.password = password.encode("utf-8")
                self.assertEqual(self.authenticate(password).status, directory.OK)
                self.assertEqual(self.fake.agent_binds(), [(self.entry.dn, password.encode("utf-8"))])

    def test_saslprep_form_is_refused(self):
        self.entry.password = "Mot2²passe\u00a0Test-2026".encode()
        result = self.authenticate("Mot22passe Test-2026")
        self.assertEqual(result.status, directory.BAD_CREDENTIALS)

    def test_empty_or_blank_or_nul_password_never_leaves(self):
        for password in ("", " ", "   ", "\u00a0", "\t\n", "mot\x00passe", "\x00", None, "\ud800abc", b"octets"):
            with self.subTest(password=password):
                result = self.authenticate(password)
                self.assertEqual(result.status, directory.BAD_CREDENTIALS)
                self.assertFalse(result.counts_as_failure)
                self.assertNoNetwork()


class ExternalIdTests(FakeDirectoryTestCase):
    def test_bad_pinned_identifier_refused_before_network(self):
        good = str(uuid.uuid4())
        for value in (
            "",
            None,
            42,
            "objectGUID:",
            "objectGUID:pas-un-uuid",
            f"objectGUID:{{{good}}}",
            f"objectGUID:urn:uuid:{good}",
            f"objectguid:{good}",
            f"mail:{good}",
            f"sAMAccountName:{good}",
            f"entryUUID: {good}",
            f"entryUUID:{good}\n",
            good,
            f"entryUUID:{good.replace('-', '')}",
        ):
            with self.subTest(value=value):
                for result in (directory.authenticate(value, AGENT_PASSWORD), directory.find_entry(value)):
                    self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "external_id"))
                    self.assertFalse(result.counts_as_failure)
                self.assertNoNetwork()

    def test_uppercase_uuid_is_accepted_and_normalized(self):
        external_id = "objectGUID:" + str(uuid.UUID(bytes_le=self.entry.object_guid)).upper()
        result = self.authenticate(external_id=external_id)
        self.assertEqual(result.status, directory.OK)
        self.assertEqual(result.external_id, self.external_id)

    def test_objectguid_filter_uses_escaped_little_endian_bytes(self):
        self.authenticate()
        search = self.fake.searches()[0]
        escaped = "".join(f"\\{byte:02x}" for byte in self.entry.object_guid)
        self.assertEqual(search["filter"], f"(&{TEST_USER_FILTER}(objectGUID={escaped}))")
        self.assertEqual(search["base"], TEST_BASE_DN)
        self.assertEqual(search["scope"], directory._ldap3().SUBTREE)
        self.assertEqual(search["dereference_aliases"], directory._ldap3().DEREF_NEVER)
        self.assertEqual(search["attributes"], ["objectGUID"])
        self.assertEqual(search["size_limit"], 2)
        self.assertEqual(search["time_limit"], 3)

    def test_entryuuid_filter_uses_the_canonical_text(self):
        entry = self.fake.add_entry("Elodie Lefevre", guid=False, entry_uuid=True)
        result = self.authenticate(external_id=entry.external_id())
        self.assertEqual(result.status, directory.OK)
        self.assertEqual(result.external_id, f"entryUUID:{entry.entry_uuid}")
        self.assertEqual(self.fake.searches()[0]["filter"], f"(&{TEST_USER_FILTER}(entryUUID={entry.entry_uuid}))")

    def test_unknown_identifier_means_no_agent_bind(self):
        result = self.authenticate(external_id=f"objectGUID:{uuid.uuid4()}")
        self.assertEqual(result.status, directory.NOT_FOUND)
        self.assertFalse(result.counts_as_failure)
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertAllClosed()

    def test_entry_outside_the_filter_is_not_found(self):
        self.entry.in_filter = False  # retiré du groupe d'admission, désactivé…
        self.assertEqual(self.authenticate().status, directory.NOT_FOUND)
        self.assertEqual(self.fake.agent_binds(), [])

    def test_two_entries_for_one_identifier_is_a_misconfiguration(self):
        self.fake.add_entry("Copie", object_guid=self.entry.object_guid)
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "duplicate"))
        self.assertEqual(self.fake.agent_binds(), [])

    def test_entry_without_dn_or_with_another_identifier_is_refused(self):
        self.entry.dn = ""
        self.assertEqual(self.authenticate().status, directory.MISCONFIGURED)
        self.entry.dn = f"CN=Camille Durand,{TEST_BASE_DN}"
        with mock.patch.object(
            type(self.entry), "raw", lambda entry, attributes: {"objectGUID": [uuid.uuid4().bytes_le]}
        ):
            self.assertEqual(self.authenticate().status, directory.MISCONFIGURED)
        self.assertEqual(self.fake.agent_binds(), [])


class LookupFilterTests(FakeDirectoryTestCase):
    def test_lookup_filter_escapes_the_address(self):
        cases = {
            "camille.durand@resco.test": "camille.durand@resco.test",
            "a*@resco.test": "a\\2a@resco.test",
            "a(b)c@resco.test": "a\\28b\\29c@resco.test",
            "a\\b@resco.test": "a\\5cb@resco.test",
            "*)(uid=*))(|(uid=*": "\\2a\\29\\28uid=\\2a\\29\\29\\28|\\28uid=\\2a",
        }
        for address, escaped in cases.items():
            with self.subTest(address=address):
                self.fake.calls.clear()
                directory.lookup(address)
                search = self.fake.searches()[0]
                self.assertEqual(search["filter"], f"(&{TEST_USER_FILTER}(mail={escaped}))")
                self.assertEqual(search["attributes"], ["objectGUID", "entryUUID", "displayName", "cn"])
                self.assertEqual(search["size_limit"], 3)

    def test_injection_does_not_match_everything(self):
        self.fake.add_entry("Autre Agent")
        self.assertEqual(directory.lookup("*").status, directory.NOT_FOUND)
        self.assertEqual(directory.lookup("*)(mail=*").status, directory.NOT_FOUND)

    def test_nul_and_control_characters_never_reach_the_directory(self):
        for address in ("", "   ", "a\x00@resco.test", "a\n@resco.test", "x" * 255):
            with self.subTest(address=address):
                self.assertEqual(directory.lookup(address).status, directory.NOT_FOUND)
                self.assertNoNetwork()

    def test_user_principal_name_attribute(self):
        self.entry.upn = "cdurand@resco.local"
        with ldap_settings(RESCO_LDAP_LOGIN_ATTRIBUTE="userPrincipalName"):
            result = directory.lookup("CDurand@resco.local")
        self.assertEqual(result.status, directory.FOUND)
        self.assertIn("(userPrincipalName=CDurand@resco.local))", self.fake.searches()[0]["filter"])

    def test_malformed_user_filter_is_a_misconfiguration(self):
        # Parenthèses équilibrées, mais refusé par la bibliothèque côté client (P20) : aucune recherche envoyée.
        with ldap_settings(RESCO_LDAP_USER_FILTER="(&(objectClass=person)(!(objectClass=computer)(cn=x)))"):
            self.assertEqual(directory.config_problems(), [])
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "filter"))
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertAllClosed()


# ---------------------------------------------------------------------------
# Parcours de authenticate, lookup, find_entry
# ---------------------------------------------------------------------------


class AuthenticateTests(FakeDirectoryTestCase):
    def test_success(self):
        result = self.authenticate()
        self.assertEqual(result, directory.DirectoryResult(directory.OK, external_id=self.external_id))
        self.assertFalse(result.counts_as_failure)
        self.assertAllClosed()

    def test_bind_dn_is_the_dn_returned_by_the_search(self):
        self.entry.dn = "CN=Durand\\, Camille,OU=Agents,DC=resco,DC=test"
        self.assertEqual(self.authenticate().status, directory.OK)
        self.assertEqual(self.fake.agent_binds()[0][0], "CN=Durand\\, Camille,OU=Agents,DC=resco,DC=test")

    def test_wrong_password_counts(self):
        result = self.authenticate("mauvais")
        self.assertEqual(result.status, directory.BAD_CREDENTIALS)
        self.assertTrue(result.counts_as_failure)
        self.assertEqual(result.detail, "password")
        self.assertAllClosed()

    def test_reread_returns_another_identifier(self):
        self.entry.reread_raw = {"objectGUID": [uuid.uuid4().bytes_le]}
        result = self.authenticate()
        self.assertEqual(result.status, directory.IDENTITY_MISMATCH)
        self.assertFalse(result.counts_as_failure)  # la liaison a été acceptée
        self.assertEqual(result.external_id, "")

    def test_reread_impossible_is_not_a_hijack(self):
        self.entry.readable_id = False  # droit de lecture manquant (D16)
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "reread_0"))
        self.assertFalse(result.counts_as_failure)

    def test_reread_without_entry(self):
        self.entry.reread_raw = None
        with mock.patch.object(FakeDirectory, "agent_reread", lambda fake, dn, base, attributes: (0, [])):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "reread_0"))
        self.assertFalse(result.counts_as_failure)

    def test_reread_malformed_identifier(self):
        self.entry.reread_raw = {"objectGUID": [b"court"]}
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "reread_0"))

    def test_search_references_are_ignored(self):
        self.fake.references = True
        self.assertEqual(self.authenticate().status, directory.OK)
        self.assertEqual(directory.lookup("camille.durand@resco.test").status, directory.FOUND)
        self.assertEqual(directory.find_entry(self.external_id).status, directory.FOUND)

    def test_formatted_attributes_are_never_read(self):
        # Les entrées du faux annuaire lèvent ValueError si on lit `attributes` (P12) : tout passe par raw_attributes.
        self.assertEqual(self.authenticate().status, directory.OK)
        self.assertEqual(directory.lookup("camille.durand@resco.test").status, directory.FOUND)


class FailureAtEachStepTests(FakeDirectoryTestCase):
    """Une exception à chaque étape : jamais d'exception sortante, connexions fermées, comptage correct."""

    def exceptions(self):
        from ldap3.core import exceptions

        def merged(base, error):
            # Comme ldap3 : classe fusionnée « erreur ldap3 + erreur d'origine ».
            return type(base.__name__, (base, type(error)), {})("message " + SENTINEL_PASSWORD)

        return {
            "délai": merged(exceptions.LDAPSocketReceiveError, TimeoutError()),
            "refus": merged(exceptions.LDAPSocketOpenError, ConnectionRefusedError()),
            "certificat": merged(exceptions.LDAPSocketOpenError, ssl.SSLCertVerificationError()),
            "coupure": exceptions.LDAPSessionTerminatedByServerError("fin " + SENTINEL_PASSWORD),
            "bibliothèque": exceptions.LDAPException("bizarre " + SENTINEL_PASSWORD),
            "bogue": KeyError(SENTINEL_PASSWORD),
            "valeur": ValueError(SENTINEL_PASSWORD),
        }

    def test_never_raises_and_counts_only_after_the_password_left(self):
        steps_before_sending = ("open", "service_bind", "search", "agent_open")
        steps_after_sending = ("agent_bind",)
        steps_after_acceptance = ("reread",)
        self.entry.password = SENTINEL_PASSWORD.encode()
        for step in steps_before_sending + steps_after_sending + steps_after_acceptance:
            for name, error in self.exceptions().items():
                with self.subTest(step=step, error=name):
                    directory.reset_state()
                    self.fake.calls.clear()
                    self.fake.failures = {step: error}
                    with capture_all_logs() as logs:
                        result = self.authenticate(SENTINEL_PASSWORD)
                    self.assertIn(result.status, GENERIC_REFUSALS)
                    self.assertWhitelisted(result)
                    self.assertEqual(result.counts_as_failure, step in steps_after_sending)
                    self.assertNotIn(SENTINEL_PASSWORD, repr(result) + result.detail + logs.text())
                    self.assertAllClosed()

    def test_unbind_errors_are_ignored(self):
        self.fake.failures = {"unbind": OSError("socket déjà fermé")}
        self.assertEqual(self.authenticate().status, directory.OK)

    def test_lookup_and_find_entry_never_raise(self):
        for step in ("open", "service_bind", "search"):
            for name, error in self.exceptions().items():
                with self.subTest(step=step, error=name):
                    directory.reset_state()
                    self.fake.failures = {step: error}
                    for result in (
                        directory.lookup("camille.durand@resco.test"),
                        directory.find_entry(self.external_id),
                    ):
                        self.assertIn(result.status, GENERIC_REFUSALS)
                        self.assertWhitelisted(result)
                        self.assertNotIn(SENTINEL_PASSWORD, repr(result))

    def test_unexpected_internal_error_is_contained(self):
        with mock.patch.object(directory, "_usable_config", side_effect=RuntimeError(SENTINEL_PASSWORD)):
            for result in (
                self.authenticate(),
                directory.lookup("a@resco.test"),
                directory.find_entry(self.external_id),
            ):
                self.assertEqual(result.status, directory.UNAVAILABLE)
                self.assertNotIn(SENTINEL_PASSWORD, repr(result))

    def test_network_causes(self):
        from ldap3.core import exceptions

        def merged(base, error):
            return type(base.__name__, (base, type(error)), {})("x")

        cases = {
            "timeout": merged(exceptions.LDAPSocketOpenError, TimeoutError()),
            "network": merged(exceptions.LDAPSocketOpenError, ConnectionRefusedError()),
            "dns": exceptions.LDAPSocketOpenError("invalid server address"),
            "tls_hostname": merged(exceptions.LDAPSocketOpenError, exceptions.LDAPCertificateError()),
            "tls_other": merged(exceptions.LDAPSocketOpenError, ssl.SSLError()),
        }
        for cause, error in cases.items():
            with self.subTest(cause=cause):
                directory.reset_state()
                self.fake.failures = {"open": error}
                result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, cause))

    def test_certificate_causes(self):
        from ldap3.core import exceptions

        messages = {
            "tls_expired": "certificate verify failed: certificate has expired",
            "tls_unknown_ca": "certificate verify failed: unable to get local issuer certificate",
            "tls_weak_digest": "certificate verify failed: CA signature digest algorithm too weak",
            "tls_weak_key": "certificate verify failed: EE certificate key too weak",
            "tls_strict": "certificate verify failed: Missing Authority Key Identifier",
            "tls_other": "certificate verify failed: certificate is not yet valid",
        }
        for cause, text in messages.items():
            with self.subTest(cause=cause):
                directory.reset_state()
                error_class = type(
                    "LDAPSocketOpenError", (exceptions.LDAPSocketOpenError, ssl.SSLCertVerificationError), {}
                )
                self.fake.failures = {
                    "open": error_class(
                        f"socket ssl wrapping error: [SSL: CERTIFICATE_VERIFY_FAILED] {text} (_ssl.c:1032)"
                    )
                }
                result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, cause))
                self.assertNotIn("bind", self.fake.operations()[-3:])

    def test_tls_configuration_error(self):
        from ldap3.core.exceptions import LDAPSSLConfigurationError

        def broken_tls(**kwargs):
            raise LDAPSSLConfigurationError("invalid CA public key file")

        with mock.patch("ldap3.Tls", broken_tls):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "tls_config"))


class SanTests(FakeDirectoryTestCase):
    """Contrôle du SAN par l'application (P17) : ldap3 accepte un certificat sans SAN (repli sur le CN)."""

    def test_certificate_without_san_is_refused_before_any_bind(self):
        self.fake.peer_certificate = {
            "subject": ((("commonName", TEST_HOST),),),
            "notAfter": "Sep 22 08:43:08 2126 GMT",
        }
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "tls_hostname"))
        self.assertEqual(self.fake.binds(), [])
        self.assertAllClosed()

    def test_other_names(self):
        refused = [
            (("DNS", "dc2.resco.test"),),
            (("IP Address", "192.0.2.10"),),
            (("DNS", "*.test"),),
            (("DNS", "*.dc1.resco.test"),),
            (("DNS", "dc*.resco.test"),),
            (("DNS", "resco.test"),),
            (("email", TEST_HOST),),
            (("DNS", ""),),
            ("DNS", TEST_HOST),  # forme inattendue
        ]
        for san in refused:
            with self.subTest(san=san):
                directory.reset_state()
                self.fake.peer_certificate = {"subjectAltName": san, "notAfter": "Sep 22 08:43:08 2126 GMT"}
                self.assertEqual(self.authenticate().detail, "tls_hostname")
        accepted = [
            (("DNS", "DC1.RESCO.TEST"),),
            (("DNS", "*.resco.test"),),
            (("DNS", "autre.test"), ("DNS", TEST_HOST)),
        ]
        for san in accepted:
            with self.subTest(san=san):
                directory.reset_state()
                self.fake.peer_certificate = {"subjectAltName": san, "notAfter": "Sep 22 08:43:08 2126 GMT"}
                self.assertEqual(self.authenticate().status, directory.OK)

    def test_no_certificate_at_all_means_no_tls(self):
        for certificate in (None, {}):
            with self.subTest(certificate=certificate):
                directory.reset_state()
                self.fake.peer_certificate = certificate
                result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "tls_other"))
                self.assertEqual(self.fake.binds(), [])


class LookupTests(FakeDirectoryTestCase):
    def test_found_prefers_objectguid(self):
        self.entry.entry_uuid = str(uuid.uuid4())
        result = directory.lookup("Camille.Durand@resco.test")
        self.assertEqual(result.status, directory.FOUND)
        self.assertEqual(result.external_id, self.external_id)
        self.assertEqual(result.display_name, "Camille Durand")
        self.assertFalse(result.counts_as_failure)
        self.assertEqual(self.fake.agent_binds(), [])  # jamais de liaison de l'agent
        self.assertEqual(self.fake.binds(), [(TEST_SERVICE_DN, TEST_SERVICE_PASSWORD.encode())])
        self.assertAllClosed()

    def test_entryuuid_when_no_objectguid(self):
        entry = self.fake.add_entry("Elodie Lefevre", guid=False, entry_uuid=True)
        result = directory.lookup(entry.mail)
        self.assertEqual(result.external_id, f"entryUUID:{entry.entry_uuid}")

    def test_malformed_objectguid_falls_back_to_entryuuid(self):
        entry = self.fake.add_entry("Paul Martin", object_guid=b"quinze-octets!!", entry_uuid=str(uuid.uuid4()))
        self.assertEqual(directory.lookup(entry.mail).external_id, f"entryUUID:{entry.entry_uuid}")

    def test_no_identifier_is_a_misconfiguration(self):
        entry = self.fake.add_entry("Sans Identifiant", guid=False)
        result = directory.lookup(entry.mail)
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "no_identifier"))

    def test_not_found_and_ambiguous(self):
        self.assertEqual(directory.lookup("personne@resco.test").status, directory.NOT_FOUND)
        self.fake.add_entry("Pierre Partage", mail="agenda.partage@resco.test")
        self.fake.add_entry("Sophie Partage", mail="agenda.partage@resco.test")
        self.assertEqual(directory.lookup("agenda.partage@resco.test").status, directory.AMBIGUOUS)
        for number in range(3):
            self.fake.add_entry(f"Homonyme {number}", mail="homonyme@resco.test")
        self.fake.add_entry("Homonyme 4", mail="homonyme@resco.test")
        self.assertEqual(directory.lookup("homonyme@resco.test").status, directory.AMBIGUOUS)  # code 4

    def test_display_name_is_cleaned(self):
        cases = {
            "Camille\x00 Durand\x07": "Camille Durand",
            "Camille‮ Durand": "Camille Durand",  # inversion du sens d'écriture
            "Ca​mille   Durand\n": "Camille Durand",
            b"Cl\xe9ment": "Cl�ment",  # octets invalides : remplacés, jamais d'exception
            "É" * 150: "É" * 100,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.entry.display_name = raw
                self.assertEqual(directory.lookup(self.entry.mail).display_name, expected)
        self.entry.display_name = ""
        self.entry.cn = "Nom Commun"
        self.assertEqual(directory.lookup(self.entry.mail).display_name, "Nom Commun")

    def test_display_name_and_identifier_hidden_from_repr(self):
        result = directory.lookup(self.entry.mail)
        self.assertNotIn("Camille", repr(result))
        self.assertNotIn(self.external_id.split(":")[1], repr(result))


class FindEntryTests(FakeDirectoryTestCase):
    def test_found_and_not_found_without_agent_bind(self):
        result = directory.find_entry(self.external_id)
        self.assertEqual((result.status, result.external_id), (directory.FOUND, self.external_id))
        self.assertEqual(directory.find_entry(f"objectGUID:{uuid.uuid4()}").status, directory.NOT_FOUND)
        self.entry.in_filter = False
        self.assertEqual(directory.find_entry(self.external_id).status, directory.NOT_FOUND)
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertAllClosed()


# ---------------------------------------------------------------------------
# Codes de résultat : tout code non prévu est un refus fermé (annexe B, test de 0 à 122)
# ---------------------------------------------------------------------------


class ResultCodeTests(FakeDirectoryTestCase):
    CODES = range(0, 123)

    def run_with_code(self, step, code, call):
        directory.reset_state()
        self.fake.calls.clear()
        self.fake.codes = {step: code}
        self.fake.agent_bind_message = ""
        return call()

    def test_service_bind_codes(self):
        for code in self.CODES:
            with self.subTest(code=code):
                result = self.run_with_code("service_bind", code, self.authenticate)
                self.assertWhitelisted(result)
                if code == 0:
                    self.assertEqual(result.status, directory.OK)
                    continue
                self.assertIn(result.status, GENERIC_REFUSALS)
                self.assertFalse(result.counts_as_failure)
                self.assertEqual(result.detail, f"bind_{code}")
                expected = directory.SERVICE_REJECTED if code in (8, 49, 50, 53) else directory.UNAVAILABLE
                self.assertEqual(result.status, expected)
                self.assertEqual(self.fake.agent_binds(), [])

    def test_pinned_search_codes(self):
        for code in self.CODES:
            with self.subTest(code=code):
                result = self.run_with_code("search", code, self.authenticate)
                self.assertWhitelisted(result)
                if code == 0:
                    self.assertEqual(result.status, directory.NOT_FOUND)  # code 0 et zéro entrée
                    continue
                self.assertIn(result.status, GENERIC_REFUSALS)
                self.assertFalse(result.counts_as_failure)
                if code in (10, 32):
                    self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, f"search_{code}"))
                elif code in (50, 53):
                    self.assertEqual((result.status, result.detail), (directory.SERVICE_REJECTED, f"search_{code}"))
                elif code == 4:
                    self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "duplicate"))
                else:
                    self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, f"search_{code}"))

    def test_agent_bind_codes(self):
        for code in self.CODES:
            with self.subTest(code=code):
                result = self.run_with_code("agent_bind", code, self.authenticate)
                self.assertWhitelisted(result)
                if code == 0:
                    self.assertEqual(result.status, directory.OK)
                elif code == 49:
                    self.assertEqual(result.status, directory.BAD_CREDENTIALS)
                    self.assertTrue(result.counts_as_failure)
                else:
                    # Le mot de passe est parti, l'annuaire n'a pas dit qu'il était bon : compté, refus fermé.
                    self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, f"agent_bind_{code}"))
                    self.assertTrue(result.counts_as_failure)

    def test_reread_codes(self):
        for code in self.CODES:
            with self.subTest(code=code):
                result = self.run_with_code("reread", code, self.authenticate)
                self.assertWhitelisted(result)
                self.assertFalse(result.counts_as_failure)
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, f"reread_{code}"))

    def test_lookup_search_codes(self):
        for code in self.CODES:
            with self.subTest(code=code):
                result = self.run_with_code("search", code, lambda: directory.lookup("camille.durand@resco.test"))
                self.assertWhitelisted(result)
                if code == 0:
                    self.assertEqual(result.status, directory.NOT_FOUND)
                elif code == 4:
                    self.assertEqual(result.status, directory.AMBIGUOUS)
                else:
                    self.assertIn(result.status, GENERIC_REFUSALS)

    def test_only_0_and_49_can_mean_anything_but_a_refusal(self):
        for step in ("service_bind", "search", "agent_bind", "reread"):
            for code in self.CODES:
                if code in (0, 49):
                    continue
                with self.subTest(step=step, code=code):
                    result = self.run_with_code(step, code, self.authenticate)
                    self.assertNotIn(result.status, (directory.OK, directory.BAD_CREDENTIALS, directory.FOUND))

    def test_out_of_range_codes(self):
        for code in (-1, 10_000, 2**40):
            with self.subTest(code=code):
                result = self.run_with_code("agent_bind", code, self.authenticate)
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "agent_bind_other"))
                self.assertWhitelisted(result)

    def test_missing_result_is_unavailable(self):
        for value in (None, "0", True, {"result": None}):
            with self.subTest(value=value):
                directory.reset_state()
                with mock.patch(
                    "accounts.tests.ldap_helpers._result", lambda code, kind, message="", value=value: value
                ):
                    result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "network"))


# ---------------------------------------------------------------------------
# Disjoncteurs et budget de temps
# ---------------------------------------------------------------------------


class BreakerTests(FakeDirectoryTestCase):
    def fail_network(self):
        from ldap3.core.exceptions import LDAPSocketOpenError

        self.fake.failures = {"open": LDAPSocketOpenError("invalid server address")}
        result = self.authenticate()
        self.fake.failures = {}
        return result

    def test_network_breaker_30_seconds_without_any_socket(self):
        self.assertEqual(self.fail_network().detail, "dns")
        self.fake.calls.clear()
        self.fake.connection_calls.clear()
        for call in (
            self.authenticate,
            lambda: directory.lookup(self.entry.mail),
            lambda: directory.find_entry(self.external_id),
        ):
            result = call()
            self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "breaker"))
            self.assertFalse(result.counts_as_failure)
        self.assertNoNetwork()
        self.fake.advance(29.9)
        self.assertEqual(self.authenticate().detail, "breaker")
        self.fake.advance(0.2)
        self.assertEqual(self.authenticate().status, directory.OK)

    def test_service_rejected_breaker_one_hour(self):
        self.fake.codes = {"service_bind": 49}
        self.assertEqual(self.authenticate().status, directory.SERVICE_REJECTED)
        self.fake.codes = {}
        self.fake.advance(3599)
        self.assertEqual(self.authenticate().detail, "breaker")
        self.fake.advance(2)
        self.assertEqual(self.authenticate().status, directory.OK)

    def test_base_or_referral_breaker_one_hour(self):
        for code in (10, 32):
            with self.subTest(code=code):
                directory.reset_state()
                self.fake.codes = {"search": code}
                self.assertEqual(self.authenticate().status, directory.MISCONFIGURED)
                self.fake.codes = {}
                self.fake.advance(1800)
                self.assertEqual(self.authenticate().detail, "breaker")

    def test_a_short_breaker_never_shortens_a_long_one(self):
        self.fake.codes = {"service_bind": 53}
        self.authenticate()
        directory._trip(directory.BREAKER_NETWORK_SECONDS)
        self.fake.codes = {}
        self.fake.advance(60)
        self.assertEqual(self.authenticate().detail, "breaker")

    def test_reset_state_closes_the_breaker(self):
        self.fail_network()
        directory.reset_state()
        self.assertEqual(self.authenticate().status, directory.OK)

    def test_per_agent_outcomes_never_trip(self):
        outcomes = [
            lambda: self.authenticate("mauvais"),
            lambda: self.authenticate(external_id=f"objectGUID:{uuid.uuid4()}"),
            lambda: directory.lookup("personne@resco.test"),
        ]
        for outcome in outcomes:
            outcome()
        self.entry.reread_raw = {"objectGUID": [uuid.uuid4().bytes_le]}
        self.assertEqual(self.authenticate().status, directory.IDENTITY_MISMATCH)
        self.fake.codes = {"agent_bind": 51}
        self.authenticate()
        self.fake.codes = {"search": 50}
        self.authenticate()
        self.fake.codes = {}
        self.entry.reread_raw = None
        self.assertEqual(self.authenticate().status, directory.OK)

    def test_pre_network_refusals_come_before_the_breaker(self):
        self.fail_network()
        self.assertEqual(self.authenticate("").status, directory.BAD_CREDENTIALS)
        self.assertEqual(self.authenticate(external_id="x").detail, "external_id")


class BudgetTests(FakeDirectoryTestCase):
    def test_budget_checked_before_each_exchange(self):
        self.fake.latency = 3.0  # chaque échange dure 3 s (le délai maximal)
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "timeout"))
        self.assertFalse(result.counts_as_failure)  # arrêté avant l'envoi du mot de passe
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertLessEqual(self.fake.now - 1000.0, 15)  # pire cas de la section 12.2
        self.assertAllClosed()
        self.assertEqual(self.authenticate().detail, "breaker")  # délai = panne réseau : disjoncteur

    def test_budget_exhausted_after_acceptance_does_not_count(self):
        original = FakeDirectory.agent_bind_result

        def slow_bind(fake, dn, password):
            fake.advance(10.5)  # liaison acceptée, mais le budget est épuisé avant la relecture
            return original(fake, dn, password)

        with mock.patch.object(FakeDirectory, "agent_bind_result", slow_bind):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "timeout"))
        self.assertFalse(result.counts_as_failure)

    def test_timeout_after_sending_counts(self):
        from ldap3.core.exceptions import LDAPSocketReceiveError

        error = type("LDAPSocketReceiveError", (LDAPSocketReceiveError, TimeoutError), {})("timed out")
        self.fake.failures = {"agent_bind": error}
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "timeout"))
        self.assertTrue(result.counts_as_failure)  # comptage pessimiste (8.3)


# ---------------------------------------------------------------------------
# Fuites, journal, pièges de la bibliothèque
# ---------------------------------------------------------------------------


class _Escape(BaseException):
    """Interruption brutale (comme l'arrêt d'un processus) : seule à traverser le filet de sécurité."""


class LeakTests(FakeDirectoryTestCase):
    def test_sentinel_password_absent_from_results_and_logs(self):
        scenarios = [
            {},
            {"codes": {"agent_bind": 49}},
            {"codes": {"agent_bind": 52}},
            {"codes": {"reread": 50}},
            {"failures": {"agent_bind": OSError(SENTINEL_PASSWORD)}},
            {"failures": {"reread": ValueError(SENTINEL_PASSWORD)}},
        ]
        self.entry.password = SENTINEL_PASSWORD.encode()
        for scenario in scenarios:
            with self.subTest(scenario=scenario):
                directory.reset_state()
                self.fake.codes = scenario.get("codes", {})
                self.fake.failures = scenario.get("failures", {})
                with capture_all_logs() as logs:
                    result = self.authenticate(SENTINEL_PASSWORD)
                    steps = directory.diagnose()
                self.assertNotIn(SENTINEL_PASSWORD, repr(result) + str(result.__dict__) + logs.text())
                self.assertNotIn(SENTINEL_PASSWORD, repr(steps))

    def test_error_report_hides_every_variable_of_this_module(self):
        """Un rapport d'erreur 500 (ExceptionReporter) n'affiche aucune variable des fonctions du module."""
        self.fake.failures = {"agent_bind": _Escape()}
        try:
            self.authenticate(SENTINEL_PASSWORD)
        except _Escape:
            exc_type, exc_value, traceback = sys.exc_info()
        else:
            self.fail("l'interruption aurait dû traverser authenticate")
        reporter = ExceptionReporter(None, exc_type, exc_value, traceback)
        # Cadres de ce module et des enveloppes @sensitive_variables de Django (pas ceux du faux annuaire, qui
        # imite la bibliothèque, ni ceux de ce test).
        frames = [
            frame
            for frame in reporter.get_traceback_frames()
            if frame["filename"].endswith(("accounts/directory.py", "django/views/decorators/debug.py"))
        ]
        functions = {frame["function"] for frame in frames}
        self.assertTrue({"authenticate", "_authenticate", "sensitive_variables_wrapper"} <= functions, functions)
        for frame in frames:
            with self.subTest(function=frame["function"]):
                for name, value in frame["vars"]:
                    self.assertNotIn(SENTINEL_PASSWORD, str(value), name)
                    self.assertNotIn(TEST_SERVICE_PASSWORD, str(value), name)
                    self.assertNotIn(SENTINEL_PASSWORD.encode().decode("latin-1"), repr(value), name)

    def test_module_never_logs_and_never_touches_the_database(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, ("print", "repr", "breakpoint"))
        forbidden = ("logging", "django.db", "core.models", "core.security", "accounts.authentication", "pyasn1")
        for name in imported:
            self.assertFalse(name.startswith(forbidden), name)
        # Réglages dangereux de la bibliothèque (le texte des commentaires et docstrings est ignoré).
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword):
                self.assertNotIn(node.arg, ("valid_names", "version"))
                if node.arg in ("auto_bind", "auto_referrals"):
                    self.assertIs(node.value.value, False)
            names = []
            if isinstance(node, ast.Attribute):
                names.append(node.attr)
            elif isinstance(node, ast.Name):
                names.append(node.id)
            for name in names:
                self.assertNotIn(name, ("CERT_NONE", "CERT_OPTIONAL", "MOCK_SYNC", "MOCK_ASYNC", "ASYNC", "REUSABLE"))
                self.assertFalse(name.startswith("set_library_log"), name)
            if isinstance(node, ast.JoinedStr):
                for value in node.values:
                    if isinstance(value, ast.FormattedValue):
                        self.assertNotEqual(value.conversion, ord("r"))

    def test_ldap3_imported_only_inside_functions(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names] + [getattr(node, "module", None) or ""]
                self.assertFalse(any(name.startswith(("ldap3", "pyasn1")) for name in names), names)


class LibraryPitfallTests(LdapSimpleTestCase):
    def test_p1_sentinel_saslprep_of_ldap3(self):
        """Échoue bruyamment si une future version de ldap3 change la préparation des mots de passe."""
        directory._ldap3()
        from ldap3.protocol.sasl.sasl import validate_simple_password

        self.assertEqual(validate_simple_password(b"Mot2\xc2\xb2passe"), b"Mot2\xc2\xb2passe")
        self.assertEqual(validate_simple_password("Mot2²passe"), b"Mot22passe")

    def test_p18_library_log_is_off_after_import(self):
        directory._ldap3()
        from ldap3.utils.log import OFF, get_library_log_detail_level

        self.assertEqual(get_library_log_detail_level(), OFF)

    def test_p18_active_library_log_closes_the_function(self):
        fake = FakeDirectory()
        fake.add_entry("Camille Durand")
        with fake_ldap(fake), mock.patch("ldap3.utils.log.get_library_log_detail_level", return_value=10):
            results = [
                directory.authenticate(fake.entries[0].external_id(), AGENT_PASSWORD),
                directory.lookup(fake.entries[0].mail),
                directory.find_entry(fake.entries[0].external_id()),
            ]
        for result in results:
            self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "config"))
        self.assertEqual(fake.calls, [])

    def test_missing_library_closes_the_function(self):
        # Bibliothèque absente (installation incomplète) : fonction fermée, jamais d'erreur 500.
        fake = FakeDirectory()
        fake.add_entry("Camille Durand")
        addresses = [(2, 1, 6, "", ("192.0.2.10", 636))]
        with (
            mock.patch.object(directory, "_library", None),
            mock.patch.dict(sys.modules, {"ldap3": None}),
            mock.patch.object(directory, "_resolve", return_value=addresses),
        ):
            results = [
                directory.authenticate(fake.entries[0].external_id(), AGENT_PASSWORD),
                directory.lookup(fake.entries[0].mail),
                directory.find_entry(fake.entries[0].external_id()),
            ]
            steps = directory.diagnose()
        for result in results:
            self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "config"))
        self.assertEqual((steps[-1].name, steps[-1].level), ("transport", "error"))

    def test_p14_import_works_even_when_deprecation_warnings_are_errors(self):
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "from accounts import directory; ldap3 = directory._ldap3(); print(ldap3.__version__)"
        )
        completed = subprocess.run(  # noqa: S603 (interpréteur courant, arguments fixes)
            [sys.executable, "-I", "-W", "error::DeprecationWarning", "-c", code, str(REPO_ROOT)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        self.assertEqual(completed.stdout.strip(), "2.9.1")

    def test_p14_pinned_versions(self):
        from importlib.metadata import version

        self.assertEqual(version("ldap3"), "2.9.1")
        major, minor, patch = (int(part) for part in version("pyasn1").split(".")[:3])
        self.assertTrue((0, 6, 4) <= (major, minor, patch) < (0, 7, 0))

    def test_disabled_function_never_imports_ldap3(self):
        """D2 : sans RESCO_LDAP_URI, aucune fonction du module ne charge ldap3 ni pyasn1 (sous-processus)."""
        code = (
            "import os, sys, django;"
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resco.settings'); django.setup();"
            "from accounts import directory; from accounts.apps import check_ldap_configuration;"
            "r = [directory.authenticate('entryUUID:4a99bca2-5d87-1041-9680-1318d26c2045', 'x'),"
            " directory.lookup('a@b.test'), directory.find_entry('x')];"
            "assert all(item.status == 'misconfigured' for item in r), r;"
            "assert directory.config_problems() == [] and check_ldap_configuration() == [];"
            "directory.lock_policy(); steps = directory.diagnose(); assert steps[0].level == 'info', steps;"
            "print(sorted(name for name in sys.modules if name.split('.')[0] in ('ldap3', 'pyasn1')))"
        )
        environment = {key: value for key, value in os.environ.items() if not key.startswith("RESCO_LDAP_")}
        environment["RESCO_ENV"] = "test"
        completed = subprocess.run(  # noqa: S603 (interpréteur courant, arguments fixes)
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            cwd=REPO_ROOT,
            env=environment,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-3000:])
        self.assertEqual(completed.stdout.strip().splitlines()[-1], "[]")


# ---------------------------------------------------------------------------
# Diagnostic (base de ldap_check)
# ---------------------------------------------------------------------------


class DiagnoseTests(FakeDirectoryTestCase):
    def levels(self, steps):
        return [(step.name, step.level) for step in steps]

    def test_disabled(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            steps = directory.diagnose()
        self.assertEqual(self.levels(steps), [("configuration", "info")])
        self.assertNoNetwork()

    def test_all_good(self):
        steps = directory.diagnose()
        self.assertEqual(
            self.levels(steps),
            [
                ("configuration", "ok"),
                ("autorite", "ok"),
                ("resolution", "ok"),
                ("transport", "ok"),
                ("compte_service", "ok"),
                ("recherche", "ok"),
                ("recette", "ok"),
            ],
        )
        self.assertIn("3 mot(s) de passe refusé(s), pendant 35 minutes", steps[0].message)
        self.assertIn(TEST_HOST, steps[3].message)
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertAllClosed()

    def test_configuration_problems_stop_everything(self):
        with ldap_settings(RESCO_LDAP_BASE_DN="", RESCO_LDAP_AD_LOCKOUT_THRESHOLD=""):
            steps = directory.diagnose()
        self.assertEqual(self.levels(steps), [("configuration", "error"), ("configuration", "error")])
        self.assertNoNetwork()

    def test_threshold_three_warns(self):
        with ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD="3"):
            steps = directory.diagnose()
        self.assertIn(("configuration", "warning"), self.levels(steps))

    def test_filter_without_group_warns(self):
        with ldap_settings(RESCO_LDAP_USER_FILTER=""):
            steps = directory.diagnose()
        self.assertEqual(steps[-1].name, "recette")
        self.assertEqual(steps[-1].level, "warning")

    def test_authority_close_to_expiry(self):
        expiry = ssl.cert_time_to_seconds("Sep 22 08:43:08 2126 GMT")
        with mock.patch.object(directory, "_wall_clock", return_value=expiry - 10 * 86400):
            steps = directory.diagnose()
        self.assertIn(("autorite", "warning"), self.levels(steps))
        self.assertIn(("transport", "warning"), self.levels(steps))  # le certificat du contrôleur aussi
        with mock.patch.object(directory, "_wall_clock", return_value=expiry + 86400):
            self.assertIn(("autorite", "error"), self.levels(directory.diagnose()))

    def test_resolution(self):
        self.fake.addresses = []
        steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("resolution", "error"))
        self.assertNoNetwork()
        self.fake.addresses = [f"192.0.2.{number}" for number in range(4)]
        self.assertIn(("resolution", "warning"), self.levels(directory.diagnose()))
        self.fake.addresses = ["192.0.2.10"]
        self.fake.resolution_delay = 0.3  # plus de 200 ms : conseiller /etc/hosts
        steps = directory.diagnose()
        self.assertIn(("resolution", "warning"), self.levels(steps))
        self.assertIn("/etc/hosts", steps[2].message)
        self.assertEqual(self.fake.resolutions[-1], (TEST_HOST, 636))

    def test_transport_failure_is_translated(self):
        self.fake.peer_certificate = {
            "subject": ((("commonName", TEST_HOST),),),
            "notAfter": "Sep 22 08:43:08 2126 GMT",
        }
        steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("transport", "error"))
        self.assertIn("SAN", steps[-1].message)
        self.assertEqual(self.fake.binds(), [])

    def test_service_account_refused(self):
        self.fake.codes = {"service_bind": 49}
        steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("compte_service", "error"))
        self.assertIn("mot de passe changé", steps[-1].message)

    def test_test_search_failures(self):
        cases = {32: "base introuvable", 50: "droits de lecture", 10: "référence", 80: "inattendu"}
        for code, text in cases.items():
            with self.subTest(code=code):
                self.fake.codes = {"search": code}
                steps = directory.diagnose()
                self.assertEqual((steps[-1].name, steps[-1].level), ("recherche", "error"))
                self.assertIn(text, steps[-1].message)
        self.fake.codes = {}
        with ldap_settings(RESCO_LDAP_USER_FILTER="(&(objectClass=person)(!(objectClass=computer)(cn=x)))"):
            steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("recherche", "error"))
        self.assertIn("filtre refusé", steps[-1].message)

    def test_test_search_uses_the_real_filter(self):
        directory.diagnose()
        search = self.fake.searches()[0]
        self.assertEqual((search["filter"], search["size_limit"], search["attributes"]), (TEST_USER_FILTER, 1, ["1.1"]))

    def test_email_and_password(self):
        steps = directory.diagnose(address=self.entry.mail, password=AGENT_PASSWORD)
        email, check = steps[-2], steps[-1]
        self.assertEqual((email.name, email.level, email.result.status), ("email", "ok", directory.FOUND))
        self.assertIn("Camille Durand", email.message)
        self.assertNotIn(self.external_id, email.message)  # 8 premiers caractères seulement
        self.assertEqual((check.name, check.level, check.result.status), ("mot_de_passe", "ok", directory.OK))
        self.assertEqual(len(self.fake.agent_binds()), 1)

    def test_email_problems(self):
        steps = directory.diagnose(address="personne@resco.test", password=AGENT_PASSWORD)
        self.assertEqual((steps[-1].name, steps[-1].level), ("email", "warning"))
        self.assertEqual(self.fake.agent_binds(), [])
        steps = directory.diagnose(address=self.entry.mail, password="mauvais")
        self.assertEqual(
            (steps[-1].name, steps[-1].level, steps[-1].result.detail), ("mot_de_passe", "error", "password")
        )

    def test_accounts_review(self):
        missing = f"objectGUID:{uuid.uuid4()}"
        steps = directory.diagnose(accounts=[self.external_id, missing, "invalide"])
        accounts = [step for step in steps if step.name == "compte"]
        self.assertEqual(
            [(step.subject, step.level) for step in accounts],
            [(self.external_id, "ok"), (missing, "warning"), ("invalide", "error")],
        )
        self.assertNotIn(missing, repr(accounts))
        self.assertEqual(self.fake.agent_binds(), [])

    def test_diagnose_resets_the_breaker_and_never_raises(self):
        directory._trip(directory.BREAKER_SERVICE_SECONDS)
        self.assertEqual(self.levels(directory.diagnose())[-1], ("recette", "ok"))
        with mock.patch.object(directory, "_authority_step", side_effect=RuntimeError(SENTINEL_PASSWORD)):
            steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("erreur", "error"))
        self.assertNotIn(SENTINEL_PASSWORD, repr(steps))


class WhitelistTests(LdapSimpleTestCase):
    def test_known_details(self):
        for value in (
            "",
            "tls_expired",
            "dns",
            "ad_locked",
            "password",
            "config",
            "search_32",
            "agent_bind_other",
            "bind_49",
            "reread_0",
        ):
            self.assertTrue(directory.is_known_detail(value), value)
        for value in (
            "search_",
            "search_12345",
            "Invalid credentials",
            "CN=x",
            "tls",
            "bind_49 ",
            "AcceptSecurityContext",
        ):
            self.assertFalse(directory.is_known_detail(value), value)

    def test_every_detail_is_explained_for_ldap_check(self):
        for value in (
            directory.TLS_CAUSES + directory.NETWORK_CAUSES + directory.AD_CATEGORIES + directory.CONFIG_CAUSES
        ):
            self.assertIn(value, directory.CAUSE_ADVICE)
        for value in ("bind_49", "bind_51", "search_80", "agent_bind_51", "reread_50"):
            self.assertNotEqual(directory._advice(value), "refus de l'annuaire.", value)

    def test_public_contract(self):
        """Contrat 20.1 : noms, champs et statuts attendus par les autres tâches."""
        fields = [name for name in directory.DirectoryResult.__dataclass_fields__]
        self.assertEqual(fields, ["status", "external_id", "display_name", "counts_as_failure", "detail"])
        result = directory.DirectoryResult("ok")
        self.assertEqual(
            (result.external_id, result.display_name, result.counts_as_failure, result.detail), ("", "", False, "")
        )
        with self.assertRaises(AttributeError):
            result.status = "found"  # immuable
        self.assertEqual(
            set(directory.STATUSES),
            {
                "ok",
                "found",
                "bad_credentials",
                "not_found",
                "ambiguous",
                "identity_mismatch",
                "unavailable",
                "service_rejected",
                "misconfigured",
            },
        )
        for name in (
            "is_enabled",
            "config_problems",
            "lock_policy",
            "lookup",
            "find_entry",
            "authenticate",
            "diagnose",
            "reset_state",
        ):
            self.assertTrue(callable(getattr(directory, name)), name)
        self.assertEqual(
            (
                directory.TIMEOUT,
                directory.ATTEMPT_BUDGET_SECONDS,
                directory.BREAKER_NETWORK_SECONDS,
                directory.BREAKER_SERVICE_SECONDS,
            ),
            (3, 10, 30, 3600),
        )
        self.assertEqual((directory.ID_SEARCH_SIZE_LIMIT, directory.LOOKUP_SIZE_LIMIT), (2, 3))


class HelpersTests(LdapTestCase):
    """Les outils fournis aux autres tâches (T5 à T9) produisent des comptes valides pour la base."""

    def test_make_ldap_agent(self):
        agent = make_ldap_agent()
        agent.refresh_from_db()
        self.assertEqual(agent.auth_source, StaffUser.AuthSource.LDAP)
        self.assertIsNotNone(directory._parse_external_id(agent.external_id))
        self.assertFalse(agent.has_usable_password())
        self.assertTrue(agent.has_mfa)
        self.assertFalse(agent.is_invited)
        pending = make_ldap_agent(with_mfa=False, external_id=f"entryUUID:{uuid.uuid4()}")
        self.assertTrue(pending.is_invited)
        self.assertTrue(directory.is_enabled())  # réglages LDAP valides par défaut dans LdapTestCase


@override_settings(RESCO_LDAP_URI="")
class DisabledByDefaultTests(LdapSimpleTestCase):
    ldap_enabled = False

    def test_nothing_happens(self):
        self.assertFalse(directory.is_enabled())
        self.assertEqual(directory.config_problems(), [])
        self.assertEqual(directory.authenticate("x", "y").status, directory.MISCONFIGURED)
