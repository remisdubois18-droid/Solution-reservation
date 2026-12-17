"""Profils de droits : ce que veut dire chaque réglage d'un profil (version 1.2.0).

Une seule source pour la page Administration → Comptes → « Profils » (views_roles), le formulaire d'un profil
(forms_profiles.ProfileForm) et le guide de l'administrateur (docs/utilisateur/guide-administrateur.md, partie « Qui
peut faire quoi ? ») : administration/tests/test_admin_droits_roles.py vérifie que chaque phrase y figure, et que ce
qui est écrit ici correspond aux règles appliquées (core/permissions.py et les contrôles des pages).

Ces textes DÉCRIVENT les règles, ils ne les appliquent pas : chaque page revérifie elle-même les droits.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Element:
    """Un réglage d'un profil, et ce que veut dire chacun de ses choix (valeur → phrase)."""

    field: str
    title: str
    meanings: tuple  # ((valeur, libellé court, phrase), ...)

    def label(self, value):
        return next((short for key, short, _text in self.meanings if key == value), value)


ELEMENTS = (
    Element(
        "bookings",
        "Rendez-vous des familles",
        (
            (
                "read",
                "Lecture",
                "Voir les rendez-vous (agenda, liste, fiche) et réserver un créneau libre, comme le ferait une "
                "famille.",
            ),
            (
                "write",
                "Modification",
                "En plus\u00a0: modifier, déplacer, annuler un rendez-vous et noter la présence.",
            ),
        ),
    ),
    Element(
        "availability",
        "Disponibilités",
        (
            ("read", "Lecture", "Voir les créneaux libres, les fermetures et les créneaux personnels dans l'agenda."),
            (
                "write",
                "Modification",
                "En plus\u00a0: ajouter, modifier, supprimer les horaires habituels, les créneaux ponctuels ou "
                "prioritaires, les fermetures, la durée des rendez-vous et les créneaux personnels.",
            ),
        ),
    ),
    Element(
        "agendas",
        "Agendas modifiés",
        (
            ("seen", "Tous ceux qu'il voit", "La modification vaut pour tous les agendas que la personne voit."),
            (
                "own",
                "Le sien",
                "La modification vaut seulement pour l'agenda du professeur associé au compte, et pour ceux qu'il "
                "gère en plus (réglés dans la fiche du compte). Les autres agendas restent en lecture.",
            ),
        ),
    ),
    Element(
        "bulk_cancel",
        "Annuler plusieurs rendez-vous en une fois",
        (
            (True, "Oui", "Annulation en masse, sur les agendas où il modifie les rendez-vous."),
            (False, "Non", "Les rendez-vous s'annulent un par un."),
        ),
    ),
    Element(
        "contacts_scope",
        "Coordonnées des familles",
        (
            ("none", "Aucune", "L'e-mail et le téléphone des familles restent masqués."),
            (
                "own",
                "De ses rendez-vous",
                "Visibles (et modifiables) seulement pour les rendez-vous qu'il peut modifier.",
            ),
            ("all", "Toutes", "Visibles pour tous les rendez-vous qu'il voit."),
        ),
    ),
    Element(
        "reports",
        "Statistiques",
        (
            ("none", "Aucun accès", "La rubrique Rapports n'apparaît pas."),
            ("read", "Lecture", "Voir les statistiques de ses agendas et les enregistrer en tableur."),
            (
                "write",
                "Modification",
                "En plus\u00a0: créer, modifier, supprimer ses propres rapports et ouvrir les rapports partagés.",
            ),
        ),
    ),
    Element(
        "is_admin",
        "Administration du site",
        (
            (
                True,
                "Oui",
                "Tous les droits sur tous les agendas, plus l'administration\u00a0: comptes et profils, professeurs, "
                "réglages, e-mails, adresses bloquées, journaux, demandes des familles. Seules les coordonnées des "
                "familles se choisissent.",
            ),
            (False, "Non", "Pas d'accès à l'administration."),
        ),
    ),
)

ELEMENTS_BY_FIELD = {element.field: element for element in ELEMENTS}

# Ce qui ne dépend pas d'un profil : toujours vrai, pour tout compte.
ALWAYS = (
    "Chaque compte voit les agendas choisis dans sa fiche («\u00a0Tous les agendas\u00a0» ou une liste)\u00a0; un "
    "compte relié à un professeur voit toujours son agenda.",
    "Effacer les données d'une famille et l'export complet des données demandent un profil d'administration avec "
    "«\u00a0Toutes\u00a0» les coordonnées.",
    "Modifier les textes du site demande en plus la case «\u00a0Modifier les textes du site\u00a0» dans la fiche "
    "d'un compte d'administrateur.",
    "Chacun change son mot de passe (compte local), sa double authentification et ferme ses sessions. Un compte "
    "dont le profil modifie «\u00a0Le sien\u00a0» règle les e-mails reçus pour son agenda (Mes notifications).",
)
