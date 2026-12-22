"""Connexion par le compte Microsoft, de bout en bout, contre le faux fournisseur HTTPS (docs/cadrage/06-connexion-oidc.md).

Chaque protection a son test : sans elle, le test échoue.
"""

import hashlib
import json
from unittest import mock

from django.test import Client, override_settings
from django.urls import reverse
from django.utils.html import escape

from accounts import oidc
from accounts.tests.helpers import clock_at, code_for
from accounts.tests.oidc_helpers import OidcTestCase, events, make_oidc_agent, path_of, query_of
from accounts.tests.oidc_provider import CLIENT_ID, CLIENT_SECRET, KEYS, TENANT_ID, b64url, jwk, make_jwt
from accounts.views import RATE_WINDOW_SECONDS
from accounts.views_oidc import (
    OIDC_EXPIRED_MESSAGE,
    OIDC_FAILED_MESSAGE,
    OIDC_MISMATCH_MESSAGE,
    OIDC_NOT_ACTIVATED_MESSAGE,
    OIDC_NOT_LINKED_MESSAGE,
    OIDC_OUT_OF_SERVICE_MESSAGE,
    OIDC_UNAVAILABLE_MESSAGE,
)
from core import security
from core.models import SecurityEvent, StaffUser


def failed_reasons():
    return [event.detail.get("reason") for event in events("login_failed")]


class StartTests(OidcTestCase):
    def test_page_et_bouton(self):
        response = self.client.get(reverse("accounts:oidc_login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Se connecter avec Microsoft")
        self.assertContains(response, 'method="post"')

    def test_le_depart_envoie_chez_le_fournisseur_avec_pkce_state_et_nonce(self):
        response = self.start_login()
        self.assertEqual(response.status_code, 302)
        location = response["Location"]
        self.assertTrue(location.startswith(f"{self.provider.base}/oauth2/v2.0/authorize?"))
        params = query_of(location)
        self.assertEqual(params["response_type"], "code")
        self.assertEqual(params["response_mode"], "query")
        self.assertEqual(params["client_id"], CLIENT_ID)
        self.assertEqual(params["scope"], "openid profile")
        self.assertEqual(params["redirect_uri"], "http://testserver/gestion/connexion-oidc/retour")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertEqual(params["prompt"], "select_account")
        self.assertGreaterEqual(len(params["state"]), 43)
        self.assertGreaterEqual(len(params["nonce"]), 43)
        flow = self.client.session["oidc_flows"][params["state"]]
        expected = b64url(hashlib.sha256(flow["verifier"].encode()).digest())
        self.assertEqual(params["code_challenge"], expected)
        self.assertEqual(flow["nonce"], params["nonce"])
        # Le secret client ne part jamais vers le navigateur.
        self.assertNotIn(CLIENT_SECRET, location)

    def test_la_page_du_bouton_autorise_la_redirection_vers_le_fournisseur(self):
        # Chrome applique la directive form-action de la page QUI CONTIENT le formulaire à la redirection qui suit
        # son envoi (vérifié dans e2e/oidc.cjs) : c'est cette page qui doit nommer l'hôte du fournisseur.
        origin = f"https://login.microsoftonline.com:{self.provider.port}"
        page = self.client.get(reverse("accounts:oidc_login"))
        policy = page["Content-Security-Policy"]
        self.assertIn(f"form-action 'self' {origin};", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn("script-src 'self'", policy)
        # Page d'erreur (même bouton) : idem.
        self.provider.status_override = {"openid-configuration": 500}
        self.assertIn(origin, self.start_login()["Content-Security-Policy"])

    def test_les_autres_pages_gardent_form_action_self(self):
        for name in ("accounts:login", "accounts:password_reset_request"):
            self.assertIn("form-action 'self';", self.client.get(reverse(name))["Content-Security-Policy"])

    def test_depart_en_get_ne_part_pas(self):
        response = self.client.get(reverse("accounts:oidc_login"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("oidc_flows", self.client.session)

    def test_jeton_csrf_exige_au_depart(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(reverse("accounts:oidc_login")).status_code, 403)

    def test_trois_onglets_au_plus(self):
        states = [query_of(self.start_login()["Location"])["state"] for _ in range(4)]
        flows = self.client.session["oidc_flows"]
        self.assertEqual(set(flows), set(states[1:]))

    def test_suite_conservee_et_filtree(self):
        response = self.start_login(data={"suite": "/gestion/reservations"})
        state = query_of(response["Location"])["state"]
        self.assertEqual(self.client.session["oidc_flows"][state]["next"], "/gestion/reservations")
        response = self.start_login(data={"suite": "https://pirate.example/"})
        state = query_of(response["Location"])["state"]
        self.assertEqual(self.client.session["oidc_flows"][state]["next"], "")


class LoginTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def test_parcours_complet_avec_le_code_de_l_application(self):
        response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        # Pas encore connecté : le second facteur de l'application reste à faire.
        self.assert_not_logged_in()
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent)
        ok = events("login_password_ok")[-1]
        self.assertEqual(ok.detail, {"source": "oidc", "mfa_trusted": False})

    def test_echange_du_code_cote_serveur(self):
        self.full_login()
        form = self.provider.token_requests[-1]
        self.assertEqual(form["grant_type"], "authorization_code")
        self.assertEqual(form["client_id"], CLIENT_ID)
        self.assertEqual(form["client_secret"], CLIENT_SECRET)
        self.assertEqual(form["redirect_uri"], "http://testserver/gestion/connexion-oidc/retour")
        self.assertGreaterEqual(len(form["code_verifier"]), 43)

    def test_session_renouvelee_au_retour(self):
        self.client.get(reverse("accounts:oidc_login"))
        start = self.start_login()
        key_before = self.client.session.session_key
        self.come_back(start)
        self.assertNotEqual(self.client.session.session_key, key_before)
        self.assertNotIn("oidc_flows", self.client.session)

    def test_suite_suivie_apres_le_code(self):
        start = self.start_login(data={"suite": "/gestion/reservations"})
        self.come_back(start)
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, "/gestion/reservations", fetch_redirect_response=False)

    def test_compte_retrouve_par_identifiant_jamais_par_adresse(self):
        # Même adresse e-mail dans le jeton, autre compte Microsoft (oid) : aucun compte.
        self.provider.claims_override = {"preferred_username": self.agent.email, "email": self.agent.email}
        self.provider.oid = "12345678-1234-4234-8234-123456789012"
        response = self.full_login()
        self.assertContains(response, escape(OIDC_NOT_LINKED_MESSAGE))
        self.assert_not_logged_in()
        self.assertEqual(failed_reasons(), ["oidc_unknown_account"])

    def test_compte_local_avec_la_meme_adresse_n_est_pas_trouve(self):
        self.agent.delete()
        response = self.full_login()
        self.assertContains(response, escape(OIDC_NOT_LINKED_MESSAGE))

    def test_compte_inactif(self):
        self.agent.is_active = False
        self.agent.save(update_fields=["is_active"])
        response = self.full_login()
        self.assertContains(response, escape(OIDC_NOT_LINKED_MESSAGE))
        self.assertEqual(failed_reasons(), ["inactive_account"])

    def test_compte_verrouille_par_des_codes_faux(self):
        import datetime as dt

        from core import timeutils

        self.agent.locked_until = timeutils.now() + dt.timedelta(minutes=5)
        self.agent.save(update_fields=["locked_until"])
        response = self.full_login()
        self.assertContains(response, "Trop de tentatives")
        self.assertEqual(failed_reasons(), ["locked_account"])
        self.assert_not_logged_in()

    def test_activation_en_attente(self):
        self.agent.totp_secret = ""
        self.agent.totp_confirmed_at = None
        self.agent.save(update_fields=["totp_secret", "totp_confirmed_at"])
        response = self.full_login()
        self.assertContains(response, escape(OIDC_NOT_ACTIVATED_MESSAGE))
        self.assertEqual(failed_reasons(), ["oidc_not_activated"])
        # mfa_setup reste inaccessible : aucune étape intermédiaire n'a été ouverte.
        self.assertRedirects(
            self.client.get(reverse("accounts:mfa_setup")), reverse("accounts:login"), fetch_redirect_response=False
        )

    def test_code_faux_compte_comme_un_echec(self):
        self.full_login()
        response = self.client.post(reverse("accounts:mfa_verify"), {"code": "000000"})
        self.assertEqual(response.status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.failed_logins, 1)
        self.assert_not_logged_in()

    def test_l_etape_intermediaire_expiree_renvoie_vers_la_page_microsoft(self):
        self.full_login()
        session = self.client.session
        session["pre_mfa_at"] = session["pre_mfa_at"] - 3600
        session.save()
        response = self.client.get(reverse("accounts:mfa_verify"))
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)

    def test_page_locale_refuse_un_compte_microsoft(self):
        response = self.client.post(reverse("accounts:login"), {"email": self.agent.email, "password": "x" * 12})
        self.assertContains(response, "Identifiants incorrects")
        self.assert_not_logged_in()

    def test_mot_de_passe_oublie_n_envoie_rien(self):
        from django.core import mail

        self.client.post(reverse("accounts:password_reset_request"), {"email": self.agent.email})
        from core.models import OutboundEmail

        self.assertFalse(OutboundEmail.objects.filter(to_address=self.agent.email).exists())
        self.assertEqual(len(mail.outbox), 0)


class CallbackRefusalTests(OidcTestCase):
    """Avant un jeton valable : message générique, aucun échange avec le fournisseur sans tentative valable."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def test_state_absent(self):
        start = self.start_login()
        params = query_of(self.callback_url(start))
        response = self.client.get(reverse("accounts:oidc_callback"), {"code": params["code"]})
        self.assertContains(response, escape(OIDC_EXPIRED_MESSAGE))
        self.assertEqual(self.token_calls(), [])
        self.assertEqual(failed_reasons(), ["oidc_state"])

    def test_state_faux(self):
        start = self.start_login()
        params = query_of(self.callback_url(start))
        response = self.client.get(reverse("accounts:oidc_callback"), {"code": params["code"], "state": "x" * 43})
        self.assertContains(response, escape(OIDC_EXPIRED_MESSAGE))
        self.assertEqual(self.token_calls(), [])

    def test_retour_sans_tentative(self):
        response = self.client.get(reverse("accounts:oidc_callback"), {"code": "abc", "state": "def"})
        self.assertContains(response, escape(OIDC_EXPIRED_MESSAGE))
        self.assertEqual(failed_reasons(), ["oidc_no_flow"])
        self.assertEqual(self.provider.requests, [])

    def test_retour_d_une_autre_session(self):
        # Le code et le state d'une autre personne, présentés dans ce navigateur (« login CSRF ») : refus.
        other = Client()
        url = self.callback_url(self.start_login(other))
        response = self.client.get(path_of(url))
        self.assertContains(response, escape(OIDC_EXPIRED_MESSAGE))
        self.assertEqual(self.token_calls(), [])

    def test_retour_rejoue(self):
        start = self.start_login()
        url = path_of(self.callback_url(start))
        self.client.get(url)
        # Même retour présenté une seconde fois (« Précédent » du navigateur, relais) : la tentative a déjà servi.
        response = self.client.get(url)
        self.assertContains(response, escape(OIDC_EXPIRED_MESSAGE))
        self.assertEqual(len(self.token_calls()), 1)

    def test_tentative_expiree(self):
        start = self.start_login()
        session = self.client.session
        for flow in session["oidc_flows"].values():
            flow["at"] -= oidc.FLOW_SECONDS + 1
        session.save()
        response = self.come_back(start)
        self.assertContains(response, escape(OIDC_EXPIRED_MESSAGE))
        self.assertEqual(self.token_calls(), [])

    def test_erreur_renvoyee_par_le_fournisseur(self):
        start = self.start_login()
        state = query_of(start["Location"])["state"]
        response = self.client.get(reverse("accounts:oidc_callback"), {"error": "access_denied", "state": state})
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assertEqual(self.token_calls(), [])
        event = events("login_failed")[-1]
        self.assertEqual(event.detail["reason"], "oidc_provider_error")
        self.assertEqual(event.detail["detail"], "access_denied")

    def test_erreur_inconnue_ramenee_a_la_liste_blanche(self):
        start = self.start_login()
        state = query_of(start["Location"])["state"]
        self.client.get(reverse("accounts:oidc_callback"), {"error": "<script>", "state": state})
        self.assertEqual(events("login_failed")[-1].detail["detail"], "other")

    def test_iss_du_retour_different(self):
        start = self.start_login()
        params = query_of(self.callback_url(start))
        params["iss"] = "https://pirate.example/v2.0"
        response = self.client.get(reverse("accounts:oidc_callback"), params)
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assertEqual(self.token_calls(), [])

    def test_iss_du_retour_identique_accepte(self):
        start = self.start_login()
        params = query_of(self.callback_url(start))
        params["iss"] = self.provider.issuer
        response = self.client.get(reverse("accounts:oidc_callback"), params)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_code_absent(self):
        start = self.start_login()
        state = query_of(start["Location"])["state"]
        response = self.client.get(reverse("accounts:oidc_callback"), {"state": state})
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assertEqual(self.token_calls(), [])

    def test_code_deja_utilise_refuse_par_le_fournisseur(self):
        start = self.start_login()
        url = self.callback_url(start)
        code = query_of(url)["code"]
        self.provider.codes.pop(code)  # déjà échangé
        response = self.client.get(path_of(url))
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assertEqual(events("login_failed")[-1].detail["reason"], "oidc_provider_refused")
        self.assert_not_logged_in()

    def test_code_verifier_lie_a_la_tentative(self):
        # Le code obtenu pour la tentative A, présenté avec la tentative B du même navigateur : PKCE le refuse.
        start_a = self.start_login()
        start_b = self.start_login()
        url_a = self.callback_url(start_a)
        state_b = query_of(start_b["Location"])["state"]
        response = self.client.get(
            reverse("accounts:oidc_callback"), {"code": query_of(url_a)["code"], "state": state_b}
        )
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assertEqual(self.provider.token_requests[-1]["code_verifier"] != "", True)
        self.assert_not_logged_in()

    def test_methode_post_refusee(self):
        self.assertEqual(self.client.post(reverse("accounts:oidc_callback")).status_code, 405)


class TokenValidationTests(OidcTestCase):
    """Jetons falsifiés ou invalides : refus, événement oidc_token_invalid, jamais de connexion."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def assert_token_refused(self, check):
        response = self.full_login()
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assert_not_logged_in()
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(events("oidc_token_invalid")[-1].detail, {"check": check})
        self.assertEqual(events("login_failed")[-1].detail["reason"], "oidc_token_invalid")

    def test_signature_d_une_autre_cle(self):
        self.provider.signing_key = "pirate"
        self.assert_token_refused("signature")

    def test_signature_alteree(self):
        self.provider.signature_override = b"\x00" * 256
        self.assert_token_refused("signature")

    def test_revendications_modifiees_apres_signature(self):
        original = self.provider.id_token

        def tampered(request):
            header, claims, signature = original(request).split(".")
            data = json.loads(oidc._b64url_decode(claims))
            data["oid"] = "00000000-0000-4000-8000-000000000000"
            return f"{header}.{b64url(json.dumps(data).encode())}.{signature}"

        self.provider.id_token = tampered
        self.assert_token_refused("signature")

    def test_alg_none(self):
        self.provider.header_override = {"alg": "none"}
        self.provider.signature_override = b""
        self.assert_token_refused("alg")

    def test_alg_hs256_avec_la_cle_publique_comme_secret(self):
        import hmac

        def hs256(request):
            header = {"alg": "HS256", "kid": "principale", "typ": "JWT"}
            claims = self.provider.claims_for(request)
            unsigned = f"{b64url(json.dumps(header).encode())}.{b64url(json.dumps(claims).encode())}"
            secret = json.dumps(jwk("principale")).encode()
            return f"{unsigned}.{b64url(hmac.new(secret, unsigned.encode(), hashlib.sha256).digest())}"

        self.provider.id_token = hs256
        self.assert_token_refused("alg")

    def test_en_tete_jku(self):
        self.provider.header_override = {"jku": "https://pirate.example/keys"}
        self.assert_token_refused("header")

    def test_en_tete_jwk_embarquee(self):
        self.provider.signing_key = "pirate"
        self.provider.header_override = {"jwk": jwk("pirate")}
        self.assert_token_refused("header")

    def test_kid_inconnu(self):
        self.provider.kid = "inconnue"
        self.assert_token_refused("kid")

    def test_kid_absent(self):
        self.provider.header_override = {"kid": None}
        self.assert_token_refused("kid")

    def test_cle_trop_courte_ignoree(self):
        self.provider.signing_key = "courte"
        self.provider.kid = "courte"
        self.provider.jwks_keys = [jwk("courte"), jwk("principale")]
        self.assert_token_refused("kid")

    def test_jeton_mal_forme(self):
        self.provider.token_override = "pas-un-jeton"
        self.assert_token_refused("format")

    def test_jeton_trop_long(self):
        self.provider.claims_override = {"rembourrage": "x" * 20_000}
        self.assert_token_refused("format")

    def test_jeton_absent_de_la_reponse(self):
        self.provider.token_override = None
        original = self.provider.token

        def without_id_token(form):
            status, payload = original(form)
            payload.pop("id_token", None)
            return status, payload

        self.provider.token = without_id_token
        self.assert_token_refused("format")

    def test_emetteur_faux(self):
        self.provider.claims_override = {"iss": "https://login.microsoftonline.com/autre/v2.0"}
        self.assert_token_refused("iss")

    def test_audience_fausse(self):
        self.provider.claims_override = {"aud": "autre-application"}
        self.assert_token_refused("aud")

    def test_audiences_multiples_sans_azp(self):
        self.provider.claims_override = {"aud": [CLIENT_ID, "autre"]}
        self.assert_token_refused("azp")

    def test_audiences_multiples_avec_azp(self):
        self.provider.claims_override = {"aud": [CLIENT_ID, "autre"], "azp": CLIENT_ID}
        response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_azp_faux(self):
        self.provider.claims_override = {"azp": "autre-application"}
        self.assert_token_refused("azp")

    def test_jeton_expire(self):
        self.provider.claims_override = {"exp": 1_000_000_000}
        self.assert_token_refused("exp")

    def test_jeton_pas_encore_valable(self):
        import time

        self.provider.claims_override = {"nbf": int(time.time()) + 3600}
        self.assert_token_refused("nbf")

    def test_jeton_emis_dans_le_futur(self):
        import time

        self.provider.claims_override = {"iat": int(time.time()) + 3600}
        self.assert_token_refused("iat")

    def test_jeton_trop_ancien(self):
        import time

        now = int(time.time())
        self.provider.claims_override = {"iat": now - 3600, "nbf": now - 3600}
        self.assert_token_refused("iat")

    def test_nonce_d_une_autre_tentative(self):
        # Jeton rejoué : émis pour une autre tentative (autre nonce).
        self.provider.claims_override = {"nonce": "nonce-d-une-autre-tentative"}
        self.assert_token_refused("nonce")

    def test_nonce_absent(self):
        self.provider.claims_override = {"nonce": None}
        self.assert_token_refused("nonce")

    def test_jeton_rejoue_d_une_tentative_precedente(self):
        captured = {}
        original = self.provider.id_token

        def capture(request):
            token = original(request)
            captured.setdefault("token", token)
            return token

        self.provider.id_token = capture
        self.full_login()
        self.client.logout()
        self.provider.token_override = captured["token"]
        self.provider.id_token = original
        self.assert_token_refused("nonce")

    def test_locataire_faux(self):
        self.provider.claims_override = {"tid": "99999999-0000-4000-8000-000000000000"}
        self.assert_token_refused("tid")

    def test_version_1(self):
        self.provider.claims_override = {"ver": "1.0"}
        self.assert_token_refused("ver")

    def test_compte_invite(self):
        self.provider.claims_override = {"idp": "https://sts.windows.net/99999999-0000-4000-8000-000000000000/"}
        self.assert_token_refused("guest")

    def test_compte_personnel(self):
        self.provider.claims_override = {"idp": "live.com"}
        self.assert_token_refused("guest")

    def test_acct_invite(self):
        self.provider.claims_override = {"acct": 1}
        self.assert_token_refused("guest")

    def test_acct_absent(self):
        # Revendication facultative « acct » non configurée dans l'inscription : refus fermé (rien ne prouve que le
        # compte n'est pas invité), avec un motif qui oriente le diagnostic.
        self.provider.claims_override = {"acct": None}
        self.assert_token_refused("acct")

    def test_idp_du_locataire_accepte(self):
        for idp in (self.provider.issuer, f"https://sts.windows.net/{TENANT_ID}/"):
            with self.subTest(idp=idp):
                self.client = Client()
                self.provider.claims_override = {"idp": idp, "acct": 0}
                response = self.full_login()
                self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_oid_absent(self):
        self.provider.claims_override = {"oid": None}
        self.assert_token_refused("oid")

    def test_oid_mal_forme(self):
        self.provider.claims_override = {"oid": "pas-un-guid"}
        self.assert_token_refused("oid")

    def test_alerte_plafonnee(self):
        self.provider.signing_key = "pirate"
        # Le plafond vaut par tranche de 10 minutes d'horloge : tranche figée, sinon des essais de part et d'autre
        # de 11 h 30 (par exemple) comptent dans deux tranches et le test échoue.
        window = security.window_start(RATE_WINDOW_SECONDS)
        with mock.patch.object(security, "_window_start", return_value=window):
            for _ in range(5):
                self.client = Client()
                self.full_login()
        self.assertEqual(len(events("oidc_token_invalid")), 3)
        self.assertEqual(len(events("login_failed")), 5)


class KeyRotationTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def test_nouvelle_cle_rechargee(self):
        self.full_login()
        self.client = Client()
        # Microsoft publie une nouvelle clé et signe avec elle.
        self.provider.jwks_keys = [jwk("principale"), jwk("rotation")]
        self.provider.signing_key = self.provider.kid = "rotation"
        with mock.patch.object(oidc, "_clock", return_value=oidc._clock() + oidc.JWKS_REFRESH_MIN_SECONDS + 1):
            response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_rechargement_limite(self):
        self.full_login()
        jwks_reads = [r for r in self.provider.requests if r[1].endswith("/keys")]
        self.assertEqual(len(jwks_reads), 1)
        self.provider.kid = "inconnue"
        for _ in range(3):
            self.client = Client()
            self.full_login()
        jwks_reads = [r for r in self.provider.requests if r[1].endswith("/keys")]
        self.assertEqual(len(jwks_reads), 1)  # pas de rechargement avant une minute

    def test_decouverte_en_cache(self):
        self.full_login()
        self.client = Client()
        self.full_login()
        reads = [r for r in self.provider.requests if r[1].endswith("openid-configuration")]
        self.assertEqual(len(reads), 1)


class ProviderFailureTests(OidcTestCase):
    """Fournisseur injoignable ou incohérent : refus clair, jamais d'erreur 500, comptes locaux non touchés."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def assert_start_refused(self, message, kind, detail_key, detail):
        response = self.start_login()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, message)
        self.assertNotIn("oidc_flows", self.client.session)
        event = events(kind)[-1]
        self.assertEqual(event.detail, {detail_key: detail})

    def test_decouverte_en_erreur(self):
        self.provider.status_override = {"openid-configuration": 500}
        self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "http_status")

    def test_disjoncteur_apres_une_panne(self):
        self.provider.status_override = {"openid-configuration": 500}
        self.start_login()
        self.provider.status_override = {}
        count = len(self.provider.requests)
        response = self.start_login()
        self.assertContains(response, escape(OIDC_UNAVAILABLE_MESSAGE))
        self.assertEqual(len(self.provider.requests), count)  # aucun échange pendant 30 s
        with mock.patch.object(oidc, "_clock", return_value=oidc._clock() + oidc.BREAKER_SECONDS + 1):
            self.assertEqual(self.start_login().status_code, 302)

    def test_redirection_non_suivie(self):
        self.provider.status_override = {"openid-configuration": 302}
        self.provider.headers_override = {"openid-configuration": {"Location": "https://pirate.example/"}}
        self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "redirect")

    def test_reponse_trop_grosse(self):
        self.provider.body_override = {"openid-configuration": b"{" + b" " * (oidc.MAX_DOCUMENT_BYTES + 10) + b"}"}
        self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "too_large")

    def test_reponse_illisible(self):
        self.provider.body_override = {"openid-configuration": b"<html>"}
        self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "bad_json")

    def test_emetteur_decouvert_different(self):
        self.provider.discovery_override = {"issuer": "https://login.microsoftonline.com/autre/v2.0"}
        self.assert_start_refused(OIDC_OUT_OF_SERVICE_MESSAGE, "oidc_config_error", "problem", "issuer_mismatch")

    def test_point_de_jeton_sur_un_autre_hote(self):
        self.provider.discovery_override = {"token_endpoint": "https://pirate.example/token"}
        self.assert_start_refused(OIDC_OUT_OF_SERVICE_MESSAGE, "oidc_config_error", "problem", "endpoint")

    def test_point_d_autorisation_en_http(self):
        self.provider.discovery_override = {
            "authorization_endpoint": f"http://login.microsoftonline.com:{self.provider.port}/authorize"
        }
        self.assert_start_refused(OIDC_OUT_OF_SERVICE_MESSAGE, "oidc_config_error", "problem", "endpoint")

    def test_pkce_s256_non_pris_en_charge(self):
        self.provider.discovery_override = {"code_challenge_methods_supported": ["plain"]}
        self.assert_start_refused(OIDC_OUT_OF_SERVICE_MESSAGE, "oidc_config_error", "problem", "endpoint")

    def test_delai_depasse(self):
        self.provider.delay = 1.0
        with mock.patch.object(oidc, "TIMEOUT", 0.3):
            self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "timeout")

    def test_serveur_au_compte_gouttes(self):
        # Chaque octet arrive avant le délai d'une lecture, mais l'échange entier dépasse le budget : il est coupé à
        # l'échéance (sinon le processus, qui sert aussi les familles, resterait bloqué jusqu'à ce que gunicorn le tue).
        import time

        self.provider.drip = 0.2
        with mock.patch.object(oidc, "ATTEMPT_BUDGET_SECONDS", 1.0):
            began = time.monotonic()
            self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "timeout")
            self.assertLess(time.monotonic() - began, 2.5)
        # Le disjoncteur est ouvert : la tentative suivante est refusée sans échange.
        count = len(self.provider.requests)
        self.start_login()
        self.assertEqual(len(self.provider.requests), count)

    def test_nom_introuvable(self):
        with mock.patch.object(oidc, "_resolve", side_effect=OSError("dns")):
            self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "dns")

    def test_port_ferme(self):
        # Adresse de bouclage où rien n'écoute : connexion refusée.
        with mock.patch.object(oidc, "_resolve", lambda host, port: [("127.0.0.2", port)]):
            self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "network")

    def test_adresse_suivante_essayee(self):
        # Première adresse injoignable (par exemple IPv6 sans route), seconde joignable : la connexion aboutit.
        addresses = lambda host, port: [("127.0.0.2", port), ("127.0.0.1", port)]  # noqa: E731
        with mock.patch.object(oidc, "_resolve", addresses):
            self.assertEqual(self.start_login().status_code, 302)

    def test_autorite_inconnue(self):
        from accounts.tests.oidc_provider import DATA

        with override_settings(RESCO_OIDC_CA_FILE=str(DATA / "other-server.pem")):
            self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "tls")

    def test_magasin_du_systeme_ne_connait_pas_l_autorite_de_test(self):
        with override_settings(RESCO_OIDC_CA_FILE=""):
            self.assert_start_refused(OIDC_UNAVAILABLE_MESSAGE, "oidc_unavailable", "cause", "tls")

    def test_point_de_jeton_en_panne_au_retour(self):
        start = self.start_login()
        self.provider.status_override = {"/token": 503}
        response = self.come_back(start)
        self.assertContains(response, escape(OIDC_UNAVAILABLE_MESSAGE))
        self.assertEqual(events("login_failed")[-1].detail["reason"], "oidc_unavailable")
        self.assert_not_logged_in()

    def test_secret_client_refuse(self):
        start = self.start_login()
        with override_settings(RESCO_OIDC_CLIENT_SECRET="secret-expire"):
            response = self.come_back(start)
        self.assertContains(response, escape(OIDC_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(events("oidc_config_error")[-1].detail, {"problem": "invalid_client"})

    def test_aucune_erreur_500_si_le_module_echoue(self):
        start = self.start_login()
        with mock.patch.object(oidc, "_verify_id_token", side_effect=RuntimeError("bogue")):
            response = self.come_back(start)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(OIDC_UNAVAILABLE_MESSAGE))

    def test_configuration_fautive_ferme_la_fonction(self):
        with override_settings(RESCO_OIDC_CLIENT_ID=""):
            response = self.start_login()
        self.assertContains(response, escape(OIDC_OUT_OF_SERVICE_MESSAGE))
        self.assertEqual(self.provider.requests, [])

    def test_les_comptes_locaux_ne_sont_pas_touches(self):
        from accounts.tests.helpers import PASSWORD, make_agent

        local = make_agent()
        self.provider.status_override = {"openid-configuration": 500}
        self.start_login()
        response = self.client.post(reverse("accounts:login"), {"email": local.email, "password": PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)


class ActivationTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider, with_mfa=False)

    def activation_url(self, user=None):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        user = user or self.agent
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        return reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(user)}
        )

    def test_page_d_activation(self):
        response = self.client.get(self.activation_url())
        self.assertContains(response, "Continuer avec Microsoft")
        self.assertContains(response, self.agent.full_name)

    def test_parcours_complet(self):
        start = self.client.post(self.activation_url())
        self.assertEqual(start.status_code, 302)
        response = self.come_back(start)
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assert_not_logged_in()
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        secret = self.client.session["pre_mfa_secret"]
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.has_mfa)
        self.assert_logged_in(self.agent)

    def test_le_lien_meurt_apres_l_activation(self):
        url = self.activation_url()
        start = self.client.post(url)
        self.come_back(start)
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.client.session["pre_mfa_secret"]
        with clock_at():
            self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        page = Client().get(url)
        self.assertContains(page, "plus valable")
        self.assertContains(page, "Connexion avec le compte Microsoft")

    def test_un_autre_compte_microsoft_est_refuse(self):
        start = self.client.post(self.activation_url())
        self.provider.oid = "12345678-1234-4234-8234-123456789012"  # un collègue, par une erreur de saisie
        response = self.come_back(start)
        self.assertContains(response, escape(OIDC_MISMATCH_MESSAGE))
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        event = events("oidc_identity_mismatch")[-1]
        self.assertEqual(event.user_id, self.agent.pk)
        self.assertEqual(set(event.detail), {"expected", "received"})
        self.assertTrue(all(len(value) <= 14 for value in event.detail.values()))
        self.assertRedirects(
            self.client.get(reverse("accounts:mfa_setup")), reverse("accounts:login"), fetch_redirect_response=False
        )

    def test_lien_forge(self):
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        url = reverse("accounts:oidc_activation", kwargs={"uidb64": uid, "token": "abc-0123456789abcdef"})
        self.assertContains(self.client.get(url), "plus valable")

    def test_lien_d_invitation_locale_inerte_pour_un_compte_microsoft(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        url = reverse(
            "accounts:invitation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(self.agent)}
        )
        self.assertContains(self.client.get(url), "plus valable")

    def test_lien_d_un_compte_local_inerte(self):
        from accounts.tests.helpers import make_invited_user

        local = make_invited_user()
        self.assertContains(self.client.get(self.activation_url(local)), "plus valable")

    def test_double_authentification_activee_entre_temps(self):
        url = self.activation_url()
        start = self.client.post(url)
        self.agent.totp_secret = "JBSWY3DPEHPK3PXP"
        from core import timeutils

        self.agent.totp_confirmed_at = timeutils.now()
        self.agent.save(update_fields=["totp_secret", "totp_confirmed_at"])
        response = self.come_back(start)
        self.assertContains(response, "plus valable")
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_la_dispense_ne_s_applique_pas_a_l_activation(self):
        import time

        self.provider.claims_override = {"amr": ["pwd", "mfa"], "auth_time": int(time.time())}
        with override_settings(RESCO_OIDC_TRUST_MFA="amr"):
            start = self.client.post(self.activation_url())
            response = self.come_back(start)
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assert_not_logged_in()

    def test_limite_par_compte(self):
        url = self.activation_url()
        for _ in range(10):
            self.client.post(url)
        self.assertEqual(self.client.post(url).status_code, 429)


class TrustMfaTests(OidcTestCase):
    """RESCO_OIDC_TRUST_MFA : la dispense du code n'existe que si l'option est réglée ET que le jeton prouve un MFA
    de cette connexion."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)
        import time

        self.now = int(time.time())

    def test_par_defaut_le_code_est_toujours_demande(self):
        self.provider.claims_override = {"amr": ["pwd", "mfa"], "acrs": ["c1"], "auth_time": self.now}
        response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assert_not_logged_in()
        self.assertEqual(query_of(self.start_login()["Location"])["prompt"], "select_account")

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_amr_mfa_dispense_du_code(self):
        self.provider.claims_override = {"amr": ["pwd", "mfa"], "auth_time": self.now}
        start = self.start_login()
        params = query_of(start["Location"])
        self.assertEqual(params["prompt"], "login")
        self.assertEqual(params["max_age"], "600")
        response = self.come_back(start)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent)
        self.assertEqual(events("login_password_ok")[-1].detail["mfa_trusted"], True)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_amr_sans_mfa(self):
        self.provider.claims_override = {"amr": ["pwd"], "auth_time": self.now}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assert_not_logged_in()

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_amr_absent(self):
        self.provider.claims_override = {"auth_time": self.now}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_amr_mal_forme(self):
        self.provider.claims_override = {"amr": "mfa", "auth_time": self.now}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_mfa_ancien_de_la_session_microsoft(self):
        self.provider.claims_override = {"amr": ["pwd", "mfa"], "auth_time": self.now - 3600}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_auth_time_absent(self):
        self.provider.claims_override = {"amr": ["pwd", "mfa"], "auth_time": None}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="acrs:c1")
    def test_acrs(self):
        start = self.start_login()
        claims = json.loads(query_of(start["Location"])["claims"])
        self.assertEqual(claims, {"id_token": {"acrs": {"essential": True, "value": "c1"}}})
        self.provider.claims_override = {"acrs": ["c1"], "amr": ["pwd", "mfa"], "auth_time": self.now}
        response = self.come_back(start)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="acrs:c1")
    def test_acrs_sans_amr_mfa(self):
        # Stratégie d'accès conditionnel désactivée ou en « rapport seulement » : « acrs » peut être émise sans MFA.
        self.provider.claims_override = {"acrs": ["c1"], "amr": ["pwd"], "auth_time": self.now}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="acrs:c1")
    def test_acrs_autre_contexte(self):
        self.provider.claims_override = {"acrs": ["c2"], "amr": ["mfa"], "auth_time": self.now}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    @override_settings(RESCO_OIDC_TRUST_MFA="oui")
    def test_valeur_inconnue_ignoree(self):
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": self.now}
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertTrue(oidc.trust_mfa_problem())

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_la_dispense_ne_leve_pas_un_verrou(self):
        import datetime as dt

        from core import timeutils

        self.agent.locked_until = timeutils.now() + dt.timedelta(minutes=5)
        self.agent.save(update_fields=["locked_until"])
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": self.now}
        self.full_login()
        self.assert_not_logged_in()

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_la_signature_reste_verifiee(self):
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": self.now}
        self.provider.signing_key = "pirate"
        self.full_login()
        self.assert_not_logged_in()


class GenericProviderTests(OidcTestCase):
    """Fournisseur autre qu'Entra ID (non recetté) : identifiant épinglé = empreinte de l'émetteur et du « sub »."""

    provider_host = "op.resco.test"
    provider_tenant = ""

    def test_connexion_par_sub(self):
        agent = make_oidc_agent(self.provider)
        self.assertTrue(agent.external_id.startswith("sub:"))
        response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_autre_sub(self):
        make_oidc_agent(self.provider)
        self.provider.sub = "autre-sujet"
        self.assertContains(self.full_login(), escape(OIDC_NOT_LINKED_MESSAGE))

    def test_saisie_de_l_administrateur(self):
        self.assertEqual(oidc.external_id_from_input(self.provider.sub), self.provider.external_id())


class SecretsNeverLeakTests(OidcTestCase):
    def test_ni_code_ni_jeton_ni_secret_dans_le_journal(self):
        agent = make_oidc_agent(self.provider)
        captured = {}
        original = self.provider.id_token

        def capture(request):
            captured["token"] = original(request)
            return captured["token"]

        self.provider.id_token = capture
        with self.assertLogs("resco.security", level="INFO") as logs:
            start = self.start_login()
            url = self.callback_url(start)
            self.client.get(path_of(url))
            self.provider.signing_key = "pirate"
            self.client = Client()
            self.full_login()
        code = query_of(url)["code"]
        state = query_of(url)["state"]
        text = "\n".join(logs.output) + json.dumps([e.detail for e in SecurityEvent.objects.all()])
        for secret in (CLIENT_SECRET, code, state, captured["token"], agent.external_id, "Agent de test"):
            self.assertNotIn(secret, text)

    def test_le_secret_n_est_jamais_dans_une_page(self):
        response = self.start_login()
        self.assertNotIn(CLIENT_SECRET, response["Location"])
        self.assertNotIn(CLIENT_SECRET.encode(), self.client.get(reverse("accounts:oidc_login")).content)

    def test_masque_dans_les_journaux_de_l_application(self):
        from core import logging as resco_logging

        masked = resco_logging.mask("GET /gestion/connexion-oidc/retour?code=SECRETCODE&state=ETAT HTTP/1.1")
        self.assertNotIn("SECRETCODE", masked)
        self.assertNotIn("ETAT", masked)


class ProxyTests(OidcTestCase):
    """RESCO_OIDC_PROXY : tunnel CONNECT, TLS vérifié de bout en bout avec le fournisseur."""

    def setUp(self):
        super().setUp()
        import socket
        import threading

        self.tunnels = []
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.addCleanup(self.listener.close)
        provider_port = self.provider.port
        tunnels = self.tunnels

        def relay(src, dst):
            try:
                while data := src.recv(65536):
                    dst.sendall(data)
            except OSError:
                pass
            finally:
                for s in (src, dst):
                    try:
                        s.close()
                    except OSError:
                        pass

        def serve():
            while True:
                try:
                    client, _ = self.listener.accept()
                except OSError:
                    return
                request = b""
                while b"\r\n\r\n" not in request:
                    chunk = client.recv(1024)
                    if not chunk:
                        break
                    request += chunk
                tunnels.append(request.split(b"\r\n", 1)[0].decode())
                upstream = socket.create_connection(("127.0.0.1", provider_port))
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                threading.Thread(target=relay, args=(client, upstream), daemon=True).start()
                threading.Thread(target=relay, args=(upstream, client), daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
        self.proxy_port = self.listener.getsockname()[1]
        # Avec un proxy, seul le nom du proxy est résolu par l'application.
        resolved = []
        patcher = mock.patch.object(oidc, "_resolve", lambda host, port: resolved.append(host) or [("127.0.0.1", port)])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.resolved = resolved

    def test_connexion_par_le_proxy(self):
        agent = make_oidc_agent(self.provider)
        with override_settings(RESCO_OIDC_PROXY=f"http://proxy.resco.test:{self.proxy_port}"):
            response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertTrue(self.tunnels)
        self.assertTrue(
            all(line == f"CONNECT login.microsoftonline.com:{self.provider.port} HTTP/1.1" for line in self.tunnels)
        )
        self.assertEqual(set(self.resolved), {"proxy.resco.test"})
        self.assertTrue(agent.pk)

    def test_proxy_mal_ecrit_ferme_la_fonction(self):
        for value in ("proxy:3128", "https://proxy:3128", "http://user:pw@proxy:3128", "http://proxy"):
            with self.subTest(value=value), override_settings(RESCO_OIDC_PROXY=value):
                self.assertTrue(oidc.config_problems())


class KeyMaterialSanityTests(OidcTestCase):
    def test_cles_de_test(self):
        for key in KEYS.values():
            self.assertEqual(key["e"], 65537)
        token = make_jwt({"alg": "RS256", "kid": "principale"}, {"a": 1}, KEYS["principale"])
        header, claims, signature = token.split(".")
        key = KEYS["principale"]
        self.assertTrue(
            oidc.rsa_pkcs1_sha256_verify(
                key["n"], key["e"], f"{header}.{claims}".encode(), oidc._b64url_decode(signature)
            )
        )


class AuthenticatedVisitorTests(OidcTestCase):
    def test_un_agent_connecte_est_renvoye_vers_l_accueil(self):
        agent = make_oidc_agent(self.provider)
        self.full_login()
        with clock_at():
            self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(agent)})
        self.assertRedirects(
            self.client.get(reverse("accounts:oidc_login")), reverse("staff:home"), fetch_redirect_response=False
        )
        self.assertRedirects(
            self.client.get(reverse("accounts:oidc_callback")), reverse("staff:home"), fetch_redirect_response=False
        )


class StaffUserIsNotTouchedTests(OidcTestCase):
    def test_aucune_donnee_microsoft_enregistree(self):
        agent = make_oidc_agent(self.provider)
        before = StaffUser.objects.filter(pk=agent.pk).values().get()
        self.full_login()
        after = StaffUser.objects.filter(pk=agent.pk).values().get()
        self.assertEqual(before, after)
        self.assertNotIn("Agent de test", json.dumps([str(v) for v in after.values()]))
