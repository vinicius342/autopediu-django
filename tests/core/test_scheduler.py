"""run_scheduled_jobs (cron unico, D13): lock, despacho, JobRun, catch-up, limpeza e
/healthz/jobs."""

from __future__ import annotations

import datetime as dt
import threading
from io import StringIO

import pytest
import time_machine
from django.core.management import CommandError, call_command
from django.db import connection, connections
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.core import scheduler
from apps.core.models import JobRun
from apps.core.scheduler import DAILY, EVERY_RUN, Job, run_scheduled_jobs
from apps.payments.models import MpWebhookEvent
from tests.factories import InvoiceFactory, MpWebhookEventFactory, SubscriptionFactory, UserFactory

SP = dt.timezone(dt.timedelta(hours=-3))
DAY = dt.date(2027, 1, 1)


def at(hour: int, minute: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=SP)


def runs() -> dict[str, JobRun]:
    return {run.job_name: run for run in JobRun.objects.all()}


def _held_advisory_locks() -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
        )
        return cursor.fetchone()[0]


# --- Despacho ---------------------------------------------------------------------------------


def test_primeira_execucao_do_dia_roda_tudo_e_registra(db):
    SubscriptionFactory(is_trial=False, next_billing_date=DAY)
    report = run_scheduled_jobs(at(7))
    assert report.locked is True
    assert report.results == {
        "expire_pix_invoices": "ok",
        "generate_billing_invoices": "ok",
        "daily_cleanup": "ok",
    }
    recorded = runs()
    assert recorded["expire_pix_invoices"].run_key == "2027-01-01T10:00"  # minuto UTC
    assert recorded["generate_billing_invoices"].run_key == "2027-01-01"  # data local
    generate = recorded["generate_billing_invoices"]
    assert generate.status == JobRun.Status.OK
    assert generate.finished_at is not None
    assert generate.stats["created"] == 1
    assert generate.stats["attempts"] == 1
    assert _held_advisory_locks() == 0  # lock liberado


def test_antes_da_hora_local_so_roda_o_job_de_5_minutos(db):
    report = run_scheduled_jobs(at(5, 59))
    assert report.results == {
        "expire_pix_invoices": "ok",
        "generate_billing_invoices": "not_due",
        "daily_cleanup": "not_due",
    }
    assert set(runs()) == {"expire_pix_invoices"}


def test_hora_do_job_respeita_a_configuracao(db, settings):
    settings.BILLING_DAILY_JOB_HOUR = 9
    report = run_scheduled_jobs(at(8, 5))
    assert report.results["generate_billing_invoices"] == "not_due"
    assert run_scheduled_jobs(at(9, 5)).results["generate_billing_invoices"] == "ok"


def test_reexecucao_no_mesmo_dia_nao_repete_os_diarios(db):
    SubscriptionFactory(is_trial=False, next_billing_date=DAY)
    run_scheduled_jobs(at(7))
    report = run_scheduled_jobs(at(7, 5))
    assert report.results == {
        "expire_pix_invoices": "ok",
        "generate_billing_invoices": "already_done",
        "daily_cleanup": "already_done",
    }
    assert JobRun.objects.filter(job_name="expire_pix_invoices").count() == 2
    assert JobRun.objects.filter(job_name="generate_billing_invoices").count() == 1
    # E no mesmo minuto nem o de 5 min repete.
    assert run_scheduled_jobs(at(7, 5)).results["expire_pix_invoices"] == "already_done"


def test_catch_up_roda_o_diario_mais_tarde_se_o_cron_ficou_fora(db):
    run_scheduled_jobs(at(5))
    assert run_scheduled_jobs(at(23, 55)).results["generate_billing_invoices"] == "ok"


def test_virada_do_dia_local_roda_de_novo(db):
    run_scheduled_jobs(at(7))
    report = run_scheduled_jobs(at(7, day=DAY + dt.timedelta(days=1)))
    assert report.results["generate_billing_invoices"] == "ok"
    keys = set(
        JobRun.objects.filter(job_name="generate_billing_invoices").values_list(
            "run_key", flat=True
        )
    )
    assert keys == {"2027-01-01", "2027-01-02"}


# --- Falhas -----------------------------------------------------------------------------------


def test_falha_registrada_e_reexecucao_idempotente(db):
    calls = {"n": 0}

    def flaky(now):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("banco caiu")
        return {"done": 1}

    other = Job("outro", EVERY_RUN, lambda now: {"x": 1})
    jobs = [Job("flaky", DAILY, flaky), other]
    report = run_scheduled_jobs(at(7), jobs)
    assert report.results == {"flaky": "error", "outro": "ok"}  # erro nao impede os outros
    assert report.failed is True
    run = JobRun.objects.get(job_name="flaky")
    assert run.status == JobRun.Status.ERROR
    assert run.stats["error"] == "RuntimeError: banco caiu"
    assert run.finished_at is not None

    report = run_scheduled_jobs(at(7, 5), jobs)
    assert report.results["flaky"] == "ok"
    run.refresh_from_db()
    assert run.status == JobRun.Status.OK
    assert run.stats == {"attempts": 2, "done": 1}
    assert run_scheduled_jobs(at(7, 10), jobs).results["flaky"] == "already_done"
    assert calls["n"] == 2


def test_job_com_falhas_parciais_fica_partial_e_nao_repete_no_dia(db):
    calls = {"n": 0}

    def partial(now):
        calls["n"] += 1
        return {"errors": 1, "failed_subscriptions": ["x"]}

    jobs = [Job("parcial", DAILY, partial)]
    report = run_scheduled_jobs(at(7), jobs)
    assert report.results["parcial"] == "partial"
    assert report.failed is True  # comando sai != 0 uma vez
    run = JobRun.objects.get()
    assert run.status == JobRun.Status.PARTIAL
    assert run.stats["failed_subscriptions"] == ["x"]
    assert run_scheduled_jobs(at(7, 5), jobs).results["parcial"] == "already_done"
    assert calls["n"] == 1
    # No dia seguinte roda de novo.
    next_day = DAY + dt.timedelta(days=1)
    assert run_scheduled_jobs(at(7, day=next_day), jobs).results["parcial"] == "partial"


def test_falha_total_desiste_depois_de_max_tentativas(db):
    def boom(now):
        raise RuntimeError("sempre")

    jobs = [Job("quebrado", DAILY, boom)]
    for i in range(scheduler.MAX_ATTEMPTS):
        assert run_scheduled_jobs(at(7, i * 5), jobs).results["quebrado"] == "error"
    assert run_scheduled_jobs(at(8), jobs).results["quebrado"] == "gave_up"
    run = JobRun.objects.get()
    assert run.stats["attempts"] == scheduler.MAX_ATTEMPTS
    next_day = DAY + dt.timedelta(days=1)
    assert run_scheduled_jobs(at(7, day=next_day), jobs).results["quebrado"] == "error"


def test_execucao_interrompida_e_retomada(db):
    JobRun.objects.create(
        job_name="generate_billing_invoices", run_key="2027-01-01", status="running", stats="x"
    )
    report = run_scheduled_jobs(at(7))
    assert report.results["generate_billing_invoices"] == "ok"
    assert runs()["generate_billing_invoices"].stats["attempts"] == 2


def test_comando_sai_com_erro_se_algum_job_falhou(db, monkeypatch):
    def boom(now):
        raise ValueError("x")

    monkeypatch.setattr(scheduler, "registered_jobs", lambda: [Job("boom", EVERY_RUN, boom)])
    with pytest.raises(CommandError):
        call_command("run_scheduled_jobs", stdout=StringIO())
    assert JobRun.objects.get().status == JobRun.Status.ERROR


@time_machine.travel(at(7), tick=False)
def test_comando_ok_imprime_o_resumo(db):
    out = StringIO()
    call_command("run_scheduled_jobs", stdout=out)
    assert '"generate_billing_invoices": "ok"' in out.getvalue()


# --- Lock ---------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_execucao_paralela_e_bloqueada_pelo_advisory_lock():
    holding, release = threading.Event(), threading.Event()

    def hold():
        try:
            with scheduler.advisory_lock() as acquired:
                assert acquired
                holding.set()
                release.wait(10)
        finally:
            connections.close_all()

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert holding.wait(10)
        report = run_scheduled_jobs(at(7))
        out = StringIO()
        call_command("run_scheduled_jobs", stdout=out)
    finally:
        release.set()
        thread.join()
    assert report.locked is False
    assert report.results == {}
    assert "lock ocupado" in out.getvalue()
    assert not JobRun.objects.exists()
    # Liberado o lock, roda normalmente.
    assert run_scheduled_jobs(at(7)).locked is True


@pytest.mark.django_db(transaction=True)
def test_duas_execucoes_simultaneas_rodam_cada_job_uma_vez():
    from tests.utils import run_concurrently

    started = threading.Barrier(2)

    def slow(now):
        return {"ok": 1}

    def run(_):
        started.wait(5)
        return run_scheduled_jobs(at(7), [Job("lento", DAILY, slow)]).results

    results = run_concurrently(run, 2)
    executed = [r.get("lento") for r in results]
    assert executed.count("ok") == 1
    assert JobRun.objects.filter(job_name="lento").count() == 1


# --- Limpeza diaria ---------------------------------------------------------------------------


def test_limpeza_de_tokens_eventos_e_registros_antigos(db):
    now = at(7)
    user = UserFactory()
    expired = OutstandingToken.objects.create(
        user=user, jti="a" * 32, token="t1", expires_at=now - dt.timedelta(seconds=1)
    )
    BlacklistedToken.objects.create(token=expired)
    OutstandingToken.objects.create(
        user=user, jti="b" * 32, token="t2", expires_at=now + dt.timedelta(days=1)
    )
    old_event = MpWebhookEventFactory(invoice=InvoiceFactory())
    MpWebhookEvent.objects.filter(pk=old_event.pk).update(received_at=now - dt.timedelta(days=91))
    MpWebhookEventFactory()
    JobRun.objects.create(job_name="x", run_key="velho", started_at=now - dt.timedelta(days=91))
    JobRun.objects.create(job_name="x", run_key="novo", started_at=now - dt.timedelta(days=89))

    stats = scheduler.daily_cleanup(now)
    assert stats == {"expired_tokens": 1, "webhook_events": 1, "job_runs": 1}
    assert list(OutstandingToken.objects.values_list("jti", flat=True)) == ["b" * 32]
    assert not BlacklistedToken.objects.exists()
    assert MpWebhookEvent.objects.count() == 1
    assert list(JobRun.objects.values_list("run_key", flat=True)) == ["novo"]
    assert scheduler.daily_cleanup(now) == {
        "expired_tokens": 0,
        "webhook_events": 0,
        "job_runs": 0,
    }


# --- /healthz/jobs ------------------------------------------------------------------------------


def test_healthz_jobs_sem_execucoes_e_503(client):
    response = client.get("/healthz/jobs")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "stale"
    assert set(body["jobs"]) == {
        "expire_pix_invoices",
        "generate_billing_invoices",
        "daily_cleanup",
    }
    assert body["jobs"]["expire_pix_invoices"] == {
        "healthy": False,
        "degraded": False,
        "lastSuccessAt": None,
        "lastStatus": None,
        "lastRunKey": None,
    }


def test_healthz_jobs_ok_depois_de_rodar(client):
    with time_machine.travel(at(7), tick=False):
        run_scheduled_jobs()
        response = client.get("/healthz/jobs")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["jobs"]["generate_billing_invoices"]["lastRunKey"] == "2027-01-01"
    assert body["jobs"]["generate_billing_invoices"]["lastStatus"] == "ok"
    assert body["jobs"]["expire_pix_invoices"]["lastSuccessAt"].startswith("2027-01-01T10:00")


def test_healthz_jobs_detecta_cron_parado(client):
    with time_machine.travel(at(7), tick=False):
        run_scheduled_jobs()
    with time_machine.travel(at(7, 14), tick=False):
        assert client.get("/healthz/jobs").status_code == 200
    with time_machine.travel(at(7, 16), tick=False):
        response = client.get("/healthz/jobs")
    assert response.status_code == 503
    assert response.json()["jobs"]["expire_pix_invoices"]["healthy"] is False
    assert response.json()["jobs"]["generate_billing_invoices"]["healthy"] is True


def test_healthz_jobs_diario_tem_folga_de_uma_hora(client):
    with time_machine.travel(at(7), tick=False):
        run_scheduled_jobs()
    next_day = DAY + dt.timedelta(days=1)
    with time_machine.travel(at(6, 50, next_day), tick=False):
        run_scheduled_jobs(jobs=[Job("expire_pix_invoices", EVERY_RUN, lambda now: {})])
        health = client.get("/healthz/jobs").json()["jobs"]
    assert health["generate_billing_invoices"]["healthy"] is True  # ontem ainda vale
    with time_machine.travel(at(7, 5, next_day), tick=False):
        run_scheduled_jobs(jobs=[Job("expire_pix_invoices", EVERY_RUN, lambda now: {})])
        response = client.get("/healthz/jobs")
    assert response.status_code == 503
    assert response.json()["jobs"]["generate_billing_invoices"]["healthy"] is False


def test_healthz_jobs_com_ultimo_erro_mostra_o_status(client):
    with time_machine.travel(at(7), tick=False):
        run_scheduled_jobs()
        JobRun.objects.create(
            job_name="expire_pix_invoices",
            run_key="2027-01-01T10:01",
            started_at=at(7, 1),
            status="error",
        )
        response = client.get("/healthz/jobs")
    assert response.status_code == 200  # ainda ha `ok` recente
    assert response.json()["jobs"]["expire_pix_invoices"]["lastStatus"] == "error"


def test_healthz_jobs_sem_banco_e_503(client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr("apps.core.scheduler.jobs_health", broken)
    response = client.get("/healthz/jobs")
    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "unavailable"}


def test_healthz_jobs_degradado_com_falha_parcial_no_diario(client, monkeypatch):
    from apps.billing.services import jobs as billing_jobs

    monkeypatch.setattr(
        billing_jobs, "generate_billing_invoices", lambda now: {"errors": 2, "created": 0}
    )
    with time_machine.travel(at(7), tick=False):
        run_scheduled_jobs()
        response = client.get("/healthz/jobs")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    job = body["jobs"]["generate_billing_invoices"]
    assert (job["healthy"], job["degraded"], job["lastStatus"]) == (True, True, "partial")


def test_healthz_jobs_diario_que_desistiu_fica_stale(client):
    with time_machine.travel(at(9), tick=False):
        run_scheduled_jobs()
        JobRun.objects.filter(job_name="generate_billing_invoices").update(
            status="error", stats={"attempts": scheduler.MAX_ATTEMPTS}
        )
        response = client.get("/healthz/jobs")
    assert response.status_code == 503
    assert response.json()["jobs"]["generate_billing_invoices"]["lastStatus"] == "error"


def test_healthz_jobs_usa_cache_curto(client):
    with time_machine.travel(at(7), tick=False):
        assert client.get("/healthz/jobs").status_code == 503
        run_scheduled_jobs()
        assert client.get("/healthz/jobs").status_code == 503  # resposta em cache
    with time_machine.travel(at(7, 1), tick=False):
        assert client.get("/healthz/jobs").status_code == 200


def test_healthz_jobs_tem_throttle(client, monkeypatch):
    for _ in range(60):
        assert client.get("/healthz/jobs").status_code == 503
    response = client.get("/healthz/jobs")
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"


def test_indice_do_healthz_existe_no_banco(db):
    with connection.cursor() as cursor:
        cursor.execute(
            "select indexdef from pg_indexes where indexname = 'ix_job_run_name_status_end'"
        )
        (definition,) = cursor.fetchone()
    assert "job_name, status, finished_at" in definition
