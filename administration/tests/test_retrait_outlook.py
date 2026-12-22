"""Lien avec Outlook retiré (version 0.7.0-rc2) : plus rien de visible dans l'espace agents ni dans l'administration,
et les anciennes adresses mènent à une page qui existe, sans rien écrire.

- Réglages : plus de sujet « Lien avec Outlook » (liste des sujets, sous-navigation, « Que voulez-vous faire ? ») ;
  son ancienne adresse ramène à la liste des sujets avec un message, en GET comme en POST, sans rien enregistrer.
- Fiche du professeur : plus de partie « Lien avec Outlook » ; les anciennes adresses « créer », « changer » et
  « couper » ramènent à la fiche avec un message, sans créer, changer ni supprimer d'adresse, sans rien noter.
- Espace agents : plus d'entrée « Lien avec Outlook » dans « Mon compte » ; /gestion/outlook/… (page, confirmations,
  aide pas à pas) ramènent à l'agenda avec un message, pour tous les rôles, en GET comme en POST, sans rien écrire.
- Aucune page des agents ne parle plus d'Outlook, même quand les anciennes cases valent « activé » en base et qu'une
  ancienne adresse d'abonnement existe. Les « comme Outlook » de l'agenda et des rappels ne sont que des commentaires
  (gabarits, scripts, feuilles de style) : rien de visible.
- Journal de sécurité : les anciens événements du lien restent lisibles.
"""

import re

from django.test import Client
from django.urls import reverse

from administration.tests.admin_helpers import RETIRED_ROUTES, AdminTestCase, login, messages_of, url
from core import timeutils
from core.models import Booking, CalendarFeed, SecurityEvent, SiteSettings, StaffUser
from core.tests.factories import make_user
from core.tests.test_noms_retenus import ROOT, _visible_sources

Role = StaffUser.Role
NBSP = " "
STAFF_RETIRED = ("staff:outlook", "staff:outlook_renew", "staff:outlook_revoke", "staff:outlook_help")
OUTLOOK_EVENTS = ("outlook_feed_created", "outlook_feed_renewed", "outlook_feed_revoked", "outlook_feed_updated")

# Seuls textes qui peuvent encore citer Outlook : messages qui disent que le lien n'existe plus (anciennes adresses,
# message encore en file), libellés des anciens événements du journal, note de l'export complet sur son fichier
# gardé vide, libellés des colonnes gardées en base (jamais affichés : aucun formulaire ne les contient).
OUTLOOK_ALLOWED = {
    "administration/journal_labels.py",
    "administration/views_journal.py",
    "administration/views_settings.py",
    "administration/views_teachers.py",
    "core/models.py",
    "notifications/services.py",
    "reports/fulldump.py",
    "staff/outlook.py",
}


def old_settings_enabled():
    SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(
        outlook_feed_enabled=True, outlook_invitations_enabled=True, outlook_student_names=True
    )


def visible_text(response):
    """Texte de la page sans ses commentaires de gabarit (déjà retirés au rendu) ni ses scripts et styles liés."""
    html = response.content.decode()
    return re.sub(r"<script\b.*?</script>", "", html, flags=re.S)


class RetiredTestCase(AdminTestCase):
    def setUp(self):
        super().setUp()
        old_settings_enabled()
        self.feed = CalendarFeed.objects.create(teacher=self.teacher, salt="0f" * 16, token_hash="ab" * 32)
        self.professor = make_user(Role.PROFESSOR, teacher=self.teacher, contacts="own")
        self.teacher.notification_email = self.professor.email
        self.teacher.save(update_fields=["notification_email"])

    def assertNothingWritten(self, site_before):
        feed = CalendarFeed.objects.get(pk=self.feed.pk)
        self.assertEqual((feed.salt, feed.token_hash, feed.include_personal), ("0f" * 16, "ab" * 32, False))
        self.assertEqual(CalendarFeed.objects.count(), 1)
        self.assertFalse(SecurityEvent.objects.filter(kind__in=OUTLOOK_EVENTS).exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())
        self.assertEqual(SiteSettings.load().updated_at, site_before.updated_at)


class SettingsTests(RetiredTestCase):
    def test_sujet_absent_des_reglages(self):
        for address in (url("settings"), url("settings_subject", subject="reservation"), url("tasks"), url("home")):
            with self.subTest(address=address):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, url("settings_subject", subject="outlook"))
                self.assertNotContains(response, "Outlook")
                self.assertNotContains(response, "abonnement")

    def test_ancienne_adresse_du_sujet(self):
        site = SiteSettings.load()
        for method in ("get", "post"):
            with self.subTest(method=method):
                data = {"outlook_feed_enabled": "", "outlook_student_names": ""} if method == "post" else {}
                response = getattr(self.client, method)(url("settings_subject", subject="outlook"), data)
                self.assertRedirects(response, url("settings"))
                self.assertIn(
                    f"Le lien avec Outlook n'existe plus{NBSP}: il n'y a rien à régler.", messages_of(response)
                )
        self.assertNothingWritten(site)
        site = SiteSettings.load()  # rien de décoché : les anciennes cases gardent leur valeur (retour arrière)
        self.assertEqual(
            (site.outlook_feed_enabled, site.outlook_invitations_enabled, site.outlook_student_names),
            (True, True, True),
        )

    def test_un_sujet_inconnu_reste_introuvable(self):
        self.assertEqual(self.client.get(url("settings_subject", subject="calendrier")).status_code, 404)
        self.assertEqual(self.client.get(url("data_settings", subject="outlook")).status_code, 404)


class TeacherTests(RetiredTestCase):
    def test_fiche_sans_lien_avec_outlook(self):
        response = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertEqual(response.status_code, 200)
        for text in ("Outlook", "abonnement", "lien-outlook", "Invitations", "/gestion/outlook/"):
            self.assertNotContains(response, text)
        self.assertNotIn("outlook", response.context)

    def test_anciennes_adresses_de_la_fiche(self):
        site = SiteSettings.load()
        back = url("teacher_edit", pk=self.teacher.pk)
        for name in ("teacher_outlook", "teacher_outlook_renew", "teacher_outlook_revoke"):
            for method, data in (
                ("get", {}),
                ("post", {"action": "creer"}),
                ("post", {"action": "personnels", "include_personal": "on"}),
            ):
                with self.subTest(name=name, method=method, data=data):
                    response = getattr(self.client, method)(url(name, pk=self.teacher.pk), data)
                    self.assertRedirects(response, back)
                    self.assertIn(
                        f"Le lien avec Outlook n'existe plus{NBSP}: il n'y a rien à régler pour ce professeur.",
                        messages_of(response),
                    )
        self.assertNothingWritten(site)
        self.assertEqual(self.client.get(url("teacher_outlook", pk=999999)).status_code, 404)

    def test_anciennes_adresses_refusees_aux_autres_roles_et_sans_connexion(self):
        routes = [
            (name, {key: self.teacher.pk if value == "teacher" else value for key, value in kwargs.items()})
            for name, kwargs in RETIRED_ROUTES
        ]
        site = SiteSettings.load()
        # Version 1.4.0 : le gestionnaire gère les professeurs et les réglages, comme l'administrateur (mêmes réponses).
        for role in (Role.READER, Role.PROFESSOR):
            client = login(Client(), make_user(role, teacher=self.teacher if role == Role.PROFESSOR else None))
            for name, kwargs in routes:
                with self.subTest(role=role, name=name):
                    self.assertEqual(client.get(url(name, **kwargs)).status_code, 403)
                    self.assertEqual(client.post(url(name, **kwargs), {"action": "creer"}).status_code, 403)
        for name, kwargs in routes:
            with self.subTest(anonyme=name):
                response = Client().post(url(name, **kwargs), {"action": "creer"})
                self.assertEqual(response.status_code, 302)
                self.assertIn("/gestion/connexion", response["Location"])
        self.assertNothingWritten(site)

    def test_jeton_csrf_toujours_exige(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        site = SiteSettings.load()
        for name, kwargs in RETIRED_ROUTES:
            kwargs = {key: self.teacher.pk if value == "teacher" else value for key, value in kwargs.items()}
            with self.subTest(name=name):
                self.assertEqual(client.post(url(name, **kwargs), {"action": "creer"}).status_code, 403)
        self.assertNothingWritten(site)


class StaffTests(RetiredTestCase):
    def test_mon_compte_sans_lien_avec_outlook(self):
        client = login(Client(), self.professor)
        response = client.get(reverse("staff:agenda"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "/gestion/outlook/")
        self.assertNotContains(response, "Outlook")
        self.assertContains(response, "Personnaliser mon agenda")  # le menu « Mon compte » est bien là

    def test_anciennes_pages_menent_a_l_agenda_sans_rien_ecrire(self):
        site = SiteSettings.load()
        for role in (Role.PROFESSOR, Role.READER, Role.MANAGER, Role.ADMIN):
            user = self.professor if role == Role.PROFESSOR else make_user(role)
            client = login(Client(), user)
            for name in STAFF_RETIRED:
                for method, data in (
                    ("get", {}),
                    ("post", {"action": "creer"}),
                    ("post", {"action": "personnels", "include_personal": "on"}),
                ):
                    with self.subTest(role=role, name=name, method=method, data=data):
                        response = getattr(client, method)(reverse(name), data)
                        self.assertRedirects(response, reverse("staff:agenda"))
                        self.assertIn(
                            "Le lien avec Outlook n'existe plus. Les rendez-vous se consultent ici, dans l'agenda.",
                            messages_of(response),
                        )
        self.assertNothingWritten(site)
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_action_refused").exists())

    def test_anciennes_pages_sans_connexion_ni_jeton_csrf(self):
        for name in STAFF_RETIRED:
            with self.subTest(name=name):
                response = Client().get(reverse(name))
                self.assertEqual(response.status_code, 302)
                self.assertIn("/gestion/connexion", response["Location"])
        client = login(Client(enforce_csrf_checks=True), self.professor)
        site = SiteSettings.load()
        for name in STAFF_RETIRED:
            with self.subTest(csrf=name):
                self.assertEqual(client.post(reverse(name), {"action": "creer"}).status_code, 403)
        self.assertNothingWritten(site)


class NoOutlookTraceTests(RetiredTestCase):
    def setUp(self):
        super().setUp()
        start = timeutils.now().replace(hour=9, minute=0, second=0, microsecond=0)
        self.booking = Booking.objects.create(
            teacher=self.teacher,
            starts_at=start,
            ends_at=start.replace(hour=9, minute=30),
            student_last_name="Martin",
            student_first_name="Léa",
            instrument="Violon",
            email="famille@example.invalid",
        )
        # Ancien événement du journal (avant la mise à jour) : il reste lisible, avec son libellé.
        SecurityEvent.objects.create(kind="outlook_feed_revoked", detail={"teacher": self.teacher.pk})

    def staff_pages(self):
        return [
            reverse("staff:agenda"),
            reverse("staff:agenda") + "?vue=semaine",
            reverse("staff:bookings"),
            reverse("staff:booking_detail", kwargs={"pk": self.booking.pk}),
            reverse("staff:my_reminders"),
            reverse("staff:notifications"),
            reverse("staff:agenda_display"),
            reverse("staff:category_list"),
            reverse("staff:bulk_search"),
            reverse("staff:personal_slot_add"),
            reverse("reports:home"),
        ]

    def admin_pages(self):
        pages = [
            url("home"),
            url("tasks"),
            url("teachers"),
            url("teacher_edit", pk=self.teacher.pk),
            url("users"),
            url("mail"),
            url("settings"),
            url("data_security"),
            url("lists"),
            url("embed"),
            url("availability") + f"?prof={self.teacher.pk}",
        ]
        pages += [url("settings_subject", subject=key) for key in ("reservation", "etablissement", "accessibilite")]
        pages += [url("data_settings", subject=key) for key in ("conservation", "informations", "connexions")]
        return pages

    def test_aucune_trace_d_outlook_dans_les_pages_des_agents(self):
        for user, pages in (
            (self.professor, self.staff_pages()),
            (make_user(Role.MANAGER, contacts="all"), self.staff_pages()),
            (self.admin, self.staff_pages() + self.admin_pages()),
        ):
            client = login(Client(), user)
            for address in pages:
                with self.subTest(role=user.role, address=address):
                    response = client.get(address)
                    # 403 : page réservée à d'autres rôles (annulation en masse pour un professeur) ; vérifiée aussi.
                    self.assertIn(response.status_code, (200, 403))
                    text = visible_text(response)
                    self.assertNotIn("Outlook", text)
                    self.assertNotIn("/gestion/outlook/", text)
                    self.assertNotIn("/calendrier/", text)

    def test_anciens_evenements_du_journal_lisibles(self):
        response = self.client.get(url("security"))
        self.assertContains(response, "Lien avec Outlook coupé (l&#x27;adresse d&#x27;abonnement ne fonctionne plus)")

    def test_aucun_texte_affichable_ne_cite_outlook_hors_des_exceptions(self):
        found = []
        for path, chunks in _visible_sources():
            name = str(path.relative_to(ROOT))
            if name in OUTLOOK_ALLOWED:
                continue
            found += [name for chunk in chunks if "Outlook" in chunk]
        self.assertEqual(found, [])
        # Les scripts et feuilles de style servis ne citent Outlook que dans leurs commentaires (« comme Outlook »).
        for path in sorted(ROOT.glob("*/static/**/*")):
            if path.suffix not in (".js", ".css") or "node_modules" in path.parts:
                continue
            text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
            text = re.sub(r"(^|\s)//[^\n]*", "", text)
            with self.subTest(fichier=str(path.relative_to(ROOT))):
                self.assertNotIn("Outlook", text)
        self.assertFalse((ROOT / "staff" / "static" / "staff" / "outlook.js").exists())
