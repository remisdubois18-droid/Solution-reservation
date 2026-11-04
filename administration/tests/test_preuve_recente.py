"""Double authentification récente avant les opérations les plus sensibles (constat d'audit).

Avant : l'extrait des données d'UNE famille demandait un code de moins de 5 minutes, mais pas l'export complet de
toutes les données, ni la création d'un compte administrateur, ni la réinitialisation de la double authentification
d'un autre agent, ni l'envoi d'un lien de mot de passe. Une session d'administrateur restée ouverte suffisait.
Désormais : après 5 minutes, le code de l'application est demandé (une seule fois pour les 5 minutes suivantes) ;
juste après la connexion, rien ne change (raccourcis gardés).
"""

import datetime as dt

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
        self.assertContains(response, 'name="role" value="admin"')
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
        self.assertContains(response, "Confirmer et envoyer le lien")
        self.assertContains(response, f'name="next" value="{url("users")}"')
        self.assertFalse(OutboundEmail.objects.filter(to_address=self.agent.email).exists())
        with clock_at():
            response = self.client.post(
                url("user_password_link", pk=self.agent.pk), {"next": url("users"), recent_proof.CODE_FIELD: self.code()}
            )
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
        self.assertTrue(OutboundEmail.objects.filter(to_address=self.agent.email, kind="staff_password_reset").exists())


class RecentLoginTests(AdminTestCase):
    """Juste après la connexion : aucun code de plus (les raccourcis existants sont gardés)."""

    def test_aucun_code_demande(self):
        self.assertNotContains(self.client.get("/gestion/rapports/export-complet/"), 'name="code"')
        response = self.client.post(url("user_reset_mfa", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk), fetch_redirect_response=False)
        response = self.client.post(url("user_create"), account_data(email="admin2@exemple.fr", role="admin"))
        self.assertRedirects(response, url("users"), fetch_redirect_response=False)
