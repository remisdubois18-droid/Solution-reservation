"""Déplacement du rendez-vous par la famille (EF-06)."""

import datetime as dt

from django.urls import reverse

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, SecurityEvent
from core.services import availability
from core.services.booking import Actor, update_booking
from core.tests.factories import make_booking
from personal.tests.helpers import PersonalTestCase, hidden_value, messages_of


class MoveChoiceTests(PersonalTestCase):
    """Étape 1 : choix du jour et du créneau (aucune modification)."""

    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.tuesday = timeutils.to_local(self.start).date()

    def get_move(self, **params):
        return self.client.get(reverse("personal:move"), params)

    def test_propose_les_creneaux_libres_du_meme_professeur_et_de_la_meme_duree(self):
        response = self.get_move()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Déplacer mon rendez-vous</h1>", html=True)
        labels = [slot.start_label for slot in response.context["slots"]]
        # Mardi 14 h à 17 h par pas de 30 minutes, sans le créneau actuel (14 h).
        self.assertEqual(labels, ["14:30", "15:00", "15:30", "16:00", "16:30"])
        self.assertEqual(response.context["selected_day"], self.tuesday)
        self.assertContains(response, "Durée d'un rendez-vous ce jour-là&nbsp;: 30 min.")

    def test_le_creneau_d_un_autre_eleve_n_est_pas_propose(self):
        make_booking(self.teacher, self.start.replace(hour=15), email="autre@example.fr", student_last_name="Autre")
        labels = [slot.start_label for slot in self.get_move().context["slots"]]
        self.assertNotIn("15:00", labels)
        self.assertEqual(labels, ["14:30", "15:30", "16:00", "16:30"])

    def test_les_creneaux_proposes_sont_ceux_de_la_grille(self):
        """Un rendez-vous d'une heure (durée changée par un agent) se voit proposer les créneaux tels qu'ils sont
        proposés aux familles : il prendra celui qu'il choisit, début et fin (version 0.7.0-rc2)."""
        long_booking = make_booking(
            self.teacher, self.start.replace(hour=16), minutes=60, email="long@example.fr", student_first_name="Max"
        )
        from core.services import tokens

        client = self.client_class()
        client.get(reverse("personal:open", kwargs={"token": tokens.issue_link(long_booking)}))
        response = client.get(reverse("personal:move"), {"jour": self.tuesday.isoformat()})
        slots = response.context["slots"]
        self.assertTrue(slots)
        self.assertTrue(all(slot.duration == 30 for slot in slots))
        # 14 h est occupé par Léa (14 h à 14 h 30), 16 h est le créneau actuel ; 16 h 30 est libre (le rendez-vous
        # déplacé ne compte pas).
        self.assertEqual([slot.start_label for slot in slots], ["14:30", "15:00", "15:30", "16:30"])

    def test_choix_d_un_autre_jour_et_navigation_par_semaine(self):
        wednesday = self.tuesday + dt.timedelta(days=1)
        response = self.get_move(jour=wednesday.isoformat())
        self.assertEqual(response.context["selected_day"], wednesday)
        self.assertEqual([s.start_label for s in response.context["slots"]], ["10:00", "10:30", "11:00", "11:30"])
        days = {day["date"]: day for day in response.context["days"]}
        self.assertEqual(len(days), 7)
        self.assertEqual(days[wednesday]["count"], 4)
        self.assertEqual(days[self.tuesday]["count"], 5)
        self.assertTrue(days[wednesday]["selected"])
        self.assertContains(response, 'aria-current="true"')
        # Semaine suivante : un lien vers le lundi suivant.
        monday = timeutils.monday_of(wednesday)
        next_monday = monday + dt.timedelta(days=7)
        self.assertEqual(
            response.context["next_url"],
            reverse("personal:move") + f"?jour={next_monday}&ref={self.booking.reference}#disponibilites",
        )

    def test_jour_sans_creneau(self):
        thursday = self.tuesday + dt.timedelta(days=2)
        response = self.get_move(jour=thursday.isoformat())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["slots"], [])
        self.assertContains(response, "Aucun créneau libre ce jour-là")

    def test_sans_jour_demande_on_affiche_le_premier_jour_avec_des_creneaux(self):
        # Le mardi n'a plus aucun créneau libre : on propose directement le mercredi de la même semaine.
        for hour in (14, 15, 16):
            for minute in (0, 30):
                if (hour, minute) != (14, 0):
                    make_booking(
                        self.teacher, self.start.replace(hour=hour, minute=minute), email="x@example.fr",
                        student_last_name="Plein",
                    )
        response = self.get_move()
        self.assertEqual(response.context["selected_day"], self.tuesday + dt.timedelta(days=1))

    def test_jours_hors_periode_non_reservables(self):
        today = timeutils.local_today()
        response = self.get_move(jour=today.isoformat())
        for day in response.context["days"]:
            if day["date"] < today:
                self.assertFalse(day["in_range"])
                self.assertEqual(day["url"], "")
        # Pas de semaine précédente avant aujourd'hui.
        far = self.get_move(jour=(today + dt.timedelta(days=7)).isoformat())
        self.assertTrue(far.context["previous_url"])
        self.assertEqual(response.context["previous_url"], "")

    def test_date_hors_periode_ou_invalide_affiche_une_erreur_accessible(self):
        for value in ("2001-01-01", "abc", "2999-12-31"):
            response = self.get_move(jour=value)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'id="error-summary"')
            self.assertContains(response, 'data-focus-on-load')
            self.assertContains(response, 'aria-describedby="jour-error"')
            self.assertContains(response, 'id="jour-error"')
            self.assertContains(response, 'aria-invalid="true"')
            # La page reste utilisable : on retombe sur le jour par défaut.
            self.assertTrue(response.context["slots"])

    def test_le_champ_date_a_une_etiquette(self):
        response = self.get_move()
        self.assertContains(response, '<label for="id_jour">Aller à une date</label>', html=True)
        self.assertContains(response, 'id="id_jour"')

    def test_les_creneaux_sont_des_liens_sans_effet(self):
        """Choisir un créneau (GET) n'enregistre rien : c'est un lien vers la page de confirmation."""
        response = self.get_move()
        self.assertContains(response, reverse("personal:move_confirm") + "?creneau=")
        self.assertNotContains(response, 'method="post"')
        self.assertNotContains(response, "csrfmiddlewaretoken")

    def test_aucune_modification_au_get(self):
        before = Booking.objects.values().get(pk=self.booking.pk)
        events, emails = BookingEvent.objects.count(), OutboundEmail.objects.count()
        self.get_move()
        self.get_move(jour=self.tuesday.isoformat())
        self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)})
        self.assertEqual(Booking.objects.values().get(pk=self.booking.pk), before)
        self.assertEqual((BookingEvent.objects.count(), OutboundEmail.objects.count()), (events, emails))

    def test_refuse_si_le_delai_est_depasse(self):
        self.settings_with(family_cutoff_hours=720)
        response = self.client.get(reverse("personal:move"), follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("délai" in text for text in messages_of(response)))

    def test_refuse_si_le_rendez_vous_est_annule(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        self.assertRedirects(self.get_move(), reverse("personal:home"))

    def test_sans_session(self):
        response = self.client_class().get(reverse("personal:move"))
        self.assertEqual(response.status_code, 403)

    def test_methode_post_refusee_sur_le_choix(self):
        self.assertEqual(self.client.post(reverse("personal:move")).status_code, 405)


class MoveConfirmPageTests(PersonalTestCase):
    """Étape 2 : récapitulatif (GET)."""

    def setUp(self):
        super().setUp()
        self.login_as_family()

    def test_recapitulatif_et_formulaire(self):
        response = self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Confirmer le déplacement</h1>", html=True)
        self.assertContains(response, "Rendez-vous actuel")
        self.assertContains(response, "Nouveau créneau")
        self.assertContains(response, "de 14:00 à 14:30")
        self.assertContains(response, "de 15:00 à 15:30")
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertContains(response, 'method="post"')
        self.assertEqual(hidden_value(response, "version"), "1")
        self.assertEqual(hidden_value(response, "creneau"), timeutils.parse_iso_datetime(self.slot_iso(15)).isoformat())
        # Pas de coordonnées en clair, même dans les champs cachés.
        html = response.content.decode()
        self.assertNotIn("lea.martin", html)
        self.assertNotIn("0612345678", html)
        self.assertIn("l***@ex***.fr", html)

    def test_creneau_actuel_refuse(self):
        response = self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(14)})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/rendez-vous/deplacer/", response["Location"])

    def test_creneau_invalide_ou_inexistant(self):
        bad_values = [
            "",
            "n'importe quoi",
            "2026-10-20T14:00:00",  # sans fuseau horaire
            self.slot_iso(15, 7),  # pas un début de créneau
            self.slot_iso(9),  # hors des horaires du professeur
            self.slot_iso(15, day=self.start.date() - dt.timedelta(days=400)),  # dans le passé
        ]
        for value in bad_values:
            response = self.client.get(reverse("personal:move_confirm"), {"creneau": value})
            self.assertEqual(response.status_code, 302, value)
            self.assertIn("/rendez-vous/deplacer/", response["Location"], value)

    def test_creneau_deja_pris(self):
        make_booking(self.teacher, self.start.replace(hour=15), email="autre@example.fr", student_last_name="Autre")
        response = self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)}, follow=True)
        self.assertIn("Ce créneau n'est plus disponible. Choisissez-en un autre.", messages_of(response))

    def test_sans_session(self):
        response = self.client_class().get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)})
        self.assertEqual(response.status_code, 403)


class MoveSubmitTests(PersonalTestCase):
    """Étape 3 : déplacement réel (POST)."""

    def setUp(self):
        super().setUp()
        self.login_as_family()
        self.url = reverse("personal:move_confirm")

    def post_move(self, hour=15, minute=0, version=None, **extra):
        data = {
            "creneau": self.slot_iso(hour, minute),
            "version": version or self.booking_now().version,
            "reference": self.booking.reference,
        }
        data.update(extra)
        return self.client.post(self.url, data, follow=True)

    def test_deplacement_reussi(self):
        response = self.post_move()
        self.assertRedirects(response, reverse("personal:home"))
        self.assertIn(
            "Votre rendez-vous a été déplacé. Un e-mail de confirmation va vous être envoyé.", messages_of(response)
        )
        booking = self.booking_now()
        self.assertEqual(timeutils.to_local(booking.starts_at).strftime("%H:%M"), "15:00")
        self.assertEqual(booking.duration, 30)
        self.assertEqual(booking.version, 2)
        self.assertEqual(booking.teacher_id, self.teacher.pk)
        # La page affiche le nouvel horaire.
        self.assertContains(response, "15:00 – 15:30")

    def test_historique_et_courriels(self):
        self.post_move()
        event = BookingEvent.objects.filter(booking=self.booking, action=BookingEvent.Action.MOVED).get()
        self.assertEqual(event.actor_type, BookingEvent.ActorType.FAMILY)
        self.assertIsNone(event.actor)
        self.assertTrue(OutboundEmail.objects.filter(booking=self.booking, kind="family_moved").exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_move").exists())

    def test_l_ancien_creneau_est_libere(self):
        self.post_move()
        slots = availability.free_slots(self.teacher, timeutils.to_local(self.start).date())
        self.assertIn("14:00", [slot.start_label for slot in slots])
        self.assertNotIn("15:00", [slot.start_label for slot in slots])

    def test_conflit_creneau_pris_entre_temps(self):
        confirm = self.client.get(self.url, {"creneau": self.slot_iso(15)})
        version = hidden_value(confirm, "version")
        other = make_booking(
            self.teacher, self.start.replace(hour=15), email="autre@example.fr", student_last_name="Autre"
        )
        response = self.post_move(version=version)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            messages_of(response),
            ["Ce créneau n'est plus disponible. Votre rendez-vous n'a pas été modifié\u00a0: choisissez un autre créneau."],
        )
        # On revient sur le choix du jour, avec les créneaux à jour.
        self.assertEqual(response.redirect_chain[-1][0].split("?")[0], reverse("personal:move"))
        self.assertEqual(self.booking_now().starts_at, self.start)
        self.assertEqual(self.booking_now().version, 1)
        other.refresh_from_db()
        self.assertEqual(timeutils.to_local(other.starts_at).strftime("%H:%M"), "15:00")
        self.assertFalse(BookingEvent.objects.filter(booking=self.booking, action="moved").exists())

    def test_version_perimee(self):
        confirm = self.client.get(self.url, {"creneau": self.slot_iso(15)})
        version = hidden_value(confirm, "version")
        # Un agent modifie le rendez-vous pendant que la famille lit la page.
        update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=Actor.system(),
            changes={"instrument": "Alto"},
            allow_contacts=False,
        )
        response = self.post_move(version=version)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertTrue(any("modifié entre-temps" in text for text in messages_of(response)))
        booking = self.booking_now()
        self.assertEqual(booking.starts_at, self.start)
        self.assertEqual(booking.instrument, "Alto")
        self.assertContains(response, "Alto")

    def test_delai_depasse_entre_l_affichage_et_la_confirmation(self):
        confirm = self.client.get(self.url, {"creneau": self.slot_iso(15)})
        version = hidden_value(confirm, "version")
        self.settings_with(family_cutoff_hours=720)
        response = self.post_move(version=version)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertEqual(self.booking_now().starts_at, self.start)
        self.assertTrue(any("délai" in text for text in messages_of(response)))

    def test_rendez_vous_annule_entre_temps(self):
        confirm = self.client.get(self.url, {"creneau": self.slot_iso(15)})
        version = hidden_value(confirm, "version")
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        response = self.post_move(version=version)
        self.assertRedirects(response, reverse("personal:home"))
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_double_envoi_du_formulaire(self):
        """Un double clic ne produit pas d'erreur pour la famille : le rendez-vous est déjà au bon créneau."""
        confirm = self.client.get(self.url, {"creneau": self.slot_iso(15)})
        version = hidden_value(confirm, "version")
        self.post_move(version=version)
        second = self.post_move(version=version)
        self.assertRedirects(second, reverse("personal:home"))
        self.assertEqual(messages_of(second), ["Votre rendez-vous a bien été déplacé."])
        self.assertEqual(BookingEvent.objects.filter(booking=self.booking, action="moved").count(), 1)
        self.assertEqual(self.booking_now().version, 2)

    def test_creneau_actuel_refuse_au_post(self):
        response = self.post_move(hour=14)
        self.assertEqual(self.booking_now().version, 1)
        self.assertTrue(any("déjà celui de votre rendez-vous" in text for text in messages_of(response)))

    def test_creneau_hors_planning_ou_falsifie(self):
        for creneau in (self.slot_iso(9), self.slot_iso(15, 7), "n'importe quoi", "", "2026-13-45T99:99:99+00:00"):
            response = self.client.post(self.url, {"creneau": creneau, "version": 1, "reference": self.booking.reference}, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.booking_now().version, 1, creneau)
            self.assertEqual(self.booking_now().starts_at, self.start)

    def test_donnees_manquantes_ou_invalides(self):
        for data in ({}, {"creneau": self.slot_iso(15)}, {"creneau": self.slot_iso(15), "version": "abc"},
                     {"creneau": self.slot_iso(15), "version": "-3"}, {"version": "1"}):
            response = self.client.post(self.url, {**data, "reference": self.booking.reference}, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.booking_now().version, 1, data)
            self.assertTrue(messages_of(response))

    def test_les_champs_envoyes_ne_peuvent_pas_viser_un_autre_rendez_vous(self):
        """Aucun identifiant de rendez-vous ou de professeur n'est lu dans le formulaire."""
        other_teacher_booking = make_booking(
            self.teacher, self.start.replace(hour=16), email="autre@example.fr", student_last_name="Autre"
        )
        self.client.post(
            self.url,
            {
                "creneau": self.slot_iso(15),
                "version": 1,
                "reference": self.booking.reference,
                "booking_id": other_teacher_booking.pk,
                "booking": other_teacher_booking.pk,
                "teacher": 999,
                "new_teacher_id": 999,
            },
        )
        other_teacher_booking.refresh_from_db()
        self.assertEqual(timeutils.to_local(other_teacher_booking.starts_at).strftime("%H:%M"), "16:00")
        self.assertEqual(self.booking_now().teacher_id, self.teacher.pk)
        self.assertEqual(timeutils.to_local(self.booking_now().starts_at).strftime("%H:%M"), "15:00")

    def test_professeur_desactive(self):
        self.teacher.active = False
        self.teacher.save()
        response = self.post_move()
        self.assertRedirects(response, reverse("personal:home"))
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_sans_session(self):
        response = self.client_class().post(self.url, {"creneau": self.slot_iso(15), "version": 1})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_deplacement_vers_un_autre_jour(self):
        wednesday = timeutils.to_local(self.start).date() + dt.timedelta(days=1)
        response = self.client.post(
            self.url,
            {"creneau": self.slot_iso(10, 30, day=wednesday), "version": 1, "reference": self.booking.reference},
            follow=True,
        )
        self.assertRedirects(response, reverse("personal:home"))
        local = timeutils.to_local(self.booking_now().starts_at)
        self.assertEqual((local.date(), local.strftime("%H:%M")), (wednesday, "10:30"))

    def test_limitation_du_nombre_de_modifications(self):
        from personal.views import CHANGE_LIMIT

        for index in range(CHANGE_LIMIT):
            self.client.post(self.url, {"creneau": "invalide", "version": 1, "reference": self.booking.reference})
        response = self.client.post(self.url, {"creneau": self.slot_iso(15), "version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_aucun_deplacement_par_get_meme_avec_tous_les_parametres(self):
        self.client.get(self.url, {"creneau": self.slot_iso(15), "version": 1, "confirmer": "1"})
        self.assertEqual(self.booking_now().starts_at, self.start)
        self.assertEqual(self.booking_now().version, 1)
