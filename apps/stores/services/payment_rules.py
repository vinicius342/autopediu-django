"""Formas de pagamento da loja: padroes, normalizacao e regra de aceite (funcoes puras).

Estrutura (chaves gravadas em snake_case; a leitura tambem aceita camelCase, ex.: dados
importados do Firestore; o renderer devolve camelCase):
`cash{enabled}`, `card|credit|debit{enabled, adjustment{enabled,type,value_type,value}}`,
`pix{enabled, pix_data{name,key_type,key}}`.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

ORDER_PAYMENT_METHODS = ("credit_card", "debit_card", "pix", "cash")

_DEFAULT_ADJUSTMENT: dict[str, Any] = {
    "enabled": False,
    "type": "surcharge",
    "value_type": "percentage",
    "value": 0.0,
}

DEFAULT_PAYMENT_METHODS: dict[str, Any] = {
    "cash": {"enabled": True},
    "card": {"enabled": True, "adjustment": _DEFAULT_ADJUSTMENT},
    "credit": {"enabled": True, "adjustment": _DEFAULT_ADJUSTMENT},
    "debit": {"enabled": True, "adjustment": _DEFAULT_ADJUSTMENT},
    "pix": {"enabled": True, "pix_data": {"name": "", "key_type": "cpf", "key": ""}},
}


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _pick(mapping: Mapping[str, Any], snake_key: str) -> Any:
    """Le a chave em snake_case ou, se ausente, em camelCase (ex.: `pix_data` / `pixData`)."""
    if snake_key in mapping:
        return mapping[snake_key]
    head, *tail = snake_key.split("_")
    return mapping.get(head + "".join(part.capitalize() for part in tail))


def _flag(value: object, default: bool) -> bool:
    return default if value is None else bool(value)


def _number(value: object, default: float) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def normalize_payment_methods(raw: object) -> dict[str, Any]:
    """Completa o que faltar com os padroes (tudo habilitado). Nunca lanca."""
    data = _mapping(raw)
    default_adj = _DEFAULT_ADJUSTMENT

    def with_adjustment(key: str) -> dict[str, Any]:
        method = _mapping(data.get(key))
        adj = _mapping(method.get("adjustment"))
        return {
            "enabled": _flag(method.get("enabled"), True),
            "adjustment": {
                "enabled": _flag(adj.get("enabled"), default_adj["enabled"]),
                "type": adj.get("type") or default_adj["type"],
                "value_type": _pick(adj, "value_type") or default_adj["value_type"],
                "value": _number(adj.get("value"), default_adj["value"]),
            },
        }

    pix = _mapping(data.get("pix"))
    pix_data = _mapping(_pick(pix, "pix_data"))
    default_pix = DEFAULT_PAYMENT_METHODS["pix"]["pix_data"]
    return {
        "cash": {"enabled": _flag(_mapping(data.get("cash")).get("enabled"), True)},
        "card": with_adjustment("card"),
        "credit": with_adjustment("credit"),
        "debit": with_adjustment("debit"),
        "pix": {
            "enabled": _flag(pix.get("enabled"), True),
            "pix_data": {
                "name": str(pix_data.get("name") if pix_data.get("name") is not None else ""),
                "key_type": _pick(pix_data, "key_type") or default_pix["key_type"],
                "key": str(pix_data.get("key") if pix_data.get("key") is not None else ""),
            },
        },
    }


def default_payment_methods() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_PAYMENT_METHODS)


def get_accepted_payment_methods(payment_methods: object) -> list[str]:
    """Formas aceitas pela loja, em ordem fixa (credit_card, debit_card, pix, cash).

    `payment_methods` ausente ou parcial = padroes (tudo habilitado). `card` e a chave geral de
    cartao: desligado bloqueia credito e debito. `adjustment` (acrescimo/desconto) NAO e aplicado
    ao total (D15).
    """
    pm = normalize_payment_methods(payment_methods)

    def on(key: str) -> bool:
        return pm[key]["enabled"] is True

    accepted = {
        "credit_card": on("card") and on("credit"),
        "debit_card": on("card") and on("debit"),
        "pix": on("pix"),
        "cash": on("cash"),
    }
    return [method for method in ORDER_PAYMENT_METHODS if accepted[method]]
