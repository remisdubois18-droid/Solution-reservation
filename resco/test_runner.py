"""Lanceur des tests (`manage.py test`, réglage TEST_RUNNER) : celui de Django, avec une base de départ connue.

POURQUOI : la migration core 0018 inscrit la liste de départ des instruments. Dans la base de test, ces lignes ne
seraient pas toujours là : un test « TransactionTestCase » vide toutes les tables à la fin, et les tests suivants
partent alors d'une liste vide. Pour que chaque test parte du même état, quel que soit l'ordre, la liste est vidée
juste après les migrations de la base de test (avant sa copie éventuelle pour des tests en parallèle). Les tests qui
ont besoin d'instruments les créent eux-mêmes ; la migration elle-même est vérifiée par
core/tests/test_instruments_depart.py (aller et retour sur une vraie base).
"""

from django.db.models.signals import post_migrate
from django.test.runner import DiscoverRunner

DISPATCH_UID = "resco-tests-liste-instruments-vide"


def _empty_instrument_list(sender, using="default", **kwargs):
    if getattr(sender, "label", None) != "core":
        return
    from core.models import Instrument

    Instrument.objects.using(using).all().delete()


class RescoTestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        post_migrate.connect(_empty_instrument_list, weak=False, dispatch_uid=DISPATCH_UID)
        try:
            return super().setup_databases(**kwargs)
        finally:
            post_migrate.disconnect(dispatch_uid=DISPATCH_UID)
