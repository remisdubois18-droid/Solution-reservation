"""Réinitialisation de la double authentification d'un compte, en ligne de commande.

Usage :
    python manage.py resetmfa --email prenom.nom@exemple.fr

À quoi ça sert : un administrateur qui perd son téléphone ne peut plus se connecter, et personne
d'autre n'est là pour réinitialiser son compte depuis l'espace d'administration. Cette commande,
lancée sur le serveur par la personne qui l'exploite, règle ce cas. Elle lève aussi un éventuel
verrouillage. À la connexion suivante, la personne active une nouvelle double authentification
(code QR). Son mot de passe n'est pas modifié.
"""

from django.core.management.base import BaseCommand, CommandError

from accounts import services
from core.models import StaffUser


class Command(BaseCommand):
    help = "Supprime la double authentification d'un compte (téléphone perdu) et lève son verrouillage."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Adresse e-mail du compte.")

    def handle(self, *args, **options):
        email = options["email"].strip()
        user = StaffUser.objects.filter(email__iexact=email).first()
        if user is None:
            raise CommandError("Aucun compte ne correspond à cette adresse e-mail.")
        services.reset_mfa(user)
        services.unlock(user)
        self.stdout.write(self.style.SUCCESS(f"Double authentification réinitialisée pour {user.email}."))
        self.stdout.write("La personne activera une nouvelle double authentification à sa prochaine connexion.")
