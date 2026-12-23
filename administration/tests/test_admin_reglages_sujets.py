"""Réglages découpés en pages courtes, une par sujet (version 0.7.0-rc2, choix du propriétaire « proposition A »).

Ce qui est vérifié ici, en plus des bornes et des valeurs par défaut de test_admin_settings.py :
- enregistrer un sujet ne change AUCUN réglage d'un autre sujet (cases à cocher comprises : une case absente du
  formulaire ne vaut pas « décochée »), et seules les colonnes du sujet sont écrites en base ;
- le journal de sécurité garde l'avant / l'après, limité aux réglages du sujet ;
- chaque réglage : une phrase d'aide reliée au champ, le reste derrière « En savoir plus » ;
- droits (administrateur seulement, à chaque requête), jeton CSRF, adresses inconnues.
"""

from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from administration.forms_admin import SETTINGS_SUBJECTS, SUBJECTS_BY_KEY, SiteSettingsForm
from administration.tests.admin_helpers import AdminTestCase, inspect, login, messages_of, url
from administration.tests.test_admin_settings import settings_data, subject_url
from core.models import SecurityEvent, SiteSettings, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role

# Valeurs valides, toutes différentes des valeurs par défaut : de quoi changer chaque réglage d'un coup.
CHANGED = {
    "organization_name": "Conservatoire à rayonnement départemental",
    "service_name": "Accueil musical",
    "contact_email": "accueil@example.fr",
    "contact_phone": "04 70 11 22 33",
    "booking_horizon_days": "60",
    "max_active_bookings_per_email": "4",
    "family_cutoff_hours": "12",
    "booking_min_notice_hours": "6",
    "require_email_confirmation": "on",
    "confirmation_minutes": "45",
    "reminder_hours": "12",
    "priority_replace_hours": "24",
    "embed_allowed_origins": "https://www.exemple.fr",
    "accessibility_status": "partial",
    "accessibility_date": "2027-02-01",
    "accessibility_results": "Taux de conformité : 80 %.",
    "accessibility_schema_url": "https://www.exemple.fr/accessibilite",
    "accessibility_plan_url": "https://www.exemple.fr/plan",
    "accessibility_auditor": "Organisme d'exemple",
    "accessibility_non_compliant": "Contenus d'exemple.",
    "accessibility_test_environment": "Navigateur d'exemple",
    "accessibility_tools": "Outil d'exemple",
    "accessibility_pages": "Accueil",
    "retention_months": "24",
    "personal_link_days": "30",
    "log_retention_months": "6",
    "access_log_retention_months": "6",
    "blocklist_retention_months": "6",
    "controller_name": "Communauté d'exemple",
    "dpo_contact": "dpo@exemple.fr",
    "privacy_notice": "Texte des familles.",
    "notification_domains": "exemple.fr",
    "staff_idle_minutes": "15",
    "staff_max_sessions": "2",
}


# Anciennes cases du lien avec Outlook (retiré en version 0.7.0-rc2) : envoyées avec les autres, elles ne doivent
# rien changer, quel que soit le sujet enregistré.
RETIRED = {"outlook_feed_enabled": "on", "outlook_invitations_enabled": "on", "outlook_student_names": "on"}


def retired_values(site):
    return tuple(getattr(site, name) for name in RETIRED)


def values(site):
    return {name: getattr(site, name) for name in SiteSettingsForm.Meta.fields}


class SubjectsTests(AdminTestCase):
    def test_chaque_reglage_dans_un_seul_sujet_et_les_34_reglages_couverts(self):
        names = [name for subject in SETTINGS_SUBJECTS for name in subject.fields]
        # 29 en version 0.7.0-rc1, moins les trois cases du lien avec Outlook (retiré), plus le responsable du
        # traitement (version 0.7.0-rc5), plus cinq mentions de la déclaration d'accessibilité (audit ACC-01), plus la
        # validité du lien personnel (audit RGP-15), plus le délai minimal avant un rendez-vous réservé en ligne
        # (audit MET-03).
        self.assertEqual(len(names), 34)
        self.assertFalse(set(RETIRED) & set(names))
        self.assertFalse(set(RETIRED) & set(SiteSettingsForm.Meta.fields))
        self.assertEqual(sorted(names), sorted(SiteSettingsForm.Meta.fields))
        self.assertEqual(sorted(CHANGED), sorted(names))

    def test_chaque_page_ne_montre_que_les_champs_de_son_sujet(self):
        for subject in SETTINGS_SUBJECTS:
            with self.subTest(subject=subject.key):
                response = self.client.get(subject_url(subject.fields[0]))
                self.assertEqual(response.status_code, 200)
                form = response.context["form"]
                self.assertEqual(list(form.fields), list(subject.fields))
                self.assertContains(response, f"<h1>{subject.title}</h1>", html=True)
                html = response.content.decode()
                for other in SiteSettingsForm.Meta.fields:
                    if other not in subject.fields:
                        self.assertNotIn(f'name="{other}"', html)

    def test_enregistrer_un_sujet_ne_change_aucun_reglage_d_un_autre_sujet(self):
        """Tous les réglages envoyés à la fois, chaque fois à la page d'un seul sujet : seuls les siens changent."""
        for subject in SETTINGS_SUBJECTS:
            with self.subTest(subject=subject.key):
                SiteSettings.objects.all().delete()
                SecurityEvent.objects.all().delete()
                before = values(SiteSettings.load())
                response = self.client.post(subject_url(subject.fields[0]), {**CHANGED, **RETIRED})
                self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
                self.assertEqual(retired_values(SiteSettings.load()), (False, False, False))
                after = values(SiteSettings.load())
                changed = {name for name in after if after[name] != before[name]}
                self.assertEqual(changed, set(subject.fields))
                event = SecurityEvent.objects.get(kind="admin_settings_updated")
                self.assertEqual(set(event.detail["changes"]), set(subject.fields))

    def test_une_case_cochee_d_un_autre_sujet_reste_cochee(self):
        """Une case absente d'un envoi vaut « décochée » pour Django : le formulaire d'un sujet ne doit jamais
        décocher celles des autres (confirmation par e-mail), ni les anciennes cases du lien avec Outlook (retiré),
        gardées en base pour un retour arrière simple et qu'aucun sujet ne contient plus."""
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(
            require_email_confirmation=True, outlook_feed_enabled=True, outlook_student_names=True
        )
        for field in ("contact_email", "accessibility_status", "retention_months", "staff_idle_minutes"):
            self.client.post(subject_url(field), settings_data())
        site = SiteSettings.load()
        self.assertTrue(site.require_email_confirmation)
        self.assertTrue(site.outlook_feed_enabled)
        self.assertTrue(site.outlook_student_names)
        # Sur la page du sujet lui-même, la case décochée est bien enregistrée décochée.
        data = settings_data(
            confirmation_minutes=str(site.confirmation_minutes), priority_replace_hours=str(site.priority_replace_hours)
        )
        response = self.client.post(subject_url("require_email_confirmation"), data)
        self.assertEqual(response.status_code, 302)
        site = SiteSettings.load()
        self.assertFalse(site.require_email_confirmation)
        self.assertEqual((site.outlook_feed_enabled, site.outlook_student_names), (True, True))

    def test_seules_les_colonnes_du_sujet_sont_ecrites(self):
        """update_fields : un autre administrateur qui enregistre un autre sujet au même moment n'est pas écrasé."""
        site = SiteSettings.load()
        with CaptureQueriesContext(connection) as queries:
            self.client.post(subject_url("staff_idle_minutes"), {"staff_idle_minutes": "20", "staff_max_sessions": "3"})
        updates = [q["sql"] for q in queries.captured_queries if q["sql"].startswith('UPDATE "core_sitesettings"')]
        self.assertEqual(len(updates), 1)
        assignments = updates[0].split(" SET ", 1)[1].split(" WHERE ", 1)[0]
        columns = {part.split("=")[0].strip().strip('"') for part in assignments.split(", ")}
        self.assertEqual(columns, {"staff_idle_minutes", "staff_max_sessions", "updated_at"})
        self.assertTrue(any("FOR UPDATE" in q["sql"] for q in queries.captured_queries))  # ligne relue sous verrou
        self.assertEqual(SiteSettings.load().staff_idle_minutes, 20)
        self.assertEqual(SiteSettings.load().booking_horizon_days, site.booking_horizon_days)

    def test_valeur_d_un_autre_sujet_invalide_ignoree(self):
        """Un champ d'un autre sujet, même invalide, n'est ni lu ni validé."""
        response = self.client.post(
            subject_url("staff_idle_minutes"),
            {"staff_idle_minutes": "45", "booking_horizon_days": "0", "contact_email": "pas-un-email"},
        )
        self.assertEqual(response.status_code, 302)
        site = SiteSettings.load()
        self.assertEqual((site.staff_idle_minutes, site.booking_horizon_days, site.contact_email), (45, 180, ""))

    def test_message_de_reussite_et_retour_sur_la_page_du_sujet(self):
        response = self.client.post(subject_url("reminder_hours"), settings_data(reminder_hours="6"))
        self.assertRedirects(response, subject_url("reminder_hours"))
        self.assertIn("Les réglages « Réservation et rappels » sont enregistrés.", messages_of(response))

    def test_erreur_resume_qui_prend_le_focus_et_titre(self):
        response = self.client.post(subject_url("reminder_hours"), settings_data(reminder_hours="400"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn("data-focus-on-load", html)
        self.assertIn('href="#id_reminder_hours"', html)
        title = html[html.index("<title>") + 7 : html.index("</title>")]
        self.assertTrue(title.startswith("Erreur&nbsp;: Réservation et rappels · Administration"), title)
        # La saisie n'est pas enregistrée : la page le sait (avertissement en quittant).
        self.assertIn("data-unsaved-guard data-unsaved", html)
        self.assertEqual(SiteSettings.load().reminder_hours, 24)

    def test_aide_courte_reliee_et_en_savoir_plus(self):
        response = self.client.get(subject_url("max_active_bookings_per_email"))
        html = response.content.decode()
        self.assertIn('aria-describedby="aide-max_active_bookings_per_email"', html)
        self.assertIn('<div class="field-help" id="aide-max_active_bookings_per_email">0 signifie sans limite', html)
        self.assertIn('<details class="more-help"><summary>En savoir plus', html)
        self.assertIn("comptent avec « prenom@… »", html)
        # Une seule phrase d'aide reliée au champ : l'explication longue n'y est pas recopiée.
        form = response.context["form"]
        for name, field in form.fields.items():
            with self.subTest(field=name):
                if getattr(field, "more_help", ""):
                    self.assertNotIn(field.more_help, field.help_text)

    def test_valeurs_par_defaut_quand_le_champ_est_vide(self):
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(
            confirmation_minutes=90, priority_replace_hours=12, access_log_retention_months=30,
            blocklist_retention_months=30, staff_idle_minutes=90, staff_max_sessions=7,
        )
        self.client.post(subject_url("confirmation_minutes"), settings_data(confirmation_minutes="", priority_replace_hours=""))
        self.client.post(
            subject_url("access_log_retention_months"),
            settings_data(access_log_retention_months="", blocklist_retention_months=""),
        )
        self.client.post(subject_url("staff_idle_minutes"), {"staff_idle_minutes": "", "staff_max_sessions": ""})
        site = SiteSettings.load()
        self.assertEqual((site.confirmation_minutes, site.priority_replace_hours), (30, 48))
        self.assertEqual((site.access_log_retention_months, site.blocklist_retention_months), (12, 12))
        self.assertEqual((site.staff_idle_minutes, site.staff_max_sessions), (30, 3))

    def test_avertissements_gardes(self):
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(contact_email="", contact_phone="")
        self.assertContains(self.client.get(subject_url("contact_email")), 'id="contact-manquant"')
        self.assertContains(self.client.get(url("settings")), "Aucun moyen de contact n'est renseigné.")
        self.assertContains(self.client.get(subject_url("notification_domains")), 'id="domaines-non-restreints"')

    def test_adresses_inconnues_ou_d_un_autre_espace(self):
        for address in (
            url("settings_subject", subject="inconnu"),
            url("settings_subject", subject="integration"),  # page « Intégration »
            url("settings_subject", subject="conservation"),  # rangé dans « Données et sécurité »
            url("data_settings", subject="reservation"),
            url("data_settings", subject="inconnu"),
        ):
            with self.subTest(address=address):
                self.assertEqual(self.client.get(address).status_code, 404)
                self.assertEqual(self.client.post(address, CHANGED).status_code, 404)
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())

    def test_la_liste_des_reglages_ne_modifie_rien(self):
        """Ancienne page à formulaire unique restée ouverte pendant la mise à jour : rien n'est enregistré, et un
        message le dit (au lieu d'une page 405 vide)."""
        before = values(SiteSettings.load())
        response = self.client.post(url("settings"), CHANGED)
        self.assertRedirects(response, url("settings"))
        self.assertTrue(any("Rien n'a été enregistré" in text for text in messages_of(response)))
        self.assertEqual(values(SiteSettings.load()), before)
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())

    def test_libelle_du_journal(self):
        from administration.views_journal import EVENT_LABELS

        self.assertEqual(EVENT_LABELS["admin_settings_updated"], "Réglages modifiés")

    def test_garde_des_modifications_non_enregistrees(self):
        html = self.client.get(subject_url("dpo_contact")).content.decode()
        self.assertIn("data-unsaved-guard", html)
        self.assertNotIn("data-unsaved-guard data-unsaved", html)
        self.assertEqual(html.count("data-leave-guard"), 2)  # « Toutes les pages… » et « Annuler »
        self.assertIn(f'href="{url("data_security")}" data-leave-guard', html)


class SubjectRightsTests(AdminTestCase):
    """Administrateur seulement, vérifié côté serveur à chaque requête (GET et POST)."""

    def test_autres_roles_refuses_et_rien_ne_change(self):
        addresses = [url("settings"), url("data_security"), url("embed")] + [
            subject_url(subject.fields[0]) for subject in SETTINGS_SUBJECTS
        ]
        for role in (Role.READER, Role.PROFESSOR):  # version 1.4.0 : le gestionnaire a les réglages
            client = login(Client(), make_user(role, teacher=self.teacher if role == Role.PROFESSOR else None))
            for address in addresses:
                with self.subTest(role=role, address=address):
                    self.assertEqual(client.get(address).status_code, 403)
                    self.assertEqual(client.post(address, CHANGED).status_code, 403)
        self.assertEqual(SiteSettings.load().booking_horizon_days, 180)
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())

    def test_jeton_csrf_obligatoire(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        for subject in SETTINGS_SUBJECTS:
            with self.subTest(subject=subject.key):
                self.assertEqual(client.post(subject_url(subject.fields[0]), CHANGED).status_code, 403)
        self.assertEqual(SiteSettings.load().booking_horizon_days, 180)

    def test_formulaires_avec_jeton_et_libelles(self):
        for subject in SETTINGS_SUBJECTS:
            with self.subTest(subject=subject.key):
                page = inspect(self.client.get(subject_url(subject.fields[0])))
                self.assertTrue(all(form["csrf"] for form in page.forms if form["method"] == "post"))
                for field_id, _type, aria in page.fields:
                    if field_id != "embed-code":
                        self.assertTrue(field_id in page.label_for or aria, field_id)


class IntegrationPageTests(AdminTestCase):
    """« Intégration » : le code à coller et les sites autorisés sur une seule page, avec son « Enregistrer »."""

    def test_enregistrer_les_sites_autorises_depuis_la_page(self):
        response = self.client.post(url("embed"), {"embed_allowed_origins": "HTTPS://www.Exemple.fr/"})
        self.assertRedirects(response, url("embed"))
        self.assertEqual(SiteSettings.load().allowed_origins(), ["https://www.exemple.fr"])
        self.assertIn("Les réglages « Intégration » sont enregistrés.", messages_of(response))
        event = SecurityEvent.objects.get(kind="admin_settings_updated")
        self.assertEqual(event.detail["changes"], {"embed_allowed_origins": {"old": [], "new": ["https://www.exemple.fr"]}})

    def test_erreur_sur_la_page_avec_le_code(self):
        response = self.client.post(url("embed"), {"embed_allowed_origins": "http://pas-https.fr"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ligne 1")
        self.assertContains(response, 'id="embed-code"')  # le code reste affiché
        self.assertEqual(SiteSettings.load().embed_allowed_origins, "")

    def test_le_formulaire_ne_touche_qu_aux_sites_autorises(self):
        response = self.client.post(url("embed"), CHANGED)
        self.assertEqual(response.status_code, 302)
        site = SiteSettings.load()
        self.assertEqual(site.embed_allowed_origins, "https://www.exemple.fr")
        self.assertEqual((site.booking_horizon_days, site.require_email_confirmation), (180, False))
        self.assertEqual(SUBJECTS_BY_KEY["integration"].fields, ("embed_allowed_origins",))
