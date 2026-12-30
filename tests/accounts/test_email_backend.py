import json

import httpx
import pytest
import respx
from django.core.mail import EmailMessage, get_connection

from apps.core.email import RESEND_URL

BACKEND = "apps.core.email.ResendEmailBackend"


@pytest.fixture(autouse=True)
def _resend_settings(settings, monkeypatch):
    monkeypatch.setattr("apps.core.email.time.sleep", lambda s: None)
    settings.RESEND_API_KEY = "re_chave_de_teste"
    settings.DEFAULT_FROM_EMAIL = "AutoPediu <no-reply@example.com>"


def message(**kwargs):
    defaults = {"subject": "Assunto", "body": "Corpo", "to": ["dest@example.com"]}
    return EmailMessage(**{**defaults, **kwargs})


@respx.mock
def test_envia_para_a_api_com_bearer():
    route = respx.post(RESEND_URL).mock(return_value=httpx.Response(200, json={"id": "abc"}))
    sent = get_connection(BACKEND).send_messages([message(cc=["c@example.com"])])
    assert sent == 1
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer re_chave_de_teste"
    payload = json.loads(request.content)
    assert payload == {
        "from": "AutoPediu <no-reply@example.com>",
        "to": ["dest@example.com"],
        "subject": "Assunto",
        "text": "Corpo",
        "cc": ["c@example.com"],
    }


@respx.mock
def test_remetente_explicito_prevalece():
    route = respx.post(RESEND_URL).mock(return_value=httpx.Response(200, json={}))
    get_connection(BACKEND).send_messages([message(from_email="Outro <o@example.com>")])
    assert json.loads(route.calls.last.request.content)["from"] == "Outro <o@example.com>"


@respx.mock
def test_erro_http_levanta_e_nao_vaza_destinatario(caplog):
    respx.post(RESEND_URL).mock(return_value=httpx.Response(422, json={"message": "x"}))
    with pytest.raises(httpx.HTTPStatusError):
        get_connection(BACKEND).send_messages([message()])
    assert "dest@example.com" not in caplog.text
    assert "re_chave_de_teste" not in caplog.text


@respx.mock
def test_fail_silently_retorna_zero():
    respx.post(RESEND_URL).mock(side_effect=httpx.ConnectTimeout("lento"))
    assert get_connection(BACKEND, fail_silently=True).send_messages([message()]) == 0


@respx.mock
def test_timeout_levanta_sem_fail_silently_apos_um_retry():
    route = respx.post(RESEND_URL).mock(side_effect=httpx.ConnectTimeout("lento"))
    with pytest.raises(httpx.ConnectTimeout):
        get_connection(BACKEND).send_messages([message()])
    assert route.call_count == 2


@respx.mock
@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_retry_em_429_e_5xx_e_sucesso_na_segunda(status):
    route = respx.post(RESEND_URL).mock(
        side_effect=[httpx.Response(status), httpx.Response(200, json={"id": "x"})]
    )
    assert get_connection(BACKEND).send_messages([message()]) == 1
    assert route.call_count == 2


@respx.mock
def test_retry_apos_timeout_e_sucesso_na_segunda():
    route = respx.post(RESEND_URL).mock(
        side_effect=[httpx.ReadTimeout("lento"), httpx.Response(200, json={})]
    )
    assert get_connection(BACKEND).send_messages([message()]) == 1
    assert route.call_count == 2


@respx.mock
def test_5xx_persistente_para_apos_duas_tentativas():
    route = respx.post(RESEND_URL).mock(return_value=httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        get_connection(BACKEND).send_messages([message()])
    assert route.call_count == 2


@respx.mock
@pytest.mark.parametrize("status", [400, 401, 403, 422])
def test_4xx_nao_tem_retry(status):
    route = respx.post(RESEND_URL).mock(return_value=httpx.Response(status))
    with pytest.raises(httpx.HTTPStatusError):
        get_connection(BACKEND).send_messages([message()])
    assert route.call_count == 1


def test_timeout_configurado():
    from apps.core.email import TIMEOUT

    assert (TIMEOUT.connect, TIMEOUT.read) == (3.0, 8.0)


@respx.mock
def test_reset_usa_o_backend_resend(settings, user):
    from rest_framework.test import APIClient

    settings.EMAIL_BACKEND = BACKEND
    route = respx.post(RESEND_URL).mock(return_value=httpx.Response(200, json={}))
    response = APIClient().post("/api/v1/auth/password/reset", {"email": user.email}, format="json")
    assert response.status_code == 200
    assert route.call_count == 1
    assert "/reset-password?uid=" in json.loads(route.calls.last.request.content)["text"]


@respx.mock
def test_reset_com_resend_fora_do_ar_responde_200(settings, user):
    from rest_framework.test import APIClient

    settings.EMAIL_BACKEND = BACKEND
    respx.post(RESEND_URL).mock(return_value=httpx.Response(500))
    response = APIClient().post("/api/v1/auth/password/reset", {"email": user.email}, format="json")
    assert response.status_code == 200
