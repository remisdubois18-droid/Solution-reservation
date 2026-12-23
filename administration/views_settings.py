"""Administration : réglages du site, une page courte par sujet, et intégration de la réservation dans un autre site.
Règles communes : administration/views_admin.py.

Organisation (choix du propriétaire pour la version 0.7.0-rc2 : « une page courte par sujet, des espaces bien
dédiés ») :
- « Réglages » (/parametres) s'ouvre sur la liste des sujets, chacun avec ses valeurs actuelles ;
- chaque sujet (/parametres/<sujet>) est une page courte avec son propre « Enregistrer » ; les sujets « Conservation
  des données », « Informations aux familles » et « Sécurité des connexions » sont rangés dans « Données et sécurité »
  (/donnees-et-securite/<sujet>) ;
- « Intégration » (/integration) réunit le code à coller et les sites autorisés (son propre « Enregistrer ») ;
- « Formulaire de réservation » (/listes, views_lists.py) est l'espace des listes que les familles remplissent.

Enregistrer un sujet ne touche à AUCUN réglage d'un autre sujet : le formulaire ne contient que les champs du sujet,
et la ligne des réglages est relue sous verrou puis enregistrée avec `update_fields` limité à ces champs (deux
administrateurs qui enregistrent deux sujets en même temps ne s'écrasent pas). Chaque changement est inscrit au
journal de sécurité avec l'avant et l'après (événement `admin_settings_updated`, comme avant le découpage).
"""

from collections import Counter

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from administration.common import log, page
from administration.decorators import admin_access, refuse
from administration.forms_admin import SETTINGS_SUBJECTS, SUBJECTS_BY_KEY, SiteSettingsForm
from core import permissions, site_texts, timeutils
from core.models import BlockedEmail, Instrument, PrivacyRequest, SiteSettings, SiteText, Teacher
from core.services import mail as mail_service

# Sujets des deux espaces, dans l'ordre de leurs listes et de leurs sous-navigations (gabarit admin_base.html).
SETTINGS_SPACE = "reglages"
DATA_SPACE = "donnees"
# Sujets de « Données et sécurité » qui suivent « Données personnelles » (les autres restent à l'administrateur).
PRIVACY_SUBJECTS = ("conservation", "informations")


def subject_url(subject):
    """Adresse de la page d'un sujet (« integration » : la page Intégration, qui montre aussi le code à coller)."""
    if subject.key == "integration":
        return reverse("administration:embed")
    name = "administration:data_settings" if subject.space == DATA_SPACE else "administration:settings_subject"
    return reverse(name, kwargs={"subject": subject.key})


def subject_section(subject):
    """Rubrique surlignée dans la sous-navigation (administration/common.py, ADMIN_TABS)."""
    if subject.key == "integration":
        return "embed"
    prefix = "data" if subject.space == DATA_SPACE else "settings"
    return f"{prefix}-{subject.key}"


# ---------------------------------------------------------------------------
# Enregistrer un sujet
# ---------------------------------------------------------------------------


def subject_form(request, subject):
    """Formulaire d'un sujet : (formulaire, enregistré ?). En POST valide, enregistre ce sujet seulement.

    La ligne des réglages est relue sous verrou : l'avant noté au journal est la valeur réellement remplacée, et
    `update_fields` n'écrit que les colonnes du sujet (et la date de mise à jour).
    """
    if request.method != "POST":
        return SiteSettingsForm(instance=SiteSettings.load(), subject=subject.key), False
    pk = SiteSettings.load().pk  # la ligne existe (installation neuve : créée au premier accès)
    with transaction.atomic():
        site = SiteSettings.objects.select_for_update().get(pk=pk)
        form = SiteSettingsForm(request.POST, instance=site, subject=subject.key)
        if not form.is_valid():
            return form, False
        form.save(commit=False)
        changes = form.changes()
        if changes:
            site.save(update_fields=[*form.tracked, "updated_at"])
            log(request, "admin_settings_updated", changes=changes)
    if changes:
        messages.success(request, f"Les réglages «\u00a0{subject.title}\u00a0» sont enregistrés.")
    else:
        messages.info(request, "Aucune modification à enregistrer.")
    return form, True


def _subject_page(request, subject):
    form, saved = subject_form(request, subject)
    if saved:
        return redirect(subject_url(subject))
    space_title = "Données et sécurité" if subject.space == DATA_SPACE else "Réglages"
    return page(
        request,
        "administration/admin_settings_subject.html",
        subject_section(subject),
        subject.title,
        subject.lead,
        form=form,
        subject=subject,
        back_url=reverse("administration:data_security" if subject.space == DATA_SPACE else "administration:settings"),
        back_label="Toutes les pages de «\u00a0Données et sécurité\u00a0»"
        if subject.space == DATA_SPACE
        else "Tous les réglages",
        space_title=space_title,
        refused_teachers=teachers_with_refused_address() if subject.key == "informations" else [],
        domains_in_use=notification_domains_in_use() if subject.key == "informations" else [],
        accessibility_missing=_accessibility_missing(form) if subject.key == "accessibilite" else [],
    )


def _accessibility_missing(form):
    """Mentions de la déclaration d'accessibilité encore vides (audit ACC-01) : libellé et ancre du champ, pour la
    liste « À compléter » en haut de la page du réglage. Lues dans les réglages enregistrés (relus : après un envoi
    refusé, `form.instance` porte la saisie non enregistrée), donc ce que la page publique affiche vraiment."""
    return [
        {"label": label, "anchor": form[name].auto_id if name in form.fields else ""}
        for name, label in SiteSettings.load().accessibility_missing()
    ]


# Sujet retiré des Réglages (son adresse reste valable pour les favoris) : retour à la liste des sujets, sans rien
# enregistrer, même en POST (page restée ouverte pendant la mise à jour).
RETIRED_SUBJECTS = {
    "outlook": "Le lien avec Outlook n'existe plus\u00a0: il n'y a rien à régler.",
}


def _subject(key, space):
    subject = SUBJECTS_BY_KEY.get(key)
    if subject is None or subject.space != space or subject.key == "integration":
        raise Http404
    return subject


@admin_access("settings_admin")
@require_http_methods(["GET", "POST"])
def settings_subject(request, subject):
    """Un sujet de l'onglet « Réglages » : Réservation et rappels, Établissement et contact, Déclaration
    d'accessibilité. « Lien avec Outlook » (retiré) : retour à la liste des sujets avec un message."""
    if subject in RETIRED_SUBJECTS:
        messages.info(request, RETIRED_SUBJECTS[subject])
        return redirect("administration:settings")
    return _subject_page(request, _subject(subject, SETTINGS_SPACE))


@admin_access(None)
@require_http_methods(["GET", "POST"])
def data_settings(request, subject):
    """Un sujet de l'onglet « Données et sécurité » : Conservation des données, Informations aux familles, Sécurité
    des connexions.

    Version 1.4.0 : la sécurité des connexions reste à l'administrateur ; la conservation des données et les
    informations aux familles suivent « Données personnelles » (Lecture pour voir, Modification pour enregistrer)."""
    found = _subject(subject, DATA_SPACE)
    if found.key not in PRIVACY_SUBJECTS:
        if not permissions.is_admin(request.user):
            return refuse(request)
    else:
        level = permissions.admin_level(request.user, "privacy_admin")
        if level == permissions.Level.NONE or (request.method == "POST" and level != permissions.Level.WRITE):
            return refuse(request)
        request.admin_readonly = level != permissions.Level.WRITE
    return _subject_page(request, found)


# ---------------------------------------------------------------------------
# Listes des sujets : « Réglages » et « Données et sécurité »
# ---------------------------------------------------------------------------


def _hours(value):
    return f"{value}\u00a0heure{'s' if value > 1 else ''}"


def _plural(count, singular, plural):
    return f"{count}\u00a0{singular if count <= 1 else plural}"


def _subject_now(key, site):
    """Valeurs actuelles d'un sujet, en une ligne (liste des sujets)."""
    if key == "reservation":
        parts = [f"Réservation jusqu'à {site.booking_horizon_days}\u00a0jours à l'avance"]
        if site.booking_min_notice_hours:
            parts.append(f"au moins {_hours(site.booking_min_notice_hours)} avant le rendez-vous")
        parts.append(f"rappel {_hours(site.reminder_hours)} avant" if site.reminder_hours else "aucun rappel")
        confirmation = site.require_email_confirmation
        parts.append("confirmation par e-mail exigée" if confirmation else "sans confirmation par e-mail")
        return " · ".join(parts)
    if key == "etablissement":
        contact = [value for value in (site.contact_phone, site.contact_email) if value]
        return " · ".join([site.organization_name, *contact])
    if key == "integration":
        count = len(site.allowed_origins())
        return _plural(count, "site autorisé", "sites autorisés") if count else "Aucun site autorisé"
    if key == "accessibilite":
        date = timeutils.format_day(site.accessibility_date) if site.accessibility_date else ""
        status = site.get_accessibility_status_display()
        now = f"{status[:1].upper()}{status[1:]}" + (f" · déclaration du {date}" if date else "")
        missing = len(site.accessibility_missing())
        if missing:
            now += " · " + _plural(missing, "mention à compléter", "mentions à compléter")
        return now
    if key == "conservation":
        return (
            f"Données personnelles\u00a0: {site.retention_months}\u00a0mois après le rendez-vous · journaux\u00a0: "
            f"{site.log_retention_months}\u00a0mois"
        )
    if key == "informations":
        dpo = site.dpo_contact or "non renseigné"
        return f"Responsable\u00a0: {site.controller_name} · délégué à la protection des données\u00a0: {dpo}"
    if key == "connexions":
        return (
            f"Déconnexion après {site.staff_idle_minutes}\u00a0minutes sans activité · "
            f"{_plural(site.staff_max_sessions, 'session', 'sessions')} au plus par agent"
        )
    return ""


def _form_entry():
    """« Formulaire de réservation » : l'espace des listes que les familles remplissent (views_lists.py)."""
    items = Instrument.objects.filter(retired=False)
    shown = items.filter(active=True).count()
    withdrawn = items.filter(active=False).count()
    if shown:
        now = _plural(shown, "instrument proposé", "instruments proposés") + " aux familles"
    else:
        now = "Aucun instrument proposé\u00a0: les familles écrivent l'instrument elles-mêmes"
    if withdrawn:
        now += f" · {_plural(withdrawn, 'retiré', 'retirés')} du formulaire"
    return {
        "key": "formulaire",
        "title": "Formulaire de réservation",
        "url": reverse("administration:lists"),
        "description": "Les listes que les familles remplissent en réservant\u00a0: les instruments et leur ordre.",
        "now": now,
    }


def _texts_entry(user):
    """« Textes du site » (administration/views_texts.py) : réservée aux administrateurs qui en ont le droit."""
    if permissions.can_edit_texts(user):
        changed = SiteText.objects.filter(key__in=site_texts.TEXTS).count()
        now = _plural(changed, "texte modifié", "textes modifiés") if changed else "Tous les textes sont ceux d'origine"
    else:
        now = "Il faut le droit «\u00a0Modifier les textes du site\u00a0», dans la fiche de votre compte."
    return {
        "key": "textes",
        "title": "Textes du site",
        "url": reverse("administration:site_texts"),
        "description": (
            "Les titres et les phrases des pages des familles, les e-mails qu'elles reçoivent et les motifs "
            "d'annulation."
        ),
        "now": now,
    }


def _entry(subject, site):
    return {
        "key": subject.key,
        "title": subject.title,
        "url": subject_url(subject),
        "description": subject.description,
        "now": _subject_now(subject.key, site),
    }


OLD_FORM_SENT = (
    "Les réglages ont changé de présentation : chaque sujet a maintenant sa page et son bouton "
    "« Enregistrer ». Rien n'a été enregistré : ouvrez le sujet, puis saisissez de nouveau vos "
    "changements."
)


@admin_access("settings_admin")
@require_http_methods(["GET", "POST"])
def site_settings(request):
    """« Réglages » : la liste des sujets, avec leurs valeurs actuelles (adresse inchangée : /parametres).

    Cette page n'enregistre rien. Un envoi (ancienne page à formulaire unique restée ouverte pendant la mise à jour)
    ramène ici avec un message qui le dit, au lieu d'une page 405 vide ; aucun réglage n'est modifié."""
    if request.method == "POST":
        messages.warning(request, OLD_FORM_SENT)
        return redirect("administration:settings")
    site = SiteSettings.load()
    entries = [_form_entry()] + [_entry(s, site) for s in SETTINGS_SUBJECTS if s.space == SETTINGS_SPACE]
    if permissions.is_admin(request.user):
        entries.append(_texts_entry(request.user))  # textes du site : réservés à l'administrateur (version 1.4.0)
    return page(
        request,
        "administration/admin_settings.html",
        "settings",
        "Réglages",
        "Choisissez un sujet\u00a0: chaque page a son propre bouton «\u00a0Enregistrer\u00a0». Les réglages "
        "s'appliquent aussitôt à tout le site.",
        entries=entries,
    )


NO_FULL_ACCESS = "Réservé au DPO et aux administrateurs qui ont le droit «\u00a0Toutes les coordonnées\u00a0»."


def _requests_now(count):
    return _plural(count, "demande traitée", "demandes traitées") if count else "Aucune demande traitée"


@admin_access(None)
def data_security(request):
    """« Données et sécurité » : demandes des familles, adresses bloquées, journaux, et trois sujets de réglages."""
    access = permissions.admin_access_map(request.user)
    if not (access["settings_admin_read"] or access["privacy_admin_read"]):
        return refuse(request)  # avant la méthode : un agent sans ce droit reçoit toujours 403
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    site = SiteSettings.load()
    full_access = access["privacy_requests"]
    requests_count = PrivacyRequest.objects.count()
    blocked_count = BlockedEmail.objects.count()
    pages = [
        {
            "key": "rgpd",
            "title": "Demandes des familles",
            "url": reverse("administration:rgpd"),
            "description": "Effacer ou remettre une copie des données d'une famille, à sa demande.",
            "now": _requests_now(requests_count) if full_access else NO_FULL_ACCESS,
        },
        {
            "key": "blocklist",
            "title": "Adresses bloquées",
            "url": reverse("administration:blocklist"),
            "description": "Empêcher une adresse e-mail ou un domaine de réserver en ligne.",
            "now": _plural(blocked_count, "adresse ou domaine bloqué", "adresses ou domaines bloqués")
            if blocked_count
            else "Aucune adresse bloquée",
        },
        {
            "key": "access_log",
            "title": "Journal des consultations",
            "url": reverse("administration:access_log"),
            "description": "Qui a consulté les coordonnées des familles, quand et où.",
            "now": "",
        },
        {
            "key": "security",
            "title": "Journal de sécurité",
            "url": reverse("administration:security"),
            "description": "Connexions, échecs, changements de droits et de réglages.",
            "now": "",
        },
    ]
    pages += [_entry(s, site) for s in SETTINGS_SUBJECTS if s.space == DATA_SPACE]
    # Version 1.4.0 : seulement les pages que le profil ouvre (chaque page revérifie elle-même).
    shown = {
        "rgpd": access["privacy_admin_write"],
        "blocklist": access["settings_admin_read"],
        "access_log": access["privacy_admin_read"],
        "security": access["is_admin"],
        **dict.fromkeys(PRIVACY_SUBJECTS, access["privacy_admin_read"]),
    }
    pages = [entry for entry in pages if shown.get(entry["key"], access["is_admin"])]
    return page(
        request,
        "administration/admin_data_security.html",
        "data",
        "Données et sécurité",
        "Ce qu'il faut pour répondre à une famille ou à un contrôle, et les réglages qui protègent les données.",
        entries=pages,
        refused_teachers=teachers_with_refused_address(),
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
# Intégration dans un autre site : le code à coller et les sites autorisés, sur une seule page
# ---------------------------------------------------------------------------


@admin_access("settings_admin")
@require_http_methods(["GET", "POST"])
def embed(request):
    """Bloc HTML à coller sur n'importe quel site (WordPress, Drupal, Joomla, site statique…), et la liste des sites
    autorisés à l'afficher (réglage `embed_allowed_origins`, en-tête `frame-ancestors` de la version intégrable)."""
    subject = SUBJECTS_BY_KEY["integration"]
    form, saved = subject_form(request, subject)
    if saved:
        return redirect("administration:embed")
    site_url = settings.RESCO_SITE_URL
    embed_url = site_url + reverse("embed:home")
    script_url = static("public/embed-host.js")
    if not script_url.startswith(("http://", "https://")):
        script_url = site_url + script_url
    snippet = (
        f'<iframe src="{embed_url}" data-resco-embed\n'
        '        title="Réserver un créneau"\n'
        '        width="100%" height="700" style="border:0"></iframe>\n'
        f'<script src="{script_url}" defer></script>'
    )
    return page(
        request,
        "administration/admin_embed.html",
        "embed",
        "Intégration",
        "Affichez la réservation dans une page du site de la ville, sans rien installer\u00a0: autorisez ce site, "
        "puis collez le code dans sa page.",
        form=form,
        subject=subject,
        snippet=snippet,
        embed_url=embed_url,
        standalone_url=site_url + reverse("public:home"),
        origins=SiteSettings.load().allowed_origins(),
    )
