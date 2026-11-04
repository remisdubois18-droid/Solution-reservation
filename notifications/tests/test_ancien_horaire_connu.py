"""Avis de déplacement : l'ancien horaire cité est celui que le destinataire connaît.

Relecture de bugs-fonctionnels#1. Depuis qu'un avis pas encore parti est remplacé par le plus récent, deux
déplacements faits avant le passage suivant du minuteur (un agent qui corrige aussitôt une erreur), ou pendant une
panne, ne donnaient plus qu'un e-mail. Il citait comme « Ancien horaire, annulé » l'horaire intermédiaire, que ni la
famille ni le professeur n'avaient reçu, et l'aller-retour A → B → A annonçait à A un « Nouveau rendez-vous » qu'il
connaissait déjà.
"""

import datetime as dt
from unittest import mock

from django.core import mail as djmail
from django.test import TestCase

from core import timeutils
from core.models import OutboundEmail, StaffUser
from core.services import booking as svc
from core.services import mail as mail_service
from core.tests.factories import make_teacher, make_user, next_weekday
from notifications import services as notif

Role = StaffUser.Role
Status = OutboundEmail.Status

FAMILY = "famille@example.invalid"
ALICE = "alice@example.invalid"
BRUNO = "bruno@example.invalid"


class _Down:
    """Serveur de messagerie injoignable : l'ouverture de la connexion échoue."""

    def open(self):
        raise ConnectionRefusedError("serveur de messagerie injoignable")

    def close(self):
        pass


def send(now=None, up=True):
    now = now or timeutils.now() + dt.timedelta(minutes=1)
    if up:
        return notif.send_pending_emails(now=now)
    with mock.patch.object(notif, "get_connection", return_value=_Down()):
        return notif.send_pending_emails(now=now)


def student():
    return svc.StudentInput(
        student_last_name="D'Alembert-Le Goff", student_first_name="Zoé", email=FAMILY, instrument="Violon"
    )


def received(address):
    return [(message.subject, message.body) for message in djmail.outbox if message.to == [address]]


class KnownScheduleTests(TestCase):
    def setUp(self):
        self.alice = make_teacher(
            "Alice Martin", notification_email=ALICE, notify_each_event=True, windows=((1, "09:00", "18:00"),)
        )
        self.bruno = make_teacher(
            "Bruno Lefèvre", notification_email=BRUNO, notify_each_event=True, windows=((1, "09:00", "18:00"),)
        )
        self.manager = make_user(Role.MANAGER, contacts="all")
        self.start = next_weekday(1, 15, minute=30, weeks_ahead=2)
        self.day = timeutils.format_day(timeutils.to_local(self.start).date())

    def book_and_announce(self):
        """Réservation confirmée, annonce partie à la famille et au professeur (ils connaissent 15:30)."""
        booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        send()
        djmail.outbox.clear()
        return booking

    def move(self, booking, delta=dt.timedelta(0), teacher=None, actor=None):
        booking.refresh_from_db()
        return svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start + delta,
            expected_version=booking.version,
            actor=actor or svc.Actor.staff(self.manager),
            new_teacher_id=teacher.pk if teacher else None,
        )

    # --- Deux déplacements avant le passage du minuteur (sans panne) ---------------------------------------------

    def test_double_deplacement_famille_et_professeur_lisent_l_horaire_connu(self):
        booking = self.book_and_announce()
        self.move(booking, -dt.timedelta(hours=1))  # 14:30, avis pas encore parti
        self.move(booking, dt.timedelta(minutes=30))  # 16:00
        send()
        family = received(FAMILY)
        self.assertEqual(len(family), 1)
        subject, body = family[0]
        self.assertIn("16:00", subject)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 15:30 – 16:00.", body)
        self.assertNotIn("14:30", body)
        teacher = received(ALICE)
        self.assertEqual(len(teacher), 1)
        subject, body = teacher[0]
        self.assertTrue(subject.startswith("Rendez-vous déplacé"))
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 15:30 – 16:00.", body)
        self.assertNotIn("14:30", body)

    def test_aller_retour_vers_un_collegue_au_meme_horaire(self):
        """A → B → A dans la même minute : A et la famille lisent que rien ne change, B que le rendez-vous n'est pas
        pour lui."""
        booking = self.book_and_announce()
        self.move(booking, teacher=self.bruno)
        self.move(booking, teacher=self.alice)
        send()
        [(subject, body)] = received(ALICE)
        self.assertTrue(subject.startswith("Rendez-vous maintenu"), subject)
        self.assertIn("rien ne change pour vous", body)
        self.assertNotIn("nouveau rendez-vous pour vous", body)
        [(subject, body)] = received(FAMILY)
        self.assertTrue(subject.startswith("Rendez-vous maintenu"), subject)
        self.assertIn("rien ne change pour vous", body)
        self.assertIn("Professeur : Alice Martin", body)
        [(subject, body)] = received(BRUNO)
        self.assertTrue(subject.startswith("Rendez-vous retiré de votre agenda"), subject)
        self.assertIn("avant que vous en soyez prévenu", body)
        self.assertIn("Vous n'avez pas ce rendez-vous", body)

    def test_aller_retour_vers_un_collegue_a_un_autre_horaire(self):
        booking = self.book_and_announce()
        self.move(booking, teacher=self.bruno)
        self.move(booking, dt.timedelta(hours=1), teacher=self.alice)  # 16:30 chez Alice
        send()
        [(subject, body)] = received(ALICE)
        self.assertTrue(subject.startswith("Rendez-vous déplacé"), subject)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 15:30 – 16:00.", body)
        self.assertIn("Horaire : 16:30 – 17:00", body)
        [(subject, body)] = received(FAMILY)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 15:30 – 16:00.", body)
        self.assertNotIn("Bruno", body)  # même professeur qu'avant : il n'est pas cité dans l'ancien horaire

    def test_retour_a_l_horaire_connu_chez_le_meme_professeur(self):
        booking = self.book_and_announce()
        self.move(booking, -dt.timedelta(hours=1))
        self.move(booking)
        send()
        [(subject, body)] = received(FAMILY)
        self.assertEqual(subject, f"Rendez-vous maintenu le {self.day} à 15:30")
        self.assertNotIn("Ancien horaire", body)
        [(subject, body)] = received(ALICE)
        self.assertEqual(subject, f"Rendez-vous maintenu : {self.day} à 15:30")
        self.assertNotIn("Ancien horaire", body)

    def test_aller_retour_professeur_qui_ne_connaissait_pas_le_rendez_vous(self):
        """Le « Nouveau rendez-vous » d'Alice n'est jamais parti : elle reçoit l'annonce, pas un « déplacé »."""
        booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        self.move(booking, teacher=self.bruno)
        self.move(booking, dt.timedelta(hours=1), teacher=self.alice)
        send()
        [(subject, body)] = received(ALICE)
        self.assertTrue(subject.startswith("Nouveau rendez-vous dans votre agenda"), subject)

    # --- Panne de messagerie -------------------------------------------------------------------------------------

    def test_avis_en_echec_puis_nouveau_deplacement(self):
        """Le premier avis est en échec définitif : la famille connaît toujours 15:30."""
        booking = self.book_and_announce()
        self.move(booking, -dt.timedelta(hours=1))
        now = timeutils.now()
        for _ in range(notif.MAX_ATTEMPTS):
            send(now, up=False)
            now += dt.timedelta(days=1)
        self.assertEqual(OutboundEmail.objects.get(kind="family_moved").status, Status.FAILED)
        self.move(booking, dt.timedelta(minutes=30))
        send(now)
        [(subject, body)] = received(FAMILY)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 15:30 – 16:00.", body)

    # --- Ce que le destinataire a vu lui-même ---------------------------------------------------------------------

    def test_le_premier_avis_parti_reste_la_reference(self):
        """Non-régression : le premier avis est parti, le second cite l'horaire qu'il annonçait."""
        booking = self.book_and_announce()
        self.move(booking, -dt.timedelta(hours=1))
        send()
        djmail.outbox.clear()
        self.move(booking, dt.timedelta(minutes=30))
        send()
        [(subject, body)] = received(FAMILY)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 14:30 – 15:00.", body)
        [(subject, body)] = received(ALICE)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 14:30 – 15:00.", body)

    def test_un_seul_deplacement_inchange(self):
        """Non-régression : un seul déplacement cite l'horaire d'avant, et le professeur précédent s'il a changé."""
        booking = self.book_and_announce()
        self.move(booking, dt.timedelta(hours=1), teacher=self.bruno)
        send()
        [(subject, body)] = received(FAMILY)
        self.assertEqual(subject, f"Rendez-vous déplacé au {self.day} à 16:30")
        self.assertIn(
            "Ancien horaire, annulé : " + self.day.capitalize() + ", 15:30 – 16:00 avec Alice Martin.", body
        )

    def test_la_famille_connait_l_horaire_qu_elle_a_choisi(self):
        """La famille déplace elle-même (avis pas encore parti), puis un agent : elle connaît son propre choix."""
        booking = self.book_and_announce()
        self.move(booking, -dt.timedelta(hours=1), actor=svc.Actor.family())
        self.move(booking, dt.timedelta(minutes=30))
        send()
        [(subject, body)] = received(FAMILY)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 14:30 – 15:00.", body)

    def test_le_professeur_connait_l_horaire_qu_il_a_choisi(self):
        """Alice déplace elle-même, puis un agent déplace deux fois dans la minute : elle connaît son propre choix."""
        booking = self.book_and_announce()
        prof = make_user(Role.PROFESSOR, teacher=self.alice)
        self.move(booking, -dt.timedelta(hours=1), actor=svc.Actor.staff(prof))  # 14:30, sans e-mail à Alice
        self.move(booking, -dt.timedelta(hours=2))  # 13:30, avis pas encore parti
        self.move(booking, dt.timedelta(minutes=30))  # 16:00
        send()
        [(subject, body)] = received(ALICE)
        self.assertIn("Ancien horaire, annulé : " + self.day.capitalize() + ", 14:30 – 15:00.", body)
        self.assertNotIn("13:30", body)

    def test_professeur_sans_aucun_message_recu(self):
        """Alice n'avait rien reçu sur ce rendez-vous (e-mails activés après la réservation) : deux déplacements de
        suite, l'horaire qu'elle connaît est inconnu, la ligne « Ancien horaire » n'est pas écrite."""
        self.alice.notify_each_event = False
        self.alice.save()
        booking = self.book_and_announce()
        self.alice.notify_each_event = True
        self.alice.save()
        self.move(booking, -dt.timedelta(hours=1))
        self.move(booking, dt.timedelta(minutes=30))
        send()
        [(subject, body)] = received(ALICE)
        self.assertTrue(subject.startswith("Rendez-vous déplacé"))
        self.assertNotIn("Ancien horaire", body)
        self.assertIn("Horaire : 16:00 – 16:30", body)

    def test_le_professeur_qui_agit_lui_meme_ne_recoit_pas_d_avis_perime(self):
        """Un agent déplace (avis en file), puis Alice déplace elle-même : l'avis devenu faux ne part pas."""
        booking = self.book_and_announce()
        self.move(booking, -dt.timedelta(hours=1))
        prof = make_user(Role.PROFESSOR, teacher=self.alice)
        self.move(booking, dt.timedelta(minutes=30), actor=svc.Actor.staff(prof))
        notice = OutboundEmail.objects.get(kind="teacher_event", dedupe_key__startswith="teacher:moved:")
        self.assertEqual(notice.status, Status.CANCELLED)
        self.assertEqual(notice.last_error, mail_service.AUTHOR_REASON)
        self.assertEqual(notice.body_text, mail_service.CANCELLED_BODY)
        send()
        self.assertEqual(received(ALICE), [])
        [(subject, body)] = received(FAMILY)  # la famille, elle, est prévenue du dernier horaire
        self.assertIn("16:00", subject)
