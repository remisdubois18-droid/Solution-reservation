"""Générateur de rapports : validation stricte de la configuration, liste blanche, chiffres, droits."""

from unittest import mock

from django.test import SimpleTestCase

from core.models import Booking
from reports import builder, queries
from reports.tests.helpers import FIRST, LAST, ReportsTestCase, Role, assert_no_personal_data, csv_lines, make_user

BASE = {
    "dim1": "teacher", "mesure": "count", "periode": "custom", "du": FIRST, "au": LAST,
    "tri": "dimension", "sens": "asc",
}
BASE_QUERY = "mesure=count&periode=custom&du=2026-03-01&au=2026-04-30&tri=dimension&sens=asc"


def valid_config(**changes):
    config = {
        "version": 1,
        "dimensions": ["month"],
        "measure": "count",
        "period": {"preset": "last_30_days"},
        "filters": {"teachers": [], "instruments": [], "statuses": []},
        "sort": "dimension",
        "direction": "asc",
    }
    config.update(changes)
    return config


class ConfigValidationTests(SimpleTestCase):
    def refused(self, raw):
        with self.assertRaises(builder.ConfigError):
            builder.validate_config(raw)

    def test_configuration_valide(self):
        config = builder.validate_config(valid_config(dimensions=["month", "teacher"]))
        self.assertEqual(config["dimensions"], ["month", "teacher"])
        self.assertEqual(config["period"], {"preset": "last_30_days"})

    def test_valeurs_par_defaut_du_tri_et_des_filtres(self):
        raw = valid_config()
        del raw["sort"], raw["direction"], raw["filters"]
        config = builder.validate_config(raw)
        self.assertEqual((config["sort"], config["direction"]), ("dimension", "asc"))
        self.assertEqual(config["filters"], {"teachers": [], "instruments": [], "statuses": []})

    def test_la_configuration_normalisee_est_une_copie_propre(self):
        raw = valid_config(period={"preset": "custom", "from": "2026-03-01", "to": "2026-03-31"})
        raw["filters"] = {"teachers": [3, 1, 3], "instruments": ["Piano", "Piano"], "statuses": ["absent", "attended"]}
        config = builder.validate_config(raw)
        self.assertEqual(config["filters"]["teachers"], [1, 3])
        self.assertEqual(config["filters"]["instruments"], ["Piano"])
        self.assertEqual(config["filters"]["statuses"], ["attended", "absent"])  # ordre du cycle de vie

    def test_dimensions_hors_liste_blanche(self):
        for hostile in ("teacher; DROP TABLE core_booking", "student_last_name", "email", "__class__", "teacher__email",
                        "TEACHER", "", None, 3, ["teacher"], {"teacher": 1}):
            self.refused(valid_config(dimensions=[hostile]))

    def test_dimensions_mal_formees(self):
        for dimensions in (
            "teacher", [], ["day", "teacher", "status"], ["teacher", "teacher"], ["day", "month"], None, {}
        ):
            self.refused(valid_config(dimensions=dimensions))

    def test_mesure_hors_liste_blanche(self):
        for measure in ("count; --", "Count(", "sum", "", None, 1, ["count"]):
            self.refused(valid_config(measure=measure))

    def test_elements_inconnus_refuses(self):
        self.refused({**valid_config(), "sql": "SELECT 1"})
        self.refused(valid_config(filters={"teachers": [], "raw": "1=1"}))
        self.refused(valid_config(period={"preset": "last_30_days", "from": "2020-01-01"}))

    def test_version(self):
        for version in (2, "1", None, True, 0):
            self.refused(valid_config(version=version))
        raw = valid_config()
        del raw["version"]
        self.refused(raw)

    def test_configuration_qui_n_est_pas_un_dictionnaire(self):
        for raw in (None, [], "texte", 3, [valid_config()]):
            self.refused(raw)

    def test_periodes(self):
        custom = {"preset": "custom", "from": "2026-03-01", "to": "2026-03-31"}
        builder.validate_config(valid_config(period=custom))
        for period in (
            {"preset": "custom", "from": "2026-03-31", "to": "2026-03-01"},
            {"preset": "custom", "from": "2026-02-30", "to": "2026-03-01"},
            {"preset": "custom", "from": "01/03/2026", "to": "2026-03-31"},
            {"preset": "custom", "from": "2026-03-01"},
            {"preset": "custom", "from": 20260301, "to": "2026-03-31"},
            {"preset": "custom", "from": "1990-01-01", "to": "2026-03-31"},
            {"preset": "custom", "from": "2010-01-01", "to": "2026-03-31"},  # plus de dix ans
            {"preset": "next_century"},
            {"preset": ["custom"]},
            {},
            "last_30_days",
            None,
        ):
            self.refused(valid_config(period=period))

    def test_filtre_professeurs(self):
        for teachers in ("1", [True], [0], [-1], ["1"], [1.5], [2**40], list(range(1, 200)), None, {}):
            self.refused(valid_config(filters={"teachers": teachers}))

    def test_filtres_texte(self):
        for key in ("instruments",):
            for value in ("Piano", [1], [""], ["x" * 81], ["ligne\nsuivante"], [None], list("a" * 101), {"a": 1}):
                self.refused(valid_config(filters={key: value}))

    def test_filtre_statuts(self):
        for statuses in ("attended", ["inconnu"], [1], None):
            self.refused(valid_config(filters={"statuses": statuses}))

    def test_taux_d_annulation_incompatible_avec_un_filtre_de_statut(self):
        self.refused(valid_config(measure="cancel_rate", filters={"statuses": ["absent"]}))
        builder.validate_config(valid_config(measure="cancel_rate"))

    def test_tri(self):
        for sort, direction in (("name", "asc"), ("value", "up"), (None, "asc"), ("value", None), (1, 2)):
            self.refused(valid_config(sort=sort, direction=direction))

    def test_les_expressions_de_base_de_donnees_sont_celles_du_code(self):
        from reports.dimensions import DIMENSIONS

        self.assertEqual(
            set(DIMENSIONS), {"day", "week", "month", "teacher", "instrument", "status", "source"}
        )
        for dimension in DIMENSIONS.values():
            self.assertTrue(callable(dimension.expression))


class AperçuTests(ReportsTestCase):
    def preview(self, **params):
        response = self.get("builder", **{**BASE, **params})
        self.assertEqual(response.status_code, 200)
        return response

    def rows(self, response):
        table = response.context["output"].table
        return {row["d0"]: row for row in table.rows}, table

    def test_apercu_par_defaut_sans_parametre(self):
        response = self.get("builder")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.context["output"])
        self.assertContains(response, "Aperçu")

    def test_nombre_par_professeur(self):
        rows, table = self.rows(self.preview())
        self.assertEqual({label: row["value"] for label, row in rows.items()}, {"Alice Martin": 8, "Bruno Petit": 2})
        self.assertEqual(table.total["value"], 10)

    def test_nombre_par_mois_et_par_professeur(self):
        response = self.preview(dim1="month", dim2="teacher")
        table = response.context["output"].table
        got = [(row["d0"], row["d1"], row["value"]) for row in table.rows]
        self.assertEqual(
            got,
            [("mars 2026", "Alice Martin", 7), ("mars 2026", "Bruno Petit", 2), ("avril 2026", "Alice Martin", 1)],
        )

    def test_duree_totale_en_heures(self):
        rows, table = self.rows(self.preview(mesure="hours"))
        self.assertAlmostEqual(rows["Alice Martin"]["value"], 4.0)
        self.assertAlmostEqual(rows["Bruno Petit"]["value"], 1.0)
        self.assertAlmostEqual(table.total["value"], 5.0)

    def test_taux_de_presence(self):
        rows, table = self.rows(self.preview(mesure="presence_rate"))
        self.assertAlmostEqual(rows["Alice Martin"]["value"], 100 * 5 / 7)
        self.assertAlmostEqual(rows["Bruno Petit"]["value"], 50.0)
        self.assertAlmostEqual(table.total["value"], 100 * 6 / 9)

    def test_taux_d_annulation_compte_tous_les_statuts(self):
        rows, table = self.rows(self.preview(mesure="cancel_rate"))
        self.assertAlmostEqual(rows["Alice Martin"]["value"], 100 * 1 / 9)
        self.assertAlmostEqual(rows["Bruno Petit"]["value"], 100 * 1 / 3)
        self.assertAlmostEqual(table.total["value"], 100 * 2 / 12)

    def test_taux_d_annulation_avec_filtre_de_statut_refuse(self):
        response = self.preview(mesure="cancel_rate", statuts=["absent"])
        self.assertContains(response, "error-summary")
        self.assertIsNone(response.context["output"])

    def test_par_statut(self):
        rows, _ = self.rows(self.preview(dim1="status"))
        self.assertEqual(
            {label: row["value"] for label, row in rows.items()}, {"À renseigner": 1, "Honoré": 6, "Absent": 3}
        )
        # Ordre du cycle de vie, pas ordre alphabétique.
        self.assertEqual(list(rows), ["À renseigner", "Honoré", "Absent"])

    def test_statut_annule_choisi_explicitement(self):
        rows, _ = self.rows(self.preview(dim1="status", statuts=["cancelled"]))
        self.assertEqual({label: row["value"] for label, row in rows.items()}, {"Annulé": 2})

    def test_par_origine(self):
        rows, _ = self.rows(self.preview(dim1="source"))
        self.assertEqual({label: row["value"] for label, row in rows.items()}, {"Réservation en ligne": 10})

    def test_par_instrument(self):
        rows, _ = self.rows(self.preview(dim1="instrument"))
        self.assertEqual({k: r["value"] for k, r in rows.items()}, {"Flûte": 2, "Piano": 2, "Violon": 6})

    def test_adresse_d_un_ancien_apercu_par_classe(self):
        # Favori d'avant : regroupement et filtre de classe retirés, le rapport s'affiche avec une explication.
        response = self.preview(dim1="class", classes=["Cycle 1"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors, {})
        rows, _ = self.rows(response)
        self.assertEqual(sum(r["value"] for r in rows.values()), 10)  # tous les rendez-vous : plus de filtre
        notes = response.context["retired_notes"]
        self.assertEqual(len(notes), 2)
        self.assertIn("regroupé par mois", notes[0])
        self.assertIn("(Cycle 1)", notes[1])
        self.assertContains(response, "La classe n&#x27;est plus demandée lors de la réservation")
        response = self.preview(dim1="teacher", dim2="class")
        self.assertIn("regroupé par professeur", response.context["retired_notes"][0])
        self.assertNotContains(response, 'name="classes"')
        self.assertNotContains(response, '<option value="class"')

    def test_filtres(self):
        rows, _ = self.rows(self.preview(profs=[self.alice.id], instruments=["Violon"]))
        self.assertEqual({k: r["value"] for k, r in rows.items()}, {"Alice Martin": 6})
        rows, _ = self.rows(self.preview(statuts=["absent"]))
        self.assertEqual({k: r["value"] for k, r in rows.items()}, {"Alice Martin": 2, "Bruno Petit": 1})
        rows, _ = self.rows(self.preview(du="2026-03-04", au="2026-03-04"))
        self.assertEqual({k: r["value"] for k, r in rows.items()}, {"Bruno Petit": 1})

    def test_tri_par_valeur(self):
        response = self.preview(dim1="instrument", tri="value", sens="desc")
        self.assertEqual([row["d0"] for row in response.context["output"].table.rows], ["Violon", "Flûte", "Piano"])
        response = self.preview(dim1="instrument", tri="value", sens="asc")
        self.assertEqual([row["d0"] for row in response.context["output"].table.rows], ["Flûte", "Piano", "Violon"])

    def test_valeurs_non_calculables_en_dernier(self):
        response = self.preview(
            mesure="presence_rate", dim1="status", tri="value", sens="asc", statuts=["unrecorded", "attended"]
        )
        values = [row["value"] for row in response.context["output"].table.rows]
        self.assertEqual(values[-1], None)

    def test_preset_de_periode(self):
        response = self.preview(periode="current_year", du="", au="")
        output = response.context["output"]
        self.assertEqual(output.filters.first_day.month, 1)
        self.assertEqual(output.filters.last_day.month, 12)

    def test_periode_precise_sans_dates(self):
        response = self.get("builder", **{**BASE, "du": "", "au": ""})
        self.assertContains(response, "Indiquez la date de début et la date de fin")

    def test_apercu_sans_donnees(self):
        response = self.preview(du="2020-01-01", au="2020-01-31")
        self.assertContains(response, "Aucun rendez-vous à afficher")

    def test_trop_de_lignes(self):
        with mock.patch.object(queries, "MAX_GROUPS", 3):
            response = self.preview(dim1="day", dim2="teacher")
        self.assertIsNone(response.context["output"])
        self.assertContains(response, "plus de 3 lignes")

    def test_aucune_coordonnee_ni_nom_d_eleve(self):
        all_kinds = (
            {}, {"dim1": "instrument", "dim2": "teacher"}, {"dim1": "status"}, {"dim1": "day", "mesure": "hours"}
        )
        for params in all_kinds:
            assert_no_personal_data(self, self.preview(**params).content.decode())

    def test_la_page_ne_modifie_rien(self):
        before = (Booking.objects.count(), Booking.objects.filter(status="confirmed").count())
        self.preview(dim1="status")
        self.assertEqual((Booking.objects.count(), Booking.objects.filter(status="confirmed").count()), before)


class ListeBlancheTests(ReportsTestCase):
    """Des valeurs hostiles dans l'adresse sont refusées avant d'atteindre la base de données."""

    HOSTILE = [
        ("dim1", 'teacher"; DROP TABLE core_booking; --'),
        ("dim1", "student_last_name"),
        ("dim1", "email"),
        ("dim1", "teacher__email"),
        ("dim2", "phone"),
        ("mesure", "count) FROM core_booking; --"),
        ("mesure", "__import__('os')"),
        ("periode", "custom' OR '1'='1"),
        ("tri", "email"),
        ("sens", "asc; DROP TABLE x"),
        ("profs", "1 OR 1=1"),
        ("profs", "99999999"),
        ("instruments", "x' OR 1=1 --"),
        ("instruments", "<script>alert(1)</script>"),
        ("statuts", "confirmed' OR 1=1"),
        ("du", "2026-03-01'; DROP TABLE x; --"),
    ]

    def test_valeurs_hostiles_refusees(self):
        count = Booking.objects.count()
        for name, value in self.HOSTILE:
            with self.subTest(name=name, value=value):
                response = self.get("builder", **{**BASE, name: value})
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.context["output"])
                self.assertContains(response, "error-summary")
                self.assertNotContains(response, "<script>alert(1)</script>")  # échappé
        self.assertEqual(Booking.objects.count(), count)

    def test_export_csv_refuse_les_valeurs_hostiles(self):
        response = self.get("builder_csv", **{**BASE, "dim1": "email"})
        self.assertEqual(response.status_code, 302)  # renvoi vers la page, qui affiche l'erreur
        self.assertIn("generateur", response["Location"])

    def test_deux_regroupements_de_date_refuses(self):
        response = self.get("builder", **{**BASE, "dim1": "day", "dim2": "month"})
        self.assertContains(response, "au plus un regroupement par date")

    def test_regroupements_identiques_refuses(self):
        response = self.get("builder", **{**BASE, "dim1": "teacher", "dim2": "teacher"})
        self.assertContains(response, "doivent être différents")

    def test_jamais_plus_de_deux_regroupements(self):
        response = self.get("builder", **{**BASE, "dim1": ["teacher", "status"], "dim2": "month"})
        # Seule la dernière valeur de dim1 est lue : il reste deux regroupements au plus.
        self.assertEqual(len(response.context["output"].table.columns), 3)


class DroitsTests(ReportsTestCase):
    def test_roles_autorises(self):
        for role in (Role.ADMIN, Role.MANAGER):
            client = self.second_client(make_user(role))
            for name in ("builder", "saved_list"):
                self.assertEqual(client.get(self.url(name)).status_code, 200, (role, name))

    def url(self, name, *args):
        from reports.tests.helpers import url

        return url(name, *args)

    def test_roles_refuses(self):
        for role in (Role.PROFESSOR, Role.READER):
            client = self.second_client(make_user(role, teacher=self.alice if role == Role.PROFESSOR else None))
            for name in ("builder", "builder_csv", "saved_list"):
                response = client.get(self.url(name))
                self.assertEqual(response.status_code, 403, (role, name))
                self.assertContains(response, "Accès refusé", status_code=403)
            self.assertEqual(client.post(self.url("saved_create"), {}).status_code, 403)

    def test_refus_journalise(self):
        from core.models import SecurityEvent

        client = self.second_client(make_user(Role.READER))
        client.get(self.url("builder"))
        self.assertTrue(SecurityEvent.objects.filter(kind="reports_access_denied").exists())

    def test_gestionnaire_limite_voit_seulement_son_perimetre(self):
        manager = self.restricted_manager(self.bruno)
        client = self.second_client(manager)
        response = client.get(self.url("builder") + "?dim1=teacher&" + BASE_QUERY)
        rows = [row["d0"] for row in response.context["output"].table.rows]
        self.assertEqual(rows, ["Bruno Petit"])
        self.assertNotContains(response, "Alice Martin")
        form_choices = [value for value, _ in response.context["form"].fields["profs"].choices]
        self.assertEqual(form_choices, [str(self.bruno.id)])

    def test_gestionnaire_limite_ne_peut_pas_choisir_un_professeur_hors_perimetre(self):
        client = self.second_client(self.restricted_manager(self.bruno))
        response = client.get(self.url("builder") + f"?dim1=teacher&{BASE_QUERY}&profs={self.alice.id}")
        self.assertIsNone(response.context["output"])
        self.assertContains(response, "error-summary")
        self.assertNotContains(response, "Alice Martin")


class ExportCsvTests(ReportsTestCase):
    def test_csv_du_generateur(self):
        response = self.get("builder_csv", **{**BASE, "dim1": "month", "dim2": "teacher", "mesure": "presence_rate"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        lines = csv_lines(response)
        self.assertEqual(lines[0], ["Mois", "Professeur", "Taux de présence (%)", "Honorés", "Absents"])
        self.assertEqual(lines[1], ["mars 2026", "Alice Martin", "66,7", "4", "2"])
        self.assertEqual(lines[-1][0], "Total")
        self.assertEqual(lines[-1][2], "66,7")
        self.assertIn("attachment;", response["Content-Disposition"])
        self.assertIn("rendevo_rapport_du-2026-03-01_au-2026-04-30", response["Content-Disposition"])
        assert_no_personal_data(self, response.content.decode("utf-8-sig"))

    def test_csv_par_jour_au_format_francais(self):
        lines = csv_lines(self.get("builder_csv", **{**BASE, "dim1": "day", "du": "2026-03-03", "au": "2026-03-04"}))
        self.assertEqual(lines[1][0], "03/03/2026")

    def test_lien_csv_de_la_page(self):
        response = self.get("builder", **BASE)
        self.assertContains(response, "/gestion/rapports/generateur/csv?")
