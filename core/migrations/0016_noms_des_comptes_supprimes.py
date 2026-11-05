# Noms des comptes supprimés (version 0.4.1 : « Supprimer définitivement ce compte » dans l'administration).
#
# Quand un compte d'agent disparaît, le lien des lignes qui le citent devient vide (SET_NULL), comme pour une famille
# ou le système. Ces champs texte reçoivent, au moment de la suppression, le nom (et l'adresse quand la page
# l'affichait) de l'agent : le journal de sécurité, le journal des consultations, les annulations en masse et la liste
# de blocage disent toujours qui a fait quoi. Ajout de colonnes seulement, vides pour toutes les lignes existantes
# (aucune donnée modifiée) ; valeur par défaut posée aussi en base (db_default) : le code précédent peut toujours
# écrire ces tables. Ajout instantané avec PostgreSQL (valeur par défaut constante, aucune réécriture de table).
# Retour arrière : les colonnes sont supprimées (RemoveField), sans effet sur l'ancien code ; les noms recopiés pour
# les comptes supprimés entre-temps sont alors perdus, même si 0016 est réappliquée (ces lignes s'affichent « Compte
# supprimé » ou « Aucun »). Leurs événements redeviennent des lignes sans agent (SecurityEvent.without_agent, et toute
# ligne sans compte pour l'ancien code) : l'extrait RGPD d'une famille peut alors montrer l'action de l'agent avec son
# adresse IP, et l'effacement effacer cette adresse. Après un retour arrière, ne traitez pas de demande d'accès ou
# d'effacement pour un rendez-vous modifié par un agent supprimé entre-temps, jusqu'à la purge de ces lignes (CHANGELOG).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0015_index_date_historique"),
    ]

    operations = [
        migrations.AddField(
            model_name="blockedemail",
            name="created_by_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=150,
                verbose_name="ajoutée par (compte supprimé)",
            ),
        ),
        migrations.AddField(
            model_name="bulkcancellation",
            name="created_by_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=150,
                verbose_name="demandée par (compte supprimé)",
            ),
        ),
        migrations.AddField(
            model_name="dataaccesslog",
            name="user_email",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=254,
                verbose_name="adresse de l'agent (compte supprimé)",
            ),
        ),
        migrations.AddField(
            model_name="dataaccesslog",
            name="user_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=150,
                verbose_name="agent (compte supprimé)",
            ),
        ),
        migrations.AddField(
            model_name="securityevent",
            name="by_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=150,
                verbose_name="auteur (compte supprimé)",
            ),
        ),
        migrations.AddField(
            model_name="securityevent",
            name="user_email",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=254,
                verbose_name="adresse du compte concerné (compte supprimé)",
            ),
        ),
        migrations.AddField(
            model_name="securityevent",
            name="user_name",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                max_length=150,
                verbose_name="compte concerné (compte supprimé)",
            ),
        ),
    ]
