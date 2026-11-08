"""Agenda modifiable : corrections après la deuxième relecture.

- Adresses modifiées à la main : « prof=² » (chiffre en exposant), un instant aux limites du calendrier dans
  « creneau », « debut » ou « fin » ne provoquent plus d'erreur 500 (valeur ignorée, ou action refusée avec le message
  habituel).
- « Rouvrir » dans la fenêtre des actions : même calcul que la confirmation (rendez-vous gardé, créneau personnel
  bloquant), et les autres fermetures qui couvrent encore le créneau ; « Rouvrir toute la période fermée » nuancé ;
  plusieurs fermetures : chaque lien porte sa période.
- Créneau qui finit à minuit : « Fermer ce créneau ce jour-là » proposé (fermeture jusqu'à la fin de la journée) ; la
  phrase sur le changement d'heure réservée aux vrais changements d'heure ; heure annoncée seulement si elle est
  préremplie ; heures de la nuit du passage à l'heure d'hiver précisées (« heure d'été », « heure d'hiver »).
- Petits textes : agent d'un seul agenda (« Choisissez le moment », sur quel agenda) ; « Fermeture : … », « Fermé : … ».
"""

import datetime as dt
import re
import uuid

from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException, Booking, PersonalSlot, SecurityEvent, SiteSettings
from core.services import availability
from core.tests.factories import make_user
from personal.tests.helpers import PersonalTestCase
from staff.tests.helpers import Role
from staff.tests.test_agenda_modifiable import next_clock_change
from staff.tests.test_agenda_modifiable_relecture import Base, plain

# Instants qu'une adresse modifiée à la main peut porter : les uns ne se ramènent ni en UTC ni à Paris (an 10000, an
# 0), les autres si, mais tombent la veille ou le lendemain des limites du calendrier.
EXTREMES = [
    "9999-12-31T23:59:59-14:00",
    "9999-12-31T23:30:00+00:00",
    "0001-01-01T00:00:00+14:00",
    "9999-12-31T22:00:00+00:00",
    "0001-01-01T00:30:00+00:00",
]


def link_names(page):
    """Noms des liens d'action de la fenêtre : (texte visible, complément lu par les lecteurs d'écran, aide)."""
    found = re.findall(
        r'<li class="moment-action">\s*<a [^>]*>\s*<svg.*?</svg> ([^<]+)(?:<span class="sr-only"> ([^<]*)</span>)?</a>'
        r'\s*(?:<p class="field-help">([^<]*)</p>)?',
        page,
        re.S,
    )
    return [(label.strip(), suffix, hint) for label, suffix, hint in found]


def hints_of(page, label):
    return [hint for name, _suffix, hint in link_names(page) if name == label]


# ---------------------------------------------------------------------------
# 1. Adresses modifiées à la main : jamais d'erreur 500
# ---------------------------------------------------------------------------


class HandEditedAddressTests(Base):
    SUPERSCRIPT = "²"

    def test_prof_en_exposant_lecteur(self):
        """La ligne du journal était calculée avant tout contrôle : un lecteur obtenait la page 500."""
        self.login(self.reader)
        response = self.client.get(reverse("staff:agenda_actions"), {"prof": self.SUPERSCRIPT})
        self.assertEqual(response.status_code, 403)
        event = SecurityEvent.objects.get(kind="staff_action_refused", user=self.reader)
        self.assertNotIn("teacher", event.detail)

    def test_prof_en_exposant_agent_d_un_seul_agenda(self):
        self.login(self.prof_bruno)
        response = self.client.get(
            reverse("staff:agenda_actions"), {"prof": self.SUPERSCRIPT, "jour": self.day, "heure": "10:00"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Vous ne pouvez pas modifier l'agenda de ce professeur.", self.text(response))
        event = SecurityEvent.objects.get(kind="staff_action_refused", user=self.prof_bruno)
        self.assertEqual(event.detail, {"action": "agenda_actions"})

    def test_autres_chiffres_non_ordinaires(self):
        self.login(self.admin)
        for value in (self.SUPERSCRIPT, "١", "¹²", "𝟙", "1" * 10, "-1", " 1"):
            with self.subTest(prof=value):
                response = self.client.get(reverse("staff:agenda_actions"), {"prof": value, "jour": self.day})
                self.assertEqual(response.status_code, 200)

    def test_creneau_aux_limites_du_calendrier(self):
        self.login(self.prof_alice)
        for value in EXTREMES:
            with self.subTest(creneau=value):
                response = self.actions(self.alice, creneau=value)
                self.assertEqual(response.status_code, 200)
                # Valeur ignorée : la journée demandée reste affichée.
                self.assertEqual(response.context["content"].day, self.day)
                self.assertIsNone(response.context["content"].moment)
                fragment = self.actions(self.alice, creneau=value, fragment="1")
                self.assertEqual(fragment.status_code, 200)

    def test_rouvrir_avec_debut_ou_fin_aux_limites(self):
        closure = self.closure(self.at(9), self.at(18))
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        self.login(self.prof_alice)
        normal_start, normal_end = self.at(14).isoformat(), self.at(14, 30).isoformat()
        for start, end in [(EXTREMES[1], EXTREMES[0]), (normal_start, EXTREMES[0]), (EXTREMES[2], normal_end)]:
            for method in ("get", "post"):
                with self.subTest(debut=start, fin=end, method=method):
                    response = getattr(self.client, method)(url, {"debut": start, "fin": end}, follow=True)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("Ce créneau n'est plus valable", " ".join(self.messages_of(response)))
        closure.refresh_from_db()
        self.assertEqual((closure.starts_at, closure.ends_at), (self.at(9), self.at(18)))

    def test_rouvrir_avec_des_instants_lointains(self):
        """Instants que Python sait convertir, mais dont la journée déborderait : refus ordinaire, sans erreur."""
        closure = self.closure(self.at(9), self.at(18))
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        self.login(self.prof_alice)
        for start, end in [(EXTREMES[4], self.at(14).isoformat()), (self.at(14).isoformat(), EXTREMES[3])]:
            with self.subTest(debut=start, fin=end):
                response = self.client.get(url, {"debut": start, "fin": end})
                self.assertIn(response.status_code, (200, 302))

    def test_lecture_d_un_instant_iso(self):
        for value in [*EXTREMES, "1899-12-31T12:00:00+00:00", "3000-01-01T12:00:00+00:00"]:
            with self.subTest(value=value):
                self.assertIsNone(timeutils.parse_iso_datetime(value))
        for value in ("1900-01-01T12:00:00+00:00", "2999-12-31T12:00:00+00:00"):
            with self.subTest(value=value):
                self.assertIsNotNone(timeutils.parse_iso_datetime(value))
        self.assertEqual(
            timeutils.parse_iso_datetime("2026-11-12T14:00:00+01:00"), self.at(14, day=dt.date(2026, 11, 12))
        )

    def test_autres_pages_qui_lisent_un_creneau(self):
        """Saisie et déplacement d'un rendez-vous par un agent : même protection (lecture commune de l'instant)."""
        self.login(self.admin)
        booking = self.booking(self.alice, self.at(10), confirm_by=None)
        for value in EXTREMES:
            with self.subTest(creneau=value):
                response = self.client.get(
                    reverse("staff:booking_create"), {"prof": self.alice.pk, "jour": self.day, "creneau": value}
                )
                self.assertEqual(response.status_code, 200)
                data = {
                    "prof": self.alice.pk,
                    "creneau": value,
                    "jour": self.day.isoformat(),
                    "cle": uuid.uuid4().hex,
                    "student_last_name": "Dupont",
                    "student_first_name": "Camille",
                    "email": "famille.dupont@example.fr",
                    "instrument": "Piano",
                }
                response = self.client.post(reverse("staff:booking_create"), data)
                self.assertIn(response.status_code, (200, 302))
                response = self.client.get(reverse("staff:booking_move", args=[booking.pk]), {"creneau": value})
                self.assertEqual(response.status_code, 200)
                response = self.client.post(
                    reverse("staff:booking_move", args=[booking.pk]),
                    {"version": booking.version, "prof": self.alice.pk, "creneau": value, "jour": self.day},
                )
                self.assertIn(response.status_code, (200, 302))
        self.assertEqual(Booking.objects.count(), 1)


class FamilyMoveAddressTests(PersonalTestCase):
    def test_deplacement_par_la_famille(self):
        self.login_as_family()
        for value in EXTREMES:
            with self.subTest(creneau=value):
                response = self.client.get(reverse("personal:move_confirm"), {"creneau": value})
                self.assertIn(response.status_code, (200, 302))
                response = self.client.post(reverse("personal:move_confirm"), {"creneau": value})
                self.assertIn(response.status_code, (200, 302, 409))  # 409 : créneau refusé, rien n'est modifié


# ---------------------------------------------------------------------------
# 2. « Rouvrir » : ce que deviennent vraiment les créneaux
# ---------------------------------------------------------------------------


class ReopenOutcomeTests(Base):
    PROMISE = "ce créneau sera de nouveau proposé aux familles"
    ALL = "Tous ses créneaux seront de nouveau proposés aux familles."

    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)

    def page(self, **query):
        return plain(self.text(self.actions(self.alice, **query)))

    def test_fermeture_seule(self):
        self.closure(self.at(15), self.at(16))
        page = self.page(heure="15:00")
        (hint,) = hints_of(page, "Rouvrir ce créneau seulement")
        self.assertEqual(
            hint, f"De 15:00 à 15:30 : {self.PROMISE}. Le reste de la fermeture est gardé."
        )
        (whole,) = hints_of(page, "Rouvrir toute la période fermée")
        self.assertEqual(whole, f"Fermeture : de 15:00 à 16:00. {self.ALL}")
        # Une seule fermeture : pas de période ajoutée au nom de « Rouvrir ce créneau seulement ».
        names = {name: suffix for name, suffix, _hint in link_names(page)}
        self.assertEqual(names["Rouvrir ce créneau seulement"], "")
        self.assertEqual(names["Rouvrir toute la période fermée"], "(de 15:00 à 16:00)")

    def test_creneau_personnel_bloquant_sous_la_fermeture(self):
        """Constat : la fenêtre promettait le créneau aux familles, la confirmation disait le contraire."""
        closure = self.closure(self.at(15), self.at(16))
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(15), ends_at=self.at(16), title="Réunion pédagogique",
            created_by=self.admin,
        )
        page = self.page(heure="15:00")
        self.assertNotIn(self.PROMISE, page)
        (hint,) = hints_of(page, "Rouvrir ce créneau seulement")
        self.assertIn("un créneau personnel qui bloque les réservations l'occupe", hint)
        (whole,) = hints_of(page, "Rouvrir toute la période fermée")
        self.assertEqual(
            whole,
            "Fermeture : de 15:00 à 16:00. Ses créneaux seront de nouveau proposés aux familles, sauf les heures du "
            "créneau personnel qui bloque les réservations.",
        )
        # La confirmation dit la même chose.
        url = reverse("administration:availability_closure_reopen", args=[closure.pk])
        confirmation = self.text(self.client.get(url, {"debut": self.at(15).isoformat(),
                                                       "fin": self.at(15, 30).isoformat()}))
        self.assertIn("Un créneau personnel qui bloque les réservations occupe ce créneau", confirmation)

    def test_simple_note_sans_effet(self):
        self.closure(self.at(15), self.at(16))
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(15), ends_at=self.at(16), title="Penser aux partitions",
            blocks_bookings=False, created_by=self.admin,
        )
        page = self.page(heure="15:00")
        self.assertIn(self.PROMISE, page)
        self.assertIn(self.ALL, page)

    def test_journee_fermee_avec_un_rendez_vous_garde(self):
        day_start, day_end = timeutils.day_bounds(self.day)
        self.closure(day_start, day_end)
        self.booking(self.alice, self.at(9), confirm_by=None)
        day = timeutils.format_day(self.day, with_year=False)
        page = self.page(heure="13:00")
        (whole,) = hints_of(page, "Rouvrir toute la période fermée")
        self.assertEqual(
            whole,
            f"Fermeture : toute la journée du {day}. Ses créneaux seront de nouveau proposés aux familles, sauf le "
            "créneau du rendez-vous déjà pris (il est gardé).",
        )
        self.assertIn(f"Fermé : toute la journée du {day}. Aucun créneau n'est proposé aux familles.", page)
        self.assertNotIn("Fermeture toute la journée", page)
        self.assertNotIn("Fermé toute la journée", page)

    def test_plusieurs_rendez_vous_et_creneaux_personnels(self):
        self.closure(self.at(9), self.at(18))
        self.booking(self.alice, self.at(9), confirm_by=None)
        self.booking(self.alice, self.at(10), confirm_by=None)
        for hour in (11, 12):
            PersonalSlot.objects.create(
                teacher=self.alice, starts_at=self.at(hour), ends_at=self.at(hour, 30), title="Répétition",
                created_by=self.admin,
            )
        (whole,) = hints_of(self.page(heure="15:00"), "Rouvrir toute la période fermée")
        self.assertIn(
            "sauf les créneaux des 2 rendez-vous déjà pris (ils sont gardés) et les heures des 2 créneaux personnels "
            "qui bloquent les réservations.",
            whole,
        )

    def test_rendez_vous_annule_sans_effet(self):
        self.closure(self.at(9), self.at(18))
        booking = self.booking(self.alice, self.at(15), confirm_by=None)
        booking.status = Booking.Status.CANCELLED
        booking.save(update_fields=["status"])
        page = self.page(heure="15:00")
        self.assertIn(self.PROMISE, page)
        self.assertIn(self.ALL, page)

    def test_deux_fermetures_qui_se_chevauchent(self):
        """Constat : deux liens « Rouvrir ce créneau seulement » de même nom et de même aide ; chacun ne rouvre qu'une
        fermeture, et le créneau reste fermé par l'autre."""
        vacances = self.closure(self.at(10), self.at(12), reason="Vacances")
        absence = self.closure(self.at(10), self.at(11), reason="Absence")
        page = self.page(heure="10:00")
        only = [(suffix, hint) for name, suffix, hint in link_names(page) if name == "Rouvrir ce créneau seulement"]
        self.assertEqual(len(only), 2)
        self.assertEqual(
            only[0],
            (
                "(fermeture : de 10:00 à 12:00)",
                "Fermeture : de 10:00 à 12:00. De 10:00 à 10:30 : ce créneau restera fermé par une autre fermeture "
                "(de 10:00 à 11:00), à rouvrir aussi pour qu'il soit proposé aux familles. Le reste de la fermeture est "
                "gardé.",
            ),
        )
        self.assertEqual(only[1][0], "(fermeture : de 10:00 à 11:00)")
        self.assertIn("restera fermé par une autre fermeture (de 10:00 à 12:00)", only[1][1])
        self.assertNotIn(self.PROMISE, page)
        whole = hints_of(page, "Rouvrir toute la période fermée")
        self.assertEqual(
            whole,
            [
                "Fermeture : de 10:00 à 12:00. Ses créneaux seront de nouveau proposés aux familles, sauf les heures "
                "que couvre aussi une autre fermeture (de 10:00 à 11:00).",
                "Fermeture : de 10:00 à 11:00. Une autre fermeture couvre aussi toute cette période (de 10:00 à "
                "12:00) : ses créneaux resteront fermés tant qu'elle n'est pas rouverte aussi.",
            ],
        )
        # Les liens mènent bien chacun à sa fermeture.
        for closure in (vacances, absence):
            self.assertIn(reverse("administration:availability_closure_reopen", args=[closure.pk]), page)
            self.assertIn(reverse("administration:availability_closure_delete", args=[closure.pk]), page)

    def test_fermeture_exactement_le_creneau_sous_une_autre(self):
        self.closure(self.at(14), self.at(14, 30))
        self.closure(self.at(9), self.at(18))
        page = self.page(heure="14:00")
        names = [(name, suffix) for name, suffix, _hint in link_names(page)]
        self.assertIn(("Rouvrir ce créneau", "(fermeture : de 14:00 à 14:30)"), names)
        (hint,) = hints_of(page, "Rouvrir ce créneau")
        self.assertEqual(
            hint,
            "Fermeture : de 14:00 à 14:30. Ce créneau restera fermé par une autre fermeture (de 09:00 à 18:00), à "
            "rouvrir aussi pour qu'il soit proposé aux familles.",
        )

    def test_confirmation_et_message_avec_une_autre_fermeture(self):
        vacances = self.closure(self.at(10), self.at(12))
        self.closure(self.at(10), self.at(11))
        url = reverse("administration:availability_closure_reopen", args=[vacances.pk])
        params = {"debut": self.at(10).isoformat(), "fin": self.at(10, 30).isoformat()}
        page = flat_text(self.client.get(url, params))
        self.assertIn("Une autre fermeture couvre aussi ce créneau", page)
        self.assertNotIn("Ce créneau sera de nouveau proposé aux familles", page)
        response = self.client.post(url, params, follow=True)
        message = " ".join(self.messages_of(response))
        self.assertIn("Créneau rouvert", message)
        self.assertIn("Une autre fermeture couvre aussi ce créneau", message)
        # Le reste de la fermeture rouverte (10:30 – 12:00) ne compte pas comme « une autre fermeture » : le message
        # parle de celle de 10:00 à 11:00.
        self.assertEqual(AvailabilityException.objects.filter(kind="closed").count(), 2)
        self.assertIn("(" + timeutils.format_day(self.day) + ", de 10:00 à 11:00)", message.replace("\u00a0", " "))

    def test_confirmation_de_la_suppression_nuancee(self):
        closure = self.closure(self.at(9), self.at(18))
        url = reverse("administration:availability_closure_delete", args=[closure.pk])
        page = flat_text(self.client.get(url))
        self.assertIn("Les créneaux de cette période pourront de nouveau être réservés par les familles.", page)
        self.booking(self.alice, self.at(9), confirm_by=None)
        page = flat_text(self.client.get(url))
        self.assertIn(
            "Les créneaux de cette période pourront de nouveau être réservés par les familles, sauf le créneau du "
            "rendez-vous déjà pris (il est gardé).",
            page,
        )
        self.closure(self.at(8), self.at(19))
        page = flat_text(self.client.get(url))
        self.assertIn("Une autre fermeture couvre aussi toute cette période", page)
        self.assertIn("tant qu'elle n'est pas supprimée aussi", page)


def flat_text(response):
    from html import unescape

    return unescape(response.content.decode()).replace(" ", " ")


class ReopenObstaclesServiceTests(Base):
    def test_calcul(self):
        closure = self.closure(self.at(9), self.at(18))
        get = availability.reopen_obstacles
        self.assertTrue(get(self.alice.pk, self.at(9), self.at(18), closure_pk=closure.pk).none)
        # Sans mettre la fermeture à part, elle se compte elle-même et couvre toute la période.
        self.assertTrue(get(self.alice.pk, self.at(9), self.at(18)).covered)
        self.booking(self.alice, self.at(10), confirm_by=None)
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=self.at(11), ends_at=self.at(12), title="Réunion", created_by=self.admin
        )
        first = self.closure(self.at(9), self.at(12))
        second = self.closure(self.at(12), self.at(18))
        found = get(self.alice.pk, self.at(9), self.at(18), closure_pk=closure.pk)
        self.assertEqual((found.bookings, found.personal_blocks), (1, 1))
        self.assertEqual(list(found.closures), [first, second])
        self.assertTrue(found.covered)  # deux fermetures bout à bout couvrent toute la période
        second.delete()
        self.assertFalse(get(self.alice.pk, self.at(9), self.at(18), closure_pk=closure.pk).covered)
        # Autre professeur : rien.
        self.assertTrue(get(self.bruno.pk, self.at(9), self.at(18)).none)


# ---------------------------------------------------------------------------
# 3. Minuit et changement d'heure
# ---------------------------------------------------------------------------


class MidnightTests(Base):
    """Ouverture d'Alice de 23:00 à minuit (constat : créneau 23:30 – 00:00 traité comme pris dans le changement
    d'heure)."""

    def setUp(self):
        super().setUp()
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(23),
            ends_at=self.at(0, day=self.day + dt.timedelta(days=1)),
        )
        self.login(self.prof_alice)

    def test_fermer_un_creneau_qui_finit_a_minuit(self):
        page = plain(self.text(self.actions(self.alice, heure="23:30")))
        self.assertNotIn("changement d'heure", page)
        (hint,) = hints_of(page, "Fermer ce créneau ce jour-là")
        self.assertEqual(
            hint,
            "De 23:30 à la fin de la journée : il ne sera plus proposé aux familles. Vous verrez les rendez-vous "
            "concernés avant de valider.",
        )
        next_day = (self.day + dt.timedelta(days=1)).isoformat()
        self.assertIn(f"jour={self.day.isoformat()}&debut=23:30&fin=00:00&jour_fin={next_day}", page)
        (whole_day,) = hints_of(page, "Fermer toute la journée")
        self.assertEqual(whole_day, "Absence, jour férié… Vous verrez les rendez-vous concernés avant de valider.")

    def test_formulaire_de_fermeture_prerempli_jusqu_a_minuit(self):
        url = reverse("administration:availability_closure_add", args=[self.alice.pk])
        next_day = self.day + dt.timedelta(days=1)
        query = {"jour": self.day.isoformat(), "debut": "23:30", "fin": "00:00", "jour_fin": next_day.isoformat()}
        initial = self.client.get(url, query).context["form"].initial
        self.assertEqual(
            {key: initial.get(key) for key in ("all_day", "start_date", "start_time", "end_date", "end_time")},
            {
                "all_day": False,
                "start_date": self.day,
                "start_time": dt.time(23, 30),
                "end_date": next_day,
                "end_time": dt.time(0, 0),
            },
        )
        # Jour de fin plus tôt que le début, ou illisible : ignoré.
        for wrong in ((self.day - dt.timedelta(days=1)).isoformat(), "demain", "9999-99-99"):
            with self.subTest(jour_fin=wrong):
                initial = self.client.get(url, {**query, "jour_fin": wrong}).context["form"].initial
                self.assertNotIn("end_date", initial)
        # La fermeture ainsi préremplie, envoyée, va bien jusqu'à minuit et retire le créneau proposé aux familles.
        data = {
            "start_date": self.day.isoformat(), "start_time": "23:30", "end_date": next_day.isoformat(),
            "end_time": "00:00", "reason": "", "choice": "keep",
        }
        self.client.post(url, data)
        closure = AvailabilityException.objects.get(kind="closed")
        self.assertEqual((closure.starts_at, closure.ends_at), (self.at(23, 30), self.at(0, day=next_day)))
        starts = {timeutils.format_time(slot.starts_at) for slot in availability.free_slots(self.alice, self.day)}
        self.assertIn("23:00", starts)
        self.assertNotIn("23:30", starts)

    def test_ouverture_et_creneau_personnel_a_23_30(self):
        page = plain(self.text(self.actions(self.alice, heure="23:30")))
        names = [name for name, _suffix, _hint in link_names(page)]
        self.assertIn("Ajouter une ouverture ponctuelle à partir de 23:30", names)
        self.assertIn("Ajouter un créneau personnel à 23:30", names)
        # Formulaires d'une seule journée : l'heure de fin (le lendemain) n'est pas préremplie.
        self.assertIn(f"jour={self.day.isoformat()}&debut=23:30&next=", page)
        self.assertNotIn("fin=00:30", page)


class ClockChangeNightTests(Base):
    """Nuit du passage à l'heure d'hiver : ouverture d'Alice de 01:00 à 05:00."""

    def setUp(self):
        super().setUp()
        settings = SiteSettings.load()
        settings.booking_horizon_days = 730
        settings.save()
        self.night = next_clock_change(10)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=timeutils.aware(self.night, dt.time(1)),
            ends_at=timeutils.aware(self.night, dt.time(5)),
        )
        self.login(self.prof_alice)
        self.slots = [
            slot for slot in availability.free_slots(self.alice, self.night)
            if timeutils.format_time(slot.starts_at) == "02:30"
        ]

    def page_of(self, slot):
        return plain(self.text(self.actions(self.alice, creneau=timeutils.to_local(slot.starts_at).isoformat())))

    def test_heures_precisees(self):
        summer, winter = self.slots
        page = self.page_of(summer)
        self.assertIn("Créneau libre, de 02:30 (heure d'été) à 02:00 (heure d'hiver) : proposé aux familles.", page)
        self.assertIn("à 02:30 (heure d'été)</h2>", page)
        self.assertNotIn("de 02:30 à 02:00", page)
        page = self.page_of(winter)
        self.assertIn("Créneau libre, de 02:30 (heure d'hiver) à 03:00 : proposé aux familles.", page)

    def test_heure_annoncee_seulement_si_preremplie(self):
        for slot in self.slots:
            page = self.page_of(slot)
            names = [name for name, _suffix, _hint in link_names(page)]
            with self.subTest(slot=slot.starts_at.isoformat()):
                self.assertIn("Ajouter une ouverture ponctuelle ce jour-là", names)
                self.assertIn("Ajouter une ouverture prioritaire ce jour-là", names)
                self.assertIn("Ajouter un créneau personnel ce jour-là", names)
                self.assertNotIn("à partir de 02:30", page)
                self.assertNotIn("personnel à 02:30", page)
                self.assertNotIn("debut=02:30", page)
                # Ici, c'est bien le changement d'heure qui empêche de fermer ce seul créneau.
                self.assertIn("Ce créneau tombe pendant le changement d'heure et ne peut pas être fermé seul.", page)

    def test_boutons_des_creneaux_de_la_journee(self):
        page = plain(self.text(self.actions(self.alice, jour=self.night.isoformat())))
        self.assertIn(">02:30 (heure d'été)</a>", page)
        self.assertIn(">02:30 (heure d'hiver)</a>", page)

    def test_heure_ordinaire_inchangee(self):
        slot = next(s for s in availability.free_slots(self.alice, self.night) if timeutils.format_time(s.starts_at)
                    == "04:00")
        page = self.page_of(slot)
        self.assertIn("Créneau libre, de 04:00 à 04:30 : proposé aux familles.", page)
        self.assertIn("Ajouter une ouverture ponctuelle à partir de 04:00", page)
        self.assertNotIn("heure d'été", page)


# ---------------------------------------------------------------------------
# 4. Petits textes de la fenêtre
# ---------------------------------------------------------------------------


class SingleAgendaTextsTests(Base):
    def test_professeur_d_un_seul_agenda_sur_un_autre_professeur(self):
        """Constat : « Choisissez l'agenda — Choisir l'agenda et le moment » sans aucun choix d'agenda."""
        self.login(self.prof_bruno)
        page = self.text(self.actions(self.alice, heure="10:00"))
        self.assertNotIn("Choisissez l'agenda", page)
        self.assertNotIn("Choisir l'agenda", page)
        self.assertIn('<h2 id="moment-title">Choisissez le moment</h2>', page)
        self.assertIn('<h3 id="moment-choice-title">Choisir le moment</h3>', page)
        self.assertIn("Vous pouvez voir les actions sur votre agenda :", page)
        # « Voir les actions » ouvre bien son agenda.
        response = self.client.get(
            reverse("staff:agenda_actions"), {"jour": self.day.isoformat(), "heure": "10:00", "choisir": "1"}
        )
        self.assertEqual(response.context["teacher"], self.bruno)

    def test_gestionnaire_d_un_seul_professeur(self):
        user = make_user(Role.MANAGER, all_teachers=False)
        user.perimeter.add(self.bruno)
        self.login(user)
        page = self.text(self.actions(self.alice, heure="10:00"))
        self.assertIn("Vous pouvez voir les actions sur l'agenda de Bruno Durand :", page)
        self.assertIn("Choisissez le moment", page)

    def test_fenetre_du_professeur_d_un_seul_agenda(self):
        self.login(self.prof_bruno)
        page = self.text(self.actions(self.alice, heure="10:00", fragment="1"))
        self.assertIn("Choisir le moment", page)
        self.assertIn("Vous pouvez voir les actions sur votre agenda :", page)

    def test_agent_de_plusieurs_agendas_inchange(self):
        self.login(self.manager)
        page = self.text(self.actions(None, heure="10:15"))
        self.assertIn("Choisissez l'agenda", page)
        self.assertIn("Choisir l'agenda et le moment", page)
        self.assertNotIn("Vous pouvez voir les actions sur", page)

    def test_rien_a_choisir_quand_les_actions_sont_affichees(self):
        self.login(self.prof_bruno)
        page = self.text(self.actions(self.bruno, heure="10:00"))
        self.assertIn("Choisir un autre moment", page)
        self.assertNotIn("Vous pouvez voir les actions sur", page)
