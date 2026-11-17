"""Suppression définitive d'un compte (accounts.services.delete_account) : règles du service.

Les pages de l'administration sont testées dans administration/tests/test_admin_suppression_compte.py.
"""

from django.db import models
from django.test import TestCase

from accounts import services
from core.models import (
    BlockedEmail,
    BookingEvent,
    BulkCancellation,
    DataAccessLog,
    SecurityEvent,
    StaffUser,
    deleted_account_label,
)
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

Role = StaffUser.Role


class RelationsTests(TestCase):
    def test_chaque_lien_vers_un_compte_garde_le_nom_ou_dit_pourquoi(self):
        """Un nouveau lien vers StaffUser (SET_NULL) doit recopier le nom à la suppression, ou être déclaré : sans cela,
        un agent supprimé y deviendrait anonyme, ou passerait pour une famille ou le système."""
        kept = {(model._meta.model_name, link) for model, link, _name, _email in services.KEPT_NAMES}
        declared = set(services.NAMES_KEPT_ELSEWHERE)
        for relation in StaffUser._meta.related_objects:
            if relation.many_to_many or relation.on_delete is not models.SET_NULL:
                continue
            key = (relation.related_model._meta.model_name, relation.field.name)
            with self.subTest(relation=key):
                self.assertIn(key, kept | declared)

    def test_ce_qui_part_avec_le_compte(self):
        """Seuls les éléments propres au compte partent avec lui (CASCADE) : codes de secours, sessions, rapports,
        affichage personnalisé de l'agenda, couleurs des catégories choisies par l'agent, ses rappels et la suite qu'il
        leur a donnée (version 0.6.2)."""
        cascade = {
            (relation.related_model._meta.model_name, relation.field.name)
            for relation in StaffUser._meta.related_objects
            if not relation.many_to_many and relation.on_delete is models.CASCADE
        }
        self.assertEqual(
            cascade,
            {
                ("staffrecoverycode", "user"),
                ("staffsession", "user"),
                ("savedreport", "owner"),
                ("agendadisplay", "user"),
                ("agendacategorycolor", "user"),
                ("agendareminder", "user"),
                ("agendareminderstate", "user"),
            },
        )


class DeleteAccountTests(TestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN)
        self.account = make_user(Role.MANAGER, is_active=False)

    def test_refus_compte_actif_soi_meme_deja_supprime(self):
        active = make_user(Role.READER)
        with self.assertRaisesMessage(ValueError, services.DELETE_ACTIVE_ACCOUNT):
            services.delete_account(active, by=self.admin)
        services.delete_account(self.account, by=self.admin)
        with self.assertRaisesMessage(ValueError, services.ACCOUNT_ALREADY_DELETED):
            services.delete_account(self.account, by=self.admin)
        self.assertTrue(StaffUser.objects.filter(pk=active.pk).exists())

    def test_noms_recopies_partout(self):
        name, email = self.account.full_name, self.account.email
        SecurityEvent.objects.create(kind="login_success", user=self.account)
        SecurityEvent.objects.create(kind="account_unlocked", user=self.admin, detail={"by": self.account.pk})
        SecurityEvent.objects.create(kind="account_unlocked", user=self.admin, detail={"by": self.admin.pk})
        DataAccessLog.objects.create(user=self.account, kind=DataAccessLog.Kind.LIST, count=3)
        BulkCancellation.objects.create(key="2" * 32, created_by=self.account, reason="Robots")
        BlockedEmail.objects.create(kind="domain", value="jetable.example", created_by=self.account)
        services.delete_account(self.account, by=self.admin)
        login = SecurityEvent.objects.get(kind="login_success")
        self.assertEqual((login.user_name, login.user_email, login.account_label), (name, email, f"{name} (compte supprimé)"))
        self.assertEqual(
            sorted(SecurityEvent.objects.filter(kind="account_unlocked").values_list("by_name", flat=True)), ["", name]
        )
        entry = DataAccessLog.objects.get()
        self.assertEqual((entry.agent_label, entry.agent_email), (f"{name} (compte supprimé)", email))
        self.assertEqual(BulkCancellation.objects.get().created_by_label, f"{name} (compte supprimé)")
        self.assertEqual(BlockedEmail.objects.get().created_by_label, f"{name} (compte supprimé)")
        # Les événements d'un compte qui existe gardent un nom vide (rien n'est recopié tant qu'il existe).
        self.assertFalse(SecurityEvent.objects.filter(user=self.admin).exclude(user_name="").exists())

    def test_famille_et_systeme_restent_sans_agent(self):
        SecurityEvent.objects.create(kind="public_booking_created", detail={"booking": 1})
        SecurityEvent.objects.create(kind="staff_booking_updated", user=self.account, detail={"booking": 1})
        services.delete_account(self.account, by=self.admin)
        self.assertEqual(
            list(SecurityEvent.without_agent().filter(detail__booking=1).values_list("kind", flat=True)),
            ["public_booking_created"],
        )

    def test_libelles(self):
        self.assertEqual(deleted_account_label("Jean Dupont"), "Jean Dupont (compte supprimé)")
        self.assertEqual(deleted_account_label(""), "Compte supprimé")

    def test_historique_des_rendez_vous(self):
        teacher = make_teacher()
        booking = make_booking(teacher, next_weekday(1))
        long_name = "N" * 150
        self.account.full_name = long_name
        self.account.save(update_fields=["full_name"])
        other = make_user(Role.READER)
        for actor, label in ((self.account, "Jean Dupont"), (self.account, ""), (self.account, long_name), (other, "Autre")):
            BookingEvent.objects.create(
                booking=booking, actor_type=BookingEvent.ActorType.STAFF, actor=actor, actor_label=label, action="updated"
            )
        BookingEvent.objects.create(booking=booking, actor_type="family", actor_label="Famille (lien personnel)",
                                    action="created")
        services.delete_account(self.account, by=self.admin)
        labels = list(BookingEvent.objects.order_by("pk").values_list("actor_label", flat=True))
        self.assertEqual(labels[0], "Jean Dupont (compte supprimé)")  # nom du moment de l'action, gardé
        self.assertEqual(labels[1], "N" * 132 + " (compte supprimé)")  # libellé vide : nom du compte, tronqué
        self.assertTrue(labels[2].endswith(" (compte supprimé)") and len(labels[2]) == 150)
        self.assertEqual(labels[3:], ["Autre", "Famille (lien personnel)"])
