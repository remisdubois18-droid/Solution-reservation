"""Libellé « Venu » au lieu de « Honoré » (audit UTI-04, chantier 23) : statut d'un rendez-vous où l'élève est venu,
et nom de sa couleur dans « Personnaliser mon agenda ». Seuls les libellés changent : la valeur enregistrée reste
« attended », aucune donnée n'est réécrite ; la migration se défait sans perte.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0048_delai_minimal_reservation_en_ligne"),
    ]

    operations = [
        migrations.AlterField(
            model_name="agendadisplay",
            name="color_attended",
            field=models.CharField(
                blank=True, default="", max_length=7, verbose_name="couleur « venu »"
            ),
        ),
        migrations.AlterField(
            model_name="booking",
            name="status",
            field=models.CharField(
                choices=[
                    ("confirmed", "À venir"),
                    ("attended", "Venu"),
                    ("absent", "Absent"),
                    ("cancelled", "Annulé"),
                    ("pending", "En attente de confirmation"),
                    ("claim", "Demande prioritaire à confirmer"),
                ],
                default="confirmed",
                max_length=10,
                verbose_name="statut",
            ),
        ),
    ]
