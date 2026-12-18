"""Noms retenus par le propriétaire (version 0.7.0-rc2), vérifiés dans toute l'application à l'intégration.

- Les libellés du modèle (migration core 0027) disent les noms retenus : `get_…_display` (extrait pour une demande
  d'accès, par exemple) n'affiche plus « À envoyer », « Échec définitif », « File des e-mails », « Liste de blocage »,
  « de son périmètre ».
- L'export complet garde la durée propre de chaque horaire habituel et de chaque ajout de créneaux ponctuels.
- Le rappel d'un agent pour des créneaux ponctuels ou prioritaires les nomme ainsi.
- Aucun ancien nom de la liste ci-dessous ne reste dans ce qui s'affiche : gabarits (hors {% comment %} et {# #}),
  chaînes Python (hors docstrings et commentaires) et scripts (hors commentaires) des modules de l'application. La
  recherche ne tient pas compte des majuscules : un titre, un bouton ou un début de phrase écrit l'ancien nom avec une
  majuscule (« Planning du professeur », « Ouverture ponctuelle »).
- État d'un professeur sans accord (choix du propriétaire du 1er décembre 2026) : « Réservation ouverte » et « Hors
  réservation » remplacent « Proposé aux familles » et « Retiré de la réservation », y compris dans une phrase (« est
  retiré de la réservation », « le remettre dans la réservation ») ; les boutons « Retirer de la réservation » et
  « Remettre dans la réservation » ne changent pas. La fenêtre de l'agenda dit « Modifier les horaires habituels du
  mardi », jamais plus « Changer les horaires habituels ».
"""

import ast
import datetime as dt
import pathlib
import re

from django.conf import settings
from django.test import SimpleTestCase, TestCase

from core import timeutils
from core.models import (
    AgendaReminder,
    AvailabilityException,
    DataAccessLog,
    OutboundEmail,
    StaffUser,
    WeeklyAvailability,
)
from core.services import categories
from core.tests.factories import make_teacher, make_user
from reports import fulldump

ROOT = pathlib.Path(settings.BASE_DIR)
APPS = ("accounts", "administration", "core", "notifications", "personal", "public", "reports", "staff", "resco")

# Anciens noms sans autre sens possible dans l'application (le tableau des noms en donne d'autres, vérifiés à la main
# à l'intégration parce qu'ils gardent un sens ordinaire ailleurs : « ouverture » d'une session, « paramètres » d'un
# navigateur…). Les motifs sont lus sans tenir compte des majuscules (`old_names_in`).
OLD_NAMES = [
    r"\bplannings?\b",
    r"habilitation",
    r"\bhabilités?\b",
    r"ouvertures? ponctuelles?",
    r"ouvertures? prioritaires?",
    r"Ajouter une ouverture",
    r"horaires? hebdomadaires?",
    r"Horaires de la semaine",
    r"Fermer toute la journée",
    r"Fermer ce créneau ce jour-là",
    r"Supprimer (cette|la) fermeture",
    r"Gérer ses disponibilités",
    r"Durée par défaut",
    r"Enregistrer la durée",
    r"Catégorie et rappel",
    r"Non proposée? aux familles",
    r"\(inactif\)",
    r"Ordre d'affichage",
    # Noms 14, 15 et 32 du tableau (lien avec Outlook) : la fonction est retirée en version 0.7.0-rc2, ses noms
    # retenus n'ont plus d'objet ; ces anciens noms restent interdits (administration/tests/test_retrait_outlook.py
    # vérifie qu'aucune page des agents ne parle plus d'Outlook).
    r"Désactiver l'adresse",
    r"Aide pas à pas pour",
    r"Comment faire dans Outlook, pas à pas",
    r"Créer le compte et envoyer",
    r"Débloquer le compte",
    r"lever la suspension",
    r"renvoye\w*(-lui)? l'e-mail d'activation",
    r"Activation en attente",
    r"Agendas accessibles",
    r"de son périmètre",
    r"de votre périmètre",
    r"Échec définitif",
    r"en attente d'envoi",
    r"File des e-mails",
    r"Paramètres du site",
    r"Enregistrer les paramètres",
    r"liste de blocage",
    r"Données personnelles \(RGPD\)",
    # « DPO » n'est plus interdit depuis la version 1.4.0 : c'est le nom du profil voulu par le propriétaire
    # (18/12/2026, « Un profil DPO »). Les phrases d'explication disent « délégué à la protection des données ».
    # État d'un professeur (choix du 1er décembre 2026) : ces tournures accordaient au masculin l'état d'une
    # professeure. Seulement avec une majuscule : « proposé aux familles » reste juste pour un créneau (« Créneau
    # libre… : proposé aux familles. »), et « Proposé aux familles pour toute question » parle du téléphone de contact.
    # De même, « Professeur retiré de la réservation ou remis dans la réservation » (sorte d'événement du journal de
    # sécurité, comme « Professeur ajouté ») n'est pas l'état affiché à côté d'un nom.
    r"(?-i:Proposé) aux familles(?! pour toute question)",
    r"Il n['’]est plus proposé aux familles",
    r"(?-i:Retiré)e? de la réservation",
    r"\(retirée? de la réservation\)",
    # Mêmes tournures accordées, en minuscules au milieu d'une phrase (« Ce professeur est retiré de la réservation pour
    # le moment », « Un administrateur peut le remettre dans la réservation »). « il ne sera plus proposé aux
    # familles » reste juste pour un créneau : la fenêtre de l'agenda le dit de l'heure à fermer, suivi de « Vous
    # verrez les rendez-vous concernés avant de valider. ».
    r"\best retirée? de la réservation",
    r"\ble remettre dans la réservation",
    r"plus aucun professeur n['’]est proposé",
    r"\bil ne sera plus proposé aux familles(?!\. Vous verrez les rendez-vous concernés)",
    # Verbe de la fenêtre de l'agenda (choix du 1er décembre 2026) : « Modifier les horaires habituels du mardi ».
    r"Changer les horaires habituels",
]


def _template_text(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"{%\s*comment\s*%}.*?{%\s*endcomment\s*%}", "", text, flags=re.S)
    return re.sub(r"{#.*?#}", "", text)


def _python_strings(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


def _visible_sources():
    for app in APPS:
        for path in sorted((ROOT / app).rglob("*")):
            parts = set(path.relative_to(ROOT).parts)
            if parts & {"tests", "migrations", "__pycache__", "static"} or not path.is_file():
                continue
            if path.suffix in (".html", ".txt"):
                yield path, [_template_text(path)]
            elif path.suffix == ".py":
                yield path, _python_strings(path)
    scripts = [path for app in APPS for path in sorted((ROOT / app / "static").rglob("*.js"))]
    for path in scripts:
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        yield path, [re.sub(r"(^|\s)//[^\n]*", "", text)]


def old_names_in(text):
    """Les anciens noms trouvés dans `text`, quelle que soit la casse (titre, bouton, début de phrase)."""
    return [match.group(0) for pattern in OLD_NAMES for match in re.finditer(pattern, text, re.IGNORECASE)]


class AnciensNomsTests(SimpleTestCase):
    def test_aucun_ancien_nom_dans_ce_qui_s_affiche(self):
        found = []
        for path, chunks in _visible_sources():
            for chunk in chunks:
                found += [f"{path.relative_to(ROOT)} : « {name} »" for name in old_names_in(chunk)]
        self.assertEqual(found, [])

    def test_les_anciens_noms_sont_vus_avec_une_majuscule(self):
        # Garde-fou : un titre ou un bouton commence par une majuscule ; l'ancien nom doit y être vu aussi.
        for text in (
            "Planning du professeur",
            "Plannings autorisés",
            "Ouverture ponctuelle",
            "Ouvertures prioritaires",
            "Horaire hebdomadaire",
            "Habilitation",
            "Échec définitif",
            "file des e-mails",
            "Liste de blocage",
            "liste de blocage",
            "Renvoyer l'e-mail d'activation",
            "renvoyez-lui l'e-mail d'activation",
            "Un administrateur peut lever la suspension.",
            "Proposé aux familles",
            "Il n'est plus proposé aux familles\u00a0; ses rendez-vous restent.",
            "Retiré de la réservation",
            "Inès Lambert (retiré de la réservation)",
            # Formes en phrase, en minuscules, et ancien verbe de la fenêtre de l'agenda.
            "Changer les horaires habituels du mardi",
            "Ce professeur est retiré de la réservation pour le moment\u00a0: les familles ne voient pas ses créneaux.",
            "Inès Lambert est retirée de la réservation.",
            "Un administrateur peut le remettre dans la réservation depuis la page Professeurs.",
            "Choisissez plutôt «\u00a0Retirer de la réservation\u00a0»\u00a0: il ne sera plus proposé aux familles et son "
            "historique reste intact.",
            "Attention\u00a0: plus aucun professeur n'est proposé aux familles.",
        ):
            with self.subTest(text=text):
                self.assertNotEqual(old_names_in(text), [])
        # Les noms retenus, eux, ne sont pas pris pour des anciens noms.
        retained = (
            "Horaires habituels · Créneaux ponctuels · Adresses bloquées · Disponibilités · Réglages · Réservation "
            "ouverte · Hors réservation · Inès Lambert (hors réservation) · Retirer de la réservation · Remettre dans "
            "la réservation · Réservation ouverte aux familles"
        )
        self.assertEqual(old_names_in(retained), [])
        # « proposé aux familles » qui ne parle pas de l'état d'un professeur reste permis.
        for text in (
            "Créneau libre, de 09:00 à 09:30\u00a0: proposé aux familles.",
            "Ce créneau sera de nouveau proposé aux familles.",
            "Proposé aux familles pour toute question, et quand elles ne peuvent pas réserver",
            "Proposée aux familles pour toute question",
            "Professeur retiré de la réservation ou remis dans la réservation",
            # Créneau à fermer, dans la fenêtre de l'agenda : « il » est le créneau.
            "De 23:30 à la fin de la journée, ce jour-là seulement\u00a0: il ne sera plus proposé aux familles. Vous "
            "verrez les rendez-vous concernés avant de valider.",
            "«\u00a0Piano\u00a0» est retiré du formulaire de réservation.",
            "L'instrument ne sera plus proposé aux familles ni aux agents.",
            "Modifier les horaires habituels du mardi",
            "Inès Lambert est hors réservation pour le moment.",
            "Les familles ne peuvent plus réserver avec aucun professeur.",
        ):
            with self.subTest(text=text):
                self.assertEqual(old_names_in(text), [])

    def test_la_recherche_voit_bien_les_gabarits_et_les_chaines(self):
        # Garde-fou : le test ci-dessus lit vraiment les fichiers (un chemin faux le rendrait toujours vert).
        sources = dict(_visible_sources())
        page = ROOT / "administration" / "templates" / "administration" / "availability_page.html"
        self.assertIn(page, sources)
        self.assertIn("Horaires habituels", sources[page][0])
        self.assertIn("Créneaux introuvables.", sources[ROOT / "administration" / "views_availability.py"])
        # Les scripts de tous les modules sont lus (textes affichés par le navigateur), sans leurs commentaires.
        for app in ("public", "personal", "accounts", "reports", "core"):
            with self.subTest(app=app):
                self.assertTrue(any(path.suffix == ".js" and ROOT / app in path.parents for path in sources))


class LibellesDuModeleTests(TestCase):
    def test_etats_d_un_e_mail(self):
        self.assertEqual(
            [label for _value, label in OutboundEmail.Status.choices], ["En attente", "Envoyé", "En échec", "Annulé"]
        )
        email = OutboundEmail(status=OutboundEmail.Status.FAILED)
        self.assertEqual(email.get_status_display(), "En échec")

    def test_droit_de_voir_les_coordonnees(self):
        self.assertEqual(
            [label for _value, label in StaffUser.ContactsScope.choices],
            ["Aucune coordonnée", "Coordonnées de ses rendez-vous", "Toutes les coordonnées"],
        )
        field = StaffUser._meta.get_field("contacts_scope")
        self.assertEqual(field.verbose_name, "droit de voir les coordonnées des familles")
        self.assertEqual(StaffUser._meta.get_field("all_teachers").verbose_name, "tous les agendas")

    def test_types_d_acces_et_creneaux(self):
        self.assertEqual(DataAccessLog.Kind.MAIL.label, "E-mails")
        self.assertEqual(DataAccessLog.Kind.BLOCKLIST.label, "Adresses bloquées")
        self.assertEqual(AvailabilityException.Kind.OPEN.label, "Créneaux ponctuels ou prioritaires")


class ExportDesDureesTests(TestCase):
    def test_duree_propre_exportee(self):
        teacher = make_teacher(windows=())
        WeeklyAvailability.objects.create(
            teacher=teacher, weekday=1, start_time=dt.time(9), end_time=dt.time(12), duration=15
        )
        WeeklyAvailability.objects.create(teacher=teacher, weekday=4, start_time=dt.time(14), end_time=dt.time(16))
        start = timeutils.aware(dt.date(2026, 12, 15), dt.time(14))
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.OPEN,
            starts_at=start,
            ends_at=start + dt.timedelta(hours=2),
            duration=60,
        )
        data = fulldump.collect()
        self.assertEqual(sorted(row["duration"] or 0 for row in data["weekly_availabilities"]), [0, 15])
        self.assertEqual([row["duration"] for row in data["availability_exceptions"]], [60])
        self.assertFalse(any("duration" in row for row in data["personal_slots"]))
        files = fulldump.build_csv_files(data)
        name = next(name for name in files if "horaires" in name)
        header = files[name].decode("utf-8-sig").splitlines()[0]
        self.assertIn("Durée d'un rendez-vous (minutes ; vide = durée habituelle du professeur)", header)
        self.assertNotIn("Durée par défaut", b"".join(files.values()).decode("utf-8-sig"))


class RappelDesCreneauxTests(TestCase):
    def test_rappel_nomme_les_creneaux_ponctuels_ou_prioritaires(self):
        teacher = make_teacher()
        user = make_user(role=StaffUser.Role.MANAGER)
        now = timeutils.now()
        for priority, noun in ((False, "créneaux ponctuels"), (True, "créneaux prioritaires")):
            with self.subTest(priority=priority):
                start = now + dt.timedelta(hours=2 + priority)
                item = AvailabilityException.objects.create(
                    teacher=teacher,
                    kind=AvailabilityException.Kind.OPEN,
                    starts_at=start,
                    ends_at=start + dt.timedelta(minutes=30),
                    priority=priority,
                )
                reminder = AgendaReminder.objects.create(user=user, exception=item, minutes=60)
                due = categories._due(reminder, now)
                self.assertEqual(due.title, noun.capitalize())
                self.assertIn(f"Rappel : {noun},", due.text)
                self.assertNotIn("uverture", due.text + due.title)
