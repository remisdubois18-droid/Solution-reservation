"""Agenda hebdomadaire : navigation, filtres, annulations, droits, performance (EF-11, EF-12)."""

import datetime as dt
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core import timeutils
from core.models import Booking, StaffUser
from core.permissions import PermissionSnapshot
from staff.tests.helpers import FAMILY_EMAIL, FAMILY_PHONE, FAR_MONDAY, StaffTestCase, far


class AgendaNavigationTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.admin)

    def get(self, **query):
        return self.client.get(self.url("staff:agenda", **query))

    def test_sans_parametre_semaine_en_cours(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["monday"], timeutils.monday_of(timeutils.local_today()))

    def test_n_importe_quel_jour_de_la_semaine_se_cale_sur_le_lundi(self):
        for offset in range(7):
            day = FAR_MONDAY + dt.timedelta(days=offset)
            response = self.get(semaine=day.isoformat())
            self.assertEqual(response.context["monday"], FAR_MONDAY, day)
        self.assertContains(response, "Du 5 mars au 11 mars 2035")

    def test_liens_semaine_precedente_et_suivante(self):
        response = self.get(semaine="2035-03-07", prof="")
        self.assertEqual(response.context["previous_url"], "/gestion/agenda?semaine=2035-02-26&prof=")
        self.assertEqual(response.context["next_url"], "/gestion/agenda?semaine=2035-03-12&prof=")
        follow = self.client.get(response.context["next_url"])
        self.assertEqual(follow.context["monday"], dt.date(2035, 3, 12))

    def test_les_liens_de_navigation_conservent_les_filtres(self):
        response = self.get(semaine="2035-03-05", prof=str(self.alice.pk), annules="1", vue="liste")
        for key in ("previous_url", "next_url", "today_url"):
            url = response.context[key]
            self.assertIn(f"prof={self.alice.pk}", url)
            self.assertIn("annules=1", url)
            self.assertIn("vue=liste", url)

    def test_bouton_aujourd_hui(self):
        response = self.get(semaine="2035-03-05")
        today = timeutils.local_today()
        expected = timeutils.monday_of(today).isoformat()
        self.assertIn(f"semaine={expected}", response.context["today_url"])
        self.assertContains(response, "Aujourd'hui")

    def test_date_invalide_signalee_et_semaine_en_cours(self):
        for bad in ("pas-une-date", "2035-13-45", "0001-01-01", "9999-12-31"):
            response = self.get(semaine=bad)
            self.assertEqual(response.status_code, 200, bad)
            self.assertContains(response, "Cette date n&#x27;est pas valide")
            self.assertEqual(response.context["monday"], timeutils.monday_of(timeutils.local_today()))
            self.assertContains(response, 'id="error-summary"')

    def test_saisie_directe_d_une_date_francaise(self):
        response = self.get(semaine="07/03/2035")
        self.assertEqual(response.context["monday"], FAR_MONDAY)

    def test_staff_home_renvoie_vers_l_agenda(self):
        response = self.client.get(self.url("staff:home"))
        self.assertRedirects(response, self.url("staff:agenda"), fetch_redirect_response=False)


class AgendaContentTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.admin)
        self.b_alice = self.booking(self.alice, far(1, 14), student_first_name="Léa", student_last_name="Alicia")
        self.b_bruno = self.booking(self.bruno, far(1, 14, 15), student_first_name="Hugo", student_last_name="Brunel")
        self.week = {"semaine": FAR_MONDAY.isoformat(), "prof": ""}

    def get(self, **query):
        params = dict(self.week)
        params.update(query)
        return self.client.get(self.url("staff:agenda", **params))

    def test_affiche_les_rendez_vous_de_la_semaine(self):
        response = self.get()
        self.assertContains(response, "Léa Alicia")
        self.assertContains(response, "Hugo Brunel")
        self.assertContains(response, "2 rendez-vous affichés")
        self.assertContains(response, "14:00 – 14:30")
        self.assertContains(response, "Alice Martin")
        self.assertContains(response, "Bruno Durand")

    def test_statut_sur_la_premiere_ligne_du_rendez_vous(self):
        """Audit ui-accessibilite#10 : dans la case d'un rendez-vous de 30 minutes, la dernière ligne (le statut) était
        coupée. Le statut est maintenant dans la première ligne, à côté de l'heure ; l'heure de fin s'efface seulement
        si elle ne tient pas à côté du statut, et reste dans l'info-bulle et le nom lu par les lecteurs d'écran."""
        html = self.get().content.decode()
        event = re.search(r'<a class="agenda-event .*?</a>', html, re.S).group(0)
        head = re.search(r'<span class="event-head">(.*?)</span></span>\s*<strong>', event, re.S)
        self.assertIsNotNone(head, event)
        self.assertIn('<span class="event-time">14:00<span class="event-end"> – 14:30</span></span>', event)
        self.assertIn('<span class="event-status">À venir</span>', head.group(0))
        self.assertLess(event.index("event-status"), event.index("<strong>"))
        # Nom lu : le texte visible de la case, puis les précisions (constat ACC-02, staff/tests/test_agenda_nom_lu.py).
        self.assertNotIn("aria-label=", event.split(">", 1)[0])
        self.assertIn('title="14:00 – 14:30 · ', event)

    def test_statut_en_attente_abrege_dans_la_case(self):
        """Relecture 1 : « En attente de confirmation » était coupé (« En attente de co… ») dans une case de la vue
        Semaine. La case écrit « En attente » ; le libellé complet reste dans l'info-bulle, le nom lu par les lecteurs
        d'écran et la vue Liste."""
        Booking.objects.filter(pk=self.b_alice.pk).update(
            status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(days=2)
        )
        html = self.get().content.decode()
        event = next(match for match in re.findall(r'<a class="agenda-event .*?</a>', html, re.S) if "Alicia" in match)
        self.assertIn('<span class="event-status">En attente</span>', event)
        self.assertRegex(event, r'title="[^"]*· En attente de confirmation"')
        # Nom lu : le texte visible, puis le statut complet dans les précisions (constat ACC-02).
        self.assertIn('<span class="sr-only"> · statut\u00a0: en attente de confirmation</span>', event)
        list_part = html[html.index('class="agenda-day-list"') :]
        self.assertIn(">En attente de confirmation</span>", list_part)
        # Les autres statuts gardent leur libellé.
        other = next(match for match in re.findall(r'<a class="agenda-event .*?</a>', html, re.S) if "Brunel" in match)
        self.assertIn('<span class="event-status">À venir</span>', other)

    def test_heure_de_fin_gardee_quand_elle_tient(self):
        """Relecture 1 : l'heure de fin était cachée dans toute case de moins de 180 px de large et 100 px de haut,
        c'est-à-dire presque toujours pour un rendez-vous de 30 minutes. Elle prend maintenant la place qui reste sur
        la première ligne (base 0, jamais plus large que son texte) et ne s'efface que si cette place manque ;
        mesuré dans le navigateur de 1060 à 1920 px, avec et sans l'espacement de texte agrandi."""
        css = (Path(settings.BASE_DIR) / "staff" / "static" / "staff" / "staff.css").read_text(encoding="utf-8")
        self.assertNotIn("@container", css)
        rule = re.search(r"\.agenda-event \.event-end \{(.*?)\}", css, re.S).group(1)
        for declaration in ("flex:1 1 0;", "min-width:0;", "max-width:max-content;", "height:1lh;", "overflow:hidden;"):
            self.assertIn(declaration, rule)
        self.assertNotIn("display:none", rule)

    def test_compteur_au_singulier(self):
        response = self.get(prof=str(self.alice.pk))
        self.assertContains(response, "1 rendez-vous affiché<")

    def test_jours_sans_rendez_vous_affichent_0_rdv(self):
        response = self.get()
        self.assertContains(response, "<small>0 rendez-vous</small>", count=6)  # 6 jours vides, grille
        self.assertContains(response, 'class="count-pill">0 rendez-vous<', count=6)  # et liste
        self.assertContains(response, "<small>2 rendez-vous</small>", count=1)
        self.assertContains(response, 'class="count-pill">2 rendez-vous<', count=1)

    def test_semaine_sans_rendez_vous(self):
        response = self.get(semaine="2035-06-04")
        self.assertContains(response, "Aucun rendez-vous cette semaine")
        self.assertContains(response, "0 rendez-vous affiché")

    def test_rendez_vous_simultanes_ne_se_masquent_pas(self):
        response = self.get()
        grid_events = response.context["grid"].days[1].events
        self.assertEqual(len(grid_events), 2)
        self.assertEqual({e.lanes for e in grid_events}, {2})
        self.assertNotEqual(grid_events[0].lane, grid_events[1].lane)

    def test_couleur_et_nom_du_professeur_jamais_la_couleur_seule(self):
        response = self.get()
        html = self.html(response)
        # Chantier F (CSP sans attribut style) : la couleur est dans la feuille des couleurs, la page pose la classe.
        css = self.client.get("/couleurs-professeurs.css").content.decode()
        self.assertIn(f".teacher-color-{self.alice.pk}{{--teacher-color:#2a6f97;", css)
        self.assertIn(f".teacher-color-{self.bruno.pk}{{--teacher-color:#b5651d;", css)
        for teacher in (self.alice, self.bruno):
            self.assertRegex(html, rf'class="agenda-event [^"]*\bteacher-color-{teacher.pk}\b')
        self.assertRegex(html, r'class="event-teacher">Alice Martin<')
        self.assertContains(response, "Légende des professeurs")

    def test_statuts_affiches(self):
        past = self.past_booking(self.alice, student_first_name="Passé", student_last_name="Sansstatut")
        attended = self.booking(
            self.bruno, timeutils.now() - dt.timedelta(days=4), status=Booking.Status.ATTENDED, student_last_name="Venu"
        )
        absent = self.booking(
            self.bruno, timeutils.now() - dt.timedelta(days=5), status=Booking.Status.ABSENT, student_last_name="Parti"
        )
        monday = timeutils.monday_of(timeutils.local_today() - dt.timedelta(days=3))
        response = self.client.get(self.url("staff:agenda", semaine=monday.isoformat(), prof="", annules="1"))
        html = self.html(response)
        self.assertContains(response, "À renseigner")
        self.assertIn("status-badge unrecorded", html)
        # Les trois rendez-vous passés tombent selon les jours dans la semaine en cours ou la précédente.
        statuses = set()
        for delta in (0, -7):
            r = self.client.get(
                self.url("staff:agenda", semaine=(monday + dt.timedelta(days=delta)).isoformat(), prof="")
            )
            statuses |= set(re.findall(r'class="status-badge (\w+)"', self.html(r)))
        self.assertTrue({"unrecorded", "attended", "absent"} <= statuses, statuses)
        self.assertEqual(self.refresh(past).status, Booking.Status.CONFIRMED)
        del attended, absent

    def test_annulations_masquees_par_defaut(self):
        cancelled = self.booking(
            self.alice,
            far(2, 10),
            status=Booking.Status.CANCELLED,
            student_last_name="Annulée",
            student_first_name="Zoé",
        )
        response = self.get()
        self.assertNotContains(response, "Zoé Annulée")
        self.assertContains(response, "2 rendez-vous affichés")
        self.assertContains(response, "Les annulations sont masquées")
        del cancelled

    def test_annulations_affichees_sur_demande(self):
        self.booking(
            self.alice,
            far(2, 10),
            status=Booking.Status.CANCELLED,
            student_last_name="Annulée",
            student_first_name="Zoé",
        )
        response = self.get(annules="1")
        self.assertContains(response, "Zoé Annulée")
        self.assertContains(response, "3 rendez-vous affichés")
        self.assertContains(response, "is-cancelled")
        self.assertContains(response, 'class="event-status">Annulé<')
        # Audit du 27 novembre 2026 : le choix passe par un lien des autres actions (plus de case dans la barre) ; le
        # formulaire des filtres le garde.
        self.assertContains(response, "Les annulations sont affichées.")
        self.assertContains(response, "Masquer les annulations</a>")
        self.assertContains(response, '<input type="hidden" name="annules" value="1">')
        self.assertNotIn("annules=", response.context["cancelled_toggle_url"])

    def test_annules_0_ne_coche_pas_la_case(self):
        self.booking(self.alice, far(2, 10), status=Booking.Status.CANCELLED, student_last_name="Annulée")
        response = self.get(annules="0")
        self.assertNotContains(response, "Annulée")

    def test_filtre_par_professeur(self):
        response = self.get(prof=str(self.bruno.pk))
        self.assertContains(response, "Hugo Brunel")
        self.assertNotContains(response, "Léa Alicia")
        self.assertContains(response, f'<option value="{self.bruno.pk}" selected>')

    def test_filtre_professeur_inconnu_ignore_avec_erreur(self):
        response = self.get(prof="99999")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce professeur n&#x27;est pas disponible")
        self.assertContains(response, "Léa Alicia")
        response = self.get(prof="abc")
        self.assertEqual(response.status_code, 200)

    def test_vue_liste(self):
        response = self.get(vue="liste")
        self.assertContains(response, "agenda-as-list")
        response = self.get(vue="semaine")
        self.assertNotContains(response, "agenda-as-list")

    def test_les_deux_rendus_sont_dans_la_page(self):
        response = self.get()
        self.assertContains(response, "agenda-scroll")
        self.assertContains(response, "agenda-day-list")
        self.assertContains(response, "agenda-list-event", count=2 + 0 * 1)  # 2 rendez-vous (classe sur chaque lien)

    def test_chaque_rendez_vous_est_un_lien_vers_le_detail(self):
        response = self.get()
        self.assertContains(response, f'href="/gestion/reservations/{self.b_alice.pk}/?next=')
        self.assertContains(response, "data-booking-link")
        self.assertContains(response, '<dialog id="app-dialog"')

    def test_le_lien_de_detail_memorise_l_agenda_pour_le_retour(self):
        response = self.get(prof="")
        self.assertIn("next=%2Fgestion%2Fagenda%3Fsemaine%3D2035-03-05%26prof%3D", response.context["next_qs"])

    def test_l_agenda_n_affiche_aucune_coordonnee(self):
        response = self.get()
        self.assertNotContains(response, FAMILY_EMAIL)
        self.assertNotContains(response, FAMILY_PHONE)

    def test_jour_courant_marque(self):
        today = timeutils.local_today()
        self.booking(self.alice, timeutils.aware(today, dt.time(10, 0)), student_last_name="Aujourdhui")
        response = self.client.get(self.url("staff:agenda", semaine=today.isoformat(), prof=""))
        self.assertContains(response, "agenda-today")
        self.assertContains(response, 'aria-current="date"')

    def test_texte_saisi_est_echappe(self):
        self.booking(self.alice, far(3, 10), student_last_name="<script>alert(1)</script>", student_first_name="Eve")
        response = self.get()
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")


class AgendaChangementHeureTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.admin)

    def test_dimanche_du_changement_d_heure(self):
        sunday = dt.date(2035, 3, 25)
        self.booking(self.alice, timeutils.aware(sunday, dt.time(10, 0)), student_last_name="Dimanche")
        monday_after = sunday + dt.timedelta(days=1)
        self.booking(self.alice, timeutils.aware(monday_after, dt.time(0, 30)), student_last_name="Lendemain")
        response = self.client.get(self.url("staff:agenda", semaine="2035-03-21", prof=""))
        sunday_events = response.context["grid"].days[6].events
        self.assertEqual([e.row.student_name for e in sunday_events], ["Léa Dimanche"])
        self.assertEqual(sunday_events[0].start_minute, 600)
        next_week = self.client.get(self.url("staff:agenda", semaine="2035-03-26", prof=""))
        self.assertEqual([e.row.student_name for e in next_week.context["grid"].days[0].events], ["Léa Lendemain"])

    def test_dimanche_de_fin_d_heure_d_ete(self):
        sunday = dt.date(2035, 10, 28)
        self.booking(self.alice, timeutils.aware(sunday, dt.time(23, 30)), student_last_name="Tard")
        response = self.client.get(self.url("staff:agenda", semaine="2035-10-24", prof=""))
        self.assertEqual(len(response.context["grid"].days[6].events), 1)
        self.assertEqual(response.context["grid"].event_count, 1)


class AgendaDroitsTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.b_alice = self.booking(self.alice, far(1, 14), student_last_name="Alicia", student_first_name="Léa")
        self.b_bruno = self.booking(self.bruno, far(1, 14, 15), student_last_name="Brunel", student_first_name="Hugo")
        self.b_carla = self.booking(self.carla, far(2, 10), student_last_name="Carlin", student_first_name="Eva")
        self.week = {"semaine": FAR_MONDAY.isoformat()}

    def agenda(self, user, **query):
        self.login(user)
        params = dict(self.week)
        params.update(query)
        return self.client.get(self.url("staff:agenda", **params))

    def shown(self, response):
        return {e.row.pk for day in response.context["grid"].days for e in day.events}

    def test_lecteur_voit_tous_les_professeurs(self):
        response = self.agenda(self.reader, prof="")
        self.assertEqual(self.shown(response), {self.b_alice.pk, self.b_bruno.pk, self.b_carla.pk})

    def test_lecteur_au_perimetre_restreint_ne_voit_que_son_perimetre(self):
        response = self.agenda(self.reader_alice, prof="")
        self.assertEqual(self.shown(response), {self.b_alice.pk})
        self.assertNotContains(response, "Brunel")
        self.assertNotContains(response, "Bruno Durand")
        self.assertNotContains(response, "Carla Petit")

    def test_filtre_force_sur_un_professeur_hors_perimetre_refuse(self):
        response = self.agenda(self.manager_alice, prof=str(self.bruno.pk))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Brunel")
        self.assertContains(response, "Ce professeur n&#x27;est pas disponible")
        # Le menu ne propose que les professeurs visibles.
        self.assertNotContains(response, f'value="{self.bruno.pk}"')
        self.assertContains(response, f'value="{self.alice.pk}"')

    def test_professeur_arrive_sur_son_propre_agenda(self):
        response = self.agenda(self.prof_bruno)
        self.assertEqual(response.context["selected_teacher"], self.bruno.pk)
        self.assertEqual(self.shown(response), {self.b_bruno.pk})
        self.assertContains(response, f'<option value="{self.bruno.pk}" selected>')

    def test_professeur_peut_choisir_tous_les_professeurs(self):
        response = self.agenda(self.prof_bruno, prof="")
        self.assertIsNone(response.context["selected_teacher"])
        self.assertEqual(self.shown(response), {self.b_alice.pk, self.b_bruno.pk, self.b_carla.pk})

    def test_professeur_consulte_l_agenda_d_un_collegue(self):
        response = self.agenda(self.prof_bruno, prof=str(self.alice.pk))
        self.assertEqual(self.shown(response), {self.b_alice.pk})

    def test_accueil_d_un_professeur_arrive_sur_son_agenda(self):
        self.login(self.prof_alice)
        response = self.client.get(self.url("staff:home"), follow=True)
        self.assertEqual(response.context["selected_teacher"], self.alice.pk)

    def test_accueil_des_autres_roles_tous_les_professeurs(self):
        for user in (self.admin, self.manager, self.reader):
            self.login(user)
            response = self.client.get(self.url("staff:home"), follow=True)
            self.assertIsNone(response.context["selected_teacher"], user.role)

    def test_gestionnaire_et_administrateur_voient_tout(self):
        for user in (self.admin, self.manager):
            response = self.agenda(user, prof="")
            self.assertEqual(len(self.shown(response)), 3, user.role)

    def test_aucune_coordonnee_dans_l_agenda_meme_pour_un_administrateur(self):
        response = self.agenda(self.admin, prof="")
        self.assertNotContains(response, FAMILY_EMAIL)
        self.assertNotContains(response, FAMILY_PHONE)

    def test_lien_mes_notifications_pour_les_professeurs_seulement(self):
        self.assertContains(self.agenda(self.prof_alice), "Mes notifications")
        self.assertNotContains(self.agenda(self.admin), "Mes notifications")
        self.assertNotContains(self.agenda(self.reader), "Mes notifications")

    def test_bouton_nouveau_rendez_vous_selon_les_droits(self):
        self.assertContains(self.agenda(self.manager), "Nouveau rendez-vous")
        self.assertContains(self.agenda(self.prof_alice), "Nouveau rendez-vous")
        # Version 0.7.0-rc3 : tout compte qui consulte un agenda peut y saisir un rendez-vous sur un créneau libre.
        self.assertContains(self.agenda(self.reader), "Nouveau rendez-vous")
        self.assertContains(self.agenda(self.reader_contacts), "Nouveau rendez-vous")


class AgendaPerformanceTests(StaffTestCase):
    def count_queries(self, user, **query):
        self.login(user)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url("staff:agenda", **query))
        self.assertEqual(response.status_code, 200)
        return len(queries)

    def test_nombre_de_requetes_independant_du_nombre_de_rendez_vous(self):
        self.booking(self.alice, far(1, 8))
        # Première requête « à blanc » : elle crée les paramètres du site, ce que les suivantes n'ont plus à faire.
        self.count_queries(self.admin, semaine=FAR_MONDAY.isoformat(), prof="")
        few = self.count_queries(self.admin, semaine=FAR_MONDAY.isoformat(), prof="")
        for index in range(30):
            teacher = (self.alice, self.bruno, self.carla)[index % 3]
            day = (1, 1, 3)[index % 3]
            start = far(day, 9, 0) + dt.timedelta(minutes=30 * (index // 3))
            self.booking(teacher, start, student_last_name=f"Nom{index}")
        many = self.count_queries(self.admin, semaine=FAR_MONDAY.isoformat(), prof="")
        self.assertEqual(few, many)
        self.assertLessEqual(many, 14)

    def test_requetes_constantes_pour_chaque_role(self):
        for index in range(12):
            self.booking(self.alice if index % 2 else self.bruno, far(1, 9) + dt.timedelta(minutes=30 * index))
        for user in (self.admin, self.manager, self.manager_alice, self.reader, self.prof_alice, self.prof_carla):
            count = self.count_queries(user, semaine=FAR_MONDAY.isoformat(), prof="")
            # 15 : la première page crée les paramètres du site, et chaque page lit l'affichage choisi par l'agent
            # (« Personnaliser mon agenda ») en une requête ; 16 : une de plus pour les couleurs des catégories qu'il a
            # choisies pour lui seul ; 17 : une de plus pour la cloche des rappels (version 0.6.2).
            self.assertLessEqual(count, 17, user.role)

    def test_un_seul_calcul_de_droits_par_requete(self):
        self.login(self.admin)
        with mock.patch("staff.common.PermissionSnapshot", wraps=PermissionSnapshot) as snap:
            self.client.get(self.url("staff:agenda"))
        self.assertEqual(snap.call_count, 1)


class AgendaParametresInattendusTests(StaffTestCase):
    def test_vue_inconnue_revient_a_la_semaine_sans_erreur(self):
        self.booking()
        self.login(self.admin)
        response = self.client.get(
            self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof="", vue="n'importe quoi")
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["mode"], "semaine")
        self.assertNotContains(response, 'id="error-summary"')
        self.assertNotContains(response, "agenda-as-list")

    def test_parametres_multiples_ou_exotiques(self):
        self.login(self.admin)
        for query in (
            "semaine=2035-03-05&semaine=2035-03-12",
            "prof=1&prof=2&prof=",
            "prof[]=1",
            "annules=1&annules=0",
            "semaine=%00",
            "prof=%00",
            "vue=%00",
            "semaine=" + "9" * 5000,
        ):
            response = self.client.get(self.url("staff:agenda") + "?" + query)
            self.assertEqual(response.status_code, 200, query)


class AgendaProfesseurLimiteTests(StaffTestCase):
    """Un professeur limité à son agenda ne voit ni les rendez-vous ni le nom des autres professeurs."""

    def test_agenda_et_liste_limites_a_son_agenda(self):
        from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

        own = make_teacher("Alice Martin")
        other = make_teacher("Bruno Petit")
        user = make_user(role=StaffUser.Role.PROFESSOR, teacher=own, contacts="own", all_teachers=False)
        start = next_weekday(1).replace(hour=14, minute=0)
        make_booking(own, start, student_last_name="Elevedalice")
        make_booking(other, start, student_last_name="Elevedebruno")
        self.login(user)
        week = {"semaine": timeutils.local_today(start).isoformat()}
        for name, params in (("staff:agenda", week), ("staff:bookings", {})):
            with self.subTest(name):
                html = self.client.get(reverse(name), params).content.decode()
                self.assertIn("Elevedalice", html)
                self.assertNotIn("Bruno Petit", html)
                self.assertNotIn("Elevedebruno", html)
        response = self.client.get(reverse("staff:agenda"), {**week, "prof": other.pk})
        self.assertNotIn("Elevedebruno", response.content.decode())
