"""Administration : relier un compte existant à l'annuaire de la collectivité, ou le repasser en compte local
(docs/cadrage/05-connexion-annuaire.md, section 9).

Tiré de views_accounts.py en version 1.4.0 (taille du fichier) ; les adresses et les vues n'ont pas changé. Réservé à
l'administrateur : un gestionnaire crée un compte de l'annuaire, mais ne change pas la connexion d'un compte existant.
"""

from django.contrib import messages
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from accounts import services as account_services
from administration.common import TOO_MANY_MAILS, Source, allow_mail_action, page, posted_data
from administration.decorators import administrator_required, manageable_or_refused
from administration.forms_admin import DirectoryLinkForm
from administration.views_accounts import entry_text, ldap_link_refusal
from core.francais import de
from core.models import StaffUser


@administrator_required
@require_http_methods(["GET", "POST"])
def user_ldap_link(request, pk):
    """Passer un compte local à l'annuaire, ou relier de nouveau un compte de l'annuaire (section 9.3).

    La page demande l'adresse de l'entrée ; l'enregistrement la cherche dans l'annuaire, puis la bascule est faite
    par accounts.services.switch_auth_source (qui ferme les sessions, écrit le journal et envoie l'e-mail).
    """
    account = get_object_or_404(StaffUser, pk=pk)
    refused = manageable_or_refused(request, account)
    if refused:
        return refused
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    relink = account.auth_source == Source.LDAP
    title = f"Relier {'de nouveau ' if relink else ''}le compte {de(account.full_name)} à l'annuaire"
    refusal = ldap_link_refusal(account)
    if refusal:
        if request.method == "POST":
            messages.error(request, refusal)
            return redirect(edit_url)
        # Page d'explication plutôt qu'une redirection : l'adresse a pu être ouverte directement.
        return page(
            request, "administration/admin_user_ldap_link.html", "users", title, refusal=refusal, edit_url=edit_url
        )
    form = DirectoryLinkForm(posted_data(request), account=account)
    if request.method == "POST" and form.is_valid():
        if not allow_mail_action(request):
            form.add_error(None, TOO_MANY_MAILS)
        else:
            try:
                sent = account_services.switch_auth_source(
                    account,
                    Source.LDAP,
                    external_id=form.entry.external_id,
                    reset_mfa=form.cleaned_data["reset_mfa"],
                    by=request.user,
                    request=request,
                )
            except ValueError as error:
                form.add_error(None, str(error))  # message affichable (rôle relu en base, entrée reliée entre-temps…)
            except IntegrityError:
                # Deux administrateurs ont relié la même entrée au même instant : la base a refusé le second.
                form.add_error("address", account_services.ENTRY_ALREADY_LINKED)
            else:
                text = f"Le compte {de(account.full_name)} est relié à {entry_text(form.entry)}."
                if sent and account.has_mfa:
                    text += (
                        f" Un e-mail part dans quelques minutes à {account.email}\u00a0: il lui indique de se "
                        "connecter désormais avec le mot de passe de sa session."
                    )
                elif sent:
                    text += f" Un e-mail d'activation part dans quelques minutes à {account.email}."
                elif not account.is_active:
                    text += " Le compte est désactivé\u00a0: aucun e-mail n'a été envoyé."
                else:
                    text += " Sa double authentification est conservée\u00a0: aucun e-mail n'a été envoyé."
                messages.success(request, text)
                return redirect(edit_url)
    points = [
        "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro.",
        "Après l'enregistrement, le nom de l'entrée trouvée s'affiche\u00a0: s'il ne correspond pas à la personne, "
        "reliez de nouveau le compte.",
    ]
    if relink:
        # Re-liaison à la même entrée : services.switch_auth_source applique la règle du déblocage (section 8.4).
        # Le compteur de l'annuaire n'est pas remis à zéro : un seul essai rendu SI l'accès était suspendu (sinon
        # l'agent garde au plus ses essais restants), comme le dit le message de « Débloquer le compte ».
        points[0] = (
            "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro. Si l'entrée "
            "trouvée est celle déjà reliée, le compteur de l'annuaire n'est pas remis à zéro\u00a0: si la connexion "
            "par l'annuaire était bloquée, un seul nouvel essai de mot de passe est rendu, comme par "
            "«\u00a0Débloquer\u00a0»."
        )
        points[:0] = [
            "Le compte est relié à l'entrée trouvée\u00a0: l'ancienne entrée ne permet plus de se connecter.",
            "Si la case est cochée, la double authentification est réinitialisée et un e-mail d'activation est "
            "envoyé\u00a0: la personne enregistrera de nouveau son téléphone.",
        ]
    else:
        points[:0] = [
            "Le mot de passe propre à cette application est désactivé\u00a0: les liens d'invitation ou de "
            "réinitialisation déjà envoyés ne fonctionnent plus."
            if account.is_local
            else "Le compte n'est plus relié à son compte Microsoft\u00a0: l'identifiant Microsoft est remplacé par "
            "celui de l'entrée de l'annuaire.",
            "La personne se connectera sur la page de connexion habituelle, avec le mot de passe de "
            "sa session et le code de son application d'authentification.",
            "Si sa double authentification est déjà activée (et que la case n'est pas cochée), elle la garde. "
            "Sinon, un e-mail d'activation lui est envoyé.",
        ]
    return page(
        request,
        "administration/admin_user_ldap_link.html",
        "users",
        title,
        "Le mot de passe de l'agent sera vérifié par l'annuaire de la collectivité\u00a0; l'application ne le "
        "conserve jamais.",
        form=form,
        account=account,
        relink=relink,
        points=points,
        edit_url=edit_url,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def user_ldap_unlink(request, pk):
    """Repasser un compte de l'annuaire en compte local, avec une invitation (section 9.4).

    Possible même quand la connexion par l'annuaire est désactivée : c'est la sortie de secours (section 12.1).
    """
    account = get_object_or_404(StaffUser, pk=pk)
    refused = manageable_or_refused(request, account)
    if refused:
        return refused
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    title = f"Repasser le compte {de(account.full_name)} en compte local\u00a0?"
    if account.auth_source != Source.LDAP:
        # Compte local, ou compte Microsoft (il a sa propre page : administration/views_oidc.py). Même règle que le
        # bouton de la fiche (can_ldap_unlink).
        refusal = account_services.ALREADY_LOCAL if account.is_local else "Ce compte n'est pas relié à l'annuaire."
        if request.method == "POST":
            messages.info(request, refusal)
            return redirect(edit_url)
        return page(
            request,
            "administration/admin_user_ldap_unlink.html",
            "users",
            title,
            refusal=refusal,
            edit_url=edit_url,
        )
    if request.method == "POST":
        if not allow_mail_action(request):
            messages.error(request, TOO_MANY_MAILS)
            return redirect(edit_url)
        try:
            sent = account_services.switch_auth_source(account, Source.LOCAL, by=request.user, request=request)
        except ValueError as error:
            messages.error(request, str(error))  # déjà repassé en local entre-temps
            return redirect(edit_url)
        text = (
            f"Le compte {de(account.full_name)} n'est plus relié à l'annuaire\u00a0: c'est de nouveau un compte local."
        )
        if sent:
            text += (
                f" Une invitation part dans quelques minutes à {account.email}\u00a0: la personne y choisira son "
                "mot de passe."
            )
        else:
            text += " Le compte est désactivé\u00a0: aucune invitation n'a été envoyée."
        messages.success(request, text)
        return redirect(edit_url)
    if account.is_active:
        invitation = (
            f"Une invitation est envoyée à {account.email}\u00a0: la personne y choisira son mot de passe. "
            "D'ici là, elle ne peut plus se connecter."
        )
    else:
        invitation = (
            "Le compte est désactivé\u00a0: aucune invitation n'est envoyée. Vous pourrez la renvoyer après "
            "l'avoir réactivé."
        )
    return page(
        request,
        "administration/admin_user_ldap_unlink.html",
        "users",
        title,
        lead=(
            "La personne se connectera de nouveau avec un mot de passe propre à cette application, et non plus avec "
            "le mot de passe de sa session. C'est la solution quand ce mot de passe a expiré, ou quand elle n'ouvre "
            "jamais de session sur un poste de la collectivité."
        ),
        points=[
            "Le compte n'est plus relié à l'annuaire\u00a0: l'identifiant de son entrée est effacé.",
            invitation,
            "Sa double authentification est conservée.",
            "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro.",
        ],
        edit_url=edit_url,
    )
