"""Annulation en masse (EF-23) : pages de l'espace agents, droits, périmètre, coordonnées, idempotence."""

import datetime as dt
import re
from html import unescape

from django.test import Client

from core import timeutils
from core.models import Booking, BookingEvent, BulkCancellation, OutboundEmail, SecurityEvent
from core.services import tokens
from staff.tests.helpers import FAMILY_EMAIL, StaffTestCase

SPAM = "robot@spam.example"


class BulkTestCase(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.spam = [self.future_booking(hour=hour, email=SPAM) for hour in (9, 10, 11)]
        self.spam_bruno = self.future_booking(self.bruno, hour=9, email=SPAM)
        self.real = self.future_booking(hour=15, email="vraie.famille@example.fr")
        for booking in [*self.spam, self.spam_bruno, self.real]:
            tokens.issue_link(booking)

    def search(self, **params):
        return self.client.get(self.url("staff:bulk_search"), params)

    def text(self, response):
        return unescape(response.content.decode())

    def review(self, ids, **criteria):
        criteria.setdefault("email", SPAM)
        return self.client.post(self.url("staff:bulk_review"), {**criteria, "rdv": [str(pk) for pk in ids]})

    def confirm_data(self, review_response):
        """Champs du formulaire de confirmation tels que le navigateur les enverrait (choix par défaut)."""
        html = review_response.content.decode()
        form = html[html.index('action="/gestion/reservations/annulation-en-masse/confirmer"') :]
        form = form[: form.index("</form>")]
        data = {}
        for name, value in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form):
            data[name] = unescape(value)
        for name, value in re.findall(r'<input type="radio" name="([^"]+)" value="([^"]+)"[^>]*checked', form):
            data[name] = value
        return data

    def confirm(self, review_response, **changes):
        data = self.confirm_data(review_response)
        data.update(changes)
        return self.client.post(self.url("staff:bulk_confirm"), data)


class AccessTests(BulkTestCase):
    def test_reserve_aux_gestionnaires_et_administrateurs(self):
        for user, status in [
            (self.reader, 403),
            (self.reader_contacts, 403),
            (self.prof_alice, 403),
            (self.prof_carla, 403),
            (self.manager, 200),
            (self.admin, 200),
        ]:
            with self.subTest(role=user.role, user=user.pk):
                self.login(user)
                self.assertEqual(self.search().status_code, status)
                self.assertEqual(self.review([self.spam[0].pk]).status_code, 403 if status == 403 else 200)
        self.assertTrue(SecurityEvent.objects.filter(kind="staff_action_refused", detail__action="bulk_cancel").exists())

    def test_lecteur_ne_peut_rien_annuler_meme_en_forgeant_la_requete(self):
        self.login(self.reader_contacts)
        response = self.client.post(
            self.url("staff:bulk_confirm"),
            {"email": SPAM, "categorie": "fraude", "prevenir": "non", "cle": "a" * 32, "rdv": str(self.spam[0].pk)},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.refresh(self.spam[0]).status, Booking.Status.CONFIRMED)

    def test_anonyme_renvoye_a_la_connexion(self):
        response = Client().get(self.url("staff:bulk_search"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/connexion", response["Location"])

    def test_methodes(self):
        self.login(self.manager)
        self.assertEqual(self.client.get(self.url("staff:bulk_review")).status_code, 405)
        self.assertEqual(self.client.get(self.url("staff:bulk_confirm")).status_code, 405)
        self.assertEqual(self.client.post(self.url("staff:bulk_search")).status_code, 405)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        self.login(self.manager, client)
        response = client.post(self.url("staff:bulk_review"), {"email": SPAM, "rdv": [str(self.spam[0].pk)]})
        self.assertEqual(response.status_code, 403)
        response = client.post(
            self.url("staff:bulk_confirm"),
            {"email": SPAM, "categorie": "fraude", "prevenir": "non", "cle": "b" * 32, "rdv": str(self.spam[0].pk)},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.refresh(self.spam[0]).status, Booking.Status.CONFIRMED)

    def test_lien_depuis_la_liste_des_reservations(self):
        self.login(self.manager)
        self.assertContains(self.client.get(self.url("staff:bookings")), self.url("staff:bulk_search"))
        self.login(self.prof_alice)
        self.assertNotContains(self.client.get(self.url("staff:bookings")), self.url("staff:bulk_search"))


class SearchTests(BulkTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.manager)

    def test_premiere_visite_sans_resultat_ni_erreur(self):
        response = self.search()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "error-summary")
        self.assertNotContains(response, "trouvé")

    def test_au_moins_un_critere(self):
        response = self.search(statut="a_venir", origine="")
        self.assertContains(response, "Indiquez au moins un critère (adresse, domaine, période, professeur)")
        self.assertNotContains(response, 'name="rdv"')

    def test_adresse_exacte(self):
        response = self.search(email="ROBOT@spam.example")
        self.assertContains(response, "4 rendez-vous trouvés")
        self.assertEqual(len(re.findall(r'name="rdv"', self.html(response))), 4)
        self.assertNotContains(response, "vraie.famille")
        # Toutes les cases sont cochées par défaut, chacune avec un libellé.
        self.assertEqual(len(re.findall(r'name="rdv" value="\d+" id="rdv-\d+" checked', self.html(response))), 4)
        self.assertEqual(self.html(response).count('<label for="rdv-'), 4)

    def test_domaine_et_sous_domaines(self):
        sub = self.future_booking(hour=12, email="x@mail.spam.example")
        response = self.search(domaine="@Spam.Example")
        self.assertContains(response, "5 rendez-vous trouvés")
        self.assertContains(response, f'name="rdv" value="{sub.pk}"')
        self.assertContains(response, "spam.example (et ses sous-domaines)")

    def test_criteres_combines(self):
        response = self.search(email=SPAM, prof=str(self.bruno.pk))
        self.assertContains(response, "1 rendez-vous trouvé")
        self.assertContains(response, f'name="rdv" value="{self.spam_bruno.pk}"')

    def test_periode_de_creation(self):
        # Réservé le 15 juin 2020 à 10 h (heure fixe). Avant, la date de création réelle était ramenée en 2020 par
        # replace(year=2020) sur l'heure UTC : le 31 décembre de 23 h à minuit UTC, cela donnait le 1er janvier 2021
        # à Paris, et le test échouait (4 rendez-vous trouvés au lieu de 3).
        created_2020 = timeutils.aware(dt.date(2020, 6, 15), dt.time(10, 0))
        Booking.objects.filter(pk=self.spam[0].pk).update(created_at=created_2020)
        response = self.search(email=SPAM, cree_du="2021-01-01")
        self.assertContains(response, "3 rendez-vous trouvés")
        self.assertNotContains(response, f'name="rdv" value="{self.spam[0].pk}"')
        response = self.search(cree_au="2020-12-31")
        self.assertContains(response, "1 rendez-vous trouvé")

    def test_periode_du_rendez_vous_et_dates_invalides(self):
        response = self.search(email=SPAM, du="2099-01-01")
        self.assertContains(response, "Aucun rendez-vous trouvé")
        response = self.search(du="2030-02-01", au="2030-01-01")
        self.assertContains(response, "La date de fin ne peut pas précéder")

    def test_seulement_les_rendez_vous_a_venir_annulables(self):
        past = self.past_booking(email=SPAM)
        self.spam[1].status = Booking.Status.CANCELLED
        self.spam[1].save()
        response = self.search(email=SPAM)
        self.assertContains(response, "3 rendez-vous trouvés")
        self.assertNotContains(response, f'name="rdv" value="{past.pk}"')
        response = self.search(email=SPAM, statut="annule")
        self.assertContains(response, "1 rendez-vous trouvé")
        self.assertNotContains(response, 'name="rdv"')  # consultation seulement

    def test_trop_de_resultats(self):
        from staff import bulk

        original, bulk.MAX_RESULTS = bulk.MAX_RESULTS, 2
        try:
            response = self.search(email=SPAM)
        finally:
            bulk.MAX_RESULTS = original
        self.assertContains(response, "Plus de 2 rendez-vous correspondent")
        self.assertNotContains(response, 'name="rdv"')

    def test_accessibilite_du_tableau_et_des_boutons(self):
        html = self.html(self.search(email=SPAM))
        self.assertIn("<caption", html)
        self.assertIn('<th scope="col">', html)
        self.assertIn('class="button-row panel-padded hidden" data-bulk-toggles', html)  # sans script, les boutons ne s'affichent pas
        self.assertNotIn("<script>", html)
        self.assertNotIn(" style=", html)
        self.assertIn('src="/static/staff/bulk.js"', html)


class PerimeterAndContactsTests(BulkTestCase):
    def test_gestionnaire_limite_a_ses_professeurs(self):
        self.login(self.manager_alice)
        response = self.search(email=SPAM)
        self.assertContains(response, "3 rendez-vous trouvés")
        self.assertNotContains(response, f'name="rdv" value="{self.spam_bruno.pk}"')
        self.assertNotContains(response, "Bruno Durand")  # pas même dans la liste des professeurs
        # Un rendez-vous de Bruno ajouté à la main dans la requête est ignoré.
        review = self.review([self.spam[0].pk, self.spam_bruno.pk])
        self.assertContains(review, "1 rendez-vous sera annulé")
        response = self.confirm(review)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.spam_bruno).status, Booking.Status.CONFIRMED)
        self.assertEqual(self.refresh(self.spam[0]).status, Booking.Status.CANCELLED)

    def test_professeur_hors_perimetre_refuse_dans_le_filtre(self):
        self.login(self.manager_alice)
        response = self.search(prof=str(self.bruno.pk))
        self.assertContains(response, "Ce professeur n&#x27;est pas disponible")

    def test_sans_acces_aux_coordonnees(self):
        manager = self.make_manager(contacts="none")
        self.login(manager)
        response = self.search(email=SPAM, du="2000-01-01")
        self.assertNotContains(response, 'name="email"')
        self.assertNotContains(response, 'name="domaine"')
        self.assertContains(response, "réservée aux agents qui ont accès aux coordonnées")
        # Le critère e-mail envoyé quand même est ignoré : aucune adresse ne peut être devinée.
        self.assertContains(response, "5 rendez-vous trouvés")
        self.assertNotContains(response, SPAM)
        self.assertNotContains(response, FAMILY_EMAIL)

    def test_coordonnees_affichees_si_habilite(self):
        self.login(self.manager)
        self.assertContains(self.search(email=SPAM), SPAM)

    def make_manager(self, contacts):
        from core.tests.factories import make_user

        return make_user("manager", contacts=contacts)


class ReviewAndConfirmTests(BulkTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.manager)
        self.ids = [booking.pk for booking in self.spam]

    def test_recapitulatif_sans_effet(self):
        response = self.review(self.ids)
        self.assertEqual(response.status_code, 200)
        text = self.text(response)
        self.assertIn("3 rendez-vous seront annulés", text)
        self.assertIn(f"Adresse e-mail : {SPAM}", text)
        self.assertIn("Annuler ces 3 rendez-vous", text)
        data = self.confirm_data(response)
        # Par défaut : réservations frauduleuses, familles NON prévenues.
        self.assertEqual((data["categorie"], data["prevenir"]), ("fraude", "non"))
        self.assertRegex(data["cle"], r"^[0-9a-f]{32}$")
        self.assertEqual(sorted(int(pk) for pk in data["rdv"].split(",")), self.ids)
        self.assertFalse(Booking.objects.filter(status=Booking.Status.CANCELLED).exists())
        self.assertFalse(BulkCancellation.objects.exists())

    def test_une_partie_seulement_cochee(self):
        response = self.review(self.ids[:2])
        self.assertIn("2 rendez-vous seront annulés", self.text(response))
        self.confirm(response)
        self.assertEqual(self.refresh(self.spam[2]).status, Booking.Status.CONFIRMED)

    def test_rien_coche(self):
        response = self.review([])
        self.assertEqual(response.status_code, 302)
        self.assertIn("Cochez au moins un rendez-vous", self.messages_of(response)[0])

    def test_annulation_frauduleuse_sans_e_mail_aux_familles(self):
        response = self.confirm(self.review(self.ids))
        operation = BulkCancellation.objects.get()
        self.assertRedirects(response, self.url("staff:bulk_result", operation.pk), fetch_redirect_response=False)
        self.assertIn("Rendez-vous annulés : 3", self.messages_of(response)[0])
        for booking in self.spam:
            booking = self.refresh(booking)
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
            self.assertEqual(booking.cancellation_reason, "Réservation frauduleuse")
            event = booking.events.get(action=BookingEvent.Action.CANCELLED)
            self.assertEqual(event.changes["operation"], operation.pk)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_cancelled").exists())
        self.assertEqual(operation.cancelled_ids, self.ids)
        self.assertEqual((operation.requested, operation.skipped), (3, 0))
        self.assertTrue(operation.fraud)
        self.assertFalse(operation.notify_family)
        self.assertIsNotNone(operation.finished_at)
        event = SecurityEvent.objects.get(kind="staff_bulk_cancel")
        self.assertEqual(event.user, self.manager)
        self.assertEqual(event.detail["operation"], operation.pk)
        self.assertEqual(event.detail["cancelled"], 3)
        self.assertFalse(event.detail["family_notified"])
        # Un seul e-mail récapitulatif pour Alice, pas un par rendez-vous.
        self.assertEqual(OutboundEmail.objects.filter(kind="teacher_bulk_cancelled").count(), 1)
        self.assertFalse(OutboundEmail.objects.filter(kind="teacher_event").exists())

    def test_autre_motif_avec_e_mail_aux_familles(self):
        response = self.confirm(self.review(self.ids), categorie="autre", precision="Concert annulé", prevenir="oui")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.spam[0]).cancellation_reason, "Concert annulé")
        mails = OutboundEmail.objects.filter(kind="family_cancelled")
        self.assertEqual(mails.count(), 3)
        self.assertIn("Concert annulé", mails.first().body_text)

    def test_fraude_avec_e_mail_le_motif_n_est_pas_ecrit_aux_familles(self):
        """Une adresse usurpée ne doit pas recevoir « Réservation frauduleuse » : l'e-mail ne cite pas le motif."""
        self.confirm(self.review(self.ids), prevenir="oui", precision="robot")
        mails = OutboundEmail.objects.filter(kind="family_cancelled")
        self.assertEqual(mails.count(), 3)
        for mail in mails:
            self.assertNotIn("frauduleuse", mail.body_text.lower())
            self.assertNotIn("Motif", mail.body_text)
        self.assertEqual(self.refresh(self.spam[0]).cancellation_reason, "Réservation frauduleuse (robot)")

    def test_page_reaffichee_garde_le_choix_et_le_bouton_au_singulier(self):
        review = self.review(self.ids[:1])
        self.assertContains(review, "Annuler ce rendez-vous")
        response = self.confirm(review, categorie="autre", precision="", prevenir="non")
        self.assertContains(response, "data-bulk-bound", status_code=400)
        self.assertRegex(self.html(response), r'name="prevenir" value="non"[^>]*checked')

    def test_precision_ajoutee_au_motif_de_fraude(self):
        self.confirm(self.review(self.ids), precision="Robot du 12/10")
        self.assertEqual(self.refresh(self.spam[0]).cancellation_reason, "Réservation frauduleuse (Robot du 12/10)")

    def test_motif_obligatoire_et_erreurs_accessibles(self):
        review = self.review(self.ids)
        response = self.confirm(review, categorie="autre", precision="")
        self.assertEqual(response.status_code, 400)
        html = self.html(response)
        self.assertIn('class="error-summary"', html)
        self.assertIn('href="#id_precision"', html)
        self.assertIn("Précisez le motif", unescape(html))
        self.assertFalse(Booking.objects.filter(status=Booking.Status.CANCELLED).exists())
        # Sans motif ni choix d'e-mail : erreurs reliées aux groupes de boutons radio.
        data = self.confirm_data(review)
        data.pop("categorie")
        data.pop("prevenir")
        response = self.client.post(self.url("staff:bulk_confirm"), data)
        self.assertEqual(response.status_code, 400)
        html = self.html(response)
        self.assertIn('href="#id_categorie"', html)
        self.assertIn('<fieldset class="plain-fieldset has-error" id="id_categorie" tabindex="-1" aria-describedby="id_categorie_error"', html)
        self.assertIn('href="#id_prevenir"', html)

    def test_idempotent_double_clic_et_rechargement(self):
        review = self.review(self.ids)
        first = self.confirm(review)
        second = self.confirm(review)
        operation = BulkCancellation.objects.get()
        self.assertEqual(second.status_code, 302)
        self.assertEqual(second["Location"], self.url("staff:bulk_result", operation.pk))
        self.assertTrue(any("déjà été demandée" in text for text in self.messages_of(second)))
        self.assertEqual(first["Location"], second["Location"])
        self.assertEqual(BulkCancellation.objects.count(), 1)
        self.assertEqual(SecurityEvent.objects.filter(kind="staff_bulk_cancel").count(), 1)
        self.assertEqual(self.refresh(self.spam[0]).version, 2)

    def test_cle_d_un_autre_agent(self):
        review = self.review(self.ids)
        self.confirm(review)
        self.login(self.admin)
        response = self.confirm(review)
        self.assertEqual(response.status_code, 404)

    def test_cle_forgee(self):
        response = self.confirm(self.review(self.ids), cle="pas-une-cle")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.url("staff:bulk_search"))
        self.assertFalse(Booking.objects.filter(status=Booking.Status.CANCELLED).exists())

    def test_rendez_vous_ajoute_au_formulaire_hors_criteres(self):
        review = self.review(self.ids)
        data = self.confirm_data(review)
        data["rdv"] += f",{self.real.pk}"
        self.client.post(self.url("staff:bulk_confirm"), data)
        self.assertEqual(self.refresh(self.real).status, Booking.Status.CONFIRMED)

    def test_rendez_vous_annule_entre_le_recapitulatif_et_la_confirmation(self):
        review = self.review(self.ids)
        Booking.objects.filter(pk=self.ids[0]).update(status=Booking.Status.CANCELLED)
        self.confirm(review)
        operation = BulkCancellation.objects.get()
        self.assertEqual((len(operation.cancelled_ids), operation.skipped), (2, 1))

    def test_limitation_de_debit(self):
        from staff import common

        original = common.LIMITS["bulk"]
        common.LIMITS["bulk"] = 1
        try:
            self.confirm(self.review(self.ids[:1]))
            response = self.confirm(self.review(self.ids[1:]))
        finally:
            common.LIMITS["bulk"] = original
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.refresh(self.spam[1]).status, Booking.Status.CONFIRMED)

    def test_historique_du_rendez_vous(self):
        self.confirm(self.review(self.ids))
        operation = BulkCancellation.objects.get()
        detail = self.client.get(self.url("staff:booking_detail", self.ids[0]))
        self.assertContains(detail, f"Annulation en masse n°{operation.pk}")


class ResultPageTests(BulkTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.manager)
        review = self.review([booking.pk for booking in self.spam])
        self.confirm(review)
        self.operation = BulkCancellation.objects.get()

    def test_page_de_resultat(self):
        response = self.client.get(self.url("staff:bulk_result", self.operation.pk))
        self.assertEqual(response.status_code, 200)
        text = self.text(response)
        self.assertIn("Rendez-vous annulés : 3", text)
        self.assertIn("Réservation frauduleuse", text)
        self.assertIn(f"Adresse e-mail : {SPAM}", text)
        # Le gestionnaire ne bloque pas lui-même : il s'adresse à un administrateur.
        self.assertNotContains(response, "Bloquer ces adresses")
        self.assertIn("demandez à un administrateur", text)

    def test_visible_par_un_administrateur_avec_le_bouton_de_blocage(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:bulk_result", self.operation.pk))
        self.assertContains(response, "Bloquer ces adresses ou ce domaine")
        self.assertContains(response, self.url("administration:blocklist_from_operation", self.operation.pk))

    def test_invisible_pour_un_autre_gestionnaire(self):
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(self.url("staff:bulk_result", self.operation.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("staff:bulk_result", 999999)).status_code, 404)


class HardeningTests(BulkTestCase):
    """Relecture de sécurité : identifiants forgés, plafonds horaires, opération interrompue, coordonnées."""

    def setUp(self):
        super().setUp()
        self.login(self.manager)
        self.ids = [booking.pk for booking in self.spam]

    def test_identifiants_forges_sans_erreur_serveur(self):
        response = self.review(["²", "9" * 5000, "-1", " 12 ", str(self.ids[0])])
        self.assertEqual(response.status_code, 200)
        self.assertIn("1 rendez-vous sera annulé", self.text(response))
        response = self.confirm(response, rdv=f"²,{'9' * 5000},{self.ids[0]}")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.spam[0]).status, Booking.Status.CANCELLED)

    def test_plafond_horaire_des_e_mails_aux_familles(self):
        from staff import bulk

        original = bulk.HOURLY_FAMILY_EMAILS
        bulk.HOURLY_FAMILY_EMAILS = 2
        try:
            response = self.confirm(self.review(self.ids), categorie="autre", precision="Concert", prevenir="oui")
            self.assertEqual(response.status_code, 429)
            self.assertIn("ne peuvent prévenir que 2 familles par heure", self.text(response))
            self.assertFalse(Booking.objects.filter(status=Booking.Status.CANCELLED).exists())
            # Sans prévenir les familles, l'annulation reste possible.
            response = self.confirm(self.review(self.ids))
            self.assertEqual(response.status_code, 302)
        finally:
            bulk.HOURLY_FAMILY_EMAILS = original

    def test_plafond_horaire_des_annulations(self):
        from staff import bulk

        original = bulk.HOURLY_CANCELLATIONS
        bulk.HOURLY_CANCELLATIONS = 2
        try:
            self.confirm(self.review(self.ids[:2]))
            response = self.confirm(self.review(self.ids[2:]))
        finally:
            bulk.HOURLY_CANCELLATIONS = original
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.refresh(self.spam[2]).status, Booking.Status.CONFIRMED)

    def test_avancement_enregistre_apres_chaque_lot(self):
        """Requête coupée après le premier lot (délai de gunicorn dépassé) : ce qui est fait reste visible."""
        from unittest import mock

        from core.services.booking import cancel_many

        def interrupted(**kwargs):
            save_progress = kwargs.pop("on_batch")

            def stop_after_first_batch(ids):
                save_progress(ids)
                raise SystemExit("délai dépassé")

            return cancel_many(**kwargs, on_batch=stop_after_first_batch, batch_size=1)

        review = self.review(self.ids)
        with mock.patch("staff.bulk.cancel_many", side_effect=interrupted), self.assertRaises(SystemExit):
            self.confirm(review)
        operation = BulkCancellation.objects.get()
        self.assertIsNone(operation.finished_at)
        self.assertEqual(operation.cancelled_ids, [self.ids[0]])
        # Rechargement : l'opération n'est pas relancée, la page dit où elle en est.
        again = self.confirm(review)
        self.assertTrue(any("déjà en cours" in text for text in self.messages_of(again)))
        result = self.client.get(self.url("staff:bulk_result", operation.pk))
        self.assertIn("Opération interrompue ou en cours : 1 rendez-vous annulé", self.text(result))
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 1)

    def test_critere_e_mail_masque_pour_un_administrateur_sans_acces_aux_coordonnees(self):
        from core.tests.factories import make_user

        self.confirm(self.review(self.ids))
        operation = BulkCancellation.objects.get()
        admin = make_user("admin", contacts="none")
        self.login(admin)
        response = self.client.get(self.url("staff:bulk_result", operation.pk))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, SPAM)
        self.assertIn("Adresse e-mail : ro…@spam.example", self.text(response))

    def test_effacement_a_la_demande_retire_l_adresse_des_criteres(self):
        from notifications.services import erase_personal_data

        self.confirm(self.review(self.ids))
        erase_personal_data(email=SPAM, cancel_future=True)
        operation = BulkCancellation.objects.get()
        self.assertNotIn(SPAM, str(operation.criteria))
        self.assertIn("Adresse e-mail : [effacée]", operation.criteria)
