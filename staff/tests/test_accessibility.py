"""Contrôles d'accessibilité automatisables sur le HTML produit (RGAA / WCAG 2.2 AA, ENF-07).

Ces contrôles ne remplacent pas un audit humain : ils empêchent les régressions simples
(champ sans libellé, titre manquant, identifiants en double, tableau sans légende…).
"""

import datetime as dt
from html.parser import HTMLParser

from core import timeutils
from core.models import Teacher
from staff.tests.helpers import StaffTestCase

VOID = {"input", "br", "hr", "img", "meta", "link", "source", "area", "base", "col", "embed", "wbr"}


class PageAnalysis(HTMLParser):
    """Relève ce qu'il faut pour contrôler la structure d'une page."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.label_targets = set()
        self.controls = []
        self.headings = []
        self.named = []  # (balise, nom accessible) des liens et boutons
        self.tables = []
        self.references = []  # identifiants cités par aria-describedby / aria-labelledby / href="#…"
        self.lang = None
        self.in_title = False
        self.title = ""
        self._stack = []
        self.label_depth = 0
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.lang = attrs.get("lang")
        if tag == "title":
            self.in_title = True
        if "id" in attrs:
            self.ids.append(attrs["id"])
        for key in ("aria-describedby", "aria-labelledby"):
            if key in attrs:
                self.references.extend(attrs[key].split())
        if tag == "a" and attrs.get("href", "").startswith("#") and len(attrs["href"]) > 1:
            self.references.append(attrs["href"][1:])
        if tag == "label":
            self.label_depth += 1
            if "for" in attrs:
                self.label_targets.add(attrs["for"])
        if tag in ("input", "select", "textarea"):
            if attrs.get("type") not in ("hidden", "submit", "button"):
                # Un champ placé DANS un <label> est lui aussi correctement nommé (libellé implicite).
                attrs["_in_label"] = self.label_depth > 0
                self.controls.append((tag, attrs))
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.headings.append(int(tag[1]))
        if tag == "table":
            self.tables.append({"caption": False, "th": 0, "th_scope": 0})
        if tag == "caption" and self.tables:
            self.tables[-1]["caption"] = True
        if tag == "th" and self.tables:
            self.tables[-1]["th"] += 1
            self.tables[-1]["th_scope"] += "scope" in attrs
        if tag in ("a", "button"):
            self._stack.append([tag, attrs.get("aria-label") or attrs.get("title") or "", attrs])

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "label":
            self.label_depth -= 1
        if tag in ("a", "button") and self._stack:
            _tag, name, attrs = self._stack.pop()
            self.named.append((tag, name.strip(), attrs))

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self._stack and data.strip():
            self._stack[-1][1] = (self._stack[-1][1] + " " + data).strip()


class BalancedTags(HTMLParser):
    """Vérifie que chaque balise ouverte est refermée dans le bon ordre."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.problems = []
        self.feed(html)
        self.close()
        if self.stack:
            self.problems.append(f"balises non fermées : {self.stack}")

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.problems.append(f"</{tag}> inattendu, ouvertes : {self.stack[-3:]}")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()


class AccessibilityTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(class_name="Cycle 1")
        self.past = self.past_booking(self.bruno)
        self.day = timeutils.to_local(self.b.starts_at).date()
        self.monday = timeutils.monday_of(self.day).isoformat()
        self.login(self.admin)

    def full_pages(self):
        day = self.day.isoformat()
        return [
            self.url("staff:agenda", semaine=self.monday, prof=""),
            self.url("staff:agenda", semaine=self.monday, prof="", vue="liste"),
            self.url("staff:agenda", semaine="2035-06-04"),
            self.url("staff:agenda", semaine="n'importe quoi"),
            self.url("staff:bookings", du="", au=""),
            self.url("staff:bookings", du="2035-13-01"),
            self.url("staff:booking_detail", self.b.pk),
            self.url("staff:booking_detail", self.past.pk),
            self.url("staff:booking_edit", self.b.pk),
            self.url("staff:booking_move", self.b.pk, jour=day),
            self.url("staff:booking_move", self.b.pk, jour="2035-01-01"),
            self.url("staff:booking_cancel", self.b.pk),
            self.url("staff:booking_link", self.b.pk),
            self.url("staff:booking_create"),
            self.url("staff:booking_create", prof=self.alice.pk, jour=day),
            self.url("staff:notifications"),
        ]

    def analyse(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return PageAnalysis(response.content.decode())

    def test_langue_titre_et_un_seul_h1(self):
        for url in self.full_pages():
            page = self.analyse(url)
            self.assertEqual(page.lang, "fr", url)
            self.assertTrue(page.title.strip(), url)
            self.assertEqual(page.headings.count(1), 1, url)

    def test_titres_hierarchises(self):
        for url in self.full_pages():
            previous = 0
            for level in self.analyse(url).headings:
                self.assertLessEqual(level, previous + 1, f"{url} : saut de niveau de titre {previous} -> {level}")
                previous = level

    def test_chaque_champ_a_un_libelle(self):
        for url in self.full_pages():
            page = self.analyse(url)
            for tag, attrs in page.controls:
                named = (
                    attrs.get("id") in page.label_targets
                    or attrs["_in_label"]
                    or attrs.get("aria-label")
                    or attrs.get("aria-labelledby")
                )
                self.assertTrue(named, f"{url} : champ sans libellé {attrs}")

    def test_identifiants_uniques(self):
        for url in self.full_pages():
            ids = self.analyse(url).ids
            self.assertEqual(
                len(ids), len(set(ids)), f"{url} : identifiants en double {sorted(i for i in ids if ids.count(i) > 1)}"
            )

    def test_references_vers_des_elements_existants(self):
        for url in self.full_pages():
            page = self.analyse(url)
            ids = set(page.ids)
            for ref in page.references:
                self.assertIn(ref, ids, f"{url} : référence vers #{ref} introuvable")

    def test_liens_et_boutons_ont_un_nom(self):
        for url in self.full_pages():
            for tag, name, attrs in self.analyse(url).named:
                self.assertTrue(name, f"{url} : <{tag}> sans nom accessible {attrs}")

    def test_tableaux_avec_legende_et_en_tetes_de_colonnes(self):
        self.booking(self.alice, timeutils.now() + dt.timedelta(days=1))
        page = self.analyse(self.url("staff:bookings", du="", au=""))
        self.assertEqual(len(page.tables), 1)
        table = page.tables[0]
        self.assertTrue(table["caption"])
        self.assertGreater(table["th"], 0)
        self.assertEqual(table["th"], table["th_scope"])

    def test_zone_de_contenu_et_lien_d_evitement(self):
        page = self.analyse(self.url("staff:agenda"))
        self.assertIn("main-content", page.ids)

    def test_erreurs_liees_aux_champs_et_resume_en_tete(self):
        response = self.client.post(
            self.url("staff:booking_edit", self.b.pk),
            {
                "version": self.b.version,
                "student_last_name": "",
                "student_first_name": "",
                "instrument": "",
                "email": "x",
            },
        )
        page = PageAnalysis(response.content.decode())
        self.assertIn("error-summary", page.ids)
        self.assertEqual(page.headings.count(1), 1)
        html = response.content.decode()
        self.assertIn("data-focus-on-load", html)
        self.assertIn('aria-invalid="true"', html)
        # Le résumé des erreurs vient avant le formulaire.
        self.assertLess(html.index('id="error-summary"'), html.index('<form class="panel'))
        # Chaque lien du résumé pointe vers un champ existant.
        for ref in page.references:
            self.assertIn(ref, set(page.ids))
        self.assertIn("Erreur", response.content.decode().split("id_student_last_name_error")[0] or "Erreur")

    def test_aria_current_sur_la_navigation_et_le_choix_de_vue(self):
        html = self.client.get(self.url("staff:agenda", vue="liste")).content.decode()
        self.assertIn('aria-current="page"', html)
        self.assertIn('aria-current="true">Liste', html)
        html = self.client.get(self.url("staff:bookings")).content.decode()
        self.assertRegex(html, r'href="/gestion/reservations" class="active" aria-current="page"')

    def test_pas_d_information_par_la_seule_couleur(self):
        """Chaque statut est écrit en toutes lettres à côté de sa pastille ; l'annulation a aussi un trait pointillé."""
        cancelled = self.booking(
            self.alice, timeutils.aware(self.day + dt.timedelta(days=1), dt.time(10, 0)), status="cancelled"
        )
        html = self.client.get(self.url("staff:agenda", semaine=self.monday, prof="", annules="1")).content.decode()
        for label in ("À venir", "Annulé"):
            self.assertIn(f">{label}<", html)
        self.assertIn("is-cancelled", html)
        self.assertIn("Alice Martin", html)  # le professeur est nommé, pas seulement coloré
        del cancelled

    def test_fragment_de_dialogue_accessible(self):
        response = self.client.get(self.url("staff:booking_detail", self.b.pk, fragment="1"))
        html = response.content.decode()
        page = PageAnalysis(html)
        self.assertEqual(page.headings[0], 2)
        self.assertIn("booking-dialog-title", page.ids)
        self.assertIn('aria-label="Fermer la fenêtre"', html)
        for tag, name, attrs in page.named:
            self.assertTrue(name, attrs)
        # La boîte de dialogue de l'agenda porte un nom.
        agenda = self.client.get(self.url("staff:agenda")).content.decode()
        self.assertIn('<dialog id="app-dialog" data-type="booking" aria-label="Détail du rendez-vous">', agenda)

    def test_balises_equilibrees(self):
        """Le HTML produit est bien formé : chaque balise ouverte est refermée."""
        urls = self.full_pages() + [
            self.url("staff:booking_detail", self.b.pk, fragment="1"),
            self.url("staff:agenda", semaine=self.monday, prof="", annules="1"),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(BalancedTags(response.content.decode()).problems, [], url)

    def test_pages_de_refus_bien_formees(self):
        self.login(self.reader)
        # Version 0.7.0-rc3 : le lecteur peut saisir un rendez-vous ; la page de saisie n'est refusée que si aucun
        # agenda consulté n'est ouvert.
        responses = [self.client.get(self.url("staff:booking_edit", self.b.pk))]
        Teacher.objects.update(active=False)
        responses.append(self.client.get(self.url("staff:booking_create")))
        for response in responses:
            self.assertEqual(response.status_code, 403)
            self.assertEqual(BalancedTags(response.content.decode()).problems, [])

    def test_aucune_variable_de_gabarit_manquante(self):
        """Une faute de frappe dans un gabarit afficherait du vide sans erreur : on la rend visible."""
        import copy

        from django.conf import settings
        from django.test import override_settings

        templates = copy.deepcopy(settings.TEMPLATES)
        templates[0]["OPTIONS"]["string_if_invalid"] = "<<VARIABLE-MANQUANTE:%s>>"
        urls = self.full_pages() + [self.url("staff:booking_detail", self.b.pk, fragment="1")]
        with override_settings(TEMPLATES=templates):
            for url in urls:
                response = self.client.get(url)
                self.assertNotIn("VARIABLE-MANQUANTE", response.content.decode(), url)
