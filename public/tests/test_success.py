"""Page de confirmation (« merci ») et confidentialité du parcours public (EF-07).

La page de confirmation ne retrouve la réservation que par la session (page autonome) ou par un
jeton signé et court (version intégrable) : jamais par la référence, que n'importe qui pourrait essayer.
"""

from django.test import Client

from core import timeutils
from core.models import Booking, SiteSettings
from core.services.booking import Actor, cancel_booking
from core.tests.factories import make_booking, make_teacher
from public import protection

from .helpers import PublicTestCase, day_of, monday_iso, student_data, valid_proof

# Données d'une AUTRE famille : elles ne doivent apparaître nulle part dans le parcours public.
OTHER = {
    "student_last_name": "Zéphyr",
    "student_first_name": "Zoé",
    "email": "zoe.zephyr@example.invalid",
    "phone": "0699887766",
    "instrument": "Basson",
    "class_name": "Cycle 3",
}
OTHER_SECRETS = ("Zéphyr", "Zoé", "zephyr", "0699887766", "Basson", "Cycle 3")


class SuccessPageTests(PublicTestCase):
    def book(self, client=None):
        response = self.post_booking(client=client)
        self.assertEqual(response.status_code, 302)
        return response

    def test_la_confirmation_est_retrouvee_par_la_session(self):
        self.book()
        response = self.client.get("/merci/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, Booking.objects.get().reference)
        self.assertContains(response, "Camille Dupont")

    def test_sans_session_redirige_vers_l_accueil(self):
        self.book()
        stranger = Client()
        response = stranger.get("/merci/")
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_la_reference_dans_l_adresse_ne_donne_aucun_acces(self):
        self.book()
        reference = Booking.objects.get().reference
        stranger = Client()
        pk = Booking.objects.get().pk
        for url in (f"/merci/?ref={reference}", f"/merci/?reference={reference}", f"/merci/?id={pk}",
                    f"/merci/?r={reference}"):
            with self.subTest(url=url):
                response = stranger.get(url)
                self.assertEqual(response.status_code, 302)
        self.assertEqual(stranger.get(f"/merci/{reference}/").status_code, 404)
        self.assertEqual(stranger.get(f"/merci/{Booking.objects.get().pk}/").status_code, 404)

    def test_un_jeton_de_la_version_integree_n_ouvre_pas_la_page_autonome(self):
        self.book()
        token = protection.new_success_token(Booking.objects.get().pk)
        self.assertEqual(Client().get(f"/merci/?r={token}").status_code, 302)

    def test_session_perimee(self):
        self.book()
        session = self.client.session
        session[protection.SESSION_KEY]["at"] -= protection.SESSION_MAX_AGE + 60
        session.save()
        # La page le dit (au lieu de renvoyer sans un mot vers l'accueil, audit ux-familles#3), sans rien montrer.
        page = self.client.get("/merci/")
        self.assertContains(page, "Cette page n&#x27;est plus disponible")
        self.assertNotContains(page, Booking.objects.get().reference)
        self.assertNotContains(page, "Dupont")

    def test_session_alteree(self):
        self.book()
        for value in ("texte", 12, None, {"id": "x", "at": 1}, {"id": 1}, {"at": 1}, {"id": [1], "at": []}, []):
            with self.subTest(value=value):
                session = self.client.session
                session[protection.SESSION_KEY] = value
                session.save()
                self.assertEqual(self.client.get("/merci/").status_code, 302)

    def test_la_session_ne_donne_pas_acces_aux_reservations_des_agents(self):
        """Même avec un identifiant valide dans la session, seule une réservation faite en ligne s'affiche."""
        staff_booking = make_booking(self.teacher, self.slot(15, 0), source=Booking.Source.STAFF)
        self.book()
        session = self.client.session
        session[protection.SESSION_KEY] = {"id": staff_booking.pk, "at": session[protection.SESSION_KEY]["at"]}
        session.save()
        self.assertEqual(self.client.get("/merci/").status_code, 302)

    def test_reservation_annulee_ou_anonymisee(self):
        self.book()
        booking = Booking.objects.get()
        Booking.objects.filter(pk=booking.pk).update(anonymized_at=timeutils.now())
        self.assertEqual(self.client.get("/merci/").status_code, 302)
        Booking.objects.filter(pk=booking.pk).update(anonymized_at=None)
        self.assertEqual(self.client.get("/merci/").status_code, 200)
        cancel_booking(booking_id=booking.pk, expected_version=None, actor=Actor.family())
        cancelled = self.client.get("/merci/")
        self.assertContains(cancelled, "Cette réservation est annulée")
        self.assertNotContains(cancelled, booking.reference)

    def test_la_session_garde_la_derniere_reservation_seulement(self):
        self.book()
        self.post_booking(self.slot(15, 0), student_first_name="Léon")
        self.assertContains(self.client.get("/merci/"), "Léon Dupont")

    def test_la_page_n_est_pas_mise_en_cache(self):
        self.book()
        self.assertIn("no-store", self.client.get("/merci/")["Cache-Control"])

    def test_pas_de_donnees_en_dehors_de_la_reservation_affichee(self):
        make_booking(self.teacher, self.slot(15, 0), **OTHER)
        self.book()
        page = self.client.get("/merci/").content.decode()
        for secret in OTHER_SECRETS:
            self.assertNotIn(secret, page)

    def test_liens_de_la_page(self):
        make_teacher("Bruno Durand")
        self.book()
        page = self.client.get("/merci/")
        self.assertContains(page, f'href="/professeur/{self.teacher.pk}/"')
        self.assertContains(page, 'href="/"')  # « Choisir un autre professeur »
        self.assertContains(page, "Réserver pour un autre élève")


class PublicPrivacyTests(PublicTestCase):
    """EF-07 : aucune page publique n'expose les réservations ou les coordonnées d'une autre personne."""

    def setUp(self):
        super().setUp()
        make_teacher("Bruno Durand")
        self.other = make_booking(self.teacher, self.slot(14, 0), **OTHER)
        SiteSettings.objects.filter(pk=1).update(contact_phone="04 70 00 00 00")

    def assertNoLeak(self, response):
        page = response.content.decode()
        for secret in OTHER_SECRETS + (self.other.reference,):
            self.assertNotIn(secret, page)

    def test_aucune_page_du_parcours_ne_montre_les_donnees_d_un_autre_eleve(self):
        pages = [
            self.client.get("/"),
            self.client.get(f"/professeur/{self.teacher.pk}/"),
            self.client.get(
                f"/professeur/{self.teacher.pk}/",
                {"semaine": monday_iso(self.tuesday), "jour": day_of(self.tuesday).isoformat()},
            ),
            self.client.get(f"/professeur/{self.teacher.pk}/reserver/", {"debut": self.slot(14, 30).isoformat()}),
            # Créneau déjà pris par l'autre famille.
            self.client.get(f"/professeur/{self.teacher.pk}/reserver/", {"debut": self.slot(14, 0).isoformat()}),
            self.post_booking(self.slot(14, 0)),  # conflit
            self.client.get("/merci/"),
            self.client.get("/integre/"),
            self.client.get(f"/integre/professeur/{self.teacher.pk}/",
                            {"semaine": monday_iso(self.tuesday), "jour": day_of(self.tuesday).isoformat()}),
        ]
        self.assertEqual([page.status_code for page in pages[:5]], [200, 200, 200, 200, 200])
        for page in pages:
            self.assertNoLeak(page)

    def test_le_creneau_d_une_autre_famille_n_est_pas_distinguable_d_un_creneau_indisponible(self):
        """Créneau réservé, fermé ou inexistant : la même réponse, sans indice sur la raison."""
        taken = self.client.get(f"/professeur/{self.teacher.pk}/reserver/", {"debut": self.slot(14, 0).isoformat()})
        missing = self.client.get(f"/professeur/{self.teacher.pk}/reserver/", {"debut": self.slot(14, 10).isoformat()})
        self.assertEqual(taken.status_code, missing.status_code)
        self.assertContains(taken, "Il vient d&#x27;être réservé ou n&#x27;est plus ouvert")
        self.assertContains(missing, "Il vient d&#x27;être réservé ou n&#x27;est plus ouvert")

    def test_la_confirmation_d_une_famille_n_est_pas_visible_par_une_autre(self):
        self.post_booking(self.slot(15, 0))
        other_client = Client()
        self.assertEqual(other_client.get("/merci/").status_code, 302)
        self.assertEqual(other_client.get("/integre/merci/").status_code, 302)

    def test_l_en_tete_et_les_liens_n_exposent_pas_de_coordonnees(self):
        response = self.client.get("/")
        self.assertNotContains(response, "example.invalid")

    def test_aucune_action_ne_modifie_des_donnees_en_get(self):
        """Parcourir toutes les pages en GET ne crée ni ne modifie aucune réservation."""
        before = list(Booking.objects.values())
        self.client.get("/")
        self.client.get(f"/professeur/{self.teacher.pk}/")
        self.client.get(f"/professeur/{self.teacher.pk}/reserver/", {"debut": self.slot(14, 30).isoformat()})
        self.client.get(f"/professeur/{self.teacher.pk}/reserver/",
                        {"debut": self.slot(14, 30).isoformat(), **student_data(), "antirobot": valid_proof(),
                         "jeton": protection.new_form_token()})
        self.client.get("/merci/")
        self.assertEqual(list(Booking.objects.values()), before)
