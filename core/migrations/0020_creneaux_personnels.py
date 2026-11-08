"""Créneaux personnels de l'agenda des agents (core.models.PersonalSlot).

Nouvelle table seulement : titre, note, horaires, « bloque les réservations », auteur (et son nom gardé si son compte
est supprimé). Aucune table existante n'est modifiée.

Réversible : le retour arrière supprime la table, donc les créneaux personnels saisis depuis la mise à jour (ils
n'existaient pas dans la version précédente, qui ne saurait pas les afficher). Aucun rendez-vous n'est touché.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0019_creneaux_prioritaires"),
    ]

    operations = [
        migrations.CreateModel(
            name="PersonalSlot",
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
                ("starts_at", models.DateTimeField(verbose_name="début")),
                ("ends_at", models.DateTimeField(verbose_name="fin")),
                ("title", models.CharField(max_length=80, verbose_name="titre")),
                (
                    "note",
                    models.CharField(
                        blank=True,
                        db_default="",
                        default="",
                        max_length=500,
                        verbose_name="note",
                    ),
                ),
                (
                    "blocks_bookings",
                    models.BooleanField(
                        db_default=True,
                        default=True,
                        verbose_name="bloque les réservations",
                    ),
                ),
                (
                    "created_by_name",
                    models.CharField(
                        blank=True,
                        db_default="",
                        default="",
                        editable=False,
                        max_length=150,
                        verbose_name="ajouté par (compte supprimé)",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "teacher",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="personal_slots",
                        to="core.teacher",
                    ),
                ),
            ],
            options={
                "verbose_name": "créneau personnel",
                "verbose_name_plural": "créneaux personnels",
                "ordering": ["starts_at", "pk"],
                "indexes": [
                    models.Index(
                        fields=["teacher", "starts_at"],
                        name="core_person_teacher_df966e_idx",
                    )
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("ends_at__gt", models.F("starts_at"))),
                        name="personal_slot_end_after_start",
                    )
                ],
            },
        ),
    ]
