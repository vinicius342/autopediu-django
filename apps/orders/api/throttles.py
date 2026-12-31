"""Throttles da criacao publica de pedido: 10/min por IP (`order_create`) e 5/min por
(loja + cliente) (`order_create_phone`). Chave do cliente com HMAC."""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle

from apps.core.throttles import digest
from apps.orders.services.parsing import parse_uuid


class OrderCreateIpThrottle(SimpleRateThrottle):
    scope = "order_create"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class OrderCreatePhoneThrottle(SimpleRateThrottle):
    scope = "order_create_phone"

    def get_cache_key(self, request: Request, view: Any) -> str | None:
        data = request.data
        customer_id = parse_uuid(data.get("customer_id") if hasattr(data, "get") else None)
        if customer_id is None:
            return None  # sem cliente valido o pedido e recusado (400) antes de gravar algo
        ident = digest(str(view.kwargs.get("store_id")), str(customer_id))
        return self.cache_format % {"scope": self.scope, "ident": ident}


class OrdersPollThrottle(SimpleRateThrottle):
    """Polling do painel: 120/min por usuario (`orders_poll`)."""

    scope = "orders_poll"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": str(request.user.pk)}
