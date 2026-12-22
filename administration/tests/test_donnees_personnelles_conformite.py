"""Données personnelles : liste de blocage, extrait, effacement par adresse, cookie, journal du système.

- rgpd-donnees#5 : les adresses de la liste de blocage étaient gardées sans limite de durée.
- rgpd-donnees#6 : l'extrait remis à la famille omettait les adresses IP gardées au journal de sécurité.
- rgpd-donnees#7 : une adresse corrigée par un agent (« Jean@Café.fr ») échappait à la recherche d'effacement.
- rgpd-donnees#9 : la liste de blocage montrait des adresses sans trace au journal des consultations, et la recherche
  passait l'adresse dans l'adresse de la page.
- rgpd-donnees#10 : le cookie de protection des formulaires était gardé un an.
- rgpd-donnees#3 : le journal du système recevait le numéro du rendez-vous avec l'adresse IP d'une famille.
"""

import datetime as dt
import importlib
import json
import logging
import re
from io import StringIO
from pathlib import Path

from django.apps import apps as django_apps
from django.conf import settings
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login, url
from administration.tests.test_rgpd_interface import EMAIL, RgpdTestCase
from core import security, timeutils
from core.models import BlockedEmail, Booking, DataAccessLog, SecurityEvent, SiteSettings, StaffUser
from core.services.booking import Actor, update_booking
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services

Kind = BlockedEmail.Kind
Role = StaffUser.Role


class ListeDeBlocageDureeTests(TestCase):
    def setUp(self):
        self.now = timeutils.now()

    def blocked(self, kind, value, months_ago):
        entry = BlockedEmail.objects.create(kind=kind, value=value)
        BlockedEmail.objects.filter(pk=entry.pk).update(created_at=self.now - dt.timedelta(days=31 * months_ago))
        return entry

    def test_adresses_anciennes_retirees_domaines_gardes(self):
        old_address = self.blocked(Kind.ADDRESS, "vieux.parent@example.invalid", 13)
        recent_address = self.blocked(Kind.ADDRESS, "recent@example.invalid", 2)
        old_domain = self.blocked(Kind.DOMAIN, "jetable.example", 60)
        report = services.purge_old_data(now=self.now)
        self.assertEqual(report.blocked_addresses, 1)
        self.assertEqual(report.counters()["blocked_addresses"], 1)
        remaining = set(BlockedEmail.objects.values_list("pk", flat=True))
        self.assertEqual(remaining, {recent_address.pk, old_domain.pk})
        self.assertNotIn(old_address.pk, remaining)

    def test_duree_reglable(self):
        self.blocked(Kind.ADDRESS, "a@example.invalid", 2)
        site = SiteSettings.load()
        site.blocklist_retention_months = 1
        site.save()
        self.assertEqual(services.purge_old_data(now=self.now).blocked_addresses, 1)
        self.assertFalse(BlockedEmail.objects.exists())

    def test_essai_a_blanc_ne_retire_rien(self):
        self.blocked(Kind.ADDRESS, "a@example.invalid", 13)
        self.assertEqual(services.purge_old_data(dry_run=True, now=self.now).blocked_addresses, 1)
        self.assertTrue(BlockedEmail.objects.exists())

    def test_nombre_affiche_par_la_commande(self):
        """Relecture 1 : la commande de purge (lue par la DSI) n'affichait pas les adresses retirées."""
        old_address = self.blocked(Kind.ADDRESS, "vieux.parent@example.invalid", 13)
        self.blocked(Kind.DOMAIN, "jetable.example", 60)
        out = StringIO()
        call_command("purge_data", "--dry-run", stdout=out)
        self.assertIn("Adresses bloquées : 1 adresse(s) débloquée(s)", out.getvalue())
        self.assertNotIn("vieux.parent", out.getvalue())
        self.assertTrue(BlockedEmail.objects.filter(pk=old_address.pk).exists())  # mode essai : rien n'est retiré
        out = StringIO()
        call_command("purge_data", stdout=out)
        self.assertIn("Adresses bloquées : 1 adresse(s) débloquée(s)", out.getvalue())
        self.assertFalse(BlockedEmail.objects.filter(pk=old_address.pk).exists())
        out = StringIO()
        call_command("purge_data", stdout=out)
        self.assertIn("Adresses bloquées : 0 adresse(s) débloquée(s)", out.getvalue())

    def test_reglage_dans_les_parametres_et_page_confidentialite(self):
        admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, admin)
        self.assertContains(
            self.client.get(url("data_settings", subject="conservation")), "Conservation des adresses bloquées (mois)"
        )
        text = self.client.get(reverse("privacy")).content.decode()
        self.assertIn("est gardée 12&nbsp;mois au plus, puis retirée automatiquement", text)

    def test_saisie_gardee_dans_l_onglet_annoncee(self):
        # La saisie du formulaire des familles est gardée dans l'onglet (public/static/public/form.js, 10 minutes).
        text = self.client.get(reverse("privacy")).content.decode()
        self.assertIn("ce que vous tapez dans le formulaire est aussi gardé dans l'onglet de votre navigateur", text)
        self.assertIn("n'est plus reprise après 10&nbsp;minutes sans frappe", text)
        js = (settings.BASE_DIR / "public/static/public/form.js").read_text(encoding="utf-8")
        self.assertIn("var MAX_AGE_MS = 10 * 60 * 1000;", js)

    def test_date_du_retrait_affichee(self):
        admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, admin)
        BlockedEmail.objects.create(kind=Kind.ADDRESS, value="parent@example.invalid")
        response = self.client.get(url("blocklist"))
        self.assertContains(response, "Débloquée automatiquement le")
        self.assertContains(response, "débloquée automatiquement 12&nbsp;mois après son blocage")

    def test_date_annoncee_egale_au_retrait_par_la_purge(self):
        """« Retrait automatique le … » est le jour où la purge de nuit retire vraiment l'adresse (même calcul) :
        adresse ajoutée dans la journée, avant l'heure de la purge, un 31, un 29 février, au changement d'heure."""
        from notifications.services import PURGE_TIME, purge_old_data

        admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, admin)
        site = SiteSettings.load()
        cases = (
            (dt.date(2025, 1, 10), dt.time(14, 0), 12),
            (dt.date(2025, 1, 31), dt.time(14, 0), 1),
            (dt.date(2025, 3, 10), dt.time(2, 0), 12),
            (dt.date(2024, 2, 29), dt.time(23, 30), 12),
            (dt.date(2025, 9, 26), dt.time(3, 0), 1),
        )
        for day, time, months in cases:
            with self.subTest(day=day, time=time, months=months):
                BlockedEmail.objects.all().delete()
                site.blocklist_retention_months = months
                site.save()
                entry = BlockedEmail.objects.create(kind=Kind.ADDRESS, value="parent@example.invalid")
                BlockedEmail.objects.filter(pk=entry.pk).update(created_at=timeutils.aware(day, time))
                html = self.client.get(url("blocklist")).content.decode()
                shown = re.search(r"Débloquée automatiquement le ([^<]+)<", html).group(1)
                nights = [day + dt.timedelta(days=offset) for offset in range(months * 28, months * 31 + 6)]
                announced = next(night for night in nights if timeutils.format_day(night) == shown)
                for before in range(3, 0, -1):
                    night = announced - dt.timedelta(days=before)
                    # Fin du délai aléatoire de la purge (15 minutes) : l'adresse est encore là la veille.
                    purge_old_data(now=timeutils.aware(night, PURGE_TIME) + dt.timedelta(minutes=15))
                    self.assertTrue(BlockedEmail.objects.filter(pk=entry.pk).exists(), night)
                report = purge_old_data(now=timeutils.aware(announced, PURGE_TIME))
                self.assertEqual(report.blocked_addresses, 1)
                self.assertFalse(BlockedEmail.objects.filter(pk=entry.pk).exists())


class ListeDeBlocageJournalTests(TestCase):
    def setUp(self):
        BlockedEmail.objects.create(kind=Kind.ADDRESS, value="parent.reel@example.invalid")
        BlockedEmail.objects.create(kind=Kind.DOMAIN, value="jetable.example")
        self.admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, self.admin)

    def entries(self):
        return DataAccessLog.objects.filter(kind=DataAccessLog.Kind.BLOCKLIST)

    def test_adresses_en_clair_journalisees_par_leur_nombre(self):
        response = self.client.get(url("blocklist"))
        self.assertContains(response, "parent.reel@example.invalid")
        entry = self.entries().get()
        self.assertEqual((entry.user, entry.count, entry.references), (self.admin, 1, []))
        self.assertNotIn("parent.reel", json.dumps([entry.kind, entry.references, entry.count]))

    def test_adresses_masquees_ou_absentes_non_journalisees(self):
        login(self.client, make_user(Role.ADMIN, contacts="none"))
        self.assertNotContains(self.client.get(url("blocklist")), "parent.reel@example.invalid")
        self.assertFalse(self.entries().exists())
        login(self.client, self.admin)
        BlockedEmail.objects.filter(kind=Kind.ADDRESS).delete()
        self.client.get(url("blocklist"))
        self.assertFalse(self.entries().exists())

    def test_recherche_envoyee_en_post(self):
        html = self.client.get(url("blocklist")).content.decode()
        self.assertIn('method="post" action="/gestion/administration/liste-de-blocage" role="search"', html)
        response = self.client.post(url("blocklist"), {"action": "rechercher", "q": "parent.reel"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "parent.reel@example.invalid")
        self.assertNotContains(response, "jetable.example</span>")
        self.assertEqual(self.entries().count(), 2)  # page d'avant + résultat de la recherche
        # La recherche n'a rien ajouté à la liste (ce n'est pas le formulaire d'ajout).
        self.assertEqual(BlockedEmail.objects.count(), 2)
        # Ancienne adresse de recherche (favori) : toujours acceptée.
        self.assertContains(self.client.get(url("blocklist") + "?q=jetable"), "jetable.example")

    def test_question_de_retrait_journalisee(self):
        entry = BlockedEmail.objects.get(kind=Kind.ADDRESS)
        response = self.client.get(url("blocklist_delete", pk=entry.pk))
        self.assertContains(response, "parent.reel@example.invalid")
        self.assertEqual(self.entries().get().count, 1)


class ExtraitAdressesIpTests(RgpdTestCase):
    def test_actions_de_la_famille_avec_adresse_ip(self):
        SecurityEvent.objects.create(
            kind="public_booking_created", ip="203.0.113.77", detail={"booking": self.future.pk, "teacher": 1}
        )
        SecurityEvent.objects.create(kind="personal_cancel", ip="198.51.100.9", detail={"booking": self.other.pk})
        data = json.loads(self.extract(output="json").content)
        events = data["journal_de_securite"]
        self.assertEqual([(item["action"], item["adresse_ip"]) for item in events], [("Réservation en ligne", "203.0.113.77")])
        self.assertEqual(data["conservation"]["journal_de_securite_mois"], 12)
        page = self.extract().content.decode()
        self.assertIn("réservation en ligne (adresse IP 203.0.113.77)", page)
        self.assertNotIn("198.51.100.9", page)  # rendez-vous d'une autre famille


class EffacementAdresseCorrigeeTests(RgpdTestCase):
    def test_adresse_corrigee_par_un_agent_retrouvee(self):
        manager = make_user(Role.MANAGER, contacts="all")
        update_booking(
            booking_id=self.past.pk,
            expected_version=self.past.version,
            actor=Actor.staff(manager),
            changes={"email": "Jean@Café.fr"},
            allow_contacts=True,
        )
        self.past.refresh_from_db()
        self.assertEqual(self.past.email, "jean@xn--caf-dma.fr")
        found = services.erasure_queryset(email="jean@café.fr")
        self.assertEqual(list(found), [self.past])
        response = self.search(email="Jean@CAFÉ.fr")
        self.assertContains(response, self.past.reference)

    def test_ancienne_adresse_en_minuscules_seulement_aussi_retrouvee(self):
        Booking.objects.filter(pk=self.past.pk).update(email="jean@café.fr")  # forme d'une ancienne version
        self.assertEqual(list(services.erasure_queryset(email="Jean@Café.fr")), [self.past])

    def test_commande_d_effacement_par_adresse(self):
        Booking.objects.filter(pk=self.past.pk).update(email="jean@xn--caf-dma.fr")
        call_command("erase_personal_data", email="JEAN@café.fr", dossier="DEM-1", verbosity=0)
        self.assertTrue(self.anonymized(self.past))
        self.assertFalse(self.anonymized(self.future))

    def test_etape_de_donnees_de_la_migration(self):
        migration = importlib.import_module("core.migrations.0014_blocage_journal_et_adresses_normalisees")
        Booking.objects.filter(pk=self.past.pk).update(email="Jean@Café.fr")
        Booking.objects.filter(pk=self.other.pk).update(email="autre@ＥＸＡＭＰＬＥ.invalid", anonymized_at=timeutils.now())
        migration.normalize_booking_emails(django_apps, None)
        self.past.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.past.email, "jean@xn--caf-dma.fr")
        self.assertEqual(self.future.email, EMAIL)
        self.assertEqual(self.other.email, "autre@ＥＸＡＭＰＬＥ.invalid")  # anonymisé : laissé tel quel


class CookieDesFormulairesTests(TestCase):
    def test_efface_a_la_fermeture_du_navigateur(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        start = next_weekday(1, 14, 0)
        response = self.client.get(f"/professeur/{teacher.pk}/reserver/?debut={start.isoformat()}")
        cookie = response.cookies["resco_csrf"]
        self.assertEqual(cookie["max-age"], "")
        self.assertEqual(cookie["expires"], "")
        self.assertTrue(cookie["httponly"])


class JournalDuSystemeTests(TestCase):
    def test_action_de_famille_sans_numero_de_rendez_vous(self):
        booking = make_booking(make_teacher(), next_weekday(1, 14, 0))
        with self.assertLogs("resco.security", logging.INFO) as logs:
            security.log_event("public_booking_created", None, booking=booking.pk, teacher=booking.teacher_id)
        line = logs.output[0]
        self.assertIn("security public_booking_created user=None", line)
        self.assertNotIn("'booking'", line)
        self.assertIn("'teacher'", line)
        # En base, le détail complet reste (extrait, effacement de l'adresse IP).
        self.assertEqual(SecurityEvent.objects.get().detail["booking"], booking.pk)

    def test_reservation_refaite_sans_l_ancien_numero(self):
        """Relecture 1 : « personal_rebook » porte aussi l'ancien rendez-vous (clé « previous »)."""
        request = RequestFactory().post("/rendez-vous/reserver/")
        request.client_ip = "203.0.113.7"
        with self.assertLogs("resco.security", logging.INFO) as logs:
            security.log_event("personal_rebook", request, booking=57, previous=42)
        line = logs.output[0]
        self.assertIn("security personal_rebook user=None ip=203.0.113.7", line)
        self.assertNotIn("57", line)
        self.assertNotIn("42", line)
        self.assertNotIn("'previous'", line)
        self.assertEqual(SecurityEvent.objects.get().detail, {"booking": 57, "previous": 42})

    def test_action_d_agent_inchangee(self):
        agent = make_user(Role.MANAGER)
        with self.assertLogs("resco.security", logging.INFO) as logs:
            security.log_event("staff_booking_moved", None, user=agent, booking=42, teacher=3)
        self.assertIn("'booking': 42", logs.output[0])
        with self.assertLogs("resco.security", logging.INFO) as logs:
            security.log_event("staff_booking_moved", None, user=agent, booking=43, previous=41)
        self.assertIn("'previous': 41", logs.output[0])

    def test_tout_numero_de_rendez_vous_des_espaces_familles_est_retire(self):
        """Garde-fou : dans les espaces publics et familles (aucun compte d'agent), toute clé du détail dont la valeur
        vient d'un rendez-vous doit être retirée du journal du système (core.security.FAMILY_BOOKING_KEYS)."""
        root = Path(settings.BASE_DIR)
        call = re.compile(r"log_(?:event|throttled)\((.*?)\)\n", re.S)
        keyword = re.compile(r"(\w+)=([^,()]*(?:\([^()]*\))?[^,()]*)")
        checked = 0
        for app in ("public", "personal"):
            for path in (root / app).rglob("*.py"):
                if "tests" in path.parts:
                    continue
                for match in call.finditer(path.read_text(encoding="utf-8")):
                    arguments = match.group(1)
                    if re.search(r"\buser=", arguments):
                        continue
                    for name, value in keyword.findall(arguments):
                        if "booking" in value:
                            checked += 1
                            self.assertIn(name, security.FAMILY_BOOKING_KEYS, f"{path.name} : {name}={value}")
        self.assertGreaterEqual(checked, 8)
