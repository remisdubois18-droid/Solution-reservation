"""Rapports enregistrés : enregistrer, rouvrir, modifier, supprimer, partager, configuration altérée."""

import json

from django.test import Client

from core.models import SavedReport, SecurityEvent
from reports.tests.helpers import ReportsTestCase, Role, login, make_user, url


def config(**changes):
    base = {
        "version": 1,
        "dimensions": ["teacher"],
        "measure": "count",
        "period": {"preset": "custom", "from": "2026-03-01", "to": "2026-04-30"},
        "filters": {"teachers": [], "instruments": [], "classes": [], "statuses": []},
        "sort": "dimension",
        "direction": "asc",
    }
    base.update(changes)
    return base


class SavedTestCase(ReportsTestCase):
    def save(self, client=None, name="Présence du trimestre", shared=False, raw=None, **extra):
        data = {"name": name, "config_json": json.dumps(raw if raw is not None else config())}
        if shared:
            data["shared"] = "on"
        data.update(extra)
        return (client or self.client).post(url("saved_create"), data)

    def make_report(self, owner=None, name="Rapport", shared=False, raw=None):
        return SavedReport.objects.create(
            name=name, owner=owner or self.admin, shared=shared, config=raw if raw is not None else config()
        )

    def rows_of(self, response):
        return {row["d0"]: row["value"] for row in response.context["output"].table.rows}


class EnregistrementTests(SavedTestCase):
    def test_enregistrer_un_rapport(self):
        response = self.save(shared=True)
        report = SavedReport.objects.get()
        self.assertRedirects(response, url("saved_open", report.pk))
        self.assertEqual((report.name, report.owner, report.shared), ("Présence du trimestre", self.admin, True))
        self.assertEqual(report.config["dimensions"], ["teacher"])
        self.assertTrue(SecurityEvent.objects.filter(kind="report_saved", user=self.admin).exists())

    def test_la_configuration_enregistree_est_normalisee(self):
        self.save(raw=config(filters={"teachers": [self.bruno.id, self.bruno.id]}))
        self.assertEqual(SavedReport.objects.get().config["filters"]["teachers"], [self.bruno.id])

    def test_le_bouton_enregistrer_est_dans_l_apercu(self):
        response = self.get("builder")
        self.assertContains(response, 'name="config_json"')
        self.assertContains(response, url("saved_create"))

    def test_nom_obligatoire(self):
        response = self.save(name="   ")
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, "error-summary", status_code=422)
        self.assertFalse(SavedReport.objects.exists())

    def test_nom_deja_utilise(self):
        self.save()
        response = self.save(name="présence du TRIMESTRE")
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, "déjà un rapport portant ce nom", status_code=422)
        self.assertEqual(SavedReport.objects.count(), 1)

    def test_deux_agents_peuvent_utiliser_le_meme_nom(self):
        other = self.second_client(make_user(Role.MANAGER))
        self.save()
        self.save(client=other)
        self.assertEqual(SavedReport.objects.count(), 2)

    def test_configuration_hostile_refusee(self):
        for raw in (
            config(dimensions=["email"]),
            config(measure="count; DROP TABLE core_booking"),
            {**config(), "extra": 1},
            config(filters={"teachers": ["1 OR 1=1"]}),
            "pas du json",
        ):
            payload = raw if isinstance(raw, str) else json.dumps(raw)
            response = self.client.post(url("saved_create"), {"name": "Piège", "config_json": payload})
            self.assertEqual(response.status_code, 422, raw)
        self.assertFalse(SavedReport.objects.exists())

    def test_configuration_json_trop_grande(self):
        response = self.client.post(url("saved_create"), {"name": "Gros", "config_json": "[" * 25_000})
        self.assertEqual(response.status_code, 422)
        self.assertFalse(SavedReport.objects.exists())

    def test_limite_de_rapports_par_agent(self):
        for index in range(100):
            self.make_report(name=f"Rapport {index}")
        response = self.save(name="Un de trop")
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, "limite de 100", status_code=422)

    def test_get_interdit_sur_les_actions(self):
        report = self.make_report()
        for name, args in (("saved_create", ()), ("saved_update", (report.pk,))):
            self.assertEqual(self.client.get(url(name, *args)).status_code, 405)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        login(client, self.admin)
        response = client.post(url("saved_create"), {"name": "x", "config_json": json.dumps(config())})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(SavedReport.objects.exists())
        report = self.make_report()
        self.assertEqual(client.post(url("saved_delete", report.pk)).status_code, 403)
        self.assertEqual(client.post(url("saved_update", report.pk), {"name": "y"}).status_code, 403)
        self.assertTrue(SavedReport.objects.filter(pk=report.pk).exists())


class OuvertureTests(SavedTestCase):
    def test_rouvrir_un_rapport(self):
        report = self.make_report()
        response = self.client.get(url("saved_open", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rows_of(response), {"Alice Martin": 8, "Bruno Petit": 2})
        form = response.context["form"]
        self.assertEqual(form["dim1"].value(), "teacher")
        self.assertEqual(form["periode"].value(), "custom")
        self.assertEqual(form["du"].value(), "2026-03-01")
        self.assertContains(response, report.name)

    def test_le_rapport_ouvert_propose_la_mise_a_jour_et_la_suppression(self):
        report = self.make_report()
        response = self.client.get(url("saved_open", report.pk))
        self.assertContains(response, url("saved_update", report.pk))
        self.assertContains(response, url("saved_delete", report.pk))

    def test_modifier_dans_l_adresse_ne_change_pas_le_rapport_enregistre(self):
        report = self.make_report()
        response = self.client.get(
            url("saved_open", report.pk, dim1="instrument", mesure="count", periode="custom", du="2026-03-01",
                au="2026-04-30", tri="dimension", sens="asc")
        )
        self.assertEqual(set(self.rows_of(response)), {"Flûte", "Piano", "Violon"})
        report.refresh_from_db()
        self.assertEqual(report.config["dimensions"], ["teacher"])

    def test_export_csv_d_un_rapport_enregistre(self):
        report = self.make_report()
        response = self.client.get(url("saved_csv", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(b"Alice Martin", response.content)

    def test_rapport_inexistant(self):
        self.assertEqual(self.client.get(url("saved_open", 987654)).status_code, 404)


class PartageTests(SavedTestCase):
    def setUp(self):
        super().setUp()
        self.manager = make_user(Role.MANAGER)
        self.other = self.second_client(self.manager)

    def test_rapport_prive_invisible_pour_les_autres(self):
        report = self.make_report(shared=False, name="Secret de l'auteur")
        self.assertEqual(self.other.get(url("saved_open", report.pk)).status_code, 404)
        self.assertEqual(self.other.get(url("saved_csv", report.pk)).status_code, 404)
        self.assertNotContains(self.other.get(url("saved_list")), report.name)

    def test_rapport_partage_visible_et_ouvrable(self):
        report = self.make_report(shared=True, name="Rapport commun")
        self.assertContains(self.other.get(url("saved_list")), "Rapport commun")
        response = self.other.get(url("saved_open", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rows_of(response), {"Alice Martin": 8, "Bruno Petit": 2})

    def test_le_rapport_partage_s_execute_avec_les_droits_de_l_ouvrant(self):
        """L'auteur voit tout ; un gestionnaire limité à Bruno n'obtient que les chiffres de Bruno."""
        report = self.make_report(shared=True)
        restricted = self.second_client(self.restricted_manager(self.bruno))
        response = restricted.get(url("saved_open", report.pk))
        self.assertEqual(self.rows_of(response), {"Bruno Petit": 2})
        self.assertNotContains(response, "Alice Martin")
        csv_response = restricted.get(url("saved_csv", report.pk))
        self.assertNotIn(b"Alice", csv_response.content)

    def test_un_rapport_partage_pour_un_professeur_hors_perimetre_ne_donne_rien(self):
        report = self.make_report(shared=True, raw=config(filters={"teachers": [self.alice.id], "instruments": [],
                                                                  "classes": [], "statuses": []}))
        restricted = self.second_client(self.restricted_manager(self.bruno))
        response = restricted.get(url("saved_open", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rows_of(response), {})
        self.assertContains(response, "ne font pas partie de votre périmètre")
        self.assertNotContains(response, "Alice Martin")
        # Pas de bouton d'export vers une adresse qui élargirait le résultat.
        self.assertEqual(restricted.get(url("saved_csv", report.pk)).content.decode("utf-8-sig").count("Alice"), 0)

    def test_pas_de_partage_vers_un_agent_non_habilite(self):
        report = self.make_report(shared=True)
        for role in (Role.PROFESSOR, Role.READER):
            client = self.second_client(make_user(role))
            self.assertEqual(client.get(url("saved_open", report.pk)).status_code, 403)

    def test_rapport_partage_d_un_auteur_devenu_lecteur_n_est_plus_visible(self):
        report = self.make_report(owner=self.manager, shared=True, name="Rapport du collègue")
        self.assertEqual(self.client.get(url("saved_open", report.pk)).status_code, 200)
        self.manager.role = Role.READER
        self.manager.save()
        self.assertEqual(self.client.get(url("saved_open", report.pk)).status_code, 404)
        self.assertNotContains(self.client.get(url("saved_list")), report.name)

    def test_seul_l_auteur_modifie_ou_supprime(self):
        report = self.make_report(shared=True)
        payload = {"name": "Détourné", "config_json": json.dumps(config())}
        self.assertEqual(self.other.post(url("saved_update", report.pk), payload).status_code, 403)
        self.assertEqual(self.other.get(url("saved_delete", report.pk)).status_code, 403)
        self.assertEqual(self.other.post(url("saved_delete", report.pk)).status_code, 403)
        report.refresh_from_db()
        self.assertEqual(report.name, "Rapport")

    def test_enregistrer_une_copie_d_un_rapport_partage(self):
        report = self.make_report(shared=True)
        self.save(client=self.other, name="Ma copie")
        copy = SavedReport.objects.get(name="Ma copie")
        self.assertEqual(copy.owner, self.manager)
        self.assertFalse(copy.shared)
        self.assertEqual(SavedReport.objects.get(pk=report.pk).owner, self.admin)


class MiseAJourEtSuppressionTests(SavedTestCase):
    def test_mise_a_jour(self):
        report = self.make_report()
        response = self.client.post(
            url("saved_update", report.pk),
            {"name": "Nouveau nom", "shared": "on", "config_json": json.dumps(config(dimensions=["instrument"]))},
        )
        self.assertRedirects(response, url("saved_open", report.pk))
        report.refresh_from_db()
        self.assertEqual(
            (report.name, report.shared, report.config["dimensions"]), ("Nouveau nom", True, ["instrument"])
        )
        self.assertTrue(SecurityEvent.objects.filter(kind="report_updated").exists())

    def test_mise_a_jour_invalide_conserve_l_ancien_rapport(self):
        report = self.make_report()
        response = self.client.post(
            url("saved_update", report.pk), {"name": "Piège", "config_json": json.dumps(config(dimensions=["email"]))}
        )
        self.assertEqual(response.status_code, 422)
        report.refresh_from_db()
        self.assertEqual((report.name, report.config["dimensions"]), ("Rapport", ["teacher"]))

    def test_renommer_avec_son_propre_nom_est_permis(self):
        report = self.make_report(name="Même nom")
        response = self.client.post(
            url("saved_update", report.pk), {"name": "même nom", "config_json": json.dumps(config())}
        )
        self.assertRedirects(response, url("saved_open", report.pk))

    def test_suppression_en_deux_temps(self):
        report = self.make_report()
        response = self.client.get(url("saved_delete", report.pk))  # page de confirmation : aucun effet
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Supprimer définitivement")
        self.assertTrue(SavedReport.objects.filter(pk=report.pk).exists())
        response = self.client.post(url("saved_delete", report.pk))
        self.assertRedirects(response, url("saved_list"))
        self.assertFalse(SavedReport.objects.filter(pk=report.pk).exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="report_deleted").exists())

    def test_liste(self):
        self.make_report(name="Un rapport privé")
        self.make_report(name="Un rapport ouvert", shared=True)
        response = self.client.get(url("saved_list"))
        self.assertContains(response, "Un rapport privé")
        self.assertContains(response, "Privé")
        self.assertContains(response, "Partagé")
        self.assertContains(response, "<caption", count=1)  # la liste « partagés avec moi » est vide


class ConfigurationAltereeTests(SavedTestCase):
    """Un rapport enregistré dont la configuration a été modifiée en base ne casse rien et n'élargit rien."""

    TAMPERED = [
        {"version": 1, "dimensions": ["email"], "measure": "count", "period": {"preset": "last_30_days"}},
        {"version": 1, "dimensions": "teacher", "measure": "count", "period": {"preset": "last_30_days"}},
        {"version": 1, "dimensions": ["teacher"], "measure": "count; DROP TABLE x",
         "period": {"preset": "last_30_days"}},
        {"version": 2, "dimensions": ["teacher"], "measure": "count", "period": {"preset": "last_30_days"}},
        {"version": 1, "dimensions": ["teacher"], "measure": "count", "period": {"preset": "last_30_days"},
         "filters": {"teachers": "all"}},
        {"version": 1, "dimensions": ["teacher"], "measure": "count", "period": {"preset": "last_30_days"},
         "admin": True},
        {"version": 1, "dimensions": ["teacher"], "measure": "count",
         "period": {"preset": "custom", "from": "1900-01-01", "to": "2999-01-01"}},
        {},
        [],
        "texte",
        12,
    ]

    def test_ouverture_d_une_configuration_alteree(self):
        for raw in self.TAMPERED:
            report = self.make_report(raw=raw)
            response = self.client.get(url("saved_open", report.pk))
            self.assertEqual(response.status_code, 200, raw)
            self.assertIsNone(response.context["output"], raw)
            self.assertContains(response, "configuration est invalide ou obsolète")
            self.assertEqual(self.client.get(url("saved_csv", report.pk)).status_code, 302)
            report.delete()

    def test_une_configuration_alteree_peut_etre_supprimee_par_son_auteur(self):
        report = self.make_report(raw={"dimensions": ["email"]})
        response = self.client.get(url("saved_open", report.pk))
        self.assertContains(response, url("saved_delete", report.pk))

    def test_filtre_de_professeurs_ajoute_en_base_ne_depasse_jamais_le_perimetre(self):
        report = self.make_report(
            shared=True,
            raw=config(filters={"teachers": [self.alice.id, self.bruno.id, 987654], "instruments": [], "classes": [],
                                "statuses": []}),
        )
        restricted = self.second_client(self.restricted_manager(self.alice))
        response = restricted.get(url("saved_open", report.pk))
        self.assertEqual(self.rows_of(response), {"Alice Martin": 8})
        self.assertNotContains(response, "Bruno Petit")


class PreremplissageTests(SavedTestCase):
    def test_les_filtres_enregistres_sont_coches_a_la_reouverture(self):
        raw = config(
            filters={
                "teachers": [self.alice.id],
                "instruments": ["Violon"],
                "classes": ["Cycle 1"],
                "statuses": ["absent", "attended"],
            },
            sort="value",
            direction="desc",
        )
        report = self.make_report(raw=raw)
        response = self.client.get(url("saved_open", report.pk))
        form = response.context["form"]
        self.assertEqual(form["profs"].value(), [str(self.alice.id)])
        self.assertEqual(form["instruments"].value(), ["Violon"])
        self.assertEqual(form["statuts"].value(), ["attended", "absent"])
        self.assertEqual((form["tri"].value(), form["sens"].value()), ("value", "desc"))
        html = response.content.decode()
        self.assertRegex(html, r'<input type="checkbox" name="profs" value="%d"[^>]* checked' % self.alice.id)
        self.assertRegex(html, r'<input type="checkbox" name="statuts" value="absent"[^>]* checked')
        self.assertNotRegex(html, r'<input type="checkbox" name="profs" value="%d"[^>]* checked' % self.bruno.id)
        # Le filtre sur la classe (n'est plus demandée) est retiré : Alice, violon, honorés ou absents.
        self.assertEqual(self.rows_of(response), {"Alice Martin": 6})
        self.assertEqual(len(response.context["retired_notes"]), 1)
        self.assertContains(response, "le filtre sur les classes (Cycle 1) est retiré de ce rapport")

    def test_instrument_supprime_des_listes_ne_bloque_pas_la_reouverture(self):
        report = self.make_report(raw=config(filters={"teachers": [], "instruments": ["Basson"], "classes": [],
                                                      "statuses": []}))
        response = self.client.get(url("saved_open", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rows_of(response), {})  # aucun rendez-vous au basson : tableau vide, pas d'erreur
        self.assertContains(response, "Aucun rendez-vous à afficher")


class AncienRapportAvecLaClasseTests(SavedTestCase):
    """La classe n'est plus demandée : un rapport enregistré qui l'utilisait s'ouvre encore, sans elle, et le dit."""

    def old_report(self, **kwargs):
        raw = config(
            dimensions=["class"],
            filters={"teachers": [], "instruments": [], "classes": ["Cycle 1", "Cycle 2"], "statuses": []},
        )
        return self.make_report(raw=raw, **kwargs)

    def test_s_ouvre_regroupe_par_mois_avec_un_message_clair(self):
        report = self.old_report()
        response = self.client.get(url("saved_open", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["problem"], "")
        self.assertEqual(response.context["form"]["dim1"].value(), "month")
        notes = response.context["retired_notes"]
        self.assertEqual(len(notes), 2)
        self.assertIn("le regroupement par classe est retiré de ce rapport, regroupé par mois", notes[0])
        self.assertIn("(Cycle 1, Cycle 2)", notes[1])
        self.assertContains(response, "Mettre à jour ce rapport")
        self.assertContains(response, "Pour ne plus voir ce message")
        self.assertIsNotNone(response.context["output"])
        # La configuration enregistrée n'est pas modifiée tant que l'auteur ne la met pas à jour.
        report.refresh_from_db()
        self.assertEqual(report.config["dimensions"], ["class"])

    def test_export_csv_de_l_ancien_rapport(self):
        response = self.client.get(url("saved_csv", self.old_report().pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"].split(";")[0], "text/csv")

    def test_mise_a_jour_par_l_auteur_retire_la_classe_pour_de_bon(self):
        report = self.old_report()
        page = self.client.get(url("saved_open", report.pk))
        config_json = page.context["save_form"]["config_json"].value()
        response = self.client.post(
            url("saved_update", report.pk), {"name": report.name, "config_json": config_json}
        )
        self.assertRedirects(response, url("saved_open", report.pk), fetch_redirect_response=False)
        report.refresh_from_db()
        self.assertEqual(report.config["dimensions"], ["month"])
        self.assertNotIn("classes", report.config["filters"])
        self.assertEqual(self.client.get(url("saved_open", report.pk)).context["retired_notes"], [])

    def test_rapport_partage_ouvert_par_un_autre_agent(self):
        report = self.old_report(shared=True)
        other = self.second_client(self.restricted_manager(self.bruno))
        response = other.get(url("saved_open", report.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["retired_notes"]), 2)
        self.assertNotContains(response, "Pour ne plus voir ce message")  # seul l'auteur peut le mettre à jour
