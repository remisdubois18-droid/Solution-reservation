"""Compte relié à l'annuaire PENDANT l'enregistrement d'un mot de passe local : jamais d'erreur 500.

Un agent local envoie son nouveau mot de passe (invitation, réinitialisation, ou changement une fois connecté).
Pendant le calcul de l'empreinte (quelques centaines de millisecondes avec Argon2), un administrateur relie le compte
à l'annuaire. L'objet lu au début de la requête est encore « local » ; c'est la base qui refuse alors le mot de passe
(contrainte staffuser_ldap_no_password). La page doit répondre normalement (lien devenu invalide, ou message
« géré par l'annuaire »), le compte rester relié à l'annuaire sans mot de passe local, et rien ne doit être
journalisé comme réussi.

La course est reproduite en faisant la bascule (services.switch_auth_source, comme la page d'administration) juste
après la validation du formulaire : l'objet de la requête est encore « local », la bascule est enregistrée en base
avant l'écriture du mot de passe, comme si elle avait eu lieu pendant le calcul de l'empreinte.
"""

from contextlib import contextmanager
from unittest import mock

from django.urls import reverse

from accounts import services
from accounts.forms import SetPasswordForm
from accounts.tests.helpers import NEW_PASSWORD, PASSWORD, last_email_link, make_agent, make_invited_user, messages_of
from accounts.tests.ldap_helpers import LdapTestCase, new_external_id
from accounts.views import PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE
from core.models import SecurityEvent, StaffUser


@contextmanager
def linked_to_directory_while_saving(account):
    """Pendant l'enregistrement du mot de passe de `account`, un administrateur le relie à l'annuaire."""
    original = SetPasswordForm.is_valid

    def is_valid(form):
        valid = original(form)
        if valid and form.user.pk == account.pk:
            # L'objet de la requête (form.user) reste « local » : le garde-fou du modèle ne voit rien.
            services.switch_auth_source(StaffUser.objects.get(pk=account.pk), "ldap", external_id=new_external_id())
        return valid

    with mock.patch.object(SetPasswordForm, "is_valid", is_valid):
        yield


class PasswordRaceTests(LdapTestCase):
    def assertLinkedWithoutLocalPassword(self, account):
        fresh = StaffUser.objects.get(pk=account.pk)
        self.assertEqual(fresh.auth_source, StaffUser.AuthSource.LDAP)
        self.assertFalse(fresh.has_usable_password())

    def assertNothingLoggedAsDone(self, *kinds):
        self.assertFalse(SecurityEvent.objects.filter(kind__in=kinds).exists())

    def new_passwords(self):
        return {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}

    def test_invitation(self):
        account = make_invited_user()
        services.send_invitation(account)
        link = last_email_link(account.email)
        with linked_to_directory_while_saving(account), self.assertNoLogs("django.request", level="ERROR"):
            response = self.client.post(link, self.new_passwords())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/link_invalid.html")
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertLinkedWithoutLocalPassword(account)
        self.assertNothingLoggedAsDone("invitation_accepted")
        self.assertEqual(SecurityEvent.objects.filter(kind="link_invalid").get().detail, {"purpose": "invitation"})

    def test_reinitialisation(self):
        account = make_agent()
        services.send_password_reset(account)
        link = last_email_link(account.email)
        with linked_to_directory_while_saving(account), self.assertNoLogs("django.request", level="ERROR"):
            response = self.client.post(link, self.new_passwords())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/link_invalid.html")
        self.assertLinkedWithoutLocalPassword(account)
        self.assertNothingLoggedAsDone("password_reset_done")

    def test_changement_de_mot_de_passe_d_un_agent_connecte(self):
        account = make_agent()
        self.client.force_login(account)
        session = self.client.session
        session["mfa_verified"] = True
        session.save()
        data = {"old_password": PASSWORD, **self.new_passwords()}
        with linked_to_directory_while_saving(account), self.assertNoLogs("django.request", level="ERROR"):
            response = self.client.post(reverse("accounts:password_change"), data)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertIn(PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE, messages_of(response))
        self.assertLinkedWithoutLocalPassword(account)
        self.assertNothingLoggedAsDone("password_changed")

    def test_sans_bascule_le_mot_de_passe_est_enregistre(self):
        account = make_agent()
        services.send_password_reset(account)
        response = self.client.post(last_email_link(account.email), self.new_passwords())
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertTrue(StaffUser.objects.get(pk=account.pk).check_password(NEW_PASSWORD))
