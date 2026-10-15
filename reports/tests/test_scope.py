"""Périmètre par rôle, accès sans connexion, absence de coordonnées dans toute réponse."""

from django.test import Client

from core.models import StaffUser, Teacher
from reports.tests.helpers import (
    ReportsTestCase,
    Role,
    assert_no_personal_data,
    csv_lines,
    login,
    make_user,
    url,
)

SLUGS = ("periode", "professeurs", "instruments", "classes", "presence", "annulations", "remplissage")


class AccesTests(ReportsTestCase):
    def all_urls(self):
        urls = [url("home")]
        for slug in SLUGS:
            urls += [url("report", slug), url("report_csv", slug)]
        urls += [url("builder"), url("builder_csv"), url("saved_list"), url("export_all")]
        return urls

    def test_sans_connexion_tout_renvoie_vers_la_connexion(self):
        anonymous = Client()
        for address in self.all_urls():
            response = anonymous.get(address)
            self.assertEqual(response.status_code, 302, address)
            self.assertIn("/gestion/connexion", response["Location"])

    def test_sans_double_authentification_refuse(self):
        client = Client()
        client.force_login(make_user(Role.ADMIN))  # sans « mfa_verified »
        for address in self.all_urls():
            self.assertEqual(client.get(address).status_code, 302, address)
            self.assertIn("/gestion/connexion", client.get(address)["Location"])

    def test_compte_desactive_refuse(self):
        user = make_user(Role.MANAGER)
        client = login(Client(), user)
        user.is_active = False
        user.save()
        self.assertEqual(client.get(url("home")).status_code, 302)

    def test_tous_les_roles_voient_les_rapports_standard(self):
        for role in (Role.READER, Role.PROFESSOR, Role.MANAGER, Role.ADMIN):
            client = self.second_client(make_user(role, teacher=self.alice if role == Role.PROFESSOR else None))
            self.assertEqual(client.get(url("home")).status_code, 200, role)
            self.assertEqual(client.get(url("report", "presence")).status_code, 200, role)
            self.assertEqual(client.get(url("report_csv", "presence")).status_code, 200, role)

    def test_menu_selon_le_role(self):
        reader = self.second_client(make_user(Role.READER)).get(url("home")).content.decode()
        self.assertNotIn(url("builder"), reader)
        self.assertNotIn(url("export_all"), reader)
        manager = self.second_client(make_user(Role.MANAGER)).get(url("home")).content.decode()
        self.assertIn(url("builder"), manager)
        self.assertNotIn(url("export_all"), manager)
        admin = self.client.get(url("home")).content.decode()
        self.assertIn(url("builder"), admin)
        self.assertIn(url("export_all"), admin)


class PerimetreTests(ReportsTestCase):
    def setUp(self):
        super().setUp()
        self.bruno_only = self.second_client(self.restricted_manager(self.bruno, role=Role.READER))

    def test_un_lecteur_restreint_ne_voit_pas_les_autres_professeurs(self):
        for slug in SLUGS:
            response = self.report(slug, client=self.bruno_only)
            self.assertEqual(response.status_code, 200, slug)
            html = response.content.decode()
            self.assertNotIn("Alice Martin", html, slug)
            csv_text = self.report_csv(slug, client=self.bruno_only).content.decode("utf-8-sig")
            self.assertNotIn("Alice", csv_text, slug)

    def test_les_chiffres_sont_ceux_du_perimetre(self):
        _, table = self.table_of(self.report("professeurs", client=self.bruno_only))
        self.assertEqual([row["label"] for row in table.rows], ["Bruno Petit"])
        self.assertEqual(table.total["total"], 2)
        _, table = self.table_of(self.report("instruments", client=self.bruno_only))
        self.assertEqual({row["label"]: row["total"] for row in table.rows}, {"Flûte": 2})
        _, table = self.table_of(self.report("annulations", client=self.bruno_only))
        self.assertEqual((table.total["total"], table.total["cancelled"]), (3, 1))
        response = self.get("home", client=self.bruno_only, **{"du": "2026-03-01", "au": "2026-04-30"})
        self.assertEqual({k.label: k.value for k in response.context["kpis"]}["Rendez-vous"], "2")

    def test_choisir_un_professeur_hors_perimetre_est_refuse(self):
        response = self.report("professeurs", client=self.bruno_only, prof=self.alice.id)
        self.assertContains(response, "error-summary")
        self.assertNotContains(response, "Alice Martin")
        self.assertNotIn("result", response.context)
        csv_response = self.report_csv("professeurs", client=self.bruno_only, prof=self.alice.id)
        self.assertEqual(csv_response.status_code, 302)  # renvoi vers la page d'erreur, aucun chiffre

    def test_identifiant_de_professeur_inexistant(self):
        response = self.report("professeurs", prof=999999)
        self.assertContains(response, "error-summary")

    def test_menu_des_professeurs_limite_au_perimetre(self):
        response = self.report("professeurs", client=self.bruno_only)
        options = [label for _, label in response.context["form"].fields["prof"].choices]
        self.assertEqual(options, ["Tous les professeurs de mon périmètre", "Bruno Petit"])

    def test_un_professeur_voit_tous_les_agendas(self):
        client = self.second_client(make_user(Role.PROFESSOR, teacher=self.bruno))
        _, table = self.table_of(self.report("professeurs", client=client))
        self.assertEqual(table.total["total"], 10)

    def test_gestionnaire_limite(self):
        client = self.second_client(self.restricted_manager(self.alice))
        _, table = self.table_of(self.report("presence", client=client))
        self.assertEqual((table.total["attended"], table.total["absent"], table.total["unrecorded"]), (5, 2, 1))

    def test_perimetre_vide(self):
        nobody = self.second_client(make_user(Role.READER, all_teachers=False))
        for slug in SLUGS:
            response = nobody.get(url("report", slug) + "?du=2026-03-01&au=2026-04-30")
            self.assertEqual(response.status_code, 200, slug)
            self.assertNotIn("Alice", response.content.decode())
        home = nobody.get(url("home") + "?du=2026-03-01&au=2026-04-30")
        self.assertContains(home, "Aucun professeur ne fait partie de votre périmètre")
        self.assertEqual(nobody.get(url("report_csv", "professeurs") + "?du=2026-03-01&au=2026-04-30").status_code, 200)

    def test_nouveau_professeur_dans_un_perimetre_complet(self):
        """Un lecteur « tous les professeurs » voit aussi les professeurs créés après son compte."""
        reader = self.second_client(make_user(Role.READER, all_teachers=True))
        Teacher.objects.create(display_name="Camille Nouveau")
        response = self.report("professeurs", client=reader)
        self.assertContains(response, "Camille Nouveau")

    def test_gestionnaire_restreint_au_perimetre_modifie(self):
        manager = self.restricted_manager(self.bruno)
        client = self.second_client(manager)
        manager.perimeter.add(self.alice)
        _, table = self.table_of(self.report("professeurs", client=client))
        self.assertEqual(table.total["total"], 10)
        manager.perimeter.remove(self.alice)
        _, table = self.table_of(self.report("professeurs", client=client))
        self.assertEqual(table.total["total"], 2)


class DonneesPersonnellesTests(ReportsTestCase):
    """Ni e-mail, ni téléphone, ni nom ou prénom d'élève, quelle que soit l'habilitation de l'agent."""

    def test_aucune_coordonnee_dans_les_pages_et_les_exports(self):
        # Administrateur avec accès à toutes les coordonnées : les rapports n'en contiennent pourtant aucune.
        responses = [self.get("home", **{"du": "2026-03-01", "au": "2026-04-30"})]
        for slug in SLUGS:
            responses.append(self.report(slug))
            responses.append(self.report_csv(slug))
        responses.append(self.report("periode", par="week"))
        responses.append(self.report("periode", par="month"))
        for dims in ("teacher", "instrument", "class", "status", "source", "day"):
            query = {"dim1": dims, "mesure": "count", "periode": "custom", "du": "2026-03-01", "au": "2026-04-30",
                     "tri": "dimension", "sens": "asc"}
            responses.append(self.get("builder", **query))
            responses.append(self.get("builder_csv", **query))
        for response in responses:
            self.assertEqual(response.status_code, 200)
            assert_no_personal_data(self, response.content.decode("utf-8-sig"))

    def test_aucun_nom_d_eleve_meme_pour_un_autre_role(self):
        for role in (Role.READER, Role.MANAGER, Role.PROFESSOR):
            teacher = self.alice if role == Role.PROFESSOR else None
            client = self.second_client(make_user(role, contacts="all", teacher=teacher))
            for slug in SLUGS:
                assert_no_personal_data(self, self.report(slug, client=client).content.decode())

    def test_les_noms_saisis_sont_echappes(self):
        Teacher.objects.create(display_name="<b>Gras</b> & Cie")
        html = self.report("professeurs").content.decode()
        self.assertNotIn("<b>Gras</b>", html)
        self.assertIn("&lt;b&gt;Gras&lt;/b&gt; &amp; Cie", html)

    def test_instrument_saisi_echappe_dans_la_page(self):
        from reports.tests.helpers import book

        book(self.alice, "2026-03-17", "14:00", instrument="<img src=x onerror=alert(1)>")
        html = self.report("instruments").content.decode()
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)


class SecuriteGetTests(ReportsTestCase):
    def test_les_pages_de_consultation_ne_modifient_aucune_donnee(self):
        from core.models import Booking, SavedReport

        before = (Booking.objects.count(), SavedReport.objects.count(), StaffUser.objects.count())
        for slug in SLUGS:
            self.report(slug)
            self.report_csv(slug)
        self.get("builder")
        self.get("saved_list")
        self.get("export_all")
        self.assertEqual((Booking.objects.count(), SavedReport.objects.count(), StaffUser.objects.count()), before)

    def test_methodes_non_autorisees(self):
        for address in (url("home"), url("report", "presence"), url("report_csv", "presence"), url("builder"),
                        url("builder_csv"), url("saved_list")):
            response = self.client.post(address, {})
            self.assertEqual(response.status_code, 405, address)

    def test_pages_jamais_mises_en_cache(self):
        self.assertIn("no-store", self.report("presence")["Cache-Control"])
        self.assertIn("no-store", self.report_csv("presence")["Cache-Control"])

    def test_les_csv_contiennent_des_donnees_pas_de_script(self):
        lines = csv_lines(self.report_csv("instruments"))
        self.assertEqual(lines[0][0], "Instrument")
