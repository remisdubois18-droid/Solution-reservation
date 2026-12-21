"""Ouverture du lien personnel : /rendez-vous/<jeton>/ (EF-06, ENF-04)."""

from django.urls import reverse

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink, SecurityEvent
from core.services import tokens
from core.tests.factories import make_booking, next_weekday
from personal.tests.helpers import PersonalTestCase
from personal.views import INVALID_LIMIT, OPEN_LIMIT, SESSION_KEY


class OpenValidLinkTests(PersonalTestCase):
    def test_redirige_vers_la_page_sans_jeton(self):
        response = self.client.get(reverse("personal:open", kwargs={"token": self.token}))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/rendez-vous/")
        self.assertNotIn(self.token, response["Location"])
        self.assertNotIn(self.token, response.content.decode())

    def test_le_jeton_n_apparait_plus_apres_la_redirection(self):
        response = self.open_link()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain[-1][0], "/rendez-vous/")
        self.assertNotIn(self.token, response.content.decode())
        # Le jeton n'est pas non plus mémorisé dans la session : seulement le numéro du lien.
        link = PersonalLink.objects.get(booking=self.booking)
        self.assertEqual(self.client.session[SESSION_KEY], link.pk)
        self.assertNotIn(self.token, str(dict(self.client.session)))

    def test_ouvrir_le_lien_ne_modifie_aucune_donnee(self):
        """Un antivirus de messagerie qui ouvre le lien ne doit rien changer (sauf la dernière utilisation)."""
        before = Booking.objects.values().get(pk=self.booking.pk)
        events = BookingEvent.objects.count()
        emails = OutboundEmail.objects.count()
        links = list(PersonalLink.objects.values_list("pk", "revoked_at", "token_hash"))
        self.assertIsNone(PersonalLink.objects.get(booking=self.booking).last_used_at)

        self.open_link()
        self.open_link()

        self.assertEqual(Booking.objects.values().get(pk=self.booking.pk), before)
        self.assertEqual(BookingEvent.objects.count(), events)
        self.assertEqual(OutboundEmail.objects.count(), emails)
        self.assertEqual(list(PersonalLink.objects.values_list("pk", "revoked_at", "token_hash")), links)
        self.assertIsNotNone(PersonalLink.objects.get(booking=self.booking).last_used_at)

    def test_lien_d_un_rendez_vous_annule_reste_consultable(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        response = self.open_link()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce rendez-vous est annulé")

    def test_un_second_lien_remplace_le_premier_dans_la_session(self):
        other = make_booking(
            self.teacher,
            next_weekday(1, hour=15, weeks_ahead=2),
            student_first_name="Hugo",
            student_last_name="Durand",
            email="hugo@example.fr",
        )
        other_token = tokens.issue_link(other)
        first = self.open_link()
        self.assertContains(first, "Léa Martin")
        second = self.open_link(token=other_token)
        self.assertContains(second, "Hugo Durand")
        self.assertNotContains(second, "Léa Martin")
        # La session n'a plus de lien vers le premier rendez-vous.
        home = self.client.get(reverse("personal:home"))
        self.assertNotContains(home, "Léa Martin")

    def test_pages_privees_non_mises_en_cache_et_non_indexees(self):
        response = self.client.get(reverse("personal:open", kwargs={"token": self.token}))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")

    def test_methodes_autres_que_lecture_refusees(self):
        response = self.client.post(reverse("personal:open", kwargs={"token": self.token}))
        self.assertEqual(response.status_code, 405)
        self.assertIsNone(self.client.session.get(SESSION_KEY))


class OpenInvalidLinkTests(PersonalTestCase):
    def test_jeton_inconnu(self):
        response = self.open_link(token="x" * 43)
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Ce lien n'est plus utilisable", status_code=404)
        self.assertContains(response, "n'est plus valable, ou son adresse est incomplète", status_code=404)
        self.assertContains(response, "adressez-vous directement au conservatoire", status_code=404)
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    def test_jeton_revoque(self):
        tokens.revoke_links(self.booking)
        response = self.open_link()
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "n'est plus valable, ou son adresse est incomplète", status_code=404)
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    def test_ancien_lien_inutilisable_apres_un_nouveau_lien(self):
        new_token = tokens.issue_link(self.booking)
        self.assertEqual(self.open_link(token=self.token).status_code, 404)
        self.assertEqual(self.open_link(token=new_token).status_code, 200)

    def test_aucune_fuite_entre_jeton_inconnu_et_jeton_revoque(self):
        """La page ne doit pas permettre de distinguer un jeton révoqué (qui a existé) d'un jeton inventé."""
        tokens.revoke_links(self.booking)
        revoked = self.open_link(token=self.token)
        unknown = self.open_link(token="y" * 43)
        self.assertEqual(revoked.status_code, unknown.status_code)
        self.assertEqual(revoked.content, unknown.content)

    def test_la_page_d_erreur_ne_revele_rien_du_rendez_vous(self):
        tokens.revoke_links(self.booking)
        response = self.open_link()
        html = response.content.decode()
        for secret in ("Martin", "Léa", "Violon", "Alice", self.booking.reference, self.token):
            self.assertNotIn(secret, html)

    def test_jeton_trop_long_ou_bizarre_sans_erreur_serveur(self):
        for token in ("a" * 500, "%00%00", "..", "<script>alert(1)</script>"):
            response = self.client.get("/rendez-vous/" + token + "/")
            self.assertEqual(response.status_code, 404, token)
            self.assertNotIn("<script>alert", response.content.decode())

    def test_rendez_vous_anonymise(self):
        Booking.objects.filter(pk=self.booking.pk).update(anonymized_at=timeutils.now())
        self.assertEqual(self.open_link().status_code, 404)

    def test_jeton_invalide_journalise_sans_le_jeton(self):
        self.open_link(token="z" * 43)
        event = SecurityEvent.objects.get(kind="personal_token_invalid")
        self.assertNotIn("z" * 43, str(event.detail))
        self.assertEqual(event.detail, {})


class OpenRateLimitTests(PersonalTestCase):
    def guess(self):
        return self.client.get(reverse("personal:open", kwargs={"token": "g" * 43}))

    def test_limitation_des_jetons_invalides(self):
        for _ in range(INVALID_LIMIT):
            self.assertEqual(self.guess().status_code, 404)
        blocked = self.guess()
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Retry-After", blocked)
        self.assertContains(blocked, "Trop de tentatives", status_code=429)

    def test_un_seul_evenement_de_securite_pour_le_blocage(self):
        for _ in range(INVALID_LIMIT + 5):
            self.guess()
        self.assertEqual(SecurityEvent.objects.filter(kind="personal_rate_limited").count(), 1)
        # Les tentatives en dessous de la limite sont journalisées une par une.
        self.assertEqual(SecurityEvent.objects.filter(kind="personal_token_invalid").count(), INVALID_LIMIT)

    def test_la_limite_est_par_adresse_ip(self):
        for _ in range(INVALID_LIMIT + 1):
            self.guess()
        other = self.client.get(
            reverse("personal:open", kwargs={"token": "h" * 43}), REMOTE_ADDR="203.0.113.9"
        )
        self.assertEqual(other.status_code, 404)

    def test_un_lien_valide_reste_utilisable_pour_une_famille_qui_se_trompe(self):
        for _ in range(INVALID_LIMIT + 1):
            self.guess()
        response = self.client.get(reverse("personal:open", kwargs={"token": self.token}))
        self.assertEqual(response.status_code, 302)

    def test_limite_generale_des_ouvertures(self):
        url = reverse("personal:open", kwargs={"token": self.token})
        for _ in range(OPEN_LIMIT):
            self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.get(url).status_code, 429)
