"""Administration des comptes Microsoft (OIDC) : création, « Relier au compte Microsoft », « Repasser en local »,
fiche, actions et journal (docs/cadrage/06-connexion-oidc.md, O7 et O8)."""

from django.contrib.sessions.backends.db import SessionStore
from django.test import Client, override_settings
from django.urls import reverse

from accounts import services
from accounts.tests.oidc_provider import CLIENT_ID, TENANT_ID
from administration.forms_admin import OIDC_ID_INVALID
from administration.tests.admin_helpers import AdminTestCase, login
from core.models import OutboundEmail, SecurityEvent, StaffUser
from core.tests.factories import with_profile

OID = "99999999-8888-4777-8666-555555555555"
OTHER_OID = "12345678-1234-4234-8234-123456789012"
PINNED = f"oid:{OID}@{TENANT_ID}"
SETTINGS = {
    "RESCO_OIDC_ISSUER": f"https://login.microsoftonline.com/{TENANT_ID}/v2.0",
    "RESCO_OIDC_CLIENT_ID": CLIENT_ID,
    "RESCO_OIDC_CLIENT_SECRET": "secret",
    "RESCO_OIDC_TENANT_ID": TENANT_ID,
    "RESCO_OIDC_TRUST_MFA": "",
    "RESCO_OIDC_CA_FILE": "",
    "RESCO_OIDC_PROXY": "",
    "RESCO_OIDC_SECRET_EXPIRES": "",
    "RESCO_SITE_URL": "https://rdv.ville.example",
}
Role, Source = StaffUser.Role, StaffUser.AuthSource


def url(name, **kwargs):
    return reverse(f"administration:{name}", kwargs=kwargs)


@override_settings(**SETTINGS)
class OidcAdminTestCase(AdminTestCase):
    def create_payload(self, **overrides):
        data = {
            "email": "nouveau.prof@example.invalid",
            "full_name": "Nouveau Prof",
            "role": Role.PROFESSOR,
            "teacher": self.teacher.pk,
            "contacts_scope": "none",
            "all_teachers": "on",
            "auth_mode": Source.OIDC,
            "oidc_subject": OID,
        }
        data.update(overrides)
        return with_profile(data)

    def last_mail(self, kind):
        return OutboundEmail.objects.filter(kind=kind).order_by("-pk").first()

    def oidc_agent(self, external_id=PINNED, with_mfa=True):
        services.switch_auth_source(self.agent, Source.OIDC, external_id=external_id)
        self.agent.refresh_from_db()
        if with_mfa:
            from core import timeutils

            self.agent.totp_secret = "JBSWY3DPEHPK3PXP"
            self.agent.totp_confirmed_at = timeutils.now()
            self.agent.save(update_fields=["totp_secret", "totp_confirmed_at"])
        OutboundEmail.objects.all().delete()
        return self.agent


class CreateTests(OidcAdminTestCase):
    def test_le_mode_est_propose(self):
        response = self.client.get(url("user_create"))
        self.assertContains(response, "Compte Microsoft de la collectivité")
        self.assertContains(response, "ID d&#x27;objet du compte Microsoft")

    def test_creation_d_un_compte_microsoft(self):
        response = self.client.post(url("user_create"), self.create_payload())
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        # Même nom que la fiche du compte (« Invitation en attente », « Renvoyer l'invitation »).
        [text] = [str(message) for message in response.wsgi_request._messages]
        self.assertIn("Une invitation a été mise en file d'envoi à nouveau.prof@example.invalid", text)
        self.assertNotIn("e-mail d'activation", text)
        account = StaffUser.objects.get(email="nouveau.prof@example.invalid")
        self.assertEqual((account.auth_source, account.external_id), (Source.OIDC, PINNED))
        self.assertFalse(account.has_usable_password())
        self.assertFalse(account.has_mfa)
        mail = self.last_mail("staff_oidc_welcome")
        self.assertIsNotNone(mail)
        self.assertIn("/gestion/connexion-oidc/activation/", mail.body_text)
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_invitation").exists())
        created = SecurityEvent.objects.filter(kind="admin_user_created", user=account).get()
        self.assertEqual(created.detail["source"], "oidc")
        changed = SecurityEvent.objects.filter(kind="admin_auth_source_changed", user=account).get()
        self.assertEqual(changed.detail["changes"]["external_id"]["new"], f"oid:{OID[:8]}…")
        self.assertNotIn(OID, str(changed.detail))

    def test_l_id_d_objet_est_normalise(self):
        self.client.post(url("user_create"), self.create_payload(oidc_subject=f" {OID.upper()} "))
        self.assertEqual(StaffUser.objects.get(email="nouveau.prof@example.invalid").external_id, PINNED)

    def test_un_administrateur_peut_etre_un_compte_microsoft(self):
        # Version 1.1.0 : permis, tant qu'il reste un administrateur local actif (ici, celui qui crée le compte).
        response = self.client.post(url("user_create"), self.create_payload(role=Role.ADMIN, teacher=""))
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        account = StaffUser.objects.get(email="nouveau.prof@example.invalid")
        self.assertEqual((account.role, account.auth_source, account.external_id), (Role.ADMIN, Source.OIDC, PINNED))

    def test_identifiant_invalide(self):
        for value in ("", "agent@ville.example", "1234"):
            with self.subTest(value=value):
                response = self.client.post(url("user_create"), self.create_payload(oidc_subject=value))
                self.assertContains(response, "par exemple 00000000-0000-0000-0000-000000000000")
        self.assertFalse(StaffUser.objects.filter(email="nouveau.prof@example.invalid").exists())

    def test_identifiant_deja_relie(self):
        self.oidc_agent()
        response = self.client.post(url("user_create"), self.create_payload())
        self.assertContains(response, "déjà relié à un autre compte")

    def test_compte_local_inchange(self):
        payload = self.create_payload(auth_mode=Source.LOCAL, oidc_subject="")
        self.client.post(url("user_create"), payload)
        account = StaffUser.objects.get(email="nouveau.prof@example.invalid")
        self.assertEqual(account.auth_source, Source.LOCAL)
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_invitation").exists())

    def test_l_identifiant_saisi_pour_un_compte_local_est_ignore(self):
        self.client.post(url("user_create"), self.create_payload(auth_mode=Source.LOCAL))
        self.assertEqual(StaffUser.objects.get(email="nouveau.prof@example.invalid").external_id, "")

    def test_message_d_erreur_relie_au_champ(self):
        response = self.client.post(url("user_create"), self.create_payload(oidc_subject="faux"))
        html = response.content.decode()
        self.assertIn('aria-invalid="true"', html)
        self.assertIn("erreur-oidc_subject", html)
        self.assertIn(OIDC_ID_INVALID.split(" ")[0].replace("'", "&#x27;"), html)


class LinkTests(OidcAdminTestCase):
    def test_page_de_confirmation(self):
        response = self.client.get(url("user_oidc_link", pk=self.agent.pk))
        self.assertContains(response, "Relier au compte Microsoft")
        self.assertContains(response, "Une erreur de saisie ne donne donc accès à personne")
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.auth_source, Source.LOCAL)  # GET : rien ne change

    def test_compte_local_vers_microsoft(self):
        store = SessionStore()
        store["_auth_user_id"] = str(self.agent.pk)
        store.create()
        response = self.client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": OID})
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.auth_source, self.agent.external_id), (Source.OIDC, PINNED))
        # Nouvel identifiant : la double authentification est TOUJOURS réinitialisée (O8).
        self.assertFalse(self.agent.has_mfa)
        self.assertFalse(self.agent.has_usable_password())
        self.assertFalse(SessionStore().exists(store.session_key))
        mail = self.last_mail("staff_oidc_welcome")
        self.assertIn("/gestion/connexion-oidc/activation/", mail.body_text)
        self.assertTrue(SecurityEvent.objects.filter(kind="mfa_reset", user=self.agent).exists())

    def test_autre_identifiant(self):
        self.oidc_agent()
        self.client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": OTHER_OID})
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.external_id, f"oid:{OTHER_OID}@{TENANT_ID}")
        self.assertFalse(self.agent.has_mfa)
        self.assertTrue(self.last_mail("staff_oidc_welcome"))
        event = SecurityEvent.objects.filter(kind="admin_oidc_relinked", user=self.agent).get()
        self.assertEqual(event.detail["changes"]["external_id"]["old"], f"oid:{OID[:8]}…")

    def test_meme_identifiant_rien_ne_change(self):
        self.oidc_agent()
        response = self.client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": OID}, follow=True)
        self.assertContains(response, "déjà relié à ce compte Microsoft")
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.has_mfa)
        self.assertFalse(OutboundEmail.objects.exists())

    def test_identifiant_d_un_autre_compte(self):
        other = StaffUser.objects.create_user(
            email="autre@example.invalid", full_name="Autre", auth_source=Source.OIDC, external_id=PINNED
        )
        response = self.client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": OID})
        self.assertContains(response, "déjà relié à un autre compte")
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.auth_source, Source.LOCAL)
        self.assertTrue(other.pk)

    def test_administrateur_refuse(self):
        target = self.admin
        self.assertContains(self.client.get(url("user_oidc_link", pk=target.pk)), "Action impossible")
        self.client.post(url("user_oidc_link", pk=target.pk), {"subject": OID})
        target.refresh_from_db()
        self.assertEqual(target.auth_source, Source.LOCAL)

    @override_settings(RESCO_OIDC_ISSUER="")
    def test_fonction_desactivee(self):
        response = self.client.get(url("user_oidc_link", pk=self.agent.pk))
        self.assertContains(response, services.OIDC_DISABLED.replace("'", "&#x27;"))

    def test_saisie_invalide(self):
        response = self.client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": "pas-un-guid"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-invalid="true"')

    def test_jeton_csrf_exige(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        self.assertEqual(client.post(url("user_oidc_link", pk=self.agent.pk), {"subject": OID}).status_code, 403)

    def test_reserve_aux_administrateurs(self):
        from core.tests.factories import make_user

        for role in (Role.READER, Role.PROFESSOR, Role.MANAGER):
            client = login(Client(), make_user(role=role, teacher=self.teacher))
            for name in ("user_oidc_link", "user_oidc_unlink"):
                with self.subTest(role=role, page=name):
                    self.assertEqual(client.get(url(name, pk=self.agent.pk)).status_code, 403)
                    self.assertEqual(client.post(url(name, pk=self.agent.pk)).status_code, 403)


class UnlinkTests(OidcAdminTestCase):
    def test_repasser_en_local(self):
        self.oidc_agent()
        self.assertContains(self.client.get(url("user_oidc_unlink", pk=self.agent.pk)), "Repasser en compte local")
        self.client.post(url("user_oidc_unlink", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.auth_source, self.agent.external_id), (Source.LOCAL, ""))
        self.assertTrue(self.agent.has_mfa)  # double authentification conservée
        self.assertTrue(self.last_mail("staff_invitation"))

    @override_settings(RESCO_OIDC_ISSUER="")
    def test_possible_meme_fonction_desactivee(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(password="!x", auth_source=Source.OIDC, external_id=PINNED)
        self.client.post(url("user_oidc_unlink", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.auth_source, Source.LOCAL)

    def test_compte_local(self):
        response = self.client.get(url("user_oidc_unlink", pk=self.agent.pk))
        self.assertContains(response, "pas relié à un compte Microsoft")


class AccountPageTests(OidcAdminTestCase):
    def test_fiche_d_un_compte_microsoft(self):
        self.oidc_agent()
        html = self.client.get(url("user_edit", pk=self.agent.pk)).content.decode()
        self.assertIn("Compte Microsoft de la collectivité (identifiant oid:99999999…)", html)
        self.assertNotIn(OID, html)
        self.assertIn(url("user_oidc_link", pk=self.agent.pk), html)
        self.assertIn(url("user_oidc_unlink", pk=self.agent.pk), html)
        self.assertNotIn(url("user_ldap_unlink", pk=self.agent.pk), html)
        self.assertNotIn(url("user_password_link", pk=self.agent.pk), html)

    def test_fiche_d_un_compte_local(self):
        html = self.client.get(url("user_edit", pk=self.agent.pk)).content.decode()
        self.assertIn(url("user_oidc_link", pk=self.agent.pk), html)
        self.assertNotIn(url("user_oidc_unlink", pk=self.agent.pk), html)

    def test_liste(self):
        self.oidc_agent()
        self.assertContains(self.client.get(url("users")), "Connexion par le compte Microsoft")

    def test_renvoyer_l_activation(self):
        self.oidc_agent(with_mfa=False)
        html = self.client.get(url("user_edit", pk=self.agent.pk)).content.decode()
        self.assertIn("Renvoyer l'invitation", html)
        self.assertIn("se connectera avec son compte Microsoft", html)
        self.client.post(url("user_invite", pk=self.agent.pk))
        self.assertIn("/gestion/connexion-oidc/activation/", self.last_mail("staff_oidc_welcome").body_text)

    def test_reinitialiser_la_double_authentification(self):
        self.oidc_agent()
        page = self.client.get(url("user_reset_mfa", pk=self.agent.pk))
        self.assertContains(page, "connectera avec son compte Microsoft")
        response = self.client.post(url("user_reset_mfa", pk=self.agent.pk), follow=True)
        self.assertContains(response, "compte Microsoft, puis enregistrera son nouveau téléphone")
        self.assertIn("/gestion/connexion-oidc/activation/", self.last_mail("staff_oidc_welcome").body_text)

    def test_debloquer(self):
        import datetime as dt

        from core import timeutils

        self.oidc_agent()
        StaffUser.objects.filter(pk=self.agent.pk).update(locked_until=timeutils.now() + dt.timedelta(minutes=5))
        response = self.client.post(url("user_unlock", pk=self.agent.pk), follow=True)
        self.assertContains(response, "est débloqué")
        self.assertNotContains(response, "annuaire")
        self.agent.refresh_from_db()
        self.assertIsNone(self.agent.locked_until)

    def test_journal_en_clair(self):
        self.oidc_agent()
        html = self.client.get(url("security")).content.decode()
        self.assertIn("Compte local → Compte Microsoft de la collectivité", html)
        self.assertIn("Identifiant du compte Microsoft", html)

    def test_libelles_des_evenements(self):
        from administration.views_admin import EVENT_LABELS, MAIL_KIND_LABELS

        for kind in (
            "admin_oidc_relinked",
            "oidc_unavailable",
            "oidc_config_error",
            "oidc_token_invalid",
            "oidc_identity_mismatch",
        ):
            self.assertIn(kind, EVENT_LABELS)
        self.assertIn("staff_oidc_welcome", MAIL_KIND_LABELS)

    def test_un_compte_microsoft_devient_administrateur(self):
        # Version 1.1.0 : permis (le compte qui agit reste l'administrateur local de secours).
        self.oidc_agent()
        data = {
            "email": self.agent.email,
            "full_name": self.agent.full_name,
            "role": Role.ADMIN,
            "contacts_scope": "all",
            "all_teachers": "on",
        }
        response = self.client.post(url("user_edit", pk=self.agent.pk), with_profile(data))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.role, self.agent.auth_source), (Role.ADMIN, Source.OIDC))
