"""Enquête après incident (constat d'audit EXP-10) : repérer une attaque après coup.

- Journal de sécurité : filtres de date, d'adresse IP et de compte, pages, export CSV (réservé aux administrateurs,
  en POST, borné, noté dans le journal, sans formule de tableur exécutable).
- « À traiter » : ligne « échecs de connexion inhabituels sur 24 h » (nombre de comptes et d'adresses), qui reste
  affichée jusqu'à ce qu'un administrateur la marque comme vue.
- À la connexion : nombre d'échecs sur le compte de l'agent depuis sa dernière connexion.

Chacun de ces tests échoue sur la version 1.4.2 (filtres, export, alerte et message n'existaient pas).
"""

import csv
import datetime as dt
import io
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import Client, override_settings
from django.urls import reverse

from accounts.tests.helpers import FIXED_TIME, AccountsTestCase, clock_at, code_for, messages_of
from administration import todo, views_journal
from administration.tests.admin_helpers import AdminTestCase, login, url
from administration.tests.admin_helpers import messages_of as admin_messages
from core import login_alerts, security, timeutils
from core.models import LoginFailureAlert, SecurityEvent, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role


def event(kind, user=None, ip=None, at=None, **detail):
    return SecurityEvent.objects.create(
        kind=kind, user=user, ip=ip, at=at or timeutils.now(), detail=detail
    )


def csv_rows(response):
    text = b"".join(response.streaming_content if response.streaming else [response.content]).decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text), delimiter=";"))


# ---------------------------------------------------------------------------
# Filtres du journal de sécurité
# ---------------------------------------------------------------------------


class SecurityLogFilterTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        SecurityEvent.objects.all().delete()
        now = timeutils.now()
        self.old = event("login_failed", user=self.agent, ip="198.51.100.7", at=now - dt.timedelta(days=10))
        self.recent = event("login_failed", user=self.agent, ip="203.0.113.9", at=now - dt.timedelta(hours=1))
        self.other = event("login_success", user=self.admin, ip="203.0.113.9", at=now - dt.timedelta(hours=2))
        self.mfa = event("mfa_failed", user=self.admin, ip="192.0.2.1", at=now - dt.timedelta(hours=3))
        # Action de l'administrateur sur le compte de l'agent : « by » = l'administrateur.
        self.by_admin = event("admin_user_updated", user=self.agent, at=now - dt.timedelta(hours=4), by=self.admin.pk)

    def shown(self, **params):
        response = self.client.get(url("security"), params)
        self.assertEqual(response.status_code, 200)
        return {row["event"].pk for row in response.context["rows"]}, response

    def test_filtre_par_adresse_ip(self):
        shown, _ = self.shown(ip="203.0.113.9")
        self.assertEqual(shown, {self.recent.pk, self.other.pk})

    def test_filtre_par_periode(self):
        today = timeutils.local_today()
        shown, _ = self.shown(du=(today - dt.timedelta(days=11)).isoformat(), au=(today - dt.timedelta(days=9)).isoformat())
        self.assertEqual(shown, {self.old.pk})

    def test_filtre_par_compte_concerne_ou_auteur(self):
        shown, _ = self.shown(compte=str(self.admin.pk))
        # Ses propres événements, et l'action qu'il a faite sur le compte de l'agent.
        self.assertEqual(shown, {self.other.pk, self.mfa.pk, self.by_admin.pk})

    def test_filtre_tous_les_echecs_de_connexion(self):
        event("login_failed", user=self.agent, reason="ldap_unavailable", source="ldap")  # panne : hors du filtre
        shown, _ = self.shown(kind="echecs-connexion")
        self.assertEqual(shown, {self.old.pk, self.recent.pk, self.mfa.pk})

    def test_filtres_combines(self):
        shown, _ = self.shown(kind="echecs-connexion", compte=str(self.agent.pk), ip="203.0.113.9")
        self.assertEqual(shown, {self.recent.pk})

    def test_compte_supprime_filtrable(self):
        gone = event("login_failed", ip="192.0.2.50")
        SecurityEvent.objects.filter(pk=gone.pk).update(user_name="Ancien Agent", user_email="ancien@example.invalid")
        response = self.client.get(url("security"))
        choices = dict(response.context["filter_form"].fields["compte"].choices)
        key = next(value for value, label in choices.items() if "Ancien Agent" in label)
        self.assertNotIn("ancien@example.invalid", key)  # l'adresse ne va pas dans l'adresse de la page
        shown, _ = self.shown(compte=key)
        self.assertEqual(shown, {gone.pk})

    def test_adresse_ipv6_ramenee_au_prefixe_du_journal(self):
        # Le journal ne garde que le préfixe /64 d'une adresse IPv6 (core.security._normalize).
        stored = event("login_failed", user=self.agent, ip="2001:db8:1:2::")
        shown, _ = self.shown(ip="2001:db8:1:2:abcd::1234")
        self.assertEqual(shown, {stored.pk})

    def test_compte_supprime_avec_ce_qu_il_a_fait(self):
        target = event("admin_user_updated", user=self.agent, by=999999)
        SecurityEvent.objects.filter(pk=target.pk).update(by_name="Ancien Admin")
        own = event("login_success", ip="192.0.2.51")
        SecurityEvent.objects.filter(pk=own.pk).update(user_name="Ancien Admin", user_email="ancien.admin@example.invalid")
        response = self.client.get(url("security"))
        choices = dict(response.context["filter_form"].fields["compte"].choices)
        key = next(value for value, label in choices.items() if "Ancien Admin" in label)
        shown, _ = self.shown(compte=key)
        self.assertEqual(shown, {own.pk, target.pk})

    def test_date_extreme_refusee_sans_erreur_serveur(self):
        shown, response = self.shown(au="9999-12-31")
        self.assertEqual(shown, set())
        self.assertContains(response, "Choisissez une date entre l&#x27;an 2000")
        self.assertEqual(self.export_status(au="9999-12-31"), 302)

    def export_status(self, **data):
        return self.client.post(url("security_export"), data).status_code

    def test_type_inconnu_ignore_comme_avant(self):
        shown, _ = self.shown(kind="type-disparu", ip="203.0.113.9")
        self.assertEqual(shown, {self.recent.pk, self.other.pk})

    def test_adresse_ip_invalide_message_et_aucune_ligne(self):
        shown, response = self.shown(ip="pas-une-adresse")
        self.assertEqual(shown, set())
        self.assertContains(response, "Saisissez une adresse IP complète")

    def test_periode_a_l_envers_refusee(self):
        shown, response = self.shown(du="2026-12-10", au="2026-12-01")
        self.assertEqual(shown, set())
        self.assertContains(response, "La date de fin doit être après la date de début.")

    def test_pages_au_dela_de_la_taille_d_une_page(self):
        SecurityEvent.objects.bulk_create(
            [SecurityEvent(kind="logout", user=self.agent, ip="192.0.2.9") for _ in range(views_journal.SECURITY_LOG_SIZE)]
        )
        first, response = self.shown()
        self.assertEqual(len(first), views_journal.SECURITY_LOG_SIZE)
        self.assertEqual(response.context["page_obj"].paginator.count, views_journal.SECURITY_LOG_SIZE + 5)
        second, _ = self.shown(page=2)
        self.assertEqual(len(second), 5)
        self.assertFalse(first & second)

    def test_page_refusee_au_gestionnaire(self):
        manager = make_user(Role.MANAGER, contacts="all")
        response = login(Client(), manager).get(url("security"))
        self.assertEqual(response.status_code, 403)


# ---------------------------------------------------------------------------
# Export CSV du journal de sécurité
# ---------------------------------------------------------------------------


class SecurityLogExportTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        SecurityEvent.objects.all().delete()
        self.kept = event("login_failed", user=self.agent, ip="203.0.113.9", reason="bad_password")
        self.dropped = event("login_failed", user=self.agent, ip="198.51.100.7", reason="bad_password")
        # Valeur piégée (saisie d'un visiteur recopiée dans un détail) : ne doit pas devenir une formule.
        self.trap = event("link_invalid", ip="203.0.113.9", purpose="=HYPERLINK(\"http://x.invalid\")")

    def export(self, client=None, **data):
        return (client or self.client).post(url("security_export"), data)

    def test_export_filtre_et_journalise(self):
        response = self.export(ip="203.0.113.9")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response["Cache-Control"], "no-store")
        rows = csv_rows(response)
        self.assertEqual(rows[0], views_journal.SECURITY_EXPORT_HEADER)
        self.assertEqual(len(rows), 3)  # en-tête, l'échec retenu, le lien invalide
        self.assertTrue(all(row[4] == "203.0.113.9" for row in rows[1:]))
        self.assertNotIn("198.51.100.7", response.content.decode("utf-8-sig"))
        logged = SecurityEvent.objects.get(kind="security_log_exported")
        self.assertEqual(logged.user, self.admin)
        self.assertEqual(logged.detail["rows"], 2)
        self.assertEqual(logged.detail["ip"], "203.0.113.9")

    def test_journal_de_l_export_sans_adresse_e_mail(self):
        self.export(compte=str(self.agent.pk))
        logged = SecurityEvent.objects.get(kind="security_log_exported")
        self.assertEqual(logged.detail["account"], self.agent.full_name)
        self.assertNotIn(self.agent.email, str(logged.detail))

    def test_aucune_formule_de_tableur(self):
        rows = csv_rows(self.export())
        for row in rows[1:]:
            for value in row:
                self.assertFalse(value.startswith(("=", "+", "-", "@")), value)
        self.assertTrue(any("HYPERLINK" in value for row in rows for value in row))

    def test_get_refuse(self):
        self.assertEqual(self.client.get(url("security_export")).status_code, 405)
        self.assertFalse(SecurityEvent.objects.filter(kind="security_log_exported").exists())

    def test_reserve_aux_administrateurs(self):
        from administration.tests.test_profils_cinq import make_dpo

        for account in (make_user(Role.MANAGER, contacts="all"), make_dpo(), make_user(Role.READER)):
            with self.subTest(compte=account.full_name):
                response = self.export(client=login(Client(), account))
                self.assertEqual(response.status_code, 403)
        self.assertFalse(SecurityEvent.objects.filter(kind="security_log_exported").exists())

    def test_trop_de_lignes_refuse(self):
        with mock.patch.object(views_journal, "SECURITY_EXPORT_MAX_ROWS", 1):
            response = self.export(ip="203.0.113.9")
        self.assertRedirects(response, url("security") + "?ip=203.0.113.9", fetch_redirect_response=False)
        self.assertTrue(any("période plus courte" in text for text in admin_messages(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="security_log_exported").exists())

    def test_nombre_d_exports_limite(self):
        with mock.patch.object(security, "allow", return_value=False):
            response = self.export()
        self.assertEqual(response.status_code, 302)
        self.assertFalse(SecurityEvent.objects.filter(kind="security_log_exported").exists())

    def test_filtres_invalides(self):
        response = self.export(ip="pas-une-adresse")
        self.assertRedirects(response, url("security"), fetch_redirect_response=False)
        self.assertFalse(SecurityEvent.objects.filter(kind="security_log_exported").exists())

    def test_bouton_d_export_sur_la_page_avec_les_filtres(self):
        response = self.client.get(url("security"), {"ip": "203.0.113.9"})
        self.assertContains(response, f'action="{url("security_export")}"')
        self.assertContains(response, 'name="ip" value="203.0.113.9"')
        self.assertContains(response, "données personnelles")


# ---------------------------------------------------------------------------
# « À traiter » : échecs de connexion inhabituels
# ---------------------------------------------------------------------------


@override_settings(RESCO_LOGIN_ALERT_FAILURES=3)
class LoginAlertTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        SecurityEvent.objects.all().delete()

    def fail(self, user=None, ip="203.0.113.9", kind="login_failed"):
        request = mock.Mock(client_ip=ip)
        security.log_event(kind, request, user=user, reason="bad_password")

    def home_items(self, client=None):
        response = (client or self.client).get(url("home"))
        self.assertEqual(response.status_code, 200)
        return [item for item in response.context["items"] if item.kind == "login_alert"], response

    def test_sous_le_seuil_aucune_alerte(self):
        self.fail(self.agent)
        self.fail(self.agent)
        self.assertIsNone(login_alerts.open_alert())
        self.assertEqual(self.home_items()[0], [])

    def test_seuil_atteint_ligne_avec_comptes_et_adresses(self):
        self.fail(self.agent, ip="203.0.113.9")
        self.fail(self.admin, ip="203.0.113.10")
        self.fail(None, ip="203.0.113.10")  # adresse e-mail inconnue
        self.fail(self.agent, ip="203.0.113.11", kind="mfa_failed")
        items, response = self.home_items()
        self.assertEqual(len(items), 1)
        text = items[0].text
        self.assertIn("4\u00a0échecs", text)
        self.assertIn("2\u00a0comptes", text)
        self.assertIn("3\u00a0adresses IP", text)
        self.assertIn("1\u00a0essai avec une adresse e-mail inconnue", text)
        # Aucun nom ni adresse dans la ligne ; un bouton POST et un lien vers le journal filtré.
        self.assertNotIn(self.agent.email, text)
        self.assertNotIn("203.0.113", text)
        self.assertTrue(items[0].post)
        self.assertIn("kind=echecs-connexion", items[0].link_url)
        self.assertEqual(response.context["todo_count"], sum(item.points for item in response.context["items"]))

    def test_compte_dans_l_onglet(self):
        request = self.client.get(url("home")).wsgi_request
        before = todo.todo_count(request)
        for _ in range(3):
            self.fail(self.agent)
        self.assertEqual(todo.todo_count(request), before + 1)
        LoginFailureAlert.objects.update(seen_at=timeutils.now())
        self.assertEqual(todo.todo_count(request), before)

    def test_reste_affichee_apres_24_heures(self):
        for _ in range(3):
            self.fail(self.agent)
        later = timeutils.now() + dt.timedelta(days=3)
        with mock.patch.object(timeutils, "now", return_value=later):
            items, _ = self.home_items()
        self.assertEqual(len(items), 1)

    def test_marquer_comme_vue(self):
        for _ in range(3):
            self.fail(self.agent)
        alert = login_alerts.open_alert()
        response = self.client.post(url("login_alert_seen", pk=alert.pk), {"next": url("home")})
        self.assertRedirects(response, url("home"), fetch_redirect_response=False)
        alert.refresh_from_db()
        self.assertIsNotNone(alert.seen_at)
        self.assertEqual(self.home_items()[0], [])
        seen = SecurityEvent.objects.get(kind="login_alert_seen")
        self.assertEqual(seen.user, self.admin)
        self.assertEqual(seen.detail["failures"], 3)
        # Les échecs déjà vus ne rouvrent pas d'alerte ; de nouveaux échecs, jusqu'au seuil, en ouvrent une.
        self.fail(self.agent)
        self.fail(self.agent)
        self.assertIsNone(login_alerts.open_alert())
        self.fail(self.agent)
        self.assertIsNotNone(login_alerts.open_alert())

    def test_marquer_comme_vue_reserve_aux_administrateurs_et_en_post(self):
        for _ in range(3):
            self.fail(self.agent)
        alert = login_alerts.open_alert()
        self.assertEqual(self.client.get(url("login_alert_seen", pk=alert.pk)).status_code, 405)
        manager = make_user(Role.MANAGER, contacts="all")
        manager_client = login(Client(), manager)
        self.assertEqual(manager_client.post(url("login_alert_seen", pk=alert.pk)).status_code, 403)
        alert.refresh_from_db()
        self.assertIsNone(alert.seen_at)
        # Le gestionnaire ne voit pas la ligne (le journal de sécurité est réservé aux administrateurs).
        self.assertEqual(self.home_items(manager_client)[0], [])

    def test_une_seule_alerte_ouverte(self):
        for _ in range(6):
            self.fail(self.agent)
        self.assertEqual(LoginFailureAlert.objects.filter(seen_at__isnull=True).count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LoginFailureAlert.objects.create(window_start=timeutils.now())

    def test_pannes_de_l_annuaire_non_comptees(self):
        request = mock.Mock(client_ip="203.0.113.9")
        for reason in ("ldap_unavailable", "ldap_misconfigured", "oidc_unavailable", "oidc_state"):
            security.log_event("login_failed", request, user=self.agent, reason=reason, source="ldap")
        self.assertIsNone(login_alerts.open_alert())
        self.assertEqual(login_alerts.failures().count(), 0)
        self.assertEqual(SecurityEvent.objects.filter(kind="login_failed").count(), 4)  # toujours au journal

    def test_code_faux_d_un_compte_d_annuaire_compte_une_fois(self):
        request = mock.Mock(client_ip="203.0.113.9")
        # Un code faux d'un compte d'annuaire écrit deux événements pour un seul essai : compté une fois.
        security.log_event("mfa_failed", request, user=self.agent, source="ldap", method="totp")
        security.log_event("login_failed", request, user=self.agent, reason="ldap_bad_code", source="ldap")
        self.assertEqual(login_alerts.failures().count(), 1)

    def test_erreur_du_controle_sans_effet_sur_le_journal(self):
        with mock.patch.object(login_alerts, "check", side_effect=RuntimeError("panne")):
            self.fail(self.agent)  # ne lève rien
        self.assertEqual(SecurityEvent.objects.filter(kind="login_failed").count(), 1)

    def test_seuil_zero_desactive(self):
        with override_settings(RESCO_LOGIN_ALERT_FAILURES=0):
            for _ in range(5):
                self.fail(self.agent)
        self.assertFalse(LoginFailureAlert.objects.exists())

    def test_echecs_anciens_non_comptes(self):
        old = timeutils.now() - dt.timedelta(hours=25)
        for _ in range(2):
            event("login_failed", user=self.agent, ip="203.0.113.9", at=old)
        self.fail(self.agent)
        self.assertIsNone(login_alerts.open_alert())

    def test_purge_des_alertes_vues_avec_le_journal(self):
        from notifications import services

        LoginFailureAlert.objects.create(
            window_start=timeutils.now() - dt.timedelta(days=800),
            seen_at=timeutils.now() - dt.timedelta(days=799),
        )
        services.purge_old_data()
        self.assertFalse(LoginFailureAlert.objects.exists())


# ---------------------------------------------------------------------------
# À la connexion : échecs sur le compte depuis la dernière connexion
# ---------------------------------------------------------------------------


class FailuresAtLoginTests(AccountsTestCase):
    def warnings(self, response):
        return [text for text in messages_of(response) if "tentative" in text]

    def logout(self):
        """Affiche la page d'arrivée (les messages en attente sont lus), puis déconnecte l'agent."""
        self.client.get(reverse("staff:home"), follow=True)
        self.client.post(reverse("accounts:logout"))

    def login_response(self, at):
        response = self.post_password()
        self.assertEqual(response.status_code, 302)
        with clock_at(at):
            return self.post_code(code_for(self.user, at))

    def test_echecs_depuis_la_derniere_connexion(self):
        self.full_login(at=FIXED_TIME)
        self.logout()
        # Deux mots de passe faux, et un échec sur un autre compte (non compté).
        self.post_password(password="faux-mot-de-passe")
        self.post_password(password="faux-mot-de-passe")
        other = make_user()
        event("login_failed", user=other)
        response = self.login_response(FIXED_TIME + 120)
        warnings = self.warnings(response)
        self.assertEqual(len(warnings), 1)
        self.assertIn("2\u00a0tentatives de connexion ont échoué", warnings[0])
        self.assertIn("Depuis votre dernière connexion", warnings[0])

    def test_aucun_echec_aucun_message(self):
        self.full_login(at=FIXED_TIME)
        self.logout()
        response = self.login_response(FIXED_TIME + 120)
        self.assertEqual(self.warnings(response), [])

    def test_echecs_avant_la_derniere_connexion_non_comptes(self):
        self.post_password(password="faux-mot-de-passe")
        self.full_login(at=FIXED_TIME)  # premier message : 1 échec
        self.logout()
        response = self.login_response(FIXED_TIME + 120)
        self.assertEqual(self.warnings(response), [])

    def test_pannes_et_codes_de_secours_non_comptes(self):
        self.full_login(at=FIXED_TIME)
        self.logout()
        event("login_failed", user=self.user, reason="ldap_unavailable", source="ldap")
        event("mfa_failed", user=self.user, context="recovery_codes")
        response = self.login_response(FIXED_TIME + 120)
        self.assertEqual(self.warnings(response), [])

    def test_premiere_connexion(self):
        self.post_password(password="faux-mot-de-passe")
        response = self.login_response(FIXED_TIME)
        warnings = self.warnings(response)
        self.assertEqual(len(warnings), 1)
        self.assertIn("Avant cette première connexion, 1\u00a0tentative de connexion a échoué", warnings[0])
