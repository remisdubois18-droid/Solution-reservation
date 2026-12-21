"""Envoi de la file d'e-mails : nominal, pannes, reprises, verrous (EF-16)."""

import datetime as dt
import smtplib
from io import StringIO
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TransactionTestCase

from core import timeutils
from core.models import Booking, OutboundEmail, SecurityEvent
from core.services import tokens
from core.services.mail import CANCELLED_BODY
from notifications import services
from notifications.tests.helpers import (
    NotificationTestCase,
    can_take_lock,
    hold_advisory_lock,
    make_email,
    other_connection,
    smtp_failure,
    smtp_unreachable,
)

PENDING = OutboundEmail.Status.PENDING


class SendNominalTests(NotificationTestCase):
    def test_envoie_les_messages_en_attente(self):
        first = make_email(to_address="a@example.invalid", subject="Premier", body_text="Bonjour A\n")
        second = make_email(to_address="b@example.invalid", subject="Second", body_text="Bonjour B\n")

        report = services.send_pending_emails()

        self.assertEqual((report.sent, report.retry, report.failed, report.cancelled), (2, 0, 0, 0))
        self.assertEqual(len(mail.outbox), 2)
        sent = {m.to[0]: m for m in mail.outbox}
        self.assertEqual(sent["a@example.invalid"].subject, "Premier")
        self.assertEqual(sent["a@example.invalid"].body, "Bonjour A\n")
        self.assertEqual(sent["a@example.invalid"].from_email, settings.DEFAULT_FROM_EMAIL)
        self.assertEqual(sent["a@example.invalid"].extra_headers["Auto-Submitted"], "auto-generated")
        for email in (first, second):
            email.refresh_from_db()
            self.assertEqual(email.status, OutboundEmail.Status.SENT)
            self.assertEqual(email.attempts, 1)
            self.assertIsNotNone(email.sent_at)
            self.assertEqual(email.last_error, "")

    def test_ne_touche_pas_aux_messages_non_dus_ou_deja_traites(self):
        future = make_email(next_attempt_at=timeutils.now() + dt.timedelta(hours=1))
        done = [
            make_email(status=OutboundEmail.Status.SENT),
            make_email(status=OutboundEmail.Status.FAILED),
            make_email(status=OutboundEmail.Status.CANCELLED),
        ]

        report = services.send_pending_emails()

        self.assertEqual(report.sent, 0)
        self.assertEqual(mail.outbox, [])
        future.refresh_from_db()
        self.assertEqual((future.status, future.attempts), (PENDING, 0))
        for email in done:
            email.refresh_from_db()
            self.assertEqual(email.attempts, 0)

    def test_un_message_n_est_envoye_qu_une_fois(self):
        make_email()
        services.send_pending_emails()
        services.send_pending_emails()
        self.assertEqual(len(mail.outbox), 1)

    def test_les_plus_anciens_partent_en_premier(self):
        now = timeutils.now()
        make_email(subject="Tardif", next_attempt_at=now - dt.timedelta(minutes=1))
        make_email(subject="Précoce", next_attempt_at=now - dt.timedelta(hours=1))
        services.send_pending_emails()
        self.assertEqual([m.subject for m in mail.outbox], ["Précoce", "Tardif"])

    def test_lots_avec_une_connexion_par_lot(self):
        for _ in range(120):
            make_email()
        with mock.patch("notifications.services.get_connection", wraps=services.get_connection) as get_connection:
            report = services.send_pending_emails()
        self.assertEqual(report.sent, 120)
        self.assertEqual(len(mail.outbox), 120)
        # Lots de 8 avec le délai de 60 s (audit MET-04, services.batch_size) : 15 lots, une connexion chacun.
        self.assertEqual(services.batch_size(), 8)
        self.assertEqual(get_connection.call_count, 15)

    def test_limite(self):
        for _ in range(10):
            make_email()
        report = services.send_pending_emails(limit=4)
        self.assertEqual(report.sent, 4)
        self.assertEqual(OutboundEmail.objects.filter(status=PENDING).count(), 6)

    def test_mode_essai_ne_modifie_rien(self):
        make_email()
        reminder = make_email(kind="family_reminder", booking=self.booking_in(-5, status=Booking.Status.CANCELLED))
        report = services.send_pending_emails(dry_run=True)
        self.assertEqual((report.sent, report.cancelled, report.dry_run), (1, 1, True))
        self.assertEqual(mail.outbox, [])
        self.assertEqual(OutboundEmail.objects.filter(status=PENDING).count(), 2)
        reminder.refresh_from_db()
        self.assertEqual(reminder.attempts, 0)

    def test_en_tete_et_corps_sont_ceux_de_la_file(self):
        make_email(subject="Rendez-vous confirmé le jeudi 15 octobre", body_text="Élève : Léa\nÀ très bientôt.\n")
        services.send_pending_emails()
        self.assertEqual(mail.outbox[0].body, "Élève : Léa\nÀ très bientôt.\n")
        self.assertEqual(mail.outbox[0].subject, "Rendez-vous confirmé le jeudi 15 octobre")


class SendFailureTests(NotificationTestCase):
    def test_echec_puis_reprise_avec_retard(self):
        email = make_email()
        start = timeutils.now()

        with smtp_failure(smtplib.SMTPServerDisconnected("Connexion fermée par le serveur")):
            report = services.send_pending_emails(now=start)
        self.assertEqual((report.sent, report.retry, report.failed), (0, 1, 0))
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)
        self.assertEqual(email.attempts, 1)
        self.assertEqual(email.next_attempt_at, start + dt.timedelta(minutes=1))
        self.assertIn("SMTPServerDisconnected", email.last_error)

        # Pas encore l'heure de réessayer : le serveur n'est même pas sollicité.
        with mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages") as send:
            services.send_pending_emails(now=start + dt.timedelta(seconds=30))
        send.assert_not_called()

        # Le serveur est de retour, l'échéance est passée : le message part.
        report = services.send_pending_emails(now=start + dt.timedelta(minutes=2))
        self.assertEqual(report.sent, 1)
        email.refresh_from_db()
        self.assertEqual((email.status, email.attempts, email.last_error), (OutboundEmail.Status.SENT, 2, ""))
        self.assertEqual(len(mail.outbox), 1)

    def test_retards_croissants_puis_echec_definitif_apres_8_tentatives(self):
        email = make_email()
        moment = timeutils.now()
        expected_delays = [1, 5, 15, 60, 240, 480, 960]
        with smtp_failure(smtplib.SMTPServerDisconnected("panne")):
            for attempt, delay in enumerate(expected_delays, start=1):
                services.send_pending_emails(now=moment)
                email.refresh_from_db()
                self.assertEqual(email.status, PENDING)
                self.assertEqual(email.attempts, attempt)
                self.assertEqual(email.next_attempt_at - moment, dt.timedelta(minutes=delay), f"tentative {attempt}")
                moment = email.next_attempt_at
            report = services.send_pending_emails(now=moment)  # 8e tentative
        self.assertEqual(report.failed, 1)
        email.refresh_from_db()
        self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.FAILED, 8))
        self.assertTrue(email.last_error)

        # Un message en échec définitif n'est plus jamais repris.
        with mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages") as send:
            services.send_pending_emails(now=moment + dt.timedelta(days=30))
        send.assert_not_called()

    def test_echec_definitif_journalise_sans_adresse(self):
        email = make_email(to_address="famille.secrete@example.invalid", attempts=7)
        with smtp_failure(smtplib.SMTPServerDisconnected("panne")):
            services.send_pending_emails()
        event = SecurityEvent.objects.get(kind="email_failed")
        self.assertEqual(event.detail["email_id"], email.pk)
        self.assertNotIn("famille.secrete", str(event.detail))

    def test_un_message_en_echec_ne_bloque_pas_les_suivants(self):
        bad = make_email(to_address="mauvais@example.invalid")
        good = make_email(to_address="bon@example.invalid")
        real_send = mail.get_connection().send_messages

        def flaky(messages):
            if messages[0].to == ["mauvais@example.invalid"]:
                raise smtplib.SMTPDataError(451, b"Erreur locale, reessayez")  # refus temporaire (4xx)
            return real_send(messages)

        with smtp_failure(flaky):
            report = services.send_pending_emails()
        self.assertEqual((report.sent, report.retry), (1, 1))
        bad.refresh_from_db()
        good.refresh_from_db()
        self.assertEqual((bad.status, good.status), (PENDING, OutboundEmail.Status.SENT))

    def test_serveur_injoignable_arrete_l_execution(self):
        emails = [make_email() for _ in range(60)]
        with smtp_unreachable():
            report = services.send_pending_emails()
        self.assertTrue(report.smtp_down)
        size = services.batch_size()
        self.assertEqual(report.retry, size)  # seul le premier lot a été tenté
        self.assertEqual(OutboundEmail.objects.filter(attempts=1).count(), size)
        self.assertEqual(OutboundEmail.objects.filter(attempts=0).count(), 60 - size)
        emails[0].refresh_from_db()
        self.assertIn("ConnectionRefusedError", emails[0].last_error)

    def test_aucune_adresse_dans_le_message_d_erreur(self):
        email = make_email(to_address="famille.secrete@example.invalid")
        error = smtplib.SMTPRecipientsRefused({"famille.secrete@example.invalid": (550, b"5.1.1 inconnu")})
        with smtp_failure(error):
            services.send_pending_emails()
        email.refresh_from_db()
        self.assertNotIn("famille.secrete", email.last_error)
        self.assertIn("550", email.last_error)

        other = make_email(to_address="autre.famille@example.invalid")
        data_error = smtplib.SMTPDataError(554, b"<autre.famille@example.invalid>: rejete pour spam")
        with smtp_failure(data_error):
            services.send_pending_emails()
        other.refresh_from_db()
        self.assertNotIn("autre.famille", other.last_error)
        self.assertIn("554", other.last_error)
        self.assertIn("[adresse]", other.last_error)

    def test_message_d_erreur_limite_a_500_caracteres(self):
        email = make_email()
        with smtp_failure(RuntimeError("x" * 2000)):
            services.send_pending_emails()
        email.refresh_from_db()
        self.assertEqual(len(email.last_error), 500)

    def test_le_serveur_n_accepte_aucun_message(self):
        email = make_email()
        with smtp_failure(lambda messages: 0):
            report = services.send_pending_emails()
        self.assertEqual(report.retry, 1)
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)


class SendSafetyTests(NotificationTestCase):
    def test_la_tentative_est_enregistree_avant_l_envoi(self):
        """Une panne brutale pendant l'envoi provoque au pire un doublon, jamais une perte."""
        email = make_email()
        seen = {}
        real_send = mail.get_connection().send_messages

        def spy(messages):
            row = OutboundEmail.objects.get(pk=email.pk)
            seen.update(status=row.status, attempts=row.attempts, next_attempt_at=row.next_attempt_at)
            return real_send(messages)

        start = timeutils.now()
        with smtp_failure(spy):
            services.send_pending_emails(now=start)
        self.assertEqual(seen["status"], PENDING)
        self.assertEqual(seen["attempts"], 1)
        self.assertEqual(seen["next_attempt_at"], start + dt.timedelta(minutes=10))

    def test_arret_brutal_pendant_l_envoi_le_message_sera_repris(self):
        email = make_email()
        start = timeutils.now()
        with smtp_failure(KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            services.send_pending_emails(now=start)
        email.refresh_from_db()
        self.assertEqual((email.status, email.attempts), (PENDING, 1))

        # Dans les 10 minutes : on n'insiste pas (l'envoi a peut-être abouti).
        services.send_pending_emails(now=start + dt.timedelta(minutes=5))
        self.assertEqual(mail.outbox, [])
        # Ensuite : le message repart.
        services.send_pending_emails(now=start + dt.timedelta(minutes=11))
        self.assertEqual(len(mail.outbox), 1)
        # Et le verrou a bien été libéré malgré l'interruption.
        self.assertTrue(can_take_lock(services.LOCK_SEND))

    def test_le_verrou_est_tenu_pendant_l_envoi_puis_libere(self):
        make_email()
        real_send = mail.get_connection().send_messages
        during = []

        def spy(messages):
            during.append(can_take_lock(services.LOCK_SEND))
            return real_send(messages)

        with smtp_failure(spy):
            services.send_pending_emails()
        self.assertEqual(during, [False])
        self.assertTrue(can_take_lock(services.LOCK_SEND))

    def test_deux_executions_ne_s_enchevetrent_pas(self):
        make_email()
        hold_advisory_lock(self, services.LOCK_SEND)  # un autre processus est en train d'envoyer
        report = services.send_pending_emails()
        self.assertTrue(report.locked)
        self.assertEqual(mail.outbox, [])
        out = StringIO()
        call_command("send_emails", stdout=out)
        self.assertIn("déjà en cours", out.getvalue())
        self.assertEqual(OutboundEmail.objects.filter(status=PENDING, attempts=0).count(), 1)


class ReminderCancellationTests(NotificationTestCase):
    """Un rappel devenu inutile est annulé sans envoi (rendez-vous annulé, passé ou déplacé)."""

    def queue_reminder(self, booking, **extra):
        return make_email(kind="family_reminder", booking=booking, dedupe_key=services.reminder_key(booking), **extra)

    def run_and_reload(self, email):
        report = services.send_pending_emails()
        email.refresh_from_db()
        return report, email

    def test_rappel_valide_envoye(self):
        booking = self.booking_in(10)
        report, email = self.run_and_reload(self.queue_reminder(booking))
        self.assertEqual((report.sent, report.cancelled), (1, 0))
        self.assertEqual(email.status, OutboundEmail.Status.SENT)

    def test_rendez_vous_annule(self):
        booking = self.booking_in(10, status=Booking.Status.CANCELLED)
        report, email = self.run_and_reload(self.queue_reminder(booking))
        self.assertEqual((report.sent, report.cancelled), (0, 1))
        self.assertEqual((email.status, email.attempts), (OutboundEmail.Status.CANCELLED, 0))
        self.assertIn("annulé", email.last_error)
        self.assertEqual(mail.outbox, [])

    def test_rendez_vous_deja_passe(self):
        booking = self.booking_in(-2)
        report, email = self.run_and_reload(self.queue_reminder(booking))
        self.assertEqual(report.cancelled, 1)
        self.assertEqual(email.status, OutboundEmail.Status.CANCELLED)
        self.assertIn("commencé", email.last_error)

    def test_rendez_vous_deplace(self):
        booking = self.booking_in(10)
        email = self.queue_reminder(booking)
        later = dt.timedelta(hours=3)
        Booking.objects.filter(pk=booking.pk).update(
            starts_at=booking.starts_at + later, ends_at=booking.ends_at + later
        )
        report, email = self.run_and_reload(email)
        self.assertEqual(report.cancelled, 1)
        self.assertIn("déplacé", email.last_error)

    def test_rendez_vous_supprime(self):
        booking = self.booking_in(10)
        email = self.queue_reminder(booking)
        booking.delete()
        report, email = self.run_and_reload(email)
        self.assertEqual(report.cancelled, 1)
        self.assertEqual(email.status, OutboundEmail.Status.CANCELLED)

    def test_confirmation_d_un_rendez_vous_annule_depuis_ne_part_plus(self):
        """Audit bugs-fonctionnels#1 : une confirmation restée en file (panne de messagerie) ne part plus une fois le
        rendez-vous annulé ; avant, la famille recevait « confirmé » après « annulé »."""
        booking = self.booking_in(10, status=Booking.Status.CANCELLED)
        email = make_email(kind="family_confirmation", booking=booking, to_address=booking.email)
        report, email = self.run_and_reload(email)
        self.assertEqual((report.sent, report.cancelled), (0, 1))
        self.assertEqual(email.status, OutboundEmail.Status.CANCELLED)
        self.assertIn("annulé", email.last_error)
        self.assertEqual(email.body_text, CANCELLED_BODY)  # texte effacé : il n'est jamais parti

    def test_l_annulation_elle_meme_part_meme_si_le_rendez_vous_est_annule(self):
        booking = self.booking_in(10, status=Booking.Status.CANCELLED)
        email = make_email(kind="family_cancelled", booking=booking, to_address=booking.email)
        report, email = self.run_and_reload(email)
        self.assertEqual(report.sent, 1)

    def test_les_messages_aux_agents_partent_toujours(self):
        email = make_email(kind="staff_invitation", to_address="agent@example.invalid")
        report, email = self.run_and_reload(email)
        self.assertEqual(report.sent, 1)

    def test_adresse_anonymisee_jamais_utilisee(self):
        email = make_email(to_address="anonyme-12@anonymise.invalid")
        report, email = self.run_and_reload(email)
        self.assertEqual((report.sent, report.cancelled), (0, 1))
        self.assertEqual(mail.outbox, [])


class SendCommandTests(NotificationTestCase):
    def call(self, *args):
        out = StringIO()
        call_command("send_emails", *args, stdout=out)
        return out.getvalue()

    def test_sortie_lisible(self):
        make_email()
        output = self.call()
        self.assertIn("1 envoyé(s)", output)
        self.assertIn("0 en échec", output)

    def test_sortie_aux_noms_de_la_page_e_mails(self):
        # « En attente » (nouvel essai programmé) et « En échec » (essais épuisés), comme les états de la page
        # « E-mails » : un message encore réessayé n'est jamais annoncé « en échec ».
        make_email()
        with smtp_unreachable():
            output = self.call()
        self.assertIn("0 envoyé(s), 1 en attente d'un nouvel essai, 0 en échec, 0 annulé(s).", output)
        self.assertNotIn("abandonn", output)
        email = make_email()
        OutboundEmail.objects.filter(pk=email.pk).update(attempts=services.MAX_ATTEMPTS - 1)
        OutboundEmail.objects.exclude(pk=email.pk).delete()
        with mock.patch(
            "django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError("panne")
        ):
            output = self.call()
        self.assertIn("0 en attente d'un nouvel essai, 1 en échec,", output)
        self.assertEqual(OutboundEmail.objects.get(pk=email.pk).get_status_display(), "En échec")

    def test_option_dry_run(self):
        make_email()
        output = self.call("--dry-run")
        self.assertIn("Mode essai", output)
        self.assertIn("1 message(s) seraient envoyés", output)
        self.assertEqual(mail.outbox, [])

    def test_option_limit(self):
        for _ in range(3):
            make_email()
        self.call("--limit", "2")
        self.assertEqual(len(mail.outbox), 2)

    def test_limite_invalide(self):
        with self.assertRaises(CommandError):
            self.call("--limit", "0")

    def test_serveur_injoignable_signale(self):
        make_email()
        with smtp_unreachable():
            output = self.call()
        self.assertIn("injoignable", output)

    def test_rappel_complet_de_bout_en_bout(self):
        """Un rappel mis en file par le planificateur part avec le lien personnel de la famille."""
        booking = self.booking_in(10)
        services.queue_reminders()
        self.call()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(tokens.current_token(booking), mail.outbox[0].body)


class SkipLockedTests(TransactionTestCase):
    """Deux processus qui lisent la file en même temps ne prennent jamais le même message."""

    def test_une_ligne_verrouillee_par_un_autre_processus_est_ignoree(self):
        locked = make_email(subject="Verrouillé")
        free = make_email(subject="Libre")
        other = other_connection()
        try:
            other.set_autocommit(False)
            with other.cursor() as cursor:
                cursor.execute("SELECT id FROM core_outboundemail WHERE id = %s FOR UPDATE", [locked.pk])
            report = services.send_pending_emails()
            self.assertEqual(report.sent, 1)
            self.assertEqual([m.subject for m in mail.outbox], ["Libre"])
            free.refresh_from_db()
            locked.refresh_from_db()
            self.assertEqual(free.status, OutboundEmail.Status.SENT)
            self.assertEqual((locked.status, locked.attempts), (PENDING, 0))
        finally:
            other.rollback()
            other.close()
        self.assertEqual(connection.in_atomic_block, False)
