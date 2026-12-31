from __future__ import annotations

import datetime as dt

from apps.payments.models import MpWebhookEvent

WEBHOOK_EVENT_RETENTION = dt.timedelta(days=90)


def purge_webhook_events(now: dt.datetime) -> int:
    """Apaga eventos de webhook com mais de 90 dias (retencao da auditoria)."""
    old = MpWebhookEvent.objects.filter(received_at__lt=now - WEBHOOK_EVENT_RETENTION)
    deleted, _ = old.delete()
    return deleted
