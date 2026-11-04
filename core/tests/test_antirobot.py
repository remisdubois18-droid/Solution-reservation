"""Anti-robot : la date d'expiration est protégée par la signature (audit securite-applicative#3).

Défi = SHA-256(sel + nombre) et la date d'expiration est écrite à la fin du sel. Faire passer les premiers chiffres
du nombre à la fin du sel ne change pas le calcul : sans signature du sel, la date était multipliée par 10, 100 ou
1000 (défi valable des siècles), et une date au-delà de l'an 9999 provoquait une erreur 500 à volonté.
"""

import base64
import json
from unittest import mock

from django.test import TestCase

from core import antirobot
from core.models import UsedChallenge


def _decode(proof):
    return json.loads(base64.b64decode(proof))


def _encode(payload):
    return base64.b64encode(json.dumps(payload).encode()).decode()


def _move_digits(payload, count):
    """Déplace `count` chiffres du début du nombre vers la fin du sel : même chaîne hachée, autre date."""
    digits = str(payload["number"])
    return {**payload, "salt": payload["salt"] + digits[:count], "number": int(digits[count:])}


class SignedSaltTests(TestCase):
    def solved(self, minimum_digits=4):
        """Une preuve dont le nombre a assez de chiffres pour en déplacer trois et en garder un.

        Le chiffre qui suit ceux qu'on déplace (2e et 4e) n'est jamais 0 : sinon le nombre restant perdrait ce 0, la
        chaîne hachée changerait, et le défi trafiqué serait refusé dès le calcul, même sans la signature du sel (le
        test passerait alors sans la correction).
        """
        while True:
            challenge = antirobot.create_challenge(max_number=50_000)
            payload = _decode(antirobot.solve(challenge))
            digits = str(payload["number"])
            if len(digits) >= minimum_digits and digits[1] != "0" and digits[3] != "0":
                return payload

    def test_un_chiffre_deplace_est_refuse(self):
        payload = self.solved()
        forged = _move_digits(payload, 1)
        self.assertFalse(antirobot.verify(_encode(forged)))
        self.assertFalse(UsedChallenge.objects.exists())
        # La vraie preuve reste valable (le refus n'a rien consommé).
        self.assertTrue(antirobot.verify(_encode(payload)))

    def test_trois_chiffres_deplaces_refuses_sans_erreur_a_chaque_envoi(self):
        payload = self.solved()
        forged = _encode(_move_digits(payload, 3))
        for _ in range(5):
            self.assertFalse(antirobot.verify(forged))
        self.assertFalse(UsedChallenge.objects.exists())

    def test_date_lointaine_refusee_meme_avec_une_signature_valable(self):
        """Seconde barrière : même signée, une échéance au-delà de la durée de validité est refusée."""
        challenge = antirobot.create_challenge(max_number=50)
        later = antirobot.time.time() - antirobot.VALIDITY_SECONDS - 60
        with mock.patch.object(antirobot.time, "time", return_value=later):
            # Défi émis « dans le passé » : son échéance est déjà dépassée, il est refusé.
            old = antirobot.solve(antirobot.create_challenge(max_number=50))
        self.assertFalse(antirobot.verify(old))
        # Défi dont la date est réécrite très loin : la signature ne correspond plus, et la borne refuserait aussi.
        payload = _decode(antirobot.solve(challenge))
        prefix, _, expires = payload["salt"].partition("expires=")
        far = {**payload, "salt": f"{prefix}expires={int(expires) * 10}"}
        self.assertFalse(antirobot.verify(_encode(far)))

    def test_date_hors_calendrier_sans_erreur(self):
        """Échéance d'une année > 9999 : simple refus, jamais une ValueError."""
        far_future = antirobot.time.time() + 10**12
        with mock.patch.object(antirobot.time, "time", return_value=far_future):
            proof = antirobot.solve(antirobot.create_challenge(max_number=50))
            self.assertFalse(antirobot.verify(proof))
        self.assertFalse(UsedChallenge.objects.exists())

    def test_defi_valable_accepte_une_seule_fois(self):
        proof = antirobot.solve(antirobot.create_challenge(max_number=50))
        self.assertTrue(antirobot.verify(proof))
        self.assertFalse(antirobot.verify(proof))
        used = UsedChallenge.objects.get()
        remaining = (used.expires_at.timestamp() - antirobot.time.time())
        self.assertLessEqual(remaining, antirobot.VALIDITY_SECONDS)
