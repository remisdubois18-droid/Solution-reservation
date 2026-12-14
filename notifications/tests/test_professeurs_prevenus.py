"""Notifications aux professeurs (EF-17) : corrections de l'audit.

- bugs-fonctionnels#3 : un déplacement vers un autre professeur ne prévenait pas celui qui perd le rendez-vous ;
  celui qui le reçoit lisait « déplacé », et l'ancien horaire n'était jamais donné.
- bugs-fonctionnels#4 : l'effacement à la demande annulait les rendez-vous à venir sans prévenir le professeur.
- bugs-fonctionnels#2 : un compte rattaché à un professeur, mais qui n'est pas (ou plus) un compte Professeur,
  empêchait ce professeur d'être prévenu des changements faits par ce compte.
- rgpd-donnees#1 : les noms des élèves partaient vers n'importe quelle adresse choisie par le professeur, même après
  son départ ; le journal ne gardait rien de la nouvelle adresse.
"""

import datetime as dt

from django.test import TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login, url
from core import timeutils
from core.models import Booking, OutboundEmail, SecurityEvent, SiteSettings, StaffUser, Teacher
from core.services import booking as svc
from core.services import mail as mail_service
from core.tests.factories import make_teacher, make_user, next_weekday
from notifications import services as notif

Role = StaffUser.Role


def student(email="famille@example.invalid"):
    return svc.StudentInput(student_last_name="Secretnom", student_first_name="Zoé", email=email, instrument="Violon")


def teacher_mails(address):
    return list(OutboundEmail.objects.filter(to_address=address).order_by("pk"))


def set_domains(text):
    site = SiteSettings.load()
    site.notification_domains = text
    site.save()


class MoveToAnotherTeacherTests(TestCase):
    def setUp(self):
        self.alice = make_teacher(
            "Alice Martin", notification_email="alice@example.invalid", windows=((1, "09:00", "18:00"),)
        )
        self.bruno = make_teacher(
            "Bruno Petit", notification_email="bruno@example.invalid", windows=((1, "09:00", "18:00"),)
        )
        self.manager = make_user(Role.MANAGER, contacts="all")
        self.start = next_weekday(1, 14, weeks_ahead=2)
        self.booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        OutboundEmail.objects.all().delete()

    def move(self, new_teacher, new_start):
        return svc.move_booking(
            booking_id=self.booking.pk,
            new_starts_at=new_start,
            expected_version=None,
            actor=svc.Actor.staff(self.manager),
            new_teacher_id=new_teacher.pk,
        )

    def test_l_ancien_professeur_est_prevenu_que_le_creneau_est_libere(self):
        self.move(self.bruno, self.start + dt.timedelta(hours=1))
        (to_alice,) = teacher_mails("alice@example.invalid")
        self.assertTrue(to_alice.subject.startswith("Rendez-vous retiré de votre agenda"))
        self.assertIn(timeutils.format_time(self.start), to_alice.subject)
        self.assertIn("Bruno Petit", to_alice.body_text)
        self.assertIn("n'est plus réservé", to_alice.body_text)
        self.assertIn(f"Horaire : {timeutils.format_time(self.start)}", to_alice.body_text)

    def test_le_nouveau_professeur_recoit_un_nouveau_rendez_vous(self):
        moved = self.move(self.bruno, self.start + dt.timedelta(hours=1))
        (to_bruno,) = teacher_mails("bruno@example.invalid")
        self.assertTrue(to_bruno.subject.startswith("Nouveau rendez-vous dans votre agenda"))
        self.assertIn(timeutils.format_time(moved.starts_at), to_bruno.subject)
        self.assertIn("depuis celui d'Alice Martin", to_bruno.body_text)  # élision (« de Alice » avant)
        self.assertNotIn("Rendez-vous déplacé", to_bruno.subject)

    def test_meme_professeur_le_message_donne_l_ancien_horaire(self):
        self.move(self.alice, self.start + dt.timedelta(hours=1))
        (to_alice,) = teacher_mails("alice@example.invalid")
        self.assertTrue(to_alice.subject.startswith("Rendez-vous déplacé"))
        self.assertIn("Ancien horaire, annulé : ", to_alice.body_text)
        self.assertIn(timeutils.format_time(self.start), to_alice.body_text)

    def test_le_professeur_auteur_du_deplacement_n_est_pas_prevenu(self):
        prof_alice = make_user(Role.PROFESSOR, teacher=self.alice)
        prof_alice.extra_managed.add(self.bruno)
        svc.move_booking(
            booking_id=self.booking.pk,
            new_starts_at=self.start + dt.timedelta(hours=1),
            expected_version=None,
            actor=svc.Actor.staff(prof_alice),
            new_teacher_id=self.bruno.pk,
        )
        self.assertEqual(teacher_mails("alice@example.invalid"), [])
        self.assertEqual(len(teacher_mails("bruno@example.invalid")), 1)


class ErasureTeacherNoticeTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin",
            notification_email="alice@example.invalid",
            notify_daily_digest=True,
            digest_hour=0,
            windows=((1, "09:00", "18:00"),),
        )
        self.start = next_weekday(1, 14, weeks_ahead=2)
        self.booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        OutboundEmail.objects.all().delete()

    def test_le_professeur_est_prevenu_sans_nom_d_eleve(self):
        report = notif.erase_personal_data(email="famille@example.invalid", cancel_future=True)
        self.assertEqual(report.teacher_notices, 1)
        (notice,) = teacher_mails("alice@example.invalid")
        self.assertEqual(notice.kind, svc.ERASURE_TEACHER_KIND)
        self.assertIsNone(notice.booking_id)  # survit à l'anonymisation
        self.assertNotIn("Zoé", notice.body_text + notice.subject)
        self.assertNotIn("Secretnom", notice.body_text + notice.subject)
        self.assertNotIn(self.booking.reference, notice.body_text)
        self.assertIn(timeutils.format_time(self.start), notice.subject)
        self.assertIn("à la demande de la famille", notice.body_text)
        booking = Booking.objects.get(pk=self.booking.pk)
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(booking.anonymized_at)

    def test_l_annulation_passe_par_le_service_des_rendez_vous(self):
        notif.erase_personal_data(email="famille@example.invalid", cancel_future=True)
        booking = Booking.objects.get(pk=self.booking.pk)
        event = booking.events.get(action="cancelled")
        self.assertEqual(event.actor_label, "Effacement à la demande")
        self.assertEqual(event.changes, {"motif": "[effacé]"})
        self.assertIsNotNone(booking.cancelled_at)

    def test_le_recapitulatif_signale_l_annulation_sans_le_nom(self):
        notif.erase_personal_data(email="famille@example.invalid", cancel_future=True)
        changes = notif._recent_changes(self.teacher, timeutils.now() + dt.timedelta(minutes=5))
        self.assertEqual([(c.label, c.student) for c in changes], [("Annulation", notif.ERASED_STUDENT_LABEL)])

    def test_professeur_sans_e_mail_a_chaque_evenement(self):
        Teacher.objects.filter(pk=self.teacher.pk).update(notify_each_event=False)
        report = notif.erase_personal_data(email="famille@example.invalid", cancel_future=True)
        self.assertEqual(report.teacher_notices, 0)
        self.assertEqual(teacher_mails("alice@example.invalid"), [])

    def test_reservation_jamais_confirmee_non_citee(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(minutes=30)
        )
        report = notif.erase_personal_data(email="famille@example.invalid", cancel_future=True)
        self.assertEqual(report.teacher_notices, 0)

    def test_rendez_vous_passe_rien_au_professeur(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            starts_at=timeutils.now() - dt.timedelta(days=3),
            ends_at=timeutils.now() - dt.timedelta(days=3, minutes=-30),
        )
        report = notif.erase_personal_data(email="famille@example.invalid")
        self.assertEqual(report.teacher_notices, 0)

    def test_page_d_apercu_et_recu(self):
        admin = make_user(Role.ADMIN, contacts="all")
        login(self.client, admin)
        response = self.client.post(url("rgpd"), {"email": "famille@example.invalid"}, follow=True)
        self.assertContains(response, "Prévenus par e-mail de l'annulation")
        self.assertContains(response, "le professeur d&#x27;un rendez-vous confirmé est prévenu de l&#x27;annulation")


class ReceiptCountTests(TestCase):
    def test_le_recu_compte_les_e_mails_aux_professeurs(self):
        from administration import privacy

        report = notif.PurgeReport(teacher_notices=2)
        self.assertEqual(privacy.counts_for_receipt(report)["teacher_notices"], 2)
        lines = dict(privacy.receipt_lines({"teacher_notices": 2}))
        self.assertEqual(lines["E-mails d'annulation envoyés aux professeurs (sans nom d'élève)"], 2)


class FormerProfessorAccountTests(TestCase):
    """bugs-fonctionnels#2 : seul le compte Professeur du professeur le dispense d'être prévenu."""

    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin", notification_email="alice@example.invalid", windows=((1, "09:00", "18:00"),)
        )
        self.start = next_weekday(1, 14, weeks_ahead=2)
        self.booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        OutboundEmail.objects.all().delete()

    def test_gestionnaire_rattache_au_professeur_le_professeur_est_prevenu(self):
        manager = make_user(Role.MANAGER, teacher=self.teacher, contacts="all")
        svc.move_booking(
            booking_id=self.booking.pk,
            new_starts_at=self.start + dt.timedelta(hours=1),
            expected_version=None,
            actor=svc.Actor.staff(manager),
        )
        svc.cancel_booking(booking_id=self.booking.pk, expected_version=None, actor=svc.Actor.staff(manager))
        subjects = [m.subject for m in teacher_mails("alice@example.invalid")]
        self.assertEqual(len(subjects), 2, subjects)

    def test_annulation_en_masse_par_un_gestionnaire_rattache(self):
        manager = make_user(Role.MANAGER, teacher=self.teacher, contacts="all")
        result = svc.cancel_many(
            booking_ids=[self.booking.pk],
            allowed_teacher_ids={self.teacher.pk},
            actor=svc.Actor.staff(manager),
            reason="Absence",
            notify_family=False,
        )
        svc.notify_teachers_of_bulk(operation_id=1, booking_ids=result.cancelled, reason="Absence", actor=manager)
        self.assertEqual([m.kind for m in teacher_mails("alice@example.invalid")], ["teacher_bulk_cancelled"])

    def test_le_professeur_lui_meme_n_est_pas_prevenu(self):
        prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        svc.cancel_booking(booking_id=self.booking.pk, expected_version=None, actor=svc.Actor.staff(prof))
        self.assertEqual(teacher_mails("alice@example.invalid"), [])


class NotificationAddressTests(TestCase):
    """rgpd-donnees#1 : domaines autorisés, départ du professeur, journal."""

    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin",
            notification_email="alice.perso@gmail.com",
            notify_daily_digest=True,
            digest_hour=0,
            windows=((1, "09:00", "18:00"),),
        )
        self.prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 14, weeks_ahead=2)

    def book(self):
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        return booking

    # --- Sans réglage : comportement d'avant -------------------------------------------------

    def test_sans_domaines_toutes_les_adresses_restent_acceptees(self):
        self.book()
        self.assertEqual(len(teacher_mails("alice.perso@gmail.com")), 1)

    # --- Domaines autorisés --------------------------------------------------------------------

    def test_adresse_hors_domaines_ne_recoit_plus_rien(self):
        set_domains("montlucon.fr")
        booking = self.book()
        svc.cancel_booking(booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin))
        notif.queue_digests(now=timeutils.now().replace(hour=23))
        self.assertEqual(teacher_mails("alice.perso@gmail.com"), [])

    def test_adresse_de_la_collectivite_et_sous_domaine_acceptees(self):
        set_domains("@Montlucon.FR\nagglo.fr")
        for address in ("alice.martin@montlucon.fr", "a.martin@conservatoire.montlucon.fr", "AM@AGGLO.FR"):
            OutboundEmail.objects.all().delete()
            Teacher.objects.filter(pk=self.teacher.pk).update(notification_email=address)
            self.teacher.refresh_from_db()
            self.assertEqual(mail_service.teacher_address(self.teacher), address)
        self.assertEqual(mail_service.teacher_address(Teacher(notification_email="x@faux-montlucon.fr")), "")

    def test_domaine_accentue(self):
        set_domains("mairie-montluçon.fr")
        self.assertTrue(mail_service.domain_allowed("léa@mairie-montluçon.fr", mail_service.notification_domains()))
        self.assertTrue(
            mail_service.domain_allowed("lea@xn--mairie-montluon-qmb.fr", mail_service.notification_domains())
        )

    # --- Départ du professeur --------------------------------------------------------------------

    def test_professeur_parti_ne_recoit_plus_rien(self):
        StaffUser.objects.filter(pk=self.prof.pk).update(is_active=False)
        booking = self.book()
        svc.cancel_booking(booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin))
        notif.queue_digests(now=timeutils.now().replace(hour=23))
        self.assertEqual(teacher_mails("alice.perso@gmail.com"), [])

    def test_compte_gestionnaire_rattache_actif_ne_retient_pas_un_professeur_parti(self):
        make_user(Role.MANAGER, teacher=self.teacher)
        StaffUser.objects.filter(pk=self.prof.pk).update(is_active=False)
        self.assertTrue(mail_service.teacher_has_left(self.teacher))

    def test_professeur_sans_compte_reste_prevenu(self):
        StaffUser.objects.filter(pk=self.prof.pk).delete()
        self.book()
        self.assertEqual(len(teacher_mails("alice.perso@gmail.com")), 1)

    def test_page_de_desactivation_previent_l_administrateur(self):
        login(self.client, self.admin)
        response = self.client.get(reverse("administration:user_deactivate", args=[self.prof.pk]))
        self.assertContains(response, "Alice Martin ne recevra plus aucun e-mail de notification")

    # --- Pages ---------------------------------------------------------------------------------

    def test_mes_notifications_refuse_une_adresse_hors_domaines_avec_une_issue(self):
        set_domains("montlucon.fr")
        login(self.client, self.prof)
        response = self.client.get(reverse("staff:notifications"))
        self.assertContains(response, "n'est plus acceptée")
        self.assertContains(response, "@montlucon.fr")
        response = self.client.post(
            reverse("staff:notifications"),
            {"notification_email": "autre@gmail.com", "notify_each_event": "on", "digest_hour": "7"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Indiquez votre adresse de la collectivité, qui se termine par @montlucon.fr")
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.notification_email, "alice.perso@gmail.com")
        response = self.client.post(
            reverse("staff:notifications"),
            {"notification_email": "Alice.Martin@Montlucon.fr", "notify_each_event": "on", "digest_hour": "7"},
        )
        self.assertEqual(response.status_code, 302)

    def test_le_journal_garde_le_domaine_de_la_nouvelle_adresse(self):
        login(self.client, self.prof)
        self.client.post(
            reverse("staff:notifications"),
            {"notification_email": "alice@exemple-perso.fr", "notify_each_event": "on", "digest_hour": "7"},
        )
        event = SecurityEvent.objects.filter(kind="staff_notifications_updated").latest("at")
        self.assertEqual(event.detail["notification_domain"], "exemple-perso.fr")
        self.assertNotIn("alice@exemple-perso.fr", str(event.detail))

    def test_fiche_du_professeur_et_parametres(self):
        set_domains("montlucon.fr")
        login(self.client, self.admin)
        response = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertContains(response, "Aucun e-mail n&#x27;est envoyé à ce professeur")
        response = self.client.get(url("data_settings", subject="informations"))
        self.assertContains(response, url("teacher_edit", pk=self.teacher.pk))
        self.assertContains(response, "hors des domaines autorisés")

    def test_parametre_valide_et_journalise(self):
        login(self.client, self.admin)
        page = self.client.get(url("data_settings", subject="informations"))
        data = {key: value for key, value in page.context["form"].initial.items() if value is not None}
        data.update(notification_domains="@Montlucon.fr\n\nmontlucon.fr\nmairie-montluçon.fr")
        response = self.client.post(url("data_settings", subject="informations"), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SiteSettings.load().notification_domain_list(), ["montlucon.fr", "mairie-montluçon.fr"])
        data.update(notification_domains="montlucon.fr\nalice@gmail.com\npas un domaine")
        response = self.client.post(url("data_settings", subject="informations"), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "n&#x27;est pas un nom de domaine")
