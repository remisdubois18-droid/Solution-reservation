"""Double authentification : saisie du code, activation à la première connexion (EF-10, ENF-04)."""

import datetime as dt
import re
from unittest import mock

from django.test import Client
from django.urls import reverse

from accounts import totp, views
from accounts.authentication import (
    ENROLLMENT_SECONDS,
    FIRST_ADMIN_ENROLLMENT_HOURS,
    PRE_MFA_SECONDS,
    open_password_enrollment,
)
from accounts.forms import TOO_MANY_ATTEMPTS_MESSAGE
from accounts.tests.helpers import (
    FIXED_TIME,
    PASSWORD,
    AccountsTestCase,
    clock_at,
    code_for,
    make_agent,
    messages_of,
)
from core import timeutils
from core.models import SiteSettings, StaffUser


class VerifyCodeTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.post_password()  # étape 1 réussie : on est sur la page du code

    def test_page_de_saisie_du_code(self):
        response = self.client.get(reverse("accounts:mfa_verify"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn("Vérification en deux étapes", html)
        self.assertIn(self.user.full_name, html)
        self.assertRegex(html, r'<input[^>]*name="code"')
        input_tag = re.search(r'<input[^>]*name="code"[^>]*>', html).group(0)
        for attribute in ('autocomplete="one-time-code"', 'inputmode="numeric"'):
            self.assertIn(attribute, input_tag)
        self.assertIn('<label for="id_code">Code à 6 chiffres</label>', html)

    def test_code_valide(self):
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertTrue(self.is_mfa_verified())
        self.user.refresh_from_db()
        self.assertEqual(self.user.totp_last_step, FIXED_TIME // 30)

    def test_code_avec_espace_accepte(self):
        code = code_for(self.user)
        with clock_at():
            response = self.post_code(f"{code[:3]} {code[3:]}")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.is_mfa_verified())

    def test_code_faux(self):
        with clock_at():
            wrong = "000000" if code_for(self.user) != "000000" else "111111"
            response = self.post_code(wrong)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce code n&#x27;est pas valable")
        self.assertFalse(self.is_mfa_verified())
        self.assertFalse(self.is_authenticated())
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 1)
        self.assertEqual(self.events("mfa_failed").count(), 1)
        # L'erreur est reliée au champ.
        self.assertContains(response, 'aria-describedby="erreur-code"')
        self.assertContains(response, 'id="erreur-code"')

    def test_code_mal_forme(self):
        for bad in ("", "abc", "12345", "1234567"):
            with self.subTest(code=bad):
                response = self.post_code(bad)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(self.is_mfa_verified())
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 0)  # un code mal formé n'est pas une tentative

    def test_rejeu_d_un_code_deja_utilise(self):
        """Un code qui a servi une fois ne sert jamais une seconde fois, même dans sa période de validité."""
        with clock_at():
            code = code_for(self.user)
            self.assertEqual(self.post_code(code).status_code, 302)  # première utilisation : acceptée
            other = Client()
            self.post_password(client=other)
            response = self.post_code(code, client=other)  # même code, quelques secondes plus tard
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.is_mfa_verified(other))
        self.assertEqual(self.events("mfa_replay").count(), 1)
        # Le message ne dit pas qu'il s'agit d'un rejeu : même texte que pour un code faux.
        self.assertContains(response, "Ce code n&#x27;est pas valable ou a déjà été utilisé")

    def test_le_code_precedent_est_refuse_apres_un_code_plus_recent(self):
        with clock_at(FIXED_TIME):
            self.assertEqual(self.post_code(code_for(self.user, FIXED_TIME + 30)).status_code, 302)
            other = Client()
            self.post_password(client=other)
            response = self.post_code(code_for(self.user, FIXED_TIME), client=other)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.is_mfa_verified(other))

    def test_tolerance_d_un_pas_d_horloge(self):
        for offset, accepted in ((-30, True), (30, True), (-60, False), (60, False), (-3600, False)):
            with self.subTest(offset=offset):
                user = make_agent()
                client = Client()
                self.post_password(email=user.email, client=client)
                with clock_at(FIXED_TIME):
                    response = self.post_code(code_for(user, FIXED_TIME + offset), client=client)
                self.assertEqual(response.status_code, 302 if accepted else 200)
                self.assertEqual(self.is_mfa_verified(client), accepted)

    def test_cinq_codes_faux_verrouillent_le_compte(self):
        with clock_at():
            for _ in range(4):
                self.assertEqual(self.post_code("000001").status_code, 200)
            response = self.post_code("000001")
        # Au 5e échec : l'étape intermédiaire est abandonnée et l'agent est renvoyé à la connexion.
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.locked_until)
        self.assertGreater(self.user.locked_until, timeutils.now())
        self.assertEqual(self.events("account_locked").count(), 1)
        self.assertIn(TOO_MANY_ATTEMPTS_MESSAGE, messages_of(response))
        # Même avec le bon mot de passe, la connexion est refusée tant que le verrou dure.
        response = self.post_password()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_compte_verrouille_pendant_la_saisie_refuse_le_bon_code(self):
        StaffUser.objects.filter(pk=self.user.pk).update(locked_until=timeutils.now() + dt.timedelta(minutes=5))
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.is_mfa_verified())
        self.assertFalse(self.is_authenticated())

    def test_limitation_de_debit_des_codes(self):
        with mock.patch.object(views, "MFA_USER_LIMIT", 3), clock_at():
            statuses = [self.post_code("000001").status_code for _ in range(3)]
            self.assertEqual(statuses, [200, 200, 200])
            response = self.post_code(code_for(self.user))  # même le bon code est refusé
        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.is_mfa_verified())

    def test_limitation_par_adresse_ip(self):
        with mock.patch.object(views, "MFA_IP_LIMIT", 0), clock_at():
            response = self.post_code(code_for(self.user))
        self.assertEqual(response.status_code, 429)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        page = client.get(reverse("accounts:login"))
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        client.post(
            reverse("accounts:login"), {"email": self.user.email, "password": PASSWORD, "csrfmiddlewaretoken": token}
        )
        with clock_at():
            response = client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.user)})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.is_mfa_verified(client))

    def test_compte_sans_double_authentification_redirige_vers_l_activation(self):
        user = make_agent(with_mfa=False)
        client = Client()
        self.post_password(email=user.email, client=client)
        self.assertRedirects(
            client.get(reverse("accounts:mfa_verify")), reverse("accounts:mfa_setup"), fetch_redirect_response=False
        )


class PreMfaSessionTests(AccountsTestCase):
    def test_sans_etape_precedente_redirection_vers_la_connexion(self):
        for name in ("accounts:mfa_verify", "accounts:mfa_setup"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
                response = self.client.post(reverse(name), {"code": "123456"})
                self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertFalse(self.is_authenticated())

    def test_etape_intermediaire_expiree(self):
        self.post_password()
        session = self.client.session
        session["pre_mfa_at"] = int(timeutils.now().timestamp()) - PRE_MFA_SECONDS - 5
        session.save()
        with clock_at():
            response = self.post_code(code_for(self.user))  # le code est bon, mais trop tard
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertFalse(self.is_mfa_verified())
        self.assertFalse(self.is_authenticated())
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertTrue(any("expiré" in message for message in messages_of(response)))

    def test_etape_intermediaire_expiree_en_get(self):
        self.post_password()
        session = self.client.session
        session["pre_mfa_at"] = int(timeutils.now().timestamp()) - 3600
        session.save()
        for name in ("accounts:mfa_verify", "accounts:mfa_setup"):
            self.assertRedirects(
                self.client.get(reverse(name)), reverse("accounts:login"), fetch_redirect_response=False
            )

    def test_etape_intermediaire_encore_valable_apres_4_minutes(self):
        self.post_password()
        session = self.client.session
        session["pre_mfa_at"] = int(timeutils.now().timestamp()) - 4 * 60
        session.save()
        self.assertEqual(self.client.get(reverse("accounts:mfa_verify")).status_code, 200)

    def test_horodatage_invalide_ou_dans_le_futur(self):
        self.post_password()
        for bad in ("hier", None, int(timeutils.now().timestamp()) + 3600):
            with self.subTest(value=bad):
                session = self.client.session
                session["pre_mfa_user_id"] = self.user.pk
                session["pre_mfa_at"] = bad
                session.save()
                response = self.client.get(reverse("accounts:mfa_verify"))
                self.assertEqual(response.status_code, 302)

    def test_compte_desactive_pendant_l_etape(self):
        self.post_password()
        StaffUser.objects.filter(pk=self.user.pk).update(is_active=False)
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertFalse(self.is_authenticated())

    def test_identifiant_de_session_modifie_vers_un_autre_agent(self):
        """Le code d'un agent ne peut pas servir à entrer dans le compte d'un autre sans passer l'étape 1."""
        other = make_agent()
        self.post_password()
        session = self.client.session
        session["pre_mfa_user_id"] = other.pk  # session côté serveur : un visiteur ne peut pas faire cela
        session.save()
        with clock_at():
            response = self.post_code(code_for(self.user))
        self.assertEqual(response.status_code, 200)  # le code de l'agent n'est pas celui de l'autre compte
        self.assertFalse(self.is_authenticated())


class SetupTests(AccountsTestCase):
    """Page du code QR. Le compte est « préparé sur le serveur » (commande createadmin) : son mot de passe suffit pour
    arriver au code QR. Les autres comptes y arrivent par un lien reçu par e-mail : PhoneActivationTests."""

    def setUp(self):
        super().setUp()
        self.user = make_agent(with_mfa=False)
        open_password_enrollment(self.user, FIRST_ADMIN_ENROLLMENT_HOURS)
        self.post_password()

    def secret(self):
        return self.client.session["pre_mfa_secret"]

    def test_page_d_activation(self):
        response = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn("Activer la double authentification", html)
        # Secret en texte, par groupes de 4 caractères, identique à celui de la session.
        self.assertRegex(html, r"(?:[A-Z2-7]{4} ){7}[A-Z2-7]{4}")
        self.assertIn(totp.format_secret(self.secret()), html)
        # Code QR en SVG inline, avec une alternative textuelle.
        self.assertIn("<svg", html)
        self.assertIn('class="qr-code"', html)
        self.assertRegex(html, r'role="img"[^>]*aria-label="Code QR')
        # Aucune donnée n'est enregistrée avant la confirmation par un premier code.
        self.user.refresh_from_db()
        self.assertEqual(self.user.totp_secret, "")
        self.assertIsNone(self.user.totp_confirmed_at)

    def test_aide_pour_qui_lit_la_page_sur_son_telephone(self):
        """Constat d'audit : sur téléphone, le code QR ne peut pas être scanné par le téléphone qui l'affiche."""
        response = self.client.get(reverse("accounts:mfa_setup"))
        html = response.content.decode()
        secret = self.secret()
        # Bouton « Ajouter à mon application » : l'adresse otpauth, rien de plus que la clé affichée.
        link = re.search(r'<a class="button[^"]*" href="(otpauth://[^"]+)">Ajouter à mon application', html)
        self.assertIsNotNone(link, "bouton otpauth absent")
        self.assertIn(f"secret={secret}", link.group(1).replace("&amp;", "&"))
        self.assertIn("Vous lisez cette page sur votre téléphone", html)
        # « Copier la clé » copie la clé brute (sans espaces) ; l'étiquette pour lecteur d'écran n'est plus dans
        # l'élément sélectionnable (sinon la copie donnait « Clé secrète : GSJ7 … », refusé par l'application).
        self.assertIn(f'data-copy-secret="{secret}"', html)
        selectable = re.search(r'<span class="totp-secret"[^>]*>([^<]*)</span>', html)
        self.assertEqual(selectable.group(1), totp.format_secret(secret))

    def test_l_adresse_otpauth_utilise_le_nom_de_l_etablissement(self):
        with mock.patch.object(views, "qr_code_svg", return_value="<svg></svg>") as qr:
            self.client.get(reverse("accounts:mfa_setup"))
        uri = qr.call_args.args[0]
        self.assertTrue(uri.startswith("otpauth://totp/Conservatoire%20de%20Montlu%C3%A7on:"), uri)
        self.assertIn(f"secret={self.secret()}", uri)
        self.assertIn("issuer=Conservatoire%20de%20Montlu%C3%A7on", uri)
        self.assertIn("algorithm=SHA1", uri)

    def test_emetteur_modifiable_dans_les_parametres(self):
        site = SiteSettings.load()
        site.organization_name = "École de Musique"
        site.save()
        with mock.patch.object(views, "qr_code_svg", return_value="<svg></svg>") as qr:
            self.client.get(reverse("accounts:mfa_setup"))
        self.assertIn("issuer=%C3%89cole%20de%20Musique", qr.call_args.args[0])

    def test_le_secret_reste_le_meme_au_rechargement(self):
        self.client.get(reverse("accounts:mfa_setup"))
        first = self.secret()
        self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(self.secret(), first)

    def test_meme_secret_a_la_reconnexion_dans_le_meme_navigateur(self):
        """Constat d'audit : après l'expiration de l'étape, la reconnexion affichait une nouvelle clé sans le dire, et
        les codes de l'application (première clé) étaient refusés. Dans le même navigateur, le même code QR revient."""
        self.client.get(reverse("accounts:mfa_setup"))
        first = self.secret()
        session = self.client.session
        session["pre_mfa_at"] = int(timeutils.now().timestamp()) - ENROLLMENT_SECONDS - 5
        session.save()
        self.assertRedirects(
            self.client.get(reverse("accounts:mfa_setup")), reverse("accounts:login"), fetch_redirect_response=False
        )
        self.post_password()
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(self.secret(), first)
        self.assertNotContains(page, "Ce code QR est nouveau")
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(first)})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.totp_secret, first)

    def test_nouveau_secret_pour_un_autre_compte_ou_un_autre_navigateur(self):
        self.client.get(reverse("accounts:mfa_setup"))
        first = self.secret()
        # Poste partagé : un autre agent qui se connecte dans ce navigateur n'hérite jamais de ce secret.
        other = make_agent(with_mfa=False)
        open_password_enrollment(other, FIRST_ADMIN_ENROLLMENT_HOURS)
        self.post_password(email=other.email)
        self.client.get(reverse("accounts:mfa_setup"))
        self.assertNotEqual(self.secret(), first)
        # Autre navigateur : nouveau secret, et la page prévient que le code QR a changé.
        browser = Client()
        self.post_password(client=browser)
        page = browser.get(reverse("accounts:mfa_setup"))
        self.assertNotEqual(browser.session["pre_mfa_secret"], first)
        self.assertContains(page, "Ce code QR est nouveau")
        self.assertContains(page, "supprimez-le")

    def test_l_avertissement_ne_vise_que_le_code_qr_tire_apres_un_autre(self):
        """Relecture : l'avertissement « ce code QR est nouveau… supprimez l'ancien » apparaissait aussi dans le premier
        navigateur, rechargé après qu'un second code QR a été tiré ailleurs, alors que sa clé était la bonne."""
        setup = reverse("accounts:mfa_setup")
        self.assertNotContains(self.client.get(setup), "Ce code QR est nouveau")
        first = self.secret()
        browser = Client()
        self.post_password(client=browser)
        self.assertContains(browser.get(setup), "Ce code QR est nouveau")
        page = self.client.get(setup)
        self.assertEqual(self.secret(), first)
        self.assertNotContains(page, "Ce code QR est nouveau")
        # Toujours vrai après une reconnexion dans le premier navigateur (même clé, gardée avec son heure).
        session = self.client.session
        session["pre_mfa_at"] = int(timeutils.now().timestamp()) - ENROLLMENT_SECONDS - 5
        session.save()
        self.client.get(setup)
        self.post_password()
        page = self.client.get(setup)
        self.assertEqual(self.secret(), first)
        self.assertNotContains(page, "Ce code QR est nouveau")
        self.assertContains(browser.get(setup), "Ce code QR est nouveau")

    def test_delai_de_l_activation_20_minutes(self):
        """Constat d'audit : 5 minutes ne suffisaient pas pour installer l'application et scanner le code QR."""
        self.client.get(reverse("accounts:mfa_setup"))
        session = self.client.session
        session["pre_mfa_at"] = int(timeutils.now().timestamp()) - 15 * 60
        session.save()
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Vous avez 20&nbsp;minutes")
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(self.secret())})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.is_mfa_verified())

    def test_activation_reussie(self):
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.secret()
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        # Les codes de secours s'affichent sur leur propre page (constat d'audit : ils s'affichaient en tête de l'agenda).
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_mfa)
        self.assertEqual(self.user.totp_secret, secret)
        self.assertIsNotNone(self.user.totp_confirmed_at)
        self.assertEqual(self.user.totp_last_step, FIXED_TIME // 30)
        # L'agent est connecté.
        self.assertTrue(self.is_authenticated())
        self.assertTrue(self.is_mfa_verified())
        self.assertNotIn("pre_mfa_secret", self.client.session)
        self.assertEqual(self.events("mfa_enrolled").count(), 1)
        self.assertEqual(self.events("login_success").count(), 1)
        self.assertIn("La double authentification est activée. Vous êtes connecté(e).", messages_of(response))

    def test_le_code_d_activation_ne_peut_pas_resservir(self):
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.secret()
        with clock_at():
            code = code_for(secret)
            self.client.post(reverse("accounts:mfa_setup"), {"code": code})
            other = Client()
            self.post_password(client=other)
            response = self.post_code(code, client=other)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.is_mfa_verified(other))

    def test_connexion_suivante_demande_le_code(self):
        self.client.get(reverse("accounts:mfa_setup"))
        with clock_at():
            self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(self.secret())})
        other = Client()
        response = self.post_password(client=other)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_code_faux_a_l_activation(self):
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.secret()
        with clock_at():
            wrong = "000000" if code_for(secret) != "000000" else "111111"
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": wrong})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="error-summary"')
        self.assertFalse(self.is_authenticated())
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_mfa)
        self.assertEqual(self.user.totp_secret, "")
        self.assertEqual(self.events("mfa_setup_failed").count(), 1)
        self.assertEqual(self.secret(), secret)  # le QR déjà scanné reste valable

    def test_code_calcule_avec_un_autre_secret_refuse(self):
        self.client.get(reverse("accounts:mfa_setup"))
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(totp.generate_secret())})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.is_authenticated())

    def test_activation_refusee_si_la_double_authentification_existe_deja(self):
        """Sinon, quelqu'un qui connaît le mot de passe pourrait remplacer le téléphone de l'agent."""
        protected = make_agent()  # a déjà une double authentification
        client = Client()
        self.post_password(email=protected.email, client=client)
        self.assertRedirects(
            client.get(reverse("accounts:mfa_setup")), reverse("accounts:mfa_verify"), fetch_redirect_response=False
        )
        attacker_secret = totp.generate_secret()
        session = client.session
        session["pre_mfa_secret"] = attacker_secret
        session.save()
        with clock_at():
            response = client.post(reverse("accounts:mfa_setup"), {"code": code_for(attacker_secret)})
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        protected_before = protected.totp_secret
        protected.refresh_from_db()
        self.assertEqual(protected.totp_secret, protected_before)
        self.assertFalse(self.is_authenticated(client))

    def test_activation_simultanee_ne_remplace_pas_un_secret_confirme(self):
        """Deux onglets : le premier confirme, le second ne doit pas écraser le secret du premier."""
        from accounts.authentication import enroll

        stale_copy = StaffUser.objects.get(pk=self.user.pk)  # copie lue AVANT la première activation
        first, second = totp.generate_secret(), totp.generate_secret()
        with clock_at():
            self.assertTrue(enroll(self.user, first, code_for(first)))
            self.assertFalse(enroll(stale_copy, second, code_for(second)))
        self.user.refresh_from_db()
        self.assertEqual(self.user.totp_secret, first)

    def test_limitation_de_debit(self):
        self.client.get(reverse("accounts:mfa_setup"))
        with mock.patch.object(views, "MFA_USER_LIMIT", 2), clock_at():
            for _ in range(2):
                self.assertEqual(self.client.post(reverse("accounts:mfa_setup"), {"code": "000001"}).status_code, 200)
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(self.secret())})
        self.assertEqual(response.status_code, 429)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_mfa)

    def test_page_jamais_mise_en_cache(self):
        response = self.client.get(reverse("accounts:mfa_setup"))
        self.assertIn("no-store", response["Cache-Control"])

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        page = client.get(reverse("accounts:login"))
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        client.post(
            reverse("accounts:login"), {"email": self.user.email, "password": PASSWORD, "csrfmiddlewaretoken": token}
        )
        client.get(reverse("accounts:mfa_setup"))
        secret = client.session["pre_mfa_secret"]
        with clock_at():
            response = client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_mfa)


class ConcurrentCodeTests(AccountsTestCase):
    def test_deux_requetes_simultanees_avec_le_meme_code_une_seule_reussit(self):
        """Deux requêtes lisent le compte avant que l'une n'enregistre le pas utilisé : la seconde doit échouer."""
        from accounts.authentication import consume_code

        first_copy = StaffUser.objects.get(pk=self.user.pk)
        second_copy = StaffUser.objects.get(pk=self.user.pk)  # lue AVANT l'enregistrement du premier
        with clock_at():
            code = code_for(self.user)
            self.assertEqual(consume_code(first_copy, code), "ok")
            self.assertEqual(consume_code(second_copy, code), "replay")
        self.user.refresh_from_db()
        self.assertEqual(self.user.totp_last_step, FIXED_TIME // 30)

    def test_code_deja_utilise_reconnu_comme_rejeu_et_code_faux_comme_invalide(self):
        from accounts.authentication import consume_code

        with clock_at():
            self.assertEqual(consume_code(self.user, "000001"), "invalid")
            self.assertEqual(consume_code(self.user, code_for(self.user)), "ok")
            self.assertEqual(consume_code(self.user, code_for(self.user)), "replay")


class HeadRequestTests(AccountsTestCase):
    def test_head_ne_modifie_rien(self):
        """Les outils de contrôle de liens utilisent parfois HEAD : aucun effet sur le compte ni sur le lien."""
        from accounts import services
        from accounts.tests.helpers import last_email_link

        services.send_password_reset(self.user)
        link = last_email_link(self.user.email)
        self.assertEqual(self.client.head(link).status_code, 200)
        self.assertEqual(self.client.head(reverse("accounts:login")).status_code, 200)
        self.assertEqual(self.client.get(link).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
