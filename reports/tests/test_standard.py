"""Exactitude des chiffres des rapports standard sur le jeu de données de référence (voir helpers.py)."""

import datetime as dt

from django.urls import reverse

from core.models import AvailabilityException
from reports.tests.helpers import PERIOD, ReportsTestCase, at, book, csv_lines


class PagesTests(ReportsTestCase):
    def test_accueil_liste_les_rapports_et_la_periode_par_defaut(self):
        response = self.get("home")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for slug in ("periode", "professeurs", "instruments", "presence", "annulations", "remplissage"):
            self.assertIn(reverse("reports:report", args=[slug]), html)
        form = response.context["form"]
        today = dt.date.today()
        self.assertEqual(form.cleaned_data["au"], today)
        # 30 derniers jours, aujourd'hui compris
        self.assertEqual(form.cleaned_data["du"], today - dt.timedelta(days=29))

    def test_chaque_rapport_repond_et_enonce_sa_definition(self):
        for slug in ("periode", "professeurs", "instruments", "presence", "annulations", "remplissage"):
            response = self.report(slug)
            self.assertEqual(response.status_code, 200, slug)
            self.assertContains(response, "Ce que ce rapport compte")
            self.assertContains(response, "<caption", msg_prefix=slug)

    def test_rapport_inconnu(self):
        self.assertEqual(self.client.get("/gestion/rapports/inconnu/").status_code, 404)

    def test_periode_invalide_affiche_un_resume_d_erreurs(self):
        response = self.report("professeurs", du="2026-04-30", au="2026-03-01")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "error-summary")
        self.assertNotIn("result", response.context)

    def test_date_illisible(self):
        response = self.report("professeurs", du="pas-une-date")
        self.assertContains(response, "error-summary")

    def test_periode_trop_longue_pour_le_remplissage(self):
        response = self.report("remplissage", du="2020-01-01", au="2026-04-30")
        self.assertContains(response, "ne peut pas dépasser 366 jours")


class ChiffresTests(ReportsTestCase):
    def test_par_professeur(self):
        rows, table = self.table_of(self.report("professeurs"))
        alice, bruno = rows["Alice Martin"], rows["Bruno Petit"]
        self.assertEqual((alice["total"], alice["attended"], alice["absent"], alice["unrecorded"]), (8, 5, 2, 1))
        self.assertEqual((bruno["total"], bruno["attended"], bruno["absent"], bruno["unrecorded"]), (2, 1, 1, 0))
        self.assertAlmostEqual(alice["rate"], 100 * 5 / 7)
        self.assertAlmostEqual(alice["hours"], 4.0)
        self.assertEqual(table.total["total"], 10)
        self.assertAlmostEqual(table.total["rate"], 100 * 6 / 9)
        self.assertAlmostEqual(table.total["hours"], 5.0)

    def test_par_instrument(self):
        rows, table = self.table_of(self.report("instruments"))
        self.assertEqual({label: row["total"] for label, row in rows.items()}, {"Violon": 6, "Piano": 2, "Flûte": 2})
        self.assertEqual(table.total["total"], 10)
        # Les plus fréquents d'abord.
        self.assertEqual([row["label"] for row in table.rows][0], "Violon")

    def test_le_rapport_par_classe_n_existe_plus(self):
        # La classe n'est plus demandée : l'ancienne adresse (favori) ramène à l'accueil, même période, avec un mot.
        query = "du=2026-03-01&au=2026-03-31"
        for name in ("reports:report", "reports:report_csv"):
            response = self.client.get(f"{reverse(name, args=['classes'])}?{query}")
            self.assertRedirects(response, f"{reverse('reports:home')}?{query}", fetch_redirect_response=False)
        page = self.client.get(f"{reverse('reports:report', args=['classes'])}?{query}", follow=True)
        self.assertContains(page, "n&#x27;existe plus")
        self.assertNotContains(page, 'href="/gestion/rapports/classes/')
        self.assertNotContains(self.client.get(reverse("reports:home")), "Par classe")

    def test_presence(self):
        response = self.report("presence")
        rows, table = self.table_of(response)
        self.assertEqual(
            (rows["Alice Martin"]["attended"], rows["Alice Martin"]["absent"], rows["Alice Martin"]["unrecorded"]),
            (5, 2, 1),
        )
        self.assertAlmostEqual(rows["Bruno Petit"]["rate"], 50.0)
        self.assertAlmostEqual(table.total["rate"], 100 * 6 / 9)
        kpis = {kpi.label: kpi.value for kpi in response.context["result"].kpis}
        self.assertEqual(kpis["Honorés"], "6")
        self.assertEqual(kpis["Absents"], "3")
        self.assertEqual(kpis["À renseigner"], "1")
        self.assertIn("66,7", kpis["Taux de présence"])

    def test_annulations(self):
        response = self.report("annulations")
        rows, table = self.table_of(response)
        alice, bruno = rows["Alice Martin"], rows["Bruno Petit"]
        self.assertEqual((alice["total"], alice["cancelled"], alice["by_family"], alice["by_staff"]), (9, 1, 1, 0))
        self.assertEqual((bruno["total"], bruno["cancelled"], bruno["by_family"], bruno["by_staff"]), (3, 1, 0, 1))
        self.assertEqual((table.total["total"], table.total["cancelled"]), (12, 2))
        self.assertAlmostEqual(table.total["rate"], 100 * 2 / 12)
        kpis = {kpi.label: kpi.value for kpi in response.context["result"].kpis}
        self.assertEqual(kpis["Annulés"], "2")
        self.assertIn("16,7", kpis["Taux d'annulation"])

    def test_chiffres_coherents_entre_les_pages(self):
        """Même définition de « rendez-vous compté » partout : le total est identique dans tous les rapports."""
        totals = {}
        for slug in ("periode", "professeurs", "instruments"):
            _, table = self.table_of(self.report(slug))
            totals[slug] = table.total["total"]
        self.assertEqual(set(totals.values()), {10}, totals)
        # Les annulés ne sont comptés que dans « Annulations » : 10 + 2 = 12 rendez-vous pris.
        _, cancellations = self.table_of(self.report("annulations"))
        self.assertEqual(cancellations.total["total"], totals["professeurs"] + cancellations.total["cancelled"])
        # Présence : honorés + absents + à renseigner + à venir = rendez-vous comptés.
        _, presence = self.table_of(self.report("presence"))
        self.assertEqual(presence.total["attended"] + presence.total["absent"] + presence.total["unrecorded"], 10)

    def test_filtre_professeur(self):
        rows, table = self.table_of(self.report("professeurs", prof=self.bruno.id))
        self.assertEqual(list(rows), ["Bruno Petit"])
        self.assertEqual(table.total["total"], 2)

    def test_periode_etroite(self):
        _, table = self.table_of(self.report("professeurs", du="2026-03-04", au="2026-03-04"))
        self.assertEqual(table.total["total"], 1)  # le rendez-vous annulé du même jour n'est pas compté

    def test_a_venir_et_a_renseigner(self):
        today = dt.date.today()
        future = (today + dt.timedelta(days=10)).isoformat()
        book(self.alice, future, "14:00", "confirmed")
        until = (today + dt.timedelta(days=30)).isoformat()
        _, table = self.table_of(self.report("professeurs", du=PERIOD["du"], au=until))
        alice = table.rows[0]
        self.assertEqual(alice["upcoming"], 1)
        self.assertEqual(alice["unrecorded"], 1)
        self.assertEqual(alice["total"], 9)

    def test_sans_aucun_rendez_vous(self):
        response = self.report("professeurs", du="2020-01-01", au="2020-01-31")
        self.assertContains(response, "Aucun rendez-vous à afficher")
        self.assertContains(response, "<caption", count=0)


class PeriodeTests(ReportsTestCase):
    def counts(self, grouping, **query):
        rows, table = self.table_of(self.report("periode", par=grouping, **query))
        return {row["label"]: row["total"] for row in table.rows}, table

    def test_par_mois_fuseau_de_paris(self):
        counts, table = self.counts("month")
        # 31/03 23:30 et 01/04 00:30 : mars et avril à Paris (en UTC, les deux seraient en mars).
        self.assertEqual(counts, {"mars 2026": 9, "avril 2026": 1})
        self.assertEqual(table.total["total"], 10)

    def test_par_jour_minuit_passe(self):
        counts, _ = self.counts("day", du="2026-03-26", au="2026-04-02")
        by_day = {label: total for label, total in counts.items()}
        self.assertEqual(by_day[dt.date(2026, 3, 28)], 1)  # 23 h 30 : bien le 28
        self.assertEqual(by_day[dt.date(2026, 3, 29)], 1)  # 0 h 30 : bien le 29 (et non le 28, en UTC)
        self.assertEqual(by_day[dt.date(2026, 3, 31)], 1)
        self.assertEqual(by_day[dt.date(2026, 4, 1)], 1)
        self.assertEqual(sum(by_day.values()), 4)
        self.assertEqual(len(by_day), 8)  # les jours vides sont aussi présents

    def test_par_semaine_iso(self):
        counts, _ = self.counts("week")
        non_zero = {label: total for label, total in counts.items() if total}
        self.assertEqual(
            non_zero,
            {
                "Semaine 10 (du 02/03/2026 au 08/03/2026)": 4,
                "Semaine 11 (du 09/03/2026 au 15/03/2026)": 2,
                "Semaine 13 (du 23/03/2026 au 29/03/2026)": 2,  # le dimanche 29 à 0 h 30 reste dans la semaine 13
                "Semaine 14 (du 30/03/2026 au 05/04/2026)": 2,
            },
        )
        self.assertEqual(sum(counts.values()), 10)

    def test_borne_de_fin_inclusive_a_23h30(self):
        counts, _ = self.counts("day", du="2026-03-28", au="2026-03-28")
        self.assertEqual(sum(counts.values()), 1)  # le rendez-vous de 23 h 30 est dans la période qui finit ce jour
        counts, _ = self.counts("day", du="2026-03-29", au="2026-03-29")
        self.assertEqual(sum(counts.values()), 1)

    def test_regroupement_par_defaut_selon_la_duree(self):
        response = self.report("periode")  # 61 jours -> par jour
        self.assertEqual(response.context["form"].grouping(), "day")
        response = self.report("periode", du="2025-09-01", au="2026-04-30")  # 242 jours -> par semaine
        self.assertEqual(response.context["form"].grouping(), "week")
        response = self.report("periode", du="2024-01-01", au="2026-04-30")  # > 250 jours -> par mois
        self.assertEqual(response.context["form"].grouping(), "month")

    def test_regroupement_inconnu_refuse(self):
        response = self.report("periode", par="annee")
        self.assertContains(response, "error-summary")


class RemplissageTests(ReportsTestCase):
    def occupancy(self, **query):
        response = self.report("remplissage", du="2026-03-02", au="2026-03-15", **query)
        summary = {row["label"]: row for row in response.context["result"].tables[0].rows}
        detail = response.context["result"].tables[1]
        return summary, detail, response

    def test_taux_de_remplissage(self):
        summary, detail, _ = self.occupancy()
        # Alice : 2 mardis de 6 créneaux = 12 créneaux, 4 rendez-vous (l'annulation libère son créneau).
        self.assertEqual((summary["Alice Martin"]["offered"], summary["Alice Martin"]["booked"]), (12, 4))
        self.assertAlmostEqual(summary["Alice Martin"]["rate"], 100 * 4 / 12)
        # Bruno : 2 mercredis de 4 créneaux = 8 créneaux, 2 rendez-vous.
        self.assertEqual((summary["Bruno Petit"]["offered"], summary["Bruno Petit"]["booked"]), (8, 2))
        self.assertEqual((detail.total["offered"], detail.total["booked"]), (20, 6))
        self.assertAlmostEqual(detail.total["rate"], 30.0)

    def test_detail_par_semaine_et_par_professeur(self):
        _, detail, _ = self.occupancy()
        rows = {(row["week"], row["label"]): (row["offered"], row["booked"]) for row in detail.rows}
        self.assertEqual(
            rows,
            {
                ("Semaine 10 (du 02/03/2026 au 08/03/2026)", "Alice Martin"): (6, 3),
                ("Semaine 10 (du 02/03/2026 au 08/03/2026)", "Bruno Petit"): (4, 1),
                ("Semaine 11 (du 09/03/2026 au 15/03/2026)", "Alice Martin"): (6, 1),
                ("Semaine 11 (du 09/03/2026 au 15/03/2026)", "Bruno Petit"): (4, 1),
            },
        )

    def test_fermeture_retire_les_creneaux_proposes(self):
        AvailabilityException.objects.create(
            teacher=self.alice,
            kind="closed",
            starts_at=at("2026-03-10", "14:00"),
            ends_at=at("2026-03-10", "17:00"),
        )
        summary, _, _ = self.occupancy()
        # Mardi 10 : fermé, plus aucun créneau libre ; il reste le rendez-vous déjà pris, compté comme proposé.
        self.assertEqual((summary["Alice Martin"]["offered"], summary["Alice Martin"]["booked"]), (7, 4))

    def test_le_passe_et_l_horizon_sont_ignores(self):
        # Les semaines de mars 2026 sont passées depuis longtemps : elles comptent quand même.
        summary, _, _ = self.occupancy()
        self.assertTrue(summary)

    def test_export_csv_du_detail(self):
        response = self.report_csv("remplissage", du="2026-03-02", au="2026-03-15")
        lines = csv_lines(response)
        self.assertEqual(
            lines[0], ["Semaine", "Professeur", "Créneaux proposés", "Rendez-vous pris", "Taux de remplissage (%)"]
        )
        self.assertEqual(lines[1][:4], ["Semaine 10 (du 02/03/2026 au 08/03/2026)", "Alice Martin", "6", "3"])
        self.assertEqual(lines[1][4], "50,0")
        self.assertEqual(lines[-1][2:4], ["20", "6"])  # ligne Total


class ExportCsvTests(ReportsTestCase):
    def test_en_tetes_totaux_et_decimales(self):
        response = self.report_csv("professeurs")
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        lines = csv_lines(response)
        self.assertEqual(
            lines[0],
            ["Professeur", "Rendez-vous", "À venir", "À renseigner", "Honorés", "Absents", "Durée totale (h)",
             "Taux de présence (%)"],
        )
        alice = next(line for line in lines if line[0] == "Alice Martin")
        self.assertEqual(alice[1:], ["8", "0", "1", "5", "2", "4.0".replace(".", ","), "71,4"])
        self.assertEqual(lines[-1][0], "Total")
        self.assertEqual(lines[-1][1], "10")
        self.assertEqual(lines[-1][7], "66,7")

    def test_nom_de_fichier_date_et_en_tete_de_telechargement(self):
        response = self.report_csv("professeurs")
        disposition = response["Content-Disposition"]
        self.assertTrue(disposition.startswith("attachment;"))
        today = dt.date.today().isoformat()
        self.assertIn(f"rendevo_professeurs_du-2026-03-01_au-2026-04-30_export-{today}.csv", disposition)

    def test_jours_au_format_francais(self):
        response = self.report_csv("periode", par="day", du="2026-03-03", au="2026-03-04")
        lines = csv_lines(response)
        self.assertEqual(lines[0][0], "Jour")
        self.assertEqual(lines[1][0], "03/03/2026")
        self.assertEqual(lines[1][1], "3")

    def test_csv_avec_periode_invalide_redirige(self):
        response = self.report_csv("professeurs", du="2026-04-30", au="2026-03-01")
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("reports:report", args=["professeurs"]), response["Location"])

    def test_export_csv_respecte_le_filtre_professeur(self):
        lines = csv_lines(self.report_csv("professeurs", prof=self.alice.id))
        self.assertEqual([line[0] for line in lines[1:]], ["Alice Martin", "Total"])


class RobustesseTests(ReportsTestCase):
    def test_dates_absurdes_refusees(self):
        for value in ("9999-12-31", "0001-01-01", "1999-12-31", "2101-01-01"):
            response = self.report("professeurs", du="2026-03-01", au=value)
            self.assertEqual(response.status_code, 200, value)
            self.assertContains(response, "error-summary")
        response = self.report("professeurs", du="1900-01-01", au="2026-03-01")
        self.assertContains(response, "à partir de l&#x27;année 2000")
        self.assertEqual(self.report_csv("professeurs", au="9999-12-31").status_code, 302)

    def test_periode_de_dix_ans_au_maximum(self):
        response = self.report("professeurs", du="2010-01-01", au="2026-04-30")
        self.assertContains(response, "ne peut pas dépasser 3660 jours")
        self.assertEqual(self.report("professeurs", du="2017-01-01", au="2026-04-30").status_code, 200)

    def test_regroupement_par_jour_limite_a_un_an(self):
        response = self.report("periode", par="day", du="2024-01-01", au="2026-04-30")
        self.assertContains(response, "regroupement par jour")
        self.assertEqual(self.report("periode", par="week", du="2024-01-01", au="2026-04-30").status_code, 200)

    def test_trop_de_lignes_dans_un_rapport_standard(self):
        from unittest import mock

        from reports import queries

        with mock.patch.object(queries, "MAX_GROUPS", 1):
            response = self.report("instruments")
            self.assertContains(response, "trop de lignes")
            self.assertNotContains(response, "<table")
            self.assertEqual(self.report_csv("instruments").status_code, 302)

    def test_valeurs_multiples_et_inattendues_dans_l_adresse(self):
        query = "?du=2026-03-01&du=2026-03-02&au=2026-03-31&x=1&prof="
        response = self.client.get(url_of("report", "professeurs") + query)
        self.assertEqual(response.status_code, 200)


def url_of(name, *args):
    from reports.tests.helpers import url

    return url(name, *args)


class StatutsCoherentsAvecLeModeleTests(ReportsTestCase):
    """Le statut « à renseigner » calculé en base est exactement Booking.status_key."""

    def test_regroupement_par_statut_identique_a_status_key(self):
        from collections import Counter

        from core import timeutils
        from core.models import Booking
        from reports import builder
        from reports.tests.helpers import Status

        now = timeutils.now().replace(microsecond=0)
        day = timeutils.to_local(now).date()
        # Rendez-vous juste avant, exactement à, et juste après « maintenant », dans tous les statuts.
        offsets = [-90, -30, 0, 30, 90]
        for index, status in enumerate((Status.CONFIRMED, Status.ATTENDED, Status.ABSENT, Status.CANCELLED)):
            teacher = self.make_teacher_for(index)
            for minutes in offsets:
                begin = now + dt.timedelta(minutes=minutes)
                Booking.objects.create(
                    teacher=teacher, starts_at=begin, ends_at=begin + dt.timedelta(minutes=10), status=status,
                    student_last_name="x", student_first_name="y", instrument="Violon", email="a@b.invalid",
                )
        config = builder.validate_config({
            "version": 1, "dimensions": ["status"], "measure": "count",
            "period": {"preset": "custom", "from": (day - dt.timedelta(days=2)).isoformat(),
                       "to": (day + dt.timedelta(days=2)).isoformat()},
            "filters": {"statuses": ["confirmed", "unrecorded", "attended", "absent", "cancelled"]},
        })
        output = builder.run_config(config, self.admin, now=now)
        got = {row["d0"]: row["value"] for row in output.table.rows}
        labels = {"confirmed": "À venir", "unrecorded": "À renseigner", "attended": "Honoré", "absent": "Absent",
                  "cancelled": "Annulé"}
        expected = Counter(labels[b.status_key(now)] for b in Booking.objects.filter(
            starts_at__gte=now - dt.timedelta(days=1), starts_at__lte=now + dt.timedelta(days=1)))
        self.assertEqual(got, dict(expected))
        self.assertEqual(got["À renseigner"], 3)  # -90, -30 et 0 minute (le début exact compte comme commencé)
        self.assertEqual(got["À venir"], 2)

    def make_teacher_for(self, index):
        from core.tests.factories import make_teacher

        return make_teacher(f"Prof statut {index}", windows=())


class DefinitionsTests(ReportsTestCase):
    def test_accueil_chiffres_cles(self):
        response = self.get("home", **PERIOD)
        kpis = {kpi.label: kpi.value for kpi in response.context["kpis"]}
        self.assertEqual(kpis["Rendez-vous"], "10")
        self.assertEqual(kpis["Honorés"], "6")
        self.assertEqual(kpis["Absents"], "3")
        self.assertEqual(kpis["Annulés"], "2")
        self.assertEqual(kpis["À renseigner"], "1")
        self.assertEqual(kpis["Taux de présence"], "66,7 %")

    def test_un_rendez_vous_deplace_n_est_compte_qu_une_fois_a_sa_date_actuelle(self):
        from core.models import Booking

        booking = Booking.objects.get(starts_at=at("2026-03-10", "14:00"))
        booking.starts_at = at("2026-04-14", "14:00")
        booking.ends_at = at("2026-04-14", "14:30")
        booking.save()
        _, table = self.table_of(self.report("periode", par="month"))
        counts = {row["label"]: row["total"] for row in table.rows}
        self.assertEqual(counts, {"mars 2026": 8, "avril 2026": 2})
        self.assertEqual(table.total["total"], 10)

    def test_instrument_vide_apres_anonymisation(self):
        from core.models import Booking

        Booking.objects.filter(starts_at=at("2026-03-10", "14:00")).update(instrument="", class_name="")
        rows, _ = self.table_of(self.report("instruments"))
        self.assertEqual(rows["Non précisé"]["total"], 1)

    def test_professeur_inactif_avec_des_rendez_vous_reste_visible(self):
        self.bruno.active = False
        self.bruno.save()
        response = self.report("professeurs")
        rows, _ = self.table_of(response)
        self.assertIn("Bruno Petit", rows)
        labels = [label for _, label in response.context["form"].fields["prof"].choices]
        self.assertIn("Bruno Petit (retiré de la réservation)", labels)

    def test_professeur_inactif_sans_rendez_vous_omis_du_rapport_par_professeur(self):
        from core.tests.factories import make_teacher

        make_teacher("Ancien Professeur", active=False)
        rows, _ = self.table_of(self.report("professeurs"))
        self.assertNotIn("Ancien Professeur", rows)
        make_teacher("Nouveau Professeur")  # actif : présent même sans rendez-vous
        rows, _ = self.table_of(self.report("professeurs"))
        self.assertEqual(rows["Nouveau Professeur"]["total"], 0)
