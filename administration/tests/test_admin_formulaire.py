"""Espace « Formulaire de réservation » de l'onglet Réglages (version 0.7.0-rc2, choix du propriétaire : « des espaces
bien dédiés, par exemple pour la création d'un formulaire, pas tout mélanger »).

Une action principale par ligne (« Modifier »), « Autres actions » sans script (« Retirer du formulaire » /
« Remettre dans le formulaire », « Supprimer cet instrument »), et la page « Changer l'ordre » (Monter / Descendre).
"""

import re

from django.test import Client

from administration.tests.admin_helpers import AdminTestCase, inspect, login, messages_of, url
from core.models import Instrument, SecurityEvent, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role
LISTS_ANCHOR = url("lists") + "#liste-instruments"
# « next » des boutons « Retirer / Remettre dans le formulaire » : la liste sans ancre (le message prend le focus).
LISTS = url("lists")


class FormSpaceTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.piano = Instrument.objects.create(name="Piano", position=2)
        self.chant = Instrument.objects.create(name="Chant", position=3, active=False)

    def names(self):
        return list(Instrument.objects.filter(retired=False).values_list("name", flat=True))

    def test_une_action_principale_par_ligne_et_autres_actions_sans_script(self):
        html = self.client.get(url("lists")).content.decode()
        rows = re.findall(r'<li class="item-row">.*?</details>', html, flags=re.S)
        self.assertEqual(len(rows), 3)
        for row in rows:
            visible = re.sub(r"<details.*?</details>", "", row, flags=re.S)
            self.assertEqual(visible.count('class="button'), 1, visible)  # « Modifier » seulement
            self.assertIn("<details class=\"more-actions\">", row)
            self.assertIn("Autres actions", row)
            self.assertIn("Supprimer cet instrument", row)
        self.assertIn("Retirer du formulaire", rows[0])  # Violon, proposé
        self.assertIn("Remettre dans le formulaire", rows[2])  # Chant, retiré
        self.assertIn('<span class="status-badge inactive">Retiré</span>', rows[2])
        self.assertIn('<span class="status-badge active">Proposé</span>', rows[0])
        # Plus de Monter / Descendre dans la liste : une page à part.
        self.assertNotIn("Monter", html)
        self.assertIn(f'href="{url("list_order", kind="instruments")}"', html)
        for old in ("Désactiver", "Réactiver", "Supprimer cette valeur", "Paramètres"):
            self.assertNotIn(old, html)

    def test_retirer_puis_remettre_dans_le_formulaire_revient_a_la_liste(self):
        toggle = url("list_item_toggle", kind="instruments", pk=self.piano.pk)
        response = self.client.post(toggle, {"next": LISTS, "active": "0"})
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        self.piano.refresh_from_db()
        self.assertFalse(self.piano.active)
        self.assertIn(
            "« Piano » est retiré du formulaire de réservation. Les rendez-vous déjà pris le gardent.",
            messages_of(response),
        )
        response = self.client.post(toggle, {"next": LISTS, "active": "1"})
        self.piano.refresh_from_db()
        self.assertTrue(self.piano.active)
        self.assertIn("« Piano » est remis dans le formulaire de réservation.", messages_of(response))

    def test_chaque_bouton_dit_l_etat_voulu(self):
        html = self.client.get(url("lists")).content.decode()
        forms = re.findall(r'<form method="post" action="[^"]*/activation">.*?</form>', html, flags=re.S)
        self.assertEqual(len(forms), 3)
        piano = next(form for form in forms if f"/{self.piano.pk}/activation" in form)
        chant = next(form for form in forms if f"/{self.chant.pk}/activation" in form)
        self.assertIn('<input type="hidden" name="active" value="0">', piano)  # proposé : « Retirer du formulaire »
        self.assertIn("Retirer du formulaire", piano)
        self.assertIn('<input type="hidden" name="active" value="1">', chant)  # retiré : « Remettre dans le formulaire »
        self.assertIn("Remettre dans le formulaire", chant)
        # Retour sans ancre : le message, en haut de page, reçoit le focus ; une ancre le ferait sortir de l'écran.
        for form in forms:
            self.assertIn(f'<input type="hidden" name="next" value="{LISTS}">', form)

    def test_sans_next_retour_sans_ancre(self):
        response = self.client.post(url("list_item_toggle", kind="instruments", pk=self.piano.pk), {"active": "0"})
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        response = self.client.post(url("list_item_toggle", kind="instruments", pk=self.piano.pk), {"active": "0"})
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)  # « déjà retiré » : un message aussi

    def test_retirer_deux_fois_ne_remet_pas_l_instrument(self):
        """Deux onglets, un collègue sur la même page, un double envoi : le second « Retirer » ne remet pas
        l'instrument dans le formulaire des familles, et le journal ne note qu'un changement."""
        toggle = url("list_item_toggle", kind="instruments", pk=self.piano.pk)
        self.client.post(toggle, {"next": LISTS, "active": "0"})
        response = self.client.post(toggle, {"next": LISTS, "active": "0"})
        self.assertRedirects(response, LISTS, fetch_redirect_response=False)
        self.piano.refresh_from_db()
        self.assertFalse(self.piano.active)
        self.assertEqual(messages_of(response)[-1:], ["« Piano » est déjà retiré du formulaire de réservation."])
        events = SecurityEvent.objects.filter(kind="admin_list_item_activation")
        self.assertEqual([event.detail["active"] for event in events], [False])

    def test_remettre_deux_fois_ne_retire_pas_l_instrument(self):
        toggle = url("list_item_toggle", kind="instruments", pk=self.chant.pk)
        self.client.post(toggle, {"next": LISTS, "active": "1"})
        response = self.client.post(toggle, {"next": LISTS, "active": "1"})
        self.chant.refresh_from_db()
        self.assertTrue(self.chant.active)
        self.assertEqual(messages_of(response)[-1:], ["« Chant » est déjà dans le formulaire de réservation."])
        events = SecurityEvent.objects.filter(kind="admin_list_item_activation")
        self.assertEqual([event.detail["active"] for event in events], [True])

    def test_page_changer_l_ordre(self):
        response = self.client.get(url("list_order", kind="instruments"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Changer l&#x27;ordre des instruments</h1>", html=True)
        html = response.content.decode()
        self.assertEqual(html.count(">Monter<"), 3)
        self.assertEqual(html.count(">Descendre<"), 3)
        page = inspect(response)
        self.assertTrue(all(form["csrf"] for form in page.forms if form["method"] == "post"))
        # Premier : « Monter » désactivé ; dernier : « Descendre » désactivé.
        self.assertRegex(html, r'value="up"><input type="hidden" name="next" value="[^"]+#ordre-%d">\s*<button[^>]*'
                         r"disabled" % self.instrument.pk)
        self.assertRegex(html, r'value="down"><input type="hidden" name="next" value="[^"]+#ordre-%d">\s*<button[^>]*'
                         r"disabled" % self.chant.pk)
        self.assertIn('<span class="status-badge inactive">Retiré</span>', html)  # l'état reste visible

    def test_monter_revient_sur_la_page_de_l_ordre_a_la_meme_ligne(self):
        here = url("list_order", kind="instruments") + f"#ordre-{self.chant.pk}"
        response = self.client.post(
            url("list_item_move", kind="instruments", pk=self.chant.pk), {"direction": "up", "next": here}
        )
        self.assertRedirects(response, here, fetch_redirect_response=False)
        self.assertEqual(self.names(), ["Violon", "Chant", "Piano"])
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_list_item_reordered").exists())

    def test_retour_hors_de_l_administration_refuse(self):
        response = self.client.post(
            url("list_item_move", kind="instruments", pk=self.chant.pk),
            {"direction": "up", "next": "https://ailleurs.example/"},
        )
        self.assertRedirects(response, LISTS_ANCHOR, fetch_redirect_response=False)

    def test_ordre_adresses_inconnues(self):
        self.assertEqual(self.client.get("/gestion/administration/listes/couleurs/ordre").status_code, 404)
        response = self.client.get("/gestion/administration/listes/classes/ordre")
        self.assertRedirects(response, url("lists"), fetch_redirect_response=False)  # ancienne liste : message
        self.assertEqual(self.client.post(url("list_order", kind="instruments")).status_code, 405)

    def test_fiche_d_un_instrument_et_suppression(self):
        page = self.client.get(url("list_item_edit", kind="instruments", pk=self.piano.pk))
        self.assertContains(page, "Retour au formulaire de réservation")
        self.assertContains(page, url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertContains(page, "Supprimer cet instrument")
        confirm = self.client.get(url("list_item_delete", kind="instruments", pk=self.piano.pk))
        self.assertContains(confirm, ">Supprimer cet instrument</button>")

    def test_reserve_aux_administrateurs(self):
        for role in (Role.READER,):  # version 1.4.0 : le gestionnaire a les réglages
            client = login(Client(), make_user(role, contacts="all"))
            with self.subTest(role=role):
                self.assertEqual(client.get(url("list_order", kind="instruments")).status_code, 403)
                response = client.post(url("list_item_move", kind="instruments", pk=self.chant.pk), {"direction": "up"})
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.names(), ["Violon", "Piano", "Chant"])
