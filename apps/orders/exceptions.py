"""Erros do pedido publico: `{ok: false, code, error, ...extra}` (o campo e `error`, contrato
legado do front). Mensagens e codigos portados do backend anterior."""

from __future__ import annotations

from typing import Any

from rest_framework import status

from apps.core.exceptions import DomainError


class OrderError(DomainError):
    """Base: `code` ORDER_INVALID e 400 por padrao."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "ORDER_INVALID",
        status_code: int = status.HTTP_400_BAD_REQUEST,
        **extra: Any,
    ) -> None:
        super().__init__(code, message, status_code=status_code, message_key="error", **extra)


class OrderInvalidError(OrderError):
    pass


class OrderConflictError(OrderError):
    """clientRequestId ja usado por outro cliente; o `code` continua ORDER_INVALID."""

    def __init__(self, message: str = "clientRequestId já utilizado.") -> None:
        super().__init__(message, status_code=status.HTTP_409_CONFLICT)


class OrderFingerprintConflictError(OrderConflictError):
    """Mesmo clientRequestId e mesmo cliente, mas conteudo do pedido diferente."""

    def __init__(self) -> None:
        super().__init__("clientRequestId reutilizado com outro conteúdo.")


class OrderAlreadyDeletedError(OrderError):
    """Reenvio de um `clientRequestId` cujo pedido o lojista ja removeu."""

    def __init__(self) -> None:
        super().__init__(
            "Este pedido foi removido pela loja. Gere um novo pedido.",
            code="ORDER_ALREADY_DELETED",
            status_code=status.HTTP_409_CONFLICT,
        )


class PaymentMethodUnavailableError(OrderError):
    def __init__(self, payment_method: str, accepted_payment_methods: list[str]) -> None:
        super().__init__(
            "Forma de pagamento não aceita por esta loja.",
            code="PAYMENT_METHOD_UNAVAILABLE",
            payment_method=payment_method,
            accepted_payment_methods=accepted_payment_methods,
        )


class CategoryUnavailableError(OrderError):
    def __init__(self, product_id: str, category_id: str, category_name: str | None = None) -> None:
        message = (
            f'A categoria "{category_name}" não está disponível no momento.'
            if category_name
            else "Item indisponível no momento."
        )
        super().__init__(
            message, code="CATEGORY_UNAVAILABLE", product_id=product_id, category_id=category_id
        )


class StoreClosedError(OrderError):
    def __init__(self) -> None:
        super().__init__("A loja está fechada no momento.", code="STORE_CLOSED")


class StoreBlockedError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "Loja indisponível no momento.",
            code="STORE_BLOCKED",
            status_code=status.HTTP_403_FORBIDDEN,
        )


class PriceChangedError(OrderError):
    def __init__(self, total: int) -> None:
        super().__init__(
            "Os preços foram atualizados. Revise o carrinho.",
            code="PRICE_CHANGED",
            status_code=status.HTTP_409_CONFLICT,
            total=total,
        )
