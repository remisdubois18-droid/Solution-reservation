"""Créneaux prioritaires, côté familles (page autonome et version intégrée).

Un créneau prioritaire reste visible et réservable par tous, avec une autre présentation ET la mention « Prioritaire »
et une légende ; la famille répond à une question obligatoire (« Oui » / « Non ») ; avec « Non », elle est prévenue
AVANT de valider qu'un élève prioritaire pourra prendre sa place jusqu'à la date limite ; un créneau déjà réservé
avec « Non » et encore remplaçable reste affiché (« Déjà réservé ») et n'est possible qu'avec « Oui ».
"""

import datetime as dt

from core.models import AvailabilityException, Booking, OutboundEmail
from core.services import priority
from core.services.booking import StudentInput, create_booking
from public.tests.helpers import PublicTestCase


class PriorityPublicTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        # Ouverture prioritaire le mercredi de la même semaine, de 10 h à 11 h (deux créneaux de 30 minutes).
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        self.opening = AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="open",
            starts_at=self.wednesday.replace(hour=10),
            ends_at=self.wednesday.replace(hour=11),
            priority=True,
            replace_hours=48,
        )
        self.prio = self.wednesday.replace(hour=10)

    def availability(self, day):
        query = {"semaine": day.date().isoformat(), "jour": day.date().isoformat()}
        return self.client.get(self.url(f"/professeur/{self.teacher.pk}/"), query)

    def book_no(self):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.prio,
            student=StudentInput("Martin", "Léa", "non@example.invalid", "Violon"),
            priority_answer="no",
        )
        return booking

    def test_creneau_prioritaire_mention_et_legende(self):
        response = self.availability(self.wednesday)
        self.assertShows(response, "slot-button slot-priority")
        self.assertShows(response, "Prioritaire")
        self.assertShows(response, "Créneau proposé en priorité aux élèves qui préparent un examen")
        self.assertShows(response, ", créneau prioritaire, réserver ce créneau")

    def test_creneau_ordinaire_sans_mention(self):
        response = self.availability(self.tuesday)
        self.assertNotShows(response, "slot-priority")
        self.assertNotShows(response, "Prioritaire")

    def test_creneau_deja_reserve_encore_possible(self):
        self.book_no()
        response = self.availability(self.wednesday)
        self.assertShows(response, "slot-button slot-replaceable")
        self.assertShows(response, "Déjà réservés : encore possibles pour un élève qui prépare un examen")
        self.assertShows(response, "dont 1 déjà réservé et encore possible pour un élève prioritaire")

    def test_creneau_oui_n_est_plus_affiche(self):
        create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.prio,
            student=StudentInput("Martin", "Léa", "oui@example.invalid", "Violon"),
            priority_answer="yes",
        )
        response = self.availability(self.wednesday)
        self.assertNotShows(response, "slot-replaceable")

    def test_formulaire_pose_la_question_et_previent_avant_de_valider(self):
        response = self.client.get(self.booking_url(self.prio))
        self.assertShows(response, "L'élève prépare-t-il un examen prochainement ?")
        self.assertShows(response, 'name="priority_answer" value="yes" required')
        deadline = priority.deadline_text(self.prio - dt.timedelta(hours=48))
        self.assertShows(response, f"un élève qui prépare un examen pourra prendre votre place jusqu'au {deadline}")
        self.assertShows(response, "Vous seriez alors prévenu par e-mail")

    def test_pas_d_avertissement_sans_remplacement(self):
        self.opening.replace_hours = None
        self.opening.save()
        response = self.client.get(self.booking_url(self.prio))
        self.assertShows(response, "L'élève prépare-t-il un examen")
        self.assertNotShows(response, "pourra prendre votre place")

    def test_question_adaptee_au_motif(self):
        self.opening.priority_reason = "élèves en fin de cycle"
        self.opening.save()
        response = self.client.get(self.booking_url(self.prio))
        self.assertShows(response, "L'élève fait-il partie des élèves en fin de cycle ?")
        self.assertShows(response, "Ce créneau est proposé en priorité aux élèves en fin de cycle.")

    def test_reponse_obligatoire(self):
        response = self.post_booking(self.prio)
        self.assertEqual(response.status_code, 200)
        self.assertShows(response, "Répondez à la question")
        self.assertFalse(Booking.objects.exists())

    def test_les_deux_reponses_permettent_de_reserver(self):
        for answer, email in (("no", "non@example.invalid"), ("yes", "oui@example.invalid")):
            start = self.prio if answer == "no" else self.prio + dt.timedelta(minutes=30)
            response = self.post_booking(start, priority_answer=answer, email=email)
            self.assertEqual(response.status_code, 302, answer)
            booking = Booking.objects.get(email=email)
            self.assertEqual((booking.priority_answer, booking.status), (answer, Booking.Status.CONFIRMED))

    def test_reponse_ignoree_sur_un_creneau_ordinaire(self):
        self.post_booking(self.slot(), priority_answer="yes")
        self.assertEqual(Booking.objects.get().priority_answer, "")

    def test_page_merci_rappelle_la_date_limite(self):
        response = self.post_booking(self.prio, priority_answer="no")
        page = self.client.get(response["Location"])
        self.assertShows(page, "Comme la réponse est « Non », un élève qui prépare un examen peut prendre")

    def test_email_de_confirmation_avec_la_date_limite(self):
        self.post_booking(self.prio, priority_answer="no")
        body = OutboundEmail.objects.get(kind="family_confirmation").body_text
        self.assertIn("Comme la réponse est « Non », un élève qui prépare un examen peut prendre la place", body)
        self.assertIn(priority.deadline_text(self.prio - dt.timedelta(hours=48)), body)

    def test_non_sur_un_creneau_deja_reserve_propose_d_autres_creneaux(self):
        old = self.book_no()
        response = self.post_booking(self.prio, priority_answer="no", email="autre@example.invalid")
        self.assertShows(response, "Ce créneau n'est possible que pour un élève prioritaire")
        self.assertShows(response, "Vos informations sont conservées")
        self.assertShows(response, 'value="Camille"')  # saisies gardées
        self.assertShows(response, "Choisissez un autre créneau")
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CONFIRMED)
        self.assertEqual(Booking.objects.count(), 1)

    def test_formulaire_d_un_creneau_deja_reserve(self):
        self.book_no()
        response = self.client.get(self.booking_url(self.prio))
        self.assertShows(response, "Il est déjà réservé : il reste possible seulement pour un élève qui prépare")
        self.assertShows(response, "Déjà réservé")

    def test_oui_prend_la_place(self):
        old = self.book_no()
        response = self.post_booking(self.prio, priority_answer="yes", email="oui@example.invalid")
        self.assertEqual(response.status_code, 302)
        old.refresh_from_db()
        new = Booking.objects.get(email="oui@example.invalid")
        self.assertEqual(old.replaced_by, new)
        self.assertTrue(OutboundEmail.objects.filter(booking=old, kind="family_replaced").exists())

    def test_confirmation_par_email_demande_prioritaire(self):
        old = self.book_no()
        self.site.require_email_confirmation = True
        self.site.save()
        response = self.post_booking(self.prio, priority_answer="yes", email="oui@example.invalid")
        claim = Booking.objects.get(email="oui@example.invalid")
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        page = self.client.get(response["Location"])
        self.assertShows(page, "Ce créneau prioritaire est déjà réservé pour un élève qui n'est pas concerné")
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CONFIRMED)


class PriorityEmbedTests(PriorityPublicTests):
    """Mêmes règles dans la version intégrable (/integre/)."""

    base = "/integre"
