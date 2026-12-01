"""Lien avec Outlook (version 0.6.0) : pages du professeur (« Mon compte », aide), fiche du professeur et Paramètres.

Droits de chaque rôle, POST et jeton CSRF, confirmations sans script, journal de sécurité (jamais l'adresse secrète),
textes visibles sans identifiant interne, réglages désactivés par défaut.
"""

import re
from urllib.parse import urlsplit

from django.test import Client
from django.urls import reverse

from administration.forms_admin import settings_snapshot
from administration.tests.test_admin_settings import settings_data
from core.models import CalendarFeed, SecurityEvent, SiteSettings
from core.services import outlook
from staff.tests.helpers import StaffTestCase

# Traces internes qui ne doivent jamais apparaître dans une page (identifiants de décision, mots du travail interne).
INTERNAL = re.compile(r"\b(AR-\d+|D\d{2,}|§\s?\d+|audit|arbitrage|décideur|registre|RFC)\b", re.IGNORECASE)


def enable(feed=True, invitations=True, names=False):
    site = SiteSettings.load()
    site.outlook_feed_enabled = feed
    site.outlook_invitations_enabled = invitations
    site.outlook_student_names = names
    site.save()


def visible_text(response):
    """Texte de la page sans les attributs techniques des balises (classes, adresses)."""
    html = response.content.decode()
    html = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


class ReglagesTests(StaffTestCase):
    def test_desactives_par_defaut(self):
        site = SiteSettings.load()
        self.assertEqual(
            (site.outlook_feed_enabled, site.outlook_invitations_enabled, site.outlook_student_names),
            (False, False, False),
        )

    def test_page_parametres(self):
        self.login(self.admin)
        response = self.client.get(reverse("administration:settings_subject", kwargs={"subject": "outlook"}))
        self.assertContains(response, "<h1>Lien avec Outlook</h1>", html=True)
        self.assertContains(response, "Nom de l&#x27;élève dans Outlook")
        before = settings_snapshot(SiteSettings.load())
        data = settings_data(outlook_feed_enabled="on", outlook_student_names="on")
        response = self.client.post(reverse("administration:settings_subject", kwargs={"subject": "outlook"}), data)
        self.assertEqual(response.status_code, 302)
        site = SiteSettings.load()
        self.assertEqual(
            (site.outlook_feed_enabled, site.outlook_invitations_enabled, site.outlook_student_names),
            (True, False, True),
        )
        event = SecurityEvent.objects.filter(kind="admin_settings_updated").latest("pk")
        self.assertIn("outlook_feed_enabled", event.detail["changes"])
        self.assertFalse(before["outlook_feed_enabled"])

    def test_dans_l_export_complet(self):
        from reports.fulldump import SETTINGS_FIELDS

        for name in ("outlook_feed_enabled", "outlook_invitations_enabled", "outlook_student_names"):
            self.assertIn(name, SETTINGS_FIELDS)


class PageProfesseurTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.prof_alice)

    def page(self):
        return self.client.get(reverse("staff:outlook"))

    def test_lien_du_menu_seulement_si_active(self):
        self.assertNotContains(self.client.get(reverse("staff:agenda")), "Lien avec Outlook")
        enable(feed=False, invitations=True)
        self.assertContains(self.client.get(reverse("staff:agenda")), reverse("staff:outlook"))
        self.login(self.reader)
        self.assertNotContains(self.client.get(reverse("staff:agenda")), reverse("staff:outlook"))

    def test_non_active(self):
        self.assertContains(self.page(), "Lien non activé")
        self.client.post(reverse("staff:outlook"), {"action": "creer"})
        self.assertFalse(CalendarFeed.objects.exists())

    def test_creer_puis_lire_l_adresse(self):
        enable()
        self.assertContains(self.page(), "Créer mon adresse d'abonnement")
        response = self.client.post(reverse("staff:outlook"), {"action": "creer"})
        self.assertRedirects(response, reverse("staff:outlook"))
        feed = CalendarFeed.objects.get(teacher=self.alice)
        url = outlook.feed_url(feed)
        response = self.page()
        self.assertContains(response, f'value="{url}"')
        self.assertContains(response, "Aucun agenda n'a encore lu cette adresse.")
        self.assertEqual(Client().get(urlsplit(url).path).status_code, 200)
        event = SecurityEvent.objects.get(kind="outlook_feed_created")
        self.assertEqual((event.user, event.detail), (self.prof_alice, {"teacher": self.alice.pk}))
        token = urlsplit(url).path.removeprefix("/calendrier/").removesuffix(".ics")
        self.assertFalse(any(token in str(row.detail) for row in SecurityEvent.objects.all()))
        # Une deuxième demande ne change pas l'adresse.
        self.client.post(reverse("staff:outlook"), {"action": "creer"})
        self.assertEqual(outlook.feed_url(CalendarFeed.objects.get(teacher=self.alice)), url)

    def test_creneaux_personnels(self):
        enable()
        feed = outlook.issue_feed(self.alice)
        self.client.post(reverse("staff:outlook"), {"action": "personnels", "include_personal": "on"})
        feed.refresh_from_db()
        self.assertTrue(feed.include_personal)
        self.assertContains(self.page(), 'name="include_personal" id="id_include_personal" checked')
        self.client.post(reverse("staff:outlook"), {"action": "personnels"})
        feed.refresh_from_db()
        self.assertFalse(feed.include_personal)
        self.assertEqual(SecurityEvent.objects.filter(kind="outlook_feed_updated").count(), 2)

    def test_changer_d_adresse_avec_confirmation(self):
        enable()
        old = outlook.feed_url(outlook.issue_feed(self.alice))
        response = self.client.get(reverse("staff:outlook_renew"))
        self.assertContains(response, "Avant de confirmer")
        self.assertEqual(outlook.feed_url(outlook.feed_of(self.alice)), old)  # GET ne change rien
        response = self.client.post(reverse("staff:outlook_renew"))
        self.assertRedirects(response, reverse("staff:outlook"))
        new = outlook.feed_url(outlook.feed_of(self.alice))
        self.assertNotEqual(new, old)
        self.assertEqual(Client().get(urlsplit(old).path).status_code, 404)
        self.assertTrue(SecurityEvent.objects.filter(kind="outlook_feed_renewed").exists())

    def test_desactiver_avec_confirmation(self):
        enable()
        outlook.issue_feed(self.alice)
        self.assertContains(self.client.get(reverse("staff:outlook_revoke")), "Couper le lien avec Outlook")
        self.assertTrue(CalendarFeed.objects.exists())
        self.client.post(reverse("staff:outlook_revoke"))
        self.assertFalse(CalendarFeed.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="outlook_feed_revoked").exists())

    def test_invitations_selon_les_notifications(self):
        enable(feed=False, invitations=True)
        self.assertContains(self.page(), "Chaque e-mail qui vous annonce un nouveau rendez-vous")
        self.alice.notify_each_event = False
        self.alice.save()
        self.assertContains(self.page(), "Un e-mail à chaque événement")
        self.alice.notify_each_event = True
        self.alice.notification_email = ""
        self.alice.save()
        self.assertContains(self.page(), "aucune adresse acceptée")

    def test_nom_de_l_eleve_annonce(self):
        enable()
        self.assertContains(self.page(), "sans le nom de l'élève")
        enable(names=True)
        self.assertContains(self.page(), "prénom et nom de l'élève")

    def test_csrf(self):
        enable()
        client = self.login(self.prof_alice, Client(enforce_csrf_checks=True))
        self.assertEqual(client.post(reverse("staff:outlook"), {"action": "creer"}).status_code, 403)
        self.assertEqual(client.post(reverse("staff:outlook_revoke")).status_code, 403)
        self.assertFalse(CalendarFeed.objects.exists())

    def test_aucune_trace_interne(self):
        enable()
        outlook.issue_feed(self.alice)
        for name in ("staff:outlook", "staff:outlook_help", "staff:outlook_renew", "staff:outlook_revoke"):
            with self.subTest(name):
                text = visible_text(self.client.get(reverse(name)))
                self.assertIsNone(INTERNAL.search(text), INTERNAL.search(text))
                self.assertNotIn("<!--", self.client.get(reverse(name)).content.decode())


class DroitsTests(StaffTestCase):
    def test_autres_roles_refuses(self):
        enable()
        for user in (self.reader, self.manager, self.manager_alice, self.admin):
            with self.subTest(user.role):
                self.login(user)
                self.assertContains(self.client.get(reverse("staff:outlook")), "Réservé aux professeurs")
                self.assertEqual(self.client.post(reverse("staff:outlook"), {"action": "creer"}).status_code, 403)
                self.assertEqual(self.client.post(reverse("staff:outlook_renew")).status_code, 403)
                self.assertEqual(self.client.post(reverse("staff:outlook_revoke")).status_code, 403)
        self.assertFalse(CalendarFeed.objects.exists())
        self.assertEqual(
            SecurityEvent.objects.filter(kind="staff_action_refused", detail__action="outlook").count(), 12
        )

    def test_un_professeur_n_agit_que_sur_son_adresse(self):
        enable()
        bruno_feed = outlook.issue_feed(self.bruno)
        bruno_url = outlook.feed_url(bruno_feed)
        # Carla gère l'agenda d'Alice, mais son adresse d'abonnement reste la sienne.
        self.login(self.prof_carla)
        self.client.post(reverse("staff:outlook"), {"action": "creer"})
        self.client.post(reverse("staff:outlook_revoke"))
        self.assertEqual(outlook.feed_url(outlook.feed_of(self.bruno)), bruno_url)
        self.assertIsNone(outlook.feed_of(self.alice))
        self.assertNotContains(self.client.get(reverse("staff:outlook")), bruno_url)

    def test_aide_ouverte_a_tous(self):
        for user in (self.reader, self.prof_alice, self.admin):
            with self.subTest(user.role):
                self.login(user)
                self.assertContains(self.client.get(reverse("staff:outlook_help")), "À partir d'Internet")

    def test_personne_non_connectee(self):
        for name in ("staff:outlook", "staff:outlook_help", "staff:outlook_renew"):
            response = Client().get(reverse(name))
            self.assertEqual(response.status_code, 302)


class FicheProfesseurTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.admin)
        self.fiche = reverse("administration:teacher_edit", kwargs={"pk": self.alice.pk})

    def test_section_absente_si_desactive(self):
        self.assertNotContains(self.client.get(self.fiche), "lien-outlook")

    def test_creer_changer_desactiver(self):
        enable()
        self.assertContains(self.client.get(self.fiche), "Créer son adresse d'abonnement")
        self.client.post(reverse("administration:teacher_outlook", kwargs={"pk": self.alice.pk}), {"action": "creer"})
        feed = outlook.feed_of(self.alice)
        first = outlook.feed_url(feed)
        self.assertContains(self.client.get(self.fiche), first)
        self.assertEqual(SecurityEvent.objects.get(kind="outlook_feed_created").user, self.admin)
        self.client.post(
            reverse("administration:teacher_outlook", kwargs={"pk": self.alice.pk}),
            {"action": "personnels", "include_personal": "on"},
        )
        self.assertTrue(outlook.feed_of(self.alice).include_personal)
        renew = reverse("administration:teacher_outlook_renew", kwargs={"pk": self.alice.pk})
        self.assertContains(self.client.get(renew), "Avant de confirmer")
        self.client.post(renew)
        self.assertNotEqual(outlook.feed_url(outlook.feed_of(self.alice)), first)
        self.assertTrue(outlook.feed_of(self.alice).include_personal)  # choix gardé
        revoke = reverse("administration:teacher_outlook_revoke", kwargs={"pk": self.alice.pk})
        self.client.post(revoke)
        self.assertIsNone(outlook.feed_of(self.alice))

    def test_refuse_aux_autres_roles(self):
        enable()
        for user in (self.manager, self.prof_alice, self.reader):
            with self.subTest(user.role):
                self.login(user)
                response = self.client.post(
                    reverse("administration:teacher_outlook", kwargs={"pk": self.alice.pk}), {"action": "creer"}
                )
                self.assertEqual(response.status_code, 403)
        self.assertFalse(CalendarFeed.objects.exists())

    def test_invitations_sur_la_fiche(self):
        enable(feed=False, invitations=True)
        self.assertContains(self.client.get(self.fiche), "une invitation est jointe à chaque e-mail")
        self.alice.notify_each_event = False
        self.alice.save()
        self.assertContains(self.client.get(self.fiche), "ce professeur n'en reçoit pas")

    def test_note_des_parametres(self):
        enable()
        self.assertContains(self.client.get(reverse("administration:settings_subject", kwargs={"subject": "outlook"})), reverse("staff:outlook_help"))
