# Index sur la date de l'historique des rendez-vous (audit qualite-code-performance#10).
#
# Le récapitulatif quotidien des professeurs, lancé chaque minute par le minuteur, cherche les événements des dernières
# 24 heures (notifications.services._recent_changes) : sans index, PostgreSQL relisait toute la table, qui grossit avec
# les années. Ajout d'un index seulement (aucune donnée modifiée). Retour arrière : l'index est supprimé (RemoveIndex),
# sans effet sur les données ni sur l'ancien code.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0014_blocage_journal_et_adresses_normalisees"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="bookingevent",
            index=models.Index(fields=["at"], name="core_bookingevent_at_idx"),
        ),
    ]
