"""Alertes de sécurité et d'exploitation par e-mail (audit EXP-02 et EXP-04).

EXP-04 : un événement de sécurité grave (core/security_alerts.py) met en file un e-mail, sans donnée de famille, pour
les administrateurs actifs et les adresses de RESCO_SECURITY_ALERT_EMAILS, avec un plafond par heure ; /sante compte
les alertes des 15 dernières minutes ; l'alerte ne fait jamais échouer log_event.

EXP-02 : une tâche planifiée en échec lance resco-alerte@.service (OnFailure=), qui envoie directement par le relais
SMTP (manage.py unit_failure_alert), sans la file d'e-mails.
"""

import datetime as dt
import io
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core import mail as django_mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core import security, security_alerts
from core.models import OutboundEmail, Profile, SecurityEvent, StaffUser
from core.services import mail as mail_service
from core.tests.factories import make_user

Role = StaffUser.Role
KIND = security_alerts.MAIL_KIND
REPO = Path(settings.BASE_DIR)
FAMILY_EMAIL = "famille.martin@example.invalid"


def alerts():
    return OutboundEmail.objects.filter(kind=KIND).order_by("pk")


def make_dpo():
    account = make_user(Role.READER, contacts="all")
    account.apply_profile(Profile.objects.get(code="dpo"))
    account.save()
    return account


def request_from(ip):
    request = RequestFactory().post("/", REMOTE_ADDR=ip)
    request.client_ip = ip
    return request


@override_settings(RESCO_SECURITY_ALERT_EMAILS=["rssi@example.invalid"], RESCO_SECURITY_ALERT_MAX_PER_HOUR=20)
class SecurityAlertRulesTests(TestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN)
        self.other_admin = make_user(Role.ADMIN)
        make_user(Role.ADMIN, is_active=False)  # administrateur désactivé : jamais destinataire
        self.reader = make_user(Role.READER)
        self.manager = make_user(Role.MANAGER)

    def recipients_of_alerts(self):
        return sorted(alerts().values_list("to_address", flat=True))

    def test_mfa_reset_previent_les_administrateurs_actifs_et_l_adresse_de_securite(self):
        security.log_event("mfa_reset", request_from("203.0.113.5"), user=self.reader, by=self.admin.pk)
        self.assertEqual(
            self.recipients_of_alerts(), sorted(["rssi@example.invalid", self.admin.email, self.other_admin.email])
        )
        email = alerts().first()
        self.assertEqual(email.status, OutboundEmail.Status.PENDING)  # mis en file, part avec resco-scheduler
        self.assertIn("Double authentification", email.subject)
        self.assertIn(self.reader.full_name, email.body_text)  # compte d'agent concerné
        self.assertIn(self.admin.full_name, email.body_text)  # auteur
        self.assertIn(reverse("administration:security"), email.body_text)
        self.assertNotIn("203.0.113.5", email.body_text)  # détail dans le journal, pas dans l'e-mail
        # Aucune ligne de journal en plus : l'alerte n'appelle jamais log_event (pas de récursion).
        self.assertEqual(SecurityEvent.objects.count(), 1)

    def test_sans_adresse_reglee_administrateurs_actifs_seulement(self):
        with override_settings(RESCO_SECURITY_ALERT_EMAILS=[]):
            security.log_event("export_all", None, format="json", via="export_data")
        self.assertEqual(self.recipients_of_alerts(), sorted([self.admin.email, self.other_admin.email]))

    def test_adresse_reglee_qui_est_aussi_un_administrateur_une_seule_fois(self):
        with override_settings(RESCO_SECURITY_ALERT_EMAILS=[self.admin.email.upper()]):
            security.log_event("admin_created", None, user=self.other_admin, source="createadmin")
        self.assertEqual(alerts().count(), 2)

    def test_evenements_toujours_signales(self):
        for kind in ("preview_started", "export_all", "admin_created", "mfa_reset"):
            with self.subTest(kind=kind):
                before = alerts().count()
                security.log_event(kind, None, user=self.admin)
                self.assertEqual(alerts().count(), before + 3)

    def test_evenements_ordinaires_non_signales(self):
        for kind in ("login_success", "logout", "login_failed", "admin_user_updated", "password_changed"):
            security.log_event(kind, None, user=self.reader)
        self.assertFalse(alerts().exists())

    def test_blocage_d_un_compte_administrateur_seulement(self):
        security.log_event("account_locked", None, user=self.reader, minutes=15, failures=5)
        self.assertFalse(alerts().exists())
        security.log_event("account_locked", None, user=self.admin, minutes=15, failures=5)
        self.assertEqual(alerts().count(), 3)
        self.assertIn("administrateur bloqué", alerts().first().subject)

    def test_invitation_d_un_administrateur_ou_d_un_dpo_seulement(self):
        security.log_event("invitation_sent", None, user=self.manager)
        self.assertFalse(alerts().exists())
        security.log_event("invitation_sent", None, user=make_user(Role.ADMIN))
        self.assertEqual(alerts().count(), 4)  # le nouvel administrateur est lui-même prévenu
        before = alerts().count()
        security.log_event("invitation_sent", None, user=make_dpo())
        self.assertGreater(alerts().count(), before)

    def test_droits_d_administrateur_ou_du_dpo_donnes(self):
        changes = {"perimeter": {"old": [], "new": ["Professeur 1"]}}
        security.log_event("admin_rights_changed", None, user=self.admin, by=self.other_admin.pk, changes=changes)
        self.assertFalse(alerts().exists(), "périmètre d'un administrateur : rien de nouveau")
        changes = {"profile": {"old": "Gestionnaire", "new": "Lecteur"}, "role": {"old": "Gestionnaire", "new": "Lecteur"}}
        security.log_event("admin_rights_changed", None, user=self.reader, by=self.admin.pk, changes=changes)
        self.assertFalse(alerts().exists(), "droits retirés : pas d'alerte")
        changes = {"profile": {"old": "Gestionnaire", "new": "Administrateur"}, "role": {"old": "x", "new": "y"}}
        promoted = make_user(Role.ADMIN)
        security.log_event("admin_rights_changed", None, user=promoted, by=self.admin.pk, changes=changes)
        self.assertTrue(alerts().filter(subject__contains="droits du DPO").exists())
        before = alerts().count()
        dpo = make_dpo()
        security.log_event("admin_rights_changed", None, user=dpo, changes={"profile": {"old": "Lecteur", "new": "DPO"}})
        self.assertGreater(alerts().count(), before)

    def test_changement_d_un_compte_deja_privilegie_pas_d_alerte(self):
        changes = {"contacts_scope": {"old": "Aucune", "new": "Toutes"}}
        security.log_event("admin_rights_changed", None, user=self.admin, changes=changes)
        dpo = make_dpo()
        changes = {"profile": {"old": "DPO", "new": "DPO"}, "role": {"old": "Lecteur", "new": "Lecteur"}}
        security.log_event("admin_rights_changed", None, user=dpo, changes=changes)
        changes = {"profile": {"old": "Administrateur", "new": "DPO"}, "role": {"old": "Administrateur", "new": "Lecteur"}}
        security.log_event("admin_rights_changed", None, user=dpo, changes=changes)
        self.assertFalse(alerts().exists())

    def test_reactivation_d_un_compte_privilegie(self):
        security.log_event("admin_user_reactivated", None, user=self.reader, by=self.admin.pk)
        self.assertFalse(alerts().exists())
        security.log_event("admin_user_reactivated", None, user=make_dpo(), by=self.admin.pk)
        self.assertTrue(alerts().filter(subject__contains="réactivé").exists())

    def test_profil_qui_donne_les_droits_du_dpo(self):
        Profile.objects.filter(code="manager").update(privacy_admin=Profile.Level.WRITE)
        changes = {"Données personnelles": {"old": "Aucun accès", "new": "Modification"}}
        security.log_event("admin_profile_changed", None, user=self.admin, profile="Gestionnaire", accounts=0, changes=changes)
        renamed = {"description": {"old": "a", "new": "b"}}
        security.log_event("admin_profile_changed", None, user=self.admin, profile="Gestionnaire", accounts=2, changes=renamed)
        security.log_event("admin_profile_changed", None, user=self.admin, profile="Lecteur", accounts=2, changes=changes)
        self.assertFalse(alerts().exists())
        security.log_event("admin_profile_changed", None, user=self.admin, profile="Gestionnaire", accounts=2, changes=changes)
        self.assertTrue(alerts().filter(subject__contains="Profil modifié").exists())

    def test_desactivation_de_la_confirmation_par_e_mail(self):
        enabled = {"require_email_confirmation": {"old": False, "new": True}}
        security.log_event("admin_settings_updated", None, user=self.admin, changes=enabled)
        other = {"service_name": {"old": "a", "new": "b"}}
        security.log_event("admin_settings_updated", None, user=self.admin, changes=other)
        self.assertFalse(alerts().exists())
        disabled = {"require_email_confirmation": {"old": True, "new": False}}
        security.log_event("admin_settings_updated", None, user=self.admin, changes=disabled)
        self.assertEqual(alerts().count(), 3)
        self.assertIn("Confirmation des réservations", alerts().first().subject)

    def test_aucune_donnee_de_famille_dans_l_alerte(self):
        security.log_event("export_all", None, user=self.admin, booking=12, email=FAMILY_EMAIL)
        for email in alerts():
            self.assertNotIn(FAMILY_EMAIL, email.body_text + email.subject)
            self.assertNotIn("famille.martin", email.body_text)


@override_settings(RESCO_SECURITY_ALERT_EMAILS=["rssi@example.invalid"], RESCO_SECURITY_ALERT_MAX_PER_HOUR=20)
class BurstTests(TestCase):
    """Rafale d'échecs de connexion sur plusieurs comptes (pulvérisation d'un mot de passe courant)."""

    def setUp(self):
        self.admin = make_user(Role.ADMIN)
        self.accounts = [make_user(Role.READER) for _ in range(3)]

    def echec(self, user=None, ip="198.51.100.1", email_fp="fp", **detail):
        # Surtout pas « fail » : ce nom remplacerait TestCase.fail, et plus aucune assertion de la classe n'échouerait.
        detail.setdefault("reason", "bad_password")
        security.log_event("login_failed", request_from(ip), user=user, email_fp=email_fp, **detail)

    def test_dix_echecs_sur_trois_comptes_une_seule_alerte(self):
        for index in range(9):
            self.echec(self.accounts[index % 3], ip=f"198.51.100.{index}")
        self.assertFalse(alerts().exists())
        self.echec(self.accounts[0], ip="198.51.100.9")
        self.assertEqual(alerts().count(), 2)  # administrateur et adresse de sécurité
        email = alerts().first()
        self.assertIn("Rafale", email.subject)
        self.assertIn("10 échecs sur 3 comptes, depuis 10 adresse(s) IP", email.body_text)
        for _ in range(10):  # la rafale continue : pas une alerte par échec
            self.echec(self.accounts[1])
        self.assertEqual(alerts().count(), 2)

    def test_adresses_inconnues_comptent_par_empreinte(self):
        for index in range(10):
            self.echec(None, email_fp=f"empreinte-{index % 4}")
        self.assertEqual(alerts().count(), 2)
        self.assertNotIn("empreinte", alerts().first().body_text)

    def test_dix_echecs_sur_un_seul_compte_pas_de_rafale(self):
        for _ in range(12):
            self.echec(self.accounts[0])
        self.assertFalse(alerts().exists())

    def test_echecs_anciens_non_comptes(self):
        for index in range(9):
            self.echec(self.accounts[index % 3])
        SecurityEvent.objects.update(at=timezone.now() - dt.timedelta(minutes=11))
        self.echec(self.accounts[0])
        self.assertFalse(alerts().exists())

    def test_rafale_par_la_vraie_page_de_connexion(self):
        """Mot de passe courant essayé sur trois comptes depuis plusieurs adresses : les limites par compte et par
        adresse ne disent rien, l'alerte part."""
        for index in range(10):
            account = self.accounts[index % 3]
            self.client.post(
                reverse("accounts:login"),
                {"email": account.email, "password": "Printemps2026!"},
                REMOTE_ADDR=f"192.0.2.{index + 1}",
            )
        self.assertEqual(SecurityEvent.objects.filter(kind="login_failed").count(), 10)
        self.assertEqual(alerts().count(), 2)
        for email in alerts():
            self.assertNotIn("Compte d'agent concerné", email.body_text)  # des nombres, jamais le dernier compte
            for account in self.accounts:
                self.assertNotIn(account.email, email.body_text)
                self.assertNotIn(account.full_name, email.body_text)

    def test_les_assertions_de_la_classe_echouent_vraiment(self):
        with self.assertRaises(AssertionError):
            self.assertNotIn("a", "abc")

    def test_panne_de_l_annuaire_n_est_pas_une_rafale(self):
        for index in range(12):
            self.echec(self.accounts[index % 3], reason="ldap_unavailable", source="ldap")
        for index in range(12):
            self.echec(self.accounts[index % 3], reason="ldap_service_rejected", source="ldap")
        for index in range(12):
            self.echec(self.accounts[index % 3], reason="oidc_state", source="oidc")
        self.assertFalse(alerts().exists())
        for index in range(10):  # mots de passe de l'annuaire refusés : une vraie rafale
            self.echec(self.accounts[index % 3], reason="ldap_bad_password", source="ldap")
        self.assertEqual(alerts().count(), 2)


@override_settings(RESCO_SECURITY_ALERT_EMAILS=[])
class CapAndSafetyTests(TestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN)

    def test_plafond_par_heure_puis_compteur_de_sante(self):
        with override_settings(RESCO_SECURITY_ALERT_MAX_PER_HOUR=2):
            for _ in range(4):
                security.log_event("preview_started", None, user=self.admin)
        self.assertEqual(alerts().count(), 2)
        self.assertIn("Plafond atteint : 2 alertes de sécurité d'actions d'agents dans l'heure", alerts().last().body_text)
        self.assertNotIn("Plafond atteint", alerts().first().body_text)
        data = self.client.get(reverse("health")).json()
        self.assertEqual(data["checks"]["security_alerts_15min"], 4)  # plafonnées comprises
        self.assertEqual(data["status"], "ok")  # information : ne change pas l'état du site

    def test_un_attaquant_non_connecte_n_epuise_pas_le_plafond_des_actions_d_agents(self):
        admins = [self.admin, *(make_user(Role.ADMIN) for _ in range(3))]
        with override_settings(RESCO_SECURITY_ALERT_MAX_PER_HOUR=3):
            for account in admins:  # blocages provoqués de l'extérieur
                security.log_event("account_locked", None, user=account, minutes=1, failures=5)
            external = alerts().count()
            security.log_event("admin_rights_changed", None, user=make_user(Role.ADMIN), changes={"role": {"old": "Lecteur", "new": "Administrateur"}})
        self.assertEqual(external, 3 * len(admins))  # plafond de 3 alertes, chacune à tous les administrateurs
        self.assertTrue(alerts().filter(subject__contains="Rôle administrateur").exists())

    def test_meme_compte_bloque_signale_une_fois_par_heure(self):
        for _ in range(4):
            security.log_event("account_locked", None, user=self.admin, minutes=1, failures=5)
        self.assertEqual(alerts().count(), 1)

    def test_alerte_en_panne_comptee_dans_sante(self):
        with (
            mock.patch("core.services.mail.enqueue", side_effect=RuntimeError("gabarit cassé")),
            self.assertLogs("resco.security", "ERROR") as logs,
        ):
            security.log_event("export_all", None, user=self.admin)
        self.assertTrue(any("security_alert_error export_all" in line for line in logs.output))
        self.assertEqual(security_alerts.recent_count(15), 1)

    def test_evenements_non_surveilles_sans_point_de_sauvegarde(self):
        with mock.patch.object(transaction, "atomic", wraps=transaction.atomic) as atomic:
            security.log_event("public_booking_created", None, booking=1)
        atomic.assert_not_called()

    def test_l_administration_ne_peut_pas_annuler_une_alerte(self):
        """Un compte d'administrateur détourné ne doit pas faire taire l'alerte qui le concerne."""
        security.log_event("export_all", None, user=self.admin)
        email = alerts().get()
        self.assertEqual(security_alerts.MAIL_KIND, mail_service.SECURITY_ALERT_KIND)
        self.client.force_login(self.admin)
        session = self.client.session
        session["mfa_verified"] = True
        session.save()
        cancel_url = reverse("administration:mail_cancel", kwargs={"pk": email.pk})
        for page in (reverse("administration:mail_detail", kwargs={"pk": email.pk}), reverse("administration:mail") + "?state=tous"):
            html = self.client.get(page).content.decode()
            self.assertEqual(self.client.get(page).status_code, 200)
            self.assertNotIn(cancel_url, html)  # aucun bouton « Annuler l'envoi »
        response = self.client.post(cancel_url)
        self.assertEqual(response.status_code, 302)
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.PENDING)
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_mail_cancelled").exists())
        # Les avis d'un changement d'adresse d'agent non plus (DRO-02).
        for kind in ("staff_email_changed", "staff_admin_email_change_alert"):
            notice = OutboundEmail.objects.create(kind=kind, to_address="x@example.org", subject="s", body_text="b", dedupe_key=kind)
            self.client.post(reverse("administration:mail_cancel", kwargs={"pk": notice.pk}))
            notice.refresh_from_db()
            self.assertEqual(notice.status, OutboundEmail.Status.PENDING, kind)
        # Témoin : un autre message en attente s'annule toujours.
        other = OutboundEmail.objects.create(kind="family_reminder", to_address=FAMILY_EMAIL, subject="s", body_text="b", dedupe_key="t")
        self.client.post(reverse("administration:mail_cancel", kwargs={"pk": other.pk}))
        other.refresh_from_db()
        self.assertEqual(other.status, OutboundEmail.Status.CANCELLED)
        other_url = reverse("administration:mail_cancel", kwargs={"pk": other.pk})
        other.status = OutboundEmail.Status.PENDING
        other.save()
        self.assertIn(other_url, self.client.get(reverse("administration:mail") + "?state=tous").content.decode())

    def test_compteur_de_sante_a_zero_et_fenetre_de_15_minutes(self):
        self.assertEqual(self.client.get(reverse("health")).json()["checks"]["security_alerts_15min"], 0)
        security.log_event("export_all", None, user=self.admin)
        self.assertEqual(security_alerts.recent_count(15), 1)
        self.assertEqual(security_alerts.recent_count(15, now=timezone.now() + dt.timedelta(minutes=16)), 0)

    def test_compteurs_non_detournes_par_un_apercu(self):
        token = security.PREVIEW.set({"real_user": self.admin, "target": make_user(), "label": "Lecteur"})
        try:
            security.log_event("export_all", None, user=self.admin)
        finally:
            security.PREVIEW.reset(token)
        self.assertEqual(security_alerts.recent_count(15), 1)

    def test_une_panne_de_l_alerte_ne_fait_pas_echouer_log_event(self):
        with (
            mock.patch("core.services.mail.enqueue", side_effect=RuntimeError("gabarit cassé")),
            self.assertLogs("resco.security", "ERROR") as logs,
            transaction.atomic(),
        ):
            security.log_event("mfa_reset", None, user=self.admin)
            # La transaction de l'action reste utilisable (point de sauvegarde annulé seul).
            self.assertEqual(SecurityEvent.objects.filter(kind="mfa_reset").count(), 1)
        self.assertTrue(any("security_alert_error" in line for line in logs.output))
        self.assertEqual(SecurityEvent.objects.filter(kind="mfa_reset").count(), 1)
        self.assertFalse(alerts().exists())

    def test_erreur_de_base_dans_l_alerte_annulee_seule(self):
        with mock.patch.object(security_alerts, "recipients", side_effect=lambda: list(StaffUser.objects.raw("SELECT x"))):
            with self.assertLogs("resco.security", "ERROR"), transaction.atomic():
                security.log_event("export_all", None, user=self.admin)
                security.log_event("logout", None, user=self.admin)  # la transaction n'est pas cassée
        self.assertEqual(SecurityEvent.objects.count(), 2)

    def test_pas_de_recursion(self):
        with mock.patch.object(security_alerts, "_raise_alert", side_effect=lambda *a: security_alerts.consider(a[0])) as inner:
            security.log_event("export_all", None, user=self.admin)
        self.assertEqual(inner.call_count, 1)

    def test_ligne_du_journal_systeme(self):
        with self.assertLogs("resco.security", "WARNING") as logs:
            security.log_event("export_all", None, user=self.admin)
        self.assertTrue(any(re.search(r"security_alert export_all event=\d+ envoi=file", line) for line in logs.output))

    def test_l_alerte_part_avec_la_file_d_e_mails(self):
        from notifications.services import send_pending_emails

        security.log_event("export_all", None, user=self.admin)
        send_pending_emails()
        self.assertEqual(alerts().get().status, OutboundEmail.Status.SENT)
        self.assertEqual(len(django_mail.outbox), 1)
        self.assertEqual(django_mail.outbox[0].to, [self.admin.email])
        self.assertIn("Export complet", django_mail.outbox[0].subject)

    def test_reinitialisation_reelle_de_la_double_authentification(self):
        from accounts import services as account_services

        agent = make_user(Role.READER)
        account_services.reset_mfa(agent, by=self.admin)
        self.assertTrue(alerts().filter(to_address=self.admin.email, subject__contains="Double authentification").exists())


# ---------------------------------------------------------------------------------------------------------------------
# EXP-02 : alerte d'exploitation, directement par le relais SMTP
# ---------------------------------------------------------------------------------------------------------------------


@override_settings(RESCO_OPS_ALERT_EMAILS=["exploitation@example.invalid"])
class UnitFailureAlertTests(TestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN)
        make_user(Role.READER)

    def run_command(self, *args):
        out = io.StringIO()
        call_command("unit_failure_alert", *args, stdout=out)
        return out.getvalue()

    def test_envoi_direct_sans_la_file(self):
        self.run_command("resco-scheduler.service")
        self.assertEqual(len(django_mail.outbox), 2)  # un message par destinataire : ils ne se voient pas
        self.assertEqual([m.to for m in django_mail.outbox], [["exploitation@example.invalid"], [self.admin.email]])
        message = django_mail.outbox[0]
        self.assertIn("resco-scheduler.service", message.subject)
        self.assertIn("journalctl -u resco-scheduler.service", message.body)
        self.assertIn("ne plus partir", message.body)
        self.assertEqual(message.extra_headers.get("Auto-Submitted"), "auto-generated")
        self.assertFalse(OutboundEmail.objects.exists())  # la file n'est pas utilisée

    def test_messages_propres_a_chaque_tache(self):
        for unit, words in (
            ("resco-backup.service", "sauvegarde"),
            ("resco-purge.service", "purge"),
            ("resco.service", "inaccessible"),
        ):
            with self.subTest(unit=unit):
                self.run_command(unit)
                self.assertIn(words, django_mail.outbox[-1].body)

    def test_nom_d_unite_refuse(self):
        for bad in ("", "sshd.service", "resco.service\nBcc: x@example.invalid", "../resco.service"):
            with self.subTest(bad=bad), self.assertRaises(CommandError):
                self.run_command(bad)
        self.assertEqual(django_mail.outbox, [])

    def test_sans_destinataire_echec_visible(self):
        StaffUser.objects.update(is_active=False)
        with override_settings(RESCO_OPS_ALERT_EMAILS=[]), self.assertRaisesMessage(CommandError, "NON envoyée"):
            self.run_command("resco-backup.service")

    def test_base_injoignable_adresses_reglees_seulement(self):
        with mock.patch("core.models.StaffUser.objects.filter", side_effect=RuntimeError("base arrêtée")):
            self.run_command("resco-backup.service")
        self.assertEqual(django_mail.outbox[0].to, ["exploitation@example.invalid"])
        self.assertIn("base de données n'a pas répondu", django_mail.outbox[0].body)

    def test_une_adresse_refusee_n_empeche_pas_les_autres(self):
        real_send = django_mail.EmailMessage.send

        def send(message, *args, **kwargs):
            if message.to == ["exploitation@example.invalid"]:
                raise OSError("adresse refusée")
            return real_send(message, *args, **kwargs)

        err = io.StringIO()
        with mock.patch("django.core.mail.EmailMessage.send", send):
            call_command("unit_failure_alert", "resco-backup.service", stdout=io.StringIO(), stderr=err)
        self.assertEqual([m.to for m in django_mail.outbox], [[self.admin.email]])
        self.assertIn("refusé", err.getvalue())

    def test_relais_en_panne_echec_visible(self):
        with (
            mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("refus")),
            self.assertRaisesMessage(CommandError, "relais SMTP"),
        ):
            self.run_command("resco-backup.service")

    def test_essai(self):
        self.run_command("--essai")
        self.assertIn("Essai", django_mail.outbox[0].subject)
        self.assertIn("Aucune panne", django_mail.outbox[0].body)


class UnitFilesTests(TestCase):
    UNITS = REPO / "deploy" / "systemd"

    def test_onfailure_sur_les_taches_et_le_site(self):
        for unit in ("resco-backup", "resco-scheduler", "resco-purge", "resco", "resco-ldap-check"):
            with self.subTest(unit=unit):
                text = (self.UNITS / f"{unit}.service").read_text(encoding="utf-8")
                unit_section = text.split("[Service]")[0]
                self.assertIn("\nOnFailure=resco-alerte@%n.service\n", unit_section)

    def test_gabarit_d_alerte(self):
        text = (self.UNITS / "resco-alerte@.service").read_text(encoding="utf-8")
        exec_start = [line for line in text.splitlines() if line.startswith("ExecStart=")]
        self.assertEqual(
            exec_start, ["ExecStart=/opt/resco/current/venv/bin/python manage.py unit_failure_alert --skip-checks %i"]
        )
        self.assertIn("\nStartLimitIntervalSec=55min\nStartLimitBurst=1\n", text)  # un message par heure environ
        self.assertIn("\nEnvironment=PGCONNECT_TIMEOUT=5\n", text)  # base bloquée : l'alerte part quand même
        self.assertNotIn("IPAddressDeny", text)  # doit joindre le relais SMTP
        self.assertNotRegex(text, r"(?m)^OnFailure=")  # pas d'alerte sur l'alerte
        self.assertIn("User=resco", text)

    def test_installe_par_release_sh(self):
        text = (REPO / "scripts" / "lib" / "release.sh").read_text(encoding="utf-8")
        units = re.search(r"RESCO_UNITS=\(([^)]*)\)", text).group(1).split()
        self.assertIn("resco-alerte@.service", units)
        self.assertIn("RESCO_OPTIONAL_UNITS=(resco-alerte@.service)", text)

    def test_reglages_dans_le_modele_resco_env(self):
        lines = (REPO / "deploy" / "env" / "resco.env.example").read_text(encoding="utf-8").splitlines()
        self.assertIn("RESCO_OPS_ALERT_EMAILS=", lines)
        self.assertIn("RESCO_SECURITY_ALERT_EMAILS=", lines)
