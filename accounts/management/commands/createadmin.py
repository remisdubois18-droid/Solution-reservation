"""Création du premier administrateur (ou d'un administrateur de secours).

Usage :
    python manage.py createadmin --email prenom.nom@exemple.fr --nom "Prénom Nom"

Le mot de passe n'est JAMAIS passé en argument de la ligne de commande (il resterait
visible dans l'historique du terminal et dans la liste des processus). Il est :
- lu dans la variable d'environnement RESCO_ADMIN_PASSWORD (pratique pour un script) ; sinon
- demandé de façon interactive, sans écho, avec confirmation.

Le mot de passe doit respecter les règles de l'établissement (AUTH_PASSWORD_VALIDATORS).
La double authentification n'est pas configurée ici : l'administrateur l'active lui-même,
à sa première connexion, en scannant un code QR (voir accounts/views.py, mfa_setup). Le compte étant préparé sur le
serveur (preuve plus forte qu'un e-mail, et la messagerie n'est peut-être pas encore réglée à l'installation), son
mot de passe seul suffit pour cette première activation pendant FIRST_ADMIN_ENROLLMENT_DAYS jours
(StaffUser.password_enrollment_until) ; ensuite, la page de connexion lui envoie un lien d'activation par e-mail.
"""

import getpass
import os

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from accounts.authentication import FIRST_ADMIN_ENROLLMENT_DAYS, open_password_enrollment
from core import security
from core.models import StaffUser

PASSWORD_ENV = "RESCO_ADMIN_PASSWORD"


class Command(BaseCommand):
    help = "Crée un compte administrateur (la double authentification sera activée à la première connexion)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Adresse e-mail (identifiant de connexion).")
        parser.add_argument("--nom", required=True, help="Nom complet affiché, par exemple « Camille Durand ».")

    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        full_name = options["nom"].strip()
        try:
            validate_email(email)
        except ValidationError:
            raise CommandError("Cette adresse e-mail n'est pas valide.") from None
        if not full_name:
            raise CommandError("Le nom ne peut pas être vide.")
        if StaffUser.objects.filter(email__iexact=email).exists():
            raise CommandError("Un compte existe déjà avec cette adresse e-mail.")

        password = self.read_password()
        # Candidat « en mémoire » (non enregistré) : permet de refuser un mot de passe proche de l'e-mail ou du nom.
        candidate = StaffUser(email=email, full_name=full_name)
        try:
            password_validation.validate_password(password, candidate)
        except ValidationError as error:
            raise CommandError("Mot de passe refusé : " + " ".join(error.messages)) from None

        user = StaffUser.objects.create_user(
            email=email,
            password=password,
            full_name=full_name,
            role=StaffUser.Role.ADMIN,
            contacts_scope=StaffUser.ContactsScope.ALL,
            all_teachers=True,
            is_active=True,
        )
        open_password_enrollment(user, FIRST_ADMIN_ENROLLMENT_DAYS)
        security.log_event("admin_created", None, user=user, source="createadmin")
        self.stdout.write(self.style.SUCCESS(f"Administrateur créé : {user.email}"))
        self.stdout.write(
            f"La double authentification sera activée à sa première connexion, dans les {FIRST_ADMIN_ENROLLMENT_DAYS} "
            "jours : connexion avec cette adresse et ce mot de passe, puis code QR à scanner avec le téléphone."
        )
        self.stdout.write(
            "Passé ce délai, la page de connexion enverra un lien d'activation par e-mail ; si les e-mails ne partent "
            f"pas, lancez sur le serveur : sudo resco-manage resetmfa --email {user.email} --mot-de-passe-suffit "
            "(déjà connecté en root : la même commande sans « sudo »)"
        )

    def read_password(self):
        """Mot de passe de la variable d'environnement, sinon saisie interactive (sans écho)."""
        password = os.environ.get(PASSWORD_ENV)
        if password:
            return password
        try:
            first = getpass.getpass("Mot de passe : ")
            second = getpass.getpass("Mot de passe (confirmation) : ")
        except (EOFError, KeyboardInterrupt):
            raise CommandError(
                f"Saisie impossible. Définissez la variable d'environnement {PASSWORD_ENV} ou lancez la commande "
                "dans un terminal."
            ) from None
        if first != second:
            raise CommandError("Les deux saisies du mot de passe ne sont pas identiques.")
        if not first:
            raise CommandError("Le mot de passe ne peut pas être vide.")
        return first
