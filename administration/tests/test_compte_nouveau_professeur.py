"""Audit UTI-03 : créer depuis « Comptes » le compte d'un professeur qui n'existe pas encore ne mène plus à une impasse.

- « Professeur associé » ne dit plus « (facultatif) » quand le profil choisi est Professeur (le script le masque ou le
  remet quand on change de profil ; sans script, la page l'affiche selon le profil envoyé).
- Sous le champ, et dans le message d'erreur : « Nouveau professeur ? Ajoutez-le dans Professeurs : son compte sera créé
  en même temps », avec le lien vers « Ajouter un professeur » pour qui peut l'ouvrir.
"""

import html
import re

from django.test import Client

from administration.tests.admin_helpers import AdminTestCase, login, url
from administration.tests.test_admin_users import account_data
from core.models import Profile, StaffUser
from core.tests.factories import make_user

Role = StaffUser.Role


def optional_marker(page):
    """Classe du « (facultatif) » de « Professeur associé »."""
    label = re.search(r'<label for="id_teacher">.*?</label>', page, re.S).group(0)
    match = re.search(r'<span class="(optional[^"]*)"[^>]*>\(facultatif\)</span>', label)
    return match.group(1) if match else None


class NouveauProfesseurTests(AdminTestCase):
    def test_lecteur_facultatif_visible(self):
        page = self.client.get(url("user_create")).content.decode()
        self.assertEqual(optional_marker(page), "optional")  # profil Lecteur proposé par défaut
        self.assertIn('data-visible-for="reader manager admin"', page)

    def test_profil_professeur_sans_facultatif_et_avec_le_chemin(self):
        professor = Profile.objects.get(code="professor")
        response = self.client.post(url("user_create"), account_data(role=None, contacts_scope=None, profile=str(professor.pk)))
        self.assertEqual(response.status_code, 200)
        page = html.unescape(response.content.decode())
        self.assertEqual(optional_marker(page), "optional hidden")
        self.assertIn(
            "Nouveau professeur\u00a0? Ajoutez-le dans Professeurs\u00a0: son compte sera créé en même temps.", page
        )
        self.assertIn(f'<a href="{url("teacher_create")}">Ajoutez-le dans Professeurs</a>', page)
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_lien_seulement_pour_qui_peut_ajouter_un_professeur(self):
        profile = Profile.objects.create(
            code="comptes-seuls", name="Comptes seuls", bookings="read", accounts_admin="write"
        )
        account = make_user(Role.READER)
        account.apply_profile(profile)
        account.save()
        page = login(Client(), account).get(url("user_create")).content.decode()
        self.assertNotIn(url("teacher_create"), page)
