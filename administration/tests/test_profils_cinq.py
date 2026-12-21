"""Version 1.4.0 : les cinq profils de départ et l'administration élément par élément (choix du propriétaire,
18/12/2026).

- Administrateur : tout.
- Gestionnaire : tous les agendas, professeurs, comptes (jamais ceux d'un administrateur ou d'un DPO, ni le sien, ni
  un profil qui a plus de droits que le sien), réglages du site sauf les textes ; ni profils, ni données
  personnelles, ni sécurité des connexions, ni « Voir comme ».
- Professeur : son agenda ; les agendas de ses collègues en lecture, tous ou une sélection ; réservation d'un créneau
  libre sur ceux qu'il voit.
- Lecteur : tout en lecture (fiches des professeurs comprises), et la réservation d'un créneau libre.
- DPO : demandes des familles, anonymisation, conservation, journaux.
"""

from django.test import Client
from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, login, url
from core import permissions
from core.models import DEFAULT_PROFILES, DPO_PROFILE, Profile, StaffUser, Teacher
from core.tests.factories import make_user

Role = StaffUser.Role
Level = Profile.Level


def dpo_profile():
    return Profile.objects.get(code="dpo")


def make_dpo(**extra):
    account = make_user(Role.READER, contacts="all", **extra)
    account.apply_profile(dpo_profile())
    account.save()
    return account


class DefaultProfilesTests(AdminTestCase):
    def test_cinq_profils_de_depart(self):
        codes = set(Profile.objects.values_list("code", flat=True))
        self.assertTrue({"admin", "manager", "professor", "reader", "dpo"} <= codes)
        for code, values in [*DEFAULT_PROFILES.items(), ("dpo", DPO_PROFILE)]:
            profile = Profile.objects.get(code=code)
            for field in ("teachers_admin", "accounts_admin", "settings_admin", "privacy_admin"):
                with self.subTest(profil=code, reglage=field):
                    self.assertEqual(getattr(profile, field), values[field])

    def test_le_dpo_a_toutes_les_coordonnees_et_reste_lecteur(self):
        profile = dpo_profile()
        self.assertEqual(profile.contacts_scope, "all")
        self.assertEqual(profile.derived_role, Role.READER)
        self.assertEqual(profile.privacy_admin, Level.WRITE)

    def test_un_profil_d_administration_a_tout_en_modification(self):
        profile = Profile.objects.create(code="autre-admin", name="Autre admin", is_admin=True)
        for field in ("teachers_admin", "accounts_admin", "settings_admin", "privacy_admin"):
            self.assertEqual(getattr(profile, field), Level.WRITE)


class ManagerTests(AdminTestCase):
    """Le gestionnaire : l'administration sans les textes, les profils, les données personnelles ni les comptes
    d'administrateur et de DPO."""

    def setUp(self):
        super().setUp()
        self.manager = make_user(Role.MANAGER, contacts="all")
        self.manager_client = login(Client(), self.manager)
        self.dpo = make_dpo()

    def test_pages_ouvertes(self):
        for name, kwargs in [
            ("home", {}), ("tasks", {}), ("teachers", {}), ("teacher_create", {}),
            ("teacher_edit", {"pk": self.teacher.pk}), ("users", {}), ("user_create", {}),
            ("user_edit", {"pk": self.agent.pk}), ("roles", {}), ("settings", {}), ("lists", {}),
            ("settings_subject", {"subject": "reservation"}), ("embed", {}), ("mail", {}), ("blocklist", {}),
            ("data_security", {}),
        ]:
            with self.subTest(page=name):
                self.assertEqual(self.manager_client.get(url(name, **kwargs)).status_code, 200)

    def test_pages_fermees(self):
        for name, kwargs in [
            ("site_texts", {}), ("site_text_edit", {"key": "accueil.titre"}), ("profile_create", {}),
            ("profile_edit", {"code": "reader"}), ("rgpd", {}), ("access_log", {}), ("security", {}),
            ("data_settings", {"subject": "conservation"}), ("data_settings", {"subject": "informations"}),
            ("data_settings", {"subject": "connexions"}),
        ]:
            with self.subTest(page=name):
                self.assertEqual(self.manager_client.get(url(name, **kwargs)).status_code, 403)
        response = self.manager_client.post(url("preview_start"), {"compte": self.agent.pk})
        self.assertEqual(response.status_code, 403)
        response = self.manager_client.post(url("profile_delete", code="dpo"))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Profile.objects.filter(code="dpo").exists())

    def test_menu_et_onglets(self):
        page = self.manager_client.get(url("home")).content.decode()
        for tab in ("Professeurs", "Comptes", "E-mails", "Réglages", "Données et sécurité"):
            self.assertIn(f">{tab}<", page)
        page = self.manager_client.get(url("data_security")).content.decode()
        self.assertIn("Adresses bloquées", page)
        self.assertNotIn("Journal des consultations", page)
        self.assertNotIn("Demandes des familles", page)
        page = self.manager_client.get(url("settings")).content.decode()
        self.assertNotIn("Textes du site", page)

    def test_cree_un_compte_lecteur(self):
        data = {"email": "nouveau@example.invalid", "full_name": "Nouvel Agent", "profile": Profile.objects.get(
            code="reader").pk, "all_teachers": "True", "recent_code": ""}
        response = self.manager_client.post(url("user_create"), data)
        self.assertEqual(response.status_code, 302, response.content.decode()[:3000])
        self.assertTrue(StaffUser.objects.filter(email="nouveau@example.invalid").exists())

    def test_ne_donne_ni_le_profil_administrateur_ni_le_profil_dpo(self):
        page = self.manager_client.get(url("user_create")).content.decode()
        self.assertNotIn(">Administrateur<", page)
        self.assertNotIn(">Délégué à la protection des données<", page)
        for code in ("admin", "dpo"):
            data = {"email": f"{code}@example.invalid", "full_name": "Pirate", "all_teachers": "True",
                    "profile": Profile.objects.get(code=code).pk}
            with self.subTest(profil=code):
                response = self.manager_client.post(url("user_create"), data)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(StaffUser.objects.filter(email=f"{code}@example.invalid").exists())
        # Ni à un compte existant.
        data = {"email": self.agent.email, "full_name": self.agent.full_name, "all_teachers": "True",
                "profile": Profile.objects.get(code="admin").pk}
        self.manager_client.post(url("user_edit", pk=self.agent.pk), data)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.role, Role.READER)

    def test_ne_donne_pas_un_profil_qui_a_plus_de_droits_que_le_sien(self):
        large = Profile.objects.create(code="large", name="Large", bookings="write", availability="write",
                                       reports="write", bulk_cancel=True, contacts_scope="all",
                                       privacy_admin="read")
        actor = permissions.profile_of(self.manager)
        self.assertFalse(permissions.profile_within(large, actor))
        self.assertFalse(permissions.can_assign_profile(self.manager, large))
        self.assertTrue(permissions.can_assign_profile(self.manager, Profile.objects.get(code="professor")))

    def test_comptes_administrateur_et_dpo_en_lecture_seule(self):
        for account in (self.admin, self.dpo):
            with self.subTest(compte=account.full_name):
                response = self.manager_client.get(url("user_edit", pk=account.pk))
                self.assertEqual(response.status_code, 200)
                page = response.content.decode()
                self.assertIn("Consultation seule", page)
                self.assertNotIn("Désactiver le compte", page)
                self.assertNotIn(RESET_MFA, page)
                data = {"email": account.email, "full_name": "Renommé", "profile": account.profile_id,
                        "all_teachers": "True"}
                self.assertEqual(self.manager_client.post(url("user_edit", pk=account.pk), data).status_code, 403)
                for name in ("user_deactivate", "user_reset_mfa", "user_delete", "user_password_link",
                             "user_unlock", "user_invite", "user_links_cancel", "user_phone_activation"):
                    self.assertEqual(self.manager_client.post(url(name, pk=account.pk)).status_code, 403, name)
                account.refresh_from_db()
                self.assertTrue(account.is_active)
                self.assertNotEqual(account.full_name, "Renommé")

    def test_ne_touche_pas_a_son_propre_compte(self):
        self.assertFalse(permissions.can_manage_account(self.manager, self.manager))
        response = self.manager_client.post(url("user_deactivate", pk=self.manager.pk))
        self.assertEqual(response.status_code, 403)

    def test_desactive_un_compte_lecteur(self):
        response = self.manager_client.post(url("user_deactivate", pk=self.agent.pk))
        self.assertEqual(response.status_code, 302)
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.is_active)

    def test_ajoute_et_retire_un_professeur(self):
        response = self.manager_client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "0"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Teacher.objects.get(pk=self.teacher.pk).active)

    def test_a_traiter_ne_propose_pas_les_comptes_d_administrateur(self):
        self.admin.locked_until = self.locked_until()
        self.admin.save(update_fields=["locked_until"])
        self.agent.locked_until = self.locked_until()
        self.agent.save(update_fields=["locked_until"])
        page = self.manager_client.get(url("home")).content.decode()
        self.assertIn(self.agent.full_name, page)
        self.assertNotIn(f"Le compte {self.admin.full_name}", page)

    def test_gestionnaire_limite_ne_donne_pas_tous_les_agendas(self):
        limited = make_user(Role.MANAGER, contacts="all", all_teachers=False)
        limited.perimeter.add(self.teacher)
        client = login(Client(), limited)
        data = {"email": "limite@example.invalid", "full_name": "Limité", "all_teachers": "True",
                "profile": Profile.objects.get(code="reader").pk}
        response = client.post(url("user_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(StaffUser.objects.filter(email="limite@example.invalid").exists())
        # Et il ne gère pas un compte qui voit tous les agendas.
        self.assertFalse(permissions.can_manage_account(limited, self.agent))


RESET_MFA = "Réinitialiser la double authentification"


class DpoTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.dpo = make_dpo()
        self.dpo_client = login(Client(), self.dpo)

    def test_pages_du_dpo(self):
        for name, kwargs in [
            ("home", {}), ("rgpd", {}), ("access_log", {}), ("data_security", {}),
            ("data_settings", {"subject": "conservation"}), ("data_settings", {"subject": "informations"}),
        ]:
            with self.subTest(page=name):
                self.assertEqual(self.dpo_client.get(url(name, **kwargs)).status_code, 200)
        for name, kwargs in [
            ("users", {}), ("teachers", {}), ("settings", {}), ("mail", {}), ("blocklist", {}), ("roles", {}),
            ("data_settings", {"subject": "connexions"}), ("site_texts", {}),
            # Version 1.4.2 (choix du propriétaire) : pas le journal de sécurité.
            ("security", {}),
        ]:
            with self.subTest(page=name):
                self.assertEqual(self.dpo_client.get(url(name, **kwargs)).status_code, 403)

    def test_ni_agenda_ni_reservations_ni_rapports(self):
        """Version 1.4.2 : le DPO n'a pas besoin de l'agenda, des réservations ni des rapports."""
        from core.tests.factories import make_booking, next_weekday

        booking = make_booking(self.teacher, next_weekday(1))
        self.assertRedirects(
            self.dpo_client.get(reverse("staff:home")), url("home"), fetch_redirect_response=False
        )
        self.assertRedirects(self.dpo_client.get(reverse("staff:agenda")), url("home"), fetch_redirect_response=False)
        for path in (
            reverse("staff:bookings"), reverse("staff:booking_detail", args=[booking.pk]),
            reverse("staff:booking_create"), reverse("reports:home"),
        ):
            with self.subTest(page=path):
                self.assertEqual(self.dpo_client.get(path).status_code, 403)
        self.assertEqual(permissions.visible_teacher_ids(self.dpo), set())
        page = self.dpo_client.get(url("home")).content.decode()
        self.assertNotIn(f'href="{reverse("staff:agenda")}"', page)
        self.assertNotIn(f'href="{reverse("staff:bookings")}"', page)
        self.assertNotIn("Journal de sécurité", page)
        # Les demandes des familles restent ouvertes (fiche d'un inscrit comprise), sans lien vers l'agenda.
        self.assertEqual(self.dpo_client.get(url("rgpd")).status_code, 200)
        family = self.dpo_client.get(url("rgpd_family", pk=booking.pk))
        self.assertEqual(family.status_code, 200)
        self.assertNotContains(family, reverse("staff:booking_detail", args=[booking.pk]))
        self.assertNotContains(self.dpo_client.get(url("data_security")), reverse("reports:export_all"))

    def test_seul_un_administrateur_donne_le_profil_dpo(self):
        self.assertTrue(permissions.can_assign_profile(self.admin, dpo_profile()))
        manager = make_user(Role.MANAGER, contacts="all")
        self.assertFalse(permissions.can_assign_profile(manager, dpo_profile()))
        self.assertFalse(permissions.can_manage_account(manager, self.dpo))

    def test_sans_toutes_les_coordonnees_pas_de_demandes_des_familles(self):
        self.assertTrue(permissions.can_handle_privacy_requests(self.dpo))
        profile = Profile.objects.create(code="dpo-sans", name="DPO sans coordonnées", privacy_admin="write")
        other = make_user(Role.READER)
        other.apply_profile(profile)
        other.save()
        self.assertFalse(permissions.can_handle_privacy_requests(other))
        self.assertEqual(login(Client(), other).get(url("rgpd")).status_code, 403)

    def test_le_formulaire_de_profil_exige_toutes_les_coordonnees(self):
        from administration.forms_profiles import ProfileForm

        form = ProfileForm({"name": "Essai", "description": "", "bookings": "read", "availability": "read",
                            "agendas": "seen", "contacts_scope": "none", "reports": "read",
                            "teachers_admin": "none", "accounts_admin": "none", "settings_admin": "none",
                            "privacy_admin": "write"})
        self.assertFalse(form.is_valid())
        self.assertIn("privacy_admin", form.errors)


class ReaderTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.reader = make_user(Role.READER)
        self.reader_client = login(Client(), self.reader)

    def test_fiches_des_professeurs_en_lecture(self):
        response = self.reader_client.get(url("teachers"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Ajouter un professeur</a>", response.content.decode())
        response = self.reader_client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("Consultation seule", response.content.decode())
        self.assertIn("disabled", response.content.decode())
        response = self.reader_client.post(url("teacher_edit", pk=self.teacher.pk), {"display_name": "Changé"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Teacher.objects.get(pk=self.teacher.pk).display_name, "Alice Martin")

    def test_rien_d_autre_dans_l_administration(self):
        for name in ("users", "settings", "mail", "rgpd", "security", "user_create", "teacher_create"):
            with self.subTest(page=name):
                self.assertEqual(self.reader_client.get(url(name)).status_code, 403)

    def test_lien_administration_dans_le_menu(self):
        page = self.reader_client.get(reverse("staff:home"), follow=True).content.decode()
        self.assertIn("Administration</a>", page)


class ProfessorTests(AdminTestCase):
    """Le professeur : pas d'administration ; les agendas de ses collègues en lecture, tous ou une sélection."""

    def setUp(self):
        super().setUp()
        self.third = Teacher.objects.create(display_name="Chloé Durand", discipline="Flûte", position=3)
        self.fourth = Teacher.objects.create(display_name="David Roux", discipline="Cor", position=4)

    def test_pas_d_administration(self):
        professor = make_user(Role.PROFESSOR, teacher=self.teacher, contacts="own")
        client = login(Client(), professor)
        self.assertEqual(client.get(url("home")).status_code, 403)
        page = client.get(reverse("staff:home"), follow=True).content.decode()
        self.assertNotIn("Administration</a>", page)

    def test_tous_les_agendas_en_lecture(self):
        professor = make_user(Role.PROFESSOR, teacher=self.teacher, contacts="own", all_teachers=True)
        everyone = set(Teacher.objects.values_list("pk", flat=True))
        self.assertEqual(permissions.visible_teacher_ids(professor), everyone)
        self.assertEqual(permissions.managed_teacher_ids(professor), {self.teacher.pk})

    def test_selection_au_cas_par_cas(self):
        """Il voit B et C (choisis dans sa fiche) en lecture, pas D ; il ne modifie que le sien ; il peut réserver un
        créneau libre sur B ou C, pas sur D."""
        professor = make_user(Role.PROFESSOR, teacher=self.teacher, contacts="own", all_teachers=False)
        professor.perimeter.set([self.other_teacher, self.third])
        seen = permissions.visible_teacher_ids(professor)
        self.assertEqual(seen, {self.teacher.pk, self.other_teacher.pk, self.third.pk})
        self.assertNotIn(self.fourth.pk, seen)
        self.assertEqual(permissions.managed_teacher_ids(professor), {self.teacher.pk})
        self.assertEqual(permissions.availability_teacher_ids(professor), {self.teacher.pk})
        client = login(Client(), professor)
        page = client.get(reverse("staff:booking_create")).content.decode()
        for name in ("Alice Martin", "Bruno Petit", "Chloé Durand"):
            self.assertIn(name, page)
        self.assertNotIn("David Roux", page)

    def test_selection_reglee_par_le_gestionnaire(self):
        manager = make_user(Role.MANAGER, contacts="all")
        professor = make_user(Role.PROFESSOR, teacher=self.teacher, contacts="own", all_teachers=False)
        client = login(Client(), manager)
        data = {"email": professor.email, "full_name": professor.full_name, "profile": professor.profile_id,
                "teacher": self.teacher.pk, "all_teachers": "False",
                "perimeter": [self.other_teacher.pk, self.third.pk]}
        response = client.post(url("user_edit", pk=professor.pk), data)
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        self.assertEqual(set(professor.perimeter.values_list("pk", flat=True)), {self.other_teacher.pk, self.third.pk})


class TeacherAccountGuardTests(AdminTestCase):
    """« Ajouter un professeur » : le compte créé suit les mêmes garde-fous que « Créer un compte » (relecture)."""

    def data(self, **overrides):
        from administration.tests.test_admin_teachers import teacher_data

        return teacher_data(**overrides)

    def test_gestionnaire_limite_ne_donne_pas_tous_les_agendas(self):
        limited = make_user(Role.MANAGER, contacts="all", all_teachers=False)
        client = login(Client(), limited)
        response = client.post(url("teacher_create"), self.data(account_all_teachers="on"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vous ne voyez pas tous les agendas")
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())
        self.assertFalse(StaffUser.objects.filter(email="claire.durand@example.fr").exists())

    def test_profil_professeur_plus_large_refuse(self):
        manager = make_user(Role.MANAGER, contacts="all")
        Profile.objects.filter(code="professor").update(settings_admin=Level.WRITE, privacy_admin=Level.WRITE)
        client = login(Client(), manager)
        response = client.post(url("teacher_create"), self.data())
        self.assertContains(response, "a plus de droits que le vôtre")
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())

    def test_compte_lecteur_relie_sans_tous_les_agendas(self):
        limited = make_user(Role.MANAGER, contacts="all", all_teachers=False)
        reader = make_user(Role.READER)
        client = login(Client(), limited)
        response = client.post(
            url("teacher_create"),
            self.data(account_email=reader.email, account_all_teachers="on", link_account="on"),
        )
        self.assertEqual(response.status_code, 200)
        reader.refresh_from_db()
        self.assertEqual(reader.role, Role.READER)
        self.assertIsNone(reader.teacher_id)


class DeactivationUnderLockTests(AdminTestCase):
    def test_gestionnaire_refuse_si_le_compte_devient_administrateur(self):
        from administration.forms_admin import GuardError
        from administration.views_accounts import check_deactivation

        manager = make_user(Role.MANAGER, contacts="all")
        target = make_user(Role.ADMIN, contacts="all")
        with self.assertRaises(GuardError):
            check_deactivation(target, manager)
