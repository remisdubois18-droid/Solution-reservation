"""Outils internes : verrous consultatifs, mode essai, description des erreurs."""

import smtplib

from django.db import transaction

from core.models import OutboundEmail
from notifications import services
from notifications.tests.helpers import NotificationTestCase, can_take_lock, make_email


class AdvisoryLockTests(NotificationTestCase):
    def test_verrou_pris_puis_libere(self):
        with services.advisory_lock(services.LOCK_SEND) as acquired:
            self.assertTrue(acquired)
            self.assertFalse(can_take_lock(services.LOCK_SEND))
            self.assertTrue(can_take_lock(services.LOCK_PURGE))  # un autre verrou reste libre
        self.assertTrue(can_take_lock(services.LOCK_SEND))

    def test_verrou_deja_pris_par_un_autre_processus(self):
        from notifications.tests.helpers import hold_advisory_lock

        hold_advisory_lock(self, services.LOCK_SEND)
        with services.advisory_lock(services.LOCK_SEND) as acquired:
            self.assertFalse(acquired)

    def test_verrou_libere_meme_en_cas_d_erreur(self):
        with self.assertRaises(RuntimeError):
            with services.advisory_lock(services.LOCK_QUEUE):
                raise RuntimeError("boum")
        self.assertTrue(can_take_lock(services.LOCK_QUEUE))

    def test_verrou_desactive(self):
        with services.advisory_lock(services.LOCK_SEND, enabled=False) as acquired:
            self.assertTrue(acquired)
            self.assertTrue(can_take_lock(services.LOCK_SEND))

    def test_les_quatre_verrous_sont_distincts(self):
        keys = [services.LOCK_SEND, services.LOCK_QUEUE, services.LOCK_PURGE, services.LOCK_RUN]
        self.assertEqual(len(set(keys)), 4)


class DryRunGuardTests(NotificationTestCase):
    def test_mode_essai_annule_les_ecritures(self):
        with services.dry_run_guard(True):
            make_email()
            self.assertEqual(OutboundEmail.objects.count(), 1)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_hors_mode_essai_les_ecritures_sont_gardees(self):
        with services.dry_run_guard(False):
            make_email()
        self.assertEqual(OutboundEmail.objects.count(), 1)

    def test_mode_essai_dans_une_transaction_existante(self):
        with transaction.atomic():
            with services.dry_run_guard(True):
                make_email()
            self.assertEqual(OutboundEmail.objects.count(), 0)


class DescribeErrorTests(NotificationTestCase):
    def test_destinataire_refuse(self):
        error = smtplib.SMTPRecipientsRefused({"a@b.fr": (550, b"inconnu"), "c@d.fr": (553, b"refus")})
        text = services.describe_error(error)
        self.assertIn("550", text)
        self.assertIn("553", text)
        self.assertNotIn("@", text)

    def test_reponse_du_serveur_sans_adresse(self):
        text = services.describe_error(smtplib.SMTPDataError(554, b"5.7.1 <a@b.fr> bloque\npar le filtre"))
        self.assertEqual(text, "SMTPDataError : 554 5.7.1 [adresse] bloque par le filtre")

    def test_erreur_reseau(self):
        text = services.describe_error(TimeoutError("timed out"))
        self.assertEqual(text, "TimeoutError : timed out")

    def test_reponse_sous_forme_de_texte(self):
        self.assertEqual(
            services.describe_error(smtplib.SMTPAuthenticationError(535, "Identifiants refusés")),
            "SMTPAuthenticationError : 535 Identifiants refusés",
        )
