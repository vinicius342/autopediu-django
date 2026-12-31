"""Recalculo do pedido no servidor (porte de `orderPricing.ts`).

Tudo que o cliente envia sobre preco, nome, frete, endereco e total e DESCARTADO: itens, endereco,
frete e total saem do banco. A ordem das validacoes e a mesma do backend anterior (a precedencia
de erros e testada). Dinheiro em centavos inteiros; complementos NAO multiplicam pela quantidade.
"""

from __future__ import annotations

import math
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from apps.catalog.models import PizzaSize, Product
from apps.catalog.services.complement_rules import (
    ComplementCatalog,
    ComplementSelectionError,
    PricedComplements,
    precheck_complements,
    price_complements,
)
from apps.core.text import normalize_key
from apps.customers.models import Address, Customer
from apps.orders import selectors
from apps.orders.exceptions import CategoryUnavailableError, OrderInvalidError, PriceChangedError
from apps.stores.models import Store
from apps.stores.services.availability import is_category_available_now

from .parsing import js_round, require_uuid, to_int, truncated

MAX_ITEMS = 100
MAX_ITEM_QUANTITY = 99
MAX_FLAVORS = 10
MAX_OBSERVATIONS = 500
MAX_TOTAL_CENTS = 2_147_483_647  # coluna int4
DELIVERY_TYPES = ("pickup", "delivery")

# `pizza-size-<uuid do tamanho>-flavors-<quantidade de sabores>` (id sintetico do front).
_PIZZA_PRODUCT = re.compile(r"pizza-size-(.+)-flavors-([0-9]{1,2})", re.ASCII)
_PIZZA_PREFIX = "pizza-size-"


@dataclass(frozen=True)
class ItemSpec:
    """Item depois da checagem de formato (ainda sem tocar no banco)."""

    raw: Mapping[str, Any]
    product_ref: str
    product_id: uuid.UUID | None = None  # produto comum
    size_id: uuid.UUID | None = None  # pizza
    flavor_qty: int | None = None
    flavor_ids: list[uuid.UUID] = field(default_factory=list)


@dataclass(frozen=True)
class PricedItem:
    product_ref: str
    product: Product | None
    pizza_size: PizzaSize | None
    name: str
    unit_price_cents: int
    quantity: int
    observations: str
    flavor_qty: int | None
    flavors: list[dict[str, str]]
    complements: list[dict[str, Any]]
    total_cents: int


@dataclass(frozen=True)
class PricedOrder:
    items: list[PricedItem]
    items_total_cents: int
    delivery_fee_cents: int
    total_cents: int
    address: Address | None


def precheck_items(raw_items: Any) -> list[ItemSpec]:
    """Validacoes sincronas de formato e limites, antes de qualquer leitura no banco."""
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= MAX_ITEMS:
        raise OrderInvalidError("O pedido precisa ter ao menos um item.")
    specs: list[ItemSpec] = []
    for raw in raw_items:
        if not isinstance(raw, Mapping):
            raise OrderInvalidError("Item inválido.")
        product_ref = raw.get("product_id")
        if not isinstance(product_ref, str):
            raise OrderInvalidError("productId inválido.")

        pizza = _PIZZA_PRODUCT.fullmatch(product_ref)
        if product_ref.startswith(_PIZZA_PREFIX) and pizza is None:
            raise OrderInvalidError("productId inválido.")
        size_id = require_uuid(pizza.group(1), "productId") if pizza else None
        product_id = None if pizza else require_uuid(product_ref, "productId")

        flavor_ids: list[uuid.UUID] = []
        if "flavor_ids" in raw:
            raw_flavors = raw["flavor_ids"]
            if not isinstance(raw_flavors, list) or len(raw_flavors) > MAX_FLAVORS:
                raise OrderInvalidError("Sabores inválidos.")
            flavor_ids = [require_uuid(flavor, "Sabor") for flavor in raw_flavors]

        try:
            precheck_complements(raw.get("complements"))
        except ComplementSelectionError as exc:
            raise OrderInvalidError(str(exc)) from None

        specs.append(
            ItemSpec(
                raw=raw,
                product_ref=product_ref.lower(),
                product_id=product_id,
                size_id=size_id,
                flavor_qty=int(pizza.group(2)) if pizza else None,
                flavor_ids=flavor_ids,
            )
        )
    return specs


def _complements_payload(priced: PricedComplements) -> list[dict[str, Any]]:
    return [
        {
            "id": complement.id,
            "name": complement.name,
            "options": [
                {"name": o.name, "price_cents": o.price_cents, "quantity": o.quantity}
                for o in complement.options
            ],
        }
        for complement in priced.complements
    ]


def _price_complements(
    lookups: _Lookups, spec: ItemSpec, **links: uuid.UUID | None
) -> PricedComplements:
    try:
        return price_complements(
            lookups.store.pk,
            spec.raw.get("complements"),
            catalog=lookups.complement_catalog(),
            **links,
        )
    except ComplementSelectionError as exc:
        raise OrderInvalidError(str(exc)) from None


class _Lookups:
    """Leituras do pedido em LOTE (queries fixas, qualquer que seja o numero de itens).

    `load` busca produtos, tamanhos, sabores e precos de todos os itens de uma vez; os
    complementos aplicaveis tambem (um lote, na primeira vez que algum item os usa)."""

    def __init__(self, store: Store, specs: list[ItemSpec]) -> None:
        self.store = store
        store_id = store.pk
        self.products = selectors.products_by_id(
            store_id, {s.product_id for s in specs if s.product_id}
        )
        self.sizes = selectors.pizza_sizes_by_id(store_id, {s.size_id for s in specs if s.size_id})
        flavor_ids = {f for s in specs for f in s.flavor_ids}
        self.flavors = selectors.flavors_by_id(store_id, flavor_ids)
        self.prices = selectors.flavor_prices(flavor_ids, {s.size_id for s in specs if s.size_id})
        self._catalog: ComplementCatalog | None = None

    def complement_catalog(self) -> ComplementCatalog:
        if self._catalog is None:
            self._catalog = ComplementCatalog(
                self.store.pk,
                pizza_ids={s.pizza_id for s in self.sizes.values()},
                product_ids=set(self.products),
                category_ids={p.category_id for p in self.products.values()},
            )
        return self._catalog


def _price_pizza_item(
    lookups: _Lookups, spec: ItemSpec, quantity: int, observations: str
) -> PricedItem:
    assert spec.size_id is not None and spec.flavor_qty is not None  # noqa: S101 (ja decidido)
    size = lookups.sizes.get(spec.size_id)
    if size is None or not size.available:
        raise OrderInvalidError("Tamanho de pizza inexistente ou indisponível.")
    # D7: pizza desligada desliga tamanhos e sabores junto.
    if not size.pizza.available:
        raise OrderInvalidError("Pizza inexistente ou indisponível.")

    complements = _price_complements(lookups, spec, pizza_id=size.pizza_id)

    flavor_qty = spec.flavor_qty
    if flavor_qty not in (size.available_flavor_quantities or [1]):
        raise OrderInvalidError("Quantidade de sabores não disponível para o tamanho.")
    if (
        flavor_qty < 1
        or len(spec.flavor_ids) != flavor_qty
        or len(set(spec.flavor_ids)) != len(spec.flavor_ids)
    ):
        raise OrderInvalidError(f"Selecione exatamente {flavor_qty} sabor(es) distintos.")

    # Cada sabor custa floor(preco do sabor no tamanho / qtd de sabores); soma dos sabores.
    flavors_unit = 0
    flavors: list[dict[str, str]] = []
    for flavor_id in spec.flavor_ids:
        flavor = lookups.flavors.get(flavor_id)
        if flavor is None or not flavor.available or flavor.pizza_id != size.pizza_id:
            raise OrderInvalidError("Sabor inexistente ou indisponível.")
        price = lookups.prices.get((flavor.pk, size.pk))
        if price is None:
            raise OrderInvalidError("Sabor indisponível neste tamanho.")
        flavors_unit += price // flavor_qty
        flavors.append({"id": str(flavor.pk), "name": flavor.name})

    plural = "es" if flavor_qty > 1 else ""
    return PricedItem(
        product_ref=spec.product_ref,
        product=None,
        pizza_size=size,
        name=f"Pizza {size.name} - {flavor_qty} sabor{plural}",
        unit_price_cents=size.price_cents,
        quantity=quantity,
        observations=observations,
        flavor_qty=flavor_qty,
        flavors=flavors,
        complements=_complements_payload(complements),
        # (base + sabores) * quantidade; complementos nao multiplicam (igual ao front).
        total_cents=(size.price_cents + flavors_unit) * quantity + complements.total_cents,
    )


def _price_common_item(
    lookups: _Lookups, spec: ItemSpec, quantity: int, observations: str, now: datetime
) -> PricedItem:
    assert spec.product_id is not None  # noqa: S101 (ja decidido)
    product = lookups.products.get(spec.product_id)
    if product is None or not product.available:
        raise OrderInvalidError("Produto inexistente ou indisponível.")

    # Categoria desligada, fora do horario ou de outra loja: CATEGORY_UNAVAILABLE.
    category = selectors.category_of(product, lookups.store.pk)
    if category is None or category.available is not True:
        raise CategoryUnavailableError(
            str(spec.raw["product_id"]),
            str(product.category_id),
            category.name if category else None,
        )
    if not is_category_available_now(category.available_days, now):
        raise CategoryUnavailableError(str(spec.raw["product_id"]), str(category.pk), category.name)

    complements = _price_complements(lookups, spec, product_id=product.pk, category_id=category.pk)
    return PricedItem(
        product_ref=spec.product_ref,
        product=product,
        pizza_size=None,
        name=product.name,
        unit_price_cents=product.price_cents,
        quantity=quantity,
        observations=observations,
        flavor_qty=None,
        flavors=[],
        complements=_complements_payload(complements),
        total_cents=product.price_cents * quantity + complements.total_cents,
    )


def _price_item(lookups: _Lookups, spec: ItemSpec, now: datetime) -> PricedItem:
    quantity = to_int(spec.raw.get("quantity"), 1, MAX_ITEM_QUANTITY, "Quantidade do item")
    observations = truncated(spec.raw.get("observations"), MAX_OBSERVATIONS)
    if spec.size_id is not None:
        return _price_pizza_item(lookups, spec, quantity, observations)
    return _price_common_item(lookups, spec, quantity, observations, now)


def _address_from_payload(raw: Mapping[str, Any]) -> uuid.UUID:
    raw_address = raw.get("address")
    nested = raw_address.get("id") if isinstance(raw_address, Mapping) else None
    candidate = raw.get("address_id")
    return require_uuid(candidate if candidate is not None else nested, "Endereço")


def _delivery(store: Store, customer: Customer, raw: Mapping[str, Any]) -> tuple[Address, int]:
    address = selectors.find_customer_address(customer, _address_from_payload(raw))
    if address is None:
        raise OrderInvalidError("Endereço inexistente.")
    neighborhood = selectors.find_neighborhood(
        store.pk, normalize_key(address.city), normalize_key(address.district)
    )
    if neighborhood is None:
        raise OrderInvalidError("Endereço fora da área de entrega.")
    return address, neighborhood.delivery_fee_cents


def price_order(
    store: Store, customer: Customer, raw: Mapping[str, Any], now: datetime
) -> PricedOrder:
    """Itens, frete e total a partir do banco. `total` enviado so e conferido se for numero
    finito (tolerancia 0); divergente -> 409 PRICE_CHANGED com o total do servidor."""
    specs = precheck_items(raw.get("items"))
    delivery_type = raw.get("delivery_type")
    if delivery_type not in DELIVERY_TYPES:
        raise OrderInvalidError("Tipo de entrega inválido.")

    lookups = _Lookups(store, specs)
    items = [_price_item(lookups, spec, now) for spec in specs]
    items_total = sum(item.total_cents for item in items)

    address: Address | None = None
    fee = 0
    if delivery_type == "delivery":
        address, fee = _delivery(store, customer, raw)

    total = items_total + fee
    if total > MAX_TOTAL_CENTS:
        raise OrderInvalidError("O total do pedido excede o limite permitido.")
    sent = raw.get("total")
    if isinstance(sent, bool) or not isinstance(sent, int | float):
        sent = None
    # int (mesmo gigante) compara direto; float so se for finito (NaN/Infinity sao ignorados).
    if isinstance(sent, int) and sent != total:
        raise PriceChangedError(total)
    if isinstance(sent, float) and math.isfinite(sent) and js_round(sent) != total:
        raise PriceChangedError(total)
    return PricedOrder(items, items_total, fee, total, address)
