"""Textes du site modifiables (version 0.7.0-rc5, core/site_texts.py).

- Chaque texte de la liste est affiché par un gabarit (ou lu par le code, pour les motifs d'annulation), et chaque
  balise {% texte %} des gabarits vise un texte connu.
- Le texte d'origine est celui d'avant : sans texte modifié, pages et e-mails sont inchangés.
- Un texte modifié s'affiche dans les pages (échappé, retours à la ligne gardés) et dans les e-mails (variables
  remplacées) ; un texte d'une clé retirée est ignoré.
- Les règles de saisie (longueur, variables, liste des motifs) refusent ce qui casserait une page.
"""

import pathlib
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.template import engines
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core import site_texts
from core.models import OutboundEmail, SiteText
from core.services import mail
from core.tests.factories import make_booking, make_teacher, next_weekday

ROOT = pathlib.Path(settings.BASE_DIR)
TEMPLATE_DIRS = ("core/templates", "public/templates", "personal/templates")
TAG = re.compile(r"""\{%\s*texte(?:_present)?\s+["']([^"']+)["']""")
# Lu par le code et non par un gabarit : la liste des motifs (personal.forms.CancelForm, site_texts.cancel_reasons).
READ_BY_CODE = {"annulation.motifs"}


def template_keys():
    keys = {}
    for folder in TEMPLATE_DIRS:
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in (".html", ".txt"):
                for key in TAG.findall(path.read_text(encoding="utf-8")):
                    keys.setdefault(key, []).append(str(path.relative_to(ROOT)))
    return keys


class ListeDesTextesTests(SimpleTestCase):
    def test_chaque_texte_est_affiche(self):
        used = set(template_keys()) | READ_BY_CODE
        self.assertEqual(sorted(set(site_texts.TEXTS) - used), [], "Textes de core/site_texts.py jamais affichés")

    def test_chaque_balise_vise_un_texte_connu(self):
        unknown = {key: paths for key, paths in template_keys().items() if key not in site_texts.TEXTS}
        self.assertEqual(unknown, {})

    def test_cles_uniques_places_connues_textes_d_origine_valides(self):
        self.assertEqual(len(site_texts.TEXTS), len(site_texts.TEXTS_LIST))
        for definition in site_texts.TEXTS_LIST:
            with self.subTest(key=definition.key):
                self.assertIn(definition.place, site_texts.PLACES)
                self.assertLessEqual(len(definition.key), 80)  # SiteText.key
                # Le texte d'origine passe ses propres règles : « Enregistrer » sans rien changer ne bloque jamais.
                self.assertEqual(site_texts.check(definition, definition.default), definition.default)

    def test_chaque_place_a_des_textes(self):
        for place, title, texts in site_texts.by_place():
            with self.subTest(place=place):
                self.assertTrue(texts, title)


class ReglesDeSaisieTests(SimpleTestCase):
    def test_titre_sur_une_ligne(self):
        definition = site_texts.TEXTS["accueil.titre"]
        self.assertEqual(site_texts.check(definition, " Prendre\r\n  rendez-vous\t "), "Prendre rendez-vous")

    def test_paragraphes_gardes(self):
        definition = site_texts.TEXTS["accueil.annonce"]
        value = site_texts.check(definition, "Fermé du 20 au 31.\r\n\r\n\r\n\r\nBonnes fêtes\x07 !")
        self.assertEqual(value, "Fermé du 20 au 31.\n\nBonnes fêtes !")

    def test_variables(self):
        definition = site_texts.TEXTS["emails.rappel.objet"]
        self.assertEqual(site_texts.check(definition, "Rappel { date } à {heure}"), "Rappel { date } à {heure}")
        with self.assertRaisesMessage(ValidationError, "{nom}"):
            site_texts.check(definition, "Rappel pour {nom}")
        with self.assertRaisesMessage(ValidationError, "Retirez les accolades"):
            site_texts.check(site_texts.TEXTS["accueil.titre"], "Réserver {date}")
        self.assertEqual(
            site_texts.fill("Le {date} à {heure} {autre}", {"date": "lundi", "heure": "9:00"}),
            "Le lundi à 9:00 {autre}",
        )

    def test_motifs(self):
        definition = site_texts.TEXTS["annulation.motifs"]
        self.assertEqual(
            site_texts.check(definition, " Maladie \n\n Grève des transports \n"), "Maladie\nGrève des transports"
        )
        for value, message in (
            ("Maladie\nAutre", "est toujours proposé en dernier"),
            ("Maladie\nmaladie", "écrit deux fois"),
            ("Maladie\n!!!", "au moins une lettre"),
            ("x" * 81, "80 caractères au plus par ligne"),
            ("\n".join(f"Motif {n}" for n in range(11)), "10 motifs au plus"),
            ("", "Écrivez un texte"),
        ):
            with self.subTest(value=value[:20]), self.assertRaisesMessage(ValidationError, message):
                site_texts.check(definition, value)


class PagesEtEmailsTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Alice Martin")
        make_teacher("Bruno Petit")  # deux professeurs : l'accueil propose le choix (un seul : redirection)
        self.booking = make_booking(self.teacher, next_weekday(1, 14, 30), status="confirmed")

    def set_text(self, key, text):
        SiteText.objects.update_or_create(key=key, defaults={"text": text})

    def test_motifs_proposes(self):
        self.assertEqual(
            site_texts.cancel_reasons(),
            [
                ("maladie", "Maladie"),
                ("empechement", "Empêchement"),
                ("erreur-de-date-ou-dhoraire", "Erreur de date ou d'horaire"),
                ("rendez-vous-plus-necessaire", "Rendez-vous plus nécessaire"),
                ("autre", "Autre"),
            ],
        )
        self.set_text("annulation.motifs", "Grève\nMaladie")
        self.assertEqual(site_texts.cancel_reasons(), [("greve", "Grève"), ("maladie", "Maladie"), ("autre", "Autre")])

    def test_accueil_d_origine_puis_modifie(self):
        response = Client().get(reverse("public:home"))
        self.assertContains(response, "<h1>Réserver un créneau</h1>", html=True)
        self.assertContains(response, "Avec quel professeur souhaitez-vous réserver\u00a0?")
        self.assertNotContains(response, "annonce-box")
        self.set_text("accueil.titre", "Prendre <rendez-vous>")
        self.set_text("accueil.intro", "Ligne 1\nLigne 2")
        self.set_text("accueil.annonce", "Fermé pendant les vacances.")
        response = Client().get(reverse("public:home"))
        self.assertContains(response, "<h1>Prendre &lt;rendez-vous&gt;</h1>")
        self.assertContains(response, "<p>Ligne 1<br>Ligne 2</p>")
        self.assertContains(response, 'class="annonce-box"')
        self.assertContains(response, "Fermé pendant les vacances.")

    def test_message_d_information_aussi_sur_le_choix_du_creneau(self):
        self.set_text("accueil.annonce", "Fermé pendant les vacances.")
        response = Client().get(reverse("public:availability", kwargs={"teacher_id": self.teacher.pk}))
        self.assertContains(response, "Fermé pendant les vacances.")

    def test_texte_d_une_cle_retiree_ignore(self):
        self.set_text("ancienne.cle", "rien")
        self.assertEqual(site_texts.Texts().custom(), {})

    def test_une_seule_lecture_par_page(self):
        """La page d'accueil affiche plusieurs textes (titre, phrase, question, encadré) : une seule lecture en base."""
        self.set_text("accueil.titre", "Prendre rendez-vous")
        with CaptureQueriesContext(connection) as captured:
            Client().get(reverse("public:home"))
        statements = [query["sql"] for query in captured.captured_queries]
        self.assertEqual(sum('"core_sitetext"' in sql for sql in statements), 1)

    def render_email(self, kind, **extra):
        context = mail.booking_context(self.booking, link="https://exemple.invalid/lien", **extra)
        engine = engines["text"]
        subject = " ".join(engine.get_template(f"emails/{kind}.subject.txt").render(context).split())
        body = engine.get_template(f"emails/{kind}.txt").render(context)
        return subject, body, context

    def test_e_mails_d_origine(self):
        subject, body, context = self.render_email("family_reminder")
        self.assertEqual(subject, f"Rappel : rendez-vous le {context['day_label']} à {context['start_label']}")
        self.assertTrue(body.startswith("Bonjour,\n"))
        self.assertIn("Nous vous rappelons votre rendez-vous.", body)
        self.assertIn("Ce message est envoyé automatiquement, merci de ne pas y répondre.", body)

    def test_e_mails_modifies(self):
        self.set_text("emails.rappel.objet", "N'oubliez pas : {date}, {heure}")
        self.set_text("emails.rappel.phrase", "Petit rappel <important> :")
        self.set_text("emails.salutation", "Madame, Monsieur,")
        self.set_text("emails.ne_pas_repondre", "Pour nous écrire, utilisez l'adresse du conservatoire.")
        subject, body, context = self.render_email("family_reminder")
        self.assertEqual(subject, f"N'oubliez pas : {context['day_label']}, {context['start_label']}")
        self.assertTrue(body.startswith("Madame, Monsieur,\n"))
        self.assertIn("Petit rappel <important> :", body)  # e-mail en texte : rien n'est échappé
        self.assertIn("Pour nous écrire, utilisez l'adresse du conservatoire.", body)

    def test_chaque_e_mail_modifiable(self):
        cases = {
            "family_confirmation": ("emails.confirmation.objet", "emails.confirmation.phrase", {}),
            "family_confirm_request": ("emails.a_confirmer.objet", "emails.a_confirmer.phrase", {}),
            "family_moved": ("emails.deplace.objet", "emails.deplace.phrase", {"previous_day_label": "lundi 1er juin"}),
            "family_cancelled": ("emails.annule.objet", "emails.annule.phrase", {}),
        }
        for kind, (subject_key, sentence_key, extra) in cases.items():
            with self.subTest(kind=kind):
                if kind == "family_confirm_request":
                    self.booking.status = "pending"
                self.set_text(subject_key, f"OBJET {kind} {{date}}")
                self.set_text(sentence_key, f"PHRASE {kind}")
                subject, body, context = self.render_email(kind, **extra)
                self.assertEqual(subject, f"OBJET {kind} {context['day_label']}")
                self.assertIn(f"PHRASE {kind}", body)

    def test_une_seule_lecture_par_e_mail_et_par_serie(self):
        """Objet et texte d'un e-mail : une lecture ; une série d'e-mails (annulation en masse) : une seule aussi."""
        self.set_text("emails.annule.objet", "Annulé : {date}")

        def readings(prepare):
            with CaptureQueriesContext(connection) as captured:
                prepare()
            return sum('"core_sitetext"' in query["sql"] for query in captured.captured_queries)

        context = mail.booking_context(self.booking)
        self.assertEqual(readings(lambda: mail.enqueue("family_cancelled", "a@exemple.fr", context, "essai:1")), 1)

        def series():
            with site_texts.shared():
                for number in range(3):
                    mail.enqueue("family_cancelled", "a@exemple.fr", context, f"essai:serie:{number}")

        self.assertEqual(readings(series), 1)
        self.assertEqual(OutboundEmail.objects.filter(dedupe_key__startswith="essai:").count(), 4)
        # Hors du bloc, le texte modifié entre-temps compte aussitôt.
        self.set_text("emails.annule.objet", "Nouvel objet")
        email = mail.enqueue("family_cancelled", "a@exemple.fr", context, "essai:2")
        self.assertEqual(email.subject, "Nouvel objet")

    def test_motifs_dans_la_page_d_annulation(self):
        # Page de la famille : personal/tests/test_cancel.py (CancelReasonTests) ; ici, la liste lue en base.
        self.set_text("annulation.motifs", "Grève")
        self.assertNotIn(("maladie", "Maladie"), site_texts.cancel_reasons())


class MigrationDesTextesTests(TransactionTestCase):
    BEFORE = [("core", "0033_responsable_et_delegue")]
    AFTER = [("core", "0034_textes_du_site")]

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def tables(self):
        return set(connection.introspection.table_names())

    def staff_columns(self):
        with connection.cursor() as cursor:
            return {column.name for column in connection.introspection.get_table_description(cursor, "core_staffuser")}

    def test_aller_et_retour(self):
        self.migrate(self.BEFORE)
        self.assertNotIn("core_sitetext", self.tables())
        self.assertNotIn("can_edit_texts", self.staff_columns())
        self.migrate(self.AFTER)
        self.assertIn("core_sitetext", self.tables())
        self.assertIn("can_edit_texts", self.staff_columns())
        self.migrate(self.BEFORE)
        self.assertNotIn("core_sitetext", self.tables())
