"""Secret TOTP illisible avec la seule base (limite n° 2) : core/totp_key.py, migration 0004, commande totp_key.

- CipherTests : chiffrement et déchiffrement, nonce aléatoire, intégrité vérifiée (toute altération refusée),
  mauvaise clé, anciennes clés de rotation, contexte lié ;
- KeyTests : clé obligatoire en production et en recette, dérivée de SECRET_KEY en développement seulement ;
  contrôles Django resco.W102, resco.E102, resco.W103 ;
- FieldTests : en base, le secret n'apparaît jamais en clair ; en Python, il reste en clair (aucun téléphone à
  réactiver) ; valeur illisible = aucun code accepté, activation d'un nouveau téléphone fermée, valeur gardée ;
- MigrationTests : chiffrement des secrets existants et retour arrière (réversible, refus si clé absente) ;
- CommandTests : totp_key (état, --rechiffrer après une rotation, secrets illisibles, --generer).
"""

import base64
import io
from importlib import import_module
from unittest import mock

from django.core import checks
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from accounts import apps as accounts_apps
from accounts import totp
from accounts.authentication import consume_code
from accounts.tests.helpers import FIXED_TIME, clock_at, code_for, make_agent
from core import totp_key
from core.models import SecurityEvent, StaffUser

KEY_A = "cle-de-test-A-" + "a" * 40
KEY_B = "cle-de-test-B-" + "b" * 40

migration = import_module("core.migrations.0004_securite_comptes")


def raw_secret(user):
    """Valeur brute de la colonne totp_secret (sans déchiffrement)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT totp_secret FROM core_staffuser WHERE id = %s", [user.pk])
        return cursor.fetchone()[0]


def set_raw_secret(user, value):
    with connection.cursor() as cursor:
        cursor.execute("UPDATE core_staffuser SET totp_secret = %s WHERE id = %s", [value, user.pk])


B64URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def flip(value, position):
    """Change un caractère base64url de la partie chiffrée (altération) : le bit de poids fort de ses six bits.

    Ce bit compte toujours dans les octets décodés. Le dernier caractère porte aussi des bits de remplissage
    (80 octets = 106 caractères et 4 bits, puis 2 bits nuls) que le décodage ignore. L'ancienne altération
    (« A » ↔ autre lettre) changeait « A » en « B » : seulement les bits de remplissage, même valeur décodée, aucune
    erreur. Le test échouait donc une fois sur seize (étiquette tirée au hasard qui finit par quatre bits nuls),
    à n'importe quelle heure.
    """
    head, kid, blob = value.split(":", 2)
    char = B64URL[B64URL.index(blob[position]) ^ 0b100000]
    blob = blob[:position] + char + blob[position + 1 :]
    return f"{head}:{kid}:{blob}"


def decoded(value):
    """Octets de la partie chiffrée (nonce, texte chiffré, étiquette), tels que decrypt() les lit."""
    encoded = value.split(":", 2)[2]
    return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))


@override_settings(RESCO_TOTP_KEY=KEY_A, RESCO_TOTP_OLD_KEYS=[])
class CipherTests(SimpleTestCase):
    def test_aller_retour(self):
        secret = totp.generate_secret()
        value = totp_key.encrypt(secret)
        self.assertTrue(value.startswith(f"t1:{totp_key.key_id(KEY_A)}:"))
        self.assertNotIn(secret, value)
        self.assertEqual(totp_key.decrypt(value), secret)

    def test_nonce_aleatoire_deux_chiffres_differents(self):
        secret = totp.generate_secret()
        self.assertNotEqual(totp_key.encrypt(secret), totp_key.encrypt(secret))

    def test_toute_alteration_est_refusee(self):
        value = totp_key.encrypt(totp.generate_secret())
        blob_length = len(value.split(":", 2)[2])
        # Nonce (début), texte chiffré (milieu), étiquette (fin).
        for position in (0, 10, 25, 30, blob_length - 5, blob_length - 1):
            with self.subTest(position=position):
                altered = flip(value, position)
                self.assertNotEqual(decoded(altered), decoded(value))  # l'altération touche bien les octets
                with self.assertRaises(ValueError):
                    totp_key.decrypt(altered)

    def test_dernier_caractere_altere_meme_s_il_vaut_a(self):
        # Cas qui faisait échouer le test précédent une fois sur seize : étiquette qui finit par quatre bits nuls,
        # dernier caractère « A ». Nonces fixés : la valeur est toujours la même, le cas est rejoué à chaque fois.
        secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
        for number in range(256):
            nonce = bytes([number]) * totp_key.NONCE_BYTES
            with mock.patch.object(totp_key.secrets, "token_bytes", return_value=nonce):
                value = totp_key.encrypt(secret)
            if value.endswith("A"):
                break
        else:
            self.fail("aucune valeur chiffrée ne finit par « A »")
        self.assertEqual(totp_key.decrypt(value), secret)
        last = len(value.split(":", 2)[2]) - 1
        self.assertEqual(flip(value, last)[-1], "g")  # « A » (0) devient « g » (32) : un bit significatif
        with self.assertRaises(ValueError):
            totp_key.decrypt(flip(value, last))

    def test_valeur_tronquee_ou_mal_formee(self):
        value = totp_key.encrypt(totp.generate_secret())
        for bad in (value[:-10], "t1:abc", "t1:" + totp_key.key_id(KEY_A) + ":@@@", "JBSWY3DPEHPK3PXP", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                totp_key.decrypt(bad)

    def test_mauvaise_cle_refusee(self):
        value = totp_key.encrypt("SECRET")
        with override_settings(RESCO_TOTP_KEY=KEY_B), self.assertRaises(ValueError):
            totp_key.decrypt(value)

    def test_identifiant_de_cle_falsifie_refuse(self):
        """Une valeur chiffrée avec B mais présentée sous l'identifiant de A : l'étiquette ne correspond pas."""
        with override_settings(RESCO_TOTP_KEY=KEY_B):
            value = totp_key.encrypt("SECRET")
        forged = value.replace(totp_key.key_id(KEY_B), totp_key.key_id(KEY_A), 1)
        with self.assertRaises(ValueError):
            totp_key.decrypt(forged)

    def test_ancienne_cle_de_rotation_acceptee(self):
        value = totp_key.encrypt("SECRET")  # avec A
        with override_settings(RESCO_TOTP_KEY=KEY_B, RESCO_TOTP_OLD_KEYS=[KEY_A]):
            self.assertEqual(totp_key.decrypt(value), "SECRET")
            self.assertTrue(totp_key.encrypt("SECRET").startswith(f"t1:{totp_key.key_id(KEY_B)}:"))

    def test_contexte_lie(self):
        """Un chiffré produit pour un autre usage (codes de secours en session) n'est pas un secret TOTP valable."""
        value = totp_key.encrypt("SECRET", context=b"session.recovery_codes")
        with self.assertRaises(ValueError):
            totp_key.decrypt(value)
        self.assertEqual(totp_key.decrypt(value, context=b"session.recovery_codes"), "SECRET")

    def test_texte_trop_long_refuse(self):
        with self.assertRaises(ValueError):
            totp_key.encrypt("x" * (totp_key.MAX_PLAINTEXT_BYTES + 1))


class KeyTests(SimpleTestCase):
    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY="")
    def test_cle_obligatoire_en_production(self):
        with self.assertRaises(totp_key.KeyUnavailable):
            totp_key.current_key()
        with self.assertRaises(totp_key.KeyUnavailable):
            totp_key.encrypt("SECRET")

    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY="trop-courte")
    def test_cle_trop_courte_refusee(self):
        with self.assertRaises(totp_key.KeyUnavailable):
            totp_key.current_key()

    @override_settings(IS_PRODUCTION_LIKE=False, RESCO_TOTP_KEY="")
    def test_developpement_cle_derivee_de_secret_key(self):
        self.assertTrue(totp_key.current_key().startswith("dev-uniquement:"))

    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY="")
    def test_controles_django_cle_absente(self):
        self.assertEqual([m.id for m in accounts_apps.check_totp_key()], ["resco.W102"])
        errors = accounts_apps.check_totp_key_deploy()
        self.assertEqual([(m.id, m.level) for m in errors], [("resco.E102", checks.ERROR)])

    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY=KEY_A, SECRET_KEY=KEY_A)
    def test_controle_django_cle_identique_a_la_cle_secrete(self):
        self.assertEqual([m.id for m in accounts_apps.check_totp_key()], ["resco.W103"])
        self.assertEqual(accounts_apps.check_totp_key_deploy(), [])

    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY=KEY_A)
    def test_controles_django_cle_presente(self):
        self.assertEqual(accounts_apps.check_totp_key(), [])
        self.assertEqual(accounts_apps.check_totp_key_deploy(), [])

    def test_controles_enregistres(self):
        registered = checks.registry.registry.get_checks(include_deployment_checks=True)
        self.assertIn(accounts_apps.check_totp_key, registered)
        self.assertIn(accounts_apps.check_totp_key_deploy, registered)
        self.assertNotIn(accounts_apps.check_totp_key_deploy, checks.registry.registry.get_checks())


@override_settings(RESCO_TOTP_KEY=KEY_A, RESCO_TOTP_OLD_KEYS=[])
class FieldTests(TestCase):
    def test_en_base_le_secret_n_est_jamais_en_clair(self):
        user = make_agent()
        raw = raw_secret(user)
        self.assertTrue(raw.startswith("t1:"))
        self.assertNotIn(user.totp_secret, raw)
        self.assertEqual(StaffUser.objects.get(pk=user.pk).totp_secret, user.totp_secret)

    def test_update_et_values_list_passent_par_le_chiffrement(self):
        user = make_agent()
        secret = totp.generate_secret()
        StaffUser.objects.filter(pk=user.pk).update(totp_secret=secret)
        self.assertNotIn(secret, raw_secret(user))
        self.assertEqual(StaffUser.objects.filter(pk=user.pk).values_list("totp_secret", flat=True).get(), secret)

    def test_chaine_vide_reste_vide(self):
        user = make_agent(with_mfa=False)
        self.assertEqual(raw_secret(user), "")
        self.assertEqual(StaffUser.objects.filter(totp_secret="", pk=user.pk).count(), 1)
        self.assertIn(user, StaffUser.objects.invited() | StaffUser.objects.filter(pk=user.pk))

    def test_le_code_du_telephone_reste_valable(self):
        """Aucun agent n'a à réactiver son téléphone : le secret lu en base est celui du téléphone."""
        user = make_agent()
        fresh = StaffUser.objects.get(pk=user.pk)
        with clock_at():
            self.assertEqual(consume_code(fresh, code_for(user.totp_secret, FIXED_TIME)), "ok")

    def test_secret_illisible_echec_ferme(self):
        user = make_agent()
        secret = user.totp_secret
        stored = raw_secret(user)
        with override_settings(RESCO_TOTP_KEY=KEY_B), self.assertLogs("resco.security", level="ERROR"):
            fresh = StaffUser.objects.get(pk=user.pk)
            self.assertIsInstance(fresh.totp_secret, totp_key.UnreadableSecret)
            self.assertTrue(fresh.has_mfa)  # activation d'un autre téléphone toujours fermée
            with clock_at():
                self.assertEqual(consume_code(fresh, code_for(secret, FIXED_TIME)), "invalid")
            fresh.full_name = "Nom modifié"
            fresh.save()  # enregistrement complet : la valeur brute est réécrite telle quelle
        self.assertEqual(raw_secret(user), stored)
        self.assertEqual(StaffUser.objects.get(pk=user.pk).totp_secret, secret)  # bonne clé remise : tout revient

    def test_ancien_secret_en_clair_refuse_a_l_execution(self):
        """Après la migration, une valeur en clair (restaurée à la main, par exemple) n'est pas acceptée."""
        user = make_agent()
        set_raw_secret(user, user.totp_secret)
        with self.assertLogs("resco.security", level="ERROR"):
            fresh = StaffUser.objects.get(pk=user.pk)
        with clock_at():
            self.assertEqual(consume_code(fresh, code_for(user.totp_secret, FIXED_TIME)), "invalid")


@override_settings(RESCO_TOTP_KEY=KEY_A, RESCO_TOTP_OLD_KEYS=[])
class MigrationTests(TestCase):
    def schema_editor(self):
        return mock.Mock(connection=connection)

    def test_chiffre_les_secrets_existants_et_retour_arriere(self):
        users = [make_agent() for _ in range(3)]
        empty = make_agent(with_mfa=False)
        for user in users:
            set_raw_secret(user, user.totp_secret)  # état d'avant la migration : en clair
        migration.chiffrer_les_secrets(None, self.schema_editor())
        for user in users:
            raw = raw_secret(user)
            self.assertTrue(raw.startswith("t1:"))
            self.assertEqual(totp_key.decrypt(raw), user.totp_secret)
        self.assertEqual(raw_secret(empty), "")
        # Rejouer la migration ne chiffre pas deux fois.
        before = [raw_secret(user) for user in users]
        migration.chiffrer_les_secrets(None, self.schema_editor())
        self.assertEqual([raw_secret(user) for user in users], before)
        # Retour arrière : en clair, tel qu'avant.
        migration.dechiffrer_les_secrets(None, self.schema_editor())
        self.assertEqual([raw_secret(user) for user in users], [user.totp_secret for user in users])

    def test_retour_arriere_refuse_si_un_secret_est_illisible(self):
        user = make_agent()
        other = make_agent()
        with override_settings(RESCO_TOTP_KEY=KEY_B):
            set_raw_secret(user, totp_key.encrypt("SECRETCHIFFREAVECB"))
        with self.assertRaises(RuntimeError):
            migration.dechiffrer_les_secrets(None, self.schema_editor())
        self.assertTrue(raw_secret(other).startswith("t1:"))  # rien n'a été écrit

    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY="")
    def test_production_sans_cle_la_migration_echoue_s_il_y_a_des_secrets(self):
        with override_settings(IS_PRODUCTION_LIKE=False, RESCO_TOTP_KEY=KEY_A):
            user = make_agent()
        set_raw_secret(user, user.totp_secret)
        with self.assertRaises(totp_key.KeyUnavailable):
            migration.chiffrer_les_secrets(None, self.schema_editor())
        self.assertEqual(raw_secret(user), user.totp_secret)

    @override_settings(IS_PRODUCTION_LIKE=True, RESCO_TOTP_KEY="")
    def test_production_sans_cle_et_sans_secret_la_migration_passe(self):
        """Base neuve (installation, essai de restauration) : rien à chiffrer, la clé n'est pas exigée."""
        migration.chiffrer_les_secrets(None, self.schema_editor())


@override_settings(RESCO_TOTP_KEY=KEY_A, RESCO_TOTP_OLD_KEYS=[])
class CommandTests(TestCase):
    def run_command(self, *args):
        out = io.StringIO()
        call_command("totp_key", *args, stdout=out)
        return out.getvalue()

    def test_etat(self):
        make_agent()
        output = self.run_command()
        self.assertIn(f"Clé en service : {totp_key.key_id(KEY_A)}", output)
        self.assertIn("Secrets chiffrés avec la clé en service : 1", output)
        self.assertIn("ancienne clé (RESCO_TOTP_OLD_KEYS) : 0", output)
        self.assertNotIn(KEY_A, output)

    def test_rotation_complete(self):
        users = [make_agent() for _ in range(2)]
        with override_settings(RESCO_TOTP_KEY=KEY_B, RESCO_TOTP_OLD_KEYS=[KEY_A]):
            self.assertIn("ancienne clé (RESCO_TOTP_OLD_KEYS) : 2", self.run_command())
            output = self.run_command("--rechiffrer")
            self.assertIn("2 secret(s) rechiffré(s)", output)
            self.assertIn("ancienne clé (RESCO_TOTP_OLD_KEYS) : 0", output)
            self.assertEqual(SecurityEvent.objects.get(kind="totp_key_rotated").detail["accounts"], 2)
        # Sans l'ancienne clé : tout reste lisible.
        with override_settings(RESCO_TOTP_KEY=KEY_B, RESCO_TOTP_OLD_KEYS=[]):
            for user in users:
                self.assertEqual(StaffUser.objects.get(pk=user.pk).totp_secret, user.totp_secret)

    def test_secrets_illisibles_signales_et_jamais_ecrases(self):
        user = make_agent()
        stored = raw_secret(user)
        with override_settings(RESCO_TOTP_KEY=KEY_B):
            out = io.StringIO()
            with self.assertRaises(SystemExit) as raised:
                call_command("totp_key", "--rechiffrer", stdout=out)
        self.assertEqual(raised.exception.code, 1)
        self.assertIn(user.email, out.getvalue())
        self.assertEqual(raw_secret(user), stored)

    def test_generer(self):
        first, second = self.run_command("--generer").strip(), self.run_command("--generer").strip()
        self.assertGreaterEqual(len(first), 80)
        self.assertNotEqual(first, second)
