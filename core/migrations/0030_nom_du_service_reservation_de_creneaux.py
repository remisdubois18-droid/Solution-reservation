"""Nom du service : « Réservation de créneaux » remplace « Accompagnement musical » (version 0.7.0-rc3).

Demande du conservatoire : le mot « accompagnement » disparaît des pages et des e-mails. Le nom du service s'affiche
en haut des pages de réservation, au pied des pages et des e-mails, dans les pages d'information et les e-mails aux
agents.

Aller :
- la valeur par défaut du champ devient « Réservation de créneaux » ;
- le réglage enregistré prend ce nom SEULEMENT s'il vaut encore exactement l'ancien nom par défaut : un nom choisi par
  l'administrateur (Administration → Réglages → Établissement et contact) n'est pas touché.

Retour : le réglage qui vaut exactement « Réservation de créneaux » redevient « Accompagnement musical », puis l'ancienne
valeur par défaut revient. Un nom choisi par l'administrateur n'est pas touché.

Les libellés sont écrits ici exprès (et non importés du modèle) : une migration déjà appliquée ne doit pas changer de
sens si le code change.
"""

from django.db import migrations, models

OLD_NAME = "Accompagnement musical"
NEW_NAME = "Réservation de créneaux"


def rename_default_service(apps, schema_editor):
    SiteSettings = apps.get_model("core", "SiteSettings")
    SiteSettings.objects.filter(service_name=OLD_NAME).update(service_name=NEW_NAME)


def restore_old_service_name(apps, schema_editor):
    SiteSettings = apps.get_model("core", "SiteSettings")
    SiteSettings.objects.filter(service_name=NEW_NAME).update(service_name=OLD_NAME)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0029_instruments_violoncelle_et_autre"),
    ]

    operations = [
        migrations.AlterField(
            model_name="sitesettings",
            name="service_name",
            field=models.CharField(default=NEW_NAME, max_length=150, verbose_name="nom du service"),
        ),
        migrations.RunPython(rename_default_service, restore_old_service_name),
    ]
