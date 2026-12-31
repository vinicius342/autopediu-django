"""Rotas do billing no painel: GET /billing, faturas (lista, detalhe com ETag) e geracao."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from apps.billing.models import Invoice, InvoiceStatus
from tests.factories import InvoiceFactory, SubscriptionFactory


@pytest.fixture
def subscription(store):
    return SubscriptionFactory(store=store, is_trial=False)


def _invoice(subscription, month, **kwargs):
    return InvoiceFactory(subscription=subscription, reference_month=month, **kwargs)


# --- GET /billing ----------------------------------------------------------------------------


def test_assinatura_da_loja_em_centavos(auth_client, store, subscription):
    response = auth_client.get("/api/v1/billing")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data == {
        "id": str(subscription.pk),
        "storeId": str(store.pk),
        "plan": "basic",
        "price": 3999,
        "status": "active",
        "isTrial": False,
        "trialEndsAt": None,
        "currentPeriodStart": "2026-12-01",
        "currentPeriodEnd": "2027-01-01",
        "nextBillingDate": "2027-01-01",
        "createdAt": data["createdAt"],
        "updatedAt": data["updatedAt"],
    }


def test_sem_assinatura_da_404(auth_client):
    response = auth_client.get("/api/v1/billing")
    assert response.status_code == 404
    assert response.json() == {
        "ok": False,
        "code": "NOT_FOUND",
        "message": "Billing ainda não foi criado para este restaurante.",
    }


def test_assinatura_de_outra_loja_nao_vaza(auth_client, other_store):
    SubscriptionFactory(store=other_store)
    assert auth_client.get("/api/v1/billing").status_code == 404


# --- Lista e detalhe -------------------------------------------------------------------------


def test_lista_faturas_da_loja_mais_recentes_primeiro(auth_client, subscription, other_store):
    old = _invoice(subscription, "2026-10", status=InvoiceStatus.APPROVED)
    new = _invoice(subscription, "2026-11")
    Invoice.objects.filter(pk=old.pk).update(created_at=new.created_at - dt.timedelta(days=30))
    InvoiceFactory(subscription=SubscriptionFactory(store=other_store))
    response = auth_client.get("/api/v1/billing/invoices")
    assert response.status_code == 200
    assert [i["id"] for i in response.json()["data"]] == [str(new.pk), str(old.pk)]


def test_filtro_por_status(auth_client, subscription):
    _invoice(subscription, "2026-10", status=InvoiceStatus.APPROVED)
    pending = _invoice(subscription, "2026-11")
    response = auth_client.get("/api/v1/billing/invoices?status=pending")
    assert [i["id"] for i in response.json()["data"]] == [str(pending.pk)]


def test_status_invalido_da_400(auth_client, subscription):
    response = auth_client.get("/api/v1/billing/invoices?status=pago")
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_detalhe_em_centavos_e_campos_do_contrato(auth_client, store, subscription):
    invoice = _invoice(subscription, "2026-12", payment_id_mp="123", pix_code="pix")
    response = auth_client.get(f"/api/v1/billing/invoices/{invoice.pk}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["amount"] == 3999
    assert data["paymentIdMP"] == "123"
    assert data["pixCode"] == "pix"
    assert data["qrCode"] == ""
    assert data["storeId"] == str(store.pk)
    assert data["subscriptionId"] == str(subscription.pk)
    assert set(data) == {
        "id",
        "storeId",
        "subscriptionId",
        "amount",
        "method",
        "status",
        "referenceMonth",
        "dueDate",
        "paymentIdMP",
        "pixCode",
        "qrCode",
        "pixExpiresAt",
        "mpStatus",
        "mpStatusDetail",
        "paidAt",
        "createdAt",
        "updatedAt",
    }


def test_detalhe_de_outra_loja_ou_inexistente_da_404(auth_client, subscription, other_store):
    other = InvoiceFactory(subscription=SubscriptionFactory(store=other_store))
    for invoice_id in (other.pk, uuid.uuid4()):
        assert auth_client.get(f"/api/v1/billing/invoices/{invoice_id}").status_code == 404


def test_etag_e_304_no_polling(auth_client, subscription):
    invoice = _invoice(subscription, "2026-12")
    url = f"/api/v1/billing/invoices/{invoice.pk}"
    first = auth_client.get(url)
    etag = first["ETag"]
    assert etag == f'W/"{invoice.pk}-{int(invoice.updated_at.timestamp() * 1000)}"'
    assert first["Cache-Control"] == "no-cache, private"

    cached = auth_client.get(url, HTTP_IF_NONE_MATCH=etag)
    assert cached.status_code == 304
    assert cached.content == b""
    assert cached["ETag"] == etag

    assert auth_client.get(url, HTTP_IF_NONE_MATCH=f'"x", {etag}').status_code == 304
    assert auth_client.get(url, HTTP_IF_NONE_MATCH=etag.removeprefix("W/")).status_code == 304
    assert auth_client.get(url, HTTP_IF_NONE_MATCH="*").status_code == 304

    invoice.status = InvoiceStatus.APPROVED
    invoice.save()
    changed = auth_client.get(url, HTTP_IF_NONE_MATCH=etag)
    assert changed.status_code == 200
    assert changed["ETag"] != etag
    assert changed.json()["data"]["status"] == "approved"


def test_etag_de_outra_loja_nao_devolve_304(auth_client, other_store):
    other = InvoiceFactory(subscription=SubscriptionFactory(store=other_store))
    response = auth_client.get(f"/api/v1/billing/invoices/{other.pk}", HTTP_IF_NONE_MATCH="*")
    assert response.status_code == 404


# --- POST /billing/invoices/generate ---------------------------------------------------------


def test_gerar_fatura_201_e_depois_200(auth_client, subscription):
    first = auth_client.post("/api/v1/billing/invoices/generate", {}, format="json")
    assert first.status_code == 201
    invoice = Invoice.objects.get()
    assert first.json() == {
        "ok": True,
        "data": {
            "created": True,
            "invoiceId": str(invoice.pk),
            "message": "Fatura criada com sucesso.",
        },
    }
    second = auth_client.post("/api/v1/billing/invoices/generate")
    assert second.status_code == 200
    assert second.json()["data"] == {
        "created": False,
        "invoiceId": str(invoice.pk),
        "message": "Já existe uma fatura (pendente, paga ou com Pix expirado) para o mês atual.",
    }


def test_gerar_sem_assinatura_da_404(auth_client):
    response = auth_client.post("/api/v1/billing/invoices/generate")
    assert response.status_code == 404
    assert response.json()["message"] == "Billing não encontrado para o restaurante."


def test_gerar_em_trial_da_409(auth_client, store):
    SubscriptionFactory(store=store, is_trial=True, trial_ends_at=dt.date(2099, 1, 1))
    response = auth_client.post("/api/v1/billing/invoices/generate")
    assert response.status_code == 409
    assert response.json() == {
        "ok": False,
        "code": "TRIAL_ACTIVE",
        "message": "Conta em período de teste até 2099-01-01.",
    }


def test_cliente_nao_escolhe_valor_nem_status(auth_client, subscription):
    response = auth_client.post(
        "/api/v1/billing/invoices/generate",
        {"amount": 1, "status": "approved", "referenceMonth": "2020-01"},
        format="json",
    )
    assert response.status_code == 201
    invoice = Invoice.objects.get()
    assert (invoice.amount_cents, invoice.status) == (3999, InvoiceStatus.PENDING)
    assert invoice.reference_month != "2020-01"
