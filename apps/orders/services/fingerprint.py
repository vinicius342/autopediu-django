"""Impressao digital do conteudo do pedido (reenvio com o mesmo `clientRequestId`).

Porte de `orderFingerprint.ts`. Nunca levanta excecao. Entram no hash: cliente, tipo de entrega,
endereco (so delivery), pagamento, troco (so cash) e itens (produto, quantidade, complementos
ordenados com opcoes de quantidade > 0, sabores ordenados). Ficam FORA: observacoes, nome,
telefone, total e precos (o servidor recalcula). Ids sao comparados em minusculas, entao
"ABC..." e "abc..." sao o mesmo pedido.

Nao precisa bater com o hash do backend anterior (nao ha dados legados): inteiros sao
normalizados para `int` e o JSON e compacto, sem escapar acentos.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Any

from apps.catalog.services.complement_rules import js_number


def _rec(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _id(value: Any) -> str:
    if isinstance(value, str):
        return value.lower()
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return ""


def _number(value: Any) -> int | float | None:
    """Numero finito (inteiro normalizado) ou None."""
    number = js_number(value)
    if number is None or (isinstance(number, float) and not math.isfinite(number)):
        return None
    if isinstance(number, float) and number.is_integer():
        return int(number)
    return number


def _item(raw: Any) -> list[Any]:
    item = _rec(raw)
    complements: list[tuple[str, list[tuple[str, int | float]]]] = []
    raw_complements = item.get("complements")
    for entry in raw_complements if isinstance(raw_complements, list) else []:
        comp = _rec(entry)
        raw_options = comp.get("options")
        options: list[tuple[str, int | float]] = []
        for option in raw_options if isinstance(raw_options, list) else []:
            quantity = _number(_rec(option).get("quantity"))
            if quantity is not None and quantity > 0:
                options.append((_text(_rec(option).get("name")), quantity))
        if options:
            options.sort()
            complements.append((_id(comp.get("id")), options))
    complements.sort(key=lambda c: c[0])

    raw_flavors = item.get("flavor_ids")
    flavors = sorted(_id(f) for f in (raw_flavors if isinstance(raw_flavors, list) else []))
    return [_id(item.get("product_id")), _number(item.get("quantity")), complements, flavors]


def compute_request_fingerprint(raw: Any) -> str:
    """sha256 hex (64 caracteres) do conteudo relevante do pedido (corpo ja com chaves em
    snake_case, como entregue pelo parser)."""
    try:
        data = _rec(raw)
        customer_id = _id(data.get("customer_id")).strip()[:128]
        delivery_type = _text(data.get("delivery_type"))
        address_id = ""
        if delivery_type == "delivery":
            address_id = _id(data.get("address_id")) or _id(_rec(data.get("address")).get("id"))
        payment_method = _text(data.get("payment_method"))
        change_value = _text(data.get("change_value")).strip() if payment_method == "cash" else ""
        raw_items = data.get("items")
        items = [_item(i) for i in (raw_items if isinstance(raw_items, list) else [])]
        payload = json.dumps(
            ["v1", customer_id, delivery_type, address_id, payment_method, change_value, items],
            separators=(",", ":"),
            ensure_ascii=False,
        )
        digest_input = payload.encode()
    except (ValueError, TypeError, RecursionError, UnicodeEncodeError):
        digest_input = b'["v1","malformed"]'
    return hashlib.sha256(digest_input).hexdigest()
