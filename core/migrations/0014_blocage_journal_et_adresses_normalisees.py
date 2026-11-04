# Données personnelles (corrections de l'audit, chantier conformité) :
#
# 1. Nouveau réglage « conservation des adresses bloquées » (audit rgpd-donnees#5) : 12 mois par défaut. La purge de
#    nuit retire ensuite les ADRESSES de la liste de blocage plus anciennes (les domaines restent). Retour arrière :
#    RemoveField (la purge du code précédent ne les retirait pas).
# 2. Nouveau type d'accès « Liste de blocage (adresses) » du journal des consultations (audit rgpd-donnees#9) :
#    changement de la liste des choix seulement (aucune colonne). Au retour arrière, les lignes de ce type restent
#    lisibles (valeur affichée telle quelle).
# 3. Étape de données (audit rgpd-donnees#7) : une adresse corrigée par un agent était seulement mise en minuscules,
#    alors que la réservation l'enregistre sous sa forme normalisée (Unicode NFKC, domaine accentué en ASCII) ; la
#    recherche d'effacement par adresse ne la trouvait pas. Les adresses des rendez-vous non anonymisés sont remises
#    sous cette forme. Retour arrière : rien à défaire (la forme normalisée désigne la même boîte aux lettres).

import unicodedata

import django.core.validators

from django.db import migrations, models


def _ascii_domain(domain):
    # Copie de core.services.blocklist._ascii_domain (une migration ne dépend pas du code, qui peut changer).
    domain = domain.strip().rstrip(".")
    try:
        return domain.encode("idna").decode("ascii")
    except UnicodeError:
        return domain


def normalize_email(value):
    # Copie de core.services.blocklist.normalize_email.
    text = unicodedata.normalize("NFKC", value or "").strip().lower()
    local, at, domain = text.rpartition("@")
    if not at:
        return text
    return f"{local}@{_ascii_domain(domain)}"


def normalize_booking_emails(apps, schema_editor):
    Booking = apps.get_model("core", "Booking")
    rows = Booking.objects.filter(anonymized_at__isnull=True).exclude(email="").values_list("pk", "email")
    for pk, email in rows.iterator():
        normalized = normalize_email(email)
        if normalized != email:
            Booking.objects.filter(pk=pk).update(email=normalized)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0013_declaration_accessibilite_et_delegue"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="blocklist_retention_months",
            field=models.PositiveSmallIntegerField(
                db_default=12,
                default=12,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(120),
                ],
                verbose_name="conservation des adresses bloquées (mois)",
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
                    ("mail", "File des e-mails"),
                    ("privacy_search", "Recherche d'une personne (RGPD)"),
                    ("access_extract", "Extrait pour une demande d'accès (RGPD)"),
                    ("erasure", "Effacement à la demande (RGPD)"),
                    ("blocklist", "Liste de blocage (adresses)"),
                ],
                max_length=16,
                verbose_name="type d'accès",
            ),
        ),
        migrations.RunPython(normalize_booking_emails, migrations.RunPython.noop),
    ]
