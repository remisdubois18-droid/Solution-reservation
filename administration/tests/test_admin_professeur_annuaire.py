"""« Ajouter un professeur » avec un compte de l'annuaire (version 1.0.0).

Avant, la page créait toujours un compte local (invitation pour choisir un mot de passe) : un professeur qui se
connecte avec le mot de passe de sa session devait ensuite être relié à l'annuaire depuis sa fiche de compte. Si
l'annuaire (ou Microsoft) est activé, la page demande maintenant le « Mode de connexion », avec les mêmes champs que
« Créer un compte » :

- compte de l'annuaire : l'entrée est cherchée à l'enregistrement ; trouvée, le compte est relié (identifiant épinglé,
  mot de passe local inutilisable) et l'e-mail d'activation part à la place de l'invitation ;
- entrée introuvable, déjà reliée, annuaire injoignable : rien n'est créé (ni fiche, ni compte) ;
- compte local : comme avant ;
- adresse d'un compte existant, case « Relier ce professeur à ce compte » cochée : le compte garde son mode de
  connexion, l'annuaire n'est pas interrogé.
"""

from unittest import mock

from django.test import override_settings

from accounts import directory, services
from accounts.directory import DirectoryResult
from accounts.tests.ldap_helpers import make_ldap_agent
from administration.forms_admin import DIRECTORY_NOT_FOUND, DIRECTORY_UNAVAILABLE
from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from administration.tests.test_admin_ldap import ENTRY_NAME, AdminLdapTestCase, found
from core.models import OutboundEmail, SecurityEvent, StaffUser, Teacher
from core.tests.factories import make_user

Role, Source = StaffUser.Role, StaffUser.AuthSource
EMAIL = "prof.annuaire@example.fr"


def teacher_data(**overrides):
    """Données postées par « Ajouter un professeur » (None = champ absent)."""
    data = {
        "display_name": "Prof Annuaire",
        "default_duration": "30",
        "color": "#2d5a87",
        "active": "on",
        "digest_hour": "7",
        "account_email": EMAIL,
        "account_contacts": "own",
        "auth_mode": "ldap",
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


class TeacherWithDirectoryAccountTests(AdminLdapTestCase):
    def create(self, **overrides):
        return self.client.post(url("teacher_create"), teacher_data(**overrides))

    def assertNothingCreated(self):
        self.assertFalse(Teacher.objects.filter(display_name="Prof Annuaire").exists())
        self.assertFalse(StaffUser.objects.filter(email=EMAIL).exists())
        self.assertFalse(OutboundEmail.objects.filter(to_address=EMAIL).exists())

    def test_la_page_propose_le_mode_de_connexion(self):
        response = self.client.get(url("teacher_create"))
        form = response.context["form"]
        self.assertEqual(form.fields["auth_mode"].label, "Mode de connexion")
        self.assertEqual([value for value, _label in form.fields["auth_mode"].choices], [Source.LOCAL, Source.LDAP])
        self.assertEqual(form.fields["auth_mode"].initial, Source.LOCAL)
        self.assertEqual(form.fields["directory_address"].label, "Adresse dans l'annuaire")
        self.assertContains(response, 'name="auth_mode"', count=2)
        self.assertContains(response, 'name="directory_address"')
        self.assertContains(response, "Annuaire de la collectivité")
        self.lookup.assert_not_called()  # un simple affichage n'interroge pas l'annuaire

    def test_professeur_et_compte_de_l_annuaire_crees_ensemble(self):
        external_id = self.lookup.return_value.external_id
        response = self.create()
        teacher = Teacher.objects.get(display_name="Prof Annuaire")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        self.lookup.assert_called_once_with(EMAIL)
        account = StaffUser.objects.get(email=EMAIL)
        self.assertEqual((account.role, account.teacher_id), (Role.PROFESSOR, teacher.pk))
        self.assertEqual((account.auth_source, account.external_id), (Source.LDAP, external_id))
        self.assertFalse(account.has_usable_password())
        kinds = list(OutboundEmail.objects.filter(to_address=EMAIL).values_list("kind", flat=True))
        self.assertEqual(kinds, ["staff_ldap_welcome"])  # l'e-mail d'activation, pas l'invitation
        message = messages_of(response)[0]
        self.assertIn(f"compte relié à l'entrée «\u00a0{ENTRY_NAME}\u00a0» de l'annuaire", message)
        self.assertIn("mot de passe de sa session", message)
        self.assertNotIn("choisir son mot de passe", message)
        created = SecurityEvent.objects.get(kind="admin_user_created", user=account)
        self.assertEqual(created.detail["source"], Source.LDAP)
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_auth_source_changed", user=account).exists())

    def test_adresse_dans_l_annuaire_differente(self):
        self.create(directory_address="p.annuaire@ville.example")
        self.lookup.assert_called_once_with("p.annuaire@ville.example")
        self.assertEqual(StaffUser.objects.get(email=EMAIL).auth_source, Source.LDAP)

    def test_entree_introuvable_rien_n_est_cree(self):
        self.lookup.return_value = DirectoryResult("not_found")
        response = self.create()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["directory_address"], [DIRECTORY_NOT_FOUND])
        self.assertNothingCreated()

    def test_annuaire_injoignable_rien_n_est_cree(self):
        self.lookup.return_value = DirectoryResult("unavailable")
        response = self.create()
        self.assertEqual(response.status_code, 200)
        self.assertIn(DIRECTORY_UNAVAILABLE, response.context["form"].non_field_errors())
        self.assertNothingCreated()

    def test_entree_deja_reliee_rien_n_est_cree(self):
        other = make_ldap_agent()
        self.lookup.return_value = found(external_id=other.external_id)
        response = self.create()
        self.assertEqual(response.context["form"].errors["directory_address"], [services.ENTRY_ALREADY_LINKED])
        self.assertNothingCreated()

    def test_refus_a_la_bascule_tout_est_annule(self):
        # Entrée reliée entre la vérification et l'enregistrement : ni fiche, ni compte, ni e-mail.
        refusal = ValueError(services.ENTRY_ALREADY_LINKED)
        with mock.patch.object(services, "switch_auth_source", side_effect=refusal):
            response = self.create()
        self.assertEqual(response.status_code, 200)
        self.assertIn(services.ENTRY_ALREADY_LINKED, response.context["form"].non_field_errors())
        self.assertNothingCreated()

    def test_compte_local_comme_avant(self):
        response = self.create(auth_mode="local", directory_address="ignoree@example.fr")
        self.assertEqual(response.status_code, 302)
        self.lookup.assert_not_called()
        account = StaffUser.objects.get(email=EMAIL)
        self.assertEqual((account.auth_source, account.external_id), (Source.LOCAL, ""))
        kinds = list(OutboundEmail.objects.filter(to_address=EMAIL).values_list("kind", flat=True))
        self.assertEqual(kinds, ["staff_invitation"])
        self.assertIn("une invitation est envoyée", messages_of(response)[0])

    def test_compte_existant_relie_garde_son_mode(self):
        existing = make_ldap_agent(full_name="Lecteur Annuaire", role=Role.READER)
        response = self.create(account_email=existing.email, link_account="on", auth_mode="local")
        self.assertEqual(response.status_code, 302)
        self.lookup.assert_not_called()
        existing.refresh_from_db()
        self.assertEqual((existing.role, existing.auth_source), (Role.PROFESSOR, Source.LDAP))
        self.assertEqual(existing.teacher.display_name, "Prof Annuaire")


@override_settings(RESCO_LDAP_URI="", RESCO_OIDC_ISSUER="")
class TeacherWithoutDirectoryTests(AdminTestCase):
    """Annuaire et Microsoft désactivés : aucun champ de plus, un mode posté est ignoré, le compte est local."""

    def setUp(self):
        super().setUp()
        for name in ("lookup", "find_entry", "authenticate", "diagnose"):
            self.enterContext(mock.patch.object(directory, name, side_effect=AssertionError("annuaire appelé")))

    def test_pas_de_mode_de_connexion(self):
        response = self.client.get(url("teacher_create"))
        self.assertNotIn("auth_mode", response.context["form"].fields)
        self.assertNotContains(response, 'name="auth_mode"')
        self.assertNotContains(response, "annuaire")

    def test_mode_poste_ignore(self):
        response = self.client.post(url("teacher_create"), teacher_data(auth_mode="ldap"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(StaffUser.objects.get(email=EMAIL).auth_source, Source.LOCAL)


class LastLocalAdminTests(AdminLdapTestCase):
    """Version 1.0.0 : un administrateur peut être un compte de l'annuaire, mais il reste toujours au moins un
    administrateur LOCAL actif, le compte de secours si l'annuaire ne répond plus."""

    def setUp(self):
        super().setUp()
        self.directory_admin = make_ldap_agent(full_name="Admin Annuaire", role=Role.ADMIN, contacts_scope="all")
        login(self.client, self.directory_admin)  # un administrateur de l'annuaire agit

    def deactivate(self, account):
        return self.client.post(url("user_deactivate", pk=account.pk))

    def test_le_dernier_administrateur_local_n_est_pas_desactive(self):
        response = self.deactivate(self.admin)
        self.assertIn(services.last_local_admin_message(), messages_of(response))
        self.assertTrue(StaffUser.objects.get(pk=self.admin.pk).is_active)

    def test_avec_un_autre_administrateur_local_il_peut_l_etre(self):
        make_user(role=Role.ADMIN)
        self.deactivate(self.admin)
        self.assertFalse(StaffUser.objects.get(pk=self.admin.pk).is_active)

    def test_un_administrateur_de_l_annuaire_peut_etre_desactive(self):
        login(self.client, self.admin)
        self.deactivate(self.directory_admin)
        self.assertFalse(StaffUser.objects.get(pk=self.directory_admin.pk).is_active)
