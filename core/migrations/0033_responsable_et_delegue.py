"""Mentions sur les données personnelles données par le délégué à la protection des données (version 0.7.0-rc5).

Aller :
- nouveau réglage « responsable du traitement » (`SiteSettings.controller_name`), « Montluçon Communauté » au départ :
  la page « Confidentialité » le nomme ;
- le contact du délégué (`SiteSettings.dpo_contact`) vaut « dpo@montlucon-communaute.fr » au départ, et le réglage
  enregistré prend cette adresse SEULEMENT s'il est vide : un contact saisi par l'administrateur (Administration →
  Paramètres → Informations aux familles) n'est pas touché.

Retour : le réglage « responsable du traitement » disparaît (la page de la version précédente nomme l'établissement) ;
le contact du délégué garde sa valeur, que l'administrateur peut effacer ou changer dans la version précédente.

Les valeurs sont écrites ici exprès (et non importées du modèle) : une migration déjà appliquée ne doit pas changer de
sens si le code change.
"""

from django.db import migrations, models

CONTROLLER_NAME = "Montluçon Communauté"
DPO_CONTACT = "dpo@montlucon-communaute.fr"


def fill_empty_dpo_contact(apps, schema_editor):
    SiteSettings = apps.get_model("core", "SiteSettings")
    SiteSettings.objects.filter(dpo_contact="").update(dpo_contact=DPO_CONTACT)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0032_demandes_des_familles"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="controller_name",
            field=models.CharField(
                db_default=CONTROLLER_NAME,
                default=CONTROLLER_NAME,
                max_length=150,
                verbose_name="responsable du traitement",
            ),
        ),
        migrations.AlterField(
            model_name="sitesettings",
            name="dpo_contact",
            field=models.CharField(
                blank=True,
                db_default=DPO_CONTACT,
                default=DPO_CONTACT,
                max_length=300,
                verbose_name="contact du délégué à la protection des données",
            ),
        ),
        migrations.RunPython(fill_empty_dpo_contact, migrations.RunPython.noop),
    ]
