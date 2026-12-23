"""La purge de nuit cherche, pour chaque rendez-vous, les historiques et les lignes du journal qui le citent : ces
recherches se servent d'un index (sinon sa durée croît avec le carré du nombre de rendez-vous)."""

from django.db import connection
from django.test import TestCase

from core.models import BookingEvent, SecurityEvent


class IndexPurgeTests(TestCase):
    def plan(self, queryset):
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = off")
        return queryset.order_by().explain()

    def test_historique_qui_cite_une_reference(self):
        self.assertIn(
            "bookingevent_changes_gin", self.plan(BookingEvent.objects.filter(changes__contains={"remplace": "AB12"}))
        )

    def test_journal_qui_porte_un_numero(self):
        self.assertIn(
            "securityevent_detail_gin", self.plan(SecurityEvent.objects.filter(detail__contains={"booking": 5}))
        )
