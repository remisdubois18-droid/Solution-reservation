"""Corrections après la revue finale de la 0.5.0 (lien personnel).

Déplacement vers un créneau prioritaire, ou « Choisir un autre créneau », envoyé sans répondre à la question :
l'erreur s'affiche aussi DANS la question (groupe marqué en erreur, relié au message par aria-describedby), et le titre
de la page commence par « Erreur : ». Le bandeau d'erreur reste.
"""

import datetime as dt
import re
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from personal.tests.helpers import messages_of
from personal.tests.test_creneaux_prioritaires import PriorityPersonalBase

MESSAGE = "Répondez à la question posée pour ce créneau prioritaire"


class QuestionEnErreurMixin:
    def assert_question_in_error(self, response):
        page = self.text(response)
        self.assertRegex(page, r"<title>Erreur : ")
        fieldset = re.search(r'<fieldset class="priority-question[^"]*"[^>]*>', page).group(0)
        self.assertIn("has-error", fieldset)
        self.assertIn("erreur-priority_answer", fieldset)
        self.assertRegex(page, r'<p class="field-error" id="erreur-priority_answer">.*' + MESSAGE)

    def assert_question_without_error(self, response):
        page = self.text(response)
        self.assertNotRegex(page, r"<title>Erreur")
        self.assertNotIn('id="erreur-priority_answer"', page)


class DeplacementSansReponseTests(QuestionEnErreurMixin, PriorityPersonalBase):
    def post_move(self, starts_at, **extra):
        data = {"creneau": starts_at.isoformat(), "version": self.booking.version, "reference": self.booking.reference}
        data.update(extra)
        return self.client.post(reverse("personal:move_confirm"), data)

    def test_erreur_dans_la_question(self):
        self.login_as_family()
        response = self.post_move(self.wednesday)
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response["Location"]).query)
        self.assertEqual(query["erreur"], ["reponse"])
        page = self.client.get(response["Location"])
        self.assertIn(MESSAGE, " ".join(messages_of(page)))  # le bandeau reste
        self.assert_question_in_error(page)
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_premier_affichage_sans_erreur(self):
        self.login_as_family()
        url = reverse("personal:move_confirm") + f"?creneau={self.wednesday.isoformat()}&ref={self.booking.reference}"
        self.assert_question_without_error(self.client.get(url.replace("+", "%2B")))

    def test_creneau_ordinaire_ignore_le_parametre(self):
        self.login_as_family()
        ordinary = self.start + dt.timedelta(hours=1)
        response = self.client.get(
            reverse("personal:move_confirm"),
            {"creneau": ordinary.isoformat(), "ref": self.booking.reference, "erreur": "reponse"},
        )
        self.assertEqual(response.status_code, 200)
        self.assert_question_without_error(response)


class ChoisirSansReponseTests(QuestionEnErreurMixin, PriorityPersonalBase):
    def setUp(self):
        super().setUp()
        self.old = self.book("non@example.invalid", "no")
        self.new = self.book("oui@example.invalid", "yes")
        self.old.refresh_from_db()
        self.open_booking_link(self.old)

    def test_erreur_dans_la_question(self):
        slot = self.wednesday + dt.timedelta(minutes=30)
        response = self.client.post(
            reverse("personal:choose"), {"creneau": slot.isoformat(), "reference": self.old.reference}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("erreur=reponse", response["Location"])
        self.assertTrue(response["Location"].endswith("#confirmer"))
        page = self.client.get(response["Location"])
        self.assert_question_in_error(page)

    def test_premier_affichage_sans_erreur(self):
        slot = self.wednesday + dt.timedelta(minutes=30)
        response = self.client.get(reverse("personal:choose"), {"ref": self.old.reference, "creneau": slot.isoformat()})
        self.assert_question_without_error(response)
