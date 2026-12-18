"""Liste de blocage (EF-24) : administration des adresses et des domaines, blocage depuis une annulation."""

import datetime as dt
import re
from html import unescape

from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core.models import BlockedEmail, Booking, BulkCancellation
from core.tests.factories import make_booking, make_teacher, next_weekday

Kind = BlockedEmail.Kind


class BlocklistPageTests(AdminTestCase):
    def post(self, **data):
        return self.client.post(url("blocklist"), data)

    def test_ajout_d_une_adresse_sous_forme_canonique(self):
        response = self.post(kind="address", value=" Robot+1@Spam.Example ", reason="Robot du 12/10")
        self.assertRedirects(response, url("blocklist"), fetch_redirect_response=False)
        entry = BlockedEmail.objects.get()
        self.assertEqual((entry.kind, entry.value, entry.reason), ("address", "robot@spam.example", "Robot du 12/10"))
        self.assertEqual(entry.created_by, self.admin)
        event = self.events("admin_blocklist_added").get()
        self.assertEqual(event.detail, {"entry": entry.pk, "rule_kind": "address", "source": "manual"})
        self.assertNotIn("robot", str(event.detail))  # pas d'adresse dans le journal

    def test_ajout_d_un_domaine(self):
        self.post(kind="domain", value="@Spam.Example")
        self.assertEqual(BlockedEmail.objects.get().value, "spam.example")
        self.assertEqual(self.events("admin_blocklist_added").get().detail["domain"], "spam.example")

    def test_valeurs_invalides_et_doublons(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="spam.example")
        for data, message in [
            ({"kind": "address", "value": "pas une adresse"}, "Saisissez une adresse e-mail valide"),
            ({"kind": "domain", "value": "fr"}, "Saisissez un nom de domaine valide"),
            ({"kind": "domain", "value": "SPAM.example"}, "est déjà bloqué"),
            ({"kind": "autre", "value": "x"}, "Sélectionnez un choix valide"),
            ({"kind": "domain", "value": ""}, "Indiquez l'adresse ou le domaine"),
        ]:
            with self.subTest(data=data):
                response = self.post(**data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, unescape(response.content.decode()))
                self.assertContains(response, 'class="error-summary"')
        self.assertEqual(BlockedEmail.objects.count(), 1)

    def test_messagerie_grand_public_demande_une_confirmation(self):
        response = self.post(kind="domain", value="gmail.com")
        self.assertIn("messagerie grand public", unescape(response.content.decode()))
        self.assertFalse(BlockedEmail.objects.exists())
        self.post(kind="domain", value="gmail.com", confirm_public="on")
        self.assertTrue(BlockedEmail.objects.filter(value="gmail.com").exists())

    def test_liste_et_masquage_des_adresses(self):
        BlockedEmail.objects.create(kind=Kind.ADDRESS, value="jean.robot@spam.example", reason="Robot")
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="spam.example")
        response = self.client.get(url("blocklist"))
        self.assertContains(response, "jean.robot@spam.example")
        self.assertContains(response, "<caption")
        # Administrateur sans accès à toutes les coordonnées : adresses masquées, domaines visibles.
        other = self.make_agent(role="admin", contacts="own")
        login(self.client, other)
        response = self.client.get(url("blocklist"))
        self.assertNotContains(response, "jean.robot@")
        self.assertContains(response, "je…@spam.example")
        self.assertContains(response, "spam.example")

    def test_suppression_apres_confirmation(self):
        entry = BlockedEmail.objects.create(kind=Kind.DOMAIN, value="spam.example")
        response = self.client.get(url("blocklist_delete", pk=entry.pk))
        self.assertContains(response, "Débloquer «\u00a0spam.example\u00a0»\u00a0?")
        self.assertTrue(BlockedEmail.objects.exists())
        response = self.client.post(url("blocklist_delete", pk=entry.pk))
        self.assertRedirects(response, url("blocklist"), fetch_redirect_response=False)
        self.assertFalse(BlockedEmail.objects.exists())
        self.assertEqual(self.events("admin_blocklist_removed").get().detail["entry"], entry.pk)


class FromOperationTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        start = next_weekday(1, hour=9)
        emails = ["Robot+1@spam.example", "robot@spam.example", "autre@spam.example", "x@gmail.com"]
        bookings = [
            make_booking(teacher, start + dt.timedelta(hours=n), email=email, status=Booking.Status.CANCELLED)
            for n, email in enumerate(emails)
        ]
        self.operation = BulkCancellation.objects.create(
            key="1" * 32, created_by=self.admin, reason="Réservation frauduleuse",
            cancelled_ids=[booking.pk for booking in bookings],
        )

    def test_proposition_par_defaut(self):
        response = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        html = unescape(response.content.decode())
        self.assertEqual(response.status_code, 200)
        # Adresses canoniques et dédoublonnées, toutes cochées ; domaines grand public non cochés.
        self.assertIn("autre@spam.example", html)
        self.assertIn("robot@spam.example", html)
        self.assertNotIn("robot+1@", html)
        self.assertIn("gmail.com (messagerie grand public)", html)
        # Aucun domaine n'est coché d'office (un lot frauduleux réutilise souvent de vraies adresses).
        self.assertNotRegex(html, r'name="domains" value="[0-9a-f]+"[^>]*checked')
        self.assertEqual(len(re.findall(r'name="addresses" value="[0-9a-f]{24}"[^>]*checked', html)), 3)
        # Les valeurs des cases ne sont ni des positions ni des adresses en clair.
        self.assertNotIn('value="robot@spam.example"', html)
        self.assertIn("Annulation en masse n°", html)

    def keys(self, response, name):
        return re.findall(rf'name="{name}" value="([0-9a-f]{{24}})"', response.content.decode())

    def test_blocage_de_la_selection(self):
        page = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        addresses, domains = self.keys(page, "addresses"), self.keys(page, "domains")  # domaines : gmail, spam
        response = self.client.post(
            url("blocklist_from_operation", pk=self.operation.pk),
            {"addresses": addresses, "domains": [domains[1]], "reason": "Annulation 1"},
        )
        self.assertRedirects(response, url("blocklist"), fetch_redirect_response=False)
        self.assertEqual(
            sorted(BlockedEmail.objects.values_list("kind", "value")),
            [("address", "autre@spam.example"), ("address", "robot@spam.example"), ("address", "x@gmail.com"),
             ("domain", "spam.example")],
        )
        self.assertIn("Adresses et domaines bloqués\u00a0: 4.", messages_of(response))
        self.assertEqual(self.events("admin_blocklist_added").count(), 4)
        # Déjà bloquées : seul le domaine grand public reste proposé.
        response = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        self.assertNotContains(response, 'name="addresses"')
        self.assertContains(response, "gmail.com (messagerie grand public)")
        gmail = self.keys(response, "domains")[0]
        self.client.post(
            url("blocklist_from_operation", pk=self.operation.pk), {"domains": [gmail], "confirm_public": "on"}
        )
        response = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        self.assertContains(response, "Rien à bloquer")

    def test_double_envoi_ne_bloque_pas_ce_qui_n_a_pas_ete_coche(self):
        page = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        first_address = self.keys(page, "addresses")[0]  # autre@spam.example
        for _ in range(2):
            self.client.post(url("blocklist_from_operation", pk=self.operation.pk), {"addresses": [first_address]})
        self.assertEqual(list(BlockedEmail.objects.values_list("value", flat=True)), ["autre@spam.example"])

    def test_domaine_grand_public_et_choix_invalides(self):
        page = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        gmail = self.keys(page, "domains")[0]
        response = self.client.post(url("blocklist_from_operation", pk=self.operation.pk), {"domains": [gmail]})
        self.assertIn("messagerie grand public", unescape(response.content.decode()))
        response = self.client.post(url("blocklist_from_operation", pk=self.operation.pk), {"addresses": ["99"]})
        self.assertEqual(response.status_code, 200)
        response = self.client.post(url("blocklist_from_operation", pk=self.operation.pk), {})
        self.assertIn("Cochez au moins une adresse ou un domaine", unescape(response.content.decode()))
        self.assertNotContains(response, 'href="#id_addresses"')
        self.assertFalse(BlockedEmail.objects.exists())

    def test_adresses_masquees_sans_habilitation(self):
        login(self.client, self.make_agent(role="admin", contacts="none"))
        response = self.client.get(url("blocklist_from_operation", pk=self.operation.pk))
        self.assertNotContains(response, "autre@spam.example")
        self.assertContains(response, "au…@spam.example (adresse n°1)")

    def test_operation_inconnue(self):
        self.assertEqual(self.client.get(url("blocklist_from_operation", pk=999999)).status_code, 404)


class ImportTests(AdminTestCase):
    """Import d'un fichier de domaines depuis la page « Liste de blocage », et retrait d'un import."""

    def upload(self, content, name="domaines.txt", reason="e-mails temporaires"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        if isinstance(content, str):
            content = content.encode("utf-8")
        data = {"import-file": SimpleUploadedFile(name, content, content_type="text/plain"), "import-reason": reason}
        return self.client.post(url("blocklist_import"), data)

    def test_import_d_un_fichier_texte(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="deja.example")
        content = (
            "Liste des domaines\n"  # ligne de titre : écartée
            "# commentaire\n\n"
            "yopmail.com\r\nMailinator.COM\nmail.yopmail.net\n"
            "deja.example\nyopmail.com\n"  # déjà présent, doublon du fichier
            "gmail.com\norange.fr\n"  # messageries grand public : jamais bloquées par un import
            "pas un domaine\nfr\n"
        )
        response = self.upload(content)
        self.assertRedirects(response, url("blocklist"), fetch_redirect_response=False)
        imported = BlockedEmail.objects.exclude(value="deja.example")
        self.assertEqual(
            sorted(imported.values_list("value", flat=True)), ["mail.yopmail.net", "mailinator.com", "yopmail.com"]
        )
        reasons = set(imported.values_list("reason", flat=True))
        self.assertEqual(len(reasons), 1)
        self.assertRegex(reasons.pop(), r"^Import du \d\d/\d\d/\d{4} à \d\dh\d\d : e-mails temporaires$")
        self.assertTrue(all(entry.created_by == self.admin for entry in imported))
        self.assertFalse(BlockedEmail.objects.filter(value__in=["gmail.com", "orange.fr"]).exists())
        event = self.events("admin_blocklist_imported").get()
        self.assertEqual(
            event.detail,
            {"added": 3, "source": "import", "skipped_invalid": 3, "skipped_public": 2, "skipped_existing": 2},
        )
        message = " ".join(messages_of(self.client.get(url("blocklist"))))
        self.assertIn("Domaines bloqués\u00a0: 3.", message)
        self.assertIn("2 messagerie(s) grand public ignorée(s)", message)

    def test_fichier_csv_et_encodage_windows(self):
        content = "domaine;motif\nspam-un.example;robot\n\"spam-deux.example\",x\nspam-trois.example\tz\n"
        self.upload(content.encode("cp1252"), name="liste.csv")
        self.assertEqual(
            sorted(BlockedEmail.objects.values_list("value", flat=True)),
            ["spam-deux.example", "spam-trois.example", "spam-un.example"],
        )

    def test_relancer_le_meme_import_n_ajoute_rien(self):
        self.upload("a.example\nb.example\n")
        self.upload("a.example\nb.example\n")
        self.assertEqual(BlockedEmail.objects.count(), 2)
        self.assertEqual(self.events("admin_blocklist_imported").order_by("pk").last().detail["skipped_existing"], 2)

    def test_fichiers_refuses(self):
        from administration import views_blocklist

        for content, message in [
            (b"", "Le fichier choisi est vide."),
            (b"\x00\x01\x02binaire", "pas un fichier texte lisible"),
            (b"a.example\n" * (views_blocklist.IMPORT_MAX_BYTES // 10 + 1), "dépasse 900"),
        ]:
            with self.subTest(message=message):
                # Audit ui-accessibilite#5 : l'erreur n'était qu'un bandeau en haut de page, après une redirection.
                # La page est maintenant affichée de nouveau, l'erreur sous le champ, avec le résumé des erreurs.
                self.assertImportError(self.upload(content), message)
        response = self.client.post(url("blocklist_import"), {"import-reason": "x"})
        self.assertImportError(response, "Choisissez le fichier")
        self.assertFalse(BlockedEmail.objects.exists())
        self.assertFalse(self.events("admin_blocklist_imported").exists())

    def assertImportError(self, response, message):
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("<title>Erreur&nbsp;: Adresses bloquées · Administration", html)
        self.assertIn('id="error-summary"', html)
        self.assertIn("data-focus-on-load", html)
        self.assertIn('href="#id_import-file"', html)
        field = re.search(r'<input[^>]*name="import-file"[^>]*>', html).group(0)
        self.assertIn('aria-invalid="true"', field)
        self.assertIn('aria-describedby="aide-import-file erreur-import-file"', field)
        error = re.search(r'<ul class="errorlist" id="erreur-import-file">(.*?)</ul>', html, re.S).group(1)
        self.assertIn(message, error)
        self.assertEqual(messages_of(response), [])  # plus de bandeau en haut de page

    def test_get_refuse_et_droits(self):
        self.assertEqual(self.client.get(url("blocklist_import")).status_code, 405)
        professor = self.make_agent(role="professor", teacher=self.teacher)  # version 1.4.0 : sans les réglages
        login(self.client, professor)
        self.upload("a.example\n")
        self.assertFalse(BlockedEmail.objects.exists())

    def test_retirer_un_import(self):
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="manuel.example", reason="Robot du 12/10")
        self.upload("a.example\nb.example\n")
        page_html = self.client.get(url("blocklist")).content.decode()
        self.assertIn("Débloquer cet import", page_html)
        link = re.search(r'href="([^"]+/import/[^"]+/retirer)"', page_html).group(1)
        response = self.client.get(link)
        self.assertContains(response, "Débloquer les 2 entrées de l")
        self.assertEqual(BlockedEmail.objects.count(), 3)
        response = self.client.post(link)
        self.assertRedirects(response, url("blocklist"), fetch_redirect_response=False)
        self.assertEqual(list(BlockedEmail.objects.values_list("value", flat=True)), ["manuel.example"])
        self.assertEqual(self.events("admin_blocklist_import_removed").get().detail, {"removed": 2})
        response = self.client.post(link)  # déjà retiré : rien ne se passe
        self.assertEqual(BlockedEmail.objects.count(), 1)

    def test_recherche_et_affichage_limite(self):
        from administration import views_blocklist

        BlockedEmail.objects.bulk_create(
            BlockedEmail(kind=Kind.DOMAIN, value=f"spam{number:04d}.example")
            for number in range(views_blocklist.DISPLAY_LIMIT + 50)
        )
        BlockedEmail.objects.create(kind=Kind.ADDRESS, value="jean.robot@autre.example")
        response = self.client.get(url("blocklist"))
        self.assertContains(response, f"Adresses et domaines bloqués ({views_blocklist.DISPLAY_LIMIT + 51})")
        self.assertContains(response, "Seules les 200 premières entrées sont affichées")
        response = self.client.get(url("blocklist"), {"q": "spam0249"})
        self.assertContains(response, "spam0249.example")
        self.assertNotContains(response, "spam0001.example")
        response = self.client.get(url("blocklist"), {"q": "jean.robot"})
        self.assertContains(response, "jean.robot@autre.example")
        # Sans accès à toutes les coordonnées : la recherche ne trouve pas les adresses (elles lui sont masquées).
        other = self.make_agent(role="admin", contacts="own")
        login(self.client, other)
        response = self.client.get(url("blocklist"), {"q": "jean.robot"})
        self.assertContains(response, "Aucune entrée ne correspond à cette recherche")
