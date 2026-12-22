"""Fiches des inscrits de la page « Demandes des familles » : les rendez-vous regroupés par famille.

Une famille, c'est une adresse e-mail de réservation : tous les rendez-vous NON anonymisés pris avec cette adresse,
quel que soit l'élève (frères et sœurs). C'est exactement l'ensemble que traitent l'extrait et l'effacement « par
adresse » (notifications.services.erasure_queryset) : la fiche montre ce que l'export et l'anonymisation traiteront.

Une fiche est désignée dans l'adresse de la page par le numéro d'un de ses rendez-vous, jamais par l'adresse e-mail
ni par un nom (ils passeraient dans le journal de nginx et dans l'historique du navigateur).

Ce fichier PRÉPARE ce que les pages montrent ; il ne modifie rien.
- `family_rows()` : la liste des inscrits (noms des élèves, nombre de rendez-vous, dates), sans aucune coordonnée ;
- `family_of()` : la fiche d'une famille (élèves, coordonnées, rendez-vous à venir et passés, demandes envoyées
  depuis le lien personnel, date de l'anonymisation automatique) ;
- `pending_rows()` : les demandes des familles en attente, pour le haut de la page.
"""

import datetime as dt
import unicodedata
from dataclasses import dataclass, field

from django.db.models import Count, Max, Min, Q

from administration import privacy
from core import francais, timeutils
from core.models import Booking, FamilyRequest, SiteSettings
from core.services import family_requests
from notifications.services import (
    ERASURE_UPCOMING_STATUSES,
    anonymization_day,
    blocked_address_entries,
    erasure_queryset,
)


def plain(text):
    """Minuscules sans accents : « Léa » se trouve en tapant « lea » (liste des inscrits, tri par nom)."""
    decomposed = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip()


def _student_key(first_name, last_name):
    """Un même élève, écrit avec d'autres majuscules ou accents (« lea martin »), ne compte qu'une fois."""
    return plain(first_name), plain(last_name)


def _initials(first_name, last_name):
    return "".join(word[:1] for word in (first_name.strip(), last_name.strip()) if word).upper() or "?"


# ---------------------------------------------------------------------------
# Liste des inscrits
# ---------------------------------------------------------------------------


@dataclass
class FamilyRow:
    """Une ligne de la liste : une famille, désignée par son rendez-vous le plus récent (`pk`)."""

    pk: int
    students: list = field(default_factory=list)  # [(prénom, nom)], de l'élève le plus récent au plus ancien
    total: int = 0
    upcoming: int = 0
    next_start: dt.datetime | None = None  # prochain rendez-vous à venir
    last_start: dt.datetime | None = None  # dernier rendez-vous commencé (passé)
    _seen: set = field(default_factory=set, repr=False)

    def add_student(self, first_name, last_name):
        key = _student_key(first_name, last_name)
        if key not in self._seen:
            self._seen.add(key)
            self.students.append((first_name.strip(), last_name.strip()))

    @property
    def names(self):
        """« Martin Léa, Martin Tom » : nom puis prénom, pour une liste rangée par nom."""
        return ", ".join(f"{last} {first}".strip() for first, last in self.students)

    @property
    def initials(self):
        first_name, last_name = self.students[0]
        return _initials(first_name, last_name)

    @property
    def search_text(self):
        """Texte comparé à la recherche de la page (admin.js) : noms et prénoms, dans les deux ordres."""
        return " ".join(plain(f"{first} {last} {first}") for first, last in self.students)

    @property
    def sort_key(self):
        first_name, last_name = self.students[0]
        return plain(last_name), plain(first_name), self.pk


def family_rows(now=None):
    """Les familles qui ont au moins un rendez-vous non anonymisé, rangées par nom de l'élève.

    Regroupement fait par la base (audit MET-06) : la liste ne lit plus chaque rendez-vous, mais une ligne par famille
    (nombres et dates) et une ligne par élève, en trois requêtes quel que soit le nombre de rendez-vous. Même résultat
    qu'un parcours des rendez-vous du plus récent au plus ancien : une famille est désignée par son rendez-vous le plus
    récent, ses élèves vont du plus récent au plus ancien, avec l'écriture de leur rendez-vous le plus récent.
    Aucune coordonnée n'est montrée (la liste n'en affiche pas : rien au journal des consultations) ; l'adresse ne
    sert qu'à regrouper.
    """
    now = now or timeutils.now()
    bookings = Booking.objects.filter(anonymized_at__isnull=True)
    # À venir : même règle que l'effacement (administration.privacy.upcoming_of), ce qui serait annulé avant
    # l'anonymisation.
    upcoming = Q(status__in=ERASURE_UPCOMING_STATUSES, ends_at__gt=now)
    rows = {}
    # 1. Rendez-vous le plus récent de chaque famille (DISTINCT ON) : il la désigne dans l'adresse de la fiche.
    for email, pk in (
        bookings.order_by("email", "-starts_at", "-pk").distinct("email").values_list("email", "pk")
    ):
        rows[email] = FamilyRow(pk=pk)
    # 2. Nombres et dates, une ligne par famille.
    totals = (
        bookings.order_by()
        .values("email")
        .annotate(
            total=Count("pk"),
            upcoming=Count("pk", filter=upcoming),
            next_start=Min("starts_at", filter=upcoming),
            last_start=Max("starts_at", filter=Q(starts_at__lte=now) & ~upcoming),
        )
    )
    for item in totals:
        row = rows.get(item["email"])
        if row is not None:
            row.total = item["total"]
            row.upcoming = item["upcoming"]
            row.next_start = item["next_start"]
            row.last_start = item["last_start"]
    # 3. Élèves : le rendez-vous le plus récent de chaque écriture (prénom, nom) d'une famille, du plus récent au plus
    # ancien ; add_student ne garde que la première écriture d'un même élève (majuscules, accents).
    students = (
        bookings.order_by("email", "student_first_name", "student_last_name", "-starts_at", "-pk")
        .distinct("email", "student_first_name", "student_last_name")
        .values_list("email", "student_first_name", "student_last_name", "starts_at", "pk")
    )
    for email, first_name, last_name, *_ in sorted(students, key=lambda item: (item[3], item[4]), reverse=True):
        row = rows.get(email)
        if row is not None:
            row.add_student(first_name, last_name)
    # Une famille anonymisée entre deux lectures n'a plus d'élève : elle n'est pas listée (elle n'a plus de fiche).
    return sorted((row for row in rows.values() if row.students), key=lambda row: row.sort_key)


# ---------------------------------------------------------------------------
# Fiche d'une famille
# ---------------------------------------------------------------------------


@dataclass
class Student:
    first_name: str
    last_name: str
    instruments: list = field(default_factory=list)

    @property
    def name(self):
        return f"{self.first_name} {self.last_name}".strip()


@dataclass
class Family:
    pk: int  # rendez-vous qui désigne la fiche dans l'adresse de la page
    email: str
    bookings: list  # tous les rendez-vous non anonymisés, du plus ancien au plus récent (professeur chargé)
    upcoming: list  # à venir (seraient annulés par l'anonymisation), du plus proche au plus lointain
    history: list  # les autres, du plus récent au plus ancien
    students: list  # Student, de l'élève le plus récent au plus ancien
    phones: list  # téléphones différents, du plus récent au plus ancien
    blocked: list  # entrées « adresse » de la liste de blocage
    retention_months: int
    erased_by: dt.date  # jour où l'anonymisation automatique aura traité le dernier rendez-vous, au plus tard
    requests: list = field(default_factory=list)  # FamilyRequest annotées (`_annotate`), en attente d'abord

    @property
    def pending_requests(self):
        return [item for item in self.requests if item.handled_at is None]

    @property
    def handled_requests(self):
        return [item for item in self.requests if item.handled_at is not None]

    @property
    def criterion(self):
        """Critère de l'extrait et de l'effacement : l'adresse de la famille (tous ses rendez-vous)."""
        return privacy.Criterion(email=self.email)

    @property
    def name(self):
        """« Léa Martin », « Léa Martin et Tom Martin » : titre de la fiche."""
        names = [student.name for student in self.students]
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} et {names[-1]}"

    @property
    def title(self):
        return f"Fiche {francais.de(self.name)}"

    @property
    def initials(self):
        student = self.students[0]
        return _initials(student.first_name, student.last_name)

    @property
    def references(self):
        return [booking.reference for booking in self.bookings]


def family_of(pk, now=None):
    """Fiche de la famille du rendez-vous `pk`, ou None s'il n'existe pas ou a déjà été anonymisé."""
    now = now or timeutils.now()
    email = Booking.objects.filter(pk=pk, anonymized_at__isnull=True).values_list("email", flat=True).first()
    if not email:
        return None
    bookings = list(erasure_queryset(email=email).select_related("teacher").order_by("starts_at", "pk"))
    if not bookings:  # adresse enregistrée sous une forme que la recherche ne retrouve pas : rien à montrer
        return None
    for booking in bookings:  # libellé et couleur du statut, comme dans l'agenda (« À renseigner » pour un passé)
        booking.status_label = booking.display_status(now)
        booking.status_class = booking.status_key(now)
    upcoming = privacy.upcoming_of(bookings, now)
    students, by_key, phones = [], {}, []
    for booking in reversed(bookings):
        key = _student_key(booking.student_first_name, booking.student_last_name)
        student = by_key.get(key)
        if student is None:
            student = by_key[key] = Student(booking.student_first_name.strip(), booking.student_last_name.strip())
            students.append(student)
        instrument = booking.instrument.strip()
        if instrument and plain(instrument) not in {plain(item) for item in student.instruments}:
            student.instruments.append(instrument)
        phone = booking.phone.strip()
        if phone and phone not in phones:
            phones.append(phone)
    months = SiteSettings.load().retention_months
    return Family(
        pk=pk,
        email=email,
        bookings=bookings,
        upcoming=upcoming,
        history=[booking for booking in reversed(bookings) if booking not in upcoming],
        students=students,
        phones=phones,
        blocked=list(blocked_address_entries(email)),
        retention_months=months,
        erased_by=max(anonymization_day(booking, months) for booking in bookings),
        requests=[
            _annotate(item, now)
            for item in FamilyRequest.objects.filter(booking__in=bookings)
            .select_related("handled_by")
            .order_by("handled_at", "created_at", "pk")
        ],
    )


def _annotate(item, now):
    """Ajoute à une demande sa date limite de réponse (`answer_by`) et si elle est dépassée (`late`)."""
    item.answer_by = family_requests.answer_by(item.created_at)
    item.late = item.handled_at is None and timeutils.to_local(now).date() > item.answer_by
    return item


def pending_rows(now=None):
    """Demandes des familles en attente, les plus anciennes en premier : nom de l'élève du rendez-vous du lien,
    type de demande, dates. Aucune coordonnée (la page qui les montre n'est pas inscrite au journal des consultations).
    """
    now = now or timeutils.now()
    return [_annotate(item, now) for item in family_requests.pending()]
