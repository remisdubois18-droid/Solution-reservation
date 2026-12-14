"""Textes du site modifiables par un administrateur autorisé (Réglages → Textes du site).

Pourquoi : un administrateur sans connaissance technique doit pouvoir changer un titre, une phrase d'une page des
familles, l'objet ou la phrase principale d'un e-mail, ou les motifs d'annulation, sans toucher au code ni au serveur.

Comment :
- TEXTS ci-dessous liste chaque texte modifiable : sa clé, sa place (PLACES : la page ou l'e-mail où il paraît), son
  libellé dans la page d'administration et son texte d'origine, recopié du gabarit (le site affiche exactement la même
  chose tant que personne n'a rien modifié) ;
- un texte modifié est enregistré en base (core.models.SiteText) ; « Remettre le texte d'origine » supprime la ligne ;
- les gabarits l'affichent avec la balise {% texte "accueil.titre" %} (core/templatetags/resco.py), qui lit le texte
  modifié, sinon le texte d'origine ; les motifs d'annulation se lisent avec cancel_reasons().

Variables : un texte peut contenir {date} ou {heure} (seulement celles de son champ `variables`), remplacées au moment
d'afficher la page ou de préparer l'e-mail.

Droit de modifier : administrateur ET case « Modifier les textes du site » cochée dans la fiche de son compte
(Administration → Comptes ; core.permissions.can_edit_texts).

Ajouter un texte modifiable : une entrée dans TEXTS (texte d'origine = celui du gabarit, mot pour mot), puis la balise
{% texte "clé" %} à sa place dans le gabarit. Les tests (core/tests/test_textes_du_site.py) vérifient que chaque clé
est utilisée dans un gabarit, que chaque gabarit n'utilise que des clés connues, et que les textes d'origine
respectent le vocabulaire retenu.
"""

import contextlib
import contextvars
import re
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.utils.text import slugify

LINE = "ligne"  # une ligne : titre, objet d'e-mail
TEXT = "texte"  # une phrase ou plusieurs paragraphes (les retours à la ligne sont gardés)
LIST = "liste"  # une valeur par ligne (motifs d'annulation)

MAX_LENGTH = {LINE: 150, TEXT: 1000, LIST: 600}
LIST_MAX_ITEMS = 10
LIST_ITEM_MAX_LENGTH = 80

NBSP = "\u00a0"

# Variables qu'un texte peut contenir, avec leur explication dans la page d'administration.
DATE = ("date", "le jour du rendez-vous, par exemple «\u00a0jeudi 15 octobre 2026\u00a0»")
HEURE = ("heure", "l'heure de début, par exemple «\u00a014:30\u00a0»")

# Places, dans l'ordre de la page « Textes du site ». `url` : nom de l'adresse de la page, pour le lien « Voir la page »
# (aucun pour une page qui dépend d'un rendez-vous, ni pour un e-mail).
PLACES = {
    "accueil": {"title": "Page d'accueil (choix du professeur)", "url": "public:home"},
    "aide": {"title": "Encadré «\u00a0Bon à savoir\u00a0» (accueil et choix du créneau)", "url": "public:home"},
    "creneaux": {"title": "Choix du créneau", "url": None},
    "formulaire": {"title": "Formulaire de réservation", "url": None},
    "enregistree": {"title": "Réservation enregistrée", "url": None},
    "lien": {"title": "Page du lien personnel de la famille", "url": None},
    "annulation": {"title": "Annulation par la famille", "url": None},
    "emails": {"title": "Tous les e-mails", "url": None},
    "email_confirmation": {"title": "E-mail «\u00a0Rendez-vous confirmé\u00a0»", "url": None},
    "email_a_confirmer": {"title": "E-mail «\u00a0À confirmer\u00a0»", "url": None},
    "email_rappel": {"title": "E-mail de rappel", "url": None},
    "email_deplace": {"title": "E-mail «\u00a0Rendez-vous déplacé\u00a0»", "url": None},
    "email_annule": {"title": "E-mail «\u00a0Rendez-vous annulé\u00a0»", "url": None},
}


@dataclass(frozen=True)
class Text:
    key: str
    place: str
    label: str
    default: str
    kind: str = LINE
    variables: tuple = ()
    hint: str = ""
    optional: bool = False

    @property
    def place_title(self):
        return PLACES[self.place]["title"]

    @property
    def variable_names(self):
        return [name for name, _explanation in self.variables]


TEXTS_LIST = (
    # Page d'accueil
    Text(
        "accueil.annonce",
        "accueil",
        "Message d'information",
        "",
        kind=TEXT,
        optional=True,
        hint=(
            "Affiché en haut de l'accueil et du choix du créneau, dans un encadré. Par exemple\u00a0: «\u00a0Pas de "
            "rendez-vous pendant les vacances de Noël.\u00a0» Laissez vide pour ne rien afficher."
        ),
    ),
    Text("accueil.titre", "accueil", "Titre de la page", "Réserver un créneau"),
    Text(
        "accueil.intro",
        "accueil",
        "Phrase sous le titre",
        "Un rendez-vous ponctuel avec un professeur, sans compte à créer.",
        kind=TEXT,
    ),
    Text(
        "accueil.question",
        "accueil",
        "Question au-dessus des professeurs",
        f"Avec quel professeur souhaitez-vous réserver{NBSP}?",
    ),
    Text(
        "accueil.aucun_professeur",
        "accueil",
        "Titre quand aucun professeur n'est proposé",
        "Aucun professeur disponible",
    ),
    # Encadré « Bon à savoir »
    Text("aide.titre", "aide", "Titre de l'encadré", "Bon à savoir"),
    Text(
        "aide.lien_personnel",
        "aide",
        "Phrase sur le lien personnel",
        "Un lien personnel, reçu par e-mail, pour consulter ou modifier votre rendez-vous.",
        kind=TEXT,
    ),
    # Choix du créneau
    Text("creneaux.titre", "creneaux", "Titre de la page", "Choisir un créneau"),
    Text(
        "creneaux.intro",
        "creneaux",
        "Phrase sous le titre",
        f"Sélectionnez un jour, puis un horaire. Choisir un créneau ne réserve rien{NBSP}: vous confirmerez à l'étape "
        "suivante.",
        kind=TEXT,
    ),
    # Formulaire de réservation
    Text("formulaire.titre", "formulaire", "Titre de la page", "Réserver ce créneau"),
    Text("formulaire.titre_eleve", "formulaire", "Titre au-dessus des champs", "Les informations de l'élève"),
    # Réservation enregistrée
    Text("enregistree.titre", "enregistree", "Titre de la page", "Votre réservation est enregistrée"),
    Text(
        "enregistree.rien_recu",
        "enregistree",
        "Conseil si l'e-mail n'arrive pas",
        f"Rien reçu d'ici quelques minutes{NBSP}? Regardez dans vos courriers indésirables et vérifiez l'adresse "
        "ci-dessus.",
        kind=TEXT,
    ),
    # Lien personnel
    Text("lien.titre", "lien", "Titre de la page", "Mon rendez-vous"),
    Text("lien.intro", "lien", "Phrase sous le titre", "Retrouvez les informations de votre rendez-vous.", kind=TEXT),
    # Annulation par la famille
    Text(
        "annulation.motifs",
        "annulation",
        "Motifs d'annulation proposés",
        "Maladie\nEmpêchement\nErreur de date ou d'horaire\nRendez-vous plus nécessaire",
        kind=LIST,
        hint=(
            "Un motif par ligne, dans l'ordre où la famille les voit. «\u00a0Autre\u00a0» est toujours proposé en "
            "dernier\u00a0: la famille écrit alors quelques mots. Le motif choisi est noté dans l'historique du "
            "rendez-vous et dans l'e-mail au professeur."
        ),
    ),
    Text(
        "annulation.intro",
        "annulation",
        "Phrase sous le titre",
        "Vérifiez les informations ci-dessous, choisissez le motif, puis confirmez l'annulation.",
        kind=TEXT,
    ),
    Text(
        "annulation.fin",
        "annulation",
        "Phrase après l'annulation",
        "Vous pouvez à tout moment réserver un nouveau rendez-vous. Vous pouvez aussi fermer cette page.",
        kind=TEXT,
    ),
    # Tous les e-mails
    Text(
        "emails.salutation",
        "emails",
        "Première ligne des e-mails aux familles",
        "Bonjour,",
        hint="Par exemple «\u00a0Bonjour,\u00a0» ou «\u00a0Madame, Monsieur,\u00a0».",
    ),
    Text(
        "emails.ne_pas_repondre",
        "emails",
        "Phrase du bas de chaque e-mail",
        "Ce message est envoyé automatiquement, merci de ne pas y répondre.",
        kind=TEXT,
    ),
    # E-mail « Rendez-vous confirmé »
    Text(
        "emails.confirmation.objet",
        "email_confirmation",
        "Objet",
        "Rendez-vous confirmé le {date} à {heure}",
        variables=(DATE, HEURE),
    ),
    Text(
        "emails.confirmation.phrase",
        "email_confirmation",
        "Phrase principale",
        "Votre rendez-vous est confirmé.",
        kind=TEXT,
    ),
    # E-mail « À confirmer »
    Text(
        "emails.a_confirmer.objet",
        "email_a_confirmer",
        "Objet",
        "À confirmer : votre réservation du {date} à {heure}",
        variables=(DATE, HEURE),
    ),
    Text(
        "emails.a_confirmer.phrase",
        "email_a_confirmer",
        "Phrase principale",
        "Une réservation vient d'être faite avec cette adresse e-mail. Elle n'est pas encore confirmée.",
        kind=TEXT,
    ),
    # E-mail de rappel
    Text(
        "emails.rappel.objet",
        "email_rappel",
        "Objet",
        "Rappel : rendez-vous le {date} à {heure}",
        variables=(DATE, HEURE),
    ),
    Text(
        "emails.rappel.phrase", "email_rappel", "Phrase principale", "Nous vous rappelons votre rendez-vous.", kind=TEXT
    ),
    # E-mail « Rendez-vous déplacé »
    Text(
        "emails.deplace.objet",
        "email_deplace",
        "Objet",
        "Rendez-vous déplacé au {date} à {heure}",
        variables=(DATE, HEURE),
    ),
    Text("emails.deplace.phrase", "email_deplace", "Phrase principale", "Votre rendez-vous a été déplacé.", kind=TEXT),
    # E-mail « Rendez-vous annulé »
    Text(
        "emails.annule.objet",
        "email_annule",
        "Objet",
        "Rendez-vous annulé : {date} à {heure}",
        variables=(DATE, HEURE),
    ),
    Text("emails.annule.phrase", "email_annule", "Phrase principale", "Le rendez-vous suivant est annulé.", kind=TEXT),
)

TEXTS = {text.key: text for text in TEXTS_LIST}

OTHER_REASON_VALUE = "autre"
OTHER_REASON_LABEL = "Autre"

_VARIABLE = re.compile(r"\{([^{}\n]*)\}")
# Caractères de contrôle retirés (tabulation et retour à la ligne gardés à part) : rien d'invisible dans un texte.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def by_place():
    """[(clé de place, titre, [textes])] dans l'ordre de PLACES."""
    return [
        (place, info["title"], [text for text in TEXTS_LIST if text.place == place]) for place, info in PLACES.items()
    ]


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------


class Texts:
    """Textes en vigueur, lus en base une seule fois (à la première demande) pour toute une page ou tout un e-mail."""

    def __init__(self):
        self._custom = None

    def custom(self):
        if self._custom is None:
            from core.models import SiteText  # import ici : core.models n'importe pas ce module

            self._custom = {key: text for key, text in SiteText.objects.values_list("key", "text") if key in TEXTS}
        return self._custom

    def raw(self, key):
        """Texte en vigueur, variables non remplacées (KeyError pour une clé inconnue : erreur de programmation)."""
        definition = TEXTS[key]
        return self.custom().get(key, definition.default)

    def get(self, key, **values):
        return fill(self.raw(key), values)


def fill(text, values):
    """Remplace {nom} par sa valeur pour chaque nom de `values` ; le reste du texte est gardé tel quel."""
    if not values:
        return text

    def replace(match):
        name = match.group(1).strip()
        return str(values[name]) if name in values else match.group(0)

    return _VARIABLE.sub(replace, text)


# Textes lus une seule fois pour toute une série d'e-mails (voir shared()).
_shared = contextvars.ContextVar("resco_site_texts", default=None)


@contextlib.contextmanager
def shared():
    """Pendant le bloc, les textes sont lus une seule fois en base, quel que soit le nombre d'e-mails préparés.

    Sert à l'objet et au texte d'un même e-mail (core.services.mail.enqueue) et aux séries d'e-mails (annulation en
    masse) : sans lui, chaque e-mail relirait les textes. Un texte modifié pendant le bloc compte pour la série
    suivante.
    """
    token = _shared.set(_shared.get() or Texts())
    try:
        yield
    finally:
        _shared.reset(token)


def _texts():
    return _shared.get() or Texts()


def for_context(context):
    """Textes d'une page ou d'un e-mail en cours d'affichage : lus une fois par requête (ou par rendu sans requête)."""
    request = context.get("request")
    if request is not None:
        texts = getattr(request, "_resco_texts", None)
        if texts is None:
            texts = request._resco_texts = Texts()
        return texts
    texts = context.get("_resco_texts")
    if texts is None:
        texts = _texts()
        context.dicts[0]["_resco_texts"] = texts  # premier niveau du contexte : partagé par les gabarits inclus
    return texts


def current(key, **values):
    """Texte en vigueur hors d'un gabarit (une lecture en base, sauf dans un bloc shared())."""
    return _texts().get(key, **values)


def reason_value(label):
    """Valeur envoyée par le formulaire d'annulation pour un motif : son libellé simplifié (« erreur-de-date… »)."""
    return slugify(label)


def cancel_reasons(texts=None):
    """[(valeur, libellé)] des motifs proposés à la famille qui annule, « Autre » toujours en dernier."""
    raw = (texts or _texts()).raw("annulation.motifs")
    reasons = [(reason_value(label), label) for label in list_items(raw)]
    return [*reasons, (OTHER_REASON_VALUE, OTHER_REASON_LABEL)]


def list_items(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# Écriture : texte saisi dans « Textes du site »
# ---------------------------------------------------------------------------


def normalize(definition, value):
    """Texte tel qu'il sera enregistré : fins de ligne unifiées, caractères invisibles retirés, espaces superflus
    retirés (une seule ligne pour un titre ou un objet, au plus une ligne vide entre deux paragraphes)."""
    value = (value or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    value = _CONTROL.sub("", value)
    if definition.kind == LINE:
        return re.sub(r" {2,}", " ", " ".join(line.strip() for line in value.split("\n") if line.strip()))
    if definition.kind == LIST:
        return "\n".join(list_items(value))
    lines = [re.sub(r" {2,}", " ", line.strip()) for line in value.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


REQUIRED_MESSAGE = (
    "Écrivez un texte. Pour revenir au texte d'origine, cliquez sur «\u00a0Remettre le texte d'origine\u00a0»."
)


def validate(definition, value):
    """Erreurs du texte normalisé (liste vide : il peut être enregistré)."""
    errors = []
    if not value and not definition.optional:
        errors.append(REQUIRED_MESSAGE)
    limit = MAX_LENGTH[definition.kind]
    if len(value) > limit:
        errors.append(f"Écrivez {limit} caractères au plus (vous en avez écrit {len(value)}).")
    unknown = []
    for match in _VARIABLE.finditer(value):
        name = match.group(1).strip()
        if name not in definition.variable_names and match.group(0) not in unknown:
            unknown.append(match.group(0))
    if unknown:
        allowed = ", ".join(f"{{{name}}}" for name in definition.variable_names)
        message = f"{', '.join(unknown)}\u00a0: inconnu dans ce texte."
        errors.append(
            f"{message} Vous pouvez utiliser\u00a0: {allowed}." if allowed else f"{message} Retirez les accolades."
        )
    if definition.kind == LIST:
        errors.extend(_list_errors(value))
    return errors


def _list_errors(value):
    errors = []
    items = list_items(value)
    if len(items) > LIST_MAX_ITEMS:
        errors.append(f"Proposez {LIST_MAX_ITEMS} motifs au plus (vous en avez écrit {len(items)}).")
    seen = set()
    for item in items:
        slug = reason_value(item)
        if len(item) > LIST_ITEM_MAX_LENGTH:
            errors.append(
                f"«\u00a0{item[:40]}…\u00a0»\u00a0: écrivez {LIST_ITEM_MAX_LENGTH} caractères au plus par ligne."
            )
        elif not slug:
            errors.append(f"«\u00a0{item}\u00a0»\u00a0: écrivez au moins une lettre ou un chiffre.")
        elif slug == OTHER_REASON_VALUE:
            errors.append("«\u00a0Autre\u00a0» est toujours proposé en dernier\u00a0: retirez-le de la liste.")
        elif slug in seen:
            errors.append(f"«\u00a0{item}\u00a0» est écrit deux fois (ou presque pareil).")
        seen.add(slug)
    return errors


def check(definition, value):
    """Texte normalisé, ou ValidationError avec la liste des erreurs."""
    value = normalize(definition, value)
    errors = validate(definition, value)
    if errors:
        raise ValidationError(errors)
    return value
