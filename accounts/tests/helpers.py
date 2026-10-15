"""Outils communs aux tests de la connexion des agents."""

import itertools
import re
from contextlib import contextmanager
from unittest import mock

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from accounts import totp
from core import timeutils
from core.models import OutboundEmail, SecurityEvent, StaffUser
from core.tests.factories import make_user

_invited_counter = itertools.count(1)

# Mot de passe des comptes créés par core.tests.factories.make_user.
PASSWORD = "Mot-de-passe-de-test-1"
NEW_PASSWORD = "Nouveau-mot-de-passe-9"

# Un instant fixe pour les tests de codes : les codes ne dépendent plus de l'horloge réelle,
# donc pas de test qui échoue une fois sur mille à cheval sur deux périodes de 30 secondes.
FIXED_TIME = 1_800_000_000


@contextmanager
def clock_at(timestamp=FIXED_TIME):
    """Fait croire à accounts.totp que nous sommes à `timestamp` (secondes Unix)."""

    def fake_time_step(at=None, step_seconds=totp.STEP_SECONDS):
        return int((timestamp if at is None else at) // step_seconds)

    with mock.patch.object(totp, "time_step", fake_time_step):
        yield


def code_for(user_or_secret, at=FIXED_TIME):
    """Code à 6 chiffres que l'application d'authentification afficherait à l'instant `at`."""
    secret = getattr(user_or_secret, "totp_secret", user_or_secret)
    return totp.current_code(secret, at=at)


def make_agent(with_mfa=True, **extra):
    """Agent actif avec le mot de passe PASSWORD, et (par défaut) une double authentification activée."""
    user = make_user(**extra)
    if with_mfa:
        user.totp_secret = totp.generate_secret()
        user.totp_confirmed_at = timeutils.now()
        user.save(update_fields=["totp_secret", "totp_confirmed_at"])
    return user


def make_invited_user(**extra):
    """Compte créé par un administrateur : pas encore de mot de passe, pas de double authentification."""
    number = next(_invited_counter)
    return StaffUser.objects.create_user(
        email=f"nouvel.agent{number}@example.invalid", full_name="Nouvel Agent", role=StaffUser.Role.PROFESSOR, **extra
    )


def messages_of(response):
    """Textes des messages affichés dans la réponse ou en attente pour la page suivante."""
    context = getattr(response, "context", None)
    if context is not None:
        try:
            return [str(message) for message in context["messages"]]
        except KeyError:
            pass
    return [str(message) for message in get_messages(response.wsgi_request)]


def hidden_value(response, name):
    html = response.content.decode()
    match = re.search(r'name="%s" value="([^"]*)"' % re.escape(name), html)
    assert match, f"champ caché {name} introuvable"
    return match.group(1)


def last_email_link(address):
    """Adresse (chemin) du lien contenu dans le dernier e-mail mis en file pour `address`."""
    email = OutboundEmail.objects.filter(to_address=address).order_by("-pk").first()
    assert email is not None, f"aucun e-mail pour {address}"
    match = re.search(r"https?://[^/\s]+(/gestion/\S+)", email.body_text)
    assert match, "lien introuvable dans l'e-mail"
    return match.group(1)


class AccountsTestCase(TestCase):
    """Un agent avec double authentification (self.user) et des raccourcis de connexion."""

    def setUp(self):
        self.user = make_agent()

    # --- Étapes de la connexion -------------------------------------------------

    def post_password(self, email=None, password=PASSWORD, client=None, **extra):
        client = client or self.client
        data = {"email": email or self.user.email, "password": password}
        data.update(extra)
        return client.post(reverse("accounts:login"), data)

    def post_code(self, code, client=None):
        client = client or self.client
        return client.post(reverse("accounts:mfa_verify"), {"code": code})

    def full_login(self, client=None, user=None, at=FIXED_TIME):
        """Connexion complète par le parcours réel (mot de passe puis code)."""
        client = client or self.client
        user = user or self.user
        response = self.post_password(email=user.email, client=client)
        assert response.status_code == 302, "mot de passe refusé"
        with clock_at(at):
            response = self.post_code(code_for(user, at), client=client)
        assert response.status_code == 302, "code refusé"
        return client

    def force_agent_session(self, client, user=None):
        """Session d'agent connecté, créée directement (pour les tests qui ne portent pas sur la connexion)."""
        client.force_login(user or self.user)
        session = client.session
        session["mfa_verified"] = True
        session.save()
        return client

    # --- Lecture du résultat -----------------------------------------------------

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)

    def is_authenticated(self, client=None):
        session = (client or self.client).session
        return "_auth_user_id" in session

    def is_mfa_verified(self, client=None):
        return (client or self.client).session.get("mfa_verified") is True
