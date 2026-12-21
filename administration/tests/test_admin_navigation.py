"""Navigation de l'administration (version 0.7.0-rc2, choix du propriétaire : « un onglet À traiter à la place de
l'accueil et un onglet Que voulez-vous faire ? ») : sept onglets, aria-current, sous-navigations, « À traiter »,
« Que voulez-vous faire ? », « Données et sécurité ». Les adresses d'avant ne changent pas.
"""

import datetime as dt
import re
from unittest import mock

from django.test import Client
from django.urls import reverse

from administration import todo
from administration.tests.admin_helpers import AdminTestCase, login, make_mail, messages_of, url
from core import timeutils
from core.models import OutboundEmail, SiteSettings, StaffUser, Teacher, WeeklyAvailability
from core.tests.factories import make_user

Role = StaffUser.Role
TABS = ["À traiter", "Que voulez-vous faire ?", "Professeurs", "Comptes", "E-mails", "Réglages", "Données et sécurité"]


def tab_texts(html):
    nav = html[html.index('<nav class="admin-tabs"') : html.index("</nav>", html.index('<nav class="admin-tabs"'))]
    links = re.findall(r"<a [^>]*>(.*?)</a>", nav, flags=re.S)
    return [re.sub(r"<[^>]+>", "", re.sub(r'<span class="tab-count".*?</span>', "", link)).replace("&nbsp;", " ")
            .split(" (")[0].strip() for link in links]


def current_links(html):
    """Textes des liens marqués aria-current="page" (menu de gauche, onglets, sous-navigation). Les filtres propres à
    la page des e-mails (« Tous », « En échec »…) ne comptent pas."""
    if '<nav class="admin-tabs sub-tabs"' in html:
        start = html.index('<nav class="admin-tabs sub-tabs"')
        html = html[:start] + html[html.index("</nav>", start) :]
    found = re.findall(r'<a [^>]*aria-current="page"[^>]*>(.*?)</a>', html, flags=re.S)
    return [re.sub(r"<[^>]+>", "", text).replace("&nbsp;", " ").split(" (")[0].strip() for text in found]


class TabsTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(contact_email="contact@example.fr")
        for teacher in (self.teacher, self.other_teacher):
            WeeklyAvailability.objects.create(teacher=teacher, weekday=1, start_time=dt.time(9), end_time=dt.time(12))

    def test_sept_onglets_dans_l_ordre(self):
        html = self.client.get(url("users")).content.decode()
        self.assertEqual(tab_texts(html), TABS)
        for old in ("Instruments", "Paramètres", "Liste de blocage", "Données personnelles (RGPD)", ">Accueil<"):
            self.assertNotIn(old, html[html.index('<nav class="admin-tabs"') : html.index("</nav>")])

    def test_aria_current_sur_l_onglet_y_compris_sur_les_sous_pages(self):
        mail = make_mail()
        cases = [
            (url("home"), "À traiter", None),
            (url("tasks"), "Que voulez-vous faire ?", None),
            (url("teachers"), "Professeurs", None),
            (url("teacher_edit", pk=self.teacher.pk), "Professeurs", None),
            (url("users"), "Comptes", None),
            (url("user_edit", pk=self.agent.pk), "Comptes", None),
            (url("mail"), "E-mails", None),
            (url("mail_detail", pk=mail.pk), "E-mails", None),
            (url("settings"), "Réglages", None),
            (url("lists"), "Réglages", "Formulaire de réservation"),
            (url("list_order", kind="instruments"), "Réglages", "Formulaire de réservation"),
            (url("list_item_edit", kind="instruments", pk=self.instrument.pk), "Réglages", "Formulaire de réservation"),
            (url("list_item_delete", kind="instruments", pk=self.instrument.pk), "Réglages", "Formulaire de réservation"),
            (url("settings_subject", subject="reservation"), "Réglages", "Réservation et rappels"),
            (url("settings_subject", subject="etablissement"), "Réglages", "Établissement et contact"),
            (url("embed"), "Réglages", "Intégration"),
            (url("settings_subject", subject="accessibilite"), "Réglages", "Déclaration d'accessibilité"),
            (url("data_security"), "Données et sécurité", None),
            (url("rgpd"), "Données et sécurité", "Demandes des familles"),
            (url("blocklist"), "Données et sécurité", "Adresses bloquées"),
            (url("access_log"), "Données et sécurité", "Journal des consultations"),
            (url("security"), "Données et sécurité", "Journal de sécurité"),
            (url("data_settings", subject="conservation"), "Données et sécurité", "Conservation des données"),
            (url("data_settings", subject="informations"), "Données et sécurité", "Informations aux familles"),
            (url("data_settings", subject="connexions"), "Données et sécurité", "Sécurité des connexions"),
        ]
        for address, tab, sub in cases:
            with self.subTest(address=address):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode().replace("&#x27;", "'")
                current = current_links(html)
                # Menu de gauche (« Administration »), l'onglet, et l'entrée de la sous-navigation s'il y en a une.
                self.assertEqual(current, ["Administration", tab] + ([sub] if sub else []), current)

    def test_sous_navigation_seulement_dans_les_deux_espaces(self):
        self.assertNotIn("admin-subnav", self.client.get(url("users")).content.decode())
        self.assertNotIn("admin-subnav", self.client.get(url("settings")).content.decode())  # la liste la remplace
        self.assertNotIn("admin-subnav", self.client.get(url("data_security")).content.decode())
        html = self.client.get(url("security")).content.decode()
        self.assertIn('aria-label="Pages de «&nbsp;Données et sécurité&nbsp;»"', html)
        self.assertIn(f'<a href="{reverse("reports:export_all")}">Export complet des données</a>', html)
        html = self.client.get(url("embed")).content.decode()
        self.assertIn('aria-label="Sujets des réglages"', html)

    def test_adresses_inchangees(self):
        for name, address in (
            ("home", "/gestion/administration/"),
            ("settings", "/gestion/administration/parametres"),
            ("embed", "/gestion/administration/integration"),
            ("lists", "/gestion/administration/listes"),
            ("blocklist", "/gestion/administration/liste-de-blocage"),
            ("rgpd", "/gestion/administration/donnees-personnelles"),
            ("security", "/gestion/administration/securite"),
            ("access_log", "/gestion/administration/consultations"),
            ("users", "/gestion/administration/comptes"),
            ("teachers", "/gestion/administration/professeurs"),
            ("mail", "/gestion/administration/courriels"),
        ):
            self.assertEqual(url(name), address)

    def test_aucun_nom_abandonne_dans_les_pages_des_deux_espaces(self):
        for address in (url("settings"), url("data_security"), url("lists"), url("embed"), url("blocklist"),
                        url("settings_subject", subject="reservation"), url("data_settings", subject="conservation")):
            with self.subTest(address=address):
                html = self.client.get(address).content.decode()
                main = html[html.index("<main") :]
                # Jetons de sécurité tirés au hasard : ils peuvent contenir « DPO » par hasard.
                main = re.sub(r'(csrfmiddlewaretoken" value|data-csrf)="[^"]*"', "", main)
                for old in ("Paramètres", "paramètres", "Liste de blocage", "DPO", "habilitation", "Désactiver"):
                    self.assertNotIn(old, main)


class TodoTests(AdminTestCase):
    """« À traiter » : seulement ce qui demande une action, chaque ligne avec son bouton."""

    def setUp(self):
        super().setUp()
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(contact_email="contact@example.fr")
        for teacher in (self.teacher, self.other_teacher):
            WeeklyAvailability.objects.create(teacher=teacher, weekday=1, start_time=dt.time(9), end_time=dt.time(12))

    def items(self):
        return self.client.get(url("home")).context["items"]

    def test_rien_a_traiter(self):
        response = self.client.get(url("home"))
        self.assertEqual(response.context["items"], [])
        self.assertContains(response, "Rien à traiter pour le moment.")
        self.assertContains(response, f'<a href="{url("tasks")}">Que voulez-vous faire&nbsp;?</a>', html=True)
        self.assertNotContains(response, "tab-count")
        self.assertEqual(todo.todo_count(response.wsgi_request), 0)

    def test_e_mails_en_echec_et_en_retard_sans_coordonnees(self):
        make_mail(OutboundEmail.Status.FAILED, to="famille.secrete@example.invalid")
        make_mail(OutboundEmail.Status.FAILED, to="autre.famille@example.invalid")
        late = make_mail(OutboundEmail.Status.PENDING, to="encore@example.invalid")
        OutboundEmail.objects.filter(pk=late.pk).update(next_attempt_at=timeutils.now() - dt.timedelta(minutes=20))
        make_mail(OutboundEmail.Status.PENDING, to="recent@example.invalid")  # pas en retard
        response = self.client.get(url("home"))
        kinds = {item.kind: item for item in response.context["items"]}
        self.assertEqual(set(kinds), {"mail_failed", "mail_late"})
        self.assertIn("2 e-mails en échec", kinds["mail_failed"].text)
        self.assertEqual(kinds["mail_failed"].url, f"{url('mail')}?state=failed")
        self.assertIn("1 e-mail attend depuis plus de 15", kinds["mail_late"].text)
        self.assertEqual(kinds["mail_late"].url, f"{url('mail')}?state=pending")
        html = response.content.decode()
        for address in ("famille.secrete", "autre.famille", "encore@", "recent@"):
            self.assertNotIn(address, html)

    def test_compte_bloque_et_bouton_debloquer(self):
        until = timeutils.now() + dt.timedelta(minutes=10)
        StaffUser.objects.filter(pk=self.agent.pk).update(locked_until=until, failed_logins=5)
        [item] = self.items()
        self.assertEqual(item.kind, "locked")
        self.assertIn(f"Le compte d'Agent à gérer est bloqué jusqu'à {timeutils.format_time(until)}", item.text)
        self.assertTrue(item.post)
        html = self.client.get(url("home")).content.decode()
        self.assertIn(f'<form method="post" action="{url("user_unlock", pk=self.agent.pk)}">', html)
        self.assertIn(f'<input type="hidden" name="next" value="{url("home")}">', html)
        self.assertIn('Débloquer<span class="sr-only"> le compte d&#x27;Agent à gérer</span>', html)
        # Le bouton passe par la vue habituelle (règles et journal inchangés) et revient ici.
        response = self.client.post(url("user_unlock", pk=self.agent.pk), {"next": url("home")})
        self.assertRedirects(response, url("home"))
        self.assertEqual(self.items(), [])

    def test_invitation_dont_le_lien_n_est_plus_valable(self):
        invited = StaffUser.objects.create_user(email="nouveau@example.fr", full_name="Nouvel Agent", role=Role.READER)
        self.assertEqual(self.items(), [])  # lien encore valable (3 jours)
        sent = timeutils.now() - dt.timedelta(days=4)
        StaffUser.objects.filter(pk=invited.pk).update(created_at=sent)
        [item] = self.items()
        self.assertEqual((item.kind, item.action_label, item.post), ("invitation", "Renvoyer l'invitation", True))
        self.assertIn("Nouvel Agent n'a pas encore activé son compte", item.text)
        self.assertEqual(item.url, url("user_invite", pk=invited.pk))
        # Un nouvel envoi (lien annulé et renvoyé) remet le compteur à zéro.
        response = self.client.post(url("user_invite", pk=invited.pk), {"next": url("home")})
        self.assertRedirects(response, url("home"))
        self.assertTrue(any("invitation est mise en file" in text for text in messages_of(response)))
        self.assertEqual(self.items(), [])
        # Compte désactivé : rien à traiter.
        StaffUser.objects.filter(pk=invited.pk).update(links_revoked_at=sent, is_active=False)
        self.assertEqual(self.items(), [])

    def test_professeur_sans_horaire(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher).delete()
        [item] = self.items()
        self.assertEqual(item.kind, "schedule")
        self.assertEqual(item.action_label, "Ajouter des horaires habituels")
        # Bouton direct : le formulaire d'ajout des horaires habituels de ce professeur.
        self.assertEqual(item.url, reverse("administration:availability_weekly_add", args=[self.teacher.pk]))
        self.assertEqual(self.client.get(item.url).status_code, 200)
        # Professeur « Hors réservation » : rien à traiter (les familles ne peuvent pas réserver avec ce professeur).
        Teacher.objects.filter(pk=self.teacher.pk).update(active=False)
        self.assertEqual(self.items(), [])

    def test_contact_manquant_et_domaines_refuses(self):
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(
            contact_email="", contact_phone="", notification_domains="montlucon.fr"
        )
        Teacher.objects.filter(pk=self.teacher.pk).update(notification_email="alice@gmail.com")
        kinds = {item.kind: item for item in self.items()}
        self.assertEqual(set(kinds), {"contact", "domains"})
        self.assertEqual(kinds["contact"].url, url("settings_subject", subject="etablissement"))
        self.assertEqual(kinds["domains"].url, url("data_settings", subject="informations") + "#adresses-refusees")
        self.assertContains(self.client.get(kinds["domains"].url), 'id="adresses-refusees"')

    def test_nombre_de_l_onglet_sur_toutes_les_pages(self):
        make_mail(OutboundEmail.Status.FAILED)
        StaffUser.objects.filter(pk=self.agent.pk).update(locked_until=timeutils.now() + dt.timedelta(minutes=5))
        for address in (url("home"), url("users"), url("settings"), url("settings_subject", subject="accessibilite")):
            with self.subTest(address=address):
                html = self.client.get(address).content.decode()
                self.assertIn('À traiter <span class="tab-count" aria-hidden="true">2</span>', html)
                self.assertIn('<span class="sr-only"> (2)</span>', html)

    def test_au_dela_de_cinq_comptes_une_ligne_resume(self):
        until = timeutils.now() + dt.timedelta(minutes=5)
        ids = [make_user(Role.READER).pk for _ in range(7)]
        StaffUser.objects.filter(pk__in=ids).update(locked_until=until)
        response = self.client.get(url("home"))
        items = response.context["items"]
        self.assertEqual(len(items), 6)
        self.assertEqual(items[-1].text, "Et 2 autres comptes bloqués.")
        self.assertEqual(items[-1].url, f"{url('users')}?state=locked")
        self.assertEqual(response.context["todo_count"], 7)
        self.assertEqual(todo.todo_count(response.wsgi_request), 7)

    def test_date_de_blocage_un_autre_jour(self):
        now = timeutils.aware(dt.date(2026, 12, 1), dt.time(10))
        StaffUser.objects.filter(pk=self.agent.pk).update(locked_until=now + dt.timedelta(days=1))
        with mock.patch.object(timeutils, "now", return_value=now):
            [item] = self.items()
        self.assertIn("bloqué jusqu'au mercredi 2 décembre 2026 à 10:00", item.text)


class TasksTests(AdminTestCase):
    def test_taches_rangees_par_groupe(self):
        response = self.client.get(url("tasks"))
        html = response.content.decode()
        groups = [title for title, _tasks in response.context["groups"]]
        self.assertEqual(
            groups, ["Professeurs et créneaux", "Comptes des agents", "Familles et e-mails", "Site et réglages", "Aide"]
        )
        self.assertNotIn("quick-link", html)  # plus aucune tuile qui recopie les onglets
        tasks = {task.label: task.url for _title, items in response.context["groups"] for task in items}
        # Les tâches d'un professeur passent par « Pour quel professeur ? » avec leur cible.
        choose = reverse("administration:availability_open_add_choose")
        self.assertEqual(
            tasks["Ajouter des créneaux prioritaires (examens…)"], f"{choose}?cible=ajouter-creneaux-prioritaires"
        )
        self.assertEqual(tasks["Modifier les horaires habituels d'un professeur"], f"{choose}?cible=horaires-habituels")
        # Même verbe que la page où la tâche mène (« Modifier les horaires habituels ») : aucune tâche « Changer les
        # horaires habituels ».
        self.assertNotIn("Changer les horaires habituels d'un professeur", tasks)
        page = self.client.get(tasks["Modifier les horaires habituels d'un professeur"])
        self.assertContains(page, "<title>Modifier les horaires habituels")
        self.assertEqual(tasks["Fermer une période"], f"{choose}?cible=fermer-une-periode")
        self.assertEqual(tasks["Changer la durée d'un rendez-vous"], f"{choose}?cible=duree")
        self.assertEqual(tasks["Créer un compte"], url("user_create"))
        self.assertEqual(tasks["Empêcher une adresse de réserver"], url("blocklist"))
        self.assertEqual(tasks["Modifier la liste des instruments"], url("lists"))
        self.assertEqual(tasks["Afficher la réservation sur le site de la ville"], url("embed"))
        self.assertIn("par exemple pour les élèves qui préparent un examen", html.lower())

    def test_creneaux_prioritaires_par_pour_quel_professeur(self):
        """La tâche passe par « Pour quel professeur ? », puis le formulaire, case prioritaire cochée."""
        groups = self.client.get(url("tasks")).context["groups"]
        tasks = {task.label: task.url for _title, items in groups for task in items}
        address = tasks["Ajouter des créneaux prioritaires (examens…)"]
        choose = self.client.get(address)
        self.assertEqual(choose.status_code, 200)
        self.assertContains(choose, 'name="cible" value="ajouter-creneaux-prioritaires"')
        response = self.client.get(
            reverse("administration:availability_open_add_choose"),
            {"cible": "ajouter-creneaux-prioritaires", "prof": self.teacher.pk},
        )
        target = reverse("administration:availability_open_add", args=[self.teacher.pk]) + "?prioritaire=1"
        self.assertRedirects(response, target, fetch_redirect_response=False)
        form = self.client.get(target)
        self.assertEqual(form.status_code, 200)
        self.assertTrue(form.context["form"].initial.get("priority") or form.context["form"]["priority"].value())

    def test_taches_d_un_professeur_jusqu_a_la_page_visee(self):
        """Après « Pour quel professeur ? », chaque tâche arrive au formulaire ou à la section de la page
        Disponibilités, et cette section existe."""
        groups = self.client.get(url("tasks")).context["groups"]
        tasks = {task.label: task.url for _title, items in groups for task in items}
        availability = f"{url('availability')}?prof={self.teacher.pk}"
        expected = {
            "Modifier les horaires habituels d'un professeur": f"{availability}#horaires-habituels",
            "Fermer une période": reverse("administration:availability_closure_add", args=[self.teacher.pk]),
            "Changer la durée d'un rendez-vous": f"{availability}&changer=duree#duree",
        }
        for label, target in expected.items():
            with self.subTest(task=label):
                response = self.client.get(f"{tasks[label]}&prof={self.teacher.pk}")
                self.assertRedirects(response, target, fetch_redirect_response=False)
                page = self.client.get(target.split("#")[0])
                self.assertEqual(page.status_code, 200)
                if "#" in target:
                    self.assertContains(page, f'id="{target.split("#")[1]}"')

    def test_chaque_lien_de_tache_repond(self):
        response = self.client.get(url("tasks"))
        for _title, items in response.context["groups"]:
            for task in items:
                with self.subTest(task=task.label):
                    self.assertEqual(self.client.get(task.url.split("#")[0]).status_code, 200)


class DataSecurityTests(AdminTestCase):
    def test_pages_et_export(self):
        response = self.client.get(url("data_security"))
        titles = [entry["title"] for entry in response.context["entries"]]
        self.assertEqual(
            titles,
            [
                "Demandes des familles",
                "Adresses bloquées",
                "Journal des consultations",
                "Journal de sécurité",
                "Conservation des données",
                "Informations aux familles",
                "Sécurité des connexions",
            ],
        )
        self.assertContains(response, reverse("reports:export_all"))

    def test_demandes_des_familles_sans_le_droit_dit_a_qui_s_adresser(self):
        admin = make_user(Role.ADMIN, contacts="own")
        client = login(Client(), admin)
        overview = client.get(url("data_security"))
        self.assertContains(overview, url("rgpd"))  # l'entrée reste visible
        self.assertContains(overview, "Réservé au délégué à la protection des données et aux administrateurs qui ont le droit « Toutes les coordonnées ».")
        response = client.get(url("rgpd"))
        self.assertEqual(response.status_code, 403)  # refus serveur inchangé
        self.assertContains(response, "le droit «&nbsp;Toutes les coordonnées&nbsp;»", status_code=403)
        self.assertContains(response, "Transmettez la demande au délégué à la protection des données", status_code=403)
        self.assertNotContains(response, "habilitation", status_code=403)
        self.assertEqual(current_links(response.content.decode()), ["Administration", "Données et sécurité",
                                                                     "Demandes des familles"])

    def test_noms_retenus(self):
        self.assertContains(self.client.get(url("rgpd")), "<h1>Demandes des familles</h1>", html=True)
        blocklist = self.client.get(url("blocklist"))
        self.assertContains(blocklist, "<h1>Adresses bloquées</h1>", html=True)
        self.assertContains(blocklist, ">Bloquer</button>")
        from django.template.loader import get_template

        source = get_template("administration/admin_access_log.html").template.source
        self.assertIn("pour le délégué à la protection des données", source)
        self.assertNotIn("DPO", source)

    def test_reservee_aux_administrateurs(self):
        # Version 1.4.0 : gestionnaire, lecteur et DPO ont une partie de l'administration (test_profils_cinq.py).
        for role in (Role.PROFESSOR,):
            client = login(Client(), make_user(role, contacts="all", teacher=self.teacher))
            for name in ("home", "tasks", "data_security"):
                with self.subTest(role=role, page=name):
                    response = client.get(url(name))
                    self.assertEqual(response.status_code, 403)
                    self.assertNotContains(response, "admin-tabs", status_code=403)
