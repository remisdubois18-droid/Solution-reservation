"""Coordonnées du conservatoire partout où une famille doit le joindre (audit du 27 novembre 2026, point 4).

Un seul composant (resco/_contact.html, et emails/_contact.txt pour les e-mails) ; quatre configurations des
Paramètres vérifiées sur chaque écran concerné : téléphone seul, e-mail seul, téléphone et e-mail, aucun moyen de
contact. Liens « tel: » sans espace et « mailto: » corrects, jamais de lien vide, aucune coordonnée inventée ; sans
aucun moyen de contact, une phrase qui ne promet rien (« adressez-vous directement au conservatoire ») et un
avertissement à l'administrateur (Paramètres, tableau de bord, contrôle resco.W201 de check --deploy --database).
"""

import html as html_module
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.template import engines
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from administration.tests.admin_helpers import login
from core import views
from core.models import BlockedEmail, SiteSettings, StaffUser, Teacher, phone_href
from core.services import mail as mail_service
from core.services import tokens
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from public import protection
from public.tests.helpers import booking_post

PHONE = "04 70 00 00 00"
PHONE_HREF = "0470000000"
EMAIL = "accueil@conservatoire.invalid"
CONFIGS = {
    "téléphone seul": {"contact_phone": PHONE, "contact_email": ""},
    "e-mail seul": {"contact_phone": "", "contact_email": EMAIL},
    "téléphone et e-mail": {"contact_phone": PHONE, "contact_email": EMAIL},
    "aucun moyen de contact": {"contact_phone": "", "contact_email": ""},
}


def set_contact(**values):
    SiteSettings.load()  # la ligne des Paramètres existe (installation neuve : créée au premier accès)
    # Le contact du délégué à la protection des données (rempli au départ) est vidé : ces tests ne regardent que les
    # coordonnées du conservatoire, et il ajouterait son propre lien « mailto: ».
    values.setdefault("dpo_contact", "")
    SiteSettings.objects.filter(pk=1).update(**values)


class ContactAssertions:
    def assert_contact_block(self, html, lead, config):
        """Le composant, tel qu'il doit être rendu pour cette configuration, après le début de phrase `lead`."""
        text = " ".join(html_module.unescape(html).split())
        lead = " ".join(lead.split())
        phone, email = config["contact_phone"], config["contact_email"]
        # Jamais de lien vide, quelle que soit la configuration.
        self.assertNotIn('href="tel:"', html)
        self.assertNotIn('href="mailto:"', html)
        if phone:
            self.assertIn(f'<a href="tel:{PHONE_HREF}">{PHONE}</a>', html)
        else:
            self.assertNotIn('href="tel:', html)
        if email:
            self.assertIn(f'<a href="mailto:{EMAIL}">{EMAIL}</a>', html)
        else:
            self.assertNotIn('href="mailto:', html)
        if phone or email:
            self.assertIn(f"{lead}, contactez le conservatoire :", text)
            self.assertNotIn("adressez-vous directement au conservatoire", text)
        else:
            self.assertIn(f"{lead}, adressez-vous directement au conservatoire.", text)
            self.assertNotIn("contactez le conservatoire", text.lower())

    def assert_contact_text(self, text, lead, config):
        """Même règle dans un e-mail (texte brut)."""
        phone, email = config["contact_phone"], config["contact_email"]
        if phone and email:
            expected = f"{lead}, contactez le conservatoire au {PHONE} ou à {EMAIL}."
        elif phone:
            expected = f"{lead}, contactez le conservatoire au {PHONE}."
        elif email:
            expected = f"{lead}, contactez le conservatoire à {EMAIL}."
        else:
            expected = f"{lead}, adressez-vous directement au conservatoire."
        self.assertIn(expected, text)
        if not (phone or email):
            self.assertNotIn("contactez le conservatoire", text.lower())


class PhoneHrefTests(SimpleTestCase):
    def test_numero_du_lien_tel(self):
        cases = {
            "04 70 00 00 00": "0470000000",
            "04.70.00.00.00": "0470000000",
            "+33 4 70 00 00 00": "+33470000000",
            "+33 (0)4 70 00 00 00": "+33470000000",
            "------": "",
            "": "",
            None: "",
        }
        for phone, expected in cases.items():
            with self.subTest(phone=phone):
                self.assertEqual(phone_href(phone), expected)

    def test_un_telephone_sans_chiffre_n_est_pas_un_moyen_de_contact(self):
        self.assertFalse(SiteSettings(contact_phone="------", contact_email="").has_contact)
        self.assertTrue(SiteSettings(contact_phone="", contact_email=EMAIL).has_contact)
        self.assertTrue(SiteSettings(contact_phone=PHONE, contact_email="").has_contact)


class EcransPublicsTests(ContactAssertions, TestCase):
    """Accueil sans professeur, semaine sans créneau, repli quand la réservation en ligne échoue (page et intégrée)."""

    def setUp(self):
        for name in ("BOOKING_LIMIT", "CONSULT_LIMIT"):
            patcher = mock.patch.object(protection, name, 10_000)
            patcher.start()
            self.addCleanup(patcher.stop)

    def for_each(self, check):
        for config_name, config in CONFIGS.items():
            for base in ("", "/integre"):
                with self.subTest(config=config_name, version=base or "page autonome"):
                    set_contact(**config)
                    check(base, config)

    def test_accueil_sans_professeur(self):
        def check(base, config):
            response = self.client.get(f"{base}/")
            self.assertContains(response, "Aucun professeur disponible")
            self.assert_contact_block(response.content.decode(), "Pour organiser votre rendez-vous", config)

        self.for_each(check)

    def test_professeur_sans_aucun_creneau(self):
        teacher = make_teacher("Élodie N'Guessan", windows=())

        def check(base, config):
            response = self.client.get(f"{base}/professeur/{teacher.pk}/")
            self.assertContains(response, "Aucun créneau n'est ouvert pour le moment.")
            self.assert_contact_block(response.content.decode(), "Pour organiser votre rendez-vous", config)

        self.for_each(check)

    def test_reservation_impossible_en_ligne(self):
        teacher = make_teacher("Élodie N'Guessan", windows=((1, "14:00", "17:00"),))
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value="famille.dupont@example.invalid")
        slot = next_weekday(1, 14)

        def check(base, config):
            response = self.client.post(f"{base}/professeur/{teacher.pk}/reserver/", booking_post(slot))
            self.assertContains(response, "Réservation impossible en ligne pour le moment")
            self.assert_contact_block(response.content.decode(), "Pour organiser votre rendez-vous", config)

        self.for_each(check)

    def test_formulaire_sans_javascript(self):
        teacher = make_teacher("Élodie N'Guessan", windows=((1, "14:00", "17:00"),))
        slot = next_weekday(1, 14)

        def check(base, config):
            response = self.client.get(f"{base}/professeur/{teacher.pk}/reserver/", {"debut": slot.isoformat()})
            html = response.content.decode()
            noscript = html[html.index("<noscript>") : html.index("</noscript>")]
            self.assertIn("JavaScript est nécessaire pour confirmer en ligne.", noscript)
            self.assert_contact_block(noscript, "Pour réserver sans JavaScript", config)

        self.for_each(check)


class LienPersonnelTests(ContactAssertions, TestCase):
    def setUp(self):
        self.teacher = make_teacher("Élodie N'Guessan", windows=((1, "14:00", "17:00"),))
        self.booking = make_booking(self.teacher, next_weekday(1, 14), email="famille@example.invalid")
        self.token = tokens.issue_link(self.booking)

    def test_lien_inconnu_ou_expire(self):
        for config_name, config in CONFIGS.items():
            with self.subTest(config=config_name):
                set_contact(**config)
                response = self.client.get(reverse("personal:open", kwargs={"token": "x" * 43}))
                self.assertEqual(response.status_code, 404)
                self.assert_contact_block(response.content.decode(), "Si cela ne marche toujours pas", config)

    def test_mon_rendez_vous(self):
        self.client.get(reverse("personal:open", kwargs={"token": self.token}))
        for config_name, config in CONFIGS.items():
            with self.subTest(config=config_name):
                set_contact(**config)
                html = self.client.get(reverse("personal:home")).content.decode()
                self.assert_contact_block(html, "Pour toute question", config)

    def test_professeur_qui_ne_propose_plus_de_rendez_vous(self):
        self.client.get(reverse("personal:open", kwargs={"token": self.token}))
        Teacher.objects.filter(pk=self.teacher.pk).update(active=False)
        for config_name, config in CONFIGS.items():
            with self.subTest(config=config_name):
                set_contact(**config)
                html = self.client.get(reverse("personal:home")).content.decode()
                self.assertIn("vous pouvez toujours annuler ce rendez-vous, mais pas le déplacer en ligne", html)
                self.assert_contact_block(html, "Pour déplacer ce rendez-vous", config)


class PagesDInformationEtErreurTests(ContactAssertions, TestCase):
    def test_a_propos_confidentialite_accessibilite(self):
        pages = {
            "/a-propos": "Pour toute question sur ce service",
            "/confidentialite": "Pour toute question",
            "/accessibilite": "Si vous n'arrivez pas à accéder à un contenu ou à un service",
        }
        for config_name, config in CONFIGS.items():
            for url, lead in pages.items():
                with self.subTest(config=config_name, page=url):
                    set_contact(**config)
                    self.assert_contact_block(self.client.get(url).content.decode(), lead, config)

    def test_informations_de_confidentialite_et_d_accessibilite_conservees(self):
        privacy = html_module.unescape(self.client.get("/confidentialite").content.decode())
        self.assertIn("Montluçon Communauté est le responsable du traitement.", privacy)
        self.assertIn("contacter le délégué à la protection des données de la collectivité", privacy)
        accessibility = html_module.unescape(self.client.get("/accessibilite").content.decode())
        self.assertIn("pas encore publié de schéma pluriannuel", accessibility)
        self.assertIn("Nous organiserons votre rendez-vous autrement", accessibility)
        self.assertIn("Défenseur des droits", accessibility)

    def test_page_d_erreur_500(self):
        for config_name, config in CONFIGS.items():
            with self.subTest(config=config_name):
                set_contact(**config)
                request = RequestFactory().get("/")
                request.session = {}
                response = views.server_error(request)
                self.assertEqual(response.status_code, 500)
                self.assert_contact_block(
                    response.content.decode(), "Pas d'e-mail ? Pour savoir si votre réservation est enregistrée", config
                )

    def test_page_de_secours_sans_coordonnee_inventee(self):
        self.assertIn("adressez-vous au conservatoire", views._FALLBACK_500)
        self.assertNotIn("appelez", views._FALLBACK_500)


class EmailsAuxFamillesTests(ContactAssertions, TestCase):
    """Chaque e-mail qui renvoie vers le conservatoire passe par emails/_contact.txt."""

    CASES = (
        ("family_confirmation", {"link": ""}, "Pour toute question, ou pour déplacer ou annuler ce rendez-vous"),
        ("family_moved", {"link": ""}, "Pour toute question, ou pour déplacer ou annuler ce rendez-vous"),
        ("family_new_link", {"link": ""}, "Pour toute question"),
        ("family_priority_deadline", {"link": "", "answer_changed": True}, "Pour toute question"),
        (
            "family_priority_deadline",
            {"link": "https://exemple.invalid/l", "answer_changed": True},
            "Si cette réponse est inexacte, pour la faire corriger",
        ),
        ("family_reminder", {"link": "", "can_change": False}, "En cas d'empêchement"),
        ("family_reminder", {"link": ""}, "En cas d'empêchement"),
        ("family_replaced", {"link": "", "priority_someone": "un élève prioritaire"}, "Pour toute question"),
        ("family_email_changed", {"masked_email": "f***@example.invalid"}, "Si vous n'êtes pas à l'origine de ce changement"),
    )

    def test_quatre_configurations(self):
        teacher = make_teacher("Élodie N'Guessan")
        booking = make_booking(teacher, next_weekday(1, 14), email="famille@example.invalid")
        engine = engines["text"]
        for config_name, config in CONFIGS.items():
            set_contact(**config)
            for kind, extra, lead in self.CASES:
                with self.subTest(config=config_name, e_mail=kind, lead=lead):
                    text = engine.get_template(f"emails/{kind}.txt").render(mail_service.booking_context(booking, **extra))
                    self.assert_contact_text(text, lead, config)
                    # Pied des e-mails : la ligne « Contact » seulement avec une coordonnée, jamais vide.
                    if config["contact_phone"] or config["contact_email"]:
                        self.assertIn("\nContact : ", text)
                    else:
                        self.assertNotIn("Contact :", text)


class AvertissementAdministrateurTests(TestCase):
    def setUp(self):
        login(self.client, make_user(StaffUser.Role.ADMIN, contacts="all"))

    def test_parametres_et_tableau_de_bord(self):
        for config_name, config in CONFIGS.items():
            with self.subTest(config=config_name):
                set_contact(**config)
                settings_page = self.client.get(reverse("administration:settings")).content.decode()
                home = html_module.unescape(self.client.get(reverse("administration:home")).content.decode())
                missing = not (config["contact_phone"] or config["contact_email"])
                self.assertEqual("Aucun moyen de contact n'est renseigné." in settings_page, missing)
                self.assertEqual("aucun moyen de contact du conservatoire n'est renseigné" in home, missing)
                if missing:
                    # « À traiter » (ancien accueil) mène à la page « Établissement et contact ».
                    subject = reverse("administration:settings_subject", kwargs={"subject": "etablissement"})
                    self.assertIn(f'href="{subject}"', home)
                    page = self.client.get(subject).content.decode()
                    self.assertIn('id="contact-manquant"', page)

    def test_telephone_sans_chiffre_compte_comme_aucun(self):
        set_contact(contact_phone="------", contact_email="")
        subject = reverse("administration:settings_subject", kwargs={"subject": "etablissement"})
        self.assertContains(self.client.get(subject), 'id="contact-manquant"')
        self.assertContains(self.client.get(reverse("administration:settings")), "Aucun moyen de contact n'est renseigné.")
        self.assertNotContains(self.client.get("/"), 'href="tel:')


class ControleDeMiseEnProductionTests(TestCase):
    def run_check(self, *args):
        out, err = StringIO(), StringIO()
        call_command("check", *args, stdout=out, stderr=err)
        return out.getvalue() + err.getvalue()

    def test_coordonnees_et_domaines_lus_dans_la_base(self):
        for config_name, config in CONFIGS.items():
            with self.subTest(config=config_name):
                set_contact(**config)
                output = self.run_check("--deploy", "--database", "default")
                missing = not (config["contact_phone"] or config["contact_email"])
                self.assertEqual("(resco.W201)" in output, missing)
                self.assertIn("(resco.W202)", output)
        SiteSettings.objects.filter(pk=1).update(notification_domains="montlucon.fr")
        self.assertNotIn("(resco.W202)", self.run_check("--deploy", "--database", "default"))

    def test_sans_base_demandee_rien_n_est_lu(self):
        set_contact(contact_phone="", contact_email="")
        output = self.run_check("--deploy")
        self.assertNotIn("resco.W201", output)
        self.assertNotIn("resco.W202", output)
        self.assertNotIn("resco.W20", self.run_check())
