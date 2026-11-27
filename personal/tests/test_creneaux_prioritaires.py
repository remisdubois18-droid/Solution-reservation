"""Créneaux prioritaires, côté lien personnel.

- Rendez-vous « Non » : la page dit jusqu'à quand un élève prioritaire peut prendre la place (date toujours à jour).
- Déplacement vers un créneau prioritaire : même question qu'à la réservation ; « Non » sur un créneau déjà réservé
  invite à choisir un autre créneau ; « Oui » prend la place.
- Rendez-vous remplacé : explication et « Choisir un autre créneau » chez le même professeur, sans rien ressaisir.
- Demande prioritaire (confirmation par e-mail) : remplacement à la confirmation seulement ; trop tard, la page
  propose d'autres créneaux.
"""

import datetime as dt
import re
from html import unescape
from unittest import mock
from urllib.parse import urlencode

from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException, Booking, PersonalLink, SecurityEvent, SiteSettings
from core.services import priority, tokens
from core.services.booking import Actor, StudentInput, create_booking, update_booking
from personal.tests.helpers import PersonalTestCase, messages_of


class PriorityPersonalBase(PersonalTestCase):
    def setUp(self):
        super().setUp()
        # Ouverture prioritaire le mercredi suivant le rendez-vous, de 14 h à 15 h (deux créneaux).
        self.wednesday = self.start + dt.timedelta(days=1)
        self.opening = AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="open",
            starts_at=self.wednesday,
            ends_at=self.wednesday + dt.timedelta(hours=1),
            priority=True,
            replace_hours=48,
        )

    def text(self, response):
        return unescape(response.content.decode())

    def book(self, email, answer, starts_at=None):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=starts_at or self.wednesday,
            student=StudentInput("Durand", "Hugo", email, "Piano"),
            priority_answer=answer,
        )
        return booking

    def open_booking_link(self, booking):
        token = tokens.issue_link(booking)
        self.client.get(reverse("personal:open", kwargs={"token": token}))


class HomeTests(PriorityPersonalBase):
    def test_rendez_vous_non_affiche_la_date_limite(self):
        booking = self.book("non@example.invalid", "no")
        self.open_booking_link(booking)
        page = self.text(self.client.get(reverse("personal:home")))
        self.assertIn("L'élève prépare-t-il un examen prochainement ?", page)
        deadline = priority.deadline_text(self.wednesday - dt.timedelta(hours=48))
        self.assertIn(f"peut prendre la place de ce rendez-vous jusqu'au <strong>{deadline}</strong>", page)

    def test_date_limite_a_jour_apres_modification(self):
        booking = self.book("non@example.invalid", "no")
        self.opening.replace_hours = 24
        self.opening.save()
        self.open_booking_link(booking)
        page = self.text(self.client.get(reverse("personal:home")))
        self.assertIn(priority.deadline_text(self.wednesday - dt.timedelta(hours=24)), page)

    def test_rendez_vous_oui_sans_avertissement(self):
        booking = self.book("oui@example.invalid", "yes")
        self.open_booking_link(booking)
        page = self.text(self.client.get(reverse("personal:home")))
        self.assertIn("Oui", page)
        self.assertNotIn("peut prendre la place", page)


class MoveTests(PriorityPersonalBase):
    def confirm_url(self, starts_at):
        query = urlencode({"creneau": starts_at.isoformat(), "ref": self.booking.reference})
        return f"{reverse('personal:move_confirm')}?{query}"

    def post_move(self, starts_at, **extra):
        data = {"creneau": starts_at.isoformat(), "version": self.booking.version, "reference": self.booking.reference}
        data.update(extra)
        return self.client.post(reverse("personal:move_confirm"), data)

    def test_page_de_deplacement_marque_les_creneaux(self):
        self.book("non@example.invalid", "no")
        self.login_as_family()
        day = self.wednesday.date().isoformat()
        page = self.text(self.client.get(reverse("personal:move"), {"jour": day, "ref": self.booking.reference}))
        self.assertIn("slot-button slot-priority", page)
        self.assertIn("slot-button slot-replaceable", page)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves qui préparent un examen", page)

    def test_jour_dont_les_creneaux_prioritaires_sont_deja_reserves(self):
        """Légende « Tous les élèves peuvent le réserver » et chiffre du jour : seulement pour des créneaux libres."""
        self.book("non@example.invalid", "no")
        self.book("non2@example.invalid", "no", starts_at=self.wednesday + dt.timedelta(minutes=30))
        self.login_as_family()
        day = self.wednesday.date().isoformat()
        page = self.text(self.client.get(reverse("personal:move"), {"jour": day, "ref": self.booking.reference}))
        self.assertIn("slot-button slot-replaceable", page)
        self.assertNotIn("Tous les élèves peuvent le réserver", page)
        self.assertNotIn("slot-button slot-priority", page)
        # Les créneaux ordinaires du jour restent comptés ; les deux « Déjà réservé » sont dits à part.
        self.assertIn(
            "4 créneaux libres, 2 créneaux déjà réservés, accessibles aux élèves qui préparent un examen", page
        )
        self.assertNotIn('<span class="count-number">6</span>', page)
        self.assertIn('<span class="reserved-number">2</span>', page)
        self.assertIn("après l'étoile", page)
        self.assertIn("accessibles aux élèves qui préparent un examen.", page)

    def test_confirmation_pose_la_question(self):
        self.login_as_family()
        page = self.text(self.client.get(self.confirm_url(self.wednesday)))
        self.assertIn("L'élève prépare-t-il un examen prochainement ?", page)
        self.assertIn("pourra prendre votre place jusqu'au", page)

    def test_reponse_obligatoire(self):
        self.login_as_family()
        response = self.post_move(self.wednesday)
        self.assertIn("Répondez à la question", " ".join(messages_of(response)))
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_deplacement_avec_la_reponse(self):
        self.login_as_family()
        self.post_move(self.wednesday, priority_answer="no")
        booking = self.booking_now()
        self.assertEqual((booking.starts_at, booking.priority_answer), (self.wednesday, "no"))

    def test_non_sur_un_creneau_deja_reserve(self):
        other = self.book("non@example.invalid", "no")
        self.login_as_family()
        response = self.post_move(self.wednesday, priority_answer="no")
        self.assertIn("il reste possible seulement pour un élève qui prépare un examen", " ".join(messages_of(response)))
        self.assertEqual(self.booking_now().starts_at, self.start)
        other.refresh_from_db()
        self.assertEqual(other.status, Booking.Status.CONFIRMED)

    def test_oui_prend_la_place(self):
        other = self.book("non@example.invalid", "no")
        self.login_as_family()
        self.post_move(self.wednesday, priority_answer="yes")
        other.refresh_from_db()
        self.assertEqual(other.replaced_by_id, self.booking.pk)
        self.assertEqual(self.booking_now().starts_at, self.wednesday)


class ReplacedTests(PriorityPersonalBase):
    def setUp(self):
        super().setUp()
        self.old = self.book("non@example.invalid", "no")
        self.new = self.book("oui@example.invalid", "yes")
        self.old.refresh_from_db()
        self.open_booking_link(self.old)

    def choose_url(self, **query):
        return f"{reverse('personal:choose')}?{urlencode({'ref': self.old.reference, **query})}"

    def test_page_explique_et_propose_un_autre_creneau(self):
        page = self.text(self.client.get(reverse("personal:home")))
        self.assertIn("Votre rendez-vous est annulé", page)
        self.assertIn("Un élève prioritaire a réservé ce créneau à votre place", page)
        self.assertIn("Choisir un autre créneau", page)
        self.assertIn(reverse("personal:choose"), page)

    def test_choisir_un_autre_creneau(self):
        slot = self.wednesday + dt.timedelta(minutes=30)
        page = self.text(self.client.get(self.choose_url(creneau=slot.isoformat())))
        self.assertIn("Créneau choisi", page)
        self.assertIn("L'élève prépare-t-il un examen prochainement ?", page)
        response = self.client.post(
            reverse("personal:choose"),
            {"creneau": slot.isoformat(), "reference": self.old.reference, "priority_answer": "no"},
        )
        self.assertRedirects(response, reverse("personal:home"), fetch_redirect_response=False)
        booking = Booking.objects.get(idempotency_key=f"autre-{self.old.pk}")
        self.assertEqual((booking.status, booking.student_first_name, booking.email), ("confirmed", "Hugo", "non@example.invalid"))
        # Journal : événement propre (pas « réservation refaite après le délai de confirmation »), sans la réponse.
        event = SecurityEvent.objects.get(kind="personal_rebook_elsewhere")
        self.assertEqual((event.detail["booking"], event.detail["previous"]), (booking.pk, self.old.pk))
        self.assertNotIn("priority_answer", event.detail)
        self.assertFalse(SecurityEvent.objects.filter(kind="personal_rebook").exists())
        # La session suit désormais le nouveau rendez-vous.
        page = self.text(self.client.get(reverse("personal:home")))
        self.assertIn(booking.reference, page)

    def test_creneau_ordinaire_sans_question(self):
        tuesday = self.start + dt.timedelta(hours=1)
        response = self.client.post(
            reverse("personal:choose"), {"creneau": tuesday.isoformat(), "reference": self.old.reference}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Booking.objects.filter(idempotency_key=f"autre-{self.old.pk}", starts_at=tuesday).exists())

    def test_double_envoi(self):
        tuesday = self.start + dt.timedelta(hours=1)
        data = {"creneau": tuesday.isoformat(), "reference": self.old.reference}
        self.client.post(reverse("personal:choose"), data)
        self.open_booking_link(self.old)
        response = self.client.post(reverse("personal:choose"), data)
        self.assertRedirects(response, reverse("personal:home"), fetch_redirect_response=False)
        self.assertEqual(Booking.objects.filter(idempotency_key__startswith=f"autre-{self.old.pk}").count(), 1)

    def test_csrf_et_reference(self):
        response = self.client.post(
            reverse("personal:choose"), {"creneau": self.start.isoformat(), "reference": "AUTRE123"}
        )
        self.assertEqual(response.status_code, 409)

    def test_rendez_vous_ordinaire_ne_propose_rien(self):
        self.login_as_family()
        response = self.client.get(reverse("personal:choose"), {"ref": self.booking.reference})
        self.assertRedirects(response, reverse("personal:home"), fetch_redirect_response=False)


class ClaimTests(PriorityPersonalBase):
    def setUp(self):
        super().setUp()
        self.old = self.book("non@example.invalid", "no")
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        self.claim = self.book("oui@example.invalid", "yes")
        self.open_booking_link(self.claim)

    def test_page_de_confirmation_explique_la_demande(self):
        """Même phrase que la page « Votre demande reste à confirmer » et que l'e-mail : la place n'est pas encore à la
        famille, elle lui sera attribuée à la confirmation si l'élève inscrit peut encore être remplacé."""
        page = self.text(self.client.get(reverse("personal:home")))
        self.assertIn("Confirmer ma réservation", page)
        self.assertIn(
            "Ce créneau n'est pas encore à vous\u00a0: il reste réservé pour un élève qui n'est pas concerné. Il vous "
            "sera attribué au moment où vous confirmerez, si cet élève peut encore être remplacé\u00a0; sinon, cette "
            "page vous proposera d'autres créneaux.",
            page,
        )
        self.assertNotIn("prendra sa place", page)
        self.assertNotIn("si c'est encore possible", page)

    def test_confirmation_remplace(self):
        response = self.client.post(reverse("personal:confirm"), {"reference": self.claim.reference})
        self.assertRedirects(response, reverse("personal:home"), fetch_redirect_response=False)
        self.old.refresh_from_db()
        self.assertEqual(self.old.replaced_by_id, self.claim.pk)

    def test_confirmation_trop_tard(self):
        # Le rendez-vous « Non » est corrigé en « Oui » par un agent : il n'est plus remplaçable.
        agent_actor = Actor.system("Test")
        update_booking(
            booking_id=self.old.pk, expected_version=None, actor=agent_actor,
            changes={"priority_answer": "yes"}, allow_contacts=False,
        )
        response = self.client.post(reverse("personal:confirm"), {"reference": self.claim.reference}, follow=True)
        page = self.text(response)
        self.assertIn("Ce créneau n'est plus disponible", page)
        self.assertIn("Choisir un autre créneau", page)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CANCELLED)
        self.assertTrue(PersonalLink.objects.filter(booking=self.claim, revoked_at__isnull=True).exists())


def page_text(response):
    """Texte lu de la page (balises retirées, espaces réduites, espaces insécables comprises)."""
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", response.content.decode(), flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


class ClaimNearReplaceDeadlineTests(PriorityPersonalBase):
    """Demande prioritaire faite 10 minutes avant la date limite de remplacement de l'élève inscrit (« Non »), avec une
    échéance de confirmation à 1 heure. Heure figée (core.timeutils.now)."""

    def setUp(self):
        super().setUp()
        self.until = self.wednesday - dt.timedelta(hours=48)  # date limite de remplacement
        patcher = mock.patch.object(timeutils, "now", return_value=self.until - dt.timedelta(minutes=10))
        self.clock = patcher.start()
        self.addCleanup(patcher.stop)
        self.old = self.book("non@example.invalid", "no")
        self.settings_with(require_email_confirmation=True, confirmation_minutes=60)
        self.claim = self.book("oui@example.invalid", "yes")
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)
        self.open_booking_link(self.claim)
        self.label = priority.deadline_text(self.until)

    def test_avant_la_date_limite_la_page_la_donne(self):
        text = page_text(self.client.get(reverse("personal:home")))
        self.assertIn(
            "Il vous sera attribué au moment où vous confirmerez, si cet élève peut encore être remplacé (possible "
            f"jusqu'au {self.label}) ; sinon, cette page vous proposera d'autres créneaux.",
            text,
        )
        self.assertIn("Confirmer ma réservation", text)

    def test_apres_la_date_limite_la_page_propose_un_autre_creneau(self):
        """Échéance de confirmation pas encore atteinte, mais l'élève inscrit ne peut plus être remplacé : confirmer
        annulerait la demande (confirm_claim, CLAIM_FAILED). La page le dit et son bouton mène à un autre créneau."""
        self.clock.return_value = self.until + dt.timedelta(minutes=10)
        response = self.client.get(reverse("personal:home"))
        text, html = page_text(response), response.content.decode()
        self.assertIn("Ce créneau n'est plus disponible", text)
        self.assertIn(
            "Ce créneau ne peut plus vous être attribué : l'élève déjà inscrit pouvait être remplacé jusqu'au "
            f"{self.label}.",
            text,
        )
        self.assertNotIn("Il vous sera attribué", text)
        self.assertNotIn("Confirmer ma réservation", text)
        self.assertIn("Choisir un autre créneau", text)
        form = html[html.index('class="personal-actions confirm-first"') :]
        self.assertIn(f'action="{reverse("personal:confirm")}"', form[: form.index(">")])
        self.assertIn("Choisir un autre créneau", form[: form.index("</form>")])
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)  # afficher la page ne change rien
        # Le bouton fait ce que ferait la confirmation : demande annulée, autre créneau sans rien ressaisir.
        response = self.client.post(reverse("personal:confirm"), {"reference": self.claim.reference}, follow=True)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CANCELLED)
        self.assertTrue(priority.claim_failed(self.claim))
        text = page_text(response)
        self.assertIn("Choisir un autre créneau", text)
        self.assertIn("vos informations sont déjà enregistrées", text)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Booking.Status.CONFIRMED)
