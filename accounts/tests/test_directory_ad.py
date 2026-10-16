"""Particularités d'Active Directory, simulées par le faux annuaire (section 15.3 de la conception).

OpenLDAP (le banc) n'est pas Active Directory : sous-codes des refus, objectGUID binaire « little-endian »,
DN avec virgule échappée, références, compte de service accepté mais recherche refusée, latence.
Référence : docs/cadrage/05-connexion-annuaire.md, sections 7, 8.3, 12.2, 15.3 et annexe B.
"""

import uuid
from unittest import mock

from accounts import directory
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    TEST_BASE_DN,
    TEST_HOST,
    TEST_USER_FILTER,
    FakeDirectory,
    FakeDirectoryTestCase,
    FakeEntry,
    ad_bind_message,
    ldap_settings,
)

# objectGUID réel du banc (entrée cdurand) : octets tels que renvoyés par l'annuaire, et le même identifiant
# tel que l'affichent les outils Windows ({F31915D1-DA0D-3AA4-053A-C3D828CD4FE3}).
AD_GUID_BYTES = b"\xd1\x15\x19\xf3\r\xda\xa4:\x05:\xc3\xd8(\xcdO\xe3"
AD_GUID_TEXT = "f31915d1-da0d-3aa4-053a-c3d828cd4fe3"

# Sous-codes d'un refus 49 et catégorie attendue dans le journal (annexe B).
SUBCODES = {
    "525": "password",
    "52e": "password",
    "52f": "ad_other",
    "530": "ad_logon_hours",
    "531": "ad_workstation",
    "532": "ad_expired",
    "533": "ad_disabled",
    "701": "ad_expired",
    "773": "ad_must_change",
    "775": "ad_locked",
}


class AdSubcodeTests(FakeDirectoryTestCase):
    def assertNeverShown(self, result, subcode):
        text = repr(result) + result.detail
        for fragment in (subcode, "80090308", "AcceptSecurityContext", "DSID", "LdapErr"):
            self.assertNotIn(fragment, text)

    def test_wrong_password_subcodes(self):
        for subcode, category in SUBCODES.items():
            with self.subTest(subcode=subcode):
                self.entry.wrong_password_subcode = subcode
                result = self.authenticate("mauvais-mot-de-passe")
                self.assertEqual((result.status, result.detail), (directory.BAD_CREDENTIALS, category))
                self.assertTrue(result.counts_as_failure)  # v1 : tout code 49 compte (8.3)
                self.assertNeverShown(result, subcode)

    def test_refused_even_with_the_right_password(self):
        # Selon les bases de connaissance, ces sous-codes ne viennent qu'avec un mot de passe JUSTE (ou sans
        # le considérer, pour 775) : ils restent des refus comptés, jamais un succès, jamais affichés.
        for subcode in ("530", "531", "532", "533", "701", "773", "775"):
            with self.subTest(subcode=subcode):
                self.entry.refuse_subcode = subcode
                result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.BAD_CREDENTIALS, SUBCODES[subcode]))
                self.assertTrue(result.counts_as_failure)
                self.assertNeverShown(result, subcode)

    def test_unknown_or_missing_subcode(self):
        cases = {
            ad_bind_message("568"): "ad_other",
            ad_bind_message("52E"): "password",
            "": "password",  # OpenLDAP : 49 sans détail
            "Invalid credentials": "password",
            "AcceptSecurityContext error, data zz": "password",
        }
        for message, category in cases.items():
            with self.subTest(message=message):
                self.fake.codes = {"agent_bind": 49}
                self.fake.agent_bind_message = message
                result = self.authenticate()
                self.assertEqual((result.status, result.detail), (directory.BAD_CREDENTIALS, category))

    def test_entry_deleted_between_search_and_bind_answers_52e(self):
        # AD répond 52e aussi pour un compte inconnu : refus compté (le mot de passe est parti).
        ghost = FakeEntry(dn=f"CN=Fantome,{TEST_BASE_DN}", object_guid=self.entry.object_guid)
        with mock.patch.object(
            FakeDirectory,
            "service_search",
            lambda fake, search_filter, attributes, size_limit: (0, [(ghost, ghost.raw(attributes))]),
        ):
            result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.BAD_CREDENTIALS, "password"))
        self.assertTrue(result.counts_as_failure)
        self.assertEqual(self.fake.agent_binds(), [(ghost.dn, AGENT_PASSWORD.encode())])


class ObjectGuidTests(FakeDirectoryTestCase):
    def setUp(self):
        super().setUp()
        self.ad_entry = self.fake.add_entry("Agent AD", object_guid=AD_GUID_BYTES, mail="agent.ad@resco.test")

    def test_binary_guid_read_little_endian(self):
        result = directory.lookup("agent.ad@resco.test")
        self.assertEqual((result.status, result.external_id), (directory.FOUND, f"objectGUID:{AD_GUID_TEXT}"))

    def test_search_by_guid_sends_the_original_bytes(self):
        result = self.authenticate(external_id=f"objectGUID:{AD_GUID_TEXT}")
        self.assertEqual(result.status, directory.OK)
        self.assertEqual(result.external_id, f"objectGUID:{AD_GUID_TEXT}")
        escaped = "\\d1\\15\\19\\f3\\0d\\da\\a4\\3a\\05\\3a\\c3\\d8\\28\\cd\\4f\\e3"
        self.assertEqual(self.fake.searches()[0]["filter"], f"(&{TEST_USER_FILTER}(objectGUID={escaped}))")

    def test_big_endian_reading_would_not_match(self):
        wrong = str(uuid.UUID(bytes=AD_GUID_BYTES))  # erreur classique : octets lus dans l'ordre « réseau »
        self.assertNotEqual(wrong, AD_GUID_TEXT)
        self.assertEqual(self.authenticate(external_id=f"objectGUID:{wrong}").status, directory.NOT_FOUND)
        self.assertEqual(self.fake.agent_binds(), [])

    def test_special_bytes_are_always_escaped(self):
        # NUL, « * », « ( », « ) », « \ » dans les octets du GUID : jamais en clair dans le filtre.
        raw = b"\x00\x2a\x28\x29\x5c" + bytes(range(11))
        entry = self.fake.add_entry("Octets Speciaux", object_guid=raw)
        external_id = f"objectGUID:{uuid.UUID(bytes_le=raw)}"
        self.assertEqual(self.authenticate(external_id=external_id).status, directory.OK)
        value = self.fake.searches()[0]["filter"][len(TEST_USER_FILTER) + 2 :]
        self.assertTrue(value.startswith("(objectGUID=\\00\\2a\\28\\29\\5c"), value)
        self.assertNotIn("\x00", value)
        self.assertEqual(self.fake.agent_binds(), [(entry.dn, AGENT_PASSWORD.encode())])

    def test_guid_of_wrong_length_is_never_an_identifier(self):
        self.ad_entry.object_guid = AD_GUID_BYTES[:15]
        result = directory.lookup("agent.ad@resco.test")
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "no_identifier"))


class DistinguishedNameTests(FakeDirectoryTestCase):
    def test_dn_with_escaped_characters_is_used_byte_for_byte(self):
        for dn in (
            "CN=Durand\\, Camille,OU=Agents,DC=resco,DC=test",
            "CN=Lefèvre\\2C Élodie,OU=Agents,DC=resco,DC=test",
            "CN=O'Brien\\+Test\\#1,OU=Agents,DC=resco,DC=test",
            "CN=\\ Espace Initial,OU=Agents,DC=resco,DC=test",
        ):
            with self.subTest(dn=dn):
                self.fake.calls.clear()
                self.entry.dn = dn
                self.assertEqual(self.authenticate().status, directory.OK)
                self.assertEqual(self.fake.agent_binds(), [(dn, AGENT_PASSWORD.encode())])
                reread = self.fake.searches()[-1]
                self.assertEqual((reread["base"], reread["scope"], reread["filter"]), (dn, "BASE", "(objectClass=*)"))


class ReferenceTests(FakeDirectoryTestCase):
    def test_result_references_are_ignored_and_never_followed(self):
        self.fake.references = True
        self.assertEqual(self.authenticate().status, directory.OK)
        self.assertEqual(directory.lookup(self.entry.mail).status, directory.FOUND)
        self.assertEqual({server["host"] for server in self.fake.server_calls}, {TEST_HOST})

    def test_references_do_not_count_as_entries(self):
        self.fake.references = True
        self.assertEqual(self.authenticate(external_id=f"objectGUID:{uuid.uuid4()}").status, directory.NOT_FOUND)
        self.assertEqual(directory.lookup("personne@resco.test").status, directory.NOT_FOUND)

    def test_referral_result_is_a_misconfiguration(self):
        self.fake.codes = {"search": 10}
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.MISCONFIGURED, "search_10"))
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertEqual({server["host"] for server in self.fake.server_calls}, {TEST_HOST})


class ServiceSearchRefusedTests(FakeDirectoryTestCase):
    def test_service_bind_accepted_but_search_refused(self):
        for code in (50, 53):
            with self.subTest(code=code):
                directory.reset_state()
                self.fake.calls.clear()
                self.fake.codes = {"search": code}
                for result in (
                    self.authenticate(),
                    directory.lookup(self.entry.mail),
                    directory.find_entry(self.external_id),
                ):
                    self.assertEqual((result.status, result.detail), (directory.SERVICE_REJECTED, f"search_{code}"))
                    self.assertFalse(result.counts_as_failure)
                self.assertEqual(self.fake.agent_binds(), [])
                self.assertAllClosed()


class LatencyTests(FakeDirectoryTestCase):
    def elapsed(self):
        return self.fake.now - 1000.0

    def test_slow_controllers_within_the_budget(self):
        for latency in (0.08, 0.4):
            with self.subTest(latency=latency):
                directory.reset_state()
                self.fake.now = 1000.0
                self.fake.latency = latency
                self.assertEqual(self.authenticate().status, directory.OK)
                self.assertLess(self.elapsed(), directory.ATTEMPT_BUDGET_SECONDS)

    def test_one_dead_address_and_400_ms_still_succeeds(self):
        self.fake.latency = 0.4
        self.fake.dead_addresses = 1  # chaque ouverture essaie d'abord une adresse morte (3 s)
        self.assertEqual(self.authenticate().status, directory.OK)
        self.assertLess(self.elapsed(), directory.ATTEMPT_BUDGET_SECONDS)

    def test_worst_case_of_section_12_2_is_bounded(self):
        # Deux adresses mortes à chaque ouverture : l'ouverture de l'agent épuise le budget, rien n'est envoyé.
        self.fake.dead_addresses = 2
        result = self.authenticate()
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "timeout"))
        self.assertFalse(result.counts_as_failure)
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertLessEqual(self.elapsed(), 15)
        timeouts = [server["connect_timeout"] for server in self.fake.server_calls]
        self.assertEqual(timeouts[0], 3)
        self.assertLessEqual(timeouts[1], 3)


class AdConfigurationTests(FakeDirectoryTestCase):
    def test_ad_filter_example_is_used_verbatim(self):
        self.assertEqual(directory.config_problems(), [])
        self.authenticate()
        self.assertTrue(self.fake.searches()[0]["filter"].startswith("(&" + TEST_USER_FILTER + "(objectGUID="))

    def test_group_name_with_escaped_parentheses(self):
        group_filter = "(&(objectClass=user)(memberOf=CN=RESCO \\28Musique\\29,OU=Groupes,DC=resco,DC=test))"
        with ldap_settings(RESCO_LDAP_USER_FILTER=group_filter):
            self.assertEqual(directory.config_problems(), [])
            self.assertEqual(self.authenticate().status, directory.OK)

    def test_user_principal_name_differs_from_mail(self):
        self.entry.upn = "cdurand@resco.local"
        with ldap_settings(RESCO_LDAP_LOGIN_ATTRIBUTE="userPrincipalName"):
            self.assertEqual(directory.lookup("cdurand@resco.local").status, directory.FOUND)
            self.assertEqual(directory.lookup(self.entry.mail).status, directory.NOT_FOUND)

    def test_lockout_policy_with_usual_ad_values(self):
        # Seuil 5, fenêtre 30 min : 3 essais, verrou de 35 minutes (exemple de la section 8.3).
        self.assertEqual(directory.lock_policy(), (3, 35))
