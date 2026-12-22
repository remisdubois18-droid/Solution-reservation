"""« Créer un compte » pour un professeur (audit UTI-03, chantier 23).

Avant : « Professeur associé (facultatif) » alors que le champ est obligatoire avec le profil Professeur, et rien ne
disait qu'un professeur absent de la liste s'ajoute dans « Professeurs » (son compte est créé en même temps).
"""

import re

from administration.tests.admin_helpers import AdminTestCase, login, url
from administration.tests.test_admin_users import account_data
from core.models import Profile, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role


def teacher_label(response):
    match = re.search(r'<label for="id_teacher">(.*?)</label>', response.content.decode(), re.S)
    return match.group(1)


class ProfesseurAssocieTests(AdminTestCase):
    def test_facultatif_masque_avec_le_profil_professeur(self):
        response = self.client.post(url("user_create"), account_data(role="professor", teacher=""))
        label = teacher_label(response)
        self.assertIn('data-optional-unless-role="professor" hidden', label)

    def test_facultatif_visible_pour_les_autres_profils(self):
        label = teacher_label(self.client.get(url("user_create")))  # profil Lecteur proposé par défaut
        self.assertIn('data-optional-unless-role="professor">(facultatif)', label)
        self.assertNotIn(" hidden", label)

    def test_message_d_erreur_et_lien_vers_ajouter_un_professeur(self):
        response = self.client.post(url("user_create"), account_data(role="professor", teacher=""))
        self.assertContains(response, "doit être associé à un professeur\u00a0: choisissez son agenda.")
        self.assertNotContains(response, "Nouveau professeur\u00a0?")  # la phrase reste dans la note du gabarit
        self.assertContains(response, 'href="%s">Ajoutez-le dans Professeurs</a>' % url("teacher_create"))
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_pas_de_lien_sans_le_droit_d_ajouter_un_professeur(self):
        # Comptes en Modification, professeurs en Lecture : il ne peut pas ajouter de professeur.
        profile = Profile.objects.create(
            code="comptes-seuls", name="Comptes seuls", bookings="read", availability="read", reports="none",
            teachers_admin="read", accounts_admin="write",
        )
        agent = make_user(Role.READER)
        agent.profile = profile
        agent.save()
        login(self.client, agent)
        page = self.client.get(url("user_create")).content.decode()
        self.assertNotIn(url("teacher_create"), page)
