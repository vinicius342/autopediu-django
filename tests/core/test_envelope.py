import pytest

pytestmark = pytest.mark.urls("tests.urls")


def test_sucesso_embrulha_em_ok_data_e_camel_case(api_client):
    response = api_client.get("/t/ok")
    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "data": {"restaurantName": "Pizzaria", "pricesBySizeId": {"aB": 1}},
    }


def test_201_tambem_embrulha(api_client):
    response = api_client.post("/t/ok", {}, format="json")
    assert response.status_code == 201
    assert response.json() == {"ok": True, "data": {"id": 1}}


def test_204_sem_corpo(api_client):
    response = api_client.delete("/t/ok")
    assert response.status_code == 204
    assert response.content == b""


def test_validacao_gera_validation_error_com_errors(api_client):
    response = api_client.post("/t/validation", {"restaurantName": "muito longo"}, format="json")
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "VALIDATION_ERROR"
    assert set(body["errors"]) == {"restaurantName", "phone"}
    assert body["message"] == body["errors"]["restaurantName"][0]


def test_erro_de_dominio_com_campo_error_e_extras_camel_case(api_client):
    response = api_client.get("/t/domain")
    assert response.status_code == 409
    assert response.json() == {
        "ok": False,
        "code": "PRICE_CHANGED",
        "error": "O valor mudou.",
        "total": 1234,
        "acceptedPaymentMethods": ["pix"],
    }


def test_throttle_gera_429_rate_limited(api_client, settings):
    from rest_framework.throttling import AnonRateThrottle

    AnonRateThrottle.THROTTLE_RATES = {**AnonRateThrottle.THROTTLE_RATES, "anon": "1/min"}
    try:
        assert api_client.get("/t/ok").status_code == 200
        response = api_client.get("/t/ok")
    finally:
        AnonRateThrottle.THROTTLE_RATES = {**AnonRateThrottle.THROTTLE_RATES, "anon": "120/min"}
    assert response.status_code == 429
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "RATE_LIMITED"
    assert body["retryAfter"] >= 1
    assert response["Retry-After"] == str(body["retryAfter"])


def test_rota_inexistente_retorna_json_404(client):
    response = client.get("/nao-existe")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_excecao_inesperada_retorna_500_json(django_user_model):
    from rest_framework.test import APIClient

    response = APIClient(raise_request_exception=False).get("/t/boom")
    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_ERROR"


def test_parse_error_tem_mensagem_fixa(api_client):
    response = api_client.post("/t/validation", "{nao e json", content_type="application/json")
    assert response.status_code == 400
    assert response.json() == {
        "ok": False,
        "code": "PARSE_ERROR",
        "message": "Corpo da requisição malformado.",
    }


def test_options_nao_expoe_metadata(api_client):
    response = api_client.options("/t/ok")
    assert response.status_code == 405


def test_handlers_400_e_403_em_json(rf):
    from apps.core import views

    bad = views.bad_request(rf.get("/"))
    forbidden = views.permission_denied(rf.get("/"))
    assert (bad.status_code, forbidden.status_code) == (400, 403)
    assert b'"ok": false' in bad.content or b'"ok":false' in bad.content
    assert b"FORBIDDEN" in forbidden.content
