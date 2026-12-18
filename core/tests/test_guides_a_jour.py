"""Guides des agents et de la DSI à jour avec l'application (relecture de la version 0.7.0-rc2).

Pendant la recette, la DSI et les agents suivent ces guides pas à pas. Ils citaient encore des chemins de menu, des
boutons et des liens qui n'existent plus (« Administration → Paramètres », « Enregistrer les paramètres »,
« Administration → Accueil », « Renvoyer l'e-mail d'activation », un lien vers « §1.3 Instruments »…), une étape
« Enregistrer la fermeture » qui n'existe pas après « Fermer ET annuler… » (un choix qui enregistre et prévient les
familles aussitôt), et une règle des durées fausse pour des horaires habituels ajoutés par-dessus des créneaux
ponctuels ou prioritaires. Ces tests lisent les documents :

- aucun ancien nom (core/tests/test_noms_retenus.py, OLD_NAMES, et les anciens chemins de menu ci-dessous), quelle que
  soit la casse, dans docs/utilisateur, docs/exploitation et le README ; le sigle « (DPO) » reste permis une fois par
  document, entre parenthèses après « délégué à la protection des données » (« DPO » seul nomme le profil, version
  1.4.0) ; un nom de site ou d'adresse e-mail
  (choisi par la collectivité) n'est pas lu comme un mot ;
- aucun lien vers une ancre absente (`fichier.md#ancre` ou `#ancre`), ancres calculées comme GitHub ;
- les boutons cités pour fermer une période et pour ajouter des horaires habituels sont ceux des pages ;
- la règle des durées dit le cas des horaires habituels ajoutés par-dessus des créneaux d'une autre durée, et ne
  promet une durée proposée par le formulaire que s'il n'y en a qu'une en place ;
- le retour arrière de la 0.7.0-rc2 (migrations 0027 puis 0026, durées propres perdues, export complet avant) est
  décrit pour la DSI.
"""

import pathlib
import posixpath
import re

from django.conf import settings
from django.test import SimpleTestCase

from core.tests.test_noms_retenus import OLD_NAMES

ROOT = pathlib.Path(settings.BASE_DIR)
TEMPLATES = ROOT / "administration" / "templates" / "administration"

# Anciens chemins de menu et anciens noms propres aux guides (l'application ne les affiche plus nulle part).
DOC_OLD_NAMES = [
    r"→ Paramètres",
    r"Administration → Accueil",
    r"Administration → Journal de sécurité",
    r"Administration → Instruments",
    r"Sécurité de l'espace agents",
    r"Sites autorisés à intégrer",
    r"accès par l'annuaire est suspendu",
    r"Connexion avec l'annuaire",  # une seule page de connexion depuis la version 0.7.0-rc10
    r"(?<!M')\benvoyer le lien d'activation\b(?! du téléphone)",
    # « DPO » seul n'est plus interdit depuis la version 1.4.0 : c'est le nom d'un profil, voulu par le propriétaire
    # (18/12/2026). La règle du sigle entre parenthèses, une fois par document, reste.
]


def guides():
    paths = sorted((ROOT / "docs" / "utilisateur").glob("*.md")) + sorted((ROOT / "docs" / "exploitation").glob("*.md"))
    return paths + [ROOT / "docs" / "exploitation" / "domaines-email-temporaires.txt", ROOT / "README.md"]


def read(path):
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".txt":  # liste de domaines : seuls les commentaires du début sont du texte
        text = "\n".join(line for line in text.splitlines() if line.startswith("#"))
    return text


# Nom de site ou d'adresse e-mail (« planning-des-messagers.montlucon.fr ») : choisi par la collectivité, ce n'est pas
# un mot du vocabulaire de l'application ; il est retiré avant la recherche des anciens noms.
NOM_DE_DOMAINE = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:fr|com|org|net|eu|local)\b", re.IGNORECASE)


def old_names_in(text):
    text = text.replace("délégué à la protection des données (DPO)", "")
    text = text.replace("Délégué à la protection des données (DPO)", "")
    text = NOM_DE_DOMAINE.sub("", text)
    found = []
    for pattern in OLD_NAMES + DOC_OLD_NAMES:
        found += [match.group(0) for match in re.finditer(pattern, text, re.IGNORECASE)]
    return found


def slug(title):
    """Ancre d'un titre, comme GitHub : minuscules, ponctuation retirée, espaces changées en tirets."""
    title = re.sub(r"[`*]", "", title.strip().lower())
    return re.sub(r"[^\w\- ]", "", title).replace(" ", "-")


def anchors(path):
    found, counts, fence = set(), {}, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fence = not fence
            continue
        match = None if fence else re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if match:
            # Ancre écrite à la main, à la façon de pandoc (« ## Titre {#ancre .classe} ») : la source du dossier
            # d'exploitation (docs/exploitation/dossier-exploitation.md), mise en PDF par pandoc.
            explicit = re.search(r"\{#([\w-]+)[^}]*\}$", match.group(1))
            if explicit:
                found.add(explicit.group(1))
                continue
            base = slug(match.group(1))
            number = counts.get(base, 0)
            counts[base] = number + 1
            found.add(base if number == 0 else f"{base}-{number}")
    return found


def section(text, title):
    start = text.index(title)
    end = text.find("\n#", start + len(title))
    return text[start : end if end != -1 else len(text)]


class AnciensNomsDesGuidesTests(SimpleTestCase):
    def test_aucun_ancien_nom_dans_les_guides(self):
        found = []
        for path in guides():
            text = read(path)
            found += [f"{path.relative_to(ROOT)} : « {name} »" for name in old_names_in(text)]
            if text.count("(DPO)") > 1:
                found.append(f"{path.relative_to(ROOT)} : sigle « (DPO) » écrit {text.count('(DPO)')} fois")
        self.assertEqual(found, [])

    def test_la_recherche_voit_les_anciens_chemins(self):
        # Garde-fou : les formes relevées à la relecture sont bien vues, avec ou sans majuscule.
        for text in (
            "(Administration → Paramètres)",
            "Cliquez sur **Enregistrer les paramètres**",
            "Dans **Administration → Accueil**",
            "**Administration → Journal de sécurité**",
            "page « Données personnelles (RGPD) »",
            "**Débloquer le compte**",
            "**Renvoyer l'e-mail d'activation**",
            "badge « Activation en attente »",
            "importer dans Administration > Liste de blocage",
            "cliquez sur **Envoyer le lien d'activation** dans sa fiche",
            "les plannings",
            "le planning de la semaine, sur planning-des-messagers.montlucon.fr",
        ):
            with self.subTest(text=text):
                self.assertNotEqual(old_names_in(text), [])
        for text in (
            "site `planning-des-messagers.montlucon.fr`",
            "https://planning-des-messagers.montlucon.fr/gestion/connexion",
            "**M'envoyer le lien d'activation**",
            "**Envoyer le lien d'activation du téléphone**",
            "le délégué à la protection des données (DPO)",
            "**Administration → Données et sécurité → Journal de sécurité**",
        ):
            with self.subTest(text=text):
                self.assertEqual(old_names_in(text), [])


class AncresTests(SimpleTestCase):
    def test_slug_comme_github(self):
        self.assertEqual(slug("### 1.3 Le formulaire de réservation (instruments)".lstrip("# ")),
                         "13-le-formulaire-de-réservation-instruments")
        self.assertEqual(
            slug("7. Clé de la double authentification (`RESCO_TOTP_KEY`) : sauvegarde, rotation, perte"),
            "7-clé-de-la-double-authentification-resco_totp_key--sauvegarde-rotation-perte",
        )

    def test_ancre_ecrite_a_la_main(self):
        dossier = ROOT / "docs" / "exploitation" / "dossier-exploitation.md"
        self.assertIn("partie-a", anchors(dossier))
        self.assertIn("rgpd", anchors(dossier))

    def test_aucun_lien_vers_une_ancre_absente(self):
        files = sorted((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md"]
        cache = {}
        broken = []
        for path in files:
            text = path.read_text(encoding="utf-8")
            for target, anchor in re.findall(r"\]\(([^)\s#]*\.md)?#([^)\s]+)\)", text):
                linked = path if not target else ROOT / posixpath.normpath(
                    posixpath.join(path.relative_to(ROOT).parent.as_posix(), target)
                )
                if not linked.is_file():
                    broken.append(f"{path.relative_to(ROOT)} → {target} : fichier absent")
                    continue
                if linked not in cache:
                    cache[linked] = anchors(linked)
                if anchor not in cache[linked]:
                    broken.append(f"{path.relative_to(ROOT)} → {target or ''}#{anchor} : ancre absente")
        self.assertEqual(broken, [])


class BoutonsCitesTests(SimpleTestCase):
    def test_fermer_une_periode_aucune_etape_apres_le_choix(self):
        """« Fermer sans toucher… » et « Fermer ET annuler… » enregistrent aussitôt : aucune étape « Enregistrer la
        fermeture » ne les suit ; ce bouton n'existe que si aucun rendez-vous n'est concerné."""
        preview = (TEMPLATES / "availability_closure_preview.html").read_text(encoding="utf-8")
        # Les deux choix (des rendez-vous sont concernés), puis la branche sans rendez-vous.
        start = preview.index('<div class="choice-list">')
        alone = preview.index('<div class="button-row">', start)
        choices, no_booking = preview[start:alone], preview[alone : preview.index("preview-back", alone)]
        self.assertIn('name="choice" value="cancel"', choices)
        self.assertNotIn("Enregistrer la fermeture", choices)
        self.assertIn("Enregistrer la fermeture", no_booking)
        for name, title in (
            ("guide-professeur.md", "### Fermer une période quand des rendez-vous existent déjà"),
            ("guide-gestionnaire.md", "### Absence d'un professeur : fermer et prévenir les familles"),
        ):
            with self.subTest(guide=name):
                text = section((ROOT / "docs" / "utilisateur" / name).read_text(encoding="utf-8"), title)
                self.assertNotRegex(text, r"(?m)^\s*\d+\.\s+(Cliquez sur )?\*\*« Enregistrer la fermeture »\*\*")
                self.assertIn("enregistre la fermeture tout de suite", text)
                # Chaque bouton cité, de « Vérifier les rendez-vous concernés » à « Enregistrer la fermeture », existe.
                templates = preview + (TEMPLATES / "availability_closure_form.html").read_text(encoding="utf-8")
                templates = templates.replace("&nbsp;", " ")
                end = text.index("« Enregistrer la fermeture »") + len("« Enregistrer la fermeture »")
                steps = text[text.index("Vérifier les rendez-vous concernés") - 5 : end + 2]
                labels = re.findall(r"\*\*« (.+?) »\*\*", steps)
                self.assertGreaterEqual(len(labels), 5, labels)
                for label in labels:
                    with self.subTest(label=label):
                        self.assertTrue(label.split("…")[0] in templates, label)

    def test_exemple_du_mardi_avec_le_bouton_du_formulaire(self):
        form = (TEMPLATES / "availability_weekly_form.html").read_text(encoding="utf-8")
        self.assertIn("Ajouter ces horaires", form)
        guide = (ROOT / "docs" / "utilisateur" / "guide-professeur.md").read_text(encoding="utf-8")
        example = guide[guide.index("**Des durées différentes selon les heures.**") :]
        example = example[: example.index("**On ne met pas deux durées")]
        self.assertEqual(example.count("**« Ajouter ces horaires »**"), 2)
        self.assertNotRegex(example, r"\*\*« Enregistrer »\*\*")

    def test_ancien_titre_de_la_fermeture(self):
        guide = (ROOT / "docs" / "utilisateur" / "guide-professeur.md").read_text(encoding="utf-8")
        self.assertNotIn("Ajouter une fermeture quand", guide)


class RegleDesDureesTests(SimpleTestCase):
    def test_horaires_habituels_par_dessus_des_creneaux_d_une_autre_duree(self):
        """La règle « jamais sur les mêmes heures » vaut pour les créneaux ponctuels et prioritaires ; des horaires
        habituels ajoutés par-dessus sont enregistrés et signalés (et pas seulement de « anciennes données »)."""
        for name in ("guide-administrateur.md", "guide-gestionnaire.md", "guide-professeur.md"):
            with self.subTest(guide=name):
                text = " ".join((ROOT / "docs" / "utilisateur" / name).read_text(encoding="utf-8").split())
                self.assertNotIn("Deux durées différentes ne se mettent jamais sur les mêmes heures", text)
                self.assertNotIn("Si d'anciennes données mettent quand même deux durées", text)
                self.assertIn("horaires habituels ajoutés ou modifiés par-dessus des créneaux ponctuels ou prioritaires", text)
                self.assertRegex(text, r"sont(, eux,)? enregistrés")

    def test_avertissement_avant_d_enregistrer_des_horaires_habituels(self):
        """Choix du propriétaire du 1er décembre 2026 : le formulaire des horaires habituels prévient AVANT
        d'enregistrer quand des créneaux libres changeraient de durée (administration/views_availability.py,
        weekly_duration_warning). Les trois guides le disent, avec le bouton de la page et un exemple de ligne."""
        form = (TEMPLATES / "availability_weekly_form.html").read_text(encoding="utf-8")
        self.assertIn(">Enregistrer quand même</button>", form)
        for name in ("guide-administrateur.md", "guide-gestionnaire.md", "guide-professeur.md"):
            with self.subTest(guide=name):
                text = " ".join((ROOT / "docs" / "utilisateur" / name).read_text(encoding="utf-8").split())
                self.assertIn("**« Enregistrer quand même »**", text)
                self.assertIn(
                    "« mardi 8 décembre 2026, de 14:00 à 16:00 : rendez-vous de 30 minutes au lieu d'une heure. »", text
                )
                self.assertIn("Les rendez-vous déjà pris gardent leur durée", text)
        # Professeur hors réservation : aucun avertissement (les familles ne voient pas ses créneaux).
        for name in ("guide-administrateur.md", "guide-gestionnaire.md"):
            with self.subTest(guide=name):
                text = " ".join((ROOT / "docs" / "utilisateur" / name).read_text(encoding="utf-8").split())
                self.assertIn(
                    "Pour un professeur hors réservation, les familles ne voient aucun de ses créneaux : ses horaires "
                    "habituels sont enregistrés directement.",
                    text,
                )

    def test_duree_proposee_seulement_quand_une_seule_duree_est_en_place(self):
        """Le formulaire des créneaux ne propose la durée en place que s'il n'y en a qu'une, pour toutes les dates
        concernées (administration/forms_availability.py, _check_duration) ; deux horaires habituels qui se
        chevauchent sont refusés sans proposition de durée (_check_overlap). Les guides ne promettent donc plus une
        proposition dans tous les cas, et le guide du professeur reprend les consignes des messages."""
        form = (ROOT / "administration" / "forms_availability.py").read_text(encoding="utf-8")
        for name in ("guide-administrateur.md", "guide-gestionnaire.md", "guide-professeur.md"):
            with self.subTest(guide=name):
                text = " ".join((ROOT / "docs" / "utilisateur" / name).read_text(encoding="utf-8").split())
                self.assertNotIn("et deux horaires habituels non plus : le formulaire propose alors la durée", text)
                self.assertNotIn("pour vos horaires habituels entre eux", text)
                self.assertRegex(text, r"ne se chevauchent jamais[^.]*: le formulaire demande d'autres heures")
        for name in ("guide-administrateur.md", "guide-gestionnaire.md"):
            with self.subTest(guide=name):
                text = " ".join((ROOT / "docs" / "utilisateur" / name).read_text(encoding="utf-8").split())
                self.assertIn("s'il n'y a qu'une durée en place sur ces heures, le formulaire la propose", text)
                self.assertIn("son message dit quelles heures ou quelles dates changer", text)
        guide = " ".join((ROOT / "docs" / "utilisateur" / "guide-professeur.md").read_text(encoding="utf-8").split())
        self.assertIn("Le formulaire ne propose pas de durée quand ces heures couvrent déjà plusieurs durées", guide)
        for advice in (
            "hoisissez des heures qui ne couvrent qu'une seule de ces durées, ou qui ne les chevauchent pas",
            "épétez ces créneaux sur moins de semaines",
            "hoisissez d'autres heures",
        ):
            with self.subTest(consigne=advice):
                self.assertIn(advice, form)
                self.assertIn(advice, guide)


class RetourArriereRc2Tests(SimpleTestCase):
    def test_section_de_la_mise_a_jour(self):
        text = " ".join((ROOT / "docs" / "exploitation" / "mise-a-jour.md").read_text(encoding="utf-8").split())
        part = text[text.index("**Version 0.7.0-rc2**") :]
        for expected in (
            "core.0026_durees_par_plage",
            "core.0027_noms_retenus",
            "core.0028_hauteur_fixe_et_reservation_ouverte",
            "au retour, elle remet `fixe` à `normal`",
            "**Retour arrière vers la 0.7.0-rc1** (`rollback.sh`, qui annule `0028`, puis `0027`, puis `0026`",
            "la hauteur **« Normale, sans agrandissement »** choisie par un agent dans « Personnaliser mon agenda » "
            "redevient « Normale »",
            "« Proposé au public » → « Réservation ouverte »",
            "reprennent la durée habituelle de leur professeur",
            "Une nouvelle mise à jour vers la 0.7.0-rc2 ne rend pas ces durées",
            "les **rendez-vous déjà pris** gardent leurs heures",
            "export_data --format csv",
            "« Durée d'un rendez-vous (minutes ; vide = durée habituelle du professeur) »",
            "cd /root/livraisons/0.7.0-rc2/resco-0.7.0-rc2 && ./deploy/upgrade.sh",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, part)
        # Là où le retour manuel est décrit (§7), et dans l'aide du script.
        manual = text[text.index("## 7. Retour manuel") : text.index("## 8.")]
        self.assertIn(
            "**Retour de la 0.7.0-rc2 vers la 0.7.0-rc1** : il annule les migrations `0028`, puis `0027`, puis `0026`",
            manual,
        )
        self.assertIn("la hauteur « Normale, sans agrandissement » de l'agenda redevient « Normale »", manual)
        script = " ".join(
            line.lstrip("# ") for line in (ROOT / "deploy" / "rollback.sh").read_text(encoding="utf-8").splitlines()[:45]
        )
        self.assertIn("le retour de la 0.7.0-rc2 vers la 0.7.0-rc1 annule core 0028, puis 0027, puis 0026", script)
        self.assertIn("la hauteur « Normale, sans agrandissement » de l'agenda redevient « Normale »", script)

    def test_la_colonne_citee_est_celle_de_l_export(self):
        from reports import fulldump

        labels = {label for _key, _attr, label in fulldump.WEEKLY_FIELDS + fulldump.EXCEPTION_FIELDS}
        self.assertIn("Durée d'un rendez-vous (minutes ; vide = durée habituelle du professeur)", labels)
        files = dict(fulldump.CSV_FILES)
        self.assertEqual(files["horaires-hebdomadaires"], "weekly_availabilities")
        self.assertEqual(files["ouvertures-et-fermetures"], "availability_exceptions")
