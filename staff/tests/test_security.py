"""Sécurité transverse : connexion, CSRF, GET sans effet, redirections, CSP, limitation de débit (ENF-04)."""

import datetime as dt
import re
from pathlib import Path
from unittest import mock

from django.test import Client

from core import timeutils
from core.models import Booking, OutboundEmail
from staff.tests.helpers import FAMILY_EMAIL, ActionTestCase, StaffTestCase

STAFF_DIR = Path(__file__).resolve().parent.parent

EVIL_ADDRESSES = [
    "https://evil.example/",
    "http://evil.example/gestion/agenda",
    "//evil.example/gestion/",
    "///evil.example",
    "/\\evil.example",
    "\\\\evil.example",
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "/gestion/../../evil",
    "/gestion/%2e%2e/evil",
    "/gestion/./../evil",
    "/gestion//evil.example",
    "/evil",
    "\r\nLocation: https://evil.example",
]


class AccessTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking()
        self.urls = [
            self.url("staff:home"),
            self.url("staff:agenda"),
            self.url("staff:bookings"),
            self.url("staff:booking_create"),
            self.url("staff:booking_detail", self.b.pk),
            self.url("staff:booking_detail", self.b.pk, fragment="1"),
            self.url("staff:booking_edit", self.b.pk),
            self.url("staff:booking_move", self.b.pk),
            self.url("staff:booking_cancel", self.b.pk),
            self.url("staff:booking_attendance", self.b.pk),
            self.url("staff:booking_link", self.b.pk),
            self.url("staff:notifications"),
        ]

    def test_visiteur_anonyme_renvoye_vers_la_connexion(self):
        client = Client()
        for url in self.urls:
            response = client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(response["Location"].startswith(self.url("accounts:login")), url)
            response = client.post(url, {"version": 1})
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(response["Location"].startswith(self.url("accounts:login")), url)

    def test_sans_double_authentification_pas_d_acces(self):
        self.client.force_login(self.admin)  # mot de passe seul : la double authentification manque
        before = self.snapshot(self.b)
        for url in self.urls:
            response = self.client.post(url, {"version": self.b.version, "motif": "x", "statut": "absent"})
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(response["Location"].startswith(self.url("accounts:login")), url)
            self.client.force_login(self.admin)
        self.assertUnchanged(self.b, before)

    def test_compte_desactive_sans_acces(self):
        self.login(self.admin)
        self.admin.is_active = False
        self.admin.save()
        response = self.client.get(self.url("staff:agenda"))
        self.assertEqual(response.status_code, 302)

    def test_les_pages_ne_sont_pas_mises_en_cache(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:booking_detail", self.b.pk))
        self.assertEqual(response["Cache-Control"], "no-store")


class CsrfTests(ActionTestCase):
    """Chaque POST exige le jeton CSRF ; sans lui, rien ne change."""

    def setUp(self):
        super().setUp()
        self.b = self.past_booking(self.alice)
        self.strict = Client(enforce_csrf_checks=True)
        self.login(self.admin, client=self.strict)

    def test_aucun_post_sans_jeton(self):
        before = self.snapshot(self.b)
        calls = [
            (
                "staff:booking_edit",
                (self.b.pk,),
                {"student_last_name": "X", "student_first_name": "Y", "instrument": "Z"},
            ),
            ("staff:booking_move", (self.b.pk,), {"prof": self.alice.pk, "creneau": "2035-03-06T10:00:00+01:00"}),
            ("staff:booking_cancel", (self.b.pk,), {"prevenir": "on", "motif": "Professeur absent"}),
            ("staff:booking_attendance", (self.b.pk,), {"statut": "attended"}),
            ("staff:booking_link", (self.b.pk,), {"nouveau_lien": "on"}),
            ("staff:booking_create", (), {"prof": self.alice.pk, "creneau": "2035-03-06T10:00:00+01:00"}),
            ("staff:notifications", (), {"notification_email": "x@example.invalid"}),
        ]
        for name, args, data in calls:
            response = self.strict.post(self.url(name, *args), dict(data, version=self.b.version))
            self.assertEqual(response.status_code, 403, name)
        self.assertUnchanged(self.b, before)
        self.assertEqual(Booking.objects.count(), 1)

    def test_jeton_invalide_refuse(self):
        before = self.snapshot(self.b)
        response = self.strict.post(
            self.url("staff:booking_attendance", self.b.pk),
            {"version": self.b.version, "statut": "attended", "csrfmiddlewaretoken": "faux" * 16},
        )
        self.assertEqual(response.status_code, 403)
        self.assertUnchanged(self.b, before)

    def token_of(self, html):
        match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html)
        self.assertIsNotNone(match, "jeton CSRF absent du formulaire")
        return match.group(1)

    def test_avec_le_jeton_du_formulaire_l_action_reussit(self):
        page = self.strict.get(self.url("staff:booking_cancel", self.b.pk))
        token = self.token_of(page.content.decode())
        response = self.strict.post(
            self.url("staff:booking_cancel", self.b.pk),
            {"version": self.b.version, "prevenir": "on", "motif": "Professeur absent", "csrfmiddlewaretoken": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.b).status, Booking.Status.CANCELLED)

    def test_le_fragment_de_dialogue_porte_aussi_un_jeton(self):
        page = self.strict.get(self.url("staff:booking_detail", self.b.pk, fragment="1"))
        token = self.token_of(page.content.decode())
        response = self.strict.post(
            self.url("staff:booking_attendance", self.b.pk),
            {"version": self.b.version, "statut": "absent", "csrfmiddlewaretoken": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.b).status, Booking.Status.ABSENT)

    def test_tous_les_formulaires_post_ont_un_jeton(self):
        future = self.future_booking(self.alice, weeks_ahead=2)
        day = timeutils.to_local(future.starts_at).date().isoformat()
        pages = [
            self.url("staff:booking_detail", self.b.pk),
            self.url("staff:booking_detail", self.b.pk, fragment="1"),
            self.url("staff:booking_edit", future.pk),
            self.url("staff:booking_move", future.pk),
            self.url("staff:booking_cancel", future.pk),
            self.url("staff:booking_link", future.pk),
            self.url("staff:booking_create", prof=self.alice.pk, jour=day),
        ]
        for url in pages:
            html = self.strict.get(url).content.decode()
            forms = re.findall(r"<form\b[^>]*>.*?</form>", html, flags=re.S)
            for form in forms:
                if re.search(r'method="post"', form, flags=re.I):
                    self.assertIn("csrfmiddlewaretoken", form, url)
            self.assertTrue(any('method="post"' in f for f in forms), url)

    def test_les_formulaires_de_filtre_sont_en_get(self):
        for name in ("staff:agenda", "staff:bookings"):
            html = self.strict.get(self.url(name)).content.decode()
            filter_forms = re.findall(r"<form\b[^>]*(?:agenda-options|filter-bar)[^>]*>", html)
            self.assertTrue(filter_forms, name)
            for form in filter_forms:
                self.assertIn('method="get"', form)


class GetSansEffetTests(ActionTestCase):
    def test_aucune_page_ne_modifie_quoi_que_ce_soit_en_get(self):
        b = self.past_booking(self.alice)
        before = self.snapshot(b)
        count = Booking.objects.count()
        emails = OutboundEmail.objects.count()
        self.login(self.admin)
        params = {
            "statut": "attended",
            "nouveau_lien": "on",
            "prevenir": "on",
            "motif": "x",
            "creneau": timeutils.aware(timeutils.local_today() + dt.timedelta(days=9), dt.time(10, 0)).isoformat(),
            "prof": self.alice.pk,
            "version": b.version,
        }
        for name in (
            "staff:booking_detail",
            "staff:booking_edit",
            "staff:booking_move",
            "staff:booking_cancel",
            "staff:booking_attendance",
            "staff:booking_link",
        ):
            self.client.get(self.url(name, b.pk), params)
            self.client.get(self.url(name, b.pk), dict(params, fragment="1"))
        for name in ("staff:booking_create", "staff:bookings", "staff:agenda", "staff:notifications"):
            self.client.get(self.url(name), params)
        self.assertUnchanged(b, before)
        self.assertEqual(Booking.objects.count(), count)
        self.assertEqual(OutboundEmail.objects.count(), emails)

    def test_methodes_non_prevues(self):
        b = self.future_booking()
        self.login(self.admin)
        for method in ("put", "patch", "delete"):
            for name in ("staff:booking_detail", "staff:booking_edit", "staff:booking_cancel"):
                response = getattr(self.client, method)(self.url(name, b.pk))
                self.assertEqual(response.status_code, 405, (method, name))
        self.assertEqual(self.client.post(self.url("staff:booking_detail", b.pk)).status_code, 405)
        self.assertEqual(self.client.post(self.url("staff:agenda")).status_code, 405)
        self.assertEqual(self.client.post(self.url("staff:bookings")).status_code, 405)


class RedirectionsTests(ActionTestCase):
    """Le paramètre « next » ne doit jamais permettre de quitter l'espace agents."""

    def run_actions(self, nxt):
        """Exécute une action de chaque type sur des rendez-vous neufs, avec l'adresse de retour `nxt`."""
        self.round = getattr(self, "round", 0) + 1
        n = self.round
        past_a = self.booking(self.alice, timeutils.now() - dt.timedelta(days=3, hours=2 * n))
        past_b = self.booking(self.alice, timeutils.now() - dt.timedelta(days=40, hours=2 * n))
        future = self.future_booking(self.alice, weeks_ahead=2 + n, hour=9)
        future_b = self.future_booking(self.alice, weeks_ahead=2 + n, hour=10)
        future_c = self.future_booking(self.alice, weeks_ahead=2 + n, hour=11)
        day = timeutils.to_local(future_c.starts_at).date()
        return [
            self.post("staff:booking_attendance", past_a, statut="attended", next=nxt),
            self.post("staff:booking_attendance", past_b, statut="absent", next=nxt),
            self.post(
                "staff:booking_edit",
                future,
                student_last_name="A",
                student_first_name="B",
                instrument="C",
                email=FAMILY_EMAIL,
                next=nxt,
            ),
            self.post("staff:booking_cancel", future_b, motif="Professeur absent", prevenir="on", next=nxt),
            self.post(
                "staff:booking_move",
                future_c,
                prof=self.alice.pk,
                creneau=timeutils.aware(day, dt.time(14, 0)).isoformat(),
                next=nxt,
            ),
        ]

    def test_adresses_malveillantes_remplacees_par_le_detail(self):
        self.login(self.admin)
        for evil in EVIL_ADDRESSES:
            for response in self.run_actions(evil):
                self.assertEqual(response.status_code, 302, evil)
                location = response["Location"]
                self.assertNotIn("evil", location, evil)
                self.assertTrue(location.startswith("/gestion/reservations/"), (evil, location))
                self.assertNotIn("\n", location)

    def test_adresse_interne_valide_acceptee(self):
        self.login(self.admin)
        good = "/gestion/agenda?semaine=2035-03-05&prof=1&vue=liste"
        for response in self.run_actions(good):
            self.assertEqual(response["Location"], good)

    def test_adresse_de_retour_dans_les_liens_de_la_page(self):
        b = self.future_booking()
        self.login(self.admin)
        response = self.client.get(
            self.url("staff:booking_detail", b.pk, next="/gestion/agenda?semaine=2035-03-05&prof=")
        )
        html = self.html(response)
        self.assertIn("next=%2Fgestion%2Fagenda%3Fsemaine%3D2035-03-05%26prof%3D", html)
        for evil in EVIL_ADDRESSES:
            html = self.html(self.client.get(self.url("staff:booking_detail", b.pk, next=evil)))
            self.assertNotIn("evil.example", html, evil)
            self.assertNotIn("javascript:", html, evil)

    def test_next_dans_la_page_d_action_reste_valide(self):
        b = self.future_booking()
        self.login(self.admin)
        for name in ("staff:booking_edit", "staff:booking_cancel", "staff:booking_move", "staff:booking_link"):
            html = self.html(self.client.get(self.url(name, b.pk, next="//evil.example")))
            self.assertNotIn("evil.example", html, name)


class LimitationTests(ActionTestCase):
    def test_trop_d_actions_en_peu_de_temps(self):
        b = self.past_booking(self.alice)
        self.login(self.admin)
        with mock.patch.dict("staff.common.LIMITS", {"write": 2}):
            statuses = []
            for status in ("attended", "absent", "attended", "absent"):
                fresh = self.refresh(b)
                statuses.append(self.post("staff:booking_attendance", fresh, statut=status).status_code)
        self.assertEqual(statuses, [302, 302, 429, 429])
        response = self.post("staff:booking_attendance", self.refresh(b), statut="attended")
        self.assertEqual(
            response.status_code, 302
        )  # limite normale de nouveau : le compteur de test est vide plus tard

    def test_la_page_429_est_explicite(self):
        b = self.past_booking(self.alice)
        self.login(self.admin)
        with mock.patch.dict("staff.common.LIMITS", {"write": 0}):
            response = self.post("staff:booking_attendance", b, statut="attended")
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Trop d&#x27;actions en peu de temps", status_code=429)
        self.assertIn("Retry-After", response)
        self.assertEqual(self.refresh(b).status, Booking.Status.CONFIRMED)

    def test_la_limite_est_par_agent(self):
        a = self.past_booking(self.alice)
        with mock.patch.dict("staff.common.LIMITS", {"write": 1}):
            self.login(self.admin)
            self.assertEqual(self.post("staff:booking_attendance", a, statut="attended").status_code, 302)
            self.assertEqual(self.post("staff:booking_attendance", self.refresh(a), statut="absent").status_code, 429)
            self.login(self.manager)
            self.assertEqual(self.post("staff:booking_attendance", self.refresh(a), statut="absent").status_code, 302)


class ContenuStatiqueTests(StaffTestCase):
    """Politique de sécurité du contenu (CSP) : pas de script ni de style dans les pages."""

    def pages(self):
        b = self.future_booking(student_last_name="<b>x</b>")
        past = self.past_booking()
        day = timeutils.to_local(b.starts_at).date().isoformat()
        monday = timeutils.monday_of(timeutils.to_local(b.starts_at).date()).isoformat()
        return [
            self.url("staff:agenda", semaine=monday, prof="", annules="1"),
            self.url("staff:agenda", semaine=monday, prof="", vue="liste"),
            self.url("staff:bookings", du="", au=""),
            self.url("staff:booking_detail", b.pk),
            self.url("staff:booking_detail", b.pk, fragment="1"),
            self.url("staff:booking_detail", past.pk),
            self.url("staff:booking_edit", b.pk),
            self.url("staff:booking_move", b.pk, jour=day),
            self.url("staff:booking_cancel", b.pk),
            self.url("staff:booking_link", b.pk),
            self.url("staff:booking_create", prof=self.alice.pk, jour=day),
            self.url("staff:notifications"),
        ]

    def test_pas_de_script_ni_de_style_en_ligne(self):
        self.login(self.admin)
        for url in self.pages():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            html = self.html(response)
            for script in re.findall(r"<script\b[^>]*>", html):
                self.assertRegex(script, r'src="/static/', url)
            for match in re.finditer(r"<script\b[^>]*>(.*?)</script>", html, flags=re.S):
                self.assertEqual(match.group(1).strip(), "", url)
            self.assertNotIn("<style", html, url)
            self.assertNotRegex(html, r"\son[a-z]+\s*=", url)
            self.assertNotIn("javascript:", html, url)
            self.assertNotRegex(html, r"<link[^>]+stylesheet[^>]+href=\"https?:", url)

    def test_les_feuilles_et_scripts_du_module_sont_des_fichiers_statiques(self):
        self.login(self.admin)
        html = self.html(self.client.get(self.url("staff:agenda")))
        self.assertIn('href="/static/staff/staff.css"', html)
        self.assertIn('src="/static/staff/staff.js"', html)
        self.assertIn('src="/static/staff/agenda.js"', html)
        for name in ("staff.css", "staff.js", "agenda.js"):
            self.assertTrue((STAFF_DIR / "static" / "staff" / name).is_file(), name)

    def test_en_tete_csp_present_et_stricte(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:agenda"))
        policy = response["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("unsafe-inline", policy.replace("style-src-attr 'unsafe-inline'", ""))
        self.assertIn("frame-ancestors 'none'", policy)

    def test_aucun_contournement_de_l_echappement_dans_le_code(self):
        # Pas de |safe, mark_safe, autoescape off : les textes saisis restent toujours échappés.
        for path in list((STAFF_DIR / "templates").rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"\|\s*safe\b", path.name)
            self.assertNotIn("autoescape off", text, path.name)
        for path in STAFF_DIR.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("mark_safe", text, path.name)
            self.assertNotIn("|safe", text, path.name)

    def test_le_javascript_ne_construit_pas_de_html_a_partir_de_donnees(self):
        script = (STAFF_DIR / "static" / "staff" / "agenda.js").read_text(encoding="utf-8")
        for forbidden in (
            "eval(",
            "new Function",
            "document.write",
            "insertAdjacentHTML",
            "localStorage",
            "XMLHttpRequest",
        ):
            self.assertNotIn(forbidden, script)
        # Le seul innerHTML reçoit le contenu rendu (et échappé) par le serveur.
        self.assertEqual(script.count("innerHTML"), 2)
        self.assertIn("fragment", script)
        self.assertIn("showModal", script)
        self.assertIn("credentials: 'same-origin'", script)


class AdresseDeRetourTests(StaffTestCase):
    """staff.links.safe_next_url, testé directement."""

    def check(self, value):
        from django.test import RequestFactory

        from staff.links import safe_next_url

        return safe_next_url(RequestFactory().get("/gestion/agenda"), value)

    def test_adresses_acceptees(self):
        for good in (
            "/gestion/agenda",
            "/gestion/agenda?semaine=2035-03-05&prof=1",
            "/gestion/reservations?q=l%C3%A9a&page=2",
            "/gestion/reservations/12/",
        ):
            self.assertEqual(self.check(good), good)

    def test_adresses_refusees(self):
        for bad in (
            None,
            "",
            "agenda",
            "/",
            "/accueil",
            "/gestion",
            "https://testserver/gestion/agenda",
            "//testserver/gestion/agenda",
            "/gestion/../admin",
            "/gestion/%2e%2e/admin",
            "/gestion/%2E%2E/admin",
            "/gestion//agenda",
            "/gestion/agenda\x00",
            "/gestion/agenda\n",
            "/gestion/\tagenda",
            "/gestion/\\agenda",
            "/gestion/" + "a" * 700,
        ):
            self.assertEqual(self.check(bad), "", repr(bad))

    def test_octet_nul_dans_next_ne_provoque_pas_d_erreur(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:agenda") + "?next=/gestion/agenda%00")
        self.assertEqual(response.status_code, 200)
