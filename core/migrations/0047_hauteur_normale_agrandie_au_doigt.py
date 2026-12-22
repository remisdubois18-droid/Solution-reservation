"""Hauteur des heures « Normale » agrandie au doigt seulement (audit du 21 décembre 2026, constat DES-01).

Seul le libellé du choix « normal » change (« Normale, agrandie au doigt les semaines de créneaux courts ») : aucune
colonne ni valeur enregistrée ne change, aucune requête SQL à l'aller ni au retour.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0046_fermeture_etablissement"),
    ]

    operations = [
        migrations.AlterField(
            model_name="agendadisplay",
            name="scale",
            field=models.CharField(
                choices=[
                    (
                        "normal",
                        "Normale, agrandie au doigt les semaines de créneaux courts",
                    ),
                    ("fixe", "Normale, sans agrandissement"),
                    ("large", "Grande"),
                    ("xlarge", "Très grande"),
                ],
                default="normal",
                max_length=10,
                verbose_name="hauteur des heures",
            ),
        ),
    ]
