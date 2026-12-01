"""Professeur ajouté par erreur, professeur sans horaire.

- ux-agents#12 : depuis que « Ajouter un professeur » crée aussi son compte, un professeur ajouté par erreur (faute de
  frappe, doublon) ne pouvait plus être supprimé, sans explication. Il se supprime maintenant avec son compte tant que
  celui-ci n'a jamais servi ; sinon la fiche dit comment faire.
- ux-agents#13 : un nouveau professeur était proposé aux familles avant d'avoir un seul horaire, et rien ne signalait
  un professeur sans horaire (liste, page des disponibilités, accueil).
"""

import datetime as dt
import functools
import html

from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from administration.tests.test_admin_teachers import teacher_data
from core import timeutils
from core.models import AvailabilityException, OutboundEmail, SecurityEvent, StaffUser, Teacher, WeeklyAvailability
from core.tests.factories import make_booking, make_user, next_weekday

Role = StaffUser.Role


def text(response):
    return html.unescape(response.content.decode())


class MistakenTeacherTests(AdminTestCase):
    def create(self, **overrides):
        data = teacher_data(
            display_name="Zoé Lambert-Dupont", account_email="zoe.lambert@example.fr", **overrides
        )
        response = self.client.post(url("teacher_create"), data)
        teacher = Teacher.objects.get(display_name="Zoé Lambert-Dupont")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        return teacher

    def test_professeur_ajoute_par_erreur_supprime_avec_son_compte(self):
        teacher = self.create()
        invitation = OutboundEmail.objects.get(kind="staff_invitation", to_address="zoe.lambert@example.fr")
        page = text(self.client.get(url("teacher_edit", pk=teacher.pk)))
        self.assertIn("Supprimer ce professeur et son compte…", page)
        self.assertIn(url("teacher_delete", pk=teacher.pk), page)
        confirm = text(self.client.get(url("teacher_delete", pk=teacher.pk)))
        self.assertIn("Supprimer Zoé Lambert-Dupont et son compte ?", confirm)
        self.assertIn("zoe.lambert@example.fr", confirm)
        self.assertTrue(Teacher.objects.filter(pk=teacher.pk).exists())  # la page seule ne supprime rien

        response = self.client.post(url("teacher_delete", pk=teacher.pk))
        self.assertRedirects(response, url("teachers"))
        self.assertFalse(Teacher.objects.filter(pk=teacher.pk).exists())
        self.assertFalse(StaffUser.objects.filter(email="zoe.lambert@example.fr").exists())
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, OutboundEmail.Status.CANCELLED)  # l'invitation ne partira pas
        event = SecurityEvent.objects.get(kind="admin_user_deleted")
        self.assertEqual(event.detail["email"], "zoe.lambert@example.fr")
        self.assertEqual(event.user, self.admin)
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_teacher_deleted").exists())
        self.assertIn(
            "Zoé Lambert-Dupont et son compte sont supprimés ; l'invitation envoyée ne fonctionne plus.",
            messages_of(response),
        )
        # L'adresse est de nouveau libre : le professeur peut être ajouté correctement.
        self.create()

    def test_compte_deja_utilise_jamais_supprime(self):
        teacher = self.create()
        account = StaffUser.objects.get(email="zoe.lambert@example.fr")
        account.set_password("Un-mot-de-passe-choisi-2026")
        account.last_login = timeutils.now()
        account.save()
        page = text(self.client.get(url("teacher_edit", pk=teacher.pk)))
        self.assertNotIn(url("teacher_delete", pk=teacher.pk), page)
        self.assertIn("changez son rôle ou retirez-lui ce professeur associé", page)
        response = self.client.post(url("teacher_delete", pk=teacher.pk))
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        self.assertTrue(StaffUser.objects.filter(pk=account.pk).exists())
        self.assertTrue(Teacher.objects.filter(pk=teacher.pk).exists())
        self.assertTrue(any("changez son rôle" in message for message in messages_of(response)))
        self.assertTrue(any("un compte associé a déjà servi" in message for message in messages_of(response)))

    def test_compte_gestionnaire_jamais_utilise_n_est_pas_dit_deja_utilise(self):
        # Relecture 1 : un compte Gestionnaire (ou Lecteur) relié au professeur et jamais utilisé était dit « déjà
        # servi ». Il n'est jamais supprimé avec le professeur ; le texte dit maintenant la vraie raison.
        teacher = Teacher.objects.create(display_name="Inès O'Brien-Nguyen", discipline="Chant", position=9)
        manager = make_user(role=Role.MANAGER, teacher=teacher)
        manager.set_unusable_password()  # invitation en attente, aucune connexion, aucun téléphone
        manager.save()
        self.assertTrue(manager.is_invited)
        page = text(self.client.get(url("teacher_edit", pk=teacher.pk)))
        self.assertIn("un compte associé n'est pas un compte Professeur", page)
        self.assertNotIn("un compte associé a déjà servi", page)
        self.assertIn("changez son rôle ou retirez-lui ce professeur associé", page)
        response = self.client.post(url("teacher_delete", pk=teacher.pk))
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        message = " ".join(messages_of(response))
        self.assertIn("Vous ne pouvez pas supprimer Inès O'Brien-Nguyen\u00a0: un compte associé n'est pas un compte", message)
        self.assertNotIn("ne peut pas être supprimé", message)  # sans accord : le genre n'est pas connu
        self.assertNotIn("a déjà servi", message)
        self.assertTrue(StaffUser.objects.filter(pk=manager.pk).exists())

    def test_rendez_vous_pris_entre_temps(self):
        teacher = self.create()
        self.client.get(url("teacher_delete", pk=teacher.pk))
        make_booking(teacher, next_weekday(2))
        response = self.client.post(url("teacher_delete", pk=teacher.pk))
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        self.assertTrue(StaffUser.objects.filter(email="zoe.lambert@example.fr").exists())

    def test_autre_compte_associe_qui_a_servi(self):
        teacher = self.create()
        manager = make_user(role=Role.MANAGER, teacher=teacher)
        response = self.client.post(url("teacher_delete", pk=teacher.pk))
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        self.assertTrue(StaffUser.objects.filter(pk=manager.pk).exists())
        self.assertTrue(StaffUser.objects.filter(email="zoe.lambert@example.fr").exists())


class TeacherWithoutScheduleTests(AdminTestCase):
    def test_nouveau_professeur_propose_par_defaut_comme_avant(self):
        # Relecture 1 : la case reste cochée par défaut (comportement d'avant) ; l'aide dit quand la décocher et où
        # se trouve ensuite le bouton qui rouvre la réservation. Libellé et aide sans accord (choix du 1er décembre
        # 2026) : « Réservation ouverte aux familles », « Hors réservation ».
        page = text(self.client.get(url("teacher_create")))
        self.assertRegex(page, r'<input type="checkbox" name="active"[^>]*checked[^>]*>')
        self.assertIn("Réservation ouverte aux familles</span></label>", page)
        self.assertIn("Pour ouvrir la réservation plus tard, décochez-la", page)
        self.assertIn("«\u00a0Hors réservation\u00a0»", page)
        self.assertIn("«\u00a0Remettre dans la réservation\u00a0» en haut de la fiche", page)
        for old in ("Proposé aux familles", "le proposer plus tard", "Cochée, il apparaît", "Retiré de la réservation"):
            self.assertNotIn(old, page)
        self.assertNotIn("Une fois ses horaires ajoutés, un bouton", page)

    def test_case_decochee_pas_encore_propose(self):
        data = teacher_data()
        del data["active"]  # case décochée : le navigateur n'envoie rien
        response = self.client.post(url("teacher_create"), data)
        teacher = Teacher.objects.get(display_name="Claire Durand")
        self.assertFalse(teacher.active)
        self.assertTrue(any("Remettre dans la réservation" in message for message in messages_of(response)))
        public = text(self.client.get(reverse("public:home")))
        self.assertNotIn("<strong>Claire Durand</strong>", public)  # absent de la liste des professeurs

    def test_cocher_la_case_le_propose_tout_de_suite(self):
        self.client.post(url("teacher_create"), teacher_data())
        self.assertTrue(Teacher.objects.get(display_name="Claire Durand").active)

    def test_badge_aucun_horaire_dans_la_liste(self):
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(17)
        )
        page = text(self.client.get(url("teachers")))
        self.assertEqual(page.count(">Aucun horaire<"), 1)  # Bruno Petit seulement
        # « Ajouter des horaires habituels » dans ses « Autres actions » : le formulaire d'ajout de ce professeur.
        weekly_add = functools.partial(reverse, "administration:availability_weekly_add")
        self.assertIn(f'href="{weekly_add(args=[self.other_teacher.pk])}"', page)
        self.assertNotIn(f'href="{weekly_add(args=[self.teacher.pk])}"', page)

    def test_une_ouverture_ponctuelle_a_venir_compte_comme_horaire(self):
        start = timeutils.now() + dt.timedelta(days=3)
        AvailabilityException.objects.create(
            teacher=self.other_teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=2)
        )
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(17)
        )
        self.assertNotIn(">Aucun horaire<", text(self.client.get(url("teachers"))))

    def test_un_horaire_termine_ne_compte_pas(self):
        WeeklyAvailability.objects.create(
            teacher=self.teacher,
            weekday=1,
            start_time=dt.time(14),
            end_time=dt.time(17),
            valid_until=timeutils.local_today() - dt.timedelta(days=1),
        )
        page = text(self.client.get(url("teachers")))
        self.assertEqual(page.count(">Aucun horaire<"), 2)

    def test_page_des_disponibilites_le_signale(self):
        page = text(self.client.get(reverse("administration:availability"), {"prof": self.teacher.pk}))
        self.assertIn("Aucun horaire n'est défini pour Alice Martin", page)
        self.assertIn("Les familles voient pourtant son nom dans la liste des professeurs", page)
        self.assertNotIn("le voient", page)

    def test_proposer_aux_familles_depuis_les_disponibilites(self):
        self.teacher.active = False
        self.teacher.save()
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(17)
        )
        availability = f"{reverse('administration:availability')}?prof={self.teacher.pk}"
        page = text(self.client.get(availability))
        self.assertNotIn("Aucun horaire n'est défini", page)
        self.assertIn("Remettre Alice Martin dans la réservation", page)
        self.assertIn(f'<input type="hidden" name="next" value="{availability}">', page)
        self.assertIn('<input type="hidden" name="active" value="1">', page)
        response = self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"next": availability, "active": "1"})
        self.assertRedirects(response, availability, fetch_redirect_response=False)
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.active)
        self.assertIn("Les familles peuvent de nouveau réserver avec Alice Martin.", messages_of(response))

    def test_double_clic_sur_proposer_ne_defait_pas_l_action(self):
        # Les boutons envoient l'état voulu : un second envoi (double clic, autre onglet) ne retire pas le professeur.
        self.teacher.active = False
        self.teacher.save()
        for _ in range(2):
            self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "1"})
            self.teacher.refresh_from_db()
            self.assertTrue(self.teacher.active)
        page = text(self.client.get(url("teachers")))
        self.assertIn('<input type="hidden" name="active" value="0">', page)  # « Désactiver » pour un professeur proposé
        for _ in range(2):
            self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "0"})
            self.teacher.refresh_from_db()
            self.assertFalse(self.teacher.active)
        # Sans ce champ (ancienne page restée ouverte), le bouton inverse l'état, comme avant.
        self.client.post(url("teacher_toggle", pk=self.teacher.pk))
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.active)

    def test_un_professeur_ne_peut_pas_se_proposer_lui_meme(self):
        professor = make_user(role=Role.PROFESSOR, teacher=self.teacher, all_teachers=False)
        self.teacher.active = False
        self.teacher.save()
        from administration.tests.admin_helpers import login

        login(self.client, professor)
        page = text(self.client.get(reverse("administration:availability")))
        self.assertNotIn("Remettre Alice Martin dans la réservation", page)
        self.assertIn("demandez à un administrateur de remettre Alice Martin dans la réservation", page)

    def test_accueil_compte_les_professeurs_sans_horaire(self):
        """« À traiter » (l'ancien accueil, version 0.7.0-rc2) : une ligne par professeur proposé aux familles sans
        aucun horaire, avec le lien vers le formulaire d'ajout de ses horaires habituels."""
        page = text(self.client.get(url("home")))
        for teacher in (self.teacher, self.other_teacher):
            self.assertIn(f"{teacher.display_name} n'a aucun horaire habituel", page)
            self.assertIn(f'href="{reverse("administration:availability_weekly_add", args=[teacher.pk])}"', page)
