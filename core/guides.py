"""Aide intégrée : les guides d'utilisation (docs/utilisateur/guide-*.md) affichés en page lisible (audit du 21/12/2026,
chantier 20, constat UTI-01).

Avant : la page renvoyait le fichier Markdown tel quel, en texte brut, et seuls les agents qui entrent dans
l'administration pouvaient la lire. Désormais :

- le Markdown est converti en HTML ICI, côté serveur, par markdown-it-py (seul module qui l'importe). Le HTML écrit
  dans un guide n'est jamais repris : il est affiché comme du texte (option « html » coupée). Les images sont coupées
  (la politique de sécurité du contenu n'admet que les ressources du site). Un lien ne garde son adresse que s'il mène
  à une partie de la page, à un autre guide que l'agent peut lire, ou à une adresse https/http/mailto ; les autres
  (documents d'exploitation, réservés à la DSI et non servis par l'application) deviennent du texte ;
- chaque titre reçoit un identifiant calculé comme sur GitHub, si bien que les liens internes déjà écrits dans les
  guides (« [§2.6](#26-les-comptes-…) ») fonctionnent ; le sommaire est fait des titres de niveau 2 et 3 ;
- la partie « L'essentiel en une page » (« En deux minutes » pour le guide des familles) est mise à part, en tête de
  page ;
- les parties propres à un mode de connexion que l'installation n'a pas mis en service sont retirées. Elles sont
  balisées dans les guides par des commentaires HTML (invisibles sur GitHub) :

      <!-- connexion:annuaire -->            ligne seule : début d'un passage (titre, paragraphes, tableau…)
      <!-- /connexion:annuaire -->           ligne seule : fin du passage
      … texte … <!-- connexion:annuaire -->  en fin de ligne : cette ligne seulement (ligne d'un tableau, par exemple)

  « annuaire » suit RESCO_LDAP_URI, « microsoft » suit RESCO_OIDC_ISSUER, comme core.context_processors (core
  n'importe jamais accounts).

Qui lit quoi (guides_for) : tout agent lit le guide du professeur (connexion, agenda, rendez-vous : les écrans de
tous), celui du gestionnaire et celui des familles ; le guide de l'administrateur suit l'onglet Administration
(core.permissions.can_enter_administration), comme avant. Chaque profil a « son » guide (own_guide), proposé en
premier.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from urllib.parse import unquote

from django.conf import settings
from django.utils.safestring import mark_safe
from markdown_it import MarkdownIt

from core import permissions

# Liste fermée : rien n'est lu en dehors. Ordre d'affichage du menu de l'aide.
GUIDES = {
    "professeur": ("guide-professeur.md", "Guide du professeur"),
    "gestionnaire": ("guide-gestionnaire.md", "Guide du gestionnaire"),
    "administrateur": ("guide-administrateur.md", "Guide de l'administrateur"),
    "famille": ("guide-famille.md", "Guide des familles"),
}

# Titre de la fiche mise en tête de page.
ESSENTIAL_TITLES = ("L'essentiel en une page", "En deux minutes")

CONNECTION_KINDS = ("annuaire", "microsoft")
_BLOCK_START = re.compile(r"^\s*<!-{2} connexion:([a-z]+) -{2}>\s*$")
_BLOCK_END = re.compile(r"^\s*<!-{2} /connexion:([a-z]+) -{2}>\s*$")
_LINE_MARK = re.compile(r"\s*<!-{2} connexion:([a-z]+) -{2}>\s*$")
_GUIDE_LINK = re.compile(r"^(guide-[a-z]+\.md)(?:#(.*))?$")
_EXTERNAL = ("https://", "http://", "mailto:")


def guide_path(name):
    return settings.BASE_DIR / "docs" / "utilisateur" / GUIDES[name][0]


def guides_for(user):
    """Noms des guides que l'agent peut lire, dans l'ordre du menu de l'aide."""
    admin = permissions.can_enter_administration(user)
    return [name for name in GUIDES if name != "administrateur" or admin]


def own_guide(user):
    """Le guide du profil de l'agent : administrateur, gestionnaire, ou professeur (lecteur compris). Un profil sans
    agenda qui travaille dans l'administration (DPO) lit le guide de l'administrateur (sa partie 7)."""
    if user.role == user.Role.ADMIN:
        return "administrateur"
    if user.role == user.Role.MANAGER:
        return "gestionnaire"
    if not permissions.sees_agendas(user) and permissions.can_enter_administration(user):
        return "administrateur"
    return "professeur"


def enabled_connections():
    """Modes de connexion facultatifs mis en service par l'installation."""
    enabled = set()
    if getattr(settings, "RESCO_LDAP_URI", ""):
        enabled.add("annuaire")
    if getattr(settings, "RESCO_OIDC_ISSUER", ""):
        enabled.add("microsoft")
    return frozenset(enabled)


class GuideFormatError(ValueError):
    """Balises « connexion: » mal formées dans un guide (un test les contrôle dans les quatre guides)."""


def filter_connections(text, enabled):
    """Retire les passages balisés d'un mode de connexion absent ; enlève toutes les balises."""
    kept = []
    current = None  # mode du passage ouvert
    for number, line in enumerate(text.split("\n"), start=1):
        start, end = _BLOCK_START.match(line), _BLOCK_END.match(line)
        if start or end:
            kind = (start or end).group(1)
            if kind not in CONNECTION_KINDS:
                raise GuideFormatError(f"ligne {number} : mode de connexion inconnu « {kind} »")
            if start and current is not None:
                raise GuideFormatError(f"ligne {number} : passage ouvert dans un autre passage")
            if end and current != kind:
                raise GuideFormatError(f"ligne {number} : fin de passage sans début")
            current = kind if start else None
            continue
        mark = _LINE_MARK.search(line)
        if mark:
            if mark.group(1) not in CONNECTION_KINDS:
                raise GuideFormatError(f"ligne {number} : mode de connexion inconnu « {mark.group(1)} »")
            if mark.group(1) not in enabled:
                continue
            line = line[: mark.start()]
        if current is not None and current not in enabled:
            continue
        kept.append(line)
    if current is not None:
        raise GuideFormatError("passage « connexion: » jamais refermé")
    return "\n".join(kept)


def slugify(text):
    """Identifiant d'un titre, calculé comme GitHub : minuscules, ponctuation retirée, espaces changés en tirets."""
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


def _inline_text(token):
    return "".join(child.content for child in token.children or () if child.type in ("text", "code_inline"))


def _parser():
    # « commonmark » + tableaux. html=False : tout HTML écrit dans un guide est échappé (affiché tel quel). Pas
    # d'images (CSP), pas de liens automatiques sur du texte nu, pas de typographie automatique.
    return (
        MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
        .enable("table")
        .disable("image")
    )


@dataclass(frozen=True)
class RenderedGuide:
    title: str
    intro_html: str
    essential_title: str
    essential_html: str
    toc: tuple  # (niveau, identifiant, texte)
    body_html: str


def _add_heading_ids(tokens):
    """Donne un identifiant à chaque titre (doublons : -1, -2… comme GitHub) ; renvoie les identifiants."""
    seen = {}
    ids = set()
    for index, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        base = slugify(_inline_text(tokens[index + 1])) or "partie"
        count = seen.get(base, 0)
        anchor = base if count == 0 else f"{base}-{count}"
        while anchor in ids:  # « Foo », « Foo », « foo-1 » : jamais deux fois le même identifiant
            count += 1
            anchor = f"{base}-{count}"
        seen[base] = count + 1
        token.attrSet("id", anchor)
        ids.add(anchor)
    return ids


# Identifiants déjà pris par la page (en-tête, gabarits) : un titre de guide ne doit jamais les reprendre (test).
PAGE_IDS = frozenset(
    {"main-content", "management-content", "notifications", "guide-essentiel-titre", "guide-sommaire-titre"}
)
ESSENTIAL_ANCHOR = "guide-essentiel-titre"


def _page_anchors(tokens, ids):
    """Identifiants qui existeront vraiment dans la page : le titre de niveau 1 devient celui de la page (son
    identifiant disparaît) ; celui de la fiche « L'essentiel » est remplacé par ESSENTIAL_ANCHOR (_target)."""
    anchors = dict.fromkeys(ids)
    for index, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        anchor = token.attrGet("id")
        if token.tag == "h1" and index == 0:
            anchors.pop(anchor, None)
        elif token.tag == "h2" and _inline_text(tokens[index + 1]) in ESSENTIAL_TITLES:
            anchors[anchor] = ESSENTIAL_ANCHOR
    return {anchor: target or anchor for anchor, target in anchors.items()}


def _rewrite_links(tokens, ids, guide_urls):
    """Adresse finale de chaque lien, ou lien retiré (son texte reste)."""
    for token in tokens:
        if token.type != "inline" or not token.children:
            continue
        children = []
        dropping = False
        for child in token.children:
            if child.type == "link_open":
                href = _target(child.attrGet("href") or "", ids, guide_urls)
                if href is None:
                    dropping = True
                    continue
                child.attrs = {"href": href}
                if href.startswith(_EXTERNAL):
                    child.attrSet("rel", "noopener noreferrer")
            elif child.type == "link_close" and dropping:
                dropping = False
                continue
            children.append(child)
        token.children = children


def _target(href, ids, guide_urls):
    if href.startswith("#"):
        anchor = ids.get(unquote(href[1:]))
        return f"#{anchor}" if anchor else None
    guide = _GUIDE_LINK.match(unquote(href))
    if guide:
        name = next((key for key, (filename, _) in GUIDES.items() if filename == guide.group(1)), None)
        url = guide_urls.get(name)
        if url is None:
            return None
        return f"{url}#{guide.group(2)}" if guide.group(2) else url
    if href.startswith(_EXTERNAL):
        return href
    return None  # documents d'exploitation, chemins relatifs : non servis par l'application


def _table_wrapper(md):
    """Un tableau large défile dans son cadre (téléphone) ; le cadre se fait défiler au clavier et porte un nom."""
    default_open = md.renderer.rules.get("table_open")
    default_close = md.renderer.rules.get("table_close")

    def table_open(renderer, tokens, idx, options, env):
        env["tables"] = env.get("tables", 0) + 1
        heading = next(
            (_inline_text(tokens[i + 1]) for i in range(idx - 1, -1, -1) if tokens[i].type == "heading_open"), ""
        )
        label = f"Tableau {env['tables']}" + (f" : {heading}" if heading else "")
        opening = (
            default_open(tokens, idx, options, env) if default_open else renderer.renderToken(tokens, idx, options, env)
        )
        return (
            f'<div class="table-scroll guide-table" tabindex="0" role="region" '
            f'aria-label="{escape(label, quote=True)}">' + opening
        )

    def table_close(renderer, tokens, idx, options, env):
        closing = (
            default_close(tokens, idx, options, env)
            if default_close
            else renderer.renderToken(tokens, idx, options, env)
        )
        return closing + "</div>"

    md.add_render_rule("table_open", table_open)
    md.add_render_rule("table_close", table_close)


@lru_cache(maxsize=64)
def _render_cached(name, enabled, guide_urls_items, mtime):
    text = guide_path(name).read_text(encoding="utf-8")
    md = _parser()
    _table_wrapper(md)
    tokens = md.parse(filter_connections(text, enabled))
    ids = _page_anchors(tokens, _add_heading_ids(tokens))
    _rewrite_links(tokens, ids, dict(guide_urls_items))

    title = GUIDES[name][1]
    if tokens and tokens[0].type == "heading_open" and tokens[0].tag == "h1":
        title = _inline_text(tokens[1]) or title
        tokens = tokens[3:]  # le titre de niveau 1 devient le titre de la page

    # Fiche « L'essentiel » : du titre de niveau 2 qui la porte jusqu'au titre de niveau 2 suivant.
    essential = []
    essential_title = ""
    start = next(
        (
            index
            for index, token in enumerate(tokens)
            if token.type == "heading_open"
            and token.tag == "h2"
            and _inline_text(tokens[index + 1]) in ESSENTIAL_TITLES
        ),
        None,
    )
    if start is not None:
        end = next(
            (
                index
                for index in range(start + 3, len(tokens))
                if tokens[index].type == "heading_open" and tokens[index].tag == "h2"
            ),
            len(tokens),
        )
        essential_title = _inline_text(tokens[start + 1])
        essential = tokens[start + 3 : end]
        tokens = tokens[:start] + tokens[end:]

    # Présentation du guide (avant le premier titre de niveau 2) : en tête de page, avant la fiche « L'essentiel ».
    first_h2 = next(
        (index for index, token in enumerate(tokens) if token.type == "heading_open" and token.tag == "h2"), len(tokens)
    )
    intro, tokens = tokens[:first_h2], tokens[first_h2:]

    toc = tuple(
        (int(token.tag[1]), token.attrGet("id"), _inline_text(tokens[index + 1]))
        for index, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag in ("h2", "h3")
    )
    env = {}
    return RenderedGuide(
        title=title,
        # Seul HTML marqué sûr de l'aide : produit ici, HTML des guides échappé, liens filtrés (voir plus haut).
        intro_html=mark_safe(md.renderer.render(intro, md.options, env) if intro else ""),  # noqa: S308
        essential_title=essential_title,
        essential_html=mark_safe(md.renderer.render(essential, md.options, env) if essential else ""),  # noqa: S308
        toc=toc,
        body_html=mark_safe(md.renderer.render(tokens, md.options, env)),  # noqa: S308
    )


def render(name, guide_urls):
    """Le guide `name` en HTML sûr. `guide_urls` : {nom de guide: adresse} des guides que l'agent peut lire (les liens
    vers les autres guides deviennent du texte). Lève FileNotFoundError si le fichier manque, KeyError si le nom
    n'est pas dans la liste fermée."""
    path = guide_path(name)
    return _render_cached(name, enabled_connections(), tuple(sorted(guide_urls.items())), path.stat().st_mtime_ns)
