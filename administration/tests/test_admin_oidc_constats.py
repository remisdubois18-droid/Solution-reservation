"""Constats de la relecture de la connexion par le compte Microsoft (OIDC) côté administration, vérifiés lors de la
fusion avec le chantier « sécurité des comptes » :

- compte relié à un compte Microsoft pendant qu'on le nommait administrateur : permis depuis la version 1.0.0 (un
  administrateur peut être un compte Microsoft), l'enregistrement passe ;
- « Relier à l'annuaire » sur un compte Microsoft : texte adapté (M19) ; case « Réinitialiser aussi la double
  authentification » COCHÉE par défaut, comme pour tout compte non local (M18 : le constat la disait décochée) ;
  décochée par l'administrateur, la double authentification est conservée, comme pour un compte local ;
- fonction désactivée : aucune mention de Microsoft dans les pages d'administration d'un compte local, ni dans le
  message « dernier administrateur local actif ».
"""

from unittest import mock

from django.db import transaction
from django.test import override_settings

from accounts import directory, services
from accounts.directory import DirectoryResult
from accounts.tests.ldap_helpers import ldap_settings, new_external_id
from administration.forms_admin import AccountForm
from administration.tests.admin_helpers import AdminTestCase
from administration.tests.test_admin_ldap import account_data
from administration.tests.test_admin_oidc import PINNED, OidcAdminTestCase, url
from core.models import StaffUser

Role, Source = StaffUser.Role, StaffUser.AuthSource


class ConflictTests(OidcAdminTestCase):
    def test_relie_a_microsoft_pendant_qu_on_le_nommait_administrateur(self):
        # Version 1.0.0 : un administrateur peut être un compte Microsoft. La bascule faite entre-temps ne bloque
        # plus l'enregistrement du rôle, et la source posée par la bascule est gardée (le formulaire ne l'écrit pas).
        form = AccountForm(
            account_data(email=self.agent.email, full_name=self.agent.full_name, role="admin"),
            instance=StaffUser.objects.get(pk=self.agent.pk),
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid())
        StaffUser.objects.filter(pk=self.agent.pk).update(
            auth_source=Source.OIDC, external_id=PINNED, password="!relie-entre-temps"
        )
        with transaction.atomic():
            form.save()
        fresh = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual((fresh.role, fresh.auth_source), (Role.ADMIN, Source.OIDC))


class LdapLinkOfMicrosoftAccountTests(OidcAdminTestCase):
    def setUp(self):
        super().setUp()
        settings = ldap_settings()
        settings.enable()
        self.addCleanup(settings.disable)
        self.oidc_agent(with_mfa=True)

    def test_texte_adapte_et_case_cochee_par_defaut(self):
        response = self.client.get(url("user_ldap_link", pk=self.agent.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "n&#x27;est plus relié à son compte Microsoft")
        self.assertNotContains(response, "Le mot de passe propre à cette application est désactivé")
        self.assertTrue(response.context["form"]["reset_mfa"].value())

    def test_case_decochee_la_double_authentification_est_conservee(self):
        external_id = new_external_id()
        found = DirectoryResult(directory.FOUND, external_id=external_id, display_name="Agent")
        with mock.patch.object(directory, "lookup", return_value=found):
            response = self.client.post(url("user_ldap_link", pk=self.agent.pk), {"address": self.agent.email})
        self.assertEqual(response.status_code, 302)
        fresh = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual((fresh.auth_source, fresh.external_id), (Source.LDAP, external_id))
        self.assertTrue(fresh.has_mfa)


@override_settings(RESCO_OIDC_ISSUER="")
class DisabledAdminPagesTests(AdminTestCase):
    def test_aucune_mention_de_microsoft_pour_un_compte_local(self):
        for page in (url("users"), url("user_create"), url("user_edit", pk=self.agent.pk)):
            with self.subTest(page=page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "Microsoft")
                self.assertNotContains(response, "connexion-oidc")
                self.assertNotContains(response, url("user_oidc_link", pk=self.agent.pk))

    def test_relier_a_microsoft_impossible(self):
        response = self.client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": PINNED.split(":")[1]})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).auth_source, Source.LOCAL)

    def test_message_administrateur_compte_local_sans_microsoft(self):
        self.assertNotIn("Microsoft", services.last_local_admin_message())
        response = self.client.post(
            url("user_edit", pk=self.agent.pk),
            account_data(email=self.agent.email, full_name=self.agent.full_name, role="admin"),
        )
        self.assertNotContains(response, "Microsoft", status_code=response.status_code)
