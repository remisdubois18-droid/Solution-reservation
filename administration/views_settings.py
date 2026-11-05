"""Administration : paramètres du site et intégration de la réservation dans un autre site. Règles communes :
administration/views_admin.py.
"""

from collections import Counter

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from administration.common import (
    log,
    page,
    posted_data,
)
from administration.decorators import administrator_required
from administration.forms_admin import (
    SiteSettingsForm,
    settings_snapshot,
    snapshot_changes,
)
from core.models import (
    SiteSettings,
    Teacher,
)
from core.services import mail as mail_service

# ---------------------------------------------------------------------------
# Paramètres du site
# ---------------------------------------------------------------------------


@administrator_required
@require_http_methods(["GET", "POST"])
def site_settings(request):
    form = SiteSettingsForm(posted_data(request), instance=SiteSettings.load())
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        changes = snapshot_changes(form.before, settings_snapshot(saved), form.before.keys())
        if changes:
            log(request, "admin_settings_updated", changes=changes)
            messages.success(request, "Les paramètres sont enregistrés.")
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect("administration:settings")
    return page(
        request,
        "administration/admin_settings.html",
        "settings",
        "Paramètres du site",
        "Ces réglages s'appliquent aussitôt à tout le site\u00a0: réservation, e-mails, conservation des données.",
        form=form,
        refused_teachers=teachers_with_refused_address(),
        domains_in_use=notification_domains_in_use(),
    )


def notification_domains_in_use():
    """Domaines des adresses de notification des professeurs et leur nombre, tant que le réglage des domaines est vide.

    Décision du propriétaire (version 0.4.1) : le réglage est facultatif et reste vide par défaut (les adresses des
    professeurs ne sont pas réservées à la messagerie de la collectivité). Cette liste montre vers quelles messageries
    partent aujourd'hui les noms des élèves, pour aider l'administrateur qui choisit de remplir le réglage. Liste vide
    quand le réglage est rempli (la page liste alors les adresses refusées).
    """
    if mail_service.notification_domains():
        return []
    counts = Counter(
        address.strip().rpartition("@")[2].lower()
        for address in Teacher.objects.exclude(notification_email="").values_list("notification_email", flat=True)
    )
    return [{"domain": domain, "count": count} for domain, count in sorted(counts.items(), key=lambda i: (-i[1], i[0]))]


def teachers_with_refused_address():
    """Professeurs dont l'adresse de notification n'est pas dans les domaines autorisés : rien ne leur est envoyé."""
    domains = mail_service.notification_domains()
    if not domains:
        return []
    teachers = Teacher.objects.exclude(notification_email="").order_by("position", "display_name")
    return [
        {"teacher": teacher, "url": reverse("administration:teacher_edit", kwargs={"pk": teacher.pk})}
        for teacher in teachers
        if not mail_service.domain_allowed(teacher.notification_email, domains)
    ]


# ---------------------------------------------------------------------------
# Intégration dans un autre site
# ---------------------------------------------------------------------------


@administrator_required
@require_safe
def embed(request):
    """Bloc HTML à coller sur n'importe quel site (WordPress, Drupal, Joomla, site statique…)."""
    site_url = settings.RESCO_SITE_URL
    embed_url = site_url + reverse("embed:home")
    script_url = static("public/embed-host.js")
    if not script_url.startswith(("http://", "https://")):
        script_url = site_url + script_url
    snippet = (
        f'<iframe src="{embed_url}" data-resco-embed\n'
        '        title="Réserver un rendez-vous d\'accompagnement musical"\n'
        '        width="100%" height="700" style="border:0"></iframe>\n'
        f'<script src="{script_url}" defer></script>'
    )
    return page(
        request,
        "administration/admin_embed.html",
        "embed",
        "Intégration dans un autre site",
        "Affichez la réservation dans une page de votre site, sans rien installer\u00a0: "
        "il suffit de coller un bloc de code.",
        snippet=snippet,
        embed_url=embed_url,
        standalone_url=site_url + reverse("public:home"),
        origins=SiteSettings.load().allowed_origins(),
    )
