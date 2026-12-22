"""Jours fériés français (audit du 21/12/2026, MET-02), pour pré-remplir les fermetures de l'établissement.

Les onze jours fériés légaux de métropole (code du travail, article L3133-1) : 1er janvier, lundi de Pâques,
1er mai, 8 mai, Ascension, lundi de Pentecôte, 14 juillet, 15 août, 1er novembre, 11 novembre, 25 décembre. Les jours
propres à l'Alsace-Moselle et aux outre-mer ne sont pas proposés. Rien n'est fermé d'office : l'agent coche les jours
à fermer (le lundi de Pentecôte, par exemple, peut être travaillé au titre de la journée de solidarité).

Le calcul se fait sans réseau (le serveur ne joint pas forcément Internet) : date de Pâques par l'algorithme dit
« anonyme grégorien » (Meeus/Jones/Butcher), les autres fêtes mobiles s'en déduisent.
"""

import datetime as dt


def easter(year):
    """Dimanche de Pâques (calendrier grégorien)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741 (nom de l'algorithme publié)
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def french_public_holidays(year):
    """Jours fériés de l'année, dans l'ordre : [(date, nom), …]."""
    sunday = easter(year)
    days = [
        (dt.date(year, 1, 1), "Jour de l'an"),
        (sunday + dt.timedelta(days=1), "Lundi de Pâques"),
        (dt.date(year, 5, 1), "Fête du Travail"),
        (dt.date(year, 5, 8), "Victoire 1945"),
        (sunday + dt.timedelta(days=39), "Ascension"),
        (sunday + dt.timedelta(days=50), "Lundi de Pentecôte"),
        (dt.date(year, 7, 14), "Fête nationale"),
        (dt.date(year, 8, 15), "Assomption"),
        (dt.date(year, 11, 1), "Toussaint"),
        (dt.date(year, 11, 11), "Armistice 1918"),
        (dt.date(year, 12, 25), "Noël"),
    ]
    return sorted(days)


def holidays_between(first_day, last_day):
    """Jours fériés de first_day à last_day inclus : [(date, nom), …]."""
    found = []
    for year in range(first_day.year, last_day.year + 1):
        found += [(day, name) for day, name in french_public_holidays(year) if first_day <= day <= last_day]
    return found
