"""Page « Intégration » (EF-09) : bloc HTML à coller sur n'importe quel site, et les sites autorisés à l'afficher,
réunis sur une seule page depuis la version 0.7.0-rc2."""

from django.conf import settings
from django.test import override_settings

from administration.tests.admin_helpers import AdminTestCase, url
from core.models import SiteSettings


class EmbedPageTests(AdminTestCase):
    def page(self):
        return self.client.get(url("embed"))

    def test_le_bloc_contient_le_cadre_et_le_script_facultatif(self):
        snippet = self.page().context["snippet"]
        site = settings.RESCO_SITE_URL
        self.assertIn(f'<iframe src="{site}/integre/" data-resco-embed', snippet)
        self.assertIn('width="100%"', snippet)
        self.assertIn(f'<script src="{site}/static/public/embed-host.js" defer></script>', snippet)
        self.assertIn("title=", snippet)

    @override_settings(RESCO_SITE_URL="https://reservation.exemple.fr")
    def test_le_bloc_utilise_l_adresse_publique_du_service(self):
        snippet = self.page().context["snippet"]
        self.assertIn('src="https://reservation.exemple.fr/integre/"', snippet)
        self.assertIn('src="https://reservation.exemple.fr/static/public/embed-host.js"', snippet)

    @override_settings(STATIC_URL="https://static.exemple.fr/")
    def test_fichiers_statiques_servis_depuis_un_autre_domaine(self):
        self.assertIn('src="https://static.exemple.fr/public/embed-host.js"', self.page().context["snippet"])

    def test_le_code_est_dans_un_champ_en_lecture_seule_et_echappe(self):
        html = self.page().content.decode()
        self.assertIn('<textarea id="embed-code"', html)
        self.assertIn("readonly", html)
        self.assertIn("&lt;iframe src=", html)
        self.assertNotIn("<iframe", html)  # le code est affiché, jamais interprété

    def test_le_champ_a_un_libelle(self):
        self.assertContains(self.page(), '<label for="embed-code">')

    def test_bouton_copier_present_mais_masque_sans_javascript(self):
        html = self.page().content.decode()
        self.assertIn('data-copy-target="embed-code"', html)
        self.assertIn('class="button hidden"', html)  # le script le révèle ; sans script il reste caché
        self.assertIn('role="status"', html)

    def test_sans_site_autorise_un_avertissement_et_le_reglage_sur_la_meme_page(self):
        response = self.page()
        self.assertContains(response, "Aucun site n'est autorisé")
        # Le réglage se modifie ici, avec son propre « Enregistrer » (plus de détour par une autre page).
        self.assertContains(response, 'id="id_embed_allowed_origins"')
        self.assertContains(response, 'name="embed_allowed_origins"')
        self.assertContains(response, "data-unsaved-guard")
        self.assertNotContains(response, "#id_embed_allowed_origins")

    def test_les_sites_autorises_sont_listes_et_echappes(self):
        site = SiteSettings.load()
        site.embed_allowed_origins = "https://www.exemple.fr\nhttps://blog.exemple.fr:8443"
        site.save()
        response = self.page()
        self.assertContains(response, "https://www.exemple.fr\nhttps://blog.exemple.fr:8443</textarea>")
        self.assertNotContains(response, "Aucun site n'est autorisé")

    def test_valeur_corrompue_en_base_echappee(self):
        SiteSettings.objects.filter(pk=1).update(embed_allowed_origins='"><script>alert(1)</script>')
        self.assertNotContains(self.page(), "<script>alert(1)</script>")

    def test_lien_vers_la_page_autonome(self):
        self.assertContains(self.page(), f'href="{settings.RESCO_SITE_URL}/"')

    def test_le_script_a_coller_existe_bien(self):
        from django.contrib.staticfiles import finders

        self.assertIsNotNone(finders.find("public/embed-host.js"))
        self.assertIsNotNone(finders.find("administration/admin.js"))
        self.assertIsNotNone(finders.find("administration/admin.css"))
