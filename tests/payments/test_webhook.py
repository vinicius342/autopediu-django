"""Webhook do Mercado Pago: porte de `test/webhook.test.js` (grupo 7) + casos novos (dedupe,
replay, concorrencia, conferencia de loja/valor/moeda, MP fora do ar). Rede sempre mockada."""

from __future__ import annotations

import datetime as dt
import logging

import httpx
import pytest
import time_machine
from rest_framework.test import APIClient

from apps.billing.models import InvoiceStatus
from apps.payments.models import MpWebhookEvent
from tests.factories import InvoiceFactory, StoreFactory, SubscriptionFactory
from tests.payments.mp import (
    MP_PAYMENTS,
    WEBHOOK_URL,
    mp_payment,
    now_ms,
    post_webhook,
    signature_header,
)
from tests.utils import run_concurrently

PAY_ID = "123456789"
PAY_URL = f"{MP_PAYMENTS}/{PAY_ID}"


@pytest.fixture
def invoice(db):
    return InvoiceFactory()


@pytest.fixture
def mp_ok(respx_mock, invoice):
    """MP devolve o pagamento aprovado da fatura."""
    return respx_mock.get(PAY_URL).respond(json=mp_payment(invoice))


def _event() -> MpWebhookEvent:
    return MpWebhookEvent.objects.get()


# --- Metodo, segredo e assinatura -----------------------------------------------------------


def test_metodo_diferente_de_post_da_405(api_client):
    for method in ("get", "put", "patch", "delete"):
        response = getattr(api_client, method)(WEBHOOK_URL)
        assert response.status_code == 405, method
        assert response.json()["ok"] is False


@pytest.mark.parametrize("secret", ["", "   "])
def test_sem_segredo_da_503_e_nada_e_consultado(api_client, settings, respx_mock, secret):
    # Settings faz strip; "   " no ambiente vira "" (ver base.py).
    settings.MERCADOPAGO_WEBHOOK_SECRET = secret.strip()
    route = respx_mock.get(PAY_URL)
    response = post_webhook(api_client, signature=signature_header(PAY_ID, secret="qualquer"))
    assert response.status_code == 503
    assert response.json() == {
        "ok": False,
        "code": "SERVICE_UNAVAILABLE",
        "message": "Serviço indisponível.",
    }
    assert route.call_count == 0
    assert _event().result == "missing_secret"


@pytest.mark.parametrize(
    "make_kwargs",
    [
        lambda: {"signature": None},  # sem x-signature
        lambda: {"signature": "lixo"},
        lambda: {"request_id": None},  # assinatura ok mas sem x-request-id
        lambda: {"signature": f"ts={now_ms()},v1={'0' * 64}"},
        lambda: {"signature": f"ts={now_ms()},v1=abc"},
        lambda: {"signature": signature_header(PAY_ID, secret="outro")},
        lambda: {"signature": signature_header("OUTRO")},  # replay com outro data.id
        lambda: {
            "signature": signature_header(PAY_ID, request_id="req-A"),
            "request_id": "req-B",
        },
        lambda: {"signature": signature_header(PAY_ID, ts=str(now_ms() - 6 * 60_000))},
        lambda: {"signature": signature_header(PAY_ID, ts=str(now_ms() + 6 * 60_000))},
        lambda: {"signature": signature_header(PAY_ID, ts="abc")},
        lambda: {"signature": signature_header(PAY_ID, ts="0")},
    ],
    ids=[
        "sem-header",
        "formato",
        "sem-request-id",
        "hmac-zeros",
        "hmac-curto",
        "segredo-errado",
        "outro-data-id",
        "outro-request-id",
        "expirada",
        "futuro",
        "ts-texto",
        "ts-zero",
    ],
)
def test_assinatura_ausente_invalida_ou_expirada_da_403(api_client, respx_mock, make_kwargs):
    kwargs = make_kwargs()
    route = respx_mock.get(PAY_URL)
    response = post_webhook(api_client, **kwargs)
    assert response.status_code == 403
    assert response.json() == {
        "ok": False,
        "code": "INVALID_SIGNATURE",
        "message": "Assinatura inválida.",
    }
    assert route.call_count == 0
    event = _event()
    assert (event.signature_ok, event.processed, event.result) == (
        False,
        False,
        "invalid_signature",
    )


def test_assinatura_e_segredo_nunca_vao_para_o_log_nem_para_o_banco(
    api_client, respx_mock, caplog, settings
):
    caplog.set_level(logging.DEBUG)
    bad = f"ts={now_ms()},v1={'f' * 64}"
    post_webhook(api_client, signature=bad)
    good = signature_header(PAY_ID)
    respx_mock.get(PAY_URL).respond(500)
    post_webhook(api_client, signature=good, request_id="req-9")
    text = caplog.text
    assert settings.MERCADOPAGO_WEBHOOK_SECRET not in text
    assert "f" * 64 not in text
    assert good.split("v1=")[1] not in text
    assert settings.MERCADOPAGO_ACCESS_TOKEN not in text
    for event in MpWebhookEvent.objects.all():
        assert "v1=" not in event.request_id + event.data_id + event.result


# --- Fluxo feliz (porte) ---------------------------------------------------------------------


def test_assinatura_valida_consulta_o_mp_e_aprova_a_fatura(api_client, invoice, mp_ok):
    response = post_webhook(api_client)
    assert response.status_code == 200, response.content
    assert response.json() == {
        "ok": True,
        "data": {"processed": True, "invoiceId": str(invoice.pk), "paymentId": PAY_ID},
    }
    assert mp_ok.call_count == 1
    request = mp_ok.calls.last.request
    assert request.headers["Authorization"] == "Bearer TEST-only-access-token"
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.APPROVED
    assert invoice.mp_status == "approved"
    assert invoice.mp_status_detail == "accredited"
    assert invoice.payment_id_mp == PAY_ID
    assert invoice.paid_at == dt.datetime(2026, 12, 30, 13, 0, tzinfo=dt.UTC)
    assert invoice.pix_code == "00020126-pix-code"
    assert invoice.qr_code_base64 == "aW1n"
    assert invoice.pix_expires_at == dt.datetime(2026, 12, 30, 13, 10, tzinfo=dt.UTC)
    event = _event()
    assert (event.signature_ok, event.processed, event.result, event.invoice_id) == (
        True,
        True,
        "approved",
        invoice.pk,
    )
    assert (event.request_id, event.data_id) == ("req-123", PAY_ID)


def test_data_id_so_no_corpo_e_hmac_maiusculo_validam(api_client, invoice, mp_ok):
    sig = signature_header(PAY_ID)
    ts, v1 = sig.split(",v1=")
    response = post_webhook(api_client, query={}, signature=f"{ts},v1={v1.upper()}")
    assert response.status_code == 200, response.content
    assert response.json()["data"]["processed"] is True


def test_data_id_alfanumerico_assinado_em_minusculas(api_client, respx_mock, invoice):
    respx_mock.get(f"{MP_PAYMENTS}/PAY-ABC1").respond(json=mp_payment(invoice, id="PAY-ABC1"))
    response = post_webhook(api_client, data_id="PAY-ABC1")
    assert response.status_code == 200
    assert response.json()["data"]["paymentId"] == "PAY-ABC1"


def test_corpo_como_string_json_sem_data_id_responde_processed_false(api_client, respx_mock):
    route = respx_mock.get(url__startswith=MP_PAYMENTS)
    response = post_webhook(
        api_client, data_id=None, query={}, body='"{}"', signature=signature_header("")
    )
    assert response.status_code == 200
    assert response.json()["data"] == {"processed": False, "message": "Sem payment id (ignorado)."}
    assert route.call_count == 0
    assert _event().result == "no_data_id"


def test_corpo_string_json_com_id_e_texto_puro(api_client, invoice, mp_ok):
    response = post_webhook(
        api_client,
        query={},
        body='"{\\"data\\": {\\"id\\": 123456789}}"',
        content_type="text/plain",
    )
    assert response.status_code == 200, response.content
    assert response.json()["data"]["processed"] is True


def test_corpo_invalido_usa_o_id_da_query(api_client, invoice, mp_ok):
    response = post_webhook(api_client, body=b"\xff\xfe nao json")
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is True


def test_id_no_topo_do_corpo(api_client, invoice, mp_ok):
    response = post_webhook(api_client, query={}, body={"id": int(PAY_ID)})
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is True


def test_falha_na_api_do_mp_da_500_generico_e_fatura_intacta(api_client, respx_mock, invoice):
    route = respx_mock.get(PAY_URL).respond(500, json={"secret": "detalhe"})
    response = post_webhook(api_client)
    assert response.status_code == 500
    assert response.json() == {
        "ok": False,
        "code": "WEBHOOK_FAILED",
        "message": "Erro ao processar webhook do Mercado Pago.",
    }
    assert "detalhe" not in response.content.decode()
    assert route.call_count == 2  # retry curto em 5xx
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert (_event().processed, _event().result) == (False, "mp_error")


def test_mp_fora_do_ar_e_a_retentativa_do_mp_processa_depois(api_client, respx_mock, invoice):
    route = respx_mock.get(PAY_URL).mock(side_effect=httpx.ConnectError("down"))
    assert post_webhook(api_client).status_code == 500
    route.mock(side_effect=None, return_value=httpx.Response(200, json=mp_payment(invoice)))
    # O MP reenvia a mesma notificacao (mesmo x-request-id): o evento com erro e retomado.
    response = post_webhook(api_client)
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is True
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.APPROVED
    event = _event()
    assert (event.processed, event.result) == (True, "approved")


def test_token_invalido_no_mp_4xx_da_500_para_o_mp_reenviar(api_client, respx_mock, invoice):
    respx_mock.get(PAY_URL).respond(401)
    assert post_webhook(api_client).status_code == 500


def test_sem_token_configurado_da_500(api_client, settings, respx_mock, invoice):
    settings.MERCADOPAGO_ACCESS_TOKEN = ""
    assert post_webhook(api_client).status_code == 500
    assert _event().result == "mp_error"


def test_pagamento_inexistente_no_mp_e_ignorado(api_client, respx_mock, invoice):
    respx_mock.get(PAY_URL).respond(404, json={"message": "not found"})
    response = post_webhook(api_client)
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is False
    assert _event().result == "payment_not_found"


def test_pagamento_sem_external_reference_e_ignorado(api_client, respx_mock, invoice):
    payment = mp_payment(invoice)
    del payment["external_reference"]
    payment["metadata"] = {"store_id": str(invoice.store_id)}
    respx_mock.get(PAY_URL).respond(json=payment)
    response = post_webhook(api_client)
    assert response.status_code == 200
    assert response.json()["data"] == {"processed": False, "message": "Payment sem invoiceId."}
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING


def test_invoice_id_vindo_do_metadata(api_client, respx_mock, invoice):
    payment = mp_payment(invoice)
    del payment["external_reference"]
    respx_mock.get(PAY_URL).respond(json=payment)
    response = post_webhook(api_client)
    assert response.json()["data"]["processed"] is True


@pytest.mark.parametrize("reference", ["nao-e-uuid", "00000000-0000-0000-0000-000000000000"])
def test_fatura_inexistente_e_ignorada(api_client, respx_mock, invoice, reference):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, external_reference=reference))
    response = post_webhook(api_client)
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is False
    assert _event().result == "invoice_not_found"


@pytest.mark.parametrize("status", ["rejected", "cancelled"])
def test_rejected_ou_cancelled_rejeita_a_fatura(api_client, respx_mock, invoice, status):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, status=status))
    response = post_webhook(api_client)
    assert response.json()["data"]["processed"] is True
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.REJECTED
    assert invoice.mp_status == status
    assert invoice.paid_at is None
    assert _event().result == "rejected"


@pytest.mark.parametrize("status", ["pending", "in_process", "authorized"])
def test_status_intermediario_atualiza_so_os_dados_do_mp(api_client, respx_mock, invoice, status):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, status=status, status_detail="x"))
    response = post_webhook(api_client)
    assert response.json()["data"]["processed"] is True
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert (invoice.mp_status, invoice.mp_status_detail) == (status, "x")
    assert invoice.payment_id_mp == PAY_ID
    assert _event().result == "updated"


@pytest.mark.parametrize("date_approved", [None, "", "lixo", "2026-12-30T10:00:00"])
def test_aprovacao_sem_date_approved_valido_usa_agora(
    api_client, respx_mock, invoice, date_approved
):
    payment = mp_payment(invoice, date_approved=date_approved, date_of_expiration="x")
    respx_mock.get(PAY_URL).respond(json=payment)
    post_webhook(api_client)
    invoice.refresh_from_db()
    assert invoice.paid_at is not None


def test_aprova_fatura_rejeitada_por_pix_expirado(api_client, invoice, mp_ok):
    invoice.status = InvoiceStatus.REJECTED
    invoice.mp_status_detail = "expired"
    invoice.payment_id_mp = PAY_ID
    invoice.save()
    post_webhook(api_client)
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.APPROVED


# --- Notificacoes tardias -------------------------------------------------------------------


def test_cancelled_tardio_nao_sobrescreve_fatura_aprovada(api_client, respx_mock, invoice):
    invoice.status = InvoiceStatus.APPROVED
    invoice.payment_id_mp = PAY_ID
    invoice.save()
    respx_mock.get(f"{MP_PAYMENTS}/555").respond(
        json=mp_payment(invoice, id=555, status="cancelled")
    )
    response = post_webhook(api_client, data_id="555", body={})
    assert response.status_code == 200
    assert response.json()["data"] == {
        "processed": False,
        "message": "Notificação de pagamento antigo (ignorada).",
    }
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.APPROVED
    assert invoice.payment_id_mp == PAY_ID


def test_cancelled_de_pix_antigo_nao_rejeita_o_pix_novo(api_client, respx_mock, invoice):
    invoice.payment_id_mp = "999"  # Pix novo gerado depois
    invoice.save()
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, status="cancelled"))
    response = post_webhook(api_client)
    assert response.json()["data"]["processed"] is False
    invoice.refresh_from_db()
    assert (invoice.status, invoice.payment_id_mp) == (InvoiceStatus.PENDING, "999")
    assert _event().result == "stale"


def test_pix_antigo_pago_aprova_mesmo_com_pix_novo(api_client, invoice, mp_ok):
    invoice.payment_id_mp = "999"
    invoice.save()
    post_webhook(api_client)
    invoice.refresh_from_db()
    assert (invoice.status, invoice.payment_id_mp) == (InvoiceStatus.APPROVED, PAY_ID)


def test_segundo_pix_pago_nao_sobrescreve_o_primeiro(api_client, respx_mock, invoice):
    invoice.status = InvoiceStatus.APPROVED
    invoice.payment_id_mp = "111"
    invoice.save()
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice))
    response = post_webhook(api_client)
    assert response.json()["data"]["processed"] is False
    invoice.refresh_from_db()
    assert invoice.payment_id_mp == "111"
    assert _event().result == "already_paid"


def test_aprovacao_repetida_do_mesmo_pagamento_e_idempotente(api_client, invoice, mp_ok):
    assert post_webhook(api_client, request_id="req-1").json()["data"]["processed"] is True
    invoice.refresh_from_db()
    first = (invoice.status, invoice.paid_at, invoice.payment_id_mp)
    assert post_webhook(api_client, request_id="req-2").json()["data"]["processed"] is True
    invoice.refresh_from_db()
    assert (invoice.status, invoice.paid_at, invoice.payment_id_mp) == first


# --- Conferencia contra a fatura (o corpo nunca aprova nada) ---------------------------------


def test_corpo_do_webhook_dizendo_approved_nao_aprova_se_o_mp_diz_pending(
    api_client, respx_mock, invoice
):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, status="pending"))
    body = {"data": {"id": PAY_ID}, "status": "approved", "action": "payment.updated"}
    post_webhook(api_client, body=body)
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING


def test_pagamento_de_outra_loja_nao_aprova(api_client, respx_mock, invoice):
    other = StoreFactory()
    payment = mp_payment(invoice)
    payment["metadata"]["store_id"] = str(other.pk)
    respx_mock.get(PAY_URL).respond(json=payment)
    response = post_webhook(api_client)
    assert response.status_code == 200
    assert response.json()["data"] == {
        "processed": False,
        "message": "Pagamento não confere com a fatura (ignorado).",
    }
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert invoice.payment_id_mp is None
    assert _event().result == "store_mismatch"


def test_pagamento_sem_loja_no_metadata_nao_aprova(api_client, respx_mock, invoice):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, metadata={}))
    post_webhook(api_client)
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert _event().result == "store_mismatch"


def test_external_reference_apontando_fatura_de_outra_loja(api_client, respx_mock, invoice):
    other_invoice = InvoiceFactory(subscription=SubscriptionFactory())
    payment = mp_payment(invoice, external_reference=str(other_invoice.pk))
    respx_mock.get(PAY_URL).respond(json=payment)
    post_webhook(api_client)
    other_invoice.refresh_from_db()
    assert other_invoice.status == InvoiceStatus.PENDING
    assert _event().result == "store_mismatch"


@pytest.mark.parametrize(
    "amount", [1.0, 39.98, 40, "39.99x", None, True, 3999, "NaN", "Infinity", 39.995]
)
def test_valor_divergente_nao_aprova(api_client, respx_mock, invoice, amount):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, transaction_amount=amount))
    response = post_webhook(api_client)
    assert response.json()["data"]["processed"] is False
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert _event().result == "amount_mismatch"


@pytest.mark.parametrize("amount", [39.99, "39.99", "39.990"])
def test_valor_igual_em_formatos_diferentes_aprova(api_client, respx_mock, invoice, amount):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, transaction_amount=amount))
    assert post_webhook(api_client).json()["data"]["processed"] is True


@pytest.mark.parametrize("currency", ["USD", "", None])
def test_moeda_divergente_nao_aprova(api_client, respx_mock, invoice, currency):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, currency_id=currency))
    assert post_webhook(api_client).json()["data"]["processed"] is False
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert _event().result == "currency_mismatch"


def test_payment_id_longo_demais_nao_aprova(api_client, respx_mock, invoice):
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice, id="9" * 40))
    assert post_webhook(api_client).json()["data"]["processed"] is False
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING


# --- Tipos, ids e dedupe -------------------------------------------------------------------


def test_tipo_diferente_de_payment_e_ignorado_sem_consultar(api_client, respx_mock, invoice):
    route = respx_mock.get(url__startswith=MP_PAYMENTS)
    response = post_webhook(api_client, query={"data.id": PAY_ID, "type": "merchant_order"})
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is False
    assert route.call_count == 0
    assert _event().result == "ignored_type"


def test_data_id_com_caracteres_especiais_e_codificado(api_client, respx_mock, invoice):
    raw = "../../users"
    route = respx_mock.get(f"{MP_PAYMENTS}/..%2F..%2Fusers").respond(404)
    response = post_webhook(api_client, data_id=raw)
    assert response.status_code == 200
    assert route.calls.last.request.url.raw_path == b"/v1/payments/..%2F..%2Fusers"


def test_data_id_gigante_e_ignorado_sem_consultar(api_client, respx_mock):
    route = respx_mock.get(url__startswith=MP_PAYMENTS)
    response = post_webhook(api_client, data_id="9" * 100)
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is False
    assert route.call_count == 0
    assert _event().result == "invalid_data_id"


def test_replay_da_mesma_notificacao_assinada_e_ignorado(api_client, invoice, mp_ok):
    signature = signature_header(PAY_ID)
    first = post_webhook(api_client, signature=signature)
    second = post_webhook(api_client, signature=signature)
    assert first.json()["data"]["processed"] is True
    assert second.status_code == 200
    assert second.json()["data"] == {
        "processed": False,
        "message": "Notificação já recebida (ignorada).",
    }
    assert mp_ok.call_count == 1
    assert MpWebhookEvent.objects.count() == 1


def test_evento_em_processamento_travado_e_retomado_depois_do_timeout(api_client, invoice, mp_ok):
    stuck = MpWebhookEvent.objects.create(
        request_id="req-123", data_id=PAY_ID, signature_ok=True, result="processing"
    )
    # Recem-reservado por outro processo: ignorado.
    assert post_webhook(api_client).json()["data"]["processed"] is False
    MpWebhookEvent.objects.filter(pk=stuck.pk).update(
        received_at=stuck.received_at - dt.timedelta(minutes=5)
    )
    assert post_webhook(api_client).json()["data"]["processed"] is True
    stuck.refresh_from_db()
    assert (stuck.processed, stuck.result) == (True, "approved")


def test_erro_inesperado_no_processamento_da_500_e_libera_o_evento(
    api_client, invoice, mp_ok, monkeypatch
):
    def boom(*args, **kwargs):
        raise RuntimeError("falha")

    monkeypatch.setattr("apps.payments.services.webhook._apply_payment", boom)
    assert post_webhook(api_client).status_code == 500
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PENDING
    assert (_event().processed, _event().result) == (False, "error")


@pytest.mark.django_db(transaction=True)
def test_notificacao_duplicada_concorrente_processa_uma_vez(respx_mock):
    invoice = InvoiceFactory()
    route = respx_mock.get(PAY_URL).respond(json=mp_payment(invoice))
    signature = signature_header(PAY_ID)

    def send(_: int) -> int:
        response = post_webhook(APIClient(), signature=signature)
        assert response.status_code == 200
        return response.json()["data"]["processed"]

    results = run_concurrently(send, 6)
    assert results.count(True) == 1
    assert route.call_count == 1
    assert MpWebhookEvent.objects.count() == 1
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.APPROVED


@pytest.mark.django_db(transaction=True)
def test_notificacoes_diferentes_concorrentes_do_mesmo_pagamento(respx_mock):
    invoice = InvoiceFactory()
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice))

    def send(i: int) -> int:
        response = post_webhook(APIClient(), request_id=f"req-{i}")
        return response.status_code

    assert run_concurrently(send, 5) == [200] * 5
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.APPROVED
    assert MpWebhookEvent.objects.filter(result="approved").count() == 5


# --- Recusas agregadas, tolerancia configuravel e lock_timeout --------------------------------


def test_assinaturas_invalidas_gravam_uma_linha_por_janela_e_logam_por_amostragem(
    api_client, respx_mock, caplog
):
    caplog.set_level(logging.WARNING)
    for i in range(10):
        response = post_webhook(api_client, signature="lixo", request_id=f"r-{i}")
        assert response.status_code == 403
    events = MpWebhookEvent.objects.all()
    assert [(e.result, e.request_id) for e in events] == [("invalid_signature", "r-0")]
    sampled = [r for r in caplog.records if r.getMessage() == "mp_webhook_rejected"]
    assert [r.count_in_window for r in sampled] == [1, 2, 4, 8]


def test_nova_janela_grava_outra_linha(api_client, respx_mock):
    with time_machine.travel(dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.UTC), tick=False):
        post_webhook(api_client, signature="lixo")
        post_webhook(api_client, signature="lixo")
    with time_machine.travel(dt.datetime(2026, 12, 30, 12, 6, tzinfo=dt.UTC), tick=False):
        post_webhook(api_client, signature="lixo")
    assert MpWebhookEvent.objects.count() == 2


def test_contador_expirado_entre_add_e_incr(api_client, respx_mock, monkeypatch):
    from apps.payments.services import webhook as service

    def incr(*args, **kwargs):
        raise ValueError("chave sumiu")

    monkeypatch.setattr(service.cache, "incr", incr)
    assert post_webhook(api_client, signature="lixo").status_code == 403
    assert MpWebhookEvent.objects.count() == 1


def test_tolerancia_do_ts_configuravel_por_ambiente(api_client, settings, invoice, mp_ok):
    old = str(now_ms() - 15 * 60_000)
    assert post_webhook(api_client, signature=signature_header(PAY_ID, ts=old)).status_code == 403
    settings.MERCADOPAGO_WEBHOOK_TOLERANCE_SECONDS = 20 * 60
    response = post_webhook(api_client, signature=signature_header(PAY_ID, ts=old))
    assert response.status_code == 200
    assert response.json()["data"]["processed"] is True


@pytest.mark.django_db(transaction=True)
def test_fatura_travada_por_outra_transacao_estoura_lock_timeout(respx_mock, monkeypatch):
    import threading

    from django.db import connections, transaction

    from apps.billing.models import Invoice

    monkeypatch.setattr("apps.payments.services.webhook.INVOICE_LOCK_TIMEOUT", "200ms")
    invoice = InvoiceFactory()
    respx_mock.get(PAY_URL).respond(json=mp_payment(invoice))
    locked, release = threading.Event(), threading.Event()

    def hold():
        try:
            with transaction.atomic():
                Invoice.objects.select_for_update().get(pk=invoice.pk)
                locked.set()
                release.wait(10)
        finally:
            connections.close_all()

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert locked.wait(10)
        response = post_webhook(APIClient())
    finally:
        release.set()
        thread.join()
    assert response.status_code == 500
    event = MpWebhookEvent.objects.get()
    assert (event.processed, event.result) == (False, "error")
    # A retentativa do MP processa depois que o lock e liberado.
    assert post_webhook(APIClient()).json()["data"]["processed"] is True
