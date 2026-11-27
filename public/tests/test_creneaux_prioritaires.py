"""Créneaux prioritaires, côté familles (page autonome et version intégrée).

Un créneau prioritaire reste visible et réservable par tous, avec une autre présentation ET la mention « Prioritaire »
et une légende ; la famille répond à une question obligatoire (« Oui » / « Non ») ; avec « Non », elle est prévenue
AVANT de valider qu'un élève prioritaire pourra prendre sa place jusqu'à la date limite ; un créneau déjà réservé
avec « Non » et encore remplaçable reste affiché (« Déjà réservé ») et n'est possible qu'avec « Oui ».
"""

import datetime as dt

from core.models import AvailabilityException, Booking, OutboundEmail, SecurityEvent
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
        # Deux groupes, avec les mêmes mots que la case du jour et la phrase des lecteurs d'écran.
        self.assertShows(response, "1 créneau déjà réservé, accessible aux élèves qui préparent un examen")
        self.assertShows(response, '<h4 class="slot-group-title">1 créneau libre</h4>')
        self.assertShows(
            response, "1 créneau libre, 1 créneau déjà réservé, accessible aux élèves qui préparent un examen"
        )
        self.assertShows(response, '<span class="count-number">1</span>')
        self.assertShows(response, '<span class="reserved-number">1</span>')
        self.assertShows(response, "après l'étoile")
        # Un créneau prioritaire reste libre (10:30) : la légende « Tous les élèves peuvent le réserver » vaut.
        self.assertShows(response, "Tous les élèves peuvent le réserver")

    def book_no_at(self, starts_at, email):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=starts_at,
            student=StudentInput("Martin", "Léa", email, "Violon"),
            priority_answer="no",
        )
        return booking

    def test_jour_sans_creneau_libre_seulement_deja_reserve(self):
        """Légende « libre » et chiffre du jour seulement pour des créneaux vraiment libres."""
        self.book_no()
        self.book_no_at(self.prio + dt.timedelta(minutes=30), "non2@example.invalid")
        response = self.availability(self.wednesday)
        self.assertNotShows(response, "Tous les élèves peuvent le réserver")
        self.assertNotShows(response, '<span class="count-number">2</span>')
        self.assertShows(
            response, "aucun créneau libre, 2 créneaux déjà réservés, accessibles aux élèves qui préparent un examen"
        )
        # Le jour reste un lien (un élève prioritaire peut encore y réserver) ; la page dit d'abord qu'il n'y a aucun
        # créneau libre ce jour-là, puis présente le groupe « Déjà réservé ».
        self.assertShows(response, '<h4 class="slot-group-title">Aucun créneau libre ce jour-là</h4>')
        self.assertShows(response, "2 créneaux déjà réservés, accessibles aux élèves qui préparent un examen")
        self.assertNotShows(response, "Uniquement les créneaux libres")
        self.assertShows(response, "slot-button slot-replaceable")
        self.assertNotShows(response, "slot-button slot-priority")
        self.assertShows(response, '<span class="duration-pill">30 min</span>')

    def test_semaine_sans_deja_reserve_sans_legende_de_l_etoile(self):
        response = self.availability(self.wednesday)
        self.assertNotShows(response, "après l'étoile")
        self.assertNotShows(response, "slot-group-title")
        self.assertShows(response, '<span class="duration-pill">2 créneaux libres · 30 min</span>')
        self.assertShows(response, "Uniquement les créneaux libres")

    def test_journal_sans_la_reponse(self):
        """La réponse « examen » n'entre ni dans le journal de sécurité ni dans le journal du système."""
        with self.assertLogs("resco.security", "INFO") as logs:
            self.post_booking(self.prio, priority_answer="no")
        event = SecurityEvent.objects.get(kind="public_booking_created")
        self.assertNotIn("priority_answer", event.detail)
        self.assertNotIn("no", event.detail.values())
        self.assertNotIn("priority_answer", " ".join(logs.output))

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
        deadline = priority.deadline_text(self.prio - dt.timedelta(hours=48))
        self.assertShows(page, f"votre place peut revenir à un élève qui prépare un examen jusqu'au {deadline}")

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
        self.assertShows(page, "Votre demande reste à confirmer")
        self.assertShows(page, "Ce créneau n'est pas encore à vous")
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CONFIRMED)


class PriorityEmbedTests(PriorityPublicTests):
    """Mêmes règles dans la version intégrable (/integre/)."""

    base = "/integre"


class PriorityClaimCheckPageTests(PublicTestCase):
    """Page « Vérifiez votre boîte e-mail » d'une demande prioritaire : elle n'a jamais occupé le créneau."""

    def setUp(self):
        super().setUp()
        # Même ouverture prioritaire que PriorityPublicTests (le mercredi, de 10 h à 11 h), sans relancer ses tests.
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="open",
            starts_at=self.wednesday.replace(hour=10),
            ends_at=self.wednesday.replace(hour=11),
            priority=True,
            replace_hours=48,
        )
        self.prio = self.wednesday.replace(hour=10)

    book_no = PriorityPublicTests.book_no

    def claim_page(self):
        self.book_no()
        self.site.require_email_confirmation = True
        self.site.save()
        response = self.post_booking(self.prio, priority_answer="yes", email="oui@example.invalid")
        claim = Booking.objects.get(email="oui@example.invalid")
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        return claim, response["Location"]

    def test_delai_depasse(self):
        from core.services import confirmation

        claim, location = self.claim_page()
        confirmation.expire_overdue(now=claim.confirm_by)
        page = self.client.get(location)
        self.assertShows(page, "Votre demande n'a pas été confirmée avant le")
        self.assertShows(page, "elle est annulée.")
        self.assertNotShows(page, "le créneau a été libéré")
        self.assertShows(page, "Réserver de nouveau")

    def test_demande_annulee(self):
        from core.services.booking import Actor, cancel_booking

        claim, location = self.claim_page()
        cancel_booking(booking_id=claim.pk, expected_version=claim.version, actor=Actor.system("Test"))
        page = self.client.get(location)
        self.assertShows(page, "Cette demande est annulée")
        self.assertNotShows(page, "Le créneau a été libéré")


class PriorityClaimCheckPageEmbedTests(PriorityClaimCheckPageTests):
    base = "/integre"
