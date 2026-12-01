"""Page « Lien avec Outlook » d'un professeur (menu « Mon compte ») et page d'aide pas à pas (core/services/outlook.py).

- Ouverte au professeur lui-même : son compte Professeur, ou un compte rattaché à lui qui utilise son adresse de
  notification (core.services.mail.represents). Un autre agent lit une explication : l'administrateur règle l'adresse
  d'un professeur depuis sa fiche (administration/views_teachers.py).
- Rien ne désigne un autre professeur dans l'adresse : on ne peut agir que sur sa propre adresse d'abonnement.
- Modifications en POST (jeton CSRF), limitées comme les autres actions des agents, notées au journal de sécurité
  sans l'adresse. « Changer d'adresse » et « Couper le lien avec Outlook » passent par une page de confirmation (GET),
  sans script : l'abonnement déjà ajouté dans Outlook cesse alors de se mettre à jour.
- La page « Aide Outlook pas à pas » est ouverte à tous les agents (l'administrateur y renvoie depuis les Réglages et
  la fiche du professeur).

Noms retenus par le propriétaire (version 0.7.0-rc2, noms 14, 15 et 32) : « Lien avec Outlook », « Couper le lien avec
Outlook », « Aide Outlook pas à pas ».
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from core import security
from core.models import SiteSettings, Teacher
from core.services import mail, outlook
from staff.common import message_page, too_many_actions


def own_teacher(user):
    """Professeur que ce compte représente (lui-même), ou None."""
    if not user.teacher_id:
        return None
    teacher = Teacher.objects.filter(pk=user.teacher_id).first()
    return teacher if teacher is not None and mail.represents(user, teacher) else None


def invitation_state(teacher, site):
    """Ce que reçoit ce professeur quand les invitations sont activées : "on", ou la raison pour laquelle rien ne part
    ("no_each_event" : pas d'e-mail à chaque événement ; "no_address" : pas d'adresse acceptée)."""
    if not teacher.notify_each_event:
        return "no_each_event"
    if not mail.teacher_address(teacher, site):
        return "no_address"
    return "on"


def _refused(request):
    security.log_event("staff_action_refused", request, user=request.user, action="outlook")
    return message_page(
        request,
        403,
        "Action non autorisée",
        "Seul le professeur règle son lien avec Outlook. L'administrateur peut aussi le faire depuis la fiche du "
        "professeur.",
        nav_section="",
    )


@require_http_methods(["GET", "HEAD", "POST"])
def outlook_link(request):
    teacher = own_teacher(request.user)
    site = SiteSettings.load()
    if request.method == "POST":
        if teacher is None:
            return _refused(request)
        limited = too_many_actions(request)
        if limited:
            return limited
        action = request.POST.get("action")
        if action == "creer":
            _create(request, teacher, site)
        elif action == "personnels":
            _set_personal(request, teacher, request.POST.get("include_personal") == "on")
        return redirect("staff:outlook")
    feed = outlook.feed_of(teacher) if teacher is not None else None
    context = {
        "nav_section": "",
        "teacher": teacher,
        "feed": feed,
        "feed_url": outlook.feed_url(feed) if feed is not None else "",
        "feed_enabled": outlook.feed_enabled(site),
        "invitations_enabled": outlook.invitations_enabled(site),
        "student_names": site.outlook_student_names,
        "invitation_state": invitation_state(teacher, site) if teacher is not None else "",
    }
    return render(request, "staff/outlook.html", context)


def _create(request, teacher, site):
    if not outlook.feed_enabled(site):
        messages.error(request, "L'abonnement d'agenda n'est pas activé. L'administrateur peut l'activer.")
        return
    if outlook.feed_of(teacher) is not None:
        messages.info(request, "Votre adresse d'abonnement existe déjà : la voici.")
        return
    outlook.issue_feed(teacher)
    security.log_event("outlook_feed_created", request, user=request.user, teacher=teacher.pk)
    messages.success(request, "Votre adresse d'abonnement est prête. Copiez-la dans Outlook (voir l'aide).")


def _set_personal(request, teacher, include):
    feed = outlook.feed_of(teacher)
    if feed is None:
        messages.error(request, "Créez d'abord votre adresse d'abonnement.")
        return
    if feed.include_personal != include:
        feed.include_personal = include
        feed.save(update_fields=["include_personal"])
        security.log_event(
            "outlook_feed_updated", request, user=request.user, teacher=teacher.pk, include_personal=include
        )
    messages.success(
        request,
        "Vos créneaux personnels apparaîtront dans Outlook."
        if include
        else "Vos créneaux personnels n'apparaîtront plus dans Outlook.",
    )


@require_http_methods(["GET", "HEAD", "POST"])
def outlook_renew(request):
    """« Changer d'adresse » : confirmation (GET), puis nouvelle adresse (POST) ; l'ancienne ne répond plus."""
    return _confirmed_action(request, renew=True)


@require_http_methods(["GET", "HEAD", "POST"])
def outlook_revoke(request):
    """« Couper le lien avec Outlook » : confirmation (GET), puis suppression de l'adresse d'abonnement (POST)."""
    return _confirmed_action(request, renew=False)


def _confirmed_action(request, renew):
    teacher = own_teacher(request.user)
    if teacher is None:
        if request.method == "POST":
            return _refused(request)
        return redirect("staff:outlook")
    feed = outlook.feed_of(teacher)
    if feed is None:
        if request.method == "POST":
            messages.info(request, "Vous n'avez pas d'adresse d'abonnement.")
        return redirect("staff:outlook")
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        if renew:
            if not outlook.feed_enabled():
                messages.error(request, "L'abonnement d'agenda n'est pas activé. L'administrateur peut l'activer.")
                return redirect("staff:outlook")
            outlook.issue_feed(teacher)
            security.log_event("outlook_feed_renewed", request, user=request.user, teacher=teacher.pk)
            messages.success(
                request,
                "Votre nouvelle adresse est prête. Dans Outlook, supprimez l'ancien calendrier, puis ajoutez celui-ci.",
            )
        else:
            outlook.revoke_feed(teacher)
            security.log_event("outlook_feed_revoked", request, user=request.user, teacher=teacher.pk)
            messages.success(
                request,
                "Le lien avec Outlook est coupé\u00a0: votre adresse d'abonnement ne fonctionne plus. Dans Outlook, "
                "vous pouvez supprimer ce calendrier.",
            )
        return redirect("staff:outlook")
    return render(request, "staff/outlook_confirm.html", {"nav_section": "", "renew": renew})


@require_safe
def outlook_help(request):
    site = SiteSettings.load()
    return render(
        request,
        "staff/outlook_help.html",
        {
            "nav_section": "",
            "feed_enabled": outlook.feed_enabled(site),
            "invitations_enabled": outlook.invitations_enabled(site),
            "is_teacher": own_teacher(request.user) is not None,
        },
    )
