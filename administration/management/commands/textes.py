"""Droit de modifier les textes du site (Réglages → Textes du site), donné ou retiré sur le serveur.

Usage :
    python manage.py textes                          liste les comptes autorisés
    python manage.py textes --autoriser ADRESSE      donne le droit à ce compte (un administrateur actif)
    python manage.py textes --retirer ADRESSE        le lui retire

Sur le serveur, la même chose avec « resco-manage textes … ».

Pourquoi sur le serveur seulement : les textes s'affichent à toutes les familles. Seule la personne qui a la main sur
le serveur choisit qui peut les changer ; aucune page de l'application ne donne ce droit, pas même à un administrateur.
Le droit ne sert qu'à un compte Administrateur (core.permissions.can_edit_texts) : la commande refuse les autres
comptes. Chaque changement est noté au journal de sécurité (événements `texts_editor_granted` et
`texts_editor_revoked`, origine « commande lancée sur le serveur »).
"""

from django.core.management.base import BaseCommand, CommandError

from core.models import StaffUser
from core.security import log_event


def find_account(email):
    email = (email or "").strip()
    user = StaffUser.objects.filter(email__iexact=email).first() if email else None
    if user is None:
        raise CommandError(f"Aucun compte ne correspond à l'adresse « {email} ».")
    return user


class Command(BaseCommand):
    help = "Liste, donne ou retire le droit de modifier les textes du site (Réglages → Textes du site)."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--autoriser", metavar="ADRESSE", help="e-mail du compte administrateur à autoriser")
        group.add_argument("--retirer", metavar="ADRESSE", help="e-mail du compte dont le droit est retiré")

    def handle(self, *args, **options):
        if options["autoriser"] is not None:
            self.grant(find_account(options["autoriser"]))
        elif options["retirer"] is not None:
            self.revoke(find_account(options["retirer"]))
        self.show()

    def grant(self, user):
        if not user.is_active:
            raise CommandError(f"Le compte {user.email} est désactivé : réactivez-le d'abord dans l'administration.")
        if user.role != StaffUser.Role.ADMIN:
            raise CommandError(
                f"Le compte {user.email} n'est pas administrateur ({user.get_role_display().lower()}) : donnez-lui "
                "d'abord le rôle Administrateur dans l'administration (Comptes), puis relancez cette commande."
            )
        if user.can_edit_texts:
            self.stdout.write(f"{user.email} pouvait déjà modifier les textes du site.")
            return
        user.can_edit_texts = True
        user.save(update_fields=["can_edit_texts"])
        log_event("texts_editor_granted", user=user, source="textes")
        self.stdout.write(self.style.SUCCESS(f"{user.email} peut maintenant modifier les textes du site."))
        self.stdout.write(
            "Dans l'application : Administration → Réglages → Textes du site (la page s'ouvre dès le prochain "
            "affichage, sans nouvelle connexion)."
        )

    def revoke(self, user):
        if not user.can_edit_texts:
            self.stdout.write(f"{user.email} n'avait pas le droit de modifier les textes du site.")
            return
        user.can_edit_texts = False
        user.save(update_fields=["can_edit_texts"])
        log_event("texts_editor_revoked", user=user, source="textes")
        self.stdout.write(self.style.SUCCESS(f"{user.email} ne peut plus modifier les textes du site."))

    def show(self):
        accounts = StaffUser.objects.filter(can_edit_texts=True).order_by("email")
        if not accounts:
            self.stdout.write("Aucun compte ne peut modifier les textes du site.")
            self.stdout.write("Pour en autoriser un : resco-manage textes --autoriser prenom.nom@exemple.fr")
            return
        self.stdout.write("Comptes qui peuvent modifier les textes du site :")
        for user in accounts:
            remark = ""
            if not user.is_active:
                remark = " (compte désactivé : sans effet)"
            elif user.role != StaffUser.Role.ADMIN:
                remark = " (n'est plus administrateur : sans effet)"
            self.stdout.write(f"  {user.email}{remark}")
