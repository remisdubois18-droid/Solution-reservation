"""Validité du lien personnel après le rendez-vous (audit RGP-15) : nouveau réglage `personal_link_days`.

Vide par défaut, en base comme dans le code : le lien vaut jusqu'à l'anonymisation du rendez-vous, comme avant. La
valeur est une durée de conservation, fixée par l'administrateur avec l'accord du délégué à la protection des
données. Réversible : le retour arrière retire la colonne.
"""

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0042_anonymisation_hors_contrainte_de_chevauchement"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="personal_link_days",
            field=models.PositiveSmallIntegerField(
                blank=True,
                db_default=None,
                default=None,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(3660),
                ],
                verbose_name="validité du lien personnel après le rendez-vous (jours)",
            ),
        ),
    ]
