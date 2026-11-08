"""Créneaux prioritaires dans l'espace agents : corrections après la deuxième relecture.

- Déplacer une réservation EN ATTENTE de confirmation : les créneaux « Déjà réservé » ne sont pas proposés (une
  phrase le dit), et un envoi direct sur un tel créneau est refusé avec un message clair ; la famille « Non » garde
  sa place. Une réservation confirmée peut toujours prendre la place d'un « Non » (rien ne change).
- Historique d'une demande prioritaire annulée avant sa confirmation : la ligne le dit.
"""

import datetime as dt
from html import unescape

from django.urls import reverse

from core.models import Booking, OutboundEmail, SecurityEvent, SiteSettings
from core.services import confirmation
from core.services.booking import StudentInput, create_booking
from staff.tests.test_creneaux_prioritaires import PriorityStaffBase

NBSP = " "


class PendingMoveViewTests(PriorityStaffBase):
    def setUp(self):
        super().setUp()
        # Rendez-vous « Non » confirmé à 10:00 sur l'ouverture prioritaire du jeudi.
        self.no = self.book("no")
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        # Réservation en ligne à confirmer, un mardi (horaire hebdomadaire d'Alice).
        self.pending, _ = create_booking(
            teacher_id=self.alice.pk,
            starts_at=self.thursday - dt.timedelta(days=2, hours=-4),
            student=StudentInput("Jacob", "Jade", "jade@example.invalid", "Alto"),
        )
        self.assertEqual(self.pending.status, Booking.Status.PENDING)
        self.url = reverse("staff:booking_move", args=[self.pending.pk])

    def page(self):
        response = self.client.get(self.url, {"prof": self.alice.pk, "jour": self.thursday.date().isoformat()})
        return unescape(response.content.decode()).replace(NBSP, " ")

    def post(self, answer="yes"):
        return self.client.post(
            self.url,
            {"version": self.pending.version, "prof": self.alice.pk, "creneau": self.thursday.isoformat(),
             "priority_answer": answer},
        )

    def test_creneau_deja_reserve_non_propose_et_explique(self):
        self.login(self.manager)
        page = self.page()
        self.assertIn(
            "Cette réservation attend la confirmation de la famille : elle ne peut pas prendre la place d'un "
            "rendez-vous « Non ». Les créneaux prioritaires déjà réservés ne sont donc pas proposés.",
            page,
        )
        self.assertNotIn(f'value="{self.thursday.isoformat()}"', page)
        # Le créneau libre de 10:30 reste proposé.
        self.assertIn(f'value="{(self.thursday + dt.timedelta(minutes=30)).isoformat()}"', page)

    def test_envoi_direct_refuse_avec_un_message_clair(self):
        self.login(self.manager)
        response = self.post()
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("staff:booking_move", args=[self.pending.pk]), response["Location"])
        text = " ".join(self.messages_of(response)).replace(NBSP, " ")
        self.assertIn("Cette réservation n'est pas encore confirmée par la famille", text)
        self.assertIn("Attendez sa confirmation ou choisissez un créneau libre.", text)
        self.no.refresh_from_db()
        self.pending.refresh_from_db()
        self.assertEqual(self.no.status, Booking.Status.CONFIRMED)
        self.assertNotEqual(self.pending.starts_at, self.thursday)
        self.assertFalse(OutboundEmail.objects.filter(booking=self.no, kind="family_replaced").exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_booking_moved").exists())

    def test_professeur_qui_gere_l_agenda_meme_regle(self):
        self.login(self.prof_alice)
        self.assertEqual(self.post().status_code, 302)
        self.no.refresh_from_db()
        self.assertEqual(self.no.status, Booking.Status.CONFIRMED)

    def test_lecteur_refuse(self):
        self.login(self.reader)
        self.assertEqual(self.post().status_code, 403)
        self.no.refresh_from_db()
        self.assertEqual(self.no.status, Booking.Status.CONFIRMED)

    def test_une_fois_confirmee_elle_peut_prendre_la_place(self):
        confirmation.confirm(booking_id=self.pending.pk)
        self.pending.refresh_from_db()
        self.login(self.manager)
        page = self.page()
        self.assertNotIn("Cette réservation attend la confirmation de la famille", page)
        self.assertIn(f'value="{self.thursday.isoformat()}"', page)
        self.assertEqual(self.post().status_code, 302)
        self.no.refresh_from_db()
        self.assertEqual(self.no.status, Booking.Status.CANCELLED)
        self.assertEqual(self.no.replaced_by_id, self.pending.pk)


class ClaimHistoryTests(PriorityStaffBase):
    def test_demande_expiree_dans_l_historique(self):
        self.book("no")
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        claim = self.book("yes", email="jade@example.invalid")
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        confirmation.expire_overdue(now=claim.confirm_by)
        self.login(self.manager)
        page = unescape(self.client.get(reverse("staff:booking_detail", args=[claim.pk])).content.decode())
        self.assertIn(f"Demande prioritaire annulée avant sa confirmation{NBSP}: elle n'a pris la place de personne",
                      page)
