"""Onglet « À traiter » de l'administration : seulement ce qui demande une action, chaque ligne avec son bouton.

Choix du propriétaire (version 0.7.0-rc2) : « un onglet À traiter à la place de l'accueil, et un onglet Que voulez-vous
faire ? ». Ne figure ici que ce que l'application sait déjà calculer, et rien qui révèle les coordonnées d'une famille
(seuls des noms d'agents et de professeurs, et des nombres d'e-mails) :

- aucun moyen de contact du conservatoire (même règle que le contrôle resco.W201, core/checks.py) ;
- demandes des familles sur leurs données personnelles, envoyées depuis le lien personnel (seulement pour les
  administrateurs qui ont toutes les coordonnées, les seuls à voir la rubrique RGPD ; ni nom ni coordonnée ici) ;
- e-mails en échec, e-mails en attente depuis plus de 15 minutes ;
- comptes bloqués après trop d'essais (bouton « Débloquer » : la vue user_unlock revérifie tout) ;
- invitations en attente dont le lien n'est plus valable (PASSWORD_RESET_TIMEOUT, 3 jours) : « Renvoyer
  l'invitation » (la vue user_invite demande le code récent si besoin, et applique la limite d'envois) ;
- professeurs en « Réservation ouverte » sans aucun horaire (views_availability.schedule_annotations) ;
- adresses de notification de professeurs hors des domaines autorisés ;
- échecs de connexion inhabituels sur 24 heures (constat d'audit EXP-10, core/login_alerts.py), pour les seuls
  administrateurs (comme le journal de sécurité) : nombre d'échecs, de comptes visés et d'adresses IP ; la ligne reste
  jusqu'à ce qu'un administrateur la marque comme vue (bouton « Marquer comme vu »).

Le nombre de l'onglet (`todo_count`) compte ces points : un par sorte pour le contact, les e-mails et les domaines,
un par compte, par professeur et par demande d'une famille. Les boutons d'action postent vers les vues habituelles
avec `next` = cette page : aucune règle n'est réécrite ici.
"""

import datetime as dt
from dataclasses import dataclass

from django.conf import settings
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils.http import urlencode

from administration.forms_admin import LOGIN_FAILURES_CHOICE
from administration.views_accounts import account_actions, locked_filter
from administration.views_availability import schedule_annotations
from administration.views_mail import LATE_MINUTES, failed_mails, late_mails  # noqa: F401 (règle partagée)
from administration.views_settings import teachers_with_refused_address
from core import login_alerts, permissions, timeutils
from core.francais import de
from core.models import OutboundEmail, SiteSettings, StaffUser, Teacher
from core.services import family_requests
from notifications import services as purge

# Au-delà de ce nombre de comptes (ou de professeurs) d'une même sorte, les suivants sont résumés en une ligne qui mène
# à la liste complète : la page reste courte même à l'installation (beaucoup d'invitations d'un coup).
SHOWN_PER_KIND = 5
NBSP = "\u00a0"


@dataclass
class TodoItem:
    kind: str
    text: str
    action_label: str
    url: str
    post: bool = False  # bouton d'un formulaire POST (jeton CSRF, `next` vers « À traiter ») plutôt qu'un lien
    sr_suffix: str = ""  # complément du bouton pour les lecteurs d'écran (« le compte de Jean Dupont »)
    link_url: str = ""  # page de l'élément concerné (fiche du compte), en plus du bouton
    link_label: str = ""
    points: int = 1  # points comptés dans le nombre de l'onglet (« Et 3 autres comptes bloqués » : 3)


def _site(request):
    if not hasattr(request, "_resco_site"):
        request._resco_site = SiteSettings.load()
    return request._resco_site


def locked_accounts(now):
    return StaffUser.objects.filter(is_active=True).filter(locked_filter(now))


def stale_invitations(now):
    """Comptes actifs en attente d'invitation dont le dernier lien envoyé n'est plus valable.

    Un nouvel envoi annule les liens précédents (accounts.services.revoke_links pose `links_revoked_at`) : le dernier
    lien date donc de `links_revoked_at`, ou de la création du compte s'il n'y en a pas eu d'autre."""
    limit = now - dt.timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT)
    return (
        StaffUser.objects.invited()
        .filter(is_active=True)
        .annotate(last_link=Coalesce("links_revoked_at", "created_at"))
        .filter(last_link__lt=limit)
    )


def teachers_without_schedule(now, user=None):
    """Professeurs ouverts à la réservation sans horaire (`user` limité : ceux de son périmètre seulement)."""
    teachers = Teacher.objects.filter(active=True)
    if user is not None and permissions.limited_to_perimeter(user):
        teachers = teachers.filter(pk__in=permissions.perimeter_teacher_ids(user))
    return (
        teachers
        .annotate(**schedule_annotations(now))
        .filter(has_weekly=False, has_opening=False)
    )


def _refused_in_perimeter(request):
    """Professeurs à l'adresse de notification refusée, limités au périmètre d'un agent limité (DRO-01)."""
    return [
        row
        for row in teachers_with_refused_address()
        if permissions.teacher_in_perimeter(request.user, row["teacher"].pk)
    ]


def _sees_family_requests(request):
    """Demandes des familles : pour qui traite les demandes (DPO, administrateur qui a toutes les coordonnées)."""
    return permissions.can_handle_privacy_requests(request.user)


def _access(request):
    """Ce que le profil ouvre dans l'administration (version 1.4.0) : chaque sorte de ligne n'est montrée qu'à qui
    peut la traiter (réglages : contact et e-mails ; professeurs : horaires, adresses ; comptes : blocages,
    invitations)."""
    if not hasattr(request, "_resco_admin_access"):
        request._resco_admin_access = permissions.admin_access_map(request.user)
    return request._resco_admin_access


def _managed(request, accounts):
    """Les comptes que l'agent peut gérer (un gestionnaire ne voit pas ici les administrateurs ni le DPO)."""
    if _access(request)["is_admin"]:
        return list(accounts)
    return [account for account in accounts if permissions.can_manage_account(request.user, account)]


def todo_count(request):
    """Nombre de points à traiter (onglet « À traiter ») : neuf requêtes courtes au plus, aucune coordonnée."""
    now = timeutils.now()
    access = _access(request)
    count = 0
    if access["settings_admin_write"]:
        count += 0 if _site(request).has_contact else 1
        count += int(failed_mails(request.user).exists())
        count += int(late_mails(now, request.user).exists())
    if _sees_family_requests(request):
        count += family_requests.pending().count()
    if access["accounts_admin_write"]:
        if access["is_admin"]:
            count += locked_accounts(now).count()
            count += stale_invitations(now).count()
        else:
            count += len(_managed(request, locked_accounts(now).select_related("profile")))
            count += len(_managed(request, stale_invitations(now).select_related("profile")))
    if access["teachers_admin_write"]:
        count += teachers_without_schedule(now, request.user).count()
        count += int(bool(_refused_in_perimeter(request)))
    if access["is_admin"]:
        count += int(login_alerts.open_alert() is not None)
    return count


def _until_text(moment, now):
    """« 10:42 » le jour même, sinon « au jeudi 3 décembre 2026 à 10:42 » (heure de Paris)."""
    if timeutils.to_local(moment).date() == timeutils.local_today(now):
        return f"jusqu'à {timeutils.format_time(moment)}"
    return f"jusqu'au {timeutils.format_day(timeutils.to_local(moment).date())} à {timeutils.format_time(moment)}"


def _plural(count, singular, plural):
    return f"{count}{NBSP}{singular if count == 1 else plural}"


def _more_line(kind, hidden, singular, plural, url, label):
    return TodoItem(
        kind=kind, text=f"Et {_plural(hidden, singular, plural)}.", action_label=label, url=url, points=hidden
    )


def todo_items(request):
    """Les lignes de la page « À traiter », dans l'ordre : une attaque possible, puis ce qui bloque les familles."""
    now = timeutils.now()
    access = _access(request)
    items = []
    alert = login_alerts.open_alert() if access["is_admin"] else None
    if alert is not None:
        items.append(login_alert_item(alert, now))
    if access["settings_admin_write"] and not _site(request).has_contact:
        # Même avertissement que la page « Établissement et contact » et le contrôle resco.W201 (core/checks.py).
        items.append(
            TodoItem(
                kind="contact",
                text=(
                    "À faire avant d'ouvrir le service aux familles\u00a0: aucun moyen de contact du "
                    "conservatoire n'est renseigné. Les familles qui ne peuvent pas réserver ou modifier leur "
                    "rendez-vous en ligne ne sauraient pas comment le joindre."
                ),
                action_label="Renseigner le contact",
                url=reverse("administration:settings_subject", kwargs={"subject": "etablissement"}),
            )
        )

    if _sees_family_requests(request):
        requests = list(family_requests.pending())
        if requests:
            # Délai légal d'un mois : la plus ancienne demande donne la date limite la plus proche.
            today = timeutils.local_today(now)
            deadlines = [family_requests.answer_by(item.created_at) for item in requests]
            late = sum(1 for day in deadlines if day < today)
            first = timeutils.format_day(min(deadlines))
            if len(requests) == 1:
                text = (
                    "1\u00a0demande d'une famille sur ses données personnelles, envoyée depuis le lien "
                    "personnel\u00a0: "
                )
                text += f"réponse attendue le {first}, délai dépassé." if late else f"réponse au plus tard le {first}."
            else:
                text = (
                    f"{len(requests)}\u00a0demandes de familles sur leurs données personnelles, envoyées depuis le "
                    "lien personnel\u00a0: "
                )
                text += (
                    f"{late}\u00a0en retard (la plus ancienne attendait une réponse le {first})."
                    if late
                    else f"réponse au plus tard le {first} pour la plus ancienne."
                )
            # Audit RGP-08 : la purge de nuit n'anonymise pas un rendez-vous dont une demande attend ; elle le
            # reprend après le traitement. On le dit, pour que la durée de conservation ne soit pas dépassée en
            # silence.
            held = purge.held_for_requests(now, _site(request)).count()
            if held:
                text += (
                    f" La durée de conservation de {_plural(held, 'rendez-vous', 'rendez-vous')} est passée : "
                    "l'anonymisation attend le traitement de la demande."
                )
            items.append(
                TodoItem(
                    kind="family_request",
                    text=text,
                    action_label="Voir les demandes",
                    url=reverse("administration:rgpd") + "#titre-demandes",
                    points=len(requests),
                )
            )

    teachers = (
        list(teachers_without_schedule(now, request.user).order_by("position", "display_name"))
        if access["teachers_admin_write"]
        else []
    )
    for teacher in teachers[:SHOWN_PER_KIND]:
        items.append(
            TodoItem(
                kind="schedule",
                text=(
                    f"{teacher.display_name} n'a aucun horaire habituel\u00a0: aucun créneau ne peut être proposé aux "
                    "familles."
                ),
                action_label="Ajouter des horaires habituels",
                # Bouton direct : le formulaire d'ajout ; après l'enregistrement, la page Disponibilités du professeur.
                url=reverse("administration:availability_weekly_add", args=[teacher.pk]),
                sr_suffix=f" pour {teacher.display_name}",
            )
        )
    if len(teachers) > SHOWN_PER_KIND:
        items.append(
            _more_line(
                "schedule",
                len(teachers) - SHOWN_PER_KIND,
                "autre professeur sans horaire",
                "autres professeurs sans horaire",
                reverse("administration:teachers"),
                "Voir les professeurs",
            )
        )

    failed = failed_mails(request.user).count() if access["settings_admin_write"] else 0
    if failed:
        items.append(
            TodoItem(
                kind="mail_failed",
                text=f"{_plural(failed, 'e-mail en échec', 'e-mails en échec')}\u00a0: renvoyez ou annulez "
                + ("ce message." if failed == 1 else "ces messages."),
                action_label="Voir les e-mails en échec",
                url=f"{reverse('administration:mail')}?state={OutboundEmail.Status.FAILED}",
            )
        )
    late = late_mails(now, request.user).count() if access["settings_admin_write"] else 0
    if late:
        items.append(
            TodoItem(
                kind="mail_late",
                text=(
                    f"{_plural(late, 'e-mail attend', 'e-mails attendent')} depuis plus de {LATE_MINUTES}\u00a0minutes "
                    "d'être envoyé" + ("s" if late > 1 else "") + "\u00a0: vérifiez l'envoi."
                ),
                action_label="Voir les e-mails en attente",
                url=f"{reverse('administration:mail')}?state={OutboundEmail.Status.PENDING}",
            )
        )

    accounts = (
        _managed(request, locked_accounts(now).select_related("profile").order_by("full_name", "pk"))
        if access["accounts_admin_write"]
        else []
    )
    for account in accounts[:SHOWN_PER_KIND]:
        until = max(moment for moment in (account.locked_until, account.ldap_locked_until) if moment and moment > now)
        can_unlock = account_actions(account, request.user, now)["can_unlock"]
        edit_url = reverse("administration:user_edit", kwargs={"pk": account.pk})
        items.append(
            TodoItem(
                kind="locked",
                text=f"Le compte {de(account.full_name)} est bloqué {_until_text(until, now)} (trop d'essais).",
                action_label="Débloquer" if can_unlock else "Ouvrir le compte",
                url=reverse("administration:user_unlock", kwargs={"pk": account.pk}) if can_unlock else edit_url,
                post=can_unlock,
                sr_suffix=f" le compte {de(account.full_name)}",
                link_url=edit_url if can_unlock else "",
                link_label=f"Compte {de(account.full_name)}" if can_unlock else "",
            )
        )
    if len(accounts) > SHOWN_PER_KIND:
        items.append(
            _more_line(
                "locked",
                len(accounts) - SHOWN_PER_KIND,
                "autre compte bloqué",
                "autres comptes bloqués",
                f"{reverse('administration:users')}?state=locked",
                "Voir les comptes bloqués",
            )
        )

    invited = (
        _managed(request, stale_invitations(now).select_related("profile").order_by("last_link", "pk"))
        if access["accounts_admin_write"]
        else []
    )
    for account in invited[:SHOWN_PER_KIND]:
        can_invite = account_actions(account, request.user, now)["can_invite"]
        edit_url = reverse("administration:user_edit", kwargs={"pk": account.pk})
        sent = timeutils.format_day(timeutils.to_local(account.last_link).date())
        items.append(
            TodoItem(
                kind="invitation",
                text=(
                    f"{account.full_name} n'a pas encore activé son compte\u00a0: le lien envoyé le {sent} n'est plus "
                    "valable."
                ),
                action_label="Renvoyer l'invitation" if can_invite else "Ouvrir le compte",
                url=reverse("administration:user_invite", kwargs={"pk": account.pk}) if can_invite else edit_url,
                post=can_invite,
                sr_suffix=f" à {account.full_name}",
                link_url=edit_url if can_invite else "",
                link_label=f"Compte {de(account.full_name)}" if can_invite else "",
            )
        )
    if len(invited) > SHOWN_PER_KIND:
        items.append(
            _more_line(
                "invitation",
                len(invited) - SHOWN_PER_KIND,
                "autre invitation en attente",
                "autres invitations en attente",
                f"{reverse('administration:users')}?state=invited",
                "Voir les invitations en attente",
            )
        )

    refused = _refused_in_perimeter(request) if access["teachers_admin_write"] else []
    if refused:
        count = len(refused)
        items.append(
            TodoItem(
                kind="domains",
                text=(
                    f"{count} adresse{'s' if count > 1 else ''} de notification hors des domaines autorisés\u00a0: "
                    "aucun e-mail n'y part."
                ),
                action_label="Voir les professeurs concernés",
                url=reverse("administration:data_settings", kwargs={"subject": "informations"}) + "#adresses-refusees",
            )
        )
    return items


def login_alert_item(alert, now):
    """Ligne « échecs de connexion inhabituels » (constat d'audit EXP-10) : des nombres, aucun nom ni adresse."""
    numbers = login_alerts.summary(alert, now)
    start = timeutils.to_local(alert.window_start)
    since = f"le {timeutils.format_day(start.date())} à {timeutils.format_time(alert.window_start)}"
    text = (
        f"Échecs de connexion inhabituels\u00a0: {_plural(numbers['failures'], 'échec', 'échecs')} depuis {since} "
        f"(seuil\u00a0: {login_alerts.threshold()} en 24\u00a0heures), visant "
        f"{_plural(numbers['accounts'], 'compte', 'comptes')}, depuis "
        f"{_plural(numbers['addresses'], 'adresse IP', 'adresses IP')}"
    )
    if numbers["unknown"]:
        text += f", dont {_plural(numbers['unknown'], 'essai', 'essais')} avec une adresse e-mail inconnue"
    text += ". Vérifiez le journal de sécurité, puis marquez cette alerte comme vue."
    journal = reverse("administration:security") + "?" + urlencode(
        {"kind": LOGIN_FAILURES_CHOICE, "du": start.date().isoformat()}
    )
    return TodoItem(
        kind="login_alert",
        text=text,
        action_label="Marquer comme vu",
        url=reverse("administration:login_alert_seen", kwargs={"pk": alert.pk}),
        post=True,
        sr_suffix=" l'alerte d'échecs de connexion",
        link_url=journal,
        link_label="Voir les échecs dans le journal de sécurité",
    )
