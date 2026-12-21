"""« Recevoir de nouveau mes liens » (audit UTI-05) : réponse neutre, envoi à la seule adresse saisie, limites.

Avant la correction, une famille qui avait perdu son e-mail n'avait aucun moyen en ligne de recevoir son lien : ces
tests échouaient tous (l'adresse /mes-liens/ n'existait pas).
"""

import datetime as dt
import time
from unittest import mock

from django.test import Client

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink, SecurityEvent
from core.services import booking as booking_service
from core.services import family_links, tokens
from core.services.booking_common import Actor
from core.tests.factories import make_booking
from notifications import services as notification_services
from public import views_links

from .helpers import PublicTestCase, valid_proof

KNOWN = "famille.dupont@example.invalid"


def links_post(email, **overrides):
    data = {"email": email, "antirobot": valid_proof(), "site_web": ""}
    data.update(overrides)
    return data


class LinksTestCase(PublicTestCase):
    def setUp(self):
        super().setUp()
        self.booking = make_booking(self.teacher, self.slot(14, 0), email=KNOWN)
        self.second = make_booking(self.teacher, self.slot(15, 0), email=KNOWN, student_first_name="Hugo")

    def post(self, email, **overrides):
        return self.client.post(self.url("/mes-liens/"), links_post(email, **overrides))

    def links_emails(self):
        return OutboundEmail.objects.filter(kind=family_links.FAMILY_LINKS_KIND)


class NeutralAnswerTests(LinksTestCase):
    def test_page_du_formulaire(self):
        response = self.client.get(self.url("/mes-liens/"))
        self.assertShows(response, "Recevoir de nouveau mes liens")
        self.assertContains(response, "novalidate")
        self.assertContains(response, 'data-antirobot="')

    def test_meme_reponse_adresse_connue_ou_inconnue(self):
        known = self.post(KNOWN)
        unknown = self.post("personne@example.invalid")
        self.assertEqual(known.status_code, 302)
        self.assertEqual((known.status_code, known["Location"]), (unknown.status_code, unknown["Location"]))
        self.assertEqual(known["Location"], self.url("/mes-liens/demande-envoyee/"))
        page_known = self.client.get(known["Location"]).content
        page_unknown = self.client.get(unknown["Location"]).content
        self.assertEqual(page_known, page_unknown)
        # Seule l'adresse connue reçoit des e-mails ; rien n'est créé pour l'adresse inconnue.
        self.assertEqual(set(self.links_emails().values_list("to_address", flat=True)), {KNOWN})

    def test_meme_reponse_quand_la_limite_de_l_adresse_est_atteinte(self):
        responses = [self.post(KNOWN) for _ in range(views_links.LINKS_ADDRESS_LIMIT + 1)]
        self.assertEqual({(r.status_code, r["Location"]) for r in responses}, {(302, self.url("/mes-liens/demande-envoyee/"))})

    def test_temps_de_reponse_egal(self):
        """Tout formulaire valide attend la même durée minimale : adresse connue, inconnue ou limite atteinte."""
        with mock.patch.object(views_links, "LINKS_RESPONSE_SECONDS", 0.15):
            for email in (KNOWN, "personne@example.invalid"):
                with self.subTest(email=email):
                    started = time.monotonic()
                    self.post(email)
                    self.assertGreaterEqual(time.monotonic() - started, 0.15)
        with mock.patch.object(views_links, "_pad_response") as pad:
            for _ in range(views_links.LINKS_ADDRESS_LIMIT + 1):
                self.post("autre@example.invalid")
            self.post(KNOWN)
        self.assertEqual(pad.call_count, views_links.LINKS_ADDRESS_LIMIT + 2)

    def test_erreur_pendant_l_envoi_meme_reponse(self):
        """Une erreur n'arrive que pour une adresse qui a des rendez-vous : elle ne doit jamais donner une page d'erreur."""
        with mock.patch.object(family_links, "send_links", side_effect=RuntimeError("panne")):
            with self.assertLogs("public.views_links", level="ERROR") as logs:
                response = self.post(KNOWN)
        self.assertEqual((response.status_code, response["Location"]), (302, self.url("/mes-liens/demande-envoyee/")))
        self.assertNotIn(KNOWN, "\n".join(logs.output))

    def test_envoi_compris_dans_la_duree_minimale(self):
        """Le travail qui dépend de l'adresse se fait AVANT la fin de l'attente : la durée totale reste la même."""
        order = []
        real_pad = views_links._pad_response

        def pad(started, seconds):
            order.append("attente")
            real_pad(started, seconds)

        with mock.patch.object(family_links, "send_links", side_effect=lambda *a, **k: order.append("envoi")), \
                mock.patch.object(views_links, "_pad_response", side_effect=pad):
            self.post(KNOWN)
        self.assertEqual(order, ["envoi", "attente"])

    def test_empreinte_avec_cle(self):
        import hashlib

        plain = hashlib.sha256(KNOWN.encode()).hexdigest()[:24]
        self.assertNotEqual(views_links.address_fingerprint(KNOWN), plain)
        self.assertEqual(views_links.address_fingerprint(KNOWN), views_links.address_fingerprint("Famille.Dupont+1@example.invalid"))

    def test_journal_sans_adresse_en_clair(self):
        self.post(KNOWN)
        event = SecurityEvent.objects.get(kind="public_links_requested")
        self.assertNotIn(KNOWN, str(event.detail))
        self.assertEqual(event.detail["email_fp"], views_links.address_fingerprint(KNOWN))
        self.assertNotIn("sent", event.detail)


class SendingTests(LinksTestCase):
    def test_un_e_mail_par_rendez_vous_a_venir_a_l_adresse_saisie(self):
        old_token = tokens.issue_link(self.booking)
        self.post("  Famille.Dupont@EXAMPLE.invalid ")
        emails = list(self.links_emails().order_by("pk"))
        self.assertEqual([email.booking_id for email in emails], [self.booking.pk, self.second.pk])
        self.assertEqual({email.to_address for email in emails}, {KNOWN})
        # Même lien qu'avant (réémis, pas remplacé) : l'ancien e-mail de la famille fonctionne toujours.
        self.assertIn(tokens.link_url(old_token), emails[0].body_text)
        self.assertEqual(tokens.resolve(old_token).booking_id, self.booking.pk)
        self.assertEqual(PersonalLink.objects.filter(booking=self.booking).count(), 1)
        # Le second rendez-vous n'avait pas de lien : il en reçoit un, qui ouvre bien ce rendez-vous.
        second_token = tokens.active_token(self.second)
        self.assertIn(tokens.link_url(second_token), emails[1].body_text)
        self.assertEqual(
            BookingEvent.objects.filter(booking=self.booking, action=BookingEvent.Action.LINK_SENT).count(), 1
        )

    def test_aucun_envoi_vers_une_autre_adresse(self):
        make_booking(self.teacher, self.slot(16, 0), email="autre.famille@example.invalid")
        # Variantes qui ne sont PAS l'adresse enregistrée : « +… », autre domaine, préfixe.
        for email in ("famille.dupont+1@example.invalid", "famille.dupont@example.org", "dupont@example.invalid"):
            self.post(email)
        self.assertFalse(self.links_emails().exists())
        self.post(KNOWN)
        self.assertEqual(set(self.links_emails().values_list("to_address", flat=True)), {KNOWN})

    def test_seulement_les_rendez_vous_a_venir_non_effaces(self):
        now = timeutils.now()
        past = make_booking(self.teacher, now - dt.timedelta(days=2), email=KNOWN)
        cancelled = make_booking(self.teacher, self.slot(16, 0), email=KNOWN, status=Booking.Status.CANCELLED)
        pending = make_booking(self.teacher, self.slot(15, 30), email=KNOWN, status=Booking.Status.PENDING)
        erased = make_booking(self.teacher, self.slot(16, 30), email=KNOWN, anonymized_at=now)
        self.post(KNOWN)
        sent_for = set(self.links_emails().values_list("booking_id", flat=True))
        self.assertEqual(sent_for, {self.booking.pk, self.second.pk})
        for booking in (past, cancelled, pending, erased):
            self.assertFalse(PersonalLink.objects.filter(booking=booking).exists())

    def test_lien_desactive_par_un_agent_non_recree(self):
        tokens.issue_link(self.booking)
        tokens.revoke_links(self.booking)
        self.post(KNOWN)
        email = self.links_emails().get(booking=self.booking)
        self.assertNotIn("/rendez-vous/", email.body_text)
        self.assertIn("conservatoire", email.body_text)
        self.assertFalse(PersonalLink.objects.filter(booking=self.booking, revoked_at__isnull=True).exists())

    def test_nombre_de_rendez_vous_borne(self):
        with mock.patch.object(family_links, "MAX_BOOKINGS", 1):
            self.post(KNOWN)
        self.assertEqual(list(self.links_emails().values_list("booking_id", flat=True)), [self.booking.pk])

    def test_e_mail_perime_si_le_rendez_vous_est_annule_avant_l_envoi(self):
        self.post(KNOWN)
        email = self.links_emails().get(booking=self.booking)
        booking_service.cancel_booking(
            booking_id=self.booking.pk, expected_version=self.booking.version, actor=Actor.system()
        )
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.CANCELLED)
        self.assertTrue(notification_services.skip_reason(email, timeutils.now()))

    def test_une_confirmation_en_file_n_est_pas_retiree(self):
        from core.services import mail

        confirmation = mail.enqueue(
            "family_confirmation", KNOWN, mail.booking_context(self.booking, link=""), "test-confirmation",
            booking=self.booking,
        )
        self.post(KNOWN)
        confirmation.refresh_from_db()
        self.assertEqual(confirmation.status, OutboundEmail.Status.PENDING)

    def test_variante_unicode_envoyee_a_l_adresse_enregistree(self):
        self.post("famille.dupont@ｅｘａｍｐｌｅ.invalid")  # domaine en lettres pleine chasse
        self.assertEqual(set(self.links_emails().values_list("to_address", flat=True)), {KNOWN})

    def test_rendez_vous_efface_apres_la_mise_en_file(self):
        self.post(KNOWN)
        email = self.links_emails().get(booking=self.booking)
        Booking.objects.filter(pk=self.booking.pk).update(anonymized_at=timeutils.now())
        email.refresh_from_db()
        self.assertTrue(notification_services.skip_reason(email, timeutils.now()))


class LimitTests(LinksTestCase):
    def test_limite_par_adresse_y_compris_ses_variantes(self):
        for email in (KNOWN, "FAMILLE.DUPONT@example.invalid", "famille.dupont+x@example.invalid"):
            self.post(email)
        sent = self.links_emails().count()
        self.assertEqual(views_links.LINKS_ADDRESS_LIMIT, 3)
        self.post(KNOWN)  # 4e demande pour la même boîte : rien ne part
        self.assertEqual(self.links_emails().count(), sent)
        self.assertTrue(SecurityEvent.objects.filter(kind="public_links_throttled").exists())

    def test_limite_par_adresse_ip(self):
        with mock.patch.object(views_links, "LINKS_IP_LIMIT", 2):
            self.post("a@example.invalid")
            self.post("b@example.invalid")
            response = self.post(KNOWN)
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], str(views_links.LINKS_IP_WINDOW))
        self.assertFalse(self.links_emails().exists())

    def test_anti_robot_exige(self):
        response = self.post(KNOWN, antirobot="")
        self.assertEqual(response.status_code, 400)
        response = self.post(KNOWN, site_web="http://robot.example")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.links_emails().exists())
        self.assertEqual(SecurityEvent.objects.filter(kind="public_links_robot").count(), 2)

    def test_preuve_anti_robot_a_usage_unique(self):
        proof = valid_proof()
        self.post(KNOWN, antirobot=proof)
        self.links_emails().delete()
        response = self.post("personne@example.invalid", antirobot=proof)
        self.assertEqual(response.status_code, 400)

    def test_adresse_mal_ecrite(self):
        response = self.post("pas-une-adresse")
        self.assertShows(response, "Le formulaire contient 1 erreur")
        self.assertFalse(self.links_emails().exists())

    def test_csrf_page_autonome(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post("/mes-liens/", links_post(KNOWN))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.links_emails().exists())

    def test_integre_refuse_un_autre_site(self):
        response = self.client.post("/integre/mes-liens/", links_post(KNOWN), HTTP_ORIGIN="https://pirate.example")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.links_emails().exists())

    def test_integre_meme_origine(self):
        response = self.client.post("/integre/mes-liens/", links_post(KNOWN), HTTP_ORIGIN="http://testserver")
        self.assertEqual(response["Location"], "/integre/mes-liens/demande-envoyee/")
        self.assertTrue(self.links_emails().exists())


class EntryPointsTests(PublicTestCase):
    def test_pages_du_lien_personnel_proposent_le_formulaire(self):
        self.assertContains(self.client.get("/rendez-vous/"), 'href="/mes-liens/"', status_code=403)
        response = self.client.get("/rendez-vous/jeton-inconnu-mais-assez-long-pour-etre-lu/", follow=True)
        self.assertContains(response, "Ce lien n'est plus utilisable", status_code=response.status_code)
        self.assertContains(response, 'href="/mes-liens/"', status_code=response.status_code)

    def test_accueil_bon_a_savoir(self):
        from core.tests.factories import make_teacher

        make_teacher("Bruno Durand")
        self.assertContains(self.client.get("/"), 'href="/mes-liens/"')
