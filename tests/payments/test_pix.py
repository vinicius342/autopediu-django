"""POST /billing/invoices/{id}/pix: cria Pix no MP (mockado com respx)."""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid

import httpx
import pytest
import time_machine

from apps.billing.models import InvoiceStatus
from apps.payments.services.pix import cents_to_amount
from tests.factories import InvoiceFactory, SubscriptionFactory
from tests.payments.mp import MP_PAYMENTS
from tests.utils import owner_client

NOW = dt.datetime(2026, 12, 30, 15, 0, tzinfo=dt.UTC)
MP_RESPONSE = {
    "id": 987654321,
    "status": "pending",
    "status_detail": "pending_waiting_transfer",
    "point_of_interaction": {
        "transaction_data": {"qr_code": "00020126-copia-e-cola", "qr_code_base64": "iVBOR"}
    },
}


@pytest.fixture
def invoice(store):
    return InvoiceFactory(subscription=SubscriptionFactory(store=store), amount_cents=3999)


def url(invoice_id) -> str:
    return f"/api/v1/billing/invoices/{invoice_id}/pix"


@pytest.fixture
def mp_create(respx_mock):
    return respx_mock.post(MP_PAYMENTS).respond(201, json=MP_RESPONSE)


@pytest.mark.parametrize(
    ("cents", "amount"), [(3999, 39.99), (1, 0.01), (100, 1.0), (123456, 1234.56)]
)
def test_centavos_viram_reais_com_duas_casas(cents, amount):
    assert cents_to_amount(cents) == amount


@time_machine.travel(NOW, tick=False)
def test_cria_pix_e_vincula_a_fatura(store, invoice, mp_create):
    response = owner_client(store).post(url(invoice.pk), {}, format="json")
    assert response.status_code == 201, response.content
    expires = "2026-12-30T12:10:00-03:00"
    assert response.json() == {
        "ok": True,
        "data": {
            "created": True,
            "invoiceId": str(invoice.pk),
            "paymentIdMP": "987654321",
            "pixCode": "00020126-copia-e-cola",
            "qrCode": "iVBOR",
            "pixExpiresAt": expires,
        },
    }
    request = mp_create.calls.last.request
    body = json.loads(request.content)
    assert body == {
        "transaction_amount": 39.99,
        "description": "AutoPediu - Fatura 2026-12",
        "payment_method_id": "pix",
        "external_reference": str(invoice.pk),
        "date_of_expiration": "2026-12-30T15:10:00.000+00:00",
        "payer": {"email": store.owner.email},
        "metadata": {
            "invoice_id": str(invoice.pk),
            "store_id": str(store.pk),
            "subscription_id": str(invoice.subscription_id),
        },
        "notification_url": "https://api.example.com/api/v1/webhooks/mercadopago",
    }
    assert request.headers["Authorization"] == "Bearer TEST-only-access-token"
    assert re.fullmatch(
        rf"billing-invoice-{invoice.pk}-[0-9a-f-]{{36}}", request.headers["X-Idempotency-Key"]
    )
    invoice.refresh_from_db()
    assert invoice.payment_id_mp == "987654321"
    assert invoice.pix_code == "00020126-copia-e-cola"
    assert invoice.qr_code_base64 == "iVBOR"
    assert invoice.pix_expires_at == NOW + dt.timedelta(minutes=10)
    assert invoice.status == InvoiceStatus.PENDING
    assert (invoice.mp_status, invoice.mp_status_detail) == (
        "pending",
        "pending_waiting_transfer",
    )


def test_notification_url_do_corpo_e_ignorada_e_payer_email_override(
    auth_client, invoice, mp_create
):
    response = auth_client.post(
        url(invoice.pk),
        {"payerEmail": "financeiro@example.com", "notificationUrl": "https://evil.example/x"},
        format="json",
    )
    assert response.status_code == 201
    body = json.loads(mp_create.calls.last.request.content)
    assert body["notification_url"] == "https://api.example.com/api/v1/webhooks/mercadopago"
    assert body["payer"] == {"email": "financeiro@example.com"}


def test_sem_notification_url_configurada_nao_envia_o_campo(
    auth_client, invoice, mp_create, settings
):
    settings.MERCADOPAGO_NOTIFICATION_URL = ""
    assert auth_client.post(url(invoice.pk), {}, format="json").status_code == 201
    assert "notification_url" not in json.loads(mp_create.calls.last.request.content)


@pytest.mark.parametrize("email", ["nao-e-email", "", 123])
def test_payer_email_invalido_da_400(auth_client, invoice, mp_create, email):
    response = auth_client.post(url(invoice.pk), {"payerEmail": email}, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert mp_create.call_count == 0


def test_cada_chamada_gera_um_pix_novo_com_outra_chave(auth_client, invoice, respx_mock):
    second = {**MP_RESPONSE, "id": 111}
    route = respx_mock.post(MP_PAYMENTS).mock(
        side_effect=[httpx.Response(201, json=MP_RESPONSE), httpx.Response(201, json=second)]
    )
    auth_client.post(url(invoice.pk), {}, format="json")
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.json()["data"]["paymentIdMP"] == "111"
    keys = {call.request.headers["X-Idempotency-Key"] for call in route.calls}
    assert len(keys) == 2


def test_fatura_rejeitada_por_pix_expirado_volta_a_pendente(auth_client, invoice, mp_create):
    invoice.status = InvoiceStatus.REJECTED
    invoice.mp_status_detail = "expired"
    invoice.save()
    assert auth_client.post(url(invoice.pk), {}, format="json").status_code == 201
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert invoice.paid_at is None


def test_fatura_de_outra_loja_ou_inexistente_da_404(auth_client, mp_create):
    other = InvoiceFactory()
    for invoice_id in (other.pk, uuid.uuid4()):
        response = auth_client.post(url(invoice_id), {}, format="json")
        assert response.status_code == 404
        assert response.json() == {
            "ok": False,
            "code": "NOT_FOUND",
            "message": "Fatura não encontrada.",
        }
    assert mp_create.call_count == 0


def test_fatura_paga_da_409(auth_client, invoice, mp_create):
    invoice.status = InvoiceStatus.APPROVED
    invoice.save()
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.status_code == 409
    assert response.json() == {
        "ok": False,
        "code": "INVOICE_ALREADY_PAID",
        "message": "Fatura já está paga.",
    }
    assert mp_create.call_count == 0


def test_valor_invalido_da_409(store, invoice, mp_create):
    # O CHECK do banco impede amount <= 0; o service ainda protege (dados importados).
    from apps.payments.exceptions import PaymentError
    from apps.payments.services.pix import create_pix_for_invoice

    invoice.amount_cents = 0
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("apps.payments.selectors.lock_store_invoice", lambda s, i: invoice)
        with pytest.raises(PaymentError) as exc:
            create_pix_for_invoice(store, invoice.pk, payer_email="a@example.com")
    assert (exc.value.code, exc.value.status_code) == ("INVOICE_INVALID_AMOUNT", 409)
    assert exc.value.message == "Valor da fatura inválido."


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "pending"},  # sem id nem qr_code
        {"id": 1, "point_of_interaction": {}},
        {"id": 1, "point_of_interaction": {"transaction_data": "x"}},
        {"id": 1, "point_of_interaction": "x"},
        {"point_of_interaction": {"transaction_data": {"qr_code": "abc"}}},
        {"id": "9" * 40, "point_of_interaction": {"transaction_data": {"qr_code": "abc"}}},
    ],
)
def test_resposta_incompleta_do_mp_da_502_e_nada_muda(auth_client, invoice, respx_mock, payload):
    respx_mock.post(MP_PAYMENTS).respond(201, json=payload)
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.status_code == 502
    assert response.json() == {
        "ok": False,
        "code": "MP_INVALID_RESPONSE",
        "message": "Mercado Pago não retornou os dados do Pix. Tente novamente.",
    }
    invoice.refresh_from_db()
    assert invoice.payment_id_mp is None


@pytest.mark.parametrize(
    "side_effect",
    [httpx.ConnectError("down"), httpx.ReadTimeout("t"), httpx.Response(500, json={"x": 1})],
)
def test_mp_fora_do_ar_da_502_sem_vazar_detalhes(auth_client, invoice, respx_mock, side_effect):
    route = respx_mock.post(MP_PAYMENTS).mock(side_effect=side_effect)
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.status_code == 502
    assert response.json()["code"] == "MP_UNAVAILABLE"
    assert route.call_count == 2  # uma retentativa curta (mesma chave de idempotencia)
    invoice.refresh_from_db()
    assert invoice.pix_code == ""


def test_mp_recusa_400_da_502_sem_retentativa(auth_client, invoice, respx_mock):
    route = respx_mock.post(MP_PAYMENTS).respond(400, json={"message": "payer.email invalid"})
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.status_code == 502
    assert "payer" not in response.content.decode()
    assert route.call_count == 1


def test_sem_token_configurado_da_503(auth_client, invoice, settings, respx_mock):
    settings.MERCADOPAGO_ACCESS_TOKEN = ""
    route = respx_mock.post(MP_PAYMENTS)
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"
    assert route.call_count == 0


def test_limite_de_10_pix_por_minuto(auth_client, invoice, mp_create):
    for _ in range(10):
        assert auth_client.post(url(invoice.pk), {}, format="json").status_code == 201
    response = auth_client.post(url(invoice.pk), {}, format="json")
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
