"""Réglages → Textes du site (version 0.7.0-rc6) : réservés aux administrateurs qui ont le droit « Modifier les
textes du site », une case de la fiche de leur compte (Administration → Comptes).

Un texte enregistré s'affiche aussitôt, « Remettre le texte d'origine » annule, et chaque changement (texte ou droit)
est noté au journal.
"""

import html

from django.test import Client
from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, login, messages_of, url
from core import site_texts
from core.models import SecurityEvent, SiteText, StaffUser
from core.tests.factories import make_teacher, make_user, with_profile

Role = StaffUser.Role
NBSP = "\u00a0"


def guide_url(name):
    return reverse("administration:guide", kwargs={"name": name})


def help_url(name):
    return reverse("staff:guide", kwargs={"name": name})


def text_of(response):
    return html.unescape(response.content.decode())


def admin_account_data(account, **extra):
    """Envoi du formulaire « Identité et droits » d'un compte d'administrateur, sans rien changer d'autre."""
    return with_profile(
        {
            "email": account.email,
            "full_name": account.full_name,
            "role": "admin",
            "contacts_scope": "all",
            "all_teachers": "on",
            **extra,
        }
    )


class SansLeDroitTests(AdminTestCase):
    """Un administrateur sans le droit lit comment l'obtenir, et ne peut rien modifier."""

    def setUp(self):
        super().setUp()
        self.other_admin = make_user(role=Role.ADMIN, contacts="all")
        self.other = login(Client(), self.other_admin)

    def test_page_qui_explique_comment_obtenir_le_droit(self):
        response = self.other.get(url("site_texts"))
        self.assertEqual(response.status_code, 403)
        page = text_of(response)
        self.assertIn("Il faut le droit «\u00a0Modifier les textes du site\u00a0»", page)
        self.assertIn(f'href="{url("user_edit", pk=self.other_admin.pk)}"', page)  # lien vers sa fiche
        self.assertNotIn("resco-manage", page)
        self.assertNotIn("Réserver un créneau", page)  # aucun texte montré

    def test_aucune_modification_possible(self):
        for name, kwargs, data in (
            ("site_text_edit", {"key": "accueil.titre"}, {"text": "Pirate"}),
            ("site_text_reset", {"key": "accueil.titre"}, {}),
        ):
            with self.subTest(page=name):
                self.assertEqual(self.other.post(url(name, **kwargs), data).status_code, 403)
        self.assertFalse(SiteText.objects.exists())

    def test_s_attribuer_le_droit_dans_sa_fiche(self):
        """Le lien de la page mène à sa fiche ; la case cochée, la page des textes s'ouvre aussitôt."""
        page = text_of(self.other.get(url("user_edit", pk=self.other_admin.pk)))
        self.assertIn("Modifier les textes du site", page)
        self.assertIn('name="can_edit_texts"', page)
        response = self.other.post(
            url("user_edit", pk=self.other_admin.pk), admin_account_data(self.other_admin, can_edit_texts="on")
        )
        self.assertEqual(response.status_code, 302)
        self.other_admin.refresh_from_db()
        self.assertTrue(self.other_admin.can_edit_texts)
        self.assertEqual(self.other.get(url("site_texts")).status_code, 200)

    def test_un_compte_qui_n_est_plus_administrateur_perd_l_usage_du_droit(self):
        self.admin.role = Role.MANAGER
        self.admin.save(update_fields=["role"])
        self.assertEqual(self.client.get(url("site_texts")).status_code, 403)

    def test_reglages_et_que_voulez_vous_faire(self):
        page = text_of(self.other.get(url("settings")))
        self.assertIn("Textes du site", page)
        self.assertIn(
            "Il faut le droit «\u00a0Modifier les textes du site\u00a0», dans la fiche de votre compte.", page
        )
        page = text_of(self.other.get(url("tasks")))
        self.assertIn("Changer un titre ou une phrase d'une page, ou un e-mail envoyé aux familles", page)
        self.assertIn(f'href="{url("site_texts")}"', page)


class DroitDansLaFicheDuCompteTests(AdminTestCase):
    """Le droit se donne et se retire dans la fiche d'un compte d'administrateur, comme les autres droits."""

    def setUp(self):
        super().setUp()
        self.other_admin = make_user(role=Role.ADMIN, contacts="all")

    def save(self, account, **extra):
        return self.client.post(url("user_edit", pk=account.pk), admin_account_data(account, **extra))

    def test_donner_puis_retirer(self):
        self.assertEqual(self.save(self.other_admin, can_edit_texts="on").status_code, 302)
        self.other_admin.refresh_from_db()
        self.assertTrue(self.other_admin.can_edit_texts)
        event = SecurityEvent.objects.filter(kind="admin_rights_changed").latest("pk")
        self.assertEqual(event.detail["changes"], {"can_edit_texts": {"old": "non", "new": "oui"}})
        self.save(self.other_admin)  # case décochée
        self.other_admin.refresh_from_db()
        self.assertFalse(self.other_admin.can_edit_texts)
        page = text_of(self.client.get(url("security")))
        self.assertIn(f"Modifier les textes du site{NBSP}: non → oui", page)
        self.assertIn(f"Modifier les textes du site{NBSP}: oui → non", page)

    def test_reserve_aux_administrateurs(self):
        manager = make_user(role=Role.MANAGER)
        data = {
            "email": manager.email,
            "full_name": manager.full_name,
            "role": "manager",
            "contacts_scope": "none",
            "all_teachers": "on",
            "can_edit_texts": "on",
        }
        data = with_profile(data)
        self.assertEqual(self.client.post(url("user_edit", pk=manager.pk), data).status_code, 302)
        manager.refresh_from_db()
        self.assertFalse(manager.can_edit_texts)
        # Un administrateur qui devient gestionnaire perd le droit (pas de réglage « fantôme »).
        self.save(self.other_admin, can_edit_texts="on")
        data.update(email=self.other_admin.email, full_name=self.other_admin.full_name)
        self.client.post(url("user_edit", pk=self.other_admin.pk), data)
        self.other_admin.refresh_from_db()
        self.assertEqual((self.other_admin.role, self.other_admin.can_edit_texts), (Role.MANAGER, False))

    def test_nouveau_compte_sans_le_droit_par_defaut(self):
        page = text_of(self.client.get(url("user_create")))
        self.assertIn('name="can_edit_texts"', page)
        self.assertNotIn('name="can_edit_texts" checked', page)


class ListeDesTextesTests(AdminTestCase):
    def test_textes_ranges_par_page(self):
        page = text_of(self.client.get(url("site_texts")))
        for _place, title, texts in site_texts.by_place():
            self.assertIn(title, page)
            for definition in texts:
                self.assertIn(url("site_text_edit", key=definition.key), page)
        self.assertIn("Tous les textes sont ceux d'origine", page)
        self.assertIn("Réserver un créneau", page)
        self.assertIn("Texte d'origine", page)

    def test_texte_modifie_avec_sa_date_et_son_auteur(self):
        SiteText.objects.create(key="accueil.titre", text="Prendre rendez-vous", updated_by=self.admin)
        page = text_of(self.client.get(url("site_texts")))
        self.assertIn("1 texte modifié", page)
        self.assertIn("Prendre rendez-vous", page)
        self.assertIn(f"par {self.admin.full_name}", page)

    def test_lien_dans_le_menu_des_reglages(self):
        response = self.client.get(url("site_texts"))
        self.assertContains(response, f'href="{url("site_texts")}" aria-current="page">Textes du site</a>')
        response = self.client.get(url("settings_subject", subject="reservation"))
        self.assertContains(response, f'href="{url("site_texts")}">Textes du site</a>')

    def test_reglages_compte_les_textes_modifies(self):
        self.assertIn("Tous les textes sont ceux d'origine", text_of(self.client.get(url("settings"))))
        SiteText.objects.create(key="accueil.titre", text="Prendre rendez-vous")
        SiteText.objects.create(key="ancienne.cle", text="ignoré")  # texte retiré d'une version : ne compte pas
        self.assertIn(f"1{NBSP}texte modifié", text_of(self.client.get(url("settings"))))


class ModifierUnTexteTests(AdminTestCase):
    def edit(self, key, text):
        return self.client.post(url("site_text_edit", key=key), {"text": text})

    def test_page_de_modification(self):
        page = text_of(self.client.get(url("site_text_edit", key="emails.rappel.objet")))
        self.assertIn("E-mail de rappel", page)
        self.assertIn("Rappel : rendez-vous le {date} à {heure}", page)
        self.assertIn("{date}", page)
        self.assertIn("le jour du rendez-vous", page)
        self.assertNotIn("Remettre le texte d'origine</button>", page)  # rien à remettre

    def test_enregistrer_affiche_aussitot_et_note_au_journal(self):
        response = self.edit("accueil.titre", "  Prendre   rendez-vous ")
        self.assertRedirects(response, url("site_texts") + "#textes-accueil", fetch_redirect_response=False)
        row = SiteText.objects.get(key="accueil.titre")
        self.assertEqual(row.text, "Prendre rendez-vous")
        self.assertEqual(row.updated_by, self.admin)
        self.assertEqual(row.updated_by_name, self.admin.full_name)
        event = SecurityEvent.objects.get(kind="admin_site_text_updated")
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["site_text"], "Page d'accueil (choix du professeur) · Titre de la page")
        self.assertEqual(
            event.detail["changes"], {"text": {"old": "Réserver un créneau", "new": "Prendre rendez-vous"}}
        )
        public = Client().get(reverse("public:home"))
        self.assertContains(public, "<h1>Prendre rendez-vous</h1>", html=True)

    def test_message_de_confirmation(self):
        response = self.edit("accueil.titre", "Prendre rendez-vous")
        messages = messages_of(self.client.get(response["Location"]))
        self.assertTrue(any("texte enregistré, il s'affiche aussitôt" in message for message in messages), messages)

    def test_meme_texte_rien_n_est_enregistre(self):
        response = self.edit("accueil.titre", "Réserver un créneau")
        self.assertIn("Aucun changement", " ".join(messages_of(self.client.get(response["Location"]))))
        self.assertFalse(SiteText.objects.exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_site_text_updated").exists())

    def test_retaper_le_texte_d_origine_ne_garde_aucune_ligne(self):
        self.edit("accueil.titre", "Prendre rendez-vous")
        self.edit("accueil.titre", "Réserver un créneau")
        self.assertFalse(SiteText.objects.exists())
        self.assertEqual(SecurityEvent.objects.filter(kind="admin_site_text_updated").count(), 2)

    def test_texte_obligatoire(self):
        for value in ("   ", ""):
            with self.subTest(value=value):
                response = self.edit("accueil.titre", value)
                self.assertEqual(response.status_code, 200)
                self.assertIn("Écrivez un texte", text_of(response))
                self.assertIn("Erreur", text_of(response))
                self.assertFalse(SiteText.objects.exists())
        # « (facultatif) » seulement pour le message d'information, qui peut rester vide.
        self.assertNotContains(self.client.get(url("site_text_edit", key="emails.rappel.objet")), "(facultatif)")
        self.assertContains(self.client.get(url("site_text_edit", key="accueil.annonce")), "(facultatif)")

    def test_message_d_information_facultatif(self):
        self.edit("accueil.annonce", "Fermé pendant les vacances de Noël.")
        self.assertEqual(SiteText.objects.get(key="accueil.annonce").text, "Fermé pendant les vacances de Noël.")
        self.edit("accueil.annonce", "")
        self.assertFalse(SiteText.objects.exists())  # vide = texte d'origine : rien n'est affiché

    def test_variable_inconnue_refusee(self):
        response = self.edit("emails.rappel.objet", "Rappel pour {eleve} le {date}")
        page = text_of(response)
        self.assertIn("{eleve}", page)
        self.assertIn("inconnu dans ce texte", page)
        self.assertIn("Vous pouvez utiliser", page)
        self.assertFalse(SiteText.objects.exists())

    def test_trop_long(self):
        response = self.edit("accueil.titre", "x" * 151)
        self.assertIn("Écrivez 150 caractères au plus", text_of(response))

    def test_cle_inconnue(self):
        self.assertEqual(self.client.get(url("site_text_edit", key="inconnu")).status_code, 404)
        self.assertEqual(self.client.post(url("site_text_reset", key="inconnu")).status_code, 404)


class RemettreLeTexteDOrigineTests(AdminTestCase):
    def test_remettre(self):
        SiteText.objects.create(key="accueil.titre", text="Prendre rendez-vous", updated_by=self.admin)
        page = text_of(self.client.get(url("site_text_edit", key="accueil.titre")))
        self.assertIn("Remettre le texte d'origine", page)
        self.assertIn(f"par {self.admin.full_name}", page)
        response = self.client.post(url("site_text_reset", key="accueil.titre"))
        self.assertRedirects(response, url("site_texts") + "#textes-accueil", fetch_redirect_response=False)
        self.assertFalse(SiteText.objects.exists())
        event = SecurityEvent.objects.get(kind="admin_site_text_reset")
        self.assertEqual(
            event.detail["changes"], {"text": {"old": "Prendre rendez-vous", "new": "Réserver un créneau"}}
        )
        self.assertContains(Client().get(reverse("public:home")), "<h1>Réserver un créneau</h1>", html=True)

    def test_deja_d_origine(self):
        response = self.client.post(url("site_text_reset", key="accueil.titre"), follow=True)
        self.assertTrue(any("déjà le texte d'origine" in message for message in messages_of(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_site_text_reset").exists())


class JournalTests(AdminTestCase):
    def test_changement_lisible_dans_le_journal(self):
        self.client.post(url("site_text_edit", key="accueil.titre"), {"text": "Prendre rendez-vous"})
        page = text_of(self.client.get(url("security")))
        self.assertIn("Texte du site modifié", page)
        self.assertIn(f"Texte{NBSP}: Page d'accueil (choix du professeur) · Titre de la page", page)
        self.assertIn(f"Texte affiché{NBSP}: Réserver un créneau → Prendre rendez-vous", page)


class GuidesTests(AdminTestCase):
    def test_guides_lisibles_depuis_que_voulez_vous_faire(self):
        # Chantier 20 (UTI-01) : les tâches du groupe « Aide » mènent aux guides en page lisible (staff/aide.py).
        page = text_of(self.client.get(url("tasks")))
        self.assertIn("Aide", page)
        for name in ("administrateur", "gestionnaire", "professeur", "famille"):
            with self.subTest(guide=name):
                self.assertIn(help_url(name), page)
                response = self.client.get(help_url(name))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
                self.assertIn('class="guide-body prose"', response.content.decode())

    def test_ancienne_adresse_renvoie_vers_l_aide(self):
        for name in ("administrateur", "famille"):
            with self.subTest(guide=name):
                self.assertRedirects(self.client.get(guide_url(name)), help_url(name))

    def test_guide_de_l_administrateur_explique_les_textes_du_site(self):
        content = text_of(self.client.get(help_url("administrateur")))
        self.assertIn("Textes du site", content)
        self.assertIn("Modifier les textes du site", content)
        self.assertNotIn("resco-manage textes", content)

    def test_guide_inconnu_et_autres_roles(self):
        self.assertEqual(self.client.get("/gestion/administration/guides/..%2Fsettings").status_code, 404)
        self.assertEqual(self.client.get(guide_url("inconnu")).status_code, 404)
        # Le guide de l'administrateur reste réservé à qui entre dans l'administration ; pas le professeur (404,
        # comme un guide inconnu). Les autres guides lui sont ouverts depuis « Mon compte » → « Aide ».
        professor = login(Client(), make_user(role=Role.PROFESSOR, teacher=make_teacher("Guide")))
        self.assertEqual(professor.get(guide_url("administrateur"), follow=True).status_code, 404)
        self.assertEqual(professor.get(help_url("professeur")).status_code, 200)
