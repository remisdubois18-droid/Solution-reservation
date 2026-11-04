"""E-mails devenus faux pendant une panne de messagerie, adresse corrigée, texte des messages annulés.

Audit bugs-fonctionnels#1 : pendant une panne, chaque message est réessayé de plus en plus tard ; un message plus
récent partait avant un plus ancien, et la famille recevait EN DERNIER « Rendez-vous confirmé » après « Rendez-vous
annulé », ou l'ancien horaire après le nouveau. « Renvoyer » et « Tout renvoyer » faisaient de même.
Audit bugs-fonctionnels#5 : une adresse corrigée par un agent n'arrêtait que les rappels ; une confirmation ou un avis
de déplacement encore en file partait vers l'ancienne adresse (nom de l'enfant compris).
Audit rgpd-donnees#2 : un message annulé gardait tout son texte (nom de l'élève, lien personnel valable), même après
l'effacement demandé par la famille.
"""

import datetime as dt
import importlib
from unittest import mock

from django.apps import apps as django_apps
from django.core import mail as djmail
from django.test import TestCase

from administration.tests.admin_helpers import login, messages_of, url
from administration.views_admin import requeue
from core import timeutils
from core.models import Booking, OutboundEmail, StaffUser
from core.services import booking as svc
from core.services import mail as mail_service
from core.services import tokens
from core.tests.factories import make_teacher, make_user, next_weekday
from notifications import services as notif

Status = OutboundEmail.Status


class _Down:
    """Serveur de messagerie injoignable : l'ouverture de la connexion échoue."""

    def open(self):
        raise ConnectionRefusedError("serveur de messagerie injoignable")

    def close(self):
        pass


def send(now, up=True):
    if up:
        return notif.send_pending_emails(now=now)
    with mock.patch.object(notif, "get_connection", return_value=_Down()):
        return notif.send_pending_emails(now=now)


def student(email="famille@example.invalid"):
    return svc.StudentInput(student_last_name="Martin", student_first_name="Léa", email=email, instrument="Violon")


class OutageOrderTests(TestCase):
    """La famille ne reçoit jamais en dernier un message devenu faux."""

    def setUp(self):
        self.teacher = make_teacher("Alice Martin", notify_each_event=False, windows=((1, "09:00", "18:00"),))
        self.admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 14, weeks_ahead=2)
        self.t0 = timeutils.now()

    def outage(self, kind, times):
        """Panne : le message `kind` échoue `times` fois. Renvoie l'instant de son prochain essai."""
        now = self.t0
        for _ in range(times):
            send(now, up=False)
            now = OutboundEmail.objects.filter(kind=kind).latest("pk").next_attempt_at
        return now

    def test_annulation_pendant_la_panne_la_confirmation_ne_part_plus(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        retry_at = self.outage("family_confirmation", 5)
        cancel_at = self.t0 + dt.timedelta(minutes=30)
        svc.cancel_booking(
            booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin), now=cancel_at
        )
        send(cancel_at + dt.timedelta(minutes=5))
        send(retry_at)
        subjects = [message.subject for message in djmail.outbox]
        self.assertEqual(len(subjects), 1, subjects)
        self.assertIn("annulé", subjects[-1])
        confirmation = OutboundEmail.objects.get(kind="family_confirmation")
        self.assertEqual(confirmation.status, Status.CANCELLED)
        self.assertEqual(confirmation.last_error, mail_service.SUPERSEDED_REASON)
        self.assertEqual(confirmation.body_text, mail_service.CANCELLED_BODY)

    def test_deux_deplacements_pendant_la_panne_le_dernier_horaire_arrive_en_dernier(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=next_weekday(1, 9, weeks_ahead=2), student=student(), now=self.t0
        )
        send(timeutils.now())
        djmail.outbox.clear()
        first = svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=booking.starts_at + dt.timedelta(hours=1),
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
            now=self.t0,
        )
        retry_at = self.outage("family_moved", 4)
        second = svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=booking.starts_at + dt.timedelta(hours=7),
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
            now=self.t0 + dt.timedelta(minutes=10),
        )
        send(self.t0 + dt.timedelta(minutes=15))
        send(retry_at)
        self.assertEqual(len(djmail.outbox), 1, [m.subject for m in djmail.outbox])
        self.assertIn(timeutils.format_time(second.starts_at), djmail.outbox[-1].subject)
        self.assertNotIn(timeutils.format_time(first.starts_at), djmail.outbox[-1].subject)

    def test_tout_renvoyer_ne_fait_pas_partir_une_confirmation_perimee(self):
        """Un échec définitif d'avant la correction, puis « Tout renvoyer » après l'annulation."""
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        confirmation = OutboundEmail.objects.get(kind="family_confirmation")
        svc.cancel_booking(booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin), now=self.t0)
        send(timeutils.now())
        # Données d'avant la correction : l'échec définitif n'avait pas été retiré à l'annulation.
        OutboundEmail.objects.filter(pk=confirmation.pk).update(status=Status.FAILED, attempts=8, body_text="Texte")
        later = self.t0 + dt.timedelta(minutes=1)
        self.assertEqual(requeue(OutboundEmail.objects.all(), later), 1)
        report = send(later)
        self.assertEqual((report.sent, report.cancelled), (0, 1))
        self.assertEqual([m.subject for m in djmail.outbox if "confirmé" in m.subject], [])
        confirmation.refresh_from_db()
        self.assertEqual(confirmation.status, Status.CANCELLED)

    def test_confirmation_d_un_rendez_vous_passe_ne_part_plus(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        report = send(booking.starts_at + dt.timedelta(minutes=1))
        self.assertEqual((report.sent, report.cancelled), (0, 1))
        self.assertIn("commencé", OutboundEmail.objects.get(kind="family_confirmation").last_error)

    def test_l_annulation_part_toujours(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        svc.cancel_booking(booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin), now=self.t0)
        report = send(timeutils.now())
        self.assertEqual(report.sent, 1)
        self.assertIn("annulé", djmail.outbox[0].subject)

    def test_nouveau_lien_remplace_la_confirmation_qui_contenait_l_ancien_lien(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        svc.revoke_link(booking_id=booking.pk, actor=svc.Actor.staff(self.admin), send_new=True)
        send(timeutils.now())
        self.assertEqual(len(djmail.outbox), 1)
        self.assertIn(tokens.active_token(booking), djmail.outbox[0].body)

    def test_le_professeur_ne_recoit_pas_nouveau_rendez_vous_apres_annule(self):
        self.teacher.notify_each_event = True
        self.teacher.save()
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        retry_at = self.outage("teacher_event", 4)
        svc.cancel_booking(booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin), now=self.t0)
        send(self.t0 + dt.timedelta(minutes=30))
        send(retry_at)
        to_teacher = [m.subject for m in djmail.outbox if m.to == [self.teacher.notification_email]]
        self.assertEqual(len(to_teacher), 1, to_teacher)
        self.assertIn("annulé", to_teacher[0])

    def test_deux_professeurs_a_la_meme_adresse_recoivent_chacun_leur_message(self):
        shared = "secretariat@example.invalid"
        other = make_teacher("Bruno Petit", notification_email=shared, windows=((1, "09:00", "18:00"),))
        self.teacher.notification_email = shared
        self.teacher.notify_each_event = True
        self.teacher.save()
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        send(timeutils.now())
        djmail.outbox.clear()
        svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start,
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
            new_teacher_id=other.pk,
            now=self.t0,
        )
        send(timeutils.now())
        subjects = sorted(m.subject for m in djmail.outbox if m.to == [shared])
        self.assertEqual(len(subjects), 2, subjects)


class StaleMessageAdminTests(TestCase):
    """« Renvoyer » d'un message devenu faux : refusé avec une explication et une issue."""

    def setUp(self):
        self.teacher = make_teacher("Alice Martin", notify_each_event=False)
        self.admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        login(self.client, self.admin)
        self.booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=next_weekday(1, 14, weeks_ahead=2), student=student()
        )
        self.confirmation = OutboundEmail.objects.get(kind="family_confirmation")

    def make_stale(self):
        svc.move_booking(
            booking_id=self.booking.pk,
            new_starts_at=self.booking.starts_at + dt.timedelta(minutes=30),
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
        )
        # Données d'avant la correction : l'ancienne confirmation était restée « en échec ».
        OutboundEmail.objects.filter(pk=self.confirmation.pk).update(status=Status.FAILED, body_text="Texte")

    def test_renvoyer_un_message_perime_l_annule_et_explique(self):
        self.make_stale()
        response = self.client.post(url("mail_retry", pk=self.confirmation.pk), follow=True)
        self.confirmation.refresh_from_db()
        self.assertEqual(self.confirmation.status, Status.CANCELLED)
        text = " ".join(messages_of(response))
        self.assertIn("n'est plus à jour", text)
        self.assertIn("plus récent", text)
        self.assertIn("Envoyer un nouveau lien", text)

    def test_detail_d_un_message_perime(self):
        self.make_stale()
        response = self.client.get(url("mail_detail", pk=self.confirmation.pk))
        self.assertContains(response, "n'est plus à jour")
        self.assertContains(response, "État actuel")
        self.assertContains(response, "/gestion/reservations/")
        self.assertNotContains(response, url("mail_retry", pk=self.confirmation.pk))
        self.assertContains(response, url("mail_cancel", pk=self.confirmation.pk))

    def test_detail_d_un_message_a_jour_garde_renvoyer(self):
        OutboundEmail.objects.filter(pk=self.confirmation.pk).update(status=Status.FAILED)
        response = self.client.get(url("mail_detail", pk=self.confirmation.pk))
        self.assertContains(response, url("mail_retry", pk=self.confirmation.pk))
        self.assertContains(response, "État actuel")
        self.assertNotContains(response, "n'est plus à jour")

    def test_liste_d_un_message_perime(self):
        self.make_stale()
        html = self.client.get(url("mail")).content.decode()
        self.assertIn("ne partira pas", html)
        self.assertNotIn(url("mail_retry", pk=self.confirmation.pk), html)
        self.assertIn(url("mail_cancel", pk=self.confirmation.pk), html)

    def test_page_tout_renvoyer_dit_ce_qui_ne_partira_pas(self):
        response = self.client.get(url("mail_retry_all"))
        self.assertContains(response, "remplacé par un plus récent")
        self.assertContains(response, "adresse de famille corrigée")


class CorrectedAddressTests(TestCase):
    """bugs-fonctionnels#5 : rien ne part plus vers l'adresse corrigée par un agent."""

    def setUp(self):
        self.teacher = make_teacher("Alice Martin", notify_each_event=False)
        self.admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        self.wrong = "erreur.de.frappe@example.invalid"
        self.booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=next_weekday(1, 14, weeks_ahead=2), student=student(self.wrong)
        )

    def correct(self):
        svc.update_booking(
            booking_id=self.booking.pk,
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
            changes={"email": "Bonne.Adresse@example.invalid"},
            allow_contacts=True,
        )

    def test_la_confirmation_en_file_ne_part_pas_vers_l_ancienne_adresse(self):
        self.correct()
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual([m.to for m in djmail.outbox], [["bonne.adresse@example.invalid"]])
        old = OutboundEmail.objects.get(to_address=self.wrong)
        self.assertEqual(old.status, Status.CANCELLED)
        self.assertEqual(old.last_error, mail_service.ADDRESS_CHANGED_REASON)
        self.assertNotIn("Léa", old.body_text)

    def test_un_echec_vers_l_ancienne_adresse_est_aussi_retire(self):
        OutboundEmail.objects.filter(to_address=self.wrong).update(status=Status.FAILED, attempts=8)
        self.correct()
        self.assertEqual(OutboundEmail.objects.get(to_address=self.wrong).status, Status.CANCELLED)

    def test_message_vers_l_ancienne_adresse_remis_en_file_ne_part_pas(self):
        """Contrôle à l'envoi, même si le message avait échappé à l'annulation (données anciennes)."""
        self.correct()
        OutboundEmail.objects.filter(to_address=self.wrong).update(status=Status.PENDING, body_text="Texte Léa")
        report = send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertNotIn([self.wrong], [m.to for m in djmail.outbox])
        self.assertGreaterEqual(report.cancelled, 1)

    def test_correction_par_la_famille_garde_l_avis_a_l_ancienne_adresse(self):
        booking = Booking.objects.get(pk=self.booking.pk)
        svc.correct_family_email(
            booking_id=booking.pk, expected_version=booking.version, new_email="lea@example.invalid"
        )
        send(timeutils.now() + dt.timedelta(minutes=1))
        to_old = [m.subject for m in djmail.outbox if m.to == [self.wrong]]
        self.assertEqual(to_old, ["Adresse de contact remplacée pour une réservation"])


class CancelledBodyTests(TestCase):
    """rgpd-donnees#2 : le texte d'un message annulé est effacé, quelle que soit la façon dont il est annulé."""

    def setUp(self):
        self.teacher = make_teacher("Alice Martin", notify_daily_digest=True, digest_hour=0)
        self.admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        login(self.client, self.admin)
        self.booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk,
            starts_at=next_weekday(1, 14, weeks_ahead=2),
            student=svc.StudentInput("Secretnom", "Zoé", "famille@example.invalid", "Violon"),
        )

    def test_annuler_l_envoi_efface_le_texte(self):
        email = OutboundEmail.objects.get(kind="family_confirmation")
        token = tokens.active_token(self.booking)
        self.assertIn(token, email.body_text)
        self.client.post(url("mail_cancel", pk=email.pk))
        email.refresh_from_db()
        self.assertEqual(email.status, Status.CANCELLED)
        self.assertEqual(email.body_text, mail_service.CANCELLED_BODY)

    def test_annulation_automatique_a_l_envoi_efface_le_texte(self):
        svc.cancel_booking(booking_id=self.booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin))
        OutboundEmail.objects.filter(kind="family_confirmation").update(status=Status.PENDING, body_text="Zoé")
        send(timeutils.now())
        email = OutboundEmail.objects.get(kind="family_confirmation")
        self.assertEqual((email.status, email.body_text), (Status.CANCELLED, mail_service.CANCELLED_BODY))

    def test_neutralisation_apres_restauration_efface_le_texte(self):
        notif.neutralize_queue(timeutils.now() + dt.timedelta(seconds=1))
        for email in OutboundEmail.objects.filter(status=Status.CANCELLED, kind="family_confirmation"):
            self.assertEqual(email.body_text, mail_service.CANCELLED_BODY)

    def test_recapitulatif_annule_puis_effacement_ne_garde_pas_le_nom(self):
        notif.queue_digests(now=timeutils.now().replace(hour=23))
        digest = OutboundEmail.objects.get(kind="teacher_digest")
        self.assertIn("Secretnom", digest.body_text)
        self.client.post(url("mail_cancel", pk=digest.pk))
        # Données d'avant la correction : un récapitulatif annulé qui gardait le nom de l'élève.
        OutboundEmail.objects.filter(pk=digest.pk).update(body_text=digest.body_text)
        notif.erase_personal_data(email="famille@example.invalid", cancel_future=True)
        digest.refresh_from_db()
        self.assertNotIn("Secretnom", digest.body_text)

    def test_message_annule_pendant_son_envoi_ne_redevient_pas_en_echec(self):
        email = OutboundEmail.objects.get(kind="family_confirmation")
        OutboundEmail.objects.filter(pk=email.pk).update(attempts=notif.MAX_ATTEMPTS - 1)
        real_claim = notif._claim_batch

        def claim_then_cancel(size, now):
            to_send, cancelled = real_claim(size, now)
            mail_service.cancel_unsent(OutboundEmail.objects.filter(pk=email.pk))
            return to_send, cancelled

        with mock.patch.object(notif, "_claim_batch", claim_then_cancel):
            send(timeutils.now(), up=False)
        email.refresh_from_db()
        self.assertEqual(email.status, Status.CANCELLED)
        self.assertEqual(requeue(OutboundEmail.objects.filter(pk=email.pk), timeutils.now()), 0)

    def test_un_texte_efface_ne_part_jamais(self):
        email = OutboundEmail.objects.get(kind="family_confirmation")
        OutboundEmail.objects.filter(pk=email.pk).update(status=Status.FAILED, body_text=mail_service.CANCELLED_BODY)
        self.assertEqual(requeue(OutboundEmail.objects.filter(pk=email.pk), timeutils.now()), 0)
        OutboundEmail.objects.filter(pk=email.pk).update(status=Status.PENDING)
        self.assertIsNotNone(notif.skip_reason(OutboundEmail.objects.get(pk=email.pk), timeutils.now()))

    def test_migration_efface_le_texte_des_messages_deja_annules(self):
        email = OutboundEmail.objects.get(kind="family_confirmation")
        OutboundEmail.objects.filter(pk=email.pk).update(status=Status.CANCELLED)
        migration = importlib.import_module("core.migrations.0012_domaines_notification_et_textes_annules")
        migration.erase_cancelled_bodies(django_apps, None)
        email.refresh_from_db()
        self.assertEqual(email.body_text, mail_service.CANCELLED_BODY)
        self.assertEqual(migration.CANCELLED_BODY, mail_service.CANCELLED_BODY)
