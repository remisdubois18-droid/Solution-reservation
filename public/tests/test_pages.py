"""Accueil (choix du professeur) et disponibilités : EF-01, EF-02."""

import datetime as dt
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from core import timeutils
from core.models import SiteSettings, Teacher, WeeklyAvailability
from core.tests.factories import make_booking, make_teacher
from public import planning

from .helpers import PublicTestCase, day_of, monday_iso, parse, slot_hrefs, slot_starts


class PageChecks:
    """Tests communs à la page autonome et à la version intégrable."""

    # --- Accueil : choix du professeur (EF-01) ------------------------------------------------

    def test_un_seul_professeur_passe_directement_aux_disponibilites(self):
        response = self.client.get(self.url("/"))
        self.assertRedirects(
            response, self.url(f"/professeur/{self.teacher.pk}/"), fetch_redirect_response=False
        )

    def test_plusieurs_professeurs_sont_listes(self):
        other = make_teacher("Bruno Durand", discipline="Violon", color="#2c6e49")
        response = self.client.get(self.url("/"))
        self.assertEqual(response.status_code, 200)
        page = parse(response)
        hrefs = [href for href, _ in page.links]
        self.assertIn(self.url(f"/professeur/{self.teacher.pk}/"), hrefs)
        self.assertIn(self.url(f"/professeur/{other.pk}/"), hrefs)
        self.assertContains(response, "Alice Martin")
        self.assertContains(response, "Bruno Durand")
        # Initiales, discipline et couleur du professeur.
        self.assertContains(response, ">AM<")
        self.assertContains(response, ">BD<")
        self.assertContains(response, "Violon")
        # Chantier F (CSP sans attribut style) : la couleur est dans la feuille des couleurs, la page pose la classe.
        self.assertRegex(response.content.decode(), rf'class="avatar avatar-teacher teacher-color-{other.pk}"')
        self.assertContains(self.client.get("/couleurs-professeurs.css"), f".teacher-color-{other.pk}{{--teacher-color:#2c6e49;")
        # Aucune coordonnée à cette étape.
        self.assertNotContains(response, "@example.invalid")

    def test_seuls_les_professeurs_actifs_sont_proposes(self):
        make_teacher("Bruno Durand")
        make_teacher("Claire Petit", active=False)
        response = self.client.get(self.url("/"))
        self.assertContains(response, "Alice Martin")
        self.assertContains(response, "Bruno Durand")
        self.assertNotContains(response, "Claire Petit")

    def test_un_seul_professeur_actif_parmi_plusieurs(self):
        Teacher.objects.filter(pk=self.teacher.pk).update(active=False)
        only = make_teacher("Bruno Durand")
        response = self.client.get(self.url("/"))
        self.assertRedirects(response, self.url(f"/professeur/{only.pk}/"), fetch_redirect_response=False)

    def test_aucun_professeur(self):
        Teacher.objects.all().update(active=False)
        SiteSettings.objects.filter(pk=1).update(contact_phone="04 70 00 00 00", contact_email="contact@exemple.fr")
        response = self.client.get(self.url("/"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aucun professeur disponible")
        self.assertContains(response, "Pour organiser votre rendez-vous, contactez le conservatoire")
        self.assertContains(response, "tel:0470000000")
        self.assertContains(response, "mailto:contact@exemple.fr")

    def test_ordre_d_affichage_des_professeurs(self):
        make_teacher("Zoé Zimmer", position=0)
        make_teacher("Aline Adam", position=5)
        Teacher.objects.filter(pk=self.teacher.pk).update(position=1)
        names = [name for name in ("Zoé Zimmer", "Alice Martin", "Aline Adam")]
        html = self.client.get(self.url("/")).content.decode()
        self.assertEqual(sorted(names, key=html.index), names)

    def test_etapes_et_aria_current(self):
        make_teacher("Bruno Durand")
        home = parse(self.client.get(self.url("/")))
        self.assertEqual(len(home.aria_current), 1)
        self.assertEqual(home.aria_current[0][1]["aria-current"], "step")
        self.assertIn("Étape 1 sur 4", home.text)
        availability = parse(self.client.get(self.url(f"/professeur/{self.teacher.pk}/")))
        self.assertIn("Étape 2 sur 4", availability.text)
        for label in ("Professeur", "Disponibilités", "L'élève", "Réservation"):
            self.assertIn(label, availability.text)

    # --- Disponibilités : semaine, jours, créneaux (EF-02) -------------------------------------

    def availability(self, **params):
        return self.client.get(self.url(f"/professeur/{self.teacher.pk}/"), params)

    def week_of_tuesday(self, **extra):
        params = {"semaine": monday_iso(self.tuesday)}
        params.update(extra)
        return self.availability(**params)

    def test_semaine_avec_creneaux_et_choix_du_jour(self):
        response = self.week_of_tuesday(jour=day_of(self.tuesday).isoformat())
        self.assertEqual(response.status_code, 200)
        text = parse(response).text
        self.assertIn("Semaine du ", text)
        self.assertIn("6 créneaux libres", text)  # mardi 14 h → 17 h par pas de 30 min
        self.assertIn("6 créneaux libres · 30 min", text)
        starts = slot_starts(response)
        self.assertEqual(len(starts), 6)
        self.assertEqual(starts[0], self.slot(14, 0).isoformat())
        self.assertEqual(starts[-1], self.slot(16, 30).isoformat())
        # Heure de début – fin affichée pour chaque créneau, et chaque créneau est un lien.
        self.assertIn("14:00", text)
        self.assertIn("– 14:30", text)
        self.assertIn("16:30", text)
        self.assertIn("– 17:00", text)
        for href in slot_hrefs(response):
            self.assertTrue(href.startswith(self.url(f"/professeur/{self.teacher.pk}/reserver/?debut=")))

    def test_le_premier_jour_avec_creneaux_est_choisi_par_defaut(self):
        response = self.week_of_tuesday()
        self.assertEqual(len(slot_starts(response)), 6)

    def test_les_liens_de_jour_ne_modifient_rien_et_gardent_la_semaine(self):
        response = self.week_of_tuesday()
        day_links = [
            href for href, attrs in parse(response).links
            if "jour=" in href and "semaine=" in href and "/reserver/" not in href
        ]
        self.assertEqual(len(day_links), 1)  # un seul jour a des créneaux (le mardi)
        query = parse_qs(urlsplit(day_links[0]).query)
        self.assertEqual(query["semaine"], [monday_iso(self.tuesday)])
        self.assertEqual(query["jour"], [day_of(self.tuesday).isoformat()])
        self.assertTrue(day_links[0].endswith("#creneaux"))

    def test_les_jours_sans_creneau_ne_sont_pas_des_liens(self):
        text = parse(self.week_of_tuesday()).text
        self.assertIn("aucun créneau libre", text)
        self.assertIn("(aujourd'hui)", parse(self.availability()).text)

    def test_un_creneau_reserve_n_est_plus_propose(self):
        make_booking(self.teacher, self.slot(14, 30), email="zoe.zephyr@example.invalid", student_last_name="Zéphyr")
        response = self.week_of_tuesday()
        self.assertEqual(len(slot_starts(response)), 5)
        self.assertNotIn(self.slot(14, 30).isoformat(), slot_starts(response))
        self.assertIn("5 créneaux libres", parse(response).text)
        self.assertNotContains(response, "Zéphyr")
        self.assertNotContains(response, "zoe.zephyr")

    def test_un_rendez_vous_annule_libere_le_creneau(self):
        make_booking(self.teacher, self.slot(14, 30), status="cancelled")
        self.assertEqual(len(slot_starts(self.week_of_tuesday())), 6)

    def test_semaine_sans_creneau_propose_la_prochaine_semaine_avec_creneaux(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(valid_from=day_of(self.tuesday))
        response = self.availability()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aucun créneau disponible cette semaine")
        self.assertEqual(slot_starts(response), [])
        link = [href for href, _ in parse(response).links if monday_iso(self.tuesday) in href]
        self.assertTrue(link, "lien vers la semaine suivante qui a des créneaux")
        follow = self.client.get(link[0])
        self.assertEqual(len(slot_starts(follow)), 6)

    def test_aucun_creneau_nulle_part(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).delete()
        SiteSettings.objects.filter(pk=1).update(contact_phone="04 70 00 00 00")
        response = self.availability()
        self.assertContains(response, "Aucun créneau disponible cette semaine")
        self.assertShows(response, "Aucun créneau n'est ouvert pour le moment")
        self.assertContains(response, "tel:0470000000")

    def test_semaine_precedente_desactivee_sur_la_semaine_courante(self):
        response = self.availability()
        page = parse(response)
        # « Semaine précédente » et « Cette semaine » sont des boutons désactivés, pas des liens.
        self.assertEqual(len([attrs for attrs in page.buttons if "disabled" in attrs]), 2)
        previous = (timeutils.monday_of(timeutils.local_today()) - dt.timedelta(days=7)).isoformat()
        self.assertFalse([href for href, _ in page.links if f"semaine={previous}" in href])
        self.assertContains(response, "Semaine précédente")
        self.assertContains(response, "Semaine suivante")

    def test_navigation_precedent_suivant_cette_semaine(self):
        response = self.week_of_tuesday()
        hrefs = [href for href, _ in parse(response).links]
        monday = timeutils.monday_of(day_of(self.tuesday))
        base = self.url(f"/professeur/{self.teacher.pk}/")
        self.assertIn(f"{base}?semaine={(monday - dt.timedelta(days=7)).isoformat()}", hrefs)
        self.assertIn(f"{base}?semaine={(monday + dt.timedelta(days=7)).isoformat()}", hrefs)
        self.assertIn(self.url(f"/professeur/{self.teacher.pk}/"), hrefs)  # « Cette semaine »

    def test_la_derniere_semaine_reservable_n_a_pas_de_suivante(self):
        SiteSettings.objects.filter(pk=1).update(booking_horizon_days=10)
        last_day = timeutils.local_today() + dt.timedelta(days=10)
        response = self.availability(semaine=timeutils.monday_of(last_day).isoformat())
        page = parse(response)
        # Seul « Semaine suivante » est désactivé : aucun lien ne mène au-delà de l'horizon.
        self.assertEqual(len([attrs for attrs in page.buttons if "disabled" in attrs]), 1)
        next_monday = timeutils.monday_of(last_day) + dt.timedelta(days=7)
        self.assertFalse([href for href, _ in page.links if next_monday.isoformat() in href])

    def test_rien_au_dela_de_l_horizon(self):
        teacher = make_teacher("Daniel Roux", windows=tuple((day, "09:00", "10:00") for day in range(7)))
        SiteSettings.objects.filter(pk=1).update(booking_horizon_days=10)
        last_day = timeutils.local_today() + dt.timedelta(days=10)
        response = self.client.get(
            self.url(f"/professeur/{teacher.pk}/"), {"semaine": timeutils.monday_of(last_day).isoformat()}
        )
        for start in slot_starts(response):
            self.assertLessEqual(timeutils.to_local(dt.datetime.fromisoformat(start)).date(), last_day)

    def test_rien_avant_aujourd_hui(self):
        # Heure figée, un mercredi à 10 h 17 : le résultat ne dépend plus du moment où le test tourne. Avant
        # (constat qualite-code-performance#5), le dimanche après 23 h la semaine en cours n'avait plus de créneau
        # et le test échouait alors que la page était juste.
        teacher = make_teacher("Daniel Roux", windows=tuple((day, "00:00", "23:30") for day in range(7)))
        wednesday = dt.date(2026, 11, 4)
        now = timeutils.aware(wednesday, dt.time(10, 17))
        with mock.patch.object(timeutils, "now", return_value=now):
            response = self.client.get(self.url(f"/professeur/{teacher.pk}/"))
        starts = [dt.datetime.fromisoformat(start) for start in slot_starts(response)]
        self.assertTrue(starts)
        for start in starts:
            self.assertGreater(start, now)
        # Le jour même, les créneaux déjà passés (0 h à 10 h) ne sont pas proposés ; ceux de l'après-midi le sont.
        today = [start for start in starts if timeutils.to_local(start).date() == wednesday]
        self.assertEqual(min(today), timeutils.aware(wednesday, dt.time(10, 30)))
        self.assertNotIn(timeutils.aware(wednesday, dt.time(10, 0)), starts)

    def test_dimanche_soir_la_semaine_suivante_est_proposee(self):
        # Le dimanche après le dernier créneau (23 h), la semaine en cours est terminée : la page le dit et mène à la
        # semaine suivante, sans proposer de créneau passé.
        teacher = make_teacher("Daniel Roux", windows=tuple((day, "00:00", "23:30") for day in range(7)))
        sunday = dt.date(2026, 11, 8)
        with mock.patch.object(timeutils, "now", return_value=timeutils.aware(sunday, dt.time(23, 50))):
            response = self.client.get(self.url(f"/professeur/{teacher.pk}/"))
        self.assertEqual(slot_starts(response), [])
        self.assertContains(response, "Aucun créneau disponible cette semaine")
        next_monday = (sunday + dt.timedelta(days=1)).isoformat()
        self.assertTrue([href for href, _ in parse(response).links if f"semaine={next_monday}" in href])

    def test_semaine_passee_ramenee_a_la_semaine_courante(self):
        response = self.availability(semaine="2020-01-06")
        current = planning.week_label(timeutils.monday_of(timeutils.local_today()))
        self.assertContains(response, f"Semaine du {current}")

    def test_dates_saisies_a_la_main(self):
        label = f"{day_of(self.tuesday):%d/%m/%Y}"
        response = self.availability(jour=label)
        self.assertEqual(len(slot_starts(response)), 6)
        self.assertEqual(len(slot_starts(self.availability(jour=day_of(self.tuesday).isoformat()))), 6)

    def test_dates_incorrectes_ne_provoquent_pas_d_erreur(self):
        for params in (
            {"semaine": "bidon"}, {"jour": "bidon"}, {"semaine": "9999-12-31"}, {"jour": "0001-01-01"},
            {"semaine": "2026-02-30"}, {"jour": "31/02/2026"}, {"semaine": "x" * 500}, {"jour": ""},
            {"jour": "1/2/3/4"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.availability(**params).status_code, 200)

    def test_avis_quand_la_date_saisie_n_est_pas_affichable(self):
        self.assertShows(self.availability(jour="bidon"), "Cette date n'est pas reconnue")
        self.assertContains(self.availability(jour="2020-01-01"), "Cette date est passée")
        far = (timeutils.local_today() + dt.timedelta(days=900)).isoformat()
        self.assertShows(self.availability(jour=far), "Les réservations sont ouvertes jusqu'au")
        self.assertNotContains(self.week_of_tuesday(jour=day_of(self.tuesday).isoformat()), "inline-warning")

    def test_champ_de_date_borne_a_la_periode_reservable(self):
        response = self.availability()
        today = timeutils.local_today()
        html = response.content.decode()
        self.assertIn(f'min="{today.isoformat()}"', html)
        horizon = SiteSettings.load().booking_horizon_days
        self.assertIn(f'max="{(today + dt.timedelta(days=horizon)).isoformat()}"', html)

    def test_jour_choisi_sans_creneau(self):
        monday = timeutils.monday_of(day_of(self.tuesday))
        response = self.availability(semaine=monday.isoformat(), jour=(monday + dt.timedelta(days=2)).isoformat())
        self.assertContains(response, "Aucun créneau libre ce jour-là")

    def test_duree_du_professeur(self):
        Teacher.objects.filter(pk=self.teacher.pk).update(default_duration=45)
        response = self.week_of_tuesday()
        self.assertIn("45 min", parse(response).text)
        self.assertEqual(len(slot_starts(response)), 4)  # 14:00 – 17:00 par pas de 45 minutes

    def test_les_horaires_sont_en_heure_de_paris(self):
        text = parse(self.week_of_tuesday()).text
        self.assertIn("Heure de Paris", text)
        self.assertIn("14:00", text)


class StandalonePageTests(PageChecks, PublicTestCase):
    base = ""


class EmbedPageTests(PageChecks, PublicTestCase):
    base = "/integre"
