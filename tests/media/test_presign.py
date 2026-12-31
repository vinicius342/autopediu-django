"""Assinatura V4 por query string conferida com o exemplo oficial da documentacao do S3."""

from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from apps.media.presign import presign_url

# Exemplo "Authenticating Requests: Using Query Parameters" (credenciais de exemplo da AWS).
AWS_EXAMPLE = {
    "method": "GET",
    "scheme": "https",
    "host": "examplebucket.s3.amazonaws.com",
    "path": "/test.txt",
    "access_key": "AKIAIOSFODNN7EXAMPLE",
    "secret_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    "region": "us-east-1",
    "now": datetime(2013, 5, 24, tzinfo=UTC),
    "expires_in": 86400,
}
AWS_EXAMPLE_SIGNATURE = "aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"


def test_assinatura_bate_com_o_exemplo_da_aws():
    url = presign_url(**AWS_EXAMPLE)
    assert url == (
        "https://examplebucket.s3.amazonaws.com/test.txt"
        "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
        "&X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20130524%2Fus-east-1%2Fs3%2Faws4_request"
        "&X-Amz-Date=20130524T000000Z&X-Amz-Expires=86400&X-Amz-SignedHeaders=host"
        f"&X-Amz-Signature={AWS_EXAMPLE_SIGNATURE}"
    )


def test_headers_extras_entram_assinados_e_mudam_a_assinatura():
    base = presign_url(**{**AWS_EXAMPLE, "method": "PUT"})
    signed = presign_url(
        **{**AWS_EXAMPLE, "method": "PUT"},
        headers={"Content-Type": "image/png", "Content-Length": "10"},
    )
    query = parse_qs(urlsplit(signed).query)
    assert query["X-Amz-SignedHeaders"] == ["content-length;content-type;host"]
    assert query["X-Amz-Signature"] != parse_qs(urlsplit(base).query)["X-Amz-Signature"]
    other = presign_url(
        **{**AWS_EXAMPLE, "method": "PUT"},
        headers={"Content-Type": "image/png", "Content-Length": "11"},
    )
    assert parse_qs(urlsplit(other).query)["X-Amz-Signature"] != query["X-Amz-Signature"]


def test_caminho_e_codificado_preservando_barras():
    url = presign_url(**{**AWS_EXAMPLE, "path": "/bucket/pasta com espaço/a+b.png"})
    assert urlsplit(url).path == "/bucket/pasta%20com%20espa%C3%A7o/a%2Bb.png"
