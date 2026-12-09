"""Demandes des familles dans la rubrique « Demandes des familles » (côté administration).

La famille envoie sa demande depuis son lien personnel (personal/tests/test_demande_donnees.py). Ici : la liste des
demandes à traiter en haut de la page, la demande et ses précisions sur la fiche de l'inscrit, « Marquer comme
traitée », le traitement d'elle-même d'une demande de copie par l'export, l'extrait qui reprend les demandes, et la
ligne de « À traiter », l'accueil de l'administration.
"""

import datetime as dt

from django.test import Client
from django.urls import reverse

from administration.tests.admin_helpers import login, messages_of
from administration.tests.test_rgpd_fiches import FicheTestCase
from administration.tests.test_rgpd_interface import EMAIL, url
from core import timeutils
from core.models import FamilyRequest, SecurityEvent, StaffUser
from core.services import family_requests
from core.tests.factories import make_user

Role = StaffUser.Role
Kind = FamilyRequest.Kind


class DemandesTestCase(FicheTestCase):
    def ask(self, kind=Kind.ACCESS, message="", booking=None, days_ago=0):
        created = timeutils.now() - dt.timedelta(days=days_ago)
        request, _ = family_requests.submit(booking or self.future, kind, message, now=created)
        return request

    def done(self, request, booking=None, client=None):
        return (client or self.client).post(
            url("rgpd_family_request_done", pk=(booking or self.past).pk, request_pk=request.pk)
        )


class ListeDesDemandesTests(DemandesTestCase):
    def test_rien_a_traiter(self):
        response = self.client.get(url("rgpd"))
        self.assertNotContains(response, "Demandes des familles à traiter")

    def test_demandes_en_attente_en_haut_de_la_page(self):
        self.ask(Kind.ERASURE, "Mon adresse secrète : 1 rue des Lilas")
        self.ask(Kind.ACCESS, booking=self.other, days_ago=40)
        response = self.client.get(url("rgpd"))
        self.assertContains(response, "Demandes des familles à traiter (2)")
        html = response.content.decode()
        # La plus ancienne d'abord, en retard (plus d'un mois).
        self.assertLess(html.index("Copie de ses données"), html.index("Effacement de ses données"))
        self.assertContains(response, "En retard")
        self.assertContains(response, f'href="{url("rgpd_family", pk=self.future.pk)}"')
        self.assertContains(response, "Secretnom Secretprenom")
        # Ni coordonnées ni précisions sur cette page (non inscrite au journal des consultations).
        self.assertNotContains(response, EMAIL)
        self.assertNotContains(response, "1 rue des Lilas")
        self.assertNotContains(response, "0611223344")



class AccueilATraiterTests(DemandesTestCase):
    """« À traiter » (accueil de l'administration) : une ligne pour les demandes en attente, sans nom ni coordonnée."""

    def test_une_demande(self):
        self.ask(Kind.ERASURE, "Mon adresse secrète : 1 rue des Lilas")
        response = self.client.get(reverse("administration:home"))
        deadline = timeutils.format_day(family_requests.answer_by(timeutils.now()))
        self.assertContains(
            response,
            "1\u00a0demande d'une famille sur ses données personnelles, envoyée depuis le lien personnel\u00a0: "
            f"réponse au plus tard le {deadline}.".replace("'", "&#x27;"),
        )
        self.assertContains(response, f'href="{url("rgpd")}#titre-demandes"')
        self.assertContains(response, "Voir les demandes")
        for secret in ("Secretnom", "Secretprenom", EMAIL, "1 rue des Lilas"):
            self.assertNotContains(response, secret)

    def test_plusieurs_demandes_dont_une_en_retard(self):
        self.ask(Kind.ERASURE)
        self.ask(Kind.ACCESS, booking=self.other, days_ago=40)
        response = self.client.get(reverse("administration:home"))
        self.assertContains(response, "2\u00a0demandes de familles sur leurs données personnelles")
        self.assertContains(response, "1\u00a0en retard (la plus ancienne attendait une réponse le ")

    def test_compte_dans_l_onglet(self):
        from administration import todo

        request = Client().get("/").wsgi_request
        request.user = self.admin
        before = todo.todo_count(request)
        self.ask(Kind.ERASURE)
        self.ask(Kind.ACCESS, booking=self.other)
        self.assertEqual(todo.todo_count(request), before + 2)
        self.assertEqual(sum(item.points for item in todo.todo_items(request)), before + 2)

    def test_pas_pour_un_administrateur_sans_toutes_les_coordonnees(self):
        self.ask(Kind.ERASURE)
        client = login(Client(), make_user(Role.ADMIN, contacts="none"))
        response = client.get(reverse("administration:home"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "données personnelles, envoyée")
        self.assertNotContains(response, "Voir les demandes")


class FicheTests(DemandesTestCase):
    def test_demande_et_precisions_sur_la_fiche(self):
        request = self.ask(Kind.RECTIFICATION, "Le prénom est <b>Léah</b>\nMerci")
        response = self.card()
        self.assertContains(response, "La famille a demandé&nbsp;: correction d&#x27;une information</strong>")
        self.assertContains(response, "Le prénom est &lt;b&gt;Léah&lt;/b&gt;<br>Merci")
        self.assertContains(response, "Ouvrez le rendez-vous concerné")
        self.assertContains(
            response, f'action="{url("rgpd_family_request_done", pk=self.past.pk, request_pk=request.pk)}"'
        )
        self.assertContains(response, "Marquer comme traitée")

    def test_conseil_selon_la_demande(self):
        self.ask(Kind.ACCESS)
        self.ask(Kind.ERASURE)
        response = self.card()
        self.assertContains(response, "la demande sera marquée comme traitée d'elle-même")
        self.assertContains(response, "la demande disparaîtra avec les données")

    def test_marquer_comme_traitee(self):
        request = self.ask(Kind.RECTIFICATION, "Le prénom est Léah")
        response = self.done(request)
        self.assertRedirects(response, url("rgpd_family", pk=self.past.pk), fetch_redirect_response=False)
        self.assertIn("Demande marquée comme traitée : correction d'une information.", messages_of(response))
        request.refresh_from_db()
        self.assertIsNotNone(request.handled_at)
        self.assertEqual((request.handled_by, request.message), (self.admin, ""))
        event = SecurityEvent.objects.get(kind="privacy_family_request_handled")
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail, {"booking": self.future.pk, "request_kind": "rectification"})
        page = self.card()
        self.assertNotContains(page, "Marquer comme traitée")
        self.assertContains(page, "Demandes déjà traitées")
        self.assertContains(page, f"par {self.admin.full_name}")
        # Deuxième clic : rien ne change, aucune nouvelle trace.
        self.done(request)
        self.assertEqual(SecurityEvent.objects.filter(kind="privacy_family_request_handled").count(), 1)

    def test_demande_d_une_autre_famille(self):
        request = self.ask(Kind.ACCESS, booking=self.other)
        self.assertEqual(self.done(request).status_code, 404)
        request.refresh_from_db()
        self.assertIsNone(request.handled_at)

    def test_reserve_aux_administrateurs_ayant_toutes_les_coordonnees_et_en_post(self):
        request = self.ask(Kind.ACCESS)
        self.assertEqual(
            self.client.get(url("rgpd_family_request_done", pk=self.past.pk, request_pk=request.pk)).status_code, 405
        )
        for role, contacts in ((Role.ADMIN, "own"), (Role.MANAGER, "all")):
            with self.subTest(role=role, contacts=contacts):
                client = login(Client(), make_user(role, contacts=contacts))
                self.assertEqual(self.done(request, client=client).status_code, 403)
        request.refresh_from_db()
        self.assertIsNone(request.handled_at)


class TraitementParLExportTests(DemandesTestCase):
    def test_l_export_traite_la_demande_de_copie(self):
        access = self.ask(Kind.ACCESS, "Merci de m'envoyer mes données")
        erasure = self.ask(Kind.ERASURE)
        response = self.export()
        self.assertEqual(response.status_code, 200)
        # L'extrait reprend les demandes telles qu'elles étaient au moment de l'export.
        demandes = response.context["data"]["demandes_de_la_famille"]
        self.assertEqual([item["demande"] for item in demandes], ["Copie de ses données", "Effacement de ses données"])
        self.assertEqual(demandes[0]["precisions"], "Merci de m'envoyer mes données")
        self.assertContains(response, "Demandes envoyées depuis le lien personnel")
        access.refresh_from_db()
        erasure.refresh_from_db()
        self.assertIsNotNone(access.handled_at)
        self.assertEqual((access.handled_by, access.message), (self.admin, ""))
        self.assertIsNone(erasure.handled_at)

    def test_l_anonymisation_supprime_les_demandes(self):
        self.ask(Kind.ERASURE, "Effacez tout")
        other = self.ask(Kind.ACCESS, booking=self.other)
        self.assertEqual(self.erase().status_code, 302)
        self.assertEqual(list(FamilyRequest.objects.all()), [other])
