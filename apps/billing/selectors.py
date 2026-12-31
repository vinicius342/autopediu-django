from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import QuerySet
from django.utils import timezone

from apps.stores.models import Store

from .models import Invoice, InvoiceStatus, Subscription


def is_store_blocked(store: Store, now: datetime | None = None) -> bool:
    """Loja bloqueada = fatura `pending`/`rejected` com `due_date` anterior a `now - N dias`.

    N = `BILLING_BLOCK_THRESHOLD_DAYS` (15). Limite estrito: vencida ha exatamente N dias
    ainda NAO bloqueia. Calculado na leitura (D6); nao ha coluna nem job.
    """
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.BILLING_BLOCK_THRESHOLD_DAYS)
    return Invoice.objects.filter(
        store=store,
        status__in=[InvoiceStatus.PENDING, InvoiceStatus.REJECTED],
        due_date__lt=cutoff,
    ).exists()


def get_subscription(store: Store) -> Subscription | None:
    return Subscription.objects.filter(store=store).first()


def store_invoices(store: Store) -> QuerySet[Invoice]:
    return Invoice.objects.filter(store=store)


def list_invoices(store: Store, status: str | None = None) -> QuerySet[Invoice]:
    """Faturas da loja, mais recentes primeiro (filtro opcional por status)."""
    queryset = store_invoices(store)
    if status:
        queryset = queryset.filter(status=status)
    return queryset.order_by("-created_at", "-id")
