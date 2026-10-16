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


def check_oidc_configuration(app_configs=None, **kwargs):
    """Contrôle Django : un avertissement resco.W102 par problème de configuration du fournisseur d'identité
    (OIDC, docs/cadrage/06-connexion-oidc.md, O3). Avertissement, jamais une erreur, comme pour l'annuaire.
    Fonction désactivée (RESCO_OIDC_ISSUER vide) : rien à signaler."""
    from accounts import oidc

    if not oidc.is_enabled():
        return []
    hint = (
        "La connexion par le compte Microsoft reste fermée tant que ce point n'est pas corrigé (les comptes locaux "
        "ne sont pas concernés). Voir docs/exploitation/connexion-oidc.md et « sudo resco-manage oidc_check »."
    )
    problems = oidc.config_problems() + [text for text in (oidc.trust_mfa_problem(), oidc.secret_warning()) if text]
    return [checks.Warning(problem, hint=hint, id="resco.W102") for problem in problems]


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
        checks.register(check_oidc_configuration)
