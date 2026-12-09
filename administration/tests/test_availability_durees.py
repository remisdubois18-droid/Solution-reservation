"""Page « Disponibilités » : durées différentes selon les heures, sections et page « Pour quel professeur ? ».

Demande du propriétaire : rendez-vous de 30 minutes en général, mais le mardi de 9:00 à 12:00 des créneaux de 15 minutes
et de 14:00 à 16:00 des créneaux d'une heure. Chaque horaire habituel et chaque créneau ponctuel ou prioritaire a sa
« Durée d'un rendez-vous » (durée habituelle du professeur, ou une autre) ; deux durées différentes ne s'enregistrent
jamais sur les mêmes heures d'un même jour : le formulaire propose la durée déjà en place. Heure figée, données fictives.
"""

import datetime as dt
import re
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from administration.tests.test_availability_decoupage import field_value
from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    Role,
    flash_text,
    inspect,
    main_url,
    messages_with_level,
    page_text,
    paris,
    url,
)
from core import timeutils
from core.models import AvailabilityException, WeeklyAvailability
from core.services import availability
from core.tests.factories import make_teacher, make_user

TUESDAY = dt.date(2026, 12, 8)  # self.teacher : le mardi de 14:00 à 17:00, rendez-vous de 30 minutes
NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))


def weekly_data(**extra):
    return {"weekday": "1", "start_time": "09:00", "end_time": "12:00", "valid_from": "", "valid_until": "", **extra}


def opening_data(day=TUESDAY, start="17:00", end="18:00", **extra):
    return {"date": day.isoformat(), "start_time": start, "end_time": end, "reason": "", **extra}


def checked_choice(response):
    """Valeur cochée de « Durée d'un rendez-vous » dans le formulaire renvoyé."""
    for tag in re.findall(r'<input[^>]*name="duration_choice"[^>]*>', response.content.decode()):
        if " checked" in tag:
            return re.search(r'value="([^"]*)"', tag).group(1)
    return None


def link_texts(response):
    """Textes des liens de la page (balises retirées, espaces réduites)."""
    links = re.findall(r"<a [^>]*>(.*?)</a>", response.content.decode(), flags=re.S)
    return [" ".join(re.sub(r"<[^>]+>", " ", link).split()) for link in links]


class DurationsTestCase(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tuesday_slots(self):
        options = {"now": NOW, "enforce_horizon": False}
        return [
            f"{slot.start_label}/{slot.duration}" for slot in availability.free_slots(self.teacher, TUESDAY, **options)
        ]


class WeeklyDurationTests(DurationsTestCase):
    def test_horaires_habituels_avec_leur_propre_duree(self):
        response = self.client.post(
            url("weekly_add", self.teacher.pk), weekly_data(duration_choice="autre", duration="15")
        )
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        rule = WeeklyAvailability.objects.get(teacher=self.teacher, start_time=dt.time(9, 0))
        self.assertEqual(rule.duration, 15)
        self.assertIn("rendez-vous de 15 minutes", flash_text(response))
        self.assertEqual(self.events("availability_weekly_added").get().detail["after"]["duration"], 15)
        self.assertEqual(self.tuesday_slots()[:2], ["09:00/15", "09:15/15"])
        self.assertEqual(self.tuesday_slots()[12], "14:00/30")

    def test_autre_duree_sans_nombre_de_minutes(self):
        response = self.client.post(url("weekly_add", self.teacher.pk), weekly_data(duration_choice="autre"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("Indiquez la durée d'un rendez-vous", " ".join(response.context["form"].errors["duration"]))
        self.assertFalse(WeeklyAvailability.objects.filter(start_time=dt.time(9, 0)).exists())

    def test_duree_hors_bornes(self):
        for value in ("4", "241", "abc"):
            with self.subTest(value=value):
                response = self.client.post(
                    url("weekly_add", self.teacher.pk), weekly_data(duration_choice="autre", duration=value)
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("duration", response.context["form"].errors)

    def test_duree_habituelle_le_nombre_est_ignore(self):
        response = self.client.post(
            url("weekly_add", self.teacher.pk), weekly_data(duration_choice="habituelle", duration="abc")
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(WeeklyAvailability.objects.get(teacher=self.teacher, start_time=dt.time(9, 0)).duration)

    def test_formulaire_de_modification_prerempli(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        rule.duration = 60
        rule.save()
        response = self.client.get(url("weekly_edit", rule.pk))
        self.assertEqual(checked_choice(response), "autre")
        self.assertEqual(field_value(response, "duration"), "60")
        self.assertIn("Durée habituelle du professeur (30 minutes)", page_text(response))

    def test_le_formulaire_propose_le_choix_de_la_duree(self):
        response = self.client.get(url("weekly_add", self.teacher.pk))
        self.assertEqual(checked_choice(response), "habituelle")
        text = page_text(response)
        self.assertIn("Durée d'un rendez-vous", text)
        self.assertIn("Autre durée", text)
        tag = re.search(r'<input[^>]*name="duration"[^>]*>', response.content.decode()).group(0)
        self.assertNotIn("required", tag)

    def test_autre_duree_et_ses_minutes_sur_une_meme_ligne(self):
        """« Autre durée : [__] minutes » : le champ des minutes est dans le groupe « Durée d'un rendez-vous », sur la
        ligne de « Autre durée », avec le mot « minutes » après lui ; son nom complet reste lu par les lecteurs
        d'écran. Avant : un second champ « Autre durée (minutes) » sous le cadre, loin du choix."""
        for address in (url("weekly_add", self.teacher.pk), url("open_add", self.teacher.pk)):
            with self.subTest(address=address):
                html = self.client.get(address).content.decode()
                group = re.search(r'<fieldset class="field choice-group" id="id_duration_choice".*?</fieldset>', html, re.S)
                self.assertIsNotNone(group)
                group = group.group(0)
                self.assertIn("<legend>Durée d&#x27;un rendez-vous</legend>", group)
                row = re.search(r'<div class="checkbox-row duration-other">.*?</div>', group, re.S).group(0)
                self.assertIn('value="autre"', row)
                self.assertIn('name="duration"', row)
                self.assertIn('<label class="sr-only" for="id_duration">Autre durée (minutes)</label>', row)
                self.assertRegex(row, r'name="duration"[^>]*>\s*<span aria-hidden="true">minutes</span>')
                self.assertIn('id="aide-duration"', group)  # aide du champ des minutes, reliée par aria-describedby
                self.assertEqual(html.count('name="duration"'), 1)

    def test_erreur_sur_les_minutes_dans_le_groupe(self):
        response = self.client.post(
            url("weekly_add", self.teacher.pk), weekly_data(duration_choice="autre", duration="")
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        group = re.search(r'<fieldset class="field choice-group" id="id_duration_choice".*?</fieldset>', html, re.S)
        self.assertIn('<ul class="errorlist" id="erreur-duration">', group.group(0))
        tag = re.search(r'<input[^>]*name="duration"[^>]*>', html).group(0)
        self.assertIn('aria-invalid="true"', tag)
        self.assertIn('aria-describedby="aide-duration erreur-duration"', tag)
        self.assertIn('href="#id_duration"', html)  # le résumé mène au champ des minutes


class OpeningDurationTests(DurationsTestCase):
    def setUp(self):
        super().setUp()
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(duration=60)  # mardi 14:00-17:00 en 1 heure

    def openings(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.OPEN)

    def test_autre_duree_sur_les_memes_heures_refusee_et_duree_proposee(self):
        data = opening_data(start="16:00", end="18:00", duration_choice="autre", duration="15")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.openings().exists())
        self.assertText(
            response,
            "Ce jour-là, les rendez-vous de 14:00 à 17:00 durent 1 heure. Nous proposons des rendez-vous d'une heure : "
            "vérifiez puis enregistrez.",
        )
        self.assertEqual(checked_choice(response), "autre")
        self.assertEqual(field_value(response, "duration"), "60")
        self.assertIn('href="#id_duration_choice"', response.content.decode())
        # Second envoi, avec la durée proposée : enregistré (16:00-18:00 prolonge le bloc d'une heure).
        response = self.client.post(url("open_add", self.teacher.pk), dict(data, duration="60"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.openings().get().duration, 60)
        self.assertEqual(self.tuesday_slots(), ["14:00/60", "15:00/60", "16:00/60", "17:00/60"])

    def test_duree_proposee_egale_a_la_duree_habituelle(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(duration=None)
        data = opening_data(start="16:00", end="18:00", duration_choice="autre", duration="15")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertText(response, "Nous proposons des rendez-vous de 30 minutes")
        self.assertEqual(checked_choice(response), "habituelle")

    def test_autre_duree_qui_touche_seulement_acceptee(self):
        data = opening_data(start="17:00", end="18:00", duration_choice="autre", duration="15")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertEqual(response.status_code, 302)
        self.assertIn("rendez-vous de 15 minutes", flash_text(response))
        self.assertEqual(self.tuesday_slots()[-4:], ["17:00/15", "17:15/15", "17:30/15", "17:45/15"])

    def test_creneaux_prioritaires_d_une_autre_duree(self):
        data = opening_data(
            start="17:00", end="18:00", duration_choice="autre", duration="20", priority="on",
            priority_reason="élèves qui préparent un examen", replacement="aucun",
        )
        self.assertEqual(self.client.post(url("open_add", self.teacher.pk), data).status_code, 302)
        item = self.openings().get()
        self.assertEqual((item.priority, item.duration), (True, 20))
        page = self.client.get(main_url(self.teacher))
        html = page.content.decode().replace("\u00a0", " ")
        section = html.split('id="creneaux-prioritaires"')[1].split('id="fermetures"')[0]
        self.assertIn("Rendez-vous de 20 minutes", section)
        self.assertNotIn("Rendez-vous de 20 minutes", html.split('id="creneaux-ponctuels"')[1].split(
            'id="creneaux-prioritaires"')[0])

    def test_repetition_chaque_semaine_verifiee_a_chaque_date(self):
        data = opening_data(
            start="17:00", end="18:00", duration_choice="autre", duration="15", repeat="on", until="2026-12-22"
        )
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(end_time=dt.time(18, 0))
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertEqual(response.status_code, 200)
        self.assertText(response, "Nous proposons des rendez-vous d'une heure")
        self.assertFalse(self.openings().exists())

    def test_modification_garde_et_change_la_duree(self):
        item = AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(TUESDAY, 17), ends_at=paris(TUESDAY, 18),
            duration=15,
        )
        page = self.client.get(url("open_edit", item.pk))
        self.assertEqual(checked_choice(page), "autre")
        self.assertEqual(field_value(page, "duration"), "15")
        response = self.client.post(url("open_edit", item.pk), opening_data(duration_choice="habituelle"))
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertIsNone(item.duration)
        event = self.events("availability_open_updated").get()
        self.assertEqual((event.detail["before"]["duration"], event.detail["after"]["duration"]), (15, None))


class PrefilledDurationTests(DurationsTestCase):
    """Depuis une heure de l'agenda, le formulaire des créneaux arrive avec la durée des rendez-vous à cette heure-là
    (paramètre « duree », en minutes) ; une valeur illisible ou hors bornes est ignorée."""

    def page(self, **query):
        base = {"jour": TUESDAY.isoformat(), "debut": "14:00", "fin": "15:00", **query}
        return self.client.get(url("open_add", self.teacher.pk), base)

    def test_autre_duree(self):
        response = self.page(prioritaire="1", duree="60")
        self.assertEqual((checked_choice(response), field_value(response, "duration")), ("autre", "60"))

    def test_duree_habituelle(self):
        response = self.page(duree="30")
        self.assertEqual(checked_choice(response), "habituelle")

    def test_valeurs_ignorees(self):
        for value in ("4", "241", "abc", "-15", "1e2", ""):
            with self.subTest(value=value):
                response = self.page(duree=value)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(checked_choice(response), "habituelle")


class SeveralDurationsInPlaceTests(DurationsTestCase):
    """Heures saisies qui couvrent deux durées déjà en place (exemple du propriétaire : le mardi de 9:00 à 12:00 en
    15 minutes, de 14:00 à 16:00 en 1 heure). Aucune durée ne convient : le formulaire demande d'autres heures et ne
    propose jamais une durée qui serait refusée à l'envoi suivant (avant : 1 heure, puis 15 minutes, sans fin)."""

    MESSAGE = (
        "Ce jour-là, les rendez-vous de 09:00 à 12:00 durent 15 minutes et ceux de 14:00 à 16:00 durent 1 heure. "
        "Choisissez des heures qui ne couvrent qu'une seule de ces durées, ou qui ne les chevauchent pas."
    )

    def setUp(self):
        super().setUp()
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(end_time=dt.time(16, 0), duration=60)
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(9, 0), end_time=dt.time(12, 0), duration=15
        )

    def openings(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.OPEN)

    def test_aucune_duree_proposee_quelle_que_soit_la_duree_saisie(self):
        for minutes in ("15", "60", "15"):
            with self.subTest(minutes=minutes):
                data = opening_data(start="11:00", end="15:00", duration_choice="autre", duration=minutes)
                response = self.client.post(url("open_add", self.teacher.pk), data)
                self.assertEqual(response.status_code, 200)
                self.assertText(response, self.MESSAGE)
                self.assertNoText(response, "Nous proposons")
                # La saisie de l'agent est gardée telle quelle.
                self.assertEqual((checked_choice(response), field_value(response, "duration")), ("autre", minutes))
        self.assertFalse(self.openings().exists())

    def test_duree_habituelle_saisie(self):
        data = opening_data(start="11:00", end="15:00", duration_choice="habituelle")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertText(response, self.MESSAGE)
        self.assertEqual(checked_choice(response), "habituelle")
        self.assertFalse(self.openings().exists())

    def test_repetition_chaque_semaine(self):
        for minutes in ("15", "60"):
            with self.subTest(minutes=minutes):
                data = opening_data(
                    start="11:00", end="15:00", duration_choice="autre", duration=minutes, repeat="on",
                    until="2027-01-12",
                )
                response = self.client.post(url("open_add", self.teacher.pk), data)
                self.assertEqual(response.status_code, 200)
                self.assertText(response, self.MESSAGE)
                self.assertNoText(response, "Nous proposons")
                self.assertEqual(field_value(response, "duration"), minutes)
        self.assertFalse(self.openings().exists())

    def test_heures_qui_ne_couvrent_qu_une_duree_acceptees(self):
        data = opening_data(start="11:00", end="12:00", duration_choice="autre", duration="15")
        self.assertEqual(self.client.post(url("open_add", self.teacher.pk), data).status_code, 302)
        self.assertEqual(self.openings().get().duration, 15)

    def test_blocs_qui_se_touchent(self):
        # 9:00-12:00 en 15 minutes, 12:00-13:00 en 1 heure ; créneaux ponctuels de 11:00 à 13:00.
        WeeklyAvailability.objects.filter(teacher=self.teacher, duration=60).update(
            start_time=dt.time(12, 0), end_time=dt.time(13, 0)
        )
        for minutes in ("15", "60"):
            with self.subTest(minutes=minutes):
                data = opening_data(start="11:00", end="13:00", duration_choice="autre", duration=minutes)
                response = self.client.post(url("open_add", self.teacher.pk), data)
                self.assertText(
                    response,
                    "Ce jour-là, les rendez-vous de 09:00 à 12:00 durent 15 minutes et ceux de 12:00 à 13:00 durent "
                    "1 heure. Choisissez des heures",
                )
                self.assertEqual(field_value(response, "duration"), minutes)
        self.assertFalse(self.openings().exists())


class PartOfASeriesTests(DurationsTestCase):
    """Créneaux répétés chaque semaine dont une partie seulement des dates chevauche des heures d'une autre durée : la
    durée n'est pas réécrite (elle s'appliquerait sans le dire aux autres dates) ; le message nomme les dates
    concernées et donne les deux issues."""

    def setUp(self):
        super().setUp()
        # Le mardi de 14:00 à 16:00 en 1 heure, jusqu'au 15 décembre seulement.
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(
            end_time=dt.time(16, 0), duration=60, valid_until=dt.date(2026, 12, 15)
        )

    def openings(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.OPEN)

    def test_dates_concernees_nommees_duree_gardee(self):
        data = opening_data(start="14:00", end="16:00", duration_choice="habituelle", repeat="on", until="2027-01-12")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertEqual(response.status_code, 200)
        self.assertText(
            response,
            "Ce jour-là, les rendez-vous de 14:00 à 16:00 durent 1 heure. Cela ne concerne que 2 dates sur 6 : le "
            "mardi 8 décembre 2026 et le mardi 15 décembre 2026. Répétez ces créneaux sur moins de semaines, ou "
            "choisissez des rendez-vous d'une heure pour toutes les dates.",
        )
        self.assertNoText(response, "Nous proposons")
        self.assertEqual(checked_choice(response), "habituelle")
        self.assertFalse(self.openings().exists())
        # L'agent choisit la durée en place pour toute la série : enregistré, les six dates en 1 heure.
        response = self.client.post(url("open_add", self.teacher.pk), dict(data, duration_choice="autre", duration="60"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(self.openings().values_list("duration", flat=True)), [60] * 6)

    def test_toutes_les_dates_concernees_duree_proposee(self):
        data = opening_data(start="14:00", end="16:00", repeat="on", until="2026-12-15")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertText(response, "Nous proposons des rendez-vous d'une heure : vérifiez puis enregistrez.")
        self.assertEqual((checked_choice(response), field_value(response, "duration")), ("autre", "60"))

    def test_plus_de_trois_dates_concernees(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(valid_until=dt.date(2027, 1, 5))
        data = opening_data(start="14:00", end="16:00", repeat="on", until="2027-01-19")
        response = self.client.post(url("open_add", self.teacher.pk), data)
        self.assertText(
            response,
            "Cela ne concerne que 5 dates sur 7 : le mardi 8 décembre 2026, le mardi 15 décembre 2026, le mardi "
            "22 décembre 2026 et 2 autres.",
        )


class WeeklyOverOpeningTests(DurationsTestCase):
    """Horaires habituels ajoutés sur des créneaux prioritaires déjà enregistrés d'une autre durée : enregistrés et
    signalés. Ce qui est montré est juste : le message nomme des « créneaux prioritaires », la ligne de la page dit ce
    que voient vraiment les familles (à début égal, les horaires habituels l'emportent) et donne les deux issues."""

    def setUp(self):
        super().setUp()
        WeeklyAvailability.objects.filter(teacher=self.teacher).delete()
        self.exam = AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(TUESDAY, 14), ends_at=paris(TUESDAY, 16),
            duration=60, priority=True, priority_reason="élèves qui préparent un examen",
        )

    def priority_section(self, response):
        html = response.content.decode()
        return html.split('id="creneaux-prioritaires"')[1].split('id="fermetures"')[0]

    def test_message_apres_l_ajout_des_horaires_habituels(self):
        data = weekly_data(start_time="14:00", end_time="17:00", duration_choice="habituelle")
        # Les créneaux prioritaires d'une heure passeraient à 30 minutes : rien n'est enregistré au premier envoi, le
        # formulaire prévient (test_availability_avertir_durees) ; « Enregistrer quand même » enregistre.
        response = self.client.post(url("weekly_add", self.teacher.pk), data)
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "mardi 8 décembre 2026, de 14:00 à 16:00 : rendez-vous de 30 minutes au lieu d'une heure.",
            page_text(response),
        )
        key = re.search(r'<button[^>]*name="confirmer" value="([^"]+)"', response.content.decode()).group(1)
        response = self.client.post(url("weekly_add", self.teacher.pk), {**data, "confirmer": key})
        self.assertEqual(response.status_code, 302)
        warnings = " ".join(messages_with_level(response, "warning"))
        self.assertIn(
            "Attention : les créneaux prioritaires du mardi 8 décembre 2026, de 14:00 à 16:00, chevauchent maintenant "
            "des heures d'une autre durée.",
            warnings,
        )
        self.assertNotIn("créneaux ponctuels", warnings)

    def test_la_ligne_dit_ce_que_voient_les_familles_et_quoi_faire(self):
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14, 0), end_time=dt.time(17, 0)
        )
        # Ce que voient vraiment les familles : des rendez-vous de 30 minutes (les horaires habituels l'emportent).
        self.assertEqual(self.tuesday_slots()[:2], ["14:00/30", "14:30/30"])
        response = self.client.get(main_url(self.teacher))
        section = self.priority_section(response)
        text = " ".join(re.sub(r"<[^>]+>", " ", section).replace(" ", " ").replace("&#x27;", "'").split())
        self.assertIn(
            "Ce jour-là, les rendez-vous de 14:00 à 17:00 durent 30 minutes. Ces créneaux-ci durent 1 heure sur les "
            "mêmes heures. Sur ces heures, les familles voient des rendez-vous de 30 minutes. Modifiez ces créneaux "
            "pour qu'ils durent 30 minutes, ou pour qu'ils ne chevauchent plus ces heures. Pour proposer des "
            "rendez-vous d'une heure sur ces heures, modifiez plutôt les horaires habituels du mardi pour qu'ils ne "
            "les chevauchent plus. Horaires habituels du mardi",
            text,
        )
        self.assertNotIn("commencent les premiers", text)
        self.assertIn('<a href="#horaires-mardi">Horaires habituels du mardi</a>', section)
        self.assertIn('id="horaires-mardi"', response.content.decode())

    def test_des_creneaux_qui_commencent_avant_l_emportent(self):
        AvailabilityException.objects.filter(pk=self.exam.pk).update(
            starts_at=paris(TUESDAY, 13), ends_at=paris(TUESDAY, 15), duration=15
        )
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14, 0), end_time=dt.time(17, 0)
        )
        self.assertEqual(
            self.tuesday_slots(),
            [f"{hour}/15" for hour in ("13:00", "13:15", "13:30", "13:45", "14:00", "14:15", "14:30", "14:45")]
            + ["15:00/30", "15:30/30", "16:00/30", "16:30/30"],
        )
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn(
            "Sur ces heures, les familles voient ces créneaux-ci (rendez-vous de 15 minutes) : les autres heures n'y "
            "sont pas proposées.",
            text,
        )
        self.assertIn("Pour garder des rendez-vous de 15 minutes sur ces heures, modifiez plutôt les horaires", text)

    def test_creneaux_ponctuels_entre_eux_pas_de_lien_vers_les_horaires(self):
        AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(TUESDAY, 15), ends_at=paris(TUESDAY, 17),
            duration=30,
        )
        response = self.client.get(main_url(self.teacher))
        self.assertNotIn('href="#horaires-mardi"', response.content.decode())
        self.assertNotIn("modifiez plutôt les horaires habituels", page_text(response))


class PageTests(DurationsTestCase):
    def test_rangee_de_boutons_et_sections(self):
        response = self.client.get(main_url(self.teacher))
        labels = link_texts(response)
        for label in (
            "Ajouter des horaires habituels", "Ajouter des créneaux ponctuels", "Ajouter des créneaux prioritaires",
            "Fermer une période",
        ):
            self.assertIn(label, labels)
        self.assertContains(response, url("open_add", self.teacher.pk) + "?prioritaire=1")
        text = page_text(response)
        self.assertIn("Durée d'un rendez-vous 30 minutes", text)
        self.assertIn("Changer la durée d'un rendez-vous", text)
        self.assertIn("Rendez-vous de 30 minutes (durée habituelle)", text)
        self.assertNotIn("Planning", text)

    def test_le_formulaire_de_la_duree_s_ouvre_avec_changer(self):
        closed = self.client.get(main_url(self.teacher)).content.decode()
        self.assertIn('<details class="duration-change">', closed)
        opened = self.client.get(main_url(self.teacher) + "&changer=duree").content.decode()
        self.assertIn('<details class="duration-change" open>', opened)

    def test_choix_du_professeur_masque_avec_un_seul_agenda(self):
        professor = self.client_for(self.professor())
        response = professor.get(main_url(self.teacher))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="prof"')
        self.assertContains(self.client.get(main_url(self.teacher)), 'name="prof"')

    def test_fermetures_rouvrir(self):
        closure = self.make_closure()
        response = self.client.get(main_url(self.teacher))
        self.assertContains(response, url("closure_delete", closure.pk))
        self.assertIn("Rouvrir la période", page_text(response))
        confirm = self.client.get(url("closure_delete", closure.pk))
        self.assertIn("Rouvrir cette période", page_text(confirm))
        self.assertNotIn("Supprimer", page_text(confirm).split("Avant de confirmer")[1])

    def test_donnees_anciennes_en_conflit_signalees(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        other = WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(16, 0), end_time=dt.time(18, 0), duration=60
        )
        item = AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(TUESDAY, 15), ends_at=paris(TUESDAY, 16),
            duration=15,
        )
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn("Ces horaires chevauchent ceux de 16:00 à 18:00 (1 heure), avec une autre durée", text)
        self.assertIn("Ces horaires chevauchent ceux de 14:00 à 17:00 (30 minutes), avec une autre durée", text)
        self.assertIn(
            "Ce jour-là, les rendez-vous de 14:00 à 17:00 durent 30 minutes. Ces créneaux-ci durent 15 minutes sur "
            "les mêmes heures", text,
        )
        self.assertIn("Modifiez ces créneaux pour qu'ils durent 30 minutes", text)
        self.assertIn("3 périodes chevauchent des heures d'une autre durée.", text)
        self.assertTrue(rule.pk and other.pk and item.pk)
        # Chaque ligne nomme les horaires que voient les familles sur les heures communes.
        self.assertIn(
            "Ces horaires chevauchent ceux de 16:00 à 18:00 (1 heure), avec une autre durée : sur les heures communes, "
            "ce sont ces horaires-ci qui sont proposés aux familles.", text,
        )
        self.assertIn(
            "Ces horaires chevauchent ceux de 14:00 à 17:00 (30 minutes), avec une autre durée : sur les heures "
            "communes, ce sont ceux de 14:00 à 17:00 qui sont proposés aux familles.", text,
        )
        self.assertNotIn("commencent les premiers", text)

    def test_horaires_habituels_qui_commencent_a_la_meme_heure(self):
        # Données anciennes : deux horaires du mardi qui commencent tous deux à 14:00, avec des durées différentes.
        # « Ceux qui commencent les premiers » ne disait rien : la ligne nomme ceux que voient les familles.
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14, 0), end_time=dt.time(16, 0), duration=60
        )
        self.assertEqual(self.tuesday_slots()[:2], ["14:00/30", "14:30/30"])
        text = page_text(self.client.get(main_url(self.teacher)))
        self.assertIn("ce sont ces horaires-ci qui sont proposés aux familles", text)
        self.assertIn("ce sont ceux de 14:00 à 17:00 qui sont proposés aux familles", text)

    def test_changer_la_duree_habituelle_qui_cree_un_conflit_est_signale(self):
        AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(TUESDAY, 16), ends_at=paris(TUESDAY, 18),
            duration=30,
        )
        response = self.client.post(url("duration", self.teacher.pk), {"default_duration": "45"})
        warnings = " ".join(messages_with_level(response, "warning"))
        self.assertIn("chevauchent maintenant des heures d'une autre durée", warnings)
        self.assertIn("ont leur propre durée la gardent", flash_text(response))

    def test_apercu_replie_et_duree_de_chaque_creneau(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(duration=60)
        response = self.client.get(main_url(self.teacher))
        self.assertContains(response, '<details class="preview-details">')
        day = timeutils.local_today(NOW) + dt.timedelta(days=(1 - timeutils.local_today(NOW).weekday()) % 7)
        response = self.client.get(main_url(self.teacher) + f"&jour={day.isoformat()}")
        self.assertContains(response, '<details class="preview-details" open>')
        self.assertIn("14:00 – 15:00 (1 heure)", page_text(response))


class ChooseTeacherTests(DurationsTestCase):
    """Page « Pour quel professeur ? » généralisée (paramètre « cible ») ; adresse et fonctionnement d'avant gardés."""

    def choose(self, client=None, **params):
        return (client or self.client).get(reverse("administration:availability_open_add_choose"), params)

    def test_sans_cible_comme_avant(self):
        response = self.choose(prioritaire="1", jour="2026-12-08")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Ajouter des créneaux prioritaires", page_text(response))
        self.assertIn(("prioritaire", "1"), inspect(response).hidden)
        response = self.choose(prioritaire="1", jour="2026-12-08", prof=self.teacher.pk)
        self.assertRedirects(
            response, url("open_add", self.teacher.pk) + "?prioritaire=1&jour=2026-12-08",
            fetch_redirect_response=False,
        )

    def test_chaque_cible(self):
        agenda = reverse("staff:agenda") + "?semaine=2026-12-07"
        expected = {
            "ajouter-creneaux-ponctuels": url("open_add", self.teacher.pk) + "?jour=2026-12-08&next=",
            "ajouter-creneaux-prioritaires": url("open_add", self.teacher.pk) + "?prioritaire=1&jour=2026-12-08&next=",
            "ajouter-horaires-habituels": url("weekly_add", self.teacher.pk) + "?jour=1&next=",
            "fermer-une-periode": url("closure_add", self.teacher.pk) + "?jour=2026-12-08&next=",
            "horaires-habituels": main_url(self.teacher) + "#horaires-habituels",
            "creneaux-ponctuels": main_url(self.teacher) + "#creneaux-ponctuels",
            "creneaux-prioritaires": main_url(self.teacher) + "#creneaux-prioritaires",
            "fermetures": main_url(self.teacher) + "#fermetures",
            "duree": main_url(self.teacher) + "&changer=duree#duree",
        }
        for target, address in expected.items():
            with self.subTest(target=target):
                page = self.choose(cible=target, jour="2026-12-08", next=agenda)
                self.assertEqual(page.status_code, 200)
                self.assertIn(("cible", target), inspect(page).hidden)
                response = self.choose(cible=target, jour="2026-12-08", next=agenda, prof=self.teacher.pk)
                location = response["Location"]
                self.assertTrue(location.startswith(address), location)
                if address.endswith("next="):
                    self.assertEqual(parse_qs(urlsplit(location).query)["next"], [agenda])

    def test_un_seul_agenda_gere_va_directement_a_la_cible(self):
        professor = self.client_for(self.professor())
        response = self.choose(professor, cible="horaires-habituels")
        self.assertRedirects(response, main_url(self.teacher) + "#horaires-habituels", fetch_redirect_response=False)

    def test_droits_revérifies(self):
        reader = self.client_for(make_user(role=Role.READER))
        self.assertEqual(self.choose(reader, cible="fermetures").status_code, 403)
        professor = self.client_for(self.professor())
        self.assertEqual(self.choose(professor, cible="fermetures", prof=self.other.pk).status_code, 200)
        stranger = make_teacher("Chloé Roux", windows=())
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.add(self.teacher)
        manager_client = self.client_for(manager)
        response = self.choose(manager_client, cible="duree", prof=stranger.pk)
        self.assertEqual(response.status_code, 200)  # la liste ne propose pas ce professeur : erreur du formulaire
        self.assertIn("Choisissez un professeur de la liste", page_text(response))

    def test_cible_inconnue_ajout_de_creneaux_ponctuels(self):
        response = self.choose(cible="n-importe-quoi", prof=self.teacher.pk)
        self.assertRedirects(response, url("open_add", self.teacher.pk), fetch_redirect_response=False)


class AgendaReturnTests(DurationsTestCase):
    def test_horaires_habituels_ajoutes_depuis_l_agenda(self):
        agenda = reverse("staff:agenda") + "?semaine=2026-12-07"
        page = self.client.get(url("weekly_add", self.teacher.pk) + f"?jour=1&next={agenda}")
        self.assertIn(("next", agenda), inspect(page).hidden)
        self.assertIn("Retour à l'agenda", page_text(page))
        response = self.client.post(url("weekly_add", self.teacher.pk), weekly_data(next=agenda))
        self.assertRedirects(response, agenda, fetch_redirect_response=False)
        # Adresse étrangère : ignorée, retour à la page Disponibilités.
        response = self.client.post(
            url("weekly_add", self.teacher.pk), weekly_data(weekday="2", start_time="14:00", end_time="15:00",
                                                           next="https://exemple.invalid/")
        )
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
