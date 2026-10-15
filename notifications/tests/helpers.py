"""Outils communs aux tests du module « notifications »."""

import datetime as dt
import itertools
import logging
from unittest import mock

from django.db import connection
from django.test import TestCase

from core import timeutils
from core.models import Booking, OutboundEmail, SiteSettings
from core.tests.factories import make_booking, make_teacher

_counter = itertools.count(1)


def paris(year, month, day, hour=0, minute=0):
    """Date et heure de Paris (avec fuseau), pour fixer précisément « maintenant » dans un test."""
    return dt.datetime(year, month, day, hour, minute, tzinfo=timeutils.PARIS)


def make_email(**extra):
    """Un e-mail en attente, prêt à partir (les valeurs peuvent être remplacées)."""
    n = next(_counter)
    values = dict(
        kind="teacher_event",
        dedupe_key=f"test:{n}",
        to_address=f"destinataire{n}@example.invalid",
        subject=f"Sujet {n}",
        body_text=f"Corps du message {n}\n",
    )
    values.update(extra)
    return OutboundEmail.objects.create(**values)


def other_connection():
    """Seconde connexion à la base de test, pour simuler un autre processus (verrous, transactions)."""
    other = connection.copy()
    return other


def hold_advisory_lock(testcase, key):
    """Un « autre processus » prend le verrou `key` et le garde jusqu'à la fin du test."""
    other = other_connection()
    testcase.addCleanup(other.close)
    with other.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", [key])
    return other


def can_take_lock(key):
    """Vrai si un autre processus pourrait prendre le verrou `key` maintenant."""
    other = other_connection()
    try:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
            return cursor.fetchone()[0]
    finally:
        other.close()  # fermer la connexion libère le verrou


def smtp_failure(error):
    """Simule un serveur SMTP qui refuse tous les messages (patch du moteur d'envoi de test)."""
    return mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=error)


def smtp_unreachable(error=None):
    """Simule un serveur SMTP injoignable : l'ouverture de la connexion échoue."""
    return mock.patch(
        "django.core.mail.backends.locmem.EmailBackend.open",
        side_effect=error or ConnectionRefusedError("[Errno 111] Connection refused"),
    )


class NotificationTestCase(TestCase):
    """Un professeur, des paramètres par défaut et quelques outils pour créer des rendez-vous."""

    def setUp(self):
        # Les journaux d'exécution encombreraient la sortie des tests (un test qui les vérifie les réactive).
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.site = SiteSettings.load()
        self.teacher = make_teacher("Alice Martin", duration=30)
        self.now = timeutils.now().replace(microsecond=0)

    def booking_at(self, start, created=None, teacher=None, **extra):
        """Un rendez-vous de 30 minutes à `start`.

        `created` : instant de création (par défaut : il y a trois jours, c'est-à-dire bien avant
        tout rappel, pour que le test ne soit pas piégé par la règle « pas de rappel rétroactif »).
        """
        values = dict(
            student_first_name="Léa",
            student_last_name="Dupont",
            email="famille.dupont@example.invalid",
            phone="0611223344",
            instrument="Violon",
            class_name="Cycle 1",
        )
        values.update(extra)
        booking = make_booking(teacher or self.teacher, start, **values)
        created = created or self.now - dt.timedelta(days=3)
        Booking.objects.filter(pk=booking.pk).update(created_at=created)
        booking.refresh_from_db()
        return booking

    def booking_in(self, hours, **extra):
        """Un rendez-vous qui commence dans `hours` heures (réelles) à partir de maintenant."""
        return self.booking_at(self.now + dt.timedelta(hours=hours), **extra)

    def set_reminder_hours(self, hours):
        self.site.reminder_hours = hours
        self.site.save()
