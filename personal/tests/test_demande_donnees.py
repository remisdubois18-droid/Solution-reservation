"""Demande d'une famille sur ses données personnelles, depuis son lien personnel (EF-25).

Page « Mes données personnelles » (personal/views_privacy.py) : copie, correction ou effacement, précisions
facultatives. La demande est enregistrée une seule fois par fiche (même adresse e-mail), prévient par e-mail les
administrateurs qui ont toutes les coordonnées (sans nom ni coordonnée de la famille) et apparaît dans la rubrique
« Demandes des familles ». Traitée, elle perd ses précisions ; elle disparaît quand les rendez-vous sont
anonymisés. Voir aussi administration/tests/test_rgpd_demandes.py (côté administration).
"""

import datetime as dt

from django.test import Client
from django.urls import reverse

from core import timeutils
from core.models import Booking, FamilyRequest, OutboundEmail, Profile, SecurityEvent, StaffUser
from core.services import family_requests
from core.tests.factories import make_booking, make_user
from notifications import services
from personal.tests.helpers import PersonalTestCase, messages_of

Role = StaffUser.Role
Kind = FamilyRequest.Kind
PAGE = reverse("personal:privacy_request")


class DemandeTestCase(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.login_as_family()

    def page(self, ref=None):
        return self.client.get(PAGE, {"ref": ref or self.booking.reference})

    def send(self, kind=Kind.ACCESS, message="", reference=None, client=None):
        data = {"demande": kind, "precisions": message, "reference": reference or self.booking.reference}
        return (client or self.client).post(PAGE, data)


class PageTests(DemandeTestCase):
    def test_bouton_sur_mon_rendez_vous(self):
        response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "Vos données personnelles")
        self.assertContains(response, f'href="{PAGE}?ref={self.booking.reference}"')
        self.assertContains(response, "Demander mes données ou leur effacement")

    def test_le_bouton_reste_sur_un_rendez_vous_annule(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        self.assertContains(self.client.get(reverse("personal:home")), "Demander mes données ou leur effacement")

    def test_page_de_demande(self):
        response = self.page()
        self.assertEqual(response.status_code, 200)
        for text in (
            "Mes données personnelles",
            "Recevoir une copie de mes données",
            "Faire corriger une information",
            "Faire effacer mes données",
            "effacées automatiquement 12&nbsp;mois après chaque rendez-vous",
            "dans un délai d'un mois au plus",
            "Envoyer ma demande",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)
        # Effacement : le rendez-vous à venir sera annulé, la page le dit avant l'envoi.
        self.assertContains(response, "Vos 1 rendez-vous à venir seront annulés")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertIn("no-store", response["Cache-Control"])

    def test_sans_lien_ouvert(self):
        response = Client().get(PAGE)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Client().post(PAGE, {"demande": Kind.ACCESS}).status_code, 403)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_lien_d_un_autre_rendez_vous(self):
        other = make_booking(self.teacher, self.start + dt.timedelta(hours=1), email="autre@example.fr")
        response = self.send(reference=other.reference)
        self.assertEqual(response.status_code, 409)
        self.assertFalse(FamilyRequest.objects.exists())


class EnvoiTests(DemandeTestCase):
    def test_demande_de_copie(self):
        response = self.send(Kind.ACCESS)
        self.assertRedirects(response, f"{PAGE}?ref={self.booking.reference}", fetch_redirect_response=False)
        request = FamilyRequest.objects.get()
        self.assertEqual((request.booking, request.kind, request.message), (self.booking, Kind.ACCESS, ""))
        self.assertIsNone(request.handled_at)
        answer_by = timeutils.format_day(family_requests.answer_by(request.created_at))
        self.assertContains(
            self.client.get(response.url),
            "Votre demande est envoyée au conservatoire. Il vous répondra par e-mail, à l&#x27;adresse de vos "
            f"réservations, au plus tard le {answer_by}.",
        )
        event = SecurityEvent.objects.get(kind="personal_privacy_request")
        self.assertEqual(event.detail, {"booking": self.booking.pk, "request_kind": "access"})
        self.assertIsNone(event.user)

    def test_la_page_montre_la_demande_envoyee(self):
        self.send(Kind.ERASURE)
        response = self.page()
        self.assertContains(response, "Vos demandes")
        self.assertContains(response, "<strong>Faire effacer mes données</strong>, envoyée le", html=False)
        self.assertContains(response, "En cours")
        FamilyRequest.objects.update(handled_at=timeutils.now())
        self.assertContains(self.page(), "Traitée le")

    def test_correction_avec_precisions(self):
        self.send(Kind.RECTIFICATION, "  Le prénom est Léah.\r\n\x07 Merci  ")
        request = FamilyRequest.objects.get()
        self.assertEqual(request.message, "Le prénom est Léah.\nMerci")

    def test_correction_sans_precisions_refusee(self):
        response = self.send(Kind.RECTIFICATION, "   ")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "information à corriger.", status_code=400)
        self.assertContains(response, 'href="#id_precisions"', status_code=400)
        self.assertContains(response, "Erreur&nbsp;: Mes données personnelles", status_code=400)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_choix_obligatoire_et_valeurs_inconnues(self):
        for kind in ("", "suppression-totale"):
            with self.subTest(kind=kind):
                response = self.send(kind)
                self.assertContains(response, "Choisissez votre demande.", status_code=400)
                self.assertContains(response, 'href="#choix-demande"', status_code=400)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_precisions_trop_longues(self):
        response = self.send(Kind.ACCESS, "x" * (FamilyRequest.MESSAGE_MAX_LENGTH + 1))
        self.assertContains(response, "1000 caractères au plus", status_code=400)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_une_seule_demande_en_attente_par_type(self):
        self.send(Kind.ACCESS, "Merci")
        response = self.send(Kind.ACCESS, "Je relance")
        self.assertEqual(FamilyRequest.objects.count(), 1)
        self.assertEqual(FamilyRequest.objects.get().message, "Merci")
        self.assertTrue(any("Vous avez déjà envoyé cette demande" in text for text in messages_of(response)))
        self.assertEqual(SecurityEvent.objects.filter(kind="personal_privacy_request").count(), 1)
        # Un autre type de demande, ou la même après son traitement, est enregistré.
        self.send(Kind.ERASURE)
        FamilyRequest.objects.filter(kind=Kind.ACCESS).update(handled_at=timeutils.now())
        self.send(Kind.ACCESS)
        self.assertEqual(FamilyRequest.objects.count(), 3)

    def test_frere_ou_soeur_meme_fiche(self):
        # Le lien d'un autre enfant de la même adresse : même fiche, la demande en attente n'est pas doublée.
        self.send(Kind.ERASURE)
        sibling = make_booking(
            self.teacher, self.start + dt.timedelta(hours=1), student_first_name="Tom", email="lea.martin@example.fr"
        )
        from core.services import tokens

        client = Client()
        client.get(reverse("personal:open", kwargs={"token": tokens.issue_link(sibling)}))
        response = self.send(Kind.ERASURE, reference=sibling.reference, client=client)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FamilyRequest.objects.count(), 1)
        page = client.get(PAGE, {"ref": sibling.reference})
        self.assertContains(page, "Faire effacer mes données</strong>, envoyée le")
        self.assertContains(page, "les 2 rendez-vous pris avec la même adresse e-mail")

    def test_jeton_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        client.get(reverse("personal:open", kwargs={"token": self.token}))
        response = self.send(Kind.ACCESS, client=client)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_limite_d_envois_par_lien(self):
        for _ in range(5):
            self.send(Kind.RECTIFICATION, "")  # refusé (400), mais compté
        response = self.send(Kind.ACCESS)
        self.assertEqual(response.status_code, 429)
        self.assertFalse(FamilyRequest.objects.exists())


class AvertissementDesAdministrateursTests(DemandeTestCase):
    def test_e_mail_aux_seuls_administrateurs_habilites(self):
        make_user(Role.ADMIN, contacts="own")
        make_user(Role.MANAGER, contacts="all")
        make_user(Role.ADMIN, contacts="all", is_active=False)
        second = make_user(Role.ADMIN, contacts="all")
        self.send(Kind.ERASURE, "Le nom de Léa Martin, merci")
        emails = OutboundEmail.objects.filter(kind=family_requests.STAFF_KIND).order_by("to_address")
        self.assertEqual(sorted(emails.values_list("to_address", flat=True)), sorted([self.admin.email, second.email]))
        email = emails.first()
        self.assertIsNone(email.booking)
        self.assertEqual(email.subject, "Demande d'une famille sur ses données personnelles")
        self.assertIn("Effacement de ses données.", email.body_text)
        self.assertIn("/gestion/administration/donnees-personnelles", email.body_text)
        self.assertIn("au plus tard le", email.body_text)
        # Ni nom, ni coordonnée, ni précisions de la famille.
        for secret in ("Léa", "Martin", "lea.martin", "0612345678", "Le nom de", self.booking.reference):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, email.body_text)
                self.assertNotIn(secret, email.subject)

    def test_le_dpo_est_prevenu(self):
        """Audit RGP-10 : même règle que l'accès à la page (« Données personnelles » en Modification et toutes les
        coordonnées). Le profil DPO, qui n'est pas un profil d'administration, n'était jamais prévenu."""
        dpo_profile = Profile.objects.get(code="dpo")
        dpo = make_user(Role.READER, contacts="all")
        dpo.apply_profile(dpo_profile)
        dpo.save()
        # Profil qui a les données personnelles en Modification, mais pas toutes les coordonnées : pas prévenu.
        partial = Profile.objects.create(code="dpo-sans", name="DPO sans coordonnées", privacy_admin="write")
        without_contacts = make_user(Role.READER)
        without_contacts.apply_profile(partial)
        without_contacts.save()
        inactive = make_user(Role.READER, contacts="all", is_active=False)
        inactive.apply_profile(dpo_profile)
        inactive.save()
        self.send(Kind.ACCESS)
        emails = OutboundEmail.objects.filter(kind=family_requests.STAFF_KIND)
        self.assertEqual(sorted(emails.values_list("to_address", flat=True)), sorted([self.admin.email, dpo.email]))

    def test_pas_d_e_mail_pour_une_demande_deja_envoyee(self):
        self.send(Kind.ACCESS)
        self.send(Kind.ACCESS)
        self.assertEqual(OutboundEmail.objects.filter(kind=family_requests.STAFF_KIND).count(), 1)


class DateLimiteTests(PersonalTestCase):
    def test_un_mois_apres_la_demande(self):
        cases = {
            (2026, 1, 15): dt.date(2026, 2, 15),
            (2026, 1, 31): dt.date(2026, 2, 28),
            (2028, 1, 31): dt.date(2028, 2, 29),
            (2026, 12, 20): dt.date(2027, 1, 20),
            (2026, 3, 31): dt.date(2026, 4, 30),
        }
        for (year, month, day), expected in cases.items():
            with self.subTest(day=(year, month, day)):
                created = timeutils.aware(dt.date(year, month, day), dt.time(23, 30))
                self.assertEqual(family_requests.answer_by(created), expected)


class AnonymisationTests(DemandeTestCase):
    def test_effacement_a_la_demande(self):
        self.send(Kind.ERASURE, "Merci d'effacer")
        services.erase_personal_data(email="lea.martin@example.fr", cancel_future=True)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_purge_de_nuit(self):
        """Audit RGP-08 : la purge attend que la demande soit traitée, puis anonymise et la supprime."""
        self.send(Kind.RECTIFICATION, "Prénom : Léah")
        Booking.objects.filter(pk=self.booking.pk).update(
            starts_at=timeutils.now() - dt.timedelta(days=500), ends_at=timeutils.now() - dt.timedelta(days=500)
        )
        services.purge_old_data()
        self.assertIsNone(Booking.objects.get(pk=self.booking.pk).anonymized_at)
        self.assertTrue(FamilyRequest.objects.exists())
        family_requests.mark_handled(FamilyRequest.objects.all(), self.admin)
        services.purge_old_data()
        self.assertTrue(Booking.objects.get(pk=self.booking.pk).anonymized_at)
        self.assertFalse(FamilyRequest.objects.exists())

    def test_rendez_vous_anonymise_lien_refuse(self):
        Booking.objects.filter(pk=self.booking.pk).update(anonymized_at=timeutils.now())
        self.assertEqual(self.page().status_code, 404)
        # Le lien a été retiré de la session : un envoi n'a plus de lien ouvert.
        self.assertEqual(self.send(Kind.ACCESS).status_code, 403)
        self.assertFalse(FamilyRequest.objects.exists())
