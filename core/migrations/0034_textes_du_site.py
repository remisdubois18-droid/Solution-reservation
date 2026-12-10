"""Textes du site modifiables (version 0.7.0-rc5).

Aller :
- droit « peut modifier les textes du site » sur les comptes (`StaffUser.can_edit_texts`), non donné au départ : il se
  donne seulement sur le serveur (resco-manage textes --autoriser ADRESSE) ;
- table des textes modifiés (`SiteText`), vide au départ : le site affiche ses textes d'origine, rien ne change.

Retour : le droit et les textes modifiés disparaissent ; la version précédente affiche ses propres textes.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0033_responsable_et_delegue"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="can_edit_texts",
            field=models.BooleanField(
                db_default=False,
                default=False,
                editable=False,
                verbose_name="peut modifier les textes du site",
            ),
        ),
        migrations.CreateModel(
            name="SiteText",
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
                    "key",
                    models.CharField(max_length=80, unique=True, verbose_name="texte"),
                ),
                ("text", models.TextField(blank=True, verbose_name="texte affiché")),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="modifié le"),
                ),
                (
                    "updated_by_name",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=150,
                        verbose_name="modifié par",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "texte du site modifié",
                "ordering": ["key"],
            },
        ),
    ]
