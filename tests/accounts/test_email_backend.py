import json

import httpx
import pytest
import respx
from django.core.mail import EmailMessage, get_connection

from apps.core.email import RESEND_URL

BACKEND = "apps.core.email.ResendEmailBackend"


@pytest.fixture(autouse=True)
def _resend_settings(settings):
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
def test_timeout_levanta_sem_fail_silently():
    respx.post(RESEND_URL).mock(side_effect=httpx.ConnectTimeout("lento"))
    with pytest.raises(httpx.ConnectTimeout):
        get_connection(BACKEND).send_messages([message()])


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
