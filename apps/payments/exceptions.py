"""Erros de pagamento/webhook: `{ok: false, code, message}`. Mensagens do backend anterior,
exceto as que vazavam detalhes internos (erro do SDK, nome de colecao)."""

from __future__ import annotations

from rest_framework import status

from apps.core.exceptions import DomainError

SERVICE_UNAVAILABLE_MESSAGE = "Serviço indisponível."


class PaymentError(DomainError):
    def __init__(
        self, code: str, message: str, *, status_code: int = status.HTTP_409_CONFLICT
    ) -> None:
        super().__init__(code, message, status_code=status_code)


class InvoiceNotFoundError(PaymentError):
    def __init__(self) -> None:
        super().__init__("NOT_FOUND", "Fatura não encontrada.", status_code=404)


class PaymentServiceUnavailableError(PaymentError):
    def __init__(self) -> None:
        super().__init__("SERVICE_UNAVAILABLE", SERVICE_UNAVAILABLE_MESSAGE, status_code=503)


class WebhookSignatureError(PaymentError):
    def __init__(self) -> None:
        super().__init__("INVALID_SIGNATURE", "Assinatura inválida.", status_code=403)


class WebhookProcessingError(PaymentError):
    def __init__(self) -> None:
        super().__init__(
            "WEBHOOK_FAILED", "Erro ao processar webhook do Mercado Pago.", status_code=500
        )
