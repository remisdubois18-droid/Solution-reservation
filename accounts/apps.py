from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "Connexion des agents"

    def ready(self):
        # L'empreinte factice (utilisée pour qu'un compte inconnu prenne autant de temps qu'un
        # compte réel) est calculée au démarrage : sans cela, la toute première tentative sur un
        # compte inconnu serait nettement plus lente que les suivantes.
        from accounts.authentication import dummy_password_hash

        dummy_password_hash()
