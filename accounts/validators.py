"""Validation des mots de passe (recommandation CNIL : longueur, variété de caractères, aucun mot courant).

- CharacterClassesValidator : au moins trois types de caractères.
- WeakPasswordValidator (constat d'audit AUT-02) : refuse ce qu'un attaquant essaie en premier, même quand la longueur
  et les types de caractères sont respectés :
  * les mots de passe d'une liste française (Richelieu, 20 000 mots de passe les plus courants des adresses « .fr ») et
    d'une liste de mots de passe divulgués (NCSC, 100 000 mots de passe les plus fréquents de Have I Been Pwned),
    livrées hors ligne avec l'application (accounts/data/, licences : THIRD-PARTY-NOTICES.md §7.5). Le mot de passe
    est comparé tel quel, puis débarrassé des chiffres et symboles ajoutés au début ou à la fin (« Marseille2026! »
    est refusé comme « marseille ») et des substitutions courantes (« P@ssw0rd ») ;
  * les mots du site : nom de l'application, de l'établissement, du service et du responsable du traitement
    (réglages du site), et les mots de RESCO_PASSWORD_FORBIDDEN_WORDS ;
  * les suites de clavier (azerty, qwerty, alphabet, chiffres) et les répétitions qui forment l'essentiel du mot
    de passe ;
  * tout mot de passe qui CONTIENT le prénom, le nom ou la partie locale de l'adresse e-mail du compte (contrôle par
    inclusion : « Durand-2026! » passait sous le seuil de ressemblance de Django).
Les messages ne citent jamais le mot ou la liste en cause au-delà de ce que l'agent a lui-même saisi.
"""

import functools
import gzip
import re
import unicodedata
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError


class CharacterClassesValidator:
    """Exige au moins trois types de caractères parmi minuscules, majuscules, chiffres, symboles."""

    def validate(self, password, user=None):
        classes = [
            re.search(r"[a-zà-ÿ]", password),
            re.search(r"[A-ZÀ-Þ]", password),
            re.search(r"\d", password),
            re.search(r"[^\w\s]|_", password),
        ]
        if sum(1 for c in classes if c) < 3:
            raise ValidationError(
                "Le mot de passe doit mélanger au moins trois types de caractères "
                "(minuscules, majuscules, chiffres, symboles).",
                code="password_too_simple",
            )

    def get_help_text(self):
        return "Au moins 12 caractères, avec au moins trois types parmi minuscules, majuscules, chiffres et symboles."


# Listes livrées avec l'application (un mot de passe par ligne, en minuscules sans accents, fichiers gzip). Tout
# fichier « *.txt.gz » de ce dossier est lu : retirer une liste ne demande aucun changement du code.
LISTS_DIR = Path(__file__).resolve().parent / "data"
# Mots de l'application elle-même, toujours interdits.
APPLICATION_WORDS = ("rendevo", "resco")
# Mots des réglages du site : seuls ceux d'au moins 5 lettres comptent (« de », « la »… ne sont pas des mots du site),
# sauf ces mots trop généraux.
SITE_WORD_MIN_LENGTH = 5
GENERIC_WORDS = frozenset({"ville", "commune", "service", "saint", "sainte"})
# Parties du nom ou de l'adresse e-mail : au moins 3 lettres (« Li », « Bo » donneraient trop de refus au hasard).
NAME_PART_MIN_LENGTH = 3
# Partie centrale (sans chiffres ni symboles au début et à la fin) comparée aux listes : au moins 4 caractères.
CORE_MIN_LENGTH = 4
# Mot de lettres comparé aux listes s'il fait au moins les trois quarts des lettres du mot de passe
# (« Password2024a! » : « password » fait 8 lettres sur 9) ; une phrase de plusieurs mots n'est pas concernée.
WORD_SHARE = 0.75
# Particules et mots courts des noms, jamais cherchés dans le mot de passe (« Marie des Champs » : « des »).
NAME_PARTICLES = frozenset({"des", "les", "del", "dos", "van", "von", "ben", "der", "den", "das", "ter"})
# Suites de clavier et répétitions : refus si, une fois retirées, il reste moins de ce nombre de caractères.
PATTERN_RUN_MIN = 3
PATTERN_REST_MIN = 6
KEYBOARD_ROWS = (
    "azertyuiop",
    "qsdfghjklm",
    "wxcvbn,;:!",
    "qwertyuiop",
    "asdfghjkl",
    "zxcvbnm,./",
    "abcdefghijklmnopqrstuvwxyz",
    "1234567890",
    "&é\"'(-è_çà",
    "azertyuiopqsdfghjklmwxcvbn",
    "qwertyuiopasdfghjklzxcvbnm",
    # Colonnes des claviers (« aqw », « 1qa », « azq »…).
    "1aqw",
    "2zsx",
    "3edc",
    "4rfv",
    "5tgb",
    "6yhn",
    "7uj,",
    "1qaz",
    "2wsx",
    "3edc",
    "4rfv",
    "5tgb",
    "6yhn",
    "7ujm",
)
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})

COMMON_MESSAGE = (
    "Ce mot de passe, ou le mot qu'il contient, fait partie des mots de passe les plus courants ou déjà divulgués. "
    "Choisissez-en un autre, par exemple une phrase de plusieurs mots sans rapport entre eux."
)
SITE_WORD_MESSAGE = (
    "Le mot de passe ne doit pas contenir le nom de l'application, de l'établissement ou de la collectivité."
)
PATTERN_MESSAGE = (
    "Le mot de passe ne doit pas être fait surtout d'une suite de touches du clavier (azerty, 123456…) ou de "
    "caractères répétés."
)
PERSONAL_MESSAGE = (
    "Le mot de passe ne doit contenir ni votre prénom, ni votre nom, ni le début de votre adresse e-mail."
)


def normalize(text):
    """Minuscules, sans accents ni espaces au bord : forme commune des listes et des mots comparés."""
    text = unicodedata.normalize("NFKD", (text or "").strip().lower())
    return "".join(c for c in text if not unicodedata.combining(c))


# Rangées normalisées comme les mots de passe (accents retirés), dans les deux sens.
_ROWS = tuple(sorted({variant for row in KEYBOARD_ROWS for variant in (normalize(row), normalize(row)[::-1])}))


@functools.cache
def common_passwords():
    """Ensemble des mots de passe des listes livrées (lu une fois par processus, à la première validation)."""
    words = set()
    for path in sorted(LISTS_DIR.glob("*.txt.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            words.update(line.strip() for line in stream if line.strip())
    return frozenset(words)


def _core(text):
    """Le mot de passe sans les chiffres, symboles et espaces ajoutés au début ou à la fin (« 2026Soleil!! »)."""
    return re.sub(r"^[\W\d_]+|[\W\d_]+$", "", text)


def _variants(password):
    """Formes comparées aux listes : telle quelle, sans ajouts au bord, et sans substitutions (« p@ssw0rd »)."""
    plain = normalize(password)
    deleet = plain.translate(LEET)
    found = {plain, deleet}
    for value in (plain, deleet):
        core = _core(value)
        if len(core) >= CORE_MIN_LENGTH:
            found.add(core)
    # « P@ssw0rd2026! » : substitutions retirées, puis ajouts du bord. Le « ! » final est un ajout, pas un « i ».
    core = _core(plain).translate(LEET)
    if len(core) >= CORE_MIN_LENGTH:
        found.add(core)
    return found


def _site_words():
    from core.models import SiteSettings

    words = set(APPLICATION_WORDS)
    try:
        site = SiteSettings.load()
        texts = [site.organization_name, site.service_name, site.controller_name]
    except Exception:  # noqa: BLE001 — base pas encore créée (installation) : les mots de l'application suffisent
        texts = []
    texts.extend(getattr(settings, "RESCO_PASSWORD_FORBIDDEN_WORDS", ()))
    for text in texts:
        for word in re.split(r"[^a-z0-9]+", normalize(text)):
            if len(word) >= SITE_WORD_MIN_LENGTH and word not in GENERIC_WORDS:
                words.add(word)
    return words


def _name_parts(user):
    """Prénom, nom et partie locale de l'adresse e-mail (entière et par morceaux), en minuscules sans accents."""
    if user is None:
        return set()
    parts = set()
    full_name = normalize(getattr(user, "full_name", ""))
    parts.update(re.split(r"[^a-z0-9]+", full_name))
    local = normalize(getattr(user, "email", "")).split("@")[0]
    parts.add(local)
    parts.update(re.split(r"[^a-z0-9]+", local))
    return {part for part in parts if len(part) >= NAME_PART_MIN_LENGTH and part not in NAME_PARTICLES}


def _contains_name(part, plain, squeezed, deleet_squeezed):
    """Le nom (ou un morceau de l'adresse) est-il dans le mot de passe ? Un morceau de 3 lettres (« Luc », « Roy ») ne
    compte que s'il y forme un mot entier : sinon « Lucarne » ou « Royaume » seraient refusés."""
    if len(part) > NAME_PART_MIN_LENGTH:
        return part in plain or part in squeezed or part in deleet_squeezed
    words = set(re.findall(r"[a-z]+", plain)) | set(re.findall(r"[a-z]+", plain.translate(LEET)))
    return part in words


def _common_words(password):
    """Mots de lettres (4 ou plus) du mot de passe qui en font l'essentiel : « Password2024a! » → « password »,
    « Doudou-Doudou1 » → « doudou » (même mot répété)."""
    found = set()
    for text in (normalize(password), normalize(password).translate(LEET)):
        letters = sum(1 for c in text if "a" <= c <= "z")
        words = re.findall(r"[a-z]{%d,}" % CORE_MIN_LENGTH, text)
        if not letters or not words:
            continue
        for word in words:
            if len(word) / letters >= WORD_SHARE:
                found.add(word)
        if len(words) >= 2 and len(set(words)) == 1:
            found.add(words[0])
    return found


def _repeated(text):
    """Vrai si le texte n'est qu'un même motif répété au moins deux fois (« Azerty1!Azerty1! », « Aa1!Aa1!Aa1! »)."""
    for size in range(1, len(text) // 2 + 1):
        if (text[:size] * (len(text) // size + 1))[: len(text)] == text:
            return True
    return False


def _pattern_rest(password):
    """Ce qui reste du mot de passe une fois retirées les suites de clavier ou de lettres et les répétitions d'un même
    caractère, d'au moins PATTERN_RUN_MIN caractères, dans les deux sens."""
    text = normalize(password)
    marked = [False] * len(text)
    i = 0
    while i < len(text):
        # Même caractère répété.
        j = i
        while j + 1 < len(text) and text[j + 1] == text[i]:
            j += 1
        best = j - i + 1
        # Suite de touches ou de lettres consécutives.
        for row in _ROWS:
            start = row.find(text[i])
            while start != -1:
                length = 1
                while i + length < len(text) and start + length < len(row) and text[i + length] == row[start + length]:
                    length += 1
                best = max(best, length)
                start = row.find(text[i], start + 1)
        if best >= PATTERN_RUN_MIN:
            marked[i : i + best] = [True] * best
            i += best
        else:
            i += 1
    return "".join(c for c, m in zip(text, marked, strict=True) if not m)


class WeakPasswordValidator:
    """Mots de passe courants ou divulgués, mots du site, suites de clavier, nom ou adresse de l'agent (AUT-02)."""

    def validate(self, password, user=None):
        plain = normalize(password)
        squeezed = re.sub(r"[^a-z0-9]+", "", plain)
        deleet_squeezed = re.sub(r"[^a-z0-9]+", "", plain.translate(LEET))
        for part in _name_parts(user):
            if _contains_name(part, plain, squeezed, deleet_squeezed):
                raise ValidationError(PERSONAL_MESSAGE, code="password_contains_name")
        for word in _site_words():
            if word in squeezed or word in deleet_squeezed:
                raise ValidationError(SITE_WORD_MESSAGE, code="password_site_word")
        if _repeated(plain) or len(_pattern_rest(password)) < PATTERN_REST_MIN:
            raise ValidationError(PATTERN_MESSAGE, code="password_keyboard_pattern")
        if (_variants(password) | _common_words(password)) & common_passwords():
            raise ValidationError(COMMON_MESSAGE, code="password_too_common")

    def get_help_text(self):
        return (
            "Ni mot de passe courant, ni suite de touches du clavier, ni votre nom ou votre adresse e-mail, ni le nom "
            "de l'application ou de l'établissement."
        )
