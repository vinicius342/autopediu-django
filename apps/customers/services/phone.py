"""Telefone do cliente final: so digitos, 10 a 13 (porte de `normalizePhone`)."""

from __future__ import annotations

import re
from typing import Any

PHONE_ERROR = "phoneNumber inválido (10 a 13 dígitos)."
MAX_PHONE_INPUT = 40
_NON_DIGITS = re.compile(r"\D", re.ASCII)
_PHONE = re.compile(r"[0-9]{10,13}")


def normalize_phone(value: Any) -> str:
    """Remove a mascara ("(11) 99999-0001" -> "11999990001"). Levanta `ValueError` se nao for
    string de ate 40 caracteres ou se o resultado nao tiver 10 a 13 digitos."""
    if not isinstance(value, str) or len(value) > MAX_PHONE_INPUT:
        raise ValueError(PHONE_ERROR)
    digits = _NON_DIGITS.sub("", value)
    if not _PHONE.fullmatch(digits):
        raise ValueError(PHONE_ERROR)
    return digits


def try_normalize_phone(value: Any) -> str | None:
    try:
        return normalize_phone(value)
    except ValueError:
        return None


def digits_only(value: Any) -> str:
    """So os digitos (ate 40 caracteres de entrada), sem validar o tamanho: chave de throttle."""
    if not isinstance(value, str):
        return ""
    return _NON_DIGITS.sub("", value[:MAX_PHONE_INPUT])
