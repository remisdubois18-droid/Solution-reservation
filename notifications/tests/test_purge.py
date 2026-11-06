"""Conservation des données : anonymisation, purge des journaux et des files (EF-20, ENF-06)."""

import datetime as dt
import json
from collections import Counter
from io import StringIO

from django.core.management import call_command

from core.models import (
    Booking,
    BookingEvent,
    Instrument,
    OutboundEmail,
    PersonalLink,
    RateLimitBucket,
    SchoolClass,
    SecurityEvent,
    UsedChallenge,
)
from core.services import tokens
from core.services.booking import (
    Actor,
    StudentInput,
    VersionConflict,
    cancel_booking,
    create_booking,
    update_booking,
)
from core.tests.factories import make_teacher, make_user
from notifications import services
from notifications.tests.helpers import NotificationTestCase, hold_advisory_lock, make_email, paris

# « Aujourd'hui » pour tous ces tests : mardi 15 juin 2027, avec 12 mois de conservation.
NOW = paris(2027, 6, 15, 12, 0)
PERSONAL = ["Dupont", "Léa", "famille.secrete", "0611223344", "Hospitalisée", "Camille", "nouvelle.adresse"]


def dump_everything_about(booking):
    """Tout le texte conservé en base au sujet d'un rendez-vous (pour vérifier qu'il n'y reste rien de personnel)."""
    booking = Booking.objects.get(pk=booking.pk)
    parts = [
        booking.student_last_name,
        booking.student_first_name,
        booking.email,
        booking.phone,
        booking.cancellation_reason,
        booking.class_name,
        booking.instrument,
    ]
    for event in BookingEvent.objects.filter(booking=booking):
        parts += [json.dumps(event.changes, ensure_ascii=False), event.actor_label]
    for email in OutboundEmail.objects.filter(booking=booking):
        parts += [email.to_address, email.subject, email.body_text]
    return "\n".join(parts)


class PurgeTestCase(NotificationTestCase):
    def ended(self, months_ago, **extra):
        """Un rendez-vous terminé il y a `months_ago` mois (moins quelques jours), avec ses traces personnelles."""
        start = services.months_before(NOW, months_ago) + dt.timedelta(days=-3, hours=-1)
        booking = self.booking_at(start, email="famille.secrete@example.invalid", phone="0611223344", **extra)
        tokens.issue_link(booking)
        make_email(kind="family_confirmation", booking=booking, to_address=booking.email, body_text="Léa Dupont\n")
        snapshot = {
            "teacher": "Alice Martin",
            "starts_at": start.isoformat(),
            "ends_at": (start + dt.timedelta(minutes=30)).isoformat(),
            "student_last_name": "Dupont",
            "student_first_name": "Léa",
            "instrument": "Violon",
            "class_name": "Cycle 1",
            "email": "famille.secrete@example.invalid",
            "phone": "0611223344",
        }
        BookingEvent.objects.create(
            booking=booking,
            actor_type="family",
            actor_label="Famille (lien personnel)",
            action="created",
            changes=snapshot,
        )
        BookingEvent.objects.create(
            booking=booking,
            actor_type="staff",
            actor_label="Agent 1",
            action="updated",
            changes={
                "email": ["famille.secrete@example.invalid", "nouvelle.adresse@example.invalid"],
                "instrument": ["Violon", "Alto"],
                "phone": ["", "0611223344"],
            },
        )
        BookingEvent.objects.create(
            booking=booking,
            actor_type="staff",
            actor_label="Agent 1",
            action="cancelled",
            changes={"motif": "Hospitalisée à Montluçon"},
        )
        BookingEvent.objects.create(
            booking=booking,
            actor_type="staff",
            actor_label="Agent 1",
            action="moved",
            changes={
                "avant": {"teacher": "Alice Martin", "starts_at": start.isoformat(), "ends_at": start.isoformat()},
                "après": {"teacher": "Bruno Petit", "starts_at": start.isoformat(), "ends_at": start.isoformat()},
            },
        )
        return booking


class AnonymizationTests(PurgeTestCase):
    def test_anonymisation_complete(self):
        booking = self.ended(13, cancellation_reason="Hospitalisée à Montluçon", status=Booking.Status.CANCELLED)
        token = tokens.current_token(booking)
        old_version = booking.version

        report = services.purge_old_data(now=NOW)

        self.assertEqual((report.bookings, report.links, report.family_emails), (1, 1, 1))
        booking.refresh_from_db()
        self.assertEqual(booking.student_last_name, "Anonymisé")
        self.assertEqual(booking.student_first_name, "Anonymisé")
        self.assertEqual(booking.email, f"anonyme-{booking.pk}@anonymise.invalid")
        self.assertEqual(booking.phone, "")
        self.assertEqual(booking.cancellation_reason, "")
        self.assertEqual(booking.anonymized_at, NOW)
        self.assertEqual(booking.version, old_version + 1)
        # Liens personnels et e-mails liés supprimés : l'ancien lien ne mène plus nulle part.
        self.assertEqual(PersonalLink.objects.filter(booking=booking).count(), 0)
        self.assertIsNone(tokens.resolve(token))
        self.assertEqual(OutboundEmail.objects.filter(booking=booking).count(), 0)
        # Plus aucune trace personnelle, nulle part.
        everything = dump_everything_about(booking)
        for secret in PERSONAL:
            self.assertNotIn(secret, everything)

    def test_l_historique_garde_sa_structure_sans_valeurs_personnelles(self):
        booking = self.ended(13)
        services.purge_old_data(now=NOW)
        events = {event.action: event.changes for event in BookingEvent.objects.filter(booking=booking)}
        self.assertEqual(events["created"]["student_last_name"], "[effacé]")
        self.assertEqual(events["created"]["email"], "[effacé]")
        self.assertEqual(events["created"]["phone"], "[effacé]")
        # Instrument et classe peuvent être du texte libre saisi par la famille : effacés de l'historique.
        self.assertEqual(events["created"]["instrument"], "[effacé]")
        self.assertEqual(events["created"]["teacher"], "Alice Martin")
        self.assertEqual(events["updated"]["email"], ["[effacé]", "[effacé]"])
        self.assertEqual(events["updated"]["phone"], ["", "[effacé]"])  # une valeur vide reste vide
        self.assertEqual(events["updated"]["instrument"], ["[effacé]", "[effacé]"])
        self.assertEqual(events["cancelled"], {"motif": "[effacé]"})
        self.assertEqual(events["moved"]["après"]["teacher"], "Bruno Petit")

    def test_evenement_d_anonymisation_ajoute(self):
        booking = self.ended(13)
        services.purge_old_data(now=NOW)
        event = BookingEvent.objects.filter(booking=booking).order_by("-id").first()
        self.assertEqual(event.action, BookingEvent.Action.ANONYMIZED)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.SYSTEM)
        self.assertEqual(event.changes, {"conservation_mois": 12})
        self.assertEqual(BookingEvent.objects.filter(booking=booking, action="anonymized").count(), 1)

    def test_statistiques_conservees(self):
        # Les valeurs des listes officielles sont conservées ; celles saisies librement ne le sont pas
        # (voir test_texte_libre_non_conserve_a_l_anonymisation).
        for name in ("Violon", "Piano", "Chant"):
            Instrument.objects.create(name=name)
        for name in ("Cycle 1", "Cycle 2"):
            SchoolClass.objects.create(name=name)
        self.ended(13, instrument="Violon", class_name="Cycle 1")
        self.ended(14, instrument="Piano", class_name="Cycle 2", status=Booking.Status.ATTENDED)
        self.ended(15, instrument="Piano", class_name="", status=Booking.Status.ABSENT)
        self.ended(16, instrument="Chant", status=Booking.Status.CANCELLED)

        def statistics():
            return Counter(
                (b.teacher_id, b.instrument, b.class_name, b.status, b.starts_at, b.ends_at, b.source)
                for b in Booking.objects.all()
            )

        before = statistics()
        report = services.purge_old_data(now=NOW)
        self.assertEqual(report.bookings, 4)
        self.assertEqual(statistics(), before)
        self.assertEqual(Booking.objects.filter(anonymized_at__isnull=False).count(), 4)

    def test_instrument_supprime_ou_renomme_garde_aux_statistiques(self):
        # L'administrateur a supprimé « Violon » (utilisé : il reste, retiré de la liste) et renommé « Piano » en
        # « Piano classique » (l'ancien libellé reste, retiré) : les rendez-vous gardent leur instrument.
        Instrument.objects.create(name="Violon", active=False, retired=True)
        Instrument.objects.create(name="Piano", active=False, retired=True)
        Instrument.objects.create(name="Piano classique")
        violon = self.ended(13, instrument="Violon")
        piano = self.ended(14, instrument="piano")
        libre = self.ended(15, instrument="Ocarina de M. Durand")  # jamais dans la liste : texte libre
        services.purge_old_data(now=NOW)
        for booking, expected in ((violon, "Violon"), (piano, "piano"), (libre, services.UNKNOWN_VALUE)):
            booking.refresh_from_db()
            self.assertIsNotNone(booking.anonymized_at)
            self.assertEqual(booking.instrument, expected)

    def test_instrument_ecrit_autrement_que_la_liste_garde_aux_statistiques(self):
        # Même comparaison que la page Instruments et le formulaire des agents : majuscules, accents et espaces ne
        # comptent pas. Le libellé gardé est celui du rendez-vous, tel qu'il a été saisi.
        Instrument.objects.create(name="Flûte")
        Instrument.objects.create(name="Flûte traversière", active=False, retired=True)  # supprimé depuis
        SchoolClass.objects.create(name="Cycle 1")
        flute = self.ended(13, instrument="flute", class_name="cycle  1")
        capitales = self.ended(14, instrument="FLÛTE", class_name="")
        traversiere = self.ended(15, instrument="flute  traversiere", class_name="CYCLE 1")
        libre = self.ended(16, instrument="Flûtiste du dimanche", class_name="Cycle 1 bis")
        services.purge_old_data(now=NOW)
        for booking, instrument, class_name in (
            (flute, "flute", "cycle  1"),
            (capitales, "FLÛTE", ""),
            (traversiere, "flute  traversiere", "CYCLE 1"),
            (libre, services.UNKNOWN_VALUE, ""),
        ):
            booking.refresh_from_db()
            self.assertIsNotNone(booking.anonymized_at)
            self.assertEqual((booking.instrument, booking.class_name), (instrument, class_name))

    def test_seuls_les_rendez_vous_assez_anciens_sont_anonymises(self):
        old = self.ended(13)
        recent = self.ended(11)
        future = self.booking_in(48)
        pending_old = self.ended(24, status=Booking.Status.CONFIRMED)  # jamais renseigné : anonymisé quand même
        report = services.purge_old_data(now=NOW)
        self.assertEqual(report.bookings, 2)
        for booking, expected in ((old, True), (pending_old, True), (recent, False), (future, False)):
            booking.refresh_from_db()
            self.assertEqual(booking.anonymized_at is not None, expected)
        recent.refresh_from_db()
        self.assertEqual(recent.student_last_name, "Dupont")
        self.assertEqual(PersonalLink.objects.filter(booking=recent).count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(booking=recent).count(), 1)

    def test_limite_exacte_de_conservation(self):
        """La fin du rendez-vous doit DÉPASSER la durée de conservation."""
        cutoff = services.months_before(NOW, 12)
        just_before = self.booking_at(cutoff - dt.timedelta(minutes=31))  # fin : 1 minute avant la limite
        just_after = self.booking_at(
            cutoff - dt.timedelta(minutes=29), teacher=make_teacher("Bruno Petit"), email="autre@example.invalid"
        )
        services.purge_old_data(now=NOW)
        just_before.refresh_from_db()
        just_after.refresh_from_db()
        self.assertIsNotNone(just_before.anonymized_at)
        self.assertIsNone(just_after.anonymized_at)

    def test_duree_de_conservation_parametrable(self):
        booking = self.ended(7)
        self.assertEqual(services.purge_old_data(now=NOW).bookings, 0)
        self.site.retention_months = 6
        self.site.save()
        self.assertEqual(services.purge_old_data(now=NOW).bookings, 1)
        booking.refresh_from_db()
        event = BookingEvent.objects.get(booking=booking, action="anonymized")
        self.assertEqual(event.changes, {"conservation_mois": 6})

    def test_idempotence(self):
        booking = self.ended(13)
        services.purge_old_data(now=NOW)
        booking.refresh_from_db()
        state = (booking.version, booking.anonymized_at, booking.email, booking.updated_at)
        events = BookingEvent.objects.filter(booking=booking).count()

        later = NOW + dt.timedelta(days=30)
        report = services.purge_old_data(now=later)

        self.assertEqual((report.bookings, report.events, report.links, report.family_emails), (0, 0, 0, 0))
        booking.refresh_from_db()
        self.assertEqual((booking.version, booking.anonymized_at, booking.email, booking.updated_at), state)
        self.assertEqual(BookingEvent.objects.filter(booking=booking).count(), events)

    def test_une_modification_en_cours_chez_un_agent_est_refusee(self):
        booking = self.ended(13, status=Booking.Status.ATTENDED)
        services.purge_old_data(now=NOW)
        with self.assertRaises(VersionConflict):
            update_booking(
                booking_id=booking.pk,
                expected_version=booking.version,  # version lue avant la purge
                actor=Actor.staff(make_user()),
                changes={"student_last_name": "Retour"},
                allow_contacts=True,
            )
        booking.refresh_from_db()
        self.assertEqual(booking.student_last_name, "Anonymisé")

    def test_redaction_fonctionne_sur_les_vrais_evenements_du_socle(self):
        """Réservation, modification et annulation faites par les vrais services, puis purge un an après."""
        teacher = make_teacher("Alice Martin", windows=tuple((day, "08:00", "20:00") for day in range(7)))
        created_at = paris(2026, 4, 1, 9, 0)
        agent = Actor.staff(make_user(contacts="all"))
        booking, _ = create_booking(
            teacher_id=teacher.pk,
            starts_at=paris(2026, 4, 7, 10, 0),
            student=StudentInput("Dupont", "Léa", "famille.secrete@example.invalid", "Violon", "Cycle 1", "0611223344"),
            now=created_at,
        )
        booking, _ = update_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=agent,
            changes={"student_first_name": "Camille", "email": "nouvelle.adresse@example.invalid", "phone": ""},
            allow_contacts=True,
        )
        cancel_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=agent,
            reason="Hospitalisée, voir avec la mère",
            now=created_at,
        )
        self.assertGreater(OutboundEmail.objects.filter(booking=booking).count(), 2)
        self.assertIn("Dupont", dump_everything_about(booking))

        report = services.purge_old_data(now=NOW)

        self.assertEqual(report.bookings, 1)
        everything = dump_everything_about(booking)
        for secret in PERSONAL + ["mère", "Hospitalisée"]:
            self.assertNotIn(secret, everything)
        # Les adresses de la file des professeurs liées au rendez-vous ont disparu aussi.
        self.assertEqual(OutboundEmail.objects.filter(booking=booking).count(), 0)


class DryRunTests(PurgeTestCase):
    def snapshot(self):
        return (
            list(Booking.objects.order_by("pk").values_list("student_last_name", "email", "anonymized_at", "version")),
            list(BookingEvent.objects.order_by("pk").values_list("changes", flat=True)),
            PersonalLink.objects.count(),
            OutboundEmail.objects.count(),
            SecurityEvent.objects.count(),
        )

    def test_mode_essai_ne_modifie_rien_et_annonce_les_memes_chiffres(self):
        self.ended(13)
        self.ended(14)
        SecurityEvent.objects.create(kind="login", at=NOW - dt.timedelta(days=500))
        before = self.snapshot()

        dry = services.purge_old_data(dry_run=True, now=NOW)

        self.assertEqual(self.snapshot(), before)
        self.assertEqual(dry.bookings, 2)
        self.assertFalse(SecurityEvent.objects.filter(kind="purge_data").exists())
        real = services.purge_old_data(now=NOW)
        self.assertEqual(dry.counters(), real.counters())

    def test_mode_essai_ne_prend_pas_le_verrou(self):
        hold_advisory_lock(self, services.LOCK_PURGE)
        self.assertFalse(services.purge_old_data(dry_run=True, now=NOW).locked)
        self.assertTrue(services.purge_old_data(now=NOW).locked)


class LogsAndQueuesTests(PurgeTestCase):
    def test_journal_de_securite_selon_la_duree_de_conservation(self):
        limit = services.months_before(NOW, 12)
        old = SecurityEvent.objects.create(kind="login_failed", at=limit - dt.timedelta(days=1))
        recent = SecurityEvent.objects.create(kind="login", at=limit + dt.timedelta(days=1))
        report = services.purge_old_data(now=NOW)
        self.assertEqual(report.security_events, 1)
        self.assertFalse(SecurityEvent.objects.filter(pk=old.pk).exists())
        self.assertTrue(SecurityEvent.objects.filter(pk=recent.pk).exists())

        self.site.log_retention_months = 3
        self.site.save()
        services.purge_old_data(now=NOW)
        self.assertFalse(SecurityEvent.objects.filter(pk=recent.pk).exists())

    def test_compteurs_de_debit_et_defis_expires(self):
        RateLimitBucket.objects.create(key="old", window_start=NOW - dt.timedelta(days=3), count=4)
        RateLimitBucket.objects.create(key="recent", window_start=NOW - dt.timedelta(days=1), count=4)
        UsedChallenge.objects.create(signature="expire", expires_at=NOW - dt.timedelta(minutes=1))
        UsedChallenge.objects.create(signature="valide", expires_at=NOW + dt.timedelta(minutes=10))
        report = services.purge_old_data(now=NOW)
        self.assertEqual((report.rate_limits, report.challenges), (1, 1))
        self.assertEqual(list(RateLimitBucket.objects.values_list("key", flat=True)), ["recent"])
        self.assertEqual(list(UsedChallenge.objects.values_list("signature", flat=True)), ["valide"])

    def test_anciens_emails_de_la_file(self):
        def mail_aged(days, status):
            email = make_email(status=status)
            OutboundEmail.objects.filter(pk=email.pk).update(created_at=NOW - dt.timedelta(days=days))
            return email

        old_sent = mail_aged(91, OutboundEmail.Status.SENT)
        old_failed = mail_aged(100, OutboundEmail.Status.FAILED)
        old_cancelled = mail_aged(120, OutboundEmail.Status.CANCELLED)
        recent_sent = mail_aged(89, OutboundEmail.Status.SENT)
        old_pending = mail_aged(200, OutboundEmail.Status.PENDING)  # jamais supprimé tant qu'il doit partir
        report = services.purge_old_data(now=NOW)
        self.assertEqual(report.old_emails, 3)
        remaining = set(OutboundEmail.objects.values_list("pk", flat=True))
        self.assertEqual(remaining, {recent_sent.pk, old_pending.pk})
        self.assertFalse({old_sent.pk, old_failed.pk, old_cancelled.pk} & remaining)

    def test_un_recapitulatif_ne_survit_jamais_aux_donnees_personnelles(self):
        """Une conservation courte (1 mois) raccourcit aussi celle des récapitulatifs, qui citent des élèves."""
        self.site.retention_months = 1
        self.site.save()
        digest = make_email(kind="teacher_digest", status=OutboundEmail.Status.SENT)
        OutboundEmail.objects.filter(pk=digest.pk).update(created_at=NOW - dt.timedelta(days=45))
        services.purge_old_data(now=NOW)
        self.assertFalse(OutboundEmail.objects.filter(pk=digest.pk).exists())

    def test_execution_journalisee(self):
        self.ended(13)
        services.purge_old_data(now=NOW)
        event = SecurityEvent.objects.get(kind="purge_data")
        self.assertEqual(event.detail["bookings"], 1)
        self.assertEqual(event.detail["links"], 1)
        # Les chiffres seulement : aucune donnée personnelle dans le journal.
        for secret in PERSONAL:
            self.assertNotIn(secret, json.dumps(event.detail))

    def test_l_entree_du_journal_de_la_purge_n_est_pas_purgee_aussitot(self):
        SecurityEvent.objects.create(kind="login", at=NOW - dt.timedelta(days=800))
        services.purge_old_data(now=NOW)
        self.assertEqual(SecurityEvent.objects.filter(kind="purge_data").count(), 1)
        self.assertFalse(SecurityEvent.objects.filter(kind="login").exists())


class PurgeHelpersTests(NotificationTestCase):
    def test_mois_precedents(self):
        cases = [
            (paris(2027, 3, 31, 10, 0), 1, paris(2027, 2, 28, 10, 0)),  # février n'a que 28 jours
            (paris(2028, 3, 31, 10, 0), 1, paris(2028, 2, 29, 10, 0)),  # année bissextile
            (paris(2027, 1, 15, 9, 30), 1, paris(2026, 12, 15, 9, 30)),  # passage d'année
            (paris(2027, 6, 15, 12, 0), 12, paris(2026, 6, 15, 12, 0)),
            (paris(2027, 6, 15, 12, 0), 24, paris(2025, 6, 15, 12, 0)),
            (paris(2027, 6, 15, 12, 0), 0, paris(2027, 6, 15, 12, 0)),
            (paris(2027, 5, 31, 12, 0), 3, paris(2027, 2, 28, 12, 0)),
        ]
        for moment, months, expected in cases:
            self.assertEqual(services.months_before(moment, months), expected, (moment, months))

    def test_mois_precedents_depuis_utc(self):
        utc = dt.datetime(2027, 6, 15, 10, 0, tzinfo=dt.timezone.utc)  # 12 h à Paris
        self.assertEqual(services.months_before(utc, 12), paris(2026, 6, 15, 12, 0))

    def test_redaction(self):
        changes = {
            "student_last_name": "Dupont",
            "inconnu": "valeur d'une rubrique ajoutée plus tard",
            "instrument": ["Violon", "Alto"],
            "avant": {"teacher": "Alice", "email": "a@b.fr"},
            "motif": "texte libre",
            "vide": "",
            "nul": None,
        }
        cleaned = services.redact_changes(changes)
        self.assertEqual(cleaned["student_last_name"], "[effacé]")
        self.assertEqual(cleaned["inconnu"], "[effacé]")  # par défaut, on efface
        self.assertEqual(cleaned["instrument"], ["[effacé]", "[effacé]"])  # texte libre possible : effacé
        self.assertEqual(cleaned["avant"], {"teacher": "Alice", "email": "[effacé]"})
        self.assertEqual(cleaned["motif"], "[effacé]")
        self.assertEqual((cleaned["vide"], cleaned["nul"]), ("", None))
        self.assertEqual(services.redact_changes(cleaned), cleaned)  # idempotent
        self.assertEqual(changes["student_last_name"], "Dupont")  # l'original n'est pas modifié
        self.assertEqual(services.redact_changes({}), {})


class PurgeCommandTests(PurgeTestCase):
    def call(self, *args):
        out = StringIO()
        call_command("purge_data", *args, stdout=out)
        return out.getvalue()

    def test_sortie_chiffree(self):
        booking = self.ended(24)
        output = self.call()
        self.assertIn("Rendez-vous anonymisés : 1", output)
        self.assertIn("liens personnels supprimés : 1", output)
        self.assertNotIn(booking.reference, output)  # sans --verbose, aucune référence
        self.assertNotIn("Dupont", output)

    def test_verbose_liste_les_references(self):
        booking = self.ended(24)
        output = self.call("--verbose")
        self.assertIn(f"- {booking.reference}", output)
        self.assertNotIn("Dupont", output)
        self.assertNotIn("famille.secrete", output)

    def test_dry_run(self):
        booking = self.ended(24)
        output = self.call("--dry-run")
        self.assertIn("Mode essai", output)
        self.assertIn("Rendez-vous anonymisés : 1", output)
        self.assertIn("seraient traitées", output)
        booking.refresh_from_db()
        self.assertIsNone(booking.anonymized_at)

    def test_verrou_deja_pris(self):
        self.ended(24)
        hold_advisory_lock(self, services.LOCK_PURGE)
        self.assertIn("déjà en cours", self.call())
        self.assertFalse(Booking.objects.filter(anonymized_at__isnull=False).exists())
