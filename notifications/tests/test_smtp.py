"""Envoi réel par SMTP (smtplib) vers un mini serveur local : connexions, encodage, refus, serveur éteint."""

import datetime as dt
import email as email_parser
from email import policy
from unittest import mock

from django.test import override_settings

from core import timeutils
from core.models import OutboundEmail, SecurityEvent
from notifications import services
from notifications.tests.helpers import NotificationTestCase, make_email
from notifications.tests.smtp_stub import SmtpStub, unused_port


def smtp_settings(port):
    return override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="127.0.0.1",
        EMAIL_PORT=port,
        EMAIL_HOST_USER="",
        EMAIL_HOST_PASSWORD="",
        EMAIL_USE_TLS=False,
        EMAIL_USE_SSL=False,
        EMAIL_TIMEOUT=5,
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

    def test_destinataire_refuse_les_autres_messages_partent(self):
        bad = make_email(to_address="introuvable@example.invalid")
        good = make_email(to_address="bonne.adresse@example.invalid")
        with SmtpStub(refused=["introuvable@example.invalid"]) as server, smtp_settings(server.port):
            report = services.send_pending_emails()

        # Audit MET-04 : un refus 5xx est définitif, le message passe tout de suite « en échec » (avant : réessayé
        # huit fois pendant environ 29 heures pour le même refus).
        self.assertEqual((report.sent, report.retry, report.failed), (1, 0, 1))
        self.assertEqual([m["to"] for m in server.messages], [["bonne.adresse@example.invalid"]])
        bad.refresh_from_db()
        good.refresh_from_db()
        self.assertEqual((bad.status, bad.attempts), (OutboundEmail.Status.FAILED, 1))
        self.assertIn("550", bad.last_error)
        self.assertNotIn("introuvable", bad.last_error)  # l'adresse du destinataire n'est pas conservée
        self.assertEqual(good.status, OutboundEmail.Status.SENT)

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


class RelaisLentTests(NotificationTestCase):
    """Audit MET-04 : e-mails reçus plusieurs fois quand le relais répond lentement."""

    def test_delai_de_60_secondes_en_production(self):
        from django.conf import settings

        self.assertEqual(settings.EMAIL_TIMEOUT, 60)

    def test_arret_au_premier_delai_depasse_les_suivants_ne_sont_pas_tentes(self):
        emails = [make_email(to_address=f"lent{n}@example.invalid") for n in range(3)]
        slow = [email.to_address for email in emails]
        with SmtpStub(slow=slow, delay=2) as server, smtp_settings(server.port), override_settings(EMAIL_TIMEOUT=1):
            report = services.send_pending_emails()

        # Le relais a reçu UN message (accepté sans réponse à temps) ; avant la correction, les trois étaient
        # envoyés puis comptés en échec, donc tous renvoyés au passage suivant (trois doublons).
        self.assertEqual(len(server.messages), 1)
        self.assertEqual((report.sent, report.retry, report.released, report.stopped), (0, 1, 2, "timeout"))
        first, *others = emails
        first.refresh_from_db()
        self.assertEqual((first.status, first.attempts), (OutboundEmail.Status.PENDING, 1))
        # Peut-être remis : nouvel essai dans 15 minutes au moins (au lieu d'une), et c'est écrit.
        self.assertGreaterEqual(first.next_attempt_at, timeutils.now() + dt.timedelta(minutes=14))
        self.assertTrue(first.last_error.startswith("Le relais n'a pas répondu à temps"))
        for email in others:
            email.refresh_from_db()
            # Pas tenté : aucune tentative comptée, dû tout de suite pour l'exécution suivante.
            self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.PENDING, 0))
            self.assertLessEqual(email.next_attempt_at, timeutils.now())

    def test_relais_revenu_les_messages_remis_en_file_partent_une_fois(self):
        emails = [make_email(to_address=f"lent{n}@example.invalid") for n in range(2)]
        with SmtpStub(slow=[emails[0].to_address], delay=2) as server, smtp_settings(server.port), \
                override_settings(EMAIL_TIMEOUT=1):
            services.send_pending_emails()
        with SmtpStub() as server, smtp_settings(server.port):
            services.send_pending_emails()
        # Seul le second part : le premier attend son nouvel essai (15 minutes), il n'est pas renvoyé tout de suite.
        self.assertEqual([m["to"] for m in server.messages], [[emails[1].to_address]])

    def test_refus_temporaire_4xx_reste_en_attente(self):
        email = make_email(to_address="pleine@example.invalid")
        with SmtpStub(codes={"pleine@example.invalid": "452 4.2.2"}) as server, smtp_settings(server.port):
            report = services.send_pending_emails()
        self.assertEqual((report.retry, report.failed), (1, 0))
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.PENDING)

    def test_refus_definitif_5xx_en_echec_et_journalise(self):
        email = make_email(to_address="refuse@example.invalid")
        make_email(to_address="bonne@example.invalid")
        with SmtpStub(codes={"refuse@example.invalid": "554 5.7.1"}) as server, smtp_settings(server.port):
            services.send_pending_emails()
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.FAILED)
        self.assertTrue(SecurityEvent.objects.filter(kind="email_failed", detail__permanent=True).exists())

    def test_relais_qui_refuse_tout_aucun_message_en_echec(self):
        """Relecture : un réglage faux (le relais refuse tous les destinataires) ne doit pas vider la file en « en
        échec » ; l'envoi s'arrête après quelques refus et réessaie plus tard, comme avant."""
        emails = [make_email(to_address=f"famille{n}@example.invalid") for n in range(6)]
        codes = {email.to_address: "554 5.7.1 Relay access denied" for email in emails}
        with SmtpStub(codes=codes) as server, smtp_settings(server.port):
            report = services.send_pending_emails()
        self.assertEqual((report.failed, report.retry, report.stopped), (0, 3, "refusals"))
        self.assertEqual(report.released, 3)
        self.assertFalse(OutboundEmail.objects.filter(status=OutboundEmail.Status.FAILED).exists())

    def test_expediteur_refuse_aucun_message_en_echec(self):
        """Relecture : 553 sur l'expéditeur (ou 535 sur l'identification) vaut pour tous les messages."""
        for n in range(4):
            make_email(to_address=f"famille{n}@example.invalid")
        with SmtpStub(sender_code="553 5.7.1") as server, smtp_settings(server.port):
            report = services.send_pending_emails()
        self.assertTrue(report.smtp_down)
        self.assertEqual((report.failed, report.retry, report.released), (0, 1, 3))
        self.assertFalse(OutboundEmail.objects.filter(status=OutboundEmail.Status.FAILED).exists())


class TailleDuLotTests(NotificationTestCase):
    def test_lot_dimensionne_pour_la_reservation(self):
        # 10 minutes de réservation, 60 s de délai : 8 minutes de budget, 8 messages par lot au plus.
        with override_settings(EMAIL_TIMEOUT=60):
            self.assertEqual(services.send_budget().total_seconds(), 8 * 60)
            self.assertEqual(services.batch_size(), 8)
            # Pire cas : chaque message du lot attend le délai ; le lot tient dans sa réservation.
            self.assertLessEqual(services.batch_size() * 60 + 2 * 60, services.CLAIM_DELAY.total_seconds())
        with override_settings(EMAIL_TIMEOUT=5):
            self.assertEqual(services.batch_size(), services.BATCH_SIZE)

    def test_budget_epuise_aucun_nouvel_envoi_commence(self):
        emails = [make_email(to_address=f"famille{n}@example.invalid") for n in range(3)]
        clock = iter([0, 0, 0, 10_000, 10_000, 10_000, 10_000])
        with SmtpStub() as server, smtp_settings(server.port), \
                mock.patch.object(services, "_monotonic", side_effect=lambda: next(clock)):
            report = services.send_pending_emails()
        # Le premier message part ; le budget est épuisé avant le second : les deux autres sont remis en file.
        self.assertEqual((report.sent, report.released, report.stopped), (1, 2, "budget"))
        self.assertEqual(len(server.messages), 1)
        for email in emails[1:]:
            email.refresh_from_db()
            self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.PENDING, 0))
