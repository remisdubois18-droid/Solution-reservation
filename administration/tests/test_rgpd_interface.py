"""Pages « Données personnelles (RGPD) » et « Journal des consultations » (administration/views_rgpd.py).

Limites n° 7 et 8 de docs/securite/mesures.md : effacement et extrait depuis l'interface, double authentification
récente, reçu sans donnée personnelle, journal des consultations consultable et exportable.
"""

import datetime as dt
import json

from django.test import Client, TestCase
from django.urls import reverse

from accounts import recent_proof, totp
from administration.tests.admin_helpers import inspect, login
from core import timeutils
from core.middleware import SESSION_LOGIN_AT
from core.models import (
    BlockedEmail,
    Booking,
    BookingEvent,
    BulkCancellation,
    DataAccessLog,
    OutboundEmail,
    PersonalLink,
    PrivacyRequest,
    SecurityEvent,
    StaffUser,
)
from core.services import tokens
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services

Role = StaffUser.Role
EMAIL = "secret-famille@example.invalid"
SECRETS = ("Secretnom", "Secretprenom", EMAIL, "0611223344")
SECRET = "JBSWY3DPEHPK3PXP"


def url(name, **kwargs):
    return reverse(f"administration:{name}", kwargs=kwargs or None)


class RgpdTestCase(TestCase):
    def setUp(self):
        self.teacher = make_teacher(name="Alice Professeure", windows=((1, "09:00", "18:00"),))
        self.past = make_booking(
            self.teacher,
            timeutils.now() - dt.timedelta(days=10),
            student_last_name="Secretnom",
            student_first_name="Secretprenom",
            email=EMAIL,
            phone="0611223344",
            status=Booking.Status.ATTENDED,
        )
        self.future = make_booking(
            self.teacher,
            next_weekday(1, hour=10),
            student_last_name="Secretnom",
            student_first_name="Secretprenom",
            email=EMAIL,
        )
        self.other = make_booking(self.teacher, next_weekday(1, hour=11), email="autre@example.invalid")
        self.admin = make_user(Role.ADMIN, contacts="all", totp_secret=SECRET, totp_confirmed_at=timeutils.now())
        login(self.client, self.admin)
        self.prove(minutes_ago=1)

    # --- Aides -------------------------------------------------------------------------

    def prove(self, minutes_ago):
        """Dernière preuve de double authentification de la session, il y a `minutes_ago` minutes."""
        session = self.client.session
        session[SESSION_LOGIN_AT] = int(timeutils.now().timestamp()) - minutes_ago * 60
        session.pop(recent_proof.SESSION_KEY, None)
        session.save()

    def search(self, **data):
        return self.client.post(url("rgpd"), data)

    def fingerprint(self, **criterion):
        return self.search(**criterion).context["fingerprint"]

    def erase(self, criterion=None, **fields):
        criterion = criterion or {"email": EMAIL}
        data = {f"effacement-{key}": value for key, value in criterion.items()}
        data["fingerprint"] = self.fingerprint(**criterion)
        values = {"request_number": "DPO-2026-014", "confirm": "on", "upcoming": "silent", **fields}
        data.update({f"effacement-{key}": value for key, value in values.items() if value is not None})
        return self.client.post(url("rgpd_erase"), data)

    def extract(self, output="page", criterion=None, **fields):
        criterion = criterion or {"email": EMAIL}
        data = {f"extrait-{key}": value for key, value in criterion.items()}
        values = {"request_number": "DPO-2026-015", "output": output, **fields}
        data.update({f"extrait-{key}": value for key, value in values.items() if value is not None})
        return self.client.post(url("rgpd_extract"), data)

    def anonymized(self, booking):
        booking.refresh_from_db()
        return booking.anonymized_at is not None

    def current_code(self):
        return totp.current_code(SECRET)


class DroitsTests(RgpdTestCase):
    def test_reserve_aux_administrateurs_ayant_toutes_les_coordonnees(self):
        for role, contacts in ((Role.ADMIN, "own"), (Role.ADMIN, "none"), (Role.MANAGER, "all"), (Role.READER, "all")):
            client = Client()
            login(client, make_user(role, contacts=contacts))
            for name in ("rgpd",):
                self.assertEqual(client.get(url(name)).status_code, 403, (role, contacts))
            response = client.post(url("rgpd"), {"email": EMAIL})
            self.assertEqual(response.status_code, 403, (role, contacts))
            self.assertNotIn("Secretnom", response.content.decode())
            response = client.post(url("rgpd_erase"), {"effacement-email": EMAIL, "effacement-confirm": "on"})
            self.assertEqual(response.status_code, 403)
            self.assertEqual(client.post(url("rgpd_extract"), {"extrait-email": EMAIL}).status_code, 403)
        self.assertFalse(self.anonymized(self.past))
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_access_denied").exists())

    def test_journal_des_consultations_reserve_aux_administrateurs(self):
        client = Client()
        login(client, make_user(Role.MANAGER, contacts="all"))
        self.assertEqual(client.get(url("access_log")).status_code, 403)
        self.assertEqual(client.post(url("access_log_export")).status_code, 403)
        admin = make_user(Role.ADMIN, contacts="none")
        login(client, admin)
        self.assertEqual(client.get(url("access_log")).status_code, 200)

    def test_sans_connexion(self):
        self.assertNotEqual(Client().post(url("rgpd"), {"email": EMAIL}).status_code, 200)

    def test_csrf_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        login(client, self.admin)
        self.assertEqual(client.post(url("rgpd"), {"email": EMAIL}).status_code, 403)

    def test_effacement_et_extrait_refusent_get(self):
        self.assertEqual(self.client.get(url("rgpd_erase")).status_code, 405)
        self.assertEqual(self.client.get(url("rgpd_extract")).status_code, 405)


class RechercheTests(RgpdTestCase):
    def test_page_de_recherche(self):
        response = self.client.get(url("rgpd"))
        self.assertContains(response, "sauvegardes")
        self.assertContains(response, "35&nbsp;jours")
        # La liste des inscrits donne les noms des élèves (fiches), jamais les coordonnées : rien au journal.
        self.assertContains(response, "Secretnom Secretprenom")
        for secret in (EMAIL, "0611223344"):
            self.assertNotContains(response, secret)
        self.assertFalse(DataAccessLog.objects.exists())

    def test_la_recherche_ne_se_fait_jamais_par_get(self):
        response = self.client.get(url("rgpd"), {"email": EMAIL})
        self.assertNotIn("preview", response.context)
        self.assertNotContains(response, EMAIL)
        self.assertFalse(DataAccessLog.objects.exists())

    def test_apercu_par_adresse_sans_effet(self):
        tokens.issue_link(self.past)
        OutboundEmail.objects.create(
            kind="family_reminder", dedupe_key="r1", to_address=EMAIL, subject="s", body_text="b", booking=self.future
        )
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value=EMAIL, reason="Abus")
        response = self.search(email=EMAIL.upper())
        self.assertEqual(response.status_code, 200)
        preview = response.context["preview"]
        self.assertEqual(preview.references, [self.past.reference, self.future.reference])
        self.assertEqual([b.reference for b in preview.upcoming], [self.future.reference])
        self.assertEqual(preview.links, 1)
        self.assertEqual(len(preview.blocked), 1)
        self.assertEqual(response.context["pending_email_lines"], [("Rappel à la famille", 1)])
        self.assertContains(response, "Secretnom")
        self.assertContains(response, "sauvegardes déjà faites")
        self.assertIn("upcoming", response.context["erasure_form"].fields)
        self.assertIn("remove_blocklist", response.context["erasure_form"].fields)
        self.assertFalse(self.anonymized(self.past))

    def test_apercu_journalise_dans_les_consultations(self):
        self.search(email=EMAIL)
        entry = DataAccessLog.objects.get(kind=DataAccessLog.Kind.PRIVACY_SEARCH)
        self.assertEqual(entry.user, self.admin)
        self.assertEqual(sorted(entry.references), sorted([self.past.reference, self.future.reference]))

    def test_apercu_par_reference_signale_les_autres_rendez_vous_de_l_adresse(self):
        response = self.search(reference=self.past.reference.lower())
        preview = response.context["preview"]
        self.assertEqual(preview.references, [self.past.reference])
        self.assertEqual(preview.same_address, 1)
        self.assertNotIn("upcoming", response.context["erasure_form"].fields)
        self.assertNotIn("remove_blocklist", response.context["erasure_form"].fields)

    def test_un_seul_critere(self):
        response = self.search(reference=self.past.reference, email=EMAIL)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.search().status_code, 400)

    def test_inconnu(self):
        response = self.search(email="inconnu@example.invalid")
        self.assertContains(response, "Aucun rendez-vous")
        self.assertIsNone(response.context["erasure_form"])

    def test_limitation_des_recherches(self):
        for _ in range(30):
            self.search(email="inconnu@example.invalid")
        response = self.search(email=EMAIL)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(DataAccessLog.objects.filter(kind=DataAccessLog.Kind.PRIVACY_SEARCH).exists())


class DoubleAuthentificationRecenteTests(RgpdTestCase):
    def test_preuve_recente_aucun_code_demande(self):
        response = self.search(email=EMAIL)
        self.assertNotIn("code", response.context["erasure_form"].fields)
        response = self.erase()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.anonymized(self.past))

    def test_preuve_ancienne_code_obligatoire(self):
        self.prove(minutes_ago=6)
        response = self.search(email=EMAIL)
        self.assertIn("code", response.context["erasure_form"].fields)
        response = self.erase()
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.anonymized(self.past))

    def test_code_faux_refuse_et_journalise(self):
        self.prove(minutes_ago=6)
        code = self.current_code()
        wrong = "000000" if code != "000000" else "111111"
        response = self.erase(code=wrong)
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Code incorrect", status_code=400)
        self.assertFalse(self.anonymized(self.past))
        event = SecurityEvent.objects.get(kind="privacy_mfa_failed")
        self.assertEqual(event.detail, {"reason": "invalid", "context": "erasure"})

    def test_bon_code_accepte_puis_preuve_valable_cinq_minutes(self):
        self.prove(minutes_ago=6)
        response = self.erase(code=self.current_code())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.anonymized(self.past))
        # La preuve fraîche dispense du code pour l'extrait suivant.
        make_booking(self.teacher, timeutils.now() - dt.timedelta(days=3), email="trois@example.invalid")
        self.assertNotIn("code", self.search(email="trois@example.invalid").context["access_form"].fields)

    def test_code_deja_utilise_refuse(self):
        self.prove(minutes_ago=6)
        code = self.current_code()
        StaffUser.objects.filter(pk=self.admin.pk).update(totp_last_step=totp.time_step())
        response = self.erase(code=code)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.anonymized(self.past))
        self.assertEqual(SecurityEvent.objects.get(kind="privacy_mfa_failed").detail["reason"], "replay")

    def test_trop_de_codes(self):
        self.prove(minutes_ago=6)
        for _ in range(recent_proof.ATTEMPTS_LIMIT):
            self.erase(code="000001")
        response = self.erase(code=self.current_code())
        self.assertContains(response, "Trop de codes", status_code=400)
        self.assertFalse(self.anonymized(self.past))

    def test_compte_sans_code_d_application_doit_se_reconnecter(self):
        StaffUser.objects.filter(pk=self.admin.pk).update(totp_secret="", totp_confirmed_at=None)
        self.prove(minutes_ago=6)
        response = self.search(email=EMAIL)
        self.assertContains(response, "reconnectez-vous")
        self.assertEqual(self.erase(code="123456").status_code, 400)
        self.assertFalse(self.anonymized(self.past))

    def test_session_sans_horodatage_code_obligatoire(self):
        session = self.client.session
        session.pop(SESSION_LOGIN_AT, None)
        session.save()
        self.assertIn("code", self.search(email=EMAIL).context["erasure_form"].fields)


class EffacementTests(RgpdTestCase):
    def test_confirmation_et_numero_obligatoires(self):
        for fields in ({"confirm": None}, {"request_number": ""}, {"request_number": "x@example.invalid"}):
            response = self.erase(**fields)
            self.assertEqual(response.status_code, 400, fields)
        self.assertFalse(self.anonymized(self.past))

    def test_choix_pour_les_rendez_vous_a_venir_obligatoire(self):
        response = self.erase(upcoming=None)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.anonymized(self.future))

    def test_effacement_par_adresse_sans_e_mail(self):
        tokens.issue_link(self.past)
        response = self.erase()
        receipt = PrivacyRequest.objects.get()
        self.assertRedirects(response, url("rgpd_receipt", pk=receipt.pk))
        for booking in (self.past, self.future):
            booking.refresh_from_db()
            self.assertIsNotNone(booking.anonymized_at)
            self.assertNotIn("Secret", booking.student_last_name)
        self.future.refresh_from_db()
        self.assertEqual(self.future.status, Booking.Status.CANCELLED)
        self.assertFalse(self.anonymized(self.other))
        self.assertFalse(PersonalLink.objects.filter(booking=self.past).exists())
        self.assertFalse(OutboundEmail.objects.filter(to_address=EMAIL).exists())
        self.assertEqual(receipt.counts["bookings"], 2)
        self.assertEqual(receipt.counts["cancelled"], 1)
        self.assertEqual(receipt.counts["notices"], 0)
        self.assertEqual(receipt.search_by, "email")
        self.assertEqual(receipt.created_by, self.admin)

    def test_meme_service_que_la_commande(self):
        # Effacer par l'interface donne le même résultat que la commande erase_personal_data.
        self.erase(criterion={"reference": self.past.reference})
        self.past.refresh_from_db()
        self.assertEqual(self.past.student_last_name, services.ANONYMIZED_NAME)
        self.assertTrue(self.past.email.endswith(services.ANONYMIZED_DOMAIN))
        self.assertTrue(
            BookingEvent.objects.filter(booking=self.past, action=BookingEvent.Action.ANONYMIZED).exists()
        )
        self.assertFalse(self.anonymized(self.future))

    def test_avec_e_mail_a_la_famille(self):
        self.erase(upcoming="notify")
        notice = OutboundEmail.objects.get(kind=services.ERASURE_NOTICE_KIND)
        self.assertEqual(notice.to_address, EMAIL)
        self.assertIsNone(notice.booking)
        self.assertIn("Alice Professeure", notice.body_text)
        self.assertNotIn("Secretnom", notice.body_text + notice.subject)
        self.assertNotIn("Secretprenom", notice.body_text)
        self.assertEqual(PrivacyRequest.objects.get().counts["notices"], 1)

    def test_e_mail_supprime_par_la_purge_une_fois_envoye(self):
        self.erase(upcoming="notify")
        notice = OutboundEmail.objects.get(kind=services.ERASURE_NOTICE_KIND)
        services.purge_old_data()
        self.assertTrue(OutboundEmail.objects.filter(pk=notice.pk).exists())  # pas encore parti
        OutboundEmail.objects.filter(pk=notice.pk).update(status=OutboundEmail.Status.SENT)
        services.purge_old_data()
        self.assertFalse(OutboundEmail.objects.filter(pk=notice.pk).exists())

    def test_liste_de_blocage_gardee_par_defaut(self):
        entry = BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value=EMAIL)
        self.erase()
        self.assertTrue(BlockedEmail.objects.filter(pk=entry.pk).exists())

    def test_liste_de_blocage_retiree_sur_demande(self):
        entry = BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value=EMAIL)
        domain = BlockedEmail.objects.create(kind=BlockedEmail.Kind.DOMAIN, value="example.invalid")
        self.erase(remove_blocklist="on")
        self.assertFalse(BlockedEmail.objects.filter(pk=entry.pk).exists())
        self.assertTrue(BlockedEmail.objects.filter(pk=domain.pk).exists())
        self.assertEqual(PrivacyRequest.objects.get().counts["blocked_entries"], 1)

    def test_criteres_d_annulation_en_masse_effaces(self):
        operation = BulkCancellation.objects.create(
            key="k" * 32, reason="Spam", criteria=[BulkCancellation.EMAIL_CRITERION + EMAIL]
        )
        self.erase()
        operation.refresh_from_db()
        self.assertNotIn(EMAIL, json.dumps(operation.criteria))
        self.assertEqual(PrivacyRequest.objects.get().counts["bulk_criteria"], 1)

    def test_journal_de_securite_sans_donnee_personnelle(self):
        self.erase()
        event = SecurityEvent.objects.get(kind="erase_personal_data")
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["request_number"], "DPO-2026-014")
        self.assertEqual(event.detail["bookings"], 2)
        dumped = json.dumps(event.detail)
        for secret in SECRETS:
            self.assertNotIn(secret, dumped)

    def test_effacement_inscrit_au_journal_des_consultations(self):
        self.erase()
        entry = DataAccessLog.objects.get(kind=DataAccessLog.Kind.ERASURE)
        self.assertEqual(sorted(entry.references), sorted([self.past.reference, self.future.reference]))

    def test_situation_changee_depuis_l_apercu(self):
        data = {"effacement-email": EMAIL, "fingerprint": self.fingerprint(email=EMAIL)}
        make_booking(self.teacher, next_weekday(2, hour=15), email=EMAIL)  # nouvelle réservation entre-temps
        data.update(
            {"effacement-request_number": "DPO-1", "effacement-confirm": "on", "effacement-upcoming": "silent"}
        )
        response = self.client.post(url("rgpd_erase"), data)
        self.assertEqual(response.status_code, 409)
        self.assertFalse(self.anonymized(self.past))
        self.assertFalse(PrivacyRequest.objects.exists())

    def test_empreinte_absente_refusee(self):
        data = {
            "effacement-email": EMAIL,
            "effacement-request_number": "DPO-1",
            "effacement-confirm": "on",
            "effacement-upcoming": "silent",
        }
        self.assertEqual(self.client.post(url("rgpd_erase"), data).status_code, 409)
        self.assertFalse(self.anonymized(self.past))

    def test_double_envoi(self):
        data = {f"effacement-{key}": value for key, value in {"email": EMAIL, "request_number": "DPO-1",
                                                               "confirm": "on", "upcoming": "silent"}.items()}
        data["fingerprint"] = self.fingerprint(email=EMAIL)
        self.assertEqual(self.client.post(url("rgpd_erase"), data).status_code, 302)
        response = self.client.post(url("rgpd_erase"), data)
        self.assertRedirects(response, url("rgpd"))
        self.assertEqual(PrivacyRequest.objects.count(), 1)

    def test_rendez_vous_devenu_a_venir_sans_option_tout_annule(self):
        # Aperçu sans rendez-vous à venir (option absente), puis une réservation arrive juste avant l'exécution :
        # l'empreinte change, rien n'est effacé.
        self.future.delete()
        fingerprint = self.fingerprint(email=EMAIL)
        make_booking(self.teacher, next_weekday(3, hour=9), email=EMAIL)
        data = {
            "effacement-email": EMAIL,
            "fingerprint": fingerprint,
            "effacement-request_number": "DPO-1",
            "effacement-confirm": "on",
        }
        self.assertEqual(self.client.post(url("rgpd_erase"), data).status_code, 409)
        self.assertFalse(self.anonymized(self.past))


class RecuTests(RgpdTestCase):
    def test_recu_imprimable_sans_donnee_personnelle(self):
        self.erase()
        receipt = PrivacyRequest.objects.get()
        response = self.client.get(url("rgpd_receipt", pk=receipt.pk))
        self.assertContains(response, "DPO-2026-014")
        self.assertContains(response, "Rendez-vous anonymisés")
        self.assertContains(response, "Sauvegardes")
        self.assertContains(response, "administration/rgpd.css")
        content = response.content.decode()
        for secret in SECRETS:
            self.assertNotIn(secret, content)
        stored = json.dumps([receipt.request_number, receipt.counts, receipt.references, receipt.search_by])
        for secret in SECRETS:
            self.assertNotIn(secret, stored)

    def test_liste_des_demandes(self):
        self.erase()
        response = self.client.get(url("rgpd"))
        self.assertContains(response, "DPO-2026-014")

    def test_recu_inconnu(self):
        self.assertEqual(self.client.get(url("rgpd_receipt", pk=999)).status_code, 404)


class ExtraitTests(RgpdTestCase):
    def test_page_lisible(self):
        response = self.extract()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Secretnom")
        self.assertContains(response, "0611223344")
        self.assertContains(response, self.future.reference)
        self.assertNotContains(response, self.other.reference)
        receipt = PrivacyRequest.objects.get(kind=PrivacyRequest.Kind.ACCESS)
        self.assertEqual(receipt.counts, {"extract_bookings": 2})
        self.assertFalse(self.anonymized(self.past))

    def test_fichier_json(self):
        response = self.extract(output="json")
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertIn("attachment", response["Content-Disposition"])
        # Nom du logiciel connu des familles et des agents, pas l'ancien nom technique (qualite-code-performance#7).
        self.assertIn(f'filename="rendevo-extrait_dpo-2026-015_{timeutils.local_today().isoformat()}.json"',
                      response["Content-Disposition"])
        self.assertNotIn("resco", response["Content-Disposition"])
        data = json.loads(response.content)
        self.assertEqual(data["demande"]["numero"], "DPO-2026-015")
        self.assertEqual(len(data["rendez_vous"]), 2)
        self.assertEqual(data["rendez_vous"][0]["email"], EMAIL)

    def test_la_classe_d_un_ancien_rendez_vous_reste_dans_l_extrait(self):
        # Donnée encore conservée : elle figure dans l'extrait (droit d'accès), seulement quand elle existe.
        Booking.objects.filter(pk=self.past.pk).update(class_name="Cycle 2")
        response = self.extract()
        self.assertContains(response, "<dt>Classe</dt><dd>Cycle 2</dd>", count=1, html=True)
        self.assertNotContains(response, "non renseignée")
        data = json.loads(self.extract(output="json").content)
        self.assertEqual(sorted(item["classe"] for item in data["rendez_vous"]), ["", "Cycle 2"])

    def test_extrait_journalise(self):
        self.extract()
        self.assertTrue(DataAccessLog.objects.filter(kind=DataAccessLog.Kind.ACCESS_EXTRACT).exists())
        event = SecurityEvent.objects.get(kind="privacy_access_extract")
        self.assertEqual(event.detail["bookings"], 2)
        for secret in SECRETS:
            self.assertNotIn(secret, json.dumps(event.detail))

    def test_code_obligatoire_si_preuve_ancienne(self):
        self.prove(minutes_ago=10)
        response = self.extract()
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("0611223344", json.dumps(response.context.get("data") or {}))
        self.assertFalse(PrivacyRequest.objects.exists())
        response = self.extract(code=self.current_code())
        self.assertEqual(response.status_code, 200)


class JournalDesConsultationsTests(RgpdTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_user(Role.MANAGER, contacts="all")
        self.entry = DataAccessLog.objects.create(
            user=self.agent, kind=DataAccessLog.Kind.DETAIL, references=[self.past.reference], count=1
        )
        DataAccessLog.objects.create(user=self.admin, kind=DataAccessLog.Kind.LIST, references=["ZZZZ9999"], count=1)

    def test_page_et_filtre_par_agent(self):
        response = self.client.get(url("access_log"), {"agent": self.agent.pk})
        self.assertEqual([row["entry"].pk for row in response.context["rows"]], [self.entry.pk])
        self.assertContains(response, "Fiche d&#x27;un rendez-vous")

    def test_filtre_par_periode_et_reference(self):
        DataAccessLog.objects.filter(pk=self.entry.pk).update(at=timeutils.now() - dt.timedelta(days=40))
        today = timeutils.local_today()
        response = self.client.get(url("access_log"), {"du": (today - dt.timedelta(days=1)).isoformat()})
        self.assertNotIn(self.entry.pk, [row["entry"].pk for row in response.context["rows"]])
        response = self.client.get(url("access_log"), {"reference": self.past.reference.lower()})
        self.assertEqual([row["entry"].pk for row in response.context["rows"]], [self.entry.pk])

    def test_periode_invalide(self):
        response = self.client.get(url("access_log"), {"du": "2026-05-02", "au": "2026-05-01"})
        self.assertEqual(response.context["rows"], [])

    def test_export_csv_pour_le_dpo(self):
        response = self.client.post(url("access_log_export"), {"agent": self.agent.pk})
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(f'filename="rendevo-journal-consultations_{timeutils.local_today().isoformat()}.csv"',
                      response["Content-Disposition"])
        content = response.content.decode("utf-8-sig")
        self.assertIn(self.agent.email, content)
        self.assertIn(self.past.reference, content)
        self.assertNotIn("ZZZZ9999", content)
        self.assertTrue(SecurityEvent.objects.filter(kind="access_log_exported").exists())

    def test_export_refuse_en_get(self):
        self.assertEqual(self.client.get(url("access_log_export")).status_code, 405)


class GabaritsTests(RgpdTestCase):
    def pages(self):
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value=EMAIL)
        self.prove(minutes_ago=10)
        yield self.client.get(url("rgpd"))
        yield self.search(email=EMAIL)
        yield self.client.get(url("access_log"))
        self.extract(code=self.current_code())
        yield self.extract()
        receipt = PrivacyRequest.objects.first()
        yield self.client.get(url("rgpd_receipt", pk=receipt.pk))

    def test_accessibilite_et_csp(self):
        for response in self.pages():
            page = inspect(response)
            content = response.content.decode()
            self.assertEqual(page.h1, 1)
            self.assertEqual(page.inline_scripts, 0)
            self.assertEqual(page.style_tags, 0)
            self.assertEqual(page.event_attributes, [])
            self.assertNotIn(" style=", content)
            self.assertEqual(len(page.ids), len(set(page.ids)), [i for i in page.ids if page.ids.count(i) > 1])
            for field_id, field_type, aria_label in page.fields:
                if field_type in ("submit", "button"):
                    continue
                self.assertTrue(field_id in page.label_for or aria_label, field_id)
            self.assertEqual(page.tables, page.captions)
            for method, has_csrf in page.forms:
                if method == "post":
                    self.assertTrue(has_csrf)
