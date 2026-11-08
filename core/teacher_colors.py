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


# ---------------------------------------------------------------------------
# Couleur d'une case de l'agenda choisie par un agent (page « Personnaliser mon agenda », staff/affichage.py)
# ---------------------------------------------------------------------------
# La case prend la couleur choisie comme FOND : le texte doit rester lisible quelle qu'elle soit (contraste WCAG de
# 4,5:1 au moins), et la case doit se détacher du blanc de la grille (bordure à 3:1 au moins). Tout est calculé ici,
# côté serveur, à partir d'une couleur revérifiée : la page ne reçoit que des valeurs « #rrggbb ».
BLACK = (0, 0, 0)
SITE_INK = "#28262a"
MIN_TEXT_CONTRAST = 4.5
MIN_EDGE_CONTRAST = 3.0
# Fond le plus sombre sur lequel une case ou une pastille de légende peut se trouver : le fond des pages (variable
# --paper, où est posée la légende). La grille est blanche, la colonne du jour #faf8fa : une bordure à 3:1 sur ce fond
# l'est aussi sur eux (ils sont plus clairs).
PAGE_BACKGROUND = (0xF7, 0xF6, 0xF2)


def _rgb(color):
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def _hex(rgb):
    return "#" + "".join(f"{value:02x}" for value in rgb)


def _mix(rgb, target, share):
    """Couleur `rgb` rapprochée de `target` (share = 0 : inchangée ; 1 : `target`), arrondie : les contrastes sont
    vérifiés sur la couleur réellement écrite dans la feuille de style."""
    return tuple(round(value + (goal - value) * share) for value, goal in zip(rgb, target))


def contrast_ratio(first, second):
    """Rapport de contraste WCAG entre deux couleurs « #rrggbb » (de 1 à 21)."""
    return _contrast(_rgb(safe_color(first)), _rgb(safe_color(second)))


def readable_ink(color):
    """Couleur du texte posé sur le fond `color` : le texte sombre du site ou le blanc (le plus lisible des deux), et le
    noir pur quand aucun des deux n'atteint 4,5:1 (fond de luminosité moyenne, gris #777777 par exemple). Entre le noir
    et le blanc, l'un des deux dépasse toujours 4,5:1 : le texte reste lisible quelle que soit la couleur choisie."""
    rgb = _rgb(safe_color(color))
    candidates = sorted(((_contrast(rgb, _rgb(SITE_INK)), SITE_INK), (_contrast(rgb, WHITE), "#ffffff")), reverse=True)
    best_ratio, best = candidates[0]
    if best_ratio >= MIN_TEXT_CONTRAST:
        return best
    return "#000000" if _contrast(rgb, BLACK) >= _contrast(rgb, WHITE) else "#ffffff"


def case_colors(color):
    """Couleurs d'une case de l'agenda dont le fond est `color` (revérifiée) :

    - fill : le fond choisi ;
    - ink : le texte (readable_ink) ;
    - fill_alt : seconde teinte des cases à motif rayé (fermeture, créneau personnel qui bloque, créneau prioritaire),
      un peu plus proche du texte, ou un peu plus éloignée si le contraste du texte devait passer sous 4,5:1 ;
    - edge : la bordure, assez foncée pour se voir sur le fond le plus sombre où la case peut se trouver (3:1 sur le
      fond des pages, donc aussi sur le blanc de la grille et la colonne du jour), sinon la couleur elle-même.

    Couleur foncée : la bordure a la couleur du fond. Les tirets et les pointillés restent visibles parce que le fond
    de la case s'arrête sous la bordure (staff.css, `background-clip`) : leurs vides laissent voir la grille.
    """
    fill = safe_color(color).lower()
    rgb = _rgb(fill)
    ink = readable_ink(fill)
    ink_rgb = _rgb(ink)
    alt = _mix(rgb, ink_rgb, 0.12)
    if _contrast(alt, ink_rgb) < MIN_TEXT_CONTRAST:
        alt = _mix(rgb, BLACK if ink == "#ffffff" else WHITE, 0.15)
    edge = rgb
    share = 0.0
    while _contrast(edge, PAGE_BACKGROUND) < MIN_EDGE_CONTRAST and share < 1:
        share = min(1.0, share + 0.05)
        edge = _mix(rgb, BLACK, share)
    return {"fill": fill, "fill_alt": _hex(alt), "ink": ink, "edge": _hex(edge)}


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
