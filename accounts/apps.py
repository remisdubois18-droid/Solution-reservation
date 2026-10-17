from django.apps import AppConfig
from django.core import checks


def check_ldap_configuration(app_configs=None, **kwargs):
    """Contrôle Django (manage.py check, migrate…) : un avertissement resco.W101 par problème de configuration
    de l'annuaire LDAP (docs/cadrage/05-connexion-annuaire.md, D17).

    Un AVERTISSEMENT, jamais une erreur : une erreur bloquerait `migrate` et le démarrage, alors qu'une faute de
    frappe dans cette option facultative doit seulement fermer la connexion par l'annuaire. Fonction désactivée
    (RESCO_LDAP_URI vide) : rien à signaler, et la bibliothèque ldap3 n'est pas chargée.
    """
    from accounts import directory

    if not directory.is_enabled():
        return []
    hint = (
        "La connexion par l'annuaire reste fermée tant que ce point n'est pas corrigé "
        "(les comptes locaux ne sont pas concernés). Voir docs/exploitation/annuaire-ldap.md et "
        "« sudo resco-manage ldap_check »."
    )
    return [checks.Warning(problem, hint=hint, id="resco.W101") for problem in directory.config_problems()]


def _totp_key_problem():
    """Message si la clé RESCO_TOTP_KEY manque en production ou en recette (core/totp_key.py), sinon None."""
    from django.conf import settings

    from core import totp_key

    if not settings.IS_PRODUCTION_LIKE:
        return None
    try:
        totp_key.current_key()
    except totp_key.KeyUnavailable:
        return totp_key.MISSING_KEY_MESSAGE
    return None


TOTP_KEY_HINT = "deploy/upgrade.sh la génère ; sinon voir docs/exploitation/configuration.md (RESCO_TOTP_KEY)."


def check_totp_key(app_configs=None, **kwargs):
    """Contrôle Django (manage.py check, migrate…) de la clé RESCO_TOTP_KEY, en production et en recette.

    - AVERTISSEMENT resco.W102 si elle manque (une erreur bloquerait aussi une restauration de secours) : sans
      elle, aucun secret de double authentification ne peut être lu ni écrit ;
    - AVERTISSEMENT resco.W103 si elle est identique à RESCO_SECRET_KEY ou RESCO_LINK_KEY : elle doit pouvoir être
      changée, sauvegardée et perdue indépendamment des autres.
    """
    from django.conf import settings

    problem = _totp_key_problem()
    if problem:
        return [checks.Warning(problem, hint=TOTP_KEY_HINT, id="resco.W102")]
    key = settings.RESCO_TOTP_KEY.strip()
    if settings.IS_PRODUCTION_LIKE and key in (settings.SECRET_KEY, settings.RESCO_LINK_KEY):
        return [
            checks.Warning(
                "RESCO_TOTP_KEY doit être différente de RESCO_SECRET_KEY et de RESCO_LINK_KEY.",
                hint="Générez-en une : python3 -c 'import secrets; print(secrets.token_urlsafe(64))'.",
                id="resco.W103",
            )
        ]
    return []


def check_totp_key_deploy(app_configs=None, **kwargs):
    """« manage.py check --deploy » (scripts/check_deploy.sh, recette) : ERREUR resco.E102 si la clé manque."""
    problem = _totp_key_problem()
    return [checks.Error(problem, hint=TOTP_KEY_HINT, id="resco.E102")] if problem else []


def check_oidc_configuration(app_configs=None, **kwargs):
    """Contrôle Django : un avertissement resco.W104 par problème de configuration du fournisseur d'identité
    (OIDC, docs/cadrage/06-connexion-oidc.md, O3). Avertissement, jamais une erreur, comme pour l'annuaire.
    Fonction désactivée (RESCO_OIDC_ISSUER vide) : rien à signaler."""
    from accounts import oidc

    if not oidc.is_enabled():
        return []
    # Seuls les problèmes de config_problems() FERMENT la fonction. Les deux autres textes sont de simples
    # avertissements : valeur ignorée de RESCO_OIDC_TRUST_MFA (le code reste demandé), secret client à renouveler.
    # L'indication ne dit pas « ouverte » : avec un secret expiré, Microsoft refuse lui-même toute connexion.
    closed_hint = (
        "La connexion par le compte Microsoft reste fermée tant que ce point n'est pas corrigé (les comptes locaux "
        "ne sont pas concernés). Voir docs/exploitation/connexion-oidc.md et « sudo resco-manage oidc_check »."
    )
    warning_hint = (
        "Avertissement seulement : l'application ne ferme pas la connexion par le compte Microsoft pour ce point. "
        "Voir docs/exploitation/connexion-oidc.md (§8.1 pour le secret, §6.3 pour RESCO_OIDC_TRUST_MFA) et "
        "« sudo resco-manage oidc_check »."
    )
    warnings = [checks.Warning(problem, hint=closed_hint, id="resco.W104") for problem in oidc.config_problems()]
    warnings += [
        checks.Warning(text, hint=warning_hint, id="resco.W104")
        for text in (oidc.trust_mfa_problem(), oidc.secret_warning())
        if text
    ]
    return warnings


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "Connexion des agents"

    def ready(self):
        # L'empreinte factice (utilisée pour qu'un compte inconnu prenne autant de temps qu'un
        # compte réel) est calculée au démarrage : sans cela, la toute première tentative sur un
        # compte inconnu serait nettement plus lente que les suivantes.
        from accounts.authentication import dummy_password_hash

        dummy_password_hash()
        checks.register(check_ldap_configuration)
        checks.register(check_totp_key, checks.Tags.security)
        checks.register(check_totp_key_deploy, checks.Tags.security, deploy=True)
        checks.register(check_oidc_configuration)
