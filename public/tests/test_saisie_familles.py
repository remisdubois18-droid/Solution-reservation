"""Saisie des familles : noms sans lien ni coordonnées, adresse mal tapée, téléphone, correction de l'adresse.

Audit : securite-applicative#4 (texte d'hameçonnage recopié dans les e-mails), ux-familles#2 (adresse mal tapée
acceptée, impossible à corriger, « réservé par une autre personne »), qualite-code-performance#6 (téléphone accepté
côté familles puis refusé à l'agent).
"""

from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ValidationError
from django.test import Client, SimpleTestCase

from core import timeutils
from core.models import BlockedEmail, Booking, BookingEvent, OutboundEmail, PersonalLink
from core.services import confirmation, tokens
from core.services.booking import (
    ConfirmationOverdue,
    EmailAlreadyVerified,
    correct_family_email,
    family_email_verified,
)
from core.validators import check_no_contact_details, check_person_name, clean_phone, one_line, suggest_email
from public.forms import BookingForm
from staff.forms import StudentForm

from .helpers import PublicTestCase, field_values, hidden_fields

# Noms réels plausibles : accents, apostrophes, tirets, noms composés longs, prénoms étrangers, autres alphabets.
REAL_NAMES = [
    "Dupont",
    "N'Diaye",
    "O’Connor",
    "Lefèvre-Martin",
    "de La Fontaine",
    "Zoë",
    "Chloé-Anaïs",
    "Jean-Baptiste",
    "J.-P.",
    "Ste. Marie",
    "María de los Ángeles Fernández-García y Rodríguez de la Santísima Trinidad",
    "Nguyễn Thị Minh Khai",
    "Łukasz",
    "Søren Ødegaard",
    "Müller",
    "Ἀλέξανδρος",
    "Мария",
    "محمد",
    "王小明",
    "Kateřina Dvořáková",
    "Ramon Llull i Paral·lel",
    "Dupont (Martin)",
    "Ana Luísa d’Ávila",
    "ジョン・スミス",
    "ג׳ורג׳",
    # Antiliant (U+200C) et liant (U+200D) entre deux lettres : prénoms persans et indiens.
    # Nom double avec une barre oblique, accepté par la version 0.3.4 : entre deux lettres, espaces permises.
    "Dupont/Martin",
    "Dupont / Martin",
    "Nguyễn/Trần",
    "Léa / Lucas",
    "مهر\u200cانگیز",
    "نسرین\u200cدخت",
    "लक्\u200dष्मी",
    "ශ්\u200dරියානි",
]
# Antiliant ou liant ailleurs qu'entre deux lettres : caractère invisible refusé.
MISPLACED_JOINERS = ["\u200cDupont", "Dupont\u200d", "Jean \u200cPierre", "Léa\u200c2", "👨\u200d👩", "a\u200c\u200db"]
# Textes qui n'ont rien d'un nom : liens, adresses, numéros.
PHISHING = [
    "votre dossier est bloqué. Régularisez sous 24 h : https://paiement.example/regler",
    "https://paiement.example",
    "www.conservatoire-paiement.fr",
    "paiement.fr",
    "Appelez le 06 12 34 56 78",
    "contact@paiement.example",
    "Dupont 2",
    # Barre oblique ailleurs qu'entre deux lettres, ou dans un lien.
    "/Dupont",
    "Dupont/",
    "Dupont//Martin",
    "Dupont/ /Martin",
    "Dupont/2",
    "J./Martin",
    "paiement.fr/regler",
    "paiement/regler.com",
    "https://paiement",
]


class NameRuleTests(SimpleTestCase):
    def test_noms_reels_acceptes(self):
        for name in REAL_NAMES:
            with self.subTest(name=name):
                self.assertEqual(check_person_name(name), name)

    def test_liens_adresses_et_numeros_refuses(self):
        for text in PHISHING:
            with self.subTest(text=text):
                with self.assertRaises(ValidationError):
                    check_person_name(text)

    def test_antiliant_et_liant_entre_deux_lettres(self):
        """Le champ d'une ligne et la règle des noms acceptent U+200C et U+200D entre deux lettres, nulle part
        ailleurs ; un antiliant glissé dans un nom de site ne le cache pas."""
        for name in REAL_NAMES:
            with self.subTest(name=name):
                self.assertEqual(one_line(name), name)
        for text in MISPLACED_JOINERS:
            with self.subTest(text=text):
                with self.assertRaises(ValidationError):
                    check_person_name(one_line(text))
        for text in ("exemple.f\u200cr", "Léa paiement.f\u200dr"):
            with self.subTest(text=text):
                with self.assertRaises(ValidationError):
                    check_person_name(one_line(text))
        with self.assertRaises(ValidationError):
            check_no_contact_details(one_line("Piano site.c\u200com"))

    def test_instrument_et_classe_libres(self):
        for text in ("Piano", "Violon alto", "Saxophone (alto)", "Batterie/percussions", "2C1", "Cycle 2 - 1re année",
                     "Formation musicale 1er cycle", "Trompette en si♭", "Classe de M. Dupont",
                     # Années scolaires et abréviations collées au mot suivant : ni téléphone ni site.
                     "FM 1C3 (2025-2026)", "Classe 2024/2025 3e cycle", "Classe 2025-26 groupe 3", "Fl.traversière",
                     "Prof.Durand", "CM1.CM2", "Groupe A.B", "Chant lyr./jazz", "Orch. à cordes", "Guitare élec.",
                     # Année scolaire séparée par une espace (deux années qui se suivent).
                     "Classe 2025 2026 6e", "Saison 2025 26 groupe 3"):
            with self.subTest(text=text):
                self.assertEqual(check_no_contact_details(text), text)
        for text in ("https://x.example", "www.site.fr", "voir site.com/page", "a@b.fr", "06 12 34 56 78",
                     "+33 6 12 34 56 78", "0612345678", "bit.ly/xyz", "exemple.FR", "paiement.example/regler",
                     "Saison 2025/2026 0612345678", "Classe 2025 2026 0612345678", "Appelez 06 1980 2010",
                     "06 2025 2027 12"):
            with self.subTest(text=text):
                with self.assertRaises(ValidationError):
                    check_no_contact_details(text)


class PhoneRuleTests(SimpleTestCase):
    def test_une_seule_regle_pour_les_familles_et_les_agents(self):
        for phone, expected in (
            ("06 12 34 56 78", "06 12 34 56 78"),
            ("+33 6 12 34 56 78", "+33 6 12 34 56 78"),
            ("-06 12 34 56 78", "06 12 34 56 78"),
            ("04.70.00.00.00", "04.70.00.00.00"),
            ("(0)6 12 34 56 78", "(0)6 12 34 56 78"),
            ("", ""),
        ):
            with self.subTest(phone=phone):
                self.assertEqual(clean_phone(phone), expected)
        for phone in ("abc", "12", "=1+1", "@06 12 34 56 78", "06 12 34 56 78 90 12 34 56"):
            with self.subTest(phone=phone):
                with self.assertRaises(ValidationError):
                    clean_phone(phone)


class EmailTypoTests(SimpleTestCase):
    def test_fautes_courantes(self):
        for typed, expected in (
            ("parent@gmial.con", "parent@gmail.com"),
            ("parent@gmial.com", "parent@gmail.com"),
            ("parent@gmail.con", "parent@gmail.com"),
            ("parent@gmail.fr", "parent@gmail.com"),
            ("parent@hotmial.fr", "parent@hotmail.fr"),
            ("parent@hotmail.fe", "parent@hotmail.fr"),
            ("parent@yahoo.fe", "parent@yahoo.fr"),
            ("parent@orang.fr", "parent@orange.fr"),
            ("parent@wanadoo.fe", "parent@wanadoo.fr"),
            ("parent@outlok.fr", "parent@outlook.fr"),
            ("Jean.Dupont@monfai.con", "Jean.Dupont@monfai.com"),
        ):
            with self.subTest(typed=typed):
                self.assertEqual(suggest_email(typed), expected)

    def test_adresses_valables_jamais_signalees(self):
        for address in ("parent@gmail.com", "parent@hotmail.fr", "parent@hotmail.com", "parent@live.fr",
                        "parent@free.fr", "parent@sfr.fr", "parent@laposte.net", "parent@laposte.fr",
                        "parent@orange.fr", "parent@ac-clermont.fr", "agent@montlucon.fr", "x@exemple.cm",
                        "x@exemple.om", "lea.martin+conservatoire@gmail.com", "parent@icloud.com"):
            with self.subTest(address=address):
                self.assertIsNone(suggest_email(address))


class FamilyFormTests(PublicTestCase):
    def test_le_texte_d_hameconnage_est_refuse_et_rien_n_est_envoye(self):
        response = self.post_booking(
            email="victime@exemple.fr",
            student_first_name="IMPORTANT",
            student_last_name="votre dossier est bloqué. Régularisez sous 24 h : https://paiement.example/regler",
        )
        self.assertEqual(response.status_code, 200)
        self.assertShows(response, "Saisissez seulement le nom de l'élève")
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_lien_dans_l_instrument_libre_refuse(self):
        response = self.post_booking(instrument="Piano, réglez sur www.paiement.fr")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Booking.objects.count(), 0)

    def test_noms_reels_reserves(self):
        for start, name in zip(((14, 0), (14, 30), (15, 0)), ("N'Diaye-Lefèvre", "Nguyễn Thị Minh Khai", "王小明"),
                               strict=True):
            with self.subTest(name=name):
                response = self.post_booking(self.slot(*start), student_last_name=name, student_first_name="Zoë")
                self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 3)

    def test_nom_double_avec_une_barre_oblique_reserve(self):
        """« Dupont/Martin » était accepté par la version 0.3.4 : la règle des noms ne le refuse plus."""
        response = self.post_booking(self.slot(14, 0), student_last_name="Dupont/Martin", student_first_name="Zoë")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.get().student_last_name, "Dupont/Martin")

    def test_la_liste_de_l_administrateur_n_est_pas_soumise_a_la_regle_libre(self):
        self.use_lists(instruments=("Piano", "Cor 3 pistons"), classes=("2C1",))
        response = self.post_booking(instrument="Cor 3 pistons", class_name="2C1")
        self.assertEqual(response.status_code, 302)

    def test_adresse_mal_tapee_signalee_puis_gardee_si_la_famille_le_confirme(self):
        response = self.post_booking(email="parent@gmial.con")
        self.assertEqual(response.status_code, 200)
        self.assertShows(response, "vouliez-vous écrire parent@gmail.com")
        self.assertShows(response, "Mon adresse e-mail est correcte, je la garde")
        self.assertEqual(Booking.objects.count(), 0)
        # La saisie est conservée.
        self.assertEqual(field_values(response)["student_last_name"], "Dupont")
        kept = self.post_booking(email="parent@gmial.con", email_confirmed="1")
        self.assertEqual(kept.status_code, 302)
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")

    def test_adresse_courante_sans_avertissement(self):
        self.assertEqual(self.post_booking(email="parent@gmail.com").status_code, 302)

    def test_telephone_avec_un_tiret_en_tete_accepte_et_nettoye(self):
        self.assertEqual(self.post_booking(phone="-06 12 34 56 78").status_code, 302)
        self.assertEqual(Booking.objects.get().phone, "06 12 34 56 78")

    def test_un_agent_peut_toujours_enregistrer_ce_qu_une_famille_a_saisi(self):
        """Toute valeur acceptée par le formulaire des familles passe le formulaire des agents."""
        values = {
            "student_last_name": "N'Diaye-Lefèvre", "student_first_name": "Zoë", "instrument": "Piano",
            "class_name": "2C1", "email": "parent@gmial.con", "phone": "-06 12 34 56 78",
        }
        family = BookingForm({**values, "email_confirmed": "1"})
        self.assertTrue(family.is_valid(), family.errors)
        staff = StudentForm(values)
        self.assertTrue(staff.is_valid(), staff.errors)
        # Même un ancien numéro enregistré avec un tiret en tête ne bloque plus l'agent.
        self.assertEqual(staff.cleaned_data["phone"], "06 12 34 56 78")


class SlotYoursTests(PublicTestCase):
    def test_reserver_de_nouveau_son_propre_creneau_n_accuse_personne(self):
        self.assertEqual(self.post_booking(email="parent@gmial.con", email_confirmed="1").status_code, 302)
        again = self.post_booking(email="parent@gmail.com")
        self.assertShows(again, "Vous avez déjà réservé ce créneau")
        self.assertNotShows(again, "par une autre personne")
        self.assertIn('href="/merci/"', again.content.decode())

    def test_un_autre_navigateur_voit_le_message_habituel(self):
        self.assertEqual(self.post_booking().status_code, 302)
        other = self.post_booking(client=Client())
        self.assertShows(other, "Ce créneau n'est plus disponible")
        self.assertNotShows(other, "Vous avez déjà réservé")


class EmailCorrectionMixin:
    def book(self, **overrides):
        response = self.post_booking(email="parent@gmial.con", email_confirmed="1", **overrides)
        self.assertEqual(response.status_code, 302)
        return Booking.objects.get(), response

    def page(self, response, client=None):
        return (client or self.client).get(response["Location"])

    def correct(self, page, email, client=None, **extra):
        fields = hidden_fields(page)
        data = {"email": email, "version": fields["version"], **extra}
        if self.base:
            data["r"] = fields["r"]
        return (client or self.client).post(self.url("/merci/corriger-adresse/"), data)


class EmailCorrectionTests(EmailCorrectionMixin, PublicTestCase):
    def test_la_page_merci_propose_de_corriger_l_adresse(self):
        _, response = self.book()
        page = self.page(response)
        self.assertShows(page, "Ce n'est pas la bonne adresse")
        self.assertShows(page, "Corriger l'adresse et renvoyer l'e-mail")

    def test_correction_complete(self):
        booking, response = self.book()
        old_link = PersonalLink.objects.get(booking=booking, revoked_at__isnull=True)
        answer = self.correct(self.page(response), "parent@gmail.com")
        self.assertEqual(answer.status_code, 302)
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["adresse"], ["corrigee"])
        booking.refresh_from_db()
        self.assertEqual(booking.email, "parent@gmail.com")
        # L'ancien lien ne fonctionne plus ; un nouveau part à la bonne adresse.
        old_link.refresh_from_db()
        self.assertIsNotNone(old_link.revoked_at)
        self.assertTrue(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).exists())
        new_mail = OutboundEmail.objects.get(kind="family_confirmation", to_address="parent@gmail.com")
        self.assertIn(tokens.link_url(tokens.current_token(booking)), new_mail.body_text)
        # La confirmation pas encore partie vers l'ancienne adresse est retirée ; un court avis la remplace.
        old_confirmation = OutboundEmail.objects.get(kind="family_confirmation", to_address="parent@gmial.con")
        self.assertEqual(old_confirmation.status, OutboundEmail.Status.CANCELLED)
        notice = OutboundEmail.objects.get(kind="family_email_changed", to_address="parent@gmial.con")
        self.assertIn("p***@gmail.com", notice.body_text)
        self.assertNotIn("Dupont", notice.body_text)
        self.assertNotIn("Camille", notice.body_text)
        # La page l'annonce et montre la nouvelle adresse.
        shown = self.client.get(answer["Location"])
        self.assertShows(shown, "L'adresse a été corrigée")
        self.assertShows(shown, "parent@gmail.com")
        self.assertTrue(BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.UPDATED).exists())

    def test_adresse_invalide_reaffichee_avec_l_erreur(self):
        _, response = self.book()
        answer = self.correct(self.page(response), "pas-une-adresse")
        self.assertEqual(answer.status_code, 400)
        self.assertShows(answer, "Saisissez une adresse e-mail valide", status_code=400)
        self.assertIn('value="pas-une-adresse"', answer.content.decode())
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")

    def test_nouvelle_faute_de_frappe_signalee(self):
        _, response = self.book()
        answer = self.correct(self.page(response), "parent@hotmial.fr")
        self.assertShows(answer, "vouliez-vous écrire parent@hotmail.fr", status_code=400)
        kept = self.correct(self.page(response), "parent@hotmial.fr", email_confirmed="1")
        self.assertEqual(kept.status_code, 302)
        self.assertEqual(Booking.objects.get().email, "parent@hotmial.fr")

    def test_deux_corrections_au_plus(self):
        _, response = self.book()
        for address in ("parent@gmail.com", "parent2@gmail.com"):
            self.assertIn("corrigee", self.correct(self.page(response), address)["Location"])
        third = self.correct(self.page(response), "parent3@gmail.com")
        self.assertEqual(parse_qs(urlsplit(third["Location"]).query)["adresse"], ["limite"])
        self.assertEqual(Booking.objects.get().email, "parent2@gmail.com")
        self.assertShows(self.client.get(third["Location"]), "Vous ne pouvez plus corriger l'adresse en ligne")

    def test_adresse_bloquee_refusee_sans_le_dire(self):
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value="bloque@gmail.com")
        _, response = self.book()
        answer = self.correct(self.page(response), "bloque@gmail.com")
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["adresse"], ["impossible"])
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")

    def test_page_affichee_avant_une_modification_par_un_agent(self):
        booking, response = self.book()
        page = self.page(response)
        Booking.objects.filter(pk=booking.pk).update(version=booking.version + 1)
        answer = self.correct(page, "parent@gmail.com")
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["adresse"], ["conflit"])

    def test_un_inconnu_ne_peut_rien_corriger(self):
        booking, response = self.book()
        page = self.page(response)
        stranger = Client()
        data = {"email": "pirate@gmail.com", "version": booking.version}
        if self.base:
            data["r"] = "jeton-invente"
        answer = stranger.post(self.url("/merci/corriger-adresse/"), data)
        # Aucune réservation dans sa session : retour à l'accueil, rien n'est modifié.
        self.assertRedirects(answer, self.url("/"), fetch_redirect_response=False)
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")
        self.assertShows(page, "Ce n'est pas la bonne adresse")
        # Contrôle CSRF : un autre site ne peut pas envoyer ce formulaire à la place de la famille.
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.cookies = self.client.cookies
        refused = csrf_client.post(self.url("/merci/corriger-adresse/"), data)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")

    def test_page_trop_ancienne(self):
        from unittest import mock

        _, response = self.book()
        page = self.page(response)
        later = timeutils.now().timestamp() + 31 * 60
        with mock.patch("django.core.signing.time.time", return_value=later):
            answer = self.correct(page, "parent@gmail.com")
        self.assertShows(answer, "Cette page n'est plus disponible")
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")


class EmbedEmailCorrectionTests(EmailCorrectionTests):
    base = "/integre"

    def test_un_inconnu_ne_peut_rien_corriger(self):
        booking, _ = self.book()
        answer = Client().post("/integre/merci/corriger-adresse/", {"email": "pirate@gmail.com", "version": 1,
                                                                     "r": "jeton-invente"})
        self.assertEqual(answer.status_code, 302)
        cross = Client().post(
            "/integre/merci/corriger-adresse/",
            {"email": "pirate@gmail.com", "version": 1, "r": "x"},
            HTTP_ORIGIN="https://pirate.example",
        )
        self.assertEqual(cross.status_code, 403)
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")

    def test_page_trop_ancienne(self):
        from unittest import mock

        _, response = self.book()
        page = self.page(response)
        later = timeutils.now().timestamp() + 11 * 60
        with mock.patch("django.core.signing.time.time", return_value=later):
            answer = self.correct(page, "parent@gmail.com")
        self.assertShows(answer, "Cette page n'est plus disponible")
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")


class PendingEmailCorrectionTests(EmailCorrectionMixin, PublicTestCase):
    """Confirmation par e-mail activée : la correction part de « Vérifiez votre boîte e-mail »."""

    def setUp(self):
        super().setUp()
        self.site.require_email_confirmation = True
        self.site.save()

    def test_correction_depuis_verifiez_votre_boite(self):
        booking, response = self.book()
        page = self.page(response)
        self.assertShows(page, "Vérifiez votre boîte e-mail")
        self.assertShows(page, "Ce n'est pas la bonne adresse")
        answer = self.correct(page, "parent@gmail.com")
        self.assertIn("corrigee", answer["Location"])
        booking.refresh_from_db()
        self.assertEqual((booking.email, booking.status), ("parent@gmail.com", Booking.Status.PENDING))
        self.assertTrue(
            OutboundEmail.objects.filter(kind="family_confirm_request", to_address="parent@gmail.com").exists()
        )
        self.assertFalse(
            OutboundEmail.objects.filter(
                kind="family_confirm_request", to_address="parent@gmial.con", status=OutboundEmail.Status.PENDING
            ).exists()
        )

    def test_echeance_d_origine_gardee_apres_correction(self):
        """Une correction ne redonne pas le délai entier : le créneau ne reste pas bloqué trois fois plus longtemps."""
        self.site.confirmation_minutes = 1440
        self.site.save()
        booking, response = self.book()
        deadline = booking.confirm_by
        self.assertIn("corrigee", self.correct(self.page(response), "parent@gmail.com")["Location"])
        booking.refresh_from_db()
        self.assertEqual(booking.confirm_by, deadline)
        # Échéance trop proche pour lire le nouvel e-mail : un délai court, jamais le délai entier.
        Booking.objects.filter(pk=booking.pk).update(confirm_by=timeutils.now() + timedelta(minutes=5))
        self.assertIn("corrigee", self.correct(self.page(response), "parent2@gmail.com")["Location"])
        booking.refresh_from_db()
        remaining = booking.confirm_by - timeutils.now()
        self.assertGreater(remaining, timedelta(minutes=25))
        self.assertLessEqual(remaining, timedelta(minutes=30))

    def test_echeance_passee_correction_refusee(self):
        """Échéance de confirmation passée, minuteur pas encore passé : la correction ne prolonge pas l'échéance. La
        réservation est annulée tout de suite et la page dit « Le délai de confirmation est dépassé »."""
        booking, response = self.book()
        page = self.page(response)
        deadline = timeutils.now() - timedelta(minutes=1)
        Booking.objects.filter(pk=booking.pk).update(confirm_by=deadline)
        mails = OutboundEmail.objects.count()
        answer = self.correct(page, "parent@gmail.com")
        self.assertEqual(answer.status_code, 302)
        self.assertNotIn("adresse=", answer["Location"])
        booking.refresh_from_db()
        self.assertEqual((booking.email, booking.confirm_by), ("parent@gmial.con", deadline))
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertEqual(OutboundEmail.objects.count(), mails)
        self.assertFalse(OutboundEmail.objects.filter(to_address="parent@gmail.com").exists())
        shown = self.client.get(answer["Location"])
        self.assertShows(shown, "Le délai de confirmation est dépassé")
        self.assertShows(shown, "Réserver de nouveau")

    def test_echeance_passee_pendant_la_saisie(self):
        """L'échéance passe entre le contrôle de la page et l'enregistrement : le service refuse sous le verrou."""
        from public import views_correction

        booking, response = self.book()
        page = self.page(response)
        deadline = timeutils.now() - timedelta(seconds=1)
        Booking.objects.filter(pk=booking.pk).update(confirm_by=deadline)
        mails = OutboundEmail.objects.count()
        before = mock.Mock(now=mock.Mock(return_value=deadline - timedelta(minutes=1)))
        with mock.patch.object(views_correction, "timeutils", before):
            answer = self.correct(page, "parent@gmail.com")
        self.assertNotIn("adresse=", answer["Location"])
        booking.refresh_from_db()
        self.assertEqual((booking.email, booking.confirm_by), ("parent@gmial.con", deadline))
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertEqual(OutboundEmail.objects.count(), mails)
        self.assertShows(self.client.get(answer["Location"]), "Le délai de confirmation est dépassé")

    def test_adresse_deja_verifiee_plus_corrigeable(self):
        """Relecture : une fois la réservation confirmée depuis le lien reçu, la page « merci » restée ouverte ne permet
        plus de basculer vers une adresse jamais vérifiée."""
        booking, response = self.book()
        stale = self.page(response)
        self.assertShows(stale, "Corriger l'adresse e-mail")
        # La famille confirme depuis son téléphone.
        _, outcome = confirmation.confirm(booking_id=booking.pk)
        self.assertEqual(outcome, confirmation.CONFIRMED)
        links = list(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True))
        mails = OutboundEmail.objects.count()
        shown = self.page(response)
        self.assertShows(shown, "Votre réservation est enregistrée")
        self.assertNotShows(shown, "Corriger l'adresse e-mail")
        self.assertNotIn("corriger-adresse", shown.content.decode())
        # Envoi depuis la page restée ouverte avant la confirmation : refusé, avec quoi faire.
        answer = self.correct(stale, "inconnu@exemple.org")
        self.assertEqual(parse_qs(urlsplit(answer["Location"]).query)["adresse"], ["verifiee"])
        refused = self.client.get(answer["Location"])
        self.assertShows(refused, "Cette adresse a déjà été vérifiée")
        self.assertShows(refused, "contactez le conservatoire")
        booking.refresh_from_db()
        self.assertEqual((booking.email, booking.status), ("parent@gmial.con", Booking.Status.CONFIRMED))
        self.assertEqual(OutboundEmail.objects.count(), mails)
        self.assertEqual(list(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True)), links)

    def test_page_plus_prolongee_une_fois_confirmee(self):
        """La page reste consultable jusqu'à l'échéance tant que la réservation attend, plus après sa confirmation."""
        self.site.confirmation_minutes = 1440
        self.site.save()
        booking, response = self.book()
        stale = self.page(response)
        later = timeutils.now().timestamp() + 31 * 60
        with mock.patch("django.core.signing.time.time", return_value=later):
            self.assertShows(self.page(response), "Vérifiez votre boîte e-mail")
        confirmation.confirm(booking_id=booking.pk)
        with mock.patch("django.core.signing.time.time", return_value=later):
            self.assertShows(self.page(response), "Cette page n'est plus disponible")
            answer = self.correct(stale, "inconnu@exemple.org")
        self.assertShows(answer, "Cette page n'est plus disponible")
        self.assertEqual(Booking.objects.get().email, "parent@gmial.con")


class EmbedPendingEmailCorrectionTests(PendingEmailCorrectionTests):
    """Mêmes règles dans la version intégrée (jeton signé de l'adresse, sans cookie)."""

    base = "/integre"


class FamilyEmailServiceTests(PublicTestCase):
    """Règles du service, quel que soit l'écran : une adresse prouvée ne se corrige pas en ligne."""

    def test_reservation_confirmee_par_la_famille_refusee(self):
        self.site.require_email_confirmation = True
        self.site.save()
        self.assertEqual(self.post_booking().status_code, 302)
        booking = Booking.objects.get()
        booking, _ = confirmation.confirm(booking_id=booking.pk)
        with self.assertRaises(EmailAlreadyVerified):
            correct_family_email(booking_id=booking.pk, expected_version=booking.version, new_email="x@gmail.com")
        self.assertTrue(family_email_verified(booking))

    def test_echeance_passee_refusee(self):
        self.site.require_email_confirmation = True
        self.site.save()
        self.assertEqual(self.post_booking().status_code, 302)
        booking = Booking.objects.get()
        email, deadline, mails = booking.email, booking.confirm_by, OutboundEmail.objects.count()
        with self.assertRaises(ConfirmationOverdue):
            correct_family_email(
                booking_id=booking.pk,
                expected_version=booking.version,
                new_email="x@gmail.com",
                now=deadline + timedelta(seconds=1),
            )
        booking.refresh_from_db()
        self.assertEqual((booking.email, booking.confirm_by, booking.status), (email, deadline, Booking.Status.PENDING))
        self.assertEqual(OutboundEmail.objects.count(), mails)

    def test_reservation_sans_confirmation_reste_corrigeable(self):
        self.assertEqual(self.post_booking().status_code, 302)
        booking = Booking.objects.get()
        self.assertFalse(family_email_verified(booking))
        booking, changed = correct_family_email(
            booking_id=booking.pk, expected_version=booking.version, new_email="x@gmail.com"
        )
        self.assertTrue(changed)
