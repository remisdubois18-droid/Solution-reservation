"""Codes de secours de la double authentification (téléphone perdu, cassé ou oublié).

Principe :
- 10 codes à usage unique, générés à l'activation de la double authentification (accounts.views.mfa_setup)
  et régénérables par l'agent connecté après un code TOTP valable (accounts.views_security.recovery_codes).
  Les nouveaux codes remplacent TOUS les anciens. Ils ne sont affichés qu'une fois.
- Format : 10 caractères tirés de 31 lettres et chiffres sans ambiguïté (pas de 0/O, 1/I/L), écrits en deux
  groupes « ABCDE-FGHJK » (environ 49 bits d'aléa par code). Saisie tolérante : minuscules, espaces, tirets.
- Stockage : seule l'empreinte HMAC-SHA256 du code (liée au numéro du compte) est en base, avec une clé dérivée
  de RESCO_TOTP_KEY (core/totp_key.py), qui n'est pas dans la base. Une copie de la base ne permet donc ni
  de lire les codes, ni de les retrouver par essais. Les codes sont assez aléatoires pour qu'une empreinte
  rapide suffise (inutile de les ralentir comme un mot de passe choisi par une personne).
- Consommation ATOMIQUE : un UPDATE conditionnel (« used_at IS NULL ») ; si deux requêtes présentent le même
  code au même instant, une seule gagne.
- Un code utilisé déclenche une ligne au journal (recovery_code_used) et un e-mail d'information à l'agent.
- La réinitialisation de la double authentification par un administrateur supprime tous les codes
  (accounts.services.reset_mfa et switch_auth_source).

Les échecs comptent exactement comme ceux d'un code TOTP (mêmes compteurs, mêmes limites de débit) : c'est la
vue qui s'en charge, comme pour le code TOTP. Page « Connexion avec l'annuaire » : le code de secours est
vérifié ET consommé AVANT toute liaison à l'annuaire (un code de secours = un seul essai de mot de passe ;
docs/cadrage/05-connexion-annuaire.md, D4).
"""

import hashlib
import hmac
import json
import re
import secrets

from django.db import transaction
from django.db.models import Q

from core import security, timeutils, totp_key
from core.models import SiteSettings, StaffRecoveryCode, StaffUser
from core.services import mail

CODE_COUNT = 10
CODE_LENGTH = 10
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
# Sous ce nombre de codes restants, l'agent est invité à en générer de nouveaux.
LOW_REMAINING = 3

# Clé de session : codes tout juste générés à l'activation, à montrer une fois (chiffrés, voir remember_new_codes).
SESSION_PENDING = "recovery_codes_pending"
PENDING_CONTEXT = b"session.recovery_codes"

_CLEAN = re.compile(r"[\s\-]")

# Issues de consume().
OK = "ok"
REPLAY = "replay"  # code juste, mais déjà utilisé
INVALID = "invalid"


def format_code(raw):
    """« ABCDEFGHJK » → « ABCDE-FGHJK »."""
    half = CODE_LENGTH // 2
    return f"{raw[:half]}-{raw[half:]}"


def normalize(text):
    """Code saisi → forme canonique (10 caractères de l'alphabet, en majuscules), ou None s'il est mal formé."""
    if not isinstance(text, str):
        return None
    cleaned = _CLEAN.sub("", text).upper()
    if len(cleaned) != CODE_LENGTH or any(char not in ALPHABET for char in cleaned):
        return None
    return cleaned


def _digest(master, user_pk, canonical):
    key = totp_key.hash_key(master, "recovery")
    return hmac.new(key, f"{user_pk}:{canonical}".encode("ascii"), hashlib.sha256).hexdigest()


def _candidate_hashes(user, canonical):
    """Empreintes possibles d'un code : une par clé connue (clé en service et anciennes clés d'une rotation)."""
    return [_digest(master, user.pk, canonical) for master in totp_key.known_keys()]


def generate(user):
    """Remplace tous les codes de l'agent par 10 nouveaux. Renvoie les codes en clair (à afficher une fois)."""
    master = totp_key.current_key()
    kid = totp_key.key_id(master)
    raw_codes = []
    while len(raw_codes) < CODE_COUNT:
        raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        if raw not in raw_codes:
            raw_codes.append(raw)
    now = timeutils.now()
    with transaction.atomic():
        # Verrou de ligne du compte : deux générations simultanées (deux onglets, activation) se suivent au lieu de
        # se croiser ; sinon chacune efface les anciens codes puis ajoute les siens, et les deux jeux restent valables.
        # reset_mfa et switch_auth_source, qui écrivent cette ligne, attendent aussi la fin d'une génération en cours.
        StaffUser.objects.select_for_update().only("pk").get(pk=user.pk)
        StaffRecoveryCode.objects.filter(user=user).delete()
        StaffRecoveryCode.objects.bulk_create(
            StaffRecoveryCode(user=user, code_hash=_digest(master, user.pk, raw), key_id=kid, created_at=now)
            for raw in raw_codes
        )
    return [format_code(raw) for raw in raw_codes]


def remaining(user):
    """Nombre de codes encore utilisables."""
    return StaffRecoveryCode.objects.filter(user=user, used_at__isnull=True).count()


def has_codes(user):
    """Vrai si des codes ont été générés (même tous utilisés) depuis la dernière activation."""
    return StaffRecoveryCode.objects.filter(user=user).exists()


def consume(user, text):
    """Vérifie un code de secours et le marque utilisé en une seule écriture. Renvoie OK, REPLAY ou INVALID.

    La distinction REPLAY / INVALID ne sert qu'au journal : l'agent voit le même message.
    """
    canonical = normalize(text)
    if canonical is None or user is None or not user.pk:
        return INVALID
    hashes = _candidate_hashes(user, canonical)
    updated = StaffRecoveryCode.objects.filter(user=user, code_hash__in=hashes, used_at__isnull=True).update(
        used_at=timeutils.now()
    )
    if updated:
        return OK
    if StaffRecoveryCode.objects.filter(user=user, code_hash__in=hashes).exists():
        return REPLAY
    return INVALID


def delete_all(user):
    """Supprime tous les codes de l'agent (réinitialisation de la double authentification)."""
    return StaffRecoveryCode.objects.filter(user=user).delete()[0]


def codes_under_old_keys():
    """Codes encore utilisables qui ont été hachés avec une autre clé que la clé en service (rotation)."""
    kid = totp_key.key_id(totp_key.current_key())
    return StaffRecoveryCode.objects.filter(Q(used_at__isnull=True) & ~Q(key_id=kid)).count()


def record_use(request, user):
    """Après un code de secours accepté : journal et e-mail d'information à l'agent. Renvoie le nombre restant."""
    left = remaining(user)
    security.log_event("recovery_code_used", request, user=user, remaining=left)
    context = {
        "site": SiteSettings.load(),
        "user": user,
        "remaining": left,
        "used_at": timeutils.now(),
        "low": left <= LOW_REMAINING,
    }
    # Chaque utilisation est un événement distinct : part aléatoire dans la clé de dédoublonnage.
    mail.enqueue("staff_recovery_code_used", user.email, context, f"recovery_used:{user.pk}:{secrets.token_hex(6)}")
    return left


# ---------------------------------------------------------------------------
# Codes générés à l'activation : montrés une fois, sur la page suivante
# ---------------------------------------------------------------------------


def remember_new_codes(request, codes):
    """Garde dans la session (côté serveur, CHIFFRÉS avec la clé du serveur) les codes à montrer une fois.

    Ils sont retirés de la session dès qu'ils sont affichés : en tête de la première page de l'espace agents
    (gabarit resco/staff_base.html, accounts.context_processors), ou sur la page « Codes de secours ».
    """
    request.session[SESSION_PENDING] = totp_key.encrypt(json.dumps(codes), context=PENDING_CONTEXT)


def has_pending(request):
    return bool(request.session.get(SESSION_PENDING))


def pop_pending(request):
    """Codes à montrer (et retirés de la session), ou None."""
    stored = request.session.pop(SESSION_PENDING, None)
    if not stored:
        return None
    try:
        codes = json.loads(totp_key.decrypt(stored, context=PENDING_CONTEXT))
    except (ValueError, TypeError):
        return None
    return codes if isinstance(codes, list) and all(isinstance(code, str) for code in codes) else None


def issue_on_enrollment(request, user):
    """À l'activation de la double authentification (après complete_login) : 10 codes, à montrer une fois."""
    codes = generate(user)
    remember_new_codes(request, codes)
    security.log_event("recovery_codes_generated", request, user=user, reason="enrollment")
    return codes
