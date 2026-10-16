"""Outils communs aux tests de la connexion par le compte Microsoft (OIDC) : faux fournisseur, comptes, parcours."""

import itertools
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import oidc, totp
from accounts.tests.oidc_provider import FakeProvider
from core import timeutils
from core.models import SecurityEvent, StaffUser

_counter = itertools.count(1)


def make_oidc_agent(provider=None, with_mfa=True, external_id=None, **extra):
    """Agent relié à un compte Microsoft, tel que le crée l'administrateur : source « oidc », identifiant épinglé
    (celui de l'agent du faux fournisseur par défaut), mot de passe local inutilisable, double authentification."""
    number = next(_counter)
    values = {
        "email": f"agent.microsoft{number}@example.invalid",
        "full_name": f"Agent Microsoft {number}",
        "role": StaffUser.Role.PROFESSOR,
        **extra,
    }
    user = StaffUser.objects.create_user(
        auth_source=StaffUser.AuthSource.OIDC,
        external_id=external_id or provider.external_id(),
        **values,
    )
    if with_mfa:
        user.totp_secret = totp.generate_secret()
        user.totp_confirmed_at = timeutils.now()
        user.save(update_fields=["totp_secret", "totp_confirmed_at"])
    return user


def query_of(url):
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


def path_of(url):
    parts = urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


def events(kind):
    return list(SecurityEvent.objects.filter(kind=kind).order_by("pk"))


class OidcTestCase(TestCase):
    """Base des tests : un vrai serveur HTTPS (faux fournisseur) pour toute la classe, la configuration
    RESCO_OIDC_* qui le désigne, et la résolution de son nom redirigée vers 127.0.0.1."""

    provider_host = "login.microsoftonline.com"
    provider_tenant = None  # None : celui du faux fournisseur ; "" : fournisseur générique (sans locataire)
    extra_settings = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        kwargs = {"host": cls.provider_host}
        if cls.provider_tenant is not None:
            kwargs["tenant_id"] = cls.provider_tenant
        cls.provider = FakeProvider(**kwargs).start()
        cls.addClassCleanup(cls.provider.stop)

    def setUp(self):
        super().setUp()
        self.provider.reset()
        oidc.reset_state()
        self.addCleanup(oidc.reset_state)
        settings = override_settings(**self.provider.settings(**self.extra_settings))
        settings.enable()
        self.addCleanup(settings.disable)
        patcher = mock.patch.object(oidc, "_resolve", lambda host, port: [("127.0.0.1", port)])
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- parcours -----------------------------------------------------------------------------------------

    def start_login(self, client=None, data=None):
        """POST du bouton « Se connecter avec Microsoft ». Renvoie la réponse (redirection vers le fournisseur)."""
        return (client or self.client).post(reverse("accounts:oidc_login"), data or {})

    def callback_url(self, start_response):
        """Ce que ferait le navigateur chez le faux fournisseur : adresse de retour avec code et state."""
        self.assertEqual(start_response.status_code, 302, start_response.content[:500])
        return self.provider.authorize(query_of(start_response["Location"]))

    def come_back(self, start_response, client=None):
        return (client or self.client).get(path_of(self.callback_url(start_response)))

    def full_login(self, client=None):
        """Départ puis retour ; renvoie la réponse du retour."""
        return self.come_back(self.start_login(client), client)

    def assert_not_logged_in(self, client=None):
        session = (client or self.client).session
        self.assertNotIn("_auth_user_id", session)
        self.assertNotEqual(session.get("mfa_verified"), True)

    def assert_logged_in(self, user, client=None):
        session = (client or self.client).session
        self.assertEqual(session.get("_auth_user_id"), str(user.pk))
        self.assertIs(session.get("mfa_verified"), True)

    def token_calls(self):
        return [request for request in self.provider.requests if request[0] == "POST"]
