"""Validacao pura das opcoes de complemento (sem acesso ao banco)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from rest_framework import status

from apps.core.exceptions import DomainError
from apps.core.text import has_unstorable_chars, normalize_key

MAX_OPTIONS = 50
MAX_OPTION_NAME_LENGTH = 120
MAX_OPTION_PRICE_CENTS = 10_000_000
COMPLEMENT_INVALID = "COMPLEMENT_INVALID"


class ComplementInvalidError(DomainError):
    """400 `{ok:false, code:"COMPLEMENT_INVALID", message}`."""

    def __init__(self, message: str) -> None:
        super().__init__(COMPLEMENT_INVALID, message, status_code=status.HTTP_400_BAD_REQUEST)


def duplicate_message(name: str) -> str:
    return f'O complemento possui opções com o mesmo nome: "{name}".'


@dataclass(frozen=True)
class OptionData:
    name: str  # ja sem espacos nas pontas
    price_cents: int
    available: bool
    id: uuid.UUID | None


def find_duplicate_option_name(names: list[str]) -> str | None:
    """Nome (strip) da PRIMEIRA ocorrencia do primeiro nome repetido por chave NFC+strip+lower.
    Nomes vazios (ou so espacos) sao ignorados."""
    seen: dict[str, str] = {}
    for name in names:
        key = normalize_key(name)
        if key == "":
            continue
        if key in seen:
            return seen[key]
        seen[key] = name.strip()
    return None


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_id(raw: Any) -> uuid.UUID | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ComplementInvalidError("Id da opção inválido.")
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise ComplementInvalidError("Id da opção inválido.") from exc


def parse_options(raw: Any) -> list[OptionData]:
    """Valida o payload de `options` e devolve dados tipados; qualquer problema vira
    COMPLEMENT_INVALID (400)."""
    if not isinstance(raw, list):
        raise ComplementInvalidError("options inválido.")
    if len(raw) > MAX_OPTIONS:
        raise ComplementInvalidError(f"O complemento aceita no máximo {MAX_OPTIONS} opções.")
    options: list[OptionData] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ComplementInvalidError("Nome da opção inválido.")
        if has_unstorable_chars(item["name"]):
            raise ComplementInvalidError("Nome da opção inválido.")
        name = item["name"].strip()
        if len(name) > MAX_OPTION_NAME_LENGTH:
            raise ComplementInvalidError(
                f"O nome da opção aceita no máximo {MAX_OPTION_NAME_LENGTH} caracteres."
            )
        price = item.get("price", 0)
        if not _is_int(price) or not 0 <= price <= MAX_OPTION_PRICE_CENTS:
            raise ComplementInvalidError("Preço da opção inválido.")
        available = item.get("available", True)
        if not isinstance(available, bool):
            raise ComplementInvalidError("Disponibilidade da opção inválida.")
        options.append(OptionData(name, price, available, _parse_id(item.get("id"))))
    duplicate = find_duplicate_option_name([o.name for o in options])
    if duplicate is not None:
        raise ComplementInvalidError(duplicate_message(duplicate))
    return options
