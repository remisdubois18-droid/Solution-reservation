"""Neutralisation de la file d'e-mails après une restauration de sauvegarde (EF-16)."""

import datetime as dt
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import CommandError, call_command

from core import timeutils
from core.models import OutboundEmail, SecurityEvent
from notifications import services
from notifications.tests.helpers import NotificationTestCase, hold_advisory_lock, make_email, paris

PENDING = OutboundEmail.Status.PENDING
CANCELLED = OutboundEmail.Status.CANCELLED


class NeutralizeTests(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.incident = timeutils.now().replace(microsecond=0)
        self.before = self.incident.isoformat()

    def email(self, hours_before_incident, **extra):
        email = make_email(**extra)
        OutboundEmail.objects.filter(pk=email.pk).update(
            created_at=self.incident - dt.timedelta(hours=hours_before_incident)
        )
        return email

    def call(self, *args, answer=None):
        out = StringIO()
        if answer is None:
            call_command("neutralize_mail_queue", *args, stdout=out)
        else:
            with mock.patch("builtins.input", return_value=answer):
                call_command("neutralize_mail_queue", *args, stdout=out)
        return out.getvalue()

    def test_annule_les_messages_en_attente_crees_avant_l_incident(self):
        old = [self.email(5), self.email(1)]
        after = self.email(-1)  # créé après l'incident : légitime
        sent = self.email(5, status=OutboundEmail.Status.SENT, last_error="")
        failed = self.email(5, status=OutboundEmail.Status.FAILED, last_error="panne")

        output = self.call("--before", self.before, "--yes")

        self.assertIn("2 e-mail(s) en attente", output)
        self.assertIn("2 e-mail(s) en attente annulé(s)", output)
        for email in old:
            email.refresh_from_db()
            self.assertEqual(email.status, CANCELLED)
            self.assertIn("restauration", email.last_error)
        for email, status, error in (
            (after, PENDING, ""),
            (sent, OutboundEmail.Status.SENT, ""),
            (failed, OutboundEmail.Status.FAILED, "panne"),
        ):
            email.refresh_from_db()
            self.assertEqual((email.status, email.last_error), (status, error))

    def test_les_messages_neutralises_ne_partent_jamais_mais_les_nouveaux_oui(self):
        self.email(2, subject="Ancien")
        self.email(-1, subject="Nouveau")
        self.call("--before", self.before, "--yes")
        services.send_pending_emails()
        self.assertEqual([m.subject for m in mail.outbox], ["Nouveau"])

    def test_confirmation_refusee(self):
        email = self.email(2)
        with self.assertRaises(CommandError):
            self.call("--before", self.before, answer="non")
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)

    def test_confirmation_acceptee(self):
        email = self.email(2)
        output = self.call("--before", self.before, answer="oui")
        email.refresh_from_db()
        self.assertEqual(email.status, CANCELLED)
        self.assertIn("1 e-mail(s) en attente annulé(s)", output)

    def test_sans_terminal_la_confirmation_est_impossible(self):
        email = self.email(2)
        with mock.patch("builtins.input", side_effect=EOFError), self.assertRaisesMessage(CommandError, "--yes"):
            call_command("neutralize_mail_queue", "--before", self.before, stdout=StringIO())
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)

    def test_file_vide_la_commande_se_termine_sans_erreur(self):
        self.email(-1)  # créé après l'incident : rien à annuler
        output = self.call("--before", self.before, "--yes")
        self.assertIn("0 e-mail(s) en attente ont été créés avant", output)
        self.assertIn("0 e-mail(s) en attente annulé(s)", output)

    def test_instant_invalide_ou_sans_fuseau_refuse(self):
        email = self.email(2)
        for value in ("hier", "2026-10-15", "2026-10-15T08:30:00", "", "15/10/2026 08:30"):
            with self.subTest(value=value), self.assertRaisesMessage(CommandError, "ISO 8601"):
                self.call("--before", value, "--yes")
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)

    def test_instant_dans_le_futur_refuse(self):
        email = self.email(2)
        future = (timeutils.now() + dt.timedelta(hours=3)).isoformat()
        with self.assertRaisesMessage(CommandError, "futur"):
            self.call("--before", future, "--yes")
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)

    def test_formats_iso_acceptes(self):
        email = self.email(2)
        utc_form = self.incident.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.call("--before", utc_form, "--yes")
        email.refresh_from_db()
        self.assertEqual(email.status, CANCELLED)

    def test_option_before_obligatoire(self):
        with self.assertRaises(CommandError):
            call_command("neutralize_mail_queue", "--yes", stdout=StringIO())

    def test_operation_journalisee(self):
        self.email(2)
        self.email(3)
        self.call("--before", self.before, "--yes")
        event = SecurityEvent.objects.get(kind="mail_queue_neutralized")
        self.assertEqual(event.detail["count"], 2)
        self.assertEqual(event.detail["before"], self.before)

    def test_refuse_pendant_un_envoi(self):
        email = self.email(2)
        hold_advisory_lock(self, services.LOCK_SEND)
        with self.assertRaisesMessage(CommandError, "envoi"):
            self.call("--before", self.before, "--yes")
        email.refresh_from_db()
        self.assertEqual(email.status, PENDING)


class NeutralizeRegenerableTests(NotificationTestCase):
    """Rappels et récapitulatifs peut-être déjà partis avant l'incident : ils ne sont pas recréés après."""

    def test_rappel_peut_etre_deja_envoye_n_est_pas_recree(self):
        booking = self.booking_in(20)  # moment du rappel : il y a 4 heures
        incident = self.now - dt.timedelta(hours=1)  # l'ancien serveur a donc pu l'envoyer

        report = services.neutralize_queue(incident, now=self.now)

        self.assertEqual(report.reminders, 1)
        marker = OutboundEmail.objects.get(dedupe_key=services.reminder_key(booking))
        self.assertEqual((marker.status, marker.kind, marker.booking), (CANCELLED, "family_reminder", booking))
        self.assertIn("restauration", marker.last_error)
        self.assertEqual(services.queue_reminders(now=self.now).queued, 0)
        services.send_pending_emails()
        self.assertEqual(mail.outbox, [])

    def test_rappel_qui_n_a_pas_pu_partir_reste_a_faire(self):
        """Le moment du rappel est tombé PENDANT la panne : il part, avec du retard, mais il part."""
        booking = self.booking_in(23)  # moment du rappel : il y a 1 heure
        incident = self.now - dt.timedelta(hours=3)
        report = services.neutralize_queue(incident, now=self.now)
        self.assertEqual(report.reminders, 0)
        self.assertEqual(services.queue_reminders(now=self.now).queued, 1)
        self.assertEqual(OutboundEmail.objects.get(booking=booking).status, PENDING)

    def test_pas_de_marqueur_hors_fenetre_ou_pour_un_rendez_vous_sans_objet(self):
        self.booking_in(40)  # le rappel n'est pas encore dû
        self.booking_in(21, status="cancelled", email="a@example.invalid")
        self.booking_in(-2, email="b@example.invalid")  # déjà passé
        self.booking_in(10, email="")  # sans adresse
        report = services.neutralize_queue(self.now - dt.timedelta(hours=1), now=self.now)
        self.assertEqual(report.reminders, 0)

    def test_sans_rappels_pas_de_marqueurs(self):
        self.set_reminder_hours(0)
        self.booking_in(10)
        self.assertEqual(services.neutralize_queue(self.now, now=self.now).reminders, 0)

    def test_deux_neutralisations_de_suite(self):
        self.booking_in(10)
        first = services.neutralize_queue(self.now - dt.timedelta(hours=1), now=self.now)
        second = services.neutralize_queue(self.now - dt.timedelta(hours=1), now=self.now)
        self.assertEqual((first.reminders, second.reminders), (1, 0))

    def digest_setup(self):
        self.teacher.notify_daily_digest = True
        self.teacher.digest_hour = 7
        self.teacher.notification_email = "alice@example.invalid"
        self.teacher.save()
        self.booking_at(paris(2027, 3, 17, 15, 0))

    def test_recapitulatif_du_jour_peut_etre_deja_parti(self):
        self.digest_setup()
        restoration = paris(2027, 3, 17, 12, 0)
        report = services.neutralize_queue(paris(2027, 3, 17, 9, 0), now=restoration)  # incident après 7 h
        self.assertEqual(report.digests, 1)
        marker = OutboundEmail.objects.get(kind="teacher_digest")
        self.assertEqual((marker.status, marker.to_address), (CANCELLED, "alice@example.invalid"))
        self.assertEqual(services.queue_digests(now=restoration).queued, 0)

    def test_recapitulatif_pas_encore_parti_avant_l_incident(self):
        self.digest_setup()
        restoration = paris(2027, 3, 17, 12, 0)
        report = services.neutralize_queue(paris(2027, 3, 17, 6, 0), now=restoration)  # incident avant 7 h
        self.assertEqual(report.digests, 0)
        self.assertEqual(services.queue_digests(now=restoration).queued, 1)

    def test_incident_de_la_veille_aucun_marqueur_de_recapitulatif(self):
        self.digest_setup()
        report = services.neutralize_queue(paris(2027, 3, 16, 20, 0), now=paris(2027, 3, 17, 9, 0))
        self.assertEqual(report.digests, 0)

    def test_commande_annonce_les_rappels_non_recrees(self):
        self.booking_in(10)
        out = StringIO()
        call_command("neutralize_mail_queue", "--before", self.now.isoformat(), "--yes", stdout=out)
        self.assertIn("1 rappel(s) et 0 récapitulatif(s)", out.getvalue())
        self.assertEqual(services.queue_reminders().queued, 0)
