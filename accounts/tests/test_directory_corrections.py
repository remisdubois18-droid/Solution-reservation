"""Module annuaire (accounts.directory) : non-régression des corrections de la revue « exploitation réelle ».

- BoundedResolutionTests : la résolution DNS du nom du contrôleur est faite par l'application, en temps borné
  (min(TIMEOUT, reste du budget)), AVANT que ldap3 ne la fasse sans limite (jusqu'à 4 appels à getaddrinfo par
  ouverture : 8 à 48 s avec un DNS muet, pendant lesquelles un processus gunicorn qui sert aussi le public est
  bloqué). Le refus « dns » est rapide, ne compte jamais comme un échec et ouvre le disjoncteur de 30 s ; un seul
  fil de résolution à la fois par processus.
- ZeroEntryFilterTests : une recherche d'essai qui ne retient AUCUNE entrée (groupe d'admission renommé, faute dans
  son DN, base vide, filtre « (=x) » que la bibliothèque laisse partir) est un ÉCHEC de ldap_check (code 1, minuteur
  quotidien en échec), et non « base trouvée, filtre accepté » : sinon tous les agents seraient refusés sans alerte.
  ZeroEntryBancTests le vérifie sur le vrai serveur ; CiBancListTests vérifie que la tâche CI « banc-ldap » lance bien
  chaque classe du banc (sinon elle ne tournerait nulle part en intégration continue).
- GroupedSocketErrorTests : nom à deux adresses IPv4 (D15) : ldap3 regroupe les échecs de chaque adresse dans un
  seul LDAPSocketOpenError ; la cause TLS (certificat expiré, autre autorité…) doit rester visible, quel que soit
  l'ordre des adresses, au lieu d'un « network » qui enverrait l'exploitant vers l'équipe réseau.
- BreakerCauseTests et BreakerCauseLoginTests : le disjoncteur garde le statut de la panne qui l'a ouvert. Après un
  refus du compte de service ou une base fautive (disjoncteur d'une heure), l'agent lit « prévenez votre
  administrateur » pendant toute l'heure (et non « réessayez dans quelques minutes »), et le journal garde la cause
  (ldap_service_rejected, ldap_config_error), avec detail « breaker ».

La preuve avec un VRAI serveur DNS muet (résolveur du système, ldap3 réelle) est dans test_directory_dns.py.
"""

import importlib
import pkgutil
import re
import ssl
import threading
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils.html import escape

from accounts import directory
from accounts.forms import LDAP_OUT_OF_SERVICE_MESSAGE, LDAP_UNAVAILABLE_MESSAGE
from accounts.tests.helpers import clock_at, make_agent
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    FakeDirectory,
    FakeDirectoryTestCase,
    LdapTestCase,
    LdapTestMixin,
    fake_ldap,
    fresh_code,
    make_ldap_agent,
)
from accounts.tests.test_directory_banc import AGENTS_GROUP_DN, BancMixin
from core.models import SecurityEvent, StaffUser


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

    def test_un_seul_fil_de_resolution_a_la_fois(self):
        """DNS muet plus longtemps que le disjoncteur (30 s) : à la tentative suivante, le fil de la précédente est
        toujours bloqué. Refus immédiat, sans lancer un second fil (les fils ne s'accumulent pas)."""
        started_threads = []

        def stuck(host, port):
            started_threads.append(host)
            self.released.wait(timeout=30)
            raise OSError("délai de résolution dépassé (simulation)")

        with mock.patch.object(directory, "_resolve", stuck):
            self.assertEqual(directory.lookup(self.entry.mail).detail, "dns")
            self.fake.advance(directory.BREAKER_NETWORK_SECONDS + 1)  # disjoncteur refermé, DNS toujours muet
            started = time.monotonic()
            result = directory.lookup(self.entry.mail)
            self.assertLess(time.monotonic() - started, 0.1)  # aucune attente
            self.assertEqual((result.status, result.detail), (directory.UNAVAILABLE, "dns"))
            self.assertEqual(len(started_threads), 1)
            self.assertEqual(directory.lookup(self.entry.mail).detail, "breaker")  # disjoncteur rouvert
        self.assertNoNetwork()
        # Le DNS répond de nouveau : le fil se termine, et la tentative suivante résout normalement.
        self.released.set()
        directory._pending_resolution.join(timeout=5)
        self.fake.advance(directory.BREAKER_NETWORK_SECONDS + 1)
        self.assertEqual(directory.lookup(self.entry.mail).status, directory.FOUND)


class ZeroEntryFilterTests(FakeDirectoryTestCase):
    def test_aucune_entree_retenue_echec_de_la_recherche_d_essai(self):
        self.entry.in_filter = False  # groupe d'admission renommé : plus personne ne satisfait le filtre
        steps = directory.diagnose()
        last = steps[-1]
        self.assertEqual((last.name, last.level), ("recherche", directory.STEP_ERROR))
        self.assertIn("AUCUNE entrée", last.message)
        self.assertIn("tous les agents", last.message)
        # Cause la plus probable à la mise en service : un groupe tout juste créé par la DSI, encore sans membre.
        self.assertIn("groupe d'admission vide", last.message)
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


class CiBancListTests(SimpleTestCase):
    """Dans la tâche CI principale, faute de serveur, les classes du banc (BancMixin) sont ignorées : seule la tâche
    « banc-ldap » les lance, par une liste écrite à la main dans .github/workflows/ci.yml. Une classe oubliée dans
    cette liste ne tourne nulle part en intégration continue (c'était le cas de ZeroEntryBancTests)."""

    CI_STEP = "- name: Tests du module annuaire et des pages de connexion contre le banc"

    def test_chaque_classe_du_banc_est_lancee_par_la_tache_banc_ldap(self):
        ci_file = Path(settings.BASE_DIR) / ".github" / "workflows" / "ci.yml"
        if not ci_file.exists():
            self.skipTest("pas de .github/workflows/ci.yml (archive de livraison)")
        text = ci_file.read_text(encoding="utf-8")
        self.assertIn(self.CI_STEP, text)
        step = text.split(self.CI_STEP, 1)[1].split("- name:", 1)[0]
        labels = set(re.findall(r"accounts\.tests\.[\w.]+", step))  # modules ou classes lancés par l'étape
        package = importlib.import_module("accounts.tests")
        missing = []
        for module_info in pkgutil.iter_modules(package.__path__):
            module_name = f"accounts.tests.{module_info.name}"
            module = importlib.import_module(module_name)
            for name, value in vars(module).items():
                if not (isinstance(value, type) and issubclass(value, BancMixin) and value.__module__ == module_name):
                    continue
                if not unittest.TestLoader().getTestCaseNames(value):
                    continue  # classe de base sans test (BancTestCase, PrivateBancTestCase)
                if module_name not in labels and f"{module_name}.{name}" not in labels:
                    missing.append(f"{module_name}.{name}")
        self.assertEqual(missing, [], "classes du banc absentes de la tâche CI « banc-ldap »")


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


class BreakerCauseTests(FakeDirectoryTestCase):
    """Le disjoncteur répond avec le statut de la panne qui l'a ouvert (detail « breaker », aucun socket)."""

    def calls(self):
        return {
            "authenticate": lambda: directory.authenticate(self.external_id, AGENT_PASSWORD),
            "lookup": lambda: directory.lookup(self.entry.mail),
            "find_entry": lambda: directory.find_entry(self.external_id),
        }

    def assertBreaker(self, status):
        self.fake.calls.clear()
        self.fake.connection_calls.clear()
        for name, call in self.calls().items():
            with self.subTest(name):
                result = call()
                self.assertEqual((result.status, result.detail), (status, "breaker"))
                self.assertFalse(result.counts_as_failure)
        self.assertNoNetwork()

    def test_compte_de_service_refuse_pendant_toute_l_heure(self):
        self.fake.codes = {"service_bind": 49}
        self.assertEqual(directory.authenticate(self.external_id, AGENT_PASSWORD).status, directory.SERVICE_REJECTED)
        self.fake.codes = {}
        self.fake.advance(3599)
        self.assertBreaker(directory.SERVICE_REJECTED)
        self.fake.advance(2)
        self.assertEqual(directory.authenticate(self.external_id, AGENT_PASSWORD).status, directory.OK)

    def test_base_fautive_pendant_toute_l_heure(self):
        for code in (10, 32):
            with self.subTest(code=code):
                directory.reset_state()
                self.fake.codes = {"search": code}
                self.assertEqual(directory.lookup(self.entry.mail).status, directory.MISCONFIGURED)
                self.fake.codes = {}
                self.fake.advance(1800)
                self.assertBreaker(directory.MISCONFIGURED)

    def test_panne_reseau_reste_indisponible(self):
        self.fake.failures = {"open": ConnectionRefusedError("connexion refusée")}
        self.assertEqual(directory.lookup(self.entry.mail).detail, "network")
        self.fake.failures = {}
        self.assertBreaker(directory.UNAVAILABLE)

    def test_un_disjoncteur_court_ne_change_pas_la_cause(self):
        self.fake.codes = {"service_bind": 53}
        directory.authenticate(self.external_id, AGENT_PASSWORD)
        directory._trip(directory.BREAKER_NETWORK_SECONDS, directory.UNAVAILABLE)  # ne prolonge pas : ignoré
        self.fake.codes = {}
        self.assertBreaker(directory.SERVICE_REJECTED)

    def test_remise_a_zero(self):
        self.fake.codes = {"service_bind": 49}
        directory.lookup(self.entry.mail)
        directory.reset_state()
        self.fake.codes = {}
        self.fake.failures = {"open": ConnectionRefusedError("connexion refusée")}
        directory.lookup(self.entry.mail)
        self.fake.failures = {}
        self.assertBreaker(directory.UNAVAILABLE)


class BreakerCauseLoginTests(LdapTestCase):
    """De bout en bout (vraie page de connexion, vrai module annuaire, faux annuaire) : pendant le disjoncteur
    d'une heure, même message et même famille d'événement que la panne d'origine."""

    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.enterContext(clock_at())
        self.entry = self.fake.add_entry("Camille Durand")
        self.agent = make_ldap_agent(external_id=self.entry.external_id())

    def post(self):
        # Page de connexion commune, envoi unique avec le code (audit du 21/12/2026, AUT-01) : sans code valable, le
        # mot de passe ne partirait pas vers l'annuaire.
        data = {"email": self.agent.email, "password": AGENT_PASSWORD, "code": fresh_code(self.agent)}
        return self.client.post("/gestion/connexion", data)

    def failures(self):
        return [event.detail for event in SecurityEvent.objects.filter(kind="login_failed").order_by("pk")]

    def test_compte_de_service_refuse_puis_disjoncteur(self):
        self.fake.codes["service_bind"] = 49
        self.assertContains(self.post(), escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.fake.codes = {}  # corrigé côté annuaire, mais le disjoncteur d'une heure reste ouvert
        self.fake.advance(20 * 60)  # au-delà de la fenêtre de 15 minutes de /sante
        self.fake.calls.clear()
        response = self.post()
        self.assertContains(response, escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.assertNotContains(response, escape(LDAP_UNAVAILABLE_MESSAGE))
        self.assertEqual(self.fake.calls, [])  # aucun échange : c'est bien le disjoncteur
        rejected = [event.detail for event in SecurityEvent.objects.filter(kind="ldap_service_rejected").order_by("pk")]
        self.assertEqual(rejected, [{"step": "bind"}, {"step": "breaker"}])
        self.assertFalse(SecurityEvent.objects.filter(kind="ldap_unavailable").exists())
        self.assertEqual(self.failures()[-1]["reason"], "ldap_service_rejected")
        self.assertEqual(self.failures()[-1]["detail"], "breaker")
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 0)  # ne compte jamais

    def test_base_fautive_puis_disjoncteur(self):
        self.fake.codes["search"] = 32
        self.assertContains(self.post(), escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.fake.codes = {}
        self.fake.calls.clear()
        response = self.post()
        self.assertContains(response, escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(self.fake.calls, [])
        problems = [event.detail for event in SecurityEvent.objects.filter(kind="ldap_config_error").order_by("pk")]
        self.assertEqual(problems, [{"problem": "search_32"}, {"problem": "breaker"}])
        self.assertFalse(SecurityEvent.objects.filter(kind="ldap_unavailable").exists())
