"""Erros do billing: `{ok: false, code, message}`. Mensagens portadas do backend anterior."""

from __future__ import annotations

from rest_framework import status

from apps.core.exceptions import DomainError


class BillingError(DomainError):
    def __init__(
        self, code: str, message: str, *, status_code: int = status.HTTP_409_CONFLICT
    ) -> None:
        super().__init__(code, message, status_code=status_code)


class SubscriptionNotFoundError(BillingError):
    def __init__(self, message: str = "Billing não encontrado para o restaurante.") -> None:
        super().__init__("NOT_FOUND", message, status_code=status.HTTP_404_NOT_FOUND)
