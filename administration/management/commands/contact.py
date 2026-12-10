"""Coordonnées du conservatoire affichées aux familles (Réglages, « Établissement et contact »).

Usage :
    python manage.py contact                                   affiche l'e-mail et le téléphone enregistrés
    python manage.py contact --email ADRESSE --telephone NUM   les enregistre (une option absente : valeur gardée ;
                                                               une option vide : coordonnée retirée)

Sortie (deux lignes, lues par deploy/assistant.sh et deploy/desinstaller.sh) :
    email=…
    telephone=…

L'assistant d'installation les demande avec ses autres questions : sans elles, les familles bloquées en ligne ne
sauraient pas comment joindre le conservatoire (contrôle resco.W201 de core/checks.py). Les mêmes règles que la page
des réglages s'appliquent, et le changement est noté au journal de sécurité (événement `admin_settings_updated`).
"""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from administration.forms_admin import PHONE_PATTERN
from core.models import SiteSettings
from core.security import log_event

FIELDS = (("email", "contact_email"), ("telephone", "contact_phone"))


def clean_email(value):
    value = value.strip()
    if value:
        try:
            validate_email(value)
        except ValidationError as exc:
            raise CommandError(f"Adresse e-mail de contact invalide : {value}") from exc
    return value


def clean_phone(value):
    value = " ".join(value.split())
    if value and not PHONE_PATTERN.match(value):
        raise CommandError(f"Téléphone de contact invalide : {value} (par exemple 04 70 00 00 00).")
    return value


class Command(BaseCommand):
    help = "Affiche ou enregistre l'e-mail et le téléphone de contact du conservatoire (affichés aux familles)."

    def add_arguments(self, parser):
        parser.add_argument("--email", help="e-mail de contact (vide : retiré)")
        parser.add_argument("--telephone", help="téléphone de contact (vide : retiré)")

    def handle(self, *args, **options):
        new = {}
        if options["email"] is not None:
            new["contact_email"] = clean_email(options["email"])
        if options["telephone"] is not None:
            new["contact_phone"] = clean_phone(options["telephone"])
        pk = SiteSettings.load().pk  # la ligne existe (installation neuve : créée ici)
        with transaction.atomic():
            site = SiteSettings.objects.select_for_update().get(pk=pk)
            changes = {
                field: {"old": getattr(site, field), "new": value}
                for field, value in new.items()
                if getattr(site, field) != value
            }
            if changes:
                for field, change in changes.items():
                    setattr(site, field, change["new"])
                site.save(update_fields=[*changes, "updated_at"])
                log_event("admin_settings_updated", changes=changes, source="contact")
        for option, field in FIELDS:
            self.stdout.write(f"{option}={getattr(site, field)}")
