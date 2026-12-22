"""Administration et connexion par l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, section 9).

Couvre :
- la création d'un compte de l'annuaire (AccountForm : deux champs hors modèle, recherche de l'entrée, administrateur
  refusé, enregistrement tout ou rien, conflits rattrapés par la base) et la modification ordinaire, qui n'écrit
  jamais la source ni l'identifiant de l'entrée ;
- « invitation ou activation en attente » aux cinq endroits (tableau de bord, filtre, ligne de liste, actions, fiche) ;
- les actions selon la source (renvoi de l'e-mail d'activation, lien de mot de passe, déblocage, double
  authentification) ;
- les pages « Relier à l'annuaire » et « Repasser en local » (effets de la section 9.5, confirmation POST + CSRF) ;
- la fonction désactivée (aucun champ, aucun lien ; le retour en local reste possible) ;
- les libellés du journal et de la file d'e-mails, et les messages inchangés de check_admin_guard.

L'annuaire n'est jamais contacté : accounts.directory.lookup renvoie une réponse préparée (ou passe par le faux
annuaire de accounts/tests/ldap_helpers.py), et authenticate, find_entry et diagnose lèvent une erreur s'ils sont
appelés (l'administration ne s'en sert jamais).

Les e-mails des comptes de l'annuaire contiennent l'adresse de la page « Connexion avec l'annuaire » : tant que ses
routes ne sont pas encore dans accounts/urls.py, le plan d'adresses de accounts.tests.test_services_ldap les fournit.
"""

import datetime as dt
import html
import inspect as pyinspect
import json
import pathlib
import re
from unittest import mock

from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import IntegrityError, transaction
from django.test import Client, override_settings

from accounts import directory, services
from accounts.directory import DirectoryResult
from accounts.tests.ldap_helpers import (
    FakeDirectory,
    LdapTestMixin,
    fake_ldap,
    make_ldap_agent,
    new_external_id,
)
from administration import views_admin
from administration.forms_admin import (
    DIRECTORY_AMBIGUOUS,
    DIRECTORY_NOT_FOUND,
    DIRECTORY_UNAVAILABLE,
    EMAIL_TAKEN,
    AccountForm,
    GuardError,
    check_admin_guard,
)
from administration.tests.admin_helpers import (
    CONFIRM_ROUTES,
    AdminTestCase,
    inspect,
    login,
    make_mail,
    messages_of,
    url,
)
from core import security, timeutils
from core.francais import de
from core.models import OutboundEmail, SecurityEvent, StaffUser
from core.tests.factories import with_profile

Role = StaffUser.Role
LDAP = StaffUser.AuthSource.LDAP
LOCAL = StaffUser.AuthSource.LOCAL
NBSP = "\u00a0"

# Plan d'adresses qui fournit les routes de la page annuaire tant qu'elles manquent (voir le docstring).
LDAP_URLCONF = "accounts.tests.test_services_ldap"
ACTIVATION_LINK = re.compile(r"/gestion/connexion-annuaire/activation/[\w-]+/[\w-]+/")
TEMPLATES_DIR = pathlib.Path(__file__).resolve().parents[1] / "templates" / "administration"

ENTRY_NAME = "Camille Durand (DSI)"  # nom affiché de l'entrée : montré à l'administrateur, jamais enregistré


def found(name=ENTRY_NAME, external_id=None):
    """Réponse de l'annuaire au rattachement : une entrée correspond."""
    return DirectoryResult("found", external_id=external_id or new_external_id(), display_name=name)


def account_data(**overrides):
    """Données postées par le formulaire de compte (None = champ absent)."""
    data = {
        "email": "nouvel.agent@example.fr",
        "full_name": "Nouvel Agent",
        "role": "manager",
        "teacher": "",
        "contacts_scope": "none",
        "all_teachers": "on",
    }
    data.update(overrides)
    return with_profile({key: value for key, value in data.items() if value is not None})


def open_session(user, **extra):
    """Session connectée de `user`, enregistrée en base ; renvoie sa clé."""
    store = SessionStore()
    store["_auth_user_id"] = str(user.pk)
    store["mfa_verified"] = True
    for key, value in extra.items():
        store[key] = value
    store.create()
    return store.session_key


def session_exists(key):
    return Session.objects.filter(session_key=key).exists()


def email_checks_passed():
    """Simule une course : l'adresse était encore libre au moment des vérifications du formulaire (la sienne et
    celle du modèle), un autre administrateur l'a enregistrée juste avant notre écriture."""
    return mock.patch.multiple(
        AccountForm,
        clean_email=lambda form: form.cleaned_data["email"].strip().lower(),
        validate_unique=lambda form: None,
    )


def all_event_details():
    """Tout le contenu du journal de sécurité, en texte (pour vérifier ce qui n'y figure jamais)."""
    return json.dumps(list(SecurityEvent.objects.values_list("detail", flat=True)), ensure_ascii=False)


@override_settings(RESCO_LDAP_URI="")
class DirectoryDisabledTests(AdminTestCase):
    """Fonction désactivée (RESCO_LDAP_URI vide) : aucun champ, aucun lien ; le retour en local reste possible."""

    def setUp(self):
        super().setUp()
        for name in ("lookup", "find_entry", "authenticate", "diagnose"):
            self.enterContext(mock.patch.object(directory, name, side_effect=AssertionError("annuaire appelé")))

    def test_la_creation_ne_propose_pas_le_mode_de_connexion(self):
        response = self.client.get(url("user_create"))
        form = response.context["form"]
        self.assertNotIn("auth_mode", form.fields)
        self.assertNotIn("directory_address", form.fields)
        html = response.content.decode()
        self.assertNotIn("Mode de connexion", html)
        self.assertNotIn("annuaire", html.lower())
        self.assertContains(response, '<button class="button" type="submit">Créer un compte</button>')

    def test_une_valeur_postee_pour_le_mode_est_ignoree(self):
        data = account_data(auth_mode="ldap", directory_address="autre@example.fr")
        response = self.client.post(url("user_create"), data)
        self.assertRedirects(response, url("users"))
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertEqual((account.auth_source, account.external_id), (LOCAL, ""))
        self.assertTrue(OutboundEmail.objects.filter(to_address=account.email, kind="staff_invitation").exists())

    def test_la_fiche_d_un_compte_local_ne_parle_pas_d_annuaire(self):
        response = self.client.get(url("user_edit", pk=self.agent.pk))
        self.assertNotContains(response, url("user_ldap_link", pk=self.agent.pk))
        self.assertNotContains(response, url("user_ldap_unlink", pk=self.agent.pk))
        self.assertNotIn("annuaire", response.content.decode().lower())
        for page_url in (url("users"), url("home")):
            self.assertNotIn("annuaire", self.client.get(page_url).content.decode().lower())

    def test_relier_a_l_annuaire_est_impossible(self):
        page = self.client.get(url("user_ldap_link", pk=self.agent.pk))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "n&#x27;est pas activée")
        self.assertNotContains(page, 'name="address"')
        response = self.client.post(url("user_ldap_link", pk=self.agent.pk), {"address": self.agent.email})
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.assertIn(services.DIRECTORY_DISABLED, messages_of(response))
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.is_local)
        self.assertFalse(self.events("admin_auth_source_changed").exists())

    def test_un_compte_de_l_annuaire_peut_repasser_en_local(self):
        """Sortie de secours (section 12.1) : la fonction est fermée, l'administrateur repasse le compte en local."""
        agent = make_ldap_agent()
        fiche = self.client.get(url("user_edit", pk=agent.pk))
        self.assertContains(fiche, url("user_ldap_unlink", pk=agent.pk))
        self.assertNotContains(fiche, url("user_ldap_link", pk=agent.pk))
        self.assertContains(fiche, "Annuaire de la collectivité")
        response = self.client.post(url("user_ldap_unlink", pk=agent.pk))
        self.assertRedirects(response, url("user_edit", pk=agent.pk))
        agent.refresh_from_db()
        self.assertEqual((agent.auth_source, agent.external_id), (LOCAL, ""))
        mail = OutboundEmail.objects.get(to_address=agent.email)
        self.assertEqual(mail.kind, "staff_invitation")
        self.assertIn("/gestion/invitation/", mail.body_text)

    def test_pas_d_e_mail_d_activation_quand_la_fonction_est_fermee(self):
        agent = make_ldap_agent(with_mfa=False)
        fiche = self.client.get(url("user_edit", pk=agent.pk))
        self.assertContains(fiche, "Invitation en attente")
        self.assertNotContains(fiche, url("user_invite", pk=agent.pk))
        response = self.client.post(url("user_invite", pk=agent.pk))
        self.assertIn(services.DIRECTORY_DISABLED, messages_of(response))
        self.assertFalse(OutboundEmail.objects.filter(to_address=agent.email).exists())


@override_settings(ROOT_URLCONF=LDAP_URLCONF)
class AdminLdapTestCase(LdapTestMixin, AdminTestCase):
    """Administrateur connecté, réglages LDAP valides (S = 5 : N = 3), réponse de l'annuaire simulée.

    `self.lookup` remplace accounts.directory.lookup (réponse par défaut : une entrée trouvée). Les autres
    fonctions de l'annuaire lèvent une erreur : l'administration ne s'en sert jamais.
    """

    simulate_lookup = True

    def setUp(self):
        super().setUp()
        if self.simulate_lookup:
            self.lookup = self.enterContext(mock.patch.object(directory, "lookup", return_value=found()))
        for name in ("find_entry", "authenticate", "diagnose"):
            self.enterContext(mock.patch.object(directory, name, side_effect=AssertionError("annuaire appelé")))

    def emails(self, user):
        return list(OutboundEmail.objects.filter(to_address=user.email).order_by("pk"))

    def assertFrenchPunctuation(self, text):
        """Espace insécable avant « : ; ? ! » et à l'intérieur des guillemets « »."""
        self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)»] [:;?!]")
        self.assertNotRegex(text, "«(?!\u00a0)")
        self.assertNotRegex(text, "(?<!\u00a0)»")


# ---------------------------------------------------------------------------
# Création d'un compte de l'annuaire (section 9.2)
# ---------------------------------------------------------------------------


class AccountCreationTests(AdminLdapTestCase):
    def create(self, **overrides):
        values = {"auth_mode": "ldap"}
        values.update(overrides)
        return self.client.post(url("user_create"), account_data(**values))

    def test_le_formulaire_propose_le_mode_de_connexion(self):
        response = self.client.get(url("user_create"))
        form = response.context["form"]
        self.assertEqual(form.fields["auth_mode"].label, "Mode de connexion")
        self.assertEqual(form.fields["directory_address"].label, "Adresse dans l'annuaire")
        self.assertFalse(form.fields["directory_address"].required)
        self.assertContains(response, 'name="auth_mode"', count=2)
        self.assertContains(response, 'name="directory_address"')
        self.assertContains(response, '<button class="button" type="submit">Créer un compte</button>')
        # Hors modèle : la source et l'identifiant ne sont jamais des champs du ModelForm.
        self.assertNotIn("auth_source", AccountForm.Meta.fields)
        self.assertNotIn("external_id", AccountForm.Meta.fields)
        self.lookup.assert_not_called()

    def test_creation_d_un_compte_de_l_annuaire(self):
        entry = found()
        self.lookup.return_value = entry
        response = self.create(role="professor", teacher=self.teacher.pk)
        self.assertRedirects(response, url("users"))
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.lookup.assert_called_once_with("nouvel.agent@example.fr")
        self.assertEqual((account.auth_source, account.external_id), (LDAP, entry.external_id))
        self.assertEqual((account.role, account.teacher), (Role.PROFESSOR, self.teacher))
        self.assertFalse(account.has_usable_password())
        self.assertFalse(account.has_mfa)
        # Un seul e-mail : l'activation (lien de la page annuaire), jamais une invitation à choisir un mot de passe.
        [mail] = self.emails(account)
        self.assertEqual(mail.kind, "staff_ldap_welcome")
        self.assertRegex(mail.body_text, ACTIVATION_LINK)
        self.assertNotIn("/gestion/invitation/", mail.body_text)
        # Message de succès : le nom de l'entrée, contrôle visuel de l'administrateur.
        [text] = messages_of(response)
        self.assertIn(f"Compte créé et relié à l'entrée «{NBSP}{ENTRY_NAME}{NBSP}» de l'annuaire.", text)
        self.assertIn(account.email, text)
        # Même nom que la fiche du compte (« Invitation en attente », « Renvoyer l'invitation »).
        self.assertIn("Une invitation part dans quelques minutes", text)
        self.assertNotIn("e-mail d'activation", text)
        self.assertFrenchPunctuation(text)

    def test_journal_de_la_creation(self):
        entry = found()
        self.lookup.return_value = entry
        self.create()
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        created = self.events("admin_user_created").get(user=account)
        self.assertEqual((created.detail["by"], created.detail["source"]), (self.admin.pk, "ldap"))
        self.assertEqual(created.detail["role"], "Gestionnaire")
        changed = self.events("admin_auth_source_changed").get(user=account)
        self.assertEqual(changed.detail["by"], self.admin.pk)
        self.assertEqual(changed.detail["changes"]["auth_source"], {"old": "local", "new": "ldap"})
        self.assertEqual(changed.detail["changes"]["external_id"]["new"], services.short_external_id(entry.external_id))
        # Ni l'identifiant entier ni le nom affiché ne sont jamais enregistrés (base, journal, e-mail).
        uuid_text = entry.external_id.split(":")[1]
        details = all_event_details()
        self.assertNotIn(uuid_text, details)
        self.assertNotIn(ENTRY_NAME, details)
        self.assertNotIn(ENTRY_NAME, OutboundEmail.objects.get(to_address=account.email).body_text)
        self.assertNotIn(ENTRY_NAME, json.dumps(list(StaffUser.objects.values()), default=str))

    def test_adresse_dans_l_annuaire_differente(self):
        self.create(directory_address="c.durand@ville.example")
        self.lookup.assert_called_once_with("c.durand@ville.example")
        self.assertEqual(StaffUser.objects.get(email="nouvel.agent@example.fr").auth_source, LDAP)

    def test_refus_selon_la_reponse_de_l_annuaire(self):
        cases = [
            ("not_found", DIRECTORY_NOT_FOUND),
            ("ambiguous", DIRECTORY_AMBIGUOUS),
            ("unavailable", DIRECTORY_UNAVAILABLE),
            ("service_rejected", DIRECTORY_UNAVAILABLE),
            ("misconfigured", DIRECTORY_UNAVAILABLE),
        ]
        for status, message in cases:
            with self.subTest(status=status):
                self.lookup.return_value = DirectoryResult(status, detail="breaker" if status == "unavailable" else "")
                response = self.create()
                self.assertEqual(response.status_code, 200)
                errors = [text for texts in response.context["form"].errors.values() for text in texts]
                self.assertIn(message, errors)
                self.assertContains(response, 'id="error-summary"')
                self.assertFrenchPunctuation(message)
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())
        self.assertFalse(OutboundEmail.objects.exists())
        self.assertFalse(self.events("admin_user_created").exists())

    def test_un_administrateur_peut_etre_un_compte_de_l_annuaire(self):
        # Version 1.1.0 : un administrateur peut se connecter par l'annuaire (self.admin reste le compte de secours).
        self.assertRedirects(self.create(role="admin"), url("users"))
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertEqual((account.role, account.auth_source), (Role.ADMIN, LDAP))
        self.lookup.assert_called_once()
        self.assertFalse(account.has_usable_password())
    def test_l_annuaire_n_est_interroge_que_pour_un_formulaire_correct(self):
        response = self.create(role="professor", teacher="")
        self.assertContains(response, "doit être associé à un professeur")
        self.lookup.assert_not_called()

    def test_entree_deja_reliee_a_un_autre_compte(self):
        other = make_ldap_agent()
        self.lookup.return_value = found(external_id=other.external_id)
        response = self.create()
        self.assertEqual(response.context["form"].errors["directory_address"], [services.ENTRY_ALREADY_LINKED])
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_compte_local_avec_la_fonction_activee(self):
        response = self.create(auth_mode="local", directory_address="ignoree@example.fr")
        self.assertRedirects(response, url("users"))
        account = StaffUser.objects.get(email="nouvel.agent@example.fr")
        self.assertEqual((account.auth_source, account.external_id), (LOCAL, ""))
        self.assertEqual([mail.kind for mail in self.emails(account)], ["staff_invitation"])
        self.lookup.assert_not_called()
        self.assertNotIn("source", self.events("admin_user_created").get(user=account).detail)

    def test_mode_de_connexion_obligatoire(self):
        response = self.create(auth_mode=None)
        self.assertIn("auth_mode", response.context["form"].errors)
        response = self.create(auth_mode="oidc")
        self.assertIn("auth_mode", response.context["form"].errors)
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_entree_sans_nom_affiche(self):
        self.lookup.return_value = found(name="")
        [text] = messages_of(self.create())
        self.assertIn("une entrée de l'annuaire sans nom affiché", text)

    def test_le_nom_de_l_entree_est_echappe(self):
        self.lookup.return_value = found(name="<b>Entrée</b><script>alert(1)</script>")
        html = self.client.post(url("user_create"), account_data(auth_mode="ldap"), follow=True).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;b&gt;Entrée&lt;/b&gt;", html)

    def test_tout_ou_rien_si_la_bascule_echoue(self):
        with mock.patch.object(services, "switch_auth_source", side_effect=RuntimeError("panne")):
            with self.assertRaises(RuntimeError):
                self.create()
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())
        self.assertFalse(OutboundEmail.objects.exists())

    def test_limite_d_envois_d_e_mails(self):
        with mock.patch.object(views_admin.security, "allow", return_value=False):
            response = self.create()
        self.assertContains(response, "Trop d&#x27;envois")
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())


class AccountCreationRaceTests(AdminLdapTestCase):
    """Un autre administrateur enregistre la même adresse ou relie la même entrée entre la vérification et
    l'enregistrement : la base refuse (IntegrityError), la page affiche une erreur au lieu d'une erreur 500."""

    def test_meme_adresse_enregistree_entre_temps(self):
        for mode in ("local", "ldap"):
            with self.subTest(mode=mode), email_checks_passed():
                response = self.client.post(url("user_create"), account_data(email=self.agent.email, auth_mode=mode))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["form"].errors["email"], [EMAIL_TAKEN])
        self.assertEqual(StaffUser.objects.filter(email=self.agent.email).count(), 1)
        self.assertFalse(OutboundEmail.objects.exists())

    def test_meme_entree_reliee_entre_temps(self):
        other = make_ldap_agent()
        entry = found(external_id=other.external_id)
        # Au moment de la vérification, l'entrée n'était encore reliée à aucun compte.
        self.enterContext(mock.patch("administration.forms_admin.find_directory_entry", return_value=entry))
        # Reliée et enregistrée avant notre bascule : le service la refuse (ValueError).
        response = self.client.post(url("user_create"), account_data(auth_mode="ldap"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(services.ENTRY_ALREADY_LINKED, response.context["form"].non_field_errors())
        # Reliée au même instant : c'est la base qui refuse (IntegrityError).
        with mock.patch.object(services, "switch_auth_source", side_effect=IntegrityError("staffuser_external_id")):
            response = self.client.post(url("user_create"), account_data(auth_mode="ldap"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["directory_address"], [services.ENTRY_ALREADY_LINKED])
        self.assertFalse(StaffUser.objects.filter(email="nouvel.agent@example.fr").exists())

    def test_une_erreur_de_base_inexpliquee_n_est_pas_masquee(self):
        with mock.patch.object(services, "send_invitation", side_effect=IntegrityError("autre contrainte")):
            with self.assertRaises(IntegrityError):
                self.client.post(url("user_create"), account_data(auth_mode="local"))


class EndToEndCreationTests(AdminLdapTestCase):
    """Avec le vrai accounts.directory et le faux annuaire : la recherche de rattachement ne lie jamais l'agent."""

    simulate_lookup = False

    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.entry = self.fake.add_entry("Camille Durand")

    def test_rattachement_avec_le_faux_annuaire(self):
        data = account_data(email=self.entry.mail, auth_mode="ldap", full_name="Camille Durand")
        response = self.client.post(url("user_create"), data)
        self.assertRedirects(response, url("users"))
        account = StaffUser.objects.get(email=self.entry.mail)
        self.assertEqual(account.external_id, self.entry.external_id())
        self.assertIn(f"l'entrée «{NBSP}Camille Durand{NBSP}» de l'annuaire", messages_of(response)[0])
        self.assertEqual(self.fake.agent_binds(), [])  # aucune liaison de l'agent, aucun mot de passe

    def test_annuaire_injoignable(self):
        self.fake.codes["service_bind"] = 49  # compte de service refusé
        response = self.client.post(url("user_create"), account_data(email=self.entry.mail, auth_mode="ldap"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(DIRECTORY_UNAVAILABLE, response.context["form"].non_field_errors())
        self.assertFalse(StaffUser.objects.filter(email=self.entry.mail).exists())


# ---------------------------------------------------------------------------
# Modification ordinaire d'un compte (section 9.2, point 5)
# ---------------------------------------------------------------------------


class AccountEditTests(AdminLdapTestCase):
    def setUp(self):
        super().setUp()
        self.lookup.side_effect = AssertionError("une modification ordinaire n'interroge jamais l'annuaire")
        self.ldap_agent = make_ldap_agent(full_name="Agent Annuaire", role=Role.READER)

    def edit(self, account, **overrides):
        values = {"email": account.email, "full_name": account.full_name, "role": account.role}
        values.update(overrides)
        return self.client.post(url("user_edit", pk=account.pk), account_data(**values))

    def test_modification_sans_l_annuaire(self):
        external_id = self.ldap_agent.external_id
        response = self.edit(self.ldap_agent, full_name="Nouveau Nom", role="manager", auth_mode="local")
        self.assertRedirects(response, url("user_edit", pk=self.ldap_agent.pk))
        self.ldap_agent.refresh_from_db()
        self.assertEqual((self.ldap_agent.full_name, self.ldap_agent.role), ("Nouveau Nom", Role.MANAGER))
        self.assertEqual((self.ldap_agent.auth_source, self.ldap_agent.external_id), (LDAP, external_id))

    def test_le_formulaire_de_modification_n_a_pas_de_champ_de_mode(self):
        form = self.client.get(url("user_edit", pk=self.ldap_agent.pk)).context["form"]
        self.assertNotIn("auth_mode", form.fields)
        self.assertIn("activation", form.fields["email"].help_text)

    def test_la_modification_n_ecrit_jamais_la_source_ni_l_identifiant(self):
        """Une nouvelle liaison faite pendant la saisie n'est pas défaite par une copie périmée."""
        form = AccountForm(
            account_data(email=self.ldap_agent.email, full_name="Nouveau Nom", role="reader"),
            instance=StaffUser.objects.get(pk=self.ldap_agent.pk),
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid())
        relinked = new_external_id("entryUUID")
        StaffUser.objects.filter(pk=self.ldap_agent.pk).update(external_id=relinked, ldap_failures=2)
        written = []
        original_save = StaffUser.save

        def spy(account, *args, **kwargs):
            written.append(kwargs.get("update_fields"))
            return original_save(account, *args, **kwargs)

        with mock.patch.object(StaffUser, "save", spy), transaction.atomic():
            form.save()
        self.assertEqual(len(written), 1)
        self.assertEqual(
            set(written[0]),
            {"email", "full_name", "profile", "teacher", "all_teachers", "can_edit_texts"},
        )
        self.ldap_agent.refresh_from_db()
        self.assertEqual(self.ldap_agent.full_name, "Nouveau Nom")
        self.assertEqual((self.ldap_agent.external_id, self.ldap_agent.ldap_failures), (relinked, 2))

    def test_un_compte_de_l_annuaire_devient_administrateur(self):
        # Version 1.1.0 : permis, sans interroger l'annuaire (modification ordinaire).
        response = self.edit(self.ldap_agent, role="admin")
        self.assertRedirects(response, url("user_edit", pk=self.ldap_agent.pk))
        self.ldap_agent.refresh_from_db()
        self.assertEqual((self.ldap_agent.role, self.ldap_agent.auth_source), (Role.ADMIN, LDAP))

    def test_le_dernier_administrateur_local_garde_son_role(self):
        # Un administrateur de l'annuaire peut retirer le rôle à un autre administrateur, sauf au dernier
        # administrateur local actif : c'est le compte de secours si l'annuaire ne répond plus.
        StaffUser.objects.filter(pk=self.ldap_agent.pk).update(role=Role.ADMIN)
        self.ldap_agent.refresh_from_db()
        self.assertEqual(self.edit(self.ldap_agent, role="manager").status_code, 302)  # pas le compte de secours
        StaffUser.objects.filter(pk=self.ldap_agent.pk).update(role=Role.ADMIN)
        login(self.client, self.ldap_agent)  # un administrateur de l'annuaire agit
        response = self.edit(self.admin, role="manager")
        self.assertEqual(response.status_code, 200)
        self.assertIn(services.last_local_admin_message(), response.context["form"].errors["profile"])
        self.assertEqual(StaffUser.objects.get(pk=self.admin.pk).role, Role.ADMIN)
    def test_relie_a_l_annuaire_pendant_qu_on_le_nommait_administrateur(self):
        """Version 1.1.0 : permis. La source posée entre-temps par la bascule est gardée (le formulaire ne l'écrit
        jamais), et le rôle est enregistré."""
        form = AccountForm(
            account_data(email=self.agent.email, full_name=self.agent.full_name, role="admin"),
            instance=StaffUser.objects.get(pk=self.agent.pk),
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid())
        StaffUser.objects.filter(pk=self.agent.pk).update(
            auth_source=LDAP, external_id=new_external_id(), password="!relie-entre-temps"
        )
        with transaction.atomic():
            form.save()
        fresh = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual((fresh.role, fresh.auth_source), (Role.ADMIN, LDAP))
    def test_adresse_prise_entre_temps(self):
        with email_checks_passed():
            response = self.edit(self.ldap_agent, email=self.agent.email)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["email"], [EMAIL_TAKEN])
        self.assertNotEqual(StaffUser.objects.get(pk=self.ldap_agent.pk).email, self.agent.email)


# ---------------------------------------------------------------------------
# « Invitation ou activation en attente » aux cinq endroits (section 9.7)
# ---------------------------------------------------------------------------


class InvitedAccountsTests(AdminLdapTestCase):
    def setUp(self):
        super().setUp()
        self.pending = make_ldap_agent(with_mfa=False, full_name="Activation Attendue")
        self.activated = make_ldap_agent(with_mfa=True, full_name="Annuaire Active")
        self.invited = StaffUser.objects.create_user(email="invite@example.fr", full_name="Invité", role=Role.READER)
        self.inactive = make_ldap_agent(with_mfa=False, is_active=False)  # désactivé : jamais compté

    def test_tableau_de_bord(self):
        """« À traiter » (l'ancien tableau de bord, version 0.7.0-rc2) : les invitations et activations en attente dont
        le lien n'est plus valable (3 jours), comptes désactivés exclus."""
        response = self.client.get(url("home"))
        self.assertEqual([item for item in response.context["items"] if item.kind == "invitation"], [])
        old = timeutils.now() - dt.timedelta(days=4)
        StaffUser.objects.filter(pk__in=[self.pending.pk, self.invited.pk, self.inactive.pk]).update(created_at=old)
        response = self.client.get(url("home"))
        invitations = [item for item in response.context["items"] if item.kind == "invitation"]
        self.assertEqual(
            sorted(item.text.split(" n'a pas")[0] for item in invitations), ["Activation Attendue", "Invité"]
        )
        self.assertTrue(all(item.action_label == "Renvoyer l'invitation" and item.post for item in invitations))

    def test_filtre_invitation_ou_activation(self):
        response = self.client.get(url("users"), {"state": "invited"})
        self.assertEqual({row["account"] for row in response.context["rows"]}, {self.pending, self.invited})
        # Un seul nom pour tous les modes de connexion (nom 21) : « Invitation en attente ».
        self.assertContains(response, '<option value="invited" selected>Invitation en attente</option>', html=False)
        self.assertNotContains(response, "Activation en attente")

    def test_ligne_de_liste(self):
        response = self.client.get(url("users"))
        invited = {row["account"].pk: row["invited"] for row in response.context["rows"]}
        self.assertTrue(invited[self.pending.pk])
        self.assertTrue(invited[self.invited.pk])
        self.assertFalse(invited[self.activated.pk])  # mot de passe inutilisable, mais compte activé
        self.assertFalse(invited[self.agent.pk])
        self.assertContains(response, '<span class="status-badge queued">Invitation en attente</span>', count=2)
        self.assertNotContains(response, "Activation en attente")
        self.assertContains(response, "Connexion par l'annuaire", count=3)

    def test_actions(self):
        now = timeutils.now()
        actions = {
            account: views_admin.account_actions(account, self.admin, now)
            for account in (self.pending, self.activated, self.invited, self.agent)
        }
        self.assertEqual(
            {account.full_name: (acts["can_invite"], acts["can_password_link"]) for account, acts in actions.items()},
            {
                "Activation Attendue": (True, False),
                "Annuaire Active": (False, False),
                "Invité": (True, False),
                "Agent à gérer": (False, True),
            },
        )

    def test_fiche_d_un_compte_en_attente_d_activation(self):
        response = self.client.get(url("user_edit", pk=self.pending.pk))
        self.assertContains(response, "Invitation en attente")
        self.assertContains(response, "Renvoyer l'invitation")
        self.assertContains(response, "saisira le mot de passe de sa session")
        self.assertContains(response, url("user_invite", pk=self.pending.pk))
        self.assertNotContains(response, url("user_password_link", pk=self.pending.pk))

    def test_fiche_d_un_compte_active(self):
        response = self.client.get(url("user_edit", pk=self.activated.pk))
        self.assertNotContains(response, "Activation en attente")
        self.assertNotContains(response, url("user_invite", pk=self.activated.pk))
        self.assertNotContains(response, url("user_password_link", pk=self.activated.pk))

    def test_renvoi_de_l_e_mail_d_activation(self):
        response = self.client.post(url("user_invite", pk=self.pending.pk))
        self.assertRedirects(response, url("user_edit", pk=self.pending.pk))
        [mail] = self.emails(self.pending)
        self.assertEqual(mail.kind, "staff_ldap_welcome")
        self.assertRegex(mail.body_text, ACTIVATION_LINK)
        self.assertTrue(self.events("admin_invitation_resent").filter(user=self.pending).exists())
        self.assertIn(
            f"Une nouvelle invitation part dans quelques minutes à {self.pending.email}\u00a0: le lien envoyé avant ne "
            "fonctionne plus.",
            messages_of(response),
        )

    def test_pas_de_renvoi_pour_un_compte_deja_active(self):
        response = self.client.post(url("user_invite", pk=self.activated.pk))
        self.assertEqual(self.emails(self.activated), [])
        self.assertTrue(any("déjà activé" in text for text in messages_of(response)))

    def test_pas_de_lien_de_mot_de_passe_pour_un_compte_de_l_annuaire(self):
        response = self.client.post(url("user_password_link", pk=self.activated.pk))
        self.assertRedirects(response, url("user_edit", pk=self.activated.pk))
        self.assertIn(services.NO_LOCAL_PASSWORD, messages_of(response))
        self.assertEqual(self.emails(self.activated), [])
        self.assertFalse(self.events("admin_password_link_sent").exists())


# ---------------------------------------------------------------------------
# Fiche, déblocage, double authentification
# ---------------------------------------------------------------------------


class AccountPageTests(AdminLdapTestCase):
    def test_mode_de_connexion_et_identifiant_abrege(self):
        agent = make_ldap_agent()
        response = self.client.get(url("user_edit", pk=agent.pk))
        self.assertContains(response, "Annuaire de la collectivité")
        self.assertContains(response, services.short_external_id(agent.external_id))
        uuid_text = agent.external_id.split(":")[1]
        for page_url in (url("user_edit", pk=agent.pk), url("users")):
            self.assertNotIn(uuid_text, self.client.get(page_url).content.decode())

    def test_actions_d_un_compte_local(self):
        response = self.client.get(url("user_edit", pk=self.agent.pk))
        self.assertContains(response, "Compte local")
        self.assertContains(response, url("user_ldap_link", pk=self.agent.pk))
        self.assertContains(response, "Relier à l'annuaire")
        self.assertNotContains(response, url("user_ldap_unlink", pk=self.agent.pk))

    def test_actions_d_un_compte_de_l_annuaire(self):
        agent = make_ldap_agent()
        response = self.client.get(url("user_edit", pk=agent.pk))
        self.assertContains(response, url("user_ldap_link", pk=agent.pk))
        self.assertContains(response, "Relier de nouveau à l'annuaire")
        self.assertContains(response, url("user_ldap_unlink", pk=agent.pk))

    def test_un_administrateur_peut_etre_relie_a_l_annuaire_sauf_le_dernier_local(self):
        other_admin = self.make_agent(role=Role.ADMIN)
        response = self.client.get(url("user_edit", pk=other_admin.pk))
        self.assertContains(response, url("user_ldap_link", pk=other_admin.pk))
        now = timeutils.now()
        self.assertTrue(views_admin.account_actions(other_admin, self.admin, now)["can_ldap_link"])
        StaffUser.objects.filter(pk=other_admin.pk).update(is_active=False)  # self.admin : dernier administrateur local
        self.assertFalse(views_admin.account_actions(self.admin, self.admin, now)["can_ldap_link"])
        self.assertNotContains(self.client.get(url("user_edit", pk=self.admin.pk)), url("user_ldap_link", pk=self.admin.pk))
class UnlockTests(AdminLdapTestCase):
    def setUp(self):
        super().setUp()
        self.suspended = make_ldap_agent(full_name="Agent Suspendu")
        StaffUser.objects.filter(pk=self.suspended.pk).update(
            ldap_failures=3, ldap_locked_until=self.locked_until(minutes=35)
        )
        self.suspended.refresh_from_db()

    def test_la_suspension_de_l_acces_par_l_annuaire_est_visible(self):
        self.assertTrue(views_admin.account_actions(self.suspended, self.admin, timeutils.now())["can_unlock"])
        fiche = self.client.get(url("user_edit", pk=self.suspended.pk))
        self.assertContains(fiche, "Connexion par l'annuaire bloquée jusqu'à")
        self.assertContains(fiche, url("user_unlock", pk=self.suspended.pk))
        locked = self.client.get(url("users"), {"state": "locked"})
        self.assertEqual([row["account"] for row in locked.context["rows"]], [self.suspended])
        self.assertTrue(locked.context["rows"][0]["locked"])
        locked = [item for item in self.client.get(url("home")).context["items"] if item.kind == "locked"]
        self.assertEqual([item.url for item in locked], [url("user_unlock", pk=self.suspended.pk)])

    def test_deblocage_un_seul_essai_rendu(self):
        response = self.client.post(url("user_unlock", pk=self.suspended.pk))
        self.assertRedirects(response, url("user_edit", pk=self.suspended.pk))
        self.suspended.refresh_from_db()
        self.assertEqual((self.suspended.ldap_failures, self.suspended.ldap_locked_until), (2, None))
        [text] = messages_of(response)
        self.assertIn("un seul nouvel essai", text)
        # Les mots de la fiche (« Connexion par l'annuaire bloquée », « Débloquer »), pas une « suspension ».
        self.assertIn("Si sa connexion par l'annuaire était bloquée", text)
        self.assertNotIn("suspen", text)
        self.assertFrenchPunctuation(text)
        self.assertFalse(views_admin.account_actions(self.suspended, self.admin, timeutils.now())["can_unlock"])

    def test_le_seul_compteur_d_annuaire_ne_propose_pas_le_deblocage(self):
        StaffUser.objects.filter(pk=self.suspended.pk).update(ldap_locked_until=None)
        self.suspended.refresh_from_db()
        self.assertFalse(views_admin.account_actions(self.suspended, self.admin, timeutils.now())["can_unlock"])
        response = self.client.post(url("user_unlock", pk=self.suspended.pk))
        self.assertIn("Ce compte n'est pas bloqué.", messages_of(response))


class ResetMfaTests(AdminLdapTestCase):
    def test_reinitialisation_envoie_l_e_mail_d_activation(self):
        agent = make_ldap_agent()
        page = self.client.get(url("user_reset_mfa", pk=agent.pk))
        self.assertContains(page, "Un e-mail d&#x27;activation lui est envoyé aussitôt")
        self.assertContains(page, "Vérifiez son identité")
        response = self.client.post(url("user_reset_mfa", pk=agent.pk))
        self.assertRedirects(response, url("user_edit", pk=agent.pk))
        agent.refresh_from_db()
        self.assertFalse(agent.has_mfa)
        [mail] = self.emails(agent)
        self.assertEqual(mail.kind, "staff_ldap_welcome")
        self.assertRegex(mail.body_text, ACTIVATION_LINK)
        [text] = messages_of(response)
        self.assertIn("Un e-mail d'activation part dans quelques minutes", text)
        self.assertFrenchPunctuation(text)

    def test_compte_local_lien_d_activation(self):
        # Compte local : le lien d'activation part aussi (le mot de passe seul ne suffit plus pour enregistrer un
        # téléphone), avec un message propre aux comptes locaux (pas celui de l'annuaire).
        response = self.client.post(url("user_reset_mfa", pk=self.agent.pk))
        text = messages_of(response)[0]
        self.assertIn("saisira son mot de passe, puis enregistrera son nouveau téléphone", text)
        self.assertNotIn("session", text)
        self.assertEqual([email.kind for email in self.emails(self.agent)], ["staff_mfa_activation"])


# ---------------------------------------------------------------------------
# Page « Relier à l'annuaire » (section 9.3)
# ---------------------------------------------------------------------------


class LinkPageTests(AdminLdapTestCase):
    def link(self, account, **data):
        values = {"address": account.email}
        values.update(data)
        return self.client.post(url("user_ldap_link", pk=account.pk), values)

    def test_page_d_un_compte_local(self):
        response = self.client.get(url("user_ldap_link", pk=self.agent.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f"Relier le compte {html.escape(de(self.agent.full_name))} à l&#x27;annuaire")
        form = response.context["form"]
        self.assertEqual(form["address"].value(), self.agent.email)
        self.assertFalse(form["reset_mfa"].value())  # décochée pour un passage à l'annuaire
        self.lookup.assert_not_called()  # un simple affichage n'interroge pas l'annuaire
        page = inspect(response)
        self.assertEqual(page.h1, 1)
        self.assertEqual(page.inline_scripts, 0)
        for field_id, _type, aria_label in page.fields:
            self.assertTrue(field_id in page.label_for or aria_label, field_id)
        self.assertTrue(all(form["csrf"] for form in page.forms if form["method"] == "post"))

    def test_page_d_un_nouveau_rattachement(self):
        agent = make_ldap_agent()
        response = self.client.get(url("user_ldap_link", pk=agent.pk))
        self.assertContains(response, "Relier de nouveau le compte")
        self.assertTrue(response.context["form"]["reset_mfa"].value())  # cochée par défaut
        self.assertRegex(response.content.decode(), r'<input type="checkbox" name="reset_mfa"[^>]* checked')

    def test_passage_d_un_compte_local_a_l_annuaire(self):
        entry = found()
        self.lookup.return_value = entry
        session = open_session(self.agent)
        response = self.link(self.agent, address="a.gerer@ville.example")
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.lookup.assert_called_once_with("a.gerer@ville.example")
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.auth_source, self.agent.external_id), (LDAP, entry.external_id))
        self.assertFalse(self.agent.has_usable_password())
        self.assertTrue(self.agent.has_mfa)  # conservée
        self.assertFalse(session_exists(session))
        # Double authentification conservée : e-mail sans lien, qui renvoie à la page de connexion habituelle.
        [mail] = self.emails(self.agent)
        self.assertEqual(mail.kind, "staff_ldap_welcome")
        self.assertNotRegex(mail.body_text, ACTIVATION_LINK)
        event = self.events("admin_auth_source_changed").get(user=self.agent)
        self.assertEqual(event.detail["by"], self.admin.pk)
        self.assertEqual(event.detail["changes"]["auth_source"], {"old": "local", "new": "ldap"})
        self.assertNotIn(entry.external_id.split(":")[1], all_event_details())
        [text] = messages_of(response)
        self.assertIn(f"est relié à l'entrée «{NBSP}{ENTRY_NAME}{NBSP}» de l'annuaire", text)
        self.assertIn("se connecter désormais avec le mot de passe de sa session", text)
        self.assertFrenchPunctuation(text)

    def test_compte_local_sans_double_authentification(self):
        invited = StaffUser.objects.create_user(email="invite@example.fr", full_name="Invité", role=Role.READER)
        response = self.link(invited)
        [mail] = self.emails(invited)
        self.assertRegex(mail.body_text, ACTIVATION_LINK)
        self.assertIn("Un e-mail d'activation part dans quelques minutes", messages_of(response)[0])

    def test_nouveau_rattachement_avec_reinitialisation(self):
        agent = make_ldap_agent()
        entry = found()
        self.lookup.return_value = entry
        self.link(agent, reset_mfa="on")
        agent.refresh_from_db()
        self.assertEqual(agent.external_id, entry.external_id)
        self.assertFalse(agent.has_mfa)
        [mail] = self.emails(agent)
        self.assertRegex(mail.body_text, ACTIVATION_LINK)
        self.assertTrue(self.events("admin_ldap_relinked").filter(user=agent).exists())
        self.assertTrue(self.events("mfa_reset").filter(user=agent).exists())
        self.assertFalse(self.events("admin_auth_source_changed").exists())

    def test_nouveau_rattachement_sans_reinitialisation(self):
        agent = make_ldap_agent()
        response = self.link(agent)
        agent.refresh_from_db()
        self.assertTrue(agent.has_mfa)
        self.assertEqual(self.emails(agent), [])
        self.assertTrue(self.events("admin_ldap_relinked").filter(user=agent).exists())
        self.assertRedirects(response, url("user_edit", pk=agent.pk))
        [text] = messages_of(response)
        self.assertIn("Sa double authentification est conservée", text)
        self.assertFrenchPunctuation(text)

    def test_nouveau_rattachement_a_la_meme_entree(self):
        agent = make_ldap_agent()
        self.lookup.return_value = found(external_id=agent.external_id)
        self.assertRedirects(self.link(agent), url("user_edit", pk=agent.pk))

    def test_meme_entree_apres_une_suspension_un_seul_essai_rendu(self):
        # « Relier de nouveau » un compte suspendu à la MÊME entrée : règle du déblocage (section 8.4). Le compteur
        # d'échecs de l'annuaire n'a pas bougé : rendre N essais pourrait y verrouiller le compte.
        agent = make_ldap_agent()
        StaffUser.objects.filter(pk=agent.pk).update(ldap_failures=3, ldap_locked_until=self.locked_until(minutes=35))
        page = self.client.get(url("user_ldap_link", pk=agent.pk))
        self.assertContains(page, "un seul nouvel essai de mot de passe")
        self.lookup.return_value = found(external_id=agent.external_id)
        self.assertRedirects(self.link(agent), url("user_edit", pk=agent.pk))
        agent.refresh_from_db()
        self.assertEqual((agent.ldap_failures, agent.ldap_locked_until), (2, None))
        # Une autre entrée : nouveau compteur dans l'annuaire, remise à zéro.
        StaffUser.objects.filter(pk=agent.pk).update(ldap_failures=3, ldap_locked_until=self.locked_until(minutes=35))
        self.lookup.return_value = found()
        self.link(agent)
        agent.refresh_from_db()
        self.assertEqual((agent.ldap_failures, agent.ldap_locked_until), (0, None))

    def test_meme_entree_sans_suspension_le_texte_ne_promet_pas_un_seul_essai(self):
        # Compte NON suspendu (1 refus, N = 3) : la re-liaison à la même entrée garde le compteur (2 essais restent),
        # elle ne le ramène pas à « un seul essai ». La page doit donc soumettre l'essai rendu à la suspension, comme
        # le message de « Débloquer le compte ».
        agent = make_ldap_agent()
        StaffUser.objects.filter(pk=agent.pk).update(ldap_failures=1)
        page = self.client.get(url("user_ldap_link", pk=agent.pk))
        text = html.unescape(page.content.decode())
        self.assertIn("le compteur de l'annuaire n'est pas remis à zéro", text)
        self.assertIn("si la connexion par l'annuaire était bloquée, un seul nouvel essai de mot de passe", text)
        [point] = [item for item in page.context["points"] if "un seul nouvel essai" in item]
        self.assertFrenchPunctuation(point)
        self.lookup.return_value = found(external_id=agent.external_id)
        self.assertRedirects(self.link(agent), url("user_edit", pk=agent.pk))
        agent.refresh_from_db()
        self.assertEqual((agent.ldap_failures, agent.ldap_locked_until), (1, None))

    def test_refus_selon_la_reponse_de_l_annuaire(self):
        for status, field, message in [
            ("not_found", "address", DIRECTORY_NOT_FOUND),
            ("ambiguous", "address", DIRECTORY_AMBIGUOUS),
            ("unavailable", "__all__", DIRECTORY_UNAVAILABLE),
            ("service_rejected", "__all__", DIRECTORY_UNAVAILABLE),
            ("misconfigured", "__all__", DIRECTORY_UNAVAILABLE),
        ]:
            with self.subTest(status=status):
                self.lookup.return_value = DirectoryResult(status)
                response = self.link(self.agent)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["form"].errors[field], [message])
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.is_local)
        self.assertEqual(self.emails(self.agent), [])

    def test_entree_deja_reliee_a_un_autre_compte(self):
        other = make_ldap_agent()
        self.lookup.return_value = found(external_id=other.external_id)
        response = self.link(self.agent)
        self.assertEqual(response.context["form"].errors["address"], [services.ENTRY_ALREADY_LINKED])
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).is_local)

    def test_conflits_au_moment_de_l_enregistrement(self):
        for error, field in [
            (ValueError(services.ENTRY_ALREADY_LINKED), "__all__"),
            (IntegrityError("staffuser_external_id_unique"), "address"),
        ]:
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(services, "switch_auth_source", side_effect=error):
                    response = self.link(self.agent)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors[field])
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).is_local)

    def test_le_dernier_administrateur_local_reste_local(self):
        # Un autre administrateur local existe : un administrateur peut être relié à l'annuaire (version 1.1.0).
        other_admin = self.make_agent(role=Role.ADMIN)
        self.assertEqual(self.link(other_admin).status_code, 302)
        self.assertEqual(StaffUser.objects.get(pk=other_admin.pk).auth_source, LDAP)
        # self.admin est maintenant le dernier administrateur local actif : c'est le compte de secours.
        self.lookup.reset_mock()
        page = self.client.get(url("user_ldap_link", pk=self.admin.pk))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "dernier administrateur local actif")
        self.assertNotContains(page, 'name="address"')
        response = self.link(self.admin)
        self.assertRedirects(response, url("user_edit", pk=self.admin.pk))
        self.assertIn(services.last_local_admin_message(), messages_of(response))
        self.lookup.assert_not_called()
        self.assertTrue(StaffUser.objects.get(pk=self.admin.pk).is_local)
    def test_compte_desactive(self):
        self.agent.is_active = False
        self.agent.save(update_fields=["is_active"])
        response = self.link(self.agent)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).auth_source, LDAP)
        self.assertEqual(self.emails(self.agent), [])
        self.assertIn("aucun e-mail", messages_of(response)[0])

    def test_limite_d_envois_d_e_mails(self):
        with mock.patch.object(views_admin.security, "allow", return_value=False):
            response = self.link(self.agent)
        self.assertContains(response, "Trop d&#x27;envois")
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).is_local)

    def test_jeton_csrf_exige(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        response = client.post(url("user_ldap_link", pk=self.agent.pk), {"address": self.agent.email})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).is_local)
        self.lookup.assert_not_called()


# ---------------------------------------------------------------------------
# Page « Repasser en local » (section 9.4)
# ---------------------------------------------------------------------------


class UnlinkPageTests(AdminLdapTestCase):
    def setUp(self):
        super().setUp()
        self.ldap_agent = make_ldap_agent(full_name="Agent Annuaire")

    def test_confirmation_sans_effet(self):
        response = self.client.get(url("user_ldap_unlink", pk=self.ldap_agent.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Avant de confirmer")
        self.assertContains(response, "Une invitation est envoyée à")
        self.assertContains(response, "Sa double authentification est conservée.")
        self.assertEqual(StaffUser.objects.get(pk=self.ldap_agent.pk).auth_source, LDAP)
        page = inspect(response)
        self.assertEqual(page.h1, 1)
        self.assertTrue(all(form["csrf"] for form in page.forms if form["method"] == "post"))

    def test_retour_en_local(self):
        session = open_session(self.ldap_agent)
        response = self.client.post(url("user_ldap_unlink", pk=self.ldap_agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.ldap_agent.pk))
        agent = StaffUser.objects.get(pk=self.ldap_agent.pk)
        self.assertEqual((agent.auth_source, agent.external_id), (LOCAL, ""))
        self.assertFalse(agent.has_usable_password())
        self.assertTrue(agent.has_mfa)
        self.assertFalse(session_exists(session))
        [mail] = self.emails(agent)
        self.assertEqual(mail.kind, "staff_invitation")
        self.assertIn("/gestion/invitation/", mail.body_text)
        event = self.events("admin_auth_source_changed").get(user=agent)
        self.assertEqual(event.detail["changes"]["auth_source"], {"old": "ldap", "new": "local"})
        self.assertEqual(event.detail["by"], self.admin.pk)
        [text] = messages_of(response)
        self.assertIn("c'est de nouveau un compte local", text)
        self.assertIn(f"Une invitation part dans quelques minutes à {agent.email}", text)
        self.assertFrenchPunctuation(text)
        # La fiche propose maintenant l'invitation, plus le retour en local.
        fiche = self.client.get(url("user_edit", pk=agent.pk))
        self.assertContains(fiche, "Invitation en attente")
        self.assertNotContains(fiche, url("user_ldap_unlink", pk=agent.pk))

    def test_compte_desactive_sans_invitation(self):
        StaffUser.objects.filter(pk=self.ldap_agent.pk).update(is_active=False)
        page = self.client.get(url("user_ldap_unlink", pk=self.ldap_agent.pk))
        self.assertContains(page, "aucune invitation n&#x27;est envoyée")
        response = self.client.post(url("user_ldap_unlink", pk=self.ldap_agent.pk))
        self.assertTrue(StaffUser.objects.get(pk=self.ldap_agent.pk).is_local)
        self.assertEqual(self.emails(self.ldap_agent), [])
        self.assertIn("aucune invitation n'a été envoyée", messages_of(response)[0])

    def test_compte_deja_local(self):
        page = self.client.get(url("user_ldap_unlink", pk=self.agent.pk))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Ce compte est déjà un compte local.")
        self.assertNotContains(page, "Repasser en compte local</button>")
        response = self.client.post(url("user_ldap_unlink", pk=self.agent.pk))
        self.assertRedirects(response, url("user_edit", pk=self.agent.pk))
        self.assertIn(services.ALREADY_LOCAL, messages_of(response))
        self.assertFalse(self.events("admin_auth_source_changed").exists())
        self.assertTrue(StaffUser.objects.get(pk=self.agent.pk).has_usable_password())

    def test_limite_d_envois_d_e_mails(self):
        with mock.patch.object(views_admin.security, "allow", return_value=False):
            response = self.client.post(url("user_ldap_unlink", pk=self.ldap_agent.pk))
        self.assertIn(views_admin.TOO_MANY_MAILS, messages_of(response))
        self.assertEqual(StaffUser.objects.get(pk=self.ldap_agent.pk).auth_source, LDAP)

    def test_jeton_csrf_exige(self):
        client = login(Client(enforce_csrf_checks=True), self.admin)
        self.assertEqual(client.post(url("user_ldap_unlink", pk=self.ldap_agent.pk)).status_code, 403)
        self.assertEqual(StaffUser.objects.get(pk=self.ldap_agent.pk).auth_source, LDAP)


# ---------------------------------------------------------------------------
# Droits d'accès aux deux pages
# ---------------------------------------------------------------------------


class LdapPagesAccessTests(AdminLdapTestCase):
    def test_les_deux_pages_sont_dans_les_tables_de_routes(self):
        names = {name for name, _kwargs in CONFIRM_ROUTES}
        self.assertLessEqual({"user_ldap_link", "user_ldap_unlink"}, names)

    def test_reservees_aux_administrateurs(self):
        ldap_agent = make_ldap_agent()
        for role in (Role.READER, Role.PROFESSOR, Role.MANAGER):
            client = login(Client(), self.make_agent(role=role, teacher=self.teacher))
            for name in ("user_ldap_link", "user_ldap_unlink"):
                for target in (self.agent, ldap_agent):
                    with self.subTest(role=role, page=name, target=target.pk):
                        self.assertEqual(client.get(url(name, pk=target.pk)).status_code, 403)
                        self.assertEqual(client.post(url(name, pk=target.pk)).status_code, 403)
        anonymous = Client()
        for name in ("user_ldap_link", "user_ldap_unlink"):
            response = anonymous.get(url(name, pk=ldap_agent.pk))
            self.assertEqual(response.status_code, 302)
            self.assertIn("/gestion/connexion", response["Location"])
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).auth_source, LOCAL)
        self.assertEqual(StaffUser.objects.get(pk=ldap_agent.pk).auth_source, LDAP)
        self.lookup.assert_not_called()

    def test_identifiant_inconnu(self):
        for name in ("user_ldap_link", "user_ldap_unlink"):
            self.assertEqual(self.client.get(url(name, pk=999999)).status_code, 404)

    def test_les_autres_methodes_sont_refusees(self):
        for name in ("user_ldap_link", "user_ldap_unlink"):
            self.assertEqual(self.client.put(url(name, pk=self.agent.pk)).status_code, 405)


# ---------------------------------------------------------------------------
# Journal de sécurité et file d'e-mails
# ---------------------------------------------------------------------------


class LabelsTests(AdminLdapTestCase):
    def test_libelles_des_nouveaux_evenements_et_details(self):
        for kind in (
            "admin_auth_source_changed",
            "admin_ldap_relinked",
            "ldap_unavailable",
            "ldap_service_rejected",
            "ldap_config_error",
            "ldap_identity_mismatch",
            "ldap_check_bind",
        ):
            with self.subTest(kind=kind):
                self.assertIn(kind, views_admin.EVENT_LABELS)
                self.assertFrenchPunctuation(views_admin.EVENT_LABELS[kind])
        for key in ("source", "sessions_closed", "cause", "step", "problem", "detail"):
            self.assertIn(key, views_admin.DETAIL_LABELS)
        for field in ("auth_source", "external_id"):
            self.assertIn(field, views_admin.FIELD_LABELS)
        self.assertEqual(views_admin.MAIL_KIND_LABELS["staff_ldap_welcome"], "Activation d'un compte de l'annuaire")

    def test_le_journal_affiche_une_bascule_en_clair(self):
        services.switch_auth_source(self.agent, LDAP, external_id=new_external_id(), by=self.admin)
        html = self.client.get(url("security")).content.decode()
        self.assertIn("Mode de connexion modifié", html)
        self.assertIn(f"Mode de connexion{NBSP}: Compte local → Annuaire de la collectivité", html)
        self.assertIn(f"Identifiant dans l&#x27;annuaire{NBSP}: aucun → objectGUID:", html)
        self.assertIn(f"Sessions fermées{NBSP}: 0", html)
        self.assertIn(f"Par{NBSP}: {self.admin.full_name}", html)

    def test_le_journal_traduit_la_source(self):
        security.log_event("invitation_sent", None, user=self.agent, source="ldap")
        html = self.client.get(url("security")).content.decode()
        self.assertIn(f"Mode de connexion{NBSP}: Annuaire de la collectivité", html)

    def test_le_journal_nomme_la_suspension_par_l_annuaire(self):
        # account_locked (codes faux ou budget de l'annuaire) s'affichait sous son nom brut.
        security.log_event("account_locked", None, user=self.agent, minutes=35, failures=3, source="ldap")
        html = self.client.get(url("security")).content.decode()
        self.assertIn("Compte bloqué (trop d&#x27;essais)", html)
        self.assertIn(f"Durée (minutes){NBSP}: 35", html)
        self.assertIn(f"Échecs{NBSP}: 3", html)
        self.assertIn(f"Mode de connexion{NBSP}: Annuaire de la collectivité", html)
        self.assertFrenchPunctuation(views_admin.EVENT_LABELS["account_locked"])

    def test_la_file_d_e_mails_nomme_l_e_mail_d_activation(self):
        make_mail(kind="staff_ldap_welcome", to="agent@example.fr")
        response = self.client.get(url("mail"), {"state": "tous"})
        self.assertContains(response, "Activation d&#x27;un compte de l&#x27;annuaire")
        self.assertContains(response, "agent@example.fr")  # adresse d'un agent : toujours visible


# ---------------------------------------------------------------------------
# check_admin_guard inchangé (D18) et typographie
# ---------------------------------------------------------------------------


class AdminGuardRegressionTests(AdminLdapTestCase):
    """Le garde-fou du dernier administrateur est inchangé : mêmes paramètres, mêmes messages."""

    def guard(self, **overrides):
        values = dict(
            pk=self.admin.pk,
            role=Role.ADMIN,
            is_active=True,
            new_role=Role.READER,
            new_active=True,
            acting_user=None,
        )
        values.update(overrides)
        with self.assertRaises(GuardError) as caught:
            check_admin_guard(**values)
        return str(caught.exception)

    def test_signature_inchangee(self):
        self.assertEqual(
            str(pyinspect.signature(check_admin_guard)),
            "(*, pk, role, is_active, new_role, new_active, acting_user, lock=False)",
        )

    def test_messages_inchanges(self):
        self.assertEqual(
            self.guard(acting_user=self.admin, new_active=False), "Vous ne pouvez pas désactiver votre propre compte."
        )
        self.assertEqual(
            self.guard(acting_user=self.admin),
            "Vous ne pouvez pas vous retirer vous-même le rôle d'administrateur. Demandez-le à un autre administrateur.",
        )
        self.assertEqual(
            self.guard(),
            "Ce compte est le dernier administrateur actif. Créez ou activez d'abord un autre administrateur\u00a0: "
            "l'application ne doit jamais se retrouver sans administrateur.",
        )

    def test_messages_inchanges_dans_les_pages(self):
        data = account_data(email=self.admin.email, full_name=self.admin.full_name, role="manager")
        response = self.client.post(url("user_edit", pk=self.admin.pk), data)
        self.assertIn(
            "Vous ne pouvez pas vous retirer vous-même le rôle d'administrateur. Demandez-le à un autre administrateur.",
            response.context["form"].errors["profile"],
        )
        response = self.client.post(url("user_deactivate", pk=self.admin.pk))
        self.assertIn("Vous ne pouvez pas désactiver votre propre compte.", messages_of(response))


class TypographyTests(AdminLdapTestCase):
    def test_gabarits(self):
        """Espace insécable avant « : », « ; », « ? » et « ! » dans le texte des gabarits touchés."""
        for name in (
            "admin_user_ldap_link.html",
            "admin_user_ldap_unlink.html",
            "admin_user_form.html",
            "admin_users.html",
        ):
            text = (TEMPLATES_DIR / name).read_text(encoding="utf-8")
            text = re.sub(r"\{% comment %\}.*?\{% endcomment %\}", "", text, flags=re.S)
            text = re.sub(r"\{[{%#].*?[}%#]\}", "", text)
            text = re.sub(r"<[^>]+>", "", text)
            with self.subTest(template=name):
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9] [?!;]")
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)] :(?!//)")

    def test_messages(self):
        for text in (DIRECTORY_NOT_FOUND, DIRECTORY_AMBIGUOUS, DIRECTORY_UNAVAILABLE, EMAIL_TAKEN):
            self.assertFrenchPunctuation(text)
        for name in ("user_ldap_link", "user_ldap_unlink"):
            for target in (self.agent, make_ldap_agent()):
                with self.subTest(page=name, target=target.pk):
                    response = self.client.get(url(name, pk=target.pk))
                    context = response.context
                    for text in [
                        context.get("page_title", ""),
                        context.get("lead") or "",
                        *(context.get("points") or []),
                    ]:
                        self.assertFrenchPunctuation(text)
        form = self.client.get(url("user_create")).context["form"]
        for field in form.fields.values():
            self.assertFrenchPunctuation(str(field.help_text))
            for _value, label in getattr(field, "choices", []):
                self.assertFrenchPunctuation(str(label))
