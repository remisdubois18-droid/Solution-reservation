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
        self.assertIn("Personnel · bloqué", page)
        self.assertIn(TITLE, page)
        self.assertIn("Créneau personnel · bloque les réservations", page)  # vue Liste
        self.assertIn(reverse("staff:personal_slot_detail", args=[slot.pk]), page)
        self.assertIn('data-dialog-label="Détail du créneau personnel"', page)
        self.assertIn("1 créneau personnel", page)
        self.assertIn("0 rendez-vous affiché", page)
        self.assertNotIn("Aucun rendez-vous cette semaine", page)

    def test_simple_note_dite_en_texte(self):
        self.personal(blocks=False)
        self.login(self.admin)
        page = self.text(self.agenda(self.alice))
        self.assertIn("Personnel · note", page)
        self.assertIn("Créneau personnel · simple note", page)
        self.assertNotIn("Personnel · bloqué", page)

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
        page = self.text(self.agenda(self.alice))
        self.assertIn("Ajouter un créneau personnel", page)
        self.assertIn(f"{reverse('staff:personal_slot_add')}?", page)
        self.login(self.prof_bruno)
        self.assertNotIn("Ajouter un créneau personnel", self.text(self.agenda(self.alice)))
        self.assertIn("Ajouter un créneau personnel", self.text(self.agenda()))
        self.login(self.reader)
        self.assertNotIn("Ajouter un créneau personnel", self.text(self.agenda()))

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
        self.assertIn("Agenda de Alice Martin", page)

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
        self.login(self.admin)
        response = self.add(date="2027-03-28", start_time="02:00", end_time="03:00")
        self.assertIn("Ces heures n'existent pas ce jour-là", self.text(response))
        self.assertFalse(PersonalSlot.objects.exists())

    def test_heure_doublee_au_passage_a_l_heure_d_hiver(self):
        self.login(self.admin)
        self.add(date="2027-10-31", start_time="01:00", end_time="04:00")
        slot = PersonalSlot.objects.get()
        utc = dt.timezone.utc
        self.assertEqual(slot.ends_at.astimezone(utc) - slot.starts_at.astimezone(utc), dt.timedelta(hours=4))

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
        self.assertIn("Des rendez-vous sont déjà pris sur ces heures", page)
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
        self.assertIn("Agenda de Alice Martin", page)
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
        self.assertIn("Des rendez-vous sont déjà pris sur ces heures", page)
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
        self.assertIn("est bloqué par le créneau personnel «\u00a0Concert\u00a0»", self.text(response))
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.at(10))
        response = self.client.post(url, {**data, "malgre_personnel": "1"})
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.at(15))
        self.assertTrue(SecurityEvent.objects.get(kind="staff_booking_moved").detail["over_personal_slot"])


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
