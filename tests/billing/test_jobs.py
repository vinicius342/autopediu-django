"""Jobs do billing: ciclo diario de faturas, expiracao de Pix e bloqueio por fatura vencida."""

from __future__ import annotations

import datetime as dt
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command

from apps.billing.models import Invoice, InvoiceStatus, Subscription, SubscriptionStatus
from apps.billing.selectors import is_store_blocked
from apps.billing.services import jobs
from apps.billing.services.jobs import expire_pix_invoices, generate_billing_invoices
from tests.factories import InvoiceFactory, StoreFactory, SubscriptionFactory
from tests.utils import owner_client

SP = dt.timezone(dt.timedelta(hours=-3))
D = dt.date


def at(day: dt.date, hour: int = 6) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour), tzinfo=SP)


def sub(**kwargs) -> Any:
    defaults = {
        "is_trial": False,
        "trial_ends_at": None,
        "current_period_start": D(2026, 12, 1),
        "current_period_end": D(2027, 1, 1),
        "next_billing_date": D(2027, 1, 1),
    }
    return SubscriptionFactory(**{**defaults, **kwargs})


def refresh(subscription: Subscription) -> Subscription:
    subscription.refresh_from_db()
    return subscription


# --- generate_billing_invoices ---------------------------------------------------------------


def test_cobra_no_dia_e_avanca_o_ciclo(db):
    subscription = sub()
    stats = generate_billing_invoices(at(D(2027, 1, 1)))
    assert stats == {
        "today": "2027-01-01",
        "processed": 1,
        "created": 1,
        "skipped": 0,
        "trial_ended": 0,
        "errors": 0,
        "failed_subscriptions": [],
    }
    invoice = Invoice.objects.get()
    assert invoice.reference_month == "2027-01"
    assert invoice.due_date == at(D(2027, 1, 1)) + dt.timedelta(days=2)
    subscription = refresh(subscription)
    assert (subscription.current_period_start, subscription.next_billing_date) == (
        D(2027, 1, 1),
        D(2027, 2, 1),
    )


def test_antes_do_vencimento_do_ciclo_nao_cobra(db):
    sub()
    stats = generate_billing_invoices(at(D(2026, 12, 31)))
    assert (stats["created"], stats["skipped"]) == (0, 1)
    assert not Invoice.objects.exists()


def test_reexecucao_no_mesmo_dia_e_idempotente(db):
    subscription = sub()
    generate_billing_invoices(at(D(2027, 1, 1)))
    stats = generate_billing_invoices(at(D(2027, 1, 1), 18))
    assert (stats["created"], stats["skipped"]) == (0, 1)
    assert Invoice.objects.count() == 1
    assert refresh(subscription).next_billing_date == D(2027, 2, 1)


def test_fatura_ja_existente_avanca_o_ciclo_sem_duplicar(db):
    subscription = sub()
    InvoiceFactory(subscription=subscription, reference_month="2027-01")
    stats = generate_billing_invoices(at(D(2027, 1, 1)))
    assert (stats["created"], stats["skipped"]) == (0, 1)
    assert Invoice.objects.count() == 1
    assert refresh(subscription).next_billing_date == D(2027, 2, 1)


def test_catch_up_gera_uma_fatura_do_mes_atual(db):
    subscription = sub(next_billing_date=D(2026, 9, 1))
    generate_billing_invoices(at(D(2026, 12, 10)))
    assert list(Invoice.objects.values_list("reference_month", flat=True)) == ["2026-12"]
    assert refresh(subscription).next_billing_date == D(2027, 1, 1)


def test_fim_do_trial_reancora_o_ciclo_e_cobra_o_mes_atual(db):
    subscription = sub(
        is_trial=True,
        trial_ends_at=D(2027, 3, 15),
        current_period_start=D(2026, 12, 1),
        next_billing_date=D(2027, 1, 1),
    )
    stats = generate_billing_invoices(at(D(2027, 3, 15)))
    assert (stats["trial_ended"], stats["created"]) == (1, 1)
    subscription = refresh(subscription)
    assert subscription.is_trial is False
    assert Invoice.objects.get().reference_month == "2027-03"
    assert (subscription.current_period_start, subscription.next_billing_date) == (
        D(2027, 3, 1),
        D(2027, 4, 1),
    )


def test_trial_em_curso_e_trial_sem_data_nao_cobram(db):
    sub(is_trial=True, trial_ends_at=D(2027, 3, 15), next_billing_date=D(2026, 1, 1))
    sub(is_trial=True, trial_ends_at=None, next_billing_date=D(2026, 1, 1))
    stats = generate_billing_invoices(at(D(2027, 3, 14)))
    assert (stats["skipped"], stats["created"], stats["trial_ended"]) == (2, 0, 0)
    assert not Invoice.objects.exists()


def test_fim_do_trial_com_preco_zero_encerra_trial_sem_cobrar(db):
    subscription = sub(is_trial=True, trial_ends_at=D(2027, 1, 1), price_cents=0)
    stats = generate_billing_invoices(at(D(2027, 1, 10)))
    assert (stats["trial_ended"], stats["created"]) == (1, 0)
    assert refresh(subscription).is_trial is False
    assert not Invoice.objects.exists()


def test_assinaturas_inativas_sao_ignoradas(db):
    sub(status=SubscriptionStatus.CANCELLED, next_billing_date=D(2026, 1, 1))
    assert generate_billing_invoices(at(D(2027, 1, 1)))["processed"] == 0


def test_erro_numa_loja_nao_derruba_as_outras_nem_avanca_o_ciclo(db, monkeypatch):
    bad = sub()
    good = sub()
    real = jobs.create_invoice

    def flaky(subscription, *args, **kwargs):
        if subscription.pk == bad.pk:
            raise RuntimeError("falha")
        return real(subscription, *args, **kwargs)

    monkeypatch.setattr(jobs, "create_invoice", flaky)
    stats = generate_billing_invoices(at(D(2027, 1, 1)))
    assert (stats["errors"], stats["created"]) == (1, 1)
    assert stats["failed_subscriptions"] == [str(bad.pk)]
    assert refresh(bad).next_billing_date == D(2027, 1, 1)
    assert refresh(good).next_billing_date == D(2027, 2, 1)


def test_erro_desfaz_tambem_o_fim_do_trial_da_loja(db, monkeypatch):
    subscription = sub(is_trial=True, trial_ends_at=D(2027, 1, 1))
    monkeypatch.setattr(jobs, "create_invoice", lambda *a, **k: (_ for _ in ()).throw(KeyError))
    assert generate_billing_invoices(at(D(2027, 1, 1)))["errors"] == 1
    assert refresh(subscription).is_trial is True


@pytest.mark.django_db(transaction=True)
def test_assinatura_travada_por_outra_transacao_fica_para_depois():
    import threading

    from django.db import connections, transaction

    subscription = sub()
    locked, release = threading.Event(), threading.Event()

    def hold():
        try:
            with transaction.atomic():
                Subscription.objects.select_for_update().get(pk=subscription.pk)
                locked.set()
                release.wait(10)
        finally:
            connections.close_all()

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert locked.wait(10)
        stats = generate_billing_invoices(at(D(2027, 1, 1)))
    finally:
        release.set()
        thread.join()
    assert (stats["skipped"], stats["created"]) == (1, 0)
    assert generate_billing_invoices(at(D(2027, 1, 1)))["created"] == 1


def test_comando_avulso_com_data_e_dry_run(db):
    subscription = sub()
    out = StringIO()
    call_command("generate_billing_invoices", "--date", "2027-01-01", "--dry-run", stdout=out)
    assert out.getvalue().startswith("[dry-run] ")
    assert '"created": 1' in out.getvalue()
    assert not Invoice.objects.exists()
    assert refresh(subscription).next_billing_date == D(2027, 1, 1)

    call_command("generate_billing_invoices", "--date", "2027-01-01", stdout=StringIO())
    assert Invoice.objects.count() == 1


# --- expire_pix_invoices ---------------------------------------------------------------------


NOW = dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.UTC)


def pix_invoice(expires_delta, status=InvoiceStatus.PENDING, mp_status="pending", **kwargs):
    return InvoiceFactory(
        pix_expires_at=NOW + expires_delta if expires_delta is not None else None,
        status=status,
        mp_status=mp_status,
        **kwargs,
    )


def test_expira_pix_vencido_na_janela_de_7_dias(db):
    expired = pix_invoice(-dt.timedelta(minutes=1))
    boundary = pix_invoice(dt.timedelta(0), subscription=SubscriptionFactory())
    future = pix_invoice(dt.timedelta(minutes=1), subscription=SubscriptionFactory())
    too_old = pix_invoice(-dt.timedelta(days=7), subscription=SubscriptionFactory())
    no_pix = pix_invoice(None, subscription=SubscriptionFactory())
    assert expire_pix_invoices(NOW) == {"expired": 2}
    for invoice in (expired, boundary):
        invoice.refresh_from_db()
        assert (invoice.status, invoice.mp_status_detail) == (InvoiceStatus.REJECTED, "expired")
    for invoice in (future, too_old, no_pix):
        invoice.refresh_from_db()
        assert invoice.status == InvoiceStatus.PENDING


def test_nunca_rejeita_fatura_paga_e_e_idempotente(db):
    paid = pix_invoice(-dt.timedelta(minutes=5), status=InvoiceStatus.APPROVED)
    mp_paid = pix_invoice(
        -dt.timedelta(minutes=5), mp_status="approved", subscription=SubscriptionFactory()
    )
    assert expire_pix_invoices(NOW) == {"expired": 0}
    paid.refresh_from_db()
    mp_paid.refresh_from_db()
    assert paid.status == InvoiceStatus.APPROVED
    assert mp_paid.status == InvoiceStatus.PENDING
    pix_invoice(-dt.timedelta(minutes=1), subscription=SubscriptionFactory())
    assert expire_pix_invoices(NOW) == {"expired": 1}
    assert expire_pix_invoices(NOW) == {"expired": 0}


def test_comando_avulso_expire(db):
    out = StringIO()
    call_command("expire_pix_invoices", stdout=out)
    assert out.getvalue().strip() == '{"expired": 0}'


# --- Bloqueio por fatura vencida (15 dias), ponta a ponta ------------------------------------


def test_fatura_do_job_vencida_ha_mais_de_15_dias_bloqueia_a_loja(db):
    store = StoreFactory()
    sub(store=store)
    generate_billing_invoices(at(D(2027, 1, 1)))
    invoice = Invoice.objects.get()  # vence em 03/01 06:00 (SP)
    assert is_store_blocked(store, invoice.due_date + dt.timedelta(days=15)) is False
    assert is_store_blocked(store, invoice.due_date + dt.timedelta(days=15, seconds=1)) is True
    # Pix expirado (rejected) continua bloqueando; pagar desbloqueia.
    invoice.status = InvoiceStatus.REJECTED
    invoice.save()
    later = invoice.due_date + dt.timedelta(days=20)
    assert is_store_blocked(store, later) is True
    invoice.status = InvoiceStatus.APPROVED
    invoice.save()
    assert is_store_blocked(store, later) is False


def test_perfil_reflete_o_bloqueio(db):
    # O 403 STORE_BLOCKED do pedido publico e coberto em tests/orders/test_store_gate.py.
    store = StoreFactory()
    InvoiceFactory(
        subscription=sub(store=store),
        due_date=dt.datetime.now(dt.UTC) - dt.timedelta(days=16),
    )
    profile = owner_client(store).get("/api/v1/store")
    assert profile.json()["data"]["billingBlocked"] is True
