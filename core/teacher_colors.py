"""Couleurs des professeurs, en feuille de style servie par l'application.

La politique de sécurité du contenu (CSP, core.middleware) interdit tout attribut « style » dans les pages : un
attaquant capable d'injecter du HTML ne peut donc pas non plus y glisser de CSS. La couleur de chaque professeur
(choisie par l'administrateur) ne peut plus être écrite dans la page : elle est publiée ici, dans une petite feuille
de style (adresse « /couleurs-professeurs.css »), sous la forme d'une classe par professeur :

    .teacher-color-12{--teacher-color:#2c6e49;--teacher-ink:#ffffff}

Les gabarits posent la classe (filtre `teacher_color_class`) et les feuilles de style statiques utilisent les
variables (avatar, pastille, bordure d'un rendez-vous dans l'agenda…). La couleur est revérifiée (#RRGGBB) avant
d'être écrite : une valeur corrompue en base devient la couleur par défaut, jamais une règle CSS.

La feuille est publique et liste tous les professeurs, inactifs compris (l'agenda montre aussi leurs anciens
rendez-vous) : elle révèle leurs numéros et leurs couleurs, rien d'autre (ni nom, ni discipline). Accepté.

L'adresse de la feuille porte un numéro de version (empreinte de son contenu) : le navigateur la garde en cache
tant que les couleurs ne changent pas, et la recharge dès qu'une couleur change.
"""

import hashlib
import re

DEFAULT_COLOR = "#76546e"
INK = (0x28, 0x26, 0x2A)  # couleur du texte du site (variable --ink)
WHITE = (255, 255, 255)
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
CLASS_PREFIX = "teacher-color-"


def safe_color(value):
    """La couleur si elle est au format #RRGGBB, sinon la couleur par défaut."""
    return value if isinstance(value, str) and HEX_COLOR.match(value) else DEFAULT_COLOR


def _luminance(rgb):
    """Luminance relative WCAG d'une couleur (r, v, b) de 0 à 255."""
    channels = []
    for value in rgb:
        c = value / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(first, second):
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def color_variables(color):
    """Déclarations CSS d'une couleur de professeur : la couleur (revérifiée) et la couleur de texte la plus lisible
    sur ce fond (blanc ou texte sombre, contraste WCAG)."""
    color = safe_color(color)
    rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
    ink = "#ffffff" if _contrast(rgb, WHITE) >= _contrast(rgb, INK) else "#28262a"
    return f"--teacher-color:{color};--teacher-ink:{ink}"


def class_name(teacher_id):
    """Classe CSS de la couleur d'un professeur (« teacher-color-12 »), ou chaîne vide si l'identifiant manque."""
    try:
        return f"{CLASS_PREFIX}{int(teacher_id)}"
    except (TypeError, ValueError):
        return ""


def stylesheet():
    """Texte de la feuille de style : une règle par professeur (actif ou non : l'agenda montre aussi les anciens)."""
    from core.models import Teacher  # import tardif : ce module est chargé par les gabarits

    # Aucun commentaire en tête : la feuille est servie à tous les visiteurs, et le nom de ce fichier n'a rien à y
    # faire (constat complement-securite#5). L'empreinte change une fois : chaque navigateur la recharge une fois.
    lines = []
    for pk, color in Teacher.objects.order_by("pk").values_list("pk", "color"):
        lines.append(f".{class_name(pk)}{{{color_variables(color)}}}")
    return "\n".join(lines) + "\n"


def version(text=None):
    """Empreinte courte du contenu de la feuille, utilisée comme numéro de version dans son adresse."""
    text = stylesheet() if text is None else text
    return hashlib.sha256(text.encode()).hexdigest()[:16]
