"""Envoi réel par SMTP (smtplib) vers un mini serveur local : connexions, encodage, refus, serveur éteint, relais
lent (MET-04)."""

import datetime as dt
import email as email_parser
from email import policy
from unittest import mock

from django.test import override_settings

from core import timeutils
from core.models import OutboundEmail
from notifications import services
from notifications.tests.helpers import NotificationTestCase, make_email
from notifications.tests.smtp_stub import SmtpStub, unused_port


def smtp_settings(port, timeout=5):
    return override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="127.0.0.1",
        EMAIL_PORT=port,
        EMAIL_HOST_USER="",
        EMAIL_HOST_PASSWORD="",
        EMAIL_USE_TLS=False,
        EMAIL_USE_SSL=False,
        EMAIL_TIMEOUT=timeout,
    )


class RealSmtpTests(NotificationTestCase):
    def test_un_lot_utilise_une_seule_connexion_et_le_texte_arrive_intact(self):
        for n in range(3):
            make_email(
                to_address=f"famille{n}@example.invalid",
                subject="Rendez-vous confirmé le jeudi 15 octobre 2026 à 14:00",
                body_text="Élève : Léa Dupont\nRéférence : ABC234\nÀ très bientôt, « merci » !\n",
            )
        with SmtpStub() as server, smtp_settings(server.port):
            report = services.send_pending_emails()

        self.assertEqual(report.sent, 3)
        self.assertEqual(server.connections, 1)
        self.assertEqual(len(server.messages), 3)
        received = email_parser.message_from_bytes(server.messages[0]["data"], policy=policy.default)
        self.assertEqual(received["Subject"], "Rendez-vous confirmé le jeudi 15 octobre 2026 à 14:00")
        self.assertEqual(received["To"], "famille0@example.invalid")
        self.assertEqual(received["Auto-Submitted"], "auto-generated")
        self.assertIn("Conservatoire", received["From"])
        body = received.get_content().replace("\r\n", "\n")  # le protocole SMTP transporte des fins de ligne CRLF
        self.assertEqual(body, "Élève : Léa Dupont\nRéférence : ABC234\nÀ très bientôt, « merci » !\n")
        self.assertEqual(OutboundEmail.objects.filter(status=OutboundEmail.Status.SENT).count(), 3)

    def test_destinataire_refuse_definitivement_les_autres_messages_partent(self):
        """Réponse 550 (adresse inexistante) : le message passe aussitôt « en échec », sans 8 nouveaux essais
        (MET-04) ; le lot continue."""
        bad = make_email(to_address="introuvable@example.invalid")
        good = make_email(to_address="bonne.adresse@example.invalid")
        with SmtpStub(refused=["introuvable@example.invalid"]) as server, smtp_settings(server.port):
            report = services.send_pending_emails()

        self.assertEqual((report.sent, report.retry, report.failed), (1, 0, 1))
        self.assertEqual([m["to"] for m in server.messages], [["bonne.adresse@example.invalid"]])
        bad.refresh_from_db()
        good.refresh_from_db()
        self.assertEqual((bad.status, bad.attempts), (OutboundEmail.Status.FAILED, 1))
        self.assertIn("550", bad.last_error)
        self.assertNotIn("introuvable", bad.last_error)  # l'adresse du destinataire n'est pas conservée
        self.assertEqual(good.status, OutboundEmail.Status.SENT)

    def test_refus_passager_ou_de_reglage_toujours_retente(self):
        """4xx (boîte momentanément indisponible), 5.7.x (« relais refusé »), 5xx sans code étendu ou expéditeur
        refusé (5.1.0) : souvent un réglage du relais, qui toucherait toute la file. Simple échec, nouvel essai."""
        replies = {
            "pleine@example.invalid": "450 4.2.1 <{address}>: Mailbox busy",
            "relais@example.invalid": "554 5.7.1 <{address}>: Relay access denied",
            "brut@example.invalid": "550 Relaying denied",
            "expediteur@example.invalid": "550 5.1.0 <noreply@localhost>: Sender address rejected",
        }
        emails = [make_email(to_address=address) for address in replies]
        with SmtpStub(replies=replies) as server, smtp_settings(server.port):
            report = services.send_pending_emails()

        self.assertEqual((report.sent, report.retry, report.failed), (0, 4, 0))
        for email in emails:
            email.refresh_from_db()
            self.assertEqual(email.status, OutboundEmail.Status.PENDING)

    def test_relais_lent_arret_au_premier_delai_depasse(self):
        """Le relais garde le message mais répond trop tard : un seul message est touché (nouvel essai programmé),
        les autres sont rendus à la file sans tentative comptée, et l'exécution s'arrête (MET-04)."""
        first = make_email()
        others = [make_email() for _ in range(3)]
        with SmtpStub(slow_data=2) as server, smtp_settings(server.port, timeout=1):
            report = services.send_pending_emails()

        self.assertTrue(report.timed_out)
        self.assertEqual((report.sent, report.retry), (0, 1))
        self.assertEqual(len(server.messages), 1)  # un seul message a pu partir en double, pas tout le lot
        first.refresh_from_db()
        self.assertEqual((first.status, first.attempts), (OutboundEmail.Status.PENDING, 1))
        self.assertIn("timed out", first.last_error)
        self.assertIn("a peut-être été remis", first.last_error)
        self.assertGreater(first.next_attempt_at, timeutils.now() + dt.timedelta(minutes=14))
        for email in others:
            email.refresh_from_db()
            self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.PENDING, 0))

        # Pause de 5 minutes : rien ne repart avant (ni le second envoi de la même exécution, ni la minute suivante),
        # pas même un message mis en file pendant la pause.
        waiting = make_email()
        with SmtpStub() as server, smtp_settings(server.port):
            report = services.send_pending_emails(now=timeutils.now() + dt.timedelta(minutes=4))
        self.assertTrue(report.paused)
        self.assertEqual((report.sent, len(server.messages)), (0, 0))
        waiting.refresh_from_db()
        self.assertEqual((waiting.status, waiting.attempts), (OutboundEmail.Status.PENDING, 0))

        # Le relais redevient rapide : après la pause, les messages rendus partent.
        with SmtpStub() as server, smtp_settings(server.port):
            report = services.send_pending_emails(now=timeutils.now() + dt.timedelta(minutes=6))
        self.assertEqual(report.sent, 4)  # sauf le premier, peut-être déjà remis : il attend 15 minutes
        with SmtpStub() as server, smtp_settings(server.port):
            report = services.send_pending_emails(now=timeutils.now() + dt.timedelta(minutes=16))
        self.assertEqual(report.sent, 1)
        for email in others:
            email.refresh_from_db()
            self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.SENT, 1))

    def test_duree_d_envoi_atteinte_la_suite_a_l_execution_suivante(self):
        """Plus aucun message n'est commencé après SEND_TIME_BUDGET_SECONDS : l'envoi tient dans la durée maximale de
        la tâche, même avec un relais lent mais dans les délais."""
        emails = [make_email() for _ in range(3)]
        clock = iter([0.0, 0.0, 0.0, 1.0, 10_000.0, 10_000.0])
        with SmtpStub() as server, smtp_settings(server.port), mock.patch(
            "notifications.services._clock", side_effect=lambda: next(clock)
        ):
            report = services.send_pending_emails()

        self.assertTrue(report.out_of_time)
        self.assertEqual(report.sent, 2)
        self.assertEqual(len(server.messages), 2)
        last = OutboundEmail.objects.get(pk=emails[2].pk)
        self.assertEqual((last.status, last.attempts), (OutboundEmail.Status.PENDING, 0))

    def test_serveur_de_messagerie_eteint(self):
        email = make_email()
        with smtp_settings(unused_port()):
            report = services.send_pending_emails()
        self.assertTrue(report.smtp_down)
        email.refresh_from_db()
        self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.PENDING, 1))
        self.assertIn("ConnectionRefusedError", email.last_error)

        # Le serveur revient : le message part à la prochaine échéance.
        with SmtpStub() as server, smtp_settings(server.port):
            services.send_pending_emails(now=email.next_attempt_at)
        self.assertEqual(len(server.messages), 1)
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.SENT)
