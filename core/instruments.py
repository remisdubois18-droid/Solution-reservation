"""Liste de départ des instruments proposés aux familles et comparaison des libellés.

La liste ci-dessous est celle demandée par le conservatoire (ordre compris). Elle est inscrite une fois par les
migrations core 0018 (seize instruments) et 0029 (« Violoncelle » après « Alto », « Autre » à la fin), qui gardent
leur propre copie (une migration ne doit pas changer si ce fichier change), puis l'administrateur la modifie
librement (Administration → Instruments). `seed_demo` l'utilise aussi, pour que la démonstration ressemble à une
vraie installation. core/tests/test_instruments_depart.py vérifie que les deux migrations donnent cette liste.

« Autre » (au singulier : la famille choisit un seul instrument) sert à l'élève dont l'instrument n'est pas proposé.

`comparable_label` est LA comparaison des libellés d'instruments, partout dans le site (voir `same_label`).
"""

import unicodedata

DEFAULT_INSTRUMENTS = (
    "Flûte traversière",
    "Hautbois",
    "Basson",
    "Saxophone",
    "Clarinette",
    "Trompette",
    "Cor",
    "Tuba",
    "Trombone",
    "Violon",
    "Alto",
    "Violoncelle",
    "Contrebasse",
    "Percussions",
    "Art dramatique",
    "Piano",
    "Chant",
    "Autre",
)


def comparable_label(text):
    """Libellé ramené à une forme de comparaison : sans accents, sans majuscules, espaces réduites.

    « Flute  Traversiere » et « Flûte traversière » donnent la même forme : un instrument déjà saisi par
    l'administrateur sous une autre écriture n'est pas inscrit une seconde fois.
    """
    decomposed = unicodedata.normalize("NFKD", str(text))
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(without_accents.casefold().split())


# Une seule comparaison partout : deux libellés de même forme `comparable_label` sont le même instrument pour le site.
# Utilisée par la liste de départ (ci-dessous), la page Administration → Instruments (doublon refusé, nombre de
# rendez-vous, instrument retiré remis dans la liste, ancien libellé gardé au renommage), le formulaire « Modifier »
# des agents (staff.forms._list_choices) et l'anonymisation (notifications.services._anonymize_booking). Les listes
# sont courtes : la comparaison se fait en Python, sans extension de la base (unaccent).


def same_label(queryset, label):
    """Les lignes de `queryset` (champ `name`) dont le libellé est le même que `label` : « flute » pour « Flûte »."""
    key = comparable_label(label)
    ids = [pk for pk, name in queryset.values_list("pk", "name") if comparable_label(name) == key]
    return queryset.filter(pk__in=ids)


def has_label(queryset, label):
    """Vrai si une ligne de `queryset` (champ `name`) a le même libellé que `label`, écrit autrement ou non."""
    key = comparable_label(label)
    return any(comparable_label(name) == key for name in queryset.values_list("name", flat=True))


def add_default_instruments(instrument_model):
    """Ajoute à la fin de la liste les instruments de départ qui manquent ; renvoie les libellés ajoutés.

    Les instruments déjà présents (actifs ou non, retirés compris) ne sont pas touchés : ni libellé, ni ordre, ni
    état. Les nouveaux sont marqués `from_default_list`, ce qui permet au retour arrière de la migration de retirer
    ceux-là seulement.
    """
    known = {comparable_label(name) for name in instrument_model.objects.values_list("name", flat=True)}
    last = instrument_model.objects.order_by("-position").values_list("position", flat=True).first() or 0
    added = []
    for name in DEFAULT_INSTRUMENTS:
        if comparable_label(name) in known:
            continue
        last += 1
        instrument_model.objects.create(name=name, position=last, active=True, from_default_list=True)
        known.add(comparable_label(name))
        added.append(name)
    return added
