"""Déclaration d'accessibilité, page « Confidentialité », mention du formulaire et logo.

Audit ui-accessibilite#1 : la déclaration annonçait un état « non évalué » (inexistant dans le RGAA : sans audit, un
site est « non conforme »), sans mention dans le pied de page, sans lien vers le schéma pluriannuel ni vers les
recours, avec des affirmations non vérifiées, et en texte écrit en dur.
Audit rgpd-donnees#4 : la page « Confidentialité » renvoyait au délégué à la protection des données sans ses
coordonnées, promettait « pas hors de l'Union européenne » et « sauvegardes supprimées après 35 jours » sans le
garantir ; la mention du formulaire était sous le bouton et taisait l'e-mail au professeur.
Audit ui-accessibilite#12 : le logo avait un nom lu par les aides techniques différent du texte affiché, et ce texte
était écrit en dur.
"""

import datetime as dt
import re
from html import unescape

from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse

from core import retention
from core.models import SiteSettings
from core.templatetags.resco import brand_parts
from public.tests.helpers import PublicTestCase


def text_of(response):
    """Texte lu par l'utilisateur : balises retirées, entités décodées, espaces insécables rendus ordinaires."""
    text = unescape(re.sub(r"<[^>]+>", " ", response.content.decode())).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text)


class DeclarationAccessibiliteTests(TestCase):
    def test_etat_non_conforme_sans_audit_et_mention_dans_le_pied_de_page(self):
        response = self.client.get(reverse("accessibility"))
        text = text_of(response)
        self.assertIn("est non conforme avec le référentiel général d'amélioration de l'accessibilité", text)
        self.assertNotIn("non évalué", text)
        self.assertIn("Aucun audit de conformité n'a encore été réalisé", text)
        # Affirmations non vérifiées retirées.
        self.assertNotIn("contrastes vérifiés", text)
        self.assertNotIn("320", text)
        # Mention « Accessibilité : non conforme » dans le pied de chaque page.
        for path in ("/", reverse("privacy"), reverse("accessibility"), reverse("accounts:login")):
            self.assertIn("Accessibilité : non conforme", text_of(self.client.get(path)), path)

    def test_recours_cliquables(self):
        html = self.client.get(reverse("accessibility")).content.decode()
        self.assertIn('href="https://formulaire.defenseurdesdroits.fr/"', html)
        self.assertIn('href="https://www.defenseurdesdroits.fr/saisir/delegues"', html)
        self.assertIn("Libre réponse 71120", html)

    def test_reglages_de_l_administrateur_repris(self):
        site = SiteSettings.load()
        site.accessibility_status = SiteSettings.Accessibility.PARTIAL
        site.accessibility_date = dt.date(2027, 3, 15)
        site.accessibility_results = "Taux de conformité : 82 %.\n\nNon accessible : le calendrier de l'agenda."
        site.accessibility_schema_url = "https://www.montlucon.fr/accessibilite"
        site.accessibility_plan_url = "https://www.montlucon.fr/accessibilite/plan-2027"
        site.save()
        response = self.client.get(reverse("accessibility"))
        text = text_of(response)
        self.assertIn("est partiellement conforme avec", text)
        self.assertIn("établie le 15 mars 2027", text)
        self.assertIn("Taux de conformité : 82 %.", text)
        self.assertNotIn("Aucun audit", text)
        self.assertContains(response, 'href="https://www.montlucon.fr/accessibilite"')
        self.assertContains(response, 'href="https://www.montlucon.fr/accessibilite/plan-2027"')
        self.assertIn("Accessibilité : partiellement conforme", text)

    def test_schema_sans_adresse_pas_encore_publie(self):
        """Sans adresse, la page dit que rien n'est encore publié : elle ne promet aucun document qui n'existe pas."""
        text = text_of(self.client.get(reverse("accessibility")))
        self.assertIn("La collectivité n'a pas encore publié de schéma pluriannuel de mise en accessibilité", text)
        self.assertNotIn("sur simple demande", text)


class ConfidentialiteTests(TestCase):
    def test_contact_du_delegue_affiche(self):
        site = SiteSettings.load()
        site.dpo_contact = ""
        site.save()
        text = text_of(self.client.get(reverse("privacy")))
        self.assertIn("demander au conservatoire les coordonnées du délégué à la protection des données", text)
        self.assertNotIn("Une question sur vos données personnelles", text)
        site.dpo_contact = "dpo@montlucon.fr — Hôtel de ville, 1 place Jean-Jaurès, 03100 Montluçon"
        site.save()
        text = text_of(self.client.get(reverse("privacy")))
        self.assertIn(
            "contacter le délégué à la protection des données de la collectivité : dpo@montlucon.fr — Hôtel de ville",
            text,
        )

    def test_la_classe_des_anciens_rendez_vous_est_mentionnee(self):
        # La classe n'est plus demandée, mais celle des anciens rendez-vous est gardée jusqu'à leur anonymisation.
        text = text_of(self.client.get(reverse("privacy")))
        self.assertIn(
            "Pour un rendez-vous plus ancien, la classe de l'élève, si elle avait été indiquée : elle n'est plus "
            "demandée.",
            text,
        )

    def test_plus_de_promesse_inexacte(self):
        text = text_of(self.client.get(reverse("privacy")))
        self.assertNotIn("hors de l'Union européenne", text)
        self.assertNotIn("ni transmises à des tiers", text)
        # Sans domaine imposé, l'e-mail au professeur peut partir vers une messagerie personnelle : la page le dit.
        self.assertIn("qui peut être une messagerie personnelle", text)
        site = SiteSettings.load()
        site.notification_domains = "montlucon.fr"
        site.save()
        text = text_of(self.client.get(reverse("privacy")))
        self.assertIn("sur la messagerie de la collectivité", text)
        self.assertNotIn("messagerie personnelle", text)

    def test_durees_reglees_par_l_installation(self):
        text = text_of(self.client.get(reverse("privacy")))
        self.assertIn("sauvegardes du serveur sont effacées au bout de 35 jours au plus", text)
        self.assertIn("journaux techniques du serveur, qui contiennent aussi l'adresse IP, sont effacés", text)
        self.assertIn("au bout de 6 mois au plus", text)
        with override_settings(RESCO_BACKUP_MAX_AGE_DAYS="21", RESCO_JOURNALD_MAX_RETENTION="90d"):
            text = text_of(self.client.get(reverse("privacy")))
            self.assertIn("effacées au bout de 35 jours au plus", text)  # les sauvegardes manuelles : 35 jours
        with override_settings(
            RESCO_BACKUP_MAX_AGE_DAYS="21", RESCO_BACKUP_MAX_AGE_OTHER_DAYS="14", RESCO_JOURNALD_MAX_RETENTION="90d"
        ):
            text = text_of(self.client.get(reverse("privacy")))
            self.assertIn("effacées au bout de 21 jours au plus", text)
            self.assertIn("au bout de 90 jours au plus", text)
        with override_settings(RESCO_JOURNALD_MAX_RETENTION="six mois"):
            text = text_of(self.client.get(reverse("privacy")))
            self.assertIn("après une durée limitée fixée par la collectivité", text)

    def test_texte_de_l_administrateur_garde(self):
        site = SiteSettings.load()
        site.privacy_notice = "Texte validé par le délégué."
        site.dpo_contact = ""
        site.save()
        text = text_of(self.client.get(reverse("privacy")))
        self.assertIn("Texte validé par le délégué.", text)
        self.assertNotIn("Quelles données", text)
        # Sous le texte de l'administrateur : toujours le moyen d'exercer ses droits.
        self.assertIn("Pour exercer vos droits", text)
        self.assertIn("Ouvrez le lien personnel reçu dans l'e-mail de votre rendez-vous", text)
        self.assertNotIn("délégué à la protection des données de la collectivité", text)

    def test_contact_du_delegue_meme_avec_le_texte_de_l_administrateur(self):
        site = SiteSettings.load()
        site.privacy_notice = "Texte validé par le délégué."
        site.dpo_contact = "dpo@montlucon.fr — Hôtel de ville, 03100 Montluçon"
        site.contact_email = "conservatoire@montlucon.fr"
        site.save()
        response = self.client.get(reverse("privacy"))
        text = text_of(response)
        self.assertIn(
            "Ou écrire au délégué à la protection des données de la collectivité : dpo@montlucon.fr — Hôtel de ville",
            text,
        )
        self.assertContains(response, '<a href="mailto:dpo@montlucon.fr">dpo@montlucon.fr</a> — Hôtel de ville')
        self.assertContains(response, '<a href="mailto:conservatoire@montlucon.fr">conservatoire@montlucon.fr</a>')

    def test_texte_standard_adresse_du_delegue_cliquable_et_lien_personnel(self):
        site = SiteSettings.load()
        site.dpo_contact = "dpo@montlucon.fr"
        site.save()
        response = self.client.get(reverse("privacy"))
        self.assertContains(response, '<a href="mailto:dpo@montlucon.fr">dpo@montlucon.fr</a>', count=2)
        text = text_of(response)
        self.assertIn("choisissez « Demander mes données ou leur effacement »", text)
        self.assertIn("saisir la CNIL", text)


class DureesTests(TestCase):
    def test_sauvegardes(self):
        self.assertEqual(retention.backup_days(), 35)
        with override_settings(RESCO_BACKUP_KEEP_DAILY="20", RESCO_BACKUP_MAX_AGE_OTHER_DAYS="10"):
            self.assertEqual(retention.backup_days(), 20)
        with override_settings(RESCO_BACKUP_MAX_AGE_DAYS="pas un nombre", RESCO_BACKUP_MAX_AGE_OTHER_DAYS="-3"):
            self.assertEqual(retention.backup_days(), 35)

    def test_journal_du_serveur(self):
        cases = {"": "6 mois", "6month": "6 mois", "1month": "1 mois", "180d": "180 jours",
                 "26w": "26 semaines", "1y": "1 an", "2years": "2 ans", "six mois": "", "0d": ""}
        for value, expected in cases.items():
            with self.subTest(value=value), override_settings(RESCO_JOURNALD_MAX_RETENTION=value):
                self.assertEqual(retention.server_log_retention(), expected)


class MentionDuFormulaireTests(PublicTestCase):
    def test_mention_avant_le_bouton_et_e_mail_au_professeur(self):
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        note = html.index("Vos données personnelles.")
        self.assertLess(note, html.index("Confirmer la réservation"))
        text = unescape(re.sub(r"\s+", " ", html))
        self.assertIn("le professeur peut recevoir par e-mail le nom, le prénom et l'instrument de l'élève", text)
        self.assertNotIn("classe", text)
        self.assertIn("délégué à la protection des données (", text)  # adresse donnée par le délégué, au départ
        self.site.dpo_contact = ""
        self.site.save()
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        self.assertNotIn("délégué à la protection des données (", unescape(re.sub(r"\s+", " ", html)))
        self.site.dpo_contact = "dpo@montlucon.fr"
        self.site.save()
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        text = unescape(re.sub(r"\s+", " ", html))
        self.assertIn(
            'ou le délégué à la protection des données (<a href="mailto:dpo@montlucon.fr">dpo@montlucon.fr</a>)', text
        )
        self.assertIn("depuis le lien personnel qui vous sera envoyé par e-mail", text)


class PiedDesEmailsTests(TestCase):
    def test_contact_du_delegue_dans_le_pied_des_e_mails(self):
        site = SiteSettings.load()
        site.dpo_contact = ""
        site.save()
        context = {"site": site, "site_url": "https://reservation.example"}
        self.assertNotIn("Délégué à la protection des données", render_to_string("emails/_footer.txt", context))
        site.dpo_contact = "dpo@montlucon.fr"
        site.save()
        footer = render_to_string("emails/_footer.txt", context)
        self.assertIn("Délégué à la protection des données : dpo@montlucon.fr", footer)


class LogoTests(TestCase):
    def test_nom_lu_egal_au_texte_affiche(self):
        html = self.client.get("/").content.decode()
        brand = re.search(r'<a class="brand"[^>]*>(.*?)</a>', html, re.S)
        self.assertIsNotNone(brand)
        self.assertNotIn("aria-label", re.search(r'<a class="brand"[^>]*>', html).group(0))
        inner = brand.group(1)
        self.assertIn("<strong>Conservatoire</strong>", inner)
        self.assertIn('<span class="brand-town">Montluçon</span>', inner)  # capitales par la feuille de style
        self.assertIn('<span class="sr-only">, accueil des réservations</span>', inner)
        self.assertNotIn("MONTLUÇON", html)

    def test_logo_suit_le_nom_de_l_etablissement(self):
        site = SiteSettings.load()
        site.organization_name = "École de musique de Commentry"
        site.save()
        html = self.client.get("/").content.decode()
        inner = re.search(r'<a class="brand"[^>]*>(.*?)</a>', html, re.S).group(1)
        self.assertIn("<strong>École de musique</strong>", inner)
        self.assertIn('<span class="brand-town">Commentry</span>', inner)
        site.organization_name = "Conservatoire Henri-Dutilleux"
        site.save()
        inner = re.search(r'<a class="brand"[^>]*>(.*?)</a>', self.client.get("/").content.decode(), re.S).group(1)
        self.assertIn("<strong>Conservatoire Henri-Dutilleux</strong>", inner)
        self.assertNotIn("brand-town", inner)

    def test_de_l_apostrophe_retire_de_la_ville(self):
        """Relecture 1 : « de » était reconnu avant « de l' » ; la ville devenait « l'Allier » (« L'ALLIER »)."""
        site = SiteSettings.load()
        site.organization_name = "Conservatoire de l'Allier"
        site.save()
        inner = re.search(r'<a class="brand"[^>]*>(.*?)</a>', self.client.get("/").content.decode(), re.S).group(1)
        self.assertIn("<strong>Conservatoire</strong>", inner)
        self.assertIn('<span class="brand-town">Allier</span>', inner)
        cases = {
            "Conservatoire de l'Allier": ("Conservatoire", "Allier"),
            "Conservatoire de l’Isle-Adam": ("Conservatoire", "Isle-Adam"),  # apostrophe courbe
            "Conservatoire d'Agglomération": ("Conservatoire", "Agglomération"),
            "Conservatoire d’Ussel": ("Conservatoire", "Ussel"),
            "Conservatoire de Lyon": ("Conservatoire", "Lyon"),  # « de L » sans apostrophe : la ville garde son L
            "Conservatoire de la Ville de Paris": ("Conservatoire de la Ville", "Paris"),
            "École de musique de l'agglomération de Montluçon": ("École de musique de l'agglomération", "Montluçon"),
            "Conservatoire Delille": ("Conservatoire Delille", ""),
        }
        for name, expected in cases.items():
            self.assertEqual(brand_parts(name), expected, name)


class LienDesAdressesTests(TestCase):
    """Filtre email_links : adresse e-mail cliquable dans un texte libre, le reste échappé."""

    def render(self, value):
        from django.template import Context, Template

        return Template("{{ value|email_links }}").render(Context({"value": value}))

    def test_adresses_et_texte(self):
        self.assertEqual(self.render(""), "")
        self.assertEqual(
            self.render("dpo@montlucon.fr — Mairie <b>"),
            '<a href="mailto:dpo@montlucon.fr">dpo@montlucon.fr</a> — Mairie &lt;b&gt;',
        )
        self.assertEqual(
            self.render("Écrire à dpo@ville.fr."), 'Écrire à <a href="mailto:dpo@ville.fr">dpo@ville.fr</a>.'
        )
        self.assertEqual(self.render("Hôtel de ville, 1 place Jean-Jaurès"), "Hôtel de ville, 1 place Jean-Jaurès")

    def test_rien_d_injecte(self):
        html = self.render('x@y.fr" onclick="alert(1) <script>')
        self.assertNotIn("<script>", html)
        self.assertNotIn('" onclick', html)
        self.assertIn('<a href="mailto:x@y.fr">x@y.fr</a>', html)
