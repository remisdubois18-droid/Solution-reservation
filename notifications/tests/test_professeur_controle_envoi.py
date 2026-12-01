"""Messages aux professeurs : la règle des domaines et du départ vaut aussi à l'envoi ; compte à double rôle.

Relecture de rgpd-donnees#1 : « rien ne part vers une adresse hors des domaines autorisés ni après le départ du
professeur » n'était contrôlé qu'à la mise en file. Un message en attente ou en échec après une panne, remis en file
par « Renvoyer » ou « Tout renvoyer », partait quand même (nom de l'élève vers une messagerie personnelle, ou vers un
professeur parti), sans que la file le signale.

Relecture de bugs-fonctionnels#2 : une directrice qui enseigne, avec un seul compte Administrateur rattaché à son
propre agenda et la même adresse, recevait un e-mail pour chacune de ses propres actions.
"""

import datetime as dt
from unittest import mock

from django.core import mail as djmail
from django.test import TestCase

from administration.tests.admin_helpers import login, url
from administration.views_admin import requeue
from core import timeutils
from core.models import OutboundEmail, SiteSettings, StaffUser
from core.services import booking as svc
from core.services import mail as mail_service
from core.tests.factories import make_teacher, make_user, next_weekday
from notifications import services as notif

Role = StaffUser.Role
Status = OutboundEmail.Status

PERSONAL = "alice.perso@gmail.com"
WORK = "alice.martin@montlucon.fr"


class _Down:
    def open(self):
        raise ConnectionRefusedError("serveur de messagerie injoignable")

    def close(self):
        pass


def send(now, up=True):
    if up:
        return notif.send_pending_emails(now=now)
    with mock.patch.object(notif, "get_connection", return_value=_Down()):
        return notif.send_pending_emails(now=now)


def fail_until_failed(now):
    """Panne longue : tout ce qui est en file finit en échec définitif. Renvoie l'heure atteinte."""
    for _ in range(4 * notif.MAX_ATTEMPTS):
        send(now, up=False)
        pending = OutboundEmail.objects.filter(status=Status.PENDING).order_by("next_attempt_at").first()
        if pending is None:
            return now
        now = max(now, pending.next_attempt_at)
    return now


def student(email="famille@example.invalid"):
    return svc.StudentInput(
        student_last_name="N'Diaye-Lefèbvre", student_first_name="Anaïs", email=email, instrument="Violoncelle"
    )


def set_domains(text):
    site = SiteSettings.load()
    site.notification_domains = text
    site.save()


def subjects_to(address):
    return [message.subject for message in djmail.outbox if message.to == [address]]


class TeacherRecipientAtSendTimeTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin",
            notification_email=PERSONAL,
            notify_each_event=True,
            notify_daily_digest=True,
            windows=((1, "09:00", "18:00"),),
        )
        self.account = make_user(Role.PROFESSOR, teacher=self.teacher, all_teachers=False)
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 14, weeks_ahead=2)
        self.t0 = timeutils.now()

    def failed_announcement(self):
        svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0)
        now = fail_until_failed(self.t0)
        email = OutboundEmail.objects.get(kind="teacher_event")
        self.assertEqual(email.status, Status.FAILED)
        return email, now

    def test_echec_puis_reglage_des_domaines_puis_tout_renvoyer(self):
        email, now = self.failed_announcement()
        set_domains("montlucon.fr")
        reason = notif.skip_reason(email, now)
        self.assertIn("hors des domaines autorisés (@montlucon.fr)", reason)
        self.assertIn("Enregistrez une adresse autorisée sur sa fiche", reason)
        # La file et le détail le montrent « Plus à jour », sans « Renvoyer ».
        login(self.client, self.admin)
        listing = self.client.get(url("mail"))
        self.assertContains(listing, "Plus à jour, ne partira pas")
        detail = self.client.get(url("mail_detail", pk=email.pk))
        self.assertContains(detail, "n'est plus à jour")
        self.assertNotContains(detail, url("mail_retry", pk=email.pk))
        self.assertContains(detail, url("mail_cancel", pk=email.pk))
        self.assertContains(detail, url("teacher_edit", pk=self.teacher.pk))  # issue : corriger l'adresse sur la fiche
        # « Tout renvoyer » : rien ne part vers la messagerie personnelle.
        confirm = self.client.get(url("mail_retry_all"))
        self.assertContains(confirm, "pas dans les domaines autorisés ou a changé depuis")
        self.client.post(url("mail_retry_all"))
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(PERSONAL), [])
        email.refresh_from_db()
        self.assertEqual(email.status, Status.CANCELLED)
        self.assertEqual(email.body_text, mail_service.CANCELLED_BODY)
        self.assertIn("hors des domaines autorisés", email.last_error)

    def test_en_attente_puis_reglage_des_domaines(self):
        svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0)
        send(self.t0, up=False)
        set_domains("montlucon.fr")
        send(self.t0 + dt.timedelta(hours=1))
        self.assertEqual(subjects_to(PERSONAL), [])
        self.assertEqual(len(subjects_to("famille@example.invalid")), 1)  # la famille, elle, est prévenue

    def test_echec_puis_depart_du_professeur(self):
        email, now = self.failed_announcement()
        self.account.is_active = False
        self.account.save()
        self.assertEqual(notif.skip_reason(email, now), notif.TEACHER_LEFT_REASON)
        self.assertEqual(requeue(OutboundEmail.objects.all(), now), 2)
        send(now + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(PERSONAL), [])

    def test_echec_puis_changement_d_adresse_par_le_professeur(self):
        email, now = self.failed_announcement()
        self.teacher.notification_email = WORK
        self.teacher.save()
        self.assertEqual(notif.skip_reason(email, now), notif.TEACHER_ADDRESS_CHANGED_REASON)
        requeue(OutboundEmail.objects.all(), now)
        send(now + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(PERSONAL), [])
        # Les e-mails suivants partent à la nouvelle adresse.
        booking = OutboundEmail.objects.get(pk=email.pk).booking
        svc.cancel_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=svc.Actor.staff(self.admin),
            reason="",
        )
        send(timeutils.now() + dt.timedelta(minutes=2))
        self.assertEqual(len(subjects_to(WORK)), 1)

    def test_recapitulatif_bulk_et_effacement_controles_a_l_envoi(self):
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        send(timeutils.now() + dt.timedelta(seconds=5))
        djmail.outbox.clear()
        digest = mail_service.enqueue(
            notif.DIGEST_KIND,
            PERSONAL,
            {"teacher": self.teacher, "today_lines": [], "tomorrow_lines": [], "changes": []},
            notif.digest_key(self.teacher, timeutils.local_today()),
        )
        svc.notify_teachers_of_bulk(operation_id=41, booking_ids=[booking.pk], reason="Absence", actor=self.admin)
        svc.notify_teachers_of_erasure([booking])
        queued = OutboundEmail.objects.filter(status=Status.PENDING, kind__in=mail_service.TEACHER_KINDS)
        self.assertEqual(
            sorted(queued.values_list("kind", flat=True)),
            ["teacher_bulk_cancelled", "teacher_digest", "teacher_erasure_cancelled"],
        )
        self.assertEqual({mail_service.teacher_recipient(email) for email in queued}, {self.teacher.pk})
        self.assertIsNotNone(digest)
        set_domains("montlucon.fr")
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(PERSONAL), [])
        self.assertEqual(OutboundEmail.objects.filter(status=Status.CANCELLED, kind__in=mail_service.TEACHER_KINDS)
                         .exclude(kind="teacher_event").count(), 3)

    def test_ancienne_forme_de_cle_controlee(self):
        """Message mis en file avant cette version (clé sans professeur) : le professeur du rendez-vous est contrôlé."""
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        email = OutboundEmail.objects.get(kind="teacher_event")
        email.dedupe_key = f"teacher:created:{booking.pk}:v{booking.version}"
        email.save()
        self.assertEqual(mail_service.teacher_recipient(email), self.teacher.pk)
        set_domains("montlucon.fr")
        self.assertIn("hors des domaines autorisés", notif.skip_reason(email, timeutils.now()))

    # --- Non-régression : ce qui doit toujours partir --------------------------------------------------------------

    def test_adresse_autorisee_et_majuscules(self):
        self.teacher.notification_email = "Alice.Martin@Montlucon.FR"
        self.teacher.save()
        set_domains("montlucon.fr")
        email, now = self.failed_announcement()
        self.assertIsNone(notif.skip_reason(email, now))
        requeue(OutboundEmail.objects.all(), now)
        send(now + dt.timedelta(minutes=1))
        self.assertEqual(len(subjects_to("Alice.Martin@Montlucon.FR")), 1)

    def test_professeur_sans_compte_toujours_prevenu(self):
        """Professeur sans compte Professeur (adresse saisie par l'administrateur) : renvoyé normalement."""
        self.account.delete()
        email, now = self.failed_announcement()
        self.assertIsNone(notif.skip_reason(email, now))
        requeue(OutboundEmail.objects.all(), now)
        send(now + dt.timedelta(minutes=1))
        self.assertEqual(len(subjects_to(PERSONAL)), 1)

    def test_message_aux_familles_et_agents_non_concernes(self):
        email = OutboundEmail.objects.create(
            kind="staff_invitation", dedupe_key="staff:test", to_address="x@gmail.com", subject="s", body_text="b\n"
        )
        set_domains("montlucon.fr")
        self.assertIsNone(mail_service.teacher_recipient(email))
        self.assertIsNone(notif.skip_reason(email, timeutils.now()))


class DomainesRemplisApresCoupTests(TestCase):
    """Domaines autorisés remplis APRÈS l'enregistrement des adresses (audit du 27 novembre 2026, point 4).

    La règle s'applique au moment de l'envoi et à chaque nouvelle mise en file, adresses déjà enregistrées comprises ;
    aucune adresse n'est modifiée ; ce qui ne part pas se voit (file des e-mails, Paramètres, tableau de bord).
    """

    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin", notification_email=PERSONAL, notify_each_event=True, windows=((1, "09:00", "18:00"),)
        )
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 14, weeks_ahead=2)

    def test_adresse_enregistree_avant_le_reglage(self):
        svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        queued = OutboundEmail.objects.get(kind="teacher_event")
        self.assertEqual((queued.status, queued.to_address), (Status.PENDING, PERSONAL))
        set_domains("montlucon.fr")
        # À l'envoi : le message déjà en file ne part pas, et la raison reste lisible dans la file des e-mails.
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(PERSONAL), [])
        queued.refresh_from_db()
        self.assertEqual(queued.status, Status.CANCELLED)
        self.assertIn("hors des domaines autorisés (@montlucon.fr)", queued.last_error)
        # Nouvel événement : rien n'est mis en file pour cette adresse ; la famille, elle, est prévenue.
        svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start + dt.timedelta(hours=1), student=student("b@example.invalid")
        )
        self.assertEqual(OutboundEmail.objects.filter(kind="teacher_event").count(), 1)
        self.assertTrue(OutboundEmail.objects.filter(to_address="b@example.invalid").exists())
        # Aucune adresse modifiée en silence.
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.notification_email, PERSONAL)
        # L'administrateur le voit : Paramètres (liste des professeurs concernés) et tableau de bord.
        login(self.client, self.admin)
        settings_page = self.client.get(url("data_settings", subject="informations")).content.decode()
        self.assertIn("aucun e-mail ne leur est envoyé", settings_page)
        self.assertIn(url("teacher_edit", pk=self.teacher.pk), settings_page)
        home = self.client.get(url("home")).content.decode()
        self.assertIn("1 adresse de notification hors des domaines autorisés", home)
        # Page « E-mails » (filtre « Tous » : un message annulé n'est plus « À traiter ») : il est « Annulé », avec sa
        # raison.
        self.assertContains(
            self.client.get(url("mail"), {"state": "tous"}), "hors des domaines autorisés (@montlucon.fr) : message non envoyé"
        )

    def test_liste_vide_aucune_restriction_dite_clairement(self):
        login(self.client, self.admin)
        settings_page = self.client.get(url("data_settings", subject="informations")).content.decode()
        self.assertIn('id="domaines-non-restreints"', settings_page)
        self.assertIn("Aucun domaine indiqué&nbsp;: aucune restriction.", settings_page)
        self.assertIn("La règle est vérifiée à chaque envoi, y compris pour les adresses déjà enregistrées", settings_page)
        self.assertNotIn("hors des domaines autorisés", self.client.get(url("home")).content.decode())
        set_domains("montlucon.fr")
        self.assertNotIn('id="domaines-non-restreints"', self.client.get(url("data_settings", subject="informations")).content.decode())


class DualRoleAuthorTests(TestCase):
    """Directrice qui enseigne : un seul compte Administrateur rattaché à son propre agenda."""

    def setUp(self):
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.teacher = make_teacher(
            "Directrice Prof",
            notification_email=self.admin.email.upper(),  # même adresse, majuscules différentes
            notify_each_event=True,
            windows=((1, "09:00", "18:00"),),
        )
        self.admin.teacher = self.teacher
        self.admin.save()
        self.start = next_weekday(1, 15, weeks_ahead=2)

    def test_meme_adresse_aucun_e_mail_pour_ses_propres_actions(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), actor=svc.Actor.staff(self.admin)
        )
        booking.refresh_from_db()
        booking = svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start + dt.timedelta(hours=1),
            expected_version=booking.version,
            actor=svc.Actor.staff(self.admin),
        )
        svc.cancel_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=svc.Actor.staff(self.admin), reason=""
        )
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(self.teacher.notification_email), [])
        self.assertTrue(mail_service.is_author(self.admin, self.teacher))

    def test_meme_adresse_annulation_en_masse(self):
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), actor=svc.Actor.staff(self.admin)
        )
        svc.notify_teachers_of_bulk(operation_id=9, booking_ids=[booking.pk], reason="Absence", actor=self.admin)
        self.assertFalse(OutboundEmail.objects.filter(kind="teacher_bulk_cancelled").exists())

    def test_gestionnaire_rattache_avec_une_autre_adresse_reste_un_tiers(self):
        """Gestionnaire rattaché « par commodité » (adresse différente) : le professeur est prévenu."""
        teacher = make_teacher(
            "Hugo Bernard", notification_email="hugo@example.invalid", notify_each_event=True,
            windows=((1, "09:00", "18:00"),),
        )
        manager = make_user(Role.MANAGER, teacher=teacher, contacts="all")
        self.assertFalse(mail_service.is_author(manager, teacher))
        svc.create_booking(
            teacher_id=teacher.pk, starts_at=self.start, student=student(), actor=svc.Actor.staff(manager)
        )
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual(len(subjects_to("hugo@example.invalid")), 1)

    def test_compte_meme_adresse_rattache_a_un_autre_professeur(self):
        """Même adresse mais rattaché à un autre agenda : ce n'est pas l'auteur pour ce professeur."""
        other = make_teacher("Autre Prof", notification_email="autre@example.invalid", windows=((1, "09:00", "18:00"),))
        self.admin.teacher = other
        self.admin.save()
        self.assertFalse(mail_service.is_author(self.admin, self.teacher))

    def test_compte_desactive_n_est_pas_auteur(self):
        self.admin.is_active = False
        self.assertFalse(mail_service.is_author(self.admin, self.teacher))
