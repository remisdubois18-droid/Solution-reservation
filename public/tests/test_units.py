"""Tests unitaires des briques du module : formulaire, calendrier, protections, filtres de gabarit."""

import datetime as dt
from unittest import mock

from django.core import signing
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from core import timeutils
from core.models import AvailabilityException, Instrument, SchoolClass, SiteSettings
from core.tests.factories import make_booking, make_teacher, next_weekday
from public import planning, protection
from public.forms import BookingForm
from public.templatetags.public_extras import teacher_style, tel_href

VALID = {
    "student_last_name": "Dupont",
    "student_first_name": "Camille",
    "email": "famille@example.invalid",
    "instrument": "Piano",
    "class_name": "",
    "phone": "",
}


class BookingFormTests(TestCase):
    def form(self, **overrides):
        return BookingForm({**VALID, **overrides})

    def test_donnees_valides(self):
        form = self.form(class_name="Cycle 1", phone="04 70 00 00 00")
        self.assertTrue(form.is_valid(), form.errors)
        student = form.student_input()
        self.assertEqual(student.student_last_name, "Dupont")
        self.assertEqual(student.email, "famille@example.invalid")
        self.assertEqual(student.class_name, "Cycle 1")
        self.assertEqual(student.phone, "04 70 00 00 00")

    def test_espaces_et_espaces_insecables(self):
        form = self.form(student_last_name="  Le  Goff  ")
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["student_last_name"], "Le Goff")

    def test_caracteres_interdits(self):
        for bad in ("a\nb", "a\tb", "a\rb", "a\x00b", "a​b", "a‮b", "a b", "a\ud800b", "ab"):
            with self.subTest(value=repr(bad)):
                self.assertIn("student_first_name", self.form(student_first_name=bad).errors)

    def test_lettres_accentuees_apostrophes_et_traits_d_union(self):
        for good in ("Jean-Pierre", "O'Brien", "Ève", "Zoë", "N’Diaye", "李", "Müller", "d'Artagnan"):
            with self.subTest(value=good):
                self.assertTrue(self.form(student_first_name=good).is_valid())

    def test_debut_de_formule(self):
        for bad in ("=A1", "+1", "-1", "@a"):
            self.assertIn("student_last_name", self.form(student_last_name=bad).errors)
        # Un signe au milieu du texte est normal.
        self.assertTrue(self.form(student_last_name="Dupont-Martin").is_valid())

    def test_adresse_e_mail(self):
        for bad in ("", "x", "x@y", "x@localhost", "x@@y.fr", " ", "=SOMME(A1)@x.fr"):
            self.assertIn("email", self.form(email=bad).errors, bad)
        self.assertTrue(self.form(email="prenom.nom+rdv@exemple.fr").is_valid())

    def test_messages_en_francais(self):
        form = self.form(email="x", student_last_name="", instrument="")
        self.assertEqual(form.errors["student_last_name"], ["Indiquez le nom de l'élève."])
        self.assertEqual(form.errors["instrument"], ["Indiquez l'instrument de l'élève."])
        self.assertIn("adresse e-mail valide", form.errors["email"][0])

    def test_longueurs(self):
        self.assertIn("student_last_name", self.form(student_last_name="a" * 121).errors)
        self.assertTrue(self.form(student_last_name="a" * 120).is_valid())
        self.assertIn("phone", self.form(phone="1" * 41).errors)

    def test_liste_d_instruments_remplace_le_champ_libre(self):
        Instrument.objects.create(name="Piano")
        Instrument.objects.create(name="Harpe", active=False)
        form = self.form(instrument="Violon")
        self.assertIn("instrument", form.errors)
        self.assertEqual([name for name, _ in form.fields["instrument"].choices], ["", "Piano"])
        self.assertTrue(self.form(instrument="Piano").is_valid())
        self.assertIn("instrument", self.form(instrument="Harpe").errors)

    def test_liste_de_classes(self):
        SchoolClass.objects.create(name="Cycle 1")
        self.assertTrue(self.form(class_name="").is_valid())
        self.assertTrue(self.form(class_name="Cycle 1").is_valid())
        self.assertIn("class_name", self.form(class_name="Cycle 8").errors)

    def test_liaison_des_erreurs_aux_champs(self):
        form = self.form(student_last_name="", email="x")
        form.link_errors_to_fields()
        last_name = form.fields["student_last_name"].widget.attrs
        self.assertEqual(last_name["aria-invalid"], "true")
        self.assertEqual(last_name["aria-describedby"], "erreur-student_last_name")
        email = form.fields["email"].widget.attrs
        self.assertEqual(email["aria-describedby"], "aide-email erreur-email")  # aide puis erreur
        self.assertNotIn("aria-invalid", form.fields["instrument"].widget.attrs)

    def test_liste_des_erreurs_pour_le_resume(self):
        form = self.form(student_last_name="", email="x")
        form.link_errors_to_fields()
        entries = form.error_list()
        self.assertEqual([entry[0] for entry in entries], ["id_student_last_name", "id_email"])
        self.assertEqual(entries[0][1], "Nom de l'élève")

    def test_telephones(self):
        for good in ("0470000000", "+33 4 70 00 00 00", "04.70.00.00.00", "(04) 70-00-00-00"):
            self.assertTrue(self.form(phone=good).is_valid(), good)
        arabic_digits = "\u0660\u0664\u0667\u0660\u0660\u0660\u0660\u0660\u0660\u0660"
        for bad in ("12345", "abcdef", "04 70 00 00 00 poste 12", "0" * 16, "<b>0470000000</b>", arabic_digits):
            self.assertIn("phone", self.form(phone=bad).errors, bad)


class PlanningTests(TestCase):
    def setUp(self):
        self.today = timeutils.local_today()
        self.last_day = self.today + dt.timedelta(days=180)

    def test_parse_date(self):
        self.assertEqual(planning.parse_date("2026-10-27"), dt.date(2026, 10, 27))
        self.assertEqual(planning.parse_date("27/10/2026"), dt.date(2026, 10, 27))
        self.assertEqual(planning.parse_date(" 1/2/2027 "), dt.date(2027, 2, 1))
        for bad in (None, "", "bidon", "2026-02-30", "31/04/2026", "1/2", "1/2/3/4", "2026-10-271", "x" * 50):
            self.assertIsNone(planning.parse_date(bad), bad)

    def test_parse_start(self):
        start = timeutils.aware(self.today + dt.timedelta(days=10), dt.time(14, 0))
        self.assertEqual(planning.parse_start(start.isoformat(), self.today, self.last_day), start)
        for bad in (None, "", "bidon", "2026-10-27T14:00:00", "x" * 41,
                    timeutils.aware(self.today - dt.timedelta(days=5), dt.time(9, 0)).isoformat(),
                    timeutils.aware(self.last_day + dt.timedelta(days=5), dt.time(9, 0)).isoformat(),
                    "0001-01-01T00:00:00+00:00", "9999-12-31T23:59:59+00:00"):
            self.assertIsNone(planning.parse_start(bad, self.today, self.last_day), bad)

    def test_parse_start_avec_plus_decode_en_espace(self):
        start = timeutils.aware(self.today + dt.timedelta(days=10), dt.time(14, 0))
        damaged = start.isoformat().replace("+", " ")
        self.assertEqual(planning.parse_start(damaged, self.today, self.last_day), start)

    def test_parse_start_accepte_la_veille_pour_expliquer_un_ancien_lien(self):
        yesterday = timeutils.aware(self.today - dt.timedelta(days=1), dt.time(14, 0))
        self.assertIsNotNone(planning.parse_start(yesterday.isoformat(), self.today, self.last_day))

    def test_semaine_demandee(self):
        monday = timeutils.monday_of(self.today)
        self.assertEqual(planning.requested_week({}, self.today, self.last_day), monday)
        self.assertEqual(planning.requested_week({"semaine": "2000-01-01"}, self.today, self.last_day), monday)
        far = timeutils.monday_of(self.last_day)
        self.assertEqual(planning.requested_week({"semaine": "2999-01-01"}, self.today, self.last_day), far)
        target = self.today + dt.timedelta(days=20)
        self.assertEqual(
            planning.requested_week({"jour": target.isoformat()}, self.today, self.last_day),
            timeutils.monday_of(target),
        )
        # ?semaine= l'emporte sur ?jour=.
        self.assertEqual(
            planning.requested_week(
                {"semaine": target.isoformat(), "jour": self.today.isoformat()}, self.today, self.last_day
            ),
            timeutils.monday_of(target),
        )

    def test_jour_demande_doit_etre_dans_la_semaine(self):
        monday = dt.date(2026, 10, 26)
        self.assertEqual(planning.requested_day({"jour": "2026-10-28"}, monday), dt.date(2026, 10, 28))
        self.assertEqual(planning.requested_day({"jour": "2026-11-02"}, monday), None)
        self.assertEqual(planning.requested_day({"jour": "2026-10-25"}, monday), None)
        self.assertEqual(planning.requested_day({}, monday), None)

    def test_libelle_de_semaine(self):
        self.assertEqual(planning.week_label(dt.date(2026, 10, 19)), "19 au 25 octobre 2026")
        self.assertEqual(planning.week_label(dt.date(2026, 10, 26)), "26 octobre au 1er novembre 2026")
        self.assertEqual(planning.week_label(dt.date(2026, 12, 28)), "28 décembre 2026 au 3 janvier 2027")
        self.assertEqual(planning.week_label(dt.date(2027, 3, 1)), "1er au 7 mars 2027")

    def test_avis_de_date(self):
        notice = planning.date_notice
        self.assertEqual(notice({}, self.today, self.last_day), "")
        self.assertEqual(notice({"jour": ""}, self.today, self.last_day), "")
        self.assertEqual(notice({"jour": self.today.isoformat()}, self.today, self.last_day), "")
        self.assertIn("pas reconnue", notice({"jour": "bidon"}, self.today, self.last_day))
        self.assertIn("est passée", notice({"jour": "2000-01-01"}, self.today, self.last_day))
        self.assertIn("ouvertes jusqu'au", notice({"jour": "2999-01-01"}, self.today, self.last_day))

    def test_creneaux_de_remplacement(self):
        teacher = make_teacher("Alice", windows=((1, "14:00", "15:00"), (2, "14:00", "15:00")))
        site = SiteSettings.load()
        tuesday = next_weekday(1, weeks_ahead=1).date()
        groups = planning.alternative_slots(teacher, tuesday, self.today, self.last_day, site)
        # D'abord le jour demandé, puis les jours suivants, dans l'ordre, sans dépasser la limite.
        self.assertEqual(groups[0]["day"], tuesday)
        self.assertEqual([g["day"] for g in groups][:2], [tuesday, tuesday + dt.timedelta(days=1)])
        total = sum(len(g["slots"]) for g in groups)
        self.assertEqual(total, planning.ALTERNATIVE_SLOTS)
        starts = [slot.starts_at for g in groups for slot in g["slots"]]
        self.assertEqual(starts, sorted(starts))

    def test_creneaux_de_remplacement_limite_et_bornes(self):
        teacher = make_teacher("Alice", windows=((1, "14:00", "17:00"),))
        site = SiteSettings.load()
        tuesday = next_weekday(1, weeks_ahead=1).date()
        groups = planning.alternative_slots(teacher, tuesday, self.today, self.last_day, site, limit=3)
        self.assertEqual(sum(len(g["slots"]) for g in groups), 3)
        # Jour de référence au-delà de l'horizon : rien.
        self.assertEqual(planning.alternative_slots(teacher, self.last_day + dt.timedelta(days=3), self.today,
                                                    self.last_day, site), [])
        # Jour de référence passé : on commence à aujourd'hui.
        past = planning.alternative_slots(teacher, self.today - dt.timedelta(days=30), self.today, self.last_day, site)
        self.assertTrue(past)
        self.assertGreaterEqual(past[0]["day"], self.today)

    def test_creneaux_de_remplacement_ignorent_les_creneaux_pris(self):
        teacher = make_teacher("Alice", windows=((1, "14:00", "15:00"),))
        tuesday = next_weekday(1, 14, 0, weeks_ahead=1)
        make_booking(teacher, tuesday)
        groups = planning.alternative_slots(teacher, tuesday.date(), self.today, self.last_day, SiteSettings.load())
        starts = [slot.starts_at for g in groups for slot in g["slots"]]
        self.assertNotIn(tuesday, starts)
        self.assertIn(tuesday + dt.timedelta(minutes=30), starts)

    def test_prochaine_semaine_avec_creneaux(self):
        teacher = make_teacher("Alice", windows=())
        site = SiteSettings.load()
        self.assertIsNone(planning.next_week_with_slots(teacher, timeutils.monday_of(self.today), self.last_day, site))
        # Une ouverture ponctuelle lointaine : trouvée en parcourant plusieurs blocs de 8 semaines.
        day = self.today + dt.timedelta(days=150)
        start = timeutils.aware(day, dt.time(10, 0))
        AvailabilityException.objects.create(
            teacher=teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=1)
        )
        found = planning.next_week_with_slots(teacher, timeutils.monday_of(self.today), self.last_day, site)
        self.assertEqual(found, timeutils.monday_of(day))
        # Au-delà de la recherche : rien.
        self.assertIsNone(
            planning.next_week_with_slots(teacher, timeutils.monday_of(day) + dt.timedelta(days=7), self.last_day, site)
        )


class ProtectionTests(TestCase):
    def request(self, **meta):
        request = RequestFactory().post("/", **meta)
        request.client_ip = "198.51.100.7"
        return request

    def test_jeton_de_formulaire(self):
        token = protection.new_form_token()
        key = protection.read_form_token(token)
        self.assertEqual(len(key), 32)
        self.assertLessEqual(len(protection.idempotency_key(key)), 64)
        self.assertNotEqual(protection.new_form_token(), token)
        self.assertEqual(protection.read_form_token(token), key)

    def test_jeton_de_formulaire_invalide(self):
        token = protection.new_form_token()
        for bad in (None, "", "x", token + "a", token[:-2], "z" * 201, token.replace(":", ";")):
            self.assertIsNone(protection.read_form_token(bad), bad)

    def test_jeton_de_formulaire_perime(self):
        token = protection.new_form_token()
        later = timeutils.now().timestamp() + protection.FORM_TOKEN_MAX_AGE + 5
        with mock.patch("django.core.signing.time.time", return_value=later):
            self.assertIsNone(protection.read_form_token(token))

    def test_les_jetons_ne_sont_pas_interchangeables(self):
        self.assertIsNone(protection.read_success_token(protection.new_form_token()))
        self.assertIsNone(protection.read_form_token(protection.new_success_token(5)))
        other_salt = signing.TimestampSigner(salt="autre").sign("5")
        self.assertIsNone(protection.read_success_token(other_salt))

    def test_jeton_de_confirmation(self):
        token = protection.new_success_token(42)
        self.assertEqual(protection.read_success_token(token), 42)
        not_a_number = signing.TimestampSigner(salt=protection.SUCCESS_TOKEN_SALT).sign("abc")
        for bad in (None, "", "x", token + "a", "z" * 201, not_a_number):
            self.assertIsNone(protection.read_success_token(bad), bad)
        later = timeutils.now().timestamp() + protection.SUCCESS_TOKEN_MAX_AGE + 5
        with mock.patch("django.core.signing.time.time", return_value=later):
            self.assertIsNone(protection.read_success_token(token))

    def test_limitation_de_debit(self):
        request = self.request()
        with mock.patch.object(protection, "CONSULT_LIMIT", 2):
            self.assertTrue(protection.consult_allowed(request))
            self.assertTrue(protection.consult_allowed(request))
            self.assertFalse(protection.consult_allowed(request))
        with mock.patch.object(protection, "BOOKING_LIMIT", 1):
            self.assertTrue(protection.booking_allowed(request))
            self.assertFalse(protection.booking_allowed(request))
        # Une autre adresse n'est pas touchée.
        other = self.request()
        other.client_ip = "198.51.100.8"
        self.assertTrue(protection.booking_allowed(other))

    def test_adresse_inconnue_est_regroupee(self):
        request = RequestFactory().post("/")
        with mock.patch.object(protection, "BOOKING_LIMIT", 1):
            self.assertTrue(protection.booking_allowed(request))
            self.assertFalse(protection.booking_allowed(request))

    @override_settings(ALLOWED_HOSTS=["resa.exemple.fr", "localhost"])
    def test_controle_d_origine(self):
        same = self.request(HTTP_HOST="resa.exemple.fr", HTTP_ORIGIN="https://resa.exemple.fr")
        self.assertTrue(protection.same_origin_post(same))
        port = self.request(HTTP_HOST="localhost:8000", HTTP_ORIGIN="http://localhost:8000")
        self.assertTrue(protection.same_origin_post(port))
        for origin in ("https://pirate.example", "null", "https://resa.exemple.fr.pirate.example", ""):
            request = self.request(HTTP_HOST="resa.exemple.fr", HTTP_ORIGIN=origin)
            self.assertFalse(protection.same_origin_post(request), origin)
        no_origin = self.request(HTTP_HOST="resa.exemple.fr")
        self.assertTrue(protection.same_origin_post(no_origin))
        cross = self.request(HTTP_HOST="resa.exemple.fr", HTTP_SEC_FETCH_SITE="cross-site")
        self.assertFalse(protection.same_origin_post(cross))
        same_site = self.request(HTTP_HOST="resa.exemple.fr", HTTP_SEC_FETCH_SITE="same-origin")
        self.assertTrue(protection.same_origin_post(same_site))

    def test_les_valeurs_par_defaut_sont_documentees(self):
        self.assertEqual((protection.BOOKING_LIMIT, protection.BOOKING_WINDOW), (20, 60 * 60))
        self.assertEqual((protection.CONSULT_LIMIT, protection.CONSULT_WINDOW), (300, 10 * 60))
        self.assertLessEqual(protection.SUCCESS_TOKEN_MAX_AGE, 15 * 60)


class TemplateTagTests(SimpleTestCase):
    def test_couleur_du_professeur(self):
        teacher = mock.Mock(color="#2c6e49")
        self.assertEqual(teacher_style(teacher), "--teacher-color:#2c6e49;--teacher-ink:#ffffff")
        light = mock.Mock(color="#ffe9a8")
        self.assertEqual(teacher_style(light), "--teacher-color:#ffe9a8;--teacher-ink:#28262a")

    def test_couleur_invalide_remplacee_par_la_couleur_par_defaut(self):
        for bad in ("", None, "rouge", "#12345", "#1234567", 'red;background:url(x)', '#fff"onload="x', "#ggg000"):
            style = teacher_style(mock.Mock(color=bad))
            self.assertTrue(style.startswith("--teacher-color:#76546e;"), (bad, style))

    def test_telephone_dans_un_lien(self):
        self.assertEqual(tel_href("04 70 00 00 00"), "0470000000")
        self.assertEqual(tel_href("+33 4 70 00 00 00"), "+33470000000")
        self.assertEqual(tel_href("04 70 00 00 00\" onclick=\"x"), "0470000000")
        self.assertEqual(tel_href(None), "")
