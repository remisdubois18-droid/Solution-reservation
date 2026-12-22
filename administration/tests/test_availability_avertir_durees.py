"""Horaires habituels qui changeraient la durée de créneaux déjà proposés aux familles : prévenir AVANT d'enregistrer
(choix du propriétaire du 1er décembre 2026).

Formulaires « Ajouter des horaires habituels » et « Modifier ces horaires habituels » : quand l'enregistrement
changerait la durée de créneaux LIBRES à venir que les familles voient (horizon de réservation), rien n'est enregistré
au premier envoi. Le formulaire revient avec les valeurs saisies et un avertissement qui liste les dates et heures
concernées, l'ancienne et la nouvelle durée, puis « Enregistrer quand même ». Au second envoi, le serveur recalcule
la liste : il enregistre si elle est restée la même, sinon il la montre de nouveau. Sans changement de durée :
enregistrement direct, comme pour un professeur hors réservation (les familles ne voient aucun de ses créneaux). Un
double envoi ne crée pas de doublon. Le message après l'enregistrement et les signalements
de la page Disponibilités restent. Heure figée (mardi 1er décembre 2026, 9:00), données fictives.
"""

import datetime as dt
import re
from html import unescape
from unittest import mock

from django.test import Client

from administration.forms_availability import DURATION_CHANGE_DAYS, duration_change_warning
from administration.tests.test_availability_decoupage import field_value
from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    Role,
    inspect,
    login,
    main_url,
    make_booking,
    make_user,
    messages_with_level,
    page_text,
    paris,
    plain,
    url,
)
from administration.tests.test_espaces_insecables import FrenchPunctuationMixin
from core import timeutils
from core.models import AvailabilityException, Booking, SiteSettings, WeeklyAvailability
from core.services import availability

NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))  # un mardi
TUESDAY = dt.date(2026, 12, 8)
NEXT_TUESDAY = dt.date(2026, 12, 15)
WARNING_TITLE = "Attention : ces créneaux changeront de durée pour les familles"


def weekly_data(**extra):
    """Horaires habituels du mardi de 13:00 à 16:00, durée habituelle du professeur (30 minutes)."""
    return {
        "weekday": "1", "start_time": "13:00", "end_time": "16:00", "valid_from": "", "valid_until": "",
        "duration_choice": "habituelle", "duration": "", **extra,
    }


def confirm_key(response):
    """Valeur du bouton « Enregistrer quand même » du formulaire renvoyé (None s'il n'y est pas)."""
    match = re.search(r'<button[^>]*name="confirmer"[^>]*>', response.content.decode())
    return re.search(r'value="([^"]*)"', match.group(0)).group(1) if match else None


def warning_lines(response):
    """Lignes de la liste de l'avertissement (texte visible, espaces normalisées)."""
    html = response.content.decode()
    block = re.search(r'<div class="duration-change-warning".*?</ul>', html, re.S)
    if block is None:
        return []
    return [plain(unescape(re.sub(r"<[^>]+>", "", item))) for item in re.findall(r"<li>(.*?)</li>", block.group(0), re.S)]


class WarningTestCase(AvailabilityTestCase):
    """self.teacher (Alice Martin) : rendez-vous de 30 minutes. Ses horaires habituels du mardi sont retirés et
    remplacés par des créneaux prioritaires d'une heure, de 14:00 à 16:00, les mardis 8 et 15 décembre."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        WeeklyAvailability.objects.filter(teacher=self.teacher).delete()
        self.exams = [self.exam(day) for day in (TUESDAY, NEXT_TUESDAY)]

    def exam(self, day, start=14, end=16, minutes=60):
        return AvailabilityException.objects.create(
            teacher=self.teacher, kind=Kind.OPEN, starts_at=paris(day, start), ends_at=paris(day, end),
            duration=minutes, priority=True, priority_reason="élèves qui préparent un examen",
        )

    def add(self, client=None, **extra):
        return (client or self.client).post(url("weekly_add", self.teacher.pk), weekly_data(**extra))

    def rules(self):
        return WeeklyAvailability.objects.filter(teacher=self.teacher)

    def slots(self, day):
        options = {"now": NOW, "enforce_horizon": False}
        return [f"{slot.start_label}/{slot.duration}" for slot in availability.free_slots(self.teacher, day, **options)]


class FirstSendTests(WarningTestCase):
    def test_rien_en_base_et_les_dates_concernees_listees(self):
        response = self.add()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.rules().exists())
        self.assertFalse(self.events("availability_weekly_added").exists())
        self.assertEqual(
            warning_lines(response),
            [
                "mardi 8 décembre 2026, de 14:00 à 16:00 : rendez-vous de 30 minutes au lieu d'une heure.",
                "mardi 15 décembre 2026, de 14:00 à 16:00 : rendez-vous de 30 minutes au lieu d'une heure.",
            ],
        )
        text = page_text(response)
        self.assertIn(WARNING_TITLE, text)
        self.assertIn("Les rendez-vous déjà pris gardent leur durée.", text)
        self.assertIn("Rien n'est encore enregistré", text)
        self.assertNotIn("Cette liste a changé", text)
        # Ce que voient les familles n'a pas changé.
        self.assertEqual(self.slots(TUESDAY), ["14:00/60", "15:00/60"])

    def test_formulaire_revient_avec_les_valeurs_saisies(self):
        response = self.add(start_time="13:00", end_time="16:00", valid_until="2027-06-30")
        self.assertEqual(field_value(response, "start_time"), "13:00")
        self.assertEqual(field_value(response, "end_time"), "16:00")
        self.assertEqual(field_value(response, "valid_until"), "2027-06-30")
        self.assertIn('<option value="1" selected>Mardi</option>', response.content.decode())
        self.assertEqual(response.context["form"].errors, {})

    def test_bouton_enregistrer_quand_meme_a_la_place_de_ajouter(self):
        response = self.add()
        html = response.content.decode()
        self.assertIsNotNone(confirm_key(response))
        self.assertIn(">Enregistrer quand même</button>", html)
        self.assertNotIn(">Ajouter ces horaires</button>", html)
        self.assertIn("Revenir sans enregistrer</a>", html)

    def test_avertissement_annonce_et_relie_au_bouton(self):
        response = self.add()
        html = response.content.decode()
        block = re.search(r'<div class="duration-change-warning"[^>]*>', html).group(0)
        for attribute in ('id="changements-de-duree"', 'tabindex="-1"', "data-focus-on-load",
                          'aria-labelledby="changements-de-duree-titre"'):
            self.assertIn(attribute, block)
        self.assertIn('<h2 id="changements-de-duree-titre">', html)
        button = re.search(r'<button[^>]*name="confirmer"[^>]*>', html).group(0)
        self.assertIn('aria-describedby="changements-de-duree-titre"', button)
        self.assertIn("<title>Attention&nbsp;: Ajouter des horaires habituels", html)
        # Dans le formulaire (POST + jeton CSRF), sans script ni style en ligne.
        form = re.search(r'<form method="post" novalidate data-availability-form>.*?</form>', html, re.S).group(0)
        self.assertIn('class="duration-change-warning"', form)
        self.assertIn('name="confirmer"', form)
        self.assertIn('name="csrfmiddlewaretoken"', form)
        page = inspect(response)
        self.assertTrue(all(item["method"] == "post" and item["csrf"] for item in page.forms))
        self.assertEqual((page.inline_scripts, page.style_tags, page.event_attributes), (0, 0, []))
        self.assertNotIn(" style=", html)
        self.assertEqual(len(page.ids), len(set(page.ids)))

    def test_premier_envoi_repete_n_enregistre_toujours_rien(self):
        self.add()
        response = self.add()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.rules().exists())


class ConfirmTests(WarningTestCase):
    def test_enregistrer_quand_meme(self):
        key = confirm_key(self.add())
        response = self.add(confirmer=key)
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        rule = self.rules().get()
        self.assertEqual((rule.start_time, rule.end_time, rule.duration), (dt.time(13, 0), dt.time(16, 0), None))
        self.assertEqual(self.events("availability_weekly_added").count(), 1)
        self.assertIn(
            "Horaires habituels ajoutés : mardi de 13:00 à 16:00, rendez-vous de 30 minutes.",
            messages_with_level(response, "success"),
        )
        # Le signalement après l'enregistrement reste.
        self.assertIn("chevauchent maintenant des heures d'une autre durée", " ".join(messages_with_level(response, "warning")))
        self.assertEqual(self.slots(TUESDAY)[:3], ["13:00/30", "13:30/30", "14:00/30"])

    def test_depuis_l_agenda_retour_a_l_agenda(self):
        agenda = "/gestion/agenda?vue=semaine&date=2026-12-08"
        response = self.add(next=agenda)
        self.assertIn(f'<input type="hidden" name="next" value="{agenda.replace("&", "&amp;")}">', response.content.decode())
        response = self.add(next=agenda, confirmer=confirm_key(response))
        self.assertRedirects(response, agenda, fetch_redirect_response=False)
        self.assertTrue(self.rules().exists())

    def test_empreinte_inconnue_avertit_de_nouveau(self):
        response = self.add(confirmer="nimportequoi")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.rules().exists())
        self.assertIn("Cette liste a changé depuis l'écran précédent : vérifiez-la de nouveau.", page_text(response))


class DataChangedTests(WarningTestCase):
    def test_creneaux_ajoutes_entre_les_deux_envois(self):
        key = confirm_key(self.add())
        self.exam(dt.date(2026, 12, 22))  # un collègue ajoute des créneaux prioritaires entre-temps
        response = self.add(confirmer=key)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.rules().exists())
        self.assertIn("Cette liste a changé depuis l'écran précédent", page_text(response))
        lines = warning_lines(response)
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].startswith("mardi 22 décembre 2026, de 14:00 à 16:00"))
        new_key = confirm_key(response)
        self.assertNotEqual(new_key, key)
        response = self.add(confirmer=new_key)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rules().count(), 1)

    def test_creneau_reserve_entre_les_deux_envois(self):
        key = confirm_key(self.add())
        make_booking(self.teacher, paris(TUESDAY, 15), minutes=60)
        response = self.add(confirmer=key)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            warning_lines(response)[0],
            "mardi 8 décembre 2026, de 14:00 à 15:00 : rendez-vous de 30 minutes au lieu d'une heure.",
        )
        self.assertFalse(self.rules().exists())

    def test_plus_aucun_changement_au_second_envoi_enregistre(self):
        key = confirm_key(self.add())
        AvailabilityException.objects.filter(pk__in=[item.pk for item in self.exams]).delete()
        response = self.add(confirmer=key)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rules().count(), 1)

    def test_heures_corrigees_sans_changement_de_duree(self):
        key = confirm_key(self.add())
        response = self.add(confirmer=key, start_time="12:00", end_time="14:00")
        self.assertEqual(response.status_code, 302)
        rule = self.rules().get()
        self.assertEqual((rule.start_time, rule.end_time), (dt.time(12, 0), dt.time(14, 0)))
        self.assertEqual(self.slots(TUESDAY)[-2:], ["14:00/60", "15:00/60"])

    def test_duree_corrigee_pour_garder_celle_des_creneaux(self):
        key = confirm_key(self.add())
        response = self.add(confirmer=key, duration_choice="autre", duration="60")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rules().get().duration, 60)


class DirectSaveTests(WarningTestCase):
    def test_sans_changement_de_duree_enregistrement_direct(self):
        cases = [
            {"weekday": "3", "start_time": "09:00", "end_time": "12:00"},  # un autre jour
            {"start_time": "16:00", "end_time": "18:00"},  # touche seulement des créneaux d'une autre durée
            {"start_time": "09:00", "end_time": "12:00", "duration_choice": "autre", "duration": "15"},
        ]
        for values in cases:
            with self.subTest(values=values):
                response = self.add(**values)
                self.assertEqual(response.status_code, 302)
                self.assertIsNone(confirm_key(response))
        self.assertEqual(self.rules().count(), 3)
        self.assertEqual(self.slots(TUESDAY)[12:14], ["14:00/60", "15:00/60"])

    def test_creneaux_qui_commencent_avant_gardent_leur_duree(self):
        """Des horaires habituels qui commencent APRÈS les créneaux ponctuels ne changent pas leur durée (les créneaux
        qui commencent les premiers l'emportent) : enregistrement direct, signalement après coup comme avant."""
        response = self.add(start_time="15:00", end_time="18:00")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.slots(TUESDAY), ["14:00/60", "15:00/60", "16:00/30", "16:30/30", "17:00/30", "17:30/30"])

    def test_creneaux_passes_ou_au_dela_de_l_horizon_ignores(self):
        settings = SiteSettings.load()
        settings.booking_horizon_days = 5
        settings.save()
        response = self.add()
        self.assertEqual(response.status_code, 302)  # les mardis 8 et 15 décembre sont au-delà de l'horizon


class OutOfBookingTests(WarningTestCase):
    """Professeur hors réservation (« Réservation ouverte aux familles » décochée à la création, par exemple) : les
    familles ne voient aucun de ses créneaux, rien ne change pour elles. Enregistrement direct, sans avertissement ;
    le message après l'enregistrement reste."""

    def setUp(self):
        super().setUp()
        self.teacher.active = False
        self.teacher.save(update_fields=["active"])

    def test_professeur_hors_reservation_enregistrement_direct(self):
        response = self.add(start_time="14:00", end_time="16:00")
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(confirm_key(response))
        self.assertEqual(self.rules().count(), 1)
        self.assertEqual(self.events("availability_weekly_added").count(), 1)
        self.assertTrue(messages_with_level(response, "success"))

    def test_modifier_la_duree_hors_reservation(self):
        rule = WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(16)
        )
        data = weekly_data(start_time="14:00", end_time="16:00", duration_choice="autre", duration="60")
        response = self.client.post(url("weekly_edit", rule.pk), data)
        self.assertEqual(response.status_code, 302)
        rule.refresh_from_db()
        self.assertEqual(rule.duration, 60)

    def test_remis_dans_la_reservation_l_avertissement_revient(self):
        self.teacher.active = True
        self.teacher.save(update_fields=["active"])
        response = self.add()
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(confirm_key(response))
        self.assertFalse(self.rules().exists())


class EditTests(AvailabilityTestCase):
    """Modifier ces horaires habituels : self.teacher, le mardi de 14:00 à 17:00 en 30 minutes."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        settings = SiteSettings.load()
        settings.booking_horizon_days = 42  # sept mardis : du 1er décembre 2026 au 12 janvier 2027
        settings.save()

    def edit(self, **extra):
        data = weekly_data(start_time="14:00", end_time="17:00", duration_choice="autre", duration="60", **extra)
        return self.client.post(url("weekly_edit", self.rule.pk), data)

    def test_changer_la_duree_liste_les_mardis_et_les_autres_dates(self):
        response = self.edit()
        self.assertEqual(response.status_code, 200)
        self.rule.refresh_from_db()
        self.assertIsNone(self.rule.duration)
        lines = warning_lines(response)
        self.assertEqual(len(lines), DURATION_CHANGE_DAYS + 1)
        self.assertEqual(
            lines[0], "mardi 1 décembre 2026, de 14:00 à 17:00 : rendez-vous d'une heure au lieu de 30 minutes."
        )
        self.assertTrue(lines[4].startswith("mardi 29 décembre 2026, de 14:00 à 17:00"))
        self.assertEqual(lines[-1], "et 2 autres dates.")
        self.assertIn("<title>Attention&nbsp;: Modifier ces horaires habituels", response.content.decode())

    def test_les_rendez_vous_pris_ne_changent_pas(self):
        booking = make_booking(self.teacher, paris(TUESDAY, 14), minutes=30)
        response = self.edit()
        self.assertEqual(
            warning_lines(response)[1],
            "mardi 8 décembre 2026, de 15:00 à 17:00 : rendez-vous d'une heure au lieu de 30 minutes.",
        )
        response = self.edit(confirmer=confirm_key(response))
        self.assertEqual(response.status_code, 302)
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.duration, 60)
        booking.refresh_from_db()
        self.assertEqual(booking.ends_at - booking.starts_at, dt.timedelta(minutes=30))
        self.assertEqual(self.events("availability_weekly_updated").count(), 1)

    def test_heures_changees_meme_duree_enregistrement_direct(self):
        response = self.client.post(url("weekly_edit", self.rule.pk), weekly_data(start_time="13:00", end_time="18:00"))
        self.assertEqual(response.status_code, 302)
        self.rule.refresh_from_db()
        self.assertEqual((self.rule.start_time, self.rule.end_time), (dt.time(13, 0), dt.time(18, 0)))

    def test_autre_jour_enregistrement_direct(self):
        response = self.client.post(url("weekly_edit", self.rule.pk), weekly_data(weekday="3", start_time="14:00"))
        self.assertEqual(response.status_code, 302)

    def test_double_envoi_de_la_confirmation(self):
        key = confirm_key(self.edit())
        self.assertEqual(self.edit(confirmer=key).status_code, 302)
        self.assertEqual(self.edit(confirmer=key).status_code, 302)  # plus rien ne change : enregistré tel quel
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher).count(), 1)
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.duration, 60)


class DoubleSendTests(WarningTestCase):
    def test_enregistrer_quand_meme_envoye_deux_fois(self):
        key = confirm_key(self.add())
        self.assertEqual(self.add(confirmer=key).status_code, 302)
        self.client.get(main_url(self.teacher))  # messages de ce premier envoi lus
        response = self.add(confirmer=key)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rules().count(), 1)
        self.assertEqual(self.events("availability_weekly_added").count(), 1)
        self.assertEqual(
            messages_with_level(response, "info"),
            ["Ces horaires habituels sont déjà enregistrés (mardi de 13:00 à 16:00) : rien n'a été ajouté une seconde fois."],
        )
        self.assertEqual(messages_with_level(response, "success"), [])

    def test_ajout_sans_avertissement_envoye_deux_fois(self):
        self.assertEqual(self.add(weekday="3").status_code, 302)
        self.assertEqual(self.add(weekday="3").status_code, 302)
        self.assertEqual(self.rules().count(), 1)

    def test_meme_heures_autre_duree_reste_un_chevauchement(self):
        self.add(weekday="3")
        response = self.add(weekday="3", duration_choice="autre", duration="45")
        self.assertEqual(response.status_code, 200)
        self.assertIn("chevauchent les horaires habituels du jeudi de 13:00 à 16:00", page_text(response))
        self.assertEqual(self.rules().count(), 1)

    def test_meme_duree_ecrite_ou_duree_habituelle(self):
        self.add(weekday="3")
        self.assertEqual(self.add(weekday="3", duration_choice="autre", duration="30").status_code, 302)
        self.assertEqual(self.rules().count(), 1)


class RightsTests(WarningTestCase):
    def test_lecteur_refuse(self):
        client = Client()
        login(client, make_user(role=Role.READER))
        response = self.add(client)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("changeront de durée", page_text(response))
        self.assertFalse(self.rules().exists())

    def test_professeur_pour_lui_meme(self):
        client = self.client_for(self.professor())
        response = self.add(client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(warning_lines(response)), 2)
        self.assertEqual(self.add(client, confirmer=confirm_key(response)).status_code, 302)
        self.assertEqual(self.rules().count(), 1)

    def test_professeur_pas_pour_un_collegue(self):
        client = self.client_for(self.professor(self.other))
        key = confirm_key(self.add())
        self.assertEqual(self.add(client).status_code, 403)
        self.assertEqual(self.add(client, confirmer=key).status_code, 403)
        self.assertFalse(self.rules().exists())

    def test_gestionnaire(self):
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.add(self.teacher)
        client = self.client_for(manager)
        response = self.add(client)
        self.assertEqual(len(warning_lines(response)), 2)
        self.assertEqual(self.add(client, confirmer=confirm_key(response)).status_code, 302)
        outside = self.client_for(manager).post(url("weekly_add", self.other.pk), weekly_data())
        self.assertEqual(outside.status_code, 404)

    def test_sans_jeton_csrf_refuse(self):
        client = Client(enforce_csrf_checks=True)
        login(client, self.admin)
        self.assertEqual(self.add(client, confirmer="x").status_code, 403)
        self.assertFalse(self.rules().exists())

    def test_get_n_enregistre_rien(self):
        response = self.client.get(url("weekly_add", self.teacher.pk), weekly_data(confirmer="x"))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(confirm_key(response))
        self.assertFalse(self.rules().exists())


class TextTests(FrenchPunctuationMixin, WarningTestCase):
    def test_espaces_insecables(self):
        changes = availability.weekly_duration_changes(
            self.teacher,
            WeeklyAvailability(teacher=self.teacher, weekday=1, start_time=dt.time(13), end_time=dt.time(16)),
            now=NOW,
        )
        warning = duration_change_warning(changes)
        for line in warning.lines:
            self.assertFrenchPunctuation(line)
        html = self.add().content.decode()
        block = re.search(r'<div class="duration-change-warning".*?</div>', html, re.S).group(0)
        self.assertFrenchPunctuation(" ".join(unescape(re.sub(r"<[^>]+>", " ", block)).split(" ")))

    def test_plusieurs_periodes_le_meme_jour(self):
        self.exam(TUESDAY, 9, 12, minutes=15)
        response = self.add(start_time="08:00", end_time="16:00")
        self.assertEqual(
            warning_lines(response)[0],
            "mardi 8 décembre 2026, de 09:00 à 12:00 : rendez-vous de 30 minutes au lieu de 15 minutes ; de 14:00 à "
            "16:00 : rendez-vous de 30 minutes au lieu d'une heure.",
        )


class ServiceTests(AvailabilityTestCase):
    """core.services.availability.slot_duration_changes : comparaison de deux résultats de free_slots_by_day."""

    def slot(self, start, end):
        return availability.Slot(paris(TUESDAY, *start), paris(TUESDAY, *end))

    def test_periodes_voisines_regroupees(self):
        before = {TUESDAY: [self.slot((14, 0), (15, 0)), self.slot((15, 0), (16, 0))]}
        after = {TUESDAY: [self.slot((14, 0), (14, 30)), self.slot((14, 30), (15, 0)), self.slot((15, 0), (15, 30))]}
        changes = availability.slot_duration_changes(before, after)
        self.assertEqual(len(changes), 1)
        change = changes[0]
        self.assertEqual((change.period_label, change.before, change.after), ("de 14:00 à 16:00", 60, (30,)))

    def test_ce_qui_n_est_pas_un_changement_de_duree(self):
        before = {TUESDAY: [self.slot((9, 0), (9, 30)), self.slot((10, 0), (10, 30))]}
        # 9:00 disparaît, 10:00 devient 10:15 (même durée), 11:00 est nouveau.
        after = {TUESDAY: [self.slot((10, 15), (10, 45)), self.slot((11, 0), (12, 0))]}
        self.assertEqual(availability.slot_duration_changes(before, after), [])

    def test_empreinte_stable_et_differente(self):
        first = availability.slot_duration_changes(
            {TUESDAY: [self.slot((14, 0), (15, 0))]}, {TUESDAY: [self.slot((14, 0), (14, 30))]}
        )
        second = availability.slot_duration_changes(
            {TUESDAY: [self.slot((14, 0), (15, 0))]}, {TUESDAY: [self.slot((14, 0), (14, 15))]}
        )
        self.assertEqual(availability.duration_changes_key(first), availability.duration_changes_key(list(first)))
        self.assertNotEqual(availability.duration_changes_key(first), availability.duration_changes_key(second))

    def test_rien_n_est_ecrit(self):
        count = WeeklyAvailability.objects.count()
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        proposed = WeeklyAvailability(
            pk=rule.pk, teacher=self.teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(17), duration=60
        )
        changes = availability.weekly_duration_changes(self.teacher, proposed, replaced=rule.pk, now=NOW)
        self.assertTrue(changes)
        rule.refresh_from_db()
        self.assertIsNone(rule.duration)
        self.assertEqual(WeeklyAvailability.objects.count(), count)
        self.assertFalse(Booking.objects.exists())
