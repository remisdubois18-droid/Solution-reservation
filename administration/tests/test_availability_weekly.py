"""Horaires hebdomadaires récurrents et durée d'un rendez-vous (EF-14)."""

import datetime as dt

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    flash_text,
    future_day,
    inspect,
    main_url,
    make_booking,
    messages_with_level,
    paris,
    url,
)
from core.models import Booking, WeeklyAvailability
from core.services import availability


def weekly_data(**overrides):
    data = {"weekday": 4, "start_time": "09:00", "end_time": "12:00", "valid_from": "", "valid_until": ""}
    data.update(overrides)
    return data


class WeeklyAddTests(AvailabilityTestCase):
    def post_add(self, **overrides):
        return self.client.post(url("weekly_add", self.teacher.pk), weekly_data(**overrides))

    def test_ajout_nominal(self):
        response = self.post_add()
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        rule = WeeklyAvailability.objects.get(teacher=self.teacher, weekday=4)
        self.assertEqual((rule.start_time, rule.end_time), (dt.time(9, 0), dt.time(12, 0)))
        self.assertIsNone(rule.valid_from)
        self.assertIsNone(rule.valid_until)
        self.assertIn("Horaires habituels ajoutés", flash_text(response))
        self.assertIn("vendredi de 09:00 à 12:00", flash_text(response))

    def test_les_creneaux_apparaissent_pour_les_familles(self):
        friday = future_day(4)
        self.assertEqual(availability.free_slots(self.teacher, friday), [])
        self.post_add()
        slots = availability.free_slots(self.teacher, friday)
        self.assertEqual([s.start_label for s in slots], ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"])

    def test_l_ajout_est_journalise(self):
        self.post_add()
        event = self.events("availability_weekly_added").get()
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["teacher"], self.teacher.pk)
        self.assertEqual(event.detail["after"]["start"], "09:00")
        self.assertEqual(event.detail["after"]["weekday"], 4)

    def test_le_professeur_vient_de_l_adresse_pas_du_formulaire(self):
        self.client.post(url("weekly_add", self.teacher.pk), weekly_data(teacher=self.other.pk))
        self.assertTrue(WeeklyAvailability.objects.filter(teacher=self.teacher, weekday=4).exists())
        self.assertFalse(WeeklyAvailability.objects.filter(teacher=self.other, weekday=4).exists())

    def test_le_formulaire_propose_le_jour_demande(self):
        response = self.client.get(url("weekly_add", self.teacher.pk) + "?jour=3")
        self.assertEqual(response.context["form"]["weekday"].value(), 3)

    def test_un_jour_invalide_dans_l_adresse_est_ignore(self):
        response = self.client.get(url("weekly_add", self.teacher.pk) + "?jour=42")
        self.assertEqual(response.status_code, 200)

    def test_avec_dates_de_validite(self):
        start = future_day(0)
        end = start + dt.timedelta(days=60)
        self.post_add(valid_from=start.isoformat(), valid_until=end.isoformat())
        rule = WeeklyAvailability.objects.get(teacher=self.teacher, weekday=4)
        self.assertEqual((rule.valid_from, rule.valid_until), (start, end))

    def test_dates_saisies_a_la_francaise(self):
        self.post_add(valid_from="15/12/2030")
        rule = WeeklyAvailability.objects.get(teacher=self.teacher, weekday=4)
        self.assertEqual(rule.valid_from, dt.date(2030, 12, 15))

    def test_heures_saisies_avec_un_h(self):
        self.post_add(start_time="9h30", end_time="11h")
        rule = WeeklyAvailability.objects.get(teacher=self.teacher, weekday=4)
        self.assertEqual((rule.start_time, rule.end_time), (dt.time(9, 30), dt.time(11, 0)))


class WeeklyValidationTests(AvailabilityTestCase):
    def post_add(self, **overrides):
        return self.client.post(url("weekly_add", self.teacher.pk), weekly_data(**overrides))

    def assertRejected(self, response, field, text=""):
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertIn(field, form.errors)
        self.assertIn(text, " ".join(form.errors[field]))
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher).count(), 1)

    def test_fin_avant_debut(self):
        response = self.post_add(start_time="14:00", end_time="10:00")
        self.assertRejected(response, "end_time", "avant le début")

    def test_fin_egale_au_debut(self):
        self.assertRejected(self.post_add(start_time="10:00", end_time="10:00"), "end_time", "après le début")

    def test_une_plage_ne_peut_pas_passer_minuit(self):
        response = self.post_add(start_time="22:00", end_time="00:00")
        self.assertRejected(response, "end_time", "minuit")

    def test_chevauchement_le_meme_jour(self):
        # Mardi 14:00-17:00 existe déjà.
        response = self.post_add(weekday=1, start_time="16:00", end_time="18:00")
        self.assertRejected(response, "start_time", "chevauchent les horaires habituels du mardi de 14:00 à 17:00")

    def test_chevauchement_plage_incluse(self):
        self.assertRejected(self.post_add(weekday=1, start_time="15:00", end_time="16:00"), "start_time", "chevauche")

    def test_chevauchement_plage_englobante(self):
        self.assertRejected(self.post_add(weekday=1, start_time="08:00", end_time="20:00"), "start_time", "chevauche")

    def test_message_de_chevauchement_dans_le_resume_d_erreurs(self):
        response = self.post_add(weekday=1, start_time="16:00", end_time="18:00")
        self.assertContains(response, 'id="error-summary"')
        self.assertContains(response, "chevauchent les horaires habituels")

    def test_des_plages_qui_se_touchent_sont_acceptees(self):
        self.assertEqual(self.post_add(weekday=1, start_time="17:00", end_time="18:00").status_code, 302)
        self.assertEqual(self.post_add(weekday=1, start_time="12:00", end_time="14:00").status_code, 302)
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher, weekday=1).count(), 3)

    def test_meme_horaire_un_autre_jour(self):
        self.assertEqual(self.post_add(weekday=2, start_time="14:00", end_time="17:00").status_code, 302)

    def test_meme_horaire_chez_un_collegue(self):
        response = self.client.post(
            url("weekly_add", self.other.pk), weekly_data(weekday=1, start_time="14:00", end_time="17:00")
        )
        self.assertEqual(response.status_code, 302)

    def test_chevauchement_accepte_si_les_dates_de_validite_ne_se_recoupent_pas(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        rule.valid_until = dt.date(2030, 6, 30)
        rule.save()
        response = self.post_add(weekday=1, start_time="15:00", end_time="16:00", valid_from="2030-09-01")
        self.assertEqual(response.status_code, 302)

    def test_chevauchement_refuse_si_les_dates_de_validite_se_recoupent(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        rule.valid_until = dt.date(2030, 6, 30)
        rule.save()
        response = self.post_add(weekday=1, start_time="15:00", end_time="16:00", valid_from="2030-06-30")
        self.assertRejected(response, "start_time", "chevauche")

    def test_une_plage_sans_limite_chevauche_une_plage_datee(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        rule.valid_from = dt.date(2030, 1, 1)
        rule.valid_until = dt.date(2030, 2, 1)
        rule.save()
        self.assertRejected(self.post_add(weekday=1, start_time="15:00", end_time="16:00"), "start_time", "chevauche")

    def test_dates_de_validite_inversees(self):
        response = self.post_add(valid_from="2030-05-10", valid_until="2030-05-01")
        self.assertRejected(response, "valid_until", "même jour")

    def test_validite_d_un_seul_jour_acceptee(self):
        self.assertEqual(self.post_add(valid_from="2030-05-10", valid_until="2030-05-10").status_code, 302)

    def test_date_invalide(self):
        self.assertRejected(self.post_add(valid_from="31/02/2030"), "valid_from", "pas valide")
        self.assertRejected(self.post_add(valid_until="demain"), "valid_until", "pas valide")

    def test_date_trop_eloignee(self):
        self.assertRejected(self.post_add(valid_until="2099-01-01"), "valid_until", "trop éloignée")

    def test_heure_invalide(self):
        self.assertRejected(self.post_add(start_time="25:00"), "start_time", "pas valide")
        self.assertRejected(self.post_add(end_time="midi"), "end_time", "pas valide")

    def test_heures_obligatoires(self):
        response = self.post_add(start_time="", end_time="")
        self.assertEqual(response.status_code, 200)
        self.assertIn("start_time", response.context["form"].errors)
        self.assertIn("end_time", response.context["form"].errors)

    def test_jour_invalide(self):
        self.assertRejected(self.post_add(weekday=7), "weekday", "dans la liste")
        self.assertRejected(self.post_add(weekday=""), "weekday", "Choisissez")
        self.assertRejected(self.post_add(weekday="lundi"), "weekday", "dans la liste")

    def test_aucune_modification_quand_le_formulaire_est_invalide(self):
        self.post_add(start_time="14:00", end_time="10:00")
        self.assertEqual(self.events("availability_weekly_added").count(), 0)

    def test_formulaire_accessible(self):
        response = self.post_add(start_time="14:00", end_time="10:00")
        page = inspect(response)
        self.assertEqual(page.h1, 1)
        # Un libellé pour chaque champ, des erreurs reliées au champ, le résumé en tête de formulaire.
        for field_id, _kind in page.fields:
            self.assertIn(field_id, page.label_for)
        self.assertIn("erreur-end_time", " ".join(page.aria_describedby))
        self.assertIn("erreur-end_time", page.ids)
        self.assertContains(response, "data-focus-on-load")
        self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(len(page.ids), len(set(page.ids)))


class WeeklyWarningTests(AvailabilityTestCase):
    def post_add(self, **overrides):
        return self.client.post(url("weekly_add", self.teacher.pk), weekly_data(**overrides))

    def test_plage_multiple_de_la_duree_sans_avertissement(self):
        response = self.post_add(start_time="09:00", end_time="10:30")
        self.assertEqual(messages_with_level(response, "warning"), [])

    def test_plage_non_multiple_de_la_duree_avertit(self):
        response = self.post_add(start_time="09:00", end_time="10:20")  # 80 min = 2 x 30 + 20
        warnings = messages_with_level(response, "warning")
        self.assertEqual(len(warnings), 1)
        self.assertIn("1 h 20", warnings[0])
        self.assertIn("20 dernières minutes", warnings[0])
        # L'horaire est tout de même enregistré : c'est un avertissement, pas une erreur.
        self.assertTrue(WeeklyAvailability.objects.filter(teacher=self.teacher, weekday=4).exists())

    def test_plage_plus_courte_qu_un_rendez_vous(self):
        response = self.post_add(start_time="09:00", end_time="09:20")
        warnings = messages_with_level(response, "warning")
        self.assertIn("aucun créneau ne sera proposé", warnings[0])

    def test_avertissement_tient_compte_de_la_duree_du_professeur(self):
        self.teacher.default_duration = 45
        self.teacher.save()
        self.assertEqual(messages_with_level(self.post_add(start_time="09:00", end_time="10:30"), "warning"), [])
        warnings = messages_with_level(self.post_add(weekday=5, start_time="09:00", end_time="10:00"), "warning")
        self.assertIn("15 dernières minutes", warnings[0])

    def test_la_liste_signale_les_plages_qui_perdent_des_minutes(self):
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=4, start_time=dt.time(9, 0), end_time=dt.time(10, 10)
        )
        response = self.client.get(main_url(self.teacher))
        self.assertText(response, "n'est pas un multiple de la durée d'un rendez-vous")
        self.assertText(response, "10 dernières minutes")

    def test_la_liste_ne_signale_rien_quand_tout_est_exact(self):
        response = self.client.get(main_url(self.teacher))
        self.assertNoText(response, "n'est pas un multiple")


class WeeklyEditTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.rule = WeeklyAvailability.objects.get(teacher=self.teacher)

    def test_modification(self):
        response = self.client.post(
            url("weekly_edit", self.rule.pk), weekly_data(weekday=1, start_time="13:00", end_time="16:00")
        )
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.rule.refresh_from_db()
        self.assertEqual((self.rule.start_time, self.rule.end_time), (dt.time(13, 0), dt.time(16, 0)))
        self.assertIn("Horaires habituels modifiés", flash_text(response))
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher).count(), 1)

    def test_la_modification_est_journalisee_avec_l_avant_et_l_apres(self):
        self.client.post(url("weekly_edit", self.rule.pk), weekly_data(weekday=1, start_time="13:00", end_time="16:00"))
        event = self.events("availability_weekly_updated").get()
        self.assertEqual(event.detail["before"]["start"], "14:00")
        self.assertEqual(event.detail["after"]["start"], "13:00")
        self.assertEqual(event.detail["rule"], self.rule.pk)

    def test_enregistrer_sans_changer_ne_se_chevauche_pas_lui_meme(self):
        response = self.client.post(
            url("weekly_edit", self.rule.pk), weekly_data(weekday=1, start_time="14:00", end_time="17:00")
        )
        self.assertEqual(response.status_code, 302)

    def test_modification_vers_un_chevauchement(self):
        other = WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(18, 0), end_time=dt.time(19, 0)
        )
        response = self.client.post(
            url("weekly_edit", other.pk), weekly_data(weekday=1, start_time="16:00", end_time="19:00")
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("start_time", response.context["form"].errors)
        other.refresh_from_db()
        self.assertEqual(other.start_time, dt.time(18, 0))

    def test_le_formulaire_de_modification_est_prerempli(self):
        response = self.client.get(url("weekly_edit", self.rule.pk))
        self.assertContains(response, 'value="14:00"')
        self.assertContains(response, 'value="17:00"')
        self.assertContains(response, "Enregistrer les modifications")
        # Un seul verbe pour les horaires habituels (« Modifier », comme le menu « Ajouter ou modifier »), et le
        # même démonstratif que la suppression (« Supprimer ces horaires habituels ? »).
        self.assertContains(response, "<h1>Modifier ces horaires habituels</h1>", html=True)
        self.assertContains(response, "<title>Modifier ces horaires habituels")
        self.assertNotContains(response, "Modifier des horaires habituels")

    def test_on_ne_deplace_pas_une_plage_chez_un_autre_professeur(self):
        self.client.post(
            url("weekly_edit", self.rule.pk),
            weekly_data(weekday=1, start_time="14:00", end_time="17:00", teacher=self.other.pk),
        )
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.teacher, self.teacher)


class WeeklyDeleteTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.rule = WeeklyAvailability.objects.get(teacher=self.teacher)

    def test_la_confirmation_ne_supprime_rien(self):
        response = self.client.get(url("weekly_delete", self.rule.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Supprimer ces horaires habituels")
        self.assertTrue(WeeklyAvailability.objects.filter(pk=self.rule.pk).exists())

    def test_suppression(self):
        response = self.client.post(url("weekly_delete", self.rule.pk))
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.assertFalse(WeeklyAvailability.objects.filter(pk=self.rule.pk).exists())
        self.assertIn("Horaires habituels supprimés", flash_text(response))
        event = self.events("availability_weekly_deleted").get()
        self.assertEqual(event.detail["before"]["start"], "14:00")

    def test_les_creneaux_disparaissent(self):
        tuesday = future_day(1)
        self.assertTrue(availability.free_slots(self.teacher, tuesday))
        self.client.post(url("weekly_delete", self.rule.pk))
        self.assertEqual(availability.free_slots(self.teacher, tuesday), [])

    def test_les_rendez_vous_existants_sont_conserves(self):
        booking = make_booking(self.teacher, paris(future_day(1), 14, 30))
        self.client.post(url("weekly_delete", self.rule.pk))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)

    def test_la_confirmation_annonce_les_rendez_vous_qui_tombent_dans_la_plage(self):
        make_booking(self.teacher, paris(future_day(1), 14, 30))
        make_booking(self.teacher, paris(future_day(1, weeks_ahead=3), 16, 0))
        make_booking(self.teacher, paris(future_day(1), 17, 0))  # hors de la plage (elle finit à 17:00)
        make_booking(self.teacher, paris(future_day(2), 14, 30))  # un autre jour
        response = self.client.get(url("weekly_delete", self.rule.pk))
        self.assertText(response, "2 rendez-vous confirmés tombent dans ces horaires")
        self.assertText(response, "ils sont conservés")

    def test_la_confirmation_sans_rendez_vous(self):
        response = self.client.get(url("weekly_delete", self.rule.pk))
        self.assertText(response, "Aucun rendez-vous à venir ne tombe dans ces horaires")

    def test_un_rendez_vous_annule_n_est_pas_compte(self):
        make_booking(self.teacher, paris(future_day(1), 14, 30), status=Booking.Status.CANCELLED)
        response = self.client.get(url("weekly_delete", self.rule.pk))
        self.assertText(response, "Aucun rendez-vous à venir")

    def test_double_suppression(self):
        self.client.post(url("weekly_delete", self.rule.pk))
        self.assertEqual(self.client.post(url("weekly_delete", self.rule.pk)).status_code, 404)


class DurationTests(AvailabilityTestCase):
    def post_duration(self, value, teacher=None):
        return self.client.post(url("duration", (teacher or self.teacher).pk), {"default_duration": value})

    def test_changement_de_duree(self):
        response = self.post_duration("45")
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.default_duration, 45)
        self.assertIn("45 minutes", flash_text(response))
        event = self.events("availability_duration_changed").get()
        self.assertEqual((event.detail["before"], event.detail["after"]), (30, 45))

    def test_les_creneaux_suivent_la_nouvelle_duree(self):
        self.post_duration("60")
        self.teacher.refresh_from_db()
        slots = availability.free_slots(self.teacher, future_day(1))
        self.assertEqual([s.start_label for s in slots], ["14:00", "15:00", "16:00"])

    def test_avertissement_si_des_plages_ne_se_decoupent_plus(self):
        response = self.post_duration("40")  # 3 h = 180 min = 4 x 40 + 20
        warnings = messages_with_level(response, "warning")
        self.assertEqual(len(warnings), 1)
        self.assertIn("1 horaire habituel ne se découpe plus", warnings[0])

    def test_pas_d_avertissement_si_tout_reste_exact(self):
        self.assertEqual(messages_with_level(self.post_duration("60"), "warning"), [])

    def test_durees_invalides(self):
        for value in ("4", "241", "0", "-5", "abc", "", "30.5"):
            with self.subTest(value=value):
                response = self.post_duration(value)
                self.assertEqual(response.status_code, 200)
                self.assertIn("default_duration", response.context["duration_form"].errors)
                self.assertContains(response, 'id="error-summary"')
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.default_duration, 30)
        self.assertEqual(self.events("availability_duration_changed").count(), 0)

    def test_limites_acceptees(self):
        self.assertEqual(self.post_duration("5").status_code, 302)
        self.assertEqual(self.post_duration("240").status_code, 302)

    def test_la_duree_ne_modifie_pas_les_autres_champs_de_la_fiche(self):
        Teacher = type(self.teacher)
        Teacher.objects.filter(pk=self.teacher.pk).update(display_name="Alice Martin-Durand")
        self.post_duration("45")  # self.teacher est périmé : seul le champ durée doit être écrit
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.display_name, "Alice Martin-Durand")

    def test_la_duree_d_un_collegue_n_est_pas_touchee(self):
        self.post_duration("45")
        self.other.refresh_from_db()
        self.assertEqual(self.other.default_duration, 30)
