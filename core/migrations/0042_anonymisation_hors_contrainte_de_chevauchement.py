"""Rendez-vous anonymisés hors de la contrainte « jamais deux rendez-vous qui se chevauchent » (audit RGP-06).

L'anonymisation ramène désormais le début d'un rendez-vous au premier jour de son mois
(notifications.services._blur_booking) : plusieurs rendez-vous anonymisés d'un même professeur et d'un même mois
se superposent. Ils sont toujours passés ou annulés et n'occupent plus aucun créneau réel : la contrainte les laisse
de côté, comme les rendez-vous annulés. Aucune colonne ne change.

Retour arrière : la base GARDE la nouvelle contrainte (seul l'état des migrations revient). L'ancienne ne pourrait
pas être remise dès que deux rendez-vous anonymisés d'un même professeur tombent le même mois ; la nouvelle protège
tout autant l'ancien code, dont les rendez-vous non anonymisés ont tous `anonymized_at` vide. Une nouvelle mise à jour
la supprime puis la recrée à l'identique.
"""

import core.models
import django.contrib.postgres.constraints
import django.contrib.postgres.fields.ranges
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0041_profil_saisie_rendez_vous"),
    ]

    state_operations = [
        migrations.RemoveConstraint(
            model_name="booking",
            name="booking_no_overlap",
        ),
        migrations.AddConstraint(
            model_name="booking",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(
                    models.Q(("status__in", ["cancelled", "claim"]), _negated=True),
                    ("anonymized_at__isnull", True),
                ),
                expressions=[
                    ("teacher", "="),
                    (
                        core.models.TsTzRange(
                            "starts_at",
                            "ends_at",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="booking_no_overlap",
            ),
        ),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=state_operations,
            database_operations=[
                migrations.RunSQL(
                    sql=[
                        'ALTER TABLE "core_booking" DROP CONSTRAINT "booking_no_overlap";',
                        'ALTER TABLE "core_booking" ADD CONSTRAINT "booking_no_overlap" EXCLUDE USING GIST '
                        '("teacher_id" WITH =, (TSTZRANGE("starts_at", "ends_at", \'[)\')) WITH &&) '
                        'WHERE ((NOT ("status" IN (\'cancelled\', \'claim\')) AND "anonymized_at" IS NULL));',
                    ],
                    reverse_sql=migrations.RunSQL.noop,
                ),
            ],
        ),
    ]
