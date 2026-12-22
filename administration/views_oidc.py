"""Administration de la connexion par le compte Microsoft de la collectivité (OIDC, Microsoft Entra ID).

Référence : docs/cadrage/06-connexion-oidc.md (décisions O7 et O8). Deux pages, sur le modèle de « Relier à
l'annuaire » et « Repasser en local » (administration/views_admin.py) :
- user_oidc_link   : relier un compte (local, de l'annuaire, ou déjà Microsoft) au compte Microsoft dont la DSI a
                     fourni l'« ID d'objet ». Un NOUVEL identifiant réinitialise toujours la double authentification
                     et envoie un e-mail d'activation (accounts.services.switch_auth_source) ;
- user_oidc_unlink : repasser un compte Microsoft en compte local, avec une invitation. Possible même quand la
                     fonction est désactivée : c'est la sortie de secours.
Comme le reste de l'administration, ces pages ne parlent qu'à accounts.services, jamais à accounts.oidc.
"""

from django.contrib import messages
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from accounts import services as account_services
from administration.common import TOO_MANY_MAILS, allow_mail_action, page, posted_data
from administration.decorators import administrator_required, manageable_or_refused
from administration.forms_admin import OidcLinkForm
from administration.views_accounts import oidc_link_refusal
from core.francais import de
from core.models import StaffUser

Source = StaffUser.AuthSource


@administrator_required
@require_http_methods(["GET", "POST"])
def user_oidc_link(request, pk):
    """Relier un compte au compte Microsoft de l'agent (identifiant fourni par la DSI)."""
    account = get_object_or_404(StaffUser, pk=pk)
    refused = manageable_or_refused(request, account)
    if refused:
        return refused
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    relink = account.auth_source == Source.OIDC
    title = f"Relier le compte {de(account.full_name)} {'à un autre' if relink else 'au'} compte Microsoft"
    refusal = oidc_link_refusal(account)
    if refusal:
        if request.method == "POST":
            messages.error(request, refusal)
            return redirect(edit_url)
        return page(
            request, "administration/admin_user_oidc_link.html", "users", title, refusal=refusal, edit_url=edit_url
        )
    form = OidcLinkForm(posted_data(request), account=account)
    if request.method == "POST" and form.is_valid():
        if relink and form.external_id == account.external_id:
            # Même identifiant : rien n'est touché (ni sessions, ni compteurs, ni lien d'activation en cours).
            messages.info(request, f"Le compte {de(account.full_name)} est déjà relié à ce compte Microsoft.")
            return redirect(edit_url)
        if not allow_mail_action(request):
            form.add_error(None, TOO_MANY_MAILS)
        else:
            try:
                sent = account_services.switch_auth_source(
                    account, Source.OIDC, external_id=form.external_id, by=request.user, request=request
                )
            except ValueError as error:
                form.add_error(None, str(error))  # rôle relu en base, identifiant relié entre-temps…
            except IntegrityError:
                # Deux administrateurs ont relié le même compte Microsoft au même instant : la base a refusé le second.
                form.add_error("subject", account_services.OIDC_ID_ALREADY_LINKED)
            else:
                short = account_services.short_external_id(account.external_id)
                text = f"Le compte {de(account.full_name)} est relié au compte Microsoft d'identifiant {short}."
                if sent:
                    text += (
                        f" Un e-mail d'activation part dans quelques minutes à {account.email} : la personne s'y "
                        "connectera avec son compte Microsoft, puis enregistrera son téléphone."
                    )
                elif not account.is_active:
                    text += " Le compte est désactivé : aucun e-mail n'a été envoyé."
                messages.success(request, text)
                return redirect(edit_url)
    points = [
        "La personne se connectera sur la page « Connexion avec le compte Microsoft ».",
        "L'application ne peut pas vérifier l'identifiant saisi : s'il change, la double authentification est "
        "donc réinitialisée, et un e-mail d'activation est envoyé. Pour activer son accès, la personne devra se "
        "connecter avec ce compte Microsoft précis, puis enregistrer son téléphone. Une erreur de saisie ne donne "
        "donc accès à personne.",
        "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro.",
    ]
    if account.is_local:
        points.insert(
            1,
            "Le mot de passe propre à cette application est désactivé : les liens d'invitation ou de "
            "réinitialisation déjà envoyés ne fonctionnent plus.",
        )
    return page(
        request,
        "administration/admin_user_oidc_link.html",
        "users",
        title,
        "Le mot de passe de l'agent est vérifié par Microsoft ; l'application ne le voit jamais.",
        form=form,
        account=account,
        relink=relink,
        points=points,
        edit_url=edit_url,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def user_oidc_unlink(request, pk):
    """Repasser un compte Microsoft en compte local, avec une invitation."""
    account = get_object_or_404(StaffUser, pk=pk)
    refused = manageable_or_refused(request, account)
    if refused:
        return refused
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    title = f"Repasser le compte {de(account.full_name)} en compte local ?"
    if account.auth_source != Source.OIDC:
        refusal = "Ce compte n'est pas relié à un compte Microsoft."
        if request.method == "POST":
            messages.info(request, refusal)
            return redirect(edit_url)
        return page(
            request, "administration/admin_user_ldap_unlink.html", "users", title, refusal=refusal, edit_url=edit_url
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
        text = f"Le compte {de(account.full_name)} n'est plus relié à Microsoft : c'est de nouveau un compte local."
        if sent:
            text += (
                f" Une invitation part dans quelques minutes à {account.email} : la personne y choisira son "
                "mot de passe."
            )
        else:
            text += " Le compte est désactivé : aucune invitation n'a été envoyée."
        messages.success(request, text)
        return redirect(edit_url)
    if account.is_active:
        invitation = (
            f"Une invitation est envoyée à {account.email} : la personne y choisira son mot de passe. "
            "D'ici là, elle ne peut plus se connecter."
        )
    else:
        invitation = "Le compte est désactivé : aucune invitation n'est envoyée."
    return page(
        request,
        "administration/admin_user_ldap_unlink.html",
        "users",
        title,
        lead=(
            "La personne se connectera de nouveau avec un mot de passe propre à cette application, et non plus avec "
            "son compte Microsoft. C'est la solution si Microsoft est indisponible pour elle."
        ),
        points=[
            "Le compte n'est plus relié au compte Microsoft : son identifiant est effacé.",
            invitation,
            "Sa double authentification est conservée.",
        ],
        edit_url=edit_url,
    )
