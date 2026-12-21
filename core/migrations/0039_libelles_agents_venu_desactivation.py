
"""Chantier 23 (audit UTI-04) : mots de l'espace agents.

- Libellés seuls (aucune donnée ne change) : « Venu » au lieu de « Honoré », « Désactivation du lien personnel » au lieu
  de « Révocation », « Anonymisation » expliquée.
- Profil de départ « DPO » renommé « Délégué à la protection des données », seulement s'il porte encore le nom d'origine
  (un administrateur a pu le renommer : on n'y touche pas alors). Retour arrière : le nom d'origine revient.
"""

from django.db import migrations, models

OLD_NAME = "DPO"
NEW_NAME = "Délégué à la protection des données"


def rename_dpo(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    if not Profile.objects.filter(name__iexact=NEW_NAME).exclude(code="dpo").exists():
        Profile.objects.filter(code="dpo", name=OLD_NAME).update(name=NEW_NAME)


def restore_dpo(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    if not Profile.objects.filter(name__iexact=OLD_NAME).exclude(code="dpo").exists():
        Profile.objects.filter(code="dpo", name=NEW_NAME).update(name=OLD_NAME)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0038_dpo_sans_agenda"),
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
        migrations.AlterField(
            model_name="bookingevent",
            name="action",
            field=models.CharField(
                choices=[
                    ("created", "Réservation"),
                    ("updated", "Modification des informations"),
                    ("moved", "Déplacement"),
                    ("cancelled", "Annulation"),
                    ("attendance", "Présence"),
                    ("link_revoked", "Désactivation du lien personnel"),
                    ("link_sent", "Envoi d'un nouveau lien personnel"),
                    (
                        "anonymized",
                        "Anonymisation\xa0: nom et coordonnées effacés (durée de conservation)",
                    ),
                    ("confirmed", "Confirmation par la famille"),
                    ("expired", "Annulation faute de confirmation"),
                    ("confirm_sent", "Nouvel envoi de l'e-mail de confirmation"),
                ],
                max_length=16,
            ),
        ),
        migrations.RunPython(rename_dpo, restore_dpo),
    ]
