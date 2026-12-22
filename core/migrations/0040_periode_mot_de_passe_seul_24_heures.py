# Constat d'audit AUT-10 : la période pendant laquelle le mot de passe seul suffit pour enregistrer un téléphone (compte
# préparé sur le serveur : createadmin, resetmfa --mot-de-passe-suffit) passe de 7 ou 3 jours à 24 heures. Les
# périodes déjà ouvertes au moment de la mise à jour sont ramenées à 24 heures au plus à partir de maintenant ; celles
# qui finissent plus tôt ne changent pas. Aucune colonne n'est modifiée. Retour arrière : rien à défaire.

import datetime as dt

from django.db import migrations
from django.utils import timezone

HOURS = 24


def shorten_open_periods(apps, schema_editor):
    StaffUser = apps.get_model("core", "StaffUser")
    limit = timezone.now() + dt.timedelta(hours=HOURS)
    StaffUser.objects.filter(password_enrollment_until__gt=limit).update(password_enrollment_until=limit)


class Migration(migrations.Migration):
    dependencies = [("core", "0039_declaration_accessibilite_mentions_rgaa")]

    operations = [migrations.RunPython(shorten_open_periods, migrations.RunPython.noop)]
