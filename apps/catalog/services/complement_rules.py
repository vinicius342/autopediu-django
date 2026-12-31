"""Regras de selecao de complementos de um item de pedido (porte de `complementRules.ts` e do
trecho de complementos de `orderPricing.ts`).

Interface sem Request: entradas simples (ids e o payload bruto do item) e saida tipada. O service
de pedido (F3) converte `ComplementSelectionError` em 400 ORDER_INVALID com a mesma mensagem.

Regras:
- aplicaveis = da loja, `available`, e vinculados a pizza (item pizza) OU ao produto/categoria
  (item comum);
- opcao casada por nome exato, existente e disponivel; quantity inteira 1..99; o preco vem
  SEMPRE do banco; total = soma(price * quantity), sem multiplicar pela quantidade do item;
- complemento sem nenhuma opcao com quantity > 0 e ignorado (o front envia todos);
- `required ? min..max : <= max` (min padrao 0, max padrao 99) sobre TODOS os aplicaveis.
"""

from __future__ import annotations

import math
import re
import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Q

from apps.catalog.complement_selectors import complement_queryset
from apps.catalog.models import Complement

MAX_COMPLEMENTS_PER_ITEM = 20
MAX_OPTIONS_PER_COMPLEMENT = 50
MAX_OPTION_QUANTITY = 99
DEFAULT_MAX = 99

# Decimal ASCII como o `Number()` do JS. DIVERGE do JS de proposito: hex/binario/octal
# ("0x10", "0b1", "0o7") sao rejeitados (o `Number()` os aceita). re.ASCII: `\d` nao casa
# digitos Unicode (que o `float()` do Python aceitaria). "Infinity" e tratado a parte.
_NUMERIC_STRING = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", re.ASCII)
_INFINITY_STRING = re.compile(r"([+-]?)Infinity", re.ASCII)
# WhiteSpace + LineTerminator do ECMAScript (o que o `trim()`/`Number()` do JS descarta).
_JS_SPACE = (
    " \t\n\r\v\f\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
    "\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)


class ComplementSelectionError(ValueError):
    """Selecao de complementos invalida; `str(exc)` e a mensagem para o cliente."""


@dataclass(frozen=True)
class ComplementRule:
    id: str
    name: str
    required: bool = False
    min_quantity: int | None = None
    max_quantity: int | None = None


@dataclass(frozen=True)
class PricedOption:
    name: str
    price_cents: int
    quantity: int


@dataclass(frozen=True)
class PricedComplement:
    id: str
    name: str
    options: list[PricedOption] = field(default_factory=list)


@dataclass(frozen=True)
class PricedComplements:
    complements: list[PricedComplement]
    total_cents: int


def validate_complement_selection(
    rules: list[ComplementRule], selected_qty_by_id: dict[str, int]
) -> str | None:
    """Mensagem do primeiro complemento que viola min/max, ou None se tudo certo."""
    for rule in rules:
        total = selected_qty_by_id.get(rule.id, 0)
        minimum = rule.min_quantity if rule.min_quantity is not None else 0
        maximum = rule.max_quantity if rule.max_quantity is not None else DEFAULT_MAX
        invalid = (total < minimum or total > maximum) if rule.required else total > maximum
        if invalid:
            return f'Selecione de {minimum} a {maximum} opção(ões) em "{rule.name}".'
    return None


def applicable_complements(
    store_id: uuid.UUID,
    *,
    pizza_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
) -> list[Complement]:
    """Complementos do item: pizza -> so os da pizza; comum -> produto OU categoria."""
    if pizza_id is not None:
        link = Q(pizzas=pizza_id)
    else:
        link = Q(pk__in=[])
        if product_id is not None:
            link = Q(products=product_id)
        if category_id is not None:
            link = link | Q(categories=category_id)
    queryset = complement_queryset().filter(link, store_id=store_id).exclude(available=False)
    return list(queryset.distinct().order_by("name", "id"))


class ComplementCatalog:
    """Complementos aplicaveis a VARIOS itens carregados de uma vez (queries fixas, qualquer que
    seja o numero de itens). `applicable` filtra em memoria com a mesma regra de
    `applicable_complements`."""

    def __init__(
        self,
        store_id: uuid.UUID,
        *,
        pizza_ids: Collection[uuid.UUID] = (),
        product_ids: Collection[uuid.UUID] = (),
        category_ids: Collection[uuid.UUID] = (),
    ) -> None:
        link = Q(pizzas__in=list(pizza_ids))
        link |= Q(products__in=list(product_ids)) | Q(categories__in=list(category_ids))
        queryset = complement_queryset(store_id).filter(link, store_id=store_id)
        self._complements = list(
            queryset.exclude(available=False).distinct().order_by("name", "id")
        )

    def applicable(
        self,
        *,
        pizza_id: uuid.UUID | None = None,
        product_id: uuid.UUID | None = None,
        category_id: uuid.UUID | None = None,
    ) -> list[Complement]:
        if pizza_id is not None:
            return [c for c in self._complements if any(p.pk == pizza_id for p in c.pizzas.all())]
        return [
            c
            for c in self._complements
            if (product_id is not None and any(p.pk == product_id for p in c.products.all()))
            or (category_id is not None and any(k.pk == category_id for k in c.categories.all()))
        ]


def js_number(value: Any) -> int | float | None:
    """Equivalente a `Number(x)` do front para number/string; None se nao for numero."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return value
    if isinstance(value, str):
        text = value.strip(_JS_SPACE)
        if text == "":
            return 0
        if _NUMERIC_STRING.fullmatch(text):
            return float(text)
        infinity = _INFINITY_STRING.fullmatch(text)
        if (
            infinity
        ):  # `Number("Infinity")` e +Infinity: conta como selecionado, e a quantidade falha
            return -math.inf if infinity.group(1) == "-" else math.inf
        return math.nan  # inf, nan, 0x10, "abc"...
    return None


def _quantity(value: Any) -> int:
    number = js_number(value)
    if (
        number is None
        or (isinstance(number, float) and not (math.isfinite(number) and number.is_integer()))
        or not 1 <= number <= MAX_OPTION_QUANTITY
    ):
        raise ComplementSelectionError("Quantidade do complemento inválido.")
    return int(number)


def precheck_complements(raw: Any) -> list[dict[str, Any]]:
    """Validacoes de formato e limites, SEM acesso ao banco (como o `precheckItems` do TS): o
    service de pedido deve chama-la para todos os itens antes de qualquer leitura.

    Devolve as entradas (dicts) validadas; `None` vira lista vazia.
    """
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_COMPLEMENTS_PER_ITEM:
        raise ComplementSelectionError("Complementos inválidos.")
    seen: set[uuid.UUID] = set()
    entries: list[dict[str, Any]] = []
    for entry in raw:
        entry_id = _parse_uuid(entry.get("id") if isinstance(entry, dict) else None)
        if entry_id is None:
            raise ComplementSelectionError("Complemento inválido.")
        if entry_id in seen:
            raise ComplementSelectionError("Complemento duplicado no item.")
        seen.add(entry_id)
        # Ausente passa; `null` (ou nao-lista, ou lista demais) e invalido, como no TS.
        if "options" in entry:
            options = entry["options"]
            if not isinstance(options, list) or len(options) > MAX_OPTIONS_PER_COMPLEMENT:
                raise ComplementSelectionError("Opções de complemento inválidas.")
        entries.append(entry)
    return entries


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _selected_options(entry: dict[str, Any]) -> list[dict[str, Any]]:
    selected = []
    for option in entry.get("options") or []:
        if not isinstance(option, dict):
            continue
        number = js_number(option.get("quantity"))
        if number is not None and number > 0:
            selected.append(option)
    return selected


def price_complements(
    store_id: uuid.UUID,
    raw_complements: Any,
    *,
    pizza_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    catalog: ComplementCatalog | None = None,
) -> PricedComplements:
    """Valida a selecao do cliente contra o banco e calcula o total (sem quantidade do item).

    `raw_complements` e o `complements` bruto do item (`[{id, options:[{name, quantity}]}]`);
    precos enviados pelo cliente sao ignorados. Levanta `ComplementSelectionError`.
    """
    entries = precheck_complements(raw_complements)
    candidates = (
        catalog.applicable(pizza_id=pizza_id, product_id=product_id, category_id=category_id)
        if catalog is not None
        else applicable_complements(
            store_id, pizza_id=pizza_id, product_id=product_id, category_id=category_id
        )
    )
    applicable = {str(c.id): c for c in candidates}

    priced: list[PricedComplement] = []
    total = 0
    for entry in entries:
        selected = _selected_options(entry)
        if not selected:
            continue
        complement_id = str(uuid.UUID(entry["id"]))
        complement = applicable.get(complement_id)
        if complement is None:
            exists = Complement.objects.filter(
                pk=complement_id, store_id=store_id, available=True
            ).exists()
            raise ComplementSelectionError(
                "Complemento não pertence a este item."
                if exists
                else "Complemento inexistente ou indisponível."
            )
        by_name: dict[str, Any] = {}
        for stored in complement.options.all():
            by_name.setdefault(stored.name, stored)
        options: list[PricedOption] = []
        for option in selected:
            name = option.get("name")
            if not isinstance(name, str):
                raise ComplementSelectionError("Nome da opção inválido.")
            quantity = _quantity(option.get("quantity"))
            server_option = by_name.get(name)
            if server_option is None or not server_option.available:
                raise ComplementSelectionError(
                    f"Opção de complemento inexistente ou indisponível: {name}"
                )
            total += server_option.price_cents * quantity
            options.append(PricedOption(name, server_option.price_cents, quantity))
        priced.append(PricedComplement(complement_id, complement.name, options))

    selected_qty = {c.id: sum(o.quantity for o in c.options) for c in priced}
    rules = [
        ComplementRule(cid, c.name, c.required, c.min_quantity, c.max_quantity)
        for cid, c in applicable.items()
    ]
    message = validate_complement_selection(rules, selected_qty)
    if message is not None:
        raise ComplementSelectionError(message)
    return PricedComplements(priced, total)
