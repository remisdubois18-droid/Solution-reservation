"""Clé du serveur qui chiffre les secrets de double authentification (RESCO_TOTP_KEY, accounts/totp_key.py).

Usage :
    python manage.py totp_key               état : clé en service, secrets lisibles, secrets d'une ancienne clé…
    python manage.py totp_key --rechiffrer  rechiffre tous les secrets avec la clé en service (rotation)
    python manage.py totp_key --generer     affiche une nouvelle clé (à copier dans /etc/resco/resco.env)

Rotation de la clé (après une fuite de /etc/resco/resco.env, par exemple ; procédure complète dans
docs/exploitation/configuration.md) :
  1. « totp_key --generer » ; dans resco.env, l'ancienne valeur de RESCO_TOTP_KEY passe dans RESCO_TOTP_OLD_KEYS
     et la nouvelle prend sa place ; redémarrage (sudo systemctl restart resco) ;
  2. « totp_key --rechiffrer » ; « totp_key » doit alors annoncer 0 secret sous une ancienne clé ;
  3. les codes de secours ne peuvent pas être rechiffrés (seule leur empreinte est stockée) : ceux qui ont été
     générés avec l'ancienne clé restent valables tant qu'elle figure dans RESCO_TOTP_OLD_KEYS. Prévenez les
     agents concernés (nombre affiché par « totp_key ») de régénérer leurs codes, puis retirez l'ancienne clé ;
  4. gardez l'ancienne clé au coffre aussi longtemps que les sauvegardes faites avant la rotation (35 jours).
Le code de retour est 1 si des secrets sont illisibles (clé perdue ou altération) : à traiter (réinitialisation
de la double authentification des comptes cités).
"""

import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from accounts import recovery, totp_key
from core import security


def _raw_secrets():
    """(numéro du compte, adresse, valeur brute en base) des comptes qui ont un secret, sans déchiffrement."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT id, email, totp_secret FROM core_staffuser WHERE totp_secret <> '' ORDER BY id")
        return cursor.fetchall()


class Command(BaseCommand):
    help = "État, rotation et génération de la clé qui chiffre les secrets de double authentification."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument(
            "--rechiffrer", action="store_true", help="Rechiffre tous les secrets avec la clé en service."
        )
        group.add_argument("--generer", action="store_true", help="Affiche une nouvelle clé aléatoire.")

    def handle(self, *args, **options):
        if options["generer"]:
            self.stdout.write(secrets.token_urlsafe(64))
            return
        try:
            current = totp_key.current_key()
        except totp_key.KeyUnavailable as error:
            raise CommandError(str(error)) from error
        current_id = totp_key.key_id(current)
        if options["rechiffrer"]:
            self._reencrypt(current_id)
        self._report(current_id)

    def _classify(self, current_id):
        """Répartit les secrets : clé en service, ancienne clé connue, illisibles (avec l'adresse du compte)."""
        current, old, unreadable = 0, 0, []
        known = totp_key.known_keys()
        for _pk, email, value in _raw_secrets():
            try:
                totp_key.decrypt(value, keys=known)
            except ValueError:
                unreadable.append(email)
                continue
            if totp_key.key_id_of(value) == current_id:
                current += 1
            else:
                old += 1
        return current, old, unreadable

    def _reencrypt(self, current_id):
        done = 0
        with transaction.atomic():
            for pk, _email, value in _raw_secrets():
                if totp_key.key_id_of(value) == current_id:
                    continue
                try:
                    plain = totp_key.decrypt(value)
                except ValueError:
                    continue  # illisible : signalé par le rapport, jamais écrasé
                # Écriture conditionnelle (valeur brute inchangée) : un agent qui réactive son téléphone au même
                # instant garde son nouveau secret.
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE core_staffuser SET totp_secret = %s WHERE id = %s AND totp_secret = %s",
                        [totp_key.encrypt(plain), pk, value],
                    )
                    done += cursor.rowcount
        security.log_event("totp_key_rotated", accounts=done, key=current_id)
        self.stdout.write(self.style.SUCCESS(f"{done} secret(s) rechiffré(s) avec la clé {current_id}."))

    def _report(self, current_id):
        current, old, unreadable = self._classify(current_id)
        old_codes = recovery.codes_under_old_keys()
        self.stdout.write(f"Clé en service : {current_id} (identifiant, pas la clé elle-même).")
        self.stdout.write(f"Secrets chiffrés avec la clé en service : {current}")
        self.stdout.write(f"Secrets chiffrés avec une ancienne clé (RESCO_TOTP_OLD_KEYS) : {old}")
        self.stdout.write(f"Codes de secours utilisables hachés avec une ancienne clé : {old_codes}")
        if old:
            self.stdout.write(self.style.WARNING("Lancez « totp_key --rechiffrer » pour terminer la rotation."))
        if unreadable:
            self.stdout.write(
                self.style.ERROR(
                    f"Secrets ILLISIBLES (clé inconnue ou valeur altérée) : {len(unreadable)}. Comptes : "
                    + ", ".join(unreadable)
                    + ". Remettez la bonne clé, ou réinitialisez leur double authentification."
                )
            )
            raise SystemExit(1)
