"""Parcours complets SANS JavaScript : on suit les liens et on remplit les formulaires de la page, comme un navigateur.

Ces tests vérifient le câblage (liens, champs cachés, adresse de retour) que les tests unitaires
des vues ne voient pas : une page qui oublie un champ caché fonctionne en test mais pas en vrai.
"""

import datetime as dt
import re
from html import unescape
from html.parser import HTMLParser

from core import timeutils
from core.models import Booking
from staff.tests.helpers import ActionTestCase


class Page(HTMLParser):
    """Liens et formulaires d'une page HTML."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.links = []  # (classes, href, texte)
        self.forms = []
        self._form = None
        self._link = None
        self._select = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and "href" in attrs:
            self._link = [attrs.get("class", ""), attrs["href"], ""]
            self.links.append(self._link)
        if tag == "form":
            self._form = {"action": attrs.get("action", ""), "method": attrs.get("method", "get").lower(), "fields": []}
            self.forms.append(self._form)
        if self._form is None:
            return
        if tag == "input":
            kind = attrs.get("type", "text")
            if kind in ("submit", "button"):
                return
            if kind in ("checkbox", "radio") and "checked" not in attrs:
                self._form["fields"].append((attrs.get("name"), None, kind, attrs.get("value", "on")))
                return
            self._form["fields"].append(
                (attrs.get("name"), attrs.get("value", "on" if kind == "checkbox" else ""), kind, None)
            )
        if tag == "select":
            self._select = {"name": attrs.get("name"), "value": None}
        if tag == "option" and self._select is not None:
            if self._select["value"] is None or "selected" in attrs:
                self._select["value"] = attrs.get("value", "")
        if tag == "textarea":
            self._form["fields"].append((attrs.get("name"), "", "textarea", None))

    def handle_endtag(self, tag):
        if tag == "a":
            self._link = None
        if tag == "select" and self._select is not None and self._form is not None:
            self._form["fields"].append((self._select["name"], self._select["value"] or "", "select", None))
            self._select = None
        if tag == "form":
            self._form = None

    def handle_data(self, data):
        if self._link is not None:
            self._link[2] += data

    def link(self, containing):
        for _classes, href, text in self.links:
            if containing in href:
                return unescape(href)
        raise AssertionError(f"aucun lien contenant {containing!r} parmi {[link[1] for link in self.links][:40]}")

    def form(self, action_contains, method="post"):
        for form in self.forms:
            if action_contains in form["action"] and form["method"] == method:
                return form
        raise AssertionError(f"aucun formulaire {method} {action_contains!r} parmi {[f['action'] for f in self.forms]}")


def form_data(form, **overrides):
    """Données qu'enverrait le navigateur : champs cochés ou remplis, plus les valeurs imposées."""
    data = {}
    for name, value, kind, _checkable_value in form["fields"]:
        if name and value is not None and kind not in ("radio",):
            data[name] = value
    data.update(overrides)
    return data


class NavigationTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)
        self.b = self.future_booking(self.alice, minutes=60)
        self.day = timeutils.to_local(self.b.starts_at).date()
        self.monday = timeutils.monday_of(self.day)
        self.agenda_url = self.url("staff:agenda", semaine=self.monday.isoformat(), prof=self.alice.pk)

    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return Page(response.content.decode())

    def submit(self, form, **overrides):
        action = unescape(form["action"]) or self.agenda_url
        return self.client.post(action, form_data(form, **overrides))

    def test_agenda_vers_detail_puis_annulation_et_retour_a_l_agenda(self):
        agenda = self.page(self.agenda_url)
        detail_url = agenda.link(f"/gestion/reservations/{self.b.pk}/")
        detail = self.page(detail_url)
        cancel = self.page(detail.link("/annuler/"))
        form = cancel.form("/annuler/")
        response = self.submit(form, motif="Absence du professeur")
        # Retour à la même semaine de l'agenda, avec le même filtre.
        self.assertRedirects(response, self.agenda_url, fetch_redirect_response=False)
        self.assertEqual(self.refresh(self.b).status, Booking.Status.CANCELLED)
        after = self.client.get(response["Location"])
        self.assertContains(after, "Le rendez-vous a été annulé")
        # La semaine ne compte plus de rendez-vous ; son créneau est de nouveau dessiné comme libre (agenda d'un seul
        # professeur : créneaux libres proposés aux familles).
        self.assertContains(after, "0 rendez-vous affiché")
        self.assertNotContains(after, f"/gestion/reservations/{self.b.pk}/")

    def test_agenda_vers_deplacement(self):
        detail = self.page(self.page(self.agenda_url).link(f"/gestion/reservations/{self.b.pk}/"))
        move_url = detail.link("/deplacer/")
        move = self.page(move_url)
        form = move.form("/deplacer/")
        # Le formulaire de déplacement porte le professeur, le jour, la version et l'adresse de retour.
        names = {name for name, *_ in form["fields"]}
        self.assertTrue({"csrfmiddlewaretoken", "version", "prof", "jour", "next"} <= names)
        slot = re.search(r'name="creneau" value="([^"]+)"', self.client.get(move_url).content.decode()).group(1)
        response = self.submit(form, creneau=slot)
        self.assertRedirects(response, self.agenda_url, fetch_redirect_response=False)
        moved = self.refresh(self.b)
        self.assertEqual(
            moved.starts_at.isoformat(), dt.datetime.fromisoformat(slot).astimezone(dt.timezone.utc).isoformat()
        )
        self.assertEqual(moved.version, 2)

    def test_changement_de_jour_dans_le_deplacement_conserve_le_contexte(self):
        detail = self.page(self.page(self.agenda_url).link(f"/gestion/reservations/{self.b.pk}/"))
        move = self.page(detail.link("/deplacer/"))
        # Le lien d'un autre jour de la semaine garde le professeur et l'adresse de retour.
        other_day_link = next(href for _c, href, _t in move.links if "jour=" in href and "/deplacer/" in href)
        other_day_link = unescape(other_day_link)
        self.assertIn(f"prof={self.alice.pk}", other_day_link)
        self.assertIn("next=", other_day_link)
        self.assertEqual(self.client.get(other_day_link).status_code, 200)

    def test_agenda_vers_modification(self):
        detail = self.page(self.page(self.agenda_url).link(f"/gestion/reservations/{self.b.pk}/"))
        edit = self.page(detail.link("/modifier/"))
        form = edit.form("/modifier/")
        response = self.submit(form, student_last_name="Nouveaunom")
        self.assertRedirects(response, self.agenda_url, fetch_redirect_response=False)
        self.assertEqual(self.refresh(self.b).student_last_name, "Nouveaunom")

    def test_liste_vers_detail_puis_presence_et_retour_a_la_liste(self):
        past = self.past_booking(self.alice)
        list_url = self.url("staff:bookings", du="", au="", statut="a_renseigner")
        listing = self.page(list_url)
        detail = self.page(listing.link(f"/gestion/reservations/{past.pk}/"))
        form = detail.form("/presence/")
        response = self.client.post(unescape(form["action"]), form_data(form, statut="attended"))
        self.assertRedirects(response, list_url, fetch_redirect_response=False)
        self.assertEqual(self.refresh(past).status, Booking.Status.ATTENDED)

    def test_fragment_puis_presence_dans_la_boite_de_dialogue(self):
        past = self.past_booking(self.alice)
        week = timeutils.monday_of(timeutils.to_local(past.starts_at).date())
        agenda_url = self.url("staff:agenda", semaine=week.isoformat(), prof=self.alice.pk)
        link = self.page(agenda_url).link(f"/gestion/reservations/{past.pk}/")
        fragment = Page(self.client.get(link + "&fragment=1").content.decode())
        form = fragment.form("/presence/")
        response = self.client.post(unescape(form["action"]), form_data(form, statut="absent"))
        self.assertRedirects(response, agenda_url, fetch_redirect_response=False)
        self.assertEqual(self.refresh(past).status, Booking.Status.ABSENT)

    def test_agenda_vers_saisie_d_un_rendez_vous(self):
        agenda = self.page(self.agenda_url)
        create_url = agenda.link("/reservations/nouveau/")
        create = self.page(create_url)
        # Choix du jour avec le formulaire de recherche (GET) : le professeur est conservé.
        search = create.form("/reservations/nouveau/", method="get")
        data = form_data(search, jour=self.day.isoformat())
        self.assertEqual(data["prof"], str(self.alice.pk))
        self.assertIn("next", data)
        page = Page(self.client.get(unescape(search["action"]), data).content.decode())
        form = page.form("/reservations/nouveau/")
        html = self.client.get(unescape(search["action"]), data).content.decode()
        slot = re.search(r'name="creneau" value="([^"]+)"', html).group(1)
        response = self.client.post(
            unescape(form["action"]),
            form_data(
                form,
                creneau=slot,
                student_last_name="Nouvel",
                student_first_name="Eleve",
                email="nouvel.eleve@example.fr",
                instrument="Flûte",
            ),
        )
        created = Booking.objects.get(student_last_name="Nouvel")
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"/gestion/reservations/{created.pk}/", response["Location"])
        # Le détail du rendez-vous créé garde le retour vers l'agenda.
        detail = self.client.get(response["Location"])
        self.assertContains(detail, "Retour à l&#x27;agenda")
