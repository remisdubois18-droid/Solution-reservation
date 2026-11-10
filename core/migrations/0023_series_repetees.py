"""Éléments répétés chaque semaine (version 0.6.0) : colonne `series` sur les créneaux personnels et sur les
ouvertures et fermetures.

Vide par défaut : rien ne change pour les éléments existants. Réversible : le retour arrière retire la colonne ; les
occurrences d'une série restent dans l'agenda, chacune devenue un élément seul.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0022_categories_couleurs_rappels"),
    ]

    operations = [
        migrations.AddField(
            model_name="availabilityexception",
            name="series",
            field=models.UUIDField(
                blank=True,
                db_index=True,
                editable=False,
                null=True,
                verbose_name="série",
            ),
        ),
        migrations.AddField(
            model_name="personalslot",
            name="series",
            field=models.UUIDField(
                blank=True,
                db_index=True,
                editable=False,
                null=True,
                verbose_name="série",
            ),
        ),
    ]
