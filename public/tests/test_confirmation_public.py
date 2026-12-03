"""Confirmation par e-mail, parcours public : page « Vérifiez votre boîte e-mail » et nouvel envoi limité.

Page autonome (session, contrôle CSRF) et version intégrable (jeton signé, contrôle de l'origine, sans cookie).
"""

import datetime as dt
import hashlib
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import Client

from core import security, timeutils
from core.models import Booking, BookingEvent, OutboundEmail, SecurityEvent
from core.services import confirmation
from public import protection, views_confirmation

from .helpers import PublicTestCase, hidden_fields, parse

REQUEST = confirmation.REQUEST_KIND


class ConfirmationPublicMixin:
    def setUp(self):
        super().setUp()
        self.site.require_email_confirmation = True
        self.site.save()

    def book(self):
        response = self.post_booking()
        self.assertEqual(response.status_code, 302)
        return Booking.objects.get(), response

    def check_page(self, response):
        return self.client.get(response["Location"])

    def later(self, minutes=3):
        """« Maintenant » quelques minutes plus tard (le premier nouvel envoi attend 2 minutes)."""
        return mock.patch.object(timeutils, "now", return_value=timeutils.now() + dt.timedelta(minutes=minutes))

    def resend(self, page, client=None, **extra):
        data = {"r": hidden_fields(page).get("r", "")} if self.base else {}
        return (client or self.client).post(self.url("/merci/renvoyer/"), data, **extra)


class CheckEmailPageTests(ConfirmationPublicMixin, PublicTestCase):
    def test_desactivee_la_page_merci_ne_change_pas(self):
        self.site.require_email_confirmation = False
        self.site.save()
        _, response = self.book()
        page = self.check_page(response)
        self.assertShows(page, "Votre réservation est enregistrée")
        self.assertNotShows(page, "Vérifiez votre boîte e-mail")

    def test_page_verifiez_votre_boite(self):
        booking, response = self.book()
        self.assertEqual(booking.status, Booking.Status.PENDING)
        page = self.check_page(response)
        self.assertShows(page, "Vérifiez votre boîte e-mail")
        self.assertShows(page, "famille.dupont@example.invalid")
        self.assertShows(page, "Confirmer ma réservation")
        self.assertShows(page, f"à {booking.confirm_by.astimezone(timeutils.PARIS):%H:%M}")
        self.assertShows(page, booking.reference)
        self.assertNotShows(page, "Votre réservation est enregistrée")
        self.assertShows(page, "Renvoyer l'e-mail")

    def test_accessibilite_et_csp(self):
        _, response = self.book()
        page = parse(self.check_page(response))
        self.assertEqual([level for level, _ in page.headings][:1], [1])
        self.assertEqual(page.headings[0][1], "Votre réservation reste à confirmer")
        self.assertEqual(page.style_tags, 0)
        self.assertEqual(page.inline_handlers, [])
        self.assertFalse([src for src, has_content in page.scripts if has_content])
        html = self.check_page(response).content.decode()
        self.assertNotIn(' style="', html)
        self.assertIn('aria-current="step"', html)

    def test_le_creneau_en_attente_n_est_plus_propose(self):
        self.book()
        again = self.post_booking()  # nouveau formulaire (nouveau jeton) pour le même créneau
        self.assertEqual(Booking.objects.count(), 1)
        if self.base:
            self.assertShows(again, "Ce créneau n'est plus disponible")
        else:
            # Même navigateur : c'est sa propre réservation, on le lui dit (audit ux-familles#2).
            self.assertShows(again, "Vous avez déjà réservé ce créneau")
        self.assertNotShows(again, "par une autre personne")

    def test_double_envoi_du_meme_formulaire(self):
        from .helpers import booking_post

        data = booking_post(self.slot())
        url = self.url(f"/professeur/{self.teacher.pk}/reserver/")
        first = self.client.post(url, data)
        data["antirobot"] = booking_post(self.slot())["antirobot"]
        second = self.client.post(url, data)
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(first["Location"], second["Location"])
        self.assertShows(self.client.get(second["Location"]), "Vérifiez votre boîte e-mail")


class ResendTests(ConfirmationPublicMixin, PublicTestCase):
    def test_trop_tot_apres_la_reservation(self):
        _, response = self.book()
        page = self.check_page(response)
        answer = self.resend(page)
        self.assertEqual(answer.status_code, 302)
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["attendre"])
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)
        self.assertShows(self.client.get(answer["Location"]), "Patientez quelques minutes")

    def test_nouvel_envoi(self):
        booking, response = self.book()
        page = self.check_page(response)
        with self.later():
            answer = self.resend(page)
            shown = self.client.get(answer["Location"])
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["ok"])
        self.assertShows(shown, "Un nouvel e-mail va vous être envoyé")
        self.assertIn('role="status"', shown.content.decode())
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST, status=OutboundEmail.Status.PENDING).count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 2)
        self.assertTrue(booking.events.filter(action=BookingEvent.Action.CONFIRMATION_SENT).exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="public_confirmation_resent").exists())

    def test_un_envoi_toutes_les_deux_minutes(self):
        _, response = self.book()
        page = self.check_page(response)
        with self.later():
            self.resend(page)
            second = self.resend(page)
        self.assertEqual(parse_qs(urlsplit(second["Location"]).query)["renvoi"], ["attendre"])
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 2)

    def test_nombre_maximal_d_envois(self):
        booking, response = self.book()
        page = self.check_page(response)
        for _ in range(confirmation.MAX_RESENDS):
            confirmation.resend_request(booking_id=booking.pk)
        with self.later():
            answer = self.resend(page)
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["limite"])
        self.assertNotShows(self.check_page(response), "Renvoyer l'e-mail")

    def test_les_refus_n_entament_pas_le_budget_de_l_adresse(self):
        # Revue E×F×G : chaque clic refusé (« attendre ») comptait comme un envoi vers l'adresse destinataire. Cinq
        # clics trop tôt sur une réservation faite avec l'adresse d'une famille (aucun nouvel envoi) lui refusaient
        # ensuite tout renvoi pour sa vraie réservation, pendant 24 heures.
        first, response = self.book()
        page = self.check_page(response)
        for _ in range(views_confirmation.RESEND_RECIPIENT_LIMIT):
            answer = self.resend(page)
            self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["attendre"])
        # La vraie réservation de la famille (même adresse), faite peu après.
        response = self.post_booking(self.slot(hour=15))
        self.assertEqual(response.status_code, 302)
        second = Booking.objects.exclude(pk=first.pk).get()
        self.assertEqual(second.email, first.email)
        page = self.check_page(response)
        with self.later():
            answer = self.resend(page)
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["ok"])
        self.assertTrue(second.events.filter(action=BookingEvent.Action.CONFIRMATION_SENT).exists())

    def test_plus_d_envoi_possible_sans_entamer_le_budget_de_l_adresse(self):
        # Même constat : le refus « limite » d'une réservation qui a épuisé ses envois ne compte pas pour l'adresse.
        booking, response = self.book()
        page = self.check_page(response)
        for _ in range(confirmation.MAX_RESENDS):
            confirmation.resend_request(booking_id=booking.pk)
        with mock.patch.object(views_confirmation, "RESEND_IP_LIMIT", 100), self.later():
            for _ in range(views_confirmation.RESEND_RECIPIENT_LIMIT + 1):
                answer = self.resend(page)
                self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["limite"])
        recipient = hashlib.sha256(booking.email.encode("utf-8")).hexdigest()[:32]
        key = f"public:resend:to:{recipient}"
        self.assertEqual(security.count(key, views_confirmation.RESEND_RECIPIENT_WINDOW), 0)

    def test_limite_par_adresse_ip(self):
        _, response = self.book()
        page = self.check_page(response)
        with mock.patch.object(views_confirmation, "RESEND_IP_LIMIT", 0), self.later():
            answer = self.resend(page)
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["limite"])
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)

    def test_get_refuse(self):
        self.book()
        self.assertEqual(self.client.get(self.url("/merci/renvoyer/")).status_code, 405)

    def test_sans_reservation_en_attente(self):
        booking, response = self.book()
        page = self.check_page(response)
        confirmation.confirm(booking_id=booking.pk)
        with self.later():
            answer = self.resend(page)
        # Réservation confirmée entre-temps : retour à la page « merci », qui le dit (et non à l'accueil, sans un mot).
        self.assertEqual(urlsplit(answer["Location"]).path, self.url("/merci/"))
        self.assertShows(self.client.get(answer["Location"]), "Votre réservation est enregistrée")
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)

    def test_page_merci_apres_confirmation(self):
        booking, response = self.book()
        confirmation.confirm(booking_id=booking.pk)
        self.assertShows(self.check_page(response), "Votre réservation est enregistrée")


class StandaloneResendSecurityTests(ConfirmationPublicMixin, PublicTestCase):
    def test_un_inconnu_ne_peut_rien_renvoyer(self):
        self.book()
        with self.later():
            answer = Client().post("/merci/renvoyer/")
        self.assertEqual(answer.status_code, 302)
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)

    def test_controle_csrf(self):
        strict = Client(enforce_csrf_checks=True)
        response = strict.get(self.booking_url(self.slot()))
        token = hidden_fields(response)
        from .helpers import booking_post

        data = booking_post(self.slot(), csrfmiddlewaretoken=token["csrfmiddlewaretoken"])
        booked = strict.post(f"/professeur/{self.teacher.pk}/reserver/", data)
        self.assertEqual(booked.status_code, 302)
        page = strict.get(booked["Location"])
        with self.later():
            self.assertEqual(strict.post("/merci/renvoyer/").status_code, 403)
            ok = strict.post("/merci/renvoyer/", {"csrfmiddlewaretoken": hidden_fields(page)["csrfmiddlewaretoken"]})
        self.assertEqual(parse_qs(urlsplit(ok["Location"]).query)["renvoi"], ["ok"])


class PageStatesTests(ConfirmationPublicMixin, PublicTestCase):
    def test_delai_depasse(self):
        booking, response = self.book()
        with mock.patch.object(timeutils, "now", return_value=booking.confirm_by):
            page = self.check_page(response)
        # Le titre le dit, sans le mode d'emploi de la confirmation, et « Réserver de nouveau » est proposé
        # (audit complement-parcours#7).
        self.assertShows(page, "Le délai de confirmation est dépassé")
        self.assertShows(page, "Réserver de nouveau")
        self.assertNotShows(page, "Renvoyer l'e-mail")
        self.assertNotShows(page, "Pour confirmer votre réservation")
        self.assertNotShows(page, "Vérifiez votre boîte e-mail")
        # Le créneau est libéré tout de suite : « Réserver de nouveau » mène au formulaire de ce même créneau.
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_plus_d_envoi_possible_explique(self):
        booking, response = self.book()
        for _ in range(confirmation.MAX_RESENDS):
            confirmation.resend_request(booking_id=booking.pk)
        self.assertShows(self.check_page(response), "Le nombre maximal d'envois est atteint")

    def test_limite_par_adresse_destinataire(self):
        _, response = self.book()
        page = self.check_page(response)
        with mock.patch.object(views_confirmation, "RESEND_RECIPIENT_LIMIT", 0), self.later():
            answer = self.resend(page)
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["limite"])
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)


class EmbedResendTests(ConfirmationPublicMixin, PublicTestCase):
    base = "/integre"

    def test_le_jeton_de_la_page_n_est_jamais_prolonge(self):
        _, response = self.book()
        import time

        token = parse_qs(urlsplit(response["Location"]).query)["r"][0]
        # Une minute plus tard (un jeton signé dans la même seconde serait identique) : toujours le même jeton.
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 60):
            page = self.check_page(response)
        self.assertEqual(hidden_fields(page)["r"], token)
        with self.later():
            answer = Client().post("/integre/merci/renvoyer/", {"r": token})
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["r"], [token])
        # La page reste consultable jusqu'à l'échéance de confirmation (plus une marge), jamais au-delà, malgré les
        # visites et les renvois ; elle dit alors qu'elle n'est plus disponible.
        booking = Booking.objects.get()
        open_until = booking.confirm_by.timestamp() + protection.AFTER_DEADLINE
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 11 * 60):
            self.assertShows(Client().get(f"/integre/merci/?r={token}"), "Vérifiez votre boîte e-mail")
        with mock.patch("django.core.signing.time.time", return_value=open_until + 60):
            gone = Client().get(f"/integre/merci/?r={token}")
        self.assertShows(gone, "Cette page n'est plus disponible")
        self.assertNotShows(gone, booking.reference)

    def test_page_et_nouvel_envoi_sans_cookie(self):
        _, response = self.book()
        page = self.check_page(response)
        self.assertShows(page, "Vérifiez votre boîte e-mail")
        self.assertIn("r", hidden_fields(page))
        with self.later():
            answer = Client().post("/integre/merci/renvoyer/", {"r": hidden_fields(page)["r"]})
        location = urlsplit(answer["Location"])
        self.assertEqual(location.path, "/integre/merci/")
        self.assertEqual(parse_qs(location.query)["renvoi"], ["ok"])
        self.assertIn("r", parse_qs(location.query))

    def test_origine_etrangere_refusee(self):
        _, response = self.book()
        page = self.check_page(response)
        with self.later():
            answer = self.resend(page, HTTP_ORIGIN="https://pirate.example")
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)

    def test_jeton_falsifie(self):
        self.book()
        with self.later():
            answer = Client().post("/integre/merci/renvoyer/", {"r": "1:faux:jeton"})
        self.assertEqual(urlsplit(answer["Location"]).path, "/integre/")
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 1)


class PageWindowMixin(ConfirmationPublicMixin):
    """La page « Vérifiez votre boîte e-mail » vit aussi longtemps que la réservation attend (audit ux-familles#3,
    complement-parcours#7) : elle disparaissait au bout de 10 minutes (version intégrée) ou 30 minutes, et
    « Renvoyer l'e-mail » renvoyait alors sans un mot vers l'accueil."""

    def at(self, minutes):
        """Horloge avancée de `minutes` : celle des jetons signés et de la session, et celle de l'application."""
        import time
        from contextlib import ExitStack

        stack = ExitStack()
        stack.enter_context(mock.patch("django.core.signing.time.time", return_value=time.time() + minutes * 60))
        stack.enter_context(self.later(minutes))
        return stack

    def test_renvoyer_apres_onze_minutes_fonctionne(self):
        _, response = self.book()
        page = self.check_page(response)
        with self.at(11):
            answer = self.resend(page)
            self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["ok"])
            self.assertShows(self.client.get(answer["Location"]), "Un nouvel e-mail va vous être envoyé")
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 2)

    def test_delai_long_page_toujours_consultable(self):
        self.site.confirmation_minutes = 180
        self.site.save()
        _, response = self.book()
        with self.at(150):
            self.assertShows(self.check_page(response), "Vérifiez votre boîte e-mail")

    def test_page_trop_ancienne_le_renvoi_explique_au_lieu_de_rediriger(self):
        booking, response = self.book()
        page = self.check_page(response)
        minutes = (booking.confirm_by - timeutils.now()).total_seconds() / 60 + 31
        with self.at(minutes):
            answer = self.resend(page)
        self.assertShows(answer, "Cette page n'est plus disponible")
        self.assertShows(answer, "courriers indésirables")
        self.assertNotShows(answer, booking.reference)

    def test_apres_le_passage_du_minuteur_la_page_explique(self):
        booking, response = self.book()
        with self.at(31):
            confirmation.expire_overdue()
            page = self.check_page(response)
        self.assertShows(page, "Le délai de confirmation est dépassé")
        self.assertShows(page, "Réserver de nouveau")
        # « Réserver de nouveau » mène au formulaire du même créneau, désormais libre, saisie reprise par form.js.
        links = [href for href, attrs in parse(page).links if "data-prefill-last-name" in attrs]
        self.assertEqual(len(links), 1)
        self.assertIn("/reserver/?debut=", links[0])
        self.assertEqual(self.client.get(links[0]).status_code, 200)


class StandalonePageWindowTests(PageWindowMixin, PublicTestCase):
    def end_session(self):
        """La session des familles a pris fin (8 heures, SESSION_COOKIE_AGE) ; le navigateur n'a pas été fermé."""
        self.client.cookies.pop(settings.SESSION_COOKIE_NAME, None)

    def test_delai_de_24_heures_page_et_renvoi_apres_la_fin_de_la_session(self):
        """Relecture : avec un délai de 24 heures, passé 8 heures, la page et « Renvoyer l'e-mail » menaient sans un
        mot à l'accueil alors que la réservation attendait encore."""
        self.site.confirmation_minutes = 1440
        self.site.save()
        booking, response = self.book()
        page = self.check_page(response)
        cookie = self.client.cookies[protection.PAGE_COOKIE_NAME]
        self.assertEqual(cookie["path"], "/merci/")
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["max-age"], "")  # disparaît à la fermeture du navigateur
        self.end_session()
        with self.at(9 * 60):
            shown = self.check_page(response)
            self.assertShows(shown, "Vérifiez votre boîte e-mail")
            self.assertShows(shown, booking.reference)
            answer = self.resend(page)
            self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["renvoi"], ["ok"])
        self.assertEqual(OutboundEmail.objects.filter(kind=REQUEST).count(), 2)
        # Après l'échéance plus 30 minutes : la page l'explique, et le cookie devenu inutile est retiré.
        with self.at(24 * 60 + 31):
            gone = self.check_page(response)
        self.assertShows(gone, "Cette page n'est plus disponible")
        self.assertEqual(self.client.cookies[protection.PAGE_COOKIE_NAME].value, "")

    def test_cookie_sans_effet_une_fois_confirmee(self):
        self.site.confirmation_minutes = 1440
        self.site.save()
        booking, response = self.book()
        confirmation.confirm(booking_id=booking.pk)
        self.end_session()
        with self.at(9 * 60):
            self.assertShows(self.check_page(response), "Cette page n'est plus disponible")

    def test_cookie_falsifie_ou_absent(self):
        self.book()
        self.end_session()
        self.client.cookies[protection.PAGE_COOKIE_NAME] = "1:invente:faux"
        self.assertRedirects(self.client.get("/merci/"), "/", fetch_redirect_response=False)

    def test_pas_de_cookie_sans_confirmation_par_e_mail(self):
        self.site.require_email_confirmation = False
        self.site.save()
        self.book()
        self.assertNotIn(protection.PAGE_COOKIE_NAME, self.client.cookies)


class EmbedPageWindowTests(PageWindowMixin, PublicTestCase):
    base = "/integre"
