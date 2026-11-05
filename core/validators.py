"""Règles de saisie communes au formulaire des familles (public/forms.py) et à celui des agents (staff/forms.py).

Une seule copie de chaque règle : deux copies avaient divergé (audit qualite-code-performance#6, téléphone accepté
côté familles puis refusé à l'agent qui modifiait un autre champ du rendez-vous). Un agent ne doit jamais être
bloqué par une valeur qu'une famille a pu enregistrer : les règles des agents sont donc les mêmes que celles des
familles, ou plus souples, jamais plus strictes.

Noms de l'élève (audit securite-applicative#4) : le nom et le prénom sont recopiés dans les e-mails envoyés à
l'adresse saisie (qui peut être celle de n'importe qui) et au professeur. Un texte comme « votre dossier est bloqué,
réglez sur https://… » ferait envoyer un message d'hameçonnage authentique par le conservatoire. Le formulaire des
familles n'accepte donc dans un nom que des lettres (de toutes les langues, accents compris) et les signes d'un nom
(espace, apostrophe, tiret, point d'abréviation…, barre oblique entre deux lettres), jamais de chiffre, d'adresse web
ni d'adresse e-mail.
L'instrument et la classe, quand ils sont saisis librement, refusent les adresses web, e-mail et les numéros de
téléphone (une classe peut contenir des chiffres : « 2C1 »).
"""

import re
import unicodedata

from django import forms
from django.core.exceptions import ValidationError

# Catégories Unicode refusées dans un texte d'une ligne : caractères de contrôle (retour à la ligne, tabulation…),
# de mise en forme invisibles (espace de largeur nulle…), séparateurs de ligne et caractères non attribués.
FORBIDDEN_CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}

# Antiliant et liant sans chasse (U+200C, U+200D) : invisibles (catégorie « Cf »), mais indispensables à l'écriture
# de nombreux prénoms persans ou indiens (le prénom persan « Mehrangiz » s'écrit avec un antiliant entre « مهر » et
# « انگیز »). Acceptés seulement entre deux lettres (ou signes diacritiques) ; ailleurs, ils sont refusés comme les
# autres caractères invisibles. Les contrôles de liens et de numéros les ignorent : « site.f », U+200C, « r » est vu
# comme « site.fr ».
JOINERS = "\u200c\u200d"


def _is_letter(char):
    return unicodedata.category(char)[0] in "LM"


def _joiner_allowed(text, index):
    """Vrai si text[index] est un antiliant ou un liant placé entre deux lettres."""
    return (
        text[index] in JOINERS
        and 0 < index < len(text) - 1
        and _is_letter(text[index - 1])
        and _is_letter(text[index + 1])
    )


def _without_joiners(text):
    return text.translate({ord(char): None for char in JOINERS})


# Un tableur interprète une cellule qui commence par l'un de ces signes comme une formule. Aucun nom, instrument ou
# classe légitime n'y ressemble : on les refuse pour protéger les agents qui exporteront les données (EF-22).
FORMULA_STARTS = "=+-@"

PHONE_ALLOWED = re.compile(r"[0-9+()./ -]+")
PHONE_MIN_DIGITS = 6
PHONE_MAX_DIGITS = 15
PHONE_ERROR = "Saisissez un numéro de téléphone valide (chiffres, espaces et les signes + . - ( ) uniquement)."

EMAIL_ERROR = "Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr."

# Signes admis dans un nom, en plus des lettres et des accents : espace, apostrophes (droite, typographique, accent
# utilisé comme apostrophe), tirets, point d'abréviation, virgule, parenthèses et point médian (catalan « l·l »),
# point de séparation japonais (« ジョン・スミス », aussi en demi-chasse) et geresh et gershayim hébreux (« ג׳ורג׳ »).
NAME_SIGNS = set(" '’‘ʼ`´-‐‑‒–—.,()·・･׳״")
NAME_ERROR = (
    "Saisissez seulement le nom de l'élève : des lettres, et si besoin des espaces, apostrophes, "
    "tirets ou points."
)
# Barre oblique : seulement entre deux lettres, avec ou sans espace autour (« Dupont/Martin », « Dupont / Martin ») :
# nom double que la version 0.3.4 acceptait, saisi de bonne foi. Elle ne fabrique ni lien ni adresse : un nom de site
# reste refusé (« site.fr/regler », règle du point ci-dessous) et « : » n'est pas un signe de nom (« https:// »). En
# tête, en fin, doublée (« // ») ou à côté d'un chiffre ou d'un autre signe, elle reste refusée.
NAME_SLASH = "/"


def _slash_allowed(text, index):
    """Vrai si text[index] est une barre oblique entre deux lettres (espaces permises de part et d'autre)."""
    if text[index] != NAME_SLASH:
        return False
    before = text[:index].rstrip(" ")
    after = text[index + 1 :].lstrip(" ")
    return bool(before) and bool(after) and _is_letter(before[-1]) and _is_letter(after[0])


# Un point collé à deux lettres ou plus ressemble à un nom de site (« exemple.fr », « www.site ») : les messageries
# en font un lien. « J.-P. », « J.P. » ou « Ste Marie » restent possibles.
NAME_DOMAIN_LIKE = re.compile(r"\.[^\W\d_]{2,}")
NAME_DOMAIN_ERROR = "Mettez une espace après chaque point, par exemple « J. Pierre »."

# Instrument et classe saisis librement : ni adresse web, ni adresse e-mail, ni numéro de téléphone.
# Terminaisons de nom de site que les messageries transforment en lien : un point suivi de l'une d'elles, puis ni
# lettre ni chiffre (« site.fr », « exemple.com/page », « bit.ly »). Une abréviation collée au mot suivant
# (« Fl.traversière », « Prof.Durand », « CM1.CM2 ») n'en est pas une (relecture du correctif securite-applicative#4).
WEB_ENDINGS = (
    "com", "net", "org", "info", "biz", "fr", "eu", "be", "ch", "lu", "mc", "ca", "de", "uk", "es", "it", "nl", "pt",
    "io", "co", "me", "ly", "gl", "gg", "to", "tv", "cc", "ws", "us", "ru", "cn", "tk", "app", "dev", "xyz", "top",
    "site", "online", "shop", "store", "link", "click", "live", "zip", "mov", "page", "club", "icu", "buzz", "cloud",
    "tech", "pro", "vip", "win", "mobi", "email", "bzh", "paris", "alsace", "corsica",
)
# Année scolaire (« 2025-2026 », « 2024/2025 », « 2025-26 », ou deux années qui se suivent séparées par une espace :
# « 2025 2026 », « 2025 26 ») : ses chiffres ne comptent pas pour un téléphone (voir _without_school_years).
SCHOOL_YEAR = re.compile(r"\b((?:19|20)\d\d)(\s*[-/–]\s*|\s+)((?:19|20)\d\d|\d\d)\b")
CONTACT_LIKE = (
    re.compile(r"://|\bwww\s*\.", re.IGNORECASE),
    re.compile(r"@"),
    re.compile(r"\.(?:" + "|".join(WEB_ENDINGS) + r")(?![^\W_])", re.IGNORECASE),  # « site.fr », « bit.ly/… »
    re.compile(r"\.[a-z0-9-]{2,}/", re.IGNORECASE),  # nom de site suivi d'une page : « exemple.page/regler »
    re.compile(r"\d(?:[\s./()-]*\d){8,}"),  # neuf chiffres ou plus (années scolaires mises à part) : un téléphone
)
CONTACT_ERROR = "Ce champ ne peut pas contenir d'adresse de site, d'adresse e-mail ni de numéro de téléphone."


def one_line(value, *, allow_formula_start=False):
    """Texte d'une ligne : refuse les caractères de contrôle, ramène les espaces multiples à une seule."""
    if not value:
        return value
    if any(
        unicodedata.category(char) in FORBIDDEN_CATEGORIES and not _joiner_allowed(value, index)
        for index, char in enumerate(value)
    ):
        raise ValidationError("Ce champ contient un caractère non autorisé.", code="forbidden_character")
    # Les espaces multiples (et les espaces insécables) deviennent une seule espace.
    text = " ".join(value.split())
    if not allow_formula_start and text and text[0] in FORMULA_STARTS:
        raise ValidationError("Ce champ ne peut pas commencer par = + - ou @.", code="formula_start")
    return text


class OneLineField(forms.CharField):
    """Champ texte d'une ligne : sans caractères de contrôle, espaces superflus retirés."""

    def __init__(self, *args, allow_formula_start=False, **kwargs):
        self.allow_formula_start = allow_formula_start
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        text = super().to_python(value)  # retire déjà les espaces en début et en fin
        return one_line(text, allow_formula_start=self.allow_formula_start)


def check_person_name(text):
    """Nom ou prénom de l'élève saisi par une famille : lettres de toutes les langues et signes d'un nom seulement."""
    if not text:
        return text
    for index, char in enumerate(text):
        if char in NAME_SIGNS or _is_letter(char) or _joiner_allowed(text, index) or _slash_allowed(text, index):
            continue
        raise ValidationError(NAME_ERROR, code="name_characters")
    if NAME_DOMAIN_LIKE.search(_without_joiners(text)):
        raise ValidationError(NAME_DOMAIN_ERROR, code="name_domain")
    return text


def _without_school_years(text):
    """Retire les années scolaires du texte avant de chercher un numéro de téléphone.

    Avec un tiret ou une barre, comme avant, toute paire d'années ; séparées par une simple espace, seulement deux
    années qui se suivent (« 2025 2026 », « 2025 26 ») : « 06 1980 2010 » reste un numéro."""

    def replace(match):
        first, separator, second = match.groups()
        if separator.strip():
            return " "
        following = (int(first) + 1) % (10000 if len(second) == 4 else 100)
        return " " if int(second) == following else match.group(0)

    return SCHOOL_YEAR.sub(replace, text)


def check_no_contact_details(text):
    """Texte libre recopié dans les e-mails (instrument, classe) : ni lien, ni adresse e-mail, ni téléphone."""
    if not text:
        return text
    checked = _without_school_years(_without_joiners(text))
    if any(pattern.search(checked) for pattern in CONTACT_LIKE):
        raise ValidationError(CONTACT_ERROR, code="contact_details")
    return text


def clean_phone(value):
    """Numéro de téléphone facultatif, mêmes règles pour les familles et pour les agents.

    Un tiret en tête (faute de frappe : « -06 12 34 56 78 ») est retiré au lieu d'être refusé : un tableur lirait
    la cellule comme une formule, et l'ancienne règle des agents refusait ce numéro alors que le formulaire des
    familles l'avait accepté (un agent ne pouvait plus enregistrer une autre modification du rendez-vous).
    """
    phone = " ".join((value or "").split())
    phone = phone.lstrip("- ")
    if not phone:
        return ""
    digits = sum(1 for char in phone if char in "0123456789")
    if not PHONE_ALLOWED.fullmatch(phone) or not PHONE_MIN_DIGITS <= digits <= PHONE_MAX_DIGITS:
        raise ValidationError(PHONE_ERROR, code="invalid")
    return phone


def clean_email_address(email, message=EMAIL_ERROR):
    """Adresse déjà reconnue par forms.EmailField : il faut en plus un point dans le domaine, et aucun signe de formule.

    « nom@localhost » est valide pour Django mais ne peut pas recevoir de courrier sur Internet.
    """
    domain = email.rpartition("@")[2]
    if "." not in domain or email[0] in FORMULA_STARTS:
        raise ValidationError(message, code="invalid")
    return email


# ---------------------------------------------------------------------------
# Fautes de frappe courantes dans le domaine d'une adresse (audit ux-familles#2)
# ---------------------------------------------------------------------------

# Domaines courants des familles : jamais signalés.
COMMON_DOMAINS = {
    "gmail.com", "googlemail.com", "hotmail.fr", "hotmail.com", "live.fr", "live.com", "msn.com", "outlook.fr",
    "outlook.com", "yahoo.fr", "yahoo.com", "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr", "neuf.fr",
    "laposte.net", "icloud.com", "me.com", "aol.com", "aol.fr", "gmx.fr", "gmx.com", "protonmail.com", "proton.me",
    "bbox.fr", "numericable.fr", "club-internet.fr", "cegetel.net", "voila.fr", "ymail.com",
}
# Domaines comparés lettre à lettre (assez longs pour qu'une seule faute ne tombe pas sur un autre vrai domaine).
TYPO_REFERENCES = sorted(domain for domain in COMMON_DOMAINS if len(domain.split(".")[0]) >= 5)
# Fautes connues qui ne sont pas à une lettre près.
KNOWN_TYPOS = {
    "gmail.fr": "gmail.com",
    "gmail.co": "gmail.com",
    "gmail.cm": "gmail.com",
    "gmail.om": "gmail.com",
    "gamil.fr": "gmail.com",
    "gmial.fr": "gmail.com",
    "icloud.fr": "icloud.com",
}
# Terminaisons qui n'existent pas, et la terminaison sans doute voulue.
TLD_TYPOS = {
    "con": "com", "cpm": "com", "vom": "com", "xom": "com", "comm": "com", "cmo": "com", "ocm": "com", "coom": "com",
    "fe": "fr", "ft": "fr", "frr": "fr", "dr": "fr", "rf": "fr", "ffr": "fr", "fre": "fr",
    "nte": "net", "ner": "net", "met": "net",
}


def _one_edit_apart(first, second):
    """Vrai si les deux textes diffèrent d'une seule faute : lettre en trop, en moins, remplacée ou inversée."""
    if first == second or abs(len(first) - len(second)) > 1:
        return False
    if len(first) == len(second):
        diffs = [index for index, (a, b) in enumerate(zip(first, second, strict=True)) if a != b]
        if len(diffs) == 1:
            return True
        return (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and first[diffs[0]] == second[diffs[1]]
            and first[diffs[1]] == second[diffs[0]]
        )
    shorter, longer = sorted((first, second), key=len)
    for index in range(len(longer)):
        if longer[:index] + longer[index + 1 :] == shorter:
            return True
    return False


def suggest_email(email):
    """Adresse sans doute voulue quand le domaine ressemble à une faute de frappe (« gmial.com »), sinon None.

    Ce n'est qu'un avertissement : la famille peut garder son adresse (case « Mon adresse est correcte »).
    """
    local, at, domain = (email or "").rpartition("@")
    domain = domain.lower()
    if not at or not local or domain in COMMON_DOMAINS:
        return None
    name, dot, tld = domain.rpartition(".")
    candidate = domain
    if dot and tld in TLD_TYPOS:
        candidate = f"{name}.{TLD_TYPOS[tld]}"
    candidate = KNOWN_TYPOS.get(candidate, candidate)
    if candidate not in COMMON_DOMAINS:
        close = [reference for reference in TYPO_REFERENCES if _one_edit_apart(candidate, reference)]
        if len(close) == 1:
            candidate = close[0]
        elif candidate == domain:
            return None
    if candidate == domain:
        return None
    return f"{local}@{candidate}"
