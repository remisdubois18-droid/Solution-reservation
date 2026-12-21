"""Jours fériés français (métropole hors Alsace-Moselle), pour pré-remplir une fermeture de l'établissement (audit
MET-02).

Les onze jours fériés de l'article L3133-1 du Code du travail : six à date fixe, et quatre qui dépendent de Pâques
(lundi de Pâques, Ascension, lundi de Pentecôte), calculé ici sans bibliothèque (algorithme grégorien anonyme, dit
« de Meeus/Jones/Butcher »). Ce ne sont que des propositions : l'agent choisit ceux où l'établissement ferme (le lundi
de Pentecôte, journée de solidarité, est parfois travaillé). Le calendrier des vacances scolaires n'est pas importé.
"""

import datetime as dt


def easter_sunday(year):
    """Dimanche de Pâques (calendrier grégorien) de l'année `year`."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    leap = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * leap) // 451
    month, day = divmod(h + leap - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def french_holidays(year):
    """[(date, nom)] des jours fériés de l'année, dans l'ordre du calendrier."""
    easter = easter_sunday(year)
    days = [
        (dt.date(year, 1, 1), "Jour de l'an"),
        (easter + dt.timedelta(days=1), "Lundi de Pâques"),
        (dt.date(year, 5, 1), "Fête du Travail"),
        (dt.date(year, 5, 8), "Victoire 1945"),
        (easter + dt.timedelta(days=39), "Ascension"),
        (easter + dt.timedelta(days=50), "Lundi de Pentecôte"),
        (dt.date(year, 7, 14), "Fête nationale"),
        (dt.date(year, 8, 15), "Assomption"),
        (dt.date(year, 11, 1), "Toussaint"),
        (dt.date(year, 11, 11), "Armistice 1918"),
        (dt.date(year, 12, 25), "Noël"),
    ]
    return sorted(days)


def upcoming_holidays(first_day, last_day):
    """[(date, nom)] des jours fériés de first_day à last_day inclus."""
    found = []
    for year in range(first_day.year, last_day.year + 1):
        found.extend(item for item in french_holidays(year) if first_day <= item[0] <= last_day)
    return found
