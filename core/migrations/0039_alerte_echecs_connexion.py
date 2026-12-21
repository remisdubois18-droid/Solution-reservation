"""Alerte « échecs de connexion inhabituels » de l'onglet « À traiter » (constat d'audit EXP-10, core/login_alerts.py).

Nouvelle table, vide au départ : aucune donnée existante ne change. Une seule alerte ouverte à la fois (contrainte
loginalert_one_open). Retour arrière : la table est supprimée (elle ne contient que des dates). Numéro à revoir à la
réunion des chantiers (nom parlant : alerte_echecs_connexion).
"""

import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0038_dpo_sans_agenda"),
    ]

    operations = [
        migrations.CreateModel(
            name="LoginFailureAlert",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "opened_at",
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name="ouverte le"
                    ),
                ),
                (
                    "window_start",
                    models.DateTimeField(verbose_name="échecs comptés depuis"),
                ),
                (
                    "seen_at",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="marquée comme vue le"
                    ),
                ),
            ],
            options={
                "verbose_name": "alerte d'échecs de connexion",
                "ordering": ["-opened_at", "-pk"],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("seen_at__isnull", True)),
                        fields=("seen_at",),
                        name="loginalert_one_open",
                        nulls_distinct=False,
                    )
                ],
            },
        ),
    ]
