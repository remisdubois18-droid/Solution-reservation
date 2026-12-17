"""Fabriques de données pour les tests (aucune dépendance externe)."""

import datetime as dt
import itertools

from core import timeutils
from core.models import Booking, Profile, StaffUser, Teacher, WeeklyAvailability

_counter = itertools.count(1)


def make_teacher(name=None, duration=30, windows=((1, "14:00", "17:00"),), **extra):
    """Crée un professeur avec ses horaires hebdomadaires (jour, début, fin)."""
    n = next(_counter)
    values = {"notification_email": f"prof{n}@example.invalid", **extra}
    teacher = Teacher.objects.create(display_name=name or f"Professeur {n}", default_duration=duration, **values)
    for weekday, start, end in windows:
        WeeklyAvailability.objects.create(
            teacher=teacher,
            weekday=weekday,
            start_time=dt.time.fromisoformat(start),
            end_time=dt.time.fromisoformat(end),
        )
    return teacher


def make_user(role=StaffUser.Role.READER, teacher=None, contacts="none", all_teachers=True, **extra):
    n = next(_counter)
    user = StaffUser.objects.create_user(
        email=f"agent{n}@example.invalid",
        password="Mot-de-passe-de-test-1",
        full_name=f"Agent {n}",
        role=role,
        teacher=teacher,
        contacts_scope=contacts,
        all_teachers=all_teachers,
        **extra,
    )
    return user


def profile_pk(role, contacts="none"):
    """Identifiant du profil qui donne exactement les droits d'un ancien couple (rôle, coordonnées) (version 1.2.0)."""
    return Profile.for_legacy(role, contacts).pk


def with_profile(data):
    """Données d'un formulaire de compte écrites avec l'ancien « rôle » (et « coordonnées ») : version 1.2.0, le
    formulaire attend un profil. Remplace ces deux champs par le profil qui donne les mêmes droits."""
    data = dict(data)
    if "role" in data:
        role = data.pop("role")
        contacts = data.pop("contacts_scope", "none")
        data["profile"] = profile_pk(role, contacts) if role else ""
    return data


def next_weekday(weekday, hour=14, minute=0, weeks_ahead=1):
    """Prochain `weekday` (0 = lundi) à hour:minute, heure de Paris, au moins `weeks_ahead` semaine(s) plus tard."""
    today = timeutils.local_today()
    day = today + dt.timedelta(days=(weekday - today.weekday()) % 7) + dt.timedelta(weeks=weeks_ahead)
    return timeutils.aware(day, dt.time(hour, minute))


def make_booking(teacher, starts_at, minutes=30, **extra):
    values = dict(
        student_last_name="Martin",
        student_first_name="Léa",
        instrument="Violon",
        email="famille@example.invalid",
    )
    values.update(extra)
    return Booking.objects.create(teacher=teacher, starts_at=starts_at, ends_at=starts_at + dt.timedelta(minutes=minutes), **values)
