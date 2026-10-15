"""Sécurité de la gestion des disponibilités : XSS, redirections, limitation de débit, journal, données personnelles."""

from unittest import mock

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    future_day,
    main_url,
    make_booking,
    make_user,
    page_text,
    paris,
    url,
)
from core.models import AvailabilityException, Booking, OutboundEmail, SecurityEvent, WeeklyAvailability

SCRIPT = '"><script>alert(1)</script><img src=x onerror=alert(2)>'


def booking_objects_in(response):
    """Objets rendez-vous (donc coordonnées) présents dans le contexte des gabarits : il ne doit y en avoir aucun."""
    found = []
    for context in response.context:
        for key, value in context.flatten().items():
            values = value if isinstance(value, (list, tuple)) else [value]
            found += [key for item in values if isinstance(item, Booking)]
    return found


class XssTests(AvailabilityTestCase):
    def assertEscaped(self, response):
        content = response.content.decode()
        self.assertNotIn("<script>alert(1)", content)
        self.assertNotIn("<img src=x", content)
        self.assertNotIn("onerror=alert(2)>", content.replace("&lt;img src=x onerror=alert(2)&gt;", ""))

    def test_motif_d_une_ouverture(self):
        self.make_opening(self.teacher, reason=SCRIPT)
        response = self.client.get(main_url(self.teacher))
        self.assertEscaped(response)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", response.content.decode())

    def test_motif_d_une_fermeture_dans_la_liste(self):
        self.make_closure(self.teacher, reason=SCRIPT)
        self.assertEscaped(self.client.get(main_url(self.teacher)))

    def test_motif_dans_l_apercu_et_les_champs_caches(self):
        data = {"all_day": "on", "start_date": future_day(1).isoformat(), "reason": SCRIPT[:200]}
        response = self.client.post(url("closure_add", self.teacher.pk), data)
        self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
        self.assertEscaped(response)
        # Le motif revient dans un champ caché : un guillemet ne peut pas fermer l'attribut.
        self.assertIn('name="reason" value="&quot;&gt;&lt;script&gt;', response.content.decode())

    def test_motif_dans_le_formulaire_reaffiche_apres_une_erreur(self):
        data = {"start_date": "pas une date", "reason": SCRIPT}
        response = self.client.post(url("closure_add", self.teacher.pk), data)
        self.assertEscaped(response)
        response = self.client.post(url("open_add", self.teacher.pk), {"date": "x", "reason": SCRIPT})
        self.assertEscaped(response)

    def test_motif_dans_les_pages_de_suppression(self):
        closure = self.make_closure(self.teacher, reason=SCRIPT)
        opening = self.make_opening(self.teacher, reason=SCRIPT)
        for address in (url("closure_delete", closure.pk), url("open_delete", opening.pk)):
            self.assertEscaped(self.client.get(address))

    def test_valeurs_d_un_champ_de_date_ou_d_heure_reaffichees(self):
        response = self.client.post(
            url("weekly_add", self.teacher.pk),
            {"weekday": 1, "start_time": SCRIPT, "end_time": SCRIPT, "valid_from": SCRIPT, "valid_until": SCRIPT},
        )
        self.assertEscaped(response)

    def test_nom_d_eleve_dans_l_apercu(self):
        make_booking(
            self.teacher, paris(future_day(1), 14, 0), student_first_name="<b>Hugo</b>", student_last_name=SCRIPT[:100]
        )
        response = self.client.post(
            url("closure_add", self.teacher.pk), {"all_day": "on", "start_date": future_day(1).isoformat()}
        )
        self.assertEscaped(response)
        self.assertNotIn("<b>Hugo</b>", response.content.decode())

    def test_le_motif_est_enregistre_tel_quel_et_jamais_interprete(self):
        reason = "L'été <3 & \"fêtes\"; DROP TABLE core_booking; --"
        self.client.post(
            url("open_add", self.teacher.pk),
            {"date": future_day(3).isoformat(), "start_time": "10:00", "end_time": "11:00", "reason": reason},
        )
        self.assertEqual(AvailabilityException.objects.get(kind=Kind.OPEN).reason, reason)
        self.assertEqual(self.client.get(main_url(self.teacher)).status_code, 200)

    def test_le_motif_d_une_fermeture_ne_peut_pas_injecter_d_en_tete_dans_l_e_mail(self):
        make_booking(self.teacher, paris(future_day(1), 14, 0))
        reason = "Absence\r\nBcc: pirate@example.invalid"
        data = {"all_day": "on", "start_date": future_day(1).isoformat(), "reason": reason}
        preview = self.client.post(url("closure_add", self.teacher.pk), data)
        ids = preview.context["affected_ids"]
        self.client.post(url("closure_add", self.teacher.pk), {**data, "choice": "cancel", "affected": ids})
        mail = OutboundEmail.objects.get(kind="family_cancelled")
        self.assertNotIn("\n", mail.subject)
        self.assertNotIn("\r", mail.subject)
        self.assertEqual(mail.to_address, "famille@example.invalid")
        self.assertEqual(Booking.objects.get().cancellation_reason, "Absence Bcc: pirate@example.invalid")


class RedirectTests(AvailabilityTestCase):
    def test_un_parametre_next_n_a_aucun_effet(self):
        data = {"weekday": 4, "start_time": "09:00", "end_time": "10:00", "next": "https://pirate.example/"}
        response = self.client.post(url("weekly_add", self.teacher.pk) + "?next=https://pirate.example/", data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], main_url(self.teacher))
        for address in (url("weekly_delete", WeeklyAvailability.objects.get(teacher=self.teacher, weekday=1).pk),):
            response = self.client.post(address, {"next": "//pirate.example"})
            self.assertEqual(response["Location"], main_url(self.teacher))

    def test_toutes_les_redirections_vont_vers_la_page_principale(self):
        closure = self.make_closure(self.teacher)
        opening = self.make_opening(self.teacher)
        responses = [
            self.client.post(url("open_delete", opening.pk)),
            self.client.post(url("closure_delete", closure.pk)),
            self.client.post(url("duration", self.teacher.pk), {"default_duration": 40}),
            self.client.post(
                url("closure_add", self.teacher.pk),
                {"all_day": "on", "start_date": future_day(1).isoformat(), "choice": "keep"},
            ),
        ]
        for response in responses:
            self.assertEqual(response["Location"], main_url(self.teacher))


class RateLimitTests(AvailabilityTestCase):
    def test_trop_de_modifications_en_peu_de_temps(self):
        data = {"weekday": 5, "start_time": "09:00", "end_time": "10:00"}
        with mock.patch("administration.views_availability.RATE_LIMIT", 3):
            codes = []
            for hour in range(1, 6):
                slot = {**data, "start_time": f"0{hour}:00", "end_time": f"0{hour}:30"}
                codes.append(self.client.post(url("weekly_add", self.teacher.pk), slot).status_code)
        self.assertEqual(codes, [302, 302, 302, 429, 429])
        self.assertEqual(WeeklyAvailability.objects.filter(teacher=self.teacher, weekday=5).count(), 3)
        self.assertEqual(self.events("availability_rate_limited").count(), 1)

    def test_la_limite_est_propre_a_chaque_agent(self):
        with mock.patch("administration.views_availability.RATE_LIMIT", 1):
            self.client.post(url("duration", self.teacher.pk), {"default_duration": 40})
            blocked = self.client.post(url("duration", self.teacher.pk), {"default_duration": 45})
            self.assertEqual(blocked.status_code, 429)
            other_admin = make_user(role="admin")
            client = self.client_for(other_admin)
            self.assertEqual(client.post(url("duration", self.teacher.pk), {"default_duration": 50}).status_code, 302)

    def test_la_consultation_n_est_pas_limitee(self):
        with mock.patch("administration.views_availability.RATE_LIMIT", 1):
            for _ in range(5):
                self.assertEqual(self.client.get(main_url(self.teacher)).status_code, 200)

    def test_les_refus_repetes_ne_remplissent_pas_le_journal(self):
        reader = make_user(role="reader")
        client = self.client_for(reader)
        for _ in range(40):
            client.get(main_url())
        self.assertLessEqual(self.events("availability_refused").count(), 20)
        self.assertGreaterEqual(self.events("availability_refused").count(), 1)


class JournalTests(AvailabilityTestCase):
    def test_chaque_modification_est_journalisee_avec_son_auteur(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        opening = self.make_opening(self.teacher)
        closure = self.make_closure(self.teacher)
        self.client.post(url("weekly_add", self.teacher.pk), {"weekday": 4, "start_time": "09:00", "end_time": "10:00"})
        self.client.post(url("weekly_edit", rule.pk), {"weekday": 1, "start_time": "13:00", "end_time": "16:00"})
        self.client.post(url("weekly_delete", rule.pk))
        opening_data = {"date": future_day(3).isoformat(), "start_time": "14:00", "end_time": "15:00"}
        self.client.post(url("open_add", self.teacher.pk), opening_data)
        self.client.post(url("open_delete", opening.pk))
        closure_data = {"all_day": "on", "start_date": future_day(2).isoformat(), "choice": "keep"}
        self.client.post(url("closure_add", self.teacher.pk), closure_data)
        self.client.post(url("closure_delete", closure.pk))
        self.client.post(url("duration", self.teacher.pk), {"default_duration": 45})
        expected = {
            "availability_weekly_added",
            "availability_weekly_updated",
            "availability_weekly_deleted",
            "availability_open_added",
            "availability_open_deleted",
            "availability_closure_created",
            "availability_closure_deleted",
            "availability_duration_changed",
        }
        logged = set(SecurityEvent.objects.filter(kind__startswith="availability_").values_list("kind", flat=True))
        self.assertEqual(logged, expected)
        for event in SecurityEvent.objects.filter(kind__startswith="availability_"):
            self.assertEqual(event.user, self.admin)
            self.assertEqual(event.ip, "127.0.0.1")
            self.assertEqual(event.detail["teacher"], self.teacher.pk)

    def test_une_consultation_ne_journalise_rien(self):
        before = SecurityEvent.objects.count()
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        for address in (
            main_url(self.teacher),
            url("weekly_add", self.teacher.pk),
            url("weekly_delete", rule.pk),
            url("closure_add", self.teacher.pk),
        ):
            self.client.get(address)
        self.assertEqual(SecurityEvent.objects.count(), before)

    def test_une_demande_invalide_ne_journalise_rien(self):
        before = SecurityEvent.objects.count()
        self.client.post(url("weekly_add", self.teacher.pk), {"weekday": 1, "start_time": "16:00", "end_time": "15:00"})
        self.client.post(url("duration", self.teacher.pk), {"default_duration": 1})
        self.assertEqual(SecurityEvent.objects.count(), before)


class PrivacyTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.day = future_day(1)
        self.booking = make_booking(
            self.teacher, paris(self.day, 14, 0), email="secret@example.invalid", phone="0699999999",
            student_last_name="Zébulon",
        )
        self.closure = self.make_closure(self.teacher, reason="Vacances")

    def test_aucun_objet_rendez_vous_dans_le_contexte_des_gabarits(self):
        closing = {"all_day": "on", "start_date": self.day.isoformat()}
        pages = [
            self.client.get(main_url(self.teacher)),
            self.client.get(main_url(self.teacher) + f"&jour={self.day.isoformat()}"),
            self.client.post(url("closure_add", self.teacher.pk), closing),
            self.client.get(url("closure_delete", self.closure.pk)),
            self.client.get(url("weekly_delete", WeeklyAvailability.objects.get(teacher=self.teacher).pk)),
        ]
        for response in pages:
            self.assertEqual(booking_objects_in(response), [])
            content = response.content.decode()
            self.assertNotIn("secret@example.invalid", content)
            self.assertNotIn("0699999999", content)

    def test_un_agent_sans_habilitation_aux_coordonnees_gere_les_fermetures_sans_les_voir(self):
        agent = self.professor(self.teacher, contacts="none")
        client = self.client_for(agent)
        closing = {"all_day": "on", "start_date": self.day.isoformat()}
        response = client.post(url("closure_add", self.teacher.pk), closing)
        self.assertIn("Zébulon", page_text(response))  # le nom de l'élève sert à vérifier la liste
        self.assertNotIn("secret@example.invalid", response.content.decode())

    def test_un_message_de_refus_ne_revele_rien(self):
        colleague = self.client_for(self.professor(self.other))
        response = colleague.get(url("closure_add", self.teacher.pk))
        self.assertEqual(response.status_code, 403)
        content = response.content.decode()
        for secret in ("Zébulon", "secret@example.invalid", "Vacances", "Alice Martin"):
            self.assertNotIn(secret, content)

    def test_un_professeur_hors_perimetre_est_introuvable_sans_details(self):
        manager = make_user(role="manager", all_teachers=False)
        manager.perimeter.add(self.other)
        response = self.client_for(manager).get(url("closure_add", self.teacher.pk))
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("Alice Martin", response.content.decode())

    def test_la_fermeture_ne_touche_que_les_rendez_vous_du_professeur_choisi(self):
        other_booking = make_booking(self.other, paris(self.day, 14, 0))
        data = {"all_day": "on", "start_date": self.day.isoformat(), "teacher": self.other.pk}
        preview = self.client.post(url("closure_add", self.teacher.pk), data)
        self.assertEqual(preview.context["count"], 1)
        shown = f"{self.booking.pk},{other_booking.pk}"
        self.client.post(url("closure_add", self.teacher.pk), {**data, "choice": "cancel", "affected": shown})
        self.booking.refresh_from_db()
        other_booking.refresh_from_db()
        # La liste montrée contenait un identifiant étranger : on refuse de tout annuler, rien n'est touché.
        self.assertEqual((self.booking.status, other_booking.status), ("confirmed", "confirmed"))
        self.assertEqual(AvailabilityException.objects.filter(teacher=self.other, kind=Kind.CLOSED).count(), 0)
