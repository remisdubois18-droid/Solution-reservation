"""« Personnaliser mon agenda » : chaque agent règle l'affichage de SON agenda (staff/affichage.py).

Demande du propriétaire : l'agenda doit être personnalisable (couleur des cases, contenu…) ; chaque agent règle son
propre affichage, sans réglage commun. Vérifié ici :
- l'affichage d'origine ne change pas tant que l'agent n'a rien enregistré (aucune feuille de plus, mêmes adresses) ;
- la page de réglage (tous les rôles, POST + CSRF, valeurs revérifiées, journal, retour à l'origine) ;
- la feuille de style du compte (couleurs revérifiées, texte lisible, privée, propre à l'agent) ;
- l'agenda : couleurs, informations des cases (toujours lues par les lecteurs d'écran), statut jamais dit par la seule
  couleur, heures et jours de la grille (un jour masqué qui compte un rendez-vous reste affiché), présentation et
  annulations à l'ouverture, hauteur des heures, changement d'heure ;
- la suppression du compte emporte ses réglages.
"""

import datetime as dt
import itertools
import re
from pathlib import Path

from django.db import IntegrityError, connection, transaction
from django.test import Client, SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.html import escape

from accounts import services as account_services
from core import teacher_colors, timeutils
from core.models import AgendaDisplay, AvailabilityException, Booking, PersonalSlot, SecurityEvent, StaffUser
from core.tests.factories import make_user
from core.tests.test_feuilles_servies_sans_trace import internal_traces
from staff import affichage, agenda, display, forms
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far

Role = StaffUser.Role
NBSP = " "

# Réglages complets envoyés par la page (valeurs d'origine) ; chaque test change ce qu'il vérifie.
ORIGIN_POST = {
    "booking_colors": "teacher",
    "show_time": "on",
    "show_student": "on",
    "show_instrument": "on",
    "show_status": "on",
    "show_priority": "on",
    "show_teacher": "on",
    "show_personal_title": "on",
    "start_hour": "8",
    "end_hour": "19",
    "weekdays": ["0", "1", "2", "3", "4", "5", "6"],
    "default_view": "semaine",
    "scale": "normal",
    **{f"color_{kind}": color for kind, color in affichage.STATUS_DEFAULTS.items()},
    **{f"color_{kind}": color for kind, color in affichage.OTHER_SWATCHES.items()},
}


def settings_for(user, **values):
    """Réglages enregistrés pour un agent (valeurs d'origine, sauf celles données)."""
    return AgendaDisplay.objects.create(user=user, **values)


# ---------------------------------------------------------------------------
# Couleurs : texte lisible et bordure visible, quelle que soit la couleur choisie
# ---------------------------------------------------------------------------


class CouleursLisiblesTests(SimpleTestCase):
    def test_texte_lisible_et_bordure_visible_pour_toutes_les_couleurs(self):
        """Grille de 4 913 couleurs : texte à 4,5:1 sur le fond et sur la teinte du motif, bordure à 3:1 sur le blanc
        de la grille, sur la colonne du jour et sur le fond des pages (légende)."""
        for red, green, blue in itertools.product(range(0, 256, 16), repeat=3):
            color = f"#{red:02x}{green:02x}{blue:02x}"
            colors = teacher_colors.case_colors(color)
            with self.subTest(color=color):
                self.assertGreaterEqual(teacher_colors.contrast_ratio(colors["fill"], colors["ink"]), 4.5)
                self.assertGreaterEqual(teacher_colors.contrast_ratio(colors["fill_alt"], colors["ink"]), 4.5)
                self.assertGreaterEqual(teacher_colors.contrast_ratio(colors["edge"], "#ffffff"), 3.0)
                self.assertGreaterEqual(teacher_colors.contrast_ratio(colors["edge"], "#faf8fa"), 3.0)
                self.assertGreaterEqual(teacher_colors.contrast_ratio(colors["edge"], "#f7f6f2"), 3.0)

    def test_gris_moyen_texte_noir(self):
        # Ni le texte du site ni le blanc n'atteignent 4,5:1 sur #777777 : le noir pur, si.
        self.assertEqual(teacher_colors.readable_ink("#777777"), "#000000")
        self.assertEqual(teacher_colors.readable_ink("#1e3a8a"), "#ffffff")
        self.assertEqual(teacher_colors.readable_ink("#f9e4b7"), teacher_colors.SITE_INK)

    def test_valeur_invalide_jamais_ecrite(self):
        for bad in ("red", "#12345", "#1234567", "#12g456", "#123456;}body{x:y", "", None):
            with self.subTest(bad=bad):
                self.assertEqual(teacher_colors.case_colors(bad)["fill"], teacher_colors.DEFAULT_COLOR)
                self.assertEqual(affichage.valid_color(bad), "")

    def test_palette_proposee_lisible(self):
        for color in list(affichage.STATUS_DEFAULTS.values()) + list(affichage.OTHER_SWATCHES.values()):
            colors = teacher_colors.case_colors(color)
            self.assertGreaterEqual(teacher_colors.contrast_ratio(color, colors["ink"]), 7, color)


# ---------------------------------------------------------------------------
# Réglages : origine, valeurs relues, base
# ---------------------------------------------------------------------------


class ReglagesTests(TestCase):
    def setUp(self):
        self.agent = make_user(Role.MANAGER)

    def test_sans_reglage_l_affichage_d_origine(self):
        look = affichage.look_for(self.agent)
        self.assertFalse(look.saved)
        self.assertEqual(look.colors, {})
        self.assertEqual(look.stylesheet(), "")
        self.assertEqual(look.stylesheet_url, "")
        self.assertEqual((look.start_minute, look.end_minute), (agenda.DEFAULT_START_MINUTE, agenda.DEFAULT_END_MINUTE))
        self.assertEqual(look.weekdays, set(range(7)))
        self.assertEqual(look.pixels_per_minute, agenda.PIXELS_PER_MINUTE)
        self.assertEqual(look.scale_class, "")
        self.assertEqual(look.default_view, "semaine")
        self.assertFalse(look.show_cancelled)
        self.assertFalse(look.by_status)
        self.assertFalse(look.status_legend)
        for name in ("show_time", "show_student", "show_instrument", "show_status", "show_priority", "show_teacher",
                     "show_personal_title"):
            self.assertTrue(getattr(look, name), name)

    def test_une_couleur_par_statut_couleurs_proposees(self):
        settings_for(self.agent, booking_colors="status", color_absent="#aa0000")
        look = affichage.look_for(self.agent)
        self.assertTrue(look.saved)
        self.assertEqual(look.colors["confirmed"], affichage.STATUS_DEFAULTS["confirmed"])
        self.assertEqual(look.colors["absent"], "#aa0000")
        self.assertEqual(look.case_classes("absent"), "has-own-color ag-own-absent")
        self.assertEqual(look.case_classes("free"), "")
        sheet = look.stylesheet()
        self.assertIn(".ag-own-absent{--ag-fill:#aa0000;", sheet)
        self.assertIn("--ag-ink:#ffffff", sheet.split(".ag-own-absent")[1].split("}")[0])
        self.assertNotIn("ag-own-free", sheet)

    def test_couleurs_de_statut_ignorees_avec_la_couleur_des_professeurs(self):
        settings_for(self.agent, color_absent="#aa0000", color_free="#225522")
        look = affichage.look_for(self.agent)
        self.assertEqual(set(look.colors), {"free"})

    def test_valeurs_illisibles_reprennent_l_origine(self):
        # Ligne non enregistrée (la base refuserait ces valeurs) : la page ne casse jamais.
        broken = AgendaDisplay(
            user=self.agent, color_free="red;}", start_hour=30, end_hour=2, weekdays="x", scale="??", default_view="?"
        )
        look = affichage.AgendaLook(broken, saved=True)
        self.assertEqual(look.colors, {})
        self.assertEqual((look.start_minute, look.end_minute), (480, 1140))
        self.assertEqual(look.weekdays, set(range(7)))
        self.assertEqual(look.scale, "normal")
        self.assertEqual(look.default_view, "semaine")

    def test_la_base_refuse_les_valeurs_invalides(self):
        for values in (
            {"color_free": "red"},
            {"color_confirmed": "#ABCDEF"},  # majuscules : le formulaire écrit toujours en minuscules
            {"start_hour": 10, "end_hour": 10},
            {"start_hour": 24, "end_hour": 24},
            {"end_hour": 25},
            {"weekdays": ""},
            {"weekdays": "00"},
            {"weekdays": "61"},
            {"weekdays": "7"},
        ):
            with self.subTest(values=values), self.assertRaises(IntegrityError), transaction.atomic():
                AgendaDisplay.objects.create(user=self.agent, **values)

    def test_un_seul_reglage_par_agent(self):
        settings_for(self.agent)
        with self.assertRaises(IntegrityError), transaction.atomic():
            settings_for(self.agent)


# ---------------------------------------------------------------------------
# Page « Personnaliser mon agenda »
# ---------------------------------------------------------------------------


class PageTests(StaffTestCase):
    def page_url(self, **query):
        return self.url("staff:agenda_display", **query)

    def post(self, user=None, **changes):
        data = dict(ORIGIN_POST)
        data.update(changes)
        for key in [key for key, value in data.items() if value is None]:
            del data[key]
        if user is not None:
            self.login(user)
        return self.client.post(self.page_url(), data)

    def test_ouverte_a_tous_les_roles(self):
        for user in (self.admin, self.manager, self.manager_alice, self.reader, self.prof_alice, self.prof_bruno):
            self.login(user)
            response = self.client.get(self.page_url())
            with self.subTest(role=user.role):
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "<h1>Personnaliser mon agenda</h1>", html=True)
                self.assertContains(response, 'name="booking_colors"')
                self.assertContains(response, 'type="color"')
                self.assertContains(response, "Votre agenda a son affichage d'origine")

    def test_agent_non_connecte_renvoye_a_la_connexion(self):
        for name in ("staff:agenda_display", "staff:agenda_display_css"):
            response = Client().get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn("/gestion/connexion", response["Location"])
        response = Client().post(reverse("staff:agenda_display_reset"))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AgendaDisplay.objects.exists())

    def test_lien_depuis_le_menu_mon_compte_et_depuis_l_agenda(self):
        self.login(self.reader)
        page = self.html(self.client.get(self.url("staff:bookings")))
        self.assertIn(f'href="{reverse("staff:agenda_display")}"', page)
        agenda_page = self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof=""))
        self.assertContains(agenda_page, "Personnaliser mon agenda")
        self.assertIn(
            reverse("staff:agenda_display") + "?next=%2Fgestion%2Fagenda%3Fsemaine%3D2035-03-05%26prof%3D",
            self.html(agenda_page),
        )

    def test_valeurs_proposees_a_l_ouverture(self):
        self.login(self.manager)
        page = self.html(self.client.get(self.page_url()))
        self.assertRegex(page, r'<input type="radio" name="booking_colors" value="teacher"[^>]*checked')
        self.assertIn(f'value="{affichage.STATUS_DEFAULTS["pending"]}"', page)
        self.assertIn(f'value="{affichage.OTHER_SWATCHES["free"]}"', page)
        self.assertNotRegex(page, r'name="own_free"[^>]*checked')
        self.assertRegex(page, r'<option value="8" selected>08:00</option>')
        self.assertRegex(page, r'<option value="24">minuit</option>')

    def test_enregistrer_pour_soi_seulement(self):
        response = self.post(
            self.prof_alice,
            booking_colors="status",
            color_absent="#AA0000",
            own_free="on",
            color_free="#225522",
            show_student=None,
            start_hour="7",
            end_hour="21",
            weekdays=["0", "1", "2", "3", "4", "5"],
            default_view="liste",
            scale="large",
            show_cancelled="on",
        )
        # Page ouverte sans adresse de retour (menu « Mon compte ») : retour à l'agenda, où l'agent voit le résultat.
        self.assertRedirects(response, reverse("staff:agenda"), fetch_redirect_response=False)
        saved = AgendaDisplay.objects.get(user=self.prof_alice)
        self.assertEqual(saved.booking_colors, "status")
        self.assertEqual(saved.color_absent, "#aa0000")  # écrite en minuscules
        self.assertEqual(saved.color_confirmed, "")  # couleur proposée : gardée vide
        self.assertEqual(saved.color_free, "#225522")
        self.assertEqual(saved.color_closure, "")  # « Utiliser ma couleur » non cochée
        self.assertFalse(saved.show_student)
        self.assertTrue(saved.show_instrument)
        self.assertEqual((saved.start_hour, saved.end_hour), (7, 21))
        self.assertEqual(saved.weekdays, "012345")
        self.assertEqual((saved.default_view, saved.scale, saved.show_cancelled), ("liste", "large", True))
        self.assertEqual(AgendaDisplay.objects.count(), 1)
        self.assertIn("Votre affichage de l'agenda est enregistré.", self.messages_of(response))
        event = SecurityEvent.objects.get(kind="staff_agenda_display_saved")
        self.assertEqual(event.user, self.prof_alice)
        # Page rouverte : les choix enregistrés, et le bouton de retour à l'origine.
        page = self.html(self.client.get(self.page_url()))
        self.assertRegex(page, r'name="own_free"[^>]*checked')
        self.assertIn('value="#225522"', page)
        self.assertIn("Revenir à l'affichage d'origine", page)

    def test_modifier_garde_une_seule_ligne(self):
        self.post(self.manager, scale="large")
        self.post(self.manager, scale="xlarge")
        self.assertEqual(AgendaDisplay.objects.get(user=self.manager).scale, "xlarge")
        self.assertEqual(AgendaDisplay.objects.count(), 1)

    def test_retour_a_l_agenda_d_ou_l_agent_venait(self):
        agenda_url = f"{reverse('staff:agenda')}?semaine=2035-03-05&prof={self.alice.pk}"
        response = self.post(self.manager, next=agenda_url)
        self.assertRedirects(response, agenda_url, fetch_redirect_response=False)
        page = self.html(self.client.get(self.page_url(next=agenda_url)))
        self.assertIn(f'name="next" value="{agenda_url.replace("&", "&amp;")}"', page)

    def test_adresse_de_retour_exterieure_ignoree(self):
        for bad in ("https://exemple.invalid/", "//exemple.invalid/gestion/", "/rendez-vous/abc", "javascript:x"):
            response = self.post(self.manager, next=bad)
            with self.subTest(next=bad):
                self.assertRedirects(response, reverse("staff:agenda"), fetch_redirect_response=False)

    def test_enregistrer_depuis_le_menu_ramene_a_l_agenda(self):
        """Ouverte depuis le menu « Mon compte » (sans adresse de retour), « Enregistrer » ramène à l'agenda, comme le
        dit le guide : l'agent n'y reste pas sur un formulaire dont le seul bouton dit « Revenir sans enregistrer »."""
        for user in (self.prof_bruno, self.reader, self.manager, self.admin):
            response = self.post(user, default_view="liste", show_cancelled="on")
            with self.subTest(role=user.role):
                self.assertRedirects(response, reverse("staff:agenda"), fetch_redirect_response=False)
                agenda_page = self.client.get(response["Location"])
                self.assertEqual(agenda_page.status_code, 200)
                self.assertEqual(agenda_page.context["mode"], "liste")  # déjà affiché à sa façon
                self.assertTrue(agenda_page.context["show_cancelled"])
                self.assertIn("Votre affichage de l'agenda est enregistré.", self.messages_of(agenda_page))

    def test_couleur_invalide_refusee_rien_n_est_enregistre(self):
        for field, value in (
            ("color_absent", "rouge"),
            ("color_absent", "#12345"),
            ("color_free", "#zzzzzz"),
            ("color_free", "#123456;}"),
        ):
            response = self.post(self.manager, **{field: value, "own_free": "on"})
            with self.subTest(field=field, value=value):
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="error-summary"')
                self.assertContains(response, "Choisissez une couleur dans la palette")
                self.assertFalse(AgendaDisplay.objects.exists())

    def test_couleur_trop_longue_une_seule_erreur(self):
        """Valeur refusée par sa longueur, « Utiliser ma couleur » cochée : une seule erreur sur le champ (pas de
        seconde erreur « Choisissez votre couleur… », fausse puisqu'une valeur a été saisie)."""
        for kind in affichage.AGENDA_OTHER_KINDS:
            response = self.post(self.manager, **{f"own_{kind}": "on", f"color_{kind}": "#000000}body{display:none"})
            with self.subTest(kind=kind):
                self.assertEqual(response.status_code, 200)
                errors = response.context["form"].errors
                self.assertEqual(list(errors), [f"color_{kind}"])
                self.assertEqual(errors[f"color_{kind}"], [forms.COLOR_ERROR])
                self.assertEqual(len(response.context["error_list"]), 1)
                self.assertNotContains(response, "Choisissez votre couleur, ou décochez")
                self.assertFalse(AgendaDisplay.objects.exists())
        # Couleur de statut trop longue : de même.
        response = self.post(self.manager, color_absent="#000000}body{display:none")
        self.assertEqual(response.context["form"].errors, {"color_absent": [forms.COLOR_ERROR]})

    def test_ma_couleur_cochee_sans_couleur(self):
        response = self.post(self.manager, own_closure="on", color_closure="")
        self.assertContains(response, "Choisissez votre couleur, ou décochez")
        self.assertFalse(AgendaDisplay.objects.exists())

    def test_heures_dans_le_bon_ordre(self):
        for start, end in (("10", "10"), ("18", "9"), ("23", "1")):
            response = self.post(self.manager, start_hour=start, end_hour=end)
            with self.subTest(start=start, end=end):
                self.assertContains(response, "L&#x27;heure de fin de la grille doit être après son heure de début.")
        for start, end in (("24", "24"), ("-1", "5"), ("8", "25"), ("huit", "19")):
            response = self.post(self.manager, start_hour=start, end_hour=end)
            with self.subTest(start=start, end=end):
                self.assertContains(response, "Choisissez une heure dans la liste.")
        self.assertFalse(AgendaDisplay.objects.exists())
        self.post(self.manager, start_hour="0", end_hour="24")
        self.assertEqual(AgendaDisplay.objects.get().end_hour, 24)

    def test_au_moins_un_jour(self):
        response = self.post(self.manager, weekdays=[])
        self.assertContains(response, "Cochez au moins un jour.")
        response = self.post(self.manager, weekdays=["7"])
        self.assertContains(response, "Choisissez des jours de la liste.")
        self.assertFalse(AgendaDisplay.objects.exists())
        self.post(self.manager, weekdays=["5", "2", "2"])
        self.assertEqual(AgendaDisplay.objects.get().weekdays, "25")

    def test_choix_inconnus_refuses(self):
        for field in ("booking_colors", "default_view", "scale"):
            response = self.post(self.manager, **{field: "autre"})
            with self.subTest(field=field):
                self.assertContains(response, "Choix inconnu.")
        self.assertFalse(AgendaDisplay.objects.exists())

    def test_jeton_csrf_exige(self):
        client = Client(enforce_csrf_checks=True)
        self.login(self.manager, client)
        response = client.post(self.page_url(), ORIGIN_POST)
        self.assertEqual(response.status_code, 403)
        response = client.post(reverse("staff:agenda_display_reset"))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AgendaDisplay.objects.exists())

    def test_revenir_a_l_affichage_d_origine(self):
        settings_for(self.manager, booking_colors="status")
        settings_for(self.reader, scale="large")
        self.login(self.manager)
        response = self.client.post(reverse("staff:agenda_display_reset"))
        self.assertRedirects(response, self.page_url(), fetch_redirect_response=False)
        self.assertFalse(AgendaDisplay.objects.filter(user=self.manager).exists())
        self.assertTrue(AgendaDisplay.objects.filter(user=self.reader).exists())  # celui d'un collègue reste
        self.assertIn("Votre agenda a retrouvé son affichage d'origine.", self.messages_of(response))
        self.assertTrue(SecurityEvent.objects.filter(kind="staff_agenda_display_reset", user=self.manager).exists())
        # Déjà à l'origine : rien à faire, et rien au journal.
        response = self.client.post(reverse("staff:agenda_display_reset"), {"next": "/gestion/agenda"})
        self.assertRedirects(response, "/gestion/agenda", fetch_redirect_response=False)
        self.assertIn("Votre agenda a déjà son affichage d'origine.", self.messages_of(response))
        self.assertEqual(SecurityEvent.objects.filter(kind="staff_agenda_display_reset").count(), 1)

    def test_retour_a_l_origine_demande_une_confirmation(self):
        """Un seul clic effaçait tout, sans retour possible : la page dit ce qui sera effacé et demande de confirmer
        (sans script). Seul le POST de cette page efface."""
        settings_for(self.manager, booking_colors="status", color_free="#225522")
        self.login(self.manager)
        agenda_url = f"{reverse('staff:agenda')}?semaine=2035-03-05&prof="
        # La page de réglage mène à la confirmation par un lien (GET) : plus de formulaire qui efface d'un clic.
        page = self.html(self.client.get(self.page_url(next=agenda_url)))
        reset = reverse("staff:agenda_display_reset")
        self.assertNotIn(f'action="{reset}"', page)
        self.assertIn(f'href="{reset}?next=%2Fgestion%2Fagenda%3Fsemaine%3D2035-03-05%26prof%3D"', page)
        self.assertIn("seront effacés", page)
        # Confirmation : rien n'est effacé ; elle dit ce qui le sera, et propose de garder ses choix.
        for method in ("head", "get"):
            response = getattr(self.client, method)(f"{reset}?next={agenda_url.replace('&', '%26')}")
            with self.subTest(method=method):
                self.assertEqual(response.status_code, 200)
        self.assertTrue(AgendaDisplay.objects.filter(user=self.manager).exists())
        page = self.html(response)
        self.assertIn("<h1>Revenir à l'affichage d'origine&nbsp;?</h1>", page)
        self.assertIn("Vos couleurs et vos choix seront effacés", page)
        self.assertIn(f'<form class="panel panel-padded" method="post" action="{reset}">', page)
        self.assertIn('name="csrfmiddlewaretoken"', page)
        self.assertIn(f'name="next" value="{agenda_url.replace("&", "&amp;")}"', page)
        self.assertIn("Oui, revenir à l'origine", page)
        self.assertRegex(
            page,
            r'<a class="button secondary" href="/gestion/agenda/personnaliser/\?next=[^"]+">Garder mes choix</a>',
        )
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_agenda_display_reset").exists())
        # Le POST de la confirmation efface et ramène à l'agenda.
        response = self.client.post(reset, {"next": agenda_url})
        self.assertRedirects(response, agenda_url, fetch_redirect_response=False)
        self.assertFalse(AgendaDisplay.objects.filter(user=self.manager).exists())
        # Déjà à l'origine : rien à confirmer.
        page = self.html(self.client.get(reset))
        self.assertIn("Votre agenda a déjà son affichage d'origine", page)
        self.assertNotIn("Oui, revenir à l'origine", page)
        self.assertNotIn('method="post"', page.split("<main", 1)[1].split("</main>", 1)[0])

    def test_confirmation_du_retour_a_l_origine_pour_chaque_role(self):
        for user in (self.admin, self.manager, self.manager_alice, self.reader, self.prof_alice, self.prof_bruno):
            settings_for(user, scale="large")
            self.login(user)
            response = self.client.get(reverse("staff:agenda_display_reset"))
            with self.subTest(role=user.role):
                self.assertContains(response, "Oui, revenir à l'origine")
                self.assertTrue(AgendaDisplay.objects.filter(user=user).exists())

    def test_trop_d_actions(self):
        from unittest import mock

        self.login(self.manager)
        with mock.patch("core.security.allow", return_value=False):
            response = self.client.post(self.page_url(), ORIGIN_POST)
            self.assertEqual(response.status_code, 429)
            response = self.client.post(reverse("staff:agenda_display_reset"))
            self.assertEqual(response.status_code, 429)
        self.assertFalse(AgendaDisplay.objects.exists())

    def test_textes_sans_trace_interne(self):
        self.login(self.manager)
        page = self.html(self.client.get(self.page_url()))
        text = re.sub(r"<[^>]+>", " ", page)
        for forbidden in ("EF-", "ENF-", "AgendaDisplay", "staff/", ".py", "§", "booking_colors"):
            self.assertNotIn(forbidden, text)


# ---------------------------------------------------------------------------
# Feuille de style du compte
# ---------------------------------------------------------------------------


class FeuilleDuCompteTests(StaffTestCase):
    css_url = "/gestion/agenda/mes-couleurs.css"

    def test_couleurs_de_l_agent_seulement(self):
        settings_for(self.manager, color_free="#225522", color_personal="#ffff00")
        settings_for(self.reader, color_closure="#777777")
        self.login(self.manager)
        response = self.client.get(self.css_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/css; charset=utf-8")
        text = response.content.decode()
        self.assertIn(".ag-own-free{--ag-fill:#225522;", text)
        self.assertIn(".ag-own-personal{--ag-fill:#ffff00;", text)
        self.assertNotIn("ag-own-closure", text)
        self.assertNotIn("#777777", text)
        self.assertEqual(internal_traces("mes-couleurs.css", text), [])
        self.assertNotIn("/*", text)
        # Rien d'autre que des variables de couleur revérifiées.
        for line in text.strip().splitlines():
            self.assertRegex(
                line,
                r"^\.ag-own-[a-z]+\{--ag-fill:#[0-9a-f]{6};--ag-fill-alt:#[0-9a-f]{6};--ag-ink:#[0-9a-f]{6};"
                r"--ag-edge:#[0-9a-f]{6}\}$",
            )

    def test_jamais_gardee_en_cache(self):
        settings_for(self.manager, color_free="#225522")
        self.login(self.manager)
        version = affichage.look_for(self.manager).version()
        response = self.client.get(self.css_url, {"v": version})
        # Comme toute réponse de l'espace agents : la même adresse sert un contenu propre à chaque agent.
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["Vary"], "Cookie")
        self.assertEqual(self.client.head(self.css_url).status_code, 200)
        self.assertEqual(self.client.post(self.css_url).status_code, 405)

    def test_la_version_change_avec_une_couleur(self):
        row = settings_for(self.manager, color_free="#225522")
        first = affichage.look_for(self.manager).version()
        row.color_free = "#225523"
        row.save()
        self.assertNotEqual(first, affichage.look_for(self.manager).version())

    def test_sans_couleur_feuille_vide(self):
        self.login(self.reader)
        response = self.client.get(self.css_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")


# ---------------------------------------------------------------------------
# L'agenda avec les réglages de l'agent
# ---------------------------------------------------------------------------


class AgendaAffichageTests(StaffTestCase):
    def agenda(self, user, **query):
        self.login(user)
        params = {"semaine": FAR_MONDAY.isoformat()}
        params.update(query)
        return self.client.get(self.url("staff:agenda", **params))

    def test_affichage_d_origine_inchange_sans_reglage(self):
        self.booking(self.alice, far(1, 14), student_first_name="Inès", student_last_name="Roux", instrument="Alto")
        response = self.agenda(self.admin, prof="")
        page = self.html(response)
        self.assertNotIn("mes-couleurs.css", page)
        self.assertNotIn("has-own-color", page)
        self.assertNotIn("event-status-icon", page)
        self.assertNotIn("agenda-scale-", page)
        self.assertIn(f"teacher-color-{self.alice.pk}", page)
        self.assertIn("<strong>Inès Roux</strong>", page)
        self.assertIn("<span>Alto</span>", page)
        self.assertIn('<span class="event-status">À venir</span>', page)
        self.assertIn('class="event-teacher">Alice Martin</span>', page)
        self.assertIn("Légende des professeurs", page)
        self.assertEqual(response.context["grid"].start_minute, 8 * 60)
        self.assertEqual(len(response.context["grid"].days), 7)
        self.assertEqual(response.context["mode"], "semaine")
        self.assertFalse(response.context["show_cancelled"])
        self.assertEqual(response.context["next_url"], "/gestion/agenda?semaine=2035-03-12&prof=")
        self.assertNotIn('name="annules" value="0"', page)

    def test_les_reglages_d_un_collegue_ne_s_appliquent_pas(self):
        settings_for(self.manager, booking_colors="status", show_student=False, start_hour=6)
        self.booking(self.alice, far(1, 14))
        page = self.html(self.agenda(self.admin, prof=""))
        self.assertNotIn("has-own-color", page)
        self.assertNotIn("mes-couleurs.css", page)
        self.assertIn("<strong>Léa Martin</strong>", page)

    def test_une_couleur_par_statut(self):
        self.booking(self.alice, far(1, 14))
        self.booking(self.bruno, far(1, 15), status=Booking.Status.CANCELLED)
        self.booking(self.alice, far(2, 10), status=Booking.Status.PENDING)
        settings_for(self.admin, booking_colors="status", show_cancelled=True)
        response = self.agenda(self.admin, prof="")
        page = self.html(response)
        version = affichage.look_for(self.admin).version()
        self.assertIn(f'<link rel="stylesheet" href="/gestion/agenda/mes-couleurs.css?v={version}">', page)
        self.assertIn("has-own-color ag-own-confirmed", page)
        self.assertIn("has-own-color ag-own-cancelled", page)
        self.assertIn("has-own-color ag-own-pending", page)
        # La forme reste : annulé barré en tirets (is-cancelled), statut écrit dans la case.
        self.assertRegex(page, r'class="agenda-event [^"]*is-cancelled[^"]*has-own-color ag-own-cancelled')
        self.assertIn('<span class="event-status">Annulé</span>', page)
        # Légende : les statuts présents, avec leur couleur ; plus de légende des couleurs des professeurs.
        self.assertNotIn("Légende des professeurs", page)
        self.assertEqual([key for key, *_ in response.context["legend_statuses"]], ["confirmed", "pending", "cancelled"])
        self.assertIn('<span class="legend-kind legend-status has-own-color ag-own-pending">En attente de confirmation'
                      "</span>", page)

    def test_couleur_des_autres_cases(self):
        settings_for(self.prof_alice, color_free="#225522", color_personal="#ffff00", color_closure="#777777")
        # Semaine prochaine : ses créneaux libres sont proposés aux familles (la semaine lointaine est au-delà de la
        # date jusqu'à laquelle les réservations sont ouvertes).
        monday = timeutils.monday_of(timeutils.local_today()) + dt.timedelta(days=7)
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 9, monday=monday), ends_at=far(1, 10, monday=monday), title="Réunion",
            created_by=self.prof_alice,
        )
        page = self.html(self.agenda(self.prof_alice, prof=str(self.alice.pk), semaine=monday.isoformat()))
        self.assertRegex(page, r'class="agenda-event agenda-free-slot [^"]*has-own-color ag-own-free"')
        self.assertRegex(page, r'class="agenda-event agenda-personal [^"]*has-own-color ag-own-personal"')
        self.assertRegex(page, r'class="agenda-list-event agenda-personal[^"]*has-own-color ag-own-personal"')
        self.assertIn('legend-free has-own-color ag-own-free">Libre</span>', page)
        # Rendez-vous : couleur du professeur, comme à l'origine.
        self.assertNotIn("ag-own-confirmed", page)

    def test_informations_masquees_toujours_lues_et_dans_l_info_bulle(self):
        self.booking(
            self.alice, far(1, 14), student_first_name="Inès", student_last_name="Roux", instrument="Alto",
            priority_reason="élèves qui préparent un examen", priority_answer="yes",
        )
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 9), ends_at=far(1, 10), title="Réunion parents", created_by=self.admin
        )
        settings_for(
            self.admin, show_time=False, show_student=False, show_instrument=False, show_priority=False,
            show_teacher=False, show_personal_title=False,
        )
        response = self.agenda(self.admin, prof="")
        page = self.html(response)
        self.assertNotIn("<strong>Inès Roux</strong>", page)
        self.assertNotIn("<span>Alto</span>", page)
        self.assertNotIn('<span class="event-priority">', page)
        self.assertNotIn('class="event-teacher"', page)
        # Vue Liste : masqués à l'écran, mais imprimés (la feuille d'émargement reste complète).
        self.assertIn('<strong class="print-only">Inès Roux</strong>', page)
        self.assertIn('<span class="print-only">Alto</span>', page)
        self.assertIn('<span class="event-priority print-only">', page)
        self.assertIn('<span class="print-only">Alice Martin · </span>', page)
        self.assertNotIn("<strong>Réunion parents</strong>", page)
        self.assertNotIn('<span class="event-time">', page)
        # Le nom lu et l'info-bulle gardent tout ; le statut reste écrit.
        self.assertIn("14:00 – 14:30 · Inès Roux · Alto · Alice Martin · À venir · créneau prioritaire", page)
        self.assertIn(f'title="09:00 – 10:00 · créneau personnel «{NBSP}Réunion parents{NBSP}»', page)
        self.assertIn('<span class="event-status">À venir</span>', page)
        # Vue Liste : l'heure reste écrite.
        self.assertIn('<span class="agenda-list-time">14:00<small>14:30</small></span>', page)

    def test_statut_masque_remplace_par_une_icone_et_une_legende(self):
        self.booking(self.alice, far(1, 14))
        self.booking(self.alice, far(1, 16), status=Booking.Status.ABSENT)
        settings_for(self.admin, show_status=False)
        response = self.agenda(self.admin, prof="")
        page = self.html(response)
        self.assertNotIn('<span class="event-status">À venir</span>', page)
        self.assertEqual(page.count('<span class="event-status-icon">'), 2)
        self.assertIn('status-badge status-icon-only screen-only absent', page)
        self.assertIn('<span class="status-badge print-only absent">Absent</span>', page)  # imprimé en toutes lettres
        # Légende : icône et nom de chaque statut présent (sans couleur propre : couleur des professeurs).
        self.assertEqual([label for _k, label, _i in response.context["legend_statuses"]], ["À venir", "Absent"])
        self.assertRegex(page, r'<span class="legend-kind legend-status">\s*<svg[^>]*>.*?</svg>\s*Absent</span>')
        # Le nom lu dit toujours le statut.
        self.assertIn("· Absent", page)

    def test_heures_de_la_grille(self):
        settings_for(self.admin, start_hour=10, end_hour=21)
        response = self.agenda(self.admin, prof="")
        grid = response.context["grid"]
        self.assertEqual((grid.start_minute, grid.end_minute), (600, 1260))
        self.assertEqual(grid.hour_marks[0][0], "10:00")
        # Un rendez-vous en dehors élargit la grille : il n'est jamais caché.
        self.booking(self.alice, far(1, 7, 30))
        grid = self.agenda(self.admin, prof="").context["grid"]
        self.assertEqual((grid.start_minute, grid.end_minute), (420, 1260))

    def test_grille_jusqu_a_minuit(self):
        settings_for(self.admin, start_hour=0, end_hour=24)
        response = self.agenda(self.admin, prof="")
        grid = response.context["grid"]
        self.assertEqual((grid.start_minute, grid.end_minute), (0, 1440))
        self.assertEqual(grid.body_classes, "ag-dh24")
        self.assertTrue(response.context["grid_actions_url"])
        self.assertContains(response, 'data-start-minute="0"')

    def test_jours_affiches_et_jour_masque_qui_compte_un_rendez_vous(self):
        settings_for(self.admin, weekdays="01234")  # du lundi au vendredi
        response = self.agenda(self.admin, prof="")
        grid = response.context["grid"]
        self.assertEqual([day.name for day in grid.days], ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi"])
        self.assertIn("ag-cols5", grid.scroll_classes)
        self.assertContains(response, "Jours non affichés, selon vos réglages")
        self.assertContains(response, "samedi, dimanche")
        # Un rendez-vous le samedi : le samedi reste affiché, et la page le dit.
        self.booking(self.alice, far(5, 10))
        response = self.agenda(self.admin, prof="")
        grid = response.context["grid"]
        self.assertEqual(grid.days[-1].name, "Samedi")
        self.assertIn("ag-cols6", grid.scroll_classes)
        self.assertEqual(grid.event_count, 1)
        self.assertContains(response, "Jour affiché bien que vous l'ayez masqué")
        self.assertContains(response, "Jour non affiché, selon vos réglages")
        # Vue Liste : les mêmes jours.
        self.assertEqual(len(re.findall(r'<section class="agenda-list-day"', self.html(response))), 6)

    def test_jour_masque_qui_ne_compte_qu_un_creneau_personnel(self):
        settings_for(self.admin, weekdays="0123")
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(6, 10), ends_at=far(6, 11), title="Concert", created_by=self.admin
        )
        grid = self.agenda(self.admin, prof="").context["grid"]
        self.assertEqual([day.name for day in grid.days][-1], "Dimanche")
        self.assertEqual([day.name for day in grid.forced_days], ["Dimanche"])

    def test_creneaux_libres_ne_forcent_pas_un_jour_masque(self):
        # Alice reçoit le mardi et le mercredi (créneaux libres) : masquer le mardi le retire de la grille.
        settings_for(self.prof_alice, weekdays="02")
        grid = self.agenda(self.prof_alice, prof=str(self.alice.pk)).context["grid"]
        self.assertNotIn("Mardi", [day.name for day in grid.days])
        self.assertIn("Mardi", [day.name for day in grid.hidden_days])

    def test_presentation_liste_a_l_ouverture(self):
        settings_for(self.admin, default_view="liste")
        response = self.agenda(self.admin, prof="")
        self.assertEqual(response.context["mode"], "liste")
        self.assertContains(response, "agenda-as-list")
        # Les liens gardent la vue choisie ; « Semaine » l'écrit dans l'adresse.
        self.assertEqual(response.context["next_url"], "/gestion/agenda?semaine=2035-03-12&prof=")
        self.assertIn("vue=semaine", response.context["week_mode_url"])
        self.assertNotIn("vue=", response.context["list_mode_url"])
        response = self.agenda(self.admin, prof="", vue="semaine")
        self.assertEqual(response.context["mode"], "semaine")
        self.assertIn("vue=semaine", response.context["next_url"])
        self.assertContains(response, '<input type="hidden" name="vue" value="semaine">')

    def test_annulations_affichees_a_l_ouverture(self):
        self.booking(self.alice, far(1, 14), status=Booking.Status.CANCELLED)
        settings_for(self.admin, show_cancelled=True)
        response = self.agenda(self.admin, prof="")
        self.assertTrue(response.context["show_cancelled"])
        self.assertEqual(response.context["grid"].event_count, 1)
        # Audit du 27 novembre 2026 : plus de case dans la barre, un lien « Masquer les annulations » (« annules=0 »,
        # puisque l'agent les affiche d'habitude) ; le formulaire n'envoie rien tant que le choix est celui d'habitude.
        page = self.html(response)
        self.assertNotIn('type="checkbox" id="id_annules"', page)
        self.assertNotIn('name="annules"', page)
        self.assertIn("annules=0", response.context["cancelled_toggle_url"])
        self.assertIn(f'href="{escape(response.context["cancelled_toggle_url"])}">', page)
        self.assertIn("Masquer les annulations</a>", page)
        response = self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof="", annules="0"))
        self.assertFalse(response.context["show_cancelled"])
        self.assertEqual(response.context["grid"].event_count, 0)
        self.assertIn("annules=0", response.context["next_url"])
        # Case cochée : « annules=0&annules=1 », la dernière valeur compte.
        response = self.client.get(self.url("staff:agenda") + "?semaine=2035-03-05&prof=&annules=0&annules=1")
        self.assertTrue(response.context["show_cancelled"])

    def test_hauteur_des_heures(self):
        self.booking(self.alice, far(1, 14))
        settings_for(self.admin, scale="xlarge")
        response = self.agenda(self.admin, prof="")
        self.assertContains(response, "agenda-scale-xlarge")
        self.assertContains(response, 'data-pixels-per-minute="4"')
        event = response.context["grid"].events[0]
        self.assertIn("top:1440px", event.style)  # 14 h = 6 heures sous 8 h, à 240 pixels l'heure
        self.assertFalse(event.compact)  # 30 minutes = 120 pixels

    def test_nombre_de_requetes_independant_des_reglages(self):
        def count(user):
            self.login(user)
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat())).status_code,
                                 200)
            return len(queries)

        count(self.manager)  # paramètres du site créés à la première requête
        without = count(self.manager)
        settings_for(self.manager, booking_colors="status", color_free="#225522", weekdays="0123", show_student=False)
        self.assertEqual(count(self.manager), without)


# ---------------------------------------------------------------------------
# Grille : jours, heures, hauteur, changement d'heure
# ---------------------------------------------------------------------------


class _Row:
    is_free_slot = False
    is_personal = False
    is_closure = False

    def __init__(self, starts_at, minutes=30, **flags):
        self.starts_at = starts_at
        self.ends_at = starts_at + dt.timedelta(minutes=minutes)
        self.teacher_color = "#2a6f97"
        for name, value in flags.items():
            setattr(self, name, value)


class GrilleTests(SimpleTestCase):
    def test_valeurs_par_defaut_inchangees(self):
        grid = agenda.build_week([_Row(far(1, 14))], FAR_MONDAY, FAR_MONDAY)
        self.assertEqual(len(grid.days), 7)
        self.assertNotIn("ag-cols", grid.scroll_classes)
        self.assertEqual((grid.forced_days, grid.hidden_days), ([], []))

    def test_colonnes_produites_pour_chaque_nombre_de_jours(self):
        sheet = (Path(agenda.__file__).parent / "static" / agenda.GRID_STYLESHEET).read_text(encoding="utf-8")
        for count in range(1, 7):
            grid = agenda.build_week([], FAR_MONDAY, FAR_MONDAY, weekdays=set(range(count)))
            self.assertIn(f"ag-cols{count}", grid.scroll_classes)
            self.assertIn(f".ag-cols{count}>.agenda-grid-head,.ag-cols{count}>.agenda-grid-body{{", sheet)
        for name, per_minute in agenda.SCALES.items():
            if name != "normal":
                self.assertIn(f".agenda-scale-{name}{{--ag-ppm:{agenda.rem(per_minute)}}}", sheet)

    def test_un_creneau_libre_ou_une_fermeture_ne_force_pas_le_jour(self):
        rows = [_Row(far(6, 10), is_free_slot=True), _Row(far(5, 10), is_closure=True)]
        grid = agenda.build_week(rows, FAR_MONDAY, FAR_MONDAY, weekdays={0, 1, 2, 3, 4})
        self.assertEqual(len(grid.days), 5)
        self.assertEqual([day.name for day in grid.hidden_days], ["Samedi", "Dimanche"])
        # Ils n'élargissent pas non plus la grille d'un jour non affiché.
        late = agenda.build_week(
            [_Row(far(6, 22), is_free_slot=True)], FAR_MONDAY, FAR_MONDAY, weekdays={0, 1, 2, 3, 4}
        )
        self.assertEqual(late.end_minute, agenda.DEFAULT_END_MINUTE)

    def test_nuit_du_passage_a_l_heure_d_hiver(self):
        """Dimanche 25 octobre 2026 : 02:30 existe deux fois. Un rendez-vous à 02:30 (heure d'hiver) ce dimanche-là fait
        afficher le dimanche masqué et ouvre la grille à 02:00 ; un rendez-vous à 00:30 heure de Paris (samedi 22:30 en
        temps universel) tombe bien le dimanche, jamais le samedi."""
        monday = dt.date(2026, 10, 19)
        sunday = dt.date(2026, 10, 25)
        repeated = timeutils.aware(sunday, dt.time(2, 30)).replace(fold=1)
        after_midnight = timeutils.aware(sunday, dt.time(0, 30))
        self.assertEqual(after_midnight.astimezone(dt.timezone.utc).date(), dt.date(2026, 10, 24))
        grid = agenda.build_week(
            [_Row(repeated), _Row(after_midnight)], monday, monday, weekdays={0, 1, 2, 3, 4}, start_minute=9 * 60
        )
        self.assertEqual([day.name for day in grid.forced_days], ["Dimanche"])
        self.assertEqual([day.name for day in grid.hidden_days], ["Samedi"])
        self.assertEqual(grid.start_minute, 0)
        self.assertEqual(grid.days[-1].count, 2)

    def test_nuit_du_passage_a_l_heure_d_ete(self):
        """Dimanche 29 mars 2026 : 02:00 – 03:00 n'existe pas. Grille ouverte de 01:00 à 05:00 choisie par l'agent : les
        rendez-vous de 01:30 et de 03:00 sont placés à l'heure affichée sur l'horloge."""
        monday = dt.date(2026, 3, 23)
        sunday = dt.date(2026, 3, 29)
        first = timeutils.aware(sunday, dt.time(1, 30))
        second = timeutils.aware(sunday, dt.time(3, 0))
        utc = dt.timezone.utc
        self.assertEqual((second.astimezone(utc) - first.astimezone(utc)).total_seconds(), 30 * 60)
        grid = agenda.build_week(
            [_Row(first), _Row(second)], monday, monday, start_minute=60, end_minute=5 * 60, weekdays={6},
            pixels_per_minute=agenda.SCALES["large"],
        )
        self.assertEqual([day.name for day in grid.days], ["Dimanche"])
        starts = sorted(event.start_minute for event in grid.days[0].events)
        self.assertEqual(starts, [90, 180])
        self.assertEqual(grid.end_minute, 300)


# ---------------------------------------------------------------------------
# Suppression du compte : ses réglages partent avec lui
# ---------------------------------------------------------------------------


class SuppressionDuCompteTests(TestCase):
    def test_les_reglages_partent_avec_le_compte(self):
        admin = make_user(Role.ADMIN)
        agent = make_user(Role.MANAGER, is_active=False)
        settings_for(agent, booking_colors="status")
        other = make_user(Role.READER)
        settings_for(other)
        self.assertTrue(account_services.deletion_counts(agent)["agenda_display"])
        account_services.delete_account(agent, by=admin)
        self.assertEqual(list(AgendaDisplay.objects.values_list("user_id", flat=True)), [other.pk])

    def test_la_page_de_confirmation_le_dit(self):
        from administration.tests.admin_helpers import login

        admin = make_user(Role.ADMIN)
        agent = make_user(Role.MANAGER, is_active=False)
        client = Client()
        login(client, admin)
        url = reverse("administration:user_delete", args=[agent.pk])
        self.assertNotContains(client.get(url), "affichage personnalisé de l")
        settings_for(agent)
        self.assertContains(client.get(url), "Son affichage personnalisé de l&#x27;agenda")


# ---------------------------------------------------------------------------
# Après la relecture 1 : heures choisies tenues, phrases et aides, icônes, cases proposées, confirmation
# ---------------------------------------------------------------------------


class HeuresChoisiesGrilleTests(SimpleTestCase):
    """Heures choisies par l'agent (fixed_hours) : seuls les rendez-vous et les créneaux personnels agrandissent la
    grille ; un créneau libre ou des heures fermées entièrement en dehors ne sont pas dessinés (outside_hours)."""

    def build(self, rows, **options):
        values = {"start_minute": 13 * 60, "end_minute": 21 * 60, "fixed_hours": True}
        values.update(options)
        return agenda.build_week(rows, FAR_MONDAY, FAR_MONDAY, **values)

    def test_creneaux_libres_et_fermetures_du_matin_non_dessines(self):
        morning = _Row(far(1, 9), is_free_slot=True)
        afternoon = _Row(far(1, 14), is_free_slot=True)
        closed = _Row(far(2, 9), minutes=180, is_closure=True)
        grid = self.build([morning, afternoon, closed])
        self.assertEqual((grid.start_minute, grid.end_minute), (13 * 60, 21 * 60))
        self.assertEqual([event.row for event in grid.events], [afternoon])
        self.assertEqual(grid.outside_hours, [morning, closed])
        self.assertEqual(grid.hour_marks[0][0], "13:00")
        # Sans heures choisies (affichage d'origine) : la grille s'agrandit pour eux, comme avant.
        grid = self.build([morning, afternoon, closed], fixed_hours=False)
        self.assertEqual(grid.start_minute, 9 * 60)
        self.assertEqual(len(grid.events), 3)
        self.assertEqual(grid.outside_hours, [])

    def test_rendez_vous_et_creneau_personnel_agrandissent_toujours_la_grille(self):
        booking = _Row(far(1, 10))
        personal = _Row(far(3, 22), is_personal=True)
        free = _Row(far(1, 9), is_free_slot=True)
        free_after = _Row(far(1, 10, 30), is_free_slot=True)
        grid = self.build([booking, personal, free, free_after])
        self.assertEqual((grid.start_minute, grid.end_minute), (10 * 60, 23 * 60))
        # La plage agrandie par le rendez-vous montre aussi le créneau libre de 10:30 ; celui de 09:00 reste dehors.
        self.assertEqual({event.row for event in grid.events}, {booking, personal, free_after})
        self.assertEqual(grid.outside_hours, [free])

    def test_a_cheval_sur_une_limite_dessine_dans_la_plage(self):
        closed = _Row(far(2, 12), minutes=120, is_closure=True)  # 12:00 – 14:00
        late = _Row(far(2, 20, 30), minutes=60, is_free_slot=True)  # 20:30 – 21:30
        grid = self.build([closed, late])
        self.assertEqual((grid.start_minute, grid.end_minute), (13 * 60, 21 * 60))
        self.assertEqual(grid.outside_hours, [])
        placed = {event.row: (event.start_minute, event.end_minute) for event in grid.events}
        self.assertEqual(placed[closed], (13 * 60, 14 * 60))
        self.assertEqual(placed[late], (20 * 60 + 30, 21 * 60))
        self.assertTrue(all("top:-" not in event.style for event in grid.events))

    def test_phrase_des_heures_fermees_seules(self):
        closed = _Row(far(2, 9), minutes=180, is_closure=True, teacher_name="Alice Martin", show_teacher=False)
        look = affichage.AgendaLook(AgendaDisplay(start_hour=13, end_hour=24), saved=True)
        self.assertEqual(look.hours_label, "13:00 – minuit")
        self.assertEqual(
            affichage.outside_hours_notes([closed], look),
            [f"Heures fermées en dehors de vos heures (13:00 – minuit), non affichées{NBSP}: mercredi 09:00 – 12:00."],
        )
        self.assertEqual(affichage.outside_hours_notes([], look), [])

    def test_heures_choisies_ou_d_origine(self):
        self.assertFalse(affichage.AgendaLook(AgendaDisplay(), saved=False).fixed_hours)
        self.assertFalse(affichage.AgendaLook(AgendaDisplay(show_student=False), saved=True).fixed_hours)
        self.assertTrue(affichage.AgendaLook(AgendaDisplay(start_hour=7), saved=True).fixed_hours)
        self.assertTrue(affichage.AgendaLook(AgendaDisplay(end_hour=20), saved=True).fixed_hours)

    def test_nuit_du_passage_a_l_heure_d_hiver(self):
        """Dimanche 25 octobre 2026 : un créneau libre à 02:30 (heure d'hiver, la seconde fois) tombe en dehors de
        09:00 – 19:00 choisi par l'agent ; la phrase donne son heure affichée sur l'horloge."""
        monday = dt.date(2026, 10, 19)
        sunday = dt.date(2026, 10, 25)
        repeated = timeutils.aware(sunday, dt.time(2, 30)).replace(fold=1)
        free = _Row(repeated, is_free_slot=True, teacher_id=1, teacher_name="Alice", reason="", show_teacher=False)
        free.link_url = ""
        grid = agenda.build_week(
            [free, _Row(timeutils.aware(sunday, dt.time(10)))], monday, monday, start_minute=9 * 60,
            end_minute=19 * 60, fixed_hours=True,
        )
        self.assertEqual(grid.start_minute, 9 * 60)
        self.assertEqual(grid.outside_hours, [free])
        look = affichage.AgendaLook(AgendaDisplay(start_hour=9, end_hour=19), saved=True)
        self.assertEqual(
            affichage.outside_hours_notes(grid.outside_hours, look),
            [f"1{NBSP}créneau libre en dehors de vos heures (09:00 – 19:00), non affiché{NBSP}: dimanche 02:30 – 03:00."],
        )


class ListeEtHeuresChoisiesTests(SimpleTestCase):
    """La vue Liste montre les créneaux libres et les heures fermées en dehors des heures choisies (DayColumn.rows),
    dans l'ordre des instants, y compris la nuit du passage à l'heure d'hiver."""

    @staticmethod
    def free(starts_at):
        row = _Row(starts_at, is_free_slot=True, teacher_id=1, teacher_name="Alice", reason="", show_teacher=False)
        row.link_url = ""
        return row

    def test_lignes_du_jour_et_nombres(self):
        morning = self.free(far(1, 9))
        morning_2 = self.free(far(1, 9, 30))
        afternoon = self.free(far(1, 14))
        closed = _Row(far(2, 9), minutes=180, is_closure=True)
        grid = agenda.build_week(
            [afternoon, closed, morning_2, morning], FAR_MONDAY, FAR_MONDAY, start_minute=13 * 60,
            end_minute=21 * 60, fixed_hours=True,
        )
        tuesday, wednesday = grid.days[1], grid.days[2]
        self.assertEqual([event.row for event in tuesday.events], [afternoon])
        self.assertEqual(tuesday.outside_hours, [morning_2, morning])
        self.assertEqual(wednesday.outside_hours, [closed])
        self.assertEqual(grid.outside_hours, [morning_2, morning, closed])
        entries = display.day_entries(tuesday.rows)
        self.assertEqual([(entry.starts_at, entry.ends_at, entry.count) for entry in entries], [
            (morning.starts_at, morning_2.ends_at, 2), (afternoon.starts_at, afternoon.ends_at, 1),
        ])
        self.assertEqual(display.day_entries(wednesday.rows), [closed])
        self.assertEqual((grid.free_count, grid.closure_count, grid.event_count), (3, 1, 0))
        self.assertFalse(grid.is_empty)
        # Rien d'autre que des cases en dehors des heures : la semaine n'est pas vide pour autant.
        only_outside = agenda.build_week(
            [morning], FAR_MONDAY, FAR_MONDAY, start_minute=13 * 60, end_minute=21 * 60, fixed_hours=True
        )
        self.assertEqual(only_outside.events, [])
        self.assertFalse(only_outside.is_empty)
        self.assertTrue(agenda.build_week([], FAR_MONDAY, FAR_MONDAY, fixed_hours=True).is_empty)

    def test_nuit_du_passage_a_l_heure_d_hiver(self):
        """Dimanche 25 octobre 2026 : 02:00 et 02:30 existent deux fois. Créneaux libres de 01:30 à 03:30 (heure
        affichée), tous en dehors de 09:00 – 19:00 : la liste les donne dans l'ordre des instants, en UNE ligne de six
        créneaux (01:30 → 03:30), jamais coupée par l'heure répétée."""
        monday = dt.date(2026, 10, 19)
        sunday = dt.date(2026, 10, 25)
        times = [
            timeutils.aware(sunday, dt.time(1, 30)),
            timeutils.aware(sunday, dt.time(2, 0)),
            timeutils.aware(sunday, dt.time(2, 30)),
            timeutils.aware(sunday, dt.time(2, 0)).replace(fold=1),
            timeutils.aware(sunday, dt.time(2, 30)).replace(fold=1),
            timeutils.aware(sunday, dt.time(3, 0)),
        ]
        utc = dt.timezone.utc
        rows = [self.free(time) for time in times]
        for row in rows:  # fin d'un créneau : 30 minutes plus tard, en temps universel
            row.ends_at = (row.starts_at.astimezone(utc) + dt.timedelta(minutes=30)).astimezone(row.starts_at.tzinfo)
        shuffled = [rows[4], rows[1], rows[5], rows[0], rows[3], rows[2]]
        grid = agenda.build_week(
            shuffled, monday, monday, start_minute=9 * 60, end_minute=19 * 60, fixed_hours=True
        )
        sunday_column = grid.days[-1]
        self.assertEqual(sunday_column.events, [])
        self.assertEqual(len(sunday_column.outside_hours), 6)
        entries = display.day_entries(sunday_column.rows)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].count, 6)
        self.assertEqual(entries[0].starts_at, rows[0].starts_at)
        self.assertEqual(entries[0].ends_at.astimezone(utc), rows[5].ends_at.astimezone(utc))
        self.assertEqual(timeutils.format_time(entries[0].ends_at), "03:30")


class HeuresChoisiesAgendaTests(StaffTestCase):
    """Dans l'agenda d'un professeur : ses créneaux libres et ses heures fermées en dehors des heures choisies ne
    sont pas dessinés ; une phrase les nomme, avec « Afficher toutes les heures » puis « Revenir à vos heures »."""

    def setUp(self):
        super().setUp()
        # Semaine prochaine : dans l'horizon des réservations, les créneaux libres d'Alice (mardi et mercredi, 9 h – 18 h)
        # sont dessinés.
        self.monday = timeutils.monday_of(timeutils.local_today()) + dt.timedelta(days=7)

    def at(self, day, hour, minute=0):
        return far(day, hour, minute, monday=self.monday)

    def agenda(self, user, **query):
        self.login(user)
        params = {"semaine": self.monday.isoformat(), "prof": str(self.alice.pk)}
        params.update(query)
        return self.client.get(self.url("staff:agenda", **params))

    def test_heures_d_origine_la_grille_s_agrandit_comme_avant(self):
        # Ouverture ponctuelle le mardi de 19:00 à 20:00 : en dehors de 08:00 – 19:00.
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(1, 19), ends_at=self.at(1, 20)
        )
        for values in ({}, {"show_student": False}):  # sans réglage, ou heures d'origine gardées
            AgendaDisplay.objects.filter(user=self.prof_alice).delete()
            if values:
                settings_for(self.prof_alice, **values)
            response = self.agenda(self.prof_alice)
            with self.subTest(values=values):
                grid = response.context["grid"]
                self.assertEqual((grid.start_minute, grid.end_minute), (8 * 60, 20 * 60))
                self.assertEqual(grid.outside_hours, [])
                self.assertEqual(response.context["outside_hours_notes"], [])
                self.assertNotContains(response, "Afficher toutes les heures")
                self.assertNotIn("heures=", response.context["next_url"])

    def test_creneaux_libres_hors_des_heures_choisies(self):
        settings_for(self.prof_alice, start_hour=13, end_hour=21)
        response = self.agenda(self.prof_alice)
        grid = response.context["grid"]
        self.assertEqual((grid.start_minute, grid.end_minute), (13 * 60, 21 * 60))
        self.assertEqual(response.context["grid"].hour_marks[0][0], "13:00")
        starts = sorted(timeutils.format_time(event.row.starts_at) for event in grid.events if event.row.is_free_slot)
        self.assertEqual(starts[0], "13:00")
        self.assertEqual(len(grid.outside_hours), 16)  # 9 h – 13 h, mardi et mercredi, créneaux de 30 minutes
        page = self.html(response)
        notes = (
            f"16{NBSP}créneaux libres en dehors de vos heures (13:00 – 21:00), non affichés{NBSP}: "
            "mardi 09:00 – 13:00, mercredi 09:00 – 13:00."
        )
        self.assertEqual(response.context["outside_hours_notes"], [notes])
        all_hours = f"/gestion/agenda?semaine={self.monday.isoformat()}&amp;prof={self.alice.pk}&amp;heures=toutes"
        self.assertIn(
            f'<p class="subtle small screen-only agenda-grid-note">{notes} <a href="{all_hours}">Afficher toutes les '
            "heures</a></p>",
            page,
        )
        # La liste (montrée sur téléphone), elle, n'a pas de grille : elle garde les créneaux du matin.
        self.assertIn('<span class="agenda-list-time">09:00<small>18:00</small></span>', page)

    def test_afficher_toutes_les_heures_puis_revenir(self):
        settings_for(self.prof_alice, start_hour=13, end_hour=21)
        response = self.agenda(self.prof_alice, heures="toutes")
        grid = response.context["grid"]
        # Les heures choisies, agrandies à toutes les cases (créneaux libres dès 09:00).
        self.assertEqual((grid.start_minute, grid.end_minute), (9 * 60, 21 * 60))
        self.assertEqual(grid.outside_hours, [])
        self.assertTrue(response.context["all_hours"])
        page = self.html(response)
        own = f"/gestion/agenda?semaine={self.monday.isoformat()}&amp;prof={self.alice.pk}"
        self.assertIn(
            '<p class="subtle small screen-only agenda-grid-note">Toutes les heures sont affichées, y compris en dehors '
            f'de vos heures (13:00 – 21:00). <a href="{own}">Revenir à vos heures</a></p>',
            page,
        )
        # Le choix suit la navigation d'une semaine à l'autre et le formulaire des filtres.
        for name in ("next_url", "previous_url", "today_url", "week_mode_url", "list_mode_url"):
            self.assertIn("heures=toutes", response.context[name], name)
        self.assertIn('<input type="hidden" name="heures" value="toutes">', page)
        # Valeur inconnue : ignorée, sans erreur.
        response = self.agenda(self.prof_alice, heures="x" * 300)
        self.assertEqual(response.context["grid"].start_minute, 13 * 60)
        self.assertEqual(response.context["error_list"], [])
        # Sans heures choisies, le paramètre ne change rien et n'est pas recopié.
        response = self.agenda(self.manager, heures="toutes")
        self.assertFalse(response.context["all_hours"])
        self.assertNotIn("heures=", response.context["next_url"])
        self.assertNotContains(response, "Revenir à vos heures")

    def test_heures_fermees_hors_des_heures_choisies(self):
        settings_for(self.prof_alice, start_hour=13, end_hour=21)
        # Tout le mercredi fermé : la fermeture (09:00 – 18:00, heures d'ouverture) est à cheval sur 13:00 ; elle est
        # dessinée dans la plage, de 13:00 à 18:00, et n'est pas nommée.
        AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=self.at(2, 0), ends_at=self.at(3, 0)
        )
        response = self.agenda(self.prof_alice)
        closures = [event for event in response.context["grid"].events if event.row.is_closure]
        self.assertEqual([(event.start_minute, event.end_minute) for event in closures], [(13 * 60, 18 * 60)])
        self.assertContains(response, '<span class="event-time">09:00<span class="event-end"> – 18:00</span></span>')
        self.assertEqual(
            response.context["outside_hours_notes"],
            [f"8{NBSP}créneaux libres en dehors de vos heures (13:00 – 21:00), non affichés{NBSP}: mardi 09:00 – 13:00."],
        )
        # Fermeture du seul matin : entièrement en dehors, nommée après les créneaux libres.
        AvailabilityException.objects.all().delete()
        AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=self.at(2, 9), ends_at=self.at(2, 12), reason="Concert"
        )
        response = self.agenda(self.prof_alice)
        self.assertEqual(
            response.context["outside_hours_notes"],
            [
                f"10{NBSP}créneaux libres en dehors de vos heures (13:00 – 21:00), non affichés{NBSP}: "
                "mardi 09:00 – 13:00, mercredi 12:00 – 13:00.",
                f"Heures fermées en dehors de vos heures, non affichées{NBSP}: mercredi 09:00 – 12:00.",
            ],
        )
        self.assertFalse([event for event in response.context["grid"].events if event.row.is_closure])

    def test_rendez_vous_du_matin_toujours_dessine(self):
        settings_for(self.prof_alice, start_hour=13, end_hour=21)
        booking = self.booking(self.alice, self.at(1, 10), confirm_by=None)
        response = self.agenda(self.prof_alice)
        grid = response.context["grid"]
        self.assertEqual(grid.start_minute, 10 * 60)
        self.assertIn(booking.pk, [event.row.pk for event in grid.events if not event.row.is_free_slot])

    def test_vue_tous_les_professeurs(self):
        """Créneaux prioritaires libres en dehors des heures choisies : nommés avec leur professeur."""
        settings_for(self.admin, start_hour=13, end_hour=21)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(4, 9), ends_at=self.at(4, 10), priority=True,
            replace_hours=48,
        )
        response = self.agenda(self.admin, prof="")
        self.assertEqual(
            response.context["outside_hours_notes"],
            [
                f"2{NBSP}créneaux libres en dehors de vos heures (13:00 – 21:00), non affichés{NBSP}: "
                "vendredi 09:00 – 10:00 (prioritaire, Alice Martin)."
            ],
        )

    def test_vue_liste_garde_toutes_les_heures(self):
        """La vue Liste n'a pas de grille : elle montre aussi les créneaux libres et les heures fermées en dehors des
        heures choisies, et ne dit pas qu'ils sont « non affichés » (ni ne propose « Afficher toutes les heures »)."""
        settings_for(self.prof_alice, start_hour=13, end_hour=21)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=self.at(2, 9), ends_at=self.at(2, 12), reason="Concert"
        )
        response = self.agenda(self.prof_alice, vue="liste")
        self.assertEqual(response.context["mode"], "liste")
        grid = response.context["grid"]
        self.assertEqual(len(grid.outside_hours), 11)  # 8 le mardi, 2 le mercredi (12:00 – 13:00), la fermeture
        days = {day.date.weekday(): day for day in grid.days}
        tuesday = [(timeutils.format_time(row.starts_at), timeutils.format_time(row.ends_at)) for row in days[1].entries]
        self.assertEqual(tuesday, [("09:00", "18:00")])  # matin et après-midi : une seule ligne
        self.assertEqual(days[1].entries[0].count, 18)
        wednesday = [(row.is_closure, timeutils.format_time(row.starts_at)) for row in days[2].entries]
        self.assertEqual(wednesday, [(True, "09:00"), (False, "12:00")])
        page = self.html(response)
        self.assertIn('<strong class="event-closed">', page)
        self.assertIn("Concert", page)
        self.assertNotIn("non affiché", page)
        self.assertNotIn("Afficher toutes les heures", page)
        # Les nombres comptent ce que la liste montre ; « Libre » et « Fermé » sont dans la légende.
        self.assertEqual((grid.free_count, grid.closure_count), (30, 1))
        self.assertIn("30 créneaux libres", page)
        self.assertIn("legend-closure", page)
        # Vue Semaine : la grille ne les dessine pas, la phrase les nomme (cachée sur téléphone, où la liste est montrée).
        response = self.agenda(self.prof_alice)
        page = self.html(response)
        self.assertEqual(response.context["mode"], "semaine")
        self.assertIn('<p class="subtle small screen-only agenda-grid-note">', page)
        drawn = [event.row for event in response.context["grid"].events]
        self.assertFalse([row for row in drawn if timeutils.to_local(row.starts_at).hour < 12])
        # La liste de la même page (téléphone) les montre.
        self.assertIn('<span class="agenda-list-time">09:00<small>18:00</small></span>', page)
        # « Toutes les heures » demandé dans la vue Liste : rien à dire non plus.
        response = self.agenda(self.prof_alice, vue="liste", heures="toutes")
        self.assertNotContains(response, "Revenir à vos heures")
        self.assertNotContains(response, "Toutes les heures sont affichées")

    def test_phrases_de_la_grille_cachees_sur_telephone(self):
        # Audit du 27 novembre 2026 : une tablette en portrait (800 px) garde la grille ; seul le téléphone (640 px et
        # moins) montre toujours la liste, et ces phrases y sont cachées.
        sheet = (Path(agenda.__file__).parent / "static" / "staff" / "staff.css").read_text(encoding="utf-8")
        self.assertRegex(sheet, r"@media\(max-width:640px\) \{\n[^}]*\.agenda-grid-note \{\n    display:none;")

    def test_semaine_sans_autre_case_que_des_creneaux_libres_en_dehors(self):
        """Lecteur (aucun ajout possible) : la semaine n'est pas « vide » quand ses seuls créneaux libres sont en dehors
        de ses heures ; la liste les montre."""
        settings_for(self.reader, start_hour=19, end_hour=22)
        response = self.agenda(self.reader, vue="liste")
        grid = response.context["grid"]
        self.assertFalse([event for event in grid.events])
        self.assertFalse(grid.is_empty)
        self.assertNotContains(response, "Aucun rendez-vous cette semaine")
        self.assertContains(response, '<span class="agenda-list-time">09:00<small>18:00</small></span>', count=2)

    def test_nombre_de_requetes_inchange(self):
        def count(**values):
            AgendaDisplay.objects.filter(user=self.prof_alice).delete()
            if values:
                settings_for(self.prof_alice, **values)
            self.login(self.prof_alice)
            url = self.url("staff:agenda", semaine=self.monday.isoformat(), prof=str(self.alice.pk))
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(queries)

        count()
        self.assertEqual(count(show_student=False), count(start_hour=13, end_hour=21))


class PhrasesEtAidesTests(StaffTestCase):
    def test_phrase_des_jours_forces_pas_imprimee(self):
        settings_for(self.admin, weekdays="012345")
        self.booking(self.alice, far(6, 10))
        self.login(self.admin)
        page = self.html(self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof="")))
        self.assertIn('<p class="subtle small screen-only">Jour affiché bien que vous l\'ayez masqué', page)
        self.assertNotRegex(page, r'<p class="(?![^"]*screen-only)[^"]*">Jours? affichés? bien que')

    def test_phrase_des_jours_non_affiches_avec_un_lien(self):
        settings_for(self.admin, weekdays="012345")
        self.login(self.admin)
        response = self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof=""))
        display_url = response.context["display_url"]
        self.assertTrue(display_url.startswith(reverse("staff:agenda_display") + "?next="))
        self.assertIn(
            '<p class="subtle small screen-only">Jour non affiché, selon vos réglages&nbsp;: dimanche. Pour l\'afficher, '
            f'cochez-le dans <a href="{display_url}">Personnaliser mon agenda</a>.</p>',
            self.html(response),
        )
        # Deux jours : accord.
        AgendaDisplay.objects.filter(user=self.admin).update(weekdays="01234")
        page = self.html(self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof="")))
        self.assertIn(
            "Jours non affichés, selon vos réglages&nbsp;: samedi, dimanche. Pour les afficher, cochez-les dans "
            f'<a href="{display_url}">Personnaliser mon agenda</a>.',
            page,
        )

    def test_aides_reliees_aux_champs(self):
        self.login(self.manager)
        page = self.html(self.client.get(reverse("staff:agenda_display")))
        # Heures : une aide commune, lue avec chacune des deux listes.
        self.assertIn('<p class="field-help" id="aide-heures">Heure de Paris.', page)
        for name in ("start_hour", "end_hour"):
            self.assertRegex(page, rf'<select name="{name}"[^>]*aria-describedby="aide-heures"')
        # Informations des cases : aide du groupe, reliée au <fieldset>.
        self.assertIn('<fieldset class="plain-fieldset" aria-describedby="aide-contenu">', page)
        self.assertIn('<p class="field-help" id="aide-contenu">Une information non cochée reste dans le détail', page)
        # Couleurs des statuts : de même.
        self.assertIn('<fieldset class="plain-fieldset status-colors" aria-describedby="aide-couleurs-statuts">', page)
        self.assertIn('id="aide-couleurs-statuts">Utilisées seulement si', page)
        # Avec une erreur : l'aide ET l'erreur.
        data = dict(ORIGIN_POST, start_hour="18", end_hour="9")
        page = self.html(self.client.post(reverse("staff:agenda_display"), data))
        self.assertRegex(
            page, r'<select name="end_hour"[^>]*aria-describedby="aide-heures id_end_hour_error"[^>]*aria-invalid="true"'
        )
        self.assertIn('id="id_end_hour_error"', page)
        self.assertRegex(page, r'<select name="start_hour"[^>]*aria-describedby="aide-heures"')

    def test_aide_des_heures_dit_ce_qui_agrandit_la_grille(self):
        self.login(self.manager)
        response = self.client.get(reverse("staff:agenda_display"))
        self.assertContains(response, "Un rendez-vous ou un créneau personnel en dehors de ces heures agrandit toujours")
        self.assertContains(response, "Les créneaux libres et les heures fermées en dehors de ces heures ne sont pas")
        # La vue Liste et le téléphone, eux, montrent toujours toutes les heures.
        self.assertContains(response, "La vue «&nbsp;Liste&nbsp;» et le téléphone montrent toujours toutes les heures.")


class CouleursDeStatutTests(StaffTestCase):
    MESSAGE = "Les couleurs des statuts sont enregistrées, mais votre agenda garde la couleur de chaque professeur."

    def post(self, **changes):
        self.login(self.manager)
        return self.client.post(reverse("staff:agenda_display"), dict(ORIGIN_POST, **changes))

    def test_message_si_une_couleur_de_statut_change_sans_effet(self):
        response = self.post(color_absent="#aa0000")
        messages = self.messages_of(response)
        self.assertIn("Votre affichage de l'agenda est enregistré.", messages)
        self.assertTrue(any(message.startswith(self.MESSAGE) for message in messages))
        self.assertEqual(AgendaDisplay.objects.get().color_absent, "#aa0000")
        self.client.get(reverse("staff:agenda_display"))  # messages lus
        # Rien de changé ensuite : plus de message (le choix de garder ces couleurs pour plus tard est respecté).
        response = self.post(color_absent="#aa0000")
        self.assertFalse(any(message.startswith(self.MESSAGE) for message in self.messages_of(response)))

    def test_pas_de_message_sans_changement_ou_avec_une_couleur_par_statut(self):
        for changes in ({}, {"scale": "large"}, {"booking_colors": "status", "color_absent": "#aa0000"}):
            AgendaDisplay.objects.all().delete()
            response = self.post(**changes)
            self.client.get(reverse("staff:agenda_display"))  # messages lus
            with self.subTest(changes=changes):
                self.assertFalse(any(message.startswith(self.MESSAGE) for message in self.messages_of(response)))

    def test_script_de_la_page(self):
        """Le script coche « Une couleur par statut du rendez-vous » quand une couleur de statut change."""
        self.login(self.manager)
        page = self.html(self.client.get(reverse("staff:agenda_display")))
        self.assertIn('<input type="radio" name="booking_colors" value="status"', page)
        self.assertIn('class="plain-fieldset status-colors"', page)
        script = (Path(agenda.__file__).parent / "static" / "staff" / "affichage.js").read_text(encoding="utf-8")
        self.assertIn('.status-colors input[name^="color_"]', script)
        self.assertIn('input[type="radio"][name="booking_colors"][value="status"]', script)
        self.assertIn("byStatus.checked = true", script)


class CouleursDesAutresCasesTests(StaffTestCase):
    """Couleur choisie pour une autre case (créneau libre…) sans « Utiliser ma couleur » : elle n'est pas gardée, et la
    page le dit après l'enregistrement (sans script ; avec script, choisir une couleur coche la case, et la page le
    dit aussi)."""

    MESSAGE = "n'est pas utilisée, parce que «\u00a0Utiliser ma couleur\u00a0» n'était pas cochée"

    def post(self, **changes):
        self.login(self.manager)
        data = dict(ORIGIN_POST, **changes)
        for key in [key for key, value in data.items() if value is None]:
            del data[key]
        return self.client.post(reverse("staff:agenda_display"), data)

    def notices(self, response):
        messages = self.messages_of(response)
        self.client.get(reverse("staff:agenda"))  # messages lus
        return [message for message in messages if "Utiliser ma couleur" in message]

    def test_couleur_choisie_sans_la_case_sans_script(self):
        response = self.post(color_free="#00ff00")
        self.assertRedirects(response, reverse("staff:agenda"), fetch_redirect_response=False)
        self.assertEqual(AgendaDisplay.objects.get().color_free, "")  # apparence d'origine : rien de gardé
        self.assertEqual(
            self.notices(response),
            [
                "La couleur choisie pour «\u00a0Créneau libre\u00a0» n'est pas utilisée, parce que «\u00a0Utiliser ma "
                "couleur\u00a0» n'était pas cochée\u00a0: cette case garde son apparence d'origine. Pour utiliser une "
                "couleur, cochez «\u00a0Utiliser ma couleur\u00a0» dans «\u00a0Personnaliser mon agenda\u00a0», puis "
                "choisissez la couleur."
            ],
        )

    def test_plusieurs_cases(self):
        response = self.post(color_free="#00ff00", color_personal="#123456", color_closure="#ABCDEF")
        [notice] = self.notices(response)
        self.assertTrue(
            notice.startswith(
                "Les couleurs choisies pour «\u00a0Créneau libre\u00a0», «\u00a0Créneau personnel\u00a0» et "
                "«\u00a0Heures fermées\u00a0» ne sont pas utilisées, parce que"
            ),
            notice,
        )
        self.assertIn("ces cases gardent leur apparence d'origine", notice)

    def test_pas_de_message_quand_rien_n_est_perdu(self):
        cases = (
            {},  # couleurs proposées, non touchées
            {"color_free": affichage.OTHER_SWATCHES["free"].upper()},  # même couleur, écrite autrement
            {"own_free": "on", "color_free": "#00ff00"},  # case cochée : la couleur est gardée
            {"color_free": "rouge"},  # couleur illisible et non utilisée : ni erreur ni message
            {"color_free": ""},
        )
        for changes in cases:
            AgendaDisplay.objects.all().delete()
            response = self.post(**changes)
            with self.subTest(changes=changes):
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.notices(response), [])

    def test_retour_voulu_a_l_apparence_d_origine(self):
        """« Utiliser ma couleur » décochée sans toucher à la couleur montrée : retour voulu à l'origine, sans message.
        Décochée ET couleur changée : la nouvelle couleur n'est pas gardée, la page le dit."""
        settings_for(self.manager, color_free="#225522")
        response = self.post(color_free="#225522")
        self.assertEqual(self.notices(response), [])
        self.assertEqual(AgendaDisplay.objects.get().color_free, "")
        AgendaDisplay.objects.filter(user=self.manager).update(color_free="#225522")
        response = self.post(color_free="#993300")
        self.assertEqual(len(self.notices(response)), 1)
        self.assertEqual(AgendaDisplay.objects.get().color_free, "")

    def test_avec_le_message_des_couleurs_de_statut(self):
        response = self.post(color_absent="#aa0000", color_closure="#00ff00")
        messages = self.messages_of(response)
        self.assertEqual(len(messages), 3)
        self.assertTrue(messages[1].startswith("Les couleurs des statuts sont enregistrées"))
        self.assertIn("«\u00a0Heures fermées\u00a0» n'est pas utilisée", messages[2])

    def test_la_page_dit_ce_que_fait_le_script(self):
        self.login(self.manager)
        page = self.html(self.client.get(reverse("staff:agenda_display")))
        # Règle dite sans script ; ce que fait le script, dans une phrase qu'il est seul à montrer.
        self.assertIn(
            '<p class="field-help" id="aide-autres-cases">Une couleur n\'est gardée que si «&nbsp;Utiliser ma '
            "couleur&nbsp;» est cochée.<span data-script-only hidden> Choisir une couleur coche aussi cette case."
            "</span></p>",
            page,
        )
        self.assertEqual(page.count('<fieldset class="plain-fieldset display-kind" aria-describedby="aide-autres-cases">'), 4)
        self.assertIn(
            "<span data-script-only hidden> Changer la couleur d'un statut fait aussi ce choix.</span>", page
        )
        # Zone d'annonce pour les lecteurs d'écran, vide au départ.
        self.assertIn('<p class="sr-only" id="annonce-affichage" role="status"></p>', page)
        script = (Path(agenda.__file__).parent / "static" / "staff" / "affichage.js").read_text(encoding="utf-8")
        self.assertIn("querySelectorAll('[data-script-only]')", script)
        self.assertIn("element.hidden = false", script)
        self.assertIn("getElementById('annonce-affichage')", script)
        self.assertIn("est maintenant cochée", script)
        self.assertIn("est maintenant choisie", script)
        # Annoncé seulement quand le script change vraiment quelque chose.
        self.assertIn("if (own.checked) return;", script)
        self.assertIn("if (byStatus.checked) return;", script)


class IconesDesStatutsTests(StaffTestCase):
    # Repères visuels des autres cases de l'agenda : jamais aussi celui d'un statut.
    OTHER_CASE_ICONS = {"edit", "lock", "block", "star"}

    def test_une_icone_propre_a_chaque_statut(self):
        from staff.display import STATUS_ICONS

        icons = [STATUS_ICONS[kind] for kind in affichage.AGENDA_STATUS_KINDS]
        self.assertEqual(len(set(icons)), len(icons))
        self.assertFalse(set(icons) & self.OTHER_CASE_ICONS)
        self.assertEqual(STATUS_ICONS["unrecorded"], "question")
        self.assertEqual(STATUS_ICONS["cancelled"], "calendar-x")

    def test_a_renseigner_n_a_pas_le_crayon_de_la_note(self):
        from core.templatetags.resco import ICON_PATHS

        past = timeutils.now() - dt.timedelta(days=2)
        booking = self.booking(self.alice, past.replace(minute=0, second=0, microsecond=0))
        settings_for(self.admin, show_status=False)
        self.login(self.admin)
        monday = timeutils.monday_of(timeutils.to_local(booking.starts_at).date())
        response = self.client.get(self.url("staff:agenda", semaine=monday.isoformat(), prof=""))
        page = self.html(response)
        self.assertEqual([key for key, *_ in response.context["legend_statuses"]], ["unrecorded"])
        self.assertIn(f'<path d="{ICON_PATHS["question"]}"/>', page)
        self.assertNotIn(f'<path d="{ICON_PATHS["edit"]}"/>', page.split("agenda-surface", 1)[1])


class CaseNomDuProfesseurTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        # Professeur limité à son agenda (sans « Tous les professeurs »), et professeur qui en gère un second.
        self.prof_only = make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        self.prof_two = make_user(Role.PROFESSOR, teacher=self.carla, all_teachers=False)
        self.prof_two.extra_managed.add(self.alice)

    def test_proposee_seulement_a_qui_peut_voir_plusieurs_agendas(self):
        cases = {
            self.admin: True,
            self.manager: True,
            self.reader: True,
            self.prof_alice: True,  # « Tous les professeurs »
            self.prof_two: True,  # son agenda et celui d'Alice
            self.manager_alice: False,
            self.reader_alice: False,
            self.prof_only: False,
        }
        for user, expected in cases.items():
            self.login(user)
            page = self.html(self.client.get(reverse("staff:agenda_display")))
            with self.subTest(user=user.email, role=user.role):
                self.assertEqual('name="show_teacher"' in page, expected)
                self.assertEqual("Nom du professeur, quand plusieurs agendas" in page, expected)
                self.assertIn('name="show_personal_title"', page)

    def test_valeur_enregistree_gardee(self):
        settings_for(self.prof_only, show_teacher=False)
        self.login(self.prof_only)
        self.client.post(reverse("staff:agenda_display"), dict(ORIGIN_POST, scale="large"))
        saved = AgendaDisplay.objects.get(user=self.prof_only)
        self.assertEqual(saved.scale, "large")
        self.assertFalse(saved.show_teacher)  # « on » envoyé à la main : ignoré, la case n'est pas proposée
        # Premier enregistrement : la valeur d'origine.
        self.login(self.reader_alice)
        data = {key: value for key, value in ORIGIN_POST.items() if key != "show_teacher"}
        self.client.post(reverse("staff:agenda_display"), data)
        self.assertTrue(AgendaDisplay.objects.get(user=self.reader_alice).show_teacher)
        # Qui voit plusieurs agendas peut la décocher.
        self.login(self.prof_two)
        self.client.post(reverse("staff:agenda_display"), data)
        self.assertFalse(AgendaDisplay.objects.get(user=self.prof_two).show_teacher)
