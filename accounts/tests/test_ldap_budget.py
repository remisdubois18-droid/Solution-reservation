"""Budget d'échecs des mots de passe d'annuaire : accounts.authentication.check_ldap_password.

Référence : docs/cadrage/05-connexion-annuaire.md, sections 8.3 (bail en deux transactions courtes),
8.4 (déblocage), 4.4 (messages) et 15.1 (« Budget et bail »). L'annuaire est remplacé :
- par `FakeAuthenticate`, un faux `directory.authenticate` (réponse imposée, appels comptés, lenteur réglable) ;
- ou, pour les tests de bout en bout, par le faux annuaire « façon Active Directory » de ldap_helpers.py.

Réglages par défaut (ldap_settings) : seuil d'AD S = 5 et fenêtre W = 30 minutes, donc N = 3 mots de passe
refusés avant une suspension de 35 minutes.

- BudgetTests : issues, échec gardé ou rendu, bail posé pendant l'échange, rien de journalisé ;
- RefusalTests : refus sans réseau (compte désactivé ou modifié, bail d'une autre tentative), compte modifié
  PENDANT l'échange ;
- SuspensionTests : suspension au N-ième refus, table (S, W) → (N, minutes), déblocage à N − 1, can_unlock ;
- InterruptedExchangeTests : « processus tué » entre les deux transactions (exception non rattrapée) ;
- EndToEndTests : avec le vrai accounts.directory et le faux annuaire ;
- ConcurrencyTests (TransactionTestCase, plusieurs fils) : trois requêtes simultanées = un seul appel,
  personne n'attend un verrou pendant le réseau, jamais plus de N mots de passe envoyés par période de
  suspension, même avec un annuaire lent et des requêtes en rafale, même si un échange dépasse le bail ;
- KilledProcessTests : un vrai processus arrêté net (SIGKILL) pendant l'échange avec l'annuaire ;
- LdapFormsTests, LdapMessagesTests, ContractTests : formulaires, messages et contrat de la section 20.1.
"""

import contextlib
import datetime as dt
import inspect
import os
import re
import signal
import subprocess
import sys
import threading
import time
from unittest import mock

from django.conf import settings
from django.db import close_old_connections, connection, transaction
from django.test import TransactionTestCase
from django.views.debug import SafeExceptionReporterFilter

from accounts import authentication, directory, services, totp
from accounts.authentication import (
    LDAP_LEASE_SECONDS,
    LDAP_OUTCOMES,
    LdapAttempt,
    check_ldap_password,
)
from accounts.directory import DirectoryResult
from accounts.forms import (
    LDAP_LOGIN_FAILED_MESSAGE,
    LDAP_NOT_RECOGNIZED_MESSAGE,
    LDAP_OUT_OF_SERVICE_MESSAGE,
    LDAP_PASSWORD_REFUSED_MESSAGE,
    LDAP_SUSPENDED_MESSAGE,
    LDAP_UNAVAILABLE_MESSAGE,
    LOGIN_FAILED_MESSAGE,
    LdapActivationForm,
    LdapLoginForm,
    TotpCodeForm,
    ldap_attempt_message,
    ldap_suspended_message,
)
from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    SENTINEL_PASSWORD,
    FakeDirectory,
    LdapTestCase,
    LdapTestMixin,
    capture_all_logs,
    fake_ldap,
    ldap_settings,
    make_ldap_agent,
    new_external_id,
)
from administration.views_admin import account_actions
from core import timeutils
from core.models import SecurityEvent, StaffUser

N = 3  # mots de passe refusés avant suspension (S = 5)
LOCK_MINUTES = 35  # durée de la suspension (W + 5)

ACCEPTED = DirectoryResult(directory.OK)
REFUSED = DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="password")


class FakeAuthenticate:
    """Remplace accounts.directory.authenticate (règle d'or des tests de la section 15.1).

    - `result` : réponse renvoyée, ou exception levée (processus « tué » en plein échange) ;
    - `delay` : durée de l'échange (annuaire lent) ; `gates` : l'appel n° i attend que le test ouvre gates[i] ;
    - `during` : fonction appelée pendant l'échange (le test modifie le compte, lit la base…).
    Lecture : `calls` (identifiant, mot de passe), `max_in_flight` (appels simultanés au plus), `in_transaction`.
    """

    def __init__(self, result=REFUSED, delay=0.0, gates=(), during=None):
        self.result = result
        self.delay = delay
        self.gates = list(gates)
        self.during = during
        self.calls = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.in_transaction = []
        self._lock = threading.Lock()

    def __call__(self, external_id, password):
        with self._lock:
            number = len(self.calls)
            self.calls.append((external_id, password))
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.in_transaction.append(connection.in_atomic_block)
        try:
            if number < len(self.gates):
                self.gates[number].wait(timeout=30)
            if self.delay:
                time.sleep(self.delay)
            if self.during is not None:
                self.during()
            if isinstance(self.result, BaseException):
                raise self.result
            return self.result
        finally:
            with self._lock:
                self.in_flight -= 1

    def installed(self):
        return mock.patch.object(directory, "authenticate", self)


@contextlib.contextmanager
def clock_moved(**delta):
    """Avance l'horloge vue par accounts.authentication (core.timeutils.now) de `delta`."""
    real_now = timeutils.now
    shift = dt.timedelta(**delta)
    with mock.patch.object(timeutils, "now", lambda: real_now() + shift):
        yield


def reload(user):
    """Le compte tel que le relirait une nouvelle requête (find_user)."""
    return StaffUser.objects.get(pk=user.pk)


class BudgetTestCase(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()

    def attempt(self, fake=None, user=None, password=AGENT_PASSWORD):
        """Une tentative, comme la ferait une nouvelle requête (compte relu en base)."""
        fake = fake if fake is not None else FakeAuthenticate()
        with fake.installed():
            return check_ldap_password(user or reload(self.agent), password)

    def set_state(self, failures=0, locked_until=None, user=None):
        StaffUser.objects.filter(pk=(user or self.agent).pk).update(
            ldap_failures=failures, ldap_locked_until=locked_until
        )

    def state(self, user=None):
        row = reload(user or self.agent)
        return row.ldap_failures, row.ldap_locked_until

    def assertAbout(self, value, expected, seconds=5):
        self.assertIsNotNone(value)
        self.assertLessEqual(abs((value - expected).total_seconds()), seconds, (value, expected))


# ---------------------------------------------------------------------------
# Issues, échec gardé ou rendu, bail
# ---------------------------------------------------------------------------


class BudgetTests(BudgetTestCase):
    def test_succes_compteur_remis_a_zero(self):
        self.set_state(failures=2)
        fake = FakeAuthenticate(ACCEPTED)
        attempt = self.attempt(fake, password=SENTINEL_PASSWORD)
        self.assertEqual(attempt, LdapAttempt("ok", ACCEPTED, None))
        self.assertFalse(attempt.locked_now)
        self.assertEqual(fake.calls, [(self.agent.external_id, SENTINEL_PASSWORD)])
        self.assertEqual(self.state(), (0, None))

    def test_bail_pose_et_echec_compte_d_avance_pendant_l_echange(self):
        self.set_state(failures=1)
        seen = []
        fake = FakeAuthenticate(REFUSED, during=lambda: seen.append((self.state(), timeutils.now())))
        self.attempt(fake)
        (failures, lease), at = seen[0]
        self.assertEqual(failures, 2)
        self.assertAbout(lease, at + dt.timedelta(seconds=LDAP_LEASE_SECONDS), seconds=2)
        self.assertEqual(self.state(), (2, None))  # bail levé après la réponse

    def test_echec_garde_quand_le_mot_de_passe_est_parti(self):
        cases = {
            "bad_password": [
                REFUSED,
                DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="ad_expired"),
                DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="ad_locked"),
            ],
            # Aucune réponse définitive après l'envoi : délai, coupure, code inattendu (comptage pessimiste).
            "unavailable": [
                DirectoryResult(directory.UNAVAILABLE, counts_as_failure=True, detail="timeout"),
                DirectoryResult(directory.UNAVAILABLE, counts_as_failure=True, detail="network"),
                DirectoryResult(directory.UNAVAILABLE, counts_as_failure=True, detail="agent_bind_51"),
            ],
        }
        for outcome, results in cases.items():
            for result in results:
                with self.subTest(outcome=outcome, detail=result.detail):
                    self.set_state(failures=1)
                    attempt = self.attempt(FakeAuthenticate(result))
                    self.assertEqual((attempt.outcome, attempt.result, attempt.retry_at), (outcome, result, None))
                    self.assertEqual(self.state(), (2, None))

    def test_echec_rendu_pour_une_erreur_anterieure_a_l_envoi(self):
        cases = [
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="network")),
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="dns")),
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="tls_hostname")),
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="breaker")),
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="timeout")),
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="search_51")),
            # Liaison acceptée mais relecture impossible : le mot de passe était bon, rien à compter.
            ("unavailable", DirectoryResult(directory.UNAVAILABLE, detail="reread_50")),
            ("misconfigured", DirectoryResult(directory.SERVICE_REJECTED, detail="bind_49")),
            ("misconfigured", DirectoryResult(directory.SERVICE_REJECTED, detail="search_50")),
            ("misconfigured", DirectoryResult(directory.MISCONFIGURED, detail="config")),
            ("misconfigured", DirectoryResult(directory.MISCONFIGURED, detail="external_id")),
            ("misconfigured", DirectoryResult(directory.MISCONFIGURED, detail="search_32")),
            ("misconfigured", DirectoryResult(directory.MISCONFIGURED, detail="duplicate")),
            ("not_found", DirectoryResult(directory.NOT_FOUND)),
            ("identity_mismatch", DirectoryResult(directory.IDENTITY_MISMATCH)),
            # Mot de passe vide, fait d'espaces ou contenant NUL : refusé avant tout réseau.
            ("bad_password", DirectoryResult(directory.BAD_CREDENTIALS)),
        ]
        for outcome, result in cases:
            with self.subTest(status=result.status, detail=result.detail):
                self.set_state(failures=1)
                attempt = self.attempt(FakeAuthenticate(result))
                self.assertEqual((attempt.outcome, attempt.result, attempt.retry_at), (outcome, result, None))
                self.assertEqual(self.state(), (1, None))

    def test_echec_rendu_jamais_sous_zero(self):
        # Un administrateur débloque le compte pendant l'échange (compteur ramené à 0).
        fake = FakeAuthenticate(
            DirectoryResult(directory.NOT_FOUND), during=lambda: self.set_state(failures=0, locked_until=None)
        )
        self.assertEqual(self.attempt(fake).outcome, "not_found")
        self.assertEqual(self.state(), (0, None))

    def test_statut_imprevu_refus_ferme(self):
        for status in (directory.FOUND, directory.AMBIGUOUS, "statut-inconnu"):
            with self.subTest(status=status):
                self.set_state(failures=0)
                attempt = self.attempt(FakeAuthenticate(DirectoryResult(status)))
                self.assertEqual(attempt.outcome, "misconfigured")
                self.assertEqual(self.state(), (0, None))
        # Mot de passe parti et sort inconnu : l'échec reste compté, même pour un statut imprévu.
        attempt = self.attempt(FakeAuthenticate(DirectoryResult("statut-inconnu", counts_as_failure=True)))
        self.assertEqual(attempt.outcome, "misconfigured")
        self.assertEqual(self.state(), (1, None))

    def test_toutes_les_issues_sont_prevues(self):
        self.assertEqual(
            set(LDAP_OUTCOMES),
            {"ok", "refused", "suspended", "bad_password", "unavailable", "not_found", "misconfigured",
             "identity_mismatch"},
        )
        self.assertLessEqual(set(authentication.LDAP_OUTCOME_OF_STATUS.values()), set(LDAP_OUTCOMES))
        for status in directory.STATUSES:
            if status not in (directory.FOUND, directory.AMBIGUOUS):  # jamais renvoyés par authenticate
                self.assertIn(status, authentication.LDAP_OUTCOME_OF_STATUS)

    def test_l_objet_de_l_appelant_est_mis_a_jour(self):
        user = reload(self.agent)
        self.attempt(FakeAuthenticate(REFUSED), user=user)
        self.assertEqual((user.ldap_failures, user.ldap_locked_until), (1, None))
        StaffUser.objects.filter(pk=user.pk).update(is_active=False)
        self.assertEqual(self.attempt(FakeAuthenticate(), user=user).outcome, "refused")
        self.assertFalse(user.is_active)

    def test_rien_n_est_journalise_et_le_mot_de_passe_ne_laisse_aucune_trace(self):
        with capture_all_logs() as logs:
            for result in (ACCEPTED, REFUSED, DirectoryResult(directory.UNAVAILABLE, detail="network")):
                self.attempt(FakeAuthenticate(result), password=SENTINEL_PASSWORD)
        self.assertFalse(SecurityEvent.objects.exists())  # la vue journalise, elle connaît l'adresse IP
        self.assertNotIn(SENTINEL_PASSWORD, logs.text())
        row = StaffUser.objects.filter(pk=self.agent.pk).values().get()
        self.assertNotIn(SENTINEL_PASSWORD, repr(row))

    def test_mot_de_passe_masque_dans_les_rapports_d_erreur(self):
        frames = []
        try:
            self.attempt(FakeAuthenticate(RuntimeError("panne simulée")), password=SENTINEL_PASSWORD)
        except RuntimeError as exc:
            traceback = exc.__traceback__
            while traceback is not None:
                frames.append(traceback.tb_frame)
                traceback = traceback.tb_next
        frame = next(frame for frame in frames if frame.f_code is check_ldap_password.__wrapped__.__code__)
        variables = dict(SafeExceptionReporterFilter().get_traceback_frame_variables(None, frame))
        self.assertIn("password", variables)
        self.assertNotIn(SENTINEL_PASSWORD, repr(variables))


# ---------------------------------------------------------------------------
# Refus sans réseau : compte modifié, bail, suspension
# ---------------------------------------------------------------------------


class RefusalTests(BudgetTestCase):
    def assertRefusedWithoutNetwork(self, user, outcome="refused"):
        before = self.state(user)
        fake = FakeAuthenticate(ACCEPTED)
        attempt = self.attempt(fake, user=user)
        self.assertEqual((attempt.outcome, attempt.result), (outcome, None))
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.state(user), before)
        return attempt

    def test_compte_desactive_ou_modifie_entre_le_code_et_l_annuaire(self):
        # L'objet est lu par la vue (étape D), le compte change avant la transaction 1 (étape H).
        changes = {
            "désactivé": {"is_active": False},
            "repassé en local": {"auth_source": "local", "external_id": ""},
            "double authentification réinitialisée": {"totp_secret": "", "totp_confirmed_at": None},
            "nouvelle double authentification": {"totp_secret": totp.generate_secret()},
        }
        for label, values in changes.items():
            with self.subTest(label):
                agent = make_ldap_agent()
                user = reload(agent)
                StaffUser.objects.filter(pk=agent.pk).update(**values)
                attempt = self.assertRefusedWithoutNetwork(user)
                self.assertIsNone(attempt.retry_at)

    def test_compte_local(self):
        self.assertRefusedWithoutNetwork(make_agent())

    def test_bail_d_une_autre_tentative_en_cours(self):
        lease = timeutils.now() + dt.timedelta(seconds=10)
        self.set_state(failures=1, locked_until=lease)
        attempt = self.assertRefusedWithoutNetwork(reload(self.agent), outcome="suspended")
        self.assertEqual(attempt.retry_at, lease)
        self.assertFalse(attempt.locked_now)
        self.assertIn("pour quelques secondes", ldap_attempt_message(attempt))

    def test_bail_expire_la_tentative_part(self):
        self.set_state(failures=1, locked_until=timeutils.now() - dt.timedelta(seconds=1))
        fake = FakeAuthenticate(REFUSED)
        self.assertEqual(self.attempt(fake).outcome, "bad_password")
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(self.state(), (2, None))

    def test_compte_modifie_pendant_l_echange(self):
        def deactivate(agent):
            StaffUser.objects.filter(pk=agent.pk).update(is_active=False)

        def reset_mfa(agent):
            StaffUser.objects.filter(pk=agent.pk).update(totp_secret="", totp_confirmed_at=None)

        def relink(agent):
            services.switch_auth_source(reload(agent), "ldap", external_id=new_external_id())

        def to_local(agent):
            services.switch_auth_source(reload(agent), "local")

        for change in (deactivate, reset_mfa, relink, to_local):
            with self.subTest(change.__name__):
                agent = make_ldap_agent()
                fake = FakeAuthenticate(ACCEPTED, during=lambda agent=agent, change=change: change(agent))
                attempt = self.attempt(fake, user=reload(agent))
                # Le mot de passe a été accepté pour l'ancien état du compte : jamais de connexion.
                self.assertEqual((attempt.outcome, attempt.result), ("refused", ACCEPTED))
                self.assertEqual(self.state(agent), (0, None))

    def test_relie_a_une_autre_entree_pendant_l_echange_jamais_suspendu_a_tort(self):
        # Le N-ième refus concernait l'ANCIENNE entrée : la nouvelle (compteurs remis à zéro) n'est pas suspendue.
        self.set_state(failures=N - 1)
        fake = FakeAuthenticate(
            REFUSED,
            during=lambda: services.switch_auth_source(reload(self.agent), "ldap", external_id=new_external_id()),
        )
        attempt = self.attempt(fake)
        self.assertEqual((attempt.outcome, attempt.retry_at), ("refused", None))
        self.assertEqual(self.state(), (0, None))


# ---------------------------------------------------------------------------
# Suspension au N-ième refus, déblocage
# ---------------------------------------------------------------------------


class SuspensionTests(BudgetTestCase):
    def test_suspension_au_n_ieme_refus(self):
        self.assertEqual(directory.lock_policy(), (N, LOCK_MINUTES))
        fake = FakeAuthenticate(REFUSED)
        for failures in range(1, N):
            attempt = self.attempt(fake)
            self.assertEqual((attempt.outcome, attempt.retry_at), ("bad_password", None))
            self.assertEqual(self.state(), (failures, None))
        attempt = self.attempt(fake)
        self.assertEqual(attempt.outcome, "bad_password")
        self.assertTrue(attempt.locked_now)
        self.assertAbout(attempt.retry_at, timeutils.now() + dt.timedelta(minutes=LOCK_MINUTES))
        self.assertEqual(self.state(), (N, attempt.retry_at))
        # Pendant la suspension : refus sans réseau, compteur inchangé.
        suspended = self.attempt(fake)
        self.assertEqual((suspended.outcome, suspended.result, suspended.retry_at), ("suspended", None, attempt.retry_at))
        self.assertFalse(suspended.locked_now)
        self.assertEqual(len(fake.calls), N)
        self.assertEqual(self.state(), (N, attempt.retry_at))

    def test_n_nouveaux_essais_apres_la_fin_de_la_suspension(self):
        fake = FakeAuthenticate(REFUSED)
        for _ in range(N):
            self.attempt(fake)
        with clock_moved(minutes=LOCK_MINUTES + 1):
            for failures in range(N + 1, 2 * N):
                self.assertEqual(self.attempt(fake).retry_at, None)
                self.assertEqual(self.state(), (failures, None))
            attempt = self.attempt(fake)
            self.assertTrue(attempt.locked_now)
            self.assertAbout(attempt.retry_at, timeutils.now() + dt.timedelta(minutes=LOCK_MINUTES))
            self.assertEqual(self.attempt(fake).outcome, "suspended")
        self.assertEqual(len(fake.calls), 2 * N)

    def test_un_succes_recommence_le_cycle(self):
        for _ in range(N - 1):
            self.attempt(FakeAuthenticate(REFUSED))
        self.assertEqual(self.attempt(FakeAuthenticate(ACCEPTED)).outcome, "ok")
        self.assertEqual(self.state(), (0, None))
        for _ in range(N - 1):
            self.assertIsNone(self.attempt(FakeAuthenticate(REFUSED)).retry_at)
        self.assertTrue(self.attempt(FakeAuthenticate(REFUSED)).locked_now)

    def test_seuil_et_fenetre_de_l_annuaire(self):
        # (S, W) → (N, minutes) : lock_policy est la seule définition de la règle (section 5).
        cases = [("3", "30", 1, 35), ("4", "30", 2, 35), ("0", "", 3, 30), ("5", "10", 3, 30), ("5", "60", 3, 65)]
        for threshold, window, failures, minutes in cases:
            with (
                self.subTest(threshold=threshold, window=window),
                ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD=threshold, RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=window),
            ):
                agent = make_ldap_agent()
                fake = FakeAuthenticate(REFUSED)
                for _ in range(failures - 1):
                    self.assertIsNone(self.attempt(fake, user=reload(agent)).retry_at)
                attempt = self.attempt(fake, user=reload(agent))
                self.assertTrue(attempt.locked_now)
                self.assertAbout(attempt.retry_at, timeutils.now() + dt.timedelta(minutes=minutes))
                self.assertEqual(self.attempt(fake, user=reload(agent)).outcome, "suspended")
                self.assertEqual(len(fake.calls), failures)

    def test_un_seul_essai_apres_un_deblocage(self):
        admin = make_agent(role=StaffUser.Role.ADMIN)
        fake = FakeAuthenticate(REFUSED)
        for _ in range(N):
            self.attempt(fake)
        services.unlock(reload(self.agent), by=admin)
        self.assertEqual(self.state(), (N - 1, None))
        # Le compteur de l'annuaire n'a pas été remis à zéro : un seul essai, puis de nouveau suspendu.
        attempt = self.attempt(fake)
        self.assertTrue(attempt.locked_now)
        self.assertEqual(self.state(), (N, attempt.retry_at))
        services.unlock(reload(self.agent), by=admin)
        self.assertEqual(self.attempt(FakeAuthenticate(ACCEPTED)).outcome, "ok")
        self.assertEqual(self.state(), (0, None))

    def test_bouton_debloquer_jamais_a_cause_du_seul_compteur_d_annuaire(self):
        # Section 8.4 : sinon le bouton resterait affiché après un déblocage à N − 1.
        admin = make_agent(role=StaffUser.Role.ADMIN)
        for _ in range(N):
            self.attempt(FakeAuthenticate(REFUSED))
        services.unlock(reload(self.agent), by=admin)
        account = reload(self.agent)
        self.assertEqual((account.ldap_failures, account.failed_logins), (N - 1, 0))
        self.assertFalse(account_actions(account, admin, timeutils.now())["can_unlock"])
        self.set_state(failures=1)
        self.assertFalse(account_actions(reload(self.agent), admin, timeutils.now())["can_unlock"])


# ---------------------------------------------------------------------------
# « Processus tué » entre les deux transactions
# ---------------------------------------------------------------------------


class InterruptedExchangeTests(BudgetTestCase):
    def test_exception_non_rattrapee_l_echec_reste_compte_et_le_bail_expire_seul(self):
        for interruption in (RuntimeError("panne simulée"), SystemExit(1)):
            with self.subTest(type(interruption).__name__):
                agent = make_ldap_agent()
                started = timeutils.now()
                with self.assertRaises(type(interruption)):
                    self.attempt(FakeAuthenticate(interruption), user=reload(agent))
                failures, lease = self.state(agent)
                self.assertEqual(failures, 1)
                self.assertAbout(lease, started + dt.timedelta(seconds=LDAP_LEASE_SECONDS), seconds=2)
                # Tant que le bail court : refus sans réseau.
                fake = FakeAuthenticate(REFUSED)
                self.assertEqual(self.attempt(fake, user=reload(agent)).outcome, "suspended")
                self.assertEqual(fake.calls, [])
                # Le bail expire seul ; l'échec interrompu reste compté (comptage pessimiste).
                with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
                    self.assertEqual(self.attempt(fake, user=reload(agent)).outcome, "bad_password")
                    self.assertEqual(self.state(agent), (2, None))
                    self.assertTrue(self.attempt(fake, user=reload(agent)).locked_now)  # N = 3 : interruption comprise
                self.assertEqual(len(fake.calls), 2)


# ---------------------------------------------------------------------------
# De bout en bout, avec le vrai module annuaire et le faux annuaire « façon AD »
# ---------------------------------------------------------------------------


class EndToEndTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.entry = self.fake.add_entry("Camille Durand")
        self.agent = make_ldap_agent(external_id=self.entry.external_id())

    def check(self, password=AGENT_PASSWORD):
        return check_ldap_password(reload(self.agent), password)

    def test_bon_mot_de_passe(self):
        self.set_state(failures=2)
        attempt = self.check()
        self.assertEqual((attempt.outcome, attempt.result.status), ("ok", directory.OK))
        self.assertEqual(self.fake.agent_binds(), [(self.entry.dn, AGENT_PASSWORD.encode("utf-8"))])
        self.assertEqual(self.state(), (0, None))

    def test_mauvais_mot_de_passe_compte_puis_suspension_sans_reseau(self):
        self.entry.wrong_password_subcode = "775"
        for failures in range(1, N + 1):
            attempt = self.check("mauvais-mot-de-passe")
            self.assertEqual((attempt.outcome, attempt.result.detail), ("bad_password", "ad_locked"))
            self.assertEqual(self.state()[0], failures)
        self.assertTrue(attempt.locked_now)
        exchanges = len(self.fake.calls)
        self.assertEqual(self.check().outcome, "suspended")  # même le bon mot de passe ne part pas
        self.assertEqual(len(self.fake.calls), exchanges)
        self.assertEqual(len(self.fake.agent_binds()), N)

    def test_panne_avant_l_envoi_echec_rendu(self):
        self.fake.failures["open"] = ConnectionRefusedError("connexion refusée (simulation)")
        attempt = self.check()
        self.assertEqual((attempt.outcome, attempt.result.counts_as_failure), ("unavailable", False))
        self.assertEqual(self.state(), (0, None))
        # Disjoncteur ouvert : refus sans réseau, toujours rien de compté.
        del self.fake.failures["open"]
        exchanges = len(self.fake.calls)
        attempt = self.check()
        self.assertEqual((attempt.outcome, attempt.result.detail), ("unavailable", "breaker"))
        self.assertEqual(len(self.fake.calls), exchanges)
        self.assertEqual(self.state(), (0, None))

    def test_coupure_apres_l_envoi_echec_garde(self):
        self.fake.failures["agent_bind"] = TimeoutError("délai dépassé (simulation)")
        attempt = self.check()
        self.assertEqual((attempt.outcome, attempt.result.counts_as_failure), ("unavailable", True))
        self.assertEqual(self.state(), (1, None))

    def test_entree_introuvable_et_mot_de_passe_vide_echec_rendu(self):
        attempt = self.check("   ")
        self.assertEqual((attempt.outcome, attempt.result.counts_as_failure), ("bad_password", False))
        self.assertEqual(self.fake.calls, [])
        self.fake.entries.clear()
        self.assertEqual(self.check().outcome, "not_found")
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertEqual(self.state(), (0, None))


# ---------------------------------------------------------------------------
# Concurrence réelle : plusieurs fils, chacun avec sa connexion à la base
# ---------------------------------------------------------------------------


def start_threads(count, target):
    """Lance `target()` dans `count` fils démarrés au même instant. Renvoie (fils, résultats) ; un résultat
    vaut None tant que le fil n'a pas fini, ou l'exception levée."""
    results = [None] * count
    barrier = threading.Barrier(count)

    def worker(index):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            results[index] = target()
        except Exception as exc:  # noqa: BLE001 — l'erreur est rapportée par le test
            results[index] = exc
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(index,), daemon=True) for index in range(count)]
    for thread in threads:
        thread.start()
    return threads, results


def wait_until(condition, timeout=15):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("délai dépassé en attendant les fils")
        time.sleep(0.01)


def join(threads):
    for thread in threads:
        thread.join(timeout=30)
        if thread.is_alive():
            raise AssertionError("un fil ne s'est pas terminé")


class ConcurrencyTests(LdapTestMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()

    def new_request(self):
        """Ce que fait une requête de la page annuaire après un code valable."""
        return check_ldap_password(reload(self.agent), AGENT_PASSWORD)

    def test_trois_requetes_simultanees_un_seul_appel_et_personne_n_attend_pendant_le_reseau(self):
        gate = threading.Event()
        fake = FakeAuthenticate(REFUSED, gates=[gate])
        with fake.installed():
            threads, results = start_threads(3, self.new_request)
            try:
                # Les deux requêtes perdantes répondent PENDANT que l'annuaire fait attendre la gagnante.
                wait_until(lambda: sum(result is not None for result in results) == 2)
                self.assertEqual((len(fake.calls), fake.in_flight), (1, 1))
                # La transaction 1 est validée : échec compté d'avance et bail visibles par les autres connexions.
                failures, lease = reload(self.agent).ldap_failures, reload(self.agent).ldap_locked_until
                self.assertEqual(failures, 1)
                self.assertGreater(lease, timeutils.now())
                # Aucun verrou de ligne n'est tenu pendant le réseau (NOWAIT échouerait aussitôt).
                with transaction.atomic():
                    StaffUser.objects.select_for_update(nowait=True).get(pk=self.agent.pk)
            finally:
                gate.set()
                join(threads)
        outcomes = sorted(result.outcome for result in results)
        self.assertEqual(outcomes, ["bad_password", "suspended", "suspended"], results)
        for result in results:
            if result.outcome == "suspended":
                self.assertEqual((result.result, result.retry_at), (None, lease))
        self.assertEqual(fake.in_transaction, [False])  # appel hors de toute transaction
        self.assertEqual((reload(self.agent).ldap_failures, reload(self.agent).ldap_locked_until), (1, None))

    def test_jamais_plus_de_n_mots_de_passe_par_periode_meme_en_rafale_avec_un_annuaire_lent(self):
        fake = FakeAuthenticate(REFUSED, delay=0.05)

        def hammer():
            """Une personne qui réessaie sans arrêt, jusqu'à la suspension (au plus 20 secondes)."""
            outcomes = []
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                attempt = self.new_request()
                outcomes.append(attempt.outcome)
                suspended_for = attempt.retry_at and attempt.retry_at - timeutils.now()
                if suspended_for and suspended_for > dt.timedelta(seconds=LDAP_LEASE_SECONDS):
                    return outcomes
                time.sleep(0.002)
            return outcomes

        with fake.installed():
            for period in (1, 2):
                # Deuxième période : la première suspension est terminée.
                with clock_moved(minutes=(LOCK_MINUTES + 1) * (period - 1)):
                    threads, results = start_threads(6, hammer)
                    join(threads)
                    for result in results:
                        self.assertIsInstance(result, list, result)
                    outcomes = [outcome for result in results for outcome in result]
                    with self.subTest(period=period):
                        self.assertEqual(len(fake.calls), N * period)
                        self.assertEqual(outcomes.count("bad_password"), N)
                        self.assertEqual(set(outcomes), {"bad_password", "suspended"})
                        account = reload(self.agent)
                        self.assertEqual(account.ldap_failures, N * period)
                        self.assertGreater(account.ldap_locked_until, timeutils.now() + dt.timedelta(minutes=30))
        self.assertEqual(fake.max_in_flight, 1)  # au plus une liaison en vol pour le compte

    def test_echange_plus_long_que_le_bail_la_suspension_tombe_quand_meme(self):
        # Cas limite (12.2) : un annuaire qui répond au compte-gouttes retient A plus longtemps que le bail.
        # A est le N-ième mot de passe : la suspension est posée d'avance (transaction 1), pas un bail de 15 s.
        # B, qui arrive après la durée d'un bail, est donc refusé sans réseau ; la fin de A garde la suspension.
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_failures=N - 1)
        gate_a = threading.Event()
        fake = FakeAuthenticate(REFUSED, gates=[gate_a])
        with fake.installed():
            thread_a, result_a = start_threads(1, self.new_request)
            try:
                wait_until(lambda: len(fake.calls) == 1)
                with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
                    result_b = self.new_request()
            finally:
                gate_a.set()
                join(thread_a)
            account = reload(self.agent)
            self.assertEqual(account.ldap_failures, N)
            self.assertTrue(result_a[0].locked_now)
            self.assertEqual(account.ldap_locked_until, result_a[0].retry_at)
            self.assertEqual(
                (result_b.outcome, result_b.result, result_b.retry_at), ("suspended", None, result_a[0].retry_at)
            )
            self.assertEqual(self.new_request().outcome, "suspended")
        self.assertEqual(len(fake.calls), 1)


# ---------------------------------------------------------------------------
# Un vrai processus arrêté net pendant l'échange avec l'annuaire
# ---------------------------------------------------------------------------

# Exécuté dans un processus séparé, sur la base de test : l'annuaire « reçoit » le mot de passe et ne répond
# jamais ; le test arrête alors le processus par SIGKILL (aucun code de nettoyage ne peut s'exécuter).
KILLED_PROCESS_SCRIPT = """
import sys, time
import django
django.setup()
from unittest import mock
from accounts import authentication, directory
from core.models import StaffUser

def stuck(external_id, password):
    print("mot de passe parti", flush=True)
    time.sleep(120)

with mock.patch.object(directory, "authenticate", stuck):
    authentication.check_ldap_password(StaffUser.objects.get(pk=int(sys.argv[1])), "mot-de-passe-de-test")
"""


class KilledProcessTests(LdapTestMixin, TransactionTestCase):
    def test_processus_tue_pendant_l_echange(self):
        agent = make_ldap_agent()
        environment = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "resco.settings",
            "RESCO_ENV": "test",
            "RESCO_DB_NAME": connection.settings_dict["NAME"],
            # Même règle que ldap_settings() (N = 3) : sans seuil, lock_policy() donne N = 1 et le premier mot de
            # passe serait le N-ième (suspension posée d'avance au lieu du bail).
            "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "5",
            "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "30",
        }
        process = subprocess.Popen(  # noqa: S603 (interpréteur courant, arguments fixes)
            [sys.executable, "-c", KILLED_PROCESS_SCRIPT, str(agent.pk)],
            cwd=settings.BASE_DIR,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # un seul tuyau : aucun blocage si le processus écrit des avertissements
            text=True,
        )
        guard = threading.Timer(60, process.kill)  # filet : jamais de test bloqué
        guard.start()
        try:
            output = []
            for line in process.stdout:
                output.append(line)
                if line.strip() == "mot de passe parti":
                    break
            else:
                self.fail("le processus s'est arrêté avant l'échange :\n" + "".join(output))
            started = timeutils.now()
            process.send_signal(signal.SIGKILL)
            self.assertEqual(process.wait(timeout=10), -signal.SIGKILL)
        finally:
            guard.cancel()
            process.kill()
            process.wait(timeout=10)
            process.stdout.close()
        account = reload(agent)
        self.assertEqual(account.ldap_failures, 1)
        self.assertGreater(account.ldap_locked_until, started)
        self.assertLessEqual(account.ldap_locked_until, started + dt.timedelta(seconds=LDAP_LEASE_SECONDS))
        fake = FakeAuthenticate(REFUSED)
        with fake.installed():
            self.assertEqual(check_ldap_password(reload(agent), AGENT_PASSWORD).outcome, "suspended")
            self.assertEqual(fake.calls, [])
            with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
                self.assertEqual(check_ldap_password(reload(agent), AGENT_PASSWORD).outcome, "bad_password")
        self.assertEqual(reload(agent).ldap_failures, 2)


# ---------------------------------------------------------------------------
# Formulaires et messages
# ---------------------------------------------------------------------------


class LdapFormsTests(LdapTestCase):
    def form(self, **data):
        values = {"email": "camille.durand@example.invalid", "password": AGENT_PASSWORD, "code": "123 456"}
        values.update(data)
        return LdapLoginForm(data=values)

    def test_adresse_mot_de_passe_et_code_en_un_seul_envoi(self):
        form = self.form(password="  Mot2²passe avec espaces  ")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(list(form.fields), ["email", "password", "code"])
        # Le mot de passe est gardé tel que saisi : espaces, « ² » et espace insécable compris (piège P1).
        self.assertEqual(form.cleaned_data["password"], "  Mot2²passe avec espaces  ")
        self.assertEqual(form.cleaned_data["code"], "123456")
        self.assertEqual(form.fields["password"].widget.attrs["autocomplete"], "current-password")

    def test_code_identique_a_celui_de_la_double_authentification(self):
        self.assertIs(LdapLoginForm.base_fields["code"], TotpCodeForm.base_fields["code"])
        self.assertIs(LdapLoginForm.clean_code, TotpCodeForm.clean_code)
        for code in ("12345", "1234567", "abcdef", ""):
            with self.subTest(code=code):
                expected = TotpCodeForm(data={"code": code}).errors["code"]
                self.assertEqual(self.form(code=code).errors["code"], expected)

    def test_mot_de_passe_200_caracteres_au_plus(self):
        self.assertTrue(self.form(password="a" * 200).is_valid())
        self.assertIn("password", self.form(password="a" * 201).errors)
        self.assertEqual(self.form(password="").errors["password"], ["Indiquez le mot de passe de votre session."])
        self.assertIn("password", self.form(password="mot\x00passe").errors)
        # Fait d'espaces : accepté ici, refusé APRÈS le code, sans réseau (étape G de la section 4.2).
        self.assertTrue(self.form(password="   ").is_valid())

    def test_adresse_invalide(self):
        self.assertEqual(
            self.form(email="pas-une-adresse").errors["email"],
            ["Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr."],
        )

    def test_accessibilite(self):
        form = self.form(code="12")
        form.is_valid()
        self.assertEqual(form.fields["code"].widget.attrs["aria-invalid"], "true")
        self.assertEqual(form.fields["code"].widget.attrs["aria-describedby"], "erreur-code")
        self.assertEqual([entry[1] for entry in form.error_list()], ["Code à 6 chiffres"])

    def test_formulaire_d_activation(self):
        form = LdapActivationForm(data={"password": " Secret de session "})
        self.assertTrue(form.is_valid())
        self.assertEqual(list(form.fields), ["password"])
        self.assertEqual(form.cleaned_data["password"], " Secret de session ")
        self.assertIn("password", LdapActivationForm(data={"password": "a" * 201}).errors)


class LdapMessagesTests(LdapTestCase):
    MESSAGES = (
        LDAP_LOGIN_FAILED_MESSAGE,
        LDAP_PASSWORD_REFUSED_MESSAGE,
        LDAP_SUSPENDED_MESSAGE,
        LDAP_UNAVAILABLE_MESSAGE,
        LDAP_OUT_OF_SERVICE_MESSAGE,
        LDAP_NOT_RECOGNIZED_MESSAGE,
    )

    def test_ponctuation_francaise(self):
        for message in self.MESSAGES:
            with self.subTest(message=message[:40]):
                self.assertNotRegex(message, r" [;:?!]")
                self.assertNotRegex(message, r"« | »")
        self.assertIn("poste ; si", LDAP_PASSWORD_REFUSED_MESSAGE)
        self.assertIn("minutes ; si", LDAP_UNAVAILABLE_MESSAGE)

    def test_aucun_detail_technique(self):
        for message in self.MESSAGES:
            with self.subTest(message=message[:40]):
                self.assertNotRegex(message, r"(?i)ldap|active directory|\bDN\b|[0-9]{2}|AcceptSecurityContext|bind")

    def test_message_unique_avant_le_code_et_message_local_inchange(self):
        self.assertEqual(
            LOGIN_FAILED_MESSAGE, "Identifiants incorrects. Vérifiez votre adresse e-mail et votre mot de passe, puis réessayez."
        )
        self.assertNotEqual(LDAP_LOGIN_FAILED_MESSAGE, LOGIN_FAILED_MESSAGE)
        self.assertIn("code", LDAP_LOGIN_FAILED_MESSAGE)
        self.assertEqual(ldap_attempt_message(LdapAttempt("refused")), LDAP_LOGIN_FAILED_MESSAGE)

    def test_un_message_pour_chaque_refus(self):
        expected = {
            "bad_password": LDAP_PASSWORD_REFUSED_MESSAGE,
            "unavailable": LDAP_UNAVAILABLE_MESSAGE,
            "misconfigured": LDAP_OUT_OF_SERVICE_MESSAGE,
            "not_found": LDAP_NOT_RECOGNIZED_MESSAGE,
            "identity_mismatch": LDAP_NOT_RECOGNIZED_MESSAGE,
            "refused": LDAP_LOGIN_FAILED_MESSAGE,
            "issue-imprevue": LDAP_OUT_OF_SERVICE_MESSAGE,  # refus fermé
        }
        for outcome, message in expected.items():
            with self.subTest(outcome=outcome):
                self.assertEqual(ldap_attempt_message(LdapAttempt(outcome)), message)
        self.assertEqual(set(LDAP_OUTCOMES) - set(expected), {"ok", "suspended"})

    def test_suspension_quelques_secondes_ou_jusqu_a_une_heure(self):
        now = dt.datetime(2026, 10, 16, 12, 0, tzinfo=dt.UTC)  # 14:00 à Paris
        with mock.patch.object(timeutils, "now", return_value=now):
            lease = ldap_suspended_message(now + dt.timedelta(seconds=LDAP_LEASE_SECONDS))
            lock = ldap_attempt_message(LdapAttempt("suspended", retry_at=now + dt.timedelta(minutes=LOCK_MINUTES)))
        self.assertEqual(
            lease,
            "Votre connexion par l'annuaire est bloquée pour quelques secondes après des mots de passe refusés. Cela "
            "évite de verrouiller votre compte dans l'annuaire. Un administrateur peut la débloquer.",
        )
        self.assertIn("bloquée jusqu'à 14:35 après", lock)
        # Mêmes mots que la fiche du compte (« Connexion par l'annuaire bloquée », bouton « Débloquer ») : aucune
        # « suspension » que l'administrateur ne retrouverait nulle part.
        self.assertNotIn("suspen", lease + lock)


class ContractTests(LdapTestCase):
    def test_signatures_existantes_inchangees(self):
        expected = {
            "register_failure": "(user)",
            "lock_minutes_for": "(failures)",
            "check_password_safely": "(user, password)",
            "consume_code": "(user, code)",
            "start_pre_mfa": "(request, user, next_url=None)",
            "complete_login": "(request, user)",
            "check_ldap_password": "(user, password)",
        }
        for name, signature in expected.items():
            with self.subTest(name):
                self.assertEqual(str(inspect.signature(getattr(authentication, name))), signature)
        self.assertEqual(authentication.LDAP_LEASE_SECONDS, 15)
        self.assertEqual(authentication.SESSION_USER, "pre_mfa_user_id")
        self.assertEqual([name for name in LdapAttempt.__dataclass_fields__], ["outcome", "result", "retry_at"])

    def test_le_docstring_ne_promet_plus_un_simple_appel_a_start_pre_mfa(self):
        doc = authentication.__doc__
        self.assertNotIn("n'aurait qu'à", doc)
        self.assertIn("accounts/directory.py", doc)
        self.assertIn("docs/reprise-developpeur.md", doc)
        self.assertTrue(re.search(r"Ajouter un autre\s+mode de connexion", doc))
