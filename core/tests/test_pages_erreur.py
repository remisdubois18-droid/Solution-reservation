"""Pages d'erreur : en français, avec le bon lien de retour, et un journal sans trace pour un nom de site inconnu.

Audit complement-parcours#5 (404, formulaire expiré et 500 renvoyaient toujours vers le site des familles ; la 500
ne disait pas quoi faire pendant une réservation) et complement-securite#3 (400 « Bad Request » en anglais pour un
nom de site inconnu, et une erreur avec trace dans le journal à chaque passage d'un robot).
"""

import logging

from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase, override_settings
from django.urls import path

from core.models import SiteSettings
from core.tests.factories import make_user
from resco import urls as resco_urls


def _forbidden(request):
    raise PermissionDenied


def _broken(request):
    raise RuntimeError("panne simulée")


urlpatterns = [
    *resco_urls.urlpatterns,
    path("essai-403/", _forbidden),
    path("gestion/essai-403/", _forbidden),
    path("essai-500/", _broken),
    path("integre/essai-500/", _broken),
]
handler400 = resco_urls.handler400
handler403 = resco_urls.handler403
handler404 = resco_urls.handler404
handler500 = resco_urls.handler500


@override_settings(DEBUG=False, ROOT_URLCONF="core.tests.test_pages_erreur")
class ErrorPagesTests(TestCase):
    def setUp(self):
        site = SiteSettings.load()
        site.contact_phone = "04 70 00 00 00"
        site.contact_email = "contact@conservatoire.example"
        site.save()

    def login_agent(self):
        agent = make_user()
        self.client.force_login(agent)
        session = self.client.session
        session["mfa_verified"] = True
        session.save()
        return agent

    # --- 404 ---------------------------------------------------------------------------------------------

    def test_404_famille(self):
        page = self.client.get("/page-qui-n-existe-pas/")
        self.assertEqual(page.status_code, 404)
        self.assertContains(page, "Page introuvable", status_code=404)
        self.assertContains(page, 'href="/">Retour à l&#x27;accueil', status_code=404)

    def test_404_espace_agents_garde_le_menu(self):
        self.login_agent()
        page = self.client.get("/gestion/rendez-vous-supprime/")
        self.assertEqual(page.status_code, 404)
        self.assertContains(page, "Retour à l&#x27;espace agents", status_code=404)
        self.assertContains(page, "Rubriques de l'espace agents", status_code=404)  # menu de l'espace agents

    def test_404_version_integree_sans_en_tete(self):
        page = self.client.get("/integre/merci/ancienne-adresse")
        self.assertEqual(page.status_code, 404)
        html = page.content.decode()
        self.assertIn('href="/integre/"', html)
        self.assertNotIn('class="site-header"', html)
        self.assertNotIn("frame-ancestors 'none'", page["Content-Security-Policy"])

    # --- Formulaire expiré (CSRF) ----------------------------------------------------------------------

    def test_formulaire_expire_dit_quoi_faire(self):
        strict = Client(enforce_csrf_checks=True)
        page = strict.post("/gestion/connexion", {"email": "x@example.invalid", "password": "x"})
        self.assertEqual(page.status_code, 403)
        html = page.content.decode()
        self.assertIn("<title>Formulaire expiré", html)
        self.assertIn("n&#x27;a pas été enregistré", html)
        self.assertNotIn("Pour votre sécurité", html)
        self.assertNotIn("cookies", html)
        self.assertIn("Retour à l&#x27;espace agents", html)

    # --- 403 -----------------------------------------------------------------------------------------------

    def test_403_en_francais(self):
        page = self.client.get("/essai-403/")
        self.assertContains(page, "Accès refusé", status_code=403)
        self.assertContains(page, '<html lang="fr">', status_code=403)

    def test_403_espace_agents(self):
        self.login_agent()
        page = self.client.get("/gestion/essai-403/")
        self.assertContains(page, "Retour à l&#x27;espace agents", status_code=403)

    # --- 500 -------------------------------------------------------------------------------------------------

    def test_500_dit_de_verifier_l_e_mail_et_donne_les_coordonnees(self):
        self.client.raise_request_exception = False
        with self.assertLogs("django.request", level="ERROR"):
            page = self.client.get("/essai-500/")
        self.assertEqual(page.status_code, 500)
        html = page.content.decode()
        self.assertIn("regardez d'abord si vous avez reçu un e-mail de confirmation", html)
        self.assertIn("04 70 00 00 00", html)
        self.assertIn("contact@conservatoire.example", html)

    def test_500_version_integree(self):
        self.client.raise_request_exception = False
        with self.assertLogs("django.request", level="ERROR"):
            page = self.client.get("/integre/essai-500/")
        html = page.content.decode()
        self.assertIn('href="/integre/"', html)
        self.assertNotIn('class="site-header"', html)

    # --- 400 : nom de site inconnu -----------------------------------------------------------------------

    @override_settings(RESCO_SITE_URL="https://reservation.exemple.fr")
    def test_nom_de_site_inconnu_page_francaise(self):
        with self.assertLogs("django.security.DisallowedHost", level="WARNING") as logs:
            page = self.client.get("/", HTTP_HOST="203.0.113.7")
        self.assertEqual(page.status_code, 400)
        html = page.content.decode()
        self.assertIn('<html lang="fr">', html)
        self.assertIn("Adresse incorrecte", html)
        self.assertIn('href="https://reservation.exemple.fr/"', html)
        self.assertNotIn("Bad Request", html)
        self.assertNotIn("203.0.113.7", html)
        # Une seule ligne d'avertissement, sans trace d'appels.
        record = logs.records[0]
        self.assertEqual(record.levelno, logging.WARNING)
        self.assertIsNone(record.exc_info)
        self.assertIn("203.0.113.7", record.getMessage())

    def test_trop_de_champs_page_francaise(self):
        data = {f"champ{i}": "x" for i in range(1100)}
        page = self.client.post("/integre/merci/renvoyer/", data)
        self.assertEqual(page.status_code, 400)
        self.assertContains(page, "Demande incorrecte", status_code=400)
        self.assertContains(page, "rechargez-la, puis recommencez", status_code=400)
        self.assertNotContains(page, "Bad Request", status_code=400)
