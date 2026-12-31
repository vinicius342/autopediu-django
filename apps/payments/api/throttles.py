from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle


class PixCreateThrottle(SimpleRateThrottle):
    """Cada chamada cria um pagamento no MP: 10/min por usuario (`pix_create`)."""

    scope = "pix_create"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": str(request.user.pk)}


class MercadoPagoWebhookThrottle(SimpleRateThrottle):
    """Webhook publico: 120/min por IP (`mp_webhook`), antes de verificar a assinatura."""

    scope = "mp_webhook"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
