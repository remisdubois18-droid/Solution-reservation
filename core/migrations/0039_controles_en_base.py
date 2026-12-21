"""Contrôles en base (audit MET-05) : durée habituelle d'un professeur entre 5 et 240 minutes, heure du récapitulatif
entre 0 et 23, jour d'un horaire habituel entre 0 (lundi) et 6 (dimanche), statut connu pour un rendez-vous et pour un
e-mail de la file.

Aller : les données sont d'abord relues. Si une ligne ne respecte pas l'une de ces règles (valeur saisie hors de
l'application : import, script, correction à la main), la migration S'ARRÊTE avant de rien changer et dit quelles
lignes corriger ; aucune donnée n'est modifiée à la place de l'exploitant. Retour : les contraintes sont retirées,
rien d'autre ne change.
"""

from django.db import migrations, models
from django.db.models import Q

BOOKING_STATUSES = ["confirmed", "attended", "absent", "cancelled", "pending", "claim"]
EMAIL_STATUSES = ["pending", "sent", "failed", "cancelled"]


def invalid_rows(apps):
    """[(description de la règle, [identifiants des lignes fautives])] pour chaque règle non respectée."""
    Teacher = apps.get_model("core", "Teacher")
    WeeklyAvailability = apps.get_model("core", "WeeklyAvailability")
    Booking = apps.get_model("core", "Booking")
    OutboundEmail = apps.get_model("core", "OutboundEmail")
    checks = [
        (
            "professeur (core_teacher) : durée habituelle hors de 5 à 240 minutes",
            Teacher.objects.filter(Q(default_duration__lt=5) | Q(default_duration__gt=240)),
        ),
        ("professeur (core_teacher) : heure du récapitulatif après 23", Teacher.objects.filter(digest_hour__gt=23)),
        (
            "horaire habituel (core_weeklyavailability) : jour après 6 (dimanche)",
            WeeklyAvailability.objects.filter(weekday__gt=6),
        ),
        ("rendez-vous (core_booking) : statut inconnu", Booking.objects.exclude(status__in=BOOKING_STATUSES)),
        (
            "e-mail de la file (core_outboundemail) : statut inconnu",
            OutboundEmail.objects.exclude(status__in=EMAIL_STATUSES),
        ),
    ]
    found = []
    for label, queryset in checks:
        ids = list(queryset.order_by("pk").values_list("pk", flat=True)[:20])
        if ids:
            found.append((label, ids))
    return found


def check_data(apps, schema_editor):
    found = invalid_rows(apps)
    if found:
        lines = "\n".join(f"- {label} : identifiant(s) {', '.join(map(str, ids))}" for label, ids in found)
        raise RuntimeError(
            "Migration core.0039 arrêtée : des données ne respectent pas les contrôles qui vont être ajoutés en base. "
            "Rien n'a été modifié. Corrigez ces lignes (20 au plus par règle sont citées), puis relancez la mise à "
            f"jour :\n{lines}"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0038_dpo_sans_agenda"),
    ]

    operations = [
        migrations.RunPython(check_data, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="teacher",
            constraint=models.CheckConstraint(
                condition=Q(default_duration__gte=5, default_duration__lte=240),
                name="teacher_default_duration_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="teacher",
            constraint=models.CheckConstraint(condition=Q(digest_hour__lte=23), name="teacher_digest_hour_bounds"),
        ),
        migrations.AddConstraint(
            model_name="weeklyavailability",
            constraint=models.CheckConstraint(condition=Q(weekday__lte=6), name="weekly_weekday_bounds"),
        ),
        migrations.AddConstraint(
            model_name="booking",
            constraint=models.CheckConstraint(condition=Q(status__in=BOOKING_STATUSES), name="booking_status_valid"),
        ),
        migrations.AddConstraint(
            model_name="outboundemail",
            constraint=models.CheckConstraint(condition=Q(status__in=EMAIL_STATUSES), name="outbound_email_status_valid"),
        ),
    ]
