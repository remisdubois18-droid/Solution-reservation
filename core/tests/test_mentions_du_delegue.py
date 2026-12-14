"""Page « Confidentialité » : texte donné par le délégué à la protection des données (version 0.7.0-rc5).

- Responsable du traitement : « Montluçon Communauté » au départ, réglable (Paramètres → Informations aux familles).
- Base légale : l'intérêt légitime du responsable de traitement ; droits exercés en contactant le conservatoire.
- Contact du délégué : « dpo@montlucon-communaute.fr » au départ, mis en avant dans un encadré en haut de page, son
  adresse en lien « mailto: », que le texte soit le texte standard ou celui de l'administrateur.
- Migration 0033 : le contact vide prend l'adresse du délégué, un contact saisi reste.
"""

import re
from html import unescape

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase
from administration.tests.test_admin_settings import settings_data, subject_url
from core.models import SiteSettings

DPO = "dpo@montlucon-communaute.fr"
DPO_LINK = f'<a href="mailto:{DPO}">{DPO}</a>'


def text_of(html):
    """Texte lu par l'utilisateur : balises retirées, entités décodées, espaces insécables rendus ordinaires."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)).replace("\xa0", " "))


class TexteDuDelegueTests(TestCase):
    def page(self):
        return self.client.get(reverse("privacy")).content.decode()

    def test_responsable_base_legale_et_acces(self):
        text = text_of(self.page())
        self.assertIn(
            "Qui est responsable de vos données ? Montluçon Communauté est le responsable du traitement.", text
        )
        self.assertIn(
            "Ces traitements sont nécessaires pour organiser et gérer votre rendez-vous : réservation, confirmation, "
            "rappel, déplacement ou annulation, et statistiques anonymes de fréquentation. La base légale est "
            "l'intérêt légitime du responsable de traitement.",
            text,
        )
        self.assertNotIn("mission de service public", text)
        self.assertIn("Les agents autorisés du conservatoire, le professeur concerné", text)
        self.assertIn(
            "Vous pouvez demander l'accès à vos données, leur rectification, leur effacement, la limitation de leur "
            "utilisation, ou vous opposer à leur traitement, en contactant le conservatoire.",
            text,
        )
        self.assertIn("Aucune décision automatisée n'est prise à partir de vos données.", text)

    def test_encadre_du_delegue_en_haut_de_page_adresse_cliquable(self):
        html = self.page()
        box = html[html.index('<aside class="delegue-box"') : html.index("</aside>")]
        self.assertIn(DPO_LINK, box)
        self.assertEqual(
            text_of(box).strip(),
            "Une question sur vos données personnelles ? Écrivez au délégué à la protection des données de "
            f"Montluçon Communauté : {DPO}",
        )
        self.assertLess(html.index('class="delegue-box"'), html.index("Qui est responsable de vos données"))
        # Et dans « Quels sont vos droits ? », comme dans le texte du délégué.
        self.assertIn(
            f"Vous pouvez aussi contacter le délégué à la protection des données de la collectivité : {DPO} .",
            text_of(html),
        )
        self.assertEqual(html.count(DPO_LINK), 2)

    def test_encadre_aussi_avec_le_texte_de_l_administrateur(self):
        site = SiteSettings.load()
        site.privacy_notice = "Texte validé par le délégué."
        site.save()
        html = self.page()
        self.assertIn('<aside class="delegue-box"', html)
        self.assertIn(DPO_LINK, html[html.index('<aside class="delegue-box"') : html.index("</aside>")])
        self.assertNotIn("Qui est responsable de vos données", html)

    def test_sans_contact_du_delegue_pas_d_encadre(self):
        site = SiteSettings.load()
        site.dpo_contact = ""
        site.save()
        html = self.page()
        self.assertNotIn("delegue-box", html)
        self.assertIn("demander au conservatoire les coordonnées du délégué à la protection des données", text_of(html))

    def test_responsable_reglable(self):
        site = SiteSettings.load()
        site.controller_name = "Ville de Montluçon"
        site.save()
        text = text_of(self.page())
        self.assertIn("Ville de Montluçon est le responsable du traitement.", text)
        self.assertIn("Écrivez au délégué à la protection des données de Ville de Montluçon :", text)
        self.assertNotIn("Montluçon Communauté", text)


class ReglageDuResponsableTests(AdminTestCase):
    def test_enregistre_sans_espaces_en_trop(self):
        response = self.client.post(
            subject_url("controller_name"), settings_data(controller_name="  Ville   de Montluçon ", dpo_contact=DPO)
        )
        self.assertRedirects(response, subject_url("controller_name"))
        self.assertEqual(SiteSettings.load().controller_name, "Ville de Montluçon")

    def test_obligatoire(self):
        response = self.client.post(subject_url("controller_name"), settings_data(controller_name="  "))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Indiquez le responsable du traitement, par exemple Montluçon Communauté.")
        self.assertEqual(SiteSettings.load().controller_name, "Montluçon Communauté")

    def test_page_du_sujet(self):
        response = self.client.get(subject_url("dpo_contact"))
        self.assertContains(response, "Responsable du traitement")
        self.assertContains(response, 'value="Montluçon Communauté"')
        self.assertContains(response, f'value="{DPO}"')


class MigrationDuDelegueTests(TransactionTestCase):
    BEFORE = [("core", "0032_demandes_des_familles")]
    AFTER = [("core", "0033_responsable_et_delegue")]

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)
        self.migrate(self.BEFORE)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def save_dpo_before(self, value):
        # Modèle des Paramètres tel qu'il était avant la 0033 (sans le responsable du traitement).
        settings_then = self.executor.loader.project_state(self.BEFORE).apps.get_model("core", "SiteSettings")
        settings_then.objects.get_or_create(pk=1)
        settings_then.objects.filter(pk=1).update(dpo_contact=value)

    def columns(self):
        with connection.cursor() as cursor:
            return {
                column.name for column in connection.introspection.get_table_description(cursor, "core_sitesettings")
            }

    def read(self, column):
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT {column} FROM core_sitesettings WHERE id = 1")  # noqa: S608 - nom de colonne fixe
            return cursor.fetchone()[0]

    def test_contact_vide_rempli_responsable_ajoute(self):
        self.save_dpo_before("")
        self.migrate(self.AFTER)
        self.assertEqual(self.read("dpo_contact"), DPO)
        self.assertEqual(self.read("controller_name"), "Montluçon Communauté")
        self.migrate(self.BEFORE)
        self.assertNotIn("controller_name", self.columns())
        self.assertEqual(self.read("dpo_contact"), DPO)

    def test_contact_saisi_garde(self):
        self.save_dpo_before("Délégué de la Ville — dpo@montlucon.fr")
        self.migrate(self.AFTER)
        self.assertEqual(self.read("dpo_contact"), "Délégué de la Ville — dpo@montlucon.fr")
