"""Corrections après la revue finale de la 0.5.0 (créneaux prioritaires côté familles).

- Un agent peut saisir un rendez-vous sur un créneau prioritaire sans répondre à la question : la famille ne lit pas
  « Réponse … : Non renseignée » à une question qu'on ne lui a jamais posée (lien personnel, page « merci »,
  e-mails de confirmation et de déplacement).
- Un rendez-vous ordinaire qu'une ouverture prioritaire, ajoutée après la réservation, couvre aujourd'hui n'est pas
  présenté comme « prioritaire » à la famille. Les agents gardent l'information.
"""

import datetime as dt

from django.template import engines
from django.test import TestCase
from django.urls import reverse

from core import timeutils
from core.models import OutboundEmail
from core.services import mail, priority, tokens
from core.services.booking import Actor, create_booking
from core.tests.factories import make_teacher, make_user, next_weekday
from core.tests.test_creneaux_prioritaires import NON, OUI, PriorityBase, make_opening

QUESTION = priority.question("")  # « L'élève prépare-t-il un examen prochainement ? »
OFFERED = "Ce créneau est proposé en priorité aux élèves qui préparent un examen."


def family_mail(kind, booking):
    """Texte de l'e-mail `kind` à la famille, rendu maintenant (même contexte que la file d'e-mails)."""
    return engines["text"].get_template(f"emails/{kind}.txt").render(mail.booking_context(booking, link="https://x"))


class FamilyPagesMixin:
    def personal_page(self, booking):
        token = tokens.issue_link(booking)
        response = self.client.get(reverse("personal:open", kwargs={"token": token}), follow=True)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()


class SaisieParUnAgentSansReponseTests(FamilyPagesMixin, PriorityBase, TestCase):
    def setUp(self):
        super().setUp()
        self.booking = self.book(NON, "", actor=Actor.staff(make_user("manager")))

    def test_etat_sans_reponse(self):
        state = priority.priority_of(self.booking)
        self.assertTrue(state.for_family)
        self.assertFalse(state.has_answer)
        self.assertFalse(state.replaceable)

    def test_email_de_confirmation_sans_non_renseignee(self):
        email = OutboundEmail.objects.get(booking=self.booking, kind="family_confirmation")
        self.assertIn(OFFERED, email.body_text)
        self.assertNotIn("Non renseignée", email.body_text)
        self.assertNotIn("Réponse à la question", email.body_text)

    def test_email_de_deplacement_sans_non_renseignee(self):
        body = family_mail("family_moved", self.booking)
        self.assertIn(OFFERED, body)
        self.assertNotIn("Non renseignée", body)

    def test_lien_personnel_sans_non_renseignee(self):
        page = self.personal_page(self.booking)
        self.assertIn("Créneau prioritaire", page)
        self.assertNotIn("Non renseignée", page)
        self.assertNotIn(QUESTION.replace("'", "&#x27;"), page)

    def test_reponse_donnee_toujours_montree(self):
        booking = self.book(OUI, "yes", starts_at=self.start + dt.timedelta(minutes=30))
        page = self.personal_page(booking)
        self.assertIn("L&#x27;élève prépare-t-il un examen prochainement", page)
        self.assertIn("<dd>Oui</dd>", page)
        body = OutboundEmail.objects.get(booking=booking, kind="family_confirmation").body_text
        self.assertIn(f"Réponse à la question « {QUESTION} » : Oui.", body)

    def test_agents_gardent_l_information(self):
        body = engines["text"].get_template("emails/teacher_event.txt").render(
            mail.booking_context(self.booking, action="created", event_label="Nouveau rendez-vous")
        )
        self.assertIn("Non renseignée", body)


class OuvertureAjouteeApresLaReservationTests(FamilyPagesMixin, TestCase):
    def setUp(self):
        self.teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        self.start = next_weekday(1, hour=10, weeks_ahead=2)
        self.booking, _ = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=NON, now=timeutils.now()
        )
        self.assertEqual(self.booking.priority_reason, "")
        # L'administrateur ajoute ensuite une ouverture prioritaire sur ces heures.
        make_opening(self.teacher, self.start, self.start + dt.timedelta(hours=2))

    def test_etat_vu_des_agents_seulement(self):
        state = priority.priority_of(self.booking)
        self.assertIsNotNone(state)  # les agents le voient (détail, agenda)
        self.assertFalse(state.booked)
        self.assertFalse(state.for_family)
        self.assertFalse(state.replaceable)

    def test_lien_personnel_sans_mention_prioritaire(self):
        page = self.personal_page(self.booking)
        self.assertNotIn("Créneau prioritaire", page)
        self.assertNotIn("priority-summary", page)
        self.assertNotIn("Non renseignée", page)

    def test_emails_sans_mention_prioritaire(self):
        for kind in ("family_confirmation", "family_moved"):
            body = family_mail(kind, self.booking)
            self.assertNotIn(OFFERED, body)
            self.assertNotIn("Non renseignée", body)

    def test_liste_des_agents_garde_l_information(self):
        states = priority.priorities_of([self.booking])
        self.assertIn(self.booking.pk, states)
        self.assertEqual(states[self.booking.pk].question, QUESTION)
