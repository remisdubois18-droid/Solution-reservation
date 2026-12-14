"""Ouvertures ponctuelles (EF-14) : ajout, validations, suppression."""

import datetime as dt
from unittest import mock

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    flash_text,
    future_day,
    inspect,
    main_url,
    make_booking,
    messages_with_level,
    next_dst_sunday,
    page_text,
    paris,
    url,
)
from core import timeutils
from core.models import AvailabilityException, Booking
from core.services import availability

UTC = dt.timezone.utc


def opening_data(day=None, **overrides):
    data = {"date": (day or future_day(3)).isoformat(), "start_time": "10:00", "end_time": "12:00", "reason": ""}
    data.update(overrides)
    return data


class OpeningAddTests(AvailabilityTestCase):
    def post_add(self, data=None, **overrides):
        data = dict(opening_data() if data is None else data)
        data.update(overrides)
        return self.client.post(url("open_add", self.teacher.pk), data)

    def openings(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.OPEN)

    def test_ajout_nominal(self):
        response = self.post_add(reason="Stage de printemps")
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        item = self.openings().get()
        self.assertEqual(item.starts_at, paris(future_day(3), 10, 0))
        self.assertEqual(item.ends_at, paris(future_day(3), 12, 0))
        self.assertEqual(item.reason, "Stage de printemps")
        self.assertEqual(item.created_by, self.admin)
        self.assertIn("Créneaux ponctuels ajoutés", flash_text(response))
        self.assertEqual(messages_with_level(response, "warning"), [])

    def test_les_creneaux_apparaissent(self):
        thursday = future_day(3)
        self.assertEqual(availability.free_slots(self.teacher, thursday), [])
        self.post_add()
        slots = availability.free_slots(self.teacher, thursday)
        self.assertEqual([s.start_label for s in slots], ["10:00", "10:30", "11:00", "11:30"])

    def test_l_ajout_est_journalise(self):
        self.post_add()
        event = self.events("availability_open_added").get()
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["teacher"], self.teacher.pk)
        self.assertIn("starts_at", event.detail)

    def test_motif_facultatif(self):
        self.post_add()
        self.assertEqual(self.openings().get().reason, "")

    def test_heure_d_ete_et_heure_d_hiver(self):
        for month, utc_hour in ((3, 8), (10, 9)):  # 10 h à Paris : 8 h UTC le dernier dimanche de mars, 9 h en octobre
            with self.subTest(month=month):
                AvailabilityException.objects.all().delete()
                sunday = next_dst_sunday(month)
                self.post_add(opening_data(sunday))
                expected = dt.datetime.combine(sunday, dt.time(utc_hour, 0), UTC)
                self.assertEqual(self.openings().get().starts_at, expected)

    def test_ouverture_le_jour_meme_encore_a_venir(self):
        # Heure figée, un mercredi à 10 h 17 : avant, le test partait de l'heure réelle et se sautait lui-même de 22 h
        # à 0 h 30 (heure de Paris) ; il tourne maintenant à chaque fois, sur la même journée.
        wednesday = dt.date(2026, 11, 4)
        with mock.patch.object(timeutils, "now", return_value=paris(wednesday, 10, 17)):
            response = self.post_add(opening_data(wednesday, start_time="09:47", end_time="11:17"))
            # Le même jour, une ouverture qui finit à l'instant même est déjà passée.
            ended = self.post_add(opening_data(wednesday, start_time="08:00", end_time="10:17"))
        self.assertEqual(response.status_code, 302)
        item = self.openings().get()
        self.assertEqual((item.starts_at, item.ends_at), (paris(wednesday, 9, 47), paris(wednesday, 11, 17)))
        self.assertEqual(ended.status_code, 200)
        self.assertIn("déjà passés", " ".join(ended.context["form"].errors["date"]))
        self.assertEqual(self.openings().count(), 1)


class OpeningValidationTests(AvailabilityTestCase):
    def post_add(self, **overrides):
        return self.client.post(url("open_add", self.teacher.pk), opening_data(**overrides))

    def assertRejected(self, response, field, text=""):
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertIn(field, form.errors)
        self.assertIn(text, " ".join(form.errors[field]))
        self.assertEqual(AvailabilityException.objects.filter(kind=Kind.OPEN).count(), 0)

    def test_fin_avant_debut(self):
        self.assertRejected(self.post_add(start_time="12:00", end_time="10:00"), "end_time", "après le début")

    def test_fin_egale_au_debut(self):
        self.assertRejected(self.post_add(start_time="10:00", end_time="10:00"), "end_time", "après le début")

    def test_date_passee(self):
        yesterday = (timeutils.local_today() - dt.timedelta(days=1)).isoformat()
        self.assertRejected(self.post_add(date=yesterday), "date", "déjà passés")

    def test_date_invalide(self):
        self.assertRejected(self.post_add(date="2026-13-45"), "date", "pas valide")
        self.assertRejected(self.post_add(date=""), "date", "Indiquez")

    def test_date_trop_eloignee(self):
        self.assertRejected(self.post_add(date="2099-01-01"), "date", "trop éloignée")

    def test_heures_invalides_ou_absentes(self):
        self.assertRejected(self.post_add(start_time="99:99"), "start_time", "pas valide")
        self.assertRejected(self.post_add(end_time=""), "end_time", "Indiquez")

    def test_motif_trop_long(self):
        self.assertRejected(self.post_add(reason="m" * 201), "reason", "200")

    def test_motif_normalise_sur_une_ligne(self):
        self.post_add(reason="  deux\nlignes \r\n  ici ")
        self.assertEqual(AvailabilityException.objects.get(kind=Kind.OPEN).reason, "deux lignes ici")

    def test_erreurs_accessibles(self):
        response = self.post_add(start_time="12:00", end_time="10:00")
        page = inspect(response)
        self.assertEqual(page.h1, 1)
        self.assertIn("erreur-end_time", " ".join(page.aria_describedby))
        for field_id, _kind in page.fields:
            self.assertIn(field_id, page.label_for)
        self.assertContains(response, 'id="error-summary"')


class OpeningWarningTests(AvailabilityTestCase):
    def post_add(self, **overrides):
        return self.client.post(url("open_add", self.teacher.pk), opening_data(**overrides))

    def test_avertissement_si_la_plage_n_est_pas_un_multiple_de_la_duree(self):
        response = self.post_add(start_time="10:00", end_time="11:10")
        warnings = messages_with_level(response, "warning")
        self.assertEqual(len(warnings), 1)
        self.assertIn("10 dernières minutes", warnings[0])
        self.assertEqual(AvailabilityException.objects.filter(kind=Kind.OPEN).count(), 1)

    def test_avertissement_si_plus_courte_qu_un_rendez_vous(self):
        warnings = messages_with_level(self.post_add(start_time="10:00", end_time="10:15"), "warning")
        self.assertIn("aucun créneau", warnings[0])

    def test_avertissement_si_une_fermeture_recouvre_l_ouverture(self):
        thursday = future_day(3)
        self.make_closure(self.teacher, paris(thursday, 11, 0), paris(thursday, 13, 0))
        warnings = messages_with_level(self.post_add(), "warning")
        self.assertEqual(len(warnings), 1)
        self.assertIn("fermeture recouvre ces créneaux", warnings[0])
        # Les fermetures sont prioritaires : seuls les créneaux avant 11 h restent.
        self.assertEqual([s.start_label for s in availability.free_slots(self.teacher, thursday)], ["10:00", "10:30"])

    def test_la_fermeture_d_un_collegue_ne_declenche_pas_d_avertissement(self):
        thursday = future_day(3)
        self.make_closure(self.other, paris(thursday, 0), paris(thursday + dt.timedelta(days=1), 0))
        self.assertEqual(messages_with_level(self.post_add(), "warning"), [])


class OpeningDeleteTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.opening = self.make_opening(self.teacher, reason="Stage")

    def test_la_confirmation_ne_supprime_rien(self):
        response = self.client.get(url("open_delete", self.opening.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("Supprimer ces créneaux ponctuels", page_text(response))
        self.assertTrue(AvailabilityException.objects.filter(pk=self.opening.pk).exists())

    def test_suppression(self):
        response = self.client.post(url("open_delete", self.opening.pk))
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.assertFalse(AvailabilityException.objects.filter(pk=self.opening.pk).exists())
        self.assertIn("Créneaux ponctuels supprimés", flash_text(response))
        self.assertEqual(self.events("availability_open_deleted").get().detail["opening"], self.opening.pk)

    def test_les_creneaux_disparaissent_mais_pas_les_rendez_vous(self):
        thursday = future_day(3)
        self.assertEqual(len(availability.free_slots(self.teacher, thursday)), 4)
        booking = make_booking(self.teacher, paris(thursday, 10, 0))
        self.client.post(url("open_delete", self.opening.pk))
        self.assertEqual(availability.free_slots(self.teacher, thursday), [])
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)

    def test_la_confirmation_precise_que_les_rendez_vous_ne_changent_pas(self):
        response = self.client.get(url("open_delete", self.opening.pk))
        self.assertIn("ne sont pas modifiés", page_text(response))
