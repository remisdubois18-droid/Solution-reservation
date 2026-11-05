"""Page « Changer de téléphone » de l'agent connecté et menu « Mon compte » (audit ux-agents#6 et ux-agents#10).

Avant : le code QR n'apparaissait qu'une fois, à l'activation. Pour passer à un nouveau téléphone (ou en ajouter un
second), un agent devait demander à un administrateur de réinitialiser sa double authentification, ce qui supprime
aussi ses codes de secours ; l'administrateur unique ne pouvait pas le faire pour lui-même depuis l'écran. Et les
accès du compte (codes de secours, sessions, mot de passe, déconnexion) n'étaient que des icônes sans texte.
"""

import time
from unittest import mock

from django.test import Client, override_settings
from django.urls import reverse

from accounts import recovery, totp, views_security
from accounts.tests.helpers import FIXED_TIME, AccountsTestCase, clock_at, code_for, messages_of
from core import timeutils
from core.middleware import SESSION_LOGIN_AT
from core.models import OutboundEmail, StaffUser

PAGE = "/gestion/mon-telephone"


class ChangePhoneTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.old_secret = self.user.totp_secret
        recovery.generate(self.user)

    def login(self, recent=False):
        self.force_agent_session(self.client)
        if recent:
            session = self.client.session
            session[SESSION_LOGIN_AT] = int(timeutils.now().timestamp())
            session.save()
        return self.client

    def new_secret(self):
        return self.client.session[views_security.PHONE_SECRET]

    def open_scan(self, at=FIXED_TIME):
        """Étape du code QR ouverte comme l'agent le fait : code de l'application actuelle saisi sur la page."""
        with clock_at(at):
            response = self.client.post(PAGE, {"etape": "preuve", "code": code_for(self.user, at=at)})
        self.assertRedirects(response, PAGE, fetch_redirect_response=False)
        return self.client.get(PAGE)

    def test_adresse_et_nom(self):
        self.assertEqual(reverse("accounts:mfa_change_phone"), PAGE)

    def test_reservee_aux_agents_connectes(self):
        response = Client().get(PAGE)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(PAGE, response["Location"].split("?")[0])

    def test_sans_preuve_recente_le_code_actuel_est_demande(self):
        self.login()
        response = self.client.get(PAGE)
        self.assertContains(response, 'name="etape" value="preuve"')
        self.assertContains(response, "Téléphone perdu, cassé ou effacé")
        self.assertContains(response, 'name="etape" value="secours"')
        self.assertContains(response, "Continuer avec ce code de secours")
        self.assertNotContains(response, "qr-code")
        self.assertNotIn(views_security.PHONE_SECRET, self.client.session)

    def test_code_actuel_faux(self):
        self.login()
        with clock_at():
            response = self.client.post(PAGE, {"etape": "preuve", "code": "000000"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "error-summary")
        self.assertNotContains(response, "qr-code")

    def test_parcours_complet(self):
        self.login()
        with clock_at():
            response = self.client.post(PAGE, {"etape": "preuve", "code": code_for(self.user)})
        self.assertRedirects(response, PAGE, fetch_redirect_response=False)
        response = self.client.get(PAGE)
        self.assertContains(response, "qr-code")
        self.assertContains(response, "scannez-le aussi avec lui")  # second téléphone
        self.assertContains(response, "otpauth://totp/")
        secret = self.new_secret()
        self.assertNotEqual(secret, self.old_secret)
        remaining = recovery.remaining(self.user)

        later = FIXED_TIME + 120
        with clock_at(later):
            response = self.client.post(PAGE, {"code": code_for(secret, at=later)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertIn(views_security.PHONE_CHANGED_MESSAGE, messages_of(response))
        fresh = StaffUser.objects.get(pk=self.user.pk)
        self.assertEqual(fresh.totp_secret, secret)
        self.assertTrue(fresh.has_mfa)
        # Les codes de secours ne changent pas ; l'ancien téléphone ne donne plus de code valable.
        self.assertEqual(recovery.remaining(fresh), remaining)
        self.assertIsNone(totp.verify(fresh.totp_secret, code_for(self.old_secret, at=later + 60), at=later + 60))
        self.assertTrue(self.events("mfa_phone_changed").filter(user=fresh).exists())
        email = OutboundEmail.objects.get(kind="staff_mfa_phone_changed")
        self.assertEqual(email.to_address, self.user.email)
        self.assertNotIn("/gestion/invitation/", email.body_text)  # aucun lien secret dans l'e-mail
        self.assertNotIn(views_security.PHONE_SECRET, self.client.session)

    def test_connexion_recente_ne_suffit_pas(self):
        # Relecture 1 : une session volée juste après la connexion ne doit pas permettre d'enregistrer un autre
        # téléphone (comme pour régénérer les codes de secours, un code est toujours ressaisi sur la page).
        self.login(recent=True)
        response = self.client.get(PAGE)
        self.assertContains(response, 'name="etape" value="preuve"')
        self.assertNotContains(response, "qr-code")
        self.assertNotIn(views_security.PHONE_SECRET, self.client.session)
        # Un envoi direct du code du « nouveau téléphone », sans preuve, n'enregistre rien.
        with clock_at():
            response = self.client.post(PAGE, {"code": code_for("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")})
        self.assertContains(response, 'name="etape" value="preuve"')
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).totp_secret, self.old_secret)

    def test_telephone_perdu_un_code_de_secours_sur_la_page(self):
        # Ancien téléphone perdu : un code de secours saisi sur la page, sans se déconnecter.
        self.login(recent=True)
        codes = recovery.generate(self.user)
        before = recovery.remaining(self.user)
        response = self.client.post(PAGE, {"etape": "secours", "recovery_code": codes[0].lower()})
        self.assertRedirects(response, PAGE, fetch_redirect_response=False)
        self.assertEqual(recovery.remaining(self.user), before - 1)
        self.assertTrue(self.events("recovery_code_used").filter(user=self.user).exists())
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_recovery_code_used").exists())
        response = self.client.get(PAGE)
        self.assertContains(response, "qr-code")
        secret = self.new_secret()
        later = FIXED_TIME + 120
        with clock_at(later):
            response = self.client.post(PAGE, {"code": code_for(secret, at=later)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).totp_secret, secret)
        # Le code de secours a servi : il ne rouvre pas la page une seconde fois.
        response = self.client.post(PAGE, {"etape": "secours", "recovery_code": codes[0]})
        self.assertContains(response, "Ce code de secours n&#x27;est pas valable")
        self.assertNotIn(views_security.PHONE_SECRET, self.client.session)

    def test_code_de_secours_faux(self):
        self.login()
        response = self.client.post(PAGE, {"etape": "secours", "recovery_code": "ABCDE-FGHJK"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "error-summary")
        self.assertContains(response, 'href="#id_recovery_code"')
        self.assertContains(response, "Ce code de secours n&#x27;est pas valable")
        self.assertNotContains(response, "qr-code")
        self.assertTrue(
            self.events("privacy_mfa_failed").filter(user=self.user, detail__method="recovery_code").exists()
        )

    def test_codes_de_secours_limites_comme_les_codes_de_l_application(self):
        self.login()
        for _ in range(views_security.recent_proof.ATTEMPTS_LIMIT):
            self.client.post(PAGE, {"etape": "secours", "recovery_code": "ABCDE-FGHJK"})
        codes = recovery.generate(self.user)
        response = self.client.post(PAGE, {"etape": "secours", "recovery_code": codes[0]})
        self.assertContains(response, "Trop de codes saisis.")
        self.assertEqual(recovery.remaining(self.user), len(codes))  # refusé sans vérification : rien consommé

    def test_plus_aucun_code_de_secours(self):
        self.login()
        recovery.delete_all(self.user)
        response = self.client.get(PAGE)
        self.assertContains(response, "Vous n'avez plus de code de secours")
        self.assertNotContains(response, "Continuer avec ce code de secours")
        self.assertContains(response, 'name="etape" value="preuve"')  # le téléphone actuel reste utilisable

    def test_le_code_qr_ne_change_pas_au_rechargement(self):
        self.login()
        self.open_scan()
        first = self.new_secret()
        self.client.get(PAGE)
        self.assertEqual(self.new_secret(), first)

    def test_secret_illisible_un_nouveau_code_qr_sans_redemander_de_code(self):
        self.login()
        self.open_scan()
        first = self.new_secret()
        with override_settings(RESCO_TOTP_KEY="une-autre-cle-du-serveur-assez-longue-0123456789"):
            response = self.client.get(PAGE)  # clé changée : le secret est oublié, pas l'étape
            self.assertContains(response, "qr-code")
            self.assertNotEqual(self.new_secret(), first)

    def test_code_du_nouveau_telephone_faux(self):
        self.login()
        self.open_scan()
        with clock_at():
            response = self.client.post(PAGE, {"code": code_for(self.old_secret)})
        self.assertContains(response, views_security.BAD_NEW_PHONE_CODE_MESSAGE.split(" ")[0][:40])
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).totp_secret, self.old_secret)
        self.assertFalse(self.events("mfa_phone_changed").exists())

    def test_code_qr_perime(self):
        self.login(recent=True)
        self.open_scan()
        session = self.client.session
        session[views_security.PHONE_SECRET_AT] = time.time() - views_security.PHONE_SECRET_SECONDS - 5
        session.save()
        response = self.client.get(PAGE)
        self.assertContains(response, 'name="etape" value="preuve"')
        self.assertNotContains(response, "qr-code")

    def test_code_qr_expire_message_clair(self):
        """Le code QR a expiré (15 minutes) : la page le dit et dit quoi faire, au lieu de revenir sans un mot à la
        première étape ; le code du nouveau téléphone tapé trop tard n'enregistre rien."""
        self.login()
        self.open_scan()
        scanned = self.new_secret()
        session = self.client.session
        session[views_security.PHONE_SECRET_AT] = time.time() - views_security.PHONE_SECRET_SECONDS - 5
        session.save()
        with clock_at():
            response = self.client.post(PAGE, {"code": code_for(scanned)})
        self.assertContains(response, "<title>Code QR expiré&nbsp;: Changer de téléphone", html=False)
        self.assertContains(response, "Le code QR a expiré")
        self.assertContains(response, "saisissez de nouveau ci-dessous le code de votre téléphone actuel")
        self.assertContains(response, "scannez avec le nouveau téléphone le nouveau code QR")
        self.assertContains(response, "supprimez dans l'application du nouveau téléphone le compte")
        self.assertContains(response, 'name="etape" value="preuve"')
        self.assertNotContains(response, "qr-code")
        self.assertNotIn(views_security.PHONE_SECRET, self.client.session)
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).totp_secret, self.old_secret)
        # Le message reste au rechargement, et disparaît une fois le code du téléphone actuel ressaisi.
        self.assertContains(self.client.get(PAGE), "Le code QR a expiré")
        page = self.open_scan(at=FIXED_TIME + 60)
        self.assertContains(page, "qr-code")
        self.assertNotContains(page, "Le code QR a expiré")
        self.assertNotEqual(self.new_secret(), scanned)

    def test_pas_de_message_d_expiration_sans_code_qr_ouvert(self):
        self.login()
        self.assertNotContains(self.client.get(PAGE), "Le code QR a expiré")

    def test_reinitialisation_par_l_administrateur_pendant_l_envoi(self):
        # Réinitialisation faite entre la lecture du compte et l'écriture : l'écriture conditionnelle ne fait rien.
        self.login()
        self.open_scan()
        secret = self.new_secret()
        real_update = views_security._save_new_phone

        def reset_then_save(user, new_secret, step):
            StaffUser.objects.filter(pk=user.pk).update(totp_confirmed_at=None)
            return real_update(user, new_secret, step)

        later = FIXED_TIME + 60
        with clock_at(later), mock.patch.object(views_security, "_save_new_phone", reset_then_save):
            response = self.client.post(PAGE, {"code": code_for(secret, at=later)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        fresh = StaffUser.objects.get(pk=self.user.pk)
        self.assertIsNone(fresh.totp_confirmed_at)
        self.assertEqual(fresh.totp_secret, self.old_secret)
        self.assertFalse(self.events("mfa_phone_changed").exists())

    def test_double_authentification_deja_reinitialisee(self):
        self.login(recent=True)
        StaffUser.objects.filter(pk=self.user.pk).update(totp_secret="", totp_confirmed_at=None)
        response = self.client.get(PAGE)
        self.assertContains(response, "déconnectez-vous, puis reconnectez-vous")
        self.assertNotContains(response, "qr-code")

    def test_compte_sans_code_d_application(self):
        # Compte Microsoft dispensé du code de l'application : rien à changer ici.
        oidc_user = StaffUser.objects.create_user(
            email="microsoft@example.invalid",
            full_name="Compte Microsoft",
            auth_source=StaffUser.AuthSource.OIDC,
            external_id="oid:12345678-aaaa-bbbb-cccc-1234567890ab",
        )
        self.force_agent_session(self.client, user=oidc_user)
        with override_settings(RESCO_OIDC_ISSUER="https://login.microsoftonline.com/exemple/v2.0"):
            response = self.client.get(PAGE)
        self.assertContains(response, "Rien à changer ici")
        self.assertContains(response, "Microsoft")
        self.assertNotContains(response, "qr-code")

    def test_une_autre_personne_ne_peut_pas_finir_le_changement(self):
        self.login()
        self.open_scan()
        other = Client()
        self.force_agent_session(other, user=self.make_other())
        response = other.get(PAGE)
        self.assertNotContains(response, self.new_secret())

    def make_other(self):
        from accounts.tests.helpers import make_agent

        return make_agent()

    def test_activation_parle_du_second_telephone(self):
        # Page d'activation (première fois) : le même code QR peut être scanné par un second téléphone.
        self.assertIn(
            "Scannez ce même code avec lui maintenant",
            open("accounts/templates/accounts/mfa_setup.html", encoding="utf-8").read(),
        )


class AccountMenuTests(AccountsTestCase):
    def test_menu_mon_compte_avec_des_libelles_visibles(self):
        self.force_agent_session(self.client)
        page = self.client.get(reverse("staff:agenda")).content.decode()
        self.assertIn('<details class="account-menu">', page)
        self.assertIn("<span>Mon compte</span>", page)
        for name, label in (
            ("accounts:recovery_codes", "Mes codes de secours"),
            ("accounts:mfa_change_phone", "Changer de téléphone"),
            ("accounts:my_sessions", "Mes sessions"),
            ("accounts:password_change", "Modifier mon mot de passe"),
        ):
            with self.subTest(label=label):
                self.assertIn(f'href="{reverse(name)}" class="account-link">', page)
                self.assertIn(f"<span>{label}</span>", page)
        self.assertIn("<span>Se déconnecter</span></button>", page)
        # Plus d'accès nommé seulement au survol.
        self.assertNotIn('title="Mes codes de secours"', page)
        self.assertNotIn('title="Se déconnecter"', page)
