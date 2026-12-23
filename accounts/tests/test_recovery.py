"""Codes de secours de la double authentification (limite n° 5) : accounts/recovery.py, accounts/views_security.py.

- CodeTests : 10 codes distincts, format, empreintes seules en base (liées au compte et à la clé du serveur),
  saisie tolérante, consommation unique, régénération qui remplace tout ;
- ConcurrentConsumeTests : deux requêtes simultanées avec le même code, une seule gagne ;
- LocalLoginTests : page « Connexion avec un code de secours » (compte local) : étape intermédiaire exigée,
  connexion, journal, e-mail, codes restants ; échecs comptés comme ceux du code TOTP (verrouillage, limites) ;
- EnrollmentTests : codes générés à l'activation, montrés UNE fois sur la page « Codes de secours » (imprimable seule) ;
- RecoveryCodesPageTests : page « Codes de secours » : réservée aux agents connectés, nombre restant, régénération
  seulement après un code TOTP valable (et non rejoué) ;
- ResetTests : la réinitialisation de la double authentification par un administrateur supprime les codes.
"""

import re
import threading
from unittest import mock

from django.conf import settings
from django.db import connection
from django.test import Client, TransactionTestCase
from django.urls import reverse
from django.utils.html import escape

from accounts import recovery, services
from accounts.authentication import FAILURES_PER_LEVEL, FIRST_ADMIN_ENROLLMENT_HOURS, open_password_enrollment
from accounts.context_processors import pending_recovery_codes
from accounts.forms import TOO_MANY_ATTEMPTS_MESSAGE
from accounts.tests.helpers import (
    FIXED_TIME,
    PASSWORD,
    AccountsTestCase,
    clock_at,
    code_for,
    make_agent,
    make_invited_user,
    messages_of,
)
from accounts.views import MFA_USER_LIMIT
from accounts.views_security import BAD_RECOVERY_CODE_MESSAGE
from core import totp_key
from core.models import OutboundEmail, StaffRecoveryCode, StaffUser

RECOVERY_URL = "/gestion/double-authentification/secours"
CODES_URL = "/gestion/codes-de-secours"


class CodeTests(AccountsTestCase):
    def test_dix_codes_distincts_bien_formes(self):
        codes = recovery.generate(self.user)
        self.assertEqual(len(codes), 10)
        self.assertEqual(len(set(codes)), 10)
        for code in codes:
            self.assertRegex(code, r"^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{5}-[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{5}$")
        self.assertEqual(recovery.remaining(self.user), 10)

    def test_seules_les_empreintes_sont_en_base(self):
        codes = recovery.generate(self.user)
        with connection.cursor() as cursor:
            cursor.execute("SELECT code_hash, key_id FROM core_staffrecoverycode WHERE user_id = %s", [self.user.pk])
            rows = cursor.fetchall()
        stored = " ".join(value for row in rows for value in row)
        for code in codes:
            self.assertNotIn(code, stored)
            self.assertNotIn(code.replace("-", ""), stored)
        self.assertEqual({row[1] for row in rows}, {totp_key.key_id(totp_key.current_key())})

    def test_empreinte_liee_au_compte(self):
        """Le code d'un agent ne sert pas pour un autre, même si sa ligne était recopiée."""
        other = make_agent()
        code = recovery.generate(self.user)[0]
        StaffRecoveryCode.objects.filter(user=self.user).update(user=other)
        self.assertEqual(recovery.consume(other, code), recovery.INVALID)

    def test_empreinte_liee_a_la_cle_du_serveur(self):
        """Sans la clé (copie de la base seule), l'empreinte ne se recalcule pas : une autre clé ne la retrouve pas."""
        code = recovery.generate(self.user)[0]
        with self.settings(RESCO_TOTP_KEY="une-tout-autre-cle-" + "z" * 40, RESCO_TOTP_OLD_KEYS=[]):
            self.assertEqual(recovery.consume(self.user, code), recovery.INVALID)
        self.assertEqual(recovery.consume(self.user, code), recovery.OK)

    def test_codes_d_une_ancienne_cle_valables_pendant_la_rotation(self):
        old_key = totp_key.current_key()
        code = recovery.generate(self.user)[0]
        with self.settings(RESCO_TOTP_KEY="nouvelle-cle-" + "n" * 40, RESCO_TOTP_OLD_KEYS=[old_key]):
            self.assertEqual(recovery.codes_under_old_keys(), 10)
            self.assertEqual(recovery.consume(self.user, code), recovery.OK)

    def test_saisie_tolerante(self):
        code = recovery.generate(self.user)[0]
        typed = " " + code.lower().replace("-", " - ") + " "
        self.assertEqual(recovery.consume(self.user, typed), recovery.OK)

    def test_usage_unique(self):
        code = recovery.generate(self.user)[0]
        self.assertEqual(recovery.consume(self.user, code), recovery.OK)
        self.assertEqual(recovery.consume(self.user, code), recovery.REPLAY)
        self.assertEqual(recovery.remaining(self.user), 9)

    def test_code_faux_ou_mal_forme(self):
        recovery.generate(self.user)
        for value in ("AAAAA-AAAAA", "ABC", "", None, "ABCDE-FGHJ0", "ABCDE-FGHJKL"):
            with self.subTest(value=value):
                self.assertEqual(recovery.consume(self.user, value), recovery.INVALID)

    def test_regeneration_remplace_tous_les_anciens(self):
        old = recovery.generate(self.user)
        recovery.consume(self.user, old[0])
        new = recovery.generate(self.user)
        self.assertEqual(recovery.remaining(self.user), 10)
        self.assertEqual(recovery.consume(self.user, old[1]), recovery.INVALID)
        self.assertEqual(recovery.consume(self.user, new[0]), recovery.OK)


class ConcurrentConsumeTests(TransactionTestCase):
    """Deux requêtes présentent le même code au même instant : une seule gagne (UPDATE conditionnel)."""

    def test_une_seule_requete_gagne(self):
        user = make_agent()
        for _ in range(5):
            code = recovery.generate(user)[0]
            barrier = threading.Barrier(2)
            results = []

            def attempt(barrier=barrier, results=results, code=code):
                try:
                    barrier.wait()
                    results.append(recovery.consume(user, code))
                finally:
                    connection.close()

            threads = [threading.Thread(target=attempt) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(sorted(results), [recovery.OK, recovery.REPLAY])

    def test_lecture_puis_ecriture_ne_suffirait_pas(self):
        """Garde-fou : la consommation tient en UNE écriture conditionnelle, sans lecture préalable du code."""
        user = make_agent()
        code = recovery.generate(user)[0]
        with mock.patch.object(StaffRecoveryCode.objects, "get", side_effect=AssertionError("lecture préalable")):
            self.assertEqual(recovery.consume(user, code), recovery.OK)


class LocalLoginTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.codes = recovery.generate(self.user)

    def start(self, client=None):
        response = self.post_password(client=client)
        self.assertEqual(response.status_code, 302)

    def post_recovery(self, code, client=None):
        return (client or self.client).post(RECOVERY_URL, {"recovery_code": code})

    def test_lien_depuis_la_page_du_code(self):
        self.start()
        response = self.client.get(reverse("accounts:mfa_verify"))
        self.assertContains(response, f'href="{RECOVERY_URL}"')

    def test_page_reservee_a_l_etape_intermediaire(self):
        response = self.client.get(RECOVERY_URL)
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        response = self.post_recovery(self.codes[0])
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertEqual(recovery.remaining(self.user), 10)

    def test_compte_sans_double_authentification_renvoye_vers_l_activation(self):
        user = make_agent(with_mfa=False)
        self.post_password(email=user.email)
        response = self.client.get(RECOVERY_URL)
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)

    def test_page_accessible(self):
        self.start()
        response = self.client.get(RECOVERY_URL)
        html = response.content.decode()
        self.assertIn('<label for="id_recovery_code">Code de secours</label>', html)
        self.assertIn('autocomplete="off"', html)
        self.assertIn('aria-describedby="aide-recovery_code"', html)

    def test_connexion_reussie(self):
        self.start()
        response = self.post_recovery(self.codes[3].lower())
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertTrue(self.is_mfa_verified())
        self.assertEqual(recovery.remaining(self.user), 9)
        event = self.events("recovery_code_used").get()
        self.assertEqual((event.user, event.detail["remaining"]), (self.user, 9))
        self.assertEqual(self.events("login_success").count(), 1)
        email = OutboundEmail.objects.get(kind="staff_recovery_code_used")
        self.assertEqual(email.to_address, self.user.email)
        self.assertIn("Il vous reste 9 codes de secours", email.body_text)
        self.assertIn("prévenez IMMÉDIATEMENT votre administrateur", email.body_text)
        self.assertNotIn(self.codes[3], email.body_text)
        self.assertTrue(any("Il vous reste 9" in text for text in messages_of(response)))

    def test_peu_de_codes_restants_avertissement(self):
        for code in self.codes[:8]:
            recovery.consume(self.user, code)
        self.start()
        response = self.post_recovery(self.codes[8])
        self.assertTrue(any("ne vous reste que 1" in text for text in messages_of(response)))

    def test_code_deja_utilise_refuse(self):
        recovery.consume(self.user, self.codes[0])
        self.start()
        response = self.post_recovery(self.codes[0])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(BAD_RECOVERY_CODE_MESSAGE))
        self.assertFalse(self.is_authenticated())
        self.assertEqual(self.events("mfa_replay").get().detail, {"method": "recovery_code"})

    def test_code_faux_compte_comme_un_code_totp_faux(self):
        self.start()
        response = self.post_recovery("AAAAA-AAAAA")
        self.assertContains(response, escape(BAD_RECOVERY_CODE_MESSAGE))
        self.assertContains(response, 'aria-describedby="aide-recovery_code erreur-recovery_code"')
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).failed_logins, 1)
        self.assertEqual(self.events("mfa_failed").get().detail, {"method": "recovery_code"})
        self.assertFalse(OutboundEmail.objects.filter(kind="staff_recovery_code_used").exists())

    def test_cinq_echecs_verrouillent_le_compte(self):
        self.start()
        for _ in range(FAILURES_PER_LEVEL - 1):
            self.post_recovery("AAAAA-AAAAA")
        response = self.post_recovery("AAAAA-AAAAA")
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertIn(TOO_MANY_ATTEMPTS_MESSAGE, messages_of(response))
        self.assertIsNotNone(StaffUser.objects.get(pk=self.user.pk).locked_until)
        self.assertEqual(self.events("account_locked").count(), 1)

    def test_compte_verrouille_le_bon_code_ne_passe_pas(self):
        self.start()
        StaffUser.objects.filter(pk=self.user.pk).update(locked_until="2100-01-01T00:00:00Z")
        response = self.post_recovery(self.codes[0])
        self.assertEqual(response.status_code, 429)
        self.assertEqual(recovery.remaining(self.user), 10)

    def test_meme_limite_de_debit_que_le_code_totp(self):
        """Le compteur par compte est PARTAGÉ avec la page du code TOTP : alterner les deux pages n'aide pas."""
        self.start()
        # Formulaires vides : comptés par la limite de débit, sans échec ni verrouillage.
        for _ in range(MFA_USER_LIMIT // 2):
            self.client.post(reverse("accounts:mfa_verify"), {})
            self.client.post(RECOVERY_URL, {})
        response = self.post_recovery(self.codes[0])
        self.assertEqual(response.status_code, 429)
        self.assertEqual(recovery.remaining(self.user), 10)


class EnrollmentTests(AccountsTestCase):
    def test_codes_generes_a_l_activation_et_montres_une_fois(self):
        """Constat d'audit : les codes s'affichaient en tête de l'agenda, avec « imprimez cette page » (les noms des
        élèves partaient à l'impression), et disparaissaient au moindre clic. Ils ont maintenant leur propre page,
        avec « J'ai noté mes codes, continuer » vers la page demandée au départ, et une impression des seuls codes."""
        user = make_invited_user()
        user.set_password(PASSWORD)
        user.save()
        open_password_enrollment(user, FIRST_ADMIN_ENROLLMENT_HOURS)  # compte préparé sur le serveur
        self.client.post(
            reverse("accounts:login"), {"email": user.email, "password": PASSWORD, "suite": "/gestion/reservations"}
        )
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.client.session["pre_mfa_secret"]
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(
            response, reverse("accounts:recovery_codes") + "?suite=/gestion/reservations", fetch_redirect_response=False
        )
        self.assertEqual(recovery.remaining(user), 10)
        self.assertEqual(self.events("recovery_codes_generated").get().detail, {"reason": "enrollment"})
        # En session : chiffrés avec la clé du serveur, jamais en clair.
        self.assertTrue(self.client.session["recovery_codes_pending"].startswith("t1:"))
        first = self.client.get(response["Location"])
        self.assertEqual(first.status_code, 200)
        self.assertContains(first, "Notez vos codes de secours")
        self.assertContains(first, "La double authentification est activée")
        self.assertContains(first, "J'ai noté mes codes, continuer")
        self.assertContains(first, 'href="/gestion/reservations"')
        self.assertContains(first, 'data-action="print-codes"')
        self.assertContains(first, "codes-only-print")  # feuille d'impression : les codes seuls
        self.assertContains(first, user.email)
        self.assertNotContains(first, "imprimez cette page")
        shown = re.findall(r"<code>([^<]+)</code>", first.content.decode())
        self.assertEqual(len(shown), 10)
        self.assertEqual(recovery.consume(user, shown[0]), recovery.OK)  # ce sont bien les codes enregistrés
        second = self.client.get(reverse("staff:agenda"))
        self.assertNotContains(second, "Notez vos codes de secours")
        self.assertNotIn("recovery_codes_pending", self.client.session)

    def test_feuille_d_impression_limitee_aux_codes(self):
        css = (settings.BASE_DIR / "accounts/static/accounts/accounts.css").read_text(encoding="utf-8")
        block = css[css.index("@media print") :]
        for hidden in (".side-nav", ".site-header", ".internal-heading", ".button-row"):
            self.assertIn(f".codes-only-print {hidden}", block)

    def test_les_codes_ne_sont_retires_que_s_ils_sont_affiches(self):
        """Le processeur de contexte ne retire rien : seul le gabarit qui affiche les codes les consomme."""
        self.force_agent_session(self.client)
        request = mock.Mock(session=self.client.session)
        recovery.remember_new_codes(request, ["ABCDE-FGHJK"])
        context = pending_recovery_codes(request)
        self.assertTrue(recovery.has_pending(request))
        self.assertEqual(context["pending_recovery_codes"](), ["ABCDE-FGHJK"])
        self.assertFalse(recovery.has_pending(request))
        self.assertIsNone(context["pending_recovery_codes"]())


class RecoveryCodesPageTests(AccountsTestCase):
    def test_reservee_aux_agents_connectes(self):
        response = self.client.get(CODES_URL)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])
        self.post_password()  # étape intermédiaire seulement
        self.assertEqual(self.client.get(CODES_URL).status_code, 302)

    def test_lien_dans_l_en_tete_de_l_espace_agents(self):
        self.force_agent_session(self.client)
        response = self.client.get(reverse("staff:agenda"))
        self.assertContains(response, f'href="{CODES_URL}"')
        # Audit ux-agents#10 : le lien a un texte visible (menu « Mon compte ») au lieu d'une icône seule.
        self.assertContains(response, "<span>Mes codes de secours</span>")

    def test_etat_sans_codes_puis_codes_restants(self):
        self.force_agent_session(self.client)
        self.assertContains(self.client.get(CODES_URL), "Vous n'avez pas encore de codes de secours")
        codes = recovery.generate(self.user)
        self.assertContains(self.client.get(CODES_URL), "Il vous reste 10")
        for code in codes[:8]:
            recovery.consume(self.user, code)
        self.assertContains(self.client.get(CODES_URL), "Il ne vous reste que 2")

    def test_regeneration_apres_un_code_totp_valable(self):
        old = recovery.generate(self.user)
        self.force_agent_session(self.client)
        with clock_at():
            response = self.client.post(CODES_URL, {"code": code_for(self.user)})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vos nouveaux codes de secours")
        self.assertEqual(response.content.decode().count("<code>"), 10)
        self.assertEqual(recovery.consume(self.user, old[0]), recovery.INVALID)
        self.assertEqual(self.events("recovery_codes_generated").get().detail, {"reason": "regenerated"})
        self.assertEqual(response["Cache-Control"].count("no-store") >= 1, True)

    def test_regeneration_refusee_sans_code_valable(self):
        old = recovery.generate(self.user)
        self.force_agent_session(self.client)
        with clock_at():
            response = self.client.post(CODES_URL, {"code": "000000"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<code>")
        self.assertEqual(recovery.consume(self.user, old[0]), recovery.OK)  # anciens codes intacts
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).failed_logins, 1)
        self.assertEqual(self.events("mfa_failed").get().detail, {"context": "recovery_codes"})

    def test_regeneration_refusee_avec_un_code_deja_utilise(self):
        """Une session volée ne suffit pas, même avec un code vu par-dessus l'épaule et déjà saisi."""
        self.full_login()
        with clock_at():
            response = self.client.post(CODES_URL, {"code": code_for(self.user, FIXED_TIME)})
        self.assertNotContains(response, "<code>")
        self.assertEqual(self.events("mfa_replay").count(), 1)

    def test_limite_de_debit(self):
        self.force_agent_session(self.client)
        with clock_at():
            for _ in range(MFA_USER_LIMIT):
                self.client.post(CODES_URL, {"code": "abc"})
            StaffUser.objects.filter(pk=self.user.pk).update(failed_logins=0, locked_until=None)
            response = self.client.post(CODES_URL, {"code": code_for(self.user)})
        self.assertEqual(response.status_code, 429)
        self.assertFalse(recovery.has_codes(self.user))


class ResetTests(AccountsTestCase):
    def test_reinitialisation_par_l_administrateur_supprime_les_codes(self):
        recovery.generate(self.user)
        services.reset_mfa(self.user)
        self.assertFalse(recovery.has_codes(self.user))
        self.assertEqual(self.events("mfa_reset").get().detail["recovery_codes_deleted"], 10)

    def test_commande_resetmfa_supprime_les_codes(self):
        from django.core.management import call_command

        recovery.generate(self.user)
        call_command("resetmfa", email=self.user.email, stdout=mock.Mock())
        self.assertFalse(recovery.has_codes(self.user))

    def test_fiche_du_compte_affiche_le_nombre_restant(self):
        admin = make_agent(role=StaffUser.Role.ADMIN)
        client = self.force_agent_session(Client(), admin)
        codes = recovery.generate(self.user)
        recovery.consume(self.user, codes[0])
        response = client.get(reverse("administration:user_edit", args=[self.user.pk]))
        self.assertContains(response, "<dt>Codes de secours</dt><dd>9&nbsp;utilisables</dd>", html=False)

    def test_fiche_d_un_compte_sans_codes(self):
        admin = make_agent(role=StaffUser.Role.ADMIN)
        client = self.force_agent_session(Client(), admin)
        response = client.get(reverse("administration:user_edit", args=[self.user.pk]))
        self.assertContains(response, "<dt>Codes de secours</dt><dd>Aucun (jamais générés)</dd>", html=False)

    def test_plus_aucun_code_message_clair(self):
        codes = recovery.generate(self.user)
        for code in codes:
            recovery.consume(self.user, code)
        self.force_agent_session(self.client)
        self.assertContains(self.client.get(CODES_URL), "Vous n'avez plus aucun code de secours utilisable")

