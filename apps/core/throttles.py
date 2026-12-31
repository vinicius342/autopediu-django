"""Pecas compartilhadas dos throttles (chaves por hash, avaliacao em ordem)."""

from __future__ import annotations

import hashlib
import hmac

from django.conf import settings
from rest_framework.request import Request


class FailFastThrottleMixin:
    """Avalia os throttles NA ORDEM e para no primeiro que bloqueia (o DRF avalia todos).
    Assim, quem ja foi barrado por IP nao grava linhas por telefone/e-mail no cache."""

    def check_throttles(self, request: Request) -> None:
        for throttle in self.get_throttles():  # type: ignore[attr-defined]
            if not throttle.allow_request(request, self):
                self.throttled(request, throttle.wait())  # type: ignore[attr-defined]


def digest(*parts: str) -> str:
    """HMAC-SHA256 curto das partes, com a SECRET_KEY como sal: nenhum dado pessoal em claro na
    chave do cache e a chave nao e reversivel por dicionario (telefone/e-mail) sem o segredo."""
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, "|".join(parts).encode(), hashlib.sha256).hexdigest()[:32]
