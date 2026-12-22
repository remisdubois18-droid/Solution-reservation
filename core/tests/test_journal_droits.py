"""Audit RGP-09 : une migration qui change des droits inscrit chaque compte touché au journal de sécurité
(core.journal_droits.RightsJournal), avec l'avant et l'après."""

from django.apps import apps as django_apps
from django.test import TestCase

from core.journal_droits import EVENT_KIND, RightsJournal
from core.models import Profile, SecurityEvent, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role


class RightsJournalTests(TestCase):
    def test_une_ligne_par_compte_touche(self):
        manager = make_user(Role.MANAGER, contacts="own")
        untouched = make_user(Role.READER)
        journal = RightsJournal(django_apps, "0099_essai", "Gestionnaires : toutes les coordonnées")
        journal.snapshot()
        StaffUser.objects.filter(pk=manager.pk).update(contacts_scope="all")
        self.assertEqual(journal.record(), 1)
        event = SecurityEvent.objects.get(kind=EVENT_KIND)
        self.assertEqual(event.user_id, manager.pk)
        self.assertEqual(event.detail["migration"], "0099_essai")
        self.assertEqual(event.detail["reason"], "Gestionnaires : toutes les coordonnées")
        self.assertEqual(event.detail["before"], {"contacts_scope": "own"})
        self.assertEqual(event.detail["after"], {"contacts_scope": "all"})
        self.assertFalse(SecurityEvent.objects.filter(kind=EVENT_KIND, user=untouched).exists())

    def test_droits_d_un_profil_changes(self):
        """Changer le profil lui-même change les droits de chacun de ses comptes, sans toucher à leur ligne."""
        profile = Profile.objects.create(code="essai", name="Essai", bookings="read")
        first, second = make_user(Role.READER), make_user(Role.READER)
        for account in (first, second):
            account.apply_profile(profile)
            account.save()
        journal = RightsJournal(django_apps, "0099_essai", "Essai")
        journal.snapshot()
        Profile.objects.filter(pk=profile.pk).update(privacy_admin="read")
        self.assertEqual(journal.record(), 2)
        for event in SecurityEvent.objects.filter(kind=EVENT_KIND):
            self.assertEqual(event.detail["before"], {"profil.privacy_admin": "none"})
            self.assertEqual(event.detail["after"], {"profil.privacy_admin": "read"})

    def test_agendas_geres_en_plus(self):
        from core.tests.factories import make_teacher

        teacher = make_teacher()
        account = make_user(Role.PROFESSOR)
        journal = RightsJournal(django_apps, "0099_essai", "Essai")
        journal.snapshot()
        account.extra_managed.add(teacher)
        self.assertEqual(journal.record(), 1)
        event = SecurityEvent.objects.get(kind=EVENT_KIND)
        self.assertEqual(event.detail["before"], {"extra_managed": []})
        self.assertEqual(event.detail["after"], {"extra_managed": [teacher.pk]})

    def test_rien_si_rien_ne_change(self):
        make_user(Role.ADMIN, contacts="all")
        journal = RightsJournal(django_apps, "0099_essai", "Essai")
        journal.snapshot()
        self.assertEqual(journal.record(), 0)
        self.assertFalse(SecurityEvent.objects.filter(kind=EVENT_KIND).exists())

    def test_record_sans_snapshot(self):
        with self.assertRaises(RuntimeError):
            RightsJournal(django_apps, "0099_essai", "Essai").record()

    def test_libelle_au_journal_de_securite(self):
        from administration.views_journal import event_label

        self.assertEqual(event_label(EVENT_KIND), "Droits d'un compte modifiés par une mise à jour")
