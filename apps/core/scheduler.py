"""Despacho dos jobs agendados (D13): um unico servico cron na Railway, a cada 5 min, roda
`python manage.py run_scheduled_jobs`.

1. `pg_try_advisory_lock` de id fixo: se outra execucao (cron atrasado ou manual) segura o
   lock, sai sem fazer nada;
2. jobs `every_run` rodam sempre (chave = minuto UTC);
3. jobs `daily` rodam se a hora local (America/Sao_Paulo) >= `BILLING_DAILY_JOB_HOUR` e ainda nao
   ha `JobRun` `ok` para (job, data local): catch-up automatico se uma execucao falhou ou a
   plataforma ficou fora;
4. cada execucao fica em `core_job_run` (inicio, fim, status, estatisticas). Erro num job nao
   impede os outros; o comando sai com codigo != 0 se algum falhou.

Status: `ok`; `partial` = terminou mas parte dos itens falhou (`stats["errors"] > 0`, ex.: uma loja
no ciclo diario). `partial` conta como feito e NAO e retentado no mesmo dia (as lojas com falha
voltam a ser tentadas no dia seguinte, pois o ciclo delas nao avancou). `error` = o job inteiro
falhou (excecao): retentado nas execucoes seguintes ate `MAX_ATTEMPTS` por chave; depois, desiste
ate a proxima chave (dia seguinte) e o /healthz/jobs fica 503.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.core.models import JobRun

logger = logging.getLogger(__name__)

# "AUTOPEDU" em ASCII: id fixo do advisory lock (bigint).
LOCK_ID = 0x4155544F50454455
EVERY_RUN = "every_run"
DAILY = "daily"
JOB_RUN_RETENTION = dt.timedelta(days=90)
MAX_ATTEMPTS = 6  # por (job, chave): ~30 min de retentativas do cron de 5 min
DONE_STATUSES = (JobRun.Status.OK, JobRun.Status.PARTIAL)
# /healthz/jobs: o job de 5 em 5 min esta atrasado se o ultimo `ok` passou disso.
EVERY_RUN_MAX_AGE = dt.timedelta(minutes=15)
# Folga para o job diario terminar depois da hora agendada.
DAILY_GRACE = dt.timedelta(hours=1)

JobFunc = Callable[[dt.datetime], dict[str, Any]]


@dataclass(frozen=True)
class Job:
    name: str
    frequency: str
    run: JobFunc


@dataclass
class SchedulerReport:
    locked: bool
    results: dict[str, str] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        failures = (JobRun.Status.ERROR, JobRun.Status.PARTIAL)
        return any(status in failures for status in self.results.values())


def daily_cleanup(now: dt.datetime) -> dict[str, Any]:
    """Limpeza diaria: tokens JWT vencidos (`flushexpiredtokens`), eventos de webhook e
    registros de job com mais de 90 dias. Deletes idempotentes."""
    from apps.accounts.services.tokens import flush_expired_tokens
    from apps.payments.services.cleanup import purge_webhook_events

    job_runs, _ = JobRun.objects.filter(started_at__lt=now - JOB_RUN_RETENTION).delete()
    return {
        "expired_tokens": flush_expired_tokens(now),
        "webhook_events": purge_webhook_events(now),
        "job_runs": job_runs,
    }


def registered_jobs() -> list[Job]:
    from apps.billing.services import jobs as billing_jobs

    return [
        Job("expire_pix_invoices", EVERY_RUN, billing_jobs.expire_pix_invoices),
        Job("generate_billing_invoices", DAILY, billing_jobs.generate_billing_invoices),
        Job("daily_cleanup", DAILY, daily_cleanup),
    ]


def local_now(now: dt.datetime) -> dt.datetime:
    from apps.stores.services.availability import STORE_TIME_ZONE

    return now.astimezone(STORE_TIME_ZONE)


def run_key_for(job: Job, now: dt.datetime) -> str:
    if job.frequency == DAILY:
        return local_now(now).date().isoformat()
    return now.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M")


def is_due(job: Job, now: dt.datetime) -> bool:
    return job.frequency != DAILY or local_now(now).hour >= settings.BILLING_DAILY_JOB_HOUR


@contextmanager
def advisory_lock(lock_id: int = LOCK_ID) -> Iterator[bool]:
    """Lock de sessao do Postgres; liberado no fim (ou se o processo morrer)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [lock_id])
        acquired = bool(cursor.fetchone()[0])
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [lock_id])


def _start_run(job: Job, run_key: str, now: dt.datetime) -> tuple[JobRun | None, str]:
    run, created = JobRun.objects.get_or_create(
        job_name=job.name,
        run_key=run_key,
        defaults={"started_at": now, "status": JobRun.Status.RUNNING, "stats": {"attempts": 1}},
    )
    if created:
        return run, ""
    if run.status in DONE_STATUSES:
        return None, "already_done"
    # Erro anterior ou execucao interrompida: com o lock, ninguem mais esta rodando este job.
    previous = run.stats.get("attempts", 1) if isinstance(run.stats, dict) else 1
    if int(previous) >= MAX_ATTEMPTS:
        return None, "gave_up"
    run.status = JobRun.Status.RUNNING
    run.started_at = now
    run.finished_at = None
    run.stats = {"attempts": int(previous) + 1}
    run.save(update_fields=["status", "started_at", "finished_at", "stats"])
    return run, ""


def _execute(job: Job, run: JobRun, now: dt.datetime) -> str:
    try:
        stats = job.run(now)
    except Exception as exc:
        logger.exception("scheduled_job_failed", extra={"job": job.name})
        status = JobRun.Status.ERROR
        stats = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    else:
        status = JobRun.Status.PARTIAL if stats.get("errors") else JobRun.Status.OK
    run.status = status
    run.finished_at = timezone.now()
    run.stats = {**run.stats, **stats}
    run.save(update_fields=["status", "finished_at", "stats"])
    logger.info("scheduled_job_finished", extra={"job": job.name, "status": status})
    return status


def run_scheduled_jobs(
    now: dt.datetime | None = None, jobs: list[Job] | None = None
) -> SchedulerReport:
    now = now or timezone.now()
    with advisory_lock() as acquired:
        if not acquired:
            logger.warning("scheduled_jobs_lock_busy")
            return SchedulerReport(locked=False)
        report = SchedulerReport(locked=True)
        for job in jobs if jobs is not None else registered_jobs():
            if not is_due(job, now):
                report.results[job.name] = "not_due"
                continue
            run, skipped = _start_run(job, run_key_for(job, now), now)
            if run is None:
                report.results[job.name] = skipped
                continue
            report.results[job.name] = _execute(job, run, now)
        return report


# --- Saude (/healthz/jobs) ---------------------------------------------------------------------


def _job_health(job: Job, now: dt.datetime) -> dict[str, Any]:
    runs = JobRun.objects.filter(job_name=job.name)
    last_ok = runs.filter(status__in=DONE_STATUSES).order_by("-finished_at").first()
    latest = runs.order_by("-started_at").first()
    if job.frequency == DAILY:
        hours = dt.timedelta(hours=settings.BILLING_DAILY_JOB_HOUR)
        expected_key = (local_now(now) - hours - DAILY_GRACE).date().isoformat()
        healthy = last_ok is not None and last_ok.run_key >= expected_key
    else:
        healthy = (
            last_ok is not None
            and last_ok.finished_at is not None
            and last_ok.finished_at >= now - EVERY_RUN_MAX_AGE
        )
    last_success = last_ok.finished_at if last_ok else None
    return {
        "healthy": healthy,
        # Ultimo sucesso com falhas parciais: saudavel (o cron rodou), mas degradado.
        "degraded": bool(healthy and last_ok and last_ok.status == JobRun.Status.PARTIAL),
        "last_success_at": last_success.isoformat() if last_success else None,
        "last_status": latest.status if latest else None,
        "last_run_key": latest.run_key if latest else None,
    }


def jobs_health(now: dt.datetime | None = None) -> dict[str, dict[str, Any]]:
    now = now or timezone.now()
    return {job.name: _job_health(job, now) for job in registered_jobs()}
