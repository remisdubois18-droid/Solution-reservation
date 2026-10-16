"""Liste de blocage des adresses e-mail (EF-24) : règles de comparaison et service de réservation."""

from django.core.exceptions import ValidationError
from django.test import TestCase

from core.models import BlockedEmail, Booking
from core.services import blocklist, tokens
from core.services.booking import Actor, AddressBlocked, StudentInput, create_booking, move_booking
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

Kind = BlockedEmail.Kind


def block(kind, value):
    return BlockedEmail.objects.create(kind=kind, value=blocklist.clean_value(kind, value))


class RuleTests(TestCase):
    def test_forme_canonique_des_adresses(self):
        self.assertEqual(blocklist.canonical_address(" Jean+Promo@Exemple.FR "), "jean@exemple.fr")
        self.assertEqual(blocklist.canonical_address("pas-une-adresse"), "")
        self.assertEqual(blocklist.domain_of("a@Mail.Exemple.fr."), "mail.exemple.fr")

    def test_suffixes_sans_le_seul_domaine_de_premier_niveau(self):
        self.assertEqual(blocklist.domain_suffixes("a.b.exemple.fr"), ["a.b.exemple.fr", "b.exemple.fr", "exemple.fr"])

    def test_adresse_exacte_et_variantes_plus(self):
        rule = block(Kind.ADDRESS, "robot@exemple.fr")
        self.assertEqual(blocklist.find_rule("robot@exemple.fr"), rule)
        self.assertEqual(blocklist.find_rule("ROBOT+12@Exemple.fr"), rule)
        self.assertIsNone(blocklist.find_rule("robot2@exemple.fr"))
        self.assertIsNone(blocklist.find_rule("robot@exemple.com"))

    def test_domaine_et_sous_domaines(self):
        rule = block(Kind.DOMAIN, "@Spam.Example.")
        self.assertEqual(rule.value, "spam.example")
        self.assertEqual(blocklist.find_rule("x@spam.example"), rule)
        self.assertEqual(blocklist.find_rule("x@mail.spam.example"), rule)
        self.assertIsNone(blocklist.find_rule("x@nospam.example"))
        self.assertIsNone(blocklist.find_rule("spam.example@autre.fr"))

    def test_contournements_unicode_et_guillemets(self):
        """Lettres pleine chasse, domaine Unicode, guillemets : l'e-mail partirait vers l'adresse bloquée."""
        domain_rule = block(Kind.DOMAIN, "exemple.fr")
        address_rule = block(Kind.ADDRESS, "jean@autre.fr")
        unicode_rule = block(Kind.DOMAIN, "Café.fr")
        self.assertEqual(unicode_rule.value, "xn--caf-dma.fr")
        self.assertEqual(blocklist.find_rule("x@ｅｘｅｍｐｌｅ.fr"), domain_rule)
        self.assertEqual(blocklist.find_rule("x@exemple.ｆｒ"), domain_rule)
        self.assertEqual(blocklist.find_rule('"jean"@autre.fr'), address_rule)
        self.assertEqual(blocklist.find_rule('"jean+x"@AUTRE.fr'), address_rule)
        self.assertEqual(blocklist.find_rule("x@CAFÉ.fr"), unicode_rule)
        self.assertEqual(blocklist.normalize_email(" X@ｅｘｅｍｐｌｅ.FR "), "x@exemple.fr")

    def test_valeurs_invalides(self):
        for kind, value in [
            (Kind.ADDRESS, "pas une adresse"),
            (Kind.DOMAIN, "fr"),
            (Kind.DOMAIN, "exem ple.fr"),
            (Kind.DOMAIN, "a@b.fr"),
            ("autre", "x"),
        ]:
            with self.subTest(kind=kind, value=value), self.assertRaises(ValidationError):
                blocklist.clean_value(kind, value)

    def test_messageries_grand_public_et_masquage(self):
        self.assertTrue(blocklist.is_public_provider("GMAIL.com"))
        self.assertFalse(blocklist.is_public_provider("exemple.fr"))
        self.assertEqual(blocklist.mask_address("jean.dupont@exemple.fr"), "je…@exemple.fr")


class BookingServiceTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        self.slot = next_weekday(1, hour=14)

    def student(self, email):
        return StudentInput("Robot", "Bip", email, "Piano")

    def test_reservation_en_ligne_refusee_avec_message_neutre(self):
        rule = block(Kind.DOMAIN, "spam.example")
        with self.assertRaises(AddressBlocked) as caught:
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=self.student("a@spam.example"))
        self.assertEqual(caught.exception.rule, rule)
        self.assertEqual(caught.exception.message, "Réservation impossible en ligne. Contactez le conservatoire.")
        self.assertNotIn("bloqu", caught.exception.message)
        self.assertEqual(Booking.objects.count(), 0)

    def test_adresse_enregistree_sous_forme_normalisee(self):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.slot, student=self.student("Léa@Ｅｘａｍｐｌｅ.Fr")
        )
        self.assertEqual(booking.email, "léa@example.fr")
        with self.assertRaises(AddressBlocked):
            block(Kind.DOMAIN, "spam.example")
            create_booking(
                teacher_id=self.teacher.pk, starts_at=self.slot.replace(hour=15), student=self.student("a@ｓｐａｍ.example")
            )

    def test_un_agent_peut_saisir_le_rendez_vous(self):
        block(Kind.ADDRESS, "famille@spam.example")
        booking, created = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.slot,
            student=self.student("famille@spam.example"),
            actor=Actor.staff(make_user("manager")),
        )
        self.assertTrue(created)

    def test_rejeu_d_une_reservation_deja_faite(self):
        """Un double envoi d'une réservation faite AVANT le blocage renvoie la réservation existante."""
        booking, _ = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.slot, student=self.student("a@spam.example"), idempotency_key="k1"
        )
        block(Kind.DOMAIN, "spam.example")
        again, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.slot, student=self.student("a@spam.example"), idempotency_key="k1"
        )
        self.assertEqual((again.pk, created), (booking.pk, False))

    def test_deplacement_par_la_famille_refuse(self):
        booking = make_booking(self.teacher, self.slot, email="a@spam.example")
        tokens.issue_link(booking)
        block(Kind.DOMAIN, "spam.example")
        with self.assertRaises(AddressBlocked) as caught:
            move_booking(
                booking_id=booking.pk,
                new_starts_at=self.slot.replace(hour=15),
                expected_version=1,
                actor=Actor.family(),
            )
        self.assertIn("Modification impossible en ligne", caught.exception.message)
        booking.refresh_from_db()
        self.assertEqual((booking.starts_at, booking.version), (self.slot, 1))

    def test_deplacement_par_un_agent_autorise(self):
        booking = make_booking(self.teacher, self.slot, email="a@spam.example")
        block(Kind.DOMAIN, "spam.example")
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=self.slot.replace(hour=15),
            expected_version=1,
            actor=Actor.staff(make_user("manager")),
        )
        self.assertEqual(moved.version, 2)
