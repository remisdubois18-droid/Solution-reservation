"""Corrections après la revue finale de la 0.5.0 (espace agents).

- Créneau personnel demandé dans un agenda que l'agent ne gère pas (requête forgée) : refus noté au journal.
- « Nouveau rendez-vous » de la barre d'outils : reprend le professeur et la semaine affichés.
- Créneau personnel lancé depuis un créneau libre : fin préremplie à la fin de ce créneau.
- Noms lus des cases qui reprennent les mots visibles ; texte visible caché aux aides techniques en lecture seule.
- Détail d'un rendez-vous prioritaire : la question n'est plus l'intitulé d'une ligne (débordement à 320 px).
"""

import datetime as dt
import re
from html import unescape
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import reverse

from core import teacher_colors, timeutils
from core.models import PersonalSlot, SecurityEvent
from staff import agenda_edit
from staff.display import BookingRow
from staff.tests.test_agenda_modifiable import AgendaEditBase, next_clock_change
from staff.tests.test_creneaux_personnels import PersonalStaffBase


class CreneauPersonnelForgeTests(PersonalStaffBase):
    def refusals(self):
        return list(SecurityEvent.objects.filter(kind="staff_action_refused", detail__action="personal_slot_add"))

    def test_professeur_dans_l_agenda_d_un_collegue(self):
        self.login(self.prof_bruno)
        response = self.add(prof=self.alice.pk)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Vous ne pouvez pas ajouter de créneau dans l'agenda de ce professeur", self.text(response))
        self.assertFalse(PersonalSlot.objects.exists())
        [event] = self.refusals()
        self.assertEqual(event.user, self.prof_bruno)
        self.assertEqual(event.detail["teacher"], self.alice.pk)
        self.assertNotIn("Réunion", str(event.detail))

    def test_gestionnaire_a_perimetre_restreint(self):
        self.login(self.manager_alice)
        response = self.add(prof=self.bruno.pk)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PersonalSlot.objects.exists())
        [event] = self.refusals()
        self.assertEqual(event.user, self.manager_alice)
        self.assertEqual(event.detail["teacher"], self.bruno.pk)

    def test_numero_illisible_sans_erreur(self):
        self.login(self.manager_alice)
        for value in ("²", "abc", "9" * 12):
            response = self.add(prof=value)
            self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.refusals()), 3)
        self.assertTrue(all("teacher" not in event.detail for event in self.refusals()))
        self.assertFalse(PersonalSlot.objects.exists())

    def test_agenda_gere_ou_champ_vide_rien_au_journal(self):
        self.login(self.manager_alice)
        self.add(prof="")  # oubli : simple erreur du formulaire
        self.add(prof=self.alice.pk, title="")  # agenda géré, autre erreur
        self.assertEqual(self.refusals(), [])
        self.add()
        self.assertEqual(PersonalSlot.objects.count(), 1)
        self.assertEqual(self.refusals(), [])


# ---------------------------------------------------------------------------
# « Nouveau rendez-vous » et créneau personnel depuis l'agenda
# ---------------------------------------------------------------------------


class NouveauRendezVousTests(AgendaEditBase):
    def new_booking_href(self, response):
        hrefs = re.findall(r'<a class="button small-button" href="([^"]*)">.*?Nouveau rendez-vous</a>',
                           response.content.decode(), re.S)
        self.assertEqual(len(hrefs), 1)
        parts = urlsplit(unescape(hrefs[0]))
        self.assertEqual(parts.path, reverse("staff:booking_create"))
        return {key: values[0] for key, values in parse_qs(parts.query).items()}

    def test_agenda_d_un_professeur_gere(self):
        self.login(self.admin)
        query = self.new_booking_href(self.agenda(self.alice))
        self.assertEqual(query["prof"], str(self.alice.pk))
        self.assertEqual(query["jour"], self.monday.isoformat())
        self.assertEqual(query["next"], self.agenda_url(self.alice))
        # La page de saisie s'ouvre sur ce professeur et cette semaine.
        page = self.text(self.client.get(reverse("staff:booking_create"), query))
        self.assertIn(f'<option value="{self.alice.pk}" selected>', page)
        self.assertNotIn("Choisissez un professeur, puis affichez ses créneaux libres.", page)

    def test_semaine_en_cours_premier_jour_a_venir(self):
        self.login(self.prof_alice)
        today = timeutils.local_today()
        monday = timeutils.monday_of(today)
        response = self.client.get(reverse("staff:agenda"), {"semaine": monday.isoformat()})
        query = self.new_booking_href(response)
        self.assertEqual(query["prof"], str(self.alice.pk))
        self.assertEqual(query["jour"], today.isoformat())

    def test_tous_les_professeurs_choix_dans_la_saisie(self):
        self.login(self.admin)
        query = self.new_booking_href(self.agenda())
        self.assertNotIn("prof", query)
        self.assertNotIn("jour", query)
        self.assertEqual(query["next"], self.agenda_url())

    def test_agenda_en_lecture_seule_propose_ce_professeur(self):
        # Version 0.7.0-rc3 : Carla gère l'agenda d'Alice et consulte celui de Bruno. Depuis l'agenda de Bruno,
        # la saisie s'ouvre sur Bruno (créneau libre seulement), sans repasser par l'accueil.
        self.login(self.prof_carla)
        response = self.agenda(self.bruno)
        self.assertEqual(response.status_code, 200)
        query = self.new_booking_href(response)
        self.assertEqual(query["prof"], str(self.bruno.pk))
        page = self.text(self.client.get(reverse("staff:booking_create"), query))
        self.assertIn(f'<option value="{self.bruno.pk}" selected>', page)
        self.assertIn("vous pouvez y enregistrer un rendez-vous sur un créneau libre", page)


class FinDuCreneauPersonnelTests(AgendaEditBase):
    def personal_link(self, response):
        for href in re.findall(r'href="([^"]*)"', response.content.decode()):
            parts = urlsplit(unescape(href))
            if parts.path == reverse("staff:personal_slot_add"):
                return {key: values[0] for key, values in parse_qs(parts.query).items()}
        self.fail("aucun lien « Ajouter un créneau personnel »")

    def test_creneau_libre_de_30_minutes_avant_un_rendez_vous(self):
        self.booking(self.alice, self.at(15))
        self.login(self.admin)
        moment = timeutils.to_local(self.at(14, 30))
        query = self.personal_link(self.actions(self.alice, creneau=moment.isoformat()))
        self.assertEqual((query["debut"], query["fin"]), ("14:30", "15:00"))

    def test_clic_sur_une_heure_garde_une_heure(self):
        self.login(self.admin)
        query = self.personal_link(self.actions(self.alice, heure="14:30"))
        self.assertEqual((query["debut"], query["fin"]), ("14:30", "15:30"))

    def test_ajouter_d_un_jour_sans_heure(self):
        self.login(self.admin)
        query = self.personal_link(self.actions(self.alice))
        self.assertNotIn("debut", query)
        self.assertNotIn("fin", query)

    def test_fin_jamais_apres_le_rendez_vous_suivant(self):
        start = self.at(14)
        slot = SimpleNamespace(starts_at=start, ends_at=start + dt.timedelta(minutes=45))
        booking = SimpleNamespace(starts_at=start + dt.timedelta(minutes=30))
        self.assertEqual(agenda_edit._personal_end(start, [slot], [booking]), booking.starts_at)
        self.assertEqual(agenda_edit._personal_end(start, [slot], []), slot.ends_at)
        # Pas de créneau qui commence à ce moment : une heure, ou jusqu'au rendez-vous suivant.
        self.assertEqual(agenda_edit._personal_end(start, [], []), start + dt.timedelta(hours=1))
        self.assertEqual(agenda_edit._personal_end(start, [], [booking]), booking.starts_at)
        self.assertIsNone(agenda_edit._personal_end(None, [slot], []))

    def test_nuit_du_passage_a_l_heure_d_hiver(self):
        # Créneau qui enjambe le changement d'heure : la fin préremplie est l'heure affichée de la fin du créneau.
        day = next_clock_change(10)
        start = timeutils.aware(day, dt.time(1, 30))

        def prefilled(real_hours):
            end = timeutils.to_local(start.astimezone(dt.timezone.utc) + dt.timedelta(hours=real_hours))
            slot = SimpleNamespace(starts_at=start, ends_at=end)
            result = agenda_edit.MomentActions(teacher=self.alice, day=day, moment=start)
            agenda_edit._personal_action(
                result, self.alice, day, start, "", end=agenda_edit._personal_end(start, [slot], [])
            )
            return {k: v[0] for k, v in parse_qs(urlsplit(result.actions[-1].url).query).items()}

        # 01:30 + 3 heures réelles = 03:30 (heure d'hiver) : la fin affichée du créneau.
        self.assertEqual((prefilled(3)["debut"], prefilled(3)["fin"]), ("01:30", "03:30"))
        # 01:30 + 2 heures réelles = 02:30 (heure d'hiver), qui existe deux fois : fin non préremplie.
        self.assertNotIn("fin", prefilled(2))


# ---------------------------------------------------------------------------
# Accessibilité
# ---------------------------------------------------------------------------


def static_text(path):
    return open(finders.find(path), encoding="utf-8").read()


class FenetreResumeDErreursTests(AgendaEditBase):
    def test_script_donne_le_focus_au_resume(self):
        script = static_text("staff/agenda.js")
        self.assertIn("var summary = dialog.querySelector('[data-focus-on-load]');", script)
        self.assertIn("summary.focus();", script)

    def test_fragment_sans_professeur_contient_le_resume(self):
        self.login(self.admin)
        response = self.client.get(
            reverse("staff:agenda_actions"),
            {"prof": "", "jour": self.day.isoformat(), "choisir": "1", "fragment": "1"},
        )
        page = self.text(response)
        self.assertIn('<h2 id="booking-dialog-title" tabindex="-1">', page)
        self.assertIn("data-focus-on-load", page)
        self.assertIn("Choisissez un professeur.", page)


class CouleursChoisiesTests(SimpleTestCase):
    def test_forme_visible_avec_une_couleur_foncee(self):
        # Couleur foncée : la bordure a la couleur du fond ; le fond s'arrête sous la bordure, les vides des tirets et
        # des pointillés laissent voir la grille.
        for color in ("#000000", "#8b5d81", "#767676"):
            colors = teacher_colors.case_colors(color)
            self.assertEqual(colors["edge"], colors["fill"], color)
        css = static_text("staff/staff.css")
        own = css[css.index("Agenda personnalisé"):css.index("Statut masqué dans les cases")]
        self.assertEqual(own.count("background-clip:padding-box"), 2)

    def test_couleur_claire_bordure_a_3_sur_le_fond_des_pages(self):
        for color in ("#ffff00", "#ffffe0", "#ffffff", "#e0f7ff"):
            colors = teacher_colors.case_colors(color)
            for background in ("#ffffff", "#faf8fa", "#f7f6f2"):
                with self.subTest(color=color, background=background):
                    self.assertGreaterEqual(teacher_colors.contrast_ratio(colors["edge"], background), 3.0)

    def test_boutons_ajouter_bordure_a_3(self):
        css = static_text("staff/staff.css")
        block = css[css.index(".agenda-day-add {"):css.index(".agenda-day-add:hover")]
        self.assertIn("border:1px solid var(--faint)", block)
        self.assertIn(".button.quiet.agenda-list-add {\n  border-color:var(--faint);", css)
        self.assertGreaterEqual(teacher_colors.contrast_ratio("#858089", "#ffffff"), 3.0)  # --faint


class NomsLusTests(PersonalStaffBase):
    def test_creneau_personnel_bloque(self):
        slot = self.personal()
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertIn(f"créneau personnel « {slot.title} » · bloqué (bloque les réservations)", page)

    def test_simple_note(self):
        self.personal(blocks=False)
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertIn("· note (simple note, réservations possibles)", page)

    def test_rendez_vous_remplacable_reprend_la_date_courte(self):
        row = SimpleNamespace(replaceable_until=timeutils.aware(self.day, dt.time(14, 30)))
        short = BookingRow.replaceable_short.fget(row)
        self.assertRegex(short, r"^jusqu'au \d\d/\d\d 14:30$")


class LectureSeuleTests(PersonalStaffBase):
    def test_creneaux_libres_et_fermes_lus_une_fois(self):
        from core.models import AvailabilityException

        AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=self.at(17), ends_at=self.at(18)
        )
        self.login(self.reader)
        page = self.text(self.agenda(self.alice))
        # Version 0.7.0-rc3 : le lecteur peut saisir un rendez-vous sur un créneau libre. Le créneau devient un
        # lien dont le nom lu dit tout. Depuis l'audit du 21 décembre 2026 (constat ACC-02) : ce nom est le texte
        # visible, puis une seule phrase sr-only de précisions, qui ne répète pas l'heure déjà lue.
        free = re.search(r'<a class="agenda-event agenda-free-slot[^>]*>.*?</a>', page, re.S).group(0)
        self.assertNotIn("aria-label=", free.split(">", 1)[0])
        tails = re.findall(r'<span class="sr-only">([^<]*)</span>', free)
        self.assertEqual(len(tails), 1, free)
        self.assertIn("créneau libre, proposé aux familles", tails[0])
        self.assertTrue(tails[0].endswith(", saisir un rendez-vous"))
        self.assertNotRegex(tails[0], r"\d\d:\d\d")
        self.assertNotIn("data-booking-link", free)
        closed = re.search(r'<span class="agenda-event agenda-closure.*?class="sr-only"', page, re.S).group(0)
        self.assertIn('<span class="event-head" aria-hidden="true">', closed)

    def test_agent_qui_gere_garde_le_texte_visible_lu(self):
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertNotIn('aria-hidden="true"><span class="event-time">', page)


class AideNomDuProfesseurTests(PersonalStaffBase):
    def test_aide_sous_la_case(self):
        self.login(self.admin)
        page = self.text(self.client.get(reverse("staff:agenda_display")))
        self.assertIn("seule la couleur de chaque professeur le distingue", page)
        self.assertIn('aria-describedby="id_show_teacher_helptext"', page)
