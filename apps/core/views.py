import logging

from django.db import connection
from django.http import HttpRequest, JsonResponse

logger = logging.getLogger(__name__)


def healthz(request: HttpRequest) -> JsonResponse:
    """Liveness + banco. 200 se o DB responde, 503 caso contrario."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        logger.exception("healthz: banco indisponivel")
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})


def healthz_jobs(request: HttpRequest) -> JsonResponse:
    """Stub: na F4 reportara a ultima execucao OK de cada job (503 se atrasado)."""
    return JsonResponse({"status": "ok", "jobs": {}})


def not_found(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    return JsonResponse(
        {"ok": False, "code": "NOT_FOUND", "message": "Recurso não encontrado."}, status=404
    )


def server_error(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        {"ok": False, "code": "INTERNAL_ERROR", "message": "Erro interno do servidor."},
        status=500,
    )


def bad_request(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    return JsonResponse(
        {"ok": False, "code": "BAD_REQUEST", "message": "Requisição inválida."}, status=400
    )


def permission_denied(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    return JsonResponse({"ok": False, "code": "FORBIDDEN", "message": "Acesso negado."}, status=403)
