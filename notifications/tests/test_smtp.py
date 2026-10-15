"""Envoi réel par SMTP (smtplib) vers un mini serveur local : connexions, encodage, refus, serveur éteint."""

import email as email_parser
from email import policy

from django.test import override_settings

from core.models import OutboundEmail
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

        self.assertEqual((report.sent, report.retry), (1, 1))
        self.assertEqual([m["to"] for m in server.messages], [["bonne.adresse@example.invalid"]])
        bad.refresh_from_db()
        good.refresh_from_db()
        self.assertEqual(bad.status, OutboundEmail.Status.PENDING)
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
