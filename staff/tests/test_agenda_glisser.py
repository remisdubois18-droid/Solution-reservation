"""Agenda « comme Outlook » (version 0.6.0) : glisser-déposer, étirer, copier-coller, répéter chaque semaine.

Services (core.services.booking.move_booking sans prévenir la famille, core.services.personal, core.services.openings,
core.services.series), pages « Déplacer » et « Dupliquer » (staff/agenda_moves.py) avec les droits de chaque rôle, la
protection CSRF et le journal, répétition chaque semaine des créneaux personnels et des ouvertures (ajout, modification
et suppression d'une date ou de toute la série), changement d'heure, et attributs de la grille lus par le script.
Heure figée : jeudi 1er mars 2035, 10:00 (la semaine lointaine des tests commence le lundi 5 mars).
"""

import datetime as dt
import html as html_module
import logging
import threading
from unittest import mock

from django.db import close_old_connections, connection
from django.test import Client, TransactionTestCase

from core import timeutils
from core.models import (
    AgendaCategory,
    AvailabilityException,
    Booking,
    BookingEvent,
    OutboundEmail,
    PersonalSlot,
    SecurityEvent,
    StaffUser,
)
from core.services import booking as booking_service
from core.services import openings, personal, series
from core.services.booking import Actor
from core.services.booking_common import queue_family_email
from core.tests.factories import make_booking, make_teacher, make_user
from notifications.services import skip_reason
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far

NOW = timeutils.aware(dt.date(2035, 3, 1), dt.time(10, 0))


def frozen(moment=NOW):
    return mock.patch.object(timeutils, "now", return_value=moment)


def local(moment):
    return timeutils.to_local(moment)


class GlisserTestCase(StaffTestCase):
    def setUp(self):
        super().setUp()
        patcher = frozen()
        patcher.start()
        self.addCleanup(patcher.stop)

    def personal_slot(self, teacher=None, start=None, minutes=60, **extra):
        start = start or far(1, 10)
        extra.setdefault("title", "Réunion")
        return PersonalSlot.objects.create(
            teacher=teacher or self.alice, starts_at=start, ends_at=start + dt.timedelta(minutes=minutes), **extra
        )

    def exception(self, kind="open", teacher=None, start=None, end=None, **extra):
        return AvailabilityException.objects.create(
            teacher=teacher or self.alice,
            kind=kind,
            starts_at=start or far(1, 9),
            ends_at=end or far(1, 12),
            **extra,
        )

    def html(self, response):
        """Texte de la page, entités HTML décodées (« l'agenda » plutôt que « l&#x27;agenda »)."""
        return html_module.unescape(response.content.decode())

    def family_mails(self, kind="family_moved"):
        return list(OutboundEmail.objects.filter(kind=kind))

    def events(self, kind):
        """Événements du journal de cette sorte, du plus ancien au plus récent."""
        return list(SecurityEvent.objects.filter(kind=kind).order_by("pk"))


# ---------------------------------------------------------------------------
# Outils de calcul (core/services/series.py)
# ---------------------------------------------------------------------------


class SeriesComputationTests(GlisserTestCase):
    def test_repetition_garde_l_heure_de_paris_au_passage_a_l_heure_d_ete(self):
        # Jeudis 15, 22, 29 mars et 5 avril 2035 ; l'heure d'été commence le dimanche 25 mars.
        start = timeutils.aware(dt.date(2035, 3, 15), dt.time(10, 0))
        ranges, skipped = series.weekly_ranges(start, start + dt.timedelta(hours=1), dt.date(2035, 4, 5))
        self.assertEqual(skipped, [])
        self.assertEqual([local(begin).strftime("%d/%m %H:%M") for begin, _ in ranges],
                         ["15/03 10:00", "22/03 10:00", "29/03 10:00", "05/04 10:00"])
        offsets = {local(begin).utcoffset() for begin, _ in ranges}
        self.assertEqual(offsets, {dt.timedelta(hours=1), dt.timedelta(hours=2)})
        self.assertTrue(all(local(end).strftime("%H:%M") == "11:00" for _, end in ranges))

    def test_heure_qui_n_existe_pas_sautee(self):
        # Dimanche 02:30 : cette heure n'existe pas le 25 mars 2035.
        start = timeutils.aware(dt.date(2035, 3, 18), dt.time(2, 30))
        ranges, skipped = series.weekly_ranges(start, start + dt.timedelta(minutes=20), dt.date(2035, 4, 1))
        self.assertEqual(skipped, [dt.date(2035, 3, 25)])
        self.assertEqual(len(ranges), 2)

    def test_au_plus_un_an(self):
        start = far(1, 10)
        ranges, _skipped = series.weekly_ranges(start, start + dt.timedelta(hours=1), dt.date(2040, 1, 1))
        self.assertEqual(len(ranges), series.MAX_WEEKS + 1)

    def test_decalage_a_l_heure_de_l_horloge(self):
        before = timeutils.aware(dt.date(2035, 3, 22), dt.time(10, 0))
        after = series.wall_shift(before, days=7)
        self.assertEqual(local(after).strftime("%d/%m %H:%M"), "29/03 10:00")
        self.assertEqual(series.wall_delta(before, timeutils.aware(dt.date(2035, 3, 29), dt.time(11, 15))), (7, 75))


# ---------------------------------------------------------------------------
# Rendez-vous : « Prévenir la famille », concurrence
# ---------------------------------------------------------------------------


class BookingMoveServiceTests(GlisserTestCase):
    def test_sans_prevenir_la_famille_aucun_e_mail_a_la_famille(self):
        booking = self.booking()
        moved = booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
            actor=Actor.staff(self.manager), notify_family=False,
        )
        self.assertEqual(local(moved.starts_at).strftime("%H:%M"), "15:00")
        self.assertEqual(self.family_mails(), [])
        event = BookingEvent.objects.filter(booking=booking, action="moved").get()
        self.assertTrue(event.changes[booking_service.FAMILY_NOT_NOTIFIED_KEY])

    def test_sans_prevenir_la_famille_la_confirmation_en_file_part_au_nouvel_horaire(self):
        # La famille vient de réserver à 14:00 (confirmation encore en file) ; l'agent déplace à 15:00 sans la
        # prévenir : la confirmation à 14:00 ne part pas, celle à 15:00 la remplace.
        booking = self.booking()
        old = queue_family_email("family_confirmation", booking, "v1")
        self.assertIn("14:00", old.body_text)
        moved = booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
            actor=Actor.staff(self.manager), notify_family=False,
        )
        self.assertEqual(moved.family_email_refreshed, "family_confirmation")
        old.refresh_from_db()
        self.assertEqual(old.status, OutboundEmail.Status.CANCELLED)
        self.assertIsNotNone(skip_reason(old, NOW))
        fresh = OutboundEmail.objects.get(booking=booking, kind="family_confirmation", status="pending")
        self.assertIn("15:00", fresh.body_text)
        self.assertNotIn("14:00", fresh.body_text)
        self.assertIsNone(skip_reason(fresh, NOW))
        self.assertEqual(self.family_mails(), [])  # aucun avis de déplacement

    def test_sans_prevenir_la_famille_l_avis_precedent_en_file_suit_le_nouvel_horaire(self):
        booking = self.booking()
        booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
            actor=Actor.staff(self.manager),
        )
        booking.refresh_from_db()
        moved = booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 16), expected_version=booking.version,
            actor=Actor.staff(self.manager), notify_family=False,
        )
        self.assertEqual(moved.family_email_refreshed, "family_moved")
        pending = OutboundEmail.objects.filter(booking=booking, kind="family_moved", status="pending").get()
        self.assertIn("16:00", pending.body_text)
        self.assertIn("14:00", pending.body_text)  # l'horaire que la famille connaît
        self.assertNotIn("15:00", pending.body_text)

    def test_sans_prevenir_la_famille_rien_en_file_rien_ne_part(self):
        booking = self.booking()
        moved = booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
            actor=Actor.staff(self.manager), notify_family=False,
        )
        self.assertIsNone(moved.family_email_refreshed)
        self.assertFalse(OutboundEmail.objects.filter(booking=booking).exclude(kind="teacher_event").exists())

    def test_par_defaut_la_famille_est_prevenue(self):
        booking = self.booking()
        booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
            actor=Actor.staff(self.manager),
        )
        self.assertEqual(len(self.family_mails()), 1)

    def test_reservation_en_attente_recoit_toujours_sa_demande(self):
        booking = self.booking(status=Booking.Status.PENDING, confirm_by=far(1, 12))
        booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
            actor=Actor.staff(self.manager), notify_family=False,
        )
        self.assertTrue(OutboundEmail.objects.filter(booking=booking).exists())
        event = BookingEvent.objects.filter(booking=booking, action="moved").get()
        self.assertNotIn(booking_service.FAMILY_NOT_NOTIFIED_KEY, event.changes)


# ---------------------------------------------------------------------------
# Page « Déplacer » d'un rendez-vous (glisser-déposer)
# ---------------------------------------------------------------------------


class BookingDropPageTests(GlisserTestCase):
    def move_url(self, booking, **query):
        return self.url("staff:agenda_move", "rendez-vous", booking.pk, **query)

    def test_confirmation_avec_le_prenom_et_la_case_cochee(self):
        booking = self.booking(student_first_name="Léa")
        self.login(self.manager)
        response = self.client.get(self.move_url(booking, jour="2035-03-06", debut="15:00", fragment="1"))
        html = self.html(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Déplacer le rendez-vous de Léa au mardi 6 mars 2035 à 15:00", html)
        self.assertRegex(html, r'<input type="checkbox" name="prevenir"[^>]*checked')
        self.assertNotIn("data-auto-submit", html)  # un rendez-vous ne bouge jamais sans confirmation
        # Rien n'a bougé en GET.
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))

    def post_move(self, booking, **data):
        payload = {"prof": booking.teacher_id, "jour": "2035-03-06", "debut": "15:00", "version": booking.version,
                   "prevenir_vu": "1", "prevenir": "on", "next": "/gestion/agenda?prof=%d" % booking.teacher_id}
        payload.update(data)
        # Question vue par l'agent : celle des valeurs envoyées (sauf si le test dit autre chose).
        payload.setdefault("vu", f"{payload['prof']}|{payload['jour']}T{payload['debut']}")
        return self.client.post(self.move_url(booking), payload)

    def test_question_reposee_si_l_heure_change_apres_lecture(self):
        # L'agent lit « … à 15:00 ? », corrige l'heure dans la fenêtre (16:00) puis confirme : rien ne bouge, la
        # question est reposée avec 16:00.
        booking = self.booking(student_first_name="Léa")
        self.login(self.manager)
        html = self.html(self.client.get(self.move_url(booking, jour="2035-03-06", debut="15:00", fragment="1")))
        self.assertIn(f'name="vu" value="{self.alice.pk}|2035-03-06T15:00"', html)
        response = self.post_move(booking, debut="16:00", vu=f"{self.alice.pk}|2035-03-06T15:00")
        self.assertEqual(response.status_code, 200)
        html = self.html(response)
        self.assertIn("Rien n'a encore été déplacé", html)
        self.assertIn("Déplacer le rendez-vous de Léa au mardi 6 mars 2035 à 16:00", html)
        self.assertIn(f'name="vu" value="{self.alice.pk}|2035-03-06T16:00"', html)
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))
        self.assertEqual(self.family_mails(), [])
        # Confirmé après avoir lu la nouvelle question : il part à 16:00.
        response = self.post_move(booking, debut="16:00")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(local(self.refresh(booking).starts_at).strftime("%H:%M"), "16:00")

    def test_question_reposee_si_le_professeur_change_apres_lecture(self):
        # Vue « Tous les professeurs » : question lue pour l'agenda d'Alice, puis Bruno choisi dans la liste.
        booking = self.booking(student_first_name="Léa")
        self.login(self.manager)
        response = self.post_move(booking, prof=self.bruno.pk, vu=f"{self.alice.pk}|2035-03-06T15:00")
        self.assertEqual(response.status_code, 200)
        html = self.html(response)
        self.assertIn("Vous avez changé le moment ou l'agenda", html)
        self.assertIn(f"Déplacer le rendez-vous de Léa au mardi 6 mars 2035 à 15:00 chez {self.bruno.display_name}",
                      html)
        self.assertEqual(self.refresh(booking).teacher_id, self.alice.pk)
        self.assertEqual(self.events("staff_booking_moved"), [])
        response = self.post_move(booking, prof=self.bruno.pk)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(booking).teacher_id, self.bruno.pk)

    def test_question_jamais_vue_posee_avant_de_deplacer(self):
        booking = self.booking(student_first_name="Léa")
        self.login(self.manager)
        response = self.post_move(booking, vu="")
        self.assertEqual(response.status_code, 200)
        html = self.html(response)
        self.assertIn("Déplacer le rendez-vous de Léa au mardi 6 mars 2035 à 15:00", html)
        self.assertNotIn("Vous avez changé", html)
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))

    def test_question_rechargee_garde_la_case_decochee(self):
        booking = self.booking()
        self.login(self.manager)
        html = self.html(self.client.get(self.move_url(booking, jour="2035-03-06", debut="16:00", prevenir="0",
                                                       fragment="1")))
        self.assertNotRegex(html, r'<input type="checkbox" name="prevenir"[^>]*checked')
        self.assertIn("data-refresh-question", html)

    def test_deplacement_confirme_famille_prevenue(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post_move(booking)
        self.assertEqual(response.status_code, 302)
        self.assertIn("semaine=2035-03-05", response["Location"])
        self.assertEqual(local(self.refresh(booking).starts_at).strftime("%H:%M"), "15:00")
        self.assertEqual(len(self.family_mails()), 1)
        self.assertEqual(len(self.events("staff_booking_moved")), 1)

    def test_case_decochee_confirmation_en_file_message_a_l_agent(self):
        booking = self.booking()
        queue_family_email("family_confirmation", booking, "v1")
        self.login(self.manager)
        response = self.post_move(booking, prevenir="")
        self.assertEqual(response.status_code, 302)
        text = " ".join(self.messages_of(response))
        self.assertIn("n'avait pas encore reçu la confirmation de sa réservation", text)
        event = self.events("staff_booking_moved")[0]
        self.assertIs(event.detail["family_email_refreshed"], True)

    def test_case_decochee_pas_d_e_mail_et_journal(self):
        booking = self.booking()
        self.login(self.manager)
        payload = {"prevenir": ""}
        response = self.post_move(booking, **payload)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.family_mails(), [])
        event = self.events("staff_booking_moved")[0]
        self.assertIs(event.detail["family_notified"], False)
        self.assertIn("pensez à la prévenir", " ".join(self.messages_of(response)))

    def test_heure_qui_n_est_pas_un_creneau_libre(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.client.get(self.move_url(booking, jour="2035-03-06", debut="15:15"))
        html = self.html(response)
        self.assertIn("Aucun créneau libre ne commence à cette heure", html)
        self.assertIn("debut=15%3A00", html)  # les heures libres du jour, en liens
        response = self.post_move(booking, debut="15:15")
        self.assertEqual(response.status_code, 200)
        self.assertIn("pas été modifié", self.html(response))
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))

    def test_version_perimee_rien_ne_bouge(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post_move(booking, version=booking.version + 5)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))

    def test_vers_un_autre_professeur(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post_move(booking, prof=self.bruno.pk)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(booking).teacher_id, self.bruno.pk)

    def test_vers_un_professeur_non_gere_refuse(self):
        booking = self.booking()
        self.login(self.prof_carla)  # gère Alice et Carla, pas Bruno
        response = self.post_move(booking, prof=self.bruno.pk)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Vous ne pouvez pas modifier l'agenda de ce professeur", self.html(response))
        self.assertEqual(self.refresh(booking).teacher_id, self.alice.pk)

    def test_droits_par_role(self):
        booking = self.booking()
        for user, status in (
            (self.reader, 403),
            (self.reader_alice, 403),
            (self.prof_bruno, 403),
            (self.manager_alice, 200),
            (self.prof_alice, 200),
            (self.prof_carla, 200),
            (self.admin, 200),
        ):
            with self.subTest(user=user.email):
                self.login(user)
                self.assertEqual(self.client.get(self.move_url(booking)).status_code, status)
        self.login(self.reader)
        self.assertEqual(self.post_move(booking).status_code, 403)
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))

    def test_hors_perimetre_404_et_journal(self):
        booking = self.booking(teacher=self.bruno)
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(self.move_url(booking)).status_code, 404)
        self.assertTrue(any(e.detail.get("action") == "agenda_move" for e in self.events("staff_action_refused")))

    def test_csrf_exige(self):
        booking = self.booking()
        client = Client(enforce_csrf_checks=True)
        self.login(self.manager, client)
        response = client.post(self.move_url(booking), {"prof": self.alice.pk, "jour": "2035-03-06", "debut": "15:00",
                                                        "version": booking.version})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.refresh(booking).starts_at, far(1, 14))

    def test_page_deplacer_habituelle_a_aussi_la_case(self):
        booking = self.booking()
        self.login(self.manager)
        html = self.html(self.client.get(self.url("staff:booking_move", booking.pk)))
        self.assertIn("Prévenir la famille par e-mail", html)
        response = self.client.post(
            self.url("staff:booking_move", booking.pk),
            {"prof": self.alice.pk, "creneau": far(1, 15).isoformat(), "version": booking.version, "prevenir_vu": "1"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.family_mails(), [])
        # Ancien formulaire, sans le champ caché : la famille est prévenue comme avant.
        booking.refresh_from_db()
        self.client.post(
            self.url("staff:booking_move", booking.pk),
            {"prof": self.alice.pk, "creneau": far(1, 16).isoformat(), "version": booking.version},
        )
        self.assertEqual(len(self.family_mails()), 1)

    def test_rendez_vous_ne_se_duplique_pas(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.client.get(self.url("staff:agenda_copy", "rendez-vous", booking.pk))
        self.assertEqual(response.status_code, 409)
        self.assertIn("Nouveau rendez-vous", self.html(response))

    def test_rendez_vous_commence_ne_se_deplace_plus(self):
        booking = self.booking(starts_at=NOW - dt.timedelta(minutes=10))
        self.login(self.manager)
        self.assertEqual(self.client.get(self.move_url(booking)).status_code, 409)


# ---------------------------------------------------------------------------
# Créneaux personnels : déplacer, étirer, copier
# ---------------------------------------------------------------------------


class PersonalServiceTests(GlisserTestCase):
    def test_deplacer_et_changer_d_agenda_retire_la_categorie_propre(self):
        own = AgendaCategory.objects.create(name="Réunion", color="#2c6e49", teacher=self.alice)
        slot = self.personal_slot(category=own, color="#123456")
        moved, before, under, fields = personal.reschedule(
            slot.pk, starts_at=far(1, 15), ends_at=far(1, 16), teacher_id=self.bruno.pk
        )
        self.assertEqual(moved.teacher_id, self.bruno.pk)
        self.assertIsNone(moved.category_id)
        self.assertEqual(moved.color, "#123456")
        self.assertIn("teacher", fields)
        self.assertEqual(before["teacher"], self.alice.pk)

    def test_categorie_commune_gardee(self):
        common = AgendaCategory.objects.create(name="Concert", color="#2c6e49")
        slot = self.personal_slot(category=common)
        moved, *_ = personal.reschedule(slot.pk, starts_at=far(2, 15), ends_at=far(2, 16), teacher_id=self.bruno.pk)
        self.assertEqual(moved.category_id, common.pk)

    def test_rendez_vous_dessous_a_confirmer(self):
        booking = self.booking(starts_at=far(1, 15))
        slot = self.personal_slot()
        with self.assertRaises(personal.BookingsUnderSlot) as caught:
            personal.reschedule(slot.pk, starts_at=far(1, 14, 30), ends_at=far(1, 16))
        self.assertEqual([b.pk for b in caught.exception.bookings], [booking.pk])
        moved, _before, under, _fields = personal.reschedule(
            slot.pk, starts_at=far(1, 14, 30), ends_at=far(1, 16), confirmed_ids={booking.pk}
        )
        self.assertEqual([b.pk for b in under], [booking.pk])
        self.assertEqual(self.refresh(booking).status, Booking.Status.CONFIRMED)  # jamais annulé

    def test_passe_refuse(self):
        slot = self.personal_slot()
        with self.assertRaises(personal.PastMoment):
            personal.reschedule(slot.pk, starts_at=NOW - dt.timedelta(hours=2), ends_at=NOW - dt.timedelta(hours=1))

    def test_copie_garde_titre_note_couleur(self):
        bruno_cat = AgendaCategory.objects.create(name="Examen", color="#f0c808", teacher=self.bruno)
        slot = self.personal_slot(teacher=self.bruno, note="Salle 3", color="#abcdef", category=bruno_cat)
        copy, _under = personal.copy(slot.pk, starts_at=far(2, 10), ends_at=far(2, 11), user=self.admin)
        self.assertEqual((copy.title, copy.note, copy.color, copy.category_id), ("Réunion", "Salle 3", "#abcdef",
                                                                                 bruno_cat.pk))
        copy2, _under = personal.copy(
            slot.pk, starts_at=far(2, 12), ends_at=far(2, 13), teacher_id=self.alice.pk, user=self.admin
        )
        self.assertIsNone(copy2.category_id)  # catégorie de l'agenda de Bruno : pas dans celui d'Alice
        self.assertIsNone(copy.series)


class PersonalPagesTests(GlisserTestCase):
    def test_glisser_direct_sans_rien_a_confirmer(self):
        slot = self.personal_slot()
        self.login(self.prof_alice)
        url = self.url("staff:agenda_move", "personnel", slot.pk, jour="2035-03-07", debut="11:00",
                       prof=self.alice.pk, direct="1", fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn("data-auto-submit", html)
        self.assertIn('value="12:00"', html)  # la durée ne change pas

    def test_glisser_sur_un_rendez_vous_demande_confirmation(self):
        self.booking(starts_at=far(1, 15))
        slot = self.personal_slot()
        self.login(self.prof_alice)
        url = self.url("staff:agenda_move", "personnel", slot.pk, jour="2035-03-06", debut="15:00", direct="1")
        html = self.html(self.client.get(url))
        self.assertNotIn("data-auto-submit", html)
        self.assertIn("Déplacer quand même", html)

    def test_etirer(self):
        slot = self.personal_slot()
        self.login(self.prof_alice)
        url = self.url("staff:agenda_move", "personnel", slot.pk, jour_fin="2035-03-06", fin="12:30")
        html = self.html(self.client.get(url))
        self.assertIn('value="10:00"', html)
        self.assertIn('value="12:30"', html)
        response = self.client.post(
            self.url("staff:agenda_move", "personnel", slot.pk),
            {"prof": self.alice.pk, "jour": "2035-03-06", "debut": "10:00", "fin": "12:30",
             "modifie": slot.updated_at.isoformat()},
        )
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(local(slot.ends_at).strftime("%H:%M"), "12:30")
        event = self.events("staff_personal_slot_updated")[0]
        self.assertEqual(event.detail["fields"], ["ends_at"])

    def test_fin_avant_le_debut_refusee(self):
        slot = self.personal_slot()
        self.login(self.prof_alice)
        response = self.client.post(
            self.url("staff:agenda_move", "personnel", slot.pk),
            {"prof": self.alice.pk, "jour": "2035-03-06", "debut": "10:00", "fin": "09:00"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("La fin doit être après le début", self.html(response))

    def test_heure_du_changement_d_heure_refusee(self):
        slot = self.personal_slot(start=timeutils.aware(dt.date(2035, 3, 18), dt.time(1, 0)))
        self.login(self.prof_alice)
        response = self.client.post(
            self.url("staff:agenda_move", "personnel", slot.pk),
            {"prof": self.alice.pk, "jour": "2035-03-25", "debut": "02:30", "fin": "03:30"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Cette heure n'existe pas", self.html(response))

    def test_glisser_d_une_semaine_au_dela_du_changement_d_heure(self):
        slot = self.personal_slot(start=timeutils.aware(dt.date(2035, 3, 22), dt.time(10, 0)))
        self.login(self.prof_alice)
        url = self.url("staff:agenda_move", "personnel", slot.pk, jour="2035-03-29", debut="10:00")
        html = self.html(self.client.get(url))
        self.assertIn('value="11:00"', html)  # 10:00 – 11:00, heure d'été

    def test_lecture_seule_et_hors_perimetre(self):
        slot = self.personal_slot()
        self.login(self.prof_bruno)
        self.assertEqual(self.client.get(self.url("staff:agenda_move", "personnel", slot.pk)).status_code, 403)
        self.assertEqual(self.client.get(self.url("staff:agenda_copy", "personnel", slot.pk)).status_code, 403)
        bruno_slot = self.personal_slot(teacher=self.bruno)
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(self.url("staff:agenda_copy", "personnel", bruno_slot.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("staff:agenda_move", "inconnu", slot.pk)).status_code, 404)

    def test_dupliquer_par_defaut_le_lendemain_puis_coller(self):
        slot = self.personal_slot(note="Salle 3")
        self.login(self.prof_alice)
        html = self.html(self.client.get(self.url("staff:agenda_copy", "personnel", slot.pk)))
        self.assertIn('value="2035-03-07"', html)
        response = self.client.post(
            self.url("staff:agenda_copy", "personnel", slot.pk),
            {"prof": self.alice.pk, "jour": "2035-03-08", "debut": "14:00", "fin": "15:00"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PersonalSlot.objects.count(), 2)
        copy = PersonalSlot.objects.exclude(pk=slot.pk).get()
        self.assertEqual(copy.note, "Salle 3")
        self.assertEqual(self.events("staff_personal_slot_added")[0].detail["copied_from"], slot.pk)

    def test_boutons_dans_le_detail(self):
        slot = self.personal_slot()
        self.login(self.prof_alice)
        html = self.html(self.client.get(self.url("staff:personal_slot_detail", slot.pk, fragment="1")))
        self.assertIn("/gestion/agenda/deplacer/personnel/%d/" % slot.pk, html)
        self.assertIn("/gestion/agenda/dupliquer/personnel/%d/" % slot.pk, html)
        self.login(self.reader)
        html = self.html(self.client.get(self.url("staff:personal_slot_detail", slot.pk)))
        self.assertNotIn("/gestion/agenda/deplacer/", html)


# ---------------------------------------------------------------------------
# Ouvertures et fermetures : déplacer, étirer, copier
# ---------------------------------------------------------------------------


class ExceptionTests(GlisserTestCase):
    def test_fermeture_deplacee_garde_les_rendez_vous(self):
        booking = self.booking(starts_at=far(2, 10))
        closure = self.exception("closed", start=far(1, 9), end=far(1, 12))
        outcome = openings.reschedule(closure.pk, starts_at=far(2, 9), ends_at=far(2, 12))
        self.assertEqual(outcome.kept, 1)
        self.assertEqual(self.refresh(booking).status, Booking.Status.CONFIRMED)

    def test_page_fermeture_previent_des_rendez_vous_laisses(self):
        self.booking(starts_at=far(2, 10))
        closure = self.exception("closed", start=far(1, 9), end=far(1, 12))
        self.login(self.manager)
        url = self.url("staff:agenda_move", "fermeture", closure.pk, jour="2035-03-07", debut="09:00", direct="1",
                       depuis=far(1, 9).isoformat())
        html = self.html(self.client.get(url))
        self.assertIn("restera en place", html)
        self.assertNotIn("data-auto-submit", html)
        response = self.client.post(
            self.url("staff:agenda_move", "fermeture", closure.pk),
            {"prof": self.alice.pk, "jour": "2035-03-07", "debut": "09:00", "jour_fin": "2035-03-07", "fin": "12:00"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events("availability_closure_updated")[0].detail["bookings_kept"], 1)

    def test_morceau_d_une_fermeture_de_plusieurs_jours(self):
        # Fermeture du lundi 00:00 au mercredi 00:00, glissée par son morceau du mardi 09:00 vers le jeudi 09:00.
        closure = self.exception("closed", start=far(0, 0), end=far(2, 0))
        self.login(self.manager)
        url = self.url("staff:agenda_move", "fermeture", closure.pk, jour="2035-03-08", debut="09:00",
                       depuis=far(1, 9).isoformat())
        html = self.html(self.client.get(url))
        self.assertIn('value="2035-03-07"', html)  # début décalé de deux jours : mercredi 00:00
        self.assertIn('value="2035-03-09"', html)

    def test_ouverture_deplacee_vers_un_autre_professeur(self):
        own = AgendaCategory.objects.create(name="Réunion", color="#2c6e49", teacher=self.alice)
        opening = self.exception(category=own)
        outcome = openings.reschedule(opening.pk, starts_at=far(1, 13), ends_at=far(1, 16), teacher_id=self.bruno.pk)
        self.assertEqual(outcome.item.teacher_id, self.bruno.pk)
        self.assertIsNone(outcome.item.category_id)

    def test_ouverture_prioritaire_deplacee_previent_les_familles_d_une_date_limite(self):
        opening = self.exception(start=far(1, 9), end=far(1, 12), priority=True, priority_reason="", replace_hours=24)
        self.booking(starts_at=far(1, 15), priority_answer="no", priority_reason="élèves")
        with mock.patch.object(openings, "notify_postponed_deadlines", wraps=openings.notify_postponed_deadlines) as spy:
            openings.reschedule(opening.pk, starts_at=far(1, 14), ends_at=far(1, 17))
        before, after = spy.call_args.args
        self.assertEqual(before, {})
        self.assertEqual(len(after), 1)

    def test_glisser_une_ouverture_prioritaire_qui_previent_des_familles_demande_confirmation(self):
        opening = self.exception(start=far(1, 9), end=far(1, 12), priority=True, priority_reason="", replace_hours=24)
        booking = self.booking(starts_at=far(1, 15), priority_answer="no", priority_reason="élèves")
        self.login(self.manager)
        url = self.url("staff:agenda_move", "ouverture", opening.pk, jour="2035-03-06", debut="14:00", direct="1",
                       fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn("Une famille sera prévenue par e-mail", html)
        self.assertNotIn("data-auto-submit", html)
        # Rien n'a été écrit pour le calcul : l'ouverture et les e-mails sont inchangés.
        self.assertEqual(self.refresh(opening).starts_at, far(1, 9))
        self.assertFalse(OutboundEmail.objects.filter(booking=booking).exists())
        # Sans famille à prévenir (vers le mercredi), le glisser reste direct.
        url = self.url("staff:agenda_move", "ouverture", opening.pk, jour="2035-03-07", debut="09:00", direct="1",
                       fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn("data-auto-submit", html)
        self.assertNotIn("sera prévenue", html)

    def test_copie_d_une_ouverture_prioritaire_qui_previent_une_famille(self):
        opening = self.exception(start=far(1, 9), end=far(1, 12), priority=True, priority_reason="", replace_hours=24)
        self.booking(starts_at=far(2, 15), priority_answer="no", priority_reason="élèves")
        self.login(self.manager)
        url = self.url("staff:agenda_copy", "ouverture", opening.pk, jour="2035-03-07", debut="14:00", direct="1",
                       fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn("Une famille sera prévenue par e-mail", html)
        self.assertNotIn("data-auto-submit", html)
        self.assertEqual(AvailabilityException.objects.count(), 1)

    def test_ouverture_deplacee_ou_copiee_avertissements_de_la_page_modifier(self):
        # Durée des rendez-vous d'Alice : 30 minutes ; 50 minutes ne se découpent pas. Une fermeture recouvre le jeudi.
        # Le lundi, Alice n'a pas d'horaire habituel : l'ouverture a son propre découpage (sur ses horaires du mardi ou
        # du mercredi, une fin à 09:50 serait refusée avec des heures proposées, test_agenda_decoupage).
        opening = self.exception(start=far(1, 9), end=far(1, 12))
        self.exception("closed", start=far(3, 9), end=far(3, 10))
        self.login(self.manager)
        response = self.client.post(
            self.url("staff:agenda_move", "ouverture", opening.pk),
            {"prof": self.alice.pk, "jour": "2035-03-12", "debut": "09:00", "jour_fin": "2035-03-12", "fin": "09:50"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("pas un multiple de la durée", " ".join(self.messages_of(response)))
        response = self.client.post(
            self.url("staff:agenda_copy", "ouverture", opening.pk),
            {"prof": self.alice.pk, "jour": "2035-03-08", "debut": "09:00", "jour_fin": "2035-03-08", "fin": "11:00"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("une fermeture recouvre ces créneaux", " ".join(self.messages_of(response)))

    def test_copie_d_une_ouverture_et_d_une_fermeture(self):
        opening = self.exception(reason="Stage", priority=True, priority_reason="élèves de 3e", replace_hours=48,
                                 color="#123456")
        closure = self.exception("closed", start=far(2, 9), end=far(2, 10), reason="Réunion")
        self.login(self.manager)
        response = self.client.post(
            self.url("staff:agenda_copy", "ouverture", opening.pk),
            {"prof": self.alice.pk, "jour": "2035-03-13", "debut": "09:00", "jour_fin": "2035-03-13", "fin": "12:00"},
        )
        self.assertEqual(response.status_code, 302)
        copy = AvailabilityException.objects.filter(kind="open").exclude(pk=opening.pk).get()
        self.assertEqual((copy.reason, copy.priority, copy.priority_reason, copy.replace_hours, copy.color),
                         ("Stage", True, "élèves de 3e", 48, "#123456"))
        self.client.post(
            self.url("staff:agenda_copy", "fermeture", closure.pk),
            {"prof": self.alice.pk, "jour": "2035-03-14", "debut": "09:00", "jour_fin": "2035-03-14", "fin": "10:00"},
        )
        self.assertEqual(AvailabilityException.objects.filter(kind="closed").count(), 2)
        self.assertTrue(self.events("availability_closure_created")[0].detail["copied_from"], closure.pk)

    def test_lecteur_ne_peut_rien(self):
        opening = self.exception()
        self.login(self.reader)
        for name in ("staff:agenda_move", "staff:agenda_copy"):
            self.assertEqual(self.client.get(self.url(name, "ouverture", opening.pk)).status_code, 403)
            response = self.client.post(
                self.url(name, "ouverture", opening.pk),
                {"prof": self.alice.pk, "jour": "2035-03-07", "debut": "09:00", "jour_fin": "2035-03-07",
                 "fin": "12:00"},
            )
            self.assertEqual(response.status_code, 403)
        self.assertEqual(AvailabilityException.objects.count(), 1)
        self.assertEqual(AvailabilityException.objects.get().starts_at, far(1, 9))


# ---------------------------------------------------------------------------
# Répéter chaque semaine
# ---------------------------------------------------------------------------


class PersonalSeriesTests(GlisserTestCase):
    def add_series(self, until="2035-03-27", **extra):
        self.login(self.prof_alice)
        data = {"prof": self.alice.pk, "date": "2035-03-06", "start_time": "10:00", "end_time": "11:00",
                "title": "Chorale", "blocks_bookings": "on", "repeat": "on", "until": until, "category": "",
                "reminder": "0"}
        data.update(extra)
        return self.client.post(self.url("staff:personal_slot_add"), data)

    def test_ajout_d_une_serie(self):
        response = self.add_series()
        self.assertEqual(response.status_code, 302, self.html(response) if response.status_code == 200 else "")
        slots = list(PersonalSlot.objects.order_by("starts_at"))
        self.assertEqual([local(s.starts_at).strftime("%d/%m %H:%M") for s in slots],
                         ["06/03 10:00", "13/03 10:00", "20/03 10:00", "27/03 10:00"])  # 27 mars : heure d'été
        self.assertEqual(len({s.series for s in slots}), 1)
        self.assertIsNotNone(slots[0].series)
        self.assertEqual(self.events("staff_personal_slot_added")[0].detail["series_count"], 4)
        self.assertIn("chaque semaine", " ".join(self.messages_of(response)))

    def test_date_de_fin_verifiee(self):
        for until, text in (("", "jusqu'à quelle date"), ("2035-03-08", "au moins une semaine"),
                            ("2037-01-01", "un an après")):
            with self.subTest(until=until):
                response = self.add_series(until=until)
                self.assertEqual(response.status_code, 200)
                self.assertIn(text, self.html(response))
        self.assertEqual(PersonalSlot.objects.count(), 0)

    def test_rendez_vous_sous_une_des_dates_a_confirmer(self):
        booking = self.booking(starts_at=far(8, 10))  # mardi 13 mars, 10:00
        response = self.add_series()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PersonalSlot.objects.count(), 0)
        response = self.add_series(confirmer="1", rdv_vus=str(booking.pk))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PersonalSlot.objects.count(), 4)

    def test_modifier_toute_la_serie_ou_une_seule_date(self):
        self.add_series()
        slots = list(PersonalSlot.objects.order_by("starts_at"))
        second = slots[1]
        form = {"date": "2035-03-13", "start_time": "14:00", "end_time": "15:30", "title": "Chorale 2",
                "blocks_bookings": "on", "modifie": second.updated_at.isoformat(), "category": "", "reminder": "0"}
        # Une seule date.
        response = self.client.post(self.url("staff:personal_slot_edit", second.pk), {**form, "scope": "one"})
        self.assertEqual(response.status_code, 302)
        titles = [s.title for s in PersonalSlot.objects.order_by("starts_at")]
        self.assertEqual(titles, ["Chorale", "Chorale 2", "Chorale", "Chorale"])
        # Toute la série : heures et titre partout (le 27 mars, heure d'été, aussi à 14:00).
        second.refresh_from_db()
        form.update(modifie=second.updated_at.isoformat(), title="Chorale 3", start_time="15:00", end_time="16:00")
        response = self.client.post(self.url("staff:personal_slot_edit", second.pk), {**form, "scope": "series"})
        self.assertEqual(response.status_code, 302)
        rows = [(s.title, local(s.starts_at).strftime("%d/%m %H:%M")) for s in PersonalSlot.objects.order_by("starts_at")]
        self.assertEqual(rows, [("Chorale 3", "06/03 15:00"), ("Chorale 3", "13/03 15:00"),
                                ("Chorale 3", "20/03 15:00"), ("Chorale 3", "27/03 15:00")])
        self.assertEqual(self.events("staff_personal_slot_updated")[-1].detail["series_count"], 4)

    def test_dates_passees_ne_changent_pas(self):
        self.add_series()
        slots = list(PersonalSlot.objects.order_by("starts_at"))
        later = timeutils.aware(dt.date(2035, 3, 14), dt.time(9, 0))
        with frozen(later):
            members = personal.series_members(slots[2], later)
            self.assertEqual([m.pk for m in members], [slots[2].pk, slots[3].pk])
            count, _values = personal.delete_series(slots[2].pk, now=later)
        self.assertEqual(count, 2)
        self.assertEqual(list(PersonalSlot.objects.order_by("starts_at")), slots[:2])

    def test_suppression_d_une_date_ou_de_la_serie(self):
        self.add_series()
        first = PersonalSlot.objects.order_by("starts_at").first()
        html = self.html(self.client.get(self.url("staff:personal_slot_delete", first.pk)))
        self.assertIn("Toute la série (4", html)
        self.client.post(self.url("staff:personal_slot_delete", first.pk), {"scope": "one"})
        self.assertEqual(PersonalSlot.objects.count(), 3)
        second = PersonalSlot.objects.order_by("starts_at").first()
        response = self.client.post(self.url("staff:personal_slot_delete", second.pk), {"scope": "series"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PersonalSlot.objects.count(), 0)
        self.assertEqual(self.events("staff_personal_slot_deleted")[-1].detail["series_count"], 3)

    def test_deplacer_une_date_ne_touche_pas_les_autres(self):
        self.add_series()
        first = PersonalSlot.objects.order_by("starts_at").first()
        personal.reschedule(first.pk, starts_at=far(2, 10), ends_at=far(2, 11))
        self.assertEqual(PersonalSlot.objects.filter(series=first.series).count(), 4)
        self.assertEqual(PersonalSlot.objects.filter(starts_at=far(1, 10)).count(), 0)
        self.assertEqual(PersonalSlot.objects.filter(starts_at=far(8, 10)).count(), 1)


class OpeningSeriesTests(GlisserTestCase):
    def add_url(self):
        return self.url("administration:availability_open_add", self.alice.pk)

    def test_ajout_modification_suppression_de_la_serie(self):
        self.login(self.prof_alice)
        data = {"date": "2035-03-08", "start_time": "09:00", "end_time": "12:00", "reason": "Stage",
                "repeat": "on", "until": "2035-03-29", "category": "", "reminder": "0"}
        response = self.client.post(self.add_url(), data)
        self.assertEqual(response.status_code, 302)
        items = list(AvailabilityException.objects.order_by("starts_at"))
        self.assertEqual(len(items), 4)
        self.assertEqual(len({item.series for item in items}), 1)
        self.assertEqual(self.events("availability_open_added")[0].detail["series_count"], 4)
        # Modifier toute la série depuis la deuxième date.
        second = items[1]
        edit = {"date": "2035-03-15", "start_time": "10:00", "end_time": "12:00", "reason": "Stage 2",
                "category": "", "reminder": "0", "scope": "series"}
        response = self.client.post(self.url("administration:availability_open_edit", second.pk), edit)
        self.assertEqual(response.status_code, 302)
        rows = [(i.reason, local(i.starts_at).strftime("%d/%m %H:%M")) for i in
                AvailabilityException.objects.order_by("starts_at")]
        self.assertEqual(rows, [("Stage 2", "08/03 10:00"), ("Stage 2", "15/03 10:00"), ("Stage 2", "22/03 10:00"),
                                ("Stage 2", "29/03 10:00")])
        # Supprimer une date, puis la série.
        page = self.html(self.client.get(self.url("administration:availability_open_delete", second.pk)))
        self.assertIn("Toute la série", page)
        self.client.post(self.url("administration:availability_open_delete", second.pk), {"scope": "one"})
        self.assertEqual(AvailabilityException.objects.count(), 3)
        last = AvailabilityException.objects.order_by("starts_at").last()
        self.client.post(self.url("administration:availability_open_delete", last.pk), {"scope": "series"})
        self.assertEqual(AvailabilityException.objects.count(), 0)

    def test_sans_repetition_rien_ne_change(self):
        self.login(self.prof_alice)
        data = {"date": "2035-03-08", "start_time": "09:00", "end_time": "12:00", "reason": "", "category": "",
                "reminder": "0"}
        self.assertEqual(self.client.post(self.add_url(), data).status_code, 302)
        item = AvailabilityException.objects.get()
        self.assertIsNone(item.series)
        html = self.html(self.client.get(self.url("administration:availability_open_edit", item.pk)))
        self.assertNotIn('name="scope"', html)


# ---------------------------------------------------------------------------
# Grille de l'agenda : ce que lit le script
# ---------------------------------------------------------------------------


class GridAttributesTests(GlisserTestCase):
    def agenda(self, user, **query):
        self.login(user)
        query.setdefault("semaine", FAR_MONDAY.isoformat())
        query.setdefault("prof", self.alice.pk)
        return self.html(self.client.get(self.url("staff:agenda", **query)))

    def test_agent_qui_gere(self):
        self.personal_slot()
        self.exception("closed", start=far(2, 9), end=far(2, 10))
        html = self.agenda(self.prof_alice)
        self.assertIn('data-move-base="/gestion/agenda/deplacer/SORTE/0/"', html)
        self.assertIn('data-copy-base="/gestion/agenda/dupliquer/SORTE/0/"', html)
        self.assertIn("data-copyable data-resizable", html)
        self.assertIn("data-shown-starts=", html)
        self.assertIn("faire glisser une case", html)

    def test_lecteur_rien(self):
        self.personal_slot()
        html = self.agenda(self.reader)
        self.assertNotIn("data-move-base", html)
        self.assertNotIn("data-copyable", html)
        self.assertNotIn("faire glisser une case", html)

    def test_vue_tous_les_professeurs(self):
        self.personal_slot()
        html = self.agenda(self.manager, prof="")
        self.assertIn("data-several", html)

    def test_liste_de_la_semaine_boutons(self):
        self.exception(series=series.new_id())
        html = self.agenda(self.prof_alice)
        # Créneaux ponctuels répétés (une fermeture répétée dirait « Répétée chaque semaine »).
        self.assertIn("Répétés chaque semaine", html)
        self.assertIn("/gestion/agenda/deplacer/ouverture/", html)
        self.assertIn("/gestion/agenda/dupliquer/ouverture/", html)


# ---------------------------------------------------------------------------
# Concurrence : deux agents glissent en même temps deux rendez-vous vers la même heure
# ---------------------------------------------------------------------------


class DropConcurrencyTests(TransactionTestCase):
    """Vraies transactions et vrais verrous PostgreSQL : un seul déplacement aboutit, l'autre est refusé sans rien
    modifier (verrou du professeur, puis contrainte d'exclusion)."""

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        self.manager = make_user(StaffUser.Role.MANAGER, contacts="all")
        self.first = make_booking(self.teacher, far(1, 10))
        self.second = make_booking(self.teacher, far(1, 11))

    def test_un_seul_deplacement_aboutit(self):
        results = {}
        barrier = threading.Barrier(2)

        def mover(booking, name):
            def run():
                close_old_connections()
                try:
                    barrier.wait(timeout=10)
                    with frozen():
                        booking_service.move_booking(
                            booking_id=booking.pk, new_starts_at=far(1, 15), expected_version=booking.version,
                            actor=Actor.staff(self.manager), notify_family=False,
                        )
                    results[name] = "ok"
                except booking_service.SlotUnavailable:
                    results[name] = "pris"
                except Exception as exc:  # noqa: BLE001
                    results[name] = repr(exc)
                finally:
                    connection.close()

            return run

        threads = [threading.Thread(target=mover(self.first, "a")), threading.Thread(target=mover(self.second, "b"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(results.values()), ["ok", "pris"])
        at_three = Booking.objects.filter(starts_at=far(1, 15)).count()
        self.assertEqual(at_three, 1)
        self.assertEqual(Booking.objects.filter(starts_at__in=[far(1, 10), far(1, 11)]).count(), 1)
