"""Double authentification récente avant les opérations les plus sensibles (constat d'audit).

Avant : l'extrait des données d'UNE famille demandait un code de moins de 5 minutes, mais pas l'export complet de
toutes les données, ni la création d'un compte administrateur, ni la réinitialisation de la double authentification
d'un autre agent, ni l'envoi d'un lien de mot de passe. Une session d'administrateur restée ouverte suffisait.
Désormais : après 5 minutes, le code de l'application est demandé (une seule fois pour les 5 minutes suivantes) ;
juste après la connexion, rien ne change (raccourcis gardés).
"""

import datetime as dt

from django.utils.html import escape

from accounts import recent_proof, totp
from accounts.tests.helpers import clock_at, code_for
from administration.tests.admin_helpers import AdminTestCase, url
from administration.tests.test_admin_users import account_data
from core import timeutils
from core.models import OutboundEmail, StaffUser

Role = StaffUser.Role


class OldSessionTestCase(AdminTestCase):
    """Administrateur (avec son téléphone) connecté depuis 10 minutes : poste resté ouvert."""

    def setUp(self):
        super().setUp()
        self.admin.totp_secret = totp.generate_secret()
        self.admin.totp_confirmed_at = timeutils.now()
        self.admin.save(update_fields=["totp_secret", "totp_confirmed_at"])
        session = self.client.session
        session["staff_login_at"] = int((timeutils.now() - dt.timedelta(minutes=10)).timestamp())
        session.save()

    def code(self):
        return code_for(self.admin)


class ExportTests(OldSessionTestCase):
    export = "/gestion/rapports/export-complet/"

    def test_page_demande_le_code(self):
        response = self.client.get(self.export)
        self.assertContains(response, 'name="code"')
        self.assertContains(response, "Votre dernière vérification date de plus de 5")

    def test_sans_code_rien_n_est_telecharge(self):
        response = self.client.post(self.export, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("attachment", response.get("Content-Disposition", ""))
        self.assertContains(response, "Saisissez le code")
        self.assertFalse(self.events("export_all").exists())

    def test_code_faux_refuse(self):
        with clock_at():
            wrong = "000000" if self.code() != "000000" else "111111"
            response = self.client.post(self.export, {"format": "csv", "code": wrong})
        self.assertNotIn("attachment", response.get("Content-Disposition", ""))
        self.assertContains(response, "Code incorrect")
        self.assertTrue(self.events("privacy_mfa_failed").exists())

    def test_avec_le_code_l_export_part_puis_plus_de_code_pendant_5_minutes(self):
        with clock_at():
            response = self.client.post(self.export, {"format": "csv", "code": self.code()})
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertNotContains(self.client.get(self.export), 'name="code"')

    def events(self, kind):
        from core.models import SecurityEvent

        return SecurityEvent.objects.filter(kind=kind)


class AccountTests(OldSessionTestCase):
    def test_creation_d_un_administrateur_demande_le_code(self):
        data = account_data(email="pirate@exemple.fr", role="admin", contacts_scope="all")
        response = self.client.post(url("user_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.assertFalse(StaffUser.objects.filter(email="pirate@exemple.fr").exists())
        # La saisie est gardée (champs cachés) : le code suffit pour confirmer.
        self.assertContains(response, 'name="email" value="pirate@exemple.fr"')
        self.assertContains(response, f'name="profile" value="{data["profile"]}"')
        with clock_at():
            response = self.client.post(url("user_create"), {**data, recent_proof.CODE_FIELD: self.code()})
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertEqual(StaffUser.objects.get(email="pirate@exemple.fr").role, Role.ADMIN)

    def test_toutes_les_coordonnees_demandent_le_code(self):
        data = account_data(email="nouveau@exemple.fr", role="manager", contacts_scope="all")
        response = self.client.post(url("user_create"), data)
        self.assertContains(response, "Confirmez que c'est bien vous")
        with clock_at():
            wrong = "000000" if self.code() != "000000" else "111111"
            response = self.client.post(url("user_create"), {**data, recent_proof.CODE_FIELD: wrong})
        self.assertContains(response, "Code incorrect")
        self.assertFalse(StaffUser.objects.filter(email="nouveau@exemple.fr").exists())

    def test_compte_ordinaire_sans_code(self):
        response = self.client.post(url("user_create"), account_data(email="lecteur@exemple.fr", role="reader"))
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertTrue(StaffUser.objects.filter(email="lecteur@exemple.fr").exists())

    def test_modification_qui_donne_le_role_administrateur(self):
        data = account_data(email=self.agent.email, full_name=self.agent.full_name, role="admin", contacts_scope="all")
        response = self.client.post(url("user_edit", pk=self.agent.pk), data)
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.role, Role.READER)
        with clock_at():
            self.client.post(url("user_edit", pk=self.agent.pk), {**data, recent_proof.CODE_FIELD: self.code()})
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.role, Role.ADMIN)

    def test_modification_ordinaire_sans_code(self):
        data = account_data(email=self.agent.email, full_name="Nom corrigé", role="reader")
        response = self.client.post(url("user_edit", pk=self.agent.pk), data)
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.full_name, "Nom corrigé")

    def test_reinitialisation_de_la_double_authentification(self):
        page = self.client.get(url("user_reset_mfa", pk=self.agent.pk))
        self.assertContains(page, recent_proof.CODE_FIELD)
        response = self.client.post(url("user_reset_mfa", pk=self.agent.pk))
        self.assertEqual(response.status_code, 200)
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.has_mfa)
        with clock_at():
            response = self.client.post(url("user_reset_mfa", pk=self.agent.pk), {recent_proof.CODE_FIELD: self.code()})
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.has_mfa)

    def test_lien_de_mot_de_passe(self):
        response = self.client.post(url("user_password_link", pk=self.agent.pk), {"next": url("users")})
        self.assertContains(response, '<button class="button" type="submit">Réinitialiser le mot de passe</button>')
        self.assertContains(response, f'name="next" value="{url("users")}"')
        self.assertFalse(OutboundEmail.objects.filter(to_address=self.agent.email).exists())
        with clock_at():
            response = self.client.post(
                url("user_password_link", pk=self.agent.pk), {"next": url("users"), recent_proof.CODE_FIELD: self.code()}
            )
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertTrue(OutboundEmail.objects.filter(to_address=self.agent.email, kind="staff_password_reset").exists())


def invited_account(**extra):
    """Compte local dont l'invitation est en attente (aucun mot de passe choisi)."""
    return StaffUser.objects.create_user(
        email=extra.pop("email", "invitee@exemple.fr"), password=None, full_name="Zoé N'Diaye-Lefèvre", **extra
    )


def phoneless_account():
    """Compte local qui a choisi son mot de passe mais n'a pas de téléphone enregistré (après une réinitialisation)."""
    return StaffUser.objects.create_user(
        email="sans.telephone@exemple.fr", password="Mot-de-passe-de-test-1", full_name="Éloïse D'Almeida"
    )


class LinkSendingTests(OldSessionTestCase):
    """Tout lien personnel envoyé par l'administrateur (invitation, activation du téléphone) et tout changement
    d'adresse demandent le code : sinon, adresse changée sans code puis lien envoyé = compte pris (relecture)."""

    def sent_to(self, address, kind=None):
        mails = OutboundEmail.objects.filter(to_address=address)
        return mails.filter(kind=kind).exists() if kind else mails.exists()

    def test_renvoi_de_l_invitation_demande_le_code(self):
        account = invited_account(role=Role.ADMIN)
        response = self.client.post(url("user_invite", pk=account.pk), {"next": url("users")})
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.assertContains(response, escape("Confirmer et renvoyer l'invitation"))
        self.assertContains(response, f'name="next" value="{url("users")}"')
        self.assertFalse(self.sent_to(account.email))
        with clock_at():
            wrong = "000000" if self.code() != "000000" else "111111"
            response = self.client.post(url("user_invite", pk=account.pk), {recent_proof.CODE_FIELD: wrong})
        self.assertContains(response, "Code incorrect")
        self.assertFalse(self.sent_to(account.email))
        with clock_at():
            response = self.client.post(
                url("user_invite", pk=account.pk), {"next": url("users"), recent_proof.CODE_FIELD: self.code()}
            )
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertTrue(self.sent_to(account.email, "staff_invitation"))

    def test_lien_d_activation_du_telephone_demande_le_code(self):
        account = phoneless_account()
        response = self.client.post(url("user_phone_activation", pk=account.pk))
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.assertContains(response, "Confirmer et envoyer le lien")
        self.assertFalse(self.sent_to(account.email))
        with clock_at():
            response = self.client.post(url("user_phone_activation", pk=account.pk), {recent_proof.CODE_FIELD: ""})
        self.assertContains(response, "Saisissez le code")
        self.assertFalse(self.sent_to(account.email))
        with clock_at():
            response = self.client.post(
                url("user_phone_activation", pk=account.pk), {recent_proof.CODE_FIELD: self.code()}
            )
        self.assertRedirects(response, url("user_edit", pk=account.pk), fetch_redirect_response=False)
        self.assertTrue(self.sent_to(account.email, "staff_mfa_activation"))

    def test_changement_d_adresse_demande_le_code_et_garde_la_saisie(self):
        account = invited_account(role=Role.ADMIN)
        data = account_data(email="pirate@exemple.fr", full_name="Zoé N'Diaye-Lefèvre", role="admin", contacts_scope="all")
        response = self.client.post(url("user_edit", pk=account.pk), data)
        self.assertContains(response, "Confirmez que c'est bien vous")
        self.assertContains(response, escape("Vous changez l'adresse e-mail de ce compte"))
        self.assertContains(response, 'name="email" value="pirate@exemple.fr"')
        account.refresh_from_db()
        self.assertEqual(account.email, "invitee@exemple.fr")
        # Sans code, l'adresse ne change pas : « mot de passe oublié » ou un lien renvoyé partent à l'ancienne.
        with clock_at():
            response = self.client.post(url("user_edit", pk=account.pk), {**data, recent_proof.CODE_FIELD: self.code()})
        self.assertRedirects(response, url("user_edit", pk=account.pk), fetch_redirect_response=False)
        account.refresh_from_db()
        self.assertEqual(account.email, "pirate@exemple.fr")

    def test_changement_d_adresse_et_de_droits_un_seul_code(self):
        data = account_data(email="nouvelle.adresse@exemple.fr", full_name=self.agent.full_name, role="admin")
        response = self.client.post(url("user_edit", pk=self.agent.pk), data)
        self.assertContains(response, escape("Vous donnez un profil d'administration"))
        self.assertContains(response, escape("Vous changez l'adresse e-mail de ce compte"))
        with clock_at():
            self.client.post(url("user_edit", pk=self.agent.pk), {**data, recent_proof.CODE_FIELD: self.code()})
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.email, self.agent.role), ("nouvelle.adresse@exemple.fr", Role.ADMIN))

    def test_majuscules_seules_sans_code(self):
        data = account_data(email=self.agent.email.upper(), full_name=self.agent.full_name, role="reader")
        response = self.client.post(url("user_edit", pk=self.agent.pk), data)
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)

    def test_annuler_le_lien_sans_code(self):
        # Annuler n'envoie rien : aucun code (chemin rapide gardé quand un e-mail est parti à une mauvaise adresse).
        account = invited_account()
        response = self.client.post(url("user_links_cancel", pk=account.pk))
        self.assertRedirects(response, url("user_edit", pk=account.pk), fetch_redirect_response=False)
        account.refresh_from_db()
        self.assertIsNotNone(account.links_revoked_at)


class RecentLoginTests(AdminTestCase):
    """Juste après la connexion : aucun code de plus (les raccourcis existants sont gardés)."""

    def test_aucun_code_demande(self):
        self.assertNotContains(self.client.get("/gestion/rapports/export-complet/"), 'name="code"')
        response = self.client.post(url("user_reset_mfa", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)
        response = self.client.post(url("user_create"), account_data(email="admin2@exemple.fr", role="admin"))
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)

    def test_aucun_code_pour_les_liens_ni_l_adresse(self):
        invited = invited_account()
        response = self.client.post(url("user_invite", pk=invited.pk))
        self.assertRedirects(response, url("user_edit", pk=invited.pk), fetch_redirect_response=False)
        self.assertTrue(OutboundEmail.objects.filter(to_address=invited.email, kind="staff_invitation").exists())
        phoneless = phoneless_account()
        response = self.client.post(url("user_phone_activation", pk=phoneless.pk))
        self.assertRedirects(response, url("user_edit", pk=phoneless.pk), fetch_redirect_response=False)
        data = account_data(email="corrigee@exemple.fr", full_name=self.agent.full_name, role="reader")
        response = self.client.post(url("user_edit", pk=self.agent.pk), data)
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.email, "corrigee@exemple.fr")
