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

Le fichier est écrit au fil de l'eau dans un fichier temporaire anonyme (sans nom sur le disque, lisible par le seul
service, effacé dès la fin de l'envoi), puis envoyé par morceaux : la mémoire du serveur ne dépend plus du volume
de la base (constat qualite-code-performance#2). Une erreur pendant l'écriture donne une page d'erreur, jamais un
fichier tronqué.
"""

import tempfile

from django.http import FileResponse
from django.views.decorators.http import require_http_methods

from accounts import recent_proof
from core import access_log, security
from core.models import BlockedEmail, DataAccessLog
from reports import csvutil, fulldump
from reports.access import can_export, export_required, page, too_many_requests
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
    if not can_export(request.user):
        security.log_event("export_all_refused", request, user=request.user)
        # Une vraie page de l'espace agents (titre, menu, liens), et non une ligne de texte brut (audit
        # ui-accessibilite#8) ; le lien « Export complet » n'est d'ailleurs plus proposé à ce compte.
        return page(request, "reports/forbidden.html", "", {"missing_contacts": True}, status=403)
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
    stamp = fulldump.stamp()
    handle = tempfile.TemporaryFile()
    try:
        with fulldump.snapshot():
            references, total = fulldump.exported_references(DataAccessLog.MAX_REFERENCES)
            blocked = BlockedEmail.objects.count()
            if export_format == "json":
                author = f"{request.user.full_name} <{request.user.email}>"
                fulldump.write_json_export(handle, author)
            else:
                fulldump.write_zip_export(handle)
        handle.seek(0)
    except BaseException:
        handle.close()
        raise
    # Journal des consultations : les rendez-vous exportés (au-delà de 500, leur nombre seulement).
    access_log.record(request, access_log.Kind.EXPORT, references, count=total)
    # Adresses bloquées, en clair dans l'export (format_version 3, constat EXP-07) : leur nombre, comme sur la page de
    # la liste de blocage (administration/views_blocklist.py).
    access_log.record(request, access_log.Kind.BLOCKLIST, count=blocked)
    if export_format == "json":
        name = csvutil.file_name("rendevo-export-complet", stamp, extension="json")
        return _file_response(handle, name, "application/json; charset=utf-8")
    name = csvutil.file_name("rendevo-export-complet", stamp, "csv", extension="zip")
    return _file_response(handle, name, "application/zip")


def _file_response(handle, name, content_type):
    """Téléchargement envoyé par morceaux depuis le fichier temporaire (fermé, donc effacé, à la fin de l'envoi)."""
    response = FileResponse(handle, as_attachment=True, filename=name, content_type=content_type)
    response["Cache-Control"] = "no-store"
    return response
