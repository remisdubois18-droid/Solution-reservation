"""Services de compte pour la connexion par l'annuaire (accounts/services.py).

Référence : docs/cadrage/05-connexion-annuaire.md, sections 6.3, 8.4, 9.5, 10.2 et 11.2. Couvre
directory_enabled, lookup_directory_entry, switch_auth_source, send_invitation (e-mail staff_ldap_welcome),
send_password_reset, reset_mfa, unlock, end_sessions et la commande resetmfa.

Les routes de l'annuaire (accounts:ldap_login et accounts:ldap_activation) sont ajoutées par une autre
tâche (vues de connexion). Tant qu'elles n'existent pas encore dans accounts/urls.py, le plan d'adresses de ce
fichier (`urlpatterns` ci-dessous) les déclare avec les mêmes noms et les mêmes adresses (contrat 20.1) ; dès
qu'elles existent, ce sont les vraies qui servent.
"""

import datetime as dt
import pathlib
import re
import uuid
from io import StringIO
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.http import Http404
from django.test import Client, override_settings
from django.urls import include, path, reverse
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode

from accounts import directory, services
from accounts import urls as accounts_urls
from accounts.authentication import SESSION_USER
from accounts.tests.helpers import PASSWORD, make_agent, make_invited_user
from accounts.tests.ldap_helpers import (
    FakeDirectory,
    LdapTestCase,
    fake_ldap,
    ldap_settings,
    make_ldap_agent,
    new_external_id,
)
from accounts.tokens import link_token_generator
from core import timeutils
from core.models import OutboundEmail, SecurityEvent, StaffUser
from core.services import mail
from resco import urls as site_urls

MODULE_DIR = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Plan d'adresses des tests : celui du site, plus les routes de la page annuaire si elles manquent encore
# ---------------------------------------------------------------------------


def _not_written_yet(request, *args, **kwargs):
    raise Http404


_LDAP_ROUTES = [
    path("connexion-annuaire", _not_written_yet, name="ldap_login"),
    path("connexion-annuaire/activation/<str:uidb64>/<str:token>/", _not_written_yet, name="ldap_activation"),
]
_existing_names = {pattern.name for pattern in accounts_urls.urlpatterns}
_accounts_patterns = accounts_urls.urlpatterns + [p for p in _LDAP_ROUTES if p.name not in _existing_names]

urlpatterns = []
for _pattern in site_urls.urlpatterns:
    if getattr(_pattern, "namespace", None) == "accounts":
        _pattern = path("gestion/", include((_accounts_patterns, "accounts"), namespace="accounts"))
    urlpatterns.append(_pattern)


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------

ACTIVATION_RE = re.compile(r"http://localhost:8000/gestion/connexion-annuaire/activation/([\w-]+)/([\w-]+)/")
LDAP_LOGIN_URL = "http://localhost:8000/gestion/connexion\n"  # page de connexion commune


def open_session(**data):
    """Session enregistrée en base avec ces clés ; renvoie sa clé."""
    store = SessionStore()
    for key, value in data.items():
        store[key] = value
    store.create()
    return store.session_key


def session_exists(key):
    return Session.objects.filter(session_key=key).exists()


def open_sessions(user):
    """Une session connectée et une étape intermédiaire (mot de passe accepté, code à saisir) pour `user`."""
    return open_session(_auth_user_id=str(user.pk), mfa_verified=True), open_session(**{SESSION_USER: user.pk})


@override_settings(ROOT_URLCONF=__name__)
class ServicesLdapTestCase(LdapTestCase):
    """Réglages LDAP valides, un administrateur (self.admin). Aucun appel à l'annuaire n'est permis :
    seules les fonctions de rattachement (lookup_directory_entry) en font, et elles ont leurs propres tests."""

    def setUp(self):
        super().setUp()
        self.admin = make_agent(role=StaffUser.Role.ADMIN)
        for name in ("lookup", "find_entry", "authenticate", "diagnose"):
            self.enterContext(mock.patch.object(directory, name, side_effect=AssertionError("annuaire appelé")))

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)

    def emails(self, user):
        return list(OutboundEmail.objects.filter(to_address=user.email).order_by("pk"))

    def only_email(self, user, kind):
        emails = self.emails(user)
        self.assertEqual([email.kind for email in emails], [kind])
        return emails[0]

    def assertActivationLink(self, email, user):
        """L'e-mail contient UN lien d'activation, valable pour ce compte et lui seul."""
        links = ACTIVATION_RE.findall(email.body_text)
        self.assertEqual(len(links), 1, email.body_text)
        uidb64, token = links[0]
        self.assertEqual(int(force_str(urlsafe_base64_decode(uidb64))), user.pk)
        # Vérification faite par l'application (compte relu en base) : chaque envoi annule les liens envoyés avant
        # (date d'annulation dans le jeton, accounts/tokens.py).
        self.assertTrue(link_token_generator.check_token(StaffUser.objects.get(pk=user.pk), token))
        return token

    def assertNoPasswordLink(self, email):
        self.assertNotIn("/gestion/invitation/", email.body_text)
        self.assertNotIn("/gestion/reinitialisation/", email.body_text)

    def assertUnchanged(self, user, **expected):
        fresh = StaffUser.objects.get(pk=user.pk)
        for name, value in expected.items():
            self.assertEqual(getattr(fresh, name), value, name)


# ---------------------------------------------------------------------------
# Fonction activée, recherche de rattachement
# ---------------------------------------------------------------------------


class DirectoryEnabledTests(LdapTestCase):
    def test_suit_le_reglage_de_l_uri(self):
        self.assertTrue(services.directory_enabled())
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertFalse(services.directory_enabled())

    def test_lookup_delegue_au_module_annuaire(self):
        expected = directory.DirectoryResult(directory.FOUND, external_id=new_external_id(), display_name="X")
        with mock.patch.object(directory, "lookup", return_value=expected) as spy:
            self.assertIs(services.lookup_directory_entry("camille.durand@resco.test"), expected)
        spy.assert_called_once_with("camille.durand@resco.test")

    def test_lookup_avec_le_faux_annuaire(self):
        fake = FakeDirectory()
        entry = fake.add_entry("Camille Durand")
        with fake_ldap(fake):
            found = services.lookup_directory_entry(entry.mail)
            missing = services.lookup_directory_entry("personne@resco.test")
        self.assertEqual(found.status, directory.FOUND)
        self.assertEqual(found.external_id, entry.external_id())
        self.assertEqual(found.display_name, "Camille Durand")
        self.assertEqual(missing.status, directory.NOT_FOUND)
        # Aucune liaison de l'agent : seul le compte de service s'est lié.
        self.assertEqual(fake.agent_binds(), [])

    def test_lookup_fonction_desactivee_sans_reseau(self):
        fake = FakeDirectory()
        with ldap_settings(RESCO_LDAP_URI=""), fake_ldap(fake):
            result = services.lookup_directory_entry("camille.durand@resco.test")
        self.assertEqual(result.status, directory.MISCONFIGURED)
        self.assertEqual(fake.calls, [])

    def test_identifiant_abrege(self):
        self.assertEqual(
            services.short_external_id("objectGUID:f31915d1-3c1a-4c3e-9a55-0123456789ab"), "objectGUID:f31915d1…"
        )
        self.assertEqual(services.short_external_id(""), "")


@override_settings(ROOT_URLCONF=__name__)
class LinkTests(LdapTestCase):
    def test_lien_d_activation(self):
        user = make_ldap_agent(with_mfa=False)
        link = services._link("ldap_activation", user)
        self.assertRegex(link, ACTIVATION_RE)
        uidb64, token = ACTIVATION_RE.match(link).groups()
        self.assertEqual(int(force_str(urlsafe_base64_decode(uidb64))), user.pk)
        self.assertTrue(default_token_generator.check_token(user, token))


# ---------------------------------------------------------------------------
# Bascule local → annuaire
# ---------------------------------------------------------------------------


class SwitchToDirectoryTests(ServicesLdapTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_agent(role=StaffUser.Role.PROFESSOR)  # local, mot de passe, double authentification
        self.external_id = new_external_id()

    def switch(self, user=None, external_id=None, **options):
        return services.switch_auth_source(
            user or self.user, "ldap", external_id=external_id or self.external_id, by=self.admin, **options
        )

    def test_effets_de_la_bascule(self):
        later = timeutils.now() + dt.timedelta(hours=1)
        StaffUser.objects.filter(pk=self.user.pk).update(failed_logins=4, locked_until=later)
        reset_token = default_token_generator.make_token(self.user)
        logged_in, pre_mfa = open_sessions(self.user)
        other = open_session(_auth_user_id=str(self.admin.pk), mfa_verified=True)

        self.assertTrue(self.switch())

        user = StaffUser.objects.get(pk=self.user.pk)
        self.assertEqual((user.auth_source, user.external_id), (StaffUser.AuthSource.LDAP, self.external_id))
        self.assertFalse(user.has_usable_password())
        self.assertEqual((user.failed_logins, user.locked_until), (0, None))
        self.assertEqual((user.ldap_failures, user.ldap_locked_until), (0, None))
        self.assertTrue(user.has_mfa)  # double authentification conservée
        # Les liens déjà envoyés (invitation, réinitialisation) meurent avec l'ancien mot de passe.
        self.assertFalse(default_token_generator.check_token(user, reset_token))
        # Sessions fermées, étape intermédiaire comprise ; celles des autres restent.
        self.assertFalse(session_exists(logged_in))
        self.assertFalse(session_exists(pre_mfa))
        self.assertTrue(session_exists(other))
        # L'objet passé en paramètre est à jour.
        self.assertEqual(self.user.auth_source, StaffUser.AuthSource.LDAP)
        self.assertEqual(self.user.external_id, self.external_id)
        self.assertFalse(self.user.has_usable_password())

    def test_le_mot_de_passe_local_ne_sert_plus(self):
        self.switch()
        response = Client().post(reverse("accounts:login"), {"email": self.user.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_USER, response.wsgi_request.session)

    def test_e_mail_sans_lien_si_la_double_authentification_existe(self):
        self.switch()
        email = self.only_email(self.user, "staff_ldap_welcome")
        self.assertIn("par l'annuaire", email.subject)
        self.assertIn(LDAP_LOGIN_URL, email.body_text)
        self.assertNotIn("/activation/", email.body_text)
        self.assertNoPasswordLink(email)
        self.assertIn(self.user.email, email.body_text)
        self.assertEqual(self.events("invitation_sent").get().detail, {"source": "ldap"})

    def test_e_mail_avec_lien_d_activation_sans_double_authentification(self):
        user = make_invited_user()
        self.assertTrue(self.switch(user))
        user.refresh_from_db()
        email = self.only_email(user, "staff_ldap_welcome")
        self.assertIn("Activez votre accès", email.subject)
        self.assertIn("valable 3 jours", email.body_text)
        self.assertActivationLink(email, user)
        self.assertNoPasswordLink(email)

    def test_double_authentification_reinitialisee_a_la_demande(self):
        self.switch(reset_mfa=True)
        user = StaffUser.objects.get(pk=self.user.pk)
        self.assertFalse(user.has_mfa)
        self.assertEqual((user.totp_secret, user.totp_confirmed_at, user.totp_last_step), ("", None, 0))
        self.assertEqual(self.events("mfa_reset").get().detail["by"], self.admin.pk)
        self.assertActivationLink(self.only_email(user, "staff_ldap_welcome"), user)

    def test_journal(self):
        open_sessions(self.user)
        self.switch()
        event = self.events("admin_auth_source_changed").get()
        self.assertEqual(event.user, self.user)
        self.assertEqual(event.detail["by"], self.admin.pk)
        self.assertEqual(event.detail["sessions_closed"], 2)
        changes = event.detail["changes"]
        self.assertEqual(changes["auth_source"], {"old": "local", "new": "ldap"})
        self.assertEqual(changes["external_id"], {"old": "", "new": services.short_external_id(self.external_id)})
        self.assertFalse(self.events("admin_ldap_relinked").exists())
        self.assertFalse(self.events("mfa_reset").exists())

    def test_seuls_les_champs_de_la_bascule_sont_ecrits(self):
        stale = StaffUser.objects.get(pk=self.user.pk)
        StaffUser.objects.filter(pk=self.user.pk).update(full_name="Nom changé ailleurs", contacts_scope="all")
        self.switch(stale)
        self.assertUnchanged(self.user, full_name="Nom changé ailleurs", contacts_scope="all", auth_source="ldap")

    def test_administrateur_relie_a_l_annuaire(self):
        # Version 1.1.0 : un administrateur peut se connecter par l'annuaire, tant qu'un autre administrateur local
        # actif reste (ici self.admin, le compte de secours).
        admin = make_agent(role=StaffUser.Role.ADMIN)
        self.switch(admin)
        self.assertUnchanged(admin, auth_source="ldap", role=StaffUser.Role.ADMIN)
        self.assertFalse(StaffUser.objects.get(pk=admin.pk).has_usable_password())

    def test_dernier_administrateur_local_refuse(self):
        # Seul administrateur local actif : c'est le compte de secours si l'annuaire ne répond plus.
        StaffUser.objects.filter(pk=self.user.pk).update(role=StaffUser.Role.ADMIN)
        StaffUser.objects.filter(pk=self.admin.pk).update(role=StaffUser.Role.MANAGER)
        make_ldap_agent(role=StaffUser.Role.ADMIN)  # un administrateur de l'annuaire ne compte pas comme secours
        with self.assertRaisesMessage(ValueError, services.last_local_admin_message()):
            self.switch()  # l'objet dit encore professeur : le rôle est relu en base, sous verrou
        self.assertUnchanged(self.user, auth_source="local", external_id="")
        self.assertTrue(StaffUser.objects.get(pk=self.user.pk).check_password(PASSWORD))
        self.assertEqual(self.emails(self.user), [])
        self.assertFalse(SecurityEvent.objects.exists())

    def test_administrateur_desactive_relie(self):
        # Un administrateur désactivé n'est pas un compte de secours : le relier ne retire rien.
        StaffUser.objects.filter(pk=self.user.pk).update(role=StaffUser.Role.ADMIN, is_active=False)
        StaffUser.objects.filter(pk=self.admin.pk).update(role=StaffUser.Role.MANAGER)
        self.switch()
        self.assertUnchanged(self.user, auth_source="ldap")

    def test_identifiant_absent_ou_mal_forme(self):
        guid = str(uuid.uuid4())
        for value in ("", "objectGUID", "objectGUID:", "objectGUID:zzz", f"uid:{guid}", f"objectGUID:{guid.upper()}",
                      f"objectGUID:{{{guid}}}", f" objectGUID:{guid}", f"objectGUID:{guid} ", f"OBJECTGUID:{guid}"):
            with self.subTest(value=value), self.assertRaisesMessage(ValueError, services.BAD_EXTERNAL_ID):
                services.switch_auth_source(self.user, "ldap", external_id=value, by=self.admin)
        self.assertUnchanged(self.user, auth_source="local", external_id="")
        self.assertEqual(self.emails(self.user), [])

    def test_les_deux_formes_d_identifiant_sont_acceptees(self):
        for attribute in directory.ID_ATTRIBUTES:
            with self.subTest(attribute=attribute):
                user = make_agent()
                self.switch(user, external_id=new_external_id(attribute))
                self.assertUnchanged(user, auth_source="ldap")

    def test_entree_deja_reliee_a_un_autre_compte(self):
        other = make_ldap_agent()
        with self.assertRaisesMessage(ValueError, services.ENTRY_ALREADY_LINKED):
            self.switch(external_id=other.external_id)
        self.assertUnchanged(self.user, auth_source="local")

    def test_fonction_desactivee(self):
        with ldap_settings(RESCO_LDAP_URI=""), self.assertRaisesMessage(ValueError, services.DIRECTORY_DISABLED):
            self.switch()
        self.assertUnchanged(self.user, auth_source="local")

    def test_source_inconnue(self):
        with self.assertRaisesMessage(ValueError, services.UNKNOWN_SOURCE):
            services.switch_auth_source(self.user, "oidc", external_id=self.external_id)

    def test_tout_ou_rien(self):
        """Si l'e-mail ne peut pas être mis en file, rien n'est changé (même transaction)."""
        logged_in, pre_mfa = open_sessions(self.user)
        with mock.patch.object(mail, "enqueue", side_effect=RuntimeError("panne")), self.assertRaises(RuntimeError):
            self.switch()
        self.assertUnchanged(self.user, auth_source="local", external_id="")
        self.assertTrue(StaffUser.objects.get(pk=self.user.pk).check_password(PASSWORD))
        self.assertTrue(session_exists(logged_in) and session_exists(pre_mfa))
        self.assertFalse(SecurityEvent.objects.exists())

    def test_aucun_e_mail_pour_un_compte_desactive(self):
        StaffUser.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertFalse(self.switch())
        self.assertUnchanged(self.user, auth_source="ldap")
        self.assertEqual(self.emails(self.user), [])


# ---------------------------------------------------------------------------
# Bascule annuaire → local
# ---------------------------------------------------------------------------


class SwitchToLocalTests(ServicesLdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        later = timeutils.now() + dt.timedelta(minutes=30)
        StaffUser.objects.filter(pk=self.agent.pk).update(
            failed_logins=3, locked_until=later, ldap_failures=2, ldap_locked_until=later
        )
        self.agent.refresh_from_db()

    def test_effets_et_invitation(self):
        old_id = self.agent.external_id
        logged_in, pre_mfa = open_sessions(self.agent)
        self.assertTrue(services.switch_auth_source(self.agent, "local", by=self.admin))

        agent = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual((agent.auth_source, agent.external_id), ("local", ""))
        self.assertFalse(agent.has_usable_password())  # jusqu'à l'invitation
        self.assertEqual((agent.failed_logins, agent.locked_until, agent.ldap_failures, agent.ldap_locked_until),
                         (0, None, 0, None))
        self.assertTrue(agent.has_mfa)  # double authentification conservée
        self.assertFalse(session_exists(logged_in) or session_exists(pre_mfa))

        email = self.only_email(agent, "staff_invitation")
        match = re.search(r"http://localhost:8000(/gestion/invitation/[\w-]+/[\w-]+/)", email.body_text)
        self.assertIsNotNone(match)
        # Le lien d'invitation fonctionne : la personne choisit son mot de passe local.
        self.assertContains(Client().get(match.group(1)), 'name="new_password1"')

        event = self.events("admin_auth_source_changed").get()
        self.assertEqual(event.detail["changes"]["auth_source"], {"old": "ldap", "new": "local"})
        self.assertEqual(event.detail["changes"]["external_id"], {"old": services.short_external_id(old_id), "new": ""})

    def test_possible_fonction_desactivee(self):
        """C'est la sortie de secours quand la fonction est fermée (section 12.1)."""
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertTrue(services.switch_auth_source(self.agent, "local", by=self.admin))
        self.assertUnchanged(self.agent, auth_source="local", external_id="")
        self.only_email(self.agent, "staff_invitation")

    def test_les_anciens_liens_d_activation_meurent(self):
        agent = make_ldap_agent(with_mfa=False)
        token = default_token_generator.make_token(agent)
        services.switch_auth_source(agent, "local")
        self.assertFalse(default_token_generator.check_token(StaffUser.objects.get(pk=agent.pk), token))

    def test_identifiant_refuse(self):
        with self.assertRaisesMessage(ValueError, services.BAD_EXTERNAL_ID):
            services.switch_auth_source(self.agent, "local", external_id=new_external_id())
        self.assertUnchanged(self.agent, auth_source="ldap")

    def test_identifiant_none_accepte(self):
        services.switch_auth_source(self.agent, StaffUser.AuthSource.LOCAL, external_id=None)
        self.assertUnchanged(self.agent, auth_source="local", external_id="")

    def test_compte_deja_local(self):
        user = make_agent()
        with self.assertRaisesMessage(ValueError, services.ALREADY_LOCAL):
            services.switch_auth_source(user, "local")
        self.assertTrue(StaffUser.objects.get(pk=user.pk).check_password(PASSWORD))
        self.assertEqual(self.emails(user), [])


# ---------------------------------------------------------------------------
# Nouveau rattachement (annuaire → annuaire)
# ---------------------------------------------------------------------------


class RelinkTests(ServicesLdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.old_id = self.agent.external_id
        self.new_id = new_external_id()
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_failures=3, ldap_locked_until=timeutils.now())

    def test_double_authentification_conservee_sans_e_mail(self):
        logged_in, pre_mfa = open_sessions(self.agent)
        self.assertFalse(services.switch_auth_source(self.agent, "ldap", external_id=self.new_id, by=self.admin))
        self.assertUnchanged(self.agent, external_id=self.new_id, ldap_failures=0, ldap_locked_until=None)
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).has_mfa)
        self.assertFalse(session_exists(logged_in) or session_exists(pre_mfa))
        self.assertEqual(self.emails(self.agent), [])
        event = self.events("admin_ldap_relinked").get()
        self.assertEqual(event.detail["by"], self.admin.pk)
        self.assertEqual(
            event.detail["changes"],
            {"external_id": {"old": services.short_external_id(self.old_id), "new": services.short_external_id(self.new_id)}},
        )
        self.assertFalse(self.events("admin_auth_source_changed").exists())

    def test_avec_reinitialisation_de_la_double_authentification(self):
        self.assertTrue(
            services.switch_auth_source(self.agent, "ldap", external_id=self.new_id, reset_mfa=True, by=self.admin)
        )
        agent = StaffUser.objects.get(pk=self.agent.pk)
        self.assertFalse(agent.has_mfa)
        self.assertActivationLink(self.only_email(agent, "staff_ldap_welcome"), agent)
        self.assertEqual(self.events("mfa_reset").get().detail["by"], self.admin.pk)
        self.assertTrue(self.events("admin_ldap_relinked").exists())

    def test_activation_en_attente_un_nouveau_lien_remplace_l_ancien(self):
        agent = make_ldap_agent(with_mfa=False)
        old_token = default_token_generator.make_token(agent)
        self.assertTrue(services.switch_auth_source(agent, "ldap", external_id=self.new_id))
        agent.refresh_from_db()
        self.assertFalse(default_token_generator.check_token(agent, old_token))
        self.assertActivationLink(self.only_email(agent, "staff_ldap_welcome"), agent)

    def test_meme_entree(self):
        # Même entrée : règle du déblocage (section 8.4), un seul essai d'annuaire rendu (N − 1 = 2), jamais N.
        services.switch_auth_source(self.agent, "ldap", external_id=self.old_id)
        self.assertUnchanged(self.agent, external_id=self.old_id, ldap_failures=2, ldap_locked_until=None)

    def test_l_identifiant_entier_n_est_jamais_journalise(self):
        services.switch_auth_source(self.agent, "ldap", external_id=self.new_id, reset_mfa=True, by=self.admin)
        services.switch_auth_source(self.agent, "local", by=self.admin)
        logged = str(list(SecurityEvent.objects.values_list("detail", flat=True)))
        mails = " ".join(OutboundEmail.objects.values_list("body_text", flat=True))
        for value in (self.old_id, self.new_id, self.old_id.split(":")[1], self.new_id.split(":")[1]):
            self.assertNotIn(value, logged)
            self.assertNotIn(value, mails)


# ---------------------------------------------------------------------------
# Invitation, e-mail d'activation, mot de passe oublié
# ---------------------------------------------------------------------------


class InvitationTests(ServicesLdapTestCase):
    def test_compte_annuaire_sans_double_authentification(self):
        agent = make_ldap_agent(with_mfa=False)
        services.send_invitation(agent)
        email = self.only_email(agent, "staff_ldap_welcome")
        self.assertActivationLink(email, agent)
        self.assertNoPasswordLink(email)
        self.assertIn("valable 3 jours", email.body_text)
        self.assertIn(agent.full_name, email.body_text)
        self.assertIn(LDAP_LOGIN_URL, email.body_text)
        self.assertNotIn(agent.external_id.split(":")[1], email.body_text)
        self.assertEqual(self.events("invitation_sent").get().user, agent)

    def test_compte_annuaire_deja_active(self):
        agent = make_ldap_agent()
        services.send_invitation(agent)
        email = self.only_email(agent, "staff_ldap_welcome")
        self.assertEqual(ACTIVATION_RE.findall(email.body_text), [])
        self.assertNoPasswordLink(email)
        self.assertIn(LDAP_LOGIN_URL, email.body_text)

    def test_compte_annuaire_fonction_desactivee(self):
        agent = make_ldap_agent(with_mfa=False)
        with ldap_settings(RESCO_LDAP_URI=""), self.assertRaisesMessage(ValueError, services.DIRECTORY_DISABLED):
            services.send_invitation(agent)
        self.assertEqual(self.emails(agent), [])
        self.assertFalse(self.events("invitation_sent").exists())

    def test_compte_local_inchange(self):
        user = make_invited_user()
        services.send_invitation(user)
        email = self.only_email(user, "staff_invitation")
        self.assertRegex(email.body_text, r"http://localhost:8000/gestion/invitation/[\w-]+/[\w-]+/")
        self.assertEqual(self.events("invitation_sent").get().detail, {})

    def test_mot_de_passe_oublie_refuse_pour_un_compte_annuaire(self):
        agent = make_ldap_agent()
        with self.assertRaisesMessage(ValueError, services.NO_LOCAL_PASSWORD):
            services.send_password_reset(agent)
        self.assertEqual(self.emails(agent), [])
        self.assertFalse(self.events("password_reset_sent").exists())

    def test_mot_de_passe_oublie_inchange_pour_un_compte_local(self):
        user = make_agent()
        services.send_password_reset(user)
        self.assertRegex(
            self.only_email(user, "staff_password_reset").body_text,
            r"http://localhost:8000/gestion/reinitialisation/[\w-]+/[\w-]+/",
        )

    def test_gabarits_en_francais_sans_secret(self):
        for name in ("staff_ldap_welcome.txt", "staff_ldap_welcome.subject.txt"):
            text = (MODULE_DIR / "templates" / "emails" / name).read_text(encoding="utf-8")
            text = re.sub(r"\{[{%#].*?[}%#]\}", "", text)
            with self.subTest(template=name):
                # Espace insécable avant « : ; ? ! » et à l'intérieur des guillemets.
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)»] [:;?!](?!//)")
                self.assertNotRegex(text, r"« | »")
                # Aucun autre secret que le lien : ni mot de passe, ni identifiant d'entrée, ni jeton.
                self.assertNotRegex(text, r"(?i)password|external_id|token|totp")


# ---------------------------------------------------------------------------
# Réinitialisation de la double authentification, déblocage
# ---------------------------------------------------------------------------


class ResetMfaTests(ServicesLdapTestCase):
    def test_compte_annuaire_recoit_aussitot_l_e_mail_d_activation(self):
        agent = make_ldap_agent()
        logged_in, pre_mfa = open_sessions(agent)
        self.assertTrue(services.reset_mfa(agent, by=self.admin))
        agent.refresh_from_db()
        self.assertFalse(agent.has_mfa)
        self.assertFalse(session_exists(logged_in) or session_exists(pre_mfa))
        event = self.events("mfa_reset").get()
        self.assertEqual((event.detail["by"], event.detail["sessions_closed"]), (self.admin.pk, 2))
        email = self.only_email(agent, "staff_ldap_welcome")
        self.assertActivationLink(email, agent)
        self.assertNoPasswordLink(email)

    def test_fonction_desactivee_pas_d_e_mail(self):
        agent = make_ldap_agent()
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertFalse(services.reset_mfa(agent))
        self.assertFalse(StaffUser.objects.get(pk=agent.pk).has_mfa)
        self.assertEqual(self.emails(agent), [])

    def test_compte_local_lien_d_activation_par_e_mail(self):
        # Compte local : le lien d'activation part aussi (constat d'audit : le mot de passe seul ne suffit plus pour
        # enregistrer un téléphone). Compte désactivé : aucun e-mail.
        user = make_agent()
        self.assertTrue(services.reset_mfa(user))
        self.assertFalse(StaffUser.objects.get(pk=user.pk).has_mfa)
        self.assertEqual([email.kind for email in self.emails(user)], ["staff_mfa_activation"])
        inactive = make_agent(is_active=False)
        self.assertFalse(services.reset_mfa(inactive))
        self.assertEqual(self.emails(inactive), [])


class UnlockTests(ServicesLdapTestCase):
    def locked_agent(self, ldap_failures):
        agent = make_ldap_agent()
        later = timeutils.now() + dt.timedelta(minutes=35)
        StaffUser.objects.filter(pk=agent.pk).update(
            failed_logins=5, locked_until=later, ldap_failures=ldap_failures, ldap_locked_until=later
        )
        agent.refresh_from_db()
        return agent

    def test_un_seul_essai_apres_le_deblocage(self):
        self.assertEqual(directory.lock_policy(), (3, 35))  # S = 5, W = 30
        agent = self.locked_agent(3)
        services.unlock(agent, by=self.admin)
        self.assertUnchanged(agent, failed_logins=0, locked_until=None, ldap_failures=2, ldap_locked_until=None)
        self.assertEqual((agent.ldap_failures, agent.ldap_locked_until), (2, None))  # objet à jour
        self.assertEqual(self.events("account_unlocked").get().detail["by"], self.admin.pk)

    def test_un_compteur_deja_bas_ne_change_pas(self):
        for failures in (0, 1, 2):
            with self.subTest(failures=failures):
                agent = self.locked_agent(failures)
                services.unlock(agent)
                self.assertUnchanged(agent, ldap_failures=failures, ldap_locked_until=None)

    def test_seuil_de_l_annuaire_a_3(self):
        with ldap_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD="3"):
            self.assertEqual(directory.lock_policy()[0], 1)
            agent = self.locked_agent(1)
            services.unlock(agent)
        self.assertUnchanged(agent, ldap_failures=0, ldap_locked_until=None)

    def test_compteur_relu_en_base(self):
        agent = make_ldap_agent()  # l'objet en mémoire croit ldap_failures = 0
        StaffUser.objects.filter(pk=agent.pk).update(ldap_failures=7, ldap_locked_until=timeutils.now())
        services.unlock(agent)
        self.assertUnchanged(agent, ldap_failures=2, ldap_locked_until=None)
        self.assertEqual(agent.ldap_failures, 2)

    def test_compte_local_inchange(self):
        user = make_agent()
        StaffUser.objects.filter(pk=user.pk).update(failed_logins=5, locked_until=timeutils.now())
        services.unlock(user, by=self.admin)
        self.assertUnchanged(user, failed_logins=0, locked_until=None)


# ---------------------------------------------------------------------------
# Fermeture des sessions
# ---------------------------------------------------------------------------


class EndSessionsTests(ServicesLdapTestCase):
    def test_ferme_aussi_l_etape_intermediaire(self):
        user = make_agent()
        other = make_agent()
        mine = open_sessions(user)
        theirs = open_sessions(other)
        self.assertEqual(services.end_sessions(user), 2)
        self.assertFalse(any(session_exists(key) for key in mine))
        self.assertTrue(all(session_exists(key) for key in theirs))

    def test_etape_intermediaire_ouverte_par_la_vraie_page_de_connexion(self):
        user = make_agent()
        client = Client()
        response = client.post(reverse("accounts:login"), {"email": user.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        key = client.session.session_key
        self.assertTrue(session_exists(key))
        self.assertEqual(services.end_sessions(user), 1)
        self.assertFalse(session_exists(key))
        # L'étape « code » n'est plus accessible depuis ce navigateur.
        self.assertRedirects(client.get(reverse("accounts:mfa_verify")), reverse("accounts:login"),
                             fetch_redirect_response=False)

    def test_session_conservee_a_la_demande(self):
        user = make_agent()
        logged_in, pre_mfa = open_sessions(user)
        self.assertEqual(services.end_sessions(user, keep_session_key=logged_in), 1)
        self.assertTrue(session_exists(logged_in))
        self.assertFalse(session_exists(pre_mfa))


# ---------------------------------------------------------------------------
# Commande resetmfa
# ---------------------------------------------------------------------------


class ResetMfaCommandTests(ServicesLdapTestCase):
    def run_command(self, user):
        out = StringIO()
        call_command("resetmfa", "--email", user.email, stdout=out)
        return out.getvalue()

    def test_compte_annuaire(self):
        agent = make_ldap_agent()
        StaffUser.objects.filter(pk=agent.pk).update(ldap_failures=3, ldap_locked_until=timeutils.now())
        output = self.run_command(agent)
        self.assertIn("un e-mail d'activation a été envoyé", output)
        self.assertIn(agent.email, output)
        self.assertNotIn("à sa prochaine connexion", output)
        agent.refresh_from_db()
        self.assertFalse(agent.has_mfa)
        self.assertEqual((agent.ldap_failures, agent.ldap_locked_until), (2, None))
        self.assertActivationLink(self.only_email(agent, "staff_ldap_welcome"), agent)

    def test_compte_annuaire_fonction_desactivee(self):
        agent = make_ldap_agent()
        with ldap_settings(RESCO_LDAP_URI=""):
            output = self.run_command(agent)
        self.assertIn("aucun e-mail d'activation n'a été envoyé", output)
        # Le bouton que la fiche du compte propose vraiment (compte en « Invitation en attente »).
        self.assertIn("cliquez sur « Renvoyer l'invitation » sur sa fiche", output)
        self.assertNotIn("renvoyez l'e-mail d'activation", output)
        self.assertEqual(self.emails(agent), [])

    def test_compte_local_desactive_le_bouton_de_la_fiche(self):
        user = make_agent()
        StaffUser.objects.filter(pk=user.pk).update(is_active=False)
        output = self.run_command(user)
        self.assertIn("aucun e-mail d'activation n'a été envoyé", output)
        self.assertIn("« Envoyer le lien d'activation du téléphone »", output)
        self.assertIn("« Renvoyer l'invitation »", output)
        self.assertNotIn("renvoyez-lui l'e-mail d'activation", output)
        self.assertEqual(self.emails(user), [])

    def test_compte_local_message(self):
        user = make_agent()
        output = self.run_command(user)
        self.assertIn("Un e-mail d'activation a été envoyé", output)
        self.assertIn("--mot-de-passe-suffit", output)
        self.assertNotIn("annuaire", output)
        self.assertEqual([email.kind for email in self.emails(user)], ["staff_mfa_activation"])
