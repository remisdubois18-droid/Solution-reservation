"""Contrôles en base (audit du 21/12/2026, MET-05).

Plusieurs règles n'étaient vérifiées que par les formulaires : la durée habituelle d'un professeur (5 à 240 minutes,
seulement « >= 0 » en base), le statut d'un rendez-vous ou d'un e-mail, le jour de la semaine d'un horaire habituel
(0 à 6) et l'heure du récapitulatif (0 à 23). Une durée de 0 faisait tourner sans fin le calcul des créneaux.

Aller : les données existantes sont d'abord vérifiées. S'il en reste une qui ne respecte pas une règle, la migration
s'arrête AVANT d'ajouter la moindre contrainte, sans rien modifier, en disant quelles lignes corriger (identifiants
seulement, aucune donnée personnelle). Aucune valeur n'est corrigée à la place de l'administrateur.
Retour : les contraintes sont retirées ; les données ne sont pas touchées.
"""

from django.db import migrations, models

DURATION_MIN, DURATION_MAX = 5, 240
BOOKING_STATUSES = ["confirmed", "attended", "absent", "cancelled", "pending", "claim"]
EMAIL_STATUSES = ["pending", "sent", "failed", "cancelled"]


def _ids(queryset):
    ids = list(queryset.order_by("pk").values_list("pk", flat=True)[:21])
    text = ", ".join(str(pk) for pk in ids[:20])
    return text + (" …" if len(ids) > 20 else "")


def invalid_rows(apps):
    """Lignes qui violeraient les nouvelles contraintes : liste de phrases (vide si tout est correct)."""
    Teacher = apps.get_model("core", "Teacher")
    WeeklyAvailability = apps.get_model("core", "WeeklyAvailability")
    Booking = apps.get_model("core", "Booking")
    OutboundEmail = apps.get_model("core", "OutboundEmail")
    checks = [
        (
            Teacher.objects.exclude(default_duration__gte=DURATION_MIN, default_duration__lte=DURATION_MAX),
            f"professeurs dont la durée habituelle n'est pas comprise entre {DURATION_MIN} et {DURATION_MAX} minutes",
        ),
        (Teacher.objects.filter(digest_hour__gt=23), "professeurs dont l'heure du récapitulatif dépasse 23"),
        (WeeklyAvailability.objects.filter(weekday__gt=6), "horaires habituels dont le jour dépasse 6 (dimanche)"),
        (Booking.objects.exclude(status__in=BOOKING_STATUSES), "rendez-vous dont le statut est inconnu"),
        (OutboundEmail.objects.exclude(status__in=EMAIL_STATUSES), "e-mails dont le statut est inconnu"),
    ]
    return [f"{label} (identifiants {_ids(rows)})" for rows, label in checks if rows.exists()]


def check_existing_data(apps, schema_editor):
    problems = invalid_rows(apps)
    if problems:
        raise RuntimeError(
            "Mise à jour arrêtée avant d'ajouter les contrôles en base : des données existantes ne respectent pas les "
            "règles. Cette étape n'a modifié aucune donnée. À corriger d'abord : "
            + " ; ".join(problems)
            + ". Corrigez ces lignes (fiche du professeur, ou avec l'aide du support), puis relancez la mise à jour."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0044_alerte_echecs_connexion"),
    ]

    operations = [
        migrations.RunPython(check_existing_data, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="booking",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", BOOKING_STATUSES)),
                name="booking_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="outboundemail",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", EMAIL_STATUSES)),
                name="outbound_email_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="teacher",
            constraint=models.CheckConstraint(
                condition=models.Q(("default_duration__gte", DURATION_MIN), ("default_duration__lte", DURATION_MAX)),
                name="teacher_default_duration_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="teacher",
            constraint=models.CheckConstraint(
                condition=models.Q(("digest_hour__lte", 23)),
                name="teacher_digest_hour_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="weeklyavailability",
            constraint=models.CheckConstraint(
                condition=models.Q(("weekday__lte", 6)), name="weekly_weekday_valid"
            ),
        ),
    ]
