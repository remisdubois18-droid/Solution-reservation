"""Mise en file des e-mails.

Un e-mail est enregistré dans la table OutboundEmail, dans la même transaction
que l'action qui le provoque : si l'action est annulée, l'e-mail aussi ; si le
serveur SMTP est en panne, la réservation reste enregistrée et l'e-mail part
plus tard (commande `run_scheduled`). La clé dedupe_key empêche tout doublon.
"""

import re

from django.conf import settings
from django.template import engines

from core import timeutils
from core.models import OutboundEmail, SiteSettings


def booking_context(booking, **extra):
    site = SiteSettings.load()
    local_start = timeutils.to_local(booking.starts_at)
    context = {
        "site": site,
        "site_url": settings.RESCO_SITE_URL,
        "booking": booking,
        "teacher": booking.teacher,
        "day_label": timeutils.format_day(local_start.date()),
        "start_label": timeutils.format_time(booking.starts_at),
        "end_label": timeutils.format_time(booking.ends_at),
    }
    context.update(extra)
    return context


def enqueue(kind, to_address, context, dedupe_key, booking=None):
    """Prépare un e-mail à partir des gabarits emails/<kind>.subject.txt et emails/<kind>.txt."""
    if not to_address:
        return None
    engine = engines["text"]
    subject = " ".join(engine.get_template(f"emails/{kind}.subject.txt").render(context).split())
    body = engine.get_template(f"emails/{kind}.txt").render(context).strip() + "\n"
    # Les blocs inclus (emails/_details.txt…) finissent par un saut de ligne : jamais plus d'une ligne vide de suite.
    body = re.sub(r"\n{3,}", "\n\n", body)
    email, _ = OutboundEmail.objects.get_or_create(
        dedupe_key=dedupe_key[:200],
        defaults={
            "kind": kind,
            "to_address": to_address,
            "subject": subject[:250],
            "body_text": body,
            "booking": booking,
        },
    )
    return email


def notify_teacher(booking, event, actor=None, extra=None):
    """Prévient le professeur d'un événement, s'il l'a demandé et s'il n'en est pas l'auteur."""
    teacher = booking.teacher
    if not (teacher.notify_each_event and teacher.notification_email):
        return None
    if actor is not None and getattr(actor, "teacher_id", None) == teacher.id:
        return None
    context = booking_context(booking, event=event, **(extra or {}))
    key = f"teacher:{event}:{booking.pk}:v{booking.version}"
    return enqueue("teacher_event", teacher.notification_email, context, key, booking=booking)
