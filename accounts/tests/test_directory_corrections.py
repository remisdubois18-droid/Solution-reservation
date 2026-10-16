"""Module annuaire (accounts.directory) : non-régression des corrections de la revue « exploitation réelle ».

- BoundedResolutionTests : la résolution DNS du nom du contrôleur est faite par l'application, en temps borné
  (min(TIMEOUT, reste du budget)), AVANT que ldap3 ne la fasse sans limite (jusqu'à 4 appels à getaddrinfo par
  ouverture : 8 à 24 s avec un DNS muet, pendant lesquelles un processus gunicorn qui sert aussi le public est
  bloqué). Le refus « dns » est rapide, ne compte jamais comme un échec et ouvre le disjoncteur de 30 s.
- ZeroEntryFilterTests : une recherche d'essai qui ne retient AUCUNE entrée (groupe d'admission renommé, faute dans
  son DN, base vide, filtre « (=x) » que la bibliothèque laisse partir) est un ÉCHEC de ldap_check (code 1, minuteur
  quotidien en échec), et non « base trouvée, filtre accepté » : sinon tous les agents seraient refusés sans alerte.
- GroupedSocketErrorTests : nom à deux adresses IPv4 (D15) : ldap3 regroupe les échecs de chaque adresse dans un
  seul LDAPSocketOpenError ; la cause TLS (certificat expiré, autre autorité…) doit rester visible, quel que soit
  l'ordre des adresses, au lieu d'un « network » qui enverrait l'exploitant vers l'équipe réseau.
"""

import ssl
import threading
import time
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from accounts import directory
from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import AGENT_PASSWORD, FakeDirectory, FakeDirectoryTestCase, LdapTestMixin, fake_ldap
from accounts.tests.test_directory_banc import AGENTS_GROUP_DN, BancMixin
from core.models import StaffUser


class BoundedResolutionTests(FakeDirectoryTestCase):
    def setUp(self):
        super().setUp()
        self.released = threading.Event()
        self.addCleanup(self.released.set)  # le fil abandonné se termine à la fin du test
        self.enterContext(mock.patch.object(directory, "TIMEOUT", 0.2))

    def mute_dns(self):
        """DNS muet : la résolution ne répond pas avant la fin du test."""

        def stuck(host, port):
            self.released.wait(timeout=30)
            raise OSError("délai de résolution dépassé (simulation)")

        return mock.patch.object(directory, "_resolve", stuck)

    def test_dns_muet_refus_rapide_sans_aucun_echange(self):
        calls = {
            "authenticate": lambda: directory.authenticate(self.external_id, AGENT_PASSWORD),
            "lookup": lambda: directory.lookup(self.entry.mail),
            "find_entry": lambda: directory.find_entry(self.external_id),
        }
        for name, call in calls.items():
            with self.subTest(name), self.mute_dns():
                directory.reset_state()
                started = time.monotonic()
                result = call()
                self.assertLess(time.monotonic() - started, 1.5)
                self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "dns"))
                self.assertFalse(result.counts_as_failure)
                self.assertNoNetwork()  # aucune connexion créée, aucun mot de passe parti
                # Disjoncteur de 30 s : la tentative suivante ne relance pas de résolution.
                self.assertEqual(call().detail, "breaker")

    def test_dns_tombe_entre_les_deux_connexions(self):
        answers = iter([True, False])

        def flaky(host, port):
            if next(answers, False):
                return self.fake.resolve(host, port)
            self.released.wait(timeout=30)
            raise OSError("délai de résolution dépassé (simulation)")

        with mock.patch.object(directory, "_resolve", flaky):
            result = directory.authenticate(self.external_id, AGENT_PASSWORD)
        self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "dns"))
        self.assertFalse(result.counts_as_failure)  # le mot de passe de l'agent n'est jamais parti
        self.assertEqual(self.fake.agent_binds(), [])

    def test_resolution_normale_chemin_inchange(self):
        result = directory.authenticate(self.external_id, AGENT_PASSWORD)
        self.assertEqual(result.status, directory.OK)
        # Une résolution bornée avant chaque connexion (compte de service, puis agent).
        self.assertEqual(self.fake.resolutions, [(self.fake.host, 636), (self.fake.host, 636)])
        self.assertEqual(directory.lookup(self.entry.mail).status, directory.FOUND)


class ZeroEntryFilterTests(FakeDirectoryTestCase):
    def test_aucune_entree_retenue_echec_de_la_recherche_d_essai(self):
        self.entry.in_filter = False  # groupe d'admission renommé : plus personne ne satisfait le filtre
        steps = directory.diagnose()
        last = steps[-1]
        self.assertEqual((last.name, last.level), ("recherche", directory.STEP_ERROR))
        self.assertIn("AUCUNE entrée", last.message)
        self.assertIn("tous les agents", last.message)
        self.assertNotIn("recette", [step.name for step in steps])  # le diagnostic s'arrête là

    def test_une_entree_retenue_recherche_reussie(self):
        steps = directory.diagnose()
        search = next(step for step in steps if step.name == "recherche")
        self.assertEqual(search.level, directory.STEP_OK)


class ZeroEntryCommandTests(LdapTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        for _ in range(2):  # deux comptes de secours : aucun autre avertissement
            make_agent(role=StaffUser.Role.ADMIN)

    def run_check(self, fake):
        out = StringIO()
        with fake_ldap(fake), self.assertRaises(SystemExit) as stopped:
            call_command("ldap_check", "--silencieux", stdout=out)
        return stopped.exception.code, out.getvalue()

    def test_ldap_check_code_1(self):
        fake = FakeDirectory()
        fake.add_entry("Camille Durand", in_filter=False)
        code, output = self.run_check(fake)
        self.assertEqual(code, 1)
        self.assertIn("AUCUNE entrée", output)


class ZeroEntryBancTests(BancMixin, TestCase):
    """Sur le banc OpenLDAP réel : faute de frappe dans le nom du groupe d'admission."""

    def test_groupe_d_admission_mal_ecrit(self):
        wrong_group = AGENTS_GROUP_DN.replace("resco-agents", "resco-agent")
        with self.banc.settings(RESCO_LDAP_USER_FILTER=f"(&(objectClass=person)(memberOf={wrong_group}))"):
            steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("recherche", directory.STEP_ERROR))

    def test_filtre_mal_forme_que_la_bibliotheque_laisse_partir(self):
        with self.banc.settings(RESCO_LDAP_USER_FILTER="(&(objectClass=person)(=x))"):
            steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("recherche", directory.STEP_ERROR))


class GroupedSocketErrorTests(FakeDirectoryTestCase):
    @staticmethod
    def attempt_error(error):
        """Une entrée de l'historique de ldap3 : classe fusionnée « LDAPSocketOpenError + erreur d'origine »."""
        from ldap3.core import exceptions

        return type("LDAPSocketOpenError", (exceptions.LDAPSocketOpenError, type(error)), {})(str(error))

    def grouped(self, *errors):
        from ldap3.core import exceptions

        history = [(self.attempt_error(error), (f"127.0.0.{index + 1}", 636)) for index, error in enumerate(errors)]
        return exceptions.LDAPSocketOpenError("unable to open socket", history)

    def cause(self, error):
        directory.reset_state()
        self.fake.failures = {"open": error}
        result = directory.authenticate(self.external_id, AGENT_PASSWORD)
        self.assertEqual(result.status, directory.UNAVAILABLE)
        self.assertFalse(result.counts_as_failure)
        return result.detail

    def test_deux_adresses_certificat_expire(self):
        expired = ssl.SSLCertVerificationError("certificate verify failed: certificate has expired (_ssl.c:1032)")
        self.assertEqual(self.cause(self.grouped(expired, expired)), "tls_expired")

    def test_deux_adresses_autre_autorite(self):
        unknown = ssl.SSLCertVerificationError("certificate verify failed: unable to get local issuer certificate")
        self.assertEqual(self.cause(self.grouped(unknown, unknown)), "tls_unknown_ca")

    def test_la_cause_tls_l_emporte_quel_que_soit_l_ordre(self):
        expired = ssl.SSLCertVerificationError("certificate verify failed: certificate has expired")
        refused = ConnectionRefusedError("connexion refusée")
        self.assertEqual(self.cause(self.grouped(refused, expired)), "tls_expired")
        self.assertEqual(self.cause(self.grouped(expired, refused)), "tls_expired")

    def test_pannes_reseau_seules(self):
        self.assertEqual(self.cause(self.grouped(TimeoutError(), TimeoutError())), "timeout")
        self.assertEqual(self.cause(self.grouped(ConnectionRefusedError(), ConnectionRefusedError())), "network")

    def test_historique_vide_ou_mal_forme(self):
        from ldap3.core import exceptions

        for error in (
            exceptions.LDAPSocketOpenError("unable to open socket", []),
            exceptions.LDAPSocketOpenError("unable to open socket", ["pas un tuple"]),
            exceptions.LDAPSocketOpenError("unable to open socket", "pas une liste"),
        ):
            with self.subTest(error=repr(error)):
                self.assertEqual(self.cause(error), "network")

    def test_ldap_check_explique_le_certificat(self):
        expired = ssl.SSLCertVerificationError("certificate verify failed: certificate has expired")
        self.fake.failures = {"open": self.grouped(expired, ConnectionRefusedError())}
        steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("transport", directory.STEP_ERROR))
        self.assertIn("expiré", steps[-1].message)
