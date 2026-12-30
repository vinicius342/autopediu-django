import datetime as dt

import pytest
import time_machine

from apps.billing.models import InvoiceStatus
from apps.billing.selectors import is_store_blocked
from tests.factories import InvoiceFactory, StoreFactory, SubscriptionFactory

NOW = dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.UTC)
LIMITE = dt.timedelta(days=15)


@pytest.fixture
def subscription(store):
    return SubscriptionFactory(store=store)


def _invoice(subscription, due_date, status=InvoiceStatus.PENDING, month="2026-11"):
    return InvoiceFactory(
        subscription=subscription,
        store=subscription.store,
        due_date=due_date,
        status=status,
        reference_month=month,
    )


def test_sem_faturas_nao_bloqueia(store):
    assert is_store_blocked(store, NOW) is False


@pytest.mark.parametrize("status", [InvoiceStatus.PENDING, InvoiceStatus.REJECTED])
def test_fatura_vencida_ha_mais_de_15_dias_bloqueia(store, subscription, status):
    _invoice(subscription, NOW - LIMITE - dt.timedelta(seconds=1), status)
    assert is_store_blocked(store, NOW) is True


@pytest.mark.parametrize("status", [InvoiceStatus.PENDING, InvoiceStatus.REJECTED])
def test_vencida_exatamente_15_dias_nao_bloqueia(store, subscription, status):
    _invoice(subscription, NOW - LIMITE, status)
    assert is_store_blocked(store, NOW) is False


def test_vencida_ha_14_dias_nao_bloqueia(store, subscription):
    _invoice(subscription, NOW - dt.timedelta(days=14))
    assert is_store_blocked(store, NOW) is False


def test_fatura_a_vencer_nao_bloqueia(store, subscription):
    _invoice(subscription, NOW + dt.timedelta(days=2))
    assert is_store_blocked(store, NOW) is False


def test_fatura_aprovada_nunca_bloqueia(store, subscription):
    _invoice(subscription, NOW - dt.timedelta(days=90), InvoiceStatus.APPROVED)
    assert is_store_blocked(store, NOW) is False


def test_uma_fatura_vencida_entre_varias_basta(store, subscription):
    _invoice(subscription, NOW - dt.timedelta(days=90), InvoiceStatus.APPROVED, "2026-09")
    _invoice(subscription, NOW + dt.timedelta(days=2), InvoiceStatus.PENDING, "2026-12")
    _invoice(subscription, NOW - dt.timedelta(days=40), InvoiceStatus.REJECTED, "2026-10")
    assert is_store_blocked(store, NOW) is True


def test_fatura_de_outra_loja_nao_bloqueia(store):
    other = StoreFactory()
    _invoice(SubscriptionFactory(store=other), NOW - dt.timedelta(days=90))
    assert is_store_blocked(store, NOW) is False
    assert is_store_blocked(other, NOW) is True


def test_limite_vem_do_settings(store, subscription, settings):
    _invoice(subscription, NOW - dt.timedelta(days=6))
    assert is_store_blocked(store, NOW) is False
    settings.BILLING_BLOCK_THRESHOLD_DAYS = 5
    assert is_store_blocked(store, NOW) is True


def test_limite_padrao_e_15_dias(settings):
    assert settings.BILLING_BLOCK_THRESHOLD_DAYS == 15


def test_now_padrao_e_o_relogio_atual(store, subscription):
    _invoice(subscription, NOW - dt.timedelta(days=16))
    with time_machine.travel(NOW, tick=False):
        assert is_store_blocked(store) is True
    with time_machine.travel(NOW - dt.timedelta(days=5), tick=False):
        assert is_store_blocked(store) is False
