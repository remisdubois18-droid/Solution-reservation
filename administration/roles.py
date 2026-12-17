"""Tableau « Qui peut faire quoi ? » : les droits de chaque rôle (version 1.1.0).

Une seule source pour la page Administration → Comptes → « Droits de chaque rôle » (views_accounts.roles_page) et
pour le tableau du guide de l'administrateur (docs/utilisateur/guide-administrateur.md, partie « Qui peut faire
quoi ? ») : administration/tests/test_admin_droits_roles.py vérifie que chaque ligne y figure, et que ce qui est
écrit ici correspond aux règles appliquées (core/permissions.py et les contrôles des vues).

Le tableau DÉCRIT les règles, il ne les applique pas : chaque page revérifie elle-même les droits. Il dit, pour
chaque rôle, ce que la personne peut voir, ajouter, modifier ou supprimer. Les mots des cellules :
- « agendas vus » : les agendas qu'il peut voir (réglage « Agendas » de son compte) ;
- « agendas gérés » : ceux dont il gère les rendez-vous (gestionnaire : les mêmes que les agendas vus ; professeur :
  le sien et « Agendas qu'il gère en plus » ; lecteur : aucun).
"""

from dataclasses import dataclass

ROLES = ("Administrateur", "Gestionnaire", "Professeur", "Lecteur")

# Les deux réglages du compte qui changent ce que la personne voit, rappelés en tête de la page.
DEFINITIONS = (
    (
        "Agendas vus",
        "Administrateur\u00a0: tous. Gestionnaire et lecteur\u00a0: «\u00a0Tous les agendas\u00a0» ou les agendas "
        "choisis dans son compte. Professeur\u00a0: son agenda, ceux qu'il gère en plus, et les agendas de collègues "
        "choisis dans son compte (ou tous).",
    ),
    (
        "Agendas gérés",
        "Administrateur\u00a0: tous. Gestionnaire\u00a0: les mêmes que ses agendas vus. Professeur\u00a0: son "
        "agenda et ceux qu'il gère en plus. Lecteur\u00a0: aucun.",
    ),
    (
        "Coordonnées des familles",
        "Réglage à part, pour chaque compte, y compris un administrateur\u00a0: «\u00a0Aucune coordonnée\u00a0», "
        "«\u00a0Coordonnées de ses rendez-vous\u00a0» (agendas gérés) ou «\u00a0Toutes les coordonnées\u00a0» "
        "(agendas vus). Sans ce droit, l'e-mail et le téléphone des familles restent masqués.",
    ),
)


@dataclass(frozen=True)
class Row:
    action: str
    admin: str
    manager: str
    professor: str
    reader: str

    @property
    def cells(self):
        return (self.admin, self.manager, self.professor, self.reader)


@dataclass(frozen=True)
class Section:
    title: str
    rows: tuple


ALL = "Tous"
NO = "Non"
SEEN = "Agendas vus"
MANAGED = "Agendas gérés"
CONTACTS_RULE = "Selon le réglage Coordonnées"
ADMIN_ALL_CONTACTS = "Oui, avec «\u00a0Toutes les coordonnées\u00a0»"

SECTIONS = (
    Section(
        "Rendez-vous des familles",
        (
            Row("Voir les rendez-vous (agenda, liste, fiche)", ALL, SEEN, SEEN, SEEN),
            Row("Ajouter un rendez-vous sur un créneau libre", ALL, SEEN, SEEN, SEEN),
            Row("Modifier, déplacer, annuler un rendez-vous, noter la présence", ALL, MANAGED, MANAGED, NO),
            Row("Annuler plusieurs rendez-vous en une fois (annulation en masse)", ALL, MANAGED, NO, NO),
            Row("Effacer les données d'une famille (page Demandes des familles)", ADMIN_ALL_CONTACTS, NO, NO, NO),
        ),
    ),
    Section(
        "Coordonnées des familles (e-mail, téléphone)",
        (
            Row("Voir les coordonnées", CONTACTS_RULE, CONTACTS_RULE, CONTACTS_RULE, CONTACTS_RULE),
            Row(
                "Modifier les coordonnées",
                "Selon le réglage Coordonnées, sur les agendas gérés",
                "Selon le réglage Coordonnées, sur les agendas gérés",
                "Selon le réglage Coordonnées, sur les agendas gérés",
                NO,
            ),
        ),
    ),
    Section(
        "Disponibilités",
        (
            Row(
                "Voir, ajouter, modifier, supprimer les horaires habituels, créneaux, fermetures et la durée",
                ALL,
                MANAGED,
                MANAGED,
                NO,
            ),
            Row("Voir les créneaux personnels (rendez-vous hors familles)", ALL, SEEN, SEEN, SEEN),
            Row("Ajouter, modifier, supprimer un créneau personnel", ALL, MANAGED, MANAGED, NO),
            Row("Retirer un professeur de la réservation ou l'y remettre", "Oui", NO, NO, NO),
        ),
    ),
    Section(
        "Catégories et rappels",
        (
            Row("Ajouter, modifier, supprimer une catégorie commune", "Oui", NO, NO, NO),
            Row("Ajouter, modifier, supprimer une catégorie d'un agenda", ALL, MANAGED, MANAGED, NO),
            Row("Poser un rappel (chacun ne voit que les siens)", ALL, MANAGED, MANAGED, NO),
        ),
    ),
    Section(
        "Statistiques",
        (
            Row("Voir les statistiques et les enregistrer en tableur", ALL, SEEN, SEEN, SEEN),
            Row("Créer, modifier, supprimer ses propres rapports ; ouvrir les rapports partagés", "Oui", "Oui", NO, NO),
            Row("Export complet des données", ADMIN_ALL_CONTACTS, NO, NO, NO),
        ),
    ),
    Section(
        "Administration",
        (
            Row(
                "Comptes, professeurs, réglages, e-mails, adresses bloquées, journal de sécurité et des consultations",
                "Oui",
                NO,
                NO,
                NO,
            ),
            Row(
                "Modifier les textes du site",
                "Oui, avec la case «\u00a0Modifier les textes du site\u00a0»",
                NO,
                NO,
                NO,
            ),
            Row(
                "Demandes des familles (inscrits, copie des données, correction, effacement)",
                ADMIN_ALL_CONTACTS,
                NO,
                NO,
                NO,
            ),
        ),
    ),
    Section(
        "Mon compte",
        (
            Row(
                "Changer son mot de passe (compte local seulement), double authentification, sessions",
                "Oui",
                "Oui",
                "Oui",
                "Oui",
            ),
            Row("Régler les e-mails reçus pour son agenda (Mes notifications)", NO, NO, "Oui", NO),
        ),
    ),
)
