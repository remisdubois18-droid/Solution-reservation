# Accessibilité et information des personnes (corrections de l'audit, chantier conformité) :
#
# 1. Déclaration d'accessibilité modifiable par l'administrateur (audit ui-accessibilite#1) : état de conformité
#    (« non conforme » par défaut, l'état légal sans audit), date de la déclaration, résultats de l'audit, adresses du
#    schéma pluriannuel et du plan d'action de l'année.
# 2. Contact du délégué à la protection des données (audit rgpd-donnees#4), vide par défaut.
#
# Colonnes ajoutées avec une valeur par défaut en base (db_default) : l'ancien code relancé sur une base migrée crée
# toujours la ligne des paramètres. Retour arrière sans perte de fonction (RemoveField : les textes saisis ici sont
# perdus, la page reprend le texte standard).

import core.models
import datetime
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0012_domaines_notification_et_textes_annules"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="accessibility_date",
            field=models.DateField(
                db_default=datetime.date(2026, 11, 4),
                default=core.models.accessibility_declared_on,
                verbose_name="date de la déclaration d'accessibilité",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="accessibility_plan_url",
            field=models.URLField(
                blank=True,
                db_default="",
                default="",
                max_length=500,
                verbose_name="adresse du plan d'action de l'année",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="accessibility_results",
            field=models.TextField(
                blank=True,
                db_default="",
                default="",
                verbose_name="résultats de l'audit d'accessibilité",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="accessibility_schema_url",
            field=models.URLField(
                blank=True,
                db_default="",
                default="",
                max_length=500,
                verbose_name="adresse du schéma pluriannuel de mise en accessibilité",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="accessibility_status",
            field=models.CharField(
                choices=[
                    ("non", "non conforme"),
                    ("partial", "partiellement conforme"),
                    ("full", "totalement conforme"),
                ],
                db_default="non",
                default="non",
                max_length=8,
                verbose_name="état de conformité au RGAA",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="dpo_contact",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=300,
                verbose_name="contact du délégué à la protection des données",
            ),
        ),
    ]
