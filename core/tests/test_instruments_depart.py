"""Liste de départ des instruments (migration core 0018, core/instruments.py) et son retour arrière.

Demande du conservatoire : seize instruments, ces libellés exacts et dans cet ordre, ajoutés à la fin de la liste en
sautant ceux qui existent déjà (sans tenir compte des majuscules ni des accents), sans toucher aux instruments déjà
présents. Retour arrière : seuls ceux qu'elle a ajoutés, inchangés, et qu'aucun rendez-vous n'utilise sont retirés.
"""

import importlib

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from core import instruments
from core.models import Instrument
from core.tests.factories import make_booking, make_teacher, next_weekday

MIGRATION = importlib.import_module("core.migrations.0018_instruments_liste_de_depart")
BEFORE_DATA = [("core", "0017_instruments_retires_et_liste_de_depart")]
BEFORE_COLUMNS = [("core", "0016_noms_des_comptes_supprimes")]

EXPECTED = [
    "Flûte traversière",
    "Hautbois",
    "Basson",
    "Saxophone",
    "Clarinette",
    "Trompette",
    "Cor",
    "Tuba",
    "Trombone",
    "Violon",
    "Alto",
    "Contrebasse",
    "Percussions",
    "Art dramatique",
    "Piano",
    "Chant",
]


class DefaultListTests(TestCase):
    def test_libelles_exacts_dans_l_ordre_demande(self):
        self.assertEqual(list(instruments.DEFAULT_INSTRUMENTS), EXPECTED)
        # La migration garde sa propre copie (elle ne doit pas changer si le code change) : les deux sont égales.
        self.assertEqual(list(MIGRATION.DEFAULT_INSTRUMENTS), EXPECTED)

    def test_la_base_de_test_part_d_une_liste_vide(self):
        # resco/test_runner.py vide la liste après les migrations : chaque test part du même état.
        self.assertFalse(Instrument.objects.exists())

    def test_comparaison_sans_majuscules_ni_accents_ni_espaces_en_trop(self):
        same = instruments.comparable_label
        self.assertEqual(same("  Flute   TRAVERSIERE "), same("Flûte traversière"))
        self.assertEqual(same("hautbois"), same("Hautbois"))
        self.assertNotEqual(same("Flûte"), same("Flûte traversière"))
        # La copie de la migration compare de la même façon.
        for text in ("Flûte traversière", "ÉCOLE  d'Art", "Cor"):
            self.assertEqual(MIGRATION.comparable(text), same(text))

    def test_meme_libelle_ecrit_autrement_retrouve_dans_une_liste(self):
        # Comparaison commune à la page Instruments, au formulaire des agents et à l'anonymisation.
        flute = Instrument.objects.create(name="Flûte", position=1)
        Instrument.objects.create(name="Flûte traversière", position=2)
        retired = Instrument.objects.create(name="Violon", position=3, active=False, retired=True)
        self.assertEqual(list(instruments.same_label(Instrument.objects.all(), "  FLUTE ")), [flute])
        self.assertEqual(list(instruments.same_label(Instrument.objects.all(), "violon")), [retired])
        self.assertFalse(instruments.same_label(Instrument.objects.filter(retired=False), "violon").exists())
        self.assertTrue(instruments.has_label(Instrument.objects.all(), "flute traversiere"))
        self.assertFalse(instruments.has_label(Instrument.objects.all(), "Flûtiste"))
        self.assertFalse(instruments.has_label(Instrument.objects.all(), ""))

    def test_liste_vide_les_seize_instruments_dans_l_ordre(self):
        added = instruments.add_default_instruments(Instrument)
        self.assertEqual(added, EXPECTED)
        rows = list(Instrument.objects.values_list("name", "position", "active", "retired", "from_default_list"))
        self.assertEqual(rows, [(name, index, True, False, True) for index, name in enumerate(EXPECTED, start=1)])

    def test_instruments_deja_presents_sautes_et_intacts(self):
        Instrument.objects.create(name="flute traversiere", position=4, active=True)
        Instrument.objects.create(name="PIANO", position=2, active=False)
        Instrument.objects.create(name="Guitare", position=7)
        Instrument.objects.create(name="Cor", position=1, active=False, retired=True)
        before = list(Instrument.objects.order_by("pk").values_list("pk", "name", "position", "active", "retired"))
        added = instruments.add_default_instruments(Instrument)
        self.assertEqual(added, [name for name in EXPECTED if name not in ("Flûte traversière", "Piano", "Cor")])
        after = list(
            Instrument.objects.filter(pk__in=[row[0] for row in before])
            .order_by("pk")
            .values_list("pk", "name", "position", "active", "retired")
        )
        self.assertEqual(after, before)
        new = Instrument.objects.filter(from_default_list=True).order_by("position")
        self.assertEqual([item.name for item in new], added)
        self.assertEqual(new.first().position, 8)  # après le dernier instrument existant (Guitare, ordre 7)

    def test_deuxieme_passage_sans_effet(self):
        instruments.add_default_instruments(Instrument)
        self.assertEqual(instruments.add_default_instruments(Instrument), [])
        self.assertEqual(Instrument.objects.count(), 16)

    def test_le_formulaire_des_familles_propose_la_liste_dans_l_ordre(self):
        from public.forms import BookingForm

        instruments.add_default_instruments(Instrument)
        field = BookingForm().fields["instrument"]
        self.assertEqual([value for value, _label in field.choices], ["", *EXPECTED])


class DefaultListMigrationTests(TransactionTestCase):
    """Aller et retour sur une vraie base (comme deploy/upgrade.sh puis deploy/rollback.sh)."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def rows(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM core_instrument ORDER BY position, name")
            return [row[0] for row in cursor.fetchall()]

    def column_exists(self, column):
        with connection.cursor() as cursor:
            names = [c.name for c in connection.introspection.get_table_description(cursor, "core_instrument")]
        return column in names

    def test_aller_retour(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="violon")  # même instrument, autre écriture
        make_booking(teacher, next_weekday(1, hour=15), instrument="Ocarina")
        Instrument.objects.create(name="Flute traversiere", position=1)  # déjà là, sans accent
        Instrument.objects.create(name="Guitare", position=2, active=False)

        # Retour avant la liste de départ, puis aller : les instruments manquants sont ajoutés à la fin.
        self.migrate(BEFORE_DATA)
        self.assertEqual(self.rows(), ["Flute traversiere", "Guitare"])
        self.migrate(None)
        self.assertEqual(self.rows(), ["Flute traversiere", "Guitare", *EXPECTED[1:]])
        self.assertEqual(Instrument.objects.get(name="Guitare").active, False)  # intact

        # L'administrateur modifie la liste : un renommé, un retiré (utilisé), un désactivé.
        Instrument.objects.filter(name="Chant").update(name="Chant lyrique")
        Instrument.objects.filter(name="Piano").update(retired=True, active=False)
        Instrument.objects.filter(name="Tuba").update(active=False)

        # Retour : seuls les instruments ajoutés, inchangés et inutilisés disparaissent.
        self.migrate(BEFORE_DATA)
        self.assertEqual(self.rows(), ["Flute traversiere", "Guitare", "Violon", "Piano", "Chant lyrique"])
        self.migrate(BEFORE_COLUMNS)
        self.assertFalse(self.column_exists("retired"))
        self.assertFalse(self.column_exists("from_default_list"))
        self.assertEqual(self.rows(), ["Flute traversiere", "Guitare", "Violon", "Piano", "Chant lyrique"])

        # Nouvelle mise à jour après le retour arrière : rien en double.
        self.migrate(None)
        names = self.rows()
        self.assertEqual(len(names), len({name.casefold() for name in names}))
        self.assertIn("Chant", names)  # « Chant lyrique » est un autre libellé : « Chant » est de nouveau ajouté
