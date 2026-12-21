"""Audit DES-04 : la note sous le menu de l'espace agents et l'état vide de « À traiter » suivent les droits du PROFIL,
pas le rôle recopié.

Avant la correction, le DPO (rôle recopié « Lecteur », aucun agenda) lisait « Consultation, et saisie d'un rendez-vous
sur un créneau libre » et, sur « À traiter » vide, « Pour régler le site, ajouter un professeur ou aider un agent ».
"""

import html
import re

from django.test import Client

from administration.tests.admin_helpers import AdminTestCase, login, url
from administration.tests.test_profils_cinq import make_dpo
from core.models import Profile, SiteSettings, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role


def note_of(response):
    page = response.content.decode()
    match = re.search(r'<div class="nav-note">(.*?)</div>', page, re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).split()) if match else None


class MenuNoteTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(contact_email="contact@example.fr")

    def test_dpo(self):
        client = login(Client(), make_dpo())
        response = client.get(url("home"))
        note = note_of(response)
        self.assertNotIn("créneau libre", note)
        self.assertIn("Vous n'avez accès ni aux agendas ni aux rendez-vous.", note)
        self.assertIn("vous gérez les données personnelles des familles", note)
        self.assertNotIn("réglages", note)

    def test_dpo_a_traiter_vide_selon_ses_droits(self):
        client = login(Client(), make_dpo())
        response = client.get(url("home"))
        self.assertEqual(response.context["items"], [])
        page = html.unescape(response.content.decode())
        self.assertIn("Rien à traiter pour le moment.", page)
        self.assertNotIn("aider un agent", page)
        self.assertNotIn("ajouter un professeur", page)
        self.assertIn("les demandes des familles sur leurs données personnelles", page)
        self.assertNotIn("e-mails en échec", page)
        self.assertNotIn("comptes bloqués", page)

    def test_administrateur(self):
        response = self.client.get(url("home"))
        self.assertEqual(note_of(response), "Vous avez tous les droits : tous les agendas et toute l'administration.")

    def test_lecteur_inchange_et_fiches_en_lecture(self):
        client = login(Client(), make_user(Role.READER))
        note = note_of(client.get("/gestion/agenda/"))
        self.assertIn("Consultation, et saisie d'un rendez-vous sur un créneau libre.", note)
        self.assertIn("Dans l'administration, vous consultez les fiches des professeurs.", note)

    def test_profil_personnalise(self):
        """Un « secrétariat » : rendez-vous en lecture, disponibilités en modification, réglages en lecture."""
        profile = Profile.objects.create(
            code="secretariat",
            name="Secrétariat",
            bookings="read",
            availability="write",
            reports="none",
            settings_admin="read",
        )
        account = make_user(Role.READER)
        account.apply_profile(profile)
        account.save()
        note = note_of(login(Client(), account).get("/gestion/agenda/"))
        self.assertIn("Vous modifiez aussi les disponibilités des agendas qui vous sont confiés.", note)
        self.assertIn("Dans l'administration, vous consultez les réglages du site.", note)
        self.assertNotIn("vous gérez", note)
