"""Agenda modifiable (demande du propriétaire : « tout doit être faisable depuis le calendrier »).

- Les créneaux libres proposés aux familles sont dessinés dans l'agenda d'un professeur (« Libre », « Prioritaire ·
  libre »), à part des rendez-vous ; les heures habituelles fermées aussi (« Fermé »).
- Un clic (ou, sans JavaScript, un lien) ouvre « Que voulez-vous faire ? » : ajouter un rendez-vous (heure et
  professeur pré-remplis), fermer ou rouvrir un créneau, ajouter, modifier, supprimer une ouverture ponctuelle (normale
  ou prioritaire), ajouter un créneau personnel. Chaque action mène à la page qui la fait, et revient à l'agenda.
- Lecteurs et agents sans droit de modification : aucune commande de modification, et refus côté serveur.
- Nom du professeur sur les cases : seulement quand plusieurs agendas sont affichés ensemble.
- Un rendez-vous ajouté depuis l'agenda disparaît aussitôt des disponibilités du site des familles.
"""

import datetime as dt
import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

from django.test import Client
from django.urls import reverse

from core import timeutils
from core.models import AgendaCategory, AvailabilityException, Booking, PersonalSlot, SecurityEvent, SiteSettings
from core.services import availability
from core.tests.factories import make_user, next_weekday
from staff import agenda_edit
from staff.display import FreeRange, FreeSlotRow, list_entries
from staff.tests.helpers import Role, StaffTestCase
from staff.tests.test_navigation import Page, form_data

NBSP = " "


def last_sunday(year, month):
    day = dt.date(year, month, 31)
    return day - dt.timedelta(days=(day.weekday() - 6) % 7)


def next_clock_change(month):
    """Prochain changement d'heure : dernier dimanche de mars (3, heure d'été) ou d'octobre (10, heure d'hiver)."""
    today = timeutils.local_today()
    day = last_sunday(today.year, month)
    return day if day > today else last_sunday(today.year + 1, month)


class AgendaEditBase(StaffTestCase):
    """Alice a des horaires le mardi et le mercredi de 9 h à 18 h (StaffTestCase) ; semaine à venir, dans l'horizon."""

    def setUp(self):
        super().setUp()
        self.tuesday = next_weekday(1, hour=9, weeks_ahead=2)
        self.day = timeutils.to_local(self.tuesday).date()
        self.monday = timeutils.monday_of(self.day)

    def at(self, hour, minute=0, day=None):
        return timeutils.aware(day or self.day, dt.time(hour, minute))

    def text(self, response):
        return unescape(response.content.decode())

    def agenda(self, prof=None, **query):
        params = {"semaine": self.monday.isoformat(), "prof": "" if prof is None else prof.pk}
        params.update(query)
        return self.client.get(reverse("staff:agenda"), params)

    def agenda_url(self, prof=None):
        return f"/gestion/agenda?semaine={self.monday.isoformat()}&prof={'' if prof is None else prof.pk}"

    def actions(self, prof=None, **query):
        params = {"prof": "" if prof is None else prof.pk, "jour": self.day.isoformat()}
        params.update(query)
        return self.client.get(reverse("staff:agenda_actions"), params)

    def closure(self, start, end, teacher=None, reason=""):
        return AvailabilityException.objects.create(
            teacher=teacher or self.alice, kind="closed", starts_at=start, ends_at=end, reason=reason
        )


# ---------------------------------------------------------------------------
# Grille et liste
# ---------------------------------------------------------------------------


class FreeSlotsInAgendaTests(AgendaEditBase):
    def test_creneaux_libres_dessines_dans_l_agenda_d_un_professeur(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda(self.alice))
        # 9 h – 18 h le mardi et le mercredi, rendez-vous de 30 minutes : 2 × 18 créneaux libres.
        self.assertIn(" · 36 créneaux libres</span>", page)
        self.assertRegex(page, r'class="agenda-event agenda-free-slot [^"]*"')
        self.assertIn('<span class="event-status event-free">Libre</span>', page)
        # Le clic ouvre les actions sur ce créneau (instant exact, retour à l'agenda).
        first = timeutils.to_local(self.at(9)).isoformat()
        self.assertIn(f"/gestion/agenda/actions/?prof={self.alice.pk}&jour={self.day.isoformat()}", page)
        self.assertIn("creneau=" + first.replace(":", "%3A").replace("+", "%2B"), page)
        self.assertIn('data-dialog-label="Que voulez-vous faire ?"', page)
        # Les créneaux libres ne comptent pas comme des rendez-vous.
        self.assertIn("0 rendez-vous affiché", page)
        self.assertIn('<span class="legend-kind legend-free">Libre</span>', page)

    def test_un_creneau_reserve_n_est_plus_libre(self):
        self.booking(self.alice, self.at(10), confirm_by=None)
        self.login(self.prof_alice)
        response = self.agenda(self.alice)
        free = [e.row for day in response.context["grid"].days for e in day.events if e.row.is_free_slot]
        starts = {timeutils.to_local(row.starts_at) for row in free}
        self.assertNotIn(timeutils.to_local(self.at(10)), starts)
        self.assertIn(timeutils.to_local(self.at(10, 30)), starts)
        self.assertEqual(len(free), 35)

    def test_creneau_prioritaire_libre_distinct(self):
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(19), ends_at=self.at(20), priority=True,
            replace_hours=48,
        )
        self.login(self.prof_alice)
        page = self.text(self.agenda(self.alice))
        self.assertIn("agenda-free-slot is-priority-free", page)
        self.assertIn("Prioritaire · libre", page)
        self.assertIn("2 créneaux prioritaires libres", page)
        self.assertIn("legend-priority", page)

    def test_vue_tous_les_professeurs_sans_creneaux_libres_ordinaires(self):
        """Tous les créneaux libres de tous les professeurs rendraient la grille illisible : seuls les créneaux
        prioritaires libres y sont, et la page dit comment voir les autres."""
        self.login(self.admin)
        page = self.text(self.agenda())
        self.assertNotIn("event-status event-free", page)
        self.assertIn("Pour voir les créneaux libres d'un professeur et en ajouter, choisissez-le", page)

    def test_professeur_inactif_sans_creneau_libre(self):
        self.alice.active = False
        self.alice.save()
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertNotIn("event-status event-free", page)

    def test_vue_liste_regroupe_les_creneaux_consecutifs(self):
        self.booking(self.alice, self.at(12))
        self.login(self.prof_alice)
        page = self.text(self.agenda(self.alice, vue="liste"))
        list_part = page[page.index('<div class="agenda-day-list">'):]
        self.assertIn(f"6{NBSP}créneaux libres, proposés aux familles", list_part)  # 9 h – 12 h
        self.assertIn(f"11{NBSP}créneaux libres, proposés aux familles", list_part)  # 12 h 30 – 18 h
        self.assertIn('<span class="agenda-list-cue">Ajouter…</span>', list_part)


class ClosuresInAgendaTests(AgendaEditBase):
    def test_fermeture_dessinee_seulement_sur_les_heures_d_ouverture(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        closure = self.closure(day_start, day_end, reason="Concert")
        self.login(self.prof_alice)
        response = self.agenda(self.alice)
        rows = [e.row for day in response.context["grid"].days for e in day.events if e.row.is_closure]
        self.assertEqual(len(rows), 1)
        self.assertEqual(timeutils.to_local(rows[0].starts_at).time(), dt.time(9))
        self.assertEqual(timeutils.to_local(rows[0].ends_at).time(), dt.time(18))
        self.assertEqual(rows[0].pk, closure.pk)
        page = self.text(response)
        self.assertIn('<span class="event-status event-closed">', page)
        self.assertIn("Fermé</span>", page)
        self.assertIn("legend-closure", page)
        # La grille ne s'étend pas de minuit à minuit.
        self.assertEqual(response.context["grid"].start_minute, 8 * 60)
        # Liste des ouvertures et fermetures de la semaine : « Rouvrir » (suppression de la fermeture, retour agenda).
        self.assertIn("Créneaux ponctuels, prioritaires et fermetures de la semaine", page)
        delete = reverse("administration:availability_closure_delete", args=[closure.pk])
        self.assertIn(f'{delete}?next=%2Fgestion%2Fagenda', page.replace("&amp;", "&"))

    def test_lecteur_voit_la_fermeture_sans_lien(self):
        self.closure(self.at(14), self.at(15))
        self.login(self.reader)
        page = self.text(self.agenda(self.alice))
        self.assertIn('<span class="agenda-event agenda-closure', page)
        self.assertNotIn(reverse("staff:agenda_actions"), page)
        self.assertNotIn("Rouvrir", page)


class TeacherNameTests(AgendaEditBase):
    def test_nom_du_professeur_seulement_quand_les_agendas_sont_superposes(self):
        self.booking(self.alice, self.at(10))
        self.login(self.admin)
        alone = self.text(self.agenda(self.alice))
        case = re.search(r'<a class="agenda-event [^"]*teacher-color[^"]*".*?</a>', alone, re.S).group(0)
        self.assertNotIn("event-teacher", case)
        self.assertNotIn("Alice Martin", case)  # ni dans le texte lu (aria-label), ni dans l'info-bulle
        together = self.text(self.agenda())
        case = re.search(r'<a class="agenda-event [^"]*teacher-color[^"]*".*?</a>', together, re.S).group(0)
        self.assertIn('<span class="event-teacher">Alice Martin</span>', case)
        self.assertIn("· Alice Martin ·", case)
        self.assertIn("Légende des professeurs", together)
        self.assertNotIn("Légende des professeurs", alone)

    def test_professeur_limite_a_son_agenda_sans_nom(self):
        """Un professeur sans « Tous les professeurs » ne voit que son agenda : un seul agenda, pas de nom."""
        prof = make_user(Role.PROFESSOR, teacher=self.alice, all_teachers=False)
        self.booking(self.alice, self.at(10))
        self.login(prof)
        page = self.text(self.client.get(reverse("staff:agenda"), {"semaine": self.monday.isoformat()}))
        self.assertNotIn('class="event-teacher"', page)


class AddLinksTests(AgendaEditBase):
    def test_ajouter_sous_chaque_jour_a_venir(self):
        self.login(self.prof_alice)
        response = self.agenda(self.alice)
        days = response.context["grid"].days
        self.assertTrue(all(day.add_url for day in days))
        self.assertIn(f"prof={self.alice.pk}&jour={self.day.isoformat()}", days[1].add_url)
        page = self.text(response)
        self.assertIn(f"Ajouter<span class=\"sr-only\"> le {timeutils.format_day(self.day)}</span>", page)
        # Clic sur une heure de la grille : adresse des actions et échelle, pour le script.
        self.assertIn(f'data-actions-url="/gestion/agenda/actions/?prof={self.alice.pk}&next=', page)
        self.assertIn('data-pixels-per-minute="2.4"', page)
        self.assertIn(f'data-day="{self.day.isoformat()}"', page)

    def test_rien_a_ajouter_un_jour_passe(self):
        self.login(self.prof_alice)
        today = timeutils.local_today()
        monday = timeutils.monday_of(today) - dt.timedelta(days=7)
        response = self.client.get(reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": self.alice.pk})
        self.assertFalse(any(day.add_url for day in response.context["grid"].days))

    def test_semaine_vide_la_grille_reste_pour_ajouter(self):
        self.alice.weekly_availabilities.all().delete()
        self.login(self.prof_alice)
        page = self.text(self.agenda(self.alice))
        self.assertIn("Aucun rendez-vous cette semaine", page)
        self.assertIn("agenda-grid-body", page)
        self.assertIn("choisissez « Ajouter » sous le nom d'un jour", page)

    def test_lien_vers_les_horaires_habituels(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda(self.alice))
        # « Ajouter ou modifier › Les horaires habituels » de la barre (version 0.7.0-rc2).
        self.assertIn(f'{reverse("administration:availability")}?prof={self.alice.pk}#horaires-habituels', page)
        self.assertIn("Les horaires habituels", page)
        self.assertIn("Des horaires habituels", page)


class ReadOnlyAgendaTests(AgendaEditBase):
    """Lecteurs et collègues en lecture seule : aucune commande de modification dans l'agenda.

    Version 0.7.0-rc3 : ils peuvent saisir un rendez-vous sur un créneau libre. La case ouvre directement la saisie
    (pas « Que voulez-vous faire ? »), sans déplacement, redimensionnement ni copie de l'ouverture.
    """

    FORBIDDEN = (
        "/gestion/agenda/actions/",
        "/fermetures/nouvelle",
        "/ouvertures/nouvelle",
        "/agenda/personnel/ajouter/",
        "data-actions-url",
        "agenda-day-add",
        "Horaires habituels",
    )

    def check(self, user, prof):
        self.closure(self.at(17), self.at(18))
        self.login(user)
        page = self.text(self.agenda(prof))
        for text in self.FORBIDDEN:
            with self.subTest(user=user.role, text=text):
                self.assertNotIn(text, page)
        # Les créneaux libres ouvrent la saisie d'un rendez-vous sur ce créneau, et rien d'autre.
        self.assertNotIn('<span class="agenda-event agenda-free-slot', page)
        tags = re.findall(r'<a class="agenda-event agenda-free-slot[^>]*>', page)
        self.assertTrue(tags)
        create = reverse("staff:booking_create")
        for tag in tags:
            with self.subTest(user=user.role, tag=tag[:80]):
                href = re.search(r'href="([^"]*)"', tag).group(1)
                self.assertTrue(href.startswith(create + "?"), href)
                self.assertIn(f"prof={prof.pk}", href)
                for attribute in ("data-booking-link", "data-can-edit", "data-copyable", "data-resizable",
                                  "data-opening-id"):
                    self.assertNotIn(attribute, tag)

    def test_lecteur(self):
        self.check(self.reader, self.alice)
        self.assertIn("/gestion/reservations/nouveau/", self.text(self.agenda(self.alice)))

    def test_professeur_qui_consulte_un_collegue(self):
        self.check(self.prof_bruno, self.alice)


# ---------------------------------------------------------------------------
# « Que voulez-vous faire ? »
# ---------------------------------------------------------------------------


class ActionsPageTests(AgendaEditBase):
    def links(self, response):
        return [unescape(href) for _classes, href, _text in Page(response.content.decode()).links]

    def test_creneau_libre_toutes_les_actions(self):
        self.login(self.prof_alice)
        moment = timeutils.to_local(self.at(14))
        agenda = self.agenda_url(self.alice)
        response = self.actions(self.alice, creneau=moment.isoformat(), next=agenda)
        self.assertEqual(response.status_code, 200)
        page = self.text(response)
        self.assertIn("Que voulez-vous faire", page)
        self.assertIn("Créneau libre, de 14:00 à 14:30", page)
        self.assertIn("Horaires habituels : chaque mardi, de 09:00 à 18:00, rendez-vous de 30 minutes.", page)
        links = self.links(response)

        def find(path, **params):
            for href in links:
                parts = urlsplit(href)
                query = {key: values[0] for key, values in parse_qs(parts.query).items()}
                if parts.path == path and all(query.get(key) == value for key, value in params.items()):
                    return query
            self.fail(f"aucun lien {path} {params} parmi {links}")

        find(reverse("staff:booking_create"), prof=str(self.alice.pk), creneau=moment.isoformat(), next=agenda)
        find(
            reverse("administration:availability_closure_add", args=[self.alice.pk]),
            jour=self.day.isoformat(), debut="14:00", fin="14:30", next=agenda,
        )
        find(reverse("administration:availability_closure_add", args=[self.alice.pk]), journee="1")
        find(reverse("administration:availability_open_add", args=[self.alice.pk]), debut="14:00", fin="14:30")
        find(reverse("administration:availability_open_add", args=[self.alice.pk]), prioritaire="1")
        # Créneau personnel lancé depuis ce créneau libre de 30 minutes : il finit avec lui (revue finale de la 0.5.0).
        find(reverse("staff:personal_slot_add"), prof=str(self.alice.pk), debut="14:00", fin="14:30", next=agenda)
        find(reverse("administration:availability"), prof=str(self.alice.pk))
        self.assertContains(response, "<title>Que voulez-vous faire")

    def test_fragment_pour_la_boite_de_dialogue(self):
        self.login(self.prof_alice)
        response = self.actions(self.alice, heure="14:00", fragment="1")
        page = self.text(response)
        self.assertNotIn("<html", page)
        self.assertIn('<h2 id="booking-dialog-title" tabindex="-1">', page)
        self.assertIn('data-action="close-dialog"', page)
        self.assertIn("data-dialog-form", page)
        self.assertIn("Nouveau rendez-vous sur ce créneau", page)

    def test_heure_sans_creneau_libre(self):
        self.booking(self.alice, self.at(14))
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, heure="14:00"))
        self.assertIn("Rendez-vous : ", page)
        self.assertIn("Nouveau rendez-vous ce jour-là", page)
        self.assertIn("Aucun créneau libre à 14:00.", page)
        # Fermer ce créneau : celui du rendez-vous.
        self.assertIn("debut=14:00&fin=14:30", page.replace("%3A", ":").replace("&amp;", "&"))

    def test_heure_hors_des_horaires(self):
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, heure="20:00"))
        self.assertIn("Aucun créneau n'est proposé aux familles à cette heure.", page)
        self.assertIn("Ajouter des créneaux ponctuels à partir de 20:00", page)
        self.assertNotIn("Fermer ce créneau", page)

    def test_journee_entiere(self):
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice))
        self.assertIn("Créneaux libres ce jour-là", page)
        self.assertIn(">09:00</a>", page)
        self.assertIn("Nouveau rendez-vous ce jour-là", page)
        self.assertIn("Ajouter des créneaux ponctuels ce jour-là", page)
        self.assertIn("Fermer ce jour-là", page)

    def test_jour_sans_creneau(self):
        self.login(self.prof_alice)
        monday = self.day - dt.timedelta(days=1)
        page = self.text(self.actions(self.alice, jour=monday.isoformat()))
        self.assertIn("Aucun horaire ce jour-là. Pour y placer un rendez-vous, ajoutez d'abord", page)
        self.assertNotIn("Nouveau rendez-vous", page)

    def test_ouverture_modifiable_et_supprimable(self):
        opening = AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(19), ends_at=self.at(20), priority=True,
            replace_hours=48,
        )
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, heure="19:00"))
        self.assertIn("Créneau prioritaire libre, de 19:00 à 19:30", page)
        self.assertIn("Créneaux prioritaires de 19:00 à 20:00, rendez-vous de 30 minutes.", page)
        self.assertIn(reverse("administration:availability_open_edit", args=[opening.pk]), page)
        self.assertIn(reverse("administration:availability_open_delete", args=[opening.pk]), page)
        self.assertIn("Modifier ces créneaux prioritaires", page)

    def test_creneau_ferme_rouvrir(self):
        closure = self.closure(self.at(9), self.at(18), reason="Stage")
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, heure="14:00")).replace("&amp;", "&")
        self.assertIn("Fermé\u00a0: de 09:00 à 18:00. Aucun créneau n'est proposé aux familles.", page)
        self.assertIn("Motif : Stage.", page)
        reopen = reverse("administration:availability_closure_reopen", args=[closure.pk])
        self.assertIn(reopen + "?debut=", page)
        self.assertIn("Rouvrir ce créneau seulement", page)
        self.assertIn("Rouvrir toute la période fermée", page)
        self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)
        self.assertNotIn("Fermer ce créneau", page)

    def test_fermeture_d_un_seul_creneau_rouvrir(self):
        closure = self.closure(self.at(14), self.at(14, 30))
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, heure="14:00"))
        self.assertIn("Rouvrir ce créneau", page)
        self.assertNotIn("Rouvrir ce créneau seulement", page)
        self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)

    def test_moment_passe(self):
        self.login(self.prof_alice)
        past = timeutils.local_today() - dt.timedelta(days=1)
        response = self.actions(self.alice, jour=past.isoformat(), heure="10:00")
        page = self.text(response)
        self.assertIn("Ce moment est passé", page)
        self.assertNotIn(reverse("staff:booking_create"), page)
        # Rien ne s'ajoute à un moment passé ; seuls les horaires habituels de ce jour de la semaine (qui valent pour
        # les semaines à venir) restent proposés (version 0.7.0-rc2).
        content = response.context["content"]
        self.assertEqual(
            [action.label for action in content.actions],
            [f"Modifier les horaires habituels du {timeutils.WEEKDAY_NAMES[past.weekday()].lower()}"],
        )
        self.assertNotIn("<h4>Rendez-vous</h4>", page)
        self.assertNotIn("Ajouter des créneaux", page)

    def test_creneau_personnel_et_rendez_vous_listes(self):
        slot = PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(15), ends_at=self.at(16), title="Réunion", created_by=self.admin
        )
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, heure="15:00"))
        self.assertIn("Créneau personnel : <a", page)
        self.assertIn("« Réunion », 15:00 – 16:00 (bloque les réservations)", page)
        self.assertIn(reverse("staff:personal_slot_detail", args=[slot.pk]), page)

    def test_methode_post_refusee(self):
        self.login(self.prof_alice)
        response = self.client.post(reverse("staff:agenda_actions"), {"prof": self.alice.pk})
        self.assertEqual(response.status_code, 405)

    def test_gestionnaire_de_plusieurs_agendas_choisit_le_professeur(self):
        self.login(self.manager)
        page = self.text(self.actions(heure="10:15"))
        # Le jour et l'heure cliqués restent dans le formulaire.
        self.assertIn(f'name="jour" value="{self.day.isoformat()}"', page)
        self.assertIn('name="heure" value="10:15"', page)
        self.assertIn("Choisissez l'agenda", page)
        self.assertIn('<option value="">Choisir un professeur</option>', page)
        self.assertNotIn("Ajouter des créneaux", page)

    def test_professeur_par_defaut_le_sien(self):
        self.login(self.prof_carla)  # gère Carla et Alice
        response = self.actions()
        self.assertEqual(response.context["teacher"], self.carla)

    def test_creneau_illisible_ignore(self):
        self.login(self.prof_alice)
        response = self.actions(self.alice, heure="14:00", creneau="n'importe quoi")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Créneau libre, de 14:00 à 14:30", self.text(response))


class ActionsRightsTests(AgendaEditBase):
    def refused(self, user):
        self.login(user)
        return self.actions(self.alice, heure="14:00")

    def test_lecteur_refuse_et_journalise(self):
        response = self.refused(self.reader)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("Ajouter", self.text(response).split("<main", 1)[1])
        self.assertTrue(
            SecurityEvent.objects.filter(
                kind="staff_action_refused", user=self.reader, detail__action="agenda_actions"
            ).exists()
        )

    def test_collegue_en_lecture_seule(self):
        response = self.refused(self.prof_bruno)
        self.assertEqual(response.status_code, 200)
        page = self.text(response)
        self.assertIn("Vous ne pouvez pas modifier l'agenda de ce professeur.", page)
        self.assertNotIn("Nouveau rendez-vous", page)
        self.assertNotIn("Alice Martin", page)
        self.assertTrue(SecurityEvent.objects.filter(kind="staff_action_refused", user=self.prof_bruno).exists())

    def test_professeur_hors_perimetre(self):
        self.login(self.manager_alice)
        response = self.actions(self.bruno, heure="14:00")
        page = self.text(response)
        self.assertIn("Vous ne pouvez pas modifier l'agenda de ce professeur.", page)
        self.assertNotIn("Bruno Durand", page)

    def test_sans_connexion(self):
        response = Client().get(reverse("staff:agenda_actions"), {"prof": self.alice.pk})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/gestion/connexion", response["Location"])


class ClockChangeActionsTests(AgendaEditBase):
    def setUp(self):
        super().setUp()
        settings = SiteSettings.load()
        settings.booking_horizon_days = 730
        settings.save()

    def test_heure_qui_n_existe_pas(self):
        day = next_clock_change(3)
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, jour=day.isoformat(), heure="02:30"))
        self.assertIn("Cette heure n'existe pas le", page)
        self.assertIn("Choisissez une heure avant 02:00 ou à partir de 03:00.", page)
        self.assertNotIn("à partir de 02:30", page)
        # Les actions de la journée restent proposées.
        self.assertIn("Ajouter des créneaux ponctuels ce jour-là", page)

    def test_heure_qui_revient_deux_fois(self):
        day = next_clock_change(10)
        self.login(self.prof_alice)
        page = self.text(self.actions(self.alice, jour=day.isoformat(), heure="02:15"))
        self.assertIn("reviennent deux fois", page)

    def test_creneaux_libres_un_jour_de_changement_d_heure(self):
        """Ouverture de 01:00 à 04:00 le dimanche du passage à l'heure d'hiver : 4 heures réelles, 8 créneaux de 30
        minutes, dessinés à leur heure affichée ; le créneau exact (instant ISO) lève l'ambiguïté de 02:00."""
        day = next_clock_change(10)
        start = timeutils.aware(day, dt.time(1, 0))
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=start, ends_at=timeutils.aware(day, dt.time(4, 0))
        )
        self.login(self.prof_alice)
        monday = timeutils.monday_of(day)
        response = self.client.get(reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": self.alice.pk})
        free = [
            e.row for d in response.context["grid"].days for e in d.events if e.row.is_free_slot and d.date == day
        ]
        self.assertEqual(len(free), 8)
        second = [row for row in free if timeutils.format_time(row.starts_at) == "02:00"]
        self.assertEqual(len(second), 2)
        later = second[1]
        page = self.text(self.client.get(later.actions_url))
        # L'heure qui revient deux fois est précisée : « de 02:30 à 02:00 » semblerait sinon remonter le temps.
        self.assertIn("Créneau libre, de 02:00 (heure d'hiver) à 02:30 (heure d'hiver)", page)
        self.assertIn(later.starts_at.isoformat(), unescape(page).replace("%3A", ":").replace("%2B", "+"))


# ---------------------------------------------------------------------------
# Fermer, rouvrir, ouvrir depuis l'agenda (pages de la rubrique Disponibilités, retour à l'agenda)
# ---------------------------------------------------------------------------


class CloseFromAgendaTests(AgendaEditBase):
    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)
        self.next = self.agenda_url(self.alice)

    def test_formulaire_pre_rempli_avec_le_creneau(self):
        url = reverse("administration:availability_closure_add", args=[self.alice.pk])
        response = self.client.get(url, {"jour": self.day.isoformat(), "debut": "14:00", "fin": "14:30", "next": self.next})
        form = response.context["form"]
        self.assertFalse(form.initial["all_day"])
        self.assertEqual(form.initial["start_date"], self.day)
        self.assertEqual(form.initial["start_time"], dt.time(14))
        self.assertEqual(form.initial["end_time"], dt.time(14, 30))
        self.assertContains(response, f'<input type="hidden" name="next" value="{self.next.replace("&", "&amp;")}">')
        self.assertContains(response, "Retour à l'agenda")
        whole = self.client.get(url, {"jour": self.day.isoformat(), "journee": "1"})
        self.assertTrue(whole.context["form"].initial["all_day"])
        bad = self.client.get(url, {"jour": self.day.isoformat(), "debut": "25:99", "fin": "x"})
        self.assertTrue(bad.context["form"].initial["all_day"])

    def test_fermer_un_creneau_puis_retour_a_l_agenda(self):
        url = reverse("administration:availability_closure_add", args=[self.alice.pk])
        data = {
            "start_date": self.day.isoformat(), "start_time": "14:00", "end_time": "14:30", "reason": "", "next": self.next,
        }
        preview = self.client.post(url, data)
        self.assertContains(preview, f'<input type="hidden" name="next" value="{self.next.replace("&", "&amp;")}">')
        response = self.client.post(url, {**data, "choice": "keep", "affected": ""})
        self.assertRedirects(response, self.next, fetch_redirect_response=False)
        closure = AvailabilityException.objects.get(teacher=self.alice, kind="closed")
        self.assertEqual(closure.starts_at, self.at(14))
        self.assertTrue(SecurityEvent.objects.filter(kind="availability_closure_created").exists())
        # Le créneau n'est plus libre dans l'agenda ; il y est dessiné « Fermé ».
        grid = self.agenda(self.alice).context["grid"]
        closed = [e.row for d in grid.days for e in d.events if e.row.is_closure]
        self.assertEqual(len(closed), 1)

    def test_adresse_de_retour_hors_agenda_ignoree(self):
        url = reverse("administration:availability_closure_add", args=[self.alice.pk])
        data = {"start_date": self.day.isoformat(), "all_day": "on", "choice": "keep", "affected": "",
                "next": "https://exemple.invalid/"}
        response = self.client.post(url, data)
        self.assertNotIn("exemple.invalid", response["Location"])

    def test_supprimer_la_fermeture_retour_a_l_agenda(self):
        closure = self.closure(self.at(9), self.at(18))
        url = reverse("administration:availability_closure_delete", args=[closure.pk])
        page = self.client.get(url, {"next": self.next})
        self.assertContains(page, "Retour à l'agenda")
        self.assertTrue(AvailabilityException.objects.filter(pk=closure.pk).exists())
        response = self.client.post(url, {"next": self.next})
        self.assertRedirects(response, self.next, fetch_redirect_response=False)
        self.assertFalse(AvailabilityException.objects.filter(pk=closure.pk).exists())

    def test_ouverture_pre_remplie(self):
        url = reverse("administration:availability_open_add", args=[self.alice.pk])
        response = self.client.get(url, {"jour": self.day.isoformat(), "debut": "19:00", "fin": "19:30",
                                          "prioritaire": "1", "next": self.next})
        initial = response.context["form"].initial
        self.assertEqual((initial["start_time"], initial["end_time"]), (dt.time(19), dt.time(19, 30)))
        self.assertTrue(initial["priority"])


class ReopenTests(AgendaEditBase):
    def setUp(self):
        super().setUp()
        self.closure_item = self.closure(self.at(9), self.at(18), reason="Stage")
        self.url = reverse("administration:availability_closure_reopen", args=[self.closure_item.pk])
        self.next = self.agenda_url(self.alice)
        self.params = {
            "debut": timeutils.to_local(self.at(14)).isoformat(),
            "fin": timeutils.to_local(self.at(14, 30)).isoformat(),
            "next": self.next,
        }

    def closures(self):
        return list(
            AvailabilityException.objects.filter(teacher=self.alice, kind="closed")
            .order_by("starts_at")
            .values_list("starts_at", "ends_at", "reason")
        )

    def test_confirmation_sans_effet(self):
        self.login(self.prof_alice)
        response = self.client.get(self.url, self.params)
        self.assertContains(response, "Rouvrir ce créneau")
        self.assertContains(response, "Le reste de la fermeture est gardé")
        self.assertContains(response, 'name="debut"')
        self.assertEqual(len(self.closures()), 1)

    def test_rouvrir_un_creneau_coupe_la_fermeture(self):
        self.login(self.prof_alice)
        free_before = self.public_slots()
        self.assertNotIn(timeutils.to_local(self.at(14)), free_before)
        response = self.client.post(self.url, self.params)
        self.assertRedirects(response, self.next, fetch_redirect_response=False)
        self.assertEqual(
            self.closures(), [(self.at(9), self.at(14), "Stage"), (self.at(14, 30), self.at(18), "Stage")]
        )
        # Le créneau rouvert est de nouveau proposé aux familles, et lui seul.
        free_after = self.public_slots()
        self.assertEqual(free_after, [timeutils.to_local(self.at(14))])
        event = SecurityEvent.objects.get(kind="availability_closure_reopened")
        self.assertEqual(event.detail["closures_kept"], 2)
        self.assertEqual(event.detail["starts_at"], timeutils.to_local(self.at(14)).isoformat())

    def test_les_deux_parties_gardent_categorie_et_couleur(self):
        """Version 0.6.0 : la fermeture coupée en deux garde sa catégorie et sa couleur propre des deux côtés."""
        category = AgendaCategory.objects.create(name="Stage", color="#123456")
        AvailabilityException.objects.filter(pk=self.closure_item.pk).update(category=category, color="#abcdef")
        self.login(self.prof_alice)
        self.client.post(self.url, self.params)
        parts = AvailabilityException.objects.filter(teacher=self.alice, kind="closed")
        self.assertEqual(
            sorted(parts.values_list("category_id", "color")), [(category.pk, "#abcdef"), (category.pk, "#abcdef")]
        )

    def test_rouvrir_au_bord_raccourcit(self):
        self.login(self.prof_alice)
        params = {**self.params, "debut": timeutils.to_local(self.at(9)).isoformat(),
                  "fin": timeutils.to_local(self.at(9, 30)).isoformat()}
        self.client.post(self.url, params)
        self.assertEqual(self.closures(), [(self.at(9, 30), self.at(18), "Stage")])

    def test_rouvrir_tout_supprime(self):
        self.login(self.prof_alice)
        params = {**self.params, "debut": timeutils.to_local(self.at(8)).isoformat(),
                  "fin": timeutils.to_local(self.at(19)).isoformat()}
        self.client.post(self.url, params)
        self.assertEqual(self.closures(), [])

    def test_valeurs_invalides(self):
        self.login(self.prof_alice)
        for bad in (
            {"debut": "pas une date", "fin": self.params["fin"]},
            {"debut": self.params["fin"], "fin": self.params["debut"]},
            {"debut": timeutils.to_local(self.at(19)).isoformat(), "fin": timeutils.to_local(self.at(20)).isoformat()},
        ):
            with self.subTest(bad=bad):
                response = self.client.post(self.url, {**bad, "next": self.next})
                self.assertRedirects(response, self.next, fetch_redirect_response=False)
                self.assertEqual(len(self.closures()), 1)

    def test_creneau_passe_refuse(self):
        past = timeutils.now() - dt.timedelta(days=2)
        closure = self.closure(past, past + dt.timedelta(hours=2))
        self.login(self.prof_alice)
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        self.client.post(url, {"debut": past.isoformat(), "fin": (past + dt.timedelta(minutes=30)).isoformat()})
        self.assertTrue(AvailabilityException.objects.filter(pk=closure.pk, starts_at=past).exists())

    def test_droits(self):
        for user, status in ((self.reader, 403), (self.prof_bruno, 403)):
            with self.subTest(role=user.role):
                self.login(user)
                self.assertEqual(self.client.post(self.url, self.params).status_code, status)
                self.assertEqual(self.client.get(self.url, self.params).status_code, status)
                self.assertEqual(len(self.closures()), 1)
        outsider = make_user(Role.MANAGER, all_teachers=False)
        outsider.perimeter.add(self.bruno)
        self.login(outsider)
        self.assertEqual(self.client.post(self.url, self.params).status_code, 404)

    def test_fermeture_supprimee_entre_temps(self):
        self.login(self.prof_alice)
        AvailabilityException.objects.filter(pk=self.closure_item.pk).delete()
        self.assertEqual(self.client.post(self.url, self.params).status_code, 404)

    def test_journee_de_changement_d_heure(self):
        """Fermeture de toute la journée du passage à l'heure d'hiver (25 heures) : rouvrir 01:00 – 04:00 coupe la
        fermeture aux bons instants (UTC), sans perdre ni gagner d'heure."""
        settings = SiteSettings.load()
        settings.booking_horizon_days = 730
        settings.save()
        day = next_clock_change(10)
        start, end = timeutils.day_bounds(day)
        closure = self.closure(start, end)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=timeutils.aware(day, dt.time(1)),
            ends_at=timeutils.aware(day, dt.time(4)),
        )
        self.login(self.prof_alice)
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        opening_start, opening_end = timeutils.aware(day, dt.time(1)), timeutils.aware(day, dt.time(4))
        self.client.post(url, {"debut": opening_start.isoformat(), "fin": opening_end.isoformat()})
        pieces = list(
            AvailabilityException.objects.filter(teacher=self.alice, kind="closed")
            .exclude(pk=self.closure_item.pk)
            .order_by("starts_at")
        )
        self.assertEqual([(p.starts_at, p.ends_at) for p in pieces], [(start, opening_start), (opening_end, end)])
        utc = dt.timezone.utc
        reopened = opening_end.astimezone(utc) - opening_start.astimezone(utc)
        self.assertEqual(reopened, dt.timedelta(hours=4))

    def public_slots(self):
        """Créneaux proposés aux familles ce jour-là (même calcul que le site des familles)."""
        return [timeutils.to_local(slot.starts_at) for slot in availability.free_slots(self.alice, self.day)]


# ---------------------------------------------------------------------------
# De bout en bout : un rendez-vous ajouté depuis l'agenda disparaît du site des familles
# ---------------------------------------------------------------------------


class EndToEndTests(AgendaEditBase):
    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return Page(response.content.decode())

    def public_has_slot(self, starts_at):
        """La page des disponibilités du site des familles propose-t-elle ce créneau (lien « réserver ») ?"""
        response = Client().get(
            reverse("public:availability", args=[self.alice.pk]),
            {"semaine": self.monday.isoformat(), "jour": self.day.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        return f"debut={timeutils.to_local(starts_at).isoformat()}" in unescape(response.content.decode()).replace(
            "%3A", ":"
        ).replace("%2B", "+")

    def test_rendez_vous_ajoute_depuis_l_agenda_disparait_du_site_des_familles(self):
        moment = self.at(14)
        self.assertTrue(self.public_has_slot(moment))
        self.login(self.prof_alice)
        agenda_url = self.agenda_url(self.alice)
        agenda = self.page(agenda_url)
        # 1. Clic sur le créneau libre de 14:00 dans la grille (sans JavaScript : la page des actions).
        local = timeutils.to_local(moment).isoformat()
        actions_url = next(
            unescape(href) for _c, href, _t in agenda.links
            if href.startswith("/gestion/agenda/actions/") and local.replace(":", "%3A").replace("+", "%2B") in href
        )
        actions = self.page(actions_url)
        # 2. « Nouveau rendez-vous sur ce créneau » : professeur, jour et créneau déjà choisis.
        create_url = next(unescape(href) for _c, href, text in actions.links if "Nouveau rendez-vous" in text)
        create = self.page(create_url)
        form = create.form("/reservations/nouveau/")
        data = form_data(
            form, student_last_name="Durand", student_first_name="Zoé", email="zoe.durand@example.invalid",
            instrument="Violon", creneau=local,
        )
        response = self.client.post(unescape(form["action"]) or create_url, data)
        self.assertEqual(response.status_code, 302, response.content.decode()[:500])
        booking = Booking.objects.get(student_last_name="Durand")
        self.assertEqual(booking.starts_at, moment)
        self.assertEqual(booking.teacher, self.alice)
        # 3. Le créneau n'est plus proposé aux familles, aussitôt.
        self.assertFalse(self.public_has_slot(moment))
        self.assertTrue(self.public_has_slot(self.at(14, 30)))
        # 4. Retour à l'agenda : le rendez-vous y est, le créneau n'y est plus libre.
        detail = self.client.get(response["Location"])
        self.assertContains(detail, "Retour à l&#x27;agenda")
        grid = self.client.get(agenda_url).context["grid"]
        rows = [e.row for d in grid.days for e in d.events]
        self.assertIn(booking.pk, [row.pk for row in rows if not row.is_free_slot and not row.is_personal])
        self.assertNotIn(moment, [row.starts_at for row in rows if row.is_free_slot])
        self.assertTrue(SecurityEvent.objects.filter(kind="staff_booking_created", detail__booking=booking.pk).exists())

    def test_fermer_depuis_l_agenda_retire_le_creneau_du_site(self):
        moment = self.at(15)
        self.login(self.prof_alice)
        actions = self.page(agenda_edit.actions_url(self.alice.pk, self.day, self.agenda_url(self.alice),
                                                    moment=moment))
        close_url = next(unescape(href) for _c, href, text in actions.links if "Fermer ce créneau" in text)
        close = self.page(close_url)
        form = next(f for f in close.forms if f["action"] == "" and f["method"] == "post")
        data = form_data(form, choice="preview")
        data.pop("all_day", None)
        preview = self.client.post(close_url.split("?")[0], data)
        self.assertEqual(preview.status_code, 200)
        confirm = Page(preview.content.decode()).form("/fermetures/nouvelle")  # formulaire de l'aperçu
        response = self.client.post(close_url.split("?")[0], form_data(confirm, choice="keep"))
        self.assertRedirects(response, self.agenda_url(self.alice), fetch_redirect_response=False)
        self.assertFalse(self.public_has_slot(moment))
        self.assertTrue(self.public_has_slot(self.at(15, 30)))


# ---------------------------------------------------------------------------
# Lignes de l'agenda
# ---------------------------------------------------------------------------


class DisplayRowsTests(AgendaEditBase):
    def free(self, hour, minute=0, reason="", teacher_id=1):
        start = self.at(hour, minute)
        return FreeSlotRow(teacher_id, "Alice", "#000000", start, start + dt.timedelta(minutes=30), reason)

    def test_regroupement_des_creneaux_consecutifs(self):
        rows = [self.free(9), self.free(9, 30), self.free(10, 30), self.free(11, reason="élèves"),
                self.free(11, 30, reason="élèves")]
        entries = list_entries(rows)
        self.assertEqual([type(entry) for entry in entries], [FreeRange, FreeRange, FreeRange])
        self.assertEqual([entry.count for entry in entries], [2, 1, 2])
        self.assertEqual(entries[0].count_label, f"2{NBSP}créneaux libres")
        self.assertEqual(entries[1].count_label, f"1{NBSP}créneau libre")
        self.assertEqual(entries[2].count_label, f"2{NBSP}créneaux prioritaires libres")
        self.assertIn("proposés en priorité aux élèves", entries[2].summary)

    def test_un_autre_element_coupe_le_regroupement(self):
        marker = object()
        entries = list_entries([self.free(9), marker, self.free(9, 30)])
        self.assertEqual(len(entries), 3)
        self.assertIs(entries[1], marker)

    def test_texte_lu_sans_le_nom_du_professeur(self):
        row = self.free(9)
        self.assertIn("Alice", row.summary)
        alone = FreeSlotRow(1, "Alice", "#000000", row.starts_at, row.ends_at, "", show_teacher=False)
        self.assertNotIn("Alice", alone.summary)
        self.assertEqual(alone.summary, "09:00 – 09:30 · créneau libre, proposé aux familles")


class ScriptTests(StaffTestCase):
    def test_le_script_ouvre_les_actions_au_clic_sur_une_heure(self):
        from django.contrib.staticfiles import finders

        script = open(finders.find("staff/agenda.js"), encoding="utf-8").read()
        self.assertIn(".agenda-grid-body[data-actions-url]", script)
        self.assertIn("Math.floor(offset / perMinute / 15) * 15", script)
        self.assertIn("form[data-dialog-form]", script)
        self.assertIn("dialog.showModal()", script)
        self.assertNotIn("setAttribute('style'", script)
        self.assertNotIn("innerHTML = '<", script)


class SingleAgendaQueriesTests(AgendaEditBase):
    def test_nombre_de_requetes_de_l_agenda_d_un_professeur(self):
        """Créneaux libres, fermetures et créneaux personnels : un nombre de requêtes fixe, quel que soit leur nombre."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.login(self.prof_alice)

        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.agenda(self.alice).status_code, 200)
            return len(queries)

        count()  # paramètres du site créés à la première requête
        few = count()
        for hour in (9, 10, 11):
            self.booking(self.alice, self.at(hour))
            PersonalSlot.objects.create(
                teacher=self.alice, starts_at=self.at(hour, 30), ends_at=self.at(hour + 1), title="R",
                created_by=self.admin,
            )
        self.closure(self.at(15), self.at(16))
        self.closure(self.at(15, day=self.day + dt.timedelta(days=1)), self.at(16, day=self.day + dt.timedelta(days=1)))
        many = count()
        # Rendez-vous : leur état « prioritaire » (1 requête) ; fermetures : horaires habituels lus une fois (1 requête).
        self.assertLessEqual(many, few + 2)
        # 18 : une requête de plus pour l'affichage choisi par l'agent (« Personnaliser mon agenda ») ; 19 : une de plus
        # pour les couleurs des catégories qu'il a choisies pour lui seul ; 20 : une de plus pour la cloche des rappels
        # (version 0.6.2), sur toutes les pages de l'espace agents ; 21 : le profil de droits (version 1.2.0).
        self.assertLessEqual(many, 21)
