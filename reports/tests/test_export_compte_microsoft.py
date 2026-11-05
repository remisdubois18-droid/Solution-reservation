"""Export complet et compte Microsoft (OIDC) : la valeur « oidc » du mode de connexion est expliquée, l'identifiant
Microsoft épinglé (oid@tid) ne sort jamais (relecture de la connexion par le compte Microsoft : l'en-tête de la colonne
ne parlait que de « local / ldap »)."""

import csv
import io

from core.models import StaffUser
from reports.tests.helpers import Role
from reports.tests.test_export_all import STAFF_CSV_LABEL, ExportTestCase

OID = "0f1e2d3c-4b5a-4978-8796-a5b4c3d2e1f0"
TENANT = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class CompteMicrosoftTests(ExportTestCase):
    def setUp(self):
        super().setUp()
        self.oidc_agent = StaffUser.objects.create_user(
            email="agent.microsoft@example.invalid",
            full_name="Agent Microsoft",
            role=Role.MANAGER,
            auth_source=StaffUser.AuthSource.OIDC,
            external_id=f"oid:{OID}@{TENANT}",
        )

    def assert_no_microsoft_id(self, text):
        for fragment in (OID, OID[:8], TENANT, TENANT[:8], "oid:", "external_id"):
            self.assertNotIn(fragment, text)

    def test_lisezmoi_explique_les_trois_modes(self):
        archive, _ = self.zip_export()
        readme = archive.read("LISEZMOI.txt").decode("utf-8")
        for text in ("local = compte local", "ldap = annuaire", "oidc = compte Microsoft"):
            self.assertIn(text, readme)

    def test_csv_valeur_oidc_sans_identifiant(self):
        archive, _ = self.zip_export()
        text = archive.read("comptes-agents.csv").decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        column = rows[0].index(STAFF_CSV_LABEL)  # en-tête d'origine, inchangé
        by_email = {row[rows[0].index("E-mail")]: row for row in rows[1:]}
        self.assertEqual(by_email[self.oidc_agent.email][column], "oidc")
        for name in archive.namelist():
            self.assert_no_microsoft_id(archive.read(name).decode("utf-8-sig"))

    def test_json_sans_identifiant(self):
        data, response = self.json_export()
        account = next(a for a in data["staff_accounts"] if a["id"] == self.oidc_agent.id)
        self.assertEqual(account["auth_source"], "oidc")
        self.assert_no_microsoft_id(response.downloaded.decode())
