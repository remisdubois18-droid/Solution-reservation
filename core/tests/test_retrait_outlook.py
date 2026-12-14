"""Lien avec Outlook retiré (version 0.7.0-rc2, décision du propriétaire) : plus rien ne part, plus rien ne répond.

- Aucune invitation d'agenda (iCalendar) n'est jointe aux e-mails des professeurs, pour aucun événement : nouveau
  rendez-vous, déplacement, déplacement « sans prévenir la famille », départ chez un collègue, annulation, annulation
  en masse, effacement des données d'une famille ; même si les anciennes cases du lien valent « activé » en base
  (base venue d'une version précédente) : le code ne les lit plus. `OutboundEmail.calendar_text` reste vide.
- Un professeur qui agit lui-même ne reçoit plus l'e-mail court « Pour votre agenda Outlook… » : rien ne part, comme
  avant le lien.
- Un message mis en file AVANT la mise à jour avec une invitation part sans elle (texte seul), et l'invitation est
  effacée ; l'e-mail court qui ne servait qu'à l'invitation est annulé.
- L'ancienne adresse d'abonnement /calendrier/<jeton>.ics répond « introuvable » (404) pour tout jeton, même un jeton
  valable avant la mise à jour, avec le même texte, sans rien écrire ni noter, et sans limitation (rien à deviner).
- Le jeton d'une ancienne adresse reste masqué dans les journaux.

Heure figée : jeudi 1er mars 2035, 10:00 (heure de Paris) ; rendez-vous dans la semaine du lundi 5 mars.
"""

import base64
import datetime as dt
import hashlib
import hmac
import logging
from unittest import mock

from django.conf import settings
from django.core import mail as django_mail
from django.test import TestCase
from django.urls import reverse

from core import timeutils
from core.logging import MaskTokensFilter
from core.models import Booking, CalendarFeed, OutboundEmail, SecurityEvent, SiteSettings, StaffUser
from core.services import booking as booking_service
from core.services import mail
from core.services.booking import Actor, StudentInput
from core.tests.factories import make_teacher, make_user
from core.views_outlook import NOT_FOUND_TEXT
from notifications.services import OUTLOOK_ONLY_REASON, body_to_send, send_pending_emails

NOW = timeutils.aware(dt.date(2035, 3, 1), dt.time(10, 0))
MONDAY = dt.date(2035, 3, 5)
STUDENT = StudentInput("Dupont", "Camille", "famille@example.invalid", "Piano", "", "0611223344")
ICALENDAR_MARKS = ("BEGIN:VCALENDAR", "text/calendar", "application/ics", "invitation.ics", "METHOD:")


def at(day_offset, hour, minute=0):
    return timeutils.aware(MONDAY + dt.timedelta(days=day_offset), dt.time(hour, minute))


def old_settings_enabled():
    """Base venue d'une version qui avait le lien avec Outlook : les trois anciennes cases valent « activé »."""
    SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(
        outlook_feed_enabled=True, outlook_invitations_enabled=True, outlook_student_names=True
    )


def old_token(salt):
    """Jeton d'une adresse d'abonnement tel que la version précédente le calculait (HMAC du sel)."""
    secret = settings.RESCO_LINK_KEY or settings.SECRET_KEY
    key = hashlib.sha256(("resco-calendar-feed:" + secret).encode("utf-8")).digest()
    digest = hmac.new(key, salt.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class FrozenTestCase(TestCase):
    def setUp(self):
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        old_settings_enabled()
        self.alice = make_teacher(
            "Alice Martin", notification_email="alice@example.invalid", windows=((0, "09:00", "18:00"),)
        )
        self.bruno = make_teacher(
            "Bruno Durand", notification_email="bruno@example.invalid", windows=((0, "09:00", "18:00"),)
        )
        self.admin = make_user(StaffUser.Role.ADMIN)


# ---------------------------------------------------------------------------
# E-mails aux professeurs : texte seul
# ---------------------------------------------------------------------------


class TeacherEmailsTests(FrozenTestCase):
    def book(self, starts_at=None, teacher=None):
        booking, _ = booking_service.create_booking(
            teacher_id=(teacher or self.alice).pk,
            starts_at=starts_at or at(0, 10),
            student=STUDENT,
            actor=Actor.family(),
        )
        return booking

    def teacher_emails(self):
        return OutboundEmail.objects.filter(kind__in=mail.TEACHER_KINDS).order_by("pk")

    def assertPlainTeacherEmails(self, expected_subjects):
        rows = list(self.teacher_emails())
        self.assertEqual([row.subject.split(" :")[0] for row in rows], expected_subjects)
        for row in rows:
            with self.subTest(subject=row.subject):
                self.assertEqual(row.calendar_text, "")
                for word in ("Outlook", "invitation", "jointe", "Supprimer du calendrier"):
                    self.assertNotIn(word, row.subject + row.body_text)
        # Envoyés : texte seul, aucune pièce jointe ni partie « calendrier ».
        django_mail.outbox = []
        send_pending_emails()
        sent = [
            message
            for message in django_mail.outbox
            if message.to[0] in ("alice@example.invalid", "bruno@example.invalid")
        ]
        self.assertEqual(len(sent), len([row for row in rows if row.status == OutboundEmail.Status.PENDING]))
        for message in sent:
            with self.subTest(sent=message.subject):
                self.assertEqual(message.attachments, [])
                self.assertEqual(getattr(message, "alternatives", []), [])
                raw = message.message().as_string()
                self.assertTrue(message.message().get_content_type() == "text/plain")
                for mark in ICALENDAR_MARKS:
                    self.assertNotIn(mark, raw)
        return rows

    def test_nouveau_rendez_vous(self):
        self.book()
        self.assertPlainTeacherEmails(["Nouveau rendez-vous"])

    def test_deplacement_et_deplacement_sans_prevenir_la_famille(self):
        booking = self.book()
        booking = booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(0, 15),
            expected_version=booking.version,
            actor=Actor.staff(self.admin),
        )
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(0, 16),
            expected_version=booking.version,
            actor=Actor.staff(self.admin),
            notify_family=False,
        )
        # L'annonce pas encore partie est remplacée par une annonce au dernier horaire (règle des messages périmés).
        rows = self.assertPlainTeacherEmails(["Nouveau rendez-vous", "Nouveau rendez-vous", "Nouveau rendez-vous"])
        self.assertIn("16:00", rows[-1].subject)

    def test_deplacement_apres_une_annonce_partie(self):
        booking = self.book()
        send_pending_emails()
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(0, 15),
            expected_version=booking.version,
            actor=Actor.staff(self.admin),
        )
        rows = self.assertPlainTeacherEmails(["Nouveau rendez-vous", "Rendez-vous déplacé"])
        self.assertIn("Ancien horaire, annulé", rows[-1].body_text)

    def test_depart_chez_un_collegue(self):
        booking = self.book()
        send_pending_emails()
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(0, 15),
            new_teacher_id=self.bruno.pk,
            expected_version=booking.version,
            actor=Actor.staff(self.admin),
        )
        rows = self.assertPlainTeacherEmails(
            ["Nouveau rendez-vous", "Rendez-vous retiré de votre agenda", "Nouveau rendez-vous dans votre agenda"]
        )
        self.assertEqual([row.to_address for row in rows[1:]], ["alice@example.invalid", "bruno@example.invalid"])

    def test_annulation(self):
        booking = self.book()
        send_pending_emails()
        booking_service.cancel_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=Actor.staff(self.admin)
        )
        self.assertPlainTeacherEmails(["Nouveau rendez-vous", "Rendez-vous annulé"])

    def test_annulation_en_masse(self):
        first, second = self.book(at(0, 10)), self.book(at(0, 11))
        send_pending_emails()
        ids = [first.pk, second.pk]
        result = booking_service.cancel_many(
            booking_ids=ids,
            allowed_teacher_ids={self.alice.pk},
            actor=Actor.staff(self.admin),
            reason="Concert de l'école",
            notify_family=False,
            operation_id=7,
        )
        self.assertEqual(result.cancelled, ids)
        booking_service.notify_teachers_of_bulk(operation_id=7, booking_ids=ids, reason="Concert de l'école")
        rows = self.assertPlainTeacherEmails(
            ["Nouveau rendez-vous", "Nouveau rendez-vous", "2 rendez-vous annulés dans votre agenda"]
        )
        self.assertEqual(rows[-1].kind, "teacher_bulk_cancelled")

    def test_effacement_des_donnees_d_une_famille(self):
        booking = self.book()
        send_pending_emails()
        booking.refresh_from_db()
        self.assertEqual(booking_service.notify_teachers_of_erasure([booking]), 1)
        rows = self.assertPlainTeacherEmails(["Nouveau rendez-vous", "Rendez-vous annulé"])
        self.assertEqual(rows[-1].kind, booking_service.ERASURE_TEACHER_KIND)

    def test_professeur_auteur_ne_recoit_rien(self):
        """Avant : un e-mail court « Pour votre agenda Outlook, mise à jour / annulation ». Plus rien ne part."""
        booking = self.book(at(0, 14))
        send_pending_emails()
        prof = make_user(StaffUser.Role.PROFESSOR, teacher=self.alice)
        booking = booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=at(0, 16), expected_version=booking.version, actor=Actor.staff(prof)
        )
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(0, 17),
            new_teacher_id=self.bruno.pk,
            expected_version=booking.version,
            actor=Actor.staff(prof),
        )
        other = self.book(at(0, 11))
        OutboundEmail.objects.filter(booking=other).delete()
        booking_service.cancel_booking(booking_id=other.pk, expected_version=other.version, actor=Actor.staff(prof))
        # Alice : seulement l'annonce du premier rendez-vous ; Bruno (pas l'auteur) : l'arrivée du rendez-vous.
        self.assertEqual(
            [(row.to_address, row.subject.split(" :")[0]) for row in self.teacher_emails()],
            [
                ("alice@example.invalid", "Nouveau rendez-vous"),
                ("bruno@example.invalid", "Nouveau rendez-vous dans votre agenda"),
            ],
        )
        self.assertFalse(OutboundEmail.objects.filter(subject__contains="Outlook").exists())


class QueuedBeforeUpdateTests(FrozenTestCase):
    """Messages mis en file par la version précédente (lien avec Outlook activé), envoyés après la mise à jour."""

    INVITATION = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nEND:VCALENDAR\r\n"

    def queued(self, subject, key, hour=10):
        booking, _ = booking_service.create_booking(
            teacher_id=self.alice.pk, starts_at=at(0, hour), student=STUDENT, actor=Actor.family()
        )
        OutboundEmail.objects.filter(booking=booking).delete()
        return OutboundEmail.objects.create(
            kind=mail.TEACHER_EVENT_KIND,
            dedupe_key=f"teacher:{key}:{booking.pk}:{self.alice.pk}:v{booking.version}",
            to_address="alice@example.invalid",
            subject=subject,
            body_text="Bonjour Alice Martin,\n",
            calendar_text=self.INVITATION,
            booking=booking,
        )

    def test_annonce_partie_sans_son_invitation(self):
        row = self.queued("Nouveau rendez-vous : lundi 5 mars à 10:00", "created")
        django_mail.outbox = []
        send_pending_emails()
        (message,) = django_mail.outbox
        self.assertEqual((message.attachments, message.message().get_content_type()), ([], "text/plain"))
        self.assertNotIn("VCALENDAR", message.message().as_string())
        row.refresh_from_db()
        self.assertEqual((row.status, row.calendar_text), (OutboundEmail.Status.SENT, ""))

    # Fin réelle de l'avis rendu par la version 0.7.0-rc1 (core/templates/emails/teacher_event.txt), selon l'invitation
    # jointe : la phrase qui l'annonce doit disparaître du message envoyé, le reste rester tel quel.
    RC1_TAIL = (
        "Agenda : https://reservation.example.invalid/gestion/agenda\n"
        "{sentence}"
        "\nVous recevez ce message car vous avez demandé à être prévenu à chaque événement. "
        "Ce réglage se modifie dans l'espace agents.\n"
    )
    RC1_SENTENCES = {
        "REQUEST": "\nPour votre agenda Outlook : une invitation est jointe à ce message. Elle place ce rendez-vous "
        "dans votre agenda, ou met à jour son horaire.\n",
        "CANCEL": "\nPour votre agenda Outlook : une annulation est jointe à ce message. Elle retire ce rendez-vous "
        "de votre agenda (bouton « Supprimer du calendrier »).\n",
    }

    def test_annonce_de_l_invitation_retiree_du_texte(self):
        expected = "Bonjour Alice Martin,\n\n" + self.RC1_TAIL.format(sentence="")
        for hour, (method, sentence) in enumerate(self.RC1_SENTENCES.items(), start=10):
            with self.subTest(method=method):
                row = self.queued(f"Rendez-vous {method}", f"created-{method}", hour=hour)
                OutboundEmail.objects.filter(pk=row.pk).update(
                    body_text="Bonjour Alice Martin,\n\n" + self.RC1_TAIL.format(sentence=sentence)
                )
                django_mail.outbox = []
                send_pending_emails()
                (message,) = django_mail.outbox
                self.assertEqual(message.body, expected)
                self.assertNotIn("jointe", message.body)
                self.assertNotIn("Outlook", message.message().as_string())

    def test_autres_messages_envoyes_tels_quels(self):
        # Seuls les avis aux professeurs portaient cette phrase : un autre message part sans aucune retouche.
        body = "Bonjour,\n" + self.RC1_SENTENCES["REQUEST"] + "Fin.\n"
        self.assertEqual(body_to_send(OutboundEmail(kind="family_confirmation", body_text=body)), body)

    def test_e_mail_court_pour_outlook_annule(self):
        row = self.queued("Pour votre agenda Outlook, mise à jour : lundi 5 mars à 10:00", "moved")
        django_mail.outbox = []
        send_pending_emails()
        self.assertEqual(django_mail.outbox, [])
        row.refresh_from_db()
        self.assertEqual(
            (row.status, row.last_error, row.calendar_text), (OutboundEmail.Status.CANCELLED, OUTLOOK_ONLY_REASON, "")
        )
        self.assertEqual(row.body_text, mail.CANCELLED_BODY)

    def test_annulation_d_un_message_efface_l_invitation(self):
        row = self.queued("Nouveau rendez-vous : lundi 5 mars à 10:00", "created")
        mail.cancel(OutboundEmail.objects.filter(pk=row.pk))
        row.refresh_from_db()
        self.assertEqual((row.status, row.calendar_text), (OutboundEmail.Status.CANCELLED, ""))


# ---------------------------------------------------------------------------
# Ancienne adresse d'abonnement
# ---------------------------------------------------------------------------


class OldFeedAddressTests(FrozenTestCase):
    def setUp(self):
        super().setUp()
        # « Not Found: /calendrier/*** » à chaque lecture (jeton masqué : dernier test) : silence pendant ces tests.
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        Booking.objects.create(
            teacher=self.alice,
            starts_at=at(0, 10),
            ends_at=at(0, 10, 30),
            student_last_name="Dupont",
            student_first_name="Camille",
            instrument="Piano",
            email="famille@example.invalid",
        )
        # Adresse créée avant la mise à jour : son jeton était valable, l'abonnement activé.
        self.feed = CalendarFeed.objects.create(
            teacher=self.alice, salt="0f" * 16, token_hash=hashlib.sha256(old_token("0f" * 16).encode()).hexdigest()
        )
        self.path = reverse("calendar_feed", kwargs={"token": old_token(self.feed.salt)})

    def assertNotFound(self, response):
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertEqual(response.content.decode(), NOT_FOUND_TEXT)

    def test_jeton_valable_avant_la_mise_a_jour(self):
        self.assertTrue(self.path.startswith("/calendrier/") and self.path.endswith(".ics"))
        self.assertNotFound(self.client.get(self.path))
        self.assertNotIn("VCALENDAR", NOT_FOUND_TEXT)
        self.assertNotIn("Camille", NOT_FOUND_TEXT)

    def test_meme_reponse_pour_tout_jeton(self):
        for token in (old_token(self.feed.salt), "A" * 43, "x", "a" * 200):
            with self.subTest(token=token[:10]):
                self.assertNotFound(self.client.get(f"/calendrier/{token}.ics"))
        self.assertEqual(self.client.head(self.path).status_code, 404)
        self.assertEqual(self.client.post(self.path).status_code, 405)

    def test_rien_n_est_ecrit_ni_note_et_aucune_limite(self):
        for _ in range(130):  # au-delà de l'ancienne limite par adresse (120 lectures par heure)
            self.assertEqual(self.client.get(self.path).status_code, 404)
        self.feed.refresh_from_db()
        self.assertIsNone(self.feed.last_used_at)
        self.assertFalse(SecurityEvent.objects.exists())

    def test_jeton_toujours_masque_dans_les_journaux(self):
        record = logging.LogRecord("django.request", logging.WARNING, __file__, 1, "Not Found: %s", (self.path,), None)
        MaskTokensFilter().filter(record)
        self.assertNotIn(old_token(self.feed.salt), record.getMessage())
        self.assertIn("/calendrier/***", record.getMessage())
