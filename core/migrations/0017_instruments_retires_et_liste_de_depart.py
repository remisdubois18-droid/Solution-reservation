# Instruments : deux colonnes, vides (fausses) pour toutes les lignes existantes.
#
# - `retired` : un instrument que l'administrateur « supprime » alors que des rendez-vous l'utilisent, ou l'ancien
#   libellé d'un instrument renommé, reste en base, inactif et caché de la page « Instruments ». Les rendez-vous
#   gardent leur libellé en texte, et l'anonymisation le reconnaît encore comme un instrument de la liste (sinon elle
#   le remplacerait par « Non précisé » dans les statistiques).
# - `from_default_list` : marque les instruments que la migration 0018 inscrit (liste de départ), pour que son retour
#   arrière ne retire que ceux-là.
#
# Valeur par défaut posée aussi en base (db_default) : le code précédent peut toujours créer des instruments.
# Ajout instantané avec PostgreSQL (valeur constante, aucune réécriture de table). Retour arrière : les colonnes sont
# supprimées, sans effet sur l'ancien code ; un instrument retiré redevient alors un instrument désactivé, visible
# dans l'administration (rien n'est perdu).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0016_noms_des_comptes_supprimes"),
    ]

    operations = [
        migrations.AddField(
            model_name="instrument",
            name="retired",
            field=models.BooleanField(db_default=False, default=False, verbose_name="retiré de la liste"),
        ),
        migrations.AddField(
            model_name="instrument",
            name="from_default_list",
            field=models.BooleanField(
                db_default=False, default=False, editable=False, verbose_name="inscrit avec la liste de départ"
            ),
        ),
    ]
