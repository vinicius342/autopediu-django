"""CORS: o front (outra origem) precisa ler ETag, X-Request-ID e Retry-After."""

ORIGIN = "http://localhost:5173"


def test_resposta_expoe_headers_lidos_pelo_front(api_client, db):
    response = api_client.get("/api/v1/auth/me", HTTP_ORIGIN=ORIGIN)
    assert response["Access-Control-Allow-Origin"] == ORIGIN
    exposed = {h.strip().lower() for h in response["Access-Control-Expose-Headers"].split(",")}
    assert {"etag", "x-request-id", "retry-after"} <= exposed


def test_preflight_aceita_if_none_match_e_authorization(api_client, db):
    response = api_client.options(
        "/api/v1/billing/invoices/x",
        HTTP_ORIGIN=ORIGIN,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,if-none-match",
    )
    assert response.status_code == 200
    allowed = {h.strip().lower() for h in response["Access-Control-Allow-Headers"].split(",")}
    assert {"authorization", "if-none-match", "content-type"} <= allowed


def test_origem_desconhecida_nao_recebe_allow_origin(api_client, db):
    response = api_client.get("/api/v1/auth/me", HTTP_ORIGIN="https://evil.example.com")
    assert "Access-Control-Allow-Origin" not in response
