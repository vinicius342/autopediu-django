import re


def test_gera_request_id_quando_ausente(client):
    response = client.get("/healthz")
    assert re.fullmatch(r"[0-9a-f]{32}", response["X-Request-ID"])


def test_propaga_request_id_valido(client):
    response = client.get("/healthz", headers={"X-Request-ID": "abc-12345678"})
    assert response["X-Request-ID"] == "abc-12345678"


def test_descarta_request_id_invalido(client):
    response = client.get("/healthz", headers={"X-Request-ID": "x y\t!"})
    assert response["X-Request-ID"] != "x y\t!"
    assert re.fullmatch(r"[0-9a-f]{32}", response["X-Request-ID"])


def test_request_id_presente_em_404(client):
    assert "X-Request-ID" in client.get("/nao-existe")


def test_descarta_request_id_com_newline_final(rf):
    from apps.core.middleware import RequestIdMiddleware

    middleware = RequestIdMiddleware(lambda request: __import__("django.http").http.HttpResponse())
    request = rf.get("/", HTTP_X_REQUEST_ID="abcdefgh12\n")
    response = middleware(request)
    assert response["X-Request-ID"] != "abcdefgh12\n"
    assert re.fullmatch(r"[0-9a-f]{32}", response["X-Request-ID"])
