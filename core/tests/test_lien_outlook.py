"""Lien avec Outlook (version 0.6.0) : écriture iCalendar, abonnement d'agenda, invitations jointes aux e-mails.

Chaque texte produit passe par un validateur strict écrit pour ces tests (core/tests/ical_validator.py : lignes de
75 octets au plus, CRLF, échappements, DTSTAMP, UID…). Heure figée : jeudi 1er mars 2035, 10:00 (heure de Paris) ;
les rendez-vous sont pris dans la semaine du lundi 5 mars. Changement d'heure de 2035 : dimanche 25 mars (été) et
dimanche 28 octobre (hiver).
"""

import datetime as dt
import email
import logging
from unittest import mock
from urllib.parse import urlsplit

from django.core import mail as django_mail
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core import icalendar, timeutils
from core.logging import MaskTokensFilter
from core.models import (
    AgendaCategory,
    Booking,
    CalendarFeed,
    OutboundEmail,
    PersonalSlot,
    SecurityEvent,
    SiteSettings,
    StaffUser,
)
from core.services import booking as booking_service
from core.services import mail, outlook
from core.services.booking import Actor, StudentInput
from core.tests import ical_validator
from core.tests.factories import make_booking, make_teacher, make_user
from core.views_outlook import FEED_LIMIT, IP_LIMIT
from notifications.services import send_pending_emails

NOW = timeutils.aware(dt.date(2035, 3, 1), dt.time(10, 0))
MONDAY = dt.date(2035, 3, 5)
STUDENT = StudentInput("Dupont", "Camille", "famille.secrete@example.invalid", "Piano", "", "0611223344")


def at(day_offset, hour, minute=0, monday=MONDAY):
    return timeutils.aware(monday + dt.timedelta(days=day_offset), dt.time(hour, minute))


def path_of(url):
    return urlsplit(url).path


def enable(feed=True, invitations=True, names=False):
    site = SiteSettings.load()
    site.outlook_feed_enabled = feed
    site.outlook_invitations_enabled = invitations
    site.outlook_student_names = names
    site.save()
    return site


class FrozenTestCase(TestCase):
    def setUp(self):
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.teacher = make_teacher(
            "Alice Martin",
            notification_email="alice@example.invalid",
            windows=((0, "09:00", "18:00"), (1, "09:00", "18:00")),
        )
        self.other = make_teacher(
            "Bruno Durand", notification_email="bruno@example.invalid", windows=((0, "09:00", "18:00"),)
        )


# ---------------------------------------------------------------------------
# Écriture iCalendar
# ---------------------------------------------------------------------------


class WriterTests(SimpleTestCase):
    def test_echappement_des_textes(self):
        self.assertEqual(icalendar.escape_text("a;b,c\\d\ne\r\nf"), "a\\;b\\,c\\\\d\\ne\\nf")
        self.assertEqual(icalendar.escape_text("bip\x07 \x00fin"), "bip fin")
        self.assertEqual(ical_validator.unescape(icalendar.escape_text("Léa ; Noé, \\ fin\n")), "Léa ; Noé, \\ fin\n")

    def test_parametre_entre_guillemets_si_besoin(self):
        self.assertEqual(icalendar.escape_param("Alice Martin"), "Alice Martin")
        self.assertEqual(icalendar.escape_param('Martin, "Alice"'), "\"Martin, 'Alice'\"")

    def test_repli_a_75_octets_sans_couper_un_caractere(self):
        for text in ("x" * 300, "é" * 200, "🎻" * 80, "a" + "é" * 120, "SUMMARY:" + "ab€" * 60):
            with self.subTest(text=text[:10]):
                folded = icalendar.fold(text)
                lines = folded.split("\r\n")
                self.assertTrue(all(len(line.encode("utf-8")) <= 75 for line in lines))
                self.assertTrue(all(line.startswith(" ") for line in lines[1:]))
                self.assertEqual("".join([lines[0]] + [line[1:] for line in lines[1:]]), text)
                folded.encode("utf-8").decode("utf-8")
        self.assertEqual(icalendar.fold("x" * 75), "x" * 75)
        self.assertEqual(icalendar.fold("x" * 76), "x" * 75 + "\r\n x")

    def test_heures_en_utc_et_changement_d_heure(self):
        # Hiver (UTC+1), puis été (UTC+2) après le dimanche 25 mars 2035, puis hiver après le 28 octobre.
        self.assertEqual(icalendar.utc_stamp(at(0, 10, monday=dt.date(2035, 3, 19))), "20350319T090000Z")
        self.assertEqual(icalendar.utc_stamp(at(0, 10, monday=dt.date(2035, 3, 26))), "20350326T080000Z")
        self.assertEqual(icalendar.utc_stamp(at(0, 10, monday=dt.date(2035, 10, 29))), "20351029T090000Z")
        with self.assertRaises(ValueError):
            icalendar.utc_stamp(dt.datetime(2035, 3, 5, 10, 0))

    def test_calendrier_complet_valide(self):
        start = at(0, 10)
        event = {
            "uid": "rendez-vous-1-2@exemple.fr",
            "dtstamp": start,
            "start": start,
            "end": start + dt.timedelta(minutes=30),
            "sequence": 3,
            "summary": "Rendez-vous – Léa ; « Noé », \\ test " + "très long " * 10,
            "description": "Ligne 1\nLigne 2 ; avec, ponctuation",
            "url": "https://exemple.fr/gestion/reservations/1/",
            "categories": ["Examen, blanc", "Concert"],
            "status": "CONFIRMED",
            "organizer": ("Conservatoire ; test", "noreply@exemple.fr"),
            "attendee": ("Alice Martin", "alice@exemple.fr"),
        }
        text = icalendar.calendar([event], method="REQUEST")
        parsed = ical_validator.parse(text.encode("utf-8"), method="REQUEST")
        (vevent,) = parsed.events
        self.assertEqual(vevent["SUMMARY"][0][1], event["summary"])
        self.assertEqual(vevent["DESCRIPTION"][0][1], event["description"])
        self.assertEqual(vevent["CATEGORIES"][0][1], ["Examen, blanc", "Concert"])
        self.assertEqual(vevent["ORGANIZER"][0][0]["CN"], "Conservatoire ; test")
        self.assertEqual(vevent["DTSTART"][0][1], start)

    def test_le_validateur_refuse_les_fautes(self):
        good = icalendar.calendar([], name="Agenda").encode("utf-8")
        ical_validator.parse(good)
        bad = {
            "LF seul": good.replace(b"\r\n", b"\n"),
            "ligne trop longue": good.replace(b"X-WR-CALNAME:Agenda", b"X-WR-CALNAME:" + b"a" * 80),
            "point-virgule nu": good.replace(b"X-WR-CALNAME:Agenda", b"X-WR-CALNAME:a;b"),
            "caractère coupé": good.replace(b"X-WR-CALNAME:Agenda", b"X-WR-CALNAME:\xc3\r\n \xa9"),
            "bloc non fermé": good.replace(b"END:VCALENDAR\r\n", b""),
            "sans PRODID": good.replace(b"PRODID:-//Rendevo//Agenda//FR\r\n", b""),
        }
        for label, data in bad.items():
            with self.subTest(label), self.assertRaises((AssertionError, UnicodeDecodeError)):
                ical_validator.parse(data)


# ---------------------------------------------------------------------------
# Contenu de l'abonnement
# ---------------------------------------------------------------------------


class FeedContentTests(FrozenTestCase):
    def setUp(self):
        super().setUp()
        enable()
        self.feed = outlook.issue_feed(self.teacher)

    def text(self):
        self.feed.refresh_from_db()
        return outlook.feed_text(self.feed)

    def events(self):
        return ical_validator.parse(self.text().encode("utf-8")).events

    def summaries(self):
        return [event["SUMMARY"][0][1] for event in self.events()]

    def test_rendez_vous_a_venir_et_recents_seulement(self):
        upcoming = make_booking(self.teacher, at(0, 10), instrument="Piano")
        recent = make_booking(
            self.teacher, NOW - dt.timedelta(days=10), instrument="Harpe", status=Booking.Status.ATTENDED
        )
        make_booking(self.teacher, NOW - dt.timedelta(days=40), instrument="Orgue")
        make_booking(self.teacher, at(0, 11), instrument="Tuba", status=Booking.Status.CANCELLED)
        make_booking(self.teacher, at(0, 12), instrument="Cor", status=Booking.Status.CLAIM)
        make_booking(self.teacher, at(0, 13), instrument="Luth", anonymized_at=NOW)
        make_booking(self.other, at(0, 10), instrument="Basson")
        events = self.events()
        self.assertEqual(
            [event["UID"][0][1] for event in events],
            [outlook.booking_uid(recent.pk, self.teacher.pk), outlook.booking_uid(upcoming.pk, self.teacher.pk)],
        )
        self.assertEqual(self.summaries(), ["Rendez-vous – Harpe", "Rendez-vous – Piano"])
        self.assertEqual(events[1]["DTSTART"][0][1], at(0, 10))
        self.assertEqual(events[1]["STATUS"][0][1], "CONFIRMED")

    def test_reservation_en_attente_provisoire(self):
        make_booking(self.teacher, at(0, 10), status=Booking.Status.PENDING)
        (event,) = self.events()
        self.assertEqual(event["STATUS"][0][1], "TENTATIVE")
        self.assertEqual(event["SUMMARY"][0][1], "Rendez-vous – Violon (en attente de confirmation)")

    def test_aucune_coordonnee_ni_reference_ni_nom_par_defaut(self):
        booking = make_booking(
            self.teacher,
            at(0, 10),
            email="famille.secrete@example.invalid",
            phone="0611223344",
            student_last_name="Zébulon",
        )
        text = self.text()
        for secret in ("famille.secrete", "0611223344", booking.reference, "Zébulon", "Léa"):
            self.assertNotIn(secret, text)
        self.assertIn(reverse("staff:booking_detail", kwargs={"pk": booking.pk}), text.replace("\r\n ", ""))

    def test_nom_de_l_eleve_si_l_administrateur_le_choisit(self):
        make_booking(self.teacher, at(0, 10), student_first_name="Léa", student_last_name="Zébulon")
        enable(names=True)
        self.assertEqual(self.summaries(), ["Rendez-vous – Léa Zébulon – Violon"])
        self.assertIn("Élève : Léa Zébulon", self.events()[0]["DESCRIPTION"][0][1])

    def test_creneaux_personnels_si_le_professeur_le_choisit(self):
        PersonalSlot.objects.create(
            teacher=self.teacher, starts_at=at(0, 9), ends_at=at(0, 10), title="Réunion ; équipe", note="Note secrète"
        )
        PersonalSlot.objects.create(
            teacher=self.teacher,
            starts_at=at(1, 9),
            ends_at=at(1, 10),
            title="Penser au pupitre",
            blocks_bookings=False,
        )
        make_booking(self.teacher, at(0, 10))
        self.assertEqual(self.summaries(), ["Rendez-vous – Violon"])
        self.feed.include_personal = True
        self.feed.save()
        events = self.events()
        self.assertEqual(
            [event["SUMMARY"][0][1] for event in events],
            ["Réunion ; équipe", "Rendez-vous – Violon", "Penser au pupitre"],
        )
        self.assertNotIn("Note secrète", self.text())
        self.assertEqual(events[0]["TRANSP"][0][1], "OPAQUE")
        self.assertEqual(events[2]["TRANSP"][0][1], "TRANSPARENT")
        self.assertEqual(events[0]["CATEGORIES"][0][1], ["Personnel"])

    def test_serie_repetee_une_date_par_element(self):
        series = "5f0b6c2e-0b9c-4b54-9a45-3d1f5d8a2b11"
        for week in range(4):
            PersonalSlot.objects.create(
                teacher=self.teacher,
                starts_at=at(7 * week, 9),
                ends_at=at(7 * week, 10),
                title="Répétition",
                series=series,
            )
        self.feed.include_personal = True
        self.feed.save()
        events = self.events()
        self.assertEqual(len({event["UID"][0][1] for event in events}), 4)
        # La quatrième date tombe après le passage à l'heure d'été : 09:00 à Paris reste 09:00 (07:00 UTC au lieu
        # de 08:00).
        self.assertEqual(icalendar.utc_stamp(events[0]["DTSTART"][0][1]), "20350305T080000Z")
        self.assertEqual(icalendar.utc_stamp(events[3]["DTSTART"][0][1]), "20350326T070000Z")

    def test_categories(self):
        own = AgendaCategory.objects.create(teacher=self.teacher, name="Examen blanc", color="#336699")
        common = AgendaCategory.objects.create(teacher=None, name="Concert, salle", color="#993366")
        foreign = AgendaCategory.objects.create(teacher=self.other, name="Autre agenda", color="#669933")
        make_booking(self.teacher, at(0, 10), category=own)
        make_booking(self.teacher, at(0, 11), category=common)
        make_booking(self.teacher, at(0, 12), category=foreign)
        make_booking(self.teacher, at(0, 13))
        self.assertEqual(
            [event["CATEGORIES"][0][1] for event in self.events()],
            [["Examen blanc"], ["Concert, salle"], ["Rendez-vous"], ["Rendez-vous"]],
        )

    def test_texte_identique_d_une_lecture_a_l_autre(self):
        make_booking(self.teacher, at(0, 10))
        self.assertEqual(self.text(), self.text())

    def test_meme_uid_apres_un_deplacement_et_sequence_plus_grande(self):
        booking = make_booking(self.teacher, at(0, 10))
        (before,) = self.events()
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(1, 15),
            expected_version=booking.version,
            actor=Actor.staff(make_user(StaffUser.Role.ADMIN)),
        )
        (after,) = self.events()
        self.assertEqual(after["UID"], before["UID"])
        self.assertGreater(int(after["SEQUENCE"][0][1]), int(before["SEQUENCE"][0][1]))
        self.assertEqual(after["DTSTART"][0][1], at(1, 15))

    def test_nom_de_l_agenda(self):
        parsed = ical_validator.parse(self.text().encode("utf-8"))
        self.assertEqual(parsed.value("X-WR-CALNAME"), "Accompagnement musical – Alice Martin")
        self.assertEqual(parsed.value("X-PUBLISHED-TTL"), "PT60M")


# ---------------------------------------------------------------------------
# Adresse de l'abonnement (page publique)
# ---------------------------------------------------------------------------


class FeedViewTests(FrozenTestCase):
    def setUp(self):
        super().setUp()
        enable()
        self.feed = outlook.issue_feed(self.teacher)
        self.url = path_of(outlook.feed_url(self.feed))
        make_booking(self.teacher, at(0, 10))

    def test_lecture(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/calendar; charset=utf-8")
        self.assertEqual(response["Cache-Control"], f"private, max-age={outlook.FEED_CACHE_SECONDS}")
        self.assertIn("noindex", response["X-Robots-Tag"])
        parsed = ical_validator.parse(response.content)
        self.assertEqual(len(parsed.events), 1)
        self.assertTrue(self.url.startswith("/calendrier/") and self.url.endswith(".ics"))
        self.assertEqual(len(self.url.removeprefix("/calendrier/").removesuffix(".ics")), 43)

    def test_relecture_sans_changement(self):
        first = self.client.get(self.url)
        again = self.client.get(self.url, HTTP_IF_NONE_MATCH=first["ETag"])
        self.assertEqual(again.status_code, 304)
        make_booking(self.teacher, at(0, 11))
        self.assertEqual(self.client.get(self.url, HTTP_IF_NONE_MATCH=first["ETag"]).status_code, 200)

    def test_head_et_methodes(self):
        self.assertEqual(self.client.head(self.url).status_code, 200)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_introuvable_dans_chaque_cas(self):
        cases = {}
        cases["jeton inconnu"] = "/calendrier/" + "A" * 43 + ".ics"
        for label, url in cases.items():
            with self.subTest(label):
                self.assertEqual(self.client.get(url).status_code, 404)
        enable(feed=False)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.content.decode(), "Adresse d'agenda introuvable, ou lien avec Outlook coupé.\n")
        enable(feed=True)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_adresse_changee_ou_desactivee(self):
        outlook.issue_feed(self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        new_url = path_of(outlook.feed_url(outlook.feed_of(self.teacher)))
        self.assertNotEqual(new_url, self.url)
        self.assertEqual(self.client.get(new_url).status_code, 200)
        self.assertTrue(outlook.revoke_feed(self.teacher))
        self.assertEqual(self.client.get(new_url).status_code, 404)

    def test_professeur_parti(self):
        account = make_user(StaffUser.Role.PROFESSOR, teacher=self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        account.is_active = False
        account.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_jeton_non_stocke_en_base(self):
        token = self.url.removeprefix("/calendrier/").removesuffix(".ics")
        row = CalendarFeed.objects.get(teacher=self.teacher)
        self.assertNotIn(token, (row.salt, row.token_hash))
        self.assertEqual(row.token_hash, outlook.hash_token(token))

    def test_derniere_lecture_notee_a_l_heure_pres(self):
        self.assertIsNone(self.feed.last_used_at)
        moments = [NOW, NOW + dt.timedelta(minutes=30), NOW + dt.timedelta(minutes=61)]
        seen = []
        for moment in moments:
            with mock.patch.object(timeutils, "now", return_value=moment):
                self.client.get(self.url)
            self.feed.refresh_from_db()
            seen.append(self.feed.last_used_at)
        self.assertEqual(seen, [NOW, NOW, moments[2]])

    def test_limitation_par_abonnement(self):
        with mock.patch("core.views_outlook.FEED_LIMIT", 2):
            codes = [self.client.get(self.url).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 429, 429])
        events = SecurityEvent.objects.filter(kind="calendar_feed_rate_limited")
        self.assertEqual(events.count(), 1)
        self.assertEqual(events.get().detail, {"scope": "abonnement", "teacher": self.teacher.pk})
        self.assertGreater(FEED_LIMIT, 24)

    def test_nouvelle_adresse_pas_bloquee_par_la_limite_de_l_ancienne(self):
        # Adresse qui a fui et qu'on martèle : le professeur la change, la nouvelle répond tout de suite.
        with mock.patch("core.views_outlook.FEED_LIMIT", 2):
            codes = [self.client.get(self.url).status_code for _ in range(3)]
            self.assertEqual(codes, [200, 200, 429])
            new_url = path_of(outlook.feed_url(outlook.issue_feed(self.teacher)))
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.client.get(new_url).status_code, 200)

    def test_limitation_par_adresse_ip(self):
        with mock.patch("core.views_outlook.IP_LIMIT", 1):
            codes = [self.client.get("/calendrier/" + "B" * 43 + ".ics").status_code for _ in range(3)]
        self.assertEqual(codes, [404, 429, 429])
        response = self.client.get(self.url, REMOTE_ADDR="192.0.2.50")
        self.assertEqual(response.status_code, 200)
        self.assertGreater(IP_LIMIT, FEED_LIMIT)

    def test_jeton_jamais_au_journal(self):
        token = self.url.removeprefix("/calendrier/").removesuffix(".ics")
        unknown = token[::-1]
        with self.assertLogs("django.request", level="WARNING") as logs:
            self.client.get("/calendrier/" + unknown + ".ics")
        handler = logging.Handler()
        handler.addFilter(MaskTokensFilter())  # filtre du journal « console » (production comprise)
        self.assertTrue(logs.records)
        for record in logs.records:
            handler.filter(record)
            self.assertNotIn(unknown, record.getMessage())
            self.assertIn("/calendrier/***", record.getMessage())


# ---------------------------------------------------------------------------
# Invitations jointes aux e-mails des professeurs
# ---------------------------------------------------------------------------


@override_settings(DEFAULT_FROM_EMAIL="Conservatoire <noreply@exemple.fr>")
class InvitationTests(FrozenTestCase):
    def setUp(self):
        super().setUp()
        enable()
        self.admin = make_user(StaffUser.Role.ADMIN)

    def book(self, starts_at=None, teacher=None):
        booking, _ = booking_service.create_booking(
            teacher_id=(teacher or self.teacher).pk,
            starts_at=starts_at or at(0, 10),
            student=STUDENT,
            actor=Actor.family(),
        )
        return booking

    def teacher_emails(self, address="alice@example.invalid"):
        return OutboundEmail.objects.filter(kind=mail.TEACHER_EVENT_KIND, to_address=address).order_by("pk")

    def last_calendar(self, address="alice@example.invalid", method="REQUEST"):
        email_row = self.teacher_emails(address).last()
        return email_row, ical_validator.parse(email_row.calendar_text.encode("utf-8"), method=method)

    def test_rien_quand_les_invitations_sont_desactivees(self):
        enable(invitations=False)
        self.book()
        row = self.teacher_emails().get()
        self.assertEqual(row.calendar_text, "")
        self.assertNotIn("Outlook", row.body_text)

    def test_nouveau_rendez_vous(self):
        booking = self.book()
        row, parsed = self.last_calendar()
        (event,) = parsed.events
        self.assertEqual(event["UID"][0][1], outlook.booking_uid(booking.pk, self.teacher.pk))
        self.assertEqual(event["DTSTART"][0][1], at(0, 10))
        self.assertEqual(event["SUMMARY"][0][1], "Rendez-vous – Piano")
        self.assertEqual(event["ORGANIZER"][0][1], "mailto:noreply@exemple.fr")
        self.assertEqual(event["ORGANIZER"][0][0]["CN"], "Conservatoire")
        self.assertEqual(event["ATTENDEE"][0][1], "mailto:alice@example.invalid")
        self.assertIn("une invitation est jointe à ce message", row.body_text)
        for secret in ("famille.secrete", "0611223344", booking.reference, "Dupont"):
            self.assertNotIn(secret, row.calendar_text)

    def test_annulation(self):
        booking = self.book()
        _row, created = self.last_calendar()
        booking_service.cancel_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=Actor.staff(self.admin)
        )
        row, cancelled = self.last_calendar(method="CANCEL")
        self.assertEqual(cancelled.events[0]["UID"], created.events[0]["UID"])
        self.assertEqual(cancelled.events[0]["STATUS"][0][1], "CANCELLED")
        self.assertGreater(int(cancelled.events[0]["SEQUENCE"][0][1]), int(created.events[0]["SEQUENCE"][0][1]))
        self.assertIn("une annulation est jointe", row.body_text)

    def test_deplacement_sans_prevenir_la_famille(self):
        booking = self.book()
        family_before = OutboundEmail.objects.filter(to_address=STUDENT.email).count()
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(1, 15),
            expected_version=booking.version,
            actor=Actor.staff(self.admin),
            notify_family=False,
        )
        # Pas d'avis de déplacement ; la confirmation encore en file part au nouvel horaire, à la place de l'ancienne.
        family = OutboundEmail.objects.filter(to_address=STUDENT.email)
        self.assertFalse(family.filter(kind="family_moved").exists())
        self.assertEqual(family.filter(status=OutboundEmail.Status.PENDING).count(), family_before)
        _row, moved = self.last_calendar()
        (event,) = moved.events
        self.assertEqual(event["DTSTART"][0][1], at(1, 15))
        self.assertEqual(event["UID"][0][1], outlook.booking_uid(booking.pk, self.teacher.pk))
        self.assertEqual(event["SEQUENCE"][0][1], str(booking.version + 1))

    def test_deplacement_chez_un_collegue(self):
        booking = self.book()
        booking_service.move_booking(
            booking_id=booking.pk,
            new_starts_at=at(0, 15),
            new_teacher_id=self.other.pk,
            expected_version=booking.version,
            actor=Actor.staff(self.admin),
        )
        _row, gone = self.last_calendar(method="CANCEL")
        self.assertEqual(gone.events[0]["UID"][0][1], outlook.booking_uid(booking.pk, self.teacher.pk))
        self.assertEqual(gone.events[0]["DTSTART"][0][1], at(0, 10))  # l'horaire que le professeur connaissait
        _row, arrived = self.last_calendar("bruno@example.invalid")
        self.assertEqual(arrived.events[0]["UID"][0][1], outlook.booking_uid(booking.pk, self.other.pk))
        self.assertEqual(arrived.events[0]["DTSTART"][0][1], at(0, 15))

    def test_pas_d_invitation_sans_e_mail_au_professeur(self):
        self.teacher.notify_each_event = False
        self.teacher.save()
        booking = self.book()
        self.assertFalse(self.teacher_emails().exists())
        # Il ne reçoit pas les invitations et rien ne lui est parti sur ce rendez-vous : même auteur, rien ne part.
        prof = make_user(StaffUser.Role.PROFESSOR, teacher=self.teacher)
        booking_service.move_booking(
            booking_id=booking.pk, new_starts_at=at(0, 16), expected_version=booking.version, actor=Actor.staff(prof)
        )
        self.assertFalse(self.teacher_emails().exists())

    def author_move(self, booking, **options):
        prof = make_user(StaffUser.Role.PROFESSOR, teacher=self.teacher)
        options.setdefault("new_starts_at", at(0, 16))
        return booking_service.move_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=Actor.staff(prof), **options
        ), prof

    def test_professeur_auteur_recoit_la_mise_a_jour_pour_outlook(self):
        booking = self.book(at(0, 14))
        _row, created = self.last_calendar()
        moved, _prof = self.author_move(booking)
        # L'annonce pas encore partie est retirée (elle est périmée), son invitation avec elle.
        first = self.teacher_emails().first()
        self.assertEqual((first.status, first.calendar_text), (OutboundEmail.Status.CANCELLED, ""))
        row, parsed = self.last_calendar()
        self.assertEqual(row.status, OutboundEmail.Status.PENDING)
        (event,) = parsed.events
        self.assertEqual(event["UID"], created.events[0]["UID"])
        self.assertEqual(event["DTSTART"][0][1], at(0, 16))
        self.assertGreater(int(event["SEQUENCE"][0][1]), int(created.events[0]["SEQUENCE"][0][1]))
        # E-mail court, qui ne fait que porter l'invitation.
        self.assertIn("Pour votre agenda Outlook, mise à jour", row.subject)
        self.assertIn("sert seulement à tenir votre agenda Outlook à jour", row.body_text)
        self.assertIn("Vous avez vous-même déplacé ce rendez-vous", row.body_text)
        for secret in ("famille.secrete", "0611223344", moved.reference, "Dupont"):
            self.assertNotIn(secret, row.body_text)
            self.assertNotIn(secret, row.calendar_text)

    def test_professeur_auteur_d_une_annulation(self):
        booking = self.book(at(0, 14))
        prof = make_user(StaffUser.Role.PROFESSOR, teacher=self.teacher)
        booking_service.cancel_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=Actor.staff(prof)
        )
        row, parsed = self.last_calendar(method="CANCEL")
        self.assertEqual(parsed.events[0]["STATUS"][0][1], "CANCELLED")
        self.assertIn("Pour votre agenda Outlook, annulation", row.subject)
        self.assertIn("Vous avez vous-même annulé ce rendez-vous", row.body_text)
        self.assertIn("Supprimer du calendrier", row.body_text)

    def test_professeur_auteur_qui_envoie_le_rendez_vous_chez_un_collegue(self):
        booking = self.book(at(0, 10))
        self.author_move(booking, new_starts_at=at(0, 15), new_teacher_id=self.other.pk)
        row, gone = self.last_calendar(method="CANCEL")
        self.assertEqual(gone.events[0]["UID"][0][1], outlook.booking_uid(booking.pk, self.teacher.pk))
        self.assertEqual(gone.events[0]["DTSTART"][0][1], at(0, 10))  # l'horaire qu'il connaissait
        self.assertIn("vers un autre professeur (Bruno Durand)", row.body_text)
        _row, arrived = self.last_calendar("bruno@example.invalid")
        self.assertEqual(arrived.events[0]["DTSTART"][0][1], at(0, 15))

    def test_professeur_auteur_sans_invitations_activees_rien_ne_change(self):
        enable(invitations=False)
        booking = self.book(at(0, 14))
        count = self.teacher_emails().count()
        self.author_move(booking)
        self.assertEqual(self.teacher_emails().count(), count)
        self.assertFalse(self.teacher_emails().filter(status=OutboundEmail.Status.PENDING).exists())

    def test_professeur_auteur_qui_a_deja_recu_une_invitation(self):
        # Il ne reçoit plus « un e-mail à chaque événement », mais l'annonce de ce rendez-vous lui est déjà parvenue
        # (avec son invitation) : la mise à jour part quand même.
        booking = self.book(at(0, 14))
        send_pending_emails()
        self.teacher.notify_each_event = False
        self.teacher.save()
        self.author_move(booking)
        row, parsed = self.last_calendar()
        self.assertEqual(row.status, OutboundEmail.Status.PENDING)
        self.assertEqual(parsed.events[0]["DTSTART"][0][1], at(0, 16))

    def test_nom_de_l_eleve_si_choisi(self):
        enable(names=True)
        self.book()
        _row, parsed = self.last_calendar()
        self.assertEqual(parsed.events[0]["SUMMARY"][0][1], "Rendez-vous – Camille Dupont – Piano")

    def test_envoi_et_forme_du_message(self):
        self.book()
        django_mail.outbox = []
        send_pending_emails()
        sent = [message for message in django_mail.outbox if message.to == ["alice@example.invalid"]]
        self.assertEqual(len(sent), 1)
        raw = sent[0].message().as_bytes(linesep="\r\n")
        parsed = email.message_from_bytes(raw)
        self.assertEqual(parsed.get_content_type(), "multipart/mixed")
        alternative, attachment = parsed.get_payload()
        self.assertEqual(alternative.get_content_type(), "multipart/alternative")
        plain, calendar = alternative.get_payload()
        self.assertEqual(plain.get_content_type(), "text/plain")
        self.assertEqual(calendar.get_content_type(), "text/calendar")
        self.assertEqual(calendar.get_param("method"), "REQUEST")
        self.assertEqual(calendar["Content-Transfer-Encoding"], "base64")
        self.assertEqual(attachment.get_content_type(), "application/ics")
        self.assertEqual(attachment.get_filename(), "invitation.ics")
        for part in (calendar, attachment):
            ical_validator.parse(part.get_payload(decode=True), method="REQUEST")
        self.assertIn("Camille Dupont", plain.get_payload(decode=True).decode("utf-8"))  # texte habituel inchangé
        # Message parti : texte et invitation effacés.
        row = self.teacher_emails().get()
        self.assertEqual((row.status, row.calendar_text), (OutboundEmail.Status.SENT, ""))

    def test_invitation_effacee_avec_un_message_annule(self):
        booking = self.book()
        booking_service.cancel_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=Actor.staff(self.admin)
        )
        created, cancelled = self.teacher_emails()
        self.assertEqual((created.status, created.calendar_text), (OutboundEmail.Status.CANCELLED, ""))
        self.assertNotEqual(cancelled.calendar_text, "")

    def test_message_sans_invitation_inchange(self):
        enable(invitations=False)
        self.book()
        django_mail.outbox = []
        send_pending_emails()
        sent = [message for message in django_mail.outbox if message.to == ["alice@example.invalid"]]
        self.assertEqual(sent[0].message().get_content_type(), "text/plain")
