"""Constats de la relecture de la connexion par le compte Microsoft (OIDC), vérifiés lors de la fusion avec le
chantier « sécurité des comptes » : messages « annuaire » montrés pour un compte Microsoft, règle de déblocage.

- ldap_check --email : une adresse portée par un compte Microsoft n'est pas « reliée à une autre entrée » ;
- changement de mot de passe : compte relié à un compte Microsoft pendant l'enregistrement, message Microsoft ;
- unlock : la règle de l'annuaire (un seul essai rendu) ne concerne que les comptes de l'annuaire (constat M4).
"""

from contextlib import contextmanager
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from accounts import services
from accounts.forms import SetPasswordForm
from accounts.tests.helpers import NEW_PASSWORD, PASSWORD, make_agent, messages_of
from accounts.tests.ldap_helpers import FakeDirectory, LdapTestCase, fake_ldap
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from accounts.views import PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE, PASSWORD_MANAGED_BY_MICROSOFT_MESSAGE
from core.models import StaffUser

MICROSOFT_ID = "oid:0f1e2d3c-4b5a-4978-8796-a5b4c3d2e1f0@aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class LdapCheckMicrosoftAccountTests(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.entry = self.fake.add_entry("Camille Durand")
        for _ in range(2):
            make_agent(role=StaffUser.Role.ADMIN)

    def test_adresse_d_un_compte_microsoft(self):
        account = make_oidc_agent(email=self.entry.mail, external_id=MICROSOFT_ID)
        out = StringIO()
        try:
            call_command("ldap_check", "--email", self.entry.mail, stdout=out)
        except SystemExit:
            pass
        line = next(line for line in out.getvalue().splitlines() if "relié à cette entrée" in line)
        self.assertIn(f"Le compte {account.email} est un compte Microsoft", line)
        self.assertNotIn("relié à une autre entrée", line)
        self.assertNotIn("entrée recréée", line)
        self.assertNotIn("0f1e2d3c", out.getvalue())  # identifiant Microsoft jamais affiché


@contextmanager
def linked_to_microsoft_while_saving(account, external_id):
    """Pendant l'enregistrement du mot de passe de `account`, un administrateur le relie à un compte Microsoft
    (même procédé que accounts/tests/test_password_race.py pour l'annuaire)."""
    original = SetPasswordForm.is_valid

    def is_valid(form):
        valid = original(form)
        if valid and form.user.pk == account.pk:
            services.switch_auth_source(StaffUser.objects.get(pk=account.pk), "oidc", external_id=external_id)
        return valid

    with mock.patch.object(SetPasswordForm, "is_valid", is_valid):
        yield


class PasswordRaceMicrosoftTests(OidcTestCase):
    def test_changement_de_mot_de_passe_pendant_la_liaison_a_microsoft(self):
        account = make_agent()
        self.client.force_login(account)
        session = self.client.session
        session["mfa_verified"] = True
        session.save()
        data = {"old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
        with (
            linked_to_microsoft_while_saving(account, self.provider.external_id()),
            self.assertNoLogs("django.request", level="ERROR"),
        ):
            response = self.client.post(reverse("accounts:password_change"), data)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        texts = messages_of(response)
        self.assertIn(PASSWORD_MANAGED_BY_MICROSOFT_MESSAGE, texts)
        self.assertNotIn(PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE, texts)
        fresh = StaffUser.objects.get(pk=account.pk)
        self.assertEqual(fresh.auth_source, StaffUser.AuthSource.OIDC)
        self.assertFalse(fresh.has_usable_password())


class UnlockMicrosoftAccountTests(LdapTestCase):
    @override_settings(RESCO_LDAP_AD_LOCKOUT_THRESHOLD="5")
    def test_regle_de_l_annuaire_reservee_aux_comptes_de_l_annuaire(self):
        account = make_oidc_agent(external_id=MICROSOFT_ID)
        # Valeurs laissées en base (champs propres à l'annuaire) : un déblocage d'un compte Microsoft n'y touche pas.
        StaffUser.objects.filter(pk=account.pk).update(failed_logins=5, ldap_failures=3)
        services.unlock(account)
        fresh = StaffUser.objects.get(pk=account.pk)
        self.assertEqual((fresh.failed_logins, fresh.locked_until), (0, None))
        self.assertEqual(fresh.ldap_failures, 3)  # avec la règle de l'annuaire : min(3, N − 1) = 2
