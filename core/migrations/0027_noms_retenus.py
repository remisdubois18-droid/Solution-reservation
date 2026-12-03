"""Noms retenus (version 0.7.0-rc2) dans les libellés du modèle : états d'un e-mail (« En attente », « En échec »),
droit de voir les coordonnées des familles, « Tous les agendas », « Créneaux ponctuels ou prioritaires », « Adresses
bloquées », « E-mails », « Réglages », durée habituelle d'un rendez-vous. Libellés seulement : aucune requête SQL
(sqlmigrate n'écrit que « no-op ») ; réversible.
"""

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0026_durees_par_plage"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="availabilityexception",
            options={
                "ordering": ["starts_at"],
                "verbose_name": "créneaux ponctuels ou fermeture",
            },
        ),
        migrations.AlterModelOptions(
            name="sitesettings",
            options={"verbose_name": "réglages"},
        ),
        migrations.AlterField(
            model_name="availabilityexception",
            name="kind",
            field=models.CharField(
                choices=[
                    ("open", "Créneaux ponctuels ou prioritaires"),
                    ("closed", "Fermeture"),
                ],
                max_length=6,
                verbose_name="type",
            ),
        ),
        migrations.AlterField(
            model_name="dataaccesslog",
            name="kind",
            field=models.CharField(
                choices=[
                    ("detail", "Fiche d'un rendez-vous"),
                    ("edit", "Modification d'un rendez-vous"),
                    ("list", "Liste des réservations"),
                    ("bulk", "Annulation en masse"),
                    ("export", "Export complet des données"),
                    ("mail", "E-mails"),
                    ("privacy_search", "Recherche d'une personne (RGPD)"),
                    ("access_extract", "Extrait pour une demande d'accès (RGPD)"),
                    ("erasure", "Effacement à la demande (RGPD)"),
                    ("blocklist", "Adresses bloquées"),
                ],
                max_length=16,
                verbose_name="type d'accès",
            ),
        ),
        migrations.AlterField(
            model_name="outboundemail",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "En attente"),
                    ("sent", "Envoyé"),
                    ("failed", "En échec"),
                    ("cancelled", "Annulé"),
                ],
                default="pending",
                max_length=10,
            ),
        ),
        migrations.AlterField(
            model_name="savedreport",
            name="shared",
            field=models.BooleanField(
                default=False, verbose_name="partagé avec les autres agents autorisés"
            ),
        ),
        migrations.AlterField(
            model_name="staffuser",
            name="all_teachers",
            field=models.BooleanField(
                default=True,
                help_text="Lecteurs, gestionnaires et professeurs : tous les agendas, ou ces agendas seulement (un professeur voit toujours son agenda et ceux qu'il gère en plus).",
                verbose_name="tous les agendas",
            ),
        ),
        migrations.AlterField(
            model_name="staffuser",
            name="contacts_scope",
            field=models.CharField(
                choices=[
                    ("none", "Aucune coordonnée"),
                    ("own", "Coordonnées de ses rendez-vous"),
                    ("all", "Toutes les coordonnées"),
                ],
                default="none",
                max_length=8,
                verbose_name="droit de voir les coordonnées des familles",
            ),
        ),
        migrations.AlterField(
            model_name="staffuser",
            name="extra_managed",
            field=models.ManyToManyField(
                blank=True,
                help_text="Droit supplémentaire d'un professeur sur l'agenda de collègues.",
                related_name="+",
                to="core.teacher",
                verbose_name="professeurs gérés en plus",
            ),
        ),
        migrations.AlterField(
            model_name="staffuser",
            name="perimeter",
            field=models.ManyToManyField(
                blank=True,
                related_name="+",
                to="core.teacher",
                verbose_name="agendas choisis",
            ),
        ),
        migrations.AlterField(
            model_name="teacher",
            name="active",
            field=models.BooleanField(
                default=True, verbose_name="proposé aux familles"
            ),
        ),
        migrations.AlterField(
            model_name="teacher",
            name="default_duration",
            field=models.PositiveSmallIntegerField(
                default=30,
                validators=[
                    django.core.validators.MinValueValidator(5),
                    django.core.validators.MaxValueValidator(240),
                ],
                verbose_name="durée habituelle d'un rendez-vous (minutes)",
            ),
        ),
        migrations.AlterField(
            model_name="teacher",
            name="position",
            field=models.PositiveSmallIntegerField(
                default=0, verbose_name="ordre dans la liste"
            ),
        ),
    ]
