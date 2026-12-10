"""Annulation du rendez-vous par la famille (EF-06)."""

import datetime as dt

from django.urls import reverse

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, SecurityEvent, SiteText
from core.services import availability
from core.services.booking import Actor, update_booking
from core.tests.factories import make_booking
from personal.tests.helpers import PersonalTestCase, hidden_value, messages_of


class CancelPageTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.url = reverse("personal:cancel")

    def test_page_de_confirmation(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Annuler mon rendez-vous</h1>", html=True)
        self.assertContains(response, "Léa Martin")
        self.assertContains(response, "Oui, annuler le rendez-vous")
        self.assertContains(response, "Conserver le rendez-vous")
        self.assertContains(response, "Cette action est définitive")
        self.assertContains(response, f'href="{reverse("personal:move")}?ref={self.booking.reference}"')
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertEqual(hidden_value(response, "reference"), self.booking.reference)
        self.assertEqual(hidden_value(response, "version"), "1")

    def test_pas_de_coordonnees_en_clair(self):
        html = self.client.get(self.url).content.decode()
        for secret in ("lea.martin", "example.fr", "0612345678"):
            self.assertNotIn(secret, html)
        self.assertIn("l***@ex***.fr", html)

    def test_le_get_n_annule_rien(self):
        before = Booking.objects.values().get(pk=self.booking.pk)
        self.client.get(self.url)
        self.client.get(self.url, {"motif": "empechement", "version": 1, "confirmer": "1"})
        self.assertEqual(Booking.objects.values().get(pk=self.booking.pk), before)
        self.assertFalse(BookingEvent.objects.filter(booking=self.booking, action="cancelled").exists())

    def test_sans_session(self):
        self.assertEqual(self.client_class().get(self.url).status_code, 403)

    def test_delai_depasse(self):
        self.settings_with(family_cutoff_hours=720)
        response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("délai" in text for text in messages_of(response)))

    def test_rendez_vous_deja_annule_renvoie_vers_la_page_d_etat(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        self.assertRedirects(self.client.get(self.url), reverse("personal:cancelled"))

    def test_rendez_vous_passe(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            starts_at=timeutils.now() - dt.timedelta(hours=2),
            ends_at=timeutils.now() - dt.timedelta(hours=1, minutes=30),
        )
        response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("passé" in text for text in messages_of(response)))


class CancelSubmitTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.url = reverse("personal:cancel")

    def test_annulation_reussie(self):
        response = self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:cancelled"))
        booking = self.booking_now()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(booking.cancelled_at)
        self.assertEqual(booking.version, 2)
        self.assertContains(response, "Votre rendez-vous est annulé")
        self.assertContains(response, 'href="%s"' % reverse("public:home"))
        self.assertContains(response, "Reprendre un rendez-vous")
        self.assertContains(response, "Léa Martin")
        self.assertEqual(response.content.decode().count("<h1"), 1)

    def test_historique_courriel_et_journal_de_securite(self):
        self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        event = BookingEvent.objects.get(booking=self.booking, action=BookingEvent.Action.CANCELLED)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.FAMILY)
        self.assertTrue(OutboundEmail.objects.filter(booking=self.booking, kind="family_cancelled").exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_cancel").exists())
        self.assertEqual(self.booking_now().cancellation_reason, "Annulé par la famille : Empêchement")
        self.assertEqual(event.changes["motif"], "Annulé par la famille : Empêchement")

    def test_le_creneau_est_libere(self):
        self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        slots = availability.free_slots(self.teacher, timeutils.to_local(self.start).date())
        self.assertIn("14:00", [slot.start_label for slot in slots])

    def test_double_annulation(self):
        """Le second envoi (double clic, deuxième onglet) ne provoque pas d'erreur et n'annule rien de plus."""
        self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        second = self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(second, reverse("personal:cancelled"))
        self.assertContains(second, "Votre rendez-vous est annulé")
        self.assertEqual(BookingEvent.objects.filter(booking=self.booking, action="cancelled").count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(booking=self.booking, kind="family_cancelled").count(), 1)
        self.assertEqual(self.booking_now().version, 2)

    def test_version_perimee(self):
        update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=Actor.system(),
            changes={"instrument": "Alto"},
            allow_contacts=False,
        )
        response = self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("modifié entre-temps" in text for text in messages_of(response)))
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_delai_depasse(self):
        self.settings_with(family_cutoff_hours=720)
        response = self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)
        self.assertTrue(any("délai" in text for text in messages_of(response)))

    def test_delai_depasse_entre_l_affichage_et_la_confirmation(self):
        page = self.client.get(self.url)
        version = hidden_value(page, "version")
        self.settings_with(family_cutoff_hours=720)
        response = self.client.post(self.url, {"motif": "empechement", "version": version, "reference": self.booking.reference}, follow=True)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)
        self.assertRedirects(response, reverse("personal:home"))

    def test_donnees_invalides(self):
        for data in ({"reference": self.booking.reference}, {"version": "abc", "reference": self.booking.reference}, {"version": "0", "reference": self.booking.reference},
                     {"version": "-1", "reference": self.booking.reference}):
            response = self.client.post(self.url, data, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED, data)
            self.assertTrue(messages_of(response))

    def test_ne_peut_annuler_que_son_propre_rendez_vous(self):
        other = make_booking(
            self.teacher, self.start.replace(hour=16), email="autre@example.fr", student_last_name="Autre"
        )
        self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference, "booking_id": other.pk, "booking": other.pk, "id": other.pk})
        other.refresh_from_db()
        self.assertEqual(other.status, Booking.Status.CONFIRMED)
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)

    def test_sans_session(self):
        response = self.client_class().post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_limitation_du_nombre_de_modifications(self):
        from personal.views import CHANGE_LIMIT

        for _ in range(CHANGE_LIMIT):
            self.client.post(self.url, {"version": "abc", "reference": self.booking.reference})
        response = self.client.post(self.url, {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)


class CancelledPageTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()

    def test_page_vide_tant_que_rien_n_est_annule(self):
        self.assertRedirects(self.client.get(reverse("personal:cancelled")), reverse("personal:home"))

    def test_page_stable_apres_rechargement(self):
        self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        for _ in range(2):
            response = self.client.get(reverse("personal:cancelled"))
            self.assertContains(response, "Votre rendez-vous est annulé")
            self.assertContains(response, "l***@ex***.fr")
            self.assertNotContains(response, "lea.martin")

    def test_sans_session(self):
        self.assertEqual(self.client_class().get(reverse("personal:cancelled")).status_code, 403)

    def test_page_d_accueil_apres_annulation(self):
        self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "Ce rendez-vous est annulé")
        self.assertContains(response, 'class="status-badge cancelled"')
        self.assertNotContains(response, reverse("personal:cancel"))


class CancelReasonTests(PersonalTestCase):
    """Motif obligatoire : une réponse de la liste ; avec « Autre », quelques mots écrits par la famille."""

    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.url = reverse("personal:cancel")

    def post(self, **data):
        return self.client.post(self.url, {"version": 1, "reference": self.booking.reference, **data})

    def test_la_page_propose_les_motifs(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn("<legend>Motif de l'annulation", html)
        for label in ("Maladie", "Empêchement", "Erreur de date ou d&#x27;horaire", "Rendez-vous plus nécessaire", "Autre"):
            self.assertIn(f"<span>{label}</span>", html)
        self.assertEqual(html.count('type="radio" '), 5)
        self.assertNotIn(" checked", html)
        self.assertIn('id="id_precision" name="precision" maxlength="150"', html)

    def test_sans_motif_rien_n_est_annule(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)
        self.assertFalse(BookingEvent.objects.filter(booking=self.booking, action="cancelled").exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=self.booking, kind="family_cancelled").exists())
        html = response.content.decode()
        self.assertIn("<title>Erreur : Annuler mon rendez-vous", html)
        self.assertIn('class="error-summary" role="alert"', html)
        self.assertIn('<a href="#motif-annulation">', html)
        self.assertIn("Choisissez le motif de l&#x27;annulation.", html)
        self.assertEqual(hidden_value(response, "version"), "1")

    def test_motif_inconnu_refuse(self):
        response = self.post(motif="vacances")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Choisissez le motif de l&#x27;annulation.", response.content.decode())
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_motifs_modifies_dans_les_textes_du_site(self):
        """Réglages → Textes du site, « Motifs d'annulation proposés » (version 0.7.0-rc5) ; « Autre » reste en dernier."""
        SiteText.objects.create(key="annulation.motifs", text="Grève des transports\nEmpêchement")
        html = self.client.get(self.url).content.decode()
        self.assertIn("<span>Grève des transports</span>", html)
        self.assertIn('value="greve-des-transports"', html)
        self.assertNotIn("<span>Maladie</span>", html)
        self.assertNotIn("Pour une maladie", html)  # l'aide ne parle plus d'un motif qui n'est pas proposé
        self.assertEqual(html.count('type="radio" '), 3)
        self.assertLess(html.index("<span>Empêchement</span>"), html.index("<span>Autre</span>"))
        self.post(motif="greve-des-transports")
        self.assertEqual(self.booking_now().cancellation_reason, "Annulé par la famille : Grève des transports")

    def test_motif_retire_entre_l_affichage_et_l_envoi(self):
        SiteText.objects.create(key="annulation.motifs", text="Empêchement")
        response = self.post(motif="maladie")
        self.assertIn("Choisissez le motif de l&#x27;annulation.", response.content.decode())
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_maladie_sans_autre_detail(self):
        """« Maladie » suffit : rien d'autre n'est demandé ni gardé, même si la famille avait écrit quelque chose."""
        self.post(motif="maladie", precision="grippe, 39 de fièvre")
        booking = self.booking_now()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertEqual(booking.cancellation_reason, "Annulé par la famille : Maladie")
        self.assertNotIn("grippe", str(BookingEvent.objects.get(booking=self.booking, action="cancelled").changes))
        self.assertNotIn("grippe", OutboundEmail.objects.get(booking=self.booking, kind="family_cancelled").body_text)

    def test_autre_sans_precision_refuse(self):
        response = self.post(motif="autre", precision="   ")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)
        html = response.content.decode()
        self.assertIn('<a href="#id_precision">', html)
        self.assertIn("Précisez le motif en quelques mots.", html)
        self.assertIn('aria-invalid="true"', html)
        # Le choix déjà fait reste coché.
        self.assertRegex(html, r'id="id_motif_4" name="motif" value="autre"[^>]*\bchecked\b')

    def test_autre_avec_precision(self):
        response = self.post(motif="autre", precision="  Déménagement  ")
        self.assertRedirects(response, reverse("personal:cancelled"), fetch_redirect_response=False)
        self.assertEqual(self.booking_now().cancellation_reason, "Annulé par la famille : Déménagement")
        mail = OutboundEmail.objects.get(booking=self.booking, kind="family_cancelled")
        self.assertIn("Motif : Annulé par la famille : Déménagement", mail.body_text)

    def test_precision_trop_longue_ou_sur_plusieurs_lignes(self):
        for precision in ("x" * 151, "ligne 1\nligne 2"):
            with self.subTest(precision=precision[:12]):
                response = self.post(motif="autre", precision=precision)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_version_perimee_et_motif_manquant(self):
        """Rendez-vous modifié depuis l'affichage : le message « modifié entre-temps », pas la page à revalider."""
        update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=Actor.system(),
            changes={"instrument": "Alto"},
            allow_contacts=False,
        )
        response = self.client.post(self.url, {"version": 1, "reference": self.booking.reference}, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("modifié entre-temps" in text for text in messages_of(response)))
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_motif_dans_l_e_mail_au_professeur(self):
        self.teacher.notify_each_event = True
        self.teacher.save(update_fields=["notify_each_event"])
        self.post(motif="erreur-de-date-ou-dhoraire")  # libellé simplifié du motif (core.site_texts.reason_value)
        mail = OutboundEmail.objects.get(
            booking=self.booking, kind="teacher_event", dedupe_key__startswith="teacher:cancelled:"
        )
        self.assertIn("Motif de l'annulation : Annulé par la famille : Erreur de date ou d'horaire", mail.body_text)
