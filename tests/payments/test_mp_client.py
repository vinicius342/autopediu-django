import httpx
import pytest

from apps.payments.mercadopago import client as mp
from apps.payments.mercadopago.client import (
    MercadoPagoClient,
    MercadoPagoError,
    MercadoPagoNotConfiguredError,
    MercadoPagoNotFoundError,
)
from tests.payments.mp import MP_PAYMENTS


def test_sem_token_nao_configura(settings):
    settings.MERCADOPAGO_ACCESS_TOKEN = ""
    with pytest.raises(MercadoPagoNotConfiguredError):
        MercadoPagoClient()


def test_get_payment_envia_token_e_codifica_o_id(respx_mock):
    route = respx_mock.get(f"{MP_PAYMENTS}/..%2F..%2Fusers%3Fx%3D1").respond(json={"id": 1})
    assert MercadoPagoClient("tok").get_payment("../../users?x=1") == {"id": 1}
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer tok"
    assert request.url.raw_path == b"/v1/payments/..%2F..%2Fusers%3Fx%3D1"


def test_create_payment_envia_chave_de_idempotencia_e_corpo(respx_mock):
    route = respx_mock.post(MP_PAYMENTS).respond(201, json={"id": 9})
    assert MercadoPagoClient("tok").create_payment({"a": 1}, idempotency_key="k-1") == {"id": 9}
    request = route.calls.last.request
    assert request.headers["X-Idempotency-Key"] == "k-1"
    assert request.content == b'{"a":1}' or request.content == b'{"a": 1}'


def test_retry_curto_em_5xx_com_a_mesma_chave(respx_mock):
    route = respx_mock.post(MP_PAYMENTS).mock(
        side_effect=[httpx.Response(503), httpx.Response(201, json={"id": 9})]
    )
    assert MercadoPagoClient("tok").create_payment({}, idempotency_key="k-1") == {"id": 9}
    assert route.call_count == 2
    keys = {call.request.headers["X-Idempotency-Key"] for call in route.calls}
    assert keys == {"k-1"}


def test_retry_em_erro_de_transporte(respx_mock):
    route = respx_mock.get(f"{MP_PAYMENTS}/1").mock(
        side_effect=[httpx.ConnectTimeout("t"), httpx.Response(200, json={"id": 1})]
    )
    assert MercadoPagoClient("tok").get_payment("1") == {"id": 1}
    assert route.call_count == 2


def test_desiste_depois_de_duas_tentativas(respx_mock):
    route = respx_mock.get(f"{MP_PAYMENTS}/1").mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(MercadoPagoError):
        MercadoPagoClient("tok").get_payment("1")
    assert route.call_count == mp.MAX_ATTEMPTS == 2


def test_5xx_persistente_vira_erro(respx_mock):
    route = respx_mock.get(f"{MP_PAYMENTS}/1").respond(500, json={"secret": "x"})
    with pytest.raises(MercadoPagoError):
        MercadoPagoClient("tok").get_payment("1")
    assert route.call_count == 2


@pytest.mark.parametrize("status", [400, 401, 403, 429])
def test_4xx_nao_repete(respx_mock, status):
    route = respx_mock.get(f"{MP_PAYMENTS}/1").respond(status)
    with pytest.raises(mp.MercadoPagoRejectedError) as exc:
        MercadoPagoClient("tok").get_payment("1")
    assert exc.value.status == status
    assert route.call_count == 1
    assert issubclass(mp.MercadoPagoRejectedError, MercadoPagoError)


def test_404_e_erro_proprio(respx_mock):
    respx_mock.get(f"{MP_PAYMENTS}/1").respond(404, json={})
    with pytest.raises(MercadoPagoNotFoundError):
        MercadoPagoClient("tok").get_payment("1")


@pytest.mark.parametrize("content", [b"nao-json", b"[1, 2]"])
def test_resposta_inesperada(respx_mock, content):
    respx_mock.get(f"{MP_PAYMENTS}/1").respond(200, content=content)
    with pytest.raises(MercadoPagoError):
        MercadoPagoClient("tok").get_payment("1")


def test_timeouts_explicitos():
    assert mp.CREATE_TIMEOUT.read == 8.0 and mp.CREATE_TIMEOUT.connect == 3.0
    assert mp.GET_TIMEOUT.read == 6.0 and mp.GET_TIMEOUT.connect == 3.0
