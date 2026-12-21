"""Audit RGP-11 : la mention sous le formulaire de réservation nomme le responsable du traitement réglé
(SiteSettings.controller_name, « Montluçon Communauté » au départ), pas le nom de l'établissement.

Les phrases « base légale » et « élève de moins de 15 ans » attendent le texte validé par le DPO : rien n'est ajouté.
"""

from public.tests.helpers import PublicTestCase, form_url


class MentionDuResponsableTests(PublicTestCase):
    def page(self):
        return self.client.get(form_url("", self.teacher, self.slot()))

    def test_responsable_du_reglage(self):
        self.site.controller_name = "Ville de Montluçon"
        self.site.save()
        response = self.page()
        self.assertContains(response, "Responsable du traitement&nbsp;: Ville de Montluçon.")
        self.assertNotContains(response, "Responsable du traitement&nbsp;: Conservatoire de Montluçon.")

    def test_valeur_de_depart(self):
        self.assertContains(self.page(), "Responsable du traitement&nbsp;: Montluçon Communauté.")
