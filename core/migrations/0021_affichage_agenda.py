"""Affichage de l'agenda choisi par chaque agent pour lui-même (core.models.AgendaDisplay).

Page « Personnaliser mon agenda ».

Nouvelle table seulement : couleurs des cases, informations écrites dans les cases, heures et jours de la grille,
présentation à l'ouverture. Aucune table existante n'est modifiée ; sans ligne, l'agenda garde son affichage d'origine.

Réversible : le retour arrière supprime la table, donc les réglages choisis depuis la mise à jour (la version
précédente ne saurait pas les appliquer : chaque agent retrouve l'affichage d'origine). Aucun rendez-vous, aucun
créneau n'est touché.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0020_creneaux_personnels"),
    ]

    operations = [
        migrations.CreateModel(
            name="AgendaDisplay",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "booking_colors",
                    models.CharField(
                        choices=[
                            (
                                "teacher",
                                "La couleur de chaque professeur (affichage d'origine)",
                            ),
                            ("status", "Une couleur par statut du rendez-vous"),
                        ],
                        default="teacher",
                        max_length=10,
                        verbose_name="couleur des rendez-vous",
                    ),
                ),
                (
                    "color_confirmed",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur « à venir »",
                    ),
                ),
                (
                    "color_pending",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur « en attente de confirmation »",
                    ),
                ),
                (
                    "color_unrecorded",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur « à renseigner »",
                    ),
                ),
                (
                    "color_attended",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur « honoré »",
                    ),
                ),
                (
                    "color_absent",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur « absent »",
                    ),
                ),
                (
                    "color_cancelled",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur « annulé »",
                    ),
                ),
                (
                    "color_free",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur des créneaux libres",
                    ),
                ),
                (
                    "color_priority",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur des créneaux prioritaires libres",
                    ),
                ),
                (
                    "color_personal",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur des créneaux personnels",
                    ),
                ),
                (
                    "color_closure",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=7,
                        verbose_name="couleur des heures fermées",
                    ),
                ),
                ("show_time", models.BooleanField(default=True, verbose_name="heure")),
                (
                    "show_student",
                    models.BooleanField(default=True, verbose_name="élève"),
                ),
                (
                    "show_instrument",
                    models.BooleanField(default=True, verbose_name="instrument"),
                ),
                (
                    "show_status",
                    models.BooleanField(default=True, verbose_name="statut"),
                ),
                (
                    "show_priority",
                    models.BooleanField(
                        default=True, verbose_name="mention prioritaire et réponse"
                    ),
                ),
                (
                    "show_teacher",
                    models.BooleanField(
                        default=True,
                        verbose_name="professeur (plusieurs agendas affichés)",
                    ),
                ),
                (
                    "show_personal_title",
                    models.BooleanField(
                        default=True, verbose_name="titre d'un créneau personnel"
                    ),
                ),
                (
                    "start_hour",
                    models.PositiveSmallIntegerField(
                        default=8, verbose_name="début de la grille"
                    ),
                ),
                (
                    "end_hour",
                    models.PositiveSmallIntegerField(
                        default=19, verbose_name="fin de la grille"
                    ),
                ),
                (
                    "weekdays",
                    models.CharField(
                        default="0123456", max_length=7, verbose_name="jours affichés"
                    ),
                ),
                (
                    "default_view",
                    models.CharField(
                        choices=[("semaine", "Semaine"), ("liste", "Liste")],
                        default="semaine",
                        max_length=10,
                        verbose_name="présentation à l'ouverture",
                    ),
                ),
                (
                    "show_cancelled",
                    models.BooleanField(
                        default=False,
                        verbose_name="annulations affichées à l'ouverture",
                    ),
                ),
                (
                    "scale",
                    models.CharField(
                        choices=[
                            ("normal", "Normale (affichage d'origine)"),
                            ("large", "Grande"),
                            ("xlarge", "Très grande"),
                        ],
                        default="normal",
                        max_length=10,
                        verbose_name="hauteur des heures",
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="agenda_display",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "affichage de l'agenda d'un agent",
                "verbose_name_plural": "affichages de l'agenda des agents",
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("start_hour__lte", 23),
                            ("end_hour__gte", 1),
                            ("end_hour__lte", 24),
                            ("end_hour__gt", models.F("start_hour")),
                        ),
                        name="agenda_display_hours",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("weekdays__regex", "^0?1?2?3?4?5?6?$"),
                            models.Q(("weekdays", ""), _negated=True),
                        ),
                        name="agenda_display_weekdays",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_confirmed", ""),
                            ("color_confirmed__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_confirmed",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_pending", ""),
                            ("color_pending__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_pending",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_unrecorded", ""),
                            ("color_unrecorded__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_unrecorded",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_attended", ""),
                            ("color_attended__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_attended",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_absent", ""),
                            ("color_absent__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_absent",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_cancelled", ""),
                            ("color_cancelled__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_cancelled",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_free", ""),
                            ("color_free__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_free",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_priority", ""),
                            ("color_priority__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_priority",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_personal", ""),
                            ("color_personal__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_personal",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("color_closure", ""),
                            ("color_closure__regex", "^#[0-9a-f]{6}$"),
                            _connector="OR",
                        ),
                        name="agenda_display_color_closure",
                    ),
                ],
            },
        ),
    ]
