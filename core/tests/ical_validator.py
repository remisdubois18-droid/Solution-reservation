"""Validateur iCalendar strict, écrit pour les tests du lien avec Outlook (aucune bibliothèque).

Il vérifie ce qu'Outlook et Exchange exigent, et ce que la RFC 5545 impose à l'écriture :
- texte en UTF-8 valide (un repli au milieu d'un caractère le casse : le décodage strict échoue) ;
- lignes terminées par CRLF, aucun CR ni LF isolé, aucune ligne de plus de 75 octets (sans le CRLF) ;
- lignes repliées par CRLF suivi d'une espace ou d'une tabulation ;
- syntaxe « NOM;PARAM=valeur:valeur » (noms en lettres, chiffres et tirets ; paramètre entre guillemets s'il contient
  « : ; , ») ;
- textes échappés : « \\ » seulement devant « \\ ; , n N », aucun « ; » ni « , » nu (sauf séparateur de CATEGORIES) ;
- dates et heures en UTC (« AAAAMMJJTHHMMSSZ »), dates réelles ;
- blocs BEGIN/END imbriqués et fermés ; VCALENDAR avec PRODID et VERSION:2.0 ; VEVENT avec un seul UID, un seul
  DTSTAMP, un seul DTSTART, DTEND après DTSTART ; UID uniques dans un abonnement ;
- invitation (METHOD) : ORGANIZER et ATTENDEE en « mailto: », STATUS:CANCELLED pour une annulation.

`parse(data)` renvoie la liste des composants VEVENT (dictionnaires « NOM » → liste de (paramètres, valeur
déséchappée)) et les propriétés du VCALENDAR ; toute faute lève AssertionError avec la ligne en cause.
"""

import datetime as dt
import re

NAME = re.compile(r"^[A-Za-z0-9-]+$")
PARAM = re.compile(r';([A-Za-z0-9-]+)=("[^"\x00-\x1f]*"|[^";:,\x00-\x1f]*)')
UTC_STAMP = re.compile(r"^\d{8}T\d{6}Z$")
TEXT_PROPERTIES = {"SUMMARY", "DESCRIPTION", "X-WR-CALNAME", "LOCATION", "COMMENT", "UID"}
DATE_TIME_PROPERTIES = {"DTSTAMP", "DTSTART", "DTEND", "LAST-MODIFIED", "CREATED"}
STATUSES = {"CONFIRMED", "TENTATIVE", "CANCELLED"}


class ParsedCalendar:
    def __init__(self, properties, events):
        self.properties = properties
        self.events = events

    def value(self, name):
        values = self.properties.get(name) or []
        return values[0][1] if values else None


def _check_text(name, value, line):
    """Échappements d'une valeur TEXT (liste séparée par des virgules pour CATEGORIES)."""
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\":
            assert index + 1 < len(value) and value[index + 1] in "\\;,nN", f"échappement invalide : {line!r}"
            index += 2
            continue
        assert char != ";", f"« ; » non échappé : {line!r}"
        assert char != "," or name == "CATEGORIES", f"« , » non échappé : {line!r}"
        index += 1


def unescape(value):
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def _split_list(value):
    """Valeurs d'une liste TEXT séparée par des virgules non échappées."""
    parts, current, index = [], "", 0
    while index < len(value):
        if value[index] == "\\":
            current += value[index : index + 2]
            index += 2
            continue
        if value[index] == ",":
            parts.append(current)
            current = ""
        else:
            current += value[index]
        index += 1
    parts.append(current)
    return [unescape(part) for part in parts]


def _stamp(value, line):
    assert UTC_STAMP.match(value), f"heure qui n'est pas en UTC (…Z) : {line!r}"
    return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)


def physical_lines(data):
    """Lignes physiques, après les contrôles d'octets (UTF-8, CRLF, 75 octets)."""
    assert isinstance(data, bytes)
    text = data.decode("utf-8")  # strict : un caractère coupé par un repli échoue ici
    assert text.endswith("\r\n"), "le texte ne finit pas par CRLF"
    lines = text[:-2].split("\r\n")
    for line in lines:
        assert "\r" not in line and "\n" not in line, f"CR ou LF isolé : {line!r}"
        assert len(line.encode("utf-8")) <= 75, f"ligne de plus de 75 octets : {line!r}"
        assert not re.search(r"[\x00-\x08\x0a-\x1f\x7f]", line), f"caractère de contrôle : {line!r}"
        assert line, "ligne vide"
    return lines


def logical_lines(data):
    logical = []
    for line in physical_lines(data):
        if line[0] in " \t":
            assert logical, "le texte commence par une ligne de suite"
            logical[-1] += line[1:]
        else:
            logical.append(line)
    return logical


def parse(data, *, method=None):
    """Valide `data` (octets) et renvoie un ParsedCalendar. `method` : METHOD attendue (None : abonnement)."""
    stack = []
    calendar_props = {}
    events = []
    current = None
    for line in logical_lines(data):
        colon = _value_colon(line)
        head, value = line[:colon], line[colon + 1 :]
        name = head.split(";", 1)[0]
        assert NAME.match(name), f"nom de propriété invalide : {line!r}"
        params = {}
        rest = head[len(name) :]
        while rest:
            match = PARAM.match(rest)
            assert match, f"paramètre invalide : {line!r}"
            params[match.group(1).upper()] = match.group(2).strip('"')
            rest = rest[match.end() :]
        name = name.upper()
        if name == "BEGIN":
            stack.append(value)
            if value == "VEVENT":
                assert stack == ["VCALENDAR", "VEVENT"], f"VEVENT hors d'un VCALENDAR : {stack}"
                current = {}
            continue
        if name == "END":
            assert stack and stack[-1] == value, f"END:{value} sans BEGIN correspondant"
            stack.pop()
            if value == "VEVENT":
                events.append(current)
                current = None
            continue
        assert stack, f"propriété hors de tout bloc : {line!r}"
        if name in TEXT_PROPERTIES or name == "CATEGORIES":
            _check_text(name, value, line)
            parsed = _split_list(value) if name == "CATEGORIES" else unescape(value)
        elif name in DATE_TIME_PROPERTIES:
            parsed = _stamp(value, line)
        else:
            parsed = value
        target = current if current is not None else calendar_props
        target.setdefault(name, []).append((params, parsed))
    assert not stack, f"blocs non fermés : {stack}"
    _check_calendar(calendar_props, events, method)
    return ParsedCalendar(calendar_props, events)


def _value_colon(line):
    """Position du « : » qui sépare le nom (et ses paramètres) de la valeur : hors des guillemets."""
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            return index
    raise AssertionError(f"ligne sans « : » : {line!r}")


def _one(event, name):
    values = event.get(name) or []
    assert len(values) == 1, f"{name} présent {len(values)} fois dans {event.get('UID')}"
    return values[0][1]


def _check_calendar(props, events, method):
    assert len(props.get("PRODID", [])) == 1, "PRODID manquant ou répété"
    assert [value for _p, value in props.get("VERSION", [])] == ["2.0"], "VERSION:2.0 manquant"
    methods = [value for _p, value in props.get("METHOD", [])]
    assert methods == ([method] if method else []), f"METHOD inattendue : {methods}"
    uids = []
    for event in events:
        uids.append(_one(event, "UID"))
        _one(event, "DTSTAMP")
        start = _one(event, "DTSTART")
        end = _one(event, "DTEND")
        assert end > start, f"DTEND avant DTSTART : {event['UID']}"
        if "SEQUENCE" in event:
            assert re.fullmatch(r"\d+", _one(event, "SEQUENCE")), "SEQUENCE n'est pas un entier"
        if "STATUS" in event:
            assert _one(event, "STATUS") in STATUSES
        if method:
            for name in ("ORGANIZER", "ATTENDEE"):
                assert _one(event, name).startswith("mailto:"), f"{name} sans mailto:"
            assert "SEQUENCE" in event, "invitation sans SEQUENCE"
            if method == "CANCEL":
                assert _one(event, "STATUS") == "CANCELLED", "annulation sans STATUS:CANCELLED"
    assert len(uids) == len(set(uids)), "UID en double"
    if method:
        assert len(events) == 1, "une invitation porte un seul rendez-vous"
