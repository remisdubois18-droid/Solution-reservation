"""Vues de la partie « administration » : tableau de bord, et point d'entrée de toutes les pages (adresses).

Le code est rangé par sujet (constat qualite-code-performance#9) : outils communs dans administration/common.py,
comptes dans views_accounts.py, professeurs dans views_teachers.py, listes dans views_lists.py, paramètres et
intégration dans views_settings.py, file des e-mails dans views_mail.py, journal de sécurité dans views_journal.py.
Tous les noms définis ici avant ce rangement restent importables d'ici (« from administration.views_admin import
page, EVENT_LABELS, account_actions… ») : ancien chemin d'import gardé.

Règles communes à toutes les vues de l'administration :
- elles sont réservées aux administrateurs (décorateur `administrator_required`) ;
- une action qui modifie des données n'accepte QUE la méthode POST (jamais GET) et est protégée
  par le jeton CSRF de Django ; les actions graves passent d'abord par une page de confirmation ;
- après une action, on redirige vers une page (modèle « POST puis redirection ») ;
- tout changement important est écrit dans le journal de sécurité (`core.security.log_event`) ;
- la connexion par l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, section 9) passe
  uniquement par accounts.services, qui écrit lui-même son journal (bascule, nouveau rattachement).
"""

import datetime as dt

from django.views.decorators.http import require_safe

# Modules que des tests et d'anciens appelants atteignent par ce fichier (« administration.views_admin.security.allow »,
# « administration.views_admin.account_services.send_invitation ») : ils restent accessibles ici.
from accounts import recent_proof  # noqa: F401 (ancien chemin d'accès)
from accounts import services as account_services  # noqa: F401 (ancien chemin d'accès)
from administration.common import (  # noqa: F401 (ancien chemin d'import)
    DEFAULT_COLOR,
    EMAIL_CHANGE_LEAD,
    FULL_ACCESS_LEAD,
    MAIL_ACTIONS_PER_HOUR,
    NBSP,
    PAGE_SIZE,
    SECURITY_LOG_SIZE,
    TOO_MANY_MAILS,
    Role,
    Scope,
    Source,
    allow_mail_action,
    confirmation_page,
    grants_full_access,
    log,
    log_about,
    move_item,
    page,
    paginate,
    posted_data,
    return_url,
    safe_color,
)
from administration.decorators import administrator_required
from administration.views_accounts import (  # noqa: F401 (ancien chemin d'import)
    account_actions,
    account_initial,
    check_deactivation,
    entry_text,
    is_ldap_suspended,
    is_locked,
    ldap_link_refusal,
    locked_filter,
    oidc_link_refusal,
    perimeter_text,
    record_account_changes,
    user_create,
    user_deactivate,
    user_edit,
    user_invite,
    user_ldap_link,
    user_ldap_unlink,
    user_links_cancel,
    user_password_link,
    user_phone_activation,
    user_reactivate,
    user_reset_mfa,
    user_unlock,
    users,
)
from administration.views_accounts_delete import (  # noqa: F401 (suppression d'un compte, version 0.4.1)
    deletion_points,
    deletion_refusal,
    retention_text,
    reuse_text,
    user_delete,
)
from administration.views_availability import schedule_annotations
from administration.views_journal import (  # noqa: F401 (ancien chemin d'import)
    BOOKING_FIELD_LABELS,
    DETAIL_LABELS,
    DETAIL_VALUE_LABELS,
    DISPLAY_PAIRS,
    EVENT_DETAIL_LABELS,
    EVENT_LABELS,
    FIELD_LABELS,
    MAX_VALUE_LENGTH,
    MOMENT_KEYS,
    NESTED_LABELS,
    NESTED_ORDER,
    SOURCE_LABELS,
    author_label,
    detail_lines,
    detail_value,
    event_label,
    format_value,
    security_log,
)
from administration.views_lists import (  # noqa: F401 (ancien chemin d'import)
    LIST_KINDS,
    RETIRED_KINDS,
    RetiredList,
    _labels_in_use,
    _next_position,
    _put_back,
    known_list,
    list_config,
    list_item_delete,
    list_item_edit,
    list_item_move,
    list_item_toggle,
    lists,
    lists_url,
    other_spellings,
    quoted,
    renamed_note,
    shown_items,
    spellings_note,
    usage_counts,
    usage_of,
)
from administration.views_mail import (  # noqa: F401 (ancien chemin d'import)
    MAIL_KIND_LABELS,
    booking_state,
    cancel_hint,
    mail_cancel,
    mail_detail,
    mail_kind_label,
    mail_queue,
    mail_retry,
    mail_retry_all,
    mail_row,
    record_family_addresses,
    requeuable,
    requeue,
    stale_hint,
    teacher_fix_url,
)
from administration.views_settings import (  # noqa: F401 (ancien chemin d'import)
    embed,
    notification_domains_in_use,
    site_settings,
    teachers_with_refused_address,
)
from administration.views_teachers import (  # noqa: F401 (ancien chemin d'import)
    ACCOUNT_BLOCKER_TEXTS,
    account_blocker,
    account_never_used,
    account_used,
    notification_block,
    outlook_block,
    teacher_create,
    teacher_delete,
    teacher_edit,
    teacher_move,
    teacher_outlook,
    teacher_outlook_confirmed,
    teacher_outlook_renew,
    teacher_outlook_revoke,
    teacher_toggle,
    teacher_usage,
    teachers,
)
from core import access_log, security, timeutils  # noqa: F401 (access_log, security : ancien chemin d'accès)
from core.models import (
    OutboundEmail,
    StaffUser,
    Teacher,
)
from core.services import family_requests
from core.services import mail as mail_service  # noqa: F401 (ancien chemin d'accès)
from notifications import services as notification_services  # noqa: F401 (ancien chemin d'accès)

# ---------------------------------------------------------------------------
# Tableau de bord
# ---------------------------------------------------------------------------


@administrator_required
@require_safe
def home(request):
    now = timeutils.now()
    active_accounts = StaffUser.objects.filter(is_active=True)
    mails = OutboundEmail.objects
    context = {
        "accounts_active": active_accounts.count(),
        # Invitation (compte local) ou activation (compte de l'annuaire) en attente : la règle du modèle.
        "accounts_invited": StaffUser.objects.invited().filter(is_active=True).count(),
        "accounts_locked": active_accounts.filter(locked_filter(now)).count(),
        "teachers_active": Teacher.objects.filter(active=True).count(),
        "teachers_total": Teacher.objects.count(),
        # Audit ux-agents#13 : professeurs proposés aux familles sans aucun horaire (aucun créneau à réserver).
        "teachers_without_schedule": Teacher.objects.filter(active=True)
        .annotate(**schedule_annotations(now))
        .filter(has_weekly=False, has_opening=False)
        .count(),
        "mail_pending": mails.filter(status=OutboundEmail.Status.PENDING).count(),
        "mail_late": mails.filter(
            status=OutboundEmail.Status.PENDING, next_attempt_at__lt=now - dt.timedelta(minutes=15)
        ).count(),
        "mail_failed": mails.filter(status=OutboundEmail.Status.FAILED).count(),
        # Demandes envoyées par les familles depuis leur lien personnel, à traiter (rubrique RGPD).
        "family_requests_pending": family_requests.pending().count(),
    }
    return page(
        request,
        "administration/admin_home.html",
        "home",
        "Administration",
        "Comptes des agents, professeurs, listes de saisie, paramètres du site et suivi technique.",
        **context,
    )
