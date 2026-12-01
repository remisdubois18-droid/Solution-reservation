"""Données de démonstration pour la recette et le développement (JAMAIS en production).

Usage : python manage.py seed_demo [--reset]
        python manage.py seed_demo --retirer-comptes

Crée 4 professeurs fictifs avec leurs horaires, la liste de départ des instruments (core/instruments.py), quelques
rendez-vous fictifs et un compte par rôle (double authentification déjà activée) pour pouvoir tester les
écrans sans rien configurer. Le quatrième reprend l'exemple du propriétaire pour les durées différentes selon les
heures (version 0.7.0-rc2) : rendez-vous de 30 minutes en général, mais le mardi de 9:00 à 12:00 des créneaux de
15 minutes, puis de 14:00 à 16:00 des créneaux d'une heure.

Mot de passe et secret de double authentification des comptes de démonstration :
- en développement et pendant les tests (RESCO_ENV=dev ou test) : valeurs FIXES, connues de tous
  (DEMO_PASSWORD, DEMO_TOTP_SECRET), dont dépendent les tests de bout en bout et le poste du développeur ;
- ailleurs (recette, souvent publiée sur Internet) : valeurs TIRÉES AU HASARD à la création des comptes et
  affichées une seule fois. Des comptes de démonstration créés avant cette règle avec les valeurs fixes reçoivent
  de nouvelles valeurs (sinon la recette garderait une porte d'entrée connue de tous). Et la commande refuse une
  base qui contient des rendez-vous réels (copie de la production) : les comptes de démonstration y verraient les
  coordonnées des familles (constat securite-exploitation#1 de l'audit 0.3.4).

Quand elle refuse d'agir (base avec de vraies familles, ou production), la commande bloque quand même les comptes de
démonstration restés avec les valeurs fixes (mot de passe inutilisable, secret effacé) : c'est sans risque pour les
données et ferme la porte d'entrée connue de tous (relecture 1 du constat ci-dessus). Le message donne la commande
pour les supprimer.

--retirer-comptes supprime les comptes de démonstration (adresse en @demo.invalid, comptes du test de charge
compris), dans tous les environnements : c'est le dernier geste après des essais sur une recette.
"""

import base64
import datetime as dt
import secrets
import unicodedata

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core import timeutils
from core.instruments import add_default_instruments
from core.models import (
    Booking,
    Instrument,
    PersonalSlot,
    SiteSettings,
    StaffUser,
    Teacher,
    WeeklyAvailability,
)
from core.services import availability
from core.services.booking import StudentInput, create_booking

# Valeurs FIXES, réservées au développement et aux tests (importées aussi par loadtest/prepare.py) : jamais utilisées
# en recette (voir l'en-tête).
DEMO_PASSWORD = "Demonstration-2026!"
# Secret TOTP connu, réservé à la démonstration (à saisir dans une application d'authentification).
DEMO_TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
# Environnements où les valeurs fixes sont permises : le poste du développeur et les tests automatiques.
FIXED_CREDENTIALS_ENVS = {"dev", "test"}
# Domaine réservé (RFC 2606) : une adresse en « .invalid » ne peut appartenir à personne. Les rendez-vous de la
# démonstration (@famille.invalid) et du test de charge (@example.invalid) en ont une ; une autre adresse est celle
# d'une vraie famille.
DEMO_EMAIL_SUFFIX = ".invalid"
DEMO_ACCOUNT_DOMAIN = "@demo.invalid"


def demo_address(name):
    """Adresse de notification fictive d'un professeur : prénom sans accent (« Inès Lambert » : ines@demo.invalid).

    Un vrai serveur d'e-mails refuse un accent avant l'arobase : la démonstration ne doit pas en montrer."""
    first = unicodedata.normalize("NFKD", name.split()[0].lower()).encode("ascii", "ignore").decode("ascii")
    return f"{first}{DEMO_ACCOUNT_DOMAIN}"


# Horaires habituels : (jour, début, fin), ou (jour, début, fin, durée d'un rendez-vous en minutes) quand ils ont leur
# propre durée (sinon, celle du professeur).
TEACHERS = [
    ("Alice Martin", "Accompagnement piano", 30, "#76546e", [(1, "14:00", "17:00"), (3, "09:00", "12:00")]),
    ("Hugo Bernard", "Accompagnement instrumental", 45, "#43796b", [(2, "14:00", "17:30"), (4, "10:00", "12:15")]),
    ("Claire Dubois", "Accompagnement vocal", 30, "#47759a", [(0, "10:00", "12:00"), (3, "14:00", "16:00")]),
    (
        "Inès Lambert",
        "Formation musicale",
        30,
        "#7a5520",
        [(1, "09:00", "12:00", 15), (1, "14:00", "16:00", 60), (4, "14:00", "16:00")],
    ),
]
ACCOUNTS = [
    ("admin@demo.invalid", "Administration Démo", StaffUser.Role.ADMIN, None, "all"),
    ("gestion@demo.invalid", "Gestion Démo", StaffUser.Role.MANAGER, None, "all"),
    ("lecture@demo.invalid", "Lecture Démo", StaffUser.Role.READER, None, "none"),
    ("alice@demo.invalid", "Alice Martin", StaffUser.Role.PROFESSOR, "Alice Martin", "own"),
    ("hugo@demo.invalid", "Hugo Bernard", StaffUser.Role.PROFESSOR, "Hugo Bernard", "own"),
]


def random_password():
    """Mot de passe aléatoire (environ 144 bits), lisible et sans caractère ambigu à recopier."""
    return "Demo-" + secrets.token_urlsafe(18)


def random_totp_secret():
    """Secret de double authentification aléatoire : 20 octets en base 32 (32 caractères), comme à l'activation."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


class Command(BaseCommand):
    help = "Crée des données fictives de démonstration (interdit en production)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Supprime d'abord toutes les données.")
        parser.add_argument(
            "--retirer-comptes",
            action="store_true",
            dest="remove_accounts",
            help="Supprime les comptes de démonstration (adresses en @demo.invalid), puis s'arrête.",
        )

    def handle(self, *args, **options):
        if options["remove_accounts"]:
            if options["reset"]:
                raise CommandError("--retirer-comptes ne se combine pas avec --reset.")
            self._remove_accounts()
            return
        if settings.RESCO_ENV == "production":
            blocked = self._block_public_accounts()
            raise CommandError("Cette commande est interdite en production." + self._blocked_note(blocked))
        fixed = settings.RESCO_ENV in FIXED_CREDENTIALS_ENVS
        if not fixed:
            self._refuse_real_data()
        if options["reset"]:
            Booking.objects.all().delete()
            StaffUser.objects.all().delete()
            Teacher.objects.all().delete()
        site = SiteSettings.load()
        site.contact_email = "contact@conservatoire.example"
        site.contact_phone = "04 70 00 00 00"
        site.save()
        # Même liste qu'une vraie installation (inscrite par la migration ; ajoutée ici si la base l'a perdue).
        add_default_instruments(Instrument)
        teachers = {}
        for position, (name, discipline, duration, color, windows) in enumerate(TEACHERS):
            teacher, created = Teacher.objects.get_or_create(
                display_name=name,
                defaults={
                    "discipline": discipline,
                    "default_duration": duration,
                    "color": color,
                    "position": position,
                    "notification_email": demo_address(name),
                },
            )
            teachers[name] = teacher
            if created:
                for weekday, start, end, *own_duration in windows:
                    WeeklyAvailability.objects.create(
                        teacher=teacher,
                        weekday=weekday,
                        start_time=dt.time.fromisoformat(start),
                        end_time=dt.time.fromisoformat(end),
                        duration=own_duration[0] if own_duration else None,
                    )
        if fixed:
            password, totp_secret = DEMO_PASSWORD, DEMO_TOTP_SECRET
        else:
            password, totp_secret = random_password(), random_totp_secret()
        changed = []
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
            # Hors développement, un compte resté avec les valeurs fixes (créé par une version précédente) en reçoit
            # de nouvelles : sinon la porte d'entrée connue de tous resterait ouverte. Un compte bloqué lors d'un refus
            # (voir _block_public_accounts) en reçoit aussi, une fois la base de recette vidée.
            blocked = not user.has_usable_password()
            if created or blocked or (not fixed and self._has_public_credentials(user)):
                user.set_password(password)
                user.totp_secret = totp_secret
                user.totp_confirmed_at = timezone.now()
                user.save()
                changed.append(email)
        self._demo_bookings(teachers)
        self._demo_personal_slots(teachers)
        self.stdout.write(self.style.SUCCESS("Données de démonstration prêtes."))
        emails = ", ".join(account[0] for account in ACCOUNTS)
        self.stdout.write(f"Comptes : {emails}")
        if fixed:
            self.stdout.write(f"Mot de passe : {DEMO_PASSWORD}   Secret TOTP : {DEMO_TOTP_SECRET}")
        elif changed:
            self.stdout.write(f"Comptes qui reçoivent ces valeurs : {', '.join(changed)}")
            self.stdout.write(f"Mot de passe : {password}   Secret TOTP : {totp_secret}")
            self.stdout.write(
                "Notez-les maintenant : ils ne seront plus affichés. Après les essais, supprimez ces comptes : "
                "manage.py seed_demo --retirer-comptes (sur le serveur : sudo resco-manage seed_demo --retirer-comptes)"
            )
        else:
            self.stdout.write(
                "Comptes déjà présents : leur mot de passe n'a pas changé. Pour en obtenir un nouveau : "
                "manage.py seed_demo --retirer-comptes, puis manage.py seed_demo (sur le serveur : sudo resco-manage "
                "seed_demo --retirer-comptes, puis sudo resco-manage seed_demo)."
            )

    def _refuse_real_data(self):
        """Hors développement : refus si la base contient des rendez-vous de vraies familles.

        Avant de refuser, les comptes de démonstration restés avec les valeurs fixes (recette préparée par une version
        précédente, puis remplie d'une copie de la production) sont bloqués : sinon l'administrateur de démonstration
        ouvrirait les coordonnées des familles avec un mot de passe connu de tous.
        """
        real = Booking.objects.exclude(email__iendswith=DEMO_EMAIL_SUFFIX).count()
        if not real:
            return
        blocked = self._block_public_accounts()
        message = (
            f"Cette base contient {real} rendez-vous de vraies familles (copie de la production ?) : les comptes "
            "de démonstration y verraient leurs coordonnées. Les données de démonstration n'ont pas été ajoutées."
        )
        if not blocked:
            message += " Rien n'a été modifié."
        message += (
            " Pour des essais avec les comptes de démonstration, préparez une base de recette vide (installation "
            "sans copie des données), puis relancez cette commande."
        )
        raise CommandError(message + self._blocked_note(blocked))

    @staticmethod
    def _has_public_credentials(user):
        return user.totp_secret == DEMO_TOTP_SECRET or user.check_password(DEMO_PASSWORD)

    def _block_public_accounts(self):
        """Bloque les comptes de démonstration qui ont encore le mot de passe ou le secret connus de tous.

        Mot de passe rendu inutilisable (ce qui ferme aussi leurs sessions ouvertes) et secret de double
        authentification effacé. Les autres comptes, et toutes les données, restent tels quels. Renvoie les adresses
        des comptes bloqués.
        """
        blocked = []
        with transaction.atomic():
            for user in StaffUser.objects.select_for_update().filter(email__iendswith=DEMO_ACCOUNT_DOMAIN):
                if self._has_public_credentials(user):
                    user.set_unusable_password()
                    user.totp_secret = ""
                    user.totp_confirmed_at = None
                    user.save()
                    blocked.append(user.email)
        return sorted(blocked)

    @staticmethod
    def _blocked_note(blocked):
        """Phrase ajoutée au message de refus : comptes bloqués et commande pour supprimer les comptes de démo."""
        note = ""
        if blocked:
            note += (
                " Par sécurité, ces comptes de démonstration avaient encore le mot de passe connu de tous : ils sont "
                f"maintenant bloqués (connexion impossible) : {', '.join(blocked)}."
            )
        if StaffUser.objects.filter(email__iendswith=DEMO_ACCOUNT_DOMAIN).exists():
            note += (
                " Supprimez les comptes de démonstration de cette base avec la commande "
                "« manage.py seed_demo --retirer-comptes » (sur le serveur : sudo resco-manage seed_demo "
                "--retirer-comptes)."
            )
        return note

    def _remove_accounts(self):
        with transaction.atomic():
            accounts = StaffUser.objects.filter(email__iendswith=DEMO_ACCOUNT_DOMAIN)
            emails = sorted(accounts.values_list("email", flat=True))
            accounts.delete()
        if emails:
            message = f"{len(emails)} compte(s) de démonstration supprimé(s) : {', '.join(emails)}"
            self.stdout.write(self.style.SUCCESS(message))
        else:
            self.stdout.write("Aucun compte de démonstration à supprimer.")

    def _demo_personal_slots(self, teachers):
        """Deux créneaux personnels d'exemple (vus des agents seulement) : une réunion qui bloque les réservations et
        une simple note, sur les prochains jours où le premier professeur a des créneaux libres."""
        if PersonalSlot.objects.exists() or not teachers:
            return
        teacher = next(iter(teachers.values()))
        today = timeutils.local_today()
        examples = [("Réunion pédagogique", "", True), ("Prévoir la salle 12", "Pupitres et métronome.", False)]
        for offset in range(1, 21):
            if not examples:
                break
            slots = availability.free_slots(teacher, today + dt.timedelta(days=offset))
            if len(slots) < 3:
                continue
            title, note, blocks = examples.pop(0)
            start = slots[1].starts_at
            PersonalSlot.objects.create(
                teacher=teacher, starts_at=start, ends_at=start + dt.timedelta(hours=1), title=title, note=note,
                blocks_bookings=blocks,
            )

    def _demo_bookings(self, teachers):
        if Booking.objects.exists():
            return
        students = [
            ("Laurent", "Emma", "Violon"),
            ("Petit", "Noah", "Clarinette"),
            ("Robert", "Lucas", "Flûte traversière"),
            ("Morel", "Lila", "Chant"),
            ("Garcia", "Jules", "Piano"),
        ]
        today = timeutils.local_today()
        index = 0
        for teacher in teachers.values():
            first_day = today + dt.timedelta(days=1)
            for offset in range(0, 14):
                day = first_day + dt.timedelta(days=offset)
                slots = availability.free_slots(teacher, day)
                if slots and index < len(students) * 3:
                    last, first, instrument = students[index % len(students)]
                    email = f"{first.lower()}.{last.lower()}@famille.invalid"
                    create_booking(
                        teacher_id=teacher.pk,
                        starts_at=slots[0].starts_at,
                        student=StudentInput(last, first, email, instrument),
                    )
                    index += 1
