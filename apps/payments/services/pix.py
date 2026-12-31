"""Criacao de Pix para uma fatura (porte de `createPixForBillingInvoice`).

Mudancas em relacao ao backend anterior: valor em centavos convertido uma unica vez para reais
(2 casas); `notification_url` do ambiente, nunca do front (D16); e-mail do pagador = usuario
logado, com override opcional validado (D12); um Pix ainda valido e reaproveitado em vez de
criar outro a cada clique.

Tres fases, para nenhuma transacao/lock ficar aberto durante o HTTP ao MP (que pode levar ~22 s
e travaria webhook, expiracao de Pix e conexoes do banco):
1. transacao curta: trava a fatura, valida e le o que o pagamento precisa (ou devolve o Pix
   ainda valido);
2. chamada ao MP FORA de qualquer transacao;
3. transacao curta: trava de novo e grava so se a fatura continua elegivel. Se foi aprovada
   no meio, nada e sobrescrito (409); se outro clique gravou um Pix valido no meio, devolve
   esse. O Pix criado e nao gravado ("orfao") simplesmente expira no MP.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from dataclasses import dataclass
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
    MercadoPagoRejectedError,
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


@dataclass(frozen=True)
class PixResult:
    invoice: Invoice
    created: bool  # False = Pix ainda valido reaproveitado


def _valid_pix(invoice: Invoice, now: dt.datetime) -> bool:
    """Pix pendente que ainda vale por pelo menos `PIX_REUSE_MIN_REMAINING_MINUTES`."""
    margin = dt.timedelta(minutes=settings.PIX_REUSE_MIN_REMAINING_MINUTES)
    return bool(
        invoice.status == InvoiceStatus.PENDING
        and invoice.payment_id_mp
        and invoice.pix_code
        and invoice.pix_expires_at
        and invoice.pix_expires_at > now + margin
    )


def _check_eligible(invoice: Invoice | None) -> Invoice:
    if invoice is None:
        raise InvoiceNotFoundError()
    if invoice.status == InvoiceStatus.APPROVED:
        raise PaymentError("INVOICE_ALREADY_PAID", "Fatura já está paga.")
    if invoice.amount_cents <= 0:
        raise PaymentError("INVOICE_INVALID_AMOUNT", "Valor da fatura inválido.")
    return invoice


def _parse_create_response(result: dict[str, Any], invoice_id: uuid.UUID) -> dict[str, str]:
    payment_id = str(result.get("id") or "").strip()
    poi = result.get("point_of_interaction")
    data = poi.get("transaction_data") if isinstance(poi, dict) else None
    data = data if isinstance(data, dict) else {}
    pix_code = str(data.get("qr_code") or "").strip()
    if not payment_id or not pix_code or len(payment_id) > 32:
        logger.error(
            "create_pix_incomplete_response",
            extra={
                "invoice_id": str(invoice_id),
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
    return {
        "payment_id_mp": payment_id,
        "pix_code": pix_code,
        "qr_code_base64": str(data.get("qr_code_base64") or "").strip(),
        "mp_status": str(result.get("status") or "")[:32],
        "mp_status_detail": str(result.get("status_detail") or "")[:64],
    }


def create_pix_for_invoice(
    store: Store,
    invoice_id: uuid.UUID,
    *,
    payer_email: str,
    now: dt.datetime | None = None,
) -> PixResult:
    """Devolve o Pix pendente ainda valido da fatura ou cria um novo no MP e o vincula."""
    try:
        client = MercadoPagoClient()
    except MercadoPagoNotConfiguredError:
        logger.error("create_pix_not_configured")
        raise PaymentServiceUnavailableError() from None

    # Fase 1: transacao curta (trava, valida, le).
    now = now or timezone.now()
    with transaction.atomic():
        invoice = _check_eligible(selectors.lock_store_invoice(store, invoice_id))
        if _valid_pix(invoice, now):
            return PixResult(invoice, created=False)
        expires_at = now + dt.timedelta(minutes=settings.PIX_EXPIRATION_MINUTES)
        body = _build_payment_body(invoice, payer_email, expires_at)

    # Fase 2: HTTP ao MP sem transacao nem lock.
    idempotency_key = f"billing-invoice-{invoice_id}-{uuid.uuid4()}"
    try:
        result = client.create_payment(body, idempotency_key=idempotency_key)
    except MercadoPagoRejectedError:
        raise PaymentError(
            "MP_REJECTED",
            "O Mercado Pago recusou a criação do pagamento Pix.",
            status_code=BAD_GATEWAY,
        ) from None
    except MercadoPagoError:
        logger.exception("create_pix_failed", extra={"invoice_id": str(invoice_id)})
        raise PaymentError(
            "MP_UNAVAILABLE",
            "Não foi possível criar o pagamento Pix. Tente novamente.",
            status_code=BAD_GATEWAY,
        ) from None
    fields = _parse_create_response(result, invoice_id)

    # Fase 3: transacao curta; grava so se a fatura continua elegivel.
    with transaction.atomic():
        current = selectors.lock_store_invoice(store, invoice_id)
        if current is not None and current.status == InvoiceStatus.APPROVED:
            # Aprovada durante a chamada: nao sobrescreve; o Pix novo expira sozinho no MP.
            logger.info("create_pix_orphan_paid", extra={"invoice_id": str(invoice_id)})
        invoice = _check_eligible(current)
        if _valid_pix(invoice, timezone.now()):
            # Outro clique gravou um Pix valido enquanto este era criado: fica o dele.
            logger.info("create_pix_orphan_concurrent", extra={"invoice_id": str(invoice_id)})
            return PixResult(invoice, created=False)
        for name, value in fields.items():
            setattr(invoice, name, value)
        invoice.pix_expires_at = expires_at
        invoice.status = InvoiceStatus.PENDING
        invoice.paid_at = None
        invoice.save(update_fields=[*fields, "pix_expires_at", "status", "paid_at", "updated_at"])
    logger.info("create_pix_ok", extra={"invoice_id": str(invoice_id)})
    return PixResult(invoice, created=True)
