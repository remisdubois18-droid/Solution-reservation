"""Droits d'accès à l'administration (EF-11, ENF-04).

Version 1.4.0 : l'administration se règle élément par élément ; le profil Professeur n'y a aucun accès (essayé ici sur
toutes les pages). Gestionnaire, Lecteur et DPO : administration/tests/test_profils_cinq.py.

Chaque page et chaque action est essayée avec tous les autres rôles, avec une personne non
connectée, et sans jeton CSRF. Une action ne doit jamais être possible en GET.
"""

from django.test import Client

from administration.tests.admin_helpers import AdminTestCase, login, make_mail, url
from core.models import OutboundEmail, SecurityEvent, StaffUser, Teacher
from core.tests.factories import with_profile

Role = StaffUser.Role
OTHER_ROLES = [Role.PROFESSOR]


class NonAdminAccessTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.pages, self.confirms, self.actions = self.routes()

    def client_for(self, role):
        teacher = self.teacher if role == Role.PROFESSOR else None
        user = self.make_agent(role=role, teacher=teacher, contacts="all")
        return login(Client(), user)

    def test_toutes_les_pages_sont_interdites_aux_autres_roles(self):
        for role in OTHER_ROLES:
            client = self.client_for(role)
            for name, kwargs in self.pages + self.confirms + self.actions:
                with self.subTest(role=role, page=name):
                    response = client.get(url(name, **kwargs))
                    self.assertEqual(response.status_code, 403)

    def test_toutes_les_actions_sont_interdites_aux_autres_roles(self):
        for role in OTHER_ROLES:
            client = self.client_for(role)
            for name, kwargs in self.pages + self.confirms + self.actions:
                with self.subTest(role=role, page=name):
                    response = client.post(url(name, **kwargs), {"direction": "up"})
                    self.assertEqual(response.status_code, 403)

    def test_une_action_refusee_ne_modifie_rien(self):
        client = self.client_for(Role.PROFESSOR)
        mail = make_mail(status=OutboundEmail.Status.FAILED)
        client.post(url("user_deactivate", pk=self.agent.pk))
        client.post(url("teacher_toggle", pk=self.teacher.pk))
        client.post(url("teacher_delete", pk=self.other_teacher.pk))
        client.post(url("mail_retry", pk=mail.pk))
        client.post(url("user_reset_mfa", pk=self.agent.pk))
        self.agent.refresh_from_db()
        mail.refresh_from_db()
        self.assertTrue(self.agent.is_active)
        self.assertTrue(Teacher.objects.get(pk=self.teacher.pk).active)
        self.assertTrue(Teacher.objects.filter(pk=self.other_teacher.pk).exists())
        self.assertEqual(mail.status, OutboundEmail.Status.FAILED)

    def test_un_non_administrateur_ne_peut_pas_se_donner_le_role(self):
        manager = self.make_agent(role=Role.MANAGER)
        client = login(Client(), manager)
        response = client.post(
            url("user_edit", pk=manager.pk),
            with_profile(
                {
                    "email": manager.email,
                    "full_name": "Pirate",
                    "role": "admin",
                    "contacts_scope": "all",
                    "all_teachers": "on",
                }
            ),
        )
        self.assertEqual(response.status_code, 403)
        manager.refresh_from_db()
        self.assertEqual(manager.role, Role.MANAGER)

    def test_la_page_interdite_est_en_francais_et_sans_donnees(self):
        client = self.client_for(Role.PROFESSOR)
        response = client.get(url("users"))
        self.assertContains(response, "Votre profil ne donne pas accès à cette page", status_code=403)
        self.assertNotContains(response, self.agent.email, status_code=403)

    def test_un_refus_est_journalise(self):
        client = self.client_for(Role.READER)
        client.get(url("users"))
        event = SecurityEvent.objects.filter(kind="admin_access_denied").latest("at")
        self.assertEqual(event.detail["path"], url("users"))

    def test_menu_administration_absent_pour_un_non_administrateur(self):
        client = self.client_for(Role.PROFESSOR)
        response = client.get(url("users"))
        self.assertNotContains(response, f'href="{url("home")}"', status_code=403)


class AnonymousAndSessionTests(AdminTestCase):
    def test_personne_non_connectee_renvoyee_vers_la_connexion(self):
        pages, confirms, actions = self.routes()
        anonymous = Client()
        for name, kwargs in pages + confirms + actions:
            with self.subTest(page=name):
                response = anonymous.get(url(name, **kwargs))
                self.assertEqual(response.status_code, 302)
                self.assertIn("/gestion/connexion", response["Location"])

    def test_session_sans_double_authentification_refusee(self):
        client = Client()
        client.force_login(self.admin)  # mot de passe seulement, pas de « mfa_verified »
        response = client.get(url("users"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/gestion/connexion", response["Location"])

    def test_administrateur_desactive_refuse(self):
        client = login(Client(), self.admin)
        self.admin.is_active = False
        self.admin.save()
        response = client.get(url("users"))
        self.assertEqual(response.status_code, 302)


class AdminAccessTests(AdminTestCase):
    def test_toutes_les_pages_repondent_a_l_administrateur(self):
        pages, confirms, _ = self.routes()
        for name, kwargs in pages + confirms:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(url(name, **kwargs)).status_code, 200)

    def test_une_page_est_servie_sans_cache(self):
        response = self.client.get(url("home"))
        self.assertIn("no-store", response["Cache-Control"])

    def test_les_actions_refusent_la_methode_get(self):
        _, _, actions = self.routes()
        for name, kwargs in actions:
            with self.subTest(action=name):
                self.assertEqual(self.client.get(url(name, **kwargs)).status_code, 405)

    def test_get_ne_modifie_aucune_donnee(self):
        mail = make_mail(status=OutboundEmail.Status.FAILED)
        self.agent.is_active = False
        self.agent.save()
        for name, kwargs in [
            ("user_reactivate", {"pk": self.agent.pk}),
            ("teacher_toggle", {"pk": self.teacher.pk}),
            ("mail_retry", {"pk": mail.pk}),
            ("user_deactivate", {"pk": self.admin.pk}),
            ("teacher_delete", {"pk": self.other_teacher.pk}),
            ("list_item_delete", {"kind": "instruments", "pk": self.instrument.pk}),
        ]:
            self.client.get(url(name, **kwargs))
        self.agent.refresh_from_db()
        mail.refresh_from_db()
        self.assertFalse(self.agent.is_active)
        self.assertEqual(mail.status, OutboundEmail.Status.FAILED)
        self.assertTrue(Teacher.objects.get(pk=self.teacher.pk).active)
        self.assertTrue(Teacher.objects.filter(pk=self.other_teacher.pk).exists())
        self.assertTrue(self.admin.is_active)

    def test_page_inconnue_pour_un_type_de_liste_invalide(self):
        response = self.client.get(f"/gestion/administration/listes/couleurs/{self.instrument.pk}")
        self.assertEqual(response.status_code, 404)

    def test_identifiant_inconnu_donne_404(self):
        for name in ("user_edit", "teacher_edit", "mail_detail"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(url(name, pk=999999)).status_code, 404)


class CsrfTests(AdminTestCase):
    def test_post_sans_jeton_csrf_refuse(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        for name, kwargs in [
            ("user_create", {}),
            ("user_reactivate", {"pk": self.agent.pk}),
            ("user_deactivate", {"pk": self.agent.pk}),
            ("teacher_toggle", {"pk": self.teacher.pk}),
            ("teacher_create", {}),
            ("lists", {}),
            ("settings_subject", {"subject": "reservation"}),
            ("data_settings", {"subject": "connexions"}),
            ("embed", {}),
            ("mail_retry", {"pk": make_mail(status=OutboundEmail.Status.FAILED).pk}),
        ]:
            with self.subTest(page=name):
                response = client.post(url(name, **kwargs), {"kind": "instruments", "name": "Test"})
                self.assertEqual(response.status_code, 403)
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).is_active)


class DeniedLoggingTests(AdminTestCase):
    def test_le_journal_n_est_pas_inonde_par_des_refus_repetes(self):
        professor = self.make_agent(role=Role.PROFESSOR, teacher=self.teacher)
        client = login(Client(), professor)
        for _ in range(40):
            self.assertEqual(client.get(url("users")).status_code, 403)
        logged = SecurityEvent.objects.filter(kind="admin_access_denied", user=professor).count()
        self.assertEqual(logged, 20)


class ReadOnlyPagesTests(AdminTestCase):
    def test_les_pages_de_consultation_refusent_post(self):
        # « Intégration » enregistre désormais les sites autorisés ; « Réglages » ramène un ancien envoi à la liste.
        for name in ("home", "tasks", "users", "teachers", "data_security", "mail", "security"):
            with self.subTest(page=name):
                self.assertEqual(self.client.post(url(name)).status_code, 405)
        mail = make_mail()
        self.assertEqual(self.client.post(url("mail_detail", pk=mail.pk)).status_code, 405)
