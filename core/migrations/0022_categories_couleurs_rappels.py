"""Catégories de l'agenda, couleur propre à un élément et rappels (version 0.6.0).

- Nouvelles tables : AgendaCategory (catégories communes ou propres à un professeur), AgendaCategoryColor (couleur
  d'une catégorie choisie par un agent pour lui seul), AgendaReminder (rappel choisi par un agent pour un élément).
- Nouvelles colonnes, vides par défaut (rien ne change pour les éléments existants) : `category` et `color` sur les
  rendez-vous, les créneaux personnels, les ouvertures et les fermetures.

Réversible : le retour arrière supprime ces tables et ces colonnes, donc les catégories, couleurs et rappels choisis
depuis la mise à jour. Aucun rendez-vous, aucun créneau n'est supprimé ni déplacé.
"""

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0021_affichage_agenda"),
    ]

    operations = [
        migrations.CreateModel(
            name="AgendaCategoryColor",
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
                ("color", models.CharField(max_length=7, verbose_name="couleur")),
            ],
            options={
                "verbose_name": "couleur d'une catégorie choisie par un agent",
                "verbose_name_plural": "couleurs des catégories choisies par les agents",
            },
        ),
        migrations.CreateModel(
            name="AgendaReminder",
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
                    "minutes",
                    models.PositiveSmallIntegerField(
                        choices=[
                            (5, "5 minutes avant"),
                            (15, "15 minutes avant"),
                            (60, "1 heure avant"),
                            (1440, "1 jour avant"),
                        ],
                        verbose_name="délai",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "rappel dans l'agenda",
                "verbose_name_plural": "rappels dans l'agenda",
            },
        ),
        migrations.AddField(
            model_name="availabilityexception",
            name="color",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=7,
                verbose_name="couleur propre",
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="color",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=7,
                verbose_name="couleur propre",
            ),
        ),
        migrations.AddField(
            model_name="personalslot",
            name="color",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=7,
                verbose_name="couleur propre",
            ),
        ),
        migrations.CreateModel(
            name="AgendaCategory",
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
                ("name", models.CharField(max_length=40, verbose_name="nom")),
                ("color", models.CharField(max_length=7, verbose_name="couleur")),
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
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="agenda_categories",
                        to="core.teacher",
                        verbose_name="professeur (vide : commune à tous)",
                    ),
                ),
            ],
            options={
                "verbose_name": "catégorie de l'agenda",
                "verbose_name_plural": "catégories de l'agenda",
                "ordering": ["name", "pk"],
            },
        ),
        migrations.AddField(
            model_name="availabilityexception",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.agendacategory",
                verbose_name="catégorie",
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.agendacategory",
                verbose_name="catégorie",
            ),
        ),
        migrations.AddField(
            model_name="personalslot",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.agendacategory",
                verbose_name="catégorie",
            ),
        ),
        migrations.AddConstraint(
            model_name="availabilityexception",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("color", ""), ("color__regex", "^#[0-9a-f]{6}$"), _connector="OR"
                ),
                name="exception_color_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="booking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("color", ""), ("color__regex", "^#[0-9a-f]{6}$"), _connector="OR"
                ),
                name="booking_color_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="personalslot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("color", ""), ("color__regex", "^#[0-9a-f]{6}$"), _connector="OR"
                ),
                name="personal_slot_color_format",
            ),
        ),
        migrations.AddField(
            model_name="agendacategorycolor",
            name="category",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="agent_colors",
                to="core.agendacategory",
            ),
        ),
        migrations.AddField(
            model_name="agendacategorycolor",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="agenda_category_colors",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="agendareminder",
            name="booking",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="core.booking",
            ),
        ),
        migrations.AddField(
            model_name="agendareminder",
            name="exception",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="core.availabilityexception",
            ),
        ),
        migrations.AddField(
            model_name="agendareminder",
            name="personal_slot",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="core.personalslot",
            ),
        ),
        migrations.AddField(
            model_name="agendareminder",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="agenda_reminders",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddConstraint(
            model_name="agendacategory",
            constraint=models.CheckConstraint(
                condition=models.Q(("color__regex", "^#[0-9a-f]{6}$")),
                name="agenda_category_color",
            ),
        ),
        migrations.AddConstraint(
            model_name="agendacategory",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                models.F("teacher"),
                name="agenda_category_unique_name",
                nulls_distinct=False,
            ),
        ),
        migrations.AddConstraint(
            model_name="agendacategorycolor",
            constraint=models.UniqueConstraint(
                fields=("user", "category"), name="agenda_category_color_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="agendacategorycolor",
            constraint=models.CheckConstraint(
                condition=models.Q(("color__regex", "^#[0-9a-f]{6}$")),
                name="agenda_category_color_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="agendareminder",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("booking__isnull", False),
                        ("exception__isnull", True),
                        ("personal_slot__isnull", True),
                    ),
                    models.Q(
                        ("booking__isnull", True),
                        ("exception__isnull", True),
                        ("personal_slot__isnull", False),
                    ),
                    models.Q(
                        ("booking__isnull", True),
                        ("exception__isnull", False),
                        ("personal_slot__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="agenda_reminder_one_item",
            ),
        ),
        migrations.AddConstraint(
            model_name="agendareminder",
            constraint=models.CheckConstraint(
                condition=models.Q(("minutes__in", [5, 15, 60, 1440])),
                name="agenda_reminder_minutes",
            ),
        ),
        migrations.AddConstraint(
            model_name="agendareminder",
            constraint=models.UniqueConstraint(
                condition=models.Q(("booking__isnull", False)),
                fields=("user", "booking"),
                name="agenda_reminder_booking_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="agendareminder",
            constraint=models.UniqueConstraint(
                condition=models.Q(("personal_slot__isnull", False)),
                fields=("user", "personal_slot"),
                name="agenda_reminder_personal_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="agendareminder",
            constraint=models.UniqueConstraint(
                condition=models.Q(("exception__isnull", False)),
                fields=("user", "exception"),
                name="agenda_reminder_exception_once",
            ),
        ),
    ]
