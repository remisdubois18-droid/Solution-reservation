"""Commande du minuteur : enchaînement des étapes, isolation des pannes, code de sortie."""

import datetime as dt
import logging
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TransactionTestCase

from core import timeutils
from core.models import Booking, OutboundEmail
from core.tests.factories import make_booking, make_teacher
from notifications import services
from notifications.management.commands.run_scheduled import Command
from notifications.tests.helpers import NotificationTestCase, hold_advisory_lock, make_email, other_connection


class RunScheduledTests(NotificationTestCase):
    def run_scheduled(self):
        out, err = StringIO(), StringIO()
        call_command("run_scheduled", stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_ordre_des_etapes(self):
        calls = []
        with mock.patch(
            "notifications.management.commands.run_scheduled.call_command",
            side_effect=lambda name, **kwargs: calls.append(name),
        ):
            output, _ = self.run_scheduled()
        self.assertEqual(calls, ["send_emails", "schedule_reminders", "send_digests", "send_emails"])
        self.assertIn("Exécution terminée", output)

    def test_de_bout_en_bout_les_messages_crees_partent_dans_la_meme_minute(self):
        """Message déjà en file + rappel + récapitulatif : tout est parti à la fin de l'exécution."""
        self.teacher.notify_daily_digest = True
        self.teacher.digest_hour = 0
        self.teacher.notification_email = "alice@example.invalid"
        self.teacher.save()
        waiting = make_email(to_address="deja.en.file@example.invalid")
        booking = self.booking_in(10)  # dans la fenêtre de rappel, aujourd'hui ou demain (heure de Paris)

        out, _ = self.run_scheduled()

        recipients = sorted(m.to[0] for m in mail.outbox)
        self.assertEqual(recipients, sorted(["deja.en.file@example.invalid", booking.email, "alice@example.invalid"]))
        self.assertFalse(OutboundEmail.objects.filter(status=OutboundEmail.Status.PENDING).exists())
        subjects = " | ".join(m.subject for m in mail.outbox)
        self.assertIn("Rappel : rendez-vous", subjects)
        self.assertIn("Récapitulatif du", subjects)
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, OutboundEmail.Status.SENT)

        # Une seconde exécution immédiate n'envoie rien de plus.
        mail.outbox.clear()
        self.run_scheduled()
        self.assertEqual(mail.outbox, [])

    def test_une_etape_en_echec_n_empeche_pas_les_suivantes(self):
        self.teacher.notify_daily_digest = True
        self.teacher.digest_hour = 0
        self.teacher.notification_email = "alice@example.invalid"
        self.teacher.save()
        self.booking_in(10)
        out, err = StringIO(), StringIO()

        with mock.patch("notifications.services.queue_reminders", side_effect=RuntimeError("panne simulée")):
            with self.assertRaises(CommandError) as raised:
                call_command("run_scheduled", stdout=out, stderr=err)

        self.assertIn("2. schedule_reminders", str(raised.exception))
        self.assertIn("schedule_reminders", err.getvalue())
        self.assertNotIn("panne simulée", err.getvalue())  # le détail est dans le journal, pas dans la sortie
        # Le récapitulatif a bien été préparé puis envoyé par la dernière étape.
        self.assertEqual([m.to[0] for m in mail.outbox], ["alice@example.invalid"])

    def test_echec_de_la_premiere_etape(self):
        make_email()
        calls = []
        real = services.send_pending_emails

        def flaky(**kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("première étape en panne")
            return real(**kwargs)

        with mock.patch("notifications.services.send_pending_emails", side_effect=flaky):
            with self.assertRaises(CommandError):
                self.run_scheduled()
        self.assertEqual(len(mail.outbox), 1)  # le dernier envoi a rattrapé le message

    def run_like_manage_py(self):
        """Comme `python manage.py run_scheduled` (sans fermer la connexion de test à la fin, ce que fait Django)."""
        command = Command(stdout=StringIO(), stderr=StringIO())
        with mock.patch("django.core.management.base.connections"):
            command.run_from_argv(["manage.py", "run_scheduled"])

    def test_code_de_sortie_different_de_zero_en_cas_d_echec(self):
        with mock.patch("notifications.services.queue_digests", side_effect=RuntimeError("panne")):
            with self.assertRaises(SystemExit) as raised:
                self.run_like_manage_py()
        self.assertEqual(raised.exception.code, 1)

    def test_code_de_sortie_zero_si_tout_va_bien(self):
        self.run_like_manage_py()  # ne lève rien : code de sortie 0

    def test_une_panne_du_serveur_de_messagerie_n_est_pas_une_etape_en_echec(self):
        """Les pannes SMTP sont gérées par les réessais : le minuteur ne doit pas signaler d'incident."""
        make_email()
        with mock.patch("django.core.mail.backends.locmem.EmailBackend.open", side_effect=OSError("injoignable")):
            output, _ = self.run_scheduled()
        self.assertIn("injoignable", output)

    def test_deux_executions_simultanees(self):
        make_email()
        hold_advisory_lock(self, services.LOCK_RUN)
        output, _ = self.run_scheduled()
        self.assertIn("encore en cours", output)
        self.assertEqual(mail.outbox, [])
        self.assertTrue(OutboundEmail.objects.filter(status=OutboundEmail.Status.PENDING, attempts=0).exists())

    def test_le_verrou_est_libere_apres_une_execution(self):
        self.run_scheduled()
        out = StringIO()
        call_command("run_scheduled", stdout=out)
        self.assertNotIn("encore en cours", out.getvalue())

    def test_duree_dans_la_sortie(self):
        output, _ = self.run_scheduled()
        self.assertRegex(output, r"Exécution terminée en \d+\.\d s")


class QuietModeAndLogsTests(NotificationTestCase):
    """Avec -v 0 (minuteur), rien n'est écrit à l'écran ; le journal ne contient que ce qui s'est passé."""

    def enable_logs(self):
        logging.disable(logging.NOTSET)

    def test_silence_avec_v0_mais_le_travail_est_fait(self):
        make_email()
        out, err = StringIO(), StringIO()
        call_command("run_scheduled", verbosity=0, stdout=out, stderr=err)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        self.assertEqual(len(mail.outbox), 1)

    def test_chaque_commande_se_tait_avec_v0(self):
        make_email()
        for name in ("send_emails", "schedule_reminders", "send_digests", "purge_data"):
            out = StringIO()
            call_command(name, verbosity=0, stdout=out)
            self.assertEqual(out.getvalue(), "", name)

    def test_le_journal_mentionne_les_envois(self):
        self.enable_logs()
        make_email()
        with self.assertLogs("resco.notifications", level="INFO") as logs:
            call_command("run_scheduled", verbosity=0)
        self.assertIn("send_emails : 1 envoyé(s)", "\n".join(logs.output))

    def test_le_journal_reste_muet_quand_il_n_y_a_rien_a_faire(self):
        self.enable_logs()
        with self.assertNoLogs("resco.notifications", level="INFO"):
            call_command("run_scheduled", verbosity=0)

    def test_le_journal_mentionne_les_rappels_et_les_echecs(self):
        self.enable_logs()
        self.booking_in(10)
        with self.assertLogs("resco.notifications", level="INFO") as logs:
            services.queue_reminders()
        self.assertIn("1 rappel(s) mis en file", "\n".join(logs.output))
        with self.assertLogs("resco.notifications", level="WARNING") as logs:
            with mock.patch(
                "django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError("panne")
            ):
                services.send_pending_emails()
        self.assertIn("tentative 1 ratée, toujours en attente", "\n".join(logs.output))
        self.assertNotIn("example.invalid", "\n".join(logs.output))  # aucune adresse dans le journal

    def test_une_etape_en_echec_est_journalisee_avec_le_detail(self):
        self.enable_logs()
        with mock.patch("notifications.services.queue_digests", side_effect=RuntimeError("panne simulée")):
            with self.assertLogs("resco.notifications", level="ERROR") as logs, self.assertRaises(CommandError):
                call_command("run_scheduled", verbosity=0, stderr=StringIO())
        self.assertIn("send_digests", "\n".join(logs.output))
        self.assertIn("panne simulée", "\n".join(logs.output))


class BrokenConnectionTests(TransactionTestCase):
    """Une coupure de la connexion à la base pendant une étape n'empêche pas les étapes suivantes."""

    def setUp(self):
        logging.disable(logging.CRITICAL)  # l'échec simulé est journalisé avec sa trace, inutile ici
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_les_etapes_suivantes_repartent_sur_une_connexion_neuve(self):
        teacher = make_teacher("Alice Martin")
        teacher.notify_daily_digest = True
        teacher.digest_hour = 0
        teacher.notification_email = "alice@example.invalid"
        teacher.save()
        start = timeutils.now().replace(microsecond=0) + dt.timedelta(hours=10)
        make_booking(teacher, start)

        def cut_the_connection(**kwargs):
            """Comme si PostgreSQL redémarrait pendant l'étape : le serveur ferme notre connexion."""
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pid = cursor.fetchone()[0]
            other = other_connection()
            try:
                with other.cursor() as cursor:
                    cursor.execute("SELECT pg_terminate_backend(%s)", [pid])
            finally:
                other.close()
            list(Booking.objects.all())  # première requête sur la connexion coupée : erreur

        with mock.patch("notifications.services.queue_reminders", side_effect=cut_the_connection):
            with self.assertRaises(CommandError) as raised:
                call_command("run_scheduled", verbosity=0, stderr=StringIO())

        self.assertIn("2. schedule_reminders", str(raised.exception))
        self.assertNotIn("3.", str(raised.exception))  # l'étape suivante a bien fonctionné
        self.assertEqual([m.to[0] for m in mail.outbox], ["alice@example.invalid"])
