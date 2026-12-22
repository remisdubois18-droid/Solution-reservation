"""Écrans et mots de l'espace agents (chantier 23 de l'audit du 21/12/2026).

- DES-04 : la note sous le menu et l'état vide de « À traiter » suivent les droits réels du profil (le DPO, sans agenda,
  ne se voit plus proposer de saisir un rendez-vous ni d'ajouter un professeur) ;
- DES-05 : « Annuler » est réservé à l'annulation d'un rendez-vous ou d'un envoi ; on sort d'un formulaire par
  « Revenir sans enregistrer », d'une fenêtre par « Fermer » ;
- DES-06 : tri « Plus ancien d'abord » / « Plus récent d'abord » ;
- DES-07 : une seule formule de résumé d'erreurs, pas de second titre sur Réservations, plus de lien « Réserver » dans
  l'en-tête (« Voir le site public » dans « Mon compte ») ;
- DES-10 : fiche d'un rendez-vous : actions sous le titre, historique en dernier ;
- UTI-02 : « Envoyer un nouveau lien à la famille » en un bouton, mêmes contrôles de droits et de débit ;
- UTI-04 : « Venu » au lieu de « Honoré », plus de « RDV », plus de « cookies » ni de « révoqué » côté familles ;
- UTI-06 : emplacement des boutons d'action de l'agenda sous la liste des jours (téléphone).
La page Profils (DES-03) : administration/tests/test_admin_droits_roles.py ; le formulaire d'un compte (UTI-03) :
administration/tests/test_admin_comptes_professeur_associe.py.
"""

import html
import re
from unittest import mock

from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink, Profile
from core.services import tokens
from core.templatetags.resco import error_summary_title
from core.tests.factories import make_user
from staff.forms import BookingFilterForm
from staff.tests.helpers import ActionTestCase, Role, StaffTestCase


def text_of(response):
    """Texte visible de la page (balises retirées, espaces resserrés, espaces insécables en espaces)."""
    page = response.content.decode()
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page)).replace("\u00a0", " ")
    return " ".join(page.split())


def menu_note(response):
    match = re.search(r'<div class="nav-note">(.*?)</div>', response.content.decode(), re.S)
    return " ".join(html.unescape(match.group(1)).replace("\u00a0", " ").split()) if match else None


class NoteDuMenuTests(StaffTestCase):
    """DES-04 : la note du menu décrit le profil réel, pas l'ancien rôle."""

    def setUp(self):
        super().setUp()
        self.dpo = make_user(Role.READER, contacts="all")
        self.dpo.profile = Profile.objects.get(code="dpo")
        self.dpo.save()

    def test_dpo_sans_agenda(self):
        self.login(self.dpo)
        note = menu_note(self.client.get("/gestion/administration/"))
        self.assertIn("Vous n'avez pas accès aux agendas.", note)
        self.assertIn("vous modifiez les données personnelles des familles", note)
        self.assertNotIn("créneau libre", note)

    def test_lecteur(self):
        self.login(self.reader)
        note = menu_note(self.client.get("/gestion/agenda"))
        self.assertIn("Vous consultez les agendas et pouvez enregistrer un rendez-vous sur un créneau libre.", note)
        self.assertIn("vous consultez les fiches des professeurs", note)  # profil Lecteur de départ (1.4.0)

    def test_gestionnaire(self):
        self.login(self.manager)
        note = menu_note(self.client.get("/gestion/agenda"))
        self.assertIn("Vous gérez les rendez-vous et les disponibilités des agendas qui vous sont confiés.", note)
        self.assertIn("les comptes des agents", note)
        self.assertNotIn("données personnelles", note)

    def test_administrateur(self):
        self.login(self.admin)
        self.assertEqual(
            menu_note(self.client.get("/gestion/agenda")),
            "Vous avez tous les droits : agendas, disponibilités et administration.",
        )

    def test_profil_personnalise_en_lecture(self):
        custom = Profile.objects.create(
            code="secretariat", name="Secrétariat", bookings="write", availability="read", reports="read"
        )
        agent = make_user(Role.MANAGER)
        agent.profile = custom
        agent.save()
        self.login(agent)
        note = menu_note(self.client.get("/gestion/agenda"))
        self.assertIn("Vous gérez les rendez-vous des agendas qui vous sont confiés.", note)
        self.assertNotIn("disponibilités", note)
        self.assertNotIn("Administration", note)

    def test_etat_vide_de_a_traiter_selon_les_droits(self):
        self.login(self.dpo)
        page = text_of(self.client.get("/gestion/administration/"))
        self.assertIn("Rien à traiter pour le moment.", page)
        self.assertNotIn("ajouter un professeur", page.lower())
        self.assertNotIn("Pour régler le site", page)
        self.assertIn("Ce que vos droits vous permettent", page)
        self.assertIn("Répondre à une demande d'effacement ou de copie des données", page)


class MotsDesBoutonsTests(ActionTestCase):
    """DES-05, DES-06, DES-07, DES-10, UTI-04 et UTI-06 sur les écrans des agents."""

    def setUp(self):
        super().setUp()
        self.b = self.future_booking(self.alice)
        self.login(self.prof_alice)

    def test_sortir_sans_enregistrer_n_est_plus_annuler(self):
        page = self.html(self.client.get(self.url("staff:agenda_duration", "rendez-vous", self.b.pk)))
        self.assertIn(">Revenir sans enregistrer</a>", page)
        self.assertNotIn(">Annuler</a>", page)
        fragment = self.html(self.client.get(self.url("staff:agenda_duration", "rendez-vous", self.b.pk, fragment=1)))
        self.assertIn('data-action="close-dialog">Fermer</button>', fragment)
        self.assertNotIn(">Annuler<", fragment)
        detail = self.html(self.client.get(self.detail_url(self.b)))
        self.assertIn("Annuler le rendez-vous", detail)  # le mot reste pour annuler un rendez-vous

    def test_tri_court(self):
        self.assertEqual(
            [label for _value, label in BookingFilterForm.SORT_CHOICES],
            ["Plus ancien d'abord", "Plus récent d'abord"],
        )

    def test_reservations_sans_second_titre(self):
        page = self.html(self.client.get(self.url("staff:bookings")))
        self.assertNotIn("Les réservations</h2>", page)
        self.assertIn("<h1>Réservations</h1>", page)

    def test_en_tete_sans_reserver_et_site_public_dans_mon_compte(self):
        page = self.html(self.client.get(self.url("staff:agenda")))
        header = page.split('<details class="account-menu">')[0]
        self.assertNotIn(">Réserver</a>", header)
        menu = page.split('<details class="account-menu">')[1].split("</details>")[0]
        self.assertIn("Voir le site public", menu)

    def test_une_seule_formule_de_resume_d_erreurs(self):
        self.assertEqual(error_summary_title(), "Le formulaire contient 1 erreur")
        self.assertEqual(error_summary_title([1, 2], []), "Le formulaire contient 2 erreurs")
        self.assertEqual(error_summary_title(3), "Le formulaire contient 3 erreurs")
        url = self.url("staff:agenda_duration", "rendez-vous", self.b.pk)
        page = text_of(self.client.post(url, {"fin": "", "version": self.b.version, "vu": "", "prevenir_vu": "1"}))
        self.assertRegex(page, r"Le formulaire contient \d+ erreurs?")
        self.assertNotIn("Un problème a été détecté", page)

    def test_fiche_actions_en_haut_historique_en_dernier(self):
        page = self.html(self.client.get(self.detail_url(self.b)))
        actions = page.index('class="button-row detail-actions')
        self.assertLess(page.index('id="detail-title"'), actions)
        self.assertLess(actions, page.index("<dl class=\"summary-list booking-summary\">"))
        self.assertLess(page.index("<dl class=\"summary-list booking-summary\">"), page.index("<h3>Historique</h3>"))

    def test_venu_au_lieu_de_honore(self):
        past = self.past_booking(self.alice)
        page = self.html(self.client.get(self.detail_url(past)))
        self.assertIn("Venu</button>", page)
        self.assertNotIn("Honoré", page)
        self.assertEqual(Booking.Status.ATTENDED.label, "Venu")

    def test_agenda_sans_rdv_et_emplacement_des_actions_sur_telephone(self):
        page = self.html(self.client.get(self.url("staff:agenda")))
        self.assertNotIn("RDV", page)
        self.assertIn("rendez-vous</small>", page)
        self.assertIn("data-agenda-actions-slot", page)
        self.assertLess(page.index('class="agenda-day-list"'), page.index("data-agenda-actions-slot"))


class NouveauLienEnUnBoutonTests(ActionTestCase):
    """UTI-02 : renvoyer un lien perdu en un bouton depuis la fiche ; désactiver sans envoyer en second."""

    def setUp(self):
        super().setUp()
        self.b = self.future_booking(self.alice)
        self.old_token = tokens.issue_link(self.b)
        self.login(self.prof_alice)

    def test_la_fiche_envoie_directement_un_nouveau_lien(self):
        page = self.html(self.client.get(self.detail_url(self.b)))
        form = re.search(
            r'<form method="post" action="%s[^"]*" class="button-row">(.*?)</form>'
            % re.escape(self.url("staff:booking_link", self.b.pk)),
            page,
            re.S,
        )
        self.assertIsNotNone(form)
        self.assertIn('name="nouveau_lien" value="on"', form.group(1))
        self.assertIn(f'name="version" value="{self.b.version}"', form.group(1))
        self.assertIn("Envoyer un nouveau lien à la famille", form.group(1))
        self.assertIn("Désactiver le lien sans en envoyer", form.group(1))
        self.assertIn("la famille a perdu son e-mail", page)
        self.assertNotIn("Révoquer", page)

    def test_un_clic_desactive_l_ancien_et_envoie_le_nouveau(self):
        response = self.post("staff:booking_link", self.b, nouveau_lien="on")
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertIsNone(tokens.resolve(self.old_token))
        self.assertEqual(PersonalLink.objects.filter(booking=self.b, revoked_at__isnull=True).count(), 1)
        mail = OutboundEmail.objects.get(booking=self.b, kind="family_new_link")
        self.assertEqual(mail.to_address, self.b.email)

    def test_desactiver_sans_envoyer(self):
        page = self.html(self.client.get(self.url("staff:booking_link", self.b.pk)))
        self.assertIn("La famille a perdu son e-mail", page)
        self.assertIn('name="nouveau_lien" value=""', page)
        response = self.post("staff:booking_link", self.b, nouveau_lien="")
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(tokens.resolve(self.old_token))
        self.assertFalse(PersonalLink.objects.filter(booking=self.b, revoked_at__isnull=True).exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=self.b, kind="family_new_link").exists())
        self.assertTrue(self.refresh(self.b).events.filter(action=BookingEvent.Action.LINK_REVOKED).exists())

    def test_memes_droits_qu_avant(self):
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            self.login(user)
            page = self.html(self.client.get(self.detail_url(self.b)))
            self.assertNotIn("Envoyer un nouveau lien à la famille", page)
            self.assertRefused(self.post("staff:booking_link", self.b, nouveau_lien="on"))
        self.assertIsNotNone(tokens.resolve(self.old_token))
        self.assertFalse(OutboundEmail.objects.filter(booking=self.b, kind="family_new_link").exists())

    def test_meme_limite_de_debit(self):
        with mock.patch.dict("staff.common.LIMITS", {"write": 0}):
            response = self.post("staff:booking_link", self.b, nouveau_lien="on")
        self.assertEqual(response.status_code, 429)
        self.assertIsNotNone(tokens.resolve(self.old_token))
        self.assertFalse(OutboundEmail.objects.filter(booking=self.b, kind="family_new_link").exists())


class MotsDesFamillesTests(StaffTestCase):
    """UTI-04 côté familles : pas de mot technique, et quoi faire ensuite."""

    def test_lien_personnel_necessaire(self):
        page = text_of(self.client.get("/rendez-vous/annuler/"))
        self.assertNotIn("cookies", page)
        self.assertIn("Rouvrez le lien de votre e-mail.", page)
        self.assertIn("Si cela ne marche toujours pas, adressez-vous directement au conservatoire.", page)

    def test_lien_inutilisable(self):
        page = text_of(self.client.get("/rendez-vous/inconnu-0000/"))
        self.assertNotIn("révoqué", page)
        self.assertIn("Rouvrez le lien de votre e-mail", page)
        self.assertIn("Si cela ne marche toujours pas, adressez-vous directement au conservatoire.", page)
