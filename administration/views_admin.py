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

import functools
from dataclasses import dataclass

from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_safe

# Modules que des tests et d'anciens appelants atteignent par ce fichier (« administration.views_admin.security.allow »,
# « administration.views_admin.account_services.send_invitation ») : ils restent accessibles ici.
from accounts import recent_proof  # noqa: F401 (ancien chemin d'accès)
from accounts import services as account_services  # noqa: F401 (ancien chemin d'accès)
from administration import todo, views_guides
from administration.common import (  # noqa: F401 (ancien chemin d'import)
    DATA_SECTIONS,
    DEFAULT_COLOR,
    EMAIL_CHANGE_LEAD,
    FULL_ACCESS_LEAD,
    MAIL_ACTIONS_PER_HOUR,
    NBSP,
    PAGE_SIZE,
    SECURITY_LOG_SIZE,
    SETTINGS_SECTIONS,
    TOO_MANY_MAILS,
    Role,
    Scope,
    Source,
    admin_tab,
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
    sensitive_profile,
)
from administration.decorators import admin_access, administrator_required  # noqa: F401 (ancien chemin d'import)
from administration.views_accounts import (  # noqa: F401 (ancien chemin d'import)
    NO_ACTIONS,
    RESEND_INVITATION,
    RESET_MFA,
    RESET_PASSWORD,
    SEND_PHONE_LINK,
    account_actions,
    account_initial,
    check_deactivation,
    entry_text,
    invitation_effect,
    is_ldap_suspended,
    is_locked,
    ldap_link_refusal,
    links_blocked_response,
    locked_filter,
    oidc_link_refusal,
    perimeter_text,
    record_account_changes,
    user_create,
    user_deactivate,
    user_edit,
    user_invite,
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
from administration.views_accounts_ldap import user_ldap_link, user_ldap_unlink  # noqa: F401 (ancien chemin)
from administration.views_availability import schedule_annotations  # noqa: F401 (ancien chemin d'import)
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
    SECURITY_EXPORT_HEADER,
    SECURITY_EXPORT_MAX_ROWS,
    SECURITY_EXPORTS_PER_HOUR,
    SOURCE_LABELS,
    agent_names_for,
    author_label,
    detail_lines,
    detail_value,
    event_label,
    filtered_events,
    format_value,
    kind_choices,
    login_alert_seen,
    opening_label,
    security_log,
    security_log_export,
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
    list_order,
    lists,
    lists_message_url,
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
    ALL_STATE,
    LATE_MINUTES,
    MAIL_KIND_LABELS,
    MAIL_STATE_LABELS,
    RETRY_ALL,
    TODO_STATE,
    booking_state,
    cancel_hint,
    failed_mails,
    late_mails,
    mail_cancel,
    mail_detail,
    mail_kind_label,
    mail_queue,
    mail_retry,
    mail_retry_all,
    mail_row,
    mail_state_label,
    record_family_addresses,
    requeuable,
    requeue,
    scope_filter,
    scoped_mails,
    stale_hint,
    teacher_fix_url,
    todo_filter,
)
from administration.views_school_closure import (  # noqa: F401 (noms importables depuis views_admin)
    SCHOOL_REFUSED,
    can_close_school,
    check_school_rights,
    closure_form_page,
    holidays_form,
    holidays_form_page,
    index_url,
    periods_of,
    preview_or_confirm,
    preview_page,
    school_closure_add,
    school_closure_reopen,
    school_closures,
    school_holidays,
)
from administration.views_settings import (  # noqa: F401 (ancien chemin d'import)
    DATA_SPACE,
    NO_FULL_ACCESS,
    OLD_FORM_SENT,
    PRIVACY_SUBJECTS,
    RETIRED_SUBJECTS,
    SETTINGS_SPACE,
    _accessibility_missing,
    _entry,
    _form_entry,
    _hours,
    _plural,
    _requests_now,
    _subject,
    _subject_now,
    _subject_page,
    _texts_entry,
    data_security,
    data_settings,
    embed,
    notification_domains_in_use,
    settings_subject,
    site_settings,
    subject_form,
    subject_section,
    subject_url,
    teachers_with_refused_address,
)
from administration.views_teachers import (  # noqa: F401 (ancien chemin d'import)
    ACCOUNT_BLOCKER_TEXTS,
    OUTLOOK_RETIRED,
    OWN_DURATIONS_LISTED,
    account_blocker,
    account_never_used,
    account_used,
    link_existing_account,
    notification_block,
    own_durations_note,
    refuse_if_limited,
    teacher_account_refusal,
    teacher_create,
    teacher_delete,
    teacher_edit,
    teacher_links,
    teacher_move,
    teacher_or_404,
    teacher_order,
    teacher_outlook,
    teacher_toggle,
    teacher_usage,
    teachers,
    tell_school_closures,
)
from core import access_log, permissions, security, timeutils  # noqa: F401 (ancien chemin d'accès)
from core.services import mail as mail_service  # noqa: F401 (ancien chemin d'accès)
from notifications import services as notification_services  # noqa: F401 (ancien chemin d'accès)

# ---------------------------------------------------------------------------
# « À traiter » (accueil de l'administration) et « Que voulez-vous faire ? »
# ---------------------------------------------------------------------------


@admin_access(None)
@require_safe
def home(request):
    """« À traiter » : seulement ce qui demande une action, chaque ligne avec son bouton (administration/todo.py).

    L'adresse ne change pas (/gestion/administration/) : favoris, guides et liens des e-mails aux agents y mènent.
    Les dix tuiles qui recopiaient les onglets ont disparu ; « Que voulez-vous faire ? » a sa propre page."""
    items = todo.todo_items(request)
    # Audit DES-04 : l'état vide proposait à tous « régler le site, ajouter un professeur ou aider un agent », même au
    # DPO qui ne peut rien de cela. Il cite maintenant les premières tâches que les droits de l'agent permettent.
    examples = [] if items else allowed_task_labels(request)[:3]
    return page(
        request,
        "administration/admin_home.html",
        "home",
        "À traiter",
        items=items,
        task_examples=examples,
        todo_count=sum(item.points for item in items),  # même nombre que todo.todo_count, sans le recalculer
    )


@dataclass(frozen=True)
class Task:
    label: str
    url: str
    hint: str = ""
    # Version 1.4.0 : droit qu'il faut pour que la tâche soit proposée (clé de task_allowed) ; "" : tout le monde.
    need: str = ""


def task_allowed(request, need):
    """La tâche est-elle proposée à cet agent ? Les pages revérifient elles-mêmes les droits."""
    if not need:
        return True
    user = request.user
    access = permissions.admin_access_map(user)
    if need == "availability":
        return bool(permissions.availability_teacher_ids(user))
    if need == "teacher_create":
        return access["teachers_admin_write"] and access["accounts_admin_write"]
    return bool(access.get(need, False))


def allowed_task_labels(request):
    """Libellés des tâches de « Que voulez-vous faire ? » que les droits de l'agent lui proposent, dans l'ordre."""
    return [task.label for _title, items in task_groups(request) for task in items if task_allowed(request, task.need)]


def task_groups(request):
    """Les tâches de « Que voulez-vous faire ? », écrites avec des verbes et rangées par groupe.

    Chaque tâche mène à la page qui la fait (adresses existantes) ; les pages revérifient les droits elles-mêmes.
    Les tâches d'un professeur passent par « Pour quel professeur ? » (views_availability.CHOOSE_TARGETS) : le
    formulaire d'ajout, ou la section de sa page Disponibilités (#horaires-habituels, #duree avec le formulaire ouvert).
    Un administrateur qui ne gère qu'un professeur y va directement."""
    choose = reverse("administration:availability_open_add_choose")

    def for_teacher(target):
        return f"{choose}?{urlencode({'cible': target})}"

    subject = functools.partial(reverse, "administration:settings_subject")
    data = functools.partial(reverse, "administration:data_settings")
    return [
        (
            "Professeurs et créneaux",
            [
                Task(
                    "Ajouter des créneaux prioritaires (examens…)",
                    for_teacher("ajouter-creneaux-prioritaires"),
                    "Par exemple pour les élèves qui préparent un examen\u00a0: choisissez le professeur, puis le jour "
                    "et les heures.",
                    need="availability",
                ),
                Task(
                    "Modifier les horaires habituels d'un professeur",
                    for_teacher("horaires-habituels"),
                    "Les créneaux qui reviennent chaque semaine.",
                    need="availability",
                ),
                Task(
                    "Fermer une période",
                    for_teacher("fermer-une-periode"),
                    "Absence, vacances, jour férié.",
                    need="availability",
                ),
                Task(
                    "Changer la durée d'un rendez-vous",
                    for_teacher("duree"),
                    "La durée habituelle des rendez-vous d'un professeur.",
                    need="availability",
                ),
                Task(
                    "Ajouter un professeur",
                    reverse("administration:teacher_create"),
                    "Son compte est créé en même temps.",
                    need="teacher_create",
                ),
                Task(
                    "Retirer un professeur de la réservation",
                    reverse("administration:teachers"),
                    "Les familles ne peuvent plus réserver avec ce professeur\u00a0; ses rendez-vous restent.",
                    need="teachers_admin_write",
                ),
                Task(
                    "Créer une catégorie commune à tous les agendas",
                    reverse("staff:category_list"),
                    "Par exemple «\u00a0Concert\u00a0» ou «\u00a0Audition\u00a0».",
                    need="is_admin",
                ),
            ],
        ),
        (
            "Comptes des agents",
            [
                Task(
                    "Créer un compte",
                    reverse("administration:user_create"),
                    "La personne reçoit une invitation par e-mail.",
                    need="accounts_admin_write",
                ),
                Task(
                    "Aider un agent\u00a0: téléphone perdu, mot de passe oublié, compte bloqué",
                    reverse("administration:users"),
                    "Cherchez son compte, puis choisissez quoi faire.",
                    need="accounts_admin_write",
                ),
                Task(
                    "Désactiver le compte d'une personne qui part",
                    reverse("administration:users"),
                    "Elle ne pourra plus se connecter.",
                    need="accounts_admin_write",
                ),
                Task(
                    "Régler les profils\u00a0: ce que chacun peut lire ou modifier",
                    reverse("administration:roles"),
                    "Profils, et «\u00a0Voir comme\u00a0» pour vérifier.",
                    need="is_admin",
                ),
            ],
        ),
        (
            "Familles et e-mails",
            [
                Task(
                    "Vérifier qu'un e-mail est bien parti",
                    reverse("administration:mail"),
                    "Et renvoyer un e-mail en échec.",
                    need="settings_admin_write",
                ),
                Task(
                    "Empêcher une adresse de réserver",
                    reverse("administration:blocklist"),
                    "Adresses bloquées, en cas de réservations abusives.",
                    need="settings_admin_write",
                ),
                Task(
                    "Répondre à une demande d'effacement ou de copie des données",
                    reverse("administration:rgpd"),
                    "Demandes des familles.",
                    need="privacy_requests",
                ),
            ],
        ),
        (
            "Site et réglages",
            [
                Task(
                    "Changer les délais de réservation ou de rappel",
                    subject(kwargs={"subject": "reservation"}),
                    "Réservation et rappels.",
                    need="settings_admin_write",
                ),
                Task(
                    "Modifier la liste des instruments",
                    reverse("administration:lists"),
                    "Ceux que les familles choisissent dans le formulaire de réservation.",
                    need="settings_admin_write",
                ),
                Task(
                    "Afficher la réservation sur le site de la ville",
                    reverse("administration:embed"),
                    "Le code à coller et les sites autorisés.",
                    need="settings_admin_write",
                ),
                Task(
                    "Changer le nom ou le contact de l'établissement",
                    subject(kwargs={"subject": "etablissement"}),
                    "Établissement et contact.",
                    need="settings_admin_write",
                ),
                Task(
                    "Changer un titre ou une phrase d'une page, ou un e-mail envoyé aux familles",
                    reverse("administration:site_texts"),
                    "Textes du site, avec le texte d'origine à côté (droit «\u00a0Modifier les textes du site\u00a0» "
                    "du compte).",
                    # Proposée à tout administrateur : sans le droit, la page dit comment l'obtenir.
                    need="is_admin",
                ),
                Task(
                    "Changer les motifs d'annulation proposés aux familles",
                    reverse("administration:site_texts") + "#textes-annulation",
                    "Textes du site, «\u00a0Annulation par la famille\u00a0».",
                    need="texts",
                ),
                Task(
                    "Afficher un message d'information sur l'accueil (fermeture, vacances…)",
                    reverse("administration:site_texts") + "#textes-accueil",
                    "Textes du site, «\u00a0Message d'information\u00a0».",
                    need="texts",
                ),
                Task(
                    "Modifier la page Confidentialité",
                    data(kwargs={"subject": "informations"}),
                    "Responsable du traitement, délégué à la protection des données, texte de la page.",
                    need="privacy_admin_write",
                ),
                Task(
                    "Modifier la page Accessibilité",
                    subject(kwargs={"subject": "accessibilite"}),
                    "Déclaration d'accessibilité.",
                    need="settings_admin_write",
                ),
                Task(
                    "Régler la conservation des données",
                    data(kwargs={"subject": "conservation"}),
                    "Durées avant effacement.",
                    need="privacy_admin_write",
                ),
                Task(
                    "Voir qui a consulté les coordonnées des familles",
                    reverse("administration:access_log"),
                    "Journal des consultations.",
                    need="privacy_admin_read",
                ),
            ],
        ),
        (
            "Aide",
            [
                Task(
                    label,
                    reverse("staff:guide", kwargs={"name": name}),
                    GUIDE_HINTS[name],
                )
                for name, (_filename, label) in views_guides.GUIDES.items()
            ],
        ),
    ]


# Phrase sous chaque guide (« Que voulez-vous faire ? », groupe « Aide »).
GUIDE_HINTS = {
    "administrateur": "Tout ce que fait l'administration, pas à pas\u00a0: à garder pour la personne qui vous succède.",
    "gestionnaire": "Pour les agents qui gèrent les agendas (à leur transmettre).",
    "professeur": "Pour les professeurs\u00a0: agenda, disponibilités, notifications.",
    "famille": "Ce que voient les familles, pour répondre à leurs questions.",
}


@admin_access(None)
@require_safe
def tasks(request):
    """« Que voulez-vous faire ? » : liste de tâches, sans tuile qui recopie les onglets."""
    groups = [
        (title, [task for task in items if task_allowed(request, task.need)]) for title, items in task_groups(request)
    ]
    return page(
        request,
        "administration/admin_tasks.html",
        "tasks",
        "Que voulez-vous faire\u00a0?",
        groups=[(title, items) for title, items in groups if items],
    )
