"""Outils communs aux tests du lien personnel."""

import datetime as dt
import re

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from core import timeutils
from core.models import SiteSettings
from core.services import tokens
from core.tests.factories import make_booking, make_teacher, next_weekday


class PersonalTestCase(TestCase):
    """Un professeur (mardi 14 h à 17 h, mercredi 10 h à 12 h) et un rendez-vous de 30 minutes dans le futur."""

    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin", duration=30, windows=((1, "14:00", "17:00"), (2, "10:00", "12:00"))
        )
        # Un mardi à 14 h, une à deux semaines plus tard.
        self.start = next_weekday(1, hour=14)
        self.booking = make_booking(
            self.teacher,
            self.start,
            student_first_name="Léa",
            student_last_name="Martin",
            email="lea.martin@example.fr",
            phone="0612345678",
            instrument="Violon",
            class_name="Cycle 1",
        )
        self.token = tokens.issue_link(self.booking)

    # --- Ouverture d'un lien ---------------------------------------------------

    def open_link(self, client=None, token=None):
        """Ouvre le lien comme le ferait la famille (suit la redirection)."""
        client = client or self.client
        return client.get(reverse("personal:open", kwargs={"token": token or self.token}), follow=True)

    def login_as_family(self, client=None):
        """Ouvre le lien du rendez-vous de test et renvoie le client (la session est établie)."""
        client = client or self.client
        response = client.get(reverse("personal:open", kwargs={"token": self.token}))
        assert response.status_code == 302, response.status_code
        return client

    # --- Aides diverses ----------------------------------------------------------

    def settings_with(self, **values):
        site = SiteSettings.load()
        for name, value in values.items():
            setattr(site, name, value)
        site.save()
        return site

    def booking_now(self):
        self.booking.refresh_from_db()
        return self.booking

    def slot_iso(self, hour, minute=0, day=None):
        """ISO 8601 d'un créneau de ce mardi (ou d'un autre jour) à l'heure de Paris."""
        base = timeutils.to_local(self.start).date() if day is None else day
        return timeutils.aware(base, dt.time(hour, minute)).isoformat()


def messages_of(response):
    """Textes des messages affichés dans la réponse (après redirection suivie) ou stockés pour la suivante."""
    if hasattr(response, "context") and response.context is not None:
        try:
            return [str(message) for message in response.context["messages"]]
        except KeyError:
            pass
    return [str(message) for message in get_messages(response.wsgi_request)]


def hidden_value(response, name):
    """Valeur d'un champ caché du premier formulaire qui le contient."""
    html = response.content.decode()
    match = re.search(r'name="%s" value="([^"]*)"' % re.escape(name), html)
    assert match, f"champ caché {name} introuvable"
    return match.group(1)
