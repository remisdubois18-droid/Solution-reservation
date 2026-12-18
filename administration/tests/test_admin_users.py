"""Comptes des agents : liste, création, modification, garde-fous, actions (EF-11, EF-18, ENF-04)."""

from unittest import mock

from django.test import Client

from administration.forms_admin import GuardError, check_admin_guard
from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core import timeutils
from core.models import OutboundEmail, SecurityEvent, StaffUser
from core.tests.factories import with_profile

Role = StaffUser.Role


def account_data(**overrides):
    data = {
        "email": "nouvel.agent@example.fr",
        "full_name": "Nouvel Agent",
        "role": "manager",
        "teacher": "",
        "contacts_scope": "none",
        "all_teachers": "on",
    }
    data.update(overrides)
    return with_profile({key: value for key, value in data.items() if value is not None})


class UserListTests(AdminTestCase):
    def test_la_liste_affiche_les_comptes(self):
        response = self.client.get(url("users"))
        self.assertContains(response, self.agent.email)
        self.assertContains(response, self.admin.email)
        self.assertContains(response, '<ul class="panel item-rows" aria-label="Comptes des agents">')

    def test_recherche_par_nom_et_par_email(self):
        other = self.make_agent()
        other.full_name = "Zoé Dupont"
        other.save()
        by_name = self.client.get(url("users"), {"q": "zoé"})
        self.assertContains(by_name, "Zoé Dupont")
        self.assertNotContains(by_name, self.agent.email)
        by_email = self.client.get(url("users"), {"q": self.agent.email})
        self.assertContains(by_email, self.agent.email)
        self.assertNotContains(by_email, "Zoé Dupont")

    def test_filtre_par_role(self):
        manager = self.make_agent(role=Role.MANAGER)
        response = self.client.get(url("users"), {"profile": manager.profile_id})
        self.assertContains(response, manager.email)
        self.assertNotContains(response, self.agent.email)

    def test_filtres_par_etat(self):
        inactive = self.make_agent()
        inactive.is_active = False
        inactive.save()
        invited = StaffUser.objects.create_user(email="invite@example.fr", full_name="Invité", role=Role.READER)
        locked = self.make_agent()
        locked.locked_until = self.locked_until()
        locked.save()

        def emails(state):
            response = self.client.get(url("users"), {"state": state})
            return {row["account"].email for row in response.context["rows"]}

        self.assertEqual(emails("inactive"), {inactive.email})
        self.assertEqual(emails("invited"), {invited.email})
        self.assertEqual(emails("locked"), {locked.email})
        self.assertIn(self.agent.email, emails("active"))
        self.assertNotIn(inactive.email, emails("active"))
        self.assertIn(invited.email, emails("no_mfa"))
        self.assertNotIn(self.agent.email, emails("no_mfa"))  # le compte de test a une double authentification

    def test_filtre_invalide_ignore(self):
        response = self.client.get(url("users"), {"role": "pirate", "state": "???"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.agent.email)

    def test_pagination(self):
        for _ in range(55):
            self.make_agent()
        first = self.client.get(url("users"))
        self.assertEqual(len(first.context["rows"]), 50)
        self.assertContains(first, "Page suivante")
        second = self.client.get(url("users"), {"page": 2})
        self.assertContains(second, "Page précédente")
        self.assertEqual(self.client.get(url("users"), {"page": "abc"}).status_code, 200)

    def test_un_nom_contenant_du_html_est_echappe(self):
        self.agent.full_name = "<script>alert(1)</script><b>Gras</b>"
        self.agent.save()
        for page in (url("users"), url("user_edit", pk=self.agent.pk)):
            html = self.client.get(page).content.decode()
            self.assertNotIn("<script>alert(1)</script>", html)
            self.assertNotIn("<b>Gras</b>", html)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_recherche_echappee(self):
        response = self.client.get(url("users"), {"q": '"><script>x</script>'})
        self.assertNotContains(response, "<script>x</script>")


class UserCreationTests(AdminTestCase):
    def create(self, **overrides):
        return self.client.post(url("user_create"), account_data(**overrides))

    def test_creation_envoie_l_invitation(self):
        response = self.create(email="Nouvel.Agent@Example.FR", full_name="  Nouvel   Agent ")
        self.assertRedirects(response, url("users"))
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertEqual(account.full_name, "Nouvel Agent")
        self.assertEqual(account.role, Role.MANAGER)
        self.assertTrue(account.is_active)
        self.assertFalse(account.has_usable_password())
        mail = OutboundEmail.objects.get(to_address="nouvel.agent@example.fr", kind="staff_invitation")
        self.assertEqual(mail.status, OutboundEmail.Status.PENDING)
        self.assertIn("/gestion/invitation/", mail.body_text)
        self.assertTrue(any("invitation" in text for text in messages_of(response)))

    def test_creation_journalisee(self):
        self.create()
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        event = SecurityEvent.objects.get(kind="admin_user_created")
        self.assertEqual(event.user, account)
        self.assertEqual(event.detail["by"], self.admin.pk)
        self.assertEqual(event.detail["role"], "Gestionnaire")
        self.assertTrue(self.events("invitation_sent").filter(user=account).exists())

    def test_creation_professeur_avec_son_agenda(self):
        response = self.create(role="professor", teacher=self.teacher.pk, extra_managed=[self.other_teacher.pk])
        self.assertEqual(response.status_code, 302)
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertEqual(account.teacher, self.teacher)
        self.assertEqual(list(account.extra_managed.all()), [self.other_teacher])

    def test_gestionnaire_avec_perimetre_limite(self):
        self.create(all_teachers=None, perimeter=[self.teacher.pk], contacts_scope="all")
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertFalse(account.all_teachers)
        self.assertEqual(list(account.perimeter.all()), [self.teacher])
        self.assertEqual(account.contacts_scope, "all")

    def test_un_professeur_exige_un_agenda(self):
        response = self.create(role="professor", teacher="")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())
        self.assertContains(response, "doit être associé à un professeur")
        self.assertContains(response, 'id="error-summary"')
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_invitation").exists())

    def test_perimetre_vide_refuse_pour_lecteur_et_gestionnaire(self):
        for role in ("reader", "manager"):
            with self.subTest(role=role):
                response = self.create(role=role, all_teachers=None)
                self.assertContains(response, "Cochez au moins un agenda")
                self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_sans_profil_refuse(self):
        response = self.create(role=None, contacts_scope=None, profile="")
        self.assertContains(response, "Choisissez le profil de la personne.")
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_adresse_deja_utilisee_meme_avec_une_autre_casse(self):
        response = self.create(email=self.agent.email.upper())
        self.assertContains(response, "Un compte existe déjà avec cette adresse e-mail")
        self.assertEqual(StaffUser.objects.filter(email__iexact=self.agent.email).count(), 1)

    def test_champs_obligatoires_et_adresse_invalide(self):
        response = self.create(email="pas-une-adresse", full_name="  ")
        self.assertContains(response, "adresse e-mail valide")
        self.assertContains(response, "nom complet")
        self.assertEqual(response.status_code, 200)

    def test_profil_inconnu_refuse(self):
        response = self.create(role=None, contacts_scope=None, profile="999999")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_champs_sans_rapport_avec_le_role_sont_ignores(self):
        # Un administrateur voit tout : un périmètre restreint envoyé par erreur est remis à « tous ».
        self.create(role="admin", all_teachers=None, perimeter=[self.teacher.pk], extra_managed=[self.teacher.pk])
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertTrue(account.all_teachers)
        self.assertEqual(account.perimeter.count(), 0)
        self.assertEqual(account.extra_managed.count(), 0)

    def test_habilitation_supplementaire_ignoree_hors_professeur(self):
        self.create(role="manager", extra_managed=[self.teacher.pk])
        self.assertEqual(StaffUser.objects.get(email="nouvel.agent@example.fr").extra_managed.count(), 0)

    def test_pas_de_doublon_si_envoi_refuse_par_la_limite(self):
        with mock.patch("administration.views_admin.security.allow", return_value=False):
            response = self.create()
        self.assertContains(response, "Trop d&#x27;envois")
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_creation_atomique_si_l_invitation_echoue(self):
        target = "administration.views_admin.account_services.send_invitation"
        with mock.patch(target, side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                self.create()
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_la_page_de_creation_s_affiche(self):
        response = self.client.get(url("user_create"))
        # Nom 17 : « Créer un compte », titre et bouton.
        self.assertContains(response, "<h1>Créer un compte</h1>", html=False)
        self.assertContains(response, '<button class="button" type="submit">Créer un compte</button>')


class UserEditTests(AdminTestCase):
    def edit(self, account=None, **overrides):
        account = account or self.agent
        values = {"email": account.email, "full_name": account.full_name, "role": account.role}
        values.update(overrides)
        return self.client.post(url("user_edit", pk=account.pk), account_data(**values))

    def test_changement_de_role_journalise_ancien_vers_nouveau(self):
        response = self.edit(role="manager", contacts_scope="all")
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.role, Role.MANAGER)
        event = SecurityEvent.objects.get(kind="admin_rights_changed")
        self.assertEqual(event.user, self.agent)
        self.assertEqual(event.detail["by"], self.admin.pk)
        self.assertEqual(event.detail["changes"]["role"], {"old": "Lecteur", "new": "Gestionnaire"})
        self.assertEqual(
            event.detail["changes"]["contacts_scope"],
            {"old": "Aucune coordonnée", "new": "Toutes les coordonnées"},
        )
        self.assertNotIn("full_name", event.detail["changes"])

    def test_changement_de_perimetre_journalise(self):
        self.edit(all_teachers=None, perimeter=[self.teacher.pk, self.other_teacher.pk])
        event = SecurityEvent.objects.get(kind="admin_rights_changed")
        changes = event.detail["changes"]
        self.assertEqual(changes["all_teachers"], {"old": "oui", "new": "non"})
        self.assertEqual(changes["perimeter"], {"old": [], "new": ["Alice Martin", "Bruno Petit"]})

    def test_changement_d_identite_journalise_a_part(self):
        self.edit(full_name="Nouveau Nom")
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_rights_changed").exists())
        event = SecurityEvent.objects.get(kind="admin_user_updated")
        self.assertEqual(event.detail["changes"]["full_name"]["new"], "Nouveau Nom")

    def test_aucune_modification_aucun_evenement(self):
        response = self.edit()
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.assertFalse(SecurityEvent.objects.filter(kind__in=["admin_rights_changed", "admin_user_updated"]).exists())
        self.assertTrue(any("Aucune modification" in text for text in messages_of(response)))

    def test_modifier_ne_touche_ni_au_mot_de_passe_ni_a_la_double_authentification(self):
        password, secret = self.agent.password, self.agent.totp_secret
        self.edit(role="manager")
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.password, self.agent.totp_secret), (password, secret))

    def test_modifier_l_adresse_exige_l_unicite(self):
        other = self.make_agent()
        response = self.edit(email=other.email)
        self.assertContains(response, "Un compte existe déjà")
        self.agent.refresh_from_db()
        self.assertNotEqual(self.agent.email, other.email)

    def test_formulaire_invalide_ne_change_pas_l_en_tete(self):
        response = self.edit(full_name="Nom non enregistré", role="professor", teacher="")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Compte d&#x27;Agent à gérer", html)  # élision (« de Agent » avant)
        self.assertNotIn("Compte de Nom non enregistré", html)

    def test_une_erreur_est_liee_a_son_champ(self):
        response = self.edit(role="professor", teacher="")
        html = response.content.decode()
        self.assertIn('aria-invalid="true"', html)
        self.assertIn('id="erreur-teacher"', html)
        self.assertIn('aria-describedby="aide-teacher erreur-teacher"', html)
        self.assertIn('href="#id_teacher"', html)

    def test_la_page_d_edition_propose_les_bonnes_actions(self):
        response = self.client.get(url("user_edit", pk=self.agent.pk))
        self.assertContains(response, url("user_deactivate", pk=self.agent.pk))
        self.assertContains(response, url("user_reset_mfa", pk=self.agent.pk))
        self.assertContains(response, url("user_password_link", pk=self.agent.pk))
        self.assertNotContains(response, url("user_invite", pk=self.agent.pk))
        self.assertNotContains(response, url("user_unlock", pk=self.agent.pk))

    def test_actions_d_un_compte_invite(self):
        invited = StaffUser.objects.create_user(email="invite@example.fr", full_name="Invité", role=Role.READER)
        response = self.client.get(url("user_edit", pk=invited.pk))
        self.assertContains(response, url("user_invite", pk=invited.pk))
        self.assertNotContains(response, url("user_password_link", pk=invited.pk))
        self.assertNotContains(response, url("user_reset_mfa", pk=invited.pk))


class AdminGuardTests(AdminTestCase):
    """Jamais zéro administrateur actif ; on ne se retire pas soi-même le rôle d'administrateur."""

    def test_on_ne_peut_pas_se_retirer_le_role_d_administrateur(self):
        data = account_data(email=self.admin.email, full_name=self.admin.full_name, role="manager")
        response = self.client.post(url("user_edit", pk=self.admin.pk), data)
        self.assertContains(response, "Vous ne pouvez pas vous retirer vous-même le rôle d&#x27;administrateur")
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, Role.ADMIN)

    def test_on_peut_modifier_son_propre_nom_en_restant_administrateur(self):
        data = account_data(email=self.admin.email, full_name="Nouveau Nom", role="admin")
        response = self.client.post(url("user_edit", pk=self.admin.pk), data)
        self.assertRedirects(response, url("user_edit", pk=self.admin.pk))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.full_name, "Nouveau Nom")

    def test_on_peut_retrograder_un_autre_administrateur_s_il_en_reste_un(self):
        other = self.make_agent(role=Role.ADMIN)
        data = account_data(email=other.email, full_name=other.full_name, role="manager")
        self.assertEqual(self.client.post(url("user_edit", pk=other.pk), data).status_code, 302)
        other.refresh_from_db()
        self.assertEqual(other.role, Role.MANAGER)

    def test_on_ne_peut_pas_se_desactiver_soi_meme(self):
        response = self.client.post(url("user_deactivate", pk=self.admin.pk))
        self.assertRedirects(response, url("user_edit", pk=self.admin.pk))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertTrue(any("propre compte" in text for text in messages_of(response)))

    def test_la_page_de_confirmation_refuse_aussi_la_desactivation_de_soi(self):
        response = self.client.get(url("user_deactivate", pk=self.admin.pk))
        self.assertEqual(response.status_code, 302)

    def test_regle_du_dernier_administrateur_actif(self):
        # Quelqu'un d'autre que l'administrateur lui-même essaie de le retirer : refusé tant qu'il est le dernier.
        with self.assertRaises(GuardError) as caught:
            check_admin_guard(
                pk=self.admin.pk,
                role=Role.ADMIN,
                is_active=True,
                new_role=Role.READER,
                new_active=True,
                acting_user=None,
            )
        self.assertIn("dernier administrateur actif", str(caught.exception))
        with self.assertRaises(GuardError):
            check_admin_guard(
                pk=self.admin.pk,
                role=Role.ADMIN,
                is_active=True,
                new_role=Role.ADMIN,
                new_active=False,
                acting_user=None,
                lock=True,
            )

    def test_la_regle_laisse_passer_quand_un_autre_administrateur_actif_existe(self):
        self.make_agent(role=Role.ADMIN)
        check_admin_guard(
            pk=self.admin.pk,
            role=Role.ADMIN,
            is_active=True,
            new_role=Role.READER,
            new_active=True,
            acting_user=None,
            lock=True,
        )

    def test_un_administrateur_desactive_ne_compte_pas(self):
        inactive = self.make_agent(role=Role.ADMIN)
        inactive.is_active = False
        inactive.save()
        with self.assertRaises(GuardError):
            check_admin_guard(
                pk=self.admin.pk,
                role=Role.ADMIN,
                is_active=True,
                new_role=Role.READER,
                new_active=True,
                acting_user=None,
            )

    def test_la_regle_ne_concerne_pas_les_autres_roles(self):
        check_admin_guard(
            pk=self.agent.pk,
            role=Role.READER,
            is_active=True,
            new_role=Role.READER,
            new_active=False,
            acting_user=self.admin,
        )

    def test_le_formulaire_refuse_le_dernier_administrateur(self):
        # Le seul administrateur actif est `self.admin`. Un second administrateur s'efface pendant la saisie :
        # au moment d'enregistrer, la règle est revérifiée avec verrouillage.
        from administration.forms_admin import AccountForm

        other = self.make_agent(role=Role.ADMIN)
        form = AccountForm(
            account_data(email=other.email, full_name=other.full_name, role="reader"),
            instance=StaffUser.objects.get(pk=other.pk),
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid())
        StaffUser.objects.filter(pk=self.admin.pk).update(role=Role.READER)  # l'autre administrateur disparaît
        with self.assertRaises(GuardError):
            form.save()
        other.refresh_from_db()
        self.assertEqual(other.role, Role.ADMIN)

    def test_desactivation_d_un_autre_administrateur_possible(self):
        other = self.make_agent(role=Role.ADMIN)
        response = self.client.post(url("user_deactivate", pk=other.pk))
        self.assertRedirects(response, url("users"))
        other.refresh_from_db()
        self.assertFalse(other.is_active)


class UserActionTests(AdminTestCase):
    def test_desactivation_demande_confirmation_puis_s_applique(self):
        page = self.client.get(url("user_deactivate", pk=self.agent.pk))
        self.assertContains(page, "Avant de confirmer")
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.is_active)  # un simple affichage ne change rien
        response = self.client.post(url("user_deactivate", pk=self.agent.pk))
        self.assertRedirects(response, url("users"))
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.is_active)
        event = SecurityEvent.objects.get(kind="admin_user_deactivated")
        self.assertEqual((event.user, event.detail["by"]), (self.agent, self.admin.pk))

    def test_un_compte_desactive_ne_peut_plus_entrer(self):
        client = login(Client(), self.agent)
        # Connecté : le lecteur voit l'administration en lecture (version 1.4.0).
        self.assertEqual(client.get(url("home")).status_code, 200)
        self.client.post(url("user_deactivate", pk=self.agent.pk))
        response = client.get(url("home"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/gestion/connexion", response["Location"])

    def test_reactivation(self):
        self.agent.is_active = False
        self.agent.save()
        response = self.client.post(url("user_reactivate", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.is_active)
        self.assertTrue(self.events("admin_user_reactivated").exists())

    def test_reactivation_d_un_compte_actif_ne_fait_rien(self):
        response = self.client.post(url("user_reactivate", pk=self.agent.pk))
        self.assertFalse(self.events("admin_user_reactivated").exists())
        self.assertTrue(any("déjà actif" in text for text in messages_of(response)))

    def test_renvoi_de_l_invitation(self):
        invited = StaffUser.objects.create_user(email="invite@example.fr", full_name="Invité", role=Role.READER)
        for _ in range(2):
            self.client.post(url("user_invite", pk=invited.pk))
        mails = OutboundEmail.objects.filter(to_address="invite@example.fr", kind="staff_invitation")
        self.assertEqual(mails.count(), 2)
        self.assertEqual(self.events("admin_invitation_resent").count(), 2)

    def test_pas_d_invitation_pour_un_compte_qui_a_deja_son_mot_de_passe(self):
        response = self.client.post(url("user_invite", pk=self.agent.pk))
        self.assertFalse(OutboundEmail.objects.filter(to_address=self.agent.email).exists())
        self.assertTrue(any("déjà choisi son mot de passe" in text for text in messages_of(response)))

    def test_pas_d_invitation_pour_un_compte_desactive(self):
        invited = StaffUser.objects.create_user(
            email="invite@example.fr", full_name="Invité", role=Role.READER, is_active=False
        )
        self.client.post(url("user_invite", pk=invited.pk))
        self.assertFalse(OutboundEmail.objects.filter(to_address="invite@example.fr").exists())

    def test_lien_de_reinitialisation_du_mot_de_passe(self):
        response = self.client.post(url("user_password_link", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        mail = OutboundEmail.objects.get(to_address=self.agent.email, kind="staff_password_reset")
        self.assertIn("/gestion/reinitialisation/", mail.body_text)
        self.assertTrue(self.events("admin_password_link_sent").exists())
        # L'administrateur ne voit jamais le lien dans sa propre réponse.
        self.assertNotIn("/gestion/reinitialisation/", response.content.decode())

    def test_pas_de_lien_de_mot_de_passe_sans_mot_de_passe(self):
        invited = StaffUser.objects.create_user(email="invite@example.fr", full_name="Invité", role=Role.READER)
        self.client.post(url("user_password_link", pk=invited.pk))
        self.assertFalse(OutboundEmail.objects.filter(to_address="invite@example.fr").exists())

    def test_limite_d_envois_d_e_mails(self):
        with mock.patch("administration.views_admin.security.allow", return_value=False):
            response = self.client.post(url("user_password_link", pk=self.agent.pk))
        self.assertTrue(any("Trop d'envois" in text for text in messages_of(response)))
        self.assertFalse(OutboundEmail.objects.filter(to_address=self.agent.email).exists())

    def test_reinitialisation_de_la_double_authentification_avec_confirmation(self):
        page = self.client.get(url("user_reset_mfa", pk=self.agent.pk))
        self.assertContains(page, "Vérifiez son identité")
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.has_mfa)  # l'affichage de la confirmation ne change rien
        response = self.client.post(url("user_reset_mfa", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.has_mfa)
        self.assertEqual(self.agent.totp_secret, "")
        event = SecurityEvent.objects.get(kind="mfa_reset")
        self.assertEqual((event.user, event.detail["by"]), (self.agent, self.admin.pk))

    def test_pas_de_reinitialisation_pour_soi_meme(self):
        self.admin.totp_secret = "JBSWY3DPEHPK3PXP"
        self.admin.totp_confirmed_at = timeutils.now()
        self.admin.save()
        self.client.post(url("user_reset_mfa", pk=self.admin.pk))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.has_mfa)

    def test_pas_de_reinitialisation_sans_double_authentification(self):
        other = self.make_agent()
        response = self.client.post(url("user_reset_mfa", pk=other.pk))
        self.assertRedirects(response, url("user_edit", pk=other.pk))
        self.assertFalse(SecurityEvent.objects.filter(kind="mfa_reset").exists())

    def test_deblocage(self):
        self.agent.failed_logins = 7
        self.agent.locked_until = self.locked_until()
        self.agent.save()
        response = self.client.post(url("user_unlock", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.failed_logins, self.agent.locked_until), (0, None))
        self.assertEqual(SecurityEvent.objects.get(kind="account_unlocked").detail["by"], self.admin.pk)

    def test_deblocage_d_un_compte_non_verrouille(self):
        response = self.client.post(url("user_unlock", pk=self.agent.pk))
        self.assertFalse(self.events("account_unlocked").exists())
        self.assertTrue(any("n'est pas bloqué" in text for text in messages_of(response)))


class RedirectTests(AdminTestCase):
    """Le champ « next » ne doit jamais permettre de quitter le site (redirection ouverte)."""

    def reactivate(self, target):
        self.agent.is_active = False
        self.agent.save()
        return self.client.post(url("user_reactivate", pk=self.agent.pk), {"next": target})

    def test_adresse_interne_acceptee(self):
        target = url("users") + "?q=agent"
        self.assertRedirects(self.reactivate(target), target)

    def test_adresses_externes_refusees(self):
        default = url("user_edit", pk=self.agent.pk)
        for target in (
            "https://evil.example/",
            "//evil.example/",
            "http://testserver.evil.example/gestion/administration/",
            "javascript:alert(1)",
            "/accessibilite",  # une page du site mais hors de l'administration
            "",
        ):
            with self.subTest(target=target):
                self.assertRedirects(self.reactivate(target), default, fetch_redirect_response=False)


class UserEditConcurrencyTests(AdminTestCase):
    def test_modifier_un_compte_n_ecrase_pas_les_champs_de_connexion(self):
        """Un échec de connexion survenu pendant la saisie du formulaire ne doit pas être effacé."""
        from administration.forms_admin import AccountForm

        form = AccountForm(
            account_data(email=self.agent.email, full_name="Nouveau Nom", role="reader"),
            instance=StaffUser.objects.get(pk=self.agent.pk),
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid())
        StaffUser.objects.filter(pk=self.agent.pk).update(failed_logins=4, locked_until=self.locked_until())
        form.save()
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.full_name, "Nouveau Nom")
        self.assertEqual(self.agent.failed_logins, 4)
        self.assertIsNotNone(self.agent.locked_until)
