"""Saisie d'un rendez-vous par un agent (staff:booking_create)."""

import datetime as dt
import uuid

from core import timeutils
from core.models import Booking, BookingEvent, Instrument, OutboundEmail, PersonalLink, SiteSettings
from core.tests.factories import next_weekday
from staff.tests.helpers import ActionTestCase


class CreateTestCase(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.start = next_weekday(1, hour=15)  # un mardi, 15 h : dans les horaires d'Alice et de Bruno
        self.day = timeutils.to_local(self.start).date()

    def student(self, **extra):
        data = {
            "student_last_name": "Dupont",
            "student_first_name": "Camille",
            "email": "Famille.Dupont@example.fr",
            "instrument": "Piano",
            "phone": "06 12 34 56 78",
        }
        data.update(extra)
        return data

    def submit(self, teacher=None, start=None, **extra):
        data = {
            "prof": (teacher or self.alice).pk,
            "creneau": (start or self.start).isoformat(),
            "jour": self.day.isoformat(),
            "cle": uuid.uuid4().hex,
        }
        data.update(self.student())
        data.update(extra)
        return self.client.post(self.url("staff:booking_create"), data)


class CreatePageTests(CreateTestCase):
    def get(self, user, **query):
        self.login(user)
        return self.client.get(self.url("staff:booking_create", **query))

    def test_administrateur_choisit_parmi_tous_les_professeurs(self):
        response = self.get(self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual({t.pk for t in response.context["teachers"]}, {self.alice.pk, self.bruno.pk, self.carla.pk})
        self.assertIsNone(response.context["picker"])
        self.assertContains(response, "Choisissez un professeur")

    def test_professeur_arrive_sur_son_agenda_et_peut_choisir_un_agenda_consulte(self):
        """Version 0.7.0-rc3 : tout agenda consulté propose la saisie ; le professeur arrive sur le sien."""
        response = self.get(self.prof_bruno)
        self.assertEqual({t.pk for t in response.context["teachers"]}, {self.alice.pk, self.bruno.pk, self.carla.pk})
        self.assertEqual(response.context["target"], self.bruno)
        self.assertIsNotNone(response.context["picker"])
        self.assertFalse(response.context["read_only_teacher"])
        self.assertRegex(self.html(response), r'<select[^>]*name="prof"')

    def test_professeur_avec_gestion_supplementaire(self):
        """Deux agendas gérés : aucun n'est choisi d'avance."""
        response = self.get(self.prof_carla)
        self.assertEqual({t.pk for t in response.context["teachers"]}, {self.alice.pk, self.bruno.pk, self.carla.pk})
        self.assertIsNone(response.context["target"])

    def test_gestionnaire_a_perimetre_restreint(self):
        response = self.get(self.manager_alice)
        self.assertEqual([t.pk for t in response.context["teachers"]], [self.alice.pk])

    def test_lecteurs_saisissent_dans_les_agendas_consultes(self):
        for user in (self.reader, self.reader_contacts):
            response = self.get(user)
            self.assertEqual(response.status_code, 200, user.role)
            self.assertEqual(
                {t.pk for t in response.context["teachers"]}, {self.alice.pk, self.bruno.pk, self.carla.pk}
            )
        response = self.get(self.reader_alice)
        self.assertEqual([t.pk for t in response.context["teachers"]], [self.alice.pk])
        self.assertEqual(response.context["target"], self.alice)
        self.assertTrue(response.context["read_only_teacher"])
        self.assertContains(response, "Vous consultez l'agenda d&#x27;Alice Martin")
        # Ni catégorie ni couleur : l'apparence d'un rendez-vous dans l'agenda revient à qui le gère.
        self.assertNotIn("category", response.context["form"].fields)

    def test_aucun_agenda_consulte_ouvert(self):
        for teacher in (self.alice, self.bruno, self.carla):
            teacher.active = False
            teacher.save(update_fields=["active"])
        response = self.get(self.reader)
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Aucun agenda que vous consultez ne propose de rendez-vous", status_code=403)

    def test_professeur_desactive_non_propose(self):
        self.bruno.active = False
        self.bruno.save()
        response = self.get(self.admin)
        self.assertNotIn(self.bruno.pk, {t.pk for t in response.context["teachers"]})

    def test_le_professeur_choisi_reste_selectionne_apres_le_choix_du_jour(self):
        response = self.get(self.admin, prof=self.alice.pk, jour=self.day.isoformat())
        self.assertContains(response, f'<option value="{self.alice.pk}" selected>')
        # Le formulaire de recherche d'un jour transmet bien le professeur et conserve l'adresse de retour.
        response = self.get(self.admin, prof=self.bruno.pk, next="/gestion/agenda?semaine=2035-03-05&prof=")
        self.assertContains(response, f'<option value="{self.bruno.pk}" selected>')
        self.assertContains(response, 'name="next" value="/gestion/agenda?semaine=2035-03-05&amp;prof="')

    def test_professeur_unique_transmis_dans_le_formulaire_de_recherche(self):
        response = self.get(self.reader_alice, jour=self.day.isoformat())
        self.assertContains(response, f'<input type="hidden" name="prof" value="{self.alice.pk}">')

    def test_creneaux_libres_du_jour(self):
        response = self.get(self.admin, prof=self.alice.pk, jour=self.day.isoformat())
        picker = response.context["picker"]
        self.assertEqual(picker.selected_day, self.day)
        self.assertIn("15:00", [s.start_label for s in picker.slots])
        self.assertContains(response, 'type="radio" name="creneau"')
        self.assertContains(response, 'name="student_last_name"')
        self.assertContains(response, 'name="cle"')

    def test_un_creneau_pris_n_est_pas_propose(self):
        self.booking(self.alice, self.start)
        picker = self.get(self.admin, prof=self.alice.pk, jour=self.day.isoformat()).context["picker"]
        self.assertNotIn("15:00", [s.start_label for s in picker.slots])

    def test_sans_jour_demande_on_propose_le_premier_jour_avec_des_creneaux(self):
        # Carla ne travaille que le jeudi : la page s'ouvre directement sur son prochain jeudi.
        carla_user = self.prof_carla
        response = self.get(carla_user, prof=self.carla.pk)
        picker = response.context["picker"]
        self.assertEqual(picker.selected_day.weekday(), 3)
        self.assertGreaterEqual(picker.selected_day, timeutils.local_today())
        self.assertTrue(picker.slots)
        self.assertIn('name="creneau"', self.html(response))

    def test_jour_demande_explicitement_jamais_remplace(self):
        monday = timeutils.local_today() + dt.timedelta(days=(7 - timeutils.local_today().weekday()))
        response = self.get(self.admin, prof=self.alice.pk, jour=monday.isoformat())
        self.assertEqual(response.context["picker"].selected_day, monday)
        self.assertEqual(response.context["picker"].slots, [])

    def test_professeur_non_consulte_ignore(self):
        response = self.get(self.reader_alice, prof=self.bruno.pk, jour=self.day.isoformat())
        self.assertEqual(response.context["target"], self.alice)

    def test_agenda_d_un_collegue_consulte(self):
        response = self.get(self.prof_alice, prof=self.bruno.pk, jour=self.day.isoformat())
        self.assertEqual(response.context["target"], self.bruno)
        self.assertTrue(response.context["read_only_teacher"])

    def test_jour_sans_creneau(self):
        sunday = self.day + dt.timedelta(days=5)
        response = self.get(self.admin, prof=self.alice.pk, jour=sunday.isoformat())
        self.assertContains(response, "Aucun créneau libre ce jour-là")
        self.assertNotContains(response, 'name="student_last_name"')


class CreatePostTests(CreateTestCase):
    def test_creation_nominale(self):
        self.login(self.prof_alice)
        response = self.submit()
        booking = Booking.objects.get(student_last_name="Dupont")
        self.assertRedirects(response, self.detail_url(booking), fetch_redirect_response=False)
        self.assertEqual(booking.teacher, self.alice)
        self.assertEqual(booking.starts_at, self.start)
        self.assertEqual(booking.duration, self.alice.default_duration)
        self.assertEqual(booking.source, Booking.Source.STAFF)
        self.assertEqual(booking.email, "famille.dupont@example.fr")
        self.assertEqual(booking.phone, "06 12 34 56 78")
        event = booking.events.get(action=BookingEvent.Action.CREATED)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.STAFF)
        self.assertEqual(event.actor, self.prof_alice)
        self.assertIn("enregistré", self.messages_of(response)[0])

    def test_la_famille_recoit_la_confirmation_et_son_lien(self):
        self.login(self.admin)
        self.submit()
        booking = Booking.objects.get(student_last_name="Dupont")
        mail = OutboundEmail.objects.get(booking=booking, kind="family_confirmation")
        self.assertEqual(mail.to_address, "famille.dupont@example.fr")
        self.assertTrue(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).exists())
        self.assertIn("/rendez-vous/", mail.body_text)

    def test_creation_chez_un_professeur_gere_en_plus(self):
        self.login(self.prof_carla)
        response = self.submit(teacher=self.alice)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.get(student_last_name="Dupont").teacher, self.alice)

    def test_agenda_non_consulte_refuse(self):
        self.login(self.reader_alice)
        response = self.submit(teacher=self.bruno)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Booking.objects.filter(student_last_name="Dupont").exists())
        self.assertFalse(OutboundEmail.objects.exists())

    def test_lecteur_et_collegue_saisissent_dans_un_agenda_consulte(self):
        """Version 0.7.0-rc3 : lecteur, ou professeur dans l'agenda d'un collègue : le rendez-vous est enregistré."""
        cases = (
            (self.reader_alice, self.start, "Lecteur"),
            (self.prof_bruno, self.start + dt.timedelta(hours=1), "Collegue"),
        )
        for user, start, name in cases:
            self.login(user)
            response = self.submit(teacher=self.alice, start=start, student_last_name=name)
            booking = Booking.objects.get(student_last_name=name)
            self.assertRedirects(response, self.detail_url(booking), fetch_redirect_response=False)
            self.assertEqual(booking.teacher, self.alice)
            self.assertEqual(booking.source, Booking.Source.STAFF)
            self.assertEqual(booking.events.get().actor, user)
            self.assertTrue(OutboundEmail.objects.filter(booking=booking, kind="family_confirmation").exists())

    def test_gestionnaire_a_perimetre_restreint_hors_perimetre(self):
        self.login(self.manager_alice)
        response = self.submit(teacher=self.bruno)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Booking.objects.filter(student_last_name="Dupont").exists())

    def test_professeur_desactive_refuse(self):
        self.bruno.active = False
        self.bruno.save()
        self.login(self.admin)
        response = self.submit(teacher=self.bruno)
        self.assertEqual(response.status_code, 403)

    def test_creneau_deja_pris_la_saisie_est_conservee(self):
        self.booking(self.alice, self.start)
        self.login(self.admin)
        response = self.submit()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "n&#x27;est plus disponible")
        self.assertContains(response, 'id="error-summary"')
        self.assertContains(response, 'value="Dupont"')
        self.assertContains(response, 'value="Camille"')
        self.assertEqual(Booking.objects.filter(teacher=self.alice).count(), 1)
        # Les créneaux affichés sont recalculés : le créneau pris n'y est plus.
        self.assertNotIn("15:00", [s.start_label for s in response.context["picker"].slots])

    def test_creneau_hors_horaires(self):
        self.login(self.admin)
        response = self.submit(start=timeutils.aware(self.day, dt.time(6, 0)))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Booking.objects.filter(student_last_name="Dupont").exists())

    def test_creneau_dans_le_passe(self):
        self.login(self.admin)
        response = self.submit(start=timeutils.now() - dt.timedelta(days=2))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Booking.objects.filter(student_last_name="Dupont").exists())

    def test_au_dela_de_l_horizon_de_reservation(self):
        settings = SiteSettings.load()
        settings.booking_horizon_days = 1
        settings.save()
        self.login(self.admin)
        response = self.submit()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Booking.objects.filter(student_last_name="Dupont").exists())

    def test_aucun_creneau_choisi(self):
        self.login(self.admin)
        response = self.submit(creneau="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choisissez un créneau")
        self.assertFalse(Booking.objects.exists())

    def test_champs_obligatoires_et_formats(self):
        self.login(self.admin)
        cases = [
            {"student_last_name": ""},
            {"student_first_name": ""},
            {"email": ""},
            {"email": "pas-un-mail"},
            {"email": "nom@localhost"},
            {"instrument": ""},
            {"phone": "abc"},
            {"student_last_name": "=1+1"},
            {"student_first_name": "x" * 121},
        ]
        for case in cases:
            response = self.submit(**case)
            self.assertEqual(response.status_code, 200, case)
            self.assertContains(response, 'id="error-summary"')
        self.assertFalse(Booking.objects.exists())

    def test_instrument_pris_dans_la_liste_parametree(self):
        Instrument.objects.create(name="Piano")
        Instrument.objects.create(name="Violon")
        Instrument.objects.create(name="Ocarina", active=False, retired=True)
        self.login(self.admin)
        response = self.client.get(self.url("staff:booking_create", prof=self.alice.pk, jour=self.day.isoformat()))
        self.assertContains(response, '<option value="Violon">')
        self.assertNotContains(response, "Ocarina")
        self.assertNotContains(response, "hors liste")  # nouveau rendez-vous : aucune valeur actuelle à garder
        response = self.submit(instrument="Trombone")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choisissez une valeur dans la liste proposée")
        response = self.submit(instrument="Piano")
        self.assertEqual(response.status_code, 302)

    def test_la_classe_n_est_plus_demandee(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:booking_create", prof=self.alice.pk, jour=self.day.isoformat()))
        self.assertNotContains(response, 'name="class_name"')
        self.assertNotContains(response, "Classe")
        self.assertEqual(self.submit(class_name="Cycle 1").status_code, 302)  # une valeur envoyée est ignorée
        self.assertEqual(Booking.objects.get(student_last_name="Dupont").class_name, "")

    def test_double_envoi_ne_cree_qu_un_rendez_vous(self):
        self.login(self.admin)
        key = uuid.uuid4().hex
        first = self.submit(cle=key)
        second = self.submit(cle=key)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(Booking.objects.filter(student_last_name="Dupont").count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_confirmation").count(), 1)

    def test_cle_invalide_ignoree(self):
        self.login(self.admin)
        response = self.submit(cle="n'importe quoi")
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Booking.objects.get(student_last_name="Dupont").idempotency_key)

    def test_une_meme_famille_peut_reserver_pour_plusieurs_enfants(self):
        self.login(self.admin)
        self.submit()
        later = self.start + dt.timedelta(minutes=30)
        self.submit(start=later, student_first_name="Louis")
        self.assertEqual(Booking.objects.filter(email="famille.dupont@example.fr").count(), 2)

    def test_retour_next(self):
        self.login(self.admin)
        response = self.submit(next="/gestion/agenda?semaine=2035-03-05&prof=")
        booking = Booking.objects.get(student_last_name="Dupont")
        self.assertIn(f"/gestion/reservations/{booking.pk}/", response["Location"])
        self.assertIn("next=", response["Location"])

    def test_next_malveillant_ignore(self):
        self.login(self.admin)
        response = self.submit(next="https://evil.example/")
        self.assertNotIn("evil", response["Location"])

    def test_creation_journalisee(self):
        from core.models import SecurityEvent

        self.login(self.admin)
        self.submit()
        event = SecurityEvent.objects.get(kind="staff_booking_created")
        self.assertNotIn("Dupont", str(event.detail))
        self.assertNotIn("example.fr", str(event.detail))

    def test_limitation_du_nombre_de_creations(self):
        from unittest import mock

        self.login(self.admin)
        with mock.patch.dict("staff.common.LIMITS", {"create": 2}):
            statuses = [
                self.submit(start=self.start + dt.timedelta(minutes=30 * i), student_first_name=f"E{i}").status_code
                for i in range(4)
            ]
        self.assertEqual(statuses, [302, 302, 429, 429])
        self.assertEqual(Booking.objects.count(), 2)
