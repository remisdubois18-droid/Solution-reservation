"""Liste de blocage des adresses e-mail (EF-24).

Une adresse ou un domaine bloqué ne peut plus servir à une NOUVELLE réservation en ligne, ni au
déplacement d'un rendez-vous par le lien personnel. Les rendez-vous déjà pris ne sont pas touchés
(l'annulation en masse s'en charge) ; un agent peut toujours saisir un rendez-vous pour la famille.

La famille ne voit qu'un message neutre (« Réservation impossible en ligne… ») : rien n'indique
que son adresse est bloquée. Le refus est inscrit au journal de sécurité par la vue appelante.
"""

import re
import unicodedata

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q

from core.models import BlockedEmail

Kind = BlockedEmail.Kind

# Un domaine : au moins deux étiquettes (« exemple.fr », pas « fr »), lettres, chiffres, tirets.
DOMAIN_PATTERN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")

# Messageries grand public : bloquer l'un de ces domaines empêcherait de très nombreuses familles de
# réserver. L'administration demande alors une confirmation explicite.
PUBLIC_PROVIDERS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "hotmail.com",
        "hotmail.fr",
        "outlook.com",
        "outlook.fr",
        "live.com",
        "live.fr",
        "msn.com",
        "yahoo.com",
        "yahoo.fr",
        "icloud.com",
        "me.com",
        "orange.fr",
        "wanadoo.fr",
        "free.fr",
        "sfr.fr",
        "neuf.fr",
        "laposte.net",
        "bbox.fr",
        "gmx.fr",
        "gmx.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "pm.me",
        "aliceadsl.fr",
        "numericable.fr",
        "club-internet.fr",
        "voila.fr",
        "ymail.com",
        "mac.com",
        "outlook.be",
        "hotmail.be",
        "skynet.be",
        "bluewin.ch",
        "web.de",
        "mail.com",
    }
)


def _ascii_domain(domain):
    """Domaine en ASCII (« café.fr » → « xn--caf-dma.fr ») : c'est la forme sous laquelle l'e-mail part."""
    domain = domain.strip().rstrip(".")
    try:
        return domain.encode("idna").decode("ascii")
    except UnicodeError:  # étiquette vide ou trop longue : on garde le texte tel quel
        return domain


def normalize_email(value):
    """Forme ENREGISTRÉE d'une adresse : Unicode normalisé (NFKC), minuscules, domaine en ASCII.

    Sans cela, « x@ｅｘｅｍｐｌｅ.fr » (lettres pleine chasse) ou « x@EXEMPLE.fr. » échapperaient à la liste de
    blocage, à la recherche par domaine et au quota par adresse, alors que l'e-mail part bien vers exemple.fr.
    """
    text = unicodedata.normalize("NFKC", value or "").strip().lower()
    local, at, domain = text.rpartition("@")
    if not at:
        return text
    return f"{local}@{_ascii_domain(domain)}"


def split(email):
    """« Jean+1@Exemple.FR » → (« jean+1 », « exemple.fr »). Partie vide si l'adresse est mal formée."""
    local, _, domain = normalize_email(email).rpartition("@")
    return local, domain


def canonical_address(email):
    """Forme COMPARÉE d'une adresse : normalisée, sans guillemets ni partie « +… » (jean+1@x.fr → jean@x.fr).

    « "jean"@x.fr » est délivré à jean@x.fr : les guillemets sont donc retirés avant la comparaison.
    """
    local, domain = split(email)
    local = local.replace('"', "").replace("\\", "")
    if not local or not domain:
        return ""
    return f"{local.split('+', 1)[0]}@{domain}"


def domain_of(email):
    return split(email)[1]


def normalize_domain(value):
    """« @Exemple.FR. » → « exemple.fr », en ASCII (sans vérification : voir clean_value)."""
    return _ascii_domain(unicodedata.normalize("NFKC", value or "").strip().lower().lstrip("@"))


def domain_suffixes(domain):
    """« mail.exemple.fr » → [« mail.exemple.fr », « exemple.fr »] (jamais le seul suffixe « fr »)."""
    labels = domain.split(".")
    return [".".join(labels[index:]) for index in range(len(labels) - 1)]


def is_public_provider(domain):
    return normalize_domain(domain) in PUBLIC_PROVIDERS


def clean_value(kind, value):
    """Valeur à enregistrer pour une entrée, ou ValidationError avec un message pour l'administrateur."""
    if kind == Kind.ADDRESS:
        text = (value or "").strip().lower()
        try:
            validate_email(text)
        except ValidationError as exc:
            raise ValidationError("Saisissez une adresse e-mail valide, par exemple nom@exemple.fr.") from exc
        return canonical_address(text)
    if kind == Kind.DOMAIN:
        domain = normalize_domain(value)
        if not DOMAIN_PATTERN.match(domain):
            raise ValidationError("Saisissez un nom de domaine valide, par exemple exemple.fr (sans «\u00a0@\u00a0»).")
        return domain
    raise ValidationError("Type d'entrée inconnu.")


def find_rule(email):
    """Entrée de la liste qui bloque cette adresse, ou None."""
    address = canonical_address(email)
    if not address:
        return None
    suffixes = domain_suffixes(domain_of(address))
    condition = Q(kind=Kind.ADDRESS, value=address)
    if suffixes:
        condition |= Q(kind=Kind.DOMAIN, value__in=suffixes)
    return BlockedEmail.objects.filter(condition).order_by("kind", "pk").first()


def mask_address(email):
    """Adresse partiellement masquée pour un agent sans accès aux coordonnées : « je…@exemple.fr »."""
    local, domain = split(email)
    if not domain:
        return "…"
    return f"{local[:2]}…@{domain}"
