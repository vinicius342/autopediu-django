from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.db import transaction

from apps.catalog.models import Pizza, PizzaFlavor, PizzaFlavorPrice, PizzaSize

from .common import apply_update, invalid, lock_pizza

UPDATABLE = ("name", "description", "available", "image_url")
PRICES_MESSAGE = "Todos os tamanhos devem existir e pertencer à mesma pizza do sabor."


def _replace_prices(flavor: PizzaFlavor, prices: Mapping[UUID, int]) -> None:
    """Substituicao total. Cada tamanho precisa ser da MESMA pizza (e, logo, da mesma loja)."""
    valid_ids = set(
        PizzaSize.objects.filter(
            store_id=flavor.store_id, pizza_id=flavor.pizza_id, pk__in=list(prices)
        )
        .select_for_update()
        .values_list("pk", flat=True)
    )
    if valid_ids != set(prices):
        raise invalid("prices_by_size_id", PRICES_MESSAGE)
    flavor.prices.all().delete()
    PizzaFlavorPrice.objects.bulk_create(
        PizzaFlavorPrice(flavor=flavor, size_id=size_id, price_cents=cents)
        for size_id, cents in prices.items()
    )


@transaction.atomic
def create_flavor(pizza: Pizza, data: Mapping[str, Any]) -> PizzaFlavor:
    lock_pizza(pizza)
    flavor = PizzaFlavor.objects.create(
        store_id=pizza.store_id, pizza=pizza, **{k: v for k, v in data.items() if k in UPDATABLE}
    )
    if data.get("prices_by_size_id"):
        _replace_prices(flavor, data["prices_by_size_id"])
    return flavor


@transaction.atomic
def update_flavor(flavor: PizzaFlavor, data: Mapping[str, Any]) -> PizzaFlavor:
    """`pizzaId` nunca muda (ficaria fora de sintonia com os precos por tamanho)."""
    lock_pizza(Pizza(pk=flavor.pizza_id))
    apply_update(flavor, data, UPDATABLE)
    if "prices_by_size_id" in data:
        _replace_prices(flavor, data["prices_by_size_id"] or {})
        flavor.save(update_fields=["updated_at"])
    return flavor


def delete_flavor(flavor: PizzaFlavor) -> None:
    flavor.delete()
