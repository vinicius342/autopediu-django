import pytest

from apps.customers.services.phone import (
    PHONE_ERROR,
    digits_only,
    normalize_phone,
    try_normalize_phone,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("11999990001", "11999990001"),
        ("(11) 99999-0001", "11999990001"),
        ("+55 (11) 99999-0001", "5511999990001"),
        ("1199999000", "1199999000"),
        ("  11 9999 90001 ", "11999990001"),
    ],
)
def test_normaliza_e_remove_mascara(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "123",
        "(11) 9999-000",
        "1" * 14,
        "abcdefghijk",
        "",
        "x" * 41,
        11999990001,
        None,
        {"a": 1},
        ["1"],
        "١١٩٩٩٩٩٠٠٠١",
    ],  # digitos arabes nao contam
)
def test_telefone_invalido_levanta(raw):
    with pytest.raises(ValueError, match="phoneNumber inválido"):
        normalize_phone(raw)
    assert try_normalize_phone(raw) is None


def test_limites_10_e_13_digitos():
    assert normalize_phone("1" * 10) and normalize_phone("1" * 13)
    assert PHONE_ERROR.startswith("phoneNumber")


def test_digits_only_e_tolerante():
    assert digits_only("(11) 9") == "119"
    assert digits_only(None) == "" and digits_only(5) == ""
    assert digits_only("9" * 100) == "9" * 40
