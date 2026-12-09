"""Première connexion d'un compte de l'annuaire par le lien reçu par e-mail (accounts.views.ldap_activation).

Référence : docs/cadrage/05-connexion-annuaire.md, sections 4.3 (activation par lien), 4.4 (messages), 9.5 et 10.2
(e-mails d'activation après une bascule ou une réinitialisation de la double authentification), 15.1.

Parcours : lien signé (3 jours) → mot de passe de session, vérifié par l'annuaire dans la limite du budget du compte →
activation de la double authentification (mfa_setup, inchangée) → connecté. L'annuaire est remplacé par un faux
`accounts.directory.authenticate` (appels comptés : jamais d'appel sans lien valable), puis, de bout en bout, par le
faux annuaire de ldap_helpers.py et par le banc OpenLDAP réel (ignoré s'il ne tourne pas, sauf avec
RESCO_BANC_REQUIS=1).
"""

import datetime as dt
import re
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.test import Client, TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts import directory, services, totp, views
from accounts.authentication import SESSION_SECRET
from accounts.directory import DirectoryResult
from accounts.forms import (
    LDAP_OUT_OF_SERVICE_MESSAGE,
    LDAP_PASSWORD_REFUSED_MESSAGE,
    LDAP_UNAVAILABLE_MESSAGE,
    TOO_MANY_ATTEMPTS_MESSAGE,
)
from accounts.tests.helpers import (
    FIXED_TIME,
    PASSWORD,
    clock_at,
    code_for,
    last_email_link,
    make_invited_user,
    messages_of,
)
from accounts.tests.ldap_helpers import (
    AGENT_PASSWORD,
    SENTINEL_PASSWORD,
    FakeDirectory,
    LdapTestCase,
    fake_ldap,
    ldap_settings,
    make_ldap_agent,
    new_external_id,
)
from accounts.tests.test_directory_banc import (
    MAILS,
    PASSWORDS,
    BancMixin,
    admin_connection,
    agent_dn,
    entry_attributes,
)
from accounts.tests.test_pages import form_controls, inline_code_problems
from core.models import OutboundEmail, SecurityEvent, StaffUser

ACCEPTED = DirectoryResult(directory.OK)
REFUSED = DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="password")
ACTIVATION_PATH = re.compile(r"^/gestion/connexion-annuaire/activation/[\w-]+/[\w-]+/$")


def activation_url(user, token=None):
    """Adresse d'activation d'un compte (jeton valable par défaut), comme celle de l'e-mail."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    return reverse("accounts:ldap_activation", args=[uid, token or default_token_generator.make_token(user)])


class ActivationTestCase(LdapTestCase):
    """Réglages LDAP valides, un agent de l'annuaire SANS double authentification (self.agent) et le lien de son
    e-mail d'activation (self.link), un faux `directory.authenticate` qui accepte le mot de passe par défaut."""

    def setUp(self):
        super().setUp()
        self.authenticate = self.enterContext(mock.patch.object(directory, "authenticate", return_value=ACCEPTED))
        self.enterContext(clock_at())
        self.agent = make_ldap_agent(with_mfa=False)
        services.send_invitation(self.agent)
        self.link = last_email_link(self.agent.email)

    def activate(self, password=AGENT_PASSWORD, client=None, link=None):
        return (client or self.client).post(link or self.link, {"password": password})

    def enroll(self, client=None):
        """Étape 2 : code QR (mfa_setup), puis premier code. Renvoie la réponse du POST."""
        client = client or self.client
        page = client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        secret = client.session[SESSION_SECRET]
        return client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)

    def fresh(self, user=None):
        return StaffUser.objects.get(pk=(user or self.agent).pk)

    def assertInvalidLink(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/link_invalid.html")
        self.assertNotIn("pre_mfa_user_id", response.wsgi_request.session)


# ---------------------------------------------------------------------------
# Parcours complet (section 4.3)
# ---------------------------------------------------------------------------


class ActivationEndToEndTests(ActivationTestCase):
    def test_e_mail_lien_mot_de_passe_code_qr_connexion(self):
        email = OutboundEmail.objects.get(to_address=self.agent.email)
        self.assertEqual(email.kind, "staff_ldap_welcome")
        self.assertRegex(self.link, ACTIVATION_PATH)

        # 1. Le lien : la page s'affiche, rien n'est modifié, aucun appel à l'annuaire.
        before = self.fresh()
        page = self.client.get(self.link)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, self.agent.full_name)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.fresh().password, before.password)
        self.assertFalse(SecurityEvent.objects.exclude(kind="invitation_sent").exists())

        # 2. Le mot de passe de session : vérifié par l'annuaire, puis étape intermédiaire vers le code QR.
        response = self.activate(password=SENTINEL_PASSWORD)
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.authenticate.assert_called_once_with(self.agent.external_id, SENTINEL_PASSWORD)
        self.assertIn(views.LDAP_ACTIVATION_OK_MESSAGE, messages_of(response))
        session = self.client.session
        self.assertEqual(session["pre_mfa_user_id"], self.agent.pk)
        self.assertNotIn("_auth_user_id", session)
        self.assertEqual(self.events("login_password_ok").get().detail, {"source": "ldap"})

        # 3. Le code QR et le premier code : double authentification activée, agent connecté.
        response = self.enroll()
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        session = self.client.session
        self.assertEqual(session["_auth_user_id"], str(self.agent.pk))
        self.assertIs(session["mfa_verified"], True)
        user = self.fresh()
        self.assertTrue(user.has_mfa)
        self.assertEqual(user.ldap_failures, 0)
        self.assertEqual(self.events("mfa_enrolled").count(), 1)
        self.assertEqual(self.events("login_success").count(), 1)
        self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 200)
        for value in SecurityEvent.objects.values_list("detail", flat=True):
            self.assertNotIn(SENTINEL_PASSWORD, str(value))

        # 4. Le lien est mort (première connexion complète) : page « lien invalide », sans appel à l'annuaire.
        self.assertInvalidLink(Client().get(self.link))
        self.assertInvalidLink(self.activate(client=Client()))
        self.assertEqual(self.authenticate.call_count, 1)

        # 5. Les fois suivantes : la page « Connexion avec l'annuaire », avec le code du nouveau téléphone.
        later = FIXED_TIME + 120
        with clock_at(later):
            response = Client().post(
                reverse("accounts:ldap_login"),
                {"email": user.email, "password": AGENT_PASSWORD, "code": code_for(user, later)},
            )
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertEqual(self.authenticate.call_count, 2)

    def test_le_lien_reste_valable_jusqu_a_la_connexion_complete(self):
        """Consulter le lien (analyse automatique par la messagerie), se tromper de mot de passe ou abandonner au
        code QR ne consomme pas le lien."""
        self.client.get(self.link)
        self.client.get(self.link)
        self.authenticate.return_value = REFUSED
        self.assertContains(self.activate(), escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        self.authenticate.return_value = ACCEPTED
        self.assertEqual(self.activate().status_code, 302)  # puis abandon au code QR
        response = self.activate(client=Client())
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)

    def test_un_nouveau_lien_ne_revoque_pas_l_ancien(self):
        an_hour_later = default_token_generator._now() + dt.timedelta(hours=1)
        with mock.patch.object(default_token_generator, "_now", return_value=an_hour_later):
            services.send_invitation(self.agent)  # « Renvoyer l'e-mail d'activation », une heure plus tard
        second = last_email_link(self.agent.email)
        self.assertNotEqual(second, self.link)
        for link in (self.link, second):
            self.assertEqual(Client().get(link).status_code, 200)

    def test_double_authentification_activee_dans_un_autre_onglet(self):
        self.activate()
        other = Client()
        self.activate(client=other)
        self.assertEqual(self.enroll().status_code, 302)
        # L'autre onglet arrive après : mfa_setup le renvoie vers la saisie du code, sans rien remplacer.
        secret = self.fresh().totp_secret
        response = other.get(reverse("accounts:mfa_setup"))
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertEqual(self.fresh().totp_secret, secret)

    def test_apres_reinitialisation_de_la_double_authentification(self):
        """Téléphone perdu (section 10.2) : l'administrateur réinitialise, l'agent reçoit un nouveau lien."""
        self.activate()
        self.enroll()
        logged_in = self.client
        OutboundEmail.objects.all().delete()
        self.assertTrue(services.reset_mfa(self.fresh()))
        # Les sessions de l'agent sont fermées.
        self.assertRedirects(
            logged_in.get(reverse("staff:agenda")),
            reverse("accounts:login") + "?suite=/gestion/agenda",
            fetch_redirect_response=False,
        )
        link = last_email_link(self.agent.email)
        self.assertRegex(link, ACTIVATION_PATH)
        client = Client()
        self.assertEqual(self.activate(client=client, link=link).status_code, 302)
        self.assertEqual(self.enroll(client).status_code, 302)
        self.assertTrue(self.fresh().has_mfa)

    def test_apres_bascule_d_un_compte_local_invite(self):
        """Compte local invité (sans mot de passe ni double authentification) relié à l'annuaire (section 9.5) :
        l'ancienne invitation meurt, l'e-mail d'activation fonctionne."""
        local = make_invited_user()
        services.send_invitation(local)
        invitation = last_email_link(local.email)
        services.switch_auth_source(local, "ldap", external_id=new_external_id())
        activation = last_email_link(local.email)
        self.assertRegex(activation, ACTIVATION_PATH)
        self.assertInvalidLink(Client().get(invitation))
        client = Client()
        self.assertEqual(self.activate(client=client, link=activation).status_code, 302)
        self.assertEqual(self.enroll(client).status_code, 302)
        self.assertEqual(client.session["_auth_user_id"], str(local.pk))


# ---------------------------------------------------------------------------
# Liens refusés : aucun appel à l'annuaire (règle d'or, section 4.1)
# ---------------------------------------------------------------------------


class InvalidLinkTests(ActivationTestCase):
    def assertRefusedLink(self, url):
        for response in (Client().get(url), Client().post(url, {"password": AGENT_PASSWORD})):
            self.assertInvalidLink(response)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.events("link_invalid").last().detail, {"purpose": "ldap_activation"})

    def test_jeton_forge(self):
        self.assertRefusedLink(activation_url(self.agent, token="dgjjb5-0123456789abcdef0123456789abcdef"))

    def test_identifiant_illisible(self):
        self.assertRefusedLink("/gestion/connexion-annuaire/activation/AAAA/inconnu/")
        self.assertRefusedLink("/gestion/connexion-annuaire/activation/" + "M" * 40 + "/x/")

    def test_lien_expire_apres_trois_jours(self):
        real_now = default_token_generator._now()
        with mock.patch.object(default_token_generator, "_now", return_value=real_now + dt.timedelta(days=3, hours=1)):
            self.assertRefusedLink(self.link)

    def test_compte_local(self):
        local = make_invited_user()  # ni mot de passe ni double authentification, comme un compte à activer
        self.assertRefusedLink(activation_url(local))

    def test_compte_deja_active(self):
        self.assertRefusedLink(activation_url(make_ldap_agent(with_mfa=True)))

    def test_compte_desactive(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(is_active=False)
        self.assertRefusedLink(self.link)

    def test_adresse_du_compte_modifiee(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(email="nouvelle.adresse@example.invalid")
        self.assertRefusedLink(self.link)

    def test_compte_relie_a_une_autre_entree(self):
        services.switch_auth_source(self.fresh(), "ldap", external_id=new_external_id())  # mot de passe régénéré
        self.assertRefusedLink(self.link)

    def test_limite_des_liens_invalides(self):
        with mock.patch.object(views, "INVALID_LINK_LIMIT", 1):
            self.assertInvalidLink(self.client.get("/gestion/connexion-annuaire/activation/AAAA/x/"))
            response = self.client.get("/gestion/connexion-annuaire/activation/AAAA/y/")
        self.assertEqual(response.status_code, 429)
        self.assertTemplateUsed(response, "accounts/too_many.html")

    def test_double_authentification_inaccessible_autrement(self):
        """Seul le lien d'activation ouvre mfa_setup à un compte de l'annuaire."""
        self.assertRedirects(
            self.client.get(reverse("accounts:mfa_setup")), reverse("accounts:login"), fetch_redirect_response=False
        )
        for password in (AGENT_PASSWORD, PASSWORD, ""):
            self.client.post(reverse("accounts:login"), {"email": self.agent.email, "password": password})
            self.assertNotIn("pre_mfa_user_id", self.client.session)
        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        token = default_token_generator.make_token(self.agent)
        self.assertInvalidLink(self.client.get(reverse("accounts:invitation", args=[uid, token])))
        response = self.client.post(
            reverse("accounts:ldap_login"), {"email": self.agent.email, "password": AGENT_PASSWORD, "code": "123456"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(self.authenticate.call_count, 0)

    def test_fonction_desactivee(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            for response in (self.client.get(self.link), self.activate(), self.client.put(self.link)):
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertNotIn("pre_mfa_user_id", self.client.session)


# ---------------------------------------------------------------------------
# Mot de passe de session : messages précis, budget, limites, erreurs
# ---------------------------------------------------------------------------


class ActivationPasswordTests(ActivationTestCase):
    def test_mot_de_passe_refuse(self):
        self.authenticate.return_value = REFUSED
        response = self.activate()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(self.fresh().ldap_failures, 1)
        failure = self.events("login_failed").get()
        self.assertEqual(failure.user, self.agent)
        self.assertEqual(failure.detail, {"reason": "ldap_bad_password", "source": "ldap", "detail": "password"})

    def test_suspension_au_troisieme_refus(self):
        self.authenticate.return_value = REFUSED
        for _ in range(3):
            response = self.activate()
        self.assertContains(response, "jusqu&#x27;à")
        self.assertEqual(self.events("account_locked").get().detail, {"minutes": 35, "failures": 3, "source": "ldap"})
        self.authenticate.return_value = ACCEPTED
        response = self.activate()
        self.assertContains(response, "Votre connexion par l&#x27;annuaire est bloquée")
        self.assertEqual(self.authenticate.call_count, 3)
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_annuaire_injoignable(self):
        self.authenticate.return_value = DirectoryResult(directory.UNAVAILABLE, detail="tls_expired")
        response = self.activate()
        self.assertContains(response, escape(LDAP_UNAVAILABLE_MESSAGE))
        self.assertEqual(self.events("ldap_unavailable").get().detail, {"cause": "tls_expired"})
        self.assertEqual(self.fresh().ldap_failures, 0)

    def test_mot_de_passe_vide_ou_fait_d_espaces(self):
        response = self.activate(password="   ")
        self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        response = self.activate(password="")
        self.assertContains(response, "Indiquez le mot de passe de votre session.")
        self.assertEqual(self.authenticate.call_count, 0)

    def test_exception_jamais_d_erreur_500(self):
        self.authenticate.side_effect = OSError("dc1.ville.local:636 injoignable")
        response = self.activate(password=SENTINEL_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LDAP_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(self.events("ldap_config_error").get().detail, {"problem": "exception", "error": "OSError"})
        self.assertNotContains(response, "dc1.ville.local")
        self.assertNotContains(response, SENTINEL_PASSWORD)

    def test_compte_desactive_pendant_l_echange(self):
        def deactivated_meanwhile(external_id, password):
            StaffUser.objects.filter(pk=self.agent.pk).update(is_active=False)
            return ACCEPTED

        self.authenticate.side_effect = deactivated_meanwhile
        self.assertInvalidLink(self.activate())
        self.assertEqual(self.events("login_failed").get().detail["reason"], "inactive_account")

    def test_limite_par_compte(self):
        self.authenticate.return_value = REFUSED
        with mock.patch.object(views, "LDAP_ACTIVATION_LIMIT", 2):
            statuses = [self.activate(client=Client()).status_code for _ in range(3)]
        self.assertEqual(statuses, [200, 200, 429])
        self.assertEqual(self.authenticate.call_count, 2)

    def test_limite_par_adresse_ip_partagee_avec_la_connexion(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 1):
            self.client.post(reverse("accounts:login"), {"email": "x@example.invalid", "password": "x"})
            response = self.activate()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, escape(TOO_MANY_ATTEMPTS_MESSAGE), status_code=429)
        self.assertEqual(self.authenticate.call_count, 0)


# ---------------------------------------------------------------------------
# La page
# ---------------------------------------------------------------------------


class ActivationPageTests(ActivationTestCase):
    def test_page(self):
        response = self.client.get(self.link)
        html = response.content.decode()
        self.assertEqual(len(re.findall(r"<h1\b", html)), 1)
        self.assertIn("<title>Activer mon accès par l'annuaire", html)
        self.assertIn('<meta name="robots" content="noindex, nofollow">', html)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(inline_code_problems(html), [])
        self.assertEqual(form_controls(html), [("id_password", "password")])
        self.assertIn('<label for="id_password">Mot de passe de votre session</label>', html)
        self.assertIn('autocomplete="current-password"', html)
        self.assertIn("Activation&nbsp;: étape 1 sur 2", html)

    def test_page_avec_erreur(self):
        html = self.activate(password="").content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn('href="#id_password"', html)
        self.assertIn('aria-describedby="erreur-password"', html)
        self.assertTrue(re.search(r"<title>(.*?)</title>", html).group(1).startswith("Erreur&nbsp;:"))
        self.assertEqual(inline_code_problems(html), [])

    def test_csrf_obligatoire(self):
        response = self.activate(client=Client(enforce_csrf_checks=True))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.authenticate.call_count, 0)


# ---------------------------------------------------------------------------
# De bout en bout, jusqu'à l'annuaire
# ---------------------------------------------------------------------------


class FakeDirectoryActivationTests(LdapTestCase):
    """Le vrai accounts.directory et le vrai budget, avec le faux annuaire « façon Active Directory »."""

    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.enterContext(clock_at())
        self.entry = self.fake.add_entry("Camille Durand")
        self.agent = make_ldap_agent(with_mfa=False, external_id=self.entry.external_id())
        services.send_invitation(self.agent)
        self.link = last_email_link(self.agent.email)

    def test_activation(self):
        response = self.client.post(self.link, {"password": "Mauvais-mot-de-passe-1"})
        self.assertContains(response, escape(LDAP_PASSWORD_REFUSED_MESSAGE))
        self.assertEqual(self.client.get(self.link).status_code, 200)  # le lien reste valable
        response = self.client.post(self.link, {"password": AGENT_PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(self.fake.agent_binds()[-1], (self.entry.dn, AGENT_PASSWORD.encode("utf-8")))
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 0)

    def test_aucune_connexion_au_faux_annuaire_sans_lien_valable(self):
        self.client.post(activation_url(self.agent, token="x-y"), {"password": AGENT_PASSWORD})
        self.client.get(self.link)  # simple consultation du lien
        self.assertEqual(self.fake.calls, [])


class BancActivationTests(BancMixin, TestCase):
    """Activation de bout en bout contre le banc OpenLDAP RÉEL : compte rattaché par entryUUID, mot de passe accentué
    (octets UTF-8 transmis tels que saisis), puis connexion sur la page de l'annuaire. Ignorés si le banc ne tourne
    pas, sauf avec RESCO_BANC_REQUIS=1. Seuls de bons mots de passe sont envoyés : rien n'est laissé en échec."""

    def setUp(self):
        super().setUp()
        self.enterContext(clock_at())
        with admin_connection(self.banc) as admin:
            raw = entry_attributes(admin, agent_dn("elefevre"), ["entryUUID"])
        external_id = f"entryUUID:{raw['entryUUID'][0].decode('ascii').lower()}"
        self.agent = make_ldap_agent(with_mfa=False, email=MAILS["elefevre"], external_id=external_id)

    def test_activation_puis_connexion_avec_le_banc(self):
        services.send_invitation(self.agent)
        link = last_email_link(self.agent.email)
        self.assertRegex(link, ACTIVATION_PATH)
        response = self.client.post(link, {"password": PASSWORDS["elefevre"]})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.client.session[SESSION_SECRET]
        response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        user = StaffUser.objects.get(pk=self.agent.pk)
        self.assertTrue(user.has_mfa)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

        # Connexion suivante, sur la page de l'annuaire, avec un nouveau code.
        later = FIXED_TIME + 120
        client = Client()
        with clock_at(later):
            response = client.post(
                reverse("accounts:ldap_login"),
                {
                    "email": user.email,
                    "password": PASSWORDS["elefevre"],
                    "code": totp.current_code(user.totp_secret, later),
                },
            )
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertIs(client.session["mfa_verified"], True)
        self.assertEqual(SecurityEvent.objects.filter(kind="login_failed").count(), 0)
        self.assertEqual(SecurityEvent.objects.filter(kind="login_password_ok").count(), 2)
