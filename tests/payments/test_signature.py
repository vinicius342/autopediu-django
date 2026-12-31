import hashlib
import hmac

import pytest

from apps.payments.mercadopago.signature import (
    build_manifest,
    is_timestamp_fresh,
    parse_signature_header,
    verify_signature,
)

SECRET = "segredo-de-teste"
NOW = 1_767_000_000_000  # ms


def _v1(manifest: str, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()


def _verify(header: str, *, data_id="PAY-ABC1", request_id="req-123", secret=SECRET, now=NOW):
    return verify_signature(
        secret=secret,
        signature_header=header,
        request_id=request_id,
        data_id=data_id,
        now_ms=now,
    )


def _header(ts: int | str = NOW, data_id="PAY-ABC1", request_id="req-123", secret=SECRET):
    return f"ts={ts},v1={_v1(build_manifest(data_id, request_id, str(ts)), secret)}"


def test_manifest_documentado_pelo_mp_com_id_minusculo():
    assert build_manifest("PAY-ABC1", "req", "1") == "id:pay-abc1;request-id:req;ts:1;"
    assert build_manifest("", "req", "1") == "request-id:req;ts:1;"
    assert build_manifest("", "", "") == ";"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ts=1,v1=abc", ("1", "abc")),
        (" v1 = abc , ts = 1 ", ("1", "abc")),
        ("ts=1,v1=abc,v2=zzz", ("1", "abc")),
        ("ts=1", None),
        ("v1=abc", None),
        ("lixo", None),
        ("", None),
        ("ts=,v1=abc", None),
        ("=1,v1=abc", None),
    ],
)
def test_parse_signature_header(value, expected):
    assert parse_signature_header(value) == expected


@pytest.mark.parametrize(
    ("ts", "fresh"),
    [
        (str(NOW), True),
        (str(NOW - 4 * 60_000), True),
        (str(NOW - 5 * 60_000), True),
        (str(NOW - 5 * 60_000 - 1), False),
        (str(NOW + 4 * 60_000), True),
        (str(NOW + 6 * 60_000), False),
        (str(NOW // 1000), True),  # segundos
        (str(NOW // 1000 - 6 * 60), False),
        ("0", False),
        ("-1", False),
        ("abc", False),
        ("1e12", False),
        ("\uff11\uff12\uff13", False),  # digitos nao ASCII (fullwidth)
        ("", False),
    ],
)
def test_tolerancia_do_timestamp(ts, fresh):
    assert is_timestamp_fresh(ts, NOW) is fresh


def test_assinatura_valida_e_hex_maiusculo():
    header = _header()
    assert _verify(header) is True
    ts, v1 = header.split(",")
    assert _verify(f"{ts},v1={v1.removeprefix('v1=').upper()}") is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"secret": "outro"},
        {"data_id": "OUTRO"},
        {"request_id": "req-B"},
        {"request_id": ""},
        {"secret": ""},
        {"now": NOW + 10 * 60_000},
    ],
)
def test_assinatura_invalida(kwargs):
    assert _verify(_header(), **kwargs) is False


@pytest.mark.parametrize(
    "header",
    [
        "",
        "lixo",
        f"ts={NOW},v1={'0' * 64}",
        f"ts={NOW},v1=abc",
        f"ts={NOW},v1=ção",  # nao ASCII nao derruba o compare_digest
    ],
)
def test_header_malformado_ou_hmac_errado(header):
    assert _verify(header) is False


def test_data_id_comparado_em_minusculas():
    assert _verify(_header(data_id="pay-abc1"), data_id="PAY-ABC1") is True


def test_tolerancia_configuravel():
    old = str(NOW - 15 * 60_000)
    assert is_timestamp_fresh(old, NOW) is False
    assert is_timestamp_fresh(old, NOW, tolerance_ms=20 * 60_000) is True
    assert _verify(_header(ts=old)) is False
    assert (
        verify_signature(
            secret=SECRET,
            signature_header=_header(ts=old),
            request_id="req-123",
            data_id="PAY-ABC1",
            now_ms=NOW,
            tolerance_ms=20 * 60_000,
        )
        is True
    )
