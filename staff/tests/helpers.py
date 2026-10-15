"""Outils communs aux tests de l'espace agents."""

import datetime as dt
import re

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from core import timeutils
from core.models import Booking, StaffUser
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

Role = StaffUser.Role

# Une semaine lointaine, indépendante de la date du jour (aucun test ne dépend de l'horloge).
# Lundi 5 mars 2035 : semaine ordinaire, heure d'hiver.
FAR_MONDAY = dt.date(2035, 3, 5)

# Coordonnées de la famille de test : elles ne doivent JAMAIS apparaître sans habilitation.
FAMILY_EMAIL = "famille.secrete@example.invalid"
FAMILY_PHONE = "0611223344"


def far(day_offset=0, hour=14, minute=0, monday=FAR_MONDAY):
    """Un instant (heure de Paris) dans la semaine lointaine : day_offset = 0 pour le lundi."""
    return timeutils.aware(monday + dt.timedelta(days=day_offset), dt.time(hour, minute))


class StaffTestCase(TestCase):
    """Trois professeurs et des agents de chaque rôle.

    - Alice, Bruno et Carla sont des professeurs (fiches) ;
    - un compte par rôle, avec des habilitations aux coordonnées différentes.
    """

    def setUp(self):
        self.alice = make_teacher(
            "Alice Martin", color="#2a6f97", windows=((1, "09:00", "18:00"), (2, "09:00", "18:00"))
        )
        self.bruno = make_teacher("Bruno Durand", color="#b5651d", windows=((1, "09:00", "18:00"),))
        self.carla = make_teacher("Carla Petit", color="#4f7942", windows=((3, "09:00", "18:00"),))

        self.admin = make_user(Role.ADMIN, contacts="all")
        self.manager = make_user(Role.MANAGER, contacts="all")
        # Gestionnaire au périmètre restreint à Alice, avec accès aux coordonnées de « ses » rendez-vous.
        self.manager_alice = make_user(Role.MANAGER, contacts="own", all_teachers=False)
        self.manager_alice.perimeter.add(self.alice)
        self.reader = make_user(Role.READER, contacts="none")
        self.reader_contacts = make_user(Role.READER, contacts="all")
        self.reader_alice = make_user(Role.READER, contacts="all", all_teachers=False)
        self.reader_alice.perimeter.add(self.alice)
        self.prof_alice = make_user(Role.PROFESSOR, teacher=self.alice, contacts="own")
        self.prof_bruno = make_user(Role.PROFESSOR, teacher=self.bruno, contacts="none")
        # Carla gère aussi l'agenda d'Alice (habilitation supplémentaire).
        self.prof_carla = make_user(Role.PROFESSOR, teacher=self.carla, contacts="own")
        self.prof_carla.extra_managed.add(self.alice)

    # --- Connexion ---------------------------------------------------------------------------

    def login(self, user, client=None):
        """Connecte l'agent comme après la double authentification (voir core.middleware)."""
        client = client or self.client
        client.force_login(user)
        session = client.session
        session["mfa_verified"] = True
        session.save()
        return client

    # --- Données -----------------------------------------------------------------------------

    def booking(self, teacher=None, starts_at=None, minutes=30, **extra):
        """Un rendez-vous avec les coordonnées de test, par défaut chez Alice, mardi de la semaine lointaine."""
        values = dict(email=FAMILY_EMAIL, phone=FAMILY_PHONE)
        values.update(extra)
        return make_booking(teacher or self.alice, starts_at or far(1, 14), minutes=minutes, **values)

    def future_booking(self, teacher=None, weeks_ahead=1, hour=14, **extra):
        """Un rendez-vous à venir, dans la plage de disponibilité du professeur (un mardi, à 14 h par défaut).

        `weeks_ahead` et `hour` permettent de créer plusieurs rendez-vous sans qu'ils se chevauchent.
        """
        return self.booking(teacher, next_weekday(1, hour=hour, weeks_ahead=weeks_ahead), **extra)

    def past_booking(self, teacher=None, **extra):
        return self.booking(teacher, timeutils.now() - dt.timedelta(days=3), **extra)

    def refresh(self, booking):
        booking.refresh_from_db()
        return booking

    # --- Lecture des réponses ------------------------------------------------------------------

    def messages_of(self, response):
        if getattr(response, "context", None) is not None:
            try:
                return [str(m) for m in response.context["messages"]]
            except KeyError:
                pass
        return [str(m) for m in get_messages(response.wsgi_request)]

    def html(self, response):
        return response.content.decode()

    def url(self, name, *args, **query):
        url = reverse(name, args=args)
        if query:
            from urllib.parse import urlencode

            url += "?" + urlencode(query)
        return url


def hidden_value(response, name):
    """Valeur d'un champ caché du premier formulaire qui le contient."""
    match = re.search(r'name="%s" value="([^"]*)"' % re.escape(name), response.content.decode())
    assert match, f"champ caché {name} introuvable"
    return match.group(1)


def version_of(response):
    return int(hidden_value(response, "version"))


class ActionTestCase(StaffTestCase):
    """Aides pour les tests des actions (POST) sur un rendez-vous."""

    def post(self, name, booking, version=None, **data):
        """POST sur l'action `name` du rendez-vous, avec sa version actuelle sauf indication contraire."""
        payload = {"version": booking.version if version is None else version}
        payload.update(data)
        return self.client.post(self.url(name, booking.pk), payload)

    def detail_url(self, booking):
        return self.url("staff:booking_detail", booking.pk)

    def assertRefused(self, response, status=403):
        self.assertEqual(response.status_code, status)

    def snapshot(self, booking):
        """Photographie des champs d'un rendez-vous, pour vérifier que RIEN n'a changé."""
        booking = Booking.objects.get(pk=booking.pk)
        return {
            "version": booking.version,
            "status": booking.status,
            "teacher": booking.teacher_id,
            "starts_at": booking.starts_at,
            "ends_at": booking.ends_at,
            "name": booking.student_name,
            "instrument": booking.instrument,
            "class_name": booking.class_name,
            "email": booking.email,
            "phone": booking.phone,
            "events": booking.events.count(),
            "emails": booking.emails.count(),
            "links": booking.links.filter(revoked_at__isnull=True).count(),
        }

    def assertUnchanged(self, booking, before):
        self.assertEqual(self.snapshot(booking), before)
