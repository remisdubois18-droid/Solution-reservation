"""Journal des consultations de données personnelles (limite n° 7 de docs/securite/mesures.md).

Répond à la question du DPO : « quel agent a vu les coordonnées de quelle famille, et quand ? ».
Chaque page qui AFFICHE des coordonnées (e-mail, téléphone) d'une famille appelle une des fonctions ci-dessous,
qui écrit UNE ligne DataAccessLog (une seule insertion par affichage : aucun ralentissement visible).

Règles :
- on n'écrit jamais la donnée elle-même : seulement l'agent, la date, le type d'accès, les références des
  rendez-vous affichés (au plus DataAccessLog.MAX_REFERENCES) et le nombre de lignes ;
- rien n'est écrit quand aucune coordonnée n'a été montrée (agent sans habilitation, rendez-vous anonymisé, liste
  vide) : le journal reste lisible ;
- le journal est purgé après SiteSettings.access_log_retention_months mois (`purge_old_entries`, appelée par la
  purge nocturne notifications.services.purge_old_data).

Pour journaliser une NOUVELLE page qui montre des coordonnées : appeler `record_rows` (lignes BookingRow de
staff/display.py) ou `record` (cas particuliers), puis ajouter un test qui échoue sans cet appel.
"""

from core.models import DataAccessLog
from core.security import PREVIEW

Kind = DataAccessLog.Kind


def record(request, kind, references=(), count=None):
    """Écrit une consultation de l'agent connecté. `count` : nombre de lignes (par défaut, celui des références)."""
    user = getattr(request, "user", None)
    preview = PREVIEW.get()
    if preview is not None:
        user = preview["real_user"]  # aperçu « Voir comme » (core/preview.py) : c'est l'administrateur qui voit
    if user is None or not getattr(user, "pk", None):
        return None
    if getattr(request, "method", "") == "HEAD":  # outil de contrôle de liens : rien n'est montré à personne
        return None
    references = [str(reference) for reference in references]
    total = len(references) if count is None else count
    if total <= 0:
        return None
    if len(references) > DataAccessLog.MAX_REFERENCES:
        references = []  # trop long pour être utile : seul le nombre est gardé
    return DataAccessLog.objects.create(user=user, kind=kind, references=references, count=total)


def shown_references(rows):
    """Références des lignes (staff.display.BookingRow) dont les coordonnées réelles sont affichées."""
    return [row.reference for row in rows if row.can_view_contacts and not row.anonymized and (row.email or row.phone)]


def record_rows(request, kind, rows):
    """Consultation d'une page de rendez-vous (fiche, liste, annulation en masse) : seules les lignes dont les
    coordonnées sont réellement affichées comptent."""
    return record(request, kind, shown_references(rows))


def record_bookings(request, kind, bookings):
    """Consultation de rendez-vous lus directement en base (pages RGPD) : anonymisés exclus."""
    return record(request, kind, [booking.reference for booking in bookings if booking.anonymized_at is None])


def purge_old_entries(cutoff):
    """Supprime les consultations antérieures à `cutoff`. Renvoie le nombre de lignes supprimées."""
    return DataAccessLog.objects.filter(at__lt=cutoff).delete()[0]
