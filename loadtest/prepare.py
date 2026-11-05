#!/usr/bin/env python3
"""Prépare une base de RECETTE pour le test de charge (jamais en production).

    RESCO_ENV=recette RESCO_DB_NAME=resco_load python loadtest/prepare.py --slots slots.json

- ajoute des plages d'ouverture du lundi au vendredi (9 h – 12 h) à chaque professeur, pour disposer de
  beaucoup de créneaux libres ;
- crée 20 comptes d'agents « loadagentNN@demo.invalid » (un compte par agent simulé : le code à usage unique
  refuse qu'un même compte l'utilise deux fois dans la même tranche de 30 s) ;
- écrit dans le fichier indiqué (droits 0600) la liste des créneaux libres des 60 prochains jours, et le mot de passe
  et le secret de double authentification des comptes de charge, que loadtest/run.py y relit.

Mot de passe et secret, comme pour seed_demo :
- en développement et pendant les tests (RESCO_ENV=dev ou test) : les valeurs FIXES de seed_demo ;
- ailleurs (recette, souvent publiée sur Internet) : tirés au hasard à CHAQUE préparation, pour les 20 comptes (les
  valeurs d'une préparation précédente ne servent plus). Ils ne sont écrits que dans le fichier --slots. Et la
  préparation refuse une base qui contient des rendez-vous de vraies familles (adresse qui ne finit pas par
  « .invalid ») : les comptes de charge y verraient leurs réservations. Rien n'est alors modifié, sauf les comptes de
  démonstration restés avec les valeurs fixes, bloqués par sécurité (comme le fait seed_demo).
Après les essais : manage.py seed_demo --retirer-comptes supprime ces comptes (docs/exploitation/performance.md).
Il faut d'abord : manage.py migrate && manage.py seed_demo
"""

import argparse
import datetime as dt
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "resco.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from core import timeutils  # noqa: E402
from core.management.commands import seed_demo  # noqa: E402
from core.models import Booking, StaffUser, Teacher, WeeklyAvailability  # noqa: E402
from core.services import availability  # noqa: E402

AGENT_COUNT = 20


class Refused(Exception):
    """Préparation refusée : le message dit pourquoi et quoi faire."""


def agent_email(number):
    return f"loadagent{number:02d}@demo.invalid"


def credentials():
    """(mot de passe, secret) des comptes de charge : fixes en développement, tirés au hasard ailleurs."""
    if settings.RESCO_ENV in seed_demo.FIXED_CREDENTIALS_ENVS:
        return seed_demo.DEMO_PASSWORD, seed_demo.DEMO_TOTP_SECRET
    return seed_demo.random_password(), seed_demo.random_totp_secret()


def refuse_real_data():
    """Hors développement : refus si la base contient des rendez-vous de vraies familles (même règle que seed_demo)."""
    if settings.RESCO_ENV in seed_demo.FIXED_CREDENTIALS_ENVS:
        return
    real = Booking.objects.exclude(email__iendswith=seed_demo.DEMO_EMAIL_SUFFIX).count()
    if not real:
        return
    command = seed_demo.Command()
    blocked = command._block_public_accounts()
    raise Refused(
        f"Cette base contient {real} rendez-vous de vraies familles (copie de la production ?) : les comptes du test "
        "de charge y verraient leurs réservations. La préparation n'a rien ajouté. Préparez une base de recette vide "
        "(installation sans copie des données), lancez-y manage.py seed_demo, puis relancez cette préparation."
        + command._blocked_note(blocked)
    )


def write_private(path, data):
    """Écrit le fichier --slots lisible par son seul propriétaire : il contient un mot de passe et un secret."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        os.fchmod(handle.fileno(), 0o600)
        json.dump(data, handle)


def prepare(slots_path):
    """Prépare la base et écrit le fichier --slots ; renvoie le nombre de créneaux libres écrits."""
    if settings.RESCO_ENV == "production":
        raise Refused("Interdit en production.")
    teachers = list(Teacher.objects.all())
    if not teachers:
        raise Refused("Aucun professeur : lancez d'abord manage.py seed_demo.")
    refuse_real_data()
    password, totp_secret = credentials()
    fixed = settings.RESCO_ENV in seed_demo.FIXED_CREDENTIALS_ENVS
    with transaction.atomic():
        for teacher in teachers:
            for weekday in range(5):
                WeeklyAvailability.objects.get_or_create(
                    teacher=teacher, weekday=weekday, start_time=dt.time(9, 0), end_time=dt.time(12, 0)
                )
        for number in range(AGENT_COUNT):
            user, created = StaffUser.objects.get_or_create(
                email=agent_email(number),
                defaults={
                    "full_name": f"Agent de charge {number:02d}",
                    "role": StaffUser.Role.MANAGER,
                    "contacts_scope": StaffUser.ContactsScope.NONE,
                },
            )
            # En développement, un compte qui a déjà les valeurs fixes les garde ; ailleurs, chaque préparation en
            # donne de nouvelles, écrites dans le fichier --slots.
            if created or not fixed or user.totp_secret != totp_secret or not user.check_password(password):
                user.set_password(password)
                user.totp_secret = totp_secret
                user.totp_confirmed_at = timezone.now()
                user.totp_last_step = 0
                user.save()
    today = timeutils.local_today()
    slots = []
    for teacher in teachers:
        for day, free in availability.free_slots_by_day(teacher, today, today + dt.timedelta(days=60)).items():
            slots.extend({"teacher": teacher.pk, "iso": s.iso, "day": day.isoformat()} for s in free)
    write_private(
        slots_path,
        {
            "creneaux": slots,
            "agents": {
                "emails": [agent_email(number) for number in range(AGENT_COUNT)],
                "mot_de_passe": password,
                "secret_totp": totp_secret,
            },
        },
    )
    return len(slots)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slots", required=True)
    args = ap.parse_args()
    try:
        count = prepare(args.slots)
    except Refused as error:
        sys.exit(str(error))
    print(f"{count} créneaux libres écrits dans {args.slots} ; {AGENT_COUNT} comptes d'agents prêts.")
    if settings.RESCO_ENV not in seed_demo.FIXED_CREDENTIALS_ENVS:
        print(
            f"Le mot de passe et le secret des comptes de charge sont dans {args.slots} (lisible par vous seul). "
            "Supprimez ce fichier et ces comptes après les essais : manage.py seed_demo --retirer-comptes "
            "(sur le serveur : sudo resco-manage seed_demo --retirer-comptes)"
        )


if __name__ == "__main__":
    main()
