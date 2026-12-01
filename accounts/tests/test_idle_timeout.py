"""Déconnexion de l'espace agents après inactivité (limite n° 5) : core.middleware.StaffIdleTimeoutMiddleware.

- délai réglé par l'administrateur (30 minutes par défaut, borné entre 5 et 240) ; message sur la page de connexion ;
- durée maximale de 8 heures après la connexion, même avec de l'activité ;
- les requêtes automatiques (HEAD, préchargement, en-tête X-Resco-Automatique) ne prolongent pas la session ;
- sans effet sur le site public, les familles et le mode intégré ; une visite du site public ne prolonge rien ;
- réglage dans les paramètres (bornes, valeur vide).
"""

import datetime as dt
from unittest import mock

from django.test import Client
from django.urls import reverse

from accounts.tests.helpers import FIXED_TIME, AccountsTestCase
from administration.tests.test_admin_settings import settings_data
from core import timeutils
from core.middleware import SESSION_ACTIVITY, SESSION_EXPIRED, SESSION_LOGIN_AT
from core.models import SecurityEvent, SiteSettings, StaffUser

START = dt.datetime(2026, 10, 16, 8, 0, tzinfo=dt.UTC)


class IdleTestCase(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.now = START
        self.enterContext(mock.patch.object(timeutils, "now", side_effect=lambda: self.now))

    def advance(self, **delta):
        self.now += dt.timedelta(**delta)

    def login(self, client=None, attempt=0):
        """Connexion par le vrai parcours (complete_login pose les horodatages). `attempt` : un code TOTP neuf."""
        client = client or self.client
        self.full_login(client=client, at=FIXED_TIME + 60 * attempt)
        return client

    def agenda(self, client=None, **headers):
        return (client or self.client).get(reverse("staff:agenda"), headers=headers)

    def assertExpired(self, response, reason="inactivite"):
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(reverse("accounts:login")))
        self.assertFalse(self.is_authenticated())
        self.assertEqual(self.client.session.get(SESSION_EXPIRED), reason)


class IdleTimeoutTests(IdleTestCase):
    def test_horodatages_poses_a_la_connexion(self):
        self.login()
        session = self.client.session
        self.assertEqual(session[SESSION_LOGIN_AT], int(START.timestamp()))
        self.assertEqual(session[SESSION_ACTIVITY], int(START.timestamp()))

    def test_deconnexion_apres_30_minutes_sans_activite(self):
        self.login()
        self.advance(minutes=29)
        self.assertEqual(self.agenda().status_code, 200)
        self.advance(minutes=30, seconds=30)
        response = self.agenda()
        self.assertExpired(response)
        self.assertEqual(response["Location"], reverse("accounts:login") + "?suite=/gestion/agenda")
        self.assertEqual(response["Cache-Control"], "no-store")
        event = SecurityEvent.objects.get(kind="session_expired")
        self.assertEqual((event.user, event.detail), (self.user, {"reason": "inactivite", "idle_minutes": 30}))

    def test_l_activite_prolonge_la_session(self):
        self.login()
        for _ in range(6):
            self.advance(minutes=20)
            self.assertEqual(self.agenda().status_code, 200)
        self.assertTrue(self.is_mfa_verified())

    def test_message_clair_sur_la_page_de_connexion_une_seule_fois(self):
        self.login()
        self.advance(minutes=31)
        response = self.client.get(reverse("staff:agenda"), follow=True)
        self.assertContains(response, "Votre session a expiré par inactivité")
        self.assertContains(response, 'role="status"')
        again = self.client.get(reverse("accounts:login"))
        self.assertNotContains(again, "expiré par inactivité")

    def test_message_garde_pour_la_page_rechargee_apres_un_script(self):
        """L'agenda charge un rendez-vous par script : la redirection ne doit pas « consommer » le message."""
        self.login()
        self.advance(minutes=31)
        self.client.get(reverse("staff:agenda"), headers={"X-Requested-With": "fetch"}, follow=True)
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, "Votre session a expiré par inactivité")

    def test_message_aussi_sur_la_page_de_l_annuaire(self):
        from accounts.tests.ldap_helpers import ldap_settings

        self.login()
        self.advance(minutes=31)
        self.agenda()
        with ldap_settings():
            response = self.client.get(reverse("accounts:ldap_login"))
        self.assertContains(response, "Votre session a expiré par inactivité")

    def test_formulaire_envoye_apres_expiration(self):
        self.login()
        self.advance(minutes=31)
        response = self.client.post(reverse("accounts:logout"))
        self.assertExpired(response)
        self.assertEqual(response["Location"], reverse("accounts:login"))

    def test_delai_regle_par_l_administrateur(self):
        SiteSettings.objects.update_or_create(pk=1, defaults={"staff_idle_minutes": 5})
        self.login()
        self.advance(minutes=4)
        self.assertEqual(self.agenda().status_code, 200)
        self.advance(minutes=6)
        self.assertExpired(self.agenda())

    def test_delai_borne_meme_si_la_base_contient_une_valeur_hors_limites(self):
        SiteSettings.objects.update_or_create(pk=1, defaults={"staff_idle_minutes": 1})
        self.login()
        self.advance(minutes=4)
        self.assertEqual(self.agenda().status_code, 200)  # 5 minutes au moins
        SiteSettings.objects.filter(pk=1).update(staff_idle_minutes=10000)
        self.advance(minutes=241)
        self.assertExpired(self.agenda())  # 240 minutes au plus

    def test_duree_maximale_de_8_heures_malgre_l_activite(self):
        self.login()
        for _ in range(16):
            self.advance(minutes=29)
            self.agenda()
        self.advance(minutes=29)
        self.assertExpired(self.agenda(), reason="duree")
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, "Votre session a atteint sa durée maximale")


class BackgroundRequestTests(IdleTestCase):
    def test_requetes_automatiques_ne_prolongent_pas_la_session(self):
        variants = ({"X-Resco-Automatique": "1"}, {"Sec-Purpose": "prefetch"}, {"Purpose": "prefetch"})
        for attempt, headers in enumerate(variants):
            with self.subTest(headers=headers):
                self.client = Client()
                self.login(attempt=attempt)
                for _ in range(3):
                    self.advance(minutes=10)
                    self.assertEqual(self.agenda(**headers).status_code, 200)
                self.advance(minutes=1)
                self.assertExpired(self.agenda())

    def test_head_ne_prolonge_pas_la_session(self):
        self.login()
        for _ in range(3):
            self.advance(minutes=10)
            self.client.head(reverse("staff:agenda"))
        self.advance(minutes=1)
        self.assertExpired(self.agenda())

    def test_une_visite_du_site_public_ne_prolonge_pas_la_session(self):
        self.login()
        for _ in range(4):
            self.advance(minutes=10)
            self.assertEqual(self.client.get(reverse("public:home")).status_code, 200)
        self.assertExpired(self.agenda())


class OtherAreasTests(IdleTestCase):
    def test_site_public_et_mode_integre_non_concernes(self):
        """Un agent inactif depuis longtemps peut toujours consulter le site public et le mode intégré."""
        self.login()
        self.advance(hours=3)
        self.assertEqual(self.client.get(reverse("public:home")).status_code, 200)
        self.assertEqual(self.client.get("/integre/").status_code, 200)
        self.assertFalse(SecurityEvent.objects.filter(kind="session_expired").exists())

    def test_session_ouverte_avant_la_mise_a_jour_non_modifiee(self):
        """Sans horodatage, la session n'est ni contrôlée ni réenregistrée : sa date d'expiration en base la borne."""
        self.force_agent_session(self.client)
        self.advance(hours=3)
        response = self.agenda()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_ACTIVITY, self.client.session)

    def test_etape_intermediaire_non_concernee(self):
        """Mot de passe accepté, code pas encore saisi : c'est la limite de 5 minutes existante qui s'applique."""
        self.post_password()
        response = self.client.get(reverse("accounts:mfa_verify"))
        self.assertEqual(response.status_code, 200)


class SettingsFormTests(IdleTestCase):
    def setUp(self):
        super().setUp()
        self.admin = StaffUser.objects.get(pk=self.user.pk)
        self.admin.role = StaffUser.Role.ADMIN
        self.admin.save(update_fields=["role"])
        self.login()

    def post_settings(self, value):
        return self.client.post(reverse("administration:data_settings", kwargs={"subject": "connexions"}), settings_data(staff_idle_minutes=value))

    def test_champ_present_dans_une_section_a_part(self):
        response = self.client.get(reverse("administration:data_settings", kwargs={"subject": "connexions"}))
        # Page « Sécurité des connexions », rangée dans « Données et sécurité » (version 0.7.0-rc2).
        self.assertContains(response, "<h1>Sécurité des connexions</h1>", html=True)
        self.assertContains(response, 'name="staff_idle_minutes"')
        self.assertContains(response, 'aria-describedby="aide-staff_idle_minutes"')

    def test_bornes(self):
        for value in ("4", "241", "0", "-3"):
            with self.subTest(value=value):
                response = self.post_settings(value)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(SiteSettings.load().staff_idle_minutes, 30)

    def test_valeur_enregistree_et_journalisee(self):
        response = self.post_settings("45")
        self.assertRedirects(response, reverse("administration:data_settings", kwargs={"subject": "connexions"}))
        self.assertEqual(SiteSettings.load().staff_idle_minutes, 45)
        event = SecurityEvent.objects.get(kind="admin_settings_updated")
        self.assertEqual(event.detail["changes"]["staff_idle_minutes"], {"old": 30, "new": 45})

    def test_valeur_vide_donne_la_valeur_conseillee(self):
        SiteSettings.objects.filter(pk=1).update(staff_idle_minutes=90)
        self.post_settings("")
        self.assertEqual(SiteSettings.load().staff_idle_minutes, 30)
