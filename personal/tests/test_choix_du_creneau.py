"""Lien personnel : même bande des jours et mêmes groupes de créneaux que la réservation en ligne (audit du 27 novembre
2026, point 1), messages qui ne disent pas « envoyé » d'un e-mail encore dans la file (point 2).

« Déplacer mon rendez-vous » et « Choisir un autre créneau » affichaient « Uniquement les créneaux disponibles »
au-dessus d'un créneau déjà réservé : la case du jour, la phrase lue et la liste des horaires comptent désormais la même
chose, en deux groupes quand il le faut. Heure figée (core.timeutils.now) : le lundi de la semaine du rendez-vous, 9 h.
"""

import datetime as dt
import re
from html import unescape
from unittest import mock
from urllib.parse import urlencode

from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException, Booking
from core.services import tokens
from core.services.booking import StudentInput, create_booking
from personal.tests.helpers import PersonalTestCase, messages_of


def text_of(response):
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", response.content.decode("utf-8"), flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).replace(" ", " ").strip()


class PersonalDayGroupsTests(PersonalTestCase):
    """Rendez-vous le mardi à 14 h (horaires : mardi 14 h-17 h, mercredi 10 h-12 h). Jeudi : ouverture prioritaire de
    10 h à 10 h 30, déjà réservée avec « Non »."""

    def setUp(self):
        super().setUp()
        monday = timeutils.to_local(self.start).date() - dt.timedelta(days=1)
        patcher = mock.patch.object(timeutils, "now", return_value=timeutils.aware(monday, dt.time(9, 0)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wednesday = self.start + dt.timedelta(days=1)
        self.thursday = (self.start + dt.timedelta(days=2)).replace(hour=10)
        AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="open",
            starts_at=self.thursday,
            ends_at=self.thursday + dt.timedelta(minutes=30),
            priority=True,
            priority_reason="élèves en fin de cycle",
            replace_hours=48,
        )
        self.other, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.thursday,
            student=StudentInput("Durand", "Hugo", "non@example.invalid", "Piano"),
            priority_answer="no",
        )

    def move_page(self, day):
        self.login_as_family()
        return self.client.get(reverse("personal:move"), {"jour": day.date().isoformat(), "ref": self.booking.reference})

    def test_deplacement_jour_sans_creneau_libre(self):
        response = self.move_page(self.thursday)
        text = text_of(response)
        self.assertIn(
            "aucun créneau libre, 1 créneau déjà réservé, accessible aux élèves en fin de cycle", text
        )
        self.assertIn("Aucun créneau libre ce jour-là", text)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves en fin de cycle", text)
        self.assertIn("Possible seulement si l'élève fait partie des élèves en fin de cycle", text)
        self.assertNotIn("Uniquement les créneaux", text)
        # Lien vers le jour libre le plus proche (mercredi), avec la référence du rendez-vous.
        wednesday = timeutils.format_day(self.wednesday.date())
        self.assertIn(f"Voir le {wednesday} : 4 créneaux libres", text)
        self.assertIn(f"jour={self.wednesday.date().isoformat()}", response.content.decode())

    def test_deplacement_jour_tout_libre(self):
        text = text_of(self.move_page(self.wednesday))
        self.assertIn("Uniquement les créneaux libres", text)
        self.assertNotIn("Aucun créneau libre ce jour-là", text)
        self.assertIn(f"{timeutils.format_day(self.wednesday.date())}, 4 créneaux libres", text)

    def test_deplacement_par_defaut_sur_un_jour_libre(self):
        self.login_as_family()
        response = self.client.get(reverse("personal:move"), {"ref": self.booking.reference})
        # Mardi : 5 créneaux libres (le rendez-vous actuel n'est pas proposé) ; jamais le jeudi « Déjà réservé ».
        self.assertEqual(response.context["selected_day"], self.start.date())

    def test_choisir_un_autre_creneau_meme_presentation(self):
        replaced, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.thursday,
            student=StudentInput("Petit", "Zoé", "oui@example.invalid", "Piano"),
            priority_answer="yes",
        )
        self.other.refresh_from_db()
        self.assertEqual(self.other.replaced_by, replaced)
        # Le jeudi n'a plus de créneau du tout ; un autre rendez-vous « Non » rend le mercredi 10 h mixte.
        AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="open",
            starts_at=self.wednesday.replace(hour=10),
            ends_at=self.wednesday.replace(hour=10, minute=30),
            priority=True,
            replace_hours=48,
        )
        create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.wednesday.replace(hour=10),
            student=StudentInput("Roux", "Max", "non2@example.invalid", "Piano"),
            priority_answer="no",
        )
        token = tokens.issue_link(self.other)
        self.client.get(reverse("personal:open", kwargs={"token": token}))
        query = urlencode({"ref": self.other.reference, "jour": self.wednesday.date().isoformat()})
        text = text_of(self.client.get(f"{reverse('personal:choose')}?{query}"))
        self.assertIn(
            "3 créneaux libres, 1 créneau déjà réservé, accessible aux élèves qui préparent un examen", text
        )
        self.assertIn("3 créneaux libres", text)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves qui préparent un examen", text)
        self.assertNotIn("Uniquement les créneaux", text)


class QueuedEmailMessagesTests(PersonalTestCase):
    """Après un déplacement ou une confirmation, l'e-mail part par la file : « va vous être envoyé »."""

    def test_deplacement(self):
        self.login_as_family()
        target = self.start + dt.timedelta(hours=1)
        response = self.client.post(
            reverse("personal:move_confirm"),
            {"creneau": target.isoformat(), "version": self.booking.version, "reference": self.booking.reference},
            follow=True,
        )
        text = " ".join(messages_of(response))
        self.assertIn("Un e-mail de confirmation va vous être envoyé.", text)
        self.assertNotIn("a été envoyé", text)

    def test_confirmation_depuis_le_lien(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(minutes=30), source="public"
        )
        self.login_as_family()
        response = self.client.post(reverse("personal:confirm"), {"reference": self.booking.reference}, follow=True)
        text = " ".join(messages_of(response))
        self.assertIn("Votre réservation est confirmée. Un e-mail de confirmation va vous être envoyé", text)
        self.assertNotIn("a été envoyé", text)
