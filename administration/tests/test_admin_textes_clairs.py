"""Textes affichés à l'administrateur : vrais, et sans commande ni nom de document interne.

- ux-agents#8 : « Ajouter un professeur » disait à la fois « Sans adresse, aucun e-mail n'est envoyé à ce
  professeur » (aide reliée au champ, la seule lue par un lecteur d'écran) et « Laissée vide, l'adresse du compte
  ci-dessus est utilisée » (note juste en dessous). C'est la seconde qui est vraie à la création.
- ux-agents#9 : la confirmation « Tout renvoyer » demandait de lancer « resco-manage sendtestemail », que
  l'administrateur ne peut pas lancer ; la page des composants tiers citait un nom de fichier du projet.
"""

import html
import re

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, make_mail, url
from core.models import OutboundEmail, SiteSettings, Teacher

NBSP = chr(0xA0)


def page_text(response):
    return html.unescape(response.content.decode())


class TeacherCreateNotificationHelpTests(AdminTestCase):
    def test_creation_une_seule_aide_et_elle_est_vraie(self):
        page = page_text(self.client.get(url("teacher_create")))
        self.assertIn("Laissée vide, l'adresse du compte ci-dessus est utilisée", page)
        self.assertNotIn("Sans adresse, aucun e-mail n'est envoyé à ce professeur", page)
        # L'aide est celle reliée au champ (aria-describedby), et elle n'apparaît qu'une fois.
        self.assertIn('aria-describedby="aide-notification_email"', page)
        self.assertEqual(page.count("Laissée vide, l'adresse du compte ci-dessus est utilisée"), 1)

    def test_creation_avec_domaines_autorises(self):
        site = SiteSettings.load()
        site.notification_domains = "conservatoire.example"
        site.save()
        page = page_text(self.client.get(url("teacher_create")))
        self.assertIn("celles qui se terminent par", page)
        self.assertIn("conservatoire.example", page)
        self.assertIn("Laissée vide, l'adresse du compte ci-dessus est utilisée si elle en fait partie", page)
        self.assertNotIn("Sans adresse, aucun e-mail n'est envoyé à ce professeur", page)

    def test_la_promesse_est_tenue(self):
        response = self.client.post(
            url("teacher_create"),
            {
                "display_name": "Élodie N'Guessan-Lefèvre",
                "discipline": "Violoncelle",
                "default_duration": "30",
                "color": "#355c7d",
                "position": "5",
                "account_email": "elodie.nguessan@conservatoire.example",
                "account_contacts": "own",
                "notify_each_event": "on",
                "digest_hour": "7",
            },
        )
        teacher = Teacher.objects.get(display_name="Élodie N'Guessan-Lefèvre")
        self.assertRedirects(response, url("teacher_edit", pk=teacher.pk))
        self.assertEqual(teacher.notification_email, "elodie.nguessan@conservatoire.example")

    def test_modification_garde_l_aide_d_origine(self):
        # Sur la fiche d'un professeur existant, un champ vide veut bien dire « aucun e-mail ».
        page = page_text(self.client.get(url("teacher_edit", pk=self.teacher.pk)))
        self.assertIn("Sans adresse, aucun e-mail n'est envoyé à ce professeur", page)
        self.assertNotIn("Laissée vide, l'adresse du compte ci-dessus est utilisée", page)


class TechnicalTextTests(AdminTestCase):
    def test_tout_renvoyer_sans_commande_du_serveur(self):
        make_mail(status=OutboundEmail.Status.FAILED)
        page = page_text(self.client.get(url("mail_retry_all")))
        self.assertNotIn("resco-manage", page)
        self.assertNotIn("sendtestemail", page)
        self.assertIn("demandez d'abord à la DSI de vérifier que l'envoi fonctionne", page)

    def test_composants_tiers_sans_nom_de_fichier_du_projet(self):
        page = page_text(self.client.get(reverse("third_party")))
        self.assertNotIn("THIRD-PARTY-NOTICES", page)
        self.assertIn("fichier des mentions de licences des composants tiers", page)


class ServedStaticFilesTests(SimpleTestCase):
    """Feuilles de style et scripts servis : leur texte (commentaires compris) est lisible par n'importe quel visiteur.
    Aucune référence de constat ni d'exigence n'y figure (elles restent dans le code Python et les gabarits)."""

    PATTERN = re.compile(
        r"(ux-agents|ux-familles|bugs-fonctionnels|complement-parcours|complement-securite|securite-applicative|"
        r"securite-exploitation|rgpd-donnees|ui-accessibilite|qualite-code)#\d+|\b(EF|ENF)-\d\d\b"
    )

    def test_aucune_reference_interne(self):
        found = []
        for finder in finders.get_finders():
            for path, storage in finder.list(["*.min.*"]):
                if not path.endswith((".css", ".js")):
                    continue
                with storage.open(path) as handle:
                    content = handle.read().decode("utf-8", "replace")
                found += [f"{path} : {match.group(0)}" for match in self.PATTERN.finditer(content)]
        self.assertEqual(found, [])
