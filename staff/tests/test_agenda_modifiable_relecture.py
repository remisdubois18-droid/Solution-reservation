"""Agenda modifiable : corrections après la première relecture.

- Motif d'une fermeture ou d'une ouverture ordinaire (texte libre : « arrêt maladie »…) : montré seulement aux agents
  qui gèrent ce professeur, comme sur la page Disponibilités ; les lecteurs et les collègues en lecture seule lisent
  « Fermé » ou « Ouverture ».
- Jour fermé ou au-delà de l'horizon de réservation : « Que voulez-vous faire ? » dit de rouvrir d'abord, ou jusqu'à
  quand les réservations sont ouvertes, au lieu de conseiller une ouverture qui ne servirait à rien.
- « Rouvrir ce créneau » seulement quand le créneau EST la fermeture ; sinon « Rouvrir ce créneau seulement » et
  « Rouvrir toute la période fermée » (avec la période). « Journée déjà fermée » : fermetures fusionnées.
- Retour du focus après un clic sur une heure de la grille : le lien « Ajouter » du jour, retrouvé par sa date.
- Journal de sécurité : refus de la page des actions écrit en français, avec le professeur demandé.
- Morceaux de fermeture écrits jour par jour (sans « 00:00 »), confirmation de réouverture corrigée.
- Semaine passée vide : ni grille vide, ni consigne « Ajouter ».
- Page des actions : erreurs reliées à un champ qui existe, « Choisissez un professeur ».
- Créneau bloqué par un créneau personnel : saisie directe proposée (confirmation demandée).
- Nuit du changement d'heure : liste dans l'ordre des instants, pas de fermeture préremplie impossible.
"""

import datetime as dt
import re
from html import unescape

from django.contrib.staticfiles import finders
from django.urls import reverse

from core import security, timeutils
from core.models import AvailabilityException, PersonalSlot, SecurityEvent, SiteSettings
from core.tests.factories import make_user
from staff import agenda_edit
from staff.tests.helpers import Role
from staff.tests.test_agenda_modifiable import AgendaEditBase, next_clock_change

# Les pages écrivent une espace insécable devant « : » et dans « « … » » ; les textes attendus de ce fichier sont écrits
# avec des espaces ordinaires, et les pages lues sont ramenées aux espaces ordinaires (flat).
NBSP = " "


def flat(text):
    return text.replace("\u00a0", " ")


def plain(page):
    """Texte de la page, adresses décodées (« & » et « : » lisibles)."""
    return flat(unescape(page)).replace("%3A", ":").replace("%2B", "+")


# ---------------------------------------------------------------------------
# 1. Motifs : seulement pour les agents qui gèrent ce professeur
# ---------------------------------------------------------------------------


class Base(AgendaEditBase):
    def text(self, response):
        return flat(super().text(response))


class ReasonsVisibilityTests(Base):
    CLOSURE_REASON = "Arrêt maladie"
    OPENING_REASON = "Rattrapage du concert"

    def setUp(self):
        super().setUp()
        self.closure(self.at(9), self.at(12), reason=self.CLOSURE_REASON)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(19), ends_at=self.at(20), reason=self.OPENING_REASON
        )

    def pages(self, user):
        self.login(user)
        return {
            "agenda d'Alice": self.text(self.agenda(self.alice)),
            "tous les professeurs": self.text(self.agenda()),
            "liste": self.text(self.agenda(self.alice, vue="liste")),
        }

    def check_hidden(self, user):
        for name, page in self.pages(user).items():
            with self.subTest(user=user.role, page=name):
                self.assertNotIn(self.CLOSURE_REASON, page)
                self.assertNotIn(self.OPENING_REASON, page)
                self.assertNotIn("motif", page.lower().split("<main", 1)[1])
                self.assertIn("Fermeture", page)
                self.assertIn("Créneaux ponctuels", page)

    def test_lecteur(self):
        self.check_hidden(self.reader)

    def test_collegue_en_lecture_seule(self):
        self.check_hidden(self.prof_bruno)

    def test_gestionnaire_qui_gere_ce_professeur(self):
        for user in (self.manager_alice, self.prof_alice, self.admin):
            for name, page in self.pages(user).items():
                with self.subTest(user=user.role, page=name):
                    self.assertIn(self.CLOSURE_REASON, page)
                    self.assertIn(self.OPENING_REASON, page)

    def test_case_fermee_sans_motif_dans_le_texte_lu(self):
        """La case « Fermé » (texte lu par les lecteurs d'écran, info-bulle) ne contient pas le motif."""
        self.login(self.reader)
        grid = self.agenda(self.alice).context["grid"]
        rows = [event.row for day in grid.days for event in day.events if event.row.is_closure]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row.reason, "")
            self.assertNotIn(self.CLOSURE_REASON, row.summary)
        self.login(self.prof_alice)
        grid = self.agenda(self.alice).context["grid"]
        rows = [event.row for day in grid.days for event in day.events if event.row.is_closure]
        self.assertIn(self.CLOSURE_REASON, rows[0].summary)

    def test_gestionnaire_d_un_autre_professeur(self):
        """Gestionnaire limité à Bruno qui voit tous les agendas : motif d'Alice caché."""
        user = make_user(Role.MANAGER, all_teachers=False)
        user.perimeter.add(self.bruno)
        self.login(user)
        page = self.text(self.agenda())
        self.assertNotIn(self.CLOSURE_REASON, page)


# ---------------------------------------------------------------------------
# 2. Jour fermé, au-delà de l'horizon : ce qu'il faut faire d'abord
# ---------------------------------------------------------------------------


class ClosedDayAdviceTests(Base):
    WRONG = "ajoutez d'abord des créneaux ponctuels"

    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)

    def test_heures_d_ouverture_fermees(self):
        closure = self.closure(self.at(9), self.at(18))
        page = self.text(self.actions(self.alice))
        self.assertIn("toutes ses heures sont fermées", page)
        self.assertIn("rouvrez d'abord le créneau ou la période fermée", page)
        self.assertNotIn(self.WRONG, page)
        self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)

    def test_clic_sur_une_heure_fermee(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        self.closure(day_start, day_end)
        page = self.text(self.actions(self.alice, heure="13:00"))
        self.assertIn("rouvrez d'abord", page)
        self.assertNotIn(self.WRONG, page)
        # L'ouverture reste possible, mais son aide dit qu'elle ne servira qu'après la réouverture.
        self.assertIn("Ajouter des créneaux ponctuels à partir de 13:00", page)
        self.assertIn("Une fermeture couvre cette heure", page)
        self.assertNotIn("Des créneaux en plus, proposés à toutes les familles.", page)
        # Journée entière déjà fermée : on ne propose pas de la fermer encore.
        self.assertNotIn("Fermer ce jour-là", page)

    def test_journee_entiere_fermee_vue_du_jour(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        self.closure(day_start, day_end)
        page = self.text(self.actions(self.alice))
        self.assertIn("La journée est fermée", page)
        self.assertIn("Rouvrir toute la période fermée", page)

    def test_heure_hors_fermeture_un_jour_ferme(self):
        """Toutes les heures d'ouverture sont fermées, clic à 20:00 (hors fermeture) : rouvrir est proposé ici aussi."""
        closure = self.closure(self.at(9), self.at(18))
        page = self.text(self.actions(self.alice, heure="20:00"))
        self.assertIn("rouvrez d'abord", page)
        self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)
        self.assertIn("Rouvrir toute la période fermée", page)
        self.assertNotIn("Rouvrir ce créneau seulement", page)

    def test_tous_les_creneaux_pris(self):
        """Heures ouvertes mais tous les créneaux pris : pas de « rouvrez », une ouverture à une autre heure."""
        for half_hour in range(18):
            self.booking(self.alice, self.at(9) + dt.timedelta(minutes=30 * half_hour), confirm_by=None)
        page = self.text(self.actions(self.alice))
        self.assertIn("ils sont déjà pris ou passés", page)
        self.assertNotIn("rouvrez", page)

    def test_creneaux_pris_ou_fermes(self):
        """Une partie des heures est fermée, le reste est pris : rouvrir est proposé, à côté d'une ouverture."""
        self.closure(self.at(9, 30), self.at(18))
        self.booking(self.alice, self.at(9), confirm_by=None)
        page = self.text(self.actions(self.alice, heure="10:00"))
        self.assertIn("ils sont déjà pris, fermés ou passés", page)
        self.assertIn("rouvrez un créneau fermé", page)
        self.assertIn("Rouvrir ce créneau seulement", page)


class HorizonAdviceTests(Base):
    def setUp(self):
        super().setUp()
        settings = SiteSettings.load()
        settings.booking_horizon_days = 30
        settings.save()
        today = timeutils.local_today()
        # Un mardi (horaires d'Alice) au-delà des 30 jours.
        self.far_day = today + dt.timedelta(days=60 + (1 - (today + dt.timedelta(days=60)).weekday()) % 7)
        self.horizon = today + dt.timedelta(days=30)
        self.login(self.prof_alice)

    def test_page_des_actions(self):
        page = self.text(self.actions(self.alice, jour=self.far_day.isoformat(), heure="14:30"))
        self.assertIn(f"Les réservations sont ouvertes jusqu'au {timeutils.format_day(self.horizon)}", page)
        opens = self.far_day - dt.timedelta(days=30)
        self.assertIn(f"Ce jour-là le sera à partir du {timeutils.format_day(opens)}", page)
        self.assertNotIn("ajoutez d'abord des créneaux ponctuels", page)
        self.assertNotIn(reverse("staff:booking_create"), page)
        # Aide des ouvertures : leurs créneaux ne seront proposés qu'à partir de cette date.
        self.assertIn(f"Ces créneaux ne seront proposés qu'à partir du {timeutils.format_day(opens)}", page)
        self.assertNotIn("Des créneaux en plus, proposés à toutes les familles.", page)

    def test_agenda_dit_jusqu_a_quand(self):
        monday = timeutils.monday_of(self.far_day)
        response = self.client.get(reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": self.alice.pk})
        page = self.text(response)
        self.assertIn(f"Les réservations sont ouvertes jusqu'au {timeutils.format_day(self.horizon)}", page)
        self.assertNotIn("event-status event-free", page)
        # Semaine dans l'horizon : rien n'est dit.
        self.assertNotIn("Les réservations sont ouvertes jusqu'au", self.text(self.agenda(self.alice)))


# ---------------------------------------------------------------------------
# 3. Rouvrir : le nom de l'action dit ce qui sera rouvert
# ---------------------------------------------------------------------------


class ReopenNamesTests(Base):
    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)

    def labels(self, response):
        page = self.text(response)
        return re.findall(r'<a class="button[^"]*" href="[^"]*">\s*<svg.*?</svg> ([^<]+)', page, re.S), page

    def test_heure_hors_des_horaires_dans_une_longue_fermeture(self):
        """Fermeture du mardi 09:30 au mercredi 00:00, clic à 20:00 (hors des horaires) : pas de « Rouvrir ce
        créneau », qui supprimerait toute la fermeture ; « Rouvrir toute la période fermée », avec la période."""
        closure = self.closure(self.at(9, 30), self.at(0, day=self.day + dt.timedelta(days=1)))
        labels, page = self.labels(self.actions(self.alice, heure="20:00"))
        self.assertNotIn("Rouvrir ce créneau", labels)
        self.assertIn("Rouvrir toute la période fermée", labels)
        self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)
        self.assertIn("Fermeture : de 09:30 à la fin de la journée.", page)
        self.assertIn('<span class="sr-only"> (de 09:30 à la fin de la journée)</span>', page)

    def test_creneau_dans_une_fermeture_plus_grande(self):
        self.closure(self.at(9, 30), self.at(0, day=self.day + dt.timedelta(days=1)))
        labels, _page = self.labels(self.actions(self.alice, heure="14:00"))
        self.assertIn("Rouvrir ce créneau seulement", labels)
        self.assertIn("Rouvrir toute la période fermée", labels)
        self.assertNotIn("Rouvrir ce créneau", labels)

    def test_fermeture_exactement_le_creneau(self):
        closure = self.closure(self.at(14), self.at(14, 30))
        labels, page = self.labels(self.actions(self.alice, heure="14:00"))
        self.assertIn("Rouvrir ce créneau", labels)
        self.assertNotIn("Rouvrir toute la période fermée", labels)
        self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)

    def test_fermeture_plus_petite_que_le_creneau(self):
        self.closure(self.at(14), self.at(14, 15))
        labels, page = self.labels(self.actions(self.alice, heure="14:00"))
        self.assertNotIn("Rouvrir ce créneau", labels)
        self.assertIn("Rouvrir toute la période fermée", labels)
        self.assertIn("Fermeture : de 14:00 à 14:15.", page)

    def test_journee_fermee_en_deux_morceaux(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        self.closure(day_start, self.at(9))
        self.closure(self.at(9), day_end)
        labels, _page = self.labels(self.actions(self.alice, heure="14:00"))
        self.assertNotIn("Fermer ce jour-là", labels)
        labels, _page = self.labels(self.actions(self.alice))
        self.assertNotIn("Fermer ce jour-là", labels)
        self.assertEqual(labels.count("Rouvrir toute la période fermée"), 2)

    def test_rendez_vous_garde_dans_le_creneau_rouvert(self):
        self.closure(self.at(9), self.at(18))
        self.booking(self.alice, self.at(14), confirm_by=None)
        page = self.text(self.actions(self.alice, heure="14:00"))
        self.assertIn("Rouvrir ce créneau seulement", page)
        self.assertIn("le rendez-vous qui l'occupe est gardé", page)


# ---------------------------------------------------------------------------
# 4. Morceaux de fermeture écrits jour par jour ; confirmation de réouverture
# ---------------------------------------------------------------------------


class ClosurePiecesTests(Base):
    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)

    def test_periodes_ecrites_jour_par_jour(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        self.closure(day_start, self.at(9))
        self.closure(self.at(9, 30), day_end)
        page = self.text(self.agenda(self.alice))
        day = timeutils.format_day(self.day, with_year=False)
        day = day[:1].upper() + day[1:]
        self.assertIn(f"{day}, du début de la journée à 09:00", page)
        self.assertIn(f"{day}, de 09:30 à la fin de la journée", page)
        self.assertNotIn("à 00:00", page)
        self.assertNotIn("de 00:00", page)
        # Le premier morceau ne touche aucune heure d'ouverture : la liste le dit.
        self.assertEqual(page.count("Aucun horaire concerné cette semaine."), 1)

    def test_confirmation_de_la_reouverture(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        closure = self.closure(day_start, day_end)
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        params = {"debut": self.at(14).isoformat(), "fin": self.at(14, 30).isoformat()}
        page = self.text(self.client.get(url, params))
        day = timeutils.format_day(self.day)
        self.assertIn(f"Le reste de la fermeture est gardé. Fermeture actuelle : {day} (journée entière).", page)
        self.assertNotIn("((", page.replace(" ", ""))
        self.assertIn("Ce créneau sera de nouveau proposé aux familles", page)

    def test_confirmation_avec_un_rendez_vous_garde(self):
        closure = self.closure(self.at(9), self.at(18))
        self.booking(self.alice, self.at(9), confirm_by=None)
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        params = {"debut": self.at(9).isoformat(), "fin": self.at(9, 30).isoformat()}
        page = self.text(self.client.get(url, params))
        self.assertIn("Un rendez-vous occupe ce créneau", page)
        self.assertNotIn("Ce créneau sera de nouveau proposé aux familles", page)
        response = self.client.post(url, params, follow=True)
        self.assertIn("Un rendez-vous occupe ce créneau", " ".join(self.messages_of(response)))

    def test_confirmation_avec_un_creneau_personnel_bloquant(self):
        closure = self.closure(self.at(9), self.at(18))
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(14), ends_at=self.at(15), title="Réunion", created_by=self.admin
        )
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        params = {"debut": self.at(14).isoformat(), "fin": self.at(14, 30).isoformat()}
        page = self.text(self.client.get(url, params))
        self.assertIn("Un créneau personnel qui bloque les réservations occupe ce créneau", page)

    def test_disponibilites_sans_minuit(self):
        """La page Disponibilités écrit aussi les périodes sans « 00:00 »."""
        self.closure(self.at(9, 30), self.at(0, day=self.day + dt.timedelta(days=1)))
        response = self.client.get(reverse("administration:availability"), {"prof": self.alice.pk})
        page = self.text(response)
        self.assertIn("de 09:30 à la fin de la journée", page)
        self.assertNotIn("à 00:00", page)


# ---------------------------------------------------------------------------
# 5. Retour du focus (script) et semaine passée
# ---------------------------------------------------------------------------


class FocusScriptTests(Base):
    def script(self):
        return open(finders.find("staff/agenda.js"), encoding="utf-8").read()

    def test_lien_ajouter_retrouve_par_sa_date(self):
        script = self.script()
        self.assertNotIn("addLinks[columns.indexOf(column)]", script)
        self.assertIn("getAttribute('data-day-add') === day", script)
        self.assertIn("addLinkOf(column.getAttribute('data-day'))", script)
        # Jour passé (sans lien « Ajouter ») : le clic ne fait rien ; à défaut, le focus revient au cadre de la
        # grille (focalisable).
        self.assertIn("if (!addLink) return;", script)
        self.assertIn("addLink || frame", script)
        self.assertIn("body.closest('.agenda-scroll')", script)

    def test_liens_ajouter_portent_leur_date(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda(self.alice))
        dates = re.findall(r'class="agenda-day-add"[^>]*data-day-add="(\d{4}-\d{2}-\d{2})"', page)
        monday = self.monday
        self.assertEqual(dates, [(monday + dt.timedelta(days=offset)).isoformat() for offset in range(7)])
        self.assertIn('class="agenda-scroll ', page)
        self.assertIn('tabindex="0" role="region"', page)

    def test_semaine_en_cours_jours_passes_marques(self):
        self.login(self.prof_alice)
        today = timeutils.local_today()
        monday = timeutils.monday_of(today)
        page = self.text(
            self.client.get(reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": self.alice.pk})
        )
        past = (today - monday).days
        self.assertEqual(page.count("agenda-day-column is-past"), past)
        self.assertEqual(len(re.findall(r'class="agenda-day-add"', page)), 7 - past)
        self.assertIn("data-actions-url=", page)


class PastWeekTests(Base):
    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)
        self.past_monday = timeutils.monday_of(timeutils.local_today()) - dt.timedelta(days=14)

    def past_week(self):
        return self.text(
            self.client.get(reverse("staff:agenda"), {"semaine": self.past_monday.isoformat(), "prof": self.alice.pk})
        )

    def test_semaine_passee_vide(self):
        # La grille reste affichée (version 0.7.0-rc7), mais rien ne s'ajoute à une semaine passée.
        page = self.past_week()
        self.assertIn("Aucun rendez-vous cette semaine", page)
        self.assertIn("agenda-grid-body", page)
        self.assertNotIn("choisissez « Ajouter » sous le nom d'un jour", page)
        self.assertNotIn("data-day-add", page)
        self.assertNotIn("data-actions-url", page)

    def test_semaine_passee_avec_un_rendez_vous(self):
        self.booking(self.alice, timeutils.aware(self.past_monday + dt.timedelta(days=1), dt.time(10)))
        page = self.past_week()
        self.assertIn("agenda-grid-body", page)
        self.assertNotIn("data-actions-url", page)  # aucun clic sur les heures
        self.assertNotIn("cliquez sur l'heure dans la grille", page)

    def test_semaine_a_venir_vide_garde_la_grille(self):
        self.alice.weekly_availabilities.all().delete()
        page = self.text(self.agenda(self.alice))
        self.assertIn("agenda-grid-body", page)
        self.assertIn("choisissez « Ajouter » sous le nom d'un jour", page)


# ---------------------------------------------------------------------------
# 6. Journal de sécurité
# ---------------------------------------------------------------------------


class JournalTests(Base):
    def test_refus_note_avec_le_professeur_et_ecrit_en_francais(self):
        self.login(self.prof_bruno)
        self.actions(self.alice, heure="10:00")
        event = SecurityEvent.objects.get(kind="staff_action_refused", user=self.prof_bruno)
        self.assertEqual(event.detail, {"action": "agenda_actions", "teacher": self.alice.pk})
        self.login(self.reader)
        self.actions(self.alice, heure="10:00")
        event = SecurityEvent.objects.get(kind="staff_action_refused", user=self.reader)
        self.assertEqual(event.detail["teacher"], self.alice.pk)
        self.login(self.admin)
        page = self.text(self.client.get(reverse("administration:security")))
        self.assertIn(f"Action{NBSP}: actions sur l'agenda d'un professeur qu'il ne gère pas", page)
        self.assertNotIn("agenda_actions", page)

    def test_professeur_illisible_non_note(self):
        self.login(self.reader)
        self.actions(prof=None, heure="10:00")
        self.client.get(reverse("staff:agenda_actions"), {"prof": "x' or 1=1"})
        for event in SecurityEvent.objects.filter(kind="staff_action_refused", user=self.reader):
            self.assertNotIn("teacher", event.detail)

    def test_libelle_du_journal(self):
        security.log_event("staff_action_refused", None, user=self.reader, action="agenda_actions", teacher=1)
        self.login(self.admin)
        page = self.text(self.client.get(reverse("administration:security")))
        self.assertIn("actions sur l'agenda d'un professeur qu'il ne gère pas", page)


# ---------------------------------------------------------------------------
# 7. Page des actions : erreurs, phrase du moment passé
# ---------------------------------------------------------------------------


class ActionsFormErrorsTests(Base):
    def test_agent_d_un_seul_agenda_erreur_en_texte(self):
        self.login(self.prof_bruno)
        page = self.text(self.actions(self.alice, heure="10:00"))
        self.assertIn("Vous ne pouvez pas modifier l'agenda de ce professeur.", page)
        self.assertNotIn('href="#moment_prof"', page)
        self.assertNotIn('id="moment_prof"', page)

    def test_plusieurs_agendas_choisir_un_professeur(self):
        self.login(self.manager)
        # Ouverture depuis la vue « Tous les professeurs » : le choix est demandé, sans message d'erreur.
        page = self.text(self.actions(heure="15:00"))
        self.assertNotIn("Choisissez un professeur.", page)
        self.assertIn('<input type="hidden" name="choisir" value="1">', page)
        # « Voir les actions » sans professeur : le message le dit, relié à la liste.
        page = self.text(self.actions(heure="15:00", choisir="1"))
        self.assertIn("Choisissez un professeur.", page)
        self.assertIn('href="#moment_prof"', page)
        self.assertIn('id="moment_prof"', page)
        self.assertIn('aria-invalid="true"', page)
        # Professeur choisi : pas d'erreur.
        page = self.text(self.actions(self.alice, heure="15:00", choisir="1"))
        self.assertNotIn("Choisissez un professeur.", page)
        self.assertIn("Que voulez-vous faire", page)

    def test_identifiants_distincts_de_ceux_de_l_agenda(self):
        """Dans la boîte de dialogue, le formulaire des actions côtoie les filtres de l'agenda (« id_prof ») : ses
        champs ont leurs propres identifiants, pour que chaque étiquette désigne le bon champ."""
        self.login(self.manager)
        agenda = self.text(self.agenda())
        self.assertIn('id="id_prof"', agenda)
        fragment = self.text(self.actions(heure="15:00", fragment="1"))
        for name in ("prof", "jour", "heure"):
            with self.subTest(name=name):
                self.assertIn(f'id="moment_{name}"', fragment)
                self.assertIn(f'for="moment_{name}"', fragment)
                self.assertNotIn(f'id="id_{name}"', fragment)

    def test_professeur_qui_gere_plusieurs_agendas_par_defaut_le_sien(self):
        self.login(self.prof_carla)
        page = self.text(self.actions(heure="15:00", choisir="1"))
        self.assertNotIn("Choisissez un professeur.", page)

    def test_phrase_du_moment_passe(self):
        self.login(self.prof_alice)
        past = timeutils.local_today() - dt.timedelta(days=1)
        page = self.text(self.actions(self.alice, jour=past.isoformat(), heure="10:00"))
        self.assertIn(
            f"Ce moment est passé{NBSP}: vous pouvez voir ce qui s'y trouve, mais vous ne pouvez plus rien y ajouter.",
            page,
        )


# ---------------------------------------------------------------------------
# 8. Créneau bloqué par un créneau personnel : saisie directe
# ---------------------------------------------------------------------------


class PersonalBlockedSlotTests(Base):
    def setUp(self):
        super().setUp()
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(15), ends_at=self.at(16), title="Réunion pédagogique",
            created_by=self.admin,
        )
        self.login(self.prof_alice)

    def test_saisie_directe_proposee(self):
        response = self.actions(self.alice, heure="15:00")
        page = plain(self.text(response))
        self.assertIn("Nouveau rendez-vous sur ce créneau (confirmation demandée)", page)
        self.assertIn("le créneau personnel « Réunion pédagogique » bloque cette heure", page)
        moment = timeutils.to_local(self.at(15)).isoformat()
        self.assertIn(f"creneau={moment}", page)
        # La saisie s'ouvre avec ce créneau déjà coché, marqué « Personnel » (confirmation demandée).
        link = unescape(re.search(r'href="(/gestion/reservations/nouveau/[^"]+)"', self.text(response)).group(1))
        create = self.text(self.client.get(link))
        self.assertRegex(create, rf'value="{re.escape(moment)}"( id="id_creneau")? checked')
        self.assertIn("Personnel", create)

    def test_toute_la_journee_bloquee(self):
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(9), ends_at=self.at(18), title="Stage", created_by=self.admin
        )
        page = self.text(self.actions(self.alice))
        self.assertIn("Nouveau rendez-vous ce jour-là (confirmation demandée)", page)
        self.assertIn("bloqués par un créneau personnel", page)
        self.assertNotIn("ajoutez d'abord une ouverture", page)


# ---------------------------------------------------------------------------
# 9. Nuit du changement d'heure d'octobre
# ---------------------------------------------------------------------------


class ClockChangeNightTests(Base):
    def setUp(self):
        super().setUp()
        settings = SiteSettings.load()
        settings.booking_horizon_days = 730
        settings.save()
        self.dst_day = next_clock_change(10)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=timeutils.aware(self.dst_day, dt.time(1)),
            ends_at=timeutils.aware(self.dst_day, dt.time(5)),
        )
        self.login(self.prof_alice)

    def test_liste_regroupee_dans_l_ordre_des_instants(self):
        monday = timeutils.monday_of(self.dst_day)
        response = self.client.get(
            reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": self.alice.pk, "vue": "liste"}
        )
        day = next(day for day in response.context["grid"].days if day.date == self.dst_day)
        self.assertEqual(len(day.entries), 1)
        entry = day.entries[0]
        self.assertTrue(entry.is_free_range)
        self.assertEqual(entry.count, 10)  # cinq heures réelles, de 01:00 à 05:00
        self.assertEqual((timeutils.format_time(entry.starts_at), timeutils.format_time(entry.ends_at)),
                         ("01:00", "05:00"))

    def test_pas_de_fermeture_preremplie_dans_l_heure_repetee(self):
        slots = availability_slots(self.alice, self.dst_day)
        repeated = [slot for slot in slots if timeutils.format_time(slot.starts_at) == "02:30"]
        self.assertEqual(len(repeated), 2)
        for slot in repeated:
            url = agenda_edit.actions_url(self.alice.pk, self.dst_day, moment=slot.starts_at)
            page = plain(self.text(self.client.get(url)))
            with self.subTest(slot=slot.starts_at.isoformat()):
                self.assertNotIn("Fermer ce créneau", page)
                self.assertNotIn("debut=02:30", page)
                self.assertIn("Ce créneau tombe pendant le changement d'heure et ne peut pas être fermé seul.", page)
                self.assertIn("Fermer ce jour-là", page)
                # Saisie d'un rendez-vous : l'instant exact, sans ambiguïté.
                self.assertIn(f"creneau={timeutils.to_local(slot.starts_at).isoformat()}", page)

    def test_fermeture_preremplie_hors_du_changement_d_heure(self):
        slot = next(s for s in availability_slots(self.alice, self.dst_day) if timeutils.format_time(s.starts_at)
                    == "04:00")
        page = plain(self.text(self.client.get(agenda_edit.actions_url(self.alice.pk, self.dst_day,
                                                                       moment=slot.starts_at))))
        self.assertIn("Fermer ce créneau", page)
        self.assertIn("debut=04:00&fin=04:30", page)


def availability_slots(teacher, day):
    from core.services import availability

    return availability.free_slots(teacher, day)


class PeriodWordsTests(Base):
    """Périodes écrites jour par jour : minuit n'apparaît jamais en « 00:00 »."""

    def test_liste_de_la_semaine(self):
        from staff.prioritaires import period_phrase, period_text

        day = timeutils.format_day(self.day, with_year=False)
        next_day = timeutils.format_day(self.day + dt.timedelta(days=1), with_year=False)
        start, end = timeutils.day_bounds(self.day)
        tomorrow_end = timeutils.day_bounds(self.day + dt.timedelta(days=1))[1]
        later = self.at(10, day=self.day + dt.timedelta(days=1))
        cases = [
            ((self.at(14), self.at(17)), f"{day.capitalize()}, de 14:00 à 17:00", f"du {day}, de 14:00 à 17:00"),
            ((start, end), f"{day.capitalize()} (journée entière)", f"du {day} (journée entière)"),
            (
                (start, self.at(9)),
                f"{day.capitalize()}, du début de la journée à 09:00",
                f"du {day}, du début de la journée à 09:00",
            ),
            (
                (self.at(9, 30), end),
                f"{day.capitalize()}, de 09:30 à la fin de la journée",
                f"du {day}, de 09:30 à la fin de la journée",
            ),
            (
                (start, tomorrow_end),
                f"Du {day} au {next_day} (journées entières)",
                f"du {day} au {next_day} (journées entières)",
            ),
            (
                (self.at(9, 30), tomorrow_end),
                f"Du {day} à 09:30 jusqu'à la fin du {next_day}",
                f"du {day} à 09:30 jusqu'à la fin du {next_day}",
            ),
            ((self.at(14), later), f"Du {day} à 14:00 au {next_day} à 10:00", f"du {day} à 14:00 au {next_day} à 10:00"),
        ]
        for (first, last), text, phrase in cases:
            with self.subTest(text=text):
                self.assertEqual(period_text(first, last), text)
                self.assertEqual(period_phrase(first, last), phrase)

    def test_fenetre_des_actions(self):
        start, end = timeutils.day_bounds(self.day)
        next_day = timeutils.format_day(self.day + dt.timedelta(days=1), with_year=False)
        day = timeutils.format_day(self.day, with_year=False)
        tomorrow_end = timeutils.day_bounds(self.day + dt.timedelta(days=1))[1]
        self.assertEqual(agenda_edit._period(start, self.at(9)), "du début de la journée à 09:00")
        self.assertEqual(agenda_edit._period(self.at(9, 30), end), "de 09:30 à la fin de la journée")
        self.assertEqual(agenda_edit._period(start, end), f"toute la journée du {day}")
        self.assertEqual(
            agenda_edit._period(self.at(9, 30), tomorrow_end), f"du {day} à 09:30 jusqu'à la fin du {next_day}"
        )
        self.assertEqual(agenda_edit._period(start, tomorrow_end), f"du {day} au {next_day} inclus")
