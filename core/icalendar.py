"""Écriture de fichiers iCalendar (RFC 5545), sans bibliothèque : abonnement d'agenda et invitations pour Outlook.

Seules les règles dont Outlook et Exchange ont besoin sont écrites ici (core/services/outlook.py choisit le contenu) :
- lignes terminées par CRLF, repliées à 75 octets (UTF-8, jamais au milieu d'un caractère) : la suite d'une ligne
  repliée commence par une espace ;
- textes échappés : « \\ », « ; », « , » et les retours à la ligne (« \\n ») ; les autres caractères de contrôle sont
  retirés (ils rendraient le fichier illisible) ;
- dates et heures en UTC (« 20261117T130000Z ») : aucun fuseau à décrire (VTIMEZONE), Outlook les affiche à l'heure
  de l'ordinateur. Le passage à l'heure d'été ou d'hiver est donc juste sans calcul de notre part.

Le module ne lit aucun modèle : il reçoit des valeurs déjà choisies, ce qui le rend facile à tester.
"""

import datetime as dt
import re

CRLF = "\r\n"
# Longueur maximale d'une ligne, sans le CRLF (RFC 5545, §3.1).
MAX_OCTETS = 75
PRODID = "-//Rendevo//Agenda//FR"

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def escape_text(value):
    """Valeur de type TEXT échappée (RFC 5545, §3.3.11)."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def escape_param(value):
    """Valeur d'un paramètre (CN=…) : entre guillemets si elle contient « : ; , » ; guillemets et contrôles retirés."""
    text = _CONTROL.sub("", str(value or "").replace("\r", " ").replace("\n", " ")).replace('"', "'").strip()
    return f'"{text}"' if re.search(r"[:;,]", text) else text


def utc_stamp(moment):
    """Date et heure en UTC, au format « AAAAMMJJTHHMMSSZ ». `moment` doit porter un fuseau."""
    if moment.tzinfo is None:
        raise ValueError("Heure sans fuseau.")
    return moment.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def fold(line):
    """Ligne repliée : morceaux d'au plus 75 octets, la suite précédée d'une espace (qui compte dans les 75)."""
    pieces = []
    current = ""
    size = 0
    limit = MAX_OCTETS
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > limit:
            pieces.append(current)
            current, size, limit = " ", 1, MAX_OCTETS
        current += char
        size += width
    pieces.append(current)
    return CRLF.join(pieces)


def content_line(name, value, params=None):
    """Une propriété : NOM;PARAM=…:valeur, déjà repliée. `value` est écrite telle quelle (échappée par l'appelant)."""
    head = name
    for key, param in (params or {}).items():
        head += f";{key}={param}"
    return fold(f"{head}:{value}")


def event_lines(event):
    """Lignes d'un VEVENT. `event` : dictionnaire (voir core/services/outlook.py), clés facultatives ignorées si vides.

    Clés : uid, dtstamp, start, end (heures avec fuseau), summary, description, url, categories (liste), status
    (CONFIRMED, TENTATIVE, CANCELLED), transparent (booléen), sequence (entier), last_modified, organizer et
    attendee ((nom, adresse e-mail)).
    """
    lines = [
        "BEGIN:VEVENT",
        content_line("UID", escape_text(event["uid"])),
        content_line("DTSTAMP", utc_stamp(event["dtstamp"])),
        content_line("DTSTART", utc_stamp(event["start"])),
        content_line("DTEND", utc_stamp(event["end"])),
    ]
    if event.get("sequence") is not None:
        lines.append(content_line("SEQUENCE", str(int(event["sequence"]))))
    if event.get("last_modified"):
        lines.append(content_line("LAST-MODIFIED", utc_stamp(event["last_modified"])))
    lines.append(content_line("SUMMARY", escape_text(event["summary"])))
    if event.get("description"):
        lines.append(content_line("DESCRIPTION", escape_text(event["description"])))
    if event.get("url"):
        lines.append(content_line("URL", event["url"], {"VALUE": "URI"}))
    if event.get("categories"):
        lines.append(content_line("CATEGORIES", ",".join(escape_text(name) for name in event["categories"])))
    if event.get("organizer"):
        name, address = event["organizer"]
        lines.append(content_line("ORGANIZER", f"mailto:{address}", {"CN": escape_param(name)}))
    if event.get("attendee"):
        name, address = event["attendee"]
        params = {
            "CN": escape_param(name),
            "CUTYPE": "INDIVIDUAL",
            "ROLE": "REQ-PARTICIPANT",
            "PARTSTAT": "NEEDS-ACTION",
            "RSVP": "FALSE",
        }
        lines.append(content_line("ATTENDEE", f"mailto:{address}", params))
    if event.get("status"):
        lines.append(content_line("STATUS", event["status"]))
    lines.append(content_line("TRANSP", "TRANSPARENT" if event.get("transparent") else "OPAQUE"))
    lines.append(content_line("CLASS", "PRIVATE"))
    lines.append("END:VEVENT")
    return lines


def calendar(events, *, method=None, name=None, refresh_minutes=None):
    """Texte complet d'un VCALENDAR (CRLF, lignes repliées), terminé par CRLF.

    `method` : REQUEST ou CANCEL pour une invitation (iTIP, RFC 5546) ; rien pour un abonnement. `name` : nom proposé
    pour l'agenda abonné. `refresh_minutes` : délai de relecture conseillé à l'agenda abonné.
    """
    lines = ["BEGIN:VCALENDAR", content_line("PRODID", PRODID), "VERSION:2.0", "CALSCALE:GREGORIAN"]
    if method:
        lines.append(content_line("METHOD", method))
    if name:
        lines.append(content_line("X-WR-CALNAME", escape_text(name)))
    if refresh_minutes:
        duration = f"PT{int(refresh_minutes)}M"
        lines.append(content_line("REFRESH-INTERVAL", duration, {"VALUE": "DURATION"}))
        lines.append(content_line("X-PUBLISHED-TTL", duration))
    for event in events:
        lines.extend(event_lines(event))
    lines.append("END:VCALENDAR")
    return CRLF.join(lines) + CRLF
