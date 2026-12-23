"""Profils de droits : ce que veut dire chaque réglage d'un profil (version 1.2.0 ; administration élément par
élément depuis la version 1.4.0).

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
                "none",
                "Aucun accès",
                "Ni agenda, ni liste des rendez-vous, ni disponibilités\u00a0: la personne ne travaille que dans "
                "l'administration (par exemple le délégué à la protection des données, ou DPO).",
            ),
            (
                "read",
                "Lecture",
                "Voir les rendez-vous (agenda, liste, fiche), et réserver un créneau libre comme le ferait une "
                "famille si «\u00a0Saisir un rendez-vous sur un créneau libre\u00a0» est sur Oui.",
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
            (
                "none",
                "Aucun accès",
                "Seulement quand «\u00a0Rendez-vous des familles\u00a0» est en Aucun accès\u00a0: sans agenda, pas de "
                "disponibilités.",
            ),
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
        "can_book",
        "Saisir un rendez-vous sur un créneau libre",
        (
            (
                True,
                "Oui",
                "Bouton «\u00a0Nouveau rendez-vous\u00a0» sur les agendas qu'il voit. Toujours Oui avec les "
                "rendez-vous en Modification.",
            ),
            (
                False,
                "Non",
                "Consultation seule (accueil, contrôle interne, remplaçant)\u00a0: ni bouton, ni saisie. Toujours Non "
                "sans accès aux rendez-vous.",
            ),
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
        "teachers_admin",
        "Fiches des professeurs",
        (
            ("none", "Aucun accès", "L'onglet Professeurs de l'administration n'apparaît pas."),
            ("read", "Lecture", "Voir la liste et la fiche des professeurs, sans rien modifier."),
            (
                "write",
                "Modification",
                "En plus\u00a0: modifier la fiche d'un professeur, l'ordre, le retirer de la réservation ou le "
                "supprimer\u00a0; ajouter un professeur, avec son compte, si «\u00a0Comptes des agents\u00a0» est "
                "aussi en Modification.",
            ),
        ),
    ),
    Element(
        "accounts_admin",
        "Comptes des agents",
        (
            ("none", "Aucun accès", "L'onglet Comptes de l'administration n'apparaît pas."),
            ("read", "Lecture", "Voir la liste et la fiche des comptes, et la page Profils, sans rien modifier."),
            (
                "write",
                "Modification",
                "En plus\u00a0: créer, modifier, désactiver et supprimer les comptes dont le profil n'a pas plus de "
                "droits que le sien, et les aider (invitation, mot de passe, double authentification, déblocage). "
                "Jamais les comptes d'administrateur ou de DPO, ni le sien.",
            ),
        ),
    ),
    Element(
        "settings_admin",
        "Réglages du site",
        (
            ("none", "Aucun accès", "Les onglets Réglages et E-mails n'apparaissent pas."),
            (
                "read",
                "Lecture",
                "Voir les réglages (formulaire de réservation, réservation et rappels, établissement, intégration, "
                "accessibilité), les e-mails envoyés et les adresses bloquées.",
            ),
            (
                "write",
                "Modification",
                "En plus\u00a0: les modifier, renvoyer ou annuler un e-mail, bloquer ou débloquer une adresse. Les "
                "textes du site restent à l'administrateur.",
            ),
        ),
    ),
    Element(
        "privacy_admin",
        "Données personnelles des familles",
        (
            (
                "none",
                "Aucun accès",
                "Le journal des consultations et les pages sur les données personnelles n'apparaissent pas.",
            ),
            (
                "read",
                "Lecture",
                "Voir le journal des consultations, la conservation des données et les informations aux familles.",
            ),
            (
                "write",
                "Modification",
                "En plus\u00a0: les demandes des familles (copie, effacement), la fiche d'un inscrit, l'anonymisation "
                "(effacer le nom et les coordonnées), "
                "les durées de conservation et la page Confidentialité. Demande aussi «\u00a0Toutes\u00a0» les "
                "coordonnées.",
            ),
        ),
    ),
    Element(
        "is_admin",
        "Administrateur (tous les droits)",
        (
            (
                True,
                "Oui",
                "Tous les droits sur tous les agendas et toute l'administration, plus ce qui n'est qu'à "
                "l'administrateur\u00a0: profils, comptes d'administrateur et de DPO, textes du site, sécurité des "
                "connexions, journal de sécurité, «\u00a0Voir comme\u00a0», export complet. Seules les coordonnées des "
                "familles se choisissent.",
            ),
            (False, "Non", "L'administration suit les quatre réglages ci-dessus."),
        ),
    ),
)

ELEMENTS_BY_FIELD = {element.field: element for element in ELEMENTS}

# Ce qui ne dépend pas d'un profil : toujours vrai, pour tout compte.
ALWAYS = (
    "Chaque compte voit les agendas choisis dans sa fiche («\u00a0Tous les agendas\u00a0» ou une liste)\u00a0; un "
    "compte relié à un professeur voit toujours son agenda.",
    "Effacer les données d'une famille demande «\u00a0Données personnelles\u00a0» en Modification avec "
    "«\u00a0Toutes\u00a0» les coordonnées (délégué à la protection des données ou DPO, administrateur)\u00a0; "
    "l'export complet des données est réservé à "
    "l'administrateur qui a «\u00a0Toutes\u00a0» les coordonnées.",
    "Modifier les textes du site demande en plus la case «\u00a0Modifier les textes du site\u00a0» dans la fiche "
    "d'un compte d'administrateur.",
    "Un compte qui gère les comptes des agents ne donne jamais un profil qui a plus de droits que le sien.",
    "Chacun change son mot de passe (compte local), sa double authentification et ferme ses sessions. Un compte "
    "dont le profil modifie «\u00a0Le sien\u00a0» règle les e-mails reçus pour son agenda (Mes notifications).",
)
