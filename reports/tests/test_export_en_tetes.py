"""Export complet : les en-têtes de chaque fichier CSV sont figés.

Un tableur, une requête Power Query ou un script de la DSI repère les colonnes par leur en-tête. Renommer un en-tête
est un changement incompatible : reports/EXPORT.md promet alors d'augmenter `format_version` et de l'annoncer
(« Évolution du format »). Ce test échoue à tout renommage, ajout ou retrait de colonne : la liste attendue se met à
jour en même temps que la version du format et que EXPORT.md, jamais seule. Version 2 (0.7.0) : sept en-têtes renommés
pour suivre les noms de l'application, et une colonne de durée ajoutée à la fin de deux fichiers. Version 3 (constat
EXP-07 de l'audit du 21/12/2026) : cinq fichiers ajoutés et le profil de chaque compte, en dernière colonne de
comptes-agents.csv ; aucun en-tête existant renommé.
"""

import csv
import io

from reports import fulldump
from reports.tests.test_export_all import ExportTestCase

DURATION = "Durée d'un rendez-vous (minutes ; vide = durée habituelle du professeur)"
CATEGORY = "Catégorie (identifiant ; vide = catégorie de base)"
COLOR = "Couleur propre (vide = celle de la catégorie)"
SERIES = "Série (même valeur pour toutes les dates répétées chaque semaine)"

EXPECTED = {
    "professeurs.csv": [
        "Identifiant", "Nom affiché", "Discipline", "Durée habituelle d'un rendez-vous (minutes)", "Couleur",
        "Réservation ouverte", "Ordre dans la liste", "E-mail de notification", "E-mail à chaque événement",
        "Récapitulatif quotidien", "Heure du récapitulatif", "Créé le",
    ],
    "instruments.csv": [
        "Identifiant", "Libellé", "Actif", "Ordre", "Retiré de la liste (gardé pour les anciens rendez-vous)",
    ],
    "classes.csv": ["Identifiant", "Libellé", "Actif", "Ordre"],
    "comptes-agents.csv": [
        "Identifiant", "E-mail", "Nom complet", "Rôle", "Professeur associé", "Tous les agendas",
        "Droit de voir les coordonnées (none = aucune, own = de ses rendez-vous, all = toutes)", "Actif",
        "Mode de connexion (local = compte local, ldap = annuaire)", "Double authentification activée le", "Créé le",
        "Agendas choisis (professeurs)", "Professeurs gérés en plus",
        "Profil de droits (identifiant, voir profils-de-droits.csv)",
    ],
    "horaires-hebdomadaires.csv": [
        "Identifiant", "Professeur", "Jour (0 = lundi)", "Début", "Fin", "Valable à partir du", "Valable jusqu'au",
        DURATION,
    ],
    "ouvertures-et-fermetures.csv": [
        "Identifiant", "Professeur", "Type (open = créneaux ponctuels ou prioritaires, closed = fermeture)", "Début",
        "Fin", "Motif", "Créé par (compte)", "Créé le", "Créneaux prioritaires", "Proposés en priorité aux",
        "Remplacement d'un « Non » possible jusqu'à (heures avant ; vide = jamais)", CATEGORY, COLOR, SERIES,
        DURATION,
    ],
    "rendez-vous.csv": [
        "Identifiant", "Référence", "Professeur (identifiant)", "Professeur", "Début", "Fin",
        "Statut (confirmed, attended, absent, cancelled, pending, claim)", "Origine (public, staff)",
        "Nom de l'élève", "Prénom de l'élève", "Instrument", "Classe (n'est plus demandée)", "E-mail de contact",
        "Téléphone", "Version", "Créé le", "Modifié le", "Annulé le", "Motif d'annulation", "Anonymisé le",
        "À confirmer avant", "Confirmé par la famille le", "Créneau prioritaire (proposé en priorité aux)",
        "Réponse à la question du créneau prioritaire (yes = oui, no = non)",
        "Remplacé par le rendez-vous (identifiant)", CATEGORY, COLOR,
    ],
    "historique.csv": [
        "Identifiant", "Rendez-vous (identifiant)", "Rendez-vous (référence)", "Date", "Auteur (family, staff, system)",
        "Compte de l'auteur", "Nom de l'auteur", "Action", "Détail",
    ],
    "rapports-enregistres.csv": [
        "Identifiant", "Nom", "Propriétaire (compte)", "Partagé", "Configuration", "Créé le", "Modifié le",
    ],
    "creneaux-personnels.csv": [
        "Identifiant", "Professeur", "Début", "Fin", "Titre", "Note", "Bloque les réservations",
        "Ajouté par (compte)", "Ajouté par (nom, si le compte a été supprimé)", "Ajouté le", "Modifié le", CATEGORY,
        COLOR, SERIES,
    ],
    "categories-agenda.csv": [
        "Identifiant", "Professeur (vide = commune à tous les agendas)", "Nom", "Couleur", "Créée par (compte)",
        "Créée le", "Modifiée le",
    ],
    "abonnements-outlook.csv": [
        "Identifiant", "Professeur", "Professeur (nom)", "Créneaux personnels compris", "Adresse créée le",
        "Adresse active",
    ],
    # Version 3 : fichiers ajoutés.
    "profils-de-droits.csv": [
        "Identifiant", "Code", "Nom du profil", "Pour qui", "Ordre", "Administration du site",
        "Rendez-vous des familles (none = aucun accès, read = lecture, write = modification)",
        "Disponibilités et créneaux personnels (none, read, write)",
        "Coordonnées des familles (none = aucune, own = de ses rendez-vous, all = toutes)",
        "Statistiques (none, read, write)", "Annuler plusieurs rendez-vous en une fois",
        "Agendas qu'il modifie (seen = tous ceux qu'il voit, own = le sien et ceux qu'il gère en plus)",
        "Fiches des professeurs (none, read, write)", "Comptes des agents (none, read, write)",
        "Réglages du site, e-mails et adresses bloquées (none, read, write)",
        "Données personnelles des familles et journaux (none, read, write)", "Créé le",
    ],
    "textes-du-site.csv": [
        "Identifiant", "Texte (code)", "Texte affiché", "Modifié le", "Modifié par (compte)", "Modifié par (nom)",
    ],
    "adresses-bloquees.csv": [
        "Identifiant", "Type (address = adresse e-mail, domain = domaine)", "Adresse ou domaine", "Motif",
        "Ajoutée par (compte)", "Ajoutée par (nom, si le compte a été supprimé)", "Ajoutée le",
    ],
    "demandes-des-familles.csv": [
        "Identifiant", "Rendez-vous (identifiant)", "Rendez-vous (référence)",
        "Demande (access = copie de ses données, rectification = correction, erasure = effacement)",
        "Précisions de la famille (effacées une fois la demande traitée)",
        "Adresse e-mail au moment de la demande (effacée une fois la demande traitée)", "Reçue le",
        "Traitée le (vide = à traiter)",
        "Traitée par (compte)", "Traitée par (nom)",
    ],
    "demandes-rgpd-traitees.csv": [
        "Identifiant", "Type (erasure = effacement, access = accès)", "Numéro de la demande", "Traitée par (compte)",
        "Traitée par (nom)", "Traitée le",
        "Recherche par (reference = référence, email = adresse ; jamais la valeur cherchée)", "Nombres",
        "Rendez-vous concernés (références)",
    ],
    "parametres.csv": ["Paramètre", "Valeur"],
}

# En-têtes d'avant la version 2 : ils ne reviennent pas (ce sont des textes visibles, aux noms de l'application).
FORMER = [
    "Durée par défaut (minutes)",
    "Proposé au public",
    "Ordre d'affichage",
    "Périmètre : tous les professeurs",
    "Accès aux coordonnées",
    "Périmètre (professeurs)",
    "Type (open = ouverture, closed = fermeture)",
]


def header_of(archive, name):
    return next(csv.reader(io.StringIO(archive.read(name).decode("utf-8-sig")), delimiter=";"))


class CsvHeadersTests(ExportTestCase):
    def test_en_tetes_de_chaque_fichier(self):
        archive, _response = self.zip_export()
        self.assertEqual(sorted(archive.namelist()), sorted([*EXPECTED, "LISEZMOI.txt"]))
        for name, expected in EXPECTED.items():
            with self.subTest(fichier=name):
                self.assertEqual(header_of(archive, name), expected)

    def test_version_du_format_et_anciens_en_tetes(self):
        self.assertEqual(fulldump.FORMAT_VERSION, 3)
        archive, _response = self.zip_export()
        self.assertIn("Export complet Rendevo (format_version 3).", archive.read("LISEZMOI.txt").decode("utf-8"))
        headers = [label for name in EXPECTED for label in header_of(archive, name)]
        for label in FORMER:
            self.assertNotIn(label, headers)
        data, _response = self.json_export()
        self.assertEqual(data["format_version"], 3)
        # Les clés JSON ne changent pas ; la durée est une clé ajoutée.
        self.assertIn("duration", data["weekly_availabilities"][0])
        self.assertEqual(
            [name for name, _lookup, _label in fulldump.TEACHER_FIELDS][:7],
            ["id", "display_name", "discipline", "default_duration", "color", "active", "position"],
        )
