"""Profils de droits (version 1.2.0) : Administration → Comptes → « Profils ».

Chaque compte a un profil ; chaque réglage du profil se choisit en Aucun accès, Lecture ou Modification
(core.models.Profile, core/permissions.py). Ces essais vérifient la page, la création, la modification (qui change
aussitôt les droits des comptes du profil), la suppression, les garde-fous, et que les droits réellement appliqués
suivent le profil, y compris pour des profils nouveaux (« Accueil », « Planning »).
"""

import datetime as dt

from django.urls import reverse

from accounts import recent_proof, totp
from accounts.tests.helpers import clock_at, code_for
from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core import permissions, timeutils
from core.models import DEFAULT_PROFILES, PROFILE_RIGHTS, ContactsScope, Profile, SecurityEvent, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role
Level = Profile.Level


def profile_data(**overrides):
    data = {
        "name": "Accueil",
        "description": "Prend les rendez-vous au téléphone.",
        "bookings": "write",
        "availability": "read",
        "agendas": "seen",
        "contacts_scope": "none",
        "reports": "none",
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


class DefaultProfilesTests(AdminTestCase):
    def test_quatre_profils_de_depart_aux_droits_des_anciens_roles(self):
        for code, values in DEFAULT_PROFILES.items():
            with self.subTest(profil=code):
                profile = Profile.objects.get(code=code)
                self.assertEqual(profile.name, values["name"])
                for right in PROFILE_RIGHTS:
                    self.assertEqual(getattr(profile, right), values[right], right)
                self.assertEqual(profile.derived_role, code)

    def test_chaque_compte_a_le_profil_de_son_ancien_role(self):
        for account in (self.admin, self.agent):
            account.refresh_from_db()
            self.assertIsNotNone(account.profile_id)
            self.assertEqual(account.profile.derived_role, account.role)
            self.assertEqual(account.profile.contacts_scope, account.contacts_scope)

    def test_meme_role_autres_coordonnees_une_variante(self):
        manager_all = make_user(role=Role.MANAGER, contacts="all")
        manager_none = make_user(role=Role.MANAGER, contacts="none")
        self.assertNotEqual(manager_all.profile_id, manager_none.profile_id)
        self.assertEqual(manager_all.profile.derived_role, manager_none.profile.derived_role)
        self.assertEqual((manager_all.role, manager_all.contacts_scope), (Role.MANAGER, "all"))
        # La variante est réutilisée, pas recréée.
        self.assertEqual(make_user(role=Role.MANAGER, contacts="all").profile_id, manager_all.profile_id)


class PageTests(AdminTestCase):
    def test_tableau_un_profil_par_colonne(self):
        response = self.client.get(url("roles"))
        self.assertContains(response, "Qui peut faire quoi")
        for profile in Profile.objects.all():
            self.assertContains(response, profile.name)
            self.assertContains(response, url("profile_edit", code=profile.code))
        self.assertContains(response, url("profile_create"))

    def test_copier_reprend_les_reglages(self):
        response = self.client.get(url("profile_create") + "?depuis=professor")
        self.assertContains(response, 'value="Copie de Professeur"')
        self.assertRegex(response.content.decode(), r'name="agendas" value="own"[^>]*checked')

    def test_reserve_aux_administrateurs(self):
        manager = make_user(role=Role.MANAGER)
        login(self.client, manager)
        # Version 1.4.0 : le gestionnaire voit la page Profils (lecture) ; créer ou modifier un profil reste à
        # l'administrateur.
        self.assertEqual(self.client.get(url("roles")).status_code, 200)
        for target in (url("profile_create"), url("profile_edit", code="reader")):
            with self.subTest(page=target):
                self.assertEqual(self.client.get(target).status_code, 403)
        response = self.client.post(url("profile_create"), profile_data())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Profile.objects.filter(name="Accueil").exists())


class CreateTests(AdminTestCase):
    def test_creation_journalisee(self):
        response = self.client.post(url("profile_create"), profile_data())
        self.assertRedirects(response, url("roles"))
        profile = Profile.objects.get(name="Accueil")
        self.assertEqual(profile.code, "accueil")
        self.assertEqual((profile.bookings, profile.availability, profile.reports), ("write", "read", "none"))
        self.assertEqual(profile.derived_role, Role.MANAGER)
        self.assertGreater(profile.order, Profile.objects.exclude(pk=profile.pk).order_by("-order").first().order)
        event = SecurityEvent.objects.get(kind="admin_profile_created")
        self.assertEqual(event.detail["profile"], "Accueil")

    def test_nom_obligatoire_et_unique(self):
        response = self.client.post(url("profile_create"), profile_data(name="  "))
        self.assertContains(response, "Ce champ est obligatoire.")
        response = self.client.post(url("profile_create"), profile_data(name="lecteur"))
        self.assertContains(response, "Un profil porte déjà ce nom.")

    def test_code_reserve_evite(self):
        self.client.post(url("profile_create"), profile_data(name="Nouveau"))
        self.assertEqual(Profile.objects.get(name="Nouveau").code, "nouveau-2")
        self.assertEqual(self.client.get(url("profile_edit", code="nouveau-2")).status_code, 200)

    def test_reglages_incoherents_refuses(self):
        response = self.client.post(url("profile_create"), profile_data(bookings="read", contacts_scope="own"))
        self.assertContains(response, "suppose de modifier des rendez-vous")
        response = self.client.post(url("profile_create"), profile_data(bookings="read", bulk_cancel="on"))
        self.assertContains(response, "Annuler plusieurs rendez-vous suppose de pouvoir les modifier")
        self.assertFalse(Profile.objects.filter(name="Accueil").exists())

    def test_sans_agenda_seulement_avec_de_l_administration(self):
        # Version 1.4.2 : « Aucun accès » aux rendez-vous (profil DPO) suppose au moins un élément de l'administration ;
        # les disponibilités suivent (Aucun accès).
        response = self.client.post(url("profile_create"), profile_data(bookings="none"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Profile.objects.filter(name="Accueil").exists())
        profile = Profile.objects.create(code="vide", name="Vide", bookings="none", availability="read")
        self.assertEqual((profile.bookings, profile.availability), ("none", "none"))
        profile = Profile.objects.create(code="vide2", name="Vide 2", bookings="read", availability="none")
        self.assertEqual(profile.availability, "read")

    def test_profil_d_administration_a_tous_les_droits(self):
        self.client.post(url("profile_create"), profile_data(name="Direction", is_admin="on", contacts_scope="all"))
        profile = Profile.objects.get(name="Direction")
        self.assertTrue(profile.is_admin)
        self.assertEqual((profile.bookings, profile.availability, profile.reports), ("write", "write", "write"))
        self.assertTrue(profile.bulk_cancel)
        self.assertEqual(profile.derived_role, Role.ADMIN)


class EditTests(AdminTestCase):
    def test_modifier_un_profil_change_aussitot_ses_comptes(self):
        reader = Profile.objects.get(code="reader")
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.profile, reader)
        self.assertEqual(permissions.managed_teacher_ids(self.agent), set())
        response = self.client.post(
            url("profile_edit", code="reader"),
            profile_data(name="Lecteur", bookings="write", availability="read", reports="read"),
        )
        self.assertRedirects(response, url("roles"))
        self.assertIn("ont changé aussitôt", " ".join(messages_of(response)))
        agent = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual(agent.role, Role.MANAGER)  # rôle recopié du profil
        self.assertEqual(permissions.managed_teacher_ids(agent), {self.teacher.pk, self.other_teacher.pk})
        self.assertEqual(permissions.availability_teacher_ids(agent), set())
        event = SecurityEvent.objects.get(kind="admin_profile_changed")
        self.assertEqual(event.detail["accounts"], 1)
        self.assertEqual(event.detail["changes"]["Rendez-vous des familles"], {"old": "Lecture", "new": "Modification"})

    def test_rien_n_a_change(self):
        profile = Profile.objects.get(code="reader")
        data = {field: getattr(profile, field) for field in ("name", "description", "bookings", "availability",
                                                              "agendas", "contacts_scope", "reports")}
        data["can_book"] = "on"  # case cochée du Lecteur (constat d'audit DRO-03), envoyée par le vrai formulaire
        response = self.client.post(url("profile_edit", code="reader"), data)
        self.assertIn("Rien n'a changé.", messages_of(response))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_profile_changed").exists())

    def test_l_administration_ne_se_change_pas_sur_un_profil_qui_a_des_comptes(self):
        self.client.post(url("profile_edit", code="reader"), profile_data(name="Lecteur", is_admin="on"))
        self.assertFalse(Profile.objects.get(code="reader").is_admin)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.role, Role.MANAGER)  # le reste est enregistré, pas l'administration
        response = self.client.get(url("profile_edit", code="admin"))
        self.assertRegex(response.content.decode(), r'name="is_admin"[^>]*disabled')

    def test_toutes_les_coordonnees_demandent_le_code(self):
        # Connexion vieille de 10 minutes : elle ne prouve plus une double authentification récente.
        self.admin.totp_secret = totp.generate_secret()
        self.admin.totp_confirmed_at = timeutils.now()
        self.admin.save(update_fields=["totp_secret", "totp_confirmed_at"])
        session = self.client.session
        session["staff_login_at"] = int((timeutils.now() - dt.timedelta(minutes=10)).timestamp())
        session.save()
        data = profile_data(name="Lecteur", bookings="read", availability="read", reports="read", contacts_scope="all")
        response = self.client.post(url("profile_edit", code="reader"), data)
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.assertEqual(Profile.objects.get(code="reader").contacts_scope, ContactsScope.NONE)
        with clock_at():
            response = self.client.post(
                url("profile_edit", code="reader"), {**data, recent_proof.CODE_FIELD: code_for(self.admin)}
            )
        self.assertRedirects(response, url("roles"))
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).contacts_scope, ContactsScope.ALL)

    def test_le_sien_refuse_pour_des_comptes_sans_professeur(self):
        response = self.client.post(url("profile_edit", code="reader"), profile_data(name="Lecteur", agendas="own"))
        self.assertContains(response, "pas de professeur associé")
        self.assertEqual(Profile.objects.get(code="reader").agendas, Profile.Agendas.SEEN)


class DeleteTests(AdminTestCase):
    def test_profil_avec_des_comptes_garde(self):
        response = self.client.post(url("profile_delete", code="reader"))
        self.assertRedirects(response, url("profile_edit", code="reader"))
        self.assertTrue(Profile.objects.filter(code="reader").exists())

    def test_profil_sans_compte_supprime_et_journalise(self):
        self.client.post(url("profile_create"), profile_data())
        response = self.client.post(url("profile_delete", code="accueil"))
        self.assertRedirects(response, url("roles"))
        self.assertFalse(Profile.objects.filter(code="accueil").exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_profile_deleted").exists())

    def test_suppression_par_post_seulement(self):
        self.client.post(url("profile_create"), profile_data())
        self.assertEqual(self.client.get(url("profile_delete", code="accueil")).status_code, 405)
        self.assertTrue(Profile.objects.filter(code="accueil").exists())


class AccountFormTests(AdminTestCase):
    def test_le_profil_choisi_donne_le_role_et_les_coordonnees(self):
        accueil = Profile.objects.create(code="accueil", name="Accueil", bookings="write", availability="read",
                                         reports="none", contacts_scope="all")
        data = {"email": "accueil@example.fr", "full_name": "Agent Accueil", "profile": accueil.pk,
                "all_teachers": "on", "teacher": ""}
        response = self.client.post(url("user_create"), data)  # connexion récente : pas de code à redemander
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        account = StaffUser.objects.get(email="accueil@example.fr")
        self.assertEqual((account.profile, account.role, account.contacts_scope), (accueil, Role.MANAGER, "all"))

    def test_la_liste_se_filtre_par_profil(self):
        response = self.client.get(url("users"), {"profile": self.agent.profile_id})
        self.assertContains(response, self.agent.email)
        self.assertNotContains(response, self.admin.email)


class AppliedRightsTests(AdminTestCase):
    """Les droits réellement appliqués suivent chaque réglage du profil, pas seulement le rôle recopié."""

    def account(self, **rights):
        profile = Profile.objects.create(code=f"essai-{Profile.objects.count()}", name=f"Essai {Profile.objects.count()}",
                                         **rights)
        account = make_user(role=Role.READER)
        account.apply_profile(profile)
        account.save()
        return StaffUser.objects.get(pk=account.pk)

    def test_rendez_vous_sans_disponibilites(self):
        account = self.account(bookings="write", availability="read", reports="none")
        everyone = {self.teacher.pk, self.other_teacher.pk}
        self.assertEqual(permissions.managed_teacher_ids(account), everyone)
        self.assertEqual(permissions.availability_teacher_ids(account), set())
        self.assertEqual(permissions.organized_teacher_ids(account), everyone)
        self.assertFalse(permissions.can_manage_availability(account, self.teacher.pk))
        self.assertFalse(permissions.can_view_reports(account))
        self.assertFalse(permissions.can_bulk_cancel(account))

    def test_disponibilites_sans_rendez_vous(self):
        account = self.account(bookings="read", availability="write", reports="read")
        everyone = {self.teacher.pk, self.other_teacher.pk}
        self.assertEqual(permissions.managed_teacher_ids(account), set())
        self.assertEqual(permissions.availability_teacher_ids(account), everyone)
        self.assertTrue(permissions.can_view_reports(account))
        self.assertFalse(permissions.can_build_reports(account))

    def test_menu_selon_le_profil(self):
        account = self.account(bookings="write", availability="read", reports="none")
        login(self.client, account)
        page = self.client.get(reverse("staff:home"), follow=True).content.decode()
        self.assertNotIn(reverse("reports:home"), page)
        self.assertIn("Essai", page)  # le nom du profil, en haut de page

    def test_annulation_en_masse(self):
        allowed = self.account(bookings="write", availability="read", bulk_cancel=True)
        refused = self.account(bookings="write", availability="read", bulk_cancel=False)
        self.assertTrue(permissions.can_bulk_cancel(allowed))
        self.assertFalse(permissions.can_bulk_cancel(refused))

    def test_le_sien(self):
        account = self.account(bookings="write", availability="write", agendas="own")
        account.teacher = self.teacher
        account.save()
        account = StaffUser.objects.get(pk=account.pk)
        self.assertEqual(account.role, Role.PROFESSOR)
        self.assertEqual(permissions.managed_teacher_ids(account), {self.teacher.pk})
        self.assertEqual(permissions.visible_teacher_ids(account), {self.teacher.pk, self.other_teacher.pk})


class ReviewGuardsTests(AdminTestCase):
    """Garde-fous ajoutés à la relecture de la version 1.2.0."""

    def test_le_compte_d_un_professeur_suit_le_profil_professeur_modifie(self):
        professor = Profile.objects.get(code="professor")
        professor.reports = Level.READ
        professor.save()
        self.assertEqual(Profile.for_teacher(professor.contacts_scope), professor)
        variant = Profile.for_teacher(ContactsScope.ALL if professor.contacts_scope != ContactsScope.ALL else "none")
        self.assertEqual(variant.reports, Level.READ)  # la variante reprend les réglages actuels, pas ceux d'origine
        self.assertEqual(variant.agendas, Profile.Agendas.OWN)
        self.assertFalse(variant.is_admin)

    def test_plus_de_droits_demande_le_code(self):
        self.admin.totp_secret = totp.generate_secret()
        self.admin.totp_confirmed_at = timeutils.now()
        self.admin.save(update_fields=["totp_secret", "totp_confirmed_at"])
        session = self.client.session
        session["staff_login_at"] = int((timeutils.now() - dt.timedelta(minutes=10)).timestamp())
        session.save()
        data = profile_data(name="Lecteur", bookings="write", availability="read", reports="none")
        response = self.client.post(url("profile_edit", code="reader"), data)
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.assertContains(response, "Rendez-vous des familles")
        self.assertEqual(Profile.objects.get(code="reader").bookings, Level.READ)
        # Retirer des droits ne demande rien.
        Profile.objects.filter(code="reader").update(reports=Level.READ)
        response = self.client.post(
            url("profile_edit", code="reader"), profile_data(name="Lecteur", bookings="read", reports="none")
        )
        self.assertRedirects(response, url("roles"))

    def test_un_administrateur_garde_toutes_les_coordonnees(self):
        response = self.client.post(
            url("profile_edit", code="admin"), profile_data(name="Administrateur", is_admin="on", contacts_scope="own")
        )
        self.assertContains(response, "Aucun autre administrateur actif")
        self.assertEqual(Profile.objects.get(code="admin").contacts_scope, ContactsScope.ALL)

    def test_nouveau_compte_lecteur_par_defaut(self):
        Profile.objects.create(code="planning", name="Planning", order=99, bookings=Level.WRITE,
                               availability=Level.WRITE)
        reader = Profile.objects.get(code="reader")
        self.assertContains(self.client.get(url("user_create")), f'<option value="{reader.pk}" selected')
