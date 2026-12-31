"""Verificacao da assinatura do webhook do Mercado Pago (funcoes puras, sem I/O).

Header `x-signature: ts=<ts>,v1=<hmac hex>`; manifest documentado pelo MP:
`id:<data.id minusculo>;request-id:<x-request-id>;ts:<ts>;` (partes ausentes sao omitidas).
HMAC-SHA256 com o signing secret, comparado em tempo constante (aceita hex maiusculo).
"""

from __future__ import annotations

import hashlib
import hmac
import time

# Tolerancia padrao do `ts`: 5 min no passado (igual ao backend anterior) e no futuro (relogio
# adiantado do emissor). Configuravel por MERCADOPAGO_WEBHOOK_TOLERANCE_SECONDS.
DEFAULT_TOLERANCE_MS = 5 * 60 * 1000


def parse_signature_header(value: str) -> tuple[str, str] | None:
    ts = v1 = ""
    for part in value.split(","):
        key, sep, raw = part.strip().partition("=")
        key, raw = key.strip(), raw.strip()
        if not sep or not key or not raw:
            continue
        if key == "ts":
            ts = raw
        elif key == "v1":
            v1 = raw
    if not ts or not v1:
        return None
    return ts, v1


def is_timestamp_fresh(
    ts: str, now_ms: int | None = None, tolerance_ms: int = DEFAULT_TOLERANCE_MS
) -> bool:
    """`ts` em milissegundos (formato do MP) ou segundos (valor pequeno), so digitos."""
    if not ts.isascii() or not ts.isdigit():
        return False
    value = int(ts)
    if value <= 0:
        return False
    if value < 10**11:  # segundos
        value *= 1000
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    return -tolerance_ms <= now_ms - value <= tolerance_ms


def build_manifest(data_id: str, request_id: str, ts: str) -> str:
    parts = []
    if data_id:
        parts.append(f"id:{data_id.lower()}")
    if request_id:
        parts.append(f"request-id:{request_id}")
    if ts:
        parts.append(f"ts:{ts}")
    return ";".join(parts) + ";"


def sign(secret: str, manifest: str) -> str:
    return hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()


def verify_signature(
    *,
    secret: str,
    signature_header: str,
    request_id: str,
    data_id: str,
    now_ms: int | None = None,
    tolerance_ms: int = DEFAULT_TOLERANCE_MS,
) -> bool:
    """True so com header e x-request-id presentes, `ts` dentro da tolerancia e HMAC correto."""
    if not secret or not signature_header or not request_id:
        return False
    parsed = parse_signature_header(signature_header)
    if parsed is None:
        return False
    ts, v1 = parsed
    if not is_timestamp_fresh(ts, now_ms, tolerance_ms):
        return False
    expected = sign(secret, build_manifest(data_id, request_id, ts))
    # bytes: compare_digest com str exige ASCII (v1 pode vir com qualquer coisa).
    return hmac.compare_digest(expected.encode(), v1.lower().encode("utf-8", "replace"))
