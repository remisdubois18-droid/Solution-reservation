"""Liste de départ des instruments proposés aux familles et comparaison des libellés.

La liste ci-dessous est celle demandée par le conservatoire (ordre compris). Elle est inscrite une fois par la
migration core 0018 (qui en garde sa propre copie : une migration ne doit pas changer si ce fichier change), puis
l'administrateur la modifie librement (Administration → Instruments). `seed_demo` l'utilise aussi, pour que la
démonstration ressemble à une vraie installation. core/tests/test_instruments_depart.py vérifie que les deux copies
sont identiques.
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
    "Contrebasse",
    "Percussions",
    "Art dramatique",
    "Piano",
    "Chant",
)


def comparable_label(text):
    """Libellé ramené à une forme de comparaison : sans accents, sans majuscules, espaces réduites.

    « Flute  Traversiere » et « Flûte traversière » donnent la même forme : un instrument déjà saisi par
    l'administrateur sous une autre écriture n'est pas inscrit une seconde fois.
    """
    decomposed = unicodedata.normalize("NFKD", str(text))
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(without_accents.casefold().split())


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
