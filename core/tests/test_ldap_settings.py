"""Connexion facultative par l'annuaire LDAP : réglages, contexte des gabarits, /sante, fichiers de déploiement.

Référence : docs/cadrage/05-connexion-annuaire.md, sections 5, 12.2, 12.4 et 20.1 (contrats entre les tâches).
"""

import ast
import datetime as dt
import importlib
import os
import re
import secrets
import shlex
import socket
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from django.views.debug import SafeExceptionReporterFilter

from core import security
from core.context_processors import site
from core.models import OutboundEmail, SecurityEvent

REPO_DIR = Path(__file__).resolve().parents[2]

# Contrat 20.1 : exactement ces dix réglages (RESCO_LDAP_TLS depuis la 0.7.0-rc9), des chaînes brutes (vide si la
# variable est absente).
LDAP_SETTINGS = (
    "RESCO_LDAP_URI",
    "RESCO_LDAP_CA_FILE",
    "RESCO_LDAP_TLS",
    "RESCO_LDAP_BIND_DN",
    "RESCO_LDAP_BIND_PASSWORD",
    "RESCO_LDAP_BASE_DN",
    "RESCO_LDAP_USER_FILTER",
    "RESCO_LDAP_LOGIN_ATTRIBUTE",
    "RESCO_LDAP_AD_LOCKOUT_THRESHOLD",
    "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES",
)
URI = "ldaps://dc1.ville.example:636"
# Mot de passe sentinelle : ne doit jamais apparaître dans un rapport d'erreur.
SENTINEL = "SENTINELLE-PW-7F3"


@contextmanager
def reloaded_settings(**environ):
    """Recharge resco/settings.py avec ces variables d'environnement (None = variable absente), puis rétablit tout."""
    from resco import settings as settings_module

    saved = {name: os.environ.get(name) for name in environ}

    def apply(values):
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    apply(environ)
    try:
        yield importlib.reload(settings_module)
    finally:
        apply(saved)
        importlib.reload(settings_module)


class LdapSettingsTests(SimpleTestCase):
    def test_exactement_dix_reglages(self):
        names = sorted(name for name in dir(settings) if name.startswith("RESCO_LDAP_"))
        self.assertEqual(names, sorted(LDAP_SETTINGS))

    def test_variables_absentes_donnent_des_chaines_vides(self):
        with reloaded_settings(**dict.fromkeys(LDAP_SETTINGS)) as module:
            for name in LDAP_SETTINGS:
                with self.subTest(reglage=name):
                    self.assertEqual(getattr(module, name), "")

    def test_valeurs_lues_telles_quelles_et_jamais_bloquantes(self):
        """Aucune conversion, aucune validation : une valeur fautive ne doit jamais empêcher le démarrage (D17)."""
        faulty = {
            "RESCO_LDAP_URI": "  http://192.0.2.10  ",
            "RESCO_LDAP_CA_FILE": "/inexistant/ldap-ca.pem",
            "RESCO_LDAP_BIND_DN": "CN=svc-resco,OU=Comptes de service,DC=ville,DC=local",
            "RESCO_LDAP_BIND_PASSWORD": "a'b\"c\\d#e$f",
            "RESCO_LDAP_BASE_DN": "",
            "RESCO_LDAP_USER_FILTER": "(&(objectClass=person)",
            "RESCO_LDAP_LOGIN_ATTRIBUTE": "sAMAccountName",
            "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "cinq",
            "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "-3",
        }
        for mode in ("test", "production"):
            with self.subTest(environnement=mode):
                environ = {"RESCO_ENV": mode, "RESCO_SECRET_KEY": "x" * 60, **faulty}
                with reloaded_settings(**environ) as module:
                    for name, value in faulty.items():
                        self.assertEqual(getattr(module, name), value, name)

    def test_nombres_restent_des_chaines(self):
        environ = {"RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "5", "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "30"}
        with reloaded_settings(**environ) as module:
            self.assertEqual(module.RESCO_LDAP_AD_LOCKOUT_THRESHOLD, "5")
            self.assertEqual(module.RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES, "30")

    @override_settings(RESCO_LDAP_BIND_PASSWORD=SENTINEL)
    def test_mot_de_passe_de_service_masque_dans_les_rapports_d_erreur(self):
        reporter = SafeExceptionReporterFilter()
        safe = reporter.get_safe_settings()
        self.assertEqual(safe["RESCO_LDAP_BIND_PASSWORD"], reporter.cleansed_substitute)
        self.assertNotIn(SENTINEL, str(safe))


class IncidentEventsTests(SimpleTestCase):
    def test_liste_des_evenements_d_incident(self):
        expected = ("ldap_unavailable", "ldap_service_rejected", "ldap_config_error")
        self.assertEqual(security.LDAP_INCIDENT_EVENTS, expected)
        for kind in security.LDAP_INCIDENT_EVENTS:
            self.assertLessEqual(len(kind), 40, kind)


class CoreIndependenceTests(SimpleTestCase):
    """core lit seulement les réglages : il n'importe ni le module accounts ni la bibliothèque LDAP."""

    def test_aucun_import_de_accounts_ni_de_ldap3(self):
        for relative in ("core/context_processors.py", "core/views.py", "core/security.py"):
            tree = ast.parse((REPO_DIR / relative).read_text(encoding="utf-8"))
            modules = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules += [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules.append(node.module or "")
            for module in modules:
                with self.subTest(fichier=relative, module=module):
                    self.assertNotRegex(module, r"^(accounts|ldap3|pyasn1)(\.|$)")


class LdapEnabledContextTests(TestCase):
    def context(self):
        return site(RequestFactory().get("/"))

    @override_settings(RESCO_LDAP_URI="")
    def test_desactive_par_defaut(self):
        self.assertIs(self.context()["ldap_enabled"], False)

    @override_settings(RESCO_LDAP_URI=URI)
    def test_active_des_que_l_adresse_est_renseignee(self):
        self.assertIs(self.context()["ldap_enabled"], True)

    @override_settings(
        RESCO_LDAP_URI="",
        RESCO_LDAP_CA_FILE="/etc/resco/ldap-ca.pem",
        RESCO_LDAP_BIND_DN="cn=svc-resco,ou=services,dc=resco,dc=test",
        RESCO_LDAP_BASE_DN="ou=people,dc=resco,dc=test",
        RESCO_LDAP_AD_LOCKOUT_THRESHOLD="0",
    )
    def test_les_autres_reglages_ne_suffisent_pas(self):
        self.assertIs(self.context()["ldap_enabled"], False)

    def test_variable_disponible_dans_les_gabarits(self):
        for uri, expected in (("", False), (URI, True)):
            with self.subTest(uri=uri), override_settings(RESCO_LDAP_URI=uri):
                response = self.client.get("/")
                self.assertEqual(response.status_code, 200)
                self.assertIs(response.context["ldap_enabled"], expected)


class HealthLdapTests(TestCase):
    KEY = "ldap_incidents_15min"

    def event(self, kind, minutes_ago=0):
        SecurityEvent.objects.create(kind=kind, at=timezone.now() - dt.timedelta(minutes=minutes_ago))

    def health(self):
        response = self.client.get("/sante")
        self.assertEqual(response.status_code, 200)
        return response.json()

    @override_settings(RESCO_LDAP_URI="")
    def test_cle_absente_quand_la_fonction_est_desactivee(self):
        for kind in security.LDAP_INCIDENT_EVENTS:
            self.event(kind)
        data = self.health()
        self.assertEqual(data["status"], "ok")
        expected = {"database", "mail_queue_late", "mail_failed_24h", "mail_refused_24h", "security_alerts_15min"}
        # Clés ajoutées par le chantier 9 (constats d'audit AUT-03 et AUT-10), présentes quel que soit le réglage.
        expected |= {"ip_limit_reached_15min", "password_only_enrollment_open"}
        self.assertEqual(set(data["checks"]), expected)
        self.assertNotIn("ldap", str(data).lower())

    @override_settings(RESCO_LDAP_URI=URI)
    def test_zero_incident(self):
        data = self.health()
        self.assertEqual(data["checks"][self.KEY], 0)
        self.assertEqual(data["status"], "ok")

    @override_settings(RESCO_LDAP_URI=URI)
    def test_compte_les_incidents_des_15_dernieres_minutes(self):
        for kind in security.LDAP_INCIDENT_EVENTS:
            self.event(kind)
        self.event("ldap_unavailable", minutes_ago=14)
        self.event("ldap_unavailable", minutes_ago=16)  # trop ancien
        self.event("ldap_identity_mismatch")  # pas un incident d'annuaire
        self.event("login_failed")
        self.event("account_locked")
        self.assertEqual(self.health()["checks"][self.KEY], 4)

    @override_settings(RESCO_LDAP_URI=URI)
    def test_les_incidents_ne_changent_pas_l_etat(self):
        """Une panne de l'annuaire ne doit pas déclencher l'alerte « site en panne » (check_http sur « ok »)."""
        for _ in range(20):
            self.event("ldap_unavailable")
        data = self.health()
        self.assertEqual(data["checks"][self.KEY], 20)
        self.assertEqual(data["status"], "ok")

    def test_l_etat_reste_celui_de_la_messagerie(self):
        OutboundEmail.objects.create(
            kind="essai",
            dedupe_key="essai-ldap-sante",
            to_address="famille@example.invalid",
            subject="Essai",
            body_text="Essai",
            status=OutboundEmail.Status.FAILED,
            attempts=OutboundEmail.MAX_ATTEMPTS,
        )
        self.event("ldap_unavailable")
        for uri in ("", URI):
            with self.subTest(uri=uri), override_settings(RESCO_LDAP_URI=uri):
                self.assertEqual(self.health()["status"], "degraded")

    @override_settings(RESCO_LDAP_URI=URI)
    def test_aucune_connexion_reseau(self):
        """/sante ne contacte jamais l'annuaire : il compte seulement les incidents déjà journalisés."""
        refuse = mock.Mock(side_effect=AssertionError("connexion réseau depuis /sante"))
        with (
            mock.patch.object(socket, "getaddrinfo", refuse),
            mock.patch.object(socket, "create_connection", refuse),
            mock.patch.object(socket.socket, "connect", refuse),
        ):
            data = self.health()
        self.assertEqual(data["checks"][self.KEY], 0)
        refuse.assert_not_called()


class EnvExampleTests(SimpleTestCase):
    """Modèle deploy/env/resco.env.example (lu par systemd, voir ses règles de syntaxe)."""

    def setUp(self):
        self.lines = (REPO_DIR / "deploy/env/resco.env.example").read_text(encoding="utf-8").splitlines()

    def ldap_lines(self):
        return [line for line in self.lines if re.match(r"^#?RESCO_LDAP_[A-Z_]+=", line)]

    def test_les_dix_variables_sont_presentes_et_vides(self):
        """Chaque réglage est montré (ligne active, comme dans le fichier d'un serveur) mais vide : fonction désactivée."""
        lines = self.ldap_lines()
        names = [line.split("=", 1)[0] for line in lines]
        self.assertEqual(sorted(names), sorted(LDAP_SETTINGS))
        for line in lines:
            with self.subTest(ligne=line):
                self.assertTrue(line.endswith("="), "la fonction doit rester désactivée dans le modèle")

    def test_aucune_ligne_de_reglage_en_commentaire(self):
        """Fichier lisible d'un coup d'œil : les réglages sont des lignes actives, pas des exemples en commentaire."""
        commented = [line for line in self.lines if re.match(r"^#\s*RESCO_[A-Z0-9_]+=", line)]
        self.assertEqual(commented, [])

    def test_ligne_vide_vaut_la_valeur_par_defaut(self):
        """Une ligne « NOM= » du modèle ne change rien : l'application prend la valeur par défaut, comme sans la ligne."""
        environ = {line.split("=", 1)[0]: "" for line in self.lines if re.match(r"^RESCO_[A-Z0-9_]+=$", line)}
        self.assertIn("RESCO_SMTP_HOST", environ)
        environ.update(RESCO_ENV="test", RESCO_SMTP_PORT="", RESCO_TRUSTED_PROXIES="", RESCO_SSL_REDIRECT="")
        with reloaded_settings(**environ) as module:
            self.assertEqual(module.EMAIL_HOST, "localhost")
            self.assertEqual(module.EMAIL_PORT, 587)
            self.assertTrue(module.EMAIL_USE_TLS)
            self.assertEqual(module.RESCO_TRUSTED_PROXIES, ["127.0.0.1", "::1"])
            self.assertEqual(module.RESCO_LDAP_URI, "")
            self.assertEqual(module.RESCO_OIDC_ISSUER, "")

    def test_pas_de_commentaire_en_fin_de_ligne(self):
        for line in self.lines:
            stripped = line.lstrip("#")
            if re.match(r"^[A-Z][A-Z0-9_]*=", stripped):
                with self.subTest(ligne=line):
                    self.assertNotIn("#", stripped.split("=", 1)[1])

    def test_aucun_secret_et_consigne_du_mot_de_passe(self):
        self.assertIn("RESCO_LDAP_BIND_PASSWORD=", self.lines)
        text = "\n".join(self.lines)
        # Depuis la 0.7.0-rc8, « $ » et « # » sont permis ; seuls « " », « ' » et « \ » restent refusés.
        self.assertIn("« $ » « # »", text)
        self.assertIn("« \" » « ' » « \\ » sont refusés", text)
        # La commande conseillée donne bien un mot de passe permis (lettres, chiffres, « - » et « _ »).
        self.assertIn("secrets.token_urlsafe(24)", text)
        for _ in range(20):
            self.assertRegex(secrets.token_urlsafe(24), r"^[A-Za-z0-9_-]{32}$")

    def test_exemples_sans_caractere_altere_par_le_fichier(self):
        for line in self.ldap_lines():
            value = line.split("=", 1)[1]
            with self.subTest(ligne=line):
                self.assertIsNone(re.search(r"[\"'\\$#]", value))


class ServiceUnitTests(SimpleTestCase):
    def test_resolution_dns_bornee(self):
        """RES_OPTIONS doit arriver entier au processus : sans guillemets, systemd ignorerait « attempts:2 »."""
        lines = (REPO_DIR / "deploy/systemd/resco.service").read_text(encoding="utf-8").splitlines()
        assignments = []
        for index, line in enumerate(lines):
            if line.startswith("Environment="):
                for assignment in shlex.split(line.removeprefix("Environment=")):
                    assignments.append((assignment, index))
        found = [index for assignment, index in assignments if assignment.startswith("RES_OPTIONS=")]
        self.assertEqual(len(found), 1)
        self.assertIn(("RES_OPTIONS=timeout:1 attempts:2", found[0]), assignments)
        self.assertTrue(lines[found[0] - 1].startswith("#"), "la ligne doit être expliquée par un commentaire")
        self.assertNotIn("RESCO_LDAP_", "\n".join(lines))
