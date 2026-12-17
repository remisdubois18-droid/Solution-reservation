"""Connexion par l'annuaire DÉSACTIVÉE (RESCO_LDAP_URI vide, cas par défaut) : rien ne change (décision D2).

Référence : docs/cadrage/05-connexion-annuaire.md, D2, sections 1 (point 7), 12.1 et 15.1 (ligne « Fonction
désactivée »).

Pourquoi un processus séparé : dans la suite complète, d'autres tests chargent la bibliothèque ldap3 (faux
annuaire, pièges de la bibliothèque), et la découverte des tests importe tous les modules de test. Vérifier
« ldap3 jamais chargé » dans le processus des tests ne prouverait donc rien. Le script CHILD_SCRIPT tourne dans un
interpréteur neuf (`python -I` : ni PYTHONPATH, ni dossier courant, ni paquets de l'utilisateur), sans aucune
variable RESCO_LDAP_*, sur la base de test. Il travaille dans une transaction annulée à la fin : il ne laisse
rien en base. Il importe tout le code de l'application, fait une vraie connexion locale complète (mot de passe
puis code), visite les pages de connexion, l'administration et /sante, puis rend compte en JSON.

Ce que les tests vérifient dans ce compte rendu :
- ldap3 et pyasn1 absents de sys.modules à la fin (et, contrôle du test, présents dès qu'on les charge) ;
- les pages de l'annuaire répondent 404, quelle que soit la méthode, même pour un compte de l'annuaire existant ;
- aucune mention « annuaire », « LDAP » ou « Active Directory » sur les pages de connexion et d'administration ;
- pas de clé ldap dans /sante ;
- pas de champ « Mode de connexion » dans le formulaire de compte (une valeur postée est ignorée).
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from django.db import connection
from django.test import SimpleTestCase, TestCase

REPO_DIR = Path(__file__).resolve().parents[2]
MARKER = "COMPTE-RENDU "
# Mots cherchés, en minuscules ou majuscules, mais pas au milieu d'une suite de lettres et de chiffres (« ldap »
# peut apparaître par hasard dans une valeur aléatoire ; « RESCO_LDAP » ou « connexion-annuaire » sont bien vus).
LDAP_WORDS = r"(?i)(?<![a-z0-9])(?:annuaire|ldap|active directory)"
# Valeurs aléatoires retirées avant la recherche : jeton CSRF, clé de double authentification affichée en groupes
# de 4 caractères (page d'activation). Elles pourraient contenir « LDAP » par hasard.
RANDOM_VALUES = r'name="csrfmiddlewaretoken" value="[^"]*"|(?:[A-Z2-7]{4} ){7}[A-Z2-7]{4}'


def ldap_mentions(html):
    """Mots de l'annuaire trouvés dans une page (même recherche que dans CHILD_SCRIPT)."""
    text = re.sub(RANDOM_VALUES, "", html)
    return sorted({match.group(0).lower() for match in re.finditer(LDAP_WORDS, text)})


# Pages de connexion (visiteur, puis agent en cours de connexion) et de l'administration contrôlées par le script.
LOGIN_PAGES = (
    "connexion",
    "connexion (erreurs)",
    "connexion refusée",
    "connexion refusée (compte de l'annuaire)",
    "mot de passe oublié",
    "mot de passe oublié (erreur)",
    "demande envoyée",
    "nouveau mot de passe",
    "lien invalide",
    "invitation",
    "invitation invalide",
    "code",
    "code (erreur)",
    "activation",
    "accueil des agents",
    "changement de mot de passe",
)
ADMIN_PAGES = ("administration", "comptes", "création d'un compte", "fiche d'un compte local")

CHILD_SCRIPT = r"""
import json, re, sys

sys.path.insert(0, sys.argv[1])  # python -I : le dossier du dépôt n'est pas lu tout seul

import django

django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()  # client de test : hôte « testserver », e-mails gardés en mémoire

import importlib
import pkgutil
from unittest import mock

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import checks
from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts import directory, services, totp
from accounts.forms import LOGIN_FAILED_MESSAGE
from core.models import OutboundEmail, Profile, StaffUser

PACKAGES = ["accounts", "administration", "core", "notifications", "personal", "public", "reports", "resco", "staff"]
LIBRARIES = ("ldap3", "pyasn1")
LDAP_WORDS = re.compile(sys.argv[2])
RANDOM_VALUES = re.compile(sys.argv[3])
PASSWORD = "Mot-de-passe-de-test-D2-1"
FIXED_TIME = 1_800_000_000  # codes calculés à un instant fixe : aucun test à cheval sur deux périodes
report = {"pages": {}, "mentions": {}, "mode_fields": [], "statuses": {}}


def loaded_libraries():
    return sorted(name for name in sys.modules if name.split(".")[0] in LIBRARIES)


def fixed_step(at=None, step_seconds=totp.STEP_SECONDS):
    return int((FIXED_TIME if at is None else at) // step_seconds)


def mentions(html):
    # Mots de l'annuaire trouvés dans une page, valeurs aléatoires retirées (voir LDAP_WORDS et RANDOM_VALUES).
    text = RANDOM_VALUES.sub("", html)
    return sorted({match.group(0).lower() for match in LDAP_WORDS.finditer(text)})


def look(label, response):
    # Une page contrôlée : statut, mention de l'annuaire, champ de mode de connexion.
    html = response.content.decode()
    report["pages"][label] = response.status_code
    found = mentions(html)
    if found:
        report["mentions"][label] = found
    for name in ("auth_mode", "directory_address"):
        if f'name="{name}"' in html:
            report["mode_fields"].append([label, name])
    return response


def last_link(address):
    body = OutboundEmail.objects.filter(to_address=address).order_by("-pk").first().body_text
    return re.search(r"https?://[^/\s]+(/gestion/\S+)", body).group(1)


def agent(email, password=PASSWORD, mfa=True, **extra):
    user = StaffUser.objects.create_user(email=email, password=password, full_name="Agent D2", **extra)
    if mfa:
        user.totp_secret = totp.generate_secret()
        user.totp_confirmed_at = timezone.now()
        user.save(update_fields=["totp_secret", "totp_confirmed_at"])
    return user


def import_all(package_name):
    # Importe un paquet et tous ses modules, sauf les dossiers de tests. Renvoie le nombre de modules importés.
    package = importlib.import_module(package_name)
    count = 1
    for info in pkgutil.iter_modules(package.__path__):
        if info.name == "tests":
            continue
        name = f"{package_name}.{info.name}"
        if info.ispkg:
            count += import_all(name)
        else:
            importlib.import_module(name)
            count += 1
    return count


# 1. Tout le code de l'application est importé (hors tests) : aucun module ne charge ldap3 à l'import.
report["imported_modules"] = sum(import_all(package_name) for package_name in PACKAGES)
report["ldap_settings"] = {name: getattr(settings, name) for name in dir(settings) if name.startswith("RESCO_LDAP_")}
report["check_ids"] = sorted({message.id for message in checks.run_checks()})

with transaction.atomic(), mock.patch.object(totp, "time_step", fixed_step):
    local = agent("agent.local.d2@example.invalid")
    newcomer = agent("nouvel.agent.d2@example.invalid", mfa=False)
    invited = StaffUser.objects.create_user(email="invite.d2@example.invalid", full_name="Invité D2")
    admin = agent("admin.d2@example.invalid", role=StaffUser.Role.ADMIN)
    login_url = reverse("accounts:login")
    reset_url = reverse("accounts:password_reset_request")
    ldap_url = reverse("accounts:ldap_login")  # ancienne adresse : renvoie vers la page commune

    # 2. Pages de connexion vues par un visiteur.
    visitor = Client()
    page = look("connexion", visitor.get(login_url))
    report["context_ldap_enabled"] = page.context["ldap_enabled"]
    look("connexion (erreurs)", Client().post(login_url, {"email": "", "password": ""}))
    refused = look("connexion refusée", Client().post(login_url, {"email": local.email, "password": "mauvais"}))
    report["unique_message"] = [escape(LOGIN_FAILED_MESSAGE) in refused.content.decode()]
    look("mot de passe oublié", visitor.get(reset_url))
    look("mot de passe oublié (erreur)", Client().post(reset_url, {"email": "nimporte"}))
    look("demande envoyée", visitor.get(reverse("accounts:password_reset_sent")))
    services.send_password_reset(local)
    look("nouveau mot de passe", Client().get(last_link(local.email)))
    look("lien invalide", Client().get("/gestion/reinitialisation/AAAA/inconnu/"))
    services.send_invitation(invited)
    look("invitation", Client().get(last_link(invited.email)))
    look("invitation invalide", Client().get("/gestion/invitation/AAAA/inconnu/"))

    # 3. Connexion locale complète : mot de passe, puis code de l'application d'authentification.
    browser = Client()
    response = browser.post(login_url, {"email": local.email, "password": PASSWORD})
    report["statuses"]["mot de passe"] = [response.status_code, response.get("Location", "")]
    look("code", browser.get(reverse("accounts:mfa_verify")))
    look("code (erreur)", browser.post(reverse("accounts:mfa_verify"), {"code": "12"}))
    response = browser.post(reverse("accounts:mfa_verify"), {"code": totp.current_code(local.totp_secret)})
    report["statuses"]["code"] = [response.status_code, response.get("Location", "")]
    report["logged_in"] = browser.session.get("_auth_user_id") == str(local.pk) and browser.session.get("mfa_verified")
    look("accueil des agents", browser.get(response["Location"], follow=True))
    look("changement de mot de passe", browser.get(reverse("accounts:password_change")))
    setup = Client()
    setup.post(login_url, {"email": newcomer.email, "password": PASSWORD})
    look("activation", setup.get(reverse("accounts:mfa_setup")))

    # 4. Administration : aucun champ de mode de connexion ; une valeur postée pour lui est ignorée.
    from administration.forms_admin import AccountForm

    report["form_fields"] = sorted(AccountForm(acting_user=admin).fields)
    report["asks_auth_mode"] = AccountForm(acting_user=admin).asks_auth_mode
    manager = Client()
    manager.force_login(admin)
    session = manager.session
    session["mfa_verified"] = True
    session.save()
    look("administration", manager.get(reverse("administration:home")))
    look("comptes", manager.get(reverse("administration:users")))
    look("création d'un compte", manager.get(reverse("administration:user_create")))
    look("fiche d'un compte local", manager.get(reverse("administration:user_edit", args=[local.pk])))
    posted = {
        "email": "cree.d2@example.invalid",
        "full_name": "Compte Créé D2",
        "profile": Profile.for_legacy("manager", "none").pk,
        "teacher": "",
        "all_teachers": "on",
        "auth_mode": "ldap",
        "directory_address": "cree.d2@example.invalid",
    }
    response = manager.post(reverse("administration:user_create"), posted)
    report["statuses"]["création avec mode annuaire posté"] = response.status_code
    created = StaffUser.objects.filter(email="cree.d2@example.invalid").first()
    report["created"] = None if created is None else [created.auth_source, created.external_id]
    manager.post(reverse("administration:user_ldap_link", args=[local.pk]), {"directory_address": local.email})
    local.refresh_from_db()
    report["after_link_attempt"] = [local.auth_source, local.external_id]

    # 5. Un compte de l'annuaire créé quand la fonction était activée (section 12.1) : il ne peut plus se connecter,
    # et les pages de l'annuaire répondent 404, quelle que soit la méthode.
    ldap_account = agent(
        "agent.dsi.d2@example.invalid",
        password=None,
        auth_source=StaffUser.AuthSource.LDAP,
        external_id="entryUUID:4a99bca2-5d87-1041-9680-1318d26c2045",
    )
    refused = Client().post(login_url, {"email": ldap_account.email, "password": PASSWORD})
    look("connexion refusée (compte de l'annuaire)", refused)
    report["unique_message"].append(escape(LOGIN_FAILED_MESSAGE) in refused.content.decode())
    response = Client().post(reset_url, {"email": ldap_account.email})
    answer = [response.status_code, response.get("Location", "")]
    report["statuses"]["mot de passe oublié (compte de l'annuaire)"] = answer
    uid = urlsafe_base64_encode(force_bytes(ldap_account.pk))
    activation_url = reverse("accounts:ldap_activation", args=[uid, default_token_generator.make_token(ldap_account)])
    for url in (ldap_url, ldap_url + "/", activation_url):
        for method in ("get", "post", "put", "head"):
            report["statuses"][f"{method.upper()} {url}"] = getattr(Client(), method)(url).status_code
    credentials = {"email": ldap_account.email, "password": PASSWORD, "code": "123456"}
    report["statuses"][f"POST {ldap_url} (identifiants)"] = Client().post(ldap_url, credentials).status_code

    # 6. Supervision.
    report["sante"] = Client().get("/sante").content.decode()
    transaction.set_rollback(True)  # rien ne reste en base

# 7. Bibliothèques chargées à la fin de tout cela.
report["modules"] = loaded_libraries()
report["library_loaded"] = directory._library is not None

# 8. Contrôles du test lui-même : la même recherche trouve bien le lien d'aide de la page de connexion quand la
# fonction est activée, et les bibliothèques sont bien vues dès que le module annuaire les charge.
from django.test import override_settings

with transaction.atomic(), override_settings(RESCO_LDAP_URI="ldaps://dc1.resco.test"):
    report["enabled_mentions"] = mentions(Client().get(reverse("accounts:login")).content.decode())
    transaction.set_rollback(True)
directory._ldap3()
report["modules_after_loading"] = sorted({name.split(".")[0] for name in loaded_libraries()})
print(sys.argv[4] + json.dumps(report, ensure_ascii=False))
"""


def run_child():
    """Lance CHILD_SCRIPT sur la base de test, sans aucune variable RESCO_LDAP_*. Renvoie (compte rendu, erreur)."""
    database = connection.settings_dict
    environment = {name: value for name, value in os.environ.items() if not name.startswith("RESCO_LDAP_")}
    environment.update(
        {
            "DJANGO_SETTINGS_MODULE": "resco.settings",
            "RESCO_ENV": "test",
            "RESCO_DB_NAME": database["NAME"],
            "RESCO_DB_USER": database["USER"] or "",
            "RESCO_DB_PASSWORD": database["PASSWORD"] or "",
            "RESCO_DB_HOST": database["HOST"] or "",
            "RESCO_DB_PORT": str(database["PORT"] or ""),
        }
    )
    try:
        completed = subprocess.run(  # noqa: S603 (interpréteur courant, arguments fixes)
            [sys.executable, "-I", "-c", CHILD_SCRIPT, str(REPO_DIR), LDAP_WORDS, RANDOM_VALUES, MARKER],
            cwd=REPO_DIR,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, "le processus de contrôle n'a pas terminé en 5 minutes"
    for line in reversed(completed.stdout.splitlines()):
        if line.startswith(MARKER):
            return json.loads(line.removeprefix(MARKER)), ""
    return None, f"code de sortie {completed.returncode}\n{completed.stdout[-2000:]}\n{completed.stderr[-4000:]}"


class DisabledFeatureTests(TestCase):
    """Un seul processus de contrôle pour toute la classe ; chaque test lit une partie de son compte rendu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report, cls.problem = run_child()

    def result(self, key):
        self.assertIsNotNone(self.report, f"le processus de contrôle a échoué :\n{self.problem}")
        return self.report[key]

    def test_le_processus_de_controle_tourne_sans_reglage_ldap(self):
        self.assertEqual(len(self.result("ldap_settings")), 10)  # dont RESCO_LDAP_TLS (0.7.0-rc9)
        self.assertEqual(set(self.result("ldap_settings").values()), {""})
        self.assertIs(self.result("context_ldap_enabled"), False)

    def test_connexion_locale_complete(self):
        """Contrôle du test : il y a bien eu une vraie connexion locale (mot de passe, code, accueil des agents)."""
        statuses = self.result("statuses")
        self.assertEqual(statuses["mot de passe"], [302, "/gestion/double-authentification"])
        self.assertEqual(statuses["code"][0], 302)
        self.assertIs(self.result("logged_in"), True)
        self.assertEqual(self.result("pages")["accueil des agents"], 200)

    def test_ldap3_et_pyasn1_jamais_charges(self):
        """Ni à l'import de tout le code, ni pendant une connexion locale, ni dans les pages visitées."""
        self.assertGreater(self.result("imported_modules"), 50)
        self.assertEqual(self.result("modules"), [])
        self.assertIs(self.result("library_loaded"), False)
        # Contrôle du test : dès que le module annuaire charge la bibliothèque, elle est bien vue.
        self.assertEqual(self.result("modules_after_loading"), ["ldap3", "pyasn1"])

    def test_pages_de_l_annuaire_en_404(self):
        ldap_statuses = {key: value for key, value in self.result("statuses").items() if "connexion-annuaire" in key}
        self.assertEqual(len(ldap_statuses), 13)  # 3 adresses × 4 méthodes, et un envoi d'identifiants
        for label, status in ldap_statuses.items():
            with self.subTest(requete=label):
                self.assertEqual(status, 404)

    def test_aucune_mention_de_l_annuaire_sur_les_pages(self):
        pages = self.result("pages")
        self.assertEqual(set(pages), set(LOGIN_PAGES) | set(ADMIN_PAGES))
        for label, status in pages.items():
            with self.subTest(page=label):
                self.assertEqual(status, 200)
        self.assertEqual(self.result("mentions"), {})
        # Contrôle du test : fonction activée, la même recherche trouve le lien d'aide de la page de connexion.
        self.assertEqual(self.result("enabled_mentions"), ["annuaire"])

    def test_compte_de_l_annuaire_existant_refuse_comme_les_autres(self):
        """Section 12.1 : la fonction coupée, un compte de l'annuaire ne peut plus se connecter (message unique de la
        page locale, il n'a pas de mot de passe local) ; « mot de passe oublié » répond comme pour tout le monde."""
        self.assertEqual(self.result("pages")["connexion refusée (compte de l'annuaire)"], 200)
        self.assertEqual(self.result("unique_message"), [True, True])  # compte local, puis compte de l'annuaire
        self.assertEqual(
            self.result("statuses")["mot de passe oublié (compte de l'annuaire)"],
            [302, "/gestion/mot-de-passe-oublie/envoye"],
        )

    def test_sante_sans_cle_ldap(self):
        health = json.loads(self.result("sante"))
        self.assertIn("database", health["checks"])
        self.assertNotIn("ldap", self.result("sante").lower())

    def test_formulaires_sans_champ_de_mode(self):
        self.assertNotIn("auth_mode", self.result("form_fields"))
        self.assertNotIn("directory_address", self.result("form_fields"))
        self.assertIs(self.result("asks_auth_mode"), False)
        self.assertEqual(self.result("mode_fields"), [])
        # Une valeur postée pour le mode de connexion est ignorée : le compte créé est un compte local.
        self.assertEqual(self.result("statuses")["création avec mode annuaire posté"], 302)
        self.assertEqual(self.result("created"), ["local", ""])
        # « Relier à l'annuaire » ne fait rien tant que la fonction est désactivée.
        self.assertEqual(self.result("after_link_attempt"), ["local", ""])

    def test_aucun_avertissement_de_configuration(self):
        """Le contrôle Django de la configuration LDAP (resco.W101) se tait quand la fonction est désactivée."""
        self.assertEqual([name for name in self.result("check_ids") if name.startswith("resco.W1")], [])


class WordSearchTests(SimpleTestCase):
    """La recherche des mots de l'annuaire : elle voit toute vraie mention, jamais une valeur aléatoire."""

    def test_mentions_trouvees(self):
        for html in (
            "<p>Connexion avec l'annuaire</p>",
            '<a href="/gestion/connexion-annuaire">',
            "<p>Annuaire de la collectivité</p>",
            "RESCO_LDAP_URI",
            "<p>LDAP / Active Directory</p>",
            "<p>active directory</p>",
        ):
            with self.subTest(html=html):
                self.assertNotEqual(ldap_mentions(html), [])

    def test_valeurs_aleatoires_ignorees(self):
        for html in (
            '<input type="hidden" name="csrfmiddlewaretoken" value="LDAPx9AbLdApq">',
            "<code>ABCD LDAP EFGH IJKL MNOP QRST UVWX YZ23</code>",
            '<a href="/gestion/reinitialisation/MTI/xyldapz-0123/">',
        ):
            with self.subTest(html=html):
                self.assertEqual(ldap_mentions(html), [])
