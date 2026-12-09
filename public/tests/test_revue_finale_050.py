"""Corrections après la revue finale de la 0.5.0 (site des familles).

- Page « merci » : un rendez-vous ordinaire qu'une ouverture prioritaire couvre après coup n'est pas présenté comme
  prioritaire.
- Résumé d'erreurs du formulaire : le lien de la question d'un créneau prioritaire mène au groupe de la question
  (`#id_priority_answer`), jamais à « # » (page autonome et version intégrée).
- Légende de l'étoile sous la bande des jours : une phrase complète.
"""

import datetime as dt
import re

from core.models import AvailabilityException
from public.forms import BookingForm
from public.tests.helpers import PublicTestCase


class PrioritaireApresCoupTests(PublicTestCase):
    def test_page_merci_d_un_rendez_vous_ordinaire(self):
        response = self.post_booking(self.slot(14))
        self.assertEqual(response.status_code, 302)
        start = self.slot(14)
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=1),
            priority=True, replace_hours=48,
        )
        page = self.client.get(response["Location"])
        self.assertNotShows(page, "Créneau prioritaire")
        self.assertNotShows(page, "Non renseignée")


class ResumeDErreursPrioritaireTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        self.prio = self.wednesday.replace(hour=10)
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=self.prio, ends_at=self.prio + dt.timedelta(hours=1),
            priority=True, replace_hours=48,
        )

    def summary_links(self, response):
        page = response.content.decode()
        summary = re.search(r'<div class="error-summary".*?</div>', page, re.S)
        self.assertIsNotNone(summary, "résumé d'erreurs absent")
        return re.findall(r'href="([^"]*)"', summary.group(0)), page

    def test_lien_vers_la_question(self):
        for prefix in ("", "/integre"):
            with self.subTest(espace=prefix or "public"):
                self.base = prefix
                response = self.post_booking(self.prio)
                self.assertEqual(response.status_code, 200)
                links, page = self.summary_links(response)
                self.assertIn("#id_priority_answer", links)
                self.assertNotIn("#", links)
                self.assertTrue(all(len(link) > 1 for link in links))
                # La cible existe et reçoit le focus (groupe focalisable par script).
                self.assertRegex(page, r'<fieldset[^>]*id="id_priority_answer"[^>]*tabindex="-1"')

    def test_error_list_du_formulaire(self):
        response = self.post_booking(self.prio)
        form = response.context["form"]
        self.assertIsInstance(form, BookingForm)
        targets = [target for target, _label, _message in form.error_list()]
        self.assertIn("id_priority_answer", targets)
        self.assertNotIn("", targets)


class LegendeDeLEtoileTests(PublicTestCase):
    def test_phrase_complete_et_etoile_dans_le_texte(self):
        from django.contrib.staticfiles import finders
        from django.template.loader import render_to_string

        html = render_to_string(
            "public/_day_legend.html", {"week_has_replaceable": True, "week_audience": "élèves en fin de cycle"}
        )
        self.assertIn("après l'étoile", html)
        self.assertIn("le nombre de créneaux déjà réservés, accessibles aux élèves en fin de cycle.", html)
        self.assertNotIn("sr-only", html)
        css = open(finders.find("resco/css/app.css"), encoding="utf-8").read()
        rule = css[css.index(".day-legend {"):]
        rule = rule[: rule.index("}")]
        self.assertNotIn("display:flex", rule)
