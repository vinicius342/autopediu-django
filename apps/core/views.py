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
    """Saude do cron: ultima execucao `ok` de cada job agendado.

    503 se algum job esta atrasado (o de 5 em 5 min sem `ok` ha 15 min; o diario sem `ok` do dia
    depois da hora agendada + 1 h) ou se o banco nao responde. Sem dados sensiveis.
    """
    from apps.core.scheduler import jobs_health

    try:
        health = jobs_health()
    except Exception:
        logger.exception("healthz_jobs: banco indisponivel")
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    jobs = {
        name: {
            "healthy": item["healthy"],
            "lastSuccessAt": item["last_success_at"],
            "lastStatus": item["last_status"],
            "lastRunKey": item["last_run_key"],
        }
        for name, item in health.items()
    }
    healthy = all(item["healthy"] for item in health.values())
    return JsonResponse(
        {"status": "ok" if healthy else "stale", "jobs": jobs}, status=200 if healthy else 503
    )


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
