# Constat d'audit DRO-03 : case « saisir un rendez-vous sur un créneau libre » dans chaque profil. Cochée pour tous les
# profils existants (fonctionnement d'avant : tout agent qui consulte un agenda pouvait y saisir un rendez-vous), sauf
# ceux qui n'ont aucun accès aux rendez-vous (DPO), comme le fait Profile.normalize. Retour arrière : la colonne
# disparaît (RemoveField), sans autre perte.

from django.db import migrations, models


def no_booking_without_access(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    Profile.objects.filter(bookings="none").update(can_book=False)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0039_periode_mot_de_passe_seul_24_heures"),
    ]

    operations = [
        migrations.AddField(
            model_name="profile",
            name="can_book",
            field=models.BooleanField(
                db_default=True,
                default=True,
                verbose_name="saisir un rendez-vous sur un créneau libre",
            ),
        ),
        migrations.RunPython(no_booking_without_access, migrations.RunPython.noop),
    ]
