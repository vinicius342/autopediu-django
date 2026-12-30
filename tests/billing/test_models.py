import datetime as dt

import pytest
from django.db.models import ProtectedError

from apps.billing.models import Invoice, Subscription
from tests.factories import InvoiceFactory, SubscriptionFactory
from tests.utils import db_rejects

pytestmark = pytest.mark.django_db


def test_assinatura_unica_por_loja():
    sub = SubscriptionFactory()
    with db_rejects():
        SubscriptionFactory(store=sub.store)


def test_assinatura_defaults_e_preco_nao_negativo():
    sub = SubscriptionFactory(price_cents=0)
    assert sub.plan == "basic"
    assert sub.status == Subscription.Status.ACTIVE
    assert sub.is_trial is True
    with db_rejects():
        SubscriptionFactory(price_cents=-1)
    with db_rejects():
        SubscriptionFactory(status="paused")


def test_fatura_unica_por_loja_e_mes_em_qualquer_status():
    invoice = InvoiceFactory(reference_month="2026-12", status=Invoice.Status.REJECTED)
    with db_rejects():
        InvoiceFactory(
            subscription=invoice.subscription, reference_month="2026-12", status="approved"
        )


def test_fatura_mesmo_mes_em_outra_loja_ou_outro_mes_passa():
    invoice = InvoiceFactory(reference_month="2026-12")
    InvoiceFactory(reference_month="2026-12")  # outra loja
    InvoiceFactory(subscription=invoice.subscription, reference_month="2027-01")
    assert Invoice.objects.count() == 3


@pytest.mark.parametrize(("amount", "ok"), [(1, True), (3999, True), (0, False), (-1, False)])
def test_valor_da_fatura_maior_que_zero(amount, ok):
    if ok:
        assert InvoiceFactory(amount_cents=amount).pk
    else:
        with db_rejects():
            InvoiceFactory(amount_cents=amount)


@pytest.mark.parametrize("month", ["2026-12", "1999-01"])
def test_reference_month_valido(month):
    assert InvoiceFactory(reference_month=month).reference_month == month


@pytest.mark.parametrize("month", ["2026-1", "202612", "26-12", "abcd-ef", ""])
def test_reference_month_invalido_barrado(month):
    with db_rejects():
        InvoiceFactory(reference_month=month)


def test_status_de_fatura_invalido_barrado():
    with db_rejects():
        InvoiceFactory(status="paid")


def test_defaults_da_fatura():
    invoice = InvoiceFactory()
    assert invoice.method == Invoice.Method.PIX
    assert invoice.status == Invoice.Status.PENDING
    assert invoice.pix_code == ""
    assert invoice.payment_id_mp is None
    assert invoice.paid_at is None


def test_apagar_loja_com_fatura_e_protegido():
    invoice = InvoiceFactory()
    with pytest.raises(ProtectedError):
        invoice.store.delete()


def test_apagar_assinatura_com_fatura_e_protegido():
    invoice = InvoiceFactory()
    with pytest.raises(ProtectedError):
        invoice.subscription.delete()


def test_apagar_loja_sem_faturas_apaga_assinatura():
    sub = SubscriptionFactory()
    sub.store.delete()
    assert not Subscription.objects.exists()


def test_indices_declarados_incluem_parcial_de_expiracao_pix():
    names = {i.name: i for i in Invoice._meta.indexes}
    assert {
        "ix_invoice_store_status_due",
        "ix_invoice_pix_expiry_pending",
        "ix_invoice_payment_id_mp",
    } <= set(names)
    assert names["ix_invoice_pix_expiry_pending"].condition is not None


def test_indice_parcial_existe_no_banco():
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute(
            "select indexdef from pg_indexes where indexname = 'ix_invoice_pix_expiry_pending'"
        )
        (definition,) = cur.fetchone()
    assert "WHERE" in definition and "pending" in definition


def test_due_date_aceita_datetime_aware():
    from django.utils import timezone

    due = timezone.now() + dt.timedelta(days=2)
    invoice = InvoiceFactory(due_date=due)
    invoice.refresh_from_db()
    assert invoice.due_date == due
