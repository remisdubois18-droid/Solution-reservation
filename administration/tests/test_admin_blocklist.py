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
            ({"kind": "domain", "value": "SPAM.example"}, "figure déjà dans la liste"),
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
        self.assertContains(response, "Retirer « spam.example » de la liste de blocage ?")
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
        self.assertIn("Entrées ajoutées à la liste de blocage : 4.", messages_of(response))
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
