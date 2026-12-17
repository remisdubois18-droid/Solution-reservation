"""Professeurs : ajout, modification, désactivation, suppression, ordre (EF-18, EF-21)."""

import datetime as dt

from django.test import SimpleTestCase

from administration.forms_admin import MIN_CONTRAST, contrast_ratio
from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from core import timeutils
from core.models import Booking, Profile, SecurityEvent, StaffUser, Teacher, WeeklyAvailability
from core.tests.factories import make_booking, make_teacher, next_weekday


def teacher_data(**overrides):
    data = {
        "display_name": "Claire Durand",
        "discipline": "Flûte traversière",
        "default_duration": "45",
        "color": "#2d5a87",
        "active": "on",
        "position": "5",
        "notification_email": "claire@example.fr",
        "notify_each_event": "on",
        "digest_hour": "7",
        # Compte de l'espace agents, créé avec le professeur (ignoré à la modification).
        "account_email": "claire.durand@example.fr",
        "account_contacts": "own",
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


class ContrastTests(SimpleTestCase):
    def test_valeurs_de_reference(self):
        self.assertAlmostEqual(contrast_ratio("#000000", "#ffffff"), 21.0, places=1)
        self.assertAlmostEqual(contrast_ratio("#ffffff", "#ffffff"), 1.0, places=2)
        self.assertAlmostEqual(contrast_ratio("#767676", "#ffffff"), 4.54, places=1)  # valeur connue de WCAG

    def test_la_couleur_par_defaut_est_assez_foncee(self):
        self.assertGreaterEqual(contrast_ratio("#76546e", "#ffffff"), MIN_CONTRAST)

    def test_symetrique(self):
        self.assertAlmostEqual(contrast_ratio("#123456", "#ffffff"), contrast_ratio("#ffffff", "#123456"))


class TeacherListTests(AdminTestCase):
    def test_liste_dans_l_ordre_d_affichage(self):
        html = self.client.get(url("teachers")).content.decode()
        self.assertLess(html.index("Alice Martin"), html.index("Bruno Petit"))
        # Une liste nommée pour les lecteurs d'écran (plus un tableau : sur téléphone, rien ne défile de côté).
        self.assertIn('aria-label="Professeurs, dans l\'ordre où les familles les voient"', html)

    def test_lien_vers_les_disponibilites_du_professeur(self):
        response = self.client.get(url("teachers"))
        self.assertContains(response, f"{url('availability')}?prof={self.teacher.pk}")
        edit = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertContains(edit, f"{url('availability')}?prof={self.teacher.pk}")

    def test_comptage_des_rendez_vous(self):
        teacher = make_teacher("Denis Roux")
        make_booking(teacher, next_weekday(1))
        make_booking(teacher, next_weekday(1, hour=15), status=Booking.Status.CANCELLED)
        row = next(r for r in self.client.get(url("teachers")).context["rows"] if r["teacher"].pk == teacher.pk)
        self.assertEqual((row["teacher"].bookings_total, row["teacher"].bookings_upcoming), (2, 1))

    def test_un_nom_contenant_du_html_est_echappe(self):
        self.teacher.display_name = "<img src=x onerror=alert(1)>"
        self.teacher.discipline = "<script>alert(2)</script>"
        self.teacher.save()
        pages = (url("teachers"), url("teacher_edit", pk=self.teacher.pk), url("teacher_delete", pk=self.teacher.pk))
        for page in pages:
            html = self.client.get(page).content.decode()
            self.assertNotIn("<img src=x", html)
            self.assertNotIn("<script>alert(2)", html)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)

    def test_une_couleur_corrompue_n_arrive_pas_dans_le_style(self):
        Teacher.objects.filter(pk=self.teacher.pk).update(color="red;bac")
        html = self.client.get(url("teachers")).content.decode()
        self.assertNotIn("red;bac", html)
        # Chantier F (CSP sans attribut style) : la couleur n'est plus dans la page mais dans la feuille des couleurs,
        # où la valeur corrompue devient la couleur par défaut.
        self.assertIn(f"teacher-color-{self.teacher.pk}", html)
        css = self.client.get("/couleurs-professeurs.css").content.decode()
        self.assertNotIn("red;bac", css)
        self.assertIn(f".teacher-color-{self.teacher.pk}{{--teacher-color:#76546e;", css)


class TeacherCreationTests(AdminTestCase):
    def test_ajout_d_un_professeur_ne_demande_qu_un_parametrage(self):
        response = self.client.post(url("teacher_create"), teacher_data())
        teacher = Teacher.objects.get(display_name="Claire Durand")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        # La position envoyée (5) est ignorée : « Ordre d'affichage » a quitté la fiche, le nouveau passe en dernier.
        last = max(Teacher.objects.exclude(pk=teacher.pk).values_list("position", flat=True))
        self.assertEqual((teacher.default_duration, teacher.color, teacher.position), (45, "#2d5a87", last + 1))
        self.assertTrue(teacher.active)
        self.assertEqual(teacher.notification_email, "claire@example.fr")
        self.assertTrue(any("horaires habituels" in text for text in messages_of(response)))
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_teacher_created", user=self.admin).exists())

    def test_le_nouveau_professeur_passe_en_dernier_par_defaut(self):
        response = self.client.get(url("teacher_create"))
        form = response.context["form"]
        self.assertNotIn("position", form.fields)  # plus de champ « Ordre d'affichage » (page « Changer l'ordre »)
        last = max(Teacher.objects.values_list("position", flat=True))
        self.assertEqual(form.instance.position, last + 1)
        self.assertNotContains(response, "Ordre d'affichage")

    def test_il_apparait_ensuite_au_public(self):
        make_cached = self.client.post(url("teacher_create"), teacher_data())
        self.assertEqual(make_cached.status_code, 302)
        from django.test import Client

        public = Client().get("/")
        self.assertContains(public, "Claire Durand")

    def test_couleur_trop_claire_refusee(self):
        response = self.client.post(url("teacher_create"), teacher_data(color="#ffee99"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "trop claire")
        self.assertContains(response, 'href="#id_color"')
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())

    def test_couleur_invalide_refusee(self):
        for color in ("rouge", "#12345", "#gggggg", "javascript:1", "#2d5a8711"):
            with self.subTest(color=color):
                response = self.client.post(url("teacher_create"), teacher_data(color=color))
                self.assertEqual(response.status_code, 200)
                self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())

    def test_couleur_normalisee_en_minuscules(self):
        self.client.post(url("teacher_create"), teacher_data(color="#2D5A87"))
        self.assertEqual(Teacher.objects.get(display_name="Claire Durand").color, "#2d5a87")

    def test_duree_hors_limites_refusee(self):
        for duration in ("0", "4", "241", "abc", ""):
            with self.subTest(duration=duration):
                response = self.client.post(url("teacher_create"), teacher_data(default_duration=duration))
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())

    def test_nom_obligatoire(self):
        response = self.client.post(url("teacher_create"), teacher_data(display_name="   "))
        self.assertContains(response, "Indiquez le nom du professeur")

    def test_heure_et_adresse_de_notification_validees(self):
        self.assertEqual(self.client.post(url("teacher_create"), teacher_data(digest_hour="24")).status_code, 200)
        self.assertEqual(self.client.post(url("teacher_create"), teacher_data(notification_email="x")).status_code, 200)
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())


class TeacherAccountTests(AdminTestCase):
    """Un professeur s'ajoute avec son compte de l'espace agents : sans compte, il ne gère pas ses rendez-vous."""

    def test_le_compte_est_cree_avec_le_professeur_et_invite(self):
        from core.models import OutboundEmail

        response = self.client.post(url("teacher_create"), teacher_data(notification_email=""))
        teacher = Teacher.objects.get(display_name="Claire Durand")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        account = StaffUser.objects.get(email="claire.durand@example.fr")
        self.assertEqual(
            (account.role, account.teacher, account.full_name, account.contacts_scope, account.all_teachers),
            (StaffUser.Role.PROFESSOR, teacher, "Claire Durand", "own", False),
        )
        self.assertFalse(account.has_usable_password())
        self.assertTrue(OutboundEmail.objects.filter(to_address=account.email, kind="staff_invitation").exists())
        self.assertEqual(teacher.notification_email, account.email)  # notifications dans sa boîte, par défaut
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_user_created", user=account).exists())
        self.assertTrue(any("invitation est envoyée" in text for text in messages_of(response)))

    def test_voir_les_autres_agendas_si_coche(self):
        self.client.post(url("teacher_create"), teacher_data(account_all_teachers="on", account_contacts="none"))
        account = StaffUser.objects.get(email="claire.durand@example.fr")
        self.assertEqual((account.all_teachers, account.contacts_scope), (True, "none"))

    def test_adresse_obligatoire_et_unique(self):
        response = self.client.post(url("teacher_create"), teacher_data(account_email=""))
        self.assertContains(response, "elle sert à créer son compte")
        self.assertNotContains(response, "Relier ce professeur à ce compte")  # case montrée seulement si utile
        StaffUser.objects.create_user(email="claire.durand@example.fr", full_name="Déjà là")
        response = self.client.post(url("teacher_create"), teacher_data(account_email="Claire.Durand@example.fr"))
        self.assertContains(response, "Un compte existe déjà avec cette adresse e-mail.")
        self.assertContains(response, "celui de Déjà là (Lecteur)")
        self.assertContains(response, 'name="link_account"')  # la page propose de relier ce compte
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())


class TeacherLinkedToExistingAccountTests(AdminTestCase):
    """« Ajouter un professeur » pour une personne qui a déjà un compte : la fiche est reliée à ce compte (case
    « Relier ce professeur à ce compte »), sans nouveau compte ni invitation. Avant, la page renvoyait vers « Comptes »,
    où le rôle Professeur demande un professeur qu'on ne pouvait pas créer : impasse."""

    def post_link(self, email, **overrides):
        return self.client.post(
            url("teacher_create"), teacher_data(account_email=email, link_account="on", **overrides)
        )

    def test_un_compte_lecteur_devient_professeur_de_sa_fiche(self):
        from core.models import OutboundEmail

        account = StaffUser.objects.create_user(email="claire.durand@example.fr", full_name="Claire D.")
        response = self.post_link("Claire.Durand@example.fr", notification_email="", account_contacts="none")
        teacher = Teacher.objects.get(display_name="Claire Durand")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        account.refresh_from_db()
        self.assertEqual(
            (account.role, account.teacher, account.contacts_scope, account.all_teachers, account.full_name),
            (StaffUser.Role.PROFESSOR, teacher, "none", False, "Claire D."),
        )
        self.assertEqual(StaffUser.objects.filter(email__iexact="claire.durand@example.fr").count(), 1)
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_invitation").exists())
        self.assertEqual(teacher.notification_email, account.email)
        self.assertTrue(any("reliée au compte existant de Claire D." in text for text in messages_of(response)))
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_teacher_created").exists())
        event = SecurityEvent.objects.get(kind="admin_rights_changed", user=account)
        self.assertEqual(event.detail["changes"]["role"], {"old": "Lecteur", "new": "Professeur"})
        self.assertEqual(event.detail["changes"]["teacher"], {"old": "aucun", "new": "Claire Durand"})

    def test_l_administrateur_garde_son_role(self):
        response = self.post_link(self.admin.email)
        teacher = Teacher.objects.get(display_name="Claire Durand")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        self.admin.refresh_from_db()
        self.assertEqual((self.admin.role, self.admin.teacher), (StaffUser.Role.ADMIN, teacher))
        # Il voit et gère toujours tous les agendas, le sien compris : la grille de son agenda s'affiche.
        agenda = self.client.get("/gestion/agenda?prof=" + str(teacher.pk))
        self.assertEqual(agenda.status_code, 200)
        self.assertContains(agenda, "agenda-surface")

    def test_un_gestionnaire_limite_recoit_cet_agenda(self):
        manager = StaffUser.objects.create_user(
            email="g@example.fr", full_name="Gestion", role=StaffUser.Role.MANAGER, all_teachers=False
        )
        manager.perimeter.add(self.teacher)
        self.post_link("g@example.fr")
        teacher = Teacher.objects.get(display_name="Claire Durand")
        manager.refresh_from_db()
        self.assertEqual((manager.role, manager.teacher), (StaffUser.Role.MANAGER, teacher))
        self.assertEqual(set(manager.perimeter.all()), {self.teacher, teacher})

    def test_un_compte_deja_relie_est_refuse(self):
        StaffUser.objects.create_user(
            email="p@example.fr", full_name="Prof", role=StaffUser.Role.PROFESSOR, teacher=self.teacher
        )
        response = self.post_link("p@example.fr")
        self.assertContains(response, "Ce compte est déjà relié au professeur «\u00a0Alice Martin\u00a0»")
        self.assertNotContains(response, 'name="link_account"')
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())

    def test_sans_la_case_rien_n_est_cree(self):
        StaffUser.objects.create_user(email="claire.durand@example.fr", full_name="Claire D.")
        response = self.client.post(url("teacher_create"), teacher_data())
        self.assertContains(response, "cochez «\u00a0Relier ce professeur à ce compte\u00a0»")
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())
        self.assertIsNone(StaffUser.objects.get(email="claire.durand@example.fr").teacher)

    def test_case_cochee_avec_une_nouvelle_adresse_cree_le_compte(self):
        response = self.post_link("nouvelle@example.fr")
        teacher = Teacher.objects.get(display_name="Claire Durand")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        account = StaffUser.objects.get(email="nouvelle@example.fr")
        self.assertEqual((account.role, account.teacher), (StaffUser.Role.PROFESSOR, teacher))
        self.assertTrue(any("invitation est envoyée" in text for text in messages_of(response)))

    def test_tout_ou_rien_si_l_invitation_echoue(self):
        from unittest import mock

        with mock.patch("accounts.services.send_invitation", side_effect=RuntimeError("panne")):
            with self.assertRaises(RuntimeError):
                self.client.post(url("teacher_create"), teacher_data())
        self.assertFalse(Teacher.objects.filter(display_name="Claire Durand").exists())
        self.assertFalse(StaffUser.objects.filter(email="claire.durand@example.fr").exists())

    def test_fiche_d_un_professeur_sans_compte(self):
        teacher = make_teacher("Sans Compte")
        response = self.client.get(url("teacher_edit", pk=teacher.pk))
        self.assertContains(response, "Ce professeur n'a pas de compte")
        create = response.context["new_account_url"]
        self.assertContains(response, "Créer un compte")
        form = self.client.get(create).context["form"]
        profile = Profile.objects.get(pk=form.initial["profile"])  # version 1.2.0 : un profil « son agenda »
        self.assertEqual(
            (profile.derived_role, form.initial["teacher"], form.initial["full_name"]),
            (StaffUser.Role.PROFESSOR, teacher.pk, "Sans Compte"),
        )
        self.assertContains(self.client.get(url("teachers")), "Sans compte")

    def test_fiche_d_un_professeur_avec_compte(self):
        self.client.post(url("teacher_create"), teacher_data())
        teacher = Teacher.objects.get(display_name="Claire Durand")
        response = self.client.get(url("teacher_edit", pk=teacher.pk))
        self.assertContains(response, "claire.durand@example.fr")
        self.assertContains(response, "invitation en attente")
        self.assertNotContains(response, "Ce professeur n'a pas de compte")

    def test_preremplissage_ignore_les_valeurs_invalides(self):
        form = self.client.get(url("user_create") + "?role=dieu&teacher=999999&nom=").context["form"]
        self.assertNotIn("role", form.initial)
        self.assertNotIn("teacher", form.initial)


class TeacherEditTests(AdminTestCase):
    def edit(self, **overrides):
        values = teacher_data(
            display_name=self.teacher.display_name,
            discipline=self.teacher.discipline,
            default_duration=str(self.teacher.default_duration),
            color=self.teacher.color,
            position=str(self.teacher.position),
            notification_email=self.teacher.notification_email,
            notify_each_event="on",
        )
        values.update(overrides)
        data = {key: value for key, value in values.items() if value is not None}
        return self.client.post(url("teacher_edit", pk=self.teacher.pk), data)

    def test_modification_journalisee(self):
        response = self.edit(discipline="Alto", digest_hour="8")
        self.assertRedirects(response, url("teacher_edit", pk=self.teacher.pk))
        self.teacher.refresh_from_db()
        self.assertEqual((self.teacher.discipline, self.teacher.digest_hour), ("Alto", 8))
        event = SecurityEvent.objects.get(kind="admin_teacher_updated")
        self.assertEqual(event.detail["changes"]["discipline"], {"old": "Violon", "new": "Alto"})
        self.assertNotIn("color", event.detail["changes"])

    def test_la_duree_et_l_ordre_ne_se_reglent_plus_dans_la_fiche(self):
        # Un seul endroit pour chaque réglage : la durée dans les Disponibilités (#duree), l'ordre sur la page
        # « Changer l'ordre ». Une valeur envoyée pour eux par un ancien formulaire est ignorée.
        response = self.edit(default_duration="60", position="9", discipline="Alto")
        self.assertRedirects(response, url("teacher_edit", pk=self.teacher.pk))
        self.teacher.refresh_from_db()
        self.assertEqual((self.teacher.default_duration, self.teacher.discipline), (30, "Alto"))
        self.assertNotEqual(self.teacher.position, 9)
        changes = SecurityEvent.objects.get(kind="admin_teacher_updated").detail["changes"]
        self.assertEqual(set(changes), {"discipline"})
        page = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        form = page.context["form"]
        self.assertFalse({"default_duration", "position", "active"} & set(form.fields))
        self.assertNotContains(page, "Ordre d'affichage")
        self.assertNotContains(page, 'name="default_duration"')
        # La fiche affiche la durée, avec un lien « Changer » vers la section de la page Disponibilités.
        self.assertContains(page, "<dt>Durée habituelle</dt><dd>30&nbsp;minutes · ", html=False)
        self.assertContains(page, f'href="{url("availability")}?prof={self.teacher.pk}&amp;changer=duree#duree">Changer<')

    def test_aucune_modification(self):
        response = self.edit()
        self.assertTrue(any("Aucune modification" in text for text in messages_of(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_teacher_updated").exists())

    def test_la_fiche_ne_retire_plus_de_la_reservation_par_une_case(self):
        # « Retirer de la réservation » est un bouton à part (teacher_toggle) : enregistrer la fiche sans la case
        # « active » (absente du formulaire) ne retire pas le professeur.
        self.edit(active=None)
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.active)
        page = self.client.get(url("teacher_edit", pk=self.teacher.pk)).content.decode()
        form = page[page.index(f'action="{url("teacher_toggle", pk=self.teacher.pk)}"') :]
        form = form[: form.index("</form>")]
        self.assertIn('name="active" value="0"', form)
        self.assertIn(f'name="next" value="{url("teacher_edit", pk=self.teacher.pk)}"', form)
        self.assertIn('<button class="button secondary" type="submit">Retirer de la réservation</button>', form)

    def test_formulaire_invalide_ne_modifie_rien(self):
        self.edit(display_name="Nom non enregistré", color="#ffffff")
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.display_name, "Alice Martin")


class TeacherDeactivationAndDeletionTests(AdminTestCase):
    def test_desactivation_et_reactivation(self):
        response = self.client.post(url("teacher_toggle", pk=self.teacher.pk))
        self.assertRedirects(response, url("teachers"))
        self.teacher.refresh_from_db()
        self.assertFalse(self.teacher.active)
        self.client.post(url("teacher_toggle", pk=self.teacher.pk))
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.active)
        self.assertEqual(SecurityEvent.objects.filter(kind="admin_teacher_activation").count(), 2)

    def test_un_professeur_desactive_n_est_plus_propose_au_public(self):
        from django.test import Client

        self.client.post(url("teacher_toggle", pk=self.teacher.pk))
        public = Client().get("/", follow=True)  # il ne reste qu'un professeur : la page passe directement au suivant
        self.assertNotContains(public, "Alice Martin")
        self.assertContains(public, "Bruno Petit")

    def test_la_desactivation_conserve_les_rendez_vous(self):
        booking = make_booking(self.teacher, next_weekday(1))
        response = self.client.post(url("teacher_toggle", pk=self.teacher.pk))
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        self.assertTrue(
            any(
                "1 rendez-vous à venir sont conservés" in t or "rendez-vous à venir" in t for t in messages_of(response)
            )
        )

    def test_alerte_quand_plus_aucun_professeur_n_est_propose(self):
        Teacher.objects.filter(pk=self.other_teacher.pk).update(active=False)
        response = self.client.post(url("teacher_toggle", pk=self.teacher.pk))
        self.assertTrue(
            any("Attention\u00a0: les familles ne peuvent plus réserver avec aucun professeur." in text
                for text in messages_of(response))
        )

    def test_suppression_d_un_professeur_sans_rendez_vous(self):
        WeeklyAvailability.objects.create(
            teacher=self.other_teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(16)
        )
        page = self.client.get(url("teacher_delete", pk=self.other_teacher.pk))
        self.assertContains(page, "Supprimer définitivement")
        self.assertTrue(Teacher.objects.filter(pk=self.other_teacher.pk).exists())
        response = self.client.post(url("teacher_delete", pk=self.other_teacher.pk))
        self.assertRedirects(response, url("teachers"))
        self.assertFalse(Teacher.objects.filter(pk=self.other_teacher.pk).exists())
        self.assertFalse(WeeklyAvailability.objects.filter(teacher_id=self.other_teacher.pk).exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_teacher_deleted").exists())

    def test_jamais_de_suppression_d_un_professeur_qui_a_des_rendez_vous(self):
        make_booking(self.teacher, next_weekday(1))
        for method in (self.client.get, self.client.post):
            response = method(url("teacher_delete", pk=self.teacher.pk))
            self.assertRedirects(response, url("teacher_edit", pk=self.teacher.pk))
            self.assertTrue(any("Retirer de la réservation" in text for text in messages_of(response)))
        self.assertTrue(Teacher.objects.filter(pk=self.teacher.pk).exists())
        self.assertEqual(self.teacher.bookings.count(), 1)

    def test_un_rendez_vous_annule_ou_passe_protege_aussi(self):
        past = timeutils.now() - dt.timedelta(days=400)
        make_booking(self.teacher, past, status=Booking.Status.CANCELLED)
        self.client.post(url("teacher_delete", pk=self.teacher.pk))
        self.assertTrue(Teacher.objects.filter(pk=self.teacher.pk).exists())

    def test_pas_de_suppression_si_un_compte_est_associe(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(teacher=self.other_teacher, role="professor")
        response = self.client.post(url("teacher_delete", pk=self.other_teacher.pk))
        self.assertRedirects(response, url("teacher_edit", pk=self.other_teacher.pk))
        self.assertTrue(Teacher.objects.filter(pk=self.other_teacher.pk).exists())

    def test_la_fiche_ne_propose_la_suppression_que_si_elle_est_possible(self):
        make_booking(self.teacher, next_weekday(1))
        with_bookings = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertNotContains(with_bookings, url("teacher_delete", pk=self.teacher.pk))
        without = self.client.get(url("teacher_edit", pk=self.other_teacher.pk))
        self.assertContains(without, url("teacher_delete", pk=self.other_teacher.pk))

    def test_suppression_refusee_si_un_rendez_vous_arrive_entre_temps(self):
        from unittest import mock

        from django.db.models import ProtectedError

        with mock.patch.object(Teacher, "delete", side_effect=ProtectedError("protégé", [])):
            response = self.client.post(url("teacher_delete", pk=self.other_teacher.pk))
        self.assertRedirects(response, url("teacher_edit", pk=self.other_teacher.pk))
        self.assertTrue(Teacher.objects.filter(pk=self.other_teacher.pk).exists())


class TeacherOrderTests(AdminTestCase):
    def names(self):
        return list(Teacher.objects.values_list("display_name", flat=True))

    def test_descendre_puis_monter(self):
        self.client.post(url("teacher_move", pk=self.teacher.pk), {"direction": "down"})
        self.assertEqual(self.names(), ["Bruno Petit", "Alice Martin"])
        self.client.post(url("teacher_move", pk=self.teacher.pk), {"direction": "up"})
        self.assertEqual(self.names(), ["Alice Martin", "Bruno Petit"])

    def test_aux_extremites_rien_ne_change(self):
        self.client.post(url("teacher_move", pk=self.teacher.pk), {"direction": "up"})
        self.assertEqual(self.names(), ["Alice Martin", "Bruno Petit"])

    def test_positions_egales_renumerotees(self):
        Teacher.objects.update(position=0)
        third = Teacher.objects.create(display_name="Camille Zola", position=0)
        self.client.post(url("teacher_move", pk=third.pk), {"direction": "up"})
        self.assertEqual(list(Teacher.objects.values_list("position", flat=True)), [1, 2, 3])
        self.assertEqual(self.names()[1], "Camille Zola")

    def test_sens_invalide(self):
        move = url("teacher_move", pk=self.teacher.pk)
        self.assertEqual(self.client.post(move, {"direction": "left"}).status_code, 404)
        self.assertEqual(self.client.post(move).status_code, 404)

    def test_professeur_inconnu(self):
        self.assertEqual(self.client.post(url("teacher_move", pk=999999), {"direction": "up"}).status_code, 404)
