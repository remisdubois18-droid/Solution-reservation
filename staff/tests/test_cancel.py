"""Annuler un rendez-vous (staff:booking_cancel) : confirmation, motif, e-mail à la famille, droits (EF-13)."""

from core.models import Booking, BookingEvent, OutboundEmail
from core.services.booking import Actor, cancel_booking
from staff.tests.helpers import ActionTestCase, version_of


class CancelPageTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking()
        self.login(self.prof_alice)

    def test_page_de_confirmation_sans_effet(self):
        before = self.snapshot(self.b)
        response = self.client.get(self.url("staff:booking_cancel", self.b.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Confirmer l&#x27;annulation".replace("&#x27;", "'"))
        self.assertContains(response, 'name="motif"')
        self.assertContains(response, "Conserver le rendez-vous")
        self.assertUnchanged(self.b, before)

    def test_case_prevenir_la_famille_cochee_par_defaut(self):
        response = self.client.get(self.url("staff:booking_cancel", self.b.pk))
        self.assertContains(response, 'name="prevenir"')
        self.assertRegex(self.html(response), r'<input type="checkbox" name="prevenir"[^>]*\bchecked\b')
        self.assertContains(response, "Prévenir la famille par e-mail")

    def test_la_page_porte_la_version_affichee(self):
        response = self.client.get(self.url("staff:booking_cancel", self.b.pk))
        self.assertEqual(version_of(response), self.b.version)


class CancelPostTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking()
        self.login(self.prof_alice)

    def test_annulation_avec_motif_et_prevenir_la_famille(self):
        response = self.post("staff:booking_cancel", self.b, motif="Salle indisponible", prevenir="on")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        b = self.refresh(self.b)
        self.assertEqual(b.status, Booking.Status.CANCELLED)
        self.assertEqual(b.cancellation_reason, "Salle indisponible")
        self.assertIsNotNone(b.cancelled_at)
        self.assertEqual(b.version, 2)
        event = b.events.get(action=BookingEvent.Action.CANCELLED)
        self.assertEqual(event.changes["motif"], "Salle indisponible")
        self.assertEqual(event.actor, self.prof_alice)
        mail = OutboundEmail.objects.get(booking=b, kind="family_cancelled")
        self.assertEqual(mail.to_address, b.email)
        self.assertIn("Salle indisponible", mail.body_text)
        self.assertIn("La famille a été prévenue", self.messages_of(response)[0])

    def test_annulation_sans_prevenir_la_famille(self):
        response = self.post("staff:booking_cancel", self.b, motif="")
        self.assertEqual(response.status_code, 302)
        b = self.refresh(self.b)
        self.assertEqual(b.status, Booking.Status.CANCELLED)
        self.assertFalse(OutboundEmail.objects.filter(booking=b, kind="family_cancelled").exists())
        self.assertNotIn("prévenue", self.messages_of(response)[0])

    def test_le_creneau_est_libere(self):
        from core.services import availability

        self.post("staff:booking_cancel", self.b, prevenir="on")
        slot = availability.find_slot(self.alice, self.b.starts_at)
        self.assertIsNotNone(slot)

    def test_motif_trop_long(self):
        before = self.snapshot(self.b)
        response = self.post("staff:booking_cancel", self.b, motif="x" * 301)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="error-summary"')
        self.assertUnchanged(self.b, before)

    def test_motif_avec_caracteres_de_controle_refuse(self):
        before = self.snapshot(self.b)
        response = self.post("staff:booking_cancel", self.b, motif="ligne1\nligne2")
        self.assertEqual(response.status_code, 200)
        self.assertUnchanged(self.b, before)

    def test_deja_annule(self):
        self.post("staff:booking_cancel", self.b, prevenir="on")
        before = self.snapshot(self.b)
        response = self.post("staff:booking_cancel", self.refresh(self.b), prevenir="on")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertUnchanged(self.b, before)
        self.assertEqual(OutboundEmail.objects.filter(booking=self.b, kind="family_cancelled").count(), 1)

    def test_presence_deja_renseignee_pas_d_annulation(self):
        attended = self.past_booking(status=Booking.Status.ATTENDED)
        before = self.snapshot(attended)
        response = self.post("staff:booking_cancel", attended)
        self.assertRedirects(response, self.detail_url(attended), fetch_redirect_response=False)
        self.assertUnchanged(attended, before)

    def test_rendez_vous_passe_non_renseigne_peut_etre_annule(self):
        past = self.past_booking()
        response = self.post("staff:booking_cancel", past, prevenir="on")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(past).status, Booking.Status.CANCELLED)

    def test_modification_concurrente(self):
        shown_version = self.b.version
        cancel_booking(booking_id=self.b.pk, expected_version=shown_version, actor=Actor.staff(self.manager))
        before = self.snapshot(self.b)
        response = self.post("staff:booking_cancel", self.b, version=shown_version, prevenir="on")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertUnchanged(self.b, before)

    def test_version_perimee_apres_une_modification(self):
        from core.services.booking import update_booking

        shown_version = self.b.version
        update_booking(
            booking_id=self.b.pk,
            expected_version=shown_version,
            actor=Actor.staff(self.manager),
            changes={"class_name": "Cycle 3"},
            allow_contacts=True,
        )
        before = self.snapshot(self.b)
        response = self.post("staff:booking_cancel", self.b, version=shown_version, prevenir="on")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertIn("modifié entre-temps", self.messages_of(response)[0])
        self.assertEqual(self.refresh(self.b).status, Booking.Status.CONFIRMED)
        self.assertUnchanged(self.b, before)

    def test_version_manquante(self):
        before = self.snapshot(self.b)
        response = self.client.post(self.url("staff:booking_cancel", self.b.pk), {"prevenir": "on"})
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertUnchanged(self.b, before)


class CancelRightsTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(self.alice)

    def test_sans_droit_de_gerer(self):
        before = self.snapshot(self.b)
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            self.assertRefused(self.client.get(self.url("staff:booking_cancel", self.b.pk)))
            self.assertRefused(self.post("staff:booking_cancel", self.b, prevenir="on"))
            self.assertUnchanged(self.b, before)

    def test_hors_perimetre(self):
        bruno_booking = self.future_booking(self.bruno)
        before = self.snapshot(bruno_booking)
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(self.url("staff:booking_cancel", bruno_booking.pk)).status_code, 404)
        self.assertEqual(self.post("staff:booking_cancel", bruno_booking, prevenir="on").status_code, 404)
        self.assertUnchanged(bruno_booking, before)

    def test_agents_autorises(self):
        for number, user in enumerate((self.admin, self.manager, self.manager_alice, self.prof_alice, self.prof_carla)):
            booking = self.future_booking(self.alice, weeks_ahead=number + 2)
            self.login(user)
            response = self.post("staff:booking_cancel", booking, prevenir="on")
            self.assertEqual(response.status_code, 302, user.role)
            self.assertEqual(self.refresh(booking).status, Booking.Status.CANCELLED, user.role)

    def test_un_professeur_ne_peut_pas_annuler_le_rendez_vous_d_un_collegue(self):
        self.login(self.prof_bruno)
        before = self.snapshot(self.b)
        self.assertRefused(self.post("staff:booking_cancel", self.b, prevenir="on"))
        self.assertUnchanged(self.b, before)

    def test_annulation_journalisee_sans_donnee_personnelle(self):
        from core.models import SecurityEvent

        self.login(self.admin)
        self.post("staff:booking_cancel", self.b, motif="Motif confidentiel", prevenir="on")
        event = SecurityEvent.objects.get(kind="staff_booking_cancelled")
        self.assertEqual(event.detail["booking"], self.b.pk)
        self.assertNotIn("confidentiel", str(event.detail))
