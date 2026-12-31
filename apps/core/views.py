import logging
from typing import Any

from django.core.cache import cache
from django.db import connection
from django.http import HttpRequest, HttpResponseBase, JsonResponse
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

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


HEALTHZ_JOBS_CACHE_KEY = "healthz_jobs"
HEALTHZ_JOBS_CACHE_SECONDS = 30


class HealthzJobsThrottle(SimpleRateThrottle):
    """Rota publica e sem token: 60/min por IP (`healthz`)."""

    scope = "healthz"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


def _jobs_payload() -> tuple[dict[str, Any], int]:
    from apps.core.scheduler import jobs_health

    health = jobs_health()
    jobs = {
        name: {
            "healthy": item["healthy"],
            "degraded": item["degraded"],
            "lastSuccessAt": item["last_success_at"],
            "lastStatus": item["last_status"],
            "lastRunKey": item["last_run_key"],
        }
        for name, item in health.items()
    }
    if not all(item["healthy"] for item in health.values()):
        return {"status": "stale", "jobs": jobs}, 503
    if any(item["degraded"] for item in health.values()):
        return {"status": "degraded", "jobs": jobs}, 200
    return {"status": "ok", "jobs": jobs}, 200


@extend_schema(exclude=True)
class HealthzJobsView(APIView):
    """Saude do cron: ultima execucao bem-sucedida de cada job agendado.

    503 (`stale`) se algum job esta atrasado (o de 5 em 5 min sem sucesso ha 15 min; o diario sem
    sucesso do dia depois da hora agendada + 1 h) ou se o banco nao responde. 200 `degraded` se o
    ultimo sucesso de algum job foi `partial` (parte dos itens falhou). Resultado em cache por 30 s
    e throttle de 60/min por IP. Sem dados sensiveis.
    """

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [HealthzJobsThrottle]

    def get(self, request: Request) -> HttpResponseBase:
        cached = cache.get(HEALTHZ_JOBS_CACHE_KEY)
        if cached is None:
            try:
                cached = _jobs_payload()
            except Exception:
                logger.exception("healthz_jobs: banco indisponivel")
                return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
            cache.set(HEALTHZ_JOBS_CACHE_KEY, cached, HEALTHZ_JOBS_CACHE_SECONDS)
        body, status_code = cached
        return JsonResponse(body, status=status_code)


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
