"""Pecas compartilhadas dos throttles (chaves por hash, avaliacao em ordem)."""

from __future__ import annotations

import hashlib

from rest_framework.request import Request


class FailFastThrottleMixin:
    """Avalia os throttles NA ORDEM e para no primeiro que bloqueia (o DRF avalia todos).
    Assim, quem ja foi barrado por IP nao grava linhas por telefone/e-mail no cache."""

    def check_throttles(self, request: Request) -> None:
        for throttle in self.get_throttles():  # type: ignore[attr-defined]
            if not throttle.allow_request(request, self):
                self.throttled(request, throttle.wait())  # type: ignore[attr-defined]


def digest(*parts: str) -> str:
    """Hash curto das partes (nenhum dado pessoal em claro na chave do cache)."""
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]
