from __future__ import annotations

from datetime import datetime

from django.utils import timezone

from apps.stores.models import Store

from .availability import OpeningRange, PauseRange, is_accepting_orders


def is_store_open_now(store: Store, now: datetime | None = None) -> bool:
    """A loja esta aberta e sem pausa agora? (horarios + `closed_for_today_until` + pausas).

    Nao considera bloqueio de cobranca (`billing.selectors.is_store_blocked`): o service de
    pedido aplica as duas regras, com STORE_BLOCKED vencendo STORE_CLOSED.
    """
    now = now or timezone.now()
    hours = [
        OpeningRange(h.day_of_week, h.start_time, h.end_time) for h in store.opening_hours.all()
    ]
    pauses = [
        PauseRange(p.start_date, p.start_time, p.end_date, p.end_time)
        for p in store.scheduled_pauses.all()
    ]
    return is_accepting_orders(hours, pauses, now, store.closed_for_today_until)
