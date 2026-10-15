"""Récapitulatifs quotidiens des professeurs : contenu, heure, une fois par jour, rien à dire (EF-17)."""

import datetime as dt
from io import StringIO

from django.core.management import call_command

from core.models import Booking, BookingEvent, OutboundEmail
from core.tests.factories import make_booking, make_teacher
from notifications import services
from notifications.tests.helpers import NotificationTestCase, hold_advisory_lock, paris

# Mercredi 17 mars 2027, 7 h 30 à Paris (heure d'hiver).
NOW = paris(2027, 3, 17, 7, 30)
UTC = dt.timezone.utc


def digests():
    return OutboundEmail.objects.filter(kind="teacher_digest")


class DigestTestCase(NotificationTestCase):
    def setUp(self):
        super().setUp()
        self.teacher.notify_daily_digest = True
        self.teacher.digest_hour = 7
        self.teacher.notification_email = "alice.martin@example.invalid"
        self.teacher.save()

    def other_teacher(self, name, email="autre@example.invalid", **fields):
        """Un autre professeur (la fabrique de tests impose son adresse : on la remplace ensuite)."""
        teacher = make_teacher(name, **fields)
        teacher.notification_email = email
        teacher.save()
        return teacher

    def book(self, start, teacher=None, **extra):
        return make_booking(
            teacher or self.teacher,
            start,
            **{
                "student_first_name": "Léa",
                "student_last_name": "Dupont",
                "email": "famille.secrete@example.invalid",
                "phone": "0611223344",
                "instrument": "Violon",
                **extra,
            },
        )

    def event(self, booking, action, at, changes=None):
        return BookingEvent.objects.create(
            booking=booking,
            at=at,
            actor_type=BookingEvent.ActorType.FAMILY,
            actor_label="Famille (lien personnel)",
            action=action,
            changes=changes or {},
        )

    def body(self):
        return digests().get().body_text


class DigestContentTests(DigestTestCase):
    def test_rendez_vous_d_aujourd_hui_et_de_demain(self):
        self.book(paris(2027, 3, 17, 14, 0))
        self.book(paris(2027, 3, 17, 9, 30), student_first_name="Hugo", student_last_name="Martin", instrument="Piano")
        self.book(paris(2027, 3, 18, 10, 0), student_first_name="Emma", student_last_name="Bernard", instrument="Chant")
        self.book(paris(2027, 3, 19, 10, 0), student_first_name="Après", student_last_name="Demain")

        report = services.queue_digests(now=NOW)

        self.assertEqual(report.queued, 1)
        email = digests().get()
        self.assertEqual(email.to_address, "alice.martin@example.invalid")
        self.assertEqual(email.subject, "Récapitulatif du mercredi 17 mars 2027")
        self.assertEqual(email.dedupe_key, f"digest:{self.teacher.pk}:2027-03-17")
        body = email.body_text
        self.assertIn("Bonjour Alice Martin,", body)
        today, tomorrow = body.split("Demain, jeudi 18 mars 2027")
        self.assertIn("Aujourd'hui, mercredi 17 mars 2027", today)
        # Dans l'ordre chronologique, avec heure, élève et instrument.
        self.assertLess(today.index("09:30"), today.index("14:00"))
        self.assertIn("- 09:30 : Hugo Martin (Piano)", today)
        self.assertIn("- 14:00 : Léa Dupont (Violon)", today)
        self.assertIn("- 10:00 : Emma Bernard (Chant)", tomorrow)
        self.assertNotIn("Demain", today)
        self.assertNotIn("Après", body)  # après-demain : hors récapitulatif
        self.assertIn("Informations sur vos données personnelles", body)  # pied de page commun
        self.assertTrue(body.endswith("\n"))

    def test_aucune_coordonnee_d_eleve(self):
        booking = self.book(paris(2027, 3, 17, 14, 0))
        self.event(booking, BookingEvent.Action.CREATED, NOW - dt.timedelta(hours=3))
        services.queue_digests(now=NOW)
        email = digests().get()
        for secret in ("famille.secrete", "0611223344", "example.invalid/famille"):
            self.assertNotIn(secret, email.body_text)
            self.assertNotIn(secret, email.subject)

    def test_jour_sans_rendez_vous_mais_avec_nouveautes(self):
        booking = self.book(paris(2027, 3, 25, 14, 0))
        self.event(booking, BookingEvent.Action.CREATED, NOW - dt.timedelta(hours=2))
        services.queue_digests(now=NOW)
        body = self.body()
        self.assertIn("Aujourd'hui, mercredi 17 mars 2027\nAucun rendez-vous.", body)
        self.assertIn("Demain, jeudi 18 mars 2027\nAucun rendez-vous.", body)
        self.assertIn("Nouveautés des dernières 24 heures", body)
        self.assertIn("- Nouvelle réservation (jeudi 25 mars à 14:00) : Léa Dupont (Violon)", body)

    def test_rendez_vous_annule_et_autre_professeur_exclus_des_listes(self):
        other = make_teacher("Bruno Petit")
        self.book(paris(2027, 3, 17, 10, 0), status=Booking.Status.CANCELLED, student_first_name="Annulé")
        self.book(paris(2027, 3, 17, 11, 0), teacher=other, student_first_name="Collègue")
        self.book(paris(2027, 3, 17, 12, 0), student_first_name="Présent")
        services.queue_digests(now=NOW)
        body = self.body()
        self.assertIn("Présent", body)
        self.assertNotIn("Annulé", body)
        self.assertNotIn("Collègue", body)

    def test_presents_et_absents_du_jour_restent_listes(self):
        self.book(paris(2027, 3, 17, 7, 0), status=Booking.Status.ATTENDED, student_first_name="Honoré")
        services.queue_digests(now=paris(2027, 3, 17, 18, 0))
        self.assertIn("Honoré", self.body())


class DigestChangesTests(DigestTestCase):
    def test_reservations_deplacements_annulations_des_dernieres_24_heures(self):
        created = self.book(paris(2027, 3, 24, 10, 0), student_first_name="Nouvelle")
        self.event(
            created,
            BookingEvent.Action.CREATED,
            NOW - dt.timedelta(hours=5),
            {"starts_at": paris(2027, 3, 24, 10, 0).isoformat()},
        )
        moved = self.book(paris(2027, 3, 26, 16, 0), student_first_name="Déplacé", instrument="Flûte")
        self.event(
            moved,
            BookingEvent.Action.MOVED,
            NOW - dt.timedelta(hours=4),
            {
                "avant": {"teacher": "Alice Martin", "starts_at": paris(2027, 3, 25, 11, 0).isoformat()},
                "après": {"teacher": "Alice Martin", "starts_at": paris(2027, 3, 26, 16, 0).isoformat()},
            },
        )
        cancelled = self.book(paris(2027, 3, 30, 9, 0), student_first_name="Annulée", status=Booking.Status.CANCELLED)
        self.event(cancelled, BookingEvent.Action.CANCELLED, NOW - dt.timedelta(hours=1), {"motif": "Maladie"})

        services.queue_digests(now=NOW)
        body = self.body()
        self.assertIn("- Nouvelle réservation (mercredi 24 mars à 10:00) : Nouvelle Dupont (Violon)", body)
        self.assertIn(
            "- Déplacement (du jeudi 25 mars à 11:00 au vendredi 26 mars à 16:00) : Déplacé Dupont (Flûte)", body
        )
        self.assertIn("- Annulation (mardi 30 mars à 09:00) : Annulée Dupont (Violon)", body)
        self.assertNotIn("Maladie", body)  # le motif libre n'est jamais recopié

    def test_evenements_trop_anciens_ou_sans_rapport_ignores(self):
        booking = self.book(paris(2027, 3, 24, 10, 0))
        self.event(booking, BookingEvent.Action.CREATED, NOW - dt.timedelta(hours=25))
        self.event(booking, BookingEvent.Action.UPDATED, NOW - dt.timedelta(hours=1), {"email": ["a", "b"]})
        self.event(booking, BookingEvent.Action.ATTENDANCE, NOW - dt.timedelta(hours=1))
        self.event(booking, BookingEvent.Action.LINK_REVOKED, NOW - dt.timedelta(hours=1))
        self.event(booking, BookingEvent.Action.CREATED, NOW + dt.timedelta(hours=1))  # dans le futur
        report = services.queue_digests(now=NOW)
        self.assertEqual((report.queued, report.nothing_to_say), (0, 1))

    def test_evenement_d_un_autre_professeur_ignore(self):
        other = make_teacher("Bruno Petit")
        booking = self.book(paris(2027, 3, 24, 10, 0), teacher=other)
        self.event(booking, BookingEvent.Action.CREATED, NOW - dt.timedelta(hours=2))
        self.assertEqual(services.queue_digests(now=NOW).queued, 0)

    def test_rendez_vous_anonymise_ignore(self):
        booking = self.book(paris(2027, 3, 24, 10, 0), anonymized_at=NOW)
        self.event(booking, BookingEvent.Action.CREATED, NOW - dt.timedelta(hours=2))
        self.assertEqual(services.queue_digests(now=NOW).queued, 0)

    def test_deplacement_vers_un_autre_professeur(self):
        other = self.other_teacher("Bruno Petit", "bruno@example.invalid", notify_daily_digest=True)
        booking = self.book(paris(2027, 3, 26, 16, 0), teacher=other)
        self.event(
            booking,
            BookingEvent.Action.MOVED,
            NOW - dt.timedelta(hours=2),
            {
                "avant": {"teacher": "Alice Martin", "starts_at": paris(2027, 3, 25, 11, 0).isoformat()},
                "après": {"teacher": "Bruno Petit", "starts_at": paris(2027, 3, 26, 16, 0).isoformat()},
            },
        )
        services.queue_digests(now=NOW)
        by_address = {email.to_address: email.body_text for email in digests()}
        self.assertIn("du jeudi 25 mars à 11:00 vers un autre professeur", by_address["alice.martin@example.invalid"])
        self.assertIn("du jeudi 25 mars à 11:00 au vendredi 26 mars à 16:00", by_address["bruno@example.invalid"])

    def test_une_nouveaute_n_apparait_pas_dans_deux_recapitulatifs_de_suite(self):
        booking = self.book(paris(2027, 3, 24, 10, 0))
        self.event(booking, BookingEvent.Action.CREATED, NOW + dt.timedelta(hours=7, minutes=20))  # 14 h 50
        # Rien à dire à 7 h 30 ; le récapitulatif part à 15 h, avec la nouveauté.
        self.assertEqual(services.queue_digests(now=NOW).queued, 0)
        afternoon = paris(2027, 3, 17, 15, 0)
        self.assertEqual(services.queue_digests(now=afternoon).queued, 1)
        digests().update(created_at=afternoon)  # l'horloge réelle n'est pas celle du test
        self.assertIn("Nouvelle réservation", self.body())

        # Le lendemain à 7 h 30 : plus de 24 h ne se sont pas écoulées depuis 15 h, la nouveauté n'est pas répétée.
        tomorrow = paris(2027, 3, 18, 7, 30)
        self.book(paris(2027, 3, 18, 8, 0), student_first_name="Matin")
        self.assertEqual(services.queue_digests(now=tomorrow).queued, 1)
        second = digests().order_by("-pk").first()
        self.assertIn("Matin", second.body_text)
        self.assertNotIn("Nouveautés", second.body_text)


class DigestScheduleTests(DigestTestCase):
    def test_pas_avant_l_heure_choisie(self):
        self.book(paris(2027, 3, 17, 14, 0))
        before = services.queue_digests(now=paris(2027, 3, 17, 6, 59))
        self.assertEqual((before.queued, before.too_early), (0, 1))
        self.assertEqual(services.queue_digests(now=paris(2027, 3, 17, 7, 0)).queued, 1)

    def test_heure_choisie_par_professeur(self):
        late = self.other_teacher("Bruno Petit", "b@example.invalid", notify_daily_digest=True, digest_hour=18)
        self.book(paris(2027, 3, 17, 14, 0))
        self.book(paris(2027, 3, 17, 15, 0), teacher=late)
        services.queue_digests(now=NOW)
        self.assertEqual(list(digests().values_list("to_address", flat=True)), ["alice.martin@example.invalid"])
        services.queue_digests(now=paris(2027, 3, 17, 18, 5))
        self.assertEqual(digests().count(), 2)

    def test_une_seule_fois_par_jour(self):
        self.book(paris(2027, 3, 17, 14, 0))
        services.queue_digests(now=NOW)
        report = services.queue_digests(now=paris(2027, 3, 17, 7, 31))
        self.assertEqual((report.queued, report.already_done), (0, 1))
        services.queue_digests(now=paris(2027, 3, 17, 23, 0))
        self.assertEqual(digests().count(), 1)

    def test_un_nouveau_recapitulatif_le_lendemain(self):
        self.book(paris(2027, 3, 18, 14, 0))
        services.queue_digests(now=NOW)
        digests().update(created_at=NOW)
        self.assertEqual(services.queue_digests(now=paris(2027, 3, 18, 7, 30)).queued, 1)
        keys = set(digests().values_list("dedupe_key", flat=True))
        self.assertEqual(keys, {f"digest:{self.teacher.pk}:2027-03-17", f"digest:{self.teacher.pk}:2027-03-18"})

    def test_rien_a_dire_rien_n_est_mis_en_file(self):
        report = services.queue_digests(now=NOW)
        self.assertEqual((report.queued, report.nothing_to_say), (0, 1))
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_une_nouveaute_apres_un_passage_a_vide_declenche_le_recapitulatif_du_jour(self):
        self.assertEqual(services.queue_digests(now=NOW).queued, 0)
        self.book(paris(2027, 3, 17, 16, 0))
        self.assertEqual(services.queue_digests(now=paris(2027, 3, 17, 12, 0)).queued, 1)

    def test_professeurs_non_concernes(self):
        self.book(paris(2027, 3, 17, 14, 0))
        self.teacher.notify_daily_digest = False
        self.teacher.save()
        inactive = self.other_teacher("Inactif", "i@example.invalid", notify_daily_digest=True, active=False)
        no_email = self.other_teacher("Sans adresse", "", notify_daily_digest=True)
        self.book(paris(2027, 3, 17, 15, 0), teacher=inactive)
        self.book(paris(2027, 3, 17, 16, 0), teacher=no_email)
        report = services.queue_digests(now=NOW)
        self.assertEqual(report.queued, 0)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_recapitulatif_et_notification_par_evenement_sont_independants(self):
        """Un professeur peut recevoir les deux : le choix « à chaque événement » ne supprime pas le récapitulatif."""
        self.teacher.notify_each_event = True
        self.teacher.save()
        self.book(paris(2027, 3, 17, 14, 0))
        self.assertEqual(services.queue_digests(now=NOW).queued, 1)

    def test_mode_essai(self):
        self.book(paris(2027, 3, 17, 14, 0))
        report = services.queue_digests(dry_run=True, now=NOW)
        self.assertEqual(report.queued, 1)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_verrou_deja_pris(self):
        self.book(paris(2027, 3, 17, 14, 0))
        hold_advisory_lock(self, services.LOCK_QUEUE)
        self.assertTrue(services.queue_digests(now=NOW).locked)
        self.assertEqual(OutboundEmail.objects.count(), 0)

    def test_commande(self):
        out = StringIO()
        call_command("send_digests", stdout=out)
        self.assertIn("Récapitulatifs : 0 mis en file", out.getvalue())
        out = StringIO()
        call_command("send_digests", "--dry-run", stdout=out)
        self.assertIn("Mode essai", out.getvalue())


class DigestDaylightSavingTests(DigestTestCase):
    def test_jour_du_passage_a_l_heure_d_ete(self):
        """Dimanche 28 mars 2027 : la journée ne dure que 23 heures, 2 h → 3 h."""
        self.teacher.digest_hour = 2
        self.teacher.save()
        self.book(paris(2027, 3, 28, 0, 30), student_first_name="Minuit")
        self.book(paris(2027, 3, 28, 23, 30), student_first_name="Soir")
        self.book(paris(2027, 3, 29, 0, 15), student_first_name="Lendemain")
        self.book(paris(2027, 3, 29, 23, 59), student_first_name="Hors")

        # Avant le changement d'heure : 1 h 59 locale, pas encore 2 h.
        early = dt.datetime(2027, 3, 28, 0, 59, tzinfo=UTC)
        self.assertEqual(services.queue_digests(now=early).too_early, 1)
        # L'heure locale saute de 1 h 59 à 3 h : 2 h n'existe pas, le récapitulatif part à 3 h.
        after = dt.datetime(2027, 3, 28, 1, 0, tzinfo=UTC)
        self.assertEqual(services.queue_digests(now=after).queued, 1)
        body = self.body()
        today, tomorrow = body.split("Demain, lundi 29 mars 2027")
        self.assertIn("Aujourd'hui, dimanche 28 mars 2027", today)
        self.assertIn("00:30 : Minuit", today)
        self.assertIn("23:30 : Soir", today)
        self.assertIn("00:15 : Lendemain", tomorrow)
        self.assertIn("23:59 : Hors", tomorrow)

    def test_jour_du_passage_a_l_heure_d_hiver(self):
        """Dimanche 31 octobre 2027 : la journée dure 25 heures, 3 h → 2 h, et 2 h 30 existe deux fois."""
        self.teacher.digest_hour = 2
        self.teacher.save()
        self.book(paris(2027, 10, 31, 23, 30), student_first_name="Soir")
        self.book(paris(2027, 11, 1, 0, 30), student_first_name="Lendemain")

        first = dt.datetime(2027, 10, 31, 0, 30, tzinfo=UTC)  # 2 h 30 heure d'été (première fois)
        self.assertEqual(services.queue_digests(now=first).queued, 1)
        second = dt.datetime(2027, 10, 31, 1, 30, tzinfo=UTC)  # 2 h 30 heure d'hiver (seconde fois)
        report = services.queue_digests(now=second)
        self.assertEqual((report.queued, report.already_done), (0, 1))  # toujours un seul récapitulatif ce jour-là
        body = self.body()
        self.assertIn("23:30 : Soir", body.split("Demain, lundi 1 novembre 2027")[0])
        self.assertIn("00:30 : Lendemain", body.split("Demain, lundi 1 novembre 2027")[1])
