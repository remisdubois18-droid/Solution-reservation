"""Créneaux prioritaires : corrections après la première relecture (services).

- Un agent qui passe la réponse à « Non » rend le rendez-vous remplaçable : la famille en est prévenue par e-mail,
  avec la date limite (core.services.booking.warn_answer_no), sauf si le rendez-vous ne peut pas être remplacé.
  La réponse d'une demande prioritaire à confirmer ne se modifie pas.
- La réponse de la famille n'est jamais écrite dans le journal de sécurité ni dans le journal du système : après
  un effacement à la demande, il n'en reste aucune trace (« replaced » et « claim » suffisent à la traçabilité).
- Textes : délai court de l'agenda, phrase pour l'agent qui saisit un rendez-vous, légende des créneaux du jour.
"""

import datetime as dt

from django.test import TestCase

from core import security, timeutils
from core.models import Booking, OutboundEmail, SecurityEvent, SiteSettings
from core.services import availability, priority
from core.services.booking import Actor, BookingError, StudentInput, confirm_claim, update_booking
from core.tests.factories import make_user
from core.tests.test_creneaux_prioritaires import AUTRE_OUI, NON, OUI, PriorityBase
from notifications.services import erase_personal_data, skip_reason


class AnswerChangedByAgentTests(PriorityBase, TestCase):
    """Réponse passée à « Non » par un agent : la famille ne perd jamais sa place sans avoir été prévenue."""

    def book_by_agent(self, student, answer, **kwargs):
        """Rendez-vous saisi par un agent (la réponse peut rester « Non renseignée »)."""
        return self.book(student, answer, actor=Actor.staff(make_user("manager")), **kwargs)

    def change(self, booking, answer, **extra):
        booking.refresh_from_db()
        return update_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=Actor.staff(make_user("admin")),
            changes={"priority_answer": answer, **extra},
            allow_contacts=True,
        )

    def deadline_emails(self, booking):
        return OutboundEmail.objects.filter(booking=booking, kind="family_priority_deadline")

    def test_reponse_vide_passee_a_non_previent_la_famille(self):
        booking = self.book_by_agent(NON, "")
        self.assertFalse(priority.priority_of(booking).replaceable)
        updated, diff = self.change(booking, "no")
        self.assertEqual(diff["priority_answer"], ["", "no"])
        deadline = self.start - dt.timedelta(hours=48)
        self.assertEqual(updated.answer_warning, deadline)
        self.assertTrue(priority.priority_of(updated).replaceable)
        email = self.deadline_emails(booking).get()
        self.assertEqual(email.to_address, NON.email)
        self.assertIn("un élève prioritaire peut prendre cette place", email.subject)
        self.assertIn("la réponse à la question posée est maintenant « Non »", email.body_text)
        self.assertIn("Un élève qui prépare un examen peut donc prendre la place de ce rendez-vous", email.body_text)
        self.assertIn(f"jusqu'au {priority.deadline_text(deadline)}", email.body_text)
        self.assertIn("vous serez prévenu par e-mail et pourrez choisir un autre créneau", email.body_text)
        # Coordonnées du conservatoire non renseignées : phrase neutre (emails/_contact.txt), aucune coordonnée inventée.
        self.assertIn(
            "Si cette réponse est inexacte, pour la faire corriger, adressez-vous directement au conservatoire.",
            email.body_text,
        )
        # Lien personnel joint : la famille y voit la même date limite.
        self.assertIn("/rendez-vous/", email.body_text)

    def test_oui_corrige_en_non_previent_la_famille(self):
        booking = self.book(OUI, "yes")
        updated, _ = self.change(booking, "no")
        self.assertIsNotNone(updated.answer_warning)
        self.assertEqual(self.deadline_emails(booking).count(), 1)

    def test_non_corrige_en_oui_aucun_email(self):
        booking = self.book(NON, "no")
        updated, _ = self.change(booking, "yes")
        self.assertIsNone(updated.answer_warning)
        self.assertFalse(self.deadline_emails(booking).exists())

    def test_autre_champ_modifie_aucun_email(self):
        booking = self.book(NON, "no")
        updated, diff = update_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=Actor.staff(make_user("admin")),
            changes={"instrument": "Alto"},
            allow_contacts=False,
        )
        self.assertEqual(set(diff), {"instrument"})
        self.assertIsNone(updated.answer_warning)
        self.assertFalse(self.deadline_emails(booking).exists())

    def test_aucun_email_sans_remplacement_pour_cette_ouverture(self):
        booking = self.book_by_agent(NON, "")
        self.opening.replace_hours = None
        self.opening.save()
        updated, _ = self.change(booking, "no")
        self.assertIsNone(updated.answer_warning)
        self.assertFalse(self.deadline_emails(booking).exists())

    def test_aucun_email_si_la_date_limite_est_passee(self):
        booking = self.book_by_agent(NON, "")
        # Délai plus long que le temps qui reste avant le rendez-vous : la date limite est déjà passée.
        self.opening.replace_hours = 24 * 60
        self.opening.save()
        self.assertIsNone(priority.deadline_if_no(booking, timeutils.now()))
        updated, _ = self.change(booking, "no")
        self.assertIsNone(updated.answer_warning)
        self.assertFalse(self.deadline_emails(booking).exists())

    def test_aucun_email_pour_une_reservation_en_attente(self):
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        booking = self.book(NON, "yes")
        self.assertEqual(booking.status, Booking.Status.PENDING)
        updated, _ = self.change(booking, "no")
        # Adresse jamais vérifiée : rien ne part ; l'e-mail de confirmation, envoyé quand la famille confirmera,
        # dira que le rendez-vous peut être remplacé.
        self.assertIsNone(updated.answer_warning)
        self.assertFalse(self.deadline_emails(booking).exists())

    def test_adresse_changee_en_meme_temps_une_seule_confirmation(self):
        booking = self.book_by_agent(NON, "")
        self.change(booking, "no", email="nouvelle@example.invalid")
        self.assertFalse(self.deadline_emails(booking).exists())
        confirmation = OutboundEmail.objects.filter(
            booking=booking, kind="family_confirmation", to_address="nouvelle@example.invalid"
        ).get()
        self.assertIn("peut prendre la place de ce rendez-vous jusqu'au", confirmation.body_text)

    def test_email_perime_si_la_reponse_redevient_oui(self):
        booking = self.book_by_agent(NON, "")
        self.change(booking, "no")
        email = self.deadline_emails(booking).get()
        self.assertIsNone(skip_reason(email, self.now))
        self.change(booking, "yes")
        email.refresh_from_db()
        self.assertIn("ne peut plus être remplacé", skip_reason(email, self.now))

    def test_deux_changements_deux_emails_distincts(self):
        booking = self.book_by_agent(NON, "")
        self.change(booking, "no")
        self.change(booking, "")
        self.change(booking, "no")
        self.assertEqual(self.deadline_emails(booking).count(), 2)

    def test_deadline_if_no(self):
        booking = self.book(OUI, "yes")
        self.assertEqual(priority.deadline_if_no(booking, self.now), self.start - dt.timedelta(hours=48))
        self.assertIsNone(priority.deadline_if_no(booking, self.start - dt.timedelta(hours=48)))
        booking.status = Booking.Status.CANCELLED
        self.assertIsNone(priority.deadline_if_no(booking, self.now))

    def test_reponse_d_une_demande_prioritaire_non_modifiable(self):
        self.book(NON, "no", email_verified=True)
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        claim = self.book(OUI, "yes")
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        with self.assertRaisesMessage(BookingError, "La réponse d'une demande prioritaire à confirmer ne se modifie"):
            self.change(claim, "no")
        claim.refresh_from_db()
        self.assertEqual(claim.priority_answer, "yes")
        # Le reste d'une demande se corrige toujours (adresse corrigée par la famille, par exemple).
        updated, diff = self.change(claim, "yes", instrument="Alto")
        self.assertEqual(set(diff), {"instrument"})


class JournalWithoutAnswerTests(PriorityBase, TestCase):
    """La réponse « examen » n'entre ni dans le journal de sécurité ni dans le journal du système."""

    def test_log_detail_sans_la_reponse(self):
        booking = self.book(NON, "no")
        self.assertEqual(priority.log_detail(booking), {})
        new = self.book(OUI, "yes")
        self.assertEqual(priority.log_detail(new), {"replaced": booking.pk})

    def test_demande_prioritaire_sans_la_reponse(self):
        self.book(NON, "no", email_verified=True)
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        claim = self.book(OUI, "yes")
        self.assertEqual(priority.log_detail(claim), {"claim": True})

    def test_effacement_ne_laisse_aucune_reponse_dans_le_journal(self):
        old = self.book(NON, "no")
        new = self.book(OUI, "yes")
        # Les événements que les vues des familles écrivent (même détail : priority.log_detail).
        with self.assertLogs("resco.security", "INFO") as logs:
            for booking in (old, new):
                security.log_event(
                    "public_booking_created", booking=booking.pk, teacher=self.teacher.pk,
                    **priority.log_detail(booking),
                )
        output = " ".join(logs.output)
        self.assertNotIn("priority_answer", output)
        self.assertNotIn("'yes'", output)
        self.assertNotIn("'no'", output)
        erase_personal_data(email=NON.email, cancel_future=True)
        erase_personal_data(email=OUI.email, cancel_future=True)
        for event in SecurityEvent.objects.all():
            self.assertNotIn("priority_answer", event.detail)
            self.assertNotIn("yes", event.detail.values())
            self.assertNotIn("no", event.detail.values())
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual((old.priority_answer, new.priority_answer), ("", ""))

    def test_confirmation_d_une_demande_sans_la_reponse(self):
        old = self.book(NON, "no", email_verified=True)
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        claim = self.book(AUTRE_OUI, "yes")
        confirmed, _ = confirm_claim(booking_id=claim.pk)
        self.assertEqual(priority.log_detail(confirmed), {"replaced": old.pk})


class TextsTests(PriorityBase, TestCase):
    def test_date_courte(self):
        moment = timeutils.aware(dt.date(2026, 11, 9), dt.time(10, 30))
        self.assertEqual(priority.short_deadline_text(moment), "09/11 10:30")

    def test_date_courte_en_heure_de_paris(self):
        # 31 mars 2027, 08:30 UTC = 10:30 à Paris (heure d'été).
        moment = dt.datetime(2027, 3, 31, 8, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(priority.short_deadline_text(moment), "31/03 10:30")

    def test_phrase_pour_l_agent(self):
        slot = availability.free_slots(self.teacher, self.start.date())[0]
        text = priority.staff_no_answer_warning(slot, self.now)
        deadline = priority.deadline_text(self.start - dt.timedelta(hours=48))
        self.assertIn(
            f"un élève qui prépare un examen pourra prendre la place de ce rendez-vous jusqu'au {deadline}", text
        )
        self.assertEqual(priority.staff_no_answer_warning(slot, self.start - dt.timedelta(hours=47)), "")

    def test_legende_libre_seulement_pour_un_creneau_libre(self):
        self.book(NON, "no")
        for minutes in (30, 60, 90):
            student = StudentInput("Petit", "Jo", f"n{minutes}@example.invalid", "Alto")
            self.book(student, "no", starts_at=self.start + dt.timedelta(minutes=minutes))
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        groups = priority.slot_groups(slots, lambda slot: "")
        self.assertEqual(len(groups["replaceable"]), 4)
        self.assertEqual(groups["free"], [])
        self.assertEqual(groups["priority_reason"], "")
        self.assertEqual(groups["replaceable_someone"], "un élève qui prépare un examen")

    def test_legende_libre_avec_un_creneau_libre(self):
        self.book(NON, "no")
        slots = availability.free_slots(self.teacher, self.start.date(), include_replaceable=True)
        groups = priority.slot_groups(slots, lambda slot: "")
        self.assertEqual(len(groups["replaceable"]), 1)
        self.assertEqual(len(groups["free"]), 3)
        self.assertEqual(groups["priority_reason"], priority.DEFAULT_REASON)
