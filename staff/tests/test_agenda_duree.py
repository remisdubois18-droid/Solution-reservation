"""Changer la durée d'un rendez-vous (version 0.6.1).

Décision du propriétaire : « Étirer la durée d'un rendez-vous : oui si personne n'a réservé là où l'étirement va, il
ne faut pas de chevauchement. » Service core.services.booking.change_duration, page « Changer la durée »
(staff/agenda_moves.agenda_duration), poignée du bas de la case dans l'agenda. Heure figée dans chaque test.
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
    AvailabilityException,
    Booking,
    BookingEvent,
    OutboundEmail,
    PersonalSlot,
    SecurityEvent,
    SiteSettings,
    StaffUser,
)
from core.services import availability, mail, priority
from core.services import booking as booking_service
from core.services.booking import Actor, StudentInput
from core.tests.factories import make_booking, make_teacher, make_user
from notifications.services import send_pending_emails
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far, hidden_value

NOW = timeutils.aware(dt.date(2035, 3, 1), dt.time(10, 0))
TUESDAY = FAR_MONDAY + dt.timedelta(days=1)


def frozen(moment=NOW):
    return mock.patch.object(timeutils, "now", return_value=moment)


def local(moment):
    return timeutils.to_local(moment)


def hhmm(moment):
    return local(moment).strftime("%H:%M")


class DureeTestCase(StaffTestCase):
    def setUp(self):
        super().setUp()
        patcher = frozen()
        patcher.start()
        self.addCleanup(patcher.stop)

    def change(self, booking, end, **options):
        options.setdefault("actor", Actor.staff(self.manager))
        return booking_service.change_duration(
            booking_id=booking.pk, new_ends_at=end, expected_version=booking.version, **options
        )

    def family_mails(self, kind="family_moved"):
        return list(OutboundEmail.objects.filter(kind=kind))

    def free_starts(self, teacher=None, day=TUESDAY):
        """Heures des créneaux proposés aux familles ce jour-là."""
        slots = availability.free_slots(teacher or self.alice, day, enforce_horizon=False)
        return [hhmm(slot.starts_at) for slot in slots]


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ChangeDurationServiceTests(DureeTestCase):
    def test_etirer_sur_un_creneau_libre(self):
        booking = self.booking()  # mardi 14:00 – 14:30
        self.assertIn("14:30", self.free_starts())
        changed = self.change(booking, far(1, 15))
        booking.refresh_from_db()
        self.assertEqual((hhmm(booking.starts_at), hhmm(booking.ends_at)), ("14:00", "15:00"))
        self.assertEqual(booking.version, 2)
        self.assertFalse(changed.outside_hours)
        # Le créneau recouvert n'est plus proposé aux familles.
        self.assertNotIn("14:30", self.free_starts())
        self.assertIn("15:00", self.free_starts())
        event = BookingEvent.objects.get(booking=booking, action="moved")
        self.assertEqual(event.changes[booking_service.DURATION_CHANGED_KEY], {"avant": 30, "après": 60})
        self.assertEqual(hhmm(dt.datetime.fromisoformat(event.changes["avant"]["ends_at"])), "14:30")

    def test_e_mail_de_changement_d_horaire_a_la_famille(self):
        booking = self.booking()
        self.change(booking, far(1, 15))
        (email_row,) = self.family_mails()
        self.assertIn("La durée de votre rendez-vous", email_row.body_text)
        self.assertIn("14:00 – 14:30", email_row.body_text)  # ancien horaire
        self.assertIn("15:00", email_row.body_text)
        self.assertIn("Horaire modifié", email_row.subject)

    def test_professeur_prevenu(self):
        self.alice.notify_each_event = True
        self.alice.save()
        booking = self.booking()
        self.change(booking, far(1, 15))
        row = OutboundEmail.objects.filter(kind=mail.TEACHER_EVENT_KIND).last()
        self.assertIn("La durée d'un rendez-vous a changé", row.body_text)
        self.assertIn("Durée modifiée", row.subject)

    def test_raccourcir_libere_le_creneau(self):
        booking = self.booking(minutes=60)  # 14:00 – 15:00
        self.assertNotIn("14:30", self.free_starts())
        self.change(booking, far(1, 14, 30))
        booking.refresh_from_db()
        self.assertEqual(booking.duration, 30)
        self.assertIn("14:30", self.free_starts())

    def test_refus_autre_rendez_vous(self):
        booking = self.booking()
        self.booking(starts_at=far(1, 14, 30), student_first_name="Noah")
        with self.assertRaises(booking_service.DurationRefused) as caught:
            self.change(booking, far(1, 15))
        self.assertIn("un autre rendez-vous (14:30 – 15:00)", caught.exception.message)
        self.assertEqual(self.refresh(booking).duration, 30)
        self.assertEqual(self.family_mails(), [])

    def test_refus_reservation_en_attente(self):
        booking = self.booking()
        self.booking(starts_at=far(1, 14, 30), status=Booking.Status.PENDING, confirm_by=far(1, 12))
        with self.assertRaises(booking_service.DurationRefused) as caught:
            self.change(booking, far(1, 15))
        self.assertIn("réservation en attente de confirmation", caught.exception.message)

    def test_refus_demande_prioritaire(self):
        # Une demande prioritaire n'occupe pas le créneau (contrainte), mais la décision du propriétaire l'inclut.
        booking = self.booking()
        self.booking(starts_at=far(1, 14, 30), status=Booking.Status.CLAIM, confirm_by=far(1, 12))
        with self.assertRaises(booking_service.DurationRefused) as caught:
            self.change(booking, far(1, 15))
        self.assertIn("demande prioritaire en attente", caught.exception.message)

    def test_un_rendez_vous_annule_ne_gene_pas(self):
        booking = self.booking()
        self.booking(starts_at=far(1, 14, 30), status=Booking.Status.CANCELLED)
        self.change(booking, far(1, 15))
        self.assertEqual(self.refresh(booking).duration, 60)

    def test_refus_creneau_personnel_bloquant(self):
        booking = self.booking()
        start = far(1, 14, 45)
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=start, ends_at=start + dt.timedelta(minutes=30), title="Réunion",
            blocks_bookings=True,
        )
        with self.assertRaises(booking_service.DurationRefused) as caught:
            self.change(booking, far(1, 15))
        self.assertIn("le créneau personnel « Réunion » (14:45 – 15:15)", caught.exception.message)

    def test_note_personnelle_non_bloquante_permise(self):
        booking = self.booking()
        start = far(1, 14, 30)
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=start, ends_at=start + dt.timedelta(minutes=30), title="Note",
            blocks_bookings=False,
        )
        self.change(booking, far(1, 15))
        self.assertEqual(self.refresh(booking).duration, 60)

    def test_refus_fermeture(self):
        booking = self.booking()
        AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=far(1, 14, 30), ends_at=far(1, 18), reason="Concert"
        )
        with self.assertRaises(booking_service.DurationRefused) as caught:
            self.change(booking, far(1, 15))
        self.assertIn("une fermeture (14:30 – 18:00)", caught.exception.message)

    def test_seul_l_ajout_est_verifie(self):
        # Une fermeture déjà sous le rendez-vous (posée sans annuler) n'empêche pas de le raccourcir.
        booking = self.booking(minutes=60)
        AvailabilityException.objects.create(teacher=self.alice, kind="closed", starts_at=far(1, 14), ends_at=far(1, 15))
        self.change(booking, far(1, 14, 30))
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_rendez_vous_d_un_autre_professeur_ne_gene_pas(self):
        booking = self.booking()
        self.booking(teacher=self.bruno, starts_at=far(1, 14, 30))
        self.change(booking, far(1, 15))
        self.assertEqual(self.refresh(booking).duration, 60)

    def test_hors_des_heures_d_ouverture_permis_et_signale(self):
        booking = self.booking(starts_at=far(1, 17, 30))  # Alice ouvre jusqu'à 18:00
        changed = self.change(booking, far(1, 18, 30))
        self.assertTrue(changed.outside_hours)
        self.assertEqual(hhmm(self.refresh(booking).ends_at), "18:30")

    def test_durees_refusees(self):
        booking = self.booking()
        cases = {
            far(1, 14, 10): "au moins 15",
            far(1, 18, 15): "au plus 4",
            far(1, 14, 40): "quart d'heure",
            far(1, 13, 45): "après le début",
            far(2, 9): "le même jour",
        }
        for end, words in cases.items():
            with self.subTest(end=end), self.assertRaises(booking_service.DurationRefused) as caught:
                self.change(booking, end)
            self.assertIn(words, caught.exception.message)
        with self.assertRaises(booking_service.DurationRefused):
            self.change(booking, far(1, 14, 30))  # déjà sa durée
        self.assertEqual(self.refresh(booking).version, 1)

    def test_debut_non_aligne_sur_le_quart_d_heure(self):
        # Professeur aux créneaux de 20 minutes : 14:20 – 14:40 peut aller jusqu'à 15:00 (fin au quart d'heure).
        booking = self.booking(starts_at=far(1, 14, 20), minutes=20)
        self.change(booking, far(1, 15))
        self.assertEqual(self.refresh(booking).duration, 40)

    def test_sans_prevenir_la_famille(self):
        booking = self.booking()
        changed = self.change(booking, far(1, 15), notify_family=False)
        self.assertEqual(self.family_mails(), [])
        self.assertIsNone(changed.family_email_refreshed)
        event = BookingEvent.objects.get(booking=booking, action="moved")
        self.assertTrue(event.changes[booking_service.FAMILY_NOT_NOTIFIED_KEY])

    def test_sans_prevenir_la_confirmation_en_file_part_au_nouvel_horaire(self):
        booking = self.booking()
        old = booking_service.queue_family_email("family_confirmation", booking, "v1")
        changed = self.change(booking, far(1, 15), notify_family=False)
        self.assertEqual(changed.family_email_refreshed, "family_confirmation")
        old.refresh_from_db()
        self.assertEqual(old.status, OutboundEmail.Status.CANCELLED)
        fresh = OutboundEmail.objects.get(booking=booking, kind="family_confirmation", status="pending")
        self.assertIn("15:00", fresh.body_text)

    def test_reservation_en_attente_recoit_sa_nouvelle_demande(self):
        booking = self.booking(status=Booking.Status.PENDING, confirm_by=far(1, 12))
        self.change(booking, far(1, 15), notify_family=False)
        requests = OutboundEmail.objects.filter(booking=booking).exclude(kind=mail.TEACHER_EVENT_KIND)
        self.assertTrue(requests.exists())
        self.assertEqual(self.family_mails(), [])
        self.assertEqual(self.refresh(booking).status, Booking.Status.PENDING)

    def test_rendez_vous_commence_refuse(self):
        booking = self.booking()
        with frozen(far(1, 14, 5)), self.assertRaises(booking_service.InvalidStatus):
            self.change(booking, far(1, 15))
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_version_perimee(self):
        booking = self.booking()
        Booking.objects.filter(pk=booking.pk).update(version=5)
        with self.assertRaises(booking_service.VersionConflict):
            self.change(booking, far(1, 15))

    def test_famille_refusee(self):
        booking = self.booking()
        with self.assertRaises(booking_service.InvalidStatus):
            self.change(booking, far(1, 15), actor=Actor.family())

    def test_annule_refuse(self):
        booking = self.booking(status=Booking.Status.CANCELLED)
        with self.assertRaises(booking_service.InvalidStatus):
            self.change(booking, far(1, 15))

    def test_non_remplacable_etire_ne_rend_pas_le_creneau_suivant_remplacable(self):
        # Ouverture prioritaire 14:00 – 16:00 ; « Non » à 14:00, étiré jusqu'à 15:00. 14:30 est recouvert : il n'est
        # pas proposé, même aux élèves prioritaires ; 14:00 (son propre créneau) reste remplaçable.
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(1, 14), ends_at=far(1, 16), priority=True,
            priority_reason="exam", replace_hours=24,
        )
        booking = self.booking(priority_reason="exam", priority_answer=priority.NO)
        self.change(booking, far(1, 15))
        slots = availability.free_slots(self.alice, TUESDAY, enforce_horizon=False, include_replaceable=True)
        replaceable = {hhmm(slot.starts_at) for slot in slots if slot.replaces is not None}
        offered = {hhmm(slot.starts_at) for slot in slots}
        self.assertEqual(replaceable, {"14:00"})
        self.assertNotIn("14:30", offered)


class ChangeOverClockChangeTests(DureeTestCase):
    """Heure figée ; dimanche 25 mars 2035 : à 02:00, les horloges passent à 03:00."""

    def setUp(self):
        super().setUp()
        self.sunday = dt.date(2035, 3, 25)
        self.teacher = make_teacher("Dora Nuit", windows=((6, "00:00", "06:00"),))

    def test_duree_en_temps_reel(self):
        booking = make_booking(self.teacher, timeutils.aware(self.sunday, dt.time(1, 30)))
        self.change(booking, timeutils.aware(self.sunday, dt.time(3, 30)))
        booking.refresh_from_db()
        self.assertEqual(booking.duration, 60)  # 01:30 → 03:30 à l'horloge : une heure réelle
        self.assertEqual(hhmm(booking.ends_at), "03:30")

    def test_page_refuse_une_heure_qui_n_existe_pas(self):
        booking = make_booking(self.teacher, timeutils.aware(self.sunday, dt.time(1, 0)))
        self.login(self.manager)
        response = self.client.get(self.url("staff:agenda_duration", "rendez-vous", booking.pk, fin="02:30"))
        self.assertContains(response, "Cette heure n&#x27;existe pas")
        self.assertNotContains(response, "Changer la durée du rendez-vous de Léa")


# ---------------------------------------------------------------------------
# E-mail au professeur : la nouvelle durée, sans invitation d'agenda jointe (lien avec Outlook retiré)
# ---------------------------------------------------------------------------


class DurationTeacherEmailTests(DureeTestCase):
    def test_nouvel_horaire_sans_invitation_jointe(self):
        # Base venue d'une version qui avait le lien avec Outlook : l'ancienne case « invitations » vaut « activé ».
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(outlook_invitations_enabled=True)
        self.alice.notify_each_event = True
        self.alice.save()
        booking, _ = booking_service.create_booking(
            teacher_id=self.alice.pk,
            starts_at=far(1, 14),
            student=StudentInput("Dupont", "Camille", "famille@example.invalid", "Piano", "", ""),
            actor=Actor.family(),
        )
        send_pending_emails()  # l'annonce du rendez-vous est partie : le changement de durée est un nouvel avis
        self.change(booking, far(1, 15))
        row = OutboundEmail.objects.filter(kind=mail.TEACHER_EVENT_KIND).order_by("pk").last()
        self.assertTrue(row.subject.startswith("Durée modifiée"), row.subject)
        self.assertIn("Horaire : 14:00 – 15:00 (60 min)", row.body_text)
        self.assertEqual(row.calendar_text, "")
        self.assertNotIn("Outlook", row.subject + row.body_text)


# ---------------------------------------------------------------------------
# Page « Changer la durée »
# ---------------------------------------------------------------------------


class DurationPageTests(DureeTestCase):
    def duration_url(self, booking, **query):
        return self.url("staff:agenda_duration", "rendez-vous", booking.pk, **query)

    def html(self, response):
        return html_module.unescape(response.content.decode())

    def post(self, booking, fin="15:00", vu="15:00", prevenir=True, **extra):
        data = {"fin": fin, "version": booking.version, "vu": vu, "prevenir_vu": "1", **extra}
        if prevenir:
            data["prevenir"] = "on"
        return self.client.post(self.duration_url(booking), data)

    def test_question_de_la_poignee(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.client.get(self.duration_url(booking, fin="15:00", fragment="1"))
        html = self.html(response)
        self.assertIn("Changer la durée du rendez-vous de Léa : 14:00 – 15:00 ?", html)
        self.assertIn("(1 h au lieu de 30 min)", html)
        self.assertRegex(html, r'name="prevenir"[^>]*checked')
        self.assertIn("data-refresh-question", html)
        self.assertEqual(hidden_value(response, "vu"), "15:00")
        self.assertEqual(self.refresh(booking).duration, 30)  # rien ne change en GET

    def test_chevauchement_annonce_avant_de_confirmer(self):
        booking = self.booking()
        self.booking(starts_at=far(1, 14, 30))
        self.login(self.manager)
        html = self.html(self.client.get(self.duration_url(booking, fin="15:00")))
        self.assertIn("Impossible : le rendez-vous chevaucherait", html)
        self.assertIn("un autre rendez-vous (14:30 – 15:00)", html)

    def test_hors_des_heures_averti(self):
        booking = self.booking(starts_at=far(1, 17, 30))
        self.login(self.manager)
        html = self.html(self.client.get(self.duration_url(booking, fin="18:30")))
        self.assertIn("dépasserait les horaires habituels", html)

    def test_confirmer(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post(booking)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(hhmm(self.refresh(booking).ends_at), "15:00")
        messages = self.messages_of(response)
        self.assertTrue(any("Durée du rendez-vous changée" in text and "informée par e-mail" in text for text in messages))
        (event,) = SecurityEvent.objects.filter(kind="staff_booking_duration_changed")
        self.assertEqual((event.detail["minutes_before"], event.detail["minutes_after"]), (30, 60))
        self.assertEqual(event.detail["booking"], booking.pk)
        self.assertEqual(len(self.family_mails()), 1)

    def test_confirmer_hors_des_heures(self):
        booking = self.booking(starts_at=far(1, 17, 30))
        self.login(self.manager)
        response = self.post(booking, fin="18:30", vu="18:30")
        self.assertEqual(hhmm(self.refresh(booking).ends_at), "18:30")
        self.assertTrue(any("dépasse les horaires habituels" in text for text in self.messages_of(response)))
        event = SecurityEvent.objects.get(kind="staff_booking_duration_changed")
        self.assertTrue(event.detail["outside_hours"])

    def test_sans_prevenir_la_famille(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post(booking, prevenir=False)
        self.assertEqual(self.refresh(booking).duration, 60)
        self.assertEqual(self.family_mails(), [])
        self.assertTrue(any("pensez à la prévenir" in text for text in self.messages_of(response)))
        event = SecurityEvent.objects.get(kind="staff_booking_duration_changed")
        self.assertIs(event.detail["family_notified"], False)

    def test_question_non_vue_reposee(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post(booking, fin="15:30", vu="15:00")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Vous avez changé l'heure de fin", self.html(response))
        self.assertIn("14:00 – 15:30 ?", self.html(response))
        self.assertEqual(self.refresh(booking).duration, 30)
        response = self.post(booking, fin="15:30", vu="")
        self.assertIn("Rien n'a encore changé", self.html(response))
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_chevauchement_refuse_a_l_envoi(self):
        booking = self.booking()
        self.login(self.manager)
        page = self.client.get(self.duration_url(booking, fin="15:00"))
        self.assertNotIn("chevaucherait", self.html(page))
        self.booking(starts_at=far(1, 14, 30))  # réservé entre-temps
        response = self.post(booking)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Le rendez-vous chevaucherait un autre rendez-vous (14:30 – 15:00)", self.html(response))
        self.assertEqual(self.refresh(booking).duration, 30)
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_booking_duration_changed").exists())

    def test_version_perimee(self):
        booking = self.booking()
        self.login(self.manager)
        Booking.objects.filter(pk=booking.pk).update(version=3)
        response = self.post(booking)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(any("modifié entre-temps" in text for text in self.messages_of(response)))
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_fin_invalide(self):
        booking = self.booking()
        self.login(self.manager)
        response = self.post(booking, fin="14:40", vu="14:40")
        self.assertEqual(response.status_code, 200)
        self.assertIn("au quart d'heure près", self.html(response))

    def test_rendez_vous_commence(self):
        booking = self.booking()
        self.login(self.manager)
        with frozen(far(1, 14, 5)):
            response = self.client.get(self.duration_url(booking, fin="15:00"))
        self.assertEqual(response.status_code, 409)

    def test_historique(self):
        booking = self.booking()
        self.login(self.manager)
        self.post(booking)
        html = self.html(self.client.get(self.url("staff:booking_detail", booking.pk)))
        self.assertIn("Changement de durée", html)
        self.assertIn("Durée : 30 min → 1 h", html)

    def test_page_sans_script_puis_confirmation(self):
        # Bouton « Changer la durée » du détail : page sans heure choisie ; le premier envoi pose la question.
        booking = self.booking()
        self.login(self.manager)
        detail = self.html(self.client.get(self.url("staff:booking_detail", booking.pk)))
        self.assertIn(f"/gestion/agenda/duree/rendez-vous/{booking.pk}/", detail)
        self.assertIn("Changer la durée", detail)
        page = self.client.get(self.duration_url(booking))
        self.assertEqual(page.status_code, 200)
        self.assertIn('value="14:30"', self.html(page))
        first = self.client.post(
            self.duration_url(booking), {"fin": "15:15", "version": booking.version, "prevenir": "on", "prevenir_vu": "1"}
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(hidden_value(first, "vu"), "15:15")
        self.assertEqual(self.post(booking, fin="15:15", vu="15:15").status_code, 302)
        self.assertEqual(self.refresh(booking).duration, 75)


class DurationRightsTests(DureeTestCase):
    def duration_url(self, booking, **query):
        return self.url("staff:agenda_duration", "rendez-vous", booking.pk, **query)

    def post_as(self, user, booking, client=None):
        client = client or self.client
        self.login(user, client)
        return client.post(
            self.duration_url(booking), {"fin": "15:00", "vu": "15:00", "version": booking.version, "prevenir": "on"}
        )

    def test_roles_qui_gerent(self):
        for user in (self.admin, self.manager, self.manager_alice, self.prof_alice, self.prof_carla):
            with self.subTest(user=user.role):
                booking = self.booking()
                self.assertEqual(self.post_as(user, booking).status_code, 302)
                self.assertEqual(self.refresh(booking).duration, 60)
                booking.delete()

    def test_lecteur_403(self):
        booking = self.booking()
        for user in (self.reader, self.reader_alice):
            with self.subTest(user=user.pk):
                self.assertEqual(self.post_as(user, booking).status_code, 403)
                self.login(user)
                self.assertEqual(self.client.get(self.duration_url(booking, fin="15:00")).status_code, 403)
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_hors_perimetre_404_et_journal(self):
        booking = self.booking(teacher=self.bruno)
        self.assertEqual(self.post_as(self.manager_alice, booking).status_code, 404)
        self.assertEqual(self.refresh(booking).duration, 30)
        refused = SecurityEvent.objects.filter(kind="staff_action_refused")
        self.assertTrue(any(event.detail.get("action") == "agenda_duration" for event in refused))

    def test_professeur_d_un_autre_agenda(self):
        booking = self.booking()
        self.assertIn(self.post_as(self.prof_bruno, booking).status_code, (403, 404))
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_autre_sorte_404(self):
        slot = PersonalSlot.objects.create(teacher=self.alice, starts_at=far(1, 10), ends_at=far(1, 11), title="x")
        self.login(self.manager)
        response = self.client.get(self.url("staff:agenda_duration", "personnel", slot.pk))
        self.assertEqual(response.status_code, 404)

    def test_csrf_exige(self):
        booking = self.booking()
        response = self.post_as(self.manager, booking, client=Client(enforce_csrf_checks=True))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.refresh(booking).duration, 30)

    def test_bouton_du_detail_seulement_pour_qui_gere(self):
        booking = self.booking()
        self.login(self.reader)
        self.assertNotIn("Changer la durée", self.html(self.client.get(self.url("staff:booking_detail", booking.pk))))
        self.login(self.manager)
        self.assertIn("Changer la durée", self.html(self.client.get(self.url("staff:booking_detail", booking.pk))))

    def test_poignee_dans_la_grille(self):
        self.booking()
        self.login(self.prof_alice)
        query = {"semaine": FAR_MONDAY.isoformat(), "prof": self.alice.pk}
        html = self.html(self.client.get(self.url("staff:agenda", **query)))
        self.assertIn('data-duration-base="/gestion/agenda/duree/SORTE/0/"', html)
        self.assertIn('data-item-kind="booking"', html)
        self.assertRegex(html, r'data-item-kind="booking"[^>]*data-can-edit data-resizable')
        self.login(self.reader)
        html = self.html(self.client.get(self.url("staff:agenda", **query)))
        self.assertNotIn("data-duration-base", html)
        self.assertNotRegex(html, r'data-item-kind="booking"[^>]*data-resizable')


# ---------------------------------------------------------------------------
# Concurrence : un agent étire un rendez-vous pendant qu'une famille réserve le créneau suivant
# ---------------------------------------------------------------------------


class DurationConcurrencyTests(TransactionTestCase):
    """Vraies transactions et vrais verrous PostgreSQL : l'étirement et la réservation du créneau suivant ne peuvent
    pas aboutir tous les deux (verrou du professeur, puis contrainte d'exclusion)."""

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        self.manager = make_user(StaffUser.Role.MANAGER, contacts="all")
        self.booking = make_booking(self.teacher, far(1, 14))

    def run_both(self):
        results = {}
        barrier = threading.Barrier(2)

        def stretch():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                with frozen():
                    booking_service.change_duration(
                        booking_id=self.booking.pk, new_ends_at=far(1, 15), expected_version=self.booking.version,
                        actor=Actor.staff(self.manager),
                    )
                results["etirer"] = "ok"
            except booking_service.DurationRefused:
                results["etirer"] = "refusé"
            except Exception as exc:  # noqa: BLE001
                results["etirer"] = repr(exc)
            finally:
                connection.close()

        def book():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                with frozen():
                    booking_service.create_booking(
                        teacher_id=self.teacher.pk,
                        starts_at=far(1, 14, 30),
                        student=StudentInput("Durand", "Noah", "noah@example.invalid", "Piano", "", ""),
                        actor=Actor.family(),
                    )
                results["reserver"] = "ok"
            except booking_service.SlotUnavailable:
                results["reserver"] = "refusé"
            except Exception as exc:  # noqa: BLE001
                results["reserver"] = repr(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=stretch), threading.Thread(target=book)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        return results

    def test_un_seul_aboutit(self):
        results = self.run_both()
        self.assertEqual(sorted(results.values()), ["ok", "refusé"], results)
        active = list(
            Booking.objects.filter(teacher=self.teacher).exclude(status__in=Booking.FREEING_STATUSES).order_by("starts_at")
        )
        for first, second in zip(active, active[1:]):
            self.assertLessEqual(first.ends_at, second.starts_at)
