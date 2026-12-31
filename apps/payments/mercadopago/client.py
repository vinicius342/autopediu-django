"""Cliente HTTP minimo da API do Mercado Pago (httpx).

- Timeouts explicitos; retry curto (1 nova tentativa) SO em 5xx e erro de transporte/timeout.
  O POST de pagamento e seguro de repetir porque leva `X-Idempotency-Key` (a mesma na retentativa).
- O token vem de `MERCADOPAGO_ACCESS_TOKEN` e nunca e logado; corpos de resposta tambem nao
  (contem e-mail do pagador).
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

BASE_URL = "https://api.mercadopago.com"
# Pior caso aproximado do POST: 2 x (3 s connect + 8 s read) + 0,3 s ~ 22 s, dentro do
# `--timeout 30` do gunicorn. Nenhuma transacao fica aberta durante a chamada (ver services/pix.py).
CREATE_TIMEOUT = httpx.Timeout(8.0, connect=3.0)
GET_TIMEOUT = httpx.Timeout(6.0, connect=3.0)
MAX_ATTEMPTS = 2
RETRY_DELAY_SECONDS = 0.3


class MercadoPagoError(Exception):
    """Falha ao falar com o MP (indisponivel, resposta inesperada ou erro 4xx)."""


class MercadoPagoNotConfiguredError(MercadoPagoError):
    pass


class MercadoPagoRejectedError(MercadoPagoError):
    """4xx: o MP recusou a requisicao (dados/credencial). Repetir igual nao adianta."""

    def __init__(self, message: str, *, status: int) -> None:
        super().__init__(message)
        self.status = status


class MercadoPagoNotFoundError(MercadoPagoRejectedError):
    pass


def _error_summary(response: httpx.Response) -> dict[str, Any]:
    """`error` e os `code` de `cause` do corpo de erro do MP. Nunca a `message`/`description`
    (podem ecoar dados do pagador)."""
    try:
        body = response.json()
    except ValueError:
        return {}
    if not isinstance(body, dict):
        return {}
    causes = body.get("cause")
    codes = (
        [str(c.get("code"))[:16] for c in causes if isinstance(c, dict) and "code" in c][:10]
        if isinstance(causes, list)
        else []
    )
    error = body.get("error")
    return {"mp_error": str(error)[:64] if isinstance(error, str) else "", "mp_causes": codes}


class MercadoPagoClient:
    def __init__(self, access_token: str | None = None) -> None:
        token = settings.MERCADOPAGO_ACCESS_TOKEN if access_token is None else access_token
        if not token:
            raise MercadoPagoNotConfiguredError("MERCADOPAGO_ACCESS_TOKEN nao configurado.")
        self._token = token

    def create_payment(self, body: dict[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/payments",
            json=body,
            headers={"X-Idempotency-Key": idempotency_key},
            timeout=CREATE_TIMEOUT,
        )

    def get_payment(self, payment_id: str) -> dict[str, Any]:
        # quote(safe="") evita path traversal (`../`) e query injection no id vindo do webhook.
        return self._request(
            "GET", f"/v1/payments/{quote(payment_id, safe='')}", timeout=GET_TIMEOUT
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        timeout: httpx.Timeout,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        all_headers = {"Authorization": f"Bearer {self._token}", **(headers or {})}
        url = BASE_URL + path
        response: httpx.Response | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            last = attempt == MAX_ATTEMPTS
            try:
                response = httpx.request(
                    method, url, json=json, headers=all_headers, timeout=timeout
                )
            except httpx.TransportError as exc:  # inclui timeouts
                logger.warning(
                    "mercadopago_transport_error",
                    extra={"method": method, "attempt": attempt, "error": type(exc).__name__},
                )
                if last:
                    raise MercadoPagoError("Mercado Pago indisponivel.") from exc
            else:
                if response.status_code < 500 or last:
                    break
                logger.warning(
                    "mercadopago_server_error",
                    extra={"method": method, "attempt": attempt, "status": response.status_code},
                )
            time.sleep(RETRY_DELAY_SECONDS)

        assert response is not None  # noqa: S101 (o laco sai com resposta ou excecao)
        if response.status_code == 404:
            raise MercadoPagoNotFoundError("Pagamento nao encontrado no Mercado Pago.", status=404)
        if not response.is_success:
            logger.error(
                "mercadopago_request_failed",
                extra={
                    "method": method,
                    "status": response.status_code,
                    **_error_summary(response),
                },
            )
            if response.status_code < 500:
                raise MercadoPagoRejectedError(
                    f"Mercado Pago recusou ({response.status_code}).", status=response.status_code
                )
            raise MercadoPagoError(f"Mercado Pago respondeu {response.status_code}.")
        try:
            payload = response.json()
        except ValueError as exc:
            raise MercadoPagoError("Resposta do Mercado Pago nao e JSON.") from exc
        if not isinstance(payload, dict):
            raise MercadoPagoError("Resposta do Mercado Pago inesperada.")
        return payload
