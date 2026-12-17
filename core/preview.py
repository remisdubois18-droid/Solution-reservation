"""« Voir comme » (version 1.2.0) : un administrateur voit l'espace agents comme un collègue ou comme un profil, en
lecture seule, pour régler les profils au mieux (comme la fonction équivalente de GLPI).

Règles (les mêmes que dans l'outil des seniors) :

- Seul un administrateur actif (double authentification faite) lance un aperçu, depuis la fiche d'un compte ou la
  page Profils (administration.views_preview).
- Cible : un compte actif, autre que soi, qui n'est pas administrateur ; ou un profil qui n'est pas un profil
  d'administration. Pour un profil, l'aperçu utilise un « compte type » qui n'existe pas en base (identifiant 0,
  jamais enregistré) : il voit tous les agendas, n'a pas de professeur associé ni d'agenda géré en plus.
- L'aperçu est gardé dans la session (cible et heure de début). Il se termine par « Revenir à mon compte », à la
  déconnexion, au bout de 30 minutes, ou dès que la cible ou l'administrateur ne remplit plus les conditions.
- Il ne concerne que l'espace agents (/gestion/). Pendant l'aperçu, `request.user` est la cible et
  `request.preview_real_user` l'administrateur connecté.
- Lecture seule stricte : toute requête autre que GET, HEAD ou OPTIONS est refusée (sauf la fin de l'aperçu, la
  déconnexion et la prolongation de la session), ainsi que les pages « Mon compte » (mot de passe, double
  authentification, codes de secours, sessions) et tout ce qui produirait un fichier (téléchargement, export). En
  plus, toute écriture en base pendant la requête est refusée, sauf le journal de sécurité et le journal des
  consultations, toujours au nom de l'administrateur.
- Coordonnées des familles : visibles seulement si la cible ET l'administrateur ont le droit de les voir.
- Le début et la fin de chaque aperçu sont notés au journal de sécurité, au nom de l'administrateur.
"""

import re

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token, rotate_token
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from django.utils.html import escape

from core import security, timeutils
from core.models import Profile, StaffUser

Role = StaffUser.Role
Scope = StaffUser.ContactsScope

SESSION_KEY = "voir_comme"
DURATION_SECONDS = 30 * 60
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
PROFILE_TARGET_NAME = "un compte type"

END_URL = "administration:preview_end"
LOGOUT_URL = "accounts:logout"
# Requêtes « POST » acceptées pendant l'aperçu, en plus de la fin et de la déconnexion : la prolongation de la
# session (avertissement avant la déconnexion pour inactivité, resco/js/session.js) ne touche que la session.
ALLOWED_POSTS = {"accounts:session_extend"}
# Pages refusées pendant l'aperçu, même en lecture : « Mon compte » (mot de passe, double authentification, codes de
# secours, sessions), sauf l'état de la session.
REFUSED_NAMESPACES = {"accounts"}
ALLOWED_PAGES = {LOGOUT_URL, "accounts:session_status", "accounts:session_extend"}
# Réponses acceptées pendant l'aperçu : des pages, rien qui s'enregistre comme un fichier.
ALLOWED_TYPES = ("text/html", "application/json", "text/plain", "text/css", "text/javascript", "application/javascript")

# Seules écritures acceptées pendant l'aperçu : le journal de sécurité et celui des consultations (au nom de
# l'administrateur, voir core.security.log_event et core.access_log.record).
# Liste blanche : seules les lectures passent (plus les écritures de journal ci-dessous). Tout le reste est refusé.
READS = ("SELECT", "SAVEPOINT", "RELEASE", "ROLLBACK")
# Lectures qui écriraient ou verrouilleraient quand même : SELECT … INTO, verrous de ligne, fonctions à effet de bord.
READ_TRAPS = re.compile(
    r"\bINTO\b|\bFOR\s+(?:NO\s+KEY\s+UPDATE|UPDATE|KEY\s+SHARE|SHARE)\b"
    r"|\b(?:nextval|setval|set_config|pg_notify|pg_advisory\w*|pg_try_advisory\w*|lo_\w+|dblink\w*"
    r"|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile|pg_read_\w+|pg_ls_\w+"
    r"|pg_file_\w+|pg_sleep\w*)\s*\(",
    re.IGNORECASE,
)
LEADING_NOISE = re.compile(r"\A(?:\s+|\(|/\*.*?\*/|--[^\n]*(?:\n|\Z))+", re.DOTALL)
# Le compteur des limites de débit (core.security.hit) s'écrit aussi : il ne garde qu'un nombre de requêtes.
ALLOWED_INSERTS = (
    'INSERT INTO "core_securityevent"',
    'INSERT INTO "core_dataaccesslog"',
    "INSERT INTO core_ratelimitbucket",
    # Réglages du site créés avec leurs valeurs par défaut à la toute première page (SiteSettings.load).
    'INSERT INTO "core_sitesettings"',
)

READ_ONLY_TITLE = "Aperçu en lecture seule"
READ_ONLY_TEXT = (
    "Pendant l'aperçu «\u00a0Voir comme\u00a0», rien ne peut être modifié, téléchargé ni exporté. Pour agir, "
    "revenez d'abord à votre compte (bouton «\u00a0Revenir à mon compte\u00a0» en haut de la page)."
)

# Aperçu en cours pendant la requête : {"real_user": administrateur, "target": cible, "label": libellé}. Lu par
# core.security.log_event et core.access_log.record pour tout noter au nom de l'administrateur.
CURRENT = security.PREVIEW


class ReadOnlyPreview(PermissionDenied):
    """Action refusée parce qu'un aperçu « Voir comme » est en cours."""


class TargetRefused(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


# --- Cibles ----------------------------------------------------------------------------------------------------


def can_start(user):
    """Seul un administrateur actif peut voir l'outil comme un autre."""
    return bool(user and user.is_authenticated and user.is_active and user.role == Role.ADMIN)


def check_account(real_user, target):
    if target is None or not target.is_active:
        raise TargetRefused("Ce compte n'existe plus ou est désactivé\u00a0: l'aperçu n'est pas possible.")
    if target.pk == real_user.pk:
        raise TargetRefused("Vous ne pouvez pas voir l'outil comme vous-même.")
    if target.role == Role.ADMIN:
        raise TargetRefused(
            f"{target.full_name} est administrateur et voit déjà tout l'outil\u00a0: l'aperçu ne vous apprendrait "
            "rien. Il n'est proposé que pour les comptes qui ne sont pas administrateurs."
        )


def check_profile(profile):
    if profile is None:
        raise TargetRefused("Ce profil n'existe plus\u00a0: l'aperçu n'est pas possible.")
    if profile.is_admin:
        raise TargetRefused(
            f"Le profil «\u00a0{profile.name}\u00a0» est un profil d'administration et voit déjà tout l'outil\u00a0: "
            "l'aperçu n'est proposé que pour les autres profils."
        )


def _refuse_save(*args, **kwargs):
    raise ReadOnlyPreview("Compte vu pendant un aperçu : jamais enregistré.")


def sample_account(profile):
    """« Compte type » d'un profil : il n'existe pas en base (identifiant 0, aucun compte réel ne l'a) et ne peut pas
    y être écrit. Il voit tous les agendas ; sans professeur associé, un profil qui modifie «\u00a0Le sien\u00a0» n'y
    modifie rien."""
    account = StaffUser(
        pk=0,
        email="compte-type@apercu.invalid",
        full_name="Compte type",
        is_active=True,
        all_teachers=True,
        profile=profile,
        role=profile.derived_role,
        contacts_scope=profile.contacts_scope,
    )
    account._state.adding = False
    account._state.db = "default"
    return account


def _limit(target, real_user):
    """Cible prête pour la requête : jamais enregistrée, et coordonnées limitées à ce que voit l'administrateur
    (un administrateur modifie tous les rendez-vous : «\u00a0De ses rendez-vous\u00a0» vaut pour lui
    «\u00a0Toutes\u00a0»)."""
    if real_user.contacts_scope == Scope.NONE:
        target.contacts_scope = Scope.NONE
    target.save = _refuse_save
    target.delete = _refuse_save
    return target


def label(name, profile_name):
    return f"{name} ({profile_name})"


def _load_target(real_user, state):
    """(cible, libellé, profil) d'après l'état gardé en session ; lève TargetRefused si elle n'est plus valable."""
    if not isinstance(state, dict):
        raise TargetRefused("Aperçu illisible.")
    if state.get("type") == "account":
        target = StaffUser.objects.select_related("profile", "teacher").filter(pk=state.get("target")).first()
        check_account(real_user, target)
        profile_name = target.profile.name if target.profile_id else target.get_role_display()
        return target, label(target.full_name, profile_name), target.profile
    if state.get("type") == "profile":
        profile = Profile.objects.filter(code=state.get("target")).first()
        check_profile(profile)
        return sample_account(profile), label(PROFILE_TARGET_NAME, profile.name), profile
    raise TargetRefused("Aperçu illisible.")


# --- Début et fin ----------------------------------------------------------------------------------------------


def start(request, *, account=None, profile=None, back=""):
    """Lance l'aperçu d'un compte ou d'un profil ; lève TargetRefused si la cible est refusée. `back` : page de
    l'administration où revenir à la fin de l'aperçu."""
    real_user = request.user
    if not can_start(real_user):
        raise PermissionDenied
    if account is not None or profile is None:
        check_account(real_user, account)
        profile_name = account.profile.name if account.profile_id else account.get_role_display()
        state = {"type": "account", "target": account.pk, "label": label(account.full_name, profile_name)}
    else:
        check_profile(profile)
        state = {"type": "profile", "target": profile.code, "label": label(PROFILE_TARGET_NAME, profile.name)}
    state["start"] = int(timeutils.now().timestamp())
    state["back"] = back
    request.session[SESSION_KEY] = state
    security.log_event("preview_started", request, user=real_user, seen_as=state["label"])


END_REASONS = ("manual", "logout", "duration", "target", "rights")


def end(request, reason):
    """Met fin à l'aperçu en cours, s'il y en a un, et le note au journal au nom de l'administrateur (request.user
    est toujours l'administrateur quand cette fonction est appelée). Renvoie l'état de l'aperçu, ou None."""
    state = request.session.pop(SESSION_KEY, None)
    if state is None:
        return None
    seen_as = state.get("label", "") if isinstance(state, dict) else ""
    security.log_event("preview_ended", request, user=request.user, seen_as=seen_as, reason=reason)
    # Nouveau jeton anti-falsification : un formulaire resté ouvert pendant l'aperçu ne peut plus être envoyé au nom
    # de l'administrateur une fois l'aperçu terminé.
    rotate_token(request)
    return state


def active(request):
    return SESSION_KEY in getattr(request, "session", {})


# --- Lecture seule ---------------------------------------------------------------------------------------------


def refuse_writes(execute, sql, params, many, context):
    """Garde-fou de la base pendant l'aperçu : toute écriture est refusée, sauf celle des deux journaux."""
    if not is_read(sql):
        raise ReadOnlyPreview("Écriture refusée pendant l'aperçu.")
    return execute(sql, params, many, context)


def is_read(sql):
    """Vrai pour une lecture pure, ou pour l'une des écritures de journal autorisées (ALLOWED_INSERTS)."""
    text = LEADING_NOISE.sub("", sql or "")
    if text.startswith(ALLOWED_INSERTS):
        return True
    word = text.split(None, 1)[0].upper() if text else ""
    if word not in READS:
        return False
    return word != "SELECT" or not READ_TRAPS.search(text)


def read_only_page(request, text=READ_ONLY_TEXT):
    """Page « Aperçu en lecture seule » (403), avec le bandeau et son bouton de retour."""
    if request.headers.get("Accept", "").startswith("application/json") or request.headers.get(
        "X-Requested-With"
    ) == "fetch":
        return JsonResponse({"error": "preview_read_only", "message": text}, status=403)
    from core.views import _error_page

    response = _error_page(request, 403, "resco/403.html", READ_ONLY_TITLE, text)
    if b"preview-banner" not in response.content:
        # Page de secours (la page habituelle n'a pas pu s'afficher) : le bouton de retour reste proposé.
        response = HttpResponse(
            '<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>'
            f"{READ_ONLY_TITLE}</title></head><body><h1>{READ_ONLY_TITLE}</h1><p>{escape(text)}</p>"
            f'<form method="post" action="{reverse(END_URL)}"><input type="hidden" name="csrfmiddlewaretoken" '
            f'value="{get_token(request)}"><button type="submit">Revenir à mon compte</button></form></body></html>',
            status=403,
            content_type="text/html; charset=utf-8",
        )
    return response


def _page_name(request):
    try:
        return resolve(request.path_info).view_name
    except Resolver404:
        return ""


def refused_page(name):
    """Vrai si la page est refusée pendant l'aperçu, même en lecture."""
    if name in ALLOWED_PAGES:
        return False
    return name.split(":", 1)[0] in REFUSED_NAMESPACES


def refused_response(response):
    """Vrai si la réponse produirait un fichier (téléchargement, export) : refusée pendant l'aperçu."""
    if response.has_header("Content-Disposition"):
        return True
    if response.status_code in (301, 302, 303, 304, 307, 308):
        return False
    content_type = response.get("Content-Type", "text/html").split(";")[0].strip().lower()
    return content_type not in ALLOWED_TYPES


# --- Intergiciel -----------------------------------------------------------------------------------------------

ENDED_TEXTS = {
    "duration": "L'aperçu «\u00a0Voir comme\u00a0» est terminé (30 minutes écoulées)\u00a0: vous êtes revenu(e) à "
    "votre compte.",
    "rights": "L'aperçu «\u00a0Voir comme\u00a0» est terminé\u00a0: vous n'êtes plus administrateur.",
    "target": "L'aperçu «\u00a0Voir comme\u00a0» est terminé\u00a0: ce compte ou ce profil ne peut plus être vu.",
}


class PreviewMiddleware:
    """Applique l'aperçu « Voir comme » en cours, dans l'espace agents seulement. Placé après les contrôles de
    connexion (StaffAreaMiddleware, StaffIdleTimeoutMiddleware) : l'administrateur est déjà connecté, double
    authentification comprise. Ne change rien quand aucun aperçu n'est en cours."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        session = getattr(request, "session", None)
        if session is None or SESSION_KEY not in session or not request.path_info.startswith("/gestion/"):
            return self.get_response(request)
        real_user = request.user
        if not (real_user.is_authenticated and real_user.is_active):
            session.pop(SESSION_KEY, None)
            return self.get_response(request)
        name = _page_name(request)
        if name == END_URL:
            return self.get_response(request)  # la fin de l'aperçu agit au nom de l'administrateur
        if name == LOGOUT_URL and request.method == "POST":
            end(request, "logout")
            return self.get_response(request)

        state = session[SESSION_KEY]
        reason = target = None
        if not can_start(real_user):
            reason = "rights"
        elif not isinstance(state, dict) or int(timeutils.now().timestamp()) - int(state.get("start", 0)) > (
            DURATION_SECONDS
        ):
            reason = "duration"
        else:
            try:
                target, seen_as, profile = _load_target(real_user, state)
            except TargetRefused:
                reason = "target"
        if reason is not None:
            end(request, reason)
            text = ENDED_TEXTS[reason]
            if request.method not in SAFE_METHODS:
                # Formulaire envoyé depuis une page de l'aperçu : il n'est jamais traité au nom de l'administrateur.
                return read_only_page(request, text)
            messages.info(request, text)
            return redirect("staff:home")

        request.preview_real_user = real_user
        request.user = _limit(target, real_user)
        request.preview = {
            "label": seen_as,
            "type": state["type"],
            "own_without_teacher": state["type"] == "profile" and profile.agendas == Profile.Agendas.OWN,
        }
        if (request.method not in SAFE_METHODS and name not in ALLOWED_POSTS) or refused_page(name):
            return read_only_page(request)

        token = CURRENT.set({"real_user": real_user, "target": request.user, "label": seen_as})
        try:
            with connection.execute_wrapper(refuse_writes):
                response = self.get_response(request)
        finally:
            CURRENT.reset(token)
        if refused_response(response):
            return read_only_page(request)
        return response

    def process_exception(self, request, exception):
        if isinstance(exception, ReadOnlyPreview) and getattr(request, "preview", None):
            return read_only_page(request)
        return None
