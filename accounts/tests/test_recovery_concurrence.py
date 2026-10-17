"""Deux régénérations simultanées des codes de secours : un seul jeu de 10 codes reste valable (relecture C×D).

recovery.generate efface les codes du compte puis en ajoute 10, dans une transaction. Sans verrou sur le compte, deux
générations qui se croisent (deux onglets « Codes de secours » validés chacun par un code TOTP valable, ou l'activation
et une régénération) laissaient 20 codes utilisables : PostgreSQL (READ COMMITTED) ne fait pas voir à la seconde
suppression les lignes que la première vient d'ajouter. Les codes de la page qui dit « les anciens ne fonctionnent
plus » restaient pourtant acceptés. Désormais la ligne du compte est verrouillée : les deux générations se suivent.
"""

import threading
import time
from unittest import mock

from django.db import connection
from django.test import TransactionTestCase

from accounts import recovery
from accounts.tests.helpers import make_agent
from core.models import StaffRecoveryCode, StaffUser


class ConcurrentGenerateTests(TransactionTestCase):
    def test_deux_generations_se_suivent(self):
        user = make_agent()
        old_codes = recovery.generate(user)
        real_bulk_create = StaffRecoveryCode.objects.bulk_create
        a_deleted = threading.Event()
        results = {}

        def slow_bulk_create(objs, *args, **kwargs):
            # Génération A : ses anciens codes sont effacés, elle n'a pas encore ajouté les siens ; B démarre.
            if threading.current_thread().name == "A":
                a_deleted.set()
                time.sleep(1.0)
            return real_bulk_create(list(objs), *args, **kwargs)

        def run(name):
            try:
                if name == "B":
                    a_deleted.wait(5)
                results[name] = recovery.generate(StaffUser.objects.get(pk=user.pk))
            finally:
                connection.close()

        with mock.patch.object(StaffRecoveryCode.objects, "bulk_create", slow_bulk_create):
            threads = [threading.Thread(target=run, args=(name,), name=name) for name in ("A", "B")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(set(results), {"A", "B"})
        self.assertEqual(recovery.remaining(user), recovery.CODE_COUNT)
        # A a fini en premier (B attendait le verrou) : seuls les codes de B, la dernière génération, sont valables.
        self.assertTrue(all(recovery.consume(user, code) != recovery.OK for code in results["A"]))
        self.assertTrue(all(recovery.consume(user, code) != recovery.OK for code in old_codes))
        self.assertEqual(recovery.consume(user, results["B"][0]), recovery.OK)
