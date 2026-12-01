"""Droits d'accès à la gestion des disponibilités (EF-11, EF-14, ENF-04).

Un professeur gère son propre planning (et ceux qu'on lui a confiés), un gestionnaire ceux de son périmètre,
l'administrateur tous ; un lecteur n'a pas accès. Chaque page et chaque action est essayée avec les autres rôles.
"""

import datetime as dt

from django.test import Client

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    Role,
    inspect,
    login,
    main_url,
    make_user,
    paris,
    url,
)
from core.models import AvailabilityException, WeeklyAvailability


class AccessTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        self.closure = self.make_closure(self.teacher)
        self.opening = self.make_opening(self.teacher)

    def pages(self, teacher):
        """Toutes les pages (GET) qui concernent le professeur."""
        rule = WeeklyAvailability.objects.filter(teacher=teacher).first()
        closure = AvailabilityException.objects.filter(teacher=teacher, kind=Kind.CLOSED).first()
        opening = AvailabilityException.objects.filter(teacher=teacher, kind=Kind.OPEN).first()
        pages = [
            main_url(teacher),
            url("weekly_add", teacher.pk),
            url("open_add", teacher.pk),
            url("closure_add", teacher.pk),
        ]
        if rule:
            pages += [url("weekly_edit", rule.pk), url("weekly_delete", rule.pk)]
        if closure:
            pages.append(url("closure_delete", closure.pk))
        if opening:
            pages.append(url("open_delete", opening.pk))
        return pages

    # --- Personnes non connectées -----------------------------------------------------

    def test_une_personne_non_connectee_est_renvoyee_vers_la_connexion(self):
        client = Client()
        for page in self.pages(self.teacher):
            with self.subTest(page=page):
                response = client.get(page)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/connexion", response["Location"])

    def test_un_compte_desactive_n_a_plus_acces(self):
        agent = self.professor()
        client = self.client_for(agent)
        agent.is_active = False
        agent.save()
        response = client.get(main_url(self.teacher))
        self.assertEqual(response.status_code, 302)

    # --- Lecteur ------------------------------------------------------------------------

    def test_un_lecteur_a_un_403_partout(self):
        reader = make_user(role=Role.READER, contacts="all")
        client = self.client_for(reader)
        for page in [main_url(), *self.pages(self.teacher)]:
            with self.subTest(page=page):
                self.assertEqual(client.get(page).status_code, 403)

    def test_un_lecteur_ne_peut_rien_modifier(self):
        reader = make_user(role=Role.READER)
        client = self.client_for(reader)
        before = (WeeklyAvailability.objects.count(), AvailabilityException.objects.count())
        posts = [
            (url("weekly_add", self.teacher.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"}),
            (url("weekly_delete", self.rule.pk), {}),
            (url("weekly_edit", self.rule.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"}),
            (url("open_delete", self.opening.pk), {}),
            (url("closure_delete", self.closure.pk), {}),
            (url("duration", self.teacher.pk), {"default_duration": 45}),
            (
                url("closure_add", self.teacher.pk),
                {"start_date": paris(dt.date.today() + dt.timedelta(days=30), 0).date().isoformat(), "all_day": "on"},
            ),
        ]
        for address, data in posts:
            with self.subTest(address=address):
                self.assertEqual(client.post(address, data).status_code, 403)
        self.assertEqual(before, (WeeklyAvailability.objects.count(), AvailabilityException.objects.count()))
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.default_duration, 30)

    def test_le_refus_est_journalise(self):
        reader = make_user(role=Role.READER)
        self.client_for(reader).get(main_url())
        self.assertEqual(self.events("availability_refused").filter(user=reader).count(), 1)

    def test_le_lien_du_menu_est_masque_pour_un_lecteur(self):
        # Le masquage n'est qu'un confort : la protection est le 403 ci-dessus.
        reader = make_user(role=Role.READER)
        response = self.client_for(reader).get(main_url())
        self.assertNotContains(response, "Disponibilités</a>", status_code=403)

    # --- Professeur ------------------------------------------------------------------------

    def test_un_professeur_gere_son_propre_planning(self):
        client = self.client_for(self.professor())
        for page in self.pages(self.teacher):
            with self.subTest(page=page):
                self.assertEqual(client.get(page).status_code, 200)

    def test_un_professeur_arrive_sur_son_planning(self):
        response = self.client_for(self.professor(self.other)).get(main_url())
        self.assertEqual(response.context["teacher"], self.other)

    def test_un_professeur_ne_voit_que_les_professeurs_qu_il_gere(self):
        response = self.client_for(self.professor()).get(main_url())
        self.assertEqual(response.context["teachers"], [self.teacher])
        self.assertNotContains(response, "Bruno Petit")

    def test_un_professeur_ne_modifie_pas_le_planning_d_un_collegue(self):
        client = self.client_for(self.professor(self.other))  # gère Bruno, pas Alice
        for page in self.pages(self.teacher):
            with self.subTest(page=page):
                self.assertEqual(client.get(page).status_code, 403)

    def test_un_professeur_ne_peut_pas_agir_sur_un_collegue(self):
        client = self.client_for(self.professor(self.other))
        client.post(url("weekly_delete", self.rule.pk))
        client.post(url("closure_delete", self.closure.pk))
        client.post(url("open_delete", self.opening.pk))
        client.post(url("weekly_edit", self.rule.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"})
        client.post(url("weekly_add", self.teacher.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"})
        opening = {"date": "2099-01-01", "start_time": "09:00", "end_time": "10:00"}
        client.post(url("open_add", self.teacher.pk), opening)
        client.post(url("duration", self.teacher.pk), {"default_duration": 60})
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher).count(), 1)
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.weekday, 1)
        self.assertTrue(AvailabilityException.objects.filter(pk=self.closure.pk).exists())
        self.assertTrue(AvailabilityException.objects.filter(pk=self.opening.pk).exists())
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.default_duration, 30)

    def test_la_page_principale_refuse_un_collegue_non_habilite(self):
        client = self.client_for(self.professor(self.other))
        self.assertEqual(client.get(main_url(self.teacher)).status_code, 403)

    def test_un_professeur_habilite_gere_aussi_un_collegue(self):
        agent = self.professor(self.other)
        agent.extra_managed.add(self.teacher)
        client = self.client_for(agent)
        response = client.get(main_url(self.teacher))
        self.assertEqual(response.status_code, 200)
        self.assertEqual({t.pk for t in response.context["teachers"]}, {self.teacher.pk, self.other.pk})
        self.assertEqual(client.get(url("weekly_edit", self.rule.pk)).status_code, 200)
        response = client.post(url("weekly_delete", self.rule.pk))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(WeeklyAvailability.objects.filter(pk=self.rule.pk).exists())

    def test_un_professeur_sans_planning_voit_une_page_vide(self):
        agent = make_user(role=Role.PROFESSOR, teacher=None)
        response = self.client_for(agent).get(main_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aucune disponibilité à gérer")
        self.assertIsNone(response.context["teacher"])

    # --- Gestionnaire -----------------------------------------------------------------------

    def test_un_gestionnaire_gere_son_perimetre(self):
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.add(self.teacher)
        client = self.client_for(manager)
        response = client.get(main_url())
        self.assertEqual(response.context["teachers"], [self.teacher])
        self.assertEqual(response.context["teacher"], self.teacher)
        self.assertEqual(client.get(url("weekly_add", self.teacher.pk)).status_code, 200)

    def test_un_professeur_hors_du_perimetre_est_introuvable(self):
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.add(self.teacher)
        client = self.client_for(manager)
        for page in self.pages(self.other) + [main_url(self.other), url("closure_add", self.other.pk)]:
            with self.subTest(page=page):
                self.assertEqual(client.get(page).status_code, 404)
        self.assertEqual(client.post(url("duration", self.other.pk), {"default_duration": 60}).status_code, 404)

    def test_un_gestionnaire_voit_tous_les_professeurs_par_defaut(self):
        manager = make_user(role=Role.MANAGER, all_teachers=True)
        response = self.client_for(manager).get(main_url())
        self.assertEqual({t.pk for t in response.context["teachers"]}, {self.teacher.pk, self.other.pk})

    def test_un_gestionnaire_sans_perimetre_voit_une_page_vide(self):
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        response = self.client_for(manager).get(main_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aucune disponibilité à gérer")

    # --- Administrateur ----------------------------------------------------------------------

    def test_l_administrateur_gere_tous_les_plannings(self):
        for teacher in (self.teacher, self.other):
            for page in self.pages(teacher):
                with self.subTest(page=page):
                    self.assertEqual(self.client.get(page).status_code, 200)

    def test_le_selecteur_propose_tous_les_professeurs_a_l_administrateur(self):
        response = self.client.get(main_url())
        self.assertEqual({t.pk for t in response.context["teachers"]}, {self.teacher.pk, self.other.pk})
        page = inspect(response)
        self.assertIn("prof", page.label_for)

    def test_un_identifiant_inconnu_donne_404(self):
        for page in (
            url("weekly_add", 99999),
            url("weekly_edit", 99999),
            url("weekly_delete", 99999),
            url("open_delete", 99999),
            url("closure_delete", 99999),
            url("closure_add", 99999),
            main_url(MissingTeacher(99999)),
        ):
            with self.subTest(page=page):
                self.assertEqual(self.client.get(page).status_code, 404)

    def test_une_ouverture_n_est_pas_supprimable_par_l_adresse_des_fermetures(self):
        # Chaque adresse ne concerne que son type d'objet.
        self.assertEqual(self.client.post(url("closure_delete", self.opening.pk)).status_code, 404)
        self.assertEqual(self.client.post(url("open_delete", self.closure.pk)).status_code, 404)
        self.assertTrue(AvailabilityException.objects.filter(pk=self.opening.pk).exists())
        self.assertTrue(AvailabilityException.objects.filter(pk=self.closure.pk).exists())

    def test_un_parametre_prof_invalide_est_ignore(self):
        response = self.client.get(main_url() + "?prof=abc")
        self.assertEqual(response.status_code, 200)
        self.assertIn(response.context["teacher"], (self.teacher, self.other))

    # --- Méthodes et CSRF --------------------------------------------------------------------

    def test_aucune_action_n_est_possible_en_get(self):
        before = (
            WeeklyAvailability.objects.count(),
            AvailabilityException.objects.count(),
            self.teacher.default_duration,
        )
        for page in (
            url("weekly_delete", self.rule.pk),
            url("open_delete", self.opening.pk),
            url("closure_delete", self.closure.pk),
            url("weekly_add", self.teacher.pk) + "?weekday=3&start_time=09:00&end_time=10:00",
            url("closure_add", self.teacher.pk) + "?start_date=2099-01-01&all_day=on&choice=cancel",
        ):
            with self.subTest(page=page):
                self.assertEqual(self.client.get(page).status_code, 200)
        self.assertEqual(
            before,
            (WeeklyAvailability.objects.count(), AvailabilityException.objects.count(), self.teacher.default_duration),
        )
        self.assertEqual(self.client.get(url("duration", self.teacher.pk)).status_code, 405)

    def test_les_methodes_inattendues_sont_refusees(self):
        for method in ("put", "delete", "patch"):
            for page in (url("weekly_delete", self.rule.pk), url("closure_add", self.teacher.pk)):
                with self.subTest(method=method, page=page):
                    self.assertEqual(getattr(self.client, method)(page).status_code, 405)
        self.assertEqual(self.client.post(main_url()).status_code, 405)

    def test_le_jeton_csrf_est_exige_pour_chaque_action(self):
        client = Client(enforce_csrf_checks=True)
        login(client, self.admin)
        for address, data in (
            (url("weekly_add", self.teacher.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"}),
            (url("weekly_edit", self.rule.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"}),
            (url("weekly_delete", self.rule.pk), {}),
            (url("open_add", self.teacher.pk), {"date": "2099-01-01", "start_time": "09:00", "end_time": "10:00"}),
            (url("open_delete", self.opening.pk), {}),
            (url("closure_add", self.teacher.pk), {"start_date": "2099-01-01", "all_day": "on", "choice": "keep"}),
            (url("closure_delete", self.closure.pk), {}),
            (url("duration", self.teacher.pk), {"default_duration": 60}),
        ):
            with self.subTest(address=address):
                self.assertEqual(client.post(address, data).status_code, 403)
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher).count(), 1)
        self.assertTrue(AvailabilityException.objects.filter(pk=self.closure.pk).exists())


class MissingTeacher:
    """Un professeur qui n'existe pas, pour fabriquer une adresse (main_url n'a besoin que de .pk)."""

    def __init__(self, pk):
        self.pk = pk
