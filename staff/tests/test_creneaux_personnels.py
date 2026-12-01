"""Créneaux personnels dans l'espace agents : agenda, ajout, détail, modification, suppression, saisie et déplacement.

- Vus seulement des agents qui voient l'agenda (lecture seule s'ils ne le gèrent pas) ; 404 hors du périmètre.
- Ajoutés, modifiés, supprimés par un agent qui gère l'agenda (403 sinon), en POST avec le jeton CSRF, journalisés
  (sans le titre ni la note).
- « Bloquer les réservations » coché par défaut ; posé sur des rendez-vous, il les liste et demande une confirmation,
  sans jamais les annuler.
- Saisie et déplacement d'un rendez-vous sur un créneau bloqué : l'agent est prévenu et peut confirmer.
- Jamais visibles des familles (pages publiques, version intégrée, lien personnel).
"""

import datetime as dt
import pathlib
import re
from html import unescape
from urllib.parse import quote, urlencode

from django.test import Client
from django.urls import reverse

from core import timeutils
from core.models import Booking, PersonalSlot, SecurityEvent
from core.services import tokens
from core.tests.factories import make_booking, make_user, next_weekday
from staff.tests.helpers import Role, StaffTestCase

TITLE = "Réunion pédagogique"


def last_sunday(year, month):
    day = dt.date(year, month, 31)
    return day - dt.timedelta(days=(day.weekday() - 6) % 7)


def next_clock_change(month):
    """Prochain changement d'heure à venir : dernier dimanche de mars (3, heure d'été) ou d'octobre (10, hiver)."""
    today = timeutils.local_today()
    day = last_sunday(today.year, month)
    return day if day > today else last_sunday(today.year + 1, month)


class PersonalStaffBase(StaffTestCase):
    def setUp(self):
        super().setUp()
        # Alice a des horaires le mardi et le mercredi de 9 h à 18 h (StaffTestCase).
        self.tuesday = next_weekday(1, hour=9, weeks_ahead=2)
        self.day = timeutils.to_local(self.tuesday).date()
        self.monday = timeutils.monday_of(self.day)

    def at(self, hour, minute=0, day=None):
        return timeutils.aware(day or self.day, dt.time(hour, minute))

    def personal(self, teacher=None, start=None, end=None, blocks=True, title=TITLE, note=""):
        start = start or self.at(15)
        return PersonalSlot.objects.create(
            teacher=teacher or self.alice, starts_at=start, ends_at=end or start + dt.timedelta(hours=1),
            title=title, note=note, blocks_bookings=blocks, created_by=self.admin,
        )

    def text(self, response):
        return unescape(response.content.decode())

    def agenda(self, prof=None, **query):
        params = {"semaine": self.monday.isoformat(), "prof": "" if prof is None else prof.pk}
        params.update(query)
        return self.client.get(reverse("staff:agenda"), params)

    def form_data(self, **overrides):
        data = {
            "prof": self.alice.pk,
            "date": self.day.isoformat(),
            "start_time": "15:00",
            "end_time": "16:00",
            "title": TITLE,
            "note": "",
            "blocks_bookings": "on",
        }
        data.update(overrides)
        return {key: value for key, value in data.items() if value is not None}

    def add(self, **overrides):
        return self.client.post(reverse("staff:personal_slot_add"), self.form_data(**overrides))


class AgendaTests(PersonalStaffBase):
    def test_affiche_dans_la_grille_et_la_liste(self):
        slot = self.personal()
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        case = self.case(page)
        self.assertIn(TITLE, case)
        self.assertIn('<span class="event-kind">Personnel</span>', case)
        self.assertIn(TITLE, page)
        self.assertIn("Créneau personnel · bloque les réservations", page)  # vue Liste
        self.assertIn(reverse("staff:personal_slot_detail", args=[slot.pk]), page)
        self.assertIn('data-dialog-label="Détail du créneau personnel"', page)
        self.assertIn("1 créneau personnel", page)
        self.assertIn("0 rendez-vous affiché", page)
        self.assertNotIn("Aucun rendez-vous cette semaine", page)

    def case(self, page):
        """Case du créneau personnel dans la grille."""
        return re.search(r'<a class="agenda-event agenda-personal.*?</a>', page, re.S).group(0)

    def mark_of(self, case):
        """Mention écrite à côté de l'heure (première ligne de la case), sans l'icône."""
        head = re.search(r'<span class="event-head">(.*?)</span></span>\s*<strong>', case, re.S).group(1)
        mark = re.search(r'<span class="event-status event-personal">(.*)', head, re.S).group(1)
        return re.sub(r"<svg.*?</svg>", "", mark, flags=re.S).strip()

    def test_simple_note_dite_en_texte(self):
        self.personal(blocks=False)
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertEqual(self.mark_of(self.case(page)), "Note")
        self.assertIn("Créneau personnel · simple note", page)
        self.assertNotIn(">Bloqué<", page)

    def test_bloque_ou_note_sur_la_premiere_ligne_avant_le_titre(self):
        """Relecture 1 : « Personnel · bloqué » était écrit sous le titre et coupé (« Personnel · blo… ») dans une case
        d'une heure, caché dans une case de 15 minutes. La mention courte, avec son icône, est maintenant à côté de
        l'heure, comme le statut d'un rendez-vous : elle passe à la ligne plutôt que d'être coupée (staff.css)."""
        # 10 minutes : la case reste compacte même quand la semaine passe à l'échelle « Très grande » (semaine de
        # rendez-vous courts, staff.affichage.AgendaLook.week_scale), où une case de 15 minutes ne l'est plus.
        self.personal(start=self.at(10), end=self.at(10, 10), title="Appel")
        self.login(self.admin)
        case = self.case(self.text(self.agenda(self.alice)))
        self.assertEqual(self.mark_of(case), "Bloqué")
        self.assertIn("compact-event", case)
        body = case.split(">", 1)[1]  # le titre est aussi dans l'info-bulle et le nom lu de la case
        self.assertLess(body.index("Bloqué"), body.index("Appel"))
        self.assertIn('<svg class="icon', case.split("Bloqué")[0].split("event-personal")[1])  # cadenas
        css = (pathlib.Path(__file__).resolve().parents[1] / "static" / "staff" / "staff.css").read_text()
        rule = re.search(r"\.agenda-event \.event-status\.event-personal \{([^}]*)\}", css).group(1)
        self.assertIn("overflow:visible", rule)

    def test_colonne_du_jour_lue_avec_ses_creneaux_personnels(self):
        self.personal()
        self.booking(self.alice, self.at(10))
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertRegex(page, r'class="agenda-day-column" role="group" aria-label="mardi [^"]*, 1 rendez-vous, '
                               r'1 créneau personnel"')
        self.assertIn('aria-label="lundi', page)
        self.assertNotRegex(page, r'aria-label="lundi [^"]*créneau')

    def test_nom_du_professeur_seulement_quand_les_agendas_sont_superposes(self):
        self.personal()
        self.login(self.admin)
        own = self.text(self.agenda(self.alice))
        case = re.search(r'<a class="agenda-event agenda-personal.*?</a>', own, re.S).group(0)
        # Le nom reste dans l'info-bulle et le nom lu par les lecteurs d'écran, pas dans le texte de la case.
        self.assertNotIn("event-teacher", case)
        self.assertNotIn("Alice Martin", case.split(">", 1)[1])
        all_teachers = self.text(self.agenda())
        case = re.search(r'<a class="agenda-event agenda-personal.*?</a>', all_teachers, re.S).group(0)
        self.assertIn('<span class="event-teacher">Alice Martin</span>', case)

    def test_lecteur_voit_en_lecture_seule(self):
        slot = self.personal()
        self.login(self.reader)
        page = self.text(self.agenda(self.alice))
        self.assertIn(TITLE, page)
        self.assertNotIn("Ajouter un créneau personnel", page)
        detail = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk])))
        self.assertIn("Lecture seule", detail)
        self.assertIn("ce créneau est dans l'agenda d'Alice Martin", detail)
        self.assertNotIn(reverse("staff:personal_slot_edit", args=[slot.pk]), detail)
        self.assertNotIn(reverse("staff:personal_slot_delete", args=[slot.pk]), detail)

    def test_professeur_limite_a_son_agenda_ne_voit_pas_celui_des_autres(self):
        slot = self.personal()
        prof = make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        self.login(prof)
        self.assertNotIn(TITLE, self.text(self.client.get(reverse("staff:agenda"), {"semaine": self.monday})))
        response = self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(SecurityEvent.objects.filter(kind="staff_personal_slot_refused", user=prof).exists())

    def test_bouton_d_ajout_selon_les_droits(self):
        self.login(self.prof_alice)
        # Barre de l'agenda : « Ajouter ou modifier › Un créneau personnel » (version 0.7.0-rc2).
        entry = 'data-menu-entry="creneau-personnel"'
        page = self.text(self.agenda(self.alice))
        self.assertIn(entry, page)
        self.assertIn("Un créneau personnel", page)
        self.assertIn(f"{reverse('staff:personal_slot_add')}?", page)
        self.login(self.prof_bruno)
        self.assertNotIn(entry, self.text(self.agenda(self.alice)))
        self.assertIn(entry, self.text(self.agenda()))
        self.login(self.reader)
        self.assertNotIn(entry, self.text(self.agenda()))
        self.assertNotIn("Un créneau personnel", self.text(self.agenda()))

    def test_ne_compte_pas_dans_les_rendez_vous_du_jour(self):
        self.personal()
        self.booking(self.alice, self.at(10))
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertIn("1 rendez-vous affiché", page)
        self.assertIn(f"{timeutils.format_day(self.day)}, 1 rendez-vous", page)


class AddTests(PersonalStaffBase):
    def test_formulaire_prerempli(self):
        self.login(self.admin)
        query = {"prof": self.alice.pk, "jour": self.day.isoformat(), "debut": "15:00", "fin": "16:00"}
        page = self.text(self.client.get(reverse("staff:personal_slot_add"), query))
        self.assertIn('<option value="%s" selected>Alice Martin</option>' % self.alice.pk, page)
        self.assertIn(f'value="{self.day.isoformat()}"', page)
        self.assertIn('value="15:00"', page)
        self.assertRegex(page, r'name="blocks_bookings"[^>]*checked')
        self.assertIn("Les familles ne le voient jamais", page)

    def test_un_seul_agenda_gere(self):
        self.login(self.prof_alice)
        page = self.text(self.client.get(reverse("staff:personal_slot_add")))
        self.assertIn(f'<input type="hidden" name="prof" value="{self.alice.pk}">', page)
        self.assertIn("Agenda d'Alice Martin", page)

    def test_lecteur_refuse(self):
        self.login(self.reader)
        self.assertEqual(self.client.get(reverse("staff:personal_slot_add")).status_code, 403)
        self.assertEqual(self.add().status_code, 403)
        self.assertFalse(PersonalSlot.objects.exists())

    def test_ajout(self):
        self.login(self.manager_alice)
        agenda = f"{reverse('staff:agenda')}?{urlencode({'semaine': '2020-01-06', 'prof': self.alice.pk})}"
        response = self.add(next=agenda)
        slot = PersonalSlot.objects.get()
        expected = f"{reverse('staff:agenda')}?{urlencode({'semaine': self.monday.isoformat(), 'prof': self.alice.pk})}"
        self.assertRedirects(response, expected, fetch_redirect_response=False)
        self.assertEqual((slot.starts_at, slot.ends_at, slot.title), (self.at(15), self.at(16), TITLE))
        self.assertTrue(slot.blocks_bookings)
        self.assertEqual(slot.created_by, self.manager_alice)
        event = SecurityEvent.objects.get(kind="staff_personal_slot_added")
        self.assertEqual(event.user, self.manager_alice)
        self.assertEqual(event.detail["personal_slot"], slot.pk)
        self.assertEqual(event.detail["teacher"], self.alice.pk)
        self.assertTrue(event.detail["blocks_bookings"])
        self.assertNotIn(TITLE, str(event.detail))
        self.assertIn("Créneau personnel ajouté", " ".join(self.messages_of(response)))

    def test_simple_note(self):
        self.login(self.admin)
        self.add(blocks_bookings=None)
        self.assertFalse(PersonalSlot.objects.get().blocks_bookings)

    def test_agenda_non_gere_refuse(self):
        self.login(self.prof_bruno)
        response = self.add(prof=self.alice.pk)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Vous ne pouvez pas ajouter de créneau dans l'agenda de ce professeur", self.text(response))
        self.assertFalse(PersonalSlot.objects.exists())

    def test_erreurs_de_saisie(self):
        self.login(self.admin)
        cases = [
            ({"end_time": "14:00"}, "La fin doit être après le début"),
            ({"title": ""}, "Indiquez un titre court"),
            ({"title": "x" * 81}, "Le titre est limité à 80 caractères"),
            ({"date": "2020-01-07"}, "Ce créneau est déjà passé"),
            ({"note": "a\x07b"}, "La note contient un caractère non autorisé"),
            ({"start_time": "25:00"}, "Cette heure n'est pas valide"),
        ]
        for overrides, message in cases:
            with self.subTest(overrides=overrides):
                response = self.add(**overrides)
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, self.text(response))
                self.assertIn("Erreur", self.text(response).split("</title>")[0])
        self.assertFalse(PersonalSlot.objects.exists())

    def test_heures_inexistantes_au_changement_d_heure(self):
        """Relecture 1 : 02:00–02:30 le jour du passage à l'heure d'été était enregistré sans message, puis affiché
        03:00–03:30. Toute heure de début ou de fin qui n'existe pas ce jour-là est refusée."""
        self.login(self.admin)
        spring = next_clock_change(3)
        for start, end, field in (("02:00", "03:00", "start_time"), ("02:00", "02:30", "start_time"),
                                  ("01:00", "02:30", "end_time")):
            with self.subTest(start=start, end=end):
                response = self.add(date=spring.isoformat(), start_time=start, end_time=end)
                page = self.text(response)
                self.assertEqual(response.status_code, 200)
                self.assertIn(f"Cette heure n'existe pas le {timeutils.format_day(spring)}\u00a0: à 02:00, les "
                              "horloges passent directement à 03:00 (heure d'été). Choisissez une heure avant 02:00 "
                              "ou à partir de 03:00.", page)
                self.assertIn(f'href="#id_{field}"', page)
        self.assertFalse(PersonalSlot.objects.exists())
        self.add(date=spring.isoformat(), start_time="01:00", end_time="03:30")
        slot = PersonalSlot.objects.get()
        utc = dt.timezone.utc
        self.assertEqual(slot.ends_at.astimezone(utc) - slot.starts_at.astimezone(utc), dt.timedelta(hours=1, minutes=30))

    def test_heures_doublees_au_passage_a_l_heure_d_hiver(self):
        """Relecture 1 : 02:30–03:00 le jour du retour à l'heure d'hiver était enregistré pour 1 h 30 réelles (la
        première des deux 02:30). Une heure de début ou de fin qui existe deux fois est refusée."""
        self.login(self.admin)
        autumn = next_clock_change(10)
        for start, end in (("02:30", "03:00"), ("01:00", "02:00"), ("02:00", "02:59")):
            with self.subTest(start=start, end=end):
                page = self.text(self.add(date=autumn.isoformat(), start_time=start, end_time=end))
                self.assertIn(f"Le {timeutils.format_day(autumn)}, les heures de 02:00 à 02:59 reviennent deux fois "
                              "(retour à l'heure d'hiver). Choisissez une heure avant 02:00 ou à partir de 03:00.", page)
        self.assertFalse(PersonalSlot.objects.exists())

    def test_creneau_qui_enjambe_l_heure_doublee_garde_sa_duree_reelle(self):
        self.login(self.admin)
        response = self.add(date=next_clock_change(10).isoformat(), start_time="01:00", end_time="04:00")
        self.assertEqual(response.status_code, 302)
        slot = PersonalSlot.objects.get()
        utc = dt.timezone.utc
        self.assertEqual(slot.ends_at.astimezone(utc) - slot.starts_at.astimezone(utc), dt.timedelta(hours=4))
        self.assertEqual((timeutils.format_time(slot.starts_at), timeutils.format_time(slot.ends_at)), ("01:00", "04:00"))

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        self.login(self.admin, client)
        response = client.post(reverse("staff:personal_slot_add"), self.form_data())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(PersonalSlot.objects.exists())

    def test_rendez_vous_deja_pris_listes_puis_confirmes(self):
        booking = self.booking(self.alice, self.at(15, 30), student_first_name="Inès", student_last_name="Petit")
        self.login(self.admin)
        response = self.add()
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Un rendez-vous est déjà pris sur ces heures", page)  # un seul : singulier (relecture 2)
        self.assertIn("Inès Petit", page)
        self.assertIn("rien n'est annulé", page)
        self.assertIn(f'name="rdv_vus" value="{booking.pk}"', page)
        self.assertNotIn("famille.secrete@example.invalid", page)
        self.assertFalse(PersonalSlot.objects.exists())
        response = self.add(confirmer="1", rdv_vus=str(booking.pk))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(PersonalSlot.objects.exists())
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertIn("1 rendez-vous déjà pris sur ce créneau reste en place", " ".join(self.messages_of(response)))
        self.assertEqual(SecurityEvent.objects.get(kind="staff_personal_slot_added").detail["bookings_under"], 1)

    def test_confirmation_d_une_autre_liste_redemandee(self):
        first = self.booking(self.alice, self.at(15))
        second = self.booking(self.alice, self.at(15, 30))
        self.login(self.admin)
        response = self.add(confirmer="1", rdv_vus=str(first.pk))
        page = self.text(response)
        self.assertIn("La liste a changé depuis votre confirmation", page)
        self.assertIn(f'name="rdv_vus" value="{first.pk},{second.pk}"', page)
        self.assertFalse(PersonalSlot.objects.exists())

    def test_simple_note_sur_un_rendez_vous_sans_avertissement(self):
        self.booking(self.alice, self.at(15))
        self.login(self.admin)
        self.assertEqual(self.add(blocks_bookings=None).status_code, 302)


class DetailTests(PersonalStaffBase):
    def test_page_et_boite_de_dialogue(self):
        slot = self.personal(note="Salle 12\nApporter les partitions")
        self.login(self.prof_alice)
        page = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk])))
        self.assertIn(TITLE, page)
        self.assertIn("Salle 12<br>Apporter les partitions", page)
        self.assertIn("Bloque les réservations", page)
        self.assertIn(f"Ajouté par</dt><dd>{self.admin.full_name}, le", page)
        self.assertIn(reverse("staff:personal_slot_edit", args=[slot.pk]), page)
        fragment = self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk]), {"fragment": "1"})
        content = self.text(fragment)
        self.assertNotIn("<html", content)
        self.assertIn(f"Créneau personnel «\u00a0{TITLE}\u00a0»", content)
        self.assertIn('data-action="close-dialog"', content)

    def test_rendez_vous_sous_le_creneau(self):
        slot = self.personal()
        self.booking(self.alice, self.at(15), student_first_name="Inès", student_last_name="Petit")
        self.login(self.manager)
        page = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk])))
        self.assertIn("Un rendez-vous déjà pris sur ces heures reste en place", page)
        self.assertIn("Inès Petit", page)

    def test_inconnu(self):
        self.login(self.admin)
        self.assertEqual(self.client.get(reverse("staff:personal_slot_detail", args=[999999])).status_code, 404)


class EditDeleteTests(PersonalStaffBase):
    def edit(self, slot, **overrides):
        data = self.form_data(modifie=slot.updated_at.isoformat(), **overrides)
        data.pop("prof")
        return self.client.post(reverse("staff:personal_slot_edit", args=[slot.pk]), data)

    def test_formulaire_prerempli(self):
        slot = self.personal(blocks=False, note="Note")
        self.login(self.admin)
        page = self.text(self.client.get(reverse("staff:personal_slot_edit", args=[slot.pk])))
        self.assertIn(f'value="{TITLE}"', page)
        self.assertNotRegex(page, r'name="blocks_bookings"[^>]*checked')
        self.assertIn("Agenda d'Alice Martin", page)  # élision (filtre |de)
        self.assertNotIn("Agenda de Alice", page)
        self.assertNotIn('name="prof"', page)

    def test_modification(self):
        slot = self.personal()
        self.login(self.prof_carla)  # gère aussi l'agenda d'Alice
        response = self.edit(slot, title="Concert", end_time="16:30")
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual((slot.title, slot.ends_at), ("Concert", self.at(16, 30)))
        event = SecurityEvent.objects.get(kind="staff_personal_slot_updated")
        self.assertEqual(sorted(event.detail["fields"]), ["ends_at", "title"])
        self.assertIn("before", event.detail)
        self.assertNotIn("Concert", str(event.detail))

    def test_aucune_modification(self):
        slot = self.personal()
        self.login(self.admin)
        response = self.edit(slot)
        self.assertIn("Aucune modification à enregistrer.", self.messages_of(response))
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_personal_slot_updated").exists())

    def test_modification_concurrente(self):
        slot = self.personal()
        stale = slot.updated_at - dt.timedelta(seconds=5)
        self.login(self.admin)
        data = self.form_data(modifie=stale.isoformat(), title="Écrasé")
        data.pop("prof")
        response = self.client.post(reverse("staff:personal_slot_edit", args=[slot.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.assertIn("modifié entre-temps", " ".join(self.messages_of(response)))
        slot.refresh_from_db()
        self.assertEqual(slot.title, TITLE)

    def test_lecture_seule_refusee(self):
        slot = self.personal()
        for user in (self.reader, self.prof_bruno, self.reader_alice):
            with self.subTest(user=user.role):
                self.login(user)
                self.assertEqual(self.client.get(reverse("staff:personal_slot_edit", args=[slot.pk])).status_code, 403)
                self.assertEqual(self.edit(slot, title="Pirate").status_code, 403)
                response = self.client.post(reverse("staff:personal_slot_delete", args=[slot.pk]))
                self.assertEqual(response.status_code, 403)
        slot.refresh_from_db()
        self.assertEqual(slot.title, TITLE)
        self.assertTrue(
            SecurityEvent.objects.filter(kind="staff_action_refused", detail__action="personal_slot_delete").exists()
        )
        refusal = self.text(self.client.get(reverse("staff:personal_slot_edit", args=[slot.pk])))
        self.assertIn("Ce créneau personnel est dans l'agenda d'Alice Martin.", refusal)

    def test_hors_perimetre_introuvable(self):
        slot = self.personal(teacher=self.bruno)
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(reverse("staff:personal_slot_edit", args=[slot.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("staff:personal_slot_delete", args=[slot.pk])).status_code, 404)
        self.assertTrue(PersonalSlot.objects.filter(pk=slot.pk).exists())

    def test_modification_qui_couvre_un_rendez_vous(self):
        slot = self.personal()
        booking = self.booking(self.alice, self.at(16))
        self.login(self.admin)
        page = self.text(self.edit(slot, end_time="17:00"))
        self.assertIn("Un rendez-vous est déjà pris sur ces heures", page)  # un seul : singulier (relecture 2)
        self.assertIn("Enregistrer quand même", page)
        response = self.edit(slot, end_time="17:00", confirmer="1", rdv_vus=str(booking.pk))
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.ends_at, self.at(17))

    def test_suppression(self):
        slot = self.personal()
        self.login(self.manager)
        page = self.text(self.client.get(reverse("staff:personal_slot_delete", args=[slot.pk])))
        self.assertIn("Supprimer ce créneau", page)
        self.assertIn("Aucun rendez-vous n'est modifié", page)
        self.assertTrue(PersonalSlot.objects.filter(pk=slot.pk).exists())
        response = self.client.post(reverse("staff:personal_slot_delete", args=[slot.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(PersonalSlot.objects.exists())
        event = SecurityEvent.objects.get(kind="staff_personal_slot_deleted")
        self.assertEqual(event.detail["personal_slot"], slot.pk)
        self.assertNotIn(TITLE, str(event.detail))
        self.assertIn("de nouveau proposées aux familles", " ".join(self.messages_of(response)))

    def test_journal_lisible_par_l_administrateur(self):
        self.login(self.admin)
        self.client.post(reverse("staff:personal_slot_add"), self.form_data(), follow=True)  # message lu sur l'agenda
        page = self.text(self.client.get(reverse("administration:security")))
        self.assertIn("Créneau personnel ajouté dans un agenda", page)
        self.assertIn("Bloque les réservations : oui", page)
        self.assertNotIn(TITLE, page)


class BookingOverPersonalTests(PersonalStaffBase):
    def setUp(self):
        super().setUp()
        self.slot = self.personal(title="Concert")

    def create_payload(self, **overrides):
        payload = {
            "prof": self.alice.pk,
            "jour": self.day.isoformat(),
            "creneau": self.at(15).isoformat(),
            "student_last_name": "Durand",
            "student_first_name": "Hugo",
            "email": "hugo@example.invalid",
            "instrument": "Piano",
            "phone": "",
        }
        payload.update(overrides)
        return payload

    def test_saisie_signale_le_creneau_bloque(self):
        self.login(self.manager)
        page = self.text(
            self.client.get(reverse("staff:booking_create"), {"prof": self.alice.pk, "jour": self.day.isoformat()})
        )
        self.assertIn("slot-button slot-personal", page)
        self.assertIn("bloqué par le créneau personnel «\u00a0Concert\u00a0»", page)
        self.assertIn('name="malgre_personnel"', page)

    def test_saisie_sans_confirmation_puis_avec(self):
        self.login(self.manager)
        response = self.client.post(reverse("staff:booking_create"), self.create_payload())
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Le créneau de 15:00 est bloqué par le créneau personnel «\u00a0Concert\u00a0» (15:00 – 16:00)", page
        )
        # Relecture 1 : la consigne cite le bouton de la page (« enregistrez de nouveau » ne correspondait à rien sur
        # la page « Déplacer »).
        self.assertIn("puis cliquez de nouveau sur «\u00a0Enregistrer le rendez-vous\u00a0»", page)
        self.assertRegex(page, r'<button class="button" type="submit">Enregistrer le rendez-vous')
        self.assertIn('href="#id_malgre_personnel"', page)
        self.assertRegex(page, r'value="%s"[^>]* checked' % re.escape(self.at(15).isoformat()))
        self.assertIn('value="Hugo"', page)
        self.assertFalse(Booking.objects.exists())
        response = self.client.post(reverse("staff:booking_create"), self.create_payload(malgre_personnel="1"))
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get()
        self.assertEqual(booking.starts_at, self.at(15))
        event = SecurityEvent.objects.get(kind="staff_booking_created")
        self.assertTrue(event.detail["over_personal_slot"])

    def test_case_cochee_sur_un_creneau_libre_sans_trace(self):
        self.login(self.manager)
        self.client.post(
            reverse("staff:booking_create"), self.create_payload(creneau=self.at(10).isoformat(), malgre_personnel="1")
        )
        self.assertNotIn("over_personal_slot", SecurityEvent.objects.get(kind="staff_booking_created").detail)

    def test_deplacement(self):
        booking = self.booking(self.alice, self.at(10))
        self.login(self.prof_alice)
        url = reverse("staff:booking_move", args=[booking.pk])
        page = self.text(self.client.get(url, {"prof": self.alice.pk, "jour": self.day.isoformat()}))
        self.assertIn("slot-button slot-personal", page)
        data = {"version": booking.version, "prof": self.alice.pk, "creneau": self.at(15).isoformat()}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        page = self.text(response)
        self.assertIn("est bloqué par le créneau personnel «\u00a0Concert\u00a0»", page)
        self.assertIn("puis cliquez de nouveau sur «\u00a0Confirmer le déplacement\u00a0»", page)
        self.assertIn('<button class="button" type="submit">Confirmer le déplacement</button>', page)
        self.assertNotIn("enregistrez de nouveau", page)
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.at(10))
        response = self.client.post(url, {**data, "malgre_personnel": "1"})
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.at(15))
        self.assertTrue(SecurityEvent.objects.get(kind="staff_booking_moved").detail["over_personal_slot"])


class FinishedSlotTests(PersonalStaffBase):
    """Relecture 1 : le détail d'un créneau terminé proposait « Modifier », mais le formulaire refusait tout
    enregistrement (« choisissez un moment à venir »), même pour retirer un nom de la note : cul-de-sac."""

    def setUp(self):
        super().setUp()
        self.yesterday = timeutils.local_today() - dt.timedelta(days=1)
        self.slot = self.personal(start=self.at(10, day=self.yesterday), note="Avec la maman de Léa")

    def edit(self, **overrides):
        values = {
            "date": self.yesterday.isoformat(),
            "start_time": "10:00",
            "end_time": "11:00",
            "note": "Avec la maman de Léa",
            "modifie": self.slot.updated_at.isoformat(),
        }
        values.update(overrides)
        data = self.form_data(**values)
        data.pop("prof")
        return self.client.post(reverse("staff:personal_slot_edit", args=[self.slot.pk]), data)

    def test_detail_et_formulaire(self):
        self.login(self.prof_alice)
        detail = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[self.slot.pk])))
        self.assertIn(reverse("staff:personal_slot_edit", args=[self.slot.pk]), detail)
        form = self.text(self.client.get(reverse("staff:personal_slot_edit", args=[self.slot.pk])))
        self.assertIn("Ce créneau est terminé. Vous pouvez encore corriger son titre, sa note ou le blocage", form)
        upcoming = self.personal(start=self.at(17))
        form = self.text(self.client.get(reverse("staff:personal_slot_edit", args=[upcoming.pk])))
        self.assertNotIn("Ce créneau est terminé", form)

    def test_correction_de_la_note(self):
        self.login(self.prof_alice)
        before = (self.slot.starts_at, self.slot.ends_at)
        response = self.edit(note="")
        self.assertEqual(response.status_code, 302)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.note, "")
        self.assertEqual((self.slot.starts_at, self.slot.ends_at), before)
        event = SecurityEvent.objects.get(kind="staff_personal_slot_updated")
        self.assertEqual(event.detail["fields"], ["note"])
        self.assertNotIn("Léa", str(event.detail))

    def test_titre_et_blocage(self):
        self.login(self.prof_alice)
        response = self.edit(title="Rendez-vous parent", blocks_bookings=None)
        self.assertEqual(response.status_code, 302)
        self.slot.refresh_from_db()
        self.assertEqual((self.slot.title, self.slot.blocks_bookings), ("Rendez-vous parent", False))

    def test_placer_dans_le_passe_reste_refuse(self):
        self.login(self.prof_alice)
        response = self.edit(start_time="09:00", end_time="10:00", note="")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Ce moment est déjà passé. Pour corriger seulement le titre, la note ou le blocage, gardez la "
                      f"date et les heures du créneau ({timeutils.format_day(self.yesterday)}, de 10:00 à 11:00). "
                      "Pour le déplacer, choisissez un moment à venir.", page)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.note, "Avec la maman de Léa")

    def test_deplacer_vers_un_moment_a_venir(self):
        self.login(self.prof_alice)
        response = self.edit(date=self.day.isoformat())
        self.assertEqual(response.status_code, 302)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.starts_at, self.at(10))

    def test_creneau_a_venir_place_dans_le_passe_message_court(self):
        upcoming = self.personal(start=self.at(17))
        self.login(self.prof_alice)
        data = self.form_data(date=self.yesterday.isoformat(), modifie=upcoming.updated_at.isoformat())
        data.pop("prof")
        page = self.text(self.client.post(reverse("staff:personal_slot_edit", args=[upcoming.pk]), data))
        self.assertIn("Ce créneau est déjà passé\u00a0: choisissez un moment à venir.", page)

    def test_heure_ambigue_d_un_ancien_creneau_gardee_sans_changement(self):
        """Créneau enregistré par une ancienne version sur l'heure doublée : corriger sa note reste possible (rien
        n'est recalculé tant que la date et les heures ne changent pas)."""
        autumn = next_clock_change(10)
        old = self.personal(start=self.at(2, 30, day=autumn), end=self.at(3, day=autumn), note="Note")
        self.login(self.admin)
        data = self.form_data(date=autumn.isoformat(), start_time="02:30", end_time="03:00", note="",
                              modifie=old.updated_at.isoformat())
        data.pop("prof")
        response = self.client.post(reverse("staff:personal_slot_edit", args=[old.pk]), data)
        self.assertEqual(response.status_code, 302)
        utc = dt.timezone.utc
        starts_at = old.starts_at.astimezone(utc)
        old.refresh_from_db()
        self.assertEqual((old.note, old.starts_at.astimezone(utc)), ("", starts_at))


class ClaimUnderSlotTests(PersonalStaffBase):
    """Relecture 1 : une demande prioritaire à confirmer posée sur ces heures n'était pas signalée ; elle échouait
    ensuite à la confirmation de la famille sans que l'agent l'ait su. Elle est maintenant listée (elle n'aboutira
    pas si les heures sont encore bloquées quand la famille confirme)."""

    def setUp(self):
        super().setUp()
        self.claim = make_booking(
            self.alice, self.at(15), status=Booking.Status.CLAIM, email="oui@example.invalid",
            student_first_name="Hugo", student_last_name="Durand",
        )

    def test_ajout_liste_la_demande(self):
        self.login(self.admin)
        page = self.text(self.add())
        self.assertIn("Une demande prioritaire attend sa confirmation sur ces heures", page)
        self.assertIn("Hugo Durand (demande prioritaire à confirmer)", page)
        self.assertIn("Si ces heures sont encore bloquées quand la famille confirmera, la demande n'aboutira pas", page)
        self.assertNotIn("Ce rendez-vous reste en place", page)
        self.assertFalse(PersonalSlot.objects.exists())
        response = self.add(confirmer="1", rdv_vus=str(self.claim.pk))
        self.assertEqual(response.status_code, 302)
        self.assertIn(
            "1 demande prioritaire attend la confirmation de sa famille sur ces heures\u00a0: elle n'aboutira pas si "
            "elles sont encore bloquées quand la famille confirmera.",
            self.messages_of(response),
        )
        event = SecurityEvent.objects.get(kind="staff_personal_slot_added")
        self.assertEqual((event.detail["bookings_under"], event.detail["claims_under"]), (0, 1))
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)  # rien n'est annulé d'office

    def test_detail_signale_la_demande(self):
        slot = self.personal()
        self.booking(self.alice, self.at(15, 30))
        self.login(self.admin)
        page = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk])))
        self.assertIn("Un rendez-vous déjà pris sur ces heures reste en place, et une demande prioritaire attend sa "
                      "confirmation", page)
        self.assertIn("(demande prioritaire à confirmer\u00a0: elle n'aboutira pas si ces heures sont encore bloquées "
                      "quand la famille confirmera)", page)

    def test_simple_note_sans_avertissement(self):
        self.login(self.admin)
        response = self.add(blocks_bookings=None)
        self.assertEqual(response.status_code, 302)


class AvailabilityPageTests(PersonalStaffBase):
    """Relecture 1 : la page Disponibilités montrait les créneaux libres sans dire que des heures manquaient à cause
    d'un créneau personnel."""

    def page(self, user=None):
        self.login(user or self.manager)
        url = reverse("administration:availability")
        return self.text(self.client.get(url, {"prof": self.alice.pk, "jour": self.day.isoformat()}))

    def test_heures_bloquees_du_jour_choisi(self):
        slot = self.personal(title="Conseil de classe")
        self.personal(start=self.at(17), blocks=False, title="Note sans effet")
        self.personal(teacher=self.bruno, start=self.at(11), title="Autre agenda")
        page = self.page()
        self.assertIn("Heures bloquées par un créneau personnel de l'agenda, non proposées aux familles", page)
        self.assertIn("15:00\u00a0–\u00a016:00", page)
        next_url = f"{reverse('administration:availability')}?prof={self.alice.pk}&jour={self.day.isoformat()}"
        link = f"{reverse('staff:personal_slot_detail', args=[slot.pk])}?{urlencode({'next': next_url})}"
        self.assertIn(f'href="{link}"', page)
        self.assertIn("«\u00a0Conseil de classe\u00a0»", page)
        self.assertNotIn("Note sans effet", page)
        self.assertNotIn("Autre agenda", page)
        self.assertIn("Créneau personnel</span>", page)  # jour signalé dans le calendrier

    def test_retour_vers_la_page_disponibilites(self):
        slot = self.personal()
        self.login(self.manager)
        next_url = f"{reverse('administration:availability')}?prof={self.alice.pk}&jour={self.day.isoformat()}"
        page = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk]), {"next": next_url}))
        self.assertIn("Retour à la page précédente", page)
        page = self.text(self.client.get(reverse("staff:personal_slot_detail", args=[slot.pk])))
        self.assertIn("Retour à l'agenda", page)

    def test_sans_creneau_personnel_rien_n_est_ajoute(self):
        page = self.page()
        self.assertNotIn("Heures bloquées par un créneau personnel", page)
        self.assertNotIn("Créneau personnel</span>", page)

    def test_lecteur_n_ouvre_pas_la_page(self):
        self.personal()
        self.login(self.reader)
        response = self.client.get(reverse("administration:availability"), {"prof": self.alice.pk})
        self.assertIn(response.status_code, (403, 404))


class FamiliesNeverSeeTests(PersonalStaffBase):
    def test_pages_publiques_et_version_integree(self):
        self.personal(title="Rendez-vous chez le dentiste", note="Note privée")
        for base in ("", "/integre"):
            with self.subTest(base=base):
                response = self.client.get(
                    f"{base}/professeur/{self.alice.pk}/", {"semaine": self.day.isoformat(), "jour": self.day.isoformat()}
                )
                page = self.text(response)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("dentiste", page)
                self.assertNotIn("Note privée", page)
                self.assertNotIn("Personnel", page)
                self.assertIn(quote(self.at(14, 30).isoformat(), safe=""), page)
                self.assertNotIn(quote(self.at(15).isoformat(), safe=""), page)
                self.assertNotIn(quote(self.at(15, 30).isoformat(), safe=""), page)
                self.assertIn(quote(self.at(16).isoformat(), safe=""), page)

    def test_lien_personnel(self):
        booking = make_booking(self.alice, self.at(10), email="famille@example.invalid")
        token = tokens.issue_link(booking)
        self.personal(title="Rendez-vous chez le dentiste")
        self.client.get(reverse("personal:open", kwargs={"token": token}))
        response = self.client.get(reverse("personal:move"), {"jour": self.day.isoformat()})
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("dentiste", page)
        self.assertIn(quote(self.at(14, 30).isoformat(), safe=""), page)
        self.assertNotIn(quote(self.at(15).isoformat(), safe=""), page)
