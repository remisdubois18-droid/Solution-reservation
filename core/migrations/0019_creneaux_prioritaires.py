"""Créneaux prioritaires (core/services/priority.py).

- Ouverture ponctuelle prioritaire : motif montré aux familles, délai de remplacement d'un rendez-vous « Non ».
- Rendez-vous : motif du créneau prioritaire, réponse de la famille, rendez-vous qui l'a remplacé.
- Nouveau statut « claim » (demande prioritaire à confirmer par e-mail) : il n'occupe pas le créneau, la contrainte
  booking_no_overlap le laisse donc de côté comme un rendez-vous annulé.
- Paramètres : délai de remplacement proposé par défaut (48 heures).

Réversible. Le retour arrière annule d'abord les demandes prioritaires encore à confirmer (l'ancienne contrainte les
compterait comme des rendez-vous et refuserait de se rétablir) ; les familles concernées gardent leur lien, qui
indique que la demande est annulée. Les autres colonnes ajoutées sont simplement retirées.
"""

import core.models
import django.contrib.postgres.constraints
import django.contrib.postgres.fields.ranges
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone

CLAIM_ROLLBACK_REASON = "Demande prioritaire annulée lors d'un retour à une version précédente"


def cancel_claims(apps, schema_editor):
    """Retour arrière : les demandes prioritaires à confirmer deviennent des réservations annulées."""
    Booking = apps.get_model("core", "Booking")
    Booking.objects.filter(status="claim").update(
        status="cancelled", cancelled_at=timezone.now(), cancellation_reason=CLAIM_ROLLBACK_REASON
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0018_instruments_liste_de_depart"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="booking",
            name="booking_no_overlap",
        ),
        migrations.AddField(
            model_name="availabilityexception",
            name="priority",
            field=models.BooleanField(
                db_default=False, default=False, verbose_name="créneaux prioritaires"
            ),
        ),
        migrations.AddField(
            model_name="availabilityexception",
            name="priority_reason",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=120,
                verbose_name="proposés en priorité aux",
            ),
        ),
        migrations.AddField(
            model_name="availabilityexception",
            name="replace_hours",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(720),
                ],
                verbose_name="remplacement possible jusqu'à (heures avant le rendez-vous)",
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="priority_answer",
            field=models.CharField(
                blank=True,
                choices=[("yes", "Oui"), ("no", "Non")],
                db_default="",
                default="",
                max_length=3,
                verbose_name="réponse à la question du créneau prioritaire",
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="priority_reason",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=120,
                verbose_name="créneau prioritaire (proposé en priorité aux)",
            ),
        ),
        migrations.AddField(
            model_name="booking",
            name="replaced_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="replaced",
                to="core.booking",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="priority_replace_hours",
            field=models.PositiveSmallIntegerField(
                db_default=48,
                default=48,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(720),
                ],
                verbose_name="délai de remplacement proposé par défaut (heures avant le rendez-vous)",
            ),
        ),
        migrations.AlterField(
            model_name="booking",
            name="status",
            field=models.CharField(
                choices=[
                    ("confirmed", "À venir"),
                    ("attended", "Honoré"),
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
        migrations.AddConstraint(
            model_name="booking",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(
                    ("status__in", ["cancelled", "claim"]), _negated=True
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
        # En dernier : au retour arrière, il s'exécute en premier, avant que l'ancienne contrainte soit rétablie.
        migrations.RunPython(migrations.RunPython.noop, cancel_claims),
    ]
