"""Throttles das rotas publicas de cliente (taxas em `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`).

- `customer_lookup`: 20/min por IP e 10/min por (loja + telefone);
- `customer_write`: 10/min por IP (criar/alterar cliente e endereco).

A chave por telefone usa hash (nenhum telefone em claro no cache).
"""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle

from apps.core.throttles import digest
from apps.customers.services.phone import digits_only


def submitted_phone_digits(request: Request) -> str:
    """Digitos do `phoneNumber` enviado ("" se ausente ou nao for texto)."""
    data = request.data
    return digits_only(data.get("phone_number") if hasattr(data, "get") else None)


class CustomerLookupIpThrottle(SimpleRateThrottle):
    scope = "customer_lookup"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class CustomerLookupPhoneThrottle(SimpleRateThrottle):
    scope = "customer_lookup_phone"

    def get_cache_key(self, request: Request, view: Any) -> str | None:
        phone = submitted_phone_digits(request)
        if not phone:
            return None  # sem telefone nao ha o que contar (o IP ja e limitado)
        ident = digest(str(view.kwargs.get("store_id")), phone)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class CustomerWriteThrottle(SimpleRateThrottle):
    scope = "customer_write"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
