"""Export CSV pour tableur (Excel, LibreOffice) : mêmes règles pour tous les fichiers du module.

- UTF-8 avec BOM (Excel reconnaît ainsi les accents) ;
- séparateur point-virgule (la virgule sert de séparateur décimal en français) ;
- nombres à virgule décimale, dates JJ/MM/AAAA (mises en forme par l'appelant) ;
- protection contre l'injection de formule : une cellule TEXTE qui commence par = + - @ tabulation ou
  retour chariot est précédée d'une apostrophe. Sans cela, un nom d'élève saisi « =HYPERLINK(…) » serait
  exécuté à l'ouverture du fichier. Les nombres ne sont jamais préfixés.
"""

import csv
import datetime as dt
import io
from decimal import Decimal

from django.http import HttpResponse
from django.utils.http import content_disposition_header
from django.utils.text import slugify

from core import timeutils

BOM = "\ufeff"
DELIMITER = ";"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_text(value):
    """Texte inoffensif pour un tableur : apostrophe devant tout ce qui ressemble à une formule."""
    if value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def cell(value):
    """Valeur Python -> texte de cellule."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (int, float, Decimal)):
        return str(value).replace(".", ",")
    if isinstance(value, dt.datetime):
        if value.tzinfo:
            value = timeutils.to_local(value)  # toujours l'heure de Paris, jamais l'heure UTC de la base
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, dt.time):
        return value.strftime("%H:%M")
    if isinstance(value, dt.date):
        return value.strftime("%d/%m/%Y")
    return safe_text(str(value))


def write_csv(handle, header, rows):
    """Écrit un fichier CSV complet (BOM compris) dans un fichier BINAIRE, ligne par ligne.

    Les lignes peuvent être lues au fur et à mesure (générateur) : rien n'est gardé en mémoire (export complet).
    """
    text = io.TextIOWrapper(handle, encoding="utf-8", newline="")
    try:
        text.write(BOM)
        writer = csv.writer(text, delimiter=DELIMITER, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        writer.writerow([safe_text(str(title)) for title in header])
        for row in rows:
            writer.writerow([cell(value) for value in row])
        text.flush()
    finally:
        text.detach()  # le fichier appartient à l'appelant : il n'est pas fermé ici


def csv_bytes(header, rows):
    """Contenu complet d'un fichier CSV (octets), BOM compris."""
    buffer = io.BytesIO()
    write_csv(buffer, header, rows)
    return buffer.getvalue()


def file_name(*parts, extension="csv"):
    """Nom de fichier ASCII : « resco-par-professeur_du-2026-09-15_au-2026-10-15_export-2026-10-15.csv »."""
    words = [slugify(str(part)) for part in parts if part]
    return "_".join(word for word in words if word) + f".{extension}"


def attachment(content, name, content_type):
    """Réponse de téléchargement. Les pages de l'espace agents ne sont jamais mises en cache (middleware)."""
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = content_disposition_header(True, name)
    response["Cache-Control"] = "no-store"
    return response


def csv_response(header, rows, name):
    return attachment(csv_bytes(header, rows), name, "text/csv; charset=utf-8")


def table_response(table, name):
    """Réponse CSV d'un reports.tables.Table (en-têtes en français, ligne « Total » comprise)."""
    return csv_response(table.csv_header(), table.csv_rows(), name)
