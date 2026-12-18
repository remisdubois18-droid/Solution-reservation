"""Menu « Ajouter ou modifier » de la barre de l'agenda et fenêtre « Que voulez-vous faire ? » (version 0.7.0-rc2).

Choix du propriétaire : proposition A (un bouton à côté de « Nouveau rendez-vous »), avec, comme dans la proposition C,
les horaires habituels et « tout ce qui impacte l'agenda » pour qu'on puisse tout modifier depuis l'agenda. Le menu a
deux groupes titrés : « Ajouter » (un rendez-vous, des créneaux ponctuels, des créneaux prioritaires, une fermeture,
un créneau personnel, des horaires habituels) et « Modifier » (les horaires habituels, les créneaux ponctuels et
prioritaires, les fermetures, la durée des rendez-vous, les catégories de l'agenda), chaque entrée avec une phrase
d'aide. Professeur : celui de l'agenda affiché ; plusieurs agendas et aucun choisi : la page « Pour quel professeur ? »
puis la page visée. Chaque entrée n'est écrite que pour qui a le droit ; la page visée revérifie tout (inchangé).

Ici : adresses exactes de chaque entrée (jour, retour à l'agenda, ancres de la page Disponibilités), parcours par
« Pour quel professeur ? » jusqu'à la bonne page, droits de chaque rôle et refus côté serveur, entrée « Modifier les
horaires habituels du mardi » de la fenêtre et son ancre, noms retenus dans la fenêtre et les pages liées, script et
feuille de style du menu. Le comportement dans Chromium (clavier, souris, doigt, écran) est vérifié à la main et par
e2e/agenda-tablette.cjs pour « Plus d'actions ».
"""

import datetime as dt
import re
from html import unescape
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException, StaffUser, Teacher, WeeklyAvailability
from core.tests.factories import make_user
from staff import agenda_edit
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far

Role = StaffUser.Role
ROOT = Path(settings.BASE_DIR)
NB = " "

ADD_KEYS = (
    "rendez-vous",
    "creneaux-ponctuels",
    "creneaux-prioritaires",
    "fermeture",
    "creneau-personnel",
    "horaires-habituels",
)
CHANGE_KEYS = (
    "modifier-horaires-habituels",
    "modifier-creneaux-ponctuels",
    "modifier-fermetures",
    "modifier-duree",
    "categories",
)
# Entrées qui mènent aux disponibilités d'UN professeur (directement, ou par « Pour quel professeur ? »), avec la
# valeur « cible » de cette page.
AVAILABILITY_TARGETS = {
    "creneaux-ponctuels": "ajouter-creneaux-ponctuels",
    "creneaux-prioritaires": "ajouter-creneaux-prioritaires",
    "fermeture": "fermer-une-periode",
    "horaires-habituels": "ajouter-horaires-habituels",
    "modifier-horaires-habituels": "horaires-habituels",
    "modifier-creneaux-ponctuels": "creneaux-ponctuels",
    "modifier-fermetures": "fermetures",
    "modifier-duree": "duree",
}


def split(url):
    """(chemin, paramètres à une valeur, ancre) d'une adresse."""
    parts = urlsplit(unescape(url))
    return parts.path, {key: values[0] for key, values in parse_qs(parts.query).items()}, parts.fragment


class MenuBase(StaffTestCase):
    def agenda(self, user, **query):
        self.login(user)
        query.setdefault("semaine", FAR_MONDAY.isoformat())
        response = self.client.get(reverse("staff:agenda"), query)
        self.assertEqual(response.status_code, 200)
        return response

    def entries(self, response):
        """{clé: (nom, aide, adresse)} des entrées du menu rendu dans la page."""
        html = response.content.decode()
        found = {}
        pattern = (
            r'<a class="agenda-edit-link" href="([^"]+)" data-menu-entry="([^"]+)"[^>]*>.*?'
            r'<span class="agenda-edit-name" id="[^"]+">(.*?)</span><span class="agenda-edit-hint" id="[^"]+">(.*?)</span>'
        )
        for href, key, name, hint in re.findall(pattern, html, re.S):
            found[key] = (unescape(name), unescape(hint), unescape(href))
        return found


class MenuDUnSeulProfesseurTests(MenuBase):
    """Agenda d'un professeur que l'agent gère : chaque entrée mène à la page de ce professeur."""

    def test_adresses_de_chaque_entree(self):
        response = self.agenda(self.prof_alice)
        agenda_url = response.wsgi_request.get_full_path()
        day = FAR_MONDAY.isoformat()  # semaine à venir : son premier jour
        entries = self.entries(response)
        self.assertEqual(list(entries), [*ADD_KEYS, *CHANGE_KEYS])
        alice = self.alice.pk
        expected = {
            "rendez-vous": (reverse("staff:booking_create"), {"prof": str(alice), "jour": day, "next": agenda_url}, ""),
            "creneaux-ponctuels": (
                reverse("administration:availability_open_add", args=[alice]),
                {"jour": day, "next": agenda_url},
                "",
            ),
            "creneaux-prioritaires": (
                reverse("administration:availability_open_add", args=[alice]),
                {"prioritaire": "1", "jour": day, "next": agenda_url},
                "",
            ),
            "fermeture": (
                reverse("administration:availability_closure_add", args=[alice]),
                {"jour": day, "next": agenda_url},
                "",
            ),
            "creneau-personnel": (
                reverse("staff:personal_slot_add"),
                {"prof": str(alice), "jour": day, "next": agenda_url},
                "",
            ),
            # Le lundi : numéro 0 du jour de la semaine (formulaire des horaires habituels).
            "horaires-habituels": (
                reverse("administration:availability_weekly_add", args=[alice]),
                {"jour": "0", "next": agenda_url},
                "",
            ),
            "modifier-horaires-habituels": (
                reverse("administration:availability"), {"prof": str(alice)}, "horaires-habituels"
            ),
            "modifier-creneaux-ponctuels": (
                reverse("administration:availability"), {"prof": str(alice)}, "creneaux-ponctuels"
            ),
            "modifier-fermetures": (reverse("administration:availability"), {"prof": str(alice)}, "fermetures"),
            "modifier-duree": (reverse("administration:availability"), {"prof": str(alice), "changer": "duree"}, "duree"),
            "categories": (reverse("staff:category_list"), {"next": agenda_url}, ""),
        }
        for key, (path, query, anchor) in expected.items():
            with self.subTest(entree=key):
                self.assertEqual(split(entries[key][2]), (path, query, anchor))

    def test_noms_et_phrases_d_aide(self):
        entries = self.entries(self.agenda(self.manager, prof=self.alice.pk))
        names = {key: name for key, (name, _hint, _url) in entries.items()}
        self.assertEqual(
            names,
            {
                "rendez-vous": "Un rendez-vous",
                "creneaux-ponctuels": "Des créneaux ponctuels",
                "creneaux-prioritaires": "Des créneaux prioritaires",
                "fermeture": "Une fermeture",
                "creneau-personnel": "Un créneau personnel",
                "horaires-habituels": "Des horaires habituels",
                # Version 1.4.0 : le gestionnaire ajoute aussi un professeur (fiche et compte).
                "professeur": "Un professeur",
                "modifier-horaires-habituels": "Les horaires habituels",
                "modifier-creneaux-ponctuels": "Les créneaux ponctuels et prioritaires",
                "modifier-fermetures": "Les fermetures (rouvrir)",
                "modifier-duree": "La durée des rendez-vous",
                "categories": "Les catégories de l'agenda",
            },
        )
        hints = {key: hint for key, (_name, hint, _url) in entries.items()}
        self.assertTrue(all(hint.endswith(".") and len(hint) < 70 for hint in hints.values()), hints)
        self.assertEqual(hints["creneaux-prioritaires"], "Par exemple pour les élèves qui préparent un examen.")
        # La durée habituelle du professeur affiché, réglée à un seul endroit (section « Durée » de Disponibilités).
        self.assertEqual(hints["modifier-duree"], f"Durée habituelle{NB}: 30{NB}minutes.")

    def test_titres_des_groupes_et_noms_lus(self):
        html = self.agenda(self.prof_alice).content.decode()
        self.assertIn('<p class="agenda-edit-title" id="agenda-menu-ajouter">Ajouter</p>', html)
        self.assertIn('<p class="agenda-edit-title" id="agenda-menu-modifier">Modifier</p>', html)
        self.assertIn('role="group" aria-labelledby="agenda-menu-ajouter"', html)
        # Nom lu d'une entrée : le titre de son groupe, puis son nom ; la phrase d'aide en est la description.
        self.assertIn(
            'data-menu-entry="creneaux-prioritaires" aria-labelledby="agenda-menu-ajouter agenda-menu-creneaux-prioritaires"'
            ' aria-describedby="agenda-menu-creneaux-prioritaires-aide"',
            html,
        )
        self.assertIn(
            'data-menu-entry="modifier-fermetures" aria-labelledby="agenda-menu-modifier agenda-menu-modifier-fermetures"',
            html,
        )

    def test_semaine_en_cours_jour_d_aujourd_hui(self):
        """Semaine en cours : les ajouts partent d'aujourd'hui (rien ne s'ajoute à un jour passé), le jeudi ici."""
        thursday = FAR_MONDAY + dt.timedelta(days=3)
        with mock.patch.object(timeutils, "now", return_value=timeutils.aware(thursday, dt.time(10))):
            entries = self.entries(self.agenda(self.prof_alice))
        self.assertEqual(split(entries["creneaux-ponctuels"][2])[1]["jour"], thursday.isoformat())
        self.assertEqual(split(entries["fermeture"][2])[1]["jour"], thursday.isoformat())
        self.assertEqual(split(entries["horaires-habituels"][2])[1]["jour"], "3")

    def test_duree_propre_au_professeur(self):
        self.bruno.default_duration = 60
        self.bruno.save()
        entries = self.entries(self.agenda(self.manager, prof=self.bruno.pk))
        self.assertEqual(entries["modifier-duree"][1], f"Durée habituelle{NB}: 1{NB}heure.")
        self.assertEqual(split(entries["modifier-duree"][2])[1]["prof"], str(self.bruno.pk))


class MenuDePlusieursAgendasTests(MenuBase):
    """Vue « Tous les professeurs » : le professeur se choisit sur la page « Pour quel professeur ? »."""

    def test_page_pour_quel_professeur_avec_la_cible(self):
        response = self.agenda(self.manager, prof="")
        agenda_url = response.wsgi_request.get_full_path()
        entries = self.entries(response)
        # Version 1.4.0 : le gestionnaire ajoute aussi un professeur (fiche et compte).
        self.assertEqual(list(entries), [*ADD_KEYS, "professeur", *CHANGE_KEYS])
        choose = reverse("administration:availability_open_add_choose")
        for key, cible in AVAILABILITY_TARGETS.items():
            with self.subTest(entree=key):
                path, query, _anchor = split(entries[key][2])
                self.assertEqual(path, choose)
                self.assertEqual(query, {"cible": cible, "jour": FAR_MONDAY.isoformat(), "next": agenda_url})
        # Un rendez-vous et un créneau personnel : le professeur se choisit dans leur propre formulaire.
        self.assertEqual(split(entries["rendez-vous"][2])[:2], (reverse("staff:booking_create"), {"next": agenda_url}))
        path, query, _anchor = split(entries["creneau-personnel"][2])
        self.assertEqual(path, reverse("staff:personal_slot_add"))
        self.assertNotIn("prof", query)
        # La durée : celle de chaque professeur.
        self.assertEqual(entries["modifier-duree"][1], "La durée habituelle de chaque professeur.")

    def test_du_choix_du_professeur_a_la_bonne_page(self):
        """Parcours complet : l'entrée du menu, « Pour quel professeur ? » (Alice), puis la page visée, avec le jour et
        le retour à l'agenda pour les ajouts, l'ancre de la section pour les « Modifier »."""
        response = self.agenda(self.manager, prof="")
        agenda_url = response.wsgi_request.get_full_path()
        entries = self.entries(response)
        alice = self.alice.pk
        expected = {
            "creneaux-ponctuels": (
                reverse("administration:availability_open_add", args=[alice]),
                {"jour": FAR_MONDAY.isoformat(), "next": agenda_url},
            ),
            "creneaux-prioritaires": (
                reverse("administration:availability_open_add", args=[alice]),
                {"prioritaire": "1", "jour": FAR_MONDAY.isoformat(), "next": agenda_url},
            ),
            "fermeture": (
                reverse("administration:availability_closure_add", args=[alice]),
                {"jour": FAR_MONDAY.isoformat(), "next": agenda_url},
            ),
            "horaires-habituels": (
                reverse("administration:availability_weekly_add", args=[alice]),
                {"jour": "0", "next": agenda_url},
            ),
        }
        for key in AVAILABILITY_TARGETS:
            with self.subTest(entree=key):
                path, query, _anchor = split(entries[key][2])
                page = self.client.get(path, query)
                self.assertEqual(page.status_code, 200)
                chosen = self.client.get(path, {**query, "prof": alice})
                self.assertEqual(chosen.status_code, 302)
                target = split(chosen["Location"])
                if key in expected:
                    self.assertEqual(target[:2], expected[key])
                    self.assertEqual(self.client.get(chosen["Location"]).status_code, 200)
                else:
                    section = AVAILABILITY_TARGETS[key]
                    self.assertEqual(target[0], reverse("administration:availability"))
                    self.assertEqual(target[1]["prof"], str(alice))
                    self.assertEqual(target[2], section)

    def test_un_seul_agenda_gere_liens_directs(self):
        """Professeur qui voit tous les agendas mais ne gère que le sien : liens directs vers ses pages."""
        entries = self.entries(self.agenda(self.prof_alice, prof=""))
        choose = reverse("administration:availability_open_add_choose")
        self.assertFalse(any(url.startswith(choose) for _name, _hint, url in entries.values()))
        self.assertEqual(
            split(entries["creneaux-prioritaires"][2])[0],
            reverse("administration:availability_open_add", args=[self.alice.pk]),
        )
        self.assertEqual(split(entries["modifier-fermetures"][2])[1], {"prof": str(self.alice.pk)})


class DroitsDuMenuTests(MenuBase):
    def test_lecteur_aucun_menu(self):
        for user, query in ((self.reader, {"prof": ""}), (self.reader, {"prof": self.alice.pk}), (self.reader_alice, {})):
            with self.subTest(user=user.email, query=query):
                response = self.agenda(user, **query)
                self.assertEqual(self.entries(response), {})
                self.assertNotIn("data-menu-label=\"Ajouter ou modifier\"", response.content.decode())
                self.assertNotIn("Ajouter ou modifier", response.content.decode())

    def test_agenda_d_un_collegue_en_lecture_seule(self):
        """Professeur sur l'agenda d'un collègue : rien sur les disponibilités de ce collègue ; « Un rendez-vous »
        (comme « Nouveau rendez-vous » : la saisie ne propose que ses agendas) et ses catégories restent."""
        response = self.agenda(self.prof_alice, prof=self.bruno.pk)
        entries = self.entries(response)
        self.assertEqual(set(entries), {"rendez-vous", "categories"})
        html = response.content.decode()
        for name in ("availability_open_add", "availability_closure_add", "availability_weekly_add"):
            self.assertNotIn(reverse(f"administration:{name}", args=[self.bruno.pk]), html)
        self.assertNotIn(f"{reverse('administration:availability')}?prof={self.bruno.pk}", html)

    def test_la_page_visee_revérifie_les_droits(self):
        """Cacher une entrée ne protège rien : les pages visées refusent toujours ce que l'agent ne peut pas faire."""
        self.login(self.reader)
        for name in ("availability_open_add", "availability_closure_add", "availability_weekly_add"):
            with self.subTest(page=name):
                url = reverse(f"administration:{name}", args=[self.alice.pk])
                self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("administration:availability_open_add_choose")).status_code, 403)
        self.assertEqual(self.client.get(reverse("staff:category_list")).status_code, 403)
        # Professeur qui force l'adresse d'un collègue qu'il ne gère pas.
        self.login(self.prof_alice)
        for name in ("availability_open_add", "availability_closure_add", "availability_weekly_add"):
            with self.subTest(collegue=name):
                url = reverse(f"administration:{name}", args=[self.bruno.pk])
                self.assertIn(self.client.get(url).status_code, (403, 404))
        choose = reverse("administration:availability_open_add_choose")
        response = self.client.get(choose, {"cible": "fermer-une-periode", "prof": self.bruno.pk})
        self.assertNotEqual(response.status_code, 302)

    def test_plus_d_actions_reduit(self):
        html = self.agenda(self.admin, prof=self.alice.pk).content.decode()
        start = html.index('id="agenda-autres-actions"')
        more = html[start : html.index("</ul>", start)]
        for label in ("Imprimer la liste", "Afficher les annulations", "Actualiser", "Personnaliser mon agenda"):
            self.assertIn(label, more)
        for label in ("ouverture", "Horaires habituels", "Catégories", "créneau personnel"):
            self.assertNotIn(label, more)


class FenetreQueVoulezVousFaireTests(StaffTestCase):
    """« Que voulez-vous faire ? » (clic sur une heure ou un jour) : noms retenus et horaires habituels du jour."""

    TUESDAY = FAR_MONDAY + dt.timedelta(days=1)

    def actions(self, day, **query):
        self.login(self.prof_alice)
        params = {"prof": self.alice.pk, "jour": day.isoformat(), **query}
        # Heure figée au début de la semaine affichée : ses jours sont à venir et dans l'horizon de réservation.
        with mock.patch.object(timeutils, "now", return_value=timeutils.aware(FAR_MONDAY, dt.time(8))):
            response = self.client.get(reverse("staff:agenda_actions"), params)
        self.assertEqual(response.status_code, 200)
        return response

    def labels(self, response):
        return [action.label for action in response.context["content"].actions]

    def test_modifier_les_horaires_habituels_du_jour_clique(self):
        # Même verbe que la page où l'action mène (« Modifier les horaires habituels ») : plus de « Changer les
        # horaires habituels du … » (choix du propriétaire du 1er décembre 2026).
        for offset, name in ((1, "mardi"), (2, "mercredi"), (6, "dimanche")):
            with self.subTest(jour=name):
                response = self.actions(FAR_MONDAY + dt.timedelta(days=offset), heure="10:00")
                label = f"Modifier les horaires habituels du {name}"
                self.assertIn(label, self.labels(response))
                self.assertNotContains(response, "Changer les horaires habituels")
                action = next(item for item in response.context["content"].actions if item.label == label)
                self.assertEqual(
                    split(action.url), (reverse("administration:availability"), {"prof": str(self.alice.pk)},
                                        f"horaires-{name}"),
                )
                self.assertContains(response, "<h4>Horaires habituels</h4>")

    def test_l_ancre_existe_sur_la_page_disponibilites(self):
        response = self.actions(self.TUESDAY)
        action = next(item for item in response.context["content"].actions if item.group == "horaires")
        page = self.client.get(action.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, f'id="{split(action.url)[2]}"')

    def test_noms_retenus_dans_la_fenetre(self):
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(1, 19), ends_at=far(1, 20), priority=True, replace_hours=48
        )
        AvailabilityException.objects.create(teacher=self.alice, kind="open", starts_at=far(1, 20), ends_at=far(1, 21))
        labels = self.labels(self.actions(self.TUESDAY, heure="19:00"))
        self.assertEqual(labels[0], "Nouveau rendez-vous sur ce créneau")
        for label in (
            "Fermer ce créneau",
            "Fermer ce jour-là",
            "Modifier ces créneaux prioritaires",
            "Supprimer ces créneaux prioritaires",
            "Ajouter des créneaux ponctuels à partir de 19:00",
            "Ajouter des créneaux prioritaires à partir de 19:00",
            "Ajouter un créneau personnel à 19:00",
            "Modifier les horaires habituels du mardi",
        ):
            self.assertIn(label, labels)
        labels = self.labels(self.actions(self.TUESDAY, heure="20:00"))
        self.assertIn("Modifier ces créneaux ponctuels", labels)
        self.assertIn("Supprimer ces créneaux ponctuels", labels)
        page = self.actions(self.TUESDAY, heure="20:00").content.decode()
        self.assertIn("<h4>Créneaux ponctuels et prioritaires</h4>", page)
        visible = re.sub(r"<[^>]+>", " ", page.split('<main', 1)[1])
        self.assertNotIn("ouverture ponctuelle", visible)
        self.assertNotIn("ouverture prioritaire", visible)
        self.assertNotIn("Ajouter un rendez-vous", visible)

    def test_chaque_plage_dit_la_duree_de_ses_rendez_vous(self):
        """Durées différentes selon les heures : la fenêtre dit la durée de l'horaire habituel et des créneaux
        ponctuels du moment cliqué."""
        WeeklyAvailability.objects.filter(teacher=self.alice, weekday=1).update(duration=15)
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(1, 19), ends_at=far(1, 21), duration=60
        )
        page = self.actions(self.TUESDAY, heure="10:00").content.decode()
        self.assertIn(f"Horaires habituels{NB}: chaque mardi, de 09:00 à 18:00, rendez-vous de 15{NB}minutes.", page)
        page = self.actions(self.TUESDAY, heure="19:00").content.decode()
        self.assertIn(f"Créneaux ponctuels de 19:00 à 21:00, rendez-vous d'une{NB}heure.", unescape(page))

    def test_ancien_paragraphe_remplace(self):
        page = self.actions(self.TUESDAY, heure="10:00").content.decode()
        self.assertNotIn("Les horaires de chaque semaine se modifient sur la page Disponibilités", page)


class PagesLieesTests(StaffTestCase):
    """Pages ouvertes depuis l'agenda : noms retenus (créneaux ponctuels, créneaux prioritaires)."""

    def test_categorie_couleur_et_rappel_d_une_periode_de_creneaux(self):
        priority = AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(1, 19), ends_at=far(1, 20), priority=True, replace_hours=48
        )
        plain = AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(1, 20), ends_at=far(1, 21)
        )
        self.login(self.prof_alice)
        for item, title in ((priority, "Créneaux prioritaires"), (plain, "Créneaux ponctuels")):
            with self.subTest(title=title):
                response = self.client.get(reverse("staff:item_look", args=["ouverture", item.pk]))
                self.assertContains(response, f"<h2>{title}</h2>")
                self.assertContains(response, "<title>Catégorie, couleur et rappel")

    def test_deplacer_des_creneaux_prioritaires(self):
        item = AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(1, 19), ends_at=far(1, 20), priority=True, replace_hours=48
        )
        self.login(self.prof_alice)
        response = self.client.get(reverse("staff:agenda_move", args=["ouverture", item.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Déplacer les créneaux prioritaires")
        self.assertNotContains(response, "l&#x27;ouverture")
        response = self.client.get(reverse("staff:agenda_copy", args=["ouverture", item.pk]))
        self.assertContains(response, "Dupliquer les créneaux prioritaires")

    def test_boutons_categorie_couleur_et_rappel(self):
        booking = self.booking(self.alice, far(1, 14))
        self.login(self.prof_alice)
        response = self.client.get(reverse("staff:booking_detail", args=[booking.pk]))
        self.assertContains(response, "Catégorie, couleur et rappel")
        self.assertNotContains(response, "Catégorie et rappel<")

    def test_saisie_sans_agenda_gere(self):
        # Version 0.7.0-rc3 : un compte qui consulte des agendas sans en gérer aucun peut y saisir un rendez-vous
        # sur un créneau libre.
        self.login(make_user(Role.PROFESSOR, teacher=None, all_teachers=True))
        response = self.client.get(reverse("staff:booking_create"))
        self.assertEqual(response.status_code, 200)
        # Aucun agenda consulté encore ouvert : refus, avec le nom retenu (« agenda », pas « planning »).
        Teacher.objects.update(active=False)
        response = self.client.get(reverse("staff:booking_create"))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Aucun agenda que vous consultez", status_code=403)
        self.assertNotContains(response, "aucun planning", status_code=403)


class ScriptEtStyleDuMenuTests(SimpleTestCase):
    """Le menu est une amélioration progressive : un script qui range chaque liste de liens sous un bouton à menu
    accessible, une feuille qui garde les cibles de 44 pixels."""

    def test_script(self):
        script = (ROOT / "staff" / "static" / "staff" / "agenda.js").read_text(encoding="utf-8")
        self.assertIn("document.querySelectorAll('[data-more-actions]')", script)
        self.assertIn("data-menu-label", script)
        for needed in ("aria-expanded", "aria-controls", "data-fold-reminders", "'Escape'", "'Home'", "'End'",
                       "'ArrowDown'", "'ArrowUp'", "focusout", "maxHeight", "menu-toggle"):
            self.assertIn(needed, script)
        # Ouvrir l'un referme l'autre.
        self.assertIn("other.close(false)", script)

    def test_feuille(self):
        css = (ROOT / "staff" / "static" / "staff" / "staff.css").read_text(encoding="utf-8")
        rule = re.search(r"\.agenda-edit-link \{([^}]*)\}", css).group(1)
        self.assertIn("min-height:44px", rule)
        self.assertIn(".agenda-edit-menu.is-menu .agenda-edit-list", css)
        self.assertIn(".agenda-edit-menu:not(.is-menu)", css)
        self.assertNotIn("opens-right", css)
        # Sans script : les deux groupes l'un sous l'autre, sans boîte flexible en colonne qui se replie (Chromium
        # laissait un grand vide entre « Ajouter » et « Modifier »).
        rule = re.search(r"\.agenda-edit-menu:not\(\.is-menu\) \.agenda-edit-list \{([^}]*)\}", css).group(1)
        self.assertIn("display:block", rule)
        # Tablette en portrait : la semaine sur sa propre ligne, pour que « Nouveau rendez-vous » et les deux menus
        # tiennent sur la ligne des flèches (la barre gardait sinon trois lignes de commandes en 800 × 1280).
        block = css[css.index("@media(max-width:1199px)") :]
        block = block[: block.index("\n}\n")]
        self.assertIn(".agenda-toolbar .agenda-week-nav {\n    display:contents;", block)
        self.assertIn("order:-1;", block)
        # Lien commun d'une liste souligné (app.css) : le menu le retire avec une règle au moins aussi précise.
        self.assertIn(".agenda-toolbar .agenda-edit-entries li a.agenda-edit-link {\n  text-decoration:none;", css)


class EditMenuUnitTests(StaffTestCase):
    def test_vide_pour_un_lecteur(self):
        from core.permissions import PermissionSnapshot

        menu = agenda_edit.edit_menu(
            PermissionSnapshot(self.reader), [self.alice, self.bruno], None, FAR_MONDAY, FAR_MONDAY, "/gestion/agenda"
        )
        self.assertFalse(menu)
        self.assertIsNone(menu.entry("fermeture"))
