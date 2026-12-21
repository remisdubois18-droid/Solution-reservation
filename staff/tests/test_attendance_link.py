"""Présence (staff:booking_attendance) et lien personnel (staff:booking_link)."""

import datetime as dt
import re
from unittest import mock

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink
from core.services import tokens
from core.services.booking import Actor, set_attendance
from staff.tests.helpers import ActionTestCase, version_of


class AttendanceTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.past_booking(self.alice)
        self.login(self.prof_alice)

    def mark(self, status, booking=None, **extra):
        return self.post("staff:booking_attendance", booking or self.b, statut=status, **extra)

    def test_honore(self):
        response = self.mark("attended")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        b = self.refresh(self.b)
        self.assertEqual(b.status, Booking.Status.ATTENDED)
        self.assertEqual(b.version, 2)
        event = b.events.get(action=BookingEvent.Action.ATTENDANCE)
        self.assertEqual(event.changes, {"avant": "confirmed", "après": "attended"})
        self.assertIn("Venu", self.messages_of(response)[0])

    def test_absent_puis_remise_a_renseigner(self):
        self.mark("absent")
        self.assertEqual(self.refresh(self.b).status, Booking.Status.ABSENT)
        response = self.mark("confirmed", self.b)  # self.b a été rafraîchi : version à jour
        self.assertEqual(self.refresh(self.b).status, Booking.Status.CONFIRMED)
        self.assertIn("À renseigner", self.messages_of(response)[-1])
        self.assertEqual(self.refresh(self.b).display_status(), "À renseigner")

    def test_pas_avant_le_debut_du_rendez_vous(self):
        future = self.future_booking(self.alice)
        before = self.snapshot(future)
        response = self.mark("attended", future)
        self.assertRedirects(response, self.detail_url(future), fetch_redirect_response=False)
        self.assertIn("une fois le rendez-vous commencé", self.messages_of(response)[0])
        self.assertUnchanged(future, before)

    def test_rendez_vous_annule(self):
        cancelled = self.past_booking(self.alice, status=Booking.Status.CANCELLED)
        before = self.snapshot(cancelled)
        response = self.mark("attended", cancelled)
        self.assertRedirects(response, self.detail_url(cancelled), fetch_redirect_response=False)
        self.assertUnchanged(cancelled, before)

    def test_statut_invalide(self):
        before = self.snapshot(self.b)
        for bad in ("cancelled", "", "n'importe quoi"):
            response = self.mark(bad)
            self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertUnchanged(self.b, before)

    def test_un_acces_en_get_ne_modifie_rien(self):
        before = self.snapshot(self.b)
        response = self.client.get(self.url("staff:booking_attendance", self.b.pk), {"statut": "attended"})
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertUnchanged(self.b, before)

    def test_modification_concurrente(self):
        shown_version = self.b.version
        set_attendance(
            booking_id=self.b.pk, expected_version=shown_version, actor=Actor.staff(self.manager), status="absent"
        )
        before = self.snapshot(self.b)
        response = self.mark("attended", version=shown_version)
        self.assertIn("modifié entre-temps", self.messages_of(response)[0])
        self.assertUnchanged(self.b, before)
        self.assertEqual(self.refresh(self.b).status, Booking.Status.ABSENT)

    def test_retour_a_l_adresse_next(self):
        response = self.mark("attended", next="/gestion/agenda?semaine=2026-10-12&prof=")
        self.assertRedirects(response, "/gestion/agenda?semaine=2026-10-12&prof=", fetch_redirect_response=False)

    def test_sans_droit_de_gerer(self):
        before = self.snapshot(self.b)
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            self.assertRefused(self.mark("attended"))
            self.assertUnchanged(self.b, before)

    def test_hors_perimetre(self):
        bruno_booking = self.past_booking(self.bruno)
        before = self.snapshot(bruno_booking)
        self.login(self.manager_alice)
        self.assertEqual(self.mark("attended", bruno_booking).status_code, 404)
        self.assertUnchanged(bruno_booking, before)

    def test_agents_autorises(self):
        import datetime as dt

        from core import timeutils

        for number, user in enumerate((self.admin, self.manager, self.manager_alice, self.prof_alice, self.prof_carla)):
            booking = self.booking(self.alice, timeutils.now() - dt.timedelta(days=10 + number))
            self.login(user)
            self.assertEqual(self.mark("absent", booking).status_code, 302, user.role)
            self.assertEqual(self.refresh(booking).status, Booking.Status.ABSENT, user.role)

    def test_boutons_de_presence_dans_la_page_de_detail(self):
        response = self.client.get(self.url("staff:booking_detail", self.b.pk))
        self.assertContains(response, 'action="%s"' % self.url("staff:booking_attendance", self.b.pk))
        self.assertEqual(version_of(response), self.b.version)


class LinkTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(self.alice)
        self.old_token = tokens.issue_link(self.b)
        self.login(self.prof_alice)

    def test_page_de_confirmation_sans_effet(self):
        before = self.snapshot(self.b)
        response = self.client.get(self.url("staff:booking_link", self.b.pk))
        self.assertEqual(response.status_code, 200)
        # Audit UTI-02 : action principale « Envoyer un nouveau lien à la famille », le cas « perdu son e-mail » cité,
        # « Désactiver le lien sans en envoyer » en action secondaire ; plus de case à cocher ni de « Révoquer ».
        page = self.html(response)
        self.assertContains(response, "Envoyer un nouveau lien à la famille")
        self.assertContains(response, "Désactiver le lien sans en envoyer")
        self.assertContains(response, "a perdu son e-mail")
        self.assertNotIn("Révoquer", page)
        self.assertNotIn('type="checkbox"', page)
        # La touche Entrée envoie le premier bouton du formulaire : l'envoi d'un nouveau lien, jamais la seule
        # désactivation.
        buttons = re.findall(r'<button[^>]*name="nouveau_lien"[^>]*value="([^"]*)"', page)
        self.assertEqual(buttons, ["on", ""])
        self.assertUnchanged(self.b, before)
        self.assertIsNotNone(tokens.resolve(self.old_token))

    def test_revocation_simple(self):
        response = self.post("staff:booking_link", self.b)
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertIsNone(tokens.resolve(self.old_token))
        self.assertFalse(PersonalLink.objects.filter(booking=self.b, revoked_at__isnull=True).exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=self.b, kind="family_new_link").exists())
        self.assertTrue(self.refresh(self.b).events.filter(action=BookingEvent.Action.LINK_REVOKED).exists())
        self.assertIn("désactivé", self.messages_of(response)[0])

    def test_revocation_avec_nouveau_lien_envoye_a_la_famille(self):
        response = self.post("staff:booking_link", self.b, nouveau_lien="on")
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(tokens.resolve(self.old_token))
        self.assertEqual(PersonalLink.objects.filter(booking=self.b, revoked_at__isnull=True).count(), 1)
        mail = OutboundEmail.objects.get(booking=self.b, kind="family_new_link")
        self.assertEqual(mail.to_address, self.b.email)
        self.assertNotIn(self.old_token, mail.body_text)
        self.assertTrue(self.refresh(self.b).events.filter(action=BookingEvent.Action.LINK_SENT).exists())

    def test_sans_lien_actif_on_propose_d_en_envoyer_un(self):
        tokens.revoke_links(self.b)
        response = self.client.get(self.url("staff:booking_link", self.b.pk))
        self.assertContains(response, "Envoyer un nouveau lien")
        self.assertNotContains(response, "Désactiver le lien sans en envoyer")
        response = self.post("staff:booking_link", self.b, nouveau_lien="on")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(PersonalLink.objects.filter(booking=self.b, revoked_at__isnull=True).exists())

    def test_rendez_vous_annule(self):
        cancelled = self.future_booking(self.alice, weeks_ahead=3, status=Booking.Status.CANCELLED)
        before = self.snapshot(cancelled)
        response = self.post("staff:booking_link", cancelled, nouveau_lien="on")
        self.assertRedirects(response, self.detail_url(cancelled), fetch_redirect_response=False)
        self.assertUnchanged(cancelled, before)

    def test_version_perimee(self):
        before = self.snapshot(self.b)
        response = self.post("staff:booking_link", self.b, version=self.b.version + 5)
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertIn("modifié entre-temps", self.messages_of(response)[0])
        self.assertUnchanged(self.b, before)
        self.assertIsNotNone(tokens.resolve(self.old_token))

    def test_la_page_porte_la_version(self):
        self.assertEqual(version_of(self.client.get(self.url("staff:booking_link", self.b.pk))), self.b.version)

    def test_sans_droit_de_gerer(self):
        before = self.snapshot(self.b)
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            self.assertRefused(self.client.get(self.url("staff:booking_link", self.b.pk)))
            self.assertRefused(self.post("staff:booking_link", self.b, nouveau_lien="on"))
            self.assertUnchanged(self.b, before)
        self.assertIsNotNone(tokens.resolve(self.old_token))

    def test_hors_perimetre(self):
        bruno_booking = self.future_booking(self.bruno)
        token = tokens.issue_link(bruno_booking)
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(self.url("staff:booking_link", bruno_booking.pk)).status_code, 404)
        self.assertEqual(self.post("staff:booking_link", bruno_booking).status_code, 404)
        self.assertIsNotNone(tokens.resolve(token))

    # --- Audit UTI-02 : bouton direct sur la fiche du rendez-vous ---

    def test_bouton_direct_sur_la_fiche(self):
        response = self.client.get(self.detail_url(self.b))
        page = self.html(response)
        form = re.search(
            r'<form method="post" action="%s"[^>]*>(.*?)</form>' % re.escape(self.url("staff:booking_link", self.b.pk)),
            page,
            re.S,
        )
        self.assertIsNotNone(form)
        self.assertIn('name="csrfmiddlewaretoken"', form.group(1))
        self.assertIn(f'name="version" value="{self.b.version}"', form.group(1))
        self.assertRegex(form.group(1), r'name="nouveau_lien" value="on"[^>]*>.*Envoyer un nouveau lien à la famille')
        self.assertIn("Désactiver le lien sans en envoyer", form.group(1))
        self.assertNotIn("Révoquer", page)

    def test_bouton_direct_envoie_le_nouveau_lien(self):
        response = self.post("staff:booking_link", self.b, nouveau_lien="on")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertIsNone(tokens.resolve(self.old_token))
        self.assertEqual(OutboundEmail.objects.filter(booking=self.b, kind="family_new_link").count(), 1)
        self.assertIn("nouveau lien a été envoyé", self.messages_of(response)[0])

    def test_pas_de_bouton_sans_droit_de_gerer(self):
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            response = self.client.get(self.detail_url(self.b))
            if response.status_code == 200:
                self.assertNotIn(self.url("staff:booking_link", self.b.pk), self.html(response), user)
                self.assertNotContains(response, "Envoyer un nouveau lien à la famille")

    def test_envoi_refuse_sans_droit_et_hors_perimetre(self):
        before = self.snapshot(self.b)
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            self.assertRefused(self.post("staff:booking_link", self.b, nouveau_lien="on"))
        self.login(self.manager_alice)
        bruno_booking = self.future_booking(self.bruno)
        self.assertEqual(self.post("staff:booking_link", bruno_booking, nouveau_lien="on").status_code, 404)
        self.assertUnchanged(self.b, before)
        self.assertIsNotNone(tokens.resolve(self.old_token))
        self.assertFalse(OutboundEmail.objects.filter(kind="family_new_link").exists())

    def test_envoi_soumis_a_la_limite_d_actions(self):
        with mock.patch.dict("staff.common.LIMITS", {"write": 0}):
            response = self.post("staff:booking_link", self.b, nouveau_lien="on")
        self.assertEqual(response.status_code, 429)
        self.assertIsNotNone(tokens.resolve(self.old_token))
        self.assertFalse(OutboundEmail.objects.filter(booking=self.b, kind="family_new_link").exists())

    def test_reservation_en_attente_le_message_parle_de_la_demande_de_confirmation(self):
        pending = self.future_booking(
            self.alice, weeks_ahead=2, status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(days=1)
        )
        tokens.issue_link(pending)
        response = self.post("staff:booking_link", pending, nouveau_lien="on")
        self.assertEqual(response.status_code, 302)
        self.assertIn("nouvelle demande de confirmation", self.messages_of(response)[0])
