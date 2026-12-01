"""Professeurs, Comptes et E-mails (version 0.7.0-rc2, choix du propriétaire, noms 11 à 25 et 30 à 32).

- Listes : UNE action principale par ligne et un menu « Autres actions » (élément details, sans script) ; les actions
  restent des formulaires POST avec jeton CSRF (ou des liens vers leur page de confirmation).
- Professeurs : « Retirer de la réservation » / « Remettre dans la réservation » (bouton non rouge, sans confirmation,
  double clic sans effet) ; page « Changer l'ordre » ; fiche avec « Disponibilités » en tête et la durée affichée avec un
  lien « Changer » ; « Couper le lien avec Outlook » ; « Aide Outlook pas à pas ».
- Comptes : fiche dans l'ordre État → Que faire pour ce compte ? → Identité et droits → Supprimer ; noms retenus ;
  preuve récente, interdiction d'agir sur son propre compte et limite d'envois inchangées.
- Journal de sécurité lisible avec les mêmes noms.
"""

import datetime as dt
import html
import re
from unittest import mock

from django.test import Client
from django.urls import reverse

from accounts import recent_proof, totp
from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core import timeutils
from core.francais import de
from core.models import AvailabilityException, SecurityEvent, SiteSettings, StaffUser, Teacher, WeeklyAvailability
from core.services import outlook
from core.tests.factories import make_user

Role = StaffUser.Role
NBSP = " "


def text(response):
    return html.unescape(response.content.decode())


def block(page, start, end="</li>"):
    """Le morceau de page qui commence à `start` et finit au premier `end` qui suit."""
    begin = page.index(start)
    return page[begin : page.index(end, begin)]


class TeacherListTests(AdminTestCase):
    def test_une_action_principale_et_autres_actions(self):
        page = self.client.get(url("teachers")).content.decode()
        row = block(page, f'<li class="item-row" id="professeur-{self.teacher.pk}">')
        actions = row[row.index('<div class="row-actions">') :]
        # Action principale visible, avant le menu.
        self.assertLess(actions.index("Ouvrir la fiche"), actions.index('<details class="more-actions">'))
        self.assertEqual(actions.count('<summary class="button quiet small-button">Autres actions'), 1)
        menu = actions[actions.index('<details class="more-actions">') :]
        availability = f"{url('availability')}?prof={self.teacher.pk}"
        self.assertIn(f'href="{availability}">Disponibilités', menu)
        self.assertIn(
            f'href="{url("availability_open_add", teacher_id=self.teacher.pk)}?prioritaire=1">Ajouter des créneaux '
            "prioritaires",
            menu,
        )
        self.assertIn(f'href="{url("availability_closure_add", teacher_id=self.teacher.pk)}">Fermer une période', menu)
        # La durée de la ligne est la durée habituelle : des horaires peuvent avoir la leur (durées selon les heures).
        self.assertIn("durée habituelle&nbsp;: 30&nbsp;minutes", row)
        self.assertIn(f'action="{url("teacher_toggle", pk=self.teacher.pk)}"', menu)
        self.assertIn('name="csrfmiddlewaretoken"', menu)
        # Plus de « Monter » / « Descendre » ni de « Désactiver » dans la liste.
        for old in ("Monter", "Descendre", "Désactiver", "Gérer ses disponibilités", "Durée par défaut"):
            self.assertNotIn(old, page)

    def test_retirer_de_la_reservation_bouton_non_rouge(self):
        page = self.client.get(url("teachers")).content.decode()
        menu = block(page, f'action="{url("teacher_toggle", pk=self.teacher.pk)}"', "</form>")
        self.assertIn('<input type="hidden" name="active" value="0">', menu)
        self.assertIn('<button class="button quiet small-button" type="submit">Retirer de la réservation', menu)
        self.assertNotIn("danger", menu)
        # Retour en haut de la liste, sans ancre : le message reçoit le focus et reste à l'écran. Une ancre
        # (#professeur-N) faisait défiler la page après coup : le message sortait de l'écran et le focus se perdait.
        self.assertIn(f'<input type="hidden" name="next" value="{url("teachers")}">', menu)
        self.assertNotIn("#professeur-", menu)

    def test_retirer_puis_remettre_sans_confirmation_et_double_clic_sans_effet(self):
        here = url("teachers")
        for _ in range(2):  # double clic, ou second onglet
            response = self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "0", "next": here})
            self.assertRedirects(response, here, fetch_redirect_response=False)
            self.teacher.refresh_from_db()
            self.assertFalse(self.teacher.active)
        self.assertIn(
            f"Les familles ne peuvent plus réserver avec Alice Martin. Pour annuler, choisissez «{NBSP}Remettre dans la "
            f"réservation{NBSP}».",
            messages_of(response),
        )
        page = text(self.client.get(here))
        self.assertIn('<span class="status-badge inactive">Retiré de la réservation</span>', page)
        self.assertIn("Remettre dans la réservation", page)
        for _ in range(2):
            self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "1", "next": here})
            self.teacher.refresh_from_db()
            self.assertTrue(self.teacher.active)
        self.assertIn('<span class="status-badge active">Proposé aux familles</span>', text(self.client.get(here)))

    def test_double_envoi_un_seul_changement_au_journal(self):
        """Deux « Retirer de la réservation » de suite (double clic sans script, deux onglets, fiche puis liste) : le
        journal de sécurité ne note qu'un retrait, et le second message dit que rien n'a changé."""
        here = url("teachers")
        toggle = url("teacher_toggle", pk=self.teacher.pk)
        self.client.post(toggle, {"active": "0", "next": here})
        response = self.client.post(toggle, {"active": "0", "next": here})
        self.assertRedirects(response, here, fetch_redirect_response=False)
        self.assertEqual(
            messages_of(response)[-1:],
            [f"Les familles ne peuvent déjà plus réserver avec Alice Martin{NBSP}: rien n'a changé."],
        )
        events = SecurityEvent.objects.filter(kind="admin_teacher_activation")
        self.assertEqual([event.detail["active"] for event in events], [False])
        # Même chose pour « Remettre dans la réservation ».
        self.client.post(toggle, {"active": "1", "next": here})
        response = self.client.post(toggle, {"active": "1", "next": here})
        self.assertEqual(
            messages_of(response)[-1:], [f"Les familles peuvent déjà réserver avec Alice Martin{NBSP}: rien n'a changé."]
        )
        self.assertEqual([event.detail["active"] for event in events.order_by("pk")], [False, True])
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.active)

    def test_le_retrait_reste_un_post_avec_jeton(self):
        self.assertEqual(self.client.get(url("teacher_toggle", pk=self.teacher.pk)).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        login(csrf, self.admin)
        response = csrf.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "0"})
        self.assertEqual(response.status_code, 403)
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.active)

    def test_lien_changer_l_ordre(self):
        page = text(self.client.get(url("teachers")))
        self.assertIn(f'<a class="button secondary" href="{url("teacher_order")}">Changer l\'ordre', page)
        Teacher.objects.exclude(pk=self.teacher.pk).delete()
        self.assertNotIn(url("teacher_order"), text(self.client.get(url("teachers"))))  # un seul professeur


class TeacherMessagesWithoutGenderTests(AdminTestCase):
    """Le genre d'un professeur n'est pas connu : les messages ne l'accordent pas au masculin par défaut
    (« Inès Lambert est retiré… il n'est plus proposé »), ils sont tournés sans accord."""

    GENDERED = (" il ", "Il n'a", "est retiré", "est ajouté", "est proposé", "est dans la réservation", "le voient")

    def assertNeutral(self, messages):
        for message in messages:
            for word in self.GENDERED:
                self.assertNotIn(word, message)

    def test_retirer_et_remettre(self):
        self.teacher.display_name = "Inès Lambert"
        self.teacher.save()
        toggle = url("teacher_toggle", pk=self.teacher.pk)
        response = self.client.post(toggle, {"active": "0"})
        retired = messages_of(response)
        self.assertEqual(
            retired[-1],
            f"Les familles ne peuvent plus réserver avec Inès Lambert. Pour annuler, choisissez «{NBSP}Remettre dans "
            f"la réservation{NBSP}».",
        )
        response = self.client.post(toggle, {"active": "1"})  # sans horaire habituel
        back = messages_of(response)
        self.assertEqual(
            back[-1],
            f"Les familles pourront réserver avec Inès Lambert dès que des horaires habituels seront enregistrés{NBSP}: "
            "ajoutez-en dans ses Disponibilités.",
        )
        self.assertNeutral(retired + back)

    def test_ajout_d_un_professeur(self):
        response = self.client.post(
            url("teacher_create"),
            {
                "display_name": "Zoé Test",
                "default_duration": "30",
                "color": "#2d5a87",
                "notify_each_event": "on",
                "digest_hour": "7",
                "account_email": "zoe.test@example.fr",
                "account_contacts": "own",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = messages_of(response)
        self.assertTrue(created[0].startswith(f"Fiche et compte créés pour Zoé Test{NBSP}: une invitation est envoyée"))
        self.assertIn("pour que les familles puissent réserver.", created[0])  # créé sans « Proposé aux familles »
        self.assertNeutral(created)


class TeacherOrderTests(AdminTestCase):
    def test_page_changer_l_ordre(self):
        response = self.client.get(url("teacher_order"))
        self.assertContains(response, "<h1>Changer l&#x27;ordre des professeurs</h1>", html=False)
        page = text(response)
        self.assertLess(page.index("Alice Martin"), page.index("Bruno Petit"))
        first = block(page, f'<li class="order-item" id="ordre-{self.teacher.pk}">')
        # Le premier ne monte pas, le dernier ne descend pas ; chaque bouton est un POST avec jeton CSRF.
        self.assertRegex(first, r'type="submit" disabled>Monter')
        self.assertNotRegex(first, r'type="submit" disabled>Descendre')
        self.assertEqual(first.count('name="csrfmiddlewaretoken"'), 2)
        self.assertIn(f'name="next" value="{url("teacher_order")}#ordre-{self.teacher.pk}"', first)
        self.assertIn('aria-current="page">Professeurs', page)  # onglet surligné sur la sous-page

    def test_descendre_revient_a_la_ligne(self):
        target = f"{url('teacher_order')}#ordre-{self.teacher.pk}"
        response = self.client.post(url("teacher_move", pk=self.teacher.pk), {"direction": "down", "next": target})
        self.assertRedirects(response, target, fetch_redirect_response=False)
        self.assertEqual(
            list(Teacher.objects.order_by("position").values_list("display_name", flat=True)),
            ["Bruno Petit", "Alice Martin"],
        )
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_teacher_reordered").exists())
        # Sans « next » valable : retour à la page « Changer l'ordre ».
        response = self.client.post(
            url("teacher_move", pk=self.teacher.pk), {"direction": "up", "next": "https://ailleurs.example/"}
        )
        self.assertRedirects(response, url("teacher_order"), fetch_redirect_response=False)

    def test_droits(self):
        for role in (Role.MANAGER, Role.READER, Role.PROFESSOR):
            with self.subTest(role=role):
                client = Client()
                login(client, make_user(role=role, teacher=self.teacher if role == Role.PROFESSOR else None))
                self.assertEqual(client.get(url("teacher_order")).status_code, 403)
                response = client.post(url("teacher_move", pk=self.teacher.pk), {"direction": "down"})
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post(url("teacher_order")).status_code, 405)
        self.assertEqual(list(Teacher.objects.order_by("position")), [self.teacher, self.other_teacher])


class TeacherSheetTests(AdminTestCase):
    def test_disponibilites_en_tete_et_duree_avec_changer(self):
        page = text(self.client.get(url("teacher_edit", pk=self.teacher.pk)))
        availability = f"{url('availability')}?prof={self.teacher.pk}"
        head = page[page.index('<section class="panel panel-padded teacher-head"') :]
        head = head[: head.index("</section>")]
        self.assertIn(f'<a class="button" href="{availability}">', head)
        self.assertIn("Disponibilités</a>", head)
        self.assertIn(f'href="{availability}&changer=duree#duree">Changer', head)
        self.assertIn(f"<dt>Durée habituelle</dt><dd>30{NBSP}minutes · ", head)
        self.assertIn('<span class="status-badge active">Proposé aux familles</span>', head)
        # L'en-tête vient avant le formulaire de la fiche.
        self.assertLess(page.index("teacher-head"), page.index('<form class="panel panel-padded admin-form"'))
        for old in ("Ordre d'affichage", "Durée par défaut", "Gérer ses disponibilités", "Proposé aux familles pour"):
            self.assertNotIn(old, page)

    def head(self):
        page = text(self.client.get(url("teacher_edit", pk=self.teacher.pk)))
        head = page[page.index('<section class="panel panel-padded teacher-head"') :]
        return head[: head.index("</section>")]

    def test_horaires_avec_leur_propre_duree_signales_sous_la_duree_habituelle(self):
        # Exemple du propriétaire : 30 minutes en général, le mardi de 09:00 à 12:00 en 15 minutes et de 14:00 à 16:00
        # en 1 heure. La fiche ne doit pas laisser croire que tous les rendez-vous durent 30 minutes.
        self.assertNotIn("leur propre durée", self.head())  # toutes les plages suivent la durée habituelle
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(9), end_time=dt.time(12), duration=15
        )
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(16), duration=60
        )
        WeeklyAvailability.objects.create(  # même durée que l'habituelle : rien à signaler pour elle
            teacher=self.teacher, weekday=4, start_time=dt.time(14), end_time=dt.time(16), duration=30
        )
        head = self.head()
        self.assertIn(f"<dt>Durée habituelle</dt><dd>30{NBSP}minutes · ", head)
        self.assertIn(
            f'<span class="detail-note">Certains horaires ont leur propre durée{NBSP}: 15{NBSP}minutes, 1{NBSP}heure '
            "(voir les Disponibilités).</span>",
            head,
        )

    def test_durees_propres_passees_ou_nombreuses(self):
        today = dt.date(2026, 12, 1)  # heure figée : « terminé » et « à venir » ne dépendent pas du jour de la suite
        patcher = mock.patch.object(timeutils, "now", return_value=timeutils.aware(today, dt.time(10)))
        patcher.start()
        self.addCleanup(patcher.stop)
        WeeklyAvailability.objects.create(  # horaire terminé : ne compte plus
            teacher=self.teacher, weekday=0, start_time=dt.time(9), end_time=dt.time(10), duration=20,
            valid_until=today - dt.timedelta(days=1),
        )
        self.assertNotIn("leur propre durée", self.head())
        start = timeutils.aware(today + dt.timedelta(days=3), dt.time(9))
        for index, minutes in enumerate((10, 20, 45, 90)):  # créneaux ponctuels à venir : quatre durées
            AvailabilityException.objects.create(
                teacher=self.teacher, kind=AvailabilityException.Kind.OPEN,
                starts_at=start + dt.timedelta(days=index), ends_at=start + dt.timedelta(days=index, hours=2),
                duration=minutes,
            )
        # Plus de trois durées : la phrase renvoie aux Disponibilités sans les énumérer.
        self.assertIn(
            '<span class="detail-note">Certains horaires ont leur propre durée (voir les Disponibilités).</span>',
            self.head(),
        )

    def test_a_la_creation_la_duree_reste_demandee(self):
        page = text(self.client.get(url("teacher_create")))
        self.assertIn('name="default_duration"', page)
        self.assertIn("Durée d'un rendez-vous (minutes)", page)
        self.assertNotIn('name="position"', page)
        self.assertNotIn("teacher-head", page)


class TeacherOutlookTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        site = SiteSettings.load()
        site.outlook_feed_enabled = True
        site.save()
        outlook.issue_feed(self.teacher)

    def test_couper_le_lien_avec_outlook(self):
        page = text(self.client.get(url("teacher_edit", pk=self.teacher.pk)))
        self.assertIn(f'href="{url("teacher_outlook_revoke", pk=self.teacher.pk)}">Couper le lien avec Outlook…', page)
        self.assertIn(f'<a href="{reverse("staff:outlook_help")}">Aide Outlook pas à pas</a>', page)
        self.assertNotIn("Désactiver l'adresse", page)
        confirm = self.client.get(url("teacher_outlook_revoke", pk=self.teacher.pk))
        self.assertIn(f"Couper le lien avec Outlook d'Alice Martin{NBSP}?", text(confirm))
        self.assertContains(confirm, '<button class="button danger" type="submit">Couper le lien avec Outlook</button>')
        self.assertContains(confirm, 'aria-current="page">Professeurs')
        self.assertIsNotNone(outlook.feed_of(self.teacher))  # GET : rien n'est fait
        response = self.client.post(url("teacher_outlook_revoke", pk=self.teacher.pk))
        self.assertIsNone(outlook.feed_of(self.teacher))
        self.assertIn(
            f"Le lien avec Outlook d'Alice Martin est coupé{NBSP}: son adresse d'abonnement ne fonctionne plus.",
            messages_of(response),
        )
        event = SecurityEvent.objects.get(kind="outlook_feed_revoked")
        self.assertEqual(set(event.detail), {"teacher"})  # jamais l'adresse
        journal = text(self.client.get(url("security")))
        self.assertIn("Lien avec Outlook coupé", journal)


class AccountListTests(AdminTestCase):
    def row(self, account, page=None):
        page = page or self.client.get(url("users")).content.decode()
        return block(page, f'<li class="item-row" id="compte-{account.pk}">')

    def test_une_action_principale_et_autres_actions_selon_l_etat(self):
        invited = StaffUser.objects.create_user(email="lea@example.fr", full_name="Léa Girard", role=Role.READER)
        locked = make_user(Role.READER, locked_until=timeutils.now() + dt.timedelta(minutes=20), failed_logins=5)
        disabled = make_user(Role.READER, is_active=False)
        page = self.client.get(url("users")).content.decode()
        cases = {
            invited: ({"Renvoyer l'invitation", "Annuler l'invitation", "Désactiver le compte"}, {"Débloquer"}),
            locked: ({"Débloquer", "Réinitialiser le mot de passe", "Désactiver le compte"}, {"Renvoyer"}),
            disabled: ({"Réactiver le compte", "Supprimer définitivement ce compte"}, {"Désactiver le compte"}),
            self.agent: (
                {"Réinitialiser la double authentification", "Réinitialiser le mot de passe", "Désactiver le compte"},
                {"Débloquer", "Réactiver"},
            ),
        }
        for account, (present, absent) in cases.items():
            with self.subTest(account=account.full_name):
                row = html.unescape(self.row(account, page))
                actions = row[row.index('<div class="row-actions">') :]
                self.assertLess(actions.index("Ouvrir la fiche"), actions.index("Autres actions"))
                for label in present:
                    self.assertIn(label, actions)
                for label in absent:
                    self.assertNotIn(label, actions)
                # Chaque formulaire du menu est un POST avec jeton, qui revient à la liste.
                forms = re.findall(r"<form [^>]*>.*?</form>", actions, flags=re.S)
                for form in forms:
                    self.assertIn('method="post"', form)
                    self.assertIn('name="csrfmiddlewaretoken"', form)
                    self.assertIn(f'name="next" value="{url("users")}"', form)

    def test_son_propre_compte_sans_action_dangereuse(self):
        row = html.unescape(self.row(self.admin))
        self.assertIn('<span class="status-badge">Vous</span>', row)
        for label in ("Désactiver le compte", "Réinitialiser la double authentification", "Supprimer"):
            self.assertNotIn(label, row)

    def test_debloquer_depuis_la_liste_revient_a_la_liste(self):
        locked = make_user(Role.READER, locked_until=timeutils.now() + dt.timedelta(minutes=20), failed_logins=5)
        target = f"{url('users')}?state=locked"
        response = self.client.post(url("user_unlock", pk=locked.pk), {"next": target})
        self.assertRedirects(response, target, fetch_redirect_response=False)
        locked.refresh_from_db()
        self.assertIsNone(locked.locked_until)
        self.assertIn(f"Le compte {de(locked.full_name)} est débloqué.", messages_of(response))

    def test_noms_des_etats_et_des_droits(self):
        make_user(Role.READER, locked_until=timeutils.now() + dt.timedelta(minutes=20))
        StaffUser.objects.create_user(email="lea@example.fr", full_name="Léa Girard", role=Role.READER)
        page = text(self.client.get(url("users")))
        self.assertIn('<span class="status-badge failed">Bloqué</span>', page)
        self.assertIn('<span class="status-badge queued">Invitation en attente</span>', page)
        self.assertIn(f"Coordonnées des familles{NBSP}: Toutes les coordonnées", page)
        self.assertIn(f"Coordonnées des familles{NBSP}: Aucune coordonnée", page)
        self.assertIn("<option value=\"locked\">Bloqués</option>", page)
        self.assertIn("<title>Comptes · Administration · ", page)
        for old in ("Verrouillé", "habilitation", "Rôle et périmètre", "Comptes des agents</h"):
            self.assertNotIn(old, page)

    def test_la_recherche_est_conservee(self):
        response = self.client.get(url("users"), {"q": "gérer"})
        self.assertEqual([row["account"] for row in response.context["rows"]], [self.agent])
        self.assertContains(response, 'value="gérer"')

    def test_renvoyer_l_invitation_depuis_la_liste_demande_le_code_si_besoin(self):
        invited = StaffUser.objects.create_user(email="lea@example.fr", full_name="Léa Girard", role=Role.READER)
        self.admin.totp_secret = totp.generate_secret()
        self.admin.totp_confirmed_at = timeutils.now()
        self.admin.save(update_fields=["totp_secret", "totp_confirmed_at"])
        session = self.client.session
        session["staff_login_at"] = int((timeutils.now() - dt.timedelta(minutes=10)).timestamp())
        session.save()
        response = self.client.post(url("user_invite", pk=invited.pk), {"next": url("users")})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'name="{recent_proof.CODE_FIELD}"')
        self.assertContains(response, f'name="next" value="{url("users")}"')
        self.assertContains(response, "Confirmer et renvoyer l&#x27;invitation")
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_invitation_resent").exists())


class AccountSheetTests(AdminTestCase):
    def test_sections_dans_l_ordre(self):
        page = text(self.client.get(url("user_edit", pk=self.agent.pk)))
        order = [
            '<h2 id="state-title">État du compte</h2>',
            f'<h2 id="actions-title">Que faire pour ce compte{NBSP}?</h2>',
            '<h2 id="rights-title">Identité et droits</h2>',
            '<h2 id="delete-title">Supprimer ce compte</h2>',
        ]
        positions = [page.index(heading) for heading in order]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(page.count("<h1>"), 1)
        self.assertNotIn("Une confirmation vous sera demandée", page)
        self.assertNotIn("Actions sur ce compte", page)

    def test_que_faire_avec_la_situation_au_dessus_de_l_action(self):
        page = text(self.client.get(url("user_edit", pk=self.agent.pk)))
        actions = page[page.index('id="actions-title"') : page.index('id="rights-title"')]
        phone = block(actions, "<strong>Téléphone perdu ou changé</strong>")
        self.assertIn(
            f'href="{url("user_reset_mfa", pk=self.agent.pk)}">Réinitialiser la double authentification…</a>', phone
        )
        password = block(actions, "<strong>Réinitialiser le mot de passe</strong>")
        self.assertIn('type="submit">Réinitialiser le mot de passe</button>', password)  # titre et bouton identiques
        self.assertIn("Mot de passe oublié", password)
        deactivate = block(actions, "<strong>Désactiver le compte</strong>")
        self.assertIn(f'href="{url("user_deactivate", pk=self.agent.pk)}">Désactiver le compte…</a>', deactivate)

    def test_droits_avec_les_noms_retenus(self):
        page = text(self.client.get(url("user_edit", pk=self.agent.pk)))
        for label in (
            "Tous les agendas",
            "Ces agendas seulement",
            "Agendas choisis",
            "Droit de voir les coordonnées des familles",
            "Aucune coordonnée",
            "Coordonnées de ses rendez-vous",
            "Toutes les coordonnées",
        ):
            self.assertIn(label, page)
        for old in ("habilitation", "Professeurs concernés", "Agendas accessibles", "de son périmètre", "qu'il gère<"):
            self.assertNotIn(old, page)

    def test_tous_les_agendas_garde_le_sens_de_l_ancienne_case(self):
        # « on » (comme l'ancienne case cochée) = « Tous les agendas » ; valeur vide ou absente = « Ces agendas
        # seulement ».
        data = {"email": self.agent.email, "full_name": "Agent", "role": Role.READER, "contacts_scope": "none"}
        self.client.post(url("user_edit", pk=self.agent.pk), {**data, "all_teachers": ""})
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.all_teachers)  # refusé (aucun agenda choisi) : rien n'a changé
        self.client.post(url("user_edit", pk=self.agent.pk), {**data, "all_teachers": "", "perimeter": [self.teacher.pk]})
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.all_teachers)
        self.assertEqual(list(self.agent.perimeter.all()), [self.teacher])
        self.client.post(url("user_edit", pk=self.agent.pk), {**data, "all_teachers": "on"})
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.all_teachers)
        page = text(self.client.get(url("user_edit", pk=self.agent.pk)))
        self.assertRegex(page, r'<input type="radio" name="all_teachers" value="on"[^>]*checked')

    def test_invitation_en_attente(self):
        invited = StaffUser.objects.create_user(email="lea@example.fr", full_name="Léa Girard", role=Role.READER)
        page = text(self.client.get(url("user_edit", pk=invited.pk)))
        self.assertIn('<span class="status-badge queued">Invitation en attente</span>', page)
        self.assertIn('type="submit">Renvoyer l\'invitation</button>', page)
        self.assertIn('type="submit">Annuler l\'invitation</button>', page)
        self.assertNotIn("Réinitialiser le mot de passe", page)

    def test_compte_bloque(self):
        until = timeutils.now() + dt.timedelta(minutes=20)
        locked = make_user(Role.READER, locked_until=until, failed_logins=5)
        page = text(self.client.get(url("user_edit", pk=locked.pk)))
        shown = timeutils.format_time(until)
        self.assertIn(f'<span class="status-badge failed">Bloqué jusqu\'à {shown}</span>', page)
        self.assertIn(f"<strong>Compte bloqué jusqu'à {shown}</strong>", page)
        self.assertIn('type="submit">Débloquer</button>', page)

    def test_confirmation_de_desactivation(self):
        response = self.client.get(url("user_deactivate", pk=self.agent.pk))
        self.assertContains(response, '<button class="button danger" type="submit">Désactiver le compte</button>')
        self.assertContains(response, "Garder le compte actif")
        self.assertContains(response, 'aria-current="page">Comptes')


class JournalNamesTests(AdminTestCase):
    def test_journal_lisible_avec_les_noms_retenus(self):
        self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "0"})
        data = {"email": self.agent.email, "full_name": self.agent.full_name, "role": Role.READER}
        self.client.post(url("user_edit", pk=self.agent.pk), {**data, "contacts_scope": "all", "all_teachers": "on"})
        journal = text(self.client.get(url("security")))
        self.assertIn("Professeur retiré de la réservation ou remis dans la réservation", journal)
        self.assertIn(f"Proposé aux familles{NBSP}: non", journal)
        self.assertIn("Coordonnées des familles", journal)
        self.assertIn("Aucune coordonnée → Toutes les coordonnées", journal)
        for old in ("Professeur activé ou désactivé", "Accès aux coordonnées", "de son périmètre"):
            self.assertNotIn(old, journal)


class StaffOutlookNamesTests(AdminTestCase):
    def test_aide_outlook_pas_a_pas(self):
        response = self.client.get(reverse("staff:outlook_help"))
        self.assertContains(response, "<title>Aide Outlook pas à pas", html=False)
        self.assertContains(response, "<h1>Aide Outlook pas à pas</h1>", html=False)
        self.assertNotContains(response, "Désactiver l&#x27;adresse")
        self.assertContains(response, "Couper le lien avec Outlook")
