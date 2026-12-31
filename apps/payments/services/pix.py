"""Criacao de Pix para uma fatura (porte de `createPixForBillingInvoice`).

Mudancas em relacao ao backend anterior: valor em centavos convertido uma unica vez para reais
(2 casas); `notification_url` do ambiente, nunca do front (D16); e-mail do pagador = usuario
logado, com override opcional validado (D12); fatura travada (`select_for_update`) durante a
criacao para dois cliques simultaneos nao sobrescreverem um ao outro.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceStatus
from apps.payments import selectors
from apps.payments.exceptions import (
    InvoiceNotFoundError,
    PaymentError,
    PaymentServiceUnavailableError,
)
from apps.payments.mercadopago.client import (
    MercadoPagoClient,
    MercadoPagoError,
    MercadoPagoNotConfiguredError,
)
from apps.stores.models import Store

logger = logging.getLogger(__name__)

BAD_GATEWAY = 502


def cents_to_amount(cents: int) -> float:
    """Centavos -> reais com 2 casas (o MP espera numero em `transaction_amount`)."""
    return float((Decimal(cents) / 100).quantize(Decimal("0.01")))


def _build_payment_body(
    invoice: Invoice, payer_email: str, expires_at: dt.datetime
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "transaction_amount": cents_to_amount(invoice.amount_cents),
        "description": f"AutoPediu - Fatura {invoice.reference_month}",
        "payment_method_id": "pix",
        "external_reference": str(invoice.pk),
        "date_of_expiration": expires_at.isoformat(timespec="milliseconds"),
        "payer": {"email": payer_email},
        # O MP devolve as chaves de metadata em snake_case; o webhook confere a loja por aqui.
        "metadata": {
            "invoice_id": str(invoice.pk),
            "store_id": str(invoice.store_id),
            "subscription_id": str(invoice.subscription_id),
        },
    }
    if settings.MERCADOPAGO_NOTIFICATION_URL:
        body["notification_url"] = settings.MERCADOPAGO_NOTIFICATION_URL
    return body


def create_pix_for_invoice(
    store: Store,
    invoice_id: uuid.UUID,
    *,
    payer_email: str,
    now: dt.datetime | None = None,
) -> Invoice:
    """Cria um Pix novo (cada chamada gera outro pagamento) e o vincula a fatura."""
    try:
        client = MercadoPagoClient()
    except MercadoPagoNotConfiguredError:
        logger.error("create_pix_not_configured")
        raise PaymentServiceUnavailableError() from None

    with transaction.atomic():
        invoice = selectors.lock_store_invoice(store, invoice_id)
        if invoice is None:
            raise InvoiceNotFoundError()
        if invoice.amount_cents <= 0:
            raise PaymentError("INVOICE_INVALID_AMOUNT", "Valor da fatura inválido.")
        if invoice.status == InvoiceStatus.APPROVED:
            raise PaymentError("INVOICE_ALREADY_PAID", "Fatura já está paga.")

        now = now or timezone.now()
        expires_at = now + dt.timedelta(minutes=settings.PIX_EXPIRATION_MINUTES)
        idempotency_key = f"billing-invoice-{invoice.pk}-{uuid.uuid4()}"
        try:
            result = client.create_payment(
                _build_payment_body(invoice, payer_email, expires_at),
                idempotency_key=idempotency_key,
            )
        except MercadoPagoError:
            logger.exception("create_pix_failed", extra={"invoice_id": str(invoice.pk)})
            raise PaymentError(
                "MP_UNAVAILABLE",
                "Não foi possível criar o pagamento Pix. Tente novamente.",
                status_code=BAD_GATEWAY,
            ) from None

        payment_id = str(result.get("id") or "").strip()
        poi = result.get("point_of_interaction")
        data = poi.get("transaction_data") if isinstance(poi, dict) else None
        data = data if isinstance(data, dict) else {}
        pix_code = str(data.get("qr_code") or "").strip()
        qr_code = str(data.get("qr_code_base64") or "").strip()
        if not payment_id or not pix_code or len(payment_id) > 32:
            logger.error(
                "create_pix_incomplete_response",
                extra={
                    "invoice_id": str(invoice.pk),
                    "has_payment_id": bool(payment_id),
                    "has_pix_code": bool(pix_code),
                    "mp_status": str(result.get("status") or ""),
                },
            )
            raise PaymentError(
                "MP_INVALID_RESPONSE",
                "Mercado Pago não retornou os dados do Pix. Tente novamente.",
                status_code=BAD_GATEWAY,
            )

        invoice.payment_id_mp = payment_id
        invoice.pix_code = pix_code
        invoice.qr_code_base64 = qr_code
        invoice.pix_expires_at = expires_at
        invoice.status = InvoiceStatus.PENDING
        invoice.paid_at = None
        invoice.mp_status = str(result.get("status") or "")[:32]
        invoice.mp_status_detail = str(result.get("status_detail") or "")[:64]
        invoice.save(
            update_fields=[
                "payment_id_mp",
                "pix_code",
                "qr_code_base64",
                "pix_expires_at",
                "status",
                "paid_at",
                "mp_status",
                "mp_status_detail",
                "updated_at",
            ]
        )
    logger.info("create_pix_ok", extra={"invoice_id": str(invoice.pk)})
    return invoice
