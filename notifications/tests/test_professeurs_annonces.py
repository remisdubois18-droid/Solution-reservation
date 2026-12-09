"""Notifications aux professeurs : points relevés à la relecture des corrections de l'audit.

- bugs-fonctionnels#1 (côté professeur) : un « Nouveau rendez-vous » resté en file pendant une panne partait après
  l'annulation quand aucun e-mail rattaché au rendez-vous ne le remplaçait (annulation en masse : un seul récapitulatif
  détaché ; annulation par le professeur lui-même : rien). « Renvoyer » le faisait repartir, sans mention « périmé ».
- rgpd-donnees#1 : le départ d'un gestionnaire rattaché « par commodité » coupait les notifications d'un professeur
  sans compte Professeur ; la fiche d'un professeur à l'adresse hors domaines ne s'enregistrait plus ; aucune vue des
  domaines utilisés pour décider du réglage.
- bugs-fonctionnels#3 : un « déplacé » remplaçait une annonce pas encore partie ; le professeur lisait « Ancien
  horaire, annulé » pour un rendez-vous qu'on ne lui avait jamais annoncé.
"""

import datetime as dt
from unittest import mock

from django.core import mail as djmail
from django.test import TestCase
from django.urls import reverse

from administration.forms_admin import TeacherForm
from administration.tests.admin_helpers import login, messages_of, url
from administration.views_admin import requeue
from core import timeutils
from core.models import Booking, OutboundEmail, SiteSettings, StaffUser, Teacher
from core.services import booking as svc
from core.services import mail as mail_service
from core.tests.factories import make_teacher, make_user, next_weekday
from notifications import services as notif

Role = StaffUser.Role
Status = OutboundEmail.Status


class _Down:
    """Serveur de messagerie injoignable : l'ouverture de la connexion échoue."""

    def open(self):
        raise ConnectionRefusedError("serveur de messagerie injoignable")

    def close(self):
        pass


def send(now, up=True):
    if up:
        return notif.send_pending_emails(now=now)
    with mock.patch.object(notif, "get_connection", return_value=_Down()):
        return notif.send_pending_emails(now=now)


def student(email="famille@example.invalid"):
    return svc.StudentInput(
        student_last_name="D'Alembert-Le Goff", student_first_name="Zoé", email=email, instrument="Violon"
    )


def subjects_to(address):
    return [message.subject for message in djmail.outbox if message.to == [address]]


def set_domains(text):
    site = SiteSettings.load()
    site.notification_domains = text
    site.save()


class TeacherStaleAnnouncementTests(TestCase):
    """Une annonce au professeur ne part jamais après l'annulation du rendez-vous (ni après son début)."""

    ALICE = "alice@example.invalid"

    def setUp(self):
        self.teacher = make_teacher(
            "Alice Martin", notification_email=self.ALICE, notify_each_event=True, windows=((1, "09:00", "18:00"),)
        )
        self.manager = make_user(Role.MANAGER, contacts="all")
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 14, weeks_ahead=2)
        self.t0 = timeutils.now()

    def created_in_outage(self):
        """Réservation pendant une panne : le « Nouveau rendez-vous » au professeur échoue 5 fois."""
        booking, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=self.start, student=student(), now=self.t0
        )
        now = self.t0
        for _ in range(5):
            send(now, up=False)
            now = OutboundEmail.objects.get(kind="teacher_event").next_attempt_at
        return booking, now

    def announcement(self):
        return OutboundEmail.objects.get(kind="teacher_event", dedupe_key__startswith="teacher:created:")

    def test_annulation_en_masse_pendant_la_panne(self):
        booking, next_try = self.created_in_outage()
        cancel_at = self.t0 + dt.timedelta(minutes=30)
        result = svc.cancel_many(
            booking_ids=[booking.pk],
            allowed_teacher_ids={self.teacher.pk},
            actor=svc.Actor.staff(self.manager),
            reason="Absence du professeur",
            notify_family=True,
            now=cancel_at,
        )
        svc.notify_teachers_of_bulk(
            operation_id=77, booking_ids=result.cancelled, reason="Absence du professeur", actor=self.manager
        )
        send(cancel_at + dt.timedelta(minutes=5))
        send(next_try)
        received = subjects_to(self.ALICE)
        self.assertEqual(len(received), 1, received)
        self.assertIn("annulé", received[0])
        announcement = self.announcement()
        self.assertEqual(announcement.status, Status.CANCELLED)
        self.assertEqual(announcement.last_error, mail_service.CANCELLED_BOOKING_REASON)
        self.assertEqual(announcement.body_text, mail_service.CANCELLED_BODY)

    def test_annulation_par_le_professeur_lui_meme_pendant_la_panne(self):
        booking, next_try = self.created_in_outage()
        prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        svc.cancel_booking(
            booking_id=booking.pk,
            expected_version=None,
            actor=svc.Actor.staff(prof),
            now=self.t0 + dt.timedelta(minutes=30),
        )
        send(next_try)
        self.assertEqual(subjects_to(self.ALICE), [])
        self.assertEqual(self.announcement().status, Status.CANCELLED)

    def test_renvoyer_un_nouveau_rendez_vous_d_un_rendez_vous_annule(self):
        booking, _ = self.created_in_outage()
        OutboundEmail.objects.filter(kind="teacher_event").update(status=Status.FAILED)
        svc.cancel_many(
            booking_ids=[booking.pk],
            allowed_teacher_ids={self.teacher.pk},
            actor=svc.Actor.staff(self.manager),
            reason="",
            notify_family=False,
        )
        email = self.announcement()
        self.assertTrue(notif.skip_reason(email, timeutils.now()))
        self.assertEqual(requeue(OutboundEmail.objects.filter(pk=email.pk), timeutils.now()), 0)
        send(timeutils.now() + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(self.ALICE), [])

    def test_message_reste_en_echec_d_avant_la_correction(self):
        """Annonce en échec restée intacte (version précédente) pour un rendez-vous annulé : périmée partout."""
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        email = self.announcement()
        OutboundEmail.objects.filter(pk=email.pk).update(status=Status.FAILED, attempts=8)
        Booking.objects.filter(pk=booking.pk).update(status=Booking.Status.CANCELLED, cancelled_at=timeutils.now())
        email.refresh_from_db()
        self.assertEqual(notif.skip_reason(email, timeutils.now()), mail_service.CANCELLED_BOOKING_REASON)
        login(self.client, self.admin)
        html = self.client.get(url("mail")).content.decode()
        self.assertIn("ne partira pas", html)
        self.assertNotIn(url("mail_retry", pk=email.pk), html)
        detail = self.client.get(url("mail_detail", pk=email.pk))
        self.assertContains(detail, "n'est plus à jour")
        self.assertContains(detail, "Rendez-vous annulé depuis")
        self.assertNotContains(detail, url("mail_retry", pk=email.pk))
        self.assertContains(detail, url("mail_cancel", pk=email.pk))
        response = self.client.post(url("mail_retry", pk=email.pk), follow=True)
        self.assertIn("n'est plus à jour", " ".join(messages_of(response)))
        email.refresh_from_db()
        self.assertEqual(email.status, Status.CANCELLED)
        self.assertEqual(email.body_text, mail_service.CANCELLED_BODY)
        send(timeutils.now())
        self.assertEqual(subjects_to(self.ALICE), [])

    def test_rendez_vous_commence_le_nouveau_rendez_vous_ne_part_plus(self):
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        send(booking.starts_at + dt.timedelta(minutes=1))
        self.assertEqual(subjects_to(self.ALICE), [])
        self.assertIn("commencé", self.announcement().last_error)

    def test_rendez_vous_repris_par_un_collegue_sans_avis_de_retrait(self):
        """Alice déplace elle-même le rendez-vous chez Hugo : son « Nouveau rendez-vous » en file ne part plus.

        Elle en est l'auteur : son annonce est retirée dès le déplacement (elle a vu l'état du rendez-vous en agissant).
        """
        hugo = make_teacher("Hugo Bernard", notification_email="hugo@example.invalid", windows=((1, "09:00", "18:00"),))
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start,
            expected_version=None,
            actor=svc.Actor.staff(prof),
            new_teacher_id=hugo.pk,
        )
        announcement = self.announcement()
        self.assertEqual(announcement.status, Status.CANCELLED)
        self.assertEqual(announcement.last_error, mail_service.AUTHOR_REASON)
        send(timeutils.now())
        self.assertEqual(subjects_to(self.ALICE), [])
        self.assertEqual(len(subjects_to("hugo@example.invalid")), 1)

    def test_rendez_vous_repris_par_un_collegue_apres_arret_des_notifications(self):
        """Alice a coupé ses e-mails avant que le rendez-vous parte chez Hugo (aucun avis de retrait) : son
        « Nouveau rendez-vous » en file ne part plus, il est signalé périmé à l'envoi."""
        hugo = make_teacher("Hugo Bernard", notification_email="hugo@example.invalid", windows=((1, "09:00", "18:00"),))
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        self.teacher.notify_each_event = False
        self.teacher.save()
        svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start,
            expected_version=None,
            actor=svc.Actor.staff(make_user(Role.MANAGER)),
            new_teacher_id=hugo.pk,
        )
        self.assertIn("autre professeur", notif.skip_reason(self.announcement(), timeutils.now()))
        send(timeutils.now())
        self.assertEqual(subjects_to(self.ALICE), [])

    def test_retrait_et_annulation_partent_toujours(self):
        hugo = make_teacher("Hugo Bernard", notification_email="hugo@example.invalid", windows=((1, "09:00", "18:00"),))
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        send(timeutils.now())
        djmail.outbox.clear()
        svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start,
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
            new_teacher_id=hugo.pk,
        )
        svc.cancel_booking(booking_id=booking.pk, expected_version=None, actor=svc.Actor.staff(self.admin))
        send(timeutils.now())
        self.assertEqual([s.split(" :")[0] for s in subjects_to(self.ALICE)], ["Rendez-vous retiré de votre agenda"])
        self.assertEqual([s.split(" :")[0] for s in subjects_to("hugo@example.invalid")], ["Rendez-vous annulé"])

    def test_l_ancien_format_de_cle_reste_compris(self):
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=self.start, student=student())
        email = self.announcement()
        OutboundEmail.objects.filter(pk=email.pk).update(dedupe_key=f"teacher:created:{booking.pk}:v1")
        Booking.objects.filter(pk=booking.pk).update(status=Booking.Status.CANCELLED)
        email.refresh_from_db()
        self.assertEqual(mail_service.teacher_event(email), ("created", None))
        self.assertEqual(notif.skip_reason(email, timeutils.now()), mail_service.CANCELLED_BOOKING_REASON)

    def test_page_tout_renvoyer_cite_les_annonces_aux_professeurs(self):
        login(self.client, self.admin)
        response = self.client.get(url("mail_retry_all"))
        self.assertContains(response, "à un professeur pour un rendez-vous passé, annulé ou repris par un collègue")


class MovedBeforeAnnouncementTests(TestCase):
    """Un déplacement avant l'envoi de l'annonce : le professeur reçoit l'annonce au nouvel horaire."""

    def setUp(self):
        self.alice = make_teacher(
            "Alice Martin", notification_email="alice@example.invalid", windows=((1, "09:00", "18:00"),)
        )
        self.hugo = make_teacher(
            "Hugo Bernard", notification_email="hugo@example.invalid", windows=((1, "09:00", "18:00"),)
        )
        self.admin = make_user(Role.ADMIN, contacts="all")
        self.start = next_weekday(1, 9, weeks_ahead=2)

    def move(self, booking, hours, teacher=None):
        return svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=self.start + dt.timedelta(hours=hours),
            expected_version=None,
            actor=svc.Actor.staff(self.admin),
            new_teacher_id=teacher.pk if teacher else None,
        )

    def unsent(self, address):
        return list(
            OutboundEmail.objects.filter(to_address=address, status__in=mail_service.UNSENT_STATUSES).order_by("pk")
        )

    def test_nouveau_rendez_vous_pas_encore_parti_puis_deplace(self):
        booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        moved = self.move(booking, 2)
        pending = self.unsent("alice@example.invalid")
        self.assertEqual(len(pending), 1, [m.subject for m in pending])
        new_time = timeutils.format_time(moved.starts_at)
        self.assertTrue(pending[0].subject.startswith("Nouveau rendez-vous :"), pending[0].subject)
        self.assertIn(new_time, pending[0].subject)
        self.assertIn("Un nouveau rendez-vous a été réservé.", pending[0].body_text)
        self.assertNotIn("Ancien horaire", pending[0].body_text)
        send(timeutils.now())
        self.assertEqual(len(subjects_to("alice@example.invalid")), 1)

    def test_nouveau_rendez_vous_en_echec_puis_deplace(self):
        booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        OutboundEmail.objects.filter(kind="teacher_event").update(status=Status.FAILED, attempts=8)
        self.move(booking, 2)
        pending = self.unsent("alice@example.invalid")
        self.assertEqual([m.subject.split(" :")[0] for m in pending], ["Nouveau rendez-vous"])

    def test_scenario_complet_sans_envoi_entre_deux(self):
        """Création chez Alice, déplacement, déplacement chez Hugo, puis déplacement chez Hugo."""
        booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        self.move(booking, 1)
        self.move(booking, 3, teacher=self.hugo)
        last = self.move(booking, 4)
        to_hugo = self.unsent("hugo@example.invalid")
        self.assertEqual(len(to_hugo), 1, [m.subject for m in to_hugo])
        self.assertTrue(to_hugo[0].subject.startswith("Nouveau rendez-vous dans votre agenda"), to_hugo[0].subject)
        self.assertIn(timeutils.format_time(last.starts_at), to_hugo[0].subject)
        self.assertIn("C'est un nouveau rendez-vous pour vous.", to_hugo[0].body_text)
        self.assertNotIn("Ancien horaire", to_hugo[0].body_text)

    def test_annonce_deja_partie_le_deplacement_reste_un_deplacement(self):
        booking, _ = svc.create_booking(teacher_id=self.alice.pk, starts_at=self.start, student=student())
        send(timeutils.now())
        self.move(booking, 2)
        pending = self.unsent("alice@example.invalid")
        self.assertEqual(len(pending), 1)
        self.assertTrue(pending[0].subject.startswith("Rendez-vous déplacé"), pending[0].subject)
        self.assertIn("Ancien horaire, annulé", pending[0].body_text)


class TeacherLeftTests(TestCase):
    """Seul un compte Professeur représente le professeur : le départ d'un gestionnaire rattaché ne le coupe pas."""

    def setUp(self):
        self.teacher = make_teacher(
            "Bob Lefèvre-Saint-Amand",
            notification_email="bob@example.invalid",
            notify_each_event=True,
            windows=((1, "09:00", "18:00"),),
        )
        self.manager = make_user(Role.MANAGER, teacher=self.teacher, contacts="all")
        self.admin = make_user(Role.ADMIN, contacts="all")

    def test_gestionnaire_rattache_desactive_le_professeur_reste_prevenu(self):
        StaffUser.objects.filter(pk=self.manager.pk).update(is_active=False)
        self.assertFalse(mail_service.teacher_has_left(self.teacher))
        self.assertEqual(mail_service.teacher_address(self.teacher), "bob@example.invalid")
        svc.create_booking(teacher_id=self.teacher.pk, starts_at=next_weekday(1, 14, weeks_ahead=2), student=student())
        self.assertEqual(OutboundEmail.objects.filter(to_address="bob@example.invalid").count(), 1)

    def test_page_de_desactivation_du_gestionnaire_n_annonce_pas_de_coupure(self):
        login(self.client, self.admin)
        response = self.client.get(reverse("administration:user_deactivate", args=[self.manager.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "ne recevra plus aucun e-mail de notification")

    def test_fiche_du_professeur_sans_avertissement_apres_le_depart_du_gestionnaire(self):
        StaffUser.objects.filter(pk=self.manager.pk).update(is_active=False)
        login(self.client, self.admin)
        response = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertNotContains(response, "Aucun e-mail n&#x27;est envoyé à ce professeur")

    def test_compte_professeur_desactive_la_fiche_dit_quoi_faire(self):
        prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        login(self.client, self.admin)
        response = self.client.get(reverse("administration:user_deactivate", args=[prof.pk]))
        self.assertContains(response, "ne recevra plus aucun e-mail de notification")
        self.assertContains(response, "tant que son compte Professeur n&#x27;est pas réactivé")
        StaffUser.objects.filter(pk=prof.pk).update(is_active=False)
        response = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertContains(response, "son compte Professeur est désactivé")
        self.assertContains(response, reverse("administration:user_edit", kwargs={"pk": prof.pk}))


class StoredAddressOutsideDomainsTests(TestCase):
    """Une adresse déjà enregistrée hors des domaines n'empêche pas d'enregistrer les autres réglages."""

    def setUp(self):
        self.teacher = make_teacher(
            "Chloé N'Diaye", notification_email="chloe.perso@gmail.com", notify_each_event=True
        )
        set_domains("montlucon.fr")

    def form_data(self, **changes):
        form = TeacherForm(instance=self.teacher)
        data = {}
        for name, field in form.fields.items():
            value = form.initial.get(name, field.initial)
            if isinstance(value, bool):
                if value:
                    data[name] = "on"
            elif value is not None:
                data[name] = value
        data.update(changes)
        return data

    def test_renommer_un_professeur_garde_son_adresse(self):
        form = TeacherForm(data=self.form_data(display_name="Chloé N'Diaye-Ferrand"), instance=self.teacher)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.display_name, "Chloé N'Diaye-Ferrand")
        self.assertEqual(self.teacher.notification_email, "chloe.perso@gmail.com")
        self.assertEqual(mail_service.teacher_address(self.teacher), "")  # toujours rien envoyé

    def test_renommer_depuis_la_page_de_la_fiche(self):
        login(self.client, make_user(Role.ADMIN, contacts="all"))
        response = self.client.post(
            url("teacher_edit", pk=self.teacher.pk), self.form_data(display_name="Chloé N'Diaye-Ferrand")
        )
        self.assertEqual(response.status_code, 302)
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.display_name, "Chloé N'Diaye-Ferrand")

    def test_nouvelle_adresse_hors_domaines_toujours_refusee(self):
        form = TeacherForm(data=self.form_data(notification_email="chloe.autre@gmail.com"), instance=self.teacher)
        self.assertFalse(form.is_valid())
        self.assertIn("@montlucon.fr", form.errors["notification_email"][0])

    def test_nouvelle_adresse_de_la_collectivite_acceptee(self):
        form = TeacherForm(
            data=self.form_data(notification_email="Chloe.N'Diaye-Ferrand@montlucon.fr"), instance=self.teacher
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_nouveau_professeur_a_l_adresse_hors_domaines_refuse(self):
        data = self.form_data(display_name="Ana Souza", notification_email="ana@gmail.com", position=9)
        form = TeacherForm(data=data, instance=Teacher())
        self.assertFalse(form.is_valid())
        self.assertIn("notification_email", form.errors)

    def test_mes_notifications_couper_les_e_mails_sans_changer_d_adresse(self):
        prof = make_user(Role.PROFESSOR, teacher=self.teacher)
        login(self.client, prof)
        response = self.client.post(
            reverse("staff:notifications"),
            {"notification_email": "chloe.perso@gmail.com", "digest_hour": "7"},
        )
        self.assertEqual(response.status_code, 302)
        self.teacher.refresh_from_db()
        self.assertFalse(self.teacher.notify_each_event)
        self.assertContains(self.client.get(reverse("staff:notifications")), "n'est plus acceptée")
        response = self.client.post(
            reverse("staff:notifications"),
            {"notification_email": "chloe.autre@gmail.com", "notify_each_event": "on", "digest_hour": "7"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "se termine par @montlucon.fr")


class DomainsInUseTests(TestCase):
    """Réglage des domaines vide : la page des paramètres montre vers quelles messageries partent les noms des élèves."""

    def setUp(self):
        make_teacher("Alice Martin", notification_email="alice.martin@montlucon.fr")
        make_teacher("Hugo Bernard", notification_email="H.Bernard@Montlucon.FR")
        make_teacher("Chloé N'Diaye", notification_email="chloe.perso@gmail.com")
        make_teacher("Sans Adresse", notification_email="")
        login(self.client, make_user(Role.ADMIN, contacts="all"))

    def test_reglage_vide_domaines_et_nombres(self):
        html = self.client.get(url("data_settings", subject="informations")).content.decode()
        self.assertIn("<strong>montlucon.fr</strong>&nbsp;: 2", html)
        self.assertIn("<strong>gmail.com</strong>&nbsp;: 1", html)
        self.assertLess(html.index("montlucon.fr</strong>"), html.index("gmail.com</strong>"))
        self.assertIn("indiquez son domaine dans le champ ci-dessus", html)

    def test_reglage_rempli_la_page_liste_les_adresses_refusees(self):
        set_domains("montlucon.fr")
        html = self.client.get(url("data_settings", subject="informations")).content.decode()
        self.assertNotIn("<strong>montlucon.fr</strong>&nbsp;: 2", html)
        self.assertIn("hors des domaines autorisés", html)

    def test_domaines_separes_par_des_virgules_acceptes(self):
        page = self.client.get(url("data_settings", subject="informations"))
        data = {key: value for key, value in page.context["form"].initial.items() if value is not None}
        data.update(notification_domains="montlucon.fr, agglo-montluçon.fr ;@Montlucon.FR")
        response = self.client.post(url("data_settings", subject="informations"), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SiteSettings.load().notification_domain_list(), ["montlucon.fr", "agglo-montluçon.fr"])
        data.update(notification_domains="https://montlucon.fr")
        response = self.client.post(url("data_settings", subject="informations"), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sans adresse ni")
