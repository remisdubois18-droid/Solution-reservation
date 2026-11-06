# Liste de départ des instruments, demandée par le conservatoire : seize libellés, dans cet ordre.
#
# Aller : chaque instrument qui manque est ajouté à la fin de la liste, actif, marqué `from_default_list`. Un instrument
# déjà présent sous une autre écriture (majuscules, accents, espaces : « flute traversiere ») n'est pas ajouté une
# seconde fois ; les instruments déjà présents ne sont pas touchés (libellé, ordre, état). Dès qu'un instrument actif
# existe, le champ « Instrument » des formulaires devient une liste déroulante (saisie libre seulement si la liste est
# vide ou entièrement désactivée).
#
# Retour : ne retire que les instruments ajoutés par cette migration, dont le libellé n'a pas changé, qui ne sont pas
# « retirés » et qu'aucun rendez-vous n'utilise (même comparaison sans majuscules ni accents). Les autres restent.
#
# La liste est recopiée ici exprès (et non importée de core/instruments.py) : une migration déjà appliquée ne doit pas
# changer de sens si la liste du code change. core/tests/test_instruments_depart.py vérifie que les deux sont égales.

import unicodedata

from django.db import migrations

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


def comparable(text):
    decomposed = unicodedata.normalize("NFKD", str(text))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).casefold().split())


def add_default_instruments(apps, schema_editor):
    Instrument = apps.get_model("core", "Instrument")
    known = {comparable(name) for name in Instrument.objects.values_list("name", flat=True)}
    last = Instrument.objects.order_by("-position").values_list("position", flat=True).first() or 0
    for name in DEFAULT_INSTRUMENTS:
        if comparable(name) in known:
            continue
        last += 1
        Instrument.objects.create(name=name, position=last, active=True, from_default_list=True)
        known.add(comparable(name))


def remove_unused_default_instruments(apps, schema_editor):
    Instrument = apps.get_model("core", "Instrument")
    Booking = apps.get_model("core", "Booking")
    used = {comparable(name) for name in Booking.objects.order_by().values_list("instrument", flat=True).distinct()}
    candidates = Instrument.objects.filter(from_default_list=True, retired=False, name__in=DEFAULT_INSTRUMENTS)
    for instrument in candidates:
        if comparable(instrument.name) not in used:
            instrument.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0017_instruments_retires_et_liste_de_depart"),
    ]

    operations = [
        migrations.RunPython(add_default_instruments, remove_unused_default_instruments),
    ]
