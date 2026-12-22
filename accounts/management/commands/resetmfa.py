"""Réinitialisation de la double authentification d'un compte, en ligne de commande.

Usage :
    python manage.py resetmfa --email prenom.nom@exemple.fr

À quoi ça sert : un administrateur qui perd son téléphone ne peut plus se connecter, et personne
d'autre n'est là pour réinitialiser son compte depuis l'espace d'administration. Cette commande,
lancée sur le serveur par la personne qui l'exploite, règle ce cas. Elle lève aussi un éventuel
verrouillage. Son mot de passe n'est pas modifié.

Compte local : un e-mail d'activation lui est envoyé aussitôt ; elle suit le lien, saisit son mot de passe, puis
active une nouvelle double authentification (code QR). Le mot de passe seul ne suffit pas : quelqu'un qui le
connaîtrait (téléphone volé avec le mot de passe enregistré, faux site) prendrait sinon le compte avant l'agent.
Si les e-mails ne partent pas, l'option --mot-de-passe-suffit permet, pendant RESET_ENROLLMENT_HOURS heures,
d'activer le nouveau téléphone avec le seul mot de passe, à la connexion suivante (à réserver à ce cas, après avoir
vérifié l'identité de la personne).
Compte de l'annuaire de la collectivité : un e-mail d'activation lui est envoyé aussitôt ; elle suit le lien,
saisit le mot de passe de sa session puis active une nouvelle double authentification.
Compte Microsoft de la collectivité : de même, le lien d'activation mène à la connexion Microsoft, puis au
nouveau téléphone. Dans tous les cas, les codes de secours de la personne sont supprimés.
"""

from django.core.management.base import BaseCommand, CommandError

from accounts import services
from accounts.authentication import RESET_ENROLLMENT_HOURS, open_password_enrollment
from core.models import StaffUser


class Command(BaseCommand):
    help = "Supprime la double authentification d'un compte (téléphone perdu) et le débloque."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Adresse e-mail du compte.")
        parser.add_argument(
            "--mot-de-passe-suffit",
            action="store_true",
            dest="password_enough",
            help=(
                f"Compte local : pendant {RESET_ENROLLMENT_HOURS} heures, le mot de passe seul suffit pour activer le "
                "nouveau téléphone, sans le lien envoyé par e-mail. À réserver au cas où les e-mails ne partent pas, "
                "après avoir vérifié l'identité de la personne."
            ),
        )

    def handle(self, *args, **options):
        email = options["email"].strip()
        user = StaffUser.objects.filter(email__iexact=email).first()
        if user is None:
            raise CommandError("Aucun compte ne correspond à cette adresse e-mail.")
        if options["password_enough"] and not user.is_local:
            raise CommandError("L'option --mot-de-passe-suffit ne concerne que les comptes locaux.")
        activation_sent = services.reset_mfa(user)
        services.unlock(user)
        self.stdout.write(self.style.SUCCESS(f"Double authentification réinitialisée pour {user.email}."))
        if user.is_local:
            if options["password_enough"]:
                open_password_enrollment(user, RESET_ENROLLMENT_HOURS, source="resetmfa")
                self.stdout.write(
                    f"Pendant {RESET_ENROLLMENT_HOURS} heures, la personne peut se connecter avec son mot de passe et "
                    "activer aussitôt une nouvelle double authentification (code QR)."
                )
            if activation_sent:
                self.stdout.write(
                    f"Un e-mail d'activation a été envoyé à {user.email} : la personne y ouvrira le lien, saisira son "
                    "mot de passe, puis activera une nouvelle double authentification."
                )
            elif not options["password_enough"]:
                self.stdout.write(
                    self.style.WARNING(
                        "Compte désactivé : aucun e-mail d'activation n'a été envoyé. Réactivez-le depuis "
                        "l'administration, puis, sur sa fiche, cliquez sur « Envoyer le lien d'activation du "
                        "téléphone » (ou sur « Renvoyer l'invitation » s'il n'a pas encore choisi son mot de passe)."
                    )
                )
            if not options["password_enough"]:
                self.stdout.write(
                    "Si les e-mails ne partent pas : relancez cette commande avec --mot-de-passe-suffit (le mot de "
                    f"passe seul suffira pendant {RESET_ENROLLMENT_HOURS} heures pour activer le nouveau téléphone)."
                )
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
                        "l'administration ; ou, une fois la fonction réactivée, cliquez sur « Renvoyer "
                        "l'invitation » sur sa fiche."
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
                    "l'administration ; ou, une fois la fonction réactivée, cliquez sur « Renvoyer l'invitation » "
                    "sur sa fiche."
                )
            )
