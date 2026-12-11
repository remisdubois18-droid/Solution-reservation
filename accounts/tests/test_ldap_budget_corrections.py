"""Budget de mots de passe d'annuaire : non-régression des corrections de la revue (sections 8.3 et 8.4).

- SuspensionInAdvanceTests : au N-ième mot de passe, la suspension est posée D'AVANCE par la transaction 1 (et non
  un simple bail de 15 s décidé ensuite par la transaction 2). Un processus arrêté pendant cet échange, ou une erreur
  de base dans la transaction 2, ne peut plus la faire perdre : jamais plus de N mots de passe faux par période
  (avant cette correction : jusqu'à 2N, soit un compte de domaine verrouillé). Accepté ou jamais parti, le N-ième
  mot de passe lève cette suspension posée d'avance.
- DatabaseErrorThroughPageTests : même garantie par la vraie page de connexion, base coupée pendant le N-ième échange.
- KilledAtNthAttemptTests : un vrai processus arrêté net (SIGKILL) pendant le N-ième échange.
- UnlockDuringExchangeTests : « Débloquer le compte » pendant un échange ne lève pas le bail (sinon deux liaisons
  en vol pour un même compte). Exception documentée : pendant l'échange du N-ième mot de passe, la suspension posée
  d'avance est levée comme une vraie suspension ; deux liaisons peuvent alors être en vol, mais jamais plus de
  N + 1 mots de passe (autant qu'un déblocage normal), et la suspension revient.
- RelinkSameEntryTests : « Relier de nouveau » à la MÊME entrée applique la règle du déblocage (un seul essai
  rendu), et non une remise à zéro qui rendrait N essais à un compte dont le compteur d'annuaire n'a pas bougé.

Réglages des tests (ldap_settings) : S = 5, W = 30, donc N = 3 et une suspension de 35 minutes.
"""

import datetime as dt
import os
import signal
import subprocess
import sys
import threading
from unittest import mock

from django.conf import settings
from django.db import DatabaseError, connection
from django.test import Client, TransactionTestCase

from accounts import authentication, directory, services
from accounts.authentication import LDAP_LEASE_SECONDS, check_ldap_password
from accounts.directory import DirectoryResult
from accounts.forms import LOGIN_FAILED_MESSAGE
from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    LdapTestMixin,
    ldap_settings,
    make_ldap_agent,
    new_external_id,
)
from accounts.tests.test_ldap_budget import (
    ACCEPTED,
    KILLED_PROCESS_SCRIPT,
    LOCK_MINUTES,
    REFUSED,
    BudgetTestCase,
    FakeAuthenticate,
    N,
    clock_moved,
    reload,
)
from accounts.tests.test_login_ldap import LdapLoginTestCase
from core import timeutils
from core.models import StaffUser

BEFORE_SENDING = DirectoryResult(directory.UNAVAILABLE, detail="network")  # erreur antérieure à l'envoi


class SuspensionInAdvanceTests(BudgetTestCase):
    def test_au_n_ieme_mot_de_passe_la_suspension_est_posee_avant_l_envoi(self):
        self.set_state(failures=N - 1)
        seen = []
        fake = FakeAuthenticate(REFUSED, during=lambda: seen.append((self.state(), timeutils.now())))
        attempt = self.attempt(fake)
        (failures, locked_until), at = seen[0]
        self.assertEqual(failures, N)
        # Pendant l'échange : la suspension complète, pas un bail de quelques secondes.
        self.assertAbout(locked_until, at + dt.timedelta(minutes=LOCK_MINUTES))
        # Refus : la suspension posée d'avance est gardée telle quelle (même heure annoncée).
        self.assertTrue(attempt.locked_now)
        self.assertEqual(attempt.retry_at, locked_until)
        self.assertEqual(self.state(), (N, locked_until))

    def test_avant_le_n_ieme_un_simple_bail(self):
        self.set_state(failures=N - 2)
        seen = []
        fake = FakeAuthenticate(REFUSED, during=lambda: seen.append((self.state(), timeutils.now())))
        self.assertIsNone(self.attempt(fake).retry_at)
        (failures, lease), at = seen[0]
        self.assertEqual(failures, N - 1)
        self.assertAbout(lease, at + dt.timedelta(seconds=LDAP_LEASE_SECONDS), seconds=2)
        self.assertEqual(self.state(), (N - 1, None))

    def test_processus_interrompu_au_n_ieme_essai_jamais_plus_de_n_mots_de_passe(self):
        # Le processus « meurt » (arrêt d'un processus gunicorn, SystemExit) pendant le N-ième échange : la
        # transaction 2 n'a jamais lieu.
        for interruption in (SystemExit(1), RuntimeError("panne simulée")):
            with self.subTest(type(interruption).__name__):
                agent = make_ldap_agent()
                fake = FakeAuthenticate(REFUSED)
                for _ in range(N - 1):
                    self.attempt(fake, user=reload(agent))
                started = timeutils.now()
                with self.assertRaises(type(interruption)):
                    self.attempt(FakeAuthenticate(interruption), user=reload(agent))
                failures, locked_until = self.state(agent)
                self.assertEqual(failures, N)
                self.assertAbout(locked_until, started + dt.timedelta(minutes=LOCK_MINUTES))
                # Bien après la durée d'un bail : toujours suspendu, aucun mot de passe ne part.
                with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
                    self.assertEqual(self.attempt(fake, user=reload(agent)).outcome, "suspended")
                with clock_moved(minutes=LOCK_MINUTES - 1):
                    self.assertEqual(self.attempt(fake, user=reload(agent)).outcome, "suspended")
                # N mots de passe envoyés en tout (N − 1 refus + l'échange interrompu), jamais plus.
                self.assertEqual(len(fake.calls), N - 1)
                # Après la suspension : un nouveau cycle de N essais.
                with clock_moved(minutes=LOCK_MINUTES + 1):
                    self.assertEqual(self.attempt(fake, user=reload(agent)).outcome, "bad_password")

    def test_erreur_de_base_dans_la_transaction_2_au_n_ieme_essai(self):
        # Connexion PostgreSQL coupée pendant l'échange : la vue rattrape l'exception (« indisponible »).
        self.set_state(failures=N - 1)
        with (
            mock.patch.object(authentication, "_record_ldap_result", side_effect=DatabaseError("coupure simulée")),
            self.assertRaises(DatabaseError),
        ):
            self.attempt(FakeAuthenticate(REFUSED))
        failures, locked_until = self.state()
        self.assertEqual(failures, N)
        self.assertGreater(locked_until, timeutils.now() + dt.timedelta(minutes=LOCK_MINUTES - 1))
        fake = FakeAuthenticate(REFUSED)
        with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
            self.assertEqual(self.attempt(fake).outcome, "suspended")
        self.assertEqual(fake.calls, [])

    def test_requete_simultanee_pendant_le_n_ieme_echange(self):
        self.set_state(failures=N - 1)
        concurrent = []
        fake = FakeAuthenticate(
            ACCEPTED, during=lambda: concurrent.append(check_ldap_password(reload(self.agent), "x"))
        )
        attempt = self.attempt(fake)
        # La requête simultanée est refusée sans réseau, avec l'heure de la suspension posée d'avance.
        [other] = concurrent
        self.assertEqual((other.outcome, other.result), ("suspended", None))
        self.assertGreater(other.retry_at, timeutils.now() + dt.timedelta(minutes=LOCK_MINUTES - 1))
        self.assertEqual(len(fake.calls), 1)
        # Le N-ième mot de passe est accepté : la suspension posée d'avance est levée, le compteur remis à 0.
        self.assertEqual((attempt.outcome, attempt.retry_at), ("ok", None))
        self.assertEqual(self.state(), (0, None))

    def test_n_ieme_mot_de_passe_jamais_parti_la_suspension_est_levee(self):
        self.set_state(failures=N - 1)
        attempt = self.attempt(FakeAuthenticate(BEFORE_SENDING))
        self.assertEqual((attempt.outcome, attempt.retry_at), ("unavailable", None))
        self.assertFalse(attempt.locked_now)
        self.assertEqual(self.state(), (N - 1, None))  # échec rendu, aucune suspension

    def test_n_ieme_echange_plus_long_qu_un_bail_puis_erreur_avant_l_envoi(self):
        # A (N-ième) dure plus qu'un bail et finit par une erreur antérieure à l'envoi. B arrive pendant ce temps,
        # après la durée d'un bail : il est refusé sans réseau (avant la correction, B partait, puis 3 refus de plus).
        self.set_state(failures=N - 1)
        refused = FakeAuthenticate(REFUSED)
        during_a = []

        def b_after_a_lease():
            with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
                during_a.append(self.attempt(refused))

        attempt_a = self.attempt(FakeAuthenticate(BEFORE_SENDING, during=b_after_a_lease))
        self.assertEqual((during_a[0].outcome, during_a[0].result), ("suspended", None))
        self.assertEqual(attempt_a.outcome, "unavailable")
        self.assertEqual(self.state(), (N - 1, None))  # A n'est jamais parti : son essai est rendu
        # Le N-ième mot de passe réellement envoyé suspend l'accès ; plus rien ne part ensuite.
        self.assertTrue(self.attempt(refused).locked_now)
        self.assertEqual(self.attempt(refused).outcome, "suspended")
        self.assertEqual(len(refused.calls), 1)

    def test_debloque_pendant_le_n_ieme_echange_la_suspension_est_reposee(self):
        admin = make_agent(role=StaffUser.Role.ADMIN)
        self.set_state(failures=N - 1)
        fake = FakeAuthenticate(REFUSED, during=lambda: services.unlock(reload(self.agent), by=admin))
        attempt = self.attempt(fake)
        self.assertTrue(attempt.locked_now)
        self.assertEqual(self.state(), (N - 1, attempt.retry_at))  # un essai rendu, mais ce refus suspend


class DatabaseErrorThroughPageTests(LdapLoginTestCase):
    """Connexion PostgreSQL coupée pendant le N-ième échange, par la vraie page de connexion."""

    def test_erreur_de_base_au_n_ieme_essai(self):
        self.authenticate.return_value = REFUSED
        for _ in range(N - 1):
            self.post(client=Client())
        with mock.patch.object(authentication, "_record_ldap_result", side_effect=DatabaseError("coupure simulée")):
            response = self.post(client=Client())
        self.assertEqual(response.status_code, 200)  # refus fermé, jamais d'erreur 500
        self.assertNotLoggedIn()
        self.assertEqual(self.authenticate.call_count, N)
        account = self.fresh()
        self.assertEqual(account.ldap_failures, N)
        self.assertGreater(account.ldap_locked_until, timeutils.now() + dt.timedelta(minutes=LOCK_MINUTES - 1))
        # Bien après la durée d'un bail : toujours suspendu, aucun mot de passe ne part plus.
        with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
            response = self.post(client=Client())
        [message] = response.context["form"].non_field_errors()
        self.assertEqual(message, LOGIN_FAILED_MESSAGE)  # même refus que pour un mauvais mot de passe
        self.assertEqual(self.authenticate.call_count, N)
        self.assertNotLoggedIn()


class KilledAtNthAttemptTests(LdapTestMixin, TransactionTestCase):
    """Un vrai processus arrêté net (SIGKILL) pendant l'échange du N-ième mot de passe."""

    def test_processus_tue_pendant_le_n_ieme_echange(self):
        agent = make_ldap_agent()
        StaffUser.objects.filter(pk=agent.pk).update(ldap_failures=N - 1)
        environment = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "resco.settings",
            "RESCO_ENV": "test",
            "RESCO_DB_NAME": connection.settings_dict["NAME"],
            "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "5",
            "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "30",
        }
        process = subprocess.Popen(  # noqa: S603 (interpréteur courant, arguments fixes)
            [sys.executable, "-c", KILLED_PROCESS_SCRIPT, str(agent.pk)],
            cwd=settings.BASE_DIR,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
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
                self.fail("le processus s'est arrêté avant l'échange :\n" + "".join(output))
            started = timeutils.now()
            process.send_signal(signal.SIGKILL)
            self.assertEqual(process.wait(timeout=10), -signal.SIGKILL)
        finally:
            guard.cancel()
            process.kill()
            process.wait(timeout=10)
            process.stdout.close()
        account = reload(agent)
        self.assertEqual(account.ldap_failures, N)
        self.assertGreater(account.ldap_locked_until, started + dt.timedelta(minutes=LOCK_MINUTES - 1))
        fake = FakeAuthenticate(REFUSED)
        with fake.installed(), clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
            self.assertEqual(check_ldap_password(reload(agent), AGENT_PASSWORD).outcome, "suspended")
        self.assertEqual(fake.calls, [])


class UnlockDuringExchangeTests(BudgetTestCase):
    def test_debloquer_pendant_un_echange_ne_leve_pas_le_bail(self):
        admin = make_agent(role=StaffUser.Role.ADMIN)
        self.set_state(failures=N - 2)
        second = []

        def unlock_then_retry():
            # L'administrateur clique « Débloquer le compte » pendant l'échange, et l'agent réessaie aussitôt.
            # Une seule fois : si le second essai partait vers l'annuaire (défaut corrigé), il ne recommence pas.
            if second:
                return
            second.append(None)
            services.unlock(reload(self.agent), by=admin)
            second[0] = check_ldap_password(reload(self.agent), AGENT_PASSWORD)

        fake = FakeAuthenticate(REFUSED, during=unlock_then_retry)
        first = self.attempt(fake)
        self.assertEqual(first.outcome, "bad_password")
        self.assertEqual((second[0].outcome, second[0].result), ("suspended", None))
        self.assertEqual((len(fake.calls), fake.max_in_flight), (1, 1))  # une seule liaison en vol
        self.assertEqual(self.state(), (N - 1, None))

    def test_pendant_le_n_ieme_echange_deux_liaisons_possibles_limite_documentee(self):
        """Scénario d'origine du constat : le mot de passe en route est le N-ième (compteur à N − 1), donc la
        suspension complète est posée d'avance, à la place du bail. « Débloquer » ou « Relier de nouveau » (même
        entrée) ne la distingue pas d'une vraie suspension et la lève : une seconde liaison peut partir pendant la
        première. C'est une limite DOCUMENTÉE (annuaire-ldap.md §6.1, mesures.md, annexe E2 de la conception) ; ce
        test la borne : N + 1 mots de passe en tout, autant qu'un déblocage normal, puis la suspension revient. Si ce
        comportement change, mettre ces documents à jour."""
        admin = make_agent(role=StaffUser.Role.ADMIN)
        actions = {
            "débloquer": lambda: services.unlock(reload(self.agent), by=admin),
            "relier de nouveau": lambda: services.switch_auth_source(
                reload(self.agent), "ldap", external_id=self.agent.external_id
            ),
        }
        # S = 5 (N = 3), puis S = 3 (N = 1 : chaque mot de passe est alors le N-ième).
        for threshold, max_failures in (("5", N), ("3", 1)):
            for label, action in actions.items():
                with (
                    self.subTest(action=label, n=max_failures),
                    ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD=threshold),
                ):
                    self.set_state(failures=max_failures - 1)
                    second = []

                    def act_then_retry(action=action, second=second):
                        # L'administrateur agit pendant l'échange, et l'agent réessaie aussitôt (une seule fois).
                        if second:
                            return
                        second.append(None)
                        action()
                        second[0] = check_ldap_password(reload(self.agent), AGENT_PASSWORD)

                    fake = FakeAuthenticate(REFUSED, during=act_then_retry)
                    first = self.attempt(fake)
                    self.assertEqual((first.outcome, second[0].outcome), ("bad_password", "bad_password"))
                    # Deux liaisons en vol : N − 1 refus d'avant + ces 2 mots de passe = N + 1, comme un déblocage
                    # normal (le clic rend un essai, rien de plus).
                    self.assertEqual((len(fake.calls), fake.max_in_flight), (2, 2))
                    # Les deux refus suspendent : plus rien ne part, même après la durée d'un bail.
                    self.assertTrue(first.locked_now)
                    self.assertTrue(second[0].locked_now)
                    with clock_moved(seconds=LDAP_LEASE_SECONDS + 1):
                        self.assertEqual(self.attempt(fake).outcome, "suspended")
                    self.assertEqual(len(fake.calls), 2)

    def test_debloquer_leve_une_vraie_suspension_et_une_date_echue(self):
        admin = make_agent(role=StaffUser.Role.ADMIN)
        for locked_until in (timeutils.now() + dt.timedelta(minutes=LOCK_MINUTES), timeutils.now()):
            with self.subTest(locked_until=locked_until):
                self.set_state(failures=N, locked_until=locked_until)
                services.unlock(reload(self.agent), by=admin)
                self.assertEqual(self.state(), (N - 1, None))


class RelinkSameEntryTests(BudgetTestCase):
    def suspend(self):
        fake = FakeAuthenticate(REFUSED)
        for _ in range(N):
            attempt = self.attempt(fake)
        self.assertTrue(attempt.locked_now)

    def test_meme_entree_un_seul_essai_rendu(self):
        self.suspend()
        services.switch_auth_source(reload(self.agent), "ldap", external_id=self.agent.external_id)
        self.assertEqual(self.state(), (N - 1, None))
        # Le compteur de l'annuaire n'a pas bougé : un seul mot de passe part avant la nouvelle suspension.
        fake = FakeAuthenticate(REFUSED)
        self.assertTrue(self.attempt(fake).locked_now)
        self.assertEqual(self.attempt(fake).outcome, "suspended")
        self.assertEqual(len(fake.calls), 1)

    def test_autre_entree_compteurs_remis_a_zero(self):
        self.suspend()
        services.switch_auth_source(reload(self.agent), "ldap", external_id=new_external_id())
        self.assertEqual(self.state(), (0, None))

    def test_meme_entree_pendant_un_echange_le_bail_reste(self):
        self.set_state(failures=0)
        second = []

        def relink_then_retry():
            if second:  # une seule fois (voir test_debloquer_pendant_un_echange_ne_leve_pas_le_bail)
                return
            second.append(None)
            services.switch_auth_source(reload(self.agent), "ldap", external_id=self.agent.external_id)
            second[0] = check_ldap_password(reload(self.agent), AGENT_PASSWORD)

        fake = FakeAuthenticate(REFUSED, during=relink_then_retry)
        self.attempt(fake)
        self.assertEqual(second[0].outcome, "suspended")
        self.assertEqual((len(fake.calls), fake.max_in_flight), (1, 1))  # une seule liaison en vol
