"""Helpers dos testes do Mercado Pago (nenhuma chamada real a rede: tudo via respx)."""

from __future__ import annotations

import json
import time
from typing import Any

from django.conf import settings

from apps.payments.mercadopago.signature import build_manifest, sign

MP_PAYMENTS = "https://api.mercadopago.com/v1/payments"
WEBHOOK_URL = "/api/v1/webhooks/mercadopago"


def now_ms() -> int:
    return int(time.time() * 1000)


def signature_header(
    data_id: str,
    request_id: str = "req-123",
    ts: str | None = None,
    secret: str | None = None,
) -> str:
    ts = ts if ts is not None else str(now_ms())
    secret = settings.MERCADOPAGO_WEBHOOK_SECRET if secret is None else secret
    return f"ts={ts},v1={sign(secret, build_manifest(data_id, request_id, ts))}"


def mp_payment(invoice: Any, **overrides: Any) -> dict[str, Any]:
    """Pagamento como a API do MP devolve (campos usados pelo webhook)."""
    payment: dict[str, Any] = {
        "id": 123456789,
        "status": "approved",
        "status_detail": "accredited",
        "external_reference": str(invoice.pk),
        "transaction_amount": invoice.amount_cents / 100,
        "currency_id": "BRL",
        "date_approved": "2026-12-30T10:00:00.000-03:00",
        "date_of_expiration": "2026-12-30T10:10:00.000-03:00",
        "metadata": {"invoice_id": str(invoice.pk), "store_id": str(invoice.store_id)},
        "point_of_interaction": {
            "transaction_data": {"qr_code": "00020126-pix-code", "qr_code_base64": "aW1n"}
        },
    }
    payment.update(overrides)
    return payment


def post_webhook(
    client: Any,
    *,
    data_id: str | None = "123456789",
    body: Any = None,
    query: dict[str, str] | None = None,
    signature: str | None = "auto",
    request_id: str | None = "req-123",
    content_type: str = "application/json",
) -> Any:
    if query is None:
        query = {"data.id": data_id, "type": "payment"} if data_id else {}
    if body is None:
        body = {"type": "payment", "data": {"id": data_id}} if data_id else {}
    if signature == "auto":
        signature = signature_header(data_id or "", request_id or "")
    headers: dict[str, str] = {}
    if signature is not None:
        headers["HTTP_X_SIGNATURE"] = signature
    if request_id is not None:
        headers["HTTP_X_REQUEST_ID"] = request_id
    raw = body if isinstance(body, str | bytes) else json.dumps(body)
    return client.post(
        WEBHOOK_URL, data=raw, content_type=content_type, QUERY_STRING=_qs(query), **headers
    )


def _qs(query: dict[str, str]) -> str:
    from urllib.parse import urlencode

    return urlencode(query)
