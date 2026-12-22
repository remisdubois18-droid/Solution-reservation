"""Réglages du site (EF-09, EF-18) : une page par sujet, validation stricte des sites autorisés, journalisation.

Depuis la version 0.7.0-rc2, chaque sujet a sa page et son « Enregistrer » (administration/views_settings.py). Les
tests d'avant passent par la page du sujet du réglage vérifié (`subject_url`) ; ce qu'ils vérifient n'a pas changé.
"""

from django.test import Client, SimpleTestCase
from django.urls import reverse

from administration.forms_admin import SETTINGS_SUBJECTS, normalize_origin
from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from core.models import SecurityEvent, SiteSettings


def subject_of(field):
    """Le sujet des réglages qui contient ce champ."""
    return next(subject for subject in SETTINGS_SUBJECTS if field in subject.fields)


def subject_url(field):
    """Adresse de la page du sujet qui contient ce réglage (« Intégration » : la page Intégration)."""
    subject = subject_of(field)
    if subject.key == "integration":
        return reverse("administration:embed")
    name = "administration:data_settings" if subject.space == "donnees" else "administration:settings_subject"
    return reverse(name, kwargs={"subject": subject.key})


def settings_data(**overrides):
    data = {
        "organization_name": "Conservatoire de Montluçon",
        "service_name": "Réservation de créneaux",
        "contact_email": "contact@example.fr",
        "contact_phone": "04 70 00 00 00",
        "booking_horizon_days": "90",
        "max_active_bookings_per_email": "0",
        "family_cutoff_hours": "24",
        "booking_min_notice_hours": "0",
        "reminder_hours": "48",
        "retention_months": "12",
        "log_retention_months": "12",
        "privacy_notice": "",
        "embed_allowed_origins": "",
        "controller_name": "Montluçon Communauté",
    }
    data.update(overrides)
    return data


class OriginNormalizationTests(SimpleTestCase):
    def test_origines_valides(self):
        cases = {
            "https://www.exemple.fr": "https://www.exemple.fr",
            "  HTTPS://WWW.Exemple.FR/  ": "https://www.exemple.fr",
            "https://exemple.fr:8443": "https://exemple.fr:8443",
            "https://exemple.fr:443": "https://exemple.fr",
            "https://exemple.fr:00443": "https://exemple.fr",
            "https://exemple.fr:08443": "https://exemple.fr:8443",
            "https://a.b.c.exemple.fr": "https://a.b.c.exemple.fr",
            "https://xn--caf-dma.fr": "https://xn--caf-dma.fr",
        }
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(normalize_origin(given), expected)

    def test_origines_refusees(self):
        for given in (
            "http://exemple.fr",
            "exemple.fr",
            "//exemple.fr",
            "https://",
            "https://exemple",
            "https://*.exemple.fr",
            "https://exemple.fr/chemin",
            "https://exemple.fr/?a=1",
            "https://exemple.fr#x",
            "https://exemple.fr:0",
            "https://exemple.fr:65536",
            "https://exemple.fr:abc",
            "https://user@exemple.fr",
            "https://exemple.fr https://autre.fr",
            "https://exemple.fr; script-src *",
            "https://exemple.fr\tx",
            "https://café.fr",
            "https://192.168.0.1",
            "https://[::1]",
            "https://-exemple.fr",
            "https://exemple..fr",
            "'self'",
            "*",
            "data:",
            "javascript:alert(1)",
            "",
        ):
            with self.subTest(given=given):
                self.assertIsNone(normalize_origin(given))


class SettingsPageTests(AdminTestCase):
    def test_reglages_s_ouvre_sur_la_liste_des_sujets(self):
        response = self.client.get(url("settings"))
        for title, address in (
            ("Formulaire de réservation", url("lists")),
            ("Réservation et rappels", url("settings_subject", subject="reservation")),
            ("Établissement et contact", url("settings_subject", subject="etablissement")),
            ("Intégration", url("embed")),
            ("Déclaration d&#x27;accessibilité", url("settings_subject", subject="accessibilite")),
        ):
            self.assertContains(response, f'<a href="{address}">{title}</a>', html=True)
        # Les trois sujets rangés dans « Données et sécurité » n'y sont pas, ni le lien avec Outlook (retiré).
        self.assertNotContains(response, url("data_settings", subject="conservation"))
        self.assertNotContains(response, url("settings_subject", subject="outlook"))
        self.assertNotContains(response, "Outlook")
        self.assertNotIn("form", response.context)  # aucune saisie sur cette page
        page = self.client.get(url("settings_subject", subject="reservation"))
        self.assertContains(page, "0 signifie sans limite")
        self.assertEqual(len(SETTINGS_SUBJECTS), 7)  # 0.7.0-rc2 : « Lien avec Outlook » retiré

    def test_enregistrement_et_journal(self):
        data = settings_data(booking_horizon_days="120", reminder_hours="0", contact_phone="04.70.00.00.01")
        response = self.client.post(subject_url("booking_horizon_days"), data)
        self.assertRedirects(response, subject_url("booking_horizon_days"))
        response = self.client.post(subject_url("contact_phone"), data)
        self.assertRedirects(response, subject_url("contact_phone"))
        site = SiteSettings.load()
        self.assertEqual((site.booking_horizon_days, site.reminder_hours, site.family_cutoff_hours), (120, 0, 24))
        self.assertEqual(site.contact_phone, "04.70.00.00.01")
        event = SecurityEvent.objects.filter(kind="admin_settings_updated").earliest("pk")
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["changes"]["booking_horizon_days"], {"old": 180, "new": 120})
        self.assertEqual(event.detail["changes"]["reminder_hours"], {"old": 24, "new": 0})

    def test_aucun_changement_aucun_evenement(self):
        site = SiteSettings.load()
        data = settings_data(
            booking_horizon_days=site.booking_horizon_days,
            reminder_hours=site.reminder_hours,
            family_cutoff_hours=site.family_cutoff_hours,
            contact_email=site.contact_email,
            contact_phone=site.contact_phone,
        )
        for field in ("booking_horizon_days", "contact_email"):
            response = self.client.post(subject_url(field), data)
            self.assertTrue(any("Aucune modification" in text for text in messages_of(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())

    def test_le_texte_rgpd_n_est_pas_recopie_dans_le_journal(self):
        self.client.post(subject_url("privacy_notice"), settings_data(privacy_notice="Texte confidentiel très long. " * 20))
        event = SecurityEvent.objects.get(kind="admin_settings_updated")
        change = event.detail["changes"]["privacy_notice"]
        self.assertIn("caractères", change["new"])
        self.assertNotIn("confidentiel", str(event.detail))

    def test_modifier_le_texte_rgpd_a_longueur_egale_est_detecte(self):
        self.client.post(subject_url("privacy_notice"), settings_data(privacy_notice="AAAA"))
        SecurityEvent.objects.all().delete()
        self.client.post(subject_url("privacy_notice"), settings_data(privacy_notice="BBBB"))
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())

    def test_delai_minimal_laisse_vide_vaut_zero(self):
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(booking_min_notice_hours=5)
        response = self.client.post(
            subject_url("booking_min_notice_hours"), settings_data(booking_min_notice_hours="")
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SiteSettings.load().booking_min_notice_hours, 0)

    def test_bornes_des_valeurs_numeriques(self):
        invalid = {
            "booking_horizon_days": ["0", "731", "-1", "abc", ""],
            "max_active_bookings_per_email": ["-1", "51"],
            "family_cutoff_hours": ["-1", "721"],
            "booking_min_notice_hours": ["-1", "721"],
            "reminder_hours": ["-1", "337"],
            "retention_months": ["0", "121"],
            "log_retention_months": ["0", "61"],
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    response = self.client.post(subject_url(field), settings_data(**{field: value}))
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.context["form"].errors[field])
        self.assertEqual(SiteSettings.load().booking_horizon_days, 180)

    def test_valeurs_limites_acceptees(self):
        data = settings_data(
            booking_horizon_days="1",
            max_active_bookings_per_email="50",
            family_cutoff_hours="720",
            booking_min_notice_hours="720",
            reminder_hours="336",
            retention_months="120",
            log_retention_months="60",
        )
        for field in ("booking_horizon_days", "retention_months"):
            self.assertEqual(self.client.post(subject_url(field), data).status_code, 302)
        site = SiteSettings.load()
        self.assertEqual(
            (site.booking_horizon_days, site.max_active_bookings_per_email, site.family_cutoff_hours),
            (1, 50, 720),
        )
        self.assertEqual(site.booking_min_notice_hours, 720)
        self.assertEqual((site.reminder_hours, site.retention_months, site.log_retention_months), (336, 120, 60))

    def test_champs_obligatoires_et_formats(self):
        for overrides in (
            {"organization_name": ""},
            {"service_name": "  "},
            {"contact_email": "pas-un-email"},
            {"contact_phone": "<script>"},
            {"contact_phone": "0470"},
        ):
            with self.subTest(overrides=overrides):
                field = next(iter(overrides))
                self.assertEqual(self.client.post(subject_url(field), settings_data(**overrides)).status_code, 200)

    def test_contacts_facultatifs(self):
        response = self.client.post(subject_url("contact_email"), settings_data(contact_email="", contact_phone=""))
        self.assertEqual(response.status_code, 302)

    def test_erreurs_reliees_aux_champs(self):
        html = self.client.post(subject_url("booking_horizon_days"), settings_data(booking_horizon_days="0")).content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn('aria-describedby="aide-booking_horizon_days erreur-booking_horizon_days"', html)
        self.assertIn('href="#id_booking_horizon_days"', html)


class DeclarationsSettingsTests(AdminTestCase):
    """Audit ui-accessibilite#1 et rgpd-donnees#4 : déclaration d'accessibilité et contact du délégué à la protection
    des données réglables par l'administrateur, sans développeur."""

    def test_valeurs_par_defaut(self):
        site = SiteSettings.load()
        self.assertEqual(site.accessibility_status, "non")
        self.assertEqual(site.dpo_contact, "dpo@montlucon-communaute.fr")
        self.assertEqual(site.controller_name, "Montluçon Communauté")
        response = self.client.get(subject_url("accessibility_status"))
        self.assertContains(response, 'name="accessibility_status" value="non"')
        response = self.client.get(subject_url("dpo_contact"))
        self.assertContains(response, "Contact du délégué à la protection des données")

    def test_enregistrement_apres_un_audit(self):
        data = settings_data(
            dpo_contact="  Délégué de la Ville  —  dpo@montlucon.fr  ",
            accessibility_status="partial",
            accessibility_date="15/03/2027",
            accessibility_results="Taux de conformité : 82 %.\n\nNon accessible : l'agenda.",
            accessibility_schema_url="www.montlucon.fr/accessibilite",
            accessibility_plan_url="https://www.montlucon.fr/accessibilite/plan-2027",
        )
        response = self.client.post(subject_url("accessibility_status"), data)
        self.assertRedirects(response, subject_url("accessibility_status"))
        response = self.client.post(subject_url("dpo_contact"), data)
        self.assertRedirects(response, subject_url("dpo_contact"))
        site = SiteSettings.load()
        self.assertEqual(site.dpo_contact, "Délégué de la Ville — dpo@montlucon.fr")
        self.assertEqual(site.accessibility_status, "partial")
        self.assertEqual(site.accessibility_date.isoformat(), "2027-03-15")
        self.assertEqual(site.accessibility_schema_url, "https://www.montlucon.fr/accessibilite")
        changes = SecurityEvent.objects.filter(kind="admin_settings_updated").earliest("pk").detail["changes"]
        self.assertEqual(changes["accessibility_status"], {"old": "non", "new": "partial"})
        self.assertEqual(changes["accessibility_date"], {"old": "2026-11-04", "new": "2027-03-15"})
        self.assertIn("caractères", changes["accessibility_results"]["new"])  # texte résumé, pas recopié
        # Date au format du calendrier du navigateur, et champs laissés vides : valeurs gardées ou par défaut.
        self.client.post(subject_url("accessibility_date"), settings_data(accessibility_date="2027-04-01"))
        site = SiteSettings.load()
        self.assertEqual(site.accessibility_date.isoformat(), "2027-04-01")
        self.assertEqual(site.accessibility_status, "non")
        self.client.post(subject_url("accessibility_date"), settings_data(accessibility_date=""))
        self.assertEqual(SiteSettings.load().accessibility_date.isoformat(), "2027-04-01")

    def test_erreurs_claires(self):
        response = self.client.post(
            subject_url("accessibility_schema_url"),
            settings_data(accessibility_schema_url="pas une adresse", accessibility_date="31/02/2027"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Saisissez une adresse de page web, par exemple https://www.ville.fr/")
        self.assertContains(response, "Saisissez une date valide, par exemple 15/01/2027.")
        self.assertContains(response, 'aria-invalid="true"')


class EmbedOriginSettingsTests(AdminTestCase):
    def save_origins(self, text):
        return self.client.post(url("embed"), settings_data(embed_allowed_origins=text))

    def test_origines_normalisees_et_dedoublonnees(self):
        response = self.save_origins("HTTPS://www.Exemple.fr/\n\nhttps://www.exemple.fr\r\nhttps://autre.fr:8443\n")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SiteSettings.load().embed_allowed_origins, "https://www.exemple.fr\nhttps://autre.fr:8443")
        self.assertEqual(SiteSettings.load().allowed_origins(), ["https://www.exemple.fr", "https://autre.fr:8443"])

    def test_origines_invalides_refusees_avec_le_numero_de_ligne(self):
        response = self.save_origins("https://ok.fr\nhttp://pas-ok.fr\nhttps://exemple.fr/page")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ligne 2")
        self.assertContains(response, "Ligne 3")
        self.assertNotContains(response, "Ligne 1 ")
        self.assertEqual(SiteSettings.load().embed_allowed_origins, "")

    def test_injection_dans_l_en_tete_de_securite_impossible(self):
        for payload in (
            "https://ok.fr; script-src *",
            "https://ok.fr 'unsafe-inline'",
            "https://ok.fr\nframe-ancestors *",
            "*",
            "https://*.ok.fr",
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.save_origins(payload).status_code, 200)
        self.assertEqual(SiteSettings.load().embed_allowed_origins, "")

    def test_trop_de_sites(self):
        text = "\n".join(f"https://site{i}.exemple.fr" for i in range(21))
        self.assertContains(self.save_origins(text), "20 sites au plus")

    def test_liste_vide_autorisee(self):
        self.save_origins("https://ok.fr")
        self.assertEqual(self.save_origins("").status_code, 302)
        self.assertEqual(SiteSettings.load().embed_allowed_origins, "")

    def test_les_sites_autorises_pilotent_l_en_tete_frame_ancestors_de_la_page_integree(self):
        public = Client()
        before = public.get("/integre/")
        self.assertIn("frame-ancestors 'self'", before["Content-Security-Policy"])
        self.assertNotIn("exemple.fr", before["Content-Security-Policy"])
        self.save_origins("https://www.exemple.fr\nhttps://blog.exemple.fr:8443")
        after = public.get("/integre/")
        policy = after["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'self' https://www.exemple.fr https://blog.exemple.fr:8443", policy)
        # La page autonome, elle, ne peut jamais être mise dans un cadre.
        self.assertIn("frame-ancestors 'none'", public.get("/")["Content-Security-Policy"])

    def test_un_changement_d_origines_est_journalise(self):
        self.save_origins("https://www.exemple.fr")
        event = SecurityEvent.objects.get(kind="admin_settings_updated")
        self.assertEqual(
            event.detail["changes"]["embed_allowed_origins"], {"old": [], "new": ["https://www.exemple.fr"]}
        )
