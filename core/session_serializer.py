"""Format des sessions de l'application : celui de Django (JSON), avec le secret TOTP en cours d'activation CHIFFRÉ.

Pourquoi : les sessions sont gardées en base (table django_session), signées mais PAS chiffrées : leur contenu se lit
sans aucune clé. Pendant l'activation d'un téléphone (page mfa_setup, 5 minutes au plus), la session contient le
secret qui deviendra celui de l'agent (accounts.authentication.SESSION_SECRET). Une copie de la base faite à ce
moment (autre que les sauvegardes de scripts/backup.sh, qui n'enregistrent jamais cette table) le donnait en clair,
alors que le secret enregistré est chiffré (core/totp_key.py) : il est donc chiffré ici aussi, avec la même clé du
serveur (RESCO_TOTP_KEY), comme les codes de secours gardés un instant en session (accounts/recovery.py).

Le chiffrement est transparent : le code et les tests lisent et écrivent request.session["pre_mfa_secret"] en clair ;
seule la valeur écrite en base est chiffrée. Valeur illisible au retour (clé changée entre-temps, session ouverte
avant la mise à jour) : elle est oubliée, et mfa_setup tire un nouveau secret (un nouveau code QR à scanner).
Réglage : SESSION_SERIALIZER dans resco/settings.py.
"""

from django.core.signing import JSONSerializer

from core import totp_key

# Même nom que accounts.authentication.SESSION_SECRET (core n'importe pas accounts).
PENDING_SECRET_KEY = "pre_mfa_secret"
# Contexte lié au chiffré (core/totp_key.py) : ce chiffré ne peut servir à rien d'autre.
PENDING_SECRET_CONTEXT = b"session.pre_mfa_secret"


class SessionSerializer(JSONSerializer):
    def dumps(self, obj):
        secret = obj.get(PENDING_SECRET_KEY) if isinstance(obj, dict) else None
        if secret:
            obj = {**obj, PENDING_SECRET_KEY: totp_key.encrypt(secret, context=PENDING_SECRET_CONTEXT)}
        return super().dumps(obj)

    def loads(self, data):
        obj = super().loads(data)
        if isinstance(obj, dict) and PENDING_SECRET_KEY in obj:
            try:
                obj[PENDING_SECRET_KEY] = totp_key.decrypt(obj[PENDING_SECRET_KEY], context=PENDING_SECRET_CONTEXT)
            except (ValueError, TypeError, totp_key.KeyUnavailable):
                obj.pop(PENDING_SECRET_KEY)  # illisible : seul le secret est oublié, pas la session
        return obj
