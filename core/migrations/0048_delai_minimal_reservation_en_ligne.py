"""Délai minimal avant un rendez-vous réservé en ligne (audit MET-03) : nouveau réglage, 0 par défaut (aucun délai,
comportement inchangé). Retour : la colonne est retirée."""

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0047_hauteur_normale_agrandie_au_doigt"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="booking_min_notice_hours",
            field=models.PositiveSmallIntegerField(
                default=0,
                validators=[django.core.validators.MaxValueValidator(720)],
                verbose_name="délai minimal avant un rendez-vous réservé en ligne (heures)",
            ),
        ),
    ]
