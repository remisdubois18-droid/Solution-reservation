"""Audit du 21/12/2026, DRO-01 : un gestionnaire limité à certains agendas ne sort pas de son périmètre dans
l'administration.

Avant la correction, un gestionnaire « Ces agendas seulement » voyait, renvoyait et annulait les e-mails de tous les
agendas, bloquait les adresses d'une annulation en masse d'un autre agenda, modifiait, retirait, réordonnait et
supprimait la fiche de n'importe quel professeur, et lisait la fiche de tous les comptes. Chaque adresse hors de son
périmètre répond maintenant 404 ; un gestionnaire « Tous les agendas » et l'administrateur ne changent pas.
"""

import datetime as dt

from django.test import TestCase

from administration.tests.admin_helpers import login, make_mail, url
from core import timeutils
from core.models import BulkCancellation, OutboundEmail, StaffUser, Teacher
from core.tests.factories import make_booking, make_user

Role = StaffUser.Role


class PerimetreGestionnaireTests(TestCase):
    def setUp(self):
        self.mine = Teacher.objects.create(display_name="Prof du périmètre", position=1)
        self.other = Teacher.objects.create(display_name="Prof hors périmètre", position=2)
        self.manager = make_user(role=Role.MANAGER, all_teachers=False, contacts="all")
        self.manager.perimeter.set([self.mine])
        login(self.client, self.manager)
        start = timeutils.now() + dt.timedelta(days=3)
        self.booking_mine = make_booking(self.mine, start)
        self.booking_other = make_booking(self.other, start + dt.timedelta(hours=1), email="autre@example.invalid")
        failed = OutboundEmail.Status.FAILED
        self.mail_mine = make_mail(status=failed, booking=self.booking_mine)
        self.mail_other = make_mail(status=failed, booking=self.booking_other, to="autre@example.invalid")
        self.digest_mine = make_mail(
            status=failed, kind="teacher_digest", dedupe_key=f"digest:{self.mine.pk}:2026-12-21", to="p1@ex.invalid"
        )
        self.digest_other = make_mail(
            status=failed, kind="teacher_digest", dedupe_key=f"digest:{self.other.pk}:2026-12-21", to="p2@ex.invalid"
        )
        self.event_other = make_mail(
            status=failed,
            kind="teacher_event",
            dedupe_key=f"teacher:moved_out:{self.booking_mine.pk}:{self.other.pk}:v1",
            booking=self.booking_mine,
            to="p2@ex.invalid",
        )
        self.staff_mail = make_mail(status=failed, kind="staff_invitation", to="agent@ex.invalid")
        self.outsider = make_user(role=Role.READER, all_teachers=False)
        self.outsider.perimeter.set([self.other])
        self.insider = make_user(role=Role.READER, all_teachers=False)
        self.insider.perimeter.set([self.mine])

    # --- E-mails ---------------------------------------------------------------------------------

    def test_liste_des_e_mails_limitee(self):
        response = self.client.get(url("mail") + "?state=tous")
        self.assertEqual(response.status_code, 200)
        shown = {row["mail"].pk for row in response.context["rows"]}
        self.assertEqual(shown, {self.mail_mine.pk, self.digest_mine.pk})

    def test_e_mail_hors_perimetre_introuvable(self):
        for mail in (self.mail_other, self.digest_other, self.event_other, self.staff_mail):
            with self.subTest(mail=mail.kind):
                self.assertEqual(self.client.get(url("mail_detail", pk=mail.pk)).status_code, 404)
                self.assertEqual(self.client.post(url("mail_retry", pk=mail.pk)).status_code, 404)
                self.assertEqual(self.client.get(url("mail_cancel", pk=mail.pk)).status_code, 404)
                self.assertEqual(self.client.post(url("mail_cancel", pk=mail.pk)).status_code, 404)
                mail.refresh_from_db()
                self.assertEqual(mail.status, OutboundEmail.Status.FAILED)

    def test_e_mail_du_perimetre_accessible(self):
        self.assertEqual(self.client.get(url("mail_detail", pk=self.mail_mine.pk)).status_code, 200)
        self.assertEqual(self.client.get(url("mail_detail", pk=self.digest_mine.pk)).status_code, 200)

    def test_tout_renvoyer_ne_touche_que_le_perimetre(self):
        self.client.post(url("mail_retry_all"))
        for mail in (self.mail_other, self.digest_other, self.event_other, self.staff_mail):
            mail.refresh_from_db()
            self.assertEqual(mail.status, OutboundEmail.Status.FAILED)
        self.mail_mine.refresh_from_db()
        self.assertEqual(self.mail_mine.status, OutboundEmail.Status.PENDING)

    # --- Liste de blocage depuis une annulation en masse -----------------------------------------------

    def test_blocage_depuis_une_operation_hors_perimetre(self):
        operation = BulkCancellation.objects.create(
            key="1" * 32, reason="Fraude", cancelled_ids=[self.booking_mine.pk, self.booking_other.pk]
        )
        self.assertEqual(self.client.get(url("blocklist_from_operation", pk=operation.pk)).status_code, 404)
        response = self.client.post(url("blocklist_from_operation", pk=operation.pk), {"reason": "x"})
        self.assertEqual(response.status_code, 404)
        inside = BulkCancellation.objects.create(key="2" * 32, reason="Fraude", cancelled_ids=[self.booking_mine.pk])
        self.assertEqual(self.client.get(url("blocklist_from_operation", pk=inside.pk)).status_code, 200)

    # --- Professeurs -------------------------------------------------------------------------------

    def test_liste_des_professeurs_limitee(self):
        response = self.client.get(url("teachers"))
        self.assertEqual([row["teacher"].pk for row in response.context["rows"]], [self.mine.pk])

    def test_fiche_hors_perimetre_introuvable(self):
        pk = self.other.pk
        self.assertEqual(self.client.get(url("teacher_edit", pk=pk)).status_code, 404)
        self.assertEqual(self.client.post(url("teacher_edit", pk=pk), {"display_name": "Pirate"}).status_code, 404)
        self.assertEqual(self.client.post(url("teacher_toggle", pk=pk), {"active": "0"}).status_code, 404)
        self.assertEqual(self.client.post(url("teacher_move", pk=pk), {"direction": "up"}).status_code, 404)
        self.assertEqual(self.client.get(url("teacher_delete", pk=pk)).status_code, 404)
        self.assertEqual(self.client.post(url("teacher_delete", pk=pk)).status_code, 404)
        self.other.refresh_from_db()
        self.assertEqual((self.other.display_name, self.other.active), ("Prof hors périmètre", True))

    def test_ordre_des_professeurs_reserve_aux_agents_sans_limite(self):
        # L'ordre est celui que voient toutes les familles : il dépend de tous les agendas.
        self.assertEqual(self.client.get(url("teacher_order")).status_code, 403)
        self.assertEqual(self.client.post(url("teacher_move", pk=self.mine.pk), {"direction": "down"}).status_code, 403)

    def test_fiche_du_perimetre_accessible(self):
        self.assertEqual(self.client.get(url("teacher_edit", pk=self.mine.pk)).status_code, 200)

    # --- Comptes ----------------------------------------------------------------------------------

    def test_liste_des_comptes_limitee(self):
        response = self.client.get(url("users"))
        shown = {row["account"].pk for row in response.context["rows"]}
        self.assertIn(self.insider.pk, shown)
        self.assertIn(self.manager.pk, shown)
        self.assertNotIn(self.outsider.pk, shown)

    def test_fiche_d_un_compte_hors_perimetre_introuvable(self):
        self.assertEqual(self.client.get(url("user_edit", pk=self.outsider.pk)).status_code, 404)
        self.assertEqual(self.client.get(url("user_edit", pk=self.insider.pk)).status_code, 200)


class GestionnaireSansLimiteTests(TestCase):
    """Un gestionnaire « Tous les agendas » garde tout (aucun changement de comportement)."""

    def setUp(self):
        self.one = Teacher.objects.create(display_name="Un", position=1)
        self.two = Teacher.objects.create(display_name="Deux", position=2)
        self.manager = make_user(role=Role.MANAGER, all_teachers=True)
        login(self.client, self.manager)

    def test_tout_reste_visible(self):
        mail = make_mail(status=OutboundEmail.Status.FAILED, kind="staff_invitation")
        self.assertEqual(self.client.get(url("mail_detail", pk=mail.pk)).status_code, 200)
        self.assertEqual(self.client.get(url("teacher_edit", pk=self.two.pk)).status_code, 200)
        self.assertEqual(self.client.get(url("teacher_order")).status_code, 200)
        rows = self.client.get(url("teachers")).context["rows"]
        self.assertEqual(len(rows), 2)


class CreationParUnGestionnaireLimiteTests(TestCase):
    def test_le_professeur_cree_entre_dans_son_perimetre(self):
        from core.permissions import add_to_perimeter

        mine = Teacher.objects.create(display_name="Mien", position=1)
        manager = make_user(role=Role.MANAGER, all_teachers=False)
        manager.perimeter.set([mine])
        created = Teacher.objects.create(display_name="Nouveau", position=2)
        add_to_perimeter(manager, created)
        self.assertEqual(set(manager.perimeter.values_list("pk", flat=True)), {mine.pk, created.pk})


class ProfilSansRendezVousTests(TestCase):
    """Relecture de DRO-01 : un profil sans rendez-vous (« Rendez-vous des familles » en Aucun accès) ne voit aucun
    agenda ; son périmètre dans l'administration est alors celui de ses agendas choisis."""

    def setUp(self):
        from core.models import Profile

        self.mine = Teacher.objects.create(display_name="Choisi", position=1)
        self.other = Teacher.objects.create(display_name="Autre", position=2)
        self.profile = Profile.objects.create(
            code="reglages-seuls",
            name="Réglages seuls",
            bookings="none",
            availability="none",
            reports="none",
            teachers_admin="write",
            accounts_admin="write",
            settings_admin="write",
        )
        self.manager = make_user(role=Role.READER, all_teachers=False)
        self.manager.apply_profile(self.profile)
        self.manager.save()
        self.manager.perimeter.set([self.mine])
        login(self.client, self.manager)

    def test_fiche_de_son_agenda_choisi_accessible(self):
        self.assertEqual(self.client.get(url("teacher_edit", pk=self.mine.pk)).status_code, 200)
        self.assertEqual(self.client.get(url("teacher_edit", pk=self.other.pk)).status_code, 404)

    def test_compte_cache_n_est_pas_non_plus_gerable(self):
        from core import permissions

        hidden = make_user(role=Role.READER, all_teachers=False)
        hidden.apply_profile(self.profile)
        hidden.save()
        hidden.perimeter.set([self.other])
        self.assertFalse(permissions.account_in_perimeter(self.manager, hidden))
        self.assertFalse(permissions.can_manage_account(self.manager, hidden))
        self.assertEqual(self.client.get(url("user_edit", pk=hidden.pk)).status_code, 404)
        response = self.client.post(url("user_deactivate", pk=hidden.pk))
        self.assertEqual(response.status_code, 403)
        hidden.refresh_from_db()
        self.assertTrue(hidden.is_active)

    def test_liste_des_professeurs_et_comptes_de_ses_agendas(self):
        from core import permissions

        shown = {row["teacher"].pk for row in self.client.get(url("teachers")).context["rows"]}
        self.assertEqual(shown, {self.mine.pk})
        account = make_user(role=Role.READER, all_teachers=False)
        account.apply_profile(self.profile)
        account.save()
        account.perimeter.set([self.mine])
        self.assertTrue(permissions.can_manage_account(self.manager, account))
        self.assertEqual(self.client.get(url("user_edit", pk=account.pk)).status_code, 200)
        account.extra_managed.set([self.other])
        self.assertFalse(permissions.can_manage_account(self.manager, account))
