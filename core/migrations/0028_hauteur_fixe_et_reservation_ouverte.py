"""Choix du 1er décembre 2026 (version 0.7.0-rc2) dans les libellés et les choix du modèle.

- Hauteur des heures de l'agenda (`AgendaDisplay.scale`) : nouveau choix « fixe » (« Normale, sans agrandissement »),
  dessiné à l'échelle normale toutes les semaines ; « normal » s'appelle désormais « Normale, agrandie les semaines de
  créneaux courts ». Choix et libellés seulement : aucune requête SQL à l'aller.
- État d'un professeur (`Teacher.active`) : le libellé devient « réservation ouverte ». Aucune requête SQL.

Réversible. Au retour, la conversion passe d'abord : les agents réglés sur « fixe » retrouvent « normal », puis les
choix et les libellés de la version précédente reviennent. La version 0.7.0-rc1 ne connaît pas « fixe » : son agenda
la dessinerait en « normal » (staff.affichage.AgendaLook remplace une valeur inconnue), sans erreur, mais
« Personnaliser mon agenda » n'y cocherait aucune hauteur et en redemanderait une (« Choisissez une hauteur. ») à
l'enregistrement. La conversion au retour l'évite. Rien d'autre n'est perdu.
"""

from django.db import migrations, models


def fixed_scale_back_to_normal(apps, schema_editor):
    """Retour vers la version 0.7.0-rc1 : elle ne connaît pas la hauteur « fixe » (« Normale, sans agrandissement »).
    Son agenda la dessinerait en « normal », mais « Personnaliser mon agenda » n'y cocherait aucune hauteur et en
    redemanderait une. Ces agents retrouvent « Normale »."""
    AgendaDisplay = apps.get_model("core", "AgendaDisplay")
    AgendaDisplay.objects.filter(scale="fixe").update(scale="normal")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0027_noms_retenus"),
    ]

    operations = [
        migrations.AlterField(
            model_name="agendadisplay",
            name="scale",
            field=models.CharField(
                choices=[
                    ("normal", "Normale, agrandie les semaines de créneaux courts"),
                    ("fixe", "Normale, sans agrandissement"),
                    ("large", "Grande"),
                    ("xlarge", "Très grande"),
                ],
                default="normal",
                max_length=10,
                verbose_name="hauteur des heures",
            ),
        ),
        # Rien à l'aller ; au retour, avant que les choix de la version précédente reviennent.
        migrations.RunPython(migrations.RunPython.noop, fixed_scale_back_to_normal),
        migrations.AlterField(
            model_name="teacher",
            name="active",
            field=models.BooleanField(default=True, verbose_name="réservation ouverte"),
        ),
    ]
