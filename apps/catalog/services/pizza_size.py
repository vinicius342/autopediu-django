from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db import transaction

from apps.catalog.models import Pizza, PizzaSize

from .common import apply_update, lock_pizza

UPDATABLE = ("name", "slices", "available_flavor_quantities", "price_cents", "available")


@transaction.atomic
def create_size(pizza: Pizza, data: Mapping[str, Any]) -> PizzaSize:
    """`store` vem da pizza (ja resolvida na loja do dono), nunca do corpo."""
    lock_pizza(pizza)
    return PizzaSize.objects.create(
        store_id=pizza.store_id, pizza=pizza, **{k: v for k, v in data.items() if k in UPDATABLE}
    )


def update_size(size: PizzaSize, data: Mapping[str, Any]) -> PizzaSize:
    return apply_update(size, data, UPDATABLE)


def delete_size(size: PizzaSize) -> None:
    size.delete()
