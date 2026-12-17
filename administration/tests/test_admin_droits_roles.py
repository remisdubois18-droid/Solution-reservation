"""Page « Droits de chaque rôle » (version 1.0.0) et tableau du guide de l'administrateur.

- la page est réservée aux administrateurs, et liée depuis « Comptes », la fiche d'un compte et « Que voulez-vous
  faire ? » ;
- chaque ligne du tableau (administration/roles.py) est aussi dans le guide de l'administrateur ;
- ce que dit le tableau correspond aux règles appliquées (core/permissions.py et les contrôles des pages) : un
  agent de chaque rôle est essayé sur les points principaux.
"""

import html
import re

from django.conf import settings
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.tests.ldap_helpers import ldap_settings
from administration import roles
from administration.tests.admin_helpers import AdminTestCase, login, url
from administration.tests.test_admin_oidc import SETTINGS as OIDC_SETTINGS
from core import permissions
from core.models import StaffUser, Teacher
from core.services import categories
from core.tests.factories import make_user

Role, Scope = StaffUser.Role, StaffUser.ContactsScope
GUIDE = settings.BASE_DIR / "docs" / "utilisateur" / "guide-administrateur.md"


class RolesPageTests(AdminTestCase):
    def test_page_et_contenu(self):
        response = self.client.get(url("roles"))
        self.assertEqual(response.status_code, 200)
        page = html.unescape(response.content.decode())
        for name in roles.ROLES:
            self.assertIn(f'<th scope="col">{name}</th>', page)
        for section in roles.SECTIONS:
            self.assertIn(section.title, page)
            for row in section.rows:
                self.assertIn(row.action, page)
        self.assertIn('<col class="roles-col-action">', page)  # mêmes largeurs de colonnes dans tous les tableaux

    def safeguards(self):
        page = html.unescape(re.sub(r"<[^>]+>", " ", self.client.get(url("roles")).content.decode()))
        return " ".join(page.split())

    @override_settings(RESCO_LDAP_URI="", RESCO_OIDC_ISSUER="")
    def test_garde_fous_sans_annuaire_ni_microsoft(self):
        text = self.safeguards()
        self.assertIn("Il reste toujours au moins un administrateur actif.", text)
        self.assertNotIn("annuaire", text.lower())
        self.assertNotIn("Microsoft", text)

    def test_garde_fous_avec_l_annuaire(self):
        with ldap_settings(), override_settings(RESCO_OIDC_ISSUER=""):
            text = self.safeguards()
        self.assertIn(
            "et au moins un administrateur en compte local : c'est le compte de secours si l'annuaire ne répond "
            "plus. Un administrateur peut aussi se connecter par l'annuaire.",
            text,
        )
        self.assertNotIn("Microsoft", text)

    def test_garde_fous_avec_l_annuaire_et_microsoft(self):
        with ldap_settings(), override_settings(**OIDC_SETTINGS):
            text = self.safeguards()
        self.assertIn("compte de secours si l'annuaire ou Microsoft ne répond plus", text)
        self.assertIn("se connecter par l'annuaire ou son compte Microsoft.", text)

    def test_liens_vers_la_page(self):
        link = f'href="{url("roles")}"'
        for page in (url("users"), url("user_create"), url("user_edit", pk=self.agent.pk), url("tasks")):
            with self.subTest(page=page):
                self.assertContains(self.client.get(page), link)

    def test_reservee_aux_administrateurs(self):
        for role in (Role.MANAGER, Role.PROFESSOR, Role.READER):
            with self.subTest(role=role):
                agent = make_user(role=role, teacher=self.teacher if role == Role.PROFESSOR else None)
                login(self.client, agent)
                self.assertEqual(self.client.get(url("roles")).status_code, 403)


class GuideTests(TestCase):
    def test_chaque_ligne_est_dans_le_guide(self):
        guide = GUIDE.read_text(encoding="utf-8")
        self.assertIn("### 2.2 bis Qui peut faire quoi ?", guide)
        for section in roles.SECTIONS:
            for row in section.rows:
                with self.subTest(action=row.action):
                    line = " | ".join((row.action, *row.cells)).replace("\u00a0", " ")
                    self.assertIn(f"| {line} |", guide)


class TableMatchesRulesTests(TestCase):
    """Le tableau décrit les règles ; ces essais vérifient qu'il dit vrai."""

    def setUp(self):
        self.own = Teacher.objects.create(display_name="Son agenda", position=1)
        self.chosen = Teacher.objects.create(display_name="Agenda choisi", position=2)
        self.other = Teacher.objects.create(display_name="Autre agenda", position=3)
        self.admin = make_user(role=Role.ADMIN, contacts="all")
        self.manager = make_user(role=Role.MANAGER, all_teachers=False)
        self.manager.perimeter.set([self.chosen])
        self.professor = make_user(role=Role.PROFESSOR, teacher=self.own, all_teachers=False)
        self.professor.perimeter.set([self.chosen])
        self.reader = make_user(role=Role.READER, all_teachers=False)
        self.reader.perimeter.set([self.chosen])
        self.everyone = {self.own.pk, self.chosen.pk, self.other.pk}

    def test_agendas_vus_et_geres(self):
        # Administrateur : tous ; gestionnaire : gère ce qu'il voit ; professeur : voit aussi les agendas choisis
        # mais ne gère que le sien ; lecteur : voit, ne gère rien.
        expected = {
            self.admin: (self.everyone, self.everyone),
            self.manager: ({self.chosen.pk}, {self.chosen.pk}),
            self.professor: ({self.own.pk, self.chosen.pk}, {self.own.pk}),
            self.reader: ({self.chosen.pk}, set()),
        }
        for user, (seen, managed) in expected.items():
            with self.subTest(role=user.role):
                self.assertEqual(permissions.visible_teacher_ids(user), seen)
                self.assertEqual(permissions.managed_teacher_ids(user), managed)

    def test_statistiques_et_export(self):
        for user, builder in ((self.admin, True), (self.manager, True), (self.professor, False), (self.reader, False)):
            with self.subTest(role=user.role):
                self.assertTrue(permissions.can_view_reports(user))
                self.assertEqual(permissions.can_build_reports(user), builder)

    def test_categories_communes(self):
        for user, allowed in ((self.admin, True), (self.manager, False), (self.professor, False), (self.reader, False)):
            with self.subTest(role=user.role):
                self.assertEqual(categories.can_create_common(user), allowed)

    def test_textes_du_site(self):
        self.assertFalse(permissions.can_edit_texts(self.admin))  # case non cochée
        self.admin.can_edit_texts = True
        self.assertTrue(permissions.can_edit_texts(self.admin))

    def test_annulation_en_masse(self):
        for user, allowed in ((self.admin, True), (self.manager, True), (self.professor, False), (self.reader, False)):
            with self.subTest(role=user.role):
                response = login(Client(), user).get(reverse("staff:bulk_search"))
                self.assertEqual(response.status_code != 403, allowed)

    def test_ligne_du_tableau_coherente(self):
        rows = {row.action: row for section in roles.SECTIONS for row in section.rows}
        self.assertEqual(rows["Annuler plusieurs rendez-vous en une fois (annulation en masse)"].professor, roles.NO)
        self.assertEqual(rows["Modifier, déplacer, annuler un rendez-vous, noter la présence"].reader, roles.NO)
        self.assertEqual(rows["Ajouter un rendez-vous sur un créneau libre"].reader, roles.SEEN)

