"""Ouverture ponctuelle et découpage de la journée : l'agent est accompagné, rien de décalé n'est enregistré.

Demande du propriétaire (30 novembre 2026) : « on ne doit pas pouvoir avoir d'horaire décalé […] car un professeur
ne peut pas être à deux endroits à la fois ». Une ouverture qui chevauche ou touche, ce jour-là, les horaires
habituels ou une autre ouverture suit leur découpage (core.services.availability). Si ses heures n'y tombent pas, le
formulaire revient avec des heures alignées et une phrase simple ; un second envoi les enregistre ; des heures
décalées renvoyées telles quelles sont refusées. Changer un horaire habituel ou la durée avertit des ouvertures qui ne
tombent plus sur le découpage. Heure figée, données fictives.
"""

import datetime as dt
import re
from unittest import mock

from django.urls import reverse

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    inspect,
    main_url,
    messages_with_level,
    paris,
    url,
)
from core import timeutils
from core.models import AvailabilityException, WeeklyAvailability
from core.services import availability

TUESDAY = dt.date(2026, 12, 8)  # self.teacher : le mardi de 14:00 à 17:00, rendez-vous de 30 minutes
NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))

SHIFTED_MESSAGE = (
    "Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 14:00. "
    "Nous proposons 14:30 – 15:00 : vérifiez puis enregistrez."
)


def opening_data(day=TUESDAY, start="14:00", end="15:00", **extra):
    return {"date": day.isoformat(), "start_time": start, "end_time": end, "reason": "", **extra}


def field_value(response, name):
    """Valeur affichée dans le champ `name` du formulaire renvoyé."""
    match = re.search(rf'<input[^>]*name="{name}"[^>]*>', response.content.decode())
    value = re.search(r'value="([^"]*)"', match.group(0)) if match else None
    return value.group(1) if value else None


def field_tag(response, name):
    return re.search(rf'<input[^>]*name="{name}"[^>]*>', response.content.decode()).group(0)


class GridTestCase(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def openings(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.OPEN).order_by("starts_at")

    def add(self, **data):
        return self.client.post(url("open_add", self.teacher.pk), opening_data(**data))

    def make_opening_at(self, day, start, end, **extra):
        return AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(day, *start), ends_at=paris(day, *end), **extra
        )


class OpeningAddGridTests(GridTestCase):
    def test_ouverture_alignee_enregistree_sans_question(self):
        response = self.add(start="14:00", end="15:00", priority="on", priority_reason="élèves", replacement="aucun")
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.assertEqual(self.openings().get().starts_at, paris(TUESDAY, 14, 0))

    def test_ouverture_qui_prolonge_les_horaires_sur_le_decoupage(self):
        response = self.add(start="17:00", end="18:30")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.openings().count(), 1)

    def test_ouverture_un_jour_sans_horaire_jamais_retenue(self):
        response = self.add(day=TUESDAY + dt.timedelta(days=1), start="10:10", end="11:25")
        self.assertEqual(response.status_code, 302)

    def test_ouverture_decalee_revient_avec_des_heures_proposees(self):
        response = self.add(start="14:15", end="15:15")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.openings().exists())
        self.assertText(response, SHIFTED_MESSAGE)
        # Les heures proposées sont déjà dans les champs : l'agent les relit, puis enregistre.
        self.assertEqual(field_value(response, "start_time"), "14:30")
        self.assertEqual(field_value(response, "end_time"), "15:00")
        # Accessibilité : résumé d'erreur qui prend le focus, lien vers le champ, message relié au champ.
        html = response.content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn("data-focus-on-load", html)
        self.assertIn('href="#id_start_time"', html)
        tag = field_tag(response, "start_time")
        self.assertIn('aria-invalid="true"', tag)
        self.assertIn("erreur-start_time", tag)
        self.assertIn('id="erreur-start_time"', html)

    def test_second_envoi_avec_les_heures_proposees_enregistre(self):
        first = self.add(start="14:15", end="15:15", reason="Examens")
        response = self.add(
            start=field_value(first, "start_time"), end=field_value(first, "end_time"), reason="Examens"
        )
        self.assertEqual(response.status_code, 302)
        item = self.openings().get()
        self.assertEqual((item.starts_at, item.ends_at), (paris(TUESDAY, 14, 30), paris(TUESDAY, 15, 0)))
        slots = availability.free_slots(self.teacher, TUESDAY)
        self.assertEqual([slot.start_label for slot in slots][:3], ["14:00", "14:30", "15:00"])

    def test_heures_decalees_renvoyees_telles_quelles_refusees(self):
        for _attempt in range(2):
            response = self.add(start="14:15", end="15:15")
            self.assertEqual(response.status_code, 200)
            self.assertText(response, SHIFTED_MESSAGE)
        self.assertFalse(self.openings().exists())

    def test_seule_la_fin_est_ajustee(self):
        response = self.add(start="16:00", end="17:40")
        self.assertText(
            response,
            "Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 14:00. "
            "Nous proposons 16:00 – 17:30 : vérifiez puis enregistrez.",
        )
        self.assertIn('aria-invalid="true"', field_tag(response, "end_time"))
        self.assertNotIn("aria-invalid", field_tag(response, "start_time"))
        self.assertEqual(field_value(response, "start_time"), "16:00")
        self.assertEqual(field_value(response, "end_time"), "17:30")

    def test_ouverture_qui_commence_avant_les_horaires(self):
        response = self.add(start="13:15", end="14:45")
        self.assertText(response, "Nous proposons 13:30 – 14:30 : vérifiez puis enregistrez.")

    def test_autre_ouverture_decalee_le_meme_jour(self):
        wednesday = TUESDAY + dt.timedelta(days=1)
        self.make_opening_at(wednesday, (10, 0), (11, 0))
        response = self.add(day=wednesday, start="10:45", end="12:00")
        self.assertText(
            response,
            "Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 10:00. "
            "Nous proposons 11:00 – 12:00 : vérifiez puis enregistrez.",
        )

    def test_depuis_l_agenda(self):
        agenda = reverse("staff:agenda") + "?semaine=2026-12-07"
        data = opening_data(start="14:15", end="15:15", next=agenda, priority="on", priority_reason="élèves",
                            replacement="aucun")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertEqual(response.status_code, 200)
        self.assertText(response, "Retour à l'agenda")
        self.assertIn(("next", agenda), inspect(response).hidden)
        data.update(start_time="14:30", end_time="15:00")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertRedirects(response, agenda, fetch_redirect_response=False)
        self.assertTrue(self.openings().get().priority)

    def test_aucun_texte_interne_dans_le_message(self):
        response = self.add(start="14:15", end="15:15")
        shown = " ".join(message for messages in response.context["form"].errors.values() for message in messages)
        self.assertIn("Nous proposons", shown)
        for forbidden in (r"\bAR-", r"\bEF-", r"\bENF-", "§", r"\baudit", r"\barbitrage", r"\bregistre", r"0\.7", "rc1"):
            self.assertIsNone(re.search(forbidden, shown), forbidden)


class OpeningSeriesGridTests(GridTestCase):
    def test_chaque_date_de_la_repetition_est_verifiee(self):
        # À partir du 15 décembre, l'horaire du mardi commence à 14:15 : 17:00 n'est plus sur son découpage.
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(valid_until=dt.date(2026, 12, 14))
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14, 15), end_time=dt.time(17, 0),
            valid_from=dt.date(2026, 12, 15),
        )
        response = self.add(start="17:00", end="18:00", repeat="on", until="2026-12-22")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.openings().exists())
        self.assertText(
            response,
            "Le mardi 15 décembre 2026, les rendez-vous sont découpés toutes les 30 minutes à partir de 14:15. "
            "Nous proposons 17:15 – 17:45 pour toutes les dates : vérifiez puis enregistrez.",
        )
        response = self.add(start="17:15", end="17:45", repeat="on", until="2026-12-22")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.openings().count(), 3)

    def test_aucune_heure_ne_convient_a_toutes_les_dates(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(valid_until=dt.date(2026, 12, 14))
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14, 15), end_time=dt.time(17, 0),
            valid_from=dt.date(2026, 12, 15),
        )
        response = self.add(start="14:15", end="15:15", repeat="on", until="2026-12-22")
        self.assertEqual(response.status_code, 200)
        self.assertText(
            response,
            "Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 14:00. Ce découpage n'est "
            "pas le même toutes les semaines : répétez ces créneaux sur moins de semaines, ou ajoutez les autres "
            "dates une par une.",
        )
        self.assertFalse(self.openings().exists())

    def test_modification_de_toute_la_serie(self):
        response = self.add(start="17:00", end="18:00", repeat="on", until="2026-12-22")
        self.assertEqual(response.status_code, 302)
        second = self.openings()[1]
        edit = opening_data(day=TUESDAY + dt.timedelta(days=7), start="15:45", end="17:30", scope="series")
        response = self.client.post(url("open_edit", second.pk), edit)
        self.assertEqual(response.status_code, 200)
        self.assertText(response, "Nous proposons 16:00 – 17:30 pour toutes les dates : vérifiez puis enregistrez.")
        self.assertEqual([timeutils.format_time(item.starts_at) for item in self.openings()], ["17:00"] * 3)
        edit.update(start_time="16:00")
        self.assertEqual(self.client.post(url("open_edit", second.pk), edit).status_code, 302)
        self.assertEqual([timeutils.format_time(item.starts_at) for item in self.openings()], ["16:00"] * 3)


    def test_modification_de_toute_la_serie_sans_heure_commune(self):
        self.assertEqual(self.add(start="17:00", end="18:00", repeat="on", until="2026-12-22").status_code, 302)
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(valid_until=dt.date(2026, 12, 14))
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14, 15), end_time=dt.time(17, 0),
            valid_from=dt.date(2026, 12, 15),
        )
        first = self.openings()[0]
        edit = opening_data(start="15:45", end="17:30", scope="series")
        response = self.client.post(url("open_edit", first.pk), edit)
        self.assertEqual(response.status_code, 200)
        self.assertText(
            response,
            "Ce découpage n'est pas le même toutes les semaines : modifiez ces dates une par une, avec « Seulement "
            "cette date ».",
        )
        self.assertEqual([timeutils.format_time(item.starts_at) for item in self.openings()], ["17:00"] * 3)


class OpeningEditGridTests(GridTestCase):
    def test_modification_vers_des_heures_decalees(self):
        item = self.make_opening_at(TUESDAY, (14, 0), (15, 0))
        response = self.client.post(url("open_edit", item.pk), opening_data(start="14:15", end="15:15"))
        self.assertEqual(response.status_code, 200)
        self.assertText(response, SHIFTED_MESSAGE)
        item.refresh_from_db()
        self.assertEqual(item.starts_at, paris(TUESDAY, 14, 0))

    def test_ouverture_deja_decalee_ne_s_enregistre_pas_telle_quelle(self):
        item = self.make_opening_at(TUESDAY, (14, 15), (15, 15))
        page = self.client.get(url("open_edit", item.pk))
        self.assertEqual(field_value(page, "start_time"), "14:15")
        response = self.client.post(url("open_edit", item.pk), opening_data(start="14:15", end="15:15", reason="x"))
        self.assertText(response, SHIFTED_MESSAGE)
        response = self.client.post(url("open_edit", item.pk), opening_data(start="14:30", end="15:00", reason="x"))
        self.assertEqual(response.status_code, 302)

    def test_l_ouverture_modifiee_ne_compte_pas_pour_elle_meme(self):
        wednesday = TUESDAY + dt.timedelta(days=1)
        item = self.make_opening_at(wednesday, (10, 0), (11, 0))
        response = self.client.post(url("open_edit", item.pk), opening_data(day=wednesday, start="10:15", end="11:15"))
        self.assertEqual(response.status_code, 302)


class ScheduleChangeWarningTests(GridTestCase):
    def test_liste_des_ouvertures_signale_une_ouverture_decalee(self):
        self.make_opening_at(TUESDAY, (14, 15), (15, 15))
        response = self.client.get(main_url(self.teacher))
        self.assertText(
            response,
            "Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 14:00. Modifiez ces "
            "créneaux pour qu'ils commencent et finissent sur ce découpage : nous proposons 14:30 – 15:00.",
        )

    def test_horaire_habituel_modifie(self):
        self.make_opening_at(TUESDAY, (17, 0), (18, 0))
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        data = {"weekday": "1", "start_time": "14:15", "end_time": "17:00", "valid_from": "", "valid_until": ""}
        response = self.client.post(url("weekly_edit", rule.pk), data)
        self.assertEqual(response.status_code, 302)
        self.assertIn(
            "Attention : les créneaux ponctuels du mardi 8 décembre 2026, de 17:00 à 18:00, ne tombent plus sur le "
            "découpage des rendez-vous de ce jour-là. Ils sont signalés dans la liste ci-dessous, avec des heures "
            "proposées : modifiez-les.",
            messages_with_level(response, "warning"),
        )
        page = self.client.get(main_url(self.teacher))
        self.assertText(page, "à partir de 14:15. Modifiez ces créneaux")
        self.assertText(page, "nous proposons 17:15 – 17:45.")

    def test_rien_si_l_ouverture_etait_deja_decalee_ou_reste_alignee(self):
        self.make_opening_at(TUESDAY, (17, 0), (18, 0))
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        data = {"weekday": "1", "start_time": "13:00", "end_time": "17:00", "valid_from": "", "valid_until": ""}
        response = self.client.post(url("weekly_edit", rule.pk), data)
        self.assertEqual(messages_with_level(response, "warning"), [])

    def test_horaire_habituel_ajoute_ou_supprime(self):
        wednesday = TUESDAY + dt.timedelta(days=1)
        self.make_opening_at(wednesday, (10, 15), (11, 15))
        self.make_opening_at(wednesday + dt.timedelta(days=7), (10, 15), (11, 15))
        data = {"weekday": "2", "start_time": "09:00", "end_time": "10:30", "valid_from": "", "valid_until": ""}
        response = self.client.post(url("weekly_add", self.teacher.pk), data)
        self.assertIn(
            "Attention : 2 dates de créneaux ponctuels ne tombent plus sur le découpage des rendez-vous de leur "
            "journée (mercredi 9 décembre 2026, de 10:15 à 11:15 ; mercredi 16 décembre 2026, de 10:15 à 11:15). "
            "Elles sont signalées dans la liste ci-dessous, avec des heures proposées : modifiez-les.",
            messages_with_level(response, "warning"),
        )
        self.client.get(main_url(self.teacher))  # messages affichés (et donc consommés)
        rule = WeeklyAvailability.objects.get(teacher=self.teacher, weekday=2)
        response = self.client.post(url("weekly_delete", rule.pk))
        self.assertEqual(messages_with_level(response, "warning"), [])

    def test_duree_modifiee(self):
        self.make_opening_at(TUESDAY, (17, 0), (18, 0))
        response = self.client.post(url("duration", self.teacher.pk), {"default_duration": "45"})
        self.assertEqual(response.status_code, 302)
        warnings = " ".join(messages_with_level(response, "warning"))
        self.assertIn(
            "les créneaux ponctuels du mardi 8 décembre 2026, de 17:00 à 18:00, ne tombent plus sur le découpage",
            warnings,
        )
