"""Catégories de l'agenda, couleur propre d'un élément et rappels (version 0.6.0).

Services (core/services/categories.py), droits par rôle, pages (staff/categories.py), agenda (classes, légende, nom lu,
feuille des teintes), « Personnaliser mon agenda », formulaires d'ajout (créneau personnel, ouverture), rappels
(liste JSON), déplacement d'un rendez-vous vers un autre professeur, et la phrase des créneaux prioritaires vue par les
familles. Heure figée là où elle compte.
"""

import datetime as dt
import json
import re
from unittest import mock

from django.template.loader import render_to_string
from django.test import Client

from core import timeutils
from core.models import (
    AgendaCategory,
    AgendaCategoryColor,
    AgendaReminder,
    AvailabilityException,
    Booking,
    OutboundEmail,
    PersonalSlot,
    SecurityEvent,
)
from core.services import booking as booking_service
from core.services import categories, personal
from core.services.booking import Actor
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far
from staff.tests.test_create import CreateTestCase

NOW = timeutils.aware(dt.date(2035, 3, 1), dt.time(10, 0))  # jeudi 1er mars 2035, avant la semaine lointaine


def frozen(moment=NOW):
    return mock.patch.object(timeutils, "now", return_value=moment)


class CategoryTestCase(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.common = AgendaCategory.objects.create(name="Concert", color="#7a1f5c")
        self.alice_cat = AgendaCategory.objects.create(name="Réunion", color="#2c6e49", teacher=self.alice)
        self.bruno_cat = AgendaCategory.objects.create(name="Examen blanc", color="#f0c808", teacher=self.bruno)

    def personal_slot(self, teacher=None, start=None, **extra):
        start = start or far(1, 10)
        return PersonalSlot.objects.create(
            teacher=teacher or self.alice, starts_at=start, ends_at=start + dt.timedelta(hours=1), title="Rendez-vous",
            **extra,
        )

    def agenda(self, user, **query):
        self.login(user)
        query.setdefault("semaine", FAR_MONDAY.isoformat())
        query.setdefault("prof", self.alice.pk)
        return self.client.get(self.url("staff:agenda", **query))


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------


class ServiceTests(CategoryTestCase):
    def test_categorie_commune_reservee_a_l_administrateur(self):
        with self.assertRaises(categories.CategoryError):
            categories.create(name="Atelier", color="#123456", teacher_id=None, user=self.manager)
        category = categories.create(name="Atelier", color="#123456", teacher_id=None, user=self.admin)
        self.assertIsNone(category.teacher_id)

    def test_categorie_d_un_agenda_reservee_a_ceux_qui_le_gerent(self):
        # Lecteur, professeur d'un autre agenda : refusés. Carla gère aussi l'agenda d'Alice : acceptée.
        for user in (self.reader, self.prof_bruno):
            with self.assertRaises(categories.CategoryError):
                categories.create(name="Atelier", color="#123456", teacher_id=self.alice.pk, user=user)
        category = categories.create(name="Atelier", color="#ABCDEF", teacher_id=self.alice.pk, user=self.prof_carla)
        self.assertEqual(category.color, "#abcdef")

    def test_noms_refuses(self):
        for name in ("Libre", "personnel", "", "x" * 41, "réunion", "Concert"):
            with self.subTest(name=name), self.assertRaises(categories.CategoryError):
                categories.create(name=name, color="#123456", teacher_id=self.alice.pk, user=self.admin)
        # Même nom dans l'agenda d'un autre professeur : accepté.
        categories.create(name="Réunion", color="#123456", teacher_id=self.bruno.pk, user=self.admin)

    def test_couleur_illisible_refusee(self):
        for color in ("", "rouge", "#12345", "#1234567", "url(x)"):
            with self.subTest(color=color), self.assertRaises(categories.CategoryError):
                categories.create(name="Atelier", color=color, teacher_id=self.alice.pk, user=self.admin)

    def test_suppression_les_elements_reprennent_leur_categorie_de_base(self):
        booking = self.booking(category=self.alice_cat, color="#112233")
        slot = self.personal_slot(category=self.alice_cat)
        opening = AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(2, 9), ends_at=far(2, 12), category=self.alice_cat
        )
        count = categories.delete(self.alice_cat, user=self.prof_alice)
        self.assertEqual(count, 3)
        for item in (booking, slot, opening):
            item.refresh_from_db()
            self.assertIsNone(item.category_id)
        booking.refresh_from_db()
        self.assertEqual(booking.color, "#112233")  # la couleur propre de l'élément reste
        self.assertEqual(Booking.objects.count(), 1)

    def test_suppression_refusee_hors_droits(self):
        with self.assertRaises(categories.CategoryError):
            categories.delete(self.common, user=self.manager)
        with self.assertRaises(categories.CategoryError):
            categories.delete(self.alice_cat, user=self.prof_bruno)
        self.assertTrue(AgendaCategory.objects.filter(pk=self.alice_cat.pk).exists())

    def test_categorie_d_un_autre_agenda_refusee_pour_un_element(self):
        booking = self.booking()
        with self.assertRaises(categories.CategoryError):
            booking_service.set_agenda_look(booking_id=booking.pk, category_id=self.bruno_cat.pk, color="")
        booking_service.set_agenda_look(booking_id=booking.pk, category_id=self.common.pk, color="#ABCDEF")
        booking.refresh_from_db()
        self.assertEqual((booking.category_id, booking.color), (self.common.pk, "#abcdef"))

    def test_categorie_du_rendez_vous_ne_touche_ni_version_ni_historique_ni_e_mail(self):
        booking = self.booking()
        before = (booking.version, booking.events.count(), OutboundEmail.objects.count())
        _booking, fields = booking_service.set_agenda_look(
            booking_id=booking.pk, category_id=self.alice_cat.pk, color="#000000"
        )
        self.assertEqual(fields, ["category", "color"])
        booking.refresh_from_db()
        self.assertEqual((booking.version, booking.events.count(), OutboundEmail.objects.count()), before)

    def test_creneau_personnel_categorie_revérifiee(self):
        values = personal.SlotValues(
            starts_at=far(1, 10), ends_at=far(1, 11), title="Réunion", category_id=self.bruno_cat.pk
        )
        with self.assertRaises(personal.PersonalSlotError):
            personal.add(self.alice.pk, values, user=self.prof_alice)
        self.assertFalse(PersonalSlot.objects.exists())

    def test_deplacement_vers_un_autre_professeur(self):
        """Une catégorie propre à l'agenda d'Alice ne suit pas le rendez-vous chez Bruno ; une commune, si."""
        with frozen(timeutils.aware(dt.date(2035, 3, 5), dt.time(8, 0))):
            moved = self.booking(starts_at=far(1, 10), category=self.alice_cat, color="#123456")
            kept = self.booking(starts_at=far(1, 11), category=self.common)
            actor = Actor.staff(self.admin)
            for booking, hour in ((moved, 10), (kept, 11)):
                booking_service.move_booking(
                    booking_id=booking.pk,
                    new_starts_at=far(1, hour),
                    expected_version=booking.version,
                    actor=actor,
                    new_teacher_id=self.bruno.pk,
                )
        moved.refresh_from_db()
        kept.refresh_from_db()
        self.assertEqual((moved.teacher_id, moved.category_id, moved.color), (self.bruno.pk, None, "#123456"))
        self.assertEqual(kept.category_id, self.common.pk)


# ---------------------------------------------------------------------------
# Pages de gestion des catégories
# ---------------------------------------------------------------------------


class CategoryPagesTests(CategoryTestCase):
    def test_lecteur_refuse(self):
        self.login(self.reader)
        for name, args in (("staff:category_list", ()), ("staff:category_add", ())):
            response = self.client.get(self.url(name, *args))
            self.assertEqual(response.status_code, 403)
        response = self.client.post(self.url("staff:category_add"), {"name": "X", "color": "#123456", "owner": "commune"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(AgendaCategory.objects.count(), 3)
        self.assertTrue(SecurityEvent.objects.filter(kind="staff_action_refused").exists())

    def test_liste_du_professeur(self):
        self.login(self.prof_alice)
        page = self.html(self.client.get(self.url("staff:category_list")))
        self.assertIn("Réunion", page)
        self.assertIn("Concert", page)
        self.assertNotIn("Examen blanc", page)  # agenda qu'il ne gère pas
        # La catégorie commune n'est pas modifiable par lui ; la sienne, si.
        self.assertNotIn(self.url("staff:category_edit", self.common.pk), page)
        self.assertIn(self.url("staff:category_edit", self.alice_cat.pk), page)
        self.assertIn("Libre", page)
        self.assertIn("Personnel", page)

    def test_ajout_par_le_professeur_et_choix_proposes(self):
        self.login(self.prof_alice)
        page = self.html(self.client.get(self.url("staff:category_add")))
        self.assertNotIn("Commune à tous les agendas", page)
        response = self.client.post(
            self.url("staff:category_add"), {"name": " Cours   collectif ", "color": "#334455", "owner": self.alice.pk}
        )
        self.assertEqual(response.status_code, 302)
        category = AgendaCategory.objects.get(name="Cours collectif")
        self.assertEqual(category.teacher_id, self.alice.pk)
        # Forgé : commune, ou agenda d'un autre : refusé par le formulaire.
        for owner in ("commune", str(self.bruno.pk)):
            response = self.client.post(self.url("staff:category_add"), {"name": "Autre", "color": "#334455", "owner": owner})
            self.assertEqual(response.status_code, 200)
        self.assertFalse(AgendaCategory.objects.filter(name="Autre").exists())
        event = SecurityEvent.objects.get(kind="staff_category_added")
        self.assertNotIn("Cours", json.dumps(event.detail))  # le nom (texte libre) n'est pas au journal

    def test_administrateur_cree_une_categorie_commune(self):
        self.login(self.admin)
        response = self.client.post(
            self.url("staff:category_add"), {"name": "Audition", "color": "#334455", "owner": "commune"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(AgendaCategory.objects.get(name="Audition").teacher_id)

    def test_modification_et_droits(self):
        self.login(self.prof_alice)
        response = self.client.get(self.url("staff:category_edit", self.common.pk))
        self.assertEqual(response.status_code, 403)
        response = self.client.post(self.url("staff:category_edit", self.common.pk), {"name": "X", "color": "#000000"})
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            self.url("staff:category_edit", self.alice_cat.pk), {"name": "Conseil", "color": "#000000"}
        )
        self.assertEqual(response.status_code, 302)
        self.alice_cat.refresh_from_db()
        self.assertEqual((self.alice_cat.name, self.alice_cat.color), ("Conseil", "#000000"))
        self.common.refresh_from_db()
        self.assertEqual(self.common.name, "Concert")

    def test_categorie_d_un_agenda_invisible_introuvable(self):
        self.login(self.manager_alice)  # ne voit que l'agenda d'Alice
        self.assertEqual(self.client.get(self.url("staff:category_edit", self.bruno_cat.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url("staff:category_delete", self.bruno_cat.pk)).status_code, 404)
        # Chaque tentative est notée au journal, comme pour un élément de l'agenda.
        refused = SecurityEvent.objects.filter(kind="staff_action_refused").order_by("pk")
        self.assertEqual([event.detail.get("category") for event in refused], [self.bruno_cat.pk] * 2)
        # Une catégorie qui n'existe pas : 404 sans rien noter.
        self.assertEqual(self.client.get(self.url("staff:category_edit", 999999)).status_code, 404)
        self.assertEqual(refused.count(), 2)

    def test_suppression_avec_confirmation(self):
        self.booking(category=self.alice_cat)
        self.login(self.prof_carla)
        page = self.html(self.client.get(self.url("staff:category_delete", self.alice_cat.pk)))
        self.assertIn("reprend sa catégorie de base", page)
        self.assertTrue(AgendaCategory.objects.filter(pk=self.alice_cat.pk).exists())  # GET ne supprime rien
        response = self.client.post(self.url("staff:category_delete", self.alice_cat.pk))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AgendaCategory.objects.filter(pk=self.alice_cat.pk).exists())
        self.assertEqual(Booking.objects.get().category_id, None)
        event = SecurityEvent.objects.get(kind="staff_category_deleted")
        self.assertEqual(event.detail["items_back_to_base"], 1)

    def test_jeton_csrf_exige(self):
        client = Client(enforce_csrf_checks=True)
        self.login(self.admin, client)
        response = client.post(self.url("staff:category_delete", self.common.pk))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(AgendaCategory.objects.filter(pk=self.common.pk).exists())


# ---------------------------------------------------------------------------
# « Catégorie, couleur et rappel » d'un élément
# ---------------------------------------------------------------------------


class ItemLookTests(CategoryTestCase):
    def look_url(self, slug, pk):
        return self.url("staff:item_look", slug, pk)

    def test_droits_par_role(self):
        booking = self.booking()
        url = self.look_url("rendez-vous", booking.pk)
        expected = {
            self.admin: 200,
            self.manager: 200,
            self.manager_alice: 200,
            self.prof_alice: 200,
            self.prof_carla: 200,
            self.prof_bruno: 403,  # voit l'agenda d'Alice, ne le gère pas
            self.reader: 403,
        }
        for user, status in expected.items():
            with self.subTest(role=user.role, user=user.pk):
                self.login(user)
                self.assertEqual(self.client.get(url).status_code, status)
                response = self.client.post(url, {"category": self.alice_cat.pk})
                self.assertEqual(response.status_code, 302 if status == 200 else status)
        manager_bruno = self.manager_alice  # périmètre : Alice seulement
        self.login(manager_bruno)
        other = self.booking(self.bruno, far(1, 15))
        self.assertEqual(self.client.get(self.look_url("rendez-vous", other.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("staff:item_look", "inconnu", other.pk)).status_code, 404)

    def test_enregistrement_d_un_rendez_vous(self):
        booking = self.booking()
        self.login(self.prof_alice)
        response = self.client.post(
            self.look_url("rendez-vous", booking.pk),
            {"category": self.alice_cat.pk, "own_color": "on", "color": "#AA0000", "reminder": "15"},
        )
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual((booking.category_id, booking.color, booking.version), (self.alice_cat.pk, "#aa0000", 1))
        self.assertEqual(AgendaReminder.objects.get(user=self.prof_alice, booking=booking).minutes, 15)
        event = SecurityEvent.objects.get(kind="staff_item_look_saved")
        self.assertEqual(event.detail["item_kind"], "booking")
        self.assertEqual(event.detail["reminder"], 15)
        # Sans « couleur propre » : couleur retirée ; rappel « aucun » : retiré.
        self.client.post(self.look_url("rendez-vous", booking.pk), {"category": "", "color": "#AA0000", "reminder": "0"})
        booking.refresh_from_db()
        self.assertEqual((booking.category_id, booking.color), (None, ""))
        self.assertFalse(AgendaReminder.objects.exists())

    def test_valeurs_forgees_refusees(self):
        booking = self.booking()
        self.login(self.prof_alice)
        for data in (
            {"category": self.bruno_cat.pk},
            {"category": "99999"},
            {"category": "²"},
            {"own_color": "on", "color": "red"},
            {"reminder": "7"},
        ):
            with self.subTest(data=data):
                response = self.client.post(self.look_url("rendez-vous", booking.pk), data)
                self.assertEqual(response.status_code, 200)
        booking.refresh_from_db()
        self.assertEqual((booking.category_id, booking.color), (None, ""))

    def test_ouverture_fermeture_et_creneau_personnel(self):
        opening = AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(2, 9), ends_at=far(2, 12)
        )
        closure = AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=far(2, 14), ends_at=far(2, 16)
        )
        slot = self.personal_slot()
        self.login(self.manager)
        for slug, item in (("ouverture", opening), ("fermeture", closure), ("personnel", slot)):
            with self.subTest(slug=slug):
                response = self.client.post(self.look_url(slug, item.pk), {"category": self.common.pk, "reminder": "60"})
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertEqual(item.category_id, self.common.pk)
        # Mauvaise sorte dans l'adresse : introuvable.
        self.assertEqual(self.client.get(self.look_url("fermeture", opening.pk)).status_code, 404)
        self.assertEqual(AgendaReminder.objects.filter(user=self.manager).count(), 3)

    def test_rendez_vous_annule(self):
        booking = self.booking(status=Booking.Status.CANCELLED)
        self.login(self.admin)
        self.assertEqual(self.client.get(self.look_url("rendez-vous", booking.pk)).status_code, 409)


# ---------------------------------------------------------------------------
# Agenda
# ---------------------------------------------------------------------------


class AgendaDisplayTests(CategoryTestCase):
    def test_couleur_et_nom_de_la_categorie_dans_la_case(self):
        self.booking(category=self.alice_cat)
        page = self.html(self.agenda(self.reader))
        self.assertIn("ag-tint-2c6e49", page)
        self.assertIn("catégorie « Réunion »", page)  # nom lu et info-bulle
        self.assertRegex(page, r'class="event-category">.*Réunion</span>')
        self.assertIn('class="legend-category"', page)
        tints = re.search(r'href="(/gestion/agenda/teintes\.css\?c=[^"]+)"', page)
        self.assertIsNotNone(tints)
        css = self.client.get(tints.group(1).replace("&amp;", "&")).content.decode()
        self.assertIn(".ag-tint-2c6e49{--ag-fill:#2c6e49", css)

    def test_couleur_propre_puis_couleur_de_l_agent_puis_couleur_commune(self):
        own = self.booking(starts_at=far(1, 9), category=self.alice_cat, color="#aa0000")
        self.booking(starts_at=far(1, 10), category=self.alice_cat)
        AgendaCategoryColor.objects.create(user=self.reader, category=self.alice_cat, color="#0000aa")
        page = self.html(self.agenda(self.reader))
        self.assertIn("ag-tint-aa0000", page)
        self.assertIn("ag-tint-0000aa", page)
        self.assertNotIn("ag-tint-2c6e49", page)  # remplacée, pour ce lecteur seulement
        page = self.html(self.agenda(self.manager))
        self.assertIn("ag-tint-2c6e49", page)
        self.assertIn(f'data-item-id="{own.pk}"', page)

    def test_sans_categorie_l_agenda_ne_change_pas(self):
        self.booking()
        page = self.html(self.agenda(self.reader))
        self.assertNotIn("ag-tint-", page)
        self.assertNotIn("teintes.css", page)
        self.assertNotIn("legend-category", page)

    def test_creneau_personnel_et_attributs_pour_le_glisser(self):
        slot = self.personal_slot(category=self.common)
        page = self.html(self.agenda(self.prof_alice))
        self.assertIn("ag-tint-7a1f5c", page)
        match = re.search(r'<a [^>]*data-item-kind="personal"[^>]*>', page)
        self.assertIsNotNone(match)
        tag = match.group(0)
        self.assertIn(f'data-item-id="{slot.pk}"', tag)
        self.assertIn(f'data-teacher="{self.alice.pk}"', tag)
        self.assertIn('data-starts="2035-03-06T10:00:00+01:00"', tag)
        self.assertIn("data-can-edit", tag)
        # Lecteur : pas de data-can-edit.
        page = self.html(self.agenda(self.reader))
        tag = re.search(r'<a [^>]*data-item-kind="personal"[^>]*>', page).group(0)
        self.assertNotIn("data-can-edit", tag)

    def test_creneaux_libres_d_une_ouverture_categorisee(self):
        monday = dt.date(2035, 3, 5)
        with frozen(timeutils.aware(monday, dt.time(7, 0))):
            opening = AvailabilityException.objects.create(
                teacher=self.alice,
                kind="open",
                starts_at=timeutils.aware(monday + dt.timedelta(days=4), dt.time(9)),
                ends_at=timeutils.aware(monday + dt.timedelta(days=4), dt.time(10)),
                category=self.alice_cat,
            )
            page = self.html(self.agenda(self.prof_alice))
        match = re.search(r'<a [^>]*data-opening-id="%d"[^>]*>' % opening.pk, page)
        self.assertIsNotNone(match)
        self.assertIn("ag-tint-2c6e49", match.group(0))
        # Créneau des horaires habituels (mardi) : sans catégorie.
        tag = re.search(r'<a [^>]*data-item-kind="free"(?![^>]*data-opening-id)[^>]*>', page).group(0)
        self.assertNotIn("ag-tint-", tag)
        # La liste des ouvertures et fermetures de la semaine cite la catégorie et mène à sa page.
        self.assertIn(self.url("staff:item_look", "ouverture", opening.pk), page)

    def test_categorie_d_un_autre_agenda_ignoree(self):
        """Base modifiée à la main : une catégorie de l'agenda de Bruno sur un rendez-vous d'Alice n'est pas montrée."""
        booking = self.booking()
        Booking.objects.filter(pk=booking.pk).update(category=self.bruno_cat)
        page = self.html(self.agenda(self.manager))
        self.assertNotIn("Examen blanc", page)

    def test_feuille_des_teintes_ignore_les_valeurs_illisibles(self):
        self.login(self.reader)
        css = self.client.get(self.url("staff:agenda_tints_css", c="zzzzzz-ABCDEF-123456-12345-}{-123456")).content
        css = css.decode()
        self.assertEqual(css.count("{"), 1)
        self.assertIn(".ag-tint-123456{", css)
        self.assertNotIn("}{", css.replace("}\n", ""))


# ---------------------------------------------------------------------------
# Personnaliser mon agenda
# ---------------------------------------------------------------------------


class PersonnaliserTests(CategoryTestCase):
    def form_data(self, **extra):
        data = {
            "booking_colors": "teacher",
            "show_time": "on",
            "start_hour": "8",
            "end_hour": "19",
            "weekdays": ["0", "1", "2", "3", "4", "5", "6"],
            "default_view": "semaine",
            "scale": "normal",
        }
        data.update(extra)
        return data

    def test_couleur_d_une_categorie_pour_soi_seul(self):
        self.login(self.reader)
        page = self.html(self.client.get(self.url("staff:agenda_display")))
        self.assertIn("Couleur des catégories", page)
        self.assertIn(f'name="cat_own_{self.alice_cat.pk}"', page)
        response = self.client.post(
            self.url("staff:agenda_display"),
            self.form_data(**{f"cat_own_{self.alice_cat.pk}": "on", f"cat_color_{self.alice_cat.pk}": "#0000AA",
                              f"cat_color_{self.common.pk}": "#00aa00"}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(AgendaCategoryColor.objects.values_list("user_id", "category_id", "color")),
            [(self.reader.pk, self.alice_cat.pk, "#0000aa")],
        )
        self.alice_cat.refresh_from_db()
        self.assertEqual(self.alice_cat.color, "#2c6e49")  # la couleur commune ne change pas
        # Retour à l'origine : effacée aussi.
        self.client.post(self.url("staff:agenda_display_reset"))
        self.assertFalse(AgendaCategoryColor.objects.exists())

    def test_couleur_cochee_mais_illisible(self):
        self.login(self.reader)
        response = self.client.post(
            self.url("staff:agenda_display"),
            self.form_data(**{f"cat_own_{self.alice_cat.pk}": "on", f"cat_color_{self.alice_cat.pk}": "bleu"}),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AgendaCategoryColor.objects.exists())


# ---------------------------------------------------------------------------
# Formulaires d'ajout : créneau personnel et ouverture
# ---------------------------------------------------------------------------


class AddFormsTests(CategoryTestCase):
    def test_creneau_personnel_avec_categorie_couleur_et_rappel(self):
        monday = dt.date(2035, 3, 5)
        self.login(self.prof_alice)
        with frozen(timeutils.aware(monday, dt.time(7, 0))):
            page = self.html(self.client.get(self.url("staff:personal_slot_add")))
            self.assertIn("Personnel (catégorie de base)", page)
            self.assertIn("Réunion", page)
            self.assertNotIn("Examen blanc", page)
            response = self.client.post(
                self.url("staff:personal_slot_add"),
                {
                    "prof": self.alice.pk,
                    "date": "2035-03-06",
                    "start_time": "10:00",
                    "end_time": "11:00",
                    "title": "Conseil",
                    "blocks_bookings": "on",
                    "category": self.alice_cat.pk,
                    "color": "#4f6d8f",
                    "reminder": "5",
                },
            )
            self.assertEqual(response.status_code, 302)
            slot = PersonalSlot.objects.get()
            self.assertEqual((slot.category_id, slot.color), (self.alice_cat.pk, ""))
            self.assertEqual(AgendaReminder.objects.get(personal_slot=slot).minutes, 5)
            # Modifier seulement le rappel : enregistré, le créneau ne change pas.
            data = {
                "date": "2035-03-06",
                "start_time": "10:00",
                "end_time": "11:00",
                "title": "Conseil",
                "blocks_bookings": "on",
                "category": self.alice_cat.pk,
                "reminder": "60",
                "modifie": slot.updated_at.isoformat(),
            }
            response = self.client.post(self.url("staff:personal_slot_edit", slot.pk), data)
            self.assertEqual(response.status_code, 302)
            self.assertIn("Rappel enregistré", " ".join(self.messages_of(response)))
            self.assertEqual(AgendaReminder.objects.get(personal_slot=slot).minutes, 60)

    def test_creneau_personnel_categorie_d_un_autre_agenda(self):
        monday = dt.date(2035, 3, 5)
        self.login(self.manager)
        with frozen(timeutils.aware(monday, dt.time(7, 0))):
            response = self.client.post(
                self.url("staff:personal_slot_add"),
                {
                    "prof": self.alice.pk,
                    "date": "2035-03-06",
                    "start_time": "10:00",
                    "end_time": "11:00",
                    "title": "Conseil",
                    "category": self.bruno_cat.pk,
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("pas proposée dans cet agenda", self.html(response))
        self.assertFalse(PersonalSlot.objects.exists())

    def test_ouverture_avec_categorie(self):
        monday = dt.date(2035, 3, 5)
        self.login(self.prof_alice)
        with frozen(timeutils.aware(monday, dt.time(7, 0))):
            url = self.url("administration:availability_open_add", self.alice.pk)
            page = self.html(self.client.get(url))
            self.assertIn("Libre (catégorie de base)", page)
            response = self.client.post(
                url,
                {
                    "date": "2035-03-09",
                    "start_time": "09:00",
                    "end_time": "10:00",
                    "category": self.alice_cat.pk,
                    "own_color": "on",
                    "color": "#112233",
                    "reminder": "1440",
                },
            )
            self.assertEqual(response.status_code, 302)
            opening = AvailabilityException.objects.get(kind="open")
            self.assertEqual((opening.category_id, opening.color), (self.alice_cat.pk, "#112233"))
            self.assertEqual(AgendaReminder.objects.get(exception=opening, user=self.prof_alice).minutes, 1440)
            response = self.client.post(
                self.url("administration:availability_open_edit", opening.pk),
                {"date": "2035-03-09", "start_time": "09:00", "end_time": "10:00", "category": self.bruno_cat.pk},
            )
            self.assertEqual(response.status_code, 200)
            opening.refresh_from_db()
            self.assertEqual(opening.category_id, self.alice_cat.pk)


class BookingCreateLookTests(CreateTestCase):
    """Saisie d'un rendez-vous : catégorie, couleur propre et rappel choisis en même temps."""

    def setUp(self):
        super().setUp()
        self.alice_cat = AgendaCategory.objects.create(name="Réunion", color="#2c6e49", teacher=self.alice)
        self.bruno_cat = AgendaCategory.objects.create(name="Examen blanc", color="#f0c808", teacher=self.bruno)

    def test_saisie_avec_categorie_couleur_et_rappel(self):
        self.login(self.prof_alice)
        page = self.html(self.client.get(self.url("staff:booking_create")))
        self.assertIn("Rendez-vous (catégorie de base)", page)
        self.assertNotIn("Examen blanc", page)
        response = self.submit(category=self.alice_cat.pk, own_color="on", color="#aa0000", reminder="15")
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get()
        self.assertEqual((booking.category_id, booking.color, booking.version), (self.alice_cat.pk, "#aa0000", 1))
        self.assertEqual(AgendaReminder.objects.get(booking=booking).user_id, self.prof_alice.pk)

    def test_categorie_d_un_autre_agenda_refusee(self):
        self.login(self.admin)
        response = self.submit(category=self.bruno_cat.pk)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Booking.objects.exists())


# ---------------------------------------------------------------------------
# Rappels
# ---------------------------------------------------------------------------


class RemindersTests(CategoryTestCase):
    def reminders(self, user, now):
        self.login(user)
        with frozen(now):
            response = self.client.get(self.url("staff:agenda_reminders"))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_seulement_les_siens_dans_les_25_heures(self):
        now = far(1, 8)
        soon = self.booking(starts_at=far(1, 9), student_first_name="Inès", student_last_name="Fabre")
        tomorrow = self.booking(starts_at=far(2, 8, 30))
        later = self.booking(starts_at=far(3, 14))
        cancelled = self.booking(starts_at=far(1, 10), status=Booking.Status.CANCELLED)
        past = self.booking(starts_at=far(1, 7))
        slot = self.personal_slot(start=far(1, 11))
        for item in (soon, tomorrow, later, cancelled, past):
            AgendaReminder.objects.create(user=self.prof_alice, booking=item, minutes=15)
        AgendaReminder.objects.create(user=self.prof_alice, personal_slot=slot, minutes=60)
        AgendaReminder.objects.create(user=self.manager, booking=soon, minutes=5)
        data = self.reminders(self.prof_alice, now)
        # Depuis la version 0.6.2, la liste garde aussi les rappels déjà passés du jour (liste de la cloche), avec
        # leur état : le rendez-vous de 07:00 est fini.
        past_entries = [entry for entry in data["reminders"] if entry["state"] == "past"]
        self.assertEqual([entry["time"] for entry in past_entries], ["07:00"])
        texts = [entry["text"] for entry in data["reminders"] if entry["state"] != "past"]
        self.assertEqual(len(texts), 3, texts)
        self.assertIn("rendez-vous d'Inès Fabre, aujourd'hui à 09:00", texts[0])
        soon_entry = next(entry for entry in data["reminders"] if "Inès" in entry["text"])
        self.assertEqual(soon_entry["alert_at"], int((far(1, 9) - dt.timedelta(minutes=15)).timestamp() * 1000))
        self.assertTrue(any("« Rendez-vous »" in text and "11:00" in text for text in texts), texts)
        self.assertTrue(any("demain à 08:30" in text for text in texts))
        self.assertEqual(data["now"], int(now.timestamp() * 1000))
        # Le gestionnaire n'a que le sien.
        self.assertEqual(len(self.reminders(self.manager, now)["reminders"]), 1)

    def test_agenda_plus_visible(self):
        booking = self.booking(starts_at=far(1, 9))
        AgendaReminder.objects.create(user=self.manager_alice, booking=booking, minutes=15)
        self.manager_alice.perimeter.clear()
        self.assertEqual(self.reminders(self.manager_alice, far(1, 8))["reminders"], [])

    def test_script_seulement_pour_qui_peut_choisir_des_rappels(self):
        # Version 0.6.2 : la fenêtre de rappel et son script sont dans toutes les pages de l'espace agents (voir
        # staff/tests/test_rappels_cloche.py) ; l'ancienne alerte en haut de l'agenda n'existe plus.
        page = self.html(self.agenda(self.prof_alice))
        self.assertIn("resco/js/rappels.js", page)
        self.assertIn('data-url="/gestion/agenda/rappels.json"', page)
        self.assertNotIn('id="rappels"', page)
        self.assertIn(f'data-user="{self.manager.pk}"', self.html(self.agenda(self.manager)))
        page = self.html(self.agenda(self.reader))
        self.assertNotIn("rappels.js", page)

    def test_passage_a_l_heure_d_ete(self):
        """Rappel « 1 heure avant » d'un créneau à 03:30 le dimanche du passage à l'heure d'été : 02:30 n'existe pas,
        l'alerte tombe une heure RÉELLE avant (01:30 heure d'hiver)."""
        day = dt.date(2035, 3, 25)  # dernier dimanche de mars 2035
        start = timeutils.aware(day, dt.time(3, 30))
        slot = self.personal_slot(start=start)
        AgendaReminder.objects.create(user=self.prof_alice, personal_slot=slot, minutes=60)
        data = self.reminders(self.prof_alice, timeutils.aware(day, dt.time(0, 30)))
        alert = dt.datetime.fromtimestamp(data["reminders"][0]["alert_at"] / 1000, tz=dt.timezone.utc)
        self.assertEqual(timeutils.to_local(alert).strftime("%H:%M"), "01:30")
        self.assertEqual(start - alert, dt.timedelta(hours=1))


# ---------------------------------------------------------------------------
# Familles : phrase des créneaux prioritaires
# ---------------------------------------------------------------------------


class PriorityLegendTests(StaffTestCase):
    def test_nouvelle_phrase(self):
        page = render_to_string(
            "public/_slot_list.html", {"shown": {"priority_reason": "élèves qui préparent un examen", "free": []}}
        )
        self.assertIn(
            "Créneau proposé en priorité aux élèves qui préparent un examen. Tous les élèves peuvent le réserver.",
            page,
        )
        self.assertNotIn("question", page)
