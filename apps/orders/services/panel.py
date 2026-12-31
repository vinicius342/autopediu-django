"""Operacoes do painel do lojista sobre pedidos: janela de listagem, feed de polling, PATCH
e remocao (soft delete).

Alteracoes usam `OrderQuerySet.touch_update()` (um UPDATE atomico que tambem renova
`updated_at`), para o feed `(loja, updated_at)` enxergar a mudanca. D9: transicoes de status livres.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.orders import selectors
from apps.orders.models import Order
from apps.stores.models import Store
from apps.stores.services.availability import to_store_time

MAX_WINDOW_DAYS = 366


@dataclass(frozen=True)
class OrderChanges:
    orders: list[Order]
    deleted_ids: list[UUID]
    cursor: str


def store_today(now: datetime | None = None) -> date:
    return to_store_time(now or timezone.now()).date()


def list_orders(store: Store, first_day: date | None, last_day: date | None) -> list[Order]:
    """Pedidos do periodo (padrao: hoje no fuso da loja; janela maxima de 366 dias)."""
    today = store_today()
    first = first_day or last_day or today
    last = last_day or max(first, today)
    if first > last:
        raise ValidationError({"from": ["A data inicial é posterior à final."]})
    if (last - first).days + 1 > MAX_WINDOW_DAYS:
        raise ValidationError({"to": [f"O período máximo é de {MAX_WINDOW_DAYS} dias."]})
    return list(selectors.store_orders_between(store, first, last))


def format_cursor(instant: datetime) -> str:
    """ISO 8601 em UTC com `Z` (sem `+`, seguro em query string)."""
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def order_changes(store: Store, since: datetime | None) -> OrderChanges:
    """Feed de polling. Sem `since`: pedidos de hoje. Com `since`: criados/alterados desde o
    cursor (com sobreposicao de 5 s) e ids removidos. O novo cursor e lido ANTES das consultas."""
    cursor = timezone.now()
    if since is None:
        orders = list_orders(store, None, None)
        deleted: list[UUID] = []
    else:
        orders = list(selectors.store_orders_changed_since(store, since))
        deleted = selectors.store_deleted_order_ids_since(store, since)
    return OrderChanges(orders, deleted, format_cursor(cursor))


def update_order(store: Store, order_id: UUID, changes: dict[str, Any]) -> Order:
    """PATCH (status/production/delivery); pedido de outra loja ou removido = 404."""
    updated = Order.objects.filter(pk=order_id, store=store, deleted_at__isnull=True).touch_update(
        **changes
    )
    if not updated:
        raise NotFound("Pedido não encontrado.")
    return selectors.get_order(order_id)


def delete_order(store: Store, order_id: UUID) -> None:
    """Soft delete: some das listas e entra em `deletedIds` do feed."""
    removed = Order.objects.filter(pk=order_id, store=store, deleted_at__isnull=True).touch_update(
        deleted_at=timezone.now()
    )
    if not removed:
        raise NotFound("Pedido não encontrado.")


__all__ = [
    "MAX_WINDOW_DAYS",
    "OrderChanges",
    "delete_order",
    "format_cursor",
    "list_orders",
    "order_changes",
    "store_today",
    "update_order",
]
