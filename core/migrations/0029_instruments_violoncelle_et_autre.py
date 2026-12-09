# Deux instruments de plus, demandés par le conservatoire (version 0.7.0-rc3) : « Violoncelle », entre « Alto » et
# « Contrebasse », et « Autre », tout en bas de la liste.
#
# Aller :
# - « Violoncelle » manque : il prend la place qui suit « Alto » (les instruments placés après descendent d'un rang) ;
#   sans « Alto » dans la liste (renommé, retiré par l'administrateur), il est ajouté à la fin.
# - « Autre » manque (ni « Autre » ni « Autres », écrits autrement ou non) : il est ajouté à la fin.
# Un instrument déjà présent sous une autre écriture (« violoncelle », « VIOLONCELLE ») n'est pas ajouté une seconde
# fois, et aucun instrument existant n'est modifié (libellé, état), seul l'ordre des suivants change. Les ajouts sont
# actifs et marqués `from_default_list`.
#
# Retour : retire « Violoncelle » et « Autre » s'ils ont été ajoutés par la liste de départ, n'ont pas changé de
# libellé, ne sont pas « retirés » et ne servent à aucun rendez-vous (même règle que la 0018). L'ordre des autres
# instruments n'est pas remis : seul compte leur ordre relatif, qui ne change pas.
#
# Les libellés sont écrits ici exprès (et non importés de core/instruments.py) : une migration déjà appliquée ne doit
# pas changer de sens si la liste du code change. core/tests/test_instruments_depart.py vérifie que la 0018 suivie
# de cette migration donne bien la liste de core/instruments.py.

import unicodedata

from django.db import migrations
from django.db.models import F

CELLO = "Violoncelle"
AFTER_CELLO = "Alto"
OTHER = "Autre"
OTHER_SPELLINGS = ("autre", "autres")


def comparable(text):
    decomposed = unicodedata.normalize("NFKD", str(text))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).casefold().split())


def add_cello_and_other(apps, schema_editor):
    Instrument = apps.get_model("core", "Instrument")
    known = {comparable(name) for name in Instrument.objects.values_list("name", flat=True)}

    if comparable(CELLO) not in known:
        alto = next(
            (
                item
                for item in Instrument.objects.filter(retired=False).order_by("position", "name")
                if comparable(item.name) == comparable(AFTER_CELLO)
            ),
            None,
        )
        if alto is not None:
            Instrument.objects.filter(position__gt=alto.position).update(position=F("position") + 1)
            position = alto.position + 1
        else:
            position = (Instrument.objects.order_by("-position").values_list("position", flat=True).first() or 0) + 1
        Instrument.objects.create(name=CELLO, position=position, active=True, from_default_list=True)

    if not known & set(OTHER_SPELLINGS):
        last = Instrument.objects.order_by("-position").values_list("position", flat=True).first() or 0
        Instrument.objects.create(name=OTHER, position=last + 1, active=True, from_default_list=True)


def remove_unused_cello_and_other(apps, schema_editor):
    Instrument = apps.get_model("core", "Instrument")
    Booking = apps.get_model("core", "Booking")
    used = {comparable(name) for name in Booking.objects.order_by().values_list("instrument", flat=True).distinct()}
    candidates = Instrument.objects.filter(from_default_list=True, retired=False, name__in=(CELLO, OTHER))
    for instrument in candidates:
        if comparable(instrument.name) not in used:
            instrument.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0028_hauteur_fixe_et_reservation_ouverte"),
    ]

    operations = [
        migrations.RunPython(add_cello_and_other, remove_unused_cello_and_other),
    ]
