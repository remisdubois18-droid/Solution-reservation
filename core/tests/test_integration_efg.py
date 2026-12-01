"""Fusion des chantiers E (RGPD dans l'interface), F (durcissement) et G (confirmation des réservations par e-mail).

Les points où les trois chantiers se rencontrent (bilan de la fusion, « points d'intégration à vérifier ») :
- point 4 : une réservation en attente de confirmation (G) affichée dans la liste des agents est notée au journal
  des consultations (E) ;
- point 6 : l'effacement et l'extrait RGPD (E) traitent les réservations en attente et expirées (G) ; l'e-mail
  facultatif de l'effacement ne part jamais vers une adresse non vérifiée ;
- point 7 : la connexion complète enregistre la session (F) ET vaut preuve récente de double authentification (E) ;
  une session fermée par la limite ne garde pas l'accès aux pages RGPD ;
- point 8 : les réglages des trois chantiers coexistent (groupes de la page « Paramètres », export complet).

Les pages et adresses à jeton (point 5) sont vérifiées par core/tests/test_masquage_jetons.py et
core/tests/test_nginx_journal_erreurs.py.
"""

import datetime as dt
import json

from django.test import TestCase
from django.urls import reverse

from accounts.tests.helpers import make_agent
from accounts.tests.test_sessions_simultanees import LocalSessionsTestCase, set_limit
from administration.forms_admin import SETTINGS_SUBJECTS, SiteSettingsForm
from administration.tests.admin_helpers import login
from administration.tests.test_rgpd_interface import RgpdTestCase
from core import timeutils
from core.models import Booking, DataAccessLog, OutboundEmail, SiteSettings, StaffSession, StaffUser
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from notifications import services
from reports import fulldump

Role = StaffUser.Role
PENDING_EMAIL = "en-attente@example.invalid"


def pending_booking(teacher, starts_at, email=PENDING_EMAIL):
    """Réservation en ligne en attente de confirmation par e-mail (chantier G), échéance dans 30 minutes."""
    return make_booking(
        teacher,
        starts_at,
        email=email,
        source=Booking.Source.PUBLIC,
        status=Booking.Status.PENDING,
        confirm_by=timeutils.now() + dt.timedelta(minutes=30),
    )


# --- Point 6 : effacement et extrait RGPD (E) des réservations de G ------------------------------------------------


class EffacementDesReservationsEnAttenteTests(RgpdTestCase):
    def test_reservation_en_attente_comptee_a_venir_et_effacee_depuis_la_page(self):
        pending = pending_booking(self.teacher, next_weekday(1, hour=14))
        response = self.search(email=PENDING_EMAIL)
        self.assertEqual(response.context["preview"].upcoming, [pending])
        self.assertContains(response, "Sera annulé")
        # Sans le choix « rendez-vous à venir », le service refusait l'effacement à chaque essai (409).
        response = self.erase({"email": PENDING_EMAIL}, upcoming="silent")
        self.assertEqual(response.status_code, 302)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(pending.anonymized_at)

    def test_aucun_e_mail_d_effacement_vers_une_adresse_non_verifiee(self):
        pending_booking(self.teacher, next_weekday(1, hour=14))
        report = services.erase_personal_data(email=PENDING_EMAIL, cancel_future=True, notify_family=True)
        self.assertEqual((report.cancelled, report.notices), (1, 0))
        self.assertFalse(OutboundEmail.objects.filter(kind=services.ERASURE_NOTICE_KIND).exists())

    def test_e_mail_d_effacement_sans_la_reservation_en_attente(self):
        pending = pending_booking(self.teacher, next_weekday(1, hour=14), email=self.future.email)
        pending_line = services._notice_line(pending)["start_label"]
        confirmed_line = services._notice_line(self.future)["start_label"]
        self.assertNotEqual(pending_line, confirmed_line)
        report = services.erase_personal_data(email=self.future.email, cancel_future=True, notify_family=True)
        self.assertEqual((report.cancelled, report.notices), (2, 1))
        body = OutboundEmail.objects.get(kind=services.ERASURE_NOTICE_KIND).body_text
        self.assertIn(confirmed_line, body)
        self.assertNotIn(pending_line, body)

    def test_reservation_expiree_dans_l_extrait_puis_effacee(self):
        now = timeutils.now()
        expired = make_booking(
            self.teacher,
            next_weekday(1, hour=15),
            student_last_name="Secretnom",
            email=self.future.email,
            source=Booking.Source.PUBLIC,
            status=Booking.Status.CANCELLED,
            confirm_by=now - dt.timedelta(minutes=10),
            cancelled_at=now - dt.timedelta(minutes=9),
            cancellation_reason="Réservation non confirmée dans le délai",
        )
        data = json.loads(self.extract(output="json").content)
        item = next(entry for entry in data["rendez_vous"] if entry["reference"] == expired.reference)
        self.assertIsNotNone(item["a_confirmer_avant"])
        self.assertIsNone(item["confirme_le"])
        confirmed = next(entry for entry in data["rendez_vous"] if entry["reference"] == self.future.reference)
        self.assertIsNone(confirmed["a_confirmer_avant"])
        page = self.extract(output="page")
        self.assertContains(page, "À confirmer par e-mail avant le")
        self.assertContains(page, "jamais confirmé")
        response = self.erase(upcoming="silent")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.anonymized(expired))


# --- Point 4 : journal des consultations (E) et liste « en attente de confirmation » (G) ---------------------------


class JournalDesReservationsEnAttenteTests(TestCase):
    def test_liste_filtree_en_attente_notee_au_journal(self):
        teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        pending = pending_booking(teacher, next_weekday(1, hour=10))
        login(self.client, make_user(Role.ADMIN, contacts="all"))
        response = self.client.get(reverse("staff:bookings"), {"statut": "en_attente", "du": "", "au": ""})
        self.assertContains(response, "En attente de confirmation")
        self.assertContains(response, PENDING_EMAIL)
        entry = DataAccessLog.objects.get(kind=DataAccessLog.Kind.LIST)
        self.assertEqual(entry.references, [pending.reference])


# --- Point 7 : limite de sessions (F) et preuve récente de double authentification (E) -----------------------------


class SessionsEtPreuveRecenteTests(LocalSessionsTestCase):
    def setUp(self):
        self.user = make_agent(role=Role.ADMIN, contacts="all")
        make_booking(make_teacher(windows=((1, "09:00", "18:00"),)), next_weekday(1, hour=10), email=PENDING_EMAIL)

    def rgpd_search(self, client):
        return client.post(reverse("administration:rgpd"), {"email": PENDING_EMAIL})

    def test_connexion_complete_session_suivie_et_preuve_recente(self):
        client = self.login(0)
        self.assertTrue(StaffSession.objects.filter(user=self.user, session_key=client.session.session_key).exists())
        response = self.rgpd_search(client)
        self.assertEqual(response.status_code, 200)
        # La connexion vient d'avoir lieu : aucun code n'est redemandé pour effacer ou extraire.
        self.assertNotIn("code", response.context["erasure_form"].fields)
        self.assertNotIn("code", response.context["access_form"].fields)

    def test_session_fermee_par_la_limite_sans_acces_aux_pages_rgpd(self):
        set_limit(1)
        first = self.login(0)
        second = self.login(1)
        self.assertEqual(self.rgpd_search(first).status_code, 302)  # renvoyée vers la connexion
        self.assertEqual(self.rgpd_search(second).status_code, 200)
        self.assertEqual(StaffSession.objects.filter(user=self.user).count(), 1)


# --- Point 8 : réglages des trois chantiers -----------------------------------------------------------------------


class ReglagesDesTroisChantiersTests(TestCase):
    NEW_FIELDS = ("access_log_retention_months", "staff_max_sessions", "require_email_confirmation",
                  "confirmation_minutes")

    def test_valeurs_par_defaut(self):
        site = SiteSettings.load()
        values = [getattr(site, name) for name in self.NEW_FIELDS]
        self.assertEqual(values, [12, 3, False, 30])

    def test_chaque_champ_dans_un_seul_groupe_de_la_page(self):
        # Une page par sujet depuis la version 0.7.0-rc2 (l'ancienne section « Sécurité de l'espace agents » est le
        # sujet « Sécurité des connexions ») ; comme administration/tests/test_admin_settings.py. Sept sujets depuis le
        # retrait du lien avec Outlook (même version).
        self.assertEqual(len(SETTINGS_SUBJECTS), 7)
        names = [name for subject in SETTINGS_SUBJECTS for name in subject.fields]
        self.assertEqual(sorted(names), sorted(SiteSettingsForm.Meta.fields))
        self.assertEqual(len(names), len(set(names)))
        for name in self.NEW_FIELDS:
            self.assertIn(name, names)

    def test_chaque_champ_de_la_page_dans_l_export_complet(self):
        missing = set(SiteSettingsForm.Meta.fields) - set(fulldump.SETTINGS_FIELDS)
        self.assertEqual(missing, set())
        self.assertEqual(len(fulldump.SETTINGS_FIELDS), len(set(fulldump.SETTINGS_FIELDS)))
