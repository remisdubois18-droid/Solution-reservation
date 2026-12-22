"""Profil en consultation seule : la saisie d'un rendez-vous est refusée (constat d'audit DRO-03).

Avant la correction, le niveau « Lecture » des rendez-vous permettait toujours d'enregistrer un rendez-vous sur un
créneau libre (et donc d'envoyer un e-mail avec le lien personnel vers l'adresse saisie) : aucun réglage ne donnait la
seule consultation. La case « Saisir un rendez-vous sur un créneau libre » du profil la donne ; elle reste cochée pour
le Lecteur de départ, pour garder le fonctionnement d'avant.
"""

import importlib

from django.apps import apps

from core import permissions
from core.models import Booking, OutboundEmail, Profile, SecurityEvent
from staff.tests.test_create import CreateTestCase

CREATE = "/gestion/reservations/nouveau/"


class ConsultationOnlyTests(CreateTestCase):
    def setUp(self):
        super().setUp()
        self.consultation = Profile.objects.create(
            code="consultation", name="Consultation", bookings=Profile.Level.READ, can_book=False
        )
        self.viewer = self.reader_alice
        self.viewer.profile = self.consultation
        self.viewer.save()

    def test_adresse_de_la_saisie(self):
        self.assertEqual(self.url("staff:booking_create"), CREATE)

    def test_consultation_seule_403_en_get_comme_en_post(self):
        self.login(self.viewer)
        self.assertEqual(self.client.get(CREATE).status_code, 403)
        self.assertEqual(self.client.get(CREATE, {"prof": self.alice.pk}).status_code, 403)
        response = self.submit(teacher=self.alice)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Booking.objects.filter(student_last_name="Dupont").exists())
        self.assertFalse(OutboundEmail.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(user=self.viewer, kind="staff_action_refused").exists())

    def test_la_consultation_reste_possible_sans_bouton_de_saisie(self):
        self.booking(teacher=self.alice)
        self.login(self.viewer)
        for page in ("staff:agenda", "staff:bookings"):
            response = self.client.get(self.url(page))
            self.assertEqual(response.status_code, 200, page)
            self.assertNotContains(response, CREATE)

    def test_lecteur_de_depart_saisit_toujours(self):
        reader = Profile.objects.get(code="reader")
        self.assertTrue(reader.can_book)
        self.login(self.reader)
        self.assertEqual(self.client.get(CREATE).status_code, 200)
        self.assertContains(self.client.get(self.url("staff:bookings")), CREATE)

    def test_case_forcee_selon_le_niveau_des_rendez_vous(self):
        writer = Profile.objects.create(code="ecrit", name="Écrit", bookings=Profile.Level.WRITE, can_book=False)
        nothing = Profile.objects.create(code="rien", name="Rien", bookings=Profile.Level.NONE, can_book=True)
        self.assertTrue(writer.can_book)
        self.assertFalse(nothing.can_book)

    def test_un_gestionnaire_en_consultation_seule_ne_donne_pas_la_saisie(self):
        reader = Profile.objects.get(code="reader")
        self.assertFalse(permissions.profile_within(reader, self.consultation))
        self.assertTrue(permissions.profile_within(self.consultation, reader))

    def test_migration_retire_la_saisie_aux_profils_sans_rendez_vous(self):
        migration = importlib.import_module("core.migrations.0041_profil_saisie_rendez_vous")
        dpo = Profile.objects.filter(bookings=Profile.Level.NONE)
        Profile.objects.filter(pk__in=dpo).update(can_book=True)
        migration.no_booking_without_access(apps, None)
        self.assertFalse(Profile.objects.filter(bookings=Profile.Level.NONE, can_book=True).exists())
        self.assertTrue(Profile.objects.get(code="reader").can_book)
