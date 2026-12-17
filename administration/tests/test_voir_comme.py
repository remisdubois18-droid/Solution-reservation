"""« Voir comme » (version 1.2.0, core/preview.py) : l'administrateur voit l'espace agents comme un collègue ou comme
un profil, en lecture seule, avec un bandeau et un bouton de retour ; chaque aperçu est noté au journal.
"""

import datetime as dt
import html
from unittest import mock

from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core import preview, timeutils
from core.models import Booking, DataAccessLog, Profile, SecurityEvent, StaffUser
from core.tests.factories import make_booking, make_user, next_weekday

Role = StaffUser.Role
BANNER = "Aperçu&nbsp;: vous voyez l'outil comme"


class PreviewTestCase(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.booking = make_booking(self.teacher, next_weekday(1), phone="0601020304")
        self.colleague = make_user(role=Role.READER, all_teachers=False)
        self.colleague.full_name = "Camille Lecture"
        self.colleague.save(update_fields=["full_name"])
        self.colleague.perimeter.set([self.teacher])

    def start_account(self, account=None):
        return self.client.post(url("preview_start"), {"compte": (account or self.colleague).pk})

    def start_profile(self, code):
        return self.client.post(url("preview_start"), {"profil": code})

    def end(self):
        return self.client.post(url("preview_end"))


class StartTests(PreviewTestCase):
    def test_depuis_la_fiche_d_un_compte(self):
        page = self.client.get(url("user_edit", pk=self.colleague.pk))
        self.assertContains(page, "Voir comme Camille Lecture")
        response = self.start_account()
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        page = self.client.get(reverse("staff:bookings"))
        self.assertContains(page, BANNER)
        self.assertContains(page, "Camille Lecture (Lecteur)")
        self.assertContains(page, "Revenir à mon compte")
        event = SecurityEvent.objects.get(kind="preview_started")
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["seen_as"], "Camille Lecture (Lecteur)")

    def test_la_cible_voit_ses_agendas_seulement(self):
        self.start_account()
        page = self.client.get(reverse("staff:bookings")).content.decode()
        self.assertIn("Martin", page)
        other = make_booking(self.other_teacher, next_weekday(2), student_last_name="Durandal")
        self.assertNotIn("Durandal", self.client.get(reverse("staff:bookings")).content.decode())
        self.assertEqual(self.client.get(reverse("staff:booking_detail", args=[other.pk])).status_code, 404)

    def test_depuis_la_page_profils(self):
        self.assertContains(self.client.get(url("roles")), "Voir comme")
        self.start_profile("reader")
        page = self.client.get(reverse("staff:bookings"))
        self.assertContains(page, "un compte type (Lecteur)")
        self.assertNotContains(page, reverse("administration:home") + '"')  # pas de rubrique Administration

    def test_chaque_profil_se_parcourt(self):
        # Compte type (jamais en base) : les pages de l'espace agents s'affichent ou refusent, sans jamais planter.
        pages = [reverse(name) for name in ("staff:agenda", "staff:bookings", "staff:agenda_display",
                                            "staff:my_reminders", "staff:agenda_reminders", "staff:notifications",
                                            "administration:availability", "reports:home", "reports:saved_list")]
        pages.append(reverse("staff:booking_detail", args=[self.booking.pk]))
        for code in ("manager", "professor", "reader"):
            self.start_profile(code)
            for page in pages:
                with self.subTest(profil=code, page=page):
                    response = self.client.get(page)
                    self.assertIn(response.status_code, (200, 302, 403, 404))
                    if response.status_code == 200 and response["Content-Type"].startswith("text/html"):
                        self.assertContains(response, BANNER)
            self.end()
        self.assertEqual(SecurityEvent.objects.filter(kind="preview_ended").count(), 3)

    def test_profil_qui_modifie_le_sien_explique(self):
        self.start_profile("professor")
        page = self.client.get(reverse("staff:bookings"))
        self.assertContains(page, "pas de professeur associé")

    def test_cibles_refusees(self):
        other_admin = make_user(role=Role.ADMIN, contacts="all")
        self.assertNotContains(self.client.get(url("user_edit", pk=other_admin.pk)), "Voir comme")
        for target, message in (
            (other_admin, "est administrateur"),
            (self.admin, "comme vous-même"),
        ):
            with self.subTest(target=target.full_name):
                response = self.start_account(target)
                self.assertTrue(any(message in text for text in messages_of(response)), messages_of(response))
                self.assertNotIn(preview.SESSION_KEY, self.client.session)
        self.colleague.is_active = False
        self.colleague.save(update_fields=["is_active"])
        self.start_account()
        self.assertNotIn(preview.SESSION_KEY, self.client.session)
        response = self.start_profile("admin")
        self.assertIn("profil d'administration", " ".join(messages_of(response)))
        self.assertNotIn(preview.SESSION_KEY, self.client.session)
        self.assertFalse(SecurityEvent.objects.filter(kind="preview_started").exists())

    def test_reserve_aux_administrateurs(self):
        manager = make_user(role=Role.MANAGER)
        login(self.client, manager)
        response = self.start_account()
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(preview.SESSION_KEY, self.client.session)

    def test_get_refuse(self):
        self.assertEqual(self.client.get(url("preview_start")).status_code, 405)


class ReadOnlyTests(PreviewTestCase):
    def setUp(self):
        super().setUp()
        self.manager = make_user(role=Role.MANAGER, contacts="all")
        self.start_account(self.manager)

    def test_les_pages_s_affichent(self):
        for name, args in (
            ("staff:agenda", []),
            ("staff:bookings", []),
            ("staff:booking_detail", [self.booking.pk]),
            ("staff:agenda_display", []),
            ("staff:my_reminders", []),
            ("administration:availability", []),
            ("reports:home", []),
        ):
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, BANNER)

    def test_aucun_formulaire_n_est_traite(self):
        response = self.client.post(
            reverse("staff:booking_cancel", args=[self.booking.pk]), {"reason": "essai", "confirm": "1"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Aperçu en lecture seule", status_code=403)
        self.assertContains(response, "Revenir à mon compte", status_code=403)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)

    def test_aucune_ecriture_en_base_meme_en_lecture(self):
        # Garde-fou de la base : une page qui écrirait pendant une simple lecture est arrêtée ; seuls les journaux
        # (au nom de l'administrateur) et le compteur des limites de débit s'écrivent.
        for sql in ('UPDATE "core_staffuser" SET "full_name" = %s', 'DELETE FROM "core_booking"',
                    'INSERT INTO "core_booking" ("id") VALUES (%s)', 'SELECT 1 FROM "core_booking" FOR UPDATE',
                    "WITH x AS (DELETE FROM core_booking) SELECT 1"):
            with self.subTest(sql=sql), self.assertRaises(preview.ReadOnlyPreview):
                preview.refuse_writes(lambda *a: None, sql, [], False, {})
        for sql in ('INSERT INTO "core_securityevent" ("kind") VALUES (%s)',
                    'INSERT INTO "core_dataaccesslog" ("kind") VALUES (%s)', 'SELECT 1 FROM "core_booking"'):
            preview.refuse_writes(lambda *a: None, sql, [], False, {})

    def test_mon_compte_refuse(self):
        for name in ("accounts:password_change", "accounts:recovery_codes", "accounts:my_sessions"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_administration_refusee_a_la_cible(self):
        response = self.client.get(url("users"))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, BANNER, status_code=403)

    def test_telechargements_refuses(self):
        response = self.client.get(reverse("reports:report_csv", args=["instruments"]))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.has_header("Content-Disposition"))

    def test_coordonnees_seulement_si_l_administrateur_les_voit_aussi(self):
        page = self.client.get(reverse("staff:booking_detail", args=[self.booking.pk])).content.decode()
        self.assertIn("famille@example.invalid", page)
        # Le journal des consultations est au nom de l'administrateur.
        access = DataAccessLog.objects.latest("id")
        self.assertEqual(access.user, self.admin)
        self.end()
        self.admin.apply_profile(Profile.for_legacy(Role.ADMIN, "none"))
        self.admin.save()
        self.start_account(self.manager)
        page = self.client.get(reverse("staff:booking_detail", args=[self.booking.pk])).content.decode()
        self.assertNotIn("famille@example.invalid", page)

    def test_rien_n_est_enregistre_pour_la_cible(self):
        self.client.get(reverse("staff:bookings"))
        self.client.post(reverse("staff:booking_cancel", args=[self.booking.pk]), {"reason": "essai"})
        self.assertFalse(SecurityEvent.objects.filter(user=self.manager).exists())


class EndTests(PreviewTestCase):
    def test_revenir_a_mon_compte(self):
        self.client.get(url("user_edit", pk=self.colleague.pk))
        self.client.post(url("preview_start"), {"compte": self.colleague.pk, "next": url("user_edit", pk=self.colleague.pk)})
        response = self.end()
        self.assertRedirects(response, url("user_edit", pk=self.colleague.pk), fetch_redirect_response=False)
        self.assertNotIn(preview.SESSION_KEY, self.client.session)
        self.assertNotContains(self.client.get(reverse("staff:bookings")), BANNER)
        event = SecurityEvent.objects.get(kind="preview_ended")
        self.assertEqual((event.user, event.detail["reason"]), (self.admin, "manual"))

    def test_trente_minutes_au_plus(self):
        self.start_account()
        later = timeutils.now() + dt.timedelta(minutes=31)
        with mock.patch.object(timeutils, "now", return_value=later):
            response = self.client.get(reverse("staff:bookings"))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertNotIn(preview.SESSION_KEY, self.client.session)
        self.assertEqual(SecurityEvent.objects.get(kind="preview_ended").detail["reason"], "duration")

    def test_cible_desactivee_pendant_l_apercu(self):
        self.start_account()
        StaffUser.objects.filter(pk=self.colleague.pk).update(is_active=False)
        self.client.get(reverse("staff:bookings"))
        self.assertNotIn(preview.SESSION_KEY, self.client.session)
        self.assertEqual(SecurityEvent.objects.get(kind="preview_ended").detail["reason"], "target")

    def test_l_administrateur_perd_ses_droits(self):
        self.start_account()
        StaffUser.objects.filter(pk=self.admin.pk).update(role=Role.MANAGER)
        self.client.get(reverse("staff:bookings"))
        self.assertNotIn(preview.SESSION_KEY, self.client.session)
        self.assertEqual(SecurityEvent.objects.get(kind="preview_ended").detail["reason"], "rights")

    def test_deconnexion(self):
        self.start_account()
        self.client.post(reverse("accounts:logout"))
        event = SecurityEvent.objects.get(kind="preview_ended")
        self.assertEqual((event.user, event.detail["reason"]), (self.admin, "logout"))

    def test_journal_lisible(self):
        self.start_account()
        self.end()
        journal = html.unescape(self.client.get(url("security")).content.decode())
        self.assertIn("Début d'un aperçu «\u00a0Voir comme\u00a0»", journal)
        self.assertIn("Fin d'un aperçu «\u00a0Voir comme\u00a0»", journal)
        self.assertIn("retour à son compte", journal)
