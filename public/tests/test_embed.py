"""Version intégrable (/integre/, EF-09) et protections de la page autonome (ENF-04).

Cookies en iframe tierce : la version intégrable ne dépend d'aucun cookie (voir public/protection.py).
Ces tests vérifient qu'elle fonctionne avec un client qui n'accepte AUCUN cookie, et que les
en-têtes d'intégration (frame-ancestors, X-Frame-Options) suivent le paramétrage du site.
"""

from unittest import mock

from django.contrib.staticfiles import finders
from django.test import Client

from core import timeutils
from core.models import Booking, SecurityEvent, SiteSettings
from core.tests.factories import make_teacher
from public import protection

from .helpers import (
    PublicTestCase,
    booking_post,
    day_of,
    form_url,
    hidden_fields,
    monday_iso,
    parse,
    student_data,
    valid_proof,
)


class CookielessClient(Client):
    """Client de test qui ignore tous les cookies, comme un navigateur qui bloque les cookies tiers."""

    @property
    def cookies(self):
        from http.cookies import SimpleCookie

        return SimpleCookie()

    @cookies.setter
    def cookies(self, value):
        pass


class EmbedHeadersTests(PublicTestCase):
    base = "/integre"

    def test_integre_autorise_les_sites_parametres(self):
        SiteSettings.objects.filter(pk=1).update(
            embed_allowed_origins="https://www.exemple.fr\nhttps://mairie.exemple.org/\n"
        )
        response = self.client.get("/integre/professeur/%d/" % self.teacher.pk)
        csp = response["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'self' https://www.exemple.fr https://mairie.exemple.org", csp)
        self.assertNotIn("frame-ancestors 'none'", csp)
        self.assertNotIn("X-Frame-Options", response)

    def test_integre_sans_site_autorise(self):
        response = self.client.get("/integre/professeur/%d/" % self.teacher.pk)
        self.assertIn("frame-ancestors 'self'", response["Content-Security-Policy"])
        self.assertNotIn("https://", response["Content-Security-Policy"].split("frame-ancestors")[1])
        self.assertNotIn("X-Frame-Options", response)

    def test_toutes_les_pages_integrees_ont_les_memes_en_tetes(self):
        SiteSettings.objects.filter(pk=1).update(embed_allowed_origins="https://www.exemple.fr")
        make_teacher("Bruno Durand")
        slot = self.slot()
        for url in ("/integre/", f"/integre/professeur/{self.teacher.pk}/", self.booking_url(slot), "/integre/merci/"):
            with self.subTest(url=url[:40]):
                response = self.client.get(url)
                self.assertIn("frame-ancestors 'self' https://www.exemple.fr", response["Content-Security-Policy"])
                self.assertNotIn("X-Frame-Options", response)

    def test_page_autonome_interdit_l_integration(self):
        SiteSettings.objects.filter(pk=1).update(embed_allowed_origins="https://www.exemple.fr")
        for url in (f"/professeur/{self.teacher.pk}/", f"/professeur/{self.teacher.pk}/reserver/", "/merci/", "/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertIn("frame-ancestors 'none'", response["Content-Security-Policy"])
                self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_chargement_par_un_autre_site(self):
        """Cross-Origin-Resource-Policy : les pages autonomes refusent d'être chargées par un autre site ; les pages
        intégrables l'acceptent (elles s'affichent dans le cadre du site du conservatoire)."""
        for url in ("/", f"/professeur/{self.teacher.pk}/", "/a-propos"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response["Cross-Origin-Resource-Policy"], "same-origin")
                self.assertEqual(response["Cross-Origin-Embedder-Policy"], "require-corp")
        for url in ("/integre/", f"/integre/professeur/{self.teacher.pk}/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response["Cross-Origin-Resource-Policy"], "cross-origin")
                self.assertEqual(response["Cross-Origin-Embedder-Policy"], "require-corp")

    def test_politique_de_securite_du_contenu_stricte(self):
        csp = self.client.get(self.booking_url(self.slot()))["Content-Security-Policy"]
        for directive in ("default-src 'self'", "script-src 'self'", "style-src 'self'", "form-action 'self'",
                          "base-uri 'none'", "object-src 'none'"):
            self.assertIn(directive, csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)

    def test_le_formulaire_envoie_l_origine_exacte_au_meme_site(self):
        """Jamais « no-referrer » : le navigateur enverrait « Origin: null » et le contrôle d'origine échouerait."""
        for base in ("", "/integre"):
            response = self.client.get(form_url(base, self.teacher, self.slot()))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Referrer-Policy"], "same-origin")
        # La politique générale du site est la même (voir resco/settings.py, SECURE_REFERRER_POLICY).
        self.assertEqual(self.client.get("/merci/")["Referrer-Policy"], "same-origin")


class EmbedPageContentTests(PublicTestCase):
    base = "/integre"

    def setUp(self):
        super().setUp()
        make_teacher("Bruno Durand")

    def test_pas_d_en_tete_ni_de_pied_de_page(self):
        html = self.client.get("/integre/").content.decode()
        self.assertNotIn("site-header", html)
        self.assertNotIn("site-footer", html)
        self.assertIn('class="public-page embedded"', html)

    def test_page_autonome_a_son_en_tete(self):
        html = self.client.get("/").content.decode()
        self.assertIn("site-header", html)
        self.assertNotIn("embedded", html)

    def test_tous_les_liens_du_parcours_restent_dans_integre(self):
        slot = self.slot()
        pages = [
            self.client.get("/integre/"),
            self.client.get(f"/integre/professeur/{self.teacher.pk}/",
                            {"semaine": monday_iso(slot), "jour": day_of(slot).isoformat()}),
            self.client.get(self.booking_url(slot)),
            self.client.get(form_url("/integre", self.teacher, self.slot(14, 10))),
            self.client.get("/integre/professeur/99999/"),
        ]
        # Pages communes et « Recevoir de nouveau mes liens » : ouvertes dans un nouvel onglet (test suivant,
        # test_parcours_familles_audit.py).
        shared = ("/confidentialite", "/accessibilite", "/static/", "/anti-robot/", "/rendez-vous/mes-liens/")
        for page in pages:
            parser = parse(page)
            for href, _ in parser.links:
                if href.startswith(("#", "tel:", "mailto:")) or href.startswith(shared):
                    continue
                self.assertTrue(href.startswith("/integre/"), f"lien hors de /integre/ : {href}")
        form = self.client.get(self.booking_url(slot)).content.decode()
        self.assertIn(f'action="/integre/professeur/{self.teacher.pk}/reserver/"', form)

    def test_les_pages_communes_s_ouvrent_dans_un_nouvel_onglet(self):
        """La page de confidentialité ne peut pas s'afficher dans l'iframe (frame-ancestors 'none')."""
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        self.assertIn('href="/confidentialite" target="_blank" rel="noopener"', html)
        standalone = self.client.get(form_url("", self.teacher, self.slot()))
        self.assertNotIn("_blank", standalone.content.decode())

    def test_le_script_de_hauteur_est_charge_en_version_integree_seulement(self):
        embed = self.client.get("/integre/").content.decode()
        self.assertIn("public/embed-child.js", embed)
        self.assertNotIn("public/embed-child.js", self.client.get("/").content.decode())

    def test_pas_de_jeton_csrf_dans_la_version_integree(self):
        embed = self.client.get(self.booking_url(self.slot()))
        self.assertNotContains(embed, "csrfmiddlewaretoken")
        self.assertNotIn("resco_csrf", embed.cookies)
        standalone = self.client.get(form_url("", self.teacher, self.slot()))
        self.assertContains(standalone, "csrfmiddlewaretoken")
        self.assertIn("resco_csrf", standalone.cookies)


class EmbedWithoutCookiesTests(PublicTestCase):
    """Le parcours intégré fonctionne sans aucun cookie (cookies tiers bloqués)."""

    base = "/integre"

    def setUp(self):
        super().setUp()
        self.client = CookielessClient()

    def test_parcours_complet_sans_cookie(self):
        form = self.client.get(self.booking_url(self.slot()))
        self.assertEqual(form.status_code, 200)
        self.assertEqual(len(form.cookies), 0)
        response = self.client.post(
            f"/integre/professeur/{self.teacher.pk}/reserver/",
            {**hidden_fields(form), **student_data(), "antirobot": valid_proof(), "site_web": ""},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(response.cookies), 0)
        done = self.client.get(response["Location"])
        self.assertEqual(done.status_code, 200)
        self.assertContains(done, Booking.objects.get().reference)
        self.assertEqual(len(done.cookies), 0)

    def test_jeton_de_confirmation(self):
        response = self.post_booking()
        location = response["Location"]
        self.assertTrue(location.startswith("/integre/merci/?r="))
        self.assertEqual(self.client.get(location).status_code, 200)
        # Rechargement : toujours disponible pendant la durée de validité du jeton.
        self.assertEqual(self.client.get(location).status_code, 200)
        # Sans jeton, jeton falsifié, jeton d'un autre usage : retour à l'accueil de la version intégrée.
        token = location.split("r=")[1]
        # Fin du jeton remplacée par trois caractères qu'elle n'a pas déjà (sinon, une fois sur 262 144 tirages, le
        # jeton « falsifié » serait le vrai).
        forged = token[:-3] + ("xyz" if not token.endswith("xyz") else "abc")
        self.assertNotEqual(forged, token)
        for bad in ("", "n-importe-quoi", forged, "a" * 300, protection.new_form_token()):
            with self.subTest(token=bad[:10]):
                response = self.client.get("/integre/merci/", {"r": bad})
                self.assertRedirects(response, "/integre/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/integre/merci/"), "/integre/", fetch_redirect_response=False)

    def test_le_jeton_de_confirmation_expire(self):
        location = self.post_booking()["Location"]
        later = timeutils.now().timestamp() + protection.SUCCESS_TOKEN_MAX_AGE + 60
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = self.client.get(location)
        # La page le dit (au lieu de renvoyer sans un mot vers l'accueil), sans rien montrer de la réservation.
        self.assertContains(response, "Cette page n&#x27;est plus disponible")
        self.assertNotContains(response, Booking.objects.get().reference)
        self.assertContains(response, 'href="/integre/"')

    def test_le_jeton_ne_donne_acces_qu_a_une_reservation(self):
        self.post_booking()
        first = Booking.objects.get()
        self.post_booking(self.slot(15, 0), student_first_name="Léon")
        second = Booking.objects.get(student_first_name="Léon")
        token = protection.new_success_token(first.pk)
        page = self.client.get("/integre/merci/", {"r": token})
        self.assertContains(page, first.reference)
        self.assertNotContains(page, second.reference)

    def test_la_confirmation_integree_ignore_la_session(self):
        """Une session ouverte sur la page autonome ne donne rien sur /integre/merci/ (et inversement)."""
        browser = Client()
        browser.post(
            f"/professeur/{self.teacher.pk}/reserver/",
            booking_post(self.slot()),
        )
        self.assertEqual(browser.get("/merci/").status_code, 200)
        self.assertRedirects(browser.get("/integre/merci/"), "/integre/", fetch_redirect_response=False)

    def test_aucun_cookie_n_est_pose_par_les_pages_integrees(self):
        for url in ("/integre/", f"/integre/professeur/{self.teacher.pk}/", self.booking_url(self.slot())):
            self.assertEqual(len(Client().get(url).cookies), 0, url)


class OriginCheckTests(PublicTestCase):
    """Dans la version intégrée, l'en-tête Origin remplace le cookie CSRF."""

    base = "/integre"

    def post_with(self, **headers):
        return self.client.post(
            f"/integre/professeur/{self.teacher.pk}/reserver/", booking_post(self.slot()), **headers
        )

    def test_origine_etrangere_refusee(self):
        for origin in ("https://pirate.example", "null", "http://testserver.pirate.example", "http://otherhost"):
            with self.subTest(origin=origin):
                response = self.post_with(HTTP_ORIGIN=origin)
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, "Envoi refusé", status_code=403)
        self.assertEqual(Booking.objects.count(), 0)
        self.assertTrue(SecurityEvent.objects.filter(kind="public_origin_refused").exists())

    def test_meme_origine_acceptee(self):
        self.assertEqual(self.post_with(HTTP_ORIGIN="http://testserver").status_code, 302)

    def test_origine_absente_acceptee_mais_site_different_refuse(self):
        self.assertEqual(self.post_with().status_code, 302)
        Booking.objects.all().delete()
        self.assertEqual(self.post_with(HTTP_SEC_FETCH_SITE="cross-site").status_code, 403)
        self.assertEqual(self.post_with(HTTP_SEC_FETCH_SITE="same-origin").status_code, 302)

    def test_la_meme_vue_cote_page_autonome_exige_le_jeton_csrf(self):
        strict = Client(enforce_csrf_checks=True)
        url = f"/professeur/{self.teacher.pk}/reserver/"
        denied = strict.post(url, booking_post(self.slot()))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(Booking.objects.count(), 0)
        # Avec le jeton du formulaire (cookie + champ caché), l'envoi passe.
        form = strict.get(form_url("", self.teacher, self.slot()))
        token = hidden_fields(form)["csrfmiddlewaretoken"]
        ok = strict.post(url, booking_post(self.slot(), csrfmiddlewaretoken=token))
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)

    def test_jeton_csrf_falsifie_refuse_sur_la_page_autonome(self):
        strict = Client(enforce_csrf_checks=True)
        url = f"/professeur/{self.teacher.pk}/reserver/"
        strict.get(form_url("", self.teacher, self.slot()))
        denied = strict.post(url, booking_post(self.slot(), csrfmiddlewaretoken="x" * 64))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(Booking.objects.count(), 0)

    def test_origine_etrangere_refusee_sur_la_page_autonome(self):
        strict = Client(enforce_csrf_checks=True)
        url = f"/professeur/{self.teacher.pk}/reserver/"
        form = strict.get(form_url("", self.teacher, self.slot()))
        token = hidden_fields(form)["csrfmiddlewaretoken"]
        data = booking_post(self.slot(), csrfmiddlewaretoken=token)
        denied = strict.post(url, data, HTTP_ORIGIN="https://pirate.example")
        self.assertEqual(denied.status_code, 403)


class HostScriptTests(PublicTestCase):
    """Le script à coller sur le site hôte ne doit obéir qu'au service, jamais à une autre page."""

    def read(self, name):
        path = finders.find(f"public/{name}")
        self.assertIsNotNone(path, name)
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_embed_host_verifie_l_origine_et_la_fenetre(self):
        source = self.read("embed-host.js")
        self.assertIn("event.origin", source)
        self.assertIn("event.source", source)
        self.assertIn("contentWindow", source)
        self.assertIn("data-resco-embed", source)
        self.assertIn("resco:height", source)
        # Bornes de hauteur, et aucun eval / innerHTML.
        self.assertIn("MAX_HEIGHT", source)
        for forbidden in ("eval(", "innerHTML", "document.write", "new Function"):
            self.assertNotIn(forbidden, source)

    def test_embed_child_n_envoie_qu_un_nombre(self):
        source = self.read("embed-child.js")
        self.assertIn("resco:height", source)
        self.assertNotIn("document.cookie", source)
        self.assertNotIn("innerHTML", source)

    def test_les_scripts_du_module_n_utilisent_ni_eval_ni_html_dynamique(self):
        for name in ("form.js", "embed-child.js", "embed-host.js"):
            source = self.read(name)
            for forbidden in ("eval(", "innerHTML", "document.write", "new Function", "localStorage"):
                self.assertNotIn(forbidden, source, f"{name} : {forbidden}")
