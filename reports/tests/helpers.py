"""Outils communs aux tests du module « rapports ».

Jeu de données de référence (dates fixes, toutes dans le passé), construit à la main pour que chaque
chiffre attendu puisse être vérifié à la main :

Alice Martin (mardi 14 h à 17 h, créneaux de 30 minutes)
  mar. 03/03/2026 14:00 honoré   Violon  Cycle 1
  mar. 03/03/2026 14:30 absent   Violon  Cycle 1
  mar. 03/03/2026 15:00 confirmé Piano   Cycle 2   -> passé : « à renseigner »
  mar. 03/03/2026 15:30 annulé (par la famille) Piano
  mar. 10/03/2026 14:00 honoré   Piano   (sans classe)
  sam. 28/03/2026 23:30 honoré   Violon  Cycle 1   (23 h 30 à Paris)
  dim. 29/03/2026 00:30 absent   Violon             (0 h 30 à Paris = 23 h 30 UTC la veille)
  mar. 31/03/2026 23:30 honoré   Violon             (mars à Paris)
  mer. 01/04/2026 00:30 honoré   Violon             (avril à Paris, mars en UTC)
Bruno Petit (mercredi 10 h à 12 h)
  mer. 04/03/2026 10:00 honoré   Flûte   Cycle 1
  mer. 04/03/2026 10:30 annulé (par un agent) Flûte
  mer. 11/03/2026 10:00 absent   Flûte   Cycle 2

Chiffres attendus du 01/03/2026 au 30/04/2026, tous professeurs, hors annulés :
  10 rendez-vous = 6 honorés + 3 absents + 1 à renseigner ; 5,00 h ; taux de présence 6 / 9 = 66,7 %
  Alice 8 (5 honorés, 2 absents, 1 à renseigner) ; Bruno 2 (1 honoré, 1 absent)
  Annulations : 12 rendez-vous pris, 2 annulés (16,7 %), 1 par la famille et 1 par un agent
"""

import csv
import datetime as dt
import io
import itertools
from urllib.parse import urlencode

from django.test import Client, TestCase
from django.urls import reverse

from core import timeutils
from core.models import Booking, BookingEvent, StaffUser
from core.tests.factories import make_booking, make_teacher, make_user

Role = StaffUser.Role
Status = Booking.Status

_counter = itertools.count(1)

# Période du jeu de données de référence.
FIRST = "2026-03-01"
LAST = "2026-04-30"
PERIOD = {"du": FIRST, "au": LAST}

# Marqueurs de données personnelles : aucun de ces textes ne doit apparaître dans un rapport.
PERSONAL_MARKERS = ["@contact.example", "0699", "Nomsecret", "Prenomsecret", "famille@example.invalid"]


def at(day, hhmm):
    """Instant à l'heure de Paris : at("2026-03-03", "14:30")."""
    return timeutils.aware(dt.date.fromisoformat(day), dt.time.fromisoformat(hhmm))


def book(teacher, day, hhmm, status=Status.ATTENDED, minutes=30, **extra):
    """Rendez-vous avec des coordonnées uniques et reconnaissables (voir PERSONAL_MARKERS)."""
    n = next(_counter)
    values = dict(
        status=status,
        student_last_name=f"Nomsecret{n}",
        student_first_name=f"Prenomsecret{n}",
        email=f"eleve{n}@contact.example",
        phone=f"0699{n:06d}",
        instrument="Violon",
    )
    values.update(extra)
    return make_booking(teacher, at(day, hhmm), minutes=minutes, **values)


def cancel_event(booking, actor_type):
    """Trace l'annulation dans l'historique, comme le fait core.services.booking.cancel_booking."""
    return BookingEvent.objects.create(booking=booking, actor_type=actor_type, action=BookingEvent.Action.CANCELLED)


def login(client, user):
    """Session d'agent connecté avec double authentification validée (comme après la vraie connexion)."""
    client.force_login(user)
    session = client.session
    session["mfa_verified"] = True
    # Heure de la connexion, posée par accounts.authentication.complete_login : c'est aussi la preuve d'une double
    # authentification récente (accounts/recent_proof.py), exigée par certaines opérations dans les 5 minutes.
    session["staff_login_at"] = int(timeutils.now().timestamp())
    session.save()
    return client


def url(name, *args, **query):
    address = reverse(f"reports:{name}", args=args or None)
    if query:
        address += "?" + urlencode(query, doseq=True)
    return address


def assert_no_personal_data(case, text):
    for marker in PERSONAL_MARKERS:
        case.assertNotIn(marker, text, f"donnée personnelle « {marker} » trouvée dans un rapport")


class ReportsTestCase(TestCase):
    """Deux professeurs, le jeu de données de référence et un administrateur connecté."""

    def setUp(self):
        self.alice = make_teacher("Alice Martin", windows=((1, "14:00", "17:00"),))
        self.bruno = make_teacher("Bruno Petit", windows=((2, "10:00", "12:00"),))
        self.make_reference_data()
        self.admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, self.admin)

    def make_reference_data(self):
        alice, bruno = self.alice, self.bruno
        book(alice, "2026-03-03", "14:00", instrument="Violon", class_name="Cycle 1")
        book(alice, "2026-03-03", "14:30", Status.ABSENT, instrument="Violon", class_name="Cycle 1")
        book(alice, "2026-03-03", "15:00", Status.CONFIRMED, instrument="Piano", class_name="Cycle 2")
        cancelled = book(alice, "2026-03-03", "15:30", Status.CANCELLED, instrument="Piano")
        cancel_event(cancelled, BookingEvent.ActorType.FAMILY)
        book(alice, "2026-03-10", "14:00", instrument="Piano")
        book(alice, "2026-03-28", "23:30", instrument="Violon", class_name="Cycle 1")
        book(alice, "2026-03-29", "00:30", Status.ABSENT, instrument="Violon")
        book(alice, "2026-03-31", "23:30", instrument="Violon")
        book(alice, "2026-04-01", "00:30", instrument="Violon")
        book(bruno, "2026-03-04", "10:00", instrument="Flûte", class_name="Cycle 1")
        cancelled = book(bruno, "2026-03-04", "10:30", Status.CANCELLED, instrument="Flûte")
        cancel_event(cancelled, BookingEvent.ActorType.STAFF)
        book(bruno, "2026-03-11", "10:00", Status.ABSENT, instrument="Flûte", class_name="Cycle 2")

    # --- Aides --------------------------------------------------------------------

    def get(self, name, *args, client=None, **query):
        return (client or self.client).get(url(name, *args, **query))

    def report(self, slug, client=None, **query):
        params = {**PERIOD, **query}
        return self.get("report", slug, client=client, **params)

    def report_csv(self, slug, client=None, **query):
        params = {**PERIOD, **query}
        return self.get("report_csv", slug, client=client, **params)

    def table_of(self, response, index=0):
        """Tableau du contexte de la réponse, sous forme de {intitulé de la ligne: {clé: valeur}}."""
        table = response.context["result"].tables[index]
        return {row["label"]: row for row in table.rows}, table

    def restricted_manager(self, *teachers, role=Role.MANAGER):
        """Agent dont le périmètre est limité aux professeurs donnés."""
        user = make_user(role, all_teachers=False)
        user.perimeter.set(teachers)
        return user

    def second_client(self, user):
        return login(Client(), user)


def csv_lines(response):
    """Lignes du CSV d'une réponse : [[cellules]]. Vérifie au passage le BOM et le séparateur point-virgule."""
    raw = response.content
    assert raw.startswith(b"\xef\xbb\xbf"), "le CSV doit commencer par un BOM UTF-8"
    text = raw.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text), delimiter=";"))
