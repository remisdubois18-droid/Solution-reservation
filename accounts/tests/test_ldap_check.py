"""Commande de diagnostic « ldap_check » et son minuteur facultatif (docs/cadrage/05-connexion-annuaire.md, section 14).

Le faux annuaire de ldap_helpers remplace la bibliothèque ldap3 : aucun vrai serveur n'est contacté ici.
Les essais contre le banc OpenLDAP réel sont dans test_directory_banc.py.
"""

import datetime as dt
import json
import os
import ssl
import subprocess
import sys
import uuid
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import DatabaseError
from django.test import SimpleTestCase

from accounts import directory
from accounts.authentication import email_fingerprint
from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    SENTINEL_PASSWORD,
    TEST_HOST,
    FakeDirectory,
    LdapTestCase,
    capture_all_logs,
    fake_ldap,
    ldap_settings,
    make_ldap_agent,
)
from core.models import RateLimitBucket, SecurityEvent, StaffUser

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SYSTEMD_DIR = REPO_ROOT / "deploy" / "systemd"


def local_account(email, **extra):
    """Compte local de l'application portant l'adresse `email` (mot de passe utilisable)."""
    return StaffUser.objects.create_user(
        email=email, password="Mot-de-passe-de-test-1", full_name="Compte Local", **extra
    )


class LdapCheckTestCase(LdapTestCase):
    """Réglages LDAP valides, faux annuaire branché (self.fake), une entrée « Camille Durand » (self.entry),
    deux administrateurs locaux avec double authentification (comptes de secours)."""

    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.entry = self.fake.add_entry("Camille Durand")
        self.admins = [make_agent(role=StaffUser.Role.ADMIN) for _ in range(2)]

    def run_check(self, *args, answers=(), password=AGENT_PASSWORD):
        """Lance la commande ; renvoie (code de sortie, sortie). `answers` : réponses tapées à la confirmation
        (un appel en trop fait échouer le test), `password` : saisie sans écho."""
        out = StringIO()
        self.input = mock.Mock(side_effect=list(answers))
        self.getpass = mock.Mock(return_value=password)
        with mock.patch("builtins.input", self.input), mock.patch("getpass.getpass", self.getpass):
            try:
                call_command("ldap_check", *args, stdout=out)
                code = 0
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue()

    def lines(self, output):
        return output.strip().splitlines()


# ---------------------------------------------------------------------------
# Fonction désactivée
# ---------------------------------------------------------------------------


class DisabledTests(LdapCheckTestCase):
    def test_rien_a_verifier_et_code_0(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            code, output = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("rien à vérifier", output)
        self.assertIn("code de sortie 0", output)
        self.assertEqual(self.fake.calls, [])

    def test_options_sans_effet(self):
        """Aucune question, aucun réseau, même avec toutes les options."""
        with ldap_settings(RESCO_LDAP_URI=""):
            code, output = self.run_check("--email", self.entry.mail, "--mot-de-passe", "--comptes")
        self.assertEqual(code, 0)
        self.input.assert_not_called()
        self.getpass.assert_not_called()
        self.assertEqual(self.fake.calls, [])
        self.assertFalse(SecurityEvent.objects.exists())

    def test_silencieux(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            code, output = self.run_check("--silencieux")
        self.assertEqual((code, output), (0, ""))


class DisabledSubprocessTests(SimpleTestCase):
    def test_ldap3_jamais_charge(self):
        """D2 : sans RESCO_LDAP_URI, la commande ne charge ni ldap3 ni pyasn1 et ne touche pas à la base."""
        code = (
            "import os, sys, django;"
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resco.settings'); django.setup();"
            "from io import StringIO; from django.core.management import call_command; out = StringIO();"
            "call_command('ldap_check', '--comptes', '--email', 'a@b.test', '--mot-de-passe', stdout=out);"
            "assert 'rien à vérifier' in out.getvalue(), out.getvalue();"
            "print(sorted(name for name in sys.modules if name.split('.')[0] in ('ldap3', 'pyasn1')))"
        )
        environment = {key: value for key, value in os.environ.items() if not key.startswith("RESCO_LDAP_")}
        environment["RESCO_ENV"] = "test"
        environment["RESCO_DB_HOST"] = "base-injoignable.invalid"  # la moindre requête en base échouerait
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


class ExitCodeSubprocessTests(LdapTestCase):
    def test_code_de_sortie_transmis_par_manage_py(self):
        """Le code 1 arrive bien jusqu'au système (le minuteur s'y fie). Configuration fautive : aucun réseau."""
        environment = {key: value for key, value in os.environ.items() if not key.startswith("RESCO_LDAP_")}
        environment.update(
            RESCO_ENV="test",
            RESCO_DB_NAME=settings.DATABASES["default"]["NAME"],  # base de test (tables présentes)
            RESCO_LDAP_URI=f"ldaps://{TEST_HOST}:636",
        )
        completed = subprocess.run(  # noqa: S603 (interpréteur courant, arguments fixes)
            [sys.executable, "manage.py", "ldap_check"],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            cwd=REPO_ROOT,
            env=environment,
        )
        self.assertEqual(completed.returncode, 1, completed.stdout[-3000:] + completed.stderr[-3000:])
        self.assertIn("RESCO_LDAP_CA_FILE", completed.stdout)
        self.assertIn("code de sortie 1", completed.stdout)


# ---------------------------------------------------------------------------
# Diagnostic : étapes, codes de sortie, --silencieux
# ---------------------------------------------------------------------------


class ReportTests(LdapCheckTestCase):
    def test_tout_va_bien(self):
        code, output = self.run_check()
        self.assertEqual(code, 0)
        expected = [
            "Configuration complète",
            "Fichier d'autorité",
            f"Résolution de {TEST_HOST}",
            "Connexion LDAPS vérifiée",
            "Liaison du compte de service acceptée",
            "Recherche d'essai",
            "groupe (memberOf)",
            "2 administrateurs locaux actifs",
            "Comptes reliés à l'annuaire",
            "Bilan\u00a0: 0 échec(s), 0 avertissement(s) (code de sortie 0).",
        ]
        lines = self.lines(output)
        self.assertEqual(len(lines), len(expected), output)
        for line, text in zip(lines, expected):
            self.assertIn(text, line)
        self.assertIn("3 mot(s) de passe refusé(s), pendant 35 minutes", lines[0])  # N et verrou déduits
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertFalse(SecurityEvent.objects.exists())

    def test_avertissements_seuls_code_2(self):
        with ldap_settings(RESCO_LDAP_USER_FILTER=""):  # filtre par défaut : aucun groupe d'admission
            code, output = self.run_check()
        self.assertEqual(code, 2)
        self.assertIn("[ATTENTION] Le filtre ne contient aucun critère de groupe", output)
        self.assertIn("code de sortie 2", output)

    def test_seuil_3_avertit(self):
        with ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD="3"):
            code, output = self.run_check()
        self.assertEqual(code, 2)
        self.assertIn("après 1 mot(s) de passe refusé(s)", output)
        self.assertIn("Seuil de l'annuaire à 3", output)

    def test_configuration_fautive_code_1_sans_reseau(self):
        with ldap_settings(RESCO_LDAP_BASE_DN="", RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=""):
            code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("[ÉCHEC]     RESCO_LDAP_BASE_DN", output)
        self.assertIn("RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES", output)
        self.assertIn("2 administrateurs locaux", output)  # la recette en base est faite quand même
        self.assertEqual(self.fake.calls, [])

    def test_compte_de_service_refuse(self):
        self.fake.codes = {"service_bind": 49}
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("mot de passe changé, compte verrouillé ou expiré", output)
        self.assertNotIn("Recherche d'essai", output)  # le diagnostic s'arrête à la première étape en échec

    def test_refus_du_certificat_traduits(self):
        cases = {
            "certificate verify failed: certificate has expired": "expiré",
            "certificate verify failed: CA signature digest algorithm too weak": "SHA-1",
            "certificate verify failed: EE key too small": "1024",
            "certificate verify failed: Missing Authority Key Identifier": "AKI",
            "certificate verify failed: unable to get local issuer certificate": "autorité inconnue",
        }
        for text, advice in cases.items():
            with self.subTest(advice=advice):
                self.fake.failures = {"open": ssl.SSLCertVerificationError(1, text)}
                code, output = self.run_check()
                self.assertEqual(code, 1)
                self.assertIn(advice, output)
                self.assertNotIn(text, output)  # jamais le texte brut d'OpenSSL
        self.assertEqual(self.fake.binds(), [])

    def test_certificat_sans_san(self):
        self.fake.peer_certificate = {
            "subject": ((("commonName", TEST_HOST),),),
            "notAfter": "Sep 22 08:43:08 2126 GMT",
        }
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("certificat sans SAN (CN seul)", output)
        self.assertEqual(self.fake.binds(), [])

    def test_port_ferme(self):
        self.fake.failures = {"open": ConnectionRefusedError(111, "Connection refused")}
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("port fermé, pare-feu", output)

    def test_silencieux_tout_va_bien(self):
        self.assertEqual(self.run_check("--silencieux"), (0, ""))

    def test_silencieux_n_affiche_que_les_anomalies(self):
        StaffUser.objects.filter(pk=self.admins[0].pk).update(totp_confirmed_at=None)
        code, output = self.run_check("--silencieux")
        self.assertEqual(code, 2)
        lines = self.lines(output)
        self.assertEqual(len(lines), 2, output)
        self.assertTrue(lines[0].startswith("[ATTENTION] 1 administrateur(s) local(aux)"))
        self.assertIn("code de sortie 2", lines[1])
        self.assertNotIn("[OK]", output)

    def test_disjoncteur_ouvert_contourne(self):
        directory._trip(directory.BREAKER_SERVICE_SECONDS)
        code, output = self.run_check()
        self.assertEqual(code, 0, output)

    def test_erreur_imprevue(self):
        with mock.patch.object(directory, "_authority_step", side_effect=RuntimeError(SENTINEL_PASSWORD)):
            code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("Erreur imprévue pendant le diagnostic (RuntimeError)", output)
        self.assertNotIn(SENTINEL_PASSWORD, output)

    def test_base_inaccessible(self):
        with mock.patch.object(StaffUser.objects, "filter", side_effect=DatabaseError("panne simulée")):
            code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("Base de données inaccessible", output)
        self.assertIn("Liaison du compte de service acceptée", output)  # le diagnostic de l'annuaire reste affiché

    def test_aucune_ecriture_en_base(self):
        present = make_ldap_agent(external_id=self.entry.external_id(), email=self.entry.mail)
        StaffUser.objects.filter(pk=present.pk).update(ldap_failures=2)
        make_ldap_agent()
        before = list(StaffUser.objects.order_by("pk").values())
        self.run_check("--email", self.entry.mail, "--comptes")
        self.assertEqual(list(StaffUser.objects.order_by("pk").values()), before)
        self.assertFalse(SecurityEvent.objects.exists())
        self.assertFalse(RateLimitBucket.objects.exists())


class RecipeTests(LdapCheckTestCase):
    def test_comptes_de_secours(self):
        """Seuls comptent les administrateurs locaux actifs avec mot de passe et double authentification."""
        StaffUser.objects.filter(pk=self.admins[1].pk).update(is_active=False)
        make_agent(role=StaffUser.Role.ADMIN, with_mfa=False)
        invited = make_agent(role=StaffUser.Role.ADMIN)  # double authentification, mais plus de mot de passe
        invited.set_unusable_password()
        invited.save(update_fields=["password"])
        code, output = self.run_check()
        self.assertEqual(code, 2)
        self.assertIn("[ATTENTION] 1 administrateur(s) local(aux) actif(s)", output)
        self.assertIn("il en faut au moins deux", output)

    def test_comptes_annuaire(self):
        make_ldap_agent()
        make_ldap_agent(with_mfa=False)
        make_ldap_agent(is_active=False)
        code, output = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("Comptes reliés à l'annuaire\u00a0: 2 actif(s), dont 1 en attente d'activation.", output)


# ---------------------------------------------------------------------------
# --email
# ---------------------------------------------------------------------------


class EmailTests(LdapCheckTestCase):
    def email_lines(self, output):
        return [line for line in self.lines(output) if "Entrée trouvée" in line or "relié à cette entrée" in line]

    def test_entree_trouvee_sans_compte(self):
        code, output = self.run_check("--email", self.entry.mail)
        self.assertEqual(code, 0)
        found, link = self.email_lines(output)
        self.assertIn("« Camille Durand »", found)  # nom affiché : dans le terminal seulement
        identifier = self.entry.external_id().partition(":")[2]
        self.assertIn(f"objectGUID:{identifier[:8]}…", found)
        self.assertNotIn(identifier, output)  # jamais l'identifiant entier
        self.assertIn("[INFO]", link)
        self.assertIn("relié à cette entrée\u00a0: aucun", link)
        self.assertEqual(self.fake.agent_binds(), [])

    def test_identifiant_concordant(self):
        make_ldap_agent(external_id=self.entry.external_id(), email=self.entry.mail)
        code, output = self.run_check("--email", self.entry.mail)
        self.assertEqual(code, 0)
        link = self.email_lines(output)[1]
        self.assertTrue(link.startswith("[OK]"))
        self.assertIn(f"relié à cette entrée\u00a0: {self.entry.mail}. Identifiant concordant.", link)

    def test_entree_reliee_a_un_compte_d_une_autre_adresse(self):
        agent = make_ldap_agent(external_id=self.entry.external_id())
        code, output = self.run_check("--email", self.entry.mail.upper())
        self.assertEqual(code, 0)
        link = self.email_lines(output)[1]
        self.assertIn(f"relié à cette entrée\u00a0: {agent.email}", link)
        self.assertIn("Aucun compte de l'application ne porte cette adresse", link)

    def test_identifiant_different(self):
        other = make_ldap_agent(email=self.entry.mail)  # relié à une autre entrée (entrée recréée ?)
        code, output = self.run_check("--email", self.entry.mail)
        self.assertEqual(code, 2)
        link = self.email_lines(output)[1]
        self.assertTrue(link.startswith("[ATTENTION]"))
        self.assertIn("relié à une autre entrée", link)
        self.assertIn("entrée recréée", link)
        for external_id in (other.external_id, self.entry.external_id()):
            identifier = external_id.partition(":")[2]
            self.assertIn(identifier[:8], link)
            self.assertNotIn(identifier, output)

    def test_compte_local(self):
        local_account(self.entry.mail)
        code, output = self.run_check("--email", self.entry.mail)
        self.assertEqual(code, 0)
        self.assertIn("est un compte local (identifiant d'annuaire absent)", self.email_lines(output)[1])

    def test_adresse_introuvable(self):
        code, output = self.run_check("--email", "personne@resco.test")
        self.assertEqual(code, 2)
        self.assertIn("aucune entrée ne correspond", output)
        self.assertNotIn("relié à cette entrée", output)

    def test_adresse_ambigue(self):
        self.fake.add_entry("Camille Durand Bis", mail=self.entry.mail)
        code, output = self.run_check("--email", self.entry.mail)
        self.assertEqual(code, 2)
        self.assertIn("plusieurs entrées correspondent", output)

    def test_nom_affiche_jamais_journalise(self):
        with capture_all_logs() as logs:
            self.run_check("--email", self.entry.mail)
        self.assertNotIn("Camille Durand", logs.text())
        self.assertFalse(SecurityEvent.objects.exists())


# ---------------------------------------------------------------------------
# --comptes (revue des départs)
# ---------------------------------------------------------------------------


class AccountsReviewTests(LdapCheckTestCase):
    def setUp(self):
        super().setUp()
        self.present = make_ldap_agent(external_id=self.entry.external_id())
        self.gone = make_ldap_agent()  # identifiant inconnu de l'annuaire : départ, groupe retiré, entrée recréée
        self.inactive = make_ldap_agent(is_active=False)

    def test_revue(self):
        code, output = self.run_check("--comptes")
        self.assertEqual(code, 2)
        self.assertIn(f"{self.present.email} (objectGUID:", output)
        present = next(line for line in self.lines(output) if self.present.email in line)
        gone = next(line for line in self.lines(output) if self.gone.email in line)
        self.assertTrue(present.startswith("[OK]"))
        self.assertIn("Entrée présente", present)
        self.assertTrue(gone.startswith("[ATTENTION]"))
        self.assertIn("Entrée introuvable", gone)
        self.assertNotIn(self.inactive.email, output)  # un compte désactivé ne peut plus se connecter
        self.assertIn("Revue des départs\u00a0: 1 compte(s) sur 2 dont l'entrée est introuvable", output)
        for account in (self.present, self.gone):
            self.assertNotIn(account.external_id.partition(":")[2], output)
        self.assertEqual(self.fake.agent_binds(), [])  # aucune liaison d'agent, jamais

    def test_silencieux_liste_les_introuvables(self):
        code, output = self.run_check("--comptes", "--silencieux")
        self.assertEqual(code, 2)
        self.assertIn(self.gone.email, output)
        self.assertNotIn(self.present.email, output)

    def test_toutes_les_entrees_existent(self):
        StaffUser.objects.filter(pk=self.gone.pk).delete()
        code, output = self.run_check("--comptes")
        self.assertEqual(code, 0)
        self.assertIn("Revue des départs\u00a0: 1 compte(s) vérifié(s), toutes les entrées existent encore.", output)

    def test_aucun_compte_annuaire(self):
        StaffUser.objects.filter(auth_source=StaffUser.AuthSource.LDAP).delete()
        code, output = self.run_check("--comptes")
        self.assertEqual(code, 0)
        self.assertIn("aucun compte annuaire actif", output)

    def test_revue_impossible_si_le_serveur_ne_repond_pas(self):
        self.fake.failures = {"open": TimeoutError()}
        code, output = self.run_check("--comptes")
        self.assertEqual(code, 1)
        self.assertIn("Revue des départs non faite", output)


# ---------------------------------------------------------------------------
# --mot-de-passe et ses garde-fous
# ---------------------------------------------------------------------------


class PasswordTests(LdapCheckTestCase):
    def setUp(self):
        super().setUp()
        # Compte de test de la DSI : présent dans l'annuaire, inconnu de l'application.
        self.test_entry = self.fake.add_entry("Test DSI", password=SENTINEL_PASSWORD)
        self.address = self.test_entry.mail

    def events(self):
        return list(SecurityEvent.objects.filter(kind="ldap_check_bind"))

    def test_exige_email(self):
        with self.assertRaisesMessage(CommandError, "--mot-de-passe s'utilise avec --email"):
            self.run_check("--mot-de-passe")
        with self.assertRaisesMessage(CommandError, "s'utilise avec --mot-de-passe"):
            self.run_check("--email", self.address, "--meme-pour-un-vrai-compte")

    def test_le_mot_de_passe_n_est_jamais_un_argument(self):
        with self.assertRaises(CommandError):
            self.run_check("--email", self.address, "--mot-de-passe", SENTINEL_PASSWORD)
        self.assertEqual(self.fake.calls, [])

    def test_essai_reussi(self):
        code, output = self.run_check(
            "--email", self.address, "--mot-de-passe", answers=["oui"], password=SENTINEL_PASSWORD
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(self.input.call_count, 1)  # confirmation explicite
        self.assertIn("Chaque échec compte dans le verrouillage de l'annuaire", output)
        self.assertEqual(self.getpass.call_count, 1)  # saisie sans écho, une seule fois
        self.assertEqual(self.fake.agent_binds(), [(self.test_entry.dn, SENTINEL_PASSWORD.encode("utf-8"))])
        self.assertIn("[OK]        Mot de passe accepté par l'annuaire, identité relue.", output)
        event = self.events()[0]
        self.assertEqual((event.user, event.detail), (None, {"email_fp": email_fingerprint(self.address)}))
        self.assertEqual(len(self.events()), 1)

    def test_mot_de_passe_refuse_un_seul_essai(self):
        code, output = self.run_check("--email", self.address, "--mot-de-passe", answers=["oui"], password="mauvais")
        self.assertEqual(code, 1)
        self.assertIn("Mot de passe refusé par l'annuaire", output)
        self.assertIn("(catégorie password)", output)
        self.assertEqual(self.getpass.call_count, 1)
        self.assertEqual(len(self.fake.agent_binds()), 1)

    def test_confirmation_refusee(self):
        for answer in ("non", "", "o", "OUI !"):
            with self.subTest(answer=answer):
                with self.assertRaisesMessage(CommandError, "Essai annulé"):
                    self.run_check("--email", self.address, "--mot-de-passe", answers=[answer])
                self.getpass.assert_not_called()
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertEqual(self.events(), [])
        self.assertFalse(RateLimitBucket.objects.exists())  # une saisie annulée ne consomme pas d'essai

    def test_confirmation_acceptee_sans_tenir_compte_de_la_casse(self):
        code, output = self.run_check(
            "--email", self.address, "--mot-de-passe", answers=[" Oui "], password=SENTINEL_PASSWORD
        )
        self.assertEqual(code, 0, output)

    def test_adresse_d_un_compte_de_l_application(self):
        """Refus AVANT tout réseau, que le compte soit local ou annuaire, actif ou non."""
        cases = [
            (lambda: local_account(self.address), self.address),
            (lambda: local_account(self.address, is_active=False), self.address.upper()),
            (lambda: make_ldap_agent(email=self.address), self.address),
        ]
        for create, typed in cases:
            account = create()
            with self.subTest(typed=typed, source=account.auth_source, active=account.is_active):
                with self.assertRaisesMessage(CommandError, "est l'adresse d'un compte de l'application"):
                    self.run_check("--email", typed, "--mot-de-passe", answers=["oui"])
                self.input.assert_not_called()
                self.getpass.assert_not_called()
            account.delete()
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.events(), [])

    def test_entree_reliee_a_un_compte_d_une_autre_adresse(self):
        agent = make_ldap_agent(external_id=self.test_entry.external_id())
        with self.assertRaisesMessage(CommandError, f"reliée au compte {agent.email}"):
            self.run_check("--email", self.address, "--mot-de-passe", answers=["oui"])
        self.input.assert_not_called()
        self.assertEqual(self.fake.agent_binds(), [])

    def test_meme_pour_un_vrai_compte(self):
        agent = make_ldap_agent(external_id=self.test_entry.external_id(), email=self.address)
        code, output = self.run_check(
            "--email",
            self.address,
            "--mot-de-passe",
            "--meme-pour-un-vrai-compte",
            answers=["oui"],
            password=SENTINEL_PASSWORD,
        )
        self.assertEqual(code, 0, output)
        self.assertIn(f"c'est l'entrée du compte {agent.email} de l'application", output)
        self.assertEqual(self.events()[0].user, agent)
        agent.refresh_from_db()
        self.assertEqual((agent.ldap_failures, agent.ldap_locked_until), (0, None))  # aucun compteur touché

    def test_limite_de_deux_essais_par_heure(self):
        fixed = dt.datetime(2026, 10, 16, 10, 30, tzinfo=dt.timezone.utc)
        with mock.patch("core.security.timezone.now", return_value=fixed):
            for _ in range(2):
                code, _output = self.run_check("--email", self.address, "--mot-de-passe", answers=["oui"])
                self.assertEqual(code, 1)  # mot de passe refusé (AGENT_PASSWORD n'est pas le bon)
            with self.assertRaisesMessage(CommandError, "Limite atteinte"):
                self.run_check("--email", self.address, "--mot-de-passe", answers=["oui"])
        self.getpass.assert_not_called()
        self.assertEqual(len(self.fake.agent_binds()), 2)
        self.assertEqual(len(self.events()), 2)
        keys = list(RateLimitBucket.objects.values_list("key", flat=True))
        self.assertEqual(keys, [f"ldap-check-bind:{email_fingerprint(self.address)}"])  # jamais l'adresse

    def test_mot_de_passe_vide(self):
        for password in ("", "   "):
            with self.subTest(password=password):
                with self.assertRaisesMessage(CommandError, "Mot de passe vide"):
                    self.run_check("--email", self.address, "--mot-de-passe", answers=["oui"], password=password)
        self.assertEqual(self.fake.agent_binds(), [])
        self.assertEqual(self.events(), [])

    def test_entree_introuvable(self):
        code, output = self.run_check("--email", "personne@resco.test", "--mot-de-passe")
        self.assertEqual(code, 2)
        self.assertIn("Essai du mot de passe abandonné", output)
        self.assertIn("aucune entrée ne correspond", output)
        self.input.assert_not_called()
        self.getpass.assert_not_called()
        self.assertEqual(self.events(), [])

    def test_saisie_impossible(self):
        out = StringIO()
        with mock.patch("builtins.input", side_effect=EOFError), mock.patch("getpass.getpass") as ask:
            with self.assertRaisesMessage(CommandError, "Saisie impossible"):
                call_command("ldap_check", "--email", self.address, "--mot-de-passe", stdout=out)
        ask.assert_not_called()
        with (
            mock.patch("builtins.input", return_value="oui"),
            mock.patch("getpass.getpass", side_effect=KeyboardInterrupt),
        ):
            with self.assertRaisesMessage(CommandError, "Saisie impossible"):
                call_command("ldap_check", "--email", self.address, "--mot-de-passe", stdout=out)
        self.assertEqual(self.fake.agent_binds(), [])

    def test_aucune_fuite_du_mot_de_passe(self):
        """Le mot de passe ne figure que dans la liaison de l'agent : ni sortie, ni journal, ni base."""
        outputs = []
        with capture_all_logs() as logs:
            for password in (SENTINEL_PASSWORD, SENTINEL_PASSWORD + "-faux"):  # accepté, puis refusé
                _code, output = self.run_check(
                    "--email", self.address, "--mot-de-passe", answers=["oui"], password=password
                )
                outputs.append(output)
        self.assertEqual(len(self.fake.agent_binds()), 2)
        self.assertNotIn(SENTINEL_PASSWORD, "".join(outputs))
        self.assertNotIn(SENTINEL_PASSWORD, logs.text())
        stored = json.dumps(list(SecurityEvent.objects.values("kind", "detail")), ensure_ascii=False)
        stored += json.dumps(list(RateLimitBucket.objects.values_list("key", flat=True)))
        stored += json.dumps(list(StaffUser.objects.values()), default=str)
        self.assertNotIn(SENTINEL_PASSWORD, stored)


# ---------------------------------------------------------------------------
# Unités systemd (minuteur facultatif)
# ---------------------------------------------------------------------------


def unit_entries(name):
    """(clé, valeur) de chaque réglage d'une unité systemd, dans l'ordre (commentaires et sections exclus)."""
    entries = []
    for line in (SYSTEMD_DIR / name).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "[")):
            key, _, value = line.partition("=")
            entries.append((key, value))
    return entries


def hardening(entries):
    """Réglages de durcissement : de NoNewPrivileges à la fin de l'unité."""
    keys = [key for key, _ in entries]
    return entries[keys.index("NoNewPrivileges") :]


class SystemdUnitTests(SimpleTestCase):
    def test_service_oneshot_silencieux(self):
        entries = unit_entries("resco-ldap-check.service")
        values = dict(entries)
        self.assertEqual(values["Type"], "oneshot")
        self.assertEqual((values["User"], values["Group"]), ("resco", "resco"))
        self.assertEqual(values["EnvironmentFile"], "/etc/resco/resco.env")
        self.assertEqual(values["ExecStart"], "/opt/resco/current/venv/bin/python manage.py ldap_check --silencieux")
        # Même DNS borné que l'application ; un avertissement (code 2) doit placer l'unité en échec.
        self.assertIn(("Environment", '"RES_OPTIONS=timeout:1 attempts:2"'), entries)
        self.assertIn(("Environment", '"RES_OPTIONS=timeout:1 attempts:2"'), unit_entries("resco.service"))
        self.assertNotIn("SuccessExitStatus", values)

    def test_meme_durcissement_que_le_scheduler(self):
        ours = hardening(unit_entries("resco-ldap-check.service"))
        self.assertEqual(ours, hardening(unit_entries("resco-scheduler.service")))
        self.assertIn(("RestrictAddressFamilies", "AF_UNIX AF_INET AF_INET6"), ours)  # il faut joindre l'annuaire
        self.assertNotIn("IPAddressDeny", dict(ours))

    def test_minuteur_quotidien(self):
        values = dict(unit_entries("resco-ldap-check.timer"))
        self.assertRegex(values["OnCalendar"], r"^\*-\*-\* [0-2][0-9]:[0-5][0-9]:00$")
        self.assertEqual(values["Unit"], "resco-ldap-check.service")
        self.assertEqual(values["Persistent"], "true")
        self.assertEqual(values["WantedBy"], "timers.target")

    def test_non_active_par_defaut(self):
        release = (REPO_ROOT / "scripts" / "lib" / "release.sh").read_text(encoding="utf-8")
        timers = next(line for line in release.splitlines() if line.startswith("RESCO_TIMERS="))
        self.assertNotIn("resco-ldap-check", timers)
        install = (REPO_ROOT / "deploy" / "install.sh").read_text(encoding="utf-8")
        enabling = [line for line in install.splitlines() if "enable" in line and "resco-ldap-check" in line]
        self.assertEqual(enabling, [])


class IdentifierDisplayTests(SimpleTestCase):
    def test_huit_caracteres(self):
        from accounts.management.commands.ldap_check import short_id

        identifier = uuid.uuid4()
        self.assertEqual(short_id(f"entryUUID:{identifier}"), f"entryUUID:{str(identifier)[:8]}…")
        self.assertEqual(short_id(""), "(aucun)")
