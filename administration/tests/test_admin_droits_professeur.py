"""Droits d'un compte Professeur : mêmes valeurs de départ par les deux boutons, réglage « tous les professeurs »
compréhensible, aide du rôle exacte, menu et textes de l'espace agents justes pour un professeur limité à son agenda.

- ux-agents#3 : « Créer son compte » (fiche d'un professeur sans compte) ouvrait le formulaire Comptes avec les
  valeurs du modèle (tous les agendas, aucune coordonnée), à l'opposé de « Ajouter un professeur » (son agenda
  seulement, coordonnées de ses rendez-vous).
- ux-agents#7 : le libellé « Tous les professeurs » ne disait pas ce qui était accordé ; l'aide mêlait quatre cas.
- bugs-fonctionnels#12 : l'aide du rôle disait « Professeur : gère son agenda et voit les autres en lecture seule ».
- ux-agents#11 : « Mes notifications » disparaissait du menu sur Disponibilités et Rapports ; la note du menu et
  l'agenda parlaient des agendas des collègues à un professeur qui ne voit que le sien.
"""

import html
import re
from urllib.parse import urlencode

from django.urls import reverse

from administration import forms_admin
from administration.forms_admin import AccountForm
from administration.tests.admin_helpers import AdminTestCase, login, url
from core.models import Profile, StaffUser
from core.tests.factories import make_user, with_profile

Role = StaffUser.Role
NBSP = chr(0xA0)


def text(response):
    return html.unescape(response.content.decode())


def checked_value(page, name):
    """Valeur cochée d'un groupe de boutons radio, ou de la case `name` (« on » / « off »)."""
    for tag in re.findall(rf"<input[^>]*name=\"{name}\"[^>]*>", page):
        if "checked" in tag:
            value = re.search(r'value="([^"]*)"', tag)
            return value.group(1) if value and "radio" in tag else "on"
    return "off"


def selected_contacts(page):
    """Coordonnées des familles du profil choisi dans la liste « Profil » (version 1.2.0 : réglées par profil)."""
    select = re.search(r'<select name="profile".*?</select>', page, re.S).group(0)
    chosen = re.search(r'<option value="(\d+)"[^>]*selected', select)
    return Profile.objects.get(pk=chosen.group(1)).contacts_scope


class CreateFromTeacherTests(AdminTestCase):
    def new_account_url(self):
        query = urlencode({"role": Role.PROFESSOR, "teacher": self.teacher.pk, "nom": self.teacher.display_name})
        return f"{url('user_create')}?{query}"

    def test_le_bouton_de_la_fiche_mene_aux_droits_de_ajouter_un_professeur(self):
        page = text(self.client.get(url("teacher_edit", pk=self.teacher.pk)))
        self.assertIn(html.unescape(self.new_account_url()), page)
        page = text(self.client.get(self.new_account_url()))
        self.assertEqual(checked_value(page, "all_teachers"), "")  # « Ces agendas seulement »
        self.assertEqual(selected_contacts(page), "own")
        # Mêmes valeurs que le formulaire « Ajouter un professeur ».
        create_page = text(self.client.get(url("teacher_create")))
        self.assertEqual(checked_value(create_page, "account_all_teachers"), "off")
        self.assertEqual(checked_value(create_page, "account_contacts"), "own")

    def test_le_compte_cree_par_ce_chemin_a_les_memes_droits(self):
        response = self.client.post(
            self.new_account_url(),
            with_profile(
                {
                    "email": "alice.martin@example.fr",
                    "full_name": "Alice Martin",
                    "role": Role.PROFESSOR,
                    "teacher": self.teacher.pk,
                    "contacts_scope": "own",  # valeurs que la page a cochées
                }
            ),
        )
        self.assertEqual(response.status_code, 302)
        account = StaffUser.objects.get(email="alice.martin@example.fr")
        self.assertFalse(account.all_teachers)
        self.assertEqual(account.contacts_scope, StaffUser.ContactsScope.OWN)

    def test_les_autres_roles_gardent_leurs_valeurs_de_depart(self):
        for role in (Role.READER, Role.MANAGER):
            with self.subTest(role=role):
                page = text(self.client.get(f"{url('user_create')}?role={role}"))
                self.assertEqual(checked_value(page, "all_teachers"), "on")
                self.assertEqual(selected_contacts(page), "none")
        page = text(self.client.get(url("user_create")))
        self.assertEqual(checked_value(page, "all_teachers"), "on")
        self.assertIn("data-new-account", page)  # le script règle les valeurs selon le rôle choisi

    def test_l_administrateur_peut_toujours_ouvrir_tous_les_agendas(self):
        response = self.client.post(
            self.new_account_url(),
            with_profile(
                {
                    "email": "alice.martin@example.fr",
                    "full_name": "Alice Martin",
                    "role": Role.PROFESSOR,
                    "teacher": self.teacher.pk,
                    "contacts_scope": "none",
                    "all_teachers": "on",
                }
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(StaffUser.objects.get(email="alice.martin@example.fr").all_teachers)


class AllTeachersWordingTests(AdminTestCase):
    def test_libelle_selon_le_role(self):
        # « Tous les agendas » · « Ces agendas seulement » (nom 24) ; le titre du choix dit ce qu'il accorde au rôle.
        professor = make_user(role=Role.PROFESSOR, teacher=self.teacher, all_teachers=False)
        cases = (
            (self.agent, "Agendas qu'il peut consulter"),
            (make_user(role=Role.MANAGER), "Agendas qu'il peut gérer"),
            (professor, "Agendas de ses collègues qu'il peut consulter (sans les gérer)"),
        )
        for account, label in cases:
            with self.subTest(role=account.role):
                page = text(self.client.get(url("user_edit", pk=account.pk)))
                group = page[page.index('<fieldset class="field choice-group" id="id_all_teachers"') :]
                group = group[: group.index("</fieldset>")]
                self.assertIn(f"<legend>{label}</legend>", group)
                self.assertIn('<input type="radio" name="all_teachers" value="on"', group)
                self.assertIn('<input type="radio" name="all_teachers" value=""', group)
                self.assertIn("<span>Tous les agendas</span>", group)
                self.assertIn("<span>Ces agendas seulement</span>", group)
                self.assertNotIn("Tous les professeurs", page)
                self.assertNotIn("Professeurs concernés", page)

    def test_le_script_recoit_les_libelles_de_chaque_role(self):
        page = text(self.client.get(url("user_create")))
        for role, label in forms_admin.ALL_TEACHERS_LABELS.items():
            with self.subTest(role=role):
                self.assertIn(f'data-label-{role}="{label}"', page)

    def test_une_phrase_d_aide_par_role_reliee_a_la_case(self):
        page = text(self.client.get(url("user_create")))
        self.assertIn('aria-describedby="aide-all_teachers"', page)
        help_block = page[page.index('id="aide-all_teachers"') :]
        help_block = help_block[: help_block.index("</div>")]
        for role in (Role.READER, Role.MANAGER, Role.PROFESSOR):
            self.assertIn(f'data-visible-for="{role}"', help_block)
        self.assertIn(
            f"Professeur{NBSP}: il voit toujours son agenda. «{NBSP}Ces agendas seulement{NBSP}» (conseillé)", help_block
        )
        self.assertIn("donc les noms de leurs élèves", help_block)

    def test_agendas_choisis_masquables_avec_tous_les_agendas(self):
        page = text(self.client.get(url("user_create")))
        block = page[page.index("<div data-hidden-when-all-agendas>") :]
        self.assertLess(block.index('id="id_perimeter"'), block.index("</fieldset>"))

    def test_son_propre_agenda_n_est_pas_garde_dans_professeurs_concernes(self):
        professor = make_user(role=Role.PROFESSOR, teacher=self.teacher, all_teachers=False)
        form = AccountForm(
            with_profile(
                {
                    "email": professor.email,
                    "full_name": professor.full_name,
                    "role": Role.PROFESSOR,
                    "teacher": self.teacher.pk,
                    "contacts_scope": "own",
                    "perimeter": [self.teacher.pk, self.other_teacher.pk],
                }
            ),
            instance=professor,
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual([t.pk for t in form.cleaned_data["perimeter"]], [self.other_teacher.pk])

    def test_erreur_du_perimetre_cite_le_nouveau_libelle(self):
        response = self.client.post(
            url("user_edit", pk=self.agent.pk),
            with_profile({"email": self.agent.email, "full_name": "Agent", "role": Role.READER, "contacts_scope": "none"}),
        )
        self.assertContains(response, f"Cochez au moins un agenda, ou choisissez «{NBSP}Tous les agendas{NBSP}».")


class RoleHelpTests(AdminTestCase):
    def test_aide_du_profil_exacte(self):
        # Version 1.2.0 : le rôle est remplacé par le profil ; le détail de chaque profil est sur la page Profils.
        page = text(self.client.get(url("user_create")))
        self.assertIn(html.unescape(forms_admin.PROFILE_MORE_HELP), page)
        self.assertIn("page Profils", page)
        self.assertNotIn("consulte seulement", page)


class ProfessorMenuTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.professor = make_user(role=Role.PROFESSOR, teacher=self.teacher, all_teachers=False, contacts="own")
        login(self.client, self.professor)

    def test_mes_notifications_sur_toutes_les_pages(self):
        for name in ("staff:agenda", "staff:bookings", "administration:availability", "reports:home"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'href="{reverse("staff:notifications")}"')
                self.assertContains(response, "Mes notifications</a>")

    def test_lien_surligne_sur_sa_page(self):
        response = self.client.get(reverse("staff:notifications"))
        self.assertContains(
            response, f'<a href="{reverse("staff:notifications")}" class="active" aria-current="page">'
        )

    def test_note_du_menu_pour_un_professeur_limite_a_son_agenda(self):
        page = text(self.client.get(reverse("staff:agenda")))
        self.assertIn("Vous voyez et gérez votre agenda.", page)
        self.assertNotIn("lecture seule", page)

    def test_note_du_menu_pour_un_professeur_qui_voit_ses_collegues(self):
        self.professor.all_teachers = True
        self.professor.save(update_fields=["all_teachers"])
        page = text(self.client.get(reverse("staff:agenda")))
        # Version 0.7.0-rc3 : saisie d'un rendez-vous sur un créneau libre d'un collègue.
        self.assertIn(
            "Vous gérez votre agenda. Dans ceux de vos collègues, vous pouvez consulter et enregistrer un rendez-vous "
            "sur un créneau libre.",
            page,
        )

    def test_agenda_sans_choix_inutile(self):
        page = text(self.client.get(reverse("staff:agenda")))
        self.assertNotIn('<option value="">Tous les professeurs</option>', page)
        # Audit du 27 novembre 2026 : un seul agenda visible, la liste « Professeur » n'a rien à proposer ; elle n'est
        # plus affichée, le formulaire garde ce professeur.
        self.assertNotIn('id="id_prof"', page)
        self.assertIn(f'<input type="hidden" name="prof" value="{self.teacher.pk}">', page)
        self.assertNotIn("choisissez un autre professeur", page)
        page = text(self.client.get(reverse("staff:bookings")))
        self.assertNotIn('<option value="">Tous les professeurs</option>', page)

    def test_agenda_avec_plusieurs_professeurs_garde_le_choix(self):
        self.professor.all_teachers = True
        self.professor.save(update_fields=["all_teachers"])
        page = text(self.client.get(reverse("staff:agenda")))
        self.assertIn('<option value="">Tous les professeurs</option>', page)
        self.assertIn("choisissez un autre professeur", page)
