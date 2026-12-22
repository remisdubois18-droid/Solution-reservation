"""Sécurité et accessibilité du lien personnel (ENF-04, ENF-07, EF-07)."""

import re
from pathlib import Path

from django.test import Client
from django.urls import reverse

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink, SecurityEvent
from core.services import tokens
from core.tests.factories import make_booking, next_weekday
from personal.tests.helpers import PersonalTestCase, hidden_value
from personal.views import INVALID_LIMIT

MODULE_DIR = Path(__file__).resolve().parent.parent


def csrf_token_of(response):
    return hidden_value(response, "csrfmiddlewaretoken")


class CsrfTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client(enforce_csrf_checks=True)
        self.login_as_family(self.client)

    def test_annulation_sans_jeton_csrf_refusee(self):
        response = self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_deplacement_sans_jeton_csrf_refuse(self):
        response = self.client.post(
            reverse("personal:move_confirm"), {"creneau": self.slot_iso(15), "version": 1}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.booking_now().starts_at, self.start)

    def test_annulation_avec_jeton_csrf(self):
        page = self.client.get(reverse("personal:cancel"))
        response = self.client.post(
            reverse("personal:cancel"),
            {"motif": "empechement", "version": hidden_value(page, "version"), "reference": hidden_value(page, "reference"),
             "csrfmiddlewaretoken": csrf_token_of(page)},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)

    def test_deplacement_avec_jeton_csrf(self):
        page = self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)})
        response = self.client.post(
            reverse("personal:move_confirm"),
            {
                "creneau": hidden_value(page, "creneau"),
                "version": hidden_value(page, "version"),
                "reference": hidden_value(page, "reference"),
                "csrfmiddlewaretoken": csrf_token_of(page),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(timeutils.to_local(self.booking_now().starts_at).strftime("%H:%M"), "15:00")

    def test_jeton_csrf_invalide_refuse(self):
        self.client.get(reverse("personal:cancel"))
        response = self.client.post(
            reverse("personal:cancel"), {"motif": "empechement", "version": 1, "csrfmiddlewaretoken": "x" * 64}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)


class SafeGetTests(PersonalTestCase):
    """Aucune adresse ne modifie de données quand on la consulte (GET)."""

    def snapshot(self):
        return (
            list(Booking.objects.order_by("pk").values()),
            BookingEvent.objects.count(),
            OutboundEmail.objects.count(),
            list(PersonalLink.objects.order_by("pk").values_list("pk", "revoked_at", "token_hash")),
        )

    def test_toutes_les_pages_en_lecture_seule(self):
        self.login_as_family()
        before = self.snapshot()
        urls = [
            reverse("personal:home"),
            reverse("personal:move"),
            reverse("personal:move") + "?jour=2026-11-03",
            reverse("personal:move_confirm") + "?creneau=" + self.slot_iso(15).replace("+", "%2B"),
            reverse("personal:cancel"),
            reverse("personal:cancel") + "?version=1&confirmer=1&reason=x",
            reverse("personal:cancelled"),
        ]
        for url in urls:
            self.client.get(url)
            self.client.get(url, HTTP_USER_AGENT="Antivirus/1.0 LinkScanner")
        self.assertEqual(self.snapshot(), before)

    def test_methodes_inattendues_refusees(self):
        self.login_as_family()
        for name in ("home", "move", "cancelled"):
            for method in ("post", "put", "delete", "patch"):
                response = getattr(self.client, method)(reverse(f"personal:{name}"))
                self.assertEqual(response.status_code, 405, (name, method))
        for name in ("move_confirm", "cancel"):
            for method in ("put", "delete", "patch"):
                response = getattr(self.client, method)(reverse(f"personal:{name}"))
                self.assertEqual(response.status_code, 405, (name, method))
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)


class SessionTests(PersonalTestCase):
    def test_identifiant_de_session_renouvele_a_l_ouverture(self):
        session = self.client.session
        session["autre"] = "valeur"
        session.save()
        old_key = self.client.session.session_key
        self.login_as_family()
        self.assertNotEqual(self.client.session.session_key, old_key)
        self.assertEqual(self.client.session["autre"], "valeur")

    def test_le_cookie_de_session_est_protege(self):
        response = self.client.get(reverse("personal:open", kwargs={"token": self.token}))
        cookie = response.cookies["resco_session"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")

    def test_deux_familles_ne_voient_que_leur_rendez_vous(self):
        other_booking = make_booking(
            self.teacher,
            next_weekday(1, hour=16),
            student_first_name="Hugo",
            student_last_name="Durand",
            email="hugo.durand@example.org",
            phone="0700000000",
        )
        other_token = tokens.issue_link(other_booking)
        family_a, family_b = Client(), Client()
        self.login_as_family(family_a)
        family_b.get(reverse("personal:open", kwargs={"token": other_token}))

        page_a = family_a.get(reverse("personal:home")).content.decode()
        page_b = family_b.get(reverse("personal:home")).content.decode()
        self.assertIn("Léa Martin", page_a)
        self.assertNotIn("Durand", page_a)
        self.assertNotIn("0700000000", page_a)
        self.assertIn("Hugo Durand", page_b)
        self.assertNotIn("Léa", page_b)

        # La famille A annule : le rendez-vous de B est intact.
        family_a.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        other_booking.refresh_from_db()
        self.assertEqual(other_booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(self.booking_now().status, Booking.Status.CANCELLED)

    def test_la_limitation_de_debit_tient_compte_de_l_adresse_reelle(self):
        """Derrière le proxy, chaque visiteur a son propre compteur (X-Forwarded-For)."""
        url = reverse("personal:open", kwargs={"token": "q" * 43})
        for _ in range(INVALID_LIMIT + 1):
            blocked = self.client.get(url, HTTP_X_FORWARDED_FOR="198.51.100.7")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(self.client.get(url, HTTP_X_FORWARDED_FOR="198.51.100.8").status_code, 404)
        event = SecurityEvent.objects.get(kind="personal_rate_limited")
        self.assertEqual(event.ip, "198.51.100.7")


class OutputSafetyTests(PersonalTestCase):
    """Échappement des données saisies et politique de sécurité du contenu (pas de script en ligne)."""

    def setUp(self):
        super().setUp()
        self.booking.student_first_name = "<script>alert('prenom')</script>"
        self.booking.student_last_name = '"><img src=x onerror=alert(1)>'
        self.booking.instrument = "<b>Violon</b>"
        self.booking.class_name = "<i>Cycle</i>"
        self.booking.email = "<script>@evil.example"
        self.booking.save()
        self.login_as_family()

    def pages(self):
        yield "home", self.client.get(reverse("personal:home"))
        yield "move", self.client.get(reverse("personal:move"))
        yield "move_confirm", self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)})
        yield "cancel", self.client.get(reverse("personal:cancel"))

    def test_donnees_saisies_echappees(self):
        for name, response in self.pages():
            html = response.content.decode()
            self.assertEqual(response.status_code, 200, name)
            self.assertNotIn("<script>alert", html, name)
            self.assertNotIn("<img src=x", html, name)
            self.assertNotIn("<b>Violon", html, name)
            self.assertNotIn("<i>Cycle", html, name)
        self.assertContains(self.client.get(reverse("personal:home")), "&lt;script&gt;alert(")

    def test_donnees_saisies_echappees_apres_annulation(self):
        self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        html = self.client.get(reverse("personal:cancelled")).content.decode()
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;alert(", html)

    def test_aucun_script_ni_style_en_ligne(self):
        self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        pages = list(self.pages())
        pages.append(("cancelled", self.client.get(reverse("personal:cancelled"))))
        pages.append(("invalid", self.client_class().get(reverse("personal:open", kwargs={"token": "z" * 43}))))
        pages.append(("session", self.client_class().get(reverse("personal:home"))))
        for name, response in pages:
            html = response.content.decode()
            for script in re.findall(r"<script\b[^>]*>", html):
                self.assertIn("src=", script, (name, script))
            # Chaque balise <script> est vide : le code est dans un fichier statique.
            for content in re.findall(r"<script\b[^>]*>(.*?)</script>", html, flags=re.S):
                self.assertEqual(content.strip(), "", name)
            self.assertNotRegex(html, r"<style\b", name)
            # Aucun attribut onclick, onerror… dans une vraie balise (le texte échappé « &lt;img onerror=… »
            # est inoffensif).
            self.assertNotRegex(html, r"<[^>]*\son[a-z]+\s*=[^>]*>", name)
            self.assertNotIn("javascript:", html, name)

    def test_en_tetes_de_securite(self):
        response = self.client.get(reverse("personal:home"))
        csp = response["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertIn("no-store", response["Cache-Control"])

    def test_aucune_fonction_dangereuse_dans_le_module(self):
        """Garde-fou : pas de |safe, mark_safe ni autoescape désactivé dans le code du module."""
        forbidden = ("|safe", "mark_safe", "autoescape off", "csrf_exempt", "{% csrf_exempt")
        for path in MODULE_DIR.rglob("*"):
            if path.suffix not in {".py", ".html", ".js"} or "tests" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"{token} dans {path}")


class AccessibilityTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()

    def all_pages(self):
        pages = {
            "home": self.client.get(reverse("personal:home")),
            "move": self.client.get(reverse("personal:move")),
            "move_confirm": self.client.get(reverse("personal:move_confirm"), {"creneau": self.slot_iso(15)}),
            "cancel": self.client.get(reverse("personal:cancel")),
            "invalid": self.client_class().get(reverse("personal:open", kwargs={"token": "z" * 43})),
            "session": self.client_class().get(reverse("personal:home")),
            # « Recevoir de nouveau mes liens » : formulaire, formulaire en erreur, réponse neutre.
            "links": self.client_class().get(reverse("personal:resend_links")),
            "links_error": self.client_class().post(reverse("personal:resend_links"), {"email": "pas-une-adresse"}),
            "links_sent": self.client_class().get(reverse("personal:links_sent")),
        }
        self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        pages["cancelled"] = self.client.get(reverse("personal:cancelled"))
        return pages

    def test_un_seul_titre_de_niveau_1_et_langue_francaise(self):
        for name, response in self.all_pages().items():
            html = response.content.decode()
            self.assertEqual(len(re.findall(r"<h1\b", html)), 1, name)
            self.assertIn('<html lang="fr">', html, name)
            self.assertIn('id="main-content"', html, name)
            self.assertIn("<title>", html, name)

    def test_hierarchie_des_titres_sans_saut(self):
        for name, response in self.all_pages().items():
            levels = [int(level) for level in re.findall(r"<h([1-6])\b", response.content.decode())]
            previous = 0
            for level in levels:
                self.assertLessEqual(level, previous + 1, (name, levels))
                previous = level

    def test_chaque_champ_de_formulaire_a_une_etiquette(self):
        for name, response in self.all_pages().items():
            html = response.content.decode()
            for field in re.findall(r"<input\b[^>]*>", html):
                if 'type="hidden"' in field:
                    continue
                match = re.search(r'\bid="([^"]+)"', field)
                self.assertIsNotNone(match, (name, field))
                self.assertRegex(html, r'<label for="%s"' % re.escape(match.group(1)))

    def test_jour_courant_et_etape_courante_signales(self):
        move = self.client.get(reverse("personal:move")).content.decode()
        self.assertEqual(move.count('aria-current="true"'), 1)
        self.assertEqual(move.count('aria-current="step"'), 1)

    def test_creneaux_et_jours_ont_un_nom_accessible_complet(self):
        move = self.client.get(reverse("personal:move")).content.decode()
        self.assertRegex(move, r'<span class="sr-only">mardi \d+ \w+ \d{4}, 5 créneaux libres</span>')
        self.assertRegex(move, r'<span class="sr-only">, mardi \d+ \w+ \d{4}, 30\xa0minutes</span>')
        # Les boutons de semaine ont un texte visible, comme dans la réservation (audit ux-familles#12).
        self.assertIn("<span>Semaine suivante</span>", move)

    def test_les_icones_sont_decoratives(self):
        for name, response in self.all_pages().items():
            # Icônes de l'application (balise {% icon %}) ; le logo du bandeau est masqué par son parent.
            for svg in re.findall(r'<svg class="icon[^>]*>', response.content.decode()):
                self.assertIn('aria-hidden="true"', svg, name)

    def test_pas_d_information_par_la_seule_couleur(self):
        """Le statut est toujours écrit en toutes lettres dans le badge."""
        html = self.client.get(reverse("personal:home")).content.decode()
        self.assertRegex(html, r'class="status-badge confirmed">.*Confirmé')

    def test_tableaux_absents_ou_complets(self):
        # Pas de tableau dans ces pages (listes de définitions et listes) ; si un tableau est ajouté un jour,
        # il devra avoir une légende et des en-têtes.
        for name, response in self.all_pages().items():
            html = response.content.decode()
            if "<table" in html:
                self.assertIn("<caption", html, name)
                self.assertIn('scope="', html, name)

    def test_feuilles_de_style_et_scripts_chargees_depuis_le_module(self):
        html = self.client.get(reverse("personal:home")).content.decode()
        self.assertIn('/static/personal/personal.css', html)
        self.assertIn('<script src="/static/personal/personal.js" defer></script>', html)
        for filename in ("personal.css", "personal.js"):
            self.assertTrue((MODULE_DIR / "static" / "personal" / filename).exists())


class ContactInformationTests(PersonalTestCase):
    def test_coordonnees_du_conservatoire_absentes_si_non_renseignees(self):
        client = Client()
        response = client.get(reverse("personal:open", kwargs={"token": "n" * 43}))
        # Aucun moyen de contact renseigné : une phrase qui ne promet rien, sans lien vide (resco/_contact.html).
        self.assertContains(
            response, "Si cela ne marche toujours pas, adressez-vous directement au conservatoire.", status_code=404
        )
        self.assertNotContains(response, "contactez le conservatoire", status_code=404)
        self.assertNotContains(response, "mailto:", status_code=404)
        self.assertNotContains(response, "tel:", status_code=404)

    def test_coordonnees_affichees_si_renseignees(self):
        self.settings_with(contact_email="contact@conservatoire.example", contact_phone="04 70 12 34 56")
        response = Client().get(reverse("personal:open", kwargs={"token": "n" * 43}))
        self.assertContains(response, 'href="mailto:contact@conservatoire.example"', status_code=404)
        self.assertContains(response, 'href="tel:0470123456"', status_code=404)
