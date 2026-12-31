import math
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import set_rollback

INVALID_SESSION_MESSAGE = "Sessão inválida ou expirada. Faça login novamente."
PARSE_ERROR_MESSAGE = "Corpo da requisição malformado."
RATE_LIMITED_MESSAGE = "Muitas requisições. Tente novamente em instantes."


class DomainError(exceptions.APIException):
    """Erro de dominio: {ok:false, code, <message_key>: mensagem, ...extra}.

    `message_key` e "message" (padrao) ou "error" (pedido publico, contrato legado).
    """

    status_code: int = status.HTTP_400_BAD_REQUEST
    default_code = "DOMAIN_ERROR"

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        message_key: str = "message",
        **extra: Any,
    ) -> None:
        super().__init__(detail=message, code=code)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.message_key = message_key
        self.extra = extra


def _retry_after(exc: exceptions.Throttled) -> int:
    wait: float | None = getattr(exc, "wait", None)
    return math.ceil(wait) if wait else 60


def _first_message(detail: Any) -> str:
    if isinstance(detail, dict):
        for value in detail.values():
            return _first_message(value)
    elif isinstance(detail, list | tuple):
        for value in detail:
            return _first_message(value)
    return str(detail)


def _plain_errors(detail: Any) -> Any:
    if isinstance(detail, dict):
        return {str(k): _plain_errors(v) for k, v in detail.items()}
    if isinstance(detail, list | tuple):
        return [_plain_errors(v) for v in detail]
    return str(detail)


def _error_body(exc: exceptions.APIException) -> dict[str, Any]:
    if isinstance(exc, DomainError):
        return {"ok": False, "code": exc.code, exc.message_key: exc.message, **exc.extra}
    if isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        return {"ok": False, "message": INVALID_SESSION_MESSAGE}
    if isinstance(exc, exceptions.Throttled):
        retry_after = _retry_after(exc)
        return {
            "ok": False,
            "code": "RATE_LIMITED",
            "message": RATE_LIMITED_MESSAGE,
            "retry_after": retry_after,
        }
    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail
        errors = _plain_errors(detail)
        if not isinstance(errors, dict):
            errors = {"non_field_errors": errors if isinstance(errors, list) else [errors]}
        return {
            "ok": False,
            "code": "VALIDATION_ERROR",
            "message": _first_message(detail),
            "errors": errors,
        }
    if isinstance(exc, exceptions.ParseError):
        return {"ok": False, "code": "PARSE_ERROR", "message": PARSE_ERROR_MESSAGE}
    code = exc.get_codes()
    if not isinstance(code, str):
        code = exc.default_code
    return {"ok": False, "code": str(code).upper(), "message": _first_message(exc.detail)}


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """Converte excecoes da API no envelope de erro. Excecoes inesperadas seguem para o Django
    (handler500 devolve JSON; o Sentry/log ainda as enxerga)."""
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    if not isinstance(exc, exceptions.APIException):
        return None

    headers: dict[str, str] = {}
    if isinstance(exc, exceptions.Throttled):
        headers["Retry-After"] = str(_retry_after(exc))
    elif isinstance(exc, DomainError) and isinstance(exc.extra.get("retry_after"), int):
        headers["Retry-After"] = str(exc.extra["retry_after"])
    if isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        auth_header = getattr(exc, "auth_header", None)
        if auth_header:
            headers["WWW-Authenticate"] = auth_header

    set_rollback()
    return Response(_error_body(exc), status=exc.status_code, headers=headers)
