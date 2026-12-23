"""Export complet des données (EF-22) : droits, contenu, secrets absents, journalisation, formats."""

import csv
import io
import json
import tempfile
import uuid
import zipfile
from pathlib import Path

from django.core.management import call_command
from django.test import Client

from core.models import (
    AgendaCategory,
    AvailabilityException,
    Booking,
    CalendarFeed,
    OutboundEmail,
    PersonalLink,
    PersonalSlot,
    SecurityEvent,
    SiteSettings,
    StaffUser,
)
from core.services import tokens
from reports import fulldump
from reports.tests.helpers import ReportsTestCase, Role, at, book, login, make_user, url

SECRET_TOTP = "JBSWY3DPEHPK3PXPSECRETTOTP"


class ExportTestCase(ReportsTestCase):
    def setUp(self):
        super().setUp()
        # Un compte avec mot de passe, secret TOTP et verrouillage : rien de tout cela ne doit sortir.
        self.admin.totp_secret = SECRET_TOTP
        self.admin.failed_logins = 7
        self.admin.save()
        self.agent = make_user(Role.MANAGER, contacts="own")
        self.agent.perimeter.set([self.alice])
        self.agent.extra_managed.set([self.bruno])

    def download(self, export_format="json", client=None):
        response = (client or self.client).post(url("export_all"), {"format": export_format})
        # Le fichier est envoyé par morceaux (constat qualite-code-performance#2) : son contenu est lu une fois et
        # gardé dans « downloaded » ; une page (refus, erreur) garde son contenu habituel.
        response.downloaded = b"".join(response.streaming_content) if response.streaming else response.content
        return response

    def json_export(self):
        response = self.download("json")
        self.assertEqual(response.status_code, 200)
        return json.loads(response.downloaded.decode("utf-8")), response

    def zip_export(self):
        response = self.download("csv")
        self.assertEqual(response.status_code, 200)
        return zipfile.ZipFile(io.BytesIO(response.downloaded)), response


class DroitsTests(ExportTestCase):
    def test_reserve_a_l_administrateur(self):
        for role in (Role.MANAGER, Role.PROFESSOR, Role.READER):
            teacher = self.alice if role == Role.PROFESSOR else None
            client = self.second_client(make_user(role, contacts="all", teacher=teacher))
            self.assertEqual(client.get(url("export_all")).status_code, 403, role)
            response = self.download("json", client=client)
            self.assertEqual(response.status_code, 403, role)
            self.assertNotIn(b"format_version", response.content)
            self.assertNotIn("Nomsecret", response.content.decode())

    def test_refus_journalise(self):
        client = self.second_client(make_user(Role.MANAGER))
        self.download("json", client=client)
        self.assertTrue(SecurityEvent.objects.filter(kind="reports_access_denied").exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="export_all").exists())

    def test_sans_connexion(self):
        response = Client().post(url("export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/gestion/connexion", response["Location"])

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        login(client, self.admin)
        response = client.post(url("export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(SecurityEvent.objects.filter(kind="export_all").exists())

    def test_la_page_seule_ne_telecharge_rien_et_n_est_pas_journalisee(self):
        response = self.client.get(url("export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Content-Disposition", response)
        self.assertFalse(SecurityEvent.objects.filter(kind="export_all").exists())

    def test_la_page_avertit_des_donnees_personnelles(self):
        response = self.client.get(url("export_all"))
        self.assertContains(response, "données personnelles de mineurs")
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertContains(response, "sans mot de passe ni secret de double authentification")
        # Audit ux-agents#9 : ni commande du serveur ni nom de document interne dans la page ; l'administrateur
        # sait quoi faire (demander une copie automatique à la DSI) et où trouver la description des colonnes.
        self.assertNotContains(response, "export_data")
        self.assertNotContains(response, "EXPORT.md")
        self.assertNotContains(response, "manage.py")
        self.assertContains(response, "LISEZMOI.txt")
        self.assertContains(response, "demandez-la à la DSI")

    def test_format_invalide(self):
        for value in ("xml", "", "json; rm -rf /"):
            response = self.client.post(url("export_all"), {"format": value})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "error-summary")
            self.assertNotIn("Content-Disposition", response)

    def test_limitation_de_debit(self):
        for _ in range(5):
            self.assertEqual(self.download("json").status_code, 200)
        self.assertEqual(self.download("json").status_code, 429)


class JournalTests(ExportTestCase):
    def test_export_journalise(self):
        self.download("json")
        event = SecurityEvent.objects.get(kind="export_all")
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["format"], "json")

    def test_le_journal_ne_contient_aucune_donnee_personnelle(self):
        self.download("csv")
        event = SecurityEvent.objects.get(kind="export_all")
        self.assertNotIn("Nomsecret", json.dumps(event.detail))
        self.assertEqual(event.detail["format"], "csv")


class JsonTests(ExportTestCase):
    def test_en_tetes_et_version_du_format(self):
        data, response = self.json_export()
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        self.assertIn("rendevo-export-complet", response["Content-Disposition"])
        self.assertTrue(response["Content-Disposition"].rstrip('"').endswith(".json"))
        self.assertEqual(data["format"], "resco-export")
        self.assertEqual(data["format_version"], 3)  # listes ajoutées, export complet (test_export_complet)
        self.assertEqual(data["timezone"], "Europe/Paris")
        self.assertTrue(data["contains_personal_data"])
        self.assertEqual(data["exported_by"], f"{self.admin.full_name} <{self.admin.email}>")

    def test_contenu_complet(self):
        data, _ = self.json_export()
        self.assertEqual(
            set(data),
            {"format", "format_version", "exported_at", "exported_by", "timezone", "contains_personal_data", "counts",
             "settings", "teachers", "instruments", "classes", "staff_accounts", "weekly_availabilities",
             "availability_exceptions", "bookings", "booking_events", "saved_reports", "personal_slots",
             "agenda_categories", "calendar_feeds", "profiles", "site_texts", "blocked_emails", "family_requests",
             "privacy_requests"},
        )
        self.assertEqual(data["counts"]["bookings"], 12)
        self.assertEqual(len(data["bookings"]), 12)
        self.assertEqual({t["display_name"] for t in data["teachers"]}, {"Alice Martin", "Bruno Petit"})
        self.assertEqual(len(data["weekly_availabilities"]), 2)
        self.assertEqual(data["booking_events"][0]["action"], "cancelled")
        self.assertEqual(data["settings"]["organization_name"], SiteSettings.load().organization_name)

    def test_les_rendez_vous_contiennent_les_coordonnees(self):
        data, _ = self.json_export()
        first = next(b for b in data["bookings"] if b["starts_at"].startswith("2026-03-03T14:00"))
        self.assertTrue(first["email"].endswith("@contact.example"))
        self.assertTrue(first["phone"].startswith("0699"))
        self.assertTrue(first["student_last_name"].startswith("Nomsecret"))
        self.assertEqual(first["teacher_name"], "Alice Martin")
        self.assertEqual(first["status"], "attended")

    def test_dates_iso_avec_decalage_horaire_de_paris(self):
        data, _ = self.json_export()
        starts = {b["starts_at"] for b in data["bookings"]}
        self.assertIn("2026-03-03T14:00:00+01:00", starts)  # hiver
        self.assertIn("2026-03-29T00:30:00+01:00", starts)  # juste avant le passage à l'heure d'été
        self.assertIn("2026-03-31T23:30:00+02:00", starts)  # été

    def test_comptes_sans_mot_de_passe_ni_secret(self):
        data, response = self.json_export()
        text = response.downloaded.decode()
        self.assertNotIn(SECRET_TOTP, text)
        self.assertNotIn(self.admin.password, text)
        forbidden_words = (
            "argon2", "pbkdf2", "password", "totp_secret", "totp_last_step", "failed_logins", "locked_until"
        )
        for forbidden in forbidden_words:
            self.assertNotIn(forbidden, text)
        account = next(a for a in data["staff_accounts"] if a["id"] == self.agent.id)
        self.assertEqual(account["email"], self.agent.email)
        self.assertEqual(account["role"], "manager")
        self.assertEqual(account["perimeter_teacher_ids"], [self.alice.id])
        self.assertEqual(account["extra_managed_teacher_ids"], [self.bruno.id])
        self.assertEqual(account["contacts_scope"], "own")
        self.assertIsNone(account["mfa_confirmed_at"])
        for account in data["staff_accounts"]:
            self.assertEqual(
                set(account),
                {"id", "email", "full_name", "role", "teacher_id", "all_teachers", "contacts_scope", "is_active",
                 "auth_source", "mfa_confirmed_at", "created_at", "perimeter_teacher_ids", "extra_managed_teacher_ids",
                 "profile_id"},
            )

    def test_jetons_et_file_d_e_mails_non_exportes(self):
        booking = book(self.alice, "2026-03-17", "14:00")
        token = tokens.issue_link(booking)
        mail = OutboundEmail.objects.create(
            kind="confirmation", dedupe_key="x", to_address="famille@contact.example", subject="s",
            body_text=f"Votre lien : https://exemple.invalid/{token}",
        )
        link = PersonalLink.objects.get(booking=booking)
        _, response = self.json_export()
        text = response.downloaded.decode()
        self.assertNotIn(token, text)
        self.assertNotIn(link.token_hash, text)
        self.assertNotIn("Votre lien", text)
        self.assertNotIn("body_text", text)
        self.assertTrue(mail.pk)

    def test_rapports_enregistres_inclus(self):
        from core.models import SavedReport

        SavedReport.objects.create(name="Mon rapport", owner=self.admin, config={"version": 1})
        data, _ = self.json_export()
        self.assertEqual(data["saved_reports"][0]["name"], "Mon rapport")
        self.assertEqual(data["saved_reports"][0]["config"], {"version": 1})

    def test_export_d_une_base_vide_de_rendez_vous(self):
        from core.models import Booking

        Booking.objects.all().delete()
        data, _ = self.json_export()
        self.assertEqual(data["bookings"], [])
        self.assertEqual(data["counts"]["bookings"], 0)


class CsvZipTests(ExportTestCase):
    def test_archive_et_fichiers(self):
        archive, response = self.zip_export()
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertTrue(response["Content-Disposition"].rstrip('"').endswith(".zip"))
        self.assertEqual(
            set(archive.namelist()),
            {"LISEZMOI.txt", "professeurs.csv", "instruments.csv", "classes.csv", "comptes-agents.csv",
             "horaires-hebdomadaires.csv", "ouvertures-et-fermetures.csv", "rendez-vous.csv", "historique.csv",
             "rapports-enregistres.csv", "creneaux-personnels.csv", "categories-agenda.csv",
             "abonnements-outlook.csv", "profils-de-droits.csv", "textes-du-site.csv", "adresses-bloquees.csv",
             "demandes-des-familles.csv", "demandes-rgpd-traitees.csv", "parametres.csv"},
        )

    def test_rendez_vous_csv(self):
        archive, _ = self.zip_export()
        raw = archive.read("rendez-vous.csv")
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        lines = raw.decode("utf-8-sig").split("\r\n")
        header = lines[0].split(";")
        self.assertIn("E-mail de contact", header)
        self.assertIn("Téléphone", header)
        self.assertEqual(len([line for line in lines if line]), 13)  # en-tête + 12 rendez-vous
        self.assertIn("@contact.example", raw.decode())
        self.assertIn("03/03/2026 14:00", raw.decode())  # heure de Paris, format français

    def test_comptes_agents_sans_secret(self):
        archive, _ = self.zip_export()
        text = archive.read("comptes-agents.csv").decode("utf-8-sig")
        self.assertNotIn(SECRET_TOTP, text)
        self.assertNotIn("argon2", text)
        self.assertIn(self.agent.email, text)

    def test_protection_contre_les_formules_dans_l_export(self):
        book(self.alice, "2026-03-17", "14:00", student_last_name="=cmd|' /C calc'!A0", phone="+33612345678")
        archive, _ = self.zip_export()
        text = archive.read("rendez-vous.csv").decode("utf-8-sig")
        self.assertIn("'=cmd", text)
        self.assertIn("'+33612345678", text)

    def test_lisez_moi_avertit(self):
        archive, _ = self.zip_export()
        self.assertIn("données personnelles", archive.read("LISEZMOI.txt").decode("utf-8"))

    def test_parametres(self):
        archive, _ = self.zip_export()
        text = archive.read("parametres.csv").decode("utf-8-sig")
        self.assertIn("organization_name;Conservatoire de Montluçon", text)


class AgendaVersion060Tests(ExportTestCase):
    """Catégories, couleurs, séries (version 0.6.0) : dans l'export. Abonnements d'agenda pour Outlook (lien retiré en
    version 0.7.0-rc2) : liste et fichier gardés mais toujours vides, anciens réglages à false, même quand la base
    venue d'une version précédente garde une adresse et des cases « activé » ; aucun secret."""

    def setUp(self):
        super().setUp()
        self.common = AgendaCategory.objects.create(name="Concert", color="#aa3366")
        self.own = AgendaCategory.objects.create(name="Réunion", color="#2c6e49", teacher=self.alice)
        self.booking = book(self.alice, "2026-03-17", "14:00")
        Booking.objects.filter(pk=self.booking.pk).update(category=self.common, color="#123456")
        self.series = uuid.uuid4()
        self.slot = PersonalSlot.objects.create(
            teacher=self.alice, starts_at=at("2026-03-18", "10:00"), ends_at=at("2026-03-18", "11:00"),
            title="Réunion", category=self.own, series=self.series,
        )
        self.opening = AvailabilityException.objects.create(
            teacher=self.bruno, kind="open", starts_at=at("2026-03-19", "09:00"), ends_at=at("2026-03-19", "12:00"),
            color="#654321", series=self.series,
        )
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(
            outlook_feed_enabled=True, outlook_invitations_enabled=True, outlook_student_names=True
        )
        self.feed = CalendarFeed.objects.create(
            teacher=self.alice, salt="5a17" * 8, token_hash="e1" * 32, include_personal=True
        )

    def test_json(self):
        data, response = self.json_export()
        text = response.downloaded.decode()
        categories = {row["name"]: row for row in data["agenda_categories"]}
        self.assertIsNone(categories["Concert"]["teacher_id"])
        self.assertEqual(categories["Réunion"]["teacher_id"], self.alice.pk)
        self.assertEqual(categories["Réunion"]["color"], "#2c6e49")
        booking = next(row for row in data["bookings"] if row["id"] == self.booking.pk)
        self.assertEqual((booking["category_id"], booking["color"]), (self.common.pk, "#123456"))
        slot = next(row for row in data["personal_slots"] if row["id"] == self.slot.pk)
        self.assertEqual((slot["category_id"], slot["series"]), (self.own.pk, str(self.series)))
        opening = next(row for row in data["availability_exceptions"] if row["id"] == self.opening.pk)
        self.assertEqual((opening["color"], opening["series"]), ("#654321", str(self.series)))
        self.assertEqual(data["calendar_feeds"], [])
        self.assertEqual(data["counts"]["calendar_feeds"], 0)
        self.assertEqual(data["counts"]["agenda_categories"], 2)
        self.assertEqual(data["format_version"], 3)
        for secret in (self.feed.salt, self.feed.token_hash, "token_hash", "salt", "last_used"):
            self.assertNotIn(secret, text)

    def test_anciens_reglages_du_lien_avec_outlook_a_false(self):
        data, _ = self.json_export()
        for name in ("outlook_feed_enabled", "outlook_invitations_enabled", "outlook_student_names"):
            with self.subTest(name=name):
                self.assertIs(data["settings"][name], False)
        # La mémoire et la ligne de commande donnent la même chose que la page.
        self.assertEqual(fulldump.collect()["calendar_feeds"], [])
        self.assertEqual(fulldump.counts_in_database()["calendar_feeds"], 0)

    def test_csv_et_lisez_moi(self):
        archive, response = self.zip_export()
        categories = archive.read("categories-agenda.csv").decode("utf-8-sig")
        self.assertIn("Concert", categories)
        self.assertIn("Professeur (vide = commune à tous les agendas)", categories)
        feeds = archive.read("abonnements-outlook.csv").decode("utf-8-sig").split("\r\n")
        self.assertEqual(
            feeds[0].split(";"),
            ["Identifiant", "Professeur", "Professeur (nom)", "Créneaux personnels compris", "Adresse créée le",
             "Adresse active"],
        )
        self.assertEqual(feeds[1:], [""])  # en-têtes seulement
        parameters = archive.read("parametres.csv").decode("utf-8-sig")
        for name in ("outlook_feed_enabled", "outlook_invitations_enabled", "outlook_student_names"):
            self.assertIn(f"{name};non", parameters)
        bookings = archive.read("rendez-vous.csv").decode("utf-8-sig")
        self.assertIn("Couleur propre (vide = celle de la catégorie)", bookings)
        self.assertIn("#123456", bookings)
        self.assertIn(str(self.series), archive.read("creneaux-personnels.csv").decode("utf-8-sig"))
        readme = archive.read("LISEZMOI.txt").decode("utf-8")
        self.assertIn("categories-agenda.csv", readme)
        self.assertIn("(abonnements-outlook.csv)\u00a0: toujours vide", readme)
        for name in archive.namelist():
            content = archive.read(name).decode("utf-8-sig")
            for secret in (self.feed.salt, self.feed.token_hash):
                self.assertNotIn(secret, content)


class DumpUnitTests(ExportTestCase):
    def test_liste_blanche_explicite(self):
        """Aucun champ sensible ne figure dans les listes de champs exportés."""
        names = set()
        for fields in fulldump.LABELS.values():
            names |= {lookup for _, lookup, _ in fields}
        names |= set(fulldump.SETTINGS_FIELDS)
        for sensitive in ("password", "totp_secret", "totp_last_step", "failed_logins", "locked_until", "token_hash",
                          "salt", "idempotency_key", "body_text"):
            self.assertNotIn(sensitive, names)

    def test_requetes_en_nombre_constant(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        fulldump.collect()  # premier appel : crée au besoin la ligne des paramètres
        with CaptureQueriesContext(connection) as small:
            fulldump.collect()
        for index in range(30):
            book(self.alice, "2026-02-03", f"{8 + index // 2:02d}:{30 * (index % 2):02d}")
        with CaptureQueriesContext(connection) as large:
            fulldump.collect()
        self.assertEqual(len(small), len(large))
        # Une requête par liste, plus les paramètres et les deux tables de liaison des comptes.
        self.assertLessEqual(len(large), len(fulldump.SECTIONS) + 4)


# Identifiant d'entrée d'annuaire reconnaissable : ni lui, ni son préfixe ne doivent sortir.
EXTERNAL_ID = "entryUUID:0f1e2d3c-4b5a-4978-8796-a5b4c3d2e1f0"
LDAP_SECRETS = ("entryUUID", "0f1e2d3c", "4b5a-4978-8796", "a5b4c3d2e1f0", "external_id", "ldap_failures",
                "ldap_locked_until")
STAFF_CSV_LABEL = "Mode de connexion (local = compte local, ldap = annuaire)"


class AnnuaireTests(ExportTestCase):
    """Compte relié à l'annuaire (docs/cadrage/05-connexion-annuaire.md, section 6.1) : seul le mode de connexion
    est exporté ; l'identifiant de l'entrée et les compteurs d'annuaire ne sortent jamais."""

    def setUp(self):
        super().setUp()
        # Compte annuaire tel que le crée le rattachement : sans mot de passe local, rôle autre qu'administrateur.
        self.ldap_agent = StaffUser.objects.create_user(
            email="agent.annuaire@example.invalid",
            full_name="Agent Annuaire",
            role=Role.MANAGER,
            auth_source=StaffUser.AuthSource.LDAP,
            external_id=EXTERNAL_ID,
        )
        # Budget d'annuaire entamé et verrou posé (champs non modifiables : mise à jour directe).
        self.locked_until = at("2026-03-05", "09:17")
        StaffUser.objects.filter(pk=self.ldap_agent.pk).update(ldap_failures=2, ldap_locked_until=self.locked_until)

    def assert_no_ldap_secret(self, text):
        for secret in LDAP_SECRETS:
            self.assertNotIn(secret, text)
        self.assertNotIn("2026-03-05T09:17", text)  # verrou, format JSON
        self.assertNotIn("05/03/2026 09:17", text)  # verrou, format CSV

    def test_mode_de_connexion_exporte(self):
        data, _ = self.json_export()
        sources = {account["id"]: account["auth_source"] for account in data["staff_accounts"]}
        self.assertEqual(sources[self.ldap_agent.id], "ldap")
        self.assertEqual(sources[self.agent.id], "local")
        self.assertEqual(sources[self.admin.id], "local")

    def test_json_sans_identifiant_ni_compteurs_d_annuaire(self):
        data, response = self.json_export()
        self.assert_no_ldap_secret(response.downloaded.decode())
        account = next(a for a in data["staff_accounts"] if a["id"] == self.ldap_agent.id)
        self.assertEqual(
            set(account),
            {"id", "email", "full_name", "role", "teacher_id", "all_teachers", "contacts_scope", "is_active",
             "auth_source", "mfa_confirmed_at", "created_at", "perimeter_teacher_ids", "extra_managed_teacher_ids",
             "profile_id"},
        )

    def test_csv_comptes_agents_avec_mode_de_connexion(self):
        archive, _ = self.zip_export()
        text = archive.read("comptes-agents.csv").decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        header = rows[0]
        self.assertIn(STAFF_CSV_LABEL, header)
        column = header.index(STAFF_CSV_LABEL)
        by_email = {row[header.index("E-mail")]: row for row in rows[1:]}
        self.assertEqual(by_email[self.ldap_agent.email][column], "ldap")
        self.assertEqual(by_email[self.admin.email][column], "local")

    def test_csv_sans_identifiant_ni_compteurs_d_annuaire(self):
        archive, _ = self.zip_export()
        for name in archive.namelist():
            self.assert_no_ldap_secret(archive.read(name).decode("utf-8-sig"))

    def test_ligne_de_commande_sans_identifiant_ni_compteurs_d_annuaire(self):
        with tempfile.TemporaryDirectory() as folder:
            for export_format in ("json", "csv"):
                target = Path(folder) / export_format
                call_command("export_data", "--format", export_format, "--output", str(target), stdout=io.StringIO())
                for path in target.iterdir():
                    self.assert_no_ldap_secret(path.read_bytes().decode("utf-8-sig"))

    def test_liste_blanche_sans_champs_d_annuaire(self):
        names = {lookup for _, lookup, _ in fulldump.STAFF_FIELDS}
        self.assertIn("auth_source", names)
        for fields in fulldump.LABELS.values():
            lookups = {lookup for _, lookup, _ in fields}
            for sensitive in ("external_id", "ldap_failures", "ldap_locked_until"):
                self.assertNotIn(sensitive, lookups)


class ClasseEtInstrumentsTests(ExportTestCase):
    """La classe n'est plus demandée, mais ses anciennes valeurs restent dans l'export, avec un en-tête clair ; les
    instruments retirés de la liste y figurent, marqués."""

    def test_anciennes_classes_gardees_avec_un_en_tete_comprehensible(self):
        from core.models import SchoolClass

        SchoolClass.objects.create(name="Cycle 1", position=1)
        archive, _ = self.zip_export()
        bookings = list(csv.reader(io.StringIO(archive.read("rendez-vous.csv").decode("utf-8-sig")), delimiter=";"))
        header = bookings[0]
        self.assertIn("Classe (n'est plus demandée)", header)
        self.assertNotIn("Classe", header)
        column = header.index("Classe (n'est plus demandée)")
        self.assertIn("Cycle 1", [row[column] for row in bookings[1:]])  # données de test : classes d'avant
        self.assertIn("Cycle 1", archive.read("classes.csv").decode("utf-8-sig"))
        readme = archive.read("LISEZMOI.txt").decode("utf-8")
        self.assertIn("Classe : elle n'est plus demandée lors de la réservation", readme)

    def test_json_garde_la_cle_et_les_instruments_retires(self):
        from core.models import Instrument

        Instrument.objects.create(name="Piano", position=1)
        Instrument.objects.create(name="Ocarina", position=2, active=False, retired=True)
        data, _ = self.json_export()
        # Colonne ajoutée à la fin : la version ne change pas pour cela (elle est passée à 2 en 0.7.0, pour des
        # en-têtes CSV renommés, puis à 3 pour l'export devenu complet, constat EXP-07).
        self.assertEqual(data["format_version"], fulldump.FORMAT_VERSION)
        self.assertIn("class_name", data["bookings"][0])
        rows = {row["name"]: row for row in data["instruments"]}
        self.assertEqual((rows["Piano"]["retired"], rows["Ocarina"]["retired"]), (False, True))
        self.assertNotIn("from_default_list", rows["Piano"])  # marque interne de la migration, jamais exportée
        archive, _ = self.zip_export()
        header = archive.read("instruments.csv").decode("utf-8-sig").split("\r\n")[0].split(";")
        self.assertEqual(header[-1], "Retiré de la liste (gardé pour les anciens rendez-vous)")


class CreneauxPrioritairesTests(ExportTestCase):
    """Créneaux prioritaires : motif et réponse de la famille sur chaque rendez-vous, règle de chaque ouverture."""

    def test_reponse_et_ouverture_exportees(self):
        import datetime as dt

        from core.models import AvailabilityException, Booking

        booking = Booking.objects.order_by("pk").first()
        Booking.objects.filter(pk=booking.pk).update(priority_reason="élèves qui préparent un examen", priority_answer="no")
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=booking.starts_at, ends_at=booking.starts_at + dt.timedelta(hours=1),
            priority=True, priority_reason="élèves qui préparent un examen", replace_hours=24,
        )
        data, _ = self.json_export()
        row = next(item for item in data["bookings"] if item["id"] == booking.pk)
        self.assertEqual((row["priority_reason"], row["priority_answer"], row["replaced_by_id"]),
                         ("élèves qui préparent un examen", "no", None))
        opening = next(item for item in data["availability_exceptions"] if item["priority"])
        self.assertEqual(opening["replace_hours"], 24)
        archive, _ = self.zip_export()
        header = archive.read("rendez-vous.csv").decode("utf-8-sig").split("\r\n")[0].split(";")
        self.assertIn("Réponse à la question du créneau prioritaire (yes = oui, no = non)", header)
