"""DPO sans agenda (version 1.4.2, choix du propriétaire du 18/12/2026) : ni agenda, ni réservations, ni rapports, ni
journal de sécurité.

Aller : le profil DPO de départ (code « dpo », créé par la migration 0037) passe « Rendez-vous des familles »,
« Disponibilités » et « Statistiques » à Aucun accès, s'il a encore les réglages de la version 1.4.0 (un profil que
l'administrateur a déjà modifié est laissé tel quel). Retour : ces trois réglages reviennent en Lecture (la version
1.4.1 ne connaît pas de profil sans agenda). Aucune colonne ne change.
"""

from django.db import migrations

OLD = dict(bookings="read", availability="read", reports="read")
NEW = dict(bookings="none", availability="none", reports="none")
OLD_DESCRIPTION = "Délégué à la protection des données : demandes des familles, anonymisation, conservation, journaux."
NEW_DESCRIPTION = (
    "Délégué à la protection des données : demandes des familles, anonymisation, conservation, journal des "
    "consultations."
)


def without_agenda(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    # Code « dpo », ou « dpo-2 »… si un profil créé à la main portait déjà « dpo » (migration 0037, free_code).
    Profile.objects.filter(
        code__startswith="dpo", is_admin=False, privacy_admin="write", contacts_scope="all", **OLD
    ).update(**NEW)
    Profile.objects.filter(code="dpo", description=OLD_DESCRIPTION).update(description=NEW_DESCRIPTION)


def back_to_read(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    Profile.objects.filter(code="dpo", is_admin=False, **NEW).update(**OLD)
    # Tout autre profil sans agenda : la version précédente n'en connaît pas.
    Profile.objects.filter(bookings="none").update(bookings="read", availability="read")
    Profile.objects.filter(availability="none").update(availability="read")
    Profile.objects.filter(code="dpo", description=NEW_DESCRIPTION).update(description=OLD_DESCRIPTION)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0037_profils_administration"),
    ]

    operations = [
        migrations.RunPython(without_agenda, back_to_read),
    ]
