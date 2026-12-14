"""Migration qui ajoute la hauteur « Normale, sans agrandissement » (valeur « fixe ») : aller-retour.

La version 0.7.0-rc1 ne connaît pas « fixe » : son agenda dessine une valeur inconnue en « normal » (aucune erreur),
mais son formulaire « Personnaliser mon agenda » ne cocherait aucune hauteur et en redemanderait une à
l'enregistrement. Au retour, la migration remet donc « fixe » à « normal » (RunPython réversible : rien à l'aller) ;
les autres hauteurs ne bougent pas.

Ce test vise la migration qui suit core 0027 : il est ignoré tant qu'elle n'existe pas (branche du choix du
propriétaire du 1er décembre 2026, avant la migration commune 0028).
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from core.models import AgendaDisplay, StaffUser
from core.tests.factories import make_user

BEFORE = [("core", "0027_noms_retenus")]


class FixedScaleMigrationTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        if self.executor.loader.graph.leaf_nodes("core") == BEFORE:
            self.skipTest("la migration qui ajoute la hauteur « fixe » n'est pas encore écrite")
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def scales(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT user_id, scale FROM core_agendadisplay")
            return dict(cursor.fetchall())

    def test_retour_arriere_fixe_redevient_normale(self):
        fixed = make_user(StaffUser.Role.PROFESSOR)
        large = make_user(StaffUser.Role.MANAGER)
        normal = make_user(StaffUser.Role.READER)
        AgendaDisplay.objects.create(user=fixed, scale=AgendaDisplay.Scale.FIXED)
        AgendaDisplay.objects.create(user=large, scale=AgendaDisplay.Scale.LARGE)
        AgendaDisplay.objects.create(user=normal, scale=AgendaDisplay.Scale.NORMAL)
        self.migrate(BEFORE)
        self.assertEqual(self.scales(), {fixed.pk: "normal", large.pk: "large", normal.pk: "normal"})
        # Aller : rien ne change (l'agent retrouve « Normale », qu'il peut rechoisir).
        self.migrate(None)
        self.assertEqual(self.scales(), {fixed.pk: "normal", large.pk: "large", normal.pk: "normal"})
        AgendaDisplay.objects.filter(user=fixed).update(scale=AgendaDisplay.Scale.FIXED)
        self.assertEqual(AgendaDisplay.objects.get(user=fixed).scale, "fixe")
