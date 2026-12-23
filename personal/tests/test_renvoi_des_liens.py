"""« Recevoir de nouveau mes liens » : réponse neutre, travail hors de la requête, limites, destinataire.

Avant la correction, l'adresse /rendez-vous/mes-liens/ n'existait pas : la famille qui avait perdu son e-mail devait
appeler le conservatoire. Ces tests échouent donc tous sur la version 1.4.2 (adresse et service inconnus).
"""

import datetime as dt
import re
from unittest import mock

from django.core import mail as djmail
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import Booking, BookingEvent, LinkResendRequest, OutboundEmail, RateLimitBucket, SecurityEvent
from core.services import confirmation, link_resend, mail, tokens
from core.services.booking_common import BookingError
from core.tests.factories import make_booking, next_weekday
from notifications.services import send_pending_emails
from personal.tests.helpers import PersonalTestCase
from public.tests.helpers import valid_proof

URL = reverse("personal:resend_links")
SENT_URL = reverse("personal:links_sent")
KNOWN = "lea.martin@example.fr"
UNKNOWN = "personne@example.fr"


class RenvoiTestCase(PersonalTestCase):
    def post(self, email, client=None, ip="203.0.113.7", **extra):
        data = {"email": email, "antirobot": valid_proof(), "site_web": ""}
        data.update(extra)
        return (client or self.client).post(URL, data, REMOTE_ADDR=ip)

    def resent(self):
        return OutboundEmail.objects.filter(kind=link_resend.RESEND_KIND)

    def request_and_process(self, email, now=None, **kwargs):
        response = self.post(email, **kwargs)
        self.assertEqual(response.status_code, 302)
        return link_resend.process_requests(now=now)


class FormulaireEtReponseTests(RenvoiTestCase):
    def test_formulaire_accessible_sans_lien_et_propose_depuis_la_page_lien_necessaire(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recevoir de nouveau mes liens")
        self.assertContains(response, 'data-antirobot="')
        self.assertContains(response, " novalidate")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        page = self.client.get(reverse("personal:home"))
        self.assertContains(page, f'href="{URL}"', status_code=403)

    def test_reponse_identique_pour_une_adresse_connue_ou_inconnue(self):
        known = self.post(KNOWN)
        unknown = self.post(UNKNOWN, ip="203.0.113.8")
        self.assertEqual((known.status_code, known["Location"]), (302, SENT_URL))
        self.assertEqual(known.status_code, unknown.status_code)
        self.assertEqual(known.content, unknown.content)
        # Mêmes en-têtes, valeurs comprises (sauf la date d'expiration, qui suit l'horloge), aucun cookie.
        varying = {"expires", "date"}
        self.assertEqual(
            {k: v for k, v in known.headers.items() if k.lower() not in varying},
            {k: v for k, v in unknown.headers.items() if k.lower() not in varying},
        )
        self.assertNotIn("Set-Cookie", known.headers)
        self.assertEqual(len(known.cookies), 0)
        page = self.client.get(SENT_URL)
        self.assertNotContains(page, KNOWN)
        self.assertContains(page, "indiquée correspond à des rendez-vous à venir")

    def test_la_page_ne_lit_aucun_rendez_vous_et_fait_le_meme_travail(self):
        """Temps de réponse égal : la vue fait les mêmes requêtes, sans jamais lire les rendez-vous."""
        captured = {}
        for name, email, ip in (("connue", KNOWN, "203.0.113.11"), ("inconnue", UNKNOWN, "203.0.113.12")):
            proof = valid_proof()
            with CaptureQueriesContext(connection) as queries:
                response = self.client.post(URL, {"email": email, "antirobot": proof, "site_web": ""}, REMOTE_ADDR=ip)
            self.assertEqual(response.status_code, 302)
            captured[name] = [re.sub(r"'[^']*'|\"s\d+_x\d+\"|\b\d+\b", "?", q["sql"]) for q in queries.captured_queries]
            for query in queries.captured_queries:
                self.assertNotIn("core_booking", query["sql"])
                self.assertNotIn("core_personallink", query["sql"])
                self.assertNotIn("core_outboundemail", query["sql"])
        self.assertEqual(captured["connue"], captured["inconnue"])
        self.assertFalse(OutboundEmail.objects.exists())  # rien avant le passage de la tâche planifiée
        self.assertEqual(LinkResendRequest.objects.count(), 2)

    def test_la_file_ne_garde_pas_l_adresse(self):
        self.post(KNOWN)
        request = LinkResendRequest.objects.get()
        self.assertNotIn("lea", request.address_key)
        self.assertEqual(request.address_key, link_resend.address_key(KNOWN))
        self.assertFalse(RateLimitBucket.objects.filter(key__icontains="lea.martin").exists())
        link_resend.process_requests()
        self.assertFalse(LinkResendRequest.objects.exists())  # supprimée une fois traitée


class DestinataireTests(RenvoiTestCase):
    def test_lien_actif_envoye_a_l_adresse_du_rendez_vous_sans_couper_les_anciens(self):
        self.assertEqual(self.request_and_process("  " + KNOWN.upper()), 1)
        email = self.resent().get()
        self.assertEqual(email.to_address, KNOWN)
        self.assertEqual(email.booking_id, self.booking.pk)
        self.assertIn(tokens.link_url(self.token), email.body_text)
        self.assertIsNotNone(tokens.resolve(self.token))
        self.assertFalse(self.booking.links.filter(revoked_at__isnull=False).exists())
        self.assertIn("Si vous n'êtes pas à l'origine de cette demande", email.body_text)
        event = self.booking.events.get(action=BookingEvent.Action.LINK_RESENT)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.SYSTEM)

    def test_aucun_lien_envoye_a_une_autre_adresse(self):
        other = make_booking(self.teacher, next_weekday(2, hour=10), email="autre.famille@example.fr")
        plus = make_booking(self.teacher, next_weekday(2, hour=11), email="lea.martin+violon@example.fr")
        other_token = tokens.issue_link(other)
        plus_token = tokens.issue_link(plus)
        self.request_and_process(KNOWN)
        self.assertEqual(set(OutboundEmail.objects.values_list("to_address", flat=True)), {KNOWN})
        bodies = "\n".join(OutboundEmail.objects.values_list("body_text", flat=True))
        self.assertNotIn(other_token, bodies)
        self.assertNotIn(plus_token, bodies)
        OutboundEmail.objects.all().delete()
        self.assertEqual(self.request_and_process("lea.martin+autre@example.fr", ip="203.0.113.20"), 0)
        self.assertFalse(OutboundEmail.objects.exists())

    def test_adresse_a_domaine_accentue(self):
        """Les rendez-vous gardent la forme enregistrée (domaine en ASCII) : la saisie accentuée la retrouve."""
        Booking.objects.filter(pk=self.booking.pk).update(email="lea@xn--exmple-cua.fr")
        self.assertEqual(self.request_and_process("lea@exämple.fr"), 1)
        self.assertEqual(self.resent().get().to_address, "lea@xn--exmple-cua.fr")

    def test_seulement_les_rendez_vous_a_venir_non_anonymises(self):
        past = make_booking(self.teacher, timezone.now() - dt.timedelta(days=3), email=KNOWN)
        cancelled = make_booking(self.teacher, next_weekday(2, hour=10), email=KNOWN, status=Booking.Status.CANCELLED)
        erased = make_booking(self.teacher, next_weekday(2, hour=11), email=KNOWN, anonymized_at=timezone.now())
        self.request_and_process(KNOWN)
        self.assertEqual(list(self.resent().values_list("booking_id", flat=True)), [self.booking.pk])
        for booking in (past, cancelled, erased):
            self.assertFalse(OutboundEmail.objects.filter(booking=booking).exists())

    def test_liens_revoques_par_un_agent_rien_ne_part(self):
        tokens.revoke_links(self.booking)
        self.assertEqual(self.request_and_process(KNOWN), 0)
        self.assertFalse(OutboundEmail.objects.exists())
        self.assertFalse(self.booking.links.filter(revoked_at__isnull=True).exists())

    def test_reservation_en_attente_avec_la_limite_des_nouveaux_envois(self):
        for status in (Booking.Status.PENDING, Booking.Status.CLAIM):
            with self.subTest(status=status):
                OutboundEmail.objects.all().delete()
                BookingEvent.objects.all().delete()
                RateLimitBucket.objects.all().delete()
                Booking.objects.filter(pk=self.booking.pk).update(
                    status=status, confirm_by=timezone.now() + dt.timedelta(hours=2)
                )
                self.assertEqual(self.request_and_process(KNOWN), 1)
                self.assertFalse(self.resent().exists())
                self.assertEqual(OutboundEmail.objects.get(kind="family_confirm_request").to_address, KNOWN)
                self.assertEqual(
                    self.booking.events.filter(action=BookingEvent.Action.CONFIRMATION_SENT).count(), 1
                )
        # Plafond des nouveaux envois atteint : plus rien.
        for _ in range(confirmation.MAX_RESENDS):
            BookingEvent.objects.create(
                booking=self.booking, actor_type="system", action=BookingEvent.Action.CONFIRMATION_SENT
            )
        OutboundEmail.objects.all().delete()
        RateLimitBucket.objects.all().delete()
        self.assertEqual(self.request_and_process(KNOWN), 0)
        self.assertFalse(OutboundEmail.objects.exists())

    def test_un_rendez_vous_disparu_n_arrete_pas_les_autres(self):
        second = make_booking(self.teacher, next_weekday(2, hour=10), email=KNOWN)
        real = link_resend.lock_booking

        def lock(booking_id):
            if booking_id == self.booking.pk:
                raise BookingError("Rendez-vous introuvable.")
            return real(booking_id)

        with mock.patch.object(link_resend, "lock_booking", side_effect=lock):
            self.assertEqual(self.request_and_process(KNOWN), 1)
        self.assertEqual(self.resent().get().booking_id, second.pk)


class EnvoiParLaFileTests(RenvoiTestCase):
    def test_la_tache_planifiee_traite_et_envoie(self):
        self.post(KNOWN)
        call_command("run_scheduled", verbosity=0)
        self.assertEqual([message.to for message in djmail.outbox], [[KNOWN]])
        self.assertEqual(self.resent().get().status, OutboundEmail.Status.SENT)

    def test_rendez_vous_annule_depuis(self):
        self.request_and_process(KNOWN)
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        send_pending_emails()
        self.assertEqual(djmail.outbox, [])
        self.assertEqual(self.resent().get().last_error, mail.CANCELLED_BOOKING_REASON)

    def test_adresse_corrigee_depuis(self):
        self.request_and_process(KNOWN)
        Booking.objects.filter(pk=self.booking.pk).update(email="nouvelle@example.fr")
        send_pending_emails()
        self.assertEqual(djmail.outbox, [])
        self.assertEqual(self.resent().get().last_error, mail.ADDRESS_CHANGED_REASON)


class ProtectionsTests(RenvoiTestCase):
    def test_un_renvoi_par_rendez_vous_et_par_24_heures(self):
        """Une liste d'adresses ne permet pas d'inonder une famille : un seul renvoi par rendez-vous et par jour."""
        now = timezone.now()
        self.assertEqual(self.request_and_process(KNOWN, now=now), 1)
        self.assertEqual(self.request_and_process(KNOWN, now=now, ip="198.51.100.1"), 0)
        self.assertEqual(self.resent().count(), 1)
        later = now + link_resend.RESEND_COOLDOWN + dt.timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=later):
            self.assertEqual(self.request_and_process(KNOWN, now=later, ip="198.51.100.2"), 1)

    def test_limite_par_adresse_e_mail_toutes_formes_confondues(self):
        variants = [KNOWN, KNOWN.upper(), f"  {KNOWN}  ", "Lea.Martin@EXAMPLE.fr"]
        responses = [self.post(email, ip=f"203.0.113.{30 + n}") for n, email in enumerate(variants)]
        self.assertEqual({(r.status_code, r["Location"]) for r in responses}, {(302, SENT_URL)})
        self.assertEqual(len({r.content for r in responses}), 1)
        self.assertEqual(LinkResendRequest.objects.count(), link_resend.ADDRESS_LIMIT)
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_links_address_limited").exists())

    def test_limite_par_adresse_ip(self):
        for n in range(link_resend.IP_LIMIT):
            self.assertEqual(self.post(f"famille{n}@example.fr").status_code, 302)
        self.assertEqual(self.post("encore@example.fr").status_code, 429)
        self.assertEqual(LinkResendRequest.objects.count(), link_resend.IP_LIMIT)
        self.assertEqual(self.post(KNOWN, ip="198.51.100.4").status_code, 302)

    def test_limite_par_adresse_ip_v6_regroupee(self):
        for n in range(link_resend.IP_LIMIT):
            self.assertEqual(self.post(f"famille{n}@example.fr", ip=f"2001:db8:1:2::{n + 1:x}").status_code, 302)
        self.assertEqual(self.post("encore@example.fr", ip="2001:db8:1:2:ffff::9").status_code, 429)

    def test_champ_piege_et_anti_robot(self):
        self.assertEqual(self.post(KNOWN, site_web="http://robot.example").status_code, 400)
        no_proof = self.post(KNOWN, antirobot="")
        self.assertContains(no_proof, "La vérification automatique", status_code=400)
        self.assertFalse(LinkResendRequest.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_links_robot").exists())

    def test_preuve_anti_robot_a_usage_unique(self):
        proof = valid_proof()
        self.assertEqual(self.post(KNOWN, antirobot=proof).status_code, 302)
        self.assertEqual(self.post(KNOWN, antirobot=proof).status_code, 400)

    def test_adresse_mal_ecrite(self):
        response = self.post("pas-une-adresse")
        self.assertContains(response, "Saisissez une adresse e-mail valide", status_code=400)
        self.assertContains(response, 'aria-invalid="true"', status_code=400)
        self.assertFalse(LinkResendRequest.objects.exists())

    def test_jeton_csrf_exige(self):
        response = self.post(KNOWN, client=Client(enforce_csrf_checks=True))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(LinkResendRequest.objects.exists())

    def test_l_adresse_saisie_n_est_ecrite_dans_aucun_journal(self):
        with self.assertLogs("resco", level="DEBUG") as logs:
            self.post(UNKNOWN)
            for n in range(link_resend.ADDRESS_LIMIT + 1):
                self.post(UNKNOWN, ip=f"198.51.100.{n + 10}")
            self.post(UNKNOWN, site_web="x")
            link_resend.process_requests()
        self.assertTrue(logs.output)
        self.assertNotIn("personne", "\n".join(logs.output))
        for event in SecurityEvent.objects.all():
            self.assertNotIn("personne", str(event.detail))

    def test_echec_de_l_etape_sans_l_adresse(self):
        self.post(UNKNOWN)
        with mock.patch.object(link_resend, "process_requests", side_effect=RuntimeError(UNKNOWN)):
            with self.assertLogs("resco.notifications", level="ERROR") as logs, self.assertRaises(CommandError):
                call_command("run_scheduled", verbosity=0)
        self.assertNotIn(UNKNOWN, "\n".join(logs.output))
        self.assertIn("RuntimeError", "\n".join(logs.output))


class RobustesseTests(RenvoiTestCase):
    def test_une_erreur_sur_un_rendez_vous_ne_perd_pas_les_autres_demandes(self):
        other = make_booking(self.teacher, next_weekday(2, hour=10), email="autre.famille@example.fr")
        self.post(KNOWN)
        self.post("autre.famille@example.fr", ip="198.51.100.30")
        real = link_resend.queue_family_email

        def queue(kind, booking, suffix, **extra):
            if booking.pk == self.booking.pk:
                raise ValueError(KNOWN)
            return real(kind, booking, suffix, **extra)

        with mock.patch.object(link_resend, "queue_family_email", side_effect=queue):
            with self.assertLogs("resco.personal", level="ERROR") as logs:
                self.assertEqual(link_resend.process_requests(), 1)
        self.assertEqual(list(self.resent().values_list("booking_id", flat=True)), [other.pk])
        self.assertFalse(self.booking.events.filter(action=BookingEvent.Action.LINK_RESENT).exists())
        self.assertIn("ValueError", "\n".join(logs.output))
        self.assertNotIn(KNOWN, "\n".join(logs.output))

    def test_demande_trop_ancienne_supprimee_sans_envoi(self):
        self.post(KNOWN)
        later = timezone.now() + link_resend.REQUEST_MAX_AGE + dt.timedelta(minutes=1)
        self.assertEqual(link_resend.process_requests(now=later), 0)
        self.assertFalse(LinkResendRequest.objects.exists())
        self.assertFalse(OutboundEmail.objects.exists())

    def test_delai_de_24_heures_apres_une_correction_d_adresse(self):
        """Le renvoi parti à l'ancienne adresse ne bloque pas la famille à l'adresse corrigée."""
        self.request_and_process(KNOWN)
        Booking.objects.filter(pk=self.booking.pk).update(email="nouvelle@example.fr")
        self.assertEqual(self.request_and_process("nouvelle@example.fr", ip="198.51.100.31"), 1)
        self.assertEqual(self.resent().order_by("-pk").first().to_address, "nouvelle@example.fr")

    def test_un_renvoi_annule_ou_en_echec_ne_compte_pas_dans_le_delai(self):
        for status in (OutboundEmail.Status.CANCELLED, OutboundEmail.Status.FAILED):
            with self.subTest(status=status):
                OutboundEmail.objects.all().delete()
                RateLimitBucket.objects.all().delete()
                self.request_and_process(KNOWN)
                self.resent().update(status=status)
                self.assertEqual(self.request_and_process(KNOWN, ip="198.51.100.32"), 1)

    def test_variantes_unicode_partagent_le_compteur_par_adresse(self):
        Booking.objects.filter(pk=self.booking.pk).update(email="lea@xn--exmple-cua.fr")
        variants = ["lea@exämple.fr", "LEA@EXÄMPLE.FR", "ｌｅａ@exämple.fr", "lea@xn--exmple-cua.fr"]
        for n, email in enumerate(variants):
            self.post(email, ip=f"203.0.113.{60 + n}")
        self.assertEqual(LinkResendRequest.objects.count(), link_resend.ADDRESS_LIMIT)
        self.assertEqual(len({item.address_key for item in LinkResendRequest.objects.all()}), 1)

    def test_adresse_connue_absente_des_journaux(self):
        with self.assertLogs("resco", level="DEBUG") as logs:
            self.request_and_process(KNOWN)
            call_command("run_scheduled", verbosity=0)
        self.assertEqual(len(djmail.outbox), 1)
        self.assertNotIn("lea.martin", "\n".join(logs.output))
        for event in SecurityEvent.objects.all():
            self.assertNotIn("lea.martin", str(event.detail))


class AdresseCourteTests(PersonalTestCase):
    def test_chemins_plus_courts_qu_un_jeton(self):
        # nginx masque, dans ses journaux, tout segment de 20 caractères ou plus après /rendez-vous/ (un jeton).
        for name in ("resend_links", "links_sent"):
            first = reverse(f"personal:{name}").removeprefix("/rendez-vous/").split("/")[0]
            self.assertLess(len(first), 20)
