"""Contrôle d'accès de l'administration (EF-11, ENF-04).

Le contrôle est fait ICI, côté serveur, à chaque requête : masquer un lien dans un menu ne protège rien, c'est le
décorateur qui refuse l'accès.

Version 1.4.0 : l'administration se règle élément par élément dans le profil du compte (core.models.ADMIN_ELEMENTS) :
fiches des professeurs, comptes des agents, réglages du site, données personnelles. Chaque vue dit l'élément dont elle
dépend :

    @admin_access("teachers_admin")          # page : Lecture suffit pour l'afficher, Modification pour l'envoyer
    def ma_vue(request): ...

    @admin_access("teachers_admin", write=True)   # action : Modification, même pour l'afficher

    @admin_access(None)                      # accueil, guides : n'importe quel élément en Lecture

    @administrator_required                  # réservé à l'administrateur (profils, textes, annuaire, « Voir comme »)

En Lecture, `request.admin_readonly` est vrai : la page s'affiche sans ses boutons d'enregistrement (common.page), et
tout envoi est refusé ici.
"""

from functools import wraps

from django.shortcuts import render

from core import permissions, security

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def refuse(request):
    """Réponse « 403 Interdit » de l'administration, notée au journal de sécurité."""
    # Une tentative d'accès refusée est un événement de sécurité à garder en mémoire. On limite le nombre de lignes
    # écrites (20 par quart d'heure et par personne) : un agent qui actualise la page en boucle ne doit pas remplir
    # le journal.
    if security.allow(f"admin-denied:{request.user.pk}", 20, 900):
        security.log_event("admin_access_denied", request, user=request.user, path=request.path[:200])
    return render(request, "administration/admin_forbidden.html", status=403)


def in_preview(request):
    """Vrai pendant un aperçu « Voir comme » (core.preview) : request.user est alors la cible."""
    return getattr(request, "preview_real_user", None) is not None


def admin_access(element, write=False, post_reads=False):
    """Réserve une vue aux agents qui ont l'élément `element` de l'administration (None : n'importe lequel).

    - GET, HEAD : Lecture suffit (Modification si `write`) ; la page sait par `request.admin_readonly` qu'elle est en
      lecture seule ;
    - POST (et toute méthode qui modifie) : Modification, sauf `post_reads` (un POST qui ne fait que lire, comme un
      export demandé par formulaire : Lecture suffit).
    """

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if element is None:
                allowed = permissions.can_enter_administration(user)
                readonly = False
            else:
                level = permissions.admin_level(user, element)
                writes = level == permissions.Level.WRITE
                needs_write = write or (request.method in WRITE_METHODS and not post_reads)
                allowed = writes if needs_write else level != permissions.Level.NONE
                readonly = not writes
            if not allowed:
                return refuse(request)
            # « Voir comme » (version 1.4.1) : l'administration de la cible s'affiche, toujours en consultation seule
            # (core.preview refuse de toute façon tout envoi et toute écriture en base).
            request.admin_readonly = readonly or in_preview(request)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def administrator_required(view):
    """Répond « 403 Interdit » à tout utilisateur qui n'est pas un administrateur actif.

    Les personnes non connectées n'arrivent jamais jusqu'ici : l'intergiciel
    core.middleware.StaffAreaMiddleware les renvoie vers la page de connexion avant la vue.
    Par prudence, ce décorateur refuse aussi l'accès si cet intergiciel venait à être retiré.
    """

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not permissions.is_admin(request.user):
            return refuse(request)
        request.admin_readonly = False
        return view(request, *args, **kwargs)

    return wrapper


def manageable_or_refused(request, account):
    """Réponse 403 si l'agent connecté ne peut pas gérer ce compte (core.permissions.can_manage_account, version
    1.4.0 : un gestionnaire ne touche ni à son propre compte, ni aux administrateurs, ni au DPO), sinon None."""
    if permissions.can_manage_account(request.user, account):
        return None
    return refuse(request)
