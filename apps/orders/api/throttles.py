"""Throttles da criacao publica de pedido: 10/min por IP (`order_create`) e 5/min por
(loja + telefone) (`order_create_phone`). Chave do telefone com hash."""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle

from apps.core.throttles import digest
from apps.customers.api.throttles import submitted_phone_digits


class OrderCreateIpThrottle(SimpleRateThrottle):
    scope = "order_create"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class OrderCreatePhoneThrottle(SimpleRateThrottle):
    scope = "order_create_phone"

    def get_cache_key(self, request: Request, view: Any) -> str | None:
        phone = submitted_phone_digits(request)
        if not phone:
            return None
        ident = digest(str(view.kwargs.get("store_id")), phone)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class OrdersPollThrottle(SimpleRateThrottle):
    """Polling do painel: 40/min por usuario (`orders_poll`)."""

    scope = "orders_poll"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": str(request.user.pk)}
