"""Déplacer un rendez-vous (staff:booking_move) : choix du créneau, autre professeur, droits, conflits (EF-13)."""

import datetime as dt

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, WeeklyAvailability
from core.services.booking import Actor, move_booking
from staff.tests.helpers import ActionTestCase, version_of


class MoveTestCase(ActionTestCase):
    def setUp(self):
        super().setUp()
        # Mardi 14 h-15 h chez Alice (60 minutes) : on doit pouvoir le déplacer en conservant la durée.
        self.b = self.future_booking(self.alice, minutes=60)
        self.day = timeutils.to_local(self.b.starts_at).date()

    def iso(self, hour, minute=0, day=None):
        return timeutils.aware(day or self.day, dt.time(hour, minute)).isoformat()

    def move(self, hour=16, minute=0, teacher=None, booking=None, **extra):
        booking = booking or self.b
        data = {
            "prof": (teacher or booking.teacher).pk,
            "creneau": self.iso(hour, minute),
            "jour": self.day.isoformat(),
        }
        data.update(extra)
        return self.post("staff:booking_move", booking, **data)


class MovePageTests(MoveTestCase):
    def get(self, user=None, booking=None, **query):
        self.login(user or self.admin)
        return self.client.get(self.url("staff:booking_move", (booking or self.b).pk, **query))

    def test_creneaux_libres_du_jour_tels_qu_ils_sont_proposes(self):
        """Liste des créneaux : ceux de la grille, à leur durée (le rendez-vous d'une heure prendra celle du créneau
        choisi, version 0.7.0-rc2), et non plus découpés à la durée du rendez-vous."""
        response = self.get(jour=self.day.isoformat(), prof=self.alice.pk)
        self.assertEqual(response.status_code, 200)
        picker = response.context["picker"]
        self.assertEqual(picker.selected_day, self.day)
        starts = [slot.start_label for slot in picker.slots]
        self.assertIn("09:00", starts)
        self.assertIn("16:00", starts)
        self.assertNotIn("14:00", starts)  # le créneau actuel n'est pas proposé
        self.assertEqual({slot.duration for slot in picker.slots}, {30})
        self.assertContains(response, 'type="radio" name="creneau"')
        self.assertContains(response, "durée&nbsp;: 30\u00a0minutes")
        self.assertContains(response, "actuellement 60&nbsp;minutes")
        # La phrase dit sans ambiguïté que c'est la durée du créneau choisi qui s'applique (et non « sa » durée).
        self.assertContains(
            response, "le rendez-vous prendra la durée du créneau choisi (il dure actuellement 60&nbsp;minutes)"
        )
        self.assertNotContains(response, "prend sa durée")

    def test_un_creneau_occupe_n_est_pas_propose(self):
        self.booking(self.alice, timeutils.aware(self.day, dt.time(16, 0)), minutes=60)
        picker = self.get(jour=self.day.isoformat(), prof=self.alice.pk).context["picker"]
        starts = [slot.start_label for slot in picker.slots]
        self.assertNotIn("16:00", starts)
        self.assertIn("17:00", starts)

    def test_semaine_navigable(self):
        picker = self.get(jour=self.day.isoformat(), prof=self.alice.pk).context["picker"]
        self.assertEqual(len(picker.days), 7)
        self.assertEqual(sum(day.selected for day in picker.days), 1)
        self.assertTrue(picker.next_query)
        self.assertIn("jour=", picker.next_query)
        self.assertIn("prof=", picker.next_query)

    def test_sans_jour_demande_on_part_du_jour_du_rendez_vous(self):
        picker = self.get().context["picker"]
        self.assertEqual(picker.selected_day, self.day)

    def test_jour_invalide_signale(self):
        response = self.get(jour="32/13/2035")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Cette date n&#x27;est pas valide")

    def test_choix_du_professeur_seulement_s_il_y_a_un_choix(self):
        # Alice est seule à gérer son agenda pour prof_alice : pas de menu, le professeur est fixé.
        response = self.get(user=self.prof_alice)
        self.assertNotContains(response, "<select")
        self.assertContains(response, f'<input type="hidden" name="prof" value="{self.alice.pk}">')
        # L'administrateur peut choisir un autre professeur.
        response = self.get(user=self.admin)
        self.assertContains(response, "<select")
        for name in ("Alice Martin", "Bruno Durand", "Carla Petit"):
            self.assertContains(response, name)

    def test_professeur_avec_gestion_supplementaire_choisit_entre_ses_agendas(self):
        response = self.get(user=self.prof_carla)
        names = [t.display_name for t in response.context["teachers"]]
        self.assertEqual(sorted(names), ["Alice Martin", "Carla Petit"])

    def test_creneaux_d_un_autre_professeur(self):
        picker = self.get(prof=self.bruno.pk, jour=self.day.isoformat()).context["picker"]
        self.assertTrue(picker.slots)
        self.assertIn(
            "14:00", [slot.start_label for slot in picker.slots]
        )  # le créneau d'Alice n'est pas masqué pour Bruno

    def test_professeur_non_gere_ignore_dans_l_url(self):
        # prof_alice ne gère pas Bruno : même en forçant l'adresse, les créneaux restent ceux d'Alice.
        response = self.get(user=self.prof_alice, prof=self.bruno.pk, jour=self.day.isoformat())
        self.assertEqual(response.context["target"].pk, self.alice.pk)


class MovePostTests(MoveTestCase):
    def test_deplacement_vers_un_autre_creneau(self):
        self.login(self.prof_alice)
        response = self.move(16)
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        b = self.refresh(self.b)
        self.assertEqual(b.starts_at, timeutils.aware(self.day, dt.time(16, 0)))
        self.assertEqual(b.duration, 30)  # le créneau d'arrivée tel qu'il est proposé (16 h - 16 h 30)
        self.assertEqual(b.version, 2)
        self.assertEqual(b.teacher, self.alice)
        event = b.events.get(action=BookingEvent.Action.MOVED)
        self.assertEqual(event.actor, self.prof_alice)
        self.assertIn("avant", event.changes)
        self.assertIn("déplacé", self.messages_of(response)[0])

    def test_la_famille_est_prevenue(self):
        self.login(self.admin)
        self.move(16)
        mail = OutboundEmail.objects.get(booking=self.b, kind="family_moved")
        self.assertEqual(mail.to_address, self.b.email)

    def test_deplacement_vers_un_autre_jour(self):
        self.login(self.admin)
        other_day = self.day + dt.timedelta(days=1)  # mercredi : Alice y travaille
        response = self.post(
            "staff:booking_move",
            self.b,
            prof=self.alice.pk,
            creneau=self.iso(10, 0, other_day),
            jour=other_day.isoformat(),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(timeutils.to_local(self.refresh(self.b).starts_at).date(), other_day)

    def test_deplacement_chez_un_autre_professeur_gere(self):
        self.login(self.admin)
        response = self.move(16, teacher=self.bruno)
        self.assertEqual(response.status_code, 302)
        b = self.refresh(self.b)
        self.assertEqual(b.teacher, self.bruno)
        self.assertEqual(b.duration, 30)  # le créneau de Bruno tel qu'il est proposé

    def test_professeur_avec_gestion_supplementaire_deplace_entre_ses_agendas(self):
        self.login(self.prof_carla)
        # Carla gère Alice (habilitation supplémentaire) et elle-même, mais Carla n'a pas d'horaire le mardi.
        wednesday = self.day + dt.timedelta(days=1)
        carla_day = wednesday + dt.timedelta(days=1)  # jeudi : horaires de Carla
        response = self.post(
            "staff:booking_move",
            self.b,
            prof=self.carla.pk,
            creneau=self.iso(10, 0, carla_day),
            jour=carla_day.isoformat(),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.b).teacher, self.carla)

    def test_deplacer_chez_un_professeur_non_gere_est_refuse(self):
        self.login(self.prof_alice)
        before = self.snapshot(self.b)
        response = self.move(16, teacher=self.bruno)
        self.assertRefused(response)
        self.assertContains(response, "pas déplacer", status_code=403)
        self.assertUnchanged(self.b, before)

    def test_creneau_deja_pris(self):
        other = self.booking(self.alice, timeutils.aware(self.day, dt.time(16, 0)), minutes=60)
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.move(16)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/deplacer/?", response["Location"])  # retour sur le choix du créneau
        self.assertIn("vient d'être pris", self.messages_of(response)[0])
        self.assertUnchanged(self.b, before)
        self.assertEqual(self.refresh(other).version, 1)

    def test_creneau_qui_chevauche_en_partie_un_autre_rendez_vous(self):
        # Créneaux d'une heure le mardi : celui de 16 h chevauche le rendez-vous de 16 h 30.
        WeeklyAvailability.objects.filter(teacher=self.alice, weekday=1).update(duration=60)
        self.booking(self.alice, timeutils.aware(self.day, dt.time(16, 30)), minutes=30)
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.move(16)  # 16 h-17 h chevauche 16 h 30-17 h
        self.assertEqual(response.status_code, 302)
        self.assertUnchanged(self.b, before)

    def test_creneau_hors_horaires_du_professeur(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.move(6)
        self.assertEqual(response.status_code, 302)
        self.assertUnchanged(self.b, before)

    def test_creneau_dans_le_passe(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        yesterday = timeutils.local_today() - dt.timedelta(days=1)
        response = self.post(
            "staff:booking_move",
            self.b,
            prof=self.alice.pk,
            creneau=self.iso(10, 0, yesterday),
            jour=yesterday.isoformat(),
        )
        self.assertEqual(response.status_code, 302)
        self.assertUnchanged(self.b, before)

    def test_aucun_creneau_choisi(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post("staff:booking_move", self.b, prof=self.alice.pk, jour=self.day.isoformat())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choisissez un créneau")
        self.assertContains(response, 'id="error-summary"')
        self.assertUnchanged(self.b, before)

    def test_creneau_invalide(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        for bad in ("n'importe quoi", "2035-03-05T10:00:00", "2035-03-05"):
            response = self.post("staff:booking_move", self.b, prof=self.alice.pk, creneau=bad)
            self.assertEqual(response.status_code, 200, bad)
        self.assertUnchanged(self.b, before)

    def test_professeur_inconnu(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post("staff:booking_move", self.b, prof=999999, creneau=self.iso(16))
        self.assertRefused(response)
        self.assertUnchanged(self.b, before)

    def test_modification_concurrente(self):
        self.login(self.admin)
        shown_version = version_of(self.client.get(self.url("staff:booking_move", self.b.pk)))
        move_booking(
            booking_id=self.b.pk,
            new_starts_at=timeutils.aware(self.day, dt.time(10, 0)),
            expected_version=shown_version,
            actor=Actor.staff(self.manager),
        )
        before = self.snapshot(self.b)
        response = self.move(16, version=shown_version)
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertIn("modifié entre-temps", self.messages_of(response)[0])
        self.assertUnchanged(self.b, before)
        self.assertEqual(self.refresh(self.b).starts_at, timeutils.aware(self.day, dt.time(10, 0)))

    def test_rendez_vous_deja_commence_ou_annule_ne_se_deplace_pas(self):
        self.login(self.admin)
        started = self.past_booking(self.alice)
        cancelled = self.future_booking(self.alice, weeks_ahead=3, status=Booking.Status.CANCELLED)
        for booking in (started, cancelled):
            before = self.snapshot(booking)
            tomorrow = timeutils.local_today() + dt.timedelta(days=8)
            for method in ("get", "post"):
                if method == "get":
                    response = self.client.get(self.url("staff:booking_move", booking.pk))
                else:
                    response = self.post(
                        "staff:booking_move", booking, prof=self.alice.pk, creneau=self.iso(10, 0, tomorrow)
                    )
                self.assertRedirects(response, self.detail_url(booking), fetch_redirect_response=False)
            self.assertUnchanged(booking, before)

    def test_double_envoi(self):
        self.login(self.admin)
        data = {"prof": self.alice.pk, "creneau": self.iso(16), "version": self.b.version}
        first = self.client.post(self.url("staff:booking_move", self.b.pk), data)
        second = self.client.post(self.url("staff:booking_move", self.b.pk), data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(self.refresh(self.b).version, 2)
        self.assertEqual(OutboundEmail.objects.filter(booking=self.b, kind="family_moved").count(), 1)


class MoveRightsTests(MoveTestCase):
    def test_sans_droit_de_gerer(self):
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            before = self.snapshot(self.b)
            self.assertRefused(self.client.get(self.url("staff:booking_move", self.b.pk)))
            self.assertRefused(self.move(16))
            self.assertUnchanged(self.b, before)

    def test_hors_perimetre(self):
        bruno_booking = self.future_booking(self.bruno)
        before = self.snapshot(bruno_booking)
        self.login(self.manager_alice)
        self.assertEqual(self.client.get(self.url("staff:booking_move", bruno_booking.pk)).status_code, 404)
        response = self.post(
            "staff:booking_move",
            bruno_booking,
            prof=self.bruno.pk,
            creneau=self.iso(16, 0, timeutils.to_local(bruno_booking.starts_at).date()),
        )
        self.assertEqual(response.status_code, 404)
        self.assertUnchanged(bruno_booking, before)

    def test_gestionnaire_a_perimetre_restreint_ne_peut_pas_envoyer_chez_un_autre_professeur(self):
        self.login(self.manager_alice)
        before = self.snapshot(self.b)
        response = self.move(16, teacher=self.bruno)
        self.assertRefused(response)
        self.assertUnchanged(self.b, before)

    def test_agents_autorises(self):
        for number, user in enumerate((self.admin, self.manager, self.manager_alice, self.prof_alice, self.prof_carla)):
            booking = self.future_booking(self.alice, weeks_ahead=number + 2, minutes=30)
            day = timeutils.to_local(booking.starts_at).date()
            self.login(user)
            response = self.post(
                "staff:booking_move", booking, prof=self.alice.pk, creneau=self.iso(10, 0, day), jour=day.isoformat()
            )
            self.assertEqual(response.status_code, 302, user.role)
            self.assertEqual(timeutils.to_local(self.refresh(booking).starts_at).hour, 10)


class MoveMemeCreneauTests(MoveTestCase):
    def test_deplacer_vers_le_creneau_actuel_ne_fait_rien(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post("staff:booking_move", self.b, prof=self.alice.pk, creneau=self.b.starts_at.isoformat())
        self.assertEqual(response.status_code, 302)
        self.assertIn("déjà celui du rendez-vous", self.messages_of(response)[0])
        self.assertUnchanged(self.b, before)


class MoveChampCacheAltereTests(MoveTestCase):
    def test_professeur_altere_message_generique(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post("staff:booking_move", self.b, prof="abc", creneau=self.iso(16))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Le formulaire n&#x27;est plus à jour")
        self.assertUnchanged(self.b, before)
