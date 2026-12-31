"""POST /uploads/images: URL PUT pre-assinada para o bucket (R2), sem rede."""

from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.cache import cache

URL = "/api/v1/uploads/images"
R2 = {
    "MEDIA_STORAGE_ENDPOINT_URL": "https://conta.r2.example.com",
    "MEDIA_STORAGE_BUCKET": "autopediu-img",
    "MEDIA_STORAGE_ACCESS_KEY_ID": "AKIDEXEMPLO",
    "MEDIA_STORAGE_SECRET_ACCESS_KEY": "segredo-de-teste",
    "MEDIA_PUBLIC_BASE_URL": "https://img.example.com",
    "MEDIA_STORAGE_REGION": "auto",
}
BODY = {"kind": "product", "contentType": "image/webp", "size": 123_456}


@pytest.fixture
def r2(settings):
    for name, value in R2.items():
        setattr(settings, name, value)
    return settings


def test_devolve_url_put_assinada_sob_o_prefixo_da_loja(r2, auth_client, store, monkeypatch):
    # Relogio fixo so na assinatura (o JWT do client usa a hora real).
    fixed = datetime(2026, 12, 31, 12, tzinfo=UTC)
    monkeypatch.setattr("apps.media.services.timezone.now", lambda: fixed)
    response = auth_client.post(URL, BODY, format="json")
    assert response.status_code == 201, response.json()
    data = response.json()["data"]
    assert set(data) == {"uploadUrl", "method", "contentType", "key", "publicUrl", "expiresIn"}
    assert data["method"] == "PUT"
    assert data["contentType"] == "image/webp"
    assert data["expiresIn"] == 300
    key = data["key"]
    assert key.startswith(f"stores/{store.pk}/product/")
    assert key.endswith(".webp")
    assert data["publicUrl"] == f"https://img.example.com/{key}"

    parts = urlsplit(data["uploadUrl"])
    assert (parts.scheme, parts.netloc) == ("https", "conta.r2.example.com")
    assert parts.path == f"/autopediu-img/{key}"
    query = parse_qs(parts.query)
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert query["X-Amz-Credential"] == ["AKIDEXEMPLO/20261231/auto/s3/aws4_request"]
    assert query["X-Amz-Date"] == ["20261231T120000Z"]
    assert query["X-Amz-Expires"] == ["300"]
    assert query["X-Amz-SignedHeaders"] == ["content-length;content-type;host"]
    assert len(query["X-Amz-Signature"][0]) == 64
    # O segredo nunca aparece na resposta.
    assert "segredo-de-teste" not in response.content.decode()


def test_cada_envio_ganha_chave_nova(r2, auth_client):
    first = auth_client.post(URL, BODY, format="json").json()["data"]["key"]
    second = auth_client.post(URL, BODY, format="json").json()["data"]["key"]
    assert first != second


@pytest.mark.parametrize(
    ("content_type", "extension"),
    [("image/jpeg", "jpg"), ("image/png", "png"), ("image/webp", "webp")],
)
def test_extensao_segue_o_tipo(r2, auth_client, content_type, extension):
    body = {**BODY, "kind": "logo", "contentType": content_type}
    data = auth_client.post(URL, body, format="json").json()["data"]
    assert data["key"].endswith(f".{extension}")
    assert "/logo/" in data["key"]


@pytest.mark.parametrize(
    ("body", "campo"),
    [
        ({**BODY, "contentType": "image/gif"}, "contentType"),
        ({**BODY, "contentType": "image/svg+xml"}, "contentType"),
        ({**BODY, "contentType": "text/html"}, "contentType"),
        ({**BODY, "size": 2 * 1024 * 1024 + 1}, "size"),
        ({**BODY, "size": 0}, "size"),
        ({**BODY, "size": "abc"}, "size"),
        ({**BODY, "kind": "../outra-loja"}, "kind"),
        ({**BODY, "kind": "avatar"}, "kind"),
        ({"contentType": "image/png", "size": 10}, "kind"),
    ],
)
def test_valida_tipo_tamanho_e_destino(r2, auth_client, body, campo):
    response = auth_client.post(URL, body, format="json")
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "VALIDATION_ERROR"
    assert campo in payload["errors"]


def test_tamanho_maximo_exato_e_aceito(r2, auth_client):
    response = auth_client.post(URL, {**BODY, "size": 2 * 1024 * 1024}, format="json")
    assert response.status_code == 201


def test_mensagem_de_tipo_invalido_e_amigavel(r2, auth_client):
    response = auth_client.post(URL, {**BODY, "contentType": "image/gif"}, format="json")
    assert response.json()["message"] == "Tipo de imagem inválido. Use JPG, PNG ou WebP."


@pytest.mark.parametrize("ausente", sorted(set(R2) - {"MEDIA_STORAGE_REGION"}))
def test_sem_bucket_configurado_responde_503(r2, auth_client, ausente):
    setattr(r2, ausente, "")
    response = auth_client.post(URL, BODY, format="json")
    assert response.status_code == 503
    assert response.json()["code"] == "UPLOAD_UNAVAILABLE"


def test_endpoint_invalido_responde_503(r2, auth_client):
    r2.MEDIA_STORAGE_ENDPOINT_URL = "conta.r2.example.com"
    response = auth_client.post(URL, BODY, format="json")
    assert response.status_code == 503


def test_lojas_diferentes_tem_prefixos_diferentes(
    r2, auth_client, other_client, store, other_store
):
    mine = auth_client.post(URL, BODY, format="json").json()["data"]["key"]
    theirs = other_client.post(URL, BODY, format="json").json()["data"]["key"]
    assert mine.startswith(f"stores/{store.pk}/")
    assert theirs.startswith(f"stores/{other_store.pk}/")


def test_sem_token_da_401(r2, api_client):
    response = api_client.post(URL, BODY, format="json")
    assert response.status_code == 401


def test_usuario_sem_loja_da_403(r2, api_client):
    from tests.factories import UserFactory
    from tests.utils import authenticate

    client = authenticate(api_client, UserFactory())
    response = client.post(URL, BODY, format="json")
    assert response.status_code == 403


@pytest.mark.parametrize("method", ["get", "put", "patch", "delete"])
def test_so_aceita_post(r2, auth_client, method):
    response = getattr(auth_client, method)(URL, BODY, format="json")
    assert response.status_code == 405


def test_throttle_por_usuario(r2, auth_client):
    cache.clear()
    for i in range(30):
        assert auth_client.post(URL, BODY, format="json").status_code == 201, i
    response = auth_client.post(URL, BODY, format="json")
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
