"""Processamento do webhook do Mercado Pago (porte de `mercadoPagoWebhook.ts`).

Regras:
- sem signing secret: 503; assinatura ausente/invalida/expirada: 403 (nada consultado);
- o corpo NUNCA aprova nada: o pagamento e sempre consultado na API do MP e conferido contra a
  fatura (loja, valor e moeda) antes de qualquer mudanca;
- dedupe/replay: a mesma notificacao assinada (`x-request-id` + `data.id`) e processada uma vez
  (constraint `uq_mp_webhook_signed_event`); uma que falhou (MP fora do ar) pode ser reprocessada;
- toda requisicao com assinatura valida vira um `MpWebhookEvent` (auditoria, retencao de 90
  dias), sem segredos; as recusadas viram uma linha por janela de 5 min + contagem no cache.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceStatus
from apps.payments import selectors
from apps.payments.exceptions import (
    PaymentServiceUnavailableError,
    WebhookProcessingError,
    WebhookSignatureError,
)
from apps.payments.mercadopago import signature
from apps.payments.mercadopago.client import (
    MercadoPagoClient,
    MercadoPagoError,
    MercadoPagoNotFoundError,
)
from apps.payments.models import MpWebhookEvent

logger = logging.getLogger(__name__)

FIELD_LIMIT = 64
# Uma notificacao "em processamento" ha mais que isso (processo morto) pode ser retomada.
CLAIM_TIMEOUT = dt.timedelta(minutes=2)
CURRENCY = "BRL"
# Requisicoes recusadas (assinatura invalida, sem segredo): uma linha de evento por janela e log
# amostrado (1a, 2a, 4a, 8a... da janela), em vez de uma linha por requisicao.
REJECTION_WINDOW_SECONDS = 300
# Espera maxima pelo lock da fatura (ex.: geracao de Pix na fase de gravacao): falha vira 500 e o
# MP reenvia, em vez de segurar o worker.
INVOICE_LOCK_TIMEOUT = "5s"


class Result:
    MISSING_SECRET = "missing_secret"  # noqa: S105 (nome de resultado, nao e segredo)
    INVALID_SIGNATURE = "invalid_signature"
    NO_DATA_ID = "no_data_id"
    PROCESSING = "processing"
    IGNORED_TYPE = "ignored_type"
    INVALID_DATA_ID = "invalid_data_id"
    MP_ERROR = "mp_error"
    PAYMENT_NOT_FOUND = "payment_not_found"
    NO_INVOICE = "no_invoice"
    INVOICE_NOT_FOUND = "invoice_not_found"
    STORE_MISMATCH = "store_mismatch"
    AMOUNT_MISMATCH = "amount_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"
    STALE = "stale"
    ALREADY_PAID = "already_paid"
    APPROVED = "approved"
    REJECTED = "rejected"
    UPDATED = "updated"
    ERROR = "error"


@dataclass(frozen=True)
class WebhookRequest:
    query: Mapping[str, str]
    body: bytes
    signature_header: str
    request_id: str


@dataclass(frozen=True)
class WebhookOutcome:
    processed: bool
    message: str | None = None
    invoice_id: uuid.UUID | None = None
    payment_id: str | None = None


# --- Leitura da requisicao --------------------------------------------------------------------


def _parse_body(raw: bytes) -> dict[str, Any]:
    """Objeto JSON do corpo; aceita JSON dentro de string (como o backend anterior)."""
    try:
        value: Any = json.loads(raw.decode("utf-8"))
        if isinstance(value, str):
            value = json.loads(value)
    except (ValueError, UnicodeDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _scalar(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, str | int):
        return ""
    return str(value).strip()


def extract_data_id(query: Mapping[str, str], body: dict[str, Any]) -> str:
    """Fonte unica do data.id (assinatura e processamento): query, depois corpo."""
    from_query = (query.get("data.id") or "").strip()
    if from_query:
        return from_query
    data = body.get("data")
    from_data = _scalar(data.get("id")) if isinstance(data, dict) else ""
    return from_data or _scalar(body.get("id"))


def _notification_type(query: Mapping[str, str], body: dict[str, Any]) -> str:
    for value in (query.get("type"), query.get("topic"), body.get("type"), body.get("topic")):
        text = _scalar(value)
        if text:
            return text
    return ""


# --- Registro de eventos -----------------------------------------------------------------------


def _log_event(request_id: str, data_id: str, *, signature_ok: bool, result: str) -> None:
    MpWebhookEvent.objects.create(
        request_id=request_id[:FIELD_LIMIT],
        data_id=data_id[:FIELD_LIMIT],
        signature_ok=signature_ok,
        processed=False,
        result=result,
    )


def _record_rejection(request_id: str, data_id: str, result: str) -> int:
    """Conta a recusa na janela atual (cache); grava UMA linha de evento por janela e loga com
    amostragem. Devolve a contagem aproximada na janela (DatabaseCache.incr nao e atomico)."""
    bucket = int(time.time()) // REJECTION_WINDOW_SECONDS
    key = f"mp_webhook_rejected:{result}:{bucket}"
    cache.add(key, 0, timeout=REJECTION_WINDOW_SECONDS * 2)
    try:
        count = cache.incr(key)
    except ValueError:  # expirou entre o add e o incr
        cache.set(key, 1, timeout=REJECTION_WINDOW_SECONDS * 2)
        count = 1
    if count == 1:
        _log_event(request_id, data_id, signature_ok=False, result=result)
    if count & (count - 1) == 0:  # potencias de 2
        logger.warning("mp_webhook_rejected", extra={"result": result, "count_in_window": count})
    return count


def _claim_event(request_id: str, data_id: str) -> MpWebhookEvent | None:
    """Reserva a notificacao assinada; None se ja foi (ou esta sendo) processada."""
    fields = {"request_id": request_id[:FIELD_LIMIT], "data_id": data_id[:FIELD_LIMIT]}
    try:
        with transaction.atomic():
            return MpWebhookEvent.objects.create(
                **fields, signature_ok=True, result=Result.PROCESSING
            )
    except IntegrityError:
        pass
    now = timezone.now()
    claimed = (
        MpWebhookEvent.objects.filter(**fields, signature_ok=True, processed=False)
        .filter(~Q(result=Result.PROCESSING) | Q(received_at__lt=now - CLAIM_TIMEOUT))
        .update(result=Result.PROCESSING, received_at=now)
    )
    if not claimed:
        return None
    return MpWebhookEvent.objects.get(**fields, signature_ok=True)


def _finish(
    event: MpWebhookEvent, result: str, *, processed: bool = True, invoice: Invoice | None = None
) -> None:
    MpWebhookEvent.objects.filter(pk=event.pk).update(
        result=result, processed=processed, invoice=invoice
    )


# --- Conferencia e aplicacao do pagamento ---------------------------------------------------


def _metadata(payment: dict[str, Any]) -> dict[str, Any]:
    metadata = payment.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _invoice_reference(payment: dict[str, Any]) -> str:
    metadata = _metadata(payment)
    for value in (
        payment.get("external_reference"),
        metadata.get("invoice_id"),
        metadata.get("invoiceId"),
        metadata.get("billing_invoice_id"),
        metadata.get("billingInvoiceId"),
    ):
        text = _scalar(value)
        if text:
            return text
    return ""


def _parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _parse_datetime(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _amount_cents(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        cents = Decimal(str(value)) * 100
    except InvalidOperation:
        return None
    if not cents.is_finite() or cents != cents.to_integral_value():
        return None
    return int(cents)


def _mismatch(payment: dict[str, Any], invoice: Invoice) -> str | None:
    """O pagamento precisa ser DESTA fatura: loja (metadata), valor e moeda."""
    store_ref = _scalar(_metadata(payment).get("store_id"))
    if store_ref != str(invoice.store_id):
        return Result.STORE_MISMATCH
    if _amount_cents(payment.get("transaction_amount")) != invoice.amount_cents:
        return Result.AMOUNT_MISMATCH
    if _scalar(payment.get("currency_id")) != CURRENCY:
        return Result.CURRENCY_MISMATCH
    return None


def _apply_payment(invoice: Invoice, payment: dict[str, Any], payment_id: str, status: str) -> str:
    invoice.payment_id_mp = payment_id
    invoice.mp_status = status[:32]
    invoice.mp_status_detail = _scalar(payment.get("status_detail"))[:64]
    poi = payment.get("point_of_interaction")
    data = poi.get("transaction_data") if isinstance(poi, dict) else None
    if isinstance(data, dict):
        pix_code = _scalar(data.get("qr_code"))
        qr_code = _scalar(data.get("qr_code_base64"))
        if pix_code:
            invoice.pix_code = pix_code
        if qr_code:
            invoice.qr_code_base64 = qr_code
    expires_at = _parse_datetime(payment.get("date_of_expiration"))
    if expires_at:
        invoice.pix_expires_at = expires_at

    result = Result.UPDATED
    if status == "approved":
        invoice.status = InvoiceStatus.APPROVED
        invoice.paid_at = _parse_datetime(payment.get("date_approved")) or timezone.now()
        result = Result.APPROVED
    elif status in ("rejected", "cancelled"):
        invoice.status = InvoiceStatus.REJECTED
        result = Result.REJECTED
    invoice.save()
    return result


def _process_payment(
    event: MpWebhookEvent, data_id: str, payment: dict[str, Any]
) -> WebhookOutcome:
    reference = _invoice_reference(payment)
    if not reference:
        _finish(event, Result.NO_INVOICE)
        return WebhookOutcome(False, "Payment sem invoiceId.")
    invoice_id = _parse_uuid(reference)
    status = _scalar(payment.get("status"))
    payment_id = _scalar(payment.get("id")) or data_id

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL lock_timeout = '{INVOICE_LOCK_TIMEOUT}'")
        invoice = selectors.lock_invoice(invoice_id) if invoice_id else None
        if invoice is None:
            _finish(event, Result.INVOICE_NOT_FOUND)
            return WebhookOutcome(False, "Fatura não encontrada (ignorada).")

        mismatch = _mismatch(payment, invoice)
        if mismatch or len(payment_id) > 32:
            logger.warning(
                "mp_webhook_payment_mismatch",
                extra={"invoice_id": str(invoice.pk), "reason": mismatch or "payment_id"},
            )
            _finish(event, mismatch or Result.INVALID_DATA_ID, invoice=invoice)
            return WebhookOutcome(False, "Pagamento não confere com a fatura (ignorado).")

        current = invoice.payment_id_mp or ""
        if status != "approved" and (
            invoice.status == InvoiceStatus.APPROVED or (current and current != payment_id)
        ):
            # Pix antigo (substituido) ou notificacao tardia nao sobrescreve a fatura.
            _finish(event, Result.STALE, invoice=invoice)
            return WebhookOutcome(False, "Notificação de pagamento antigo (ignorada).")
        if invoice.status == InvoiceStatus.APPROVED and current and current != payment_id:
            # Segundo Pix pago para a mesma fatura: mantem o primeiro (estorno manual).
            logger.warning(
                "mp_webhook_double_payment",
                extra={"invoice_id": str(invoice.pk), "payment_id": payment_id},
            )
            _finish(event, Result.ALREADY_PAID, invoice=invoice)
            return WebhookOutcome(False, "Fatura já paga por outro pagamento (ignorado).")

        result = _apply_payment(invoice, payment, payment_id, status)
        _finish(event, result, invoice=invoice)
    logger.info(
        "mp_webhook_invoice_updated",
        extra={"invoice_id": str(invoice.pk), "mp_status": status, "result": result},
    )
    return WebhookOutcome(True, invoice_id=invoice.pk, payment_id=payment_id)


# --- Entrada -----------------------------------------------------------------------------------


def handle_webhook(request: WebhookRequest, *, now_ms: int | None = None) -> WebhookOutcome:
    secret = settings.MERCADOPAGO_WEBHOOK_SECRET
    request_id = request.request_id.strip()
    body = _parse_body(request.body)
    data_id = extract_data_id(request.query, body)

    if not secret:
        if _record_rejection(request_id, data_id, Result.MISSING_SECRET) == 1:
            logger.error("mp_webhook_missing_secret")
        raise PaymentServiceUnavailableError()

    if not signature.verify_signature(
        secret=secret,
        signature_header=request.signature_header.strip(),
        request_id=request_id,
        data_id=data_id,
        now_ms=now_ms,
        tolerance_ms=settings.MERCADOPAGO_WEBHOOK_TOLERANCE_SECONDS * 1000,
    ):
        # Nunca loga a assinatura recebida nem a esperada.
        _record_rejection(request_id, data_id, Result.INVALID_SIGNATURE)
        raise WebhookSignatureError()

    if not data_id:
        _log_event(request_id, data_id, signature_ok=True, result=Result.NO_DATA_ID)
        return WebhookOutcome(False, "Sem payment id (ignorado).")

    event = _claim_event(request_id, data_id)
    if event is None:
        return WebhookOutcome(False, "Notificação já recebida (ignorada).")

    notification_type = _notification_type(request.query, body)
    if notification_type and notification_type != "payment":
        _finish(event, Result.IGNORED_TYPE)
        return WebhookOutcome(False, "Tipo de notificação ignorado.")
    if len(data_id) > FIELD_LIMIT:
        _finish(event, Result.INVALID_DATA_ID)
        return WebhookOutcome(False, "Sem payment id (ignorado).")

    try:
        payment = MercadoPagoClient().get_payment(data_id)
    except MercadoPagoNotFoundError:
        _finish(event, Result.PAYMENT_NOT_FOUND)
        return WebhookOutcome(False, "Pagamento não encontrado (ignorado).")
    except MercadoPagoError:
        # Nao processado: a retentativa do MP (mesmo request-id) pode retomar.
        logger.exception("mp_webhook_payment_fetch_failed")
        _finish(event, Result.MP_ERROR, processed=False)
        raise WebhookProcessingError() from None

    try:
        return _process_payment(event, data_id, payment)
    except Exception:
        logger.exception("mp_webhook_processing_failed")
        _finish(event, Result.ERROR, processed=False)
        raise WebhookProcessingError() from None
