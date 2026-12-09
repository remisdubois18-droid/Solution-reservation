"""Demande prioritaire, côté lien personnel : corrections après la deuxième relecture.

Une demande prioritaire (confirmation par e-mail activée, réponse « Oui » sur un créneau « Déjà réservé ») n'occupe
jamais le créneau, qui reste réservé par l'élève « Non ». Les pages ne disent donc jamais que le créneau est
« libéré » : ni avant l'échéance (« rien n'est réservé tant que vous n'avez pas confirmé »), ni après (« Votre demande
n'a pas été confirmée à temps »), ni à l'annulation. Réserver de nouveau ce créneau prend la place de l'autre élève :
la page le dit avant le bouton.
"""

from unittest import mock

from django.urls import reverse

from core import timeutils
from core.models import Booking, OutboundEmail
from core.services import confirmation
from core.services.booking import Actor, cancel_booking
from personal.tests.test_creneaux_prioritaires import PriorityPersonalBase

NBSP = " "


class ClaimPagesTests(PriorityPersonalBase):
    def setUp(self):
        super().setUp()
        self.old = self.book("non@example.invalid", "no")
        self.settings_with(require_email_confirmation=True)
        self.claim = self.book("oui@example.invalid", "yes")
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)
        self.open_booking_link(self.claim)

    def home(self):
        return self.text(self.client.get(reverse("personal:home"))).replace(NBSP, " ")

    def expire(self):
        confirmation.expire_overdue(now=self.claim.confirm_by)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CANCELLED)

    # --- Avant l'échéance -------------------------------------------------------------------------------------------

    def test_en_attente_rien_n_est_reserve(self):
        page = self.home()
        self.assertIn("Annulez-la : rien n'est réservé tant que vous n'avez pas confirmé.", page)
        self.assertNotIn("le créneau est libéré tout de suite", page)
        self.assertIn("Annuler cette demande", page)

    def test_page_d_annulation_de_la_demande(self):
        page = self.text(self.client.get(reverse("personal:cancel"), {"ref": self.claim.reference}))
        page = page.replace(NBSP, " ")
        self.assertIn("Votre demande, pas encore confirmée, sera annulée. Rien n'avait encore été réservé pour vous.",
                      page)
        self.assertNotIn("son créneau sera libéré", page)
        response = self.client.post(
            reverse("personal:cancel"), {"motif": "empechement", "version": self.claim.version, "reference": self.claim.reference},
            follow=True,
        )
        page = self.text(response).replace(NBSP, " ")
        self.assertIn("Votre demande est annulée", page)
        self.assertIn("Rien n'avait encore été réservé pour vous.", page)
        self.assertNotIn("Le créneau a été libéré", page)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Booking.Status.CONFIRMED)

    # --- Après l'échéance -------------------------------------------------------------------------------------------

    def test_demande_expiree_creneau_encore_remplacable(self):
        self.expire()
        page = self.home()
        self.assertIn("<h1>Demande non confirmée</h1>", page)
        self.assertIn("Votre demande n'a pas été confirmée à temps", page)
        self.assertIn(": elle est annulée.", page)
        self.assertNotIn("son créneau a été libéré", page)
        self.assertNotIn("ce créneau est encore libre", page)
        self.assertIn(
            "Ce créneau est encore possible pour un élève prioritaire : en le réservant de nouveau, vous prenez la "
            "place de l'élève qui l'avait réservé (sa famille est prévenue par e-mail).",
            page,
        )
        self.assertIn("Réserver de nouveau ce créneau", page)
        # Le bouton fait ce que la page annonce : la place est prise, l'autre famille prévenue.
        self.client.post(reverse("personal:rebook"), {"reference": self.claim.reference})
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Booking.Status.CANCELLED)
        self.assertTrue(OutboundEmail.objects.filter(booking=self.old, kind="family_replaced").exists())

    def test_demande_expiree_creneau_libre_entre_temps(self):
        cancel_booking(booking_id=self.old.pk, expected_version=self.old.version, actor=Actor.family())
        self.expire()
        page = self.home()
        self.assertIn("Votre demande n'a pas été confirmée à temps", page)
        self.assertNotIn("son créneau a été libéré", page)
        self.assertIn("Bonne nouvelle : ce créneau est encore libre.", page)
        self.assertNotIn("vous prenez la place", page)

    def test_demande_expiree_creneau_plus_remplacable(self):
        self.expire()
        # Plus de remplacement pour cette ouverture : le créneau n'est plus possible.
        self.opening.replace_hours = None
        self.opening.save()
        page = self.home()
        self.assertIn("Votre demande n'a pas été confirmée à temps", page)
        self.assertIn("Ce créneau n'est plus disponible.", page)
        self.assertNotIn("Réserver de nouveau ce créneau", page)

    def test_echeance_passee_a_l_ouverture_du_lien(self):
        # Minuteur pas encore passé : la page annule la demande elle-même, avec le même texte.
        with mock.patch.object(timeutils, "now", return_value=self.claim.confirm_by):
            page = self.home()
        self.assertIn("Votre demande n'a pas été confirmée à temps", page)
        self.assertNotIn("son créneau a été libéré", page)


class OrdinaryPendingTests(PriorityPersonalBase):
    """Réservation ordinaire en attente : les textes d'avant ne changent pas."""

    def setUp(self):
        super().setUp()
        self.settings_with(require_email_confirmation=True)
        self.pending = self.book("oui@example.invalid", "yes")
        self.assertEqual(self.pending.status, Booking.Status.PENDING)
        self.open_booking_link(self.pending)

    def test_textes_inchanges(self):
        page = self.text(self.client.get(reverse("personal:home"))).replace(NBSP, " ")
        self.assertIn("Annulez-la : le créneau est libéré tout de suite.", page)
        self.assertIn("Annuler cette réservation", page)
        confirmation.expire_overdue(now=self.pending.confirm_by)
        page = self.text(self.client.get(reverse("personal:home"))).replace(NBSP, " ")
        self.assertIn("Elle a été annulée et son créneau a été libéré.", page)
        self.assertIn("Bonne nouvelle : ce créneau est encore libre.", page)

    def test_creneau_repris_par_un_non_entre_temps(self):
        # Après l'expiration, une autre famille réserve ce créneau avec « Non » : réserver de nouveau (réponse
        # « Oui ») prendrait sa place, la page le dit.
        confirmation.expire_overdue(now=self.pending.confirm_by)
        self.settings_with(require_email_confirmation=False)
        self.book("non@example.invalid", "no")
        page = self.text(self.client.get(reverse("personal:home"))).replace(NBSP, " ")
        self.assertIn("vous prenez la place de l'élève qui l'avait réservé", page)
        self.assertNotIn("ce créneau est encore libre", page)

    def test_annulation_ordinaire(self):
        page = self.text(self.client.get(reverse("personal:cancel"), {"ref": self.pending.reference}))
        self.assertIn("son créneau sera libéré pour d'autres familles", page)
