"""Liste de blocage des adresses e-mail et des domaines (EF-24), réservée aux administrateurs.

Une entrée empêche les NOUVELLES réservations en ligne (et le déplacement par lien personnel) avec
cette adresse ou ce domaine ; la famille ne voit qu'un message neutre. Les entrées se créent ici, une à une
ou par l'import d'un fichier de domaines (par exemple la liste publique des e-mails temporaires), ou depuis
le résultat d'une annulation en masse (« Bloquer ces adresses ou ce domaine »). Un import se retire d'un coup.

Les adresses des familles ne sont affichées en clair qu'à l'administrateur qui a l'habilitation
« toutes les coordonnées » (comme dans la file des e-mails) ; sinon seuls les deux premiers caractères et le
domaine sont affichés.
"""

import calendar
import hashlib
import hmac

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Min
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from administration.decorators import administrator_required
from administration.forms_admin import AccessibleFormMixin
from administration.views_admin import confirmation_page, log, page, posted_data
from core import access_log
from core.models import BlockedEmail, Booking, BulkCancellation, SiteSettings, StaffUser
from core.services import blocklist

Kind = BlockedEmail.Kind


def months_after(moment, months):
    """Le même jour, `months` mois plus tard (calendrier de Paris ; 31 janvier + 1 mois = fin février)."""
    local = timezone.localtime(moment)
    index = local.year * 12 + (local.month - 1) + months
    year, month = divmod(index, 12)
    day = min(local.day, calendar.monthrange(year, month + 1)[1])
    return local.replace(year=year, month=month + 1, day=day)
NBSP = " "
PUBLIC_WARNING = (
    "«{nbsp}{domain}{nbsp}» est une messagerie grand public{nbsp}: le bloquer empêcherait de nombreuses familles "
    "de réserver en ligne. Cochez la case de confirmation si c'est bien voulu."
)


# ---------------------------------------------------------------------------
# Formulaires
# ---------------------------------------------------------------------------


class BlockedEmailForm(AccessibleFormMixin, forms.Form):
    kind = forms.ChoiceField(
        label="Type",
        choices=Kind.choices,
        initial=Kind.ADDRESS,
        widget=forms.RadioSelect,
        error_messages={"required": "Choisissez le type d'entrée."},
    )
    value = forms.CharField(
        label="Adresse e-mail ou domaine",
        max_length=254,
        help_text="Une adresse (nom@exemple.fr\u00a0: ses variantes nom+1@exemple.fr sont bloquées aussi) "
        "ou un domaine (exemple.fr\u00a0: ses sous-domaines sont bloqués aussi).",
        error_messages={"required": "Indiquez l'adresse ou le domaine à bloquer."},
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
    )
    reason = forms.CharField(label="Motif", max_length=200, required=False)
    confirm_public = forms.BooleanField(label="Je confirme vouloir bloquer une messagerie grand public", required=False)

    def clean(self):
        cleaned = super().clean()
        kind, value = cleaned.get("kind"), cleaned.get("value")
        if not kind or not value:
            return cleaned
        try:
            cleaned["value"] = blocklist.clean_value(kind, value)
        except ValidationError as error:
            self.add_error("value", error)
            return cleaned
        if kind == Kind.DOMAIN and blocklist.is_public_provider(cleaned["value"]) and not cleaned.get("confirm_public"):
            self.add_error("confirm_public", PUBLIC_WARNING.format(nbsp=NBSP, domain=cleaned["value"]))
        if BlockedEmail.objects.filter(kind=kind, value=cleaned["value"]).exists():
            self.add_error("value", "Cette entrée figure déjà dans la liste.")
        cleaned["reason"] = " ".join((cleaned.get("reason") or "").split())
        return cleaned


def choice_key(kind, value):
    """Clé stable d'une adresse ou d'un domaine proposé (jamais sa position dans la liste, qui peut changer
    entre l'affichage et l'envoi, ni la valeur en clair, qui ne doit pas figurer dans la page si elle est masquée)."""
    digest = hmac.new(settings.SECRET_KEY.encode(), f"blocklist:{kind}:{value}".encode(), hashlib.sha256)
    return digest.hexdigest()[:24]


class FromOperationForm(AccessibleFormMixin, forms.Form):
    """Choix des adresses et domaines d'une annulation en masse à bloquer (valeurs : clés stables, voir choice_key)."""

    addresses = forms.MultipleChoiceField(label="Adresses e-mail", required=False, widget=forms.CheckboxSelectMultiple)
    domains = forms.MultipleChoiceField(label="Domaines", required=False, widget=forms.CheckboxSelectMultiple)
    reason = forms.CharField(label="Motif", max_length=200, required=False)
    confirm_public = BlockedEmailForm.base_fields["confirm_public"]

    def __init__(self, *args, addresses, domains, blocked, show_addresses, **kwargs):
        super().__init__(*args, **kwargs)
        self.values = {}
        address_choices, domain_choices = [], []
        for number, value in enumerate(addresses, start=1):
            key = choice_key(Kind.ADDRESS, value)
            self.values[("addresses", key)] = value
            # Adresses masquées : un numéro distingue deux adresses qui se masquent de la même façon.
            label = value if show_addresses else f"{blocklist.mask_address(value)} (adresse n°{number})"
            if (Kind.ADDRESS, value) in blocked:
                label += " (déjà bloquée)"
            address_choices.append((key, label))
        for value in domains:
            key = choice_key(Kind.DOMAIN, value)
            self.values[("domains", key)] = value
            label = f"{value} (messagerie grand public)" if blocklist.is_public_provider(value) else value
            if (Kind.DOMAIN, value) in blocked:
                label += " (déjà bloqué)"
            domain_choices.append((key, label))
        self.fields["addresses"].choices = address_choices
        self.fields["domains"].choices = domain_choices

    def clean(self):
        cleaned = super().clean()
        cleaned["address_values"] = [self.values[("addresses", key)] for key in cleaned.get("addresses", [])]
        cleaned["domain_values"] = [self.values[("domains", key)] for key in cleaned.get("domains", [])]
        if not cleaned["address_values"] and not cleaned["domain_values"]:
            # Erreur générale : selon la page, la liste des adresses peut être absente.
            self.add_error(None, "Cochez au moins une adresse ou un domaine.")
        public = [value for value in cleaned["domain_values"] if blocklist.is_public_provider(value)]
        if public and not cleaned.get("confirm_public"):
            self.add_error("confirm_public", PUBLIC_WARNING.format(nbsp=NBSP, domain=", ".join(public)))
        cleaned["reason"] = " ".join((cleaned.get("reason") or "").split())
        return cleaned


# Import d'un fichier de domaines : un domaine par ligne (fichier texte), ou en première colonne (CSV).
IMPORT_MAX_BYTES = 900 * 1024  # sous la limite de nginx (1 Mo par requête) ; la liste publique pèse environ 200 Ko
IMPORT_MAX_LINES = 50_000
IMPORT_REASON_PREFIX = "Import du "  # début du motif de chaque entrée importée : sert à retirer un import d'un coup
DISPLAY_LIMIT = 200  # lignes affichées dans la liste (la recherche permet de retrouver les autres)


class ImportForm(AccessibleFormMixin, forms.Form):
    file = forms.FileField(
        label="Fichier de domaines",
        help_text="Fichier texte (.txt) ou tableur enregistré en .csv : un domaine par ligne (exemple.fr), ou dans "
        "la première colonne. Les lignes vides, les lignes de commentaire (#) et les messageries grand public "
        "(gmail.com, orange.fr…) sont ignorées. 900 Ko au plus.",
        error_messages={"required": "Choisissez le fichier à importer.", "empty": "Le fichier choisi est vide."},
        widget=forms.FileInput(attrs={"accept": ".txt,.csv,text/plain,text/csv"}),
    )
    reason = forms.CharField(
        label="Motif",
        max_length=120,
        required=False,
        initial="e-mails temporaires",
        help_text="Repris dans la liste, pour reconnaître cet import (par exemple « e-mails temporaires »).",
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > IMPORT_MAX_BYTES:
            raise ValidationError("Le fichier dépasse 900 Ko : coupez-le en plusieurs fichiers.")
        raw = upload.read()
        for encoding in ("utf-8-sig", "cp1252"):  # fichier enregistré par le Bloc-notes ou par un tableur
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValidationError("Ce fichier n'est pas un fichier texte lisible.")
        if "\x00" in text:
            raise ValidationError("Ce fichier n'est pas un fichier texte lisible.")
        lines = text.splitlines()
        if len(lines) > IMPORT_MAX_LINES:
            raise ValidationError("Le fichier dépasse 50\u00a0000 lignes : coupez-le en plusieurs fichiers.")
        return lines


def read_domains(lines):
    """Domaines à ajouter (forme enregistrée, sans doublon ni entrée déjà présente) et décompte des lignes écartées."""
    existing = set(BlockedEmail.objects.filter(kind=Kind.DOMAIN).values_list("value", flat=True))
    domains, seen = [], set()
    skipped = {"invalid": 0, "public": 0, "existing": 0}
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        text = text.replace(";", ",").replace("\t", ",").split(",")[0].strip().strip('"')
        try:
            domain = blocklist.clean_value(Kind.DOMAIN, text)
        except ValidationError:
            skipped["invalid"] += 1  # ligne d'en-tête ou de titre, adresse au lieu d'un domaine…
            continue
        if blocklist.is_public_provider(domain):
            skipped["public"] += 1
        elif domain in existing or domain in seen:
            skipped["existing"] += 1
        else:
            seen.add(domain)
            domains.append(domain)
    return domains, skipped


def import_batches():
    """Imports présents dans la liste : [{motif, nombre, clé}], du plus récent au plus ancien."""
    batches = (
        BlockedEmail.objects.filter(reason__startswith=IMPORT_REASON_PREFIX)
        .values("reason")
        .annotate(count=Count("pk"), first=Min("created_at"))
        .order_by("-first", "reason")
    )
    return [
        {"reason": batch["reason"], "count": batch["count"], "key": choice_key("import", batch["reason"])}
        for batch in batches
    ]


# ---------------------------------------------------------------------------
# Vues
# ---------------------------------------------------------------------------


def shows_addresses(user):
    return user.contacts_scope == StaffUser.ContactsScope.ALL


def entry_label(entry, show_addresses):
    if entry.kind == Kind.ADDRESS and not show_addresses:
        return blocklist.mask_address(entry.value)
    return entry.value


def add_entry(request, kind, value, reason, source):
    """Crée l'entrée (sauf si elle existe déjà) et l'inscrit au journal ; renvoie l'entrée ou None."""
    try:
        with transaction.atomic():
            entry = BlockedEmail.objects.create(kind=kind, value=value, reason=reason, created_by=request.user)
    except IntegrityError:  # créée entre-temps (double envoi, autre administrateur)
        return None
    # Journal : le numéro de l'entrée et, pour un domaine seulement, sa valeur (une adresse est une donnée
    # personnelle, peut-être celle d'un tiers dont l'adresse a été usurpée).
    detail = {"entry": entry.pk, "rule_kind": kind, "source": source}
    if kind == Kind.DOMAIN:
        detail["domain"] = value
    log(request, "admin_blocklist_added", **detail)
    return entry


# Valeur du bouton « Rechercher » : la recherche est envoyée en POST, comme sur la page des données personnelles, pour
# que l'adresse cherchée n'entre ni dans l'historique du navigateur ni dans l'adresse de la page (audit rgpd-donnees#9).
SEARCH_ACTION = "rechercher"


@administrator_required
@require_http_methods(["GET", "POST"])
def blocklist_page(request):
    if request.method == "POST" and request.POST.get("action") == SEARCH_ACTION:
        return blocklist_response(request, BlockedEmailForm(), ImportForm(prefix="import"), request.POST.get("q", ""))
    form = BlockedEmailForm(posted_data(request))
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if add_entry(request, data["kind"], data["value"], data["reason"], "manual"):
            messages.success(request, "L'entrée est ajoutée à la liste de blocage.")
        else:
            messages.info(request, "Cette entrée figure déjà dans la liste.")
        return redirect("administration:blocklist")
    # Recherche par l'adresse de la page (?q=…) : encore acceptée (favori, ancien lien), le formulaire passe en POST.
    return blocklist_response(request, form, ImportForm(prefix="import"), request.GET.get("q", ""))


def blocklist_response(request, form, import_form, query=""):
    """La page de la liste, avec le formulaire d'ajout et celui d'import (l'un des deux peut porter des erreurs)."""
    show = shows_addresses(request.user)
    query = " ".join(query.split())[:254].lower()
    entries = BlockedEmail.objects.select_related("created_by").order_by("kind", "value")
    total = entries.count()
    if query:
        # Sans accès à toutes les coordonnées, la recherche ne porte que sur les domaines : sinon elle permettrait
        # de vérifier si une adresse précise est bloquée, alors que les adresses lui sont masquées.
        entries = entries.filter(value__icontains=query)
        if not show:
            entries = entries.filter(kind=Kind.DOMAIN)
    found = entries.count()
    rows = [{"entry": entry, "label": entry_label(entry, show)} for entry in entries[:DISPLAY_LIMIT]]
    if show:
        # Adresses (souvent celles de vraies personnes, parfois usurpées) affichées en clair : consultation tracée
        # (core/access_log.py), par leur nombre seulement (elles ne sont liées à aucun rendez-vous).
        shown = sum(row["entry"].kind == Kind.ADDRESS for row in rows)
        access_log.record(request, access_log.Kind.BLOCKLIST, count=shown)
    retention = SiteSettings.load().blocklist_retention_months
    for row in rows:
        if row["entry"].kind == Kind.ADDRESS:
            # Date du retrait automatique par la purge de nuit (durée réglée dans les Paramètres).
            row["removed_on"] = months_after(row["entry"].created_at, retention)
    return page(
        request,
        "administration/admin_blocklist.html",
        "blocklist",
        "Liste de blocage",
        "Adresses e-mail et domaines interdits pour les nouvelles réservations en ligne. La famille voit "
        "seulement «\u00a0Réservation impossible en ligne pour le moment\u00a0» et l'invitation à contacter le "
        "conservatoire. Les rendez-vous "
        "déjà pris ne changent pas, et un agent peut toujours saisir un rendez-vous pour la famille.",
        form=form,
        rows=rows,
        show_addresses=show,
        total=total,
        found=found,
        query=query,
        truncated=found > len(rows),
        batches=import_batches(),
        import_form=import_form,
        search_action=SEARCH_ACTION,
        retention_months=retention,
    )


@administrator_required
@require_http_methods(["POST"])
def blocklist_import(request):
    form = ImportForm(request.POST, request.FILES, prefix="import")
    if form.is_valid():
        domains, skipped = read_domains(form.cleaned_data["file"])
        stamp = timezone.localtime().strftime("%d/%m/%Y à %Hh%M")
        motif = " ".join((form.cleaned_data["reason"] or "").split())
        reason = f"{IMPORT_REASON_PREFIX}{stamp}" + (f" : {motif}" if motif else "")
        with transaction.atomic():
            BlockedEmail.objects.bulk_create(
                [
                    BlockedEmail(kind=Kind.DOMAIN, value=domain, reason=reason, created_by=request.user)
                    for domain in domains
                ],
                batch_size=1000,
                ignore_conflicts=True,  # domaine ajouté entre-temps par un autre administrateur
            )
        log(
            request,
            "admin_blocklist_imported",
            added=len(domains),
            source="import",
            **{f"skipped_{key}": value for key, value in skipped.items()},
        )
        summary = f"Domaines ajoutés à la liste de blocage : {len(domains)}."
        details = []
        if skipped["existing"]:
            details.append(f"{skipped['existing']} déjà présent(s)")
        if skipped["public"]:
            details.append(f"{skipped['public']} messagerie(s) grand public ignorée(s)")
        if skipped["invalid"]:
            details.append(f"{skipped['invalid']} ligne(s) qui ne sont pas un domaine")
        if details:
            summary += " Écartés : " + ", ".join(details) + "."
        (messages.success if domains else messages.info)(request, summary)
        return redirect("administration:blocklist")
    # Erreur (fichier illisible, trop gros…) : la page est affichée de nouveau, avec le résumé des erreurs (qui reçoit
    # le focus) et l'erreur sous le champ, comme pour le formulaire d'ajout (audit ui-accessibilite#5). Le fichier
    # n'est pas gardé : le navigateur demande de le choisir de nouveau.
    return blocklist_response(request, BlockedEmailForm(), form)


@administrator_required
@require_http_methods(["GET", "POST"])
def blocklist_import_delete(request, key):
    batch = next((batch for batch in import_batches() if batch["key"] == key), None)
    if batch is None:
        messages.info(request, "Cet import ne figure plus dans la liste.")
        return redirect("administration:blocklist")
    if request.method == "POST":
        removed, _ = BlockedEmail.objects.filter(reason=batch["reason"]).delete()
        log(request, "admin_blocklist_import_removed", removed=removed)
        messages.success(request, f"Entrées retirées de la liste de blocage : {removed}.")
        return redirect("administration:blocklist")
    return confirmation_page(
        request,
        f"Retirer les {batch['count']} entrées de l'import « {batch['reason']} » ?",
        "Ces domaines pourront de nouveau servir à réserver en ligne. Les autres entrées de la liste ne changent pas.",
        "Retirer cet import",
        reverse("administration:blocklist"),
        danger=True,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def blocklist_delete(request, pk):
    entry = get_object_or_404(BlockedEmail, pk=pk)
    label = entry_label(entry, shows_addresses(request.user))
    if request.method == "GET" and entry.kind == Kind.ADDRESS and shows_addresses(request.user):
        access_log.record(request, access_log.Kind.BLOCKLIST, count=1)  # adresse en clair dans la question
    if request.method == "POST":
        entry.delete()
        log(request, "admin_blocklist_removed", entry=pk, rule_kind=entry.kind)
        messages.success(request, f"« {label} » est retiré de la liste de blocage.")
        return redirect("administration:blocklist")
    return confirmation_page(
        request,
        f"Retirer « {label} » de la liste de blocage ?",
        "Cette adresse ou ce domaine pourra de nouveau servir à réserver en ligne.",
        "Retirer de la liste",
        reverse("administration:blocklist"),
        danger=True,
    )


def operation_values(operation):
    """Adresses (forme canonique) et domaines des rendez-vous annulés par l'opération, et entrées déjà bloquées."""
    emails = Booking.objects.filter(pk__in=operation.cancelled_ids, anonymized_at__isnull=True).values_list(
        "email", flat=True
    )
    addresses = sorted({value for value in (blocklist.canonical_address(email) for email in emails) if value})
    domains = sorted({blocklist.domain_of(address) for address in addresses})
    domains = [domain for domain in domains if blocklist.DOMAIN_PATTERN.match(domain)]
    blocked = set(BlockedEmail.objects.values_list("kind", "value"))
    return addresses, domains, blocked


@administrator_required
@require_http_methods(["GET", "POST"])
def blocklist_from_operation(request, pk):
    operation = get_object_or_404(BulkCancellation, pk=pk)
    addresses, domains, blocked = operation_values(operation)
    if request.method == "GET":
        # À l'affichage, on ne propose que ce qui n'est pas déjà bloqué. À l'envoi, toutes les valeurs de
        # l'opération restent acceptées (double clic, autre administrateur) : add_entry ignore les doublons.
        addresses = [value for value in addresses if (Kind.ADDRESS, value) not in blocked]
        domains = [value for value in domains if (Kind.DOMAIN, value) not in blocked]
    show = shows_addresses(request.user)
    # Adresses cochées d'office ; domaines jamais : un lot frauduleux réutilise souvent les adresses de vraies
    # familles, et bloquer leur fournisseur les empêcherait toutes de réserver.
    initial = {
        "addresses": [choice_key(Kind.ADDRESS, value) for value in addresses],
        "reason": f"Annulation en masse n°{operation.pk}",
    }
    form = FromOperationForm(
        posted_data(request),
        initial=initial,
        addresses=addresses,
        domains=domains,
        blocked=blocked,
        show_addresses=show,
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        created = 0
        for kind, values in ((Kind.ADDRESS, data["address_values"]), (Kind.DOMAIN, data["domain_values"])):
            for value in values:
                if add_entry(request, kind, value, data["reason"], f"operation:{operation.pk}"):
                    created += 1
        messages.success(request, f"Entrées ajoutées à la liste de blocage : {created}.")
        return redirect("administration:blocklist")
    if show and addresses:
        # Adresses de familles tirées des rendez-vous annulés : consultation (core/access_log.py).
        references = Booking.objects.filter(pk__in=operation.cancelled_ids or []).values_list("reference", flat=True)
        access_log.record(request, access_log.Kind.BULK, list(references), count=len(addresses))
    return page(
        request,
        "administration/admin_blocklist_operation.html",
        "blocklist",
        f"Bloquer les adresses de l'annulation n°{operation.pk}",
        "Les adresses et domaines cochés ne pourront plus servir à réserver en ligne. Les domaines ne sont "
        "jamais cochés d'office\u00a0: vérifiez qu'ils n'appartiennent pas à un fournisseur utilisé par de "
        "vraies familles.",
        form=form,
        operation=operation,
        has_values=bool(addresses or domains),
        has_public_domain=any(blocklist.is_public_provider(domain) for domain in domains),
        show_addresses=show,
    )
