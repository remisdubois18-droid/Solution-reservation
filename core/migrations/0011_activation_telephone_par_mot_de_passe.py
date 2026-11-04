# Activation du téléphone d'un compte local : le mot de passe seul ne suffit plus, sauf pour un compte préparé sur le
# serveur (commandes createadmin et resetmfa). Colonne facultative : retour arrière sans perte (RemoveField).
#
# Étape de données : un administrateur créé par la commande createadmin qui ne s'est encore jamais connecté (serveur
# installé, puis mis à jour avant la première connexion) garde 7 jours pour activer son téléphone avec son mot de
# passe, comme avant. Retour arrière : rien à défaire (la colonne disparaît).

import datetime as dt

from django.db import migrations, models
from django.utils import timezone

FIRST_LOGIN_DAYS = 7


def keep_first_admin_enrollment(apps, schema_editor):
    StaffUser = apps.get_model("core", "StaffUser")
    SecurityEvent = apps.get_model("core", "SecurityEvent")
    created_by_command = SecurityEvent.objects.filter(kind="admin_created", detail__source="createadmin").values(
        "user_id"
    )
    StaffUser.objects.filter(
        pk__in=created_by_command,
        auth_source="local",
        is_active=True,
        last_login__isnull=True,
        totp_confirmed_at__isnull=True,
    ).update(password_enrollment_until=timezone.now() + dt.timedelta(days=FIRST_LOGIN_DAYS))


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_perimetre_des_professeurs"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="password_enrollment_until",
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.RunPython(keep_first_admin_enrollment, migrations.RunPython.noop),
    ]
