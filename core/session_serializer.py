"""Format des sessions de l'application : celui de Django (JSON), avec les secrets TOTP en attente CHIFFRÉS.

Pourquoi : les sessions sont gardées en base (table django_session), signées mais PAS chiffrées : leur contenu se lit
sans aucune clé. Deux pages gardent un instant dans la session le secret qui deviendra celui de l'agent :

- l'activation d'un téléphone (page mfa_setup : étape de 20 minutes au plus, ENROLLMENT_SECONDS ; après une étape
  expirée, la clé reste dans la session du même navigateur, pour le même compte, afin que le code QR déjà scanné
  revienne à la reconnexion), clé « pre_mfa_secret » (accounts.authentication.SESSION_SECRET) ;
- le changement de téléphone de l'agent connecté (page mfa_change_phone, 15 minutes au plus), clé
  « phone_change_secret » (accounts.views_security.PHONE_SECRET ; relecture 1 du chantier administration).

Une copie de la base faite à ce moment (autre que les sauvegardes de scripts/backup.sh, qui n'enregistrent jamais cette
table) donnait ce secret en clair, alors que le secret enregistré est chiffré (core/totp_key.py) : il est donc chiffré
ici aussi, avec la même clé du serveur (RESCO_TOTP_KEY), comme les codes de secours gardés un instant en session
(accounts/recovery.py). Chaque clé a son propre contexte : un chiffré ne peut pas être recopié d'une clé à l'autre.

Le chiffrement est transparent : le code et les tests lisent et écrivent request.session["pre_mfa_secret"] en clair ;
seule la valeur écrite en base est chiffrée. Valeur illisible au retour (clé changée entre-temps, session ouverte
avant la mise à jour) : elle est oubliée, et la page tire un nouveau secret (un nouveau code QR à scanner).
Réglage : SESSION_SERIALIZER dans resco/settings.py.
"""

from django.core.signing import JSONSerializer

from core import totp_key

# Même nom que accounts.authentication.SESSION_SECRET (core n'importe pas accounts).
PENDING_SECRET_KEY = "pre_mfa_secret"
# Contexte lié au chiffré (core/totp_key.py) : ce chiffré ne peut servir à rien d'autre.
PENDING_SECRET_CONTEXT = b"session.pre_mfa_secret"
# Même nom que accounts.views_security.PHONE_SECRET (vérifié par accounts/tests/test_session_secret_chiffre.py).
PHONE_SECRET_KEY = "phone_change_secret"
PHONE_SECRET_CONTEXT = b"session.phone_change_secret"

# Clés de session chiffrées, chacune avec son contexte.
ENCRYPTED_KEYS = {
    PENDING_SECRET_KEY: PENDING_SECRET_CONTEXT,
    PHONE_SECRET_KEY: PHONE_SECRET_CONTEXT,
}


class SessionSerializer(JSONSerializer):
    def dumps(self, obj):
        if isinstance(obj, dict):
            encrypted = {
                key: totp_key.encrypt(obj[key], context=context)
                for key, context in ENCRYPTED_KEYS.items()
                if obj.get(key)
            }
            if encrypted:
                obj = {**obj, **encrypted}
        return super().dumps(obj)

    def loads(self, data):
        obj = super().loads(data)
        if isinstance(obj, dict):
            for key, context in ENCRYPTED_KEYS.items():
                if key not in obj:
                    continue
                try:
                    obj[key] = totp_key.decrypt(obj[key], context=context)
                except (ValueError, TypeError, totp_key.KeyUnavailable):
                    obj.pop(key)  # illisible : seul ce secret est oublié, pas la session
        return obj
