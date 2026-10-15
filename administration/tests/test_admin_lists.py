"""Listes des instruments et des classes : ajout, renommage, ordre, désactivation, suppression (EF-03, EF-18)."""

from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from core.models import Instrument, SchoolClass, SecurityEvent
from core.tests.factories import make_booking, make_teacher, next_weekday


class ListPageTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        SchoolClass.objects.create(name="Cycle 1", position=1)

    def test_les_deux_listes_sont_affichees(self):
        response = self.client.get(url("lists"))
        self.assertContains(response, "Violon")
        self.assertContains(response, "Cycle 1")
        self.assertContains(response, 'id="liste-instruments"')
        self.assertContains(response, 'id="liste-classes"')

    def test_une_valeur_utilisee_indique_son_nombre_de_rendez_vous(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="violon")  # la casse ne compte pas
        make_booking(teacher, next_weekday(1, hour=15), instrument="Violon")
        response = self.client.get(url("lists"))
        row = next(r for s in response.context["sections"] for r in s["rows"] if r["item"] == self.instrument)
        self.assertEqual(row["used"], 2)
        self.assertNotContains(response, url("list_item_delete", kind="instruments", pk=self.instrument.pk))

    def test_une_valeur_jamais_utilisee_peut_etre_supprimee(self):
        self.assertContains(
            self.client.get(url("lists")), url("list_item_delete", kind="instruments", pk=self.instrument.pk)
        )

    def test_libelles_distincts_pour_les_deux_formulaires_d_ajout(self):
        html = self.client.get(url("lists")).content.decode()
        self.assertIn("Nouvel instrument", html)
        self.assertIn("Nouvelle classe", html)

    def test_noms_html_echappes(self):
        Instrument.objects.create(name="<b>Gras</b><script>alert(1)</script>", position=9)
        html = self.client.get(url("lists")).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<b>Gras</b>", html)
        self.assertIn("&lt;b&gt;Gras&lt;/b&gt;", html)


class ListAddTests(AdminTestCase):
    def add(self, kind, name):
        return self.client.post(url("lists"), {"kind": kind, f"{kind}-name": name})

    def test_ajout_d_un_instrument_en_fin_de_liste(self):
        response = self.add("instruments", "  Flûte   traversière ")
        self.assertRedirects(response, url("lists") + "#liste-instruments", fetch_redirect_response=False)
        item = Instrument.objects.get(name="Flûte traversière")
        self.assertTrue(item.active)
        self.assertEqual(item.position, self.instrument.position + 1)
        event = SecurityEvent.objects.get(kind="admin_list_item_created")
        self.assertEqual((event.detail["list"], event.detail["item"]), ("instruments", "Flûte traversière"))

    def test_ajout_d_une_classe(self):
        self.add("classes", "Cycle 2")
        self.assertTrue(SchoolClass.objects.filter(name="Cycle 2").exists())
        self.assertFalse(Instrument.objects.filter(name="Cycle 2").exists())

    def test_doublon_refuse_sans_tenir_compte_de_la_casse(self):
        response = self.add("instruments", "VIOLON")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce libellé existe déjà")
        self.assertContains(response, 'id="error-summary"')
        self.assertEqual(Instrument.objects.count(), 1)

    def test_libelle_vide_ou_trop_long_refuse(self):
        for name in ("", "   ", "x" * 81):
            with self.subTest(name=name):
                self.assertEqual(self.add("instruments", name).status_code, 200)
        self.assertEqual(Instrument.objects.count(), 1)

    def test_le_meme_libelle_peut_exister_dans_les_deux_listes(self):
        self.add("classes", "Violon")
        self.assertTrue(SchoolClass.objects.filter(name="Violon").exists())

    def test_type_de_liste_inconnu(self):
        self.assertEqual(self.client.post(url("lists"), {"kind": "couleurs", "couleurs-name": "x"}).status_code, 404)
        self.assertEqual(self.client.post(url("lists"), {"name": "x"}).status_code, 404)

    def test_erreur_liee_au_champ(self):
        html = self.add("instruments", "violon").content.decode()
        self.assertIn('aria-invalid="true"', html)
        self.assertIn('aria-describedby="erreur-instruments-name"', html)
        self.assertIn('href="#id_instruments-name"', html)


class ListEditTests(AdminTestCase):
    def test_renommage_journalise(self):
        response = self.client.post(
            url("list_item_edit", kind="instruments", pk=self.instrument.pk), {"name": "Violon alto", "active": "on"}
        )
        self.assertRedirects(response, url("lists") + "#liste-instruments", fetch_redirect_response=False)
        self.instrument.refresh_from_db()
        self.assertEqual(self.instrument.name, "Violon alto")
        event = SecurityEvent.objects.get(kind="admin_list_item_updated")
        self.assertEqual(event.detail["changes"]["name"], {"old": "Violon", "new": "Violon alto"})

    def test_renommer_une_valeur_utilisee_previent_que_les_rendez_vous_gardent_l_ancien_libelle(self):
        make_booking(make_teacher(), next_weekday(1), instrument="Violon")
        response = self.client.post(
            url("list_item_edit", kind="instruments", pk=self.instrument.pk), {"name": "Alto", "active": "on"}
        )
        self.assertTrue(any("gardent l'ancien libellé" in text for text in messages_of(response)))
        # Les rendez-vous ne sont jamais réécrits.
        self.assertEqual(self.instrument.__class__.objects.get(pk=self.instrument.pk).name, "Alto")
        from core.models import Booking

        self.assertEqual(Booking.objects.get().instrument, "Violon")

    def test_decocher_actif_desactive(self):
        self.client.post(url("list_item_edit", kind="instruments", pk=self.instrument.pk), {"name": "Violon"})
        self.instrument.refresh_from_db()
        self.assertFalse(self.instrument.active)

    def test_nom_deja_pris_par_une_autre_valeur(self):
        Instrument.objects.create(name="Piano", position=2)
        response = self.client.post(
            url("list_item_edit", kind="instruments", pk=self.instrument.pk), {"name": "piano", "active": "on"}
        )
        self.assertContains(response, "Ce libellé existe déjà")
        self.instrument.refresh_from_db()
        self.assertEqual(self.instrument.name, "Violon")

    def test_conserver_son_propre_nom_est_permis(self):
        response = self.client.post(
            url("list_item_edit", kind="instruments", pk=self.instrument.pk), {"name": "violon", "active": "on"}
        )
        self.assertEqual(response.status_code, 302)  # seule la casse change : ce n'est pas un doublon

    def test_aucune_modification(self):
        response = self.client.post(
            url("list_item_edit", kind="instruments", pk=self.instrument.pk), {"name": "Violon", "active": "on"}
        )
        self.assertTrue(any("Aucune modification" in text for text in messages_of(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_list_item_updated").exists())

    def test_mauvais_type_de_liste_pour_cet_identifiant(self):
        self.assertEqual(self.client.get(url("list_item_edit", kind="classes", pk=self.instrument.pk)).status_code, 404)


class ListToggleOrderDeleteTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.piano = Instrument.objects.create(name="Piano", position=2)
        self.chant = Instrument.objects.create(name="Chant", position=3)

    def names(self):
        return list(Instrument.objects.values_list("name", flat=True))

    def test_desactivation_puis_reactivation(self):
        self.client.post(url("list_item_toggle", kind="instruments", pk=self.piano.pk))
        self.piano.refresh_from_db()
        self.assertFalse(self.piano.active)
        self.client.post(url("list_item_toggle", kind="instruments", pk=self.piano.pk))
        self.piano.refresh_from_db()
        self.assertTrue(self.piano.active)
        self.assertEqual(SecurityEvent.objects.filter(kind="admin_list_item_activation").count(), 2)

    def test_une_valeur_desactivee_disparait_du_formulaire_public_mais_reste_sur_les_rendez_vous(self):
        booking = make_booking(make_teacher(), next_weekday(1), instrument="Piano")
        self.client.post(url("list_item_toggle", kind="instruments", pk=self.piano.pk))
        booking.refresh_from_db()
        self.assertEqual(booking.instrument, "Piano")
        active = Instrument.objects.filter(active=True).values_list("name", flat=True)
        self.assertEqual(list(active), ["Violon", "Chant"])

    def test_ordre(self):
        self.client.post(url("list_item_move", kind="instruments", pk=self.chant.pk), {"direction": "up"})
        self.assertEqual(self.names(), ["Violon", "Chant", "Piano"])
        self.client.post(url("list_item_move", kind="instruments", pk=self.violon_pk()), {"direction": "down"})
        self.assertEqual(self.names(), ["Chant", "Violon", "Piano"])
        self.client.post(url("list_item_move", kind="instruments", pk=self.piano.pk), {"direction": "down"})
        self.assertEqual(self.names(), ["Chant", "Violon", "Piano"])  # déjà en dernier

    def violon_pk(self):
        return self.instrument.pk

    def test_sens_invalide(self):
        response = self.client.post(url("list_item_move", kind="instruments", pk=self.piano.pk), {"direction": "x"})
        self.assertEqual(response.status_code, 404)

    def test_suppression_d_une_valeur_inutilisee_avec_confirmation(self):
        page = self.client.get(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertContains(page, "Avant de confirmer")
        self.assertTrue(Instrument.objects.filter(pk=self.piano.pk).exists())
        response = self.client.post(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertRedirects(response, url("lists") + "#liste-instruments", fetch_redirect_response=False)
        self.assertFalse(Instrument.objects.filter(pk=self.piano.pk).exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_list_item_deleted").exists())

    def test_jamais_de_suppression_d_une_valeur_utilisee(self):
        make_booking(make_teacher(), next_weekday(1), instrument="Piano")
        for method in (self.client.get, self.client.post):
            response = method(url("list_item_delete", kind="instruments", pk=self.piano.pk))
            self.assertRedirects(response, url("lists") + "#liste-instruments", fetch_redirect_response=False)
        self.assertTrue(Instrument.objects.filter(pk=self.piano.pk).exists())
        self.assertTrue(any("Désactivez-le" in text for text in messages_of(response)))

    def test_une_classe_utilisee_n_est_pas_supprimable_non_plus(self):
        school_class = SchoolClass.objects.create(name="Cycle 3", position=1)
        make_booking(make_teacher(), next_weekday(1), class_name="Cycle 3")
        self.client.post(url("list_item_delete", kind="classes", pk=school_class.pk))
        self.assertTrue(SchoolClass.objects.filter(pk=school_class.pk).exists())
