"""Page principale des disponibilités : trois blocs, calendrier des créneaux libres, accessibilité (EF-14)."""

import datetime as dt

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    future_day,
    inspect,
    main_url,
    make_booking,
    make_teacher,
    page_text,
    paris,
    plain,
    shown_messages,
    url,
)
from core import timeutils
from core.models import AvailabilityException, Booking, SiteSettings, WeeklyAvailability
from core.services import availability


def calendar_days(response):
    """Tous les jours du calendrier, dans l'ordre : liste de CalendarDay (sans les cases vides)."""
    return [day for week in response.context["weeks"] for day in week.days if day]


class MainPageTests(AvailabilityTestCase):
    def test_la_page_s_affiche_avec_ses_trois_blocs_et_l_apercu(self):
        response = self.client.get(main_url(self.teacher))
        self.assertEqual(response.status_code, 200)
        titles = (
            "Durée d'un rendez-vous", "Horaires habituels", "Créneaux ponctuels", "Créneaux prioritaires", "Fermetures",
            "Aperçu", "créneaux libres des 4 prochaines semaines",
        )
        for title in titles:
            self.assertIn(title, page_text(response))
        html = response.content.decode()
        for anchor in ("duree", "horaires-habituels", "creneaux-ponctuels", "creneaux-prioritaires", "fermetures"):
            self.assertIn(f'id="{anchor}"', html)
        self.assertEqual(response.context["teacher"], self.teacher)

    def test_le_menu_met_la_rubrique_en_evidence(self):
        response = self.client.get(main_url(self.teacher))
        self.assertContains(response, 'class="active" aria-current="page"><svg')
        self.assertContains(response, ">Disponibilités</a>")

    def test_le_selecteur_choisit_le_professeur_demande(self):
        response = self.client.get(main_url(self.other))
        self.assertEqual(response.context["teacher"], self.other)
        self.assertContains(response, f'<option value="{self.other.pk}" selected>')
        self.assertContains(response, "Bruno Petit")

    def test_le_selecteur_est_un_formulaire_get_sans_effet(self):
        response = self.client.get(main_url(self.teacher))
        page = inspect(response)
        self.assertIn({"method": "get", "csrf": False}, page.forms)
        self.assertContains(response, 'action="/gestion/administration/disponibilites"')

    def test_le_professeur_inactif_est_signale(self):
        self.teacher.active = False
        self.teacher.save()
        response = self.client.get(main_url(self.teacher))
        self.assertIn("Alice Martin est hors réservation pour le moment", page_text(response))
        self.assertIn("Alice Martin (hors réservation)", page_text(response))
        self.assertNotIn("retiré de la réservation", page_text(response))  # sans accord : le genre n'est pas connu

    def test_horaires_groupes_du_lundi_au_dimanche(self):
        response = self.client.get(main_url(self.teacher))
        groups = response.context["weekly_groups"]
        names = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
        self.assertEqual([g.name for g in groups], names)
        self.assertEqual([len(g.rows) for g in groups], [0, 1, 0, 0, 0, 0, 0])
        self.assertEqual(groups[1].rows[0].label, "14:00\u00a0–\u00a017:00")
        self.assertIn("Aucun horaire ce jour-là", page_text(response))

    def test_plusieurs_plages_le_meme_jour_sont_triees(self):
        WeeklyAvailability.objects.create(teacher=self.teacher, weekday=1, start_time=dt.time(9), end_time=dt.time(10))
        response = self.client.get(main_url(self.teacher))
        labels = [row.label for row in response.context["weekly_groups"][1].rows]
        self.assertEqual(labels, ["09:00\u00a0–\u00a010:00", "14:00\u00a0–\u00a017:00"])

    def test_les_horaires_d_un_collegue_ne_sont_pas_affiches(self):
        response = self.client.get(main_url(self.teacher))
        self.assertEqual([len(g.rows) for g in response.context["weekly_groups"]], [0, 1, 0, 0, 0, 0, 0])
        html = response.content.decode()
        weekly_block = html.split('id="horaires-habituels"')[1].split('id="creneaux-ponctuels"')[0]
        self.assertIn("14:00", weekly_block)
        self.assertNotIn("10:00", weekly_block)

    def test_plage_terminee_ou_pas_encore_en_vigueur(self):
        today = timeutils.local_today()
        morning = {"start_time": dt.time(9), "end_time": dt.time(10)}
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=2, valid_until=today - dt.timedelta(days=3), **morning
        )
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=3, valid_from=today + dt.timedelta(days=30), **morning
        )
        response = self.client.get(main_url(self.teacher))
        states = {g.name: g.rows[0].state for g in response.context["weekly_groups"] if g.rows and g.name != "Mardi"}
        self.assertEqual(states, {"Mercredi": "Terminé", "Jeudi": "Pas encore en vigueur"})
        self.assertIn("Terminé", page_text(response))

    def test_texte_de_validite(self):
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=4, start_time=dt.time(9), end_time=dt.time(10),
            valid_from=dt.date(2030, 9, 1), valid_until=dt.date(2031, 6, 30),
        )
        text = page_text(self.client.get(main_url(self.teacher)))
        first, last = timeutils.format_day(dt.date(2030, 9, 1)), timeutils.format_day(dt.date(2031, 6, 30))
        self.assertIn(f"Chaque semaine, du {first} au {last}", text)

    def test_liens_d_ajout_et_de_modification(self):
        response = self.client.get(main_url(self.teacher))
        self.assertContains(response, url("weekly_add", self.teacher.pk))
        self.assertContains(response, url("open_add", self.teacher.pk))
        self.assertContains(response, url("closure_add", self.teacher.pk))
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        self.assertContains(response, url("weekly_edit", rule.pk))
        self.assertContains(response, url("weekly_delete", rule.pk))
        self.assertContains(response, url("weekly_add", self.teacher.pk) + "?jour=3")

    def test_les_boutons_d_action_ont_un_nom_complet_pour_les_lecteurs_d_ecran(self):
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn("Modifier les horaires du mardi de 14:00 à 17:00", text)
        self.assertIn("Supprimer les horaires du mardi de 14:00 à 17:00", text)

    def test_la_duree_est_affichee_et_modifiable(self):
        response = self.client.get(main_url(self.teacher))
        self.assertContains(response, 'name="default_duration" value="30"')
        self.assertContains(response, 'min="5" max="240"')

    def test_lien_vers_l_agenda_du_professeur(self):
        self.assertContains(self.client.get(main_url(self.teacher)), f"/gestion/agenda?prof={self.teacher.pk}")


class ListsTests(AvailabilityTestCase):
    def test_ouvertures_a_venir_seulement(self):
        past = AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(timeutils.local_today() - dt.timedelta(days=5), 10),
            ends_at=paris(timeutils.local_today() - dt.timedelta(days=5), 12), reason="Passée",
        )
        self.make_opening(self.teacher, reason="Prochaine")
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn("Prochaine", text)
        self.assertNotIn(past.reason, text)

    def test_ouvertures_et_fermetures_d_un_collegue_ne_sont_pas_melangees(self):
        self.make_opening(self.other, reason="Chez Bruno")
        self.make_closure(self.other, reason="Absence de Bruno")
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertNotIn("Chez Bruno", text)
        self.assertNotIn("Absence de Bruno", text)
        self.assertIn("Aucun créneau ponctuel à venir", text)
        self.assertIn("Aucune fermeture en cours ou à venir", text)

    def test_fermetures_en_cours_ou_a_venir_seulement(self):
        today = timeutils.local_today()
        AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.CLOSED, starts_at=paris(today - dt.timedelta(days=9), 0),
            ends_at=paris(today - dt.timedelta(days=8), 0), reason="Ancienne",
        )
        AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.CLOSED, starts_at=paris(today - dt.timedelta(days=1), 0),
            ends_at=paris(today + dt.timedelta(days=2), 0), reason="En cours",
        )
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn("En cours", text)
        self.assertNotIn("Ancienne", text)

    def test_description_des_periodes(self):
        day = future_day(1)
        self.make_closure(self.teacher, paris(day, 0), paris(day + dt.timedelta(days=1), 0))
        self.make_closure(self.teacher, paris(day + dt.timedelta(days=7), 0), paris(day + dt.timedelta(days=10), 0))
        hours_day = day + dt.timedelta(days=14)
        self.make_closure(self.teacher, paris(hours_day, 14), paris(hours_day, 16, 30))
        self.make_closure(self.teacher, paris(day + dt.timedelta(days=21), 14), paris(day + dt.timedelta(days=22), 9))
        rows = self.client.get(main_url(self.teacher)).context["closures"]
        d = timeutils.format_day
        self.assertEqual(rows[0].period, f"{d(day).capitalize()} (journée entière)")
        self.assertEqual(
            rows[1].period, f"Du {d(day + dt.timedelta(days=7))} au {d(day + dt.timedelta(days=9))} (journées entières)"
        )
        self.assertEqual(rows[2].period, f"{d(day + dt.timedelta(days=14)).capitalize()}, de 14:00 à 16:30")
        self.assertEqual(
            rows[3].period,
            f"Du {d(day + dt.timedelta(days=21))} à 14:00 au {d(day + dt.timedelta(days=22))} à 09:00",
        )

    def test_rendez_vous_restants_pendant_une_fermeture(self):
        day = future_day(1)
        self.make_closure(self.teacher, paris(day, 0), paris(day + dt.timedelta(days=1), 0))
        make_booking(self.teacher, paris(day, 14, 0))
        make_booking(self.teacher, paris(day, 15, 0))
        make_booking(self.teacher, paris(day, 16, 0), status=Booking.Status.CANCELLED)
        response = self.client.get(main_url(self.teacher))
        self.assertEqual(response.context["closures"][0].remaining, 2)
        self.assertIn("2 rendez-vous confirmés restent prévus pendant cette fermeture", page_text(response))

    def test_un_seul_rendez_vous_restant_accorde_au_singulier(self):
        day = future_day(1)
        self.make_closure(self.teacher, paris(day, 0), paris(day + dt.timedelta(days=1), 0))
        make_booking(self.teacher, paris(day, 14, 0))
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn("1 rendez-vous confirmé reste prévu pendant cette fermeture", text)

    def test_la_page_ne_montre_ni_nom_d_eleve_ni_coordonnees(self):
        day = future_day(1)
        self.make_closure(self.teacher, paris(day, 0), paris(day + dt.timedelta(days=1), 0))
        make_booking(
            self.teacher, paris(day, 14, 0), student_last_name="Zébulon", email="secret@example.invalid", phone="0699999999"
        )
        content = self.client.get(main_url(self.teacher)).content.decode()
        for secret in ("Zébulon", "secret@example.invalid", "0699999999"):
            self.assertNotIn(secret, content)


class CalendarTests(AvailabilityTestCase):
    def test_vingt_huit_jours_a_partir_d_aujourd_hui(self):
        response = self.client.get(main_url(self.teacher))
        days = calendar_days(response)
        today = timeutils.local_today()
        self.assertEqual(len(days), 28)
        self.assertEqual(days[0].day, today)
        self.assertEqual(days[-1].day, today + dt.timedelta(days=27))
        self.assertEqual([d.day for d in days], [today + dt.timedelta(days=i) for i in range(28)])

    def test_les_semaines_commencent_le_lundi_et_ont_sept_cases(self):
        weeks = self.client.get(main_url(self.teacher)).context["weeks"]
        for week in weeks:
            self.assertEqual(len(week.days), 7)
            first = next(day for day in week.days if day)
            self.assertEqual(week.days.index(first), first.day.weekday())
        self.assertTrue(weeks[0].title.startswith("Semaine du lundi"))

    def test_les_compteurs_correspondent_aux_creneaux_reels(self):
        response = self.client.get(main_url(self.teacher))
        free = availability.free_slots_by_day(
            self.teacher, timeutils.local_today(), timeutils.local_today() + dt.timedelta(days=27)
        )
        for day in calendar_days(response):
            self.assertEqual(day.count, len(free[day.day]), day.day)
        self.assertTrue(any(day.count == 6 for day in calendar_days(response)))  # un mardi complet

    def test_un_rendez_vous_pris_diminue_le_compteur(self):
        tuesday = future_day(1)
        before = {d.day: d.count for d in calendar_days(self.client.get(main_url(self.teacher)))}[tuesday]
        make_booking(self.teacher, paris(tuesday, 14, 0))
        after = {d.day: d.count for d in calendar_days(self.client.get(main_url(self.teacher)))}[tuesday]
        self.assertEqual((before, after), (6, 5))

    def test_une_fermeture_est_visible_dans_le_calendrier(self):
        tuesday = future_day(1)
        self.make_closure(self.teacher, paris(tuesday, 0), paris(tuesday + dt.timedelta(days=1), 0))
        partial = future_day(1, weeks_ahead=3)
        self.make_closure(self.teacher, paris(partial, 15), paris(partial, 16))
        response = self.client.get(main_url(self.teacher))
        by_day = {d.day: d for d in calendar_days(response)}
        self.assertEqual((by_day[tuesday].closed, by_day[tuesday].count), ("all", 0))
        self.assertEqual(by_day[partial].closed, "part")
        self.assertEqual(by_day[partial].count, 4)
        text = page_text(response)
        self.assertIn("Fermé en partie", text)
        self.assertIn("Fermé", text)

    def test_les_textes_de_compteur(self):
        tuesday = future_day(1)
        starts = [paris(tuesday, 14, 0) + dt.timedelta(minutes=30 * i) for i in range(6)]
        labels = lambda: {d.day: d.count_label for d in calendar_days(self.client.get(main_url(self.teacher)))}
        self.assertEqual(plain(labels()[tuesday]), "6 créneaux")
        for start in starts[:5]:
            make_booking(self.teacher, start)
        self.assertEqual(plain(labels()[tuesday]), "1 créneau")
        make_booking(self.teacher, starts[5])
        self.assertEqual(labels()[tuesday], "Aucun créneau")

    def test_le_calendrier_utilise_l_horizon_de_reservation(self):
        site = SiteSettings.load()
        site.booking_horizon_days = 2
        site.save()
        # Professeur ouvert seulement dans 3 jours (le jour de la semaine dépend de la date du test : un professeur
        # ouvert le mardi aurait des créneaux dans l'horizon un mardi matin).
        weekday = (timeutils.local_today().weekday() + 3) % 7
        teacher = make_teacher("Chloé Durand", duration=30, windows=((weekday, "14:00", "17:00"),))
        counts = {d.day: d.count for d in calendar_days(self.client.get(main_url(teacher)))}
        self.assertEqual(sum(counts.values()), 0)  # le seul jour d'ouverture est au-delà de l'horizon

    def test_le_calendrier_respecte_la_duree_du_professeur(self):
        self.teacher.default_duration = 60
        self.teacher.save()
        counts = {d.day: d.count for d in calendar_days(self.client.get(main_url(self.teacher)))}
        self.assertEqual(counts[future_day(1)], 3)

    def test_jour_choisi_liste_ses_creneaux(self):
        tuesday = future_day(1)
        make_booking(self.teacher, paris(tuesday, 14, 0))
        response = self.client.get(main_url(self.teacher) + f"&jour={tuesday.isoformat()}")
        self.assertEqual([s.start_label for s in response.context["selected_slots"]][:2], ["14:30", "15:00"])
        self.assertEqual(response.context["selected_day"], tuesday)
        text = page_text(response)
        self.assertIn("Créneaux libres du " + timeutils.format_day(tuesday), text)
        self.assertIn("14:30 – 15:00", text)
        self.assertNotIn("14:00 – 14:30", text)
        self.assertContains(response, 'aria-current="true"')

    def test_jour_sans_creneau(self):
        monday = future_day(0)
        response = self.client.get(main_url(self.teacher) + f"&jour={monday.isoformat()}")
        self.assertIn("Aucun créneau libre ce jour-là", page_text(response))

    def test_jour_invalide_ou_hors_periode_ignore(self):
        for value in ("abc", "2026-99-99", "1999-01-01", "2099-01-01", "", "' OR 1=1 --"):
            with self.subTest(value=value):
                response = self.client.get(main_url(self.teacher) + f"&jour={value}")
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.context["selected_day"])
                self.assertContains(response, "Aucun jour choisi")

    def test_chaque_jour_est_un_lien_dont_le_nom_est_complet(self):
        response = self.client.get(main_url(self.teacher))
        text = page_text(response)
        today = timeutils.local_today()
        weekday = timeutils.WEEKDAY_NAMES[today.weekday()].lower()
        self.assertIn(f"{weekday} {today.day} {timeutils.MONTH_NAMES[today.month - 1]}", text)
        self.assertContains(response, "Aujourd'hui")
        self.assertContains(response, f"jour={today.isoformat()}#creneaux-du-jour")

    def test_calendrier_d_un_professeur_sans_horaire(self):
        empty = make_teacher("Sans horaire", windows=())
        response = self.client.get(main_url(empty))
        self.assertEqual(sum(d.count for d in calendar_days(response)), 0)
        self.assertIn("Aucun horaire ce jour-là", page_text(response))


class AccessibilityTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.make_closure(self.teacher, reason="Vacances")
        self.make_opening(self.teacher)

    def all_pages(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        closure = AvailabilityException.objects.get(kind=Kind.CLOSED)
        opening = AvailabilityException.objects.get(kind=Kind.OPEN)
        return [
            main_url(self.teacher),
            main_url(self.teacher) + f"&jour={future_day(1).isoformat()}",
            url("weekly_add", self.teacher.pk),
            url("weekly_edit", rule.pk),
            url("weekly_delete", rule.pk),
            url("open_add", self.teacher.pk),
            url("open_delete", opening.pk),
            url("closure_add", self.teacher.pk),
            url("closure_delete", closure.pk),
        ]

    def test_un_seul_h1_par_page_et_des_identifiants_uniques(self):
        for address in self.all_pages():
            with self.subTest(page=address):
                page = inspect(self.client.get(address))
                self.assertEqual(page.h1, 1)
                self.assertEqual(len(page.ids), len(set(page.ids)))

    def test_aucun_script_ni_style_en_ligne(self):
        for address in self.all_pages() + [main_url(self.other)]:
            with self.subTest(page=address):
                response = self.client.get(address)
                page = inspect(response)
                self.assertEqual(page.inline_scripts, 0)
                self.assertEqual(page.style_tags, 0)
                self.assertEqual(page.event_attributes, [])
                self.assertNotIn("javascript:", response.content.decode())
                self.assertTrue(all(src.startswith("/static/") for src in page.script_sources))

    def test_aucun_style_en_ligne_dans_les_gabarits_du_module(self):
        # Aucune valeur calculée à afficher ici : pas même un attribut style="…".
        for address in self.all_pages():
            with self.subTest(page=address):
                self.assertNotIn(' style="', self.client.get(address).content.decode())

    def test_le_script_et_la_feuille_de_style_du_module_sont_charges(self):
        response = self.client.get(main_url(self.teacher))
        self.assertContains(response, "/static/administration/availability.css")
        self.assertContains(response, "/static/administration/availability.js")

    def test_chaque_champ_a_son_libelle_et_chaque_formulaire_post_son_jeton_csrf(self):
        for address in self.all_pages():
            with self.subTest(page=address):
                page = inspect(self.client.get(address))
                for field_id, _kind in page.fields:
                    self.assertIn(field_id, page.label_for)
                for form in page.forms:
                    if form["method"] == "post" and form["csrf"] is False:
                        # Le formulaire de déconnexion du bandeau a le sien ; aucun autre ne doit manquer de jeton.
                        self.fail(f"formulaire POST sans jeton CSRF sur {address}")

    def test_l_aide_est_reliee_au_champ(self):
        page = inspect(self.client.get(url("weekly_add", self.teacher.pk)))
        described = " ".join(page.aria_describedby)
        self.assertIn("aide-end_time", described)
        self.assertIn("aide-end_time", page.ids)

    def test_le_champ_date_et_le_champ_heure_sont_separes(self):
        response = self.client.get(url("closure_add", self.teacher.pk))
        self.assertContains(response, 'type="date"')
        self.assertContains(response, 'type="time"')
        self.assertNotContains(response, "datetime-local")

    def test_les_pages_ne_sont_jamais_mises_en_cache(self):
        self.assertEqual(self.client.get(main_url(self.teacher))["Cache-Control"], "no-store")

    def test_politique_de_securite_du_contenu(self):
        policy = self.client.get(main_url(self.teacher))["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", policy)

    def test_le_titre_de_la_page_signale_une_erreur(self):
        bad = {"weekday": 1, "start_time": "16:00", "end_time": "15:00"}
        response = self.client.post(url("weekly_add", self.teacher.pk), bad)
        self.assertIn("<title>Erreur&nbsp;: ", response.content.decode())
        response = self.client.get(url("weekly_add", self.teacher.pk))
        self.assertNotIn("<title>Erreur", response.content.decode())

    def test_les_messages_de_reussite_sont_affiches(self):
        response = self.client.post(
            url("weekly_add", self.teacher.pk),
            {"weekday": 4, "start_time": "09:00", "end_time": "10:00"},
            follow=True,
        )
        self.assertTrue(any("Horaires habituels ajoutés" in text for text in shown_messages(response)))
        self.assertContains(response, 'class="toast success"')
        self.assertContains(response, 'role="status"')

    def test_les_pages_de_refus_sont_dans_la_charte(self):
        reader = self.client_for(__import__("core.tests.factories", fromlist=["make_user"]).make_user())
        response = reader.get(main_url(self.teacher))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(inspect(response).h1, 1)
        self.assertIn("Accès refusé", page_text(response))

    def test_titre_de_la_page_vide(self):
        from core.tests.factories import make_user

        agent = make_user(role="professor", teacher=None)
        response = self.client_for(agent).get(main_url())
        self.assertEqual(inspect(response).h1, 1)


class QueryCountTests(AvailabilityTestCase):
    def count_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(main_url(self.teacher))
        self.assertEqual(response.status_code, 200)
        return len(queries)

    def test_le_nombre_de_requetes_ne_depend_pas_du_nombre_de_plages_ni_de_fermetures(self):
        day = future_day(1)
        self.count_queries()  # la première requête crée les paramètres du site : on ne la compte pas
        few = self.count_queries()
        for i in range(8):
            WeeklyAvailability.objects.create(
                teacher=self.teacher, weekday=i % 7, start_time=dt.time(6 + i), end_time=dt.time(7 + i)
            )
            self.make_opening(self.teacher, day=day + dt.timedelta(days=i + 3))
            closed_day = day + dt.timedelta(days=i * 2)
            self.make_closure(self.teacher, paris(closed_day, 8), paris(closed_day, 9))
            make_booking(self.teacher, paris(day, 8 + i))
        many = self.count_queries()
        self.assertEqual(few, many)
        self.assertLess(many, 30)
