"""Liste des instruments : ajout, renommage, ordre, désactivation, suppression (EF-03, EF-18).

La classe n'est plus demandée : son ancienne liste n'est plus gérée (adresses « listes/classes/… » ramenées à la page,
sans effet). Supprimer ou renommer un instrument déjà utilisé ne modifie jamais les rendez-vous : ils gardent leur
libellé, et l'ancien libellé reste connu de la liste, caché (« retiré »), pour l'anonymisation.
"""

import datetime as dt

from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core import timeutils
from core.models import Booking, Instrument, SchoolClass, SecurityEvent, StaffUser
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services as notifications
from public.forms import BookingForm

# Après une action qui affiche un message : la liste SANS ancre (le message, en haut de page, reçoit le focus).
LISTS = url("lists")


class ListPageTests(AdminTestCase):
    def test_seule_la_liste_des_instruments_est_affichee(self):
        SchoolClass.objects.create(name="Cycle 1", position=1)
        response = self.client.get(url("lists"))
        self.assertContains(response, "Violon")
        self.assertContains(response, 'id="liste-instruments"')
        # Espace « Formulaire de réservation » de l'onglet Réglages (version 0.7.0-rc2).
        self.assertEqual(response.context["page_title"], "Formulaire de réservation")
        self.assertNotContains(response, 'id="liste-classes"')
        self.assertNotContains(response, "Cycle 1")
        self.assertNotContains(response, "Nouvelle classe")

    def test_une_valeur_utilisee_indique_son_nombre_de_rendez_vous_et_reste_supprimable(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="violon")  # la casse ne compte pas
        make_booking(teacher, next_weekday(1, hour=15), instrument="Violon")
        response = self.client.get(url("lists"))
        row = next(r for s in response.context["sections"] for r in s["rows"] if r["item"] == self.instrument)
        self.assertEqual(row["used"], 2)
        self.assertContains(response, url("list_item_delete", kind="instruments", pk=self.instrument.pk))

    def test_un_instrument_ecrit_autrement_compte_pour_l_instrument_de_la_liste(self):
        # Même comparaison que le formulaire des agents et l'anonymisation : sans majuscules, accents ni espaces.
        flute = Instrument.objects.create(name="Flûte", position=2)
        traversiere = Instrument.objects.create(name="Flûte traversière", position=3)
        teacher = make_teacher()
        for hour, label in enumerate(("Flûte", "flute", "FLUTE", "flute traversiere", "Flûte  Traversière")):
            make_booking(teacher, next_weekday(1, hour=9 + hour), instrument=label)
        response = self.client.get(url("lists"))
        used = {r["item"].pk: r["used"] for s in response.context["sections"] for r in s["rows"]}
        self.assertEqual((used[flute.pk], used[traversiere.pk], used[self.instrument.pk]), (3, 2, 0))
        self.assertContains(response, "3 rendez-vous")

    def test_une_valeur_jamais_utilisee_peut_etre_supprimee(self):
        self.assertContains(
            self.client.get(url("lists")), url("list_item_delete", kind="instruments", pk=self.instrument.pk)
        )

    def test_un_instrument_retire_n_est_pas_affiche(self):
        Instrument.objects.create(name="Ocarina", position=2, active=False, retired=True)
        response = self.client.get(url("lists"))
        self.assertNotContains(response, "Ocarina")
        names = [r["item"].name for s in response.context["sections"] for r in s["rows"]]
        self.assertEqual(names, ["Violon"])

    def test_noms_html_echappes(self):
        Instrument.objects.create(name="<b>Gras</b><script>alert(1)</script>", position=9)
        html = self.client.get(url("lists")).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<b>Gras</b>", html)
        self.assertIn("&lt;b&gt;Gras&lt;/b&gt;", html)

    def test_reservee_aux_administrateurs(self):
        for role in (StaffUser.Role.READER, StaffUser.Role.PROFESSOR):  # version 1.4.0 : le gestionnaire les a
            with self.subTest(role=role):
                agent = make_user(role=role, contacts="all")
                login(self.client, agent)
                self.assertEqual(self.client.get(url("lists")).status_code, 403)
                response = self.client.post(url("lists"), {"kind": "instruments", "instruments-name": "Harpe"})
                self.assertEqual(response.status_code, 403)
        self.assertFalse(Instrument.objects.filter(name="Harpe").exists())


class ListAddTests(AdminTestCase):
    def add(self, name, kind="instruments"):
        return self.client.post(url("lists"), {"kind": kind, f"{kind}-name": name})

    def test_ajout_d_un_instrument_en_fin_de_liste(self):
        response = self.add("  Flûte   traversière ")
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        item = Instrument.objects.get(name="Flûte traversière")
        self.assertTrue(item.active)
        self.assertFalse(item.retired)
        self.assertEqual(item.position, self.instrument.position + 1)
        event = SecurityEvent.objects.get(kind="admin_list_item_created")
        self.assertEqual((event.detail["list"], event.detail["item"]), ("instruments", "Flûte traversière"))

    def test_doublon_refuse_sans_tenir_compte_de_la_casse(self):
        response = self.add("VIOLON")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce libellé existe déjà")
        self.assertContains(response, 'id="error-summary"')
        self.assertEqual(Instrument.objects.count(), 1)

    def test_doublon_ecrit_autrement_refuse_avec_l_ecriture_de_la_liste(self):
        Instrument.objects.create(name="Flûte traversière", position=2)
        for typed in ("Flute traversiere", "FLÛTE  TRAVERSIÈRE", "flûte traversière"):
            with self.subTest(typed=typed):
                response = self.add(typed)
                self.assertEqual(response.status_code, 200)
                self.assertContains(
                    response,
                    "Ce libellé existe déjà dans la liste, écrit «\u00a0Flûte traversière\u00a0»\u00a0: pour changer "
                    "son écriture, choisissez «\u00a0Modifier\u00a0» sur sa ligne.",
                )
        response = self.add("Flûte traversière")
        self.assertContains(response, "Ce libellé existe déjà dans la liste.")
        self.assertEqual(Instrument.objects.count(), 2)

    def test_libelle_vide_ou_trop_long_refuse(self):
        for name in ("", "   ", "x" * 81):
            with self.subTest(name=name):
                self.assertEqual(self.add(name).status_code, 200)
        self.assertEqual(Instrument.objects.count(), 1)

    def test_type_de_liste_inconnu(self):
        self.assertEqual(self.client.post(url("lists"), {"kind": "couleurs", "couleurs-name": "x"}).status_code, 404)
        self.assertEqual(self.client.post(url("lists"), {"name": "x"}).status_code, 404)

    def test_l_ancienne_liste_des_classes_n_accepte_plus_d_ajout(self):
        response = self.add("Cycle 2", kind="classes")
        self.assertRedirects(response, url("lists"), fetch_redirect_response=False)
        self.assertFalse(SchoolClass.objects.exists())
        self.assertTrue(any("La classe n'est plus demandée" in text for text in messages_of(response)))

    def test_erreur_liee_au_champ(self):
        html = self.add("violon").content.decode()
        self.assertIn('aria-invalid="true"', html)
        self.assertIn('aria-describedby="erreur-instruments-name"', html)
        self.assertIn('href="#id_instruments-name"', html)

    def test_ajouter_le_libelle_d_un_instrument_retire_le_remet_dans_la_liste(self):
        Instrument.objects.create(name="Piano", position=2)
        ocarina = Instrument.objects.create(name="Ocarina", position=1, active=False, retired=True)
        Instrument.objects.create(name="OCARINA", position=1, active=False, retired=True)  # doublon caché
        response = self.add("ocarina")
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        ocarina.refresh_from_db()
        self.assertEqual(ocarina.name, "ocarina")
        self.assertTrue(ocarina.active)
        self.assertFalse(ocarina.retired)
        self.assertEqual(ocarina.position, 3)  # à la fin de la liste
        self.assertEqual(Instrument.objects.filter(name__iexact="ocarina").count(), 1)


    def test_ajouter_un_instrument_retire_ecrit_autrement_le_remet_dans_la_liste(self):
        flute = Instrument.objects.create(name="Flûte", position=1, active=False, retired=True)
        Instrument.objects.create(name="flute", position=1, active=False, retired=True)  # doublon caché
        response = self.add("Flute")
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        flute.refresh_from_db()
        self.assertEqual((flute.name, flute.active, flute.retired), ("Flute", True, False))
        self.assertEqual(list(Instrument.objects.values_list("name", flat=True).order_by("pk")), ["Violon", "Flute"])


class ListEditTests(AdminTestCase):
    def edit(self, data, pk=None):
        return self.client.post(url("list_item_edit", kind="instruments", pk=pk or self.instrument.pk), data)

    def test_renommage_journalise(self):
        response = self.edit({"name": "Violon alto", "active": "on"})
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        self.instrument.refresh_from_db()
        self.assertEqual(self.instrument.name, "Violon alto")
        event = SecurityEvent.objects.get(kind="admin_list_item_updated")
        self.assertEqual(event.detail["changes"]["name"], {"old": "Violon", "new": "Violon alto"})
        # Jamais utilisé : l'ancien libellé n'est gardé nulle part.
        self.assertFalse(Instrument.objects.filter(name="Violon").exists())

    def test_renommer_une_valeur_utilisee_ne_touche_pas_aux_rendez_vous_et_garde_l_ancien_libelle(self):
        booking = make_booking(make_teacher(), next_weekday(1), instrument="Violon")
        version = booking.version
        response = self.edit({"name": "Alto", "active": "on"})
        self.assertIn(
            "«\u00a0Alto\u00a0» est enregistré. Le rendez-vous déjà pris garde l'ancien libellé «\u00a0Violon\u00a0»\u00a0: "
            "il reste tel qu'il a été saisi.",
            messages_of(response),
        )
        self.assertEqual(Instrument.objects.get(pk=self.instrument.pk).name, "Alto")
        booking.refresh_from_db()
        self.assertEqual((booking.instrument, booking.version), ("Violon", version))
        # L'ancien libellé reste connu de la liste, caché et jamais proposé (anonymisation).
        kept = Instrument.objects.get(name="Violon")
        self.assertTrue(kept.retired)
        self.assertFalse(kept.active)
        shown = [r["item"].name for s in self.client.get(url("lists")).context["sections"] for r in s["rows"]]
        self.assertEqual(shown, ["Alto"])

    def test_renommer_une_valeur_utilisee_par_plusieurs_rendez_vous_accorde_au_pluriel(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="Violon")
        make_booking(teacher, next_weekday(1, hour=15), instrument="violon")
        response = self.edit({"name": "Alto", "active": "on"})
        # Écrit de deux façons : chacun garde le sien, les deux sont cités.
        self.assertIn(
            "«\u00a0Alto\u00a0» est enregistré. Les 2 rendez-vous déjà pris gardent leur libellé "
            "(«\u00a0Violon\u00a0», «\u00a0violon\u00a0»)\u00a0: ils restent tels qu'ils ont été saisis.",
            messages_of(response),
        )

    def test_renommer_une_valeur_utilisee_par_plusieurs_rendez_vous_ecrits_pareil(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="Violon")
        make_booking(teacher, next_weekday(1, hour=15), instrument="Violon")
        response = self.edit({"name": "Alto", "active": "on"})
        self.assertIn(
            "«\u00a0Alto\u00a0» est enregistré. Les 2 rendez-vous déjà pris gardent l'ancien libellé "
            "«\u00a0Violon\u00a0»\u00a0: ils restent tels qu'ils ont été saisis.",
            messages_of(response),
        )

    def test_page_de_modification_titre_et_nombre_de_rendez_vous_accordes(self):
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.instrument.pk))
        self.assertEqual(page.context["page_title"], "Modifier l'instrument «\u00a0Violon\u00a0»")
        self.assertContains(page, "<h1>Modifier l&#x27;instrument «\u00a0Violon\u00a0»</h1>", html=True)
        self.assertContains(page, "<title>Modifier l&#x27;instrument «\u00a0Violon\u00a0» · Administration")
        self.assertNotContains(page, "utilise déjà cette valeur")
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="Violon")
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.instrument.pk))
        self.assertContains(page, "1 rendez-vous utilise déjà cette valeur. Si vous la renommez, il garde le libellé")
        make_booking(teacher, next_weekday(1, hour=15), instrument="Violon")
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.instrument.pk))
        self.assertContains(page, "2 rendez-vous utilisent déjà cette valeur. Si vous la renommez, ils gardent")

    def test_page_de_modification_compte_et_montre_les_ecritures_differentes(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), instrument="violon")
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.instrument.pk))
        self.assertContains(page, "1 rendez-vous utilise déjà cette valeur.")
        self.assertContains(page, "Libellé enregistré dans ce rendez-vous\u00a0: «\u00a0violon\u00a0».")
        make_booking(teacher, next_weekday(1, hour=15), instrument="Violon")
        make_booking(teacher, next_weekday(1, hour=16), instrument="VIOLON")
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.instrument.pk))
        self.assertContains(page, "3 rendez-vous utilisent déjà cette valeur.")
        self.assertContains(
            page,
            "Libellés enregistrés dans ces rendez-vous\u00a0: «\u00a0VIOLON\u00a0», «\u00a0Violon\u00a0», "
            "«\u00a0violon\u00a0».",
        )

    def test_page_de_modification_sans_ecriture_differente_ne_liste_pas_les_libelles(self):
        make_booking(make_teacher(), next_weekday(1), instrument="Violon")
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.instrument.pk))
        self.assertNotContains(page, "Libellé enregistré")

    def test_renommer_une_valeur_utilisee_seulement_ecrite_autrement_garde_l_ancien_libelle(self):
        flute = Instrument.objects.create(name="Flûte", position=2)
        booking = make_booking(make_teacher(), next_weekday(1), instrument="flute")
        version = booking.version
        response = self.edit({"name": "Flûte traversière", "active": "on"}, pk=flute.pk)
        self.assertIn(
            "«\u00a0Flûte traversière\u00a0» est enregistré. Le rendez-vous déjà pris garde son libellé "
            "«\u00a0flute\u00a0»\u00a0: il reste tel qu'il a été saisi.",
            messages_of(response),
        )
        booking.refresh_from_db()
        self.assertEqual((booking.instrument, booking.version), ("flute", version))
        # L'ancien libellé « Flûte » reste connu (caché) : il couvre « flute » à l'anonymisation.
        self.assertTrue(Instrument.objects.get(name="Flûte").retired)

    def test_changer_seulement_les_accents_ne_garde_pas_de_copie(self):
        flute = Instrument.objects.create(name="Flute", position=2)
        make_booking(make_teacher(), next_weekday(1), instrument="Flute")
        self.edit({"name": "Flûte", "active": "on"}, pk=flute.pk)
        self.assertEqual(list(Instrument.objects.values_list("name", flat=True).order_by("pk")), ["Violon", "Flûte"])

    def test_prendre_le_libelle_d_un_instrument_retire_ecrit_autrement_le_remplace(self):
        Instrument.objects.create(name="flute", position=5, active=False, retired=True)
        response = self.edit({"name": "Flûte", "active": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(Instrument.objects.values_list("name", "retired")), [("Flûte", False)])

    def test_nom_deja_pris_par_une_autre_valeur_ecrite_autrement(self):
        Instrument.objects.create(name="Flûte", position=2)
        response = self.edit({"name": "flute", "active": "on"})
        self.assertContains(response, "Ce libellé existe déjà dans la liste, écrit «\u00a0Flûte\u00a0»")
        self.instrument.refresh_from_db()
        self.assertEqual(self.instrument.name, "Violon")

    def test_doublon_d_une_ancienne_version_reste_modifiable(self):
        # « Flute » et « Flûte » ajoutés avant que la comparaison tienne compte des accents : chacun reste modifiable
        # (désactiver, changer la casse), sans devenir exactement l'autre.
        old = Instrument.objects.create(name="Flute", position=2)
        Instrument.objects.create(name="Flûte", position=3)
        self.assertEqual(self.edit({"name": "Flute"}, pk=old.pk).status_code, 302)
        old.refresh_from_db()
        self.assertFalse(old.active)
        self.assertEqual(self.edit({"name": "FLUTE", "active": "on"}, pk=old.pk).status_code, 302)
        response = self.edit({"name": "flûte", "active": "on"}, pk=old.pk)
        self.assertContains(response, "Ce libellé existe déjà dans la liste, écrit «\u00a0Flûte\u00a0»")
        old.refresh_from_db()
        self.assertEqual(old.name, "FLUTE")

    def test_changer_seulement_la_casse_ne_garde_pas_de_copie(self):
        make_booking(make_teacher(), next_weekday(1), instrument="Violon")
        self.edit({"name": "VIOLON", "active": "on"})
        self.assertEqual(list(Instrument.objects.values_list("name", flat=True)), ["VIOLON"])

    def test_prendre_le_libelle_d_un_instrument_retire_le_remplace(self):
        Instrument.objects.create(name="Alto", position=5, active=False, retired=True)
        response = self.edit({"name": "Alto", "active": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(Instrument.objects.values_list("name", "retired")), [("Alto", False)])

    def test_decocher_actif_desactive(self):
        self.edit({"name": "Violon"})
        self.instrument.refresh_from_db()
        self.assertFalse(self.instrument.active)

    def test_nom_deja_pris_par_une_autre_valeur(self):
        Instrument.objects.create(name="Piano", position=2)
        response = self.edit({"name": "piano", "active": "on"})
        self.assertContains(response, "Ce libellé existe déjà")
        self.instrument.refresh_from_db()
        self.assertEqual(self.instrument.name, "Violon")

    def test_conserver_son_propre_nom_est_permis(self):
        response = self.edit({"name": "violon", "active": "on"})
        self.assertEqual(response.status_code, 302)  # seule la casse change : ce n'est pas un doublon

    def test_aucune_modification(self):
        response = self.edit({"name": "Violon", "active": "on"})
        self.assertTrue(any("Aucune modification" in text for text in messages_of(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_list_item_updated").exists())

    def test_un_instrument_retire_ne_se_modifie_pas(self):
        hidden = Instrument.objects.create(name="Ocarina", position=2, active=False, retired=True)
        self.assertEqual(self.client.get(url("list_item_edit", kind="instruments", pk=hidden.pk)).status_code, 404)
        self.assertEqual(self.edit({"name": "Flûte", "active": "on"}, pk=hidden.pk).status_code, 404)

    def test_adresse_de_l_ancienne_liste_des_classes(self):
        school_class = SchoolClass.objects.create(name="Cycle 1", position=1)
        for pk in (self.instrument.pk, school_class.pk):
            response = self.client.get(url("list_item_edit", kind="classes", pk=pk))
            self.assertRedirects(response, url("lists"), fetch_redirect_response=False)
        response = self.client.post(url("list_item_edit", kind="classes", pk=school_class.pk), {"name": "Cycle 9"})
        self.assertRedirects(response, url("lists"), fetch_redirect_response=False)
        school_class.refresh_from_db()
        self.assertEqual(school_class.name, "Cycle 1")
        self.assertTrue(any("La classe n'est plus demandée" in text for text in messages_of(response)))


class ListToggleOrderDeleteTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.piano = Instrument.objects.create(name="Piano", position=2)
        self.chant = Instrument.objects.create(name="Chant", position=3)

    def names(self):
        return list(Instrument.objects.filter(retired=False).values_list("name", flat=True))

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
        self.client.post(url("list_item_move", kind="instruments", pk=self.instrument.pk), {"direction": "down"})
        self.assertEqual(self.names(), ["Chant", "Violon", "Piano"])
        self.client.post(url("list_item_move", kind="instruments", pk=self.piano.pk), {"direction": "down"})
        self.assertEqual(self.names(), ["Chant", "Violon", "Piano"])  # déjà en dernier

    def test_l_ordre_ignore_les_instruments_retires(self):
        # Un instrument retiré (caché) entre deux instruments affichés : « Monter » change bien l'ordre visible.
        Instrument.objects.create(name="Ocarina", position=2, active=False, retired=True)
        self.piano.position, self.chant.position = 3, 4
        self.piano.save()
        self.chant.save()
        self.client.post(url("list_item_move", kind="instruments", pk=self.piano.pk), {"direction": "up"})
        self.assertEqual(self.names(), ["Piano", "Violon", "Chant"])

    def test_sens_invalide(self):
        response = self.client.post(url("list_item_move", kind="instruments", pk=self.piano.pk), {"direction": "x"})
        self.assertEqual(response.status_code, 404)

    def test_suppression_d_une_valeur_inutilisee_avec_confirmation(self):
        page = self.client.get(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertContains(page, "Avant de confirmer")
        self.assertContains(page, "Aucun rendez-vous n&#x27;utilise l&#x27;instrument «\u00a0Piano\u00a0».")
        self.assertContains(page, "Supprimer cet instrument")
        self.assertTrue(Instrument.objects.filter(pk=self.piano.pk).exists())
        response = self.client.post(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        self.assertFalse(Instrument.objects.filter(pk=self.piano.pk).exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_list_item_deleted").exists())

    def test_suppression_d_une_valeur_utilisee_garde_les_rendez_vous(self):
        teacher = make_teacher()
        past = make_booking(teacher, next_weekday(1), instrument="Piano", status=Booking.Status.ATTENDED)
        upcoming = make_booking(teacher, next_weekday(2), instrument="piano")
        page = self.client.get(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        # « piano » est le même instrument écrit autrement : compté, et chacun garde son libellé.
        self.assertContains(
            page,
            "2 rendez-vous utilisent «\u00a0Piano\u00a0». Ils gardent leur libellé, dans leur fiche, les rapports "
            "et les exports. L&#x27;instrument ne sera plus proposé aux familles ni aux agents.",
        )
        self.assertContains(page, "Libellés enregistrés dans ces rendez-vous\u00a0: «\u00a0Piano\u00a0», «\u00a0piano\u00a0».")
        self.assertContains(page, "choisissez plutôt «\u00a0Retirer du formulaire\u00a0»")
        response = self.client.post(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        self.assertIn(
            "«\u00a0Piano\u00a0» est supprimé de la liste. Les 2 rendez-vous qui l'utilisent gardent leur libellé. "
            "Pour le proposer de nouveau, ajoutez-le à la liste.",
            messages_of(response),
        )
        # La ligne reste, retirée : cachée de la page, jamais proposée, toujours connue de l'anonymisation.
        self.piano.refresh_from_db()
        self.assertTrue(self.piano.retired)
        self.assertFalse(self.piano.active)
        self.assertEqual(self.names(), ["Violon", "Chant"])
        for booking, label in ((past, "Piano"), (upcoming, "piano")):
            version = booking.version
            booking.refresh_from_db()
            self.assertEqual((booking.instrument, booking.version), (label, version))
        self.assertNotIn("Piano", dict(BookingForm().fields["instrument"].choices))
        event = SecurityEvent.objects.get(kind="admin_list_item_deleted")
        self.assertEqual((event.detail["item"], event.detail["used"]), ("Piano", 2))
        # Un second envoi (double clic, retour arrière du navigateur) ne trouve plus la valeur.
        self.assertEqual(
            self.client.post(url("list_item_delete", kind="instruments", pk=self.piano.pk)).status_code, 404
        )

    def test_suppression_d_une_valeur_utilisee_par_un_seul_rendez_vous_accorde_au_singulier(self):
        booking = make_booking(make_teacher(), next_weekday(1), instrument="Piano")
        page = self.client.get(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertContains(
            page,
            "1 rendez-vous utilise «\u00a0Piano\u00a0». Il garde ce libellé, dans sa fiche, les rapports et les "
            "exports. L&#x27;instrument ne sera plus proposé aux familles ni aux agents.",
        )
        self.assertNotContains(page, "utilisent")
        response = self.client.post(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertIn(
            "«\u00a0Piano\u00a0» est supprimé de la liste. Le rendez-vous qui l'utilise garde ce libellé. "
            "Pour le proposer de nouveau, ajoutez-le à la liste.",
            messages_of(response),
        )
        booking.refresh_from_db()
        self.assertEqual(booking.instrument, "Piano")

    def test_suppression_d_un_instrument_utilise_seulement_ecrit_autrement(self):
        # Le seul rendez-vous écrit « flute » : « Flûte » est bien utilisé, il est retiré (pas effacé) de la liste.
        flute = Instrument.objects.create(name="Flûte", position=4)
        booking = make_booking(make_teacher(), next_weekday(1), instrument="flute")
        page = self.client.get(url("list_item_delete", kind="instruments", pk=flute.pk))
        self.assertContains(
            page,
            "1 rendez-vous utilise «\u00a0Flûte\u00a0». Il garde son libellé, dans sa fiche, les rapports et les "
            "exports.",
        )
        self.assertContains(page, "Libellé enregistré dans ce rendez-vous\u00a0: «\u00a0flute\u00a0».")
        self.assertNotContains(page, "Aucun rendez-vous")
        self.assertNotContains(page, "irréversible")
        response = self.client.post(url("list_item_delete", kind="instruments", pk=flute.pk))
        self.assertIn(
            "«\u00a0Flûte\u00a0» est supprimé de la liste. Le rendez-vous qui l'utilise garde son libellé. "
            "Pour le proposer de nouveau, ajoutez-le à la liste.",
            messages_of(response),
        )
        flute.refresh_from_db()
        self.assertEqual((flute.active, flute.retired), (False, True))
        booking.refresh_from_db()
        self.assertEqual(booking.instrument, "flute")
        self.assertEqual(SecurityEvent.objects.get(kind="admin_list_item_deleted").detail["used"], 1)

    def test_instrument_ecrit_autrement_et_supprime_reste_aux_statistiques_a_l_anonymisation(self):
        flute = Instrument.objects.create(name="Flûte", position=4)
        start = timeutils.aware(dt.date(2025, 1, 7), dt.time(10, 0))
        booking = make_booking(make_teacher(), start, instrument="flute", status=Booking.Status.ATTENDED)
        self.client.post(url("list_item_delete", kind="instruments", pk=flute.pk))
        notifications.purge_old_data(now=start + dt.timedelta(days=400))  # au-delà de la durée de conservation
        booking.refresh_from_db()
        self.assertIsNotNone(booking.anonymized_at)
        self.assertEqual(booking.instrument, "flute")

    def test_un_libelle_avec_des_accolades_s_affiche_tel_quel(self):
        odd = Instrument.objects.create(name="Cor {anglais}", position=4)
        make_booking(make_teacher(), next_weekday(1), instrument="Cor {anglais}")
        page = self.client.get(url("list_item_delete", kind="instruments", pk=odd.pk))
        self.assertContains(page, "1 rendez-vous utilise «\u00a0Cor {anglais}\u00a0»")
        response = self.edit_name(odd, "Cor anglais")
        self.assertTrue(any("«\u00a0Cor {anglais}\u00a0»" in text for text in messages_of(response)))

    def edit_name(self, item, name):
        return self.client.post(url("list_item_edit", kind="instruments", pk=item.pk), {"name": name, "active": "on"})

    def test_les_actions_sur_l_ancienne_liste_des_classes_ne_font_rien(self):
        school_class = SchoolClass.objects.create(name="Cycle 3", position=1)
        for name, data in (
            ("list_item_toggle", {}),
            ("list_item_move", {"direction": "up"}),
            ("list_item_delete", {}),
        ):
            with self.subTest(action=name):
                response = self.client.post(url(name, kind="classes", pk=school_class.pk), data)
                self.assertRedirects(response, url("lists"), fetch_redirect_response=False)
        response = self.client.get(url("list_item_delete", kind="classes", pk=school_class.pk))
        self.assertRedirects(response, url("lists"), fetch_redirect_response=False)
        school_class.refresh_from_db()
        self.assertTrue(school_class.active)
        self.assertFalse(SecurityEvent.objects.filter(kind__startswith="admin_list_item").exists())

    def test_type_de_liste_inconnu(self):
        response = self.client.post(url("list_item_toggle", kind="couleurs", pk=self.piano.pk))
        self.assertEqual(response.status_code, 404)
