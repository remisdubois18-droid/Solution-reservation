"""Détail d'un rendez-vous : page, fragment, coordonnées, historique, lecture seule (EF-11, EF-12, EF-13)."""

import datetime as dt

from core import timeutils
from core.models import Booking, BookingEvent
from core.services import tokens
from core.services.booking import Actor, StudentInput, create_booking, update_booking
from staff.tests.helpers import FAMILY_EMAIL, FAMILY_PHONE, StaffTestCase, far

NEW_EMAIL = "nouvelle.adresse@example.invalid"
OLD_EMAIL = "ancienne.adresse@example.invalid"


class DetailPageTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(
            student_first_name="Léa", student_last_name="Martin", instrument="Violon", class_name="Cycle 1"
        )
        self.login(self.admin)

    def detail(self, booking=None, **query):
        return self.client.get(self.url("staff:booking_detail", (booking or self.b).pk, **query))

    def test_page_complete(self):
        response = self.detail()
        self.assertEqual(response.status_code, 200)
        html = self.html(response)
        self.assertIn("<!doctype html>", html)
        for text in ("Léa Martin", "Alice Martin", "Violon", "30&nbsp;minutes", self.b.reference):
            self.assertIn(text, html)
        # La classe n'est plus affichée (le rendez-vous en garde une ancienne valeur, sans historique ici).
        self.assertNotIn("Cycle 1", html)
        self.assertNotIn("<dt>Classe</dt>", html)
        self.assertContains(response, "À venir")
        self.assertContains(response, "Historique")

    def test_un_seul_h1(self):
        self.assertEqual(self.html(self.detail()).count("<h1"), 1)

    def test_fragment_sans_page_autour(self):
        response = self.detail(fragment="1")
        html = self.html(response)
        self.assertNotIn("<html", html)
        self.assertNotIn("<main", html)
        self.assertIn('class="dialog-head"', html)
        self.assertIn('id="booking-dialog-title"', html)
        self.assertIn("Léa Martin", html)
        self.assertIn('data-action="close-dialog"', html)
        self.assertIn("Ouvrir la page complète", html)

    def test_fragment_et_page_donnent_le_meme_contenu_de_detail(self):
        full = self.html(self.detail())
        fragment = self.html(self.detail(fragment="1"))
        for text in ("Léa Martin", "Alice Martin", self.b.reference, "Violon"):
            self.assertIn(text, full)
            self.assertIn(text, fragment)
        self.assertNotIn("Cycle 1", fragment)

    def test_l_historique_garde_la_classe_d_un_ancien_rendez_vous(self):
        from core.models import BookingEvent

        BookingEvent.objects.create(
            booking=self.b,
            actor_type=BookingEvent.ActorType.FAMILY,
            action=BookingEvent.Action.CREATED,
            changes={"student_first_name": "Léa", "student_last_name": "Martin", "instrument": "Violon",
                     "class_name": "Cycle 1"},
        )
        BookingEvent.objects.create(
            booking=self.b,
            actor_type=BookingEvent.ActorType.STAFF,
            actor=self.admin,
            action=BookingEvent.Action.UPDATED,
            changes={"class_name": ["Cycle 1", "Cycle 2"]},
        )
        for response in (self.detail(), self.detail(fragment="1")):
            text = self.html(response).replace("&nbsp;", "\u00a0")
            self.assertIn("Classe\u00a0: Cycle 1", text)
            self.assertIn("Classe\u00a0: «\u00a0Cycle 1\u00a0» → «\u00a0Cycle 2\u00a0»", text)
            self.assertNotIn("<dt>Classe</dt>", text)

    def test_boutons_d_action_d_un_rendez_vous_a_venir(self):
        html = self.html(self.detail())
        pk = self.b.pk
        for suffix in ("modifier", "deplacer", "annuler"):
            self.assertIn(f"/gestion/reservations/{pk}/{suffix}/", html)
        # Pas de présence avant le début du rendez-vous.
        self.assertNotIn("Présence de l'élève", html)
        self.assertIn("La présence pourra être renseignée une fois le rendez-vous commencé", html)

    def test_presence_proposee_une_fois_le_rendez_vous_commence(self):
        past = self.past_booking()
        response = self.detail(past)
        self.assertContains(response, "À renseigner")
        self.assertContains(response, "Présence de l'élève")
        self.assertContains(response, 'name="statut" value="attended"')
        self.assertContains(response, 'name="statut" value="absent"')
        self.assertNotContains(response, 'value="confirmed"')  # rien à remettre à zéro
        # Un rendez-vous passé ne se déplace plus.
        self.assertNotContains(response, f"/gestion/reservations/{past.pk}/deplacer/")
        self.assertContains(response, f"/gestion/reservations/{past.pk}/annuler/")

    def test_presence_deja_renseignee_propose_de_remettre_a_renseigner(self):
        past = self.past_booking(status=Booking.Status.ATTENDED)
        response = self.detail(past)
        self.assertContains(response, 'value="confirmed"')
        self.assertContains(response, "Venu")
        self.assertNotContains(response, f"/gestion/reservations/{past.pk}/annuler/")

    def test_rendez_vous_annule_sans_action(self):
        cancelled = self.future_booking(self.bruno, status=Booking.Status.CANCELLED, cancellation_reason="Maladie")
        response = self.detail(cancelled)
        self.assertContains(response, "Annulé")
        self.assertContains(response, "Maladie")
        for suffix in ("modifier", "deplacer", "annuler", "lien"):
            self.assertNotContains(response, f"/gestion/reservations/{cancelled.pk}/{suffix}/")

    def test_lien_personnel_actif_ou_non(self):
        response = self.detail()  # pas de lien créé par la fabrique
        self.assertContains(response, "Envoyer un nouveau lien à la famille")
        self.assertNotContains(response, "Désactiver le lien sans en envoyer")
        tokens.issue_link(self.b)
        response = self.detail()
        # Audit UTI-02 : « Désactiver » remplace « Révoquer » ; l'envoi d'un nouveau lien reste proposé.
        self.assertContains(response, "Envoyer un nouveau lien à la famille")
        self.assertContains(response, "Désactiver le lien sans en envoyer")
        self.assertTrue(response.context["link_active"])

    def test_rendez_vous_inexistant(self):
        self.assertEqual(self.client.get(self.url("staff:booking_detail", 999999)).status_code, 404)

    def test_adresse_de_retour_valide_conservee(self):
        response = self.detail(next="/gestion/reservations?q=lea")
        self.assertEqual(response.context["back_url"], "/gestion/reservations?q=lea")
        self.assertContains(response, "Retour à la liste des réservations")
        self.assertEqual(response.context["nav_section"], "bookings")

    def test_adresse_de_retour_malveillante_refusee(self):
        for evil in (
            "https://evil.example/",
            "//evil.example/gestion/",
            "/\\evil.example",
            "javascript:alert(1)",
            "http://testserver/gestion/agenda",
            "/accueil",
            "gestion/agenda",
        ):
            response = self.detail(next=evil)
            self.assertEqual(response.context["next_url"], "", evil)
            self.assertEqual(response.context["back_url"], self.url("staff:agenda"))
            self.assertNotContains(response, "evil.example")
            self.assertNotContains(response, "javascript:")

    def test_texte_saisi_echappe_dans_le_detail_et_le_fragment(self):
        xss = self.future_booking(self.bruno, student_last_name="<img src=x onerror=alert(1)>")
        for query in ({}, {"fragment": "1"}):
            html = self.html(self.detail(xss, **query))
            self.assertNotIn("<img src=x", html)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)


class DetailCoordonneesTests(StaffTestCase):
    """Les coordonnées ne sont JAMAIS dans la réponse sans habilitation (page, fragment, historique)."""

    def setUp(self):
        super().setUp()
        # Rendez-vous créé par le service : son historique « création » contient l'e-mail et le téléphone.
        self.b, _ = create_booking(
            teacher_id=self.alice.pk,
            starts_at=self.next_slot(),
            student=StudentInput("Dupont", "Camille", FAMILY_EMAIL, "Piano", "Cycle 1", FAMILY_PHONE),
        )
        # Puis une correction d'adresse : l'historique garde l'ancienne et la nouvelle.
        update_booking(
            booking_id=self.b.pk,
            expected_version=self.b.version,
            actor=Actor.staff(self.admin),
            changes={"email": NEW_EMAIL},
            allow_contacts=True,
        )
        self.b.refresh_from_db()

    def next_slot(self):
        from core.services import availability

        slots = availability.free_slots(self.alice, timeutils.local_today() + dt.timedelta(days=8))
        for offset in range(8, 40):
            slots = availability.free_slots(self.alice, timeutils.local_today() + dt.timedelta(days=offset))
            if slots:
                return slots[0].starts_at
        raise AssertionError("aucun créneau libre")

    def assert_hidden(self, user):
        self.login(user)
        for query in ({}, {"fragment": "1"}):
            response = self.client.get(self.url("staff:booking_detail", self.b.pk, **query))
            self.assertEqual(response.status_code, 200)
            html = self.html(response)
            for secret in (FAMILY_EMAIL, NEW_EMAIL, FAMILY_PHONE, "famille.secrete", "adresse@example"):
                self.assertNotIn(secret, html, (user.role, user.contacts_scope, query))
            # Ni dans le contexte transmis au gabarit.
            row = response.context["row"]
            self.assertFalse(row.can_view_contacts)
            self.assertEqual((row.email, row.phone), ("", ""))
            self.assertNotIn("booking", response.context)
            self.assertIn("Réservées aux agents qui ont le droit de les voir", html)

    def assert_visible(self, user):
        self.login(user)
        for query in ({}, {"fragment": "1"}):
            html = self.html(self.client.get(self.url("staff:booking_detail", self.b.pk, **query)))
            self.assertIn(NEW_EMAIL, html, (user.role, query))
            self.assertIn(FAMILY_PHONE, html)

    def test_lecteur_sans_habilitation(self):
        self.assert_hidden(self.reader)

    def test_gestionnaire_sans_habilitation(self):
        manager = self.make_manager(contacts="none")
        self.assert_hidden(manager)

    def test_professeur_collegue_sans_habilitation(self):
        self.assert_hidden(self.prof_bruno)

    def test_professeur_habilitation_ses_eleves_ne_voit_pas_ceux_des_collegues(self):
        # prof_alice a l'habilitation « les siens » mais Bruno n'est pas un collègue géré : on teste le cas inverse.
        bruno_booking = self.future_booking(self.bruno)
        self.login(self.prof_alice)
        html = self.html(self.client.get(self.url("staff:booking_detail", bruno_booking.pk)))
        self.assertNotIn(FAMILY_EMAIL, html)
        self.assertNotIn(FAMILY_PHONE, html)

    def test_habilitation_toutes_les_coordonnees_en_lecture_seule(self):
        self.assert_visible(self.reader_contacts)

    def test_habilitation_ses_rendez_vous(self):
        self.assert_visible(self.prof_alice)
        self.assert_visible(self.manager_alice)

    def test_professeur_avec_gestion_supplementaire_et_habilitation(self):
        self.assert_visible(self.prof_carla)

    def test_administrateur_et_gestionnaire_habilites(self):
        self.assert_visible(self.admin)
        self.assert_visible(self.manager)

    def test_habilitation_distincte_du_droit_de_gerer(self):
        # Gestionnaire qui gère Alice mais sans habilitation aux coordonnées : il gère, sans voir.
        manager = self.make_manager(contacts="none")
        self.login(manager)
        response = self.client.get(self.url("staff:booking_detail", self.b.pk))
        self.assertContains(response, f"/gestion/reservations/{self.b.pk}/modifier/")
        self.assertNotContains(response, FAMILY_PHONE)

    def test_historique_complet_pour_un_agent_habilite(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:booking_detail", self.b.pk))
        history = response.context["history"]
        self.assertEqual([item.action for item in history], ["Modification des informations", "Réservation"])
        updated = "\n".join(history[0].lines)
        self.assertIn(FAMILY_EMAIL, updated)
        self.assertIn(NEW_EMAIL, updated)
        self.assertIn("→", updated)
        self.assertEqual(history[1].who, "Famille (lien personnel)")

    def test_historique_masque_les_valeurs_de_coordonnees(self):
        self.login(self.reader)
        response = self.client.get(self.url("staff:booking_detail", self.b.pk))
        history = response.context["history"]
        lines = [line for item in history for line in item.lines]
        self.assertTrue(any("E-mail" in line and "modifié" in line for line in lines))
        # L'historique reste utile : élève, instrument et créneau restent visibles.
        self.assertTrue(any("Camille Dupont" in line for line in lines))
        self.assertTrue(any("Piano" in line for line in lines))
        self.assertFalse(any("@" in line for line in lines))
        self.assertFalse(any(FAMILY_PHONE in line for line in lines))

    def test_historique_des_deplacements_et_annulations(self):
        from core.services.booking import cancel_booking, move_booking

        new_start = self.next_slot() + dt.timedelta(days=7)
        self.b.refresh_from_db()
        move_booking(
            booking_id=self.b.pk,
            new_starts_at=new_start,
            expected_version=self.b.version,
            actor=Actor.staff(self.admin),
        )
        self.b.refresh_from_db()
        cancel_booking(
            booking_id=self.b.pk, expected_version=self.b.version, actor=Actor.staff(self.admin), reason="Salle fermée"
        )
        self.login(self.reader)
        history = self.client.get(self.url("staff:booking_detail", self.b.pk)).context["history"]
        self.assertEqual([item.action for item in history][:2], ["Annulation", "Déplacement"])
        self.assertIn("Salle fermée", history[0].lines[0])
        self.assertTrue(history[1].lines[0].startswith("Avant"))
        self.assertTrue(history[1].lines[1].startswith("Après"))

    def make_manager(self, contacts):
        from core.models import StaffUser
        from core.tests.factories import make_user

        return make_user(StaffUser.Role.MANAGER, contacts=contacts)


class DetailLectureSeuleTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(self.alice)

    def get(self, user, **query):
        self.login(user)
        return self.client.get(self.url("staff:booking_detail", self.b.pk, **query))

    def assert_read_only(self, response):
        self.assertContains(response, "Lecture seule — ce rendez-vous est géré par Alice Martin.")
        html = self.html(response)
        for suffix in ("modifier", "deplacer", "annuler", "lien", "presence"):
            self.assertNotIn(f"/gestion/reservations/{self.b.pk}/{suffix}/", html)
        self.assertNotIn('method="post" action="/gestion/reservations', html)

    def test_lecteur(self):
        self.assert_read_only(self.get(self.reader))
        self.assert_read_only(self.get(self.reader, fragment="1"))

    def test_lecteur_avec_coordonnees_reste_en_lecture_seule(self):
        self.assert_read_only(self.get(self.reader_contacts))

    def test_professeur_sur_l_agenda_d_un_collegue(self):
        self.assert_read_only(self.get(self.prof_bruno))
        self.assert_read_only(self.get(self.prof_bruno, fragment="1"))

    def test_professeur_sur_son_propre_agenda_peut_agir(self):
        response = self.get(self.prof_alice)
        self.assertNotContains(response, "Lecture seule")
        self.assertContains(response, f"/gestion/reservations/{self.b.pk}/modifier/")

    def test_professeur_avec_habilitation_supplementaire_sur_l_agenda_d_alice(self):
        response = self.get(self.prof_carla)
        self.assertNotContains(response, "Lecture seule")
        self.assertContains(response, f"/gestion/reservations/{self.b.pk}/annuler/")

    def test_gestionnaire_a_perimetre_restreint(self):
        bruno_booking = self.future_booking(self.bruno)
        self.login(self.manager_alice)
        # Alice : dans son périmètre, il gère ; Bruno : hors périmètre, introuvable.
        self.assertContains(
            self.client.get(self.url("staff:booking_detail", self.b.pk)), f"/gestion/reservations/{self.b.pk}/modifier/"
        )
        response = self.client.get(self.url("staff:booking_detail", bruno_booking.pk))
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "Bruno", status_code=404)

    def test_lecteur_au_perimetre_restreint_ne_voit_pas_les_autres(self):
        bruno_booking = self.future_booking(self.bruno)
        self.login(self.reader_alice)
        self.assertEqual(self.client.get(self.url("staff:booking_detail", bruno_booking.pk)).status_code, 404)
        self.assertEqual(
            self.client.get(self.url("staff:booking_detail", bruno_booking.pk, fragment="1")).status_code, 404
        )

    def test_administrateur_gere_tout(self):
        response = self.get(self.admin)
        self.assertContains(response, f"/gestion/reservations/{self.b.pk}/modifier/")

    def test_rendez_vous_anonymise(self):
        self.b.anonymized_at = timeutils.now()
        self.b.save(update_fields=["anonymized_at"])
        response = self.get(self.admin)
        self.assertContains(response, "ont été effacées")
        self.assertNotContains(response, f"/gestion/reservations/{self.b.pk}/modifier/")


class DetailHistoriqueTests(StaffTestCase):
    def test_historique_du_plus_recent_au_plus_ancien(self):
        b = self.booking()
        BookingEvent.objects.create(
            booking=b,
            at=far(0),
            actor_type="family",
            actor_label="Famille (lien personnel)",
            action="created",
            changes={},
        )
        BookingEvent.objects.create(
            booking=b,
            at=far(2),
            actor_type="staff",
            actor_label="Agent X",
            action="attendance",
            changes={"avant": "confirmed", "après": "attended"},
        )
        self.login(self.admin)
        history = self.client.get(self.url("staff:booking_detail", b.pk)).context["history"]
        self.assertEqual([item.action for item in history], ["Présence", "Réservation"])
        self.assertEqual(history[0].who, "Agent X")
        self.assertIn("À renseigner", history[0].lines[0])
        self.assertIn("Venu", history[0].lines[0])

    def test_donnees_d_historique_inattendues_ne_cassent_pas_la_page(self):
        b = self.booking()
        for changes in ([], "texte", {"updated": 1}, {"email": "pas-une-liste"}, {"avant": 5}):
            BookingEvent.objects.create(booking=b, actor_type="system", action="updated", changes=changes)
            BookingEvent.objects.create(booking=b, actor_type="system", action="moved", changes=changes)
            BookingEvent.objects.create(booking=b, actor_type="system", action="attendance", changes=changes)
        self.login(self.reader)
        self.assertEqual(self.client.get(self.url("staff:booking_detail", b.pk)).status_code, 200)


class DetailOrdreTests(StaffTestCase):
    """Audit DES-10 : sur la page d'un rendez-vous, les actions sont sous le titre, avant la fiche ; l'historique est
    en dernier ; libellés et valeurs restent proches (liste limitée à 640 px, staff/static/staff/staff.css)."""

    def test_actions_en_haut_historique_en_dernier(self):
        booking = self.future_booking(self.alice)
        self.login(self.admin)
        page = self.client.get(self.url("staff:booking_detail", booking.pk)).content.decode()
        title = page.index('id="detail-title"')
        actions = page.index('class="button-row detail-actions"')
        summary = page.index('class="summary-list"')
        history = page.index("<h3>Historique</h3>")
        self.assertLess(title, actions)
        self.assertLess(actions, summary)
        self.assertLess(summary, history)
        self.assertLess(page.index("Annuler le rendez-vous"), summary)
        self.assertNotIn("<h3>", page[history + 1 : page.index("</section>", history)].split("</ol>")[0])

    def test_liste_limitee_en_largeur(self):
        from pathlib import Path

        from django.conf import settings

        css = (Path(settings.BASE_DIR) / "staff" / "static" / "staff" / "staff.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.detail-panel \.summary-list,\s*#app-dialog \.summary-list \{\s*max-width:640px;")
