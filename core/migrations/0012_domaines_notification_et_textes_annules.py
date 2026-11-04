# E-mails et notifications (corrections de l'audit) :
#
# 1. Nouveau réglage « domaines autorisés pour les adresses de notification des professeurs » (audit rgpd-donnees#1).
#    Vide par défaut : toutes les adresses restent acceptées, comme avant. Retour arrière sans perte (RemoveField).
#
# 2. Étape de données (audit rgpd-donnees#2) : le texte d'un e-mail annulé (jamais parti) est désormais effacé dès
#    l'annulation, comme celui d'un e-mail envoyé. Les e-mails déjà annulés avant cette version gardaient leur texte
#    (nom de l'élève, lien personnel encore valable) jusqu'à la purge à 90 jours : il est effacé ici. Retour arrière :
#    rien à défaire (le texte effacé n'est pas restauré ; un message annulé ne repart jamais).

from django.db import migrations, models

# Mêmes textes que core.services.mail (recopiés : une migration ne dépend pas du code, qui peut changer).
CANCELLED_BODY = "[Contenu effacé : message annulé, jamais envoyé (protection des données personnelles)]\n"
ERASED_BODY = "[Contenu effacé après envoi : protection des données personnelles]\n"


def erase_cancelled_bodies(apps, schema_editor):
    OutboundEmail = apps.get_model("core", "OutboundEmail")
    OutboundEmail.objects.filter(status="cancelled").exclude(body_text__in=[CANCELLED_BODY, ERASED_BODY, ""]).update(
        body_text=CANCELLED_BODY
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_activation_telephone_par_mot_de_passe"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="notification_domains",
            field=models.TextField(
                blank=True,
                db_default="",
                default="",
                verbose_name="domaines autorisés pour les adresses de notification des professeurs",
            ),
        ),
        migrations.RunPython(erase_cancelled_bodies, migrations.RunPython.noop),
    ]
