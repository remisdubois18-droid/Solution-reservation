"""Corrections après la revue finale de la 0.5.0 (Disponibilités).

L'aperçu « Voici ce que les familles peuvent réserver » signale les créneaux prioritaires comme les familles les
voient : la mention « Prioritaire » écrite (l'étoile est décorative), sur le jour et sur chaque créneau.
"""

import datetime as dt
import re
from html import unescape

from django.test import TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login
from core import timeutils
from core.models import AvailabilityException, StaffUser
from core.tests.factories import make_teacher, make_user, next_weekday


class ApercuPrioritaireTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Alice Martin", windows=((1, "09:00", "10:00"),))
        self.day = next_weekday(2, hour=14).date()
        start = timeutils.aware(self.day, dt.time(14, 0))
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=1),
            priority=True, replace_hours=48,
        )
        login(self.client, make_user(StaffUser.Role.MANAGER))

    def page(self, day):
        url = reverse("administration:availability")
        return unescape(self.client.get(url, {"prof": self.teacher.pk, "jour": day.isoformat()}).content.decode())

    def test_creneaux_du_jour_marques(self):
        page = self.page(self.day)
        items = re.findall(r"<li( class=\"is-priority\")?>(\d\d:\d\d)\u00a0–\u00a0\d\d:\d\d(.*?)</li>", page)
        self.assertEqual([(start, bool(cls)) for cls, start, _rest in items], [("14:00", True), ("14:30", True)])
        self.assertTrue(all("Prioritaire" in rest for _cls, _start, rest in items))
        # Étoile décorative : le mot suffit.
        self.assertRegex(items[0][2], r'<svg[^>]*aria-hidden="true"')

    def test_jour_marque_dans_le_calendrier(self):
        page = self.page(self.day)
        self.assertIn('<span class="calendar-flag is-priority">', page)
        day_link = re.search(
            r'<li class="calendar-day[^"]*">\s*<a href="[^"]*jour=%s[^"]*".*?</a>' % self.day.isoformat(), page, re.S
        ).group(0)
        self.assertIn("Prioritaire", day_link)

    def test_creneaux_ordinaires_sans_mention(self):
        tuesday = self.day - dt.timedelta(days=1)
        page = self.page(tuesday)
        section = page[page.index('id="creneaux-du-jour"'):]
        section = section[: section.index("</ul>")]
        self.assertIn("09:00", section)
        self.assertNotIn("Prioritaire", section)
