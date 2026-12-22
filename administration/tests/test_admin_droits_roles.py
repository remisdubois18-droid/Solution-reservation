"""Page « Profils » (version 1.2.0, avant : « Droits de chaque rôle ») et partie du guide de l'administrateur.

- la page est réservée aux administrateurs, et liée depuis « Comptes », la fiche d'un compte et « Que voulez-vous
  faire ? » ;
- chaque phrase de la page (administration/roles.py) est aussi dans le guide de l'administrateur ;
- ce que dit la page correspond aux règles appliquées (core/permissions.py et les contrôles des pages) : un agent de
  chaque profil de départ est essayé sur les points principaux (les quatre profils redonnent les quatre rôles des
  versions précédentes). Les profils modifiés : administration/tests/test_admin_profils.py.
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
from core.models import DEFAULT_PROFILES, Profile, StaffUser, Teacher
from core.services import categories
from core.tests.factories import make_user

Role, Scope = StaffUser.Role, StaffUser.ContactsScope


def label_of(field, profile):
    return roles.ELEMENTS_BY_FIELD[field].label(getattr(profile, field))


GUIDE = settings.BASE_DIR / "docs" / "utilisateur" / "guide-administrateur.md"


class RolesPageTests(AdminTestCase):
    def test_page_et_contenu(self):
        response = self.client.get(url("roles"))
        self.assertEqual(response.status_code, 200)
        page = html.unescape(response.content.decode())
        for name in ("Administrateur", "Gestionnaire", "Professeur", "Lecteur"):
            self.assertIn(f'<th scope="col">{name}</th>', page)
        for element in roles.ELEMENTS:
            self.assertIn(f'<th scope="row">{element.title}</th>', page)
            for _value, short, text in element.meanings:
                self.assertIn(f"<strong>{short}</strong>\u00a0: {text}", page.replace("&nbsp;", "\u00a0"))
        for text in roles.ALWAYS:
            self.assertIn(text, page)
        self.assertIn('<col class="roles-col-action">', page)  # mêmes largeurs de colonnes dans tous les tableaux

    def test_regions_nommees_et_actions_assez_grandes(self):
        """Audit du 21/12/2026 (COD-02, e2e/run.cjs avec axe-core) : la section et le cadre du tableau portaient le même
        nom (landmark-unique) ; les liens Modifier, Copier, Voir comme ne faisaient que 17 px de haut (target-size)."""
        page = self.client.get(url("roles")).content.decode()
        names = re.findall(r'role="region" aria-labelledby="([^"]+)"', page) + re.findall(
            r'<section class="[^"]*table-panel[^"]*" aria-labelledby="([^"]+)"', page
        )
        self.assertEqual(len(names), 2)
        self.assertEqual(len(set(names)), 2, names)
        self.assertIn('<caption class="sr-only" id="profiles-table-caption">', page)
        self.assertIn('<td class="roles-actions">', page)
        css = (settings.BASE_DIR / "administration" / "static" / "administration" / "admin.css").read_text()
        rule = re.search(r"\.admin-page main \.roles-actions a,[^{]*\{([^}]*)\}", css)
        self.assertIsNotNone(rule)
        self.assertIn("min-height:24px", rule.group(1))

    def test_cadre_du_tableau_nomme_autrement_que_la_section(self):
        """Audit ACC-05 : la section et le cadre défilant portaient le même nom (deux régions « Qui peut faire quoi ? »)."""
        page = self.client.get(url("roles")).content.decode()
        frame = re.search(r'<div class="table-scroll"[^>]*>', page).group(0)
        self.assertIn('tabindex="0"', frame)
        self.assertIn('role="region"', frame)
        self.assertNotIn('aria-labelledby="profiles-title"', frame)
        self.assertIn('aria-labelledby="profiles-table-caption"', frame)

    def test_ancienne_adresse_redirigee(self):
        self.assertRedirects(self.client.get("/gestion/administration/comptes/droits-des-roles"), url("roles"))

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
        # Version 1.4.0 : la page se lit avec « Comptes des agents » (gestionnaire : administration/tests/
        # test_profils_cinq.py) ; professeur et lecteur ne l'ont pas.
        for role in (Role.PROFESSOR, Role.READER):
            with self.subTest(role=role):
                agent = make_user(role=role, teacher=self.teacher if role == Role.PROFESSOR else None)
                login(self.client, agent)
                self.assertEqual(self.client.get(url("roles")).status_code, 403)


class GuideTests(TestCase):
    def test_chaque_ligne_est_dans_le_guide(self):
        guide = GUIDE.read_text(encoding="utf-8")
        self.assertIn("### 2.2 bis Qui peut faire quoi ?", guide)
        for element in roles.ELEMENTS:
            self.assertIn(f"**{element.title}**", guide)
            for _value, short, text in element.meanings:
                with self.subTest(element=element.title, choice=short):
                    self.assertIn(f"- {short} : {text}".replace("\u00a0", " "), guide)
        for text in roles.ALWAYS:
            self.assertIn(f"- {text}".replace("\u00a0", " "), guide)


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
        defaults = {profile.code: profile for profile in Profile.objects.filter(code__in=DEFAULT_PROFILES)}
        label = roles.ELEMENTS_BY_FIELD
        self.assertEqual(label["bulk_cancel"].label(defaults["professor"].bulk_cancel), "Non")
        self.assertEqual(label["bookings"].label(defaults["reader"].bookings), "Lecture")
        self.assertEqual(label["agendas"].label(defaults["professor"].agendas), "Le sien")
        self.assertEqual(label["reports"].label(defaults["manager"].reports), "Modification")

    def test_chaque_valeur_possible_a_un_libelle(self):
        """Audit DES-03 : la page Profils affichait « none » (valeur brute) pour les disponibilités du DPO. Chaque
        valeur que la base peut contenir pour un réglage doit avoir son libellé court."""
        for element in roles.ELEMENTS:
            field = Profile._meta.get_field(element.field)
            values = [value for value, _label in field.choices] if field.choices else [True, False]
            known = {value for value, _short, _text in element.meanings}
            for value in values:
                with self.subTest(element=element.field, value=value):
                    self.assertIn(value, known)
                    self.assertNotEqual(element.label(value), value)
        dpo = Profile.objects.get(code="dpo")
        self.assertEqual(label_of("availability", dpo), "Aucun accès")

    def test_page_profils_sans_valeur_brute(self):
        admin = make_user(role=Role.ADMIN, contacts="all")
        page = html.unescape(login(Client(), admin).get(url("roles")).content.decode())
        cells = re.findall(r"<td[^>]*>(.*?)</td>", page, re.S)
        self.assertTrue(cells)
        for raw in ("none", "read", "write", "seen", "own", "True", "False"):
            self.assertNotIn(raw, [re.sub(r"<[^>]+>", "", cell).strip() for cell in cells])
