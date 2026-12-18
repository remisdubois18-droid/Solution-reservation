"""Suppression définitive d'un compte désactivé (administration, « Supprimer définitivement ce compte »).

Décision du propriétaire (version 0.4.1) : un compte désactivé est gardé sans limite de durée, mais l'administrateur
peut le supprimer. Ce qui part (compte, mot de passe, double authentification, sessions, rapports, droits) et ce qui
reste (rendez-vous, professeur associé, historique et journaux, où le nom de l'agent reste affiché « Prénom Nom
(compte supprimé) »). Aucune page ne doit casser après une suppression, et les actions de l'agent ne passent jamais
pour celles d'une famille ou du système.
"""

import datetime as dt
import json

from django.contrib.sessions.models import Session
from django.test import Client
from django.urls import reverse
from django.utils.html import escape

from accounts import recent_proof, totp
from accounts import services as account_services
from accounts.tests.helpers import clock_at, code_for
from administration.tests.admin_helpers import AdminTestCase, inspect, login, make_mail, messages_of, url
from administration.tests.test_admin_users import account_data
from core import timeutils
from core.models import (
    AvailabilityException,
    BlockedEmail,
    Booking,
    BookingEvent,
    BulkCancellation,
    DataAccessLog,
    OutboundEmail,
    PrivacyRequest,
    SavedReport,
    SecurityEvent,
    StaffRecoveryCode,
    StaffSession,
    StaffUser,
    Teacher,
)
from core.services.booking import Actor, cancel_booking
from core.tests.factories import make_booking, make_user, next_weekday

Role = StaffUser.Role
NAME = "Agent à gérer"
LABEL = f"{NAME} (compte supprimé)"


class DeletionTestCase(AdminTestCase):
    """L'administrateur connecté à l'instant (preuve récente) ; self.agent désactivé, prêt à être supprimé."""

    def setUp(self):
        super().setUp()
        self.email = self.agent.email
        self.agent.is_active = False
        self.agent.save(update_fields=["is_active"])

    def delete(self, account=None, **data):
        return self.client.post(url("user_delete", pk=(account or self.agent).pk), data)

    def exists(self, account=None):
        return StaffUser.objects.filter(pk=(account or self.agent).pk).exists()


# ---------------------------------------------------------------------------
# Fiche du compte et page de confirmation
# ---------------------------------------------------------------------------


class AccountPageTests(DeletionTestCase):
    def test_un_compte_desactive_propose_la_suppression(self):
        response = self.client.get(url("user_edit", pk=self.agent.pk))
        self.assertContains(response, "Supprimer définitivement ce compte")
        self.assertContains(response, f'href="{url("user_delete", pk=self.agent.pk)}"')

    def test_un_compte_actif_dit_de_le_desactiver_d_abord(self):
        other = make_user(Role.READER)
        response = self.client.get(url("user_edit", pk=other.pk))
        self.assertNotContains(response, url("user_delete", pk=other.pk))
        self.assertContains(response, "Pour supprimer définitivement ce compte, désactivez-le d'abord")

    def test_son_propre_compte_jamais(self):
        response = self.client.get(url("user_edit", pk=self.admin.pk))
        self.assertNotContains(response, url("user_delete", pk=self.admin.pk))
        self.assertContains(response, "ni le supprimer")

    def test_la_confirmation_dit_ce_qui_part_et_ce_qui_reste(self):
        SavedReport.objects.create(name="Mon rapport", owner=self.agent, config={})
        SavedReport.objects.create(name="Rapport partagé", owner=self.agent, shared=True, config={})
        StaffRecoveryCode.objects.create(user=self.agent, code_hash="a" * 64, key_id="k1")
        response = self.client.get(url("user_delete", pk=self.agent.pk))
        self.assertContains(response, "Ce qui sera supprimé")
        self.assertContains(response, "Ce qui sera gardé")
        self.assertContains(response, "Ses 2 rapports enregistrés.")
        self.assertContains(response, escape("Le rapport partagé n'est déjà plus proposé aux autres agents"))
        self.assertContains(response, "Sa double authentification et son code de secours.")
        self.assertContains(response, "Ses sessions et ses appareils reconnus")
        self.assertContains(response, "Tous les rendez-vous, et leur historique.")
        self.assertContains(response, f"« {LABEL} »")
        self.assertContains(response, "ne peut pas être annulée")
        self.assertContains(response, "Conserver le compte")
        self.assertContains(response, f'href="{url("user_edit", pk=self.agent.pk)}"')
        page = inspect(response)
        self.assertEqual(page.forms[-1], {"method": "post", "csrf": True})
        # Rien n'est supprimé en GET.
        self.assertTrue(self.exists())
        self.assertEqual(SavedReport.objects.filter(owner=self.agent).count(), 2)

    def test_professeur_associe_garde(self):
        self.agent.teacher = self.teacher
        self.agent.save(update_fields=["teacher"])
        response = self.client.get(url("user_delete", pk=self.agent.pk))
        self.assertContains(response, "Le professeur associé, Alice Martin, qui reste dans la liste des professeurs")

    def test_compte_actif_page_d_explication_sans_formulaire(self):
        other = make_user(Role.READER)
        response = self.client.get(url("user_delete", pk=other.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape("désactivez-le d'abord"))
        self.assertNotContains(response, "Supprimer définitivement</button>")
        self.assertNotContains(response, f'action="{url("user_delete", pk=other.pk)}"')
        self.assertNotContains(response, recent_proof.CODE_FIELD)

    def test_qualite_de_la_page(self):
        page = inspect(self.client.get(url("user_delete", pk=self.agent.pk)))
        self.assertEqual(page.h1, 1)
        self.assertEqual(page.inline_scripts, 0)
        self.assertEqual(page.event_attributes, [])
        self.assertFalse({i for i in page.ids if page.ids.count(i) > 1})


# ---------------------------------------------------------------------------
# Suppression : refus, droits, double authentification récente
# ---------------------------------------------------------------------------


class RefusalTests(DeletionTestCase):
    def test_un_compte_actif_n_est_jamais_supprime(self):
        other = make_user(Role.READER)
        response = self.delete(other)
        self.assertRedirects(response, url("user_edit", pk=other.pk), fetch_redirect_response=False)
        self.assertTrue(self.exists(other))
        self.assertIn(account_services.DELETE_ACTIVE_ACCOUNT, messages_of(response))

    def test_son_propre_compte_jamais(self):
        self.delete(self.admin)
        self.assertTrue(self.exists(self.admin))
        with self.assertRaisesMessage(ValueError, account_services.DELETE_OWN_ACCOUNT):
            # Même désactivé (cas impossible par l'interface : on ne peut pas se désactiver soi-même).
            StaffUser.objects.filter(pk=self.admin.pk).update(is_active=False)
            account_services.delete_account(self.admin, by=self.admin)

    def test_reserve_aux_administrateurs(self):
        # Version 1.4.0 : le gestionnaire supprime un compte qu'il gère (test_profils_cinq.py).
        for role in (Role.READER, Role.PROFESSOR):
            client = login(Client(), make_user(role, teacher=self.teacher, contacts="all"))
            with self.subTest(role=role):
                self.assertEqual(client.get(url("user_delete", pk=self.agent.pk)).status_code, 403)
                self.assertEqual(client.post(url("user_delete", pk=self.agent.pk)).status_code, 403)
        self.assertTrue(self.exists())

    def test_jeton_csrf_exige(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        self.assertEqual(client.post(url("user_delete", pk=self.agent.pk)).status_code, 403)
        self.assertTrue(self.exists())

    def test_compte_deja_supprime(self):
        self.delete()
        self.assertEqual(self.client.get(url("user_delete", pk=self.agent.pk)).status_code, 404)
        self.assertEqual(self.delete().status_code, 404)

    def test_un_administrateur_desactive_se_supprime_sans_toucher_aux_autres(self):
        old_admin = make_user(Role.ADMIN, is_active=False)
        response = self.delete(old_admin)
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertFalse(self.exists(old_admin))
        self.assertTrue(StaffUser.objects.filter(role=Role.ADMIN, is_active=True).exists())

    def test_le_dernier_administrateur_actif_ne_peut_pas_etre_supprime(self):
        # Il est actif : il faudrait d'abord le désactiver, ce que la règle du dernier administrateur interdit.
        self.assertEqual(StaffUser.objects.filter(role=Role.ADMIN, is_active=True).count(), 1)
        self.client.post(url("user_deactivate", pk=self.admin.pk))
        self.delete(self.admin)
        self.assertTrue(StaffUser.objects.get(pk=self.admin.pk).is_active)


class RecentProofTests(DeletionTestCase):
    """Comme la réinitialisation de la double authentification : code demandé après 5 minutes."""

    def setUp(self):
        super().setUp()
        self.admin.totp_secret = totp.generate_secret()
        self.admin.totp_confirmed_at = timeutils.now()
        self.admin.save(update_fields=["totp_secret", "totp_confirmed_at"])
        session = self.client.session
        session["staff_login_at"] = int((timeutils.now() - dt.timedelta(minutes=10)).timestamp())
        session.save()

    def test_le_code_est_demande(self):
        self.assertContains(self.client.get(url("user_delete", pk=self.agent.pk)), recent_proof.CODE_FIELD)
        response = self.delete()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.exists())

    def test_code_faux_refuse(self):
        response = self.delete(**{recent_proof.CODE_FIELD: "000000"})
        self.assertContains(response, "Code incorrect")
        self.assertTrue(self.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="privacy_mfa_failed", detail__context="delete_account"))

    def test_avec_le_code_le_compte_est_supprime(self):
        with clock_at():
            response = self.delete(**{recent_proof.CODE_FIELD: code_for(self.admin)})
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertFalse(self.exists())


# ---------------------------------------------------------------------------
# Ce qui part, ce qui reste
# ---------------------------------------------------------------------------


class DeletionEffectsTests(DeletionTestCase):
    def test_le_compte_et_ce_qui_lui_appartient_partent(self):
        report = SavedReport.objects.create(name="Mon rapport", owner=self.agent, config={})
        code = StaffRecoveryCode.objects.create(user=self.agent, code_hash="b" * 64, key_id="k1")
        self.agent.perimeter.set([self.teacher])
        response = self.delete()
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertFalse(self.exists())
        self.assertFalse(SavedReport.objects.filter(pk=report.pk).exists())
        self.assertFalse(StaffRecoveryCode.objects.filter(pk=code.pk).exists())
        self.assertTrue(Teacher.objects.filter(pk=self.teacher.pk).exists())
        text = " ".join(messages_of(response))
        self.assertIn(f"Le compte d'{NAME} est supprimé", text)
        self.assertIn(f"L'adresse {self.email} peut servir à créer un nouveau compte", text)

    def test_evenement_compte_supprime_avec_le_role_et_l_auteur(self):
        SavedReport.objects.create(name="Mon rapport", owner=self.agent, config={})
        self.delete()
        event = SecurityEvent.objects.get(kind="admin_account_deleted")
        self.assertIsNone(event.user)
        self.assertEqual(event.user_name, NAME)
        self.assertEqual(event.user_email, self.email)
        self.assertEqual(event.detail["by"], self.admin.pk)
        self.assertEqual(event.detail["role"], "Lecteur")
        self.assertEqual(event.detail["saved_reports"], 1)
        html = self.client.get(url("security")).content.decode()
        self.assertIn(">Compte supprimé<", html)
        self.assertIn(LABEL, html)
        self.assertIn(self.email, html)
        self.assertIn("Rôle : Lecteur", html)
        self.assertIn(f"Par : {self.admin.full_name}", html)
        self.assertIn("Rapports enregistrés supprimés : 1", html)

    def test_aucune_session_ne_survit(self):
        other = Client()
        other.force_login(self.agent)  # session restée en base malgré la désactivation (cas extrême)
        key = other.session.session_key
        self.assertTrue(Session.objects.filter(session_key=key).exists())
        StaffSession.objects.create(user=self.agent, session_key=key)
        self.delete()
        self.assertFalse(Session.objects.filter(session_key=key).exists())
        self.assertFalse(StaffSession.objects.filter(session_key=key).exists())
        self.assertEqual(other.get(reverse("staff:home")).status_code, 302)

    def test_les_liens_envoyes_ne_menent_plus_a_rien(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(is_active=True)
        self.agent.refresh_from_db()
        link = account_services._link("password_reset_confirm", self.agent)
        StaffUser.objects.filter(pk=self.agent.pk).update(is_active=False)
        self.delete()
        # Un nouveau compte avec la même adresse : l'ancien lien ne le désigne pas.
        self.client.post(url("user_create"), account_data(email=self.email, full_name="Nouvelle personne"))
        self.assertTrue(StaffUser.objects.filter(email=self.email).exists())
        response = Client().get(link.removeprefix("http://testserver"), follow=True)
        self.assertContains(response, "Ce lien n'est plus valable")

    def test_les_e_mails_de_compte_pas_encore_partis_sont_annules(self):
        pending = make_mail(kind="staff_invitation", to=self.email)
        sent = make_mail(kind="staff_invitation", to=self.email, status=OutboundEmail.Status.SENT)
        family = make_mail(kind="family_confirmation", to=self.email)
        self.assertContains(
            self.client.get(url("user_delete", pk=self.agent.pk)),
            escape("L'e-mail pas encore parti vers son adresse sera annulé."),
        )
        self.delete()
        pending.refresh_from_db()
        sent.refresh_from_db()
        family.refresh_from_db()
        self.assertEqual(pending.status, OutboundEmail.Status.CANCELLED)
        self.assertEqual(sent.status, OutboundEmail.Status.SENT)
        self.assertEqual(family.status, OutboundEmail.Status.PENDING)

    def test_l_adresse_peut_servir_a_un_nouveau_compte(self):
        self.delete()
        response = self.client.post(url("user_create"), account_data(email=self.email, full_name="Même adresse"))
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        account = StaffUser.objects.get(email=self.email)
        self.assertNotEqual(account.pk, self.agent.pk)
        self.assertTrue(account.is_active)

    def test_l_identifiant_de_l_annuaire_peut_resservir(self):
        ldap_account = make_user(Role.READER, is_active=False)
        ldap_account.auth_source = StaffUser.AuthSource.LDAP
        ldap_account.external_id = "entryUUID:11111111-2222-3333-4444-555555555555"
        ldap_account.set_unusable_password()
        ldap_account.save()
        self.delete(ldap_account)
        again = make_user(Role.READER)
        again.auth_source = StaffUser.AuthSource.LDAP
        again.external_id = ldap_account.external_id
        again.set_unusable_password()
        again.save()  # la contrainte d'unicité ne refuse plus cet identifiant
        self.assertTrue(StaffUser.objects.filter(external_id=ldap_account.external_id).exists())

    def test_le_compte_ne_revient_pas_par_la_fiche(self):
        self.delete()
        data = account_data(email=self.email, full_name="Revenant", role="reader")
        self.assertEqual(self.client.post(url("user_edit", pk=self.agent.pk), data).status_code, 404)
        self.assertEqual(self.client.post(url("user_reactivate", pk=self.agent.pk)).status_code, 404)
        self.assertFalse(self.exists())

    def test_desactiver_et_reactiver_fonctionnent_comme_avant(self):
        other = make_user(Role.READER)
        self.client.post(url("user_deactivate", pk=other.pk))
        self.assertFalse(StaffUser.objects.get(pk=other.pk).is_active)
        response = self.client.post(url("user_reactivate", pk=other.pk))
        self.assertRedirects(response, url("user_edit", pk=other.pk), fetch_redirect_response=False)
        self.assertTrue(StaffUser.objects.get(pk=other.pk).is_active)
        self.assertIn("Ce compte est déjà actif.", messages_of(self.client.post(url("user_reactivate", pk=other.pk))))


class TeacherNotificationTests(DeletionTestCase):
    """Un professeur parti (compte Professeur désactivé) ne reçoit aucun e-mail ; la suppression de ce compte ne
    doit pas rouvrir l'envoi vers son adresse (un professeur sans compte Professeur est prévenu)."""

    def setUp(self):
        super().setUp()
        self.teacher.notification_email = "alice.martin@example.invalid"
        self.teacher.save(update_fields=["notification_email"])
        self.agent.role = Role.PROFESSOR
        self.agent.teacher = self.teacher
        self.agent.save(update_fields=["role", "teacher"])

    def test_adresse_retiree_quand_le_dernier_compte_professeur_part(self):
        page = self.client.get(url("user_delete", pk=self.agent.pk))
        self.assertContains(page, "alice.martin@example.invalid), retirée de sa fiche")
        response = self.delete()
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.notification_email, "")
        self.assertIn("L'adresse de notification d'Alice Martin est retirée de sa fiche.", " ".join(messages_of(response)))
        event = SecurityEvent.objects.get(kind="admin_account_deleted")
        self.assertTrue(event.detail["notification_email_removed"])
        self.assertEqual(event.detail["teacher"], "Alice Martin")
        # Aucun e-mail ne part vers l'ancienne adresse.
        from core.services import mail

        self.assertEqual(mail.teacher_address(self.teacher), "")
        # La fiche du professeur s'ouvre toujours, sans compte associé.
        self.assertEqual(self.client.get(url("teacher_edit", pk=self.teacher.pk)).status_code, 200)

    def test_adresse_gardee_si_un_autre_compte_professeur_reste(self):
        make_user(Role.PROFESSOR, teacher=self.teacher)
        self.assertNotContains(self.client.get(url("user_delete", pk=self.agent.pk)), "retirée de sa fiche")
        self.delete()
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.notification_email, "alice.martin@example.invalid")

    def test_compte_gestionnaire_rattache_ne_touche_pas_a_l_adresse(self):
        self.agent.role = Role.MANAGER
        self.agent.save(update_fields=["role"])
        self.delete()
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.notification_email, "alice.martin@example.invalid")


# ---------------------------------------------------------------------------
# Traçabilité : le nom de l'agent reste partout où l'interface dit « par qui »
# ---------------------------------------------------------------------------


class TraceabilityTests(DeletionTestCase):
    def setUp(self):
        super().setUp()
        self.booking = make_booking(self.teacher, next_weekday(1, hour=10))
        cancel_booking(
            booking_id=self.booking.pk,
            expected_version=self.booking.version,
            actor=Actor.staff(self.agent),
            reason="Absence",
            notify_family=False,
        )
        SecurityEvent.objects.create(kind="login_success", user=self.agent, ip="198.51.100.7")
        # L'agent a été administrateur : il a agi sur un autre compte (« by »).
        self.colleague = make_user(Role.READER)
        SecurityEvent.objects.create(kind="account_unlocked", user=self.colleague, detail={"by": self.agent.pk})
        DataAccessLog.objects.create(user=self.agent, kind=DataAccessLog.Kind.DETAIL, references=["ABCD2345"], count=1)
        self.blocked = BlockedEmail.objects.create(kind="domain", value="jetable.example", created_by=self.agent)
        self.operation = BulkCancellation.objects.create(key="1" * 32, created_by=self.agent, reason="Robots")
        self.receipt = PrivacyRequest.objects.create(
            kind="access", request_number="DPO-1", created_by=self.agent, created_by_name=NAME, search_by="email"
        )
        AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="closed",
            starts_at=next_weekday(2, hour=9),
            ends_at=next_weekday(2, hour=12),
            created_by=self.agent,
        )
        self.delete()

    def test_journal_de_securite(self):
        login_event = SecurityEvent.objects.get(kind="login_success")
        self.assertEqual((login_event.user_name, login_event.user_email), (NAME, self.email))
        self.assertTrue(login_event.account_deleted)
        unlocked = SecurityEvent.objects.get(kind="account_unlocked")
        self.assertEqual(unlocked.by_name, NAME)
        html = self.client.get(url("security")).content.decode()
        self.assertIn(LABEL, html)
        self.assertIn(f"Par : {LABEL}", html)
        self.assertNotIn(f"agent n°{self.agent.pk}", html)

    def test_journal_des_consultations_page_export_et_filtre(self):
        response = self.client.get(url("access_log"))
        self.assertContains(response, LABEL)
        self.assertContains(response, self.email)
        choices = dict(response.context["filter_form"].fields["agent"].choices)
        key = next(value for value, label in choices.items() if label == f"{NAME}, compte supprimé ({self.email})")
        filtered = self.client.get(url("access_log"), {"agent": key})
        self.assertEqual(len(filtered.context["rows"]), 1)
        self.assertNotIn(self.email, key)  # l'adresse n'entre pas dans l'adresse de la page
        export = self.client.post(url("access_log_export"), {"agent": key})
        content = export.content.decode("utf-8-sig")
        self.assertIn(LABEL, content)
        self.assertIn(self.email, content)
        self.assertIn("ABCD2345", content)

    def test_historique_du_rendez_vous(self):
        response = self.client.get(reverse("staff:booking_detail", kwargs={"pk": self.booking.pk}))
        self.assertContains(response, LABEL)
        event = BookingEvent.objects.get(booking=self.booking, action="cancelled")
        self.assertEqual(event.actor_label, LABEL)

    def test_liste_de_blocage_annulation_en_masse_et_recus(self):
        self.assertContains(self.client.get(url("blocklist")), LABEL)
        self.assertContains(self.client.get(reverse("staff:bulk_result", kwargs={"pk": self.operation.pk})), LABEL)
        self.assertContains(self.client.get(url("rgpd")), LABEL)
        receipt = self.client.get(url("rgpd_receipt", pk=self.receipt.pk))
        self.assertContains(receipt, LABEL)
        self.assertNotContains(receipt, self.email)

    def test_aucune_page_ne_casse(self):
        pages = [
            url("users"),
            url("users") + "?q=agent",
            url("teacher_edit", pk=self.teacher.pk),
            url("mail"),
            url("security"),
            url("access_log"),
            url("blocklist"),
            url("blocklist_from_operation", pk=self.operation.pk),
            url("rgpd"),
            reverse("staff:agenda"),
            reverse("staff:bookings"),
            reverse("staff:bookings") + "?q=Martin",
            reverse("staff:booking_detail", kwargs={"pk": self.booking.pk}),
            reverse("staff:bulk_search"),
            reverse("staff:bulk_result", kwargs={"pk": self.operation.pk}),
            reverse("reports:home"),
            reverse("reports:saved_list"),
            reverse("reports:export_all"),
        ]
        for address in pages:
            with self.subTest(page=address):
                self.assertEqual(self.client.get(address).status_code, 200)

    def test_export_complet(self):
        response = self.client.post(reverse("reports:export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 200)
        data = json.loads(b"".join(response.streaming_content).decode("utf-8"))
        self.assertNotIn(self.email, [account["email"] for account in data["staff_accounts"]])
        events = [event for event in data["booking_events"] if event["booking_id"] == self.booking.pk]
        staff = [event for event in events if event["actor_type"] == "staff"]
        self.assertEqual([(event["actor_id"], event["actor_label"]) for event in staff], [(None, LABEL)])
        self.assertEqual(self.client.post(reverse("reports:export_all"), {"format": "csv"}).status_code, 200)


class FamilyEventsTests(DeletionTestCase):
    """Un événement du journal sans compte et rattaché à un rendez-vous est une action de la famille (extrait et
    effacement RGPD) : celui d'un agent supprimé n'en est pas une."""

    FAMILY = "famille.trace@example.invalid"

    def setUp(self):
        super().setUp()
        self.booking = make_booking(
            self.teacher, timeutils.now() - dt.timedelta(days=3), email=self.FAMILY, status=Booking.Status.ATTENDED
        )
        self.family_event = SecurityEvent.objects.create(
            kind="public_booking_created", ip="203.0.113.9", detail={"booking": self.booking.pk}
        )
        self.agent_event = SecurityEvent.objects.create(
            kind="staff_booking_updated", user=self.agent, ip="198.51.100.20", detail={"booking": self.booking.pk}
        )
        self.delete()

    def test_extrait_sans_les_actions_de_l_agent(self):
        response = self.client.post(
            url("rgpd_extract"),
            {"extrait-email": self.FAMILY, "extrait-request_number": "DPO-2026-020", "extrait-output": "json"},
        )
        data = json.loads(response.content.decode("utf-8"))
        ips = [item["adresse_ip"] for item in data["journal_de_securite"]]
        self.assertEqual(ips, ["203.0.113.9"])

    def test_effacement_garde_l_adresse_ip_de_l_agent(self):
        from notifications import services

        services.erase_personal_data(email=self.FAMILY, request_number="DPO-2026-021")
        self.family_event.refresh_from_db()
        self.agent_event.refresh_from_db()
        self.assertIsNone(self.family_event.ip)
        self.assertEqual(self.agent_event.ip, "198.51.100.20")


class TeacherDeleteKeepsNamesTests(AdminTestCase):
    """Professeur ajouté par erreur, supprimé avec son compte jamais utilisé : le journal garde le nom du compte."""

    def test_nom_garde(self):
        teacher = Teacher.objects.create(display_name="Erreur de saisie", position=3)
        account = StaffUser.objects.create_user(
            email="erreur@example.invalid", full_name="Compte erroné", role=Role.PROFESSOR, teacher=teacher
        )
        SecurityEvent.objects.create(kind="invitation_sent", user=account)
        self.client.post(url("teacher_delete", pk=teacher.pk))
        self.assertFalse(StaffUser.objects.filter(pk=account.pk).exists())
        event = SecurityEvent.objects.get(kind="invitation_sent")
        self.assertEqual(event.user_name, "Compte erroné")
        self.assertContains(self.client.get(url("security")), "Compte erroné (compte supprimé)")
