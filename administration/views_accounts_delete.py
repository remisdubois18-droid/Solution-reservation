"""Administration : suppression définitive d'un compte désactivé (« Supprimer définitivement ce compte »).

Décision du propriétaire (version 0.4.1) : un compte désactivé est gardé sans limite de durée, mais l'administrateur
peut le supprimer. Le service accounts.services.delete_account fait le travail (verrous, sessions, noms recopiés dans
les journaux) ; cette page dit ce qui part et ce qui reste, et demande une double authentification récente. Rangé à
part de views_accounts.py (taille des fichiers par sujet) ; la règle `deletion_refusal` sert aussi aux boutons de la
fiche (views_accounts.account_actions).
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from accounts import recent_proof
from accounts import services as account_services
from administration.common import Source, page
from administration.decorators import admin_access, manageable_or_refused
from core.francais import de
from core.models import SiteSettings, StaffUser, deleted_account_label


def deletion_refusal(account, acting_user):
    """Pourquoi ce compte ne peut pas être supprimé (message affichable), ou "" s'il le peut.

    Un compte actif se désactive d'abord : un administrateur actif n'est donc jamais supprimé, et le site garde
    toujours l'administrateur qui agit (accounts.services.delete_account refait ces contrôles sous verrou)."""
    if account.pk == acting_user.pk:
        return account_services.DELETE_OWN_ACCOUNT
    if account.is_active:
        return account_services.DELETE_ACTIVE_ACCOUNT
    return ""


def deletion_points(account, counts, removed_address, site):
    """Ce que la suppression enlève et ce qu'elle garde, en phrases (page de confirmation de user_delete)."""
    # Un compte local dont l'invitation n'a jamais été acceptée n'a pas encore de mot de passe.
    password = ", son mot de passe" if account.is_local and account.has_usable_password() else ""
    rights = f"son rôle ({account.get_role_display()})"
    # L'accès aux coordonnées n'est cité que s'il en a un : « Aucune coordonnée », rien à enlever.
    if account.contacts_scope == StaffUser.ContactsScope.NONE:
        rights += " et ses agendas"
    else:
        rights += ", ses agendas et son droit de voir les coordonnées des familles"
    removed = [f"Le compte {de(account.full_name)}{password}, {rights}."]
    if account.has_mfa or counts["recovery_codes"]:
        codes = counts["recovery_codes"]
        removed.append(
            "Sa double authentification"
            + (f" et ses {codes}\u00a0codes de secours." if codes > 1 else " et son code de secours." if codes else ".")
        )
    removed.append("Ses sessions et ses appareils reconnus\u00a0: aucune connexion ne restera ouverte.")
    if counts["reports"]:
        reports = counts["reports"]
        text = f"Ses {reports}\u00a0rapports enregistrés." if reports > 1 else "Son rapport enregistré."
        # Un rapport partagé n'est proposé aux autres que si son auteur peut encore en faire (core.permissions) : la
        # désactivation l'a déjà retiré de leur liste.
        shared = counts["shared_reports"]
        if shared > 1:
            text += (
                f" Les {shared}\u00a0rapports partagés ne sont déjà plus proposés aux autres agents depuis la "
                "désactivation du compte."
            )
        elif shared:
            text += " Le rapport partagé n'est déjà plus proposé aux autres agents depuis la désactivation du compte."
        removed.append(text)
    if counts.get("agenda_display"):
        removed.append(
            "Son affichage personnalisé de l'agenda (couleurs, informations des cases, heures et jours) et ses "
            "rappels."
        )
    links = (
        "Les liens déjà envoyés à cette personne (invitation, mot de passe, activation)\u00a0: ils ne mèneront à "
        "rien."
    )
    if counts["pending_mails"]:
        pending = counts["pending_mails"]
        # Rien n'est encore fait quand la page s'affiche : au futur, comme les liens.
        links += (
            f" Les {pending}\u00a0e-mails pas encore partis vers son adresse seront annulés."
            if pending > 1
            else " L'e-mail pas encore parti vers son adresse sera annulé."
        )
    removed.append(links)
    teacher = account.teacher
    if removed_address:
        removed.append(
            f"L'adresse de notification {de(teacher.display_name)} ({removed_address}), retirée de sa fiche\u00a0: "
            "aucun e-mail n'y part plus depuis la désactivation de ce compte, et aucun n'y repartira. Si ce "
            "professeur reprend ses rendez-vous, créez-lui un nouveau compte et indiquez de nouveau son adresse sur "
            "sa fiche."
        )
    kept = ["Tous les rendez-vous, et leur historique."]
    if teacher is not None:
        kept.append(
            f"Le professeur associé, {teacher.display_name}, qui reste dans la liste des professeurs avec ses "
            "horaires et ses rendez-vous."
        )
    kept.append(
        "Le journal de sécurité, le journal des consultations et l'historique des rendez-vous, où son nom reste "
        f"affiché («\u00a0{deleted_account_label(account.full_name or account.email)}\u00a0») pour savoir qui a fait "
        f"quoi. {retention_text(site)}"
    )
    return removed, kept


def retention_text(site):
    """Durée de conservation des deux journaux purgés (page de confirmation) : chaque ligne part à son tour, 12 mois
    par défaut après avoir été écrite, et non le journal entier à une date donnée. L'historique des rendez-vous n'est
    pas purgé (il suit le rendez-vous, même anonymisé)."""
    security, access = site.log_retention_months, site.access_log_retention_months
    if security == access:
        return (
            "Comme d'habitude, chaque ligne du journal de sécurité et du journal des consultations est effacée "
            f"{security}\u00a0mois après avoir été écrite."
        )
    return (
        f"Comme d'habitude, chaque ligne du journal de sécurité est effacée {security}\u00a0mois après avoir été "
        f"écrite, et chaque ligne du journal des consultations {access}\u00a0mois après."
    )


def reuse_text(account):
    """Ce qui permet de redonner un accès à la personne plus tard (page de confirmation de user_delete)."""
    if account.auth_source == Source.OIDC:
        also = " et son compte Microsoft pourront"
    elif account.auth_source == Source.LDAP:
        also = " et son entrée de l'annuaire pourront"
    else:
        also = " pourra"
    return f"Si la personne revient, créez-lui un nouveau compte\u00a0: son adresse e-mail{also} resservir."


@admin_access("accounts_admin", write=True)
@require_http_methods(["GET", "POST"])
def user_delete(request, pk):
    """Suppression définitive d'un compte désactivé (accounts.services.delete_account).

    GET : ce qui part et ce qui reste, sans rien modifier. POST : suppression, avec une double authentification de
    moins de 5 minutes (code de l'application demandé sur la page sinon, comme pour la réinitialisation de la double
    authentification). Compte actif ou son propre compte : la page l'explique, sans formulaire."""
    account = get_object_or_404(StaffUser.objects.select_related("teacher"), pk=pk)
    refused = manageable_or_refused(request, account)
    if refused:
        return refused
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    title = f"Supprimer définitivement le compte {de(account.full_name)}\u00a0?"
    refusal = deletion_refusal(account, request.user)
    if refusal:
        if request.method == "POST":
            messages.error(request, refusal)
            return redirect(edit_url)
        # Page de refus : titre sans question. Son propre compte ne se supprime jamais depuis sa session ; un compte
        # actif, une fois désactivé (« pour l'instant »).
        own = account.pk == request.user.pk
        return page(
            request,
            "administration/admin_user_delete.html",
            "users",
            f"Supprimer le compte {de(account.full_name)}",
            refusal=refusal,
            refusal_title="Suppression impossible" if own else "Suppression impossible pour l'instant",
            edit_url=edit_url,
        )
    proven, code_error = (
        recent_proof.verify_posted_code(request, "delete_account")
        if request.method == "POST"
        else (recent_proof.is_recent(request), "")
    )
    if request.method == "POST" and proven:
        name, email, teacher = account.full_name, account.email, account.teacher
        try:
            removed_address = account_services.delete_account(account, by=request.user, request=request)
        except ValueError as error:
            messages.error(request, str(error))
            exists = StaffUser.objects.filter(pk=pk).exists()
            return redirect(edit_url if exists else reverse("administration:users"))
        text = (
            f"Le compte {de(name)} est supprimé. Son nom reste affiché dans l'historique et les journaux. "
            f"L'adresse {email} peut servir à créer un nouveau compte."
        )
        if removed_address:
            text += f" L'adresse de notification {de(teacher.display_name)} est retirée de sa fiche."
        messages.success(request, text)
        return redirect("administration:users")
    removed_address = account_services.notification_address_to_remove(account, account.teacher)
    removed, kept = deletion_points(
        account, account_services.deletion_counts(account), removed_address, SiteSettings.load()
    )
    return page(
        request,
        "administration/admin_user_delete.html",
        "users",
        title,
        lead=(
            f"Le compte {de(account.full_name)} ({account.email}) est désactivé. Le supprimer l'efface pour de "
            "bon\u00a0: relisez ce qui part et ce qui reste avant de confirmer."
        ),
        removed=removed,
        kept=kept,
        reuse=reuse_text(account),
        edit_url=edit_url,
        # Double authentification de plus de 5 minutes : le code de l'application est demandé sur cette page.
        code_needed=not proven,
        code_error=code_error,
        code_field=recent_proof.CODE_FIELD,
        can_enter_code=recent_proof.can_enter_code(request.user),
    )
