"""Données de démonstration pour la recette et le développement (JAMAIS en production).

Usage : python manage.py seed_demo [--reset]

Crée 3 professeurs fictifs avec leurs horaires, des listes d'instruments et de classes, quelques
rendez-vous fictifs et un compte par rôle (mot de passe de démonstration, double authentification
déjà activée avec un secret connu) pour pouvoir tester les écrans sans rien configurer.
"""

import datetime as dt

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import timeutils
from core.models import (
    Booking,
    Instrument,
    SchoolClass,
    SiteSettings,
    StaffUser,
    Teacher,
    WeeklyAvailability,
)
from core.services import availability
from core.services.booking import StudentInput, create_booking

DEMO_PASSWORD = "Demonstration-2026!"
# Secret TOTP connu, réservé à la démonstration (à saisir dans une application d'authentification).
DEMO_TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

TEACHERS = [
    ("Alice Martin", "Accompagnement piano", 30, "#76546e", [(1, "14:00", "17:00"), (3, "09:00", "12:00")]),
    ("Hugo Bernard", "Accompagnement instrumental", 45, "#43796b", [(2, "14:00", "17:30"), (4, "10:00", "12:15")]),
    ("Claire Dubois", "Accompagnement vocal", 30, "#47759a", [(0, "10:00", "12:00"), (3, "14:00", "16:00")]),
]
ACCOUNTS = [
    ("admin@demo.invalid", "Administration Démo", StaffUser.Role.ADMIN, None, "all"),
    ("gestion@demo.invalid", "Gestion Démo", StaffUser.Role.MANAGER, None, "all"),
    ("lecture@demo.invalid", "Lecture Démo", StaffUser.Role.READER, None, "none"),
    ("alice@demo.invalid", "Alice Martin", StaffUser.Role.PROFESSOR, "Alice Martin", "own"),
    ("hugo@demo.invalid", "Hugo Bernard", StaffUser.Role.PROFESSOR, "Hugo Bernard", "own"),
]


class Command(BaseCommand):
    help = "Crée des données fictives de démonstration (interdit en production)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Supprime d'abord toutes les données.")

    def handle(self, *args, **options):
        if settings.RESCO_ENV == "production":
            raise CommandError("Cette commande est interdite en production.")
        if options["reset"]:
            Booking.objects.all().delete()
            StaffUser.objects.all().delete()
            Teacher.objects.all().delete()
        site = SiteSettings.load()
        site.contact_email = "contact@conservatoire.example"
        site.contact_phone = "04 70 00 00 00"
        site.save()
        for position, name in enumerate(["Violon", "Piano", "Flûte", "Clarinette", "Chant", "Violoncelle"]):
            Instrument.objects.get_or_create(name=name, defaults={"position": position})
        for position, name in enumerate(["Cycle 1", "Cycle 2", "Cycle 3", "Adulte"]):
            SchoolClass.objects.get_or_create(name=name, defaults={"position": position})
        teachers = {}
        for position, (name, discipline, duration, color, windows) in enumerate(TEACHERS):
            teacher, created = Teacher.objects.get_or_create(
                display_name=name,
                defaults={
                    "discipline": discipline,
                    "default_duration": duration,
                    "color": color,
                    "position": position,
                    "notification_email": f"{name.split()[0].lower()}@demo.invalid",
                },
            )
            teachers[name] = teacher
            if created:
                for weekday, start, end in windows:
                    WeeklyAvailability.objects.create(
                        teacher=teacher,
                        weekday=weekday,
                        start_time=dt.time.fromisoformat(start),
                        end_time=dt.time.fromisoformat(end),
                    )
        for email, full_name, role, teacher_name, contacts in ACCOUNTS:
            user, created = StaffUser.objects.get_or_create(
                email=email,
                defaults={
                    "full_name": full_name,
                    "role": role,
                    "teacher": teachers.get(teacher_name),
                    "contacts_scope": contacts,
                },
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.totp_secret = DEMO_TOTP_SECRET
                user.totp_confirmed_at = timezone.now()
                user.save()
        self._demo_bookings(teachers)
        self.stdout.write(self.style.SUCCESS("Données de démonstration prêtes."))
        emails = ", ".join(account[0] for account in ACCOUNTS)
        self.stdout.write(f"Comptes : {emails}")
        self.stdout.write(f"Mot de passe : {DEMO_PASSWORD}   Secret TOTP : {DEMO_TOTP_SECRET}")

    def _demo_bookings(self, teachers):
        if Booking.objects.exists():
            return
        students = [
            ("Laurent", "Emma", "Violon", "Cycle 1"),
            ("Petit", "Noah", "Clarinette", "Cycle 2"),
            ("Robert", "Lucas", "Flûte", "Cycle 1"),
            ("Morel", "Lila", "Chant", "Cycle 2"),
            ("Garcia", "Jules", "Violoncelle", "Cycle 3"),
        ]
        today = timeutils.local_today()
        index = 0
        for teacher in teachers.values():
            first_day = today + dt.timedelta(days=1)
            for offset in range(0, 14):
                day = first_day + dt.timedelta(days=offset)
                slots = availability.free_slots(teacher, day)
                if slots and index < len(students) * 3:
                    last, first, instrument, class_name = students[index % len(students)]
                    email = f"{first.lower()}.{last.lower()}@famille.invalid"
                    create_booking(
                        teacher_id=teacher.pk,
                        starts_at=slots[0].starts_at,
                        student=StudentInput(last, first, email, instrument, class_name),
                    )
                    index += 1
