"""Export complet (EF-22) : chaque table de la base est exportée ou nommée « jamais exportée », avec sa raison.

Constat EXP-07 de l'audit du 21/12/2026 : l'export dit « toutes les données » (reports/EXPORT.md) mais omettait les
profils de droits, les textes du site, les adresses bloquées, les demandes des familles, les demandes RGPD traitées,
les annulations en masse et le journal des consultations, sans les citer parmi ce qui n'est jamais exporté. Ces tests
échouent pour toute table ajoutée plus tard sans être rangée d'un côté ou de l'autre.
"""

import json
from pathlib import Path

from django.apps import apps
from django.utils import timezone

from core.models import (
    BlockedEmail,
    BulkCancellation,
    DataAccessLog,
    FamilyRequest,
    PrivacyRequest,
    Profile,
    SiteSettings,
    SiteText,
)
from reports import fulldump
from reports.tests.helpers import book
from reports.tests.test_export_all import ExportTestCase

EXPORT_MD = Path(fulldump.__file__).resolve().parent / "EXPORT.md"


def label(model):
    return f"{model._meta.app_label}.{model.__name__}"


def exported_models():
    """Tables dont le contenu sort dans l'export : listes, paramètres, tables de liaison des comptes."""
    models = {model for _key, model, _fields in fulldump.SECTIONS if model is not None}
    return {label(model) for model in (*models, SiteSettings, *fulldump.LINK_TABLES)}


class ChaqueTableEstRangeeTests(ExportTestCase):
    def test_chaque_table_est_exportee_ou_exclue_nommement(self):
        every = {label(model) for model in apps.get_models(include_auto_created=True)}
        exported = exported_models()
        excluded = set(fulldump.NOT_EXPORTED)
        self.assertEqual(
            sorted(every - exported - excluded),
            [],
            "Table ni exportée ni nommée dans fulldump.NOT_EXPORTED (avec sa raison) : à ranger, et à décrire dans "
            "reports/EXPORT.md",
        )
        self.assertEqual(sorted(exported & excluded), [], "Table à la fois exportée et exclue")
        self.assertEqual(sorted(excluded - every), [], "Table exclue qui n'existe plus : à retirer de NOT_EXPORTED")
        for name, reason in fulldump.NOT_EXPORTED.items():
            with self.subTest(table=name):
                self.assertGreater(len(reason.strip()), 10, "raison manquante")

    def test_export_md_nomme_chaque_table_de_l_application_jamais_exportee(self):
        text = EXPORT_MD.read_text(encoding="utf-8")
        for name in fulldump.NOT_EXPORTED:
            app_label, model_name = name.split(".")
            if app_label == "core":
                with self.subTest(table=name):
                    self.assertIn(f"`{model_name}`", text)
        self.assertIn("format_version` 3", text)

    def test_les_tables_oubliees_par_l_audit_sont_rangees(self):
        exported = exported_models()
        for model in (Profile, SiteText, BlockedEmail, FamilyRequest, PrivacyRequest):
            self.assertIn(label(model), exported)
        for model in (BulkCancellation, DataAccessLog):
            self.assertIn(label(model), fulldump.NOT_EXPORTED)


class NouvellesListesTests(ExportTestCase):
    """Les cinq listes ajoutées par la version 3 du format, en JSON et en CSV."""

    def setUp(self):
        super().setUp()
        self.text = SiteText.objects.create(
            key="accueil.intro", text="Bienvenue au conservatoire", updated_by=self.admin, updated_by_name="Ad Min"
        )
        self.blocked = BlockedEmail.objects.create(
            kind="address", value="parasite@bloque.example", reason="Réservations parasites", created_by=self.admin
        )
        self.booking = book(self.alice, "2026-03-17", "14:00")
        self.family = FamilyRequest.objects.create(
            booking=self.booking, kind="rectification", message="Le prénom est mal écrit"
        )
        self.receipt = PrivacyRequest.objects.create(
            kind="erasure", request_number="DPO-2026-07", created_by=self.admin, created_by_name="Ad Min",
            search_by="reference", counts={"bookings": 1}, references=[self.booking.reference],
            created_at=timezone.now(),
        )

    def test_json(self):
        data, response = self.json_export()
        self.assertEqual(data["format_version"], 3)
        for key in ("profiles", "site_texts", "blocked_emails", "family_requests", "privacy_requests"):
            with self.subTest(liste=key):
                self.assertEqual(data["counts"][key], len(data[key]))
        self.assertEqual(data["counts"]["profiles"], Profile.objects.count())
        profiles = {row["id"]: row for row in data["profiles"]}
        account = next(row for row in data["staff_accounts"] if row["id"] == self.agent.id)
        self.assertEqual(account["profile_id"], self.agent.profile_id)
        self.assertIn(self.agent.profile_id, profiles)
        self.assertEqual(profiles[self.agent.profile_id]["contacts_scope"], self.agent.profile.contacts_scope)
        self.assertEqual(
            [(row["key"], row["text"], row["updated_by_id"]) for row in data["site_texts"]],
            [("accueil.intro", "Bienvenue au conservatoire", self.admin.id)],
        )
        blocked = data["blocked_emails"][0]
        self.assertEqual((blocked["kind"], blocked["value"]), ("address", "parasite@bloque.example"))
        family = data["family_requests"][0]
        self.assertEqual(
            (family["booking_id"], family["booking_reference"], family["kind"], family["message"]),
            (self.booking.id, self.booking.reference, "rectification", "Le prénom est mal écrit"),
        )
        self.assertIsNone(family["handled_at"])
        receipt = data["privacy_requests"][0]
        self.assertEqual(receipt["request_number"], "DPO-2026-07")
        self.assertEqual(receipt["references"], [self.booking.reference])
        self.assertEqual(receipt["counts"], {"bookings": 1})
        # Les tables exclues ne sortent pas, même par un détour.
        text = response.downloaded.decode()
        for forbidden in ("criteria", "cancelled_ids", "user_email"):
            self.assertNotIn(f'"{forbidden}"', text)

    def test_csv(self):
        archive, _response = self.zip_export()
        for name in ("profils-de-droits.csv", "textes-du-site.csv", "adresses-bloquees.csv",
                     "demandes-des-familles.csv", "demandes-rgpd-traitees.csv"):
            self.assertIn(name, archive.namelist())
        self.assertIn("parasite@bloque.example", archive.read("adresses-bloquees.csv").decode("utf-8-sig"))
        self.assertIn("Le prénom est mal écrit", archive.read("demandes-des-familles.csv").decode("utf-8-sig"))
        receipts = archive.read("demandes-rgpd-traitees.csv").decode("utf-8-sig")
        self.assertIn(self.booking.reference, receipts)
        self.assertIn(json.dumps({"bookings": 1}), receipts.replace('""', '"'))
        accounts = archive.read("comptes-agents.csv").decode("utf-8-sig").split("\r\n")
        self.assertTrue(accounts[0].endswith(";Profil de droits (identifiant, voir profils-de-droits.csv)"))
        readme = archive.read("LISEZMOI.txt").decode("utf-8")
        self.assertIn("Export complet Rendevo (format_version 3).", readme)
        self.assertIn("adresses-bloquees.csv", readme)

    def test_adresses_bloquees_exportees_notees_au_journal_des_consultations(self):
        """Comme la page de la liste de blocage : le nombre d'adresses affichées en clair, jamais les adresses."""
        self.download("csv")
        entry = DataAccessLog.objects.get(user=self.admin, kind=DataAccessLog.Kind.BLOCKLIST)
        self.assertEqual((entry.count, entry.references), (1, []))
        self.assertTrue(DataAccessLog.objects.filter(user=self.admin, kind=DataAccessLog.Kind.EXPORT).exists())

    def test_sans_adresse_bloquee_aucune_ligne_de_liste_de_blocage(self):
        BlockedEmail.objects.all().delete()
        self.download("json")
        self.assertFalse(DataAccessLog.objects.filter(kind=DataAccessLog.Kind.BLOCKLIST).exists())

    def test_memoire_ligne_de_commande_et_page_donnent_les_memes_listes(self):
        data = fulldump.collect()
        counts = fulldump.counts_in_database()
        for key in ("profiles", "site_texts", "blocked_emails", "family_requests", "privacy_requests"):
            with self.subTest(liste=key):
                self.assertEqual(len(data[key]), counts[key])
