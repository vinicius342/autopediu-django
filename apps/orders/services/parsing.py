"""Leitura defensiva do corpo bruto do pedido (nada daqui lanca excecao nao tratada).

O corpo do pedido nao passa por serializer de campos: o contrato legado aceita quantidade como
string numerica, trunca textos longos, ignora campos extras e responde com os codigos
ORDER_INVALID/..., entao a validacao fica no service, na mesma ordem do backend anterior.
"""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

from apps.catalog.services.complement_rules import js_number
from apps.core.text import strip_unstorable_chars
from apps.orders.exceptions import OrderInvalidError

CLIENT_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,64}", re.ASCII)
CHANGE_VALUE = re.compile(r"[0-9]{1,9}", re.ASCII)
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", re.ASCII
)


def parse_uuid(value: Any) -> uuid.UUID | None:
    """UUID no formato canonico com hifens (qualquer caixa); outra coisa = None."""
    if isinstance(value, str) and _UUID.fullmatch(value):
        return uuid.UUID(value)
    return None


def require_uuid(value: Any, label: str) -> uuid.UUID:
    parsed = parse_uuid(value)
    if parsed is None:
        raise OrderInvalidError(f"{label} inválido.")
    return parsed


def to_int(value: Any, minimum: int, maximum: int, label: str) -> int:
    """Inteiro entre `minimum` e `maximum` vindo de numero ou string numerica (como `Number()`)."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise OrderInvalidError(f"{label} inválido.")
    number = js_number(value)
    if (
        number is None
        or (isinstance(number, float) and not (math.isfinite(number) and number.is_integer()))
        or not minimum <= number <= maximum
    ):
        raise OrderInvalidError(f"{label} inválido.")
    return int(number)


def limited_string(value: Any, maximum: int) -> str:
    """Texto aparado e truncado; nao-string vira vazio."""
    if not isinstance(value, str):
        return ""
    return strip_unstorable_chars(value).strip()[:maximum]


def truncated(value: Any, maximum: int) -> str:
    """Texto truncado, sem aparar (observacoes, como o legado); nao-string vira vazio."""
    return strip_unstorable_chars(value)[:maximum] if isinstance(value, str) else ""


def js_round(value: float) -> int:
    """`Math.round` do JS (meio para cima), nao o arredondamento bancario do Python."""
    return math.floor(value + 0.5)
