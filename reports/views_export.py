"""Export complet des données (EF-22), réservé aux administrateurs.

Le fichier contient des données personnelles de mineurs (noms, e-mails, téléphones) : l'accès est donc
- limité au rôle Administrateur (contrôlé ici, côté serveur) ;
- déclenché par un POST protégé par le jeton CSRF (un lien ou un aperçu de messagerie ne peut rien télécharger) ;
- journalisé dans le journal de sécurité (« export_all ») et dans le journal des consultations (core/access_log.py) ;
- limité en fréquence (5 exports par heure et par administrateur) ;
- précédé d'une double authentification de moins de 5 minutes (accounts/recent_proof.py : la connexion, ou le code de
  l'application ressaisi sur la page), comme l'extrait des données d'une seule famille : un poste resté ouvert ne
  suffit pas pour tout télécharger.
La même fonction existe en ligne de commande : python manage.py export_data (reports/management/commands).
"""

from django.http import HttpResponseForbidden
from django.views.decorators.http import require_http_methods

from accounts import recent_proof
from core import access_log, security
from core.models import StaffUser
from reports import csvutil, fulldump
from reports.access import export_required, page, too_many_requests
from reports.forms import ExportForm

EXPORT_LIMIT = 5
EXPORT_WINDOW = 3600


@export_required
@require_http_methods(["GET", "POST"])
def export_all(request):
    """GET : page d'avertissement et choix du format. POST : téléchargement du fichier.

    Le fichier contient les coordonnées des familles : le rôle Administrateur ne suffit pas, il faut aussi
    l'habilitation « toutes les coordonnées » (EF-11 : l'accès aux coordonnées est une habilitation distincte).
    """
    if request.user.contacts_scope != StaffUser.ContactsScope.ALL:
        security.log_event("export_all_refused", request, user=request.user)
        return HttpResponseForbidden(
            "L'export complet contient les coordonnées des familles : il demande l'habilitation "
            "« Toutes les coordonnées ». Un administrateur peut l'accorder à votre compte."
        )
    needs_code = not recent_proof.is_recent(request)
    if request.method == "POST":
        form = ExportForm(request.POST, needs_code=needs_code)
        if form.is_valid() and _code_accepted(request, form):
            refused = too_many_requests(request, "export-all", EXPORT_LIMIT, EXPORT_WINDOW)
            if refused is not None:
                return refused
            return _download(request, form.cleaned_data["format"])
    else:
        form = ExportForm(needs_code=needs_code)
    context = {
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "needs_code": needs_code,
        "can_enter_code": recent_proof.can_enter_code(request.user),
    }
    return page(request, "reports/export_all.html", "export_all", context)


def _code_accepted(request, form):
    """Code ressaisi (si la dernière double authentification est trop ancienne) ; ajoute l'erreur au formulaire."""
    if "code" not in form.fields:
        return True
    result = recent_proof.check_code(request, form.cleaned_data["code"], "export_all")
    if result == recent_proof.OK:
        return True
    form.add_error("code", recent_proof.CODE_MESSAGES[result])
    return False


def _download(request, export_format):
    # Journal d'abord : même si la fabrication du fichier échouait, la demande reste tracée.
    security.log_event("export_all", request, user=request.user, format=export_format)
    data = fulldump.collect()
    # Journal des consultations : les rendez-vous exportés (au-delà de 500, leur nombre seulement).
    access_log.record(request, access_log.Kind.EXPORT, [row["reference"] for row in data["bookings"]])
    stamp = fulldump.stamp()
    if export_format == "json":
        author = f"{request.user.full_name} <{request.user.email}>"
        content = fulldump.build_json(data, author)
        name = csvutil.file_name("resco-export-complet", stamp, extension="json")
        return csvutil.attachment(content, name, "application/json; charset=utf-8")
    name = csvutil.file_name("resco-export-complet", stamp, "csv", extension="zip")
    return csvutil.attachment(fulldump.build_zip(data), name, "application/zip")
