"""Limite de sessions simultanées par agent et page « Mes sessions » (chantier F, limite n° 5 de mesures.md).

- au-delà de N sessions ouvertes (3 par défaut, de 1 à 10), la plus ancienne est fermée, jamais la nouvelle connexion
  refusée ; journal de sécurité ;
- les trois modes de connexion (compte local, annuaire, compte Microsoft) passent par la même règle ;
- les sessions terminées (déconnexion, inactivité, fermeture par un administrateur) ne comptent pas ;
- la clé d'une session renouvelée (changement de mot de passe…) est suivie ;
- « Mes sessions » : liste (appareil approximatif, adresse masquée) et fermeture des AUTRES sessions de l'agent
  seulement ;
- données réduites au minimum et purgées.
"""

import threading
from unittest import mock

from django.contrib.auth import HASH_SESSION_KEY
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse

from accounts import directory, sessions
from accounts.services import end_sessions
from accounts.tests.helpers import FIXED_TIME, NEW_PASSWORD, PASSWORD, AccountsTestCase, clock_at, code_for, make_agent
from accounts.tests.ldap_helpers import AGENT_PASSWORD, LdapTestCase, ldap_login, make_ldap_agent
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from administration.tests.test_admin_settings import settings_data
from core import timeutils
from core.middleware import SESSION_ACTIVITY
from core.models import SecurityEvent, SiteSettings, StaffSession
from core.session_store import SessionStore
from core.tests.factories import make_user
from notifications import services as purge_services

FIREFOX_WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0"
EDGE = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 "
    "Edg/126.0"
)
SAFARI_IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 "
    "Mobile/15E148 Safari/604.1"
)
CHROME_ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Mobile"


def set_limit(value):
    SiteSettings.objects.update_or_create(pk=1, defaults={"staff_max_sessions": value})


def is_open(client):
    return client.get(reverse("staff:agenda")).status_code == 200


class LocalSessionsTestCase(AccountsTestCase):
    def login(self, number, user_agent=FIREFOX_WINDOWS, user=None):
        """Connexion complète dans un nouveau navigateur ; `number` donne un code TOTP neuf (pas de rejeu)."""
        client = Client(HTTP_USER_AGENT=user_agent)
        self.full_login(client=client, user=user, at=FIXED_TIME + 60 * number)
        return client


class LimitTests(LocalSessionsTestCase):
    def test_au_dela_de_trois_la_plus_ancienne_est_fermee(self):
        clients = [self.login(n) for n in range(3)]
        self.assertTrue(all(is_open(client) for client in clients))
        self.assertFalse(self.events("session_limit_closed").exists())
        fourth = self.login(3)
        # La nouvelle connexion réussit toujours ; la première session est fermée, les autres restent ouvertes.
        self.assertTrue(is_open(fourth))
        self.assertFalse(is_open(clients[0]))
        self.assertTrue(is_open(clients[1]) and is_open(clients[2]))
        event = self.events("session_limit_closed").get()
        self.assertEqual((event.user, event.detail), (self.user, {"limit": 3, "closed": 1}))
        self.assertEqual(StaffSession.objects.filter(user=self.user).count(), 3)

    def test_limite_reglee_a_un(self):
        set_limit(1)
        first = self.login(0)
        second = self.login(1)
        self.assertFalse(is_open(first))
        self.assertTrue(is_open(second))
        self.assertEqual(self.events("session_limit_closed").get().detail, {"limit": 1, "closed": 1})

    def test_limite_abaissee_ferme_plusieurs_sessions_a_la_connexion_suivante(self):
        clients = [self.login(n) for n in range(3)]
        set_limit(1)
        last = self.login(3)
        self.assertEqual([is_open(client) for client in clients], [False, False, False])
        self.assertTrue(is_open(last))
        self.assertEqual(self.events("session_limit_closed").get().detail, {"limit": 1, "closed": 3})

    def test_chaque_agent_a_sa_propre_limite(self):
        set_limit(1)
        other = make_agent()
        mine = self.login(0)
        theirs = self.login(1, user=other)
        self.assertTrue(is_open(mine) and is_open(theirs))

    def test_valeur_hors_bornes_en_base_ramenee_entre_1_et_10(self):
        SiteSettings.objects.update_or_create(pk=1, defaults={"staff_max_sessions": 50})
        self.assertEqual(sessions.max_sessions(), 10)
        SiteSettings.objects.filter(pk=1).update(staff_max_sessions=0)
        self.assertEqual(sessions.max_sessions(), 3)

    def test_les_sessions_terminees_ne_comptent_pas(self):
        logged_out = self.login(0)
        logged_out.post(reverse("accounts:logout"))
        idle = self.login(1)
        session = idle.session
        session[SESSION_ACTIVITY] = int(timeutils.now().timestamp()) - 31 * 60  # inactive depuis 31 minutes
        session.save()
        closed_by_admin = self.login(2)
        Session.objects.filter(session_key=closed_by_admin.session.session_key).delete()
        clients = [self.login(n) for n in range(3, 6)]
        self.assertTrue(all(is_open(client) for client in clients))
        self.assertFalse(self.events("session_limit_closed").exists())

    def test_la_deconnexion_efface_la_ligne(self):
        client = self.login(0)
        self.assertEqual(StaffSession.objects.count(), 1)
        client.post(reverse("accounts:logout"))
        self.assertEqual(StaffSession.objects.count(), 0)

    def test_session_renouvelee_suivie(self):
        client = self.login(0)
        before = client.session.session_key
        response = client.post(
            reverse("accounts:password_change"),
            {"old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        after = client.session.session_key
        self.assertNotEqual(before, after)
        self.assertEqual(list(StaffSession.objects.values_list("session_key", flat=True)), [after])
        # Toujours comptée : avec une limite d'une session, la connexion suivante (nouveau mot de passe) la ferme.
        set_limit(1)
        other = Client(HTTP_USER_AGENT=FIREFOX_WINDOWS)
        self.assertEqual(self.post_password(password=NEW_PASSWORD, client=other).status_code, 302)
        with clock_at(FIXED_TIME + 60):
            self.post_code(code_for(self.user, FIXED_TIME + 60), client=other)
        self.assertTrue(is_open(other))
        self.assertFalse(is_open(client))

    def test_force_login_des_tests_n_est_pas_compte(self):
        # Une session sans connexion complète (ouverte avant la mise à jour, ou force_login) n'a pas de ligne.
        self.force_agent_session(Client())
        self.assertEqual(StaffSession.objects.count(), 0)


class DonneesTests(LocalSessionsTestCase):
    def test_appareil_approximatif_et_adresse_masquee(self):
        self.login(0, user_agent=EDGE)
        entry = StaffSession.objects.get()
        self.assertEqual(entry.device, "Edge · Windows")
        self.assertEqual(entry.network, "127.0.0.x")
        self.assertEqual(entry.user, self.user)

    def test_purge_des_lignes_de_sessions_disparues(self):
        client = self.login(0)
        self.login(1)
        Session.objects.filter(session_key=client.session.session_key).delete()
        self.assertEqual(StaffSession.purge_closed(), 1)
        self.assertEqual(StaffSession.objects.count(), 1)

    def test_purge_nocturne(self):
        client = self.login(0)
        Session.objects.filter(session_key=client.session.session_key).delete()
        with mock.patch.object(purge_services, "call_command"):
            purge_services.purge_old_data()
        self.assertEqual(StaffSession.objects.count(), 0)

    def test_fermeture_par_un_administrateur(self):
        client = self.login(0)
        end_sessions(self.user)
        self.assertFalse(is_open(client))
        self.assertEqual(sessions.open_sessions(self.user), [])
        self.assertEqual(StaffSession.objects.count(), 0)  # ligne effacée au passage


class DescriptionTests(SimpleTestCase):
    def test_appareils(self):
        cases = {
            FIREFOX_WINDOWS: "Firefox · Windows",
            EDGE: "Edge · Windows",
            SAFARI_IPHONE: "Safari · iPhone",
            CHROME_ANDROID: "Chrome · Android",
            "": "Navigateur inconnu · système inconnu",
            None: "Navigateur inconnu · système inconnu",
        }
        for user_agent, expected in cases.items():
            self.assertEqual(sessions.describe_device(user_agent), expected)

    def test_adresses(self):
        self.assertEqual(sessions.mask_address("192.0.2.45"), "192.0.2.x")
        self.assertEqual(sessions.mask_address("2001:db8:85a3::8a2e:370:7334"), "2001:db8:85a3:…")
        self.assertEqual(sessions.mask_address("2001:0db8:0000::1"), "2001:db8:0:…")
        self.assertEqual(sessions.mask_address(None), "")
        self.assertEqual(sessions.mask_address("pas une adresse"), "")


class MesSessionsPageTests(LocalSessionsTestCase):
    def test_liste_et_session_en_cours(self):
        self.login(0, user_agent=SAFARI_IPHONE)
        current = self.login(1, user_agent=FIREFOX_WINDOWS)
        response = current.get(reverse("accounts:my_sessions"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Safari · iPhone")
        self.assertContains(response, "Firefox · Windows")
        self.assertContains(response, "127.0.0.x")
        self.assertNotContains(response, "127.0.0.1")
        self.assertContains(response, 'status-badge confirmed">Cette session', count=1)
        self.assertContains(response, 'name="session"', count=1)  # un seul bouton : l'autre session
        self.assertContains(response, "<caption")
        self.assertContains(response, '<th scope="col">Appareil (approximatif)</th>', html=True)
        self.assertIn("no-store", response["Cache-Control"])

    def test_lien_dans_l_en_tete(self):
        client = self.login(0)
        self.assertContains(client.get(reverse("staff:agenda")), f'href="{reverse("accounts:my_sessions")}"')

    def test_fermer_une_autre_session(self):
        other = self.login(0)
        current = self.login(1)
        entry = StaffSession.objects.get(session_key=other.session.session_key)
        response = current.post(reverse("accounts:my_sessions"), {"session": entry.pk}, follow=True)
        self.assertContains(response, "La session a été fermée")
        self.assertFalse(is_open(other))
        self.assertTrue(is_open(current))
        self.assertEqual(self.events("session_closed").get().detail, {"closed": 1})

    def test_fermer_toutes_les_autres(self):
        others = [self.login(n) for n in range(2)]
        current = self.login(2)
        response = current.post(reverse("accounts:my_sessions"), {"toutes": "1"}, follow=True)
        self.assertContains(response, "Vos autres sessions ont été fermées (2)")
        self.assertFalse(any(is_open(client) for client in others))
        self.assertTrue(is_open(current))

    def test_la_session_en_cours_ne_se_ferme_pas_ici(self):
        current = self.login(0)
        entry = StaffSession.objects.get()
        current.post(reverse("accounts:my_sessions"), {"session": entry.pk})
        self.assertTrue(is_open(current))
        self.assertFalse(self.events("session_closed").exists())

    def test_impossible_de_fermer_la_session_d_un_autre_agent(self):
        other_agent = make_agent()
        theirs = self.login(0, user=other_agent)
        mine = self.login(1)
        entry = StaffSession.objects.get(user=other_agent)
        for value in (entry.pk, f"{entry.pk} ", "-1", "abc", ""):
            response = mine.post(reverse("accounts:my_sessions"), {"session": value}, follow=True)
            self.assertEqual(response.status_code, 200)
        self.assertTrue(is_open(theirs))
        mine.post(reverse("accounts:my_sessions"), {"toutes": "1"})
        self.assertTrue(is_open(theirs))

    def test_reservee_aux_agents_connectes_et_csrf(self):
        anonymous = self.client.get(reverse("accounts:my_sessions"))
        self.assertEqual(anonymous.status_code, 302)
        self.assertTrue(anonymous["Location"].startswith(reverse("accounts:login")))
        current = self.login(0)
        csrf = Client(enforce_csrf_checks=True, HTTP_USER_AGENT=FIREFOX_WINDOWS)
        csrf.cookies = current.cookies
        self.assertEqual(csrf.post(reverse("accounts:my_sessions"), {"toutes": "1"}).status_code, 403)

    def test_tous_les_roles(self):
        for number, role in enumerate(("reader", "professor", "manager", "admin")):
            agent = make_agent(role=role)
            with self.subTest(role=role):
                client = self.login(number, user=agent)
                self.assertEqual(client.get(reverse("accounts:my_sessions")).status_code, 200)


class ReglageTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.admin = make_user("admin")
        self.force_agent_session(self.client, self.admin)

    def post(self, value):
        return self.client.post(reverse("administration:data_settings", kwargs={"subject": "connexions"}), settings_data(staff_max_sessions=value))

    def test_bornes(self):
        for value in ("0", "11", "-1", "x"):
            self.assertEqual(self.post(value).status_code, 200)
        self.assertEqual(SiteSettings.load().staff_max_sessions, 3)
        self.assertEqual(self.post("5").status_code, 302)
        self.assertEqual(SiteSettings.load().staff_max_sessions, 5)
        event = SecurityEvent.objects.filter(kind="admin_settings_updated").last()
        self.assertEqual(event.detail["changes"]["staff_max_sessions"], {"old": 3, "new": 5})

    def test_vide_vaut_trois(self):
        SiteSettings.objects.update_or_create(pk=1, defaults={"staff_max_sessions": 7})
        self.post("")
        self.assertEqual(SiteSettings.load().staff_max_sessions, 3)

    def test_champ_dans_la_section_securite(self):
        response = self.client.get(reverse("administration:data_settings", kwargs={"subject": "connexions"}))
        self.assertContains(response, 'name="staff_max_sessions"')
        self.assertContains(response, 'aria-describedby="aide-staff_max_sessions"')


class AnnuaireTests(LdapTestCase):
    """Compte de l'annuaire : même limite (page de connexion commune, annuaire simulé)."""

    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.enterContext(
            mock.patch.object(directory, "authenticate", return_value=directory.DirectoryResult(directory.OK))
        )

    def login(self, number):
        client = Client(HTTP_USER_AGENT=FIREFOX_WINDOWS)
        at = FIXED_TIME + 60 * number
        with clock_at(at):
            response = ldap_login(client, self.agent, AGENT_PASSWORD, code_for(self.agent, at))
        self.assertEqual(response.status_code, 302)
        return client

    def test_limite_appliquee(self):
        set_limit(1)
        first = self.login(0)
        second = self.login(1)
        self.assertFalse(is_open(first))
        self.assertTrue(is_open(second))
        event = SecurityEvent.objects.get(kind="session_limit_closed")
        self.assertEqual((event.user, event.detail), (self.agent, {"limit": 1, "closed": 1}))


class MicrosoftTests(OidcTestCase):
    """Compte Microsoft : même limite (retour du faux fournisseur, puis code de l'application)."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def login(self, number):
        client = Client(HTTP_USER_AGENT=FIREFOX_WINDOWS)
        self.full_login(client)
        at = FIXED_TIME + 60 * number
        with clock_at(at):
            response = client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent, at)})
        self.assertEqual(response.status_code, 302)
        return client

    def test_limite_appliquee(self):
        set_limit(1)
        first = self.login(0)
        second = self.login(1)
        self.assertFalse(is_open(first))
        self.assertTrue(is_open(second))
        self.assertEqual(SecurityEvent.objects.get(kind="session_limit_closed").user, self.agent)


class SansLimiteTests(TestCase):
    """Le site public et les familles ne sont pas concernés : aucune ligne, aucune requête de plus."""

    def test_site_public(self):
        self.client.get("/")
        self.assertEqual(StaffSession.objects.count(), 0)


class ConcurrenceTests(TransactionTestCase):
    """Deux connexions du même agent au même instant (limite d'une session) : le verrou sur la ligne de l'agent les
    range l'une après l'autre ; il reste exactement une session ouverte, jamais deux."""

    def test_deux_connexions_simultanees(self):
        agent = make_agent()
        set_limit(1)
        requests = []
        for _ in range(2):
            store = SessionStore()
            store["_auth_user_id"] = str(agent.pk)
            store[HASH_SESSION_KEY] = agent.get_session_auth_hash()
            store.create()
            request = RequestFactory().get("/", HTTP_USER_AGENT=FIREFOX_WINDOWS)
            request.session, request.client_ip = store, "192.0.2.1"
            requests.append(request)
        barrier = threading.Barrier(2)
        errors = []

        def connect(request):
            try:
                barrier.wait()
                sessions.register(request, agent)
            except Exception as error:  # noqa: BLE001 — remonté au fil principal
                errors.append(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=connect, args=(request,)) for request in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(sessions.open_sessions(agent)), 1)
        self.assertEqual(Session.objects.filter(session_key__in=[r.session.session_key for r in requests]).count(), 1)


class RelectureTests(LocalSessionsTestCase):
    """Constats de la relecture adversariale du chantier F."""

    def test_sessions_invalidees_par_un_changement_de_mot_de_passe_ne_comptent_plus(self):
        first = self.login(0)
        second, third = self.login(1), self.login(2)
        response = first.post(
            reverse("accounts:password_change"),
            {"old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(len(sessions.open_sessions(self.user)), 1)  # second et third : invalidées
        fourth = Client(HTTP_USER_AGENT=FIREFOX_WINDOWS)
        self.post_password(password=NEW_PASSWORD, client=fourth)
        with clock_at(FIXED_TIME + 180):
            self.post_code(code_for(self.user, FIXED_TIME + 180), client=fourth)
        # La session vivante (first) n'est pas fermée à la place des sessions mortes.
        self.assertTrue(is_open(first) and is_open(fourth))
        self.assertFalse(is_open(second) or is_open(third))
        self.assertFalse(self.events("session_limit_closed").exists())

    def test_numero_de_session_en_chiffres_non_ascii(self):
        current = self.login(0)
        for value in ("²", "١", "9" * 40):
            self.assertEqual(current.post(reverse("accounts:my_sessions"), {"session": value}).status_code, 302)

    def test_cle_renouvelee_reportee_avant_la_suppression_de_l_ancienne_session(self):
        client = self.login(0)
        store = SessionStore(session_key=client.session.session_key)
        store.load()
        seen = []
        original_delete = SessionStore.delete

        def spy(instance, key=None):
            # Au moment où l'ancienne session disparaît, la trace porte déjà la nouvelle clé.
            seen.append(list(StaffSession.objects.values_list("session_key", flat=True)))
            return original_delete(instance, key)

        with mock.patch.object(SessionStore, "delete", spy):
            store.cycle_key()
        self.assertEqual(seen, [[store.session_key]])
        self.assertEqual(StaffSession.purge_closed(), 0)
        self.assertEqual(StaffSession.objects.get().session_key, store.session_key)


class AncienneCleTests(LocalSessionsTestCase):
    """Changement de SECRET_KEY par prudence, ancienne clé dans SECRET_KEY_FALLBACKS (audit AUT-06, relecture) : une
    session que Django accepte encore reste comptée et visible ; sans l'ancienne clé, elle est fermée partout."""

    NEW_KEY = "nouvelle-cle-secrete-apres-changement-par-prudence-" + "q" * 30

    def test_session_de_l_ancienne_cle_comptee_tant_que_django_l_accepte(self):
        from django.conf import settings
        from django.test import override_settings

        client = self.login(0)
        old_key = settings.SECRET_KEY
        with override_settings(SECRET_KEY=self.NEW_KEY, SECRET_KEY_FALLBACKS=[old_key]):
            self.assertEqual(len(sessions.open_sessions(self.user)), 1)
            self.assertTrue(is_open(client))
            self.assertEqual(StaffSession.objects.filter(user=self.user).count(), 1)

    def test_sans_l_ancienne_cle_la_session_est_fermee(self):
        from django.conf import settings
        from django.test import override_settings

        client = self.login(0)
        self.assertTrue(settings.SECRET_KEY)
        with override_settings(SECRET_KEY=self.NEW_KEY, SECRET_KEY_FALLBACKS=[]):
            self.assertEqual(sessions.open_sessions(self.user), [])
            self.assertFalse(is_open(client))
