from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db import IntegrityError, transaction

from apps.catalog.models import Pizza
from apps.stores.models import Store

from .common import apply_update

UPDATABLE = ("name", "description", "sort_order", "available", "image_url")


def create_pizza(store: Store, data: Mapping[str, Any]) -> Pizza:
    return Pizza.objects.create(store=store, **{k: v for k, v in data.items() if k in UPDATABLE})


def update_pizza(pizza: Pizza, data: Mapping[str, Any]) -> Pizza:
    return apply_update(pizza, data, UPDATABLE)


def delete_pizza(pizza: Pizza) -> None:
    """Tamanhos, sabores e precos saem em cascata; vinculos de complemento tambem. A linha e
    travada: `create_size`/`create_flavor` (que tambem a travam) nao deixam filho orfao; ja
    apagada em paralelo -> no-op (DELETE idempotente). Um vinculo de complemento criado durante
    o delete viola a FK no commit: uma nova tentativa o inclui na cascata."""
    for attempt in range(2):
        try:
            _delete_locked(pizza)
        except IntegrityError:
            if attempt:
                raise
        else:
            return


@transaction.atomic
def _delete_locked(pizza: Pizza) -> None:
    if Pizza.objects.select_for_update().filter(pk=pizza.pk).first() is None:
        return
    pizza.delete()
