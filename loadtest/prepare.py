#!/usr/bin/env python3
"""Prépare une base de RECETTE pour le test de charge (jamais en production).

    RESCO_ENV=dev RESCO_DB_NAME=resco_load python loadtest/prepare.py --slots slots.json

- ajoute des plages d'ouverture du lundi au vendredi (9 h – 12 h) à chaque professeur, pour disposer de
  beaucoup de créneaux libres ;
- crée 20 comptes d'agents « loadagentNN@demo.invalid » (un compte par agent simulé : le code à usage unique
  refuse qu'un même compte l'utilise deux fois dans la même tranche de 30 s) ;
- écrit la liste des créneaux libres des 60 prochains jours dans le fichier indiqué.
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
from django.utils import timezone  # noqa: E402

from core import timeutils  # noqa: E402
from core.management.commands.seed_demo import DEMO_PASSWORD, DEMO_TOTP_SECRET  # noqa: E402
from core.models import StaffUser, Teacher, WeeklyAvailability  # noqa: E402
from core.services import availability  # noqa: E402


def main():
    if settings.RESCO_ENV == "production":
        sys.exit("Interdit en production.")
    ap = argparse.ArgumentParser()
    ap.add_argument("--slots", required=True)
    args = ap.parse_args()
    teachers = list(Teacher.objects.all())
    if not teachers:
        sys.exit("Aucun professeur : lancez d'abord manage.py seed_demo.")
    for teacher in teachers:
        for weekday in range(5):
            WeeklyAvailability.objects.get_or_create(
                teacher=teacher, weekday=weekday, start_time=dt.time(9, 0), end_time=dt.time(12, 0)
            )
    for n in range(20):
        email = f"loadagent{n:02d}@demo.invalid"
        if not StaffUser.objects.filter(email=email).exists():
            user = StaffUser(
                email=email,
                full_name=f"Agent de charge {n:02d}",
                role=StaffUser.Role.MANAGER,
                contacts_scope=StaffUser.ContactsScope.NONE,
                totp_secret=DEMO_TOTP_SECRET,
                totp_confirmed_at=timezone.now(),
            )
            user.set_password(DEMO_PASSWORD)
            user.save()
    today = timeutils.local_today()
    out = []
    for teacher in teachers:
        for day, slots in availability.free_slots_by_day(teacher, today, today + dt.timedelta(days=60)).items():
            out.extend({"teacher": teacher.pk, "iso": s.iso, "day": day.isoformat()} for s in slots)
    with open(args.slots, "w") as handle:
        json.dump(out, handle)
    print(f"{len(out)} créneaux libres écrits dans {args.slots} ; 20 comptes d'agents prêts.")


if __name__ == "__main__":
    main()
