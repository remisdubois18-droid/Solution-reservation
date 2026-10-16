"""Réinitialisation de la double authentification d'un compte, en ligne de commande.

Usage :
    python manage.py resetmfa --email prenom.nom@exemple.fr

À quoi ça sert : un administrateur qui perd son téléphone ne peut plus se connecter, et personne
d'autre n'est là pour réinitialiser son compte depuis l'espace d'administration. Cette commande,
lancée sur le serveur par la personne qui l'exploite, règle ce cas. Elle lève aussi un éventuel
verrouillage. Son mot de passe n'est pas modifié.

Compte local : à la connexion suivante, la personne active une nouvelle double authentification
(code QR). Compte de l'annuaire de la collectivité : un e-mail d'activation lui est envoyé aussitôt ;
elle suit le lien, saisit le mot de passe de sa session puis active une nouvelle double authentification.
Compte Microsoft de la collectivité : de même, le lien d'activation mène à la connexion Microsoft, puis au
nouveau téléphone. Dans tous les cas, les codes de secours de la personne sont supprimés.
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
        activation_sent = services.reset_mfa(user)
        services.unlock(user)
        self.stdout.write(self.style.SUCCESS(f"Double authentification réinitialisée pour {user.email}."))
        if user.is_local:
            self.stdout.write("La personne activera une nouvelle double authentification à sa prochaine connexion.")
        elif user.auth_source == StaffUser.AuthSource.OIDC:
            if activation_sent:
                self.stdout.write(
                    f"Compte Microsoft : un e-mail d'activation a été envoyé à {user.email}. La personne s'y "
                    "connectera avec son compte Microsoft, puis activera une nouvelle double authentification."
                )
            else:
                self.stdout.write(
                    self.style.WARNING(
                        "Compte Microsoft, mais la connexion par le compte Microsoft est désactivée sur ce serveur : "
                        "aucun e-mail d'activation n'a été envoyé. Repassez ce compte en local depuis "
                        "l'administration, ou renvoyez l'e-mail d'activation une fois la fonction réactivée."
                    )
                )
        elif activation_sent:
            self.stdout.write(
                f"Compte de l'annuaire : un e-mail d'activation a été envoyé à {user.email}. La personne y "
                "saisira le mot de passe de sa session, puis activera une nouvelle double authentification."
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    "Compte de l'annuaire, mais la connexion par l'annuaire est désactivée sur ce serveur : "
                    "aucun e-mail d'activation n'a été envoyé. Repassez ce compte en local depuis "
                    "l'administration, ou renvoyez l'e-mail d'activation une fois la fonction réactivée."
                )
            )
