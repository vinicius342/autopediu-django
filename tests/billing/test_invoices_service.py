"""create_invoice e generate_invoice_now (todos os ramos + corrida)."""

from __future__ import annotations

import datetime as dt

import pytest

from apps.billing.exceptions import BillingError, SubscriptionNotFoundError
from apps.billing.models import Invoice, InvoiceStatus, SubscriptionStatus
from apps.billing.services.invoices import create_invoice, generate_invoice_now
from tests.factories import InvoiceFactory, StoreFactory, SubscriptionFactory
from tests.utils import run_concurrently

SP = dt.timezone(dt.timedelta(hours=-3))
NOW = dt.datetime(2026, 12, 15, 10, 0, tzinfo=SP)


@pytest.fixture
def subscription(store):
    return SubscriptionFactory(store=store, is_trial=False, trial_ends_at=None)


def test_create_invoice_mes_de_referencia_e_vencimento_mais_2_dias(subscription):
    invoice, created = create_invoice(subscription, dt.date(2026, 12, 15), now=NOW)
    assert created is True
    assert invoice.reference_month == "2026-12"
    assert invoice.amount_cents == 3999
    assert invoice.status == InvoiceStatus.PENDING
    assert invoice.method == "pix"
    assert invoice.due_date == NOW + dt.timedelta(days=2)
    assert invoice.store_id == subscription.store_id


def test_vencimento_usa_a_referencia_se_estiver_no_futuro(subscription):
    invoice, _ = create_invoice(subscription, dt.date(2027, 1, 1), now=NOW)
    assert invoice.reference_month == "2027-01"
    assert invoice.due_date == dt.datetime(2027, 1, 3, 0, 0, tzinfo=SP)


@pytest.mark.parametrize("status", list(InvoiceStatus))
def test_fatura_do_mes_em_qualquer_status_conta_como_existente(subscription, status):
    existing = InvoiceFactory(subscription=subscription, reference_month="2026-12", status=status)
    invoice, created = create_invoice(subscription, dt.date(2026, 12, 20), now=NOW)
    assert (invoice.pk, created) == (existing.pk, False)
    assert Invoice.objects.count() == 1


def test_create_invoice_exige_preco_positivo(subscription):
    subscription.price_cents = 0
    with pytest.raises(ValueError):
        create_invoice(subscription, dt.date(2026, 12, 1), now=NOW)


def test_integrity_error_de_corrida_devolve_a_fatura_vencedora(subscription, monkeypatch):
    winner = InvoiceFactory(subscription=subscription, reference_month="2026-12")
    real_filter = Invoice.objects.filter
    calls = {"n": 0}

    class FirstMissing:
        """Simula a corrida: a 1a leitura nao ve a fatura (ainda nao commitada)."""

        def __init__(self, qs):
            self.qs = qs

        def first(self):
            calls["n"] += 1
            return None if calls["n"] == 1 else self.qs.first()

    monkeypatch.setattr(
        Invoice.objects, "filter", lambda *a, **k: FirstMissing(real_filter(*a, **k))
    )
    invoice, created = create_invoice(subscription, dt.date(2026, 12, 2), now=NOW)
    assert (invoice.pk, created) == (winner.pk, False)


def test_integrity_error_sem_vencedor_propaga(subscription, monkeypatch):
    from django.db import IntegrityError

    class Empty:
        def first(self):
            return None

    monkeypatch.setattr(Invoice.objects, "filter", lambda *a, **k: Empty())

    def boom(**kwargs):
        raise IntegrityError("outra constraint")

    monkeypatch.setattr(Invoice.objects, "create", boom)
    with pytest.raises(IntegrityError):
        create_invoice(subscription, dt.date(2026, 12, 2), now=NOW)


# --- generate_invoice_now -------------------------------------------------------------------


def test_gera_fatura_do_mes(store, subscription):
    result = generate_invoice_now(store, now=NOW)
    assert result.created is True
    assert result.invoice.reference_month == "2026-12"


def test_segunda_geracao_no_mes_nao_duplica(store, subscription):
    first = generate_invoice_now(store, now=NOW)
    second = generate_invoice_now(store, now=NOW + dt.timedelta(days=3))
    assert (second.created, second.invoice.pk) == (False, first.invoice.pk)


def test_mes_usa_o_fuso_da_loja(store, subscription):
    # 31/12 23:30 em SP = 01/01 02:30 UTC: a fatura e de dezembro.
    now = dt.datetime(2027, 1, 1, 2, 30, tzinfo=dt.UTC)
    assert generate_invoice_now(store, now=now).invoice.reference_month == "2026-12"


def test_sem_assinatura_da_404(store):
    with pytest.raises(SubscriptionNotFoundError) as exc:
        generate_invoice_now(store, now=NOW)
    assert exc.value.status_code == 404
    assert exc.value.message == "Billing não encontrado para o restaurante."


@pytest.mark.parametrize(
    "status",
    [SubscriptionStatus.PENDING, SubscriptionStatus.CANCELLED, SubscriptionStatus.OVERDUE],
)
def test_assinatura_inativa_da_409(store, subscription, status):
    subscription.status = status
    subscription.save()
    with pytest.raises(BillingError) as exc:
        generate_invoice_now(store, now=NOW)
    assert (exc.value.code, exc.value.status_code) == ("SUBSCRIPTION_INACTIVE", 409)
    assert exc.value.message == "Billing não está ativo para geração de cobrança."


def test_trial_em_curso_da_409_com_a_data(store, subscription):
    subscription.is_trial = True
    subscription.trial_ends_at = dt.date(2026, 12, 16)
    subscription.save()
    with pytest.raises(BillingError) as exc:
        generate_invoice_now(store, now=NOW)
    assert exc.value.code == "TRIAL_ACTIVE"
    assert exc.value.message == "Conta em período de teste até 2026-12-16."


def test_trial_sem_data_da_409(store, subscription):
    subscription.is_trial = True
    subscription.save()
    with pytest.raises(BillingError) as exc:
        generate_invoice_now(store, now=NOW)
    assert exc.value.message == "Conta em período de teste."


@pytest.mark.parametrize("ends", [dt.date(2026, 12, 15), dt.date(2026, 11, 1)])
def test_trial_vencido_hoje_ou_antes_permite_gerar(store, subscription, ends):
    subscription.is_trial = True
    subscription.trial_ends_at = ends
    subscription.save()
    assert generate_invoice_now(store, now=NOW).created is True


def test_preco_zero_da_409(store, subscription):
    subscription.price_cents = 0
    subscription.save()
    with pytest.raises(BillingError) as exc:
        generate_invoice_now(store, now=NOW)
    assert exc.value.code == "INVALID_PRICE"
    assert exc.value.message == "Valor de cobrança inválido no billing."


@pytest.mark.django_db(transaction=True)
def test_geracao_concorrente_cria_uma_unica_fatura():
    store = StoreFactory()
    SubscriptionFactory(store=store, is_trial=False)

    results = run_concurrently(lambda _: generate_invoice_now(store, now=NOW).created, 8)
    assert results.count(True) == 1
    assert Invoice.objects.filter(store=store).count() == 1
