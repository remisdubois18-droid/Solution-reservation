"""Masquage des jetons des liens secrets dans les journaux (Django ET nginx), pour TOUTES les adresses à jeton.

Le lien d'activation d'un compte de l'annuaire (/gestion/connexion-annuaire/activation/<uid>/<jeton>/) prouve la
possession de la boîte e-mail : avec le mot de passe de domaine, il permet d'enregistrer un téléphone. Il ne doit
donc pas plus rester en clair dans les journaux que les liens d'invitation ou de réinitialisation.

Ces tests parcourent toutes les routes de l'application dont l'adresse contient un paramètre `token` : une future
route à jeton oubliée dans core/logging.py ou dans la table $resco_uri_masque de deploy/nginx/resco-http.inc les
fait échouer. La table nginx est relue telle quelle et appliquée comme nginx le fait (première expression qui
correspond).
"""

import logging
import re
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.test import Client, SimpleTestCase, TestCase
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from accounts import services
from accounts.tests.ldap_helpers import LdapTestMixin, make_ldap_agent
from core import logging as resco_logging
from public import protection

NGINX_HTTP_INC = Path(settings.BASE_DIR) / "deploy" / "nginx" / "resco-http.inc"

# Jetons réalistes : celui de django.contrib.auth.tokens (« <horodatage>-<empreinte> ») et celui des liens
# personnels des familles (43 caractères, alphabet base64 « url »).
AUTH_TOKEN = "dgjow4-6c711c0123456789abcdef0123456789"
PERSONAL_TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde"


def token_routes():
    """(nom complet, motif) de chaque route dont l'adresse contient un paramètre `token`."""
    found = []

    def walk(patterns, namespace):
        for entry in patterns:
            if isinstance(entry, URLResolver):
                inner = f"{namespace}:{entry.namespace}" if namespace and entry.namespace else entry.namespace
                walk(entry.url_patterns, inner or namespace)
            elif isinstance(entry, URLPattern) and "token" in entry.pattern.converters and entry.name:
                found.append((f"{namespace}:{entry.name}" if namespace else entry.name, entry))

    walk(get_resolver().url_patterns, "")
    return found


def token_paths():
    """Adresse de chaque route à jeton, avec un jeton réaliste : [(nom, adresse, jeton)]."""
    paths = []
    for name, pattern in token_routes():
        if "uidb64" in pattern.pattern.converters:
            path = reverse(name, kwargs={"uidb64": "MQ", "token": AUTH_TOKEN})
            paths.append((name, path, AUTH_TOKEN))
        else:
            path = reverse(name, kwargs={"token": PERSONAL_TOKEN})
            paths.append((name, path, PERSONAL_TOKEN))
    return paths


def embed_success_address():
    """(adresse, partie secrète) de la page « merci » de la version intégrable : jeton signé dans les paramètres.

    Ce n'est pas une route à paramètre `token` (token_routes ne la voit pas) : elle est ajoutée à la main ici et dans
    core/tests/test_nginx_journal_erreurs.py.
    """
    signed = protection.new_success_token(123456)
    return f"{reverse('embed:success')}?{urlencode({'r': signed})}", signed.rsplit(":", 1)[1]


def nginx_rules():
    """Règles de la table « map $request_uri $resco_uri_masque », traduites en expressions Python."""
    text = NGINX_HTTP_INC.read_text(encoding="utf-8")
    block = re.search(r"map \$request_uri \$resco_uri_masque \{(.*?)\n\}", text, re.DOTALL)
    assert block, "table $resco_uri_masque introuvable dans resco-http.inc"
    lines = [line.strip() for line in block.group(1).splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    rules = []
    for index, line in enumerate(lines):
        if line.startswith('"~'):
            expression = line[2:-1].replace("(?<", "(?P<")
            replacement = re.sub(r"\$\{(\w+)\}", r"\\g<\1>", lines[index + 1].rstrip(";").strip('"'))
            rules.append((re.compile(expression), replacement))
    assert rules, "aucune règle lue dans la table $resco_uri_masque"
    return rules


def nginx_mask(uri):
    """Ce que nginx écrit dans resco-access.log pour l'adresse demandée `uri` (première règle qui correspond)."""
    for expression, replacement in nginx_rules():
        if expression.match(uri):
            return expression.sub(replacement, uri, count=1)
    return uri  # default $request_uri


class TokenRoutesTests(SimpleTestCase):
    def test_les_routes_a_jeton_connues_sont_trouvees(self):
        names = {name for name, _pattern in token_routes()}
        self.assertLessEqual(
            {"accounts:invitation", "accounts:password_reset_confirm", "accounts:ldap_activation", "personal:open"},
            names,
        )

    def test_filtre_django_masque_chaque_jeton(self):
        for name, path, token in token_paths():
            with self.subTest(name):
                for text in (path, f"Forbidden (CSRF cookie not set.): {path}", f"Too Many Requests: {path}"):
                    masked = resco_logging.mask(text)
                    self.assertNotIn(token, masked)
                    self.assertIn("***", masked)

    def test_table_nginx_masque_chaque_jeton(self):
        for name, path, token in token_paths():
            with self.subTest(name):
                masked = nginx_mask(path)
                self.assertNotIn(token, masked)
                self.assertIn("***", masked)

    def test_page_merci_de_la_version_integrable(self):
        # Fusion E×F×G : jeton signé de la réservation dans les paramètres (?r=…), masqué avec eux.
        path, secret = embed_success_address()
        for text in (path, f"Not Found: {path}", f"GET {path}&renvoi=ok HTTP/1.1"):
            with self.subTest(text):
                self.assertNotIn(secret, resco_logging.mask(text))
        self.assertNotIn(secret, nginx_mask(path))
        self.assertEqual(nginx_mask(path), "/integre/merci/?***")
        self.assertEqual(resco_logging.mask(path), "/integre/merci/?***")
        self.assertEqual(nginx_mask("/integre/merci/renvoyer/"), "/integre/merci/renvoyer/")
        self.assertEqual(nginx_mask("/merci/"), "/merci/")

    def test_lien_d_activation_de_l_annuaire(self):
        path = reverse("accounts:ldap_activation", kwargs={"uidb64": "MQ", "token": AUTH_TOKEN})
        self.assertEqual(resco_logging.mask(path), "/gestion/connexion-annuaire/activation/MQ/***/")
        self.assertEqual(nginx_mask(path), "/gestion/connexion-annuaire/activation/***/***/")

    def test_pages_sans_jeton_et_recherches_de_l_espace_agents(self):
        self.assertEqual(nginx_mask("/gestion/connexion-annuaire"), "/gestion/connexion-annuaire")
        self.assertEqual(
            nginx_mask("/gestion/connexion-annuaire?suite=/gestion/eleves"), "/gestion/connexion-annuaire?***"
        )
        self.assertEqual(resco_logging.mask("GET /gestion/connexion-annuaire"), "GET /gestion/connexion-annuaire")


class ActivationLinkLoggingTests(LdapTestMixin, TestCase):
    """Le vrai lien d'activation (services._link) passe masqué par le vrai gestionnaire « console »."""

    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent(with_mfa=False)
        self.path = services._link("ldap_activation", self.agent).removeprefix(settings.RESCO_SITE_URL)
        self.token = self.path.rstrip("/").rsplit("/", 1)[1]
        self.assertTrue(default_token_generator.check_token(self.agent, self.token))

    def console_filters(self):
        """Filtres du gestionnaire « console » de la configuration de journalisation (production comprise)."""
        handler = settings.LOGGING["handlers"]["console"]
        return [settings.LOGGING["filters"][name] for name in handler.get("filters", [])]

    def test_le_gestionnaire_console_masque_les_jetons(self):
        filters = self.console_filters()
        self.assertTrue(any(item.get("()") == "core.logging.MaskTokensFilter" for item in filters), filters)

    def test_post_sans_cookie_csrf_jeton_masque(self):
        records = []

        class Keep(logging.Handler):
            def emit(self, record):
                records.append(record)

        handler = Keep()
        handler.addFilter(resco_logging.MaskTokensFilter())
        logger = logging.getLogger("django.security.csrf")
        logger.addHandler(handler)
        try:
            response = Client(enforce_csrf_checks=True).post(self.path, {"password": "x"})
        finally:
            logger.removeHandler(handler)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(records)
        for record in records:
            self.assertNotIn(self.token, record.getMessage())
            self.assertIn("/gestion/connexion-annuaire/activation/", record.getMessage())
