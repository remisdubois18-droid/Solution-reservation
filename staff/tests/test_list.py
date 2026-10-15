"""Liste des réservations (staff:bookings) : filtres, recherche, tri, pagination, coordonnées (EF-11, EF-12)."""

import datetime as dt

from django.db import connection
from django.test.utils import CaptureQueriesContext

from core import timeutils
from core.models import Booking
from core.tests.factories import make_booking
from staff.tests.helpers import FAMILY_EMAIL, FAMILY_PHONE, StaffTestCase

EVERYTHING = {"du": "", "au": ""}


class ListTestCase(StaffTestCase):
    def get(self, user, **query):
        self.login(user)
        return self.client.get(self.url("staff:bookings", **query))

    def names(self, response):
        return [row.student_name for row in response.context["rows"]]

    def at(self, days, hour=10, minute=0):
        """Instant (heure de Paris) à `days` jours d'aujourd'hui."""
        return timeutils.aware(timeutils.local_today() + dt.timedelta(days=days), dt.time(hour, minute))

    def make(self, teacher, days, hour=10, first="Léa", last="Martin", **extra):
        extra.setdefault("email", FAMILY_EMAIL)
        extra.setdefault("phone", FAMILY_PHONE)
        return make_booking(teacher, self.at(days, hour), student_first_name=first, student_last_name=last, **extra)


class ListBasicsTests(ListTestCase):
    def test_periode_par_defaut_visible_dans_les_champs(self):
        today = timeutils.local_today()
        response = self.get(self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'name="du" value="{today - dt.timedelta(days=7)}"')
        self.assertContains(response, f'name="au" value="{today + dt.timedelta(days=90)}"')

    def test_periode_par_defaut_exclut_l_ancien_et_le_lointain(self):
        self.make(self.alice, 1, first="Proche", last="Martin")
        self.make(self.alice, -30, first="Ancien", last="Martin", hour=9)
        self.make(self.alice, 200, first="Lointain", last="Martin", hour=11)
        self.assertEqual(self.names(self.get(self.admin)), ["Proche Martin"])

    def test_tout_afficher(self):
        self.make(self.alice, 1, first="Proche")
        self.make(self.alice, -30, first="Ancien", hour=9)
        self.make(self.alice, 200, first="Lointain", hour=11)
        self.assertEqual(
            self.names(self.get(self.admin, **EVERYTHING)), ["Ancien Martin", "Proche Martin", "Lointain Martin"]
        )

    def test_filtre_periode_du_au_inclusifs(self):
        a = self.make(self.alice, 1, hour=9, first="Avant")
        self.make(self.alice, 3, hour=9, first="Premier")
        self.make(self.alice, 5, hour=18, first="Dernier")
        self.make(self.alice, 6, hour=9, first="Apres")

        def day(n):
            return (timeutils.local_today() + dt.timedelta(days=n)).isoformat()

        response = self.get(self.admin, du=day(3), au=day(5))
        self.assertEqual(self.names(response), ["Premier Martin", "Dernier Martin"])
        del a

    def test_periode_incoherente(self):
        response = self.get(self.admin, du="2035-03-10", au="2035-03-01")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "La date de fin doit être postérieure")

    def test_dates_invalides(self):
        for bad in ("abc", "0001-01-01", "9999-12-31", "2035-02-30"):
            response = self.get(self.admin, du=bad, au="")
            self.assertEqual(response.status_code, 200, bad)
            self.assertContains(response, "Cette date n&#x27;est pas valide")

    def test_filtre_professeur(self):
        self.make(self.alice, 1, first="Chez", last="Alice")
        self.make(self.bruno, 1, first="Chez", last="Bruno", hour=11)
        self.assertEqual(self.names(self.get(self.admin, prof=self.bruno.pk)), ["Chez Bruno"])
        self.assertEqual(self.names(self.get(self.admin, prof="")), ["Chez Alice", "Chez Bruno"])

    def test_filtre_professeur_invalide(self):
        self.make(self.alice, 1)
        response = self.get(self.admin, prof="abc")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce professeur n&#x27;est pas disponible")

    def test_filtre_statut(self):
        self.make(self.alice, 1, first="Avenir")
        self.make(self.alice, -2, first="Arenseigner", hour=9)
        self.make(self.alice, -3, first="Honore", hour=9, status=Booking.Status.ATTENDED)
        self.make(self.alice, -4, first="Absent", hour=9, status=Booking.Status.ABSENT)
        self.make(self.alice, 2, first="Annule", status=Booking.Status.CANCELLED)

        def by_status(value):
            return [n.split()[0] for n in self.names(self.get(self.admin, statut=value))]

        self.assertEqual(by_status("a_venir"), ["Avenir"])
        self.assertEqual(by_status("a_renseigner"), ["Arenseigner"])
        self.assertEqual(by_status("honore"), ["Honore"])
        self.assertEqual(by_status("absent"), ["Absent"])
        self.assertEqual(by_status("annule"), ["Annule"])
        self.assertEqual(len(by_status("")), 5)
        self.assertEqual(len(by_status("n-importe-quoi")), 5)  # valeur inconnue : ignorée avec une erreur

    def test_tri_par_date(self):
        self.make(self.alice, 3, first="Troisieme")
        self.make(self.alice, 1, first="Premier")
        self.make(self.alice, 2, first="Deuxieme")
        asc = [n.split()[0] for n in self.names(self.get(self.admin))]
        desc = [n.split()[0] for n in self.names(self.get(self.admin, tri="-date"))]
        self.assertEqual(asc, ["Premier", "Deuxieme", "Troisieme"])
        self.assertEqual(desc, ["Troisieme", "Deuxieme", "Premier"])
        self.assertContains(self.get(self.admin, tri="-date"), 'aria-sort="descending"')
        self.assertContains(self.get(self.admin), 'aria-sort="ascending"')

    def test_liste_vide(self):
        response = self.get(self.admin)
        self.assertContains(response, "Aucun rendez-vous pour ces filtres")

    def test_lien_vers_le_detail(self):
        booking = self.make(self.alice, 1)
        response = self.get(self.admin)
        self.assertContains(response, f'href="/gestion/reservations/{booking.pk}/?next=')
        self.assertContains(response, "Gérer")
        self.assertContains(self.get(self.reader), "Consulter")

    def test_accessibilite_du_tableau(self):
        self.make(self.alice, 1)
        html = self.html(self.get(self.admin))
        self.assertIn("<caption", html)
        self.assertIn('scope="col"', html)
        self.assertNotIn("<th>", html)


class ListSearchTests(ListTestCase):
    def setUp(self):
        super().setUp()
        self.lea = self.make(self.alice, 1, hour=9, first="Léa", last="Martin", email="lea.martin@example.fr")
        self.hugo = self.make(self.alice, 1, hour=10, first="Hugo", last="Durand", email="hugo@famille-durand.fr")
        self.eva = self.make(self.bruno, 1, hour=9, first="Eva", last="Martinez", email="eva@secret-bruno.fr")

    def found(self, user, text, **extra):
        return sorted(n for n in self.names(self.get(user, q=text, **extra)))

    def test_recherche_par_nom(self):
        self.assertEqual(self.found(self.admin, "martin"), ["Eva Martinez", "Léa Martin"])
        self.assertEqual(self.found(self.admin, "Durand"), ["Hugo Durand"])

    def test_recherche_par_prenom_et_nom(self):
        self.assertEqual(self.found(self.admin, "léa martin"), ["Léa Martin"])
        self.assertEqual(self.found(self.admin, "Martin Léa"), ["Léa Martin"])
        self.assertEqual(self.found(self.admin, "Léa Durand"), [])

    def test_recherche_par_reference(self):
        self.assertEqual(self.found(self.admin, self.hugo.reference.lower()), ["Hugo Durand"])

    def test_recherche_sans_resultat(self):
        self.assertEqual(self.found(self.admin, "inconnu"), [])

    def test_caracteres_speciaux_traites_comme_du_texte(self):
        for text in ("%", "_", "'; DROP TABLE core_booking; --", "\\", "<script>"):
            response = self.get(self.admin, q=text)
            self.assertEqual(response.status_code, 200, text)
        self.assertEqual(Booking.objects.count(), 3)

    def test_recherche_par_email_pour_un_agent_habilite(self):
        self.assertEqual(self.found(self.admin, "famille-durand"), ["Hugo Durand"])
        self.assertEqual(self.found(self.reader_contacts, "lea.martin@example.fr"), ["Léa Martin"])

    def test_pas_de_recherche_par_email_sans_habilitation(self):
        for user in (self.reader, self.prof_bruno):
            self.assertEqual(self.found(user, "lea.martin@example.fr"), [], user.role)
            self.assertEqual(self.found(user, "famille-durand"), [], user.role)

    def test_recherche_par_email_limitee_aux_rendez_vous_dont_on_voit_les_coordonnees(self):
        # prof_alice : habilitation « les siens » -> e-mails d'Alice oui, de Bruno non.
        self.assertEqual(self.found(self.prof_alice, "lea.martin@example.fr"), ["Léa Martin"])
        self.assertEqual(self.found(self.prof_alice, "secret-bruno"), [])
        # La recherche ne doit pas non plus permettre de deviner l'adresse par le nombre de résultats.
        self.assertEqual(self.found(self.prof_alice, "eva@secret-bruno.fr"), [])

    def test_aide_de_recherche_selon_les_droits(self):
        self.assertContains(self.get(self.admin), "Nom, prénom, e-mail ou référence.")
        self.assertContains(self.get(self.reader), "Nom, prénom ou référence.")

    def test_recherche_limitee_au_perimetre(self):
        self.assertEqual(self.found(self.reader_alice, "martin"), ["Léa Martin"])
        self.assertEqual(self.found(self.reader_alice, "eva"), [])


class ListRightsTests(ListTestCase):
    def setUp(self):
        super().setUp()
        self.b_alice = self.make(self.alice, 1, first="Chez", last="Alice")
        self.b_bruno = self.make(self.bruno, 1, first="Chez", last="Bruno", hour=11)

    def test_restreinte_aux_professeurs_visibles(self):
        self.assertEqual(self.names(self.get(self.reader_alice)), ["Chez Alice"])
        self.assertEqual(self.names(self.get(self.manager_alice)), ["Chez Alice"])
        self.assertEqual(self.names(self.get(self.admin)), ["Chez Alice", "Chez Bruno"])

    def test_professeur_voit_tous_les_agendas(self):
        self.assertEqual(self.names(self.get(self.prof_alice)), ["Chez Alice", "Chez Bruno"])

    def test_professeur_filtre_force_hors_perimetre(self):
        response = self.get(self.manager_alice, prof=self.bruno.pk)
        self.assertEqual(self.names(response), ["Chez Alice"])
        self.assertNotContains(response, "Chez Bruno")

    def test_coordonnees_absentes_sans_habilitation(self):
        for user in (self.reader, self.prof_bruno):
            response = self.get(user)
            html = self.html(response)
            self.assertNotIn(FAMILY_EMAIL, html, user.role)
            self.assertNotIn(FAMILY_PHONE, html, user.role)
            self.assertNotIn(">Coordonnées<", html)
            for row in response.context["rows"]:
                self.assertEqual((row.email, row.phone), ("", ""))

    def test_coordonnees_visibles_avec_habilitation_toutes(self):
        response = self.get(self.reader_contacts)
        self.assertContains(response, FAMILY_EMAIL, count=2)
        self.assertContains(response, FAMILY_PHONE, count=2)
        self.assertContains(response, ">Coordonnées<")

    def test_habilitation_ses_rendez_vous_seulement(self):
        response = self.get(self.prof_alice)
        rows = {row.student_name: row for row in response.context["rows"]}
        self.assertTrue(rows["Chez Alice"].can_view_contacts)
        self.assertEqual(rows["Chez Alice"].email, FAMILY_EMAIL)
        self.assertFalse(rows["Chez Bruno"].can_view_contacts)
        self.assertEqual(rows["Chez Bruno"].email, "")
        self.assertContains(response, "Accès restreint", count=1)
        self.assertContains(response, FAMILY_EMAIL, count=1)

    def test_texte_saisi_echappe(self):
        self.make(self.alice, 2, first="Eve", last="<b>gras</b>", hour=15)
        html = self.html(self.get(self.admin, q="gras"))
        self.assertNotIn("<b>gras</b>", html)
        self.assertIn("&lt;b&gt;gras&lt;/b&gt;", html)


class ListPaginationTests(ListTestCase):
    def setUp(self):
        super().setUp()
        start = self.at(1, 8)
        for index in range(30):
            make_booking(
                self.alice,
                start + dt.timedelta(minutes=30 * index),
                student_first_name=f"Eleve{index:02d}",
                student_last_name="Test",
                email=FAMILY_EMAIL,
            )

    def test_25_par_page(self):
        response = self.get(self.admin)
        self.assertEqual(len(response.context["rows"]), 25)
        self.assertContains(response, "30 rendez-vous trouvés, affichés de 1 à 25")
        self.assertContains(response, "Page 1 sur 2")
        self.assertEqual(self.names(response)[0], "Eleve00 Test")

    def test_page_suivante_conserve_les_filtres(self):
        response = self.get(self.admin, **EVERYTHING, statut="a_venir", tri="date")
        url = response.context["next_url"]
        self.assertIn("page=2", url)
        self.assertIn("statut=a_venir", url)
        follow = self.client.get(url)
        self.assertEqual(len(follow.context["rows"]), 5)
        self.assertContains(follow, "affichés de 26 à 30")
        self.assertContains(follow, "Page 2 sur 2")
        self.assertEqual(follow.context["next_url"], "")
        self.assertIn("page=1", follow.context["previous_url"])

    def test_tri_decroissant_et_pagination(self):
        response = self.get(self.admin, tri="-date")
        self.assertEqual(self.names(response)[0], "Eleve29 Test")

    def test_numero_de_page_invalide(self):
        for bad in ("abc", "0", "-1", "999", ""):
            response = self.get(self.admin, page=bad)
            self.assertEqual(response.status_code, 200, bad)
            self.assertTrue(response.context["rows"])

    def test_une_seule_page_pas_de_pagination(self):
        Booking.objects.filter(student_first_name__gte="Eleve05").delete()
        self.assertNotContains(self.get(self.admin), 'aria-label="Pagination"')

    def test_nombre_de_requetes_constant(self):
        self.get(self.admin)  # première requête « à blanc » (création des paramètres du site)
        self.login(self.reader_contacts)
        with CaptureQueriesContext(connection) as page_one:
            self.client.get(self.url("staff:bookings"))
        Booking.objects.filter(student_first_name__gte="Eleve05").delete()
        with CaptureQueriesContext(connection) as few:
            self.client.get(self.url("staff:bookings"))
        # 25 lignes ou 5 lignes : mêmes requêtes (pas de requête par ligne), sauf le décompte de pagination.
        self.assertEqual(len(page_one), len(few))
        self.assertLessEqual(len(page_one), 14)

    def test_requetes_constantes_pour_chaque_role(self):
        for user in (self.admin, self.manager, self.manager_alice, self.reader, self.prof_alice, self.prof_carla):
            self.login(user)
            with CaptureQueriesContext(connection) as queries:
                self.client.get(self.url("staff:bookings"))
            self.assertLessEqual(len(queries), 14, user.role)


class ListLiensTests(ListTestCase):
    def test_lien_toute_la_periode_conserve_les_autres_filtres(self):
        self.make(self.alice, -60, first="Ancien", hour=9)
        response = self.get(self.admin, prof=self.alice.pk, statut="honore", q="ancien")
        url = response.context["all_period_url"]
        self.assertIn("prof=%s" % self.alice.pk, url)
        self.assertIn("statut=honore", url)
        self.assertIn("q=ancien", url)
        self.assertIn("du=&au=", url)
        self.assertNotIn("page=", url)

    def test_toute_la_periode_retire_les_bornes_de_dates(self):
        self.make(self.alice, -60, first="Ancien", hour=9)
        self.make(self.alice, 1, first="Recent", hour=9)
        response = self.get(self.admin)
        self.assertEqual(self.names(response), ["Recent Martin"])
        everything = self.client.get(response.context["all_period_url"])
        self.assertEqual(self.names(everything), ["Ancien Martin", "Recent Martin"])
        self.assertContains(everything, 'name="du" value=""')
