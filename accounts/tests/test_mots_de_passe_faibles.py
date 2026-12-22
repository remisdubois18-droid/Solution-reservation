"""Mots de passe courants, mots du site, suites de clavier, nom ou adresse de l'agent (constat d'audit AUT-02).

Avant la correction, tous les mots de passe refusés ici étaient acceptés : 12 caractères et trois types de caractères
suffisaient, la liste de Django est anglaise, et la ressemblance avec le nom (seuil 0,7) laissait passer
« Durand-2026! »."""

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import validators
from accounts.tests.helpers import AccountsTestCase, last_email_link
from core.models import SiteSettings, StaffUser


def refusal(password, user=None):
    """Codes d'erreur du refus, ou None si le mot de passe est accepté."""
    try:
        password_validation.validate_password(password, user)
    except ValidationError as error:
        return {e.code for e in error.error_list}
    return None


class WeakPasswordTests(TestCase):
    def setUp(self):
        self.user = StaffUser(email="camille.durand@exemple.fr", full_name="Camille Durand")

    def test_listes_livrees_et_lues(self):
        words = validators.common_passwords()
        self.assertGreater(len(words), 100_000)
        for word in ("azerty", "marseille", "doudou", "password", "soleil"):
            self.assertIn(word, words)

    def test_mots_de_passe_courants_refuses(self):
        # Liste française (Richelieu) : mot courant avec chiffres et symbole ajoutés au bord.
        self.assertIn("password_too_common", refusal("Marseille2026!", self.user))
        self.assertIn("password_too_common", refusal("2026-Doudou!!", self.user))
        # Liste de mots de passe divulgués, avec substitutions (« @ » pour « a », « 0 » pour « o »).
        self.assertIn("password_too_common", refusal("P@ssw0rd2026!", self.user))
        self.assertIn("password_too_common", refusal("Bonjour123456!", self.user))

    def test_mots_du_site_refuses(self):
        site = SiteSettings.load()
        site.organization_name = "Conservatoire de Montluçon"
        site.save()
        for password in ("Conservatoire2026!", "MONTLUCON-musique-1", "Rendevo-2027!x", "R3nd3vo-Piano-77"):
            with self.subTest(password=password):
                self.assertEqual(refusal(password, self.user), {"password_site_word"})

    @override_settings(RESCO_PASSWORD_FORBIDDEN_WORDS=["Bourbonnais"])
    def test_mots_interdits_reglables(self):
        self.assertEqual(refusal("Bourbonnais-Piano-7", self.user), {"password_site_word"})

    def test_suites_de_clavier_et_repetitions_refusees(self):
        for password in (
            "Azertyuiop12!",
            "Qsdfghjklm1!",
            "Abcd1234!Xyz",
            "Aa1!Aa1!Aa1!",
            "Ytreza-0987!!",
            "Zzzzzzzz111!",
        ):
            with self.subTest(password=password):
                self.assertIn("password_keyboard_pattern", refusal(password, self.user))

    def test_nom_et_adresse_contenus_refuses(self):
        # Le nom suivi d'un suffixe séparé passait sous le seuil de ressemblance de Django.
        for password in ("Durand-2026!x", "Kx9!camille-Pz", "Pz8#Cam1lle-Velo", "Xy7!camilledurand"):
            with self.subTest(password=password):
                self.assertIn("password_contains_name", refusal(password, self.user))
        # Partie locale de l'adresse, quand elle diffère du nom.
        other = StaffUser(email="cdu.musique@exemple.fr", full_name="Camille Durand")
        self.assertIn("password_contains_name", refusal("Velo-musique-Pz7", other))

    def test_mots_de_passe_solides_acceptes(self):
        for password in (
            "Soleil-Vert-Montagne-42",
            "Tq8#vLm2@xPz",
            "Le-Piano-Jaune-Danse-9",
            "Mon chat Felix a 7 ans!",
        ):
            with self.subTest(password=password):
                self.assertIsNone(refusal(password, self.user))

    def test_texte_d_aide(self):
        help_texts = " ".join(password_validation.password_validators_help_texts())
        self.assertIn("Ni mot de passe courant", help_texts)


class WeakPasswordFormTests(AccountsTestCase):
    """Le refus s'applique aux pages où l'agent choisit son mot de passe (ici, le lien de réinitialisation)."""

    def test_reinitialisation_refuse_un_mot_de_passe_courant(self):
        self.client.post(reverse("accounts:password_reset_request"), {"email": self.user.email})
        link = last_email_link(self.user.email)
        page = self.client.get(link, follow=True)
        url = page.redirect_chain[-1][0] if page.redirect_chain else link
        response = self.client.post(url, {"new_password1": "Marseille2026!", "new_password2": "Marseille2026!"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "les plus courants ou déjà divulgués")
        self.user.refresh_from_db()
        self.assertFalse(self.user.check_password("Marseille2026!"))


class WeakPasswordReviewTests(TestCase):
    """Cas relevés par la relecture du chantier 9 : faux négatifs et faux positifs."""

    def test_mot_courant_suivi_d_une_lettre_ou_repete(self):
        user = StaffUser(email="camille.durand@exemple.fr", full_name="Camille Durand")
        for password in ("Password2024a!", "Motdepasse!A1", "Marseille2024x", "Doudou-Doudou1", "Soleil2024!Soleil"):
            with self.subTest(password=password):
                self.assertIn("password_too_common", refusal(password, user))
        self.assertIn("password_keyboard_pattern", refusal("Zxcvbnm,./12A", user))

    def test_particules_et_noms_courts_sans_faux_refus(self):
        des_champs = StaffUser(email="marie.deschamps@exemple.fr", full_name="Marie des Champs")
        self.assertIsNone(refusal("Le-chant-des-oiseaux-42", des_champs))
        roy = StaffUser(email="luc.roy@exemple.fr", full_name="Luc Roy")
        self.assertIsNone(refusal("Lucarne-Bleue-2026", roy))
        self.assertIsNone(refusal("Royaume-Vert-2026", roy))
        # Le nom court, en mot entier, reste refusé.
        self.assertIn("password_contains_name", refusal("Luc-Orgue-Violon-26", roy))
