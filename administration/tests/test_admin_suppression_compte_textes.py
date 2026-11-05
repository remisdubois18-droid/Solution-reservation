"""Suppression d'un compte (version 0.4.1), relecture 1 : des textes exacts partout où la suppression est évoquée.

- Fiche d'un professeur dont le compte a servi : la note (et le message de refus) donne aussi le chemin « désactiver,
  puis supprimer définitivement ce compte » ; une fois le compte supprimé, le professeur sans rendez-vous redevient
  supprimable.
- Page de confirmation : durée de conservation dite ligne par ligne (« 12 mois après avoir été écrite »), une seule
  fois quand les deux durées sont égales ; « son mot de passe » seulement s'il en a un ; tournure neutre pour
  l'adresse de notification.
- Page de refus : titre sans question ; « pour l'instant » seulement pour un compte actif, jamais pour le sien.
- Filtre « Agent » du journal des consultations : pas deux parenthèses à la suite.
- Réglage des domaines : « (facultatif) » une seule fois (le libellé le dit déjà).
- Export complet : le LISEZMOI explique une colonne de compte vide.
- Guide de l'administrateur et mesures de sécurité à jour.
"""

import html
import io
import pathlib
import re
import zipfile

from django.conf import settings
from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from administration.tests.test_admin_suppression_compte import NAME, DeletionTestCase
from core import timeutils
from core.models import DataAccessLog, SiteSettings, StaffUser, Teacher
from core.tests.factories import make_user
from reports import fulldump

Role = StaffUser.Role
NBSP = " "


def text(response):
    """Texte de la page, entités décodées et espaces insécables remplacées par des espaces."""
    return html.unescape(response.content.decode()).replace(NBSP, " ")


def heading(response, level):
    found = re.search(rf"<h{level}[^>]*>(.*?)</h{level}>", response.content.decode(), re.S)
    return html.unescape(found.group(1)).replace(NBSP, " ").strip() if found else ""


# ---------------------------------------------------------------------------
# Fiche d'un professeur dont le compte a déjà servi
# ---------------------------------------------------------------------------


class TeacherWithUsedAccountTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.mistaken = Teacher.objects.create(display_name="Hugo Bernard", discipline="Cor", position=7)
        self.account = make_user(Role.PROFESSOR, teacher=self.mistaken)
        self.account.full_name = "Hugo Bernard"
        self.account.last_login = timeutils.now()  # le compte a servi
        self.account.save(update_fields=["full_name", "last_login"])

    def test_la_note_donne_le_chemin_de_la_suppression_du_compte(self):
        page = text(self.client.get(url("teacher_edit", pk=self.mistaken.pk)))
        self.assertIn("un compte associé a déjà servi", page)
        self.assertIn("désactivez son compte (bouton « Voir le compte »), puis supprimez-le définitivement", page)
        self.assertIn("changez son rôle ou retirez-lui ce professeur associé", page)
        self.assertIn("le bouton « Supprimer ce professeur » apparaîtra ensuite ici", page)
        self.assertNotIn(url("teacher_delete", pk=self.mistaken.pk), page)

    def test_le_message_de_refus_aussi(self):
        response = self.client.post(url("teacher_delete", pk=self.mistaken.pk))
        message = " ".join(messages_of(response)).replace(NBSP, " ")
        self.assertIn("désactivez son compte, puis supprimez-le définitivement depuis sa fiche", message)
        self.assertTrue(Teacher.objects.filter(pk=self.mistaken.pk).exists())

    def test_apres_la_suppression_du_compte_le_professeur_redevient_supprimable(self):
        self.client.post(url("user_deactivate", pk=self.account.pk))
        self.client.post(url("user_delete", pk=self.account.pk))
        self.assertFalse(StaffUser.objects.filter(pk=self.account.pk).exists())
        page = text(self.client.get(url("teacher_edit", pk=self.mistaken.pk)))
        self.assertIn("Ce professeur n'a ni rendez-vous ni compte associé", page)
        self.assertIn(url("teacher_delete", pk=self.mistaken.pk), page)
        self.assertEqual(self.client.get(url("teacher_delete", pk=self.mistaken.pk)).status_code, 200)
        self.client.post(url("teacher_delete", pk=self.mistaken.pk))
        self.assertFalse(Teacher.objects.filter(pk=self.mistaken.pk).exists())


# ---------------------------------------------------------------------------
# Page de confirmation
# ---------------------------------------------------------------------------


class ConfirmationTextTests(DeletionTestCase):
    def page(self, account=None):
        return text(self.client.get(url("user_delete", pk=(account or self.agent).pk)))

    def test_duree_de_conservation_ligne_par_ligne_dite_une_fois(self):
        page = self.page()
        self.assertIn(
            "Comme d'habitude, chaque ligne du journal de sécurité et du journal des consultations est effacée "
            "12 mois après avoir été écrite.",
            page,
        )
        self.assertNotIn("au bout de", page)
        self.assertEqual(page.count("12 mois"), 1)

    def test_durees_differentes(self):
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(access_log_retention_months=6)
        page = self.page()
        self.assertIn(
            "chaque ligne du journal de sécurité est effacée 12 mois après avoir été écrite, et chaque ligne du "
            "journal des consultations 6 mois après.",
            page,
        )

    def test_mot_de_passe_seulement_s_il_en_a_un(self):
        self.assertIn(f"Le compte d'{NAME}, son mot de passe, son rôle", self.page())
        invited = make_user(Role.READER, is_active=False)
        invited.set_unusable_password()  # invitation jamais acceptée
        invited.save()
        page = self.page(invited)
        self.assertIn(f"Le compte d'{invited.full_name}, son rôle", page)
        self.assertNotIn("son mot de passe", page)

    def test_adresse_de_notification_tournure_neutre(self):
        self.teacher.notification_email = "alice.martin@example.invalid"
        self.teacher.save(update_fields=["notification_email"])
        self.agent.role = Role.PROFESSOR
        self.agent.teacher = self.teacher
        self.agent.save(update_fields=["role", "teacher"])
        page = self.page()
        self.assertIn("(alice.martin@example.invalid), retirée de sa fiche : aucun e-mail n'y part plus", page)
        self.assertIn("Si ce professeur reprend ses rendez-vous, créez-lui un nouveau compte", page)
        self.assertNotIn("S'il reprend", page)
        self.assertNotIn(" il ne recevait", page)


# ---------------------------------------------------------------------------
# Page de refus
# ---------------------------------------------------------------------------


class RefusalPageTests(DeletionTestCase):
    def test_son_propre_compte_sans_pour_l_instant(self):
        response = self.client.get(url("user_delete", pk=self.admin.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(heading(response, 1), f"Supprimer le compte d'{self.admin.full_name}")
        self.assertEqual(heading(response, 2), "Suppression impossible")
        self.assertNotIn("pour l'instant", text(response))
        self.assertIn("Vous ne pouvez pas supprimer votre propre compte.", text(response))

    def test_compte_actif_pour_l_instant(self):
        other = make_user(Role.READER)
        response = self.client.get(url("user_delete", pk=other.pk))
        self.assertEqual(heading(response, 1), f"Supprimer le compte d'{other.full_name}")
        self.assertEqual(heading(response, 2), "Suppression impossible pour l'instant")

    def test_la_confirmation_garde_sa_question(self):
        response = self.client.get(url("user_delete", pk=self.agent.pk))
        self.assertEqual(heading(response, 1), f"Supprimer définitivement le compte d'{NAME} ?")
        self.assertEqual(heading(response, 2), "Avant de confirmer")


# ---------------------------------------------------------------------------
# Filtre « Agent », réglage des domaines, export complet
# ---------------------------------------------------------------------------


class AccessLogFilterTests(DeletionTestCase):
    def test_compte_supprime_sans_deux_parentheses(self):
        DataAccessLog.objects.create(user=self.agent, kind=DataAccessLog.Kind.DETAIL, references=["ABCD2345"], count=1)
        self.client.post(url("user_delete", pk=self.agent.pk))
        response = self.client.get(url("access_log"))
        labels = [label for _, label in response.context["filter_form"].fields["agent"].choices]
        self.assertIn(f"{NAME}, compte supprimé ({self.email})", labels)
        self.assertFalse([label for label in labels if ") (" in label])


class NotificationDomainsHelpTests(AdminTestCase):
    def test_facultatif_dit_une_seule_fois(self):
        self.teacher.notification_email = "alice@messagerie.example"
        self.teacher.save(update_fields=["notification_email"])
        response = self.client.get(url("settings"))
        help_text = response.context["form"].fields["notification_domains"].help_text
        self.assertTrue(help_text.startswith("Les e-mails aux professeurs citent le nom"), help_text)
        self.assertNotIn("acultatif", help_text)
        page = text(response)
        self.assertNotIn("Facultatif.", page)
        self.assertNotIn("délégué à la protection des données, du domaine", page)
        # Note sous le réglage (domaines enregistrés) : « Si vous voulez » suffit.
        self.assertIn("indiquez son domaine dans le champ ci-dessus.", page)
        self.assertNotIn("ci-dessus (facultatif)", page)


class ExportReadmeTests(AdminTestCase):
    def test_le_lisezmoi_explique_une_colonne_de_compte_vide(self):
        readme = fulldump.readme_bytes().decode("utf-8").replace(NBSP, " ")
        self.assertIn("Comptes supprimés : une case vide", readme)
        self.assertIn("désigne un compte d'agent supprimé depuis", readme)
        # Les colonnes citées sont bien celles des fichiers CSV.
        exception_labels = [label for _, _, label in fulldump.EXCEPTION_FIELDS]
        event_labels = [label for _, _, label in fulldump.EVENT_FIELDS]
        for label, labels in (
            ("Créé par (compte)", exception_labels),
            ("Compte de l'auteur", event_labels),
            ("Nom de l'auteur", event_labels),
        ):
            with self.subTest(label=label):
                self.assertIn(label, labels)
                self.assertIn(f"« {label} »", readme)
        files = dict(fulldump.CSV_FILES)
        self.assertIn("ouvertures-et-fermetures.csv", readme)
        self.assertEqual(files["ouvertures-et-fermetures"], "availability_exceptions")
        self.assertIn("historique.csv", readme)
        self.assertEqual(files["historique"], "booking_events")

    def test_le_fichier_csv_le_contient(self):
        response = self.client.post(reverse("reports:export_all"), {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        archive = zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))
        self.assertIn("Comptes supprimés", archive.read("LISEZMOI.txt").decode("utf-8"))


# ---------------------------------------------------------------------------
# Documentation
# ---------------------------------------------------------------------------


class DocumentationTests(AdminTestCase):
    def read(self, path):
        return (pathlib.Path(settings.BASE_DIR) / path).read_text(encoding="utf-8")

    def test_guide_un_compte_qui_a_servi_peut_etre_supprime(self):
        guide = " ".join(self.read("docs/utilisateur/guide-administrateur.md").split())
        self.assertNotIn("ne se supprime jamais", guide)
        self.assertIn("Un compte qui a déjà servi ne part pas avec le professeur", guide)

    def test_mesures_suppression_parmi_les_operations_a_code_recent(self):
        lines = self.read("docs/securite/mesures.md").splitlines()
        line = next(line for line in lines if "**Double authentification récente**" in line)
        self.assertIn("suppression définitive d'un compte désactivé", line)
        self.assertIn("`administration/views_accounts_delete.py`", line)

    def test_retour_arriere_et_demandes_rgpd(self):
        changelog = " ".join(self.read("CHANGELOG.md").split("## [0.4.0]")[0].split())
        self.assertIn("ne traitez pas de demande d'accès ou d'effacement", changelog)
        migration = self.read("core/migrations/0016_noms_des_comptes_supprimes.py")
        self.assertIn("ne traitez pas de demande d'accès ou", migration)
