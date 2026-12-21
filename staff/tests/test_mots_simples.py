"""Audit UTI-04 : des mots simples dans l'espace agents (et sur deux pages des familles).

« Honoré » devient « Venu », « RDV » devient « rendez-vous », « Révoquer » devient « Désactiver », le profil « DPO »
s'appelle « Délégué à la protection des données » ; « anonymiser » et « domaine » sont expliqués ; une famille dont le
lien ne marche pas lit quoi faire, puis comment joindre le conservatoire.
"""

from django.test import TestCase
from django.urls import reverse

from administration.views_blocklist import BlockedEmailForm
from core.models import Booking, BookingEvent, Profile
from staff.forms import BulkSearchForm


class LibellesTests(TestCase):
    def test_venu_et_desactivation(self):
        self.assertEqual(Booking.Status.ATTENDED.label, "Venu")
        self.assertEqual(BookingEvent.Action.LINK_REVOKED.label, "Désactivation du lien personnel")
        self.assertIn("nom et coordonnées effacés", BookingEvent.Action.ANONYMIZED.label)

    def test_profil_du_delegue_renomme_par_la_migration(self):
        self.assertEqual(Profile.objects.get(code="dpo").name, "Délégué à la protection des données")
        self.assertFalse(Profile.objects.filter(name="DPO").exists())

    def test_domaine_explique(self):
        self.assertIn("la partie après", str(BlockedEmailForm.base_fields["value"].help_text))
        self.assertIn("après «\u00a0@\u00a0»", str(BulkSearchForm.base_fields["domaine"].help_text))


class PagesDesFamillesTests(TestCase):
    def test_lien_inconnu(self):
        response = self.client.get(reverse("personal:open", kwargs={"token": "x" * 43}))
        page = response.content.decode()
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("révoqué", page)
        self.assertIn("Rouvrez le lien depuis votre e-mail", page)
        self.assertIn("Si cela ne marche toujours pas", page)

    def test_sans_session(self):
        response = self.client.get(reverse("personal:home"))
        page = response.content.decode()
        self.assertNotIn("cookies", page)
        self.assertIn("Si cela ne marche toujours pas", page)
