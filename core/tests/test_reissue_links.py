"""Fuite des clés : réémission des liens des familles (commande reissue_links) et faits écrits dans la documentation.

Audit du 21/12/2026 :
- AUT-04 : après une fuite de resco.env avec la base, changer RESCO_LINK_KEY ne suffit pas, il faut révoquer et
  réémettre les liens. La commande reissue_links le fait ; ces tests échouent sans elle (commande inconnue).
- AUT-05 et AUT-12 : changer RESCO_LINK_KEY ne coupe PAS les liens déjà envoyés (seule la révocation les coupe), mais
  casse les liens des e-mails suivants tant qu'ils ne sont pas réémis ; changer SECRET_KEY ne touche pas aux liens
  quand RESCO_LINK_KEY est renseignée.
- AUT-06 : SECRET_KEY seule permet de fabriquer le jeton de la page « merci » de la version intégrée, donc de lire une
  réservation en ligne ; une ancienne clé mise dans SECRET_KEY_FALLBACKS reste acceptée (à ne jamais faire après une
  fuite).
"""

import datetime as dt
from io import StringIO
from unittest import mock

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink, SecurityEvent
from core.services import confirmation, links_reissue, tokens
from core.tests.factories import make_booking, make_teacher, next_weekday
from core.tests.test_ldap_settings import reloaded_settings
from public import protection

OLD_LINK_KEY = "ancienne-cle-des-liens-qui-a-fuite-" + "x" * 40
NEW_LINK_KEY = "nouvelle-cle-des-liens-apres-l-incident-" + "y" * 40


def active_links(booking):
    return PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True)


@override_settings(RESCO_LINK_KEY=OLD_LINK_KEY)
class LinkKeyFactsTests(TestCase):
    """Ce que fait, et ne fait pas, un changement de RESCO_LINK_KEY (AUT-05) ou de SECRET_KEY (AUT-12)."""

    def setUp(self):
        self.booking = make_booking(make_teacher(), next_weekday(1))
        self.sent_token = tokens.issue_link(self.booking)

    def test_changer_la_cle_ne_coupe_pas_les_liens_deja_envoyes(self):
        with override_settings(RESCO_LINK_KEY=NEW_LINK_KEY):
            # Le lien déjà envoyé (ou recalculé par quelqu'un qui a la base ET l'ancienne clé) marche toujours.
            self.assertIsNotNone(tokens.resolve(self.sent_token))

    def test_changer_la_cle_casse_les_liens_des_e_mails_suivants(self):
        with override_settings(RESCO_LINK_KEY=NEW_LINK_KEY):
            next_email_token = tokens.email_token(self.booking)
            self.assertNotEqual(next_email_token, self.sent_token)
            self.assertIsNone(tokens.resolve(next_email_token))

    def test_la_revocation_coupe_le_lien(self):
        tokens.revoke_links(self.booking)
        self.assertIsNone(tokens.resolve(self.sent_token))

    def test_changer_secret_key_ne_touche_pas_aux_liens_si_la_cle_des_liens_est_renseignee(self):
        with override_settings(SECRET_KEY="une-toute-nouvelle-cle-secrete-" + "z" * 40):
            self.assertEqual(tokens.email_token(self.booking), self.sent_token)
            self.assertIsNotNone(tokens.resolve(self.sent_token))

    def test_sans_cle_des_liens_changer_secret_key_casse_les_e_mails_suivants(self):
        with override_settings(RESCO_LINK_KEY=""):
            token = tokens.issue_link(self.booking)
            with override_settings(SECRET_KEY="une-toute-nouvelle-cle-secrete-" + "z" * 40):
                self.assertNotEqual(tokens.email_token(self.booking), token)


class SecretKeyLeakFactsTests(TestCase):
    """AUT-06 : ce que permet SECRET_KEY seule, et pourquoi elle ne va jamais dans SECRET_KEY_FALLBACKS."""

    def setUp(self):
        self.booking = make_booking(
            make_teacher(),
            next_weekday(2),
            source=Booking.Source.PUBLIC,
            student_first_name="Zoé",
            email="famille-zoe@example.invalid",
        )

    def merci(self, token):
        return Client().get("/integre/merci/", {"r": token})

    def test_la_cle_seule_ouvre_la_page_merci_de_n_importe_quelle_reservation_en_ligne(self):
        # Jeton fabriqué avec la seule SECRET_KEY, sans rien lire en base : l'identifiant est un simple numéro.
        forged = protection.new_success_token(self.booking.pk)
        response = self.merci(forged)
        self.assertContains(response, "Zoé")
        self.assertContains(response, "famille-zoe@example.invalid")

    def test_une_nouvelle_cle_refuse_les_jetons_de_l_ancienne(self):
        forged = protection.new_success_token(self.booking.pk)
        with override_settings(SECRET_KEY="cle-changee-apres-la-fuite-" + "w" * 40, SECRET_KEY_FALLBACKS=[]):
            self.assertNotContains(self.merci(forged), "Zoé", status_code=302)

    def test_la_cle_seule_permet_de_detourner_l_adresse_d_une_reservation_en_ligne(self):
        # Réglage par défaut (pas de confirmation par e-mail) : l'adresse n'est jamais « vérifiée », toute réservation
        # en ligne à venir est concernée.
        forged = protection.new_success_token(self.booking.pk)
        response = Client().post(
            "/integre/merci/corriger-adresse/",
            {"r": forged, "email": "tiers@example.com", "email_confirmed": "on", "version": self.booking.version},
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(response.status_code, 302)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.email, "tiers@example.com")
        self.assertTrue(SecurityEvent.objects.filter(kind="public_email_corrected").exists())

    def test_l_ancienne_cle_dans_secret_key_fallbacks_reste_acceptee(self):
        old_key = settings.SECRET_KEY
        forged = protection.new_success_token(self.booking.pk)
        with override_settings(SECRET_KEY="cle-changee-apres-la-fuite-" + "w" * 40, SECRET_KEY_FALLBACKS=[old_key]):
            self.assertContains(self.merci(forged), "Zoé")

    def test_aucune_ancienne_cle_par_defaut(self):
        self.assertEqual(settings.SECRET_KEY_FALLBACKS, [])

    def test_anciennes_cles_lues_dans_resco_secret_key_fallbacks(self):
        with reloaded_settings(RESCO_SECRET_KEY_FALLBACKS=" cle-a , cle-b ,") as module:
            self.assertEqual(module.SECRET_KEY_FALLBACKS, ["cle-a", "cle-b"])
        with reloaded_settings(RESCO_SECRET_KEY_FALLBACKS=None) as module:
            self.assertEqual(module.SECRET_KEY_FALLBACKS, [])


@override_settings(RESCO_LINK_KEY=NEW_LINK_KEY)
class ReissueLinksCommandTests(TestCase):
    """AUT-04 : la commande reissue_links, à lancer après le changement de RESCO_LINK_KEY."""

    def setUp(self):
        self.teacher = make_teacher()
        with override_settings(RESCO_LINK_KEY=OLD_LINK_KEY):
            self.confirmed = make_booking(self.teacher, next_weekday(1, hour=14))
            self.confirmed_token = tokens.issue_link(self.confirmed)
            now = timezone.now()
            self.pending = make_booking(
                self.teacher,
                next_weekday(1, hour=15),
                status=Booking.Status.PENDING,
                source=Booking.Source.PUBLIC,
                email="attente@example.invalid",
                confirm_by=now + dt.timedelta(hours=12),
            )
            self.pending_token = tokens.issue_link(self.pending)
            self.no_email = make_booking(self.teacher, next_weekday(1, hour=16), email="")
            self.no_email_token = tokens.issue_link(self.no_email)
            self.revoked = make_booking(self.teacher, next_weekday(3, hour=14))
            tokens.issue_link(self.revoked)
            tokens.revoke_links(self.revoked)  # choix d'un agent : la commande n'y touche pas
            start = now - dt.timedelta(days=3)
            self.past = make_booking(self.teacher, start, status=Booking.Status.ATTENDED)
            self.past_token = tokens.issue_link(self.past)
        OutboundEmail.objects.all().delete()

    def run_command(self, *args):
        out = StringIO()
        call_command("reissue_links", *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_reemet_et_envoie_les_liens_des_rendez_vous_a_venir(self):
        out = self.run_command("--yes")
        # Anciens liens coupés, y compris pour qui aurait recalculé les jetons avec la base et l'ancienne clé.
        for token in (self.confirmed_token, self.pending_token, self.no_email_token):
            self.assertIsNone(tokens.resolve(token))
        for booking in (self.confirmed, self.pending, self.no_email):
            self.assertEqual(active_links(booking).count(), 1)
            # Le nouveau lien est calculé avec la NOUVELLE clé : celui que recevra chaque e-mail fonctionne.
            new_token = tokens.email_token(booking)
            self.assertIsNotNone(tokens.resolve(new_token))
            self.assertTrue(booking.events.filter(action=BookingEvent.Action.LINK_REVOKED).exists())
        new_link = OutboundEmail.objects.get(booking=self.confirmed, kind="family_new_link")
        self.assertIn(tokens.email_token(self.confirmed), new_link.body_text)
        self.assertNotIn(self.confirmed_token, new_link.body_text)
        # Réservation en attente : une nouvelle demande de confirmation, jamais un e-mail « nouveau lien ».
        request = OutboundEmail.objects.get(booking=self.pending, kind=confirmation.REQUEST_KIND)
        self.assertIn(tokens.email_token(self.pending), request.body_text)
        self.assertFalse(OutboundEmail.objects.filter(booking=self.pending, kind="family_new_link").exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=self.no_email).exists())
        self.assertIn("1 rendez-vous confirmé(s)", out)
        self.assertIn("1 réservation(s) en attente", out)
        self.assertIn("1 rendez-vous sans adresse e-mail", out)

    def test_l_auteur_est_le_systeme(self):
        self.run_command("--yes")
        event = self.confirmed.events.get(action=BookingEvent.Action.LINK_SENT)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.SYSTEM)
        self.assertIsNone(event.actor)
        self.assertEqual(event.actor_label, links_reissue.ACTOR_LABEL)

    def test_lien_revoque_par_un_agent_laisse_tel_quel(self):
        out = self.run_command("--yes")
        self.assertFalse(active_links(self.revoked).exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=self.revoked).exists())
        self.assertIn("1 rendez-vous dont un agent a révoqué le lien", out)

    def test_rendez_vous_passes_sans_l_option_non_traites(self):
        out = self.run_command("--yes")
        self.assertIsNotNone(tokens.resolve(self.past_token))
        self.assertIn("--revoquer-les-autres", out)

    def test_rendez_vous_passes_avec_l_option_revoques_sans_envoi(self):
        out = self.run_command("--yes", "--revoquer-les-autres")
        self.assertIsNone(tokens.resolve(self.past_token))
        self.assertFalse(active_links(self.past).exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=self.past).exists())
        self.assertTrue(self.past.events.filter(action=BookingEvent.Action.LINK_REVOKED).exists())
        self.assertIn("1 rendez-vous passé(s) ou annulé(s) : lien révoqué", out)

    def test_essai_ne_modifie_rien(self):
        links_before = list(PersonalLink.objects.order_by("pk").values_list("pk", "revoked_at"))
        events_before = BookingEvent.objects.count()
        out = self.run_command("--essai", "--revoquer-les-autres")
        self.assertEqual(list(PersonalLink.objects.order_by("pk").values_list("pk", "revoked_at")), links_before)
        self.assertEqual(BookingEvent.objects.count(), events_before)
        self.assertFalse(OutboundEmail.objects.exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="personal_links_reissued").exists())
        self.assertIsNotNone(tokens.resolve(self.confirmed_token))
        self.assertIn("Essai", out)
        self.assertIn("1 rendez-vous confirmé(s)", out)
        self.assertIn("1 rendez-vous passé(s) ou annulé(s)", out)

    def test_sans_confirmation_rien_n_est_fait(self):
        with mock.patch("builtins.input", side_effect=EOFError):
            with self.assertRaisesMessage(CommandError, "--yes"):
                self.run_command()
        self.assertIsNotNone(tokens.resolve(self.confirmed_token))
        self.assertFalse(OutboundEmail.objects.exists())

    def test_reponse_non_rien_n_est_fait(self):
        with mock.patch("builtins.input", return_value="non"):
            with self.assertRaisesMessage(CommandError, "annulée"):
                self.run_command()
        self.assertIsNotNone(tokens.resolve(self.confirmed_token))

    def test_journal_de_securite_sans_donnee_de_famille(self):
        self.run_command("--yes")
        event = SecurityEvent.objects.get(kind="personal_links_reissued")
        self.assertEqual(
            event.detail,
            {
                "new_link_emails": 1,
                "confirmation_requests": 1,
                "without_email": 1,
                "revoked_by_staff": 1,
                "already_reissued": 0,
                "changed_meanwhile": 0,
                "other_links_revoked": 0,
                "failed": 0,
            },
        )

    def test_un_echec_n_arrete_pas_les_autres(self):
        real = links_reissue.booking_service.revoke_link

        def flaky(*, booking_id, actor, send_new):
            if booking_id == self.pending.pk:
                raise RuntimeError("panne simulée")
            return real(booking_id=booking_id, actor=actor, send_new=send_new)

        with mock.patch.object(links_reissue.booking_service, "revoke_link", side_effect=flaky):
            with self.assertRaisesMessage(CommandError, self.pending.reference):
                with self.assertLogs("core.services.links_reissue", "ERROR"):
                    self.run_command("--yes")
        self.assertIsNone(tokens.resolve(self.confirmed_token))
        self.assertIsNotNone(tokens.resolve(self.pending_token))  # en échec : inchangé, signalé

    def test_reservation_dont_l_echeance_est_passee_non_reemise(self):
        expired = make_booking(
            self.teacher,
            next_weekday(4, hour=14),
            status=Booking.Status.PENDING,
            source=Booking.Source.PUBLIC,
            email="echue@example.invalid",
            confirm_by=timezone.now() - dt.timedelta(minutes=5),
        )
        token = tokens.issue_link(expired)
        self.run_command("--yes")
        self.assertIsNotNone(tokens.resolve(token))  # sans l'option : laissée telle quelle (« Réserver de nouveau »)
        self.assertFalse(OutboundEmail.objects.filter(booking=expired).exists())
        self.run_command("--yes", "--revoquer-les-autres")
        self.assertIsNone(tokens.resolve(token))
        self.assertFalse(OutboundEmail.objects.filter(booking=expired).exists())

    def test_rendez_vous_annule_et_rendez_vous_efface(self):
        cancelled = make_booking(self.teacher, next_weekday(4, hour=15), status=Booking.Status.CANCELLED)
        cancelled_token = tokens.issue_link(cancelled)
        erased = make_booking(self.teacher, next_weekday(4, hour=16), anonymized_at=timezone.now())
        erased_token = tokens.issue_link(erased)
        self.run_command("--yes")
        self.assertFalse(OutboundEmail.objects.filter(booking__in=[cancelled, erased]).exists())
        self.assertEqual(active_links(erased).count(), 1)  # effacé : jamais réémis
        self.run_command("--yes", "--revoquer-les-autres")
        self.assertIsNone(tokens.resolve(cancelled_token))
        self.assertIsNone(tokens.resolve(erased_token))
        self.assertFalse(erased.events.filter(action=BookingEvent.Action.LINK_REVOKED).exists())
        self.assertFalse(OutboundEmail.objects.filter(booking__in=[cancelled, erased]).exists())

    def test_lien_revoque_par_un_agent_pendant_l_operation(self):
        real_lock = links_reissue.lock_booking

        def agent_first(booking_id):
            if booking_id == self.confirmed.pk:
                tokens.revoke_links(self.confirmed)  # l'agent a cliqué « Révoquer le lien » juste avant
            return real_lock(booking_id)

        with mock.patch.object(links_reissue, "lock_booking", side_effect=agent_first):
            self.run_command("--yes")
        self.assertFalse(active_links(self.confirmed).exists())  # la révocation de l'agent l'emporte
        self.assertFalse(OutboundEmail.objects.filter(booking=self.confirmed).exists())
        self.assertEqual(SecurityEvent.objects.get(kind="personal_links_reissued").detail["changed_meanwhile"], 1)

    def test_reprise_apres_interruption_sans_second_lien(self):
        start = timezone.now()
        real = links_reissue.booking_service.revoke_link

        def interrupted(*, booking_id, actor, send_new):
            if booking_id != self.confirmed.pk:
                raise RuntimeError("coupure simulée")
            return real(booking_id=booking_id, actor=actor, send_new=send_new)

        with mock.patch.object(links_reissue.booking_service, "revoke_link", side_effect=interrupted):
            with self.assertRaisesMessage(CommandError, "--depuis"):
                with self.assertLogs("core.services.links_reissue", "ERROR"):
                    self.run_command("--yes")
        first_token = tokens.email_token(self.confirmed)
        out = self.run_command("--yes", "--depuis", start.isoformat())
        self.assertEqual(tokens.email_token(self.confirmed), first_token)  # pas de second lien
        self.assertEqual(OutboundEmail.objects.filter(booking=self.confirmed, kind="family_new_link").count(), 1)
        self.assertIsNone(tokens.resolve(self.pending_token))  # traitée à la reprise
        self.assertTrue(OutboundEmail.objects.filter(booking=self.pending, kind=confirmation.REQUEST_KIND).exists())
        self.assertIn("1 rendez-vous déjà servis", out)

    def test_depuis_illisible_ou_futur(self):
        with self.assertRaisesMessage(CommandError, "illisible"):
            self.run_command("--yes", "--depuis", "hier soir")
        future = (timezone.now() + dt.timedelta(hours=1)).isoformat()
        with self.assertRaisesMessage(CommandError, "futur"):
            self.run_command("--yes", "--depuis", future)
        self.assertIsNotNone(tokens.resolve(self.confirmed_token))

    def test_avertit_si_la_cle_des_liens_est_vide(self):
        err = StringIO()
        with override_settings(RESCO_LINK_KEY=""):
            call_command("reissue_links", "--essai", stdout=StringIO(), stderr=err)
        self.assertIn("RESCO_LINK_KEY est vide", err.getvalue())
