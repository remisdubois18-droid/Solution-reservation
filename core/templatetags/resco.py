"""Balises de gabarits communes (chargées automatiquement dans tous les gabarits)."""

import re

from django import template
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DatabaseError
from django.middleware.csrf import get_token
from django.template.defaultfilters import linebreaksbr
from django.urls import reverse
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from core import francais, site_texts, teacher_colors, timeutils
from core.middleware import SESSION_LOGIN_AT, login_url_for, session_time_left
from core.models import phone_href

register = template.Library()

# Tracés SVG des icônes (maquette 0.2.1) : lignes longues par nature, non reformatées.
ICON_PATHS = {
    "arrow": "M5 12h14m-5-5 5 5-5 5",
    "left": "m14 6-6 6 6 6",
    "right": "m10 6 6 6-6 6",
    "check": "m5 12 4 4L19 6",
    "close": "m6 6 12 12M6 18 18 6",
    "clock": "M12 8v4l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
    "calendar": "M8 3v4m8-4v4M4 10h16M6 5h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2",
    "mail": "M4 5h16v14H4zM4 6l8 6 8-6",
    "lock": "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
    "key": "M15 7a4 4 0 1 1-3.4 6.1L4 20.7V17h3v-3h3l1.6-1.6A4 4 0 0 1 15 7m1.5 2.5h.01",
    "music": "M9 18V5l11-2v13M9 8l11-2M9 18c0 1.7-1.6 3-3.5 3S2 19.7 2 18s1.6-3 3.5-3S9 16.3 9 18m11-2c0 1.7-1.6 3-3.5 3s-3.5-1.3-3.5-3 1.6-3 3.5-3S20 14.3 20 16",
    "users": "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.9M9 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8m7 .1a4 4 0 0 1 0 7.8",
    "list": "M8 6h13M8 12h13M8 18h13M3 6h.1M3 12h.1M3 18h.1",
    "chart": "M4 3v18h17M8 16v-5m5 5V7m5 9V4",
    "settings": "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2",
    "plus": "M12 5v14M5 12h14",
    "edit": "m16 3 5 5L9 20l-6 1 1-6L16 3m-2 2 5 5",
    "trash": "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
    "download": "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
    "refresh": "M20 7v5h-5M4 17v-5h5M6.1 6a8 8 0 0 1 13.5 3M4.4 15A8 8 0 0 0 18 18",
    "info": "M12 11v6m0-10h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
    "eye": "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7m10-3a3 3 0 1 0 0 6 3 3 0 0 0 0-6",
    "logout": "M9 3H4v18h5m6-15 6 6-6 6m-6-6h12",
    "block": "M5.6 5.6l12.8 12.8M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
    "screen": "M3 4h18v12H3zM8 20h8M12 16v4",
    "print": "M6 9V3h12v6M6 18H4a1 1 0 0 1-1-1v-6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v6a1 1 0 0 1-1 1h-2M6 14h12v7H6z",
    "user": "M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
    "phone": "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2m3 16h2",
    # Statut d'un rendez-vous quand l'agent masque le mot dans les cases de l'agenda (staff.display.STATUS_ICONS) :
    # « À renseigner » (point d'interrogation) et « Annulé » (calendrier barré d'une croix), deux formes qui ne servent
    # à rien d'autre dans l'agenda (le crayon est celui d'une « Note », le cercle barré celui de « Fermé »).
    "question": "M9.1 9a3 3 0 0 1 5.8 1c0 2-2.9 3-2.9 3m0 4h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
    "calendar-x": "M8 3v4m8-4v4M4 10h16M6 5h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2m4 8 4 4m0-4-4 4",
    # Créneau prioritaire (toujours accompagné du mot « Prioritaire » : l'icône est décorative).
    # Catégorie d'un élément de l'agenda (version 0.6.0).
    "tag": "M3 12V3h9l9 9-9 9zM7.5 7.5h.01",
    "star": "m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z",
    # Cloche des rappels de l'espace agents (version 0.6.2).
    "bell": "M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0",
}


@register.simple_tag
def icon(name, css_class=""):
    """Icône SVG décorative : {% icon "calendar" %}."""
    path = ICON_PATHS.get(name, ICON_PATHS["info"])
    return format_html(
        '<svg class="icon {}" aria-hidden="true" focusable="false" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="{}"/></svg>',
        css_class,
        path,
    )


@register.filter
def local_time(value):
    """« 14:30 » en heure de Paris."""
    return timeutils.format_time(value) if value else ""


@register.filter
def local_day(value, with_year=True):
    """« jeudi 15 octobre 2026 » (accepte une date ou un datetime)."""
    if not value:
        return ""
    day = timeutils.to_local(value).date() if hasattr(value, "hour") else value
    return timeutils.format_day(day, with_year=with_year)


@register.simple_tag(takes_context=True)
def texte(context, key, **values):
    """Texte du site (core/site_texts.py) : celui écrit dans Réglages → Textes du site, sinon le texte d'origine.

    Usage : {% texte "accueil.titre" %} ; avec des variables : {% texte "emails.rappel.objet" date=day_label %}.
    Dans une page : échappé, retours à la ligne en <br>. Dans un e-mail (moteur « text », sans échappement) : tel quel.
    Une clé inconnue est une erreur de programmation (KeyError) : les tests vérifient chaque clé des gabarits."""
    text = site_texts.for_context(context).get(key, **values)
    if context.autoescape:
        return linebreaksbr(text, autoescape=True)
    return text


@register.simple_tag(takes_context=True)
def texte_present(context, key):
    """Vrai si le texte en vigueur n'est pas vide (texte facultatif, comme le message d'information de l'accueil).

    Usage : {% texte_present "accueil.annonce" as annonce %}{% if annonce %}…{% endif %}"""
    return bool(site_texts.for_context(context).raw(key).strip())


@register.simple_tag
def resco_version():
    """Numéro de version du logiciel (fichier VERSION), affiché seulement dans l'espace agents (resco/staff_base.html)."""
    return settings.RESCO_VERSION


@register.filter
def tel_href(phone):
    """Numéro utilisable dans un lien « tel: » (chiffres et « + » initial seulement ; "" sans aucun chiffre)."""
    return phone_href(phone)


@register.filter
def capfirst_fr(value):
    text = str(value or "")
    return text[:1].upper() + text[1:]


@register.filter
def weekday_name(value):
    day = timeutils.to_local(value).date() if hasattr(value, "hour") else value
    return timeutils.WEEKDAY_NAMES[day.weekday()]


@register.filter
def month_name(value):
    return timeutils.MONTH_NAMES[value.month - 1]


@register.filter(name="de")
def de_filter(name):
    """{{ nom|de }} : « de Jean » ou « d'Inès » (core/francais.py). Échappé par Django comme toute variable."""
    return francais.de(name)


# Adresse e-mail dans un texte libre (contact du délégué à la protection des données, réglé par l'administrateur).
_EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


@register.filter
def email_links(text):
    """{{ texte|email_links }} : le texte échappé, chaque adresse e-mail valable devenue un lien « mailto: ».

    Pour un contact écrit librement, par exemple « dpo@montlucon.fr — Hôtel de ville, … » : l'adresse devient
    cliquable, le reste est affiché tel quel. Une forme refusée par le contrôle de Django reste du texte.
    """

    def link(match):
        address = match.group(0).rstrip(".")
        try:
            validate_email(address)
        except ValidationError:
            return match.group(0)
        return f'<a href="mailto:{address}">{address}</a>' + match.group(0)[len(address):]

    # Le texte est échappé d'abord : une adresse ne contient aucun caractère que l'échappement change.
    return mark_safe(_EMAIL_IN_TEXT.sub(link, escape(text or "")))  # noqa: S308 - texte échappé juste avant


# Mot qui sépare le nom de l'établissement de sa ville : « de », « du », « des », « de la », « d' », « de l' ».
# « de l' » est essayé AVANT « de » (relecture 1) : sinon « Conservatoire de l'Allier » donnait la ville « l'Allier ».
_BRAND_SEPARATOR = re.compile(r"\s(?:(?:de l|d)['’]\s*|(?:de la|du|des|de)\s+)", re.IGNORECASE)


@register.filter
def brand_parts(name):
    """Le nom de l'établissement (Paramètres) découpé pour le logo : (texte principal, ville ou "").

    Séparateurs reconnus : « de la », « du », « des », « de », « de l' » et « d' » (apostrophe droite ou courbe),
    retirés de la ville. « Conservatoire de Montluçon » → (« Conservatoire », « Montluçon ») ; « Conservatoire de
    l'Allier » → (« Conservatoire », « Allier ») ; « Conservatoire d'Annecy » → (« Conservatoire », « Annecy »).
    Coupé au DERNIER séparateur : « École de musique de Commentry » → (« École de musique », « Commentry »). Sans
    séparateur, tout le nom va sur la grande ligne. Le logo affichait jusqu'ici un texte écrit en dur (audit
    ui-accessibilite#12).
    """
    name = " ".join(str(name or "").split())
    separators = list(_BRAND_SEPARATOR.finditer(name))
    if not separators:
        return (name, "")
    last = separators[-1]
    main, town = name[: last.start()].strip(), name[last.end() :].strip()
    return (main, town) if main and town else (name, "")


@register.simple_tag
def teacher_colors_stylesheet():
    """Lien vers la feuille des couleurs des professeurs (core/teacher_colors.py), à placer dans l'en-tête des pages
    qui affichent ces couleurs. L'adresse porte la version du contenu : le navigateur peut la garder en cache."""
    return format_html(
        '<link rel="stylesheet" href="{}?v={}">', reverse("teacher_colors"), teacher_colors.version()
    )


@register.filter
def teacher_color_class(teacher_id):
    """Classe de la couleur d'un professeur : {{ teacher.pk|teacher_color_class }} → « teacher-color-12 »."""
    return teacher_colors.class_name(teacher_id)


@register.simple_tag(takes_context=True)
def staff_session_timer(context):
    """Données de l'avertissement avant la déconnexion pour inactivité (script resco/js/session.js) : temps restant,
    adresses des pages d'état et de prolongation, page de connexion du mode de l'agent. Rien si la session n'est pas
    contrôlée (voir core.middleware.session_time_left) : le script ne fait alors rien."""
    request = context.get("request")
    left = session_time_left(request) if request is not None else None
    if left is None:
        return ""
    idle_left, max_left = left
    return format_html(
        '<div id="session-timer" hidden data-idle-left="{}" data-max-left="{}" data-login-at="{}" data-status-url="{}" '
        'data-extend-url="{}" data-login-url="{}" data-user="{}" data-csrf="{}"></div>',
        idle_left,
        max_left,
        request.session.get(SESSION_LOGIN_AT),
        reverse("accounts:session_status"),
        reverse("accounts:session_extend"),
        login_url_for(getattr(request.user, "auth_source", "")),
        request.user.pk,
        get_token(request),
    )


@register.simple_tag
def staff_menu_rights(request):
    """Ce que le menu de l'espace agents propose selon le profil du compte (version 1.2.0) : nom du profil (pastille
    en haut à droite), page Disponibilités (« Disponibilités » en Modification sur au moins un agenda), Rapports
    (« Statistiques » au moins en Lecture), Administration (au moins un élément de l'administration en Lecture). Chaque
    page revérifie elle-même les droits."""
    from core import permissions  # import local : core.permissions importe les modèles

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"profile_name": "", "agendas": False, "availability": False, "reports": False, "admin": False}
    profile = permissions.profile_of(user)
    return {
        "profile_name": profile.name,
        # Version 1.4.2 : un profil sans agenda (DPO) n'a ni « Agenda » ni « Réservations ».
        "agendas": permissions.sees_agendas(user),
        "availability": profile.availability == profile.Level.WRITE,
        "reports": permissions.can_view_reports(user),
        # Version 1.4.0 : « Administration » pour tout profil qui y a au moins un élément en Lecture.
        "admin": permissions.can_enter_administration(user),
    }


def _error_count(item):
    """Nombre d'erreurs d'un élément du résumé : formulaire (erreurs de ses champs, sans les erreurs générales,
    comptées à part), liste, chaîne (une erreur) ou rien."""
    if not item:
        return 0
    if isinstance(item, str):
        return 1
    if hasattr(item, "fields") and hasattr(item, "errors"):
        return sum(len(item[name].errors) for name in item.fields)
    return len(item)


@register.simple_tag
def error_summary_title(*items):
    """Titre unique du résumé d'erreurs, dans les deux espaces (audit DES-07) : « Le formulaire contient 1 erreur »,
    « … 3 erreurs ». Les éléments sont ceux que le résumé affiche (listes, formulaire, message seul) : le nombre est
    celui des lignes de la liste."""
    count = sum(_error_count(item) for item in items) or 1
    return f"Le formulaire contient {count} erreur{'s' if count > 1 else ''}"


# Noms des éléments de l'administration dans la note du menu (staff_menu_note).
_ADMIN_NOTE_NAMES = {
    "teachers_admin": "les fiches des professeurs",
    "accounts_admin": "les comptes des agents",
    "settings_admin": "les réglages du site",
    "privacy_admin": "les données personnelles des familles",
}


def _join_fr(parts):
    """« a », « a et b », « a, b et c »."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} et {parts[-1]}"


@register.simple_tag
def staff_menu_note(request):
    """Note sous le menu de l'espace agents, construite à partir des droits du PROFIL du compte (audit DES-04) et non
    plus de son rôle recopié : un DPO (rôle recopié « Lecteur », aucun agenda) ou un profil personnalisé lit ce qu'il
    peut vraiment faire. Les phrases des profils de départ Lecteur, Professeur et Gestionnaire ne changent pas. Chaque
    page revérifie elle-même les droits."""
    from core import permissions  # import local : core.permissions importe les modèles

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return ""
    profile = permissions.profile_of(user)
    if permissions.is_admin(user):
        # Pas « tous les droits » : les demandes des familles et l'export complet demandent en plus « Toutes » les
        # coordonnées, les textes du site une case de la fiche du compte.
        return "Vous gérez tous les agendas et l'administration du site."
    level = profile.Level
    sentences = []
    if not permissions.sees_agendas(user):
        sentences.append("Vous n'avez accès ni aux agendas ni aux rendez-vous.")
    elif profile.bookings == level.WRITE and profile.agendas == profile.Agendas.OWN:
        if sees_only_own_agendas(user):
            sentences.append("Vous voyez et gérez votre agenda.")
        else:
            sentences.append(
                "Vous gérez votre agenda. Dans ceux de vos collègues, vous pouvez consulter et enregistrer un "
                "rendez-vous sur un créneau libre."
            )
    elif profile.bookings == level.WRITE:
        sentences.append("Vous pouvez intervenir sur les agendas qui vous sont confiés.")
    else:
        sentences.append(
            "Consultation, et saisie d'un rendez-vous sur un créneau libre. Les données affichées correspondent à "
            "vos droits."
        )
        if profile.availability == level.WRITE:
            sentences.append(
                "Vous modifiez aussi les disponibilités de votre agenda."
                if profile.agendas == profile.Agendas.OWN
                else "Vous modifiez aussi les disponibilités des agendas qui vous sont confiés."
            )
    levels = {element: permissions.admin_level(user, element) for element in _ADMIN_NOTE_NAMES}
    written = [_ADMIN_NOTE_NAMES[element] for element, value in levels.items() if value == level.WRITE]
    read = [_ADMIN_NOTE_NAMES[element] for element, value in levels.items() if value == level.READ]
    if written:
        sentences.append(f"Dans l'administration, vous gérez {_join_fr(written)}.")
    if read:
        sentences.append(f"Vous consultez {_join_fr(read)}." if written else
                         f"Dans l'administration, vous consultez {_join_fr(read)}.")
    return " ".join(sentences)


@register.simple_tag
def sees_only_own_agendas(user):
    """Vrai si l'agent ne voit que les agendas qu'il gère (professeur limité à son agenda, réglage par défaut depuis
    la version 0.3.4) : la note du menu ne lui parle pas alors des agendas de ses collègues (audit ux-agents#11)."""
    from core import permissions  # import local : core.permissions importe les modèles

    return permissions.visible_teacher_ids(user) <= permissions.managed_teacher_ids(user)


# ---------------------------------------------------------------------------
# Rappels de l'agent (version 0.6.2) : cloche de l'en-tête et fenêtre de rappel, sur toutes les pages de l'espace
# agents (resco/staff_base.html), jamais sur celles des familles. Règles : staff/rappels.py.
# ---------------------------------------------------------------------------

REMINDER_SHORTCUT = "Alt + Maj + R"


def _reminders_of(request):
    """{"count": rappels à traiter} pour l'agent connecté, ou {} pour un lecteur (il ne peut pas choisir de rappel :
    ni cloche ni fenêtre). Calculé une fois par page, en une requête pour un agent sans rappel en cours ; les droits
    déjà lus par la vue (request.staff_permissions) servent s'ils sont là. Base indisponible (page d'erreur) : ni
    cloche ni fenêtre."""
    cached = getattr(request, "_resco_reminders", None)
    if cached is not None:
        return cached
    from core.models import StaffUser  # imports locaux : les services importent les modèles
    from core.services import categories

    info = {}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.role != StaffUser.Role.READER:
        snapshot = getattr(request, "staff_permissions", None)
        try:
            count = categories.pending_count(user, visible_ids=snapshot.visible if snapshot is not None else None)
            info = {"count": count}
        except DatabaseError:
            info = {}
    request._resco_reminders = info
    return info


@register.inclusion_tag("resco/_reminders_bell.html", takes_context=True)
def reminders_bell(context):
    """Cloche de l'en-tête : un lien vers « Mes rappels » (sans script), avec la pastille des rappels à traiter."""
    request = context.get("request")
    info = _reminders_of(request) if request is not None else {}
    return {
        "show": bool(info),
        "count": info.get("count", 0),
        "page_url": reverse("staff:my_reminders"),
        "is_page": request is not None and request.path_info == reverse("staff:my_reminders"),
    }


@register.inclusion_tag("resco/_reminders_window.html", takes_context=True)
def reminders_window(context):
    """Fenêtre de rappel (vide et cachée : le script la remplit et l'ouvre à l'heure du rappel), zone d'annonce aux
    lecteurs d'écran et script. Rien pour un agent qui ne gère aucun agenda."""
    request = context.get("request")
    info = _reminders_of(request) if request is not None else {}
    if not info:
        return {"show": False}
    return {
        "show": True,
        "data_url": reverse("staff:agenda_reminders"),
        "action_url": reverse("staff:reminder_action"),
        "page_url": reverse("staff:my_reminders"),
        "csrf": get_token(request),
        "user_id": request.user.pk,
        "shortcut": REMINDER_SHORTCUT,
    }
