import pytest

URL = "/api/v1/store"
JSON_ROUTES = [
    ("put", "/api/v1/store"),
    ("put", "/api/v1/store/opening-hours"),
    ("put", "/api/v1/store/scheduled-pauses"),
    ("put", "/api/v1/store/settings"),
    ("put", "/api/v1/store/delivery-area"),
]


@pytest.mark.parametrize(("method", "url"), JSON_ROUTES)
def test_multipart_nas_rotas_json_retorna_415(auth_client, method, url):
    response = getattr(auth_client, method)(url, {"restaurantName": "x"}, format="multipart")
    assert response.status_code == 415
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_form_urlencoded_tambem_415(auth_client):
    response = auth_client.put(
        URL, "restaurantName=x", content_type="application/x-www-form-urlencoded"
    )
    assert response.status_code == 415


def test_json_profundamente_aninhado_vira_400_e_nao_500(auth_client):
    deep = "[" * 100_000 + "]" * 100_000
    response = auth_client.put(URL, deep, content_type="application/json")
    assert response.status_code == 400
    assert response.json()["code"] == "PARSE_ERROR"


def test_objeto_profundamente_aninhado_vira_400(auth_client):
    deep = '{"a":' * 5_000 + "1" + "}" * 5_000
    response = auth_client.put(URL, deep, content_type="application/json")
    assert response.status_code == 400


def test_camel_case_continua_funcionando(auth_client, store):
    response = auth_client.put(URL, {"restaurantName": "Camel"}, format="json")
    assert response.status_code == 200
    store.refresh_from_db()
    assert store.restaurant_name == "Camel"
