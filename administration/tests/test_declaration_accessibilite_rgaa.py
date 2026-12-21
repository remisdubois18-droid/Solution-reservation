"""Audit ACC-01 : déclaration d'accessibilité complète au sens du modèle du RGAA 4.1, et schéma pluriannuel relié.

L'audit RGAA lui-même est fait hors du logiciel. Le logiciel doit permettre de publier ce qu'il donne (état, date,
résultats, auteurs, contenus non accessibles, environnement de test, outils, pages vérifiées) et de relier le schéma
pluriannuel et le plan d'action de l'année ; et dire à l'administrateur ce qui manque. Rien n'est rempli par défaut :
les valeurs des tests sont fictives (exemple.fr).
"""

import re
from html import unescape

from django.template.loader import render_to_string
from django.urls import reverse

from administration import views_settings
from administration.forms_admin import SUBJECTS_BY_KEY, SiteSettingsForm
from administration.tests.admin_helpers import AdminTestCase
from core.models import SecurityEvent, SiteSettings

PAGE = reverse("administration:settings_subject", kwargs={"subject": "accessibilite"})
FIELDS = SUBJECTS_BY_KEY["accessibilite"].fields

AUDIT = {
    "accessibility_status": "partial",
    "accessibility_date": "2027-03-15",
    "accessibility_results": "60 % des critères du RGAA version 4.1 sont respectés.",
    "accessibility_auditor": "Cabinet Exemple",
    "accessibility_non_compliant": "Non-conformités : la grille de l'agenda.\n\nDérogations : aucune.",
    "accessibility_test_environment": "Navigateur Exemple avec lecteur d'écran Exemple",
    "accessibility_tools": "Outil Exemple",
    "accessibility_pages": "Accueil https://rdv.exemple.fr/\nRéservation https://rdv.exemple.fr/reserver",
    "accessibility_schema_url": "https://www.exemple.fr/schema",
    "accessibility_plan_url": "https://www.exemple.fr/plan",
}


def text_of(response):
    text = unescape(re.sub(r"<[^>]+>", " ", response.content.decode())).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text)


def fill(**overrides):
    site = SiteSettings.load()
    values = {**AUDIT, **overrides}
    for name, value in values.items():
        if name != "accessibility_date":
            setattr(site, name, value)
    site.save()
    return site


class ReglagesTests(AdminTestCase):
    def test_tous_les_champs_du_modele_rgaa_sont_reglables(self):
        """État, date, résultats, auditeurs, contenus non accessibles, environnement, outils, pages, schéma, plan."""
        self.assertEqual(set(FIELDS), set(AUDIT))
        html = self.client.get(PAGE).content.decode()
        for name in AUDIT:
            self.assertIn(f'name="{name}"', html, name)

    def test_vides_par_defaut_rien_n_est_invente(self):
        site = SiteSettings.load()
        for name in (
            "accessibility_results",
            "accessibility_auditor",
            "accessibility_non_compliant",
            "accessibility_test_environment",
            "accessibility_tools",
            "accessibility_pages",
            "accessibility_schema_url",
            "accessibility_plan_url",
        ):
            self.assertEqual(getattr(site, name), "", name)
        self.assertEqual(site.accessibility_status, "non")

    def test_enregistrement_et_journal(self):
        data = {**AUDIT, "accessibility_auditor": "  Cabinet   Exemple ", "accessibility_tools": "  Outil Exemple\n"}
        response = self.client.post(PAGE, data)
        self.assertRedirects(response, PAGE)
        site = SiteSettings.load()
        self.assertEqual(site.accessibility_auditor, "Cabinet Exemple")
        self.assertEqual(site.accessibility_tools, "Outil Exemple")
        self.assertEqual(site.accessibility_pages, AUDIT["accessibility_pages"])
        changes = SecurityEvent.objects.filter(kind="admin_settings_updated").latest("id").detail["changes"]
        self.assertEqual(changes["accessibility_auditor"], {"old": "", "new": "Cabinet Exemple"})
        # Textes longs : longueur et empreinte seulement, comme les résultats.
        for name in ("accessibility_non_compliant", "accessibility_test_environment", "accessibility_tools"):
            self.assertIn("caractères", changes[name]["new"], name)

    def test_page_du_reglage_dit_ce_qui_manque(self):
        """Champs obligatoires vides : liste « La déclaration d'accessibilité est incomplète », avec un lien par champ."""
        html = self.client.get(PAGE).content.decode()
        self.assertIn('id="accessibilite-a-completer"', html)
        for anchor in (
            "id_accessibility_results",
            "id_accessibility_auditor",
            "id_accessibility_non_compliant",
            "id_accessibility_test_environment",
            "id_accessibility_tools",
            "id_accessibility_pages",
            "id_accessibility_schema_url",
            "id_accessibility_plan_url",
        ):
            self.assertIn(f'href="#{anchor}"', html, anchor)
        # Liste des sujets : le nombre de mentions à compléter.
        settings_list = text_of(self.client.get(reverse("administration:settings")))
        self.assertIn("8 mentions à compléter", settings_list)

    def test_rien_a_signaler_quand_tout_est_rempli(self):
        fill()
        html = self.client.get(PAGE).content.decode()
        self.assertNotIn('id="accessibilite-a-completer"', html)
        self.assertNotIn("à compléter", text_of(self.client.get(reverse("administration:settings"))))

    def test_ce_qui_manque_suit_les_reglages(self):
        site = fill(accessibility_tools="", accessibility_schema_url="")
        self.assertEqual(
            [name for name, _ in site.accessibility_missing()], ["accessibility_tools", "accessibility_schema_url"]
        )
        # Totalement conforme : aucune liste de contenus non accessibles à exiger.
        site = fill(accessibility_status="full", accessibility_non_compliant="")
        self.assertEqual(site.accessibility_missing(), [])
        # Plan d'action vide : exigé aussi (même adresse que le schéma s'il est publié sur sa page).
        site = fill(accessibility_plan_url="")
        self.assertEqual([name for name, _ in site.accessibility_missing()], ["accessibility_plan_url"])

    def test_envoi_refuse_la_liste_reste_celle_des_reglages_enregistres(self):
        fill()
        response = self.client.post(PAGE, {**AUDIT, "accessibility_tools": "", "accessibility_schema_url": "pas une adresse"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('id="accessibilite-a-completer"', response.content.decode())


class PagePubliqueTests(AdminTestCase):
    def test_declaration_complete(self):
        fill()
        response = self.client.get(reverse("accessibility"))
        text = text_of(response)
        self.assertIn("est partiellement conforme avec le référentiel", text)
        self.assertIn("L'audit de conformité réalisé par Cabinet Exemple révèle que : 60 % des critères", text)
        self.assertIn("Contenus non accessibles Non-conformités : la grille de l'agenda.", text)
        self.assertIn("Environnement de test Navigateur Exemple avec lecteur d'écran Exemple", text)
        self.assertIn("Outils pour évaluer l'accessibilité Outil Exemple", text)
        self.assertIn("Pages du site ayant fait l'objet de la vérification de conformité Accueil", text)
        self.assertIn("Cette déclaration a été établie le", text)
        self.assertContains(response, 'href="https://www.exemple.fr/schema"')
        self.assertContains(response, 'href="https://www.exemple.fr/plan"')

    def test_sans_audit_rien_d_invente(self):
        text = text_of(self.client.get(reverse("accessibility")))
        self.assertIn("Aucun audit de conformité n'a encore été réalisé", text)
        for absent in ("L'audit de conformité réalisé par", "Environnement de test", "Outils pour évaluer", "Pages du site ayant"):
            self.assertNotIn(absent, text)
        self.assertIn("La collectivité n'a pas encore publié de schéma pluriannuel", text)

    def test_resultats_sans_liste_des_contenus_non_accessibles(self):
        """Liste vide : rien n'est affirmé (elle peut être dans les résultats d'une version précédente)."""
        fill(accessibility_non_compliant="", accessibility_auditor="")
        text = text_of(self.client.get(reverse("accessibility")))
        self.assertNotIn("Contenus non accessibles", text)
        self.assertNotIn("L'audit de conformité réalisé par", text)

    def test_auditeurs_ou_contenus_sans_resultats(self):
        fill(accessibility_results="", accessibility_non_compliant="")
        text = text_of(self.client.get(reverse("accessibility")))
        self.assertIn("L'audit de conformité a été réalisé par Cabinet Exemple. Ses résultats seront publiés ici.", text)
        self.assertNotIn("Aucun audit de conformité", text)
        fill(accessibility_results="", accessibility_auditor="")
        text = text_of(self.client.get(reverse("accessibility")))
        self.assertNotIn("Aucun audit de conformité", text)
        self.assertIn("Contenus non accessibles Non-conformités", text)

    def test_schema_sans_plan_rien_n_est_annonce(self):
        fill(accessibility_plan_url="")
        response = self.client.get(reverse("accessibility"))
        self.assertNotIn("plan d'action de l'année", text_of(response))
        self.assertContains(response, 'href="https://www.exemple.fr/schema"')

    def test_listes_une_ligne_un_element_echappe(self):
        fill(accessibility_pages="Accueil\n\n<b>Réserver</b>", accessibility_tools="Outil Exemple")
        html = self.client.get(reverse("accessibility")).content.decode()
        self.assertIn("<ul><li>Accueil</li><li>&lt;b&gt;Réserver&lt;/b&gt;</li></ul>", html)
        self.assertIn("<ul><li>Outil Exemple</li></ul>", html)


class LectureSeuleTests(AdminTestCase):
    def test_consultation_seule_sans_consigne_ni_lien(self):
        """Consultation seule : la liste reste, sans consigne « Remplissez » ni liens vers des champs désactivés."""
        form = SiteSettingsForm(instance=SiteSettings.load(), subject="accessibilite")
        html = render_to_string(
            "administration/admin_settings_subject.html",
            {
                "form": form,
                "subject": SUBJECTS_BY_KEY["accessibilite"],
                "readonly": True,
                "accessibility_missing": views_settings._accessibility_missing(form),
                "back_url": "/",
                "site": SiteSettings.load(),
            },
        )
        self.assertIn('id="accessibilite-a-completer"', html)
        self.assertIn("les résultats de l&#x27;audit", html)
        self.assertNotIn('href="#id_accessibility_results"', html)
        self.assertNotIn("Remplissez ces mentions", html)
