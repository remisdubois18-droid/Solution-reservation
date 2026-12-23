"""Chantier 14 de l'audit du 21/12/2026 : effacement, demandes, durées (part technique).

- RGP-06 : un rendez-vous anonymisé ne garde ni sa référence, ni son heure, ni son historique horodaté.
- RGP-08 : la purge de nuit ne supprime plus en silence une demande de la famille encore en attente.
- RGP-12 : la commande erase_personal_data exige le numéro de dossier et crée le reçu.
- RGP-13 : les fermetures et créneaux ponctuels terminés sont purgés avec la durée de conservation.
- RGP-15 : le lien personnel peut expirer un nombre de jours réglable après le rendez-vous.
"""

import datetime as dt
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from administration.tests.admin_helpers import login
from core import timeutils
from core.models import (
    AvailabilityException,
    Booking,
    BookingEvent,
    FamilyRequest,
    OutboundEmail,
    PersonalSlot,
    PrivacyRequest,
    SecurityEvent,
    SiteSettings,
)
from core.services import family_requests, priority, tokens
from core.services.booking import ERASURE_TEACHER_KIND
from core.tests.factories import make_booking, make_teacher, make_user
from notifications import services
from notifications.tests.helpers import NotificationTestCase, paris

# « Aujourd'hui » : mardi 15 juin 2027, 12 mois de conservation par défaut.
NOW = paris(2027, 6, 15, 12, 0)


class AuditTestCase(NotificationTestCase):
    def ended(self, months_ago, **extra):
        """Rendez-vous terminé il y a `months_ago` mois (et quelques jours), un mardi 14 h 37 de son mois."""
        start = services.months_before(NOW, months_ago) - dt.timedelta(days=3)
        start = start.replace(hour=14, minute=37, second=0, microsecond=0)
        booking = self.booking_at(start, created=start - dt.timedelta(days=10, hours=3, minutes=11), **extra)
        BookingEvent.objects.create(
            booking=booking, actor_type="family", actor_label="Famille", action="created", changes={"teacher": "x"}
        )
        return booking


class AnonymisationRenforceeTests(AuditTestCase):
    """RGP-06."""

    def test_reference_remplacee_par_une_valeur_aleatoire(self):
        booking = self.ended(13)
        old_reference = booking.reference
        report = services.purge_old_data(now=NOW)
        booking.refresh_from_db()
        self.assertNotEqual(booking.reference, old_reference)
        self.assertTrue(booking.reference.startswith(services.ANONYMIZED_REFERENCE_PREFIX))
        self.assertFalse(Booking.objects.filter(reference=old_reference).exists())
        # La référence d'origine reste dans le compte rendu (reçu, rejeu après une restauration).
        self.assertEqual(report.references, [old_reference])

    def test_dates_arrondies(self):
        booking = self.ended(13, status=Booking.Status.CANCELLED)
        Booking.objects.filter(pk=booking.pk).update(cancelled_at=booking.starts_at - dt.timedelta(days=2, hours=5))
        booking.refresh_from_db()
        month = timeutils.to_local(booking.starts_at).date().replace(day=1)
        cancel_month = timeutils.to_local(booking.cancelled_at).date().replace(day=1)
        created_day = timeutils.to_local(booking.created_at).date()
        services.purge_old_data(now=NOW)
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, timeutils.aware(month, dt.time(0, 0)))
        self.assertEqual(booking.duration, 30)  # la durée est gardée pour les statistiques
        self.assertEqual(booking.cancelled_at, timeutils.aware(cancel_month, dt.time(0, 0)))
        self.assertEqual(booking.created_at, timeutils.aware(created_day, dt.time(0, 0)))
        # Au mois : le jour de l'anonymisation redonnerait celui du rendez-vous (fin + durée de conservation).
        self.assertEqual(booking.updated_at, paris(2027, 6, 1))
        self.assertEqual(booking.anonymized_at, paris(2027, 6, 1))
        self.assertIsNone(booking.idempotency_key)

    def test_historique_reduit_a_une_ligne(self):
        booking = self.ended(13)
        BookingEvent.objects.create(
            booking=booking, actor_type="staff", actor_label="Agent 1", action="moved", changes={"avant": {}}
        )
        services.purge_old_data(now=NOW)
        events = list(BookingEvent.objects.filter(booking=booking))
        self.assertEqual([event.action for event in events], [BookingEvent.Action.ANONYMIZED])
        self.assertEqual(events[0].at, paris(2027, 6, 1))
        self.assertEqual(events[0].changes, {"conservation_mois": 12})

    def test_l_annulation_garde_son_auteur_sans_nom_pour_les_rapports(self):
        booking = self.ended(13, status=Booking.Status.CANCELLED)
        agent = make_user()
        BookingEvent.objects.create(
            booking=booking, actor_type="staff", actor=agent, actor_label="Agent 1", action="cancelled",
            changes={"motif": "Hospitalisée"},
        )
        services.purge_old_data(now=NOW)
        cancelled = BookingEvent.objects.get(booking=booking, action=BookingEvent.Action.CANCELLED)
        self.assertEqual(cancelled.actor_type, "staff")
        self.assertIsNone(cancelled.actor)
        self.assertEqual(cancelled.actor_label, "")
        self.assertEqual(cancelled.changes, {})
        self.assertEqual(timeutils.to_local(cancelled.at).day, 1)

    def test_deux_rendez_vous_du_meme_mois_se_superposent_sans_erreur(self):
        first = self.ended(13)
        second = self.booking_at(first.starts_at + dt.timedelta(hours=1))
        report = services.purge_old_data(now=NOW)
        self.assertEqual(report.bookings, 2)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.starts_at, second.starts_at)

    def test_le_lien_remplace_par_est_rompu(self):
        replacing = self.booking_at(services.months_before(NOW, 3), student_last_name="Autre")
        old = self.ended(13, status=Booking.Status.CANCELLED)
        Booking.objects.filter(pk=old.pk).update(replaced_by=replacing)
        BookingEvent.objects.create(
            booking=old, actor_type="system", action="cancelled",
            changes={priority.REPLACED_BY_KEY: replacing.reference},
        )
        # Dans l'autre sens : un rendez-vous encore conservé, remplacé par celui qu'on anonymise.
        kept = self.booking_at(services.months_before(NOW, 2), status=Booking.Status.CANCELLED)
        Booking.objects.filter(pk=kept.pk).update(replaced_by=old)
        event = BookingEvent.objects.create(
            booking=kept, actor_type="system", action="cancelled", changes={priority.REPLACED_BY_KEY: old.reference}
        )
        services.purge_old_data(now=NOW)
        old.refresh_from_db()
        kept.refresh_from_db()
        event.refresh_from_db()
        self.assertIsNone(old.replaced_by_id)
        self.assertIsNone(kept.replaced_by_id)
        self.assertEqual(event.changes[priority.REPLACED_BY_KEY], services.ERASED)

    def test_une_ancienne_anonymisation_est_reprise_une_fois(self):
        """Rendez-vous anonymisé par une version antérieure : référence et heure d'origine, historique complet."""
        booking = self.ended(20)
        old_reference = booking.reference
        anonymized_at = NOW - dt.timedelta(days=200, hours=3)
        Booking.objects.filter(pk=booking.pk).update(
            anonymized_at=anonymized_at, student_last_name="Anonymisé", student_first_name="Anonymisé"
        )
        BookingEvent.objects.create(
            booking=booking, actor_type="system", actor_label="Purge automatique", action="anonymized",
            changes={"conservation_mois": 12}, at=anonymized_at,
        )
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.bookings, report.reinforced), (0, 1))
        booking.refresh_from_db()
        self.assertTrue(booking.reference.startswith(services.ANONYMIZED_REFERENCE_PREFIX))
        self.assertNotEqual(booking.reference, old_reference)
        self.assertEqual(timeutils.to_local(booking.starts_at).day, 1)
        self.assertEqual(booking.anonymized_at, timeutils.aware(timeutils.to_local(anonymized_at).date().replace(day=1), dt.time()))
        events = list(BookingEvent.objects.filter(booking=booking))
        self.assertEqual([event.action for event in events], ["anonymized"])
        self.assertEqual(events[0].changes, {"conservation_mois": 12})
        # Une seule fois : la purge suivante ne la reprend pas.
        reference = booking.reference
        self.assertEqual(services.purge_old_data(now=NOW).reinforced, 0)
        booking.refresh_from_db()
        self.assertEqual(booking.reference, reference)

    def test_effacement_a_la_demande_aussi(self):
        booking = make_booking(self.teacher, timeutils.now() - dt.timedelta(days=3), email="famille@example.invalid")
        old_reference = booking.reference
        report = services.erase_personal_data(reference=old_reference)
        booking.refresh_from_db()
        self.assertEqual(report.references, [old_reference])
        self.assertNotEqual(booking.reference, old_reference)
        self.assertEqual(timeutils.to_local(booking.starts_at).day, 1)

    def test_le_professeur_est_prevenu_avec_la_vraie_date(self):
        """L'anonymisation ramène le début au 1er du mois : l'e-mail au professeur garde la date annulée."""
        start = timeutils.now().replace(microsecond=0) + dt.timedelta(days=20)
        start = start.replace(hour=15, minute=30, second=0)
        booking = make_booking(self.teacher, start, email="famille@example.invalid")
        services.erase_personal_data(reference=booking.reference, cancel_future=True)
        email = OutboundEmail.objects.get(kind=ERASURE_TEACHER_KIND)
        day = timeutils.format_day(timeutils.to_local(start).date())
        self.assertIn(day.lower(), email.body_text.lower())
        self.assertIn(timeutils.format_time(start), email.body_text)

    def test_le_recapitulatif_du_professeur_dit_l_annulation_puis_la_purge_finit(self):
        """Effacement d'un rendez-vous à venir : la référence change tout de suite, mais la date reste exacte le temps
        que le récapitulatif quotidien du professeur dise l'annulation ; la purge de nuit finit ensuite."""
        start = timeutils.now().replace(microsecond=0) + dt.timedelta(days=5)
        booking = make_booking(self.teacher, start, email="famille@example.invalid")
        old_reference = booking.reference
        services.erase_personal_data(reference=old_reference, cancel_future=True)
        booking.refresh_from_db()
        self.assertTrue(booking.reference.startswith(services.DEFERRED_REFERENCE_PREFIX))
        self.assertEqual(booking.starts_at, start)
        changes = services._recent_changes(self.teacher, timeutils.now() + dt.timedelta(minutes=5))
        self.assertEqual([change.label for change in changes], ["Annulation"])
        # Le lendemain du délai du récapitulatif : la purge de nuit floute dates et historique.
        later = timeutils.now() + services.DIGEST_WINDOW + dt.timedelta(hours=1)
        self.assertEqual(services.purge_old_data(now=later).reinforced, 1)
        booking.refresh_from_db()
        self.assertTrue(booking.reference.startswith(services.ANONYMIZED_REFERENCE_PREFIX))
        self.assertEqual(timeutils.to_local(booking.starts_at).day, 1)
        self.assertEqual(
            sorted(BookingEvent.objects.filter(booking=booking).values_list("action", flat=True)),
            ["anonymized", "cancelled"],
        )

    def test_journal_de_securite_et_rappels_detaches(self):
        from core.models import AgendaReminder, AgendaReminderState

        booking = self.ended(13)
        agent = make_user()
        family = SecurityEvent.objects.create(kind="personal_cancel", ip="192.0.2.1", detail={"booking": booking.pk})
        staff = SecurityEvent.objects.create(
            kind="staff_booking_cancelled", user=agent, ip="192.0.2.2", detail={"booking": booking.pk}
        )
        AgendaReminder.objects.create(user=agent, booking=booking, minutes=15)
        AgendaReminderState.objects.create(
            user=agent, key=f"booking-{booking.pk}-15-{int(booking.starts_at.timestamp())}", expires_at=NOW
        )
        services.purge_old_data(now=NOW)
        family.refresh_from_db()
        staff.refresh_from_db()
        self.assertEqual((family.detail, family.ip), ({}, None))
        # Les actions des agents gardent leur trace (purgée avec le journal).
        self.assertEqual(staff.detail, {"booking": booking.pk})
        self.assertFalse(AgendaReminder.objects.filter(booking=booking).exists())
        self.assertFalse(AgendaReminderState.objects.exists())

    def test_la_reference_d_origine_effacee_de_l_historique_du_rendez_vous_prioritaire(self):
        old = self.ended(13, status=Booking.Status.CANCELLED)
        replacing = self.booking_at(services.months_before(NOW, 3), student_last_name="Autre")
        event = BookingEvent.objects.create(
            booking=replacing, actor_type="family", action="created", changes={priority.REPLACES_KEY: old.reference}
        )
        services.purge_old_data(now=NOW)
        event.refresh_from_db()
        self.assertEqual(event.changes[priority.REPLACES_KEY], services.ERASED)

    def test_l_agenda_ne_dessine_plus_un_rendez_vous_anonymise(self):
        booking = self.ended(13)
        services.purge_old_data(now=NOW)
        booking.refresh_from_db()
        admin = make_user("admin", contacts="all")
        client = login(Client(), admin)
        monday = timeutils.to_local(booking.starts_at).date()
        monday -= dt.timedelta(days=monday.weekday())
        response = client.get(reverse("staff:agenda"), {"semaine": monday.isoformat(), "prof": self.teacher.pk})
        self.assertNotContains(response, booking.reference)


class DemandesEnAttenteTests(AuditTestCase):
    """RGP-08."""

    def test_la_purge_attend_le_traitement_de_la_demande(self):
        booking = self.ended(13)
        request = FamilyRequest.objects.create(booking=booking, kind=FamilyRequest.Kind.ACCESS, created_at=NOW)
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.bookings, report.held_for_requests), (0, 1))
        booking.refresh_from_db()
        self.assertIsNone(booking.anonymized_at)
        self.assertTrue(FamilyRequest.objects.filter(pk=request.pk).exists())
        self.assertEqual(list(services.held_for_requests(NOW)), [booking])
        # Traitée : la purge suivante anonymise.
        FamilyRequest.objects.filter(pk=request.pk).update(handled_at=NOW)
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.bookings, report.held_for_requests), (1, 0))
        self.assertFalse(FamilyRequest.objects.filter(pk=request.pk).exists())

    def test_toute_la_fiche_est_gardee(self):
        """La demande vise tous les rendez-vous de la même adresse : aucun n'est anonymisé tant qu'elle attend."""
        linked = self.booking_at(services.months_before(NOW, 2), email="famille@example.invalid")
        older = self.ended(14, email="famille@example.invalid")
        other_family = self.ended(15, email="autre@example.invalid")
        FamilyRequest.objects.create(booking=linked, kind=FamilyRequest.Kind.ACCESS, created_at=NOW)
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.bookings, report.held_for_requests), (1, 1))
        self.assertIsNone(Booking.objects.get(pk=older.pk).anonymized_at)
        self.assertIsNotNone(Booking.objects.get(pk=other_family.pk).anonymized_at)

    def test_adresse_corrigee_pendant_la_demande_la_fiche_reste_gardee(self):
        linked = self.booking_at(services.months_before(NOW, 2), email="famile@example.invalid")
        older = self.ended(14, email="famile@example.invalid")
        request, _created = family_requests.submit(linked, FamilyRequest.Kind.RECTIFICATION, now=NOW)
        Booking.objects.filter(pk=linked.pk).update(email="famille@example.invalid")
        moved = self.ended(15, email="famille@example.invalid")
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.bookings, report.held_for_requests), (0, 2))
        family_requests.mark_handled(FamilyRequest.objects.filter(pk=request.pk), make_user("admin"), now=NOW)
        request.refresh_from_db()
        self.assertEqual(request.email, "")
        self.assertEqual(services.purge_old_data(now=NOW).bookings, 2)
        for booking in (older, moved):
            self.assertIsNotNone(Booking.objects.get(pk=booking.pk).anonymized_at)

    def test_l_effacement_retire_aussi_l_adresse_gardee_par_la_demande(self):
        linked = self.booking_at(services.months_before(NOW, 2), email="famile@example.invalid")
        self.ended(3, email="famile@example.invalid")
        request, _created = family_requests.submit(linked, FamilyRequest.Kind.ACCESS, now=NOW)
        Booking.objects.filter(pk=linked.pk).update(email="famille@example.invalid")
        services.erase_personal_data(email="Famile@example.invalid", now=NOW)
        request.refresh_from_db()
        self.assertEqual(request.email, "")

    def test_reservation_jamais_confirmee_aussi(self):
        booking = self.booking_at(NOW - dt.timedelta(days=40), status=Booking.Status.CANCELLED)
        Booking.objects.filter(pk=booking.pk).update(
            confirm_by=NOW - dt.timedelta(days=40), cancelled_at=NOW - dt.timedelta(days=39)
        )
        FamilyRequest.objects.create(booking=booking, kind=FamilyRequest.Kind.RECTIFICATION, created_at=NOW)
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.bookings, report.held_for_requests), (0, 1))

    def test_a_traiter_le_signale(self):
        # « À traiter » lit l'heure réelle : rendez-vous terminé il y a 13 mois par rapport à maintenant.
        booking = self.booking_at(services.months_before(timeutils.now(), 13))
        FamilyRequest.objects.create(booking=booking, kind=FamilyRequest.Kind.ERASURE)
        services.purge_old_data()
        admin = make_user("admin", contacts="all")
        client = login(Client(), admin)
        response = client.get(reverse("administration:home"))
        self.assertContains(response, "l&#x27;anonymisation attend le traitement de la demande")


class CommandeEffacementTests(NotificationTestCase):
    """RGP-12."""

    def setUp(self):
        super().setUp()
        self.booking = make_booking(self.teacher, timeutils.now() - dt.timedelta(days=3), email="f@example.invalid")

    def test_dossier_obligatoire(self):
        with self.assertRaises(CommandError):
            call_command("erase_personal_data", "--reference", self.booking.reference, stdout=StringIO())
        self.assertIsNone(Booking.objects.get(pk=self.booking.pk).anonymized_at)

    def test_dossier_au_mauvais_format(self):
        with self.assertRaises(CommandError):
            call_command(
                "erase_personal_data", "--dossier", "0612345678", "--reference", self.booking.reference,
                stdout=StringIO(),
            )
        self.assertIsNone(Booking.objects.get(pk=self.booking.pk).anonymized_at)
        self.assertFalse(PrivacyRequest.objects.exists())

    def test_recu_cree_et_references_affichees(self):
        reference = self.booking.reference
        out = StringIO()
        call_command(
            "erase_personal_data", "--dossier", "dem-2026-014", "--reference", reference, stdout=out, verbosity=0
        )
        receipt = PrivacyRequest.objects.get()
        self.assertEqual(receipt.kind, PrivacyRequest.Kind.ERASURE)
        self.assertEqual(receipt.request_number, "DEM-2026-014")
        self.assertEqual(receipt.references, [reference])
        self.assertEqual(receipt.search_by, PrivacyRequest.SearchBy.REFERENCE)
        self.assertEqual(receipt.counts["bookings"], 1)
        self.assertEqual(receipt.created_by_label, PrivacyRequest.COMMAND_LABEL)
        # Même avec -v 0, les références à garder sont affichées.
        self.assertIn(reference, out.getvalue())
        event = SecurityEvent.objects.get(kind="erase_personal_data")
        self.assertEqual(event.detail["request_number"], "DEM-2026-014")

    def test_rien_n_est_enregistre_si_l_effacement_est_refuse(self):
        upcoming = make_booking(self.teacher, timeutils.now() + dt.timedelta(days=3), email="g@example.invalid")
        with self.assertRaises(CommandError):
            call_command(
                "erase_personal_data", "--dossier", "DEM-1", "--reference", upcoming.reference, stdout=StringIO()
            )
        self.assertFalse(PrivacyRequest.objects.exists())


class FermeturesPurgeesTests(AuditTestCase):
    """RGP-13."""

    def test_fermetures_et_ouvertures_terminees_supprimees(self):
        old_end = services.months_before(NOW, 12) - dt.timedelta(hours=1)
        old = AvailabilityException.objects.create(
            teacher=self.teacher, kind="closed", starts_at=old_end - dt.timedelta(days=2), ends_at=old_end,
            reason="Absence de M. X",
        )
        old_opening = AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=old_end - dt.timedelta(hours=2), ends_at=old_end
        )
        recent_end = services.months_before(NOW, 12) + dt.timedelta(hours=1)
        recent = AvailabilityException.objects.create(
            teacher=self.teacher, kind="closed", starts_at=recent_end - dt.timedelta(days=2), ends_at=recent_end
        )
        report = services.purge_old_data(now=NOW)
        self.assertEqual(report.exceptions, 2)
        self.assertFalse(AvailabilityException.objects.filter(pk__in=[old.pk, old_opening.pk]).exists())
        self.assertTrue(AvailabilityException.objects.filter(pk=recent.pk).exists())
        self.assertEqual(SecurityEvent.objects.get(kind="purge_data").detail["exceptions"], 2)

    def test_meme_duree_que_les_creneaux_personnels(self):
        site = SiteSettings.load()
        site.retention_months = 3
        site.save()
        end = services.months_before(NOW, 3) - dt.timedelta(hours=1)
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="closed", starts_at=end - dt.timedelta(hours=2), ends_at=end
        )
        PersonalSlot.objects.create(teacher=self.teacher, title="Réunion", starts_at=end - dt.timedelta(hours=1),
                                    ends_at=end)
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.exceptions, report.personal_slots), (1, 1))

    def test_aide_du_motif(self):
        from administration.forms_availability import PRIVATE_REASON_WARNING

        self.assertEqual(PRIVATE_REASON_WARNING, "N'indiquez pas la raison d'une absence (santé, vie privée).")
        admin = make_user("admin", contacts="all")
        client = login(Client(), admin)
        for name in ("availability_closure_add", "availability_open_add"):
            with self.subTest(page=name):
                response = client.get(reverse(f"administration:{name}", args=[self.teacher.pk]))
                self.assertContains(response, "N&#x27;indiquez pas la raison d&#x27;une absence (santé, vie privée).")


class LienPersonnelExpireTests(NotificationTestCase):
    """RGP-15."""

    def setUp(self):
        super().setUp()
        self.teacher = make_teacher("Bruno Petit", duration=30)
        self.booking = make_booking(self.teacher, timeutils.now() - dt.timedelta(days=10), email="f@example.invalid")
        self.token = tokens.issue_link(self.booking)

    def open(self, client=None):
        return (client or Client()).get(reverse("personal:open", kwargs={"token": self.token}))

    def test_sans_reglage_le_lien_vaut_jusqu_a_l_anonymisation(self):
        self.assertIsNone(SiteSettings.load().personal_link_days)
        self.assertFalse(tokens.link_expired(self.booking))
        self.assertEqual(self.open().status_code, 302)

    def test_le_lien_expire_apres_le_delai(self):
        site = SiteSettings.load()
        site.personal_link_days = 7
        site.save()
        self.assertTrue(tokens.link_expired(self.booking))
        response = self.open()
        self.assertEqual(response.status_code, 404)
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_token_invalid").exists())

    def test_le_lien_reste_valable_avant_le_delai(self):
        site = SiteSettings.load()
        site.personal_link_days = 30
        site.save()
        self.assertEqual(self.open().status_code, 302)

    def test_une_session_deja_ouverte_cesse_aussi(self):
        client = Client()
        self.assertEqual(self.open(client).status_code, 302)
        self.assertEqual(client.get(reverse("personal:home")).status_code, 200)
        site = SiteSettings.load()
        site.personal_link_days = 7
        site.save()
        self.assertEqual(client.get(reverse("personal:home")).status_code, 404)
