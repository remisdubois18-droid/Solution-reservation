# Constat d'audit DRO-03 : case « saisir un rendez-vous sur un créneau libre » dans chaque profil. Cochée pour tous les
# profils existants (fonctionnement d'avant : tout agent qui consulte un agenda pouvait y saisir un rendez-vous), sauf
# ceux qui n'ont aucun accès aux rendez-vous (DPO), comme le fait Profile.normalize.
#
# Même règle que la migration 0037 : colonne ajoutée « si absente » et gardée au retour arrière. La version précédente
# l'ignore (valeur par défaut en base), et un retour refusé plus loin (migration 0036) laisse la base utilisable.

from django.db import migrations, models


def no_booking_without_access(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    Profile.objects.filter(bookings="none").update(can_book=False)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0040_periode_mot_de_passe_seul_24_heures"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="profile",
                    name="can_book",
                    field=models.BooleanField(
                        db_default=True,
                        default=True,
                        verbose_name="saisir un rendez-vous sur un créneau libre",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    "ALTER TABLE core_profile ADD COLUMN IF NOT EXISTS can_book boolean NOT NULL DEFAULT true",
                    migrations.RunSQL.noop,
                ),
            ],
        ),
        migrations.RunPython(no_booking_without_access, migrations.RunPython.noop),
    ]
