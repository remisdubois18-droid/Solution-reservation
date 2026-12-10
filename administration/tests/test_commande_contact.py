"""Commande « contact » : coordonnées du conservatoire demandées par l'assistant d'installation (deploy/assistant.sh)."""

from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from administration.views_journal import detail_lines
from core.models import SecurityEvent, SiteSettings


def contact(*args):
    out = StringIO()
    call_command("contact", *args, stdout=out)
    return out.getvalue().splitlines()


class CommandeContactTests(TestCase):
    def test_affiche_sans_rien_changer(self):
        self.assertEqual(contact(), ["email=", "telephone="])
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_settings_updated").exists())

    def test_enregistre_et_note_au_journal(self):
        lignes = contact("--email", " accueil@conservatoire.fr ", "--telephone", "04  70 00 00 00")
        self.assertEqual(lignes, ["email=accueil@conservatoire.fr", "telephone=04 70 00 00 00"])
        site = SiteSettings.load()
        self.assertEqual(site.contact_email, "accueil@conservatoire.fr")
        self.assertTrue(site.has_contact)
        event = SecurityEvent.objects.get(kind="admin_settings_updated")
        self.assertEqual(event.detail["changes"]["contact_phone"], {"old": "", "new": "04 70 00 00 00"})
        self.assertIn("Origine : commande lancée sur le serveur", detail_lines(event.detail, {}))

    def test_option_absente_gardee_option_vide_retiree(self):
        contact("--email", "accueil@conservatoire.fr", "--telephone", "04 70 00 00 00")
        self.assertEqual(
            contact("--telephone", "04 70 11 11 11"), ["email=accueil@conservatoire.fr", "telephone=04 70 11 11 11"]
        )
        self.assertEqual(contact("--email", ""), ["email=", "telephone=04 70 11 11 11"])

    def test_meme_valeur_rien_au_journal(self):
        contact("--email", "accueil@conservatoire.fr")
        contact("--email", "accueil@conservatoire.fr")
        self.assertEqual(SecurityEvent.objects.filter(kind="admin_settings_updated").count(), 1)

    def test_valeurs_refusees(self):
        with self.assertRaisesMessage(CommandError, "Adresse e-mail de contact invalide"):
            contact("--email", "pas-une-adresse")
        with self.assertRaisesMessage(CommandError, "Téléphone de contact invalide"):
            contact("--telephone", "appelez-nous")
        self.assertEqual(SiteSettings.load().contact_email, "")
