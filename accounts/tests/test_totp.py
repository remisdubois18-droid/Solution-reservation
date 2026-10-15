"""Double authentification TOTP (RFC 4226 et RFC 6238) : vecteurs officiels et règles de vérification (ENF-04)."""

import base64

from django.test import SimpleTestCase

from accounts import totp

# Secrets de la RFC 6238 (annexe B) : la même graine répétée, de 20, 32 et 64 octets.
SEED_SHA1 = b"12345678901234567890"
SEED_SHA256 = b"12345678901234567890123456789012"
SEED_SHA512 = b"1234567890123456789012345678901234567890123456789012345678901234"

# (instant en secondes Unix, code à 8 chiffres attendu) — tableau de l'annexe B de la RFC 6238.
RFC_6238_VECTORS = {
    "sha1": (
        SEED_SHA1,
        [
            (59, "94287082"),
            (1111111109, "07081804"),
            (1111111111, "14050471"),
            (1234567890, "89005924"),
            (2000000000, "69279037"),
            (20000000000, "65353130"),
        ],
    ),
    "sha256": (
        SEED_SHA256,
        [
            (59, "46119246"),
            (1111111109, "68084774"),
            (1111111111, "67062674"),
            (1234567890, "91819424"),
            (2000000000, "90698825"),
            (20000000000, "77737706"),
        ],
    ),
    "sha512": (
        SEED_SHA512,
        [
            (59, "90693936"),
            (1111111109, "25091201"),
            (1111111111, "99943326"),
            (1234567890, "93441116"),
            (2000000000, "38618901"),
            (20000000000, "47863826"),
        ],
    ),
}

# Valeurs de la RFC 4226 (annexe D), codes à 6 chiffres pour les compteurs 0 à 9.
RFC_4226_VECTORS = ["755224", "287082", "359152", "969429", "338314", "254676", "287922", "162583", "399871", "520489"]


class Rfc4226Tests(SimpleTestCase):
    def test_vecteurs_hotp(self):
        for counter, expected in enumerate(RFC_4226_VECTORS):
            with self.subTest(counter=counter):
                self.assertEqual(totp.hotp(SEED_SHA1, counter), expected)


class Rfc6238Tests(SimpleTestCase):
    def test_vecteurs_officiels(self):
        for algorithm, (seed, vectors) in RFC_6238_VECTORS.items():
            for timestamp, expected in vectors:
                with self.subTest(algorithm=algorithm, timestamp=timestamp):
                    self.assertEqual(totp.totp(seed, at=timestamp, digits=8, algorithm=algorithm), expected)

    def test_parametres_par_defaut_sha1_6_chiffres_30_secondes(self):
        # Les 6 derniers chiffres du vecteur à 8 chiffres : c'est ce que lisent les applications.
        self.assertEqual(totp.totp(SEED_SHA1, at=59), "287082")
        self.assertEqual(totp.STEP_SECONDS, 30)
        self.assertEqual(totp.DIGITS, 6)
        self.assertEqual(totp.WINDOW, 1)

    def test_le_code_change_toutes_les_30_secondes(self):
        self.assertEqual(totp.totp(SEED_SHA1, at=30), totp.totp(SEED_SHA1, at=59))
        self.assertNotEqual(totp.totp(SEED_SHA1, at=29), totp.totp(SEED_SHA1, at=30))

    def test_zeros_initiaux_conserves(self):
        # 07081804 → 6 chiffres : « 081804 » (le zéro de tête ne disparaît pas).
        self.assertEqual(totp.totp(SEED_SHA1, at=1111111109), "081804")


class SecretTests(SimpleTestCase):
    def test_secret_genere(self):
        secret = totp.generate_secret()
        self.assertEqual(len(secret), 32)
        self.assertRegex(secret, r"^[A-Z2-7]{32}$")
        self.assertEqual(len(totp.decode_secret(secret)), 20)  # 160 bits
        self.assertNotEqual(secret, totp.generate_secret())

    def test_secret_au_format_texte_en_groupes_de_4(self):
        self.assertEqual(totp.format_secret("ABCDEFGHIJKLMNOP"), "ABCD EFGH IJKL MNOP")

    def test_decodage_tolere_espaces_minuscules_et_tirets(self):
        secret = totp.generate_secret()
        written = totp.format_secret(secret).lower().replace(" ", "-")
        self.assertEqual(totp.decode_secret(written), totp.decode_secret(secret))

    def test_secret_invalide(self):
        with self.assertRaises(ValueError):
            totp.decode_secret("pas du base 32 !!!")

    def test_adresse_de_provisionnement(self):
        uri = totp.provisioning_uri(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", "agent@example.fr", "Conservatoire de Montluçon"
        )
        self.assertTrue(uri.startswith("otpauth://totp/Conservatoire%20de%20Montlu%C3%A7on:agent@example.fr?"))
        for part in (
            "secret=ABCDEFGHIJKLMNOPQRSTUVWXYZ234567",
            "issuer=Conservatoire%20de%20Montlu%C3%A7on",
            "algorithm=SHA1",
            "digits=6",
            "period=30",
        ):
            self.assertIn(part, uri)


class VerifyTests(SimpleTestCase):
    SECRET = base64.b32encode(SEED_SHA1).decode()
    NOW = 1_800_000_015  # milieu d'une période de 30 secondes

    def code_at(self, offset_steps):
        return totp.totp(SEED_SHA1, at=self.NOW + offset_steps * 30)

    def test_code_courant_accepte(self):
        step = totp.verify(self.SECRET, self.code_at(0), at=self.NOW)
        self.assertEqual(step, totp.time_step(self.NOW))

    def test_tolerance_d_un_pas_avant_et_apres(self):
        self.assertIsNotNone(totp.verify(self.SECRET, self.code_at(-1), at=self.NOW))
        self.assertIsNotNone(totp.verify(self.SECRET, self.code_at(1), at=self.NOW))

    def test_code_expire_ou_trop_en_avance_refuse(self):
        self.assertIsNone(totp.verify(self.SECRET, self.code_at(-2), at=self.NOW))
        self.assertIsNone(totp.verify(self.SECRET, self.code_at(2), at=self.NOW))

    def test_code_faux_refuse(self):
        wrong = "000000" if self.code_at(0) != "000000" else "111111"
        self.assertIsNone(totp.verify(self.SECRET, wrong, at=self.NOW))

    def test_espaces_et_tirets_ignores(self):
        code = self.code_at(0)
        self.assertIsNotNone(totp.verify(self.SECRET, f"{code[:3]} {code[3:]}", at=self.NOW))
        self.assertIsNotNone(totp.verify(self.SECRET, f"{code[:3]}-{code[3:]}", at=self.NOW))

    def test_formats_invalides_refuses(self):
        for bad in ("", None, "12345", "1234567", "abcdef", "12 34 5a", "１２３４５６"):
            with self.subTest(code=bad):
                self.assertIsNone(totp.verify(self.SECRET, bad, at=self.NOW))

    def test_secret_invalide_refuse_sans_erreur(self):
        self.assertIsNone(totp.verify("!!!", "123456", at=self.NOW))
        self.assertIsNone(totp.verify("", "123456", at=self.NOW))

    def test_anti_rejeu_un_pas_deja_utilise_est_refuse(self):
        step = totp.verify(self.SECRET, self.code_at(0), at=self.NOW)
        # Même code, même instant, mais le pas est déjà « consommé ».
        self.assertIsNone(totp.verify(self.SECRET, self.code_at(0), at=self.NOW, last_step=step))
        # Un code d'un pas ANTÉRIEUR au dernier pas utilisé est refusé lui aussi.
        self.assertIsNone(totp.verify(self.SECRET, self.code_at(-1), at=self.NOW, last_step=step))
        # Le code du pas suivant reste accepté.
        self.assertEqual(totp.verify(self.SECRET, self.code_at(1), at=self.NOW, last_step=step), step + 1)

    def test_comparaison_a_temps_constant(self):
        # On vérifie que la comparaison passe par hmac.compare_digest (et non par « == »).
        from unittest import mock

        with mock.patch.object(totp.hmac, "compare_digest", wraps=totp.hmac.compare_digest) as spy:
            totp.verify(self.SECRET, "123456", at=self.NOW)
        # Une comparaison par pas de la fenêtre (3), toujours toutes effectuées.
        self.assertEqual(spy.call_count, 3)
